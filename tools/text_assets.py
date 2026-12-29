#!/usr/bin/env python3
"""Deterministic charmap codec and build-time text asset compiler for Cave Noire.

Compiles human-readable UTF-8 JSON tables under `src/assets/text/` into exact
Game Boy ROM byte arrays matching `src/assets/{en,jp,common}/*.bin`, with zero
runtime overhead and lossless round-trip verification.

Usage:
    python tools/text_assets.py --verify
    python tools/text_assets.py --dump [--lang en|jp|all]
    python tools/text_assets.py --build-bin --lang en|jp --out <dir>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "src" / "assets"
TEXT_ASSETS_DIR = ASSETS_DIR / "text"
CHARMAPS_PATH = TEXT_ASSETS_DIR / "charmaps.json"


def _parse_int(val: int | str) -> int:
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    if isinstance(val, str):
        s = val.strip()
        if s.startswith("$"):
            return int(s[1:], 16)
        return int(s, 0)
    raise ValueError(f"Expected integer or hex string, got {val!r}")


@dataclass(frozen=True)
class Charmap:
    charmap_id: str
    name: str
    lang: str
    bank: int
    gb_addr: str
    glyph_size: str
    glyph_count: int
    pad_byte: int
    pad_token: str
    code_to_token: dict[int, str]
    token_to_code: dict[str, int]
    _tokens_by_len: tuple[str, ...]

    @classmethod
    def from_dict(cls, charmap_id: str, spec: dict[str, Any]) -> "Charmap":
        pad_byte = _parse_int(spec["pad_byte"])
        pad_token = spec.get("pad_token")
        if not isinstance(pad_token, str) or len(pad_token) == 0:
            raise ValueError(f"{charmap_id}: invalid or missing pad_token: {pad_token!r}")
        glyph_count = int(spec["glyph_count"])
        if glyph_count <= 0:
            raise ValueError(f"{charmap_id}: glyph_count must be positive, got {glyph_count}")

        code_to_token: dict[int, str] = {}
        token_to_code: dict[str, int] = {}
        for raw_code, token in spec["codes"].items():
            code = _parse_int(raw_code)
            if not (0 <= code <= 0xFF):
                raise ValueError(f"{charmap_id}: byte code out of range: {code:#x}")
            if not isinstance(token, str) or len(token) == 0:
                raise ValueError(f"{charmap_id}: invalid token for {code:#x}: {token!r}")
            if code in code_to_token:
                raise ValueError(f"{charmap_id}: duplicate code {code:#x}")
            if token in token_to_code:
                raise ValueError(
                    f"{charmap_id}: duplicate token {token!r} for {code:#x} and {token_to_code[token]:#x}"
                )
            code_to_token[code] = token
            token_to_code[token] = code

        if pad_byte not in code_to_token:
            raise ValueError(f"{charmap_id}: pad_byte {pad_byte:#x} missing from codes")
        if code_to_token[pad_byte] != pad_token:
            raise ValueError(
                f"{charmap_id}: pad_token {pad_token!r} != codes[{pad_byte:#x}] ({code_to_token[pad_byte]!r})"
            )
        non_pad_count = sum(1 for c in code_to_token if c != pad_byte)
        if non_pad_count > glyph_count:
            raise ValueError(
                f"{charmap_id}: mapped non-pad code count {non_pad_count} exceeds glyph_count {glyph_count}"
            )

        tokens_by_len = tuple(sorted(token_to_code.keys(), key=len, reverse=True))
        return cls(
            charmap_id=charmap_id,
            name=str(spec["name"]),
            lang=str(spec["lang"]),
            bank=int(spec["bank"]),
            gb_addr=str(spec["gb_addr"]),
            glyph_size=str(spec["glyph_size"]),
            glyph_count=glyph_count,
            pad_byte=pad_byte,
            pad_token=pad_token,
            code_to_token=code_to_token,
            token_to_code=token_to_code,
            _tokens_by_len=tokens_by_len,
        )

    def encode(self, text: str) -> bytes:
        """Encode a human-readable string using greedy longest-token matching.

        Raises ValueError on any unmappable character or token.
        """
        if not isinstance(text, str):
            raise ValueError(f"{self.charmap_id}: expected str, got {type(text).__name__}")
        out = bytearray()
        i = 0
        n = len(text)
        while i < n:
            matched: str | None = None
            for tok in self._tokens_by_len:
                if text.startswith(tok, i):
                    matched = tok
                    break
            if matched is None:
                snippet = text[i : i + 12]
                raise ValueError(
                    f"{self.charmap_id}: unmappable character/token at index {i} "
                    f"({text[i]!r}, U+{ord(text[i]):04X}) in {text!r} (near {snippet!r})"
                )
            out.append(self.token_to_code[matched])
            i += len(matched)
        return bytes(out)

    def encode_fixed(self, text: str, width: int) -> bytes:
        """Encode a string into an exact fixed-width byte field, right-padded with pad_byte."""
        if width < 0:
            raise ValueError(f"{self.charmap_id}: invalid negative width {width}")
        raw = self.encode(text)
        if len(raw) > width:
            raise ValueError(
                f"{self.charmap_id}: encoded length {len(raw)} exceeds fixed width {width} for {text!r}"
            )
        if len(raw) < width:
            raw = raw + bytes([self.pad_byte]) * (width - len(raw))
        return raw

    def decode(self, data: bytes, *, strip_trailing_pad: bool = False) -> str:
        """Decode raw Game Boy bytes back into exact human-readable token text."""
        if strip_trailing_pad:
            end = len(data)
            while end > 0 and data[end - 1] == self.pad_byte:
                end -= 1
            data = data[:end]
        parts: list[str] = []
        for idx, b in enumerate(data):
            tok = self.code_to_token.get(b)
            if tok is None:
                raise ValueError(
                    f"{self.charmap_id}: unmapped byte 0x{b:02X} at offset {idx}"
                )
            parts.append(tok)
        return "".join(parts)

    def encode_oam_tile(self, token: str, tile_base: int = 0x80, tile_stride: int = 2) -> int:
        """Encode a single charmap token to an 8x16 sprite OAM tile index."""
        if not isinstance(token, str) or token not in self.token_to_code:
            raise ValueError(
                f"{self.charmap_id}: invalid OAM charmap token {token!r}"
            )
        code = self.token_to_code[token]
        tile = tile_base + code * tile_stride
        if not (0 <= tile <= 0xFF):
            raise ValueError(
                f"{self.charmap_id}: OAM tile 0x{tile:02X} out of byte range for token {token!r}"
            )
        return tile

    def decode_oam_tile(self, tile: int, tile_base: int = 0x80, tile_stride: int = 2) -> str:
        """Decode an 8x16 sprite OAM tile index back to its single charmap token."""
        if tile < tile_base or (tile - tile_base) % tile_stride != 0:
            raise ValueError(
                f"{self.charmap_id}: OAM tile 0x{tile:02X} not aligned to base=0x{tile_base:02X}, stride={tile_stride}"
            )
        code = (tile - tile_base) // tile_stride
        tok = self.code_to_token.get(code)
        if tok is None:
            raise ValueError(
                f"{self.charmap_id}: OAM tile 0x{tile:02X} (code 0x{code:02X}) unmapped"
            )
        return tok


def load_charmaps(path: Path = CHARMAPS_PATH) -> dict[str, Charmap]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("schema_version") != 1:
        raise ValueError(f"Unsupported charmaps schema_version: {doc.get('schema_version')!r}")
    out: dict[str, Charmap] = {}
    for cid, spec in doc["charmaps"].items():
        out[cid] = Charmap.from_dict(cid, spec)
    return out


def compile_table_doc(doc: dict[str, Any], charmaps: dict[str, Charmap]) -> bytes:
    """Compile a parsed text-table JSON document into deterministic ROM bytes."""
    if doc.get("schema_version") != 1:
        raise ValueError(f"Unsupported table schema_version: {doc.get('schema_version')!r}")
    cid = doc["charmap"]
    if cid not in charmaps:
        raise ValueError(f"Unknown charmap {cid!r} in table {doc.get('table')!r}")
    cmap = charmaps[cid]
    fmt = doc["format"]
    expected_size = int(doc["size"])

    buf = bytearray()
    if fmt == "fixed_width_strings":
        width = int(doc["entry_width"])
        entries = doc["entries"]
        for entry in entries:
            buf.extend(cmap.encode_fixed(entry["text"], width))
    elif fmt == "oam_sprite_text":
        tile_base = _parse_int(doc.get("tile_base", 0x80))
        tile_stride = int(doc.get("tile_stride", 2))
        entries = doc["entries"]
        for entry in entries:
            y = _parse_int(entry["y"])
            x = _parse_int(entry["x"])
            attr = _parse_int(entry["attr"])
            for field_name, val in (("y", y), ("x", x), ("attr", attr)):
                if not (0 <= val <= 0xFF):
                    raise ValueError(f"OAM field {field_name}={val} out of byte range")
            tile = cmap.encode_oam_tile(entry["char"], tile_base=tile_base, tile_stride=tile_stride)
            buf.extend((y, x, tile, attr))
    elif fmt == "terminated_vram_strings":
        for entry in doc["entries"]:
            dest_addr = _parse_int(entry["dest_addr"])
            terminator = _parse_int(entry["terminator"])
            if not (0 <= dest_addr <= 0xFFFF):
                raise ValueError(f"dest_addr {dest_addr:#x} out of uint16 range")
            if not (0 <= terminator <= 0xFF):
                raise ValueError(f"terminator {terminator:#x} out of byte range")
            buf.extend(struct.pack("<H", dest_addr))
            buf.extend(cmap.encode(entry["text"]))
            buf.append(terminator)
    else:
        raise ValueError(f"Unknown text table format: {fmt!r}")

    if len(buf) != expected_size:
        raise ValueError(
            f"Table {doc.get('table')!r}: compiled size {len(buf)} != expected {expected_size}"
        )
    return bytes(buf)


def compile_table(json_path: Path, charmaps: dict[str, Charmap] | None = None) -> bytes:
    cmaps = charmaps if charmaps is not None else load_charmaps()
    doc = json.loads(json_path.read_text(encoding="utf-8"))
    return compile_table_doc(doc, cmaps)


def decode_table_bytes(
    doc: dict[str, Any], raw: bytes, charmaps: dict[str, Charmap]
) -> dict[str, Any]:
    """Decode raw ROM bytes back into a table document matching `doc`'s schema."""
    cmap = charmaps[doc["charmap"]]
    fmt = doc["format"]
    expected_size = int(doc["size"])
    if len(raw) != expected_size:
        raise ValueError(f"Raw length {len(raw)} != expected {expected_size}")

    out_doc = dict(doc)
    new_entries: list[dict[str, Any]] = []

    if fmt == "fixed_width_strings":
        width = int(doc["entry_width"])
        if len(raw) % width != 0:
            raise ValueError(f"Raw length {len(raw)} not divisible by entry_width {width}")
        for idx, entry in enumerate(doc["entries"]):
            chunk = raw[idx * width : (idx + 1) * width]
            e = dict(entry)
            e["text"] = cmap.decode(chunk, strip_trailing_pad=False)
            new_entries.append(e)
    elif fmt == "oam_sprite_text":
        tile_base = _parse_int(doc.get("tile_base", 0x80))
        tile_stride = int(doc.get("tile_stride", 2))
        for idx, entry in enumerate(doc["entries"]):
            y, x, tile, attr = raw[idx * 4 : (idx + 1) * 4]
            e = dict(entry)
            e["y"] = f"0x{y:02X}"
            e["x"] = f"0x{x:02X}"
            e["char"] = cmap.decode_oam_tile(tile, tile_base=tile_base, tile_stride=tile_stride)
            e["attr"] = f"0x{attr:02X}"
            new_entries.append(e)
    elif fmt == "terminated_vram_strings":
        pos = 0
        for entry in doc["entries"]:
            dest_addr = struct.unpack_from("<H", raw, pos)[0]
            pos += 2
            term = _parse_int(entry["terminator"])
            end = raw.index(term, pos)
            payload = raw[pos:end]
            pos = end + 1
            e = dict(entry)
            e["dest_addr"] = f"0x{dest_addr:04X}"
            e["text"] = cmap.decode(payload, strip_trailing_pad=False)
            e["terminator"] = f"0x{term:02X}"
            new_entries.append(e)
        if pos != len(raw):
            raise ValueError(f"Trailing bytes after terminated strings: {pos} != {len(raw)}")
    else:
        raise ValueError(f"Unknown text table format: {fmt!r}")

    out_doc["entries"] = new_entries
    return out_doc


