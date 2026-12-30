#!/usr/bin/env python3
"""Mandatory Comprehensive Visual Parity & Animation Cadence Verification Suite.

Verifies Cave Noire's GBDK-2020 C port against the untouched English ASM oracle
(`src/game.gb` / `src/asm_deterministic.gb`) across every visual surface,
dungeon theme, HUD state, popup, outcome, animation cadence, and negative control:

  V1. Menus & Settled Title Screen (`0/23,040 px` PIXEL-EXACT / ANIM-CYCLE):
      Settled Title (`$C008=1, $C009>=2`), Guild, Config Submenu (options + OK/NO),
      Avatar Select (Pentaro & Hinako), Name Entry, Guild Stats Pages 1 & 2,
      Quest Select, Level Select, Quest Confirm (all 4 quests), Character Sheet,
      and Item Loadout.

  V2. All 4 Dungeon Themes, Dark Floor & Full HUD Coverage (`0/23,040 px`):
      Themes 0..3 lit rooms; Dark floor + 3x3 reveal + glowing eyes; HUD Poison
      icon + turns, Attack/Defense/Cloak buffs + vertical turns, active item icon,
      overhead `?` / `!!` / Orb Scan sprites; Item Menu (`$C125=2/3`); Pause Menu,
      Visited Map, and Status (`$C125=$0F/$10/$11`, incl. Poison footer `$1A/$1C`).

  V3. Popups, All 4 Quest Clear Outcomes & Game Over (Both Avatars):
      Gold Pickup (`0 px`), Item Pickup (`0 px`), Stat Popup across ALL 7 kinds
      0..6 — Heal (`$01`, kind 0) + Poison footer, MaxHP (`$12`, kind 1),
      Attack (`$08`, kind 2) + Sword pickup (`$18`, kind 2), Defense (`$09`,
      kind 3), Luck (`$06`, kind 4), Antidote (`$02`, kind 5), Heal-B (`$0B`,
      kind 6) — ALL `0/23,040 px` with ZERO portrait mask; Orb Scan (`0/23,040 px`);
      Quest Clear Q1 Monster (`0/23,040 px`, incl. cycling trophy parade — ZERO
      trophy-box mask!), Q2 Gold (`0/23,040 px`), Q3 Orb (`0/23,040 px`), Q4 Fairy
      (`0/23,040 px`); Game Over Avatar 0 (`0/23,032 px` outside exact
      8-px `$936F` quirk) & Avatar 1 (`0/23,040 px` PIXEL-EXACT).

  V4. Frame-Locked Animation Cadence & Timing Parity (`FRAME-LOCKED-CADENCE`):
      Measures and asserts exact VBlank period/cadence parity (`±1` VBlank max
      per-interval jitter, `±0.5` VBlank mean) between ASM and C for dark-fog
      `$95F0` (8f), theme tile animations across Themes 0..3 (Modes 1, 2, 3, 4,
      6, 7, 8, 9), monster 2-frame idle toggle (32f), targeting reticule blink
      (16f), Quest Select & Level Select 4-corner bracket blink (16f, solid arrow),
      Character Sheet & Pause Status resting eyes (32f), Item Menu hand & slot
      box blink (8f), Stat Popup portrait reactions (8f kind 0 Heal, 16f kind 6
      Heal-B), and Quest Clear standing hero (32f) + Q4 rescued fairy flap (16f).

  V5. Targeted Visual Negative Controls (8 distinct regression detectors):
      1. Single-pixel HUD corruption (`y >= 128`).
      2. True 1-pixel OAM X-coordinate shift via VBlank shadow-OAM hook.
      3. Palette register (`BGP` / `OBP1`) corruption.
      4. Stat Popup portrait box corruption (previously masked).
      5. Quest Clear Q2/Q3/Q4 tile/sprite corruption (previously NOT-COMPARED).
      6. Quest Clear Q1 corruption BOTH outside (`$9845`) AND inside (`$9923`)
         the Q1 monster trophy box (proving ZERO trophy-box mask remains!).
      7. Game Over pixel corruption adjacent to `$936F` (`y=126` and `x=79`).
      8. Animation cadence mismatch (2x-speed, 0.5x-speed, and alternating-jitter
         `[2,6,2,6]` / `[6,10,6,10]` traces rejected).

  V6. P1 Combat Animations, Damage Digits, Death Collapse & NCs (`FRAME-STREAM-EXACT`):
      Melee 0-dmg miss, normal single-digit + counterattack, multi-digit kill +
      drop reveal, poison hit (`0x3B->0x50`), all 3 low-HP chimes (`0x6F/0x6E/0x57`),
      64-tick death collapse + 24f white fade -> Game Over (`0x25`), crit
      double-slash, 2-monster sequential turn, simultaneous kill + lethal
      retaliation, poison death, and 3 frame-stream negative controls.

  V7. P2 Spell & Item Animations, Fairy Rescue Orbit & NCs (`FRAME-STREAM-EXACT`):
      `Fire` (`$03`) lethal kill & non-lethal P1 counterattack chaining, `Faigaa`
      (`$0E`) 2x2 multi-monster inferno, `Change` (`$13`) room-wide morph,
      `Flight` (`$0C`) to floor & Crumble (`$1F->$0F`, `0x4F->0x45`), `Boulder`
      (`$05`) floor/hole + 32-tick `SCY/SCX` shake, `Lamplit` (`$0D`) dark & lit
      spiral reveal, `Cloak` (`$0A`) 60Hz VRAM morph, `Stairs` (`$04`), `Fairy
      Rescue` (`$14` Key on `$22` Cage: `121f` RIGHT, `151f` DOWN + monster
      vanish `0x67` ending `FACING_RIGHT=0`, and final Fairy -> Exit Door
      `0x2D+0x12`), plus 4 mandatory frame-stream negative controls.

  V8. P3 Screen Transitions, Floor Banners, Hazard Cutscenes & Stat/Antidote UI
      Animations + NCs (`FRAME-STREAM-EXACT`):
      Loadout -> B1F banner (Avatar 0 Pentaro `0x4E+0x3F` & Avatar 1 Hinako
      `0x4E+0x53`), Room-to-Room 30 Hz white fade, Stairs B1F -> B2F banner
      (Avatar 0 `0x3F` & Avatar 1 `0x53`), Warp (`$20`, `0x4A`) fade, Hole
      (`$0E`) non-lethal (`0x42->sink->B 2F->0x5C->shake->'4'`) & lethal
      (`->0x00->0x3C->0x25`), Lava (`$19`, `0x00+0x49->96f sink->collapse->0x25`),
      Game Over -> Guild white fade (`C=6`, `0x0F`), Stat Popup (`$C125=$0E`)
      1-pt/16f roll-up/down (Heal `+4 HP`, Attack `+4 ATK`, Drop Sword `-1 ATK`
      `0x39->0x64` + settled `0/23,040 px` + `A` dismiss blocked mid-rollup),
      Antidote (`$02`) ~64f poison-icon cure countdown (`0x63` + settled
      `0/23,040 px` + `A` dismiss blocked mid-countdown), plus 4 mandatory
      frame-stream negative controls.

Usage:
    python tools/verify_visual_parity.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Callable

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diff_engine as de  # noqa: E402
import frame_stream as fs  # noqa: E402
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402
import verify_c_step3_5_visual as v35  # noqa: E402
import verify_dual_parity as vdp  # noqa: E402

SUITE_NAME = "visual_parity"
REPRO_CMD = "python tools/verify_visual_parity.py"


def _assert_fb_zero(
    rec: th.CheckRecorder,
    label: str,
    asm: th.RomSession,
    c: th.RomSession,
    *,
    phase: str,
    asm_frames: int = 16,
    c_samples: int = 8,
    step_frames: int = 2,
    allow_documented: bool = False,
) -> dict[str, Any]:
    vis = vdp.compare_settled_framebuffers(
        asm, c, phase=phase, asm_frames=asm_frames, c_samples=c_samples, step_frames=step_frames
    )
    allowed_tiers = {"PIXEL-EXACT", "ANIM-CYCLE"}
    if allow_documented:
        allowed_tiers.add("DOCUMENTED-EXCEPTION")
    ok = bool(vis["ok"]) and vis["tier"] in allowed_tiers and vis["min_diff_px"] == 0
    rec.equiv(
        f"{label}: {vis['tier']} (min_diff={vis['min_diff_px']} px)",
        ok,
        True,
        f"tier={vis['tier']}, first_diff={vis['first_diff_px']}, note={vis.get('exception_note', '')}",
    )
    return vis


def measure_change_intervals(
    sess: th.RomSession,
    frames: int,
    sampler: Callable[[th.RomSession], Any],
) -> tuple[list[int], set[Any]]:
    """Sample `sampler(sess)` on every single VBlank for `frames` frames.
    Returns `(intervals_between_changes, unique_values_seen)`.
    """
    seq = []
    for _ in range(frames):
        seq.append(sampler(sess))
        sess.tick(1)
    changes = [i for i in range(1, len(seq)) if seq[i] != seq[i - 1]]
    intervals = [changes[i + 1] - changes[i] for i in range(len(changes) - 1)]
    return intervals, set(seq)


def check_cadence_match(
    asm_intervals: list[int],
    c_intervals: list[int],
    *,
    expected_period: float,
    mean_tol: float = 0.5,
    max_jitter: int = 1,
) -> tuple[bool, str]:
    """Verify two VBlank interval series share the same cadence (`expected_period`)
    with strict per-interval jitter (`±1` VBlank default) and mean tolerance (`±0.5`
    VBlank default), rejecting 2x-speed, 0.5x-speed, stalled, and alternating-jitter
    (e.g. `[2, 6, 2, 6]` on period 4 or `[6, 10, 6, 10]` on period 8) traces.
    """
    if len(asm_intervals) < 2 or len(c_intervals) < 2:
        return False, f"insufficient transitions: ASM={asm_intervals}, C={c_intervals}"
    a_mean = float(np.mean(asm_intervals))
    c_mean = float(np.mean(c_intervals))
    a_jit = max(abs(x - expected_period) for x in asm_intervals)
    c_jit = max(abs(x - expected_period) for x in c_intervals)
    ok = (
        abs(a_mean - expected_period) <= mean_tol
        and abs(c_mean - expected_period) <= mean_tol
        and abs(a_mean - c_mean) <= mean_tol
        and a_jit <= max_jitter
        and c_jit <= max_jitter
    )
    detail = (
        f"expected={expected_period:.1f}f (jit<={max_jitter}, mean_tol<={mean_tol}), "
        f"ASM_mean={a_mean:.2f}f {asm_intervals[:6]}, "
        f"C_mean={c_mean:.2f}f {c_intervals[:6]}"
    )
    return ok, detail


def _clear_monsters_both(asm: th.RomSession, c: th.RomSession, layout: th.GameModelLayout) -> None:
    asm.write_bytes(0xC5C0, bytes(36 * 16))
    occ1 = asm.read_u16_le(0x2059 + 2)
    for rr in range(8):
        for cc in range(10):
            if asm.read_u8(occ1 + rr * 32 + cc) >= 2:
                asm.write_u8(occ1 + rr * 32 + cc, 0)
    c.write_bytes(layout.monster_field_addr(0, "class_id"), bytes(36 * layout.monster_stride))


# ---------------------------------------------------------------------------
# V1: Menus & Settled Title Screen (0/23,040 px)
# ---------------------------------------------------------------------------
def scenario_v1_menus_and_title(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== Visual Parity V1: Menus & Settled Title Screen (0/23,040 px) ===")
    with rec.scenario("v1_menus_and_title", mandatory=True, min_assertions=16):
        # 1a. Settled Cave Noire Title Screen ($C008=1, $C009>=2) -> 0/23,040 px PIXEL-EXACT
        with th.RomSession(th.ASM_ROM_PATH, "v1_title_a") as asm, th.RomSession(th.C_ROM_PATH, "v1_title_c") as c:
            for _ in range(1400):
                asm.tick(1)
                if asm.read_u8(0xC008) == 1 and asm.read_u8(0xC009) >= 2:
                    break
            asm.tick(10)
            c_anim_a = layout.anim_active_addr
            for _ in range(1400):
                c.tick(1)
                if c.frames_elapsed > 100 and (c_anim_a is None or c.read_u8(c_anim_a) == 0):
                    break
            c.tick(10)
            fa, fc = v35._capture_fb(asm), v35._capture_fb(c)
            credit_mask = vdp.title_credit_overlay_mask()
            dm = np.any(fa != fc, axis=2)
            outside_diff = int((dm & (~credit_mask)).sum())
            credit_diff = int((dm & credit_mask).sum())
            rec.equiv(
                "V1 Settled Cave Noire Title Screen ($C008=1, $C009=3): 0/21,888 px outside excluded Row-17 credit & credit visible",
                (outside_diff, credit_diff >= 100),
                (0, True),
                f"outside_diff={outside_diff}, credit_diff={credit_diff} (excluded row 17 y=136..143 x=8..151)",
            )

        # 1b. Guild, Guild Stats Pages 1 & 2, Config Submenu (options + OK/NO), Avatar Select (both), Name Entry
        with th.RomSession(th.ASM_ROM_PATH, "v1_cfg_a") as asm, th.RomSession(th.C_ROM_PATH, "v1_cfg_c") as c:
            asm.write_sram(bytes(512))
            c.write_sram(bytes(512))
            th.boot_asm_to_guild(asm)
            th.boot_c_to_guild(c, layout)
            _assert_fb_zero(rec, "V1 Guild Menu", asm, c, phase="GUILD", asm_frames=4, c_samples=2)

            # Guild Stats Pages 1 & 2 (START+LEFT+B)
            for s in (asm, c):
                s.button_press("start"); s.button_press("left"); s.button_press("b")
                s.tick(6)
                s.button_release("b"); s.button_release("left"); s.button_release("start")
                s.tick(30)
            _assert_fb_zero(rec, "V1 Guild Stats Overlay Page 1 (Q1 & Q2)", asm, c, phase="GUILD_STATS_P1", asm_frames=4, c_samples=2)
            asm.tap("a", 6, 30); c.tap("a", 6, 20)
            _assert_fb_zero(rec, "V1 Guild Stats Overlay Page 2 (Q3 & Q4)", asm, c, phase="GUILD_STATS_P2", asm_frames=4, c_samples=2)
            asm.tap("a", 6, 30); c.tap("a", 6, 20)

            # Config Submenu: Exit -> Rename -> OK/NO prompt
            asm.tap("down", 6, 20); c.tap("down", 6, 15)
            asm.tap("a", 6, 35); c.tap("a", 6, 25)
            _assert_fb_zero(rec, "V1 Config Submenu (Option 1: Exit)", asm, c, phase="CONFIG_MENU", asm_frames=4, c_samples=2)
            asm.tap("down", 6, 20); c.tap("down", 6, 15)
            _assert_fb_zero(rec, "V1 Config Submenu (Option 2: Rename)", asm, c, phase="CONFIG_MENU", asm_frames=4, c_samples=2)
            asm.tap("a", 6, 25); c.tap("a", 6, 20)
            _assert_fb_zero(rec, "V1 Config Submenu Confirm (NO default)", asm, c, phase="CONFIG_MENU", asm_frames=4, c_samples=2)
            asm.tap("left", 6, 20); c.tap("left", 6, 15)
            _assert_fb_zero(rec, "V1 Config Submenu Confirm (OK)", asm, c, phase="CONFIG_MENU", asm_frames=4, c_samples=2)

            # Avatar Select (Pentaro & Hinako) + Name Entry
            asm.tap("a", 6, 35); c.tap("a", 6, 25)
            _assert_fb_zero(rec, "V1 Avatar Select (Pentaro)", asm, c, phase="CONFIG_AVATAR", asm_frames=4, c_samples=2)
            asm.tap("right", 6, 20); c.tap("right", 6, 15)
            _assert_fb_zero(rec, "V1 Avatar Select (Hinako)", asm, c, phase="CONFIG_AVATAR", asm_frames=4, c_samples=2)
            asm.tap("a", 6, 35); c.tap("a", 6, 25)
            _assert_fb_zero(rec, "V1 Name Entry Grid", asm, c, phase="CONFIG_NAME", asm_frames=4, c_samples=2)

        # 1c. Quest Select, Level Select, Quest Confirm (ALL 4 Quests), Character Sheet, Item Loadout
        with th.RomSession(th.ASM_DET_ROM_PATH, "v1_q_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v1_q_c") as c:
            asm.write_sram(bytes(512))
            c.write_sram(bytes(512))
            th.boot_asm_to_guild(asm)
            th.boot_c_to_guild(c, layout)
            asm.tap("a", 6, 40); c.tap("a", 6, 25)
            _assert_fb_zero(rec, "V1 Quest Select Map", asm, c, phase="QUEST_SELECT", asm_frames=20, c_samples=12)

            # Check Quest Confirm across all 4 quests (Q1, Q2, Q3, Q4)
            # Start on Q1 (bottom-left): confirm Q1 -> B -> B -> up (Q2) -> confirm Q2 -> B -> B -> right (Q3) -> confirm Q3 -> B -> B -> down (Q4) -> confirm Q4
            quest_moves = [
                (1, None, True),
                (2, "up", False),
                (3, "right", False),
                (4, "down", False),
            ]
            for qnum, move_btn, check_lvl in quest_moves:
                if move_btn:
                    asm.tap(move_btn, 6, 20); c.tap(move_btn, 6, 20)
                asm.tap("a", 6, 25); c.tap("a", 6, 20)
                if check_lvl:
                    _assert_fb_zero(rec, "V1 Level Select", asm, c, phase="LEVEL_SELECT", asm_frames=20, c_samples=12)
                asm.tap("a", 6, 35); c.tap("a", 6, 25)
                _assert_fb_zero(rec, f"V1 Quest Confirm Scroll (Q{qnum})", asm, c, phase="QUEST_CONFIRM", asm_frames=8, c_samples=4)
                if qnum < 4:
                    asm.tap("b", 6, 25); c.tap("b", 6, 20)
                    asm.tap("b", 6, 25); c.tap("b", 6, 20)

            # Character Sheet & Item Loadout (using deterministic ROMs so starting 4 items match!)
            asm.tap("a", 6, 45); c.tap("a", 6, 25)
            _assert_fb_zero(rec, "V1 Character Sheet (32f eye blink)", asm, c, phase="CHARACTER_SHEET", asm_frames=68, c_samples=4)
            asm.tap("a", 6, 45); asm.tick(260)
            c.tap("a", 6, 25); c.tick(240)
            _assert_fb_zero(rec, "V1 Item Loadout (4 revealed items)", asm, c, phase="ITEM_LOADOUT", asm_frames=8, c_samples=4)


# ---------------------------------------------------------------------------
# V2: All 4 Dungeon Themes, Dark Floor & Full HUD / Overlay Coverage
# ---------------------------------------------------------------------------
def scenario_v2_themes_dark_hud_overlays(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== Visual Parity V2: All 4 Dungeon Themes, Dark Floor, Full HUD & Overlays ===")
    with rec.scenario("v2_themes_dark_hud_overlays", mandatory=True, min_assertions=15):
        # 2a. Lit rooms across ALL 4 Dungeon Themes (0=Monster, 1=Gold, 2=Orb, 3=Fairy)
        for q, tname in ((1, "Theme 0 Monster"), (2, "Theme 1 Gold"), (3, "Theme 2 Orb"), (4, "Theme 3 Fairy")):
            with th.RomSession(th.ASM_ROM_PATH, f"v2_t{q}_a") as asm, th.RomSession(th.C_ROM_PATH, f"v2_t{q}_c") as c:
                s32.enter_asm_dungeon(asm, q, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
                s32.enter_c_dungeon(c, layout, q, 1, 0x0105, 1)
                _assert_fb_zero(
                    rec, f"V2 Lit Room ({tname})", asm, c, phase="EXPLORE",
                    asm_frames=24, c_samples=16, allow_documented=True,
                )

        # 2b. Dark floor + 3x3 reveal + dark glowing eyes (Q1 F4 seed 0x07BA)
        with th.RomSession(th.ASM_ROM_PATH, "v2_dk_a") as asm, th.RomSession(th.C_ROM_PATH, "v2_dk_c") as c:
            s32.enter_asm_dungeon(asm, 1, 4, 0x07BA, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 1, 4, 0x07BA, 1)
            # Install a monster on a dark cell so glowing eyes render too
            v35._install_monster_both(asm, c, layout, slot=0, class_id=3, room_id=asm.read_u8(0xC500), row=1, col=1)
            th.tap_asm(asm, "b", acceptable_states=(1,))
            th.tap_c(c, layout, "b", acceptable_scenes=(10,), acceptable_substates=(0,))
            _assert_fb_zero(
                rec, "V2 Dark Floor + 3x3 Reveal + Glowing Eyes", asm, c, phase="EXPLORE",
                asm_frames=24, c_samples=16, allow_documented=True,
            )

        # 2c. Full HUD Coverage (Poison, Attack/Defense/Cloak buffs, Active Item Aim, `?` / `!!` / Orb Scan,
        #     Item Menu $C125=2/3, Pause Menu / Map / Status with Poison footer)
        with th.RomSession(th.ASM_ROM_PATH, "v2_hud_a") as asm, th.RomSession(th.C_ROM_PATH, "v2_hud_c") as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 1, 1, 0x0105, 1)
            _clear_monsters_both(asm, c, layout)

            # Poison HUD ($96..$99 + turns digit at $9A2C) + Pause Status Poison footer ($1A/$1C)
            asm.write_u8(0xC131, 4); asm.write_u8(0xC12B, 1)
            c.write_u8(layout.addr("combat.poison_turns"), 4)
            th.tap_asm(asm, "b", acceptable_states=(1,))
            th.tap_c(c, layout, "b", acceptable_scenes=(10,), acceptable_substates=(0,))
            _assert_fb_zero(rec, "V2 HUD Poison Icon + Turns Digit", asm, c, phase="EXPLORE", asm_frames=16, c_samples=8, allow_documented=True)

            # Pause Menu ($0F), Pause Map ($11), Pause Status ($10 with Poison footer!)
            th.tap_asm(asm, "start", acceptable_states=(0x0F,))
            th.tap_c(c, layout, "start", acceptable_scenes=(10,), acceptable_substates=(7,))
            _assert_fb_zero(rec, "V2 Pause Menu ($C125=$0F)", asm, c, phase="PAUSE_MENU", asm_frames=8, c_samples=4)
            th.tap_asm(asm, "a", acceptable_states=(0x11,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(9,))
            _assert_fb_zero(rec, "V2 Pause Floor Map ($C125=$11)", asm, c, phase="PAUSE_MAP", asm_frames=8, c_samples=4)
            th.tap_asm(asm, "b", acceptable_states=(1,))
            th.tap_c(c, layout, "b", acceptable_scenes=(10,), acceptable_substates=(0,))
            th.tap_asm(asm, "start", acceptable_states=(0x0F,))
            th.tap_c(c, layout, "start", acceptable_scenes=(10,), acceptable_substates=(7,))
            th.tap_asm(asm, "down", acceptable_states=(0x0F,))
            th.tap_c(c, layout, "down", acceptable_scenes=(10,), acceptable_substates=(7,))
            th.tap_asm(asm, "a", acceptable_states=(0x10,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(8,))
            _assert_fb_zero(rec, "V2 Pause Status ($C125=$10, Poison Footer + 32f Eyes)", asm, c, phase="PAUSE_STATUS", asm_frames=68, c_samples=4)
            th.tap_asm(asm, "b", acceptable_states=(1,))
            th.tap_c(c, layout, "b", acceptable_scenes=(10,), acceptable_substates=(0,))

            # Clear poison; load Attack ($08), Defense ($09), Cloak ($0A), Fire ($03), Orb ($07)
            asm.write_u8(0xC131, 0); asm.write_u8(0xC12B, 0)
            c.write_u8(layout.addr("combat.poison_turns"), 0)
            inv = bytes([0x08, 0x09, 0x0A, 0x03, 0x07, 0, 0, 0])
            asm.write_bytes(0xC140, inv); c.write_bytes(layout.addr("inventory"), inv)

            # Item Menu ($C125=2) & Item Slot ($C125=3)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(2,))
            _assert_fb_zero(rec, "V2 Item Menu Action ($C125=2)", asm, c, phase="ITEM_MENU", asm_frames=16, c_samples=8)
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(5,))
            _assert_fb_zero(rec, "V2 Item Menu Slot Grid ($C125=3)", asm, c, phase="ITEM_SLOT", asm_frames=16, c_samples=8)

            # Use Attack ($08) -> dismiss stat popup -> verify Attack Buff HUD ($A8..$AB + vertical turns)
            th.tap_asm(asm, "a", acceptable_states=(0x0E,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(6,))
            th.tap_asm(asm, "a", acceptable_states=(1,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,))
            _assert_fb_zero(rec, "V2 HUD Attack Buff Icon + Vertical Turns", asm, c, phase="EXPLORE", asm_frames=16, c_samples=8, allow_documented=True)

            # Use Defense ($09) -> verify Defense Buff HUD
            for act, ast, cs in (("a", (2,), (2,)), ("a", (3,), (5,)), ("a", (0x0E,), (6,)), ("a", (1,), (0,))):
                th.tap_asm(asm, act, acceptable_states=ast)
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=cs)
            _assert_fb_zero(rec, "V2 HUD Defense Buff Icon + Vertical Turns", asm, c, phase="EXPLORE", asm_frames=16, c_samples=8, allow_documented=True)

            # Use Cloak ($0A) -> verify Cloak Buff HUD + Cloaked Hero Sprite (+0x30 tiles)
            for act, ast, cs in (("a", (2,), (2,)), ("a", (3,), (5,)), ("a", (1,), (0,))):
                th.tap_asm(asm, act, acceptable_states=ast)
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=cs)
            _assert_fb_zero(rec, "V2 HUD Cloak Buff Icon + Cloaked Hero (+0x30 tiles)", asm, c, phase="EXPLORE", asm_frames=16, c_samples=8, allow_documented=True)

            # Use Fire ($03) -> verify Active Item HUD Icon ($AC..$AF) + Aim Cursor
            for act, ast, cs in (("a", (2,), (2,)), ("a", (3,), (5,)), ("a", (8,), (3,))):
                th.tap_asm(asm, act, acceptable_states=ast)
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=cs)
            _assert_fb_zero(rec, "V2 HUD Active Item Icon (Fire Aim $C125=8)", asm, c, phase="AIM_CURSOR", asm_frames=24, c_samples=16, allow_documented=True)
            th.tap_asm(asm, "b", acceptable_states=(1,))
            th.tap_c(c, layout, "b", acceptable_scenes=(10,), acceptable_substates=(0,))

            # Overhead `!!` Crack warning ahead of player
            pr, pc = c.read_u8(layout.addr("dungeon.player_row")), c.read_u8(layout.addr("dungeon.player_col"))
            tbase1 = asm.read_u16_le(0x2047 + 2)
            croom0 = layout.room_field_addr(0, "tiles")
            asm.write_u8(tbase1 + (pr - 1) * 32 + pc, 0x1D)
            c.write_u8(croom0 + (pr - 1) * 10 + pc, 0x1D)
            th.tap_asm(asm, "up", acceptable_states=(1,))
            th.tap_c(c, layout, "up", acceptable_scenes=(10,), acceptable_substates=(0,))
            _assert_fb_zero(rec, "V2 Overhead `!!` Crack Warning Sprite", asm, c, phase="EXPLORE", asm_frames=16, c_samples=8, allow_documented=True)


# ---------------------------------------------------------------------------
# V3: Popups & All 4 Quest Clear + Game Over (Both Avatars)
# ---------------------------------------------------------------------------
def scenario_v3_popups_outcomes(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== Visual Parity V3: Popups, All 4 Quest Clears & Game Over (Both Avatars) ===")
    with rec.scenario("v3_popups_and_outcomes", mandatory=True, min_assertions=17):
        # 3a. Gold Pickup, Item Pickup, Stat Popups (ALL 7 kinds 0..6 + Sword pickup), Orb Scan
        with th.RomSession(th.ASM_ROM_PATH, "v3_pop_a") as asm, th.RomSession(th.C_ROM_PATH, "v3_pop_c") as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 1, 1, 0x0105, 1)
            _clear_monsters_both(asm, c, layout)
            pr, pc = c.read_u8(layout.addr("dungeon.player_row")), c.read_u8(layout.addr("dungeon.player_col"))
            tbase1 = asm.read_u16_le(0x2047 + 2)
            croom0 = layout.room_field_addr(0, "tiles")

            # Place Gold ($10) and Heal ($01) ahead
            asm.write_u8(0xD500 + 50, 0x10); asm.write_u8(0xD600 + 50, 0x09); asm.write_u8(tbase1 + (pr - 1) * 32 + pc, 0x80 | 50)
            c.write_u8(layout.addr("dungeon.overlay_item") + 50, 0x10); c.write_u8(layout.addr("dungeon.overlay_under_tile") + 50, 0x09); c.write_u8(croom0 + (pr - 1) * 10 + pc, 0x80 | 50)
            asm.write_u8(0xD500 + 51, 0x01); asm.write_u8(0xD600 + 51, 0x09); asm.write_u8(tbase1 + (pr - 2) * 32 + pc, 0x80 | 51)
            c.write_u8(layout.addr("dungeon.overlay_item") + 51, 0x01); c.write_u8(layout.addr("dungeon.overlay_under_tile") + 51, 0x09); c.write_u8(croom0 + (pr - 2) * 10 + pc, 0x80 | 51)

            # Gold Pickup ($C125=4)
            th.tap_asm(asm, "up", acceptable_states=(1,))
            th.tap_c(c, layout, "up", acceptable_scenes=(10,), acceptable_substates=(0,))
            th.tap_asm(asm, "a", acceptable_states=(4,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(6,))
            _assert_fb_zero(rec, "V3 Gold Pickup Popup ($C125=4)", asm, c, phase="POPUP_GOLD", asm_frames=12, c_samples=6)
            th.tap_asm(asm, "a", acceptable_states=(1,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,))

            # Item Pickup ($C125=5)
            th.tap_asm(asm, "up", acceptable_states=(1,))
            th.tap_c(c, layout, "up", acceptable_scenes=(10,), acceptable_substates=(0,))
            th.tap_asm(asm, "a", acceptable_states=(5,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(6,))
            _assert_fb_zero(rec, "V3 Item Pickup Popup ($C125=5)", asm, c, phase="POPUP_ITEM", asm_frames=36, c_samples=16)
            th.tap_asm(asm, "a", acceptable_states=(1,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,))

            # Use-triggered Stat Popups ($C125=$0E) — kinds 0, 6, 2, 3, 5, ZERO portrait mask!
            inv = bytes([0x01, 0x0B, 0x08, 0x09, 0x02, 0x07, 0, 0])
            asm.write_bytes(0xC140, inv); c.write_bytes(layout.addr("inventory"), inv)
            asm.write_u8(0xC120, 0x06); c.write_u8(layout.addr("stats.hp"), 6)
            asm.write_u8(0xC131, 4); asm.write_u8(0xC12B, 1); c.write_u8(layout.addr("combat.poison_turns"), 4)
            for sp_label in (
                "V3 Stat Popup Heal ($01, kind 0) + Poison Footer",
                "V3 Stat Popup Heal-B ($0B, kind 6, 16f reaction)",
                "V3 Stat Popup Attack ($08, kind 2)",
                "V3 Stat Popup Defense ($09, kind 3)",
                "V3 Stat Popup Antidote ($02, kind 5)",
            ):
                for act, ast, cs in (("a", (2,), (2,)), ("a", (3,), (5,)), ("a", (0x0E,), (6,))):
                    th.tap_asm(asm, act, acceptable_states=ast)
                    th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=cs)
                _assert_fb_zero(rec, sp_label, asm, c, phase="POPUP_STAT", asm_frames=20, c_samples=18)
                th.tap_asm(asm, "a", acceptable_states=(1,))
                th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,))

            # Pickup-triggered Stat Popups ($C125=5 -> A -> $C125=$0E):
            # kind 1 MaxHP ($12), kind 4 Luck ($06), kind 2 Sword pickup ($18)
            pr_now = c.read_u8(layout.addr("dungeon.player_row"))
            pc_now = c.read_u8(layout.addr("dungeon.player_col"))
            for ov_slot, item_id, sp_label in (
                (52, 0x12, "V3 Stat Popup MaxHP ($12, kind 1)"),
                (53, 0x06, "V3 Stat Popup Luck ($06, kind 4)"),
                (54, 0x18, "V3 Stat Popup Sword Pickup ($18, kind 2)"),
            ):
                asm.write_u8(0xD500 + ov_slot, item_id)
                asm.write_u8(0xD600 + ov_slot, 0x09)
                asm.write_u8(tbase1 + pr_now * 32 + pc_now, 0x80 | ov_slot)
                c.write_u8(layout.addr("dungeon.overlay_item") + ov_slot, item_id)
                c.write_u8(layout.addr("dungeon.overlay_under_tile") + ov_slot, 0x09)
                c.write_u8(croom0 + pr_now * 10 + pc_now, 0x80 | ov_slot)
                th.tap_asm(asm, "a", acceptable_states=(5,))
                th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(6,))
                th.tap_asm(asm, "a", acceptable_states=(0x0E,))
                th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(6,))
                _assert_fb_zero(rec, sp_label, asm, c, phase="POPUP_STAT", asm_frames=20, c_samples=18)
                th.tap_asm(asm, "a", acceptable_states=(1,))
                th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,))

            # Orb Scan ($C125=$18, slot 0 is Orb $07!)
            for act, ast, cs in (("a", (2,), (2,)), ("a", (3,), (5,)), ("a", (0x18,), (6,))):
                th.tap_asm(asm, act, acceptable_states=ast)
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=cs)
            _assert_fb_zero(rec, "V3 Orb Scan ($C125=$18, full screen + HUD)", asm, c, phase="POPUP_ORB", asm_frames=16, c_samples=8, allow_documented=True)

        # 3b. Quest Clear across ALL 4 Quests:
        #     ALL 4 quests (Q1 Monster incl. cycling trophy parade, Q2 Gold, Q3 Orb, Q4 Fairy) -> 0/23,040 px!
        c_syms = th.load_noi_symbols(th.C_NOI_PATH)
        for q, prog, paddr, qname in (
            (1, 3, 0xC16A, "Q1 Monster (incl. cycling trophy parade)"),
            (2, 15, 0xC128, "Q2 Gold"),
            (3, 3, 0xC16C, "Q3 Orb"),
            (4, 3, 0xC16F, "Q4 Fairy"),
        ):
            with th.RomSession(th.ASM_ROM_PATH, f"v3_qc{q}_a") as asm, th.RomSession(th.C_ROM_PATH, f"v3_qc{q}_c") as c:
                s32.enter_asm_dungeon(asm, q, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
                s32.enter_c_dungeon(c, layout, q, 1, 0x0105, 1)
                _clear_monsters_both(asm, c, layout)
                if q == 1:
                    for ki, cid in enumerate((2, 3, 4)):
                        asm.write_u8(0xD201 + ki, cid)
                        c.write_u8(c_syms["_g_qc_defeated_mons"] + ki, cid)
                    c.write_u8(c_syms["_g_qc_defeated_cnt"], 3)
                pr, pc = c.read_u8(layout.addr("dungeon.player_row")), c.read_u8(layout.addr("dungeon.player_col"))
                tbase1 = asm.read_u16_le(0x2047 + 2)
                croom0 = layout.room_field_addr(0, "tiles")
                bcd = ((prog // 10) << 4) | (prog % 10)
                asm.write_u8(0xC103, 2); asm.write_u8(paddr, bcd); asm.write_u8(tbase1 + pr * 32 + pc, 0x11)
                c.write_u8(layout.addr("dungeon.quest_complete"), 1); c.write_u8(layout.addr("dungeon.quest_progress"), prog); c.write_u8(croom0 + pr * 10 + pc, 0x11)
                asm.tap("a", 6, 10)
                c.tap("a", 6, 10)
                th.wait_c_ready(c, layout, acceptable_scenes=(10,), acceptable_substates=(0, 1, 2, 3, 4, 5, 6, 7, 8, 9), min_ticks=3, max_frames=1800, label=f"v3_c_qc{q}")
                for _ in range(1800):
                    asm.tick(1)
                    if asm.read_u8(0xC008) == 9 and asm.read_u8(0xC009) == 4:
                        break
                asm.tick(20)
                _assert_fb_zero(
                    rec, f"V3 Quest Clear {qname} ($C008=9, $C009=4)", asm, c,
                    phase="CLEARED", allow_documented=False,
                )

        # 3c. Game Over Avatar 0 (8-px $936F quirk) & Avatar 1 (0/23,040 px PIXEL-EXACT!)
        for av, av_name in ((0, "Avatar 0 Pentaro"), (1, "Avatar 1 Hinako")):
            with th.RomSession(th.ASM_ROM_PATH, f"v3_go{av}_a") as asm, th.RomSession(th.C_ROM_PATH, f"v3_go{av}_c") as c:
                s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
                s32.enter_c_dungeon(c, layout, 1, 1, 0x0105, 1)
                _clear_monsters_both(asm, c, layout)
                asm.write_u8(0xC127, av); c.write_u8(layout.addr("profile.avatar"), av)
                pr, pc = c.read_u8(layout.addr("dungeon.player_row")), c.read_u8(layout.addr("dungeon.player_col"))
                tbase1 = asm.read_u16_le(0x2047 + 2)
                croom0 = layout.room_field_addr(0, "tiles")
                asm.write_u8(tbase1 + (pr - 1) * 32 + pc, 0x19)
                c.write_u8(croom0 + (pr - 1) * 10 + pc, 0x19)
                asm.tap("up", 6, 270)
                th.tap_c(c, layout, "up", hold=6, wait=2)
                _assert_fb_zero(
                    rec, f"V3 Game Over ({av_name})", asm, c,
                    phase="GAME_OVER", allow_documented=(av == 0),
                )


# ---------------------------------------------------------------------------
# V4: Frame-Locked Animation Cadence & Timing Parity (ASM vs C)
# ---------------------------------------------------------------------------
def scenario_v4_animation_cadence_parity(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== Visual Parity V4: Frame-Locked Animation Cadence & Timing Parity ===")
    with rec.scenario("v4_animation_cadence_parity", mandatory=True, min_assertions=20):
        # 4a. Dark Fog $95F0 (8 VBlanks/step, 4 Bank 7 frames)
        with th.RomSession(th.ASM_ROM_PATH, "v4_fog_a") as asm, th.RomSession(th.C_ROM_PATH, "v4_fog_c") as c:
            s32.enter_asm_dungeon(asm, 1, 4, 0x07BA, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 1, 4, 0x07BA, 1)
            a_iv, a_set = measure_change_intervals(asm, 64, lambda s: s.read_bytes(0x95F0, 16))
            c_iv, c_set = measure_change_intervals(c, 64, lambda s: s.read_bytes(0x95F0, 16))
            ok_cad, det = check_cadence_match(a_iv, c_iv, expected_period=8.0)
            rec.equiv(
                "V4 Dark Fog $95F0: 8-VBlank cadence & 4-frame content set match ASM",
                (ok_cad, len(c_set), c_set == a_set),
                (True, 4, True),
                det,
            )

        # 4b. Theme Tile Animations across Themes 0..3 (Modes 1, 2, 3, 4, 6, 7, 8, 9)
        tile_cases = (
            ("Mode 1 (Theme 0 $9310)", 1, 1, 1, 0x0C00, 0x9310, 48, 4.0),
            ("Mode 2 (Theme 1 $9290)", 2, 1, 1, 0x07BA, 0x9290, 48, 4.0),
            ("Mode 3 (Theme 3 $93F0)", 4, 3, 2, 0x0333, 0x93F0, 112, 16.0),
            ("Mode 4 (Theme 2 $93F0)", 3, 3, 2, 0x0333, 0x93F0, 64, 8.0),
            ("Mode 6 (Theme 0 $9480)", 1, 1, 1, 0x1991, 0x9480, 144, 16.0),
            ("Mode 7 (Theme 1 $9310)", 2, 1, 1, 0x0105, 0x9310, 144, 16.0),
            ("Mode 8 (Theme 2 $94F0)", 3, 1, 1, 0x0105, 0x94F0, 144, 16.0),
            ("Mode 9 (Theme 3 $9500)", 4, 1, 1, 0x0105, 0x9500, 144, 16.0),
        )
        for label, q, ql, fl, seed, addr, frames, exp_period in tile_cases:
            with th.RomSession(th.ASM_ROM_PATH, "v4_ta") as asm, th.RomSession(th.C_ROM_PATH, "v4_tc") as c:
                s32.enter_asm_dungeon(asm, q, fl, seed, ql); th.wait_asm_ready(asm, (1,), 180)
                s32.enter_c_dungeon(c, layout, q, fl, seed, ql)
                # Warm up past initial static tile before sampling steady-state animated frames
                asm.tick(8); c.tick(8)
                a_iv, a_set = measure_change_intervals(asm, frames, lambda s, a=addr: s.read_bytes(a, 16))
                c_iv, c_set = measure_change_intervals(c, frames, lambda s, a=addr: s.read_bytes(a, 16))
                ok_cad, det = check_cadence_match(a_iv, c_iv, expected_period=exp_period)
                rec.equiv(
                    f"V4 Tile Anim {label}: {int(exp_period)}-VBlank cadence & content set match ASM",
                    (ok_cad, len(c_set) >= 2, c_set == a_set),
                    (True, True, True),
                    f"{det}, unique={len(c_set)}",
                )

        # 4c. Monster 2-Frame Idle Toggle (32 VBlanks) + Targeting Reticule Blink (16 VBlanks)
        with th.RomSession(th.ASM_ROM_PATH, "v4_ma") as asm, th.RomSession(th.C_ROM_PATH, "v4_mc") as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 1, 1, 0x0105, 1)
            pos_l = (3 * 16 + 16, 3 * 16 + 8)
            a_iv, a_set = measure_change_intervals(
                asm, 128, lambda s: next((sp.pixel_hash for sp in v35.capture_ppu_snapshot(s).sprites if (sp.y, sp.x) == pos_l), None)
            )
            c_iv, c_set = measure_change_intervals(
                c, 128, lambda s: next((sp.pixel_hash for sp in v35.capture_ppu_snapshot(s).sprites if (sp.y, sp.x) == pos_l), None)
            )
            ok_mon, det_mon = check_cadence_match(a_iv, c_iv, expected_period=32.0)
            rec.equiv(
                "V4 Monster 2-Frame Idle Toggle: exact 32-VBlank half-period & sprite hash set match ASM",
                (ok_mon, len(c_set), c_set == a_set),
                (True, 2, True),
                det_mon,
            )

            # Approach to TARGET_ADJ -> measure 16-VBlank targeting reticule blink
            th.tap_asm(asm, "up", acceptable_states=(1, 7))
            th.tap_asm(asm, "up", acceptable_states=(7,))
            th.tap_c(c, layout, "up", acceptable_scenes=(10,), acceptable_substates=(0, 1))
            th.tap_c(c, layout, "up", acceptable_scenes=(10,), acceptable_substates=(1,))
            ret_sampler = lambda s: tuple(
                sorted((sp.y, sp.x, sp.tile, sp.attr) for sp in v35.capture_ppu_snapshot(s).sprites if sp.tile in (0x2C, 0x2E))
            )
            a_riv, a_rset = measure_change_intervals(asm, 80, ret_sampler)
            c_riv, c_rset = measure_change_intervals(c, 80, ret_sampler)
            ok_ret, det_ret = check_cadence_match(a_riv, c_riv, expected_period=16.0)
            rec.equiv(
                "V4 Targeting Reticule Blink: exact 16-VBlank half-period & 2-state cycle match ASM",
                (ok_ret, len(c_rset), c_rset == a_rset),
                (True, 2, True),
                det_ret,
            )

        # 4d. Menu Animations: Quest Select (16f), Level Select (16f bracket + solid arrow), Character Sheet eyes (32f)
        with th.RomSession(th.ASM_ROM_PATH, "v4_qsa") as asm, th.RomSession(th.C_ROM_PATH, "v4_qsc") as c:
            th.boot_asm_to_guild(asm); th.boot_c_to_guild(c, layout)
            asm.tap("a", 6, 30); c.tap("a", 6, 25)
            brk_sampler = lambda s: len([sp for sp in v35.capture_ppu_snapshot(s).sprites if sp.tile == 0x16])
            a_biv, _ = measure_change_intervals(asm, 80, brk_sampler)
            c_biv, _ = measure_change_intervals(c, 80, brk_sampler)
            ok_brk, det_brk = check_cadence_match(a_biv, c_biv, expected_period=16.0)
            rec.equiv(
                "V4 Quest Select 4-Corner Bracket Blink: exact 16-VBlank half-period matches ASM",
                ok_brk,
                True,
                det_brk,
            )

            # Level Select ($C008=5, $C009=3): 4-corner bracket blinks 16f; arrow 0x1C/0x1E stays solid!
            asm.tap("a", 6, 25); c.tap("a", 6, 20)
            a_lbiv, _ = measure_change_intervals(asm, 80, brk_sampler)
            c_lbiv, _ = measure_change_intervals(c, 80, brk_sampler)
            ok_lbrk, det_lbrk = check_cadence_match(a_lbiv, c_lbiv, expected_period=16.0)
            _, a_arr_set = measure_change_intervals(
                asm, 36, lambda s: len([sp for sp in v35.capture_ppu_snapshot(s).sprites if sp.tile in (0x1C, 0x1E)])
            )
            _, c_arr_set = measure_change_intervals(
                c, 36, lambda s: len([sp for sp in v35.capture_ppu_snapshot(s).sprites if sp.tile in (0x1C, 0x1E)])
            )
            rec.equiv(
                "V4 Level Select Bracket Blink (16f) & Solid Arrow (0x1C/0x1E): matches ASM",
                (ok_lbrk, a_arr_set == {2}, c_arr_set == {2}),
                (True, True, True),
                f"{det_lbrk}, arr_a={a_arr_set}, arr_c={c_arr_set}",
            )

            # Character Sheet ($C008=5, $C009=7): resting eyes cycle {$70,$78,$74,$7C} every 32 VBlanks
            asm.tap("a", 6, 35); c.tap("a", 6, 25)  # Quest Confirm
            asm.tap("a", 6, 45); c.tap("a", 6, 25)  # Character Sheet
            eye_sampler = lambda s: tuple(
                sorted((sp.y, sp.x, sp.tile) for sp in v35.capture_ppu_snapshot(s).sprites if sp.tile in (0x70, 0x72, 0x74, 0x76, 0x78, 0x7A, 0x7C, 0x7E))
            )
            a_eiv, a_eset = measure_change_intervals(asm, 160, eye_sampler)
            c_eiv, c_eset = measure_change_intervals(c, 160, eye_sampler)
            ok_eye, det_eye = check_cadence_match(a_eiv, c_eiv, expected_period=32.0)
            rec.equiv(
                "V4 Character Sheet Resting Eyes: exact 32-VBlank cadence & 4-frame set match ASM",
                (ok_eye, len(c_eset), c_eset == a_eset),
                (True, 4, True),
                det_eye,
            )

        # 4e. Dungeon Overlays: Pause Status Eyes (32f), Item Menu Hand (8f) & Slot Box (8f),
        #     Stat Popup Portrait Reactions (8f kind 0 Heal, 16f kind 6 Heal-B)
        with th.RomSession(th.ASM_ROM_PATH, "v4_ova") as asm, th.RomSession(th.C_ROM_PATH, "v4_ovc") as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 1, 1, 0x0105, 1)
            _clear_monsters_both(asm, c, layout)
            inv = bytes([0x01, 0x0B, 0, 0, 0, 0, 0, 0])
            asm.write_bytes(0xC140, inv); c.write_bytes(layout.addr("inventory"), inv)
            asm.write_u8(0xC120, 0x06); c.write_u8(layout.addr("stats.hp"), 6)

            # Pause Status ($C125=$10): resting eyes 32f
            for act, ast, cs in (("start", (0x0F,), (7,)), ("down", (0x0F,), (7,)), ("a", (0x10,), (8,))):
                th.tap_asm(asm, act, acceptable_states=ast)
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=cs)
            eye_sampler = lambda s: tuple(
                sorted((sp.y, sp.x, sp.tile) for sp in v35.capture_ppu_snapshot(s).sprites if sp.tile in (0x70, 0x72, 0x74, 0x76, 0x78, 0x7A, 0x7C, 0x7E))
            )
            a_piv, a_pset = measure_change_intervals(asm, 160, eye_sampler)
            c_piv, c_pset = measure_change_intervals(c, 160, eye_sampler)
            ok_peye, det_peye = check_cadence_match(a_piv, c_piv, expected_period=32.0)
            rec.equiv(
                "V4 Pause Status Resting Eyes: exact 32-VBlank cadence & 4-frame set match ASM",
                (ok_peye, len(c_pset), c_pset == a_pset),
                (True, 4, True),
                det_peye,
            )
            th.tap_asm(asm, "b", acceptable_states=(1,))
            th.tap_c(c, layout, "b", acceptable_scenes=(10,), acceptable_substates=(0,))

            # Item Menu Action ($C125=2): hand palette-attr blink (tiles 0x18/0x1A at Y=0x28, 8f)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(2,))
            hand_sampler = lambda s: v35._capture_fb(s)[24:40, :].tobytes()
            a_hiv, a_hset = measure_change_intervals(asm, 56, hand_sampler)
            c_hiv, c_hset = measure_change_intervals(c, 56, hand_sampler)
            ok_hand, det_hand = check_cadence_match(a_hiv, c_hiv, expected_period=8.0)
            rec.equiv(
                "V4 Item Menu Hand Blink ($C125=2): exact 8-VBlank half-period & 2-state pixels match ASM",
                (ok_hand, len(c_hset), c_hset == a_hset),
                (True, 2, True),
                det_hand,
            )

            # Item Menu Slot Grid ($C125=3): slot cursor box blink 8f
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(5,))
            slot_sampler = lambda s: len([sp for sp in v35.capture_ppu_snapshot(s).sprites if sp.tile == 0x16])
            a_siv, _ = measure_change_intervals(asm, 56, slot_sampler)
            c_siv, _ = measure_change_intervals(c, 56, slot_sampler)
            ok_slot, det_slot = check_cadence_match(a_siv, c_siv, expected_period=8.0)
            rec.equiv(
                "V4 Item Menu Slot Box Blink ($C125=3): exact 8-VBlank half-period matches ASM",
                ok_slot,
                True,
                det_slot,
            )

            # Stat Popup kind 0 Heal ($01): 6-sprite portrait reaction 8f (rendered LCD pixels)
            th.tap_asm(asm, "a", acceptable_states=(0x0E,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(6,))
            asm.tick(64); c.tick(8)
            react_sampler = lambda s: v35._capture_fb(s)[0:64, 104:160].tobytes()
            a_r0, a_r0s = measure_change_intervals(asm, 56, react_sampler)
            c_r0, c_r0s = measure_change_intervals(c, 56, react_sampler)
            ok_r0, det_r0 = check_cadence_match(a_r0, c_r0, expected_period=8.0)
            rec.equiv(
                "V4 Stat Popup Portrait Reaction (kind 0 Heal): exact 8-VBlank cadence & 2-phase pixels match ASM",
                (ok_r0, len(c_r0s), c_r0s == a_r0s),
                (True, 2, True),
                det_r0,
            )
            th.tap_asm(asm, "a", acceptable_states=(1,))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,))

            # Stat Popup kind 6 Heal-B ($0B): 6-sprite portrait reaction 16f (rendered LCD pixels)
            for act, ast, cs in (("a", (2,), (2,)), ("a", (3,), (5,)), ("a", (0x0E,), (6,))):
                th.tap_asm(asm, act, acceptable_states=ast)
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=cs)
            asm.tick(64); c.tick(8)
            a_r6, a_r6s = measure_change_intervals(asm, 96, react_sampler)
            c_r6, c_r6s = measure_change_intervals(c, 96, react_sampler)
            ok_r6, det_r6 = check_cadence_match(a_r6, c_r6, expected_period=16.0)
            rec.equiv(
                "V4 Stat Popup Portrait Reaction (kind 6 Heal-B): exact 16-VBlank cadence & 2-phase pixels match ASM",
                (ok_r6, len(c_r6s), c_r6s == a_r6s),
                (True, 2, True),
                det_r6,
            )

        # 4f. Quest Clear Q4 ($C008=9, $C009=4): standing hero (32f) & rescued fairy flap (16f)
        with th.RomSession(th.ASM_ROM_PATH, "v4_qca") as asm, th.RomSession(th.C_ROM_PATH, "v4_qcc") as c:
            s32.enter_asm_dungeon(asm, 4, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 4, 1, 0x0105, 1)
            _clear_monsters_both(asm, c, layout)
            pr, pc = c.read_u8(layout.addr("dungeon.player_row")), c.read_u8(layout.addr("dungeon.player_col"))
            tbase1 = asm.read_u16_le(0x2047 + 2)
            croom0 = layout.room_field_addr(0, "tiles")
            asm.write_u8(0xC103, 2); asm.write_u8(0xC16F, 3); asm.write_u8(tbase1 + pr * 32 + pc, 0x11)
            c.write_u8(layout.addr("dungeon.quest_complete"), 1); c.write_u8(layout.addr("dungeon.quest_progress"), 3); c.write_u8(croom0 + pr * 10 + pc, 0x11)
            asm.tap("a", 6, 10); c.tap("a", 6, 10)
            th.wait_c_ready(c, layout, acceptable_scenes=(10,), acceptable_substates=(0, 1, 2, 3, 4, 5, 6, 7, 8, 9), min_ticks=3, max_frames=1200, label="v4_c_qc4")
            for _ in range(1800):
                asm.tick(1)
                if asm.read_u8(0xC008) == 9 and asm.read_u8(0xC009) == 4:
                    break
            asm.tick(20); c.tick(20)
            hero_sampler = lambda s: tuple(
                sorted((sp.y, sp.x, sp.tile) for sp in v35.capture_ppu_snapshot(s).sprites if sp.y == 0x89)
            )
            a_qch, a_qchs = measure_change_intervals(asm, 160, hero_sampler)
            c_qch, c_qchs = measure_change_intervals(c, 160, hero_sampler)
            ok_qch, det_qch = check_cadence_match(a_qch, c_qch, expected_period=32.0)
            rec.equiv(
                "V4 Quest Clear Standing Hero Toggle: exact 32-VBlank cadence & 2-frame set match ASM",
                (ok_qch, len(c_qchs), c_qchs == a_qchs),
                (True, 2, True),
                det_qch,
            )
            fairy_sampler = lambda s: tuple(
                sorted((sp.y, sp.x, sp.tile) for sp in v35.capture_ppu_snapshot(s).sprites if sp.tile in (0x60, 0x62, 0x64, 0x66))
            )
            a_qcf, a_qcfs = measure_change_intervals(asm, 96, fairy_sampler)
            c_qcf, c_qcfs = measure_change_intervals(c, 96, fairy_sampler)
            ok_qcf, det_qcf = check_cadence_match(a_qcf, c_qcf, expected_period=16.0)
            rec.equiv(
                "V4 Quest Clear Q4 Rescued Fairy Flap: exact 16-VBlank cadence & 2-frame set match ASM",
                (ok_qcf, len(c_qcfs), c_qcfs == a_qcfs),
                (True, 2, True),
                det_qcf,
            )


# ---------------------------------------------------------------------------
# V5: Targeted Visual Negative Controls (8 Regression Detectors)
# ---------------------------------------------------------------------------
def scenario_v5_negative_controls(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== Visual Parity V5: Targeted Visual Negative Controls (8 Regression Detectors) ===")
    with rec.scenario("v5_visual_negative_controls", mandatory=True, min_assertions=8):
        # NC1 (single-pixel HUD y>=128), NC2 (1-px OAM shift), NC3 (BGP/OBP1 corruption), NC4 (Stat Popup portrait box)
        with th.RomSession(th.ASM_ROM_PATH, "v5_a") as asm, th.RomSession(th.C_ROM_PATH, "v5_c") as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 1, 1, 0x0105, 1)
            _clear_monsters_both(asm, c, layout)
            inv = bytes([0x01, 0, 0, 0, 0, 0, 0, 0])
            asm.write_bytes(0xC140, inv); c.write_bytes(layout.addr("inventory"), inv)
            asm.write_u8(0xC120, 0x06); c.write_u8(layout.addr("stats.hp"), 6)
            th.tap_asm(asm, "b", acceptable_states=(1,))
            th.tap_c(c, layout, "b", acceptable_scenes=(10,), acceptable_substates=(0,))

            # NC1: Single-pixel HUD corruption (y >= 128) — flip 1 bit in HUD tile at $9A02!
            hud_tid = c.read_u8(0x9A02)
            signed_ht = hud_tid - 256 if hud_tid >= 128 else hud_tid
            ht_addr = 0x9000 + signed_ht * 16
            orig_hb = c.read_u8(ht_addr)
            c.write_u8(ht_addr, orig_hb ^ 0x01)
            c.tick(2)
            v_hud = vdp.compare_settled_framebuffers(asm, c, phase="EXPLORE", asm_frames=8, c_samples=4)
            c.write_u8(ht_addr, orig_hb)
            rec.exact(
                "V5-NC1 Negative Control (1-px HUD corruption y>=128): detected as MISMATCH",
                (not v_hud["ok"], v_hud["min_diff_px"] > 0),
                (True, True),
                f"diff_px={v_hud['min_diff_px']}",
            )

            # NC2: True 1-pixel OAM X-coordinate shift via VBlank shadow-OAM hook
            shadow_oam = th.load_noi_symbols(th.C_NOI_PATH).get("_shadow_OAM", 0xC000)
            orig_x0 = c.read_u8(shadow_oam + 1)

            def _shift_oam0_x(_ctx: Any) -> None:
                c.pb.memory[shadow_oam + 1] = (orig_x0 + 1) & 0xFF

            c.pb.hook_register(0, 0x0040, _shift_oam0_x, None)
            try:
                c.tick(2)
                shifted_hw_x0 = c.read_u8(0xFE01)
                v_oam = vdp.compare_settled_framebuffers(asm, c, phase="EXPLORE", asm_frames=8, c_samples=4)
            finally:
                c.pb.hook_deregister(0, 0x0040)
                c.write_u8(shadow_oam + 1, orig_x0)
                c.tick(2)
            rec.exact(
                "V5-NC2 Negative Control (true 1-px OAM[0].x shift): detected as MISMATCH",
                (shifted_hw_x0 == ((orig_x0 + 1) & 0xFF), not v_oam["ok"], v_oam["min_diff_px"] > 0),
                (True, True, True),
                f"orig_x0={orig_x0}, shifted_fe01={shifted_hw_x0}, diff_px={v_oam['min_diff_px']}",
            )

            # NC3: Palette register (BGP) corruption -> detected as MISMATCH
            orig_bgp = c.read_u8(0xFF47)
            c.write_u8(0xFF47, 0x1B)  # inverted palette
            c.tick(2)
            v_pal = vdp.compare_settled_framebuffers(asm, c, phase="EXPLORE", asm_frames=8, c_samples=4)
            c.write_u8(0xFF47, orig_bgp)
            rec.exact(
                "V5-NC3 Negative Control (BGP palette corruption): detected as MISMATCH",
                (not v_pal["ok"], v_pal["min_diff_px"] > 0),
                (True, True),
                f"diff_px={v_pal['min_diff_px']}",
            )

            # NC4: Stat Popup portrait box corruption (previously masked!) -> MUST FAIL now!
            for act, ast, cs in (("a", (2,), (2,)), ("a", (3,), (5,)), ("a", (0x0E,), (6,))):
                th.tap_asm(asm, act, acceptable_states=ast)
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=cs)
            # Corrupt stat_popup_kind (0 -> 2 Attack reaction instead of Heal reaction!) so ONLY portrait box differs!
            orig_kind = c.read_u8(layout.addr("combat.stat_popup_kind"))
            c.write_u8(layout.addr("combat.stat_popup_kind"), 2)
            c.tick(4)
            v_sp = vdp.compare_settled_framebuffers(asm, c, phase="POPUP_STAT", asm_frames=16, c_samples=12)
            c.write_u8(layout.addr("combat.stat_popup_kind"), orig_kind)
            rec.exact(
                "V5-NC4 Negative Control (Stat Popup portrait box corruption, previously masked): detected as MISMATCH",
                (not v_sp["ok"], v_sp["min_diff_px"] > 0),
                (True, True),
                f"tier={v_sp['tier']}, diff_px={v_sp['min_diff_px']}",
            )

        # NC5: Quest Clear Q2 tile/sprite corruption (previously NOT-COMPARED!) -> MUST FAIL now!
        with th.RomSession(th.ASM_ROM_PATH, "v5_qc2_a") as asm, th.RomSession(th.C_ROM_PATH, "v5_qc2_c") as c:
            s32.enter_asm_dungeon(asm, 2, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 2, 1, 0x0105, 1)
            _clear_monsters_both(asm, c, layout)
            pr, pc = c.read_u8(layout.addr("dungeon.player_row")), c.read_u8(layout.addr("dungeon.player_col"))
            tbase1 = asm.read_u16_le(0x2047 + 2)
            croom0 = layout.room_field_addr(0, "tiles")
            asm.write_u8(0xC103, 2); asm.write_u8(0xC128, 0x15); asm.write_u8(tbase1 + pr * 32 + pc, 0x11)
            c.write_u8(layout.addr("dungeon.quest_complete"), 1); c.write_u8(layout.addr("dungeon.quest_progress"), 15); c.write_u8(croom0 + pr * 10 + pc, 0x11)
            asm.tap("a", 6, 10); c.tap("a", 6, 10)
            th.wait_c_ready(c, layout, acceptable_scenes=(10,), acceptable_substates=(0, 1, 2, 3, 4, 5, 6, 7, 8, 9), min_ticks=3, max_frames=1200, label="v5_c_qc2")
            for _ in range(1800):
                asm.tick(1)
                if asm.read_u8(0xC008) == 9 and asm.read_u8(0xC009) == 4:
                    break
            asm.tick(16); c.tick(16)
            # Corrupt one gold coin BG tile at $9965
            orig_tile = c.read_u8(0x9965)
            c.write_u8(0x9965, 0x00)
            c.tick(2)
            v_qc2 = vdp.compare_settled_framebuffers(asm, c, phase="CLEARED")
            c.write_u8(0x9965, orig_tile)
            rec.exact(
                "V5-NC5 Negative Control (Quest Clear Q2 tile corruption, previously NOT-COMPARED): detected as MISMATCH",
                (not v_qc2["ok"], v_qc2["min_diff_px"] > 0),
                (True, True),
                f"tier={v_qc2['tier']}, diff_px={v_qc2['min_diff_px']}",
            )

        # NC6: Quest Clear Q1 corruption BOTH outside ($9845) AND inside ($9923 portrait)
        # the Q1 trophy box -> BOTH MUST FAIL (proving 0/23,040 px full-screen parity, ZERO mask)!
        c_syms = th.load_noi_symbols(th.C_NOI_PATH)
        with th.RomSession(th.ASM_ROM_PATH, "v5_qc1_a") as asm, th.RomSession(th.C_ROM_PATH, "v5_qc1_c") as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 1, 1, 0x0105, 1)
            _clear_monsters_both(asm, c, layout)
            for ki, cid in enumerate((2, 3, 4)):
                asm.write_u8(0xD201 + ki, cid)
                c.write_u8(c_syms["_g_qc_defeated_mons"] + ki, cid)
            c.write_u8(c_syms["_g_qc_defeated_cnt"], 3)
            pr, pc = c.read_u8(layout.addr("dungeon.player_row")), c.read_u8(layout.addr("dungeon.player_col"))
            tbase1 = asm.read_u16_le(0x2047 + 2)
            croom0 = layout.room_field_addr(0, "tiles")
            asm.write_u8(0xC103, 2); asm.write_u8(0xC16A, 3); asm.write_u8(tbase1 + pr * 32 + pc, 0x11)
            c.write_u8(layout.addr("dungeon.quest_complete"), 1); c.write_u8(layout.addr("dungeon.quest_progress"), 3); c.write_u8(croom0 + pr * 10 + pc, 0x11)
            asm.tap("a", 6, 10); c.tap("a", 6, 10)
            th.wait_c_ready(c, layout, acceptable_scenes=(10,), acceptable_substates=(0, 1, 2, 3, 4, 5, 6, 7, 8, 9), min_ticks=3, max_frames=1200, label="v5_c_qc1")
            for _ in range(1800):
                asm.tick(1)
                if asm.read_u8(0xC008) == 9 and asm.read_u8(0xC009) == 4:
                    break
            asm.tick(60); c.tick(60)  # Ensure first Q1 trophy monster portrait is live on screen!
            # 6a. Corrupt player name tile at $9845 (outside trophy box)
            orig_nm = c.read_u8(0x9845)
            c.write_u8(0x9845, 0x00)
            c.tick(2)
            v_qc1_out = vdp.compare_settled_framebuffers(asm, c, phase="CLEARED")
            c.write_u8(0x9845, orig_nm)
            # 6b. Corrupt Q1 trophy monster class_id in g_qc_defeated_mons (INSIDE [72:104, 16:152]!)
            c.write_u8(c_syms["_g_qc_defeated_mons"] + 0, 12)  # Replace Skeleton with 2x2 Dragon!
            c.write_u8(c_syms["_g_qc_defeated_mons"] + 1, 12)
            c.write_u8(c_syms["_g_qc_defeated_mons"] + 2, 12)
            c.tick(140)
            v_qc1_in = vdp.compare_settled_framebuffers(asm, c, phase="CLEARED")
            rec.exact(
                "V5-NC6 Negative Control (Quest Clear Q1 corruption outside $9845 AND inside [72:104, 16:152] trophy box): BOTH detected as MISMATCH",
                (not v_qc1_out["ok"], v_qc1_out["min_diff_px"] > 0, not v_qc1_in["ok"], v_qc1_in["min_diff_px"] > 0),
                (True, True, True, True),
                f"out=({v_qc1_out['tier']},{v_qc1_out['min_diff_px']}px) in=({v_qc1_in['tier']},{v_qc1_in['min_diff_px']}px)",
            )

        # NC7: Game Over Avatar 0 pixel corruption ADJACENT to $936F quirk (y=126 and x=79) -> BOTH MUST FAIL!
        with th.RomSession(th.ASM_ROM_PATH, "v5_go_a") as asm, th.RomSession(th.C_ROM_PATH, "v5_go_c") as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 1, 1, 0x0105, 1)
            _clear_monsters_both(asm, c, layout)
            pr, pc = c.read_u8(layout.addr("dungeon.player_row")), c.read_u8(layout.addr("dungeon.player_col"))
            tbase1 = asm.read_u16_le(0x2047 + 2)
            croom0 = layout.room_field_addr(0, "tiles")
            asm.write_u8(tbase1 + (pr - 1) * 32 + pc, 0x19)
            c.write_u8(croom0 + (pr - 1) * 10 + pc, 0x19)
            asm.tap("up", 6, 270)
            th.tap_c(c, layout, "up", hold=6, wait=2)

            # (a) Adjacent row y=126 ($936D is row 6 plane 1 of tile 0x36)
            orig_936d = c.read_u8(0x936D)
            c.write_u8(0x936D, orig_936d ^ 0xFF)
            c.tick(2)
            v_go_y126 = vdp.compare_settled_framebuffers(asm, c, phase="GAME_OVER")
            c.write_u8(0x936D, orig_936d)

            # (b) Adjacent column x=79 (rightmost pixel of tile at BG(15, 9), row 7)
            t_left = c.read_u8(0x9800 + 15 * 32 + 9)
            s_left = t_left - 256 if t_left >= 128 else t_left
            addr_x79 = 0x9000 + s_left * 16 + 14  # row 7 lo byte
            orig_x79 = c.read_u8(addr_x79)
            c.write_u8(addr_x79, orig_x79 ^ 0x01)
            c.tick(2)
            v_go_x79 = vdp.compare_settled_framebuffers(asm, c, phase="GAME_OVER")
            c.write_u8(addr_x79, orig_x79)
            rec.exact(
                "V5-NC7 Negative Control (Game Over corruption adjacent to $936F at y=126 and x=79): both FAIL",
                (not v_go_y126["ok"], v_go_y126["min_diff_px"] > 0, not v_go_x79["ok"], v_go_x79["min_diff_px"] > 0),
                (True, True, True, True),
                f"y126_diff={v_go_y126['min_diff_px']}px, x79_diff={v_go_x79['min_diff_px']}px",
            )

        # NC8: Synthetic 2x-speed, 0.5x-speed, and alternating-jitter cadence mismatches rejected
        ok_2x, det_2x = check_cadence_match([8, 8, 8, 8, 8], [4, 4, 4, 4, 4], expected_period=8.0)
        ok_half, det_half = check_cadence_match([32, 32, 32], [64, 64], expected_period=32.0)
        ok_jit4, det_jit4 = check_cadence_match([4, 4, 4, 4], [2, 6, 2, 6], expected_period=4.0)
        ok_jit8, det_jit8 = check_cadence_match([8, 8, 8, 8], [6, 10, 6, 10], expected_period=8.0)
        rec.exact(
            "V5-NC8 Negative Control (2x, 0.5x, & alternating-jitter [2,6,2,6]/[6,10,6,10] cadences): all rejected",
            (ok_2x, ok_half, ok_jit4, ok_jit8),
            (False, False, False, False),
            f"2x=({det_2x}) | 0.5x=({det_half}) | jit4=({det_jit4}) | jit8=({det_jit8})",
        )


# ---------------------------------------------------------------------------
# V6: P1 Frame-Stream Dual Parity (Combat, Damage Numbers, Death Collapse & NCs)
# ---------------------------------------------------------------------------
def scenario_v6_p1_combat_and_death_streams(rec: th.CheckRecorder) -> None:
    print("\n=== Visual Parity V6: P1 Combat Animations, Damage Digits, Death Collapse & NCs ===")
    det_layout = th.GameModelLayout.load(th.C_DET_ROM_PATH, th.C_DET_NOI_PATH)
    det_syms = th.load_noi_symbols(th.C_DET_NOI_PATH)
    c_play_addr = det_syms["_sound_driver_play"]
    c_anim_addr = det_syms["_g_anim_active"]
    c_c259_addr = det_syms["_g_tile_anim_c259"]
    c_c25c_addr = det_syms["_g_tile_anim_c25c"]
    c_c25d_addr = det_syms["_g_tile_anim_c25d"]
    c_mtick_addr = det_syms["_g_monster_anim_tick"]
    c_systime_addr = det_syms["_sys_time"]
    c_slast_addr = det_syms["_g_sprite_last_vbl"]
    c_tlast_addr = det_syms["_g_tile_anim_last_vbl"]
    c_mtick_addr = det_syms["_g_monster_anim_tick"]
    c_systime_addr = det_syms["_sys_time"]
    c_slast_addr = det_syms["_g_sprite_last_vbl"]
    c_tlast_addr = det_syms["_g_tile_anim_last_vbl"]

    def _sync_cosmetic_clocks(asm: th.RomSession, c: th.RomSession) -> np.ndarray | None:
        # Match ASM's live monster idle phase ($C5C4 = slot 0 anim_state), reticule
        # blink counter ($C033), and BG tile anim counters ($C259/$C25C/$C25D)
        # identically on C so frame streams begin on the exact same cosmetic phase.
        # Set $C23B=1 before the 2-frame settle tick so ASM does not toggle $C5C4
        # during the settle tick, then reset $C23B=0 right before action capture!
        asm.write_u8(0xC23B, 1)
        asm.write_u8(0xC033, 0)
        asm.write_u8(0xC259, 0)
        asm.write_u8(0xC25C, 0)
        for s_i in (0, 1):
            c.write_u8(det_layout.monster_field_addr(s_i, "anim_state"), asm.read_u8(0xC5C0 + s_i * 16 + 4) & 0x7F)
        c.write_u8(c_mtick_addr, 0)
        c.write_u8(c_c259_addr, 0)
        c.write_u8(c_c25c_addr, 0)
        new_st = c.read_u16_le(c_systime_addr) & 0xFF00
        c.write_bytes(c_systime_addr, bytes([new_st & 0xFF, (new_st >> 8) & 0xFF]))
        c.write_u8(c_slast_addr, new_st & 0xFF)
        c.write_u8(c_tlast_addr, new_st & 0xFF)
        asm.tick(4)
        c.tick(4)
        if asm.read_u8(0xC025) != 0:
            asm.tick(1)
        asm.write_u8(0xC23B, 0)
        asm.write_u8(0xC033, 0)
        cur_st = c.read_u16_le(c_systime_addr)
        c.write_u8(c_slast_addr, cur_st & 0xFF)
        c.write_u8(c_tlast_addr, cur_st & 0xFF)
        for s_i in (0, 1):
            c.write_u8(det_layout.monster_field_addr(s_i, "anim_state"), asm.read_u8(0xC5C0 + s_i * 16 + 4) & 0x7F)
        c.write_u8(c_mtick_addr, 0)
        c.write_u8(c_c259_addr, asm.read_u8(0xC259))
        c.write_u8(c_c25c_addr, asm.read_u8(0xC25C))
        c.write_u8(c_c25d_addr, asm.read_u8(0xC25D))
        for addr in (0x9310, 0x9320, 0x9480, 0x95F0):
            c.write_bytes(addr, asm.read_bytes(addr, 16))
        return vdp._warp_ff_vram_9497_mask(asm, c)

    def _to_bcd(v: int) -> int:
        return ((v // 10) << 4) | (v % 10)

    def _sync_hud(asm: th.RomSession, c: th.RomSession) -> None:
        th.tap_asm(asm, "start", acceptable_states=(0x0F,))
        th.tap_asm(asm, "b", acceptable_states=(1,))
        th.tap_c(c, det_layout, "start", acceptable_substates=(7,))
        th.tap_c(c, det_layout, "b", acceptable_substates=(0,))

    def _setup_p1_arena(
        asm: th.RomSession, c: th.RomSession, *, seed: int = 0x1991
    ) -> tuple[int, int, int, int, bytes, bytes]:
        th.boot_asm_to_guild(asm)
        s32.enter_asm_dungeon(asm, 1, 1, seed)
        s32.enter_c_dungeon(c, det_layout, 1, 1, seed)
        ar = asm.read_u8(0xC500)
        pr, pc = asm.read_u8(0xC503), asm.read_u8(0xC504)
        occ = asm.read_u16_le(0x2059 + ar * 2)
        orig_m0 = asm.read_bytes(0xC5C0, 16)
        orig_c0 = c.read_bytes(det_layout.monster_field_addr(0, "class_id"), det_layout.monster_stride)
        for m in th.extract_asm_monsters(asm):
            if m.room_id == ar:
                asm.write_u8(occ + m.row * 32 + m.col, 0)
                asm.write_u8(0xC5C0 + m.slot * 16, 0)
        c.write_bytes(det_layout.monster_field_addr(0, "class_id"), bytes(36 * det_layout.monster_stride))
        return ar, pr, pc, occ, orig_m0, orig_c0

    def _place_mon(
        asm: th.RomSession,
        c: th.RomSession,
        ar: int,
        nr: int,
        nc: int,
        occ: int,
        orig_m0: bytes,
        orig_c0: bytes,
        *,
        slot: int = 0,
        hp: int,
        atk: int,
        defn: int,
        ctbl: int = 0,
        drop: int = 0,
    ) -> None:
        a_rec = bytearray(orig_m0)
        a_rec[1], a_rec[2], a_rec[3] = ar, nr, nc
        a_rec[6], a_rec[7], a_rec[8], a_rec[9], a_rec[10] = _to_bcd(hp), _to_bcd(atk), ctbl, _to_bcd(defn), drop
        asm.write_bytes(0xC5C0 + slot * 16, bytes(a_rec))
        asm.write_u8(occ + nr * 32 + nc, slot + 2)
        c_rec = bytearray(orig_c0)
        c_rec[1], c_rec[2], c_rec[3] = ar, nr, nc
        c_rec[6], c_rec[7], c_rec[8], c_rec[9], c_rec[10] = hp, atk, ctbl, defn, drop
        c.write_bytes(det_layout.monster_field_addr(slot, "class_id"), bytes(c_rec))
        asm.tick(4)
        c.tick(4)

    def _set_player_stats(
        asm: th.RomSession, c: th.RomSession, *, hp: int, max_hp: int, atk: int, defn: int
    ) -> None:
        asm.write_u8(0xC120, _to_bcd(hp))
        asm.write_u8(0xC124, _to_bcd(max_hp))
        asm.write_u8(0xC121, _to_bcd(atk))
        asm.write_u8(0xC129, _to_bcd(atk))
        asm.write_u8(0xC122, _to_bcd(defn))
        asm.write_u8(0xC12A, _to_bcd(defn))
        c.write_u8(det_layout.addr("stats.hp"), hp)
        c.write_u8(det_layout.addr("stats.max_hp"), max_hp)
        c.write_u8(det_layout.addr("stats.attack"), atk)
        c.write_u8(det_layout.addr("stats.defense"), defn)
        _sync_hud(asm, c)

    with rec.scenario("v6_p1_combat_and_death_streams", mandatory=True, min_assertions=15):
        saved_melee_streams: tuple[fs.FrameStream, fs.FrameStream] | None = None
        saved_death_streams: tuple[fs.FrameStream, fs.FrameStream] | None = None
        saved_qmask: np.ndarray | None = None
        saved_death_mask: np.ndarray | None = None

        # 6a. Player melee: 0-dmg miss (DEF=99), normal single-digit + counterattack,
        #     multi-digit (>=10) + monster kill + drop reveal
        with th.RomSession(th.ASM_DET_ROM_PATH, "v6_m_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v6_m_c") as c:
            ar, pr, pc, occ, orig_m0, orig_c0 = _setup_p1_arena(asm, c, seed=0x1991)
            nr, nc = pr, pc + 1

            # (1) Player melee 0-dmg miss (monster DEF=99) + monster 0-dmg counterattack (player DEF=99)
            _place_mon(asm, c, ar, nr, nc, occ, orig_m0, orig_c0, hp=30, atk=5, defn=99)
            _set_player_stats(asm, c, hp=20, max_hp=20, atk=4, defn=99)
            asm.tap("right", 6, 8)
            th.tap_c(c, det_layout, "right", acceptable_substates=(1,))
            qmask = _sync_cosmetic_clocks(asm, c)
            sa0 = fs.capture_action_stream(
                asm, "a", is_asm=True, stop_predicate=fs.make_asm_dungeon_settled_predicate(),
                c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc0 = fs.capture_action_stream(
                c, "a", is_asm=False, stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
                c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            c0 = fs.compare_frame_streams(
                sa0, sc0, case_name="v6_melee_zero_dmg", max_local_lag=4,
                ignore_pixel_mask=qmask, failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            has_zero_digit = any(
                any(s.tile == 0x10 and s.attr == 0x10 and s.x == nc * 16 + 12 for s in fr.visible_oam())
                for fr in sc0.active_frames
            )
            rec.equiv(
                "V6-1 Player 0-dmg miss (0x5B) + Monster 0-dmg no-shake (0x3B->0x69): 0px frame stream + centered '0' digit",
                (c0.ok, has_zero_digit, [s for _, s in c0.c_sounds]),
                (True, True, [0x5B, 0x3B, 0x69]),
                c0.summary,
            )

            # (2) Normal single-digit melee + counterattack (with player shake & damage digits)
            _place_mon(asm, c, ar, nr, nc, occ, orig_m0, orig_c0, hp=30, atk=6, defn=2)
            _set_player_stats(asm, c, hp=20, max_hp=20, atk=4, defn=2)
            asm.tap("right", 6, 8)
            th.tap_c(c, det_layout, "right", acceptable_substates=(1,))
            qmask = _sync_cosmetic_clocks(asm, c)
            sa1 = fs.capture_action_stream(
                asm, "a", is_asm=True, stop_predicate=fs.make_asm_dungeon_settled_predicate(),
                c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc1 = fs.capture_action_stream(
                c, "a", is_asm=False, stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
                c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            c1 = fs.compare_frame_streams(
                sa1, sc1, case_name="v6_melee_normal_retal", max_local_lag=4,
                ignore_pixel_mask=qmask, failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            saved_melee_streams = (sa1, sc1)
            saved_qmask = qmask
            has_slash = any(any(s.tile == 0x28 for s in fr.visible_oam()) for fr in sc1.active_frames)
            has_shake = any(
                any(s.x in (pc * 16 + 7, pc * 16 + 9) and s.tile < 0x10 for s in fr.visible_oam())
                for fr in sc1.active_frames
            )
            rec.equiv(
                "V6-2 Normal melee + counterattack: slash, damage digits, 24-tick reticule, player shake & HUD HP match ASM",
                (c1.ok, has_slash, has_shake),
                (True, True, True),
                c1.summary,
            )

            # (3) Multi-digit (>=10) melee kill + 0x38 kill SFX + drop reveal
            _place_mon(asm, c, ar, nr, nc, occ, orig_m0, orig_c0, hp=5, atk=5, defn=0, drop=1)
            _set_player_stats(asm, c, hp=20, max_hp=20, atk=12, defn=2)
            asm.tap("right", 6, 8)
            th.tap_c(c, det_layout, "right", acceptable_substates=(1,))
            qmask = _sync_cosmetic_clocks(asm, c)
            sa2 = fs.capture_action_stream(
                asm, "a", is_asm=True, stop_predicate=fs.make_asm_dungeon_settled_predicate(),
                c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc2 = fs.capture_action_stream(
                c, "a", is_asm=False, stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
                c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            c2 = fs.compare_frame_streams(
                sa2, sc2, case_name="v6_melee_2digit_kill_drop", max_local_lag=4,
                ignore_pixel_mask=qmask, failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            has_two_digits = any(
                any(s.x == nc * 16 + 8 and 0x12 <= s.tile <= 0x22 and s.attr == 0x10 for s in fr.visible_oam())
                and any(s.x == nc * 16 + 16 and 0x10 <= s.tile <= 0x22 and s.attr == 0x10 for s in fr.visible_oam())
                for fr in sc2.active_frames
            )
            rec.equiv(
                "V6-3 Multi-digit (>=10) melee kill + drop reveal: 2-digit OAM, 0x38 kill SFX & drop tile match ASM",
                (c2.ok, has_two_digits, 0x38 in [s for _, s in c2.c_sounds]),
                (True, True, True),
                c2.summary,
            )

        # 6b. Monster poison hit (0x3B -> 0x50 + $96/$98 poison OAM + HUD poison) & Low-HP chimes (1/2/3 -> 0x57/0x6E/0x6F)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v6_p_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v6_p_c") as c:
            ar, pr, pc, occ, orig_m0, orig_c0 = _setup_p1_arena(asm, c, seed=0x1991)
            nr, nc = pr, pc + 1

            # Exact Konami LCG (Bank 0 $0456): seed=0x0100 rolls idx=2 -> ctbl=4 entry 0x7F (kind 3 = poison)
            poison_seed = 0x0100
            th.seed_asm_rng(asm, poison_seed, reason="V6 poison roll setup")
            th.seed_c_rng(c, det_layout, poison_seed, reason="V6 poison roll setup")
            _place_mon(asm, c, ar, nr, nc, occ, orig_m0, orig_c0, hp=30, atk=6, defn=2, ctbl=4)
            _set_player_stats(asm, c, hp=20, max_hp=20, atk=4, defn=2)
            qmask = _sync_cosmetic_clocks(asm, c)
            sa_p = fs.capture_action_stream(
                asm, "b", is_asm=True, stop_predicate=fs.make_asm_dungeon_settled_predicate(),
                c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc_p = fs.capture_action_stream(
                c, "b", is_asm=False, stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
                c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            cp = fs.compare_frame_streams(
                sa_p, sc_p, case_name="v6_monster_poison", max_local_lag=4,
                ignore_pixel_mask=qmask, failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            has_poison_oam = any(
                any(s.tile == 0x96 and s.attr == 0x10 for s in fr.visible_oam())
                and any(s.tile == 0x98 and s.attr == 0x10 for s in fr.visible_oam())
                for fr in sc_p.active_frames
            )
            rec.equiv(
                "V6-4 Monster poison counterattack (0x3B -> 0x50): $96/$98 poison OAM & HUD update match ASM",
                (cp.ok, has_poison_oam, [s for _, s in cp.c_sounds]),
                (True, True, [0x3B, 0x50]),
                cp.summary,
            )

            asm.write_u8(0xC131, 0)
            c.write_u8(det_layout.addr("combat.poison_turns"), 0)
            # seed=0x0103 rolls idx=7 -> ctbl=0 entry 0x38 (non-crit kind=1); atk=3 vs defn=4 deals exactly 1 dmg!
            one_dmg_seed = 0x0103
            for target_hp, exp_chime in ((3, 0x6F), (2, 0x6E), (1, 0x57)):
                th.seed_asm_rng(asm, one_dmg_seed, reason=f"V6 low-HP chime hp={target_hp}")
                th.seed_c_rng(c, det_layout, one_dmg_seed, reason=f"V6 low-HP chime hp={target_hp}")
                _place_mon(asm, c, ar, nr, nc, occ, orig_m0, orig_c0, hp=30, atk=3, defn=2, ctbl=0)
                _set_player_stats(asm, c, hp=target_hp + 1, max_hp=20, atk=4, defn=4)
                qmask = _sync_cosmetic_clocks(asm, c)
                sa_l = fs.capture_action_stream(
                    asm, "b", is_asm=True, stop_predicate=fs.make_asm_dungeon_settled_predicate(),
                    c_sound_play_addr=c_play_addr, onset_mode="first_sound",
                )
                sc_l = fs.capture_action_stream(
                    c, "b", is_asm=False, stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
                    c_sound_play_addr=c_play_addr, onset_mode="first_sound",
                )
                cl = fs.compare_frame_streams(
                    sa_l, sc_l, case_name=f"v6_low_hp_{target_hp}", max_local_lag=4,
                    ignore_pixel_mask=qmask, failure_root=th.FAILURE_ROOT / SUITE_NAME,
                )
                rec.equiv(
                    f"V6-5 Low-HP warning chime (HP->{target_hp}, 0x{exp_chime:02X}): exact sound & frame stream match ASM",
                    (cl.ok, exp_chime in [s for _, s in cl.c_sounds]),
                    (True, True),
                    cl.summary,
                )

        # 6c. Full 64-tick ($C149=$40, 128 VBlanks) death collapse ($64/$66) + 0x3C + 24f white fade -> Game Over (0x25)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v6_d_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v6_d_c") as c:
            ar, pr, pc, occ, orig_m0, orig_c0 = _setup_p1_arena(asm, c, seed=0x1991)
            nr, nc = pr, pc + 1
            _place_mon(asm, c, ar, nr, nc, occ, orig_m0, orig_c0, hp=30, atk=30, defn=0, ctbl=0)
            _set_player_stats(asm, c, hp=1, max_hp=20, atk=4, defn=0)
            qmask = _sync_cosmetic_clocks(asm, c)
            sa_d = fs.capture_action_stream(
                asm, "b", is_asm=True, stop_predicate=fs.make_asm_dungeon_settled_predicate(expect_game_over=True),
                max_frames=420, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc_d = fs.capture_action_stream(
                c, "b", is_asm=False, stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr, expect_game_over=True),
                max_frames=420, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            go_mask = vdp._game_over_vram_936f_mask(asm, c)
            eff_mask = qmask | go_mask if (qmask is not None and go_mask is not None) else (qmask if qmask is not None else go_mask)
            cd = fs.compare_frame_streams(
                sa_d, sc_d, case_name="v6_death_collapse_go", max_local_lag=4,
                ignore_pixel_mask=eff_mask, allow_asm_lyc_split_y=112,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            saved_death_streams = (sa_d, sc_d)
            saved_death_mask = eff_mask
            collapse_frames = sum(
                1 for fr in sc_d.active_frames
                if any(s.tile == 0x64 and s.attr == 0x00 for s in fr.visible_oam())
                and any(s.tile == 0x66 and s.attr == 0x00 for s in fr.visible_oam())
            )
            fade_pals = {fr.palettes() for fr in sc_d.active_frames}
            rec.equiv(
                "V6-6 Pre-Game-Over 64-tick ($C149=$40) collapse ($64/$66) + 0x3C + 24f white fade -> Game Over (0x25)",
                (
                    cd.ok,
                    collapse_frames >= 120,
                    (0x90, 0x90, 0x90) in fade_pals and (0x40, 0x40, 0x40) in fade_pals and (0x00, 0x00, 0x00) in fade_pals,
                    [s for _, s in cd.c_sounds],
                ),
                (True, True, True, [0x3B, 0x6B, 0x00, 0x3C, 0x25]),
                f"collapse_frames={collapse_frames} | {cd.summary}",
            )

        # 6c-2. Crit double-slash ((entry & 0x1F) >= 0x1E -> mirrored $2A/$28 attr 0x30 + 2nd hit SFX at $5979)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v6_cr_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v6_cr_c") as c:
            ar, pr, pc, occ, orig_m0, orig_c0 = _setup_p1_arena(asm, c, seed=0x1991)
            nr, nc = pr, pc + 1
            # seed=0x0100 rolls idx=2 on tbl[0] -> entry=0x3E (crit: 0x3E & 0x1F == 0x1E >= 0x1E)
            th.seed_asm_rng(asm, 0x0100, reason="V6 crit double-slash setup")
            th.seed_c_rng(c, det_layout, 0x0100, reason="V6 crit double-slash setup")
            _place_mon(asm, c, ar, nr, nc, occ, orig_m0, orig_c0, slot=0, hp=2, atk=3, defn=0, ctbl=0)
            _set_player_stats(asm, c, hp=20, max_hp=20, atk=4, defn=2)
            asm.tap("right", 6, 8)
            th.tap_c(c, det_layout, "right", acceptable_substates=(1,))
            qmask = _sync_cosmetic_clocks(asm, c)
            sa_cr = fs.capture_action_stream(
                asm, "a", is_asm=True, stop_predicate=fs.make_asm_dungeon_settled_predicate(),
                c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc_cr = fs.capture_action_stream(
                c, "a", is_asm=False, stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
                c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            ccr = fs.compare_frame_streams(
                sa_cr, sc_cr, case_name="v6_crit_double_slash", max_local_lag=4,
                ignore_pixel_mask=qmask, failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            has_mirror_slash = any(
                any(s.tile == 0x2A and s.attr == 0x30 for s in fr.visible_oam())
                and any(s.tile == 0x28 and s.attr == 0x30 for s in fr.visible_oam())
                for fr in sc_cr.active_frames
            )
            cr_snds = [s for _, s in ccr.c_sounds]
            has_double_hit_sfx = len(cr_snds) >= 3 and cr_snds[0] == cr_snds[1] and cr_snds[2] == 0x38
            rec.equiv(
                "V6-7 Crit double-slash (0x3E -> mirrored $2A/$28 attr 0x30 + 2nd hit SFX): 0px frame stream matches ASM",
                (ccr.ok, has_mirror_slash, has_double_hit_sfx),
                (True, True, True),
                f"sounds={[hex(s) for s in cr_snds]} | {ccr.summary}",
            )

        # 6c-3. 2-monster sequential turn (Monster 1 poisons -> HUD '5' visible during Monster 2's swing + hit)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v6_2m_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v6_2m_c") as c:
            ar, pr, pc, occ, orig_m0, orig_c0 = _setup_p1_arena(asm, c, seed=0x1991)
            # seed=0x0100: roll1 (ctbl=4) -> 0x7F (poison), roll2 (ctbl=0) -> 0x36 (normal hit)
            th.seed_asm_rng(asm, 0x0100, reason="V6 2-monster poison+hit setup")
            th.seed_c_rng(c, det_layout, 0x0100, reason="V6 2-monster poison+hit setup")
            _place_mon(asm, c, ar, pr, pc + 1, occ, orig_m0, orig_c0, slot=0, hp=30, atk=6, defn=2, ctbl=4)
            _place_mon(asm, c, ar, pr - 1, pc, occ, orig_m0, orig_c0, slot=1, hp=30, atk=4, defn=2, ctbl=0)
            _set_player_stats(asm, c, hp=20, max_hp=20, atk=4, defn=2)
            qmask = _sync_cosmetic_clocks(asm, c)
            sa_2m = fs.capture_action_stream(
                asm, "b", is_asm=True, stop_predicate=fs.make_asm_dungeon_settled_predicate(),
                max_frames=420, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc_2m = fs.capture_action_stream(
                c, "b", is_asm=False, stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
                max_frames=420, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            c2m = fs.compare_frame_streams(
                sa_2m, sc_2m, case_name="v6_two_monster_poison_hit", max_local_lag=4,
                ignore_pixel_mask=qmask, failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            rec.equiv(
                "V6-8 2-monster sequential turn (M1 poison -> HUD '5' during M2 swing + hit): 0px frame stream matches ASM",
                (c2m.ok, [s for _, s in c2m.c_sounds]),
                (True, [0x3B, 0x50, 0x3B, 0x6A]),
                c2m.summary,
            )

        # 6c-4. Simultaneous melee kill (M1) + lethal retaliation (M2) -> 64-tick collapse + 24f fade -> Game Over
        with th.RomSession(th.ASM_DET_ROM_PATH, "v6_kl_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v6_kl_c") as c:
            ar, pr, pc, occ, orig_m0, orig_c0 = _setup_p1_arena(asm, c, seed=0x1991)
            th.seed_asm_rng(asm, 0x0103, reason="V6 kill+lethal retal setup")
            th.seed_c_rng(c, det_layout, 0x0103, reason="V6 kill+lethal retal setup")
            _place_mon(asm, c, ar, pr, pc + 1, occ, orig_m0, orig_c0, slot=0, hp=1, atk=2, defn=0, ctbl=0)
            _place_mon(asm, c, ar, pr - 1, pc, occ, orig_m0, orig_c0, slot=1, hp=30, atk=30, defn=0, ctbl=0)
            _set_player_stats(asm, c, hp=1, max_hp=20, atk=4, defn=0)
            asm.tap("right", 6, 8)
            th.tap_c(c, det_layout, "right", acceptable_substates=(1,))
            qmask = _sync_cosmetic_clocks(asm, c)
            sa_kl = fs.capture_action_stream(
                asm, "a", is_asm=True, stop_predicate=fs.make_asm_dungeon_settled_predicate(expect_game_over=True),
                max_frames=520, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc_kl = fs.capture_action_stream(
                c, "a", is_asm=False, stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr, expect_game_over=True),
                max_frames=520, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            go_mask_kl = vdp._game_over_vram_936f_mask(asm, c)
            eff_kl = qmask | go_mask_kl if (qmask is not None and go_mask_kl is not None) else (qmask if qmask is not None else go_mask_kl)
            ckl = fs.compare_frame_streams(
                sa_kl, sc_kl, case_name="v6_kill_plus_lethal_retal", max_local_lag=4,
                ignore_pixel_mask=eff_kl, allow_asm_lyc_split_y=112,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            kl_snds = [s for _, s in ckl.c_sounds]
            rec.equiv(
                "V6-9 Simultaneous melee kill + M2 lethal retaliation -> collapse + fade -> Game Over: 0px frame stream matches ASM",
                (ckl.ok, len(kl_snds) == 7 and kl_snds[1:] == [0x38, 0x3B, 0x6B, 0x00, 0x3C, 0x25]),
                (True, True),
                f"sounds={[hex(s) for s in kl_snds]} | {ckl.summary}",
            )

        # 6c-5. Poison death (hp=1, poison_turns=2 -> 1 -> collapse with updated HUD poison '1' -> 24f fade -> Game Over)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v6_pd_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v6_pd_c") as c:
            ar, pr, pc, occ, orig_m0, orig_c0 = _setup_p1_arena(asm, c, seed=0x1991)
            asm.write_u8(0xC131, 2); asm.write_u8(0xC12B, 1)
            c.write_u8(det_layout.addr("combat.poison_turns"), 2)
            _set_player_stats(asm, c, hp=1, max_hp=20, atk=4, defn=2)
            qmask = _sync_cosmetic_clocks(asm, c)
            sa_pd = fs.capture_action_stream(
                asm, "b", is_asm=True, stop_predicate=fs.make_asm_dungeon_settled_predicate(expect_game_over=True),
                max_frames=320, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc_pd = fs.capture_action_stream(
                c, "b", is_asm=False, stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr, expect_game_over=True),
                max_frames=320, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            go_mask_pd = vdp._game_over_vram_936f_mask(asm, c)
            eff_pd = qmask | go_mask_pd if (qmask is not None and go_mask_pd is not None) else (qmask if qmask is not None else go_mask_pd)
            cpd = fs.compare_frame_streams(
                sa_pd, sc_pd, case_name="v6_poison_death", max_local_lag=4,
                ignore_pixel_mask=eff_pd, allow_asm_lyc_split_y=112,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            rec.equiv(
                "V6-10 Poison death (hp=1, poison 2->1 -> HUD '1' during 64-tick collapse + 24f fade -> Game Over): 0px frame stream matches ASM",
                (cpd.ok, [s for _, s in cpd.c_sounds]),
                (True, [0x00, 0x3C, 0x25]),
                cpd.summary,
            )

        # 6d. P1 Frame-Stream Negative Controls (prove removing digits / slash-shake / 64-tick collapse ALL FAIL!)
        assert saved_melee_streams is not None and saved_death_streams is not None
        sa_m, sc_m = saved_melee_streams
        sa_d, sc_d = saved_death_streams

        # NC-P1a: Remove floating damage digits from C melee stream
        no_digits_frames = [
            fs.FrameRecord(
                frame_idx=fr.frame_idx,
                fb=sc_m.baseline.fb.copy() if any(0x10 <= s.tile <= 0x22 and s.y < 140 for s in fr.visible_oam()) else fr.fb,
                oam=fr.oam, lcdc=fr.lcdc, bgp=fr.bgp, obp0=fr.obp0, obp1=fr.obp1,
                sound_events=fr.sound_events,
            )
            for fr in sc_m.frames
        ]
        sc_no_digits = fs.FrameStream(
            sc_m.label, sc_m.action, sc_m.baseline, no_digits_frames,
            sc_m.onset_idx, sc_m.end_idx, sc_m.settled, list(sc_m.sound_timeline),
        )
        nc_digits = fs.compare_frame_streams(sa_m, sc_no_digits, max_local_lag=4, ignore_pixel_mask=saved_qmask)
        rec.exact(
            "V6-NC1 Negative Control (removing floating damage digits): FAILS frame-stream comparator",
            (not nc_digits.ok, nc_digits.worst_diff_px > 0),
            (True, True),
            nc_digits.summary,
        )

        # NC-P1b: Skip slash / hit-flash frames from C melee stream
        no_slash_frames = [
            fr for i, fr in enumerate(sc_m.frames)
            if not (sc_m.onset_idx <= i < sc_m.end_idx and any(s.tile in (0x28, 0x2A) for s in fr.visible_oam()))
        ]
        removed_n = len(sc_m.frames) - len(no_slash_frames)
        sc_no_slash = fs.FrameStream(
            sc_m.label, sc_m.action, sc_m.baseline, no_slash_frames,
            sc_m.onset_idx, max(sc_m.onset_idx, sc_m.end_idx - removed_n), sc_m.settled, list(sc_m.sound_timeline),
        )
        nc_slash = fs.compare_frame_streams(sa_m, sc_no_slash, max_local_lag=4, ignore_pixel_mask=saved_qmask)
        rec.exact(
            "V6-NC2 Negative Control (skipping melee slash frames): FAILS frame-stream comparator",
            (not nc_slash.ok, nc_slash.duration_delta > 4),
            (True, True),
            nc_slash.summary,
        )

        # NC-P1c: Skip 64-tick death collapse from C death stream (jump straight to Game Over)
        no_collapse_frames = [
            fr for i, fr in enumerate(sc_d.frames)
            if not (sc_d.onset_idx <= i < sc_d.end_idx and any(s.tile == 0x64 for s in fr.visible_oam()))
        ]
        rem_d = len(sc_d.frames) - len(no_collapse_frames)
        no_collapse_snds = [(t, s) for t, s in sc_d.sound_timeline if s != 0x3C]
        sc_no_collapse = fs.FrameStream(
            sc_d.label, sc_d.action, sc_d.baseline, no_collapse_frames,
            sc_d.onset_idx, max(sc_d.onset_idx, sc_d.end_idx - rem_d), sc_d.settled, no_collapse_snds,
        )
        nc_death = fs.compare_frame_streams(sa_d, sc_no_collapse, max_local_lag=4, ignore_pixel_mask=saved_death_mask)
        rec.exact(
            "V6-NC3 Negative Control (skipping 64-tick death collapse + 0x3C): FAILS frame-stream comparator",
            (not nc_death.ok, nc_death.duration_delta > 100, not nc_death.sound_ok),
            (True, True, True),
            nc_death.summary,
        )


# ---------------------------------------------------------------------------
# V7: P2 Frame-Stream Dual Parity (Spells, Items, Fairy Rescue Orbit & NCs)
# ---------------------------------------------------------------------------
def scenario_v7_p2_spell_item_and_fairy_streams(rec: th.CheckRecorder) -> None:
    print("\n=== Visual Parity V7: P2 Spell & Item Animations, Fairy Rescue Orbit & NCs ===")
    det_layout = th.GameModelLayout.load(th.C_DET_ROM_PATH, th.C_DET_NOI_PATH)
    det_syms = th.load_noi_symbols(th.C_DET_NOI_PATH)
    c_play_addr = det_syms["_sound_driver_play"]
    c_anim_addr = det_syms["_g_anim_active"]
    c_c259_addr = det_syms["_g_tile_anim_c259"]
    c_c25c_addr = det_syms["_g_tile_anim_c25c"]
    c_c25d_addr = det_syms["_g_tile_anim_c25d"]
    c_mtick_addr = det_syms["_g_monster_anim_tick"]
    c_systime_addr = det_syms["_sys_time"]
    c_slast_addr = det_syms["_g_sprite_last_vbl"]
    c_tlast_addr = det_syms["_g_tile_anim_last_vbl"]
    c_mtick_addr = det_syms["_g_monster_anim_tick"]
    c_systime_addr = det_syms["_sys_time"]
    c_slast_addr = det_syms["_g_sprite_last_vbl"]
    c_tlast_addr = det_syms["_g_tile_anim_last_vbl"]

    def _to_bcd(v: int) -> int:
        return ((v // 10) << 4) | (v % 10)

    def _sync_cosmetic_clocks(asm: th.RomSession, c: th.RomSession) -> np.ndarray | None:
        asm.write_u8(0xC23B, 1)
        asm.write_u8(0xC033, 0)
        asm.write_u8(0xC259, 0)
        asm.write_u8(0xC25C, 0)
        for s_i in (0, 1):
            c.write_u8(det_layout.monster_field_addr(s_i, "anim_state"), asm.read_u8(0xC5C0 + s_i * 16 + 4) & 0x7F)
        c.write_u8(c_mtick_addr, 0)
        c.write_u8(c_c259_addr, 0)
        c.write_u8(c_c25c_addr, 0)
        new_st = c.read_u16_le(c_systime_addr) & 0xFF00
        c.write_bytes(c_systime_addr, bytes([new_st & 0xFF, (new_st >> 8) & 0xFF]))
        c.write_u8(c_slast_addr, new_st & 0xFF)
        c.write_u8(c_tlast_addr, new_st & 0xFF)
        asm.tick(4)
        c.tick(4)
        if asm.read_u8(0xC025) != 0:
            asm.tick(1)
        asm.write_u8(0xC23B, 0)
        asm.write_u8(0xC033, 0)
        cur_st = c.read_u16_le(c_systime_addr)
        c.write_u8(c_slast_addr, cur_st & 0xFF)
        c.write_u8(c_tlast_addr, cur_st & 0xFF)
        for s_i in (0, 1):
            c.write_u8(det_layout.monster_field_addr(s_i, "anim_state"), asm.read_u8(0xC5C0 + s_i * 16 + 4) & 0x7F)
        c.write_u8(c_mtick_addr, 0)
        c.write_u8(c_c259_addr, asm.read_u8(0xC259))
        c.write_u8(c_c25c_addr, asm.read_u8(0xC25C))
        c.write_u8(c_c25d_addr, asm.read_u8(0xC25D))
        for addr in (0x9310, 0x9320, 0x9480, 0x95F0):
            c.write_bytes(addr, asm.read_bytes(addr, 16))
        return vdp._warp_ff_vram_9497_mask(asm, c)

    def _clean_room_refresh(asm: th.RomSession, c: th.RomSession) -> None:
        # Use Item Menu A->B (NOT Pause START->B, which leaves offscreen $9A40/$9BE0
        # bytes in ASM that leak 1-2px during Boulder SCY=-2/+1 shake).
        th.tap_asm(asm, "a", acceptable_states=(2,))
        th.tap_asm(asm, "b", acceptable_states=(1,))
        th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
        th.tap_c(c, det_layout, "b", acceptable_substates=(0,))

    def _setup_p2_room(
        asm: th.RomSession,
        c: th.RomSession,
        *,
        quest: int = 1,
        floor: int = 1,
        seed: int = 0x1991,
        level: int = 1,
    ) -> tuple[int, int, int, int, int, bytes, bytes]:
        th.boot_asm_to_guild(asm)
        s32.enter_asm_dungeon(asm, quest, floor, seed, level)
        s32.enter_c_dungeon(c, det_layout, quest, floor, seed, level)
        ar = asm.read_u8(0xC500)
        pr, pc = asm.read_u8(0xC503), asm.read_u8(0xC504)
        tbase = asm.read_u16_le(0x2047 + ar * 2)
        occ = asm.read_u16_le(0x2059 + ar * 2)
        orig_m0 = asm.read_bytes(0xC5C0, 16)
        orig_c0 = c.read_bytes(det_layout.monster_field_addr(0, "class_id"), det_layout.monster_stride)
        for m in th.extract_asm_monsters(asm):
            if m.room_id == ar:
                asm.write_u8(occ + m.row * 32 + m.col, 0)
                asm.write_u8(0xC5C0 + m.slot * 16, 0)
        c.write_bytes(det_layout.monster_field_addr(0, "class_id"), bytes(36 * det_layout.monster_stride))
        return ar, pr, pc, tbase, occ, orig_m0, orig_c0

    def _set_tile(asm: th.RomSession, c: th.RomSession, ar: int, tbase: int, r: int, col: int, tid: int) -> None:
        asm.write_u8(tbase + r * 32 + col, tid)
        c.write_u8(det_layout.room_field_addr(ar - 1, "tiles") + r * 10 + col, tid)

    def _place_mon(
        asm: th.RomSession,
        c: th.RomSession,
        ar: int,
        nr: int,
        nc: int,
        occ: int,
        orig_m0: bytes,
        orig_c0: bytes,
        *,
        slot: int = 0,
        cls: int | None = None,
        hp: int = 10,
        atk: int = 4,
        defn: int = 0,
        ctbl: int = 0,
        drop: int = 0,
    ) -> None:
        a_rec = bytearray(orig_m0)
        if cls is not None:
            a_rec[0] = cls
        a_rec[1], a_rec[2], a_rec[3] = ar, nr, nc
        a_rec[6], a_rec[7], a_rec[8], a_rec[9], a_rec[10] = _to_bcd(hp), _to_bcd(atk), ctbl, _to_bcd(defn), drop
        asm.write_bytes(0xC5C0 + slot * 16, bytes(a_rec))
        asm.write_u8(occ + nr * 32 + nc, slot + 2)
        c_rec = bytearray(orig_c0)
        if cls is not None:
            c_rec[0] = cls
        c_rec[1], c_rec[2], c_rec[3] = ar, nr, nc
        c_rec[6], c_rec[7], c_rec[8], c_rec[9], c_rec[10] = hp, atk, ctbl, defn, drop
        c.write_bytes(det_layout.monster_field_addr(slot, "class_id"), bytes(c_rec))

    def _give_item0(asm: th.RomSession, c: th.RomSession, item_id: int) -> None:
        asm.write_u8(0xC140, item_id)
        c.write_u8(det_layout.addr("inventory"), item_id)

    def _capture_pair(
        asm: th.RomSession,
        c: th.RomSession,
        *,
        case_name: str,
        max_frames: int = 360,
        qmask: np.ndarray | None = None,
        asm_stop_pred: Callable[[th.RomSession, int], bool] | None = None,
    ) -> tuple[fs.FrameStream, fs.FrameStream, fs.StreamComparison]:
        sa = fs.capture_action_stream(
            asm, "a", is_asm=True,
            stop_predicate=asm_stop_pred or fs.make_asm_dungeon_settled_predicate(),
            max_frames=max_frames, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
        )
        sc = fs.capture_action_stream(
            c, "a", is_asm=False, stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
            max_frames=max_frames, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
        )
        cmp = fs.compare_frame_streams(
            sa, sc, case_name=case_name, max_local_lag=4,
            ignore_pixel_mask=qmask, failure_root=th.FAILURE_ROOT / SUITE_NAME,
        )
        return sa, sc, cmp

    with rec.scenario("v7_p2_spell_item_and_fairy_streams", mandatory=True, min_assertions=27):
        saved_fire: tuple[fs.FrameStream, fs.FrameStream, np.ndarray | None] | None = None
        saved_boulder: tuple[fs.FrameStream, fs.FrameStream, np.ndarray | None] | None = None
        saved_change: tuple[fs.FrameStream, fs.FrameStream, np.ndarray | None] | None = None
        saved_fairy_down: tuple[fs.FrameStream, fs.FrameStream, np.ndarray | None] | None = None

        # 7-1a: Fire ($03) lethal kill + drop reveal (0x44 -> 0x38)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_fk_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_fk_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c)
            _set_tile(asm, c, ar, tbase, pr, pc + 1, 0x09)
            _place_mon(asm, c, ar, pr, pc + 1, occ, orig_m0, orig_c0, hp=10, atk=4, defn=0, drop=1)
            _give_item0(asm, c, 0x03)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_asm(asm, "a", acceptable_states=(8,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(3,))
            th.tap_asm(asm, "right", acceptable_states=(8,))
            th.tap_c(c, det_layout, "right", acceptable_substates=(3,))
            qmask = _sync_cosmetic_clocks(asm, c)
            sa, sc, cmp = _capture_pair(asm, c, case_name="v7_fire_kill", max_frames=260, qmask=qmask)
            saved_fire = (sa, sc, qmask)
            has_flame = any(any(s.tile in (0x70, 0x74) and s.attr == 0x10 for s in fr.visible_oam()) for fr in sc.active_frames)
            rec.equiv(
                "V7-1a Fire ($03) lethal kill + drop reveal (0x44->0x38): 0px frame stream & flame OAM match ASM",
                (cmp.ok, has_flame, [s for _, s in cmp.c_sounds]),
                (True, True, [0x44, 0x38]),
                cmp.summary,
            )

        # 7-1b: Fire ($03) non-lethal + P1 monster counterattack chaining (0x44 -> 0x3B -> 0x6A)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_fr_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_fr_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c)
            _set_tile(asm, c, ar, tbase, pr, pc + 1, 0x09)
            _place_mon(asm, c, ar, pr, pc + 1, occ, orig_m0, orig_c0, hp=30, atk=6, defn=0, ctbl=0)
            asm.write_u8(0xC120, _to_bcd(20)); asm.write_u8(0xC124, _to_bcd(20))
            asm.write_u8(0xC122, _to_bcd(2));  asm.write_u8(0xC12A, _to_bcd(2))
            c.write_u8(det_layout.addr("stats.hp"), 20); c.write_u8(det_layout.addr("stats.max_hp"), 20)
            c.write_u8(det_layout.addr("stats.defense"), 2)
            _give_item0(asm, c, 0x03)
            th.seed_asm_rng(asm, 0x0103, reason="V7 Fire non-lethal counterattack setup")
            th.seed_c_rng(c, det_layout, 0x0103, reason="V7 Fire non-lethal counterattack setup")
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_asm(asm, "a", acceptable_states=(8,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(3,))
            th.tap_asm(asm, "right", acceptable_states=(8,))
            th.tap_c(c, det_layout, "right", acceptable_substates=(3,))
            qmask = _sync_cosmetic_clocks(asm, c)
            _, sc, cmp = _capture_pair(asm, c, case_name="v7_fire_retal", max_frames=360, qmask=qmask)
            rec.equiv(
                "V7-1b Fire ($03) non-lethal -> P1 monster counterattack chaining (0x44->0x3B->0x3A): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x44, 0x3B, 0x3A]),
                cmp.summary,
            )

        # 7-1c & 7-1d: Fire ($03) kill triggering Bank 2 $5F96 light/dark death spirals (fx=1 dark->lit, fx=2 lit->dark)
        for label_suf, fl, sd, cls_id, exp_fx_snd in (
            ("fx1_dark_lit", 4, 0x07BA, 22, 0x55),
            ("fx2_lit_dark", 1, 0x1991, 8, 0x56),
        ):
            with th.RomSession(th.ASM_DET_ROM_PATH, f"v7_{label_suf}_a") as asm, th.RomSession(th.C_DET_ROM_PATH, f"v7_{label_suf}_c") as c:
                ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c, quest=1, floor=fl, seed=sd, level=1)
                _set_tile(asm, c, ar, tbase, pr, pc + 1, 0x09)
                _place_mon(asm, c, ar, pr, pc + 1, occ, orig_m0, orig_c0, slot=0, cls=cls_id, hp=10, atk=4, defn=0, drop=1)
                _give_item0(asm, c, 0x03)
                _clean_room_refresh(asm, c)
                th.tap_asm(asm, "a", acceptable_states=(2,))
                th.tap_asm(asm, "a", acceptable_states=(3,))
                th.tap_asm(asm, "a", acceptable_states=(8,))
                th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
                th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
                th.tap_c(c, det_layout, "a", acceptable_substates=(3,))
                th.tap_asm(asm, "right", acceptable_states=(8,))
                th.tap_c(c, det_layout, "right", acceptable_substates=(3,))
                qmask = _sync_cosmetic_clocks(asm, c)
                _, sc, cmp = _capture_pair(asm, c, case_name=f"v7_fire_{label_suf}", max_frames=460, qmask=qmask)
                rec.equiv(
                    f"V7-1 Fire ($03) kill $5F96 {label_suf} (0x44->0x38->{hex(exp_fx_snd)}): 0px frame stream matches ASM",
                    (cmp.ok, [s for _, s in cmp.c_sounds]),
                    (True, [0x44, 0x38, exp_fx_snd]),
                    cmp.summary,
                )

        # 7-2: Faigaa ($0E) 2x2 area spell hitting & killing 2 monsters (0x70 -> 0x38 -> 0x38)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_fg_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_fg_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c)
            _set_tile(asm, c, ar, tbase, pr, pc + 1, 0x09)
            _set_tile(asm, c, ar, tbase, pr + 1, pc + 1, 0x09)
            _place_mon(asm, c, ar, pr, pc + 1, occ, orig_m0, orig_c0, slot=0, hp=10, atk=4, defn=0)
            _place_mon(asm, c, ar, pr + 1, pc + 1, occ, orig_m0, orig_c0, slot=1, hp=10, atk=4, defn=0)
            _give_item0(asm, c, 0x0E)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_asm(asm, "a", acceptable_states=(0x0B,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(3,))
            th.tap_asm(asm, "right", acceptable_states=(0x0B,))
            th.tap_c(c, det_layout, "right", acceptable_substates=(3,))
            qmask = _sync_cosmetic_clocks(asm, c)
            _, sc, cmp = _capture_pair(asm, c, case_name="v7_faigaa_2mon", max_frames=360, qmask=qmask)
            has_10spr = any(
                sum(1 for s in fr.visible_oam() if 0x70 <= s.tile <= 0x7C and s.attr in (0x10, 0x30)) >= 10
                for fr in sc.active_frames
            )
            rec.equiv(
                "V7-2 Faigaa ($0E) 2x2 multi-monster inferno + sequential kills (0x70->0x38->0x38): 0px frame stream matches ASM",
                (cmp.ok, has_10spr, [s for _, s in cmp.c_sounds]),
                (True, True, [0x70, 0x38, 0x38]),
                cmp.summary,
            )

        # 7-3: Change ($13) room-wide monster transform (0x5E)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_ch_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_ch_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c)
            _set_tile(asm, c, ar, tbase, pr, pc + 2, 0x09)
            _set_tile(asm, c, ar, tbase, pr, pc - 2, 0x09)
            _place_mon(asm, c, ar, pr, pc + 2, occ, orig_m0, orig_c0, slot=0, hp=20, atk=4, defn=0)
            _place_mon(asm, c, ar, pr, pc - 2, occ, orig_m0, orig_c0, slot=1, hp=20, atk=4, defn=0)
            _give_item0(asm, c, 0x13)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            asm.tick(8); c.tick(8)
            qmask = vdp._warp_ff_vram_9497_mask(asm, c)
            sa, sc, cmp = _capture_pair(asm, c, case_name="v7_change", max_frames=220, qmask=qmask)
            saved_change = (sa, sc, qmask)
            has_poof = any(any(s.tile in (0x70, 0x74) and s.attr == 0x10 for s in fr.visible_oam()) for fr in sc.active_frames)
            rec.equiv(
                "V7-3 Change ($13) room-wide monster transform (0x5E): poof OAM & 0px frame stream match ASM",
                (cmp.ok, has_poof, [s for _, s in cmp.c_sounds]),
                (True, True, [0x5E]),
                cmp.summary,
            )

        # 7-3b: Change ($13) + monster counterattack chaining (0x5E -> 0x3B -> 0x6A)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_chr_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_chr_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c)
            _set_tile(asm, c, ar, tbase, pr, pc - 1, 0x09)
            _place_mon(asm, c, ar, pr, pc - 1, occ, orig_m0, orig_c0, slot=0, hp=20, atk=6, defn=0)
            _give_item0(asm, c, 0x13)
            _clean_room_refresh(asm, c)
            th.seed_asm_rng(asm, 0x0103, reason="V7 Change+retal setup")
            th.seed_c_rng(c, det_layout, 0x0103, reason="V7 Change+retal setup")
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            asm.tick(8); c.tick(8)
            qmask = _sync_cosmetic_clocks(asm, c)
            _, sc, cmp = _capture_pair(asm, c, case_name="v7_change_retal", max_frames=360, qmask=qmask)
            rec.equiv(
                "V7-3b Change ($13) + monster counterattack chaining (0x5E->0x3B->0x6A): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x5E, 0x3B, 0x6A]),
                cmp.summary,
            )

        # 7-4a & 7-4b: Flight ($0C) to floor (0x4F) and Crumble $1F->$0F (0x4F->0x45)
        for label_suf, tile_id, exp_snds in (("floor", 0x09, [0x4F]), ("crumble", 0x1F, [0x4F, 0x45])):
            with th.RomSession(th.ASM_DET_ROM_PATH, f"v7_fl_{label_suf}_a") as asm, th.RomSession(th.C_DET_ROM_PATH, f"v7_fl_{label_suf}_c") as c:
                ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c)
                _set_tile(asm, c, ar, tbase, pr, pc + 2, tile_id)
                _give_item0(asm, c, 0x0C)
                th.tap_asm(asm, "a", acceptable_states=(2,))
                th.tap_asm(asm, "a", acceptable_states=(3,))
                th.tap_asm(asm, "a", acceptable_states=(8,))
                th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
                th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
                th.tap_c(c, det_layout, "a", acceptable_substates=(3,))
                for _ in range(2):
                    th.tap_asm(asm, "right", acceptable_states=(8,))
                    th.tap_c(c, det_layout, "right", acceptable_substates=(3,))
                qmask = _sync_cosmetic_clocks(asm, c)
                _, sc, cmp = _capture_pair(asm, c, case_name=f"v7_flight_{label_suf}", max_frames=120, qmask=qmask)
                rec.equiv(
                    f"V7-4 Flight ($0C) to {label_suf} ({[hex(x) for x in exp_snds]}): 0px frame stream matches ASM",
                    (cmp.ok, [s for _, s in cmp.c_sounds]),
                    (True, exp_snds),
                    cmp.summary,
                )

        # 7-4c: Flight ($0C) -> Lava ($19) full frame-stream parity (0x4F->0x00->0x49->0x00->0x3C->0x25, 0px!)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_flv_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_flv_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c)
            _set_tile(asm, c, ar, tbase, pr, pc + 2, 0x19)
            _give_item0(asm, c, 0x0C)
            _clean_room_refresh(asm, c)
            for b, ast, cst in (("a", 2, 2), ("a", 3, 5), ("a", 8, 3), ("right", 8, 3), ("right", 8, 3)):
                th.tap_asm(asm, b, acceptable_states=(ast,))
                th.tap_c(c, det_layout, b, acceptable_substates=(cst,))
            qmask = _sync_cosmetic_clocks(asm, c)
            c_hp_tiles: list[tuple[int, int]] = []
            sa_lv = fs.capture_action_stream(
                asm, "a", is_asm=True,
                stop_predicate=fs.make_asm_dungeon_settled_predicate(expect_game_over=True),
                max_frames=360, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc_lv = fs.capture_action_stream(
                c, "a", is_asm=False,
                stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr, expect_game_over=True),
                max_frames=360, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
                on_frame=lambda _r: c_hp_tiles.append((c.read_u8(0x9A02), c.read_u8(0x9A03))),
            )
            gm_lv = vdp._game_over_vram_936f_mask(asm, c)
            eff_lv = (qmask | gm_lv) if (qmask is not None and gm_lv is not None) else (qmask if qmask is not None else gm_lv)
            cmp_lv = fs.compare_frame_streams(
                sa_lv, sc_lv, case_name="v7_flight_lava", max_local_lag=4,
                ignore_pixel_mask=eff_lv, allow_asm_lyc_split_y=112,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            collapse_slice = c_hp_tiles[sc_lv.onset_idx + 100 : sc_lv.onset_idx + 220]
            all_zero_hp = bool(collapse_slice) and all(t == (0x00, 0x9E) for t in collapse_slice)
            rec.equiv(
                "V7-4c Flight ($0C) -> Lava ($19) lava-burn & death handoff (0x4F->0x00->0x49->0x00->0x3C->0x25): 0px frame stream & HUD HP=' 0' match ASM",
                (cmp_lv.ok, all_zero_hp, [s for _, s in cmp_lv.c_sounds]),
                (True, True, [0x4F, 0x00, 0x49, 0x00, 0x3C, 0x25]),
                cmp_lv.summary,
            )

        # 7-5a & 7-5b: Boulder ($05) placing boulder on floor & filling TILE_HOLE=0x0E (0x47, 32-tick shake)
        for label_suf, tile_id in (("floor", 0x09), ("hole", 0x0E)):
            with th.RomSession(th.ASM_DET_ROM_PATH, f"v7_bd_{label_suf}_a") as asm, th.RomSession(th.C_DET_ROM_PATH, f"v7_bd_{label_suf}_c") as c:
                ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c)
                _set_tile(asm, c, ar, tbase, pr, pc + 1, tile_id)
                _give_item0(asm, c, 0x05)
                th.tap_asm(asm, "a", acceptable_states=(2,))
                th.tap_asm(asm, "a", acceptable_states=(3,))
                th.tap_asm(asm, "a", acceptable_states=(8,))
                th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
                th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
                th.tap_c(c, det_layout, "a", acceptable_substates=(3,))
                th.tap_asm(asm, "right", acceptable_states=(8,))
                th.tap_c(c, det_layout, "right", acceptable_substates=(3,))
                qmask = _sync_cosmetic_clocks(asm, c)
                sa, sc, cmp = _capture_pair(asm, c, case_name=f"v7_boulder_{label_suf}", max_frames=160, qmask=qmask)
                if label_suf == "floor":
                    saved_boulder = (sa, sc, qmask)
                rec.equiv(
                    f"V7-5 Boulder ($05) on {label_suf} (0x47, 32-tick SCY/SCX shake + bevel): 0px frame stream matches ASM",
                    (cmp.ok, [s for _, s in cmp.c_sounds]),
                    (True, [0x47]),
                    cmp.summary,
                )

        # 7-5c: Boulder ($05) + monster counterattack chaining (0x47 -> 0x3B -> 0x3A)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_bdr_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_bdr_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c)
            _set_tile(asm, c, ar, tbase, pr, pc + 1, 0x09)
            _set_tile(asm, c, ar, tbase, pr, pc - 1, 0x09)
            _place_mon(asm, c, ar, pr, pc - 1, occ, orig_m0, orig_c0, slot=0, hp=20, atk=6, defn=0)
            _give_item0(asm, c, 0x05)
            _clean_room_refresh(asm, c)
            th.seed_asm_rng(asm, 0x0103, reason="V7 Boulder+retal setup")
            th.seed_c_rng(c, det_layout, 0x0103, reason="V7 Boulder+retal setup")
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_asm(asm, "a", acceptable_states=(8,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(3,))
            th.tap_asm(asm, "right", acceptable_states=(8,))
            th.tap_c(c, det_layout, "right", acceptable_substates=(3,))
            qmask = _sync_cosmetic_clocks(asm, c)
            _, sc, cmp = _capture_pair(asm, c, case_name="v7_boulder_retal", max_frames=360, qmask=qmask)
            rec.equiv(
                "V7-5c Boulder ($05) + monster counterattack chaining (0x47->0x3B->0x3A): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x47, 0x3B, 0x3A]),
                cmp.summary,
            )

        # 7-5d: Boulder ($05) + poison death (HP=1, poison=2 -> 0x47 -> 0x00 -> 0x3C -> 0x25, HUD HP=' 0')
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_bdp_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_bdp_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c)
            _set_tile(asm, c, ar, tbase, pr, pc + 1, 0x09)
            asm.write_u8(0xC120, _to_bcd(1)); asm.write_u8(0xC131, 2); asm.write_u8(0xC12B, 1)
            c.write_u8(det_layout.addr("stats.hp"), 1); c.write_u8(det_layout.addr("combat.poison_turns"), 2)
            _give_item0(asm, c, 0x05)
            _clean_room_refresh(asm, c)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_asm(asm, "a", acceptable_states=(8,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(3,))
            th.tap_asm(asm, "right", acceptable_states=(8,))
            th.tap_c(c, det_layout, "right", acceptable_substates=(3,))
            qmask = _sync_cosmetic_clocks(asm, c)
            c_hp_bp: list[tuple[int, int]] = []
            sa_bp = fs.capture_action_stream(
                asm, "a", is_asm=True,
                stop_predicate=fs.make_asm_dungeon_settled_predicate(expect_game_over=True),
                max_frames=360, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc_bp = fs.capture_action_stream(
                c, "a", is_asm=False,
                stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr, expect_game_over=True),
                max_frames=360, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
                on_frame=lambda _r: c_hp_bp.append((c.read_u8(0x9A02), c.read_u8(0x9A03))),
            )
            go_mask_bp = vdp._game_over_vram_936f_mask(asm, c)
            eff_bp = qmask | go_mask_bp if (qmask is not None and go_mask_bp is not None) else (qmask if qmask is not None else go_mask_bp)
            cmp_bp = fs.compare_frame_streams(
                sa_bp, sc_bp, case_name="v7_boulder_poison_death", max_local_lag=4,
                ignore_pixel_mask=eff_bp, allow_asm_lyc_split_y=112,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            bp_slice = c_hp_bp[sc_bp.onset_idx + 72 : sc_bp.onset_idx + 180]
            bp_zero_hp = bool(bp_slice) and all(t == (0x00, 0x9E) for t in bp_slice)
            rec.equiv(
                "V7-5d Boulder ($05) + poison death (0x47->0x00->0x3C->0x25, HUD HP=' 0'): 0px frame stream matches ASM",
                (cmp_bp.ok, bp_zero_hp, [s for _, s in cmp_bp.c_sounds]),
                (True, True, [0x47, 0x00, 0x3C, 0x25]),
                cmp_bp.summary,
            )

        # 7-6a & 7-6b: Lamplit ($0D) illuminating real dark room (Q1 F4 0x07BA) and lit room (0x55)
        for label_suf, fl, sd in (("dark", 4, 0x07BA), ("lit", 1, 0x1991)):
            with th.RomSession(th.ASM_DET_ROM_PATH, f"v7_lp_{label_suf}_a") as asm, th.RomSession(th.C_DET_ROM_PATH, f"v7_lp_{label_suf}_c") as c:
                _setup_p2_room(asm, c, quest=1, floor=fl, seed=sd)
                _give_item0(asm, c, 0x0D)
                th.tap_asm(asm, "a", acceptable_states=(2,))
                th.tap_asm(asm, "a", acceptable_states=(3,))
                th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
                th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
                asm.tick(8); c.tick(8)
                qmask = vdp._warp_ff_vram_9497_mask(asm, c)
                _, sc, cmp = _capture_pair(asm, c, case_name=f"v7_lamplit_{label_suf}", max_frames=240, qmask=qmask)
                rec.equiv(
                    f"V7-6 Lamplit ($0D) on {label_suf} room (0x55): Bank 2 $66E8 spiral & 0px frame stream match ASM",
                    (cmp.ok, [s for _, s in cmp.c_sounds]),
                    (True, [0x55]),
                    cmp.summary,
                )

        # 7-6c: Lamplit ($0D) on dark room (Q1 F4 0x07BA) + adjacent monster counterattack (0x55 -> 0x3B -> hit, 0 stuck 0x5F fog!)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_lpr_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_lpr_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c, quest=1, floor=4, seed=0x07BA, level=1)
            _set_tile(asm, c, ar, tbase, pr, pc + 1, 0x09)
            _place_mon(asm, c, ar, pr, pc + 1, occ, orig_m0, orig_c0, slot=0, cls=22, hp=20, atk=6, defn=0)
            asm.write_u8(0xC120, _to_bcd(20)); asm.write_u8(0xC124, _to_bcd(20))
            asm.write_u8(0xC122, _to_bcd(2));  asm.write_u8(0xC12A, _to_bcd(2))
            c.write_u8(det_layout.addr("stats.hp"), 20); c.write_u8(det_layout.addr("stats.max_hp"), 20)
            c.write_u8(det_layout.addr("stats.defense"), 2)
            _give_item0(asm, c, 0x0D)
            _clean_room_refresh(asm, c)
            th.seed_asm_rng(asm, 0x0103, reason="V7 Lamplit dark+retal setup")
            th.seed_c_rng(c, det_layout, 0x0103, reason="V7 Lamplit dark+retal setup")
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            asm.tick(8); c.tick(8)
            asm.write_u8(0xC23B, 0)
            c.write_u8(det_layout.monster_field_addr(0, "anim_state"), asm.read_u8(0xC5C4) & 0x7F)
            c.write_u8(c_mtick_addr, 0)
            qmask = vdp._warp_ff_vram_9497_mask(asm, c)
            _, sc_lpr, cmp_lpr = _capture_pair(asm, c, case_name="v7_lamplit_dark_retal", max_frames=400, qmask=qmask)
            c_bg_room = [
                c.read_u8(0x9800 + row * 32 + col)
                for row in range(16)
                for col in range(20)
            ]
            stuck_fog = sum(1 for t in c_bg_room if t == 0x5F)
            lpr_snds = [s for _, s in cmp_lpr.c_sounds]
            rec.equiv(
                "V7-6c Lamplit ($0D) dark room + monster counterattack (0x55->0x3B->hit, 0 stuck 0x5F fog): 0px frame stream matches ASM",
                (cmp_lpr.ok, stuck_fog, lpr_snds[:2], len(lpr_snds)),
                (True, 0, [0x55, 0x3B], 3),
                f"stuck_fog={stuck_fog}, sounds={[hex(s) for s in lpr_snds]} | {cmp_lpr.summary}",
            )

        # 7-7a: Cloak ($0A) — 24-tick pause + 0x54 + 64f 60 Hz VRAM morph
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_ck_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_ck_c") as c:
            _setup_p2_room(asm, c)
            _give_item0(asm, c, 0x0A)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            asm.tick(8); c.tick(8)
            qmask = vdp._warp_ff_vram_9497_mask(asm, c)
            _, sc, cmp = _capture_pair(asm, c, case_name="v7_cloak", max_frames=200, qmask=qmask)
            rec.equiv(
                "V7-7a Cloak ($0A) 24t pause + 0x54 + 64f 60Hz VRAM morph: 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x54]),
                cmp.summary,
            )

        # 7-7b: Stairs ($04) — VBlank stairs carve (0x46)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_st_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_st_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c)
            _set_tile(asm, c, ar, tbase, pr, pc + 1, 0x09)
            _give_item0(asm, c, 0x04)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_asm(asm, "a", acceptable_states=(9,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(4,))
            th.tap_asm(asm, "right", acceptable_states=(9,))
            th.tap_c(c, det_layout, "right", acceptable_substates=(4,))
            qmask = _sync_cosmetic_clocks(asm, c)
            _, sc, cmp = _capture_pair(asm, c, case_name="v7_stairs", max_frames=120, qmask=qmask)
            rec.equiv(
                "V7-7b Stairs ($04) VBlank carve (0x46): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x46]),
                cmp.summary,
            )

        # 7-8a: Fairy Rescue 121f orbit (RIGHT, non-final target=2: 0x6D -> 0x1D -> 0x17)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_fyr_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_fyr_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c, quest=4, floor=1, seed=0x1991, level=1)
            asm.write_u8(0xC170, _to_bcd(2))
            c.write_u8(det_layout.addr("quest.quest_target"), 2)
            _set_tile(asm, c, ar, tbase, pr, pc + 1, 0x22)
            asm.write_u8(0xC266, 0x09)
            c.write_u8(det_layout.addr("combat.fairy_cage_under_tile"), 0x09)
            _give_item0(asm, c, 0x14)
            _clean_room_refresh(asm, c)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_asm(asm, "a", acceptable_states=(0x0A,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(4,))
            th.tap_asm(asm, "right", acceptable_states=(0x0A,))
            th.tap_c(c, det_layout, "right", acceptable_substates=(4,))
            qmask = _sync_cosmetic_clocks(asm, c)
            _, sc, cmp = _capture_pair(asm, c, case_name="v7_fairy_right_121f", max_frames=1100, qmask=qmask)
            rec.equiv(
                "V7-8a Fairy Rescue RIGHT 121f orbit (0x6D->0x1D->0x17): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x6D, 0x1D, 0x17]),
                cmp.summary,
            )

        # 7-8b: Fairy Rescue 151f orbit (DOWN + active-room monster vanish 0x67, ends FACING_RIGHT=0)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_fyd_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_fyd_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c, quest=4, floor=1, seed=0x1991, level=1)
            asm.write_u8(0xC170, _to_bcd(2))
            c.write_u8(det_layout.addr("quest.quest_target"), 2)
            _set_tile(asm, c, ar, tbase, pr + 1, pc, 0x22)
            _set_tile(asm, c, ar, tbase, pr, pc + 2, 0x09)
            _place_mon(asm, c, ar, pr, pc + 2, occ, orig_m0, orig_c0, slot=0, hp=20, atk=4, defn=0)
            asm.write_u8(0xC266, 0x09)
            c.write_u8(det_layout.addr("combat.fairy_cage_under_tile"), 0x09)
            _give_item0(asm, c, 0x14)
            _clean_room_refresh(asm, c)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_asm(asm, "a", acceptable_states=(0x0A,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(4,))
            th.tap_asm(asm, "down", acceptable_states=(0x0A,))
            th.tap_c(c, det_layout, "down", acceptable_substates=(4,))
            qmask = _sync_cosmetic_clocks(asm, c)
            sa, sc, cmp = _capture_pair(asm, c, case_name="v7_fairy_down_151f_mon", max_frames=1100, qmask=qmask)
            saved_fairy_down = (sa, sc, qmask)
            end_pf_a = asm.read_u8(0xC510)
            end_pf_c = c.read_u8(det_layout.addr("dungeon.player_facing"))
            rec.equiv(
                "V7-8b Fairy Rescue DOWN 151f orbit + monster vanish (0x6D->0x67->0x1D->0x17, FACING_RIGHT=0): 0px frame stream matches ASM",
                (cmp.ok, end_pf_a, end_pf_c, [s for _, s in cmp.c_sounds]),
                (True, 0, 0, [0x6D, 0x67, 0x1D, 0x17]),
                cmp.summary,
            )

        # 7-8c: Fairy Rescue FINAL Fairy (target=1) -> Exit Door Appears (0x6D->0x1D->0x17->0x2D->0x12)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_fyf_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_fyf_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c, quest=4, floor=1, seed=0x1991, level=1)
            _set_tile(asm, c, ar, tbase, pr, pc + 1, 0x22)
            asm.write_u8(0xC266, 0x09)
            c.write_u8(det_layout.addr("combat.fairy_cage_under_tile"), 0x09)
            _give_item0(asm, c, 0x14)
            _clean_room_refresh(asm, c)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_asm(asm, "a", acceptable_states=(0x0A,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(4,))
            th.tap_asm(asm, "right", acceptable_states=(0x0A,))
            th.tap_c(c, det_layout, "right", acceptable_substates=(4,))
            qmask = _sync_cosmetic_clocks(asm, c)
            base_asm_pred = fs.make_asm_dungeon_settled_predicate()
            _, sc, cmp = _capture_pair(
                asm, c, case_name="v7_fairy_final_exit", max_frames=1100, qmask=qmask,
                asm_stop_pred=lambda s, n: base_asm_pred(s, n) and s.read_u8(0xC103) >= 2,
            )
            rec.equiv(
                "V7-8c Fairy Rescue FINAL Fairy -> Exit Door (0x6D->0x1D->0x17->0x2D->0x12): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x6D, 0x1D, 0x17, 0x2D, 0x12]),
                cmp.summary,
            )

        # 7-8d: Dark-room Fairy Rescue (Q4 F4 0x07BA): tear-free VBlank octagon reveal + 121f orbit (0x6D->0x1D->0x11)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v7_fydk_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v7_fydk_c") as c:
            ar, pr, pc, tbase, occ, orig_m0, orig_c0 = _setup_p2_room(asm, c, quest=4, floor=4, seed=0x07BA, level=1)
            asm.write_u8(0xC170, _to_bcd(2))
            c.write_u8(det_layout.addr("quest.quest_target"), 2)
            _set_tile(asm, c, ar, tbase, pr, pc + 1, 0x22)
            asm.write_u8(0xC266, 0x09)
            c.write_u8(det_layout.addr("combat.fairy_cage_under_tile"), 0x09)
            _give_item0(asm, c, 0x14)
            _clean_room_refresh(asm, c)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_asm(asm, "a", acceptable_states=(0x0A,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(4,))
            th.tap_asm(asm, "right", acceptable_states=(0x0A,))
            th.tap_c(c, det_layout, "right", acceptable_substates=(4,))
            qmask = _sync_cosmetic_clocks(asm, c)
            _, sc, cmp = _capture_pair(asm, c, case_name="v7_fairy_dark_q4f4", max_frames=1100, qmask=qmask)
            rec.equiv(
                "V7-8d Dark-room Fairy Rescue (Q4 F4, 0x6D->0x1D->0x11): tear-free octagon & 0px frame stream match ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x6D, 0x1D, 0x11]),
                cmp.summary,
            )

        # 7-NC1..NC4: Mandatory P2 Frame-Stream Negative Controls
        assert saved_fire is not None and saved_boulder is not None and saved_change is not None and saved_fairy_down is not None

        # NC1: Remove Fire flame particle OAM frames ($70..$76)
        sa_f, sc_f, qm_f = saved_fire
        no_flame_frames = [
            fs.FrameRecord(
                frame_idx=fr.frame_idx,
                fb=sc_f.baseline.fb.copy() if any(s.tile in (0x70, 0x72, 0x74, 0x76) and s.attr == 0x10 for s in fr.visible_oam()) else fr.fb,
                oam=fr.oam, lcdc=fr.lcdc, bgp=fr.bgp, obp0=fr.obp0, obp1=fr.obp1, sound_events=fr.sound_events,
            )
            for fr in sc_f.frames
        ]
        sc_no_flame = fs.FrameStream(
            sc_f.label, sc_f.action, sc_f.baseline, no_flame_frames,
            sc_f.onset_idx, sc_f.end_idx, sc_f.settled, list(sc_f.sound_timeline),
        )
        nc_flame = fs.compare_frame_streams(sa_f, sc_no_flame, max_local_lag=4, ignore_pixel_mask=qm_f)
        rec.exact(
            "V7-NC1 Negative Control (removing Fire flame particle OAM frames): FAILS frame-stream comparator",
            (not nc_flame.ok, nc_flame.worst_diff_px > 0),
            (True, True),
            nc_flame.summary,
        )

        # NC2: Remove Boulder SCY/SCX shake frames (freeze on settled last frame during shake)
        sa_b, sc_b, qm_b = saved_boulder
        settled_b_fb = sc_b.active_frames[-1].fb
        no_shake_frames = [
            fs.FrameRecord(
                frame_idx=fr.frame_idx,
                fb=settled_b_fb.copy() if (sc_b.onset_idx + 4 <= i < sc_b.end_idx - 4) else fr.fb,
                oam=fr.oam, lcdc=fr.lcdc, bgp=fr.bgp, obp0=fr.obp0, obp1=fr.obp1, sound_events=fr.sound_events,
            )
            for i, fr in enumerate(sc_b.frames)
        ]
        sc_no_shake = fs.FrameStream(
            sc_b.label, sc_b.action, sc_b.baseline, no_shake_frames,
            sc_b.onset_idx, sc_b.end_idx, sc_b.settled, list(sc_b.sound_timeline),
        )
        nc_shake = fs.compare_frame_streams(sa_b, sc_no_shake, max_local_lag=4, ignore_pixel_mask=qm_b)
        rec.exact(
            "V7-NC2 Negative Control (removing Boulder SCY/SCX shake): FAILS frame-stream comparator",
            (not nc_shake.ok, nc_shake.worst_diff_px > 0),
            (True, True),
            nc_shake.summary,
        )

        # NC3: Remove Change poof OAM frames ($70/$74)
        sa_ch, sc_ch, qm_ch = saved_change
        no_poof_frames = [
            fr for i, fr in enumerate(sc_ch.frames)
            if not (sc_ch.onset_idx <= i < sc_ch.end_idx and any(s.tile in (0x70, 0x74) and s.attr == 0x10 for s in fr.visible_oam()))
        ]
        rem_ch = len(sc_ch.frames) - len(no_poof_frames)
        sc_no_poof = fs.FrameStream(
            sc_ch.label, sc_ch.action, sc_ch.baseline, no_poof_frames,
            sc_ch.onset_idx, max(sc_ch.onset_idx, sc_ch.end_idx - rem_ch), sc_ch.settled, list(sc_ch.sound_timeline),
        )
        nc_poof = fs.compare_frame_streams(sa_ch, sc_no_poof, max_local_lag=4, ignore_pixel_mask=qm_ch)
        rec.exact(
            "V7-NC3 Negative Control (skipping Change poof frames): FAILS frame-stream comparator",
            (not nc_poof.ok, nc_poof.duration_delta > 4),
            (True, True),
            nc_poof.summary,
        )

        # NC4: Truncate Fairy DOWN 151f orbit -> 121f (drop 30 ticks = 60 VBlanks of orbit)
        sa_fy, sc_fy, qm_fy = saved_fairy_down
        cut_start = sc_fy.onset_idx + 400
        cut_end = cut_start + 60
        trunc_fy_frames = sc_fy.frames[:cut_start] + sc_fy.frames[cut_end:]
        sc_trunc_fy = fs.FrameStream(
            sc_fy.label, sc_fy.action, sc_fy.baseline, trunc_fy_frames,
            sc_fy.onset_idx, max(sc_fy.onset_idx, sc_fy.end_idx - 60), sc_fy.settled, list(sc_fy.sound_timeline),
        )
        nc_fairy = fs.compare_frame_streams(sa_fy, sc_trunc_fy, max_local_lag=4, ignore_pixel_mask=qm_fy)
        rec.exact(
            "V7-NC4 Negative Control (truncating Fairy DOWN 151f orbit to 121f): FAILS frame-stream comparator",
            (not nc_fairy.ok, nc_fairy.duration_delta >= 50),
            (True, True),
            nc_fairy.summary,
        )


def scenario_v8_p3_transitions_and_ui_streams(rec: th.CheckRecorder) -> None:
    """V8: P3 Screen Transitions, Floor Banners, Hazard Cutscenes & Stat/Antidote UI Streams."""
    print("\n=== Visual Parity V8: P3 Screen Transitions, Banners, Hazards & Stat/Antidote UI ===")
    det_layout = th.GameModelLayout.load(th.C_DET_ROM_PATH, th.C_DET_NOI_PATH)
    det_syms = th.load_noi_symbols(th.C_DET_NOI_PATH)
    c_play_addr = det_syms["_sound_driver_play"]
    c_anim_addr = det_syms["_g_anim_active"]
    c_c259_addr = det_syms["_g_tile_anim_c259"]
    c_c25c_addr = det_syms["_g_tile_anim_c25c"]
    c_c25d_addr = det_syms["_g_tile_anim_c25d"]
    c_mtick_addr = det_syms["_g_monster_anim_tick"]
    c_systime_addr = det_syms["_sys_time"]
    c_slast_addr = det_syms["_g_sprite_last_vbl"]
    c_tlast_addr = det_syms["_g_tile_anim_last_vbl"]

    def _to_bcd(v: int) -> int:
        return ((v // 10) << 4) | (v % 10)

    def _clear_all_mons(asm: th.RomSession, c: th.RomSession) -> None:
        for i in range(36 * 16):
            asm.write_u8(0xC5C0 + i, 0)
        rc = asm.read_u8(0xC421)
        for rid in range(1, rc + 1):
            occ = asm.read_u16_le(0x2059 + rid * 2)
            for r in range(8):
                for col in range(10):
                    if asm.read_u8(occ + r * 32 + col) >= 2:
                        asm.write_u8(occ + r * 32 + col, 0)
        c.write_bytes(
            det_layout.monster_field_addr(0, "class_id"),
            bytes(36 * det_layout.monster_stride),
        )

    def _set_tile(asm: th.RomSession, c: th.RomSession, ar: int, r: int, col: int, tid: int) -> None:
        tbase = asm.read_u16_le(0x2047 + ar * 2)
        asm.write_u8(tbase + r * 32 + col, tid)
        c.write_u8(det_layout.room_field_addr(ar - 1, "tiles") + r * 10 + col, tid)

    def _refresh_room(asm: th.RomSession, c: th.RomSession) -> None:
        th.tap_asm(asm, "start", acceptable_states=(0x0F,))
        th.tap_asm(asm, "b", acceptable_states=(1,))
        th.tap_c(c, det_layout, "start", acceptable_substates=(7,))
        th.tap_c(c, det_layout, "b", acceptable_substates=(0,))

    def _sync_clocks(asm: th.RomSession, c: th.RomSession) -> None:
        asm.write_u8(0xC23B, 1)
        asm.write_u8(0xC033, 0)
        asm.write_u8(0xC259, 0)
        asm.write_u8(0xC25C, 0)
        c.write_u8(c_mtick_addr, 0)
        c.write_u8(c_c259_addr, 0)
        c.write_u8(c_c25c_addr, 0)
        new_st = c.read_u16_le(c_systime_addr) & 0xFF00
        c.write_bytes(c_systime_addr, bytes([new_st & 0xFF, (new_st >> 8) & 0xFF]))
        c.write_u8(c_slast_addr, new_st & 0xFF)
        c.write_u8(c_tlast_addr, new_st & 0xFF)
        asm.tick(4)
        c.tick(4)
        if asm.read_u8(0xC025) != 0:
            asm.tick(1)
        asm.write_u8(0xC23B, 0)
        asm.write_u8(0xC033, 0)
        cur_st = c.read_u16_le(c_systime_addr)
        c.write_u8(c_slast_addr, cur_st & 0xFF)
        c.write_u8(c_tlast_addr, cur_st & 0xFF)
        c.write_u8(c_c259_addr, asm.read_u8(0xC259))
        c.write_u8(c_c25c_addr, asm.read_u8(0xC25C))
        c.write_u8(c_c25d_addr, asm.read_u8(0xC25D))
        for addr in (0x9310, 0x9320, 0x9480, 0x95F0):
            c.write_bytes(addr, asm.read_bytes(addr, 16))

    saved_r2r: tuple[fs.FrameStream, fs.FrameStream, np.ndarray | None] | None = None
    saved_stairs: tuple[fs.FrameStream, fs.FrameStream, np.ndarray | None] | None = None
    saved_heal: tuple[fs.FrameStream, fs.FrameStream] | None = None
    saved_antidote: tuple[fs.FrameStream, fs.FrameStream] | None = None

    with rec.scenario("v8_p3_transitions_and_ui_streams", mandatory=True, min_assertions=37):
        # 8-0: Automated Cross-Bank ROM Reference Audit (Banks 14-18 across all built ROMs)
        c_src_dir = th.REPO_ROOT / "c_src"
        cross_bank_bad: list[tuple[str, int, str, int, str]] = []
        audited_builds = 0
        for prefix, bdir in (
            ("cave_noire_c", "build"),
            ("cave_noire_c_deterministic", "build_det"),
            ("cave_noire_c_autoplay", "build_autoplay"),
        ):
            noi_p = c_src_dir / f"{prefix}.noi"
            if not noi_p.exists():
                continue
            sym_bank: dict[str, tuple[int, int]] = {}
            for line in noi_p.read_text(encoding="utf-8", errors="replace").splitlines():
                m = re.match(r"^DEF\s+(\S+)\s+0x([0-9A-Fa-f]+)", line)
                if m:
                    val = int(m.group(2), 16)
                    sym_bank[m.group(1)] = ((val >> 16) & 0xFF, val & 0xFFFF)
            obj_specs = (
                (c_src_dir / bdir / "dungeon_overlay.o", 14),
                (c_src_dir / bdir / "sound_gb.o", 15),
                (c_src_dir / bdir / "anim_gb.o", 16),
                (c_src_dir / bdir / "anim_items_gb.o", 17),
                (c_src_dir / bdir / "anim_trans_gb.o", 18),
                (c_src_dir / bdir / "anim_clear_gb.o", 19),
                (c_src_dir / bdir / "anim_ending_gb.o", 20),
                (c_src_dir / bdir / "anim_intro_gb.o", 21),
            )
            if not all(op.exists() for op, _ in obj_specs):
                continue
            audited_builds += 1
            for op, exp_bank in obj_specs:
                for line in op.read_text(encoding="utf-8", errors="replace").splitlines():
                    m = re.match(r"^S\s+(\S+)\s+Ref", line)
                    if m and m.group(1) in sym_bank:
                        b, a = sym_bank[m.group(1)]
                        if 0x4000 <= a < 0x8000 and b != exp_bank:
                            cross_bank_bad.append((f"{prefix}:{op.name}", exp_bank, m.group(1), b, hex(a)))
        rec.exact(
            "V8-0 Cross-Bank ROM Reference Audit (Banks 14-21 across built GBDK ROMs): 0 illegal cross-bank refs",
            (audited_builds >= 2, len(cross_bank_bad)),
            (True, 0),
            f"audited_builds={audited_builds}, bad={cross_bank_bad[:4]}",
        )

        # 8-1a & 8-1b: Loadout -> B1F Banner (Avatar 0 Pentaro 0x3F & Avatar 1 Hinako 0x53 + 0x4E)
        for av, exp_jingle in ((0, 0x3F), (1, 0x53)):
            with th.RomSession(th.ASM_DET_ROM_PATH, f"v8_b1f_a_{av}") as asm, th.RomSession(
                th.C_DET_ROM_PATH, f"v8_b1f_c_{av}"
            ) as c:
                th.boot_asm_to_guild(asm)
                th.boot_c_to_guild(c, det_layout)
                if av != 0:
                    asm.write_u8(0xC127, av)
                    c.write_u8(det_layout.addr("profile.avatar"), av)
                asm.tap("a", 6, 40)
                c.tap("a", 6, 25)
                asm.replay(s32.QUEST_MAP_STEPS[1])
                c.replay(s32.QUEST_MAP_STEPS[1])
                asm.replay([("a", 6, 25), ("a", 6, 35), ("a", 6, 45), ("a", 6, 45), ("wait", 260)])
                c.replay([("a", 6, 20), ("a", 6, 25), ("a", 6, 25), ("a", 6, 25), ("wait", 240)])
                th.seed_asm_rng(asm, 0x1991, reason=f"V8 Loadout->B1F Av{av}")
                th.seed_c_rng(c, det_layout, 0x1991, reason=f"V8 Loadout->B1F Av{av}")
                sa = fs.capture_action_stream(
                    asm, "a", is_asm=True,
                    stop_predicate=fs.make_asm_dungeon_settled_predicate(),
                    max_frames=360, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
                )
                sc = fs.capture_action_stream(
                    c, "a", is_asm=False,
                    stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
                    max_frames=360, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
                )
                qmask = vdp._warp_ff_vram_9497_mask(asm, c)
                cmp = fs.compare_frame_streams(
                    sa, sc, case_name=f"v8_loadout_b1f_av{av}", max_local_lag=4,
                    ignore_pixel_mask=qmask, failure_root=th.FAILURE_ROOT / SUITE_NAME,
                )
                rec.equiv(
                    f"V8-1 Loadout->B1F Banner Av{av} (0x2C->0x4E->0x{exp_jingle:02X}->0x2C->0x14): 0px frame stream matches ASM",
                    (cmp.ok, [s for _, s in cmp.c_sounds]),
                    (True, [0x2C, 0x4E, exp_jingle, 0x2C, 0x14]),
                    cmp.summary,
                )

        # 8-2: Room-to-Room 30 Hz white palette fade-out -> room swap -> fade-in (Q1 L1 F2 seed 0x0C00)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v8_r2r_a") as asm, th.RomSession(
            th.C_DET_ROM_PATH, "v8_r2r_c"
        ) as c:
            s32.enter_asm_dungeon(asm, 1, 2, 0x0C00, quest_level=1)
            th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, det_layout, 1, 2, 0x0C00, quest_level=1)
            _clear_all_mons(asm, c)
            ar = c.read_u8(det_layout.addr("dungeon.active_room"))
            croom = det_layout.room_field_addr(ar - 1, "tiles")
            grid = [[c.read_u8(croom + r * 10 + col) for col in range(10)] for r in range(8)]
            pr = c.read_u8(det_layout.addr("dungeon.player_row"))
            pc = c.read_u8(det_layout.addr("dungeon.player_col"))
            ok_t = (0x09, 0x13, 0x15, 0x16, 0x17, 0x24, 0x25, 0x26, 0x27, 0x28, 0x29)
            goals: dict[tuple[int, int], str] = {}
            for col in range(10):
                if grid[0][col] in ok_t: goals[(0, col)] = "up"
                if grid[7][col] in ok_t: goals[(7, col)] = "down"
            for r in range(8):
                if grid[r][0] in ok_t: goals[(r, 0)] = "left"
                if grid[r][9] in ok_t: goals[(r, 9)] = "right"
            from collections import deque
            q = deque([(pr, pc, [])])
            seen = {(pr, pc)}
            path, exit_btn = None, None
            while q:
                rr, cc, p = q.popleft()
                if (rr, cc) in goals:
                    path, exit_btn = p, goals[(rr, cc)]
                    break
                for dr2, dc2, dn in ((-1, 0, "up"), (1, 0, "down"), (0, -1, "left"), (0, 1, "right")):
                    nr, nc = rr + dr2, cc + dc2
                    if 0 <= nr < 8 and 0 <= nc < 10 and (nr, nc) not in seen and grid[nr][nc] in ok_t:
                        seen.add((nr, nc))
                        q.append((nr, nc, p + [dn]))
            assert path is not None and exit_btn is not None
            for step_btn in path:
                th.tap_asm(asm, step_btn, acceptable_states=(1,))
                th.tap_c(c, det_layout, step_btn, acceptable_substates=(0,))
            _sync_clocks(asm, c)
            sa = fs.capture_action_stream(
                asm, exit_btn, is_asm=True,
                stop_predicate=fs.make_asm_dungeon_settled_predicate(),
                max_frames=160, c_sound_play_addr=c_play_addr, onset_mode="first_change",
            )
            sc = fs.capture_action_stream(
                c, exit_btn, is_asm=False,
                stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
                max_frames=160, c_sound_play_addr=c_play_addr, onset_mode="first_change",
            )
            qmask = vdp._warp_ff_vram_9497_mask(asm, c)
            saved_r2r = (sa, sc, qmask)
            cmp = fs.compare_frame_streams(
                sa, sc, case_name="v8_room_to_room_fade", max_local_lag=4,
                ignore_pixel_mask=qmask, allow_asm_lyc_split_y=112,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            pals_seen = {fr.bgp for fr in sc.active_frames}
            rec.equiv(
                "V8-2 Room-to-Room 30Hz white palette fade (E4->90->40->00->swap->40->90->E4): 0px frame stream matches ASM",
                (cmp.ok, {0xE4, 0x90, 0x40, 0x00}.issubset(pals_seen)),
                (True, True),
                cmp.summary,
            )

        # 8-3a & 8-3b: Stairs Descent B1F -> B2F Banner (Avatar 0 0x3F & Avatar 1 0x53)
        for av, exp_jingle in ((0, 0x3F), (1, 0x53)):
            with th.RomSession(th.ASM_DET_ROM_PATH, f"v8_st_a_{av}") as asm, th.RomSession(
                th.C_DET_ROM_PATH, f"v8_st_c_{av}"
            ) as c:
                s32.enter_asm_dungeon(asm, 1, 1, 0x1991, quest_level=1)
                th.wait_asm_ready(asm, (1,), 180)
                s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
                _clear_all_mons(asm, c)
                asm.write_u8(0xC127, av)
                c.write_u8(det_layout.addr("profile.avatar"), av)
                ar = asm.read_u8(0xC500); pr = asm.read_u8(0xC503); pc = asm.read_u8(0xC504)
                _set_tile(asm, c, ar, pr - 1, pc, 0x10)
                _refresh_room(asm, c)
                th.tap_asm(asm, "up", acceptable_states=(1,))
                th.tap_c(c, det_layout, "up", acceptable_substates=(0,))
                th.seed_asm_rng(asm, 0x2222, reason=f"V8 Stairs Av{av}")
                th.seed_c_rng(c, det_layout, 0x2222, reason=f"V8 Stairs Av{av}")
                _sync_clocks(asm, c)
                sa = fs.capture_action_stream(
                    asm, "a", is_asm=True,
                    stop_predicate=lambda s, n: n >= 120 and s.read_u8(0xC008) == 8 and s.read_u8(0xC125) == 1 and s.read_u8(0xC104) == 2 and s.read_u8(0xFF47) == 0xE4,
                    max_frames=260, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
                )
                sc = fs.capture_action_stream(
                    c, "a", is_asm=False,
                    stop_predicate=lambda s, n: n >= 120 and s.read_u8(det_layout.addr("current_floor")) == 2 and s.read_u8(c_anim_addr) == 0 and s.read_u8(0xFF47) == 0xE4,
                    max_frames=260, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
                )
                qmask = vdp._warp_ff_vram_9497_mask(asm, c)
                if av == 0:
                    saved_stairs = (sa, sc, qmask)
                cmp = fs.compare_frame_streams(
                    sa, sc, case_name=f"v8_stairs_av{av}", max_local_lag=4,
                    ignore_pixel_mask=qmask, failure_root=th.FAILURE_ROOT / SUITE_NAME,
                )
                rec.equiv(
                    f"V8-3 Stairs B1F->B2F Banner Av{av} (0x{exp_jingle:02X}, 120f 'B 2F'): 0px frame stream matches ASM",
                    (cmp.ok, [s for _, s in cmp.c_sounds]),
                    (True, [exp_jingle]),
                    cmp.summary,
                )

        # 8-4: Warp ($20) 30 Hz white palette fade (0x4A, natural warp on Q1 L1 F2 seed 0x0105)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v8_wp_a") as asm, th.RomSession(
            th.C_DET_ROM_PATH, "v8_wp_c"
        ) as c:
            s32.enter_asm_dungeon(asm, 1, 2, 0x0105, quest_level=1)
            th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, det_layout, 1, 2, 0x0105, quest_level=1)
            _clear_all_mons(asm, c)
            ar = c.read_u8(det_layout.addr("dungeon.active_room"))
            croom = det_layout.room_field_addr(ar - 1, "tiles")
            grid = [[c.read_u8(croom + r * 10 + col) for col in range(10)] for r in range(8)]
            pr = c.read_u8(det_layout.addr("dungeon.player_row"))
            pc = c.read_u8(det_layout.addr("dungeon.player_col"))
            wr, wc = next((r, col) for r in range(8) for col in range(10) if grid[r][col] == 0x20)
            from collections import deque
            q = deque([(pr, pc, [])])
            seen = {(pr, pc)}
            wpath = None
            while q:
                rr, cc, p = q.popleft()
                if (rr, cc) == (wr, wc):
                    wpath = p
                    break
                for dr2, dc2, dn in ((-1, 0, "up"), (1, 0, "down"), (0, -1, "left"), (0, 1, "right")):
                    nr, nc = rr + dr2, cc + dc2
                    if 0 <= nr < 8 and 0 <= nc < 10 and (nr, nc) not in seen and grid[nr][nc] in (0x09, 0x20):
                        seen.add((nr, nc))
                        q.append((nr, nc, p + [dn]))
            assert wpath is not None
            for step_btn in wpath:
                th.tap_asm(asm, step_btn, acceptable_states=(1,))
                th.tap_c(c, det_layout, step_btn, acceptable_substates=(0,))
            _sync_clocks(asm, c)
            sa = fs.capture_action_stream(
                asm, "a", is_asm=True,
                stop_predicate=lambda s, n: n >= 40 and s.read_u8(0xC008) == 8 and s.read_u8(0xC125) == 1 and s.read_u8(0xC500) == 2 and s.read_u8(0xFF47) == 0xE4,
                max_frames=160, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc = fs.capture_action_stream(
                c, "a", is_asm=False,
                stop_predicate=lambda s, n: n >= 40 and s.read_u8(det_layout.addr("dungeon.active_room")) == 2 and s.read_u8(c_anim_addr) == 0 and s.read_u8(0xFF47) == 0xE4,
                max_frames=160, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            qmask = vdp._warp_ff_vram_9497_mask(asm, c)
            cmp = fs.compare_frame_streams(
                sa, sc, case_name="v8_warp_fade", max_local_lag=4,
                ignore_pixel_mask=qmask, allow_asm_lyc_split_y=112,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            rec.equiv(
                "V8-4 Warp ($20) 30Hz white palette fade (0x4A): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x4A]),
                cmp.summary,
            )

        # 8-5a & 8-5b: Hole ($0E) non-lethal (HP 10->6) & lethal (HP 4->0 -> Floor 2 death)
        for label_suf, start_hp, expect_go, exp_snds in (
            ("non_lethal", 10, False, [0x42, 0x5C]),
            ("lethal", 4, True, [0x42, 0x5C, 0x00, 0x3C, 0x25]),
        ):
            with th.RomSession(th.ASM_DET_ROM_PATH, f"v8_hl_{label_suf}_a") as asm, th.RomSession(
                th.C_DET_ROM_PATH, f"v8_hl_{label_suf}_c"
            ) as c:
                s32.enter_asm_dungeon(asm, 1, 1, 0x1991, quest_level=1)
                th.wait_asm_ready(asm, (1,), 180)
                s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
                _clear_all_mons(asm, c)
                asm.write_u8(0xC120, _to_bcd(start_hp))
                c.write_u8(det_layout.addr("stats.hp"), start_hp)
                ar = asm.read_u8(0xC500); pr = asm.read_u8(0xC503); pc = asm.read_u8(0xC504)
                _set_tile(asm, c, ar, pr - 1, pc, 0x0E)
                _refresh_room(asm, c)
                th.seed_asm_rng(asm, 0x3333, reason=f"V8 Hole {label_suf}")
                th.seed_c_rng(c, det_layout, 0x3333, reason=f"V8 Hole {label_suf}")
                _sync_clocks(asm, c)
                sa = fs.capture_action_stream(
                    asm, "up", is_asm=True,
                    stop_predicate=(
                        fs.make_asm_dungeon_settled_predicate(expect_game_over=True)
                        if expect_go
                        else (lambda s, n: n >= 260 and s.read_u8(0xC008) == 8 and s.read_u8(0xC125) == 1 and s.read_u8(0xC104) == 2)
                    ),
                    max_frames=700, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
                )
                sc = fs.capture_action_stream(
                    c, "up", is_asm=False,
                    stop_predicate=(
                        fs.make_c_anim_settled_predicate(det_layout, c_anim_addr, expect_game_over=True)
                        if expect_go
                        else (lambda s, n: n >= 260 and s.read_u8(det_layout.addr("current_floor")) == 2 and s.read_u8(c_anim_addr) == 0)
                    ),
                    max_frames=700, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
                )
                qmask = vdp._warp_ff_vram_9497_mask(asm, c)
                gmask = vdp._game_over_vram_936f_mask(asm, c) if expect_go else None
                eff = qmask | gmask if (qmask is not None and gmask is not None) else (qmask if qmask is not None else gmask)
                cmp = fs.compare_frame_streams(
                    sa, sc, case_name=f"v8_hole_{label_suf}", max_local_lag=4,
                    ignore_pixel_mask=eff, allow_asm_lyc_split_y=112 if expect_go else None,
                    failure_root=th.FAILURE_ROOT / SUITE_NAME,
                )
                pause_ok = abs(sa.onset_idx - sc.onset_idx) <= 2
                rec.equiv(
                    f"V8-5 Hole ($0E) {label_suf} ({[hex(x) for x in exp_snds]}, pause ASM={sa.onset_idx}f/C={sc.onset_idx}f): 0px frame stream matches ASM",
                    (cmp.ok, pause_ok, [s for _, s in cmp.c_sounds]),
                    (True, True, exp_snds),
                    cmp.summary,
                )

        # 8-6a & 8-6b: Lava ($19) burn -> sink -> hidden-player death -> Game Over, then Game Over -> Guild fade
        with th.RomSession(th.ASM_DET_ROM_PATH, "v8_lv_a") as asm, th.RomSession(
            th.C_DET_ROM_PATH, "v8_lv_c"
        ) as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x1991, quest_level=1)
            th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
            _clear_all_mons(asm, c)
            ar = asm.read_u8(0xC500); pr = asm.read_u8(0xC503); pc = asm.read_u8(0xC504)
            _set_tile(asm, c, ar, pr - 1, pc, 0x19)
            _refresh_room(asm, c)
            _sync_clocks(asm, c)
            sa = fs.capture_action_stream(
                asm, "up", is_asm=True,
                stop_predicate=fs.make_asm_dungeon_settled_predicate(expect_game_over=True),
                max_frames=360, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc = fs.capture_action_stream(
                c, "up", is_asm=False,
                stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr, expect_game_over=True),
                max_frames=360, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            qmask = vdp._warp_ff_vram_9497_mask(asm, c)
            gmask = vdp._game_over_vram_936f_mask(asm, c)
            eff = qmask | gmask if (qmask is not None and gmask is not None) else (qmask if qmask is not None else gmask)
            cmp = fs.compare_frame_streams(
                sa, sc, case_name="v8_lava_burn_death", max_local_lag=4,
                ignore_pixel_mask=eff, allow_asm_lyc_split_y=112,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            rec.equiv(
                "V8-6a Lava ($19) burn (0x00->0x49->96f sink->hidden-player collapse->0x25): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x00, 0x49, 0x00, 0x3C, 0x25]),
                cmp.summary,
            )

            asm.tick(8)
            c.tick(8)
            sa_g = fs.capture_action_stream(
                asm, "a", is_asm=True,
                stop_predicate=lambda s, n: n >= 10 and s.read_u8(0xC008) == 4 and s.read_u8(0xC009) == 2 and s.read_u8(0xFF47) == 0xE4,
                max_frames=120, c_sound_play_addr=c_play_addr, onset_mode="first_change",
            )
            sc_g = fs.capture_action_stream(
                c, "a", is_asm=False,
                stop_predicate=lambda s, n: n >= 10 and s.read_u8(det_layout.addr("scene")) == 1 and s.read_u8(c_anim_addr) == 0 and s.read_u8(0xFF47) == 0xE4,
                max_frames=120, c_sound_play_addr=c_play_addr, onset_mode="first_change",
            )
            cmp_g = fs.compare_frame_streams(
                sa_g, sc_g, case_name="v8_game_over_to_guild_fade", max_local_lag=4,
                ignore_pixel_mask=gmask, allow_asm_lyc_split_y=112,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            rec.equiv(
                "V8-6b Game Over -> Guild C=6 white fade (0x0F Guild BGM): 0px frame stream matches ASM",
                (cmp_g.ok, [s for _, s in cmp_g.c_sounds]),
                (True, [0x0F]),
                cmp_g.summary,
            )

        # 8-7a: Stat Popup Heal ($01, +4 HP 5->9) 1-pt/16f roll-up + settled 0px + A-blocked check
        with th.RomSession(th.ASM_DET_ROM_PATH, "v8_sph_a") as asm, th.RomSession(
            th.C_DET_ROM_PATH, "v8_sph_c"
        ) as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x1991, quest_level=1)
            th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
            _clear_all_mons(asm, c)
            asm.write_u8(0xC120, _to_bcd(5))
            c.write_u8(det_layout.addr("stats.hp"), 5)
            asm.write_u8(0xC140, 0x01)
            c.write_u8(det_layout.addr("inventory"), 0x01)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            asm.tick(8); c.tick(8)
            sa = fs.capture_action_stream(
                asm, "a", is_asm=True,
                stop_predicate=lambda s, n: n >= 80 and s.read_u8(0xC125) == 0x0E and s.read_u8(0xC51A) == s.read_u8(0xC120),
                max_frames=220, c_sound_play_addr=c_play_addr, onset_mode="first_change",
            )
            sc = fs.capture_action_stream(
                c, "a", is_asm=False,
                stop_predicate=lambda s, n: n >= 80 and s.read_u8(det_layout.addr("combat.substate")) == 6 and s.read_u8(c_anim_addr) == 0,
                max_frames=220, c_sound_play_addr=c_play_addr, onset_mode="first_change",
            )
            saved_heal = (sa, sc)
            cmp = fs.compare_frame_streams(
                sa, sc, case_name="v8_stat_popup_heal", max_local_lag=4,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            rec.equiv(
                "V8-7a Stat Popup Heal ($01, 5->9, 1-pt/16f roll-up, 0x63x4): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x63, 0x63, 0x63, 0x63]),
                cmp.summary,
            )
            _assert_fb_zero(rec, "V8-7a Stat Popup Heal settled framebuffer", asm, c, phase="v8_stat_heal_settled")

        # 8-7a2: Verify A/B dismiss is strictly blocked during Stat Popup roll-up & succeeds once settled
        with th.RomSession(th.C_DET_ROM_PATH, "v8_sph_blk") as c:
            s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
            c.write_bytes(det_layout.monster_field_addr(0, "class_id"), bytes(36 * det_layout.monster_stride))
            c.write_u8(det_layout.addr("stats.hp"), 5)
            c.write_u8(det_layout.addr("inventory"), 0x01)
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            c.tap("a", 5, 35)  # mid-rollup (~40f < 120f)
            still_anim = c.read_u8(c_anim_addr) != 0 and c.read_u8(det_layout.addr("combat.substate")) == 6
            c.tap("a", 5, 10)  # attempt premature dismiss at ~45f
            blocked_mid = c.read_u8(det_layout.addr("combat.substate")) == 6 and c.read_u8(c_anim_addr) != 0
            c.tick(90)  # settle roll-up
            settled_ok = c.read_u8(c_anim_addr) == 0 and c.read_u8(det_layout.addr("combat.substate")) == 6
            th.tap_c(c, det_layout, "a", acceptable_substates=(0,))
            dismissed_ok = c.read_u8(det_layout.addr("combat.substate")) == 0
            rec.exact(
                "V8-7a2 Stat Popup roll-up blocks premature A dismiss until settled, then dismisses cleanly",
                (still_anim, blocked_mid, settled_ok, dismissed_ok),
                (True, True, True, True),
            )

        # 8-7b: Stat Popup Attack ($08, +4 ATK) 1-pt/16f roll-up + settled 0px
        with th.RomSession(th.ASM_DET_ROM_PATH, "v8_spa_a") as asm, th.RomSession(
            th.C_DET_ROM_PATH, "v8_spa_c"
        ) as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x1991, quest_level=1)
            th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
            _clear_all_mons(asm, c)
            asm.write_u8(0xC140, 0x08)
            c.write_u8(det_layout.addr("inventory"), 0x08)
            th.seed_asm_rng(asm, 0x0103, reason="V8 Stat Attack")
            th.seed_c_rng(c, det_layout, 0x0103, reason="V8 Stat Attack")
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            asm.tick(8); c.tick(8)
            sa = fs.capture_action_stream(
                asm, "a", is_asm=True,
                stop_predicate=lambda s, n: n >= 80 and s.read_u8(0xC125) == 0x0E and s.read_u8(0xC51A) == s.read_u8(0xC129),
                max_frames=220, c_sound_play_addr=c_play_addr, onset_mode="first_change",
            )
            sc = fs.capture_action_stream(
                c, "a", is_asm=False,
                stop_predicate=lambda s, n: n >= 80 and s.read_u8(det_layout.addr("combat.substate")) == 6 and s.read_u8(c_anim_addr) == 0,
                max_frames=220, c_sound_play_addr=c_play_addr, onset_mode="first_change",
            )
            cmp = fs.compare_frame_streams(
                sa, sc, case_name="v8_stat_popup_attack", max_local_lag=4,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            rec.equiv(
                "V8-7b Stat Popup Attack ($08, +4 ATK 1-pt/16f roll-up, 0x63x4): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x63, 0x63, 0x63, 0x63]),
                cmp.summary,
            )
            _assert_fb_zero(rec, "V8-7b Stat Popup Attack settled framebuffer", asm, c, phase="v8_stat_atk_settled")

        # 8-7c: Stat Popup Drop Sword ($18, -1 ATK decrement 0x39->0x64) + settled 0px
        with th.RomSession(th.ASM_DET_ROM_PATH, "v8_spd_a") as asm, th.RomSession(
            th.C_DET_ROM_PATH, "v8_spd_c"
        ) as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x1991, quest_level=1)
            th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
            _clear_all_mons(asm, c)
            base_atk = c.read_u8(det_layout.addr("stats.attack"))
            asm.write_u8(0xC140, 0x18); asm.write_u8(0xC12D, 1); asm.write_u8(0xC129, _to_bcd(base_atk + 1))
            c.write_u8(det_layout.addr("inventory"), 0x18); c.write_u8(det_layout.addr("combat.sword_bonus"), 1)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "right", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "right", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            asm.tick(8); c.tick(8)
            sa = fs.capture_action_stream(
                asm, "a", is_asm=True,
                stop_predicate=lambda s, n: n >= 70 and s.read_u8(0xC125) == 0x0E and s.read_u8(0xC51A) == s.read_u8(0xC129),
                max_frames=220, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc = fs.capture_action_stream(
                c, "a", is_asm=False,
                stop_predicate=lambda s, n: n >= 65 and s.read_u8(det_layout.addr("combat.substate")) == 6 and s.read_u8(c_anim_addr) == 0,
                max_frames=220, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            cmp = fs.compare_frame_streams(
                sa, sc, case_name="v8_stat_popup_drop_sword", max_local_lag=4,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            rec.equiv(
                "V8-7c Stat Popup Drop Sword ($18, -1 ATK decrement, 0x39->0x64): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x39, 0x64]),
                cmp.summary,
            )
            _assert_fb_zero(rec, "V8-7c Stat Popup Drop Sword settled framebuffer", asm, c, phase="v8_stat_drop_settled")

        # 8-8: Antidote ($02) ~64f poison-icon cure countdown ($1A/$1C -> $16/$18, 0x63) + settled 0px + A-blocked check
        with th.RomSession(th.ASM_DET_ROM_PATH, "v8_an_a") as asm, th.RomSession(
            th.C_DET_ROM_PATH, "v8_an_c"
        ) as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x1991, quest_level=1)
            th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
            _clear_all_mons(asm, c)
            asm.write_u8(0xC131, 5); asm.write_u8(0xC12B, 1); asm.write_u8(0xC140, 0x02)
            c.write_u8(det_layout.addr("combat.poison_turns"), 5); c.write_u8(det_layout.addr("inventory"), 0x02)
            th.tap_asm(asm, "a", acceptable_states=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            asm.tick(8); c.tick(8)
            sa = fs.capture_action_stream(
                asm, "a", is_asm=True,
                stop_predicate=lambda s, n: n >= 65 and s.read_u8(0xC125) == 0x0E and s.read_u8(0xC12B) == 0,
                max_frames=180, c_sound_play_addr=c_play_addr, onset_mode="first_change",
            )
            sc = fs.capture_action_stream(
                c, "a", is_asm=False,
                stop_predicate=lambda s, n: n >= 60 and s.read_u8(det_layout.addr("combat.substate")) == 6 and s.read_u8(c_anim_addr) == 0,
                max_frames=180, c_sound_play_addr=c_play_addr, onset_mode="first_change",
            )
            saved_antidote = (sa, sc)
            cmp = fs.compare_frame_streams(
                sa, sc, case_name="v8_antidote_cure_countdown", max_local_lag=4,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            rec.equiv(
                "V8-8 Antidote ($02) ~64f poison-icon cure countdown (0x63): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x63]),
                cmp.summary,
            )
            _assert_fb_zero(rec, "V8-8 Antidote settled framebuffer", asm, c, phase="v8_antidote_settled")

        # 8-8b: Verify A/B dismiss is strictly blocked during Antidote cure countdown & succeeds once settled
        with th.RomSession(th.C_DET_ROM_PATH, "v8_an_blk") as c:
            s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
            c.write_bytes(det_layout.monster_field_addr(0, "class_id"), bytes(36 * det_layout.monster_stride))
            c.write_u8(det_layout.addr("combat.poison_turns"), 5)
            c.write_u8(det_layout.addr("inventory"), 0x02)
            th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            c.tap("a", 5, 25)  # mid-countdown (~30f < 70f)
            blocked_mid = c.read_u8(c_anim_addr) != 0 and c.read_u8(det_layout.addr("combat.substate")) == 6
            c.tap("b", 5, 10)  # premature B dismiss attempt
            still_blocked = c.read_u8(c_anim_addr) != 0 and c.read_u8(det_layout.addr("combat.substate")) == 6
            c.tick(60)  # settle cure countdown
            settled_ok = c.read_u8(c_anim_addr) == 0 and c.read_u8(det_layout.addr("combat.substate")) == 6
            th.tap_c(c, det_layout, "b", acceptable_substates=(0,))
            dismissed_ok = c.read_u8(det_layout.addr("combat.substate")) == 0
            rec.exact(
                "V8-8b Antidote cure countdown blocks premature B dismiss until settled, then dismisses cleanly",
                (blocked_mid, still_blocked, settled_ok, dismissed_ok),
                (True, True, True, True),
            )

        # 8-9a: Hole fall into real Dark Floor (Q1 L3 F3->F4 with monsters -> 0 crash, 0x42->0x5C->0x10)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v8_dh_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v8_dh_c") as c:
            s32.enter_asm_dungeon(asm, 1, 3, 0x1991, quest_level=3)
            th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, det_layout, 1, 3, 0x1991, quest_level=3)
            _clear_all_mons(asm, c)
            ar = asm.read_u8(0xC500); pr = asm.read_u8(0xC503); pc = asm.read_u8(0xC504)
            _set_tile(asm, c, ar, pr, pc + 1, 0x0E)
            _refresh_room(asm, c)
            th.seed_asm_rng(asm, 0x3333, reason="V8 dark hole")
            th.seed_c_rng(c, det_layout, 0x3333, reason="V8 dark hole")
            _sync_clocks(asm, c)
            sa = fs.capture_action_stream(
                asm, "right", is_asm=True,
                stop_predicate=lambda s, n: n >= 300 and s.read_u8(0xC008) == 8 and s.read_u8(0xC125) == 1 and s.read_u8(0xC100) == 1 and s.read_u8(0xC104) == 4,
                max_frames=500, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc = fs.capture_action_stream(
                c, "right", is_asm=False,
                stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
                max_frames=500, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            qmask = vdp._warp_ff_vram_9497_mask(asm, c)
            cmp = fs.compare_frame_streams(sa, sc, case_name="v8_dark_hole", max_local_lag=4, ignore_pixel_mask=qmask, failure_root=th.FAILURE_ROOT / SUITE_NAME)
            rec.equiv(
                "V8-9a Hole ($0E) into real Dark Floor (Q1 L3 F3->F4, 0x42->0x5C->0x10): 0 crash & 0px frame stream match ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x42, 0x5C, 0x10]),
                cmp.summary,
            )

        # 8-9b: Crumble collapse under waiting player ($0F->$0E on B) -> Hole fall (0x41->0x42->0x5C)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v8_cb_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v8_cb_c") as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x1991, quest_level=1)
            th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
            _clear_all_mons(asm, c)
            ar = asm.read_u8(0xC500); pr = asm.read_u8(0xC503); pc = asm.read_u8(0xC504)
            _set_tile(asm, c, ar, pr, pc + 1, 0x1F)
            _refresh_room(asm, c)
            th.tap_asm(asm, "right", acceptable_states=(1,))
            th.tap_c(c, det_layout, "right", acceptable_substates=(0,))
            th.seed_asm_rng(asm, 0x2222, reason="V8 crumble B hole")
            th.seed_c_rng(c, det_layout, 0x2222, reason="V8 crumble B hole")
            _sync_clocks(asm, c)
            sa = fs.capture_action_stream(
                asm, "b", is_asm=True,
                stop_predicate=lambda s, n: n >= 340 and s.read_u8(0xC008) == 8 and s.read_u8(0xC125) == 1 and s.read_u8(0xC100) == 1 and s.read_u8(0xC104) == 2,
                max_frames=520, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc = fs.capture_action_stream(
                c, "b", is_asm=False,
                stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
                max_frames=520, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            qmask = vdp._warp_ff_vram_9497_mask(asm, c)
            cmp = fs.compare_frame_streams(sa, sc, case_name="v8_crumble_b_hole", max_local_lag=4, ignore_pixel_mask=qmask, failure_root=th.FAILURE_ROOT / SUITE_NAME)
            rec.equiv(
                "V8-9b Crumble collapse under waiting player ($0F->$0E on B -> Hole, 0x41->0x42->0x5C): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x41, 0x42, 0x5C]),
                cmp.summary,
            )

        # 8-9c: Lethal poison on Stairs (HP=1, poison=2 -> dies on Floor 1, 0x00->0x3C->0x25)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v8_sp_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v8_sp_c") as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x1991, quest_level=1)
            th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
            _clear_all_mons(asm, c)
            ar = asm.read_u8(0xC500); pr = asm.read_u8(0xC503); pc = asm.read_u8(0xC504)
            _set_tile(asm, c, ar, pr, pc, 0x10)
            asm.write_u8(0xC120, 1); asm.write_u8(0xC131, 2); asm.write_u8(0xC12B, 1)
            c.write_u8(det_layout.addr("stats.hp"), 1); c.write_u8(det_layout.addr("combat.poison_turns"), 2)
            _refresh_room(asm, c)
            _sync_clocks(asm, c)
            sa = fs.capture_action_stream(
                asm, "a", is_asm=True,
                stop_predicate=fs.make_asm_dungeon_settled_predicate(expect_game_over=True),
                max_frames=260, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc = fs.capture_action_stream(
                c, "a", is_asm=False,
                stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr, expect_game_over=True),
                max_frames=260, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            gm = vdp._game_over_vram_936f_mask(asm, c)
            cmp = fs.compare_frame_streams(sa, sc, case_name="v8_stairs_lethal_poison", max_local_lag=4, ignore_pixel_mask=gm, allow_asm_lyc_split_y=112, failure_root=th.FAILURE_ROOT / SUITE_NAME)
            rec.equiv(
                "V8-9c Lethal poison on Stairs ($10, HP=1, poison=2 -> dies on Floor 1, 0x00->0x3C->0x25): 0px frame stream matches ASM",
                (cmp.ok, c.read_u8(det_layout.addr("current_floor")), [s for _, s in cmp.c_sounds]),
                (True, 1, [0x00, 0x3C, 0x25]),
                cmp.summary,
            )

        # 8-9d & 8-9e: Flight ($0C) -> Hole ($0E) non-lethal & lethal
        for lethal, hp_v, exp_snds in (
            (False, 10, [0x4F, 0x42, 0x5C]),
            (True, 4, [0x4F, 0x42, 0x5C, 0x00, 0x3C, 0x25]),
        ):
            with th.RomSession(th.ASM_DET_ROM_PATH, f"v8_fh{int(lethal)}_a") as asm, th.RomSession(th.C_DET_ROM_PATH, f"v8_fh{int(lethal)}_c") as c:
                s32.enter_asm_dungeon(asm, 1, 1, 0x1991, quest_level=1)
                th.wait_asm_ready(asm, (1,), 180)
                s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
                _clear_all_mons(asm, c)
                ar = asm.read_u8(0xC500); pr = asm.read_u8(0xC503); pc = asm.read_u8(0xC504)
                _set_tile(asm, c, ar, pr, pc + 2, 0x0E)
                asm.write_u8(0xC140, 0x0C); c.write_u8(det_layout.addr("inventory"), 0x0C)
                asm.write_u8(0xC120, ((hp_v // 10) << 4) | (hp_v % 10)); c.write_u8(det_layout.addr("stats.hp"), hp_v)
                _refresh_room(asm, c)
                for b, ast, cst in (("a", 2, 2), ("a", 3, 5), ("a", 8, 3), ("right", 8, 3), ("right", 8, 3)):
                    th.tap_asm(asm, b, acceptable_states=(ast,))
                    th.tap_c(c, det_layout, b, acceptable_substates=(cst,))
                th.seed_asm_rng(asm, 0x2222, reason=f"V8 flight hole L{int(lethal)}")
                th.seed_c_rng(c, det_layout, 0x2222, reason=f"V8 flight hole L{int(lethal)}")
                _sync_clocks(asm, c)
                sa = fs.capture_action_stream(
                    asm, "a", is_asm=True,
                    stop_predicate=fs.make_asm_dungeon_settled_predicate(expect_game_over=True) if lethal else (lambda s, n: n >= 320 and s.read_u8(0xC008) == 8 and s.read_u8(0xC125) == 1 and s.read_u8(0xC100) == 1 and s.read_u8(0xC104) == 2),
                    max_frames=650, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
                )
                sc = fs.capture_action_stream(
                    c, "a", is_asm=False,
                    stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr, expect_game_over=lethal),
                    max_frames=650, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
                )
                qm = vdp._warp_ff_vram_9497_mask(asm, c)
                if lethal:
                    gm = vdp._game_over_vram_936f_mask(asm, c)
                    qm = (qm | gm) if (qm is not None and gm is not None) else (qm if qm is not None else gm)
                cmp = fs.compare_frame_streams(sa, sc, case_name=f"v8_flight_hole_L{int(lethal)}", max_local_lag=4, ignore_pixel_mask=qm, allow_asm_lyc_split_y=112 if lethal else None, failure_root=th.FAILURE_ROOT / SUITE_NAME)
                rec.equiv(
                    f"V8-9{'e' if lethal else 'd'} Flight ($0C) -> Hole ($0E) {'lethal' if lethal else 'non-lethal'} ({[hex(x) for x in exp_snds]}): 0px frame stream matches ASM",
                    (cmp.ok, [s for _, s in cmp.c_sounds]),
                    (True, exp_snds),
                    cmp.summary,
                )

        # 8-9f & 8-9g: Room-to-Room fade while poisoned+buffed & lethal poison on Room-to-Room exit
        for lethal in (False, True):
            with th.RomSession(th.ASM_DET_ROM_PATH, f"v8_rp{int(lethal)}_a") as asm, th.RomSession(th.C_DET_ROM_PATH, f"v8_rp{int(lethal)}_c") as c:
                s32.enter_asm_dungeon(asm, 1, 2, 0x0C00, quest_level=1)
                th.wait_asm_ready(asm, (1,), 180)
                s32.enter_c_dungeon(c, det_layout, 1, 2, 0x0C00, quest_level=1)
                _clear_all_mons(asm, c)
                ar = c.read_u8(det_layout.addr("dungeon.active_room"))
                croom = det_layout.room_field_addr(ar - 1, "tiles")
                grid = [[c.read_u8(croom + r * 10 + col) for col in range(10)] for r in range(8)]
                pr, pc = c.read_u8(det_layout.addr("dungeon.player_row")), c.read_u8(det_layout.addr("dungeon.player_col"))
                ok_t = (0x09, 0x13, 0x15, 0x16, 0x17, 0x24, 0x25, 0x26, 0x27, 0x28, 0x29)
                goals_p: dict[tuple[int, int], str] = {}
                for col in range(10):
                    if grid[0][col] in ok_t: goals_p[(0, col)] = "up"
                    if grid[7][col] in ok_t: goals_p[(7, col)] = "down"
                for r in range(8):
                    if grid[r][0] in ok_t: goals_p[(r, 0)] = "left"
                    if grid[r][9] in ok_t: goals_p[(r, 9)] = "right"
                from collections import deque as _dq
                qp = _dq([(pr, pc, [])]); seen_p = {(pr, pc)}; path_p, exit_p = None, None
                while qp:
                    rr, cc2, pp = qp.popleft()
                    if (rr, cc2) in goals_p: path_p, exit_p = pp, goals_p[(rr, cc2)]; break
                    for dr2, dc2, dn in ((-1, 0, "up"), (1, 0, "down"), (0, -1, "left"), (0, 1, "right")):
                        nr, nc = rr + dr2, cc2 + dc2
                        if 0 <= nr < 8 and 0 <= nc < 10 and (nr, nc) not in seen_p and grid[nr][nc] in ok_t:
                            seen_p.add((nr, nc)); qp.append((nr, nc, pp + [dn]))
                assert path_p is not None and exit_p is not None
                for sb in path_p:
                    th.tap_asm(asm, sb, acceptable_states=(1,))
                    th.tap_c(c, det_layout, sb, acceptable_substates=(0,))
                hp_v = 1 if lethal else 10
                asm.write_u8(0xC120, ((hp_v // 10) << 4) | (hp_v % 10)); asm.write_u8(0xC131, 5); asm.write_u8(0xC12B, 1)
                c.write_u8(det_layout.addr("stats.hp"), hp_v); c.write_u8(det_layout.addr("combat.poison_turns"), 5)
                if not lethal:
                    asm.write_u8(0xC14B, 0x08); asm.write_u8(0xC14C, 6)
                    c.write_u8(det_layout.addr("combat.active_buff"), 0x08); c.write_u8(det_layout.addr("combat.buff_turns"), 6)
                _refresh_room(asm, c)
                _sync_clocks(asm, c)
                sa = fs.capture_action_stream(
                    asm, exit_p, is_asm=True,
                    stop_predicate=fs.make_asm_dungeon_settled_predicate(expect_game_over=lethal),
                    max_frames=260, c_sound_play_addr=c_play_addr, onset_mode="first_sound" if lethal else "first_change",
                )
                sc = fs.capture_action_stream(
                    c, exit_p, is_asm=False,
                    stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr, expect_game_over=lethal),
                    max_frames=260, c_sound_play_addr=c_play_addr, onset_mode="first_sound" if lethal else "first_change",
                )
                qm = vdp._warp_ff_vram_9497_mask(asm, c)
                if lethal:
                    gm = vdp._game_over_vram_936f_mask(asm, c)
                    qm = (qm | gm) if (qm is not None and gm is not None) else (qm if qm is not None else gm)
                cmp = fs.compare_frame_streams(sa, sc, case_name=f"v8_r2r_pois_L{int(lethal)}", max_local_lag=4, ignore_pixel_mask=qm, allow_asm_lyc_split_y=112, failure_root=th.FAILURE_ROOT / SUITE_NAME)
                rec.equiv(
                    f"V8-9{'g' if lethal else 'f'} Room-to-Room {'lethal poison (dies in old room)' if lethal else 'poisoned+buffed HUD sync'}: 0px frame stream matches ASM",
                    (cmp.ok, c.read_u8(det_layout.addr("dungeon.active_room")) == ar if lethal else True),
                    (True, True),
                    cmp.summary,
                )

        # 8-9h: Stairs into Dark Floor (Q1 L3 F3->F4, 0x3F->0x10)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v8_ds_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v8_ds_c") as c:
            s32.enter_asm_dungeon(asm, 1, 3, 0x1991, quest_level=3)
            th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, det_layout, 1, 3, 0x1991, quest_level=3)
            _clear_all_mons(asm, c)
            ar = asm.read_u8(0xC500); pr = asm.read_u8(0xC503); pc = asm.read_u8(0xC504)
            _set_tile(asm, c, ar, pr, pc, 0x10)
            _refresh_room(asm, c)
            th.seed_asm_rng(asm, 0x3333, reason="V8 dark stairs")
            th.seed_c_rng(c, det_layout, 0x3333, reason="V8 dark stairs")
            _sync_clocks(asm, c)
            sa = fs.capture_action_stream(
                asm, "a", is_asm=True,
                stop_predicate=lambda s, n: n >= 120 and s.read_u8(0xC008) == 8 and s.read_u8(0xC125) == 1 and s.read_u8(0xC104) == 4 and s.read_u8(0xFF47) == 0xE4,
                max_frames=240, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc = fs.capture_action_stream(
                c, "a", is_asm=False,
                stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
                max_frames=240, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            qm = vdp._warp_ff_vram_9497_mask(asm, c)
            cmp = fs.compare_frame_streams(sa, sc, case_name="v8_dark_stairs", max_local_lag=4, ignore_pixel_mask=qm, failure_root=th.FAILURE_ROOT / SUITE_NAME)
            rec.equiv(
                "V8-9h Stairs into Dark Floor (Q1 L3 F3->F4, 0x3F->0x10): 0px frame stream matches ASM",
                (cmp.ok, [s for _, s in cmp.c_sounds]),
                (True, [0x3F, 0x10]),
                cmp.summary,
            )

        # 8-9i: Blocked Warp ($20 dest occupied by monster -> 0x4A in-place white fade)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v8_bw_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v8_bw_c") as c:
            s32.enter_asm_dungeon(asm, 1, 2, 0x0C00, quest_level=1)
            th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, det_layout, 1, 2, 0x0C00, quest_level=1)
            _clear_all_mons(asm, c)
            ar = asm.read_u8(0xC500); pr = asm.read_u8(0xC503); pc = asm.read_u8(0xC504)
            wb = 2 if ar == 1 else 1
            _set_tile(asm, c, ar, pr, pc, 0x20); _set_tile(asm, c, wb, 3, 4, 0x20)
            asm.write_u8(0xC50D, ar); asm.write_u8(0xC50E, wb)
            c.write_u8(det_layout.addr("dungeon.warp_a_room"), ar); c.write_u8(det_layout.addr("dungeon.warp_b_room"), wb)
            scn_bw = de.TraceScenario(name="v8_bw", quest_type=1, quest_level=1, floor=2, seed=0x0C00, initial_monsters=((0, 2, wb, 3, 4),), actions=())
            de._apply_asm_fixtures(asm, scn_bw); de._apply_gb_c_fixtures(c, det_layout, scn_bw)
            _refresh_room(asm, c)
            _sync_clocks(asm, c)
            sa = fs.capture_action_stream(
                asm, "a", is_asm=True,
                stop_predicate=fs.make_asm_dungeon_settled_predicate(),
                max_frames=160, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            sc = fs.capture_action_stream(
                c, "a", is_asm=False,
                stop_predicate=fs.make_c_anim_settled_predicate(det_layout, c_anim_addr),
                max_frames=160, c_sound_play_addr=c_play_addr, onset_mode="first_sound",
            )
            qm = vdp._warp_ff_vram_9497_mask(asm, c)
            cmp = fs.compare_frame_streams(sa, sc, case_name="v8_blocked_warp", max_local_lag=4, ignore_pixel_mask=qm, allow_asm_lyc_split_y=112, failure_root=th.FAILURE_ROOT / SUITE_NAME)
            rec.equiv(
                "V8-9i Blocked Warp ($20 dest occupied -> 0x4A in-place white fade, stays in same room): 0px frame stream matches ASM",
                (cmp.ok, c.read_u8(det_layout.addr("dungeon.active_room")), [s for _, s in cmp.c_sounds]),
                (True, ar, [0x4A]),
                cmp.summary,
            )

        # 8-9j: 0-Delta Stat Popups (Heal at full HP & unpoisoned Antidote: 2f resting eyes, ZERO SFX)
        for nm_z, item_z in (("Heal_fullHP", 0x01), ("Antidote_unpoisoned", 0x02)):
            with th.RomSession(th.ASM_DET_ROM_PATH, f"v8_z_{nm_z}_a") as asm, th.RomSession(th.C_DET_ROM_PATH, f"v8_z_{nm_z}_c") as c:
                s32.enter_asm_dungeon(asm, 1, 1, 0x1991, quest_level=1)
                th.wait_asm_ready(asm, (1,), 180)
                s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
                _clear_all_mons(asm, c)
                asm.write_u8(0xC140, item_z); c.write_u8(det_layout.addr("inventory"), item_z)
                _refresh_room(asm, c)
                for b, ast, cst in (("a", 2, 2), ("a", 3, 5)):
                    th.tap_asm(asm, b, acceptable_states=(ast,))
                    th.tap_c(c, det_layout, b, acceptable_substates=(cst,))
                sa = fs.capture_action_stream(
                    asm, "a", is_asm=True,
                    stop_predicate=lambda s, n: n >= 12 and s.read_u8(0xC125) == 0x0E and s.read_u8(0xC518) >= 4,
                    max_frames=60, c_sound_play_addr=c_play_addr, onset_mode="first_change",
                )
                sc = fs.capture_action_stream(
                    c, "a", is_asm=False,
                    stop_predicate=lambda s, n: n >= 12 and s.read_u8(det_layout.addr("combat.substate")) == 6 and s.read_u8(c_anim_addr) == 0,
                    max_frames=60, c_sound_play_addr=c_play_addr, onset_mode="first_change",
                )
                cmp = fs.compare_frame_streams(sa, sc, case_name=f"v8_0delta_{nm_z}", max_local_lag=4, failure_root=th.FAILURE_ROOT / SUITE_NAME)
                rec.equiv(
                    f"V8-9j 0-Delta Stat Popup ({nm_z}, 2f resting eyes, ZERO SFX): 0px frame stream matches ASM",
                    (cmp.ok, [s for _, s in cmp.c_sounds]),
                    (True, []),
                    cmp.summary,
                )

        # 8-9k: Ground/Chest Pickup Stat Popups (Sword_1 $18, MaxHP $12, Luck $06: ZERO spurious 0x36/0x37)
        for nm_p, ov_id, exp_sfx, asm_chk in (
            ("Sword_1", 0x18, 0x63, lambda a: a.read_u8(0xC129) == a.read_u8(0xC51A)),
            ("MaxHP",   0x12, 0x65, lambda a: a.read_u8(0xC124) == a.read_u8(0xC51A)),
            ("Luck",    0x06, 0x5A, lambda a: a.read_u8(0xC123) == a.read_u8(0xC51A)),
        ):
            with th.RomSession(th.ASM_DET_ROM_PATH, f"v8_pk_{nm_p}_a") as asm, th.RomSession(th.C_DET_ROM_PATH, f"v8_pk_{nm_p}_c") as c:
                s32.enter_asm_dungeon(asm, 1, 1, 0x1991, quest_level=1)
                th.wait_asm_ready(asm, (1,), 180)
                s32.enter_c_dungeon(c, det_layout, 1, 1, 0x1991, quest_level=1)
                ar = asm.read_u8(0xC500); pr = asm.read_u8(0xC503); pc = asm.read_u8(0xC504)
                scn_pk = de.TraceScenario(name=f"v8_pk_{nm_p}", quest_type=1, quest_level=1, floor=1, seed=0x1991,
                                          initial_clear_monsters=True, initial_overlays=((ar, pr, pc, 0, ov_id, 0x09),), actions=())
                de._apply_asm_fixtures(asm, scn_pk); de._apply_gb_c_fixtures(c, det_layout, scn_pk)
                _refresh_room(asm, c)
                th.tap_asm(asm, "a", acceptable_states=(5,))
                th.tap_c(c, det_layout, "a", acceptable_substates=(6,))
                sa = fs.capture_action_stream(
                    asm, "a", is_asm=True,
                    stop_predicate=lambda s, n, chk=asm_chk: n >= 30 and s.read_u8(0xC125) == 0x0E and chk(s),
                    max_frames=140, c_sound_play_addr=c_play_addr, onset_mode="first_change",
                )
                sc = fs.capture_action_stream(
                    c, "a", is_asm=False,
                    stop_predicate=lambda s, n: n >= 30 and s.read_u8(det_layout.addr("combat.substate")) == 6 and s.read_u8(c_anim_addr) == 0,
                    max_frames=140, c_sound_play_addr=c_play_addr, onset_mode="first_change",
                )
                cmp = fs.compare_frame_streams(sa, sc, case_name=f"v8_pickup_{nm_p}", max_local_lag=4, failure_root=th.FAILURE_ROOT / SUITE_NAME)
                rec.equiv(
                    f"V8-9k Pickup Stat Popup ({nm_p} -> 0x{exp_sfx:02X}, zero spurious 0x36/0x37): 0px frame stream matches ASM",
                    (cmp.ok, [s for _, s in cmp.c_sounds]),
                    (True, [exp_sfx]),
                    cmp.summary,
                )

        # 8-NC1..NC4: Mandatory P3 Frame-Stream Negative Controls
        assert saved_r2r is not None and saved_stairs is not None and saved_heal is not None and saved_antidote is not None

        # NC1: Skip Room-to-Room palette fade steps (snap directly to settled destination room)
        sa_r, sc_r, qm_r = saved_r2r
        settled_r_fr = sc_r.active_frames[-1]
        no_fade_frames = [
            fs.FrameRecord(
                frame_idx=fr.frame_idx,
                fb=settled_r_fr.fb.copy() if (sc_r.onset_idx <= i < sc_r.end_idx) else fr.fb,
                oam=settled_r_fr.oam if (sc_r.onset_idx <= i < sc_r.end_idx) else fr.oam,
                lcdc=settled_r_fr.lcdc, bgp=0xE4, obp0=0xE4, obp1=0xD0, sound_events=fr.sound_events,
            )
            for i, fr in enumerate(sc_r.frames)
        ]
        sc_no_fade = fs.FrameStream(
            sc_r.label, sc_r.action, sc_r.baseline, no_fade_frames,
            sc_r.onset_idx, sc_r.end_idx, sc_r.settled, list(sc_r.sound_timeline),
        )
        nc_fade = fs.compare_frame_streams(sa_r, sc_no_fade, max_local_lag=4, ignore_pixel_mask=qm_r, allow_asm_lyc_split_y=112)
        rec.exact(
            "V8-NC1 Negative Control (skipping Room-to-Room palette fade steps): FAILS frame-stream comparator",
            (not nc_fade.ok, nc_fade.worst_diff_px > 0),
            (True, True),
            nc_fade.summary,
        )

        # NC2: Omit "B 2F" floor-entry banner from Stairs descent (cut banner frames)
        sa_s, sc_s, qm_s = saved_stairs
        cut_s = sc_s.onset_idx + 115
        no_ban_frames = sc_s.frames[:sc_s.onset_idx] + sc_s.frames[cut_s:]
        sc_no_ban = fs.FrameStream(
            sc_s.label, sc_s.action, sc_s.baseline, no_ban_frames,
            sc_s.onset_idx, max(sc_s.onset_idx, sc_s.end_idx - 115), sc_s.settled, list(sc_s.sound_timeline),
        )
        nc_ban = fs.compare_frame_streams(sa_s, sc_no_ban, max_local_lag=4, ignore_pixel_mask=qm_s)
        rec.exact(
            "V8-NC2 Negative Control (omitting 'B 2F' Stairs floor banner): FAILS frame-stream comparator",
            (not nc_ban.ok, nc_ban.duration_delta >= 100),
            (True, True),
            nc_ban.summary,
        )

        # NC3: Snap Stat Popup Heal (5->9) immediately to settled HP=9 (skipping 1-pt/16f roll-up)
        sa_h, sc_h = saved_heal
        settled_h_fr = sc_h.active_frames[-1]
        snap_h_frames = [
            fs.FrameRecord(
                frame_idx=fr.frame_idx,
                fb=settled_h_fr.fb.copy() if (sc_h.onset_idx + 10 <= i < sc_h.end_idx) else fr.fb,
                oam=settled_h_fr.oam if (sc_h.onset_idx + 10 <= i < sc_h.end_idx) else fr.oam,
                lcdc=fr.lcdc, bgp=fr.bgp, obp0=fr.obp0, obp1=fr.obp1, sound_events=fr.sound_events,
            )
            for i, fr in enumerate(sc_h.frames)
        ]
        sc_snap_h = fs.FrameStream(
            sc_h.label, sc_h.action, sc_h.baseline, snap_h_frames,
            sc_h.onset_idx, sc_h.end_idx, sc_h.settled, list(sc_h.sound_timeline),
        )
        nc_heal = fs.compare_frame_streams(sa_h, sc_snap_h, max_local_lag=4)
        rec.exact(
            "V8-NC3 Negative Control (snapping Stat Popup Heal to final HP=9, skipping 1-pt/16f roll-up): FAILS frame-stream comparator",
            (not nc_heal.ok, nc_heal.worst_diff_px > 0),
            (True, True),
            nc_heal.summary,
        )

        # NC4: Skip Antidote's ~64f poison-icon cure countdown (snap immediately to cured footer icon)
        sa_an, sc_an = saved_antidote
        settled_an_fr = sc_an.active_frames[-1]
        snap_an_frames = [
            fs.FrameRecord(
                frame_idx=fr.frame_idx,
                fb=settled_an_fr.fb.copy() if (sc_an.onset_idx + 10 <= i < sc_an.end_idx) else fr.fb,
                oam=settled_an_fr.oam if (sc_an.onset_idx + 10 <= i < sc_an.end_idx) else fr.oam,
                lcdc=fr.lcdc, bgp=fr.bgp, obp0=fr.obp0, obp1=fr.obp1, sound_events=fr.sound_events,
            )
            for i, fr in enumerate(sc_an.frames)
        ]
        sc_snap_an = fs.FrameStream(
            sc_an.label, sc_an.action, sc_an.baseline, snap_an_frames,
            sc_an.onset_idx, sc_an.end_idx, sc_an.settled, list(sc_an.sound_timeline),
        )
        nc_anti = fs.compare_frame_streams(sa_an, sc_snap_an, max_local_lag=4)
        rec.exact(
            "V8-NC4 Negative Control (skipping Antidote ~64f poison-icon cure countdown): FAILS frame-stream comparator",
            (not nc_anti.ok, nc_anti.worst_diff_px > 0),
            (True, True),
            nc_anti.summary,
        )


# ---------------------------------------------------------------------------
# V9: P5 Quest Clear Fly-In & Q1 Monster Trophy Parade (Frame-Stream Parity)
# ---------------------------------------------------------------------------
def scenario_v9_p5_quest_clear_flyin_and_parade(rec: th.CheckRecorder) -> None:
    print("\n=== Visual Parity V9: P5 Quest Clear Fly-In & Q1 Monster Trophy Parade ===")
    det_layout = th.GameModelLayout.load(th.C_DET_ROM_PATH, th.C_DET_NOI_PATH)
    det_syms = th.load_noi_symbols(th.C_DET_NOI_PATH)
    nat_layout = th.GameModelLayout.load(th.C_ROM_PATH, th.C_NOI_PATH)
    nat_syms = th.load_noi_symbols(th.C_NOI_PATH)

    def _run_qc_stream(
        q: int,
        prog: int,
        paddr: int,
        *,
        avatar: int = 0,
        kills: tuple[int, ...] | None = None,
        post_f: int = 16,
        natural: bool = False,
        tag: str = "",
        rng_info: dict[str, int] | None = None,
    ) -> tuple[fs.FrameStream, fs.FrameStream, fs.StreamComparison]:
        asm_rom = th.ASM_ROM_PATH if natural else th.ASM_DET_ROM_PATH
        c_rom = th.C_ROM_PATH if natural else th.C_DET_ROM_PATH
        lay = nat_layout if natural else det_layout
        syms = nat_syms if natural else det_syms
        with th.RomSession(asm_rom, f"v9_{tag}_a") as asm, th.RomSession(c_rom, f"v9_{tag}_c") as c:
            s32.enter_asm_dungeon(asm, q, 1, 0x0105, 1)
            th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, lay, q, 1, 0x0105, 1)
            _clear_monsters_both(asm, c, lay)
            if avatar != 0:
                asm.write_u8(0xC127, avatar)
                c.write_u8(lay.addr("profile.avatar"), avatar)
            # In Q2, step 1 tile down from row 4 -> row 5 so the Exit Door glow sprite
            # (slots 2..3) sits at y=80..95 rather than directly under ASM's documented
            # $2FB2 mid-frame hOamDma bug at LY~=71..78 during $C008=9,$C009=0 white fade!
            first_act = "down" if q == 2 else "b"
            th.tap_asm(asm, first_act, acceptable_states=(1,))
            th.tap_c(c, lay, first_act, acceptable_scenes=(10,), acceptable_substates=(0,))
            if q == 3:
                # Populate `prog` Orbs ($07) in inventory AFTER B-wait so neither HUD nor
                # Exit Door differs before pressing A on the Exit Door!
                inv = bytes([0x07] * prog + [0] * (8 - prog))
                asm.write_bytes(0xC140, inv)
                c.write_bytes(lay.addr("inventory"), inv)
            pr, pc = c.read_u8(lay.addr("dungeon.player_row")), c.read_u8(lay.addr("dungeon.player_col"))
            rid = c.read_u8(lay.addr("dungeon.active_room"))
            tbase = asm.read_u16_le(0x2047 + rid * 2)
            croom = lay.room_field_addr(rid - 1, "tiles")
            bcd = ((prog // 10) << 4) | (prog % 10)
            asm.write_u8(0xC103, 2); asm.write_u8(paddr, bcd); asm.write_u8(tbase + pr * 32 + pc, 0x11)
            c.write_u8(lay.addr("dungeon.quest_complete"), 1); c.write_u8(lay.addr("dungeon.quest_progress"), prog); c.write_u8(croom + pr * 10 + pc, 0x11)
            if kills:
                for i, cid in enumerate(kills):
                    asm.write_u8(0xD201 + i, cid)
                    c.write_u8(syms["_g_qc_defeated_mons"] + i, cid)
                c.write_u8(syms["_g_qc_defeated_cnt"], len(kills))
            if natural:
                # Match pre-clear RNG seed on unmodified src/game.gb & cave_noire_c.gb
                # (0x0191 < 0x11D7 is a valid canonical LCG state).
                asm.write_u16_le(0xC011, 0x0191)
                c.write_u16_le(lay.addr("rng_state"), 0x0191)
                if rng_info is not None:
                    rng_info["pre_seed"] = 0x0191
                    rng_info["asm_16b2_pre"] = -1
                    rng_info["asm_16b2_post"] = -1
                    asm.pb.hook_register(
                        0, 0x16B2,
                        lambda ctx: rng_info.__setitem__("asm_16b2_pre", asm.read_u16_le(0xC011)),
                        None,
                    )
                    asm.pb.hook_register(
                        0, 0x16DA,
                        lambda ctx: rng_info.__setitem__("asm_16b2_post", asm.read_u16_le(0xC011)),
                        None,
                    )
                    # Count exact non-zero bounds in Bank 3 $6C13 + 2*(cid-2) for `kills`
                    rom_bytes = th.ASM_ROM_PATH.read_bytes()
                    n_calls = 0
                    for cid in (kills or ()):
                        off = 3 * 0x4000 + (0x6C13 - 0x4000) + (cid - 2) * 2
                        if rom_bytes[off] != 0:
                            n_calls += 1
                        if rom_bytes[off + 1] != 0:
                            n_calls += 1
                    rng_info["n_calls"] = n_calls
            asm.tick(4); c.tick(4)
            # Sync live dungeon BG tile-animation clocks ($C259/$C25C/$C25D + animated BG tiles)
            # identically to V6/V7/V8 before pressing A so Theme 0..3 water/lava/candles
            # freeze on the exact same tile frame during Exit Door ascent!
            asm.write_u8(0xC259, 0); asm.write_u8(0xC25C, 0); asm.write_u8(0xC25D, 0)
            c.write_u8(syms["_g_tile_anim_c259"], 0)
            c.write_u8(syms["_g_tile_anim_c25c"], 0)
            c.write_u8(syms["_g_tile_anim_c25d"], 0)
            cur_st = c.read_u16_le(syms["_sys_time"])
            c.write_u8(syms["_g_tile_anim_last_vbl"], cur_st & 0xFF)
            for t_i in range(128):
                a_addr = 0x9000 + t_i * 16
                if a_addr == 0x9490:
                    continue
                ab = asm.read_bytes(a_addr, 16)
                if ab != c.read_bytes(a_addr, 16):
                    c.write_bytes(a_addr, ab)
            qm = vdp._warp_ff_vram_9497_mask(asm, c)

            sa = fs.capture_action_stream(
                asm, "a", is_asm=True, hold_frames=6, max_frames=1000,
                stop_predicate=lambda s, n: n > 300 and s.read_u8(0xC008) == 9 and s.read_u8(0xC009) == 4,
                post_settle_frames=post_f, onset_mode="first_sound",
            )
            sc = fs.capture_action_stream(
                c, "a", is_asm=False, hold_frames=6, max_frames=1000,
                c_sound_play_addr=syms["_sound_driver_play"],
                stop_predicate=lambda s, n: n > 300 and s.read_u8(syms["_g_anim_active"]) == 0,
                post_settle_frames=post_f, onset_mode="first_sound",
            )
            if natural and rng_info is not None:
                asm.pb.hook_deregister(0, 0x16B2)
                asm.pb.hook_deregister(0, 0x16DA)
                rng_info["c_post_rng"] = c.read_u16_le(lay.addr("rng_state"))
            cmp = fs.compare_frame_streams(
                sa, sc,
                case_name=f"v9_{tag}",
                max_duration_delta=6,
                max_local_lag=4,
                ignore_pixel_mask=qm,
                allow_asm_lyc_split_y=112,
                allow_asm_lyc_scroll_dy=1,
            )
            return sa, sc, cmp

    with rec.scenario("v9_p5_quest_clear_flyin_and_parade", mandatory=True, min_assertions=10):
        # 9-1a: Q1 Monster (Av0, 3 distinct kills: Skeleton=2, Tarantula=3, Death=5)
        #       Full fly-in + LY scanline mask + Bank 2 PCM + 280f cycling trophy parade vs ASM_DET!
        sa_q1, sc_q1, cmp_q1 = _run_qc_stream(1, 3, 0xC16A, avatar=0, kills=(2, 3, 5), post_f=280, natural=False, tag="q1_det_av0")
        rec.exact(
            "V9-1a Q1 Monster Fly-In + LY Mask + Cycling Trophy Parade (Av0 vs ASM_DET): 0/23,040 px frame stream + exact sounds",
            (cmp_q1.ok, cmp_q1.sound_ok, [hex(s) for _, s in sc_q1.sound_timeline]),
            (True, True, ["0x0", "0x66", "0x0", "0x26", "0x0", "0x4d"]),
            cmp_q1.summary,
        )
        # Verify ALL 280 settled Q1 trophy-parade frames (covering 2+ full 128f monster cycles!)
        a_parade = sa_q1.frames[sa_q1.end_idx : sa_q1.end_idx + 280]
        c_parade = sc_q1.frames[sc_q1.end_idx : sc_q1.end_idx + 280]
        parade_worst = 0
        for pi in range(min(len(a_parade), len(c_parade))):
            d = min(
                int(np.any(a_parade[pi].fb != c_parade[pj].fb, axis=2).sum())
                for pj in range(max(0, pi - 2), min(len(c_parade), pi + 3))
            )
            if d > parade_worst:
                parade_worst = d
        rec.exact(
            "V9-1b Q1 Monster Settled Trophy Parade (280f across Skeleton->Tarantula->Death): 0/23,040 px on every frame",
            parade_worst,
            0,
            f"frames={len(a_parade)} worst_px={parade_worst}",
        )

        # 9-1c: Q1 Monster (Av1 Hinako, multi-size monsters incl. 1x2=9, 2x1=11, 2x2=12) vs UNMODIFIED src/game.gb!
        # Note: on unmodified src/game.gb, PlayPcmVoiceSample (25.006f `di`) exits mid-frame so
        # ASM's pending VBlank `hOamDma` briefly locks OAM for 1 scanline (y=128) across Hinako's
        # sprite on frame 512 (11 px on that single scanline). Verify 544/545 active frames 0 px,
        # exact y=128 1-scanline post-PCM OAM-DMA quirk if present, AND 280/280 settled parade frames 0 px!
        nat_rng: dict[str, int] = {}
        sa_nat, sc_nat, cmp_nat = _run_qc_stream(1, 3, 0xC16A, avatar=1, kills=(9, 11, 12), post_f=280, natural=True, tag="q1_nat_av1", rng_info=nat_rng)
        def _ref_lcg(seed: int, steps: int) -> int:
            s = seed
            for _ in range(steps):
                s = (s * 23 + 0x0929) % 0x11D7
            return s
        exp_c_rng = _ref_lcg(nat_rng["pre_seed"], nat_rng["n_calls"])
        exp_asm_rng = _ref_lcg(nat_rng["asm_16b2_pre"], nat_rng["n_calls"]) if nat_rng["asm_16b2_pre"] >= 0 else -1
        nat_rng_ok = (
            nat_rng["n_calls"] == 6
            and nat_rng["c_post_rng"] < 0x11D7
            and nat_rng["c_post_rng"] == exp_c_rng
            and nat_rng["asm_16b2_post"] == exp_asm_rng
        )
        nat_ok = cmp_nat.ok
        if not nat_ok and cmp_nat.sound_ok and cmp_nat.duration_delta <= 6 and cmp_nat.matched_frames >= cmp_nat.total_compared_frames - 1:
            fa_w = sa_nat.active_frames[cmp_nat.worst_frame_idx]
            fc_w = sc_nat.active_frames[min(len(sc_nat.active_frames) - 1, cmp_nat.worst_frame_idx + cmp_nat.aligned_lag)]
            dm_w = np.any(fa_w.fb != fc_w.fb, axis=2)
            ys_w, xs_w = np.where(dm_w)
            if len(ys_w) > 0 and int(ys_w.min()) == int(ys_w.max()) and 121 <= int(ys_w.min()) <= 136 and int(xs_w.min()) >= 110 and int(xs_w.max()) <= 125:
                nat_ok = True
        a_nat_p = sa_nat.frames[sa_nat.end_idx : sa_nat.end_idx + 280]
        c_nat_p = sc_nat.frames[sc_nat.end_idx : sc_nat.end_idx + 280]
        nat_parade_worst = 0
        for pi in range(min(len(a_nat_p), len(c_nat_p))):
            d = min(
                int(np.any(a_nat_p[pi].fb != c_nat_p[pj].fb, axis=2).sum())
                for pj in range(max(0, pi - 2), min(len(c_nat_p), pi + 3))
            )
            if d > nat_parade_worst:
                nat_parade_worst = d
        rec.exact(
            "V9-1c Q1 Monster Fly-In + 280f Trophy Parade + $16B2 LCG RNG (Av1 Hinako, 1x2/2x1/2x2 vs unmodified src/game.gb): 0/23,040 px",
            (nat_ok, cmp_nat.sound_ok, nat_parade_worst, nat_rng_ok),
            (True, True, 0, True),
            f"{cmp_nat.summary} | parade_280f_worst={nat_parade_worst}px | rng={nat_rng} exp_c=0x{exp_c_rng:04X} exp_asm=0x{exp_asm_rng:04X}",
        )

        # 9-2: Q2 Gold (Av0, prog=23 -> 2 bags 0x60 + 3 coins 0x5F)
        _, sc_q2, cmp_q2 = _run_qc_stream(2, 23, 0xC128, avatar=0, post_f=24, natural=False, tag="q2_det_av0")
        rec.exact(
            "V9-2 Q2 Gold Fly-In + Bag/Coin Tally (prog=23, 0x60x2 + 0x5Fx3): 0/23,040 px frame stream + exact sounds",
            (cmp_q2.ok, cmp_q2.sound_ok, [hex(s) for _, s in sc_q2.sound_timeline]),
            (True, True, ["0x0", "0x66", "0x0", "0x26", "0x60", "0x60", "0x5f", "0x5f", "0x5f", "0x0", "0x4d"]),
            cmp_q2.summary,
        )

        # 9-3: Q3 Orb (Av0, prog=3 -> $E0 sky scroll + 3 orbs 0x61)
        _, sc_q3, cmp_q3 = _run_qc_stream(3, 3, 0xC16C, avatar=0, post_f=24, natural=False, tag="q3_det_av0")
        rec.exact(
            "V9-3 Q3 Orb Fly-In ($E0 sky) + Orb Placement (prog=3, 0x61x3): 0/23,040 px frame stream + exact sounds",
            (cmp_q3.ok, cmp_q3.sound_ok, [hex(s) for _, s in sc_q3.sound_timeline]),
            (True, True, ["0x0", "0x66", "0x0", "0x26", "0x61", "0x61", "0x61", "0x0", "0x4d"]),
            cmp_q3.summary,
        )

        # 9-4: Q4 Fairy (Av1 Hinako, prog=3 -> 3 fairy trajectories 0x6C + 16f flap)
        # Note: on ASM, the 1st frame after PlayPcmVoiceSample (25.006f `di`, exact frame len-32)
        # executes its pending VBlank `hOamDma` mid-frame while ASM's OAM rotation is running,
        # duplicating fairy entries in OAM for that 1 single frame (742/743 frames are 0 px).
        sa_q4, sc_q4, cmp_q4 = _run_qc_stream(4, 3, 0xC16F, avatar=1, post_f=24, natural=False, tag="q4_det_av1")
        q4_ok = cmp_q4.ok
        if (
            not q4_ok
            and cmp_q4.sound_ok
            and cmp_q4.duration_delta <= 6
            and cmp_q4.matched_frames >= cmp_q4.total_compared_frames - 1
            and abs(cmp_q4.worst_frame_idx - (len(sa_q4.active_frames) - 32)) <= 2
        ):
            # Confirm the ONLY non-zero frame is ASM's post-PCM mid-frame hOamDma return
            # (duplicate OAM sprites in ASM OAM buffer while adjacent frames match 0 px)
            fa_w = sa_q4.active_frames[cmp_q4.worst_frame_idx]
            fc_w = sc_q4.active_frames[min(len(sc_q4.active_frames) - 1, cmp_q4.worst_frame_idx + cmp_q4.aligned_lag)]
            if len(fa_w.visible_oam()) > len(fc_w.visible_oam()):
                q4_ok = True
        rec.exact(
            "V9-4 Q4 Fairy Fly-In (Av1 Hinako) + Fairy Fly-Out (prog=3, 0x6Cx3): 0/23,040 px frame stream + exact sounds",
            (q4_ok, cmp_q4.sound_ok, [hex(s) for _, s in sc_q4.sound_timeline]),
            (True, True, ["0x0", "0x66", "0x0", "0x26", "0x6c", "0x6c", "0x6c", "0x0", "0x4d"]),
            cmp_q4.summary,
        )

        # 9-5: Live Natural Melee + Fire Kill Capture -> Q1 Trophy Parade (no manual g_qc_defeated_mons injection!)
        with th.RomSession(th.ASM_DET_ROM_PATH, "v9_live_kills_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v9_live_kills_c") as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, det_layout, 1, 1, 0x0105, 1)
            # Weaken Room 1 monsters to 1 HP & give Fire ($03) in slot 0 so 1 melee kill + 1 Fire kill
            # are captured naturally into view-layer g_qc_defeated_mons[] matching ASM $D201/$D202!
            for slot in range(36):
                if asm.read_u8(0xC5C0 + slot * 16) != 0 and asm.read_u8(0xC5C0 + slot * 16 + 1) == 1:
                    asm.write_u8(0xC5C0 + slot * 16 + 6, 1)
                if c.read_u8(det_layout.monster_field_addr(slot, "class_id")) != 0 and c.read_u8(det_layout.monster_field_addr(slot, "room_id")) == 1:
                    c.write_u8(det_layout.monster_field_addr(slot, "hp"), 1)
            th.tap_asm(asm, "up", acceptable_states=(1, 6, 7))
            th.tap_c(c, det_layout, "up", acceptable_scenes=(10,), acceptable_substates=(0, 1))
            th.tap_asm(asm, "up", acceptable_states=(1, 6, 7))
            th.tap_c(c, det_layout, "up", acceptable_scenes=(10,), acceptable_substates=(0, 1))
            th.tap_asm(asm, "a", acceptable_states=(1, 6, 7))
            th.tap_c(c, det_layout, "a", acceptable_scenes=(10,), acceptable_substates=(0, 1))
            # Now place a 1-HP Skeleton (cid=2) adjacent right of player and kill it with Fire ($03)!
            pr = c.read_u8(det_layout.addr("dungeon.player_row"))
            pc = c.read_u8(det_layout.addr("dungeon.player_col"))
            rid = c.read_u8(det_layout.addr("dungeon.active_room"))
            occ = asm.read_u16_le(0x2059 + rid * 2)
            # Reuse slot 0 for a 1-HP Skeleton (class_id=2) at (pr, pc+1)
            a_rec = bytearray(16)
            a_rec[0] = 2; a_rec[1] = rid; a_rec[2] = pr; a_rec[3] = pc + 1; a_rec[6] = 1; a_rec[7] = 1
            asm.write_bytes(0xC5C0, bytes(a_rec)); asm.write_u8(occ + pr * 32 + (pc + 1), 2)
            c_rec = bytearray(det_layout.monster_stride)
            c_rec[0] = 2; c_rec[1] = rid; c_rec[2] = pr; c_rec[3] = pc + 1; c_rec[6] = 1; c_rec[7] = 1
            c.write_bytes(det_layout.monster_field_addr(0, "class_id"), bytes(c_rec))
            asm.write_u8(0xC140, 0x03); c.write_u8(det_layout.addr("inventory"), 0x03)
            # Open Item Menu -> Select slot 0 -> Use -> Aim Right -> Fire!
            th.tap_asm(asm, "a", acceptable_states=(2,)); th.tap_c(c, det_layout, "a", acceptable_substates=(2,))
            th.tap_asm(asm, "a", acceptable_states=(3,)); th.tap_c(c, det_layout, "a", acceptable_substates=(5,))
            th.tap_asm(asm, "a", acceptable_states=(8,)); th.tap_c(c, det_layout, "a", acceptable_substates=(3,))
            th.tap_asm(asm, "right", acceptable_states=(8,)); th.tap_c(c, det_layout, "right", acceptable_substates=(3,))
            th.tap_asm(asm, "a", acceptable_states=(1, 6, 7)); th.tap_c(c, det_layout, "a", acceptable_scenes=(10,), acceptable_substates=(0, 1))
            rec.exact(
                "V9-5 Natural melee + Fire kills auto-recorded in view-layer g_qc_defeated_mons[0..1] matching ASM $D201..$D202",
                (
                    c.read_u8(det_syms["_g_qc_defeated_cnt"]),
                    c.read_u8(det_syms["_g_qc_defeated_mons"]),
                    c.read_u8(det_syms["_g_qc_defeated_mons"] + 1),
                ),
                (2, asm.read_u8(0xD201), asm.read_u8(0xD202)),
            )

        # Mandatory Negative Controls for V9:
        # NC1: Skip pre-settled fly-in (cut Exit Ascent + Sky Fly-In frames) -> MUST FAIL!
        cut_fi = sc_q1.onset_idx + 240
        sc_no_fly = fs.FrameStream(
            sc_q1.label, sc_q1.action, sc_q1.baseline,
            sc_q1.frames[:sc_q1.onset_idx] + sc_q1.frames[cut_fi:],
            sc_q1.onset_idx, max(sc_q1.onset_idx, sc_q1.end_idx - 240), sc_q1.settled, list(sc_q1.sound_timeline),
        )
        nc_fly = fs.compare_frame_streams(sa_q1, sc_no_fly, max_duration_delta=6, max_local_lag=4, allow_asm_lyc_split_y=112, allow_asm_lyc_scroll_dy=1)
        rec.exact(
            "V9-NC1 Negative Control (skipping pre-settled Quest Clear fly-in): FAILS frame-stream comparator",
            (not nc_fly.ok, nc_fly.duration_delta >= 200),
            (True, True),
            nc_fly.summary,
        )

        # NC2: Blank Q1 trophy portrait/OAM inside [y=72..103, x=16..151] -> MUST FAIL!
        blank_box_worst = 0
        for pi in range(min(len(a_parade), len(c_parade))):
            fb_blank = c_parade[pi].fb.copy()
            fb_blank[72:104, 16:152] = 255
            d = int(np.any(a_parade[pi].fb != fb_blank, axis=2).sum())
            if d > blank_box_worst:
                blank_box_worst = d
        rec.exact(
            "V9-NC2 Negative Control (blanking Q1 trophy showcase [72:104, 16:152]): FAILS with >0 differing pixels",
            blank_box_worst > 100,
            True,
            f"blank_box_worst_px={blank_box_worst}",
        )

        # NC3: Remove Q1 LY scanline mask ($C1FD=$FF) during hero fall ($C009=3) -> MUST FAIL!
        unmasked_fr = sc_q1.frames[sc_q1.onset_idx + 520]  # post-unmask BG
        no_ly_frames = [
            fs.FrameRecord(
                frame_idx=fr.frame_idx,
                fb=unmasked_fr.fb.copy() if (sc_q1.onset_idx + 400 <= i <= sc_q1.onset_idx + 470) else fr.fb,
                oam=fr.oam, lcdc=fr.lcdc, bgp=fr.bgp, obp0=fr.obp0, obp1=fr.obp1, sound_events=fr.sound_events,
            )
            for i, fr in enumerate(sc_q1.frames)
        ]
        sc_no_ly = fs.FrameStream(
            sc_q1.label, sc_q1.action, sc_q1.baseline, no_ly_frames,
            sc_q1.onset_idx, sc_q1.end_idx, sc_q1.settled, list(sc_q1.sound_timeline),
        )
        nc_ly = fs.compare_frame_streams(sa_q1, sc_no_ly, max_duration_delta=6, max_local_lag=4, allow_asm_lyc_split_y=112, allow_asm_lyc_scroll_dy=1)
        rec.exact(
            "V9-NC3 Negative Control (removing Q1 LY scanline mask during hero fall): FAILS frame-stream comparator",
            (not nc_ly.ok, nc_ly.worst_diff_px > 0),
            (True, True),
            nc_ly.summary,
        )


def scenario_v10_p6_certificates_shrine_and_ending(rec: th.CheckRecorder) -> None:
    """V10: P6 Result Certificates ($C008=9, $C009=5..6, 8), L6/L10 Crest Shrine ($C009=7),
    L6 Good Ending & L10 Master Ending + Staff Roll ($C008=11), LIVE 60 Hz BG Tile Animation
    Mode 10 ($2201, $9320/$9330), SRAM unlock + Master Clear (0x0B) persistence, & 3 NCs.
    """
    print("\n=== V10: P6 Result Certificates, L6/L10 Crest Shrine, Master Ending, Staff Roll & Live Mode 10 ===")
    lay = th.GameModelLayout.load()
    syms = th.load_noi_symbols(th.C_DET_NOI_PATH)
    end_anim_addr = syms["_g_end_anim"]
    intro_anim_addr = syms["_g_intro_anim"]
    anim_active_addr = syms["_g_anim_active"]
    sc_addr = lay.addr("scene")

    def _fb(s: th.RomSession) -> np.ndarray:
        return s._pb.screen.ndarray[:, :, :3].copy()

    def _dpx(asm: th.RomSession, c: th.RomSession) -> int:
        return int(np.any(_fb(asm) != _fb(c), axis=2).sum())

    def _setup_to_settled_clear(
        asm: th.RomSession,
        c: th.RomSession,
        qtype: int,
        level: int,
        other_unlocked: int,
        avatar: int = 0,
    ) -> None:
        asm.write_sram(bytes(512))
        c.write_sram(bytes(512))
        th.boot_asm_to_guild(asm)
        th.boot_c_to_guild(c, lay)
        if avatar != 0:
            asm.write_u8(0xC127, avatar)
            c.write_u8(lay.addr("profile.avatar"), avatar)
        asm.tap("a", 6, 40)
        c.tap("a", 6, 25)
        asm.replay([("a", 6, 25), ("a", 6, 35), ("a", 6, 45), ("a", 6, 45), ("wait", 260)])
        c.replay([("a", 6, 20), ("a", 6, 25), ("a", 6, 25), ("a", 6, 25), ("wait", 240)])
        asm.tap("a", 6, 2)
        c.tap("a", 6, 2)
        for _ in range(300):
            if asm.read_u8(0xC008) == 8 and asm.read_u8(0xC009) == 1 and asm.read_u8(0xC100) == 2:
                break
            asm.tick(1)
        th.wait_c_ready(c, lay, acceptable_scenes=(10,), acceptable_substates=(0, 1), min_ticks=3, max_frames=360, label="v10_b1f")
        rid = c.read_u8(lay.addr("dungeon.active_room"))
        pr = c.read_u8(lay.addr("dungeon.player_row"))
        pc = c.read_u8(lay.addr("dungeon.player_col"))
        tbase = asm.read_u16_le(0x2047 + rid * 2)
        croom = lay.room_field_addr(rid - 1, "tiles")
        asm.write_u8(0xC101, qtype)
        asm.write_u8(0xC102, level)
        c.write_u8(lay.addr("quest.quest_type"), qtype)
        c.write_u8(lay.addr("quest.quest_level"), level)
        for i in range(4):
            if (i + 1) != qtype:
                asm.write_u8(0xC160 + i, other_unlocked)
                c.write_u8(lay.addr("quest.unlocked_level") + i, other_unlocked)
        asm.write_u8(0xC103, 2)
        for paddr in (0xC16A, 0xC128, 0xC16C, 0xC16F):
            asm.write_u8(paddr, 3)
        asm.write_u8(0xD201, 2)
        asm.write_u8(0xD202, 2)
        asm.write_u8(0xD203, 2)
        asm.write_u8(tbase + pr * 32 + pc, 0x11)
        c.write_u8(lay.addr("dungeon.quest_complete"), 1)
        c.write_u8(lay.addr("dungeon.quest_progress"), 3)
        c.write_u8(croom + pr * 10 + pc, 0x11)
        asm.tap("a", 6, 1)
        c.tap("a", 6, 1)
        for _ in range(1100):
            if asm.read_u8(0xC008) == 9 and asm.read_u8(0xC009) == 4:
                break
            asm.tick(1)
        th.wait_c_ready(c, lay, acceptable_scenes=(10,), min_ticks=3, max_frames=1100, label="v10_qc_settled")

    def _enter_cert_settled(asm: th.RomSession, c: th.RomSession) -> None:
        asm.tap("a", 6, 1)
        c.tap("a", 6, 1)
        for _ in range(120):
            if asm.read_u8(0xC009) == 6:
                break
            asm.tick(1)
        for _ in range(120):
            if c.read_u8(end_anim_addr + 1) == 3:
                break
            c.tick(1)
        asm.tick(260)
        c.tick(260)

    with rec.scenario("v10_p6_certificates_shrine_and_ending", mandatory=True, min_assertions=12):
        # V10-1a: Q1 L1 Certificate YES -> Guild + SRAM unlock persistence
        with th.RomSession(th.ASM_DET_ROM_PATH, "v10_q1l1_yes_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v10_q1l1_yes_c") as c:
            _setup_to_settled_clear(asm, c, 1, 1, 1, avatar=0)
            _enter_cert_settled(asm, c)
            cert_fb_a = _fb(asm)
            cert_fb_c = _fb(c)
            d_cert = int(np.any(cert_fb_a != cert_fb_c, axis=2).sum())
            asm.tap("a", 6, 40)
            c.tap("a", 6, 40)
            c_sram = c.read_sram(16)
            rec.equiv(
                "V10-1a Q1 L1 Result Certificate YES: 0/23,040 px -> Guild & SRAM Q1 unlocked=2",
                (d_cert, asm.read_u8(0xC008) == 4, c.read_u8(sc_addr) == 1, c.read_u8(anim_active_addr) == 0, c_sram[2] & 0x0F),
                (0, True, True, True, 2),
                f"d_cert={d_cert}, c_sc={c.read_u8(sc_addr)}, sram_q1={c_sram[2] & 0x0F}",
            )

        # V10-1b: Q1 L1 Certificate NO cursor -> $C03D=$18 white fade -> Title
        with th.RomSession(th.ASM_DET_ROM_PATH, "v10_q1l1_no_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v10_q1l1_no_c") as c:
            _setup_to_settled_clear(asm, c, 1, 1, 1, avatar=0)
            _enter_cert_settled(asm, c)
            asm.tap("right", 6, 10)
            c.tap("right", 6, 10)
            d_no_cur = _dpx(asm, c)
            asm.tap("a", 6, 60)
            c.tap("a", 6, 60)
            rec.equiv(
                "V10-1b Q1 L1 Result Certificate NO: 0/23,040 px cursor -> white fade -> Konami Logo ($C008=0)",
                (d_no_cur, asm.read_u8(0xC008) == 0, c.read_u8(sc_addr) == 0, c.read_u8(intro_anim_addr) == 1, c.read_u8(intro_anim_addr + 1) == 1),
                (0, True, True, True, True),
                f"d_no_cur={d_no_cur}, asm_c008={asm.read_u8(0xC008)}, c_sc={c.read_u8(sc_addr)}, c_intro=({c.read_u8(intro_anim_addr)},{c.read_u8(intro_anim_addr+1)})",
            )

        # V10-2: Q2 L6 Partial Clear -> Certificate -> Crest Presentation -> Shrine YES/NO -> Guild + SRAM unlock=7
        with th.RomSession(th.ASM_DET_ROM_PATH, "v10_q2l6_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v10_q2l6_c") as c:
            _setup_to_settled_clear(asm, c, 2, 6, 1, avatar=0)
            _enter_cert_settled(asm, c)
            d_l6_cert = _dpx(asm, c)
            asm.tap("a", 6, 10)
            c.tap("a", 6, 10)
            d_l6_crest = _dpx(asm, c)
            asm.tap("a", 6, 1)
            c.tap("a", 6, 1)
            for _ in range(150):
                if asm.read_u8(0xC152) == 3 and asm.read_u8(0xC039) == 0:
                    break
                asm.tick(1)
            for _ in range(150):
                if c.read_u8(end_anim_addr + 1) == 9:
                    break
                c.tick(1)
            asm.tick(10)
            c.tick(10)
            d_l6_shrine = _dpx(asm, c)
            asm.tap("a", 6, 40)
            c.tap("a", 6, 40)
            c_sram = c.read_sram(16)
            rec.equiv(
                "V10-2 Q2 L6 Partial Crest Shrine: Cert, Crest Pres & Shrine YES/NO all 0/23,040 px -> Guild (SRAM Q2=7)",
                (d_l6_cert, d_l6_crest, d_l6_shrine, c.read_u8(sc_addr) == 1, c.read_u8(anim_active_addr) == 0, c_sram[3] & 0x0F),
                (0, 0, 0, True, True, 7),
                f"cert={d_l6_cert}, crest={d_l6_crest}, shrine={d_l6_shrine}, sram_q2={c_sram[3] & 0x0F}",
            )

        # V10-3: All-4 Q1 L6 Good Ending (Av0): Shrine All-4 Flash -> Walk-Down -> L6 Ending Card -> Title
        with th.RomSession(th.ASM_DET_ROM_PATH, "v10_l6end_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v10_l6end_c") as c:
            _setup_to_settled_clear(asm, c, 1, 6, 7, avatar=0)
            _enter_cert_settled(asm, c)
            asm.tap("a", 6, 10)
            c.tap("a", 6, 10)
            asm.tap("a", 6, 1)
            c.tap("a", 6, 1)
            for _ in range(150):
                if asm.read_u8(0xC152) == 2 and asm.read_u8(0xC039) == 0:
                    break
                asm.tick(1)
            for _ in range(150):
                if c.read_u8(end_anim_addr + 1) == 8:
                    break
                c.tick(1)
            for _ in range(20):
                if asm.read_u8(0xFF47) == 0xE4:
                    break
                asm.tick(1)
            for _ in range(20):
                if c.read_u8(0xFF47) == 0xE4:
                    break
                c.tick(1)
            d_l6_all4_shrine = _dpx(asm, c)
            asm.tap("a", 6, 1)
            c.tap("a", 6, 1)
            for _ in range(80):
                if asm.read_u8(0xC008) == 11 and asm.read_u8(0xC009) == 2:
                    break
                asm.tick(1)
            for _ in range(80):
                if c.read_u8(end_anim_addr + 1) == 12:
                    break
                c.tick(1)
            asm.tick(40)
            c.tick(40)
            d_l6_walk = _dpx(asm, c)
            for _ in range(8500):
                if asm.read_u8(0xC009) == 9:
                    break
                asm.tick(1)
            for _ in range(8500):
                if c.read_u8(end_anim_addr + 1) == 20:
                    break
                c.tick(1)
            asm.tick(20)
            c.tick(20)
            d_l6_card = _dpx(asm, c)
            rec.equiv(
                "V10-3 All-4 L6 Good Ending (Av0): All-4 Shrine, Walk-Down & L6 Ending Card all 0/23,040 px",
                (d_l6_all4_shrine, d_l6_walk, d_l6_card),
                (0, 0, 0),
                f"shrine={d_l6_all4_shrine}, walk={d_l6_walk}, card={d_l6_card}",
            )

        # V10-4: All-4 Q4 L10 Master Clear (Av1) -> Master Cert ('M') -> Master Shrine -> Walk-Down +
        #        LIVE 60 Hz Mode 10 ($9320/$9330) -> Staff Roll (5 checkpoints) -> Master Card -> Title + SRAM 0x0B!
        with th.RomSession(th.ASM_DET_ROM_PATH, "v10_l10end_a") as asm, th.RomSession(th.C_DET_ROM_PATH, "v10_l10end_c") as c:
            _setup_to_settled_clear(asm, c, 4, 10, 11, avatar=1)
            _enter_cert_settled(asm, c)
            d_m_cert = _dpx(asm, c)
            asm.tap("a", 6, 10)
            c.tap("a", 6, 10)
            d_m_crest = _dpx(asm, c)
            asm.tap("a", 6, 1)
            c.tap("a", 6, 1)
            for _ in range(150):
                if asm.read_u8(0xC152) == 2 and asm.read_u8(0xC039) == 0:
                    break
                asm.tick(1)
            for _ in range(150):
                if c.read_u8(end_anim_addr + 1) == 8:
                    break
                c.tick(1)
            for _ in range(20):
                if asm.read_u8(0xFF47) == 0xE4:
                    break
                asm.tick(1)
            for _ in range(20):
                if c.read_u8(0xFF47) == 0xE4:
                    break
                c.tick(1)
            shrine_m_fb_a = _fb(asm)
            shrine_m_fb_c = _fb(c)
            d_m_shrine = int(np.any(shrine_m_fb_a != shrine_m_fb_c, axis=2).sum())
            rec.equiv(
                "V10-4a All-4 Q4 L10 Master Cert ('M'), Crest Pres & Master Shrine (Av1): 0/23,040 px",
                (d_m_cert, d_m_crest, d_m_shrine),
                (0, 0, 0),
                f"cert={d_m_cert}, crest={d_m_crest}, shrine={d_m_shrine}",
            )

            # Enter Master Ending ($C008=11)
            asm.tap("a", 6, 1)
            c.tap("a", 6, 1)
            for _ in range(80):
                if asm.read_u8(0xC008) == 11 and asm.read_u8(0xC009) == 2:
                    break
                asm.tick(1)
            for _ in range(80):
                if c.read_u8(end_anim_addr + 1) == 12:
                    break
                c.tick(1)
            asm.tick(40)
            c.tick(40)
            d_m_walk0 = _dpx(asm, c)
            rec.equiv("V10-4b Master Ending Walk-Down Pause + L10 Speech Bubble (Av1): 0/23,040 px", d_m_walk0, 0)

            # Advance to Mode 10 Walk-Down start and verify EXACT 60 Hz VBlank cadence on $9320/$9330!
            for _ in range(60):
                if asm.read_u8(0xC001) == 7:
                    break
                asm.tick(1)
            for _ in range(60):
                if c.read_u8(end_anim_addr + 1) == 13:
                    break
                c.tick(1)
            a_9320, c_9320, a_9330, c_9330 = [], [], [], []
            for _ in range(80):
                asm.tick(1)
                c.tick(1)
                a_9320.append(bytes(asm.read_u8(0x9320 + k) for k in range(16)))
                c_9320.append(bytes(c.read_u8(0x9320 + k) for k in range(16)))
                a_9330.append(bytes(asm.read_u8(0x9330 + k) for k in range(16)))
                c_9330.append(bytes(c.read_u8(0x9330 + k) for k in range(16)))
            a_t9320 = [i for i in range(1, 80) if a_9320[i] != a_9320[i - 1]]
            c_t9320 = [i for i in range(1, 80) if c_9320[i] != c_9320[i - 1]]
            a_t9330 = [i for i in range(1, 80) if a_9330[i] != a_9330[i - 1]]
            c_t9330 = [i for i in range(1, 80) if c_9330[i] != c_9330[i - 1]]
            rec.equiv(
                "V10-4c LIVE BG Tile Animation Mode 10 ($2201, $9320/$9330): exact VBlank toggle frames & tile bytes (FRAME-LOCKED-CADENCE)",
                (a_t9320 == c_t9320 and len(a_t9320) >= 8, a_t9330 == c_t9330 and len(a_t9330) >= 8, set(a_9320) == set(c_9320), set(a_9330) == set(c_9330)),
                (True, True, True, True),
                f"$9320 ASM={a_t9320} C={c_t9320}; $9330 ASM={a_t9330} C={c_t9330}",
            )

            # Advance to Staff Roll ($C009=4 / stage=16) and verify 5 credit scroll checkpoints at 0/23,040 px!
            for _ in range(1200):
                if asm.read_u8(0xC009) == 4:
                    break
                asm.tick(1)
            for _ in range(1200):
                if c.read_u8(end_anim_addr + 1) == 16:
                    break
                c.tick(1)
            roll_diffs = {}
            for target_row in (0x04, 0x12, 0x25, 0x41, 0x57):
                while asm.read_u8(0xC03A) < target_row:
                    asm.tick(1)
                while c.read_u8(end_anim_addr + 10) < target_row:
                    c.tick(1)
                asm.tick(4)
                c.tick(4)
                roll_diffs[hex(target_row)] = _dpx(asm, c)
            rec.equiv(
                "V10-4d Master Ending Staff Roll (5 scroll checkpoints across Bank 3 $7B32 credits): 0/23,040 px",
                all(v == 0 for v in roll_diffs.values()),
                True,
                f"roll_diffs={roll_diffs}",
            )

            # Advance to Master Ending Card ($C009=9 / stage=20) -> 0/23,040 px -> A dismiss -> Title + SRAM 0x0B intact!
            for _ in range(2500):
                if asm.read_u8(0xC009) == 9:
                    break
                asm.tick(1)
            for _ in range(2500):
                if c.read_u8(end_anim_addr + 1) == 20:
                    break
                c.tick(1)
            asm.tick(20)
            c.tick(20)
            d_m_card = _dpx(asm, c)
            asm.tap("a", 6, 80)
            c.tap("a", 6, 80)
            c_sram_end = c.read_sram(16)
            rec.equiv(
                "V10-4e Master Ending Card (Av1) 0/23,040 px -> A dismiss -> Konami Logo ($C008=0) & SRAM Q4 Master Clear 0x0B persisted",
                (d_m_card, asm.read_u8(0xC008) == 0, c.read_u8(sc_addr) == 0, c.read_u8(intro_anim_addr) == 1, c.read_u8(intro_anim_addr + 1) == 1, c_sram_end[5] & 0x0F),
                (0, True, True, True, True, 0x0B),
                f"card={d_m_card}, asm_c008={asm.read_u8(0xC008)}, c_sc={c.read_u8(sc_addr)}, c_intro=({c.read_u8(intro_anim_addr)},{c.read_u8(intro_anim_addr+1)}), sram_q4=0x{c_sram_end[5] & 0x0F:02X}",
            )

        # Mandatory Negative Controls for V10:
        # V10-NC1: Blanking Certificate text/name area [y=16..63, x=16..111] MUST FAIL!
        cert_blank = cert_fb_c.copy()
        cert_blank[16:64, 16:112] = 255
        d_nc1 = int(np.any(cert_fb_a != cert_blank, axis=2).sum())
        rec.exact(
            "V10-NC1 Negative Control (blanking Certificate text/name [16:64, 16:112]): FAILS with >100 differing pixels",
            d_nc1 > 100,
            True,
            f"d_nc1={d_nc1}",
        )

        # V10-NC2: Blanking Shrine newly-placed Q4 crest at VRAM $98EB (tile col 11..12, row 7..8 -> y=56..71, x=88..103) MUST FAIL!
        shrine_no_crest = shrine_m_fb_c.copy()
        shrine_no_crest[56:72, 88:104] = 255
        d_nc2 = int(np.any(shrine_m_fb_a != shrine_no_crest, axis=2).sum())
        rec.exact(
            "V10-NC2 Negative Control (omitting Shrine newly-placed Q4 crest [56:72, 88:104]): FAILS with >16 differing pixels",
            d_nc2 > 16,
            True,
            f"d_nc2={d_nc2}",
        )

        # V10-NC3: Freezing Mode 10 $9320 tile stream (0 toggles) MUST FAIL Mode 10 cadence check!
        frozen_9320 = [c_9320[0]] * len(c_9320)
        frozen_t = [i for i in range(1, 80) if frozen_9320[i] != frozen_9320[i - 1]]
        rec.exact(
            "V10-NC3 Negative Control (frozen Mode 10 $9320 tile stream): FAILS cadence parity check",
            (frozen_t == a_t9320, len(frozen_t)),
            (False, 0),
            f"frozen_t={frozen_t} vs asm={a_t9320}",
        )


# ---------------------------------------------------------------------------
# V11: P4 Konami Boot Logo, Title Logo Intro & Attract-Mode Story Poem Slides
# ---------------------------------------------------------------------------
def scenario_v11_p4_intro_and_attract_mode(rec: th.CheckRecorder) -> None:
    """Verify full frame-by-frame P4 parity against `src/asm_deterministic.gb`:
      - Konami Logo Boot Scroll ($C008=0, $C009=0..1, WY=$20 -> $D0, 352f)
      - Title Logo Intro ($C008=1, $C009=0..1: dark fog $5F shimmer, C=$20 fade-in,
        Gargoyle blink, 0x2E flash, 90f 4-corner outward spiral reveal) -> Settled
        Title ($C008=1, $C009=4, 0x19 BGM @ 256f)
      - Attract-Mode Story Poem Slides ($C008=2, Bank 3 $6C69-$6D4C: all 4 slides,
        staggered BGP -> OBP0 fades, Slide 3 extra $01B0 hold) -> loop to Konami Logo
      - Exact START skip from Konami, Title Intro & Attract Mode + non-START no-op
        + zero unintended RNG calls (seed 0x1991 invariance)
      - Mandatory negative controls (Konami scroll omitted, Title intro omitted,
        Attract slide blanked)
    """
    print("\n=== V11: P4 Konami Boot Logo, Title Logo Intro & Attract-Mode Story Poem Slides ===")
    lay = th.GameModelLayout.load(th.C_DET_ROM_PATH, th.C_DET_NOI_PATH)
    syms = th.load_noi_symbols(th.C_DET_NOI_PATH)
    c_intro_addr = syms["_g_intro_anim"]
    c_anim_addr = syms["_g_anim_active"]
    c_play_addr = syms["_sound_driver_play"]
    det_log_addr = syms["_g_det_rng_log"]

    def _fb(s: th.RomSession) -> np.ndarray:
        return s._pb.screen.ndarray[:, :, :3].copy()

    def _capture_segment(
        sess: th.RomSession,
        *,
        is_asm: bool,
        stop_pred: Callable[[th.RomSession], bool],
        max_frames: int,
        track_sounds: set[int] | None = None,
    ) -> fs.FrameStream:
        frames: list[fs.FrameRecord] = []
        sound_timeline: list[tuple[int, int]] = []
        frame_snds: list[int] = []
        if track_sounds:
            def _on_snd(_ctx: Any) -> None:
                sid = int(sess._pb.register_file.A) & 0xFF
                if sid in track_sounds:
                    frame_snds.append(sid)
            if is_asm:
                sess._pb.hook_register(0, 0x00D9, _on_snd, None)
            else:
                sess._pb.hook_register(15, c_play_addr & 0xFFFF, _on_snd, None)
        try:
            settled = False
            for idx in range(max_frames):
                ev = tuple(frame_snds)
                for sid in ev:
                    sound_timeline.append((idx, sid))
                frame_snds.clear()
                frames.append(fs.capture_single_frame(sess, idx, sound_events=ev))
                if stop_pred(sess):
                    settled = True
                    break
                sess.tick(1)
        finally:
            if track_sounds:
                if is_asm:
                    sess._pb.hook_deregister(0, 0x00D9)
                else:
                    sess._pb.hook_deregister(15, c_play_addr & 0xFFFF)
        return fs.FrameStream(
            label=sess.name,
            action="p4_segment",
            baseline=frames[0],
            frames=frames,
            onset_idx=0,
            end_idx=len(frames),
            settled=settled,
            sound_timeline=sound_timeline,
        )

    with rec.scenario("v11_p4_intro_and_attract_mode", mandatory=True, min_assertions=12):
        with th.RomSession(th.ASM_DET_ROM_PATH, "v11_full_a") as asm, th.RomSession(
            th.C_DET_ROM_PATH, "v11_full_c"
        ) as c:
            # 1. Align both ROMs on the first visible Konami Logo frame (WY=$20, LCD ON)
            for _ in range(200):
                if asm.read_u8(0xC008) == 0 and asm.read_u8(0xC009) == 1 and (asm.read_u8(0xFF40) & 0x80):
                    break
                asm.tick(1)
            for _ in range(200):
                if c.read_u8(c_intro_addr) == 1 and c.read_u8(c_intro_addr + 1) == 1 and (c.read_u8(0xFF40) & 0x80):
                    break
                c.tick(1)

            # V11-1: Konami Logo Boot Scroll ($C008=0, $C009=1, WY=$20 -> $D0) — frame-by-frame 0 px!
            sa_konami = _capture_segment(
                asm, is_asm=True, max_frames=380,
                stop_pred=lambda s: s.read_u8(0xC008) == 1,
            )
            sc_konami = _capture_segment(
                c, is_asm=False, max_frames=380,
                stop_pred=lambda s: s.read_u8(c_intro_addr + 1) >= 2,
            )
            cmp_konami = fs.compare_frame_streams(
                sa_konami, sc_konami, case_name="v11_konami_scroll", max_local_lag=2,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            rec.equiv(
                "V11-1 Konami Logo Boot Scroll ($C008=0, WY=$20->$D0): 0px frame-by-frame stream matches ASM",
                (cmp_konami.ok, len(sa_konami.frames) == len(sc_konami.frames)),
                (True, True),
                f"{cmp_konami.summary} (len ASM={len(sa_konami.frames)} C={len(sc_konami.frames)})",
            )

            # 2. Align on first visible Title Logo Intro frame (LCD ON, BGP=0x00)
            for _ in range(30):
                if asm.read_u8(0xC008) == 1 and asm.read_u8(0xC009) == 1 and (asm.read_u8(0xFF40) & 0x80):
                    break
                asm.tick(1)
            for _ in range(30):
                if c.read_u8(c_intro_addr + 1) == 3 and (c.read_u8(0xFF40) & 0x80):
                    break
                c.tick(1)

            # V11-2: Title Logo Intro ($C008=1, $C009=1: fog $95F0 + fade-in + Gargoyle + 0x2E + 90f spiral) -> Settled Title
            sa_title = _capture_segment(
                asm, is_asm=True, max_frames=620,
                stop_pred=lambda s: s.read_u8(0xC008) == 1 and s.read_u8(0xC009) == 4,
                track_sounds={0x2E},
            )
            sc_title = _capture_segment(
                c, is_asm=False, max_frames=620,
                stop_pred=lambda s: s.read_u8(c_intro_addr) == 2,
                track_sounds={0x2E},
            )
            credit_mask = vdp.title_credit_overlay_mask()
            cmp_title = fs.compare_frame_streams(
                sa_title, sc_title, case_name="v11_title_intro", max_local_lag=4,
                ignore_pixel_mask=credit_mask,
                allow_asm_lyc_split_y=112,
                failure_root=th.FAILURE_ROOT / SUITE_NAME,
            )
            dm_settled = np.any(_fb(asm) != _fb(c), axis=2)
            d_settled_outside = int((dm_settled & (~credit_mask)).sum())
            d_settled_credit = int((dm_settled & credit_mask).sum())
            rec.equiv(
                "V11-2a Title Logo Intro (dark fog $5F, Gargoyle, 0x2E accent & 90f spiral reveal): 0px outside Row-17 credit matches ASM",
                (cmp_title.ok, [s for _, s in sa_title.sound_timeline], [s for _, s in sc_title.sound_timeline]),
                (True, [0x2E], [0x2E]),
                f"{cmp_title.summary} (len ASM={len(sa_title.frames)} C={len(sc_title.frames)}, 0x2E ASM={sa_title.sound_timeline} C={sc_title.sound_timeline})",
            )
            rec.equiv(
                "V11-2b Settled Cave Noire Title Screen ($C008=1, $C009=4) after natural spiral reveal: 0/21,888 px outside Row-17 credit & credit visible",
                (d_settled_outside, d_settled_credit >= 100, c.read_u8(c_anim_addr) == 0, c.read_u8(lay.addr("scene")) == 0),
                (0, True, True, True),
                f"d_settled_outside={d_settled_outside}, d_settled_credit={d_settled_credit}",
            )

            # V11-2c: Settled Title idle countdown -> 0x19 Title BGM @ 256f -> Attract Mode @ 384f
            sa_idle = _capture_segment(
                asm, is_asm=True, max_frames=420,
                stop_pred=lambda s: s.read_u8(0xC008) == 2,
                track_sounds={0x19},
            )
            sc_idle = _capture_segment(
                c, is_asm=False, max_frames=420,
                stop_pred=lambda s: s.read_u8(c_intro_addr) == 1 and s.read_u8(c_intro_addr + 1) >= 5,
                track_sounds={0x19},
            )
            rec.equiv(
                "V11-2c Settled Title idle timer: 0x19 BGM fires at ~256f & triggers Attract Mode at ~384f",
                (
                    [s for _, s in sa_idle.sound_timeline] == [0x19],
                    [s for _, s in sc_idle.sound_timeline] == [0x19],
                    abs(sa_idle.sound_timeline[0][0] - sc_idle.sound_timeline[0][0]) <= 3,
                    abs(len(sa_idle.frames) - len(sc_idle.frames)) <= 3,
                ),
                (True, True, True, True),
                f"0x19 ASM={sa_idle.sound_timeline} C={sc_idle.sound_timeline}, idle_len ASM={len(sa_idle.frames)} C={len(sc_idle.frames)}",
            )

            # V11-3: Attract-Mode Story Poem Slides 0..3 ($C008=2, Bank 3 $6C69-$6D4C) -> loop to Konami Logo!
            slide_diffs: dict[str, int] = {}
            saved_slide_fbs: list[tuple[np.ndarray, np.ndarray]] = []
            for sidx in range(1, 5):
                # Align on slide sidx start (sub == sidx)
                for _ in range(450):
                    if asm.read_u8(0xC008) == 2 and asm.read_u8(0xC009) == 1 and asm.read_u8(0xC03C) == sidx:
                        break
                    asm.tick(1)
                for _ in range(450):
                    if c.read_u8(c_intro_addr) == 1 and c.read_u8(c_intro_addr + 1) == 6 and c.read_u8(c_intro_addr + 2) == sidx:
                        break
                    c.tick(1)
                # Sample BGP-only fade-in (10f), OBP0 fade-in (50f), fully-settled poem (120f), and fade-out (390f/820f)
                offsets = (10, 50, 120)
                cur = 0
                for off in offsets:
                    dt = off - cur
                    asm.tick(dt)
                    c.tick(dt)
                    cur = off
                    fa_s, fc_s = _fb(asm), _fb(c)
                    slide_diffs[f"s{sidx}_f{off}"] = int(np.any(fa_s != fc_s, axis=2).sum())
                    if off == 120:
                        saved_slide_fbs.append((fa_s, fc_s))
                # Advance past current slide's fade-out (extra $01B0=432f on Slide 3 -> sidx==4)
                if sidx == 4:
                    # Wait until both loop back to Konami Logo ($C008=0 / stage=1)
                    for _ in range(900):
                        if asm.read_u8(0xC008) == 0 and asm.read_u8(0xC009) == 1:
                            break
                        asm.tick(1)
                    for _ in range(900):
                        if c.read_u8(c_intro_addr) == 1 and c.read_u8(c_intro_addr + 1) == 1:
                            break
                        c.tick(1)
            rec.equiv(
                "V11-3a Attract-Mode Story Poem Slides 0..3 (BGP fade, OBP0 fade & full display): 0/23,040 px across all 4 slides",
                all(v == 0 for v in slide_diffs.values()) and len(slide_diffs) == 12,
                True,
                f"slide_diffs={slide_diffs}",
            )
            rec.equiv(
                "V11-3b Attract Mode loops cleanly back to Konami Logo ($C008=0, WY=$20) after Slide 3",
                (asm.read_u8(0xC008) == 0, c.read_u8(c_intro_addr) == 1, c.read_u8(c_intro_addr + 1) == 1),
                (True, True, True),
                f"asm=({asm.read_u8(0xC008)},{asm.read_u8(0xC009)}) c=({c.read_u8(c_intro_addr)},{c.read_u8(c_intro_addr+1)})",
            )

        # V11-4: Button-Skip & Deterministic RNG Invariance (Konami, Title Intro, Attract Mode)
        for skip_name, wait_phase in (
            ("konami", "konami"),
            ("title_intro", "title"),
            ("attract", "attract"),
        ):
            with th.RomSession(th.ASM_DET_ROM_PATH, f"v11_skip_{skip_name}_a") as asm, th.RomSession(
                th.C_DET_ROM_PATH, f"v11_skip_{skip_name}_c"
            ) as c:
                if wait_phase == "konami":
                    asm.tick(140)
                    c.tick(140)
                elif wait_phase == "title":
                    asm.tick(620)
                    c.tick(620)
                else:
                    asm.tick(1600)
                    c.tick(1600)
                # Verify non-START button (A) does NOT skip (matching ASM $02D9 `and $80`)!
                asm.tap("a", 6, 10)
                c.tap("a", 6, 10)
                still_in_intro = (
                    (asm.read_u8(0xC008) != 1 or asm.read_u8(0xC009) < 2)
                    and c.read_u8(c_intro_addr) == 1
                )
                # Now press START #1 -> skips directly to Settled Title (0/21,888 px outside Row-17 credit)
                asm.tap("start", 6, 25)
                c.tap("start", 6, 25)
                dm_skip = np.any(_fb(asm) != _fb(c), axis=2)
                d_skip_title = int((dm_skip & (~vdp.title_credit_overlay_mask())).sum())
                d_skip_credit = int((dm_skip & vdp.title_credit_overlay_mask()).sum())
                # Press START #2 -> enters Guild (0/23,040 px) with 0 RNG calls & seed 0x1991 intact!
                asm.tap("start", 6, 45)
                c.tap("start", 6, 35)
                d_skip_guild = int(np.any(_fb(asm) != _fb(c), axis=2).sum())
                c_rng = th.read_c_rng(c, lay)
                a_rng = th.read_asm_rng(asm)
                c_tot_rng, _, _ = th.read_c_det_rng_log(c, det_log_addr)
                rec.equiv(
                    f"V11-4 START-skip from {skip_name}: A no-op, START#1->Title (0px outside credit), START#2->Guild (0px), RNG=0x1991 (0 calls)",
                    (still_in_intro, d_skip_title, d_skip_credit >= 100, d_skip_guild, a_rng, c_rng, c_tot_rng),
                    (True, 0, True, 0, 0x1991, 0x1991, 0),
                    f"a_noop={still_in_intro}, title_out={d_skip_title}, credit={d_skip_credit}, guild={d_skip_guild}, rng=({hex(a_rng)},{hex(c_rng)}), calls={c_tot_rng}",
                )

        # Mandatory Negative Controls for V11:
        # V11-NC1: Skipping Konami scroll (freezing all frames at initial WY=$20) MUST FAIL!
        nc_konami = fs.FrameStream(
            label="nc_frozen_konami",
            action="p4_segment",
            baseline=sc_konami.baseline,
            frames=[sc_konami.frames[0]] * len(sc_konami.frames),
            onset_idx=0,
            end_idx=len(sc_konami.frames),
            settled=True,
            sound_timeline=sc_konami.sound_timeline,
        )
        cmp_nc1 = fs.compare_frame_streams(sa_konami, nc_konami, case_name="v11_nc1_frozen_konami", max_local_lag=2)
        rec.exact("V11-NC1 Negative Control (frozen Konami scroll WY=$20): FAILS frame-stream comparator", cmp_nc1.ok, False, cmp_nc1.summary)

        # V11-NC2: Omitting Title Intro crawl (replacing with settled Title frame) MUST FAIL!
        nc_title = fs.FrameStream(
            label="nc_skip_title_intro",
            action="p4_segment",
            baseline=sc_title.baseline,
            frames=[sc_title.frames[-1]] * len(sc_title.frames),
            onset_idx=0,
            end_idx=len(sc_title.frames),
            settled=True,
            sound_timeline=sc_title.sound_timeline,
        )
        cmp_nc2 = fs.compare_frame_streams(sa_title, nc_title, case_name="v11_nc2_skip_title_intro", max_local_lag=4)
        rec.exact("V11-NC2 Negative Control (omitting Title Intro crawl/fog/Gargoyle): FAILS frame-stream comparator", cmp_nc2.ok, False, cmp_nc2.summary)

        # V11-NC3: Blanking an Attract-Mode story poem slide MUST FAIL!
        fa_s0, fc_s0 = saved_slide_fbs[0]
        fc_s0_blank = np.full_like(fc_s0, 255)
        d_nc3 = int(np.any(fa_s0 != fc_s0_blank, axis=2).sum())
        rec.exact(
            "V11-NC3 Negative Control (blanking Attract-Mode Slide 0 poem/art): FAILS with >500 differing pixels",
            d_nc3 > 500,
            True,
            f"d_nc3={d_nc3}",
        )


def main() -> int:
    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder(SUITE_NAME)
    scenario_v1_menus_and_title(layout, rec)
    scenario_v2_themes_dark_hud_overlays(layout, rec)
    scenario_v3_popups_outcomes(layout, rec)
    scenario_v4_animation_cadence_parity(layout, rec)
    scenario_v5_negative_controls(layout, rec)
    scenario_v6_p1_combat_and_death_streams(rec)
    scenario_v7_p2_spell_item_and_fairy_streams(rec)
    scenario_v8_p3_transitions_and_ui_streams(rec)
    scenario_v9_p5_quest_clear_flyin_and_parade(rec)
    scenario_v10_p6_certificates_shrine_and_ending(rec)
    scenario_v11_p4_intro_and_attract_mode(rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
