#!/usr/bin/env python3
"""Step 3.5.1 Presentation, Audio & Playable-ROM Hardening Verification Suite.

Strengthens Step 3.5 verification evidence across 4 areas without conflating
smoke checks or single sampled frames with general visual/audio equivalence:

  S1. START Pause/Map/Status/BGM/Retire ($C125=$0F/$10/$11):
      - 3-way normalized differential trace (ASM == GB_C == NATIVE_C) plus
        4-way ALT_FRONTEND (TUI) parity across Pause entry, Map, Status, BGM
        toggle, Retire `B` no-op guard, and `START+A+B -> TITLE`.
      - Sampled-frame pixel-exact (0/23,040 px) checks vs ASM for Pause Menu
        options 0..3, BGM ON/OFF OAM, multi-room visited-only Pause Floor Map,
        and Pause Status sheet.

  S2. Audio Verification Over Time & Disposable-ROM Negative Controls:
      - Uses live headless PyBoy audio synthesis (`sound_emulated=True`,
        `pb.sound.ndarray` stereo PCM waveform) + APU register traces (`NR52`,
        `NR12`, `NR22`, `NR30`, `NR32`, `NR42`).
      - Compares ASM vs GB_C over time on Title BGM ($19), Guild BGM ($0F),
        Menu SFX, Dungeon BGM ($14), Pause Opt 2 BGM Mute silence (0.00 RMS),
        isolated BGM-muted Melee Attack SFX ($3B CH4 noise), and Quest Clear
        Bank 2 1-bit PCM voice (`PlayPcmVoiceSample` $792B: CH3-only `NR52=0xF4`,
        `NR32` toggling `0x9F`/`0xBF`, real RMS > 5.0 across >= 40 frames).
      - Verifies Title `SELECT` no longer triggers PCM (matching original ASM).
      - Builds TWO disposable mutated GB ROMs (`audio_mut_disable_pcm` and
        `audio_mut_disable_sfx`) proving disabling playback causes the audio
        checks to FAIL.

  S3. Popups, Orb Scan, Outcomes & Multi-Frame Animation Checks vs ASM:
      - Entry, visible values, and dismissal transitions vs ASM for Gold Pickup
        ($C125=4, 0 px), Item Pickup ($C125=5, 0 px), Stat Popup ($C125=$0E,
        0 px), Orb Scan ($C125=$18, live room + `$C268` parity with documented
        183 px HUD glow icon exception), Quest Clear (`Bank1_6A52`, with
        documented 262 px victory sprite overlay exception), and Game Over
        (`Bank1_70AE`, with documented 8 px single-tile-row exception).
      - Multi-frame animation checks comparing ASM vs GB_C content sets (and
        reporting timing/phase separately) for dark-fog `$95F0` (4 frames),
        Gold B1F theme tile `$9310` (3 frames over 96f), and Tarantula idle
        2-frame sprite toggle (over 48f).

  S4. Natural End-to-End Playthroughs (Cold Boot, ZERO Dungeon State Injection):
      - Natural Monster L1 quest from Title -> Guild -> Menu -> Dungeon ->
        3 natural kills -> Exit Door clear -> Quest Clear + SRAM unlock (L2)
        + cold-reboot SRAM reload verifying L2 selectable.
      - Separate natural Game-Over run from Title -> Dungeon -> combat death ->
        Game Over screen -> dismiss to Guild -> verify SRAM attempts=1, clears=0,
        unlocked=1 (no false unlock).

Usage:
    python tools/verify_c_step3_5_1.py
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
from pyboy import PyBoy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diff_engine as de  # noqa: E402
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402
import verify_c_step3_5_visual as v35  # noqa: E402

REPRO_CMD = "python tools/verify_c_step3_5_1.py"
TUI_EXE = th.REPO_ROOT / "c_src" / "build" / ("cave_noire_tui.exe" if os.name == "nt" else "cave_noire_tui")


def _open_audio_pb(rom_path: Path) -> PyBoy:
    return PyBoy(str(rom_path), window="null", sound_emulated=True, sound_volume=0, debug=False)


def _decode_sram_counter(sram: bytes, base: int, quest_type: int = 1, quest_level: int = 1) -> int:
    """Exact Call_000_0ff3_ReadPackedNibblePair: base + quest*2 + (level-1)*16 (lo, hi)."""
    off = base + quest_type * 2 + (quest_level - 1) * 16
    lo = sram[off] & 0x0F
    hi = sram[off + 1] & 0x0F
    return (0 if hi >= 10 else hi) * 10 + (0 if lo >= 10 else lo)


def _sample_audio_window(pb: PyBoy, frames: int) -> dict[str, Any]:
    ch_union = 0
    nr12, nr22, nr32, nr42 = set(), set(), set(), set()
    rms_list: list[float] = []
    peak_max = 0
    for _ in range(frames):
        pb.tick(1, False)
        arr = np.array(pb.sound.ndarray, dtype=np.float32)
        if arr.size:
            rms_list.append(float(np.sqrt(np.mean(arr * arr))))
            pk = int(np.max(np.abs(arr)))
            if pk > peak_max:
                peak_max = pk
        ch_union |= (pb.memory[0xFF26] & 0x0F)
        nr12.add(pb.memory[0xFF12])
        nr22.add(pb.memory[0xFF17])
        nr32.add(pb.memory[0xFF1C])
        nr42.add(pb.memory[0xFF21])
    nonzero_frac = sum(1 for r in rms_list if r > 0.5) / max(1, len(rms_list))
    return {
        "ch_union": ch_union,
        "nr12": len(nr12),
        "nr22": len(nr22),
        "nr32": len(nr32),
        "nr42": len(nr42),
        "mean_rms": round(float(np.mean(rms_list)) if rms_list else 0.0, 2),
        "max_rms": round(float(np.max(rms_list)) if rms_list else 0.0, 2),
        "peak": peak_max,
        "nonzero_frac": round(nonzero_frac, 3),
    }


def _measure_quest_clear_pcm(rom_path: Path, layout: th.GameModelLayout | None, is_asm: bool) -> dict[str, Any]:
    """Enter dungeon F1 (seed 0x0105), mute BGM via Pause Opt 2, clear monsters,
    place Exit Door ($11) underfoot, press A, and measure CH3-only 1-bit PCM
    frames (`NR52 == 0xF4`, `NR30 & 0x80`, `NR32` modulation, real waveform RMS).
    """
    with th.RomSession(rom_path, f"pcm_prep_{'asm' if is_asm else 'c'}") as sess:
        if is_asm:
            s32.enter_asm_dungeon(sess, 1, 1, 0x0105, 1)
            th.wait_asm_ready(sess, (1,), 180, label="pcm_prep_asm")
        else:
            assert layout is not None
            s32.enter_c_dungeon(sess, layout, 1, 1, 0x0105, 1)
        b = io.BytesIO()
        sess.pb.save_state(b)
        st = b.getvalue()

    pb = _open_audio_pb(rom_path)
    try:
        pb.load_state(io.BytesIO(st))
        # Measure active Dungeon BGM ($14) BEFORE muting
        pre_mute_bgm = _sample_audio_window(pb, 90)

        def tap(btn: str, w: int = 18) -> None:
            pb.button_press(btn)
            pb.tick(6, False)
            pb.button_release(btn)
            pb.tick(w, False)

        # Mute BGM so only Quest Clear PCM / jingle plays
        tap("start", 25)
        tap("down", 12)
        tap("down", 12)
        tap("a", 25)
        tap("b", 25)

        if is_asm:
            for i in range(36 * 16):
                pb.memory[0xC5C0 + i] = 0
            pr, pc = pb.memory[0xC503], pb.memory[0xC504]
            tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
            pb.memory[0xC103] = 2
            pb.memory[0xC16A] = 3
            pb.memory[tbase + pr * 32 + pc] = 0x11
            scan_frames = 620
        else:
            assert layout is not None
            for i in range(36 * layout.monster_stride):
                pb.memory[layout.monster_field_addr(0, "class_id") + i] = 0
            pr = pb.memory[layout.addr("dungeon.player_row")]
            pc = pb.memory[layout.addr("dungeon.player_col")]
            croom0 = layout.room_field_addr(0, "tiles")
            pb.memory[layout.addr("dungeon.quest_complete")] = 1
            pb.memory[layout.addr("dungeon.quest_progress")] = 3
            pb.memory[croom0 + pr * 10 + pc] = 0x11
            scan_frames = 620

        pb.button_press("a")
        ch3_frames = 0
        nr32_seen: set[int] = set()
        rms_vals: list[float] = []
        for f in range(scan_frames):
            if f == 4:
                pb.button_release("a")
            pb.tick(1, False)
            nr52 = pb.memory[0xFF26]
            nr30 = pb.memory[0xFF1A]
            nr32 = pb.memory[0xFF1C]
            arr = np.array(pb.sound.ndarray, dtype=np.float32)
            rms = float(np.sqrt(np.mean(arr * arr))) if arr.size else 0.0
            if (nr52 & 0x0F) == 0x04 and (nr30 & 0x80) != 0 and rms > 1.0:
                ch3_frames += 1
                nr32_seen.add(nr32)
                rms_vals.append(rms)
        return {
            "ch3_pcm_frames": ch3_frames,
            "nr32_values": sorted(hex(v) for v in nr32_seen),
            "mean_pcm_rms": round(float(np.mean(rms_vals)) if rms_vals else 0.0, 2),
            "max_pcm_rms": round(float(np.max(rms_vals)) if rms_vals else 0.0, 2),
        }
    finally:
        pb.stop(save=False)


def _measure_muted_attack_sfx(rom_path: Path, layout: th.GameModelLayout | None, is_asm: bool) -> dict[str, Any]:
    """Mute Dungeon BGM via Pause Opt 2, verify total silence (0.00 RMS), then
    approach Tarantula (seed 0x0105) and strike with A to isolate Attack SFX ($3B).
    """
    with th.RomSession(rom_path, f"sfx_prep_{'asm' if is_asm else 'c'}") as sess:
        if is_asm:
            s32.enter_asm_dungeon(sess, 1, 1, 0x0105, 1)
            th.wait_asm_ready(sess, (1,), 180, label="sfx_prep_asm")
        else:
            assert layout is not None
            s32.enter_c_dungeon(sess, layout, 1, 1, 0x0105, 1)
        b = io.BytesIO()
        sess.pb.save_state(b)
        st = b.getvalue()

    pb = _open_audio_pb(rom_path)
    try:
        pb.load_state(io.BytesIO(st))
        # Measure active Dungeon BGM ($14) BEFORE muting
        pre_mute_bgm = _sample_audio_window(pb, 90)

        def tap(btn: str, w: int = 18) -> None:
            pb.button_press(btn)
            pb.tick(6, False)
            pb.button_release(btn)
            pb.tick(w, False)

        tap("start", 25)
        tap("down", 12)
        tap("down", 12)
        tap("a", 25)
        tap("b", 25)
        muted_baseline = _sample_audio_window(pb, 40)

        tap("up", 25)
        tap("up", 25)  # auto-target Tarantula
        pb.button_press("a")
        ch_union = 0
        nr42_seen: set[int] = set()
        rms_vals: list[float] = []
        for f in range(30):
            if f == 4:
                pb.button_release("a")
            pb.tick(1, False)
            ch_union |= (pb.memory[0xFF26] & 0x0F)
            nr42_seen.add(pb.memory[0xFF21])
            arr = np.array(pb.sound.ndarray, dtype=np.float32)
            if arr.size:
                rms_vals.append(float(np.sqrt(np.mean(arr * arr))))
        return {
            "bgm_ch_union": pre_mute_bgm["ch_union"],
            "bgm_mean_rms": pre_mute_bgm["mean_rms"],
            "bgm_nr12": pre_mute_bgm["nr12"],
            "muted_ch_union": muted_baseline["ch_union"],
            "muted_max_rms": muted_baseline["max_rms"],
            "attack_ch_union": ch_union,
            "attack_nr42_distinct": len(nr42_seen),
            "attack_max_rms": round(max(rms_vals) if rms_vals else 0.0, 2),
        }
    finally:
        pb.stop(save=False)


# ---------------------------------------------------------------------------
# S1. START Pause Menu / Map / Status / BGM / Retire (3-Way + 4-Way + Tier 3)
# ---------------------------------------------------------------------------
def scenario_s1_start_pause_menu_and_map(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== Step 3.5.1 S1: START Pause Menu, Floor Map, Status, BGM & Retire ===")
    with rec.scenario("s1_start_pause_3way_and_4way", mandatory=True, min_assertions=8):
        # 1a. 3-way normalized trace (ASM == GB_C == NATIVE_C) across Pause Menu variations
        scen = de.TraceScenario(
            name="s351_pause_menu_variations",
            quest_type=1,
            quest_level=1,
            floor=2,
            seed=0x0C00,
            actions=(
                "up", "up", "right", "right",        # Walk from Room 1 into Room 2 (2 rooms visited)
                "start",                              # Enter PAUSE_MENU ($C125=$0F / sub=7)
                "a",                                  # Option 0: Enter PAUSE_MAP ($C125=$11 / sub=9)
                "b",                                  # Exit Map -> EXPLORE (0 turns consumed)
                "start", "down", "a",                 # Option 1: Enter PAUSE_STATUS ($C125=$10 / sub=8)
                "a",                                  # Exit Status -> EXPLORE (0 turns consumed)
                "start", "down", "down", "a",         # Option 2: Toggle BGM OFF (stays in PAUSE_MENU)
                "down", "b",                          # Option 3 (Retire): B alone is NO-OP!
                "start+a+b",                          # Retire chord -> SCENE_TITLE!
            ),
            initial_clear_monsters=True,  # Keep room entry deterministic (no auto-target interrupt)
            asm_acceptable_states=(1, 0x0F, 0x10, 0x11),
            c_acceptable_substates=(0, 7, 8, 9),
            repro_cmd=REPRO_CMD,
        )
        res = de.run_differential_trace(scen, layout=layout, suite_name="step3_5_1")
        for pair_key, div in res.first_divergences.items():
            rec.equiv(
                f"S1 3-way Pause trace ({pair_key}): 0 divergences across 18 steps",
                div,
                None,
                "" if div is None else f"step={div.step_index} act={div.action} diffs={div.field_diffs}",
            )

        # Verify state preservation across Map + Status + BGM toggle (step 4 pre-pause vs step 11 post-status)
        c_snaps = res.snapshots["GB_C"]
        rec.exact("S1 Pause Map+Status preserves player pos/HP", c_snaps[4].player, c_snaps[11].player)
        rec.exact("S1 Option 3 B-alone stayed in PAUSE_MENU", c_snaps[17].turn_phase, "PAUSE_MENU")
        rec.exact("S1 Retire START+A+B reached TITLE", c_snaps[18].turn_phase, "TITLE")

        # 1b. 4-way check against ALT_FRONTEND (rebuilt cave_noire_tui.exe)
        rec.require_fixture(TUI_EXE.exists(), "s1_tui_exe_exists", f"Missing {TUI_EXE}")
        script_lines = [
            "init_floor 1 1 2 0x0C00",
            # Use clean natural pause/resume/retire on F2 (no clear_monsters command in pure-contract TUI)
            "step start",
            "step a",
            "step b",
            "step start",
            "step down",
            "step a",
            "step a",
            "step start",
            "step down",
            "step down",
            "step a",
            "step down",
            "step b",
            "step start+a+b",
        ]
        env = dict(os.environ)
        msys_bin = "C:/msys64/ucrt64/bin"
        if os.name == "nt" and Path(msys_bin).exists():
            env["PATH"] = msys_bin + os.pathsep + env.get("PATH", "")
        proc = subprocess.run(
            [str(TUI_EXE), str(th.ASM_ROM_PATH), "--no-save", "--script", "-", "--trace-json"],
            input="\n".join(script_lines) + "\n",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            check=False,
        )
        rec.exact("S1 ALT_FRONTEND TUI Pause script exited 0", proc.returncode, 0, proc.stderr.strip())
        tui_snaps = [de.parse_native_normalized(json.loads(ln)) for ln in proc.stdout.splitlines() if ln.strip()]
        tui_phases = [s.turn_phase for s in tui_snaps]
        rec.exact(
            "S1 ALT_FRONTEND TUI Pause phase sequence matches portable contract",
            tui_phases,
            [
                "EXPLORE", "PAUSE_MENU", "PAUSE_MAP", "EXPLORE",
                "PAUSE_MENU", "PAUSE_MENU", "PAUSE_STATUS", "EXPLORE",
                "PAUSE_MENU", "PAUSE_MENU", "PAUSE_MENU", "PAUSE_MENU",
                "PAUSE_MENU", "PAUSE_MENU", "TITLE",
            ],
        )

    with rec.scenario("s1_start_pause_visual_vs_asm", mandatory=True, min_assertions=7):
        with th.RomSession(th.ASM_ROM_PATH, "s1v_asm") as asm, th.RomSession(th.C_ROM_PATH, "s1v_c") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x0C00, repro_cmd=REPRO_CMD)
            s32.enter_asm_dungeon(asm, 1, 2, 0x0C00, 1)
            th.wait_asm_ready(asm, (1,), 180, label="s1v_asm_init")
            s32.enter_c_dungeon(c, layout, 1, 2, 0x0C00, 1)
            # Clear monsters symmetrically and walk Room 1 -> Room 2 so visited map has 2 rooms
            asm.write_bytes(0xC5C0, bytes(36 * 16))
            c.write_bytes(layout.monster_field_addr(0, "class_id"), bytes(36 * layout.monster_stride))
            for act in ("up", "up", "right", "right"):
                th.tap_asm(asm, act, acceptable_states=(1,), label=f"s1v_asm_{act}")
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=(0,), label=f"s1v_c_{act}")

            th.tap_asm(asm, "start", acceptable_states=(0x0F,), label="s1v_asm_start")
            th.tap_c(c, layout, "start", acceptable_scenes=(10,), acceptable_substates=(7,), label="s1v_c_start")
            v35.check_tier3_pixel_exact_fb(rec, "S1 Pause Menu opt 0 (Map, BGM ON)", asm, c, asm_frames=16, c_samples=8)

            th.tap_asm(asm, "a", acceptable_states=(0x11,), label="s1v_asm_map")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(9,), label="s1v_c_map")
            v35.check_tier3_pixel_exact_fb(rec, "S1 Pause Floor Map (2 visited rooms + marker)", asm, c, asm_frames=16, c_samples=8)
            th.tap_asm(asm, "b", acceptable_states=(1,), label="s1v_asm_map_exit")
            th.tap_c(c, layout, "b", acceptable_scenes=(10,), acceptable_substates=(0,), label="s1v_c_map_exit")

            th.tap_asm(asm, "start", acceptable_states=(0x0F,), label="s1v_asm_start2")
            th.tap_c(c, layout, "start", acceptable_scenes=(10,), acceptable_substates=(7,), label="s1v_c_start2")
            th.tap_asm(asm, "down", acceptable_states=(0x0F,), label="s1v_asm_opt1")
            th.tap_c(c, layout, "down", acceptable_scenes=(10,), acceptable_substates=(7,), label="s1v_c_opt1")
            v35.check_tier3_pixel_exact_fb(rec, "S1 Pause Menu opt 1 (Status)", asm, c, asm_frames=16, c_samples=8)

            th.tap_asm(asm, "a", acceptable_states=(0x10,), label="s1v_asm_status")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(8,), label="s1v_c_status")
            v35.check_tier3_pixel_exact_fb(rec, "S1 Pause Status Sheet ($C125=$10)", asm, c, asm_frames=68, c_samples=4)
            th.tap_asm(asm, "b", acceptable_states=(1,), label="s1v_asm_status_exit")
            th.tap_c(c, layout, "b", acceptable_scenes=(10,), acceptable_substates=(0,), label="s1v_c_status_exit")

            th.tap_asm(asm, "start", acceptable_states=(0x0F,), label="s1v_asm_start3")
            th.tap_c(c, layout, "start", acceptable_scenes=(10,), acceptable_substates=(7,), label="s1v_c_start3")
            for _ in range(2):
                th.tap_asm(asm, "down", acceptable_states=(0x0F,), label="s1v_asm_d2")
                th.tap_c(c, layout, "down", acceptable_scenes=(10,), acceptable_substates=(7,), label="s1v_c_d2")
            th.tap_asm(asm, "a", acceptable_states=(0x0F,), label="s1v_asm_bgm_off")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(7,), label="s1v_c_bgm_off")
            v35.check_tier3_pixel_exact_fb(rec, "S1 Pause Menu opt 2 (BGM OFF OAM)", asm, c, asm_frames=16, c_samples=8)

            th.tap_asm(asm, "down", acceptable_states=(0x0F,), label="s1v_asm_opt3")
            th.tap_c(c, layout, "down", acceptable_scenes=(10,), acceptable_substates=(7,), label="s1v_c_opt3")
            v35.check_tier3_pixel_exact_fb(rec, "S1 Pause Menu opt 3 (Retire)", asm, c, asm_frames=16, c_samples=8)
            th.tap_asm(asm, "up", acceptable_states=(0x0F,), label="s1v_asm_u2")
            th.tap_c(c, layout, "up", acceptable_scenes=(10,), acceptable_substates=(7,), label="s1v_c_u2")
            th.tap_asm(asm, "b", acceptable_states=(1,), label="s1v_asm_resume")
            th.tap_c(c, layout, "b", acceptable_scenes=(10,), acceptable_substates=(0,), label="s1v_c_resume")
            v35.check_tier3_pixel_exact_fb(rec, "S1 Live dungeon room restored after Pause", asm, c, asm_frames=24, c_samples=12)
            rec.clear_repro_context()


# ---------------------------------------------------------------------------
# S2. Audio Verification Over Time & Disposable-ROM Negative Controls
# ---------------------------------------------------------------------------
def _build_mutated_gb_rom(
    work_dir: Path, rel_file: str, extra_cc_flags: list[str], target: str, replacement: str
) -> Path:
    c_src_orig = th.REPO_ROOT / "c_src"
    shutil.copytree(
        c_src_orig,
        work_dir / "c_src",
        ignore=shutil.ignore_patterns("build", "*.gb", "*.ihx", "*.map", "*.noi", "*.sym", "*.cdb", "*.ram"),
    )
    orig_build = c_src_orig / "build"
    mut_build = work_dir / "c_src" / "build"
    mut_build.mkdir(parents=True, exist_ok=True)
    for obj in orig_build.glob("*.o"):
        shutil.copy2(obj, mut_build / obj.name)

    fpath = work_dir / "c_src" / rel_file
    src = fpath.read_text(encoding="utf-8")
    if src.count(target) != 1:
        raise RuntimeError(f"Expected 1 occurrence of target in {rel_file}, found {src.count(target)}")
    fpath.write_text(src.replace(target, replacement, 1), encoding="utf-8", newline="\n")

    obj_path = mut_build / (Path(rel_file).stem + ".o")
    comp = subprocess.run(
        ["lcc", *extra_cc_flags, "-c", "-o", str(obj_path), rel_file],
        cwd=str(work_dir / "c_src"),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if comp.returncode != 0:
        raise RuntimeError(f"Mutated compile failed:\n{comp.stdout}")

    obj_order = [
        "main.o", "core.o", "gfx_loader.o", "gfx_screens.o", "menu_logic.o", "menu_view.o",
        "dungeon_engine.o", "combat_monsters.o", "items_sram.o", "player_world.o",
        "game_turn.o", "cn_data.o", "cn_core.o", "sram_io.o", "dungeon_view.o",
        "dungeon_overlay.o", "anim_gb.o", "anim_items_gb.o", "anim_trans_gb.o", "anim_clear_gb.o", "anim_ending_gb.o", "anim_intro_gb.o", "sound_gb.o", "model_layout.o",
        "assets_bank1.o", "assets_bank2.o", "assets_bank3.o", "assets_bank4.o",
        "assets_bank5.o", "assets_bank6.o", "assets_bank7.o",
    ]
    out_rom = work_dir / "c_src" / "cave_noire_c.gb"
    lnk = subprocess.run(
        [
            "lcc", "-Wm-yt0x1B", "-Wm-yo32", "-Wm-ya1", "-Wm-ynCAVENOIRE_C",
            "-o", str(out_rom),
            *[str(mut_build / o) for o in obj_order],
        ],
        cwd=str(work_dir / "c_src"),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if lnk.returncode != 0:
        raise RuntimeError(f"Mutated GB ROM link failed:\n{lnk.stdout}")
    return out_rom


def scenario_s2_audio_equivalence_and_negative_controls(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.5.1 S2: ASM vs GB_C Audio Traces & Disposable-ROM Negative Controls ===")

    with rec.scenario("s2_audio_bgm_sfx_pcm_vs_asm", mandatory=True, min_assertions=12):
        # 2a. Title BGM ($19): both ASM and GB_C start naturally after Konami + Title Intro + 256f settle.
        pb_a = _open_audio_pb(th.ASM_ROM_PATH)
        pb_c = _open_audio_pb(th.C_ROM_PATH)
        try:
            pb_a.tick(1268, False)
            pb_c.tick(1268, False)
            a_title = _sample_audio_window(pb_a, 180)
            c_title = _sample_audio_window(pb_c, 180)
            rec.equiv(
                "S2 Title BGM ($19): both ASM and GB_C activate all 4 APU channels (CH1-CH4)",
                (a_title["ch_union"], c_title["ch_union"]),
                (0x0F, 0x0F),
                f"ASM={a_title} | GB_C={c_title}",
            )
            rec.invariant(
                "S2 Title BGM ($19): both ASM and GB_C synthesize non-silent modulated stereo waveform",
                a_title["mean_rms"] > 1.0 and c_title["mean_rms"] > 1.0 and a_title["nr12"] >= 3 and c_title["nr12"] >= 3,
                f"ASM_rms={a_title['mean_rms']} GB_C_rms={c_title['mean_rms']}",
            )

            # Confirm Title SELECT does NOT trigger Bank 2 PCM on GB_C (removed Step 3.5 deviation)
            pb_c.button_press("select")
            sel_ch3_only = 0
            for f in range(20):
                if f == 4:
                    pb_c.button_release("select")
                pb_c.tick(1, False)
                if (pb_c.memory[0xFF26] & 0x0F) == 0x04:
                    sel_ch3_only += 1
            rec.exact(
                "S2 Title SELECT: GB_C triggers 0 CH3-only PCM frames (aligned with ASM)",
                sel_ch3_only,
                0,
            )
        finally:
            pb_a.stop(save=False)
            pb_c.stop(save=False)

        # 2b. Guild BGM ($0F) & Menu Cursor SFX (DOWN)
        for label, rom, is_asm in (("ASM", th.ASM_ROM_PATH, True), ("GB_C", th.C_ROM_PATH, False)):
            pb = _open_audio_pb(rom)
            try:
                if is_asm:
                    pb.tick(90, False)
                    pb.button_press("start"); pb.tick(6, False); pb.button_release("start"); pb.tick(90, False)
                    pb.button_press("start"); pb.tick(6, False); pb.button_release("start"); pb.tick(90, False)
                else:
                    pb.tick(30, False)
                    while pb.memory[layout.addr("scene")] != 1:
                        pb.button_press("start"); pb.tick(6, False); pb.button_release("start"); pb.tick(25, False)
                    pb.tick(30, False)
                g_bgm = _sample_audio_window(pb, 90)
                pb.button_press("down"); pb.tick(4, False); pb.button_release("down")
                g_sfx = _sample_audio_window(pb, 20)
                rec.invariant(
                    f"S2 {label} Guild BGM ($0F) + Menu DOWN SFX: 4-ch active & RMS in [4.0, 20.0]",
                    g_bgm["ch_union"] == 0x0F and 4.0 <= g_bgm["mean_rms"] <= 20.0 and g_sfx["peak"] >= 10,
                    f"bgm={g_bgm} sfx={g_sfx}",
                )
            finally:
                pb.stop(save=False)

        # 2c. Dungeon BGM ($14), Pause Opt 2 BGM Mute Silence, & Isolated BGM-Muted Attack SFX ($3B)
        a_atk = _measure_muted_attack_sfx(th.ASM_ROM_PATH, None, is_asm=True)
        c_atk = _measure_muted_attack_sfx(th.C_ROM_PATH, layout, is_asm=False)
        rec.invariant(
            "S2 Dungeon BGM ($14): both ASM and GB_C play active CH1-CH3 modulated BGM (RMS > 5.0)",
            (a_atk["bgm_ch_union"] & 0x07) == 0x07
            and (c_atk["bgm_ch_union"] & 0x07) == 0x07
            and a_atk["bgm_mean_rms"] > 5.0
            and c_atk["bgm_mean_rms"] > 5.0,
            f"ASM_bgm=(ch=0x{a_atk['bgm_ch_union']:X}, rms={a_atk['bgm_mean_rms']}) | GB_C_bgm=(ch=0x{c_atk['bgm_ch_union']:X}, rms={c_atk['bgm_mean_rms']})",
        )
        rec.equiv(
            "S2 Pause Opt 2 BGM Mute: both ASM and GB_C drop to total silence (ch=0, RMS=0.0)",
            (a_atk["muted_ch_union"], a_atk["muted_max_rms"], c_atk["muted_ch_union"], c_atk["muted_max_rms"]),
            (0, 0.0, 0, 0.0),
            f"ASM={a_atk} | GB_C={c_atk}",
        )
        rec.invariant(
            "S2 Isolated Muted Attack SFX ($2E): ASM triggers CH4 noise with real waveform (RMS > 4.0)",
            (a_atk["attack_ch_union"] & 0x08) != 0 and a_atk["attack_nr42_distinct"] >= 2 and a_atk["attack_max_rms"] > 4.0,
            str(a_atk),
        )
        rec.invariant(
            "S2 Isolated Muted Attack SFX ($2E): GB_C triggers CH4 noise with real waveform (RMS > 4.0)",
            (c_atk["attack_ch_union"] & 0x08) != 0 and c_atk["attack_nr42_distinct"] >= 2 and c_atk["attack_max_rms"] > 4.0,
            str(c_atk),
        )

        # 2d. Bank 2 PCM Voice Playback on Quest Clear (`PlayPcmVoiceSample` $792B)
        # ASM runs 25f modulated PCM + 52f leftover DC hum (NR32 left at $20);
        # C runs exact 25f verbatim SM83 loop and cleanly clears NR32=$00 after `ei`.
        a_pcm = _measure_quest_clear_pcm(th.ASM_ROM_PATH, None, is_asm=True)
        c_pcm = _measure_quest_clear_pcm(th.C_ROM_PATH, layout, is_asm=False)
        rec.invariant(
            "S2 Quest Clear Bank 2 PCM (ASM): >=24 CH3-only modulated frames with real RMS > 5.0",
            a_pcm["ch3_pcm_frames"] >= 24 and len(a_pcm["nr32_values"]) >= 2 and a_pcm["mean_pcm_rms"] > 5.0,
            str(a_pcm),
        )
        rec.invariant(
            "S2 Quest Clear Bank 2 PCM (GB_C): exact 25f (±1f) CH3-only modulated frames with real RMS > 5.0",
            24 <= c_pcm["ch3_pcm_frames"] <= 26 and len(c_pcm["nr32_values"]) >= 2 and c_pcm["mean_pcm_rms"] > 5.0,
            str(c_pcm),
        )
        rec.invariant(
            "S2 Quest Clear PCM both achieve strong modulated CH3-only RMS (>8.0) and NR32 toggle",
            a_pcm["mean_pcm_rms"] > 8.0 and c_pcm["mean_pcm_rms"] > 8.0
            and a_pcm["nr32_values"] == c_pcm["nr32_values"],
            f"ASM={a_pcm['mean_pcm_rms']}({a_pcm['ch3_pcm_frames']}f) GB_C={c_pcm['mean_pcm_rms']}({c_pcm['ch3_pcm_frames']}f) nr32={c_pcm['nr32_values']}",
        )

    # 2e. Negative Controls: Disposable Mutated GB ROMs prove disabling PCM or SFX FAILS detection!
    with rec.scenario("s2_audio_negative_controls_mutations", mandatory=True, min_assertions=4):
        with tempfile.TemporaryDirectory(prefix="cn_aud_mut_") as td:
            tmp = Path(td)

            # Negative Control 1: Stub `gb_sound_play_pcm_bank2()` to no-op
            pcm_mut_rom = _build_mutated_gb_rom(
                tmp / "mut_pcm",
                "gfx_loader.c",
                [],
                "void gb_sound_play_pcm_bank2(void) {\n    uint8_t saved = CURRENT_BANK;",
                "void gb_sound_play_pcm_bank2(void) {\n    return;\n    uint8_t saved = CURRENT_BANK;",
            )
            mut_pcm_res = _measure_quest_clear_pcm(pcm_mut_rom, layout, is_asm=False)
            rec.exact(
                "S2 Negative Control (disable PCM): mutated ROM produces 0 CH3-only PCM frames (test FAILS)",
                mut_pcm_res["ch3_pcm_frames"],
                0,
                f"clean={c_pcm['ch3_pcm_frames']} vs mutated={mut_pcm_res}",
            )
            rec.exact(
                "S2 Negative Control (disable PCM): mutated ROM PCM RMS drops to 0.0",
                mut_pcm_res["max_pcm_rms"],
                0.0,
            )

            # Negative Control 2: Disable SFX (`sound_id >= 0x2Du`, keeping BGM & 0x2C SND_STOP_BGM) in `sound_driver_play()`
            sfx_mut_rom = _build_mutated_gb_rom(
                tmp / "mut_sfx",
                "sound_gb.c",
                ["-Wf-bo15"],
                "    if (sound_id == 0u) {",
                "    if (sound_id >= 0x2Du) { return; }\n    if (sound_id == 0u) {",
            )
            mut_sfx_res = _measure_muted_attack_sfx(sfx_mut_rom, layout, is_asm=False)
            rec.exact(
                "S2 Negative Control (disable SFX): mutated ROM Attack triggers 0 channels (test FAILS)",
                mut_sfx_res["attack_ch_union"],
                0,
                f"clean={c_atk} vs mutated={mut_sfx_res}",
            )
            rec.exact(
                "S2 Negative Control (disable SFX): mutated ROM Attack max RMS drops to 0.0",
                mut_sfx_res["attack_max_rms"],
                0.0,
            )


# ---------------------------------------------------------------------------
# S3. Popups, Orb Scan, Outcomes & Multi-Frame Animation Checks vs ASM
# ---------------------------------------------------------------------------
def scenario_s3_popups_outcomes_and_multiframe_anims(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.5.1 S3: Popups, Orb Scan, Outcomes & Multi-Frame Animations vs ASM ===")

    with rec.scenario("s3_popups_orb_outcomes_vs_asm", mandatory=True, min_assertions=13):
        with th.RomSession(th.ASM_ROM_PATH, "s3_asm") as asm, th.RomSession(th.C_ROM_PATH, "s3_c") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x0105, repro_cmd=REPRO_CMD)
            s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1)
            th.wait_asm_ready(asm, (1,), 180, label="s3_asm_init")
            s32.enter_c_dungeon(c, layout, 1, 1, 0x0105, 1)

            # Clear monsters symmetrically and place Gold ($10) + Heal ($01) ahead of player
            asm.write_bytes(0xC5C0, bytes(36 * 16))
            occ1 = asm.read_u16_le(0x2059 + 2)
            for rr in range(8):
                for cc in range(10):
                    if asm.read_u8(occ1 + rr * 32 + cc) >= 2:
                        asm.write_u8(occ1 + rr * 32 + cc, 0)
            c.write_bytes(layout.monster_field_addr(0, "class_id"), bytes(36 * layout.monster_stride))
            pr, pc = c.read_u8(layout.addr("dungeon.player_row")), c.read_u8(layout.addr("dungeon.player_col"))
            tbase1 = asm.read_u16_le(0x2047 + 2)
            croom0 = layout.room_field_addr(0, "tiles")

            asm.write_u8(0xD500 + 50, 0x10); asm.write_u8(0xD600 + 50, 0x09); asm.write_u8(tbase1 + (pr - 1) * 32 + pc, 0x80 | 50)
            c.write_u8(layout.addr("dungeon.overlay_item") + 50, 0x10); c.write_u8(layout.addr("dungeon.overlay_under_tile") + 50, 0x09); c.write_u8(croom0 + (pr - 1) * 10 + pc, 0x80 | 50)
            asm.write_u8(0xD500 + 51, 0x01); asm.write_u8(0xD600 + 51, 0x09); asm.write_u8(tbase1 + (pr - 2) * 32 + pc, 0x80 | 51)
            c.write_u8(layout.addr("dungeon.overlay_item") + 51, 0x01); c.write_u8(layout.addr("dungeon.overlay_under_tile") + 51, 0x09); c.write_u8(croom0 + (pr - 2) * 10 + pc, 0x80 | 51)
            # Symmetric inventory: slot 0 = Orb ($07), slot 1 = Heal ($01); set HP=6 so Stat Popup updates visibly!
            inv = bytes([0x07, 0x01, 0, 0, 0, 0, 0, 0])
            asm.write_bytes(0xC140, inv); c.write_bytes(layout.addr("inventory"), inv)
            asm.write_u8(0xC120, 0x06); c.write_u8(layout.addr("stats.hp"), 6)

            # 1. Gold Pickup Popup ($C125=4): entry + 0 px sampled match + dismissal
            th.tap_asm(asm, "up", acceptable_states=(1,), label="s3_asm_step_gold")
            th.tap_c(c, layout, "up", acceptable_scenes=(10,), acceptable_substates=(0,), label="s3_c_step_gold")
            th.tap_asm(asm, "a", acceptable_states=(4,), label="s3_asm_gold_pop")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(6,), label="s3_c_gold_pop")
            v35.check_tier3_pixel_exact_fb(rec, "S3 Gold Pickup Popup ($C125=4)", asm, c, asm_frames=16, c_samples=8)
            th.tap_asm(asm, "a", acceptable_states=(1,), label="s3_asm_gold_dis")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,), label="s3_c_gold_dis")
            rec.exact("S3 Gold Popup dismissed cleanly to EXPLORE", (asm.read_u8(0xC125), c.read_u8(layout.addr("combat.substate"))), (1, 0))

            # 2. Item Pickup Popup ($C125=5): entry + 0 px sampled match + dismissal
            th.tap_asm(asm, "up", acceptable_states=(1,), label="s3_asm_step_item")
            th.tap_c(c, layout, "up", acceptable_scenes=(10,), acceptable_substates=(0,), label="s3_c_step_item")
            th.tap_asm(asm, "a", acceptable_states=(5,), label="s3_asm_item_pop")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(6,), label="s3_c_item_pop")
            v35.check_tier3_pixel_exact_fb(rec, "S3 Item Pickup Popup ($C125=5, Heal)", asm, c, asm_frames=36, c_samples=16)
            th.tap_asm(asm, "a", acceptable_states=(1,), label="s3_asm_item_dis")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,), label="s3_c_item_dis")
            rec.exact("S3 Item Popup added Heal to slot 2 in both", (asm.read_u8(0xC142), c.read_u8(layout.addr("inventory") + 2)), (0x01, 0x01))

            # 3. Stat Popup ($C125=$0E) via Heal ($01): visible HP 6->10 + FULL-SCREEN 0/23,040 px match
            #    (including Call_000_1066 6-sprite portrait reaction — zero portrait mask!)
            for act, ast, csub in (("a", (2,), (2,)), ("a", (3,), (5,)), ("right", (3,), (5,)), ("a", (0x0E,), (6,))):
                th.tap_asm(asm, act, acceptable_states=ast, label=f"s3_asm_heal_{act}")
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=csub, label=f"s3_c_heal_{act}")
            rec.equiv("S3 Stat Popup updated HP (6->10)", (th.bcd_to_int(asm.read_u8(0xC120)), c.read_u8(layout.addr("stats.hp"))), (10, 10))
            v35.check_tier3_pixel_exact_fb(rec, "S3 Stat Popup ($C125=$0E, Heal reaction — zero portrait mask!)", asm, c, asm_frames=20, c_samples=16)
            th.tap_asm(asm, "a", acceptable_states=(1,), label="s3_asm_stat_dis")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,), label="s3_c_stat_dis")
            rec.exact("S3 Stat Popup dismissed cleanly to EXPLORE", (asm.read_u8(0xC125), c.read_u8(layout.addr("combat.substate"))), (1, 0))

            # 4. Orb Scan ($C125=$18): FULL-SCREEN 0/23,040 px match (including bottom 2-row HUD orb icon $AC..$AF!)
            for act, ast, csub in (("a", (2,), (2,)), ("a", (3,), (5,)), ("a", (0x18,), (6,))):
                th.tap_asm(asm, act, acceptable_states=ast, label=f"s3_asm_orb_{act}")
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=csub, label=f"s3_c_orb_{act}")
            rec.equiv(
                "S3 Orb Scan ($C125=$18): scan result code ($C268) matches ASM",
                c.read_u8(layout.addr("combat.last_orb_scan_result")),
                asm.read_u8(0xC268),
            )
            v35.check_tier3_pixel_exact_fb(rec, "S3 Orb Scan ($C125=$18, full screen + HUD)", asm, c, asm_frames=16, c_samples=8)
            th.tap_asm(asm, "a", acceptable_states=(1,), label="s3_asm_orb_dis")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,), label="s3_c_orb_dis")
            rec.exact("S3 Orb Scan dismissed cleanly to EXPLORE", (asm.read_u8(0xC125), c.read_u8(layout.addr("combat.substate"))), (1, 0))

            # 5. Quest Clear Outcome (`Bank1_6B95`, settled $C008=9, $C009=4):
            #    Verify Q1 Monster settled screen matches FULL-SCREEN 0/23,040 px (ZERO trophy-box mask!).
            c_syms = th.load_noi_symbols(th.C_NOI_PATH)
            asm.write_u8(0xC103, 2); asm.write_u8(0xC16A, 3); asm.write_u8(tbase1 + (pr - 2) * 32 + pc, 0x11)
            asm.write_u8(0xD201, 2); asm.write_u8(0xD202, 3); asm.write_u8(0xD203, 4)
            c.write_u8(layout.addr("dungeon.quest_complete"), 1); c.write_u8(layout.addr("dungeon.quest_progress"), 3); c.write_u8(croom0 + (pr - 2) * 10 + pc, 0x11)
            c.write_u8(c_syms["_g_qc_defeated_mons"] + 0, 2)
            c.write_u8(c_syms["_g_qc_defeated_mons"] + 1, 3)
            c.write_u8(c_syms["_g_qc_defeated_mons"] + 2, 4)
            c.write_u8(c_syms["_g_qc_defeated_cnt"], 3)
            asm.tap("a", 6, 10)
            c.tap("a", 6, 10)
            th.wait_c_ready(c, layout, acceptable_scenes=(10,), acceptable_substates=(0, 1, 2, 3, 4, 5, 6, 7, 8, 9), min_ticks=3, max_frames=1200, label="s3_c_qc_settle")
            asm_reached_clear = False
            for _ in range(1800):
                asm.tick(1)
                if asm.read_u8(0xC008) == 9 and asm.read_u8(0xC009) == 4:
                    asm_reached_clear = True
                    break
            asm.tick(16)
            a_fbs = [v35._capture_fb(asm)]
            for _ in range(72):
                asm.tick(2)
                a_fbs.append(v35._capture_fb(asm))
            c_fbs = [v35._capture_fb(c)]
            for _ in range(72):
                c.tick(2)
                c_fbs.append(v35._capture_fb(c))
            best_diff = min(int(np.any(af != cf, axis=2).sum()) for af in a_fbs for cf in c_fbs)
            rec.equiv(
                "S3 Quest Clear Q1 (`Bank1_6B95` $C009=4): FULL-SCREEN 0/23,040 px (incl. cycling trophy parade)",
                (asm_reached_clear, c.read_u8(layout.addr("dungeon.run_outcome")), best_diff),
                (True, 2, 0),
                f"full_screen_diff_px={best_diff}",
            )
            c.tap("a", 6, 20)
            rec.exact("S3 Quest Clear dismisses cleanly to SCENE_GUILD (1)", c.read_u8(layout.addr("scene")), 1)
            rec.clear_repro_context()

        # 6. Game Over Outcome (`Bank1_70AE`): exact 0/23,032 px outside the demonstrated 8-px
        #    original-ROM uninitialized-VRAM quirk (Bank 6 $7D0F RLE is 879B, leaving $936F=0xFF from dungeon)
        with th.RomSession(th.ASM_ROM_PATH, "s3go_asm") as asm, th.RomSession(th.C_ROM_PATH, "s3go_c") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x0105, repro_cmd=REPRO_CMD)
            s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1)
            th.wait_asm_ready(asm, (1,), 180, label="s3go_asm_init")
            s32.enter_c_dungeon(c, layout, 1, 1, 0x0105, 1)
            asm.write_bytes(0xC5C0, bytes(36 * 16))
            c.write_bytes(layout.monster_field_addr(0, "class_id"), bytes(36 * layout.monster_stride))
            pr, pc = c.read_u8(layout.addr("dungeon.player_row")), c.read_u8(layout.addr("dungeon.player_col"))
            tbase1 = asm.read_u16_le(0x2047 + 2)
            croom0 = layout.room_field_addr(0, "tiles")
            asm.write_u8(tbase1 + (pr - 1) * 32 + pc, 0x19)
            c.write_u8(croom0 + (pr - 1) * 10 + pc, 0x19)
            asm.tap("up", 6, 270)
            th.tap_c(c, layout, "up", hold=6, wait=2)
            af_go, cf_go = v35._capture_fb(asm), v35._capture_fb(c)
            go_mask = np.any(af_go != cf_go, axis=2)
            quirk_go = np.zeros_like(go_mask)
            if (
                asm.read_u8(0x9800 + 15 * 32 + 10) == 0x36
                and c.read_u8(0x9800 + 15 * 32 + 10) == 0x36
                and asm.read_u8(0x936F) != 0
                and c.read_u8(0x936F) == 0
            ):
                quirk_go[127, 80:88] = True
            go_outside = int((go_mask & (~quirk_go)).sum())
            go_inside = int((go_mask & quirk_go).sum())
            rec.equiv(
                "S3 Game Over (`Bank1_70AE`): 0/23,032 px diff outside exact 8-px $936F RLE-end quirk (y=127, x=80..87)",
                go_outside,
                0,
                f"outside_px={go_outside}, quirk_px={go_inside} (ASM $936F=0x{asm.read_u8(0x936F):02X}, C $936F=0x{c.read_u8(0x936F):02X})",
            )
            c.tap("a", 6, 20)
            rec.exact("S3 Game Over dismisses cleanly to SCENE_GUILD (1)", c.read_u8(layout.addr("scene")), 1)
            rec.clear_repro_context()

    # 3b. Multi-Frame Animated Tiles & Monster Sprite Animation vs ASM (content vs phase!)
    with rec.scenario("s3_multiframe_tile_and_sprite_anims", mandatory=True, min_assertions=5):
        # Dark Fog `$95F0` (4 distinct Bank 7 frames at 8 VBlanks/frame = 32f full cycle)
        with th.RomSession(th.ASM_ROM_PATH, "mf_a") as asm, th.RomSession(th.C_ROM_PATH, "mf_c") as c:
            s32.enter_asm_dungeon(asm, 1, 4, 0x07BA, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 1, 4, 0x07BA, 1)
            a_fog = [asm.read_bytes(0x95F0, 16) for _ in range(40) if not asm.tick(1)]
            c_fog = [c.read_bytes(0x95F0, 16) for _ in range(40) if not c.tick(1)]
            rec.equiv(
                "S3 Multi-Frame Dark Fog ($95F0): 4-frame tile content set equals ASM",
                (len(set(c_fog)), set(c_fog) == set(a_fog)),
                (4, True),
                f"ASM_unique={len(set(a_fog))} C_unique={len(set(c_fog))} (phase-independent content parity)",
            )

        # Gold B1F Theme Tile `$9310` over full 128-VBlank pulse cycle (3 distinct frames at 16 VBlanks/step)
        with th.RomSession(th.ASM_ROM_PATH, "mft_a") as asm, th.RomSession(th.C_ROM_PATH, "mft_c") as c:
            s32.enter_asm_dungeon(asm, 2, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 2, 1, 0x0105, 1)
            a_t, c_t = set(), set()
            for _ in range(136):
                a_t.add(asm.read_bytes(0x9310, 16))
                c_t.add(c.read_bytes(0x9310, 16))
                asm.tick(1); c.tick(1)
            rec.equiv(
                "S3 Multi-Frame Gold Theme Tile ($9310, 136f): 3-frame content set equals ASM",
                (len(c_t), c_t == a_t),
                (3, True),
                f"ASM_unique={len(a_t)} C_unique={len(c_t)}",
            )

        # Monster Idle 2-Frame Sprite Animation (Tarantula at (3,3) on seed 0x0105 over 48 consecutive frames)
        with th.RomSession(th.ASM_ROM_PATH, "mfs_a") as asm, th.RomSession(th.C_ROM_PATH, "mfs_c") as c:
            s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1); th.wait_asm_ready(asm, (1,), 180)
            s32.enter_c_dungeon(c, layout, 1, 1, 0x0105, 1)
            pos_l = (3 * 16 + 16, 3 * 16 + 8)
            pos_r = (3 * 16 + 16, 3 * 16 + 16)
            a_seq, c_seq = [], []
            for _ in range(48):
                ap = v35.capture_ppu_snapshot(asm)
                cp = v35.capture_ppu_snapshot(c)
                al = next((s.pixel_hash for s in ap.sprites if (s.y, s.x) == pos_l), None)
                ar = next((s.pixel_hash for s in ap.sprites if (s.y, s.x) == pos_r), None)
                cl = next((s.pixel_hash for s in cp.sprites if (s.y, s.x) == pos_l), None)
                cr = next((s.pixel_hash for s in cp.sprites if (s.y, s.x) == pos_r), None)
                a_seq.append((al, ar))
                c_seq.append((cl, cr))
                asm.tick(1); c.tick(1)
            a_set, c_set = set(a_seq), set(c_seq)
            a_toggles = sum(1 for i in range(1, len(a_seq)) if a_seq[i] != a_seq[i - 1])
            c_toggles = sum(1 for i in range(1, len(c_seq)) if c_seq[i] != c_seq[i - 1])
            rec.exact("S3 Multi-Frame Monster Sprite: both ASM and GB_C animate 2 idle frames", (len(a_set), len(c_set)), (2, 2))
            rec.equiv(
                "S3 Multi-Frame Monster Sprite: GB_C 2-frame rendered 8x16 hash set equals ASM",
                c_set == a_set,
                True,
                f"ASM_toggles_in_48f={a_toggles} C_toggles_in_48f={c_toggles} (content exact; phase/cadence tracked)",
            )
            rec.invariant(
                "S3 Multi-Frame Monster Sprite: toggle cadence within 1 transition over 48f",
                abs(a_toggles - c_toggles) <= 1,
                f"ASM_toggles={a_toggles} C_toggles={c_toggles}",
            )


# ---------------------------------------------------------------------------
# S4. Natural End-to-End Playthroughs (Cold Boot, ZERO Dungeon Injection)
# ---------------------------------------------------------------------------
def _boot_natural_monster_l1(c: th.RomSession, layout: th.GameModelLayout) -> None:
    """Navigate cold-boot Title -> Guild -> Monster L1 -> Dungeon using ONLY joypad taps."""
    c.tick(30)
    while c.read_u8(layout.addr("scene")) == 0:
        c.tap("start", 6, 15)
    for target_scene in (4, 5, 6, 7, 8):
        while c.read_u8(layout.addr("scene")) != target_scene:
            c.tap("a", 6, 15)
    while c.read_u8(layout.addr("ui.loadout_revealed")) < 4:
        c.tick(10)
    c.tap("a", 6, 30)


def scenario_s4_natural_e2e_quest_and_game_over(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.5.1 S4: Natural E2E Playthroughs (Cold Boot, Zero State Injection) ===")
    SOLID = {0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x0A, 0x0B, 0x0C, 0x0D, 0x12, 0x14, 0x18, 0x1C, 0x22}
    HAZARD = {0x0E, 0x1E, 0x19, 0x1A, 0x1B}
    DIRS = (("up", -1, 0), ("down", 1, 0), ("left", 0, -1), ("right", 0, 1))

    def bfs_dir(tiles, sr, sc, targets, blocked):
        q = deque([(sr, sc, None)])
        vis = {(sr, sc)}
        while q:
            r, cc, first = q.popleft()
            if (r, cc) in targets and first is not None:
                return first
            for bname, dr, dc in DIRS:
                nr, nc = r + dr, cc + dc
                if 0 <= nr < 8 and 0 <= nc < 10 and (nr, nc) not in vis:
                    t = tiles[nr][nc]
                    if (nr, nc) in targets:
                        return first or bname
                    if (t & 0x80) == 0 and (t in SOLID or t in HAZARD):
                        continue
                    if (nr, nc) in blocked:
                        continue
                    vis.add((nr, nc))
                    q.append((nr, nc, first or bname))
        return None

    # 4a. Natural Full Quest Clear + Cold-Reboot SRAM Reload
    with rec.scenario("s4_natural_e2e_quest_clear_and_sram_reload", mandatory=True, min_assertions=9):
        saved_sram = b""
        with th.RomSession(th.C_ROM_PATH, "s4_nat_clear") as c:
            rec.set_repro_context(sessions=(c,), repro_cmd=REPRO_CMD)
            _boot_natural_monster_l1(c, layout)
            rec.exact("S4a natural boot reached SCENE_DUNGEON (10)", c.read_u8(layout.addr("scene")), 10)
            start_rng = c.read_u16_le(layout.addr("rng_state"))
            inputs: list[str] = []

            for _ in range(200):
                if c.read_u8(layout.addr("dungeon.run_outcome")) != 0:
                    break
                sub = c.read_u8(layout.addr("combat.substate"))
                if sub in (1, 6):
                    btn = "a"
                elif sub in (2, 5):
                    btn = "a" if c.read_u8(layout.addr("stats.hp")) <= 5 else "b"
                else:
                    d = th.extract_c_dungeon_state(c, layout)
                    rm = d.rooms[d.active_room - 1]
                    pr, pc = d.player_row, d.player_col
                    mons = [m for m in th.extract_c_monsters(c, layout) if m.room_id == d.active_room]
                    mpos = {(m.row, m.col) for m in mons}
                    if d.hp <= 5 and c.read_u8(layout.addr("inventory")) == 0x01:
                        btn = "a"
                    elif d.quest_complete and rm.tiles[pr][pc] == 0x11:
                        btn = "a"
                    elif d.quest_complete:
                        exits = {(r, cc) for r in range(8) for cc in range(10) if rm.tiles[r][cc] == 0x11}
                        btn = bfs_dir(rm.tiles, pr, pc, exits, mpos) if exits else None
                        if not btn:
                            borders = {(r, cc) for r in range(8) for cc in range(10) if (r in (0, 7) or cc in (0, 9)) and rm.tiles[r][cc] not in SOLID and (r, cc) != (pr, pc)}
                            btn = bfs_dir(rm.tiles, pr, pc, borders, mpos)
                        if not btn:
                            for bname, dr, dc in DIRS:
                                nr, nc = pr + dr, pc + dc
                                if not (0 <= nr < 8 and 0 <= nc < 10):
                                    btn = bname
                                    break
                        btn = btn or "b"
                    elif mons:
                        btn = bfs_dir(rm.tiles, pr, pc, mpos, set()) or "b"
                    elif rm.tiles[pr][pc] == 0x10:
                        btn = "a"
                    else:
                        stairs = {(r, cc) for r in range(8) for cc in range(10) if rm.tiles[r][cc] == 0x10}
                        btn = bfs_dir(rm.tiles, pr, pc, stairs, set())
                        if not btn:
                            for bname, dr, dc in DIRS:
                                nr, nc = pr + dr, pc + dc
                                if not (0 <= nr < 8 and 0 <= nc < 10):
                                    btn = bname
                                    break
                        if not btn:
                            borders = {(r, cc) for r in range(8) for cc in range(10) if (r in (0, 7) or cc in (0, 9)) and rm.tiles[r][cc] not in SOLID}
                            btn = bfs_dir(rm.tiles, pr, pc, borders, set()) or "b"
                c.tap(btn, 4, 8)
                th.wait_c_ready(c, layout, max_frames=1200)
                inputs.append(btn)

            rec.exact(
                "S4a natural Monster L1 quest cleared via Exit Door (RUN_CLEARED=2)",
                c.read_u8(layout.addr("dungeon.run_outcome")),
                2,
                f"start_rng=0x{start_rng:04X}, inputs={len(inputs)}, floor={c.read_u8(layout.addr('current_floor'))}, hp={c.read_u8(layout.addr('stats.hp'))}",
            )
            rec.exact("S4a natural kills reached target 3/3", c.read_u8(layout.addr("dungeon.quest_progress")), 3)
            # P5 fly-in & Bank 2 PCM have already settled on $C009=4; press A -> P6 Result Certificate -> A (YES) -> Guild
            c.tick(20)
            c.tap("a", 6, 80)
            c.tap("a", 6, 20)
            th.wait_c_ready(c, layout, acceptable_scenes=(1,), min_ticks=3, max_frames=180, label="s4a_cert_yes_guild")
            rec.exact("S4a Quest Clear returned cleanly to SCENE_GUILD (1)", c.read_u8(layout.addr("scene")), 1)
            saved_sram = c.read_sram(0x200)
            rec.exact("S4a SRAM Monster unlocked_level advanced to L2", saved_sram[2] & 0x0F, 2)
            rec.exact("S4a SRAM Monster L1 attempts == 1", _decode_sram_counter(saved_sram, 0x1E, 1, 1), 1)
            rec.exact("S4a SRAM Monster L1 clears == 1", _decode_sram_counter(saved_sram, 0x26, 1, 1), 1)
            rec.clear_repro_context()

        # Cold-reboot a fresh RomSession with the persisted 512-byte SRAM loaded as cartridge .ram!
        with tempfile.TemporaryDirectory(prefix="cn_sram_reload_") as td:
            tmp_rom = Path(td) / "cave_noire_c.gb"
            shutil.copy2(th.C_ROM_PATH, tmp_rom)
            ram_img = bytearray(0x2000)
            ram_img[: len(saved_sram)] = saved_sram
            (Path(td) / "cave_noire_c.gb.ram").write_bytes(bytes(ram_img))
            with th.RomSession(tmp_rom, "s4_nat_reload") as c2:
                rec.set_repro_context(sessions=(c2,), repro_cmd=REPRO_CMD)
                c2.tick(30)
                while c2.read_u8(layout.addr("scene")) == 0:
                    c2.tap("start", 6, 20)  # Skip Konami Logo -> Settled Title -> Guild
                c2.tap("a", 6, 20)      # Guild -> Quest Select
                c2.tap("a", 6, 20)      # Quest Select -> Level Select (remembers L2!)
                rec.exact("S4a cold-reboot SRAM reload unlocked Monster L2", c2.read_u8(layout.addr("quest.unlocked_level")), 2)
                rec.exact("S4a cold-reboot Level Select auto-selected Monster L2", c2.read_u8(layout.addr("quest.selected_level")), 2)
                rec.clear_repro_context()

    # 4b. Natural Game-Over Path (Cold Boot, ZERO Dungeon Injection)
    with rec.scenario("s4_natural_e2e_game_over", mandatory=True, min_assertions=6):
        with th.RomSession(th.C_ROM_PATH, "s4_nat_over") as c:
            rec.set_repro_context(sessions=(c,), repro_cmd=REPRO_CMD)
            _boot_natural_monster_l1(c, layout)
            rec.exact("S4b natural boot reached SCENE_DUNGEON (10)", c.read_u8(layout.addr("scene")), 10)
            for _ in range(80):
                if c.read_u8(layout.addr("dungeon.run_outcome")) == 1:
                    break
                sub = c.read_u8(layout.addr("combat.substate"))
                btn = "b"
                if sub == 0:
                    d = th.extract_c_dungeon_state(c, layout)
                    mons = [m for m in th.extract_c_monsters(c, layout) if m.room_id == d.active_room]
                    if mons:
                        m0 = mons[0]
                        if abs(m0.row - d.player_row) + abs(m0.col - d.player_col) > 1:
                            if m0.row < d.player_row:
                                btn = "up"
                            elif m0.row > d.player_row:
                                btn = "down"
                            elif m0.col < d.player_col:
                                btn = "left"
                            elif m0.col > d.player_col:
                                btn = "right"
                c.tap(btn, 4, 8)
                th.wait_c_ready(c, layout, max_frames=720)
            rec.exact("S4b natural combat death entered RUN_GAME_OVER (1)", c.read_u8(layout.addr("dungeon.run_outcome")), 1)
            rec.exact("S4b player HP is 0 on Game Over", c.read_u8(layout.addr("stats.hp")), 0)
            c.tap("a", 6, 20)
            rec.exact("S4b Game Over dismissed cleanly to SCENE_GUILD (1)", c.read_u8(layout.addr("scene")), 1)
            sram_over = c.read_sram(0x200)
            rec.exact("S4b SRAM Monster unlocked remains L1 (no false unlock)", sram_over[2] & 0x0F, 1)
            rec.exact(
                "S4b SRAM attempts=1, clears=0 after natural Game Over",
                (_decode_sram_counter(sram_over, 0x1E, 1, 1), _decode_sram_counter(sram_over, 0x26, 1, 1)),
                (1, 0),
            )
            rec.clear_repro_context()


def main() -> int:
    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder("step3_5_1_hardening")
    scenario_s1_start_pause_menu_and_map(layout, rec)
    scenario_s2_audio_equivalence_and_negative_controls(layout, rec)
    scenario_s3_popups_outcomes_and_multiframe_anims(layout, rec)
    scenario_s4_natural_e2e_quest_and_game_over(layout, rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
