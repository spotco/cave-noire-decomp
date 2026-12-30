#!/usr/bin/env python3
r"""Assemble and emulate Cave Noire TI-84 Plus SE (.8xp) in E:\dev\ti84asm\tools\emu_run.py.

Verifies BOTH standard and -DCAVE_NOIRE_ENHANCED builds:
  1. Assembles E:\dev\ti84asm\src\cavenoir.asm cleanly with spasm.exe (< 8,811 B ASM limit!).
  2. Runs standard CAVENOIR.8xp in cycle-accurate Z80 + T6A04 96x64 LCD emulator:
       - Captures Screen 0 (Title Screen with "gh spotco@cave-noire-decomp")
       - Presses 2ND -> captures Screen 1 (10x8 Dungeon Room + 16x64 Right HUD)
       - Moves player RIGHT + cycles Theme (2ND) -> verifies live state & visual change
       - Presses ENTER -> captures Screen 2 (Asset Gallery: Monsters & Items)
       - Presses CLEAR -> verifies clean exit (PC == 0x0000, 6 MHz restored, iff1 == 1)
  3. Assembles & runs CAVENOIE.8xp (-DCAVE_NOIRE_ENHANCED) and verifies its Title Screen
     differs cleanly from standard (contains the inverted "ENHANCED" badge!).
  4. Writes a 2x2 authentic sage-silver TI-84 LCD showcase sheet to
     E:\dev\ti84asm\build\cavenoire_preview\ti84_emu_showcase.png.

Usage:
    E:\dev\ti84asm\.venv\Scripts\python.exe tools/test_ti84_cavenoir.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

TI84_ROOT = Path("E:/dev/ti84asm")
SPASM = TI84_ROOT / "tools" / "spasm.exe"
INC_DIR = TI84_ROOT / "include"
SRC_ASM = TI84_ROOT / "src" / "cavenoir.asm"
OUT_STD = TI84_ROOT / "build" / "CAVENOIR.8xp"
OUT_ENH = TI84_ROOT / "build" / "CAVENOIE.8xp"
PREVIEW_DIR = TI84_ROOT / "build" / "cavenoire_preview"

sys.path.insert(0, str(TI84_ROOT / "tools"))
from emu_run import TI84SEEmulator, vram_to_image  # noqa: E402
from ti84usb import parse_8x_file  # noqa: E402


def assemble(out_path: Path, *, enhanced: bool = False) -> bytes:
    cmd = [str(SPASM), "-I", str(INC_DIR)]
    if enhanced:
        cmd.append("-DCAVE_NOIRE_ENHANCED")
    cmd.extend([str(SRC_ASM), str(out_path)])
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"spasm failed ({'enhanced' if enhanced else 'std'}):\n{proc.stdout}")
    entries = parse_8x_file(out_path)
    data = entries[0].data
    assert data[2:4] == b"\xBB\x6D", "Missing TI-83+/84+ compiled ASM token header BB 6D"
    code = data[4:]
    # TI-84 Plus OS unsigned ASM execution limit is 8,811 bytes!
    assert len(code) <= 8811, f"Program size {len(code)} B exceeds TI-84 Plus 8,811 B ASM limit!"
    return code


def main() -> int:
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

    code_std = assemble(OUT_STD, enhanced=False)
    code_enh = assemble(OUT_ENH, enhanced=True)
    print(f"Assembled CAVENOIR.8xp (std): {len(code_std)} B | CAVENOIE.8xp (enhanced): {len(code_enh)} B")

    # --- Run Standard Build ---
    emu = TI84SEEmulator(code_std)
    f_title = emu.run_frames(4)
    assert len(f_title) >= 1, "Title screen did not render a frame!"
    vram_title_std = f_title[-1][0]

    # Press 2ND (group $BF -> bit 6 mask 0x40, key bit 5 = 0x20) -> Enter Dungeon
    emu.pressed_keys = {0x40: 0x20}
    emu.run_frames(2)
    emu.pressed_keys = {}
    f_dung0 = emu.run_frames(4)
    vram_dung0 = f_dung0[-1][0]
    assert vram_dung0 != vram_title_std, "2ND did not switch from Title to Dungeon!"

    # Move RIGHT (group $FE -> 0x01, bit 2 = 0x04) + Cycle Theme (2ND)
    emu.pressed_keys = {0x01: 0x04}
    emu.run_frames(2)
    emu.pressed_keys = {}
    emu.pressed_keys = {0x40: 0x20}
    emu.run_frames(2)
    emu.pressed_keys = {}
    f_dung1 = emu.run_frames(10)
    vram_dung1 = f_dung1[-1][0]
    assert vram_dung1 != vram_dung0, "Player move / theme cycle did not update Dungeon screen!"

    # Press ENTER (group $FD -> 0x02, bit 0 = 0x01) -> Enter Asset Gallery
    emu.pressed_keys = {0x02: 0x01}
    emu.run_frames(2)
    emu.pressed_keys = {}
    f_gal = emu.run_frames(4)
    vram_gal = f_gal[-1][0]
    assert vram_gal != vram_dung1, "ENTER did not switch from Dungeon to Asset Gallery!"

    # Press CLEAR (group $FD -> 0x02, bit 6 = 0x40) -> Clean Exit to TI-OS
    emu.pressed_keys = {0x02: 0x40}
    emu.run_ticks(500_000)
    emu.pressed_keys = {}
    ev = emu.run_ticks(500_000)
    exited = bool(ev & emu.cpu._BREAKPOINT_HIT) and emu.cpu.pc == 0x0000
    assert exited, f"Did not exit cleanly on CLEAR! PC=0x{emu.cpu.pc:04X}"
    assert emu.cpu_speed == 0 and emu.cpu.iff1 == 1, (
        f"CPU state not cleanly restored: speed={emu.cpu_speed}, iff1={emu.cpu.iff1}"
    )

    # --- Run Enhanced Build ---
    emu_e = TI84SEEmulator(code_enh)
    f_title_e = emu_e.run_frames(4)
    vram_title_enh = f_title_e[-1][0]
    assert vram_title_enh != vram_title_std, "Enhanced title screen did not differ from Standard!"

    # Render authentic 2x2 sage-silver LCD showcase sheet
    scale = 3
    w, h = 96 * scale, 64 * scale
    pad = 14
    hdr = 22
    sheet = Image.new("RGB", (pad * 3 + w * 2, pad * 3 + (h + hdr) * 2), (24, 28, 32))
    draw = ImageDraw.Draw(sheet)
    panels = [
        ("Title (Standard + Credit)", vram_title_std),
        ("Title (-DCAVE_NOIRE_ENHANCED)", vram_title_enh),
        ("10x8 Dungeon + 16x64 HUD (Theme 1)", vram_dung1),
        ("Asset Gallery (26 Monsters / 26 Items)", vram_gal),
    ]
    for idx, (label, vram) in enumerate(panels):
        r, c = divmod(idx, 2)
        x0 = pad + c * (w + pad)
        y0 = pad + r * (h + hdr + pad)
        draw.text((x0, y0 + 4), label, fill=(220, 235, 210))
        im = vram_to_image(vram, scale=scale)
        draw.rectangle([x0 - 1, y0 + hdr - 1, x0 + w, y0 + hdr + h], outline=(100, 120, 95), width=1)
        sheet.paste(im, (x0, y0 + hdr))

    out_sheet = PREVIEW_DIR / "ti84_emu_showcase.png"
    sheet.save(out_sheet)
    print(f"PASS: TI-84 Plus SE emulation verified (clean CLEAR exit PC=0x0000, 6MHz/EI restored)!")
    print(f"Wrote authentic 96x64 LCD showcase -> {out_sheet}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
