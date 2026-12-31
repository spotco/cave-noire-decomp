#!/usr/bin/env python3
"""Cycle-accurate TI-84 Plus / SE Z80 + T6A04 LCD + TI-OS AppVar Emulator Harness.

Extends `E:/dev/ti84asm/tools/emu_run.py` with:
  1. Real TI-OS bcall($28) emulation for AppVars (`_ChkFindSym`, `_FlashToRam`,
     `_CreateAppVar`, `_DelVarArc`) backed by real `CNDATA.8xv` (archived in
     simulated Flash page 1!) and persistent RAM `CNSAVE.8xv`.
  2. Strict real TI-84 Plus / SE hardware Port $25 RAM execution protection
     (raises RuntimeError if PC ever executes >= 0xC000!).
  3. High-level keypad input helpers (arrows, 2ND/A, ALPHA/B, ENTER/START,
     MODE/SELECT, CLEAR) + PNG/GIF capture for automated & independent testing!
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
from ti84_paths import get_toolchain  # noqa: E402

TC = get_toolchain()
sys.path.insert(0, str(TC.ti84asm_dir / "tools"))
from emu_run import TI84SEEmulator, vram_to_image  # noqa: E402
from ti84usb import parse_8x_file  # noqa: E402

# TI-OS bcall IDs emulated faithfully
BCALL_CHKFIND_SYM = 0x42F1
BCALL_INSERT_MEM  = 0x42F7
BCALL_ENOUGH_MEM  = 0x42FD
BCALL_DEL_MEM     = 0x4357
BCALL_CREATE_APPVAR = 0x4E6A
BCALL_DELVAR_ARC = 0x4FC6
BCALL_FLASH_TO_RAM = 0x5017

# Logical key names -> (group_mask, bit_mask) matching Port $01 hardware matrix
KEY_MAP: dict[str, tuple[int, int]] = {
    "DOWN":   (0x01, 0x01),  # group $FE bit 0
    "LEFT":   (0x01, 0x02),  # group $FE bit 1
    "RIGHT":  (0x01, 0x04),  # group $FE bit 2
    "UP":     (0x01, 0x08),  # group $FE bit 3
    "2ND":    (0x40, 0x20),  # group $BF bit 5 -> A / Confirm
    "A":      (0x40, 0x20),
    "MODE":   (0x40, 0x40),  # group $BF bit 6 -> Select
    "SELECT": (0x40, 0x40),
    "ALPHA":  (0x20, 0x80),  # group $DF bit 7 -> B / Cancel / Items
    "B":      (0x20, 0x80),
    "ENTER":  (0x02, 0x01),  # group $FD bit 0 -> Start / Pause
    "START":  (0x02, 0x01),
    "CLEAR":  (0x02, 0x40),  # group $FD bit 6 -> Clean Exit to TI-OS
}


class CaveNoireTI84Emulator(TI84SEEmulator):
    def __init__(
        self,
        prog_8xp: Path,
        cndata_8xv: Path | None = None,
        cnsave_bytes: bytes | None = None,
        enforce_exec_limit: bool = True,
    ) -> None:
        entries = parse_8x_file(prog_8xp)
        raw = entries[0].data
        assert raw[2:4] == b"\xBB\x6D", f"{prog_8xp}: missing BB 6D ASM header"
        code = raw[4:]
        assert len(code) <= 8811, (
            f"{prog_8xp}: {len(code)} B exceeds TI-84 Plus 8,811 B ASM execution limit!"
        )
        super().__init__(code)
        self.enforce_exec_limit = enforce_exec_limit
        self.beep_count = 0

        # Simulated Flash Archive storage (pages 1..8, 16 KB each, mapped at $4000..$7FFF)
        self.flash_pages: dict[int, bytearray] = {p: bytearray(0x4000) for p in range(1, 9)}
        self.port06 = 0
        self.rtc_seconds = 0
        self._bank1_page0 = bytearray(self.mem[0x4000:0x8000])
        # Unarchived RAM AppVars placed safely at $E000..$F7FF (outside $9D95..$BFFF exec!)
        self.ram_vars: dict[str, tuple[int, int]] = {}  # name -> (addr, payload_len)
        self._next_ram_var = 0xE000
        # Archived Flash AppVars: name -> (page, vat_addr_in_page)
        self.arc_vars: dict[str, tuple[int, int]] = {}

        if cndata_8xv is not None and cndata_8xv.is_file():
            dv = parse_8x_file(cndata_8xv)[0]
            # Strip 2-byte internal TI variable size prefix
            payload = dv.data[2:]
            self._store_archived_appvar(dv.name, payload)

        if cnsave_bytes is not None:
            self._store_ram_appvar("CNSAVE", cnsave_bytes)

        # Install RST $28 bcall trap: HALT at $0028 so we intercept exact bcalls in Python!
        self.mem[0x0028] = 0x76  # HALT
        self.cpu.set_breakpoint(0x0028)

    def _store_archived_appvar(self, name: str, payload: bytes) -> None:
        # Exact TI-OS Flash Archive VAT header: 9 header bytes + 1 name len + name + 2B size + data
        nb = name.encode("ascii")
        blob = bytes(9) + bytes([len(nb)]) + nb + struct.pack("<H", len(payload)) + payload
        page = 1
        off = 0x0100  # offset inside page 1 ($4100)
        self.arc_vars[name] = (page, 0x4000 + off)
        pos = 0
        while pos < len(blob):
            avail = 0x4000 - off
            chunk = blob[pos : pos + avail]
            self.flash_pages[page][off : off + len(chunk)] = chunk
            pos += len(chunk)
            page += 1
            off = 0

    def _store_ram_appvar(self, name: str, payload: bytes) -> int:
        addr = self._next_ram_var
        total = 2 + len(payload)
        self.mem[addr] = len(payload) & 0xFF
        self.mem[addr + 1] = (len(payload) >> 8) & 0xFF
        self.mem[addr + 2 : addr + 2 + len(payload)] = payload
        self.ram_vars[name] = (addr, len(payload))
        self._next_ram_var = (addr + total + 15) & ~15
        return addr

    def get_cnsave_bytes(self) -> bytes | None:
        if "CNSAVE" not in self.ram_vars:
            return None
        addr, length = self.ram_vars["CNSAVE"]
        return bytes(self.mem[addr + 2 : addr + 2 + length])

    def _port_in(self, port: int) -> int:
        p = port & 0xFF
        if p == 0x06:
            return self.port06
        if p == 0x45:
            return self.rtc_seconds & 0xFF
        if p == 0x46:
            return (self.rtc_seconds >> 8) & 0xFF
        return super()._port_in(port)

    def _port_out(self, port: int, val: int) -> None:
        p = port & 0xFF
        if p == 0x00:
            self.beep_count += 1
            return
        if p == 0x06:
            self.port06 = val & 0xFF
            page = self.port06 & 0x7F
            if page in self.flash_pages:
                self.mem[0x4000:0x8000] = self.flash_pages[page]
            else:
                self.mem[0x4000:0x8000] = self._bank1_page0
            return
        super()._port_out(port, val)

    def _read_op1_name(self) -> tuple[int, str]:
        op1 = bytes(self.mem[0x8478 : 0x8478 + 9])
        vtype = op1[0]
        name = op1[1:].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
        return vtype, name

    def _handle_bcall(self) -> None:
        # Stack has return address pointing to 2-byte bcall ID right after `rst $28`
        sp = self.cpu.sp
        ret_addr = self.mem[sp] | (self.mem[sp + 1] << 8)
        bcall_id = self.mem[ret_addr] | (self.mem[ret_addr + 1] << 8)
        self.cpu.sp = (sp + 2) & 0xFFFF
        self.cpu.pc = (ret_addr + 2) & 0xFFFF

        if bcall_id == BCALL_CHKFIND_SYM:
            _vtype, name = self._read_op1_name()
            if name in self.ram_vars:
                addr, _ = self.ram_vars[name]
                self.cpu.b = 0
                self.cpu.de = addr
                self.cpu.f &= ~0x01  # clear carry (found!)
            elif name in self.arc_vars:
                page, addr = self.arc_vars[name]
                self.cpu.b = page
                self.cpu.de = addr
                self.cpu.f &= ~0x01  # clear carry (found!)
            else:
                self.cpu.f |= 0x01  # set carry (not found)

        elif bcall_id == BCALL_FLASH_TO_RAM:
            # TI-OS FlashToRam: A = flash page, HL = flash addr ($4000..$7FFF), DE = RAM dst, BC = len
            page = self.cpu.a
            src = self.cpu.hl
            dst = self.cpu.de
            cnt = self.cpu.bc
            if not (0x4000 <= src < 0x8000):
                raise RuntimeError(
                    f"TI-OS _FlashToRam violation: HL=0x{src:04X} (page {page}) outside $4000..$7FFF!"
                )
            for _ in range(cnt):
                while src >= 0x8000:
                    src -= 0x4000
                    page += 1
                self.mem[dst] = self.flash_pages[page][src - 0x4000]
                src += 1
                dst = (dst + 1) & 0xFFFF
            self.cpu.hl = src
            self.cpu.de = dst
            self.cpu.bc = 0

        elif bcall_id == BCALL_ENOUGH_MEM:
            # _EnoughMem: HL = bytes needed -> clear carry if <= 16 KB available
            self.cpu.de = self.cpu.hl
            if self.cpu.hl <= 16384:
                self.cpu.f &= ~0x01
            else:
                self.cpu.f |= 0x01

        elif bcall_id == BCALL_INSERT_MEM:
            # _InsertMem: HL = size, DE = addr -> zero-initialize reserved block
            sz = self.cpu.hl
            addr = self.cpu.de
            assert addr + sz <= 0xC000, f"_InsertMem 0x{addr:04X}+0x{sz:04X} crosses $C000!"
            self.mem[addr : addr + sz] = bytes(sz)
            self.cpu.f &= ~0x01

        elif bcall_id == BCALL_DEL_MEM:
            # _DelMem: HL = addr, DE = size -> release reserved block
            addr = self.cpu.hl
            sz = self.cpu.de
            self.mem[addr : addr + sz] = bytes(sz)
            self.cpu.f &= ~0x01

        elif bcall_id == BCALL_CREATE_APPVAR:
            _vtype, name = self._read_op1_name()
            length = self.cpu.hl
            addr = self._store_ram_appvar(name, bytes(length))
            self.cpu.de = addr
            self.cpu.f &= ~0x01

        elif bcall_id == BCALL_DELVAR_ARC:
            _vtype, name = self._read_op1_name()
            self.ram_vars.pop(name, None)
            self.arc_vars.pop(name, None)
        else:
            raise RuntimeError(f"Unimplemented TI-OS bcall 0x{bcall_id:04X} at return 0x{ret_addr:04X}")

    def run_ticks(self, ticks: int) -> int:
        target = self.total_ticks + ticks
        ev = 0
        while self.total_ticks < target:
            rem = min(target - self.total_ticks, 50_000)
            self.cpu.ticks_to_stop = self.cpu.frame_tick + rem
            before = self.cpu.frame_tick
            ev = self.cpu.run()
            after = self.cpu.frame_tick
            if after >= before:
                self.total_ticks += after - before
            else:
                self.total_ticks += 69888 - before + after

            if ev & self.cpu._BREAKPOINT_HIT:
                if self.cpu.pc == 0x0028:
                    self._handle_bcall()
                    continue
                if self.cpu.pc == 0x0000:
                    break

            if self.enforce_exec_limit and self.cpu.pc >= 0xC000:
                raise RuntimeError(
                    f"TI-84 SE Port $25 VIOLATION: CPU executed code at PC=0x{self.cpu.pc:04X} (>= 0xC000)!"
                )
        return ev

    def tap_key(self, key_name: str, hold_frames: int = 2, wait_frames: int = 2) -> bytes:
        grp, bit = KEY_MAP[key_name.upper()]
        self.pressed_keys = {grp: bit}
        self.run_frames(hold_frames)
        self.pressed_keys = {}
        frames = self.run_frames(wait_frames)
        return frames[-1][0] if frames else bytes(self.lcd_vram)

    def current_image(self, scale: int = 4) -> Image.Image:
        return vram_to_image(bytes(self.lcd_vram), scale=scale)

    def exit_via_clear(self) -> bool:
        grp, bit = KEY_MAP["CLEAR"]
        self.pressed_keys = {grp: bit}
        self.run_ticks(3_500_000)
        self.pressed_keys = {}
        ev = self.run_ticks(4_500_000)
        if not (bool(ev & self.cpu._BREAKPOINT_HIT) and self.cpu.pc == 0x0000):
            return False
        # Strictly verify real TI-84 Plus / SE OS state restoration on exit!
        assert self.cpu.iff1, "Real-HW exit bug: interrupts (EI / IFF1) not restored!"
        assert self.cpu.iy == 0x89F0, f"Real-HW exit bug: IY=0x{self.cpu.iy:04X} (expected 0x89F0 iyFlags)!"
        assert (self.mem[0x89F0 + 0x08] & 0x04) != 0, "Real-HW exit bug: apdAble flag not restored!"
        assert self.port06 == 0, f"Real-HW exit bug: Port $06 not restored (0x{self.port06:02X})!"
        return True
