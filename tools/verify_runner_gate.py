#!/usr/bin/env python3
"""Negative controls & gate-enforcement self-tests for `tools/run_tests.py`.

Exercises the ACTUAL top-level runner (`run_tests.main()`) in isolated child
Python processes so real exit codes (`SystemExit(rc)`) and stdout verdicts are
verified end-to-end without circular recursion:

  1. Mandatory skipped suite -> full gate exits nonzero (rc=1).
  2. Missing mandatory suite -> full gate exits nonzero (rc=1).
  3. Mandatory skipped check/scenario (`mandatory_skipped=1`, even if the suite
     subprocess returned rc=0) -> full gate exits nonzero (rc=1).
  4. Missing or malformed required suite summaries across `check_recorder`,
     `bit_identical`, `native_unit`, `sanitizers`, and empty mandatory suites
     (all returning rc=0) -> full gate exits nonzero (rc=1).
  5. Intentional optional skip (optional suite `mandatory=False` AND optional
     check `skipped=1 (mandatory_skipped=0)`) -> full gate exits 0 and reports
     optional skips distinctly from mandatory skips.
  6. `--fast` workflow -> exits 0 when fast suites pass, clearly labels output
     as a PARTIAL RUN (never "FULL REGRESSION GATE PASSED"), and still exits
     nonzero if a fast suite fails or skips a mandatory check.
  7. Production default suite registry audit: verifies mandatory flags,
     `--fast` split, and required suites (`asm_bit_identical`, `dual_parity`,
     `runner_gate_check`).

Usage:
    python tools/verify_runner_gate.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))
import run_tests as rt  # noqa: E402
import test_harness as th  # noqa: E402


def _run_child_runner(code: str) -> tuple[int, str]:
    """Run a snippet calling `run_tests.main(...)` in a real child Python process."""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return proc.returncode, proc.stdout


def test_mandatory_skipped_and_missing_suite(rec: th.CheckRecorder) -> None:
    print("\n=== Runner Gate Test 1: Mandatory Skipped Suite & Missing Mandatory Suite ===")
    with rec.scenario("runner_mandatory_skip_and_missing", mandatory=True, min_assertions=6):
        # 1a. Mandatory suite skipped -> rc == 1
        code_skip = """
import sys
sys.path.insert(0, "tools")
import run_tests as rt
specs = (
    rt.SuiteSpec("ok_suite", "UNIT", "check_recorder", mandatory=True, recorder_name="ok_suite", require_scenarios=True),
    rt.SuiteSpec("req_skipped", "EQUIV", "check_recorder", mandatory=True, recorder_name="req_skipped", require_scenarios=True),
)
ok_out = (
    "[ok_suite] passed=4 (EQUIV=2, REPRO=0, EXACT=2, INVARIANT=0, SMOKE=0), "
    "failed=0, fixture_failed=0, known_divergences=0, xpass=0, skipped=0 (mandatory_skipped=0)\\n"
    "[ok_suite] scenarios=1 (PASS=1, FAIL=0, FIXTURE_FAIL=0, XFAIL=0, SKIP=0)\\n"
)
rc = rt.main([], suite_specs=specs, runners={"ok_suite": lambda: (True, ok_out), "req_skipped": lambda: (True, "")}, skip_overrides={"req_skipped": "simulated skip"})
raise SystemExit(rc)
"""
        rc_skip, out_skip = _run_child_runner(code_skip)
        rec.exact("required skipped suite exits nonzero (rc=1)", rc_skip, 1)
        rec.exact("required skipped suite prints FULL REGRESSION GATE FAILED", "FULL REGRESSION GATE FAILED" in out_skip, True)
        rec.exact("required skipped suite reports mandatory_skipped_suites=1", "mandatory_skipped_suites=1" in out_skip, True)

        # 1b. Missing mandatory suite (runner omitted) -> rc == 1
        code_missing = """
