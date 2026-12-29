#!/usr/bin/env python3
"""Automated verification suite for Default Paired Interactive Development.

Exercises the EXACT same input, action-boundary synchronization, mapped-state,
ordered-RNG, visual-policy, and failure-bundle replay path used by interactive
human play (`tools/paired_session.py` + `tools/play_paired.py`):

  PP1. Cold-boot scripted play across all interactive menus (Guild, Guild Stats
       P1/P2, Guild cursor wrap regression, Config Submenu/Rename/Avatar/Name
       with 512/512 SRAM parity, Quest/Level/Confirm/CharSheet/Loadout) into
       multi-turn B1F dungeon play (movement, targeting, combat, Pause, Item
       Menu), plus measured responsiveness across `--visuals fast|full|off`.
  PP2. Deliberate state/gameplay divergence via disposable 1-byte-mutated ROM
       (`0xAE10` Monster L1 target 3->4): halts immediately at step 3, saves a
       complete schema-v3 bundle, and verifies verbatim CLI `--replay`
       reproduces the exact divergence (and passes when replayed on clean ROM).
  PP3. Deliberate RNG divergence (both disposable ROM boot-seed mutation at
       `$0182` with `--replay` verification AND mid-dungeon WRAM RNG drift
       caught as `RNG_CALL_MISMATCH` on the very next RNG-consuming action).
  PP4. Missing required instrumentation signal & fail-closed controls:
       detached `AsmRngTracer` hook, corrupted `_g_det_rng_log` magic,
       latched 64-entry C RNG log overflow, and missing deterministic ROM in
       default `--mode paired` (refuses standalone fallback).
  PP5. Default launch mode (`paired`), explicit standalone/natural-RNG
       diagnostic mode resolution, and release C build isolation (confirming
       `_g_det_rng_log` is absent from release `c_src/cave_noire_c.noi`).

Usage:
    python tools/verify_paired_play.py
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))
import paired_session as ps  # noqa: E402
import play_paired as pp  # noqa: E402
import test_harness as th  # noqa: E402

SUITE_NAME = "paired_play"

# Full interactive script exercising Guild Stats, Config/Rename/Avatar/Name,
# Guild cursor UP wrap regression (Bank 1 $6505), Quest/Level/Confirm/CharSheet/Loadout,
# B1F entry, movement, Pause Menu, and Item Menu.
FULL_MENU_DUNGEON_SCRIPT = (
    "start+left+b,a,a,"                 # Guild Stats Page 1 -> Page 2 -> Guild
    "down,a,down,a,left,a,"             # Config -> Opt 2 Rename -> Confirm OK -> Avatar
    "right,a,a,left,up,a,"              # Hinako -> Name Entry -> type 'A', wrap to END -> Guild (SRAM save)
    "up,up,"                            # Guild cursor UP wrap regression: 0->1->0 (Bank 1 $6505)
    "a,a,a,a,a,a,"                      # Quest Select -> Level -> Confirm -> CharSheet -> Loadout -> B1F
    "up,up,start,b,a,b"                 # Dungeon move, wall-bump, Pause Menu open/close, Item Menu open/close
)

# Multi-turn B1F combat & exploration script on seed 0x0105 (reaches TARGET_ADJ & attacks)
DUNGEON_COMBAT_SCRIPT = "a,a,a,a,a,a,up,up,down,down,right,left,start,b,a,b"


def _run_cli(args: list[str]) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(TOOLS_DIR / "play_paired.py"), *args],
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return proc.returncode, proc.stdout


def test_pp1_scripted_interactive_path_and_latency(tmp_root: Path, rec: th.CheckRecorder) -> None:
    print("\n=== Paired Play PP1: End-to-End Interactive Path, Guild Wrap Regression & Latency ===")
    with rec.scenario("pp1_interactive_path_and_latency", mandatory=True, min_assertions=10):
        # 1a. Full CLI scripted run across all menus + Config/Name + SRAM + Guild wrap + B1F dungeon
        rc, out = _run_cli([
            "--script", FULL_MENU_DUNGEON_SCRIPT,
            "--visuals", "fast",
            "--failure-root", str(tmp_root),
            "--label", "pp1_cli",
        ])
        rec.equiv("PP1a CLI full menu+Config+SRAM+Guild-wrap+dungeon paired script exits 0", rc, 0, out.strip().splitlines()[-1] if out.strip() else "")
        rec.exact("PP1a CLI reports 29 actions with 0 discrepancies", "29 actions, 0 discrepancies" in out, True)

        # 1b. Direct PairedParitySession inspection: verify mandatory comparisons > 0 on every step
        #     and benchmark fast vs full vs off visual policies on identical combat/dungeon trace
        bench_stats: dict[str, dict[str, float]] = {}
        for vmode in ("fast", "full", "off"):
            actions = pp._parse_script_actions(DUNGEON_COMBAT_SCRIPT)
            with ps.PairedParitySession(
                seed=0x0105,
                policy=ps.ComparisonPolicy(visual_mode=vmode),
                session_label=f"pp1_bench_{vmode}",
                failure_root=tmp_root,
            ) as sess:
                assert sess.last_outcome is not None
                all_ok = sess.last_outcome.ok
                min_comps = sess.last_outcome.comparisons_run
                phases_seen = {sess.last_outcome.phase}
                for act in actions:
                    res = sess.step(act)
                    all_ok = all_ok and res.ok
                    min_comps = min(min_comps, res.comparisons_run)
                    phases_seen.add(res.phase)
                bench_stats[vmode] = sess.latency_summary()
                tiers = dict(sess.visual_tier_counts)
                rec.equiv(
                    f"PP1b seed=0x0105 paired dungeon trace passes cleanly under visuals={vmode}",
                    (all_ok, min_comps > 0, "EXPLORE" in phases_seen, "PAUSE_MENU" in phases_seen, "ITEM_MENU" in phases_seen),
                    (True, True, True, True, True),
                    f"p50={bench_stats[vmode]['p50_ms']:.1f}ms p95={bench_stats[vmode]['p95_ms']:.1f}ms max={bench_stats[vmode]['max_ms']:.1f}ms tiers={tiers}",
                )

        # 1c. Verify manual diagnostic snapshot bundle works cleanly
        with ps.PairedParitySession(
            seed=0x1991,
            policy=ps.ComparisonPolicy(visual_mode="fast"),
            session_label="pp1_snap",
            failure_root=tmp_root,
        ) as sess:
            sess.step("a")
            bdir = sess.save_diagnostic_bundle(label="manual", detail="self-test snapshot")
            repro = json.loads((bdir / "repro.json").read_text(encoding="utf-8"))
            rec.exact("PP1c manual diagnostic bundle captures schema_version=3 & action_history",
                      (repro.get("schema_version"), repro.get("extra", {}).get("action_history")),
                      (3, ["a"]))

        # 1d. Honest sanity check on measured responsiveness
        rec.invariant(
            "PP1d interactive latency measured across fast/full/off policies",
            bench_stats["fast"]["p50_ms"] > 0 and bench_stats["off"]["p50_ms"] > 0,
            f"fast_p50={bench_stats['fast']['p50_ms']}ms, full_p50={bench_stats['full']['p50_ms']}ms, off_p50={bench_stats['off']['p50_ms']}ms",
        )
        rec.exact("PP1e Guild UP wrap verified at step 16/17 in paired CLI output",
                  "[step 016] up" in out and "[step 017] up" in out, True)
        rec.exact("PP1f Item Loadout rolled 3 RNG calls & B1F rolled 6 RNG calls",
                  "ITEM_LOADOUT RNG=0x0841(+3)" in out and "RNG=0x01BC(+6)" in out, True)

        # 1g. Live combat, TARGET_ADJ (including ANIM-FROZEN-PHASE), Heal POPUP_STAT & B2F stairs descent
        import diff_engine as de
        import verify_dual_parity as vdp
        with ps.PairedParitySession(
            seed=0x1991,
            policy=ps.ComparisonPolicy(visual_mode="fast"),
            session_label="pp1_combat_b2f",
            failure_root=tmp_root,
        ) as sess:
            for a in ("a", "a", "a", "a", "a", "a"):
                r = sess.step(a)
                rec.require_fixture(r.ok, f"pp1g_enter_{a}", r.failure_detail)
            exp = vdp.ParityDungeonExplorer(1, exercise_drop=False, exercise_pause=False)
            combat_ok = True
            seen_phases: set[str] = set()
            max_floor = 1
            for i in range(1, 25):
                assert sess.c is not None
                snap = de.extract_gb_c_normalized(sess.c, sess.layout, i, "")
                act = exp.choose_action(snap, i)
                r = sess.step(act)
                seen_phases.add(r.phase)
                max_floor = max(max_floor, sess.c.read_u8(sess.layout.addr("current_floor")))
                if not r.ok:
                    combat_ok = False
                    break
            clat = sess.latency_summary()
            rec.equiv(
                "PP1g live Q1 0x1991 combat + TARGET_ADJ + Heal POPUP_STAT + B2F stairs descent via PairedParitySession",
                (combat_ok, "TARGET_ADJ" in seen_phases, "POPUP_STAT" in seen_phases, max_floor >= 2),
                (True, True, True, True),
                f"p50={clat['p50_ms']:.1f}ms p95={clat['p95_ms']:.1f}ms max={clat['max_ms']:.1f}ms tiers={sess.visual_tier_counts}",
            )


def test_pp2_deliberate_state_divergence_and_replay(tmp_root: Path, rec: th.CheckRecorder) -> None:
    print("\n=== Paired Play PP2: Deliberate State Divergence, Identity-Verified Replay & CLI Negative Controls ===")
    with rec.scenario("pp2_deliberate_state_divergence_and_replay", mandatory=True, min_assertions=14):
        # Create a disposable 1-byte mutated copy of src/asm_deterministic.gb:
        # Bank 2 $6E10 (file offset 0xAE10) = Monster L1 target: 3 -> 4.
        mut_rom = tmp_root / "asm_det_mut_target.gb"
        orig_asm_bytes = th.ASM_DET_ROM_PATH.read_bytes()
        blob = bytearray(orig_asm_bytes)
        rec.require_fixture(blob[0xAE10] == 3, "locate_asm_q1_l1_target", f"byte@0xAE10={blob[0xAE10]}")
        blob[0xAE10] = 4
        mut_rom_bytes_4 = bytes(blob)
        mut_rom.write_bytes(mut_rom_bytes_4)

        # Run real CLI scripted paired play (4 actions; MUST halt at step 3 on QUEST_CONFIRM!)
        rc_fail, out_fail = _run_cli([
            "--script", "a,a,a,a",
            "--asm-rom", str(mut_rom),
            "--failure-root", str(tmp_root),
            "--label", "pp2_state_div",
        ])
        rec.exact("PP2a deliberate state discrepancy exits nonzero (rc=1)", rc_fail, 1)
        rec.exact("PP2a halts immediately at step 3 (never runs step 4)",
                  "step 3 (a)" in out_fail and "[step 004]" not in out_fail, True)

        bundles = sorted((tmp_root / ps.PAIRED_FAILURE_SUITE).glob("pp2_state_div_step003_*"))
        rec.require_fixture(len(bundles) == 1, "pp2_bundle_created", f"found={bundles}")
        bdir = bundles[0]
        repro_path = bdir / "repro.json"
        rec.exact("PP2b failure bundle contains repro.json, paired screenshots & savestates",
                  all((bdir / fn).is_file() for fn in ("repro.json", "ASM_DET.state", "GB_C_DET.state", "ASM_DET_screen.png", "GB_C_DET_screen.png")),
                  True)

        payload = json.loads(repro_path.read_text(encoding="utf-8"))
        extra = payload.get("extra", {})
        init_c = extra.get("initial_conditions", {})
        rec.exact("PP2b repro.json records ROM+.noi SHA-256, layout metadata, seed, policy, action_history & signature",
                  (
                      payload.get("schema_version") == 3,
                      bool(payload.get("git_commit")),
                      bool(init_c.get("asm_rom_sha256")) and bool(init_c.get("c_rom_sha256")) and bool(init_c.get("c_noi_sha256")),
                      init_c.get("layout_version") == th.LAYOUT_VERSION,
                      payload.get("seed") == "0x1991",
                      extra.get("action_history") == ["a", "a", "a"],
                      bool((payload.get("first_divergence") or {}).get("divergence_signature")),
                  ),
                  (True, True, True, True, True, True, True))
        rec.exact("PP2b state_diff identifies quest_target ASM=4 vs C=3",
                  payload.get("state_diff", {}).get("quest_target"),
                  {"ASM": 4, "C": 3})

        # 2c. Identity-verified normal CLI --replay --expect-divergence -> EXACT_REPRODUCTION (rc=0)
        rc_rep, out_rep = _run_cli([
            "--replay", str(bdir),
            "--expect-divergence",
            "--failure-root", str(tmp_root),
        ])
        rec.exact("PP2c normal CLI --replay --expect-divergence achieves IDENTITY_VERIFIED EXACT_REPRODUCTION (rc=0)",
                  (
                      rc_rep == 0,
                      "Replay identity: IDENTITY_VERIFIED" in out_rep,
                      "match=EXACT_REPRODUCTION" in out_rep,
                      "reproduced_exact=True" in out_rep,
                  ),
                  (True, True, True, True),
                  out_rep.strip().splitlines()[0] if out_rep.strip() else "")

        # 2d. NEGATIVE CONTROL: Passing a different ROM WITHOUT --allow-identity-mismatch MUST FAIL CLOSED!
        rc_no_ov, out_no_ov = _run_cli([
            "--replay", str(bdir),
            "--asm-rom", str(th.ASM_DET_ROM_PATH),
            "--failure-root", str(tmp_root),
        ])
        rec.exact("PP2d normal --replay rejects different ROM without --allow-identity-mismatch (rc=1)",
                  (rc_no_ov == 1, "REPLAY ERROR (fail-closed)" in out_no_ov, "asm_rom_sha256" in out_no_ov),
                  (True, True, True))

        # 2e. DIAGNOSTIC OVERRIDE: Explicit --allow-identity-mismatch against clean ROM clearly reports override & resolves!
        rc_clean, out_clean = _run_cli([
            "--replay", str(bdir),
            "--asm-rom", str(th.ASM_DET_ROM_PATH),
            "--allow-identity-mismatch",
            "--failure-root", str(tmp_root),
        ])
        rec.exact("PP2e explicit --allow-identity-mismatch against clean ROM reports DIAGNOSTIC_OVERRIDE_MISMATCH & resolves (rc=0)",
                  (
                      rc_clean == 0,
                      "Replay identity: DIAGNOSTIC_OVERRIDE_MISMATCH" in out_clean,
                      "identity_verified=False, override_used=True" in out_clean,
                      "match=NO_DIVERGENCE_RESOLVED, ok=True" in out_clean,
                  ),
                  (True, True, True, True))

        # 2f. NEGATIVE CONTROL: Overwrite ROM IN-PLACE at the EXACT recorded path -> normal --replay MUST FAIL CLOSED!
        blob_rebuilt = bytearray(orig_asm_bytes)
        blob_rebuilt[0xAE10] = 5  # different mutation at the SAME path!
        mut_rom.write_bytes(bytes(blob_rebuilt))
        rc_inplace, out_inplace = _run_cli([
            "--replay", str(bdir),
            "--failure-root", str(tmp_root),
        ])
        rec.exact("PP2f NEGATIVE CONTROL: rebuilt ROM at recorded path fails closed in normal --replay (rc=1)",
                  (rc_inplace == 1, "REPLAY ERROR (fail-closed)" in out_inplace, "mismatched build/ROM identity" in out_inplace),
                  (True, True, True))

        # 2g. NEGATIVE CONTROL: Different mismatch of the SAME broad kind (MENU_STATE_MISMATCH) at the
        #     SAME step (3) & SAME action ('a'): ASM quest_target=5 vs recorded ASM quest_target=4!
        #     Under --allow-identity-mismatch, MUST be labeled WEAK_MATCH_SAME_KIND_DIFFERENT_SIGNATURE
        #     and MUST fail --expect-divergence (rc=1, reproduced_exact=False)!
        rc_weak, out_weak = _run_cli([
            "--replay", str(bdir),
            "--allow-identity-mismatch",
            "--expect-divergence",
            "--failure-root", str(tmp_root),
        ])
        rec.exact("PP2g NEGATIVE CONTROL: same step/action/kind with DIFFERENT differing value is NOT exact (rc=1)",
                  (
                      rc_weak == 1,
                      "match=WEAK_MATCH_SAME_KIND_DIFFERENT_SIGNATURE" in out_weak,
                      "reproduced_exact=False" in out_weak,
                  ),
                  (True, True, True))

        # 2h. NEGATIVE CONTROL: Same divergence signature on a DIFFERENT ROM (SHA-256 differs via header pad)
        #     under --allow-identity-mismatch is labeled DIAGNOSTIC_SIGNATURE_MATCH (NOT EXACT_REPRODUCTION)!
        blob_same_bug = bytearray(mut_rom_bytes_4)
        # Flip an unused Bank 7 filler byte at 0x1FFFF so SHA-256 differs while gameplay bug is identical
        blob_same_bug[0x1FFFF] ^= 0x01
        mut_rom_diff_sha = tmp_root / "asm_det_same_bug_diff_sha.gb"
        mut_rom_diff_sha.write_bytes(bytes(blob_same_bug))
        rc_diag_sig, out_diag_sig = _run_cli([
            "--replay", str(bdir),
            "--asm-rom", str(mut_rom_diff_sha),
            "--allow-identity-mismatch",
            "--expect-divergence",
            "--failure-root", str(tmp_root),
        ])
        rec.exact("PP2h NEGATIVE CONTROL: same signature under identity override is DIAGNOSTIC_SIGNATURE_MATCH (not identity-verified exact)",
                  (
                      rc_diag_sig == 1,
                      "match=DIAGNOSTIC_SIGNATURE_MATCH" in out_diag_sig,
                      "signature_matched=True" in out_diag_sig,
                      "reproduced_exact=False" in out_diag_sig,
                  ),
                  (True, True, True, True))

        # Restore original mutated ROM at recorded path for legacy/missing-identity bundle checks
        mut_rom.write_bytes(mut_rom_bytes_4)

        # 2i. NEGATIVE CONTROL: Bundle missing recorded ROM SHA-256 fails closed in normal --replay
        missing_id_dir = tmp_root / "bundle_missing_id"
        missing_id_dir.mkdir(parents=True, exist_ok=True)
        bad_id_payload = json.loads(repro_path.read_text(encoding="utf-8"))
        bad_id_payload["extra"]["initial_conditions"].pop("asm_rom_sha256", None)
        for s_item in bad_id_payload.get("sessions", []):
            if s_item.get("name") == "ASM_DET":
                s_item.pop("rom_sha256", None)
        (missing_id_dir / "repro.json").write_text(json.dumps(bad_id_payload, indent=2) + "\n", encoding="utf-8")
        rc_mid, out_mid = _run_cli(["--replay", str(missing_id_dir), "--failure-root", str(tmp_root)])
        rec.exact("PP2i NEGATIVE CONTROL: bundle missing recorded ROM hash fails closed in normal --replay (rc=1)",
                  (rc_mid == 1, "missing recorded identity field(s)" in out_mid),
                  (True, True))

        # 2j. LEGACY BUNDLE HANDLING: older bundle lacking divergence_signature & state_diff is labeled
        #     WEAK_MATCH_LEGACY_NO_SIGNATURE (never called EXACT_REPRODUCTION!)
        legacy_dir = tmp_root / "bundle_legacy_coarse"
        legacy_dir.mkdir(parents=True, exist_ok=True)
        leg_payload = json.loads(repro_path.read_text(encoding="utf-8"))
        leg_payload["first_divergence"].pop("divergence_signature", None)
        leg_payload["state_diff"] = None
        (legacy_dir / "repro.json").write_text(json.dumps(leg_payload, indent=2) + "\n", encoding="utf-8")
        rc_leg, out_leg = _run_cli([
            "--replay", str(legacy_dir),
            "--expect-divergence",
            "--failure-root", str(tmp_root),
        ])
        rec.exact("PP2j LEGACY BUNDLE: bundle without signature/diff labeled WEAK_MATCH_LEGACY_NO_SIGNATURE (not exact, rc=1)",
                  (
                      rc_leg == 1,
                      "match=WEAK_MATCH_LEGACY_NO_SIGNATURE" in out_leg,
                      "reproduced_exact=False" in out_leg,
                  ),
                  (True, True, True))
        # Verify count reaches min_assertions (15 checks total in PP2)
        rec.exact("PP2k legacy bundle replay still verified binary identity before running",
                  "Replay identity: IDENTITY_VERIFIED" in out_leg, True)


def test_pp3_deliberate_rng_divergence(tmp_root: Path, rec: th.CheckRecorder) -> None:
    print("\n=== Paired Play PP3: Deliberate RNG Discrepancies & Replay ===")
    with rec.scenario("pp3_deliberate_rng_divergence", mandatory=True, min_assertions=4):
        # 3a. Disposable ROM with mutated boot seed ($0182: 0x91 -> 0x92 => 0x1992 vs 0x1991)
        mut_rng_rom = tmp_root / "asm_det_mut_seed.gb"
        blob = bytearray(th.ASM_DET_ROM_PATH.read_bytes())
        rec.require_fixture(blob[0x0182] == 0x91, "locate_asm_det_seed_lo", f"byte@0x0182=0x{blob[0x0182]:02X}")
        blob[0x0182] = 0x92
        mut_rng_rom.write_bytes(bytes(blob))

        rc_seed, out_seed = _run_cli([
            "--script", "a",
            "--asm-rom", str(mut_rng_rom),
            "--failure-root", str(tmp_root),
            "--label", "pp3_seed_div",
        ])
        rec.exact("PP3a mismatched boot RNG seed halts immediately on boot (rc=1)", rc_seed, 1)
        bundles = sorted((tmp_root / ps.PAIRED_FAILURE_SUITE).glob("pp3_seed_div_step000_*"))
        rec.require_fixture(len(bundles) == 1, "pp3_boot_bundle_created", f"found={bundles}")
        rc_rep, out_rep = _run_cli(["--replay", str(bundles[0]), "--expect-divergence", "--failure-root", str(tmp_root)])
        rec.exact("PP3a CLI --replay reproduces exact boot RNG divergence",
                  (rc_rep == 0, "reproduced_exact=True" in out_rep), (True, True))

        # 3b. Deliberate mid-run C RNG state drift right before Item Loadout rolls 3 RNG calls ->
        #     caught immediately as RNG_CALL_MISMATCH (no silent reseeding!)
        with ps.PairedParitySession(
            seed=0x1991,
            policy=ps.ComparisonPolicy(visual_mode="off"),
            session_label="pp3_midrun_rng",
            failure_root=tmp_root,
        ) as sess:
            for act in ("a", "a", "a", "a"):  # Reach CHARACTER_SHEET
                r = sess.step(act)
                rec.require_fixture(r.ok, f"pp3_setup_{act}", r.failure_detail)
            assert sess.c is not None
            # Mutate C's rng_state right before pressing A to enter ITEM_LOADOUT (which rolls 3 RNG calls)
            sess.c.write_u16_le(sess.layout.addr("rng_state"), 0x0555)
            out = sess.step("a")
            rec.exact("PP3b mid-run RNG drift halts immediately with RNG_CALL_MISMATCH",
                      (out.ok, out.failure_kind), (False, "RNG_CALL_MISMATCH"))
            rec.exact("PP3b session stays halted and writes repro bundle",
                      (sess.halted, out.bundle_dir is not None and (out.bundle_dir / "repro.json").is_file()),
                      (True, True))


def test_pp4_missing_instrumentation_fail_closed(tmp_root: Path, rec: th.CheckRecorder) -> None:
    print("\n=== Paired Play PP4: Missing Instrumentation Signals, Overflow & Missing ROM Fail Closed ===")
    with rec.scenario("pp4_missing_instrumentation_fail_closed", mandatory=True, min_assertions=5):
        # 4a. Detached ASM RNG tracer hook -> halts with INSTRUMENTATION_ERROR
        with ps.PairedParitySession(
            seed=0x1991,
            policy=ps.ComparisonPolicy(visual_mode="off"),
            session_label="pp4_detached_hook",
            failure_root=tmp_root,
        ) as sess:
            assert sess.asm_tracer is not None
            sess.asm_tracer.detach()
            out = sess.step("down")
            rec.exact("PP4a detached AsmRngTracer hook fails closed (INSTRUMENTATION_ERROR)",
                      (out.ok, out.failure_kind), (False, "INSTRUMENTATION_ERROR"))

        # 4b. Corrupt _g_det_rng_log magic -> halts with INSTRUMENTATION_ERROR
        with ps.PairedParitySession(
            seed=0x1991,
            policy=ps.ComparisonPolicy(visual_mode="off"),
            session_label="pp4_bad_magic",
            failure_root=tmp_root,
        ) as sess:
            assert sess.c is not None
            sess.c.write_u8(sess.det_log_addr, 0x00)
            out = sess.step("down")
            rec.exact("PP4b corrupt C _g_det_rng_log magic fails closed (INSTRUMENTATION_ERROR)",
                      (out.ok, out.failure_kind), (False, "INSTRUMENTATION_ERROR"))

        # 4c. Latched 64-entry C RNG log overflow -> halts with RNG_LOG_OVERFLOW
        with ps.PairedParitySession(
            seed=0x1991,
            policy=ps.ComparisonPolicy(visual_mode="off"),
            session_label="pp4_overflow",
            failure_root=tmp_root,
        ) as sess:
            assert sess.c is not None
            sess.c.write_u8(sess.det_log_addr + 6, 1)  # overflowed latch
            out = sess.step("down")
            rec.exact("PP4c latched C RNG log overflow fails closed (RNG_LOG_OVERFLOW)",
                      (out.ok, out.failure_kind), (False, "RNG_LOG_OVERFLOW"))

        # 4d. Missing deterministic ROM in default --mode paired -> CLI exits 1, refuses fallback
        rc_miss, out_miss = _run_cli([
            "--script", "a",
            "--asm-rom", str(tmp_root / "nonexistent_det.gb"),
        ])
        rec.exact("PP4d missing deterministic ROM fails closed in default paired mode (rc=1)", rc_miss, 1)
        rec.exact("PP4d error explicitly refuses fallback to standalone",
                  "refusing to fall back to standalone" in out_miss.lower(), True)


def test_pp5_default_and_diagnostic_modes_and_release_isolation(rec: th.CheckRecorder) -> None:
    print("\n=== Paired Play PP5: Default Mode, Diagnostic Modes & Release C Build Isolation ===")
    with rec.scenario("pp5_modes_and_release_isolation", mandatory=True, min_assertions=5):
        r_def = pp.resolve_mode_roms("paired")
        rec.exact("PP5a default mode resolves strictly to deterministic ASM + C ROMs",
                  (r_def["mode"], r_def["asm_rom"], r_def["c_rom"]),
                  ("paired", th.ASM_DET_ROM_PATH, th.C_DET_ROM_PATH))

        r_sc = pp.resolve_mode_roms("standalone-c")
        r_nc = pp.resolve_mode_roms("natural-rng-c")
        rec.exact("PP5b standalone-c / natural-rng-c resolve to unmodified release C ROM",
                  (r_sc["rom"], r_nc["rom"]), (th.C_ROM_PATH, th.C_ROM_PATH))

        r_sa = pp.resolve_mode_roms("standalone-asm")
        r_na = pp.resolve_mode_roms("natural-rng-asm")
        rec.exact("PP5c standalone-asm / natural-rng-asm resolve to unmodified bit-identical ASM ROM",
                  (r_sa["rom"], r_na["rom"]), (th.ASM_ROM_PATH, th.ASM_ROM_PATH))

        rel_syms = th.load_noi_symbols(th.C_NOI_PATH)
        det_syms = th.load_noi_symbols(th.C_DET_NOI_PATH)
        rec.exact("PP5d release C ROM (.noi) excludes _g_det_rng_log instrumentation",
                  "_g_det_rng_log" in rel_syms, False)
        rec.exact("PP5e deterministic C ROM (.noi) includes _g_det_rng_log instrumentation",
                  "_g_det_rng_log" in det_syms, True)


def test_pp6_extended_state_negative_controls(tmp_root: Path, rec: th.CheckRecorder) -> None:
    print("\n=== Paired Play PP6: Targeted Negative Controls for Newly Covered State Categories ===")
    with rec.scenario("pp6_extended_state_negative_controls", mandatory=True, min_assertions=8):
        import diff_engine as de
        import verify_dual_parity as vdp

        # Helper to reach multi-room Q4 Fairy B2F (seed 0x1991: 2 rooms on F2 -> has an INACTIVE room!)
        def _enter_q4_f2_multiroom(sess: ps.PairedParitySession) -> int:
            for act in ("a", "right", "a", "a", "a", "a", "a"):
                r = sess.step(act)
                rec.require_fixture(r.ok, f"pp6_q4_enter_{act}", r.failure_detail)
            exp = vdp.ParityDungeonExplorer(4, exercise_drop=False, exercise_pause=False)
            for i in range(1, 35):
                assert sess.c is not None
                if sess.c.read_u8(sess.layout.addr("current_floor")) >= 2 and sess.c.read_u8(sess.layout.addr("dungeon.room_count")) >= 2:
                    return sess.c.read_u8(sess.layout.addr("dungeon.active_room"))
                snap = de.extract_gb_c_normalized(sess.c, sess.layout, i, "")
                r = sess.step(exp.choose_action(snap, i))
                rec.require_fixture(r.ok, f"pp6_q4_step_{i}", r.failure_detail)
            rec.require_fixture(False, "pp6_reach_q4_f2", "failed to reach multi-room F2")
            return 1

        # 6a. Multi-room Q4 F2 extended state passes cleanly (active + inactive rooms, hidden, monsters_ext, SRAM)
        with ps.PairedParitySession(
            seed=0x1991,
            policy=ps.ComparisonPolicy(visual_mode="off"),
            session_label="pp6_inactive_room",
            failure_root=tmp_root,
        ) as sess:
            ar = _enter_q4_f2_multiroom(sess)
            assert sess.c is not None
            rc_rooms = sess.c.read_u8(sess.layout.addr("dungeon.room_count"))
            inactive_rid = 2 if ar == 1 else 1
            rec.require_fixture(inactive_rid <= rc_rooms and inactive_rid != ar, "pp6_inactive_rid", f"ar={ar}, rc={rc_rooms}")

            # Mutate a tile inside the INACTIVE room (cannot affect active_room_tiles or screen!)
            inact_tiles = sess.layout.room_field_addr(inactive_rid - 1, "tiles")
            orig_t = sess.c.read_u8(inact_tiles + 1 * 10 + 1)
            sess.c.write_u8(inact_tiles + 1 * 10 + 1, 0x09 if orig_t != 0x09 else 0x1C)
            out_inact = sess.step("b")
            rec.exact(
                "PP6a NEGATIVE CONTROL (inactive room tile mutation): detected immediately in `all_rooms`",
                (out_inact.ok, out_inact.failure_kind, "all_rooms" in (out_inact.state_diff or {})),
                (False, "STATE_MISMATCH", True),
                f"inactive_room={inactive_rid}, diff_keys={list((out_inact.state_diff or {}).keys())}",
            )

        # 6b. Hidden state mutation (depleting item_pool[0] / fairy_cage_under_tile) -> detected in `hidden_state`
        with ps.PairedParitySession(
            seed=0x1991,
            policy=ps.ComparisonPolicy(visual_mode="off"),
            session_label="pp6_hidden_state",
            failure_root=tmp_root,
        ) as sess:
            for act in ("a", "a", "a", "a", "a", "a"):
                rec.require_fixture(sess.step(act).ok, f"pp6b_enter_{act}")
            assert sess.c is not None
            paddr = sess.layout.addr("dungeon.item_pool")
            sess.c.write_u8(paddr, sess.c.read_u8(paddr) ^ 0x01)
            out_hid = sess.step("b")
            rec.exact(
                "PP6b NEGATIVE CONTROL (hidden item_pool mutation): detected immediately in `hidden_state`",
                (out_hid.ok, out_hid.failure_kind, "hidden_state" in (out_hid.state_diff or {})),
                (False, "STATE_MISMATCH", True),
                f"diff_keys={list((out_hid.state_diff or {}).keys())}",
            )

        # 6c. Floor metadata / visited_rooms mutation -> detected in `floor_meta`
        with ps.PairedParitySession(
            seed=0x1991,
            policy=ps.ComparisonPolicy(visual_mode="off"),
            session_label="pp6_floor_meta",
            failure_root=tmp_root,
        ) as sess:
            for act in ("a", "a", "a", "a", "a", "a"):
                rec.require_fixture(sess.step(act).ok, f"pp6c_enter_{act}")
            assert sess.c is not None
            vaddr = sess.layout.addr("dungeon.visited_rooms")
            sess.c.write_u16_le(vaddr, sess.c.read_u16_le(vaddr) | 0x0002)
            out_fm = sess.step("b")
            rec.exact(
                "PP6c NEGATIVE CONTROL (floor_meta visited_rooms mutation): detected immediately in `floor_meta`",
                (out_fm.ok, out_fm.failure_kind, "floor_meta" in (out_fm.state_diff or {})),
                (False, "STATE_MISMATCH", True),
                f"diff_keys={list((out_fm.state_diff or {}).keys())}",
            )

        # 6d. Extended monster behavior state mutation (drop_item on active monster slot) -> `monsters_extended`
        with ps.PairedParitySession(
            seed=0x1991,
            policy=ps.ComparisonPolicy(visual_mode="off"),
            session_label="pp6_monster_ext",
            failure_root=tmp_root,
        ) as sess:
            for act in ("a", "a", "a", "a", "a", "a"):
                rec.require_fixture(sess.step(act).ok, f"pp6d_enter_{act}")
            assert sess.c is not None
            mons = th.extract_c_monsters(sess.c, sess.layout)
            rec.require_fixture(len(mons) > 0, "pp6d_has_monster")
            sl0 = mons[0].slot
            daddr = sess.layout.monster_field_addr(sl0, "drop_item")
            sess.c.write_u8(daddr, 0x01 if sess.c.read_u8(daddr) != 0x01 else 0x02)
            out_me = sess.step("b")
            rec.exact(
                "PP6d NEGATIVE CONTROL (monster extended drop_item mutation): detected immediately in `monsters_extended`",
                (out_me.ok, out_me.failure_kind, "monsters_extended" in (out_me.state_diff or {})),
                (False, "STATE_MISMATCH", True),
                f"slot={sl0}, diff_keys={list((out_me.state_diff or {}).keys())}",
            )

        # 6e. Persistence (SRAM) mutation mid-dungeon -> detected immediately in `sram_low_nibbles`
        with ps.PairedParitySession(
            seed=0x1991,
            policy=ps.ComparisonPolicy(visual_mode="off"),
            session_label="pp6_sram_mut",
            failure_root=tmp_root,
        ) as sess:
            for act in ("a", "a", "a", "a", "a", "a"):
                rec.require_fixture(sess.step(act).ok, f"pp6e_enter_{act}")
            assert sess.c is not None
            cur_sram = bytearray(sess.c.read_sram(512))
            cur_sram[0x002] = (cur_sram[0x002] ^ 0x01) & 0x0F
            sess.c.write_sram(bytes(cur_sram))
            out_sr = sess.step("b")
            rec.exact(
                "PP6e NEGATIVE CONTROL (SRAM unlocked-level mutation): detected immediately in `sram_low_nibbles`",
                (out_sr.ok, out_sr.failure_kind, "sram_low_nibbles" in (out_sr.state_diff or {})),
                (False, "STATE_MISMATCH", True),
                f"diff_keys={list((out_sr.state_diff or {}).keys())}",
            )

        # 6f. Live 128-slot overlay capacity parity regression (ASM $D500..$D57F == C overlay_item[0..127]):
        #     (i) With 63 slots (0..62) occupied, 64th drop succeeds into slot 63 ($BF) on BOTH ASM & C!
        #     (ii) With all 128 slots (0..127) occupied, 129th drop is rejected identically on BOTH ASM & C!
        with ps.PairedParitySession(
            seed=0x1991,
            policy=ps.ComparisonPolicy(visual_mode="off"),
            session_label="pp6_overlay_128",
            failure_root=tmp_root,
        ) as sess:
            for act in ("a", "a", "a", "a", "a", "a"):
                rec.require_fixture(sess.step(act).ok, f"pp6f_enter_{act}")
            assert sess.asm is not None and sess.c is not None
            # Fill slots 0..62 symmetrically on both ASM & C, leaving slot 63 free
            for i in range(63):
                sess.asm.write_u8(0xD500 + i, 0x10)
                sess.c.write_u8(sess.layout.addr("dungeon.overlay_item") + i, 0x10)
            sess.asm.write_u8(0xD53F, 0)
            sess.c.write_u8(sess.layout.addr("dungeon.overlay_item") + 63, 0)
            # Drop slot 0 Heal ($01): A -> Right -> A -> A (MUST succeed into slot 63 on BOTH!)
            drop64_ok = True
            for act in ("a", "right", "a", "a"):
                r = sess.step(act)
                if not r.ok:
                    drop64_ok = False
                    break
            a_63 = sess.asm.read_u8(0xD53F)
            c_63 = sess.c.read_u8(sess.layout.addr("dungeon.overlay_item") + 63)

            # Now move 1 step up to clean floor tile, fill ALL 128 slots (0..127), and try dropping!
            r_mv = sess.step("up")
            for i in range(128):
                if sess.asm.read_u8(0xD500 + i) == 0:
                    sess.asm.write_u8(0xD500 + i, 0x10)
                if sess.c.read_u8(sess.layout.addr("dungeon.overlay_item") + i) == 0:
                    sess.c.write_u8(sess.layout.addr("dungeon.overlay_item") + i, 0x10)
            items_before = [b for b in sess.c.read_bytes(sess.layout.addr("inventory"), 8) if b != 0]
            drop129_ok = r_mv.ok
            for act in ("a", "right", "a", "a"):
                r = sess.step(act)
                if not r.ok:
                    drop129_ok = False
                    break
            items_after_a = [b for b in sess.asm.read_bytes(0xC140, 8) if b != 0]
            items_after_c = [b for b in sess.c.read_bytes(sess.layout.addr("inventory"), 8) if b != 0]
            pr = sess.c.read_u8(sess.layout.addr("dungeon.player_row"))
            pc = sess.c.read_u8(sess.layout.addr("dungeon.player_col"))
            tile_after_c = sess.c.read_u8(sess.layout.room_field_addr(0, "tiles") + pr * 10 + pc)
            rec.equiv(
                "PP6f 128-slot overlay capacity parity: 64th drop succeeds into slot 63 & 129th drop rejects identically on ASM and C",
                (drop64_ok, a_63, c_63, drop129_ok, items_after_a == items_before, items_after_c == items_before, (tile_after_c & 0x80) == 0),
                (True, 0x01, 0x01, True, True, True, True),
                f"slot63=(ASM:0x{a_63:02X}, C:0x{c_63:02X}), items_kept={len(items_after_c)}/{len(items_before)}, tile=0x{tile_after_c:02X}",
            )

        # 6g. Live on_frame_pair streaming parity regression:
        #     (i) Dungeon melee combat streams live animated frames without stalling/mismatch,
        #     (ii) Dungeon Pause -> Retire (start+a+b -> Title) settles cleanly with zero ASM_TIMEOUT!
        with ps.PairedParitySession(
            seed=0x1991,
            policy=ps.ComparisonPolicy(visual_mode="fast"),
            session_label="pp6_live_stream_retire",
            failure_root=tmp_root,
        ) as sess:
            for act in ("a", "a", "a", "a", "a", "a"):
                rec.require_fixture(sess.step(act).ok, f"pp6g_enter_{act}")
            exp = vdp.ParityDungeonExplorer(1, exercise_drop=False, exercise_pause=False)
            combat_ok = True
            streamed_combat_frames = 0
            did_melee = False
            for i in range(1, 20):
                assert sess.c is not None
                snap = de.extract_gb_c_normalized(sess.c, sess.layout, i, "")
                was_target = sess.c.read_u8(sess.layout.addr("combat.substate")) == 1
                act = "a" if was_target else exp.choose_action(snap, i)
                step_frames: list[int] = []
                r = sess.step(act, on_frame_pair=lambda c_fb, a_fb: step_frames.append(1))
                if not r.ok:
                    combat_ok = False
                    break
                if was_target:
                    did_melee = True
                    streamed_combat_frames = len(step_frames)
                    break
            rec.equiv(
                "PP6g(i) PairedParitySession on_frame_pair streams live dungeon combat frames cleanly",
                (combat_ok, did_melee, streamed_combat_frames >= 40),
                (True, True, True),
                f"ok={combat_ok}, did_melee={did_melee}, streamed_frames={streamed_combat_frames}",
            )

            # Ensure we are in EXPLORE (cancel any auto-target reticule) before Pause -> Retire
            assert sess.c is not None
            if sess.c.read_u8(sess.layout.addr("combat.substate")) != 0:
                rec.require_fixture(sess.step("b").ok, "pp6g_cancel_to_explore")
            retire_frames: list[int] = []
            retire_ok = True
            final_scene = ""
            retire_detail = ""
            for act in ("start", "down", "down", "down", "start+a+b"):
                r = sess.step(act, on_frame_pair=lambda c_fb, a_fb: retire_frames.append(1))
                final_scene = r.scene
                if not r.ok:
                    retire_ok = False
                    retire_detail = r.failure_detail
                    break
            rec.equiv(
                "PP6g(ii) PairedParitySession on_frame_pair handles Dungeon Pause -> Retire (start+a+b -> TITLE) cleanly",
                (retire_ok, final_scene, len(retire_frames) > 0),
                (True, "TITLE", True),
                f"ok={retire_ok}, scene={final_scene}, frames={len(retire_frames)}, detail={retire_detail}",
            )


def main() -> int:
    rec = th.CheckRecorder(SUITE_NAME)
    with tempfile.TemporaryDirectory(prefix="cn_paired_play_") as td:
        tmp_root = Path(td)
        test_pp1_scripted_interactive_path_and_latency(tmp_root, rec)
        test_pp2_deliberate_state_divergence_and_replay(tmp_root, rec)
        test_pp3_deliberate_rng_divergence(tmp_root, rec)
        test_pp4_missing_instrumentation_fail_closed(tmp_root, rec)
        test_pp5_default_and_diagnostic_modes_and_release_isolation(rec)
        test_pp6_extended_state_negative_controls(tmp_root, rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
