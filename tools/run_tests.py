#!/usr/bin/env python3
"""Unified, reproducible test runner for Cave Noire decomp & C port.

Runs all verification layers in order, prints per-suite status, assertion tiers,
timings, and failure diagnostics, and exits nonzero if any suite fails.

Usage:
    python tools/run_tests.py                 # run complete test suite
    python tools/run_tests.py --fast          # skip headless PyBoy suites
    python tools/run_tests.py --seed 0x1991   # specify RNG seed for differential tests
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
    """Validate compile-time _g_model_layout AND verify drift detection fails loudly."""
    lines: list[str] = []
    layout = th.GameModelLayout.load()
    syms = th.load_noi_symbols()
    rom = bytearray(th.C_ROM_PATH.read_bytes())
    laddr = syms["_g_model_layout"]
    lines.append(
        f"PASS [UNIT     ] _g_model_layout valid: v{layout.version}, "
        f"sizeof(GameModel)={layout.struct_size}B, {len(layout.offsets)} fields, "
        f"_g_game=0x{layout.base_addr:04X}"
    )

    # Negative drift checks: corrupt magic, version, trailer, and offset monotonicity.
    cases = [
        ("bad_magic", laddr + 0, 0x00),
        ("bad_version", laddr + 4, (th.LAYOUT_VERSION + 1) & 0xFF),
        ("bad_struct_size", laddr + 5, 4),
        ("bad_offset_order", laddr + 7, 0),
        ("bad_trailer", laddr + 6 + len(th.LAYOUT_FIELDS), 0x00),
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
        results.append(SuiteResult("c_screen_smoke", "SMOKE", "SKIP", 0.0, "--fast"))
        results.append(SuiteResult("step3_1_oracle_diff", "EXACT+INVARIANT", "SKIP", 0.0, "--fast"))
    elif c_build.status != "PASS":
        results.append(SuiteResult("c_screen_smoke", "SMOKE", "SKIP", 0.0, "gbdk_c_build failed"))
        results.append(SuiteResult("step3_1_oracle_diff", "EXACT+INVARIANT", "SKIP", 0.0, "gbdk_c_build failed"))
    else:
        results.append(
            run_suite(
                "c_screen_smoke",
                "SMOKE",
                sub([sys.executable, str(TOOLS_DIR / "verify_c_step2.py")], REPO_ROOT),
            )
        )
        results.append(
            run_suite(
                "step3_1_oracle_diff",
                "EXACT+INVARIANT",
                sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_1.py"), "--seed", str(args.seed)], REPO_ROOT),
            )
        )

    # Summary table
    print("\n" + "=" * 78)
    print(f"{'SUITE':24s} {'TIER':16s} {'STATUS':8s} {'TIME':8s}  NOTE")
    print("-" * 78)
    failed = 0
    for r in results:
        if r.status == "FAIL":
            failed += 1
        print(f"{r.name:24s} {r.tier:16s} {r.status:8s} {r.duration_s:6.2f}s  {r.detail}")
    print("=" * 78)

    if failed:
        print(f"TEST RUN FAILED: {failed} suite(s) failed.")
        return 1
    print("ALL EXECUTED SUITES PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
