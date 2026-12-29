#!/usr/bin/env python3
"""Emulator Integration & Differential Verification for Step 3.4:
Monsters, Combat, Items & Cartridge SRAM.

Exercises the compiled GBDK ROM (`c_src/cave_noire_c.gb`) and untouched ASM oracle
(`src/game.gb`) across:
  1. [EQUIV]     Starting tree-blessing inventory ($6750 pool) parity across seeds
  2. [EQUIV]     Floor monster spawning byte-for-byte parity (slot, class_id,
                 room_id, row, col, hp) across all 4 quests (Monster, Gold, Orb, Fairy)
  3. [EQUIV]     Live melee combat: 2-step target select -> confirm A damage parity
                 vs. untouched ASM oracle with matched RNG seed
  4. [EXACT/SMK] C emulator integration: inventory menu (B), Heal ($01), Attack
                 buff ($08) + countdown, Cloak ($0A), Fire ($03) aim-cursor kill,
                 Lamplit ($0D) dark reveal, Change ($13) room transform, and
                 non-blank rendering
  5. [EXACT/REP] MBC5 cartridge SRAM ($A000-$A1FF) persistence: blank init,
                 Config avatar/name save, Quest clear level unlock + clear counter,
                 and full reboot reload verification

On any failure, automatically writes a replayable failure bundle under
`scratch/test_failures/step3_4_combat_items_sram/`.

Usage:
    python tools/verify_c_step3_4.py [--seed 0x1991] [--out scratch/c_step3_4_screens]
"""

from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402
import verify_c_step3_3 as s33  # noqa: E402

DEFAULT_OUT = th.REPO_ROOT / "scratch" / "c_step3_4_screens"

# Item IDs matching c_src/game_model.h
ITEM_HEAL    = 0x01
ITEM_FIRE    = 0x03
ITEM_ATTACK  = 0x08
ITEM_CLOAK   = 0x0A
ITEM_LAMPLIT = 0x0D
ITEM_CHANGE  = 0x13

SUBSTATE_EXPLORE    = 0
SUBSTATE_TARGET_ADJ = 1
SUBSTATE_ITEM_MENU  = 2
SUBSTATE_AIM_CURSOR = 3
SUBSTATE_ADJ_ITEM   = 4
SUBSTATE_ITEM_SLOT  = 5
SUBSTATE_POPUP      = 6

TARGET_MONSTER = 1

EV_TARGET_SELECTED = 13
EV_PLAYER_ATTACKED = 14
EV_MONSTER_KILLED  = 15
EV_QUEST_CLEARED   = 10


def read_sram_bytes(session: th.RomSession, count: int = 512) -> bytes:
    """Read MBC5 cartridge RAM ($A000..) via RomSession's logged MBC5 SRAM helper."""
    return session.read_sram(count=count)


def write_sram_bytes(session: th.RomSession, data: bytes) -> None:
    """Populate MBC5 cartridge RAM ($A000..) via RomSession's logged MBC5 SRAM helper."""
    session.write_sram(data)


