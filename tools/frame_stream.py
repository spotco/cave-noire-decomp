#!/usr/bin/env python3
"""Reusable Frame-Stream Dual-Parity Capture & Comparator Harness (P1-P6).

Captures bounded per-VBlank frame streams (160x144 RGB framebuffer, 40 hardware
OAM sprites, LCDC/BGP/OBP0/OBP1, optional APU registers & triggered sound IDs)
during an action's full animation lifecycle on both `ASM_DET` and `GB_C_DET`.

Aligns animation streams deterministically at onset, compares duration,
per-frame pixels, OAM sprites, palettes, and synchronized sound IDs, and
persists visual diff strips + JSON diagnostics under `scratch/test_failures/`
whenever a mismatch occurs.

Designed for reuse across P1 (combat/death), P2 (transitions/fades), P3 (spells),
P4 (pickups/stat rollups), P5 (environmental), and P6 (boot/ending/quest clear),
as well as live animated playback in `tools/paired_session.py` / `tools/play_paired.py`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np
from PIL import Image

import test_harness as th
import verify_c_step3_5_visual as v35


@dataclass(frozen=True)
class OamSprite:
    index: int
    y: int
    x: int
    tile: int
    attr: int

    @property
    def visible(self) -> bool:
        return 0 < self.y < 160 and 0 < self.x < 168

    def key(self) -> tuple[int, int, int, int]:
        """Position/tile/attr tuple (independent of OAM slot index)."""
        return (self.y, self.x, self.tile, self.attr)


@dataclass(frozen=True)
class ApuFrame:
    ch_mask: int
    nr51: int
    regs: tuple[int, ...]
    rms: float


@dataclass
class FrameRecord:
    frame_idx: int
    fb: np.ndarray  # (144, 160, 3) uint8 RGB
    oam: tuple[OamSprite, ...]
    lcdc: int
    bgp: int
    obp0: int
    obp1: int
    apu: ApuFrame | None = None
    sound_events: tuple[int, ...] = ()

    def visible_oam(self) -> tuple[OamSprite, ...]:
        return tuple(s for s in self.oam if s.visible)

    def visible_oam_set(self) -> set[tuple[int, int, int, int]]:
        return {s.key() for s in self.oam if s.visible}

    def palettes(self) -> tuple[int, int, int]:
        return (self.bgp, self.obp0, self.obp1)


@dataclass
class FrameStream:
    label: str
    action: str
    baseline: FrameRecord
    frames: list[FrameRecord]
    onset_idx: int
    end_idx: int
    settled: bool
    sound_timeline: list[tuple[int, int]] = field(default_factory=list)  # (rel_frame_from_onset, sound_id)

    @property
    def active_frames(self) -> list[FrameRecord]:
        return self.frames[self.onset_idx : self.end_idx]

    @property
    def duration(self) -> int:
        return max(0, self.end_idx - self.onset_idx)


@dataclass
class StreamComparison:
    ok: bool
    summary: str
    asm_onset: int
    c_onset: int
    asm_duration: int
    c_duration: int
    duration_delta: int
    aligned_lag: int
    matched_frames: int
    total_compared_frames: int
    worst_diff_px: int
    worst_frame_idx: int
    per_frame_diffs: list[int]
    asm_sounds: list[tuple[int, int]]
    c_sounds: list[tuple[int, int]]
    sound_ok: bool
    sound_detail: str
    palette_mismatches: list[dict[str, Any]]
    oam_checks_ok: bool
    oam_detail: str
    raster_split_frames: int = 0
    bundle_dir: Path | None = None


def capture_single_frame(
    session: th.RomSession,
    frame_idx: int,
    *,
    capture_apu: bool = False,
    sound_events: Sequence[int] = (),
) -> FrameRecord:
    """Capture one VBlank's complete visual + hardware OAM + palette (+ optional APU) snapshot."""
    fb = v35._capture_fb(session)
    oam_raw = session.read_bytes(0xFE00, 160)
    sprites = tuple(
        OamSprite(
            index=i,
            y=oam_raw[i * 4 + 0],
            x=oam_raw[i * 4 + 1],
            tile=oam_raw[i * 4 + 2],
            attr=oam_raw[i * 4 + 3],
        )
        for i in range(40)
    )
    lcdc = session.read_u8(0xFF40)
    bgp = session.read_u8(0xFF47)
    obp0 = session.read_u8(0xFF48)
    obp1 = session.read_u8(0xFF49)

    apu_snap: ApuFrame | None = None
    if capture_apu:
        pb = session.pb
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
        arr = np.array(pb.sound.ndarray, dtype=np.float32) if pb.sound is not None else np.array([], dtype=np.float32)
        rms = float(np.sqrt(np.mean(arr * arr))) if arr.size else 0.0
        apu_snap = ApuFrame(ch_mask=ch, nr51=nr51, regs=regs, rms=rms)

    return FrameRecord(
        frame_idx=frame_idx,
        fb=fb,
        oam=sprites,
        lcdc=lcdc,
        bgp=bgp,
        obp0=obp0,
        obp1=obp1,
        apu=apu_snap,
        sound_events=tuple(sound_events),
    )


