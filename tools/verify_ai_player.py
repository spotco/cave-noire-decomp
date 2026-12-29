#!/usr/bin/env python3
"""Mandatory Verification Suite for Cave Noire AI Players & GB Feasibility (Item 4).

Scenarios:
  AI-1: Python AI read-only observation contract, zero ASM access / zero WRAM
        mutation guard, native snapshot adapter, and deterministic repeatability.
  AI-2: Uninterrupted cold-boot dual-parity Python AI runs across ALL 4 quests
        (Q1 Monster, Q2 Gold, Q3 Orb, Q4 Fairy) via `PairedParitySession`
        (`ASM_DET == GB_C_DET`, full state + RNG stream + visual parity, zero reseeds).
  AI-3: Long uninterrupted zero-reseed persistence-chained dual-parity run
        (Q1 L1 Clear -> Guild -> 512/512 SRAM unlock -> Q1 L2 entry & multi-turn play).
  AI-4: Portable C99 AI (`c_src/cn_ai.{h,c}`) static contract boundary, native
        64-game matrix (`test_ai_player`), default ROM exclusion of AI symbols,
        optional GB cartridge build (`make autoplay` -> Bank 1 / Bank 0 / WRAM
        budget check), and live headless PyBoy autonomous GB quest clear proof!

Usage:
    python tools/verify_ai_player.py
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
C_SRC_DIR = REPO_ROOT / "c_src"
sys.path.insert(0, str(TOOLS_DIR))

import ai_player as aip  # noqa: E402
import paired_session as ps  # noqa: E402
import run_ai_parity as rap  # noqa: E402
import test_harness as th  # noqa: E402

SUITE_NAME = "ai_player"


class _ForbiddenAsmProxy:
    """Proxy passed as `.asm` to prove `observe_paired_session` NEVER touches ASM."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"FORBIDDEN: AI observer attempted to read ASM attribute {name!r}")


class _ReadOnlySessionGuard:
    """Minimal paired-session stand-in enforcing zero ASM access."""

    def __init__(self, c_sess: th.RomSession, layout: th.GameModelLayout) -> None:
        self.c = c_sess
        self.layout = layout
        self.asm = _ForbiddenAsmProxy()
        self._c_guild_stats_page = 0


def test_ai1_readonly_and_determinism(rec: th.CheckRecorder) -> None:
    print("\n=== AI-1: Read-Only Observation Boundary & Deterministic Repeatability ===")
    with rec.scenario("ai1_readonly_determinism_boundary", mandatory=True, min_assertions=9):
        layout = th.GameModelLayout.load(th.C_DET_ROM_PATH, th.C_DET_NOI_PATH)
        with th.RomSession(th.C_DET_ROM_PATH, "GB_C_DET_RO_CHECK") as c_sess:
            c_sess.write_sram(bytes(512))
            th.boot_c_to_guild(c_sess, layout)
            ev_len_before = len(c_sess.event_log)
            rng_before = th.read_c_rng(c_sess, layout)
            wram_before = c_sess.read_bytes(layout.base_addr, layout.struct_size)

            guard = _ReadOnlySessionGuard(c_sess, layout)
            obs1 = aip.observe_paired_session(guard)
            obs2 = aip.observe_paired_session(guard)
            wram_after = c_sess.read_bytes(layout.base_addr, layout.struct_size)

            rec.exact("observe_paired_session leaves full GameModel WRAM byte-for-byte identical", wram_after, wram_before)
            rec.exact("observe_paired_session leaves C event_log untouched (zero writes)", len(c_sess.event_log), ev_len_before)
            rec.exact("observe_paired_session leaves C RNG state untouched", th.read_c_rng(c_sess, layout), rng_before)
            rec.exact("observe_paired_session returns identical snapshot on repeat read", obs1, obs2)
            rec.exact("AiObservation excludes rng_state attribute by contract", hasattr(obs1, "rng_state"), False)

            # Verify immutability of frozen AiObservation
            mut_blocked = False
            try:
                obs1.hp = 99  # type: ignore[misc]
            except (FrozenInstanceError, AttributeError):
                mut_blocked = True
            rec.exact("AiObservation dataclass is frozen/read-only", mut_blocked, True)

            # Deterministic policy repeatability & legitimate-action-only check
            ai_a = aip.CaveNoireAI(target_quest=3, target_level=1)
            ai_b = aip.CaveNoireAI(target_quest=3, target_level=1)
            act_a = ai_a.choose_action(obs1)
            act_b = ai_b.choose_action(obs2)
            rec.exact("CaveNoireAI chooses identical action deterministically", act_a, act_b)
            rec.exact("CaveNoireAI action is strictly a legitimate button", act_a in aip.LEGITIMATE_ACTIONS, True)

        # Verify native snapshot adapter
        sample_snap = {
            "turn_phase": "EXPLORE",
            "step_index": 5,
            "player": {"active_room": 1, "row": 3, "col": 4, "facing": 3, "hp": 8, "max_hp": 10, "attack": 4, "defense": 4, "lucky": 4, "eff_attack": 4, "eff_defense": 4, "run_outcome": 0},
            "status": {"poison_turns": 0, "active_buff": 0, "buff_turns": 0, "room_entry_mercy": 0},
            "quest": {"quest_type": 1, "quest_level": 1, "quest_target": 3, "quest_progress": 0, "quest_complete": 0, "floor": 1, "room_count": 1, "is_dark_floor": 0},
            "inventory": [1, 2, 3, 10, 0, 0, 0, 0],
            "active_room_tiles": [[9] * 10 for _ in range(8)],
            "active_room_dark_rows": [0] * 8,
            "monsters": [{"slot": 0, "class_id": 6, "room_id": 1, "row": 3, "col": 6, "hp": 4, "ai_state": 0}],
        }
        n_obs = aip.observe_native_snapshot(sample_snap)
        n_act = aip.CaveNoireAI(target_quest=1, target_level=1).choose_action(n_obs)
        rec.exact("observe_native_snapshot adapts cleanly and yields legitimate action",
                  (n_obs.scene, n_obs.substate, n_act in aip.LEGITIMATE_ACTIONS),
                  ("DUNGEON", "EXPLORE", True))