def scenario_1_starting_inventory_equiv(
    layout: th.GameModelLayout, seed: int, rec: th.CheckRecorder, repro_cmd: str
) -> None:
    print("\n=== Scenario 1: Starting Tree-Blessing Inventory Parity (ASM vs C) ===")
    lcg_seed = s32.canonical_lcg_seed(seed)

    with rec.scenario("s1_starting_inventory_equiv", mandatory=True, min_assertions=4):
        for quest_type, label in ((1, "Monster L1"), (4, "Fairy L1")):
            with th.RomSession(th.ASM_ROM_PATH, f"ASM_inv_q{quest_type}") as asm, th.RomSession(
                th.C_ROM_PATH, f"C_inv_q{quest_type}"
            ) as c:
                rec.set_repro_context(sessions=(asm, c), seed=lcg_seed, repro_cmd=repro_cmd)

                th.boot_asm_to_guild(asm)
                asm.tap("a", 6, 40)
                asm.replay(s32.QUEST_MAP_STEPS[quest_type])
                asm.replay([("a", 6, 25), ("a", 6, 35), ("a", 6, 45)])  # CharSheet
                # ASM ticks its main-loop RNG twice during the 5-frame screen fade after A
                # before Bank1_5E88 calls Call_001_5f2c_RollStartingInventory on frame 6.
                # Seed via logged RomSession ops at frame 4 so ASM enters $5F2C with exact lcg_seed.
                asm.button_press("a")
                asm.tick(4)
                th.seed_asm_rng(asm, lcg_seed, reason="pre-roll alignment before Bank1_5E88 frame 6")
                asm.tick(2)
                asm.button_release("a")
                asm.tick(260)

                th.boot_c_to_guild(c, layout)
                c.tap("a", 6, 25)
                c.replay(s32.QUEST_MAP_STEPS[quest_type])
                c.replay([("a", 6, 20), ("a", 6, 25), ("a", 6, 25)])  # CharSheet
                th.seed_c_rng(c, layout, lcg_seed, reason="pre-roll alignment before menu_roll_starting_inventory")
                c.replay([("a", 6, 25), ("wait", 240)])

                a_snap = th.extract_asm_menu_state(asm)
                c_snap = th.extract_c_menu_state(c, layout)

                rec.equiv(
                    f"{label} starting 4 slots match ASM ($6750 pool)",
                    c_snap.inventory,
                    a_snap.inventory,
                    f"inv={[hex(x) for x in c_snap.inventory]}",
                )
                a_pool = tuple(asm.read_u8(0xC190 + i) for i in range(32))
                c_pool = tuple(c.read_u8(layout.addr("dungeon.item_pool") + i) for i in range(32))
                rec.equiv(
                    f"{label} remaining 32-byte item_pool matches ASM",
                    c_pool,
                    a_pool,
                    f"remaining_sum={sum(c_pool)}",
                )
                rec.clear_repro_context()


def scenario_2_monster_spawn_equiv(
    layout: th.GameModelLayout, seed: int, rec: th.CheckRecorder, repro_cmd: str
) -> None:
    print("\n=== Scenario 2: Floor Monster Spawning Equivalence (ASM vs C, All 4 Quests) ===")
    cases = (
        ("Q1_Monster_L1_F2", 1, 1, 2, s32.canonical_lcg_seed(seed ^ 0x0101)),
        ("Q2_Gold_L2_F2",    2, 2, 2, s32.canonical_lcg_seed(seed ^ 0x0202)),
        ("Q3_Orb_L3_F2",     3, 3, 2, s32.canonical_lcg_seed(seed ^ 0x0303)),
        ("Q4_Fairy_L4_F2",   4, 4, 2, s32.canonical_lcg_seed(seed ^ 0x0404)),
    )

    with rec.scenario("s2_monster_spawn_equiv", mandatory=True, min_assertions=8):
        for cname, qtype, qlvl, floor, lcg_seed in cases:
            with th.RomSession(th.ASM_ROM_PATH, f"ASM_{cname}") as asm, th.RomSession(
                th.C_ROM_PATH, f"C_{cname}"
            ) as c:
                rec.set_repro_context(sessions=(asm, c), seed=lcg_seed, repro_cmd=repro_cmd)

                s32.enter_asm_dungeon(asm, quest_type=qtype, floor=floor, seed=lcg_seed, quest_level=qlvl)
                th.wait_asm_ready(asm, acceptable_states=(1,), max_frames=120, label=f"{cname}_asm_idle")
                s32.enter_c_dungeon(c, layout, quest_type=qtype, floor=floor, seed=lcg_seed, quest_level=qlvl)

                a_mons = th.extract_asm_monsters(asm)
                c_mons = th.extract_c_monsters(c, layout)

                a_sig = tuple((m.slot, m.class_id, m.room_id, m.row, m.col, m.hp) for m in a_mons)
                c_sig = tuple((m.slot, m.class_id, m.room_id, m.row, m.col, m.hp) for m in c_mons)

                rec.invariant(
                    f"{cname} spawns non-empty floor monster set",
                    len(c_mons) > 0,
                    f"count={len(c_mons)}",
                )
                rec.equiv(
                    f"{cname} monster array (slot, class, room, r, c, hp) matches ASM",
                    c_sig,
                    a_sig,
                    f"count={len(c_sig)}",
                )
                rec.clear_repro_context()


