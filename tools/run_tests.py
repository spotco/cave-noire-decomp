#!/usr/bin/env python3
"""Unified, reproducible test runner for Cave Noire decomp & C port.

Runs all verification layers in order, prints per-suite status, assertion tiers,
timings, and failure diagnostics, and exits nonzero if any suite fails.

Usage:
    python tools/run_tests.py                          # run curated regression suite
    python tools/run_tests.py --fast                   # skip headless PyBoy suites
    python tools/run_tests.py --seed 0x1991            # specify RNG seed
    python tools/run_tests.py --stress 10 --seed 0x777 # add 10 seeded differential stress cases
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))
import test_harness as th  # noqa: E402


@dataclass
class SuiteResult:
    name: str
    tier: str
    status: str  # PASS, FAIL, SKIP
    duration_s: float
    detail: str = ""
    output: str = ""


def _run_subprocess(cmd: list[str], cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return proc.returncode, proc.stdout


def _check_layout_manifest() -> tuple[bool, str]:
    """Validate compile-time _g_model_layout v2 (16-bit capacity) & drift rejection."""
    lines: list[str] = []
    layout = th.GameModelLayout.load()
    syms = th.load_noi_symbols()
    rom = bytearray(th.C_ROM_PATH.read_bytes())
    laddr = syms["_g_model_layout"]

    if layout.struct_size <= 255:
        return False, f"FAIL [UNIT     ] expected sizeof(GameModel) > 255 to exercise 16-bit manifest, got {layout.struct_size}"
    if layout.struct_size > th.LAYOUT_WRAM_BUDGET_MAX:
        return False, f"FAIL [UNIT     ] sizeof(GameModel)={layout.struct_size} exceeds WRAM budget {th.LAYOUT_WRAM_BUDGET_MAX}"

    lines.append(
        f"PASS [UNIT     ] _g_model_layout v{layout.version} valid: "
        f"sizeof(GameModel)={layout.struct_size}B (>255B, <=4096B WRAM budget), "
        f"{len(layout.offsets)} fields, room_stride={layout.room_stride}B, "
        f"monster_stride={layout.monster_stride}B, _g_game=0x{layout.base_addr:04X}"
    )

    field_count = len(th.LAYOUT_FIELDS)
    cases = [
        ("bad_magic", laddr + 0, 0x00),
        ("bad_version", laddr + 4, (th.LAYOUT_VERSION + 1) & 0xFF),
        ("bad_size_wram_overflow", laddr + 6, 0x20),
        ("bad_field_count", laddr + 7, (field_count + 1) & 0xFF),
        ("bad_offset_order", laddr + 10, 0x00),
        ("bad_trailer", laddr + 8 + field_count * 2, 0x00),
    ]
    for label, idx, bad_val in cases:
        mutated = bytearray(rom)
        mutated[idx] = bad_val
        try:
            th.GameModelLayout.parse(bytes(mutated), syms["_g_game"], laddr)
        except RuntimeError as exc:
            lines.append(f"PASS [UNIT     ] drift check ({label}) rejected: {exc}")
        else:
            lines.append(f"FAIL [UNIT     ] drift check ({label}) unexpectedly succeeded!")
            return False, "\n".join(lines)

    return True, "\n".join(lines)


def run_suite(name: str, tier: str, fn) -> SuiteResult:
    print(f"\n>>> [{name}] ({tier})")
    t0 = time.perf_counter()
    try:
        ok, output = fn()
    except Exception as exc:  # noqa: BLE001
        dt = time.perf_counter() - t0
        msg = f"{type(exc).__name__}: {exc}"
        print(f"ERROR: {msg}")
        return SuiteResult(name=name, tier=tier, status="FAIL", duration_s=dt, detail=msg, output=msg)

    dt = time.perf_counter() - t0
    if output:
        print(output.rstrip())
    status = "PASS" if ok else "FAIL"
    return SuiteResult(name=name, tier=tier, status=status, duration_s=dt, output=output)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the Cave Noire verification suite.")
    parser.add_argument("--fast", action="store_true", help="Skip headless PyBoy emulator suites")
    parser.add_argument("--seed", default="0x1991", help="uint16 RNG seed for differential tests (default: 0x1991)")
    parser.add_argument("--stress", type=int, default=0, help="Add N seeded ASM-vs-C differential stress cases")
    args = parser.parse_args()

    results: list[SuiteResult] = []

    def sub(cmd: list[str], cwd: Path):
        def _inner() -> tuple[bool, str]:
            rc, out = _run_subprocess(cmd, cwd)
            return rc == 0, out
        return _inner

    results.append(run_suite("asm_bit_identical", "BIT-IDENTICAL", sub(["make", "verify"], REPO_ROOT / "src")))
    results.append(run_suite("native_c_unit_tests", "UNIT", sub(["make", "test-native"], REPO_ROOT / "c_src")))

    c_build = run_suite("gbdk_c_build", "BUILD", sub(["make"], REPO_ROOT / "c_src"))
    results.append(c_build)

    if c_build.status == "PASS":
        results.append(run_suite("layout_manifest_check", "UNIT", _check_layout_manifest))
    else:
        results.append(SuiteResult("layout_manifest_check", "UNIT", "SKIP", 0.0, "gbdk_c_build failed"))

    if args.fast:
        results.append(SuiteResult("repro_infra_check", "REPRO+EXACT", "SKIP", 0.0, "--fast"))
        results.append(SuiteResult("c_screen_smoke", "SMOKE+EXACT", "SKIP", 0.0, "--fast"))
        results.append(SuiteResult("step3_1_oracle_diff", "EQUIV+REPRO+INV", "SKIP", 0.0, "--fast"))
        results.append(SuiteResult("step3_2_dungeon", "EQUIV+REPRO+INV", "SKIP", 0.0, "--fast"))
        results.append(SuiteResult("step3_3_player_world", "EQUIV+REPRO+EXACT", "SKIP", 0.0, "--fast"))
        results.append(SuiteResult("step3_4_combat_items", "EQUIV+REPRO+EXACT", "SKIP", 0.0, "--fast"))
    elif c_build.status != "PASS":
        results.append(SuiteResult("repro_infra_check", "REPRO+EXACT", "SKIP", 0.0, "gbdk_c_build failed"))
        results.append(SuiteResult("c_screen_smoke", "SMOKE+EXACT", "SKIP", 0.0, "gbdk_c_build failed"))
        results.append(SuiteResult("step3_1_oracle_diff", "EQUIV+REPRO+INV", "SKIP", 0.0, "gbdk_c_build failed"))
        results.append(SuiteResult("step3_2_dungeon", "EQUIV+REPRO+INV", "SKIP", 0.0, "gbdk_c_build failed"))
        results.append(SuiteResult("step3_3_player_world", "EQUIV+REPRO+EXACT", "SKIP", 0.0, "gbdk_c_build failed"))
        results.append(SuiteResult("step3_4_combat_items", "EQUIV+REPRO+EXACT", "SKIP", 0.0, "gbdk_c_build failed"))
    else:
        results.append(
            run_suite(
                "repro_infra_check",
                "REPRO+EXACT",
                sub([sys.executable, str(TOOLS_DIR / "verify_repro_infra.py")], REPO_ROOT),
            )
        )
        results.append(
            run_suite(
                "c_screen_smoke",
                "SMOKE+EXACT",
                sub([sys.executable, str(TOOLS_DIR / "verify_c_step2.py")], REPO_ROOT),
            )
        )
        results.append(
            run_suite(
                "step3_1_oracle_diff",
                "EQUIV+REPRO+INV",
                sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_1.py"), "--seed", str(args.seed)], REPO_ROOT),
            )
        )
        step32_cmd = [sys.executable, str(TOOLS_DIR / "verify_c_step3_2.py"), "--seed", str(args.seed)]
        if args.stress > 0:
            step32_cmd.extend(["--stress", str(args.stress)])
        results.append(
            run_suite(
                "step3_2_dungeon",
                "EQUIV+REPRO+INV",
                sub(step32_cmd, REPO_ROOT),
            )
        )
        results.append(
            run_suite(
                "step3_3_player_world",
                "EQUIV+REPRO+EXACT",
                sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_3.py"), "--seed", str(args.seed)], REPO_ROOT),
            )
        )
        results.append(
            run_suite(
                "step3_4_combat_items",
                "EQUIV+REPRO+EXACT",
                sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_4.py"), "--seed", str(args.seed)], REPO_ROOT),
            )
        )

    print("\n" + "=" * 82)
    print(f"{'SUITE':24s} {'TIER':18s} {'STATUS':8s} {'TIME':8s}  NOTE")
    print("-" * 82)
    failed = 0
    for r in results:
        if r.status == "FAIL":
            failed += 1
        print(f"{r.name:24s} {r.tier:18s} {r.status:8s} {r.duration_s:6.2f}s  {r.detail}")
    print("=" * 82)

    if failed:
        print(f"TEST RUN FAILED: {failed} suite(s) failed.")
        return 1
    print("ALL EXECUTED SUITES PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