def test_ai2_dual_parity_all_4_quests(rec: th.CheckRecorder) -> None:
    print("\n=== AI-2: Uninterrupted Dual-Parity Python AI Runs Across All 4 Quests ===")
    with rec.scenario("ai2_dual_parity_all_4_quests", mandatory=True, min_assertions=12):
        for q in (1, 2, 3, 4):
            m = rap.run_single_ai_parity(
                quest_type=q,
                quest_level=1,
                seed=0x1991,
                max_steps=220,
                visual_mode="fast",
                label_prefix="verify_",
            )
            qname = rap.QUEST_NAMES[q]
            print(
                f"  Q{q} ({qname:7s}) L1: parity_ok={m.parity_ok}, outcome={m.outcome}, "
                f"steps={m.steps}, floors={m.floors_visited}, rooms={m.rooms_visited_count}, "
                f"rng_calls={m.rng_calls_compared}, time={m.wall_time_s:.1f}s"
            )
            rec.equiv(
                f"Q{q} ({qname}) L1 uninterrupted dual-parity (ASM_DET == GB_C_DET, 0 reseeds)",
                m.parity_ok,
                True,
                f"failure={m.failure_kind}: {m.failure_detail} bundle={m.bundle_dir}",
            )
            rec.exact(
                f"Q{q} ({qname}) L1 reaches natural Quest Clear autonomously",
                m.outcome,
                "CLEARED",
                f"steps={m.steps}, floors={m.floors_visited}",
            )
            rec.invariant(
                f"Q{q} ({qname}) L1 exercises multi-floor & RNG-verified gameplay",
                m.max_floor_reached >= 2 and m.rng_calls_compared >= 15,
                f"max_floor={m.max_floor_reached}, rng_calls={m.rng_calls_compared}",
            )


