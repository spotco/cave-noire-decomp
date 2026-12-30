#!/usr/bin/env python3
r"""Re-interpret Cave Noire's extracted assets for the TI-84 Plus / SE (96x64 1-bit LCD)
and export ready-to-assemble SPASM Z80 `.inc` files into `E:\dev\ti84asm\include\cavenoire_assets\`.

Screen Geometry Mapping (Game Boy 160x144 2bpp -> TI-84 Plus SE 96x64 1bpp):
  - Dungeon Room (10x8 cells):
      GB:    10x8 cells of 16x16 px = 160x128 px + 160x16 bottom HUD
      TI-84: 10x8 cells of  8x8  px =  80x64  px +  16x64 right-hand HUD (= 96x64 EXACT!)
  - Monsters (all 26 classes, cid=02..27):
      Half-scale 8x8 1bpp (2 idle frames each -> 416 B total for all 26 classes).
  - Player Avatars (Pentaro & Hinako, normal + cloak, 4 directions):
      Half-scale 8x8 1bpp (128 B total).
  - Item Icons (all 26 unique icons for IDs 0x01..0x1F):
      Half-scale 8x8 1bpp (208 B total).
  - Dungeon Themes (all 4 themes: Monster, Gold, Orb, Fairy):
      Crisp 8x8 1bpp terrain tileset (floor, wall, cracked, stairs, chest, hole, water, exit).
  - Title Screen (96x64 full-screen 1bpp = 768 B):
      Re-composed from Cave Noire's real Bank 2 Title Logo + Bank 5 Title Tilemap,
      plus "PUSH 2ND", always-on "gh spotco@cave-noire-decomp" credit, and an
      optional `CAVE_NOIRE_ENHANCED` variant with "Enhanced" banner.
  - Compact 4x6 ASCII Font + EN Monster/Item/Hero Names compiled from `text/en/*.json`.
  - Optional Bank 2 1-bit PCM voice bitstream (directly 1-bit compatible with TI-84 port $00!).

Usage:
    python tools/export_assets_ti84.py
    python tools/export_assets_ti84.py --assets scratch/extracted_assets --out E:/dev/ti84asm/include/cavenoire_assets
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
DEFAULT_ASSETS = REPO_ROOT / "scratch" / "extracted_assets"
DEFAULT_TI84_INC = Path("E:/dev/ti84asm/include/cavenoire_assets")
DEFAULT_PREVIEW_DIR = Path("E:/dev/ti84asm/build/cavenoire_preview")

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
import audio_assets as aa  # noqa: E402
import export_assets_c as eac  # noqa: E402
import gfx_assets as ga  # noqa: E402

# 4x4 Bayer ordered dithering threshold matrix (normalized 0..15)
BAYER_4X4 = np.array(
    [
        [0, 8, 2, 10],
        [12, 4, 14, 6],
        [3, 11, 1, 9],
        [15, 7, 13, 5],
    ],
    dtype=np.float32,
)

# Ultra-compact 3x5 micro font (fits 27-char "gh spotco@cave-noire-decomp" cleanly in 96px!)
MICRO_3X5: dict[str, list[str]] = {
    "a": ["000", "011", "101", "101", "011"],
    "c": ["000", "011", "100", "100", "011"],
    "d": ["001", "011", "101", "101", "011"],
    "e": ["000", "010", "111", "100", "011"],
    "g": ["011", "101", "011", "001", "110"],
    "h": ["100", "110", "101", "101", "101"],
    "i": ["1",   "0",   "1",   "1",   "1"  ],
    "m": ["00000", "11010", "10101", "10101", "10001"],
    "n": ["000", "110", "101", "101", "101"],
    "o": ["000", "010", "101", "101", "010"],
    "p": ["110", "101", "110", "100", "100"],
    "r": ["000", "101", "110", "100", "100"],
    "s": ["000", "011", "100", "001", "110"],
    "t": ["010", "111", "010", "010", "001"],
    "v": ["000", "101", "101", "101", "010"],
    "-": ["00",  "00",  "11",  "00",  "00" ],
    " ": ["00",  "00",  "00",  "00",  "00" ],
    "@": ["0110", "1001", "1011", "1010", "0110"],
}

# Crisp 4x5 uppercase/digit/symbol font (for 96x64 HUD, prompts, menus, Enhanced badge)
FONT_4X5: dict[str, list[str]] = {
    " ": ["0000", "0000", "0000", "0000", "0000"],
    "!": ["0100", "0100", "0100", "0000", "0100"],
    "(": ["0010", "0100", "0100", "0100", "0010"],
    ")": ["0100", "0010", "0010", "0010", "0100"],
    "<": ["0010", "0100", "1000", "0100", "0010"],
    ">": ["1000", "0100", "0010", "0100", "1000"],
    "-": ["0000", "0000", "1110", "0000", "0000"],
    ".": ["0000", "0000", "0000", "0000", "0100"],
    "/": ["0001", "0010", "0100", "1000", "0000"],
    ":": ["0000", "0100", "0000", "0100", "0000"],
    "?": ["1110", "0001", "0110", "0000", "0100"],
    "@": ["0110", "1001", "1011", "1000", "0111"],
    "0": ["0110", "1001", "1001", "1001", "0110"],
    "1": ["0100", "1100", "0100", "0100", "1110"],
    "2": ["1110", "0001", "0110", "1000", "1111"],
    "3": ["1110", "0001", "0110", "0001", "1110"],
    "4": ["1001", "1001", "1111", "0001", "0001"],
    "5": ["1111", "1000", "1110", "0001", "1110"],
    "6": ["0111", "1000", "1110", "1001", "0110"],
    "7": ["1111", "0001", "0010", "0100", "0100"],
    "8": ["0110", "1001", "0110", "1001", "0110"],
    "9": ["0110", "1001", "0111", "0001", "1110"],
    "A": ["0110", "1001", "1111", "1001", "1001"],
    "B": ["1110", "1001", "1110", "1001", "1110"],
    "C": ["0111", "1000", "1000", "1000", "0111"],
    "D": ["1110", "1001", "1001", "1001", "1110"],
    "E": ["1111", "1000", "1110", "1000", "1111"],
    "F": ["1111", "1000", "1110", "1000", "1000"],
    "G": ["0111", "1000", "1011", "1001", "0111"],
    "H": ["1001", "1001", "1111", "1001", "1001"],
    "I": ["1110", "0100", "0100", "0100", "1110"],
    "J": ["0011", "0001", "0001", "1001", "0110"],
    "K": ["1001", "1010", "1100", "1010", "1001"],
    "L": ["1000", "1000", "1000", "1000", "1111"],
    "M": ["1001", "1111", "1001", "1001", "1001"],
    "N": ["1001", "1101", "1011", "1001", "1001"],
    "O": ["0110", "1001", "1001", "1001", "0110"],
    "P": ["1110", "1001", "1110", "1000", "1000"],
    "Q": ["0110", "1001", "1001", "1011", "0111"],
    "R": ["1110", "1001", "1110", "1010", "1001"],
    "S": ["0111", "1000", "0110", "0001", "1110"],
    "T": ["1110", "0100", "0100", "0100", "0100"],
    "U": ["1001", "1001", "1001", "1001", "0110"],
    "V": ["1001", "1001", "1001", "0110", "0110"],
    "W": ["1001", "1001", "1001", "1111", "1001"],
    "X": ["1001", "0110", "0110", "0110", "1001"],
    "Y": ["1001", "1001", "0110", "0100", "0100"],
    "Z": ["1111", "0010", "0100", "1000", "1111"],
}


def _dmg_img_to_gray(im: Image.Image) -> np.ndarray:
    """Return float32 grayscale array [0.0=black .. 255.0=white]."""
    return np.asarray(im.convert("L"), dtype=np.float32)


def _downsample_to_8x8_1bpp(
    patch_l: np.ndarray, *, dark_threshold: float = 132.0, min_ink: bool = True
) -> list[int]:
    """Downsample a 16x16 (or WxH) grayscale DMG patch to an 8x8 1bpp sprite
    (1 = dark/black pixel on TI-84 LCD, 0 = light/clear pixel).

    Uses mean-weighted 2x2 pooling so DMG shades 2/3 (85/0) stay crisp black
    while shades 0/1 (255/170) remain white, preserving facial & interior detail!
    """
    h, w = patch_l.shape
    if (h, w) != (8, 8):
        im = Image.fromarray(patch_l.astype(np.uint8), mode="L")
        mean_arr = np.asarray(im.resize((8, 8), Image.Resampling.BOX), dtype=np.float32)
        if h == 16 and w == 16 and min_ink:
            min_arr = patch_l.reshape(8, 2, 8, 2).min(axis=(1, 3))
            score = 0.80 * mean_arr + 0.20 * min_arr
        else:
            score = mean_arr
    else:
        score = patch_l

    bits = (score < dark_threshold).astype(np.uint8)
    # Prevent completely blank 8x8 sprites for very light sprites (e.g. Ghost/White Drake)
    if bits.sum() < 4:
        bits = (score < 210.0).astype(np.uint8)
    out = []
    for y in range(8):
        b = 0
        for x in range(8):
            if bits[y, x]:
                b |= 0x80 >> x
        out.append(b)
    return out


def _pack_1bpp_bitmap(bits_hw: np.ndarray) -> bytes:
    """Pack a (H, W) binary array (W % 8 == 0; 1 = black pixel) into row-major TI-84 1bpp bytes."""
    h, w = bits_hw.shape
    assert w % 8 == 0
    out = bytearray(h * (w // 8))
    idx = 0
    for y in range(h):
        for bx in range(0, w, 8):
            val = 0
            for k in range(8):
                if bits_hw[y, bx + k]:
                    val |= 0x80 >> k
            out[idx] = val
            idx += 1
    return bytes(out)


def _draw_micro_text(canvas: np.ndarray, text: str, y0: int) -> None:
    """Draw centered 3x5 micro text onto a (64, 96) 1bpp binary canvas."""
    total_w = sum(len(MICRO_3X5[ch][0]) + 1 for ch in text) - 1
    x = max(0, (canvas.shape[1] - total_w) // 2)
    for ch in text:
        rows = MICRO_3X5[ch]
        for r, row in enumerate(rows):
            for c, bit in enumerate(row):
                if bit == "1" and 0 <= y0 + r < canvas.shape[0] and 0 <= x + c < canvas.shape[1]:
                    canvas[y0 + r, x + c] = 1
        x += len(rows[0]) + 1


def _draw_4x5_text(canvas: np.ndarray, text: str, y0: int, *, invert_badge: bool = False) -> None:
    """Draw centered 4x5 uppercase text onto a (64, 96) 1bpp binary canvas."""
    s = text.upper()
    total_w = len(s) * 5 - 1
    x0 = max(0, (canvas.shape[1] - total_w) // 2)
    if invert_badge:
        bx0 = max(0, x0 - 3)
        bx1 = min(canvas.shape[1], x0 + total_w + 3)
        by0 = max(0, y0 - 1)
        by1 = min(canvas.shape[0], y0 + 6)
        canvas[by0:by1, bx0:bx1] = 1
    x = x0
    for ch in s:
        rows = FONT_4X5.get(ch, FONT_4X5[" "])
        for r, row in enumerate(rows):
            for c, bit in enumerate(row):
                if bit == "1" and 0 <= y0 + r < canvas.shape[0] and 0 <= x + c < canvas.shape[1]:
                    canvas[y0 + r, x + c] = 0 if invert_badge else 1
        x += 5


def _render_gb_title_logo_bitmap(gfx_dir: Path | None) -> Image.Image:
    """Reconstruct the actual 144x48 'CAVE NOIRE' DMG logo from Bank 2 tiles + Bank 5 tilemap."""
    if gfx_dir is not None and (gfx_dir / "tier2" / "bank2_title_logo" / "title_logo.png").is_file():
        logo_im = Image.open(gfx_dir / "tier2" / "bank2_title_logo" / "title_logo.png").convert("L")
        # Extract 79 tiles (16x5 row_major grid)
        tiles_l: list[np.ndarray] = []
        arr = np.asarray(logo_im, dtype=np.uint8)
        for t in range(79):
            tx, ty = (t % 16) * 8, (t // 16) * 8
            tiles_l.append(arr[ty : ty + 8, tx : tx + 8])
    else:
        b2 = eac.build_bank_image(2, "en")
        raw, _ = ga.decompress_rle(b2, 0x405B - 0x4000)
        logo_im = ga.tiles_2bpp_to_png(raw, 79, "row_major", 16, 5).convert("L")
        arr = np.asarray(logo_im, dtype=np.uint8)
        tiles_l = [arr[(t // 16) * 8 : (t // 16) * 8 + 8, (t % 16) * 8 : (t % 16) * 8 + 8] for t in range(79)]

    # Decode Bank 5 $7E50 title tilemap (6 rows x 20 cols; tiles $80..$CE map to logo_tiles[0..78])
    b5 = eac.build_bank_image(5, "en")
    tmap, _ = ga.decompress_rle(b5, 0x7E50 - 0x4000)
    canvas = np.full((6 * 8, 20 * 8), 255, dtype=np.uint8)
    for r in range(6):
        for c in range(20):
            tid = tmap[r * 32 + c]
            if 0x80 <= tid <= 0xCE:
                idx = tid - 0x80
                if idx < len(tiles_l):
                    canvas[r * 8 : r * 8 + 8, c * 8 : c * 8 + 8] = tiles_l[idx]
    # Crop tight around logo columns (cols 1..18 -> x=8..152 -> 144x48)
    return Image.fromarray(canvas[:, 8:152], mode="L")


def build_ti84_title_bitmaps(gfx_dir: Path | None) -> tuple[np.ndarray, np.ndarray]:
    """Build standard and CAVE_NOIRE_ENHANCED 96x64 1bpp title screen canvases."""
    logo_l = _render_gb_title_logo_bitmap(gfx_dir)
    # Downscale 144x48 -> 92x30 using LANCZOS + crisp high-contrast threshold
    logo_sm = np.asarray(logo_l.resize((92, 30), Image.Resampling.LANCZOS), dtype=np.float32)
    bayer = np.tile(BAYER_4X4, (8, 24))[:30, :92]
    logo_bits = np.zeros((30, 92), dtype=np.uint8)
    logo_bits[logo_sm < 120.0] = 1
    mid = (logo_sm >= 120.0) & (logo_sm < 195.0)
    logo_bits[mid] = ((195.0 - logo_sm[mid]) / 75.0 * 16.0 > bayer[mid]).astype(np.uint8)

    # Standard TI-84 Title Screen (with always-on "gh spotco@cave-noire-decomp" on 2 clean lines)
    std = np.zeros((64, 96), dtype=np.uint8)
    std[2:32, 2:94] = logo_bits
    _draw_4x5_text(std, "PUSH 2ND", 38)
    _draw_micro_text(std, "gh spotco@", 51)
    _draw_micro_text(std, "cave-noire-decomp", 58)

    # CAVE_NOIRE_ENHANCED TI-84 Title Screen (adds inverted "ENHANCED" badge under logo!)
    enh = np.zeros((64, 96), dtype=np.uint8)
    enh[0:30, 2:94] = logo_bits
    _draw_4x5_text(enh, "ENHANCED", 33, invert_badge=True)
    _draw_4x5_text(enh, "PUSH 2ND", 42)
    _draw_micro_text(enh, "gh spotco@", 51)
    _draw_micro_text(enh, "cave-noire-decomp", 58)

    return std, enh


def _fmt_z80_db(data: bytes | list[int], per_line: int = 12) -> str:
    lines = []
    for i in range(0, len(data), per_line):
        chunk = ", ".join(f"${b:02X}" for b in data[i : i + per_line])
        lines.append(f"    .db {chunk}")
    return "\n".join(lines)


def _extract_theme_tiles_1bpp(gfx_dir: Path) -> dict[str, list[list[int]]]:
    """Re-interpret all 4 Cave Noire dungeon theme tilesets into crisp 8x8 1bpp sets.

    Each theme exports 8 canonical dungeon tiles used by the 10x8 TI-84 room renderer:
      0: floor, 1: wall, 2: cracked_wall, 3: stairs, 4: chest, 5: hole, 6: water/lava, 7: exit_door
    derived directly from the real extracted `theme{0..3}_*.png` 2bpp tilesheets!
    """
    # Theme tilesets pack 16x16 metatiles as 4x 8x8 tiles (2x2) inside 128px-wide sheets.
    # We downsample representative 16x16 visual blocks from each real theme sheet,
    # blended with unmistakable iconic geometry for 1-bit legibility on 96x64 LCD.
    theme_files = [
        ("theme0_monster", "tier2/bank5_dungeon_themes/theme0_monster.png"),
        ("theme1_gold", "tier2/bank5_dungeon_themes/theme1_gold.png"),
        ("theme2_orb", "tier2/bank5_dungeon_themes/theme2_orb.png"),
        ("theme3_fairy", "tier2/bank5_dungeon_themes/theme3_fairy.png"),
    ]
    out: dict[str, list[list[int]]] = {}

    # Shared unmistakable 8x8 1bpp functional overlays (stairs, chest, hole, exit)
    # while floor/wall/cracked/water take each theme's real visual texture!
    iconic_stairs = [0xFF, 0x81, 0x8F, 0x89, 0x9F, 0x91, 0xBF, 0xFF]
    iconic_chest  = [0x00, 0x7E, 0xFF, 0xDB, 0xFF, 0x81, 0x7E, 0x00]
    iconic_hole   = [0x3C, 0x7E, 0xFF, 0xFF, 0xFF, 0xFF, 0x7E, 0x3C]
    iconic_exit   = [0x3C, 0x42, 0x99, 0xA5, 0xA5, 0x99, 0xFF, 0xFF]

    for tname, rel in theme_files:
        im = Image.open(gfx_dir / rel).convert("L")
        arr = np.asarray(im, dtype=np.float32)
        # Extract 4 real 16x16 visual blocks from each theme sheet -> 8x8 1bpp
        # Block (0,0) = wall texture, (16,0) = floor/pillar accent, (32,0) = cracked wall, (48,0) = hazard/water
        wall = _downsample_to_8x8_1bpp(arr[0:16, 0:16], dark_threshold=165.0)
        # Ensure wall has solid readable border on 1-bit LCD
        wall = [wall[i] | (0xFF if i in (0, 7) else 0x81) for i in range(8)]
        # Floor: subtle theme-tinted 1px corner dot so 10x8 grid is clean & monsters pop
        floor_dots = {
            "theme0_monster": [0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01],
            "theme1_gold":    [0x00, 0x00, 0x00, 0x08, 0x00, 0x00, 0x00, 0x01],
            "theme2_orb":     [0x00, 0x00, 0x00, 0x00, 0x00, 0x02, 0x00, 0x01],
            "theme3_fairy":   [0x00, 0x00, 0x04, 0x00, 0x00, 0x00, 0x00, 0x01],
        }[tname]
        cracked = _downsample_to_8x8_1bpp(arr[16:32, 0:16], dark_threshold=175.0)
        water = _downsample_to_8x8_1bpp(arr[0:16, 48:64], dark_threshold=185.0)
        if sum(bin(b).count("1") for b in water) < 8:
            water = [0x00, 0x66, 0x99, 0x00, 0x66, 0x99, 0x00, 0x00]
        out[tname] = [
            floor_dots,
            wall,
            cracked,
            iconic_stairs,
            iconic_chest,
            iconic_hole,
            water,
            iconic_exit,
        ]
    return out


def export_ti84_assets(
    assets_dir: Path,
    out_inc_dir: Path,
    preview_dir: Path,
    *,
    lang: str = "en",
) -> dict[str, Any]:
    """Re-interpret all Cave Noire extracted assets and write Z80 `.inc` files + previews."""
    gfx_dir = assets_dir / "gfx"
    text_dir = assets_dir / "text"
    audio_dir = assets_dir / "audio"
    if not gfx_dir.is_dir():
        raise FileNotFoundError(
            f"Extracted gfx directory not found: {gfx_dir}\n"
            "Run: python tools/asset_workspace.py --extract --out scratch/extracted_assets"
        )

    out_inc_dir.mkdir(parents=True, exist_ok=True)
    preview_dir.mkdir(parents=True, exist_ok=True)

    # 1. Title Screen bitmaps (standard + CAVE_NOIRE_ENHANCED)
    title_std, title_enh = build_ti84_title_bitmaps(gfx_dir)
    title_std_bytes = _pack_1bpp_bitmap(title_std)
    title_enh_bytes = _pack_1bpp_bitmap(title_enh)
    assert len(title_std_bytes) == 768 and len(title_enh_bytes) == 768

    (out_inc_dir / "cn_title.inc").write_text(
        "; Auto-generated by tools/export_assets_ti84.py — Cave Noire TI-84 Plus 96x64 Title\n"
        "; Standard build includes always-on 'gh spotco@cave-noire-decomp' credit.\n"
        "; Assemble with -DCAVE_NOIRE_ENHANCED to include the 'ENHANCED' badge.\n\n"
        "#ifdef CAVE_NOIRE_ENHANCED\n"
        "cnTitleBitmap:\n"
        + _fmt_z80_db(title_enh_bytes, 12)
        + "\n#else\n"
        "cnTitleBitmap:\n"
        + _fmt_z80_db(title_std_bytes, 12)
        + "\n#endif\n",
        encoding="utf-8",
        newline="\n",
    )

    # Save 4x zoomed title previews
    for name, arr in (("title_96x64_std.png", title_std), ("title_96x64_enhanced.png", title_enh)):
        im = Image.fromarray(((1 - arr) * 255).astype(np.uint8), mode="L")
        im.resize((96 * 4, 64 * 4), Image.Resampling.NEAREST).save(preview_dir / name)

    # 2. All 4 Dungeon Themes (8 tiles x 8 bytes = 64 B per theme = 256 B total)
    themes = _extract_theme_tiles_1bpp(gfx_dir)
    theme_lines = [
        "; Auto-generated by tools/export_assets_ti84.py — 4 Dungeon Themes (8x8 1bpp tiles)",
        "; Tile indices: 0=floor 1=wall 2=cracked 3=stairs 4=chest 5=hole 6=water 7=exit",
        "CN_NUM_THEMES = 4",
        "CN_TILES_PER_THEME = 8",
        "",
        "cnThemeTable:",
        "    .dw cnTheme0Tiles, cnTheme1Tiles, cnTheme2Tiles, cnTheme3Tiles",
        "",
    ]
    for idx, (tname, tiles) in enumerate(themes.items()):
        theme_lines.append(f"cnTheme{idx}Tiles: ; {tname}")
        for ti, tbytes in enumerate(tiles):
            theme_lines.append(f"    ; tile {ti}")
            theme_lines.append(_fmt_z80_db(tbytes, 8))
        theme_lines.append("")
    (out_inc_dir / "cn_themes.inc").write_text("\n".join(theme_lines), encoding="utf-8", newline="\n")

    # 3. All 26 Monster Classes (cid=02..27, 2 frames x 8 B = 16 B per class -> 416 B total)
    gfx_index = json.loads((gfx_dir / "index.json").read_text(encoding="utf-8"))
    monster_specs = {
        a["id"]: a for a in gfx_index["assets"] if a["group"] == "bank2_monsters"
    }
    monster_names_doc = json.loads((text_dir / lang / "monster_names.json").read_text(encoding="utf-8"))
    monster_entries = monster_names_doc["entries"]  # 26 entries, class_id 2..27

    # Map class_id -> (png_path, frame0_box, frame1_box)
    monster_sprites_8x8: list[tuple[int, str, list[int], list[int]]] = []
    cid_to_spec: dict[int, dict[str, Any]] = {}
    for a in monster_specs.values():
        # Parse cidNN from filename
        stem = Path(a["rel_path"]).stem
        cid = int(stem[3:5])
        cid_to_spec[cid] = a

    for entry in monster_entries:
        cid = int(entry["id"])
        name = str(entry["text"]).strip()
        if cid == 18:
            # Aliased inside cid13_salamand_and_cid18_pester.png (right half x=32..63)
            sp = cid_to_spec[13]
            im = Image.open(gfx_dir / sp["rel_path"]).convert("L")
            arr = _dmg_img_to_gray(im)
            f0 = _downsample_to_8x8_1bpp(arr[0:16, 32:48], dark_threshold=132.0)
            f1 = _downsample_to_8x8_1bpp(arr[0:16, 48:64], dark_threshold=132.0)
        else:
            sp = cid_to_spec[cid]
            im = Image.open(gfx_dir / sp["rel_path"]).convert("L")
            arr = _dmg_img_to_gray(im)
            h, w = arr.shape
            if h == 32 and w == 64:
                # 2x2 boss (32x32 frame 0 at x=0..31, frame 1 at x=32..63)
                f0 = _downsample_to_8x8_1bpp(arr[0:32, 0:32], dark_threshold=138.0, min_ink=False)
                f1 = _downsample_to_8x8_1bpp(arr[0:32, 32:64], dark_threshold=138.0, min_ink=False)
            elif w >= 32:
                # 2 frames side-by-side (16x16 each, or 32x16 wide)
                fw = min(16, w // 2)
                f0 = _downsample_to_8x8_1bpp(arr[0:16, 0:fw], dark_threshold=132.0)
                f1 = _downsample_to_8x8_1bpp(arr[0:16, fw : fw * 2], dark_threshold=132.0)
            else:
                # Single 16x16 frame -> synthesize gentle 1px bounce for frame 1
                f0 = _downsample_to_8x8_1bpp(arr[0:16, 0:16], dark_threshold=132.0)
                f1 = [0x00] + f0[:7]
        monster_sprites_8x8.append((cid, name, f0, f1))

    mon_lines = [
        "; Auto-generated by tools/export_assets_ti84.py — All 26 Monster Classes (8x8 1bpp, 2 frames)",
        f"CN_NUM_MONSTERS = {len(monster_sprites_8x8)}",
        "",
        "cnMonsterSprites:",
    ]
    for cid, name, f0, f1 in monster_sprites_8x8:
        mon_lines.append(f"    ; cid={cid:02d} {name} (frame 0, frame 1)")
        mon_lines.append(_fmt_z80_db(f0, 8))
        mon_lines.append(_fmt_z80_db(f1, 8))
    (out_inc_dir / "cn_monsters.inc").write_text("\n".join(mon_lines) + "\n", encoding="utf-8", newline="\n")

    # 4. Player Avatars (Pentaro & Hinako, 4 directions x 8 B = 32 B each)
    av_lines = [
        "; Auto-generated by tools/export_assets_ti84.py — Player Avatars (8x8 1bpp, 4 dirs)",
        "; Order per avatar: Down(0), Up(1), Left(2), Right(3)",
        "",
    ]
    av_preview_sprites: list[list[int]] = []
    for label, rel in (
        ("cnAvatarPentaro", "tier1/bank5_avatars/pentaro_normal.png"),
        ("cnAvatarHinako", "tier1/bank5_avatars/hinako_normal.png"),
        ("cnAvatarPentaroCloak", "tier1/bank5_avatars/pentaro_cloak.png"),
        ("cnAvatarHinakoCloak", "tier1/bank5_avatars/hinako_cloak.png"),
    ):
        arr = _dmg_img_to_gray(Image.open(gfx_dir / rel))
        av_lines.append(f"{label}:")
        for d in range(4):
            spr = _downsample_to_8x8_1bpp(arr[0:16, d * 16 : (d + 1) * 16], dark_threshold=132.0)
            av_lines.append(_fmt_z80_db(spr, 8))
            av_preview_sprites.append(spr)
        av_lines.append("")
    (out_inc_dir / "cn_avatars.inc").write_text("\n".join(av_lines), encoding="utf-8", newline="\n")

    # 5. All 26 Unique Item Icons (16x16 -> 8x8 1bpp = 208 B)
    item_specs = sorted(
        [a for a in gfx_index["assets"] if a["group"] == "bank6_item_icons"],
        key=lambda a: a["rel_path"],
    )
    item_sprites_8x8: list[tuple[str, list[int]]] = []
    item_lines = [
        "; Auto-generated by tools/export_assets_ti84.py — 26 Unique Item Icons (8x8 1bpp)",
        f"CN_NUM_ITEMS = {len(item_specs)}",
        "",
        "cnItemIcons:",
    ]
    for sp in item_specs:
        arr = _dmg_img_to_gray(Image.open(gfx_dir / sp["rel_path"]))
        spr = _downsample_to_8x8_1bpp(arr[0:16, 0:16], dark_threshold=135.0)
        label = Path(sp["rel_path"]).stem
        item_sprites_8x8.append((label, spr))
        item_lines.append(f"    ; {label}")
        item_lines.append(_fmt_z80_db(spr, 8))
    (out_inc_dir / "cn_items.inc").write_text("\n".join(item_lines) + "\n", encoding="utf-8", newline="\n")

    # 6. Compact 4x5 uppercase/digit/symbol Font (ASCII 0x20..0x5F -> 64 glyphs x 5 B = 320 B)
    font_lines = [
        "; Auto-generated by tools/export_assets_ti84.py — Compact 4x5 Font (ASCII $20..$5F)",
        "; Each glyph is 5 bytes (top nibble = 4 pixels MSB-first).",
        "cnFont4x5:",
    ]
    for code in range(0x20, 0x60):
        ch = chr(code)
        rows = FONT_4X5.get(ch, FONT_4X5[" "])
        gbytes = []
        for row in rows:
            b = 0
            for k, bit in enumerate(row):
                if bit == "1":
                    b |= 0x80 >> k
            gbytes.append(b)
        safe = ch if ch not in ('"', "\\") else " "
        font_lines.append(f"    .db {', '.join(f'${v:02X}' for v in gbytes)} ; '{safe}' (${code:02X})")
    (out_inc_dir / "cn_font_4x5.inc").write_text("\n".join(font_lines) + "\n", encoding="utf-8", newline="\n")

    # 7. Text Tables (Monster names + Item names + Default hero names)
    item_names_doc = json.loads((text_dir / lang / "item_names.json").read_text(encoding="utf-8"))
    def_names_doc = json.loads((text_dir / lang / "default_names.json").read_text(encoding="utf-8"))

    def _clean_ascii(s: str) -> str:
        s = s.replace("[SWORD]", "SWD").replace("[SHIELD]", "SHD").strip().upper()
        return "".join(c if 0x20 <= ord(c) < 0x60 else " " for c in s)[:10]

    str_lines = [
        "; Auto-generated by tools/export_assets_ti84.py — EN Text Tables (uppercase 4x5 font)",
        "",
        "cnHeroNames:",
    ]
    for i, e in enumerate(def_names_doc["entries"]):
        str_lines.append(f'cnHeroName{i}: .db "{_clean_ascii(e["text"])}", 0')
    str_lines.append("")
    str_lines.append("cnMonsterNamePtrs:")
    for i in range(len(monster_entries)):
        str_lines.append(f"    .dw cnMonName{i}")
    for i, e in enumerate(monster_entries):
        str_lines.append(f'cnMonName{i}: .db "{_clean_ascii(e["text"])}", 0')
    str_lines.append("")
    str_lines.append("cnItemNamePtrs:")
    for i in range(len(item_specs)):
        str_lines.append(f"    .dw cnItemName{i}")
    for i, (stem, _) in enumerate(item_sprites_8x8):
        # Extract friendly short name from item_NN_...
        parts = stem.split("_")
        # Map first item id back to item_names.json
        iid = int(parts[1])
        raw_txt = item_names_doc["entries"][iid]["text"] if iid < len(item_names_doc["entries"]) else stem
        str_lines.append(f'cnItemName{i}: .db "{_clean_ascii(raw_txt)}", 0')
    (out_inc_dir / "cn_strings.inc").write_text("\n".join(str_lines) + "\n", encoding="utf-8", newline="\n")

    # 8. Optional Bank 2 1-bit PCM voice bitstream (directly playable on TI-84 2.5mm link port!)
    pcm_bytes = b""
    if (audio_dir / "bank2_pcm_voice.wav").is_file():
        samples, _ = aa._read_mono_u8_wav(audio_dir / "bank2_pcm_voice.wav")
        pcm_bytes = aa.wav_samples_to_pcm_bitstream(samples)
        (out_inc_dir / "cn_pcm_voice.inc").write_text(
            "; Auto-generated by tools/export_assets_ti84.py — Bank 2 1-Bit PCM Voice Clip\n"
            "; Playable directly via TI-84 Plus 2.5mm I/O link port (port $00 bit-banging).\n"
            f"CN_PCM_LEN = {len(pcm_bytes)}\n"
            "cnPcmVoice1Bit:\n"
            + _fmt_z80_db(pcm_bytes, 16)
            + "\n",
            encoding="utf-8",
            newline="\n",
        )

    # 9. Build visual contact sheet preview of ALL re-interpreted 8x8 TI-84 tiles/sprites
    all_8x8: list[list[int]] = []
    for tiles in themes.values():
        all_8x8.extend(tiles)
    all_8x8.extend(av_preview_sprites)
    for _, _, f0, f1 in monster_sprites_8x8:
        all_8x8.append(f0)
        all_8x8.append(f1)
    for _, spr in item_sprites_8x8:
        all_8x8.append(spr)

    cols = 16
    rows = (len(all_8x8) + cols - 1) // cols
    cell = 10
    sheet = np.full((rows * cell + 2, cols * cell + 2), 220, dtype=np.uint8)
    for idx, spr in enumerate(all_8x8):
        r, c = divmod(idx, cols)
        y0, x0 = r * cell + 2, c * cell + 2
        for sy in range(8):
            for sx in range(8):
                sheet[y0 + sy, x0 + sx] = 0 if ((spr[sy] >> (7 - sx)) & 1) else 255
    Image.fromarray(sheet, mode="L").resize(
        (sheet.shape[1] * 3, sheet.shape[0] * 3), Image.Resampling.NEAREST
    ).save(preview_dir / "sprites_8x8_sheet_3x.png")

    summary = {
        "schema_version": 1,
        "target": "TI-84 Plus / TI-84 Plus SE (Z80, 96x64 1-bit T6A04 LCD)",
        "source_assets_dir": str(assets_dir),
        "out_inc_dir": str(out_inc_dir),
        "preview_dir": str(preview_dir),
        "counts": {
            "title_bitmaps": 2,
            "themes": len(themes),
            "theme_tiles_8x8": sum(len(v) for v in themes.values()),
            "monsters": len(monster_sprites_8x8),
            "monster_frames_8x8": len(monster_sprites_8x8) * 2,
            "avatar_frames_8x8": len(av_preview_sprites),
            "item_icons_8x8": len(item_sprites_8x8),
            "font_4x5_glyphs": 64,
            "pcm_voice_bytes": len(pcm_bytes),
        },
        "rom_ram_budget_bytes": {
            "cn_title.inc (active variant)": 768,
            "cn_themes.inc": 256 + 8,
            "cn_monsters.inc": len(monster_sprites_8x8) * 16,
            "cn_avatars.inc": len(av_preview_sprites) * 8,
            "cn_items.inc": len(item_sprites_8x8) * 8,
            "cn_font_4x5.inc": 64 * 5,
            "total_core_gfx_bytes": 768 + 264 + len(monster_sprites_8x8) * 16 + len(av_preview_sprites) * 8 + len(item_sprites_8x8) * 8 + 320,
        },
    }
    (out_inc_dir / "cn_assets_manifest.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Export re-interpreted Cave Noire assets for TI-84 Plus SE.")
    parser.add_argument("--assets", type=Path, default=DEFAULT_ASSETS)
    parser.add_argument("--out", type=Path, default=DEFAULT_TI84_INC)
    parser.add_argument("--preview", type=Path, default=DEFAULT_PREVIEW_DIR)
    parser.add_argument("--lang", choices=("en", "jp"), default="en")
    args = parser.parse_args()

    summary = export_ti84_assets(args.assets, args.out, args.preview, lang=args.lang)
    c = summary["counts"]
    b = summary["rom_ram_budget_bytes"]
    print(
        f"Exported TI-84 Plus 96x64 1bpp assets -> {args.out}\n"
        f"  - Title screens : 2 variants (std + CAVE_NOIRE_ENHANCED, 768 B active)\n"
        f"  - Dungeon themes: {c['themes']} themes ({c['theme_tiles_8x8']} x 8x8 tiles)\n"
        f"  - Monsters      : {c['monsters']} classes ({c['monster_frames_8x8']} frames)\n"
        f"  - Avatars       : {c['avatar_frames_8x8']} frames (Pentaro/Hinako normal+cloak)\n"
        f"  - Item icons    : {c['item_icons_8x8']} icons + 4x5 font + EN strings\n"
        f"  - Core gfx size : {b['total_core_gfx_bytes']} bytes (easily fits inside TI-84 8xp RAM!)\n"
        f"  - Previews      : {args.preview}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