def scenario_3_live_melee_combat_equiv(
    layout: th.GameModelLayout, seed: int, out_dir: Path, rec: th.CheckRecorder, repro_cmd: str
) -> None:
    print("\n=== Scenario 3: Live Approach (Auto-Target Lock-On) & Melee Damage Formula ===")
    # Deterministic seed 0x0105 on Q1 L1 F1 spawns Tarantulas at (3,3) and (3,5) with player at (6,4).
    # No mid-scenario WRAM teleportation is permitted.
    lcg_seed = 0x0105
    _ = seed

    with rec.scenario("s3_live_melee_combat_equiv", mandatory=True, min_assertions=7):
        with th.RomSession(th.ASM_ROM_PATH, "ASM_combat") as asm, th.RomSession(
            th.C_ROM_PATH, "C_combat"
        ) as c:
            rec.set_repro_context(sessions=(asm, c), seed=lcg_seed, repro_cmd=repro_cmd)

            s32.enter_asm_dungeon(asm, quest_type=1, floor=1, seed=lcg_seed, quest_level=1)
            th.wait_asm_ready(asm, acceptable_states=(1,), max_frames=120, label="s3_init_idle")
            c0 = s32.enter_c_dungeon(c, layout, quest_type=1, floor=1, seed=lcg_seed, quest_level=1)

            c_mons0 = th.extract_c_monsters(c, layout)
            a_mons0 = th.extract_asm_monsters(asm)
            rec.equiv(
                "Step 0 active-room monster spawns match ASM before approach",
                tuple((m.slot, m.class_id, m.row, m.col, m.hp) for m in c_mons0 if m.room_id == c0.active_room),
                tuple((m.slot, m.class_id, m.row, m.col, m.hp) for m in a_mons0 if m.room_id == c0.active_room),
            )

            # Step 1 ("up"): player (6,4)->(5,4); both ASM & C remain in EXPLORE and advance both Tarantulas identically.
            a_st1 = th.tap_asm(asm, "up", acceptable_states=(1, 7), label="s3_step1_up")
            _, c_sub1 = th.tap_c(c, layout, "up", acceptable_substates=(0, 1), label="s3_step1_up")
            a1 = th.extract_asm_dungeon_state(asm)
            c1 = th.extract_c_dungeon_state(c, layout)
            a_m1 = tuple((m.slot, m.class_id, m.row, m.col, m.hp) for m in th.extract_asm_monsters(asm) if m.room_id == a1.active_room)
            c_m1 = tuple((m.slot, m.class_id, m.row, m.col, m.hp) for m in th.extract_c_monsters(c, layout) if m.room_id == c1.active_room)
            rec.equiv(
                "Step 1 ('up') parity (phase, pos, hp, active monsters)",
                (c_sub1, c1.player_row, c1.player_col, c1.hp, c_m1),
                (0 if a_st1 == 1 else a_st1, a1.player_row, a1.player_col, a1.hp, a_m1),
            )

            # Step 2 ("up"): player (5,4)->(4,4) adjacent to slot 0 Tarantula at (3,4).
            # Both ASM ($C125=7) and C (SUBSTATE_TARGET_ADJ, auto_target_pending=1) MUST enter
            # auto-target lock-on WITHOUT running the monster turn (hp=10, slot 1 held at (3,6))!
            a_st2 = th.tap_asm(asm, "up", acceptable_states=(7,), label="s3_step2_up")
            _, c_sub2 = th.tap_c(c, layout, "up", acceptable_substates=(SUBSTATE_TARGET_ADJ,), label="s3_step2_up")
            a2 = th.extract_asm_dungeon_state(asm)
            c2 = th.extract_c_dungeon_state(c, layout)
            a_m2 = tuple((m.slot, m.class_id, m.row, m.col, m.hp) for m in th.extract_asm_monsters(asm) if m.room_id == a2.active_room)
            c_m2 = tuple((m.slot, m.class_id, m.row, m.col, m.hp) for m in th.extract_c_monsters(c, layout) if m.room_id == c2.active_room)

            rec.equiv(
                "Step 2 ('up') seed 0x0105 auto-target lock-on parity (TARGET_ADJ, pos=(4,4), hp=10, monsters held)",
                ("TARGET_ADJ" if c_sub2 == SUBSTATE_TARGET_ADJ else f"SUB({c_sub2})", c2.player_row, c2.player_col, c2.hp, c_m2),
                ("TARGET_ADJ" if a_st2 == 7 else f"C125({a_st2})", a2.player_row, a2.player_col, a2.hp, a_m2),
            )
            rec.exact("C auto_target_pending == 1 after step lock-on", c.read_u8(layout.addr("combat.auto_target_pending")), 1)
            rec.exact("target_kind == TARGET_MONSTER", c.read_u8(layout.addr("combat.target_kind")), TARGET_MONSTER)
            _, shades = c.capture_screen(out_dir / "01_c_target_monster.png")
            rec.smoke("targeting screen non-blank", shades >= 3, f"shades={shades}")

            # Both ASM ($C125=7) and C (SUBSTATE_TARGET_ADJ) are now locked onto slot 0 Tarantula at (3,4) —
            # confirm A directly on both builds to verify live first-strike CalculateDamage formula parity!
            a_slot0 = next((m for m in th.extract_asm_monsters(asm) if m.room_id == a2.active_room and m.row == a2.player_row - 1 and m.col == a2.player_col), None)
            c_slot0 = next((m for m in th.extract_c_monsters(c, layout) if m.room_id == c2.active_room and m.row == c2.player_row - 1 and m.col == c2.player_col), None)
            rec.require_fixture(a_slot0 is not None, "asm_adjacent_tarantula", f"expected Tarantula at ({a2.player_row - 1},{a2.player_col}) in ASM")
            rec.require_fixture(c_slot0 is not None, "c_adjacent_tarantula", f"expected Tarantula at ({c2.player_row - 1},{c2.player_col}) in C")
            assert a_slot0 is not None and c_slot0 is not None

            # On frames 1 & 3 before Call_001_5c00_CalculateDamage runs, ASM runs 2 VBlank LCG
            # ticks (0x0042 -> 0x0F17 -> 0x1145), so seeding ASM with 0x0042 before pressing A
            # and C with 0x1145 before pressing A feeds the exact same RNG state (0x1145 -> 0x0DE2,
            # roll=2, Bank 2 table-0 entry 0x3E) into CalculateDamage on both builds.
            asm_pre_rng = 0x0042
            calc_rng = 0x1145
            a_pre_hp = a_slot0.hp
            th.seed_asm_rng(asm, asm_pre_rng, reason="pre-press seed (2 ASM VBlank ticks -> 0x1145 entering CalculateDamage)")
            th.tap_asm(asm, "a", acceptable_states=(1, 7), max_wait=260, label="s3_asm_confirm_attack")
            a_post_hp = th.bcd_to_int(asm.read_u8(0xC5C0 + a_slot0.slot * 16 + 6))
            a_dmg = a_pre_hp - a_post_hp

            c_pre_hp = c.read_u8(layout.monster_field_addr(c_slot0.slot, "hp"))
            th.seed_c_rng(c, layout, calc_rng, reason="pre-press seed matching ASM RNG entering CalculateDamage (0x1145)")
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_EXPLORE,), label="s3_c_confirm_attack")
            c_post_hp = c.read_u8(layout.monster_field_addr(c_slot0.slot, "hp"))
            c_dmg = c_pre_hp - c_post_hp
            rec.exact("returned to SUBSTATE_EXPLORE after attack", c.read_u8(layout.addr("combat.substate")), SUBSTATE_EXPLORE)
            rec.equiv(
                "live first-strike melee damage matches ASM CalculateDamage for identical seed & stats (no teleport)",
                (c_dmg, c_post_hp),
                (a_dmg, a_post_hp),
                f"pre_hp=({c_pre_hp},{a_pre_hp}), dmg=({c_dmg},{a_dmg}), post_hp=({c_post_hp},{a_post_hp})",
            )

            rec.clear_repro_context()


