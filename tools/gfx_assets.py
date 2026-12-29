#!/usr/bin/env python3
"""Deterministic editable graphics pipeline & lossless round-trip tooling
for Cave Noire (Step 4.2).

Operates exclusively on assembled 16 KB ROM bank images
(`export_assets_c.build_bank_image(bank, lang)`) so localized assets that span
`src/assets/` diff slice boundaries (such as Bank 2 JP 8x16 font `$44A6-$48AB`)
are handled cleanly without slice hazards.

Provides:
  - Game Boy 2bpp <-> Indexed DMG-palette PNG codec (strict dimension, palette,
    alpha, and trailing-padding validation).
  - Exact Konami RLE decoder matching `Call_000_1894_DecompressRle`
    (`c_src/gfx_loader.c`) and mathematically optimal Dynamic-Programming RLE
    encoder (`compress_rle_optimal`) supporting literals, repeat runs,
    incrementing runs, and 1bpp-to-2bpp plane expansion modes 0..6.
  - Declarative manifest loader (`tools/gfx_manifest.json`, zero pixel data)
    covering all Tier 1 uncompressed 2bpp assets and Tier 2 standalone RLE 2bpp
    assets across Banks 2, 5, 6, and 7.
  - Bank-image override hook (`apply_gfx_dir_overrides`) used by
    `tools/export_assets_c.py --gfx-dir <dir>`.

Usage:
    python tools/gfx_assets.py --extract --lang en --out scratch/gfx_edit_en
    python tools/gfx_assets.py --pack --lang en --in scratch/gfx_edit_en --out scratch/gfx_banks_en
    python tools/gfx_assets.py --verify
"""

from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
MANIFEST_PATH = TOOLS_DIR / "gfx_manifest.json"

# Standard DMG 4-shade grayscale palette (index 0 = lightest .. index 3 = darkest)
DMG_PALETTE: tuple[tuple[int, int, int], ...] = (
    (255, 255, 255),
    (170, 170, 170),
    (85, 85, 85),
    (0, 0, 0),
)
DMG_RGB_TO_INDEX: dict[tuple[int, int, int], int] = {
    rgb: idx for idx, rgb in enumerate(DMG_PALETTE)
}
DMG_PALETTE_FLAT: list[int] = [c for rgb in DMG_PALETTE for c in rgb]

VALID_LAYOUTS = frozenset({"row_major", "sprite_8x16", "metatile_2x2_col"})
VALID_ENCODINGS = frozenset({"raw_2bpp", "konami_rle_2bpp"})


@dataclass(frozen=True)
class ByteConstraint:
    rel_offset: int
    gb_addr: int
    expected: int
    reason: str


@dataclass(frozen=True)
class GfxAssetSpec:
    id: str
    tier: int
    group: str
    lang: str
    bank: int
    addr: int
    encoding: str
    tile_count: int
    layout: str
    cols: int
    rows: int
    rel_path: str
    slot_capacity: int | None = None
    record_header_addr: int | None = None
    dest_header_addr: int | None = None
    dest_header_u16: int | None = None
    byte_constraints: tuple[ByteConstraint, ...] = ()
    aliases: tuple[dict[str, Any], ...] = ()
    notes: str = ""

    @property
    def bank_offset(self) -> int:
        return self.addr - 0x4000

    @property
    def raw_byte_size(self) -> int:
        return self.tile_count * 16

    @property
    def image_size(self) -> tuple[int, int]:
        return expected_image_size(self.layout, self.cols, self.rows)


def _parse_hex_or_int(val: Any) -> int:
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        return int(val, 0)
    raise ValueError(f"Expected int or hex string, got {val!r}")


def expected_image_size(layout: str, cols: int, rows: int) -> tuple[int, int]:
    """Return expected PNG (width, height) in pixels for a given tile layout."""
    if cols <= 0 or rows <= 0:
        raise ValueError(f"cols and rows must be > 0, got ({cols}, {rows})")
    if layout == "row_major":
        return (cols * 8, rows * 8)
    if layout == "sprite_8x16":
        return (cols * 8, rows * 16)
    if layout == "metatile_2x2_col":
        return (cols * 16, rows * 16)
    raise ValueError(f"Unsupported tile layout: {layout!r}")


def layout_tile_capacity(layout: str, cols: int, rows: int) -> int:
    if layout == "row_major":
        return cols * rows
    if layout == "sprite_8x16":
        return cols * rows * 2
    if layout == "metatile_2x2_col":
        return cols * rows * 4
    raise ValueError(f"Unsupported tile layout: {layout!r}")