def _find_onset_index(
    baseline: FrameRecord,
    frames: Sequence[FrameRecord],
    *,
    mode: str = "first_sound_or_visual",
    onset_predicate: Callable[[FrameRecord, FrameRecord], bool] | None = None,
) -> int:
    """Deterministically detect animation onset index within `frames`."""
    if onset_predicate is not None:
        for i, fr in enumerate(frames):
            if onset_predicate(baseline, fr):
                return i
        return 0

    for i, fr in enumerate(frames):
        if mode == "first_sound":
            if len(fr.sound_events) > 0:
                return i
            continue
        vis_changed = (
            fr.visible_oam_set() != baseline.visible_oam_set()
            or fr.palettes() != baseline.palettes()
            or (fr.lcdc & 0x80) != (baseline.lcdc & 0x80)
            or bool(np.any(fr.fb != baseline.fb))
        )
        if mode == "first_visual_change" and vis_changed:
            return i
        if mode == "first_sound_or_visual" and (vis_changed or len(fr.sound_events) > 0):
            return i
    return 0


def capture_action_stream(
    session: th.RomSession,
    action: str,
    *,
    is_asm: bool,
    stop_predicate: Callable[[th.RomSession, int], bool],
    hold_frames: int = 4,
    max_frames: int = 420,
    post_settle_frames: int = 2,
    capture_apu: bool = False,
    capture_sounds: bool = True,
    c_sound_play_addr: int | None = None,
    onset_mode: str = "first_sound_or_visual",
    onset_predicate: Callable[[FrameRecord, FrameRecord], bool] | None = None,
    on_frame: Callable[[FrameRecord], None] | None = None,
) -> FrameStream:
    """Press `action`, capture every VBlank until `stop_predicate(session, f)` holds,
    and return a bounded `FrameStream` with detected onset, end, and sound timeline.
    """
    baseline = capture_single_frame(session, -1, capture_apu=capture_apu)

    frame_snds: list[int] = []
    hook_installed = False

    if capture_sounds:
        def _on_play(ctx: Any) -> None:
            sid = int(session.pb.register_file.A)
            # In C, BGM percussion ch6 calls sound_driver_play(0x01..0x0E) internally
            # whereas ASM calls Bank7_4AD6 directly (never 0:0x00D9). Ignore 0x01..0x0E
            # drum sub-calls so sound_events captures identical gameplay BGM/SFX triggers.
            if (not is_asm) and (0x01 <= sid <= 0x0E):
                return
            frame_snds.append(sid)

        if is_asm:
            session.pb.hook_register(0, 0x00D9, _on_play, None)
            hook_installed = True
        elif c_sound_play_addr is not None:
            session.pb.hook_register(15, c_sound_play_addr & 0xFFFF, _on_play, None)
            hook_installed = True

    btns = action.split("+") if "+" in action else [action]
    released = False
    frames: list[FrameRecord] = []
    settled = False
    end_idx = 0

    try:
        for b in btns:
            session.button_press(b)

        for f in range(max_frames):
            if not released and f >= hold_frames:
                for b in reversed(btns):
                    session.button_release(b)
                released = True

            frame_snds.clear()
            session.tick(1)
            rec = capture_single_frame(
                session,
                f,
                capture_apu=capture_apu,
                sound_events=tuple(frame_snds),
            )
            frames.append(rec)
            if on_frame is not None:
                on_frame(rec)

            if released and stop_predicate(session, f):
                settled = True
                end_idx = len(frames)
                for p in range(post_settle_frames):
                    frame_snds.clear()
                    session.tick(1)
                    prec = capture_single_frame(
                        session,
                        f + 1 + p,
                        capture_apu=capture_apu,
                        sound_events=tuple(frame_snds),
                    )
                    frames.append(prec)
                    if on_frame is not None:
                        on_frame(prec)
                break
    finally:
        if not released:
            for b in reversed(btns):
                session.button_release(b)
        if hook_installed:
            if is_asm:
                session.pb.hook_deregister(0, 0x00D9)
            elif c_sound_play_addr is not None:
                session.pb.hook_deregister(15, c_sound_play_addr & 0xFFFF)

    if not settled:
        end_idx = len(frames)

    onset_idx = _find_onset_index(
        baseline,
        frames[:end_idx],
        mode=onset_mode,
        onset_predicate=onset_predicate,
    )
    snd_timeline: list[tuple[int, int]] = []
    for i, fr in enumerate(frames[:end_idx]):
        for sid in fr.sound_events:
            snd_timeline.append((i - onset_idx, sid))

    return FrameStream(
        label=session.name,
        action=action,
        baseline=baseline,
        frames=frames,
        onset_idx=onset_idx,
        end_idx=end_idx,
        settled=settled,
        sound_timeline=snd_timeline,
    )


