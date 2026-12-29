#!/usr/bin/env python3
"""Mandatory Comprehensive Dual-Parity Audio Verification Suite (`audio_parity`).

Compares Cave Noire's GBDK-2020 C port (`c_src/cave_noire_c.gb`) against the
untouched ASM oracle (`src/game.gb`) using frame-by-frame APU register timelines
(`NR52`, `NR51`, `NR10`, `NR11/12/14`, `NR21/22/24`, `NR30/32`, `NR42/43`) AND
live PyBoy stereo PCM waveform features (RMS envelope correlation, L1 similarity,
mean/max RMS, zero-crossing rate) — NEVER equating nonzero RMS or channel
activity with audio equivalence.

Scenarios:
  A1. BGM Tempo (64.000 Hz Timer IRQ), Channel/Register Timeline & Waveform Parity:
      Title (0x19), Guild (0x0F), Dungeon Themes 0-3 (0x14/0x1B/0x1A/0x16),
      Dark Floor (0x10), Exit Door Escape (0x12), Game Over (0x25), and
      Quest Clear (0x26).
  A2. Mute/Unmute (0x2C / $6600), 5-Step BGM Fade-Out ($C03D), SFX-over-BGM Masking
      & Live LCD-Off Continuity:
      Pause Opt 2 Mute (0.00 RMS while CH4 Attack SFX plays), Unmute ($6600 -> 0x15),
      CH1 Pulse SFX masking over active BGM with clean NR10/CH1 restore (`g_shadow_nr[0]`),
      5-step $C03D fade-out (step-1 CH4 perc stop, progressive mid attenuation, step-5
      silence), and live 64 Hz Timer ISR continuity during LCDC.7==0 VRAM loads.
  A3. Isolated SFX Event Signature & Time-Ordered Waveform Parity (BGM muted):
      Attack (0x2E), Monster Kill (0x38), Player Hit (0x6A & 0x3A), Heal/Stat-Up
      (0x63), Fire (0x44), Faigaa (0x70), Boulder (0x47), Chest (0x4C), Gold (0x48),
      Drop (0x39), Blocked (0x4B), Cursor (0x30/0x32/0x34), Confirm (0x35/0x59),
      and Orb Scan (0x1E..0x21) + popup-dismiss BGM resume ($6600 -> 0x15).
  A4. Bank 2 1-Bit PCM Exact Duration & Waveform Parity (`PlayPcmVoiceSample`):
      PC-bracketed 25f (±1f) modulated PCM duration on BOTH ASM and C, matching
      NR32 toggle (`0x9f`/`0xbf`), stereo RMS envelope correlation >= 0.90, and
      mean RMS parity within ±10%.
  A5. Positive & Negative Audio Controls (real discrimination checks):
      1. Wrong-SFX & reversed-register-order discrimination (NC1a/b live captured
         cross-checks + NC1c reversed `regs[::-1]` sequence control).
      2. Tempo-drift detection (NC2 synthetic 59.73 Hz vs 64.00 Hz -6.68% drift FAILS).
      3. PCM-duration detection (NC3 synthetic 54f old C loop vs ASM 25f FAILS).
      4. Mute-leak detection (NC4 RMS > 0.05 in muted window FAILS).
      5. Disposable-ROM wrong-SFX mutation (NC5 `audio_mut_wrong_attack_sfx`: mutating
         `SND_SFX_ATTACK` to `SND_SFX_STAT_UP` 0x63 FAILS live A3 Attack comparison).

Usage:
    python tools/verify_audio_parity.py
"""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from pyboy import PyBoy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402

SUITE_NAME = "audio_parity"
REPRO_CMD = "python tools/verify_audio_parity.py"


@dataclass
class AudioTrace:
    """Frame-by-frame Game Boy APU register & stereo PCM waveform timeline."""

    ch_masks: list[int]
    nr51: list[int]
    regs: list[tuple[int, ...]]  # (NR11,NR12,NR14&7, NR21,NR22,NR24&7, NR30&80,NR32&60, NR42,NR43)
    rms: list[float]
    zcr: list[float]

    @property
    def ch_union(self) -> int:
        u = 0
        for m in self.ch_masks:
            u |= m
        return u

    @property
    def active_frames(self) -> int:
        return sum(1 for m, r in zip(self.ch_masks, self.rms) if m != 0 or r > 0.25)

    @property
    def mean_rms(self) -> float:
        return float(np.mean(self.rms)) if self.rms else 0.0

    @property
    def max_rms(self) -> float:
        return float(np.max(self.rms)) if self.rms else 0.0

    def active_slice(self) -> "AudioTrace":
        """Slice from first active frame through last active frame (inclusive)."""
        idxs = [i for i, (m, r) in enumerate(zip(self.ch_masks, self.rms)) if m != 0 or r > 0.25]
        if not idxs:
            return AudioTrace([], [], [], [], [])
        a, b = idxs[0], idxs[-1] + 1
        return AudioTrace(
            self.ch_masks[a:b],
            self.nr51[a:b],
            self.regs[a:b],
            self.rms[a:b],
            self.zcr[a:b],
        )


def _open_audio_pb(rom_path: Path) -> PyBoy:
    return PyBoy(str(rom_path), window="null", sound_emulated=True, sound_volume=0, debug=False)


def _sample_frame(pb: PyBoy) -> tuple[int, int, tuple[int, ...], float, float]:
    ch = pb.memory[0xFF26] & 0x0F
    nr51 = pb.memory[0xFF25]
    regs = (
        pb.memory[0xFF11] & 0xC0,
        pb.memory[0xFF12],
        pb.memory[0xFF14] & 0x07,
        pb.memory[0xFF16] & 0xC0,
        pb.memory[0xFF17],
        pb.memory[0xFF19] & 0x07,
        pb.memory[0xFF1A] & 0x80,
        pb.memory[0xFF1C] & 0x60,
        pb.memory[0xFF21],
        pb.memory[0xFF22],
    )
    arr = np.array(pb.sound.ndarray, dtype=np.float32)
    if arr.size:
        rms = float(np.sqrt(np.mean(arr * arr)))
        mono = arr.mean(axis=1) if arr.ndim == 2 else arr
        mono_c = mono - float(np.mean(mono))
        if mono_c.size > 1 and float(np.max(np.abs(mono_c))) > 0.5:
            zcr = float(np.mean((mono_c[:-1] * mono_c[1:]) < 0.0))
        else:
            zcr = 0.0
    else:
        rms, zcr = 0.0, 0.0
    return ch, nr51, regs, rms, zcr


def capture_audio_trace(pb: PyBoy, frames: int) -> AudioTrace:
    ch_masks: list[int] = []
    nr51s: list[int] = []
    regs_list: list[tuple[int, ...]] = []
    rms_list: list[float] = []
    zcr_list: list[float] = []
    for _ in range(frames):
        pb.tick(1, False)
        ch, n51, rg, rms, zcr = _sample_frame(pb)
        ch_masks.append(ch)
        nr51s.append(n51)
        regs_list.append(rg)
        rms_list.append(rms)
        zcr_list.append(zcr)
    return AudioTrace(ch_masks, nr51s, regs_list, rms_list, zcr_list)


def _register_sound_trigger_hook(
    pb: PyBoy, is_asm: bool, c_play_addr: int, target_ids: set[int]
) -> list[tuple[int, int]]:
    hits: list[tuple[int, int]] = []

    def on_play(ctx: Any) -> None:
        sid = pb.register_file.A
        if sid in target_ids:
            hits.append((pb.frame_count, sid))

    if is_asm:
        pb.hook_register(0, 0x00D9, on_play, None)
    else:
        pb.hook_register(15, c_play_addr & 0xFFFF, on_play, None)
    return hits


def _deregister_sound_trigger_hook(pb: PyBoy, is_asm: bool, c_play_addr: int) -> None:
    if is_asm:
        pb.hook_deregister(0, 0x00D9)
    else:
        pb.hook_deregister(15, c_play_addr & 0xFFFF)


def _transition_frames(tr: AudioTrace) -> list[int]:
    """Frames where any APU envelope/pitch/noise register changes."""
    out: list[int] = []
    for i in range(1, len(tr.regs)):
        if tr.regs[i] != tr.regs[i - 1]:
            out.append(i)
    return out


def _best_envelope_corr(a: list[float], b: list[float], max_lag: int = 3) -> float:
    """Best Pearson correlation (or normalized L1 similarity if nearly flat) over [-max_lag, +max_lag]."""
    va = np.array(a, dtype=np.float64)
    vb = np.array(b, dtype=np.float64)
    if va.size == 0 or vb.size == 0:
        return 0.0
    best = -1.0
    for lag in range(-max_lag, max_lag + 1):
        if lag >= 0:
            xa, xb = va[lag:], vb[: max(0, va.size - lag)]
        else:
            xa, xb = va[: max(0, vb.size + lag)], vb[-lag:]
        n = min(xa.size, xb.size)
        if n < 3:
            continue
        xa, xb = xa[:n], xb[:n]
        sa, sb = float(np.std(xa)), float(np.std(xb))
        if sa < 1e-4 and sb < 1e-4:
            # Nearly constant envelope: use normalized amplitude match
            mx = max(float(np.mean(xa)), float(np.mean(xb)), 1e-6)
            sim = 1.0 - abs(float(np.mean(xa)) - float(np.mean(xb))) / mx
        elif sa < 1e-4 or sb < 1e-4:
            sim = 0.0
        else:
            sim = float(np.corrcoef(xa, xb)[0, 1])
        if sim > best:
            best = sim
    return best


def _best_l1_similarity(a: list[float], b: list[float], max_lag: int = 2) -> float:
    va = np.array(a, dtype=np.float64)
    vb = np.array(b, dtype=np.float64)
    if va.size == 0 or vb.size == 0:
        return 0.0
    best = 0.0
    for lag in range(-max_lag, max_lag + 1):
        if lag >= 0:
            xa, xb = va[lag:], vb[: max(0, va.size - lag)]
        else:
            xa, xb = va[: max(0, vb.size + lag)], vb[-lag:]
        n = min(xa.size, xb.size)
        if n < 2:
            continue
        xa, xb = xa[:n], xb[:n]
        denom = float(np.sum(np.maximum(xa, xb))) + 1e-6
        sim = 1.0 - float(np.sum(np.abs(xa - xb))) / denom
        if sim > best:
            best = sim
    return best


def _best_lag_and_corr(a: list[float], b: list[float], max_lag: int = 12) -> tuple[int, float]:
    va = np.array(a, dtype=np.float64)
    vb = np.array(b, dtype=np.float64)
    if va.size == 0 or vb.size == 0:
        return 0, 0.0
    best_lag, best_sim = 0, -1.0
    for lag in range(-max_lag, max_lag + 1):
        # lag > 0 means b is delayed (slower) relative to a: compare a[t] vs b[t + lag]
        if lag >= 0:
            xa, xb = va[: max(0, vb.size - lag)], vb[lag:]
        else:
            xa, xb = va[-lag:], vb[: max(0, va.size + lag)]
        n = min(xa.size, xb.size)
        if n < 8:
            continue
        xa, xb = xa[:n], xb[:n]
        sa, sb = float(np.std(xa)), float(np.std(xb))
        if sa < 1e-4 and sb < 1e-4:
            mx = max(float(np.mean(xa)), float(np.mean(xb)), 1e-6)
            sim = 1.0 - abs(float(np.mean(xa)) - float(np.mean(xb))) / mx
        elif sa < 1e-4 or sb < 1e-4:
            sim = 0.0
        else:
            sim = float(np.corrcoef(xa, xb)[0, 1])
        if sim > best_sim:
            best_sim = sim
            best_lag = lag
    return best_lag, best_sim


