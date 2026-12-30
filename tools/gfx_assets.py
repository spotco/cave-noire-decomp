#!/usr/bin/env python3
"""Deterministic editable graphics, tilemap, OAM & command-stream pipeline and
lossless round-trip tooling for Cave Noire (Step 4.2 + Step 9 / P9).

Operates exclusively on assembled 16 KB ROM bank images
(`export_assets_c.build_bank_image(bank, lang)`) so localized assets that span
`src/assets/` diff slice boundaries (such as Bank 2 JP 8x16 font `$44A6-$48AB`,
Bank 3 `$6FE5-$70F8` OAM templates, Bank 3 `$7568` UI tiles, Bank 4 `$41F4`,
and Bank 6 `$592A`) are handled cleanly without slice hazards.

Provides:
  - Game Boy 2bpp <-> Indexed DMG-palette PNG codec (strict dimension, palette,
    alpha, and trailing-padding validation).
  - Exact Konami RLE decoder matching `Call_000_1894_DecompressRle`
    (`c_src/gfx_loader.c`) and mathematically optimal Dynamic-Programming RLE
    encoder (`compress_rle_optimal`) supporting literals, repeat runs,
    incrementing runs, and 1bpp-to-2bpp plane expansion modes 0..6.
  - Declarative manifest loader (`tools/gfx_manifest.json`, zero pixel/byte
    payloads) covering:
      * Tier 1: 59 uncompressed 2bpp assets (Banks 2, 5, 6)
      * Tier 2: 21 standalone RLE 2bpp assets (Banks 2, 5, 6, 7)
      * Tier 3 (P9): Bank 3 OAM templates & `$9922` tilemap row, Bank 6 `$7C43`
        Quest Confirm sentences, Bank 3/4/5/6 command streams, screen RLE 2bpp
        tilesets (including non-16-byte-aligned streams via explicit trailing
        partial-tile sidecars and Bank 6 `$42BE/$4331` shared-tail handling),
        screen RLE BG/Window tilemaps, and the explicit bounded quirk guard for
        EN Bank 5 `$6534-$699B`.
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
VALID_ENCODINGS = frozenset(
    {
        "raw_2bpp",
        "konami_rle_2bpp",
        "konami_rle_tilemap",
        "oam_table",
        "raw_tilemap_table",
        "quest_confirm_sentences",
        "cmd_stream_table",
        "bounded_quirk_rle",
    }
)
TILE_ENCODINGS = frozenset({"raw_2bpp", "konami_rle_2bpp"})


@dataclass(frozen=True)
class ByteConstraint:
    rel_offset: int
    gb_addr: int
    expected: int
    reason: str


@dataclass(frozen=True)
class OamRecordSpec:
    name: str
    addr: int
    oam_count: int
    dest_oam_slot: str = ""
    notes: str = ""

    @property
    def byte_size(self) -> int:
        return self.oam_count * 4


@dataclass(frozen=True)
class TilemapRecordSpec:
    name: str
    addr: int
    rows: int
    cols: int
    vram_dst: str = ""
    notes: str = ""

    @property
    def byte_size(self) -> int:
        return self.rows * self.cols


@dataclass(frozen=True)
class CmdStreamEntrySpec:
    name: str
    addr: int
    byte_size: int
    tail_aliases: tuple[dict[str, Any], ...] = ()
    notes: str = ""


@dataclass(frozen=True)
class GfxAssetSpec:
    id: str
    tier: int
    group: str
    lang: str
    bank: int
    addr: int
    encoding: str
    rel_path: str
    tile_count: int = 0
    layout: str = "row_major"
    cols: int = 0
    rows: int = 0
    slot_capacity: int | None = None
    record_header_addr: int | None = None
    dest_header_addr: int | None = None
    dest_header_u16: int | None = None
    byte_constraints: tuple[ByteConstraint, ...] = ()
    aliases: tuple[dict[str, Any], ...] = ()
    notes: str = ""
    # Tier 3 / P9 extensions (all declarative metadata, zero pixel/byte payloads)
    trailing_bytes_count: int = 0
    trailing_sidecar_rel_path: str | None = None
    shared_tail_addr: int | None = None
    byte_size: int | None = None
    decompressed_size: int | None = None
    row_stride: int = 32
    ptr_table_base_addr: int | None = None
    quest_order: tuple[int, ...] = ()
    quest_rows: tuple[tuple[int, int], ...] = ()
    oam_records: tuple[OamRecordSpec, ...] = ()
    tilemap_records: tuple[TilemapRecordSpec, ...] = ()
    cmd_streams: tuple[CmdStreamEntrySpec, ...] = ()
    overrun_rle_len: int | None = None
    overrun_end_addr: int | None = None
    local_slice_bytes: int | None = None
    shared_overlap_start: int | None = None

    @property
    def bank_offset(self) -> int:
        return self.addr - 0x4000

    @property
    def raw_byte_size(self) -> int:
        return self.tile_count * 16 + self.trailing_bytes_count

    @property
    def whole_tiles_byte_size(self) -> int:
        return self.tile_count * 16

    @property
    def image_size(self) -> tuple[int, int]:
        return expected_image_size(self.layout, self.cols, self.rows)


def _parse_hex_or_int(val: Any) -> int:
    if isinstance(val, bool):
        raise ValueError(f"Expected int or hex string, got bool {val!r}")
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        return int(val, 0)
    raise ValueError(f"Expected int or hex string, got {val!r}")


def _parse_u8(val: Any, label: str) -> int:
    n = _parse_hex_or_int(val)
    if not (0 <= n <= 0xFF):
        raise ValueError(f"{label}: byte value {n} out of range 0..255")
    return n


def _parse_u16(val: Any, label: str) -> int:
    n = _parse_hex_or_int(val)
    if not (0 <= n <= 0xFFFF):
        raise ValueError(f"{label}: u16 value {n} out of range 0..65535")
    return n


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
    """Load and validate the declarative graphics manifest (zero pixel/byte payloads)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("schema_version") not in (1, 2):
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
        if tier not in (1, 2, 3):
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

        tile_count = 0
        layout = "row_major"
        cols = 0
        rows = 0
        slot_cap: int | None = None
        trailing_bytes_count = int(entry.get("trailing_bytes_count", 0))
        trailing_sidecar_rel_path: str | None = (
            str(entry["trailing_sidecar_rel_path"])
            if "trailing_sidecar_rel_path" in entry
            else None
        )
        shared_tail_addr: int | None = (
            _parse_hex_or_int(entry["shared_tail_addr"])
            if "shared_tail_addr" in entry
            else None
        )
        byte_size: int | None = int(entry["byte_size"]) if "byte_size" in entry else None
        decompressed_size: int | None = (
            int(entry["decompressed_size"]) if "decompressed_size" in entry else None
        )
        row_stride = int(entry.get("row_stride", 32))
        ptr_table_base_addr: int | None = (
            _parse_hex_or_int(entry["ptr_table_base_addr"])
            if "ptr_table_base_addr" in entry
            else None
        )
        quest_order: tuple[int, ...] = tuple(int(q) for q in entry.get("quest_order", ()))
        quest_rows: tuple[tuple[int, int], ...] = tuple(
            sorted((int(k), int(v)) for k, v in entry.get("quest_rows", {}).items())
        )
        oam_records: tuple[OamRecordSpec, ...] = ()
        tilemap_records: tuple[TilemapRecordSpec, ...] = ()
        cmd_streams: tuple[CmdStreamEntrySpec, ...] = ()
        overrun_rle_len: int | None = (
            int(entry["overrun_rle_len"]) if "overrun_rle_len" in entry else None
        )
        overrun_end_addr: int | None = (
            _parse_hex_or_int(entry["overrun_end_addr"])
            if "overrun_end_addr" in entry
            else None
        )
        local_slice_bytes: int | None = (
            int(entry["local_slice_bytes"]) if "local_slice_bytes" in entry else None
        )
        shared_overlap_start: int | None = (
            _parse_hex_or_int(entry["shared_overlap_start"])
            if "shared_overlap_start" in entry
            else None
        )

        if encoding in TILE_ENCODINGS:
            layout = str(entry["layout"])
            if layout not in VALID_LAYOUTS:
                raise ValueError(f"{aid}: unsupported layout {layout!r}")
            tile_count = int(entry["tile_count"])
            cols = int(entry["cols"])
            rows = int(entry["rows"])
            cap = layout_tile_capacity(layout, cols, rows)
            if tile_count <= 0 or tile_count > cap:
                raise ValueError(
                    f"{aid}: tile_count={tile_count} invalid for {layout} {cols}x{rows} (cap={cap})"
                )
            if layout == "sprite_8x16" and (tile_count % 2) != 0:
                raise ValueError(f"{aid}: sprite_8x16 requires even tile_count, got {tile_count}")
            if layout == "metatile_2x2_col" and (tile_count % 4) != 0:
                raise ValueError(
                    f"{aid}: metatile_2x2_col requires multiple-of-4 tile_count, got {tile_count}"
                )
            if not (0 <= trailing_bytes_count <= 15):
                raise ValueError(
                    f"{aid}: trailing_bytes_count={trailing_bytes_count} must be 0..15"
                )
            if trailing_bytes_count > 0:
                if encoding != "konami_rle_2bpp":
                    raise ValueError(f"{aid}: trailing_bytes_count only valid for konami_rle_2bpp")
                if not trailing_sidecar_rel_path:
                    raise ValueError(
                        f"{aid}: trailing_bytes_count={trailing_bytes_count} requires trailing_sidecar_rel_path"
                    )
            if encoding == "konami_rle_2bpp":
                slot_raw = entry.get("slot_capacity")
                if slot_raw is None or int(slot_raw) <= 0:
                    raise ValueError(f"{aid}: konami_rle_2bpp requires positive slot_capacity")
                slot_cap = int(slot_raw)
                if addr + slot_cap > 0x8000:
                    raise ValueError(
                        f"{aid}: slot 0x{addr:04X}+{slot_cap} overflows bank end $8000"
                    )
            else:
                if addr + tile_count * 16 > 0x8000:
                    raise ValueError(
                        f"{aid}: raw data 0x{addr:04X}+{tile_count*16} overflows bank end $8000"
                    )

        elif encoding == "konami_rle_tilemap":
            slot_raw = entry.get("slot_capacity")
            if slot_raw is None or int(slot_raw) <= 0:
                raise ValueError(f"{aid}: konami_rle_tilemap requires positive slot_capacity")
            slot_cap = int(slot_raw)
            if dst_u16 is None:
                raise ValueError(f"{aid}: konami_rle_tilemap requires dest_header_u16")
            if decompressed_size is None or decompressed_size <= 0:
                raise ValueError(f"{aid}: konami_rle_tilemap requires positive decompressed_size")
            if addr + 2 + slot_cap > 0x8000:
                raise ValueError(
                    f"{aid}: tilemap slot 0x{addr:04X}+2+{slot_cap} overflows bank end $8000"
                )
            if row_stride <= 0:
                raise ValueError(f"{aid}: row_stride must be > 0, got {row_stride}")

        elif encoding == "oam_table":
            if byte_size is None or byte_size <= 0 or (byte_size % 4) != 0:
                raise ValueError(f"{aid}: oam_table requires positive multiple-of-4 byte_size")
            if addr + byte_size > 0x8000:
                raise ValueError(f"{aid}: oam_table 0x{addr:04X}+{byte_size} overflows $8000")
            recs = []
            cur = addr
            for r in entry["records"]:
                ra = _parse_hex_or_int(r["addr"])
                oc = int(r["oam_count"])
                if oc <= 0:
                    raise ValueError(f"{aid}/{r['name']}: oam_count must be > 0")
                if ra != cur:
                    raise ValueError(
                        f"{aid}/{r['name']}: non-contiguous OAM record addr 0x{ra:04X} != 0x{cur:04X}"
                    )
                recs.append(
                    OamRecordSpec(
                        name=str(r["name"]),
                        addr=ra,
                        oam_count=oc,
                        dest_oam_slot=str(r.get("dest_oam_slot", "")),
                        notes=str(r.get("notes", "")),
                    )
                )
                cur += oc * 4
            if cur - addr != byte_size:
                raise ValueError(
                    f"{aid}: OAM records total {cur - addr} B != declared byte_size {byte_size} B"
                )
            oam_records = tuple(recs)

        elif encoding == "raw_tilemap_table":
            if byte_size is None or byte_size <= 0:
                raise ValueError(f"{aid}: raw_tilemap_table requires positive byte_size")
            if addr + byte_size > 0x8000:
                raise ValueError(f"{aid}: raw_tilemap_table 0x{addr:04X}+{byte_size} overflows $8000")
            trecs = []
            cur = addr
            for r in entry["records"]:
                ra = _parse_hex_or_int(r["addr"])
                rr = int(r["rows"])
                rc = int(r["cols"])
                if rr <= 0 or rc <= 0:
                    raise ValueError(f"{aid}/{r['name']}: rows/cols must be > 0")
                if ra != cur:
                    raise ValueError(
                        f"{aid}/{r['name']}: non-contiguous tilemap record addr 0x{ra:04X} != 0x{cur:04X}"
                    )
                trecs.append(
                    TilemapRecordSpec(
                        name=str(r["name"]),
                        addr=ra,
                        rows=rr,
                        cols=rc,
                        vram_dst=str(r.get("vram_dst", "")),
                        notes=str(r.get("notes", "")),
                    )
                )
                cur += rr * rc
            if cur - addr != byte_size:
                raise ValueError(
                    f"{aid}: tilemap records total {cur - addr} B != declared byte_size {byte_size} B"
                )
            tilemap_records = tuple(trecs)

        elif encoding == "quest_confirm_sentences":
            if ptr_table_base_addr is None or byte_size is None or byte_size <= 0:
                raise ValueError(
                    f"{aid}: quest_confirm_sentences requires ptr_table_base_addr and byte_size"
                )
            cols = int(entry["cols"])
            if cols != 13:
                raise ValueError(f"{aid}: quest_confirm_sentences cols must be 13, got {cols}")
            if len(quest_order) != 4 or set(quest_order) != {1, 2, 3, 4}:
                raise ValueError(f"{aid}: quest_order must be permutation of 1..4")
            qmap = dict(quest_rows)
            if set(qmap.keys()) != {1, 2, 3, 4}:
                raise ValueError(f"{aid}: quest_rows must cover quests 1..4")
            expected_sz = 8 + sum(3 + qmap[q] * cols for q in quest_order)
            if expected_sz != byte_size:
                raise ValueError(
                    f"{aid}: quest_confirm_sentences computed {expected_sz} B != byte_size {byte_size} B"
                )

        elif encoding == "cmd_stream_table":
            cstreams = []
            seen_ranges: list[tuple[int, int, str]] = []
            for s in entry["streams"]:
                sa = _parse_hex_or_int(s["addr"])
                ssz = int(s["byte_size"])
                sname = str(s["name"])
                if not (0x4000 <= sa and sa + ssz <= 0x8000) or ssz <= 0:
                    raise ValueError(f"{aid}/{sname}: invalid range 0x{sa:04X}+{ssz}")
                for lo, hi, oname in seen_ranges:
                    if not (sa + ssz <= lo or sa >= hi):
                        raise ValueError(
                            f"{aid}: overlapping cmd streams {sname} and {oname}"
                        )
                seen_ranges.append((sa, sa + ssz, sname))
                cstreams.append(
                    CmdStreamEntrySpec(
                        name=sname,
                        addr=sa,
                        byte_size=ssz,
                        tail_aliases=tuple(s.get("tail_aliases", ())),
                        notes=str(s.get("notes", "")),
                    )
                )
            cmd_streams = tuple(cstreams)
            byte_size = sum(cs.byte_size for cs in cmd_streams)

        elif encoding == "bounded_quirk_rle":
            if (
                dst_u16 is None
                or overrun_rle_len is None
                or overrun_end_addr is None
                or decompressed_size is None
                or local_slice_bytes is None
            ):
                raise ValueError(f"{aid}: bounded_quirk_rle missing required bound fields")
            if addr + 2 + overrun_rle_len - 1 != overrun_end_addr:
                raise ValueError(
                    f"{aid}: bounded_quirk_rle end mismatch 0x{addr + 2 + overrun_rle_len - 1:04X} != 0x{overrun_end_addr:04X}"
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
                rel_path=str(entry["rel_path"]),
                tile_count=tile_count,
                layout=layout,
                cols=cols,
                rows=rows,
                slot_capacity=slot_cap,
                record_header_addr=rec_hdr,
                dest_header_addr=dst_hdr,
                dest_header_u16=dst_u16,
                byte_constraints=constraints,
                aliases=tuple(entry.get("aliases", [])),
                notes=str(entry.get("notes", "")),
                trailing_bytes_count=trailing_bytes_count,
                trailing_sidecar_rel_path=trailing_sidecar_rel_path,
                shared_tail_addr=shared_tail_addr,
                byte_size=byte_size,
                decompressed_size=decompressed_size,
                row_stride=row_stride,
                ptr_table_base_addr=ptr_table_base_addr,
                quest_order=quest_order,
                quest_rows=quest_rows,
                oam_records=oam_records,
                tilemap_records=tilemap_records,
                cmd_streams=cmd_streams,
                overrun_rle_len=overrun_rle_len,
                overrun_end_addr=overrun_end_addr,
                local_slice_bytes=local_slice_bytes,
                shared_overlap_start=shared_overlap_start,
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
            raise ValueError(
                f"Compressed RLE stream ({len(out_empty)} B) exceeds slot capacity ({max_size} B)"
            )
        return out_empty

    inf = 10**9
    dp = [inf] * (n + 1)
    dp[n] = 0
    choice: list[tuple[str, int, int] | None] = [None] * n

    rep_len = [1] * n
    inc_len = [1] * n
    for i in range(n - 2, -1, -1):
        if data[i] == data[i + 1]:
            rep_len[i] = min(127, rep_len[i + 1] + 1)
        if ((data[i] + 1) & 0xFF) == data[i + 1]:
            inc_len[i] = min(127, inc_len[i + 1] + 1)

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
# Tier 3 / P9 Structured Asset Codecs (OAM, Tilemaps, Quest Confirm, Cmd Streams, Quirks)
# ---------------------------------------------------------------------------


def parse_cmd_stream(bank_img: bytes, gb_addr: int) -> tuple[list[dict[str, Any]], int]:
    """Parse `Call_000_16f9_ExecuteCommandStream` at `gb_addr`.

    Returns `(ops_list, byte_length)`.
    """
    start = gb_addr - 0x4000
    p = start
    n = len(bank_img)
    ops: list[dict[str, Any]] = []
    while True:
        if p >= n:
            raise ValueError(f"Truncated command stream starting at ${gb_addr:04X}")
        op = bank_img[p]
        p += 1
        if op == 1:
            if p + 4 > n:
                raise ValueError(f"Truncated op1 in command stream at ${gb_addr:04X}")
            src_addr = bank_img[p] | (bank_img[p + 1] << 8)
            tile_idx = bank_img[p + 2] | (bank_img[p + 3] << 8)
            vram_dst = ((tile_idx << 4) + 0x7800) & 0xFFFF
            p += 4
            ops.append(
                {
                    "op": 1,
                    "op_name": "rle_decompress",
                    "src_addr": f"0x{src_addr:04X}",
                    "tile_idx": tile_idx,
                    "vram_dst": f"0x{vram_dst:04X}",
                }
            )
        elif op == 2:
            if p + 5 > n:
                raise ValueError(f"Truncated op2 in command stream at ${gb_addr:04X}")
            dst_tile = bank_img[p] | (bank_img[p + 1] << 8)
            tile_count = bank_img[p + 2]
            b0 = bank_img[p + 3]
            b1 = bank_img[p + 4]
            hi_nib = b1 >> 4
            p += 5
            item: dict[str, Any] = {
                "op": 2,
                "op_name": "vram_copy_or_remap",
                "dst_tile_idx": dst_tile,
                "tile_count": tile_count,
                "b0": f"0x{b0:02X}",
                "b1": f"0x{b1:02X}",
            }
            if hi_nib & 1:
                if p >= n:
                    raise ValueError(f"Truncated op2 remap byte at ${gb_addr:04X}")
                item["remap"] = f"0x{bank_img[p]:02X}"
                p += 1
            ops.append(item)
        elif op == 3:
            if p + 5 > n:
                raise ValueError(f"Truncated op3 in command stream at ${gb_addr:04X}")
            src_addr = bank_img[p] | (bank_img[p + 1] << 8)
            dst_tile = bank_img[p + 2] | (bank_img[p + 3] << 8)
            tile_count = bank_img[p + 4]
            vram_dst = ((dst_tile << 4) + 0x7800) & 0xFFFF
            p += 5
            ops.append(
                {
                    "op": 3,
                    "op_name": "raw_copy",
                    "src_addr": f"0x{src_addr:04X}",
                    "dst_tile_idx": dst_tile,
                    "vram_dst": f"0x{vram_dst:04X}",
                    "tile_count": tile_count,
                }
            )
        else:
            ops.append({"op": op, "op_name": "eof"})
            break
    return ops, p - start


def serialize_cmd_stream(
    ops: list[dict[str, Any]], *, expected_byte_size: int, label: str
) -> bytes:
    """Serialize structured `$16F9` command-stream ops back to exact bytes."""
    if not isinstance(ops, list) or not ops:
        raise ValueError(f"{label}: ops must be a non-empty list")
    out = bytearray()
    terminated = False
    for idx, item in enumerate(ops):
        if terminated:
            raise ValueError(f"{label}: unexpected op after EOF terminator at index {idx}")
        if not isinstance(item, dict) or "op" not in item:
            raise ValueError(f"{label}: malformed op entry at index {idx}")
        op = _parse_u8(item["op"], f"{label}.ops[{idx}].op")
        if op == 1:
            src_addr = _parse_u16(item["src_addr"], f"{label}.ops[{idx}].src_addr")
            tile_idx = _parse_u16(item["tile_idx"], f"{label}.ops[{idx}].tile_idx")
            if not (0x4000 <= src_addr < 0x8000):
                raise ValueError(
                    f"{label}.ops[{idx}]: src_addr 0x{src_addr:04X} outside ROMX $4000-$7FFF"
                )
            if "vram_dst" in item:
                expected_vram = ((tile_idx << 4) + 0x7800) & 0xFFFF
                actual_vram = _parse_u16(item["vram_dst"], f"{label}.ops[{idx}].vram_dst")
                if actual_vram != expected_vram:
                    raise ValueError(
                        f"{label}.ops[{idx}]: vram_dst 0x{actual_vram:04X} != "
                        f"derived 0x{expected_vram:04X} for tile_idx={tile_idx}"
                    )
            out.append(1)
            out.extend((src_addr & 0xFF, (src_addr >> 8) & 0xFF))
            out.extend((tile_idx & 0xFF, (tile_idx >> 8) & 0xFF))
        elif op == 2:
            dst_tile = _parse_u16(item["dst_tile_idx"], f"{label}.ops[{idx}].dst_tile_idx")
            tile_count = _parse_u8(item["tile_count"], f"{label}.ops[{idx}].tile_count")
            b0 = _parse_u8(item["b0"], f"{label}.ops[{idx}].b0")
            b1 = _parse_u8(item["b1"], f"{label}.ops[{idx}].b1")
            out.append(2)
            out.extend((dst_tile & 0xFF, (dst_tile >> 8) & 0xFF))
            out.extend((tile_count, b0, b1))
            hi_nib = b1 >> 4
            if hi_nib & 1:
                if "remap" not in item:
                    raise ValueError(f"{label}.ops[{idx}]: op2 with hi_nib&1 requires 'remap'")
                out.append(_parse_u8(item["remap"], f"{label}.ops[{idx}].remap"))
            elif "remap" in item:
                raise ValueError(f"{label}.ops[{idx}]: unexpected 'remap' when hi_nib&1 == 0")
        elif op == 3:
            src_addr = _parse_u16(item["src_addr"], f"{label}.ops[{idx}].src_addr")
            dst_tile = _parse_u16(item["dst_tile_idx"], f"{label}.ops[{idx}].dst_tile_idx")
            tile_count = _parse_u8(item["tile_count"], f"{label}.ops[{idx}].tile_count")
            if not (0x4000 <= src_addr < 0x8000):
                raise ValueError(
                    f"{label}.ops[{idx}]: src_addr 0x{src_addr:04X} outside ROMX $4000-$7FFF"
                )
            if "vram_dst" in item:
                expected_vram = ((dst_tile << 4) + 0x7800) & 0xFFFF
                actual_vram = _parse_u16(item["vram_dst"], f"{label}.ops[{idx}].vram_dst")
                if actual_vram != expected_vram:
                    raise ValueError(
                        f"{label}.ops[{idx}]: vram_dst 0x{actual_vram:04X} != "
                        f"derived 0x{expected_vram:04X} for dst_tile_idx={dst_tile}"
                    )
            out.append(3)
            out.extend((src_addr & 0xFF, (src_addr >> 8) & 0xFF))
            out.extend((dst_tile & 0xFF, (dst_tile >> 8) & 0xFF))
            out.append(tile_count)
        else:
            out.append(op)
            terminated = True
    if not terminated:
        raise ValueError(f"{label}: command stream missing EOF terminator")
    if len(out) != expected_byte_size:
        raise ValueError(
            f"{label}: serialized command stream length {len(out)} B != expected {expected_byte_size} B"
        )
    return bytes(out)


def extract_cmd_stream_table(spec: GfxAssetSpec, bank_img: bytes) -> dict[str, Any]:
    """Extract all `$16F9` command streams declared in `spec` into editable JSON."""
    if spec.encoding != "cmd_stream_table":
        raise ValueError(f"{spec.id}: expected cmd_stream_table")
    streams_out: list[dict[str, Any]] = []
    for cs in spec.cmd_streams:
        ops, parsed_len = parse_cmd_stream(bank_img, cs.addr)
        if parsed_len != cs.byte_size:
            raise ValueError(
                f"{spec.id}/{cs.name}: parsed length {parsed_len} B != declared {cs.byte_size} B"
            )
        entry: dict[str, Any] = {
            "name": cs.name,
            "addr": f"0x{cs.addr:04X}",
            "byte_size": cs.byte_size,
            "ops": ops,
        }
        if cs.tail_aliases:
            entry["tail_aliases"] = list(cs.tail_aliases)
        if cs.notes:
            entry["notes"] = cs.notes
        streams_out.append(entry)
    return {
        "schema_version": 1,
        "id": spec.id,
        "encoding": spec.encoding,
        "bank": spec.bank,
        "stream_count": len(streams_out),
        "streams": streams_out,
    }


def pack_cmd_stream_table(spec: GfxAssetSpec, doc: dict[str, Any]) -> list[tuple[int, bytes]]:
    """Validate and serialize a `cmd_stream_table` JSON into `[(gb_addr, bytes), ...]`."""
    if doc.get("id") != spec.id:
        raise ValueError(f"{spec.id}: cmd_stream_table id mismatch: {doc.get('id')!r}")
    streams_in = doc.get("streams")
    if not isinstance(streams_in, list) or len(streams_in) != len(spec.cmd_streams):
        raise ValueError(
            f"{spec.id}: expected {len(spec.cmd_streams)} streams, got "
            f"{len(streams_in) if isinstance(streams_in, list) else type(streams_in).__name__}"
        )
    patches: list[tuple[int, bytes]] = []
    for cs, sdoc in zip(spec.cmd_streams, streams_in):
        if sdoc.get("name") != cs.name:
            raise ValueError(f"{spec.id}: stream name mismatch {sdoc.get('name')!r} != {cs.name!r}")
        if _parse_u16(sdoc.get("addr"), f"{spec.id}/{cs.name}.addr") != cs.addr:
            raise ValueError(
                f"{spec.id}/{cs.name}: stream addr mismatch {sdoc.get('addr')!r} != 0x{cs.addr:04X}"
            )
        raw = serialize_cmd_stream(
            sdoc.get("ops"), expected_byte_size=cs.byte_size, label=f"{spec.id}/{cs.name}"
        )
        patches.append((cs.addr, raw))
    return patches


def extract_oam_table(spec: GfxAssetSpec, bank_img: bytes) -> dict[str, Any]:
    """Extract a Bank 3 OAM template blob into structured, human-editable JSON."""
    if spec.encoding != "oam_table":
        raise ValueError(f"{spec.id}: expected oam_table")
    recs_out: list[dict[str, Any]] = []
    for r in spec.oam_records:
        off = r.addr - 0x4000
        sprites = []
        for i in range(r.oam_count):
            y, x, tile, attr = bank_img[off + i * 4 : off + i * 4 + 4]
            sprites.append(
                {
                    "y": y,
                    "x": x,
                    "tile": f"0x{tile:02X}",
                    "attr": f"0x{attr:02X}",
                }
            )
        rec_doc: dict[str, Any] = {
            "name": r.name,
            "addr": f"0x{r.addr:04X}",
            "oam_count": r.oam_count,
            "dest_oam_slot": r.dest_oam_slot,
            "sprites": sprites,
        }
        if r.notes:
            rec_doc["notes"] = r.notes
        recs_out.append(rec_doc)
    return {
        "schema_version": 1,
        "id": spec.id,
        "encoding": spec.encoding,
        "lang": spec.lang,
        "bank": spec.bank,
        "addr": f"0x{spec.addr:04X}",
        "byte_size": spec.byte_size,
        "record_count": len(recs_out),
        "records": recs_out,
    }


def pack_oam_table(spec: GfxAssetSpec, doc: dict[str, Any]) -> bytes:
    """Strictly validate and serialize an `oam_table` JSON back to raw OAM bytes."""
    if doc.get("id") != spec.id:
        raise ValueError(f"{spec.id}: oam_table id mismatch: {doc.get('id')!r}")
    recs_in = doc.get("records")
    if not isinstance(recs_in, list) or len(recs_in) != len(spec.oam_records):
        raise ValueError(
            f"{spec.id}: expected {len(spec.oam_records)} OAM records, got "
            f"{len(recs_in) if isinstance(recs_in, list) else type(recs_in).__name__}"
        )
    out = bytearray()
    for r, rdoc in zip(spec.oam_records, recs_in):
        if rdoc.get("name") != r.name:
            raise ValueError(f"{spec.id}: OAM record name mismatch {rdoc.get('name')!r} != {r.name!r}")
        if _parse_u16(rdoc.get("addr"), f"{spec.id}/{r.name}.addr") != r.addr:
            raise ValueError(
                f"{spec.id}/{r.name}: OAM record addr mismatch {rdoc.get('addr')!r} != 0x{r.addr:04X}"
            )
        sprites = rdoc.get("sprites")
        if not isinstance(sprites, list) or len(sprites) != r.oam_count:
            raise ValueError(
                f"{spec.id}/{r.name}: expected {r.oam_count} OAM sprites, got "
                f"{len(sprites) if isinstance(sprites, list) else type(sprites).__name__}"
            )
        for idx, sp in enumerate(sprites):
            if not isinstance(sp, dict):
                raise ValueError(f"{spec.id}/{r.name}[{idx}]: expected OAM dict")
            for k in ("y", "x", "tile", "attr"):
                if k not in sp:
                    raise ValueError(f"{spec.id}/{r.name}[{idx}]: missing OAM key {k!r}")
            out.append(_parse_u8(sp["y"], f"{spec.id}/{r.name}[{idx}].y"))
            out.append(_parse_u8(sp["x"], f"{spec.id}/{r.name}[{idx}].x"))
            out.append(_parse_u8(sp["tile"], f"{spec.id}/{r.name}[{idx}].tile"))
            out.append(_parse_u8(sp["attr"], f"{spec.id}/{r.name}[{idx}].attr"))
    assert spec.byte_size is not None
    if len(out) != spec.byte_size:
        raise ValueError(f"{spec.id}: packed OAM table {len(out)} B != expected {spec.byte_size} B")
    return bytes(out)


def extract_raw_tilemap_table(spec: GfxAssetSpec, bank_img: bytes) -> dict[str, Any]:
    """Extract a structured raw tilemap table (e.g. Bank 3 `$6F28-$6F4B`) to JSON."""
    if spec.encoding != "raw_tilemap_table":
        raise ValueError(f"{spec.id}: expected raw_tilemap_table")
    recs_out: list[dict[str, Any]] = []
    for r in spec.tilemap_records:
        off = r.addr - 0x4000
        grid = []
        for row_i in range(r.rows):
            row_bytes = bank_img[off + row_i * r.cols : off + (row_i + 1) * r.cols]
            grid.append([f"0x{b:02X}" for b in row_bytes])
        rec_doc: dict[str, Any] = {
            "name": r.name,
            "addr": f"0x{r.addr:04X}",
            "rows": r.rows,
            "cols": r.cols,
            "vram_dst": r.vram_dst,
            "grid": grid,
        }
        if r.notes:
            rec_doc["notes"] = r.notes
        recs_out.append(rec_doc)
    return {
        "schema_version": 1,
        "id": spec.id,
        "encoding": spec.encoding,
        "lang": spec.lang,
        "bank": spec.bank,
        "addr": f"0x{spec.addr:04X}",
        "byte_size": spec.byte_size,
        "records": recs_out,
    }


def pack_raw_tilemap_table(spec: GfxAssetSpec, doc: dict[str, Any]) -> bytes:
    """Strictly validate and serialize a `raw_tilemap_table` JSON back to raw bytes."""
    if doc.get("id") != spec.id:
        raise ValueError(f"{spec.id}: raw_tilemap_table id mismatch: {doc.get('id')!r}")
    recs_in = doc.get("records")
    if not isinstance(recs_in, list) or len(recs_in) != len(spec.tilemap_records):
        raise ValueError(
            f"{spec.id}: expected {len(spec.tilemap_records)} tilemap records, got "
            f"{len(recs_in) if isinstance(recs_in, list) else type(recs_in).__name__}"
        )
    out = bytearray()
    for r, rdoc in zip(spec.tilemap_records, recs_in):
        if rdoc.get("name") != r.name:
            raise ValueError(f"{spec.id}: record name mismatch {rdoc.get('name')!r} != {r.name!r}")
        if _parse_u16(rdoc.get("addr"), f"{spec.id}/{r.name}.addr") != r.addr:
            raise ValueError(
                f"{spec.id}/{r.name}: record addr mismatch {rdoc.get('addr')!r} != 0x{r.addr:04X}"
            )
        grid = rdoc.get("grid")
        if not isinstance(grid, list) or len(grid) != r.rows:
            raise ValueError(
                f"{spec.id}/{r.name}: expected {r.rows} rows, got "
                f"{len(grid) if isinstance(grid, list) else type(grid).__name__}"
            )
        for ri, row in enumerate(grid):
            if not isinstance(row, list) or len(row) != r.cols:
                raise ValueError(
                    f"{spec.id}/{r.name}[row {ri}]: expected {r.cols} cols, got "
                    f"{len(row) if isinstance(row, list) else type(row).__name__}"
                )
            for ci, cell in enumerate(row):
                out.append(_parse_u8(cell, f"{spec.id}/{r.name}[{ri}][{ci}]"))
    assert spec.byte_size is not None
    if len(out) != spec.byte_size:
        raise ValueError(f"{spec.id}: packed length {len(out)} B != expected {spec.byte_size} B")
    return bytes(out)


def extract_quest_confirm_sentences(spec: GfxAssetSpec, bank_img: bytes) -> dict[str, Any]:
    """Extract Bank 6 `$7C43` Quest Confirm pointer table & 4 sentence tilemaps."""
    if spec.encoding != "quest_confirm_sentences":
        raise ValueError(f"{spec.id}: expected quest_confirm_sentences")
    assert spec.ptr_table_base_addr is not None
    qrows_expected = dict(spec.quest_rows)
    quests_out: list[dict[str, Any]] = []
    for q in (1, 2, 3, 4):
        poff = (spec.ptr_table_base_addr + q * 2) - 0x4000
        rec_addr = bank_img[poff] | (bank_img[poff + 1] << 8)
        roff = rec_addr - 0x4000
        vram_dst = bank_img[roff] | (bank_img[roff + 1] << 8)
        rows = bank_img[roff + 2]
        if rows != qrows_expected[q]:
            raise ValueError(
                f"{spec.id}: Q{q} at ${rec_addr:04X} has rows={rows}, expected {qrows_expected[q]}"
            )
        grid = []
        base = roff + 3
        for ri in range(rows):
            row_bytes = bank_img[base + ri * spec.cols : base + (ri + 1) * spec.cols]
            grid.append([f"0x{b:02X}" for b in row_bytes])
        quests_out.append(
            {
                "quest_type": q,
                "record_addr": f"0x{rec_addr:04X}",
                "vram_dst": f"0x{vram_dst:04X}",
                "rows": rows,
                "cols": spec.cols,
                "grid": grid,
            }
        )
    return {
        "schema_version": 1,
        "id": spec.id,
        "encoding": spec.encoding,
        "lang": spec.lang,
        "bank": spec.bank,
        "ptr_table_base_addr": f"0x{spec.ptr_table_base_addr:04X}",
        "addr": f"0x{spec.addr:04X}",
        "byte_size": spec.byte_size,
        "cols": spec.cols,
        "quest_order": list(spec.quest_order),
        "quests": quests_out,
    }


def pack_quest_confirm_sentences(spec: GfxAssetSpec, doc: dict[str, Any]) -> bytes:
    """Validate and serialize Bank 6 `$7C43` Quest Confirm sentences (`$7C45-$7D0E`)."""
    if doc.get("id") != spec.id:
        raise ValueError(f"{spec.id}: quest_confirm_sentences id mismatch: {doc.get('id')!r}")
    if int(doc.get("cols", -1)) != spec.cols:
        raise ValueError(f"{spec.id}: cols must be {spec.cols}, got {doc.get('cols')!r}")
    if "quest_order" in doc and doc["quest_order"] != list(spec.quest_order):
        raise ValueError(
            f"{spec.id}: quest_order {doc['quest_order']!r} != manifest {list(spec.quest_order)!r}"
        )
    quests_in = doc.get("quests")
    if not isinstance(quests_in, list) or len(quests_in) != 4:
        raise ValueError(f"{spec.id}: expected 4 quest sentence blocks")

    by_q: dict[int, dict[str, Any]] = {}
    for qdoc in quests_in:
        q = int(qdoc.get("quest_type", -1))
        if q not in (1, 2, 3, 4) or q in by_q:
            raise ValueError(f"{spec.id}: invalid or duplicate quest_type {q!r}")
        by_q[q] = qdoc

    # Serialize records in exact physical quest_order (e.g. [2, 3, 4, 1]) starting at addr + 8
    cur_addr = spec.addr + 8
    rec_addrs: dict[int, int] = {}
    records_buf = bytearray()
    for q in spec.quest_order:
        qdoc = by_q[q]
        vram_dst = _parse_u16(qdoc.get("vram_dst"), f"{spec.id}.Q{q}.vram_dst")
        if not (0x9800 <= vram_dst <= 0x9FFF):
            raise ValueError(
                f"{spec.id}.Q{q}: vram_dst 0x{vram_dst:04X} outside BG/Window VRAM $9800-$9FFF"
            )
        rows = int(qdoc.get("rows", -1))
        if rows <= 0 or rows > 18:
            raise ValueError(f"{spec.id}.Q{q}: invalid rows={rows}")
        if int(qdoc.get("cols", spec.cols)) != spec.cols:
            raise ValueError(
                f"{spec.id}.Q{q}: cols must be {spec.cols}, got {qdoc.get('cols')!r}"
            )
        grid = qdoc.get("grid")
        if not isinstance(grid, list) or len(grid) != rows:
            raise ValueError(
                f"{spec.id}.Q{q}: grid row count {len(grid) if isinstance(grid, list) else -1} != rows {rows}"
            )
        rec_addrs[q] = cur_addr
        rec_bytes = bytearray()
        rec_bytes.extend((vram_dst & 0xFF, (vram_dst >> 8) & 0xFF, rows))
        for ri, row in enumerate(grid):
            if not isinstance(row, list) or len(row) != spec.cols:
                raise ValueError(
                    f"{spec.id}.Q{q}[row {ri}]: expected {spec.cols} cols, got "
                    f"{len(row) if isinstance(row, list) else type(row).__name__}"
                )
            for ci, cell in enumerate(row):
                rec_bytes.append(_parse_u8(cell, f"{spec.id}.Q{q}[{ri}][{ci}]"))
        records_buf.extend(rec_bytes)
        cur_addr += len(rec_bytes)

    assert spec.byte_size is not None
    total_len = 8 + len(records_buf)
    if total_len != spec.byte_size:
        raise ValueError(
            f"{spec.id}: packed quest confirm sentences size {total_len} B != slot {spec.byte_size} B"
        )

    out = bytearray()
    for q in (1, 2, 3, 4):
        ra = rec_addrs[q]
        out.extend((ra & 0xFF, (ra >> 8) & 0xFF))
    out.extend(records_buf)
    return bytes(out)


def extract_rle_tilemap(spec: GfxAssetSpec, bank_img: bytes) -> tuple[dict[str, Any], bytes, int]:
    """Extract a `konami_rle_tilemap` (2B VRAM dest header + RLE stream) to editable JSON.

    Returns `(json_doc, decompressed_bytes, orig_rle_len)`.
    """
    if spec.encoding != "konami_rle_tilemap":
        raise ValueError(f"{spec.id}: expected konami_rle_tilemap")
    assert spec.dest_header_u16 is not None and spec.decompressed_size is not None
    assert spec.slot_capacity is not None
    off = spec.bank_offset
    actual_dst = bank_img[off] | (bank_img[off + 1] << 8)
    if actual_dst != spec.dest_header_u16:
        raise ValueError(
            f"{spec.id}: tilemap dest header at ${spec.addr:04X} is ${actual_dst:04X}, "
            f"expected ${spec.dest_header_u16:04X}"
        )
    dec, comp_len = decompress_rle(bank_img, off + 2)
    if len(dec) != spec.decompressed_size:
        raise ValueError(
            f"{spec.id}: tilemap decompressed {len(dec)} B != expected {spec.decompressed_size} B"
        )
    if comp_len > spec.slot_capacity:
        raise ValueError(
            f"{spec.id}: tilemap RLE stream ({comp_len} B) exceeds slot_capacity ({spec.slot_capacity} B)"
        )
    rows: list[list[str]] = []
    stride = spec.row_stride
    for i in range(0, len(dec), stride):
        rows.append([f"0x{b:02X}" for b in dec[i : i + stride]])
    doc = {
        "schema_version": 1,
        "id": spec.id,
        "encoding": spec.encoding,
        "lang": spec.lang,
        "bank": spec.bank,
        "addr": f"0x{spec.addr:04X}",
        "vram_dst": f"0x{actual_dst:04X}",
        "decompressed_size": spec.decompressed_size,
        "slot_capacity": spec.slot_capacity,
        "row_stride": stride,
        "rows": rows,
    }
    return doc, dec, comp_len


def pack_rle_tilemap(
    spec: GfxAssetSpec,
    doc: dict[str, Any],
    *,
    bank_img: bytes | None = None,
    force_reencode_rle: bool = False,
) -> tuple[bytes, bool]:
    """Validate and encode a `konami_rle_tilemap` JSON back to `2B_dst + RLE_bytes`.

    Returns `(full_encoded_with_2b_header, was_reencoded_rle)`.
    """
    if doc.get("id") != spec.id:
        raise ValueError(f"{spec.id}: tilemap id mismatch: {doc.get('id')!r}")
    assert spec.dest_header_u16 is not None and spec.decompressed_size is not None
    assert spec.slot_capacity is not None
    vram_dst = _parse_u16(doc.get("vram_dst"), f"{spec.id}.vram_dst")
    if vram_dst != spec.dest_header_u16:
        raise ValueError(
            f"{spec.id}: vram_dst 0x{vram_dst:04X} != manifest dest_header_u16 0x{spec.dest_header_u16:04X}"
        )
    rows = doc.get("rows")
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{spec.id}: rows must be a non-empty list")
    flat = bytearray()
    for ri, row in enumerate(rows):
        if not isinstance(row, list):
            raise ValueError(f"{spec.id}: rows[{ri}] must be a list")
        for ci, cell in enumerate(row):
            flat.append(_parse_u8(cell, f"{spec.id}.rows[{ri}][{ci}]"))
    if len(flat) != spec.decompressed_size:
        raise ValueError(
            f"{spec.id}: flattened tilemap length {len(flat)} B != expected {spec.decompressed_size} B"
        )
    raw_dec = bytes(flat)
    hdr = bytes((vram_dst & 0xFF, (vram_dst >> 8) & 0xFF))

    if bank_img is not None and not force_reencode_rle:
        _orig_doc, orig_dec, orig_comp_len = extract_rle_tilemap(spec, bank_img)
        if raw_dec == orig_dec:
            off = spec.bank_offset
            return bank_img[off : off + 2 + orig_comp_len], False

    rle = compress_rle_optimal(raw_dec, max_size=spec.slot_capacity)
    redec, consumed = decompress_rle(rle, 0)
    if redec != raw_dec or consumed != len(rle):
        raise RuntimeError(f"{spec.id}: internal tilemap RLE round-trip self-check failed")
    return hdr + rle, True


def extract_bounded_quirk_rle(spec: GfxAssetSpec, bank_img: bytes) -> dict[str, Any]:
    """Verify and extract a `bounded_quirk_rle` (e.g. EN Bank 5 `$6534-$699B` overrun)."""
    if spec.encoding != "bounded_quirk_rle":
        raise ValueError(f"{spec.id}: expected bounded_quirk_rle")
    assert (
        spec.dest_header_u16 is not None
        and spec.overrun_rle_len is not None
        and spec.overrun_end_addr is not None
        and spec.decompressed_size is not None
        and spec.local_slice_bytes is not None
    )
    off = spec.bank_offset
    actual_dst = bank_img[off] | (bank_img[off + 1] << 8)
    if actual_dst != spec.dest_header_u16:
        raise ValueError(
            f"{spec.id}: quirk dest header at ${spec.addr:04X} is ${actual_dst:04X}, "
            f"expected ${spec.dest_header_u16:04X}"
        )
    dec, comp_len = decompress_rle(bank_img, off + 2)
    actual_end = spec.addr + 2 + comp_len - 1
    if comp_len != spec.overrun_rle_len or actual_end != spec.overrun_end_addr:
        raise ValueError(
            f"{spec.id}: quirk RLE overrun bounds mismatch: got {comp_len}B ending ${actual_end:04X}, "
            f"expected {spec.overrun_rle_len}B ending ${spec.overrun_end_addr:04X}"
        )
    if len(dec) != spec.decompressed_size:
        raise ValueError(
            f"{spec.id}: quirk decompressed {len(dec)}B != expected {spec.decompressed_size}B"
        )
    local_bytes = bank_img[off : off + spec.local_slice_bytes]
    full_rle_bytes = bank_img[off + 2 : off + 2 + comp_len]
    rows: list[list[str]] = []
    stride = spec.row_stride
    for i in range(0, len(dec), stride):
        rows.append([f"0x{b:02X}" for b in dec[i : i + stride]])
    return {
        "schema_version": 1,
        "id": spec.id,
        "encoding": spec.encoding,
        "lang": spec.lang,
        "bank": spec.bank,
        "addr": f"0x{spec.addr:04X}",
        "vram_dst": f"0x{actual_dst:04X}",
        "overrun_rle_len": comp_len,
        "overrun_end_addr": f"0x{actual_end:04X}",
        "decompressed_size": len(dec),
        "local_slice_bytes": spec.local_slice_bytes,
        "shared_overlap_start": (
            f"0x{spec.shared_overlap_start:04X}" if spec.shared_overlap_start is not None else None
        ),
        "local_slice_sha256": hashlib.sha256(local_bytes).hexdigest(),
        "full_rle_sha256": hashlib.sha256(full_rle_bytes).hexdigest(),
        "decompressed_sha256": hashlib.sha256(dec).hexdigest(),
        "notes": spec.notes,
        "decompressed_preview_rows": rows,
    }


def validate_bounded_quirk_rle(spec: GfxAssetSpec, doc: dict[str, Any], bank_img: bytes) -> None:
    """Strictly verify a `bounded_quirk_rle` JSON guard against the (patched) 16 KB bank."""
    if doc.get("id") != spec.id:
        raise ValueError(f"{spec.id}: quirk id mismatch: {doc.get('id')!r}")
    assert (
        spec.dest_header_u16 is not None
        and spec.overrun_rle_len is not None
        and spec.overrun_end_addr is not None
        and spec.decompressed_size is not None
        and spec.local_slice_bytes is not None
    )
    if _parse_u16(doc.get("vram_dst"), f"{spec.id}.vram_dst") != spec.dest_header_u16:
        raise ValueError(f"{spec.id}: tampered quirk vram_dst {doc.get('vram_dst')!r}")
    if int(doc.get("overrun_rle_len", -1)) != spec.overrun_rle_len:
        raise ValueError(
            f"{spec.id}: tampered quirk overrun_rle_len {doc.get('overrun_rle_len')!r} != {spec.overrun_rle_len}"
        )
    if _parse_u16(doc.get("overrun_end_addr"), f"{spec.id}.overrun_end_addr") != spec.overrun_end_addr:
        raise ValueError(
            f"{spec.id}: tampered quirk overrun_end_addr {doc.get('overrun_end_addr')!r} != 0x{spec.overrun_end_addr:04X}"
        )
    if int(doc.get("decompressed_size", -1)) != spec.decompressed_size:
        raise ValueError(
            f"{spec.id}: tampered quirk decompressed_size {doc.get('decompressed_size')!r} != {spec.decompressed_size}"
        )
    if int(doc.get("local_slice_bytes", -1)) != spec.local_slice_bytes:
        raise ValueError(
            f"{spec.id}: tampered quirk local_slice_bytes {doc.get('local_slice_bytes')!r} != {spec.local_slice_bytes}"
        )
    live = extract_bounded_quirk_rle(spec, bank_img)
    for key in ("local_slice_sha256", "full_rle_sha256", "decompressed_sha256"):
        if doc.get(key) != live[key]:
            raise ValueError(
                f"{spec.id}: bounded quirk {key} mismatch ({doc.get(key)!r} != {live[key]!r}); "
                f"EN Bank 5 $6534-$699B overrun region was altered or collided with an overlapping override"
            )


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


def extract_asset_2bpp_with_trailing(
    spec: GfxAssetSpec, bank_img: bytes
) -> tuple[bytes, bytes, int]:
    """Extract `(whole_tiles_2bpp, trailing_raw_bytes, encoded_byte_length)` for tile assets.

    Cleanly handles:
      - Standard `raw_2bpp` and 16-byte-aligned `konami_rle_2bpp` (`trailing_raw_bytes == b""`).
      - Non-16-byte-aligned `konami_rle_2bpp` (`trailing_bytes_count in 1..15`, e.g.,
        Bank 3 `$7568` EN `mod16=12`, Bank 6 `$701A` EN `mod16=15`, Bank 6 `$7D1B` EN `mod16=15`).
      - Shared-tail `konami_rle_2bpp` (`shared_tail_addr`, e.g., Bank 6 `$42BE -> $4331`).
    """
    validate_bank_invariants(spec, bank_img)
    off = spec.bank_offset
    if spec.encoding == "raw_2bpp":
        nbytes = spec.whole_tiles_byte_size
        raw = bank_img[off : off + nbytes]
        if len(raw) != nbytes:
            raise ValueError(f"{spec.id}: short read {len(raw)} != {nbytes}")
        for bc in spec.byte_constraints:
            if raw[bc.rel_offset] != bc.expected:
                raise ValueError(
                    f"{spec.id}: source bank violates constraint at ${bc.gb_addr:04X}: "
                    f"got 0x{raw[bc.rel_offset]:02X}, expected 0x{bc.expected:02X}"
                )
        return raw, b"", nbytes

    if spec.encoding == "konami_rle_2bpp":
        assert spec.slot_capacity is not None
        if spec.shared_tail_addr is not None:
            # Original stream lacks an EOF at shared_tail_addr and flows into tail.
            dec_full, _comp_full = decompress_rle(bank_img, off)
            dec_tail, _comp_tail = decompress_rle(bank_img, spec.shared_tail_addr - 0x4000)
            prefix_bytes = spec.whole_tiles_byte_size
            expected_prefix_slot = spec.shared_tail_addr - spec.addr
            if expected_prefix_slot != spec.slot_capacity:
                raise ValueError(
                    f"{spec.id}: shared_tail_addr ${spec.shared_tail_addr:04X} - ${spec.addr:04X} "
                    f"!= slot_capacity {spec.slot_capacity}"
                )
            if len(dec_full) == prefix_bytes:
                # Already cleanly terminated within prefix slot (e.g. re-encoded bank)
                return dec_full, b"", spec.slot_capacity
            if len(dec_full) != prefix_bytes + len(dec_tail) or dec_full[prefix_bytes:] != dec_tail:
                raise ValueError(
                    f"{spec.id}: shared-tail invariant failed at ${spec.shared_tail_addr:04X}"
                )
            return dec_full[:prefix_bytes], b"", spec.slot_capacity

        raw, comp_len = decompress_rle(bank_img, off)
        expected_total = spec.raw_byte_size
        if len(raw) != expected_total:
            raise ValueError(
                f"{spec.id}: decompressed {len(raw)} B != expected {expected_total} B "
                f"({spec.tile_count} tiles + {spec.trailing_bytes_count} trailing B)"
            )
        if comp_len > spec.slot_capacity:
            raise ValueError(
                f"{spec.id}: original RLE stream ({comp_len} B) exceeds manifest "
                f"slot_capacity ({spec.slot_capacity} B)"
            )
        whole = raw[: spec.whole_tiles_byte_size]
        trailing = raw[spec.whole_tiles_byte_size :]
        return whole, trailing, comp_len

    raise ValueError(f"{spec.id}: unsupported tile encoding {spec.encoding!r}")


def extract_asset_2bpp(spec: GfxAssetSpec, bank_img: bytes) -> tuple[bytes, int]:
    """Extract raw 2bpp bytes for `spec` from a 16 KB bank image (aligned streams)."""
    whole, trailing, comp_len = extract_asset_2bpp_with_trailing(spec, bank_img)
    return whole + trailing, comp_len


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


def _read_trailing_sidecar(spec: GfxAssetSpec, sidecar_path: Path) -> bytes:
    """Read and strictly validate a non-16-byte-aligned trailing-bytes sidecar JSON."""
    if not sidecar_path.is_file():
        raise ValueError(
            f"{spec.id}: non-16-byte-aligned tileset requires trailing sidecar JSON at {sidecar_path} "
            f"(expected {spec.trailing_bytes_count} trailing partial-tile bytes)"
        )
    doc = json.loads(sidecar_path.read_text(encoding="utf-8"))
    if doc.get("id") != spec.id:
        raise ValueError(f"{spec.id}: trailing sidecar id mismatch: {doc.get('id')!r}")
    if int(doc.get("trailing_bytes_count", -1)) != spec.trailing_bytes_count:
        raise ValueError(
            f"{spec.id}: trailing_bytes_count mismatch: got {doc.get('trailing_bytes_count')!r}, "
            f"expected {spec.trailing_bytes_count}"
        )
    tlist = doc.get("trailing_bytes")
    if not isinstance(tlist, list) or len(tlist) != spec.trailing_bytes_count:
        raise ValueError(
            f"{spec.id}: trailing_bytes length mismatch: got "
            f"{len(tlist) if isinstance(tlist, list) else type(tlist).__name__}, "
            f"expected {spec.trailing_bytes_count}"
        )
    return bytes(_parse_u8(b, f"{spec.id}.trailing_bytes[{i}]") for i, b in enumerate(tlist))


def pack_asset_from_png(
    spec: GfxAssetSpec,
    png_path: Path,
    *,
    bank_img: bytes | None = None,
    force_reencode_rle: bool = False,
    trailing_sidecar_path: Path | None = None,
) -> tuple[bytes, bool]:
    """Read `png_path`, validate strictly, and encode into bank-ready bytes.

    Returns `(encoded_bytes, was_reencoded_rle)`.
    When `bank_img` is given and `force_reencode_rle=False`, unchanged RLE
    PNGs (and matching trailing sidecar, if any) return the bank's original RLE
    bytes verbatim so selective edits never cause unintended churn.
    """
    whole_2bpp = png_to_tiles_2bpp(png_path, spec.tile_count, spec.layout, spec.cols, spec.rows)
    trailing = b""
    if spec.trailing_bytes_count > 0:
        if trailing_sidecar_path is None:
            raise ValueError(
                f"{spec.id}: non-16-byte-aligned tileset ({spec.trailing_bytes_count} trailing B) "
                f"requires trailing_sidecar_path"
            )
        trailing = _read_trailing_sidecar(spec, trailing_sidecar_path)

    full_raw = whole_2bpp + trailing
    validate_encoded_constraints(spec, full_raw)

    if spec.encoding == "raw_2bpp":
        return full_raw, False

    if spec.encoding == "konami_rle_2bpp":
        assert spec.slot_capacity is not None
        if bank_img is not None and not force_reencode_rle:
            orig_whole, orig_trailing, orig_comp_len = extract_asset_2bpp_with_trailing(
                spec, bank_img
            )
            if whole_2bpp == orig_whole and trailing == orig_trailing:
                off = spec.bank_offset
                return bank_img[off : off + orig_comp_len], False

        rle = compress_rle_optimal(full_raw, max_size=spec.slot_capacity)
        dec, consumed = decompress_rle(rle, 0)
        if dec != full_raw or consumed != len(rle):
            raise RuntimeError(f"{spec.id}: internal RLE round-trip self-check failed")
        return rle, True

    raise ValueError(f"{spec.id}: unsupported tile encoding {spec.encoding!r}")


def apply_gfx_dir_overrides(
    bank: int,
    bank_img: bytes,
    lang: str,
    gfx_dir: Path,
    *,
    manifest_path: Path = MANIFEST_PATH,
    force_reencode_rle: bool = False,
) -> tuple[bytes, list[str]]:
    """Patch any present Tier 1 / Tier 2 / Tier 3 overrides from `gfx_dir` into a 16 KB bank image.

    Returns `(patched_16kb_bank_bytes, list_of_patched_asset_ids)`.
    Preserves all non-overridden bytes and enforces all slot capacities, byte
    constraints, trailing partial-tile invariants, and bounded quirk guards.
    """
    if len(bank_img) != 0x4000:
        raise ValueError(f"Bank {bank} image must be 16384 B, got {len(bank_img)}")
    if not gfx_dir.is_dir():
        raise FileNotFoundError(f"--gfx-dir does not exist or is not a directory: {gfx_dir}")

    specs = filter_assets(load_manifest(manifest_path), lang=lang, bank=bank)
    buf = bytearray(bank_img)
    patched: list[str] = []
    quirk_specs: list[GfxAssetSpec] = []

    for spec in specs:
        if spec.encoding == "bounded_quirk_rle":
            quirk_specs.append(spec)
            continue

        asset_path = gfx_dir / spec.rel_path
        if not asset_path.is_file():
            continue

        validate_bank_invariants(spec, bytes(buf))
        off = spec.bank_offset

        if spec.encoding in TILE_ENCODINGS:
            sidecar_path = (
                gfx_dir / spec.trailing_sidecar_rel_path
                if spec.trailing_sidecar_rel_path is not None
                else None
            )
            encoded, reencoded_rle = pack_asset_from_png(
                spec,
                asset_path,
                bank_img=bank_img,
                force_reencode_rle=force_reencode_rle,
                trailing_sidecar_path=sidecar_path,
            )
            if spec.encoding == "raw_2bpp":
                if len(encoded) != spec.whole_tiles_byte_size:
                    raise ValueError(
                        f"{spec.id}: raw length mismatch {len(encoded)} != {spec.whole_tiles_byte_size}"
                    )
                buf[off : off + len(encoded)] = encoded
            else:
                assert spec.slot_capacity is not None
                if len(encoded) > spec.slot_capacity:
                    raise ValueError(
                        f"{spec.id}: RLE length {len(encoded)} > slot_capacity {spec.slot_capacity}"
                    )
                buf[off : off + len(encoded)] = encoded
                if reencoded_rle and len(encoded) < spec.slot_capacity:
                    buf[off + len(encoded) : off + spec.slot_capacity] = b"\x00" * (
                        spec.slot_capacity - len(encoded)
                    )
            patched.append(spec.id)

        elif spec.encoding == "konami_rle_tilemap":
            assert spec.slot_capacity is not None
            doc = json.loads(asset_path.read_text(encoding="utf-8"))
            encoded, reencoded_rle = pack_rle_tilemap(
                spec, doc, bank_img=bank_img, force_reencode_rle=force_reencode_rle
            )
            max_total = 2 + spec.slot_capacity
            if len(encoded) > max_total:
                raise ValueError(
                    f"{spec.id}: tilemap length {len(encoded)} > 2 + slot_capacity {max_total}"
                )
            buf[off : off + len(encoded)] = encoded
            if reencoded_rle and len(encoded) < max_total:
                buf[off + len(encoded) : off + max_total] = b"\x00" * (max_total - len(encoded))
            patched.append(spec.id)

        elif spec.encoding == "oam_table":
            doc = json.loads(asset_path.read_text(encoding="utf-8"))
            encoded = pack_oam_table(spec, doc)
            buf[off : off + len(encoded)] = encoded
            patched.append(spec.id)

        elif spec.encoding == "raw_tilemap_table":
            doc = json.loads(asset_path.read_text(encoding="utf-8"))
            encoded = pack_raw_tilemap_table(spec, doc)
            buf[off : off + len(encoded)] = encoded
            patched.append(spec.id)

        elif spec.encoding == "quest_confirm_sentences":
            doc = json.loads(asset_path.read_text(encoding="utf-8"))
            encoded = pack_quest_confirm_sentences(spec, doc)
            buf[off : off + len(encoded)] = encoded
            patched.append(spec.id)

        elif spec.encoding == "cmd_stream_table":
            doc = json.loads(asset_path.read_text(encoding="utf-8"))
            for cs_addr, cs_bytes in pack_cmd_stream_table(spec, doc):
                coff = cs_addr - 0x4000
                buf[coff : coff + len(cs_bytes)] = cs_bytes
            patched.append(spec.id)

        else:
            raise ValueError(f"{spec.id}: unsupported encoding {spec.encoding!r}")

    # Validate bounded quirk guards LAST against the patched buffer so any overlap
    # collision (e.g. EN Bank 5 $6534-$699B vs $667E) fails loudly — even in a
    # partial --gfx-dir that omits the quirk JSON file itself!
    for qspec in quirk_specs:
        qpath = gfx_dir / qspec.rel_path
        if qpath.is_file():
            qdoc = json.loads(qpath.read_text(encoding="utf-8"))
            validate_bounded_quirk_rle(qspec, qdoc, bytes(buf))
            patched.append(qspec.id)
        elif patched:
            base_qdoc = extract_bounded_quirk_rle(qspec, bank_img)
            validate_bounded_quirk_rle(qspec, base_qdoc, bytes(buf))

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
    """Extract editable DMG indexed PNGs, structured Tier 3 JSONs & `index.json` into `out_dir`."""
    specs = filter_assets(load_manifest(manifest_path), lang=lang, tier=tier)
    out_dir.mkdir(parents=True, exist_ok=True)
    bank_cache: dict[int, bytes] = {}
    index_entries: list[dict[str, Any]] = []

    for spec in specs:
        if spec.bank not in bank_cache:
            bank_cache[spec.bank] = _get_bank_image(spec.bank, lang)
        bank_img = bank_cache[spec.bank]
        dest = out_dir / spec.rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)

        if spec.encoding in TILE_ENCODINGS:
            whole_2bpp, trailing, orig_len = extract_asset_2bpp_with_trailing(spec, bank_img)
            img = tiles_2bpp_to_png(whole_2bpp, spec.tile_count, spec.layout, spec.cols, spec.rows)
            img.save(dest, format="PNG", optimize=False)

            idx_row: dict[str, Any] = {
                "id": spec.id,
                "tier": spec.tier,
                "group": spec.group,
                "lang": spec.lang,
                "bank": spec.bank,
                "addr": f"0x{spec.addr:04X}",
                "encoding": spec.encoding,
                "tile_count": spec.tile_count,
                "trailing_bytes_count": spec.trailing_bytes_count,
                "raw_bytes": spec.raw_byte_size,
                "encoded_bytes": orig_len,
                "slot_capacity": spec.slot_capacity,
                "layout": spec.layout,
                "cols": spec.cols,
                "rows": spec.rows,
                "image_size": list(spec.image_size),
                "rel_path": spec.rel_path,
                "raw_sha256": hashlib.sha256(whole_2bpp + trailing).hexdigest(),
            }
            if spec.trailing_bytes_count > 0:
                assert spec.trailing_sidecar_rel_path is not None
                sc_path = out_dir / spec.trailing_sidecar_rel_path
                sc_path.parent.mkdir(parents=True, exist_ok=True)
                sc_doc = {
                    "schema_version": 1,
                    "id": spec.id,
                    "bank": spec.bank,
                    "addr": f"0x{spec.addr:04X}",
                    "tile_count": spec.tile_count,
                    "trailing_bytes_count": spec.trailing_bytes_count,
                    "trailing_bytes": [f"0x{b:02X}" for b in trailing],
                    "notes": spec.notes,
                }
                sc_path.write_text(
                    json.dumps(sc_doc, indent=2) + "\n", encoding="utf-8", newline="\n"
                )
                idx_row["trailing_sidecar_rel_path"] = spec.trailing_sidecar_rel_path
            index_entries.append(idx_row)

        elif spec.encoding == "konami_rle_tilemap":
            doc, dec, orig_len = extract_rle_tilemap(spec, bank_img)
            dest.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n")
            index_entries.append(
                {
                    "id": spec.id,
                    "tier": spec.tier,
                    "group": spec.group,
                    "lang": spec.lang,
                    "bank": spec.bank,
                    "addr": f"0x{spec.addr:04X}",
                    "encoding": spec.encoding,
                    "vram_dst": doc["vram_dst"],
                    "decompressed_size": len(dec),
                    "encoded_bytes": orig_len,
                    "slot_capacity": spec.slot_capacity,
                    "rel_path": spec.rel_path,
                    "raw_sha256": hashlib.sha256(dec).hexdigest(),
                }
            )

        elif spec.encoding == "oam_table":
            doc = extract_oam_table(spec, bank_img)
            dest.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n")
            raw_slice = bank_img[spec.bank_offset : spec.bank_offset + (spec.byte_size or 0)]
            index_entries.append(
                {
                    "id": spec.id,
                    "tier": spec.tier,
                    "group": spec.group,
                    "lang": spec.lang,
                    "bank": spec.bank,
                    "addr": f"0x{spec.addr:04X}",
                    "encoding": spec.encoding,
                    "byte_size": spec.byte_size,
                    "record_count": len(spec.oam_records),
                    "rel_path": spec.rel_path,
                    "raw_sha256": hashlib.sha256(raw_slice).hexdigest(),
                }
            )

        elif spec.encoding == "raw_tilemap_table":
            doc = extract_raw_tilemap_table(spec, bank_img)
            dest.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n")
            raw_slice = bank_img[spec.bank_offset : spec.bank_offset + (spec.byte_size or 0)]
            index_entries.append(
                {
                    "id": spec.id,
                    "tier": spec.tier,
                    "group": spec.group,
                    "lang": spec.lang,
                    "bank": spec.bank,
                    "addr": f"0x{spec.addr:04X}",
                    "encoding": spec.encoding,
                    "byte_size": spec.byte_size,
                    "record_count": len(spec.tilemap_records),
                    "rel_path": spec.rel_path,
                    "raw_sha256": hashlib.sha256(raw_slice).hexdigest(),
                }
            )

        elif spec.encoding == "quest_confirm_sentences":
            doc = extract_quest_confirm_sentences(spec, bank_img)
            dest.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n")
            raw_slice = bank_img[spec.bank_offset : spec.bank_offset + (spec.byte_size or 0)]
            index_entries.append(
                {
                    "id": spec.id,
                    "tier": spec.tier,
                    "group": spec.group,
                    "lang": spec.lang,
                    "bank": spec.bank,
                    "addr": f"0x{spec.addr:04X}",
                    "encoding": spec.encoding,
                    "byte_size": spec.byte_size,
                    "rel_path": spec.rel_path,
                    "raw_sha256": hashlib.sha256(raw_slice).hexdigest(),
                }
            )

        elif spec.encoding == "cmd_stream_table":
            doc = extract_cmd_stream_table(spec, bank_img)
            dest.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n")
            raw_concat = b"".join(
                bank_img[cs.addr - 0x4000 : cs.addr - 0x4000 + cs.byte_size]
                for cs in spec.cmd_streams
            )
            index_entries.append(
                {
                    "id": spec.id,
                    "tier": spec.tier,
                    "group": spec.group,
                    "lang": spec.lang,
                    "bank": spec.bank,
                    "addr": f"0x{spec.addr:04X}",
                    "encoding": spec.encoding,
                    "stream_count": len(spec.cmd_streams),
                    "byte_size": spec.byte_size,
                    "rel_path": spec.rel_path,
                    "raw_sha256": hashlib.sha256(raw_concat).hexdigest(),
                }
            )

        elif spec.encoding == "bounded_quirk_rle":
            doc = extract_bounded_quirk_rle(spec, bank_img)
            dest.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n")
            index_entries.append(
                {
                    "id": spec.id,
                    "tier": spec.tier,
                    "group": spec.group,
                    "lang": spec.lang,
                    "bank": spec.bank,
                    "addr": f"0x{spec.addr:04X}",
                    "encoding": spec.encoding,
                    "overrun_rle_len": spec.overrun_rle_len,
                    "decompressed_size": spec.decompressed_size,
                    "rel_path": spec.rel_path,
                    "raw_sha256": doc["full_rle_sha256"],
                }
            )

        else:
            raise ValueError(f"{spec.id}: unsupported encoding {spec.encoding!r}")

    index_doc = {
        "schema_version": 2,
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
    """Pack overrides from `in_dir` into patched 16 KB bank images under `out_dir`."""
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
    """Run full EN + JP Tier 1 exact, Tier 2 RLE-DP, and Tier 3 mixed-asset round-trips."""
    specs = load_manifest(manifest_path)
    tier1_rows: list[dict[str, Any]] = []
    tier2_rows: list[dict[str, Any]] = []
    tier3_exact_rows: list[dict[str, Any]] = []
    tier3_rle_rows: list[dict[str, Any]] = []
    tier3_quirk_rows: list[dict[str, Any]] = []

    for lang in ("en", "jp"):
        active = filter_assets(specs, lang=lang)
        bank_cache: dict[int, bytes] = {}
        for spec in active:
            if spec.bank not in bank_cache:
                bank_cache[spec.bank] = _get_bank_image(spec.bank, lang)
            bank_img = bank_cache[spec.bank]
            record_once = lang == "en" or spec.lang != "common"

            if spec.encoding in TILE_ENCODINGS:
                whole_2bpp, trailing, orig_len = extract_asset_2bpp_with_trailing(spec, bank_img)
                img = tiles_2bpp_to_png(whole_2bpp, spec.tile_count, spec.layout, spec.cols, spec.rows)
                repacked_whole = png_to_tiles_2bpp(
                    img, spec.tile_count, spec.layout, spec.cols, spec.rows
                )
                repacked_full = repacked_whole + trailing
                validate_encoded_constraints(spec, repacked_full)

                if repacked_whole != whole_2bpp:
                    raise AssertionError(f"{lang}/{spec.id}: 2bpp <-> PNG round-trip mismatch")

                if spec.tier == 1:
                    off = spec.bank_offset
                    if bank_img[off : off + orig_len] != repacked_full:
                        raise AssertionError(f"{lang}/{spec.id}: Tier 1 bank byte mismatch")
                    if record_once:
                        tier1_rows.append(
                            {
                                "id": spec.id,
                                "group": spec.group,
                                "lang": spec.lang,
                                "bank": spec.bank,
                                "addr": spec.addr,
                                "tiles": spec.tile_count,
                                "bytes": orig_len,
                                "sha256": hashlib.sha256(repacked_full).hexdigest(),
                            }
                        )
                else:
                    assert spec.slot_capacity is not None
                    dp_rle = compress_rle_optimal(repacked_full, max_size=spec.slot_capacity)
                    redec, consumed = decompress_rle(dp_rle, 0)
                    if redec != repacked_full or consumed != len(dp_rle):
                        raise AssertionError(f"{lang}/{spec.id}: RLE-DP decode mismatch")
                    if record_once:
                        row = {
                            "id": spec.id,
                            "group": spec.group,
                            "lang": spec.lang,
                            "bank": spec.bank,
                            "addr": spec.addr,
                            "encoding": spec.encoding,
                            "tiles": spec.tile_count,
                            "trailing": spec.trailing_bytes_count,
                            "raw_bytes": len(repacked_full),
                            "orig_rle": orig_len,
                            "slot_capacity": spec.slot_capacity,
                            "dp_rle": len(dp_rle),
                            "saved": orig_len - len(dp_rle),
                        }
                        if spec.tier == 2:
                            tier2_rows.append(row)
                        else:
                            tier3_rle_rows.append(row)

            elif spec.encoding == "konami_rle_tilemap":
                assert spec.slot_capacity is not None
                doc, dec, orig_len = extract_rle_tilemap(spec, bank_img)
                dp_with_hdr, _reenc = pack_rle_tilemap(
                    spec, doc, bank_img=bank_img, force_reencode_rle=True
                )
                dp_rle = dp_with_hdr[2:]
                redec, consumed = decompress_rle(dp_rle, 0)
                if redec != dec or consumed != len(dp_rle):
                    raise AssertionError(f"{lang}/{spec.id}: Tier 3 tilemap RLE-DP mismatch")
                if record_once:
                    tier3_rle_rows.append(
                        {
                            "id": spec.id,
                            "group": spec.group,
                            "lang": spec.lang,
                            "bank": spec.bank,
                            "addr": spec.addr,
                            "encoding": spec.encoding,
                            "tiles": 0,
                            "trailing": 0,
                            "raw_bytes": len(dec),
                            "orig_rle": orig_len,
                            "slot_capacity": spec.slot_capacity,
                            "dp_rle": len(dp_rle),
                            "saved": orig_len - len(dp_rle),
                        }
                    )

            elif spec.encoding == "oam_table":
                doc = extract_oam_table(spec, bank_img)
                repacked = pack_oam_table(spec, doc)
                orig = bank_img[spec.bank_offset : spec.bank_offset + len(repacked)]
                if repacked != orig:
                    raise AssertionError(f"{lang}/{spec.id}: OAM table round-trip mismatch")
                if record_once:
                    tier3_exact_rows.append(
                        {
                            "id": spec.id,
                            "group": spec.group,
                            "lang": spec.lang,
                            "bank": spec.bank,
                            "addr": spec.addr,
                            "encoding": spec.encoding,
                            "bytes": len(repacked),
                            "sha256": hashlib.sha256(repacked).hexdigest(),
                        }
                    )

            elif spec.encoding == "raw_tilemap_table":
                doc = extract_raw_tilemap_table(spec, bank_img)
                repacked = pack_raw_tilemap_table(spec, doc)
                orig = bank_img[spec.bank_offset : spec.bank_offset + len(repacked)]
                if repacked != orig:
                    raise AssertionError(f"{lang}/{spec.id}: raw_tilemap_table round-trip mismatch")
                if record_once:
                    tier3_exact_rows.append(
                        {
                            "id": spec.id,
                            "group": spec.group,
                            "lang": spec.lang,
                            "bank": spec.bank,
                            "addr": spec.addr,
                            "encoding": spec.encoding,
                            "bytes": len(repacked),
                            "sha256": hashlib.sha256(repacked).hexdigest(),
                        }
                    )

            elif spec.encoding == "quest_confirm_sentences":
                doc = extract_quest_confirm_sentences(spec, bank_img)
                repacked = pack_quest_confirm_sentences(spec, doc)
                orig = bank_img[spec.bank_offset : spec.bank_offset + len(repacked)]
                if repacked != orig:
                    raise AssertionError(
                        f"{lang}/{spec.id}: quest_confirm_sentences round-trip mismatch"
                    )
                if record_once:
                    tier3_exact_rows.append(
                        {
                            "id": spec.id,
                            "group": spec.group,
                            "lang": spec.lang,
                            "bank": spec.bank,
                            "addr": spec.addr,
                            "encoding": spec.encoding,
                            "bytes": len(repacked),
                            "sha256": hashlib.sha256(repacked).hexdigest(),
                        }
                    )

            elif spec.encoding == "cmd_stream_table":
                doc = extract_cmd_stream_table(spec, bank_img)
                patches = pack_cmd_stream_table(spec, doc)
                concat = bytearray()
                for cs_addr, cs_bytes in patches:
                    orig = bank_img[cs_addr - 0x4000 : cs_addr - 0x4000 + len(cs_bytes)]
                    if cs_bytes != orig:
                        raise AssertionError(
                            f"{lang}/{spec.id} @ ${cs_addr:04X}: cmd_stream round-trip mismatch"
                        )
                    concat.extend(cs_bytes)
                if record_once:
                    tier3_exact_rows.append(
                        {
                            "id": spec.id,
                            "group": spec.group,
                            "lang": spec.lang,
                            "bank": spec.bank,
                            "addr": spec.addr,
                            "encoding": spec.encoding,
                            "bytes": len(concat),
                            "sha256": hashlib.sha256(bytes(concat)).hexdigest(),
                        }
                    )

            elif spec.encoding == "bounded_quirk_rle":
                doc = extract_bounded_quirk_rle(spec, bank_img)
                validate_bounded_quirk_rle(spec, doc, bank_img)
                if record_once:
                    tier3_quirk_rows.append(
                        {
                            "id": spec.id,
                            "group": spec.group,
                            "lang": spec.lang,
                            "bank": spec.bank,
                            "addr": spec.addr,
                            "overrun_rle_len": spec.overrun_rle_len,
                            "decompressed_size": spec.decompressed_size,
                            "sha256": doc["full_rle_sha256"],
                        }
                    )

    if verbose:
        t1_tiles = sum(r["tiles"] for r in tier1_rows)
        t1_bytes = sum(r["bytes"] for r in tier1_rows)
        print(
            f"Tier 1 Uncompressed 2bpp: {len(tier1_rows)} assets, {t1_tiles} tiles, {t1_bytes} B — 100% SHA-256 EXACT"
        )
        t2_orig = sum(r["orig_rle"] for r in tier2_rows)
        t2_dp = sum(r["dp_rle"] for r in tier2_rows)
        t2_tiles = sum(r["tiles"] for r in tier2_rows)
        print(
            f"Tier 2 Standalone RLE   : {len(tier2_rows)} streams, {t2_tiles} tiles, "
            f"{t2_orig} B -> {t2_dp} B (saved {t2_orig - t2_dp:+d} B) — 100% LOSSLESS"
        )
        t3_ex_bytes = sum(r["bytes"] for r in tier3_exact_rows)
        t3_rle_orig = sum(r["orig_rle"] for r in tier3_rle_rows)
        t3_rle_dp = sum(r["dp_rle"] for r in tier3_rle_rows)
        t3_tiles = sum(r["tiles"] for r in tier3_rle_rows)
        t3_tsets = sum(1 for r in tier3_rle_rows if r["encoding"] == "konami_rle_2bpp")
        t3_tmaps = sum(1 for r in tier3_rle_rows if r["encoding"] == "konami_rle_tilemap")
        print(
            f"Tier 3 Exact Tables     : {len(tier3_exact_rows)} tables (OAM / Tilemaps / $7C43 / Cmd Streams), "
            f"{t3_ex_bytes} B — 100% SHA-256 EXACT"
        )
        print(
            f"Tier 3 Screen RLE       : {len(tier3_rle_rows)} streams ({t3_tsets} tilesets [{t3_tiles} tiles] + "
            f"{t3_tmaps} tilemaps), {t3_rle_orig} B -> {t3_rle_dp} B (saved {t3_rle_orig - t3_rle_dp:+d} B) — 100% LOSSLESS"
        )
        print(
            f"Tier 3 Bounded Quirks   : {len(tier3_quirk_rows)} quirk guard(s) verified verbatim"
        )

    return {
        "tier1_count": len(tier1_rows),
        "tier2_count": len(tier2_rows),
        "tier3_exact_count": len(tier3_exact_rows),
        "tier3_rle_count": len(tier3_rle_rows),
        "tier3_quirk_count": len(tier3_quirk_rows),
        "tier1": tier1_rows,
        "tier2": tier2_rows,
        "tier3_exact": tier3_exact_rows,
        "tier3_rle": tier3_rle_rows,
        "tier3_quirks": tier3_quirk_rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Cave Noire editable graphics/OAM/tilemap extractor, optimal DP RLE packer, and round-trip verifier."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--extract", action="store_true", help="Extract editable PNGs/JSONs + index.json")
    mode.add_argument("--pack", action="store_true", help="Pack edited PNGs/JSONs into patched 16 KB bank images")
    mode.add_argument("--verify", action="store_true", help="Verify full EN + JP Tier 1, Tier 2 & Tier 3 round-trips")

    parser.add_argument("--lang", choices=("en", "jp"), default="en", help="Language variant (default: en)")
    parser.add_argument(
        "--tier",
        choices=("1", "2", "3", "all"),
        default="all",
        help="Tier filter for --extract (default: all)",
    )
    parser.add_argument("--in", dest="in_dir", type=Path, help="Input directory for --pack")
    parser.add_argument("--out", dest="out_dir", type=Path, help="Output directory for --extract or --pack")
    parser.add_argument(
        "--force-reencode-rle",
        action="store_true",
        help="With --pack, re-encode even unmodified RLE PNGs/tilemaps using optimal DP RLE.",
    )
    args = parser.parse_args(argv)

    if args.verify:
        verify_all(verbose=True)
        print(
            "OK: All Tier 1 (exact SHA-256), Tier 2 (optimal-DP RLE lossless), and "
            "Tier 3 (OAM/tilemap/$7C43/cmd-stream/screen-RLE/quirk) round-trips passed."
        )
        return 0

    if args.extract:
        if args.out_dir is None:
            parser.error("--extract requires --out <dir>")
        tier_val = None if args.tier == "all" else int(args.tier)
        idx = extract_to_dir(args.lang, args.out_dir, tier=tier_val)
        print(f"Extracted {idx['asset_count']} {args.lang.upper()} assets + index.json to {args.out_dir}")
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
