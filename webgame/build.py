#!/usr/bin/env python3
"""Build Cave Noire Enhanced WebAssembly port into webgame/dist/ (gitignored).

1. Compiles the real portable C99 Cave Noire Enhanced engine + built-in AI
   (`c_src/*.c` + `webgame/wasm_entry.c`) into `webgame/dist/cave_noire.wasm`
   using `clang --target=wasm32`.
2. Extracts authentic DMG pixel art (4 dungeon theme tilesets of 42 metatiles
   each, all 26 monster sprites, Pentaro & Hinako hero sprites, all 31 item
   icons + chest, Title/Guild/Map/Pause screens, Bank 2/3 tables, EN strings,
   and Bank 2 victory PCM audio) directly from the repo's asset pipeline into
   `webgame/dist/assets/`.

Usage:
    python webgame/build.py
    python webgame/build.py --assets scratch/extracted_assets
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

WEBGAME_DIR = Path(__file__).resolve().parent
REPO_ROOT = WEBGAME_DIR.parent
TOOLS_DIR = REPO_ROOT / "tools"
C_SRC_DIR = REPO_ROOT / "c_src"
DIST_DIR = WEBGAME_DIR / "dist"
ASSETS_OUT = DIST_DIR / "assets"

sys.path.insert(0, str(TOOLS_DIR))
import audio_assets as aa  # noqa: E402
import export_assets_c as eac  # noqa: E402
import export_enhanced_assets_c as eeac  # noqa: E402
import gfx_assets as ga  # noqa: E402

# Canonical 4-shade DMG grayscale (JS dynamically recolors into DMG/Pocket/Amber palettes)
DMG_SHADES = (255, 170, 85, 0)

# Exact C-build Title Screen credit (18 tiles, Row 17 cols 1..18) matching c_src/title_overlay.h
TITLE_CREDIT_2BPP = bytes([
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x01, 0x01, 0x00, 0x00,
    0x00, 0x00, 0x08, 0x08, 0xE8, 0xE8, 0x2E, 0x2E, 0xE9, 0xE9, 0x29, 0x29, 0xC9, 0xC9, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x03, 0x03, 0x04, 0x04, 0x03, 0x03, 0x00, 0x00, 0x07, 0x07, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0xB8, 0xB8, 0x25, 0x25, 0x25, 0x25, 0xB9, 0xB9, 0x20, 0x20, 0x20, 0x20,
    0x00, 0x00, 0x04, 0x04, 0xCE, 0xCE, 0x24, 0x24, 0x24, 0x24, 0x24, 0x24, 0xC3, 0xC3, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x39, 0x39, 0x42, 0x42, 0x42, 0x42, 0x42, 0x42, 0x39, 0x39, 0x00, 0x00,
    0x00, 0x00, 0x0E, 0x0E, 0x91, 0x91, 0x57, 0x57, 0x55, 0x55, 0x56, 0x56, 0x8C, 0x8C, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x39, 0x39, 0x40, 0x40, 0x41, 0x41, 0x42, 0x42, 0x39, 0x39, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x92, 0x92, 0x52, 0x52, 0xD2, 0xD2, 0x4C, 0x4C, 0xCC, 0xCC, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x60, 0x60, 0x90, 0x90, 0xF7, 0xF7, 0x80, 0x80, 0x70, 0x70, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x71, 0x71, 0x4A, 0x4A, 0x4A, 0x4A, 0x4A, 0x4A, 0x49, 0x49, 0x00, 0x00,
    0x00, 0x00, 0x10, 0x10, 0x85, 0x85, 0x56, 0x56, 0x54, 0x54, 0x54, 0x54, 0x94, 0x94, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x98, 0x98, 0x24, 0x24, 0x3D, 0x3D, 0x20, 0x20, 0x1C, 0x1C, 0x00, 0x00,
    0x00, 0x00, 0x02, 0x02, 0x02, 0x02, 0x0E, 0x0E, 0xD2, 0xD2, 0x12, 0x12, 0x0E, 0x0E, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x63, 0x63, 0x94, 0x94, 0xF4, 0xF4, 0x84, 0x84, 0x73, 0x73, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x99, 0x99, 0x25, 0x25, 0x25, 0x25, 0x25, 0x25, 0x99, 0x99, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0xA7, 0xA7, 0x54, 0x54, 0x54, 0x54, 0x57, 0x57, 0x14, 0x14, 0x04, 0x04,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x80, 0x80, 0x80, 0x80, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
])


def find_clang() -> Path:
    candidates = [
        Path("C:/msys64/ucrt64/bin/clang.exe"),
        Path("C:/msys64/clang64/bin/clang.exe"),
    ]
    which = shutil.which("clang")
    if which:
        candidates.insert(0, Path(which))
    for c in candidates:
        if c.is_file():
            return c
    raise FileNotFoundError(
        "clang (with wasm32 + wasm-ld) not found. Install MSYS2 mingw-w64-ucrt-x86_64-clang + lld."
    )


def compile_wasm() -> Path:
    clang = find_clang()
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    out_wasm = DIST_DIR / "cave_noire.wasm"

    c_files = [
        WEBGAME_DIR / "wasm_entry.c",
        WEBGAME_DIR / "sound_wasm.c",
        C_SRC_DIR / "cn_data.c",
        C_SRC_DIR / "cn_core.c",
        C_SRC_DIR / "cn_native_backend.c",
        C_SRC_DIR / "menu_logic.c",
        C_SRC_DIR / "dungeon_engine.c",
        C_SRC_DIR / "player_world.c",
        C_SRC_DIR / "combat_monsters.c",
        C_SRC_DIR / "items_sram.c",
        C_SRC_DIR / "game_turn.c",
        C_SRC_DIR / "cn_ai.c",
    ]

    cmd = [
        str(clang),
        "--target=wasm32-unknown-unknown",
        "-std=c99",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-DCAVE_NOIRE_ENHANCED=1",
        "-ffreestanding",
        "-fno-builtin",
        "-nostdlib",
        "-I",
        str(WEBGAME_DIR / "include"),
        "-I",
        str(C_SRC_DIR),
        "-Wl,--no-entry",
        "-Wl,--export-dynamic",
        "-Wl,--initial-memory=262144",
        "-Wl,--max-memory=524288",
        "-o",
        str(out_wasm),
        *[str(f) for f in c_files],
    ]
    env = os.environ.copy()
    env["PATH"] = f"{clang.parent}{os.pathsep}{env.get('PATH', '')}"
    print(f"[wasm] Compiling {out_wasm.relative_to(REPO_ROOT)} with {clang}...")
    res = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if res.returncode != 0:
        print(res.stdout)
        print(res.stderr, file=sys.stderr)
        raise RuntimeError(f"clang wasm32 build failed (rc={res.returncode})")
    print(f"[wasm] Built {out_wasm.relative_to(REPO_ROOT)} ({out_wasm.stat().st_size:,} bytes)")
    return out_wasm


# ---------------------------------------------------------------------------
# Mini Game Boy VRAM Engine (renders exact Konami tilesets & screens to PNG)
# ---------------------------------------------------------------------------


class GbVram:
    def __init__(self, banks: dict[int, bytes]) -> None:
        self.banks = banks
        self.vram = bytearray(0x2000)  # $8000..$9FFF

    def clear(self) -> None:
        self.vram[:] = b"\x00" * 0x2000

    def _u16(self, bank: int, gb_addr: int) -> int:
        b = self.banks[bank]
        off = gb_addr - 0x4000
        return b[off] | (b[off + 1] << 8)

    def write(self, vram_addr: int, data: bytes) -> None:
        off = vram_addr - 0x8000
        if off < 0 or off >= 0x2000:
            return
        n = min(len(data), 0x2000 - off)
        self.vram[off : off + n] = data[:n]

    def copy_raw(self, bank: int, vram_dst: int, gb_src: int, length: int) -> None:
        b = self.banks[bank]
        off = gb_src - 0x4000
        self.write(vram_dst, b[off : off + length])

    def decompress_rle(self, bank: int, vram_dst: int, gb_src: int) -> None:
        raw, _ = ga.decompress_rle(self.banks[bank], gb_src - 0x4000)
        self.write(vram_dst, raw)

    def decompress_rle_with_dest(self, bank: int, gb_src: int) -> None:
        dst = self._u16(bank, gb_src)
        raw, _ = ga.decompress_rle(self.banks[bank], (gb_src + 2) - 0x4000)
        self.write(dst, raw)

    @staticmethod
    def _rev_bits(b: int) -> int:
        out = 0
        for i in range(8):
            if b & (1 << i):
                out |= 1 << (7 - i)
        return out

    def _transform_tiles(self, mode: int, dst_vram: int, src_bytes: bytes, tile_count: int) -> None:
        out = bytearray(tile_count * 16)
        for t in range(tile_count):
            tb = src_bytes[t * 16 : (t + 1) * 16]
            if mode == 1:  # V-flip
                for r in range(8):
                    out[t * 16 + r * 2] = tb[(7 - r) * 2]
                    out[t * 16 + r * 2 + 1] = tb[(7 - r) * 2 + 1]
            elif mode == 2:  # H-flip
                for i in range(16):
                    out[t * 16 + i] = self._rev_bits(tb[i])
            elif mode == 3:  # HV-flip
                for r in range(8):
                    out[t * 16 + r * 2] = self._rev_bits(tb[(7 - r) * 2])
                    out[t * 16 + r * 2 + 1] = self._rev_bits(tb[(7 - r) * 2 + 1])
            else:
                out[t * 16 : (t + 1) * 16] = tb
        self.write(dst_vram, bytes(out))

    def _remap_tiles(self, dst_vram: int, tile_count: int, remap: int) -> None:
        off = dst_vram - 0x8000
        slots = [(remap >> 6) & 3, (remap >> 4) & 3, (remap >> 2) & 3, remap & 3]
        for p in range(tile_count * 8):
            lo = self.vram[off + p * 2]
            hi = self.vram[off + p * 2 + 1]
            nlo, nhi = 0, 0
            for bit in range(8):
                c = ((lo >> bit) & 1) | (((hi >> bit) & 1) << 1)
                nc = slots[c]
                if nc & 1:
                    nlo |= 1 << bit
                if nc & 2:
                    nhi |= 1 << bit
            self.vram[off + p * 2] = nlo
            self.vram[off + p * 2 + 1] = nhi

    def exec_cmd_stream(self, bank: int, gb_addr: int) -> None:
        b = self.banks[bank]
        off = gb_addr - 0x4000
        while True:
            op = b[off]
            off += 1
            if op == 1:
                src = b[off] | (b[off + 1] << 8)
                tidx = b[off + 2] | (b[off + 3] << 8)
                off += 4
                self.decompress_rle(bank, ((tidx << 4) + 0x7800) & 0xFFFF, src)
            elif op == 2:
                dtidx = b[off] | (b[off + 1] << 8)
                dvram = ((dtidx << 4) + 0x7800) & 0xFFFF
                tcnt = b[off + 2]
                b0, b1 = b[off + 3], b[off + 4]
                off += 5
                hi_nib = b1 >> 4
                if hi_nib != 0:
                    stidx = ((b1 & 1) << 8) | b0
                    svram = ((stidx << 4) + 0x7800) & 0xFFFF
                    soff = svram - 0x8000
                    src_data = bytes(self.vram[soff : soff + tcnt * 16])
                    self._transform_tiles(hi_nib >> 1, dvram, src_data, tcnt)
                if hi_nib & 1:
                    remap = b[off]
                    off += 1
                    self._remap_tiles(dvram, tcnt, remap)
            elif op == 3:
                src = b[off] | (b[off + 1] << 8)
                dtidx = b[off + 2] | (b[off + 3] << 8)
                tcnt = b[off + 4]
                off += 5
                dvram = ((dtidx << 4) + 0x7800) & 0xFFFF
                self.copy_raw(bank, dvram, src, tcnt * 16)
            else:
                break

    def decode_tile(self, tile_addr: int, palette: int = 0xE4, transparent_zero: bool = False) -> np.ndarray:
        off = tile_addr - 0x8000
        out = np.zeros((8, 8, 4), dtype=np.uint8)
        for y in range(8):
            lo = self.vram[off + y * 2]
            hi = self.vram[off + y * 2 + 1]
            for x in range(8):
                bit = 7 - x
                ci = ((lo >> bit) & 1) | (((hi >> bit) & 1) << 1)
                if transparent_zero and ci == 0:
                    out[y, x] = (0, 0, 0, 0)
                else:
                    sh = DMG_SHADES[(palette >> (ci * 2)) & 3]
                    out[y, x] = (sh, sh, sh, 255)
        return out

    def bg_tile_addr(self, tile_id: int) -> int:
        # CAVE_NOIRE_LCDC = 0xE7 uses signed BG tile addressing ($8800/$9000)
        if tile_id < 0x80:
            return 0x9000 + tile_id * 16
        return 0x8800 + (tile_id - 0x80) * 16

    def render_bg_screen(self, palette: int = 0xE4) -> Image.Image:
        img = np.zeros((144, 160, 4), dtype=np.uint8)
        for r in range(18):
            for c in range(20):
                tid = self.vram[0x1800 + r * 32 + c]
                img[r * 8 : r * 8 + 8, c * 8 : c * 8 + 8] = self.decode_tile(self.bg_tile_addr(tid), palette)
        return Image.fromarray(img, mode="RGBA")

    def render_metatile(self, q: tuple[int, int, int, int], palette: int = 0xE4) -> np.ndarray:
        out = np.zeros((16, 16, 4), dtype=np.uint8)
        out[0:8, 0:8] = self.decode_tile(self.bg_tile_addr(q[0]), palette)
        out[0:8, 8:16] = self.decode_tile(self.bg_tile_addr(q[1]), palette)
        out[8:16, 0:8] = self.decode_tile(self.bg_tile_addr(q[2]), palette)
        out[8:16, 8:16] = self.decode_tile(self.bg_tile_addr(q[3]), palette)
        return out


def decode_2bpp_tile_bytes(data: bytes, tile_idx: int, palette: int = 0xE4, transparent_zero: bool = True) -> np.ndarray:
    off = tile_idx * 16
    out = np.zeros((8, 8, 4), dtype=np.uint8)
    for y in range(8):
        lo = data[off + y * 2]
        hi = data[off + y * 2 + 1]
        for x in range(8):
            bit = 7 - x
            ci = ((lo >> bit) & 1) | (((hi >> bit) & 1) << 1)
            if transparent_zero and ci == 0:
                out[y, x] = (0, 0, 0, 0)
            else:
                sh = DMG_SHADES[(palette >> (ci * 2)) & 3]
                out[y, x] = (sh, sh, sh, 255)
    return out


def save_webp(img: Image.Image, path: Path) -> None:
    """Save bit-exact lossless WebP (compact for GitHub Pages, zero repo .png files)."""
    img.save(path, format="WEBP", lossless=True, quality=100, method=6)


def extract_all_assets(assets_override: Path | None) -> None:
    ASSETS_OUT.mkdir(parents=True, exist_ok=True)
    # Remove any legacy .png files so webgame/dist/assets stays purely lossless .webp
    for stale in ASSETS_OUT.glob("*.png"):
        stale.unlink()
    gfx_dir = (assets_override / "gfx") if assets_override and (assets_override / "gfx").is_dir() else None
    text_dir = (assets_override / "text") if assets_override and (assets_override / "text").is_dir() else None
    audio_dir = (assets_override / "audio") if assets_override and (assets_override / "audio").is_dir() else None

    banks: dict[int, bytes] = {}
    for bnum in (2, 3, 4, 5, 6, 7):
        img = eac.build_bank_image(bnum, "en")
        if gfx_dir is not None:
            img = ga.patch_bank_image_from_gfx_dir(bnum, "en", img, gfx_dir)
        if audio_dir is not None and bnum in (2, 7):
            img = aa.patch_bank_image_from_audio_dir(bnum, img, audio_dir)
        banks[bnum] = img

    # 1. Gameplay data banks (Bank 2 + 3) and Konami Sound Engine bank (Bank 7)
    (ASSETS_OUT / "bank2.bin").write_bytes(banks[2])
    (ASSETS_OUT / "bank3.bin").write_bytes(banks[3])
    (ASSETS_OUT / "bank7.bin").write_bytes(banks[7])

    # Load enhanced-only graphics (Title 'Enhanced', Guild 'Auto', Pause 'AUTO')
    enh_spec = json.loads((REPO_ROOT / "src" / "assets" / "enhanced" / "enhanced_assets.json").read_text("utf-8"))
    enh_gfx = {k: bytes(eeac.encode_asset(v)) for k, v in enh_spec["sprites_and_strips"].items()}

    v = GbVram(banks)

    # 2. Title Screen (160x144) with C credit + Enhanced banner
    v.clear()
    v.exec_cmd_stream(6, 0x4000)
    v.exec_cmd_stream(2, 0x4055)
    v.decompress_rle(5, 0x9860, 0x7E50)
    v.exec_cmd_stream(5, 0x404A)
    v.copy_raw(2, 0x99E3, 0x4002, 14)  # PUSH START KEY
    v.copy_raw(2, 0x9964, 0x401A, 12)  # (C)KONAMI 1991
    v.write(0x9000 + 0x40 * 16, TITLE_CREDIT_2BPP)
    v.write(0x9800 + 0x0221, bytes(range(0x40, 0x52)))
    v.write(0x9000 + 0x52 * 16, enh_gfx["title_enhanced"])
    v.write(0x9800 + 0x0126, bytes(range(0x52, 0x5A)))
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "title_bg.webp")

    # 3. Guild Screen (160x144) with Enhanced 3-row Quest / Config / Auto layout
    v.clear()
    v.decompress_rle(6, 0x8000, 0x45C4)
    v.exec_cmd_stream(4, 0x6E1C)
    v.decompress_rle_with_dest(4, 0x760F)
    v.write(0x8A00, enh_gfx["guild_auto_label"])
    v.write(0x9845, bytes([0x58, 0x59, 0x5A, 0x5B]))
    v.write(0x9865, bytes([0x5C, 0x5D, 0x5E, 0x5F]))
    v.write(0x9885, bytes([0x60, 0x61, 0x62, 0x63]))
    v.write(0x98A5, bytes([0x64, 0x65, 0x66, 0x67]))
    v.write(0x98C5, bytes([0xA0, 0xA1, 0xA2, 0x00]))
    v.write(0x98E5, bytes([0xA3, 0xA4, 0xA5, 0x00]))
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "guild_bg.webp")

    # 4. Quest Select Overworld Map (160x144)
    v.clear()
    v.exec_cmd_stream(6, 0x67DD)
    v.decompress_rle_with_dest(6, 0x6E93)
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "quest_map_bg.webp")

    # 5. Pause Menu Background (160x144) with MAP / STATS / BGM / AUTO / QUIT
    v.clear()
    v.decompress_rle(6, 0x8000, 0x45C4)
    v.decompress_rle(6, 0x8040, 0x448E)
    v.exec_cmd_stream(5, 0x6170)
    v.decompress_rle_with_dest(5, 0x6534)
    v.write(0x8A00, enh_gfx["pause_auto_label"])
    v.write(0x9988, bytes([0xA0, 0xA1, 0xA2, 0xA3]))
    v.write(0x99A8, bytes([0xA4, 0xA5, 0xA6, 0xA7]))
    v.write(0x99C8, bytes([0x00, 0x00, 0x00, 0x00]))
    v.write(0x99E8, bytes([0x12, 0x13, 0x14, 0x11]))
    v.write(0x9A08, bytes([0x17, 0x18, 0x19, 0x16]))
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "pause_bg.webp")

    # Also export the pointing hand sprite (16x16) and Guild/Pause ON/OFF sprites
    hand_img = np.zeros((16, 16, 4), dtype=np.uint8)
    hand_img[0:8, 0:8] = v.decode_tile(0x8000, 0xE4, True)
    hand_img[8:16, 0:8] = v.decode_tile(0x8010, 0xE4, True)
    hand_img[0:8, 8:16] = v.decode_tile(0x8020, 0xE4, True)
    hand_img[8:16, 8:16] = v.decode_tile(0x8030, 0xE4, True)
    save_webp(Image.fromarray(hand_img, mode="RGBA"), ASSETS_OUT / "hand_cursor.webp")

    # 5b. Additional Authentic GB Screens (Konami logo, Config, Quest Confirm x4, Char Sheet x2,
    #     Blessing Tree Loadout, Item Menu, Pickups, Floor Map, Quest Clear x4, Game Over x2, Guild Stats)
    # Konami Boot Logo
    v.clear()
    v.exec_cmd_stream(6, 0x4000)
    v.exec_cmd_stream(6, 0x42B3)
    v.decompress_rle_with_dest(6, 0x4463)
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "konami_bg.webp")

    # Config Menu
    v.clear()
    v.decompress_rle(6, 0x8000, 0x45C4)
    v.exec_cmd_stream(6, 0x4AAE)
    v.exec_cmd_stream(4, 0x77E3)
    v.decompress_rle_with_dest(4, 0x78B6)
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "config_bg.webp")

    # Quest Confirm Scrolls x4 (Bank 6 $7005 + $7B4C + $7C43 EN sentences)
    for qt in range(1, 5):
        v.clear()
        v.exec_cmd_stream(6, 0x67DD)
        v.exec_cmd_stream(6, 0x7005)
        v.decompress_rle_with_dest(6, 0x7B4C)
        eaddr = v._u16(6, 0x7C43 + qt * 2)
        eoff = eaddr - 0x4000
        vdst = banks[6][eoff] | (banks[6][eoff + 1] << 8)
        rows = banks[6][eoff + 2]
        soff = eoff + 3
        for _ in range(rows):
            v.write(vdst, banks[6][soff : soff + 13])
            soff += 13
            vdst += 0x20
        save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / f"quest_confirm_bg_{qt}.webp")

    # Character Sheet x2 (Pentaro=0, Hinako=1) + 4-frame blinking portrait OAM (64x16)
    for av in (0, 1):
        v.clear()
        v.copy_raw(5, 0x8700, 0x5CF0 if av == 0 else 0x5F70, 0x100)
        v.exec_cmd_stream(2, 0x44A0)
        v.exec_cmd_stream(6, 0x5D91)
        v.exec_cmd_stream(6, 0x5DA6 if av == 0 else 0x5DAC)
        v.decompress_rle_with_dest(6, 0x668C)
        save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / f"char_sheet_bg_{av}.webp")

        # 4 blinking portrait frames ($70, $78, $74, $7C) — 16x16 each (8x16 OBJ pairs)
        eye_sheet = np.zeros((16, 4 * 16, 4), dtype=np.uint8)
        for fi, base_t in enumerate((0x70, 0x78, 0x74, 0x7C)):
            eye_sheet[0:8, fi * 16 : fi * 16 + 8] = v.decode_tile(0x8000 + (base_t + 0) * 16, 0xE4, True)
            eye_sheet[8:16, fi * 16 : fi * 16 + 8] = v.decode_tile(0x8000 + (base_t + 1) * 16, 0xE4, True)
            eye_sheet[0:8, fi * 16 + 8 : fi * 16 + 16] = v.decode_tile(0x8000 + (base_t + 2) * 16, 0xE4, True)
            eye_sheet[8:16, fi * 16 + 8 : fi * 16 + 16] = v.decode_tile(0x8000 + (base_t + 3) * 16, 0xE4, True)
        save_webp(Image.fromarray(eye_sheet, mode="RGBA"), ASSETS_OUT / f"char_eyes_{av}.webp")

    # Name Entry Screen BG (Bank 2 $4491 + $4933)
    v.clear()
    v.copy_raw(5, 0x8600, 0x5CF0, 0x100)
    v.copy_raw(5, 0x8700, 0x5F70, 0x100)
    v.exec_cmd_stream(2, 0x4491)
    v.decompress_rle_with_dest(2, 0x4933)
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "name_entry_bg.webp")

    # Blessing Tree Item Loadout + standing hero sprites ($80..$8F, 16x32 each)
    v.clear()
    v.exec_cmd_stream(5, 0x6673)
    v.decompress_rle_with_dest(5, 0x6A38)
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "item_loadout_bg.webp")
    for av in (0, 1):
        lh = np.zeros((32, 16, 4), dtype=np.uint8)
        b_t = 0x80 if av == 0 else 0x88
        # Top half (8x16 left/right), bottom half (8x16 left/right)
        lh[0:8, 0:8]   = v.decode_tile(0x8000 + (b_t + 0) * 16, 0xE4, True)
        lh[8:16, 0:8]  = v.decode_tile(0x8000 + (b_t + 1) * 16, 0xE4, True)
        lh[16:24, 0:8] = v.decode_tile(0x8000 + (b_t + 2) * 16, 0xE4, True)
        lh[24:32, 0:8] = v.decode_tile(0x8000 + (b_t + 3) * 16, 0xE4, True)
        lh[0:8, 8:16]   = v.decode_tile(0x8000 + (b_t + 4) * 16, 0xE4, True)
        lh[8:16, 8:16]  = v.decode_tile(0x8000 + (b_t + 5) * 16, 0xE4, True)
        lh[16:24, 8:16] = v.decode_tile(0x8000 + (b_t + 6) * 16, 0xE4, True)
        lh[24:32, 8:16] = v.decode_tile(0x8000 + (b_t + 7) * 16, 0xE4, True)
        save_webp(Image.fromarray(lh, mode="RGBA"), ASSETS_OUT / f"loadout_hero_{av}.webp")

    # Dungeon Item Menu Frame
    v.clear()
    v.exec_cmd_stream(6, 0x4A94)
    v.decompress_rle_with_dest(6, 0x4D97)
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "item_menu_bg.webp")

    # Gold & Item Pickup Popups
    v.clear()
    v.exec_cmd_stream(6, 0x4AD7)
    v.decompress_rle_with_dest(6, 0x5B96)
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "pickup_gold_bg.webp")

    v.clear()
    v.exec_cmd_stream(6, 0x4AD7)
    v.exec_cmd_stream(6, 0x4AAE)
    v.decompress_rle_with_dest(6, 0x5CAB)
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "pickup_item_bg.webp")

    # Floor Map Frame + 16 Corridor Metatiles
    v.clear()
    v.exec_cmd_stream(5, 0x6B86)
    v.decompress_rle_with_dest(5, 0x6D2F)
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "floor_map_bg.webp")
    fm_exits = [
        (0x01, 0x03, 0x02, 0x04), (0x05, 0x06, 0x02, 0x04),
        (0x01, 0x0B, 0x02, 0x0C), (0x05, 0x0F, 0x02, 0x0C),
        (0x01, 0x03, 0x09, 0x0A), (0x05, 0x06, 0x09, 0x0A),
        (0x01, 0x0B, 0x09, 0x0E), (0x05, 0x0F, 0x09, 0x0E),
        (0x07, 0x03, 0x08, 0x04), (0x10, 0x06, 0x08, 0x04),
        (0x07, 0x0B, 0x08, 0x0C), (0x10, 0x0F, 0x08, 0x0C),
        (0x07, 0x03, 0x0D, 0x0A), (0x10, 0x06, 0x0D, 0x0A),
        (0x07, 0x0B, 0x0D, 0x0E), (0x10, 0x0F, 0x0D, 0x0E),
    ]
    fm_sheet = np.zeros((16, 16 * 16, 4), dtype=np.uint8)
    for fi, q in enumerate(fm_exits):
        fm_sheet[:, fi * 16 : (fi + 1) * 16] = v.render_metatile(q, 0xE4)
    save_webp(Image.fromarray(fm_sheet, mode="RGBA"), ASSETS_OUT / "floor_map_tiles.webp")

    # Quest Clear Screens x4 (Monster, Gold, Orb, Fairy)
    qc_cmd = (0x4012, 0x4018, 0x401E, 0x4024)
    qc_rle = (0x5952, 0x5A17, 0x5ABB, 0x5B75)
    for qi in range(4):
        v.clear()
        v.decompress_rle(6, 0x8000, 0x448E)
        v.exec_cmd_stream(4, 0x400C)
        v.exec_cmd_stream(4, qc_cmd[qi])
        if qi == 0:
            v.exec_cmd_stream(4, 0x4036)
        elif qi == 1:
            v.exec_cmd_stream(4, 0x404D)
            v.exec_cmd_stream(4, 0x4042)
        elif qi == 2:
            v.exec_cmd_stream(4, 0x405F)
            v.exec_cmd_stream(4, 0x4059)
        else:
            v.exec_cmd_stream(4, 0x406B)
            v.exec_cmd_stream(5, 0x4044)
        v.exec_cmd_stream(2, 0x44A0)
        v.decompress_rle_with_dest(4, qc_rle[qi])
        save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / f"quest_clear_bg_{qi}.webp")

    # Game Over Screens x2 (Pentaro=0, Hinako=1)
    for av in (0, 1):
        v.clear()
        v.decompress_rle_with_dest(5, 0x7E98)
        v.exec_cmd_stream(6, 0x7D0F)
        if av != 0:
            v.exec_cmd_stream(6, 0x7D15)
        save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / f"game_over_bg_{av}.webp")

    # Guild Stats Overlay Background
    v.clear()
    v.exec_cmd_stream(5, 0x6DD7)
    v.exec_cmd_stream(5, 0x4018)
    v.decompress_rle_with_dest(5, 0x6ED0)
    v.exec_cmd_stream(6, 0x400B)
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "guild_stats_bg.webp")

    # 6. All 4 Dungeon Theme Tilesets (42 exact 16x16 metatiles each = 672x16) + 9 floor overlay groups
    theme_cmds = (0x4000, 0x4006, 0x400C, 0x4012)
    b2 = banks[2]
    for tid in range(4):
        v.clear()
        v.exec_cmd_stream(6, 0x400B)
        v.exec_cmd_stream(6, 0x4AB5)
        v.exec_cmd_stream(5, 0x4018)
        v.exec_cmd_stream(5, 0x4038)
        v.exec_cmd_stream(5, theme_cmds[tid])
        tp_off = (0x63E0 - 0x4000) + tid * 2
        theme_ptr = b2[tp_off] | (b2[tp_off + 1] << 8)
        sheet = np.zeros((16, 42 * 16, 4), dtype=np.uint8)
        for m_idx in range(42):
            qoff = (theme_ptr - 0x4000) + m_idx * 4
            q = (b2[qoff], b2[qoff + 1], b2[qoff + 2], b2[qoff + 3])
            sheet[:, m_idx * 16 : (m_idx + 1) * 16] = v.render_metatile(q, 0xE4)
        save_webp(Image.fromarray(sheet, mode="RGBA"), ASSETS_OUT / f"theme_{tid}.webp")

        if tid == 0:
            # 9 floor item/chest metatile groups ($6688)
            ov_sheet = np.zeros((16, 9 * 16, 4), dtype=np.uint8)
            for grp in range(9):
                qoff = (0x6688 - 0x4000) + grp * 4
                q = (b2[qoff], b2[qoff + 1], b2[qoff + 2], b2[qoff + 3])
                ov_sheet[:, grp * 16 : (grp + 1) * 16] = v.render_metatile(q, 0xE4)
            save_webp(Image.fromarray(ov_sheet, mode="RGBA"), ASSETS_OUT / "floor_overlays.webp")

    # 7. Hero Sprites (Pentaro=0, Hinako=1): 4 facings normal + 4 facings cloaked + collapse pose
    for avatar in (0, 1):
        v.clear()
        # Exact anim_gb.c:167: Bank 5 $4038/$403E loads hero collapse tiles $64..$67!
        v.exec_cmd_stream(5, 0x4038 if avatar == 0 else 0x403E)
        spr_cmd = v._u16(5, 0x5CC0 + avatar * 2)
        clk_cmd = v._u16(5, 0x5CC0 + (avatar | 2) * 2)
        v.exec_cmd_stream(5, spr_cmd)
        v.exec_cmd_stream(5, clk_cmd)
        hsheet = np.zeros((16, 4 * 16, 4), dtype=np.uint8)
        csheet = np.zeros((16, 4 * 16, 4), dtype=np.uint8)
        for facing in range(4):
            base = facing * 4
            hsheet[0:8, facing * 16 : facing * 16 + 8] = v.decode_tile(0x8000 + (base + 0) * 16, 0xE4, True)
            hsheet[8:16, facing * 16 : facing * 16 + 8] = v.decode_tile(0x8000 + (base + 1) * 16, 0xE4, True)
            hsheet[0:8, facing * 16 + 8 : facing * 16 + 16] = v.decode_tile(0x8000 + (base + 2) * 16, 0xE4, True)
            hsheet[8:16, facing * 16 + 8 : facing * 16 + 16] = v.decode_tile(0x8000 + (base + 3) * 16, 0xE4, True)
            cbase = 0x30 + base
            csheet[0:8, facing * 16 : facing * 16 + 8] = v.decode_tile(0x8000 + (cbase + 0) * 16, 0xE4, True)
            csheet[8:16, facing * 16 : facing * 16 + 8] = v.decode_tile(0x8000 + (cbase + 1) * 16, 0xE4, True)
            csheet[0:8, facing * 16 + 8 : facing * 16 + 16] = v.decode_tile(0x8000 + (cbase + 2) * 16, 0xE4, True)
            csheet[8:16, facing * 16 + 8 : facing * 16 + 16] = v.decode_tile(0x8000 + (cbase + 3) * 16, 0xE4, True)
        save_webp(Image.fromarray(hsheet, mode="RGBA"), ASSETS_OUT / f"hero_{avatar}.webp")
        save_webp(Image.fromarray(csheet, mode="RGBA"), ASSETS_OUT / f"hero_{avatar}_cloak.webp")

        # Collapse death pose ($64/$66)
        dsheet = np.zeros((16, 16, 4), dtype=np.uint8)
        dsheet[0:8, 0:8] = v.decode_tile(0x8000 + 0x64 * 16, 0xE4, True)
        dsheet[8:16, 0:8] = v.decode_tile(0x8000 + 0x65 * 16, 0xE4, True)
        dsheet[0:8, 8:16] = v.decode_tile(0x8000 + 0x66 * 16, 0xE4, True)
        dsheet[8:16, 8:16] = v.decode_tile(0x8000 + 0x67 * 16, 0xE4, True)
        save_webp(Image.fromarray(dsheet, mode="RGBA"), ASSETS_OUT / f"hero_{avatar}_death.webp")

    # 8. All 31 Item Icons (Bank 6 $5011) into 32x16x16 strip (slot 0 = closed chest)
    b6 = banks[6]
    item_strip = np.zeros((16, 32 * 16, 4), dtype=np.uint8)
    # Slot 0: reuse floor_overlays group 0 (closed chest)
    ov_im = np.asarray(Image.open(ASSETS_OUT / "floor_overlays.webp").convert("RGBA"))
    item_strip[:, 0:16] = ov_im[:, 0:16]
    for iid in range(1, 32):
        poff = (0x5011 - 0x4000) + iid * 2
        rec_addr = b6[poff] | (b6[poff + 1] << 8)
        roff = rec_addr - 0x4000
        tcnt = b6[roff]
        tdata = b6[roff + 1 : roff + 1 + tcnt * 16]
        if tcnt >= 4:
            # 8x16 OBJ layout: tiles 0,1 = left col; tiles 2,3 = right col
            item_strip[0:8, iid * 16 : iid * 16 + 8] = decode_2bpp_tile_bytes(tdata, 0, 0xE4, False)
            item_strip[8:16, iid * 16 : iid * 16 + 8] = decode_2bpp_tile_bytes(tdata, 1, 0xE4, False)
            item_strip[0:8, iid * 16 + 8 : iid * 16 + 16] = decode_2bpp_tile_bytes(tdata, 2, 0xE4, False)
            item_strip[8:16, iid * 16 + 8 : iid * 16 + 16] = decode_2bpp_tile_bytes(tdata, 3, 0xE4, False)
    save_webp(Image.fromarray(item_strip, mode="RGBA"), ASSETS_OUT / "item_icons.webp")

    # 9. All 26 Monster Classes (class_id 2..27) — EXACT Bank 2 $5EA2 + FP[28] + $4A2A + $5FB2!
    # Exact Bank 1 $7931 footprint table matching c_src/dungeon_common.h:
    #   1 = 1x1, 2 = 1x2 (w=2, h=1), 3 = 2x1 (w=1, h=2), 4 = 2x2 (w=2, h=2).
    FP_TABLE = (
        0, 1, 1, 1, 1, 1, 1, 1,
        1, 2, 1, 3, 4, 3, 4, 4,
        4, 4, 2, 1, 1, 1, 1, 1,
        1, 1, 2, 4,
    )
    mon_meta: dict[str, dict] = {}
    mon_frames: list[tuple[int, int, np.ndarray]] = []
    max_h = 32
    cur_x = 0
    for cid in range(2, 28):
        # Exact combat_monsters.c:148: rec_addr = 0x5EA2 + cid * 6 (NOT cid - 2!)
        soff = (0x5EA2 - 0x4000) + cid * 6
        anim_base = b2[soff] & 0x7F
        anim_mask = b2[soff + 1]
        fp = FP_TABLE[cid]
        w_cells = 2 if fp in (2, 4) else 1
        h_cells = 2 if fp in (3, 4) else 1
        parts = w_cells * h_cells
        goff = (0x4A2A - 0x4000) + cid * 2
        gaddr = b2[goff] | (b2[goff + 1] << 8)
        gbase = gaddr - 0x4000
        tcnt = b2[(0x4A12 - 0x4000) + cid]

        # Collect all valid anim_idx states this monster class can legally enter:
        #   - idle pair: anim_base and anim_base ^ anim_mask
        #   - directional flip pair (combat_monsters.c:823): (anim_base ^ 1) and ((anim_base ^ 1) ^ anim_mask)
        #   - Mimic (cid == 25): sleeping (6) + awake (4, 5)
        anim_indices = {anim_base, anim_base ^ anim_mask}
        if cid in (7, 11, 14, 18, 24):
            anim_indices.add(anim_base ^ 1)
            anim_indices.add((anim_base ^ 1) ^ anim_mask)
        if cid == 25:
            anim_indices.update((4, 5, 6))

        poses: dict[str, dict] = {}
        for aidx in sorted(anim_indices):
            moff = (0x5FB2 - 0x4000) + aidx * 2
            maddr = b2[moff] | (b2[moff + 1] << 8)
            rbase = maddr - 0x4000
            pw, ph = w_cells * 16, h_cells * 16
            canvas = np.zeros((ph, pw, 4), dtype=np.uint8)
            for p in range(parts):
                dr = b2[rbase + p * 5 + 0]
                dc = b2[rbase + p * 5 + 1]
                lt = b2[rbase + p * 5 + 2]
                rt = b2[rbase + p * 5 + 3]
                attr = b2[rbase + p * 5 + 4]
                pal = 0xD0 if (attr & 0x10) else 0xE4
                for half, trel in enumerate((lt, rt)):
                    if trel + 1 >= tcnt:
                        continue
                    t_top = decode_2bpp_tile_bytes(b2[gbase:], trel, pal, True)
                    t_bot = decode_2bpp_tile_bytes(b2[gbase:], trel + 1, pal, True)
                    pair = np.vstack([t_top, t_bot])
                    if attr & 0x20:  # H-flip
                        pair = pair[:, ::-1, :]
                    if attr & 0x40:  # V-flip
                        pair = pair[::-1, :, :]
                    yy = dr * 16
                    xx = dc * 16 + half * 8
                    if 0 <= yy and yy + 16 <= ph and 0 <= xx and xx + 8 <= pw:
                        mask = pair[:, :, 3] > 0
                        canvas[yy : yy + 16, xx : xx + 8][mask] = pair[mask]
            mon_frames.append((cur_x, pw, canvas))
            poses[str(aidx)] = {"x": cur_x, "y": 0, "w": pw, "h": ph}
            cur_x += pw
        mon_meta[str(cid)] = {
            "w": w_cells,
            "h": h_cells,
            "base": anim_base,
            "mask": anim_mask,
            "poses": poses,
        }

    atlas = np.zeros((max_h, cur_x, 4), dtype=np.uint8)
    for fx, pw, cimg in mon_frames:
        ph = cimg.shape[0]
        atlas[0:ph, fx : fx + pw] = cimg
    save_webp(Image.fromarray(atlas, mode="RGBA"), ASSETS_OUT / "monsters.webp")
    (ASSETS_OUT / "monsters.json").write_text(json.dumps(mon_meta, indent=2), encoding="utf-8")

    # 10. English Strings from src/assets/text/en/
    text_root = text_dir if text_dir is not None else (REPO_ROOT / "src" / "assets" / "text")
    item_json = json.loads((text_root / "en" / "item_names.json").read_text("utf-8"))
    mon_json = json.loads((text_root / "en" / "monster_names.json").read_text("utf-8"))
    def_json = json.loads((text_root / "en" / "default_names.json").read_text("utf-8"))
    strings_out = {
        "items": [e["text"].strip() for e in item_json["entries"]],
        "monsters": [e["text"].strip() for e in mon_json["entries"]],
        "default_names": [e["text"].strip() for e in def_json["entries"]],
    }
    (ASSETS_OUT / "strings.json").write_text(json.dumps(strings_out, indent=2), encoding="utf-8")

    # 11. Bank 2 1-bit PCM Victory Voice WAV
    import wave

    pcm_bits = banks[2][aa.PCM_BITSTREAM_START - 0x4000 : aa.PCM_BITSTREAM_START - 0x4000 + aa.PCM_BITSTREAM_LEN]
    samples = bytearray()
    for byte in pcm_bits:
        for bit in range(7, -1, -1):
            samples.append(220 if ((byte >> bit) & 1) else 36)
    with wave.open(str(ASSETS_OUT / "victory_voice.wav"), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(1)
        wf.setframerate(aa.PCM_SAMPLE_RATE_HZ)
        wf.writeframes(bytes(samples))

    print(f"[assets] Exported webgame assets into {ASSETS_OUT.relative_to(REPO_ROOT)}/")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build Cave Noire Enhanced WebAssembly port.")
    ap.add_argument("--assets", type=Path, default=None, help="Optional extracted asset workspace dir")
    args = ap.parse_args()

    compile_wasm()
    extract_all_assets(args.assets)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
