#!/usr/bin/env python3
"""Mandatory round-trip, E2E export, negative-control & licensing-hygiene
verification suite for Step 4.2 editable graphics pipeline (`tools/gfx_assets.py`,
`tools/gfx_manifest.json`, and `tools/export_assets_c.py --gfx-dir`).

Scenarios:
  - G1 (`tier1_uncompressed_roundtrip`, EQUIV + REPRO + EXACT):
      Full Tier 1 uncompressed 2bpp exact byte-for-byte SHA-256 round-trip
      (`bank -> PNG -> pack -> bank == original`) across all 5 Tier 1 groups
      (`bank2_monsters`, `bank5_avatars`, `bank6_item_icons`,
      `bank6_dungeon_ui_raw`, `bank5_hud_raw`) for BOTH EN and JP, plus
      pointer/overlap invariants (`B2 cid=13/18`, `B6 $53DE=0x04`, shared item
      pointers `[15,16,17]` and `[21,22,23,24]`) and CLI `--extract`/`--pack`.
  - G2 (`tier2_rle_dp_roundtrip`, EQUIV + REPRO + EXACT):
      Full Tier 2 standalone RLE 2bpp lossless round-trip
      (`bank -> decompress -> PNG -> 2bpp -> compress_rle_optimal -> decompress
      == original 2bpp` with `len(rle) <= slot_capacity`) across all 6 Tier 2
      groups for BOTH EN and JP, Bank 7 pointer/header checks, synthetic
      Konami RLE opcode tests (repeat, inc, literal, plane modes 1..6), and
      CLI `--verify` check.
  - G3 (`export_assets_c_gfx_dir_e2e`, EQUIV + EXACT):
      End-to-end `export_assets_c.py --gfx-dir <tmp>` proof:
      1. Unmodified Tier 1 PNGs (and full Tier 1 + Tier 2 extract) fed into
         `export_assets_c.py --gfx-dir <tmp>` produce 100% byte-identical
         `assets_bank2.c`, `assets_bank5.c`, `assets_bank6.c` (all 8 files!).
      2. Mutating 1 pixel in an extracted Tier 1 PNG (`item_01_heal.png`) AND
         1 pixel in an extracted Tier 2 PNG (`font_8x16_en.png`) produces exact
         expected changes ONLY in `assets_bank6.c` and `assets_bank2.c`, and
         decoding the emitted C bytes yields the exact edited pixel in both!
  - G4 (`negative_controls_and_hygiene`, EXACT):
      1. Wrong PNG dimensions -> raises ValueError.
      2. Out-of-palette RGB color `(255, 0, 0)` -> raises ValueError.
      3. Non-blank pixel in unused trailing padding tile -> raises ValueError.
      4. Bank 6 `$53DE` overlap violation (editing Item 14 final byte away from
         `0x04`) -> raises ValueError.
      5. Oversized incompressible RLE stream exceeding `slot_capacity` -> raises
         ValueError.
      6. Licensing/hygiene gate: zero `.png` files under `src/assets/` or
         `tools/`, zero tracked sprite PNGs in `git ls-files`, and zero default
         ROM drift (`cave_noire_c_deterministic.gb` matches manifest SHA-256).

Usage:
    python tools/verify_gfx_assets.py
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))
import export_assets_c as eac  # noqa: E402
import gfx_assets as ga  # noqa: E402
import test_harness as th  # noqa: E402

ALL_GEN_FILES: tuple[str, ...] = (
    "assets_bank1.c",
    "assets_bank2.c",
    "assets_bank3.c",
    "assets_bank4.c",
    "assets_bank5.c",
    "assets_bank6.c",
    "assets_bank7.c",
    "assets_en.h",
)

HEX_BYTE_RE = re.compile(r"0x([0-9a-fA-F]{2})")

EXPECTED_TIER1_GROUPS: dict[str, tuple[int, int]] = {
    # group: (expected_asset_count, expected_total_tiles)
    "bank2_monsters": (25, 324),
    "bank5_avatars": (6, 72),
    "bank6_item_icons": (26, 104),
    "bank6_dungeon_ui_raw": (1, 36),
    "bank5_hud_raw": (1, 1),
}

EXPECTED_TIER2_GROUPS: dict[str, int] = {
    # group: expected_manifest_entries (across common + en + jp)
    "bank2_font_8x16": 2,
    "bank2_title_logo": 1,
    "bank5_dungeon_themes": 4,
    "bank6_title_hud_font_8x8": 2,
    "bank6_item_font_8x16": 2,
    "bank7_anim_bg_tiles": 10,
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _u16(buf: bytes, gb_addr: int) -> int:
    off = gb_addr - 0x4000
    return buf[off] | (buf[off + 1] << 8)


def _parse_c_array_bytes(c_src: str) -> bytes:
    brace_start = c_src.index("{")
    brace_end = c_src.rindex("}")
    return bytes(int(m.group(1), 16) for m in HEX_BYTE_RE.finditer(c_src[brace_start:brace_end]))


def test_g1_tier1_uncompressed_roundtrip(
    rec: th.CheckRecorder, specs: tuple[ga.GfxAssetSpec, ...]
) -> None:
    print("\n=== G1: Tier 1 Uncompressed 2bpp Exact Byte-for-Byte SHA-256 Round-Trip (EN & JP) ===")
    with rec.scenario("tier1_uncompressed_roundtrip", mandatory=True, min_assertions=18):
        t1_specs = [s for s in specs if s.tier == 1]
        rec.exact("Tier 1 manifest asset count == 59 across 5 groups", len(t1_specs), 59)

        # Verify group counts & tile counts
        for grp, (exp_cnt, exp_tiles) in EXPECTED_TIER1_GROUPS.items():
            grp_specs = [s for s in t1_specs if s.group == grp]
            rec.exact(
                f"Tier 1 group {grp}: count={exp_cnt}, tiles={exp_tiles}",
                (len(grp_specs), sum(s.tile_count for s in grp_specs)),
                (exp_cnt, exp_tiles),
            )

        # Round-trip every Tier 1 group for BOTH EN and JP via real PNG files on disk
        with tempfile.TemporaryDirectory(prefix="cn_gfx_g1_") as td:
            for lang in ("en", "jp"):
                out_png_dir = Path(td) / f"png_{lang}"
                out_bank_dir = Path(td) / f"banks_{lang}"

                idx_doc = ga.extract_to_dir(lang, out_png_dir, tier=1)
                rec.exact(
                    f"Tier 1 extract ({lang}): 59 PNGs + index.json emitted",
                    (idx_doc["asset_count"], (out_png_dir / "index.json").is_file()),
                    (59, True),
                )

                # Verify every emitted PNG has exact dimensions & DMG palette
                bad_imgs: list[str] = []
                for spec in ga.filter_assets(specs, lang=lang, tier=1):
                    p = out_png_dir / spec.rel_path
                    with Image.open(p) as im:
                        if im.mode != "P" or im.size != spec.image_size:
                            bad_imgs.append(f"{spec.id}:{im.mode}:{im.size}")
                rec.exact(f"Tier 1 PNGs ({lang}): all 59 indexed mode='P' with exact dimensions", bad_imgs, [])

                # Pack back into 16 KB banks and verify 100% SHA-256 exact match
                packed = ga.pack_from_dir(lang, out_png_dir, out_bank_dir)
                for bank in (2, 5, 6):
                    orig_bank = eac.build_bank_image(bank, lang)
                    repacked_bank, patched_ids = packed[bank]
                    rec.equiv(
                        f"Tier 1 ({lang}) Bank {bank} round-trip byte-identical ({len(patched_ids)} assets)",
                        repacked_bank,
                        orig_bank,
                        f"sha256={_sha256(repacked_bank)[:16]}",
                    )

        # Explicit Bank 2 cid=13 / cid=18 alias invariant & Bank 6 $53DE / shared item pointer invariants
        b2 = eac.build_bank_image(2, "en")
        c13_ptr = _u16(b2, 0x4A2A + 13 * 2)
        c13_cnt = b2[0x4A12 - 0x4000 + 13]
        c18_ptr = _u16(b2, 0x4A2A + 18 * 2)
        c18_cnt = b2[0x4A12 - 0x4000 + 18]
        rec.repro(
            "Bank 2 cid=18 ($4FA2, 8t) exact alias to cid=13[8:16] ($4F22+128..$5021)",
            (c13_ptr, c13_cnt, c18_ptr, c18_cnt, b2[c18_ptr - 0x4000 : c18_ptr - 0x4000 + 128]),
            (0x4F22, 16, 0x4FA2, 8, b2[c13_ptr - 0x4000 + 128 : c13_ptr - 0x4000 + 256]),
        )

        b6 = eac.build_bank_image(6, "en")
        ptrs_15_17 = [_u16(b6, 0x5011 + iid * 2) for iid in (15, 16, 17)]
        ptrs_21_24 = [_u16(b6, 0x5011 + iid * 2) for iid in (21, 22, 23, 24)]
        rec.exact(
            "Bank 6 $53DE==0x04 overlap & shared pointers [15,16,17]=$53DE, [21..24]=$54E2",
            (b6[0x53DE - 0x4000], ptrs_15_17, ptrs_21_24),
            (0x04, [0x53DE, 0x53DE, 0x53DE], [0x54E2, 0x54E2, 0x54E2, 0x54E2]),
        )


def test_g2_tier2_rle_dp_roundtrip(
    rec: th.CheckRecorder, specs: tuple[ga.GfxAssetSpec, ...]
) -> None:
    print("\n=== G2: Tier 2 Standalone RLE 2bpp Optimal-DP Lossless Round-Trip (EN & JP) ===")
    with rec.scenario("tier2_rle_dp_roundtrip", mandatory=True, min_assertions=30):
        t2_specs = [s for s in specs if s.tier == 2]
        rec.exact("Tier 2 manifest stream count == 21 across 6 groups", len(t2_specs), 21)

        for grp, exp_cnt in EXPECTED_TIER2_GROUPS.items():
            grp_specs = [s for s in t2_specs if s.group == grp]
            rec.exact(f"Tier 2 group {grp}: stream count == {exp_cnt}", len(grp_specs), exp_cnt)

        # Full PNG + compress_rle_optimal round-trip for every Tier 2 stream across EN & JP
        total_orig_rle = 0
        total_dp_rle = 0
        counted_ids: set[str] = set()

        with tempfile.TemporaryDirectory(prefix="cn_gfx_g2_") as td:
            for lang in ("en", "jp"):
                out_dir = Path(td) / f"t2_{lang}"
                ga.extract_to_dir(lang, out_dir, tier=2)
                active_t2 = ga.filter_assets(specs, lang=lang, tier=2)
                for spec in active_t2:
                    bank_img = eac.build_bank_image(spec.bank, lang)
                    orig_2bpp, orig_comp_len = ga.extract_asset_2bpp(spec, bank_img)
                    png_path = out_dir / spec.rel_path

                    # Force optimal DP RLE re-encode from the saved PNG
                    dp_rle, was_reenc = ga.pack_asset_from_png(
                        spec, png_path, bank_img=bank_img, force_reencode_rle=True
                    )
                    redec_2bpp, consumed = ga.decompress_rle(dp_rle, 0)
                    assert spec.slot_capacity is not None

                    if spec.id not in counted_ids:
                        counted_ids.add(spec.id)
                        total_orig_rle += orig_comp_len
                        total_dp_rle += len(dp_rle)

                    rec.equiv(
                        f"Tier 2 {spec.id} ({lang}): PNG->2bpp->DP-RLE->decompress == original "
                        f"({orig_comp_len}B -> {len(dp_rle)}B, slot={spec.slot_capacity}B, "
                        f"saved={orig_comp_len - len(dp_rle):+d}B)",
                        (was_reenc, consumed == len(dp_rle), len(dp_rle) <= spec.slot_capacity, redec_2bpp),
                        (True, True, True, orig_2bpp),
                    )

        rec.repro(
            f"Tier 2 optimal DP achieves documented >=780B net savings across all 21 streams "
            f"({total_orig_rle}B -> {total_dp_rle}B, saved={total_orig_rle - total_dp_rle:+d}B)",
            total_dp_rle < total_orig_rle and (total_orig_rle - total_dp_rle) >= 780,
            True,
        )

        # Verify Bank 7 pointer table ($7CEF modes 1..10) & dark fog header ($7F8F=$D800)
        b7 = eac.build_bank_image(7, "en")
        mode_ptrs = [_u16(b7, 0x7CEF + m * 2) for m in range(1, 11)]
        expected_mode_ptrs = [0x7D05, 0x7D05, 0x7D47, 0x7D89, 0x7DC7, 0x7E85, 0x7EB6, 0x7EE8, 0x7F1A, 0x7F4C]
        rec.exact(
            "Bank 7 $7CEF anim pointer table (modes 1..10) + $7F8F=$D800 header match manifest",
            (mode_ptrs, _u16(b7, 0x7F8F)),
            (expected_mode_ptrs, 0xD800),
        )

        # Synthetic Konami RLE unit tests exercising EVERY opcode family (repeat, inc, lit, plane modes 1..6)
        synth_cases = (
            ("repeat_run", b"\x5A" * 40),
            ("inc_run", bytes((0xF0 + i) & 0xFF for i in range(32))),
            ("plane_mode1_v00", bytes(b for v in range(10, 26) for b in (v, 0x00))),
            ("plane_mode2_00v", bytes(b for v in range(10, 26) for b in (0x00, v))),
            ("plane_mode3_vv", bytes(b for v in range(10, 26) for b in (v, v))),
            ("plane_mode4_FFv", bytes(b for v in range(10, 26) for b in (0xFF, v))),
            ("plane_mode5_vFF", bytes(b for v in range(10, 26) for b in (v, 0xFF))),
            ("plane_mode6_invv", bytes(b for v in range(10, 26) for b in ((~v) & 0xFF, v))),
            ("mixed_all_opcodes", b"\x00" * 16 + bytes(range(16)) + bytes(b for v in (0x12, 0x34, 0x56, 0x78, 0x9A) for b in (v, v)) + b"\xA5\x5A\x3C"),
        )
        synth_ok = True
        for label, payload in synth_cases:
            enc = ga.compress_rle_optimal(payload)
            dec, used = ga.decompress_rle(enc, 0)
            if dec != payload or used != len(enc) or len(enc) >= len(payload):
                synth_ok = False
                break
        rec.exact(
            "synthetic Konami RLE opcode tests (repeat, inc, plane modes 1..6, mixed) compress & decode losslessly",
            synth_ok,
            True,
        )

        # CLI --verify exits 0
        proc = subprocess.run(
            [sys.executable, str(TOOLS_DIR / "gfx_assets.py"), "--verify"],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        rec.exact(
            "CLI gfx_assets.py --verify exits 0",
            proc.returncode,
            0,
            proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else "",
        )


def test_g3_export_assets_c_gfx_dir_e2e(
    rec: th.CheckRecorder, specs: tuple[ga.GfxAssetSpec, ...]
) -> None:
    print("\n=== G3: End-to-End export_assets_c.py --gfx-dir Proof (Unmodified Parity + Live 1-Pixel Edits) ===")
    with rec.scenario("export_assets_c_gfx_dir_e2e", mandatory=True, min_assertions=11):
        with tempfile.TemporaryDirectory(prefix="cn_gfx_g3_") as td:
            td_path = Path(td)
            base_out = td_path / "base_c"
            t1_pngs = td_path / "t1_pngs"
            t1_out = td_path / "t1_c"
            all_pngs = td_path / "all_pngs"
            all_out = td_path / "all_c"
            edit_out = td_path / "edit_c"

            # 1. Baseline export without --gfx-dir
            p_base = subprocess.run(
                [sys.executable, str(TOOLS_DIR / "export_assets_c.py"), "--lang", "en", "--out", str(base_out)],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            rec.exact("baseline export_assets_c.py (no --gfx-dir) exits 0", p_base.returncode, 0)

            # 2. Export unmodified Tier 1 PNGs -> feed into export_assets_c.py --gfx-dir
            ga.extract_to_dir("en", t1_pngs, tier=1)
            p_t1 = subprocess.run(
                [
                    sys.executable,
                    str(TOOLS_DIR / "export_assets_c.py"),
                    "--lang",
                    "en",
                    "--out",
                    str(t1_out),
                    "--gfx-dir",
                    str(t1_pngs),
                ],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            rec.exact("export_assets_c.py --gfx-dir (unmodified Tier 1) exits 0", p_t1.returncode, 0)
            for fname in ("assets_bank2.c", "assets_bank5.c", "assets_bank6.c"):
                rec.equiv(
                    f"unmodified Tier 1 --gfx-dir produces byte-identical {fname}",
                    (t1_out / fname).read_bytes(),
                    (base_out / fname).read_bytes(),
                )

            # 3. Export ALL unmodified Tier 1 + Tier 2 PNGs -> feed into --gfx-dir -> all 8 files identical
            ga.extract_to_dir("en", all_pngs, tier=None)
            p_all = subprocess.run(
                [
                    sys.executable,
                    str(TOOLS_DIR / "export_assets_c.py"),
                    "--lang",
                    "en",
                    "--out",
                    str(all_out),
                    "--gfx-dir",
                    str(all_pngs),
                ],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            diffs_all = [
                f for f in ALL_GEN_FILES if (all_out / f).read_bytes() != (base_out / f).read_bytes()
            ]
            rec.equiv(
                "unmodified full (Tier 1 + Tier 2) --gfx-dir produces 8/8 byte-identical C files",
                (p_all.returncode, diffs_all),
                (0, []),
            )

            # 4. Mutate 1 pixel in Tier 1 (Bank 6 Item 1 Heal) AND 1 pixel in Tier 2 (Bank 2 EN 8x16 font)
            heal_spec = next(s for s in specs if s.id == "b6_item_01_heal")
            font_spec = next(s for s in specs if s.id == "b2_font_8x16_en")
            heal_png = all_pngs / heal_spec.rel_path
            font_png = all_pngs / font_spec.rel_path

            # Toggle pixel (0, 0) between shade 0 (white) and shade 3 (black)
            with Image.open(heal_png) as im:
                orig_heal_px = im.getpixel((0, 0))
                new_heal_px = 3 if orig_heal_px != 3 else 0
                im.putpixel((0, 0), new_heal_px)
                im.save(heal_png, format="PNG")

            with Image.open(font_png) as im:
                orig_font_px = im.getpixel((0, 0))
                new_font_px = 3 if orig_font_px != 3 else 0
                im.putpixel((0, 0), new_font_px)
                im.save(font_png, format="PNG")

            p_edit = subprocess.run(
                [
                    sys.executable,
                    str(TOOLS_DIR / "export_assets_c.py"),
                    "--lang",
                    "en",
                    "--out",
                    str(edit_out),
                    "--gfx-dir",
                    str(all_pngs),
                ],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            rec.exact("export_assets_c.py --gfx-dir (mutated Tier 1 + Tier 2) exits 0", p_edit.returncode, 0)

            changed_files = [
                f for f in ALL_GEN_FILES if (edit_out / f).read_bytes() != (base_out / f).read_bytes()
            ]
            rec.exact(
                "mutated Heal + EN font changes ONLY assets_bank2.c and assets_bank6.c",
                changed_files,
                ["assets_bank2.c", "assets_bank6.c"],
            )

            # Decode emitted assets_bank6.c and verify ONLY Heal pixel (0, 0) changed
            base_b6 = _parse_c_array_bytes((base_out / "assets_bank6.c").read_text(encoding="utf-8"))
            edit_b6 = _parse_c_array_bytes((edit_out / "assets_bank6.c").read_text(encoding="utf-8"))
            b6_diff_offs = [i for i in range(len(base_b6)) if base_b6[i] != edit_b6[i]]
            heal_off = heal_spec.bank_offset
            rec.exact(
                "assets_bank6.c changes ONLY at Heal tile 0 row 0 ($5052-$5053)",
                b6_diff_offs,
                [heal_off, heal_off + 1],
            )
            decoded_heal_img = ga.tiles_2bpp_to_png(
                edit_b6[heal_off : heal_off + heal_spec.raw_byte_size],
                heal_spec.tile_count,
                heal_spec.layout,
                heal_spec.cols,
                heal_spec.rows,
            )
            rec.equiv(
                "decoded emitted assets_bank6.c Heal PNG has exact edited pixel (0,0)",
                decoded_heal_img.tobytes(),
                Image.open(heal_png).tobytes(),
            )

            # Decode emitted assets_bank2.c RLE stream and verify ONLY font pixel (0, 0) changed
            base_b2 = _parse_c_array_bytes((base_out / "assets_bank2.c").read_text(encoding="utf-8"))
            edit_b2 = _parse_c_array_bytes((edit_out / "assets_bank2.c").read_text(encoding="utf-8"))
            font_off = font_spec.bank_offset
            assert font_spec.slot_capacity is not None
            outside_diffs = [
                i
                for i in range(len(base_b2))
                if base_b2[i] != edit_b2[i] and not (font_off <= i < font_off + font_spec.slot_capacity)
            ]
            rec.exact(
                "assets_bank2.c changes strictly confined within EN font slot $44A6-$47C4",
                outside_diffs,
                [],
            )
            dec_font_2bpp, _used = ga.decompress_rle(edit_b2, font_off)
            decoded_font_img = ga.tiles_2bpp_to_png(
                dec_font_2bpp,
                font_spec.tile_count,
                font_spec.layout,
                font_spec.cols,
                font_spec.rows,
            )
            rec.equiv(
                "decompressed emitted assets_bank2.c EN font PNG has exact edited pixel (0,0)",
                decoded_font_img.tobytes(),
                Image.open(font_png).tobytes(),
            )

            # 5. JP --gfx-dir end-to-end check (unmodified 8/8 parity + JP Bank 2 cross-slice font $44A6-$48AB edit)
            jp_base_out = td_path / "jp_base_c"
            jp_pngs = td_path / "jp_pngs"
            jp_unmod_out = td_path / "jp_unmod_c"
            jp_edit_out = td_path / "jp_edit_c"
            p_jp_base = subprocess.run(
                [sys.executable, str(TOOLS_DIR / "export_assets_c.py"), "--lang", "jp", "--out", str(jp_base_out)],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            ga.extract_to_dir("jp", jp_pngs, tier=None)
            p_jp_unmod = subprocess.run(
                [
                    sys.executable,
                    str(TOOLS_DIR / "export_assets_c.py"),
                    "--lang",
                    "jp",
                    "--out",
                    str(jp_unmod_out),
                    "--gfx-dir",
                    str(jp_pngs),
                ],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            jp_diffs_unmod = [
                f for f in ALL_GEN_FILES if (jp_unmod_out / f).read_bytes() != (jp_base_out / f).read_bytes()
            ]
            rec.equiv(
                "JP unmodified full --gfx-dir produces 8/8 byte-identical C files",
                (p_jp_base.returncode, p_jp_unmod.returncode, jp_diffs_unmod),
                (0, 0, []),
            )

            jp_font_spec = next(s for s in specs if s.id == "b2_font_8x16_jp")
            jp_font_png = jp_pngs / jp_font_spec.rel_path
            with Image.open(jp_font_png) as im:
                orig_jp_px = im.getpixel((0, 0))
                im.putpixel((0, 0), 3 if orig_jp_px != 3 else 0)
                im.save(jp_font_png, format="PNG")

            p_jp_edit = subprocess.run(
                [
                    sys.executable,
                    str(TOOLS_DIR / "export_assets_c.py"),
                    "--lang",
                    "jp",
                    "--out",
                    str(jp_edit_out),
                    "--gfx-dir",
                    str(jp_pngs),
                ],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            jp_base_b2 = _parse_c_array_bytes((jp_base_out / "assets_bank2.c").read_text(encoding="utf-8"))
            jp_edit_b2 = _parse_c_array_bytes((jp_edit_out / "assets_bank2.c").read_text(encoding="utf-8"))
            jp_off = jp_font_spec.bank_offset
            assert jp_font_spec.slot_capacity is not None
            jp_outside = [
                i
                for i in range(len(jp_base_b2))
                if jp_base_b2[i] != jp_edit_b2[i] and not (jp_off <= i < jp_off + jp_font_spec.slot_capacity)
            ]
            dec_jp_2bpp, _ = ga.decompress_rle(jp_edit_b2, jp_off)
            dec_jp_img = ga.tiles_2bpp_to_png(
                dec_jp_2bpp, jp_font_spec.tile_count, jp_font_spec.layout, jp_font_spec.cols, jp_font_spec.rows
            )
            rec.equiv(
                "JP mutated Bank 2 font ($44A6-$48AB cross-slice slot) propagates cleanly via --gfx-dir",
                (p_jp_edit.returncode, jp_outside, dec_jp_img.tobytes()),
                (0, [], Image.open(jp_font_png).tobytes()),
            )


def test_g4_negative_controls_and_hygiene(
    rec: th.CheckRecorder, specs: tuple[ga.GfxAssetSpec, ...]
) -> None:
    print("\n=== G4: Negative Controls & Licensing / ROM-Identity Hygiene ===")
    with rec.scenario("negative_controls_and_hygiene", mandatory=True, min_assertions=9):
        with tempfile.TemporaryDirectory(prefix="cn_gfx_g4_") as td:
            td_path = Path(td)

            # 1. Wrong PNG dimensions -> ValueError
            bad_dim_path = td_path / "wrong_dims.png"
            im_dim = Image.new("P", (24, 16), 0)
            im_dim.putpalette(ga.DMG_PALETTE_FLAT)
            im_dim.save(bad_dim_path, format="PNG")
            dim_raised = False
            try:
                ga.png_to_tiles_2bpp(bad_dim_path, 4, "metatile_2x2_col", 1, 1)
            except ValueError:
                dim_raised = True
            rec.exact("negative control: wrong PNG dimensions raises ValueError", dim_raised, True)

            # 2. Out-of-palette RGB color (255, 0, 0) -> ValueError
            bad_rgb_path = td_path / "bad_rgb.png"
            im_rgb = Image.new("RGB", (16, 16), (255, 255, 255))
            im_rgb.putpixel((3, 4), (255, 0, 0))
            im_rgb.save(bad_rgb_path, format="PNG")
            rgb_raised = False
            try:
                ga.png_to_tiles_2bpp(bad_rgb_path, 4, "metatile_2x2_col", 1, 1)
            except ValueError:
                rgb_raised = True
            rec.exact("negative control: out-of-palette RGB(255,0,0) raises ValueError", rgb_raised, True)

            # 2b. Non-opaque alpha pixel in RGBA PNG -> ValueError
            bad_alpha_path = td_path / "bad_alpha.png"
            im_alpha = Image.new("RGBA", (16, 16), (255, 255, 255, 255))
            im_alpha.putpixel((2, 2), (255, 255, 255, 128))
            im_alpha.save(bad_alpha_path, format="PNG")
            alpha_raised = False
            try:
                ga.png_to_tiles_2bpp(bad_alpha_path, 4, "metatile_2x2_col", 1, 1)
            except ValueError:
                alpha_raised = True
            rec.exact("negative control: non-opaque alpha pixel in RGBA PNG raises ValueError", alpha_raised, True)

            # 3. Non-blank pixel in unused trailing padding cell -> ValueError
            logo_spec = next(s for s in specs if s.id == "b2_title_logo")
            b2 = eac.build_bank_image(2, "en")
            logo_2bpp, _ = ga.extract_asset_2bpp(logo_spec, b2)
            logo_im = ga.tiles_2bpp_to_png(logo_2bpp, logo_spec.tile_count, logo_spec.layout, logo_spec.cols, logo_spec.rows)
            # Slot 79 is the single unused padding tile at col=15, row=4 -> pixel (120, 32)
            logo_im.putpixel((120, 32), 3)
            pad_raised = False
            try:
                ga.png_to_tiles_2bpp(logo_im, logo_spec.tile_count, logo_spec.layout, logo_spec.cols, logo_spec.rows)
            except ValueError:
                pad_raised = True
            rec.exact("negative control: non-blank pixel in unused padding cell raises ValueError", pad_raised, True)

            # 4. Bank 6 $53DE overlap violation (editing Item 14 final byte away from 0x04) -> ValueError
            blaze_spec = next(s for s in specs if s.id == "b6_item_14_blaze")
            b6 = eac.build_bank_image(6, "en")
            blaze_2bpp, _ = ga.extract_asset_2bpp(blaze_spec, b6)
            blaze_im = ga.tiles_2bpp_to_png(blaze_2bpp, blaze_spec.tile_count, blaze_spec.layout, blaze_spec.cols, blaze_spec.rows)
            # Tile 3 (BR quadrant) row 7 hi-bitplane is byte 63 ($53DE = 0x04).
            # Flipping pixel (15, 15) shade 0 -> 3 sets bit 0 of both lo and hi -> $53DE becomes 0x05 != 0x04!
            blaze_im.putpixel((15, 15), 3)
            blaze_path = td_path / "item_14_blaze_bad.png"
            blaze_im.save(blaze_path, format="PNG")
            overlap_raised = False
            try:
                ga.pack_asset_from_png(blaze_spec, blaze_path, bank_img=b6)
            except ValueError as exc:
                overlap_raised = "53DE" in str(exc)
            rec.exact(
                "negative control: Bank 6 $53DE overlap violation on Item 14 raises ValueError",
                overlap_raised,
                True,
            )

            # 5. Oversized incompressible RLE stream exceeding real manifest slot_capacity -> ValueError
            # Construct high-entropy incompressible 2bpp PNG for real Bank 6 digits slot (10 tiles = 160B, slot=84B)
            digits_spec = next(s for s in specs if s.id == "b6_title_hud_font_digits")
            incomp = bytes((i * 73 + (i // 16) * 37 + 19) & 0xFF for i in range(160))
            incomp_png = td_path / "incomp_digits.png"
            ga.tiles_2bpp_to_png(
                incomp, digits_spec.tile_count, digits_spec.layout, digits_spec.cols, digits_spec.rows
            ).save(incomp_png, format="PNG")
            ovf_raised = False
            try:
                ga.pack_asset_from_png(digits_spec, incomp_png, bank_img=b6)
            except ValueError:
                ovf_raised = True
            rec.exact(
                "negative control: oversized incompressible PNG for real manifest slot (b6_title_hud_font_digits, 84B) raises ValueError",
                ovf_raised,
                True,
            )

        # 6. Licensing & hygiene gate: ZERO .png files under src/assets/ or tools/ (excluding third-party tools/mgbdis submodule)
        pngs_in_assets = sorted(
            str(p.relative_to(REPO_ROOT))
            for p in (REPO_ROOT / "src" / "assets").rglob("*.png")
        )
        mgbdis_root = REPO_ROOT / "tools" / "mgbdis"
        pngs_in_tools = sorted(
            str(p.relative_to(REPO_ROOT))
            for p in (REPO_ROOT / "tools").rglob("*.png")
            if not p.is_relative_to(mgbdis_root)
        )
        rec.exact(
            "hygiene: zero .png files under src/assets/ and tools/ (excl. mgbdis submodule)",
            (pngs_in_assets, pngs_in_tools),
            ([], []),
        )

        # 7. git ls-files has zero tracked .png files anywhere in the repository
        gproc = subprocess.run(
            ["git", "ls-files", "*.png"],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        tracked_gfx_pngs = [line.strip() for line in gproc.stdout.splitlines() if line.strip()]
        rec.exact(
            "hygiene: git ls-files tracks zero .png files across repository",
            (gproc.returncode, tracked_gfx_pngs),
            (0, []),
        )

        # 8. Manifest contains ZERO pixel/bitmap payload fields
        manifest_raw = json.loads(ga.MANIFEST_PATH.read_text(encoding="utf-8"))
        forbidden_keys = {"pixels", "bytes", "raw_hex", "bitmap", "data", "rle_hex"}
        bad_manifest_keys = [
            f"{a['id']}.{k}"
            for a in manifest_raw["assets"]
            for k in a.keys()
            if k in forbidden_keys
        ]
        rec.exact("hygiene: tools/gfx_manifest.json contains zero pixel/bitmap fields", bad_manifest_keys, [])

        # 9. Zero default ROM drift: cave_noire_c_deterministic.gb matches manifest c_det_sha256
        replay_manifest = json.loads((REPO_ROOT / "fixtures" / "replays" / "manifest.json").read_text(encoding="utf-8"))
        expected_c_det_sha = replay_manifest["rom_identities"]["c_det_sha256"]
        actual_c_det_sha = _sha256(th.C_DET_ROM_PATH.read_bytes())
        rec.exact(
            "zero default ROM drift: c_src/cave_noire_c_deterministic.gb matches manifest c_det_sha256",
            actual_c_det_sha,
            expected_c_det_sha,
            f"{actual_c_det_sha[:16]}",
        )


def main() -> int:
    rec = th.CheckRecorder("gfx_assets_roundtrip")
    specs = ga.load_manifest()
    test_g1_tier1_uncompressed_roundtrip(rec, specs)
    test_g2_tier2_rle_dp_roundtrip(rec, specs)
    test_g3_export_assets_c_gfx_dir_e2e(rec, specs)
    test_g4_negative_controls_and_hygiene(rec, specs)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
