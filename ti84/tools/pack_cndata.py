#!/usr/bin/env python3
"""Pack ALL Cave Noire TI-84 Plus / SE 1-bit art, fonts, authentic Bank 2 tables,
strings, and optional Z80 code overlays into:
  1. `ti84/build/CNDATA.8xv` (archived Flash AppVar for real TI-84 Plus SE + emulator)
  2. `ti84/gen/cn_data_layout.h` (exact byte offsets & chunk constants for C99)
  3. `ti84/gen/cn_cndata_native.c` (flat C array for native desktop GCC builds)
"""

from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
TI84_DIR = TOOLS_DIR.parent
REPO_ROOT = TI84_DIR.parent
ASSETS_DIR = TI84_DIR / "assets"
BUILD_DIR = TI84_DIR / "build"
GEN_DIR = TI84_DIR / "gen"

sys.path.insert(0, str(TOOLS_DIR))
from ti8x_pack import write_8xv  # noqa: E402


def pack_png_1bpp(png_path: Path) -> tuple[bytes, int, int]:
    im = Image.open(png_path).convert("L")
    w, h = im.size
    stride = (w + 7) // 8
    px = im.load()
    out = bytearray(stride * h)
    for y in range(h):
        for x in range(w):
            if px[x, y] < 128:
                out[y * stride + (x >> 3)] |= 0x80 >> (x & 7)
    return bytes(out), w, h


def pack_strip_1bpp(png_path: Path, tw: int, th: int) -> list[bytes]:
    im = Image.open(png_path).convert("L")
    w, h = im.size
    stride = (tw + 7) // 8
    px = im.load()
    out: list[bytes] = []
    for ty in range(0, h, th):
        for tx in range(0, w, tw):
            buf = bytearray(stride * th)
            for y in range(th):
                for x in range(tw):
                    if px[tx + x, ty + y] < 128:
                        buf[y * stride + (x >> 3)] |= 0x80 >> (x & 7)
            out.append(bytes(buf))
    return out


def parse_js_font(js_text: str, const_name: str) -> dict[str, list[str]]:
    m = re.search(rf"export const {const_name}\s*=\s*\{{(.*?)\n\}};", js_text, re.S)
    if not m:
        raise RuntimeError(f"Could not find {const_name} in art_screens.mjs")
    body = m.group(1)
    out: dict[str, list[str]] = {}
    for line in body.splitlines():
        lm = re.match(r'\s*"(.+?)"\s*:\s*\[([^\]]+)\]', line)
        if not lm:
            continue
        ch = lm.group(1)
        rows = re.findall(r'"([.#]+)"', lm.group(2))
        if len(rows) == 5:
            out[ch] = rows
    return out


def pack_font_table(font_map: dict[str, list[str]]) -> bytes:
    """Pack ASCII 0x20..0x5F (64 glyphs x 6 bytes: [width, r0, r1, r2, r3, r4])."""
    out = bytearray(64 * 6)
    space_rows = font_map.get(" ", ["..", "..", "..", "..", ".."])
    for code in range(0x20, 0x60):
        ch = chr(code)
        rows = font_map.get(ch, space_rows)
        gw = len(rows[0])
        base = (code - 0x20) * 6
        out[base] = gw
        for r in range(5):
            val = 0
            for c, bit in enumerate(rows[r]):
                if bit == "#":
                    val |= 0x80 >> c
            out[base + 1 + r] = val
    return bytes(out)


def bcd(x: int) -> int:
    return (x >> 4) * 10 + (x & 0x0F)


