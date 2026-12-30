#!/usr/bin/env python3
"""Export Cave Noire's separated assets (src/assets/common + src/assets/{en,jp}
+ humanized src/assets/text/) into banked GBDK-2020 C source files under c_src/gen/.

Each ROM data bank (Banks 2-6) is assembled from its separated asset chunks so
all internal 16-bit bank offsets ($4000-$7FFF -> index [addr - 0x4000]) match
the original game's command streams and pointer tables verbatim, with zero IPS
or raw ROM file dependency.

By default (`--source text`), the 4 localized text tables
(`bank1_default_names`, `bank1_sprite_text_oam`, `bank3_monster_names`,
`bank6_item_names`) and the shared Bank 2 $4000-$4026 title/HUD strings prefix
are compiled directly from `src/assets/text/` via `tools/text_assets.py`.

Usage:
    python tools/export_assets_c.py [--lang en|jp] [--out c_src/gen] [--source text|bin] [--text-dir src/assets/text] [--gfx-dir DIR] [--verify-against-bin]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
ASSETS_DIR = REPO_ROOT / "src" / "assets"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
import text_assets as ta  # noqa: E402

# Exact bank layouts matching src/bank_002.asm..bank_006.asm
# Each entry: (start_addr, end_addr_inclusive, source_dir_or_zero, filename_or_None)
BANK_LAYOUTS: dict[int, list[tuple[int, int, str, str | None]]] = {
    2: [
        (0x4000, 0x44A5, "common", "bank2_tables_pre_font.bin"),
        (0x44A6, 0x47C4, "loc", "bank2_font_8x16.rle"),
        (0x47C5, 0x792A, "common", "bank2_tables_post_font.bin"),
        (0x792B, 0x798C, "zero", None),  # PlayPcmVoiceSample (code, not data)
        (0x798D, 0x7FFF, "common", "bank2_pcm_voice_data.bin"),
    ],
    3: [
        (0x4000, 0x6AF4, "common", "bank3_pre_names.bin"),
        (0x6AF5, 0x6BC4, "loc", "bank3_monster_names.bin"),
        (0x6BC5, 0x6C46, "common", "bank3_post_monster_names.bin"),
        (0x6C47, 0x6C68, "zero", None),  # CopyScreenOamToDa00 (code)
        (0x6C69, 0x6DD0, "loc", "bank3_oam_templates_1.bin"),
        (0x6DD1, 0x6ED7, "zero", None),  # DrawPlayerNameAndHudOam (code)
        (0x6ED8, 0x6F27, "common", "bank3_post_hud_code.bin"),
        (0x6F28, 0x6F4B, "loc", "bank3_tilemap_row_9922.bin"),
        (0x6F4C, 0x6FE4, "common", "bank3_mid_tables.bin"),
        (0x6FE5, 0x70D3, "loc", "bank3_oam_templates_2.bin"),
        (0x70D4, 0x76E8, "common", "bank3_pre_tiles.bin"),
        (0x76E9, 0x77E9, "loc", "bank3_ui_tiles.bin"),
        (0x77EA, 0x7FFF, "common", "bank3_tail.bin"),
    ],
    4: [
        (0x4000, 0x41FC, "common", "bank4_cmd_streams.bin"),
        (0x41FD, 0x7899, "loc", "bank4_screen_gfx.bin"),
        (0x789A, 0x7FFF, "common", "bank4_tail.bin"),
    ],
    5: [
        (0x4000, 0x5506, "common", "bank5_head.bin"),
        (0x5507, 0x6671, "loc", "bank5_screen_gfx.bin"),
        (0x6672, 0x7FFF, "common", "bank5_tail.bin"),
    ],
    6: [
        (0x4000, 0x448D, "common", "bank6_head.bin"),
        (0x448E, 0x4F12, "loc", "bank6_screen_gfx_1.bin"),
        (0x4F13, 0x5012, "loc", "bank6_item_names.bin"),
        (0x5013, 0x592B, "common", "bank6_mid.bin"),
        (0x592C, 0x7F83, "loc", "bank6_screen_gfx_2.bin"),
        (0x7F84, 0x7FFF, "common", "bank6_tail.bin"),
    ],
    7: [
        (0x4000, 0x4CE5, "zero", None),  # Bank 7 Konami sound driver (code, ported to sound_gb.c)
        (0x4CE6, 0x7FFF, "common", "bank7_audio_and_anim.bin"),
    ],
}

BANK1_TABLES = [
    ("bank1_hud_oam", "bank1_hud_oam.bin"),
    ("bank1_default_names", "bank1_default_names.bin"),
    ("bank1_sprite_text_oam", "bank1_sprite_text_oam.bin"),
]


def format_c_array(name: str, data: bytes) -> str:
    lines = [f"const uint8_t {name}[{len(data)}] = {{"]
    for i in range(0, len(data), 16):
        chunk = ", ".join(f"0x{b:02x}" for b in data[i : i + 16])
        lines.append(f"    {chunk},")
    lines.append("};")
    return "\n".join(lines)


TITLE_HUD_PREFIX_LEN = 39  # Bank 2 $4000-$4026


def _load_text_overrides(
    lang: str, *, text_dir: Path, verify_against_bin: bool
) -> tuple[dict[str, bytes], bytes]:
    """Compile localized text tables and shared Bank 2 title/HUD prefix from JSON."""
    charmaps = ta.load_charmaps(text_dir / "charmaps.json")
    loc_compiled = ta.compile_lang_tables(lang, charmaps, text_dir=text_dir)
    title_hud_prefix = ta.compile_common_title_hud(charmaps, text_dir=text_dir)
    if len(title_hud_prefix) != TITLE_HUD_PREFIX_LEN:
        raise ValueError(
            f"Compiled title_hud_strings length {len(title_hud_prefix)} != {TITLE_HUD_PREFIX_LEN}"
        )

    if verify_against_bin:
        for fname, data in loc_compiled.items():
            ref = (ASSETS_DIR / lang / fname).read_bytes()
            if data != ref:
                raise ValueError(
                    f"--verify-against-bin failed: compiled {lang}/{fname} ({len(data)} B) "
                    f"differs from binary reference"
                )
        ref_hud = (ASSETS_DIR / "common" / "bank2_tables_pre_font.bin").read_bytes()[:TITLE_HUD_PREFIX_LEN]
        if title_hud_prefix != ref_hud:
            raise ValueError(
                "--verify-against-bin failed: compiled common/title_hud_strings differs from "
                "bank2_tables_pre_font.bin[0:39]"
            )

    return loc_compiled, title_hud_prefix


def build_bank_image(
    bank: int,
    lang: str,
    *,
    loc_overrides: dict[str, bytes] | None = None,
    title_hud_prefix: bytes | None = None,
) -> bytes:
    buf = bytearray()
    expected = 0x4000
    for lo, hi, kind, fname in BANK_LAYOUTS[bank]:
        assert lo == expected, f"Bank {bank}: expected ${expected:04X}, got ${lo:04X}"
        size = hi - lo + 1
        if kind == "zero":
            buf.extend(b"\x00" * size)
        else:
            sub = "common" if kind == "common" else lang
            assert fname is not None
            if kind == "loc" and loc_overrides is not None and fname in loc_overrides:
                data = loc_overrides[fname]
            else:
                data = (ASSETS_DIR / sub / fname).read_bytes()
                if (
                    bank == 2
                    and kind == "common"
                    and fname == "bank2_tables_pre_font.bin"
                    and title_hud_prefix is not None
                ):
                    assert len(title_hud_prefix) == TITLE_HUD_PREFIX_LEN, (
                        f"title_hud_prefix len {len(title_hud_prefix)} != {TITLE_HUD_PREFIX_LEN}"
                    )
                    data = title_hud_prefix + data[TITLE_HUD_PREFIX_LEN:]
            assert len(data) == size, f"{sub}/{fname}: len {len(data)} != {size}"
            buf.extend(data)
        expected = hi + 1
    assert expected == 0x8000 and len(buf) == 0x4000
    return bytes(buf)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", choices=("en", "jp"), default="en")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "c_src" / "gen")
    parser.add_argument(
        "--source",
        choices=("text", "bin"),
        default="text",
        help="Compile name/OAM/title-HUD tables from --text-dir (default) or read raw .bin files.",
    )
    parser.add_argument(
        "--text-dir",
        type=Path,
        default=ta.TEXT_ASSETS_DIR,
        help="Directory containing charmaps.json and {en,jp,common}/*.json (default: src/assets/text).",
    )
    parser.add_argument(
        "--verify-against-bin",
        action="store_true",
        help="When --source text, assert compiled text tables match tracked src/assets/*.bin byte-for-byte.",
    )
    parser.add_argument(
        "--gfx-dir",
        type=Path,
        default=None,
        help="Optional directory of editable Tier 1 / Tier 2 / Tier 3 PNGs & JSONs (from tools/gfx_assets.py) to patch into Banks 2-7.",
    )
    parser.add_argument(
        "--audio-dir",
        type=Path,
        default=None,
        help="Optional directory of editable Bank 2 PCM & Bank 7 audio assets (from tools/audio_assets.py) to patch into Banks 2 & 7.",
    )
    args = parser.parse_args()

    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)

    ga_mod = None
    if args.gfx_dir is not None:
        import gfx_assets as ga_mod  # noqa: E402
        if not args.gfx_dir.is_dir():
            raise FileNotFoundError(f"--gfx-dir does not exist or is not a directory: {args.gfx_dir}")

    aa_mod = None
    if args.audio_dir is not None:
        import audio_assets as aa_mod  # noqa: E402
        if not args.audio_dir.is_dir():
            raise FileNotFoundError(f"--audio-dir does not exist or is not a directory: {args.audio_dir}")

    loc_overrides: dict[str, bytes] | None = None
    title_hud_prefix: bytes | None = None
    if args.source == "text":
        loc_overrides, title_hud_prefix = _load_text_overrides(
            args.lang, text_dir=args.text_dir, verify_against_bin=args.verify_against_bin
        )

    # 1. Bank 1 small localized tables -> ROM bank 1
    b1_parts = [
        "/* Auto-generated by tools/export_assets_c.py — DO NOT EDIT */",
        "#pragma bank 1",
        "#include <stdint.h>",
        "",
    ]
    b1_externs = []
    for cname, fname in BANK1_TABLES:
        if loc_overrides is not None and fname in loc_overrides:
            data = loc_overrides[fname]
        else:
            data = (ASSETS_DIR / args.lang / fname).read_bytes()
        b1_parts.append(format_c_array(cname, data))
        b1_parts.append("")
        b1_externs.append(f"extern const uint8_t {cname}[{len(data)}];")
    (out_dir / "assets_bank1.c").write_text(
        "\n".join(b1_parts), encoding="utf-8", newline="\n"
    )

    # 2. Full 16 KB asset banks 2..7 -> ROM banks 2..7
    bank_externs = []
    total_gfx_patched = 0
    total_audio_patched = 0
    for bank in (2, 3, 4, 5, 6, 7):
        img = build_bank_image(
            bank,
            args.lang,
            loc_overrides=loc_overrides,
            title_hud_prefix=title_hud_prefix,
        )
        if ga_mod is not None and args.gfx_dir is not None:
            img, patched_ids = ga_mod.apply_gfx_dir_overrides(
                bank, img, args.lang, args.gfx_dir
            )
            assert len(img) == 0x4000, f"Bank {bank} patched image size {len(img)} != 16384"
            total_gfx_patched += len(patched_ids)
        if aa_mod is not None and args.audio_dir is not None:
            img, audio_ids = aa_mod.apply_audio_dir_overrides(
                bank, img, args.audio_dir
            )
            assert len(img) == 0x4000, f"Bank {bank} audio-patched image size {len(img)} != 16384"
            total_audio_patched += len(audio_ids)
        c_src = "\n".join(
            [
                "/* Auto-generated by tools/export_assets_c.py — DO NOT EDIT */",
                f"#pragma bank {bank}",
                "#include <stdint.h>",
                "",
                format_c_array(f"asset_bank{bank}_data", img),
                "",
            ]
        )
        (out_dir / f"assets_bank{bank}.c").write_text(
            c_src, encoding="utf-8", newline="\n"
        )
        bank_externs.append(f"extern const uint8_t asset_bank{bank}_data[16384];")

    # 3. Header with externs, bank IDs, and semantic offset helpers
    header = "\n".join(
        [
            "/* Auto-generated by tools/export_assets_c.py — DO NOT EDIT */",
            "#ifndef CAVE_NOIRE_ASSETS_EN_H",
            "#define CAVE_NOIRE_ASSETS_EN_H",
            "",
            "#include <stdint.h>",
            "",
            f'#define ASSET_EXPORT_LANG "{args.lang}"',
            "",
            "#define ASSET_BANK_1 1u",
            "#define ASSET_BANK_2 2u",
            "#define ASSET_BANK_3 3u",
            "#define ASSET_BANK_4 4u",
            "#define ASSET_BANK_5 5u",
            "#define ASSET_BANK_6 6u",
            "#define ASSET_BANK_7 7u",
            "",
            *b1_externs,
            "",
            *bank_externs,
            "",
            "/* Semantic offsets within asset_bankN_data (gb_addr - 0x4000) */",
            "#define ASSET_OFF_FONT_8X16_RLE    (0x44A6u - 0x4000u) /* Bank 2 */",
            "#define ASSET_OFF_MONSTER_NAMES    (0x6AF5u - 0x4000u) /* Bank 3 */",
            "#define ASSET_OFF_ITEM_NAMES       (0x4F13u - 0x4000u) /* Bank 6 */",
            "",
            "#endif /* CAVE_NOIRE_ASSETS_EN_H */",
            "",
        ]
    )
    (out_dir / "assets_en.h").write_text(header, encoding="utf-8", newline="\n")
    notes = []
    if args.gfx_dir is not None:
        notes.append(f"{total_gfx_patched} --gfx-dir")
    if args.audio_dir is not None:
        notes.append(f"{total_audio_patched} --audio-dir")
    extra_note = f" (with {', '.join(notes)} override(s))" if notes else ""
    print(f"Exported {args.lang.upper()} C assets (Banks 1-7) to {out_dir}{extra_note}")


if __name__ == "__main__":
    main()
