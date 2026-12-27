#!/usr/bin/env python3
"""Headless PyBoy verification for the Step 2 GBDK-2020 C ROM (c_src/cave_noire_c.gb).

Boots c_src/cave_noire_c.gb, cycles through all 5 ported English screens via
joypad input, saves 3x upscaled screenshots, and asserts every screen renders
distinct non-blank multi-shade graphics.

Usage:
    python tools/verify_c_step2.py [--out scratch/c_step2_screens]
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from pyboy import PyBoy

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ROM = REPO_ROOT / "c_src" / "cave_noire_c.gb"
DEFAULT_OUT = REPO_ROOT / "scratch" / "c_step2_screens"

SCREENS = [
    ("00_guild_menu.png", "Guild Menu (Bank 4 + Bank 6)"),
    ("01_quest_select.png", "Quest / Level Select Map (Bank 6)"),
    ("02_quest_confirm.png", "Quest Confirmation Scroll (Bank 6)"),
    ("03_name_entry.png", "Name Entry Grid + 8x16 EN Font (Bank 2 + Bank 5)"),
    ("04_konami_logo.png", "Konami Intro Logo (Bank 6)"),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rom", type=Path, default=DEFAULT_ROM)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    assert args.rom.exists(), f"C ROM not found: {args.rom} (run `cd c_src && make`)"
    args.out.mkdir(parents=True, exist_ok=True)

    seen_hashes: set[str] = set()
    pyboy = PyBoy(str(args.rom), window="null")
    try:
        # Advance past PyBoy's boot logo (~110 frames)
        for _ in range(150):
            pyboy.tick()

        for idx, (fname, label) in enumerate(SCREENS):
            img = pyboy.screen.image
            raw = img.tobytes()
            digest = hashlib.sha256(raw).hexdigest()[:12]
            colors = len(set(img.get_flattened_data()))

            assert colors >= 3, f"{fname} rendered only {colors} shade(s) (blank/broken)"
            assert digest not in seen_hashes, f"{fname} duplicated a previous screen!"
            seen_hashes.add(digest)

            img3 = img.resize((img.width * 3, img.height * 3), resample=0)
            out_path = args.out / fname
            img3.save(out_path)
            print(f"PASS [{idx}] {fname:22s} shades={colors} hash={digest} — {label}")

            if idx + 1 < len(SCREENS):
                pyboy.button_press("a")
                for _ in range(4):
                    pyboy.tick()
                pyboy.button_release("a")
                for _ in range(25):
                    pyboy.tick()
    finally:
        pyboy.stop(save=False)

    print(f"ALL {len(SCREENS)} C-RENDERED ENGLISH SCREENS VERIFIED ({args.out})")


if __name__ == "__main__":
    main()
