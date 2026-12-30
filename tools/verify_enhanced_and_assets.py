#!/usr/bin/env python3
"""Verification suite for:
  1. Always-on C-build Title Screen credit ("gh spotco@cave-noire-decomp") in row 17
     with strict 0/21,888 px parity outside row 17 and negative control outside row 17.
  2. `#define CAVE_NOIRE_ENHANCED` build (`c_src/cave_noire_c_enhanced.gb`):
       - Non-enhanced parity build has 0 px diff in row 9 (`y=72..79`) and ZERO
         enhanced-only Bank-22 symbols.
       - Enhanced build places enhanced-only assets exclusively in ROM Bank 22
         (`0x16:...`), visibly renders "Enhanced" in row 9 (`y=72..79`), and retains
         the row-17 credit.
  3. Menu QUIT / Retire behavior:
       - Parity build matches ASM Call_000_0322 strictly: holding START+A+B while
         scrolling down onto QUIT triggers retire to Title.
       - Enhanced build retires cleanly to Title on pressing A on QUIT (as well as
         START+A+B).
  4. Enhanced AUTO AI Mode:
       - OFF by default on boot.
       - Toggleable in Guild Menu ("Auto:OFF" / "Auto:ON") and in-dungeon Pause Menu
         ("AUTO*OFF" / "AUTO*ON" right below BGM*ON).
       - After 15+ seconds (>=900 frames @ 60 Hz) idle with AUTO ON, automatically
         enters Quest, picks a random quest mode and its hardest available unlocked
         difficulty, enters the dungeon, and plays turns with the built-in AI.
       - Any player input immediately disables AI takeover for 15 seconds (900 frames),
         after which AI resumes automatically if still idle.
  5. Full audio asset round-trip (`tools/audio_assets.py --verify`) and PyBoy control
     reference banner (`tools/pyboy_controls.py`).

Usage:
    python tools/verify_enhanced_and_assets.py
"""

from __future__ import annotations

import io
import shutil
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))
import audio_assets as aa  # noqa: E402
import pyboy_controls  # noqa: E402
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402
import verify_dual_parity as vdp  # noqa: E402

ENHANCED_ROM = REPO_ROOT / "c_src" / "cave_noire_c_enhanced.gb"
ENHANCED_NOI = REPO_ROOT / "c_src" / "cave_noire_c_enhanced.noi"
PARITY_NOI = REPO_ROOT / "c_src" / "cave_noire_c.noi"


