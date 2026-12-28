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
    print("\n=== Paired Play PP2: Deliberate State Divergence, Bundle Capture & Verbatim Replay ===")
    with rec.scenario("pp2_deliberate_state_divergence_and_replay", mandatory=True, min_assertions=7):
        # Create a disposable 1-byte mutated copy of src/asm_deterministic.gb:
        # Bank 2 $6E10 (file offset 0xAE10) = Monster L1 target: 3 -> 4.
        mut_rom = tmp_root / "asm_det_mut_target.gb"
        blob = bytearray(th.ASM_DET_ROM_PATH.read_bytes())
        rec.require_fixture(blob[0xAE10] == 3, "locate_asm_q1_l1_target", f"byte@0xAE10={blob[0xAE10]}")
        blob[0xAE10] = 4
        mut_rom.write_bytes(bytes(blob))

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
        rec.exact("PP2b repro.json records build ID, ROM SHA-256, seed, policy & complete action_history",
                  (
                      payload.get("schema_version") == 3,
                      bool(payload.get("git_commit")),
                      len(payload.get("sessions", [])) == 2 and all(s.get("rom_sha256") for s in payload["sessions"]),
                      payload.get("seed") == "0x1991",
                      extra.get("action_history") == ["a", "a", "a"],
                      extra.get("comparison_policy", {}).get("visual_mode") == "fast",
                  ),
                  (True, True, True, True, True, True))
        rec.exact("PP2b state_diff identifies quest_target ASM=4 vs C=3",
                  payload.get("state_diff", {}).get("quest_target"),
                  {"ASM": 4, "C": 3})

        # Verbatim CLI --replay against the saved bundle reproduces the exact divergence!
        rc_rep, out_rep = _run_cli([
            "--replay", str(bdir),
            "--expect-divergence",
            "--failure-root", str(tmp_root),
        ])
        rec.exact("PP2c CLI --replay --expect-divergence reproduces exact step 3 divergence (rc=0)",
                  (rc_rep == 0, "reproduced_exact=True" in out_rep),
                  (True, True),
                  out_rep.strip().splitlines()[0] if out_rep.strip() else "")

        # Replaying the exact same bundle against clean unmutated ASM ROM passes (rc=0)!
        rc_clean, out_clean = _run_cli([
            "--replay", str(bdir),
            "--asm-rom", str(th.ASM_DET_ROM_PATH),
            "--failure-root", str(tmp_root),
        ])
        rec.exact("PP2d replaying same bundle against clean ASM ROM passes cleanly (rc=0)",
                  (rc_clean == 0, "ok=True" in out_clean),
                  (True, True),
                  out_clean.strip().splitlines()[0] if out_clean.strip() else "")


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


def main() -> int:
    rec = th.CheckRecorder(SUITE_NAME)
    with tempfile.TemporaryDirectory(prefix="cn_paired_play_") as td:
        tmp_root = Path(td)
        test_pp1_scripted_interactive_path_and_latency(tmp_root, rec)
        test_pp2_deliberate_state_divergence_and_replay(tmp_root, rec)
        test_pp3_deliberate_rng_divergence(tmp_root, rec)
        test_pp4_missing_instrumentation_fail_closed(tmp_root, rec)
        test_pp5_default_and_diagnostic_modes_and_release_isolation(rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