def compare_bgm_traces(
    asm_tr: AudioTrace,
    c_tr: AudioTrace,
    *,
    corr_min: float = 0.75,
    l1_min: float = 0.78,
    max_lag_drift: int = 2,
    max_nn_mae: float = 1.5,
    rms_ratio_bounds: tuple[float, float] = (0.80, 1.25),
    max_zcr_diff: float = 0.04,
) -> tuple[bool, dict[str, Any]]:
    """Compare onset-aligned BGM timelines across channels, 64 Hz tempo lock, and waveform features.

    Checks ALL of:
      1. Exact active channel mask union (`NR52 & 0x0F`).
      2. 64.000 Hz tempo parity via:
         - First-half vs second-half APU register transition median lag drift
           (`|med_h2 - med_h1| <= max_lag_drift`; a 59.73 Hz driver drifts ~5f over 180f).
         - Bidirectional nearest-neighbor APU register transition MAE (`<= max_nn_mae`)
           and transition count ratio in `[0.85, 1.18]`.
      3. Full-window fixed-lag (`|lag| <= 2`) stereo RMS envelope correlation (`>= corr_min`),
         L1 envelope similarity (`>= l1_min`), mean RMS ratio in `rms_ratio_bounds`,
         and mean ZCR difference `<= max_zcr_diff`.
    """
    ch_match = (asm_tr.ch_union & 0x0F) == (c_tr.ch_union & 0x0F)
    t_a = _transition_frames(asm_tr)
    t_c = _transition_frames(c_tr)

    if len(t_a) >= 4 and len(t_c) >= 4:
        # Bidirectional nearest-neighbor transition timing error (immune to 1-frame multi-ch merge!)
        nn_ac = [min(abs(tc - ta) for tc in t_c) for ta in t_a]
        nn_ca = [min(abs(ta - tc) for ta in t_a) for tc in t_c]
        nn_mae = 0.5 * (float(np.mean(nn_ac)) + float(np.mean(nn_ca)))
        rate_ratio = len(t_c) / len(t_a)
        # Signed transition timing drift between first half and second half (immune to periodic aliasing!)
        mid = min(len(asm_tr.rms), len(c_tr.rms)) // 2
        s_h1 = [min(t_c, key=lambda tc: abs(tc - ta)) - ta for ta in t_a if ta < mid]
        s_h2 = [min(t_c, key=lambda tc: abs(tc - ta)) - ta for ta in t_a if ta >= mid]
        med_h1 = float(np.median(s_h1)) if s_h1 else 0.0
        med_h2 = float(np.median(s_h2)) if s_h2 else 0.0
        lag_drift = abs(med_h2 - med_h1)
    else:
        nn_mae = 999.0
        rate_ratio = 0.0
        med_h1, med_h2, lag_drift = 0.0, 0.0, 999.0

    # Full-window fixed-lag envelope correlation & L1 similarity (tight ±2f lag catches tempo drift!)
    full_lag, env_corr = _best_lag_and_corr(asm_tr.rms, c_tr.rms, max_lag=2)
    l1_sim = _best_l1_similarity(asm_tr.rms, c_tr.rms, max_lag=2)
    zcr_a = float(np.mean(asm_tr.zcr)) if asm_tr.zcr else 0.0
    zcr_c = float(np.mean(c_tr.zcr)) if c_tr.zcr else 0.0
    zcr_diff = abs(zcr_c - zcr_a)

    tempo_ok = (
        nn_mae <= max_nn_mae
        and lag_drift <= max_lag_drift
        and 0.85 <= rate_ratio <= 1.18
    )

    rms_ratio = (c_tr.mean_rms / asm_tr.mean_rms) if asm_tr.mean_rms > 1e-4 else 0.0
    wave_ok = (
        env_corr >= corr_min
        and l1_sim >= l1_min
        and rms_ratio_bounds[0] <= rms_ratio <= rms_ratio_bounds[1]
        and zcr_diff <= max_zcr_diff
        and asm_tr.mean_rms > 1.0
        and c_tr.mean_rms > 1.0
    )

    ok = ch_match and tempo_ok and wave_ok
    metrics = {
        "asm_ch": hex(asm_tr.ch_union),
        "c_ch": hex(c_tr.ch_union),
        "trans_a": len(t_a),
        "trans_c": len(t_c),
        "nn_mae_f": round(nn_mae, 2),
        "med_h1": round(med_h1, 2),
        "med_h2": round(med_h2, 2),
        "lag_drift": round(lag_drift, 2),
        "env_corr": round(env_corr, 3),
        "l1_sim": round(l1_sim, 3),
        "rms_a": round(asm_tr.mean_rms, 2),
        "rms_c": round(c_tr.mean_rms, 2),
        "rms_ratio": round(rms_ratio, 3),
        "zcr_a": round(zcr_a, 3),
        "zcr_c": round(zcr_c, 3),
    }
    return ok, metrics


def _ordered_reg_seq_match(
    regs_a: list[tuple[int, ...]],
    regs_c: list[tuple[int, ...]],
    active_idxs: tuple[int, ...],
    max_lag: int = 2,
) -> float:
    """Time-ordered frame-aligned register sequence match over active APU channel fields.

    Searches a single global onset lag in [-max_lag, +max_lag] and permits ±1 frame
    local VBlank/64Hz beat quantization while strictly preserving temporal order
    (reversing or permuting a register timeline collapses this score).
    """
    na, nc = len(regs_a), len(regs_c)
    if na == 0 or nc == 0 or not active_idxs:
        return 0.0
    seq_a = [tuple(r[k] for k in active_idxs) for r in regs_a]
    seq_c = [tuple(r[k] for k in active_idxs) for r in regs_c]
    best = 0.0
    for lag in range(-max_lag, max_lag + 1):
        hits = 0
        total = max(na, nc)
        for i in range(na):
            j_center = i + lag
            lo = max(0, j_center - 1)
            hi = min(nc - 1, j_center + 1)
            if lo <= hi and any(seq_c[j] == seq_a[i] for j in range(lo, hi + 1)):
                hits += 1
        score = hits / total
        if score > best:
            best = score
    return best


def compare_sfx_traces(asm_tr: AudioTrace, c_tr: AudioTrace) -> tuple[bool, dict[str, Any]]:
    """Compare isolated BGM-muted SFX timelines across channel mask, duration,
    time-ordered register event sequence, RMS envelope, and ZCR spectral feature.
    """
    sa = asm_tr.active_slice()
    sc = c_tr.active_slice()

    ch_match = sa.ch_union != 0 and sa.ch_union == sc.ch_union
    dur_a, dur_c = len(sa.rms), len(sc.rms)
    dur_tol = max(2, int(round(0.18 * max(dur_a, 1))))
    dur_ok = dur_a > 0 and dur_c > 0 and abs(dur_c - dur_a) <= dur_tol

    # Time-ordered frame-aligned register sequence match (order-sensitive, ±1f beat tolerance)
    active_idxs: list[int] = []
    u_all = sa.ch_union | sc.ch_union
    for bit, idxs in ((0x01, (0, 1)), (0x02, (3, 4)), (0x04, (7,)), (0x08, (8, 9))):
        if u_all & bit:
            active_idxs.extend(idxs)
    reg_seq = _ordered_reg_seq_match(sa.regs, sc.regs, tuple(active_idxs), max_lag=2)
    reg_ok = reg_seq >= 0.75

    # Waveform envelope & ZCR similarity
    corr = _best_envelope_corr(sa.rms, sc.rms, max_lag=2)
    l1 = _best_l1_similarity(sa.rms, sc.rms, max_lag=2)
    rms_ratio = (sc.mean_rms / sa.mean_rms) if sa.mean_rms > 1e-4 else 0.0
    zcr_a = float(np.mean(sa.zcr)) if sa.zcr else 0.0
    zcr_c = float(np.mean(sc.zcr)) if sc.zcr else 0.0
    zcr_diff = abs(zcr_c - zcr_a)

    wave_ok = (
        (corr >= 0.65 or l1 >= 0.72)
        and 0.65 <= rms_ratio <= 1.50
        and zcr_diff <= 0.08
    )

    ok = ch_match and dur_ok and reg_ok and wave_ok
    metrics = {
        "ch_a": hex(sa.ch_union),
        "ch_c": hex(sc.ch_union),
        "dur_a": dur_a,
        "dur_c": dur_c,
        "reg_seq": round(reg_seq, 3),
        "corr": round(corr, 3),
        "l1": round(l1, 3),
        "rms_a": round(sa.mean_rms, 2),
        "rms_c": round(sc.mean_rms, 2),
        "zcr_a": round(zcr_a, 3),
        "zcr_c": round(zcr_c, 3),
    }
    return ok, metrics


def compare_pcm_metrics(asm_pcm: dict[str, Any], c_pcm: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    dur_a = int(asm_pcm["pcm_frames"])
    dur_c = int(c_pcm["pcm_frames"])
    dur_ok = 24 <= dur_a <= 26 and 24 <= dur_c <= 26 and abs(dur_a - dur_c) <= 1
    nr32_ok = asm_pcm["nr32_values"] == c_pcm["nr32_values"] and len(asm_pcm["nr32_values"]) >= 2
    arms = asm_pcm["rms_series"]
    crms = c_pcm["rms_series"]
    n = min(len(arms), len(crms))
    corr = float(np.corrcoef(arms[:n], crms[:n])[0, 1]) if n >= 5 else 0.0
    mean_a = float(np.mean(arms)) if arms else 0.0
    mean_c = float(np.mean(crms)) if crms else 0.0
    rms_ratio = (mean_c / mean_a) if mean_a > 1e-4 else 0.0
    wave_ok = corr >= 0.90 and 0.90 <= rms_ratio <= 1.10 and mean_a > 5.0 and mean_c > 5.0
    ok = dur_ok and nr32_ok and wave_ok
    return ok, {
        "dur_a": dur_a,
        "dur_c": dur_c,
        "nr32_a": asm_pcm["nr32_values"],
        "nr32_c": c_pcm["nr32_values"],
        "corr": round(corr, 4),
        "mean_rms_a": round(mean_a, 2),
        "mean_rms_c": round(mean_c, 2),
        "rms_ratio": round(rms_ratio, 4),
    }


def check_muted_silence(tr: AudioTrace) -> bool:
    return tr.ch_union == 0 and tr.max_rms <= 0.05


# ---------------------------------------------------------------------------
# Helpers to prepare live ASM / GB_C states and capture onset-aligned traces
# ---------------------------------------------------------------------------
def _save_dungeon_state(
    rom_path: Path,
    layout: th.GameModelLayout | None,
    is_asm: bool,
    quest_type: int,
    floor: int,
    seed: int,
    quest_level: int = 1,
) -> bytes:
    with th.RomSession(rom_path, f"prep_{'asm' if is_asm else 'c'}_q{quest_type}_l{quest_level}") as sess:
        if is_asm:
            s32.enter_asm_dungeon(sess, quest_type, floor, seed, quest_level)
            th.wait_asm_ready(sess, (1,), 180, label="audio_prep_asm")
        else:
            assert layout is not None
            s32.enter_c_dungeon(sess, layout, quest_type, floor, seed, quest_level)
        buf = io.BytesIO()
        sess.pb.save_state(buf)
        return buf.getvalue()


def _tap_pb(pb: PyBoy, btn: str, hold: int = 6, wait: int = 18) -> None:
    pb.button_press(btn)
    pb.tick(hold, False)
    pb.button_release(btn)
    pb.tick(wait, False)


def _mute_bgm_via_pause(pb: PyBoy) -> None:
    _tap_pb(pb, "start", 6, 22)
    _tap_pb(pb, "down", 6, 12)
    _tap_pb(pb, "down", 6, 12)
    _tap_pb(pb, "a", 6, 22)
    _tap_pb(pb, "b", 6, 22)


def _capture_bgm_from_boot(
    rom_path: Path,
    layout: th.GameModelLayout | None,
    is_asm: bool,
    c_play_addr: int,
    target_id: int,
    to_guild: bool,
    frames: int = 180,
) -> AudioTrace:
    pb = _open_audio_pb(rom_path)
    try:
        hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {target_id})
        if to_guild:
            def _tap_until_hit(btn: str, hold: int, wait: int) -> bool:
                pb.button_press(btn)
                released = False
                for k in range(hold + wait):
                    if k == hold:
                        pb.button_release(btn)
                        released = True
                    pb.tick(1, False)
                    if hits:
                        if not released:
                            pb.button_release(btn)
                        return True
                if not released:
                    pb.button_release(btn)
                return False

            if is_asm:
                for _ in range(90):
                    pb.tick(1, False)
                    if hits:
                        break
                if not hits:
                    _tap_until_hit("start", 6, 90)
                if not hits:
                    _tap_until_hit("start", 6, 30)
            else:
                assert layout is not None
                for _ in range(20):
                    pb.tick(1, False)
                    if hits:
                        break
                for _ in range(8):
                    if hits:
                        break
                    if _tap_until_hit("start", 6, 25):
                        break
        for _ in range(1600):
            if hits:
                break
            pb.tick(1, False)
        if not hits:
            raise RuntimeError(f"Did not observe BGM 0x{target_id:02X} on {rom_path.name}")
        _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
        return capture_audio_trace(pb, frames)
    finally:
        pb.stop(save=False)