def _tile_xy_origin(tile_idx: int, layout: str, cols: int) -> tuple[int, int]:
    """Map linear 2bpp tile index -> top-left (px, py) in the PNG image."""
    if layout == "row_major":
        return ((tile_idx % cols) * 8, (tile_idx // cols) * 8)
    if layout == "sprite_8x16":
        pair_idx = tile_idx // 2
        sub = tile_idx & 1  # 0 = top 8x8, 1 = bottom 8x8
        return ((pair_idx % cols) * 8, (pair_idx // cols) * 16 + sub * 8)
    if layout == "metatile_2x2_col":
        meta_idx = tile_idx // 4
        sub = tile_idx & 3  # 0=TL, 1=BL, 2=TR, 3=BR (column-major 2x2)
        mx = (meta_idx % cols) * 16
        my = (meta_idx // cols) * 16
        dx = 8 if (sub & 2) else 0
        dy = 8 if (sub & 1) else 0
        return (mx + dx, my + dy)
    raise ValueError(f"Unsupported tile layout: {layout!r}")


def load_manifest(path: Path = MANIFEST_PATH) -> tuple[GfxAssetSpec, ...]:
    """Load and validate the declarative graphics manifest (zero pixel data)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("schema_version") != 1:
        raise ValueError(f"Unsupported gfx_manifest schema_version: {raw.get('schema_version')!r}")
    pal = [tuple(rgb) for rgb in raw.get("palette_dmg", [])]
    if tuple(pal) != DMG_PALETTE:
        raise ValueError(f"Manifest palette_dmg {pal!r} != standard DMG palette {DMG_PALETTE!r}")

    specs: list[GfxAssetSpec] = []
    seen_ids: set[str] = set()
    for entry in raw["assets"]:
        aid = str(entry["id"])
        if aid in seen_ids:
            raise ValueError(f"Duplicate asset id in manifest: {aid!r}")
        seen_ids.add(aid)

        tier = int(entry["tier"])
        if tier not in (1, 2):
            raise ValueError(f"{aid}: invalid tier {tier!r}")
        lang = str(entry["lang"])
        if lang not in ("common", "en", "jp"):
            raise ValueError(f"{aid}: invalid lang {lang!r}")
        bank = int(entry["bank"])
        addr = _parse_hex_or_int(entry["addr"])
        if not (0x4000 <= addr < 0x8000):
            raise ValueError(f"{aid}: addr 0x{addr:04X} outside ROMX $4000-$7FFF")
        encoding = str(entry["encoding"])
        if encoding not in VALID_ENCODINGS:
            raise ValueError(f"{aid}: unsupported encoding {encoding!r}")
        layout = str(entry["layout"])
        if layout not in VALID_LAYOUTS:
            raise ValueError(f"{aid}: unsupported layout {layout!r}")
        tile_count = int(entry["tile_count"])
        cols = int(entry["cols"])
        rows = int(entry["rows"])
        cap = layout_tile_capacity(layout, cols, rows)
        if tile_count <= 0 or tile_count > cap:
            raise ValueError(f"{aid}: tile_count={tile_count} invalid for {layout} {cols}x{rows} (cap={cap})")
        if layout == "sprite_8x16" and (tile_count % 2) != 0:
            raise ValueError(f"{aid}: sprite_8x16 requires even tile_count, got {tile_count}")
        if layout == "metatile_2x2_col" and (tile_count % 4) != 0:
            raise ValueError(f"{aid}: metatile_2x2_col requires multiple-of-4 tile_count, got {tile_count}")

        slot_cap = entry.get("slot_capacity")
        if tier == 2:
            if slot_cap is None or int(slot_cap) <= 0:
                raise ValueError(f"{aid}: Tier 2 asset requires positive slot_capacity")
            slot_cap = int(slot_cap)
            if addr + slot_cap > 0x8000:
                raise ValueError(f"{aid}: slot 0x{addr:04X}+{slot_cap} overflows bank end $8000")
        else:
            if addr + tile_count * 16 > 0x8000:
                raise ValueError(f"{aid}: raw data 0x{addr:04X}+{tile_count*16} overflows bank end $8000")

        rec_hdr = (
            _parse_hex_or_int(entry["record_header_addr"])
            if "record_header_addr" in entry
            else None
        )
        dst_hdr = (
            _parse_hex_or_int(entry["dest_header_addr"])
            if "dest_header_addr" in entry
            else None
        )
        dst_u16 = (
            _parse_hex_or_int(entry["dest_header_u16"])
            if "dest_header_u16" in entry
            else None
        )

        constraints = tuple(
            ByteConstraint(
                rel_offset=int(bc["rel_offset"]),
                gb_addr=_parse_hex_or_int(bc["gb_addr"]),
                expected=int(bc["expected"]),
                reason=str(bc.get("reason", "")),
            )
            for bc in entry.get("byte_constraints", [])
        )
        for bc in constraints:
            if addr + bc.rel_offset != bc.gb_addr:
                raise ValueError(
                    f"{aid}: byte_constraint addr mismatch: 0x{addr:04X}+{bc.rel_offset} != 0x{bc.gb_addr:04X}"
                )

        specs.append(
            GfxAssetSpec(
                id=aid,
                tier=tier,
                group=str(entry["group"]),
                lang=lang,
                bank=bank,
                addr=addr,
                encoding=encoding,
                tile_count=tile_count,
                layout=layout,
                cols=cols,
                rows=rows,
                rel_path=str(entry["rel_path"]),
                slot_capacity=slot_cap,
                record_header_addr=rec_hdr,
                dest_header_addr=dst_hdr,
                dest_header_u16=dst_u16,
                byte_constraints=constraints,
                aliases=tuple(entry.get("aliases", [])),
                notes=str(entry.get("notes", "")),
            )
        )
    return tuple(specs)


def filter_assets(
    specs: tuple[GfxAssetSpec, ...],
    *,
    lang: str,
    tier: int | None = None,
    bank: int | None = None,
) -> list[GfxAssetSpec]:
    if lang not in ("en", "jp"):
        raise ValueError(f"Unsupported lang: {lang!r}")
    out: list[GfxAssetSpec] = []
    for s in specs:
        if s.lang not in ("common", lang):
            continue
        if tier is not None and s.tier != tier:
            continue
        if bank is not None and s.bank != bank:
            continue
        out.append(s)
    return out


# ---------------------------------------------------------------------------
# Game Boy 2bpp <-> Indexed DMG PNG Codec
# ---------------------------------------------------------------------------


def tiles_2bpp_to_png(
    data: bytes,
    tile_count: int,
    layout: str,
    cols: int,
    rows: int,
) -> Image.Image:
    """Decode Game Boy 2bpp tile bytes into a DMG 4-shade indexed PNG Image."""
    expected_bytes = tile_count * 16
    if len(data) != expected_bytes:
        raise ValueError(f"Expected {expected_bytes} bytes for {tile_count} tiles, got {len(data)}")
    cap = layout_tile_capacity(layout, cols, rows)
    if tile_count > cap:
        raise ValueError(f"tile_count {tile_count} exceeds {layout} {cols}x{rows} capacity {cap}")

    w, h = expected_image_size(layout, cols, rows)
    img = Image.new("P", (w, h), 0)
    img.putpalette(DMG_PALETTE_FLAT)
    pixels = bytearray(w * h)  # 0 = white pad for any trailing unused cells

    for t in range(tile_count):
        ox, oy = _tile_xy_origin(t, layout, cols)
        base = t * 16
        for y in range(8):
            lo = data[base + y * 2]
            hi = data[base + y * 2 + 1]
            row_off = (oy + y) * w + ox
            for x in range(8):
                bit = 7 - x
                pixels[row_off + x] = ((lo >> bit) & 1) | (((hi >> bit) & 1) << 1)

    img.frombytes(bytes(pixels))
    return img


def png_to_tiles_2bpp(
    img_or_path: Image.Image | Path,
    tile_count: int,
    layout: str,
    cols: int,
    rows: int,
) -> bytes:
    """Encode an editable PNG back into Game Boy 2bpp bytes with strict validation."""
    if isinstance(img_or_path, Path):
        with Image.open(img_or_path) as opened:
            opened.load()
            img = opened.copy()
        src_label = str(img_or_path)
    else:
        img = img_or_path
        src_label = "<Image>"

    exp_w, exp_h = expected_image_size(layout, cols, rows)
    if img.size != (exp_w, exp_h):
        raise ValueError(
            f"{src_label}: wrong PNG dimensions {img.size}, expected {(exp_w, exp_h)} "
            f"for {layout} {cols}x{rows}"
        )

    # Reject any non-opaque alpha channel
    if img.mode in ("RGBA", "LA", "PA"):
        alpha = img.getchannel("A")
        lo_a, _hi_a = alpha.getextrema()
        if lo_a != 255:
            raise ValueError(f"{src_label}: transparent pixels (alpha < 255) are not allowed")
    elif img.mode == "P" and "transparency" in img.info:
        rgba = img.convert("RGBA")
        lo_a, _hi_a = rgba.getchannel("A").getextrema()
        if lo_a != 255:
            raise ValueError(f"{src_label}: indexed PNG transparency is not allowed")

    rgb_img = img.convert("RGB")
    raw_rgb = rgb_img.tobytes()

    # Map every pixel strictly to DMG 4-shade index 0..3
    total_px = exp_w * exp_h
    idx_buf = bytearray(total_px)
    rgb_map = DMG_RGB_TO_INDEX
    for p in range(total_px):
        o = p * 3
        rgb = (raw_rgb[o], raw_rgb[o + 1], raw_rgb[o + 2])
        ci = rgb_map.get(rgb)
        if ci is None:
            px, py = p % exp_w, p // exp_w
            raise ValueError(
                f"{src_label}: non-DMG palette color RGB{rgb} at ({px}, {py}); "
                f"allowed shades are {DMG_PALETTE}"
            )
        idx_buf[p] = ci

    # Verify any unused trailing padding cells remain blank shade 0 (white)
    cap = layout_tile_capacity(layout, cols, rows)
    for t in range(tile_count, cap):
        ox, oy = _tile_xy_origin(t, layout, cols)
        for y in range(8):
            row_off = (oy + y) * exp_w + ox
            for x in range(8):
                if idx_buf[row_off + x] != 0:
                    raise ValueError(
                        f"{src_label}: non-blank pixel in unused padding tile {t} "
                        f"at ({ox + x}, {oy + y}); tile_count is {tile_count}"
                    )

    # Pack tiles into Game Boy 2bpp
    out = bytearray(tile_count * 16)
    for t in range(tile_count):
        ox, oy = _tile_xy_origin(t, layout, cols)
        base = t * 16
        for y in range(8):
            row_off = (oy + y) * exp_w + ox
            lo = 0
            hi = 0
            for x in range(8):
                c = idx_buf[row_off + x]
                bit = 7 - x
                if c & 1:
                    lo |= 1 << bit
                if c & 2:
                    hi |= 1 << bit
            out[base + y * 2] = lo
            out[base + y * 2 + 1] = hi
    return bytes(out)


# ---------------------------------------------------------------------------
# Konami RLE Codec (`Call_000_1894_DecompressRle`, `c_src/gfx_loader.c`)
# ---------------------------------------------------------------------------


def decompress_rle(buf: bytes | bytearray, offset: int = 0) -> tuple[bytes, int]:
    """Exact decoder matching `Call_000_1894_DecompressRle` (`c_src/gfx_loader.c`).

    Returns `(decompressed_bytes, consumed_input_bytes)`.
    """
    n = len(buf)
    p = offset
    out = bytearray()

    def _next_byte() -> int:
        nonlocal p
        if p >= n:
            raise ValueError(f"Truncated Konami RLE stream starting at offset 0x{offset:X}")
        b = buf[p]
        p += 1
        return b

    while True:
        ctrl = _next_byte()
        if ctrl == 0x00:
            break
        if (ctrl & 0x80) == 0:
            val = _next_byte()
            out.extend(bytes([val]) * ctrl)
        elif ctrl == 0x80:
            c2 = _next_byte()
            if c2 == 0x00:
                break
            if (c2 & 0x80) == 0:
                val = _next_byte()
                for _ in range(c2):
                    out.append(val & 0xFF)
                    val += 1
            else:
                mode = c2 & 0x7F
                cnt = _next_byte()
                for _ in range(cnt):
                    v = _next_byte()
                    if mode == 3:
                        other = v
                    elif mode == 6:
                        other = (~v) & 0xFF
                    elif mode & 4:
                        other = 0xFF
                    else:
                        other = 0x00
                    if mode & 1:
                        out.append(v)
                        out.append(other)
                    else:
                        out.append(other)
                        out.append(v)
        else:
            cnt = ctrl & 0x7F
            if p + cnt > n:
                raise ValueError(f"Truncated Konami RLE literal run at offset 0x{p:X}")
            out.extend(buf[p : p + cnt])
            p += cnt

    return bytes(out), p - offset


def compress_rle_optimal(data: bytes, *, max_size: int | None = None) -> bytes:
    """Optimal Dynamic-Programming Konami RLE encoder (`Call_000_1894_DecompressRle`).

    Finds a globally minimum-length valid RLE encoding over all Konami opcodes:
      - `0x01..0x7F`         : byte repeat run (cost 2 B)
      - `0x81..0xFF`         : literal run (cost 1 + k B)
      - `0x80 0x01..0x7F`    : incrementing run (cost 3 B)
      - `0x80 0x81..0x86`    : 1bpp-to-2bpp plane expansion (modes 1..6, covering
                               all 6 distinct mode 0..6 pair mappings; cost 3 + p B)
      - `0x00`               : 1-byte EOF terminator

    If `max_size` is provided and the optimal encoded stream exceeds `max_size`,
    raises `ValueError`.
    """
    n = len(data)
    if n == 0:
        out_empty = b"\x00"
        if max_size is not None and len(out_empty) > max_size:
            raise ValueError(f"Compressed RLE stream ({len(out_empty)} B) exceeds slot capacity ({max_size} B)")
        return out_empty

    inf = 10**9
    dp = [inf] * (n + 1)
    dp[n] = 0
    choice: list[tuple[str, int, int] | None] = [None] * n

    # Precompute repeat and incrementing run lengths (capped at 127)
    rep_len = [1] * n
    inc_len = [1] * n
    for i in range(n - 2, -1, -1):
        if data[i] == data[i + 1]:
            rep_len[i] = min(127, rep_len[i + 1] + 1)
        if ((data[i] + 1) & 0xFF) == data[i + 1]:
            inc_len[i] = min(127, inc_len[i + 1] + 1)

    # Precompute consecutive matching pair lengths for 1bpp-to-2bpp modes 1..6
    # (note mode 0 == mode 2 = (0x00, v); mode 1 = (v, 0x00); mode 3 = (v, v);
    #  mode 4 = (0xFF, v); mode 5 = (v, 0xFF); mode 6 = (~v, v); cnt capped at 255)
    plane_len = [[0] * n for _ in range(7)]
    for i in range(n - 2, -1, -1):
        a = data[i]
        b = data[i + 1]
        nxt = i + 2
        if b == 0x00:
            plane_len[1][i] = min(255, (plane_len[1][nxt] if nxt < n else 0) + 1)
        if a == 0x00:
            plane_len[2][i] = min(255, (plane_len[2][nxt] if nxt < n else 0) + 1)
        if a == b:
            plane_len[3][i] = min(255, (plane_len[3][nxt] if nxt < n else 0) + 1)
        if a == 0xFF:
            plane_len[4][i] = min(255, (plane_len[4][nxt] if nxt < n else 0) + 1)
        if b == 0xFF:
            plane_len[5][i] = min(255, (plane_len[5][nxt] if nxt < n else 0) + 1)
        if a == ((~b) & 0xFF):
            plane_len[6][i] = min(255, (plane_len[6][nxt] if nxt < n else 0) + 1)

    # Monotonic deque for O(1) literal-run transition: min(dp[j] + j) for j in [i+1..min(n, i+127)]
    lit_dq: deque[tuple[int, int]] = deque()
    lit_dq.append((dp[n] + n, n))

    for i in range(n - 1, -1, -1):
        while lit_dq and lit_dq[0][1] > i + 127:
            lit_dq.popleft()
        val_j, best_j = lit_dq[0]
        best_cost = (1 - i) + val_j
        best_ch = ("lit", best_j - i, 0)

        rl = rep_len[i]
        if rl >= 2:
            for k in range(2, rl + 1):
                c = 2 + dp[i + k]
                if c < best_cost:
                    best_cost = c
                    best_ch = ("rep", k, 0)

        il = inc_len[i]
        if il >= 3:
            for k in range(3, il + 1):
                c = 3 + dp[i + k]
                if c < best_cost:
                    best_cost = c
                    best_ch = ("inc", k, 0)

        for mode in range(1, 7):
            pl = plane_len[mode][i]
            if pl >= 3:
                for p in range(3, pl + 1):
                    c = 3 + p + dp[i + 2 * p]
                    if c < best_cost:
                        best_cost = c
                        best_ch = ("plane", p, mode)

        dp[i] = best_cost
        choice[i] = best_ch

        cur_val = dp[i] + i
        while lit_dq and lit_dq[-1][0] >= cur_val:
            lit_dq.pop()
        lit_dq.append((cur_val, i))

    out = bytearray()
    i = 0
    while i < n:
        ch = choice[i]
        assert ch is not None
        kind, cnt, mode = ch
        if kind == "lit":
            out.append(0x80 | cnt)
            out.extend(data[i : i + cnt])
            i += cnt
        elif kind == "rep":
            out.append(cnt)
            out.append(data[i])
            i += cnt
        elif kind == "inc":
            out.append(0x80)
            out.append(cnt)
            out.append(data[i])
            i += cnt
        elif kind == "plane":
            out.append(0x80)
            out.append(0x80 | mode)
            out.append(cnt)
            if mode & 1:
                for p in range(cnt):
                    out.append(data[i + 2 * p])
            else:
                for p in range(cnt):
                    out.append(data[i + 2 * p + 1])
            i += 2 * cnt
        else:
            raise AssertionError(f"Unknown DP choice {kind!r}")
    out.append(0x00)
    res = bytes(out)

    if max_size is not None and len(res) > max_size:
        raise ValueError(
            f"Compressed RLE stream ({len(res)} B) exceeds slot capacity ({max_size} B)"
        )
    return res


# ---------------------------------------------------------------------------
# High-Level Bank Extraction, Validation, Packing & Override Hooks
# ---------------------------------------------------------------------------


def _get_bank_image(bank: int, lang: str) -> bytes:
    if str(TOOLS_DIR) not in sys.path:
        sys.path.insert(0, str(TOOLS_DIR))
    import export_assets_c as eac  # noqa: E402

    return eac.build_bank_image(bank, lang)


def validate_bank_invariants(spec: GfxAssetSpec, bank_img: bytes) -> None:
    """Assert manifest header/overlap invariants against an assembled 16 KB bank."""
    if len(bank_img) != 0x4000:
        raise ValueError(f"Bank {spec.bank} image size {len(bank_img)} != 16384")
    if spec.record_header_addr is not None:
        hdr_off = spec.record_header_addr - 0x4000
        hdr_val = bank_img[hdr_off]
        if hdr_val != spec.tile_count:
            raise ValueError(
                f"{spec.id}: record header at ${spec.record_header_addr:04X} is "
                f"0x{hdr_val:02X}, expected tile_count 0x{spec.tile_count:02X}"
            )
    if spec.dest_header_addr is not None and spec.dest_header_u16 is not None:
        doff = spec.dest_header_addr - 0x4000
        actual_u16 = bank_img[doff] | (bank_img[doff + 1] << 8)
        if actual_u16 != spec.dest_header_u16:
            raise ValueError(
                f"{spec.id}: dest header at ${spec.dest_header_addr:04X} is "
                f"${actual_u16:04X}, expected ${spec.dest_header_u16:04X}"
            )


def extract_asset_2bpp(spec: GfxAssetSpec, bank_img: bytes) -> tuple[bytes, int]:
    """Extract raw 2bpp tiles for `spec` from a 16 KB bank image.

    Returns `(raw_2bpp_bytes, encoded_byte_length_in_bank)`.
    """
    validate_bank_invariants(spec, bank_img)
    off = spec.bank_offset
    if spec.encoding == "raw_2bpp":
        nbytes = spec.raw_byte_size
        raw = bank_img[off : off + nbytes]
        if len(raw) != nbytes:
            raise ValueError(f"{spec.id}: short read {len(raw)} != {nbytes}")
        for bc in spec.byte_constraints:
            if raw[bc.rel_offset] != bc.expected:
                raise ValueError(
                    f"{spec.id}: source bank violates constraint at ${bc.gb_addr:04X}: "
                    f"got 0x{raw[bc.rel_offset]:02X}, expected 0x{bc.expected:02X}"
                )
        return raw, nbytes

    if spec.encoding == "konami_rle_2bpp":
        raw, comp_len = decompress_rle(bank_img, off)
        if len(raw) != spec.raw_byte_size:
            raise ValueError(
                f"{spec.id}: decompressed {len(raw)} B != expected {spec.raw_byte_size} B "
                f"({spec.tile_count} tiles)"
            )
        if spec.slot_capacity is not None and comp_len > spec.slot_capacity:
            raise ValueError(
                f"{spec.id}: original RLE stream ({comp_len} B) exceeds manifest "
                f"slot_capacity ({spec.slot_capacity} B)"
            )
        return raw, comp_len

    raise ValueError(f"{spec.id}: unsupported encoding {spec.encoding!r}")


def validate_encoded_constraints(spec: GfxAssetSpec, raw_2bpp: bytes) -> None:
    """Enforce manifest byte_constraints (e.g. Bank 6 $53DE == 0x04 overlap)."""
    for bc in spec.byte_constraints:
        actual = raw_2bpp[bc.rel_offset]
        if actual != bc.expected:
            raise ValueError(
                f"{spec.id}: overlap/byte invariant violated at ${bc.gb_addr:04X} "
                f"(rel+{bc.rel_offset}): got 0x{actual:02X}, expected 0x{bc.expected:02X} "
                f"({bc.reason})"
            )


def pack_asset_from_png(
    spec: GfxAssetSpec,
    png_path: Path,
    *,
    bank_img: bytes | None = None,
    force_reencode_rle: bool = False,
) -> tuple[bytes, bool]:
    """Read `png_path`, validate strictly, and encode into bank-ready bytes.

    Returns `(encoded_bytes, was_reencoded_rle)`.
    When `bank_img` is given and `force_reencode_rle=False`, unchanged Tier 2
    PNGs return the bank's original RLE bytes verbatim so selective edits never
    cause unintended byte churn in untouched RLE streams.
    """
    raw_2bpp = png_to_tiles_2bpp(png_path, spec.tile_count, spec.layout, spec.cols, spec.rows)
    validate_encoded_constraints(spec, raw_2bpp)

    if spec.encoding == "raw_2bpp":
        return raw_2bpp, False

    if spec.encoding == "konami_rle_2bpp":
        assert spec.slot_capacity is not None
        if bank_img is not None and not force_reencode_rle:
            orig_2bpp, orig_comp_len = extract_asset_2bpp(spec, bank_img)
            if raw_2bpp == orig_2bpp:
                off = spec.bank_offset
                return bank_img[off : off + orig_comp_len], False

        rle = compress_rle_optimal(raw_2bpp, max_size=spec.slot_capacity)
        # Self-check lossless round-trip before returning
        dec, consumed = decompress_rle(rle, 0)
        if dec != raw_2bpp or consumed != len(rle):
            raise RuntimeError(f"{spec.id}: internal RLE round-trip self-check failed")
        return rle, True

    raise ValueError(f"{spec.id}: unsupported encoding {spec.encoding!r}")


def apply_gfx_dir_overrides(
    bank: int,
    bank_img: bytes,
    lang: str,
    gfx_dir: Path,
    *,
    manifest_path: Path = MANIFEST_PATH,
    force_reencode_rle: bool = False,
) -> tuple[bytes, list[str]]:
    """Patch any present Tier 1 / Tier 2 PNGs from `gfx_dir` into a 16 KB bank image.

    Returns `(patched_16kb_bank_bytes, list_of_patched_asset_ids)`.
    Preserves all non-overridden bytes and asserts exact 16,384 B bank size &
    slot capacities.
    """
    if len(bank_img) != 0x4000:
        raise ValueError(f"Bank {bank} image must be 16384 B, got {len(bank_img)}")
    if not gfx_dir.is_dir():
        raise FileNotFoundError(f"--gfx-dir does not exist or is not a directory: {gfx_dir}")

    specs = filter_assets(load_manifest(manifest_path), lang=lang, bank=bank)
    buf = bytearray(bank_img)
    patched: list[str] = []

    for spec in specs:
        png_path = gfx_dir / spec.rel_path
        if not png_path.is_file():
            continue
        validate_bank_invariants(spec, bytes(buf))
        encoded, reencoded_rle = pack_asset_from_png(
            spec,
            png_path,
            bank_img=bank_img,
            force_reencode_rle=force_reencode_rle,
        )
        off = spec.bank_offset
        if spec.encoding == "raw_2bpp":
            if len(encoded) != spec.raw_byte_size:
                raise ValueError(f"{spec.id}: raw length mismatch {len(encoded)} != {spec.raw_byte_size}")
            buf[off : off + len(encoded)] = encoded
        else:
            assert spec.slot_capacity is not None
            if len(encoded) > spec.slot_capacity:
                raise ValueError(
                    f"{spec.id}: RLE length {len(encoded)} > slot_capacity {spec.slot_capacity}"
                )
            buf[off : off + len(encoded)] = encoded
            if reencoded_rle and len(encoded) < spec.slot_capacity:
                # Zero-fill slack within the slot deterministically when modified/re-encoded
                buf[off + len(encoded) : off + spec.slot_capacity] = b"\x00" * (
                    spec.slot_capacity - len(encoded)
                )
        patched.append(spec.id)

    if len(buf) != 0x4000:
        raise AssertionError(f"Bank {bank} patched size corrupted: {len(buf)} != 16384")
    return bytes(buf), patched


def extract_to_dir(
    lang: str,
    out_dir: Path,
    *,
    tier: int | None = None,
    manifest_path: Path = MANIFEST_PATH,
) -> dict[str, Any]:
    """Extract editable DMG indexed PNGs + `index.json` into `out_dir`."""
    specs = filter_assets(load_manifest(manifest_path), lang=lang, tier=tier)
    out_dir.mkdir(parents=True, exist_ok=True)
    bank_cache: dict[int, bytes] = {}
    index_entries: list[dict[str, Any]] = []

    for spec in specs:
        if spec.bank not in bank_cache:
            bank_cache[spec.bank] = _get_bank_image(spec.bank, lang)
        bank_img = bank_cache[spec.bank]
        raw_2bpp, orig_len = extract_asset_2bpp(spec, bank_img)
        img = tiles_2bpp_to_png(raw_2bpp, spec.tile_count, spec.layout, spec.cols, spec.rows)
        dest = out_dir / spec.rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        img.save(dest, format="PNG", optimize=False)

        index_entries.append(
            {
                "id": spec.id,
                "tier": spec.tier,
                "group": spec.group,
                "lang": spec.lang,
                "bank": spec.bank,
                "addr": f"0x{spec.addr:04X}",
                "encoding": spec.encoding,
                "tile_count": spec.tile_count,
                "raw_bytes": spec.raw_byte_size,
                "encoded_bytes": orig_len,
                "slot_capacity": spec.slot_capacity,
                "layout": spec.layout,
                "cols": spec.cols,
                "rows": spec.rows,
                "image_size": list(spec.image_size),
                "rel_path": spec.rel_path,
                "raw_sha256": hashlib.sha256(raw_2bpp).hexdigest(),
            }
        )

    index_doc = {
        "schema_version": 1,
        "lang": lang,
        "tier_filter": tier if tier is not None else "all",
        "asset_count": len(index_entries),
        "palette_dmg": [list(rgb) for rgb in DMG_PALETTE],
        "assets": index_entries,
    }
    (out_dir / "index.json").write_text(
        json.dumps(index_doc, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return index_doc


def pack_from_dir(
    lang: str,
    in_dir: Path,
    out_dir: Path,
    *,
    manifest_path: Path = MANIFEST_PATH,
    force_reencode_rle: bool = False,
) -> dict[int, tuple[bytes, list[str]]]:
    """Pack PNG overrides from `in_dir` into patched 16 KB bank images under `out_dir`."""
    specs = filter_assets(load_manifest(manifest_path), lang=lang)
    banks = sorted({s.bank for s in specs})
    out_dir.mkdir(parents=True, exist_ok=True)
    results: dict[int, tuple[bytes, list[str]]] = {}
    for bank in banks:
        base_img = _get_bank_image(bank, lang)
        patched_img, patched_ids = apply_gfx_dir_overrides(
            bank,
            base_img,
            lang,
            in_dir,
            manifest_path=manifest_path,
            force_reencode_rle=force_reencode_rle,
        )
        (out_dir / f"bank{bank}_{lang}.bin").write_bytes(patched_img)
        results[bank] = (patched_img, patched_ids)
    return results


def verify_all(*, manifest_path: Path = MANIFEST_PATH, verbose: bool = True) -> dict[str, Any]:
    """Run full EN + JP Tier 1 exact byte round-trip + Tier 2 RLE-DP round-trip."""
    specs = load_manifest(manifest_path)
    tier1_rows: list[dict[str, Any]] = []
    tier2_rows: list[dict[str, Any]] = []

    for lang in ("en", "jp"):
        active = filter_assets(specs, lang=lang)
        bank_cache: dict[int, bytes] = {}
        for spec in active:
            if spec.bank not in bank_cache:
                bank_cache[spec.bank] = _get_bank_image(spec.bank, lang)
            bank_img = bank_cache[spec.bank]
            raw_2bpp, orig_len = extract_asset_2bpp(spec, bank_img)
            img = tiles_2bpp_to_png(raw_2bpp, spec.tile_count, spec.layout, spec.cols, spec.rows)
            repacked_2bpp = png_to_tiles_2bpp(img, spec.tile_count, spec.layout, spec.cols, spec.rows)
            validate_encoded_constraints(spec, repacked_2bpp)

            if repacked_2bpp != raw_2bpp:
                raise AssertionError(f"{lang}/{spec.id}: 2bpp <-> PNG round-trip mismatch")

            if spec.tier == 1:
                off = spec.bank_offset
                if bank_img[off : off + orig_len] != repacked_2bpp:
                    raise AssertionError(f"{lang}/{spec.id}: Tier 1 bank byte mismatch")
                if lang == "en" or spec.lang != "common":
                    tier1_rows.append(
                        {
                            "id": spec.id,
                            "group": spec.group,
                            "lang": spec.lang,
                            "bank": spec.bank,
                            "addr": spec.addr,
                            "tiles": spec.tile_count,
                            "bytes": orig_len,
                            "sha256": hashlib.sha256(repacked_2bpp).hexdigest(),
                        }
                    )
            else:
                assert spec.slot_capacity is not None
                dp_rle = compress_rle_optimal(repacked_2bpp, max_size=spec.slot_capacity)
                redec, consumed = decompress_rle(dp_rle, 0)
                if redec != raw_2bpp or consumed != len(dp_rle):
                    raise AssertionError(f"{lang}/{spec.id}: Tier 2 RLE-DP decode mismatch")
                if lang == "en" or spec.lang != "common":
                    tier2_rows.append(
                        {
                            "id": spec.id,
                            "group": spec.group,
                            "lang": spec.lang,
                            "bank": spec.bank,
                            "addr": spec.addr,
                            "tiles": spec.tile_count,
                            "raw_bytes": len(raw_2bpp),
                            "orig_rle": orig_len,
                            "slot_capacity": spec.slot_capacity,
                            "dp_rle": len(dp_rle),
                            "saved": orig_len - len(dp_rle),
                        }
                    )

    if verbose:
        t1_tiles = sum(r["tiles"] for r in tier1_rows)
        t1_bytes = sum(r["bytes"] for r in tier1_rows)
        print(f"Tier 1 Uncompressed 2bpp: {len(tier1_rows)} assets, {t1_tiles} tiles, {t1_bytes} B — 100% SHA-256 EXACT")
        print("-" * 92)
        print(f"{'TIER 2 ASSET':28s} {'LANG':6s} {'BANK':4s} {'ADDR':6s} {'TILES':5s} {'ORIG':5s} {'SLOT':5s} {'DP':5s} {'SAVED':6s}")
        print("-" * 92)
        for r in tier2_rows:
            print(
                f"{r['id']:28s} {r['lang']:6s} B{r['bank']:<3d} ${r['addr']:04X} "
                f"{r['tiles']:5d} {r['orig_rle']:5d} {r['slot_capacity']:5d} "
                f"{r['dp_rle']:5d} {r['saved']:+6d}"
            )
        print("-" * 92)
        tot_orig = sum(r["orig_rle"] for r in tier2_rows)
        tot_dp = sum(r["dp_rle"] for r in tier2_rows)
        tot_tiles = sum(r["tiles"] for r in tier2_rows)
        print(
            f"{'TOTAL TIER 2 (' + str(len(tier2_rows)) + ' streams)':28s} {'ALL':6s} {'':4s} {'':6s} "
            f"{tot_tiles:5d} {tot_orig:5d} {tot_orig:5d} {tot_dp:5d} {tot_orig - tot_dp:+6d}"
        )

    return {
        "tier1_count": len(tier1_rows),
        "tier2_count": len(tier2_rows),
        "tier1": tier1_rows,
        "tier2": tier2_rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Cave Noire editable graphics extractor, optimal DP RLE packer, and round-trip verifier."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--extract", action="store_true", help="Extract editable DMG indexed PNGs + index.json")
    mode.add_argument("--pack", action="store_true", help="Pack editable PNGs into patched 16 KB bank images")
    mode.add_argument("--verify", action="store_true", help="Verify full EN + JP Tier 1 & Tier 2 round-trips")

    parser.add_argument("--lang", choices=("en", "jp"), default="en", help="Language variant (default: en)")
    parser.add_argument("--tier", choices=("1", "2", "all"), default="all", help="Tier filter for --extract")
    parser.add_argument("--in", dest="in_dir", type=Path, help="Input PNG directory for --pack")
    parser.add_argument("--out", dest="out_dir", type=Path, help="Output directory for --extract or --pack")
    parser.add_argument(
        "--force-reencode-rle",
        action="store_true",
        help="With --pack, re-encode even unmodified Tier 2 PNGs using optimal DP RLE.",
    )
    args = parser.parse_args(argv)

    if args.verify:
        verify_all(verbose=True)
        print("OK: All Tier 1 (exact SHA-256) and Tier 2 (optimal-DP RLE lossless) graphics round-trips passed.")
        return 0

    if args.extract:
        if args.out_dir is None:
            parser.error("--extract requires --out <dir>")
        tier_val = None if args.tier == "all" else int(args.tier)
        idx = extract_to_dir(args.lang, args.out_dir, tier=tier_val)
        print(f"Extracted {idx['asset_count']} {args.lang.upper()} graphics PNGs + index.json to {args.out_dir}")
        return 0

    if args.pack:
        if args.in_dir is None or args.out_dir is None:
            parser.error("--pack requires both --in <dir> and --out <dir>")
        res = pack_from_dir(
            args.lang,
            args.in_dir,
            args.out_dir,
            force_reencode_rle=args.force_reencode_rle,
        )
        total_patched = sum(len(ids) for _img, ids in res.values())
        print(
            f"Packed {total_patched} {args.lang.upper()} asset override(s) across "
            f"{len(res)} 16 KB bank image(s) into {args.out_dir}"
        )
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
