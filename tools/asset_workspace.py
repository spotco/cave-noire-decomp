#!/usr/bin/env python3
"""Unified Full Art / Text / Sound Asset Workspace & Full ROM Rebuilder.

Provides a single frictionless workflow to:
  1. Extract a complete editable copy of ALL Cave Noire assets into a gitignored
     workspace (`scratch/extracted_assets/` by default):
       - `gfx/`   : All 225 Tier 1–3 DMG PNGs, tilemaps, OAM tables & cmd streams
       - `text/`  : Editable UTF-8 JSON name/menu/title tables + `charmaps.json`
       - `audio/` : Bank 2 1-bit PCM voice `.wav` + Bank 7 Konami sound tables & catalog
       - `manifest.json` : Unified index & SHA-256 baseline checksums
  2. Rebuild a full Game Boy ROM (C port and/or custom ASM ROM) incorporating
     ALL modified and unmodified extracted assets without touching tracked
     `src/assets/` or corrupting the bit-identical `src/game.gb` reference.

Usage:
    # 1. Extract complete art + text + sound workspace
    python tools/asset_workspace.py --extract --lang en --out scratch/extracted_assets

    # 2. Edit any PNG / JSON / WAV inside scratch/extracted_assets/, then rebuild full C ROM:
    python tools/asset_workspace.py --build --assets scratch/extracted_assets --out-rom scratch/custom_c.gb

    # 3. Rebuild with CAVE_NOIRE_ENHANCED enabled:
    python tools/asset_workspace.py --build --assets scratch/extracted_assets --enhanced --out-rom scratch/custom_enhanced.gb

    # 4. Also rebuild a custom ASM ROM from the same extracted assets (staged in temp dir):
    python tools/asset_workspace.py --build --assets scratch/extracted_assets --target asm --out-rom scratch/custom_asm.gb

    # 5. Run end-to-end self-test (extract -> unmodified rebuild == identical -> edit art+text+audio -> rebuild verified):
    python tools/asset_workspace.py --self-test
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
C_SRC_DIR = REPO_ROOT / "c_src"
SRC_DIR = REPO_ROOT / "src"
DEFAULT_WORKSPACE = REPO_ROOT / "scratch" / "extracted_assets"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
import audio_assets as aa  # noqa: E402
import export_assets_c as eac  # noqa: E402
import gfx_assets as ga  # noqa: E402
import text_assets as ta  # noqa: E402


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def extract_full_workspace(out_dir: Path, *, lang: str = "en") -> dict[str, Any]:
    """Extract a complete editable copy of art, text, and audio assets to `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    gfx_dir = out_dir / "gfx"
    text_dir = out_dir / "text"
    audio_dir = out_dir / "audio"

    # 1. Graphics (Tiers 1, 2, 3)
    gfx_idx = ga.extract_to_dir(lang, gfx_dir, tier=None)

    # 2. Text tables (copy tracked src/assets/text/ so user can edit freely without dirtying git)
    if text_dir.exists():
        shutil.rmtree(text_dir)
    shutil.copytree(ta.TEXT_ASSETS_DIR, text_dir)

    # 3. Audio (Bank 2 PCM WAV + Bank 7 Konami sound tables & catalog)
    audio_idx = aa.extract_audio_to_dir(audio_dir, lang=lang)

    manifest = {
        "schema_version": 1,
        "lang": lang,
        "gfx": {
            "dir": "gfx",
            "asset_count": gfx_idx["asset_count"],
            "index": "gfx/index.json",
        },
        "text": {
            "dir": "text",
            "charmaps": "text/charmaps.json",
            "tables": [
                "text/common/title_hud_strings.json",
                f"text/{lang}/default_names.json",
                f"text/{lang}/monster_names.json",
                f"text/{lang}/item_names.json",
                f"text/{lang}/config_menu_oam.json",
            ],
        },
        "audio": {
            "dir": "audio",
            "index": "audio/index.json",
            "bank2_pcm_sha256": audio_idx["bank2_pcm"]["sha256"],
            "bank7_audio_sha256": audio_idx["bank7_audio"]["sha256"],
        },
        "rebuild_examples": {
            "c_rom": f"python tools/asset_workspace.py --build --assets {out_dir} --out-rom scratch/cave_noire_custom_c.gb",
            "c_rom_enhanced": f"python tools/asset_workspace.py --build --assets {out_dir} --enhanced --out-rom scratch/cave_noire_custom_enhanced.gb",
            "asm_rom": f"python tools/asset_workspace.py --build --assets {out_dir} --target asm --out-rom scratch/cave_noire_custom_asm.gb",
            "make_in_c_src": f"cd c_src && make ASSET_DIR=../scratch/extracted_assets",
        },
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return manifest


def _run_checked(cmd: list[str], *, cwd: Path, label: str) -> str:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"{label} failed (rc={proc.returncode}):\n{proc.stdout}")
    return proc.stdout


def build_c_rom_from_workspace(
    assets_dir: Path,
    *,
    lang: str = "en",
    out_rom: Path | None = None,
    enhanced: bool = False,
) -> Path:
    """Rebuild the full GBDK-2020 C ROM using all modified & unmodified assets in `assets_dir`."""
    gfx_dir = assets_dir / "gfx"
    text_dir = assets_dir / "text"
    audio_dir = assets_dir / "audio"
    for d, name in ((gfx_dir, "gfx"), (text_dir, "text"), (audio_dir, "audio")):
        if not d.is_dir():
            raise FileNotFoundError(f"Workspace missing '{name}/' directory: {d}")

    # Export C asset banks into an isolated staging dir if writing to a custom out_rom,
    # OR build cleanly through c_src/Makefile with ASSET_DIR.
    if out_rom is None:
        target = "enhanced" if enhanced else "all"
        out_rom = C_SRC_DIR / ("cave_noire_c_enhanced.gb" if enhanced else "cave_noire_c.gb")
        _run_checked(
            [
                "make",
                "-B",
                "assets",
                target,
                f"LANG={lang}",
                f"ASSET_DIR={assets_dir.resolve()}",
            ],
            cwd=C_SRC_DIR,
            label="c_src make with ASSET_DIR",
        )
        return out_rom

    # Non-destructive build into a temporary gen/build directory so we NEVER clobber
    # c_src/gen/ or default c_src/cave_noire_c.gb!
    out_rom = out_rom.resolve()
    out_rom.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cn_build_c_") as td:
        td_path = Path(td)
        gen_dir = td_path / "gen"
        build_dir = td_path / "build"
        gen_dir.mkdir(parents=True, exist_ok=True)
        build_dir.mkdir(parents=True, exist_ok=True)

        # 1. Export all 7 asset banks from the extracted workspace
        _run_checked(
            [
                sys.executable,
                str(TOOLS_DIR / "export_assets_c.py"),
                "--lang",
                lang,
                "--out",
                str(gen_dir),
                "--source",
                "text",
                "--text-dir",
                str(text_dir.resolve()),
                "--gfx-dir",
                str(gfx_dir.resolve()),
                "--audio-dir",
                str(audio_dir.resolve()),
            ],
            cwd=REPO_ROOT,
            label="export_assets_c",
        )

        # 2. Reuse prebuilt non-asset .o files from c_src/build[_enhanced] when available
        #    so asset-only rebuilds only compile assets_bank1..7.c + link (~3s instead of ~90s!).
        src_build = C_SRC_DIR / ("build_enhanced" if enhanced else "build")
        if src_build.is_dir():
            for obj in src_build.glob("*.o"):
                if not obj.name.startswith("assets_bank"):
                    dst = build_dir / obj.name
                    shutil.copy2(obj, dst)
                    # Mark copied non-asset .o newer than freshly exported gen/assets_en.h
                    # (whose extern declarations are invariant) so make only compiles assets_bank*.c!
                    os.utime(dst, None)

        # 3. Invoke make -j4 with overridden GEN/BUILD/TARGET so default c_src artifacts stay untouched
        target_name = str(out_rom)
        make_target = "enhanced" if enhanced else "all"
        extra = [f"GEN={gen_dir.as_posix()}"]
        if enhanced:
            extra.extend([f"BUILD_ENH={build_dir.as_posix()}", f"ENH_TARGET={out_rom.as_posix()}"])
        else:
            extra.extend([f"BUILD={build_dir.as_posix()}", f"TARGET={out_rom.as_posix()}"])
        extra.append(f"EXTRA_CFLAGS=-I{td_path.as_posix()}")
        _run_checked(
            ["make", "-j4", make_target, *extra],
            cwd=C_SRC_DIR,
            label=f"make {make_target} -> {target_name}",
        )
    return out_rom


def build_asm_rom_from_workspace(
    assets_dir: Path,
    *,
    lang: str = "en",
    out_rom: Path,
) -> Path:
    """Rebuild a full RGBDS ASM ROM in a temp staging directory using all extracted assets.
    Never modifies tracked `src/assets/` or `src/game.gb`.
    """
    gfx_dir = assets_dir / "gfx"
    text_dir = assets_dir / "text"
    audio_dir = assets_dir / "audio"

    charmaps = ta.load_charmaps(text_dir / "charmaps.json")
    loc_overrides = ta.compile_lang_tables(lang, charmaps, text_dir=text_dir)
    title_hud_prefix = ta.compile_common_title_hud(charmaps, text_dir=text_dir)

    out_rom = out_rom.resolve()
    out_rom.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="cn_build_asm_") as td:
        stage_src = Path(td) / "src"
        shutil.copytree(SRC_DIR, stage_src, ignore=shutil.ignore_patterns("*.o", "*.gb", "*.sym", "*.map"))

        # Patch Bank 1 localized text tables
        for fname in ("bank1_default_names.bin", "bank1_sprite_text_oam.bin"):
            if fname in loc_overrides:
                (stage_src / "assets" / lang / fname).write_bytes(loc_overrides[fname])

        # Patch Banks 2-6 data slices from assembled patched 16 KB banks
        for bank in (2, 3, 4, 5, 6):
            img = eac.build_bank_image(
                bank, lang, loc_overrides=loc_overrides, title_hud_prefix=title_hud_prefix
            )
            img, _ = ga.apply_gfx_dir_overrides(bank, img, lang, gfx_dir)
            img, _ = aa.apply_audio_dir_overrides(bank, img, audio_dir)
            for lo, hi, kind, fname in eac.BANK_LAYOUTS[bank]:
                if kind == "zero" or fname is None:
                    continue
                sub = "common" if kind == "common" else lang
                chunk = img[lo - 0x4000 : hi - 0x4000 + 1]
                (stage_src / "assets" / sub / fname).write_bytes(chunk)

        # Patch Bank 7 audio+anim data directly in stage bank_007.asm?
        # Bank 7 is disassembled inline in bank_007.asm, so we patch the assembled ROM bytes $1CEE6..$1FFFF
        # after rgbasm/rgblink and re-run rgbfix!
        b7_img = eac.build_bank_image(7, lang)
        b7_img, _ = ga.apply_gfx_dir_overrides(7, b7_img, lang, gfx_dir)
        b7_img, _ = aa.apply_audio_dir_overrides(7, b7_img, audio_dir)

        rgbasm_cmd = ["rgbasm", "-o", "game_custom.o", "game.asm"]
        if lang == "jp":
            rgbasm_cmd.insert(1, "-D")
            rgbasm_cmd.insert(2, "LANG_JP")
        _run_checked(rgbasm_cmd, cwd=stage_src, label="rgbasm")
        _run_checked(["rgblink", "-o", str(out_rom), "game_custom.o"], cwd=stage_src, label="rgblink")

        # Apply Bank 7 $4CE6-$7FFF overrides (audio + anim tiles) and fix checksums
        rom_bytes = bytearray(out_rom.read_bytes())
        b7_data_off = 7 * 0x4000 + (0x4CE6 - 0x4000)
        rom_bytes[b7_data_off : 8 * 0x4000] = b7_img[0x4CE6 - 0x4000 :]
        out_rom.write_bytes(bytes(rom_bytes))
        _run_checked(["rgbfix", "-v", "-p", "255", str(out_rom)], cwd=stage_src, label="rgbfix")

    return out_rom


def run_self_test() -> int:
    """End-to-end test: extract -> unmodified rebuild -> edit art + text + audio -> rebuild & verify."""
    from PIL import Image

    with tempfile.TemporaryDirectory(prefix="cn_workspace_test_") as td:
        td_path = Path(td)
        ws_dir = td_path / "extracted"
        manifest = extract_full_workspace(ws_dir, lang="en")
        print(
            f"[1/4] Extracted full workspace: {manifest['gfx']['asset_count']} gfx assets, "
            f"{len(manifest['text']['tables'])} text tables, Bank 2 PCM + Bank 7 audio"
        )

        # Unmodified C ROM rebuild
        rom_unmod = td_path / "unmod_c.gb"
        build_c_rom_from_workspace(ws_dir, lang="en", out_rom=rom_unmod)
        default_c_rom = C_SRC_DIR / "cave_noire_c.gb"
        if default_c_rom.is_file():
            sha_unmod = _sha256_file(rom_unmod)
            sha_def = _sha256_file(default_c_rom)
            if sha_unmod != sha_def:
                raise AssertionError(
                    f"Unmodified workspace rebuild SHA {sha_unmod} != default {sha_def}"
                )
            print(f"[2/4] Unmodified workspace -> C ROM 100% byte-identical ({sha_unmod[:12]})")
        else:
            print(f"[2/4] Unmodified workspace -> C ROM built ({rom_unmod.stat().st_size} B)")

        # Mutate 1 PNG (item_01_heal), 1 text table (item_names.json), 1 PCM WAV, 1 Bank 7 waveform
        png_path = ws_dir / "gfx" / "tier1" / "bank6_item_icons" / "item_01_heal.png"
        with Image.open(png_path) as im:
            im = im.copy()
            px = im.getpixel((0, 0))
            im.putpixel((0, 0), 3 if px != 3 else 0)
            im.save(png_path)

        item_txt_path = ws_dir / "text" / "en" / "item_names.json"
        idoc = json.loads(item_txt_path.read_text(encoding="utf-8"))
        assert idoc["entries"][1]["text"] == "Heal"
        idoc["entries"][1]["text"] = "Heel"
        item_txt_path.write_text(json.dumps(idoc, indent=2), encoding="utf-8")

        wav_path = ws_dir / "audio" / "bank2_pcm_voice.wav"
        samples, rate = aa._read_mono_u8_wav(wav_path)
        mut_s = bytearray(samples)
        mut_s[0:8] = bytes([0xE0, 0x20, 0xE0, 0x20, 0xE0, 0x20, 0xE0, 0x20])
        aa._write_mono_u8_wav(wav_path, bytes(mut_s), rate)

        wpath = ws_dir / "audio" / "bank7_waveforms.json"
        wdoc = json.loads(wpath.read_text(encoding="utf-8"))
        wdoc["patterns"][0]["nibbles"][0] = (wdoc["patterns"][0]["nibbles"][0] + 1) & 0xF
        wpath.write_text(json.dumps(wdoc, indent=2), encoding="utf-8")

        rom_mod = td_path / "mod_c.gb"
        build_c_rom_from_workspace(ws_dir, lang="en", out_rom=rom_mod)
        b_unmod = rom_unmod.read_bytes()
        b_mod = rom_mod.read_bytes()
        assert len(b_unmod) == len(b_mod)
        diff_banks = set()
        for off in range(len(b_unmod)):
            if b_unmod[off] != b_mod[off]:
                diff_banks.add(off // 0x4000)
        # Expect diffs in Bank 2 (PCM), Bank 6 (item icon PNG + item name text), Bank 7 (waveform)
        # plus possibly Bank 0 header checksum ($014E-$014F). Banks 3, 4, 5 MUST remain 100% untouched!
        for expected_bank in (2, 6, 7):
            assert expected_bank in diff_banks, f"Expected edit in Bank {expected_bank}, got diff_banks={diff_banks}"
        for untouched_bank in (3, 4, 5):
            assert untouched_bank not in diff_banks, f"Untouched Bank {untouched_bank} unexpectedly changed!"
        print(
            f"[3/4] Modified PNG + text + PCM WAV + Bank 7 wave -> C ROM rebuilt cleanly; "
            f"changed banks={sorted(diff_banks)}, untouched Banks 3/4/5 bit-identical!"
        )

        # Also test ASM ROM rebuild from modified workspace
        rom_asm = td_path / "mod_asm.gb"
        build_asm_rom_from_workspace(ws_dir, lang="en", out_rom=rom_asm)
        b_orig_asm = (SRC_DIR / "game.gb").read_bytes()
        b_mod_asm = rom_asm.read_bytes()
        assert len(b_mod_asm) == len(b_orig_asm)
        asm_diff_banks = {off // 0x4000 for off in range(len(b_orig_asm)) if b_orig_asm[off] != b_mod_asm[off]}
        for expected_bank in (2, 6, 7):
            assert expected_bank in asm_diff_banks, f"ASM rebuild missing Bank {expected_bank} diff"
        print(f"[4/4] Modified workspace -> custom ASM ROM rebuilt cleanly (diff banks={sorted(asm_diff_banks)})!")

    print("PASS: Full art + text + sound asset workspace extract & rebuild verified!")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract/rebuild full Cave Noire art, text & sound workspace.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--extract", action="store_true", help="Extract complete art + text + sound copy.")
    group.add_argument("--build", action="store_true", help="Rebuild full ROM from extracted assets.")
    group.add_argument("--self-test", action="store_true", help="Run full E2E extract/edit/rebuild test.")
    parser.add_argument("--lang", choices=("en", "jp"), default="en")
    parser.add_argument("--out", type=Path, default=DEFAULT_WORKSPACE, help="Extraction output directory.")
    parser.add_argument("--assets", type=Path, default=DEFAULT_WORKSPACE, help="Extracted asset workspace for --build.")
    parser.add_argument("--target", choices=("c", "asm", "both"), default="c")
    parser.add_argument("--enhanced", action="store_true", help="Enable -DCAVE_NOIRE_ENHANCED=1 on C build.")
    parser.add_argument("--out-rom", type=Path, default=None, help="Output .gb path (optional for --target c).")
    args = parser.parse_args()

    if args.self_test:
        return run_self_test()

    if args.extract:
        manifest = extract_full_workspace(args.out, lang=args.lang)
        print(
            f"Extracted complete {args.lang.upper()} asset workspace to {args.out}\n"
            f"  - gfx/   : {manifest['gfx']['asset_count']} art/tilemap/OAM/cmd assets\n"
            f"  - text/  : charmaps.json + {len(manifest['text']['tables'])} editable text JSONs\n"
            f"  - audio/ : bank2_pcm_voice.wav + Bank 7 sound tables & 114-slot catalog"
        )
        return 0

    if args.build:
        if args.target in ("c", "both"):
            rom_c = build_c_rom_from_workspace(
                args.assets,
                lang=args.lang,
                out_rom=args.out_rom if args.target == "c" else (args.out_rom or REPO_ROOT / "scratch" / "custom_c.gb"),
                enhanced=args.enhanced,
            )
            print(f"Built C ROM -> {rom_c} ({rom_c.stat().st_size} B, sha256={_sha256_file(rom_c)[:16]})")
        if args.target in ("asm", "both"):
            out_asm = (
                args.out_rom
                if args.target == "asm" and args.out_rom is not None
                else REPO_ROOT / "scratch" / "custom_asm.gb"
            )
            rom_asm = build_asm_rom_from_workspace(args.assets, lang=args.lang, out_rom=out_asm)
            print(f"Built ASM ROM -> {rom_asm} ({rom_asm.stat().st_size} B, sha256={_sha256_file(rom_asm)[:16]})")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
