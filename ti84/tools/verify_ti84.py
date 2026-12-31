#!/usr/bin/env python3
"""End-to-end verification of the Cave Noire TI-84 toolchain & .8xp scene previewer.

1. Resolves local spotco/ti84asm toolchain via ti84_paths.py
2. Compiles ti84/assets/ PNGs -> ti84/gen/*.inc via build_assets.py
3. Assembles ti84/src/preview.asm -> ti84/build/CAVEN84.8xp via spasm.exe (< 8,811 B limit!)
4. Emulates CAVEN84.8xp in ti84asm's cycle-accurate Z80 + T6A04 LCD emulator:
     - Captures all 10 screens by pressing RIGHT
     - Verifies each screen matches its exact 96x64 source PNG bit-for-bit!
     - Verifies clean CLEAR exit (PC == 0x0000, 6 MHz restored, iff1 == 1)
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
TI84_DIR = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))

from build_assets import build_all, pack_1bpp_png  # noqa: E402
from ti84_paths import get_toolchain  # noqa: E402


def main() -> int:
    tc = get_toolchain()
    assert tc.spasm_exe.is_file(), f"Missing spasm.exe at {tc.spasm_exe}"
    assert tc.emu_run_py.is_file(), f"Missing emu_run.py at {tc.emu_run_py}"

    manifest = build_all()
    out_8xp = TI84_DIR / "build" / "CAVEN84.8xp"
    out_8xp.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        str(tc.spasm_exe),
        "-I", str(tc.include_dir),
        "-I", str(TI84_DIR / "gen"),
        str(TI84_DIR / "src" / "preview.asm"),
        str(out_8xp),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"spasm.exe failed:\n{proc.stdout}")

    sys.path.insert(0, str(tc.ti84asm_dir / "tools"))
    from emu_run import TI84SEEmulator  # noqa: E402
    from ti84usb import parse_8x_file  # noqa: E402

    entries = parse_8x_file(out_8xp)
    data = entries[0].data
    assert data[2:4] == b"\xBB\x6D", "Missing TI-83+/84+ ASM header BB 6D"
    code = data[4:]
    assert len(code) <= 8811, f"Program size {len(code)} B exceeds TI-84 Plus 8,811 B limit!"

    emu = TI84SEEmulator(code)
    keys = manifest["preview_scenes_included"]
    for idx, key in enumerate(keys):
        if idx > 0:
            emu.pressed_keys = {0x01: 0x04}  # RIGHT
            emu.run_frames(2)
            emu.pressed_keys = {}
        frames = emu.run_frames(2)
        assert frames, f"Scene {idx} ({key}) produced no LCD frame!"
        actual = frames[-1][0]
        expected, _, _ = pack_1bpp_png(TI84_DIR / "build" / "scenes" / f"{key}.png")
        assert actual == expected, f"LCD VRAM mismatch on scene {idx} ({key})!"

    # Clean exit via CLEAR
    emu.pressed_keys = {0x02: 0x40}
    emu.run_ticks(500_000)
    emu.pressed_keys = {}
    ev = emu.run_ticks(500_000)
    exited = bool(ev & emu.cpu._BREAKPOINT_HIT) and emu.cpu.pc == 0x0000
    assert exited, f"Did not exit cleanly on CLEAR! PC=0x{emu.cpu.pc:04X}"
    assert emu.cpu_speed == 0 and emu.cpu.iff1 == 1

    print(
        f"PASS: Built & verified CAVEN84.8xp ({len(code)} B / 8,811 B limit) via {tc.ti84asm_dir}\n"
        f"  - Core sprite/tile ROM budget: {manifest['total_core_sprites_and_tiles_bytes']} bytes\n"
        f"  - Verified {len(keys)}/10 scenes bit-exact on emulated T6A04 96x64 LCD\n"
        f"  - Verified clean CLEAR exit (PC=0x0000, 6 MHz & EI restored)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
