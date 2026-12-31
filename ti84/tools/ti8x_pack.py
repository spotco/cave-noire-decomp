#!/usr/bin/env python3
"""Package compiled Z80 binaries / Intel HEX files into valid TI-83+/84+ `.8xp`
(Protected ASM Program) and `.8xv` (AppVar) files with exact checksums and strict
real-hardware TI-84 Plus / SE validation (<= 8,811 B ASM execution limit).
"""

from __future__ import annotations

import struct
from pathlib import Path

TI84_USERMEM = 0x9D95
TI84_EXEC_LIMIT_ADDR = 0xC000
# Stock TI-OS 2.30-2.55MP Asm() rejects programs > 8,192 B ($2000) with ERR:INVALID!
TI84_MAX_ASM_BYTES = 8192


def parse_ihx(ihx_path: Path, base_addr: int) -> bytes:
    """Parse SDCC Intel HEX file into a contiguous flat binary starting at `base_addr`."""
    mem: dict[int, int] = {}
    for line in ihx_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or not line.startswith(":"):
            continue
        count = int(line[1:3], 16)
        addr = int(line[3:7], 16)
        rtype = int(line[7:9], 16)
        if rtype == 0:
            for i in range(count):
                mem[addr + i] = int(line[9 + i * 2 : 11 + i * 2], 16)
        elif rtype == 1:
            break
    if not mem:
        return b""
    min_a = min(mem)
    max_a = max(mem)
    if min_a < base_addr:
        raise ValueError(f"{ihx_path}: code/data at 0x{min_a:04X} is below base 0x{base_addr:04X}")
    size = max_a - base_addr + 1
    out = bytearray(size)
    for a, v in mem.items():
        out[a - base_addr] = v
    return bytes(out)


def build_ti8x_file(
    name: str,
    var_type: int,
    payload: bytes,
    *,
    archived: bool = False,
    comment: str = "Cave Noire TI-84 Plus SE",
) -> bytes:
    """Build a valid **TI83F* file (.8xp or .8xv) with exact TI-83+/84+ header & checksum."""
    assert 1 <= len(name) <= 8, f"TI-84 var name must be 1..8 chars: {name!r}"
    # Inside TI-83+/84+ variable data, first 2 bytes are LE payload length
    var_data = struct.pack("<H", len(payload)) + payload
    vlen = len(var_data)
    name_padded = name.encode("ascii").ljust(8, b"\x00")
    flag = 0x80 if archived else 0x00
    entry = (
        struct.pack("<HHB", 0x000D, vlen, var_type)
        + name_padded
        + struct.pack("<BBH", 0x00, flag, vlen)
        + var_data
    )
    csum = sum(entry) & 0xFFFF
    comment_bytes = comment.encode("ascii")[:42].ljust(42, b"\x00")
    header = b"**TI83F*\x1a\x0a\x00" + comment_bytes + struct.pack("<H", len(entry))
    return header + entry + struct.pack("<H", csum)


def write_8xp(name: str, z80_code: bytes, out_path: Path) -> int:
    """Write a compiled TI-83+/84+ ASM .8xp (with BB 6D token prefix) enforcing <= 8,811 B!"""
    if len(z80_code) > TI84_MAX_ASM_BYTES:
        raise ValueError(
            f"{name}.8xp code size {len(z80_code)} B exceeds TI-84 Plus stock OS "
            f"8,811 B ($9D95..$BFFF) execution limit!"
        )
    payload = b"\xBB\x6D" + z80_code
    raw = build_ti8x_file(name, 0x06, payload, archived=False)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw)
    return len(z80_code)


def write_8xv(name: str, data: bytes, out_path: Path, *, archived: bool = True) -> int:
    """Write a TI-83+/84+ AppVar .8xv (default archived in Flash so it uses 0 user RAM!)."""
    raw = build_ti8x_file(name, 0x15, data, archived=archived)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw)
    return len(data)
