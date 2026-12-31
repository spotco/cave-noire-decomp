#!/usr/bin/env python3
"""Compile crisp 1-bit PNG assets in ti84/assets/ (and ti84/build/scenes/) into:
  1. SPASM-ng Z80 `.inc` files in `ti84/gen/` (for Z80 ASM builds & preview.asm)
  2. Portable C99 `ti84/gen/cn_assets_ti84.c` matching `ti84/include/ti84_assets.h`
     (ready for SDCC `-mz80` TI-84 C builds & native desktop C99 tests!)

Calculates exact TI-84 Plus / SE RAM/ROM byte budgets for every asset table.
"""

from __future__ import annotations

import json
from pathlib import Path
from PIL import Image

TI84_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = TI84_DIR / "assets"
RAW_SCENES_DIR = TI84_DIR / "build" / "scenes"
GEN_DIR = TI84_DIR / "gen"


def pack_1bpp_png(png_path: Path) -> tuple[bytes, int, int]:
    im = Image.open(png_path).convert("L")
    w, h = im.size
    assert w % 8 == 0, f"Width must be multiple of 8 for 1bpp packing: {png_path} ({w}x{h})"
    px = im.load()
    out = bytearray()
    for y in range(h):
        for bx in range(0, w, 8):
            val = 0
            for k in range(8):
                if px[bx + k, y] < 128:
                    val |= 0x80 >> k
            out.append(val)
    return bytes(out), w, h


def pack_strip_tiles(png_path: Path, tw: int, th: int) -> list[bytes]:
    im = Image.open(png_path).convert("L")
    w, h = im.size
    assert w % tw == 0 and h % th == 0 and tw % 8 == 0
    px = im.load()
    sprites: list[bytes] = []
    for ty in range(0, h, th):
        for tx in range(0, w, tw):
            buf = bytearray()
            for y in range(th):
                for bx in range(0, tw, 8):
                    val = 0
                    for k in range(8):
                        if px[tx + bx + k, ty + y] < 128:
                            val |= 0x80 >> k
                    buf.append(val)
            sprites.append(bytes(buf))
    return sprites


def fmt_db(data: bytes, per_line: int = 12) -> str:
    lines = []
    for i in range(0, len(data), per_line):
        chunk = ", ".join(f"${b:02X}" for b in data[i : i + per_line])
        lines.append(f"    .db {chunk}")
    return "\n".join(lines)


def fmt_c_bytes(data: bytes, indent: str = "    ", per_line: int = 16) -> str:
    lines = []
    for i in range(0, len(data), per_line):
        chunk = ", ".join(f"0x{b:02Xu}" if False else f"0x{b:02X}u" for b in data[i : i + per_line])
        suffix = "," if i + per_line < len(data) else ""
        lines.append(f"{indent}{chunk}{suffix}")
    return "\n".join(lines)


