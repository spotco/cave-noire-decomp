#!/usr/bin/env python3
"""Step 3.4.5E — Items & World 3-Way Differential Verification Suite.

Verifies item-menu flow, all usable/pickup/equipment/reserved item behaviors,
world terrain hazards, Fairy rescue side effects, Orb live-count Exit Door
conditions, chests, secret passages, warps, and stairs poison/buff timing
across ALL THREE implementations (`ASM` PyBoy vs `GB_C` PyBoy vs `NATIVE_C`).

All 12 scenarios run with ZERO mid-scenario RNG intervention (uncontrolled RNG
after pre-window floor generation seed) and document every symmetric pre-window
fixture explicitly.

Usage:
    python tools/verify_c_step3_4_5e.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diff_engine as de  # noqa: E402
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402

ASM_ALL_STATES = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 0x0A, 0x0B, 0x0E, 0x18)


def _assert_3way(
    rec: th.CheckRecorder,
    res: de.DiffTraceResult,
    label: str,
    expected_steps: int,
) -> None:
    rec.exact(f"{label}: all 3 impls participated", res.implementations, ("ASM", "GB_C", "NATIVE_C"))
    rec.exact(
        f"{label}: {expected_steps} boundary snapshots per impl",
        tuple(len(res.snapshots[im]) for im in res.implementations),
        (expected_steps, expected_steps, expected_steps),
    )
    rec.equiv(f"{label}: ASM vs GB_C zero normalized divergences", res.first_divergences["ASM_vs_GB_C"], None)
    rec.equiv(f"{label}: GB_C vs NATIVE_C zero divergences", res.first_divergences["GB_C_vs_NATIVE_C"], None)
    rec.equiv(f"{label}: ASM vs NATIVE_C zero normalized divergences", res.first_divergences["ASM_vs_NATIVE_C"], None)


def _find_secret_and_warp_fixtures(layout: th.GameModelLayout) -> tuple[dict, dict]:
    """Locate a real generated secret-passage wall and a real generated warp pair at Q1 L1."""
    # Natural Warp pair at Q1 L1 F3 seed 0x1991
    with th.RomSession(th.C_ROM_PATH, "find_warp_fixture") as sc:
        snap = s32.enter_c_dungeon(sc, layout, quest_type=1, floor=3, seed=0x1991, quest_level=1)
        wa, wb = snap.warp_a_room, snap.warp_b_room
        pos_a = pos_b = None
        for rid, target in ((wa, "a"), (wb, "b")):
            rm = snap.rooms[rid - 1]
            for r in range(8):
                for c in range(10):
                    if rm.tiles[r][c] == 0x20:
                        if target == "a":
                            pos_a = (r, c)
                        else:
                            pos_b = (r, c)
        warp_fix = {"quest_level": 1, "floor": 3, "seed": 0x1991, "wa": wa, "wb": wb, "pos_a": pos_a, "pos_b": pos_b}

    # Natural Secret passage in active room at Q1 L1 F6 seed 0x0105
    secret_fix: dict = {}
    dir_deltas = {0: (1, 0, "up"), 1: (0, -1, "right"), 2: (-1, 0, "down"), 3: (0, 1, "left")}
    with th.RomSession(th.C_ROM_PATH, "find_secret_l1_f6_0105") as sc:
        snap = s32.enter_c_dungeon(sc, layout, quest_type=1, floor=6, seed=0x0105, quest_level=1)
    rm = snap.rooms[snap.active_room - 1]
    for d_idx in range(4):
        sr = rm.secret_cursor_row[d_idx]
        scol = rm.secret_cursor_col[d_idx]
        if sr != 0x80 and scol != 0x80:
            dr, dc, btn = dir_deltas[d_idx]
            pr, pc = sr + dr, scol + dc
            if 1 <= pr <= 6 and 1 <= pc <= 8 and rm.tiles[pr][pc] == 0x09:
                secret_fix = {
                    "seed": 0x0105,
                    "quest_level": 1,
                    "floor": 6,
                    "rid": snap.active_room,
                    "player": (pr, pc),
                    "btn": btn,
                    "cursor": (sr, scol),
                }
                break
    return warp_fix, secret_fix


def scenario_e1_item_menu_nav_cancel_noop_empty(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5E-1: 3-Way Item Menu Navigation, 2x4 Grid, Cancel, Close, No-Op & Empty Lock ===")
    scen_nonempty = de.TraceScenario(
        name="e1_item_menu_nav_cancel_noop",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_inventory=(0x01, 0x19, 0x0F, 0x07, 0x0A, 0, 0, 0),
        actions=(
            "a",      # Open ITEM_MENU ($C125=2, Use)
            "right",  # Drop
            "right",  # Close
            "right",  # Wrap -> Use
            "a",      # Enter ITEM_SLOT ($C125=3, slot 0)
            "down",   # Row 1 col 0 -> slot 4 (Cloak)
            "right",  # Row 1 rest empty -> wraps to slot 4
            "up",     # Row 0 col 0 -> slot 0
            "right",  # Slot 1 (Sword_2, passive no-op on Use)
            "a",      # No-op -> stays in ITEM_SLOT
            "right",  # Slot 2 (Unused_0F, no-op on Use)
            "a",      # No-op -> stays in ITEM_SLOT
            "b",      # Back to ITEM_MENU ($C125=2)
            "left",   # Wrap left -> Close
            "a",      # Close -> EXPLORE
        ),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL_STATES,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    scen_empty = de.TraceScenario(
        name="e1_item_menu_empty_locked_close",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_inventory=(0, 0, 0, 0, 0, 0, 0, 0),
        actions=("a", "left", "right", "a"),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL_STATES,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    with rec.scenario("e1_item_menu_nav_cancel_noop_empty", mandatory=True, min_assertions=13):
        r1 = de.run_differential_trace(scen_nonempty, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, r1, "e1_nonempty", expected_steps=16)
        rec.exact("No-op Sword_2 keeps phase ITEM_SLOT", r1.snapshots["ASM"][10].turn_phase, "ITEM_SLOT")
        rec.exact("No-op Unused_0F keeps phase ITEM_SLOT", r1.snapshots["ASM"][12].turn_phase, "ITEM_SLOT")
        rec.exact("B from ITEM_SLOT returns to ITEM_MENU", r1.snapshots["ASM"][13].turn_phase, "ITEM_MENU")
        rec.exact("Close option returns to EXPLORE", r1.snapshots["ASM"][15].turn_phase, "EXPLORE")

        r2 = de.run_differential_trace(scen_empty, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, r2, "e1_empty", expected_steps=5)
        rec.exact("Empty inventory Close returns to EXPLORE", r2.snapshots["ASM"][4].turn_phase, "EXPLORE")


def scenario_e2_drop_normal_blocked_and_equip(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5E-2: 3-Way Drop Normal/Sword/Shield ($C125=$0E Recalc) & Full-Inv Blocked Drop ===")
    scen_equip = de.TraceScenario(
        name="e2_drop_equip_recalc",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 4, 0x09), (1, 3, 5, 0x09)),
        initial_inventory=(0x01, 0x19, 0x1E, 0, 0, 0, 0, 0),  # Heal, Sword_2 (+2), Shield_3 (+3)
        actions=(
            "a", "right", "a", "right", "a",  # Drop Sword_2 (slot 1) -> POPUP_STAT ($0E)
            "a",                               # Dismiss -> EXPLORE (eff_atk 6->4, hole at slot 1!)
            "right",                           # Step onto open (3,5)
            "a", "right", "a", "right", "a",  # Open menu (compacts Shield_3 to slot 1!), Drop Shield_3 -> POPUP_STAT
            "a",                               # Dismiss -> EXPLORE (eff_def 7->4)
        ),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=400,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    # Full 8-slot inventory standing on an exposed item: A falls through to ITEM_MENU ($36FE->$36B9),
    # and attempting to Drop on that occupied overlay tile is rejected (stays in ITEM_SLOT $C125=3)!
    scen_blocked = de.TraceScenario(
        name="e2_drop_blocked_full_inv_on_overlay",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_player_pos=(1, 3, 4),
        initial_tiles=((1, 3, 4, 0x09), (1, 3, 5, 0x09), (1, 3, 6, 0x09), (1, 3, 7, 0x09), (1, 3, 8, 0x09)),
        initial_overlays=((1, 3, 4, 50, 0x01, 0x09),),  # Exposed Heal under player
        initial_inventory=(0x01, 0x02, 0x03, 0x04, 0x05, 0x08, 0x09, 0x0A),
        actions=(
            "a",        # Full 8-slot inv -> falls through pickup to ITEM_MENU ($C125=2)!
            "right",    # Select Drop
            "a",        # Enter ITEM_SLOT ($C125=3)
            "a",        # Try Drop on occupied cell -> REJECTED, stays in ITEM_SLOT!
            "b", "b",   # Cancel back to EXPLORE
        ),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=400,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    with rec.scenario("e2_drop_equip_and_blocked", mandatory=True, min_assertions=15):
        r1 = de.run_differential_trace(scen_equip, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, r1, "e2_drop_equip", expected_steps=14)
        rec.exact("Drop Sword_2 enters POPUP_STAT and drops eff_attack 6->4",
                  (r1.snapshots["ASM"][5].turn_phase, r1.snapshots["ASM"][0].player["eff_attack"], r1.snapshots["ASM"][5].player["eff_attack"]),
                  ("POPUP_STAT", 6, 4))
        rec.exact("After Sword_2 drop, slot 1 is 0 hole before next menu open",
                  r1.snapshots["ASM"][6].inventory, (0x01, 0, 0x1E, 0, 0, 0, 0, 0))
        rec.exact("Drop Shield_3 drops eff_defense 7->4",
                  (r1.snapshots["ASM"][0].player["eff_defense"], r1.snapshots["ASM"][13].player["eff_defense"]),
                  (7, 4))

        r2 = de.run_differential_trace(scen_blocked, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, r2, "e2_drop_blocked", expected_steps=7)
        rec.exact("Full 8-slot inv standing on exposed item opens ITEM_MENU on A",
                  r2.snapshots["ASM"][1].turn_phase, "ITEM_MENU")
        rec.exact("Drop on occupied overlay tile rejected (stays in ITEM_SLOT)",
                  r2.snapshots["ASM"][4].turn_phase, "ITEM_SLOT")


def scenario_e3_consumables_healb_antidote_defense_orb(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5E-3: 3-Way Heal-B ($0B), Antidote ($02), Defense ($09) & 0-Turn Orb ($07) Scan ===")
    scen = de.TraceScenario(
        name="e3_healb_antidote_defense_orb",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_hp=4,
        initial_poison=5,
        initial_overlays=((1, 2, 2, 50, 0x98, 0x09),),  # Closed chest holding Sword_1 -> Orb scans 0x08
        initial_inventory=(0x0B, 0x02, 0x09, 0x07, 0, 0, 0, 0),
        actions=(
            "a", "a", "a", "a",  # Heal-B ($0B): HP 4->8, dismiss -> poison ticks HP 8->7, psn 5->4
            "a", "a", "a", "a",  # Antidote ($02): psn->0, dismiss -> HP stays 7
            "a", "a", "a", "a",  # Defense ($09): DEF+4 (5t), dismiss -> buff_turns=4
            "a", "a", "a", "a",  # Orb ($07): POPUP_ORB ($18), NOT consumed, dismiss ($451C->$348C) -> buff_turns=3!
        ),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=400,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    with rec.scenario("e3_healb_antidote_defense_orb", mandatory=True, min_assertions=9):
        res = de.run_differential_trace(scen, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, res, "e3_consumables", expected_steps=17)
        rec.exact("Heal-B heals 4->8 then poison ticks to 7",
                  (res.snapshots["ASM"][3].player["hp"], res.snapshots["ASM"][4].player["hp"]), (8, 7))
        rec.exact("Antidote cures poison to 0", res.snapshots["ASM"][8].status["poison_turns"], 0)
        rec.exact("Defense sets active_buff=0x09, eff_def=8, buff_turns=4",
                  (res.snapshots["ASM"][12].status["active_buff"], res.snapshots["ASM"][12].player["eff_defense"], res.snapshots["ASM"][12].status["buff_turns"]),
                  (0x09, 8, 4))
        rec.exact("Orb enters POPUP_ORB ($18) and consumes 1 turn ($451C->$348C, buff_turns 4->3) without consuming Orb",
                  (res.snapshots["ASM"][15].turn_phase, res.snapshots["ASM"][16].status["buff_turns"], res.snapshots["ASM"][16].inventory[0]),
                  ("POPUP_ORB", 3, 0x07))


def scenario_e4_spells_fire_faigaa_change(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5E-4: 3-Way Fire ($03), 2x2 Faigaa ($0E) & Room-Scoped Change ($13) ===")
    scen = de.TraceScenario(
        name="e4_fire_faigaa_change",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 5, 0x09), (1, 4, 5, 0x09), (1, 4, 6, 0x09), (1, 5, 5, 0x09), (1, 5, 6, 0x09)),
        initial_monsters=(
            (0, 3, 1, 3, 5),   # Tarantula (6 HP) at (3,5) -> killed by Fire (12 dmg)
            (1, 6, 1, 4, 5),   # Crab (5 HP) at (4,5) -> moves right to (4,6), still in 2x2 (4,5)..(5,6)!
            (2, 6, 1, 5, 5),   # Crab (5 HP) at (5,5) -> moves right to (5,6), still in 2x2 (4,5)..(5,6)!
            (3, 6, 1, 1, 1),   # Crab in room 1 -> transformed by Change
            (4, 6, 2, 2, 2),   # Crab in room 2 -> untouched by Change!
        ),
        initial_inventory=(0x03, 0x0E, 0x13, 0, 0, 0, 0, 0),
        actions=(
            "a", "a", "a", "right", "a",          # Fire ($03) at (3,5) -> kills slot 0
            "a", "a", "a", "right", "down", "a",  # Faigaa ($0E) 2x2 at (4,5)..(5,6) -> kills slots 1 & 2!
            "a", "a", "a",                        # Change ($13) -> transforms slot 3 in room 1, leaves slot 4 in room 2!
        ),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=500,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    with rec.scenario("e4_fire_faigaa_change", mandatory=True, min_assertions=8):
        res = de.run_differential_trace(scen, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, res, "e4_spells", expected_steps=15)
        slots_after_fire = {m["slot"] for m in res.snapshots["ASM"][5].monsters}
        rec.exact("Fire ($03) killed slot 0 Tarantula", 0 not in slots_after_fire, True)
        slots_after_faigaa = {m["slot"] for m in res.snapshots["ASM"][11].monsters}
        rec.exact("Faigaa ($0E) 2x2 killed both slot 1 and slot 2", (1 not in slots_after_faigaa and 2 not in slots_after_faigaa), True)
        final_mons = {m["slot"]: m["class_id"] for m in res.snapshots["ASM"][14].monsters}
        rec.invariant("Change ($13) transformed room 1 monster (slot 3 != 6) and left room 2 Crab (slot 4 == 6)",
                      final_mons.get(3) != 6 and final_mons.get(4) == 6, f"final_mons={final_mons}")


def scenario_e5_stairs_and_boulder_bevels(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5E-5: 3-Way Stairs ($04) + max_floor Guard & Boulder ($05) Hole/Bevel/Block ===")
    scen_use = de.TraceScenario(
        name="e5_stairs_and_boulder",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 5, 0x09), (1, 3, 6, 0x0E), (1, 4, 6, 0x1E), (1, 2, 4, 0x09)),
        initial_inventory=(0x04, 0x05, 0x05, 0, 0, 0, 0, 0),
        actions=(
            "a", "a", "a", "a",                     # Stairs ($04) -> ADJ_ITEM (faces down/first $09) -> carves $10!
            "a", "a", "a", "right", "right", "a",   # Boulder ($05) on (3,6) 0x0E above 0x1E -> (0x09, 0x0E)!
            "a", "a", "a", "up", "a",               # Boulder ($05) on (2,4) 0x09 -> 0x1C Boulder!
        ),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=400,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    # Boundary: floor == max_floor (Q1 L1 has max_floor=8!) -> Stairs ($04) confirm is rejected!
    scen_max = de.TraceScenario(
        name="e5_stairs_max_floor_boundary",
        quest_type=1,
        quest_level=1,
        floor=8,
        seed=0x07BA,
        initial_clear_monsters=True,
        initial_inventory=(0x04, 0, 0, 0, 0, 0, 0, 0),
        actions=("a", "a", "a", "a", "b"),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL_STATES,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    with rec.scenario("e5_stairs_and_boulder", mandatory=True, min_assertions=13):
        r1 = de.run_differential_trace(scen_use, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, r1, "e5_use", expected_steps=16)
        tiles_fin = r1.snapshots["ASM"][-1].active_room_tiles
        rec.exact("Boulder filled 0x0E->0x09 and updated row+1 bevel 0x1E->0x0E",
                  (tiles_fin[3][6], tiles_fin[4][6]), (0x09, 0x0E))
        rec.exact("Boulder placed 0x1C on plain 0x09 floor", tiles_fin[2][4], 0x1C)

        r2 = de.run_differential_trace(scen_max, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, r2, "e5_max_floor", expected_steps=6)
        rec.exact("Stairs ($04) on max_floor rejected (stays ADJ_ITEM on A, item kept)",
                  (r2.snapshots["ASM"][4].turn_phase, r2.snapshots["ASM"][5].inventory[0]),
                  ("ADJ_ITEM", 0x04))


def scenario_e6_flight_hazards_and_rejections(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5E-6: 3-Way Flight ($0C) Landing on Safe/Crumble/Hole/Lava & Monster Rejection ===")
    # 6a: Monster rejection + safe landing + Crumble ($1F->$0F) landing (non-adjacent to Crab -> 0 combat RNG!)
    scen_safe = de.TraceScenario(
        name="e6_flight_monster_reject_and_crumble",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_monsters=((0, 6, 1, 3, 5),),  # Monster at (3,5) -> Flight rejects A!
        initial_tiles=((1, 3, 6, 0x09), (1, 3, 7, 0x1F)),  # Crumble at (3,7) -> Flight lands & turns into 0x0F!
        initial_inventory=(0x0C, 0, 0, 0, 0, 0, 0, 0),
        actions=("a", "a", "a", "right", "a", "right", "right", "a"),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=400,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    # 6b: Flight onto Lava ($19) -> instant Game Over (hp=0)
    scen_lava = de.TraceScenario(
        name="e6_flight_lava_death",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 5, 0x19),),
        initial_inventory=(0x0C, 0, 0, 0, 0, 0, 0, 0),
        actions=("a", "a", "a", "right", "a"),
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=400,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    # 6c: Flight onto Hole ($0E) -> 4 HP fall damage + floor 2!
    scen_hole = de.TraceScenario(
        name="e6_flight_hole_fall",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 5, 0x0E),),
        initial_inventory=(0x0C, 0, 0, 0, 0, 0, 0, 0),
        actions=("a", "a", "a", "right", "a"),
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=600,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    with rec.scenario("e6_flight_hazards_and_rejections", mandatory=True, min_assertions=15):
        rs = de.run_differential_trace(scen_safe, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, rs, "e6_flight_crumble", expected_steps=9)
        rec.exact("Flight onto monster stays in AIM_CURSOR", rs.snapshots["ASM"][5].turn_phase, "AIM_CURSOR")
        rec.exact("Flight onto $1F crumbles tile to $0F", rs.snapshots["ASM"][8].active_room_tiles[3][7], 0x0F)

        rl = de.run_differential_trace(scen_lava, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, rl, "e6_flight_lava", expected_steps=6)
        rec.exact("Flight onto Lava -> GAME_OVER hp=0 on all 3 impls",
                  (rl.snapshots["ASM"][5].turn_phase, rl.snapshots["ASM"][5].player["hp"]), ("GAME_OVER", 0))

        # For Hole descent, floor 2 layout depends on VBlank RNG in ASM vs C, so verify exact HP & floor 2!
        rh = de.run_differential_trace(scen_hole, layout=layout, capture_on_divergence=False, suite_name="step3_4_5e")
        rec.exact("Flight onto Hole -> floor 2 and HP 10->6 on all 3 impls",
                  tuple((rh.snapshots[im][5].quest["floor"], rh.snapshots[im][5].player["hp"]) for im in rh.implementations),
                  ((2, 6), (2, 6), (2, 6)))
        rec.equiv("Flight onto Hole GB_C vs NATIVE_C exact parity", rh.first_divergences["GB_C_vs_NATIVE_C"], None)


def scenario_e7_crumble_collapse_hole_1e_and_cracks(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5E-7: 3-Way Crumble Collapse ($1F->$0F->$0E), Stay-Fall, Hole $1E & Cracks $1D/$23 ===")
    scen_stepoff = de.TraceScenario(
        name="e7_crumble_stepoff_and_cracks",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 5, 0x1F), (1, 3, 6, 0x1D), (1, 3, 7, 0x23)),
        actions=("right", "right", "right"),  # step onto $1F->$0F, step onto $1D (collapses $0F->$0E!), step onto $23!
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=400,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    scen_stay = de.TraceScenario(
        name="e7_crumble_stay_fall",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 5, 0x1F),),
        actions=("right", "b"),  # step onto $1F->$0F, wait B -> collapses under feet -> falls to floor 2 (HP 10->6)!
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=600,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    scen_1e = de.TraceScenario(
        name="e7_hole_1e_fall",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 5, 0x1E),),
        actions=("right",),
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=600,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    with rec.scenario("e7_crumble_collapse_hole_1e_and_cracks", mandatory=True, min_assertions=11):
        r1 = de.run_differential_trace(scen_stepoff, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, r1, "e7_stepoff_cracks", expected_steps=4)
        rec.exact("Stepping off $0F collapses it to $0E", r1.snapshots["ASM"][2].active_room_tiles[3][5], 0x0E)
        rec.exact("Cracks $1D and $23 walked directly to col 7 with HP=10",
                  (r1.snapshots["ASM"][3].player["col"], r1.snapshots["ASM"][3].player["hp"]), (7, 10))

        r2 = de.run_differential_trace(scen_stay, layout=layout, capture_on_divergence=False, suite_name="step3_4_5e")
        rec.exact("Waiting on $0F collapses under feet -> floor 2, HP 10->6 on all 3 impls",
                  tuple((r2.snapshots[im][2].quest["floor"], r2.snapshots[im][2].player["hp"]) for im in r2.implementations),
                  ((2, 6), (2, 6), (2, 6)))
        rec.equiv("Stay-on-$0F GB_C vs NATIVE_C exact parity", r2.first_divergences["GB_C_vs_NATIVE_C"], None)

        r3 = de.run_differential_trace(scen_1e, layout=layout, capture_on_divergence=False, suite_name="step3_4_5e")
        rec.exact("Stepping onto $1E continuation hole -> floor 2, HP 10->6 on all 3 impls",
                  tuple((r3.snapshots[im][1].quest["floor"], r3.snapshots[im][1].player["hp"]) for im in r3.implementations),
                  ((2, 6), (2, 6), (2, 6)))
        rec.equiv("Hole $1E GB_C vs NATIVE_C exact parity", r3.first_divergences["GB_C_vs_NATIVE_C"], None)


def scenario_e8_fairy_rescue_full_side_effects(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5E-8: 3-Way Fairy Rescue ($14 Key -> $22 Cage) Full Side Effects ===")
    scen = de.TraceScenario(
        name="e8_fairy_rescue_full_side_effects",
        quest_type=4,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_monsters=(
            (0, 6, 1, 1, 1),  # Room 1 Crab -> MUST be cleared by Fairy Rescue!
            (1, 6, 2, 1, 1),  # Room 2 Crab -> MUST remain untouched!
        ),
        initial_tiles=((1, 3, 5, 0x22),),
        initial_fairy_under=0x10,  # Hidden stairs restored under cage!
        initial_dark_all_room=1,
        initial_poison=5,
        initial_inventory=(0x14, 0, 0, 0, 0, 0, 0, 0),
        actions=("a", "a", "a", "a"),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=1500,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    with rec.scenario("e8_fairy_rescue_full_side_effects", mandatory=True, min_assertions=10):
        res = de.run_differential_trace(scen, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, res, "e8_fairy_rescue", expected_steps=5)
        fin = res.snapshots["ASM"][4]
        rec.exact("Hidden stairs $10 restored at cage (3,5)", fin.active_room_tiles[3][5], 0x10)
        rec.exact("Poison cured (5 -> 0)", fin.status["poison_turns"], 0)
        rec.exact("Active-room monster cleared, room 2 monster untouched",
                  [(m["slot"], m["room_id"]) for m in fin.monsters], [(1, 2)])
        rec.exact("Fairy quest_progress == 1 and quest_complete == 1",
                  (fin.quest["quest_progress"], fin.quest["quest_complete"]), (1, 1))
        rec.exact("Dark octagon revealed around cage (3,5) with corner (0,0) still dark",
                  (fin.active_room_dark_rows[3] & (1 << 5), fin.active_room_dark_rows[0] & 1), (0, 1))


def scenario_e9_orb_live_count_exit_door_relock(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5E-9: 3-Way Orb Quest Live-Count Exit Door Lock / Drop / Re-Pickup Parity ===")
    scen = de.TraceScenario(
        name="e9_orb_exit_door_relock",
        quest_type=3,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 4, 0x11), (1, 3, 5, 0x09)),
        initial_quest_flags=(1, 2, 2),  # quest_complete=1, progress=2, target=2
        initial_inventory=(0x07, 0x07, 0, 0, 0, 0, 0, 0),
        actions=(
            "right",                # Step off Exit Door to (3,5)
            "a", "right", "a", "a", # Drop 1 Orb -> quest_progress drops 2 -> 1!
            "left",                 # Step back onto Exit Door (3,4)
            "a",                    # Exit Door RE-LOCKED -> opens ITEM_MENU ($C125=2)!
            "b",                    # Close menu -> EXPLORE
            "right",                # Step back onto dropped Orb
            "a", "a",               # Pick up Orb (POPUP_ITEM -> EXPLORE, progress 1 -> 2!)
            "left",                 # Step back onto Exit Door (3,4)
        ),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=400,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    with rec.scenario("e9_orb_exit_door_relock", mandatory=True, min_assertions=9):
        res = de.run_differential_trace(scen, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, res, "e9_orb_relock", expected_steps=13)
        rec.exact("Dropping Orb lowers quest_progress 2->1 while quest_complete stays 1",
                  (res.snapshots["ASM"][5].quest["quest_complete"], res.snapshots["ASM"][5].quest["quest_progress"]),
                  (1, 1))
        rec.exact("Pressing A on Exit Door with progress < target opens ITEM_MENU (re-locked!) on all 3 impls",
                  tuple(res.snapshots[im][7].turn_phase for im in res.implementations),
                  ("ITEM_MENU", "ITEM_MENU", "ITEM_MENU"))
        rec.exact("Re-picking up Orb restores quest_progress to 2",
                  res.snapshots["ASM"][11].quest["quest_progress"], 2)
        rec.exact("Final player back on unlocked Exit Door ready to clear",
                  (res.snapshots["ASM"][12].player["row"], res.snapshots["ASM"][12].player["col"]), (3, 4))


def scenario_e10_chest_and_pickups_luck_hpup_sword_gold(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5E-10: 3-Way Chest 2-Step Open + Luck ($06), HP-Up ($12), Sword ($18) & Gold-A ($10) Pickups ===")
    scen = de.TraceScenario(
        name="e10_chest_and_pickups",
        quest_type=2,  # Gold quest so Gold-A increments quest_progress!
        quest_level=1,
        floor=1,       # Floor 1: Gold-A bound = (1>>1)+1 = 1 -> deterministic +1 gold (0 RNG intervention!)
        seed=0x1991,
        initial_clear_monsters=True,
        initial_player_pos=(1, 3, 4),
        initial_tiles=((1, 3, 4, 0x09), (1, 3, 5, 0x09), (1, 3, 6, 0x09), (1, 3, 7, 0x09), (1, 3, 8, 0x09)),
        initial_overlays=(
            (1, 3, 5, 50, 0x80 | 0x06, 0x09),  # Closed chest holding Luck ($06)
            (1, 3, 6, 51, 0x12, 0x09),         # Exposed HP-Up ($12)
            (1, 3, 7, 52, 0x18, 0x09),         # Exposed Sword_1 ($18)
            (1, 3, 8, 53, 0x10, 0x09),         # Exposed Gold-A ($10)
        ),
        initial_inventory=(0x01, 0, 0, 0, 0, 0, 0, 0),
        actions=(
            "right", "a",           # Bump closed chest (TARGET_ADJ) -> A opens chest (exposes Luck)
            "right",                # Walk onto Luck
            "a", "a", "a",          # Pickup Luck: POPUP_ITEM -> POPUP_STAT (lucky 4->5) -> EXPLORE
            "right",                # Walk onto HP-Up
            "a", "a", "a",          # Pickup HP-Up: POPUP_ITEM -> POPUP_STAT (hp 10/10->11/11) -> EXPLORE
            "right",                # Walk onto Sword_1
            "a", "a", "a",          # Pickup Sword_1: POPUP_ITEM -> POPUP_STAT (eff_atk 4->5) -> EXPLORE
            "right",                # Walk onto Gold-A
            "a", "a",               # Pickup Gold-A: POPUP_GOLD (gold 0->1) -> EXPLORE
        ),
        compare_inventory_with_asm=True,
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=400,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    with rec.scenario("e10_chest_and_pickups", mandatory=True, min_assertions=10):
        res = de.run_differential_trace(scen, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, res, "e10_chest_pickups", expected_steps=18)
        fin = res.snapshots["ASM"][-1]
        rec.exact("Luck ($06) raised lucky 4->5 without keeping slot", (fin.player["lucky"], 0x06 in fin.inventory), (5, False))
        rec.exact("HP-Up ($12) raised hp/max_hp 10/10->11/11 without keeping slot", (fin.player["hp"], fin.player["max_hp"]), (11, 11))
        rec.exact("Sword_1 ($18) raised eff_attack 4->5 and kept in inventory[1]", (fin.player["eff_attack"], fin.inventory[1]), (5, 0x18))
        rec.exact("Gold-A ($10) entered POPUP_GOLD and raised quest_progress 0->1",
                  (res.snapshots["ASM"][16].turn_phase, fin.quest["quest_progress"]), ("POPUP_GOLD", 1))
        rec.exact("Zero mid-scenario RNG interventions", len(res.rng_interventions["ASM"]), 1)


def scenario_e11_secret_passage_and_warps(
    layout: th.GameModelLayout, warp_fix: dict, secret_fix: dict, rec: th.CheckRecorder
) -> None:
    print("\n=== 3.4.5E-11: 3-Way Secret Passage Carve/Traverse & Warp Blocked-by-Monster vs Clear ===")
    with rec.scenario("e11_secret_passage_and_warps", mandatory=True, min_assertions=19):
        rec.require_fixture(bool(secret_fix), "secret_passage_fixture", "no natural secret passage found")
        rec.require_fixture(
            warp_fix.get("pos_a") is not None and warp_fix.get("pos_b") is not None,
            "warp_pair_fixture",
            f"warp pair missing: {warp_fix}",
        )

        # 11a: Secret passage carve & walk onto carved tile
        # Note: clear unrelated background chest at (2,2) so Floor-6 item_pool depletion
        # differences from Floor-1 boot don't mask the secret-passage tile comparison.
        scen_sec = de.TraceScenario(
            name="e11_secret_passage_carve",
            quest_type=1,
            quest_level=secret_fix["quest_level"],
            floor=secret_fix["floor"],
            seed=secret_fix["seed"],
            initial_clear_monsters=True,
            initial_tiles=((secret_fix["rid"], 2, 2, 0x09),),
            initial_player_pos=(secret_fix["rid"], secret_fix["player"][0], secret_fix["player"][1]),
            actions=(secret_fix["btn"], secret_fix["btn"]),  # Bump to carve, then walk onto carved tile!
            asm_acceptable_states=ASM_ALL_STATES,
            asm_max_wait=400,
            repro_cmd="python tools/verify_c_step3_4_5e.py",
        )
        rs = de.run_differential_trace(scen_sec, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, rs, "e11_secret_carve", expected_steps=3)
        cr, cc = secret_fix["cursor"]
        rec.invariant("Secret passage carved wall into walkable corridor tile",
                      rs.snapshots["ASM"][1].active_room_tiles[cr][cc] != rs.snapshots["ASM"][0].active_room_tiles[cr][cc],
                      f"tile {rs.snapshots['ASM'][0].active_room_tiles[cr][cc]} -> {rs.snapshots['ASM'][1].active_room_tiles[cr][cc]}")
        rec.exact("Player walked onto newly carved secret corridor cell",
                  (rs.snapshots["ASM"][2].player["row"], rs.snapshots["ASM"][2].player["col"]), (cr, cc))

        # 11b: Warp blocked by monster at destination warp tile (runs monster turn with mercy=1, no teleport!)
        wa, wb = warp_fix["wa"], warp_fix["wb"]
        pa, pb = warp_fix["pos_a"], warp_fix["pos_b"]
        scen_wblk = de.TraceScenario(
            name="e11_warp_blocked_by_monster",
            quest_type=1,
            quest_level=warp_fix["quest_level"],
            floor=warp_fix["floor"],
            seed=warp_fix["seed"],
            initial_clear_monsters=True,
            initial_monsters=(
                (0, 2, wb, pb[0], pb[1]),  # Monster occupying destination warp tile in wb!
                (1, 2, wa, 1, 1),          # Monster in wa
            ),
            initial_player_pos=(wa, pa[0], pa[1]),
            actions=("a",),
            asm_acceptable_states=ASM_ALL_STATES,
            asm_max_wait=400,
            repro_cmd="python tools/verify_c_step3_4_5e.py",
        )
        rwb = de.run_differential_trace(scen_wblk, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, rwb, "e11_warp_blocked", expected_steps=2)
        rec.exact("Blocked warp keeps player in wa with room_entry_mercy=1",
                  (rwb.snapshots["ASM"][1].player["active_room"], rwb.snapshots["ASM"][1].status["room_entry_mercy"]),
                  (wa, 1))

        # 11c: Unblocked warp teleports to wb with room_entry_mercy=1, next B Wait clears mercy=0
        # Note: clear unrelated background chest at (wb,2,7) so Floor-3 item_pool depletion
        # differences from Floor-1 boot don't mask the warp destination comparison.
        scen_wok = de.TraceScenario(
            name="e11_warp_clear_and_mercy",
            quest_type=1,
            quest_level=warp_fix["quest_level"],
            floor=warp_fix["floor"],
            seed=warp_fix["seed"],
            initial_clear_monsters=True,
            initial_tiles=((wb, 2, 7, 0x09),),
            initial_player_pos=(wa, pa[0], pa[1]),
            actions=("a", "b"),
            asm_acceptable_states=ASM_ALL_STATES,
            asm_max_wait=400,
            repro_cmd="python tools/verify_c_step3_4_5e.py",
        )
        rwo = de.run_differential_trace(scen_wok, layout=layout, suite_name="step3_4_5e")
        _assert_3way(rec, rwo, "e11_warp_clear", expected_steps=3)
        rec.exact("Unblocked warp teleports to wb at pb with mercy=1, then B clears mercy=0",
                  (rwo.snapshots["ASM"][1].player["active_room"], rwo.snapshots["ASM"][1].player["row"], rwo.snapshots["ASM"][1].player["col"],
                   rwo.snapshots["ASM"][1].status["room_entry_mercy"], rwo.snapshots["ASM"][2].status["room_entry_mercy"]),
                  (wb, pb[0], pb[1], 1, 0))


def scenario_e12_stairs_poison_without_buff_tick(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5E-12: 3-Way Stairs Descent Poison Tick WITHOUT Buff Tick (3.4.5C Overlap) ===")
    scen = de.TraceScenario(
        name="e12_stairs_poison_no_buff_tick",
        quest_type=1,
        quest_level=1,
        floor=1,
        seed=0x1991,
        initial_clear_monsters=True,
        initial_tiles=((1, 3, 4, 0x10),),  # Stairs under player
        initial_hp=10,
        initial_poison=5,
        initial_buff=(0x08, 6, 4),         # Attack buff, 6 turns remaining
        actions=("a",),
        asm_acceptable_states=ASM_ALL_STATES,
        asm_max_wait=500,
        repro_cmd="python tools/verify_c_step3_4_5e.py",
    )
    with rec.scenario("e12_stairs_poison_no_buff_tick", mandatory=True, min_assertions=5):
        # Floor 2 layout differs due to ASM VBlank RNG ticks; verify exact floor, hp, poison_turns, buff_turns across all 3 impls!
        res = de.run_differential_trace(scen, layout=layout, capture_on_divergence=False, suite_name="step3_4_5e")
        rec.exact("all 3 impls participated", res.implementations, ("ASM", "GB_C", "NATIVE_C"))
        rec.exact("descended to floor 2 on all 3 impls",
                  tuple(res.snapshots[im][1].quest["floor"] for im in res.implementations), (2, 2, 2))
        rec.exact("poison ticked HP 10->9 and poison_turns 5->4 on all 3 impls",
                  tuple((res.snapshots[im][1].player["hp"], res.snapshots[im][1].status["poison_turns"]) for im in res.implementations),
                  ((9, 4), (9, 4), (9, 4)))
        rec.exact("active_buff=0x08 and buff_turns=6 UNCHANGED on stairs descent on all 3 impls",
                  tuple((res.snapshots[im][1].status["active_buff"], res.snapshots[im][1].status["buff_turns"]) for im in res.implementations),
                  ((0x08, 6), (0x08, 6), (0x08, 6)))
        rec.equiv("GB_C vs NATIVE_C exact parity across stairs descent", res.first_divergences["GB_C_vs_NATIVE_C"], None)


def main() -> int:
    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder("step3_4_5e_items_world")
    warp_fix, secret_fix = _find_secret_and_warp_fixtures(layout)

    scenario_e1_item_menu_nav_cancel_noop_empty(layout, rec)
    scenario_e2_drop_normal_blocked_and_equip(layout, rec)
    scenario_e3_consumables_healb_antidote_defense_orb(layout, rec)
    scenario_e4_spells_fire_faigaa_change(layout, rec)
    scenario_e5_stairs_and_boulder_bevels(layout, rec)
    scenario_e6_flight_hazards_and_rejections(layout, rec)
    scenario_e7_crumble_collapse_hole_1e_and_cracks(layout, rec)
    scenario_e8_fairy_rescue_full_side_effects(layout, rec)
    scenario_e9_orb_live_count_exit_door_relock(layout, rec)
    scenario_e10_chest_and_pickups_luck_hpup_sword_gold(layout, rec)
    scenario_e11_secret_passage_and_warps(layout, warp_fix, secret_fix, rec)
    scenario_e12_stairs_poison_without_buff_tick(layout, rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
