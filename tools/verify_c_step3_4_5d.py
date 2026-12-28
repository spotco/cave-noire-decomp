#!/usr/bin/env python3
"""Step 3.4.5D 3-Way Differential Verification Suite:
All 26 Monster Classes, Movement Families, Footprints, Damage Boundaries & Multi-Turn Combat.

Exercises `tools/diff_engine.py` across ALL THREE implementations:
  - `ASM`      : untouched original Game Boy ROM (`src/game.gb`) in PyBoy
  - `GB_C`     : compiled GBDK-2020 C ROM (`c_src/cave_noire_c.gb`) in PyBoy
  - `NATIVE_C` : compiled native desktop C99 core (`c_src/build/native_trace_runner`)

Scenarios (ZERO XFAILs, ZERO mid-scenario WRAM edits, ZERO WRAM monster injection):
  1. [3-way EQUIV] All 26 monster classes (`class_id = 2..27`) across 11 natural
     procedural floors x 5 multi-turn iterations (`b` x 5):
     - Covers 26/26 classes, all 4 footprints (1x1, 1x2, 2x1, 2x2), all 23 moving
       classes actually moving, and all 5 player-reactive classes (2, 5, 8, 20, 23)
       acting in `active_room`.
  2. [3-way EQUIV] Multi-turn combat with Sword +2 (`0x19`) & low-HP desperate Table 1
     (`hp = 2 < 3`, Bank 1 `$5D22`) killing 2 Tarantulas in sequence on seed `0x0105`
     (`quest_progress: 0 -> 1 -> 2`), with recorded & justified RNG interventions.
  3. [3-way EQUIV] Shield +5 (`0x1F`, `eff_def = 9`) `2*atk < def` boundary (`2*4 < 9`,
     `base = 1`, Bank 1 `$5CA6-$5CC2`) on seed `0x0105` deferred Tarantula attack.
  4. [3-way EQUIV] `DEF = 99` melee immunity & passive `flags & 0x20` no-retaliation
     against naturally-spawned class 23 (alongside 1x2 Pester class 18) on Q4 L4 F1 `0x07BA`.
  5. [3-way EQUIV] Sleeping Mimic (class 25) auto-target skip (`Bank1_57BB`), no attack
     while sleeping, manual bump targeting (`$C125=6`), and Mimic kill/drop parity
     (alongside 2x1 class 11) on Q1 L8 F1 `0x0105`.

Usage:
    python tools/verify_c_step3_4_5d.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diff_engine as de  # noqa: E402
import test_harness as th  # noqa: E402

# Minimal covering set of 11 real procedural floors spawning ALL 26 monster classes (2..27),
# moving all 23 moving classes across 5 turns, and placing all 5 player-reactive classes
# (2, 5, 8, 20, 23) in active_room — with zero WRAM monster injection.
ALL_26_CLASS_CASES: tuple[tuple[str, int, int, int, int], ...] = (
    ("cov_01_q3_l8_f4",  3,  8, 4, 0x0C00),  # 2,3,4,8,9,15,20,22,24
    ("cov_02_q1_l4_f4",  1,  4, 4, 0x0207),  # 5,7,8,13,18,21,23
    ("cov_03_q3_l10_f4", 3, 10, 4, 0x0456),  # 2,3,10,22,25,26,27
    ("cov_04_q1_l1_f2",  1,  1, 2, 0x0207),  # 6,19
    ("cov_05_q4_l4_f4",  4,  4, 4, 0x0207),  # 11,17,18,22
    ("cov_06_q2_l4_f4",  2,  4, 4, 0x0207),  # 2,8,14,22,23(active),25
    ("cov_07_q2_l6_f2",  2,  6, 2, 0x0456),  # 2(active),8(active),22,26
    ("cov_08_q1_l4_f2",  1,  4, 2, 0x0105),  # 5(active),7,22
    ("cov_09_q1_l8_f3",  1,  8, 3, 0x0207),  # 4,9,20(active)
    ("cov_10_q1_l10_f6", 1, 10, 6, 0x0105),  # 12
    ("cov_11_q1_l8_f6",  1,  8, 6, 0x0C00),  # 4,5,9,16,18,19,24
)


def _assert_3way_zero_div(
    rec: th.CheckRecorder,
    res: de.DiffTraceResult,
    prefix: str,
    expected_steps: int,
) -> None:
    rec.exact(f"{prefix}: all 3 impls participated", res.implementations, ("ASM", "GB_C", "NATIVE_C"))
    rec.exact(
        f"{prefix}: captured {expected_steps} snapshots per impl",
        tuple(len(res.snapshots[im]) for im in res.implementations),
        (expected_steps, expected_steps, expected_steps),
    )
    rec.equiv(f"{prefix}: ASM vs GB_C zero normalized divergences", res.first_divergences["ASM_vs_GB_C"], None)
    rec.equiv(
        f"{prefix}: GB_C vs NATIVE_C (HOST-PARITY) zero divergences",
        res.first_divergences["GB_C_vs_NATIVE_C"],
        None,
    )
    rec.equiv(f"{prefix}: ASM vs NATIVE_C zero normalized divergences", res.first_divergences["ASM_vs_NATIVE_C"], None)


def scenario_1_all_26_monster_classes_3way(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.4.5D Scenario 1: All 26 Monster Classes (2..27) 3-Way Multi-Turn AI Parity ===")
    all_seen: set[int] = set()
    all_moved: set[int] = set()
    active_reactive: set[int] = set()
    reactive_set = {2, 5, 8, 20, 23}

    with rec.scenario("s1_all_26_monster_classes_3way", mandatory=True, min_assertions=36):
        for name, qtype, qlvl, flr, seed in ALL_26_CLASS_CASES:
            scen = de.TraceScenario(
                name=name,
                quest_type=qtype,
                quest_level=qlvl,
                floor=flr,
                seed=seed,
                actions=("b", "b", "b", "b", "b"),
                asm_acceptable_states=(1, 6, 7),
                repro_cmd="python tools/verify_c_step3_4_5d.py",
            )
            res = de.run_differential_trace(
                scen,
                layout=layout,
                impls=("ASM", "GB_C", "NATIVE_C"),
                suite_name="step3_4_5d_monsters_combat",
            )
            init_m = {m["slot"]: m for m in res.snapshots["ASM"][0].monsters}
            act_room = res.snapshots["ASM"][0].player["active_room"]
            seen = {m["class_id"] for m in res.snapshots["ASM"][0].monsters}
            moved = {
                m["class_id"]
                for sn in res.snapshots["ASM"][1:]
                for m in sn.monsters
                if m["slot"] in init_m
                and (init_m[m["slot"]]["row"], init_m[m["slot"]]["col"]) != (m["row"], m["col"])
            }
            act_here = {
                m["class_id"]
                for m in res.snapshots["ASM"][0].monsters
                if m["room_id"] == act_room
            }
            all_seen |= seen
            all_moved |= moved
            active_reactive |= (act_here & reactive_set)

            rec.equiv(
                f"{name} (classes={sorted(seen)}): ASM vs GB_C zero divergences over 5 turns",
                res.first_divergences["ASM_vs_GB_C"],
                None,
            )
            rec.equiv(
                f"{name}: GB_C vs NATIVE_C (HOST-PARITY) zero divergences over 5 turns",
                res.first_divergences["GB_C_vs_NATIVE_C"],
                None,
            )
            rec.equiv(
                f"{name}: ASM vs NATIVE_C zero divergences over 5 turns",
                res.first_divergences["ASM_vs_NATIVE_C"],
                None,
            )

        rec.exact("all 26 monster classes (2..27) covered in 3-way ASM/GB_C/NATIVE_C traces", sorted(all_seen), list(range(2, 28)))
        # All 23 non-stationary/non-sleeping classes (everything except stationary 4, 21 and sleeping Mimic 25) moved!
        expected_moving = sorted(set(range(2, 28)) - {4, 21, 25})
        rec.exact("all 23 moving monster classes actually changed coordinates", sorted(all_moved), expected_moving)
        rec.exact("all 5 player-reactive classes (2,5,8,20,23) tested in active_room", sorted(active_reactive), sorted(reactive_set))


def scenario_2_multiturn_combat_sword_lowhp_and_kills(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.4.5D Scenario 2: 3-Way Multi-Turn Combat (Sword+2, Low-HP Table 1, 2 Sequential Kills) ===")
    # Symmetric pre-window fixture: Sword +2 (0x19 -> eff_atk=6) and HP=2 (< 3 -> Table 1 desperate scale).
    # On seed 0x0105 Q1 L1 F1, player kills slot 0 Tarantula at step 3 (quest_progress 0->1),
    # walks right x3 to meet slot 1 Tarantula directly above at (3,7), bumps up & kills slot 1 at step 8 (progress 1->2)!
    scen = de.TraceScenario(
        name="multiturn_combat_sword2_lowhp_2kills",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x0105,
        initial_inventory=(0x19, 0, 0, 0, 0, 0, 0, 0),
        initial_hp=2,
        actions=("up", "up", "a", "right", "right", "right", "up", "a"),
        step_rng_seeds={
            3: {
                "ASM": (0x0042, "pre-press seed: 2 ASM VBlank ticks -> 0x1145 entering CalculateDamage (kill 1)"),
                "GB_C": (0x1145, "matches ASM RNG state 0x1145 entering CalculateDamage (kill 1)"),
                "NATIVE_C": (0x1145, "matches ASM RNG state 0x1145 entering CalculateDamage (kill 1)"),
            },
            8: {
                "ASM": (0x0042, "pre-press seed: 2 ASM VBlank ticks -> 0x1145 entering CalculateDamage (kill 2)"),
                "GB_C": (0x1145, "matches ASM RNG state 0x1145 entering CalculateDamage (kill 2)"),
                "NATIVE_C": (0x1145, "matches ASM RNG state 0x1145 entering CalculateDamage (kill 2)"),
            },
        },
        asm_acceptable_states=(1, 6, 7),
        repro_cmd="python tools/verify_c_step3_4_5d.py",
    )
    with rec.scenario("s2_multiturn_combat_sword_lowhp_2kills", mandatory=True, min_assertions=9):
        res = de.run_differential_trace(
            scen, layout=layout, impls=("ASM", "GB_C", "NATIVE_C"), suite_name="step3_4_5d_monsters_combat"
        )
        _assert_3way_zero_div(rec, res, "multi-turn 2-kill combat", expected_steps=9)
        rec.exact(
            "eff_attack == 6 (base 4 + Sword+2) on all 3 impls",
            tuple(res.snapshots[im][0].player["eff_attack"] for im in res.implementations),
            (6, 6, 6),
        )
        rec.exact(
            "kill 1 (step 3) increments quest_progress to 1 on all 3 impls",
            tuple(res.snapshots[im][3].quest["quest_progress"] for im in res.implementations),
            (1, 1, 1),
        )
        rec.exact(
            "kill 2 (step 8) increments quest_progress to 2 and clears both Tarantulas on all 3 impls",
            tuple(
                (
                    res.snapshots[im][8].quest["quest_progress"],
                    len([m for m in res.snapshots[im][8].monsters if m["room_id"] == 1]),
                )
                for im in res.implementations
            ),
            ((2, 0), (2, 0), (2, 0)),
        )
        rec.invariant(
            "all RNG interventions recorded with justifications on all 3 impls",
            all(
                len(res.rng_interventions[im]) == 3
                and all(bool(ev.get("reason")) for ev in res.rng_interventions[im])
                for im in res.implementations
            ),
            str({im: len(res.rng_interventions[im]) for im in res.implementations}),
        )


def scenario_3_shield_2atk_lt_def_boundary(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.4.5D Scenario 3: 3-Way Shield+5 & 2*atk < def Damage Boundary (base=1) ===")
    # Symmetric pre-window fixture: Shield +5 (0x1F -> eff_def=9) vs Tarantula (atk=4):
    # 2*4 = 8 < 9 -> base = 1; on 0x0FF9 (roll with scale < 31) damage is 0 (vs 2 without Shield+5!).
    scen = de.TraceScenario(
        name="shield5_2atk_lt_def_boundary",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x0105,
        initial_inventory=(0x1F, 0, 0, 0, 0, 0, 0, 0),
        actions=("up", "up", "b"),
        step_rng_seeds={
            3: {
                "ASM": (0x0042, "pre-press seed: 26 ASM VBlank ticks -> 0x0FF9 entering Tarantula CalculateDamage"),
                "GB_C": (0x0FF9, "matches ASM RNG state 0x0FF9 entering Tarantula CalculateDamage"),
                "NATIVE_C": (0x0FF9, "matches ASM RNG state 0x0FF9 entering Tarantula CalculateDamage"),
            }
        },
        asm_acceptable_states=(1, 6, 7),
        repro_cmd="python tools/verify_c_step3_4_5d.py",
    )
    with rec.scenario("s3_shield_2atk_lt_def_boundary", mandatory=True, min_assertions=7):
        res = de.run_differential_trace(
            scen, layout=layout, impls=("ASM", "GB_C", "NATIVE_C"), suite_name="step3_4_5d_monsters_combat"
        )
        _assert_3way_zero_div(rec, res, "Shield+5 2*atk<def", expected_steps=4)
        rec.exact(
            "eff_defense == 9 (base 4 + Shield+5) on all 3 impls",
            tuple(res.snapshots[im][0].player["eff_defense"] for im in res.implementations),
            (9, 9, 9),
        )
        rec.exact(
            "Tarantula hit under 2*4 < 9 deals 0 dmg (hp remains 10) on all 3 impls",
            tuple(res.snapshots[im][3].player["hp"] for im in res.implementations),
            (10, 10, 10),
        )


def scenario_4_def99_immune_and_passive_class23(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.4.5D Scenario 4: 3-Way DEF=99 Melee Immunity & Passive Class 23 + 1x2 Pester (Class 18) ===")
    # Natural floor Q4 L4 F1 seed 0x07BA: passive DEF=99 class 23 (hp=1) + 1x2 Pester (class 18) in active room.
    scen = de.TraceScenario(
        name="def99_immune_passive_cls23",
        quest_type=4,
        quest_level=4,
        floor=1,
        seed=0x07BA,
        actions=("down", "right", "a"),
        asm_acceptable_states=(1, 6, 7),
        repro_cmd="python tools/verify_c_step3_4_5d.py",
    )
    with rec.scenario("s4_def99_immune_passive_cls23", mandatory=True, min_assertions=7):
        res = de.run_differential_trace(
            scen, layout=layout, impls=("ASM", "GB_C", "NATIVE_C"), suite_name="step3_4_5d_monsters_combat"
        )
        _assert_3way_zero_div(rec, res, "DEF=99 class 23", expected_steps=4)
        rec.exact(
            "DEF=99 class 23 survives melee with hp=1 on all 3 impls",
            tuple(
                next(m["hp"] for m in res.snapshots[im][3].monsters if m["slot"] == 0)
                for im in res.implementations
            ),
            (1, 1, 1),
        )
        rec.exact(
            "passive class 23 never retaliates (player hp stays 10) on all 3 impls",
            tuple(res.snapshots[im][3].player["hp"] for im in res.implementations),
            (10, 10, 10),
        )


def scenario_5_mimic_sleep_skip_manual_target_and_kill(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.4.5D Scenario 5: 3-Way Mimic (Class 25) Sleep Skip, Manual Target & Kill + 2x1 Class 11 ===")
    # Natural floor Q1 L8 F1 seed 0x0105: sleeping Mimic (class 25, hp=7) at (5,5) + 2x1 class 11 at (3,3).
    # Symmetric Sword +5 (0x1B -> eff_atk=9) one-shots Mimic cleanly after manual target ($C125=6).
    scen = de.TraceScenario(
        name="mimic_sleep_manual_target_kill",
        quest_type=1,
        quest_level=8,
        floor=1,
        seed=0x0105,
        initial_inventory=(0x1B, 0, 0, 0, 0, 0, 0, 0),
        actions=("up", "right", "a"),
        step_rng_seeds={
            3: {
                "ASM": (0x0042, "pre-press seed: 2 ASM VBlank ticks -> 0x1145 entering CalculateDamage (Mimic kill)"),
                "GB_C": (0x1145, "matches ASM RNG state 0x1145 entering CalculateDamage (Mimic kill)"),
                "NATIVE_C": (0x1145, "matches ASM RNG state 0x1145 entering CalculateDamage (Mimic kill)"),
            }
        },
        asm_acceptable_states=(1, 6, 7),
        repro_cmd="python tools/verify_c_step3_4_5d.py",
    )
    with rec.scenario("s5_mimic_sleep_manual_target_kill", mandatory=True, min_assertions=8):
        res = de.run_differential_trace(
            scen, layout=layout, impls=("ASM", "GB_C", "NATIVE_C"), suite_name="step3_4_5d_monsters_combat"
        )
        _assert_3way_zero_div(rec, res, "Mimic sleep/target/kill", expected_steps=4)
        rec.exact(
            "Step 1 ('up') adjacent to sleeping Mimic stays EXPLORE (no auto-target) & hp=10 on all 3 impls",
            tuple((res.snapshots[im][1].turn_phase, res.snapshots[im][1].player["hp"]) for im in res.implementations),
            (("EXPLORE", 10), ("EXPLORE", 10), ("EXPLORE", 10)),
        )
        rec.exact(
            "Step 2 ('right') manually targets sleeping Mimic (slot 1 at (5,5)) on all 3 impls",
            tuple((res.snapshots[im][2].turn_phase, res.snapshots[im][2].target["slot"]) for im in res.implementations),
            (("TARGET_ADJ", 1), ("TARGET_ADJ", 1), ("TARGET_ADJ", 1)),
        )
        rec.exact(
            "Step 3 ('a') kills Mimic & increments quest_progress to 1 on all 3 impls",
            tuple(
                (
                    res.snapshots[im][3].quest["quest_progress"],
                    any(m["slot"] == 1 for m in res.snapshots[im][3].monsters),
                )
                for im in res.implementations
            ),
            ((1, False), (1, False), (1, False)),
        )


def main() -> int:
    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder("step3_4_5d_monsters_combat")
    scenario_1_all_26_monster_classes_3way(layout, rec)
    scenario_2_multiturn_combat_sword_lowhp_and_kills(layout, rec)
    scenario_3_shield_2atk_lt_def_boundary(layout, rec)
    scenario_4_def99_immune_and_passive_class23(layout, rec)
    scenario_5_mimic_sleep_skip_manual_target_and_kill(layout, rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
