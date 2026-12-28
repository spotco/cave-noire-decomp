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
import re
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
    status: str  # PASS, PASS(XFAIL), FAIL, SKIP
    duration_s: float
    detail: str = ""
    output: str = ""
    known_divergences: int = 0
    xpass: int = 0
    skipped_checks: int = 0


def _parse_suite_counters(output: str) -> tuple[int, int, int]:
    """Extract (known_divergences, xpass, skipped) from the suite's final CheckRecorder summary line."""
    matches = list(
        re.finditer(
            r"known_divergences=(\d+),\s*xpass=(\d+),\s*skipped=(\d+)", output
        )
    )
    if not matches:
        return 0, 0, 0
    m = matches[-1]
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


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
    kd, xp, sk = _parse_suite_counters(output)
    notes: list[str] = []
    if kd > 0:
        notes.append(f"XFAIL={kd}")
    if xp > 0:
        notes.append(f"XPASS={xp}")
    if sk > 0:
        notes.append(f"SKIP={sk}")
    if ok:
        status = "PASS(XF)" if kd > 0 else "PASS"
    else:
        status = "FAIL"
    return SuiteResult(
        name=name,
        tier=tier,
        status=status,
        duration_s=dt,
        detail=", ".join(notes),
        output=output,
        known_divergences=kd,
        xpass=xp,
        skipped_checks=sk,
    )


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
    asm_det_build = run_suite("asm_det_build", "BUILD", sub(["make", "deterministic"], REPO_ROOT / "src"))
    results.append(asm_det_build)
    results.append(run_suite("native_c_unit_tests", "UNIT", sub(["make", "test-native"], REPO_ROOT / "c_src")))
    results.append(run_suite("native_c_sanitizers", "UNIT+SAN", sub(["make", "test-sanitizers"], REPO_ROOT / "c_src")))
    results.append(
        run_suite(
            "mutation_sensitivity",
            "MUTATION",
            sub([sys.executable, str(TOOLS_DIR / "run_mutation_tests.py")], REPO_ROOT),
        )
    )

    c_build = run_suite("gbdk_c_build", "BUILD", sub(["make"], REPO_ROOT / "c_src"))
    results.append(c_build)
    c_det_build = run_suite("gbdk_c_det_build", "BUILD", sub(["make", "deterministic"], REPO_ROOT / "c_src"))
    results.append(c_det_build)

    if c_build.status == "PASS":
        results.append(run_suite("layout_manifest_check", "UNIT", _check_layout_manifest))
    else:
        results.append(SuiteResult("layout_manifest_check", "UNIT", "SKIP", 0.0, "gbdk_c_build failed"))

    pyboy_suites = [
        ("repro_infra_check", "REPRO+EXACT"),
        ("harness_integrity", "HARNESS"),
        ("diff_foundation", "3-WAY DIFF+HOST-PAR"),
        ("c_screen_smoke", "SMOKE+EXACT"),
        ("step3_1_oracle_diff", "EQUIV+REPRO+INV"),
        ("step3_2_dungeon", "EQUIV+REPRO+INV"),
        ("step3_3_player_world", "EQUIV+REPRO+EXACT"),
        ("step3_4_combat_items", "EQUIV+REPRO+EXACT"),
        ("step3_4_5d_monsters", "3-WAY 26-CLS+COMBAT"),
        ("step3_4_5e_items_world", "3-WAY ITEMS+WORLD"),
        ("step3_4_5f_persistence", "ASM<->C SRAM+MENUS"),
        ("step3_4_5g_stress_edges", "3-WAY EDGES+4Q"),
        ("step3_4_7_alt_frontend", "4-WAY TUI+SRAM"),
        ("step3_5_visual", "TIER1-3+APU"),
        ("step3_5_1_hardening", "PAUSE+AUD-NEG+E2E"),
        ("dual_parity", "DUAL PARITY+RNG+FB"),
    ]
    if args.fast:
        for sname, stier in pyboy_suites:
            results.append(SuiteResult(sname, stier, "SKIP", 0.0, "--fast"))
    elif c_build.status != "PASS":
        for sname, stier in pyboy_suites:
            results.append(SuiteResult(sname, stier, "SKIP", 0.0, "gbdk_c_build failed"))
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
                "harness_integrity",
                "HARNESS",
                sub([sys.executable, str(TOOLS_DIR / "verify_harness_integrity.py")], REPO_ROOT),
            )
        )
        results.append(
            run_suite(
                "diff_foundation",
                "3-WAY DIFF+HOST-PAR",
                sub([sys.executable, str(TOOLS_DIR / "verify_diff_foundation.py"), "--seed", str(args.seed)], REPO_ROOT),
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
        results.append(
            run_suite(
                "step3_4_5d_monsters",
                "3-WAY 26-CLS+COMBAT",
                sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_4_5d.py")], REPO_ROOT),
            )
        )
        results.append(
            run_suite(
                "step3_4_5e_items_world",
                "3-WAY ITEMS+WORLD",
                sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_4_5e.py")], REPO_ROOT),
            )
        )
        results.append(
            run_suite(
                "step3_4_5f_persistence",
                "ASM<->C SRAM+MENUS",
                sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_4_5f.py")], REPO_ROOT),
            )
        )
        results.append(
            run_suite(
                "step3_4_5g_stress_edges",
                "3-WAY EDGES+4Q",
                sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_4_5g.py")], REPO_ROOT),
            )
        )
        results.append(
            run_suite(
                "step3_4_7_alt_frontend",
                "4-WAY TUI+SRAM",
                sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_4_7.py")], REPO_ROOT),
            )
        )
        results.append(
            run_suite(
                "step3_5_visual",
                "TIER1-3+APU",
                sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_5_visual.py")], REPO_ROOT),
            )
        )
        results.append(
            run_suite(
                "step3_5_1_hardening",
                "PAUSE+AUD-NEG+E2E",
                sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_5_1.py")], REPO_ROOT),
            )
        )
        if asm_det_build.status == "PASS" and c_det_build.status == "PASS":
            dp_cmd = [sys.executable, str(TOOLS_DIR / "verify_dual_parity.py"), "--seed", str(args.seed)]
            if args.stress > 0:
                dp_cmd.extend(["--extra-seeds", str(args.stress)])
            results.append(
                run_suite(
                    "dual_parity",
                    "DUAL PARITY+RNG+FB",
                    sub(dp_cmd, REPO_ROOT),
                )
            )
        else:
            results.append(SuiteResult("dual_parity", "DUAL PARITY+RNG+FB", "FAIL", 0.0, "deterministic ROM build failed"))

    print("\n" + "=" * 92)
    print(f"{'SUITE':24s} {'TIER':18s} {'STATUS':10s} {'TIME':8s}  NOTE")
    print("-" * 92)
    failed = 0
    skipped_suites = 0
    total_kd = 0
    total_xp = 0
    for r in results:
        if r.status == "FAIL":
            failed += 1
        elif r.status == "SKIP":
            skipped_suites += 1
        total_kd += r.known_divergences
        total_xp += r.xpass
        print(f"{r.name:24s} {r.tier:18s} {r.status:10s} {r.duration_s:6.2f}s  {r.detail}")
    print("=" * 92)
    print(
        f"Summary: suites={len(results)}, failed={failed}, skipped_suites={skipped_suites}, "
        f"known_divergences(XFAIL)={total_kd}, unexpected_passes(XPASS)={total_xp}"
    )

    if failed:
        print(f"TEST RUN FAILED: {failed} suite(s) failed.")
        return 1
    if total_kd > 0:
        print(
            f"GATE PASSED WITH {total_kd} EXPLICIT KNOWN DIVERGENCE(S) (XFAIL — NOT passing equivalence)."
        )
    else:
        print("ALL EXECUTED SUITES PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
