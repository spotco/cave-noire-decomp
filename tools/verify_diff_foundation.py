#!/usr/bin/env python3
"""Step 3.4.5B / 3.4.5C 3-Way Differential Verification Suite.

Exercises the shared 3-way normalized snapshot & replay engine (`tools/diff_engine.py`)
across:
  - `ASM`      : untouched original Game Boy ROM (`src/game.gb`) in PyBoy
  - `GB_C`     : compiled GBDK-2020 C ROM (`c_src/cave_noire_c.gb`) in PyBoy
  - `NATIVE_C` : compiled native desktop C99 core (`c_src/build/native_trace_runner`)

Scenarios (ALL resolved Step 3.4.5C XFAILs replaced by mandatory positive 3-way EQUIV):
  1. [3-way EQUIV, seeded] Uses CLI `--seed` (canonicalized uint16) on Quest 1 Lv1 Floor 1:
     verifies 3-way spawn/monster parity plus `A` (open Item Menu) and `B` (close back to EXPLORE).
  2. [3-way EQUIV] Seed `0x0105` Quest 1 Lv1 Floor 1 approach (`up`, `up`):
     - Replaces resolved `XFAIL 3.4.5C-auto-target`!
     - Verifies ALL THREE (`ASM == GB_C == NATIVE_C`) match at Step 0, Step 1, and Step 2:
       Step 2 enters `turn_phase=TARGET_ADJ` (`target={MONSTER, slot 0, (3,4)}`), preserves
       player `hp=10`, and holds slot 1 Tarantula at `(3,6)`.
  3. [3-way EQUIV] Seed `0x0C00` Quest 1 Lv1 Floor 2 wall-bump, `B` Wait & `A`/`B` Item Menu
     (`right`, `b`, `a`, `b`):
     - Replaces resolved `XFAIL 3.4.5C-wall-bump-turn`!
     - Verifies ALL THREE (`ASM == GB_C == NATIVE_C`) advance monsters on solid wall bump (`right`),
       advance monsters on `B` Wait/Pass turn, and open/close Item Menu on `A`/`B` without
       advancing monsters.
  4. [3-way EQUIV] Seed `0x0C00` Quest 1 Lv1 Floor 2 open-corridor room crossing + next turn
     (`up`, `up`, `right`, `right`, `b`):
     - Verifies ALL THREE match across room entry and transitions of `status.room_entry_mercy`
       (`ASM $C25F == GB_C == NATIVE_C`: `0 -> 1` on room entry, `1 -> 0` on next turn).
  5. [3-way EQUIV] Seed `0x0C00` Quest 1 Lv1 Floor 2 poison 5-turn / 4-HP countdown
     (symmetric pre-window `poison_turns=5`, actions `b` x 5):
     - Verifies exact Bank 0 `$33B6+$0B46` timing across ALL THREE (`hp: 10->9->8->7->6->6`,
       `poison_turns: 5->4->3->2->1->0`, curing with 0 damage on turn 5).
  6. [3-way EQUIV] Seed `0x0105` simultaneous `B+Up` input priority (`up`, `b+up`):
     - Verifies `Call_000_3392` lowest-bit priority (`R>L>U>D>A>B`): simultaneous `B+Up`
       resolves as `Up` (not `B` Wait), entering `TARGET_ADJ` identically across all three.
  7. [3-way EQUIV, Step 3.4.5E] Upgraded from Step 3.4.5B/C's host-only subset into full
     3-way `ASM == GB_C == NATIVE_C` parity (including slot-for-slot `inventory`!) across
     dark-floor Heal ($01), Attack ($08), Cloak ($0A), and Lamplit ($0D) through ASM's exact
     two-stage Item Menu (`$C125=2` Use/Drop/Close -> `$C125=3` slot grid -> `$C125=$0E`
     stat popup dismiss).

Usage:
    python tools/verify_diff_foundation.py [--seed 0x1991]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diff_engine as de  # noqa: E402
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402


def _assert_three_way_clean(
    rec: th.CheckRecorder,
    res: de.DiffTraceResult,
    label_prefix: str,
    expected_steps: int,
) -> None:
    rec.exact(f"{label_prefix}: all 3 implementations participated", res.implementations, ("ASM", "GB_C", "NATIVE_C"))
    rec.exact(
        f"{label_prefix}: captured {expected_steps} boundary snapshots per impl",
        tuple(len(res.snapshots[im]) for im in res.implementations),
        (expected_steps, expected_steps, expected_steps),
    )
    rec.equiv(
        f"{label_prefix}: ASM vs GB_C zero normalized divergences",
        res.first_divergences["ASM_vs_GB_C"],
        None,
    )
    rec.equiv(
        f"{label_prefix}: GB_C vs NATIVE_C (HOST-PARITY) zero divergences including rng_state & ai_state",
        res.first_divergences["GB_C_vs_NATIVE_C"],
        None,
    )
    rec.equiv(
        f"{label_prefix}: ASM vs NATIVE_C zero normalized divergences",
        res.first_divergences["ASM_vs_NATIVE_C"],
        None,
    )


def scenario_1_three_way_seeded_floor_and_menu(
    layout: th.GameModelLayout, cli_seed: int, rec: th.CheckRecorder
) -> None:
    lcg_seed = s32.canonical_lcg_seed(cli_seed)
    print(
        f"\n=== Diff Scenario 1: 3-Way Seeded Floor + A/B Item Menu Parity "
        f"(CLI --seed 0x{cli_seed:04X} -> LCG 0x{lcg_seed:04X}) ==="
    )
    scen = de.TraceScenario(
        name=f"three_way_seeded_0x{lcg_seed:04X}_menu",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=lcg_seed,
        actions=("a", "b"),
        asm_acceptable_states=(1, 2, 6, 7),
        repro_cmd=f"python tools/verify_diff_foundation.py --seed 0x{cli_seed:04X}",
    )
    with rec.scenario("diff_3way_seeded_floor_and_menu", mandatory=True, min_assertions=7):
        res = de.run_differential_trace(scen, layout=layout, impls=("ASM", "GB_C", "NATIVE_C"))
        _assert_three_way_clean(rec, res, f"seed 0x{lcg_seed:04X}", expected_steps=3)
        rec.exact(
            "Step 1 ('a') enters ITEM_MENU on all 3 impls",
            tuple(res.snapshots[im][1].turn_phase for im in res.implementations),
            ("ITEM_MENU", "ITEM_MENU", "ITEM_MENU"),
        )
        rec.exact(
            "Step 2 ('b') returns to EXPLORE on all 3 impls",
            tuple(res.snapshots[im][2].turn_phase for im in res.implementations),
            ("EXPLORE", "EXPLORE", "EXPLORE"),
        )


def scenario_2_seed_0x0105_auto_target_equiv(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Diff Scenario 2: 3-Way Seed 0x0105 Auto-Target ($C125=7) + B-Cancel ($3C3E) + Manual ($C125=6/$3C32) ===")
    # Pre-step 3 RNG alignment: cancelling $C125=7 with 'b' commits the deferred monster turn,
    # where adjacent slot 0 Tarantula attacks the player. Aligning combat RNG at Step 3 ensures
    # exact deterministic damage (1 HP, no poison) across ASM, GB_C & NATIVE_C (recorded in rng_interventions).
    scen = de.TraceScenario(
        name="seed_0x0105_approach_auto_target_equiv",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x0105,
        actions=("up", "up", "b", "up", "b"),
        step_rng_seeds={
            3: {
                "ASM": (0x0042, "pre-press seed: 26 ASM VBlank LCG ticks -> 0x0FF9 entering Tarantula CalculateDamage on $C125=7 B-cancel"),
                "GB_C": (0x0FF9, "matches exact ASM RNG state 0x0FF9 entering Tarantula CalculateDamage on $C125=7 B-cancel"),
                "NATIVE_C": (0x0FF9, "matches exact ASM RNG state 0x0FF9 entering Tarantula CalculateDamage on $C125=7 B-cancel"),
            }
        },
        asm_acceptable_states=(1, 6, 7),
        repro_cmd="python tools/verify_diff_foundation.py",
    )
    with rec.scenario("diff_3way_0x0105_auto_target_equiv", mandatory=True, min_assertions=11):
        res = de.run_differential_trace(scen, layout=layout, impls=("ASM", "GB_C", "NATIVE_C"))
        for step_i in range(len(scen.actions) + 1):
            act = res.snapshots["ASM"][step_i].action
            parts = []
            for im in ("ASM", "GB_C", "NATIVE_C"):
                sn = res.snapshots[im][step_i]
                parts.append(
                    f"{im}[phase={sn.turn_phase}, pos=({sn.player['row']},{sn.player['col']}), hp={sn.player['hp']}]"
                )
            print(f"    step {step_i} ({act:4s}): " + " | ".join(parts))

        _assert_three_way_clean(rec, res, "0x0105 auto-target+cancel", expected_steps=6)
        rec.exact(
            "Step 2 ('up') enters TARGET_ADJ ($C125=7) on all 3 impls with hp=10",
            tuple((res.snapshots[im][2].turn_phase, res.snapshots[im][2].player["hp"]) for im in res.implementations),
            (("TARGET_ADJ", 10), ("TARGET_ADJ", 10), ("TARGET_ADJ", 10)),
        )
        rec.exact(
            "Step 2 ('up') targets slot 0 monster at (3,4) on all 3 impls",
            tuple(res.snapshots[im][2].target for im in res.implementations),
            (
                {"kind": "MONSTER", "slot": 0, "row": 3, "col": 4},
                {"kind": "MONSTER", "slot": 0, "row": 3, "col": 4},
                {"kind": "MONSTER", "slot": 0, "row": 3, "col": 4},
            ),
        )
        slot1_col_s2 = tuple(
            next(m["col"] for m in res.snapshots[im][2].monsters if m["slot"] == 1)
            for im in res.implementations
        )
        rec.exact("Step 2 ('up') holds slot 1 Tarantula at col 6 on all 3 impls", slot1_col_s2, (6, 6, 6))
        slot1_col_s3 = tuple(
            next(m["col"] for m in res.snapshots[im][3].monsters if m["slot"] == 1)
            for im in res.implementations
        )
        rec.exact("Step 3 ('b' auto-target cancel) runs monster turn -> slot 1 moves to col 7 on all 3 impls", slot1_col_s3, (7, 7, 7))
        slot1_col_s5 = tuple(
            next(m["col"] for m in res.snapshots[im][5].monsters if m["slot"] == 1)
            for im in res.implementations
        )
        rec.exact("Step 4-5 ('up' manual $C125=6, 'b' cancel) returns EXPLORE WITHOUT moving slot 1", slot1_col_s5, (7, 7, 7))
        rec.invariant(
            "RNG interventions recorded with justifications on all 3 impls",
            all(
                len(res.rng_interventions[im]) >= 2
                and all(bool(ev.get("reason")) for ev in res.rng_interventions[im])
                for im in res.implementations
            ),
            f"counts={ {im: len(res.rng_interventions[im]) for im in res.implementations} }",
        )


def scenario_3_wall_bump_wait_and_menu_equiv(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Diff Scenario 3: 3-Way Wall-Bump, B-Wait & A/B Item Menu Parity (seed 0x0C00, EQUIV) ===")
    scen = de.TraceScenario(
        name="seed_0x0C00_wall_bump_wait_menu_equiv",
        quest_type=1,
        quest_level=1,
        floor=2,
        seed=0x0C00,
        actions=("right", "b", "a", "b"),
        asm_acceptable_states=(1, 2, 6, 7),
        repro_cmd="python tools/verify_diff_foundation.py",
    )
    with rec.scenario("diff_3way_wall_bump_wait_menu", mandatory=True, min_assertions=9):
        res = de.run_differential_trace(scen, layout=layout, impls=("ASM", "GB_C", "NATIVE_C"))
        _assert_three_way_clean(rec, res, "0x0C00 wall-bump/wait/menu", expected_steps=5)

        # Verify monster actually moved on Step 1 (wall bump) AND Step 2 (B wait), and held on Steps 3-4 (A/B menu)!
        def slot0_pos(im: str, st: int) -> tuple[int, int]:
            m0 = next(m for m in res.snapshots[im][st].monsters if m["slot"] == 0)
            return (m0["row"], m0["col"])

        p0 = slot0_pos("ASM", 0)
        p1 = slot0_pos("ASM", 1)
        p2 = slot0_pos("ASM", 2)
        p3 = slot0_pos("ASM", 3)
        p4 = slot0_pos("ASM", 4)
        rec.invariant("wall bump ('right') actually advanced active monster", p1 != p0, f"{p0} -> {p1}")
        rec.invariant("B wait ('b') actually advanced active monster", p2 != p1, f"{p1} -> {p2}")
        rec.exact("A ('a') opens ITEM_MENU without advancing monster", (res.snapshots["GB_C"][3].turn_phase, p3), ("ITEM_MENU", p2))
        rec.exact("B ('b') closes ITEM_MENU without advancing monster", (res.snapshots["GB_C"][4].turn_phase, p4), ("EXPLORE", p2))


def scenario_4_room_entry_mercy_equiv(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Diff Scenario 4: 3-Way Room-Entry Mercy ($C25F) Lifecycle Parity (seed 0x0C00, EQUIV) ===")
    # On seed 0x0C00 Q1 L1 F2, ('up', 'up', 'right', 'right') crosses from room 1 -> room 2 (4,0),
    # setting room_entry_mercy=1 ($C25F=1), and the following 'b' Wait clears it back to 0 ($33AE).
    scen = de.TraceScenario(
        name="seed_0x0C00_room_entry_mercy_equiv",
        quest_type=1,
        quest_level=1,
        floor=2,
        seed=0x0C00,
        actions=("up", "up", "right", "right", "b"),
        asm_acceptable_states=(1, 7),
        repro_cmd="python tools/verify_diff_foundation.py",
    )
    with rec.scenario("diff_3way_room_entry_mercy", mandatory=True, min_assertions=8):
        res = de.run_differential_trace(scen, layout=layout, impls=("ASM", "GB_C", "NATIVE_C"))
        _assert_three_way_clean(rec, res, "0x0C00 room-entry mercy", expected_steps=6)
        rec.exact(
            "room_entry_mercy == 0 before crossing on all 3 impls",
            tuple(res.snapshots[im][3].status["room_entry_mercy"] for im in res.implementations),
            (0, 0, 0),
        )
        rec.exact(
            "room_entry_mercy == 1 immediately after crossing into room 2 on all 3 impls",
            tuple((res.snapshots[im][4].player["active_room"], res.snapshots[im][4].status["room_entry_mercy"]) for im in res.implementations),
            ((2, 1), (2, 1), (2, 1)),
        )
        rec.exact(
            "room_entry_mercy cleared back to 0 on subsequent Wait turn on all 3 impls",
            tuple(res.snapshots[im][5].status["room_entry_mercy"] for im in res.implementations),
            (0, 0, 0),
        )


def scenario_5_poison_5turn_4hp_equiv(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Diff Scenario 5: 3-Way Poison 5-Turn / 4-HP Countdown Parity (seed 0x0C00, EQUIV) ===")
    scen = de.TraceScenario(
        name="seed_0x0C00_poison_5turn_4hp_equiv",
        quest_type=1,
        quest_level=1,
        floor=2,
        seed=0x0C00,
        initial_poison=5,
        actions=("b", "b", "b", "b", "b"),
        asm_acceptable_states=(1, 7),
        repro_cmd="python tools/verify_diff_foundation.py",
    )
    with rec.scenario("diff_3way_poison_5turn_4hp", mandatory=True, min_assertions=7):
        res = de.run_differential_trace(scen, layout=layout, impls=("ASM", "GB_C", "NATIVE_C"))
        _assert_three_way_clean(rec, res, "0x0C00 poison 5-turn", expected_steps=6)
        hp_seq = tuple(s.player["hp"] for s in res.snapshots["GB_C"])
        pt_seq = tuple(s.status["poison_turns"] for s in res.snapshots["GB_C"])
        rec.exact("poison HP curve is 10->9->8->7->6->6 (4 HP total, 0 dmg on cure turn 5)", hp_seq, (10, 9, 8, 7, 6, 6))
        rec.exact("poison_turns curve is 5->4->3->2->1->0", pt_seq, (5, 4, 3, 2, 1, 0))


def scenario_6_simultaneous_input_priority_equiv(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Diff Scenario 6: 3-Way Simultaneous B+Up Priority (Call_000_3392, EQUIV) ===")
    scen = de.TraceScenario(
        name="seed_0x0105_simultaneous_b_plus_up_equiv",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x0105,
        actions=("up", "b+up"),
        asm_acceptable_states=(1, 7),
        repro_cmd="python tools/verify_diff_foundation.py",
    )
    with rec.scenario("diff_3way_simultaneous_b_plus_up", mandatory=True, min_assertions=6):
        res = de.run_differential_trace(scen, layout=layout, impls=("ASM", "GB_C", "NATIVE_C"))
        _assert_three_way_clean(rec, res, "0x0105 B+Up priority", expected_steps=3)
        rec.exact(
            "B+Up resolves as Up (not Wait), moving to (4,4) and locking TARGET_ADJ on all 3 impls",
            tuple(
                (res.snapshots[im][2].turn_phase, res.snapshots[im][2].player["row"], res.snapshots[im][2].player["col"])
                for im in res.implementations
            ),
            (("TARGET_ADJ", 4, 4), ("TARGET_ADJ", 4, 4), ("TARGET_ADJ", 4, 4)),
        )


def scenario_7_three_way_dark_floor_items_equiv(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Diff Scenario 7: 3-Way Dark Floor Two-Stage Item Menu & Items (Heal, Attack, Cloak, Lamplit, EQUIV) ===")
    # Converted in Step 3.4.5E from 2-way host-only subset to FULL 3-way ASM == GB_C == NATIVE_C
    # equivalence (including slot-for-slot inventory and $C125=2 -> $C125=3 -> $C125=$0E popups!).
    # Sequence:
    #   Heal ($01):    a (menu) -> a (slot) -> a (POPUP_STAT, HP 4->8) -> a (dismiss -> EXPLORE)
    #   Attack ($08):  a (menu, compacts) -> a (slot) -> a (POPUP_STAT, ATK+4, 5t) -> a (dismiss -> 4t)
    #   Cloak ($0A):   a (menu, compacts) -> a (slot) -> a (EXPLORE, Cloak active, ATK+0)
    #   Lamplit ($0D): a (menu, compacts) -> a (slot) -> a (EXPLORE, dark_rows == 0)
    scen = de.TraceScenario(
        name="three_way_items_dark_floor_equiv",
        quest_type=1,
        quest_level=1,
        floor=4,
        seed=0x07BA,
        initial_inventory=(0x01, 0x08, 0x0A, 0x0D, 0, 0, 0, 0),
        initial_hp=4,
        actions=(
            "a", "a", "a", "a",  # Heal
            "a", "a", "a", "a",  # Attack
            "a", "a", "a",       # Cloak
            "a", "a", "a",       # Lamplit
        ),
        compare_inventory_with_asm=True,
        asm_acceptable_states=(1, 2, 3, 0x0E, 6, 7),
        asm_max_wait=400,
        c_acceptable_substates=(0, 1, 2, 3, 4, 5, 6),
        repro_cmd="python tools/verify_diff_foundation.py",
    )
    with rec.scenario("diff_3way_dark_floor_items", mandatory=True, min_assertions=9):
        res = de.run_differential_trace(scen, layout=layout, impls=("ASM", "GB_C", "NATIVE_C"))
        _assert_three_way_clean(rec, res, "0x07BA dark-floor items", expected_steps=15)
        rec.exact(
            "Step 2 enters ITEM_SLOT ($C125=3) and Step 3 enters POPUP_STAT ($C125=$0E) on all 3 impls",
            tuple((res.snapshots[im][2].turn_phase, res.snapshots[im][3].turn_phase) for im in res.implementations),
            (("ITEM_SLOT", "POPUP_STAT"), ("ITEM_SLOT", "POPUP_STAT"), ("ITEM_SLOT", "POPUP_STAT")),
        )
        final_a = res.snapshots["ASM"][-1]
        rec.exact("final HP == 8 after Heal on all 3 impls", final_a.player["hp"], 8)
        rec.exact("final active_buff == Cloak (0x0A) on all 3 impls", final_a.status["active_buff"], 0x0A)
        rec.exact("final dark_rows all illuminated after Lamplit on all 3 impls", sum(final_a.active_room_dark_rows), 0)


def main() -> int:
    parser = argparse.ArgumentParser(description="Step 3.4.5B/C 3-way differential verification suite.")
    parser.add_argument(
        "--seed",
        type=s32.parse_seed,
        default=0x1991,
        help="uint16 RNG seed exercised in Scenario 1 (3-way floor + A/B item menu parity)",
    )
    args = parser.parse_args()

    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder("diff_foundation")
    scenario_1_three_way_seeded_floor_and_menu(layout, args.seed, rec)
    scenario_2_seed_0x0105_auto_target_equiv(layout, rec)
    scenario_3_wall_bump_wait_and_menu_equiv(layout, rec)
    scenario_4_room_entry_mercy_equiv(layout, rec)
    scenario_5_poison_5turn_4hp_equiv(layout, rec)
    scenario_6_simultaneous_input_priority_equiv(layout, rec)
    scenario_7_three_way_dark_floor_items_equiv(layout, rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
