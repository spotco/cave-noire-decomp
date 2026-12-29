#!/usr/bin/env python3
"""Headless PyBoy SMOKE verification for C-rendered English screens (c_src/cave_noire_c.gb).

Assertion tier: SMOKE (visual liveness & distinct non-blank rendering) plus
EXACT scene-ID sanity checks via compile-time GameModelLayout introspection.
This script does NOT claim pixel-exact or behavioral equivalence against src/game.gb;
see tools/verify_c_step3_1.py for differential oracle assertions.

Navigates the interactive C menu flow to exercise all 7 ported English screens:
  00_title.png           - Konami Intro / Title (SCENE_TITLE)
  01_guild_menu.png      - Guild Menu (SCENE_GUILD)
  02_name_entry.png      - Name Entry Grid + 8x16 EN Font (SCENE_CONFIG_NAME)
  03_quest_select.png    - Quest / Level Select Map (SCENE_QUEST_SELECT)
  04_quest_confirm.png   - Quest Confirmation Scroll (SCENE_QUEST_CONFIRM)
  05_character_sheet.png - Character Sheet (SCENE_CHARACTER_SHEET)
  06_item_loadout.png    - Item Loadout (SCENE_ITEM_LOADOUT)

Usage:
    python tools/verify_c_step2.py [--out scratch/c_step2_screens]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_harness as th  # noqa: E402

DEFAULT_OUT = th.REPO_ROOT / "scratch" / "c_step2_screens"

SCREEN_PLAN = [
    ("00_title.png",           0, "Konami Intro / Title (Bank 6)",                      [("wait", 90), ("start", 6, 25)]),
    ("01_guild_menu.png",      1, "Guild Menu (Bank 4 + Bank 6)",                       [("start", 6, 25)]),
    ("02_name_entry.png",      3, "Name Entry Grid + 8x16 EN Font (Bank 2 + Bank 5)",   [("down", 6, 20), ("a", 6, 25), ("down", 6, 20), ("a", 6, 25), ("left", 6, 20), ("a", 6, 25), ("a", 6, 25)]),
    ("03_quest_select.png",    4, "Quest / Level Select Map (Bank 6)",                  [("left", 6, 15), ("up", 6, 15), ("a", 6, 25), ("a", 6, 25)]),
    ("04_quest_confirm.png",   6, "Quest Confirmation Scroll (Bank 6)",                 [("a", 6, 20), ("a", 6, 25)]),
    ("05_character_sheet.png", 7, "Character Sheet (Bank 6 + EN font)",                 [("a", 6, 25)]),
    ("06_item_loadout.png",    8, "Item Loadout (Bank 6 + 4 revealed items)",           [("a", 6, 25), ("wait", 220)]),
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke-test all 7 C-rendered English screens.")
    parser.add_argument("--rom", type=Path, default=th.C_ROM_PATH)
    parser.add_argument("--noi", type=Path, default=th.C_NOI_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    layout = th.GameModelLayout.load(args.rom, args.noi)
    args.out.mkdir(parents=True, exist_ok=True)
    rec = th.CheckRecorder("c_screen_smoke")
    seen_hashes: set[str] = set()

    print(
        f"Loaded _g_model_layout v{layout.version} "
        f"(base=0x{layout.base_addr:04X}, size={layout.struct_size}B)"
    )

    with th.RomSession(args.rom, name="C") as sess:
        for fname, exp_scene, label, steps in SCREEN_PLAN:
            sess.replay(steps)
            snap = th.extract_c_menu_state(sess, layout)
            rec.exact(
                f"{fname} scene",
                snap.scene_raw[0],
                exp_scene,
                f"{snap.scene_raw[1]}",
            )

            digest, shades = sess.capture_screen(args.out / fname)
            is_distinct = digest not in seen_hashes
            seen_hashes.add(digest)
            rec.smoke(
                f"{fname} rendered non-blank & distinct",
                shades >= 3 and is_distinct,
                f"shades={shades}, hash={digest}, {label}",
            )

    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