import sys
sys.path.insert(0, "tools")
import run_tests as rt
specs = (
    rt.SuiteSpec("ok_suite", "UNIT", "check_recorder", mandatory=True, recorder_name="ok_suite", require_scenarios=True),
    rt.SuiteSpec("vanished_suite", "EQUIV", "check_recorder", mandatory=True, recorder_name="vanished_suite", require_scenarios=True),
)
ok_out = (
    "[ok_suite] passed=2 (EQUIV=1, REPRO=0, EXACT=1, INVARIANT=0, SMOKE=0), "
    "failed=0, fixture_failed=0, known_divergences=0, xpass=0, skipped=0 (mandatory_skipped=0)\\n"
    "[ok_suite] scenarios=1 (PASS=1, FAIL=0, FIXTURE_FAIL=0, XFAIL=0, SKIP=0)\\n"
)
rc = rt.main([], suite_specs=specs, runners={"ok_suite": lambda: (True, ok_out)})
raise SystemExit(rc)
"""
        rc_miss, out_miss = _run_child_runner(code_missing)
        rec.exact("missing mandatory suite exits nonzero (rc=1)", rc_miss, 1)
        rec.exact("missing mandatory suite names vanished_suite", "vanished_suite" in out_miss, True)
        rec.exact("missing mandatory suite prints FULL REGRESSION GATE FAILED", "FULL REGRESSION GATE FAILED" in out_miss, True)


def test_mandatory_skipped_check(rec: th.CheckRecorder) -> None:
    print("\n=== Runner Gate Test 2: Mandatory Skipped Check/Scenario Inside Suite ===")
    with rec.scenario("runner_mandatory_skipped_check", mandatory=True, min_assertions=3):
        # Even if a misbehaving suite returns rc=0 while reporting mandatory_skipped=1,
        # the top-level runner MUST fail closed!
        code_mand_chk = """
import sys
sys.path.insert(0, "tools")
import run_tests as rt
specs = (
    rt.SuiteSpec("sneaky_suite", "EQUIV", "check_recorder", mandatory=True, recorder_name="sneaky_suite", require_scenarios=True),
)
bad_out = (
    "[sneaky_suite] passed=5 (EQUIV=5, REPRO=0, EXACT=0, INVARIANT=0, SMOKE=0), "
    "failed=0, fixture_failed=0, known_divergences=0, xpass=0, skipped=1 (mandatory_skipped=1)\\n"
    "[sneaky_suite] scenarios=2 (PASS=1, FAIL=0, FIXTURE_FAIL=0, XFAIL=0, SKIP=1)\\n"
)
rc = rt.main([], suite_specs=specs, runners={"sneaky_suite": lambda: (True, bad_out)})
raise SystemExit(rc)
"""
        rc, out = _run_child_runner(code_mand_chk)
        rec.exact("mandatory skipped check exits nonzero even with suite rc=0", rc, 1)
        rec.exact("summary reports mandatory_skipped_checks=1", "mandatory_skipped_checks=1" in out, True)
        rec.exact("verdict prints FULL REGRESSION GATE FAILED", "FULL REGRESSION GATE FAILED" in out, True)


def test_missing_or_malformed_summaries(rec: th.CheckRecorder) -> None:
    print("\n=== Runner Gate Test 3: Missing or Malformed Required Suite Summaries ===")
    with rec.scenario("runner_malformed_summaries", mandatory=True, min_assertions=7):
        cases = (
            (
                "missing_check_recorder_line",
                'rt.SuiteSpec("s1", "EQUIV", "check_recorder", mandatory=True, recorder_name="s1", require_scenarios=True)',
                "PASS [EQUIV    ] everything looks fine (no summary line!)\n",
            ),
            (
                "wrong_recorder_suite_name",
                'rt.SuiteSpec("s1", "EQUIV", "check_recorder", mandatory=True, recorder_name="s1", require_scenarios=True)',
                "[other_suite] passed=3 (EQUIV=3, REPRO=0, EXACT=0, INVARIANT=0, SMOKE=0), failed=0, fixture_failed=0, known_divergences=0, xpass=0, skipped=0 (mandatory_skipped=0)\n"
                "[other_suite] scenarios=1 (PASS=1, FAIL=0, FIXTURE_FAIL=0, XFAIL=0, SKIP=0)\n",
            ),
            (
                "missing_required_scenarios_line",
                'rt.SuiteSpec("s1", "EQUIV", "check_recorder", mandatory=True, recorder_name="s1", require_scenarios=True)',
                "[s1] passed=3 (EQUIV=3, REPRO=0, EXACT=0, INVARIANT=0, SMOKE=0), failed=0, fixture_failed=0, known_divergences=0, xpass=0, skipped=0 (mandatory_skipped=0)\n",
            ),
            (
                "empty_mandatory_suite_zero_passed",
                'rt.SuiteSpec("s1", "EQUIV", "check_recorder", mandatory=True, recorder_name="s1", require_scenarios=True)',
                "[s1] passed=0 (EQUIV=0, REPRO=0, EXACT=0, INVARIANT=0, SMOKE=0), failed=0, fixture_failed=0, known_divergences=0, xpass=0, skipped=0 (mandatory_skipped=0)\n"
                "[s1] scenarios=1 (PASS=0, FAIL=0, FIXTURE_FAIL=0, XFAIL=0, SKIP=1)\n",
            ),
            (
                "missing_bit_identical_summary",
                'rt.SuiteSpec("asm_bit_identical", "BIT-IDENTICAL", "bit_identical", mandatory=True)',
                "make: Nothing to be done for verify.\n",
            ),
            (
                "truncated_native_unit_summary",
                'rt.SuiteSpec("native_c_unit_tests", "UNIT", "native_unit", mandatory=True)',
                "[native_c_unit_tests] passed=228 (EXACT=100, INVARIANT=128), failed=0\n",
            ),
            (
                "incomplete_sanitizers_count",
                'rt.SuiteSpec("native_c_sanitizers", "UNIT+SAN", "sanitizers", mandatory=True)',
                "[native_c_sanitizers] passed=4 (ASan+UBSan), failed=0\n",
            ),
        )
        for label, spec_expr, fake_out in cases:
            code = f"""