def build_all() -> dict[str, object]:
    GEN_DIR.mkdir(parents=True, exist_ok=True)
    catalog = json.loads((ASSETS_DIR / "catalog.json").read_text(encoding="utf-8"))
    budget: dict[str, int] = {}

    # 1. Dungeon Themes (4 themes x 16 tiles x 8 B = 512 B)
    theme_lines = ["; Auto-generated from ti84/assets/tiles/*.png", "CN_NUM_THEMES = 4", "CN_TILES_PER_THEME = 16", ""]
    theme_bytes_total = 0
    theme_lines.append("cnThemeTable:")
    theme_lines.append("    .dw cnTheme0Tiles, cnTheme1Tiles, cnTheme2Tiles, cnTheme3Tiles\n")
    all_themes_data: list[list[bytes]] = []
    for ti, tkey in enumerate(catalog["themes"]):
        tiles = pack_strip_tiles(ASSETS_DIR / "tiles" / f"{tkey}.png", 8, 8)
        all_themes_data.append(tiles)
        theme_lines.append(f"cnTheme{ti}Tiles: ; {tkey}")
        for idx, tb in enumerate(tiles):
            theme_lines.append(f"    ; {idx:02d} {catalog['tile_names'][idx]}")
            theme_lines.append(fmt_db(tb, 8))
            theme_bytes_total += len(tb)
        theme_lines.append("")
    (GEN_DIR / "cn_themes.inc").write_text("\n".join(theme_lines), encoding="utf-8", newline="\n")
    budget["cn_themes.inc"] = theme_bytes_total + 8

    # 2. Heroes (8x8 sprites + 16x16 loadout/portraits)
    h8 = pack_strip_tiles(ASSETS_DIR / "sprites" / "heroes_8x8.png", 8, 8)
    h16 = pack_strip_tiles(ASSETS_DIR / "sprites" / "heroes_16x16.png", 16, 16)
    h_lines = ["; Auto-generated from ti84/assets/sprites/heroes_*.png", "cnHeroes8x8:"]
    for sp in h8:
        h_lines.append(fmt_db(sp, 8))
    h_lines.append("\ncnHeroes16x16:")
    for sp in h16:
        h_lines.append(fmt_db(sp, 16))
    (GEN_DIR / "cn_heroes.inc").write_text("\n".join(h_lines) + "\n", encoding="utf-8", newline="\n")
    budget["cn_heroes.inc"] = sum(len(x) for x in h8) + sum(len(x) for x in h16)

    # 3. All 26 Monsters (true footprints: 1x1=8x8, 2x1=16x8, 1x2=8x16, 2x2=16x16, 2 frames each)
    m_lines = ["; Auto-generated from ti84/assets/sprites/monsters/*.png (true cell footprints)", ""]
    m_lines.append("cnMonsterMeta: ; w_cells, h_cells, ptr_frame0, ptr_frame1")
    for m in catalog["monsters"]:
        cid = m["cid"]
        m_lines.append(f"    .db {m['w_cells']}, {m['h_cells']}")
        m_lines.append(f"    .dw cnMon{cid:02d}F0, cnMon{cid:02d}F1")
    m_lines.append("")
    mon_bytes = len(catalog["monsters"]) * 6
    all_monsters_data: list[tuple[dict[str, object], bytes, bytes]] = []
    for m in catalog["monsters"]:
        cid = m["cid"]
        frames = pack_strip_tiles(ASSETS_DIR / "sprites" / "monsters" / m["file"], m["w_px"], m["h_px"])
        all_monsters_data.append((m, frames[0], frames[1]))
        m_lines.append(f"cnMon{cid:02d}F0: ; {m['name']} ({m['w_cells']}x{m['h_cells']})")
        m_lines.append(fmt_db(frames[0], max(8, m["w_px"] // 8 * 4)))
        m_lines.append(f"cnMon{cid:02d}F1:")
        m_lines.append(fmt_db(frames[1], max(8, m["w_px"] // 8 * 4)))
        mon_bytes += len(frames[0]) + len(frames[1])
    (GEN_DIR / "cn_monsters.inc").write_text("\n".join(m_lines) + "\n", encoding="utf-8", newline="\n")
    budget["cn_monsters.inc"] = mon_bytes

    # 4. All 27 Item Icons (8x8 = 216 B)
    items = pack_strip_tiles(ASSETS_DIR / "sprites" / "items_8x8.png", 8, 8)
    it_lines = ["; Auto-generated from ti84/assets/sprites/items_8x8.png", "cnItemIcons:"]
    for i, sp in enumerate(items):
        it_lines.append(f"    ; {i:02d} {catalog['items'][i]['name']}")
        it_lines.append(fmt_db(sp, 8))
    (GEN_DIR / "cn_items.inc").write_text("\n".join(it_lines) + "\n", encoding="utf-8", newline="\n")
    budget["cn_items.inc"] = sum(len(x) for x in items)

    # 5. Portable C99 Asset Tables (`ti84/gen/cn_assets_ti84.c` matching `ti84/include/ti84_assets.h`)
    c_lines = [
        "/* Auto-generated by ti84/tools/build_assets.py from ti84/assets/ — DO NOT EDIT. */",
        '#include "ti84_assets.h"',
        "",
        "const uint8_t cn_ti84_themes[CN_TI84_NUM_THEMES][CN_TI84_TILES_PER_THEME][8] = {",
    ]
    for ti, tiles in enumerate(all_themes_data):
        c_lines.append(f"    {{ /* {catalog['themes'][ti]} */")
        for idx, tb in enumerate(tiles):
            comma = "," if idx + 1 < len(tiles) else ""
            row_hex = ", ".join(f"0x{b:02X}u" for b in tb)
            c_lines.append(f"        {{ {row_hex} }}{comma} /* {catalog['tile_names'][idx]} */")
        t_comma = "," if ti + 1 < len(all_themes_data) else ""
        c_lines.append(f"    }}{t_comma}")
    c_lines.append("};\n")

    c_lines.append("const uint8_t cn_ti84_heroes_8x8[CN_TI84_HERO_8X8_COUNT][8] = {")
    for idx, sp in enumerate(h8):
        comma = "," if idx + 1 < len(h8) else ""
        row_hex = ", ".join(f"0x{b:02X}u" for b in sp)
        c_lines.append(f"    {{ {row_hex} }}{comma}")
    c_lines.append("};\n")

    c_lines.append("const uint8_t cn_ti84_heroes_16x16[CN_TI84_HERO_16X16_COUNT][32] = {")
    for idx, sp in enumerate(h16):
        comma = "," if idx + 1 < len(h16) else ""
        c_lines.append("    {")
        c_lines.append(fmt_c_bytes(sp, "        ", 16))
        c_lines.append(f"    }}{comma}")
    c_lines.append("};\n")

    c_lines.append("const uint8_t cn_ti84_items_8x8[CN_TI84_NUM_ITEMS][8] = {")
    for idx, sp in enumerate(items):
        comma = "," if idx + 1 < len(items) else ""
        row_hex = ", ".join(f"0x{b:02X}u" for b in sp)
        c_lines.append(f"    {{ {row_hex} }}{comma} /* {catalog['items'][idx]['name']} */")
    c_lines.append("};\n")

    for m, f0, f1 in all_monsters_data:
        cid = m["cid"]
        c_lines.append(f"static const uint8_t cn_mon_{cid:02d}_f0[{len(f0)}] = {{")
        c_lines.append(fmt_c_bytes(f0, "    ", 16))
        c_lines.append("};")
        c_lines.append(f"static const uint8_t cn_mon_{cid:02d}_f1[{len(f1)}] = {{")
        c_lines.append(fmt_c_bytes(f1, "    ", 16))
        c_lines.append("};")
    c_lines.append("")
    c_lines.append("const CnTi84MonsterAsset cn_ti84_monsters[CN_TI84_NUM_MONSTERS] = {")
    for idx, (m, f0, _f1) in enumerate(all_monsters_data):
        cid = m["cid"]
        comma = "," if idx + 1 < len(all_monsters_data) else ""
        c_lines.append(
            f"    {{ {cid}u, {m['w_cells']}u, {m['h_cells']}u, {len(f0)}u, "
            f"cn_mon_{cid:02d}_f0, cn_mon_{cid:02d}_f1 }}{comma} /* {m['name']} */"
        )
    c_lines.append("};\n")
    (GEN_DIR / "cn_assets_ti84.c").write_text("\n".join(c_lines), encoding="utf-8", newline="\n")

    # 6. Preview Scene Bitmaps for runnable .8xp viewer (10 scenes x 768 B = 7,680 B -> fits < 8,811 B!)
    preview_keys = [
        "title_std",
        "guild",
        "quest_map",
        "tree_pentaro",
        "dungeon_t0",
        "dungeon_t1",
        "dungeon_t2",
        "dungeon_t3",
        "item_menu",
        "pause_menu",
    ]
    if all((RAW_SCENES_DIR / f"{k}.png").is_file() for k in preview_keys):
        sc_lines = [
            "; Auto-generated 96x64 1bpp scene bitmaps for ti84/src/preview.asm",
            f"CN_PREVIEW_COUNT = {len(preview_keys)}",
            "cnPreviewTable:",
        ]
        for k in preview_keys:
            sc_lines.append(f"    .dw cnScene_{k}")
        sc_lines.append("")
        for k in preview_keys:
            raw, w, h = pack_1bpp_png(RAW_SCENES_DIR / f"{k}.png")
            assert (w, h) == (96, 64) and len(raw) == 768
            sc_lines.append(f"cnScene_{k}:")
            sc_lines.append(fmt_db(raw, 16))
            sc_lines.append("")
        (GEN_DIR / "cn_preview_scenes.inc").write_text("\n".join(sc_lines), encoding="utf-8", newline="\n")

    manifest = {
        "schema_version": 3,
        "core_asset_budget_bytes": budget,
        "total_core_sprites_and_tiles_bytes": sum(budget.values()),
        "c_asset_source": "gen/cn_assets_ti84.c",
        "preview_scenes_included": preview_keys,
        "preview_scenes_bytes": len(preview_keys) * 768,
    }
    (GEN_DIR / "asset_budget.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    res = build_all()
    print(json.dumps(res, indent=2))
