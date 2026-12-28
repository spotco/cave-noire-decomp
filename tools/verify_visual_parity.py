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
      Quest Clear Q2 Gold (`0/23,040 px`), Q3 Orb (`0/23,040 px`), Q4 Fairy
      (`0/23,040 px`), Q1 Monster (`0/18,688 px` outside unported `[72:104, 16:152]`
      trophy-parade sub-region); Game Over Avatar 0 (`0/23,032 px` outside exact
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
      6. Quest Clear Q1 corruption outside unported trophy-showcase box (`$9845`).
      7. Game Over pixel corruption adjacent to `$936F` (`y=126` and `x=79`).
      8. Animation cadence mismatch (2x-speed, 0.5x-speed, and alternating-jitter
         `[2,6,2,6]` / `[6,10,6,10]` traces rejected).

Usage:
    python tools/verify_visual_parity.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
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
            c.tick(150)
            fa, fc = v35._capture_fb(asm), v35._capture_fb(c)
            diff = int(np.any(fa != fc, axis=2).sum())
            rec.equiv(
                "V1 Settled Cave Noire Title Screen ($C008=1, $C009=3): 0/23,040 px PIXEL-EXACT",
                diff,
                0,
                f"diff_px={diff}",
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
        #     Q2/Q3/Q4 -> 0/23,040 px; Q1 -> 0/18,688 px outside unported [72:104, 16:152] trophy-parade sub-region
        for q, prog, paddr, qname in (
            (1, 3, 0xC16A, "Q1 Monster (outside unported trophy box)"),
            (2, 15, 0xC128, "Q2 Gold"),
            (3, 3, 0xC16C, "Q3 Orb"),
            (4, 3, 0xC16F, "Q4 Fairy"),
        ):
            with th.RomSession(th.ASM_ROM_PATH, f"v3_qc{q}_a") as asm, th.RomSession(th.C_ROM_PATH, f"v3_qc{q}_c") as c:
                s32.enter_asm_dungeon(asm, q, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
                s32.enter_c_dungeon(c, layout, q, 1, 0x0105, 1)
                _clear_monsters_both(asm, c, layout)
                if q == 1:
                    asm.write_u8(0xD201, 2); asm.write_u8(0xD202, 3); asm.write_u8(0xD203, 4)
                pr, pc = c.read_u8(layout.addr("dungeon.player_row")), c.read_u8(layout.addr("dungeon.player_col"))
                tbase1 = asm.read_u16_le(0x2047 + 2)
                croom0 = layout.room_field_addr(0, "tiles")
                bcd = ((prog // 10) << 4) | (prog % 10)
                asm.write_u8(0xC103, 2); asm.write_u8(paddr, bcd); asm.write_u8(tbase1 + pr * 32 + pc, 0x11)
                c.write_u8(layout.addr("dungeon.quest_complete"), 1); c.write_u8(layout.addr("dungeon.quest_progress"), prog); c.write_u8(croom0 + pr * 10 + pc, 0x11)
                asm.tap("a", 6, 10)
                c.tap("a", 6, 90)
                for _ in range(1800):
                    asm.tick(1)
                    if asm.read_u8(0xC008) == 9 and asm.read_u8(0xC009) == 4:
                        break
                asm.tick(20)
                _assert_fb_zero(
                    rec, f"V3 Quest Clear {qname} ($C008=9, $C009=4)", asm, c,
                    phase="CLEARED", allow_documented=(q == 1),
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
                asm.tap("up", 6, 270); c.tap("up", 6, 30)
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
            asm.tap("a", 6, 10); c.tap("a", 6, 90)
            for _ in range(1800):
                asm.tick(1)
                if asm.read_u8(0xC008) == 9 and asm.read_u8(0xC009) == 4:
                    break
            asm.tick(20)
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
            asm.tap("a", 6, 10); c.tap("a", 6, 90)
            for _ in range(1800):
                asm.tick(1)
                if asm.read_u8(0xC008) == 9 and asm.read_u8(0xC009) == 4:
                    break
            asm.tick(16)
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

        # NC6: Quest Clear Q1 corruption OUTSIDE the trophy-showcase box [72:104, 16:152] -> MUST FAIL!
        with th.RomSession(th.ASM_ROM_PATH, "v5_qc1_a") as asm, th.RomSession(th.C_ROM_PATH, "v5_qc1_c") as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 1, 1, 0x0105, 1)
            _clear_monsters_both(asm, c, layout)
            asm.write_u8(0xD201, 2); asm.write_u8(0xD202, 3); asm.write_u8(0xD203, 4)
            pr, pc = c.read_u8(layout.addr("dungeon.player_row")), c.read_u8(layout.addr("dungeon.player_col"))
            tbase1 = asm.read_u16_le(0x2047 + 2)
            croom0 = layout.room_field_addr(0, "tiles")
            asm.write_u8(0xC103, 2); asm.write_u8(0xC16A, 3); asm.write_u8(tbase1 + pr * 32 + pc, 0x11)
            c.write_u8(layout.addr("dungeon.quest_complete"), 1); c.write_u8(layout.addr("dungeon.quest_progress"), 3); c.write_u8(croom0 + pr * 10 + pc, 0x11)
            asm.tap("a", 6, 10); c.tap("a", 6, 90)
            for _ in range(1800):
                asm.tick(1)
                if asm.read_u8(0xC008) == 9 and asm.read_u8(0xC009) == 4:
                    break
            asm.tick(16)
            # Corrupt player name tile at $9845 (y=16..23, x=40..47 — outside [72:104, 16:152])
            orig_nm = c.read_u8(0x9845)
            c.write_u8(0x9845, 0x00)
            c.tick(2)
            v_qc1 = vdp.compare_settled_framebuffers(asm, c, phase="CLEARED")
            c.write_u8(0x9845, orig_nm)
            rec.exact(
                "V5-NC6 Negative Control (Quest Clear Q1 corruption outside trophy box): detected as MISMATCH",
                (not v_qc1["ok"], v_qc1["min_diff_px"] > 0),
                (True, True),
                f"tier={v_qc1['tier']}, outside_diff_px={v_qc1['min_diff_px']}",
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
            asm.tap("up", 6, 270); c.tap("up", 6, 30)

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


def main() -> int:
    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder(SUITE_NAME)
    scenario_v1_menus_and_title(layout, rec)
    scenario_v2_themes_dark_hud_overlays(layout, rec)
    scenario_v3_popups_outcomes(layout, rec)
    scenario_v4_animation_cadence_parity(layout, rec)
    scenario_v5_negative_controls(layout, rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
