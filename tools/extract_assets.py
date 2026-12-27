#!/usr/bin/env python3
"""Extract JP, EN, and shared binary data assets from the verified Cave Noire ROMs
and rewrite src/bank_001.asm..bank_006.asm so both EN (default) and JP build
natively from source with zero IPS patch dependency.

Usage:
    python tools/extract_assets.py \
        --jp ../cave-noire-translation/archive/Cave_Noire_J_original.gb \
        --en ../cave-noire-translation/archive/Cave_Noire_EN_ips_patched.gb
"""

from __future__ import annotations

import argparse
import hashlib
import re
from pathlib import Path

JP_MD5 = "10d92861e262069ce31559e12b927aa0"
EN_MD5 = "9cf7725b41ee950f58c33e060718c2cf"

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
ASSETS_DIR = SRC_DIR / "assets"


def md5_bytes(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def slice_bank(rom: bytes, bank: int, lo: int, hi: int) -> bytes:
    """Return inclusive [lo, hi] from a 16 KB ROM bank ($4000-$7FFF for bank >= 1)."""
    base = 0 if bank == 0 else bank * 0x4000
    off_lo = base + (lo if bank == 0 else lo - 0x4000)
    off_hi = base + (hi if bank == 0 else hi - 0x4000) + 1
    return rom[off_lo:off_hi]


def write_asset(
    jp_rom: bytes,
    en_rom: bytes,
    bank: int,
    lo: int,
    hi: int,
    name: str,
    localized: bool,
) -> None:
    jp_data = slice_bank(jp_rom, bank, lo, hi)
    en_data = slice_bank(en_rom, bank, lo, hi)
    if localized:
        (ASSETS_DIR / "jp" / name).write_bytes(jp_data)
        (ASSETS_DIR / "en" / name).write_bytes(en_data)
    else:
        if jp_data != en_data:
            diffs = [
                hex(lo + k)
                for k in range(len(jp_data))
                if jp_data[k] != en_data[k]
            ]
            raise ValueError(
                f"Asset {name} (Bank {bank} ${lo:04X}-${hi:04X}) marked common "
                f"but has {len(diffs)} differing bytes: {diffs[:10]}"
            )
        (ASSETS_DIR / "common" / name).write_bytes(jp_data)


def extract_code_block(asm_path: Path, lo: int, hi: int) -> str:
    """Extract existing RGBDS assembly lines (and immediately preceding labels)
    whose address comments fall within [lo, hi]."""
    lines = asm_path.read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    emitted_idx: set[int] = set()
    for i, line in enumerate(lines):
        m = re.search(r"; \$([0-9a-f]{4}):", line)
        if not m:
            continue
        addr = int(m.group(1), 16)
        if lo <= addr <= hi:
            # Walk back over immediately preceding labels/comments (skip blank lines)
            j = i - 1
            prefix: list[int] = []
            while j >= 0 and not re.search(r"; \$[0-9a-f]{4}:", lines[j]):
                if lines[j].strip():
                    prefix.append(j)
                elif prefix:
                    break
                j -= 1
            for k in reversed(prefix):
                if k not in emitted_idx:
                    out.append(lines[k])
                    emitted_idx.add(k)
            out.append(line)
            emitted_idx.add(i)
    return "\n".join(out)


def verify_bank_layout(bank: int, entries: list[tuple[int, int, str, str]]) -> None:
    """Verify entries tile $4000..$7FFF with zero gaps or overlaps."""
    expected = 0x4000
    for lo, hi, kind, _ in entries:
        if lo != expected:
            raise ValueError(
                f"Bank {bank}: expected ${expected:04X}, got ${lo:04X} ({kind})"
            )
        if hi < lo:
            raise ValueError(f"Bank {bank}: invalid range ${lo:04X}-${hi:04X}")
        expected = hi + 1
    if expected != 0x8000:
        raise ValueError(f"Bank {bank}: ended at ${expected:04X}, expected $8000")


def patch_bank1(jp_rom: bytes, en_rom: bytes) -> None:
    """Replace the 3 localized inline data tables in bank_001.asm with INCBINs."""
    b1_path = SRC_DIR / "bank_001.asm"
    lines = b1_path.read_text(encoding="utf-8").splitlines()

    # Extract the 3 localized data blocks in Bank 1
    b1_tables = [
        (0x6201, 0x6230, "bank1_hud_oam.bin", "HudSpriteTemplates", "HUD OAM sprite templates ($6201-$6230)"),
        (0x6477, 0x6486, "bank1_default_names.bin", "DefaultPlayerNames", "Default player names ($6477-$6486): 'Pentaro ' / 'Hinako  ' in EN"),
        (0x6896, 0x68D9, "bank1_sprite_text_oam.bin", "SpriteTextOam", "Sprite-text OAM layout table ($6896-$68D9)"),
    ]
    for lo, hi, fname, _lbl, _desc in b1_tables:
        write_asset(jp_rom, en_rom, 1, lo, hi, fname, localized=True)

    # Verify all remaining bytes in Bank 1 are 100% identical between JP and EN
    covered = set()
    for lo, hi, *_ in b1_tables:
        covered.update(range(lo, hi + 1))
    for a in range(0x4000, 0x8000):
        if a in covered:
            continue
        off = 0x4000 + (a - 0x4000)
        if jp_rom[off] != en_rom[off]:
            raise ValueError(f"Uncovered Bank 1 diff at ${a:04X}!")

    # Replace the 3 fake-jr data bytes at $6427, $642b, $6449 that pointed into $6477-$6486
    artifact_fixes = {
        "jr c, jr_001_6479                             ; $6427: $38 $50": "db $38, $50                                   ; $6427: data bytes (was mis-decoded jr)",
        "jr c, jr_001_6485                             ; $642b: $38 $58": "db $38, $58                                   ; $642b: data bytes (was mis-decoded jr)",
        "jr z, jr_001_647b                             ; $6449: $28 $30": "db $28, $30                                   ; $6449: data bytes (was mis-decoded jr)",
    }

    # Find exact line index ranges for the 3 data tables
    def find_line_span(lo: int, hi: int) -> tuple[int, int]:
        start = end = None
        for idx, l in enumerate(lines):
            m = re.search(r"; \$([0-9a-f]{4}):", l)
            if m:
                a = int(m.group(1), 16)
                if lo <= a <= hi:
                    if start is None:
                        start = idx
                    end = idx
        if start is None or end is None:
            raise ValueError(f"Could not locate Bank 1 range ${lo:04X}-${hi:04X}")
        return start, end

    spans = []
    for lo, hi, fname, lbl, desc in b1_tables:
        s, e = find_line_span(lo, hi)
        spans.append((s, e, lo, hi, fname, lbl, desc))

    # Apply replacements from bottom to top so line indices stay valid
    for s, e, lo, hi, fname, lbl, desc in sorted(spans, reverse=True):
        replacement = [
            f"; {desc}",
            f"{lbl}::",
            f'    INCBIN "assets/{{ASSET_LANG}}/{fname}"',
        ]
        lines[s : e + 1] = replacement

    # Apply the 3 bogus-jr fixes
    fixed_count = 0
    for idx, l in enumerate(lines):
        stripped = l.strip()
        if stripped in artifact_fixes:
            lines[idx] = "    " + artifact_fixes[stripped]
            fixed_count += 1
    if fixed_count != len(artifact_fixes):
        raise ValueError(f"Expected {len(artifact_fixes)} bogus-jr fixes in Bank 1, applied {fixed_count}")

    b1_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def write_bank_asm(
    bank: int,
    title: str,
    entries: list[tuple[int, int, str, str, str | None]],
    jp_rom: bytes,
    en_rom: bytes,
) -> None:
    """Extract assets for a bank and write a clean src/bank_00N.asm.

    entries: list of (lo, hi, kind, payload, optional_label)
      kind in {'common', 'loc', 'code'}
      payload: asset filename (for common/loc) or extracted asm string (for code)
    """
    verify_bank_layout(bank, [(lo, hi, k, p) for lo, hi, k, p, _ in entries])

    out = [
        f"; ROM Bank ${bank:03X} — {title}",
        "; Separated into executable code and external binary data assets.",
        "",
        f'SECTION "ROM Bank ${bank:03x}", ROMX[$4000], BANK[${bank:x}]',
        "",
    ]

    for lo, hi, kind, payload, label in entries:
        size = hi - lo + 1
        if kind == "common":
            write_asset(jp_rom, en_rom, bank, lo, hi, payload, localized=False)
            out.append(f"; ${lo:04X}-${hi:04X} ({size} bytes, shared JP/EN)")
            if label:
                out.append(f"{label}::")
            out.append(f'    INCBIN "assets/common/{payload}"')
            out.append("")
        elif kind == "loc":
            write_asset(jp_rom, en_rom, bank, lo, hi, payload, localized=True)
            out.append(f"; ${lo:04X}-${hi:04X} ({size} bytes, localized JP/EN)")
            if label:
                out.append(f"{label}::")
            out.append(f'    INCBIN "assets/{{ASSET_LANG}}/{payload}"')
            out.append("")
        elif kind == "code":
            out.append(f"; ${lo:04X}-${hi:04X} ({size} bytes, executable code)")
            if label:
                out.append(f"{label}::")
            out.append(payload)
            out.append("")
        else:
            raise ValueError(f"Unknown kind: {kind}")

    (SRC_DIR / f"bank_{bank:03d}.asm").write_text("\n".join(out), encoding="utf-8", newline="\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--jp",
        type=Path,
        default=REPO_ROOT.parent / "cave-noire-translation" / "archive" / "Cave_Noire_J_original.gb",
    )
    parser.add_argument(
        "--en",
        type=Path,
        default=REPO_ROOT.parent / "cave-noire-translation" / "archive" / "Cave_Noire_EN_ips_patched.gb",
    )
    args = parser.parse_args()

    jp_rom = args.jp.read_bytes()
    en_rom = args.en.read_bytes()
    assert md5_bytes(jp_rom) == JP_MD5, f"JP ROM MD5 mismatch: {md5_bytes(jp_rom)}"
    assert md5_bytes(en_rom) == EN_MD5, f"EN ROM MD5 mismatch: {md5_bytes(en_rom)}"

    for sub in ("common", "jp", "en"):
        (ASSETS_DIR / sub).mkdir(parents=True, exist_ok=True)

    # Extract code blocks from Bank 2 and Bank 3 BEFORE overwriting them
    b2_pcm_code = extract_code_block(SRC_DIR / "bank_002.asm", 0x792B, 0x798C)
    b3_oam_stub_code = extract_code_block(SRC_DIR / "bank_003.asm", 0x6C47, 0x6C68)
    b3_hud_code = extract_code_block(SRC_DIR / "bank_003.asm", 0x6DD1, 0x6ED7)

    # Bank 1: surgical replacement of 3 inline data tables
    patch_bank1(jp_rom, en_rom)

    # Bank 2: game tables + 8x16 font (localized) + PCM voice routine (code)
    write_bank_asm(
        2,
        "Game tables, 8x16 RLE font, and PCM voice playback routine",
        [
            (0x4000, 0x44A5, "common", "bank2_tables_pre_font.bin", None),
            (0x44A6, 0x47C4, "loc", "bank2_font_8x16.rle", "Font8x16Rle"),
            (0x47C5, 0x792A, "common", "bank2_tables_post_font.bin", None),
            (0x792B, 0x798C, "code", b2_pcm_code, "PlayPcmVoiceSample"),
            (0x798D, 0x7FFF, "common", "bank2_pcm_voice_data.bin", "PcmVoiceData"),
        ],
        jp_rom,
        en_rom,
    )

    # Bank 3: monster names, OAM templates, tilemap/2bpp gfx + 2 small OAM/name code blocks
    write_bank_asm(
        3,
        "Monster names, OAM templates, UI tiles, and OAM/name helper code",
        [
            (0x4000, 0x6AF4, "common", "bank3_pre_names.bin", None),
            (0x6AF5, 0x6BC4, "loc", "bank3_monster_names.bin", "MonsterNames"),
            (0x6BC5, 0x6C46, "common", "bank3_post_monster_names.bin", None),
            (0x6C47, 0x6C68, "code", b3_oam_stub_code, "CopyScreenOamToDa00"),
            (0x6C69, 0x6DD0, "loc", "bank3_oam_templates_1.bin", "Bank3OamTemplates1"),
            (0x6DD1, 0x6ED7, "code", b3_hud_code, "DrawPlayerNameAndHudOam"),
            (0x6ED8, 0x6F27, "common", "bank3_post_hud_code.bin", None),
            (0x6F28, 0x6F4B, "loc", "bank3_tilemap_row_9922.bin", "Bank3TilemapRow9922"),
            (0x6F4C, 0x6FE4, "common", "bank3_mid_tables.bin", None),
            (0x6FE5, 0x70D3, "loc", "bank3_oam_templates_2.bin", "Bank3OamTemplates2"),
            (0x70D4, 0x76E8, "common", "bank3_pre_tiles.bin", None),
            (0x76E9, 0x77E9, "loc", "bank3_ui_tiles.bin", "Bank3UiTiles"),
            (0x77EA, 0x7FFF, "common", "bank3_tail.bin", None),
        ],
        jp_rom,
        en_rom,
    )

    # Bank 4: 100% pure data bank (command streams + RLE compressed screen/dialogue graphics)
    write_bank_asm(
        4,
        "Screen/dialogue RLE graphics and command streams (pure data)",
        [
            (0x4000, 0x41FC, "common", "bank4_cmd_streams.bin", "Bank4CommandStreams"),
            (0x41FD, 0x7899, "loc", "bank4_screen_gfx.bin", "Bank4ScreenGraphics"),
            (0x789A, 0x7FFF, "common", "bank4_tail.bin", None),
        ],
        jp_rom,
        en_rom,
    )

    # Bank 5: 100% pure data bank (screen graphics & tilemaps)
    write_bank_asm(
        5,
        "Screen/menu RLE graphics and tilemaps (pure data)",
        [
            (0x4000, 0x5506, "common", "bank5_head.bin", None),
            (0x5507, 0x6671, "loc", "bank5_screen_gfx.bin", "Bank5ScreenGraphics"),
            (0x6672, 0x7FFF, "common", "bank5_tail.bin", None),
        ],
        jp_rom,
        en_rom,
    )

    # Bank 6: 100% pure data bank (item names + RLE screen graphics & tilemaps)
    write_bank_asm(
        6,
        "Item names and screen/menu RLE graphics & tilemaps (pure data)",
        [
            (0x4000, 0x448D, "common", "bank6_head.bin", None),
            (0x448E, 0x4F12, "loc", "bank6_screen_gfx_1.bin", "Bank6ScreenGraphics1"),
            (0x4F13, 0x5012, "loc", "bank6_item_names.bin", "ItemNames"),
            (0x5013, 0x592B, "common", "bank6_mid.bin", None),
            (0x592C, 0x7F83, "loc", "bank6_screen_gfx_2.bin", "Bank6ScreenGraphics2"),
            (0x7F84, 0x7FFF, "common", "bank6_tail.bin", None),
        ],
        jp_rom,
        en_rom,
    )

    # Sanity check: Bank 0 and Bank 7 must be 100% identical between JP and EN
    assert jp_rom[:0x4000] == en_rom[:0x4000], "Unexpected diff in Bank 0!"
    assert jp_rom[7 * 0x4000 :] == en_rom[7 * 0x4000 :], "Unexpected diff in Bank 7!"

    print("Successfully extracted all common, jp, and en assets and updated bank_001..006.asm!")


if __name__ == "__main__":
    main()