def scenario_4_items_menu_spells_and_buffs(
    layout: th.GameModelLayout, seed: int, out_dir: Path, rec: th.CheckRecorder, repro_cmd: str
) -> None:
    print("\n=== Scenario 4: C Emulator Item Menu, Heal, Buffs, Fire, Lamplit & Change ===")
    lcg_seed = s32.canonical_lcg_seed(seed)

    with rec.scenario("s4_items_menu_spells_and_buffs", mandatory=True, min_assertions=15):
        with th.RomSession(th.C_ROM_PATH, "C_items") as c:
            rec.set_repro_context(sessions=(c,), seed=lcg_seed, repro_cmd=repro_cmd)
            # Enter dark floor (Q1 L1 F4) so we can also verify Lamplit ($0D) live!
            snap0 = s32.enter_c_dungeon(c, layout, quest_type=1, floor=4, seed=lcg_seed, quest_level=1)
            rec.exact("entered dark floor 4", snap0.is_dark_floor, 1)

            # Load deterministic test inventory: [Heal, Attack, Cloak, Lamplit, Change, Fire, 0, 0]
            inv_addr = layout.addr("inventory")
            test_inv = (ITEM_HEAL, ITEM_ATTACK, ITEM_CLOAK, ITEM_LAMPLIT, ITEM_CHANGE, ITEM_FIRE, 0, 0)
            c.write_bytes(inv_addr, bytes(test_inv))
            # Damage player to 4/10 HP (Lucky=4)
            c.write_u8(layout.addr("stats.hp"), 4)

            # 4a. Open item menu (A -> $C125=2 Use -> A -> $C125=3 slot 0 Heal -> A -> $C125=$0E stat popup -> A dismiss)
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_ITEM_MENU,), label="s4_open_menu_heal")
            rec.exact("A on plain floor opens SUBSTATE_ITEM_MENU", c.read_u8(layout.addr("combat.substate")), SUBSTATE_ITEM_MENU)
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_ITEM_SLOT,), label="s4_enter_slot_heal")
            rec.exact("A on Use enters SUBSTATE_ITEM_SLOT", c.read_u8(layout.addr("combat.substate")), SUBSTATE_ITEM_SLOT)
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_POPUP,), label="s4_use_heal")
            rec.exact("Heal ($01) restores HP by Lucky (4 -> 8)", c.read_u8(layout.addr("stats.hp")), 8)
            rec.exact("Heal ($01) shows stat popup ($C125=$0E)", c.read_u8(layout.addr("combat.substate")), SUBSTATE_POPUP)
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_EXPLORE,), label="s4_dismiss_heal")
            rec.exact("Dismissing stat popup returns to EXPLORE", c.read_u8(layout.addr("combat.substate")), SUBSTATE_EXPLORE)
            rec.exact("Consumed Heal zeroes slot 0 until next menu open", c.read_u8(inv_addr + 0), 0)

            # 4b. Use Attack ($08) (menu open compacts Attack to slot 0!) -> stat popup -> dismiss -> buff_turns=4
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_ITEM_MENU,), label="s4_open_menu_atk")
            rec.exact("Next menu open compacts inventory (Attack now slot 0)", c.read_u8(inv_addr + 0), ITEM_ATTACK)
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_ITEM_SLOT,), label="s4_enter_slot_atk")
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_POPUP,), label="s4_use_atk")
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_EXPLORE,), label="s4_dismiss_atk")
            rec.exact("Attack ($08) sets active_buff=0x08", c.read_u8(layout.addr("combat.active_buff")), ITEM_ATTACK)
            rec.exact("Attack ($08) sets temp_atk_bonus=4", c.read_u8(layout.addr("combat.temp_atk_bonus")), 4)
            rec.exact("Attack ($08) buff_turns=4 after post-turn tick", c.read_u8(layout.addr("combat.buff_turns")), 4)

            # 4c. Use Cloak ($0A) (now slot 0; no $0E popup) -> clears temp_atk_bonus, sets active_buff=0x0A
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_ITEM_MENU,), label="s4_open_menu_cloak")
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_ITEM_SLOT,), label="s4_enter_slot_cloak")
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_EXPLORE,), label="s4_use_cloak")
            rec.exact("Cloak ($0A) sets active_buff=0x0A", c.read_u8(layout.addr("combat.active_buff")), ITEM_CLOAK)
            rec.exact("Cloak ($0A) clears temp_atk_bonus to 0", c.read_u8(layout.addr("combat.temp_atk_bonus")), 0)

            # 4d. Use Lamplit ($0D) (now slot 0) -> illuminates entire dark room!
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_ITEM_MENU,), label="s4_open_menu_lamplit")
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_ITEM_SLOT,), label="s4_enter_slot_lamplit")
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_EXPLORE,), label="s4_use_lamplit")
            snap_lit = th.extract_c_dungeon_state(c, layout)
            rm_lit = snap_lit.rooms[snap_lit.active_room - 1]
            rec.exact("Lamplit ($0D) clears all dark_rows in active room", sum(rm_lit.dark_rows), 0)
            _, shades = c.capture_screen(out_dir / "02_c_after_lamplit.png")
            rec.smoke("Lit room screen non-blank after Lamplit", shades >= 3, f"shades={shades}")

            # 4e. Place a Crab (class 6) in active room, use Change ($13) (now slot 0) -> transforms!
            c.write_u8(layout.monster_field_addr(34, "class_id"), 6)
            c.write_u8(layout.monster_field_addr(34, "room_id"), snap_lit.active_room)
            c.write_u8(layout.monster_field_addr(34, "row"), 2)
            c.write_u8(layout.monster_field_addr(34, "col"), 2)
            c.write_u8(layout.monster_field_addr(34, "hp"), 5)
            th.wait_c_ready(c, layout, acceptable_substates=(SUBSTATE_EXPLORE,), label="s4_sync_crab_vram")
            rep_a = c.read_u8(layout.addr("combat.replace_class_a"))
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_ITEM_MENU,), label="s4_open_menu_change")
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_ITEM_SLOT,), label="s4_enter_slot_change")
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_EXPLORE,), label="s4_use_change")
            rec.exact("Change ($13) transforms room Crab to replace_class_a", c.read_u8(layout.monster_field_addr(34, "class_id")), rep_a)

            # 4f. Place a 6-HP Tarantula 1 step away -> use Fire ($03)! (Mandatory fixture, never skipped!)
            c_now = th.extract_c_dungeon_state(c, layout)
            fire_btn = None
            fr, fc = c_now.player_row, c_now.player_col
            for _, btn, dr, dc in s33.DIRS:
                nr, nc = fr + dr, fc + dc
                if 1 <= nr <= 6 and 1 <= nc <= 8 and s33.is_safe_walkable(c_now, c_now.active_room, nr, nc):
                    fire_btn = btn
                    fr, fc = nr, nc
                    break
            rec.require_fixture(
                fire_btn is not None,
                "fire_target_open_tile",
                f"no adjacent walkable tile around player ({c_now.player_row},{c_now.player_col}) for Fire ($03)",
            )
            assert fire_btn is not None
            c.write_u8(layout.monster_field_addr(33, "class_id"), 3)
            c.write_u8(layout.monster_field_addr(33, "room_id"), c_now.active_room)
            c.write_u8(layout.monster_field_addr(33, "row"), fr)
            c.write_u8(layout.monster_field_addr(33, "col"), fc)
            c.write_u8(layout.monster_field_addr(33, "hp"), 6)
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_ITEM_MENU,), label="s4_open_menu_fire")
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_ITEM_SLOT,), label="s4_enter_slot_fire")
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_AIM_CURSOR,), label="s4_enter_aim_fire")
            rec.exact("Fire ($03) enters SUBSTATE_AIM_CURSOR", c.read_u8(layout.addr("combat.substate")), SUBSTATE_AIM_CURSOR)
            th.tap_c(c, layout, fire_btn, acceptable_substates=(SUBSTATE_AIM_CURSOR,), label="s4_move_aim_fire")
            th.tap_c(c, layout, "a", acceptable_substates=(SUBSTATE_EXPLORE,), label="s4_confirm_fire")
            rec.exact("Fire ($03) 12-dmg one-shots 6-HP Tarantula", c.read_u8(layout.monster_field_addr(33, "class_id")), 0)

            rec.clear_repro_context()


