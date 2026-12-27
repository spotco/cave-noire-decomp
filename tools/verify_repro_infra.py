#!/usr/bin/env python3
"""End-to-end verification of the failure reproduction infrastructure:
  1. Chronological event_log recording (standalone ticks, controller taps,
     direct WRAM writes, and RNG overrides).
  2. Bundle metadata integrity (schema v2, git commit ID, ROM SHA-256 hashes,
     seed, repro command, structured state_diff).
  3. Verbatim replay of saved chronological `event_log` onto fresh ASM and C
     emulator sessions (`RomSession.replay_event_log()`).
  4. Paired ASM + C savestate capture and restoration (`save_state_file()` ->
     `load_state_file()`) plus deterministic post-restore continuation.

Usage:
    python tools/verify_repro_infra.py
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_harness as th  # noqa: E402


def main() -> int:
    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder("repro_infra_check")
    tmp_root = th.FAILURE_ROOT / "_selftest_repro"
    if tmp_root.exists():
        shutil.rmtree(tmp_root)

    test_seed = 0x0515
    repro_cmd = f"python tools/verify_c_step3_2.py --seed 0x{test_seed:04X}"

    try:
        # 1. Drive paired ASM & C sessions through a rich mix of ops (tick, tap, write_u8, seed_rng)
        with th.RomSession(th.ASM_ROM_PATH, "ASM") as asm, th.RomSession(th.C_ROM_PATH, "C") as c:
            th.boot_asm_to_guild(asm)
            asm.tap("down", 6, 20)
            asm.tick(5)
            asm.write_u8(0xC104, 0x04)
            th.seed_asm_rng(asm, test_seed)
            asm.tick(3)

            th.boot_c_to_guild(c, layout)
            c.tap("down", 6, 20)
            c.tick(5)
            c.write_u8(layout.addr("current_floor"), 4)
            th.seed_c_rng(c, layout, test_seed)
            c.tick(3)

            orig_asm_snap = th.extract_asm_menu_state(asm)
            orig_c_snap = th.extract_c_menu_state(c, layout)
            orig_asm_frames = asm.frames_elapsed
            orig_c_frames = c.frames_elapsed
            orig_asm_floor = asm.read_u8(0xC104)
            orig_c_floor = c.read_u8(layout.addr("current_floor"))
            orig_asm_hash, _ = asm.capture_screen()
            orig_c_hash, _ = c.capture_screen()

            # Capture paired failure bundle
            bdir = th.capture_failure_bundle(
                suite_name="selftest_repro",
                label="paired_capture",
                detail="synthetic paired verification",
                seed=test_seed,
                repro_cmd=repro_cmd,
                state_diff={"ASM": {"floor": orig_asm_floor}, "C": {"floor": orig_c_floor}},
                sessions=(asm, c),
                out_root=tmp_root,
            )

            # Advance BOTH original sessions after capture to establish post-restore ground truth
            asm.tap("up", 6, 20)
            asm.tick(10)
            c.tap("up", 6, 20)
            c.tick(10)
            cont_asm_snap = th.extract_asm_menu_state(asm)
            cont_c_snap = th.extract_c_menu_state(c, layout)
            cont_asm_hash, _ = asm.capture_screen()
            cont_c_hash, _ = c.capture_screen()

        # 2. Validate repro.json metadata, hashes, commit ID, and chronological op ordering
        payload = json.loads((bdir / "repro.json").read_text(encoding="utf-8"))
        rec.exact("bundle schema_version == 2", payload.get("schema_version"), 2)
        rec.exact(
            "bundle git_commit recorded",
            bool(payload.get("git_commit")) and len(str(payload["git_commit"])) >= 7,
            True,
            str(payload.get("git_commit"))[:12],
        )
        rec.exact("bundle seed recorded", payload.get("seed"), f"0x{test_seed:04X}")
        rec.exact("bundle repro_cmd recorded", payload.get("repro_cmd"), repro_cmd)
        rec.exact("bundle contains 2 paired sessions", len(payload.get("sessions", [])), 2)

        sess_by_name = {s["name"]: s for s in payload["sessions"]}
        asm_meta = sess_by_name["ASM"]
        c_meta = sess_by_name["C"]

        rec.exact("ASM ROM sha256 matches disk", asm_meta["rom_sha256"], th.rom_file_sha256(th.ASM_ROM_PATH))
        rec.exact("C ROM sha256 matches disk", c_meta["rom_sha256"], th.rom_file_sha256(th.C_ROM_PATH))

        asm_ops = [ev["op"] for ev in asm_meta["event_log"]]
        c_ops = [ev["op"] for ev in c_meta["event_log"]]
        expected_tail = ["tap", "tick", "write_u8", "seed_rng", "tick"]
        rec.exact("ASM chronological event_log tail ops", asm_ops[-5:], expected_tail)
        rec.exact("C chronological event_log tail ops", c_ops[-5:], expected_tail)

        # 3. Verify saved chronological event_log replays identically on fresh ASM & C sessions
        with th.RomSession(th.ASM_ROM_PATH, "ASM_replay") as r_asm, th.RomSession(th.C_ROM_PATH, "C_replay") as r_c:
            r_asm.replay_event_log(asm_meta["event_log"])
            r_c.replay_event_log(c_meta["event_log"])

            rep_asm_snap = th.extract_asm_menu_state(r_asm)
            rep_c_snap = th.extract_c_menu_state(r_c, layout)
            rep_asm_hash, _ = r_asm.capture_screen()
            rep_c_hash, _ = r_c.capture_screen()

            rec.repro(
                "ASM event_log replay reproduces frames, floor, RNG, state & screen",
                (r_asm.frames_elapsed, r_asm.read_u8(0xC104), rep_asm_snap, rep_asm_hash),
                (orig_asm_frames, orig_asm_floor, orig_asm_snap, orig_asm_hash),
            )
            rec.repro(
                "C event_log replay reproduces frames, floor, RNG, state & screen",
                (r_c.frames_elapsed, r_c.read_u8(layout.addr("current_floor")), rep_c_snap, rep_c_hash),
                (orig_c_frames, orig_c_floor, orig_c_snap, orig_c_hash),
            )

        # 4. Verify paired savestate capture & restoration reproduces post-restore execution
        with th.RomSession(th.ASM_ROM_PATH, "ASM_restore") as s_asm, th.RomSession(th.C_ROM_PATH, "C_restore") as s_c:
            s_asm.load_state_file(bdir / asm_meta["savestate"])
            s_c.load_state_file(bdir / c_meta["savestate"])

            rec.repro(
                "ASM savestate restore matches capture-point floor, cursor & RNG",
                (s_asm.read_u8(0xC104), s_asm.read_u8(0xC02B), th.read_asm_rng(s_asm)),
                (orig_asm_floor, orig_asm_snap.guild_cursor, orig_asm_snap.rng_state),
            )
            rec.repro(
                "C savestate restore matches capture-point floor, cursor & RNG",
                (s_c.read_u8(layout.addr("current_floor")), s_c.read_u8(layout.addr("ui.guild_cursor")), th.read_c_rng(s_c, layout)),
                (orig_c_floor, orig_c_snap.guild_cursor, orig_c_snap.rng_state),
            )

            # Execute identical post-restore continuation and verify state + screen match
            s_asm.tap("up", 6, 20)
            s_asm.tick(10)
            s_c.tap("up", 6, 20)
            s_c.tick(10)

            post_asm_snap = th.extract_asm_menu_state(s_asm)
            post_c_snap = th.extract_c_menu_state(s_c, layout)
            post_asm_hash, _ = s_asm.capture_screen()
            post_c_hash, _ = s_c.capture_screen()

            rec.repro(
                "ASM post-savestate-restore continuation matches live original",
                (post_asm_snap.guild_cursor, post_asm_snap.rng_state, post_asm_hash),
                (cont_asm_snap.guild_cursor, cont_asm_snap.rng_state, cont_asm_hash),
            )
            rec.repro(
                "C post-savestate-restore continuation matches live original",
                (post_c_snap.guild_cursor, post_c_snap.rng_state, post_c_hash),
                (cont_c_snap.guild_cursor, cont_c_snap.rng_state, cont_c_hash),
            )
    finally:
        if tmp_root.exists():
            shutil.rmtree(tmp_root)

    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