import sys
sys.path.insert(0, "tools")
import run_tests as rt
spec = {spec_expr}
rc = rt.main([], suite_specs=(spec,), runners={{spec.name: lambda: (True, {fake_out!r})}})
raise SystemExit(rc)
"""
            rc, out = _run_child_runner(code)
            rec.exact(
                f"malformed/missing summary ({label}) exits nonzero even with rc=0",
                (rc == 1, "FULL REGRESSION GATE FAILED" in out),
                (True, True),
                f"rc={rc}",
            )


def test_optional_skips_remain_distinct(rec: th.CheckRecorder) -> None:
    print("\n=== Runner Gate Test 4: Optional Skips Remain Distinct from Mandatory Skips ===")
    with rec.scenario("runner_optional_skips_distinct", mandatory=True, min_assertions=5):
        code_opt = """
import sys
sys.path.insert(0, "tools")
import run_tests as rt
specs = (
    rt.SuiteSpec("core_suite", "EQUIV", "check_recorder", mandatory=True, recorder_name="core_suite", require_scenarios=True),
    rt.SuiteSpec("optional_diag", "DIAG", "check_recorder", mandatory=False, recorder_name="optional_diag", require_scenarios=True),
)
core_out = (
    "[core_suite] passed=6 (EQUIV=4, REPRO=0, EXACT=2, INVARIANT=0, SMOKE=0), "
    "failed=0, fixture_failed=0, known_divergences=0, xpass=0, skipped=1 (mandatory_skipped=0)\\n"
    "[core_suite] scenarios=2 (PASS=1, FAIL=0, FIXTURE_FAIL=0, XFAIL=0, SKIP=1)\\n"
)
rc = rt.main(
    [],
    suite_specs=specs,
    runners={"core_suite": lambda: (True, core_out), "optional_diag": lambda: (True, "")},
    skip_overrides={"optional_diag": "optional diagnostic disabled"},
)
raise SystemExit(rc)
"""
        rc, out = _run_child_runner(code_opt)
        rec.exact("intentional optional suite & check skip exits 0", rc, 0)
        rec.exact("summary reports optional_skipped_suites=1", "optional_skipped_suites=1" in out, True)
        rec.exact("summary reports optional_skipped_checks=1", "optional_skipped_checks=1" in out, True)
        rec.exact("summary reports mandatory_skipped_suites=0 and mandatory_skipped_checks=0",
                  "mandatory_skipped_suites=0" in out and "mandatory_skipped_checks=0" in out, True)
        rec.exact("table row tags OPT_SKIP=1 distinctly", "OPT_SKIP=1" in out, True)


def test_fast_partial_workflow(rec: th.CheckRecorder) -> None:
    print("\n=== Runner Gate Test 5: --fast Partial Run Labeling & Fail-Closed on Fast Failures ===")
    with rec.scenario("runner_fast_workflow", mandatory=True, min_assertions=6):
        # 5a. Passing --fast run exits 0 and clearly labels PARTIAL RUN (NOT full gate)
        code_fast_ok = """