def _capture_dungeon_bgm_from_entry(
    rom_path: Path,
    layout: th.GameModelLayout | None,
    is_asm: bool,
    c_play_addr: int,
    quest_type: int,
    floor: int,
    seed: int,
    quest_level: int,
    target_id: int,
    frames: int = 180,
) -> AudioTrace:
    """Capture BGM from exact onset upon entering a dungeon floor (Q1-Q4 or Dark Floor)."""
    with th.RomSession(rom_path, f"bgm_pre_{quest_type}") as sess:
        if is_asm:
            th.boot_asm_to_guild(sess)
            sess.tap("a", 6, 40)
            sess.replay(s32.QUEST_MAP_STEPS[quest_type])
            sess.replay([
                ("a", 6, 25),
                ("a", 6, 35),
                ("a", 6, 45),
                ("a", 6, 45),
                ("wait", 260),
            ])
            # Advance to exact ASM floor-gen pre-hook (matching verify_c_step3_2.enter_asm_dungeon)
            sess.tap("a", 6, 1)
            sess.tick(196)
            if quest_level != 1:
                sess.write_u8(0xC102, quest_level)
            bcd_floor = ((floor // 10) << 4) | (floor % 10)
            sess.write_u8(0xC104, bcd_floor)
            sess.write_bytes(0xC190, bytes(32))
            th.seed_asm_rng(sess, seed, reason="audio_bgm_seed")
        else:
            assert layout is not None
            th.boot_c_to_guild(sess, layout)
            sess.tap("a", 6, 25)
            sess.replay(s32.QUEST_MAP_STEPS[quest_type])
            sess.replay([
                ("a", 6, 20),
                ("a", 6, 25),
                ("a", 6, 25),
                ("a", 6, 25),
                ("wait", 240),
            ])
            if quest_level != 1:
                sess.write_u8(layout.addr("quest.quest_level"), quest_level)
            sess.write_u8(layout.addr("current_floor"), floor)
            sess.write_bytes(layout.addr("dungeon.item_pool"), bytes(32))
            th.seed_c_rng(sess, layout, seed, reason="audio_bgm_seed")
        buf = io.BytesIO()
        sess.pb.save_state(buf)
        st = buf.getvalue()

    pb = _open_audio_pb(rom_path)
    try:
        pb.load_state(io.BytesIO(st))
        hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {target_id})
        if is_asm:
            for _ in range(400):
                pb.tick(1, False)
                if hits:
                    break
        else:
            pb.button_press("a")
            for f in range(400):
                if f == 6:
                    pb.button_release("a")
                pb.tick(1, False)
                if hits:
                    break
        if not hits:
            raise RuntimeError(f"Did not observe dungeon BGM 0x{target_id:02X} on {rom_path.name}")
        _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
        return capture_audio_trace(pb, frames)
    finally:
        pb.stop(save=False)


def _capture_on_hook(
    rom_path: Path,
    state_bytes: bytes,
    is_asm: bool,
    c_play_addr: int,
    target_ids: set[int],
    setup_fn: Any,
    trigger_btn: str,
    capture_frames: int,
    max_wait: int = 300,
) -> tuple[AudioTrace, int]:
    """Load state, run `setup_fn(pb)`, press `trigger_btn`, wait for hook hit in `target_ids`,
    and capture `capture_frames` starting right on the triggering frame.
    """
    pb = _open_audio_pb(rom_path)
    try:
        pb.load_state(io.BytesIO(state_bytes))
        setup_fn(pb)
        hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, target_ids)
        pb.button_press(trigger_btn)
        released = False
        for f in range(max_wait):
            if f == 5:
                pb.button_release(trigger_btn)
                released = True
            pb.tick(1, False)
            if hits:
                break
        if not released:
            pb.button_release(trigger_btn)
        if not hits:
            raise RuntimeError(
                f"Did not observe sound ID in {[hex(x) for x in sorted(target_ids)]} on {rom_path.name}"
            )
        triggered_id = hits[0][1]
        _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
        tr = capture_audio_trace(pb, capture_frames)
        return tr, triggered_id
    finally:
        pb.stop(save=False)


def _measure_pcm_exact(
    rom_path: Path,
    state_bytes: bytes,
    layout: th.GameModelLayout | None,
    is_asm: bool,
) -> dict[str, Any]:
    pb = _open_audio_pb(rom_path)
    try:
        pb.load_state(io.BytesIO(state_bytes))
        _mute_bgm_via_pause(pb)

        in_pcm = [False]
        exited = [False]

        def on_enter(ctx: Any) -> None:
            in_pcm[0] = True

        def on_exit(ctx: Any) -> None:
            in_pcm[0] = False
            exited[0] = True

        if is_asm:
            for i in range(36 * 16):
                pb.memory[0xC5C0 + i] = 0
            pr, pc = pb.memory[0xC503], pb.memory[0xC504]
            tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
            pb.memory[0xC103] = 2
            pb.memory[0xC16A] = 3
            pb.memory[tbase + pr * 32 + pc] = 0x11
            pb.hook_register(2, 0x796A, on_enter, None)
            pb.hook_register(2, 0x798B, on_exit, None)
            scan = 650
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
            c_rom = rom_path.read_bytes()
            asm_rom = th.ASM_ROM_PATH.read_bytes()
            loop = asm_rom[2 * 0x4000 + (0x795F - 0x4000) : 2 * 0x4000 + (0x798C - 0x4000)]
            idx = c_rom.find(loop)
            if idx < 0:
                raise RuntimeError("Verbatim SM83 PCM loop not found in C ROM!")
            pb.hook_register(0, idx + 0x0B, on_enter, None)
            pb.hook_register(0, idx + 0x2C, on_exit, None)
            scan = 90

        pb.button_press("a")
        rms_series: list[float] = []
        nr32_seen: set[int] = set()
        post_dc_hum = 0
        for f in range(scan):
            if f == 4:
                pb.button_release("a")
            pb.tick(1, False)
            arr = np.array(pb.sound.ndarray, dtype=np.float32)
            rms = float(np.sqrt(np.mean(arr * arr))) if arr.size else 0.0
            if in_pcm[0]:
                rms_series.append(rms)
                nr32_seen.add(pb.memory[0xFF1C])
            elif exited[0]:
                if (pb.memory[0xFF26] & 0x0F) == 0x04 and (pb.memory[0xFF1C] & 0x60) != 0:
                    post_dc_hum += 1
        return {
            "pcm_frames": len(rms_series),
            "nr32_values": sorted(hex(v) for v in nr32_seen),
            "rms_series": rms_series,
            "mean_rms": round(float(np.mean(rms_series)) if rms_series else 0.0, 2),
            "post_dc_hum_frames": post_dc_hum,
        }
    finally:
        pb.stop(save=False)


def _clear_monsters(pb: PyBoy, layout: th.GameModelLayout | None, is_asm: bool) -> None:
    if is_asm:
        for i in range(36 * 16):
            pb.memory[0xC5C0 + i] = 0
        occ1 = pb.memory[0x2059 + 2] | (pb.memory[0x2059 + 3] << 8)
        for r in range(8):
            for c in range(10):
                if pb.memory[occ1 + r * 32 + c] >= 2:
                    pb.memory[occ1 + r * 32 + c] = 0
    else:
        assert layout is not None
        for i in range(36 * layout.monster_stride):
            pb.memory[layout.monster_field_addr(0, "class_id") + i] = 0