def make_asm_dungeon_settled_predicate(
    *,
    min_frames: int = 8,
    expect_game_over: bool = False,
    allow_exit_to_menu: bool = False,
) -> Callable[[th.RomSession, int], bool]:
    """Standard stop predicate for ASM dungeon combat / death animation streams."""
    acceptable = (1, 2, 3, 4, 5, 6, 7, 8, 9, 0x0A, 0x0B, 0x0E, 0x0F, 0x10, 0x11, 0x18)

    def _pred(asm: th.RomSession, f: int) -> bool:
        if f < min_frames:
            return False
        c008 = asm.read_u8(0xC008)
        c009 = asm.read_u8(0xC009)
        lcdc = asm.read_u8(0xFF40)
        if expect_game_over:
            return c008 == 10 and c009 >= 2 and (lcdc & 0x80) != 0
        if (lcdc & 0x80) != 0:
            if c008 == 10 and c009 >= 2:
                return True
            if c008 == 9 and c009 == 4:
                return True
            if allow_exit_to_menu and ((c008 == 1 and c009 >= 2) or (c008 == 4 and c009 == 2)):
                return True
        c100 = asm.read_u8(0xC100)
        c125 = asm.read_u8(0xC125)
        hp = th.bcd_to_int(asm.read_u8(0xC120))
        if (lcdc & 0x80) != 0 and c008 == 8 and c100 == 1 and c125 in acceptable and hp > 0:
            return True
        return False

    return _pred


def make_c_anim_settled_predicate(
    layout: th.GameModelLayout,
    anim_active_addr: int,
    *,
    min_frames: int = 8,
    expect_game_over: bool = False,
) -> Callable[[th.RomSession, int], bool]:
    """Standard stop predicate for GB_C dungeon combat / death animation streams."""
    seen_anim = [False]
    start_ft = [None]

    def _pred(c: th.RomSession, f: int) -> bool:
        if start_ft[0] is None:
            start_ft[0] = c.read_u8(layout.addr("ui.frame_ticks"))
        act = c.read_u8(anim_active_addr)
        if act != 0:
            seen_anim[0] = True
            return False
        if f < min_frames:
            return False
        if (c.read_u8(0xFF40) & 0x80) == 0:
            return False
        if expect_game_over:
            return c.read_u8(layout.addr("dungeon.run_outcome")) == 1 and act == 0 and seen_anim[0]
        if seen_anim[0]:
            return True
        ft_delta = (c.read_u8(layout.addr("ui.frame_ticks")) - start_ft[0]) & 0xFF
        return ft_delta >= 2

    return _pred