import sys
sys.path.insert(0, "tools")
import run_tests as rt
specs = (
    rt.SuiteSpec("fast_unit", "UNIT", "check_recorder", mandatory=True, fast_skip=False, recorder_name="fast_unit", require_scenarios=True),
    rt.SuiteSpec("slow_pyboy", "EQUIV", "check_recorder", mandatory=True, fast_skip=True, recorder_name="slow_pyboy", require_scenarios=True),
)
ok_out = (
    "[fast_unit] passed=3 (EQUIV=0, REPRO=0, EXACT=3, INVARIANT=0, SMOKE=0), "
    "failed=0, fixture_failed=0, known_divergences=0, xpass=0, skipped=0 (mandatory_skipped=0)\\n"
    "[fast_unit] scenarios=1 (PASS=1, FAIL=0, FIXTURE_FAIL=0, XFAIL=0, SKIP=0)\\n"
)
rc = rt.main(["--fast"], suite_specs=specs, runners={"fast_unit": lambda: (True, ok_out), "slow_pyboy": lambda: (False, "should not run")})
raise SystemExit(rc)
"""
        rc_ok, out_ok = _run_child_runner(code_fast_ok)
        rec.exact("--fast exits 0 when fast suites pass", rc_ok, 0)
        rec.exact("--fast labels output as PARTIAL RUN (--fast)", "PARTIAL RUN (--fast) PASSED" in out_ok, True)
        rec.exact("--fast warns THIS IS NOT THE FULL REGRESSION GATE", "THIS IS NOT THE FULL REGRESSION GATE" in out_ok, True)
        rec.exact("--fast NEVER prints FULL REGRESSION GATE PASSED", "FULL REGRESSION GATE PASSED" not in out_ok, True)

        # 5b. Failing or mandatory-skipping fast suite STILL fails --fast (rc == 1)
        code_fast_fail = """
import sys
sys.path.insert(0, "tools")
import run_tests as rt
specs = (
    rt.SuiteSpec("fast_unit", "UNIT", "check_recorder", mandatory=True, fast_skip=False, recorder_name="fast_unit", require_scenarios=True),
    rt.SuiteSpec("slow_pyboy", "EQUIV", "check_recorder", mandatory=True, fast_skip=True, recorder_name="slow_pyboy", require_scenarios=True),
)
bad_out = (
    "[fast_unit] passed=2 (EQUIV=0, REPRO=0, EXACT=2, INVARIANT=0, SMOKE=0), "
    "failed=0, fixture_failed=0, known_divergences=0, xpass=0, skipped=1 (mandatory_skipped=1)\\n"
    "[fast_unit] scenarios=2 (PASS=1, FAIL=0, FIXTURE_FAIL=0, XFAIL=0, SKIP=1)\\n"
)
rc = rt.main(["--fast"], suite_specs=specs, runners={"fast_unit": lambda: (True, bad_out), "slow_pyboy": lambda: (True, "")})
raise SystemExit(rc)
"""
        rc_fail, out_fail = _run_child_runner(code_fast_fail)
        rec.exact("--fast exits nonzero when a fast suite skips a mandatory check", rc_fail, 1)
        rec.exact("--fast failure prints PARTIAL RUN (--fast) FAILED", "PARTIAL RUN (--fast) FAILED" in out_fail, True)


def test_default_registry_audit(rec: th.CheckRecorder) -> None:
    print("\n=== Runner Gate Test 6: Default Suite Registry Audit ===")
    with rec.scenario("runner_default_registry_audit", mandatory=True, min_assertions=4):
        specs = rt.build_default_suite_specs()
        names = [s.name for s in specs]
        rec.exact("all default registry suite names are unique", len(names), len(set(names)))
        rec.exact("all default regression gate suites are marked mandatory=True", all(s.mandatory for s in specs), True)
        required_present = {"asm_bit_identical", "native_c_unit_tests", "native_c_sanitizers", "mutation_sensitivity", "runner_gate_check", "dual_parity"}
        rec.exact("core mandatory suites present in default registry", required_present.issubset(set(names)), True)
        fast_skipped = [s.name for s in specs if s.fast_skip]
        rec.exact("--fast skips only PyBoy emulator suites (>=16) and never asm_bit_identical/runner_gate_check",
                  len(fast_skipped) >= 16 and "asm_bit_identical" not in fast_skipped and "runner_gate_check" not in fast_skipped,
                  True,
                  f"fast_skipped={len(fast_skipped)}")


def main() -> int:
    rec = th.CheckRecorder("runner_gate_check")
    test_mandatory_skipped_and_missing_suite(rec)
    test_mandatory_skipped_check(rec)
    test_missing_or_malformed_summaries(rec)
    test_optional_skips_remain_distinct(rec)
    test_fast_partial_workflow(rec)
    test_default_registry_audit(rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