# Canonical registry of all Step 4.1 humanized text tables:
# (lang, table_key, json_relpath, target_bin_relpath, slice_start, slice_end_or_None)
@dataclass(frozen=True)
class TextTableSpec:
    lang: str
    key: str
    json_path: Path
    target_bin_path: Path
    slice_start: int = 0
    slice_end: int | None = None

    @property
    def target_filename(self) -> str:
        return self.target_bin_path.name

    def read_reference_bytes(self) -> bytes:
        data = self.target_bin_path.read_bytes()
        if self.slice_end is None:
            return data[self.slice_start :]
        return data[self.slice_start : self.slice_end]


def get_table_specs(
    lang: str | None = None, *, text_dir: Path = TEXT_ASSETS_DIR
) -> tuple[TextTableSpec, ...]:
    all_specs = (
        TextTableSpec("en", "default_names", text_dir / "en" / "default_names.json", ASSETS_DIR / "en" / "bank1_default_names.bin"),
        TextTableSpec("en", "monster_names", text_dir / "en" / "monster_names.json", ASSETS_DIR / "en" / "bank3_monster_names.bin"),
        TextTableSpec("en", "item_names", text_dir / "en" / "item_names.json", ASSETS_DIR / "en" / "bank6_item_names.bin"),
        TextTableSpec("en", "config_menu_oam", text_dir / "en" / "config_menu_oam.json", ASSETS_DIR / "en" / "bank1_sprite_text_oam.bin"),
        TextTableSpec("jp", "default_names", text_dir / "jp" / "default_names.json", ASSETS_DIR / "jp" / "bank1_default_names.bin"),
        TextTableSpec("jp", "monster_names", text_dir / "jp" / "monster_names.json", ASSETS_DIR / "jp" / "bank3_monster_names.bin"),
        TextTableSpec("jp", "item_names", text_dir / "jp" / "item_names.json", ASSETS_DIR / "jp" / "bank6_item_names.bin"),
        TextTableSpec("jp", "config_menu_oam", text_dir / "jp" / "config_menu_oam.json", ASSETS_DIR / "jp" / "bank1_sprite_text_oam.bin"),
        TextTableSpec(
            "common",
            "title_hud_strings",
            text_dir / "common" / "title_hud_strings.json",
            ASSETS_DIR / "common" / "bank2_tables_pre_font.bin",
            0,
            39,
        ),
    )
    if lang is None or lang == "all":
        return all_specs
    return tuple(s for s in all_specs if s.lang == lang)


