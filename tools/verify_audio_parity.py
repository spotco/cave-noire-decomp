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
  A6. P8 Live Gameplay BGM Fade Transitions ($C03D `gb_sound_fade_out`) & Live NC:
      End-to-end live gameplay transitions compared against ASM (`sound_emulated=True`):
      Title START ($04), Game Over dismiss ($04), Stairs Lit->Dark BGM switch ($28),
      Lethal Hole fall ($28), Fairy Rescue pre-orbit ($20) & post-orbit ($10),
      Orb Scan popup dismiss ($10), ASM Quest Clear Result NO ($18) vs YES / C Guild
      return, plus mandatory disposable-ROM live fade-disable negative control
      (`audio_mut_disable_live_fade`: replacing `gb_sound_fade_out(0x04u)` with a
      direct `SND_STOP_BGM` cut FAILS the progressive mid-fade detector).
  A7. P7 Final Cutscene Audio Parity Sweep (Full Waveform + APU-Timeline + NCs):
      Cutscene BGM/Fanfares at 64 Hz (`compare_bgm_traces`): Fairy Rescue (0x1D),
      All-4 L6/L10 Sky Fanfares (0x27 & 0x2B waveform + L7-L9 0x28..0x2A live IDs),
      All-4 L6/L10 Certificate Fanfares (0x24 & 0x23), Ending Staff Roll BGM (0x22),
      and Staff Roll Fin Fanfare (0x18).
      Cutscene & ROM-Audit SFX (`compare_sfx_traces`): Fairy Monster Vanish (0x67),
      Crest Shrine Placement (0x62), ALL 3 Low-HP chimes individually (0x57/0x6E/0x6F),
      HP-Up ($12) Pickup -> Stat sequence (0x36 -> 0x65), Crumble Crack (0x45) &
      Walk-Off Collapse (0x41), Melee Kill Darken fx=2 (0x56), plus 5 P7 Cutscene
      Audio Negative Controls (0x22 vs 0x18, 0x27 vs 0x2B, 0x57 vs 0x6F, 0x62 vs 0x67,
      and muted silence vs 0x22).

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
            scan = 650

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
        "dungeon_overlay.o", "anim_gb.o", "anim_items_gb.o", "anim_trans_gb.o", "anim_clear_gb.o", "anim_ending_gb.o", "anim_intro_gb.o", "sound_gb.o", "model_layout.o",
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


