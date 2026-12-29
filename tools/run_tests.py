#!/usr/bin/env python3
"""Unified, reproducible test runner for Cave Noire decomp & C port.

Runs all verification layers in order, validates every suite's required summary
output, prints per-suite status, assertion tiers, timings, and diagnostics, and
fails closed if any suite fails, any mandatory suite or mandatory check is
skipped or missing, or any required suite summary is missing or malformed.

Usage:
    python tools/run_tests.py                          # run full regression gate
    python tools/run_tests.py --fast                   # partial run (skip PyBoy suites)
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
from typing import Callable, Sequence

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))
import test_harness as th  # noqa: E402


# Exact summary patterns required for fail-closed verification
BIT_IDENTICAL_RE = re.compile(
    r"OK:\s+Both EN \([0-9a-fA-F]{32}\) and JP \([0-9a-fA-F]{32}\) match bit-identically!"
)
CHECK_RECORDER_RE = re.compile(
    r"\[(?P<suite>[^\]]+)\]\s+"
    r"passed=(?P<passed>\d+)\s+\(EQUIV=\d+,\s*REPRO=\d+,\s*EXACT=\d+,\s*INVARIANT=\d+,\s*SMOKE=\d+\),\s*"
    r"failed=(?P<failed>\d+),\s*fixture_failed=(?P<fixture_failed>\d+),\s*"
    r"known_divergences=(?P<kd>\d+),\s*xpass=(?P<xpass>\d+),\s*"
    r"skipped=(?P<skipped>\d+)\s+\(mandatory_skipped=(?P<mand_skipped>\d+)\)"
)
SCENARIOS_RE = re.compile(
    r"\[(?P<suite>[^\]]+)\]\s+scenarios=(?P<total>\d+)\s+"
    r"\(PASS=(?P<passed>\d+),\s*FAIL=(?P<failed>\d+),\s*"
    r"FIXTURE_FAIL=(?P<fixture_failed>\d+),\s*XFAIL=(?P<xfail>\d+),\s*SKIP=(?P<skip>\d+)\)"
)
SANITIZERS_RE = re.compile(
    r"\[native_c_sanitizers\]\s+passed=(?P<passed>\d+)\s*\(ASan\+UBSan\),\s*failed=(?P<failed>\d+)"
)
NATIVE_UNIT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("test_menu_logic", re.compile(r"\[native_c_unit_tests\]\s+passed=(?P<passed>\d+).*failed=(?P<failed>\d+)")),
    ("test_dungeon_engine", re.compile(r"\[native_c_dungeon_tests\]\s+passed=(?P<passed>\d+).*failed=(?P<failed>\d+)")),
    ("test_player_world", re.compile(r"\[native_c_player_world\]\s+passed=(?P<passed>\d+),\s*failed=(?P<failed>\d+)")),
    ("test_combat_items_sram", re.compile(r"\[native_c_combat_items_sram\]\s+passed=(?P<passed>\d+),\s*failed=(?P<failed>\d+)")),
    ("test_portable_contract", re.compile(r"\[native_c_portable_contract\]\s+passed=(?P<passed>\d+),\s*failed=(?P<failed>\d+)")),
    ("headless_consumer", re.compile(r"\[headless_consumer\]\s+ok=(?P<ok>\d+)")),
    ("test_fuzz_invariants", re.compile(r"\[native_c_fuzz\]\s+actions=(?P<actions>\d+).*failed=(?P<failed>\d+)")),
    ("test_ai_player", re.compile(r"\[native_c_ai_player\]\s+passed=(?P<passed>\d+),\s*failed=(?P<failed>\d+)")),
)


@dataclass(frozen=True)
class SuiteSpec:
    name: str
    tier: str
    summary_kind: str  # bit_identical | build | native_unit | sanitizers | layout_unit | check_recorder
    mandatory: bool = True
    fast_skip: bool = False
    recorder_name: str | None = None
    require_scenarios: bool = False
    expected_artifacts: tuple[Path, ...] = ()
    requires_suites: tuple[str, ...] = ()


@dataclass
class SuiteResult:
    name: str
    tier: str
    status: str  # PASS, PASS(XF), FAIL, SKIP
    duration_s: float
    detail: str = ""
    output: str = ""
    mandatory: bool = True
    fast_skip: bool = False
    summary_valid: bool = True
    summary_error: str = ""
    passed_checks: int = 0
    known_divergences: int = 0
    xpass: int = 0
    skipped_checks: int = 0
    mandatory_skipped_checks: int = 0
    optional_skipped_checks: int = 0


@dataclass(frozen=True)
class GateEvaluation:
    exit_code: int
    is_partial: bool
    failed_suites: int
    mandatory_skipped_suites: int
    optional_skipped_suites: int
    fast_skipped_suites: int
    missing_mandatory_suites: tuple[str, ...]
    invalid_summary_suites: int
    mandatory_skipped_checks: int
    optional_skipped_checks: int
    total_kd: int
    total_xp: int
    reasons: tuple[str, ...]


def build_default_suite_specs() -> tuple[SuiteSpec, ...]:
    """Canonical ordered list of all verification suites in the Cave Noire regression gate."""
    return (
        SuiteSpec(
            name="asm_bit_identical",
            tier="BIT-IDENTICAL",
            summary_kind="bit_identical",
            expected_artifacts=(REPO_ROOT / "src" / "game.gb", REPO_ROOT / "src" / "game_jp.gb"),
        ),
        SuiteSpec(
            name="asm_det_build",
            tier="BUILD",
            summary_kind="build",
            expected_artifacts=(
                REPO_ROOT / "src" / "asm_deterministic.gb",
                REPO_ROOT / "src" / "asm_deterministic.sym",
            ),
        ),
        SuiteSpec(
            name="native_c_unit_tests",
            tier="UNIT",
            summary_kind="native_unit",
        ),
        SuiteSpec(
            name="native_c_sanitizers",
            tier="UNIT+SAN",
            summary_kind="sanitizers",
        ),
        SuiteSpec(
            name="mutation_sensitivity",
            tier="MUTATION",
            summary_kind="check_recorder",
            recorder_name="mutation_sensitivity",
            require_scenarios=True,
        ),
        SuiteSpec(
            name="gbdk_c_build",
            tier="BUILD",
            summary_kind="build",
            expected_artifacts=(
                REPO_ROOT / "c_src" / "cave_noire_c.gb",
                REPO_ROOT / "c_src" / "cave_noire_c.noi",
            ),
        ),
        SuiteSpec(
            name="gbdk_c_det_build",
            tier="BUILD",
            summary_kind="build",
            expected_artifacts=(
                REPO_ROOT / "c_src" / "cave_noire_c_deterministic.gb",
                REPO_ROOT / "c_src" / "cave_noire_c_deterministic.noi",
            ),
        ),
        SuiteSpec(
            name="layout_manifest_check",
            tier="UNIT",
            summary_kind="layout_unit",
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="text_assets_roundtrip",
            tier="TEXT+CODEC+NC",
            summary_kind="check_recorder",
            fast_skip=False,
            recorder_name="text_assets_roundtrip",
            require_scenarios=True,
            requires_suites=("gbdk_c_build", "gbdk_c_det_build"),
        ),
        SuiteSpec(
            name="gfx_assets_roundtrip",
            tier="GFX+RLE-DP+NC",
            summary_kind="check_recorder",
            fast_skip=False,
            recorder_name="gfx_assets_roundtrip",
            require_scenarios=True,
            requires_suites=("gbdk_c_build", "gbdk_c_det_build"),
        ),
        SuiteSpec(
            name="runner_gate_check",
            tier="RUNNER-GATE",
            summary_kind="check_recorder",
            recorder_name="runner_gate_check",
            require_scenarios=True,
        ),
        SuiteSpec(
            name="repro_infra_check",
            tier="REPRO+EXACT",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="repro_infra_check",
            require_scenarios=False,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="harness_integrity",
            tier="HARNESS",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="harness_integrity",
            require_scenarios=True,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="diff_foundation",
            tier="3-WAY DIFF+HOST-PAR",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="diff_foundation",
            require_scenarios=True,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="c_screen_smoke",
            tier="SMOKE+EXACT",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="c_screen_smoke",
            require_scenarios=False,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="step3_1_oracle_diff",
            tier="EQUIV+REPRO+INV",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="step3_1_oracle_diff",
            require_scenarios=False,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="step3_2_dungeon",
            tier="EQUIV+REPRO+INV",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="step3_2_dungeon",
            require_scenarios=False,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="step3_3_player_world",
            tier="EQUIV+REPRO+EXACT",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="step3_3_player_world",
            require_scenarios=True,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="step3_4_combat_items",
            tier="EQUIV+REPRO+EXACT",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="step3_4_combat_items_sram",
            require_scenarios=True,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="step3_4_5d_monsters",
            tier="3-WAY 26-CLS+COMBAT",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="step3_4_5d_monsters_combat",
            require_scenarios=True,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="step3_4_5e_items_world",
            tier="3-WAY ITEMS+WORLD",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="step3_4_5e_items_world",
            require_scenarios=True,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="step3_4_5f_persistence",
            tier="ASM<->C SRAM+MENUS",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="step3_4_5f_persistence_menus",
            require_scenarios=True,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="step3_4_5g_stress_edges",
            tier="3-WAY EDGES+4Q",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="step3_4_5g_stress_edges",
            require_scenarios=True,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="step3_4_7_alt_frontend",
            tier="4-WAY TUI+SRAM",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="step3_4_7_alt_frontend",
            require_scenarios=True,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="step3_5_visual",
            tier="TIER1-3+APU",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="step3_5_visual_and_audio",
            require_scenarios=True,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="step3_5_1_hardening",
            tier="PAUSE+AUD-NEG+E2E",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="step3_5_1_hardening",
            require_scenarios=True,
            requires_suites=("gbdk_c_build",),
        ),
        SuiteSpec(
            name="dual_parity",
            tier="DUAL PARITY+RNG+FB",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="dual_parity",
            require_scenarios=True,
            requires_suites=("gbdk_c_build", "asm_det_build", "gbdk_c_det_build"),
        ),
        SuiteSpec(
            name="paired_play",
            tier="PAIRED INTERACT+REP",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="paired_play",
            require_scenarios=True,
            requires_suites=("gbdk_c_build", "asm_det_build", "gbdk_c_det_build"),
        ),
        SuiteSpec(
            name="visual_parity",
            tier="VISUAL+CADENCE+NC",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="visual_parity",
            require_scenarios=True,
            requires_suites=("gbdk_c_build", "asm_det_build", "gbdk_c_det_build"),
        ),
        SuiteSpec(
            name="audio_parity",
            tier="AUDIO+64HZ+PCM+NC",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="audio_parity",
            require_scenarios=True,
            requires_suites=("asm_bit_identical", "gbdk_c_build"),
        ),
        SuiteSpec(
            name="ai_player",
            tier="AI+DUAL-PAR+GB-AUTO",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="ai_player",
            require_scenarios=True,
            requires_suites=("gbdk_c_build", "asm_det_build", "gbdk_c_det_build"),
        ),
        SuiteSpec(
            name="curated_replays",
            tier="REPLAYS+BUGS+NC",
            summary_kind="check_recorder",
            fast_skip=True,
            recorder_name="curated_replays",
            require_scenarios=True,
            requires_suites=("asm_det_build", "gbdk_c_det_build"),
        ),
    )


def _validate_suite_output(spec: SuiteSpec, output: str) -> dict[str, object]:
    """Parse and strictly validate a suite's required summary output.

    Returns a dict with:
      summary_valid: bool
      summary_error: str
      checks_ok: bool (False if summary reports failures or mandatory skips)
      passed_checks, known_divergences, xpass, skipped_checks,
      mandatory_skipped_checks, optional_skipped_checks: int
    """
    info: dict[str, object] = {
        "summary_valid": False,
        "summary_error": "",
        "checks_ok": True,
        "passed_checks": 0,
        "known_divergences": 0,
        "xpass": 0,
        "skipped_checks": 0,
        "mandatory_skipped_checks": 0,
        "optional_skipped_checks": 0,
    }

    if spec.summary_kind == "bit_identical":
        if not BIT_IDENTICAL_RE.search(output):
            info["summary_error"] = "missing bit-identical EN+JP verification summary line"
            return info
        missing_art = [str(p) for p in spec.expected_artifacts if not p.is_file() or p.stat().st_size == 0]
        if missing_art:
            info["summary_error"] = f"missing build artifact(s): {', '.join(missing_art)}"
            return info
        info["summary_valid"] = True
        info["passed_checks"] = 2
        return info

    if spec.summary_kind == "build":
        missing_art = [str(p) for p in spec.expected_artifacts if not p.is_file() or p.stat().st_size == 0]
        if missing_art:
            info["summary_error"] = f"missing build artifact(s): {', '.join(missing_art)}"
            return info
        info["summary_valid"] = True
        info["passed_checks"] = max(1, len(spec.expected_artifacts))
        return info

    if spec.summary_kind == "native_unit":
        total_passed = 0
        for label, pat in NATIVE_UNIT_PATTERNS:
            matches = list(pat.finditer(output))
            if not matches:
                info["summary_error"] = f"missing required native summary for {label}"
                return info
            m = matches[-1]
            gd = m.groupdict()
            if "ok" in gd:
                if int(gd["ok"]) != 1:
                    info["summary_valid"] = True
                    info["checks_ok"] = False
                    info["summary_error"] = f"{label} reported ok={gd['ok']}"
                    return info
                total_passed += 1
            elif "actions" in gd:
                acts = int(gd["actions"])
                fails = int(gd["failed"])
                if acts <= 0 or fails > 0:
                    info["summary_valid"] = True
                    info["checks_ok"] = False
                    info["summary_error"] = f"{label} reported actions={acts}, failed={fails}"
                    return info
                total_passed += 1
            else:
                p_cnt = int(gd["passed"])
                f_cnt = int(gd["failed"])
                if p_cnt <= 0 or f_cnt > 0:
                    info["summary_valid"] = True
                    info["checks_ok"] = False
                    info["summary_error"] = f"{label} reported passed={p_cnt}, failed={f_cnt}"
                    return info
                total_passed += p_cnt
        info["summary_valid"] = True
        info["passed_checks"] = total_passed
        return info

    if spec.summary_kind == "sanitizers":
        matches = list(SANITIZERS_RE.finditer(output))
        if not matches:
            info["summary_error"] = "missing [native_c_sanitizers] summary line"
            return info
        m = matches[-1]
        passed = int(m.group("passed"))
        failed = int(m.group("failed"))
        if passed < 10 or failed > 0:
            info["summary_valid"] = passed >= 10
            info["checks_ok"] = False
            info["summary_error"] = f"sanitizers reported passed={passed} (expected >=10), failed={failed}"
            return info
        info["summary_valid"] = True
        info["passed_checks"] = passed
        return info

    if spec.summary_kind == "layout_unit":
        pass_lines = re.findall(r"^PASS \[UNIT\s+\]", output, flags=re.MULTILINE)
        fail_lines = re.findall(r"^FAIL \[UNIT\s+\]", output, flags=re.MULTILINE)
        if len(pass_lines) < 7 or fail_lines:
            info["summary_valid"] = len(pass_lines) >= 7
            info["checks_ok"] = False
            info["summary_error"] = (
                f"layout manifest expected >=7 PASS [UNIT] lines and 0 FAIL, "
                f"got pass={len(pass_lines)}, fail={len(fail_lines)}"
            )
            return info
        info["summary_valid"] = True
        info["passed_checks"] = len(pass_lines)
        return info

    if spec.summary_kind == "check_recorder":
        all_matches = list(CHECK_RECORDER_RE.finditer(output))
        if spec.recorder_name:
            matches = [m for m in all_matches if m.group("suite") == spec.recorder_name]
        else:
            matches = all_matches
        if not matches:
            expected_lbl = f"[{spec.recorder_name}]" if spec.recorder_name else "CheckRecorder"
            info["summary_error"] = f"missing/malformed {expected_lbl} summary line"
            return info

        m = matches[-1]
        suite_lbl = m.group("suite")
        passed = int(m.group("passed"))
        failed = int(m.group("failed"))
        fixture_failed = int(m.group("fixture_failed"))
        kd = int(m.group("kd"))
        xpass = int(m.group("xpass"))
        skipped = int(m.group("skipped"))
        mand_skipped = int(m.group("mand_skipped"))

        if mand_skipped > skipped:
            info["summary_error"] = (
                f"malformed summary for [{suite_lbl}]: mandatory_skipped={mand_skipped} > skipped={skipped}"
            )
            return info

        opt_skipped = skipped - mand_skipped
        info["passed_checks"] = passed
        info["known_divergences"] = kd
        info["xpass"] = xpass
        info["skipped_checks"] = skipped
        info["mandatory_skipped_checks"] = mand_skipped
        info["optional_skipped_checks"] = opt_skipped

        # Validate scenarios= line when required or present
        sc_matches = [sm for sm in SCENARIOS_RE.finditer(output) if sm.group("suite") == suite_lbl]
        if spec.require_scenarios and not sc_matches:
            info["summary_error"] = f"missing required scenarios= summary line for [{suite_lbl}]"
            return info
        sc_failed = 0
        sc_fixt = 0
        if sc_matches:
            sm = sc_matches[-1]
            sc_total = int(sm.group("total"))
            sc_pass = int(sm.group("passed"))
            sc_failed = int(sm.group("failed"))
            sc_fixt = int(sm.group("fixture_failed"))
            sc_xfail = int(sm.group("xfail"))
            sc_skip = int(sm.group("skip"))
            if sc_total <= 0 or (sc_pass + sc_failed + sc_fixt + sc_xfail + sc_skip) != sc_total:
                info["summary_error"] = f"malformed scenarios= counts for [{suite_lbl}]"
                return info

        info["summary_valid"] = True
        err_parts: list[str] = []
        if failed > 0:
            err_parts.append(f"failed={failed}")
        if fixture_failed > 0:
            err_parts.append(f"fixture_failed={fixture_failed}")
        if mand_skipped > 0:
            err_parts.append(f"mandatory_skipped={mand_skipped}")
        if sc_failed > 0 or sc_fixt > 0:
            err_parts.append(f"scenario_failures={sc_failed + sc_fixt}")
        if spec.mandatory and (passed + kd) == 0:
            err_parts.append("empty mandatory suite (0 checks executed)")
        if err_parts:
            info["checks_ok"] = False
            info["summary_error"] = "; ".join(err_parts)
        return info

    info["summary_error"] = f"unknown summary_kind={spec.summary_kind!r}"
    return info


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
    """Validate compile-time _g_model_layout v7 (16-bit capacity) & drift rejection."""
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


def run_suite(spec: SuiteSpec, fn: Callable[[], tuple[bool, str]]) -> SuiteResult:
    print(f"\n>>> [{spec.name}] ({spec.tier})")
    t0 = time.perf_counter()
    try:
        ok, output = fn()
    except Exception as exc:  # noqa: BLE001
        dt = time.perf_counter() - t0
        msg = f"{type(exc).__name__}: {exc}"
        print(f"ERROR: {msg}")
        return SuiteResult(
            name=spec.name,
            tier=spec.tier,
            status="FAIL",
            duration_s=dt,
            detail=msg,
            output=msg,
            mandatory=spec.mandatory,
            fast_skip=spec.fast_skip,
            summary_valid=False,
            summary_error=msg,
        )

    dt = time.perf_counter() - t0
    if output:
        print(output.rstrip())

    parsed = _validate_suite_output(spec, output)
    summary_valid = bool(parsed["summary_valid"])
    summary_error = str(parsed["summary_error"])
    checks_ok = bool(parsed["checks_ok"])
    passed_checks = int(parsed["passed_checks"])  # type: ignore[arg-type]
    kd = int(parsed["known_divergences"])  # type: ignore[arg-type]
    xp = int(parsed["xpass"])  # type: ignore[arg-type]
    sk = int(parsed["skipped_checks"])  # type: ignore[arg-type]
    mand_sk = int(parsed["mandatory_skipped_checks"])  # type: ignore[arg-type]
    opt_sk = int(parsed["optional_skipped_checks"])  # type: ignore[arg-type]

    notes: list[str] = []
    if kd > 0:
        notes.append(f"XFAIL={kd}")
    if xp > 0:
        notes.append(f"XPASS={xp}")
    if mand_sk > 0:
        notes.append(f"MAND_SKIP={mand_sk}")
    if opt_sk > 0:
        notes.append(f"OPT_SKIP={opt_sk}")

    if not summary_valid:
        notes.append(f"INVALID_SUMMARY: {summary_error}")
        status = "FAIL"
    elif not ok or not checks_ok:
        if summary_error:
            notes.append(summary_error)
        status = "FAIL"
    else:
        status = "PASS(XF)" if kd > 0 else "PASS"

    return SuiteResult(
        name=spec.name,
        tier=spec.tier,
        status=status,
        duration_s=dt,
        detail=", ".join(notes),
        output=output,
        mandatory=spec.mandatory,
        fast_skip=spec.fast_skip,
        summary_valid=summary_valid,
        summary_error=summary_error,
        passed_checks=passed_checks,
        known_divergences=kd,
        xpass=xp,
        skipped_checks=sk,
        mandatory_skipped_checks=mand_sk,
        optional_skipped_checks=opt_sk,
    )


def evaluate_gate(
    results: Sequence[SuiteResult],
    expected_specs: Sequence[SuiteSpec],
    *,
    is_fast: bool = False,
) -> GateEvaluation:
    """Evaluate final gate pass/fail decision with fail-closed enforcement.

    Full gate (`is_fast=False`) fails nonzero if ANY of the following occur:
      - Any suite failed (`status == "FAIL"`).
      - Any mandatory suite was skipped (`status == "SKIP"` and `mandatory`).
      - Any expected mandatory suite is missing from `results`.
      - Any executed suite had a missing/malformed summary (`not summary_valid`).
      - Any suite reported skipped mandatory checks (`mandatory_skipped_checks > 0`).

    Partial `--fast` mode (`is_fast=True`) permits ONLY suites with `fast_skip=True`
    to be skipped, still enforces every fail-closed rule on executed fast suites,
    and flags `is_partial=True` so it is never presented as the full gate.
    """
    by_name = {r.name: r for r in results}
    failed_suites = 0
    mandatory_skipped_suites = 0
    optional_skipped_suites = 0
    fast_skipped_suites = 0
    invalid_summary_suites = 0
    mandatory_skipped_checks = 0
    optional_skipped_checks = 0
    total_kd = 0
    total_xp = 0
    reasons: list[str] = []

    for r in results:
        total_kd += r.known_divergences
        total_xp += r.xpass
        mandatory_skipped_checks += r.mandatory_skipped_checks
        optional_skipped_checks += r.optional_skipped_checks

        if r.status == "FAIL":
            failed_suites += 1
        elif r.status == "SKIP":
            if is_fast and r.fast_skip:
                fast_skipped_suites += 1
            elif r.mandatory:
                mandatory_skipped_suites += 1
            else:
                optional_skipped_suites += 1

        if r.status != "SKIP" and not r.summary_valid:
            invalid_summary_suites += 1

    missing_mandatory: list[str] = []
    for spec in expected_specs:
        if spec.mandatory and spec.name not in by_name:
            if not (is_fast and spec.fast_skip):
                missing_mandatory.append(spec.name)

    if failed_suites > 0:
        reasons.append(f"{failed_suites} suite(s) failed")
    if mandatory_skipped_suites > 0:
        reasons.append(f"{mandatory_skipped_suites} mandatory suite(s) skipped")
    if missing_mandatory:
        reasons.append(f"missing mandatory suite(s): {', '.join(missing_mandatory)}")
    if invalid_summary_suites > 0:
        reasons.append(f"{invalid_summary_suites} suite(s) had missing/malformed required summary")
    if mandatory_skipped_checks > 0:
        reasons.append(f"{mandatory_skipped_checks} mandatory check(s)/scenario(s) skipped")

    exit_code = 1 if reasons else 0
    return GateEvaluation(
        exit_code=exit_code,
        is_partial=is_fast and (fast_skipped_suites > 0),
        failed_suites=failed_suites,
        mandatory_skipped_suites=mandatory_skipped_suites,
        optional_skipped_suites=optional_skipped_suites,
        fast_skipped_suites=fast_skipped_suites,
        missing_mandatory_suites=tuple(missing_mandatory),
        invalid_summary_suites=invalid_summary_suites,
        mandatory_skipped_checks=mandatory_skipped_checks,
        optional_skipped_checks=optional_skipped_checks,
        total_kd=total_kd,
        total_xp=total_xp,
        reasons=tuple(reasons),
    )


def build_default_runners(seed: str, stress: int) -> dict[str, Callable[[], tuple[bool, str]]]:
    def sub(cmd: list[str], cwd: Path) -> Callable[[], tuple[bool, str]]:
        def _inner() -> tuple[bool, str]:
            rc, out = _run_subprocess(cmd, cwd)
            return rc == 0, out
        return _inner

    step32_cmd = [sys.executable, str(TOOLS_DIR / "verify_c_step3_2.py"), "--seed", str(seed)]
    if stress > 0:
        step32_cmd.extend(["--stress", str(stress)])

    dp_cmd = [sys.executable, str(TOOLS_DIR / "verify_dual_parity.py"), "--seed", str(seed)]
    if stress > 0:
        dp_cmd.extend(["--extra-seeds", str(stress)])

    return {
        "asm_bit_identical": sub(["make", "verify"], REPO_ROOT / "src"),
        "asm_det_build": sub(["make", "deterministic"], REPO_ROOT / "src"),
        "native_c_unit_tests": sub(["make", "test-native"], REPO_ROOT / "c_src"),
        "native_c_sanitizers": sub(["make", "test-sanitizers"], REPO_ROOT / "c_src"),
        "mutation_sensitivity": sub([sys.executable, str(TOOLS_DIR / "run_mutation_tests.py")], REPO_ROOT),
        "gbdk_c_build": sub(["make"], REPO_ROOT / "c_src"),
        "gbdk_c_det_build": sub(["make", "deterministic"], REPO_ROOT / "c_src"),
        "layout_manifest_check": _check_layout_manifest,
        "text_assets_roundtrip": sub([sys.executable, str(TOOLS_DIR / "verify_text_assets.py")], REPO_ROOT),
        "gfx_assets_roundtrip": sub([sys.executable, str(TOOLS_DIR / "verify_gfx_assets.py")], REPO_ROOT),
        "runner_gate_check": sub([sys.executable, str(TOOLS_DIR / "verify_runner_gate.py")], REPO_ROOT),
        "repro_infra_check": sub([sys.executable, str(TOOLS_DIR / "verify_repro_infra.py")], REPO_ROOT),
        "harness_integrity": sub([sys.executable, str(TOOLS_DIR / "verify_harness_integrity.py")], REPO_ROOT),
        "diff_foundation": sub([sys.executable, str(TOOLS_DIR / "verify_diff_foundation.py"), "--seed", str(seed)], REPO_ROOT),
        "c_screen_smoke": sub([sys.executable, str(TOOLS_DIR / "verify_c_step2.py")], REPO_ROOT),
        "step3_1_oracle_diff": sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_1.py"), "--seed", str(seed)], REPO_ROOT),
        "step3_2_dungeon": sub(step32_cmd, REPO_ROOT),
        "step3_3_player_world": sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_3.py"), "--seed", str(seed)], REPO_ROOT),
        "step3_4_combat_items": sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_4.py"), "--seed", str(seed)], REPO_ROOT),
        "step3_4_5d_monsters": sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_4_5d.py")], REPO_ROOT),
        "step3_4_5e_items_world": sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_4_5e.py")], REPO_ROOT),
        "step3_4_5f_persistence": sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_4_5f.py")], REPO_ROOT),
        "step3_4_5g_stress_edges": sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_4_5g.py")], REPO_ROOT),
        "step3_4_7_alt_frontend": sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_4_7.py")], REPO_ROOT),
        "step3_5_visual": sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_5_visual.py")], REPO_ROOT),
        "step3_5_1_hardening": sub([sys.executable, str(TOOLS_DIR / "verify_c_step3_5_1.py")], REPO_ROOT),
        "dual_parity": sub(dp_cmd, REPO_ROOT),
        "paired_play": sub([sys.executable, str(TOOLS_DIR / "verify_paired_play.py")], REPO_ROOT),
        "visual_parity": sub([sys.executable, str(TOOLS_DIR / "verify_visual_parity.py")], REPO_ROOT),
        "audio_parity": sub([sys.executable, str(TOOLS_DIR / "verify_audio_parity.py")], REPO_ROOT),
        "ai_player": sub([sys.executable, str(TOOLS_DIR / "verify_ai_player.py")], REPO_ROOT),
        "curated_replays": sub([sys.executable, str(TOOLS_DIR / "verify_curated_replays.py")], REPO_ROOT),
    }


def execute_suites(
    specs: Sequence[SuiteSpec],
    runners: dict[str, Callable[[], tuple[bool, str]]],
    *,
    is_fast: bool = False,
    skip_overrides: dict[str, str] | None = None,
) -> list[SuiteResult]:
    """Execute a suite plan respecting `--fast`, prerequisite suites, and optional skips."""
    results: list[SuiteResult] = []
    status_by_name: dict[str, str] = {}
    skip_map = skip_overrides or {}

    for spec in specs:
        if is_fast and spec.fast_skip:
            res = SuiteResult(
                name=spec.name,
                tier=spec.tier,
                status="SKIP",
                duration_s=0.0,
                detail="--fast (partial run)",
                mandatory=spec.mandatory,
                fast_skip=spec.fast_skip,
            )
            results.append(res)
            status_by_name[spec.name] = res.status
            continue

        if spec.name in skip_map:
            res = SuiteResult(
                name=spec.name,
                tier=spec.tier,
                status="SKIP",
                duration_s=0.0,
                detail=skip_map[spec.name],
                mandatory=spec.mandatory,
                fast_skip=spec.fast_skip,
            )
            results.append(res)
            status_by_name[spec.name] = res.status
            continue

        failed_deps = [dep for dep in spec.requires_suites if status_by_name.get(dep) != "PASS"]
        if failed_deps:
            res = SuiteResult(
                name=spec.name,
                tier=spec.tier,
                status="SKIP",
                duration_s=0.0,
                detail=f"prerequisite failed: {', '.join(failed_deps)}",
                mandatory=spec.mandatory,
                fast_skip=spec.fast_skip,
            )
            results.append(res)
            status_by_name[spec.name] = res.status
            continue

        runner = runners.get(spec.name)
        if runner is None:
            # Missing runner for a declared suite -> omit so evaluate_gate catches missing mandatory suite
            continue

        res = run_suite(spec, runner)
        results.append(res)
        status_by_name[spec.name] = res.status

    return results


def print_summary_and_verdict(results: Sequence[SuiteResult], verdict: GateEvaluation) -> None:
    print("\n" + "=" * 96)
    print(f"{'SUITE':24s} {'TIER':18s} {'STATUS':10s} {'TIME':8s}  NOTE")
    print("-" * 96)
    for r in results:
        print(f"{r.name:24s} {r.tier:18s} {r.status:10s} {r.duration_s:6.2f}s  {r.detail}")
    print("=" * 96)
    print(
        f"Summary: suites={len(results)}, failed={verdict.failed_suites}, "
        f"mandatory_skipped_suites={verdict.mandatory_skipped_suites}, "
        f"optional_skipped_suites={verdict.optional_skipped_suites}, "
        f"fast_skipped_suites={verdict.fast_skipped_suites}, "
        f"invalid_summaries={verdict.invalid_summary_suites}, "
        f"mandatory_skipped_checks={verdict.mandatory_skipped_checks}, "
        f"optional_skipped_checks={verdict.optional_skipped_checks}, "
        f"known_divergences(XFAIL)={verdict.total_kd}, unexpected_passes(XPASS)={verdict.total_xp}"
    )

    if verdict.exit_code != 0:
        label = "PARTIAL RUN (--fast) FAILED" if verdict.is_partial else "FULL REGRESSION GATE FAILED"
        print(f"{label}: {'; '.join(verdict.reasons)}.")
    elif verdict.is_partial:
        print(
            f"PARTIAL RUN (--fast) PASSED: {verdict.fast_skipped_suites} mandatory PyBoy suite(s) "
            f"intentionally skipped; THIS IS NOT THE FULL REGRESSION GATE. "
            f"Run 'python tools/run_tests.py' for the full gate."
        )
    elif verdict.total_kd > 0:
        print(
            f"FULL REGRESSION GATE PASSED WITH {verdict.total_kd} EXPLICIT KNOWN DIVERGENCE(S) "
            f"(XFAIL — NOT passing equivalence)."
        )
    else:
        opt_note = ""
        if verdict.optional_skipped_suites or verdict.optional_skipped_checks:
            opt_note = (
                f" (with {verdict.optional_skipped_suites} optional skipped suite(s) and "
                f"{verdict.optional_skipped_checks} optional skipped check(s))"
            )
        print(f"FULL REGRESSION GATE PASSED{opt_note}.")


def main(
    argv: Sequence[str] | None = None,
    *,
    suite_specs: Sequence[SuiteSpec] | None = None,
    runners: dict[str, Callable[[], tuple[bool, str]]] | None = None,
    skip_overrides: dict[str, str] | None = None,
) -> int:
    parser = argparse.ArgumentParser(description="Run the Cave Noire verification suite.")
    parser.add_argument(
        "--fast",
        action="store_true",
        help="Partial run: skip headless PyBoy emulator suites (NOT the full regression gate)",
    )
    parser.add_argument("--seed", default="0x1991", help="uint16 RNG seed for differential tests (default: 0x1991)")
    parser.add_argument("--stress", type=int, default=0, help="Add N seeded ASM-vs-C differential stress cases")
    args = parser.parse_args(argv)

    specs = tuple(suite_specs) if suite_specs is not None else build_default_suite_specs()
    runner_map = runners if runners is not None else build_default_runners(args.seed, args.stress)

    results = execute_suites(specs, runner_map, is_fast=args.fast, skip_overrides=skip_overrides)
    verdict = evaluate_gate(results, specs, is_fast=args.fast)
    print_summary_and_verdict(results, verdict)
    return verdict.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
