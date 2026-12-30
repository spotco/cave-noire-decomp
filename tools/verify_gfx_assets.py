#!/usr/bin/env python3
"""Mandatory round-trip, E2E export, negative-control & licensing-hygiene
verification suite for Step 4.2 + Step 9 (P9) editable graphics, OAM, tilemap
& command-stream pipeline (`tools/gfx_assets.py`, `tools/gfx_manifest.json`,
and `tools/export_assets_c.py --gfx-dir`).

Scenarios:
  - G1 (`tier1_uncompressed_roundtrip`, EQUIV + REPRO + EXACT):
      Full Tier 1 uncompressed 2bpp exact byte-for-byte SHA-256 round-trip
      across all 5 Tier 1 groups (59 assets / 537 tiles) for BOTH EN and JP.
  - G2 (`tier2_rle_dp_roundtrip`, EQUIV + REPRO + EXACT):
      Full Tier 2 standalone RLE 2bpp optimal-DP lossless round-trip across
      all 6 Tier 2 groups (21 streams / 1,010 tiles) for BOTH EN and JP.
  - G3 (`export_assets_c_gfx_dir_e2e`, EQUIV + EXACT):
      End-to-end `export_assets_c.py --gfx-dir <tmp>` proof: unmodified full
      extract (Tier 1 + Tier 2 + Tier 3) yields 8/8 byte-identical C files for
      BOTH EN & JP, and 1-pixel Tier 1/Tier 2 edits propagate strictly within
      their declared slots.
  - G4 (`negative_controls_and_hygiene`, EXACT):
      Tier 1/2 negative controls (dims, RGB, alpha, padding, `$53DE` overlap,
      real-slot RLE overflow), recursive zero-payload manifest audit, zero
      committed `.png` files, and zero default ROM drift (`c_det_sha256`).
  - G5 (`tier3_bank3_oam_and_tilemap_roundtrip`, EQUIV + EXACT):
      P9 Group 1 — Bank 3 OAM Templates 1 (`$6C69-$6DD0`, 360 B), OAM Templates
      2 (`$6FE5-$70F8`, 276 B cross-slice), and `$6F28-$6F4B` tilemap row &
      level banners (36 B): 100% byte-for-byte SHA-256 round-trip for EN & JP +
      live edit propagation through `export_assets_c.py --gfx-dir`.
  - G6 (`tier3_bank6_quest_confirm_roundtrip`, EQUIV + EXACT):
      P9 Group 2 — Bank 6 `$7C43` Quest Confirm sentences (`$7C45-$7D0E`,
      202 B) + companion `$701A` baked screen tileset (JP 128t clean; EN 127t +
      15 trailing partial-tile quirk bytes preserving `$97FF=0x8F`): 100% exact
      round-trip for EN & JP + live edit propagation via `--gfx-dir`.
  - G7 (`tier3_screen_streams_tilemaps_and_quirks`, EQUIV + REPRO + EXACT):
      P9 Group 3 — All 4 Bank 3/4/5/6 command-stream tables (62 unique streams
      + 1 alias `$4AAE`), all 92 screen RLE tilesets (incl. all 9 non-16B-
      aligned streams & Bank 6 `$42BE/$4331`), all 40 clean screen RLE tilemaps
      (incl. JP Bank 5 `$6534`), EN Bank 5 `$6534-$699B` bounded overrun quirk,
      100% EN!=JP localized coverage proof (0 uncovered differing bytes across
      all 8 blobs), and live edit propagation via `--gfx-dir`.
  - G8 (`tier3_negative_controls`, EXACT):
      Strict P9 negative controls: corrupt/oversized OAM record, malformed
      `$7C43` sentence dims, oversized Tier 3 RLE tileset/tilemap, missing or
      tampered trailing partial-tile quirk sidecars (`B3 $7568`, `B6 $701A`,
      `B6 $7D1B`), tampered/colliding EN Bank 5 `$6534-$699B` overrun quirk,
      and malformed command-stream op/length -> ALL raise ValueError loudly.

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
from typing import Any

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
    "bank2_monsters": (25, 324),
    "bank5_avatars": (6, 72),
    "bank6_item_icons": (26, 104),
    "bank6_dungeon_ui_raw": (1, 36),
    "bank5_hud_raw": (1, 1),
}

EXPECTED_TIER2_GROUPS: dict[str, int] = {
    "bank2_font_8x16": 2,
    "bank2_title_logo": 1,
    "bank5_dungeon_themes": 4,
    "bank6_title_hud_font_8x8": 2,
    "bank6_item_font_8x16": 2,
    "bank7_anim_bg_tiles": 10,
}

LOCALIZED_MIXED_BLOBS: tuple[tuple[int, int, int, str], ...] = (
    (3, 0x6C69, 0x6DD0, "bank3_oam_templates_1.bin"),
    (3, 0x6F28, 0x6F4B, "bank3_tilemap_row_9922.bin"),
    (3, 0x6FE5, 0x70D3, "bank3_oam_templates_2.bin"),
    (3, 0x76E9, 0x77E9, "bank3_ui_tiles.bin"),
    (4, 0x41FD, 0x7899, "bank4_screen_gfx.bin"),
    (5, 0x5507, 0x6671, "bank5_screen_gfx.bin"),
    (6, 0x448E, 0x4F12, "bank6_screen_gfx_1.bin"),
    (6, 0x592C, 0x7F83, "bank6_screen_gfx_2.bin"),
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _u16(buf: bytes, gb_addr: int) -> int:
    off = gb_addr - 0x4000
    return buf[off] | (buf[off + 1] << 8)


def _parse_c_array_bytes(c_src: str) -> bytes:
    brace_start = c_src.index("{")
    brace_end = c_src.rindex("}")
    return bytes(int(m.group(1), 16) for m in HEX_BYTE_RE.finditer(c_src[brace_start:brace_end]))


def _run_export_c(lang: str, out_dir: Path, gfx_dir: Path | None = None) -> subprocess.CompletedProcess[str]:
    cmd = [
        sys.executable,
        str(TOOLS_DIR / "export_assets_c.py"),
        "--lang",
        lang,
        "--out",
        str(out_dir),
    ]
    if gfx_dir is not None:
        cmd.extend(["--gfx-dir", str(gfx_dir)])
    return subprocess.run(
        cmd,
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _walk_forbidden_manifest_keys(obj: Any, path: str, forbidden: set[str], hits: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            sub = f"{path}.{k}" if path else str(k)
            if k in forbidden:
                hits.append(sub)
            elif k == "rows" and isinstance(v, list):
                hits.append(f"{sub}(list)")
            _walk_forbidden_manifest_keys(v, sub, forbidden, hits)
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _walk_forbidden_manifest_keys(item, f"{path}[{i}]", forbidden, hits)


def test_g1_tier1_uncompressed_roundtrip(
    rec: th.CheckRecorder, specs: tuple[ga.GfxAssetSpec, ...]
) -> None:
    print("\n=== G1: Tier 1 Uncompressed 2bpp Exact Byte-for-Byte SHA-256 Round-Trip (EN & JP) ===")
    with rec.scenario("tier1_uncompressed_roundtrip", mandatory=True, min_assertions=18):
        t1_specs = [s for s in specs if s.tier == 1]
        rec.exact("Tier 1 manifest asset count == 59 across 5 groups", len(t1_specs), 59)

        for grp, (exp_cnt, exp_tiles) in EXPECTED_TIER1_GROUPS.items():
            grp_specs = [s for s in t1_specs if s.group == grp]
            rec.exact(
                f"Tier 1 group {grp}: count={exp_cnt}, tiles={exp_tiles}",
                (len(grp_specs), sum(s.tile_count for s in grp_specs)),
                (exp_cnt, exp_tiles),
            )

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

                bad_imgs: list[str] = []
                for spec in ga.filter_assets(specs, lang=lang, tier=1):
                    p = out_png_dir / spec.rel_path
                    with Image.open(p) as im:
                        if im.mode != "P" or im.size != spec.image_size:
                            bad_imgs.append(f"{spec.id}:{im.mode}:{im.size}")
                rec.exact(
                    f"Tier 1 PNGs ({lang}): all 59 indexed mode='P' with exact dimensions",
                    bad_imgs,
                    [],
                )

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
                        (
                            was_reenc,
                            consumed == len(dp_rle),
                            len(dp_rle) <= spec.slot_capacity,
                            redec_2bpp,
                        ),
                        (True, True, True, orig_2bpp),
                    )

        rec.repro(
            f"Tier 2 optimal DP achieves documented >=780B net savings across all 21 streams "
            f"({total_orig_rle}B -> {total_dp_rle}B, saved={total_orig_rle - total_dp_rle:+d}B)",
            total_dp_rle < total_orig_rle and (total_orig_rle - total_dp_rle) >= 780,
            True,
        )

        b7 = eac.build_bank_image(7, "en")
        mode_ptrs = [_u16(b7, 0x7CEF + m * 2) for m in range(1, 11)]
        expected_mode_ptrs = [
            0x7D05, 0x7D05, 0x7D47, 0x7D89, 0x7DC7, 0x7E85, 0x7EB6, 0x7EE8, 0x7F1A, 0x7F4C
        ]
        rec.exact(
            "Bank 7 $7CEF anim pointer table (modes 1..10) + $7F8F=$D800 header match manifest",
            (mode_ptrs, _u16(b7, 0x7F8F)),
            (expected_mode_ptrs, 0xD800),
        )

        synth_cases = (
            ("repeat_run", b"\x5A" * 40),
            ("inc_run", bytes((0xF0 + i) & 0xFF for i in range(32))),
            ("plane_mode1_v00", bytes(b for v in range(10, 26) for b in (v, 0x00))),
            ("plane_mode2_00v", bytes(b for v in range(10, 26) for b in (0x00, v))),
            ("plane_mode3_vv", bytes(b for v in range(10, 26) for b in (v, v))),
            ("plane_mode4_FFv", bytes(b for v in range(10, 26) for b in (0xFF, v))),
            ("plane_mode5_vFF", bytes(b for v in range(10, 26) for b in (v, 0xFF))),
            ("plane_mode6_invv", bytes(b for v in range(10, 26) for b in ((~v) & 0xFF, v))),
            (
                "mixed_all_opcodes",
                b"\x00" * 16
                + bytes(range(16))
                + bytes(b for v in (0x12, 0x34, 0x56, 0x78, 0x9A) for b in (v, v))
                + b"\xA5\x5A\x3C",
            ),
        )
        synth_ok = True
        for _label, payload in synth_cases:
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
            all_assets = td_path / "all_assets"
            all_out = td_path / "all_c"
            edit_out = td_path / "edit_c"

            p_base = _run_export_c("en", base_out)
            rec.exact("baseline export_assets_c.py (no --gfx-dir) exits 0", p_base.returncode, 0)

            ga.extract_to_dir("en", t1_pngs, tier=1)
            p_t1 = _run_export_c("en", t1_out, t1_pngs)
            rec.exact("export_assets_c.py --gfx-dir (unmodified Tier 1) exits 0", p_t1.returncode, 0)
            for fname in ("assets_bank2.c", "assets_bank5.c", "assets_bank6.c"):
                rec.equiv(
                    f"unmodified Tier 1 --gfx-dir produces byte-identical {fname}",
                    (t1_out / fname).read_bytes(),
                    (base_out / fname).read_bytes(),
                )

            # Full Tier 1 + Tier 2 + Tier 3 unmodified extract -> 8/8 byte-identical C files!
            ga.extract_to_dir("en", all_assets, tier=None)
            p_all = _run_export_c("en", all_out, all_assets)
            diffs_all = [
                f for f in ALL_GEN_FILES if (all_out / f).read_bytes() != (base_out / f).read_bytes()
            ]
            rec.equiv(
                "unmodified full (Tier 1 + Tier 2 + Tier 3) EN --gfx-dir produces 8/8 byte-identical C files",
                (p_all.returncode, diffs_all),
                (0, []),
            )

            heal_spec = next(s for s in specs if s.id == "b6_item_01_heal")
            font_spec = next(s for s in specs if s.id == "b2_font_8x16_en")
            heal_png = all_assets / heal_spec.rel_path
            font_png = all_assets / font_spec.rel_path

            with Image.open(heal_png) as im:
                orig_heal_px = im.getpixel((0, 0))
                im.putpixel((0, 0), 3 if orig_heal_px != 3 else 0)
                im.save(heal_png, format="PNG")

            with Image.open(font_png) as im:
                orig_font_px = im.getpixel((0, 0))
                im.putpixel((0, 0), 3 if orig_font_px != 3 else 0)
                im.save(font_png, format="PNG")

            p_edit = _run_export_c("en", edit_out, all_assets)
            rec.exact("export_assets_c.py --gfx-dir (mutated Tier 1 + Tier 2) exits 0", p_edit.returncode, 0)

            changed_files = [
                f for f in ALL_GEN_FILES if (edit_out / f).read_bytes() != (base_out / f).read_bytes()
            ]
            rec.exact(
                "mutated Heal + EN font changes ONLY assets_bank2.c and assets_bank6.c",
                changed_files,
                ["assets_bank2.c", "assets_bank6.c"],
            )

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
                edit_b6[heal_off : heal_off + heal_spec.whole_tiles_byte_size],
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

            # JP full (Tier 1 + Tier 2 + Tier 3) unmodified parity + Bank 2 cross-slice font edit
            jp_base_out = td_path / "jp_base_c"
            jp_assets = td_path / "jp_assets"
            jp_unmod_out = td_path / "jp_unmod_c"
            jp_edit_out = td_path / "jp_edit_c"
            p_jp_base = _run_export_c("jp", jp_base_out)
            ga.extract_to_dir("jp", jp_assets, tier=None)
            p_jp_unmod = _run_export_c("jp", jp_unmod_out, jp_assets)
            jp_diffs_unmod = [
                f for f in ALL_GEN_FILES if (jp_unmod_out / f).read_bytes() != (jp_base_out / f).read_bytes()
            ]
            rec.equiv(
                "JP unmodified full (Tier 1 + Tier 2 + Tier 3) --gfx-dir produces 8/8 byte-identical C files",
                (p_jp_base.returncode, p_jp_unmod.returncode, jp_diffs_unmod),
                (0, 0, []),
            )

            jp_font_spec = next(s for s in specs if s.id == "b2_font_8x16_jp")
            jp_font_png = jp_assets / jp_font_spec.rel_path
            with Image.open(jp_font_png) as im:
                orig_jp_px = im.getpixel((0, 0))
                im.putpixel((0, 0), 3 if orig_jp_px != 3 else 0)
                im.save(jp_font_png, format="PNG")

            p_jp_edit = _run_export_c("jp", jp_edit_out, jp_assets)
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

            logo_spec = next(s for s in specs if s.id == "b2_title_logo")
            b2 = eac.build_bank_image(2, "en")
            logo_2bpp, _ = ga.extract_asset_2bpp(logo_spec, b2)
            logo_im = ga.tiles_2bpp_to_png(
                logo_2bpp, logo_spec.tile_count, logo_spec.layout, logo_spec.cols, logo_spec.rows
            )
            logo_im.putpixel((120, 32), 3)
            pad_raised = False
            try:
                ga.png_to_tiles_2bpp(logo_im, logo_spec.tile_count, logo_spec.layout, logo_spec.cols, logo_spec.rows)
            except ValueError:
                pad_raised = True
            rec.exact("negative control: non-blank pixel in unused padding cell raises ValueError", pad_raised, True)

            blaze_spec = next(s for s in specs if s.id == "b6_item_14_blaze")
            b6 = eac.build_bank_image(6, "en")
            blaze_2bpp, _ = ga.extract_asset_2bpp(blaze_spec, b6)
            blaze_im = ga.tiles_2bpp_to_png(
                blaze_2bpp, blaze_spec.tile_count, blaze_spec.layout, blaze_spec.cols, blaze_spec.rows
            )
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

        pngs_in_assets = sorted(
            str(p.relative_to(REPO_ROOT)) for p in (REPO_ROOT / "src" / "assets").rglob("*.png")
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

        manifest_raw = json.loads(ga.MANIFEST_PATH.read_text(encoding="utf-8"))
        forbidden_keys = {
            "pixels",
            "bytes",
            "raw_hex",
            "bitmap",
            "data",
            "rle_hex",
            "trailing_bytes",
            "sprites",
            "grid",
            "ops",
            "decompressed_preview_rows",
        }
        bad_manifest_keys: list[str] = []
        _walk_forbidden_manifest_keys(manifest_raw, "", forbidden_keys, bad_manifest_keys)
        rec.exact(
            "hygiene: tools/gfx_manifest.json recursively contains zero pixel/bitmap/byte payloads",
            bad_manifest_keys,
            [],
        )

        replay_manifest = json.loads(
            (REPO_ROOT / "fixtures" / "replays" / "manifest.json").read_text(encoding="utf-8")
        )
        expected_c_det_sha = replay_manifest["rom_identities"]["c_det_sha256"]
        actual_c_det_sha = _sha256(th.C_DET_ROM_PATH.read_bytes())
        rec.exact(
            "zero default ROM drift: c_src/cave_noire_c_deterministic.gb matches manifest c_det_sha256",
            actual_c_det_sha,
            expected_c_det_sha,
            f"{actual_c_det_sha[:16]}",
        )


def test_g5_tier3_bank3_oam_and_tilemap_roundtrip(
    rec: th.CheckRecorder, specs: tuple[ga.GfxAssetSpec, ...]
) -> None:
    print("\n=== G5 (P9 Group 1): Bank 3 OAM Templates 1/2 & $9922 Tilemap Row (EN & JP) ===")
    with rec.scenario("tier3_bank3_oam_and_tilemap_roundtrip", mandatory=True, min_assertions=10):
        with tempfile.TemporaryDirectory(prefix="cn_gfx_g5_") as td:
            td_path = Path(td)
            for lang in ("en", "jp"):
                ext_dir = td_path / f"ext_{lang}"
                bank_out = td_path / f"banks_{lang}"
                ga.extract_to_dir(lang, ext_dir, tier=3)
                orig_b3 = eac.build_bank_image(3, lang)

                for aid in (
                    f"b3_oam_templates_1_{lang}",
                    f"b3_oam_templates_2_{lang}",
                    f"b3_tilemap_row_9922_{lang}",
                ):
                    spec = next(s for s in specs if s.id == aid)
                    jpath = ext_dir / spec.rel_path
                    doc = json.loads(jpath.read_text(encoding="utf-8"))
                    if spec.encoding == "oam_table":
                        repacked = ga.pack_oam_table(spec, doc)
                    else:
                        repacked = ga.pack_raw_tilemap_table(spec, doc)
                    orig_slice = orig_b3[spec.bank_offset : spec.bank_offset + len(repacked)]
                    rec.equiv(
                        f"Group 1 {aid}: exact byte-for-byte SHA-256 round-trip ({len(repacked)}B)",
                        repacked,
                        orig_slice,
                        f"sha256={_sha256(repacked)[:16]}",
                    )

                packed = ga.pack_from_dir(lang, ext_dir, bank_out)
                rec.equiv(
                    f"Group 1 ({lang}): full Tier 3 pack_from_dir produces byte-identical Bank 3",
                    packed[3][0],
                    orig_b3,
                )

            # Live edit propagation through export_assets_c.py --gfx-dir (EN Bank 3)
            en_dir = td_path / "ext_en"
            base_c = td_path / "base_c"
            edit_c = td_path / "edit_c"
            _run_export_c("en", base_c)

            oam1_spec = next(s for s in specs if s.id == "b3_oam_templates_1_en")
            oam2_spec = next(s for s in specs if s.id == "b3_oam_templates_2_en")
            tm_spec = next(s for s in specs if s.id == "b3_tilemap_row_9922_en")

            # Edit 1: attract_slide0_poem_oam sprite[0] y (+1) and tile (^= 1) -> $6C69, $6C6B
            p1 = en_dir / oam1_spec.rel_path
            d1 = json.loads(p1.read_text(encoding="utf-8"))
            orig_y = d1["records"][0]["sprites"][0]["y"]
            orig_tile = int(d1["records"][0]["sprites"][0]["tile"], 0)
            new_y = (orig_y + 1) & 0xFF
            new_tile = orig_tile ^ 0x01
            d1["records"][0]["sprites"][0]["y"] = new_y
            d1["records"][0]["sprites"][0]["tile"] = f"0x{new_tile:02X}"
            p1.write_text(json.dumps(d1, indent=2) + "\n", encoding="utf-8")

            # Edit 2: shrine_crest_parade_oam last sprite[26] x (+2) -> crosses $70D3/$70D4 slice! ($70F6)
            p2 = en_dir / oam2_spec.rel_path
            d2 = json.loads(p2.read_text(encoding="utf-8"))
            orig_x2 = d2["records"][-1]["sprites"][-1]["x"]
            new_x2 = (orig_x2 + 2) & 0xFF
            d2["records"][-1]["sprites"][-1]["x"] = new_x2
            p2.write_text(json.dumps(d2, indent=2) + "\n", encoding="utf-8")

            # Edit 3: cert_banner_level6[0][0] tile (^= 1) -> $6F38
            p3 = en_dir / tm_spec.rel_path
            d3 = json.loads(p3.read_text(encoding="utf-8"))
            orig_t3 = int(d3["records"][1]["grid"][0][0], 0)
            new_t3 = orig_t3 ^ 0x01
            d3["records"][1]["grid"][0][0] = f"0x{new_t3:02X}"
            p3.write_text(json.dumps(d3, indent=2) + "\n", encoding="utf-8")

            res = _run_export_c("en", edit_c, en_dir)
            changed = [
                f for f in ALL_GEN_FILES if (edit_c / f).read_bytes() != (base_c / f).read_bytes()
            ]
            rec.exact(
                "Group 1 live edit via --gfx-dir changes ONLY assets_bank3.c",
                (res.returncode, changed),
                (0, ["assets_bank3.c"]),
            )
            base_b3 = _parse_c_array_bytes((base_c / "assets_bank3.c").read_text(encoding="utf-8"))
            edit_b3 = _parse_c_array_bytes((edit_c / "assets_bank3.c").read_text(encoding="utf-8"))
            diff_offs = [i for i in range(len(base_b3)) if base_b3[i] != edit_b3[i]]
            exp_offs = sorted([0x6C69 - 0x4000, 0x6C6B - 0x4000, 0x6F38 - 0x4000, 0x70F6 - 0x4000])
            rec.exact(
                "Group 1 live edits land at exact 4 Bank 3 offsets ($6C69, $6C6B, $6F38, $70F6) with exact values",
                (diff_offs, [edit_b3[o] for o in exp_offs]),
                (exp_offs, [new_y, new_tile, new_t3, new_x2]),
            )


def test_g6_tier3_bank6_quest_confirm_roundtrip(
    rec: th.CheckRecorder, specs: tuple[ga.GfxAssetSpec, ...]
) -> None:
    print("\n=== G6 (P9 Group 2): Bank 6 $7C43 Quest Confirm Sentences + Companion $701A Tileset (EN & JP) ===")
    with rec.scenario("tier3_bank6_quest_confirm_roundtrip", mandatory=True, min_assertions=8):
        with tempfile.TemporaryDirectory(prefix="cn_gfx_g6_") as td:
            td_path = Path(td)
            for lang in ("en", "jp"):
                ext_dir = td_path / f"ext_{lang}"
                ga.extract_to_dir(lang, ext_dir, tier=3)
                b6 = eac.build_bank_image(6, lang)

                # 1. Pointer table + 4 sentence records ($7C45-$7D0E, 202B)
                s_spec = next(s for s in specs if s.id == f"b6_quest_confirm_sentences_{lang}")
                s_doc = json.loads((ext_dir / s_spec.rel_path).read_text(encoding="utf-8"))
                repacked_s = ga.pack_quest_confirm_sentences(s_spec, s_doc)
                orig_s = b6[s_spec.bank_offset : s_spec.bank_offset + len(repacked_s)]
                ptrs = [_u16(b6, 0x7C43 + q * 2) for q in (1, 2, 3, 4)]
                rec.equiv(
                    f"Group 2 b6_quest_confirm_sentences_{lang}: 100% SHA-256 exact round-trip (202B, Q1-Q4 ptrs={[hex(p) for p in ptrs]})",
                    (ptrs, repacked_s),
                    ([0x7CD8, 0x7C4D, 0x7C6A, 0x7CA1], orig_s),
                )

                # 2. Companion $701A baked screen tileset (EN: 127t + 15 trailing B; JP: 128t)
                t_spec = next(s for s in specs if s.id == f"b6_quest_confirm_bg_tiles_{lang}")
                orig_whole, orig_trail, orig_clen = ga.extract_asset_2bpp_with_trailing(t_spec, b6)
                sidecar = (
                    ext_dir / t_spec.trailing_sidecar_rel_path
                    if t_spec.trailing_sidecar_rel_path is not None
                    else None
                )
                dp_rle, was_reenc = ga.pack_asset_from_png(
                    t_spec,
                    ext_dir / t_spec.rel_path,
                    bank_img=b6,
                    force_reencode_rle=True,
                    trailing_sidecar_path=sidecar,
                )
                redec, used = ga.decompress_rle(dp_rle, 0)
                assert t_spec.slot_capacity is not None
                rec.equiv(
                    f"Group 2 companion b6_quest_confirm_bg_tiles_{lang} ($701A): "
                    f"DP-RLE lossless ({orig_clen}B -> {len(dp_rle)}B, tiles={t_spec.tile_count}, trailing={len(orig_trail)}B)",
                    (was_reenc, used == len(dp_rle), len(dp_rle) <= t_spec.slot_capacity, redec),
                    (True, True, True, orig_whole + orig_trail),
                )

                if lang == "en":
                    rec.exact(
                        "Group 2 EN $701A preserves exact 15 trailing partial-tile quirk bytes (len=2047B, $97FF=0x8F intact)",
                        (len(orig_whole), len(orig_trail), len(redec)),
                        (127 * 16, 15, 2047),
                    )

            # 3. Live edit propagation via export_assets_c.py --gfx-dir (EN Q1 sentence + EN $701A pixel)
            en_dir = td_path / "ext_en"
            base_c = td_path / "base_c"
            edit_c = td_path / "edit_c"
            _run_export_c("en", base_c)

            s_spec_en = next(s for s in specs if s.id == "b6_quest_confirm_sentences_en")
            t_spec_en = next(s for s in specs if s.id == "b6_quest_confirm_bg_tiles_en")
            s_path = en_dir / s_spec_en.rel_path
            s_doc = json.loads(s_path.read_text(encoding="utf-8"))
            q1_entry = next(q for q in s_doc["quests"] if q["quest_type"] == 1)
            orig_cell = int(q1_entry["grid"][0][0], 0)
            new_cell = orig_cell ^ 0x01
            q1_entry["grid"][0][0] = f"0x{new_cell:02X}"
            s_path.write_text(json.dumps(s_doc, indent=2) + "\n", encoding="utf-8")

            t_png = en_dir / t_spec_en.rel_path
            with Image.open(t_png) as im:
                orig_px = im.getpixel((0, 0))
                im.putpixel((0, 0), 3 if orig_px != 3 else 0)
                im.save(t_png, format="PNG")

            res = _run_export_c("en", edit_c, en_dir)
            changed = [
                f for f in ALL_GEN_FILES if (edit_c / f).read_bytes() != (base_c / f).read_bytes()
            ]
            rec.exact(
                "Group 2 live Q1 sentence + $701A pixel edit changes ONLY assets_bank6.c",
                (res.returncode, changed),
                (0, ["assets_bank6.c"]),
            )

            base_b6 = _parse_c_array_bytes((base_c / "assets_bank6.c").read_text(encoding="utf-8"))
            edit_b6 = _parse_c_array_bytes((edit_c / "assets_bank6.c").read_text(encoding="utf-8"))
            # Check exact Q1 sentence byte ($7CD8 + 3 = $7CDB)
            q1_cell_off = 0x7CDB - 0x4000
            t_off = t_spec_en.bank_offset
            assert t_spec_en.slot_capacity is not None
            unexpected_diffs = [
                i
                for i in range(len(base_b6))
                if base_b6[i] != edit_b6[i]
                and i != q1_cell_off
                and not (t_off <= i < t_off + t_spec_en.slot_capacity)
            ]
            rec.exact(
                "Group 2 emitted assets_bank6.c edits strictly confined to Q1 $7CDB and $701A slot",
                (unexpected_diffs, edit_b6[q1_cell_off]),
                ([], new_cell),
            )

            # Decompress emitted $701A and prove edited pixel AND 15 trailing bytes survived intact!
            dec_emitted, _ = ga.decompress_rle(edit_b6, t_off)
            orig_whole_en, orig_trail_en, _ = ga.extract_asset_2bpp_with_trailing(t_spec_en, base_b6)
            emitted_img = ga.tiles_2bpp_to_png(
                dec_emitted[: 127 * 16], t_spec_en.tile_count, t_spec_en.layout, t_spec_en.cols, t_spec_en.rows
            )
            rec.equiv(
                "Group 2 emitted $701A decompresses to 2047B with edited pixel AND exact 15 trailing bytes intact",
                (len(dec_emitted), dec_emitted[127 * 16 :], emitted_img.tobytes()),
                (2047, orig_trail_en, Image.open(t_png).tobytes()),
            )


def test_g7_tier3_screen_streams_tilemaps_and_quirks(
    rec: th.CheckRecorder, specs: tuple[ga.GfxAssetSpec, ...]
) -> None:
    print("\n=== G7 (P9 Group 3): Banks 3/4/5/6 Cmd Streams, Screen RLE Tilesets/Tilemaps & Quirk Bounds ===")
    with rec.scenario("tier3_screen_streams_tilemaps_and_quirks", mandatory=True, min_assertions=18):
        t3_specs = [s for s in specs if s.tier == 3]
        cmd_specs = [s for s in t3_specs if s.encoding == "cmd_stream_table"]
        tset_specs = [s for s in t3_specs if s.encoding == "konami_rle_2bpp"]
        tmap_specs = [s for s in t3_specs if s.encoding == "konami_rle_tilemap"]
        quirk_specs = [s for s in t3_specs if s.encoding == "bounded_quirk_rle"]

        rec.exact(
            "Tier 3 manifest counts: 145 total (4 cmd tables [62 streams], 92 RLE tilesets, 40 RLE tilemaps, 1 quirk, 6 B3 OAM/TM, 2 B6 $7C43)",
            (
                len(t3_specs),
                len(cmd_specs),
                sum(len(s.cmd_streams) for s in cmd_specs),
                len(tset_specs),
                len(tmap_specs),
                len(quirk_specs),
            ),
            (145, 4, 62, 92, 40, 1),
        )

        # Full verify_all() covers all 132 Tier 3 RLE streams + 12 exact tables + 1 quirk for EN & JP
        summary = ga.verify_all(verbose=False)
        t3_rle_rows = summary["tier3_rle"]
        tot_orig = sum(r["orig_rle"] for r in t3_rle_rows)
        tot_dp = sum(r["dp_rle"] for r in t3_rle_rows)
        all_fit = all(r["dp_rle"] <= r["slot_capacity"] for r in t3_rle_rows)
        rec.repro(
            f"All 132 Tier 3 RLE streams (92 tilesets + 40 tilemaps) pass optimal-DP round-trip "
            f"<= slot_capacity ({tot_orig}B -> {tot_dp}B, saved={tot_orig - tot_dp:+d}B)",
            (len(t3_rle_rows), all_fit, (tot_orig - tot_dp) >= 2700),
            (132, True, True),
        )

        # Explicit check of all 4 headline quirks + all 9 non-16-byte-aligned streams
        non_aligned = sorted(
            (s.id, s.bank, hex(s.addr), s.tile_count, s.trailing_bytes_count)
            for s in tset_specs
            if s.trailing_bytes_count > 0
        )
        rec.exact(
            "All 9 non-16-byte-aligned RLE tilesets explicitly tracked with trailing_bytes_count (incl. B3 $7568=12, B6 $701A=15, B6 $7D1B=15)",
            len(non_aligned),
            9,
            str([(x[0], x[4]) for x in non_aligned]),
        )
        for aid, exp_tiles, exp_trail in (
            ("b3_shrine_ui_tiles_en", 52, 12),
            ("b6_quest_confirm_bg_tiles_en", 127, 15),
            ("b6_game_over_bg_tiles_en", 54, 15),
        ):
            sp = next(s for s in tset_specs if s.id == aid)
            b_img = eac.build_bank_image(sp.bank, "en")
            w_raw, t_raw, _cl = ga.extract_asset_2bpp_with_trailing(sp, b_img)
            rec.exact(
                f"Quirk tileset {aid}: {exp_tiles} whole tiles + {exp_trail} trailing bytes preserved",
                (len(w_raw) // 16, len(t_raw)),
                (exp_tiles, exp_trail),
            )

        # Explicit EN Bank 5 $6534-$699B overrun quirk vs JP clean $6534-$6672
        b5_en = eac.build_bank_image(5, "en")
        b5_jp = eac.build_bank_image(5, "jp")
        q_spec = next(s for s in quirk_specs if s.id == "b5_pause_tilemap_en_overrun_quirk")
        q_doc = ga.extract_bounded_quirk_rle(q_spec, b5_en)
        jp_pause_spec = next(s for s in tmap_specs if s.id == "b5_pause_menu_bg_tilemap_jp")
        _jp_doc, jp_dec, jp_clen = ga.extract_rle_tilemap(jp_pause_spec, b5_jp)
        rec.exact(
            "Bank 5 $6534 Pause tilemap: EN bounded overrun (1126B->1722B ending $699B) vs JP clean (317B->576B ending $6672)",
            (q_doc["overrun_rle_len"], q_doc["overrun_end_addr"], q_doc["decompressed_size"], jp_clen, len(jp_dec)),
            (1126, "0x699B", 1722, 317, 576),
        )

        # Bank 6 $42BE/$4331 Konami Boot Logo shared-tail VRAM equivalence proof
        b6_en = eac.build_bank_image(6, "en")
        k1_spec = next(s for s in tset_specs if s.id == "b6_konami_logo_part1")
        k2_spec = next(s for s in tset_specs if s.id == "b6_konami_logo_part2")
        # Simulate original CMD $42B3: op1($42BE->$9400), op1($4331->$94E0)
        orig_vram = bytearray(0x400)
        d_42be, _ = ga.decompress_rle(b6_en, 0x42BE - 0x4000)
        d_4331, _ = ga.decompress_rle(b6_en, 0x4331 - 0x4000)
        orig_vram[0 : len(d_42be)] = d_42be
        orig_vram[0xE0 : 0xE0 + len(d_4331)] = d_4331

        # Re-encode both part1 and part2 via optimal DP and re-run CMD $42B3
        w1, _, _ = ga.extract_asset_2bpp_with_trailing(k1_spec, b6_en)
        w2, _, _ = ga.extract_asset_2bpp_with_trailing(k2_spec, b6_en)
        enc1 = ga.compress_rle_optimal(w1, max_size=k1_spec.slot_capacity)
        enc2 = ga.compress_rle_optimal(w2, max_size=k2_spec.slot_capacity)
        re_vram = bytearray(0x400)
        rd1, _ = ga.decompress_rle(enc1, 0)
        rd2, _ = ga.decompress_rle(enc2, 0)
        re_vram[0 : len(rd1)] = rd1
        re_vram[0xE0 : 0xE0 + len(rd2)] = rd2
        rec.equiv(
            "Bank 6 $42BE/$4331 Konami Logo shared-tail DP re-encode yields bit-identical VRAM $9400-$972F",
            bytes(re_vram),
            bytes(orig_vram),
        )

        # 100% EN!=JP localized byte coverage proof across ALL 8 localized blobs in Banks 3/4/5/6!
        for bank, lo, hi, fname in LOCALIZED_MIXED_BLOBS:
            b_en = eac.build_bank_image(bank, "en")
            b_jp = eac.build_bank_image(bank, "jp")
            cov = bytearray(0x4000)
            for sp in specs:
                if sp.bank != bank:
                    continue
                if sp.encoding == "cmd_stream_table":
                    for cs in sp.cmd_streams:
                        cov[cs.addr - 0x4000 : cs.addr - 0x4000 + cs.byte_size] = b"\x01" * cs.byte_size
                elif sp.encoding in ("oam_table", "raw_tilemap_table", "quest_confirm_sentences"):
                    assert sp.byte_size is not None
                    cov[sp.bank_offset : sp.bank_offset + sp.byte_size] = b"\x01" * sp.byte_size
                elif sp.encoding == "raw_2bpp":
                    cov[sp.bank_offset : sp.bank_offset + sp.whole_tiles_byte_size] = b"\x01" * sp.whole_tiles_byte_size
                elif sp.encoding == "konami_rle_2bpp":
                    assert sp.slot_capacity is not None
                    cov[sp.bank_offset : sp.bank_offset + sp.slot_capacity] = b"\x01" * sp.slot_capacity
                elif sp.encoding == "konami_rle_tilemap":
                    assert sp.slot_capacity is not None
                    cov[sp.bank_offset : sp.bank_offset + 2 + sp.slot_capacity] = b"\x01" * (2 + sp.slot_capacity)
                elif sp.encoding == "bounded_quirk_rle":
                    assert sp.local_slice_bytes is not None
                    cov[sp.bank_offset : sp.bank_offset + sp.local_slice_bytes] = b"\x01" * sp.local_slice_bytes
            uncov = [
                a for a in range(lo, hi + 1) if b_en[a - 0x4000] != b_jp[a - 0x4000] and cov[a - 0x4000] == 0
            ]
            rec.exact(
                f"100% localized EN!=JP coverage of B{bank} {fname} (${lo:04X}-${hi:04X}): 0 uncovered diff bytes",
                len(uncov),
                0,
            )

        # Live edit propagation via export_assets_c.py --gfx-dir:
        # (a) EN Bank 3 $7568 (mod16=12), EN Bank 6 $7D1B (mod16=15), Bank 4 Guild tilemap, Bank 4 cmd stream
        # (b) JP Bank 5 $6534 clean Pause tilemap
        with tempfile.TemporaryDirectory(prefix="cn_gfx_g7_") as td:
            td_path = Path(td)
            en_dir = td_path / "en_dir"
            en_base = td_path / "en_base"
            en_edit = td_path / "en_edit"
            ga.extract_to_dir("en", en_dir, tier=3)
            _run_export_c("en", en_base)

            b3_ui = next(s for s in tset_specs if s.id == "b3_shrine_ui_tiles_en")
            b6_go = next(s for s in tset_specs if s.id == "b6_game_over_bg_tiles_en")
            b4_tm = next(s for s in tmap_specs if s.id == "b4_guild_bg_tilemap")
            b4_cmd = next(s for s in cmd_specs if s.id == "b4_cmd_streams")

            for sp in (b3_ui, b6_go):
                p = en_dir / sp.rel_path
                with Image.open(p) as im:
                    im.putpixel((0, 0), 3 if im.getpixel((0, 0)) != 3 else 0)
                    im.save(p, format="PNG")

            tm_path = en_dir / b4_tm.rel_path
            tm_doc = json.loads(tm_path.read_text(encoding="utf-8"))
            orig_tm_val = int(tm_doc["rows"][0][0], 0)
            new_tm_val = orig_tm_val ^ 0x01
            tm_doc["rows"][0][0] = f"0x{new_tm_val:02X}"
            tm_path.write_text(json.dumps(tm_doc, indent=2) + "\n", encoding="utf-8")

            cmd_path = en_dir / b4_cmd.rel_path
            cmd_doc = json.loads(cmd_path.read_text(encoding="utf-8"))
            # Edit unused alt stream cmd_4006_qc_sky_bg_alt tile_idx +1 (2B change at $4009)
            orig_tidx = cmd_doc["streams"][1]["ops"][0]["tile_idx"]
            new_tidx = orig_tidx + 1
            cmd_doc["streams"][1]["ops"][0]["tile_idx"] = new_tidx
            cmd_doc["streams"][1]["ops"][0]["vram_dst"] = f"0x{(((new_tidx << 4) + 0x7800) & 0xFFFF):04X}"
            cmd_path.write_text(json.dumps(cmd_doc, indent=2) + "\n", encoding="utf-8")

            res_en = _run_export_c("en", en_edit, en_dir)
            changed_en = [
                f for f in ALL_GEN_FILES if (en_edit / f).read_bytes() != (en_base / f).read_bytes()
            ]
            rec.exact(
                "Group 3 EN live edits (B3 $7568, B4 tilemap+cmd, B6 $7D1B) change ONLY banks 3, 4, 6",
                (res_en.returncode, changed_en),
                (0, ["assets_bank3.c", "assets_bank4.c", "assets_bank6.c"]),
            )

            # Verify trailing partial-tile quirk bytes survived intact in emitted Bank 3 $7568 and Bank 6 $7D1B
            eb3 = _parse_c_array_bytes((en_edit / "assets_bank3.c").read_text(encoding="utf-8"))
            eb4 = _parse_c_array_bytes((en_edit / "assets_bank4.c").read_text(encoding="utf-8"))
            eb6 = _parse_c_array_bytes((en_edit / "assets_bank6.c").read_text(encoding="utf-8"))
            bb3 = _parse_c_array_bytes((en_base / "assets_bank3.c").read_text(encoding="utf-8"))
            bb6 = _parse_c_array_bytes((en_base / "assets_bank6.c").read_text(encoding="utf-8"))

            dec_b3, _ = ga.decompress_rle(eb3, b3_ui.bank_offset)
            _, orig_b3_trail, _ = ga.extract_asset_2bpp_with_trailing(b3_ui, bb3)
            dec_b6, _ = ga.decompress_rle(eb6, b6_go.bank_offset)
            _, orig_b6_trail, _ = ga.extract_asset_2bpp_with_trailing(b6_go, bb6)
            dec_b4_tm, _ = ga.decompress_rle(eb4, b4_tm.bank_offset + 2)
            emitted_cmd_tidx = eb4[0x4009 - 0x4000] | (eb4[0x400A - 0x4000] << 8)
            rec.equiv(
                "Group 3 emitted C arrays preserve B3 $7568 12B & B6 $7D1B 15B trailing bytes + exact B4 tilemap & cmd edit",
                (
                    len(dec_b3),
                    dec_b3[52 * 16 :],
                    len(dec_b6),
                    dec_b6[54 * 16 :],
                    dec_b4_tm[0],
                    emitted_cmd_tidx,
                ),
                (844, orig_b3_trail, 879, orig_b6_trail, new_tm_val, orig_tidx + 1),
            )

            # JP clean Bank 5 $6534 live tilemap edit
            jp_dir = td_path / "jp_dir"
            jp_base = td_path / "jp_base"
            jp_edit = td_path / "jp_edit"
            ga.extract_to_dir("jp", jp_dir, tier=3)
            _run_export_c("jp", jp_base)
            jp_tm_path = jp_dir / jp_pause_spec.rel_path
            jp_tm_doc = json.loads(jp_tm_path.read_text(encoding="utf-8"))
            orig_jtm = int(jp_tm_doc["rows"][0][0], 0)
            new_jtm = orig_jtm ^ 0x01
            jp_tm_doc["rows"][0][0] = f"0x{new_jtm:02X}"
            jp_tm_path.write_text(json.dumps(jp_tm_doc, indent=2) + "\n", encoding="utf-8")
            res_jp = _run_export_c("jp", jp_edit, jp_dir)
            eb5_jp = _parse_c_array_bytes((jp_edit / "assets_bank5.c").read_text(encoding="utf-8"))
            dec_jp_tm, _ = ga.decompress_rle(eb5_jp, jp_pause_spec.bank_offset + 2)
            rec.equiv(
                "Group 3 JP clean Bank 5 $6534 Pause tilemap live edit propagates cleanly into assets_bank5.c",
                (res_jp.returncode, len(dec_jp_tm), dec_jp_tm[0]),
                (0, 576, new_jtm),
            )


def test_g8_tier3_negative_controls(
    rec: th.CheckRecorder, specs: tuple[ga.GfxAssetSpec, ...]
) -> None:
    print("\n=== G8 (P9 Negative Controls): OAM, $7C43, Screen RLE Overflow, Trailing Quirk & EN $6534 Guards ===")
    with rec.scenario("tier3_negative_controls", mandatory=True, min_assertions=14):
        with tempfile.TemporaryDirectory(prefix="cn_gfx_g8_") as td:
            td_path = Path(td)
            en_dir = td_path / "en_dir"
            ga.extract_to_dir("en", en_dir, tier=3)

            # 1a. Oversized Bank 3 OAM record -> ValueError
            oam1_spec = next(s for s in specs if s.id == "b3_oam_templates_1_en")
            oam_doc = json.loads((en_dir / oam1_spec.rel_path).read_text(encoding="utf-8"))
            oam_doc["records"][0]["sprites"].append({"y": 0, "x": 0, "tile": "0x00", "attr": "0x00"})
            raised_oam_ovf = False
            try:
                ga.pack_oam_table(oam1_spec, oam_doc)
            except ValueError:
                raised_oam_ovf = True
            rec.exact("P9 NC1a: oversized Bank 3 OAM record raises ValueError", raised_oam_ovf, True)

            # 1b. Out-of-range OAM coordinate (y=256) -> ValueError
            oam_doc_bad = json.loads((en_dir / oam1_spec.rel_path).read_text(encoding="utf-8"))
            oam_doc_bad["records"][0]["sprites"][0]["y"] = 256
            raised_oam_oob = False
            try:
                ga.pack_oam_table(oam1_spec, oam_doc_bad)
            except ValueError:
                raised_oam_oob = True
            rec.exact("P9 NC1b: out-of-range Bank 3 OAM coordinate (y=256) raises ValueError", raised_oam_oob, True)

            # 2a. Malformed Bank 6 $7C43 sentence cols != 13 -> ValueError
            qc_spec = next(s for s in specs if s.id == "b6_quest_confirm_sentences_en")
            qc_doc_cols = json.loads((en_dir / qc_spec.rel_path).read_text(encoding="utf-8"))
            qc_doc_cols["quests"][0]["grid"][0].pop()  # 12 cols instead of 13
            raised_qc_cols = False
            try:
                ga.pack_quest_confirm_sentences(qc_spec, qc_doc_cols)
            except ValueError:
                raised_qc_cols = True
            rec.exact("P9 NC2a: malformed $7C43 sentence row width (12 != 13) raises ValueError", raised_qc_cols, True)

            # 2b. Oversized Bank 6 $7C43 sentence (extra row in Q2) -> ValueError
            qc_doc_rows = json.loads((en_dir / qc_spec.rel_path).read_text(encoding="utf-8"))
            q2 = next(q for q in qc_doc_rows["quests"] if q["quest_type"] == 2)
            q2["rows"] = 3
            q2["grid"].append(["0x00"] * 13)
            raised_qc_rows = False
            try:
                ga.pack_quest_confirm_sentences(qc_spec, qc_doc_rows)
            except ValueError:
                raised_qc_rows = True
            rec.exact("P9 NC2b: oversized $7C43 sentence block (extra row) raises ValueError", raised_qc_rows, True)

            # 2c. Mismatched quest_order in Bank 6 $7C43 sentence JSON -> ValueError
            qc_doc_ord = json.loads((en_dir / qc_spec.rel_path).read_text(encoding="utf-8"))
            qc_doc_ord["quest_order"] = [1, 2, 3, 4]  # manifest physical order is [2, 3, 4, 1]
            raised_qc_ord = False
            try:
                ga.pack_quest_confirm_sentences(qc_spec, qc_doc_ord)
            except ValueError:
                raised_qc_ord = True
            rec.exact("P9 NC2c: mismatched $7C43 quest_order raises ValueError", raised_qc_ord, True)

            # 3. Oversized Tier 3 RLE screen tileset exceeding slot_capacity -> ValueError
            tset_spec = next(s for s in specs if s.id == "b3_ending_crest_tiles")
            incomp_t = bytes((i * 73 + (i // 16) * 41 + 7) & 0xFF for i in range(tset_spec.whole_tiles_byte_size))
            incomp_t_png = td_path / "ovf_tset.png"
            ga.tiles_2bpp_to_png(
                incomp_t, tset_spec.tile_count, tset_spec.layout, tset_spec.cols, tset_spec.rows
            ).save(incomp_t_png, format="PNG")
            raised_tset_ovf = False
            try:
                ga.pack_asset_from_png(tset_spec, incomp_t_png)
            except ValueError:
                raised_tset_ovf = True
            rec.exact(
                "P9 NC3: oversized incompressible Tier 3 RLE screen tileset (b3_ending_crest_tiles, 61B slot) raises ValueError",
                raised_tset_ovf,
                True,
            )

            # 4. Oversized Tier 3 RLE screen tilemap exceeding slot_capacity -> ValueError
            tmap_spec = next(s for s in specs if s.id == "b6_konami_logo_tilemap")
            tmap_doc = json.loads((en_dir / tmap_spec.rel_path).read_text(encoding="utf-8"))
            incomp_m = [f"0x{(i * 53 + 17) & 0xFF:02X}" for i in range(tmap_spec.decompressed_size or 0)]
            tmap_doc["rows"] = [incomp_m[i : i + 32] for i in range(0, len(incomp_m), 32)]
            raised_tmap_ovf = False
            try:
                ga.pack_rle_tilemap(tmap_spec, tmap_doc)
            except ValueError:
                raised_tmap_ovf = True
            rec.exact(
                "P9 NC4: oversized incompressible Tier 3 RLE screen tilemap (b6_konami_logo_tilemap, 41B slot) raises ValueError",
                raised_tmap_ovf,
                True,
            )

            # 5a. Missing trailing partial-tile quirk sidecar (B6 $701A) -> ValueError
            q701a = next(s for s in specs if s.id == "b6_quest_confirm_bg_tiles_en")
            raised_missing_sc = False
            try:
                ga.pack_asset_from_png(q701a, en_dir / q701a.rel_path, trailing_sidecar_path=td_path / "missing.json")
            except ValueError:
                raised_missing_sc = True
            rec.exact(
                "P9 NC5a: missing trailing partial-tile sidecar for non-16B-aligned B6 $701A raises ValueError",
                raised_missing_sc,
                True,
            )

            # 5b. Tampered trailing byte count on ALL 3 headline mod16!=0 streams (B3 $7568, B6 $701A, B6 $7D1B) -> ValueError
            tamper_all_raised = True
            for aid in ("b3_shrine_ui_tiles_en", "b6_quest_confirm_bg_tiles_en", "b6_game_over_bg_tiles_en"):
                sp = next(s for s in specs if s.id == aid)
                assert sp.trailing_sidecar_rel_path is not None
                sc_doc = json.loads((en_dir / sp.trailing_sidecar_rel_path).read_text(encoding="utf-8"))
                sc_doc["trailing_bytes"].pop()  # 11!=12 or 14!=15
                bad_sc = td_path / f"bad_{aid}.trailing.json"
                bad_sc.write_text(json.dumps(sc_doc), encoding="utf-8")
                try:
                    ga.pack_asset_from_png(sp, en_dir / sp.rel_path, trailing_sidecar_path=bad_sc)
                    tamper_all_raised = False
                except ValueError:
                    pass
            rec.exact(
                "P9 NC5b: tampered trailing partial-tile byte count on B3 $7568, B6 $701A, B6 $7D1B ALL raise ValueError",
                tamper_all_raised,
                True,
            )

            # 6a. Tampered EN Bank 5 $6534-$699B bounded overrun quirk length -> ValueError
            b5_en = eac.build_bank_image(5, "en")
            q6534 = next(s for s in specs if s.id == "b5_pause_tilemap_en_overrun_quirk")
            q6534_doc = json.loads((en_dir / q6534.rel_path).read_text(encoding="utf-8"))
            q6534_doc["overrun_rle_len"] = 317  # attempt to truncate to JP size
            raised_q6534_trunc = False
            try:
                ga.validate_bounded_quirk_rle(q6534, q6534_doc, b5_en)
            except ValueError:
                raised_q6534_trunc = True
            rec.exact(
                "P9 NC6a: truncating EN Bank 5 $6534 overrun quirk length (1126 -> 317) raises ValueError",
                raised_q6534_trunc,
                True,
            )

            # 6b. Live overlap collision: editing B5 $667E (Item Loadout) in EN while EN $6534 quirk guard is active -> ValueError
            coll_dir = td_path / "coll_b5_en"
            ga.extract_to_dir("en", coll_dir, tier=3)
            loadout_spec = next(s for s in specs if s.id == "b5_item_loadout_bg_tiles")
            lp = coll_dir / loadout_spec.rel_path
            with Image.open(lp) as im:
                im.putpixel((0, 0), 3 if im.getpixel((0, 0)) != 3 else 0)
                im.save(lp, format="PNG")
            raised_q6534_coll = False
            try:
                ga.apply_gfx_dir_overrides(5, b5_en, "en", coll_dir)
            except ValueError as exc:
                raised_q6534_coll = "6534" in str(exc) or "overrun" in str(exc)
            rec.exact(
                "P9 NC6b: mutating overlapping EN Bank 5 $667E collides with $6534-$699B overrun guard and raises ValueError",
                raised_q6534_coll,
                True,
            )

            # 6c. Partial EN --gfx-dir (NO quirk JSON file!) with ONLY mutated B5 $667E -> STILL raises ValueError,
            #     while a partial EN --gfx-dir with ONLY non-overlapping B5 $407C (theme0) passes cleanly!
            partial_coll_dir = td_path / "partial_coll_b5_en"
            p_lp = partial_coll_dir / loadout_spec.rel_path
            p_lp.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(en_dir / loadout_spec.rel_path) as im:
                im.putpixel((0, 0), 3 if im.getpixel((0, 0)) != 3 else 0)
                im.save(p_lp, format="PNG")
            raised_partial_coll = False
            try:
                ga.apply_gfx_dir_overrides(5, b5_en, "en", partial_coll_dir)
            except ValueError as exc:
                raised_partial_coll = "6534" in str(exc) or "overrun" in str(exc)

            partial_safe_dir = td_path / "partial_safe_b5_en"
            theme0_spec = next(s for s in specs if s.id == "b5_theme0_monster")
            t0_raw, _ = ga.extract_asset_2bpp(theme0_spec, b5_en)
            t0_im = ga.tiles_2bpp_to_png(t0_raw, theme0_spec.tile_count, theme0_spec.layout, theme0_spec.cols, theme0_spec.rows)
            t0_im.putpixel((0, 0), 3 if t0_im.getpixel((0, 0)) != 3 else 0)
            p_t0 = partial_safe_dir / theme0_spec.rel_path
            p_t0.parent.mkdir(parents=True, exist_ok=True)
            t0_im.save(p_t0, format="PNG")
            _safe_bank, safe_ids = ga.apply_gfx_dir_overrides(5, b5_en, "en", partial_safe_dir)
            rec.exact(
                "P9 NC6c: partial EN --gfx-dir (no quirk JSON) rejects colliding B5 $667E while allowing non-overlapping B5 $407C",
                (raised_partial_coll, safe_ids),
                (True, ["b5_theme0_monster"]),
            )

            # 7a. Malformed command-stream op / wrong serialized length -> ValueError
            b4_cmd = next(s for s in specs if s.id == "b4_cmd_streams")
            bad_cmd = json.loads((en_dir / b4_cmd.rel_path).read_text(encoding="utf-8"))
            bad_cmd["streams"][0]["ops"].insert(
                0, {"op": 1, "src_addr": "0x4099", "tile_idx": 384}
            )
            raised_cmd_bad = False
            try:
                ga.pack_cmd_stream_table(b4_cmd, bad_cmd)
            except ValueError:
                raised_cmd_bad = True
            rec.exact(
                "P9 NC7a: malformed/oversized Bank 4 command stream raises ValueError",
                raised_cmd_bad,
                True,
            )

            # 7b. Mismatched derived vram_dst vs tile_idx in command stream -> ValueError
            bad_cmd_vram = json.loads((en_dir / b4_cmd.rel_path).read_text(encoding="utf-8"))
            bad_cmd_vram["streams"][0]["ops"][0]["vram_dst"] = "0x8000"  # tile_idx 384 derives 0x9000
            raised_cmd_vram = False
            try:
                ga.pack_cmd_stream_table(b4_cmd, bad_cmd_vram)
            except ValueError:
                raised_cmd_vram = True
            rec.exact(
                "P9 NC7b: mismatched derived vram_dst vs tile_idx in Bank 4 command stream raises ValueError",
                raised_cmd_vram,
                True,
            )


def main() -> int:
    rec = th.CheckRecorder("gfx_assets_roundtrip")
    specs = ga.load_manifest()
    test_g1_tier1_uncompressed_roundtrip(rec, specs)
    test_g2_tier2_rle_dp_roundtrip(rec, specs)
    test_g3_export_assets_c_gfx_dir_e2e(rec, specs)
    test_g4_negative_controls_and_hygiene(rec, specs)
    test_g5_tier3_bank3_oam_and_tilemap_roundtrip(rec, specs)
    test_g6_tier3_bank6_quest_confirm_roundtrip(rec, specs)
    test_g7_tier3_screen_streams_tilemaps_and_quirks(rec, specs)
    test_g8_tier3_negative_controls(rec, specs)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