def compile_lang_tables(
    lang: str,
    charmaps: dict[str, Charmap] | None = None,
    *,
    text_dir: Path = TEXT_ASSETS_DIR,
) -> dict[str, bytes]:
    """Compile all localized text tables for `lang` -> `{bin_filename: bytes}`."""
    if lang not in ("en", "jp"):
        raise ValueError(f"Unsupported lang: {lang!r}")
    cmaps = charmaps if charmaps is not None else load_charmaps(text_dir / "charmaps.json")
    out: dict[str, bytes] = {}
    for spec in get_table_specs(lang, text_dir=text_dir):
        out[spec.target_filename] = compile_table(spec.json_path, cmaps)
    return out


def compile_common_title_hud(
    charmaps: dict[str, Charmap] | None = None,
    *,
    text_dir: Path = TEXT_ASSETS_DIR,
) -> bytes:
    """Compile Bank 2 $4000-$4026 (39 B) shared title/HUD strings."""
    cmaps = charmaps if charmaps is not None else load_charmaps(text_dir / "charmaps.json")
    spec = get_table_specs("common", text_dir=text_dir)[0]
    return compile_table(spec.json_path, cmaps)


def cmd_verify() -> int:
    charmaps = load_charmaps()
    specs = get_table_specs("all")
    ok = True
    for spec in specs:
        doc = json.loads(spec.json_path.read_text(encoding="utf-8"))
        compiled = compile_table_doc(doc, charmaps)
        ref = spec.read_reference_bytes()
        decoded_doc = decode_table_bytes(doc, ref, charmaps)
        reencoded = compile_table_doc(decoded_doc, charmaps)
        sha_c = hashlib.sha256(compiled).hexdigest()
        sha_r = hashlib.sha256(ref).hexdigest()
        if compiled != ref or reencoded != ref:
            ok = False
            print(
                f"FAIL [{spec.lang}/{spec.key}] compiled={len(compiled)}B ({sha_c[:12]}) "
                f"ref={len(ref)}B ({sha_r[:12]}) roundtrip_ok={reencoded == ref}"
            )
        else:
            print(
                f"OK   [{spec.lang:6s}/{spec.key:17s}] {len(compiled):3d} B  sha256={sha_c}"
            )
    return 0 if ok else 1