def scenario_5_sram_persistence_across_reboot(
    layout: th.GameModelLayout, seed: int, rec: th.CheckRecorder, repro_cmd: str
) -> None:
    print("\n=== Scenario 5: MBC5 Cartridge SRAM Persistence Across Reboot ===")
    lcg_seed = s32.canonical_lcg_seed(seed)
    saved_sram: bytes = b""

    with rec.scenario("s5_sram_persistence_across_reboot", mandatory=True, min_assertions=14):
        # Session A: boot fresh -> verify blank SRAM init -> set Hinako + custom name "AB"
        # -> enter dungeon -> clear Monster L1 -> verify SRAM updated (Hinako, "AB", L2 unlocked, 1 clear!)
        with th.RomSession(th.C_ROM_PATH, "C_sram_save") as c1:
            rec.set_repro_context(sessions=(c1,), seed=lcg_seed, repro_cmd=repro_cmd)
            th.boot_c_to_guild(c1, layout)

            sram0 = read_sram_bytes(c1)
            rec.exact("fresh boot initializes Konami SRAM magic 0x01", sram0[0x000], 0x01)
            rec.exact("fresh boot initializes SRAM unlocked Q1=1", sram0[0x002], 0x01)
            rec.exact("C model sram_valid == 1", c1.read_u8(layout.addr("combat.sram_valid")), 1)

            # Guild Down -> Config Submenu ($67B0) -> Down (Option 2 Rename) -> A -> Left (OK) -> A (Avatar)
            # -> Right (Hinako) -> A (Name Entry) -> 'A', Right, 'B', wrap to END (3,14): Left x2, Up, A (save!)
            c1.replay([
                ("down", 6, 20),
                ("a", 6, 25),     # Config Submenu (opt 1 Exit)
                ("down", 6, 20),  # Option 2 (Rename)
                ("a", 6, 25),     # Confirm OK/NO (default NO)
                ("left", 6, 20),  # OK
                ("a", 6, 25),     # Config Avatar
                ("right", 6, 20), # Hinako (1)
                ("a", 6, 25),     # Config Name (cursor 0,0)
                ("a", 6, 15),     # 'A' (0x00)
                ("right", 6, 15),
                ("a", 6, 15),     # 'B' (0x01), grid at (0,1)
                ("left", 6, 15),  # (0,0)
                ("left", 6, 15),  # wrap -> (0,14)
                ("up", 6, 15),    # wrap -> (3,14) END ($3B)
                ("a", 6, 30),     # Save to SRAM ($0F20) & return to Guild!
            ])

            sram1 = read_sram_bytes(c1)
            rec.exact("Config save writes avatar=Hinako to SRAM $A001", sram1[0x001], 1)
            rec.exact("Config save writes 'A' (0x00) nibbles at $A010-$A011", (sram1[0x010], sram1[0x011]), (0, 0))
            rec.exact("Config save writes 'B' (0x01) nibbles at $A012-$A013", (sram1[0x012], sram1[0x013]), (1, 0))

            # Guild cursor is already on Quest (0) after Name Entry END!
            # Enter Monster L1 -> Confirm OK (records attempt!) -> Loadout -> Dungeon
            c1.replay([
                ("a", 6, 25),     # Quest Select (Monster)
                ("a", 6, 20),     # Level Select (L1)
                ("a", 6, 25),     # Quest Confirm
                ("a", 6, 25),     # Confirm OK -> Character Sheet (records attempt!)
                ("a", 6, 25),     # Item Loadout
                ("wait", 240),
            ])
            th.seed_c_rng(c1, layout, lcg_seed, reason="pre-floor seed for SRAM quest-clear run")
            th.tap_c(c1, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,), label="s5_enter_dungeon")

            # Mark quest_complete=1 AND live quest_progress=quest_target (exact Bank 0 $36CE-$36DF)
            # and place Exit Door ($11) under player -> press A -> RUN_CLEARED + SRAM save!
            snap = th.extract_c_dungeon_state(c1, layout)
            c1.write_u8(layout.addr("dungeon.quest_complete"), 1)
            c1.write_u8(layout.addr("dungeon.quest_progress"), c1.read_u8(layout.addr("quest.quest_target")))
            tile_addr = layout.room_field_addr(snap.active_room - 1, "tiles") + snap.player_row * 10 + snap.player_col
            c1.write_u8(tile_addr, 0x11)
            th.tap_c(c1, layout, "a", acceptable_scenes=(10,), label="s5_exit_door_clear")

            rec.exact("Exit Door clears quest", c1.read_u8(layout.addr("dungeon.last_world_event")), EV_QUEST_CLEARED)
            rec.exact("Monster Quest L2 unlocked in RAM", c1.read_u8(layout.addr("quest.unlocked_level") + 0), 2)

            saved_sram = read_sram_bytes(c1)
            rec.exact("SRAM $A002 unlocked Q1 == 2 after clear", saved_sram[0x002], 2)
            # Attempt counter at $A01E + 1*2 + 0 = $A020; Clear counter at $A026 + 1*2 + 0 = $A028
            rec.exact("SRAM Q1 L1 attempts == 1", (saved_sram[0x021] * 10) + saved_sram[0x020], 1)
            rec.exact("SRAM Q1 L1 clears == 1", (saved_sram[0x029] * 10) + saved_sram[0x028], 1)
            rec.clear_repro_context()

        # Session B: cold reboot with `saved_sram` loaded into cartridge RAM via logged write_sram!
        with th.RomSession(th.C_ROM_PATH, "C_sram_reload") as c2:
            rec.set_repro_context(sessions=(c2,), seed=lcg_seed, repro_cmd=repro_cmd)
            write_sram_bytes(c2, saved_sram)
            th.boot_c_to_guild(c2, layout)

            rec.repro(
                "reboot reloads saved avatar (Hinako) from SRAM",
                c2.read_u8(layout.addr("profile.avatar")),
                1,
            )
            rec.repro(
                "reboot reloads saved custom name ('AB      ') from SRAM",
                c2.read_bytes(layout.addr("profile.name"), 8),
                bytes([0x00, 0x01, 0x3A, 0x3A, 0x3A, 0x3A, 0x3A, 0x3A]),
            )
            rec.repro(
                "reboot reloads unlocked Monster L2 from SRAM",
                c2.read_u8(layout.addr("quest.unlocked_level") + 0),
                2,
            )
            rec.clear_repro_context()


