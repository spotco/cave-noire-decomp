#!/usr/bin/env python3
"""Build Cave Noire TI-84 Plus / SE Z80 binaries (`CAVENOIR.8xp` + `CNDATA.8xv`).

Real TI-84 Plus / SE Direct-Linked Overlay Architecture (strictly Port $25 < 0xC000):
  1. Resident Kernel (`crt0_ti84.s` + `cn_kernel.c`) linked at 0x9D95..0xAEFF (<= 4,459 B).
  2. Export all `_k_*` & `_ti84_*` symbol addresses from `kernel.map` into `kernel_syms.s`,
     so EVERY overlay calls kernel services with a single 3-byte Z80 `CALL` (ZERO
     function-pointer table overhead -> 2x smaller & 3x faster overlays!).
  3. 6 Swappable Overlays (`ov0..ov5`) linked independently at 0xAF00..0xBFFF (<= 4,352 B each).
  4. `CNDATA.8xv` (archived Flash AppVar -> 0 B user RAM!) packs all 1-bit art, fonts,
     authentic Bank 2 tables, strings, AND all 6 overlay binaries!
  5. `CAVENOIR.8xp` (RAM ASM program) = kernel padded to 0xAF00 + ov0_menus_a preloaded
     at 0xAF00, strictly <= 8,811 B!
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
TI84_DIR = TOOLS_DIR.parent
REPO_ROOT = TI84_DIR.parent
SRC_DIR = TI84_DIR / "src"
INC_DIR = TI84_DIR / "include"
GEN_DIR = TI84_DIR / "gen"
BUILD_DIR = TI84_DIR / "build"

sys.path.insert(0, str(TOOLS_DIR))
from pack_cndata import build_cndata  # noqa: E402
from ti8x_pack import TI84_MAX_ASM_BYTES, TI84_USERMEM, parse_ihx, write_8xp  # noqa: E402

OV_BASE = 0xAF80
KERNEL_MAX = OV_BASE - TI84_USERMEM  # 4,587 B
OV_MAX = 0xC000 - OV_BASE            # 4,224 B

GBDK_ROOT = REPO_ROOT.parent / "tools" / "gbdk"
SDCC = Path(shutil.which("sdcc") or (GBDK_ROOT / "bin" / "sdcc.exe"))
SDASZ80 = Path(shutil.which("sdasz80") or (GBDK_ROOT / "bin" / "sdasz80.exe"))
Z80_LIB_DIR = SDCC.resolve().parent.parent / "lib" / "z80"
WEB_INC = REPO_ROOT / "webgame" / "include"


def run_cmd(cmd: list[str], cwd: Path = TI84_DIR) -> None:
    res = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    if res.returncode != 0:
        print("FAILED:", " ".join(cmd), file=sys.stderr)
        if res.stdout:
            print(res.stdout, file=sys.stderr)
        if res.stderr:
            print(res.stderr, file=sys.stderr)
        sys.exit(res.returncode)


def assemble(src: Path, out_rel: Path) -> None:
    run_cmd([str(SDASZ80), "-g", "-o", str(out_rel), str(src)])


def compile_c(src: Path, out_rel: Path, extra_flags: list[str] | None = None) -> None:
    cmd = [
        str(SDCC),
        "-mz80",
        "--std-c99",
        "--opt-code-size",
        "--no-std-crt0",
        "-c",
        f"-I{INC_DIR}",
        f"-I{GEN_DIR}",
        f"-I{WEB_INC}",
        *(extra_flags or []),
        "-o",
        str(out_rel),
        str(src),
    ]
    run_cmd(cmd)


def link_ihx(rels: list[Path], out_ihx: Path, code_loc: int, data_loc: int) -> None:
    cmd = [
        str(SDCC),
        "-mz80",
        "--no-std-crt0",
        "--code-loc",
        f"0x{code_loc:04X}",
        "--data-loc",
        f"0x{data_loc:04X}",
        f"-L{Z80_LIB_DIR}",
        "-o",
        str(out_ihx),
        *[str(r) for r in rels],
    ]
    run_cmd(cmd)


def export_kernel_syms(map_path: Path, out_asm: Path) -> int:
    """Parse kernel.map and emit direct .globl equates for all _k_*, _ti84_*, and libc/sdcc helpers."""
    syms: dict[str, int] = {}
    for line in map_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"^\s+([0-9A-Fa-f]{8})\s+(_(?:k_|ti84_|_div|_mod|memcpy|memset|strcpy|__sdcc_enter_ix)\w*)\b", line)
        if m:
            addr = int(m.group(1), 16)
            name = m.group(2)
            if 0x9D95 <= addr < OV_BASE:
                syms[name] = addr
    lines = ["; Auto-generated from kernel.map — direct Z80 CALL addresses for overlays", "        .module kernel_syms"]
    for name, addr in sorted(syms.items()):
        lines.append(f"        .globl  {name}")
        lines.append(f"{name} = 0x{addr:04X}")
    out_asm.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return len(syms)


def build_all(extra_cflags: list[str] | None = None) -> dict[str, object]:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    GEN_DIR.mkdir(parents=True, exist_ok=True)

    # 1. First pass of pack_cndata so cn_data_layout.h exists before compiling C
    build_cndata()

    # 2. Assemble crt0_ti84.s and ov_entry.s
    crt0_rel = BUILD_DIR / "crt0_ti84.rel"
    ovent_rel = BUILD_DIR / "ov_entry.rel"
    assemble(SRC_DIR / "crt0_ti84.s", crt0_rel)
    assemble(SRC_DIR / "ov_entry.s", ovent_rel)

    # 3. Compile & link Resident Kernel (0x9D95..0xAF7F, _BSS/_DATA at statVars 0x8B7A)
    k_rel = BUILD_DIR / "cn_kernel.rel"
    compile_c(SRC_DIR / "cn_kernel.c", k_rel, extra_cflags)
    k_ihx = BUILD_DIR / "kernel.ihx"
    k_code_loc = 0x9DFC
    link_ihx([crt0_rel, k_rel], k_ihx, code_loc=k_code_loc, data_loc=0x8B7A)
    # Strictly assert _HEADER0 never overlaps _CODE!
    k_map_txt = (BUILD_DIR / "kernel.map").read_text(encoding="utf-8", errors="ignore")
    hm = re.search(r"([0-9A-Fa-f]{8})\s+l__HEADER0\b", k_map_txt)
    if hm:
        hdr_len = int(hm.group(1), 16)
        if TI84_USERMEM + hdr_len > k_code_loc:
            raise RuntimeError(
                f"crt0 _HEADER0 (0x{TI84_USERMEM:04X}..0x{TI84_USERMEM+hdr_len-1:04X}) overlaps _CODE at 0x{k_code_loc:04X}!"
            )
    k_bin = parse_ihx(k_ihx, TI84_USERMEM)
    if len(k_bin) > KERNEL_MAX:
        raise RuntimeError(
            f"Kernel size {len(k_bin)} B exceeds budget {KERNEL_MAX} B (0x9D95..0x{OV_BASE-1:04X})!"
        )
    (BUILD_DIR / "kernel.bin").write_bytes(k_bin)

    # 4. Export resident kernel & z80.lib symbol addresses so overlays share them at ZERO cost!
    ksym_s = BUILD_DIR / "kernel_syms.s"
    ksym_rel = BUILD_DIR / "kernel_syms.rel"
    num_syms = export_kernel_syms(BUILD_DIR / "kernel.map", ksym_s)
    assemble(ksym_s, ksym_rel)

    # 5. Compile & link all 9 overlays at 0xAF80..0xBFFF
    ov_names = [
        "ov0_menus_a",
        "ov1_menus_b",
        "ov2_render",
        "ov3_gen",
        "ov4_step",
        "ov5_combat",
        "ov6_menus_dun",
        "ov7_items",
        "ov8_auto",
    ]
    ov_bins: list[Path] = []
    ov_sizes: dict[str, int] = {}
    for name in ov_names:
        c_file = SRC_DIR / f"{name}.c"
        rel_file = BUILD_DIR / f"{name}.rel"
        ihx_file = BUILD_DIR / f"{name}.ihx"
        bin_file = BUILD_DIR / f"{name}.bin"
        compile_c(c_file, rel_file, extra_cflags)
        link_ihx([ovent_rel, ksym_rel, rel_file], ihx_file, code_loc=OV_BASE + 3, data_loc=0x8C30)
        b = parse_ihx(ihx_file, OV_BASE)
        if len(b) > OV_MAX:
            raise RuntimeError(
                f"Overlay {name} size {len(b)} B exceeds budget {OV_MAX} B (0x{OV_BASE:04X}..0xBFFF)!"
            )
        bin_file.write_bytes(b)
        ov_bins.append(bin_file)
        ov_sizes[name] = len(b)

    # 6. Repack CNDATA.8xv WITH all 6 overlay binaries embedded!
    cnd_info = build_cndata(ov_bins)

    # 7. Assemble CAVENOIR.8xp: Resident Kernel padded cleanly to 0xAF80 (4,587 B << 8,192 B!)
    #    At runtime, crt0_ti84.s calls TI-OS _EnoughMem + _InsertMem for 0xAF80..0xBFFF (4,224 B)
    #    and streams ALL overlays (ov0..ov8) on demand from Flash-archived CNDATA.8xv!
    prog_bytes = k_bin.ljust(KERNEL_MAX, b"\x00")
    assert len(prog_bytes) <= TI84_MAX_ASM_BYTES, (
        f"CAVENOIR.8xp {len(prog_bytes)} B > {TI84_MAX_ASM_BYTES} B TI-OS Asm() limit!"
    )
    out_8xp = BUILD_DIR / "CAVENOIR.8xp"
    write_8xp("CAVENOIR", prog_bytes, out_8xp)

    return {
        "cavenoir_8xp": str(out_8xp),
        "cavenoir_code_bytes": len(prog_bytes),
        "ti84_limit_bytes": TI84_MAX_ASM_BYTES,
        "headroom_bytes": TI84_MAX_ASM_BYTES - len(prog_bytes),
        "kernel_bytes": len(k_bin),
        "kernel_budget": KERNEL_MAX,
        "exported_kernel_syms": num_syms,
        "overlays": ov_sizes,
        "overlay_budget": OV_MAX,
        "cndata_8xv": cnd_info["cndata_8xv"],
        "cndata_bytes": cnd_info["total_bytes"],
    }


if __name__ == "__main__":
    rep = build_all(sys.argv[1:])
    print(json.dumps(rep, indent=2))