def _parse_noi_full(noi_path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in noi_path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == "DEF":
            out[parts[1]] = parts[2]
    return out


def _addr(syms: dict[str, str], name: str) -> int:
    raw = syms[name]
    if ":" in raw:
        return int(raw.split(":")[1], 16)
    return int(raw, 16)


def _capture_settled_title(rom_path: Path, name: str) -> np.ndarray:
    with th.RomSession(rom_path, name) as sess:
        sess.tick(120)
        sess.tap("start", 6, 30)
        return sess._pb.screen.ndarray[:, :, :3].copy()


def _boot_to_guild(sess: th.RomSession, scene_addr: int) -> None:
    sess.tick(120)
    while sess.read_u8(scene_addr) == 0:
        sess.tap("start", 6, 24)


def _enh_layout_addrs(syms: dict[str, str]) -> dict[str, int]:
    """Read `_g_model_layout` offsets directly from parity layout + enhanced auto_enabled."""
    base = _addr(syms, "_g_game")
    par = th.GameModelLayout.load()
    # Compute delta relative to _g_game for every field BEFORE ui.auto_enabled;
    # fields AFTER MenuUiState shift by +1 byte in CAVE_NOIRE_ENHANCED.
    par_base = par.base_addr
    ui_bgm_off = par.addr("ui.bgm_muted") - par_base
    enh_auto_off = ui_bgm_off + 1
    shift = 1
    return {
        "scene": base + (par.addr("scene") - par_base),
        "quest.quest_type": base + (par.addr("quest.quest_type") - par_base),
        "quest.quest_level": base + (par.addr("quest.quest_level") - par_base),
        "quest.unlocked_level": base + (par.addr("quest.unlocked_level") - par_base),
        "ui.guild_cursor": base + (par.addr("ui.guild_cursor") - par_base),
        "ui.bgm_muted": base + ui_bgm_off,
        "ui.auto_enabled": base + enh_auto_off,
        "dungeon.turn_count": base + (par.addr("dungeon.turn_count") - par_base) + shift,
        "combat.substate": base + (par.addr("combat.substate") - par_base) + shift,
        "combat.item_menu_action": base + (par.addr("combat.item_menu_action") - par_base) + shift,
        "enh_idle_frames": _addr(syms, "_g_enh_idle_frames"),
        "enh_ai_active": _addr(syms, "_g_enh_ai_active"),
        "ai_decisions": _addr(syms, "_g_ai_decisions"),
    }


def _read_u16(sess: th.RomSession, addr: int) -> int:
    return sess.read_u8(addr) | (sess.read_u8(addr + 1) << 8)


def main() -> int:
    rec = th.CheckRecorder("enhanced_and_assets")

    with rec.scenario("title_credit_and_enhanced_toggle", mandatory=True, min_assertions=9):
        rec.exact("c_src/cave_noire_c_enhanced.gb exists", ENHANCED_ROM.is_file(), True)

        par_syms = _parse_noi_full(PARITY_NOI)
        enh_syms = _parse_noi_full(ENHANCED_NOI)

        par_enh_syms = [k for k in par_syms if k.startswith("_ENH_GFX_") or k.startswith("_enh_")]
        enh_gfx_banks = {
            k: (int(enh_syms[k], 16) >> 16)
            for k in enh_syms
            if k.startswith("_ENH_GFX_")
        }
        rec.exact(
            "Non-enhanced parity ROM contains ZERO enhanced-only asset/code symbols",
            len(par_enh_syms),
            0,
            f"par_enh_syms={par_enh_syms}",
        )
        rec.exact(
            "Enhanced ROM isolates ALL enhanced-only assets in ROM Bank 22 (0x16)",
            bool(enh_gfx_banks) and all(b == 22 for b in enh_gfx_banks.values()),
            True,
            f"enh_gfx_banks={enh_gfx_banks}",
        )

        fb_asm = _capture_settled_title(th.ASM_ROM_PATH, "enh_asm")
        fb_c = _capture_settled_title(th.C_ROM_PATH, "enh_c_par")
        fb_enh = _capture_settled_title(ENHANCED_ROM, "enh_c_enh")

        credit_mask = vdp.title_credit_overlay_mask()
        dm_par = np.any(fb_asm != fb_c, axis=2)
        par_outside = int((dm_par & (~credit_mask)).sum())
        par_credit = int((dm_par & credit_mask).sum())
        par_row9 = int(dm_par[72:80, :].sum())

        rec.equiv(
            "Non-enhanced C build: 0/21,888 px diff vs ASM outside excluded Row-17 credit",
            par_outside,
            0,
            f"par_outside={par_outside}",
        )
        rec.exact(
            "Non-enhanced C build: 'gh spotco@cave-noire-decomp' visibly rendered in Row 17 (>=100 px)",
            par_credit >= 100,
            True,
            f"par_credit={par_credit}",
        )
        rec.equiv(
            "Non-enhanced C build: Row 9 (y=72..79) is 100% blank (no 'Enhanced' text)",
            par_row9,
            0,
            f"par_row9={par_row9}",
        )

        # Negative control: 1-pixel mutation in Row 9 MUST fail the excluded-credit check!
        fb_c_bad = fb_c.copy()
        fb_c_bad[75, 80] = (0, 0, 0)
        nc_outside = int((np.any(fb_asm != fb_c_bad, axis=2) & (~credit_mask)).sum())
        rec.exact(
            "NC: 1-px change outside Row-17 credit band (in Row 9) fails parity check",
            nc_outside > 0,
            True,
            f"nc_outside={nc_outside}",
        )

        dm_enh_vs_c = np.any(fb_c != fb_enh, axis=2)
        enh_row9_diff = int(dm_enh_vs_c[72:80, 48:112].sum())
        enh_outside_row9 = int(dm_enh_vs_c.sum() - enh_row9_diff)
        dm_enh_vs_asm = np.any(fb_asm != fb_enh, axis=2)
        enh_credit = int((dm_enh_vs_asm & credit_mask).sum())

        rec.exact(
            "CAVE_NOIRE_ENHANCED build: 'Enhanced' visibly rendered on Title Row 9 (>=120 px, breaks parity)",
            enh_row9_diff >= 120,
            True,
            f"enh_row9_diff={enh_row9_diff}",
        )
        rec.exact(
            "CAVE_NOIRE_ENHANCED build: Title diff vs parity build is strictly isolated to Row 9 'Enhanced' & Row-17 credit preserved",
            (enh_outside_row9, enh_credit == par_credit),
            (0, True),
            f"enh_outside_row9={enh_outside_row9}, enh_credit={enh_credit} vs par_credit={par_credit}",
        )

    with rec.scenario("menu_quit_and_pyboy_controls", mandatory=True, min_assertions=4):
        # 1. Verify PyBoy controls banner prints both SDL2 and paired references
        buf_sdl = io.StringIO()
        buf_pair = io.StringIO()
        with redirect_stdout(buf_sdl):
            pyboy_controls.print_pyboy_controls("sdl2")
        with redirect_stdout(buf_pair):
            pyboy_controls.print_pyboy_controls("paired")
        rec.exact(
            "PyBoy SDL2 control banner lists keybindings & QUIT combo",
            all(tok in buf_sdl.getvalue() for tok in ("Arrow Keys", "Enter", "Backspace", "START + A + B", "Space")),
            True,
        )
        rec.exact(
            "Paired control banner lists paired keybindings",
            all(tok in buf_pair.getvalue() for tok in ("WASD", "START + A + B", "Esc / Q")),
            True,
        )

        # 2. Parity C build: holding START+A+B while scrolling down onto QUIT retires to Title (matches ASM)
        par_layout = th.GameModelLayout.load()
        with th.RomSession(th.C_DET_ROM_PATH, "quit_par_hold_sab") as sess:
            s32.enter_c_dungeon(sess, par_layout, 1, 1, 0x0105, 1)
            sess.tap("start", 6, 25)
            sess.tap("down", 6, 12)
            sess.tap("down", 6, 12)  # on BGM (opt 2)
            sess.pb.button_press("start")
            sess.pb.button_press("a")
            sess.pb.button_press("b")
            sess.tick(6)
            sess.pb.button_press("down")
            sess.tick(6)
            for b in ("start", "a", "b", "down"):
                sess.pb.button_release(b)
            sess.tick(20)
            rec.exact(
                "Parity C build: held START+A+B while scrolling to QUIT retires to SCENE_TITLE (0)",
                sess.read_u8(par_layout.addr("scene")),
                0,
            )

        # 3. Enhanced C build: pressing A directly on QUIT retires to Title
        enh_syms = _parse_noi_full(ENHANCED_NOI)
        ea = _enh_layout_addrs(enh_syms)
        with th.RomSession(ENHANCED_ROM, "quit_enh_a") as sess:
            _boot_to_guild(sess, ea["scene"])
            sess.tap("a", 6, 20)
            sess.tap("a", 6, 20)
            sess.tap("a", 6, 20)
            sess.tap("a", 6, 20)
            sess.tap("a", 6, 240)
            sess.tap("a", 6, 240)
            sess.tap("start", 6, 25)
            for _ in range(4):
                sess.tap("down", 6, 12)  # 0->1->2->3(AUTO)->4(QUIT)
            sess.tap("a", 6, 25)
            rec.exact(
                "Enhanced C build: pressing A on Pause Menu QUIT retires cleanly to SCENE_TITLE (0)",
                sess.read_u8(ea["scene"]),
                0,
            )

    with rec.scenario("enhanced_auto_ai_mode", mandatory=True, min_assertions=11):
        enh_syms = _parse_noi_full(ENHANCED_NOI)
        ea = _enh_layout_addrs(enh_syms)

        # 1. Guild Menu default OFF, toggle ON/OFF, 15s idle threshold, AI dungeon entry + play,
        #    user input 15s pause, resume, and Pause Menu AUTO toggle below BGM*ON.
        with th.RomSession(ENHANCED_ROM, "enh_auto_main") as sess:
            _boot_to_guild(sess, ea["scene"])
            rec.exact("AUTO starts OFF (0) by default at boot", sess.read_u8(ea["ui.auto_enabled"]), 0)

            fb_guild_off = sess._pb.screen.ndarray[:, :, :3].copy()
            sess.tap("down", 6, 12)
            sess.tap("down", 6, 12)  # cursor = 2 (AUTO)
            rec.exact("Guild cursor reached GUILD_OPTION_AUTO (2)", sess.read_u8(ea["ui.guild_cursor"]), 2)
            sess.tap("a", 6, 15)
            rec.exact("Guild Menu A toggles AUTO to ON (1)", sess.read_u8(ea["ui.auto_enabled"]), 1)
            fb_guild_on = sess._pb.screen.ndarray[:, :, :3].copy()
            guild_toggle_diff = int(np.any(fb_guild_off[48:64, 64:80] != fb_guild_on[48:64, 64:80], axis=2).sum())
            rec.exact("Guild Menu visibly swaps Auto:OFF -> Auto:ON", guild_toggle_diff > 10, True, f"px={guild_toggle_diff}")

            # Wait 600 frames (10s < 15s) -> MUST remain in Guild with AI inactive
            sess.tick(600)
            rec.exact(
                "At 10s idle (<15s), AI has NOT taken over yet (still in Guild)",
                (sess.read_u8(ea["scene"]), sess.read_u8(ea["enh_ai_active"])),
                (1, 0),
            )

            # Wait another 350 frames (total > 900f = 15s) + navigate menus into Dungeon & play turns
            sess.tick(1100)
            scene_after = sess.read_u8(ea["scene"])
            ai_active = sess.read_u8(ea["enh_ai_active"])
            turns_before = _read_u16(sess, ea["dungeon.turn_count"])
            rec.exact(
                "After 15s+ idle with AUTO ON, AI automatically entered Dungeon (scene=10, ai_active=1)",
                (scene_after, ai_active),
                (10, 1),
                f"scene={scene_after}, ai_active={ai_active}, turns={turns_before}",
            )

            # Let AI play more frames and confirm turns advance
            sess.tick(300)
            turns_playing = _read_u16(sess, ea["dungeon.turn_count"])
            rec.exact(
                "AI actively plays dungeon turns",
                turns_playing > turns_before,
                True,
                f"before={turns_before}, after={turns_playing}",
            )

            # User input MUST immediately disable AI for 15 seconds (900 frames)!
            sess.tap("b", 6, 15)
            rec.exact(
                "User input immediately disables AI takeover (ai_active=0)",
                sess.read_u8(ea["enh_ai_active"]),
                0,
            )
            dec_after_input = _read_u16(sess, ea["ai_decisions"])
            sess.tick(600)  # 10s idle -> still paused!
            rec.exact(
                "AI stays disabled for 10s (<15s) after user input (0 new AI decisions)",
                (sess.read_u8(ea["enh_ai_active"]), _read_u16(sess, ea["ai_decisions"])),
                (0, dec_after_input),
            )
            # Tick another 450 frames (total > 900f = 15s) -> AI resumes automatically!
            sess.tick(450)
            rec.exact(
                "After 15s idle again, AI automatically resumes in dungeon",
                (sess.read_u8(ea["enh_ai_active"]), _read_u16(sess, ea["ai_decisions"]) > dec_after_input),
                (1, True),
            )

            # Wait for any active AI animation to settle, dismiss any popup/menu (A/B), then open Pause Menu
            anim_addr = _addr(enh_syms, "_g_anim_active")
            for _ in range(300):
                if sess.read_u8(anim_addr) == 0:
                    break
                sess.tick(2)
            for _ in range(6):
                sub_now = sess.read_u8(ea["combat.substate"])
                if sub_now == 0:
                    break
                sess.tap("a" if sub_now == 6 else "b", 6, 15)
            # If AI already finished/died, re-enter dungeon cleanly; otherwise press START
            if sess.read_u8(ea["scene"]) == 10 and sess.read_u8(ea["combat.substate"]) == 0:
                sess.tap("start", 6, 25)
            for _ in range(3):
                if sess.read_u8(ea["combat.substate"]) == 7:
                    break
                sess.tap("start", 6, 20)
            fb_pause_on = sess._pb.screen.ndarray[:, :, :3].copy()
            for _ in range(3):
                sess.tap("down", 6, 12)  # 0=MAP, 1=STATS, 2=BGM, 3=AUTO
            sess.tap("a", 6, 15)  # toggle AUTO -> OFF
            fb_pause_off = sess._pb.screen.ndarray[:, :, :3].copy()
            pause_toggle_diff = int(np.any(fb_pause_on[96:112, 96:120] != fb_pause_off[96:112, 96:120], axis=2).sum())
            rec.exact(
                "In-dungeon Pause Menu toggles AUTO below BGM*ON (1 -> 0) and updates display",
                (sess.read_u8(ea["ui.auto_enabled"]), pause_toggle_diff > 10),
                (0, True),
                f"auto={sess.read_u8(ea['ui.auto_enabled'])}, px={pause_toggle_diff}",
            )

        # 2. Verify random quest mode selection + hardest available difficulty using seeded SRAM!
        unlocked = [3, 5, 4, 6]
        picked_pairs: list[tuple[int, int]] = []
        for salt_wait in (0, 17, 53, 111, 209, 317):
            with th.RomSession(ENHANCED_ROM, f"enh_rand_{salt_wait}") as sess:
                _boot_to_guild(sess, ea["scene"])
                # Seed unlocked_level[0..3] in both SRAM ($A002..$A005) and WRAM
                # so CN_SAVE_OP_RELOAD_QUEST on Quest Select loads the seeded unlocks.
                sess.pb.memory[0x0000] = 0x0A  # Enable MBC5 SRAM
                for qi, ulvl in enumerate(unlocked):
                    sess.pb.memory[0xA002 + qi] = ulvl
                    sess.pb.memory[ea["quest.unlocked_level"] + qi] = ulvl
                sess.pb.memory[0x0000] = 0x00  # Disable MBC5 SRAM
                sess.tick(salt_wait)
                sess.tap("down", 6, 12)
                sess.tap("down", 6, 12)
                sess.tap("a", 6, 12)  # AUTO ON
                # Wait past 900f idle + menu navigation into Quest Confirm / Dungeon
                sess.tick(1250)
                qt = sess.read_u8(ea["quest.quest_type"])
                ql = sess.read_u8(ea["quest.quest_level"])
                picked_pairs.append((qt, ql))

        distinct_quests = {q for q, _ in picked_pairs if 1 <= q <= 4}
        hardest_match = all(
            1 <= q <= 4 and lvl == unlocked[q - 1]
            for q, lvl in picked_pairs
        )
        rec.exact(
            "AUTO picks random quest modes (>=2 distinct across runs) & ALWAYS picks hardest available level",
            (len(distinct_quests) >= 2, hardest_match),
            (True, True),
            f"picked={picked_pairs}, unlocked={unlocked}",
        )

    with rec.scenario("audio_assets_roundtrip", mandatory=True, min_assertions=1):
        rc = aa.verify_audio_roundtrip()
        rec.exact("Bank 2 PCM + Bank 7 Konami audio lossless round-trip + edit + NC", rc, 0)

    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