def main() -> int:
    parser = argparse.ArgumentParser(description="Step 3.4 emulator verification (Monsters, Combat, Items, SRAM).")
    parser.add_argument("--seed", type=s32.parse_seed, default=0x1991, help="uint16 RNG seed (default: 0x1991)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    layout = th.GameModelLayout.load()
    print(
        f"Resolved _g_game=0x{layout.base_addr:04X} via _g_model_layout v{layout.version} "
        f"(sizeof(GameModel)={layout.struct_size}B, {len(layout.offsets)} fields, "
        f"room_stride={layout.room_stride}B, monster_stride={layout.monster_stride}B)"
    )

    repro_cmd = f"python tools/verify_c_step3_4.py --seed 0x{args.seed:04X}"
    rec = th.CheckRecorder("step3_4_combat_items_sram")
    scenario_1_starting_inventory_equiv(layout, args.seed, rec, repro_cmd)
    scenario_2_monster_spawn_equiv(layout, args.seed, rec, repro_cmd)
    scenario_3_live_melee_combat_equiv(layout, args.seed, args.out, rec, repro_cmd)
    scenario_4_items_menu_spells_and_buffs(layout, args.seed, args.out, rec, repro_cmd)
    scenario_5_sram_persistence_across_reboot(layout, args.seed, rec, repro_cmd)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
