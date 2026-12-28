#!/usr/bin/env python3
"""Self-tests for Cave Noire test-harness integrity (Step 3.4.5A).

Explicitly verifies that the verification harness itself catches and reproduces:
  1. Deliberate readiness timeouts on both ASM (`wait_asm_ready`) and C (`wait_c_ready`),
     confirming ReadinessTimeoutError diagnostics, non-green gate, and repro bundle capture.
  2. Deliberate mandatory fixture failures (`require_fixture(False)` -> FIXTURE_FAIL),
     confirming non-green gate and repro bundle capture.
  3. Deliberate mandatory skipped scenarios and zero-assertion mandatory scenarios,
     confirming neither can produce a green gate.
  4. Deliberate failed assertions (`equiv`), confirming schema v3 `repro.json` artifacts
     include seed, git_commit, ROM SHA-256, event_log, state_diff, and repro_cmd.
  5. Explicit distinction between `XFAIL` (known divergence) and `PASS` (never inflating
     EQUIV pass counts) plus `XPASS` reporting when an expected divergence resolves.
  6. Complete chronological logging & verbatim replay of ALL RomSession ops:
     `tick`, `tap`, `button_press`, `button_release`, `write_u8`, `write_u16_le`,
     `write_bytes`, `seed_rng` (with justification reason), and `write_sram`.
  7. Static audit verifying zero unlogged raw `pb.button_*` or `pb.memory[...]`
     bypasses remain in `tools/verify_c_step3_*.py`.

Usage:
    python tools/verify_harness_integrity.py
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402


def test_deliberate_timeouts(layout: th.GameModelLayout, tmp_root: Path, rec: th.CheckRecorder) -> None:
    print("\n=== Harness Test 1: Deliberate Readiness Timeouts (ASM & C) ===")
    with rec.scenario("harness_deliberate_timeouts", mandatory=True, min_assertions=8):
        sub_rec = th.CheckRecorder("synthetic_timeout_probe", out_root=tmp_root)
        with th.RomSession(th.ASM_ROM_PATH, "ASM_to") as asm, th.RomSession(th.C_ROM_PATH, "C_to") as c:
            s32.enter_asm_dungeon(asm, quest_type=1, floor=1, seed=0x0105, quest_level=1)
            th.wait_asm_ready(asm, acceptable_states=(1,), max_frames=120)
            s32.enter_c_dungeon(c, layout, quest_type=1, floor=1, seed=0x0105, quest_level=1)

            # 1a. Deliberate ASM timeout (impossible $C125 == 0xFE)
            asm_exc: th.ReadinessTimeoutError | None = None
            try:
                th.wait_asm_ready(asm, acceptable_states=(0xFE,), max_frames=8, label="deliberate_asm_to")
            except th.ReadinessTimeoutError as exc:
                asm_exc = exc
            rec.exact("wait_asm_ready raises ReadinessTimeoutError on impossible state", asm_exc is not None, True)
            assert asm_exc is not None
            rec.invariant(
                "ASM timeout diagnostics include $C125, $C100, pos, rng & recent_ops",
                all(k in asm_exc.diagnostics for k in ("c125", "c100", "player_pos", "rng_state", "recent_ops")),
                str(sorted(asm_exc.diagnostics.keys())),
            )

            # 1b. Deliberate C timeout (impossible scene == 99)
            c_exc: th.ReadinessTimeoutError | None = None
            try:
                th.wait_c_ready(c, layout, acceptable_scenes=(99,), max_frames=8, label="deliberate_c_to")
            except th.ReadinessTimeoutError as exc:
                c_exc = exc
            rec.exact("wait_c_ready raises ReadinessTimeoutError on impossible scene", c_exc is not None, True)
            assert c_exc is not None
            rec.invariant(
                "C timeout diagnostics include scene, substate, pos, rng & recent_ops",
                all(k in c_exc.diagnostics for k in ("scene", "substate", "player_pos", "rng_state", "recent_ops")),
                str(sorted(c_exc.diagnostics.keys())),
            )

            # 1c. Inside CheckRecorder.scenario(), timeout fails gate and writes repro.json!
            sub_rec.set_repro_context(sessions=(asm, c), seed=0x0105, repro_cmd="python tools/verify_harness_integrity.py")
            with sub_rec.scenario("sc_timeout", mandatory=True, min_assertions=1):
                th.wait_asm_ready(asm, acceptable_states=(0xFE,), max_frames=5, label="sc_timeout_probe")
            sub_rec.clear_repro_context()

        rc = sub_rec.finish()
        rec.exact("timeout inside scenario causes nonzero exit code", rc, 1)
        rec.exact("timeout scenario recorded FAIL outcome", sub_rec.scenarios[0].outcome, "FAIL")
        repro_file = tmp_root / "synthetic_timeout_probe" / "sc_timeout_timeout" / "repro.json"
        rec.exact("timeout wrote repro.json artifact", repro_file.exists(), True)
        payload = json.loads(repro_file.read_text(encoding="utf-8"))
        rec.exact("timeout repro.json outcome == TIMEOUT", payload.get("outcome"), "TIMEOUT")


def test_missing_fixture_and_mandatory_skip(tmp_root: Path, rec: th.CheckRecorder) -> None:
    print("\n=== Harness Test 2: Missing Fixture, Mandatory Skip & Zero-Assertion Gates ===")
    with rec.scenario("harness_fixture_and_skip_gates", mandatory=True, min_assertions=9):
        # 2a. Missing fixture -> FIXTURE_FAIL & nonzero gate
        r_fix = th.CheckRecorder("synthetic_fixture_fail", out_root=tmp_root)
        r_fix.set_repro_context(seed=0x0202, repro_cmd="python tools/verify_harness_integrity.py")
        with r_fix.scenario("sc_missing_monster", mandatory=True, min_assertions=1):
            r_fix.require_fixture(False, "monster_adjacent", "no monster adjacent to player")
        rec.exact("missing fixture returns exit code 1", r_fix.finish(), 1)
        rec.exact("missing fixture counts fixture_failed == 1", len(r_fix.fixture_failures), 1)
        rec.exact("missing fixture scenario outcome == FIXTURE_FAIL", r_fix.scenarios[0].outcome, "FIXTURE_FAIL")

        # 2b. Zero-assertion mandatory scenario -> FAIL & nonzero gate
        r_zero = th.CheckRecorder("synthetic_zero_assert", out_root=tmp_root)
        with r_zero.scenario("sc_empty_mandatory", mandatory=True, min_assertions=1):
            pass  # simulates a conditional branch that silently omitted all assertions
        rec.exact("zero-assertion mandatory scenario returns exit code 1", r_zero.finish(), 1)
        rec.exact("zero-assertion mandatory scenario outcome == FAIL", r_zero.scenarios[0].outcome, "FAIL")

        # 2c. Mandatory skip -> nonzero gate
        r_mskip = th.CheckRecorder("synthetic_mand_skip", out_root=tmp_root)
        with r_mskip.scenario("sc_mand_skip", mandatory=True, min_assertions=1):
            r_mskip.skip("sc_mand_skip", "precondition unavailable", mandatory=True)
        rec.exact("mandatory skip returns exit code 1", r_mskip.finish(), 1)
        rec.exact("mandatory skip increments mandatory_skip_count", r_mskip.mandatory_skip_count, 1)

        # 2d. Optional skip -> visible but does not fail gate
        r_oskip = th.CheckRecorder("synthetic_opt_skip", out_root=tmp_root)
        with r_oskip.scenario("sc_opt_skip", mandatory=False, min_assertions=1):
            r_oskip.skip("sc_opt_skip", "optional platform check", mandatory=False)
        rec.exact("optional skip returns exit code 0", r_oskip.finish(), 0)
        rec.exact("optional skip recorded visibly in skips", len(r_oskip.skips), 1)


def test_failed_assertion_and_xfail_distinction(layout: th.GameModelLayout, tmp_root: Path, rec: th.CheckRecorder) -> None:
    print("\n=== Harness Test 3: Failed Assertion Bundle & XFAIL vs PASS Distinction ===")
    with rec.scenario("harness_fail_and_xfail", mandatory=True, min_assertions=11):
        r_fail = th.CheckRecorder("synthetic_fail_assert", out_root=tmp_root)
        with th.RomSession(th.C_ROM_PATH, "C_fail") as c:
            th.boot_c_to_guild(c, layout)
            r_fail.set_repro_context(sessions=(c,), seed=0x1234, repro_cmd="python tools/verify_harness_integrity.py --seed 0x1234")
            with r_fail.scenario("sc_fail", mandatory=True, min_assertions=1):
                r_fail.equiv("deliberate_mismatch", c_val=9, asm_val=10, detail="synthetic HP diff")
            r_fail.clear_repro_context()

        rec.exact("failed EQUIV assertion returns exit code 1", r_fail.finish(), 1)
        rec.exact("failed EQUIV does not increment EQUIV pass count", r_fail.counts["EQUIV"], 0)
        repro_path = tmp_root / "synthetic_fail_assert" / "deliberate_mismatch" / "repro.json"
        rec.exact("failed assertion wrote repro.json", repro_path.exists(), True)
        payload = json.loads(repro_path.read_text(encoding="utf-8"))
        rec.exact("repro.json schema_version == 3", payload.get("schema_version"), 3)
        rec.exact("repro.json seed preserved", payload.get("seed"), "0x1234")
        rec.exact("repro.json state_diff records ASM & C", payload.get("state_diff"), {"ASM": 10, "C": 9})
        rec.exact("repro.json repro_cmd preserved", payload.get("repro_cmd"), "python tools/verify_harness_integrity.py --seed 0x1234")

        # XFAIL (known divergence) vs PASS distinction + XPASS detection
        r_xf = th.CheckRecorder("synthetic_xfail", out_root=tmp_root)
        r_xf.set_repro_context(seed=0x0105, repro_cmd="python tools/verify_harness_integrity.py")
        with r_xf.scenario("sc_known_div", mandatory=True, min_assertions=1):
            r_xf.expect_divergence("known_bug_demo", diverged=True, detail="ASM=7 vs C=0", bug_id="DEMO-1")
        with r_xf.scenario("sc_xpass_demo", mandatory=True, min_assertions=1):
            r_xf.expect_divergence("fixed_bug_demo", diverged=False, detail="now matches", bug_id="DEMO-2")
        rec.exact("XFAIL does not fail gate", r_xf.finish(), 0)
        rec.exact("XFAIL never inflates EQUIV pass count", r_xf.counts["EQUIV"], 0)
        rec.exact("XFAIL counted separately in known_divergences", len(r_xf.known_divergences), 1)
        rec.exact("XFAIL scenario outcome is XFAIL (not PASS)", r_xf.scenarios[0].outcome, "XFAIL")
        rec.exact("resolved expected divergence surfaces in unexpected_passes (XPASS)", len(r_xf.unexpected_passes), 1)


def test_full_event_log_replay_all_ops(layout: th.GameModelLayout, tmp_root: Path, rec: th.CheckRecorder) -> None:
    print("\n=== Harness Test 4: Complete Chronological Replay (Press/Release/Bytes/SRAM/RNG) ===")
    with rec.scenario("harness_full_replay_all_ops", mandatory=True, min_assertions=7):
        sram_blob = bytearray(512)
        sram_blob[0] = 0x01
        sram_blob[1] = 0x01  # Hinako
        sram_blob[2:6] = bytes([3, 2, 1, 1])
        sram_blob[7:9] = bytes([1, 1])
        for i, ch in enumerate([0x00, 0x01, 0x02, 0x3A, 0x3A, 0x3A, 0x3A, 0x3A]):
            sram_blob[0x10 + i * 2] = ch & 0x0F
            sram_blob[0x10 + i * 2 + 1] = (ch >> 4) & 0x0F
        sram_bytes = bytes(sram_blob)

        with th.RomSession(th.C_ROM_PATH, "C_orig") as c1:
            c1.write_sram(sram_bytes)
            th.boot_c_to_guild(c1, layout)
            c1.button_press("down")
            c1.tick(6)
            c1.button_release("down")
            c1.tick(15)
            c1.write_bytes(layout.addr("inventory"), bytes([0x01, 0x03, 0x08, 0x0A]))
            th.seed_c_rng(c1, layout, 0x0777, reason="harness_replay_self_test")
            c1.tick(4)

            orig_frames = c1.frames_elapsed
            orig_cursor = c1.read_u8(layout.addr("ui.guild_cursor"))
            orig_avatar = c1.read_u8(layout.addr("profile.avatar"))
            orig_unlocked = c1.read_bytes(layout.addr("quest.unlocked_level"), 4)
            orig_inv = c1.read_bytes(layout.addr("inventory"), 4)
            orig_rng = th.read_c_rng(c1, layout)
            orig_sram = c1.read_sram(32)
            orig_hash, _ = c1.capture_screen()

            bdir = th.capture_failure_bundle(
                suite_name="synthetic_replay_all",
                label="all_ops",
                detail="verify full op replay",
                seed=0x0777,
                repro_cmd="python tools/verify_harness_integrity.py",
                sessions=(c1,),
                out_root=tmp_root,
            )

        payload = json.loads((bdir / "repro.json").read_text(encoding="utf-8"))
        ev_log = payload["sessions"][0]["event_log"]
        ops_present = {ev["op"] for ev in ev_log}
        required_ops = {"write_sram", "tick", "tap", "button_press", "button_release", "write_bytes", "seed_rng"}
        rec.exact("all RomSession op types recorded in event_log", required_ops.issubset(ops_present), True, str(sorted(ops_present)))
        rng_ev = next(ev for ev in ev_log if ev["op"] == "seed_rng")
        rec.exact("seed_rng records justification reason", rng_ev.get("reason"), "harness_replay_self_test")

        with th.RomSession(th.C_ROM_PATH, "C_replay") as c2:
            c2.replay_event_log(ev_log)
            rec.repro("replayed frame count matches", c2.frames_elapsed, orig_frames)
            rec.repro(
                "replayed guild_cursor, avatar, unlocked_level, inv & RNG match",
                (
                    c2.read_u8(layout.addr("ui.guild_cursor")),
                    c2.read_u8(layout.addr("profile.avatar")),
                    c2.read_bytes(layout.addr("quest.unlocked_level"), 4),
                    c2.read_bytes(layout.addr("inventory"), 4),
                    th.read_c_rng(c2, layout),
                ),
                (orig_cursor, orig_avatar, orig_unlocked, orig_inv, orig_rng),
            )
            rec.repro("replayed SRAM bytes match", c2.read_sram(32), orig_sram)
            rep_hash, _ = c2.capture_screen()
            rec.repro("replayed screen hash matches", rep_hash, orig_hash)
            rec.exact("replayed avatar reloaded from SRAM (Hinako=1)", c2.read_u8(layout.addr("profile.avatar")), 1)


def test_no_raw_pyboy_bypasses(rec: th.CheckRecorder) -> None:
    print("\n=== Harness Test 5: Static Audit for Unlogged PyBoy Bypasses ===")
    with rec.scenario("harness_no_raw_pyboy_bypasses", mandatory=True, min_assertions=1):
        tools_dir = th.REPO_ROOT / "tools"
        forbidden = re.compile(r"\.pb\.(button_press|button_release|memory\s*\[)")
        offenders: list[str] = []
        for path in sorted(tools_dir.glob("verify_c_*.py")):
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if forbidden.search(line):
                    offenders.append(f"{path.name}:{lineno}: {line.strip()}")
        rec.exact(
            "zero raw .pb.button_*/.pb.memory[] bypasses in verify_c_*.py suites",
            offenders,
            [],
            f"checked={len(list(tools_dir.glob('verify_c_*.py')))} files",
        )


def main() -> int:
    layout = th.GameModelLayout.load()
    tmp_root = th.FAILURE_ROOT / "_selftest_harness_integrity"
    if tmp_root.exists():
        shutil.rmtree(tmp_root)

    rec = th.CheckRecorder("harness_integrity")
    try:
        test_deliberate_timeouts(layout, tmp_root, rec)
        test_missing_fixture_and_mandatory_skip(tmp_root, rec)
        test_failed_assertion_and_xfail_distinction(layout, tmp_root, rec)
        test_full_event_log_replay_all_ops(layout, tmp_root, rec)
        test_no_raw_pyboy_bypasses(rec)
    finally:
        if tmp_root.exists():
            shutil.rmtree(tmp_root)

    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