def _build_mutated_fade_rom(work_dir: Path) -> tuple[Path, int, int]:
    """Mutate Game Over dismiss in `anim_trans_gb.c` from `gb_sound_fade_out(0x04u)`
    to a direct cut `gb_sound_play(SND_STOP_BGM)` (0x2C) in a disposable C ROM.
    """
    c_src_orig = th.REPO_ROOT / "c_src"
    shutil.copytree(
        c_src_orig,
        work_dir / "c_src",
        ignore=shutil.ignore_patterns("build", "build_det", "build_autoplay", "*.gb", "*.ihx", "*.map", "*.noi", "*.sym", "*.cdb", "*.ram"),
    )
    orig_build = c_src_orig / "build"
    mut_build = work_dir / "c_src" / "build"
    mut_build.mkdir(parents=True, exist_ok=True)
    for obj in orig_build.glob("*.o"):
        shutil.copy2(obj, mut_build / obj.name)

    tr_path = work_dir / "c_src" / "anim_trans_gb.c"
    src = tr_path.read_text(encoding="utf-8")
    target = "gb_sound_fade_out(0x04u); /* Exact $0A2D: $C03D = $04 */"
    replacement = "gb_sound_play(SND_STOP_BGM); /* MUTATED: direct BGM cut instead of $C03D fade */"
    if src.count(target) != 1:
        raise RuntimeError(f"Expected 1 occurrence of Game Over fade_out in anim_trans_gb.c, found {src.count(target)}")
    tr_path.write_text(src.replace(target, replacement, 1), encoding="utf-8", newline="\n")

    comp = subprocess.run(
        ["lcc", "-Wf-bo18", "-c", "-o", str(mut_build / "anim_trans_gb.o"), "anim_trans_gb.c"],
        cwd=str(work_dir / "c_src"),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if comp.returncode != 0:
        raise RuntimeError(f"Mutated anim_trans_gb.c compile failed:\n{comp.stdout}")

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
        raise RuntimeError(f"Mutated fade GB ROM link failed:\n{lnk.stdout}")
    mut_syms = th.load_noi_symbols(work_dir / "c_src" / "cave_noire_c.noi")
    return out_rom, mut_syms["_sound_driver_play"], mut_syms["_g_snd_fade_rate"]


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
        c_qc, _ = _capture_on_hook(th.C_ROM_PATH, c_f1_st, False, c_play_addr, {0x26}, _setup_qc_c, "a", 180, max_wait=450)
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

        # 22-27. P5 Quest Clear Fly-In & Tally SFX/Jingles:
        #   0x66 (Exit Door ascent), 0x4D (Quest Clear banner fanfare),
        #   0x60 (Q2 10-gold bag), 0x5F (Q2 1-gold coin), 0x61 (Q3 orb), 0x6C (Q4 fairy).
        def _setup_p5_q1_asm(pb: PyBoy) -> None:
            _clear_monsters(pb, None, True)
            pr, pc = pb.memory[0xC503], pb.memory[0xC504]
            tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
            pb.memory[0xC103] = 2
            pb.memory[0xC16A] = 3
            pb.memory[tbase + pr * 32 + pc] = 0x11
            for ki in range(3):
                pb.memory[0xD201 + ki] = 2 + ki

        def _setup_p5_q1_c(pb: PyBoy) -> None:
            _clear_monsters(pb, layout, False)
            pr = pb.memory[layout.addr("dungeon.player_row")]
            pc = pb.memory[layout.addr("dungeon.player_col")]
            croom0 = layout.room_field_addr(0, "tiles")
            pb.memory[layout.addr("dungeon.quest_complete")] = 1
            pb.memory[layout.addr("dungeon.quest_progress")] = 3
            pb.memory[croom0 + pr * 10 + pc] = 0x11
            c_mons = syms["_g_qc_defeated_mons"]
            for ki in range(3):
                pb.memory[c_mons + ki] = 2 + ki
            pb.memory[syms["_g_qc_defeated_cnt"]] = 3

        _muted_dungeon_sfx("P5 Exit Door Ascent (0x66)", {0x66}, _setup_p5_q1_asm, _setup_p5_q1_c, "a", 60, max_wait=120)

        def _capture_p5_qc_sfx(qtype: int, prog: int, paddr: int, target_id: int, cap_f: int, is_asm: bool) -> AudioTrace:
            st = _save_dungeon_state(th.ASM_ROM_PATH if is_asm else th.C_ROM_PATH, None if is_asm else layout, is_asm, qtype, 1, 0x0105, 1)
            def _setup(pb: PyBoy) -> None:
                _clear_monsters(pb, None if is_asm else layout, is_asm)
                bcd = ((prog // 10) << 4) | (prog % 10)
                if is_asm:
                    pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                    tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                    pb.memory[0xC103] = 2
                    pb.memory[paddr] = bcd
                    pb.memory[tbase + pr * 32 + pc] = 0x11
                    if qtype == 1:
                        for ki in range(prog):
                            pb.memory[0xD201 + ki] = 2 + ki
                else:
                    pr = pb.memory[layout.addr("dungeon.player_row")]
                    pc = pb.memory[layout.addr("dungeon.player_col")]
                    croom0 = layout.room_field_addr(0, "tiles")
                    pb.memory[layout.addr("dungeon.quest_complete")] = 1
                    pb.memory[layout.addr("dungeon.quest_progress")] = prog
                    pb.memory[croom0 + pr * 10 + pc] = 0x11
                    if qtype == 1:
                        c_mons = syms["_g_qc_defeated_mons"]
                        for ki in range(prog):
                            pb.memory[c_mons + ki] = 2 + ki
                        pb.memory[syms["_g_qc_defeated_cnt"]] = prog
            tr, got_id = _capture_on_hook(
                th.ASM_ROM_PATH if is_asm else th.C_ROM_PATH,
                st,
                is_asm,
                c_play_addr,
                {target_id},
                _setup,
                "a",
                cap_f,
                max_wait=850,
            )
            if got_id != target_id:
                raise RuntimeError(f"Expected P5 SFX 0x{target_id:02X}, got 0x{got_id:02X}")
            return tr

        # 0x4D (Quest Clear banner fanfare, CH1+CH2 27f right after Bank 2 PCM;
        # ASM still carries documented post-PCM CH3 DC hum in NR32 while C eliminates it,
        # so compare exact CH1+CH2 channel mask timeline, duration, and lag-aligned reg-sig!)
        ta_4d = _capture_p5_qc_sfx(1, 3, 0xC16A, 0x4D, 35, True)
        tc_4d = _capture_p5_qc_sfx(1, 3, 0xC16A, 0x4D, 35, False)
        a_ch12 = [m & 0x03 for m in ta_4d.ch_masks]
        c_ch12 = [m & 0x03 for m in tc_4d.ch_masks]
        a_dur12 = sum(1 for m in a_ch12 if m != 0)
        c_dur12 = sum(1 for m in c_ch12 if m != 0)
        a_r12 = [r[:6] for r, m in zip(ta_4d.regs, a_ch12) if m != 0]
        c_r12 = [r[:6] for r, m in zip(tc_4d.regs, c_ch12) if m != 0]
        n12 = min(len(a_r12), len(c_r12))
        reg12_sim = (
            sum(
                1
                for i in range(n12)
                if any(a_r12[i] == c_r12[j] for j in range(max(0, i - 1), min(len(c_r12), i + 2)))
            )
            / n12
        ) if n12 else 0.0
        ok_4d = (
            (ta_4d.ch_union & 0x03) == (tc_4d.ch_union & 0x03) == 0x03
            and abs(a_dur12 - c_dur12) <= 2
            and reg12_sim >= 0.85
            and tc_4d.max_rms >= 10.0
        )
        rec.equiv(
            "A3 P5 Quest Clear Banner Fanfare (0x4D): CH1+CH2 channel mask, duration & reg-sig match ASM",
            ok_4d,
            True,
            f"ch12=0x{ta_4d.ch_union&3:X}/0x{tc_4d.ch_union&3:X} dur={a_dur12}f/{c_dur12}f reg12_sim={reg12_sim:.3f} c_max_rms={tc_4d.max_rms:.2f}",
        )

        # Q2 (0x60 bag, 0x5F coin), Q3 (0x61 orb), Q4 (0x6C fairy): play over active 0x26 BGM!
        # Verify exact live trigger hook, APU channel union, and audible RMS parity against ASM.
        for q_p5, prog_p5, pa_p5, sid_p5, p5_name in (
            (2, 23, 0xC128, 0x60, "P5 Q2 Gold Bag Tally (0x60)"),
            (2, 23, 0xC128, 0x5F, "P5 Q2 Gold Coin Tally (0x5F)"),
            (3, 3,  0xC16C, 0x61, "P5 Q3 Orb Place (0x61)"),
            (4, 3,  0xC16F, 0x6C, "P5 Q4 Fairy Pop (0x6C)"),
        ):
            ta = _capture_p5_qc_sfx(q_p5, prog_p5, pa_p5, sid_p5, 35, True)
            tc = _capture_p5_qc_sfx(q_p5, prog_p5, pa_p5, sid_p5, 35, False)
            rec.equiv(
                f"A3 {p5_name}: triggered live with matching APU channel mask & audible RMS",
                (ta.ch_union == tc.ch_union, ta.mean_rms > 3.0 and tc.mean_rms > 3.0),
                (True, True),
                f"ASM_ch=0x{ta.ch_union:X}(rms={ta.mean_rms:.2f}) C_ch=0x{tc.ch_union:X}(rms={tc.mean_rms:.2f})",
            )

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

    # -----------------------------------------------------------------------
    # A6. P8 Live Gameplay BGM Fade Transitions ($C03D) & Live Negative Control
    # -----------------------------------------------------------------------
    print("\n=== A6: P8 Live Gameplay BGM Fade Transitions ($C03D) & Live Negative Control ===")
    with rec.scenario("a6_p8_live_bgm_fades", mandatory=True, min_assertions=13):
        def _measure_game_over_fade(
            rom_path: Path, st_bytes: bytes, is_asm: bool, play_addr: int, fade_addr: int
        ) -> dict[str, Any]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                _clear_monsters(pb, layout, is_asm)
                if is_asm:
                    pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                    tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                    pb.memory[tbase + (pr - 1) * 32 + pc] = 0x19
                else:
                    pr = pb.memory[layout.addr("dungeon.player_row")]
                    pc = pb.memory[layout.addr("dungeon.player_col")]
                    pb.memory[layout.room_field_addr(0, "tiles") + (pr - 1) * 10 + pc] = 0x19
                hits_go = _register_sound_trigger_hook(pb, is_asm, play_addr, {0x25})
                _tap_pb(pb, "up", 5, 0)
                for _ in range(360):
                    pb.tick(1, False)
                    if hits_go:
                        break
                _deregister_sound_trigger_hook(pb, is_asm, play_addr)
                # Hold at a deterministic phase of 0x25 Game Over BGM (100f + 30f pre,
                # matching the original 320f post-lava-step phase) so both ASM and C
                # start the $04 fade on the exact same musical phrase!
                for _ in range(100):
                    pb.tick(1, False)
                pre = capture_audio_trace(pb, 30)
                hits = _register_sound_trigger_hook(pb, is_asm, play_addr, {0x0F, 0x2C})
                f0 = pb.frame_count
                pb.button_press("a")
                rms_l: list[float] = []
                rates: list[int] = []
                fsteps: list[int] = []
                for k in range(45):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    _, _, _, rms, _ = _sample_frame(pb)
                    rms_l.append(rms)
                    rates.append(pb.memory[0xC03D] if is_asm else pb.memory[fade_addr])
                    fsteps.append(pb.memory[0xD0DB] if is_asm else pb.memory[fade_addr + 2])
                _deregister_sound_trigger_hook(pb, is_asm, play_addr)
                guild_f = next((f - f0 for f, s in hits if s == 0x0F), -1)
                sil_frames = [i for i, r in enumerate(rms_l[: max(1, guild_f)]) if r <= 0.05]
                first_sil = sil_frames[0] if sil_frames else -1
                mid_rms = float(np.mean(rms_l[8:18]))
                early_rms = float(np.mean(rms_l[1:7]))
                return {
                    "rate_seen": max(rates) if rates else 0,
                    "max_fstep": max(fsteps) if fsteps else 0,
                    "pre_rms": round(pre.mean_rms, 2),
                    "early_rms": round(early_rms, 2),
                    "mid_rms": round(mid_rms, 2),
                    "first_sil": first_sil,
                    "sil_count": len(sil_frames),
                    "guild_f": guild_f,
                }
            finally:
                pb.stop(save=False)

        def _check_game_over_fade_ok(d: dict[str, Any]) -> bool:
            return (
                d["rate_seen"] == 0x04
                and d["max_fstep"] >= 4
                and d["pre_rms"] > 6.0
                and d["early_rms"] > 6.0
                and 1.5 < d["mid_rms"] < d["pre_rms"] * 0.85
                and 16 <= d["first_sil"] <= 23
                and d["sil_count"] >= 13
                and 33 <= d["guild_f"] <= 39
            )

        # A6-1. Title START ($04, Bank 0 $02E1) -> Guild (0x0F)
        def _measure_title_fade(rom_path: Path, is_asm: bool) -> dict[str, Any]:
            pb = _open_audio_pb(rom_path)
            try:
                hits_t = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x19})
                for _ in range(2500):
                    pb.tick(1, False)
                    if hits_t:
                        break
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                for _ in range(45):
                    pb.tick(1, False)
                hits_g = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x0F})
                f0 = pb.frame_count
                pb.button_press("start")
                fade_frames = 0
                max_fstep = 0
                rate_seen = 0
                bgp_vals: set[int] = set()
                for k in range(20):
                    if k == 4:
                        pb.button_release("start")
                    pb.tick(1, False)
                    r = pb.memory[0xC03D] if is_asm else pb.memory[c_fade_addr]
                    fs = pb.memory[0xD0DB] if is_asm else pb.memory[c_fade_addr + 2]
                    if r != 0:
                        fade_frames += 1
                        rate_seen = r
                    if fs > max_fstep:
                        max_fstep = fs
                    bgp_vals.add(pb.memory[0xFF47])
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                guild_f = next((f - f0 for f, s in hits_g if s == 0x0F), -1)
                return {
                    "rate_seen": rate_seen,
                    "fade_frames": fade_frames,
                    "max_fstep": max_fstep,
                    "guild_f": guild_f,
                    "bgp_ok": bgp_vals == {0xE4},
                }
            finally:
                pb.stop(save=False)

        a_tf = _measure_title_fade(th.ASM_ROM_PATH, True)
        c_tf = _measure_title_fade(th.C_ROM_PATH, False)
        rec.equiv(
            "A6-1 Live Title START ($04, $02E1) -> Guild (0x0F): rate=0x04, fstep 0->1 across LCD-off load, BGP=0xE4",
            (
                a_tf["rate_seen"] == 0x04 and c_tf["rate_seen"] == 0x04,
                a_tf["max_fstep"] >= 1 and c_tf["max_fstep"] >= 1,
                abs(a_tf["fade_frames"] - c_tf["fade_frames"]) <= 2,
                5 <= a_tf["guild_f"] <= 10 and 5 <= c_tf["guild_f"] <= 10,
                a_tf["bgp_ok"] and c_tf["bgp_ok"],
            ),
            (True, True, True, True, True),
            f"ASM={a_tf} | C={c_tf}",
        )

        # A6-2. Game Over Dismiss ($04, Bank 0 $0A2F) -> Guild (0x0F)
        a_gof = _measure_game_over_fade(th.ASM_ROM_PATH, asm_f1_st, True, c_play_addr, c_fade_addr)
        c_gof = _measure_game_over_fade(th.C_ROM_PATH, c_f1_st, False, c_play_addr, c_fade_addr)
        rec.equiv(
            "A6-2 Live Game Over Dismiss ($04, $0A2F) -> Guild (0x0F): progressive mid-fade attenuation & silence frame match ASM",
            (
                _check_game_over_fade_ok(a_gof),
                _check_game_over_fade_ok(c_gof),
                abs(a_gof["first_sil"] - c_gof["first_sil"]) <= 3,
                abs(a_gof["guild_f"] - c_gof["guild_f"]) <= 2,
            ),
            (True, True, True, True),
            f"ASM={a_gof} | C={c_gof}",
        )

        # A6-3. Stairs Lit -> Dark BGM Switch ($28, Bank 0 $0B94, F3 -> F4 seed 0x07BA)
        asm_f3_st = _save_dungeon_state(th.ASM_ROM_PATH, None, True, 1, 3, 0x07BA, 1)
        c_f3_st = _save_dungeon_state(th.C_ROM_PATH, layout, False, 1, 3, 0x07BA, 1)

        def _measure_stairs_fade(rom_path: Path, st_bytes: bytes, is_asm: bool) -> dict[str, Any]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                _clear_monsters(pb, layout, is_asm)
                if is_asm:
                    pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                    tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                    pb.memory[tbase + pr * 32 + pc] = 0x10
                else:
                    pr = pb.memory[layout.addr("dungeon.player_row")]
                    pc = pb.memory[layout.addr("dungeon.player_col")]
                    pb.memory[layout.room_field_addr(0, "tiles") + pr * 10 + pc] = 0x10
                hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x3F, 0x10})
                f0 = pb.frame_count
                pb.button_press("a")
                rate_seen = 0
                steps_seen: set[int] = set()
                fade_start = -1
                fade_end = -1
                for k in range(175):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    r = pb.memory[0xC03D] if is_asm else pb.memory[c_fade_addr]
                    fs = pb.memory[0xD0DB] if is_asm else pb.memory[c_fade_addr + 2]
                    if r == 0x28:
                        rate_seen = r
                        if fade_start < 0:
                            fade_start = k
                        steps_seen.add(fs)
                    elif fade_start >= 0 and fade_end < 0:
                        fade_end = k
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                sfx_f = next((f - f0 for f, s in hits if s == 0x3F), -1)
                dark_f = next((f - f0 for f, s in hits if s == 0x10), -1)
                return {
                    "rate_seen": rate_seen,
                    "steps": sorted(steps_seen),
                    "fade_dur": (fade_end - fade_start) if fade_end > fade_start >= 0 else -1,
                    "sfx_f": sfx_f,
                    "dark_f": dark_f,
                }
            finally:
                pb.stop(save=False)

        a_stf = _measure_stairs_fade(th.ASM_ROM_PATH, asm_f3_st, True)
        c_stf = _measure_stairs_fade(th.C_ROM_PATH, c_f3_st, False)
        rec.equiv(
            "A6-3 Live Stairs Lit->Dark BGM Switch ($28, $0B94): rate=0x28, fstep 0->1->2->3 over banner -> 0x10 Dark BGM",
            (
                a_stf["rate_seen"] == 0x28 and c_stf["rate_seen"] == 0x28,
                a_stf["steps"] == [0, 1, 2, 3] and c_stf["steps"] == [0, 1, 2, 3],
                125 <= a_stf["fade_dur"] <= 145 and 125 <= c_stf["fade_dur"] <= 145,
                a_stf["sfx_f"] >= 0 and c_stf["sfx_f"] >= 0,
                a_stf["dark_f"] > a_stf["sfx_f"] and c_stf["dark_f"] > c_stf["sfx_f"],
            ),
            (True, True, True, True, True),
            f"ASM={a_stf} | C={c_stf}",
        )

        # A6-4. Lethal Hole Fall ($28, Bank 0 $0D31, HP=4): full 5-step fade to silence during landing shake
        def _measure_hole_fade(rom_path: Path, st_bytes: bytes, is_asm: bool) -> dict[str, Any]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                _clear_monsters(pb, layout, is_asm)
                if is_asm:
                    pb.memory[0xC120] = 0x04
                    pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                    tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                    pb.memory[tbase + (pr - 1) * 32 + pc] = 0x0E
                else:
                    pb.memory[layout.addr("stats.hp")] = 4
                    pr = pb.memory[layout.addr("dungeon.player_row")]
                    pc = pb.memory[layout.addr("dungeon.player_col")]
                    pb.memory[layout.room_field_addr(0, "tiles") + (pr - 1) * 10 + pc] = 0x0E
                hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x42, 0x5C, 0x3C})
                f0 = pb.frame_count
                pb.button_press("up")
                fade_start = -1
                fade_end = -1
                rate_seen = 0
                steps_seen: set[int] = set()
                rms_l: list[float] = []
                for k in range(430):
                    if k == 4:
                        pb.button_release("up")
                    pb.tick(1, False)
                    r = pb.memory[0xC03D] if is_asm else pb.memory[c_fade_addr]
                    fs = pb.memory[0xD0DB] if is_asm else pb.memory[c_fade_addr + 2]
                    _, _, _, rms, _ = _sample_frame(pb)
                    rms_l.append(rms)
                    if r == 0x28:
                        rate_seen = r
                        if fade_start < 0:
                            fade_start = k
                        steps_seen.add(fs)
                    elif fade_start >= 0 and fade_end < 0:
                        fade_end = k
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                death_f = next((f - f0 for f, s in hits if s == 0x3C), -1)
                sil_after = (
                    [i for i in range(fade_end, min(len(rms_l), death_f)) if rms_l[i] <= 0.05]
                    if (fade_end > 0 and death_f > fade_end)
                    else []
                )
                return {
                    "rate_seen": rate_seen,
                    "fade_start": fade_start,
                    "fade_dur": (fade_end - fade_start) if fade_end > fade_start >= 0 else -1,
                    "steps": sorted(steps_seen),
                    "sil_count": len(sil_after),
                    "death_f": death_f,
                    "snds": [(f - f0, hex(s)) for f, s in hits],
                }
            finally:
                pb.stop(save=False)

        a_hf = _measure_hole_fade(th.ASM_ROM_PATH, asm_f1_st, True)
        c_hf = _measure_hole_fade(th.C_ROM_PATH, c_f1_st, False)
        rec.equiv(
            "A6-4 Live Lethal Hole Fall ($28, $0D31, HP=4): exact 5-step fade-out (~187f) -> silence before 0x3C death",
            (
                a_hf["rate_seen"] == 0x28 and c_hf["rate_seen"] == 0x28,
                a_hf["steps"] == [0, 1, 2, 3, 4] and c_hf["steps"] == [0, 1, 2, 3, 4],
                abs(a_hf["fade_start"] - c_hf["fade_start"]) <= 4,
                180 <= a_hf["fade_dur"] <= 194 and 180 <= c_hf["fade_dur"] <= 194,
                a_hf["sil_count"] >= 25 and c_hf["sil_count"] >= 25,
                abs(a_hf["death_f"] - c_hf["death_f"]) <= 5,
            ),
            (True, True, True, True, True, True),
            f"ASM={a_hf} | C={c_hf}",
        )

        # A6-5. Fairy Rescue Pre-Orbit ($20, Bank 1 $4220) & Post-Orbit ($10, Bank 1 $435B)
        asm_q4_st = _save_dungeon_state(th.ASM_ROM_PATH, None, True, 4, 1, 0x0105, 1)
        c_q4_st = _save_dungeon_state(th.C_ROM_PATH, layout, False, 4, 1, 0x0105, 1)

        def _measure_fairy_fades(rom_path: Path, st_bytes: bytes, is_asm: bool) -> dict[str, Any]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                _clear_monsters(pb, layout, is_asm)
                if is_asm:
                    pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                    tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                    pb.memory[tbase + (pr - 1) * 32 + pc] = 0x22
                    pb.memory[0xC140] = 0x14
                    pb.memory[0xC16F] = 0
                else:
                    pr = pb.memory[layout.addr("dungeon.player_row")]
                    pc = pb.memory[layout.addr("dungeon.player_col")]
                    pb.memory[layout.room_field_addr(0, "tiles") + (pr - 1) * 10 + pc] = 0x22
                    pb.memory[layout.addr("inventory")] = 0x14
                    pb.memory[layout.addr("dungeon.quest_progress")] = 0
                _tap_pb(pb, "a", 5, 22)
                _tap_pb(pb, "a", 5, 22)
                _tap_pb(pb, "a", 5, 22)
                _tap_pb(pb, "up", 5, 16)
                hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x6D, 0x1D, 0x17})
                pb.button_press("a")
                c3d_ev: list[tuple[int, int]] = []
                prev_r = 0
                rms_l: list[float] = []
                ch_l: list[int] = []
                for k in range(740):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    r = pb.memory[0xC03D] if is_asm else pb.memory[c_fade_addr]
                    if r != prev_r:
                        c3d_ev.append((k, r))
                        prev_r = r
                    ch, _, _, rms, _ = _sample_frame(pb)
                    rms_l.append(rms)
                    ch_l.append(ch)
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                pre_s = next((k for k, v in c3d_ev if v == 0x20), -1)
                pre_e = next((k for k, v in c3d_ev if k > pre_s and v == 0), -1) if pre_s >= 0 else -1
                post_s = next((k for k, v in c3d_ev if v == 0x10), -1)
                post_e = next((k for k, v in c3d_ev if k > post_s and v == 0), -1) if post_s >= 0 else -1
                pre_seg = rms_l[pre_s : pre_s + 170] if pre_s >= 0 else []
                pre_ch4_after_s1 = any((c & 8) != 0 for c in ch_l[pre_s + 40 : pre_s + 150]) if pre_s >= 0 else True
                pre_sil = [i for i, r in enumerate(pre_seg) if r <= 0.05]
                post_seg = rms_l[post_s : post_s + 95] if post_s >= 0 else []
                post_sil = [i for i, r in enumerate(post_seg) if r <= 0.05]
                return {
                    "pre_dur": (pre_e - pre_s) if pre_e > pre_s >= 0 else -1,
                    "pre_early": round(float(np.mean(pre_seg[35:65])), 2) if len(pre_seg) >= 150 else 0.0,
                    "pre_late": round(float(np.mean(pre_seg[115:145])), 2) if len(pre_seg) >= 150 else 0.0,
                    "pre_ch4_after_s1": pre_ch4_after_s1,
                    "pre_sil_first": pre_sil[0] if pre_sil else -1,
                    "pre_sil_cnt": len(pre_sil),
                    "post_dur": (post_e - post_s) if post_e > post_s >= 0 else -1,
                    "post_early": round(float(np.mean(post_seg[0:20])), 2) if len(post_seg) >= 80 else 0.0,
                    "post_mid": round(float(np.mean(post_seg[30:60])), 2) if len(post_seg) >= 80 else 0.0,
                    "post_sil_first": post_sil[0] if post_sil else -1,
                    "post_sil_cnt": len(post_sil),
                    "snd_ids": [hex(s) for _, s in hits],
                }
            finally:
                pb.stop(save=False)

        a_fr = _measure_fairy_fades(th.ASM_ROM_PATH, asm_q4_st, True)
        c_fr = _measure_fairy_fades(th.C_ROM_PATH, c_q4_st, False)
        rec.equiv(
            "A6-5a Live Fairy Rescue Pre-Orbit ($20, $4220): CH4 perc stop, progressive attenuation & exact silence (~+153f) match ASM",
            (
                145 <= a_fr["pre_dur"] <= 155 and 145 <= c_fr["pre_dur"] <= 155,
                (not a_fr["pre_ch4_after_s1"]) and (not c_fr["pre_ch4_after_s1"]),
                a_fr["pre_early"] > a_fr["pre_late"] > 0.5 and c_fr["pre_early"] > c_fr["pre_late"] > 0.5,
                abs(a_fr["pre_sil_first"] - c_fr["pre_sil_first"]) <= 4,
                a_fr["pre_sil_cnt"] >= 14 and c_fr["pre_sil_cnt"] >= 14,
            ),
            (True, True, True, True, True),
            f"ASM={a_fr} | C={c_fr}",
        )
        rec.equiv(
            "A6-5b Live Fairy Rescue Post-Orbit ($10, $435B): progressive attenuation & exact silence (+75f, ~22f) match ASM",
            (
                71 <= a_fr["post_dur"] <= 79 and 71 <= c_fr["post_dur"] <= 79,
                a_fr["post_early"] > a_fr["post_mid"] > 0.5 and c_fr["post_early"] > c_fr["post_mid"] > 0.5,
                abs(a_fr["post_sil_first"] - c_fr["post_sil_first"]) <= 3,
                a_fr["post_sil_cnt"] >= 18 and c_fr["post_sil_cnt"] >= 18,
            ),
            (True, True, True, True),
            f"ASM={a_fr} | C={c_fr}",
        )

        # A6-6. Orb Scan Popup Dismiss ($10, Bank 1 $44F9) -> 32f fade -> 0x15 Dungeon BGM Resume
        def _measure_orb_dismiss_fade(rom_path: Path, st_bytes: bytes, is_asm: bool) -> dict[str, Any]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                _clear_monsters(pb, layout, is_asm)
                if is_asm:
                    pb.memory[0xC140] = 0x07
                else:
                    pb.memory[layout.addr("inventory")] = 0x07
                _tap_pb(pb, "a", 5, 22)
                _tap_pb(pb, "a", 5, 22)
                _tap_pb(pb, "a", 5, 50)
                hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x15})
                f0 = pb.frame_count
                pb.button_press("a")
                fade_start = -1
                fade_end = -1
                steps_seen: set[int] = set()
                rms_l: list[float] = []
                for k in range(45):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    r = pb.memory[0xC03D] if is_asm else pb.memory[c_fade_addr]
                    fs = pb.memory[0xD0DB] if is_asm else pb.memory[c_fade_addr + 2]
                    _, _, _, rms, _ = _sample_frame(pb)
                    rms_l.append(rms)
                    if r == 0x10:
                        if fade_start < 0:
                            fade_start = k
                        steps_seen.add(fs)
                    elif fade_start >= 0 and fade_end < 0:
                        fade_end = k
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                res_f = next((f - f0 for f, s in hits if s == 0x15), -1)
                fade_seg = rms_l[fade_start:fade_end] if fade_end > fade_start >= 0 else []
                sil_cnt = sum(1 for r in fade_seg[-8:] if r <= 0.05) if len(fade_seg) >= 8 else 0
                return {
                    "fade_dur": (fade_end - fade_start) if fade_end > fade_start >= 0 else -1,
                    "steps": sorted(steps_seen),
                    "early_rms": round(float(np.mean(fade_seg[:12])), 2) if len(fade_seg) >= 24 else 0.0,
                    "tail_sil": sil_cnt,
                    "resume_f": res_f,
                }
            finally:
                pb.stop(save=False)

        a_odf = _measure_orb_dismiss_fade(th.ASM_ROM_PATH, asm_f1_st, True)
        c_odf = _measure_orb_dismiss_fade(th.C_ROM_PATH, c_f1_st, False)
        rec.equiv(
            "A6-6 Live Orb Scan Popup Dismiss ($10, $44F9): 31-32f fstep 0->1->2 fade to silence -> 0x15 resume matches ASM",
            (
                29 <= a_odf["fade_dur"] <= 35 and 29 <= c_odf["fade_dur"] <= 35,
                abs(a_odf["fade_dur"] - c_odf["fade_dur"]) <= 3,
                a_odf["steps"] == [0, 1, 2] and c_odf["steps"] == [0, 1, 2],
                a_odf["early_rms"] > 2.0 and c_odf["early_rms"] > 2.0,
                a_odf["tail_sil"] >= 2 and c_odf["tail_sil"] >= 2,
                a_odf["resume_f"] >= 30 and c_odf["resume_f"] >= 30,
            ),
            (True, True, True, True, True, True),
            f"ASM={a_odf} | C={c_odf}",
        )

        # A6-6b. Poisoned (HP 3->2) + Buffed (5->4) Orb Scan Dismiss: exact HUD HP/poison/buff VRAM + 0x6E low-HP chime
        def _measure_orb_dismiss_poison_buff(rom_path: Path, st_bytes: bytes, is_asm: bool) -> dict[str, Any]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                _clear_monsters(pb, layout, is_asm)
                if is_asm:
                    pb.memory[0xC140] = 0x07  # Orb
                    pb.memory[0xC120] = 0x03  # HP=3 -> drops to 2 on poison tick
                    pb.memory[0xC131] = 0x04  # poison_turns=4 -> 3
                    pb.memory[0xC12B] = 0x01
                    pb.memory[0xC14B] = 0x08  # Attack buff
                    pb.memory[0xC14C] = 0x05  # buff_turns=5 -> 4
                else:
                    pb.memory[layout.addr("inventory")] = 0x07
                    pb.memory[layout.addr("stats.hp")] = 3
                    pb.memory[layout.addr("combat.poison_turns")] = 4
                    pb.memory[layout.addr("combat.active_buff")] = 0x08
                    pb.memory[layout.addr("combat.buff_turns")] = 5
                _tap_pb(pb, "a", 5, 22)
                _tap_pb(pb, "a", 5, 22)
                _tap_pb(pb, "a", 5, 50)
                hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x15, 0x6E})
                f0 = pb.frame_count
                pb.button_press("a")
                for k in range(55):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                hud_hp = [pb.memory[0x9A02], pb.memory[0x9A03]]
                hud_ctr = [pb.memory[0x9A0A], pb.memory[0x9A0B], pb.memory[0x9A2A], pb.memory[0x9A2B], pb.memory[0x9A2C]]
                hud_buf = [pb.memory[0x9A0D], pb.memory[0x9A0E], pb.memory[0x9A0F], pb.memory[0x9A2D], pb.memory[0x9A2E], pb.memory[0x9A2F]]
                return {
                    "snds": [(f - f0, hex(s)) for f, s in hits],
                    "hud_hp": hud_hp,
                    "hud_ctr": hud_ctr,
                    "hud_buf": hud_buf,
                }
            finally:
                pb.stop(save=False)

        a_opb = _measure_orb_dismiss_poison_buff(th.ASM_ROM_PATH, asm_f1_st, True)
        c_opb = _measure_orb_dismiss_poison_buff(th.C_ROM_PATH, c_f1_st, False)
        rec.equiv(
            "A6-6b Live Orb Scan Dismiss (poisoned HP 3->2 + buffed 5->4): HUD HP/poison/buff VRAM & 0x15+0x6E chime match ASM",
            (
                [s for _, s in a_opb["snds"]] == ["0x15", "0x6e"],
                [s for _, s in c_opb["snds"]] == ["0x15", "0x6e"],
                a_opb["hud_hp"] == c_opb["hud_hp"] == [0x00, 0xA0],
                a_opb["hud_ctr"] == c_opb["hud_ctr"],
                a_opb["hud_buf"] == c_opb["hud_buf"],
            ),
            (True, True, True, True, True),
            f"ASM={a_opb} | C={c_opb}",
        )

        # A6-6c. Orb Scan Dismiss -> P1 Monster Counterattack Handoff (adjacent M0 attacks + non-adjacent M1 steps):
        #        Verifies exact 0x15 -> 0x3B -> 0x6A sequence, M1 stays at pre-turn X during M0 windup, and 0 OAM ghosting!
        def _measure_orb_dismiss_p1_handoff(rom_path: Path, st_bytes: bytes, is_asm: bool) -> dict[str, Any]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                if is_asm:
                    # Keep slot 0 (Tarantula) and clone it into slot 1; clear others
                    orig_m0 = bytes(pb.memory[0xC5C0 + i] for i in range(16))
                    _clear_monsters(pb, None, True)
                    pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                    occ1 = pb.memory[0x2059 + 2] | (pb.memory[0x2059 + 3] << 8)
                    pb.memory[0xC120] = 0x20
                    pb.memory[0xC124] = 0x20
                    pb.memory[0xC122] = 0x01
                    pb.memory[0xC12A] = 0x01
                    pb.memory[0xC140] = 0x07  # Orb
                    # Slot 0: adjacent north (pr-1, pc) -> attacks player
                    for i, b in enumerate(orig_m0):
                        pb.memory[0xC5C0 + i] = b
                    pb.memory[0xC5C0 + 1] = 1
                    pb.memory[0xC5C0 + 2] = pr - 1
                    pb.memory[0xC5C0 + 3] = pc
                    pb.memory[0xC5C0 + 6] = 0x20
                    pb.memory[0xC5C0 + 7] = 0x02  # small hit -> 0x6A
                    pb.memory[0xC5C0 + 8] = 0x00
                    pb.memory[0xC5C0 + 9] = 0x00
                    pb.memory[occ1 + (pr - 1) * 32 + pc] = 2
                    # Slot 1: non-adjacent east (pr, pc+2) -> steps toward player after slot 0
                    for i, b in enumerate(orig_m0):
                        pb.memory[0xC5D0 + i] = b
                    pb.memory[0xC5D0 + 1] = 1
                    pb.memory[0xC5D0 + 2] = pr
                    pb.memory[0xC5D0 + 3] = pc + 2
                    pb.memory[0xC5D0 + 6] = 0x20
                    pb.memory[0xC5D0 + 7] = 0x02
                    pb.memory[0xC5D0 + 8] = 0x00
                    pb.memory[0xC5D0 + 9] = 0x00
                    pb.memory[occ1 + pr * 32 + (pc + 2)] = 3
                else:
                    orig_m0 = bytes(pb.memory[layout.monster_field_addr(0, "class_id") + i] for i in range(layout.monster_stride))
                    _clear_monsters(pb, layout, False)
                    pr = pb.memory[layout.addr("dungeon.player_row")]
                    pc = pb.memory[layout.addr("dungeon.player_col")]
                    pb.memory[layout.addr("stats.hp")] = 20
                    pb.memory[layout.addr("stats.max_hp")] = 20
                    pb.memory[layout.addr("stats.defense")] = 1
                    pb.memory[layout.addr("inventory")] = 0x07
                    for slot, (mr, mc) in ((0, (pr - 1, pc)), (1, (pr, pc + 2))):
                        base = layout.monster_field_addr(slot, "class_id")
                        for i, b in enumerate(orig_m0):
                            pb.memory[base + i] = b
                        pb.memory[layout.monster_field_addr(slot, "room_id")] = 1
                        pb.memory[layout.monster_field_addr(slot, "row")] = mr
                        pb.memory[layout.monster_field_addr(slot, "col")] = mc
                        pb.memory[layout.monster_field_addr(slot, "hp")] = 20
                        pb.memory[layout.monster_field_addr(slot, "attack")] = 2
                        pb.memory[layout.monster_field_addr(slot, "combat_table")] = 0
                m1_y = pr * 16 + 16
                m1_pre_x = (pc + 2) * 16 + 8
                # Open item menu -> USE -> Orb (reloads room with updated M0/M1 sprites!)
                _tap_pb(pb, "a", 5, 22)
                _tap_pb(pb, "a", 5, 22)
                _tap_pb(pb, "a", 5, 50)
                hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x15, 0x3B, 0x6A})
                f0 = pb.frame_count
                pb.button_press("a")
                oam_at_3b: list[tuple[int, int]] = []
                saw_3b_f = -1
                for k in range(180):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    if saw_3b_f < 0 and any(s == 0x3B for _, s in hits):
                        saw_3b_f = k
                    if saw_3b_f >= 0 and k == saw_3b_f + 4:
                        oam_at_3b = [
                            (pb.memory[0xFE00 + si * 4], pb.memory[0xFE01 + si * 4])
                            for si in range(40)
                            if pb.memory[0xFE00 + si * 4] != 0
                        ]
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                m1_post_row = pb.memory[0xC5D0 + 2] if is_asm else pb.memory[layout.monster_field_addr(1, "row")]
                m1_post_col = pb.memory[0xC5D0 + 3] if is_asm else pb.memory[layout.monster_field_addr(1, "col")]
                m1_post_y = m1_post_row * 16 + 16
                m1_post_x = m1_post_col * 16 + 8
                oam_post = [
                    (pb.memory[0xFE00 + si * 4], pb.memory[0xFE01 + si * 4])
                    for si in range(40)
                    if pb.memory[0xFE00 + si * 4] != 0
                ]
                m1_at_3b_pre = sorted({x for y, x in oam_at_3b if y == m1_y and m1_pre_x <= x <= m1_pre_x + 8})
                m1_at_3b_post = sorted({x for y, x in oam_at_3b if y == m1_post_y and m1_post_x <= x <= m1_post_x + 8})
                m1_post_at_post = sorted({x for y, x in oam_post if y == m1_post_y and m1_post_x <= x <= m1_post_x + 8})
                m1_post_at_pre = sorted({x for y, x in oam_post if y == m1_y and m1_pre_x <= x <= m1_pre_x + 8})
                return {
                    "snd_seq": [hex(s) for _, s in hits],
                    "m1_pre_rc": (pr, pc + 2),
                    "m1_post_rc": (m1_post_row, m1_post_col),
                    "m1_at_3b_pre": m1_at_3b_pre,
                    "m1_at_3b_post": m1_at_3b_post,
                    "m1_post_at_post": m1_post_at_post,
                    "m1_post_at_pre": m1_post_at_pre,
                    "fade_to_3b_f": saw_3b_f,
                }
            finally:
                pb.stop(save=False)

        a_op1 = _measure_orb_dismiss_p1_handoff(th.ASM_ROM_PATH, asm_f1_st, True)
        c_op1 = _measure_orb_dismiss_p1_handoff(th.C_ROM_PATH, c_f1_st, False)
        rec.equiv(
            "A6-6c Live Orb Scan Dismiss -> P1 Counterattack: 0x15->0x3B->0x6A, M1 holds pre-turn pos during M0 swing then moves, 0 ghost OAM",
            (
                a_op1["snd_seq"] == ["0x15", "0x3b", "0x6a"],
                c_op1["snd_seq"] == ["0x15", "0x3b", "0x6a"],
                a_op1["m1_post_rc"] == c_op1["m1_post_rc"] and a_op1["m1_post_rc"] != a_op1["m1_pre_rc"],
                len(a_op1["m1_at_3b_pre"]) == 2 and a_op1["m1_at_3b_pre"] == c_op1["m1_at_3b_pre"],
                a_op1["m1_at_3b_post"] == [] and c_op1["m1_at_3b_post"] == [],
                len(a_op1["m1_post_at_post"]) == 2 and a_op1["m1_post_at_post"] == c_op1["m1_post_at_post"],
                a_op1["m1_post_at_pre"] == [] and c_op1["m1_post_at_pre"] == [],
            ),
            (True, True, True, True, True, True, True),
            f"ASM={a_op1} | C={c_op1}",
        )

        # A6-7. Live ASM vs C Quest Clear Result Certificate ($09B8): YES (0x35 -> Guild, no fade)
        #       vs NO (P8 Site #8 $C03D=$18 + 28f white fade -> 0x00 Stop All -> Title)
        c_end_anim_addr = syms["_g_end_anim"]

        def _verify_qc_result_fades(rom_path: Path, st_bytes: bytes, is_asm: bool) -> dict[str, Any]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                if is_asm:
                    _clear_monsters(pb, None, True)
                    pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                    tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                    pb.memory[0xC103] = 2
                    pb.memory[0xC16A] = 3
                    pb.memory[0xD201] = 2
                    pb.memory[0xD202] = 3
                    pb.memory[0xD203] = 4
                    pb.memory[tbase + pr * 32 + pc] = 0x11
                else:
                    _clear_monsters(pb, layout, False)
                    rid = pb.memory[layout.addr("dungeon.active_room")]
                    pr = pb.memory[layout.addr("dungeon.player_row")]
                    pc = pb.memory[layout.addr("dungeon.player_col")]
                    croom = layout.room_field_addr(rid - 1, "tiles")
                    pb.memory[layout.addr("dungeon.quest_complete")] = 1
                    pb.memory[layout.addr("dungeon.quest_progress")] = 3
                    pb.memory[croom + pr * 10 + pc] = 0x11
                _tap_pb(pb, "a", 5, 10)
                for _ in range(1200):
                    pb.tick(1, False)
                    if is_asm:
                        if pb.memory[0xC008] == 9 and pb.memory[0xC009] == 4:
                            break
                    else:
                        if pb.memory[layout.addr("dungeon.run_outcome")] == 2 and pb.memory[layout.anim_active_addr] == 0:
                            break
                pb.tick(45, False)
                _tap_pb(pb, "a", 5, 10)
                for _ in range(300):
                    pb.tick(1, False)
                    if is_asm:
                        if pb.memory[0xC008] == 9 and pb.memory[0xC009] == 6:
                            break
                    else:
                        if pb.memory[c_end_anim_addr + 1] == 3:
                            break
                pb.tick(20, False)
                buf96 = io.BytesIO()
                pb.save_state(buf96)
                st96 = buf96.getvalue()
                # YES ($C02B==0 -> 0x35 Confirm, NO $C03D fade -> Guild)
                hits_y = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x35})
                _tap_pb(pb, "a", 5, 25)
                yes_fade = pb.memory[0xC03D] if is_asm else pb.memory[c_fade_addr]
                yes_guild = (pb.memory[0xC008] == 4) if is_asm else (pb.memory[layout.addr("scene")] == 1)
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                # NO ($C02B==1 -> P8 Site #8 $C03D=$18 + 28f white fade -> 0x00 Stop All -> Title)
                pb.load_state(io.BytesIO(st96))
                _tap_pb(pb, "right", 5, 15)
                hits_n = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x00})
                pb.button_press("a")
                no_rate = 0
                no_bgp_zero = False
                for k in range(48):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    cur_r = pb.memory[0xC03D] if is_asm else pb.memory[c_fade_addr]
                    if cur_r == 0x18:
                        no_rate = 0x18
                    if pb.memory[0xFF47] == 0x00:
                        no_bgp_zero = True
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                return {
                    "yes_0x35": any(s == 0x35 for _, s in hits_y),
                    "yes_no_fade": yes_fade == 0 and yes_guild,
                    "no_rate": no_rate,
                    "no_white_fade": no_bgp_zero,
                    "no_stop_all": any(s == 0x00 for _, s in hits_n),
                }
            finally:
                pb.stop(save=False)

        qc_asm_info = _verify_qc_result_fades(th.ASM_ROM_PATH, asm_f1_st, True)
        qc_c_info = _verify_qc_result_fades(th.C_ROM_PATH, c_f1_st, False)
        rec.equiv(
            "A6-7 Live ASM vs C P6 Result Certificate ($09B8): YES plays 0x35->Guild (no fade); NO triggers $C03D=0x18 + white fade->0x00",
            (
                qc_asm_info == qc_c_info,
                qc_c_info["yes_0x35"],
                qc_c_info["yes_no_fade"],
                qc_c_info["no_rate"] == 0x18,
                qc_c_info["no_white_fade"],
                qc_c_info["no_stop_all"],
            ),
            (True, True, True, True, True, True),
            f"ASM={qc_asm_info} | C={qc_c_info}",
        )

        # A6-8 & A6-9: Live ASM vs C P6 Shrine (0x23/0x62) & Master Ending / Staff Roll
        #              (0x22 Ending BGM, P8 Site #9 $C03D=$30, P8 Site #10 $C03D=$23, 0x18 Fin!)
        def _verify_p6_master_ending_audio(rom_path: Path, st_bytes: bytes, is_asm: bool) -> dict[str, Any]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                if is_asm:
                    _clear_monsters(pb, None, True)
                    pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                    tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                    pb.memory[0xC101] = 4
                    pb.memory[0xC102] = 10
                    for i in range(3):
                        pb.memory[0xC160 + i] = 11
                    pb.memory[0xC103] = 2
                    pb.memory[0xC16F] = 3
                    pb.memory[tbase + pr * 32 + pc] = 0x11
                else:
                    _clear_monsters(pb, layout, False)
                    rid = pb.memory[layout.addr("dungeon.active_room")]
                    pr = pb.memory[layout.addr("dungeon.player_row")]
                    pc = pb.memory[layout.addr("dungeon.player_col")]
                    croom = layout.room_field_addr(rid - 1, "tiles")
                    pb.memory[layout.addr("quest.quest_type")] = 4
                    pb.memory[layout.addr("quest.quest_level")] = 10
                    for i in range(3):
                        pb.memory[layout.addr("quest.unlocked_level") + i] = 11
                    pb.memory[layout.addr("dungeon.quest_complete")] = 1
                    pb.memory[layout.addr("dungeon.quest_progress")] = 3
                    pb.memory[croom + pr * 10 + pc] = 0x11

                hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x2B, 0x23, 0x62, 0x22, 0x18})
                _tap_pb(pb, "a", 5, 10)
                for _ in range(1100):
                    pb.tick(1, False)
                    if is_asm:
                        if pb.memory[0xC008] == 9 and pb.memory[0xC009] == 4:
                            break
                    else:
                        if pb.memory[layout.addr("dungeon.run_outcome")] == 2 and pb.memory[layout.anim_active_addr] == 0:
                            break
                pb.tick(8, False)
                # A -> Cert -> A -> Crest -> A -> Shrine -> wait for flash -> A -> Ending!
                _tap_pb(pb, "a", 5, 70)
                _tap_pb(pb, "a", 5, 15)
                _tap_pb(pb, "a", 5, 110)
                _tap_pb(pb, "a", 5, 2)
                seen_rates: set[int] = set()
                for _ in range(8600):
                    pb.tick(1, False)
                    r = pb.memory[0xC03D] if is_asm else pb.memory[c_fade_addr]
                    if r in (0x30, 0x23):
                        seen_rates.add(r)
                    if is_asm:
                        if pb.memory[0xC008] == 11 and pb.memory[0xC009] == 9:
                            break
                    else:
                        if pb.memory[c_end_anim_addr + 1] == 20:
                            break
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                ordered = []
                for _, sid in hits:
                    if not ordered or ordered[-1] != sid:
                        ordered.append(sid)
                return {
                    "snd_seq": [hex(s) for s in ordered],
                    "fade_0x30": 0x30 in seen_rates,
                    "fade_0x23": 0x23 in seen_rates,
                }
            finally:
                pb.stop(save=False)

        a_me = _verify_p6_master_ending_audio(th.ASM_ROM_PATH, asm_f1_st, True)
        c_me = _verify_p6_master_ending_audio(th.C_ROM_PATH, c_f1_st, False)
        rec.equiv(
            "A6-8 Live ASM vs C P6 Master Ending Audio & Fades (#9 $30, #10 $23): 0x2B->0x23->0x62->0x22->0x18 exact match",
            (
                a_me["snd_seq"] == ["0x2b", "0x23", "0x62", "0x22", "0x18"],
                c_me["snd_seq"] == ["0x2b", "0x23", "0x62", "0x22", "0x18"],
                a_me["fade_0x30"] and c_me["fade_0x30"],
                a_me["fade_0x23"] and c_me["fade_0x23"],
            ),
            (True, True, True, True),
            f"ASM={a_me} | C={c_me}",
        )

        # A6-9. P4-Coupled Title Intro Accent (0x2E, Bank 0 $1F96), Title BGM (0x19 @ $C039=$0080)
        #       & Attract-Mode Continuous BGM -> 0x00 Stop-All on Konami Logo Loop
        c_intro_addr = syms["_g_intro_anim"]

        def _capture_p4_intro_audio(rom_path: Path, is_asm: bool) -> tuple[AudioTrace, dict[str, Any]]:
            pb = _open_audio_pb(rom_path)
            try:
                hits = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x00, 0x19, 0x2E})
                tr_2e: AudioTrace | None = None
                attract_rms: list[float] = []
                in_attract = False
                saw_loop_stop = False
                for _ in range(3700):
                    pb.tick(1, False)
                    if tr_2e is None and any(s == 0x2E for _, s in hits):
                        tr_2e = capture_audio_trace(pb, 30)
                    if is_asm:
                        if pb.memory[0xC008] == 2 and pb.memory[0xC009] == 1:
                            in_attract = True
                        elif in_attract and pb.memory[0xC008] == 0 and pb.memory[0xC009] == 1:
                            saw_loop_stop = any(s == 0x00 for f, s in hits if f > 1500)
                            break
                    else:
                        if pb.memory[c_intro_addr] == 1 and pb.memory[c_intro_addr + 1] == 6:
                            in_attract = True
                        elif in_attract and pb.memory[c_intro_addr + 1] == 1:
                            saw_loop_stop = any(s == 0x00 for f, s in hits if f > 1500)
                            break
                    if in_attract and len(attract_rms) < 120:
                        _, _, _, rms, _ = _sample_frame(pb)
                        attract_rms.append(rms)
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                assert tr_2e is not None, f"Did not capture 0x2E Title intro accent on {rom_path.name}"
                seq = []
                for _, s in hits:
                    if not seq or seq[-1] != s:
                        seq.append(s)
                return tr_2e, {
                    "seq": [hex(x) for x in seq],
                    "attract_mean_rms": round(float(np.mean(attract_rms)) if attract_rms else 0.0, 2),
                    "saw_loop_stop": saw_loop_stop,
                }
            finally:
                pb.stop(save=False)

        a_2e, a_p4m = _capture_p4_intro_audio(th.ASM_ROM_PATH, True)
        c_2e, c_p4m = _capture_p4_intro_audio(th.C_ROM_PATH, False)
        ok_2e, m_2e = compare_sfx_traces(a_2e, c_2e)
        rec.equiv(
            "A6-9a P4 Title Intro Accent SFX (0x2E, Bank 0 $1F96): CH4 noise register & waveform parity vs ASM",
            ok_2e,
            True,
            str(m_2e),
        )
        rec.equiv(
            "A6-9b P4 Full Boot->Title->Attract->Konami Audio Sequence (0x00->0x2E->0x19->0x00) & Attract BGM continuity",
            (
                a_p4m["seq"] == ["0x0", "0x2e", "0x19", "0x0"],
                c_p4m["seq"] == ["0x0", "0x2e", "0x19", "0x0"],
                a_p4m["attract_mean_rms"] > 2.0 and c_p4m["attract_mean_rms"] > 2.0,
                a_p4m["saw_loop_stop"] and c_p4m["saw_loop_stop"],
            ),
            (True, True, True, True),
            f"ASM={a_p4m} | C={c_p4m}",
        )

        # A6-NC. Mandatory Live Disposable-ROM Negative Control (`audio_mut_disable_live_fade`):
        # Replacing `gb_sound_fade_out(0x04u)` on Game Over dismiss with a direct `SND_STOP_BGM`
        # cut (0x2C) MUST FAIL `_check_game_over_fade_ok()` (instant silence, zero mid-fade RMS)!
        with tempfile.TemporaryDirectory(prefix="cn_aud_mut_fade_") as td:
            mut_fade_rom, mut_play_a, mut_fade_a = _build_mutated_fade_rom(Path(td))
            mut_f1_st = _save_dungeon_state(mut_fade_rom, layout, False, 1, 1, 0x0105, 1)
            mut_gof = _measure_game_over_fade(mut_fade_rom, mut_f1_st, False, mut_play_a, mut_fade_a)
            mut_ok = _check_game_over_fade_ok(mut_gof)
            rec.exact(
                "A6-NC Disposable-ROM (`audio_mut_disable_live_fade`: fade_out->0x2C direct cut) FAILS live Game Over fade detector",
                (mut_ok, mut_gof["rate_seen"] == 0, mut_gof["first_sil"] <= 3, mut_gof["mid_rms"] <= 0.05),
                (False, True, True, True),
                str(mut_gof),
            )

    # -----------------------------------------------------------------------
    # A7. P7 Final Cutscene Audio Parity Sweep (Waveform + APU-Timeline + NCs)
    # -----------------------------------------------------------------------
    print("\n=== A7: P7 Final Cutscene Audio Parity Sweep (Waveform + APU-Timeline + NCs) ===")
    with rec.scenario("a7_p7_cutscene_audio_sweep", mandatory=True, min_assertions=26):
        # A7-1a. Fairy Rescue BGM (0x1D, Bank 1 $42A7) — 115f pure un-faded orbit capture
        def _setup_fairy_key(pb: PyBoy, is_asm: bool, *, keep_monster: bool, mute: bool) -> None:
            if mute:
                _mute_bgm_via_pause(pb)
            if not keep_monster:
                _clear_monsters(pb, layout, is_asm)
            if is_asm:
                pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                pb.memory[tbase + (pr - 1) * 32 + pc] = 0x22
                pb.memory[0xC140] = 0x14
                pb.memory[0xC16F] = 0
                if keep_monster:
                    # Ensure at least 1 active monster in room 1 (away from cage) for 0x67 vanish
                    pb.memory[0xC5C0 + 0] = 2
                    pb.memory[0xC5C0 + 1] = 1
                    pb.memory[0xC5C0 + 2] = 1
                    pb.memory[0xC5C0 + 3] = 1
                    pb.memory[0xC5C0 + 6] = 10
            else:
                pr = pb.memory[layout.addr("dungeon.player_row")]
                pc = pb.memory[layout.addr("dungeon.player_col")]
                pb.memory[layout.room_field_addr(0, "tiles") + (pr - 1) * 10 + pc] = 0x22
                pb.memory[layout.addr("inventory")] = 0x14
                pb.memory[layout.addr("dungeon.quest_progress")] = 0
                if keep_monster:
                    pb.memory[layout.monster_field_addr(0, "class_id")] = 2
                    pb.memory[layout.monster_field_addr(0, "room_id")] = 1
                    pb.memory[layout.monster_field_addr(0, "row")] = 1
                    pb.memory[layout.monster_field_addr(0, "col")] = 1
                    pb.memory[layout.monster_field_addr(0, "hp")] = 10
            _tap_pb(pb, "a", 5, 22)
            _tap_pb(pb, "a", 5, 22)
            _tap_pb(pb, "a", 5, 22)
            _tap_pb(pb, "up", 5, 16)

        a_1d, _ = _capture_on_hook(
            th.ASM_ROM_PATH, asm_q4_st, True, c_play_addr, {0x1D},
            lambda pb: _setup_fairy_key(pb, True, keep_monster=False, mute=False),
            "a", 115, max_wait=500,
        )
        c_1d, _ = _capture_on_hook(
            th.C_ROM_PATH, c_q4_st, False, c_play_addr, {0x1D},
            lambda pb: _setup_fairy_key(pb, False, keep_monster=False, mute=False),
            "a", 115, max_wait=500,
        )
        ok_1d, m_1d = compare_bgm_traces(a_1d, c_1d)
        rec.equiv("A7-1a Fairy Rescue BGM (0x1D): 64Hz tempo, channels & waveform match ASM", ok_1d, True, str(m_1d))

        # A7-1b. Fairy Monster Vanish Poof SFX (0x67, Bank 1 $425F) — BGM muted, isolated
        a_67, _ = _capture_on_hook(
            th.ASM_ROM_PATH, asm_q4_st, True, c_play_addr, {0x67},
            lambda pb: _setup_fairy_key(pb, True, keep_monster=True, mute=True),
            "a", 40, max_wait=400,
        )
        c_67, _ = _capture_on_hook(
            th.C_ROM_PATH, c_q4_st, False, c_play_addr, {0x67},
            lambda pb: _setup_fairy_key(pb, False, keep_monster=True, mute=True),
            "a", 40, max_wait=400,
        )
        ok_67, m_67 = compare_sfx_traces(a_67, c_67)
        rec.equiv("A7-1b Fairy Monster Vanish SFX (0x67): channel, duration, reg-sig & waveform match ASM", ok_67, True, str(m_67))

        # Helper to prepare an All-4 Q4 Clear at level L (6..10) on ASM or C
        def _prep_all4_q4(pb: PyBoy, is_asm: bool, level: int) -> None:
            _clear_monsters(pb, layout, is_asm)
            if is_asm:
                pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                pb.memory[0xC101] = 4
                pb.memory[0xC102] = level
                for i in range(3):
                    pb.memory[0xC160 + i] = level + 1
                pb.memory[0xC103] = 2
                pb.memory[0xC16F] = 3
                pb.memory[tbase + pr * 32 + pc] = 0x11
            else:
                rid = pb.memory[layout.addr("dungeon.active_room")]
                pr = pb.memory[layout.addr("dungeon.player_row")]
                pc = pb.memory[layout.addr("dungeon.player_col")]
                croom = layout.room_field_addr(rid - 1, "tiles")
                pb.memory[layout.addr("quest.quest_type")] = 4
                pb.memory[layout.addr("quest.quest_level")] = level
                for i in range(3):
                    pb.memory[layout.addr("quest.unlocked_level") + i] = level + 1
                pb.memory[layout.addr("dungeon.quest_complete")] = 1
                pb.memory[layout.addr("dungeon.quest_progress")] = 3
                pb.memory[croom + pr * 10 + pc] = 0x11

        # A7-2a..2c. Single live All-4 L6 clear capturing 0x27 (Sky Fanfare), 0x24 (L6 Cert), & 0x62 (Crest Shrine)
        def _capture_l6_all4_suite(rom_path: Path, st_bytes: bytes, is_asm: bool) -> dict[str, AudioTrace]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                _prep_all4_q4(pb, is_asm, 6)
                out: dict[str, AudioTrace] = {}
                # 1. Capture 0x27 L6 Sky Fanfare (180f from hook onset)
                h27 = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x27})
                pb.button_press("a")
                for k in range(350):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    if h27:
                        break
                if not h27:
                    raise RuntimeError(f"Did not observe 0x27 L6 Sky Fanfare on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                out["0x27"] = capture_audio_trace(pb, 180)
                # 2. Advance to settled Quest Clear -> press A -> capture 0x24 L6 Cert Fanfare (240f)
                for _ in range(1100):
                    pb.tick(1, False)
                    if is_asm:
                        if pb.memory[0xC008] == 9 and pb.memory[0xC009] == 4:
                            break
                    else:
                        if pb.memory[layout.addr("dungeon.run_outcome")] == 2 and pb.memory[layout.anim_active_addr] == 0:
                            break
                pb.tick(15, False)
                h24 = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x24})
                pb.button_press("a")
                for k in range(120):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    if h24:
                        break
                if not h24:
                    raise RuntimeError(f"Did not observe 0x24 L6 Cert Fanfare on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                out["0x24"] = capture_audio_trace(pb, 240)
                # 3. Fast-fade 0x24 to total silence so Crest Shrine 0x62 SFX is 100% isolated!
                if is_asm:
                    pb.memory[0xC03D] = 1
                else:
                    pb.memory[c_fade_addr] = 1
                pb.tick(20, False)
                # A (Cert -> Crest Presentation) -> A (Crest Presentation -> Crest Shrine -> 0x62!)
                _tap_pb(pb, "a", 5, 20)
                h62 = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x62})
                pb.button_press("a")
                for k in range(160):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    if h62:
                        break
                if not h62:
                    raise RuntimeError(f"Did not observe 0x62 Crest Shrine SFX on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                out["0x62"] = capture_audio_trace(pb, 45)
                return out
            finally:
                pb.stop(save=False)

        a_l6 = _capture_l6_all4_suite(th.ASM_ROM_PATH, asm_f1_st, True)
        c_l6 = _capture_l6_all4_suite(th.C_ROM_PATH, c_f1_st, False)
        ok_27, m_27 = compare_bgm_traces(a_l6["0x27"], c_l6["0x27"])
        rec.equiv("A7-2a All-4 L6 Sky Fanfare (0x27): 64Hz tempo, channels & waveform match ASM", ok_27, True, str(m_27))
        ok_24, m_24 = compare_bgm_traces(a_l6["0x24"], c_l6["0x24"])
        rec.equiv("A7-2b All-4 L6 Cert Fanfare (0x24): 64Hz tempo, channels & waveform match ASM", ok_24, True, str(m_24))
        ok_62, m_62 = compare_sfx_traces(a_l6["0x62"], c_l6["0x62"])
        rec.equiv("A7-2c Crest Shrine Placement SFX (0x62): channel, duration, reg-sig & waveform match ASM", ok_62, True, str(m_62))

        # A7-2d. All-4 L7/L8/L9 Sky Fanfares (0x28, 0x29, 0x2A): live trigger IDs, channels & waveform parity
        l79_ok = True
        l79_info: dict[str, Any] = {}
        for lvl, sid in ((7, 0x28), (8, 0x29), (9, 0x2A)):
            a_sk, ida_sk = _capture_on_hook(
                th.ASM_ROM_PATH, asm_f1_st, True, c_play_addr, {sid},
                lambda pb, lv=lvl: _prep_all4_q4(pb, True, lv),
                "a", 120, max_wait=350,
            )
            c_sk, idc_sk = _capture_on_hook(
                th.C_ROM_PATH, c_f1_st, False, c_play_addr, {sid},
                lambda pb, lv=lvl: _prep_all4_q4(pb, False, lv),
                "a", 120, max_wait=350,
            )
            ok_sk, m_sk = compare_bgm_traces(a_sk, c_sk)
            l79_ok = l79_ok and ok_sk and (ida_sk == sid) and (idc_sk == sid)
            l79_info[f"L{lvl}_0x{sid:02X}"] = {"ok": ok_sk, "env_corr": m_sk["env_corr"], "l1": m_sk["l1_sim"], "ch": m_sk["c_ch"]}
        rec.equiv(
            "A7-2d All-4 L7/L8/L9 Sky Fanfares (0x28/0x29/0x2A): live triggers, 64Hz tempo & waveform match ASM",
            l79_ok,
            True,
            str(l79_info),
        )

        # A7-2e..2h. Single live All-4 L10 Master Clear capturing 0x2B (Sky), 0x23 (Cert), 0x22 (Ending BGM), 0x18 (Fin)
        def _capture_l10_ending_suite(rom_path: Path, st_bytes: bytes, is_asm: bool) -> dict[str, AudioTrace]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                _prep_all4_q4(pb, is_asm, 10)
                out: dict[str, AudioTrace] = {}
                # 1. Capture 0x2B L10 Sky Fanfare (180f)
                h2b = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x2B})
                pb.button_press("a")
                for k in range(350):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    if h2b:
                        break
                if not h2b:
                    raise RuntimeError(f"Did not observe 0x2B L10 Sky Fanfare on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                out["0x2B"] = capture_audio_trace(pb, 180)
                # 2. Advance to settled Quest Clear -> A -> capture 0x23 L10 Cert Fanfare (180f)
                for _ in range(1100):
                    pb.tick(1, False)
                    if is_asm:
                        if pb.memory[0xC008] == 9 and pb.memory[0xC009] == 4:
                            break
                    else:
                        if pb.memory[layout.addr("dungeon.run_outcome")] == 2 and pb.memory[layout.anim_active_addr] == 0:
                            break
                pb.tick(15, False)
                h23 = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x23})
                pb.button_press("a")
                for k in range(120):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    if h23:
                        break
                if not h23:
                    raise RuntimeError(f"Did not observe 0x23 L10 Cert Fanfare on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                out["0x23"] = capture_audio_trace(pb, 180)
                # 3. Advance Crest -> Shrine -> Flash -> Ending Walk-Down -> capture 0x22 Ending BGM (180f)
                _tap_pb(pb, "a", 5, 15)
                _tap_pb(pb, "a", 5, 110)
                h22 = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x22})
                pb.button_press("a")
                for k in range(1400):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    if h22:
                        break
                if not h22:
                    raise RuntimeError(f"Did not observe 0x22 Ending Staff Roll BGM on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                out["0x22"] = capture_audio_trace(pb, 180)
                # 4. Run Staff Roll to hero exit Y==$40 -> capture 0x18 Fin Fanfare (180f)
                h18 = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x18})
                for _ in range(7200):
                    pb.tick(1, False)
                    if h18:
                        break
                if not h18:
                    raise RuntimeError(f"Did not observe 0x18 Staff Roll Fin Fanfare on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                out["0x18"] = capture_audio_trace(pb, 180)
                return out
            finally:
                pb.stop(save=False)

        a_l10 = _capture_l10_ending_suite(th.ASM_ROM_PATH, asm_f1_st, True)
        c_l10 = _capture_l10_ending_suite(th.C_ROM_PATH, c_f1_st, False)
        ok_2b, m_2b = compare_bgm_traces(a_l10["0x2B"], c_l10["0x2B"])
        rec.equiv("A7-2e All-4 L10 Master Sky Fanfare (0x2B): 64Hz tempo, channels & waveform match ASM", ok_2b, True, str(m_2b))
        ok_23, m_23 = compare_bgm_traces(a_l10["0x23"], c_l10["0x23"])
        rec.equiv("A7-2f All-4 L10 Master Cert Fanfare (0x23): 64Hz tempo, channels & waveform match ASM", ok_23, True, str(m_23))
        ok_22, m_22 = compare_bgm_traces(a_l10["0x22"], c_l10["0x22"])
        rec.equiv("A7-2g Master Ending Staff Roll BGM (0x22): 64Hz tempo, channels & waveform match ASM", ok_22, True, str(m_22))
        ok_18, m_18 = compare_bgm_traces(a_l10["0x18"], c_l10["0x18"])
        rec.equiv("A7-2h Staff Roll Fin / Ending Card Fanfare (0x18): 64Hz tempo, channels & waveform match ASM", ok_18, True, str(m_18))

        # A7-3a..3c. ALL 3 Low-HP Warning Chimes Individually Verified (0x57 HP=1, 0x6E HP=2, 0x6F HP=3)
        # Uses deterministic poison tick (HP -> HP-1 on B Wait, BGM muted) so 0 RNG randomness!
        def _make_poison_low_hp_setup(start_hp: int, is_asm: bool) -> Any:
            def _fn(pb: PyBoy) -> None:
                _mute_bgm_via_pause(pb)
                _clear_monsters(pb, layout, is_asm)
                if is_asm:
                    pb.memory[0xC120] = start_hp
                    pb.memory[0xC124] = 0x20
                    pb.memory[0xC131] = 0x04
                    pb.memory[0xC12B] = 0x01
                else:
                    pb.memory[layout.addr("stats.hp")] = start_hp
                    pb.memory[layout.addr("stats.max_hp")] = 20
                    pb.memory[layout.addr("combat.poison_turns")] = 4
            return _fn

        low_hp_traces: dict[int, tuple[AudioTrace, AudioTrace]] = {}
        for start_hp, sid, lbl in (
            (2, 0x57, "A7-3a Low-HP=1 Chime (0x57)"),
            (3, 0x6E, "A7-3b Low-HP=2 Chime (0x6E)"),
            (4, 0x6F, "A7-3c Low-HP=3 Chime (0x6F)"),
        ):
            ta_lp, ida_lp = _capture_on_hook(
                th.ASM_ROM_PATH, asm_f1_st, True, c_play_addr, {sid},
                _make_poison_low_hp_setup(start_hp, True), "b", 45, max_wait=120,
            )
            tc_lp, idc_lp = _capture_on_hook(
                th.C_ROM_PATH, c_f1_st, False, c_play_addr, {sid},
                _make_poison_low_hp_setup(start_hp, False), "b", 45, max_wait=120,
            )
            low_hp_traces[sid] = (ta_lp, tc_lp)
            ok_lp, m_lp = compare_sfx_traces(ta_lp, tc_lp)
            rec.equiv(f"{lbl}: channel, duration, reg-sig & waveform match ASM", ok_lp and ida_lp == sid and idc_lp == sid, True, str(m_lp))

        # A7-4a. ROM-Wide Audit Fix #1: ITEM_HP_UP ($12) Pickup -> 0x36 (POPUP_ITEM) then 0x65 (POPUP_STAT)
        def _capture_hp_up_seq(rom_path: Path, st_bytes: bytes, is_asm: bool) -> tuple[AudioTrace, AudioTrace]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                _mute_bgm_via_pause(pb)
                _clear_monsters(pb, layout, is_asm)
                if is_asm:
                    pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                    tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                    pb.memory[0xD500 + 50] = 0x12  # ITEM_HP_UP revealed on ground
                    pb.memory[0xD600 + 50] = 0x09
                    pb.memory[tbase + (pr - 1) * 32 + pc] = 0x80 | 50
                else:
                    pr = pb.memory[layout.addr("dungeon.player_row")]
                    pc = pb.memory[layout.addr("dungeon.player_col")]
                    pb.memory[layout.addr("dungeon.overlay_item") + 50] = 0x12
                    pb.memory[layout.addr("dungeon.overlay_under_tile") + 50] = 0x09
                    pb.memory[layout.room_field_addr(0, "tiles") + (pr - 1) * 10 + pc] = 0x80 | 50
                # Step UP onto $12, then press A -> POPUP_PICKUP_ITEM must fire 0x36 (NOT 0x65!)
                _tap_pb(pb, "up", 5, 25)
                h36 = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x36, 0x65})
                pb.button_press("a")
                for k in range(60):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    if h36:
                        break
                if not h36 or h36[0][1] != 0x36:
                    raise RuntimeError(f"Expected 0x36 on ITEM_HP_UP pickup popup, got {h36} on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                tr36 = capture_audio_trace(pb, 45)
                pb.tick(15, False)
                # Press A -> POPUP_STAT roll-up must fire 0x65!
                h65 = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x65})
                pb.button_press("a")
                for k in range(140):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                    if h65:
                        break
                if not h65:
                    raise RuntimeError(f"Expected 0x65 on ITEM_HP_UP stat popup on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                tr65 = capture_audio_trace(pb, 40)
                return tr36, tr65
            finally:
                pb.stop(save=False)

        a_36, a_65 = _capture_hp_up_seq(th.ASM_ROM_PATH, asm_f1_st, True)
        c_36, c_65 = _capture_hp_up_seq(th.C_ROM_PATH, c_f1_st, False)
        ok_36, m_36 = compare_sfx_traces(a_36, c_36)
        ok_65, m_65 = compare_sfx_traces(a_65, c_65)
        rec.equiv("A7-4a ITEM_HP_UP ($12) Pickup Popup (0x36): channel, duration, reg-sig & waveform match ASM", ok_36, True, str(m_36))
        rec.equiv("A7-4b ITEM_HP_UP ($12) Stat Roll-Up (0x65): channel, duration, reg-sig & waveform match ASM", ok_65, True, str(m_65))

        # A7-4c..4d. ROM-Wide Audit Fix #2: Crumble Crack (0x45 on $1F->$0F) & Walk-Off Collapse (0x41 on $0F->$0E)
        def _capture_crumble_pair(rom_path: Path, st_bytes: bytes, is_asm: bool) -> tuple[AudioTrace, AudioTrace]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                _mute_bgm_via_pause(pb)
                _clear_monsters(pb, layout, is_asm)
                if is_asm:
                    pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                    tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                    pb.memory[tbase + (pr - 1) * 32 + pc] = 0x1F  # TILE_CRUMBLE north
                    pb.memory[tbase + pr * 32 + pc] = 0x09        # floor south
                else:
                    pr = pb.memory[layout.addr("dungeon.player_row")]
                    pc = pb.memory[layout.addr("dungeon.player_col")]
                    croom0 = layout.room_field_addr(0, "tiles")
                    pb.memory[croom0 + (pr - 1) * 10 + pc] = 0x1F
                    pb.memory[croom0 + pr * 10 + pc] = 0x09
                # Step UP onto $1F -> cracks to $0F with 0x45!
                h45 = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x45})
                pb.button_press("up")
                for k in range(60):
                    if k == 4:
                        pb.button_release("up")
                    pb.tick(1, False)
                    if h45:
                        break
                if not h45:
                    raise RuntimeError(f"Expected 0x45 crumble crack on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                tr45 = capture_audio_trace(pb, 40)
                pb.tick(20, False)
                # Step DOWN off $0F -> collapses to $0E behind player with 0x41!
                h41 = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x41})
                pb.button_press("down")
                for k in range(80):
                    if k == 4:
                        pb.button_release("down")
                    pb.tick(1, False)
                    if h41:
                        break
                if not h41:
                    raise RuntimeError(f"Expected 0x41 crumble collapse on {rom_path.name}")
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                tr41 = capture_audio_trace(pb, 40)
                return tr45, tr41
            finally:
                pb.stop(save=False)

        a_45, a_41 = _capture_crumble_pair(th.ASM_ROM_PATH, asm_f1_st, True)
        c_45, c_41 = _capture_crumble_pair(th.C_ROM_PATH, c_f1_st, False)
        ok_45, m_45 = compare_sfx_traces(a_45, c_45)
        ok_41, m_41 = compare_sfx_traces(a_41, c_41)
        rec.equiv("A7-4c Crumble Floor Crack (0x45, $1F->$0F): channel, duration, reg-sig & waveform match ASM", ok_45, True, str(m_45))
        rec.equiv("A7-4d Crumble Floor Collapse (0x41, $0F->$0E): channel, duration, reg-sig & waveform match ASM", ok_41, True, str(m_41))

        # A7-4e. ROM-Wide Audit Fix #3: Melee Kill Darken Room (fx=2 class 8 -> 0x56, Bank 1 $5ADE)
        def _setup_darken_melee(pb: PyBoy, is_asm: bool) -> None:
            _mute_bgm_via_pause(pb)
            # Walk up twice BEFORE mutating to skittish class 8 so the monster stays locked adjacent!
            _tap_pb(pb, "up", 6, 25)
            _tap_pb(pb, "up", 6, 25)
            if is_asm:
                for slot in range(36):
                    base = 0xC5C0 + slot * 16
                    if pb.memory[base] != 0 and pb.memory[base + 1] == 1:
                        pb.memory[base + 0] = 8  # class 8 -> death_fx == 2 (darken room, 0x56)
                        pb.memory[base + 6] = 1
            else:
                for slot in range(36):
                    if pb.memory[layout.monster_field_addr(slot, "class_id")] != 0 and pb.memory[layout.monster_field_addr(slot, "room_id")] == 1:
                        pb.memory[layout.monster_field_addr(slot, "class_id")] = 8
                        pb.memory[layout.monster_field_addr(slot, "hp")] = 1

        a_56, ida_56 = _capture_on_hook(
            th.ASM_ROM_PATH, asm_f1_st, True, c_play_addr, {0x56},
            lambda pb: _setup_darken_melee(pb, True), "a", 45, max_wait=240,
        )
        c_56, idc_56 = _capture_on_hook(
            th.C_ROM_PATH, c_f1_st, False, c_play_addr, {0x56},
            lambda pb: _setup_darken_melee(pb, False), "a", 45, max_wait=240,
        )
        ok_56, m_56 = compare_sfx_traces(a_56, c_56)
        rec.equiv(
            "A7-4e Melee Kill Darken Room fx=2 SFX (0x56, Bank 1 $5ADE): channel, duration, reg-sig & waveform match ASM",
            ok_56 and ida_56 == 0x56 and idc_56 == 0x56,
            True,
            str(m_56),
        )

        # A7-4f. Crumble Non-Clobbering Sequencing: $0F->$1F (0x41 -> +~20f -> 0x45) & $0F->$13 (0x40 -> +~20f -> 0x41)
        def _capture_crumble_overlap(rom_path: Path, st_bytes: bytes, is_asm: bool, dest_tile: int, want: set[int]) -> list[tuple[int, int]]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                _mute_bgm_via_pause(pb)
                _clear_monsters(pb, layout, is_asm)
                if is_asm:
                    pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                    tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                    pb.memory[tbase + (pr - 1) * 32 + pc] = 0x1F
                    pb.memory[tbase + (pr - 2) * 32 + pc] = dest_tile
                else:
                    pr = pb.memory[layout.addr("dungeon.player_row")]
                    pc = pb.memory[layout.addr("dungeon.player_col")]
                    croom0 = layout.room_field_addr(0, "tiles")
                    pb.memory[croom0 + (pr - 1) * 10 + pc] = 0x1F
                    pb.memory[croom0 + (pr - 2) * 10 + pc] = dest_tile
                _tap_pb(pb, "up", 5, 30)  # step onto $1F -> now standing on $0F
                ev = _register_sound_trigger_hook(pb, is_asm, c_play_addr, want)
                pb.button_press("up")
                for k in range(80):
                    if k == 4:
                        pb.button_release("up")
                    pb.tick(1, False)
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                return list(ev)
            finally:
                pb.stop(save=False)

        a_0f1f = _capture_crumble_overlap(th.ASM_ROM_PATH, asm_f1_st, True, 0x1F, {0x41, 0x45})
        c_0f1f = _capture_crumble_overlap(th.C_ROM_PATH, c_f1_st, False, 0x1F, {0x41, 0x45})
        a_0f13 = _capture_crumble_overlap(th.ASM_ROM_PATH, asm_f1_st, True, 0x13, {0x40, 0x41})
        c_0f13 = _capture_crumble_overlap(th.C_ROM_PATH, c_f1_st, False, 0x13, {0x40, 0x41})
        ok_ov = (
            [s for _, s in a_0f1f] == [0x41, 0x45]
            and [s for _, s in c_0f1f] == [0x41, 0x45]
            and (c_0f1f[1][0] - c_0f1f[0][0]) >= 15
            and [s for _, s in a_0f13] == [0x40, 0x41]
            and [s for _, s in c_0f13] == [0x40, 0x41]
            and (c_0f13[1][0] - c_0f13[0][0]) >= 15
        )
        rec.equiv(
            "A7-4f Crumble CH4 Non-Clobbering Sequencing ($0F->$1F: 0x41->0x45 & $0F->$13: 0x40->0x41 separated by ~20f)",
            ok_ov,
            True,
            f"0F->1F ASM={a_0f1f} C={c_0f1f} | 0F->13 ASM={a_0f13} C={c_0f13}",
        )

        # A7-4g. TARGET_ADJ Deferred $0F->$0E Crumble Collapse SFX (0x41) on BOTH B-Cancel & A-Attack Resolution
        def _capture_target_adj_crumble(rom_path: Path, st_bytes: bytes, is_asm: bool, btn: str) -> list[tuple[int, int]]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                _mute_bgm_via_pause(pb)
                if is_asm:
                    pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                    tbase = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                    pb.memory[tbase + (pr - 1) * 32 + pc] = 0x1F
                else:
                    pr = pb.memory[layout.addr("dungeon.player_row")]
                    pc = pb.memory[layout.addr("dungeon.player_col")]
                    croom0 = layout.room_field_addr(0, "tiles")
                    pb.memory[croom0 + (pr - 1) * 10 + pc] = 0x1F
                _tap_pb(pb, "up", 6, 25)  # step onto $1F -> $0F
                _tap_pb(pb, "up", 6, 25)  # step off $0F adjacent to natural Tarantula -> TARGET_ADJ ($0F deferred!)
                ev = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x2E, 0x5B, 0x5D, 0x71, 0x41})
                pb.button_press(btn)
                for k in range(260):
                    if k == 4:
                        pb.button_release(btn)
                    pb.tick(1, False)
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                return list(ev)
            finally:
                pb.stop(save=False)

        a_tadj_b = _capture_target_adj_crumble(th.ASM_ROM_PATH, asm_f1_st, True, "b")
        c_tadj_b = _capture_target_adj_crumble(th.C_ROM_PATH, c_f1_st, False, "b")
        a_tadj_a = _capture_target_adj_crumble(th.ASM_ROM_PATH, asm_f1_st, True, "a")
        c_tadj_a = _capture_target_adj_crumble(th.C_ROM_PATH, c_f1_st, False, "a")
        ok_tadj = (
            [s for _, s in a_tadj_b] == [0x41]
            and [s for _, s in c_tadj_b] == [0x41]
            and any(s == 0x41 for _, s in a_tadj_a)
            and len(c_tadj_a) >= 2
            and c_tadj_a[-1][1] == 0x41
            and (c_tadj_a[-1][0] - c_tadj_a[0][0]) >= 15
        )
        rec.equiv(
            "A7-4g TARGET_ADJ Deferred $0F->$0E Crumble Collapse SFX (0x41) fires on B-cancel & non-clobbered on A-attack",
            ok_tadj,
            True,
            f"B: ASM={a_tadj_b} C={c_tadj_b} | A: ASM={[(f, hex(s)) for f, s in a_tadj_a]} C={[(f, hex(s)) for f, s in c_tadj_a]}",
        )

        # A7-4h. Animated Poison-Tick Low-HP Chimes (0x6F at HP=4->3): Cloak (P2), Melee Kill (P1), & Stairs (P3)
        def _setup_poison_cloak(pb: PyBoy, is_asm: bool) -> None:
            _mute_bgm_via_pause(pb)
            _clear_monsters(pb, layout, is_asm)
            if is_asm:
                pb.memory[0xC140] = 0x0A
                pb.memory[0xC120] = 4
                pb.memory[0xC124] = 0x20
                pb.memory[0xC131] = 4
                pb.memory[0xC12B] = 1
            else:
                pb.memory[layout.addr("inventory")] = 0x0A
                pb.memory[layout.addr("stats.hp")] = 4
                pb.memory[layout.addr("stats.max_hp")] = 20
                pb.memory[layout.addr("combat.poison_turns")] = 4
            _tap_pb(pb, "a", 5, 22)
            _tap_pb(pb, "a", 5, 22)

        a_clk_6f, ia_clk = _capture_on_hook(
            th.ASM_ROM_PATH, asm_f1_st, True, c_play_addr, {0x6F},
            lambda pb: _setup_poison_cloak(pb, True), "a", 40, max_wait=180,
        )
        c_clk_6f, ic_clk = _capture_on_hook(
            th.C_ROM_PATH, c_f1_st, False, c_play_addr, {0x6F},
            lambda pb: _setup_poison_cloak(pb, False), "a", 40, max_wait=180,
        )
        ok_clk_6f, m_clk_6f = compare_sfx_traces(a_clk_6f, c_clk_6f)

        def _check_anim_poison_ids(rom_path: Path, st_bytes: bytes, is_asm: bool, mode: str) -> list[int]:
            pb = _open_audio_pb(rom_path)
            try:
                pb.load_state(io.BytesIO(st_bytes))
                _mute_bgm_via_pause(pb)
                if mode == "melee_kill":
                    if is_asm:
                        for s in range(36):
                            b = 0xC5C0 + s * 16
                            if pb.memory[b] != 0 and pb.memory[b + 1] == 1:
                                pb.memory[b + 6] = 1
                    else:
                        for s in range(36):
                            if pb.memory[layout.monster_field_addr(s, "class_id")] != 0 and pb.memory[layout.monster_field_addr(s, "room_id")] == 1:
                                pb.memory[layout.monster_field_addr(s, "hp")] = 1
                    _tap_pb(pb, "up", 6, 25)
                    _tap_pb(pb, "up", 6, 25)
                else:  # stairs
                    _clear_monsters(pb, layout, is_asm)
                    if is_asm:
                        pr, pc = pb.memory[0xC503], pb.memory[0xC504]
                        tb = pb.memory[0x2047 + 2] | (pb.memory[0x2047 + 3] << 8)
                        pb.memory[tb + pr * 32 + pc] = 0x10
                    else:
                        pr = pb.memory[layout.addr("dungeon.player_row")]
                        pc = pb.memory[layout.addr("dungeon.player_col")]
                        pb.memory[layout.room_field_addr(0, "tiles") + pr * 10 + pc] = 0x10
                if is_asm:
                    pb.memory[0xC120] = 4; pb.memory[0xC124] = 0x20; pb.memory[0xC131] = 4; pb.memory[0xC12B] = 1
                else:
                    pb.memory[layout.addr("stats.hp")] = 4; pb.memory[layout.addr("stats.max_hp")] = 20; pb.memory[layout.addr("combat.poison_turns")] = 4
                ev = _register_sound_trigger_hook(pb, is_asm, c_play_addr, {0x38, 0x3F, 0x53, 0x6F})
                pb.button_press("a")
                for k in range(160):
                    if k == 4:
                        pb.button_release("a")
                    pb.tick(1, False)
                _deregister_sound_trigger_hook(pb, is_asm, c_play_addr)
                return [s for _, s in ev]
            finally:
                pb.stop(save=False)

        a_mk_ids = _check_anim_poison_ids(th.ASM_ROM_PATH, asm_f1_st, True, "melee_kill")
        c_mk_ids = _check_anim_poison_ids(th.C_ROM_PATH, c_f1_st, False, "melee_kill")
        a_st_ids = _check_anim_poison_ids(th.ASM_ROM_PATH, asm_f1_st, True, "stairs")
        c_st_ids = _check_anim_poison_ids(th.C_ROM_PATH, c_f1_st, False, "stairs")
        ok_ap = (
            ok_clk_6f and ia_clk == 0x6F and ic_clk == 0x6F
            and a_mk_ids == [0x38, 0x6F] and c_mk_ids == [0x38, 0x6F]
            and a_st_ids == c_st_ids and a_st_ids[0] == 0x6F and a_st_ids.count(0x6F) == 1
        )
        rec.equiv(
            "A7-4h Animated Poison-Tick Low-HP Chime (0x6F at HP=4->3): Cloak waveform + Melee Kill & Stairs exact sequence match ASM",
            ok_ap,
            True,
            f"cloak={m_clk_6f} | mk ASM={a_mk_ids} C={c_mk_ids} | stairs ASM={a_st_ids} C={c_st_ids}",
        )

        # A7-NC1..NC4. Mandatory P7 Cutscene Audio Negative Controls
        ok_nc1, m_nc1 = compare_bgm_traces(a_l10["0x22"], c_l10["0x18"])
        rec.exact(
            "A7-NC1 Wrong Ending BGM: C Staff Roll Fin (0x18) vs ASM Staff Roll BGM (0x22) FAILS comparator",
            ok_nc1,
            False,
            str(m_nc1),
        )
        ok_nc2, m_nc2 = compare_bgm_traces(a_l6["0x27"], c_l10["0x2B"])
        rec.exact(
            "A7-NC2 Wrong Sky Fanfare: C L10 Sky (0x2B) vs ASM L6 Sky (0x27) FAILS comparator",
            ok_nc2,
            False,
            str(m_nc2),
        )
        ok_nc3, m_nc3 = compare_sfx_traces(low_hp_traces[0x57][0], low_hp_traces[0x6F][1])
        rec.exact(
            "A7-NC3 Wrong Low-HP Chime: C HP=3 (0x6F) vs ASM HP=1 (0x57) FAILS comparator",
            ok_nc3,
            False,
            str(m_nc3),
        )
        ok_nc4, m_nc4 = compare_sfx_traces(a_l6["0x62"], c_67)
        rec.exact(
            "A7-NC4 Wrong Cutscene SFX: C Fairy Vanish (0x67) vs ASM Crest Shrine (0x62) FAILS comparator",
            ok_nc4,
            False,
            str(m_nc4),
        )
        muted_cutscene = AudioTrace(
            ch_masks=[0] * len(a_l10["0x22"].ch_masks),
            nr51=[0] * len(a_l10["0x22"].nr51),
            regs=[(0,) * 10] * len(a_l10["0x22"].regs),
            rms=[0.0] * len(a_l10["0x22"].rms),
            zcr=[0.0] * len(a_l10["0x22"].zcr),
        )
        ok_nc5, m_nc5 = compare_bgm_traces(a_l10["0x22"], muted_cutscene)
        rec.exact(
            "A7-NC5 Muted Cutscene BGM: silent trace vs ASM Staff Roll BGM (0x22) FAILS comparator",
            ok_nc5,
            False,
            str(m_nc5),
        )

    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