def build_cndata(overlay_bins: list[Path] | None = None) -> dict[str, object]:
    GEN_DIR.mkdir(parents=True, exist_ok=True)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    catalog = json.loads((ASSETS_DIR / "catalog.json").read_text(encoding="utf-8"))
    art_screens_js = (TOOLS_DIR / "art_screens.mjs").read_text(encoding="utf-8")
    b2 = (REPO_ROOT / "webgame" / "dist" / "assets" / "bank2.bin").read_bytes()
    strings = json.loads((REPO_ROOT / "webgame" / "dist" / "assets" / "strings.json").read_text(encoding="utf-8"))
    trophies = json.loads((REPO_ROOT / "webgame" / "dist" / "assets" / "monster_trophies.json").read_text(encoding="utf-8"))

    # Reserve 44-byte header: 4B magic "CN84" + 10 overlays x (u16 offset, u16 size)
    blob = bytearray(44)
    blob[0:4] = b"CN84"
    offsets: dict[str, tuple[int, int]] = {}

    def append_chunk(name: str, data: bytes) -> int:
        off = len(blob)
        blob.extend(data)
        offsets[name] = (off, len(data))
        return off

    # 1. All 4 Dungeon Themes (4 x 16 x 8 = 512 B)
    themes_buf = bytearray()
    for tkey in catalog["themes"]:
        for tile in pack_strip_1bpp(ASSETS_DIR / "tiles" / f"{tkey}.png", 8, 8):
            themes_buf.extend(tile)
    append_chunk("THEMES", bytes(themes_buf))

    # 2. Heroes 8x8 (20 x 8 = 160 B) & Heroes 16x16 (4 x 32 = 128 B)
    h8_buf = b"".join(pack_strip_1bpp(ASSETS_DIR / "sprites" / "heroes_8x8.png", 8, 8))
    h16_buf = b"".join(pack_strip_1bpp(ASSETS_DIR / "sprites" / "heroes_16x16.png", 16, 16))
    append_chunk("HEROES_8X8", h8_buf)
    append_chunk("HEROES_16X16", h16_buf)

    # 3. All 27 Item Icons (27 x 8 = 216 B)
    items_buf = b"".join(pack_strip_1bpp(ASSETS_DIR / "sprites" / "items_8x8.png", 8, 8))
    append_chunk("ITEMS_8X8", items_buf)

    # 4. UI & Mini HUD Icons (hand_cursor 8B, fog_eyes 8B, 8 mini 5x5 icons x 5B = 40B -> 56B)
    ui_order = [
        "hand_cursor", "fog_eyes",
        "mini_heart", "mini_skull", "mini_coin", "mini_orb",
        "mini_fairy", "mini_key", "mini_sword", "mini_shield",
    ]
    ui_buf = bytearray()
    for uk in ui_order:
        raw, _, _ = pack_png_1bpp(ASSETS_DIR / "sprites" / "ui" / f"{uk}.png")
        ui_buf.extend(raw)
    append_chunk("UI_ICONS", bytes(ui_buf))

    # 5. Fonts (4x5 + 3x5, each 64 x 6 = 384 B)
    f4_map = parse_js_font(art_screens_js, "FONT_4X5")
    f3_map = parse_js_font(art_screens_js, "FONT_3X5")
    append_chunk("FONT_4X5", pack_font_table(f4_map))
    append_chunk("FONT_3X5", pack_font_table(f3_map))

    # 6. Screen Illustrations (all council-approved crisp 1-bit art!)
    screens = [
        ("SCR_TITLE_BANNER", "title_banner_92x26.png"),
        ("SCR_GUILD_MASTER", "guild_master_36x36.png"),
        ("SCR_BLESSING_TREE", "blessing_tree_40x24.png"),
        ("SCR_QUEST_MAP", "quest_map_96x50.png"),
        ("SCR_PAUSE_CHAIN", "pause_chain_10x50.png"),
        ("SCR_CERT_GIRL", "cert_girl_28x28.png"),
        ("SCR_SHRINE_CREST", "shrine_crest_24x28.png"),
        ("SCR_GAMEOVER_ORB", "game_over_orb_18x18.png"),
    ]
    for cname, fname in screens:
        raw, _w, _h = pack_png_1bpp(ASSETS_DIR / "screens" / fname)
        append_chunk(cname, raw)

    # 7. All 26 Monster Sprites + Authentic Bank 2 Stat Records (16 B per class!)
    mon_gfx = bytearray()
    mon_meta = bytearray()
    FP_TABLE = (0, 1, 1, 1, 1, 1, 1, 1, 1, 2, 1, 3, 4, 3, 4, 4, 4, 4, 2, 1, 1, 1, 1, 1, 1, 1, 2, 4)
    # Placeholder offset for mon_gfx computed after mon_meta
    mon_meta_off = len(blob)
    mon_gfx_base = mon_meta_off + 26 * 16
    for idx, m in enumerate(catalog["monsters"]):
        cid = int(m["cid"])
        frames = pack_strip_1bpp(ASSETS_DIR / "sprites" / "monsters" / m["file"], m["w_px"], m["h_px"])
        f0_off = mon_gfx_base + len(mon_gfx)
        mon_gfx.extend(frames[0])
        f1_off = mon_gfx_base + len(mon_gfx)
        mon_gfx.extend(frames[1])

        o = (0x5EA2 - 0x4000) + cid * 6
        hp = bcd(b2[o + 2])
        atk = bcd(b2[o + 3])
        tbl = b2[o + 4]
        defn = bcd(b2[o + 5])
        fp = FP_TABLE[cid]
        tr = trophies["base"][str(cid)]
        # 16-byte record: cid, w_cells, h_cells, fp, hp, atk, def, tbl, f0_off(u16), f1_off(u16), frame_bytes, tr0, tr1, tr2
        mon_meta.extend(
            struct.pack(
                "<BBBBBBBBHHBBBB",
                cid, m["w_cells"], m["h_cells"], fp,
                hp, atk, defn, tbl,
                f0_off, f1_off, len(frames[0]),
                tr[0], tr[1], tr[2],
            )
        )
    append_chunk("MON_META", bytes(mon_meta))
    append_chunk("MON_GFX", bytes(mon_gfx))

    # 8. Authentic Bank 2 Combat Damage/Poison Tables (7 x 16 = 112 B)
    ctbl_buf = bytearray()
    for t in range(7):
        p = b2[0x615A - 0x4000 + t * 2] | (b2[0x615A - 0x4000 + t * 2 + 1] << 8)
        ctbl_buf.extend(b2[p - 0x4000 : p - 0x4000 + 16])
    append_chunk("COMBAT_TABLES", bytes(ctbl_buf))

    # 9. Monster Names (26 x 10 B) & Item Names (32 x 10 B)
    mnames = bytearray()
    for nm in strings["monsters"]:
        clean = nm.strip().upper()[:9].encode("ascii")
        mnames.extend(clean.ljust(10, b"\x00"))
    append_chunk("MON_NAMES", bytes(mnames))

    inames = bytearray()
    for it in catalog["items"]:
        clean = it["name"].strip().upper()[:9].encode("ascii")
        inames.extend(clean.ljust(10, b"\x00"))
    append_chunk("ITEM_NAMES", bytes(inames))

    # 10. Optional Swappable Z80 Overlays (up to 10 overlays: ov0..ov9)
    ov_list = overlay_bins or []
    for ov_idx in range(10):
        if ov_idx < len(ov_list) and ov_list[ov_idx] is not None and ov_list[ov_idx].is_file():
            raw = ov_list[ov_idx].read_bytes()
            off = len(blob)
            blob.extend(raw)
            struct.pack_into("<HH", blob, 4 + ov_idx * 4, off, len(raw))
            offsets[f"OV{ov_idx}"] = (off, len(raw))
        else:
            struct.pack_into("<HH", blob, 4 + ov_idx * 4, 0, 0)

    # Write CNDATA.8xv (archived in Flash -> 0 user RAM on TI-84 Plus SE!)
    out_8xv = BUILD_DIR / "CNDATA.8xv"
    write_8xv("CNDATA", bytes(blob), out_8xv, archived=True)

    # Emit exact offset constants header for C99 (`ti84/gen/cn_data_layout.h`)
    hdr = [
        "/* Auto-generated by ti84/tools/pack_cndata.py — DO NOT EDIT. */",
        "#ifndef CN_DATA_LAYOUT_H",
        "#define CN_DATA_LAYOUT_H",
        "",
        f"#define CND_TOTAL_BYTES {len(blob)}u",
        "",
    ]
    for k, (off, ln) in offsets.items():
        hdr.append(f"#define CND_OFF_{k:<18s} {off}u")
        hdr.append(f"#define CND_LEN_{k:<18s} {ln}u")
    hdr.append("\n#endif /* CN_DATA_LAYOUT_H */\n")
    (GEN_DIR / "cn_data_layout.h").write_text("\n".join(hdr), encoding="utf-8", newline="\n")

    # Emit native C blob for desktop GCC tests (`ti84/gen/cn_cndata_native.c`)
    # Only include non-overlay data for native tests to keep desktop compile blazing fast
    c_lines = [
        "/* Auto-generated by ti84/tools/pack_cndata.py for native desktop C99 tests. */",
        "#include <stdint.h>",
        f"const uint16_t cn_cndata_native_len = {len(blob)}u;",
        f"const uint8_t cn_cndata_native[{len(blob)}] = {{",
    ]
    for i in range(0, len(blob), 16):
        chunk = ", ".join(f"0x{b:02X}u" for b in blob[i : i + 16])
        comma = "," if i + 16 < len(blob) else ""
        c_lines.append(f"    {chunk}{comma}")
    c_lines.append("};\n")
    (GEN_DIR / "cn_cndata_native.c").write_text("\n".join(c_lines), encoding="utf-8", newline="\n")

    return {"cndata_8xv": str(out_8xv), "total_bytes": len(blob), "chunks": len(offsets)}


if __name__ == "__main__":
    res = build_cndata()
    print(json.dumps(res, indent=2))