def cmd_dump(lang: str) -> int:
    charmaps = load_charmaps()
    specs = get_table_specs("all" if lang == "all" else lang)
    if lang in ("en", "jp"):
        specs = specs + get_table_specs("common")

    for spec in specs:
        doc = json.loads(spec.json_path.read_text(encoding="utf-8"))
        cmap = charmaps[doc["charmap"]]
        raw = compile_table_doc(doc, charmaps)
        print(
            f"\n=== {spec.lang.upper()} {spec.key} "
            f"(Bank {doc['bank']} {doc['gb_addr']}, {len(raw)} B, {doc['charmap']}) ==="
        )
        fmt = doc["format"]
        if fmt == "fixed_width_strings":
            w = int(doc["entry_width"])
            for idx, entry in enumerate(doc["entries"]):
                chunk = raw[idx * w : (idx + 1) * w]
                decoded = cmap.decode(chunk, strip_trailing_pad=False)
                label = entry.get("id", idx)
                print(f"  [{str(label):>4s}] {decoded!r:18s}  ({chunk.hex()})")
        elif fmt == "oam_sprite_text":
            tile_base = _parse_int(doc.get("tile_base", 0x80))
            tile_stride = int(doc.get("tile_stride", 2))
            for idx, entry in enumerate(doc["entries"]):
                y, x, tile, attr = raw[idx * 4 : (idx + 1) * 4]
                tok = cmap.decode_oam_tile(tile, tile_base=tile_base, tile_stride=tile_stride)
                print(
                    f"  [{idx:2d}] y=0x{y:02X} x=0x{x:02X} tile=0x{tile:02X} attr=0x{attr:02X} -> {tok!r}"
                )
        elif fmt == "terminated_vram_strings":
            for entry in doc["entries"]:
                print(
                    f"  [{entry['id']:22s}] dest={entry['dest_addr']} (vram={entry['vram_addr']}) "
                    f"text={entry['text']!r} term={entry['terminator']}"
                )
    return 0


