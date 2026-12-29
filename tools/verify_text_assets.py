#!/usr/bin/env python3
"""Mandatory round-trip & negative-control verification suite for Step 4.1
humanized text assets and deterministic charmap tooling (`tools/text_assets.py`).

Scenarios:
  - T1 (`text_tables_binary_parity`, EQUIV + EXACT):
      Exact byte-for-byte & SHA-256 parity of all 9 humanized JSON tables
      (EN x4, JP x4, common title/HUD x1) against `src/assets/{en,jp,common}/*.bin`,
      plus CLI `--verify` and `--build-bin` smoke verification.
  - T2 (`lossless_codec_roundtrip`, REPRO + EXACT):
      Idempotent lossless `bin -> decode -> encode == bin` round-trip across
      EN, JP, and common tables, explicitly verifying Bank 6 EN H=$3C/P=$3D,
      [SWORD]/[SHIELD] tokens, pad-byte distinction ($3A vs $3F vs $00),
      Charmap A JP ワ($26)/ヲ($27) before ラ..ロ($28..$2C) ordering, and JP
      2-byte ゛/゜ voiced kana.
  - T3 (`c_asset_export_parity`, EQUIV):
      Temp-dir `export_assets_c.py --source text` vs `--source bin` parity
      proving ALL 8 generated files (`assets_bank1.c`..`assets_bank7.c` +
      `assets_en.h`) are byte-identical for BOTH `--lang en` and `--lang jp`.
  - T4 (`negative_controls_and_rom_identity`, EXACT):
      1. Unmappable characters raise ValueError.
      2. Over-length fixed strings (>8 encoded bytes) raise ValueError.
      3. Single-character edit `"Heal"` -> `"Heel"` mutates ONLY byte offset 2
         of item 1 (`$4F1B + 2 = $4F1D`: `0x18 -> 0x1C`) and fails byte parity.
      4. End-to-end exporter consumption proof: copy `src/assets/text/` to a
         temp `--text-dir`, mutate `"Heal"` -> `"Heel"`, run `export_assets_c.py`,
         and verify `assets_bank6.c` changes ONLY at `asset_bank6_data[0x0F1D]`
         (`0x18 -> 0x1C`) while `--verify-against-bin` fails nonzero.
      5. Invalid OAM charmap token in `config_menu_oam.json` raises ValueError.
      6. On-disk `c_src/gen/assets_bank1..7.c` + `assets_en.h` match fresh
         `export_assets_c.py --source text` output byte-for-byte (freshness).
      7. `c_src/cave_noire_c_deterministic.gb` matches `fixtures/replays/manifest.json`
         `c_det_sha256`, and `c_src/cave_noire_c.gb` (plus `cave_noire_c_autoplay.gb`
         if present) embed the exact compiled EN Bank 2 title/HUD strings, Bank 3
         monster names, and Bank 6 item names in their respective ROM banks.

Usage:
    python tools/verify_text_assets.py
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))
import test_harness as th  # noqa: E402
import text_assets as ta  # noqa: E402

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


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse_c_array_bytes(c_src: str) -> bytes:
    """Extract raw byte values from a generated single-array `assets_bankN.c` file."""
    brace_start = c_src.index("{")
    brace_end = c_src.rindex("}")
    return bytes(int(m.group(1), 16) for m in HEX_BYTE_RE.finditer(c_src[brace_start:brace_end]))


def test_t1_binary_parity(rec: th.CheckRecorder, charmaps: dict[str, ta.Charmap]) -> None:
    print("\n=== T1: Humanized Text Tables Exact Binary & SHA-256 Parity (9/9 Tables) ===")
    with rec.scenario("text_tables_binary_parity", mandatory=True, min_assertions=21):
        specs = ta.get_table_specs("all")
        rec.exact("registered humanized table count == 9 (EN x4, JP x4, common x1)", len(specs), 9)

        for spec in specs:
            doc = json.loads(spec.json_path.read_text(encoding="utf-8"))
            compiled = ta.compile_table_doc(doc, charmaps)
            ref = spec.read_reference_bytes()
            rec.equiv(
                f"{spec.lang}/{spec.key} compiled bytes match {spec.target_filename}",
                compiled,
                ref,
                f"len={len(compiled)}B",
            )
            rec.exact(
                f"{spec.lang}/{spec.key} SHA-256 exact match",
                _sha256(compiled),
                _sha256(ref),
                f"{_sha256(compiled)[:16]}",
            )

        # CLI --verify exits 0
        proc = subprocess.run(
            [sys.executable, str(TOOLS_DIR / "text_assets.py"), "--verify"],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        rec.exact(
            "CLI text_assets.py --verify exits 0",
            proc.returncode,
            0,
            proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else "",
        )

        # CLI --build-bin emits exact deterministic binaries into temp dir for EN and JP
        with tempfile.TemporaryDirectory(prefix="cn_text_bin_") as td:
            for lang in ("en", "jp"):
                out_dir = Path(td) / lang
                bproc = subprocess.run(
                    [sys.executable, str(TOOLS_DIR / "text_assets.py"), "--build-bin", "--lang", lang, "--out", str(out_dir)],
                    cwd=str(REPO_ROOT),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                all_match = bproc.returncode == 0
                if all_match:
                    for spec in ta.get_table_specs(lang):
                        emitted = (out_dir / spec.target_filename).read_bytes()
                        if emitted != spec.read_reference_bytes():
                            all_match = False
                            break
                    hud_ref = ta.get_table_specs("common")[0].read_reference_bytes()
                    if (out_dir / "bank2_title_hud_strings.bin").read_bytes() != hud_ref:
                        all_match = False
                rec.exact(f"CLI --build-bin --lang {lang} matches all reference binaries", all_match, True)


def test_t2_lossless_roundtrip(rec: th.CheckRecorder, charmaps: dict[str, ta.Charmap]) -> None:
    print("\n=== T2: Lossless Codec Round-Trip & Charmap Edge Cases ===")
    with rec.scenario("lossless_codec_roundtrip", mandatory=True, min_assertions=20):
        # Full bin -> decode -> encode == bin across all 9 tables
        for spec in ta.get_table_specs("all"):
            doc = json.loads(spec.json_path.read_text(encoding="utf-8"))
            ref = spec.read_reference_bytes()
            decoded_doc = ta.decode_table_bytes(doc, ref, charmaps)
            reencoded = ta.compile_table_doc(decoded_doc, charmaps)
            rec.repro(
                f"{spec.lang}/{spec.key} lossless bin->decode->encode == bin",
                reencoded,
                ref,
            )

        # Explicit charmap quirk & edge-case checks
        ca_en = charmaps["charmap_a_en"]
        ca_jp = charmaps["charmap_a_jp"]
        cb_en = charmaps["charmap_b_en"]
        cb_jp = charmaps["charmap_b_jp"]
        cc = charmaps["charmap_c_common"]

        rec.exact(
            "Bank 6 EN H=$3C / P=$3D quirk on 'HP Boost'",
            list(cb_en.encode_fixed("HP Boost", 8)),
            [0x3C, 0x3D, 0x3F, 0x01, 0x26, 0x26, 0x2A, 0x2B],
        )
        rec.exact(
            "Bank 6 EN 'Heal' starts with H=$3C and pads with $3F",
            list(cb_en.encode_fixed("Heal", 8)),
            [0x3C, 0x1C, 0x18, 0x23, 0x3F, 0x3F, 0x3F, 0x3F],
        )
        rec.exact(
            "Bank 6 EN [SWORD]=$34 token on '[SWORD]Thunder'",
            list(cb_en.encode_fixed("[SWORD]Thunder", 8)),
            [0x34, 0x11, 0x1F, 0x2C, 0x25, 0x1B, 0x1C, 0x29],
        )
        rec.exact(
            "Bank 6 EN [SHIELD]=$35 token on '[SHIELD]Legend'",
            list(cb_en.encode_fixed("[SHIELD]Legend", 8)),
            [0x35, 0x0A, 0x1C, 0x1E, 0x1C, 0x25, 0x1B, 0x3F],
        )
        rec.exact(
            "Distinct pad bytes: Charmap A=$3A, Charmap B=$3F, Charmap C=$00",
            (ca_en.pad_byte, cb_en.pad_byte, cc.pad_byte),
            (0x3A, 0x3F, 0x00),
        )
        rec.exact(
            "Charmap A EN empty fixed slot pads with 8 x $3A",
            ca_en.encode_fixed("", 8),
            b"\x3A" * 8,
        )
        rec.exact(
            "Charmap B EN empty fixed slot pads with 8 x $3F",
            cb_en.encode_fixed("", 8),
            b"\x3F" * 8,
        )
        rec.exact(
            "Charmap A JP places ワ($26)/ヲ($27) before ラ..ロ($28..$2C)",
            (
                ca_jp.token_to_code["ワ"],
                ca_jp.token_to_code["ヲ"],
                [ca_jp.token_to_code[ch] for ch in "ラリルレロ"],
            ),
            (0x26, 0x27, [0x28, 0x29, 0x2A, 0x2B, 0x2C]),
        )
        rec.exact(
            "Charmap A JP 2-byte voiced/semi-voiced kana ('サイクロフ゜ス ', 'シ゛ケ゛シ゛ケ゛')",
            (ca_jp.encode_fixed("サイクロフ゜ス ", 8).hex(), ca_jp.encode_fixed("シ゛ケ゛シ゛ケ゛", 8).hex()),
            ("0a01072c1b380c3a", "0b3708370b370837"),
        )
        rec.exact(
            "Charmap B JP 2-byte voiced kana ('コ゛ールト゛', 'と゛くけし') and OAM '゛' tile",
            (cb_jp.encode_fixed("コ゛ールト゛", 8).hex(), cb_jp.encode_oam_tile("゛")),
            ("0a37391016373f3f", 0xEE),
        )
        rec.exact(
            "Charmap pad_token & glyph_count metadata validated across all 5 charmaps",
            all(cm.code_to_token[cm.pad_byte] == cm.pad_token and cm.glyph_count > 0 for cm in charmaps.values()),
            True,
        )


def test_t3_c_export_parity(rec: th.CheckRecorder) -> None:
    print("\n=== T3: Temp-Dir export_assets_c.py Full 8-File Parity (--source text vs --source bin, EN & JP) ===")
    with rec.scenario("c_asset_export_parity", mandatory=True, min_assertions=18):
        with tempfile.TemporaryDirectory(prefix="cn_export_parity_") as td:
            for lang in ("en", "jp"):
                dir_text = Path(td) / f"{lang}_text"
                dir_bin = Path(td) / f"{lang}_bin"
                p_text = subprocess.run(
                    [
                        sys.executable,
                        str(TOOLS_DIR / "export_assets_c.py"),
                        "--lang",
                        lang,
                        "--out",
                        str(dir_text),
                        "--source",
                        "text",
                        "--verify-against-bin",
                    ],
                    cwd=str(REPO_ROOT),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                p_bin = subprocess.run(
                    [
                        sys.executable,
                        str(TOOLS_DIR / "export_assets_c.py"),
                        "--lang",
                        lang,
                        "--out",
                        str(dir_bin),
                        "--source",
                        "bin",
                    ],
                    cwd=str(REPO_ROOT),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                rec.exact(
                    f"export_assets_c.py ({lang}) succeeds for both --source text and --source bin",
                    (p_text.returncode, p_bin.returncode),
                    (0, 0),
                    f"text_rc={p_text.returncode}, bin_rc={p_bin.returncode}",
                )
                for fname in ALL_GEN_FILES:
                    b_text = (dir_text / fname).read_bytes()
                    b_bin = (dir_bin / fname).read_bytes()
                    rec.equiv(
                        f"export_assets_c.py --lang {lang}: {fname} byte-identical (text vs bin)",
                        b_text,
                        b_bin,
                        f"{len(b_text)}B sha256={_sha256(b_text)[:12]}",
                    )


def test_t4_negative_controls_and_rom_identity(
    rec: th.CheckRecorder, charmaps: dict[str, ta.Charmap]
) -> None:
    print("\n=== T4: Negative Controls, Exporter Consumption Proof, Freshness & ROM Identity ===")
    with rec.scenario("negative_controls_and_rom_identity", mandatory=True, min_assertions=15):
        ca_en = charmaps["charmap_a_en"]
        ca_jp = charmaps["charmap_a_jp"]
        cb_en = charmaps["charmap_b_en"]
        cc = charmaps["charmap_c_common"]

        # 1. Unmappable characters raise ValueError
        for label, fn in (
            ("Charmap A EN rejects '@'", lambda: ca_en.encode("Hero@")),
            ("Charmap A JP rejects precomposed 'ガ'", lambda: ca_jp.encode("ガス")),
            ("Charmap C rejects '~'", lambda: cc.encode("PUSH~START")),
        ):
            raised = False
            try:
                fn()
            except ValueError:
                raised = True
            rec.exact(f"negative control: {label} raises ValueError", raised, True)

        # 2. Over-length strings (>8 encoded bytes) raise ValueError
        for label, fn in (
            ("Charmap A EN rejects 9-byte 'Skeletons'", lambda: ca_en.encode_fixed("Skeletons", 8)),
            ("Charmap B EN rejects 9-byte '[SWORD]Thunders'", lambda: cb_en.encode_fixed("[SWORD]Thunders", 8)),
        ):
            raised = False
            try:
                fn()
            except ValueError:
                raised = True
            rec.exact(f"negative control: {label} raises ValueError", raised, True)

        # 3. Single-character edit "Heal" -> "Heel" mutates ONLY item 1 offset 2 ($4F1B + 2 = $4F1D: 0x18 -> 0x1C)
        item_doc = json.loads((ta.TEXT_ASSETS_DIR / "en" / "item_names.json").read_text(encoding="utf-8"))
        orig_bin = (ta.ASSETS_DIR / "en" / "bank6_item_names.bin").read_bytes()
        mut_doc = copy.deepcopy(item_doc)
        assert mut_doc["entries"][1]["text"] == "Heal"
        mut_doc["entries"][1]["text"] = "Heel"
        mut_bin = ta.compile_table_doc(mut_doc, charmaps)
        diffs = [(i, orig_bin[i], mut_bin[i]) for i in range(len(orig_bin)) if orig_bin[i] != mut_bin[i]]
        rec.exact(
            "negative control: 'Heal'->'Heel' mutates ONLY byte 10 (item 1 off +2, $4F1D: 0x18->0x1C)",
            diffs,
            [(10, 0x18, 0x1C)],
        )
        rec.exact(
            "negative control: mutated item_names fails parity against bank6_item_names.bin",
            mut_bin != orig_bin,
            True,
        )

        # 4. End-to-end exporter consumption proof via temp --text-dir mutation
        with tempfile.TemporaryDirectory(prefix="cn_text_mut_") as td:
            tmp_text = Path(td) / "text"
            shutil.copytree(ta.TEXT_ASSETS_DIR, tmp_text)
            mut_item_path = tmp_text / "en" / "item_names.json"
            mut_item_path.write_text(json.dumps(mut_doc, indent=2) + "\n", encoding="utf-8")

            out_mut = Path(td) / "out_mut"
            out_verify = Path(td) / "out_verify"
            out_fresh = Path(td) / "out_fresh"

            p_mut = subprocess.run(
                [
                    sys.executable,
                    str(TOOLS_DIR / "export_assets_c.py"),
                    "--lang",
                    "en",
                    "--source",
                    "text",
                    "--text-dir",
                    str(tmp_text),
                    "--out",
                    str(out_mut),
                ],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            p_fresh = subprocess.run(
                [
                    sys.executable,
                    str(TOOLS_DIR / "export_assets_c.py"),
                    "--lang",
                    "en",
                    "--source",
                    "text",
                    "--out",
                    str(out_fresh),
                ],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            p_ver_fail = subprocess.run(
                [
                    sys.executable,
                    str(TOOLS_DIR / "export_assets_c.py"),
                    "--lang",
                    "en",
                    "--source",
                    "text",
                    "--text-dir",
                    str(tmp_text),
                    "--verify-against-bin",
                    "--out",
                    str(out_verify),
                ],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )

            base_b6 = _parse_c_array_bytes((out_fresh / "assets_bank6.c").read_text(encoding="utf-8"))
            mut_b6 = _parse_c_array_bytes((out_mut / "assets_bank6.c").read_text(encoding="utf-8"))
            b6_diffs = [(i, base_b6[i], mut_b6[i]) for i in range(len(base_b6)) if base_b6[i] != mut_b6[i]]
            expected_b6_off = (0x4F13 - 0x4000) + 10  # 0x0F1D

            rec.exact(
                "end-to-end exporter: --text-dir 'Heal'->'Heel' mutates ONLY assets_bank6.c[0x0F1D] (0x18->0x1C)",
                (p_mut.returncode, b6_diffs),
                (0, [(expected_b6_off, 0x18, 0x1C)]),
            )
            rec.exact(
                "end-to-end exporter: mutated --text-dir with --verify-against-bin fails nonzero",
                p_ver_fail.returncode != 0,
                True,
                f"rc={p_ver_fail.returncode}",
            )

            # 5. On-disk c_src/gen/ freshness check (all 8 generated files match fresh --source text export)
            gen_dir = REPO_ROOT / "c_src" / "gen"
            stale_files = [
                fname
                for fname in ALL_GEN_FILES
                if not (gen_dir / fname).is_file()
                or (gen_dir / fname).read_bytes() != (out_fresh / fname).read_bytes()
            ]
            rec.exact(
                "on-disk c_src/gen/ (8/8 files) matches fresh export_assets_c.py --source text",
                (p_fresh.returncode, stale_files),
                (0, []),
            )

        # 6. Invalid OAM charmap token in config_menu_oam.json raises ValueError
        oam_doc = json.loads((ta.TEXT_ASSETS_DIR / "en" / "config_menu_oam.json").read_text(encoding="utf-8"))
        bad_oam = copy.deepcopy(oam_doc)
        bad_oam["entries"][0]["char"] = "@"
        oam_raised = False
        try:
            ta.compile_table_doc(bad_oam, charmaps)
        except ValueError:
            oam_raised = True
        rec.exact(
            "negative control: invalid OAM charmap token '@' in config_menu_oam.json raises ValueError",
            oam_raised,
            True,
        )

        # 6b. Charmap.from_dict rejects mismatched pad_token and too-small glyph_count
        raw_cm_doc = json.loads(ta.CHARMAPS_PATH.read_text(encoding="utf-8"))
        bad_pad_spec = copy.deepcopy(raw_cm_doc["charmaps"]["charmap_a_en"])
        bad_pad_spec["pad_token"] = "_"
        pad_raised = False
        try:
            ta.Charmap.from_dict("bad_pad", bad_pad_spec)
        except ValueError:
            pad_raised = True
        rec.exact("negative control: Charmap.from_dict rejects mismatched pad_token", pad_raised, True)

        bad_gc_spec = copy.deepcopy(raw_cm_doc["charmaps"]["charmap_a_en"])
        bad_gc_spec["glyph_count"] = 5
        gc_raised = False
        try:
            ta.Charmap.from_dict("bad_gc", bad_gc_spec)
        except ValueError:
            gc_raised = True
        rec.exact("negative control: Charmap.from_dict rejects undersized glyph_count", gc_raised, True)

        # 7. ROM identity & compiled-table embedding checks across deterministic, release, and optional autoplay ROMs
        manifest = json.loads((REPO_ROOT / "fixtures" / "replays" / "manifest.json").read_text(encoding="utf-8"))
        expected_c_det_sha = manifest["rom_identities"]["c_det_sha256"]
        actual_c_det_sha = _sha256(th.C_DET_ROM_PATH.read_bytes())
        rec.exact(
            "c_src/cave_noire_c_deterministic.gb matches manifest.json c_det_sha256",
            actual_c_det_sha,
            expected_c_det_sha,
            f"{actual_c_det_sha[:16]}",
        )

        en_compiled = ta.compile_lang_tables("en", charmaps)
        title_hud_compiled = ta.compile_common_title_hud(charmaps)
        bank_checks = (
            ("Bank 2 title/HUD ($4000-$4026)", 2, title_hud_compiled),
            ("Bank 3 monster_names ($6AF5-$6BC4)", 3, en_compiled["bank3_monster_names.bin"]),
            ("Bank 6 item_names ($4F13-$5012)", 6, en_compiled["bank6_item_names.bin"]),
        )

        rom_targets = [("c_src/cave_noire_c.gb", th.C_ROM_PATH)]
        autoplay_rom = REPO_ROOT / "c_src" / "cave_noire_c_autoplay.gb"
        if autoplay_rom.is_file():
            rom_targets.append(("c_src/cave_noire_c_autoplay.gb", autoplay_rom))

        for rom_label, rom_path in rom_targets:
            rom_bytes = rom_path.read_bytes()
            missing = []
            for tbl_label, bank_no, expected_bytes in bank_checks:
                bank_slice = rom_bytes[bank_no * 0x4000 : (bank_no + 1) * 0x4000]
                if expected_bytes not in bank_slice:
                    missing.append(tbl_label)
            rec.exact(
                f"{rom_label} embeds exact compiled EN Bank 2/3/6 text tables",
                missing,
                [],
                f"sha256={_sha256(rom_bytes)[:16]}",
            )


def main() -> int:
    rec = th.CheckRecorder("text_assets_roundtrip")
    charmaps = ta.load_charmaps()
    test_t1_binary_parity(rec, charmaps)
    test_t2_lossless_roundtrip(rec, charmaps)
    test_t3_c_export_parity(rec)
    test_t4_negative_controls_and_rom_identity(rec, charmaps)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