def test_ai3_persistence_chain_parity(rec: th.CheckRecorder) -> None:
    print("\n=== AI-3: Long Uninterrupted Persistence-Chained Dual-Parity Run (Q1 L1 Clear -> Guild -> SRAM Unlock -> Q1 L2) ===")
    with rec.scenario("ai3_persistence_chain_parity", mandatory=True, min_assertions=5):
        policy = ps.ComparisonPolicy(visual_mode="fast")
        ai = aip.CaveNoireAI(quest_queue=[(1, 1), (1, 2)])
        entered_l2_dungeon = False
        l2_dungeon_steps = 0
        q1_l1_cleared = False
        unlocked_after_clear = 1
        rng_calls = 0

        with ps.PairedParitySession(
            seed=0x1991,
            policy=policy,
            session_label="verify_ai3_persist_chain",
        ) as sess:
            boot = sess.last_outcome
            assert boot is not None
            parity_ok = boot.ok
            fail_msg = f"{boot.failure_kind}: {boot.failure_detail}" if not boot.ok else ""

            for _ in range(180):
                if not parity_ok:
                    break
                obs = aip.observe_paired_session(sess)
                if obs.scene == "CLEARED" and obs.quest_type == 1 and obs.quest_level == 1:
                    q1_l1_cleared = True
                if obs.scene == "GUILD" and q1_l1_cleared:
                    unlocked_after_clear = obs.unlocked_level[0]
                if obs.scene == "DUNGEON" and obs.quest_type == 1 and obs.quest_level == 2:
                    entered_l2_dungeon = True
                    l2_dungeon_steps += 1
                    if l2_dungeon_steps >= 25:
                        break
                if obs.scene in ("CLEARED", "GAME_OVER") and entered_l2_dungeon:
                    break

                act = ai.choose_action(obs)
                out = sess.step(act)
                rng_calls += out.rng_calls_count
                if not out.ok:
                    parity_ok = False
                    fail_msg = f"step={out.step_index} {out.failure_kind}: {out.failure_detail} ({out.bundle_dir})"
                    break

            total_steps = sess.step_count

        print(
            f"  Chain result: parity_ok={parity_ok}, steps={total_steps}, rng_calls={rng_calls}, "
            f"l1_cleared={q1_l1_cleared}, unlocked_q1={unlocked_after_clear}, l2_steps={l2_dungeon_steps}"
        )
        rec.equiv("persistence chain maintains 100% dual-parity (state+RNG+SRAM+visual, 0 reseeds)", parity_ok, True, fail_msg)
        rec.exact("persistence chain naturally clears Q1 L1", q1_l1_cleared, True)
        rec.invariant("SRAM unlock persisted Q1 L2 on return to Guild", unlocked_after_clear >= 2, f"unlocked={unlocked_after_clear}")
        rec.exact("persistence chain enters Q1 L2 dungeon autonomously", entered_l2_dungeon, True)
        rec.invariant("persistence chain executes >=25 verified Q1 L2 dungeon steps", l2_dungeon_steps >= 25, f"l2_steps={l2_dungeon_steps}")


def _parse_map_budgets(map_path: Path) -> dict[str, int]:
    """Parse exact ROM Bank 0 (ALL sections < 0x4000), ROM Bank 1, and WRAM ends."""
    txt = map_path.read_text(encoding="utf-8", errors="replace")
    b0_end = 0
    b1_sz = 0
    wram_end = 0xC0A0
    for m in re.finditer(r"^([A-Za-z0-9_]+)\s+([0-9A-Fa-f]{8})\s+([0-9A-Fa-f]{8})", txt, re.M):
        sec = m.group(1)
        addr = int(m.group(2), 16)
        sz = int(m.group(3), 16)
        if sz == 0:
            continue
        if addr < 0x4000:
            end = addr + sz
            if end > b0_end:
                b0_end = end
        elif sec == "_CODE_1":
            b1_sz = sz
        elif 0xC000 <= addr < 0xE000:
            end = addr + sz
            if end > wram_end:
                wram_end = end
    return {
        "bank0_end": b0_end,
        "bank0_free": 0x4000 - b0_end,
        "bank1_size": b1_sz,
        "bank1_free": 0x4000 - b1_sz,
        "wram_end": wram_end,
        "wram_used": wram_end - 0xC0A0,
        "wram_free_stack": 0xE000 - wram_end,
    }