def _build_mutated_attack_rom(work_dir: Path) -> tuple[Path, int]:
    """Mutate `SND_SFX_ATTACK` from 0x2Eu to `SND_SFX_STAT_UP` (0x63u) in a disposable C ROM."""
    c_src_orig = th.REPO_ROOT / "c_src"
    shutil.copytree(
        c_src_orig,
        work_dir / "c_src",
        ignore=shutil.ignore_patterns("build", "build_det", "*.gb", "*.ihx", "*.map", "*.noi", "*.sym", "*.cdb", "*.ram"),
    )
    orig_build = c_src_orig / "build"
    mut_build = work_dir / "c_src" / "build"
    mut_build.mkdir(parents=True, exist_ok=True)
    for obj in orig_build.glob("*.o"):
        shutil.copy2(obj, mut_build / obj.name)

    hdr_path = work_dir / "c_src" / "sound_gb.h"
    src = hdr_path.read_text(encoding="utf-8")
    target = "#define SND_SFX_ATTACK           0x2Eu"
    replacement = "#define SND_SFX_ATTACK           0x63u"
    if src.count(target) != 1:
        raise RuntimeError(f"Expected 1 occurrence of SND_SFX_ATTACK in sound_gb.h, found {src.count(target)}")
    hdr_path.write_text(src.replace(target, replacement, 1), encoding="utf-8", newline="\n")

    comp = subprocess.run(
        ["lcc", "-Wf-bo15", "-c", "-o", str(mut_build / "sound_gb.o"), "sound_gb.c"],
        cwd=str(work_dir / "c_src"),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if comp.returncode != 0:
        raise RuntimeError(f"Mutated sound_gb.c compile failed:\n{comp.stdout}")

    obj_order = [
        "main.o", "core.o", "gfx_loader.o", "gfx_screens.o", "menu_logic.o", "menu_view.o",
        "dungeon_engine.o", "combat_monsters.o", "items_sram.o", "player_world.o",
        "game_turn.o", "cn_data.o", "cn_core.o", "sram_io.o", "dungeon_view.o",
        "dungeon_overlay.o", "anim_gb.o", "anim_items_gb.o", "anim_trans_gb.o", "sound_gb.o", "model_layout.o",
        "assets_bank1.o", "assets_bank2.o", "assets_bank3.o", "assets_bank4.o",
        "assets_bank5.o", "assets_bank6.o", "assets_bank7.o",
    ]
    out_rom = work_dir / "c_src" / "cave_noire_c.gb"
    lnk = subprocess.run(
        [
            "lcc", "-Wm-yt0x1B", "-Wm-yo32", "-Wm-ya1", "-Wm-ynCAVENOIRE_C", "-Wl-j",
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
    mut_syms = th.load_noi_symbols(work_dir / "c_src" / "cave_noire_c.noi")
    return out_rom, mut_syms["_sound_driver_play"]


# ---------------------------------------------------------------------------
# Main Suite Scenarios A1 - A5
# ---------------------------------------------------------------------------
def main() -> int:
    rec = th.CheckRecorder(SUITE_NAME)
    layout = th.GameModelLayout.load()
    syms = th.load_noi_symbols()
    c_play_addr = syms["_sound_driver_play"]
    c_fade_addr = syms["_g_snd_fade_rate"]
    c_isr_addr = syms["_gb_sound_timer_isr"]

    # Shared prepared F1 Monster dungeon states (seed 0x0105) reused across A1/A2/A3/A4/A5
    asm_f1_st = _save_dungeon_state(th.ASM_ROM_PATH, None, True, 1, 1, 0x0105, 1)
    c_f1_st = _save_dungeon_state(th.C_ROM_PATH, layout, False, 1, 1, 0x0105, 1)

    saved_traces: dict[str, AudioTrace] = {}

    # -----------------------------------------------------------------------
    # A1. BGM Tempo (64 Hz), Channel/Register Timeline & Waveform Parity
    # -----------------------------------------------------------------------
    print("\n=== A1: BGM Tempo (64 Hz), Channel/Register Timeline & Waveform Parity ===")
    with rec.scenario("a1_bgm_tempo_timeline_waveform", mandatory=True, min_assertions=10):
        # 1. Title BGM (0x19)
        a_title = _capture_bgm_from_boot(th.ASM_ROM_PATH, None, True, c_play_addr, 0x19, False, 180)
        c_title = _capture_bgm_from_boot(th.C_ROM_PATH, layout, False, c_play_addr, 0x19, False, 180)
        ok, m = compare_bgm_traces(a_title, c_title)
        saved_traces["asm_title"] = a_title
        rec.equiv("A1 Title BGM (0x19): 64Hz tempo, channels & waveform match ASM", ok, True, str(m))

        # 2. Guild BGM (0x0F)
        a_guild = _capture_bgm_from_boot(th.ASM_ROM_PATH, None, True, c_play_addr, 0x0F, True, 180)
        c_guild = _capture_bgm_from_boot(th.C_ROM_PATH, layout, False, c_play_addr, 0x0F, True, 180)
        ok, m = compare_bgm_traces(a_guild, c_guild)
        rec.equiv("A1 Guild BGM (0x0F): 64Hz tempo, channels & waveform match ASM", ok, True, str(m))

        # 3-6. Dungeon Themes 0..3 (0x14, 0x1B, 0x1A, 0x16)
        for qtype, bgm_id, tname in (
            (1, 0x14, "Theme 0 Monster"),
            (2, 0x1B, "Theme 1 Gold"),
            (3, 0x1A, "Theme 2 Orb"),
            (4, 0x16, "Theme 3 Fairy"),
        ):
            a_tr = _capture_dungeon_bgm_from_entry(th.ASM_ROM_PATH, None, True, c_play_addr, qtype, 1, 0x0105, 1, bgm_id, 180)
            c_tr = _capture_dungeon_bgm_from_entry(th.C_ROM_PATH, layout, False, c_play_addr, qtype, 1, 0x0105, 1, bgm_id, 180)
            ok, m = compare_bgm_traces(a_tr, c_tr)
            if qtype == 1:
                saved_traces["asm_dung0"] = a_tr
            rec.equiv(f"A1 Dungeon {tname} (0x{bgm_id:02X}): 64Hz tempo, channels & waveform match ASM", ok, True, str(m))

        # 7. Dark Floor BGM (0x10) — Q1 L1 F4 seed 0x07BA (200f so ch6 perc at f~180 is inside window)
        a_dark = _capture_dungeon_bgm_from_entry(th.ASM_ROM_PATH, None, True, c_play_addr, 1, 4, 0x07BA, 1, 0x10, 200)
        c_dark = _capture_dungeon_bgm_from_entry(th.C_ROM_PATH, layout, False, c_play_addr, 1, 4, 0x07BA, 1, 0x10, 200)
        ok, m = compare_bgm_traces(a_dark, c_dark)
        rec.equiv("A1 Dark Floor BGM (0x10): 64Hz tempo, channels & waveform match ASM", ok, True, str(m))

        # 8. Exit Door Escape BGM (0x12) — kill final monster (progress 2 -> 3)
        def _setup_final_kill_asm(pb: PyBoy) -> None:
            pb.memory[0xC16A] = 2
            for slot in range(36):
                base = 0xC5C0 + slot * 16
                if pb.memory[base] != 0 and pb.memory[base + 1] == 1:
                    pb.memory[base + 6] = 1
            _tap_pb(pb, "up", 6, 25)
            _tap_pb(pb, "up", 6, 25)

        def _setup_final_kill_c(pb: PyBoy) -> None:
            pb.memory[layout.addr("dungeon.quest_progress")] = 2
            for slot in range(36):
                cid = pb.memory[layout.monster_field_addr(slot, "class_id")]
                rm = pb.memory[layout.monster_field_addr(slot, "room_id")]
                if cid != 0 and rm == 1:
                    pb.memory[layout.monster_field_addr(slot, "hp")] = 1
            _tap_pb(pb, "up", 6, 20)
            _tap_pb(pb, "up", 6, 20)

        a_exit, _ = _capture_on_hook(th.ASM_ROM_PATH, asm_f1_st, True, c_play_addr, {0x12}, _setup_final_kill_asm, "a", 180, max_wait=360)
        c_exit, _ = _capture_on_hook(th.C_ROM_PATH, c_f1_st, False, c_play_addr, {0x12}, _setup_final_kill_c, "a", 180, max_wait=240)
        ok, m = compare_bgm_traces(a_exit, c_exit)
        rec.equiv("A1 Exit Door Escape BGM (0x12): 64Hz tempo, channels & waveform match ASM", ok, True, str(m))

        # 9. Game Over BGM (0x25) — step onto Lava tile ($19)
        def _setup_lava_asm(pb: PyBoy) -> None:
            _clear_monsters(pb, None, True)
            pr, pc = pb.memory[0xC503], pb.memory[0xC504]
            tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
            pb.memory[tbase + (pr - 1) * 32 + pc] = 0x19

        def _setup_lava_c(pb: PyBoy) -> None:
            _clear_monsters(pb, layout, False)
            pr = pb.memory[layout.addr("dungeon.player_row")]
            pc = pb.memory[layout.addr("dungeon.player_col")]
            croom0 = layout.room_field_addr(0, "tiles")
            pb.memory[croom0 + (pr - 1) * 10 + pc] = 0x19

        a_go, _ = _capture_on_hook(th.ASM_ROM_PATH, asm_f1_st, True, c_play_addr, {0x25}, _setup_lava_asm, "up", 180, max_wait=400)
        c_go, _ = _capture_on_hook(th.C_ROM_PATH, c_f1_st, False, c_play_addr, {0x25}, _setup_lava_c, "up", 180, max_wait=300)
        ok, m = compare_bgm_traces(a_go, c_go)
        rec.equiv("A1 Game Over BGM (0x25): 64Hz tempo, channels & waveform match ASM", ok, True, str(m))

        # 10. Quest Clear BGM (0x26) — after Exit Door ($11) & Bank 2 PCM finish
        def _setup_qc_asm(pb: PyBoy) -> None:
            _clear_monsters(pb, None, True)
            pr, pc = pb.memory[0xC503], pb.memory[0xC504]
            tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
            pb.memory[0xC103] = 2
            pb.memory[0xC16A] = 3
            pb.memory[tbase + pr * 32 + pc] = 0x11

        def _setup_qc_c(pb: PyBoy) -> None:
            _clear_monsters(pb, layout, False)
            pr = pb.memory[layout.addr("dungeon.player_row")]
            pc = pb.memory[layout.addr("dungeon.player_col")]
            croom0 = layout.room_field_addr(0, "tiles")
            pb.memory[layout.addr("dungeon.quest_complete")] = 1
            pb.memory[layout.addr("dungeon.quest_progress")] = 3
            pb.memory[croom0 + pr * 10 + pc] = 0x11

        a_qc, _ = _capture_on_hook(th.ASM_ROM_PATH, asm_f1_st, True, c_play_addr, {0x26}, _setup_qc_asm, "a", 180, max_wait=450)
        c_qc, _ = _capture_on_hook(th.C_ROM_PATH, c_f1_st, False, c_play_addr, {0x26}, _setup_qc_c, "a", 180, max_wait=150)
        ok, m = compare_bgm_traces(a_qc, c_qc)
        rec.equiv("A1 Quest Clear BGM (0x26): 64Hz tempo, channels & waveform match ASM", ok, True, str(m))

    # -----------------------------------------------------------------------
    # A2. Mute/Unmute (0x2C / $6600), 5-Step BGM Fade-Out, Masking & LCD-Off
    # -----------------------------------------------------------------------
    print("\n=== A2: Mute/Unmute (0x2C/$6600), 5-Step Fade-Out, CH1 Restore & LCD-Off Continuity ===")
    with rec.scenario("a2_mute_unmute_fade_masking", mandatory=True, min_assertions=6):
        # 2a. Pause Opt 2 Mute (0x2C) silence, Unmute ($6600 -> 0x15), & Muted Attack SFX (0x2E)
        def _run_mute_unmute(rom_path: Path, st: bytes, is_asm: bool) -> tuple[AudioTrace, AudioTrace, AudioTrace]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st))
                # Step 1: Mute BGM via Pause Opt 2 (0x2C) & verify total silence
                _mute_bgm_via_pause(pb)
                muted_tr = capture_audio_trace(pb, 45)
                # Step 2: Unmute via Pause Opt 2 ($6600 -> 0x15) while cleanly in EXPLORE
                _tap_pb(pb, "start", 6, 22)
                _tap_pb(pb, "down", 6, 12)
                _tap_pb(pb, "down", 6, 12)
                hits2 = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x15})
                pb.button_press("a")
                rel2 = False
                for f in range(40):
                    if f == 5:
                        pb.button_release("a")
                        rel2 = True
                    pb.tick(1, False)
                    if hits2:
                        break
                if not rel2:
                    pb.button_release("a")
                if not hits2:
                    raise RuntimeError(f"Unmute did not trigger 0x15 on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                unmute_tr = capture_audio_trace(pb, 180)
                # Step 3: Mute again (still inside Pause Menu at Opt 2!), exit Pause, attack Tarantula (0x2E)
                _tap_pb(pb, "a", 6, 22)
                _tap_pb(pb, "b", 6, 22)
                _tap_pb(pb, "up", 6, 25)
                _tap_pb(pb, "up", 6, 25)
                hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x2E})
                pb.button_press("a")
                rel1 = False
                for f in range(40):
                    if f == 5:
                        pb.button_release("a")
                        rel1 = True
                    pb.tick(1, False)
                    if hits:
                        break
                if not rel1:
                    pb.button_release("a")
                if not hits:
                    raise RuntimeError(f"Muted Attack 0x2E did not fire on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                atk_muted_tr = capture_audio_trace(pb, 30)
                return muted_tr, atk_muted_tr, unmute_tr
            finally:
                pb.stop(save=False)

        a_muted, a_atk_m, a_unmute = _run_mute_unmute(th.ASM_ROM_PATH, asm_f1_st, True)
        c_muted, c_atk_m, c_unmute = _run_mute_unmute(th.C_ROM_PATH, c_f1_st, False)
        rec.equiv(
            "A2 Pause Opt 2 Mute (0x2C): both ASM & GB_C achieve 0.00 RMS silence",
            (check_muted_silence(a_muted), check_muted_silence(c_muted)),
            (True, True),
            f"ASM=(ch=0x{a_muted.ch_union:X},max={a_muted.max_rms:.2f}) C=(ch=0x{c_muted.ch_union:X},max={c_muted.max_rms:.2f})",
        )
        ok_am, m_am = compare_sfx_traces(a_atk_m, c_atk_m)
        rec.equiv(
            "A2 Muted Attack SFX (0x2E) plays cleanly on CH4 while BGM muted (0x2C keeps SFX alive)",
            ok_am,
            True,
            str(m_am),
        )
        ok_un, m_un = compare_bgm_traces(a_unmute, c_unmute)
        rec.equiv(
            "A2 Pause Opt 2 Unmute ($6600 -> 0x15): resume loop matches ASM in tempo & waveform",
            ok_un,
            True,
            str(m_un),
        )

        # 2b. SFX-over-BGM Masking & Clean CH1 Restore (CH1 Blocked 0x4B over Dungeon BGM 0x14)
        # Verifies CH2/CH3 stay alive during SFX, NR10 returns to 0x00 (g_shadow_nr[0] fix),
        # and CH1 resumes active multi-pitch BGM notes after SFX ends.
        def _run_sfx_over_bgm(rom_path: Path, st: bytes, is_asm: bool) -> dict[str, Any]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st))
                _clear_monsters(pb, layout, is_asm)
                pre = capture_audio_trace(pb, 45)
                hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x4B})
                for _ in range(8):
                    pb.button_press("down")
                    reld = False
                    for f in range(18):
                        if f == 5:
                            pb.button_release("down")
                            reld = True
                        pb.tick(1, False)
                        if hits:
                            break
                    if not reld:
                        pb.button_release("down")
                    if hits:
                        break
                if not hits:
                    raise RuntimeError(f"Blocked 0x4B did not fire over BGM on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                during = capture_audio_trace(pb, 12)
                pb.tick(25, False)
                after_nr10_set: set[int] = set()
                after_ch1_envs: set[tuple[int, int]] = set()
                after_ch1_active = 0
                after_ch_union = 0
                after_rms: list[float] = []
                for _ in range(150):
                    pb.tick(1, False)
                    ch, _, rg, rms, _ = _sample_frame(pb)
                    after_ch_union |= ch
                    after_rms.append(rms)
                    after_nr10_set.add(pb.memory[0xFF10] & 0x7F)
                    if (ch & 0x01) != 0 and (rg[1] & 0xF0) != 0:
                        after_ch1_active += 1
                        after_ch1_envs.add((rg[0], rg[1]))
                return {
                    "pre_ch": pre.ch_union,
                    "during_bgm_ch23": during.ch_union & 0x06,
                    "after_ch": after_ch_union,
                    "after_nr10": sorted(hex(v) for v in after_nr10_set),
                    "after_ch1_active": after_ch1_active,
                    "after_ch1_envs": len(after_ch1_envs),
                    "after_rms": round(float(np.mean(after_rms)), 2),
                }
            finally:
                pb.stop(save=False)

        a_mask = _run_sfx_over_bgm(th.ASM_ROM_PATH, asm_f1_st, True)
        c_mask = _run_sfx_over_bgm(th.C_ROM_PATH, c_f1_st, False)
        rec.equiv(
            "A2 SFX-over-BGM Masking & CH1 Restore (0x4B over 0x14): CH2/CH3 stay alive, NR10 clears & matches ASM, CH1 BGM resumes",
            (
                a_mask["during_bgm_ch23"] == 0x06 and c_mask["during_bgm_ch23"] == 0x06,
                (a_mask["after_ch"] & 0x07) == 0x07 and (c_mask["after_ch"] & 0x07) == 0x07,
                "0x0" in a_mask["after_nr10"] and a_mask["after_nr10"] == c_mask["after_nr10"],
                a_mask["after_ch1_active"] >= 60 and c_mask["after_ch1_active"] >= 60,
                a_mask["after_ch1_envs"] >= 2 and c_mask["after_ch1_envs"] >= 2,
                a_mask["after_rms"] > 5.0 and c_mask["after_rms"] > 5.0,
            ),
            (True, True, True, True, True, True),
            f"ASM={a_mask} | C={c_mask}",
        )

        # 2c. 5-Step BGM Fade-Out ($C03D=12 on ASM, _g_snd_fade_rate=12 on C; driver-level on Guild 0x0F)
        # Verifies ALL progressive stages: pre CH4 perc active -> Step 1 stops CH4 perc while
        # pulse/wave continue -> progressive mid-fade RMS attenuation (<0.85x pre) -> Step 5 silence.
        def _run_fade_out(rom_path: Path, is_asm: bool) -> dict[str, Any]:
            with th.RomSession(rom_path, f"fade_g_{'asm' if is_asm else 'c'}") as sess:
                if is_asm:
                    th.boot_asm_to_guild(sess)
                else:
                    th.boot_c_to_guild(sess, layout)
                sess.tick(60)
                buf = io.BytesIO()
                sess.pb.save_state(buf)
                st = buf.getvalue()
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st))
                pre = capture_audio_trace(pb, 45)
                if is_asm:
                    pb.memory[0xC03D] = 12
                else:
                    pb.memory[c_fade_addr] = 12
                tr = capture_audio_trace(pb, 100)
                sil_f = -1
                for i in range(len(tr.rms)):
                    if all(r <= 0.05 for r in tr.rms[i:]):
                        sil_f = i
                        break
                ch4_pre = (pre.ch_union & 0x08) != 0
                ch4_after_s1 = any((m & 0x08) != 0 for m in tr.ch_masks[22:55])
                pw_after_s1 = any((m & 0x07) != 0 for m in tr.ch_masks[22:45])
                mid_rms = float(np.mean(tr.rms[30:50]))
                tail_max = max(tr.rms[65:])
                return {
                    "pre_rms": round(pre.mean_rms, 2),
                    "ch4_pre": ch4_pre,
                    "ch4_after_s1": ch4_after_s1,
                    "pw_after_s1": pw_after_s1,
                    "mid_rms": round(mid_rms, 2),
                    "mid_ratio": round(mid_rms / max(pre.mean_rms, 1e-4), 3),
                    "sil_frame": sil_f,
                    "tail_max_rms": round(tail_max, 2),
                }
            finally:
                pb.stop(save=False)

        a_fade = _run_fade_out(th.ASM_ROM_PATH, True)
        c_fade = _run_fade_out(th.C_ROM_PATH, False)
        rec.equiv(
            "A2 5-Step BGM Fade-Out ($C03D=12, driver-level): step-1 perc stop, mid attenuation & step-5 silence match ASM",
            (
                a_fade["pre_rms"] > 5.0 and c_fade["pre_rms"] > 5.0,
                a_fade["ch4_pre"] and c_fade["ch4_pre"],
                (not a_fade["ch4_after_s1"]) and (not c_fade["ch4_after_s1"]),
                a_fade["pw_after_s1"] and c_fade["pw_after_s1"],
                0.5 < a_fade["mid_rms"] < a_fade["pre_rms"] * 0.85,
                0.5 < c_fade["mid_rms"] < c_fade["pre_rms"] * 0.85,
                a_fade["tail_max_rms"] <= 0.05 and c_fade["tail_max_rms"] <= 0.05,
                a_fade["sil_frame"] > 35 and c_fade["sil_frame"] > 35,
                abs(a_fade["sil_frame"] - c_fade["sil_frame"]) <= 4,
            ),
            (True, True, True, True, True, True, True, True, True),
            f"ASM={a_fade} | C={c_fade}",
        )

        # 2d. Live LCD-Off Audio Continuity (64.000 Hz Timer ISR continues across core_lcd_off VRAM load)
        def _run_lcd_off_continuity(rom_path: Path, is_asm: bool) -> dict[str, Any]:
            with th.RomSession(rom_path, f"lcdoff_{'asm' if is_asm else 'c'}") as sess:
                if is_asm:
                    th.boot_asm_to_guild(sess)
                else:
                    th.boot_c_to_guild(sess, layout)
                buf = io.BytesIO()
                sess.pb.save_state(buf)
                st = buf.getvalue()
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st))
                isr_off = [0]
                isr_on = [0]

                def on_isr(ctx: Any) -> None:
                    if (pb.memory[0xFF40] & 0x80) == 0:
                        isr_off[0] += 1
                    else:
                        isr_on[0] += 1

                pb.hook_register(0, 0x00B2 if is_asm else (c_isr_addr & 0xFFFF), on_isr, None)
                pb.button_press("a")
                off_frames = 0
                rms_off: list[float] = []
                for f in range(45):
                    if f == 6:
                        pb.button_release("a")
                    pb.tick(1, False)
                    arr = np.array(pb.sound.ndarray, dtype=np.float32)
                    rms = float(np.sqrt(np.mean(arr * arr))) if arr.size else 0.0
                    if (pb.memory[0xFF40] & 0x80) == 0:
                        off_frames += 1
                        rms_off.append(rms)
                return {
                    "off_frames": off_frames,
                    "isr_off": isr_off[0],
                    "isr_total": isr_off[0] + isr_on[0],
                    "mean_rms_off": round(float(np.mean(rms_off)) if rms_off else 0.0, 2),
                }
            finally:
                pb.stop(save=False)

        a_off = _run_lcd_off_continuity(th.ASM_ROM_PATH, True)
        c_off = _run_lcd_off_continuity(th.C_ROM_PATH, False)
        rec.equiv(
            "A2 Live LCD-Off Audio Continuity (Guild->Quest): 64 Hz Timer ISR ticks continuously across full LCDC.7==0 span",
            (
                a_off["off_frames"] > 0 and c_off["off_frames"] > 0,
                a_off["isr_off"] >= max(1, a_off["off_frames"] - 1)
                and c_off["isr_off"] >= max(1, c_off["off_frames"] - 1),
                a_off["isr_total"] >= 46 and c_off["isr_total"] >= 46,
                a_off["mean_rms_off"] > 2.0 and c_off["mean_rms_off"] > 2.0,
            ),
            (True, True, True, True),
            f"ASM={a_off} | C={c_off}",
        )

    # -----------------------------------------------------------------------
    # A3. Isolated SFX Event Signature & Waveform Parity (BGM muted, 14 cats)
    # -----------------------------------------------------------------------
    print("\n=== A3: Isolated SFX Event Signature & Waveform Parity (BGM Muted, 21 Categories) ===")
    with rec.scenario("a3_isolated_sfx_parity", mandatory=True, min_assertions=25):
        # Helper for muted dungeon SFX capture
        def _muted_dungeon_sfx(
            label: str,
            target_ids: set[int],
            setup_asm: Any,
            setup_c: Any,
            btn: str,
            cap_frames: int = 45,
            save_key: str | None = None,
            max_wait: int = 240,
        ) -> None:
            def _sa(pb: PyBoy) -> None:
                _mute_bgm_via_pause(pb)
                setup_asm(pb)

            def _sc(pb: PyBoy) -> None:
                _mute_bgm_via_pause(pb)
                setup_c(pb)

            ta, ida = _capture_on_hook(th.ASM_ROM_PATH, asm_f1_st, True, c_play_addr, target_ids, _sa, btn, cap_frames, max_wait=max_wait)
            tc, idc = _capture_on_hook(th.C_ROM_PATH, c_f1_st, False, c_play_addr, target_ids, _sc, btn, cap_frames, max_wait=max_wait)
            if save_key:
                saved_traces[f"asm_{save_key}"] = ta
                saved_traces[f"c_{save_key}"] = tc
            ok, m = compare_sfx_traces(ta, tc)
            rec.equiv(
                f"A3 SFX {label} (ASM=0x{ida:02X}, C=0x{idc:02X}): channel, duration, reg-sig & waveform match",
                ok and ida == idc,
                True,
                str(m),
            )

        # 1. Attack (0x2E) — non-kill melee hit on Tarantula (eff_attack=3 vs DEF=4 -> 1..4 dmg = 0x2E)
        def _atk_asm(pb: PyBoy) -> None:
            pb.memory[0xC121] = 0x03
            pb.memory[0xC129] = 0x03
            _tap_pb(pb, "up", 6, 25)
            _tap_pb(pb, "up", 6, 25)

        def _atk_c(pb: PyBoy) -> None:
            pb.memory[layout.addr("stats.attack")] = 3
            _tap_pb(pb, "up", 6, 20)
            _tap_pb(pb, "up", 6, 20)

        _muted_dungeon_sfx("Attack (0x2E)", {0x2E}, _atk_asm, _atk_c, "a", 30, save_key="attack")

        # 2. Monster Kill (0x38) — 1-HP Tarantula killing blow
        def _kill_asm(pb: PyBoy) -> None:
            for slot in range(36):
                base = 0xC5C0 + slot * 16
                if pb.memory[base] != 0 and pb.memory[base + 1] == 1:
                    pb.memory[base + 6] = 1
            _tap_pb(pb, "up", 6, 25)
            _tap_pb(pb, "up", 6, 25)

        def _kill_c(pb: PyBoy) -> None:
            for slot in range(36):
                if pb.memory[layout.monster_field_addr(slot, "class_id")] != 0 and pb.memory[layout.monster_field_addr(slot, "room_id")] == 1:
                    pb.memory[layout.monster_field_addr(slot, "hp")] = 1
            _tap_pb(pb, "up", 6, 20)
            _tap_pb(pb, "up", 6, 20)

        _muted_dungeon_sfx("Monster Kill (0x38)", {0x38}, _kill_asm, _kill_c, "a", 45, save_key="kill")

        # 3a & 3b. Monster Swing (0x3B), Player Hit small (0x6A, 1..5 dmg), medium (0x3A, 6..11 dmg),
        #          Low-HP warning chimes (0x57/0x6E/0x6F), & Pre-death jingle (0x3C)
        # Strike tanky Tarantula (HP=50) with A; Tarantula swings (0x3B) then hits (0x6A / 0x3A)!
        def _make_mon_hit_setup(atk_val: int, is_asm: bool) -> Any:
            def _fn(pb: PyBoy) -> None:
                if is_asm:
                    pb.memory[0xC120] = 0x50
                    pb.memory[0xC124] = 0x50
                    pb.memory[0xC121] = 0x03
                    pb.memory[0xC129] = 0x03
                    pb.memory[0xC122] = 0x01
                    pb.memory[0xC12A] = 0x01
                    for slot in range(36):
                        base = 0xC5C0 + slot * 16
                        if pb.memory[base] != 0 and pb.memory[base + 1] == 1:
                            pb.memory[base + 6] = 0x50  # high HP so Tarantula survives & retaliates
                            pb.memory[base + 7] = atk_val
                            pb.memory[base + 8] = 0x00  # non-poison combat table
                            pb.memory[base + 9] = 0x00
                    _tap_pb(pb, "up", 6, 25)
                    _tap_pb(pb, "up", 6, 25)
                else:
                    pb.memory[layout.addr("stats.hp")] = 50
                    pb.memory[layout.addr("stats.max_hp")] = 50
                    pb.memory[layout.addr("stats.attack")] = 3
                    pb.memory[layout.addr("stats.defense")] = 1
                    for slot in range(36):
                        if pb.memory[layout.monster_field_addr(slot, "class_id")] != 0 and pb.memory[layout.monster_field_addr(slot, "room_id")] == 1:
                            pb.memory[layout.monster_field_addr(slot, "hp")] = 50
                            pb.memory[layout.monster_field_addr(slot, "attack")] = atk_val
                            pb.memory[layout.monster_field_addr(slot, "combat_table")] = 0x00
                    _tap_pb(pb, "up", 6, 20)
                    _tap_pb(pb, "up", 6, 20)
            return _fn

        _muted_dungeon_sfx("Monster Swing (0x3B)", {0x3B}, _make_mon_hit_setup(0x02, True), _make_mon_hit_setup(2, False), "a", 30)
        # BCD atk=2 vs DEF=1 -> 1..5 dmg (0x6A); BCD atk=6 vs DEF=1 -> 6..11 dmg (0x3A)
        _muted_dungeon_sfx("Player Hit Small (0x6A)", {0x6A}, _make_mon_hit_setup(0x02, True), _make_mon_hit_setup(2, False), "a", 40)
        _muted_dungeon_sfx("Player Hit Medium (0x3A)", {0x3A}, _make_mon_hit_setup(0x06, True), _make_mon_hit_setup(6, False), "a", 45)

        # 3c. Low-HP Warning Chime (0x57 / 0x6E / 0x6F when HP drops to 1..3 after monster hit)
        def _make_low_hp_setup(is_asm: bool) -> Any:
            def _fn(pb: PyBoy) -> None:
                if is_asm:
                    pb.memory[0xC120] = 0x04
                    pb.memory[0xC124] = 0x20
                    pb.memory[0xC121] = 0x03
                    pb.memory[0xC129] = 0x03
                    pb.memory[0xC122] = 0x04
                    pb.memory[0xC12A] = 0x04
                    for slot in range(36):
                        base = 0xC5C0 + slot * 16
                        if pb.memory[base] != 0 and pb.memory[base + 1] == 1:
                            pb.memory[base + 6] = 0x50
                            pb.memory[base + 7] = 0x03
                            pb.memory[base + 8] = 0x00
                            pb.memory[base + 9] = 0x00
                    _tap_pb(pb, "up", 6, 25)
                    _tap_pb(pb, "up", 6, 25)
                    _tap_pb(pb, "b", 6, 20)
                    pb.memory[0xC118] = 0x03
                    pb.memory[0xC119] = 0x01
                else:
                    pb.memory[layout.addr("stats.hp")] = 4
                    pb.memory[layout.addr("stats.max_hp")] = 20
                    pb.memory[layout.addr("stats.attack")] = 3
                    pb.memory[layout.addr("stats.defense")] = 4
                    for slot in range(36):
                        if pb.memory[layout.monster_field_addr(slot, "class_id")] != 0 and pb.memory[layout.monster_field_addr(slot, "room_id")] == 1:
                            pb.memory[layout.monster_field_addr(slot, "hp")] = 50
                            pb.memory[layout.monster_field_addr(slot, "attack")] = 3
                            pb.memory[layout.monster_field_addr(slot, "combat_table")] = 0x00
                    _tap_pb(pb, "up", 6, 20)
                    _tap_pb(pb, "up", 6, 20)
                    _tap_pb(pb, "b", 6, 20)
                    rng_a = layout.addr("rng_state")
                    pb.memory[rng_a] = 0x03
                    pb.memory[rng_a + 1] = 0x01
            return _fn

        _muted_dungeon_sfx("Low-HP Chime (0x57/0x6E/0x6F)", {0x57, 0x6E, 0x6F}, _make_low_hp_setup(True), _make_low_hp_setup(False), "b", 45, max_wait=240)

        # 3d. Pre-Death Defeat Jingle (0x3C) during 64-tick collapse before Game Over (0x25)
        a_defeat, id_da = _capture_on_hook(th.ASM_ROM_PATH, asm_f1_st, True, c_play_addr, {0x3C}, _setup_lava_asm, "up", 90, max_wait=320)
        c_defeat, id_dc = _capture_on_hook(th.C_ROM_PATH, c_f1_st, False, c_play_addr, {0x3C}, _setup_lava_c, "up", 90, max_wait=200)
        ok_df, m_df = compare_bgm_traces(a_defeat, c_defeat)
        rec.equiv(
            f"A3 Pre-Death Defeat Jingle (0x3C, ASM=0x{id_da:02X}, C=0x{id_dc:02X}): channels, timing & waveform match ASM",
            ok_df and id_da == 0x3C and id_dc == 0x3C,
            True,
            str(m_df),
        )

        # 4. Heal / Stat-Up (0x63) — HP=9 -> 10 (1 tick so ASM & C both emit single-shot 0x63)
        def _heal_asm(pb: PyBoy) -> None:
            _clear_monsters(pb, None, True)
            pb.memory[0xC120] = 0x09
            pb.memory[0xC140] = 0x01
            _tap_pb(pb, "a", 6, 20)
            _tap_pb(pb, "a", 6, 20)

        def _heal_c(pb: PyBoy) -> None:
            _clear_monsters(pb, layout, False)
            pb.memory[layout.addr("stats.hp")] = 9
            pb.memory[layout.addr("inventory")] = 0x01
            _tap_pb(pb, "a", 6, 18)
            _tap_pb(pb, "a", 6, 18)

        _muted_dungeon_sfx("Heal/Stat-Up (0x63)", {0x63}, _heal_asm, _heal_c, "a", 35, save_key="statup")

        # 5, 6, 7. Aimed items: Fire (0x44) & Faigaa (0x70) target live Tarantula; Boulder (0x47) targets empty floor
        for item_id, sid, label, needs_mon in (
            (0x03, 0x44, "Fire (0x44)", True),
            (0x0E, 0x70, "Faigaa (0x70)", True),
            (0x05, 0x47, "Boulder (0x47)", False),
        ):
            def _make_aim(iid: int, is_asm: bool, keep_mon: bool) -> Any:
                def _fn(pb: PyBoy) -> None:
                    if not keep_mon:
                        _clear_monsters(pb, layout, is_asm)
                    if is_asm:
                        if keep_mon:
                            pb.memory[0xC5C0 + 6] = 0x50  # survive Fire/Faigaa so 0x38 kill doesn't overlap
                        pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                        mr, mc = pb.memory[0xC5C0 + 2], pb.memory[0xC5C0 + 3]
                        pb.memory[0xC140] = iid
                        _tap_pb(pb, "a", 6, 20)
                        _tap_pb(pb, "a", 6, 20)
                        _tap_pb(pb, "a", 6, 20)
                        if keep_mon:
                            for _ in range(max(0, pr - mr)): _tap_pb(pb, "up", 6, 12)
                            for _ in range(max(0, mr - pr)): _tap_pb(pb, "down", 6, 12)
                            for _ in range(max(0, pc - mc)): _tap_pb(pb, "left", 6, 12)
                            for _ in range(max(0, mc - pc)): _tap_pb(pb, "right", 6, 12)
                        else:
                            _tap_pb(pb, "up", 6, 14)
                    else:
                        if keep_mon:
                            pb.memory[layout.monster_field_addr(0, "hp")] = 50
                        pr = pb.memory[layout.addr("dungeon.player_row")]
                        pc = pb.memory[layout.addr("dungeon.player_col")]
                        mr = pb.memory[layout.monster_field_addr(0, "row")]
                        mc = pb.memory[layout.monster_field_addr(0, "col")]
                        pb.memory[layout.addr("inventory")] = iid
                        _tap_pb(pb, "a", 6, 18)
                        _tap_pb(pb, "a", 6, 18)
                        _tap_pb(pb, "a", 6, 18)
                        if keep_mon:
                            for _ in range(max(0, pr - mr)): _tap_pb(pb, "up", 6, 10)
                            for _ in range(max(0, mr - pr)): _tap_pb(pb, "down", 6, 10)
                            for _ in range(max(0, pc - mc)): _tap_pb(pb, "left", 6, 10)
                            for _ in range(max(0, mc - pc)): _tap_pb(pb, "right", 6, 10)
                        else:
                            _tap_pb(pb, "up", 6, 12)
                return _fn

            _muted_dungeon_sfx(label, {sid}, _make_aim(item_id, True, needs_mon), _make_aim(item_id, False, needs_mon), "a", 45)

        # 8. Chest Open (0x4C)
        def _chest_asm(pb: PyBoy) -> None:
            _clear_monsters(pb, None, True)
            pr, pc = pb.memory[0xC503], pb.memory[0xC504]
            tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
            pb.memory[0xD500 + 50] = 0x81
            pb.memory[0xD600 + 50] = 0x09
            pb.memory[tbase + (pr - 1) * 32 + pc] = 0x80 | 50
            _tap_pb(pb, "up", 6, 22)

        def _chest_c(pb: PyBoy) -> None:
            _clear_monsters(pb, layout, False)
            pr = pb.memory[layout.addr("dungeon.player_row")]
            pc = pb.memory[layout.addr("dungeon.player_col")]
            croom0 = layout.room_field_addr(0, "tiles")
            pb.memory[layout.addr("dungeon.overlay_item") + 50] = 0x81
            pb.memory[layout.addr("dungeon.overlay_under_tile") + 50] = 0x09
            pb.memory[croom0 + (pr - 1) * 10 + pc] = 0x80 | 50
            _tap_pb(pb, "up", 6, 18)

        _muted_dungeon_sfx("Chest Open (0x4C)", {0x4C}, _chest_asm, _chest_c, "a", 45)

        # 9. Gold Pickup (0x48)
        def _gold_asm(pb: PyBoy) -> None:
            _clear_monsters(pb, None, True)
            pr, pc = pb.memory[0xC503], pb.memory[0xC504]
            tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
            pb.memory[0xD500 + 50] = 0x10
            pb.memory[0xD600 + 50] = 0x09
            pb.memory[tbase + (pr - 1) * 32 + pc] = 0x80 | 50
            _tap_pb(pb, "up", 6, 22)

        def _gold_c(pb: PyBoy) -> None:
            _clear_monsters(pb, layout, False)
            pr = pb.memory[layout.addr("dungeon.player_row")]
            pc = pb.memory[layout.addr("dungeon.player_col")]
            croom0 = layout.room_field_addr(0, "tiles")
            pb.memory[layout.addr("dungeon.overlay_item") + 50] = 0x10
            pb.memory[layout.addr("dungeon.overlay_under_tile") + 50] = 0x09
            pb.memory[croom0 + (pr - 1) * 10 + pc] = 0x80 | 50
            _tap_pb(pb, "up", 6, 18)

        _muted_dungeon_sfx("Gold Pickup (0x48)", {0x48}, _gold_asm, _gold_c, "a", 40)

        # 10. Drop Item (0x39)
        def _drop_asm(pb: PyBoy) -> None:
            _clear_monsters(pb, None, True)
            pb.memory[0xC140] = 0x01
            _tap_pb(pb, "a", 6, 20)
            _tap_pb(pb, "right", 6, 14)
            _tap_pb(pb, "a", 6, 20)

        def _drop_c(pb: PyBoy) -> None:
            _clear_monsters(pb, layout, False)
            pb.memory[layout.addr("inventory")] = 0x01
            _tap_pb(pb, "a", 6, 18)
            _tap_pb(pb, "right", 6, 12)
            _tap_pb(pb, "a", 6, 18)

        _muted_dungeon_sfx("Drop Item (0x39)", {0x39}, _drop_asm, _drop_c, "a", 35)

        # 11. Blocked (0x4B)
        def _blk_asm(pb: PyBoy) -> None:
            _clear_monsters(pb, None, True)
            pr, pc = pb.memory[0xC503], pb.memory[0xC504]
            tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
            pb.memory[tbase + (pr - 1) * 32 + pc] = 0x1C  # Boulder obstacle directly north

        def _blk_c(pb: PyBoy) -> None:
            _clear_monsters(pb, layout, False)
            pr = pb.memory[layout.addr("dungeon.player_row")]
            pc = pb.memory[layout.addr("dungeon.player_col")]
            croom0 = layout.room_field_addr(0, "tiles")
            pb.memory[croom0 + (pr - 1) * 10 + pc] = 0x1C

        _muted_dungeon_sfx("Blocked (0x4B)", {0x4B}, _blk_asm, _blk_c, "up", 30)

        # 12. Cursor variants: 0x32 (Pause Menu & Item Menu), 0x34 (Item Slot & Quest Confirm), 0x30 (Guild)
        _muted_dungeon_sfx(
            "Cursor Pause Menu (0x32)",
            {0x32},
            lambda pb: (_clear_monsters(pb, None, True), _tap_pb(pb, "start", 6, 30)),
            lambda pb: (_clear_monsters(pb, layout, False), _tap_pb(pb, "start", 6, 25)),
            "down",
            25,
        )
        _muted_dungeon_sfx(
            "Cursor Item Menu (0x32)",
            {0x32},
            lambda pb: (_clear_monsters(pb, None, True), _tap_pb(pb, "a", 6, 35)),
            lambda pb: (_clear_monsters(pb, layout, False), _tap_pb(pb, "a", 6, 25)),
            "right",
            25,
        )

        # 12c & 13. Menu Cursor (0x34 Quest Confirm) & Confirm (0x35 Guild->Quest, 0x59 Quest->Level)
        # Silence Guild BGM via 5-step fast fade ($C03D=1 / _g_snd_fade_rate=1) before pressing menu input
        def _menu_isolated_sfx(label: str, sid: int, nav_steps: list[tuple[str, int, int]], btn: str) -> None:
            def _cap_one(rom_path: Path, is_asm: bool) -> AudioTrace:
                with th.RomSession(rom_path, f"menu_{sid:02X}") as sess:
                    if is_asm:
                        th.boot_asm_to_guild(sess)
                    else:
                        th.boot_c_to_guild(sess, layout)
                    sess.replay(nav_steps)
                    buf = io.BytesIO()
                    sess.pb.save_state(buf)
                    st = buf.getvalue()
                pb = _open_audio_pb(rom_path)
                try:
                    pb.load_state(io.BytesIO(st))
                    # Fast-fade Guild BGM to total silence so menu SFX is 100% isolated!
                    if is_asm:
                        pb.memory[0xC03D] = 1
                    else:
                        pb.memory[c_fade_addr] = 1
                    pb.tick(20, False)
                    hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {sid})
                    pb.button_press(btn)
                    relm = False
                    for f in range(40):
                        if f == 5:
                            pb.button_release(btn)
                            relm = True
                        pb.tick(1, False)
                        if hits:
                            break
                    if not relm:
                        pb.button_release(btn)
                    if not hits:
                        raise RuntimeError(f"Menu SFX 0x{sid:02X} did not fire on {rom_path.name}")
                    _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                    return capture_audio_trace(pb, 30)
                finally:
                    pb.stop(save=False)

            ta = _cap_one(th.ASM_ROM_PATH, True)
            tc = _cap_one(th.C_ROM_PATH, False)
            ok, m = compare_sfx_traces(ta, tc)
            rec.equiv(f"A3 Menu SFX {label} (0x{sid:02X}): channel, duration, reg-sig & waveform match", ok, True, str(m))

        _menu_isolated_sfx("Cursor Guild (0x30)", 0x30, [], "down")
        _menu_isolated_sfx("Cursor Confirm (0x34)", 0x34, [("a", 6, 35), ("a", 6, 35), ("a", 6, 45)], "right")
        _menu_isolated_sfx("Confirm Guild->Quest (0x35)", 0x35, [], "a")
        _menu_isolated_sfx("Confirm Quest->Level (0x59)", 0x59, [("a", 6, 35)], "a")

        # 14. Orb Scan (0x1E..0x21)
        def _orb_asm(pb: PyBoy) -> None:
            _clear_monsters(pb, None, True)
            pb.memory[0xC140] = 0x07
            _tap_pb(pb, "a", 6, 20)
            _tap_pb(pb, "a", 6, 20)

        def _orb_c(pb: PyBoy) -> None:
            _clear_monsters(pb, layout, False)
            pb.memory[layout.addr("inventory")] = 0x07
            _tap_pb(pb, "a", 6, 24)
            _tap_pb(pb, "a", 6, 20)

        _muted_dungeon_sfx("Orb Scan (0x1E..0x21)", {0x1E, 0x1F, 0x20, 0x21}, _orb_asm, _orb_c, "a", 60)

        # 14b. Orb Scan popup dismiss restores active Dungeon BGM ($6600 -> 0x15)
        def _orb_bgm_restore(rom_path: Path, st: bytes, is_asm: bool) -> AudioTrace:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st))
                if is_asm:
                    _orb_asm(pb)
                else:
                    _orb_c(pb)
                # Trigger Orb Scan (unmuted BGM active) and let scan popup settle
                _tap_pb(pb, "a", 6, 45)
                # Dismiss Orb Scan popup and capture resumed Dungeon BGM (0x15) from onset
                hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x15})
                pb.button_press("a")
                relo = False
                for f in range(60):
                    if f == 5:
                        pb.button_release("a")
                        relo = True
                    pb.tick(1, False)
                    if hits:
                        break
                if not relo:
                    pb.button_release("a")
                if not hits:
                    raise RuntimeError(f"Orb Scan dismiss did not resume BGM 0x15 on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                return capture_audio_trace(pb, 180)
            finally:
                pb.stop(save=False)

        a_orb_res = _orb_bgm_restore(th.ASM_ROM_PATH, asm_f1_st, True)
        c_orb_res = _orb_bgm_restore(th.C_ROM_PATH, c_f1_st, False)
        ok_or, m_or = compare_bgm_traces(a_orb_res, c_orb_res)
        rec.equiv(
            "A3 Orb Scan Popup Dismiss ($6600 -> 0x15): dungeon BGM resumes cleanly matching ASM",
            ok_or,
            True,
            str(m_or),
        )

        # 15. P3 B1F Floor-Entry Banner Chime (0x4E) on Loadout -> B1F (preceded by 0x2C BGM stop)
        def _cap_loadout_sfx(rom_path: Path, is_asm: bool, target_id: int, avatar: int = 0, cap_f: int = 45) -> AudioTrace:
            with th.RomSession(rom_path, f"p3_ld_{target_id:02X}_{avatar}") as sess:
                if is_asm:
                    th.boot_asm_to_guild(sess)
                    if avatar != 0:
                        sess.write_u8(0xC127, avatar)
                    sess.tap("a", 6, 40)
                    sess.replay(s32.QUEST_MAP_STEPS[1])
                    sess.replay([("a", 6, 25), ("a", 6, 35), ("a", 6, 45), ("a", 6, 45), ("wait", 260)])
                else:
                    th.boot_c_to_guild(sess, layout)
                    if avatar != 0:
                        sess.write_u8(layout.addr("profile.avatar"), avatar)
                    sess.tap("a", 6, 25)
                    sess.replay(s32.QUEST_MAP_STEPS[1])
                    sess.replay([("a", 6, 20), ("a", 6, 25), ("a", 6, 25), ("a", 6, 25), ("wait", 240)])
                buf = io.BytesIO()
                sess.pb.save_state(buf)
                st = buf.getvalue()
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st))
                hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {target_id})
                pb.button_press("a")
                rel = False
                for f in range(200):
                    if f == 5:
                        pb.button_release("a")
                        rel = True
                    pb.tick(1, False)
                    if hits:
                        break
                if not rel:
                    pb.button_release("a")
                if not hits:
                    raise RuntimeError(f"Did not observe P3 banner sound 0x{target_id:02X} on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                return capture_audio_trace(pb, cap_f)
            finally:
                pb.stop(save=False)

        a_b1f_4e = _cap_loadout_sfx(th.ASM_ROM_PATH, True, 0x4E, avatar=0, cap_f=45)
        c_b1f_4e = _cap_loadout_sfx(th.C_ROM_PATH, False, 0x4E, avatar=0, cap_f=45)
        ok_4e, m_4e = compare_sfx_traces(a_b1f_4e, c_b1f_4e)
        rec.equiv("A3 P3 B1F Banner Chime (0x4E): channel, duration, reg-sig & waveform match", ok_4e, True, str(m_4e))

        # 16 & 17. P3 Avatar-Specific Floor Descent Jingles: Pentaro (0x3F) & Hinako (0x53)
        for av_idx, sid_av, av_label in ((0, 0x3F, "Pentaro Descent Jingle (0x3F)"), (1, 0x53, "Hinako Descent Jingle (0x53)")):
            a_av = _cap_loadout_sfx(th.ASM_ROM_PATH, True, sid_av, avatar=av_idx, cap_f=75)
            c_av = _cap_loadout_sfx(th.C_ROM_PATH, False, sid_av, avatar=av_idx, cap_f=75)
            ok_av, m_av = compare_sfx_traces(a_av, c_av)
            rec.equiv(f"A3 P3 {av_label}: channel, duration, reg-sig & waveform match", ok_av, True, str(m_av))

        # 18. P3 Lava Burn SFX (0x49, BGM muted so CH3 wave doesn't leak on trigger frame)
        _muted_dungeon_sfx("P3 Lava Burn (0x49)", {0x49}, _setup_lava_asm, _setup_lava_c, "up", 55, max_wait=120)

        # 19 & 20. P3 Hole Fall Whoosh (0x42) & Hole Landing Crash (0x5C)
        def _hole_asm(pb: PyBoy) -> None:
            _clear_monsters(pb, None, True)
            pr, pc = pb.memory[0xC503], pb.memory[0xC504]
            tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
            pb.memory[tbase + (pr - 1) * 32 + pc] = 0x0E

        def _hole_c(pb: PyBoy) -> None:
            _clear_monsters(pb, layout, False)
            pr = pb.memory[layout.addr("dungeon.player_row")]
            pc = pb.memory[layout.addr("dungeon.player_col")]
            croom0 = layout.room_field_addr(0, "tiles")
            pb.memory[croom0 + (pr - 1) * 10 + pc] = 0x0E

        _muted_dungeon_sfx("P3 Hole Fall Whoosh (0x42)", {0x42}, _hole_asm, _hole_c, "up", 50, max_wait=120)
        _muted_dungeon_sfx("P3 Hole Landing Crash (0x5C)", {0x5C}, _hole_asm, _hole_c, "up", 50, max_wait=320)

        # 21. P3 Stat Popup Decrement SFX (0x64) on Drop Wood Sword ($18)
        def _drop_sw_asm(pb: PyBoy) -> None:
            _clear_monsters(pb, None, True)
            base_a = pb.memory[0xC121]
            pb.memory[0xC140] = 0x18
            pb.memory[0xC12D] = 1
            pb.memory[0xC129] = base_a + 1
            _tap_pb(pb, "a", 6, 20)
            _tap_pb(pb, "right", 6, 14)
            _tap_pb(pb, "a", 6, 20)

        def _drop_sw_c(pb: PyBoy) -> None:
            _clear_monsters(pb, layout, False)
            pb.memory[layout.addr("inventory")] = 0x18
            pb.memory[layout.addr("combat.sword_bonus")] = 1
            _tap_pb(pb, "a", 6, 18)
            _tap_pb(pb, "right", 6, 12)
            _tap_pb(pb, "a", 6, 18)

        _muted_dungeon_sfx("P3 Stat Decrement (0x64)", {0x64}, _drop_sw_asm, _drop_sw_c, "a", 35, max_wait=160)

    # -----------------------------------------------------------------------
    # A4. Bank 2 1-Bit PCM Exact Duration & Waveform Parity
    # -----------------------------------------------------------------------
    print("\n=== A4: Bank 2 1-Bit PCM Exact Duration (25f) & Waveform Parity ===")
    with rec.scenario("a4_bank2_pcm_exact_duration_waveform", mandatory=True, min_assertions=3):
        a_pcm = _measure_pcm_exact(th.ASM_ROM_PATH, asm_f1_st, None, True)
        c_pcm = _measure_pcm_exact(th.C_ROM_PATH, c_f1_st, layout, False)
        ok_pcm, m_pcm = compare_pcm_metrics(a_pcm, c_pcm)
        rec.equiv(
            "A4 Bank 2 PCM duration: both ASM & GB_C execute exact 25f (±1f) modulated loop",
            (24 <= a_pcm["pcm_frames"] <= 26, 24 <= c_pcm["pcm_frames"] <= 26),
            (True, True),
            f"ASM={a_pcm['pcm_frames']}f (post_dc_hum={a_pcm['post_dc_hum_frames']}f) | C={c_pcm['pcm_frames']}f (post_dc_hum={c_pcm['post_dc_hum_frames']}f)",
        )
        rec.equiv(
            "A4 Bank 2 PCM NR32 modulation & stereo RMS envelope correlation (>=0.90) match ASM",
            ok_pcm,
            True,
            str(m_pcm),
        )
        rec.exact(
            "A4 Bank 2 PCM C port eliminates ASM post-PCM DC hum (0 leftover frames)",
            c_pcm["post_dc_hum_frames"],
            0,
        )

    # -----------------------------------------------------------------------
    # A5. Positive & Negative Audio Controls (Real Discrimination Proof)
    # -----------------------------------------------------------------------
    print("\n=== A5: Positive & Negative Audio Controls (Discrimination Proof) ===")
    with rec.scenario("a5_negative_controls", mandatory=True, min_assertions=7):
        # 1a & 1b. Live captured-trace cross-checks (both have nonzero RMS & active channels!)
        ok_w1, m_w1 = compare_sfx_traces(saved_traces["asm_statup"], saved_traces["c_attack"])
        rec.exact(
            "A5 NC1a Wrong-SFX: C Attack (0x2E) vs ASM Stat-Up (0x63) FAILS comparator",
            ok_w1,
            False,
            str(m_w1),
        )
        ok_w2, m_w2 = compare_sfx_traces(saved_traces["asm_kill"], saved_traces["c_statup"])
        rec.exact(
            "A5 NC1b Wrong-SFX: C Stat-Up (0x63) vs ASM Monster Kill (0x38) FAILS comparator",
            ok_w2,
            False,
            str(m_w2),
        )
        # 1c. Order-sensitivity control: reverse ONLY regs[::-1] of a real multi-step SFX
        # (keeping ch_masks, duration, RMS, ZCR, and unordered register set 100% identical!)
        ref_sfx = saved_traces["asm_kill"].active_slice()
        rev_sfx = AudioTrace(
            list(ref_sfx.ch_masks),
            list(ref_sfx.nr51),
            list(reversed(ref_sfx.regs)),
            list(ref_sfx.rms),
            list(ref_sfx.zcr),
        )
        ok_rev, m_rev = compare_sfx_traces(ref_sfx, rev_sfx)
        rec.exact(
            "A5 NC1c Reversed-Reg-Order: reversing regs[::-1] with identical waveform & set FAILS comparator",
            ok_rev,
            False,
            str(m_rev),
        )

        # 2. Tempo-drift detection: stretch ASM Title BGM by 64.000/59.7275 (+7.15% slower = -6.68% rate)
        ref_bgm = saved_traces["asm_dung0"]
        stretch = 64.0 / 59.7275
        n_f = len(ref_bgm.rms)
        slow_idx = [min(n_f - 1, int(i / stretch)) for i in range(n_f)]
        slow_bgm = AudioTrace(
            [ref_bgm.ch_masks[k] for k in slow_idx],
            [ref_bgm.nr51[k] for k in slow_idx],
            [ref_bgm.regs[k] for k in slow_idx],
            [ref_bgm.rms[k] for k in slow_idx],
            [ref_bgm.zcr[k] for k in slow_idx],
        )
        ok_td, m_td = compare_bgm_traces(ref_bgm, slow_bgm)
        rec.exact(
            "A5 NC2 Tempo-Drift: synthetic 59.73 Hz (-6.68% slow) BGM FAILS 64 Hz comparator",
            ok_td,
            False,
            str(m_td),
        )

        # 3. PCM-duration detection: synthetic 54-frame (old 2.15x slow) PCM vs ASM 25f PCM
        slow_pcm = dict(c_pcm)
        slow_pcm["pcm_frames"] = 54
        ok_pd, m_pd = compare_pcm_metrics(a_pcm, slow_pcm)
        rec.exact(
            "A5 NC3 PCM-Duration: synthetic 54f (old 2.15x slow) PCM FAILS 25f comparator",
            ok_pd,
            False,
            str(m_pd),
        )

        # 4. Mute-leak detection: RMS = 0.10 (> 0.05) in muted window FAILS
        leaked = AudioTrace([0] * 30, [0xFF] * 30, [(0,) * 10] * 30, [0.10] * 30, [0.0] * 30)
        rec.exact(
            "A5 NC4 Mute-Leak: nonzero RMS (0.10 > 0.05) in muted window FAILS silence check",
            check_muted_silence(leaked),
            False,
        )

        # 5. Disposable-ROM wrong-SFX mutation (`audio_mut_wrong_attack_sfx`)
        with tempfile.TemporaryDirectory(prefix="cn_aud_mut_atk_") as td:
            mut_rom, mut_play_addr = _build_mutated_attack_rom(Path(td))
            mut_st = _save_dungeon_state(mut_rom, layout, False, 1, 1, 0x0105, 1)

            def _mut_setup(pb: PyBoy) -> None:
                _mute_bgm_via_pause(pb)
                pb.memory[layout.addr("stats.attack")] = 3
                _tap_pb(pb, "up", 6, 20)
                _tap_pb(pb, "up", 6, 20)

            mut_atk_tr, mut_id = _capture_on_hook(
                mut_rom, mut_st, False, mut_play_addr, {0x63}, _mut_setup, "a", 30
            )
            ok_mut, m_mut = compare_sfx_traces(saved_traces["asm_attack"], mut_atk_tr)
            rec.exact(
                "A5 NC5 Disposable-ROM (`audio_mut_wrong_attack_sfx`: 0x2E->0x63) FAILS live A3 Attack comparison",
                (mut_id == 0x63, ok_mut),
                (True, False),
                str(m_mut),
            )

    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
