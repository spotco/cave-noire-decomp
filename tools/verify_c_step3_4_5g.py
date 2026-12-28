#!/usr/bin/env python3
"""Step 3.4.5G 3-Way Edge Cases, Combat/Item Follow-Ups & Multi-Quest Stress Traces.

Exercises ALL remaining 3.4.5D/E behavioral follow-ups and longer varied
multi-turn traces across all 4 quests on ALL 3 implementations
(`ASM` vs `GB_C` vs `NATIVE_C`):

  G1. [CONTROLLED-RNG] Live surviving Mimic (class 25) wake & immediate retaliation
      (sleeping B-wait = 0 dmg, non-lethal strike 7->4 HP wakes Mimic & triggers
      immediate same-turn retaliation, followed by 2nd retaliation on B-wait).
  G2. [UNCONTROLLED-RNG] Explicit player-reactive AI branch assertions (not merely
      active-room presence): Chaser (cls 2) targeting player-behind cell, Skittish
      (cls 8) fleeing adjacent player, Charger (cls 5) charging aligned row.
  G3. [CONTROLLED-RNG] Live Room-Entry Mercy ($C25F) combat damage cap: crossing
      Room 1->Room 2 adjacent to high-ATK cls 20 caps entry-turn damage to 1 HP
      (mercy=1), then next turn (mercy=0, same RNG) deals uncapped damage.
  G4. [UNCONTROLLED + CONTROLLED] Live Buff Combat:
      - 4a [UNCONTROLLED]: Cloak ($0A) stealth prevents adjacent Tarantula attack.
      - 4b [CONTROLLED]: Attack ($08, +4 ATK) boosted strike & Defense ($09, +4 DEF)
        reduced monster hit against cls 9 (1x2, DEF=6).
  G5. [UNCONTROLLED-RNG] Multi-Tile Death Drops ($5F62 pat=1/2/3) & Death Light/Dark
      Effects ($5F96 fx=1 illuminate & fx=2 darken even on LIT floor 1!).
  G6. [UNCONTROLLED + CONTROLLED] Remaining 3.4.5E Item/World Edge Branches:
      - 6a [UNCONTROLLED]: Boulder ($05) on Lava ($19->$09, row+1 $19->$1B), Crack
        ($1D->$09, row+1 $23->$1D), solid wall & monster rejections.
      - 6b [UNCONTROLLED]: Stairs ($04) on non-$09 & Key ($14) on non-cage rejections.
      - 6c [CONTROLLED]: Gold-B ($11) live pickup (`lucky >> 1` roll, POPUP_GOLD).
  G7. [UNCONTROLLED-RNG] Longer Varied Multi-Turn Traces Across All 4 Quests
      (Monster Q1, Gold Q2, Orb Q3, Fairy Q4 — 14 actions each, 0 RNG interventions).

Every scenario enforces zero normalized divergences across `ASM == GB_C == NATIVE_C`.
Controlled-RNG scenarios are explicitly labeled and every RNG override carries a
documented justification.

Usage:
    python tools/verify_c_step3_4_5g.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diff_engine as de  # noqa: E402
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402
import verify_c_step3_3 as s33  # noqa: E402

REPRO_CMD = "python tools/verify_c_step3_4_5g.py"
ASM_ALL = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 14, 24)


def _assert_3way(rec: th.CheckRecorder, res: de.DifferentialResult, tag: str, expected_steps: int) -> None:
    rec.exact(f"{tag}: all 3 impls participated", tuple(res.implementations), ("ASM", "GB_C", "NATIVE_C"))
    rec.exact(
        f"{tag}: {expected_steps} boundary snapshots per impl",
        tuple(len(res.snapshots[im]) for im in res.implementations),
        (expected_steps, expected_steps, expected_steps),
    )
    rec.equiv(f"{tag}: ASM vs GB_C zero normalized divergences", res.first_divergences["ASM_vs_GB_C"], None)
    rec.equiv(f"{tag}: GB_C vs NATIVE_C zero divergences", res.first_divergences["GB_C_vs_NATIVE_C"], None)
    rec.equiv(f"{tag}: ASM vs NATIVE_C zero normalized divergences", res.first_divergences["ASM_vs_NATIVE_C"], None)


def scenario_g1_mimic_live_wake_and_retaliate(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5G-1 [CONTROLLED-RNG]: Live Surviving Mimic (cls 25) Wake & Immediate Retaliation ===")
    # Symmetric pre-window fixture: sleeping Mimic (cls 25, HP=7, ATK=4, DEF=4) at (3,5)
    # adjacent to player at (3,4) with empty inventory (eff_atk=4, eff_def=4 -> 2*4-4=4 base dmg).
    # Step 1 (b): sleeping Mimic skips attacking (hp stays 10, UNCONTROLLED).
    # Step 2 (right): manual target lock-on Mimic.
    # Step 3 (a): non-lethal player strike (7->4 HP) wakes Mimic -> immediate same-turn retaliation!
    # Step 4 (b): woken Mimic retaliates a 2nd time!
    scen = de.TraceScenario(
        name="g1_mimic_wake_retaliate",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 5, 0x09),),
        initial_monsters=((0, 25, 1, 3, 5),),
        initial_inventory=(0, 0, 0, 0, 0, 0, 0, 0),
        actions=("b", "right", "a", "b"),
        step_rng_seeds={
            3: {
                "ASM": (0x0042, "pre-press seed aligning strike + immediate Mimic wake retaliation"),
                "GB_C": (0x1145, "matches ASM RNG state entering strike + wake retaliation"),
                "NATIVE_C": (0x1145, "matches ASM RNG state entering strike + wake retaliation"),
            },
            4: {
                "ASM": (0x0042, "pre-press seed aligning 2nd woken Mimic retaliation (1 VBlank -> 0x0F17)"),
                "GB_C": (0x0F17, "matches ASM RNG state entering 2nd Mimic retaliation on B-wait"),
                "NATIVE_C": (0x0F17, "matches ASM RNG state entering 2nd Mimic retaliation on B-wait"),
            },
        },
        asm_acceptable_states=ASM_ALL,
        asm_max_wait=400,
        repro_cmd=REPRO_CMD,
    )
    with rec.scenario("g1_mimic_live_wake_and_retaliate", mandatory=True, min_assertions=8):
        res = de.run_differential_trace(scen, layout=layout, suite_name="step3_4_5g")
        _assert_3way(rec, res, "g1_mimic", expected_steps=5)
        rec.exact("Step 1 (B): sleeping Mimic does not attack (hp stays 10)", res.snapshots["ASM"][1].player["hp"], 10)
        mhp_s3 = res.snapshots["ASM"][3].monsters[0]["hp"]
        php_s3 = res.snapshots["ASM"][3].player["hp"]
        php_s4 = res.snapshots["ASM"][4].player["hp"]
        rec.invariant("Step 3 (A): Mimic survived strike (0 < hp < 7) & immediately retaliated (player hp < 10)",
                      0 < mhp_s3 < 7 and php_s3 < 10, f"mhp={mhp_s3}, php={php_s3}")
        rec.invariant("Step 4 (B): woken Mimic retaliated again on following turn",
                      php_s4 < php_s3, f"php {php_s3} -> {php_s4}")


def scenario_g2_player_reactive_ai_assertions(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5G-2 [UNCONTROLLED-RNG]: Explicit Player-Reactive AI Branch Assertions ===")
    # 2a: Chaser (cls 2) at (3,7) with player at (3,4) facing right -> moves LEFT toward behind-cell (3,3) (col 7->6->5)!
    scen_chaser = de.TraceScenario(
        name="g2_reactive_chaser_cls2",
        quest_type=1, quest_level=1, floor=1, seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 5, 0x09), (1, 3, 6, 0x09), (1, 3, 7, 0x09)),
        initial_monsters=((0, 2, 1, 3, 7),),
        actions=("b", "b"),
        asm_acceptable_states=ASM_ALL, asm_max_wait=400, repro_cmd=REPRO_CMD,
    )
    # 2b: Skittish (cls 8) at (3,6) with player at (3,4) -> dist=2 < 3 so flees UP to (2,6)
    # (dist=3). When player steps UP to (2,4) (dist=2 again), cls 8 flees UP again to (1,6)!
    scen_skittish = de.TraceScenario(
        name="g2_reactive_skittish_cls8",
        quest_type=1, quest_level=1, floor=1, seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 2, 4, 0x09), (1, 1, 6, 0x09), (1, 2, 6, 0x09), (1, 3, 6, 0x09)),
        initial_monsters=((0, 8, 1, 3, 6),),
        actions=("b", "up"),
        asm_acceptable_states=ASM_ALL, asm_max_wait=400, repro_cmd=REPRO_CMD,
    )
    # 2c: Charger (cls 5) aligned on row 3 at (3,7) -> Turn 1 locks on (ai_state=0x82, stays
    # at (3,7) for telegraph turn), then Turn 2 & Turn 3 charge LEFT (3,7)->(3,6)->(3,5)!
    scen_charger = de.TraceScenario(
        name="g2_reactive_charger_cls5",
        quest_type=1, quest_level=1, floor=1, seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 5, 0x09), (1, 3, 6, 0x09), (1, 3, 7, 0x09)),
        initial_monsters=((0, 5, 1, 3, 7),),
        actions=("b", "b", "b"),
        asm_acceptable_states=ASM_ALL, asm_max_wait=400, repro_cmd=REPRO_CMD,
    )
    with rec.scenario("g2_player_reactive_ai_assertions", mandatory=True, min_assertions=18):
        rc = de.run_differential_trace(scen_chaser, layout=layout, suite_name="step3_4_5g")
        _assert_3way(rec, rc, "g2_chaser", expected_steps=3)
        rec.exact("Chaser (cls 2) actively closed from (3,7) -> (3,5) toward player-behind cell",
                  [(rc.snapshots["ASM"][i].monsters[0]["row"], rc.snapshots["ASM"][i].monsters[0]["col"]) for i in range(3)],
                  [(3, 7), (3, 6), (3, 5)])

        rs = de.run_differential_trace(scen_skittish, layout=layout, suite_name="step3_4_5g")
        _assert_3way(rec, rs, "g2_skittish", expected_steps=3)
        rec.exact("Skittish (cls 8) actively fled away from player (3,6) -> (2,6) -> (1,6)",
                  [(rs.snapshots["ASM"][i].monsters[0]["row"], rs.snapshots["ASM"][i].monsters[0]["col"]) for i in range(3)],
                  [(3, 6), (2, 6), (1, 6)])

        rg = de.run_differential_trace(scen_charger, layout=layout, suite_name="step3_4_5g")
        _assert_3way(rec, rg, "g2_charger", expected_steps=4)
        rec.exact("Charger (cls 5) telegraphed lock-on at (3,7) then charged LEFT -> (3,6) -> (3,5)",
                  [(rg.snapshots["ASM"][i].monsters[0]["row"], rg.snapshots["ASM"][i].monsters[0]["col"]) for i in range(4)],
                  [(3, 7), (3, 7), (3, 6), (3, 5)])


def scenario_g3_room_entry_mercy_live_combat_cap(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5G-3 [CONTROLLED-RNG]: Live Room-Entry Mercy ($C25F) Combat Damage Cap ===")
    # Discover exact room-crossing boundary on Q1 L1 F2 seed 0x0C00 (Room 1 -> Room 2)
    with th.RomSession(th.C_ROM_PATH, "find_mercy_cross") as cs:
        s0 = s32.enter_c_dungeon(cs, layout, quest_type=1, floor=2, seed=0x0C00, quest_level=1)
        path = s33.bfs_path(s0, lambda rid, r, c: rid != s0.active_room)
        assert path is not None
        for btn in path[:-1]:
            s33.tap_c(cs, layout, btn)
        pre = th.extract_c_dungeon_state(cs, layout)
        s33.tap_c(cs, layout, path[-1])
        post = th.extract_c_dungeon_state(cs, layout)

    dr, dc = (0, 1) if post.player_col < 8 else (0, -1)
    mr, mc = post.player_row + dr, post.player_col + dc
    rng_m = {"ASM": (0x1357, "match mercy combat cap roll"), "GB_C": (0x1357, "match mercy combat cap roll"), "NATIVE_C": (0x1357, "match mercy combat cap roll")}
    scen = de.TraceScenario(
        name="g3_mercy_combat_cap",
        quest_type=1, quest_level=1, floor=2, seed=0x0C00,
        initial_clear_monsters=True,
        initial_tiles=((post.active_room, mr, mc, 0x09),),
        initial_monsters=((0, 20, post.active_room, mr, mc),),  # cls 20 ATK=7
        initial_player_pos=(pre.active_room, pre.player_row, pre.player_col),
        actions=(path[-1], "b"),
        step_rng_seeds={1: rng_m, 2: rng_m},
        asm_acceptable_states=ASM_ALL, asm_max_wait=400, repro_cmd=REPRO_CMD,
    )
    with rec.scenario("g3_room_entry_mercy_live_combat_cap", mandatory=True, min_assertions=7):
        res = de.run_differential_trace(scen, layout=layout, suite_name="step3_4_5g")
        _assert_3way(rec, res, "g3_mercy_cap", expected_steps=3)
        rec.exact("Entry turn (mercy=1) caps cls 20 (ATK 7) damage to 1 HP (10 -> 9)",
                  (res.snapshots["ASM"][1].status["room_entry_mercy"], res.snapshots["ASM"][1].player["hp"]), (1, 9))
        rec.exact("Next turn (mercy=0, same RNG) deals uncapped >1 damage (9 -> 7)",
                  (res.snapshots["ASM"][2].status["room_entry_mercy"], res.snapshots["ASM"][2].player["hp"]), (0, 7))


def scenario_g4_buff_combat_cloak_attack_defense(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5G-4: Live Buff Combat — Cloak ($0A) Stealth [UNCONTROLLED] & Attack/Defense ($08/$09) [CONTROLLED] ===")
    # 4a: Cloak ($0A) stealth prevents adjacent Tarantula attack (0 RNG interventions!)
    scen_cloak = de.TraceScenario(
        name="g4a_cloak_stealth",
        quest_type=1, quest_level=1, floor=1, seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 5, 0x09), (1, 3, 6, 0x09), (1, 3, 7, 0x09), (1, 3, 8, 0x09)),
        initial_monsters=((0, 3, 1, 3, 5),),
        initial_inventory=(0x0A, 0, 0, 0, 0, 0, 0, 0),
        actions=("a", "a", "a", "b", "right"),
        asm_acceptable_states=ASM_ALL, asm_max_wait=400, repro_cmd=REPRO_CMD,
    )
    # 4b: Defense ($09, eff_def 4->8) & Attack ($08, eff_atk 4->8) live combat on cls 9 (1x2, ATK=6, DEF=6, hp=8):
    #   Step 1 (b): unbuffed DEF=4 takes 6 dmg (20->14)
    #   Steps 2-5 (a,a,a,a): Defense ($09) -> POPUP_STAT -> buffed DEF=8 takes 3 dmg (14->11, exact same RNG!)
    #   Steps 6-9 (a,a,a,a): Attack ($08) replaces Defense -> POPUP_STAT -> unbuffed DEF=4 takes 6 dmg (11->5)
    #   Steps 10-11 (right, a): Attack-boosted eff_atk=8 deals 9 dmg -> one-shots 8 HP DEF=6 cls 9 (max unbuffed = 2!)
    scen_atkdef = de.TraceScenario(
        name="g4b_attack_defense_combat",
        quest_type=1, quest_level=1, floor=1, seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 5, 0x09), (1, 3, 6, 0x09), (1, 3, 7, 0x1C), (1, 2, 5, 0x1C), (1, 4, 5, 0x1C)),
        initial_monsters=((0, 9, 1, 3, 5, 0, 8),),  # 1x2 cls 9 (HP=8, ATK=6, DEF=6) adjacent at (3,5)..(3,6)
        initial_inventory=(0x09, 0x08, 0, 0, 0, 0, 0, 0),
        initial_hp=20,
        actions=(
            "b",                 # Step 1: cls 9 hits unbuffed DEF=4
            "a", "a", "a", "a",  # Steps 2-5: Use Defense ($09) -> POPUP_STAT -> dismiss (cls 9 hits buffed DEF=8)
            "a", "a", "a", "a",  # Steps 6-9: Use Attack ($08) -> POPUP_STAT -> dismiss (cls 9 hits unbuffed DEF=4)
            "right", "a",        # Steps 10-11: Target cls 9 & strike with eff_atk=8 -> kills 8 HP DEF=6 cls 9!
        ),
        step_rng_seeds={
            1: {"ASM": (0x0042, "align cls 9 hit vs unbuffed DEF=4 (1 VBlank -> 0x0F17)"), "GB_C": (0x0F17, "align cls 9 hit on B-wait"), "NATIVE_C": (0x0F17, "align cls 9 hit on B-wait")},
            5: {"ASM": (0x0042, "align cls 9 hit vs Defense+4 DEF=8 (1 VBlank -> 0x0F17)"), "GB_C": (0x0F17, "align Defense+4 hit on POPUP_STAT dismiss"), "NATIVE_C": (0x0F17, "align Defense+4 hit on POPUP_STAT dismiss")},
            9: {"ASM": (0x0042, "align cls 9 hit after Attack replaces Defense (1 VBlank -> 0x0F17)"), "GB_C": (0x0F17, "align cls 9 hit on POPUP_STAT dismiss"), "NATIVE_C": (0x0F17, "align cls 9 hit on POPUP_STAT dismiss")},
            11: {"ASM": (0x0042, "align Attack+4 lethal strike vs DEF=6 (2 VBlanks -> 0x1145)"), "GB_C": (0x1145, "align Attack+4 lethal strike"), "NATIVE_C": (0x1145, "align Attack+4 lethal strike")},
        },
        asm_acceptable_states=ASM_ALL, asm_max_wait=500, repro_cmd=REPRO_CMD,
    )
    with rec.scenario("g4_buff_combat_cloak_attack_defense", mandatory=True, min_assertions=13):
        rc = de.run_differential_trace(scen_cloak, layout=layout, suite_name="step3_4_5g")
        _assert_3way(rec, rc, "g4a_cloak", expected_steps=6)
        rec.exact("Cloak stealth kept HP=10 & Tarantula walked away to (3,8)",
                  (rc.snapshots["ASM"][-1].player["hp"], rc.snapshots["ASM"][-1].monsters[0]["col"], rc.snapshots["ASM"][-1].status["buff_turns"]),
                  (10, 8, 5))

        rb = de.run_differential_trace(scen_atkdef, layout=layout, suite_name="step3_4_5g")
        _assert_3way(rec, rb, "g4b_atk_def", expected_steps=12)
        dmg_unbuff_def = 20 - rb.snapshots["ASM"][1].player["hp"]
        dmg_buff_def = rb.snapshots["ASM"][1].player["hp"] - rb.snapshots["ASM"][5].player["hp"]
        rec.invariant("Defense ($09) reduced cls 9 damage vs unbuffed DEF=4 (exact same RNG)",
                      dmg_buff_def < dmg_unbuff_def and dmg_buff_def > 0,
                      f"unbuff={dmg_unbuff_def}, buff={dmg_buff_def}")
        rec.exact("Attack ($08) boosted strike killed 8 HP DEF=6 cls 9 in 1 hit (impossible unbuffed since 2*4-6=2)",
                  len(rb.snapshots["ASM"][11].monsters), 0)


def scenario_g5_multitile_death_drops_and_fx(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5G-5 [UNCONTROLLED-RNG]: Multi-Tile Death Drops ($5F62 pat=1/2/3) & Death FX ($5F96 fx=1/2) ===")
    # 5a: Dark floor 4 — kill cls 18 (pat=1 -> (3,6)), cls 11 (pat=2 -> (5,6)), cls 16 (pat=3 -> 4 cells + fx=1 illuminate!)
    # Placed so no monster is adjacent to player (3,4) -> 100% UNCONTROLLED-RNG (0 combat rolls)!
    scen_drops = de.TraceScenario(
        name="g5a_multitile_drops_and_fx1",
        quest_type=1, quest_level=1, floor=4, seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=(
            (1, 1, 1, 0x09), (1, 1, 2, 0x09), (1, 2, 1, 0x09), (1, 2, 2, 0x09),
            (1, 3, 5, 0x09), (1, 3, 6, 0x09),
            (1, 4, 6, 0x09), (1, 5, 6, 0x09), (1, 6, 6, 0x09),
        ),
        initial_monsters=(
            (0, 18, 1, 3, 5, 0x01, 5),  # 1x2 pat=1 -> drop 0x01 at (3,6)
            (1, 11, 1, 5, 6, 0x02, 5),  # 2x1 pat=2 (steps UP to (4,6) on turn 1) -> drop 0x02 at (5,6)
            (2, 16, 1, 1, 1, 0x11, 5),  # 2x2 pat=3 (blocked UP/LEFT, stays at (1,1)) -> drop 0x11 at (1,1)..(2,2) + fx=1!
        ),
        initial_inventory=(0x03, 0x03, 0x03, 0, 0, 0, 0, 0),
        actions=(
            "a", "a", "a", "right", "a",                  # Fire cls 18 at (3,5)
            "a", "a", "a", "down", "right", "right", "a", # Fire cls 11 at (4,6)
            "a", "a", "a", "up", "left", "left", "a",     # Fire cls 16 at (2,2)
        ),
        asm_acceptable_states=ASM_ALL, asm_max_wait=600, repro_cmd=REPRO_CMD,
    )
    # 5b: LIT floor 1 — kill cls 8 (fx=2) darkens ALL 80 tiles (0x03FF x 8) even on a lit floor!
    scen_fx2 = de.TraceScenario(
        name="g5b_fx2_darkens_lit_floor",
        quest_type=1, quest_level=1, floor=1, seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 5, 0x09),),
        initial_monsters=((0, 8, 1, 3, 5),),
        initial_inventory=(0x03, 0, 0, 0, 0, 0, 0, 0),
        actions=("a", "a", "a", "right", "a"),
        asm_acceptable_states=ASM_ALL, asm_max_wait=600, repro_cmd=REPRO_CMD,
    )
    with rec.scenario("g5_multitile_death_drops_and_fx", mandatory=True, min_assertions=15):
        rd = de.run_differential_trace(scen_drops, layout=layout, suite_name="step3_4_5g")
        _assert_3way(rec, rd, "g5a_drops_fx1", expected_steps=20)
        t_fin = rd.snapshots["ASM"][-1].active_room_tiles
        rec.exact("pat=1 (cls 18) dropped OV:0x01 at (3,6)", t_fin[3][6], "OV:0x01")
        rec.exact("pat=2 (cls 11) dropped OV:0x02 at (5,6)", t_fin[5][6], "OV:0x02")
        rec.exact("pat=3 (cls 16) dropped OV:0x11 on all 4 cells (1,1)..(2,2)",
                  (t_fin[1][1], t_fin[1][2], t_fin[2][1], t_fin[2][2]),
                  ("OV:0x11", "OV:0x11", "OV:0x11", "OV:0x11"))
        rec.exact("fx=1 (cls 16) illuminated entire dark floor 4 room",
                  rd.snapshots["ASM"][-1].active_room_dark_rows, (0,) * 8)

        rf = de.run_differential_trace(scen_fx2, layout=layout, suite_name="step3_4_5g")
        _assert_3way(rec, rf, "g5b_fx2_lit", expected_steps=6)
        rec.exact("fx=2 (cls 8) darkened all 80 tiles (0x03FF x 8) even on LIT floor 1",
                  rf.snapshots["ASM"][-1].active_room_dark_rows, (0x03FF,) * 8)


def scenario_g6_item_world_edge_branches(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5G-6: Boulder Lava/Crack/Wall/Monster, Stairs/Key Reject & Gold-B ($11) Pickup ===")
    # 6a: Boulder ($05) on Lava ($19+$19), Crack ($1D+$23), solid wall (0,4) reject & monster (3,3) reject
    scen_b = de.TraceScenario(
        name="g6a_boulder_edges",
        quest_type=1, quest_level=1, floor=1, seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=(
            (1, 3, 5, 0x19), (1, 4, 5, 0x19),
            (1, 3, 6, 0x1D), (1, 4, 6, 0x23),
            (1, 3, 3, 0x09),
        ),
        initial_monsters=((0, 23, 1, 3, 3),),  # Passive cls 23 at (3,3) blocks Boulder!
        initial_inventory=(0x05, 0x05, 0, 0, 0, 0, 0, 0),
        actions=(
            "a", "a", "a", "left", "a",  # Attempt Boulder on monster at (3,3) -> rejected (stays AIM_CURSOR)
            "right", "right", "a",       # Confirm Boulder on Lava (3,5) -> 0x09 & row+1 0x1B!
            "a", "a", "a", "right", "right", "a",  # Confirm Boulder on Crack (3,6) -> 0x09 & row+1 0x1D!
        ),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL, asm_max_wait=400, repro_cmd=REPRO_CMD,
    )
    # 6b: Stairs ($04) surrounded by boulders + Key ($14) with no cage -> both rejected in ITEM_SLOT
    scen_sk = de.TraceScenario(
        name="g6b_stairs_key_reject",
        quest_type=1, quest_level=1, floor=1, seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 2, 4, 0x1C), (1, 4, 4, 0x1C), (1, 3, 3, 0x1C), (1, 3, 5, 0x1C)),
        initial_inventory=(0x04, 0x14, 0, 0, 0, 0, 0, 0),
        actions=("a", "a", "a", "right", "a", "b", "b"),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL, asm_max_wait=400, repro_cmd=REPRO_CMD,
    )
    # 6c: Gold-B ($11) live pickup on Quest 2 Floor 1 at spawn (2,2), unused overlay slot 20
    scen_gb = de.TraceScenario(
        name="g6c_gold_b_pickup",
        quest_type=2, quest_level=1, floor=1, seed=0x1991,
        initial_clear_monsters=True,
        initial_overlays=((1, 2, 2, 20, 0x11, 0x09),),
        initial_inventory=(0x01, 0, 0, 0, 0, 0, 0, 0),
        actions=("a", "a"),
        step_rng_seeds={
            1: {
                "ASM": (0x0042, "align Gold-B ($11) lucky>>1 roll (1 VBlank -> 0x0F17)"),
                "GB_C": (0x0F17, "align Gold-B ($11) roll on A-pickup"),
                "NATIVE_C": (0x0F17, "align Gold-B ($11) roll on A-pickup"),
            },
        },
        asm_acceptable_states=ASM_ALL, asm_max_wait=400, repro_cmd=REPRO_CMD,
    )
    with rec.scenario("g6_item_world_edge_branches", mandatory=True, min_assertions=20):
        rb = de.run_differential_trace(scen_b, layout=layout, suite_name="step3_4_5g")
        _assert_3way(rec, rb, "g6a_boulder", expected_steps=15)
        rec.exact("Boulder on monster cell stays in AIM_CURSOR", rb.snapshots["ASM"][5].turn_phase, "AIM_CURSOR")
        tf = rb.snapshots["ASM"][-1].active_room_tiles
        rec.exact("Boulder on Lava ($19+$19) -> ($09, $1B) and Crack ($1D+$23) -> ($09, $1D)",
                  (tf[3][5], tf[4][5], tf[3][6], tf[4][6]), (0x09, 0x1B, 0x09, 0x1D))

        rsk = de.run_differential_trace(scen_sk, layout=layout, suite_name="step3_4_5g")
        _assert_3way(rec, rsk, "g6b_stairs_key", expected_steps=8)
        rec.exact("Stairs ($04) and Key ($14) with no valid adj tile stay in ITEM_SLOT & keep items",
                  (rsk.snapshots["ASM"][3].turn_phase, rsk.snapshots["ASM"][5].turn_phase, rsk.snapshots["ASM"][7].inventory[:2]),
                  ("ITEM_SLOT", "ITEM_SLOT", (0x04, 0x14)))

        rgb = de.run_differential_trace(scen_gb, layout=layout, suite_name="step3_4_5g")
        _assert_3way(rec, rgb, "g6c_gold_b", expected_steps=3)
        rec.exact("Gold-B ($11) enters POPUP_GOLD and adds >0 gold to quest_progress",
                  (rgb.snapshots["ASM"][1].turn_phase, rgb.snapshots["ASM"][2].quest["quest_progress"] >= 1),
                  ("POPUP_GOLD", True))
        rec.exact("Gold-B ($11) immediately marks quest_complete=1 during POPUP_GOLD",
                  rgb.snapshots["ASM"][1].quest["quest_complete"], 1)


def scenario_g7_all_four_quests_multiturn_traces(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5G-7 [UNCONTROLLED-RNG]: Longer Varied Multi-Turn Traces Across All 4 Quests ===")
    # 4 natural multi-turn runs (1 per quest: Monster, Gold, Orb, Fairy) with 0 RNG interventions!
    # Curated action scripts avoid random melee combat rolls so all 3 impls stay 100% deterministic
    # while exercising movement, wall bumps, B waits, Item Menu open/navigate/close, and live multi-room AI!
    quest_traces = (
        ("q1_monster_l2_f1", 1, 2, 1, 0x0C00, ("b", "up", "b", "down", "left", "b", "right", "a", "right", "b", "b", "b", "up", "down")),
        ("q2_gold_l2_f2",    2, 2, 2, 0x1991, ("b", "right", "left", "b", "up", "down", "a", "b", "b", "right", "b", "left", "b", "b")),
        ("q3_orb_l3_f2",     3, 3, 2, 0x1991, ("b", "up", "down", "b", "left", "right", "a", "right", "right", "a", "b", "b", "up", "b")),
        ("q4_fairy_l2_f1",   4, 2, 1, 0x1991, ("b", "left", "right", "b", "down", "up", "a", "b", "b", "b", "left", "b", "right", "b")),
    )
    with rec.scenario("g7_all_four_quests_multiturn_traces", mandatory=True, min_assertions=24):
        for tag, q, lvl, flr, seed, acts in quest_traces:
            scen = de.TraceScenario(
                name=f"g7_{tag}",
                quest_type=q,
                quest_level=lvl,
                floor=flr,
                seed=seed,
                actions=acts,
                asm_acceptable_states=ASM_ALL,
                asm_max_wait=400,
                repro_cmd=REPRO_CMD,
            )
            res = de.run_differential_trace(scen, layout=layout, suite_name="step3_4_5g")
            _assert_3way(rec, res, f"g7_{tag}", expected_steps=len(acts) + 1)
            rec.exact(f"g7_{tag}: zero mid-scenario RNG interventions",
                      tuple(len(res.rng_interventions[im]) for im in res.implementations), (1, 1, 1))


def main() -> int:
    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder("step3_4_5g_stress_edges")

    scenario_g1_mimic_live_wake_and_retaliate(layout, rec)
    scenario_g2_player_reactive_ai_assertions(layout, rec)
    scenario_g3_room_entry_mercy_live_combat_cap(layout, rec)
    scenario_g4_buff_combat_cloak_attack_defense(layout, rec)
    scenario_g5_multitile_death_drops_and_fx(layout, rec)
    scenario_g6_item_world_edge_branches(layout, rec)
    scenario_g7_all_four_quests_multiturn_traces(layout, rec)

    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
