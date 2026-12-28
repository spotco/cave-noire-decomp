#!/usr/bin/env python3
"""Step 3.4.5B Differential Foundation Verification Suite.

Exercises the shared 3-way normalized snapshot & replay engine (`tools/diff_engine.py`)
across:
  - `ASM`      : untouched original Game Boy ROM (`src/game.gb`) in PyBoy
  - `GB_C`     : compiled GBDK-2020 C ROM (`c_src/cave_noire_c.gb`) in PyBoy
  - `NATIVE_C` : compiled native desktop C99 core (`c_src/build/native_trace_runner`)

Scenarios:
  1. [3-way EQUIV] Clean open-floor movement trace on Quest 1 Lv1 Floor 2 (seed 0x0C00)
     comparing ALL THREE implementations (`ASM`, `GB_C`, `NATIVE_C`) at every boundary.
  2. [3-way HOST-PARITY + XFAIL] Seed `0x0105` Quest 1 Lv1 Floor 1 approach (`up`, `up`):
     - Verifies Step 0 & Step 1 match across ALL THREE (`ASM == GB_C == NATIVE_C`).
     - Verifies `GB_C == NATIVE_C` (`HOST-PARITY`) across every step including Step 2.
     - Detects & reports the exact Step 2 (`up`) approach/auto-target divergence between
       `ASM` (`TARGET_ADJ`, `hp=10`, slot 1 at `(3,6)`) and `GB_C`/`NATIVE_C` (`EXPLORE`,
       `hp=9`, slot 1 at `(3,7)`) as an explicit `XFAIL [KNOWN_DIV]` with full before/after
       snapshots and a reproducible artifact bundle (`repro.json`).
  3. [3-way HOST-PARITY + XFAIL] Seed `0x0C00` wall-bump (`right`) turn-consumption
     discrepancy newly surfaced by the 3-way engine: ASM advances monster turns on a
     solid wall bump (`(3,5)->(3,6)`), whereas C's `WORLD_EVENT_BLOCKED` skips monster turns.
  4. [2-way Subset HOST-PARITY] Explicit subset comparison (`GB_C` vs `NATIVE_C` only —
     documenting why `ASM` is excluded due to Step 3.4.5C `A`/`B` item-menu binding diff)
     across dark-floor movement, Heal, Attack buff + countdown, Cloak, and Lamplit.

Usage:
    python tools/verify_diff_foundation.py [--seed 0x0105]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diff_engine as de  # noqa: E402
import test_harness as th  # noqa: E402


def scenario_1_three_way_clean_movement(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Diff Scenario 1: 3-Way Normalized Replay — Open-Floor Movement (ASM vs GB_C vs NATIVE_C, seed 0x0C00) ===")
    scen = de.TraceScenario(
        name="three_way_clean_movement_0x0C00",
        quest_type=1,
        quest_level=1,
        floor=2,
        seed=0x0C00,
        actions=("left", "up", "left"),  # open-floor steps (player + Tarantula move together without triggering auto-target)
        repro_cmd="python tools/verify_diff_foundation.py",
    )
    with rec.scenario("diff_3way_clean_movement", mandatory=True, min_assertions=5):
        res = de.run_differential_trace(scen, layout=layout, impls=("ASM", "GB_C", "NATIVE_C"))
        rec.exact("all 3 implementations participated", res.implementations, ("ASM", "GB_C", "NATIVE_C"))
        rec.exact(
            "captured 4 boundary snapshots per impl (init + 3 steps)",
            tuple(len(res.snapshots[im]) for im in res.implementations),
            (4, 4, 4),
        )
        rec.equiv(
            "ASM vs GB_C zero normalized divergences across all steps",
            res.first_divergences["ASM_vs_GB_C"],
            None,
        )
        rec.equiv(
            "GB_C vs NATIVE_C (HOST-PARITY) zero divergences including rng_state & ai_state",
            res.first_divergences["GB_C_vs_NATIVE_C"],
            None,
        )
        rec.equiv(
            "ASM vs NATIVE_C zero normalized divergences across all steps",
            res.first_divergences["ASM_vs_NATIVE_C"],
            None,
        )


def scenario_2_seed_0x0105_approach_divergence(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Diff Scenario 2: 3-Way Seed 0x0105 Approach & Auto-Target Divergence Detection ===")
    scen = de.TraceScenario(
        name="seed_0x0105_approach_auto_target",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x0105,
        actions=("up", "up"),
        repro_cmd="python tools/verify_diff_foundation.py --seed 0x0105",
    )
    with rec.scenario("diff_3way_0x0105_approach_divergence", mandatory=True, min_assertions=7):
        res = de.run_differential_trace(
            scen,
            layout=layout,
            impls=("ASM", "GB_C", "NATIVE_C"),
            capture_on_divergence=True,
            suite_name="diff_foundation",
        )
        # Print concise per-step table showing player HP & turn_phase after each movement!
        for step_i in range(3):
            act = res.snapshots["ASM"][step_i].action
            parts = []
            for im in ("ASM", "GB_C", "NATIVE_C"):
                sn = res.snapshots[im][step_i]
                parts.append(
                    f"{im}[phase={sn.turn_phase}, pos=({sn.player['row']},{sn.player['col']}), hp={sn.player['hp']}]"
                )
            print(f"    step {step_i} ({act:4s}): " + " | ".join(parts))

        # Step 0 & Step 1 MUST match across all 3 implementations
        rec.equiv(
            "Step 0 (init) ASM == GB_C == NATIVE_C",
            (
                de.compare_snapshots(res.snapshots["ASM"][0], res.snapshots["GB_C"][0]),
                de.compare_snapshots(res.snapshots["ASM"][0], res.snapshots["NATIVE_C"][0]),
            ),
            ({}, {}),
        )
        rec.equiv(
            "Step 1 ('up') ASM == GB_C == NATIVE_C (pos=(5,4), hp=10, EXPLORE, Tarantulas match)",
            (
                de.compare_snapshots(res.snapshots["ASM"][1], res.snapshots["GB_C"][1]),
                de.compare_snapshots(res.snapshots["ASM"][1], res.snapshots["NATIVE_C"][1]),
            ),
            ({}, {}),
        )
        # GB_C vs NATIVE_C MUST have 0 divergences across ALL steps (exact Host-vs-SM83 parity!)
        rec.equiv(
            "GB_C vs NATIVE_C (HOST-PARITY) matches across all steps including rng_state",
            res.first_divergences["GB_C_vs_NATIVE_C"],
            None,
        )

        # ASM vs GB_C and ASM vs NATIVE_C MUST detect the exact Step 2 auto-target & HP divergence!
        div_ag = res.first_divergences["ASM_vs_GB_C"]
        div_an = res.first_divergences["ASM_vs_NATIVE_C"]
        rec.exact("first divergence detected at step 2 ('up') for ASM vs GB_C", (div_ag.step_index, div_ag.action) if div_ag else None, (2, "up"))
        rec.exact("first divergence detected at step 2 ('up') for ASM vs NATIVE_C", (div_an.step_index, div_an.action) if div_an else None, (2, "up"))

        # Confirm the diff explicitly includes turn_phase, player HP (10 vs 9), target, and monsters_core!
        assert div_ag is not None and div_an is not None
        rec.invariant(
            "Step 2 divergence captures turn_phase, player HP (10 vs 9) & monster drift",
            all(k in div_ag.field_diffs for k in ("turn_phase", "player", "target", "monsters_core"))
            and div_ag.field_diffs["turn_phase"] == {"ASM": "TARGET_ADJ", "GB_C": "EXPLORE"}
            and div_ag.after_left["player"]["hp"] == 10
            and div_ag.after_right["player"]["hp"] == 9,
            f"fields={sorted(div_ag.field_diffs.keys())}, hp=(ASM=10, GB_C=9)",
        )

        # Verify reproducible artifact bundle was written with schema v3 & complete replay history
        rec.exact("divergence artifact bundle written", res.bundle_dir is not None and (res.bundle_dir / "repro.json").exists(), True)
        assert res.bundle_dir is not None
        payload = json.loads((res.bundle_dir / "repro.json").read_text(encoding="utf-8"))
        rec.exact("artifact records all 3 implementations", payload["extra"]["implementations"], ["ASM", "GB_C", "NATIVE_C"])

        # Record the known gameplay defect explicitly as XFAIL [KNOWN_DIV] (distinct from PASS!)
        rec.expect_divergence(
            "seed 0x0105 Step 2 ('up') auto-target lock-on & free-hit discrepancy (ASM vs GB_C/NATIVE_C)",
            diverged=True,
            detail=(
                f"before(step 1): ASM hp={div_ag.before_left['player']['hp']} {div_ag.before_left['turn_phase']} | "
                f"after(step 2): ASM hp={div_ag.after_left['player']['hp']} {div_ag.after_left['turn_phase']} vs "
                f"GB_C/NATIVE_C hp={div_ag.after_right['player']['hp']} {div_ag.after_right['turn_phase']}"
            ),
            bug_id="3.4.5C-auto-target",
            capture_repro=False,  # already captured by diff_engine at res.bundle_dir
        )


def scenario_3_wall_bump_turn_consumption_divergence(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Diff Scenario 3: 3-Way Wall-Bump Turn-Consumption Discrepancy (seed 0x0C00, 'right') ===")
    scen = de.TraceScenario(
        name="seed_0x0C00_wall_bump_turn_consumption",
        quest_type=1,
        quest_level=1,
        floor=2,
        seed=0x0C00,
        actions=("right",),  # solid wall bump from (6,8); ASM advances monster turn, C currently skips it
        repro_cmd="python tools/verify_diff_foundation.py",
    )
    with rec.scenario("diff_3way_wall_bump_divergence", mandatory=True, min_assertions=4):
        res = de.run_differential_trace(
            scen,
            layout=layout,
            impls=("ASM", "GB_C", "NATIVE_C"),
            capture_on_divergence=True,
            suite_name="diff_foundation",
        )
        rec.equiv(
            "GB_C vs NATIVE_C (HOST-PARITY) identical on wall bump",
            res.first_divergences["GB_C_vs_NATIVE_C"],
            None,
        )
        div_ag = res.first_divergences["ASM_vs_GB_C"]
        div_an = res.first_divergences["ASM_vs_NATIVE_C"]
        rec.exact("wall-bump divergence detected at step 1 ('right') for ASM vs GB_C", (div_ag.step_index, div_ag.action) if div_ag else None, (1, "right"))
        rec.exact("wall-bump divergence detected at step 1 ('right') for ASM vs NATIVE_C", (div_an.step_index, div_an.action) if div_an else None, (1, "right"))
        assert div_ag is not None
        rec.expect_divergence(
            "seed 0x0C00 Step 1 ('right') wall-bump monster-turn discrepancy (ASM advances monsters, C skips)",
            diverged="monsters_core" in div_ag.field_diffs,
            detail=f"field_diffs={div_ag.field_diffs}",
            bug_id="3.4.5C-wall-bump-turn",
            capture_repro=False,
        )


def scenario_4_two_way_host_sm83_item_parity(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Diff Scenario 4: Explicit 2-Way Subset Comparison (GB_C vs NATIVE_C, Dark Floor + Items) ===")
    # ASM intentionally excluded from this subset because C currently binds B -> Item Menu
    # (ASM binds A -> Item Menu; scheduled for fix in Step 3.4.5C).
    scen = de.TraceScenario(
        name="two_way_gbc_vs_native_items_dark_floor",
        quest_type=1,
        quest_level=1,
        floor=4,
        seed=0x07BA,
        initial_inventory=(0x01, 0x08, 0x0A, 0x0D, 0, 0, 0, 0),
        initial_hp=4,
        actions=("b", "a", "b", "a", "b", "a", "b", "a"),
        repro_cmd="python tools/verify_diff_foundation.py",
    )
    with rec.scenario("diff_2way_host_sm83_items", mandatory=True, min_assertions=5):
        res = de.run_differential_trace(scen, layout=layout, impls=("GB_C", "NATIVE_C"))
        rec.exact("explicitly recorded 2-way subset ('GB_C', 'NATIVE_C')", res.implementations, ("GB_C", "NATIVE_C"))
        rec.equiv(
            "GB_C vs NATIVE_C zero divergences across Heal, Attack, Cloak & Lamplit (including dark_rows & rng_state)",
            res.first_divergences["GB_C_vs_NATIVE_C"],
            None,
        )
        final_c = res.snapshots["GB_C"][-1]
        rec.exact("final HP == 8 after Heal", final_c.player["hp"], 8)
        rec.exact("final active_buff == Cloak (0x0A)", final_c.status["active_buff"], 0x0A)
        rec.exact("final dark_rows all illuminated after Lamplit", sum(final_c.active_room_dark_rows), 0)


def main() -> int:
    parser = argparse.ArgumentParser(description="Step 3.4.5B 3-way differential foundation verification.")
    parser.add_argument("--seed", default="0x0105", help="Nominal CLI seed (curated scenarios use fixed deterministic seeds)")
    _ = parser.parse_args()

    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder("diff_foundation")
    scenario_1_three_way_clean_movement(layout, rec)
    scenario_2_seed_0x0105_approach_divergence(layout, rec)
    scenario_3_wall_bump_turn_consumption_divergence(layout, rec)
    scenario_4_two_way_host_sm83_item_parity(layout, rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