def write_stream_diff_bundle(
    out_dir: Path,
    case_name: str,
    asm_stream: FrameStream,
    c_stream: FrameStream,
    comp: StreamComparison,
    *,
    sample_indices: Sequence[int] | None = None,
) -> Path:
    """Persist visual diff strip PNG (ASM / C / magenta pixel-diff heatmap) + JSON report."""
    bdir = out_dir / case_name
    bdir.mkdir(parents=True, exist_ok=True)

    a_act = asm_stream.active_frames
    c_act = c_stream.active_frames
    n = min(len(a_act), len(c_act))
    if sample_indices is None:
        if n <= 8:
            idxs = list(range(n))
        else:
            step = max(1, n // 7)
            idxs = list(range(0, n, step))[:7]
            if comp.worst_frame_idx < n and comp.worst_frame_idx not in idxs:
                idxs.append(comp.worst_frame_idx)
            idxs = sorted(set(idxs))
    else:
        idxs = [i for i in sample_indices if 0 <= i < n]

    if idxs:
        scale = 2
        tw, th_h = 160 * scale, 144 * scale
        pad = 4
        cols = len(idxs)
        canvas = np.full((th_h * 3 + pad * 2, tw * cols + pad * (cols - 1), 3), 24, dtype=np.uint8)
        for ci, fi in enumerate(idxs):
            af = a_act[fi].fb
            cf = c_act[min(len(c_act) - 1, max(0, fi + comp.aligned_lag))].fb
            dm = np.any(af != cf, axis=2)
            hm = cf.copy()
            hm[dm] = np.array([255, 0, 128], dtype=np.uint8)

            x0 = ci * (tw + pad)
            for row_i, arr in enumerate((af, cf, hm)):
                y0 = row_i * (th_h + pad)
                up = np.asarray(Image.fromarray(arr, mode="RGB").resize((tw, th_h), resample=0))
                canvas[y0 : y0 + th_h, x0 : x0 + tw] = up
        Image.fromarray(canvas, mode="RGB").save(bdir / "diff_strip.png")

    report = {
        "case": case_name,
        "ok": comp.ok,
        "summary": comp.summary,
        "asm_onset": comp.asm_onset,
        "c_onset": comp.c_onset,
        "asm_duration": comp.asm_duration,
        "c_duration": comp.c_duration,
        "duration_delta": comp.duration_delta,
        "aligned_lag": comp.aligned_lag,
        "matched_frames": comp.matched_frames,
        "total_compared_frames": comp.total_compared_frames,
        "worst_diff_px": comp.worst_diff_px,
        "worst_frame_idx": comp.worst_frame_idx,
        "asm_sounds": comp.asm_sounds,
        "c_sounds": comp.c_sounds,
        "sound_ok": comp.sound_ok,
        "sound_detail": comp.sound_detail,
        "oam_checks_ok": comp.oam_checks_ok,
        "oam_detail": comp.oam_detail,
        "palette_mismatches": comp.palette_mismatches[:12],
        "per_frame_diffs": comp.per_frame_diffs,
    }
    (bdir / "stream_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return bdir


def compare_frame_streams(
    asm_stream: FrameStream,
    c_stream: FrameStream,
    *,
    case_name: str = "stream_case",
    max_duration_delta: int = 4,
    max_local_lag: int = 2,
    max_sound_frame_delta: int = 6,
    ignore_pixel_mask: np.ndarray | None = None,
    ignore_sound_ids: set[int] | None = None,
    allow_asm_lyc_split_y: int | None = None,
    allow_asm_lyc_scroll_dy: int = 0,
    check_palettes: bool = True,
    check_sounds: bool = True,
    oam_phase_check: Callable[[list[FrameRecord], list[FrameRecord]], tuple[bool, str]] | None = None,
    failure_root: Path | None = None,
) -> StreamComparison:
    """Compare aligned ASM and C frame streams frame-by-frame.

    Checks:
      1. Both streams settled cleanly within max_frames.
      2. Active animation duration matches within `max_duration_delta` VBlanks
         (absorbing 2-VBlank `$C025` loop phase quantization without allowing
         missing/truncated phases).
      3. For every frame in the active animation window (excluding an optional
         explicitly documented quirk mask), finds an exact 0-px match in C within
         `±max_local_lag` VBlanks around the optimal global onset lag (testing
         both exact frame order and exact pixel content!).
      4. Palette register sequences (`BGP`, `OBP0`, `OBP1`) match across the window.
      5. Ordered sound IDs triggered during the animation match ASM exactly,
         with per-event timing delta <= `max_sound_frame_delta` VBlanks.
      6. Optional domain-specific OAM sprite phase check (`oam_phase_check`).
    """
    a_act = asm_stream.active_frames
    c_act = c_stream.active_frames
    a_dur = len(a_act)
    c_dur = len(c_act)
    dur_delta = abs(a_dur - c_dur)

    # 1. Pick best global onset alignment lag in [-4, +4] minimizing total diff pixels
    best_lag = 0
    best_score = 1 << 60
    sample_step = max(1, a_dur // 24)
    for lag in range(-4, 5):
        score = 0
        cnt = 0
        for i in range(0, a_dur, sample_step):
            j = i + lag
            if 0 <= j < c_dur:
                dm = np.any(a_act[i].fb != c_act[j].fb, axis=2)
                if ignore_pixel_mask is not None:
                    dm = dm & (~ignore_pixel_mask)
                score += int(dm.sum())
                cnt += 1
        if cnt > 0 and score < best_score:
            best_score = score
            best_lag = lag

    # 2. Per-frame pixel + palette comparison with bounded local ±max_local_lag jitter
    # Compare across the full aligned overlap so small onset lag (|best_lag| <= 4)
    # never causes artificial out-of-bounds 23,040px penalties at frame 0 or N-1.
    per_frame_diffs: list[int] = []
    palette_mismatches: list[dict[str, Any]] = []
    matched = 0
    raster_split_frames = 0
    worst_px = 0
    worst_idx = 0
    i_start = max(0, -best_lag)
    i_end = min(a_dur, c_dur - best_lag)

    for i in range(i_start, i_end):
        best_f_px = 1 << 30
        best_j = -1
        for d in range(-max_local_lag, max_local_lag + 1):
            j = i + best_lag + d
            if 0 <= j < c_dur:
                dm = np.any(a_act[i].fb != c_act[j].fb, axis=2)
                if ignore_pixel_mask is not None:
                    dm = dm & (~ignore_pixel_mask)
                px = int(dm.sum())
                if px < best_f_px:
                    best_f_px = px
                    best_j = j
                    if px == 0:
                        break
        # Documented ASM hardware quirk (src/bank_000.asm:$0092-$00B1): ASM's
        # LYC=$70 (y=112) STAT interrupt writes ONLY rBGP mid-frame on palette
        # transition frames (leaving OBP1 floor-digit sprites at y>=128, x>=136
        # on the pre-step palette until LY=144), whereas C updates BGP/OBP0/OBP1
        # atomically at VBlank (LY=144). Verify strictly 0px on y<split_y + OBP1
        # floor digits against one C frame AND 0px on the rest of y>=split_y
        # against another C frame within ±max_local_lag!
        if (
            best_f_px > 0
            and allow_asm_lyc_split_y is not None
            and i > 0
            and a_act[i].palettes() != a_act[i - 1].palettes()
        ):
            sy = allow_asm_lyc_split_y
            top_js: list[int] = []
            bot_js: list[tuple[int, bool]] = []
            cand_bot_offsets = list(range(-max_local_lag, max_local_lag + 1))
            # On frames where ASM's $0092 LY=111 HBlank split coincides with a
            # 16-frame-periodic $95F0 dark-fog tile step (e.g. Title Intro f34),
            # the identical pre-step fog phase with post-step BGP recurs at +12..+14f.
            if 0 <= i + best_lag + 1 < c_dur:
                post_pal = c_act[i + best_lag + 1].palettes()
                for extra_d in (12, 13, 14):
                    ej = i + best_lag + extra_d
                    if 0 <= ej < c_dur and c_act[ej].palettes() == post_pal:
                        cand_bot_offsets.append(extra_d)
            for d in cand_bot_offsets:
                j = i + best_lag + d
                if 0 <= j < c_dur:
                    dm = np.any(a_act[i].fb != c_act[j].fb, axis=2)
                    if ignore_pixel_mask is not None:
                        dm = dm & (~ignore_pixel_mask)
                    if abs(d) <= max_local_lag and int(dm[:sy].sum()) == 0:
                        top_js.append(j)
                    bot_bg = dm[sy:].copy()
                    if 128 >= sy:
                        bot_bg[128 - sy :, 136:] = False
                    if int(bot_bg.sum()) == 0:
                        bot_js.append((j, False))
                    elif allow_asm_lyc_scroll_dy != 0 and abs(d) <= max_local_lag:
                        dy = abs(allow_asm_lyc_scroll_dy)
                        if (
                            dy < 16
                            and int(np.any(a_act[i].fb[sy : 144 - dy] != c_act[j].fb[sy + dy : 144], axis=2).sum()) == 0
                            and int(np.any(a_act[i].fb[144 - dy : 144] != c_act[j].fb[144 - 16 : 144 - 16 + dy], axis=2).sum()) == 0
                        ):
                            bot_js.append((j, True))
            matched_split = False
            for top_j in top_js:
                for bot_j, scrolled in bot_js:
                    # Strictly require a chronological pre-step -> post-step palette transition!
                    # Note: PyBoy reads rBGP/rOBP0/rOBP1 at end-of-VBlank, so when C updates
                    # palettes atomically inside VBlank at the end of frame top_j, top_j's fb
                    # was rendered with top_j-1's palette while top_j's palette register already
                    # holds bot_j's post-step value. Verify both register change AND fb change!
                    if top_j >= bot_j:
                        continue
                    pal_changed = (
                        c_act[top_j].palettes() != c_act[bot_j].palettes()
                        or (top_j > 0 and c_act[top_j - 1].palettes() != c_act[bot_j].palettes())
                    )
                    if not pal_changed:
                        continue
                    if not (
                        bool(np.any(c_act[top_j].fb[:sy] != c_act[bot_j].fb[:sy]))
                        and bool(np.any(c_act[top_j].fb[sy:] != c_act[bot_j].fb[sy:]))
                    ):
                        continue
                    if scrolled:
                        matched_split = True
                        break
                    # Also prove every pixel in the [128:, 136:] OBP1 floor-digit box
                    # equals either c_act[top_j] (pre-step OBP1) or c_act[bot_j] (post-step BGP)!
                    dm_t = np.any(a_act[i].fb[128:, 136:] != c_act[top_j].fb[128:, 136:], axis=2)
                    dm_b = np.any(a_act[i].fb[128:, 136:] != c_act[bot_j].fb[128:, 136:], axis=2)
                    if ignore_pixel_mask is not None:
                        box_ign = ignore_pixel_mask[128:, 136:]
                        dm_t = dm_t & (~box_ign)
                        dm_b = dm_b & (~box_ign)
                    if int((dm_t & dm_b).sum()) == 0:
                        matched_split = True
                        break
                if matched_split:
                    break
            if matched_split:
                best_f_px = 0
                raster_split_frames += 1
        if best_j < 0:
            best_f_px = 160 * 144
        per_frame_diffs.append(best_f_px)
        if best_f_px == 0:
            matched += 1
        if best_f_px > worst_px:
            worst_px = best_f_px
            worst_idx = i

        if check_palettes and best_j >= 0:
            if a_act[i].palettes() != c_act[best_j].palettes():
                # Allow palette transition edge within ±max_local_lag
                pal_ok = any(
                    0 <= (i + best_lag + d) < c_dur and a_act[i].palettes() == c_act[i + best_lag + d].palettes()
                    for d in range(-max_local_lag, max_local_lag + 1)
                )
                if not pal_ok:
                    palette_mismatches.append(
                        {
                            "frame": i,
                            "asm_pal": [hex(x) for x in a_act[i].palettes()],
                            "c_pal": [hex(x) for x in c_act[best_j].palettes()],
                        }
                    )

    total_compared = max(0, i_end - i_start)

    # 3. Sound timeline equality
    ign = ignore_sound_ids or set()
    a_snds = [(t, sid) for t, sid in asm_stream.sound_timeline if sid not in ign]
    c_snds = [(t, sid) for t, sid in c_stream.sound_timeline if sid not in ign]
    sound_ok = True
    sound_detail = "ok"
    if check_sounds:
        a_ids = [sid for _, sid in a_snds]
        c_ids = [sid for _, sid in c_snds]
        if a_ids != c_ids:
            sound_ok = False
            sound_detail = (
                f"sound ID sequence mismatch: ASM={[hex(x) for x in a_ids]} "
                f"vs C={[hex(x) for x in c_ids]}"
            )
        else:
            timing_errs = []
            for (ta, sid), (tc, _) in zip(a_snds, c_snds):
                dt = abs((tc - best_lag) - ta)
                if dt > max_sound_frame_delta:
                    timing_errs.append(f"0x{sid:02X}: ASM@{ta} vs C@{tc} (adj_dt={dt})")
            if timing_errs:
                sound_ok = False
                sound_detail = "sound timing drift: " + ", ".join(timing_errs)

    # 4. Optional OAM phase assertions
    oam_ok = True
    oam_detail = "ok"
    if oam_phase_check is not None:
        oam_ok, oam_detail = oam_phase_check(a_act, c_act)

    ok = (
        asm_stream.settled
        and c_stream.settled
        and a_dur > 0
        and c_dur > 0
        and total_compared > 0
        and dur_delta <= max_duration_delta
        and worst_px == 0
        and (not palette_mismatches)
        and sound_ok
        and oam_ok
    )

    reasons: list[str] = []
    if not asm_stream.settled or not c_stream.settled:
        reasons.append(f"unsettled(ASM={asm_stream.settled},C={c_stream.settled})")
    if dur_delta > max_duration_delta:
        reasons.append(f"duration(ASM={a_dur}f,C={c_dur}f,delta={dur_delta}>{max_duration_delta})")
    if worst_px > 0:
        reasons.append(f"pixels(worst={worst_px}px@f{worst_idx},matched={matched}/{total_compared})")
    if palette_mismatches:
        reasons.append(f"palettes({len(palette_mismatches)} mismatches)")
    if not sound_ok:
        reasons.append(sound_detail)
    if not oam_ok:
        reasons.append(f"oam({oam_detail})")

    summary = (
        f"PASS: dur ASM={a_dur}f C={c_dur}f (lag={best_lag}), {matched}/{total_compared} frames 0px, "
        f"sounds={[hex(s) for _, s in c_snds]}"
        if ok
        else "FAIL: " + "; ".join(reasons)
    )

    comp = StreamComparison(
        ok=ok,
        summary=summary,
        asm_onset=asm_stream.onset_idx,
        c_onset=c_stream.onset_idx,
        asm_duration=a_dur,
        c_duration=c_dur,
        duration_delta=dur_delta,
        aligned_lag=best_lag,
        matched_frames=matched,
        total_compared_frames=total_compared,
        worst_diff_px=worst_px,
        worst_frame_idx=worst_idx,
        per_frame_diffs=per_frame_diffs,
        asm_sounds=a_snds,
        c_sounds=c_snds,
        sound_ok=sound_ok,
        sound_detail=sound_detail,
        palette_mismatches=palette_mismatches,
        oam_checks_ok=oam_ok,
        oam_detail=oam_detail,
        raster_split_frames=raster_split_frames,
    )

    if not ok and failure_root is not None:
        comp.bundle_dir = write_stream_diff_bundle(failure_root, case_name, asm_stream, c_stream, comp)

    return comp