def cmd_build_bin(lang: str, out_dir: Path) -> int:
    charmaps = load_charmaps()
    out_dir.mkdir(parents=True, exist_ok=True)
    compiled = compile_lang_tables(lang, charmaps)
    for fname, data in compiled.items():
        dest = out_dir / fname
        dest.write_bytes(data)
        print(f"Wrote {dest} ({len(data)} B, sha256={hashlib.sha256(data).hexdigest()[:16]})")
    title_hud = compile_common_title_hud(charmaps)
    hud_dest = out_dir / "bank2_title_hud_strings.bin"
    hud_dest.write_bytes(title_hud)
    print(f"Wrote {hud_dest} ({len(title_hud)} B, sha256={hashlib.sha256(title_hud).hexdigest()[:16]})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Cave Noire deterministic text asset codec & compiler.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify", action="store_true", help="Verify all EN, JP, and common text tables byte-for-byte.")
    mode.add_argument("--dump", action="store_true", help="Pretty-print decoded human-readable text tables.")
    mode.add_argument("--build-bin", action="store_true", help="Emit deterministic compiled .bin files to --out.")
    parser.add_argument("--lang", choices=("en", "jp", "all"), default="all", help="Language selector for --dump / --build-bin.")
    parser.add_argument("--out", type=Path, help="Output directory for --build-bin.")
    args = parser.parse_args(argv)

    if args.verify:
        return cmd_verify()
    if args.dump:
        return cmd_dump(args.lang)
    if args.build_bin:
        if args.lang not in ("en", "jp"):
            parser.error("--build-bin requires --lang en or --lang jp")
        if args.out is None:
            parser.error("--build-bin requires --out <dir>")
        return cmd_build_bin(args.lang, args.out)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
