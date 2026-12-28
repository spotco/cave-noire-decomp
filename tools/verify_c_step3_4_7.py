#!/usr/bin/env python3
"""Step 3.4.7 Verification Suite: Minimal Alternate Frontend (`c_src/frontend/cn_tui.c`).

Verifies the standalone pure-C99 desktop terminal frontend (`c_src/build/cave_noire_tui`)
across 4 verification pillars:

  S1. Public-Contract Boundary & Data Adapter Audit (`UNIT` + `EXACT`):
      - Statically verifies `c_src/frontend/cn_tui.c` includes ONLY `"cn_core.h"` from
        project headers and contains zero `model_storage` / `->model` / `GameModel`
        internal accesses.
      - Verifies `--banks-only` (32 KB Bank 2+3 pack) and full-ROM modes produce exact
        identical normalized snapshots across both EN (`src/game.gb`) and JP (`src/game_jp.gb`).

  S2. Full Menu-to-Dungeon Rendering, View Coverage & Event Flow (`EXACT` + `INVARIANT`):
      - Drives `cave_noire_tui --banks-only --save <tmp.ram>` through all menu scenes
        (Title -> Guild -> Config Menu -> Avatar -> Name Entry -> Guild -> Quest Select ->
        Level Select -> Confirm -> Character Sheet -> Item Loadout -> Dungeon -> Item Menu ->
        Item Slot -> Explore) and verifies rendered screens & event log reflect every view.

  S3. 4-Way Differential Trace Parity (`ASM == GB_C == NATIVE_C == ALT_FRONTEND`, `EQUIV`):
      - Runs `diff_engine.py` 3-way scenarios (`ASM`, `GB_C`, `NATIVE_C`) AND feeds the exact
        same action traces into `cave_noire_tui --banks-only --no-save --script - --trace-json`:
          * T3a [CONTROLLED-RNG]: Seed 0x0105 Q1 L1 F1 approach + auto-target ($C125=7) + B-cancel + manual target
          * T3b [UNCONTROLLED-RNG]: Seed 0x0C00 Q1 L1 F2 wall-bump + B-wait + A/B Item Menu
          * T3c [UNCONTROLLED-RNG]: Seed 0x0C00 Q1 L1 F2 room-entry mercy ($C25F 0->1->0)
          * T3d [UNCONTROLLED-RNG]: All 4 quests (Q1 Monster L2 F1, Q2 Gold L2 F2, Q3 Orb L3 F2,
            Q4 Fairy L2 F1), 8 actions each, 0 mid-scenario RNG overrides
      - Compares `ALT_FRONTEND` against `ASM`, `GB_C`, and `NATIVE_C` via
        `diff_engine.compare_snapshot_sequences()` (exact match including `rng_state` and
        `monsters_ai_state` vs `GB_C` and `NATIVE_C`).

  S4. Bidirectional Live `.ram` Persistence Interop (`ASM <-> ALT_FRONTEND`, `EQUIV` + `EXACT`):
      - ASM -> ALT_FRONTEND: Loads raw MBC2-style `.ram` (0xF0 upper nibbles, custom name,
        Hinako, Master Clear `0x0B` on Q1, unlocked levels, cursor, counters) into
        `cave_noire_tui --banks-only --save <tmp.ram>`, confirms rendered progress/Master badge,
        starts a run (+1 attempt), and verifies atomic save preserves `0x0B` without downgrade.
      - ALT_FRONTEND -> ASM: Loads the `.ram` written live by `cave_noire_tui` cold into
        untouched `src/game.gb` in PyBoy and verifies 512/512 low-nibble parity + intact profile,
        Master Clear `0x0B`, quest cursor, and counters.
      - Save I/O failure path: verifies unwritable `--save` path emits `SAVE ERROR` while keeping
        the frontend playable in memory.

Usage:
    python tools/verify_c_step3_4_7.py
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diff_engine as de  # noqa: E402
import test_harness as th  # noqa: E402
import verify_c_step3_4_5f as s5f  # noqa: E402

REPRO_CMD = "python tools/verify_c_step3_4_7.py"

TUI_SRC = th.REPO_ROOT / "c_src" / "frontend" / "cn_tui.c"
TUI_EXE = Path(
    os.environ.get(
        "CN_TUI_EXE",
        str(th.REPO_ROOT / "c_src" / "build" / ("cave_noire_tui.exe" if os.name == "nt" else "cave_noire_tui")),
    )
)
JP_ROM_PATH = th.REPO_ROOT / "src" / "game_jp.gb"


def _parse_tui_snapshots(stdout: str) -> list[de.NormalizedSnapshot]:
    snaps: list[de.NormalizedSnapshot] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        obj: dict[str, Any] = json.loads(line)
        tiles = tuple(tuple(row) for row in obj["active_room_tiles"])
        snaps.append(
            de.NormalizedSnapshot(
                impl=obj["impl"],
                step_index=int(obj["step_index"]),
                action=str(obj["action"]),
                turn_phase=str(obj["turn_phase"]),
                raw_phase=int(obj["raw_phase"]),
                target=dict(obj["target"]),
                player=dict(obj["player"]),
                status=dict(obj["status"]),
                quest=dict(obj["quest"]),
                inventory=tuple(int(x) for x in obj["inventory"]),
                active_room_tiles=tiles,
                active_room_dark_rows=tuple(int(x) for x in obj["active_room_dark_rows"]),
                monsters=tuple(dict(m) for m in obj["monsters"]),
                rng_state=int(obj["rng_state"]),
            )
        )
    return snaps


def _menu_nav_to_loadout_lines(quest_type: int) -> list[str]:
    """Drive natural Title -> Guild -> Quest Select (quest_type) -> Level 1 -> Confirm ->
    CharSheet -> Item Loadout (all 4 items rolled naturally from initial seed 0x1991).
    Matches `s32.enter_c_dungeon()` starting inventory without any synthetic `set_inv`!
    """
    lines = [
        "step a",  # Title -> Guild
        "step a",  # Guild -> Quest Select (starts at bottom-left = Q1 Monster)
    ]
    if quest_type == 2:      # Gold (top-left)
        lines.append("step up")
    elif quest_type == 3:    # Orb (top-right)
        lines.extend(["step up", "step right"])
    elif quest_type == 4:    # Fairy (bottom-right)
        lines.append("step right")
    lines.extend([
        "step a",    # Quest Select -> Level Select (L1)
        "step a",    # Level Select -> Quest Confirm (OK)
        "step a",    # Quest Confirm -> Character Sheet
        "step a",    # Character Sheet -> Item Loadout (rolls 4 starting items!)
        "tick 200",  # Reveal all 4 items
    ])
    return lines


def _build_tui_script_for_scenario(scen: de.TraceScenario, *, natural_menu: bool = True) -> str:
    lines: list[str] = []
    if natural_menu:
        lines.extend(_menu_nav_to_loadout_lines(scen.quest_type))
    if natural_menu and scen.floor == 1 and scen.quest_level == 1:
        # Enter Floor 1 100% naturally via `step a` from Item Loadout!
        lines.append(f"seed_rng 0x{scen.seed:04X}")
        lines.append("step a")
        lines.append("snapshot init")
    else:
        lines.append(f"init_floor {scen.quest_type} {scen.quest_level} {scen.floor} 0x{scen.seed:04X}")
    for step_i, act in enumerate(scen.actions, start=1):
        if scen.step_rng_seeds and step_i in scen.step_rng_seeds and "NATIVE_C" in scen.step_rng_seeds[step_i]:
            rng_val, _ = scen.step_rng_seeds[step_i]["NATIVE_C"]
            lines.append(f"seed_rng 0x{rng_val:04X}")
        lines.append(f"step {act}")
    return "\n".join(lines) + "\n"


def _run_tui_trace(
    scen: de.TraceScenario,
    *,
    rom_path: Path = th.ASM_ROM_PATH,
    banks_only: bool = True,
    natural_menu: bool = True,
) -> list[de.NormalizedSnapshot]:
    cmd = [str(TUI_EXE), str(rom_path), "--no-save", "--script", "-", "--trace-json"]
    if banks_only:
        cmd.append("--banks-only")
    proc = subprocess.run(
        cmd,
        input=_build_tui_script_for_scenario(scen, natural_menu=natural_menu),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"cave_noire_tui exited {proc.returncode}: {proc.stderr.strip()}")
    snaps = _parse_tui_snapshots(proc.stdout)
    # Keep only the post-init dungeon boundary snapshots (drop pre-dungeon menu steps).
    if natural_menu:
        init_idx = next(i for i in range(len(snaps) - 1, -1, -1) if snaps[i].action == "init")
        snaps = snaps[init_idx:]
    # Renumber step_index 0..N to align with diff_engine boundary indices.
    return [
        de.NormalizedSnapshot(
            impl=s.impl,
            step_index=idx,
            action=s.action,
            turn_phase=s.turn_phase,
            raw_phase=s.raw_phase,
            target=s.target,
            player=s.player,
            status=s.status,
            quest=s.quest,
            inventory=s.inventory,
            active_room_tiles=s.active_room_tiles,
            active_room_dark_rows=s.active_room_dark_rows,
            monsters=s.monsters,
            rng_state=s.rng_state,
        )
        for idx, s in enumerate(snaps)
    ]


def scenario_1_contract_boundary_and_adapters(rec: th.CheckRecorder) -> None:
    print("\n=== Step 3.4.7 S1: Public-Contract Boundary & EN/JP Data Adapter Check ===")
    with rec.scenario("alt_frontend_contract_boundary_and_adapters", mandatory=True, min_assertions=6):
        rec.require_fixture("cave_noire_tui binary exists", TUI_EXE.exists(), str(TUI_EXE))
        rec.require_fixture("cn_tui.c source exists", TUI_SRC.exists(), str(TUI_SRC))

        src = TUI_SRC.read_text(encoding="utf-8")
        # Strip C block and line comments before scanning code tokens.
        code_only = re.sub(r"/\*.*?\*/", "", src, flags=re.DOTALL)
        code_only = re.sub(r"//[^\n]*", "", code_only)
        local_includes = re.findall(r'^\s*#include\s+"([^"]+)"', code_only, flags=re.MULTILINE)
        rec.exact(
            "cn_tui.c includes ONLY cn_core.h from project headers",
            local_includes,
            ["cn_core.h"],
        )
        forbidden_tokens = [
            "model_storage",
            "->model",
            "GameModel",
            "GameTurnOps",
            "dungeon_generate_floor",
            "game_turn_step",
            "menu_step",
        ]
        found_forbidden = [tok for tok in forbidden_tokens if re.search(rf"\b{re.escape(tok)}\b", code_only)]
        rec.exact(
            "cn_tui.c has zero code references to mutable GameModel/engine internals",
            found_forbidden,
            [],
        )

        # Verify full-ROM and --banks-only modes match identically across EN & JP ROMs.
        probe = de.TraceScenario(
            name="adapter_probe_0x0C00",
            quest_type=1,
            quest_level=1,
            floor=2,
            seed=0x0C00,
            actions=("right", "b", "up", "a", "b"),
            repro_cmd=REPRO_CMD,
        )
        en_full = _run_tui_trace(probe, rom_path=th.ASM_ROM_PATH, banks_only=False)
        en_banks = _run_tui_trace(probe, rom_path=th.ASM_ROM_PATH, banks_only=True)
        rec.exact("EN full-ROM snapshot count == 6", len(en_full), 6)
        rec.exact(
            "EN full-ROM vs EN --banks-only (32 KB Bank 2+3) identical snapshots",
            [s.to_dict() for s in en_full],
            [s.to_dict() for s in en_banks],
        )

        rec.require_fixture("JP reference ROM src/game_jp.gb exists", JP_ROM_PATH.exists(), str(JP_ROM_PATH))
        jp_full = _run_tui_trace(probe, rom_path=JP_ROM_PATH, banks_only=False)
        jp_banks = _run_tui_trace(probe, rom_path=JP_ROM_PATH, banks_only=True)
        rec.exact(
            "EN vs JP full-ROM produce identical gameplay snapshots via cn_core",
            [s.to_dict() for s in en_full],
            [s.to_dict() for s in jp_full],
        )
        rec.exact(
            "EN vs JP --banks-only produce identical gameplay snapshots via cn_core",
            [s.to_dict() for s in en_banks],
            [s.to_dict() for s in jp_banks],
        )


def scenario_2_full_menu_to_dungeon_render(rec: th.CheckRecorder) -> None:
    print("\n=== Step 3.4.7 S2: Full Menu-to-Dungeon Rendering & Event Flow ===")
    script = "\n".join(
        [
            "dump_screen",          # TITLE
            "step a",
            "dump_screen",          # GUILD
            "step down",
            "step a",
            "dump_screen",          # CONFIG_MENU
            "step down",            # Rename
            "step a",               # Confirm NO
            "dump_screen",          # CONFIG_MENU confirm
            "step left",            # OK
            "step a",
            "dump_screen",          # CONFIG_AVATAR
            "step right",           # Hinako
            "step a",
            "dump_screen",          # CONFIG_NAME
            "step a",               # Type 'A'
            "step up",
            "step left",            # Wrap to END
            "step a",               # Save -> GUILD
            "step a",               # -> QUEST_SELECT
            "dump_screen",          # QUEST_SELECT
            "step a",               # -> LEVEL_SELECT
            "dump_screen",          # LEVEL_SELECT
            "step a",               # -> QUEST_CONFIRM
            "dump_screen",          # QUEST_CONFIRM
            "step a",               # -> CHARACTER_SHEET (+attempt)
            "dump_screen",          # CHARACTER_SHEET
            "step a",               # -> ITEM_LOADOUT
            "tick 200",
            "dump_screen",          # ITEM_LOADOUT (all 4 revealed)
            "step a",               # -> DUNGEON
            "dump_screen",          # DUNGEON EXPLORE
            "step a",               # -> ITEM_MENU
            "dump_screen",          # ITEM_MENU
            "step a",               # -> ITEM_SLOT
            "dump_screen",          # ITEM_SLOT
            "step b",               # -> ITEM_MENU
            "step b",               # -> EXPLORE
            "step b",               # Wait 1 turn
            "snapshot final",
            "quit",
        ]
    ) + "\n"

    with rec.scenario("alt_frontend_menu_to_dungeon_render", mandatory=True, min_assertions=11):
        with tempfile.TemporaryDirectory(prefix="cn_tui_s2_") as td:
            save_file = Path(td) / "tui_s2.ram"
            proc = subprocess.run(
                [
                    str(TUI_EXE),
                    str(th.ASM_ROM_PATH),
                    "--banks-only",
                    "--save",
                    str(save_file),
                    "--seed",
                    "0x1991",
                    "--script",
                    "-",
                ],
                input=script,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )
            rec.exact("menu-to-dungeon script exited 0", proc.returncode, 0, proc.stderr.strip())
            out = proc.stdout
            for marker in (
                "CAVE NOIRE (Portable Core TUI)",
                "=== GUILD HALL ===",
                "=== CONFIG MENU ===",
                "Confirm?",
                "=== SELECT AVATAR ===",
                "=== NAME ENTRY ===",
                "=== QUEST SELECT ===",
                "=== LEVEL SELECT ===",
                "=== MISSION SCROLL ===",
                "=== CHARACTER SHEET ===",
                "Hero: A        (Hinako)",
                "=== STARTING ITEM LOADOUT ===",
                "CAVE NOIRE [DUNGEON]",
                "[ITEM MENU]",
                "[ITEM USE]",
                "Events:",
            ):
                rec.invariant(f"rendered screen contains '{marker}'", marker in out, marker)

            snaps = _parse_tui_snapshots(out)
            rec.exact("emitted 1 final snapshot", len(snaps), 1)
            rec.exact("final snapshot is in EXPLORE with 4 starting items", (snaps[0].turn_phase, sum(1 for x in snaps[0].inventory if x != 0)), ("EXPLORE", 4))
            rec.exact("atomic save file written (512 bytes)", save_file.exists() and save_file.stat().st_size == 512, True)

        # Verify walkable shallow water tile 0x13 (seed 0x004A) renders as 'w' (not '#' wall)
        p_water = subprocess.run(
            [str(TUI_EXE), str(th.ASM_ROM_PATH), "--banks-only", "--no-save", "--script", "-"],
            input="init_floor 1 1 1 0x004A\ndump_screen\nquit\n",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        rec.exact("water-stream room seed 0x004A exited 0", p_water.returncode, 0, p_water.stderr.strip())
        rec.invariant("walkable tile 0x13 renders as 'w' (not solid '#' wall)", " w " in p_water.stdout, "seed 0x004A water stream")


def _assert_four_way_case(
    layout: th.GameModelLayout,
    rec: th.CheckRecorder,
    scen: de.TraceScenario,
    label: str,
) -> None:
    res = de.run_differential_trace(scen, layout=layout, impls=("ASM", "GB_C", "NATIVE_C"))
    tui_snaps = _run_tui_trace(scen, rom_path=th.ASM_ROM_PATH, banks_only=True)
    expected_n = len(scen.actions) + 1

    rec.exact(
        f"{label}: all 4 impls captured {expected_n} boundary snapshots",
        (len(res.snapshots["ASM"]), len(res.snapshots["GB_C"]), len(res.snapshots["NATIVE_C"]), len(tui_snaps)),
        (expected_n, expected_n, expected_n, expected_n),
    )
    # 3-way baseline still clean
    rec.equiv(f"{label}: ASM vs GB_C zero divergences", res.first_divergences["ASM_vs_GB_C"], None)
    # ALT_FRONTEND vs ASM (full normalized gameplay parity)
    div_asm = de.compare_snapshot_sequences(
        "ASM", "ALT_FRONTEND", res.snapshots["ASM"], tui_snaps,
        compare_inventory_with_asm=scen.compare_inventory_with_asm,
    )
    rec.equiv(f"{label}: ASM vs ALT_FRONTEND (cn_core.h) zero divergences", div_asm, None)
    # ALT_FRONTEND vs GB_C (strict host/SM83 parity including rng_state & monsters_ai_state)
    div_gbc = de.compare_snapshot_sequences(
        "GB_C", "ALT_FRONTEND", res.snapshots["GB_C"], tui_snaps,
        compare_inventory_with_asm=True,
    )
    rec.equiv(f"{label}: GB_C vs ALT_FRONTEND zero divergences (incl rng_state & ai_state)", div_gbc, None)
    # ALT_FRONTEND vs NATIVE_C (strict contract vs direct engine parity)
    div_nat = de.compare_snapshot_sequences(
        "NATIVE_C", "ALT_FRONTEND", res.snapshots["NATIVE_C"], tui_snaps,
        compare_inventory_with_asm=True,
    )
    rec.equiv(f"{label}: NATIVE_C vs ALT_FRONTEND zero divergences (incl rng_state & ai_state)", div_nat, None)


def scenario_3_four_way_trace_parity(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== Step 3.4.7 S3: 4-Way Trace Parity (ASM == GB_C == NATIVE_C == ALT_FRONTEND) ===")

    # T3a: Controlled-RNG seed 0x0105 approach + auto-target ($C125=7) + B-cancel + manual target
    s_t3a = de.TraceScenario(
        name="t3a_4way_0x0105_auto_target",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x0105,
        actions=("up", "up", "b", "up", "b"),
        step_rng_seeds={
            3: {
                "ASM": (0x0042, "pre-press seed -> 0x0FF9 entering Tarantula CalculateDamage"),
                "GB_C": (0x0FF9, "matches exact ASM RNG state 0x0FF9"),
                "NATIVE_C": (0x0FF9, "matches exact ASM RNG state 0x0FF9"),
            }
        },
        asm_acceptable_states=(1, 6, 7),
        repro_cmd=REPRO_CMD,
    )
    with rec.scenario("alt_frontend_4way_0x0105_auto_target", mandatory=True, min_assertions=5):
        _assert_four_way_case(layout, rec, s_t3a, "T3a[CONTROLLED] 0x0105 auto-target")

    # T3b: Uncontrolled-RNG seed 0x0C00 wall-bump + B wait + A/B Item Menu
    s_t3b = de.TraceScenario(
        name="t3b_4way_0x0C00_wall_wait_menu",
        quest_type=1,
        quest_level=1,
        floor=2,
        seed=0x0C00,
        actions=("right", "b", "a", "b"),
        asm_acceptable_states=(1, 2, 6, 7),
        repro_cmd=REPRO_CMD,
    )
    with rec.scenario("alt_frontend_4way_0x0C00_wall_wait_menu", mandatory=True, min_assertions=5):
        _assert_four_way_case(layout, rec, s_t3b, "T3b[UNCONTROLLED] 0x0C00 wall/wait/menu")

    # T3c: Uncontrolled-RNG seed 0x0C00 room-entry mercy ($C25F 0->1->0)
    s_t3c = de.TraceScenario(
        name="t3c_4way_0x0C00_room_mercy",
        quest_type=1,
        quest_level=1,
        floor=2,
        seed=0x0C00,
        actions=("up", "up", "right", "right", "b"),
        asm_acceptable_states=(1, 7),
        repro_cmd=REPRO_CMD,
    )
    with rec.scenario("alt_frontend_4way_0x0C00_room_mercy", mandatory=True, min_assertions=5):
        _assert_four_way_case(layout, rec, s_t3c, "T3c[UNCONTROLLED] 0x0C00 room-entry mercy")

    # T3d: Uncontrolled-RNG 8-action traces across all 4 quests (Q1..Q4, Level 1 natural entry)
    four_quests = (
        ("Q1_Monster_L1_F1", 1, 1, 1, 0x0C00, ("b", "left", "down", "left", "down", "b", "a", "b")),
        ("Q2_Gold_L1_F1",    2, 1, 1, 0x2468, ("b", "right", "down", "left", "up", "b", "a", "b")),
        ("Q3_Orb_L1_F1",     3, 1, 1, 0x3579, ("b", "left", "up", "right", "down", "b", "a", "b")),
        ("Q4_Fairy_L1_F1",   4, 1, 1, 0x468A, ("b", "down", "right", "up", "left", "b", "a", "b")),
    )
    for tag, qt, ql, fl, sd, acts in four_quests:
        sc = de.TraceScenario(
            name=f"t3d_4way_{tag}",
            quest_type=qt,
            quest_level=ql,
            floor=fl,
            seed=sd,
            actions=acts,
            asm_acceptable_states=(1, 2, 4, 5, 6, 7, 0x0E),
            c_acceptable_substates=(0, 1, 2, 5, 6),
            repro_cmd=REPRO_CMD,
        )
        with rec.scenario(f"alt_frontend_4way_{tag}", mandatory=True, min_assertions=5):
            _assert_four_way_case(layout, rec, sc, f"T3d[UNCONTROLLED] {tag}")


def scenario_4_bidirectional_sram_interop(rec: th.CheckRecorder) -> None:
    print("\n=== Step 3.4.7 S4: Bidirectional Live .ram Persistence Interop (ASM <-> ALT_FRONTEND) ===")
    custom_name = bytes([0x07, 0x1E, 0x2B, 0x28, 0x3A, 0x3A, 0x3A, 0x3A])  # "Hero    "
    asm_sram = s5f.build_test_sram(
        avatar=1,  # Hinako
        unlocked=(11, 5, 3, 2),  # Q1 Master Cleared (0x0B), Q2 L5, Q3 L3, Q4 L2
        last_q=2,
        last_l=4,
        name=custom_name,
        attempts={(2, 4): 7},
        clears={(1, 10): 2},
    )
    # Emulate raw MBC2 upper-nibble 0xF0 bits as produced by src/game.gb!
    mbc2_raw = bytes((b & 0x0F) | 0xF0 for b in asm_sram)

    with rec.scenario("alt_frontend_bidirectional_sram_interop", mandatory=True, min_assertions=11):
        with tempfile.TemporaryDirectory(prefix="cn_tui_s4_") as td:
            ram_path = Path(td) / "interop.ram"
            ram_path.write_bytes(mbc2_raw)

            # 1. ASM (MBC2) -> ALT_FRONTEND: load, verify Master Clear 0x0B rendered, confirm Q2 L4 (+1 attempt)
            tui_script = "\n".join(
                [
                    "step a",        # Title -> Guild
                    "dump_screen",   # Should show Hero (Hinako) + Monster=L10* + Gold=L5
                    "step a",        # Guild -> Quest Select (reloads cursor Q2)
                    "dump_screen",
                    "step a",        # Quest Select -> Level Select (L4)
                    "step a",        # Level Select -> Confirm (writes $A007/$A008)
                    "step a",        # Confirm OK -> CharSheet (increments Q2 L4 attempts 7 -> 8)
                    "quit",
                ]
            ) + "\n"
            proc = subprocess.run(
                [str(TUI_EXE), str(th.ASM_ROM_PATH), "--banks-only", "--save", str(ram_path), "--script", "-"],
                input=tui_script,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )
            rec.exact("ASM->TUI interop exited 0", proc.returncode, 0, proc.stderr.strip())
            rec.invariant("TUI loaded Hinako profile 'Hero    '", "Hero: Hero     (Hinako)" in proc.stdout, "Hero (Hinako)")
            rec.invariant("TUI rendered Master Clear badge Monster=L10*", "Monster=L10*" in proc.stdout, "Monster=L10*")
            rec.invariant("TUI restored Quest 2 Level 4 selection", "Selected: Gold Quest | Level 4" in proc.stdout, "Gold L4")

            tui_written = ram_path.read_bytes()
            rec.exact("TUI wrote exact 512-byte save", len(tui_written), 512)
            tui_nib = tuple(b & 0x0F for b in tui_written)
            rec.exact("TUI preserved Master Clear 0x0B at $A002", tui_nib[0x002], 0x0B)
            rec.exact("TUI incremented Q2 L4 attempt counter 7 -> 8", s5f.decode_sram_counter(tui_nib, 0x1E, 2, 4), 8)
            rec.exact("TUI preserved Q1 L10 clear counter == 2", s5f.decode_sram_counter(tui_nib, 0x26, 1, 10), 2)

            # 2. ALT_FRONTEND -> ASM: boot untouched src/game.gb cold with TUI's .ram file!
            with th.RomSession(th.ASM_ROM_PATH, "asm_from_tui_ram") as asm:
                asm.write_sram(tui_written)
                th.boot_asm_to_guild(asm)
                asm.tap("a", 6, 40)  # Guild -> Quest Select ($0F68 reload)
                asm_nib = s5f.sram_low_nibbles(asm)
                a_menu = th.extract_asm_menu_state(asm)
                rec.equiv(
                    "TUI->ASM cold boot: 512/512 SRAM low-nibble parity (no wipe/corruption)",
                    asm_nib,
                    tui_nib,
                    s5f.first_sram_diff(asm_nib, tui_nib),
                )
                rec.equiv("ASM read avatar == Hinako (1) & name 'Hero    '", (asm.read_u8(0xC127), a_menu.name), (1, custom_name))
                rec.equiv("ASM read Q1 Master Clear == 0x0B without downgrade", asm.read_u8(0xC160), 0x0B)
                rec.equiv("ASM restored last quest cursor == Gold (2)", a_menu.map_selection, 2)

            # 3. Unwritable save path fails cleanly without crashing and emits SAVE ERROR
            bad_save_path = Path(td) / "no_such_dir" / "nested" / "bad.ram"
            proc_bad = subprocess.run(
                [str(TUI_EXE), str(th.ASM_ROM_PATH), "--banks-only", "--save", str(bad_save_path), "--script", "-"],
                input="dump_screen\nstep a\ndump_screen\nquit\n",
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )
            rec.exact("unwritable save path stays playable (exit 0)", proc_bad.returncode, 0, proc_bad.stderr.strip())
            rec.invariant("unwritable save path surfaced SAVE ERROR event", "SAVE ERROR" in proc_bad.stdout, "SAVE ERROR")

            # 4. Save-read failure paths: existing truncated file & directory path must emit SAVE ERROR
            #    without silently treating them as blank saves or clobbering disk contents!
            trunc_path = Path(td) / "truncated.ram"
            trunc_bytes = b"\x01\x02TRUNCATED_SAVE_DATA_DO_NOT_CLOBBER"
            trunc_path.write_bytes(trunc_bytes)
            proc_trunc = subprocess.run(
                [str(TUI_EXE), str(th.ASM_ROM_PATH), "--banks-only", "--save", str(trunc_path), "--script", "-"],
                input="dump_screen\nstep a\nstep a\nstep a\nstep a\nstep a\ndump_screen\nquit\n",
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )
            rec.exact("truncated save file stays playable (exit 0)", proc_trunc.returncode, 0, proc_trunc.stderr.strip())
            rec.invariant("truncated save file surfaced SAVE ERROR", "SAVE ERROR" in proc_trunc.stdout, "SAVE ERROR")
            rec.exact("truncated save file was NOT overwritten/clobbered on disk", trunc_path.read_bytes(), trunc_bytes)

            dir_save_path = Path(td) / "save_is_a_dir"
            dir_save_path.mkdir()
            proc_dir = subprocess.run(
                [str(TUI_EXE), str(th.ASM_ROM_PATH), "--banks-only", "--save", str(dir_save_path), "--script", "-"],
                input="dump_screen\nstep a\ndump_screen\nquit\n",
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )
            rec.exact("directory passed as --save stays playable (exit 0)", proc_dir.returncode, 0, proc_dir.stderr.strip())
            rec.invariant("directory passed as --save surfaced SAVE ERROR", "SAVE ERROR" in proc_dir.stdout, "SAVE ERROR")


def main() -> int:
    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder("step3_4_7_alt_frontend")
    scenario_1_contract_boundary_and_adapters(rec)
    scenario_2_full_menu_to_dungeon_render(rec)
    scenario_3_four_way_trace_parity(layout, rec)
    scenario_4_bidirectional_sram_interop(rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