def test_ai4_portable_c_ai_and_gb_feasibility(rec: th.CheckRecorder) -> None:
    print("\n=== AI-4: Portable C99 AI Contract, Native 64-Game Matrix & Live GB Cartridge Feasibility ===")
    with rec.scenario("ai4_portable_c_ai_and_gb_feasibility", mandatory=True, min_assertions=16):
        # 4a. Static contract boundary on c_src/cn_ai.{h,c}
        cn_ai_c = (C_SRC_DIR / "cn_ai.c").read_text(encoding="utf-8")
        cn_ai_h = (C_SRC_DIR / "cn_ai.h").read_text(encoding="utf-8")
        includes_c = re.findall(r'^\s*#\s*include\s+[<"]([^>"]+)[>"]', cn_ai_c, flags=re.M)
        includes_h = re.findall(r'^\s*#\s*include\s+[<"]([^>"]+)[>"]', cn_ai_h, flags=re.M)
        allowed_c = {"stddef.h", "stdint.h", "stdbool.h", "string.h", "cn_ai.h", "cn_core.h"}
        allowed_h = {"stddef.h", "stdint.h", "stdbool.h", "cn_core.h"}

        rec.exact("cn_ai.c includes ONLY standard C99 headers + cn_ai.h/cn_core.h",
                  set(includes_c).issubset(allowed_c), True, f"includes={includes_c}")
        rec.exact("cn_ai.h includes ONLY standard C99 headers + cn_core.h",
                  set(includes_h).issubset(allowed_h), True, f"includes={includes_h}")
        # Strip C comments before checking code-level boundary invariants
        cn_ai_code = re.sub(r"/\*.*?\*/", "", cn_ai_c, flags=re.S)
        cn_ai_code = re.sub(r"//[^\n]*", "", cn_ai_code)
        rec.exact("cn_ai.c has ZERO direct GameModel dereferences (g->model)",
                  "->model" not in cn_ai_code and "GameModel" not in cn_ai_code, True)
        # Check zero non-const static/global mutable variables in cn_ai.c
        non_const_statics = [
            line.strip()
            for line in cn_ai_c.splitlines()
            if re.match(r"^static\s+(?!const\b)(?!inline\b)(?!void\b)(?!bool\b)(?!uint\w*\s+\w+\s*\()(?!CnStatus\b)", line)
            and "(" not in line
        ]
        rec.exact("cn_ai.c has ZERO mutable static/global variables", len(non_const_statics), 0, f"found={non_const_statics}")

        # 4b. Verify BOTH default release AND deterministic ROMs exclude ALL AI symbols!
        for noi_name in ("cave_noire_c.noi", "cave_noire_c_deterministic.noi"):
            noi_txt = (C_SRC_DIR / noi_name).read_text(encoding="utf-8")
            leaked = [
                ln for ln in noi_txt.splitlines()
                if "_cn_ai_" in ln or "_g_ai_" in ln or "_gb_autoplay_" in ln
            ]
            rec.exact(f"{noi_name} contains ZERO AI symbols", len(leaked), 0, f"leaked={leaked}")

        # 4c. Run native C99 64-game matrix (`test_ai_player`)
        ai_exe = C_SRC_DIR / "build" / ("test_ai_player.exe" if os.name == "nt" else "test_ai_player")
        if not ai_exe.is_file():
            subprocess.run(["make", "test-native"], cwd=str(C_SRC_DIR), check=True)
        proc = subprocess.run(
            [str(ai_exe), str(REPO_ROOT / "src" / "game.gb")],
            cwd=str(C_SRC_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        print("  " + proc.stdout.strip().replace("\n", "\n  "))
        m_sum = re.search(
            r"\[native_c_ai_player\]\s+passed=(\d+),\s*failed=(\d+)\s*\(games=(\d+),\s*cleared=(\d+),\s*sizeof\(CnAiState\)=(\d+)B\)",
            proc.stdout,
        )
        rec.exact("native test_ai_player exits 0 with valid summary", proc.returncode == 0 and m_sum is not None, True)
        if m_sum is not None:
            rec.exact("native test_ai_player reports 0 failures across 64 games",
                      (int(m_sum.group(2)), int(m_sum.group(3))), (0, 64))
            rec.invariant("native C99 AI clears >=28/64 games and sizeof(CnAiState)<=128B",
                          int(m_sum.group(4)) >= 28 and int(m_sum.group(5)) <= 128,
                          f"cleared={m_sum.group(4)}/64, sizeof={m_sum.group(5)}B")

        # 4d. Build optional GB autoplay cartridge (`make autoplay`) & measure TRUE ROM/WRAM budgets
        mk_proc = subprocess.run(
            ["make", "autoplay"],
            cwd=str(C_SRC_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        auto_rom = C_SRC_DIR / "cave_noire_c_autoplay.gb"
        auto_noi = C_SRC_DIR / "cave_noire_c_autoplay.noi"
        auto_map = C_SRC_DIR / "cave_noire_c_autoplay.map"
        rec.exact("make autoplay succeeds and emits cave_noire_c_autoplay.{gb,noi,map}",
                  mk_proc.returncode == 0 and auto_rom.is_file() and auto_noi.is_file() and auto_map.is_file(),
                  True, mk_proc.stdout[-300:] if mk_proc.returncode != 0 else "")

        bud = _parse_map_budgets(auto_map)
        syms = th.load_noi_symbols(auto_noi)
        ai_init_addr = syms.get("_cn_ai_init", 0)
        ai_choose_addr = syms.get("_cn_ai_choose_input_ex", 0)
        print(
            f"  GB Autoplay TRUE Budgets: Bank0 end=0x{bud['bank0_end']:04X}/0x4000 ({bud['bank0_free']}B free), "
            f"Bank1={bud['bank1_size']}B/16384B ({bud['bank1_free']}B free), "
            f"WRAM end=0x{bud['wram_end']:04X}/0xE000 ({bud['wram_used']}B used, {bud['wram_free_stack']}B stack headroom)"
        )
        rec.invariant("GB autoplay TRUE Bank 0 (all sections incl. _HOME/_GSINIT/_GSFINAL) <= 0x4000",
                      bud["bank0_end"] <= 0x4000, f"end=0x{bud['bank0_end']:04X}, free={bud['bank0_free']}B")
        rec.invariant("GB autoplay Bank 1 holds cn_ai.o and fits inside 16 KB (<= 16384B)",
                      1000 < bud["bank1_size"] <= 16384, f"Bank1={bud['bank1_size']}B")
        rec.exact("cn_ai_init and cn_ai_choose_input_ex reside in ROM Bank 1 (0x14000..0x17FFF)",
                  (0x14000 <= ai_init_addr < 0x18000, 0x14000 <= ai_choose_addr < 0x18000),
                  (True, True),
                  f"init=0x{ai_init_addr:X}, choose=0x{ai_choose_addr:X}")
        rec.invariant("GB autoplay WRAM (_DATA+_INITIALIZED) fits well below 4096B",
                      bud["wram_used"] <= 4096, f"used={bud['wram_used']}B, end=0x{bud['wram_end']:04X}")

        # 4e. Boot `cave_noire_c_autoplay.gb` live in headless PyBoy + measure REAL SM83 peak stack!
        lay = th.GameModelLayout.load(auto_rom, auto_noi)
        cleared = False
        floors: set[int] = set()
        wm_start = (bud["wram_end"] + 16) & ~1
        wm_end = 0xDF80  # Well below initial SP while covering full free WRAM
        with th.RomSession(auto_rom, "GB_AUTOPLAY_LIVE") as pb:
            pb.write_sram(bytes(512))
            # Let crt0 finish boot init (3 frames), then watermark unused WRAM with 0xA5
            pb.tick(3)
            for addr in range(wm_start, wm_end):
                pb._write_u8_raw(addr, 0xA5)

            for f in range(4, 3601):
                pb.tick(1)
                if f % 10 == 0:
                    sc = pb.read_u8(lay.addr("scene"))
                    if sc == 10:
                        floors.add(pb.read_u8(lay.addr("current_floor")))
                        out = pb.read_u8(lay.addr("dungeon.run_outcome"))
                        if out == 2:
                            cleared = True
                            break
                        if out == 1:
                            break
            decisions = pb.read_u16_le(syms["_g_ai_decisions"])
            max_vbl = pb.read_u8(syms["_g_ai_max_vbl_frames"])
            tot_vbl = pb.read_u16_le(syms["_g_ai_total_vbl_frames"])
            mean_vbl = tot_vbl / max(1, decisions)
            turns = pb.read_u16_le(lay.addr("dungeon.turn_count"))
            frames = pb.frames_elapsed

            # Scan upward from wm_start to find lowest stack address touched (byte != 0xA5)
            min_touched = wm_end
            for addr in range(wm_start, wm_end):
                if pb.read_u8(addr) != 0xA5:
                    min_touched = addr
                    break
            peak_stack_bytes = 0xE000 - min_touched
            stack_margin_bytes = min_touched - bud["wram_end"]

        print(
            f"  GB Autoplay Live PyBoy: cleared={cleared}, frames={frames}, floors={sorted(floors)}, "
            f"turns={turns}, decisions={decisions}, mean_vbl={mean_vbl:.2f}, max_vbl={max_vbl}, "
            f"peak_stack={peak_stack_bytes}B (min_SP=0x{min_touched:04X}, margin={stack_margin_bytes}B)"
        )
        rec.exact("cave_noire_c_autoplay.gb autonomously clears Q1 L1 with bounded VBlanks",
                  cleared and decisions > 20 and mean_vbl <= 6.0 and max_vbl <= 25,
                  True,
                  f"cleared={cleared}, decisions={decisions}, mean_vbl={mean_vbl:.2f}, max_vbl={max_vbl}")
        rec.invariant("measured SM83 peak stack leaves >= 2048 B untouched WRAM margin",
                      peak_stack_bytes > 0 and stack_margin_bytes >= 2048,
                      f"peak_stack={peak_stack_bytes}B, min_SP=0x{min_touched:04X}, margin={stack_margin_bytes}B")


def main() -> int:
    rec = th.CheckRecorder(SUITE_NAME)
    test_ai1_readonly_and_determinism(rec)
    test_ai2_dual_parity_all_4_quests(rec)
    test_ai3_persistence_chain_parity(rec)
    test_ai4_portable_c_ai_and_gb_feasibility(rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
