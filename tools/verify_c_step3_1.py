#!/usr/bin/env python3
"""Deterministic Oracle Verification for Step 3.1 (Interactive Menus & Game Flow).

Replays identical deterministic input sequences on BOTH:
  - ASM Oracle: src/game.gb (bit-identical English Cave Noire ROM, untouched)
  - C Build:    c_src/cave_noire_c.gb (GBDK-2020 C port)

Uses tools/test_harness.py and compile-time `_g_model_layout` introspection
(zero hardcoded C struct offsets). Explicitly separates assertion tiers:
  - [EXACT]     : exact value / state-transition equivalence vs ASM oracle or seed repeat
  - [INVARIANT] : guaranteed behavioral properties (slot 0 Heal, Fairy L1 Key, non-empty
                  4-slot loadout) where exact C-vs-ASM parity is not yet claimed

Known discrepancy (documented in docs/TESTING.md):
  Starting inventory slots 1-3 use a simplified LCG + 8-item pool in C (`menu_logic.c`)
  whereas the ASM ROM uses $C011-$C012 + Bank 2 weighted tables (scheduled for Step 3.4).
  Scenario 3 tests exact same-seed reproducibility independently on C and on ASM, and
  verifies the shared slot-0/non-zero invariants across multiple seeds.

Usage:
    python tools/verify_c_step3_1.py [--seed 0x1991] [--out scratch/c_step3_1_screens]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_harness as th  # noqa: E402

DEFAULT_OUT = th.REPO_ROOT / "scratch" / "c_step3_1_screens"
DEFAULT_NAME_PENTARO = bytes([0x0F, 0x1E, 0x27, 0x2D, 0x1A, 0x2B, 0x28, 0x3A])


def parse_seed(text: str) -> int:
    val = int(text, 0)
    if not (0 <= val <= 0xFFFF):
        raise argparse.ArgumentTypeError(f"seed must fit uint16 (0..0xFFFF), got {text!r}")
    return val


def scenario_1_monster_flow(
    layout: th.GameModelLayout,
    out_dir: Path,
    rec: th.CheckRecorder,
) -> None:
    """Scenario 1: Guild cursor -> Monster Q1 L1 -> NO cancel -> OK -> CharSheet -> Loadout."""
    print("\n=== Scenario 1: Monster Quest L1 Full Pre-Dungeon Flow (ASM vs C) ===")
    with th.RomSession(th.ASM_ROM_PATH, "ASM") as asm, th.RomSession(th.C_ROM_PATH, "C") as c:
        th.boot_asm_to_guild(asm)
        th.boot_c_to_guild(c, layout)
        _, shades = c.capture_screen(out_dir / "01_guild_quest.png")
        rec.smoke("Guild screen non-blank", shades >= 3, f"shades={shades}")

        # Guild Down -> Config (1), Up -> Quest (0)
        asm.tap("down"); c.tap("down")
        rec.exact_match(
            "Guild Down -> Config",
            th.extract_asm_menu_state(asm),
            th.extract_c_menu_state(c, layout),
            ("guild_cursor",),
            expected=(1,),
        )

        asm.tap("up"); c.tap("up")
        rec.exact_match(
            "Guild Up -> Quest",
            th.extract_asm_menu_state(asm),
            th.extract_c_menu_state(c, layout),
            ("guild_cursor",),
            expected=(0,),
        )

        # Enter Quest Select
        asm.tap("a", 6, 40); c.tap("a", 6, 25)
        rec.exact_match(
            "Quest Select init (Monster + default name 'Pentaro ')",
            th.extract_asm_menu_state(asm),
            th.extract_c_menu_state(c, layout),
            ("map_selection", "name"),
            expected=(1, DEFAULT_NAME_PENTARO),
        )
        c.capture_screen(out_dir / "02_quest_select_monster.png")

        # Lock Quest 1 -> Lock Level 1 -> Quest Confirm
        asm.replay([("a", 6, 25), ("a", 6, 35)])
        c.replay([("a", 6, 20), ("a", 6, 25)])
        rec.exact_match(
            "Quest Confirm Monster L1",
            th.extract_asm_menu_state(asm),
            th.extract_c_menu_state(c, layout),
            ("quest_type", "quest_level", "quest_target"),
            expected=(1, 1, 3),
        )
        c.capture_screen(out_dir / "03_confirm_monster_l1.png")

        # Select NO -> cancel back to Quest Select
        asm.replay([("right", 6, 20), ("a", 6, 40)])
        c.replay([("right", 6, 20), ("a", 6, 25)])
        a_s, c_s = th.extract_asm_menu_state(asm), th.extract_c_menu_state(c, layout)
        rec.exact("ASM Quest Confirm NO -> Quest Select", a_s.scene_raw, (5, 2))
        rec.exact("C Quest Confirm NO -> Quest Select", c_s.scene_raw[0], 4, c_s.scene_raw[1])

        # Re-enter Confirm -> OK -> Character Sheet
        asm.replay([("a", 6, 25), ("a", 6, 35), ("a", 6, 45)])
        c.replay([("a", 6, 20), ("a", 6, 25), ("a", 6, 25)])
        rec.exact_match(
            "Character Sheet L1 base stats",
            th.extract_asm_menu_state(asm),
            th.extract_c_menu_state(c, layout),
            ("hp", "max_hp", "attack", "defense", "lucky"),
            expected=(10, 10, 4, 4, 4),
        )
        c.capture_screen(out_dir / "04_character_sheet.png")

        # Enter Item Loadout and wait for all 4 items to reveal
        asm.replay([("a", 6, 45), ("wait", 260)])
        c.replay([("a", 6, 25), ("wait", 260)])
        a_s, c_s = th.extract_asm_menu_state(asm), th.extract_c_menu_state(c, layout)
        rec.exact(
            "Item Loadout slot 0 == Heal (0x01) in ASM and C",
            (a_s.inventory[0], c_s.inventory[0]),
            (0x01, 0x01),
        )
        rec.exact("C loadout_revealed == 4", c_s.extra["loadout_revealed"], 4)
        rec.invariant(
            "All 4 starting slots non-zero (slots 1-3 pool parity deferred to Step 3.4)",
            all(x != 0 for x in a_s.inventory) and all(x != 0 for x in c_s.inventory),
            f"ASM={list(a_s.inventory)}, C={list(c_s.inventory)}",
        )
        c.capture_screen(out_dir / "05_item_loadout.png")


def scenario_2_all_quests_and_fairy_key(
    layout: th.GameModelLayout,
    out_dir: Path,
    rec: th.CheckRecorder,
) -> None:
    """Scenario 2: 2x2 map navigation (Gold, Orb, Fairy) + Fairy L1 guaranteed Key (0x14)."""
    print("\n=== Scenario 2: 2x2 Quest Map Navigation & Fairy L1 Key Rule (ASM vs C) ===")
    with th.RomSession(th.ASM_ROM_PATH, "ASM") as asm, th.RomSession(th.C_ROM_PATH, "C") as c:
        th.boot_asm_to_guild(asm)
        th.boot_c_to_guild(c, layout)
        asm.tap("a", 6, 40); c.tap("a", 6, 25)

        # Up -> Gold (type 2, target 2)
        asm.tap("up", 6, 20); c.tap("up", 6, 20)
        rec.exact_match(
            "Map Up -> Gold selection",
            th.extract_asm_menu_state(asm),
            th.extract_c_menu_state(c, layout),
            ("map_selection",),
            expected=(2,),
        )
        asm.replay([("a", 6, 25), ("a", 6, 35)])
        c.replay([("a", 6, 20), ("a", 6, 25)])
        rec.exact_match(
            "Gold Quest L1 confirm",
            th.extract_asm_menu_state(asm),
            th.extract_c_menu_state(c, layout),
            ("quest_type", "quest_target"),
            expected=(2, 2),
        )

        # B back -> Up+Right -> Orb (type 3, target 1)
        asm.replay([("b", 6, 40), ("up", 6, 20), ("right", 6, 20)])
        c.replay([("b", 6, 25), ("up", 6, 20), ("right", 6, 20)])
        rec.exact_match(
            "Map Up+Right -> Orb selection",
            th.extract_asm_menu_state(asm),
            th.extract_c_menu_state(c, layout),
            ("map_selection",),
            expected=(3,),
        )
        asm.replay([("a", 6, 25), ("a", 6, 35)])
        c.replay([("a", 6, 20), ("a", 6, 25)])
        rec.exact_match(
            "Orb Quest L1 confirm",
            th.extract_asm_menu_state(asm),
            th.extract_c_menu_state(c, layout),
            ("quest_type", "quest_target"),
            expected=(3, 1),
        )

        # B back -> Down+Right -> Fairy (type 4, target 1)
        asm.replay([("b", 6, 40), ("down", 6, 20), ("right", 6, 20)])
        c.replay([("b", 6, 25), ("down", 6, 20), ("right", 6, 20)])
        rec.exact_match(
            "Map Down+Right -> Fairy selection",
            th.extract_asm_menu_state(asm),
            th.extract_c_menu_state(c, layout),
            ("map_selection",),
            expected=(4,),
        )
        asm.replay([("a", 6, 25), ("a", 6, 35)])
        c.replay([("a", 6, 20), ("a", 6, 25)])
        rec.exact_match(
            "Fairy Quest L1 confirm",
            th.extract_asm_menu_state(asm),
            th.extract_c_menu_state(c, layout),
            ("quest_type", "quest_target"),
            expected=(4, 1),
        )
        c.capture_screen(out_dir / "06_confirm_fairy_l1.png")

        # Character Sheet -> Item Loadout: Fairy L1 MUST grant Heal (0x01) + Key (0x14)
        asm.replay([("a", 6, 45), ("a", 6, 45), ("wait", 260)])
        c.replay([("a", 6, 25), ("a", 6, 25), ("wait", 260)])
        a_s, c_s = th.extract_asm_menu_state(asm), th.extract_c_menu_state(c, layout)
        rec.exact(
            "Fairy L1 Loadout slots 0..1 == (Heal 0x01, Key 0x14) in ASM and C",
            (a_s.inventory[:2], c_s.inventory[:2]),
            ((0x01, 0x14), (0x01, 0x14)),
        )


def _run_seeded_loadout_c(layout: th.GameModelLayout, seed: int) -> th.MenuSnapshot:
    with th.RomSession(th.C_ROM_PATH, "C") as c:
        th.boot_c_to_guild(c, layout)
        # Guild -> Quest Select -> Monster L1 -> Confirm -> Character Sheet
        c.replay([("a", 6, 25), ("a", 6, 20), ("a", 6, 25), ("a", 6, 25)])
        th.seed_c_rng(c, layout, seed)
        # Enter Item Loadout immediately after seeding rng_state
        c.replay([("a", 6, 25), ("wait", 240)])
        return th.extract_c_menu_state(c, layout)


def _run_seeded_loadout_asm(seed: int) -> th.MenuSnapshot:
    with th.RomSession(th.ASM_ROM_PATH, "ASM") as asm:
        th.boot_asm_to_guild(asm)
        # Guild -> Quest Select -> Monster L1 -> Confirm -> Character Sheet
        asm.replay([("a", 6, 40), ("a", 6, 25), ("a", 6, 35), ("a", 6, 45)])
        th.seed_asm_rng(asm, seed)
        asm.replay([("a", 6, 45), ("wait", 260)])
        return th.extract_asm_menu_state(asm)


def scenario_3_deterministic_rng(
    layout: th.GameModelLayout,
    seed1: int,
    rec: th.CheckRecorder,
) -> None:
    """Scenario 3: Reproducible seeded RNG on both C build and untouched ASM oracle."""
    seed2 = (seed1 ^ 0x5A3C) & 0xFFFF
    if seed2 == 0 or seed2 == seed1:
        seed2 = 0x2026

    print(
        f"\n=== Scenario 3: Deterministic RNG Seeding & Reproducibility "
        f"(seed1=0x{seed1:04X}, seed2=0x{seed2:04X}) ==="
    )

    c_s1_a = _run_seeded_loadout_c(layout, seed1)
    c_s1_b = _run_seeded_loadout_c(layout, seed1)
    c_s2_a = _run_seeded_loadout_c(layout, seed2)
    c_s2_b = _run_seeded_loadout_c(layout, seed2)

    asm_s1_a = _run_seeded_loadout_asm(seed1)
    asm_s1_b = _run_seeded_loadout_asm(seed1)
    asm_s2 = _run_seeded_loadout_asm(seed2)

    rec.exact(
        f"C seed 0x{seed1:04X} reproducible (inventory + post-roll rng_state)",
        (c_s1_a.inventory, c_s1_a.rng_state),
        (c_s1_b.inventory, c_s1_b.rng_state),
        f"inv={list(c_s1_a.inventory)}, rng=0x{c_s1_a.rng_state:04X}",
    )
    rec.exact(
        f"C seed 0x{seed2:04X} reproducible (inventory + post-roll rng_state)",
        (c_s2_a.inventory, c_s2_a.rng_state),
        (c_s2_b.inventory, c_s2_b.rng_state),
        f"inv={list(c_s2_a.inventory)}, rng=0x{c_s2_a.rng_state:04X}",
    )
    rec.exact(
        f"ASM oracle seed 0x{seed1:04X} reproducible (WRAM $C011-$C012)",
        (asm_s1_a.inventory, asm_s1_a.rng_state),
        (asm_s1_b.inventory, asm_s1_b.rng_state),
        f"inv={list(asm_s1_a.inventory)}, rng=0x{asm_s1_a.rng_state:04X}",
    )
    rec.invariant(
        "C RNG advances and responds to seed changes",
        c_s1_a.rng_state != seed1 and c_s1_a.rng_state != c_s2_a.rng_state,
        f"post(0x{seed1:04X})=0x{c_s1_a.rng_state:04X}, post(0x{seed2:04X})=0x{c_s2_a.rng_state:04X}",
    )
    rec.invariant(
        "ASM oracle RNG advances and responds to seed changes",
        asm_s1_a.rng_state != seed1 and asm_s1_a.rng_state != asm_s2.rng_state,
        f"post(0x{seed1:04X})=0x{asm_s1_a.rng_state:04X}, post(0x{seed2:04X})=0x{asm_s2.rng_state:04X}",
    )
    rec.invariant(
        "Slot 0 == Heal (0x01) and 4 non-zero slots across both seeds (ASM & C)",
        all(
            snap.inventory[0] == 0x01 and all(x != 0 for x in snap.inventory)
            for snap in (c_s1_a, c_s2_a, asm_s1_a, asm_s2)
        ),
        "known discrepancy: slots 1-3 pool parity vs ASM deferred to Step 3.4",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Differential oracle verification for Step 3.1.")
    parser.add_argument("--seed", type=parse_seed, default=0x1991, help="uint16 RNG seed (default: 0x1991)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    layout = th.GameModelLayout.load()
    print(
        f"Resolved _g_game=0x{layout.base_addr:04X} via _g_model_layout v{layout.version} "
        f"(sizeof(GameModel)={layout.struct_size}B, {len(layout.offsets)} fields)"
    )

    rec = th.CheckRecorder("step3_1_oracle_diff")
    scenario_1_monster_flow(layout, args.out, rec)
    scenario_2_all_quests_and_fairy_key(layout, args.out, rec)
    scenario_3_deterministic_rng(layout, args.seed, rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
