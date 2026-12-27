#!/usr/bin/env python3
"""Deterministic Oracle Verification for Step 3.1 (Interactive Menus & Game Flow).

Replays identical deterministic input sequences on BOTH:
  - ASM Oracle: src/game.gb (bit-identical English Cave Noire ROM)
  - C Build:    c_src/cave_noire_c.gb (GBDK-2020 C port)

Compares live state transitions (scene progression, guild cursor, 2x2 quest map
navigation, quest type/level/target, cancel/OK branches, default player name,
base stats, and starting inventory guarantees) plus captures visual screenshots.

Usage:
    python tools/verify_c_step3_1.py [--out scratch/c_step3_1_screens]
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from pyboy import PyBoy

REPO_ROOT = Path(__file__).resolve().parent.parent
ASM_ROM = REPO_ROOT / "src" / "game.gb"
C_ROM = REPO_ROOT / "c_src" / "cave_noire_c.gb"
C_NOI = REPO_ROOT / "c_src" / "cave_noire_c.noi"
DEFAULT_OUT = REPO_ROOT / "scratch" / "c_step3_1_screens"

# Exact offsets inside GameModel (matching c_src/game_model.h packed byte layout on SM83/SDCC)
OFF_SCENE            = 0
OFF_FLOOR            = 1
OFF_RNG              = 2   # uint16_t
OFF_AVATAR           = 4
OFF_NAME             = 5   # 8 bytes
OFF_NAME_LEN         = 13
OFF_QUEST_TYPE       = 14
OFF_QUEST_LEVEL      = 15
OFF_QUEST_TARGET     = 16
OFF_UNLOCKED_LEVELS  = 17  # 4 bytes
OFF_SELECTED_LEVELS  = 21  # 4 bytes
OFF_HP               = 25
OFF_MAX_HP           = 26
OFF_ATK              = 27
OFF_DEF              = 28
OFF_LCK              = 29
OFF_INVENTORY        = 30  # 8 bytes
OFF_GUILD_CURSOR     = 38
OFF_MAP_ROW          = 39
OFF_MAP_COL          = 40
OFF_CONFIRM_CURSOR   = 41
OFF_NAME_GRID_ROW    = 42
OFF_NAME_GRID_COL    = 43
OFF_LOADOUT_REVEALED = 44

SCENE_NAMES = {
    0: "TITLE",
    1: "GUILD",
    2: "CONFIG_AVATAR",
    3: "CONFIG_NAME",
    4: "QUEST_SELECT",
    5: "LEVEL_SELECT",
    6: "QUEST_CONFIRM",
    7: "CHARACTER_SHEET",
    8: "ITEM_LOADOUT",
    9: "DUNGEON_READY",
}


def bcd_to_int(b: int) -> int:
    return ((b >> 4) * 10) + (b & 0x0F)


def find_c_symbol(noi_path: Path, name: str) -> int:
    txt = noi_path.read_text(encoding="utf-8")
    m = re.search(rf"^DEF\s+{re.escape(name)}\s+0x([0-9A-Fa-f]+)", txt, re.M)
    if not m:
        raise RuntimeError(f"Symbol {name} not found in {noi_path}")
    return int(m.group(1), 16)


def tap(pb: PyBoy, btn: str, hold: int = 6, wait: int = 30) -> None:
    pb.button_press(btn)
    for _ in range(hold):
        pb.tick()
    pb.button_release(btn)
    for _ in range(wait):
        pb.tick()


def read_asm_state(pb: PyBoy) -> dict:
    m = pb.memory
    qtype = m[0xC101]
    tgt_addr = {1: 0xC16B, 2: 0xC16E, 3: 0xC16D, 4: 0xC170}.get(qtype)
    tgt = bcd_to_int(m[tgt_addr]) if tgt_addr else 0
    return {
        "scene_pair": (m[0xC008], m[0xC009]),
        "guild_cursor": m[0xC02B],
        "map_selection": m[0xC02B] + 1,  # 1..4 on Quest Select
        "quest_type": qtype,
        "quest_level": m[0xC102],
        "quest_target": tgt,
        "name": bytes(m[0xC138 + i] for i in range(8)),
        "hp": bcd_to_int(m[0xC120]),
        "max_hp": bcd_to_int(m[0xC124]),
        "atk": bcd_to_int(m[0xC121]),
        "def": bcd_to_int(m[0xC122]),
        "lck": bcd_to_int(m[0xC123]),
        "inventory": [m[0xC140 + i] for i in range(4)],
    }


def read_c_state(pb: PyBoy, base: int) -> dict:
    m = pb.memory
    row, col = m[base + OFF_MAP_ROW], m[base + OFF_MAP_COL]
    map_sel = (2 if col == 0 else 3) if row == 0 else (1 if col == 0 else 4)
    return {
        "scene": m[base + OFF_SCENE],
        "scene_name": SCENE_NAMES.get(m[base + OFF_SCENE], "?"),
        "guild_cursor": m[base + OFF_GUILD_CURSOR],
        "map_selection": map_sel,
        "quest_type": m[base + OFF_QUEST_TYPE],
        "quest_level": m[base + OFF_QUEST_LEVEL],
        "quest_target": m[base + OFF_QUEST_TARGET],
        "name": bytes(m[base + OFF_NAME + i] for i in range(8)),
        "hp": m[base + OFF_HP],
        "max_hp": m[base + OFF_MAX_HP],
        "atk": m[base + OFF_ATK],
        "def": m[base + OFF_DEF],
        "lck": m[base + OFF_LCK],
        "inventory": [m[base + OFF_INVENTORY + i] for i in range(4)],
        "loadout_revealed": m[base + OFF_LOADOUT_REVEALED],
    }


def save_shot(pb: PyBoy, path: Path) -> int:
    img = pb.screen.image
    colors = len(set(img.get_flattened_data()))
    img.resize((img.width * 3, img.height * 3), resample=0).save(path)
    return colors


def boot_to_guild_asm(pb: PyBoy) -> None:
    for _ in range(500):
        pb.tick()
    tap(pb, "start", 10, 60)
    tap(pb, "start", 10, 60)
    assert read_asm_state(pb)["scene_pair"] == (4, 2), "ASM failed to reach Guild"


def boot_to_guild_c(pb: PyBoy, base: int, out_dir: Path | None = None) -> None:
    for _ in range(150):
        pb.tick()
    assert read_c_state(pb, base)["scene"] == 0, "C did not boot on SCENE_TITLE"
    if out_dir:
        save_shot(pb, out_dir / "00_title.png")
    tap(pb, "start", 6, 25)
    assert read_c_state(pb, base)["scene"] == 1, "C failed to reach SCENE_GUILD"


def verify_scenario_1_monster_flow(g_game_addr: int, out_dir: Path) -> None:
    """Scenario 1: Guild cursor -> Monster Q1 L1 -> NO cancel -> OK -> CharSheet -> Loadout."""
    print("\n=== Scenario 1: Monster Quest L1 Full Pre-Dungeon Flow (ASM vs C) ===")
    asm = PyBoy(str(ASM_ROM), window="null")
    c = PyBoy(str(C_ROM), window="null")
    try:
        boot_to_guild_asm(asm)
        boot_to_guild_c(c, g_game_addr, out_dir)
        c_shades = save_shot(c, out_dir / "01_guild_quest.png")
        assert c_shades >= 3

        # Guild Down -> Config, Up -> Quest
        tap(asm, "down"); tap(c, "down")
        assert read_asm_state(asm)["guild_cursor"] == read_c_state(c, g_game_addr)["guild_cursor"] == 1
        print("  PASS Guild Down -> cursor=1 (Config) matches ASM oracle")

        tap(asm, "up"); tap(c, "up")
        assert read_asm_state(asm)["guild_cursor"] == read_c_state(c, g_game_addr)["guild_cursor"] == 0
        print("  PASS Guild Up   -> cursor=0 (Quest)  matches ASM oracle")

        # Enter Quest Select
        tap(asm, "a", 6, 40); tap(c, "a", 6, 25)
        a_s, c_s = read_asm_state(asm), read_c_state(c, g_game_addr)
        assert a_s["map_selection"] == c_s["map_selection"] == 1
        assert a_s["name"] == c_s["name"] == bytes([0x0F,0x1E,0x27,0x2D,0x1A,0x2B,0x28,0x3A])
        save_shot(c, out_dir / "02_quest_select_monster.png")
        print("  PASS Quest Select init: map=1 (Monster), default name='Pentaro ' matches ASM oracle")

        # Lock Quest 1 -> Lock Level 1 -> Quest Confirm
        tap(asm, "a", 6, 25); tap(c, "a", 6, 20)
        tap(asm, "a", 6, 35); tap(c, "a", 6, 25)
        a_s, c_s = read_asm_state(asm), read_c_state(c, g_game_addr)
        assert a_s["quest_type"] == c_s["quest_type"] == 1
        assert a_s["quest_level"] == c_s["quest_level"] == 1
        assert a_s["quest_target"] == c_s["quest_target"] == 3
        save_shot(c, out_dir / "03_confirm_monster_l1.png")
        print("  PASS Quest Confirm (Monster L1): type=1, lvl=1, target=3 matches ASM oracle")

        # Select NO -> cancel back to Quest Select
        tap(asm, "right", 6, 20); tap(c, "right", 6, 20)
        tap(asm, "a", 6, 40); tap(c, "a", 6, 25)
        assert read_asm_state(asm)["scene_pair"] == (5, 2)
        assert read_c_state(c, g_game_addr)["scene"] == 4
        print("  PASS Quest Confirm NO -> returned to Quest Select in both ASM and C")

        # Re-enter Confirm -> OK -> Character Sheet
        tap(asm, "a", 6, 25); tap(c, "a", 6, 20)
        tap(asm, "a", 6, 35); tap(c, "a", 6, 25)
        tap(asm, "a", 6, 45); tap(c, "a", 6, 25)
        a_s, c_s = read_asm_state(asm), read_c_state(c, g_game_addr)
        assert (a_s["hp"], a_s["max_hp"], a_s["atk"], a_s["def"], a_s["lck"]) == (
            c_s["hp"], c_s["max_hp"], c_s["atk"], c_s["def"], c_s["lck"]
        ) == (10, 10, 4, 4, 4)
        save_shot(c, out_dir / "04_character_sheet.png")
        print("  PASS Character Sheet: HP=10/10 ATK=4 DEF=4 LCK=4 matches ASM oracle")

        # Enter Item Loadout and wait for all 4 items to animate in
        tap(asm, "a", 6, 45); tap(c, "a", 6, 25)
        for _ in range(260):
            asm.tick()
            c.tick()
        a_s, c_s = read_asm_state(asm), read_c_state(c, g_game_addr)
        assert a_s["inventory"][0] == c_s["inventory"][0] == 0x01  # Heal guaranteed!
        assert all(x != 0 for x in a_s["inventory"])
        assert all(x != 0 for x in c_s["inventory"])
        assert c_s["loadout_revealed"] == 4
        save_shot(c, out_dir / "05_item_loadout.png")
        print(f"  PASS Item Loadout: slot0=Heal (0x01), 4 items revealed (ASM={a_s['inventory']}, C={c_s['inventory']})")
    finally:
        asm.stop(save=False)
        c.stop(save=False)


def verify_scenario_2_all_quests_and_fairy_key(g_game_addr: int, out_dir: Path) -> None:
    """Scenario 2: 2x2 map navigation (Gold, Orb, Fairy) + Fairy L1 guaranteed Key (0x14)."""
    print("\n=== Scenario 2: 2x2 Quest Map Navigation & Fairy L1 Key Rule (ASM vs C) ===")
    asm = PyBoy(str(ASM_ROM), window="null")
    c = PyBoy(str(C_ROM), window="null")
    try:
        boot_to_guild_asm(asm)
        boot_to_guild_c(c, g_game_addr)
        tap(asm, "a", 6, 40); tap(c, "a", 6, 25)

        # Up -> Gold (type 2, target 2)
        tap(asm, "up", 6, 20); tap(c, "up", 6, 20)
        assert read_asm_state(asm)["map_selection"] == read_c_state(c, g_game_addr)["map_selection"] == 2
        tap(asm, "a", 6, 25); tap(c, "a", 6, 20)
        tap(asm, "a", 6, 35); tap(c, "a", 6, 25)
        a_s, c_s = read_asm_state(asm), read_c_state(c, g_game_addr)
        assert (a_s["quest_type"], a_s["quest_target"]) == (c_s["quest_type"], c_s["quest_target"]) == (2, 2)
        print("  PASS Up -> Gold Quest L1: type=2, target=2 matches ASM oracle")

        # B back to Quest Select -> Right -> Orb (type 3, target 1)
        tap(asm, "b", 6, 40); tap(c, "b", 6, 25)
        # Note: ASM resets map cursor to Monster (bottom-left) on re-entering Quest Select;
        # send Up + Right from Monster or test Right from Gold cleanly:
        # Wait: let's check both ASM and C map positions after B!
        a_pos = read_asm_state(asm)["map_selection"]
        c_pos = read_c_state(c, g_game_addr)["map_selection"]
        print(f"  INFO After Confirm B: ASM map={a_pos}, C map={c_pos}")
        # Navigate explicitly to Orb (top-right: Up + Right)
        tap(asm, "up", 6, 20); tap(c, "up", 6, 20)
        tap(asm, "right", 6, 20); tap(c, "right", 6, 20)
        assert read_asm_state(asm)["map_selection"] == read_c_state(c, g_game_addr)["map_selection"] == 3
        tap(asm, "a", 6, 25); tap(c, "a", 6, 20)
        tap(asm, "a", 6, 35); tap(c, "a", 6, 25)
        a_s, c_s = read_asm_state(asm), read_c_state(c, g_game_addr)
        assert (a_s["quest_type"], a_s["quest_target"]) == (c_s["quest_type"], c_s["quest_target"]) == (3, 1)
        print("  PASS Up+Right -> Orb Quest L1: type=3, target=1 matches ASM oracle")

        # B back -> Down+Right -> Fairy (type 4, target 1) -> Confirm -> CharSheet -> Loadout
        tap(asm, "b", 6, 40); tap(c, "b", 6, 25)
        tap(asm, "down", 6, 20); tap(c, "down", 6, 20)
        tap(asm, "right", 6, 20); tap(c, "right", 6, 20)
        assert read_asm_state(asm)["map_selection"] == read_c_state(c, g_game_addr)["map_selection"] == 4
        tap(asm, "a", 6, 25); tap(c, "a", 6, 20)
        tap(asm, "a", 6, 35); tap(c, "a", 6, 25)
        a_s, c_s = read_asm_state(asm), read_c_state(c, g_game_addr)
        assert (a_s["quest_type"], a_s["quest_target"]) == (c_s["quest_type"], c_s["quest_target"]) == (4, 1)
        save_shot(c, out_dir / "06_confirm_fairy_l1.png")
        print("  PASS Down+Right -> Fairy Quest L1: type=4, target=1 matches ASM oracle")

        # Proceed through Character Sheet -> Item Loadout: Fairy L1 MUST have Heal (0x01) + Key (0x14)!
        tap(asm, "a", 6, 45); tap(c, "a", 6, 25)
        tap(asm, "a", 6, 45); tap(c, "a", 6, 25)
        for _ in range(260):
            asm.tick()
            c.tick()
        a_s, c_s = read_asm_state(asm), read_c_state(c, g_game_addr)
        assert a_s["inventory"][0] == c_s["inventory"][0] == 0x01
        assert a_s["inventory"][1] == c_s["inventory"][1] == 0x14
        print("  PASS Fairy L1 Item Loadout: slot0=Heal (0x01), slot1=Key (0x14) matches ASM oracle!")
    finally:
        asm.stop(save=False)
        c.stop(save=False)


def verify_scenario_3_rom_tables_exact() -> None:
    """Scenario 3: Cross-check all 40 quest targets & 10 stat tiers against src/game.gb ROM bytes."""
    print("\n=== Scenario 3: 40 Quest Targets & 10 Base-Stat Rows vs src/game.gb ROM ===")
    rom = ASM_ROM.read_bytes()
    b2_targets = [
        [bcd_to_int(rom[2 * 0x4000 + (0x6E10 - 0x4000) + q * 10 + lvl]) for lvl in range(10)]
        for q in range(4)
    ]
    c_src = (REPO_ROOT / "c_src" / "menu_logic.c").read_text(encoding="utf-8")
    for q, row in enumerate(b2_targets, 1):
        # Verify every expected number appears in QUEST_TARGETS
        row_str = ", ".join(f"{v:2d}u" for v in row)
        assert row_str in c_src, f"Quest {q} target row mismatch: expected {row_str}"
    print(f"  PASS All 40 quest targets match Bank 2 $6E10-$6E37 verbatim: {b2_targets}")

    # Verify BaseStatsByLevel at Bank 0 $31CC (10 rows x 4 bytes: HP, ATK, DEF, LCK, BCD)
    for lvl in range(1, 11):
        off = 0x31CC + (lvl - 1) * 4
        hp, atk, dfn, lck = [bcd_to_int(rom[off + k]) for k in range(4)]
        exp = (13, 5, 6, 7) if lvl >= 10 else ((12, 4, 4, 6) if lvl >= 7 else ((11, 4, 4, 5) if lvl >= 4 else (10, 4, 4, 4)))
        assert (hp, atk, dfn, lck) == exp, f"Level {lvl} base stats mismatch: ROM={(hp,atk,dfn,lck)} != {exp}"
    print("  PASS All 10 BaseStatsByLevel rows match Bank 0 $31CC verbatim!")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    g_game_addr = find_c_symbol(C_NOI, "_g_game")
    print(f"Resolved C _g_game WRAM symbol: 0x{g_game_addr:04X}")

    verify_scenario_1_monster_flow(g_game_addr, args.out)
    verify_scenario_2_all_quests_and_fairy_key(g_game_addr, args.out)
    verify_scenario_3_rom_tables_exact()
    print("\nALL STEP 3.1 ORACLE VERIFICATION SCENARIOS PASSED 100%!")


if __name__ == "__main__":
    main()
