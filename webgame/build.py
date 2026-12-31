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

    def overlay_window(self, img: np.ndarray, wy: int, wx: int = 7, palette: int = 0xE4) -> None:
        """Composite Game Boy Window tilemap ($9C00) onto 160x144 RGBA array starting at (wx-7, wy)."""
        sx = wx - 7
        if wy >= 144:
            return
        rows = (144 - wy + 7) // 8
        for r in range(rows):
            for c in range(20):
                tid = self.vram[0x1C00 + r * 32 + c]
                tile = self.decode_tile(self.bg_tile_addr(tid), palette)
                yy = wy + r * 8
                xx = sx + c * 8
                h = min(8, 144 - yy)
                w = min(8, 160 - xx)
                if h > 0 and w > 0 and xx >= 0 and yy >= 0:
                    img[yy : yy + h, xx : xx + w] = tile[:h, :w]

    def composite_oam_8x16(
        self,
        img: np.ndarray,
        oam_bytes: bytes,
        obp0: int = 0xE4,
        obp1: int = 0xD0,
        ox: int = 0,
        oy: int = 0,
    ) -> None:
        """Composite Game Boy 8x16 OAM entries (4 bytes each: y, x, tile, attr) onto RGBA canvas."""
        n = len(oam_bytes) // 4
        # Draw in reverse priority order so earlier OAM slots win (GB hardware priority)
        for i in range(n - 1, -1, -1):
            y, x, t, attr = oam_bytes[i * 4 : i * 4 + 4]
            if y == 0 or y >= 160 or x == 0 or x >= 168:
                continue
            sx = x - 8 - ox
            sy = y - 16 - oy
            pal = obp1 if (attr & 0x10) else obp0
            t0 = t & 0xFE
            top = self.decode_tile(0x8000 + t0 * 16, pal, True)
            bot = self.decode_tile(0x8000 + (t0 + 1) * 16, pal, True)
            spr = np.vstack([top, bot])
            if attr & 0x20:
                spr = spr[:, ::-1, :]
            if attr & 0x40:
                spr = spr[::-1, :, :]
            ih, iw = img.shape[:2]
            for ry in range(16):
                dy = sy + ry
                if 0 <= dy < ih:
                    for rx in range(8):
                        dx = sx + rx
                        if 0 <= dx < iw and spr[ry, rx, 3] > 0:
                            img[dy, dx] = spr[ry, rx]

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
    title_im = v.render_bg_screen(0xE4)
    save_webp(title_im, ASSETS_OUT / "title_bg.webp")

    # 2b. Favicon extracted directly from the Cave Noire Title Logo (palettized in classic DMG green!)
    # Crop the ornate 'CAVE NOIRE' banner (y=18..74, x=6..154), center on a square DMG emblem -> 64x64
    logo_crop = np.asarray(title_im.crop((6, 18, 154, 74)).convert("RGBA"))
    dmg_lut = {255: (224, 248, 208), 170: (136, 192, 112), 85: (52, 104, 86), 0: (8, 24, 32)}
    logo_rgb = np.zeros((logo_crop.shape[0], logo_crop.shape[1], 4), dtype=np.uint8)
    for g, (r, gr, b) in dmg_lut.items():
        m = logo_crop[:, :, 0] == g
        logo_rgb[m] = (r, gr, b, 255)
    # Build a crisp 64x64 badge: dark DMG border, light DMG fill, 'CAVE' over 'NOIRE' stacked or full logo centered!
    # Stacking the crisp 'CAVE' left-half and 'NOIRE' right-half fills a 64x64 square favicon super legibly!
    # Or even cleaner: crop the full iconic CAVE NOIRE logo crest and fit cleanly at 60px wide with DMG frame!
    fav_canvas = Image.new("RGBA", (64, 64), (8, 24, 32, 255))
    inner = Image.new("RGBA", (60, 60), (224, 248, 208, 255))
    fav_canvas.paste(inner, (2, 2))
    # Split CAVE (x=22..72, y=14..42) and NOIRE (x=72..126, y=14..42) from logo_rgb so letters are big & readable in a 16x16/32x32 tab icon!
    logo_pil = Image.fromarray(logo_rgb, mode="RGBA")
    cave_part = logo_pil.crop((14, 14, 71, 44)).resize((56, 26), Image.NEAREST)
    noire_part = logo_pil.crop((71, 14, 134, 44)).resize((56, 26), Image.NEAREST)
    fav_canvas.paste(cave_part, (4, 5))
    fav_canvas.paste(noire_part, (4, 33))
    save_webp(fav_canvas, DIST_DIR / "favicon.webp")
    fav_canvas.save(DIST_DIR / "favicon.ico", format="ICO", sizes=[(16, 16), (32, 32), (64, 64)])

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

        # 7 POPUP_STAT 6-sprite animated reactions x 2 phases (Bank 3 $7D7F / $7E05 -> 448x32)
        react_sheet = np.zeros((32, 14 * 32, 4), dtype=np.uint8)
        b3_r = banks[3]
        for rk in range(7):
            for ph, tbl_a in enumerate((0x7D7F, 0x7E05)):
                rec_a = v._u16(3, tbl_a + rk * 2)
                oam_r = b3_r[rec_a - 0x4000 : rec_a - 0x4000 + 24]
                cell = np.zeros((32, 32, 4), dtype=np.uint8)
                v.composite_oam_8x16(cell, oam_r, obp0=0xE4, obp1=0xD0, ox=108, oy=20)
                idx_r = rk * 2 + ph
                react_sheet[:, idx_r * 32 : (idx_r + 1) * 32] = cell
        save_webp(Image.fromarray(react_sheet, mode="RGBA"), ASSETS_OUT / f"char_react_{av}.webp")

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

        if tid == 3:
            # 9 floor item/chest metatile groups ($6688).
            # Must be baked under Theme 3 (Fairy, Bank 5 $4012): groups 0..6 & 8 live in
            # shared VRAM $9600-$97FF (Bank 6 $4AB5), while group 7 (ITEM_KEY, tiles $4C-$4F)
            # lives in Theme 3 VRAM $94C0-$94FF (in Theme 0 that range holds Boulder/Warp halves).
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

        # Collapse death pose ($64/$66) & Exit Door rising pose ($60/$62)
        dsheet = np.zeros((16, 16, 4), dtype=np.uint8)
        dsheet[0:8, 0:8] = v.decode_tile(0x8000 + 0x64 * 16, 0xE4, True)
        dsheet[8:16, 0:8] = v.decode_tile(0x8000 + 0x65 * 16, 0xE4, True)
        dsheet[0:8, 8:16] = v.decode_tile(0x8000 + 0x66 * 16, 0xE4, True)
        dsheet[8:16, 8:16] = v.decode_tile(0x8000 + 0x67 * 16, 0xE4, True)
        save_webp(Image.fromarray(dsheet, mode="RGBA"), ASSETS_OUT / f"hero_{avatar}_death.webp")

        rsheet = np.zeros((16, 16, 4), dtype=np.uint8)
        rsheet[0:8, 0:8] = v.decode_tile(0x8000 + 0x60 * 16, 0xE4, True)
        rsheet[8:16, 0:8] = v.decode_tile(0x8000 + 0x61 * 16, 0xE4, True)
        rsheet[0:8, 8:16] = v.decode_tile(0x8000 + 0x62 * 16, 0xE4, True)
        rsheet[8:16, 8:16] = v.decode_tile(0x8000 + 0x63 * 16, 0xE4, True)
        save_webp(Image.fromarray(rsheet, mode="RGBA"), ASSETS_OUT / f"hero_{avatar}_rise.webp")

    # 7b. Flying Out of the Dungeon Sky Cutscene (Bank 4 $4000/$592D/$402A/$4030 + Bank 3 $6D4D)
    v.clear()
    v.exec_cmd_stream(4, 0x4000)
    v.decompress_rle_with_dest(4, 0x592D)
    # Repeat $9800..$983F 15 times (Call_001_6aad_RepeatBgMapBlock)
    row_block = bytes(v.vram[0x1800 : 0x1840])
    for ri in range(15):
        v.write(0x9840 + ri * 0x40, row_block)
    save_webp(v.render_bg_screen(0xE4), ASSETS_OUT / "sky_bg.webp")

    sky_oam = banks[3][0x6D4D - 0x4000 : 0x6D4D - 0x4000 + 32]
    for av in (0, 1):
        v.clear()
        v.exec_cmd_stream(4, 0x402A if av == 0 else 0x4030)
        shero = np.zeros((32, 16, 4), dtype=np.uint8)
        v.composite_oam_8x16(shero, sky_oam, obp0=0xE4, obp1=0xD0, ox=72, oy=48)
        save_webp(Image.fromarray(shero, mode="RGBA"), ASSETS_OUT / f"sky_hero_{av}.webp")

    # 7c. Authentic 18-sprite QUEST CLEAR Banner (Bank 4 $400C + Bank 5 $7EED) + QC Hero + Props + Trophy Table
    v.clear()
    v.exec_cmd_stream(4, 0x400C)
    banner_oam = banks[5][0x7EED - 0x4000 : 0x7EED - 0x4000 + 72]
    banner_img = np.zeros((48, 48, 4), dtype=np.uint8)
    v.composite_oam_8x16(banner_img, banner_oam, obp0=0xE4, obp1=0xE0, ox=104, oy=8)
    save_webp(Image.fromarray(banner_img, mode="RGBA"), ASSETS_OUT / "quest_clear_banner.webp")

    # Quest Clear Hero (4 poses x 16x16 = 64x16: $40 fall, $44 land, $48/$4C celebrate)
    for av in (0, 1):
        v.clear()
        v.exec_cmd_stream(4, 0x4036 if av == 0 else 0x403C)
        qch = np.zeros((16, 4 * 16, 4), dtype=np.uint8)
        for fi, bt in enumerate((0x40, 0x44, 0x48, 0x4C)):
            qch[0:8, fi * 16 : fi * 16 + 8] = v.decode_tile(0x8000 + (bt + 0) * 16, 0xE4, True)
            qch[8:16, fi * 16 : fi * 16 + 8] = v.decode_tile(0x8000 + (bt + 1) * 16, 0xE4, True)
            qch[0:8, fi * 16 + 8 : fi * 16 + 16] = v.decode_tile(0x8000 + (bt + 2) * 16, 0xE4, True)
            qch[8:16, fi * 16 + 8 : fi * 16 + 16] = v.decode_tile(0x8000 + (bt + 3) * 16, 0xE4, True)
        save_webp(Image.fromarray(qch, mode="RGBA"), ASSETS_OUT / f"qc_hero_{av}.webp")

    # Quest Clear Props (64x16: Q2 Gold Bag, Q2 Gold Coin, Q4 Fairy flap 0, Q4 Fairy flap 1)
    v.clear()
    v.exec_cmd_stream(4, 0x4042)
    v.exec_cmd_stream(5, 0x4044)
    qc_props = np.zeros((16, 4 * 16, 4), dtype=np.uint8)
    qc_props[:, 0:16] = v.render_metatile((0x70, 0x72, 0x71, 0x73), 0xE4)
    qc_props[:, 16:32] = v.render_metatile((0x76, 0x78, 0x77, 0x79), 0xE4)
    for fi, bt in enumerate((0x60, 0x64)):
        x0 = 32 + fi * 16
        qc_props[0:8, x0 : x0 + 8] = v.decode_tile(0x8000 + (bt + 0) * 16, 0xE0, True)
        qc_props[8:16, x0 : x0 + 8] = v.decode_tile(0x8000 + (bt + 1) * 16, 0xE0, True)
        qc_props[0:8, x0 + 8 : x0 + 16] = v.decode_tile(0x8000 + (bt + 2) * 16, 0xE0, True)
        qc_props[8:16, x0 + 8 : x0 + 16] = v.decode_tile(0x8000 + (bt + 3) * 16, 0xE0, True)
    save_webp(Image.fromarray(qc_props, mode="RGBA"), ASSETS_OUT / "qc_props.webp")

    # Q1 Monster Trophy BCD weight/height tables (Bank 3 $6BC5 base3[26], $6C13 off2[32])
    b3 = banks[3]
    trophy_base = {}
    for cid in range(2, 28):
        bo = (0x6BC5 - 0x4000) + (cid - 2) * 3
        trophy_base[str(cid)] = [b3[bo], b3[bo + 1], b3[bo + 2]]
    trophy_off = []
    for idx in range(32):
        oo = (0x6C13 - 0x4000) + idx * 2
        trophy_off.append([b3[oo], b3[oo + 1]])
    (ASSETS_OUT / "monster_trophies.json").write_text(
        json.dumps({"base": trophy_base, "off": trophy_off}, indent=2), encoding="utf-8"
    )

    # 7d. Authentic Result Certificate Screen WITH Girl Character Art (Bank 4 $4077 + $6BA3 + $6C6B/$6CB2 + Bank 3 $6FE5)
    cert_oam_all = b3[0x6FE5 - 0x4000 : 0x6FE5 - 0x4000 + 0x6C]
    cert_text_oam = cert_oam_all[4 * 4 : 19 * 4]  # Slots 4..18: "has cleared / level  !"
    for is_ms, fname in ((False, "cert_bg.webp"), (True, "cert_bg_ms.webp")):
        v.clear()
        # Preserve 8x16 EN font in $8800 (carried over from Quest Clear VRAM on GB) so OAM slots 4..18 draw!
        v.exec_cmd_stream(2, 0x44A0)
        v.decompress_rle(6, 0x8540, 0x45C4)
        v.exec_cmd_stream(4, 0x4077)
        v.decompress_rle_with_dest(4, 0x6BA3)
        v.decompress_rle_with_dest(4, 0x6CB2 if is_ms else 0x6C6B)
        cimg = np.asarray(v.render_bg_screen(0xE4)).copy()
        if not is_ms:
            v.overlay_window(cimg, wy=0x70, wx=7, palette=0xE4)
        v.composite_oam_8x16(cimg, cert_text_oam, obp0=0xE4, obp1=0xD0)
        save_webp(Image.fromarray(cimg, mode="RGBA"), ASSETS_OUT / fname)
        if not is_ms:
            # 3 talking mouth/eye animation frames ($20, $22, $24 -> 24x16) at scr=(120, 72)
            mouth = np.zeros((16, 24, 4), dtype=np.uint8)
            for mi, mt in enumerate((0x20, 0x22, 0x24)):
                mouth[0:8, mi * 8 : mi * 8 + 8] = v.decode_tile(0x8000 + mt * 16, 0xE4, True)
                mouth[8:16, mi * 8 : mi * 8 + 8] = v.decode_tile(0x8000 + (mt + 1) * 16, 0xE4, True)
            save_webp(Image.fromarray(mouth, mode="RGBA"), ASSETS_OUT / "cert_mouth.webp")

    # 7e. L6 / L10 Crest Shrine + 5 Quest Crests (Bank 4 $4082/$4088 + $6CF5 + $6DE0)
    for lvl in (6, 10):
        v.clear()
        v.exec_cmd_stream(4, 0x4082)
        if lvl == 10:
            v.exec_cmd_stream(4, 0x4088)
        v.decompress_rle_with_dest(4, 0x6CF5)
        v.decompress_rle_with_dest(4, 0x6DE0)
        simg = np.asarray(v.render_bg_screen(0xE4)).copy()
        save_webp(Image.fromarray(simg, mode="RGBA"), ASSETS_OUT / f"shrine_bg_{lvl}.webp")
        if lvl == 10:
            crest_quads = [
                (0x54, 0x56, 0x55, 0x57),  # Q1 Monster
                (0x50, 0x52, 0x51, 0x53),  # Q2 Gold
                (0x58, 0x5A, 0x59, 0x5B),  # Q3 Orb
                (0x5C, 0x5E, 0x5D, 0x5F),  # Q4 Fairy
                (0x60, 0x62, 0x61, 0x63),  # L10 Master Center
            ]
            cs = np.zeros((16, 5 * 16, 4), dtype=np.uint8)
            for ci, q in enumerate(crest_quads):
                cs[:, ci * 16 : (ci + 1) * 16] = v.render_metatile(q, 0xE4)
            save_webp(Image.fromarray(cs, mode="RGBA"), ASSETS_OUT / "shrine_crests.webp")

    # 7f. 4 Attract-Mode Story Poem Slides (Bank 5 $6F98..$6FAA / $7CCE..$7DA0 + Bank 6 $4AAE + Bank 3 OAM)
    attract_descs = [
        (0x6F98, 0x7CCE, 0x6C69, 0x40),
        (0x6F9E, 0x7CFF, 0x6CA9, 0x3C),
        (0x6FA4, 0x7D43, 0x6CE5, 0x34),
        (0x6FAA, 0x7DA0, 0x6D19, 0x34),
    ]
    v.clear()
    for si, (cmd_a, rle_a, oam_a, oam_l) in enumerate(attract_descs):
        if si == 0:
            v.clear()
            v.exec_cmd_stream(6, 0x4AAE)
        else:
            v.vram[0x1800:0x1C00] = b"\x00" * 0x400
        v.exec_cmd_stream(5, cmd_a)
        v.decompress_rle_with_dest(5, rle_a)
        aim = np.asarray(v.render_bg_screen(0xA4)).copy()
        v.composite_oam_8x16(aim, b3[oam_a - 0x4000 : oam_a - 0x4000 + oam_l], obp0=0xA4, obp1=0x00)
        save_webp(Image.fromarray(aim, mode="RGBA"), ASSETS_OUT / f"attract_{si}.webp")

    # 7g. 4-Frame Shimmering Dark Fog Metatile (Bank 7 $7F8F has 2B $D800 dest header -> payload @ $7F91!)
    fog_raw, _ = ga.decompress_rle(banks[7], (0x7F8F + 2) - 0x4000)
    fog_sheet = np.zeros((16, 4 * 16, 4), dtype=np.uint8)
    for fi in range(4):
        t = decode_2bpp_tile_bytes(fog_raw, fi, 0xE4, False)
        fog_sheet[0:8, fi * 16 : fi * 16 + 8] = t
        fog_sheet[0:8, fi * 16 + 8 : fi * 16 + 16] = t
        fog_sheet[8:16, fi * 16 : fi * 16 + 8] = t
        fog_sheet[8:16, fi * 16 + 8 : fi * 16 + 16] = t
    save_webp(Image.fromarray(fog_sheet, mode="RGBA"), ASSETS_OUT / "anim_fog.webp")

    # 7h. Authentic 30 Hz Animated Dungeon BG Tiles per Theme (Water, Lava, Flickering Torches/Crystals)
    # 5 animated metatile IDs [0x13, 0x18, 0x19, 0x1A, 0x1B] x 8 frames x 4 themes = 80x512 strip
    ANIM_MIDS = (0x13, 0x18, 0x19, 0x1A, 0x1B)
    PULSE_OFF = (0x00, 0x10, 0x00, 0x10, 0x00, 0x10, 0x20, 0x10)
    theme_anim_sheet = np.zeros((4 * 8 * 16, len(ANIM_MIDS) * 16, 4), dtype=np.uint8)
    b7 = banks[7]

    def load_b7_d700(mode_id: int) -> bytes:
        poff = (0x7CEF - 0x4000) + (mode_id << 1)
        src_a = b7[poff] | (b7[poff + 1] << 8)
        raw, _ = ga.decompress_rle(b7, src_a - 0x4000)
        return raw

    for tid in range(4):
        v.clear()
        v.exec_cmd_stream(6, 0x400B)
        v.exec_cmd_stream(6, 0x4AB5)
        v.exec_cmd_stream(5, 0x4018)
        v.exec_cmd_stream(5, 0x4038)
        v.exec_cmd_stream(5, theme_cmds[tid])
        base_vram = bytes(v.vram)
        tp_off = (0x63E0 - 0x4000) + tid * 2
        theme_ptr = b2[tp_off] | (b2[tp_off + 1] << 8)
        # Pre-load Bank 7 animation streams used in this theme
        if tid == 0:
            d_w, d_l, d_t = load_b7_d700(1), load_b7_d700(5), load_b7_d700(6)
        elif tid == 1:
            d_w, d_t = load_b7_d700(2), load_b7_d700(7)
        elif tid == 2:
            d_l, d_t = load_b7_d700(4), load_b7_d700(8)
        else:
            d_l, d_t = load_b7_d700(3), load_b7_d700(9)
            rot_9400 = bytearray(base_vram[0x1400:0x1410])

        for fi in range(8):
            v.vram[:] = base_vram
            if tid == 0:
                wo = ((-fi) & 7) << 1
                v.write(0x9310, d_w[wo : wo + 16])
                v.write(0x9320, d_w[0x20 + wo : 0x30 + wo])
                lo = fi << 4
                v.write(0x9400, d_l[lo : lo + 16])
                v.write(0x9410, d_l[0x80 + lo : 0x90 + lo])
                to = PULSE_OFF[fi]
                v.write(0x9480, d_t[to : to + 16])
            elif tid == 1:
                wo = ((-fi) & 7) << 1
                v.write(0x9290, d_w[wo : wo + 16])
                v.write(0x92A0, d_w[0x20 + wo : 0x30 + wo])
                to = PULSE_OFF[fi]
                v.write(0x9310, d_t[to : to + 16])
            elif tid == 2:
                lo = (fi & 3) << 4
                v.write(0x93F0, d_l[lo : lo + 16])
                to = PULSE_OFF[fi]
                v.write(0x94F0, d_t[to : to + 16])
            else:
                lo = (fi & 3) << 4
                v.write(0x93F0, d_l[lo : lo + 16])
                if fi > 0:
                    for k in range(16):
                        rot_9400[k] = ((rot_9400[k] << 1) | (rot_9400[k] >> 7)) & 0xFF
                v.write(0x9400, bytes(rot_9400))
                to = PULSE_OFF[fi]
                v.write(0x9500, d_t[to : to + 16])

            y0 = (tid * 8 + fi) * 16
            for mi, mid in enumerate(ANIM_MIDS):
                qoff = (theme_ptr - 0x4000) + mid * 4
                q = (b2[qoff], b2[qoff + 1], b2[qoff + 2], b2[qoff + 3])
                theme_anim_sheet[y0 : y0 + 16, mi * 16 : (mi + 1) * 16] = v.render_metatile(q, 0xE4)
    save_webp(Image.fromarray(theme_anim_sheet, mode="RGBA"), ASSETS_OUT / "theme_anim.webp")

    # 7i. Authentic Dungeon OAM Sprites (Overhead Bubbles, 4-Corner Brackets, Dark Eyes, Combat/Spell VFX, HUD Icons)
    v.clear()
    v.exec_cmd_stream(6, 0x400B)
    v.exec_cmd_stream(6, 0x4AB5)
    v.exec_cmd_stream(5, 0x4018)
    v.exec_cmd_stream(5, 0x4038)
    hud_rle_addr = v._u16(5, 0x4054 + 2)
    v.decompress_rle(5, 0x8800, hud_rle_addr)

    def decode_16x16_oam(vram_obj: GbVram, base_t: int, pal: int = 0xD0, trans: bool = True) -> np.ndarray:
        out = np.zeros((16, 16, 4), dtype=np.uint8)
        out[0:8, 0:8]   = vram_obj.decode_tile(0x8000 + (base_t + 0) * 16, pal, trans)
        out[8:16, 0:8]  = vram_obj.decode_tile(0x8000 + (base_t + 1) * 16, pal, trans)
        out[0:8, 8:16]  = vram_obj.decode_tile(0x8000 + (base_t + 2) * 16, pal, trans)
        out[8:16, 8:16] = vram_obj.decode_tile(0x8000 + (base_t + 3) * 16, pal, trans)
        return out

    # Overhead speech bubbles (96x16): 0=secret(?), 1=trap(!!), 2=crack(jump), 3=orb, 4=sword, 5=shield
    bubbles = np.zeros((16, 6 * 16, 4), dtype=np.uint8)
    for bi, bt in enumerate((0x42, 0x56, 0x5A)):
        bubbles[:, bi * 16 : (bi + 1) * 16] = decode_16x16_oam(v, bt, 0xD0, True)
    v_orb = GbVram(banks)
    v_orb.exec_cmd_stream(5, 0x4076)
    for bi, bt in enumerate((0x70, 0x74, 0x78)):
        bubbles[:, (3 + bi) * 16 : (4 + bi) * 16] = decode_16x16_oam(v_orb, bt, 0xD0, True)
    save_webp(Image.fromarray(bubbles, mode="RGBA"), ASSETS_OUT / "dungeon_bubbles.webp")

    # 4-Corner Target / Aim / Monster-Windup Brackets (64x16 = 8 x 8x16: 4 dark 0x2C + 4 light 0x2E)
    brackets = np.zeros((16, 8 * 8, 4), dtype=np.uint8)
    for pi, (bt, pal) in enumerate(((0x2C, 0xE4), (0x2E, 0xD0))):
        spr = np.vstack([
            v.decode_tile(0x8000 + bt * 16, pal, True),
            v.decode_tile(0x8000 + (bt + 1) * 16, pal, True),
        ])
        for ci, flip_m in enumerate((0, 1, 2, 3)):  # 0=TL, 1=TR(H), 2=BL(V), 3=BR(HV)
            s = spr.copy()
            if flip_m & 1:
                s = s[:, ::-1, :]
            if flip_m & 2:
                s = s[::-1, :, :]
            x0 = (pi * 4 + ci) * 8
            brackets[:, x0 : x0 + 8] = s
    save_webp(Image.fromarray(brackets, mode="RGBA"), ASSETS_OUT / "dungeon_brackets.webp")

    # Dark-room Glowing Monster Eyes (144x16 = 9 exact DARK_EYE_OAM_0..3 cell entries)
    dark_eye_defs = (
        (0x8C, 0x10, 0x8C, 0x30),  # 0: 1x1 center
        (0x4A, 0x10, 0x4A, 0x30),  # 1: 1x2 bottom
        (0x48, 0x10, 0x48, 0x30),  # 2: 1x2 top
        (0x8C, 0x30, 0x46, 0x00),  # 3: 2x1 right
        (0x46, 0x00, 0x8C, 0x10),  # 4: 2x1 left
        (0x4A, 0x30, 0x46, 0x00),  # 5: 2x2 bottom-right
        (0x46, 0x00, 0x4A, 0x10),  # 6: 2x2 bottom-left
        (0x48, 0x30, 0x46, 0x00),  # 7: 2x2 top-right
        (0x46, 0x00, 0x48, 0x10),  # 8: 2x2 top-left
    )
    dark_eyes = np.zeros((16, 9 * 16, 4), dtype=np.uint8)
    for ei, (lt, la, rt, ra) in enumerate(dark_eye_defs):
        cell = np.zeros((16, 16, 4), dtype=np.uint8)
        oam_e = bytes([16, 8, lt, la, 16, 16, rt, ra])
        v.composite_oam_8x16(cell, oam_e, obp0=0xE4, obp1=0xD0, ox=0, oy=0)
        dark_eyes[:, ei * 16 : (ei + 1) * 16] = cell
    save_webp(Image.fromarray(dark_eyes, mode="RGBA"), ASSETS_OUT / "dark_eyes.webp")

    # Melee Sword Slash (32x16: normal + H-flipped crit)
    slash_s = np.zeros((16, 32, 4), dtype=np.uint8)
    sl0 = decode_16x16_oam(v, 0x28, 0xD0, True)
    slash_s[:, 0:16] = sl0
    slash_s[:, 16:32] = sl0[:, ::-1, :]
    save_webp(Image.fromarray(slash_s, mode="RGBA"), ASSETS_OUT / "vfx_slash.webp")

    # Bottom HUD Status Icons (48x16: 0=hero face 0x8E, 1=monster turn 0x92, 2=poison skull 0x96)
    hud_ic = np.zeros((16, 3 * 16, 4), dtype=np.uint8)
    for hi, ht in enumerate((0x8E, 0x92, 0x96)):
        hud_ic[:, hi * 16 : (hi + 1) * 16] = decode_16x16_oam(v, ht, 0xE4, False)
    save_webp(Image.fromarray(hud_ic, mode="RGBA"), ASSETS_OUT / "hud_icons.webp")

    # Fire Spell Roaring Flame (32x32: normal + H-flipped 16x32 from Bank 5 $405E)
    v_fx = GbVram(banks)
    v_fx.exec_cmd_stream(5, 0x405E)
    fire_s = np.zeros((32, 32, 4), dtype=np.uint8)
    f0 = np.vstack([decode_16x16_oam(v_fx, 0x70, 0xD0, True), decode_16x16_oam(v_fx, 0x74, 0xD0, True)])
    fire_s[:, 0:16] = f0
    fire_s[:, 16:32] = f0[:, ::-1, :]
    save_webp(Image.fromarray(fire_s, mode="RGBA"), ASSETS_OUT / "vfx_fire.webp")

    # Faigaa 10-Sprite 2x2 Inferno (64x48: normal + H-flipped 32x48 from Bank 5 $4070)
    v_fx.clear()
    v_fx.exec_cmd_stream(5, 0x4070)
    faigaa_spr = (
        (0, 8, 0x70, 0x10), (0, 16, 0x72, 0x10),
        (16, 0, 0x74, 0x10), (16, 8, 0x76, 0x10), (16, 16, 0x78, 0x10), (16, 24, 0x74, 0x30),
        (32, 0, 0x7A, 0x10), (32, 8, 0x7C, 0x10), (32, 16, 0x7C, 0x30), (32, 24, 0x7A, 0x30),
    )
    oam_fg = bytearray()
    for dy, dx, st, sa in faigaa_spr:
        oam_fg.extend((16 + dy, 8 + dx, st, sa))
    fg0 = np.zeros((48, 32, 4), dtype=np.uint8)
    v_fx.composite_oam_8x16(fg0, bytes(oam_fg), obp0=0xE4, obp1=0xD0, ox=0, oy=0)
    faigaa_s = np.zeros((48, 64, 4), dtype=np.uint8)
    faigaa_s[:, 0:32] = fg0
    faigaa_s[:, 32:64] = fg0[:, ::-1, :]
    save_webp(Image.fromarray(faigaa_s, mode="RGBA"), ASSETS_OUT / "vfx_faigaa.webp")

    # Change Cloud Poof (0..1) & Fairy/Monster Vanish Starburst (2..5) (96x16)
    poof_s = np.zeros((16, 6 * 16, 4), dtype=np.uint8)
    v_fx.clear()
    v_fx.exec_cmd_stream(5, 0x4064)
    poof_s[:, 0:16] = decode_16x16_oam(v_fx, 0x74, 0xD0, True)
    poof_s[:, 16:32] = decode_16x16_oam(v_fx, 0x70, 0xD0, True)
    v_fx.clear()
    v_fx.exec_cmd_stream(5, 0x406A)
    for fi, pt in enumerate((0x76, 0x74, 0x72, 0x70)):
        cell = np.zeros((16, 16, 4), dtype=np.uint8)
        oam_p = bytes([16, 8, pt, 0x10, 16, 16, pt, 0x30])
        v_fx.composite_oam_8x16(cell, oam_p, obp0=0xE4, obp1=0xD0, ox=0, oy=0)
        poof_s[:, (2 + fi) * 16 : (3 + fi) * 16] = cell
    save_webp(Image.fromarray(poof_s, mode="RGBA"), ASSETS_OUT / "vfx_poof.webp")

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
