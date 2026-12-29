#!/usr/bin/env python3
"""Deterministic Side-by-Side Dual Parity Mode & Verification Suite.

Runs the test-only deterministic ASM ROM (`src/asm_deterministic.gb`) alongside
the deterministic C ROM (`c_src/cave_noire_c_deterministic.gb`, compiled with
`-DCN_DETERMINISTIC_RNG=1`) and deterministic native C core
(`c_src/build_det/native_trace_runner_det`) through identical action sequences,
comparing at every supported settled action boundary:

  1. Mapped gameplay state (scene/turn phase, player, status, quest, all 8
     inventory slots, active room tiles + overlays, dark fog rows, all 36
     monster slots, and 16-bit LCG RNG state).
  2. Complete per-step RNG call stream: order, semantic context (`site_id`),
     raw bound, pre-state, post-state, and return value — with strict overflow,
     unknown-site, and unbalanced-hook failure enforcement.
  3. Settled 160x144 framebuffer output, clearly classified as:
       - PIXEL-EXACT          (0/23,040 px diff on a single settled frame)
       - ANIM-CYCLE           (0/23,040 min px diff across an animation/blink cycle)
       - ANIM-FROZEN-PHASE    (0 px diff outside frozen monster cells + exact reticule/HUD)
       - DOCUMENTED-EXCEPTION (strictly bounded to verified condition + exact pixels)
       - NOT-COMPARED         (explicitly disclosed non-compared transient cutscenes)

Stops immediately at the FIRST discrepancy (no silent reseeding, RNG copying,
or mid-trace state repair) and persists a full schema-v3 reproduction bundle
under `scratch/test_failures/dual_parity/`.

Scenarios:
  P1. Instrumentation proof vs. unmodified `src/game.gb` (exact 24-byte diff,
      0 idle-frame RNG drift, matched-checkpoint loadout/floor/combat equivalence).
  P2. Deep uninterrupted cold-boot playthroughs across ALL 4 quests (Q1 Monster,
      Q2 Gold, Q3 Orb, Q4 Fairy) reaching natural multi-floor full clears,
      Quest Clear -> Guild -> SRAM unlock -> 2nd Quest (zero reseeding across
      the suppressed `$16DE` boundary), and Natural Game Over -> Guild -> 2nd Quest.
  P3. Visual hardening regressions:
      - V1: `TARGET_ADJ` freeze correctness on BOTH idle animation phases (frame 0 & 1).
      - V2: Minimal original-ROM VRAM `$9497` (`warp==$FF`) quirk reproducer with
            hook-captured instruction/state/before-after bytes/screenshots.
      - V3: Full-screen `0/23,040 px` Orb Scan (HUD included), `0 px` Character Sheet,
            `0 px` Item Loadout, `0 px` Stat Popup (no portrait mask!), exact 8-px `$936F`
            Game Over, and settled Quest Clear (`0/23,040 px` for Q2/Q3/Q4; bounded Q1 trophy box).
  P4. [FOCUSED STATE-ALIGNED] 3-way deterministic parity (`ASM_DET == GB_C_DET == NATIVE_C_DET`)
      with exact RNG call-stream equality across combat/auto-target and cross-room mercy.
  P5. Multi-seed cold-boot sweep (fast gate + configurable `--sweep N` / `--extra-seeds N`).
  P6. Negative controls: extra RNG call, missing RNG call, unknown ASM/C call site,
      64-entry C RNG log overflow (both GB WRAM & native runner), WRAM state mutation,
      unrelated + adjacent-to-`$9497` nearby pixel corruption, and harness gate checks.

Usage:
    python tools/verify_dual_parity.py
    python tools/verify_dual_parity.py --seed 0x1991 --quest all
    python tools/verify_dual_parity.py --sweep 8
    python tools/verify_dual_parity.py --extra-seeds 4
"""

from __future__ import annotations

import argparse
from collections import deque
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diff_engine as de  # noqa: E402
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402
import verify_c_step3_5_visual as v35  # noqa: E402

SUITE_NAME = "dual_parity"
REPRO_CMD_BASE = "python tools/verify_dual_parity.py"

NATIVE_DET_EXE = (
    th.REPO_ROOT
    / "c_src"
    / "build_det"
    / ("native_trace_runner_det.exe" if os.name == "nt" else "native_trace_runner_det")
)

ALLOWED_ASM_DET_DIFF_OFFSETS: set[int] = (
    set(range(0x014E, 0x0150))      # Header global checksum (2 bytes)
    | set(range(0x017E, 0x018E))    # Boot LCG seed init (16 bytes, replaces redundant zero-stores)
    | set(range(0x05E2, 0x05E5))    # Suppress idle-frame `call Call_000_0455` (3x nop)
    | set(range(0x16DE, 0x16E1))    # Suppress cosmetic Quest Clear trophy-size RNG `call $0456` (3x nop)
)

SOLID_TILES = {
    0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08,
    0x0A, 0x0B, 0x0C, 0x0D, 0x12, 0x14, 0x18, 0x1C, 0x22,
}
HAZARD_TILES = {0x0E, 0x1E, 0x19, 0x1A, 0x1B}
CARDINAL_DIRS = (("up", -1, 0), ("down", 1, 0), ("left", 0, -1), ("right", 0, 1))
OPP_DIR = {"up": "down", "down": "up", "left": "right", "right": "left"}


def parse_seed(text: str) -> int:
    val = int(text, 0)
    if not (0 <= val <= 0xFFFF):
        raise argparse.ArgumentTypeError(f"seed must fit uint16 (0..0xFFFF), got {text!r}")
    return val


def load_det_c_symbols() -> tuple[th.GameModelLayout, int]:
    """Load GameModelLayout + `_g_det_rng_log` WRAM address from deterministic C build."""
    layout = th.GameModelLayout.load(th.C_DET_ROM_PATH, th.C_DET_NOI_PATH)
    syms = th.load_noi_symbols(th.C_DET_NOI_PATH)
    if "_g_det_rng_log" not in syms:
        raise RuntimeError(
            f"_g_det_rng_log missing from {th.C_DET_NOI_PATH} (run `cd c_src && make deterministic`)"
        )
    return layout, syms["_g_det_rng_log"]


# ---------------------------------------------------------------------------
# RNG Call-Stream Comparison & Surgical Visual Diff Helpers
# ---------------------------------------------------------------------------

def compare_rng_call_streams(
    left_label: str,
    left_calls: list[th.RngCallRecord],
    right_label: str,
    right_calls: list[th.RngCallRecord],
) -> dict[str, Any] | None:
    """Compare two ordered RNG call lists (site, bound, pre/post state, result).
    Returns None on exact match, or a structured diff dict at the first mismatch.
    """
    n_min = min(len(left_calls), len(right_calls))
    for i in range(n_min):
        if left_calls[i].normalized_tuple() != right_calls[i].normalized_tuple():
            return {
                "mismatch_index": i,
                "reason": "entry_mismatch",
                "counts": {left_label: len(left_calls), right_label: len(right_calls)},
                left_label: left_calls[i].to_dict(),
                right_label: right_calls[i].to_dict(),
            }
    if len(left_calls) != len(right_calls):
        return {
            "mismatch_index": n_min,
            "reason": "call_count_mismatch",
            "counts": {left_label: len(left_calls), right_label: len(right_calls)},
            left_label: left_calls[n_min].to_dict() if n_min < len(left_calls) else None,
            right_label: right_calls[n_min].to_dict() if n_min < len(right_calls) else None,
        }
    return None


def _warp_ff_vram_9497_mask(asm: th.RomSession, c: th.RomSession) -> np.ndarray | None:
    """Return a surgical boolean pixel mask for Konami's documented 1991 ROM quirk:
    `Call_000_2a46` ($2A6A) / `Call_000_2a6c` ($2A90) omit a bounds check when
    `$C427 == $FF` (warp_a_room absent), indexing past `$2047`/`$206B` so `BC = $9497`
    and writing `A = $20` (`TILE_WARP`) directly into live VRAM `$9497` (row 3, plane 1
    of BG tile `0x49`, e.g. `0xE7 -> 0x20` on Theme 0 or `0x54 -> 0x20` on Theme 3).

    Verifies that ALL OTHER 15 bytes of tile `0x49` (`$9490..$9496`, `$9498..$949F`)
    match identically between ASM and C, and masks ONLY the exact bit-columns where
    `(c_9497 ^ 0x20)` differs on row 3 (`y = tr * 8 + 3`) of BG tile `0x49` instances —
    NEVER masking uncorrupted columns or adjacent rows 2/4 so nearby corruption always fails.
    """
    c_9497 = c.read_u8(0x9497)
    if (
        asm.read_u8(0xC427) == 0xFF
        and asm.read_u8(0x9497) == 0x20
        and c_9497 != 0x20
        and asm.read_bytes(0x9490, 7) == c.read_bytes(0x9490, 7)
        and asm.read_bytes(0x9498, 8) == c.read_bytes(0x9498, 8)
    ):
        diff_bits = c_9497 ^ 0x20
        corrupt_cols = [bit for bit in range(8) if (diff_bits & (0x80 >> bit)) != 0]
        mask = np.zeros((144, 160), dtype=bool)
        for tr in range(16):
            for tc in range(20):
                if (
                    asm.read_u8(0x9800 + tr * 32 + tc) == 0x49
                    and c.read_u8(0x9800 + tr * 32 + tc) == 0x49
                ):
                    py = tr * 8 + 3
                    for col_off in corrupt_cols:
                        mask[py, tc * 8 + col_off] = True
        if mask.any():
            return mask
    return None


def _game_over_vram_936f_mask(asm: th.RomSession, c: th.RomSession) -> np.ndarray | None:
    """Return a surgical 8-pixel mask (`y=127, x=80..87`) for Konami's documented
    original-ROM Game Over quirk: Bank 6 `$7D0F` RLE is 879 bytes (`$9000..$936E`),
    leaving `$936F` (row 7 plane 1 of tile `0x36` at BG `(15, 10)`) with stale `0xFF`
    from prior dungeon VRAM because ASM does not clear VRAM before `Call_000_1dde`.
    """
    if (
        asm.read_u8(0x9800 + 15 * 32 + 10) == 0x36
        and c.read_u8(0x9800 + 15 * 32 + 10) == 0x36
        and asm.read_u8(0x936F) != 0
        and c.read_u8(0x936F) == 0
    ):
        mask = np.zeros((144, 160), dtype=bool)
        mask[127, 80:88] = True
        return mask
    return None


def _active_monster_pixel_mask(asm: th.RomSession) -> np.ndarray:
    """Boolean mask covering every active-room monster's 16x16 footprint cells."""
    mask = np.zeros((144, 160), dtype=bool)
    ar = asm.read_u8(0xC500)
    for m in th.extract_asm_monsters(asm):
        if m.room_id != ar:
            continue
        w, h = v35.FOOTPRINT_BY_CLASS.get(m.class_id, (1, 1))
        y0, y1 = max(0, m.row * 16), min(128, (m.row + h) * 16)
        x0, x1 = max(0, m.col * 16), min(160, (m.col + w) * 16)
        mask[y0:y1, x0:x1] = True
    return mask


def _quest_clear_q1_trophy_box_mask() -> np.ndarray:
    """Exact pixel bounding box `[y=72..103, x=16..151]` (4,352 px) of Q1 Monster
    Quest Clear's cycling monster trophy-parade showcase (BG monster portrait at
    $9922..$9965 + trophy index/name/stats OAM at $DA60..$DA9F, driven by LY
    scanline IRQ + suppressed $16DE cosmetic RNG). C intentionally does NOT port
    this trophy-parade sub-region (unported / NOT-COMPARED inside the box), while
    all remaining 18,688 px outside `[72:104, 16:152]` (player name, kill count,
    QUEST CLEAR banner, standing hero, brick walls, floor/candles) are verified
    0 px diff.
    """
    mask = np.zeros((144, 160), dtype=bool)
    mask[72:104, 16:152] = True
    return mask


def compare_settled_framebuffers(
    asm: th.RomSession,
    c: th.RomSession,
    *,
    phase: str,
    asm_frames: int = 16,
    c_samples: int = 8,
    step_frames: int = 2,
) -> dict[str, Any]:
    """Compare settled 160x144 RGB framebuffers over a short animation/blink cycle.

    Explicitly classifies every result:
      - `PIXEL-EXACT`:          0 differing pixels on the very first sampled pair.
      - `ANIM-CYCLE`:           0 differing pixels on a phase-aligned pair within the cycle.
      - `ANIM-FROZEN-PHASE`:    in TARGET_ADJ, AIM_CURSOR, ADJ_ITEM, or POPUP_ORB (when
                                monsters are present), 0 differing pixels across ALL
                                BG/HUD/player/reticule pixels outside frozen monster cells
                                (plus exact 4-corner reticule OAM in TARGET_ADJ).
      - `DOCUMENTED-EXCEPTION`: known strictly-bounded exception (`$9497` row-3 quirk,
                                Game Over 8-px `$936F` RLE-end quirk, Q1 Monster Quest Clear
                                trophy-showcase box `[72:104, 16:152]`).
      - `NOT-COMPARED`:         explicitly disclosed non-compared transient cutscene (e.g.
                                Konami boot crawl before settled Title Screen).
      - `MISMATCH`:             unexpected visual divergence (fails parity).
    """
    # Settled Quest Clear screen ($C008==9, $C009==4):
    #   - Q2 Gold, Q3 Orb, Q4 Fairy -> 0/23,040 px (PIXEL-EXACT / ANIM-CYCLE)
    #   - Q1 Monster -> 0 px outside exact trophy-showcase box [72:104, 16:152]
    if phase == "CLEARED":
        first_a = v35._capture_fb(asm)
        first_c = v35._capture_fb(c)
        first_diff = int(np.any(first_a != first_c, axis=2).sum())
        qt = asm.read_u8(0xC101)
        if first_diff == 0:
            return {
                "ok": True,
                "tier": "PIXEL-EXACT",
                "min_diff_px": 0,
                "first_diff_px": 0,
                "best_a": first_a,
                "best_c": first_c,
            }
        # Sample full 64f standing-hero / 32f fairy-flap animation cycle
        a_fbs = [first_a]
        for _ in range(36):
            asm.tick(2)
            a_fbs.append(v35._capture_fb(asm))
        c_fbs = [first_c]
        for _ in range(36):
            c.tick(2)
            c_fbs.append(v35._capture_fb(c))

        if qt == 1:
            trophy_mask = _quest_clear_q1_trophy_box_mask()
            best_out = first_diff
            best_in = 0
            best_a, best_c = first_a, first_c
            for af in a_fbs:
                for cf in c_fbs:
                    dm = np.any(af != cf, axis=2)
                    out_px = int((dm & (~trophy_mask)).sum())
                    if out_px < best_out:
                        best_out = out_px
                        best_in = int((dm & trophy_mask).sum())
                        best_a, best_c = af, cf
                        if best_out == 0:
                            break
                if best_out == 0:
                    break
            return {
                "ok": best_out == 0,
                "tier": "DOCUMENTED-EXCEPTION" if best_out == 0 else "MISMATCH",
                "min_diff_px": best_out,
                "first_diff_px": first_diff,
                "exception_note": (
                    f"Q1 Monster Quest Clear trophy-showcase box [y=72..103, x=16..151] "
                    f"({best_in}px inside; {best_out}px outside)"
                ),
                "best_a": best_a,
                "best_c": best_c,
            }

        best = first_diff
        best_a, best_c = first_a, first_c
        for af in a_fbs:
            for cf in c_fbs:
                d = int(np.any(af != cf, axis=2).sum())
                if d < best:
                    best = d
                    best_a, best_c = af, cf
                    if best == 0:
                        return {
                            "ok": True,
                            "tier": "ANIM-CYCLE",
                            "min_diff_px": 0,
                            "first_diff_px": first_diff,
                            "best_a": best_a,
                            "best_c": best_c,
                        }
        return {
            "ok": False,
            "tier": "MISMATCH",
            "min_diff_px": best,
            "first_diff_px": first_diff,
            "best_a": best_a,
            "best_c": best_c,
        }

    first_a = v35._capture_fb(asm)
    first_c = v35._capture_fb(c)
    first_diff = int(np.any(first_a != first_c, axis=2).sum())

    if first_diff == 0:
        return {
            "ok": True,
            "tier": "PIXEL-EXACT",
            "min_diff_px": 0,
            "first_diff_px": 0,
            "best_a": first_a,
            "best_c": first_c,
        }

    # Stat Popup ($C125=$0E) now renders ASM Call_000_1066's exact 6-sprite portrait reaction
    # (8f half-period for kinds 0..5, 16f for kind 6) and poison footer icon: require 0/23,040 px!
    if phase == "POPUP_STAT":
        asm_frames = max(asm_frames, 20)
        c_samples = max(c_samples, 18)

    if phase == "GAME_OVER":
        go_mask = _game_over_vram_936f_mask(asm, c)
        diff_mask = np.any(first_a != first_c, axis=2)
        if go_mask is not None:
            outside = int((diff_mask & (~go_mask)).sum())
            inside = int((diff_mask & go_mask).sum())
            return {
                "ok": outside == 0,
                "tier": "DOCUMENTED-EXCEPTION" if outside == 0 else "MISMATCH",
                "min_diff_px": outside,
                "first_diff_px": first_diff,
                "exception_note": f"Game Over exact $936F RLE-end quirk y=127,x=80..87 ({inside}px; outside={outside}px)",
                "best_a": first_a,
                "best_c": first_c,
            }
        return {
            "ok": False,
            "tier": "MISMATCH",
            "min_diff_px": first_diff,
            "first_diff_px": first_diff,
            "best_a": first_a,
            "best_c": first_c,
        }

    a_fbs = [first_a]
    for _ in range(max(0, asm_frames - 1)):
        asm.tick(step_frames)
        a_fbs.append(v35._capture_fb(asm))

    c_fbs = [first_c]
    for _ in range(max(0, c_samples - 1)):
        c.tick(step_frames)
        c_fbs.append(v35._capture_fb(c))

    best = first_diff
    best_a, best_c = first_a, first_c
    for af in a_fbs:
        for cf in c_fbs:
            d = int(np.any(af != cf, axis=2).sum())
            if d < best:
                best = d
                best_a, best_c = af, cf
                if best == 0:
                    return {
                        "ok": True,
                        "tier": "ANIM-CYCLE",
                        "min_diff_px": 0,
                        "first_diff_px": first_diff,
                        "best_a": best_a,
                        "best_c": best_c,
                    }

    # Stage 2 fallback for live dungeon rooms with multi-period BG animations
    # (16f water scroll / 64f pulse tiles / 128f Mode-3 `$9400` 8-bit rotation) combined
    # with 32f monster idle toggles or 16f reticule blink: extend ASM to 136f and C to
    # 64f (with 1f parity shift) while STILL requiring exact 0/23,040 px match (or 0 px
    # outside frozen monster cells in TARGET_ADJ/POPUP_ORB).
    if phase in ("EXPLORE", "TARGET_ADJ", "AIM_CURSOR", "ADJ_ITEM", "POPUP_ORB") and best > 0:
        for _ in range(52):
            asm.tick(2)
            a_fbs.append(v35._capture_fb(asm))
        c.tick(1)
        c_fbs.append(v35._capture_fb(c))
        for _ in range(28):
            c.tick(2)
            c_fbs.append(v35._capture_fb(c))
        for af in a_fbs:
            for cf in c_fbs:
                d = int(np.any(af != cf, axis=2).sum())
                if d < best:
                    best = d
                    best_a, best_c = af, cf
                    if best == 0:
                        return {
                            "ok": True,
                            "tier": "ANIM-CYCLE",
                            "min_diff_px": 0,
                            "first_diff_px": first_diff,
                            "best_a": best_a,
                            "best_c": best_c,
                        }

    # Surgical check for Konami 1991 original-ROM $2A46/$2A6C warp==$FF VRAM $9497=0x20 quirk
    quirk_mask = (
        _warp_ff_vram_9497_mask(asm, c)
        if phase in ("EXPLORE", "TARGET_ADJ", "AIM_CURSOR", "ADJ_ITEM", "POPUP_ORB")
        else None
    )
    if quirk_mask is not None:
        best_excl = best
        for af in a_fbs:
            for cf in c_fbs:
                dm = np.any(af != cf, axis=2)
                excl = int((dm & (~quirk_mask)).sum())
                if excl < best_excl:
                    best_excl = excl
                    best_a, best_c = af, cf
                    if best_excl == 0:
                        return {
                            "ok": True,
                            "tier": "DOCUMENTED-EXCEPTION",
                            "min_diff_px": 0,
                            "first_diff_px": first_diff,
                            "exception_note": (
                                f"Original ROM $2A46/$2A6C warp==$FF VRAM $9497 quirk "
                                f"({best}px in tile 0x49 row 3 cols {{0,1,5,6,7}}; 0px elsewhere)"
                            ),
                            "best_a": best_a,
                            "best_c": best_c,
                        }

    # In TARGET_ADJ, AIM_CURSOR, ADJ_ITEM, and POPUP_ORB, both ASM and C freeze monster
    # idle animation on whichever idle frame was active at entry, and in TARGET_ADJ /
    # AIM_CURSOR / ADJ_ITEM the 32-VBlank reticule blink ($C033) can lock at opposite
    # relative phase to a 32-VBlank Mode 1/2 water-scroll BG ($C25C) so their joint
    # 8-of-16 pairs are disjoint. Verify strictly 0 px diff across ALL BG/water/HUD/player
    # pixels outside active monster cells (and, ONLY after proving exact 4/4 reticule
    # OAM positions, 2-state {0x2C, 0x2E} blink sets, and exact pixel hashes vs ASM,
    # outside the exact 4 verified 8x16 reticule sprite boxes).
    if phase in ("TARGET_ADJ", "AIM_CURSOR", "ADJ_ITEM", "POPUP_ORB"):
        mon_mask = _active_monster_pixel_mask(asm)
        if phase in ("TARGET_ADJ", "AIM_CURSOR", "ADJ_ITEM"):
            _, a_valid_pos, _ = v35.sample_asm_visuals_over_cycle(asm, samples=16, step_frames=2)
            c_ppu = v35.capture_ppu_snapshot(c)
            ret_sprites = [s for s in c_ppu.sprites if s.tile in (0x2C, 0x2E)]
            ret_ok = len(ret_sprites) == 4 and all(
                s.pixel_hash in a_valid_pos.get((s.y, s.x), set()) for s in ret_sprites
            )
            ret_mask = np.zeros((144, 160), dtype=bool)
            if ret_ok:
                for s in ret_sprites:
                    y0, y1 = max(0, s.y - 16), min(144, s.y)
                    x0, x1 = max(0, s.x - 8), min(160, s.x)
                    ret_mask[y0:y1, x0:x1] = True
            eff_mask = mon_mask | ret_mask if ret_ok else mon_mask
            if quirk_mask is not None:
                eff_mask = eff_mask | quirk_mask
            if eff_mask.any():
                best_out = best
                for af in a_fbs:
                    for cf in c_fbs:
                        dm = np.any(af != cf, axis=2)
                        out_px = int((dm & (~eff_mask)).sum())
                        if out_px < best_out:
                            best_out = out_px
                            best_a, best_c = af, cf
                            if best_out == 0:
                                break
                    if best_out == 0:
                        break
                if best_out == 0 and ret_ok:
                    return {
                        "ok": True,
                        "tier": "ANIM-FROZEN-PHASE",
                        "min_diff_px": 0,
                        "first_diff_px": first_diff,
                        "exception_note": (
                            f"{phase} frozen monster/reticule relative phase "
                            f"({best}px inside verified monster/reticule boxes; 0px outside + 4/4 reticule OAM exact)"
                        ),
                        "best_a": best_a,
                        "best_c": best_c,
                    }
        elif mon_mask.any():
            eff_mask = mon_mask | quirk_mask if quirk_mask is not None else mon_mask
            best_out = best
            for af in a_fbs:
                for cf in c_fbs:
                    dm = np.any(af != cf, axis=2)
                    out_px = int((dm & (~eff_mask)).sum())
                    if out_px < best_out:
                        best_out = out_px
                        best_a, best_c = af, cf
                        if best_out == 0:
                            break
                if best_out == 0:
                    break
            if best_out == 0:
                return {
                    "ok": True,
                    "tier": "ANIM-FROZEN-PHASE",
                    "min_diff_px": 0,
                    "first_diff_px": first_diff,
                    "exception_note": (
                        f"POPUP_ORB frozen monster idle frame phase "
                        f"({best}px inside monster cell; 0px across full HUD + room BG + player)"
                    ),
                    "best_a": best_a,
                    "best_c": best_c,
                }

    return {
        "ok": False,
        "tier": "MISMATCH",
        "min_diff_px": best,
        "first_diff_px": first_diff,
        "best_a": best_a,
        "best_c": best_c,
    }


def _save_diff_heatmap(bundle_dir: Path, best_a: np.ndarray, best_c: np.ndarray, name: str = "visual_diff_heatmap.png") -> str:
    """Save a 3x upscaled visual diff heatmap PNG into the bundle."""
    diff_mask = np.any(best_a != best_c, axis=2)
    vis = best_c.copy()
    vis[diff_mask] = np.array([255, 0, 128], dtype=np.uint8)
    img = Image.fromarray(vis, mode="RGB").resize((160 * 3, 144 * 3), resample=0)
    out = bundle_dir / name
    img.save(out)
    return out.name


# ---------------------------------------------------------------------------
# Synchronized Action Execution & Deterministic Multi-Floor Quest Explorer
# ---------------------------------------------------------------------------

def _asm_tap_action(asm: th.RomSession, action: str) -> None:
    """Execute one dungeon action on ASM and wait until settled at an acceptable terminal state."""
    acceptable = (1, 2, 3, 4, 5, 6, 7, 8, 9, 0x0A, 0x0B, 0x0E, 0x0F, 0x10, 0x11, 0x18)
    if "+" in action:
        btns = action.split("+")
        for b in btns:
            asm.button_press(b)
        asm.tick(6)
        for b in reversed(btns):
            asm.button_release(b)
        asm.tick(12)
    else:
        asm.tap(action, hold=6, wait=12)

    for _ in range(2200):
        c008 = asm.read_u8(0xC008)
        c009 = asm.read_u8(0xC009)
        if c008 in (0, 4) and c009 == 2:
            asm.tick(4)
            return
        if c008 == 9 and c009 == 4:
            asm.tick(16)
            return
        if c008 == 10 and c009 == 2:
            asm.tick(4)
            return
        c100 = asm.read_u8(0xC100)
        c125 = asm.read_u8(0xC125)
        lcdc = asm.read_u8(0xFF40)
        if (lcdc & 0x80) != 0 and c100 == 1 and c125 in acceptable:
            if c125 == 0x0E:
                th.wait_asm_ready(asm, (0x0E,), max_frames=240, label=f"dual_asm_stat_{action}")
                return
            if c125 == 0x18 and asm.read_u8(0xC540) != 0:
                asm.tick(1)
                continue
            asm.tick(4)
            if asm.read_u8(0xC100) == 1 and asm.read_u8(0xC125) == c125:
                return
        asm.tick(1)

    raise th.ReadinessTimeoutError(
        f"ASM dual-parity settle timeout after action={action!r}: "
        f"$C008={asm.read_u8(0xC008)}/$C009={asm.read_u8(0xC009)} "
        f"$C100={asm.read_u8(0xC100)} $C125=0x{asm.read_u8(0xC125):02X}"
    )


def _c_tap_action(c: th.RomSession, layout: th.GameModelLayout, action: str) -> None:
    """Execute one dungeon action on deterministic C ROM and wait until settled."""
    if "+" in action:
        btns = action.split("+")
        for b in btns:
            c.button_press(b)
        c.tick(4)
        for b in reversed(btns):
            c.button_release(b)
        c.tick(2)
    else:
        c.tap(action, hold=4, wait=2)
    th.wait_c_ready(
        c,
        layout,
        acceptable_scenes=(0, 1, 10),
        acceptable_substates=(0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
        min_ticks=3,
        max_frames=1200,
        label=f"dual_c_{action}",
    )


def _is_closed_chest(cell: Any) -> bool:
    return isinstance(cell, str) and cell.startswith("OV:0x") and (int(cell[5:], 16) & 0x80) != 0


def _is_open_item(cell: Any) -> bool:
    return isinstance(cell, str) and cell.startswith("OV:0x") and (int(cell[5:], 16) & 0x80) == 0


def _is_blocked_tile(cell: Any) -> bool:
    return (isinstance(cell, int) and (cell in SOLID_TILES or cell in HAZARD_TILES)) or _is_closed_chest(cell)


def _bfs_first_step(
    tiles: tuple[tuple[Any, ...], ...],
    sr: int,
    sc: int,
    targets: set[tuple[int, int]],
    blocked: set[tuple[int, int]],
) -> str | None:
    if (sr, sc) in targets:
        return None
    q: deque[tuple[int, int, str | None]] = deque([(sr, sc, None)])
    vis: set[tuple[int, int]] = {(sr, sc)}
    while q:
        r, cc, first = q.popleft()
        for bname, dr, dc in CARDINAL_DIRS:
            nr, nc = r + dr, cc + dc
            if 0 <= nr < 8 and 0 <= nc < 10 and (nr, nc) not in vis:
                if (nr, nc) in targets:
                    return first or bname
                if _is_blocked_tile(tiles[nr][nc]):
                    continue
                if (nr, nc) in blocked:
                    continue
                vis.add((nr, nc))
                q.append((nr, nc, first or bname))
    return None


class ParityDungeonExplorer:
    """Deterministic multi-room, multi-floor Cave Noire player driven strictly
    from the synchronized `NormalizedSnapshot` (zero peeking at unvisited rooms).

    Exercises:
      - Pause Menu open/close, Item Menu open/close, optional item Drop + re-pickup
      - Opening closed chests (bump into chest -> TARGET_ADJ -> A)
      - Picking up Gold, Orbs, Keys, Swords, Shields, Heals
      - Using Heal when HP is low, using Key on adjacent Fairy Cage (`0x22`)
      - Multi-turn combat, room transitions (corridors + Warps `0x20`), stairs descent
      - Navigating back to Exit Door (`0x11`) once `quest_complete == 1` to clear!
    """

    def __init__(self, quest_type: int, *, exercise_drop: bool = False, exercise_pause: bool = True) -> None:
        self.quest_type = quest_type
        self.exercise_drop = exercise_drop
        self.exercise_pause = exercise_pause
        self.did_pause = False
        self.did_drop = False
        self.floor_seen = -1
        self.visited_exits: set[tuple[int, str]] = set()
        self.room_adj: dict[tuple[int, str], int] = {}
        self.room_has_exit: dict[int, bool] = {}
        self.room_has_stairs: dict[int, bool] = {}
        self.room_has_cage: dict[int, bool] = {}
        self.room_has_warp: dict[int, bool] = {}
        self.prev_room: int | None = None
        self.last_dir: str | None = None
        self.last_was_warp_a = False
        self.pending_action: tuple[str, int] | None = None  # ("use"|"drop", slot)
        self.floors_visited: set[int] = set()
        self.rooms_visited: set[tuple[int, int]] = set()
        self.events_exercised: set[str] = set()

    def _route_to_rooms(self, cur_rid: int, target_rids: set[int]) -> str | None:
        rq: deque[tuple[int, str | None]] = deque([(cur_rid, None)])
        rv: set[int] = {cur_rid}
        while rq:
            cr, fd = rq.popleft()
            if cr in target_rids and fd is not None:
                return fd
            for dn in ("up", "down", "left", "right", "warp"):
                nr = self.room_adj.get((cr, dn))
                if nr and nr not in rv:
                    rv.add(nr)
                    rq.append((nr, fd or dn))
        return None

    def _step_via_edge(
        self,
        edge: str,
        tiles: tuple[tuple[Any, ...], ...],
        pr: int,
        pc: int,
        mpos: set[tuple[int, int]],
    ) -> str | None:
        if edge == "warp":
            if tiles[pr][pc] == 0x20:
                return "a"
            wpos = {(r, cc) for r in range(8) for cc in range(10) if tiles[r][cc] == 0x20}
            return _bfs_first_step(tiles, pr, pc, wpos, mpos) or _bfs_first_step(tiles, pr, pc, wpos, set())
        bcells = {
            (r, cc)
            for r in range(8)
            for cc in range(10)
            if (
                (edge == "up" and r == 0)
                or (edge == "down" and r == 7)
                or (edge == "left" and cc == 0)
                or (edge == "right" and cc == 9)
            )
            and not _is_blocked_tile(tiles[r][cc])
        }
        if (pr, pc) in bcells:
            return edge
        return _bfs_first_step(tiles, pr, pc, bcells, mpos) or _bfs_first_step(tiles, pr, pc, bcells, set())

    def choose_action(
        self,
        snap: de.NormalizedSnapshot,
        step_idx: int,
        *,
        item_menu_action: int = 0,
        item_menu_cursor: int = 0,
    ) -> str:
        flr = snap.quest["floor"]
        rid = snap.player["active_room"]
        self.floors_visited.add(flr)
        self.rooms_visited.add((flr, rid))

        if flr != self.floor_seen:
            if self.floor_seen != -1:
                self.events_exercised.add(f"floor_descend_F{flr}")
            self.floor_seen = flr
            self.visited_exits.clear()
            self.room_adj.clear()
            self.room_has_exit.clear()
            self.room_has_stairs.clear()
            self.room_has_cage.clear()
            self.room_has_warp.clear()
            self.prev_room = None
            self.last_dir = None
            self.last_was_warp_a = False
        elif self.prev_room is not None and rid != self.prev_room:
            if self.last_was_warp_a:
                self.room_adj[(self.prev_room, "warp")] = rid
                self.room_adj[(rid, "warp")] = self.prev_room
                self.visited_exits.add((self.prev_room, "warp"))
                self.visited_exits.add((rid, "warp"))
                self.events_exercised.add("warp_transition")
            elif self.last_dir is not None:
                self.room_adj[(self.prev_room, self.last_dir)] = rid
                opp = OPP_DIR[self.last_dir]
                self.room_adj[(rid, opp)] = self.prev_room
                self.visited_exits.add((self.prev_room, self.last_dir))
                self.visited_exits.add((rid, opp))
                self.events_exercised.add("room_transition")

        pr, pc = snap.player["row"], snap.player["col"]
        tiles = snap.active_room_tiles
        mons = [m for m in snap.monsters if m["room_id"] == rid]
        mpos = {(m["row"], m["col"]) for m in mons}
        inv = list(snap.inventory)

        self.room_has_exit[rid] = any(tiles[r][cc] == 0x11 for r in range(8) for cc in range(10))
        self.room_has_stairs[rid] = any(tiles[r][cc] == 0x10 for r in range(8) for cc in range(10))
        self.room_has_cage[rid] = any(tiles[r][cc] == 0x22 for r in range(8) for cc in range(10))
        self.room_has_warp[rid] = any(tiles[r][cc] == 0x20 for r in range(8) for cc in range(10))
        if not self.room_has_warp[rid]:
            self.visited_exits.add((rid, "warp"))

        ph = snap.turn_phase
        act: str | None = None

        if ph in ("POPUP_GOLD", "POPUP_ITEM", "POPUP_STAT", "POPUP_ORB"):
            self.events_exercised.add(ph.lower())
            act = "a"
        elif ph == "TARGET_ADJ":
            self.events_exercised.add(f"target_{snap.target['kind'].lower()}")
            act = "a"
        elif ph == "ADJ_ITEM":
            self.events_exercised.add("adj_item_confirm")
            act = "a"
        elif ph in ("PAUSE_MENU", "PAUSE_MAP", "PAUSE_STATUS"):
            self.events_exercised.add("pause_menu")
            act = "b"
        elif ph == "ITEM_MENU":
            self.events_exercised.add("item_menu")
            if self.pending_action is not None:
                want_mode = 0 if self.pending_action[0] == "use" else 1
                act = "a" if item_menu_action == want_mode else "right"
            else:
                act = "b"
        elif ph == "ITEM_SLOT":
            if self.pending_action is None:
                act = "b"
            else:
                mode, want = self.pending_action
                if item_menu_cursor == want:
                    self.events_exercised.add(f"item_{mode}")
                    self.pending_action = None
                    act = "a"
                elif (item_menu_cursor >> 2) != (want >> 2):
                    act = "down"
                elif (item_menu_cursor & 3) < (want & 3):
                    act = "right"
                else:
                    act = "left"
        elif ph == "EXPLORE":
            # Optional once-per-run Pause Menu probe on step 2
            if self.exercise_pause and not self.did_pause and step_idx == 2:
                self.did_pause = True
                act = "start"
            # Optional once-per-run safe Drop probe (on clean floor tile with no overlay)
            elif (
                self.exercise_drop
                and not self.did_drop
                and step_idx >= 4
                and tiles[pr][pc] == 0x09
                and any(it not in (0, 0x07, 0x14, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D, 0x1E, 0x1F) for it in inv)
            ):
                for s_i, it in enumerate(inv):
                    if it not in (0, 0x07, 0x14, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D, 0x1E, 0x1F):
                        self.did_drop = True
                        self.pending_action = ("drop", s_i)
                        act = "a"
                        break
            # Heal when HP drops to <= max(4, max_hp // 2)
            elif snap.player["hp"] <= max(4, snap.player["max_hp"] // 2) and (1 in inv or 0x0B in inv):
                hslot = inv.index(1) if 1 in inv else inv.index(0x0B)
                self.pending_action = ("use", hslot)
                act = "a"
            # Use Key next to Fairy cage (`0x22`)
            elif 0x14 in inv and any(
                0 <= pr + dr < 8 and 0 <= pc + dc < 10 and tiles[pr + dr][pc + dc] == 0x22
                for _, dr, dc in CARDINAL_DIRS
            ):
                self.pending_action = ("use", inv.index(0x14))
                act = "a"
            # Exit Door when quest complete
            elif snap.quest["quest_complete"] and tiles[pr][pc] == 0x11:
                act = "a"
            # Standing on exposed pickup
            elif _is_open_item(tiles[pr][pc]):
                ov_id = int(tiles[pr][pc][5:], 16)
                if ov_id in (0x10, 0x11) or 0 in inv:
                    act = "a"
                elif (self.quest_type == 3 and ov_id == 0x07) or (self.quest_type == 4 and ov_id == 0x14):
                    for s_i, it in enumerate(inv):
                        if it not in (0, 0x07, 0x14):
                            self.pending_action = ("drop", s_i)
                            act = "a"
                            break

            # Adjacent to closed chest -> bump INTO chest to enter TARGET_ADJ
            if act is None:
                for bn, dr, dc in CARDINAL_DIRS:
                    nr, nc = pr + dr, pc + dc
                    if 0 <= nr < 8 and 0 <= nc < 10 and _is_closed_chest(tiles[nr][nc]):
                        act = bn
                        break

            if act is None:
                # 1. Quest complete -> route to Exit Door
                if snap.quest["quest_complete"]:
                    if self.room_has_exit.get(rid):
                        ex_pos = {(r, cc) for r in range(8) for cc in range(10) if tiles[r][cc] == 0x11}
                        act = _bfs_first_step(tiles, pr, pc, ex_pos, mpos) or _bfs_first_step(tiles, pr, pc, mpos, set())
                    else:
                        ex_rooms = {r for r, v in self.room_has_exit.items() if v}
                        edge = self._route_to_rooms(rid, ex_rooms) if ex_rooms else None
                        if edge:
                            act = self._step_via_edge(edge, tiles, pr, pc, mpos) or _bfs_first_step(tiles, pr, pc, mpos, set())

                # 2. Have Key -> route to Fairy Cage
                if act is None and 0x14 in inv:
                    if self.room_has_cage.get(rid):
                        adj_cage = {
                            (r + dr, cc + dc)
                            for r in range(8)
                            for cc in range(10)
                            if tiles[r][cc] == 0x22
                            for _, dr, dc in CARDINAL_DIRS
                            if 0 <= r + dr < 8 and 0 <= cc + dc < 10 and not _is_blocked_tile(tiles[r + dr][cc + dc])
                        }
                        act = _bfs_first_step(tiles, pr, pc, adj_cage, mpos) or _bfs_first_step(tiles, pr, pc, mpos, set())
                    else:
                        c_rooms = {r for r, v in self.room_has_cage.items() if v}
                        edge = self._route_to_rooms(rid, c_rooms) if c_rooms else None
                        if edge:
                            act = self._step_via_edge(edge, tiles, pr, pc, mpos) or _bfs_first_step(tiles, pr, pc, mpos, set())

                # 3. Exposed pickup or adjacent cell to closed chest in active room
                if act is None:
                    tgts: set[tuple[int, int]] = set()
                    for r in range(8):
                        for cc in range(10):
                            cell = tiles[r][cc]
                            if _is_closed_chest(cell):
                                for _, dr, dc in CARDINAL_DIRS:
                                    nr, nc = r + dr, cc + dc
                                    if 0 <= nr < 8 and 0 <= nc < 10 and not _is_blocked_tile(tiles[nr][nc]):
                                        tgts.add((nr, nc))
                            elif _is_open_item(cell) and (r, cc) != (pr, pc):
                                ov = int(cell[5:], 16)
                                if (
                                    ov in (0x10, 0x11)
                                    or 0 in inv
                                    or (self.quest_type == 3 and ov == 0x07)
                                    or (self.quest_type == 4 and ov == 0x14)
                                ):
                                    tgts.add((r, cc))
                    if tgts:
                        act = _bfs_first_step(tiles, pr, pc, tgts, mpos) or _bfs_first_step(tiles, pr, pc, mpos, set())

                # 4. Hunt monsters in Q1 Monster quest
                if act is None and mons and self.quest_type == 1:
                    act = _bfs_first_step(tiles, pr, pc, mpos, set())

                # 5. Explore unvisited room exits or warp
                if act is None:
                    for dn in ("up", "down", "left", "right", "warp"):
                        if (rid, dn) in self.visited_exits:
                            continue
                        step_e = self._step_via_edge(dn, tiles, pr, pc, mpos)
                        if step_e:
                            act = step_e
                            break
                        self.visited_exits.add((rid, dn))

                # 6. Route to another room with unvisited exits/warp, else descend stairs
                if act is None:
                    want_rooms = {
                        r_id
                        for r_id in self.room_has_stairs
                        if any(
                            (r_id, d) not in self.visited_exits and (r_id, d) not in self.room_adj
                            for d in ("up", "down", "left", "right", "warp")
                        )
                    }
                    if not want_rooms:
                        want_rooms = {r_id for r_id, v in self.room_has_stairs.items() if v}
                    if (
                        rid in want_rooms
                        and self.room_has_stairs.get(rid)
                        and not any(
                            (rid, d) not in self.visited_exits and (rid, d) not in self.room_adj
                            for d in ("up", "down", "left", "right", "warp")
                        )
                    ):
                        if tiles[pr][pc] == 0x10:
                            act = "a"
                        else:
                            stp = {(r, cc) for r in range(8) for cc in range(10) if tiles[r][cc] == 0x10}
                            act = _bfs_first_step(tiles, pr, pc, stp, mpos) or _bfs_first_step(tiles, pr, pc, mpos, set())
                    elif want_rooms:
                        edge = self._route_to_rooms(rid, want_rooms)
                        if edge:
                            act = self._step_via_edge(edge, tiles, pr, pc, mpos) or _bfs_first_step(tiles, pr, pc, mpos, set())

                if act is None and mons:
                    act = _bfs_first_step(tiles, pr, pc, mpos, set())
                if act is None:
                    act = "b"

        assert act is not None
        self.prev_room = rid
        self.last_dir = act if act in ("up", "down", "left", "right") else None
        self.last_was_warp_a = act == "a" and tiles[pr][pc] == 0x20
        return act


# ---------------------------------------------------------------------------
# Core Side-by-Side Uninterrupted Cold-Boot Dual Parity Runner
# ---------------------------------------------------------------------------

def _wait_asm_guild_after_outcome(asm: th.RomSession, label: str) -> None:
    """Press A on ASM Quest Clear (multi-stage Bank1_6B95 celebration) / Game Over
    screen and wait cleanly for Guild ($C008=4, $C009=2).
    """
    for _ in range(10):
        asm.tap("a", 6, 40)
        for _ in range(120):
            asm.tick(1)
            if asm.read_u8(0xC008) == 4 and asm.read_u8(0xC009) == 2:
                asm.tick(6)
                return
    raise th.ReadinessTimeoutError(
        f"ASM failed to return to Guild after outcome ({label}): "
        f"$C008={asm.read_u8(0xC008)}/$C009={asm.read_u8(0xC009)}"
    )


def _enter_quest_from_guild_synced(
    asm: th.RomSession,
    c: th.RomSession,
    layout: th.GameModelLayout,
    det_log_addr: int,
    asm_tracer: th.AsmRngTracer,
    quest_type: int,
    *,
    check_visuals: bool,
    menu_visual_tiers: dict[str, str],
    prefix: str,
    prev_asm_rng_n: int,
    prev_c_rng_total: int,
    fail_fn,
) -> tuple[int, int, dict[str, Any] | None]:
    """Navigate Guild -> Quest Select -> Level Select -> Confirm -> Character Sheet
    -> Item Loadout -> B1F synchronously on ASM_DET and GB_C_DET with ZERO reseeding.
    Verifies menu state, visual tiers (including Character Sheet & Item Loadout!),
    and starting-inventory RNG call stream equality.
    """
    qname = s32.QUEST_LABELS.get(quest_type, f"q{quest_type}")
    asm.tap("a", 6, 40)
    c.tap("a", 6, 25)

    # Read current map cursor (may already be on a prior quest after returning to Guild!)
    am0, cm0 = th.extract_asm_menu_state(asm), th.extract_c_menu_state(c, layout)
    if (am0.map_selection, am0.name, am0.rng_state) != (cm0.map_selection, cm0.name, cm0.rng_state):
        return prev_asm_rng_n, prev_c_rng_total, fail_fn(
            "MENU_STATE_MISMATCH",
            f"{prefix}_quest_select_entry",
            f"Quest Select entry mismatch: ASM={(am0.map_selection, am0.rng_state)} vs C={(cm0.map_selection, cm0.rng_state)}",
        )

    # Move map cursor from current quest_type (`am0.map_selection` 1..4) to target `quest_type`
    cur_pos = {1: (1, 0), 2: (0, 0), 3: (0, 1), 4: (1, 1)}[am0.map_selection]
    dst_pos = {1: (1, 0), 2: (0, 0), 3: (0, 1), 4: (1, 1)}[quest_type]
    if cur_pos[0] != dst_pos[0]:
        btn = "up" if dst_pos[0] == 0 else "down"
        asm.tap(btn, 6, 20)
        c.tap(btn, 6, 20)
    if cur_pos[1] != dst_pos[1]:
        btn = "left" if dst_pos[1] == 0 else "right"
        asm.tap(btn, 6, 20)
        c.tap(btn, 6, 20)

    am, cm = th.extract_asm_menu_state(asm), th.extract_c_menu_state(c, layout)
    if (am.map_selection, am.name, am.rng_state) != (cm.map_selection, cm.name, cm.rng_state):
        return prev_asm_rng_n, prev_c_rng_total, fail_fn(
            "MENU_STATE_MISMATCH",
            f"{prefix}_quest_select",
            f"Quest Select mismatch: ASM={(am.map_selection, am.name, hex(am.rng_state))} vs C={(cm.map_selection, cm.name, hex(cm.rng_state))}",
        )
    if check_visuals:
        vis = compare_settled_framebuffers(asm, c, phase="QUEST_SELECT", asm_frames=16, c_samples=8)
        menu_visual_tiers[f"{prefix}QUEST_SELECT"] = vis["tier"]
        if not vis["ok"]:
            return prev_asm_rng_n, prev_c_rng_total, fail_fn(
                "VISUAL_MISMATCH",
                f"{prefix}_menu_quest_select",
                f"Quest Select visual diff={vis['min_diff_px']}px",
                best_a=vis["best_a"],
                best_c=vis["best_c"],
            )

    # Lock Quest -> Level Select -> Confirm
    asm.replay([("a", 6, 25), ("a", 6, 35)])
    c.replay([("a", 6, 20), ("a", 6, 25)])
    am, cm = th.extract_asm_menu_state(asm), th.extract_c_menu_state(c, layout)
    if (am.quest_type, am.quest_level, am.quest_target, am.rng_state) != (
        cm.quest_type, cm.quest_level, cm.quest_target, cm.rng_state
    ):
        return prev_asm_rng_n, prev_c_rng_total, fail_fn(
            "MENU_STATE_MISMATCH",
            f"{prefix}_quest_confirm",
            f"Quest Confirm mismatch: ASM={(am.quest_type, am.quest_level, am.quest_target)} vs C={(cm.quest_type, cm.quest_level, cm.quest_target)}",
        )
    if check_visuals:
        vis = compare_settled_framebuffers(asm, c, phase="QUEST_CONFIRM", asm_frames=16, c_samples=8)
        menu_visual_tiers[f"{prefix}QUEST_CONFIRM"] = vis["tier"]
        if not vis["ok"]:
            return prev_asm_rng_n, prev_c_rng_total, fail_fn(
                "VISUAL_MISMATCH",
                f"{prefix}_menu_quest_confirm",
                f"Quest Confirm visual diff={vis['min_diff_px']}px",
                best_a=vis["best_a"],
                best_c=vis["best_c"],
            )

    # Confirm OK -> Character Sheet (verified 0/23,040 px ANIM-CYCLE across full 128f 4-phase eye blink!)
    asm.tap("a", 6, 45)
    c.tap("a", 6, 25)
    if check_visuals:
        vis = compare_settled_framebuffers(asm, c, phase="CHARACTER_SHEET", asm_frames=68, c_samples=4)
        menu_visual_tiers[f"{prefix}CHARACTER_SHEET"] = vis["tier"]
        if not vis["ok"]:
            return prev_asm_rng_n, prev_c_rng_total, fail_fn(
                "VISUAL_MISMATCH",
                f"{prefix}_menu_character_sheet",
                f"Character Sheet visual diff={vis['min_diff_px']}px",
                best_a=vis["best_a"],
                best_c=vis["best_c"],
            )

    # Character Sheet -> Item Loadout (rolls starting tree-blessing inventory; verified 0/23,040 px!)
    asm.replay([("a", 6, 45), ("wait", 260)])
    c.replay([("a", 6, 25), ("wait", 260)])

    am, cm = th.extract_asm_menu_state(asm), th.extract_c_menu_state(c, layout)
    if (am.inventory, am.rng_state) != (cm.inventory, cm.rng_state):
        return prev_asm_rng_n, prev_c_rng_total, fail_fn(
            "LOADOUT_MISMATCH",
            f"{prefix}_item_loadout",
            f"Item Loadout mismatch: ASM inv={am.inventory} rng=0x{am.rng_state:04X} vs C inv={cm.inventory} rng=0x{cm.rng_state:04X}",
        )

    if check_visuals:
        vis = compare_settled_framebuffers(asm, c, phase="ITEM_LOADOUT", asm_frames=12, c_samples=4)
        menu_visual_tiers[f"{prefix}ITEM_LOADOUT"] = vis["tier"]
        if not vis["ok"]:
            return prev_asm_rng_n, prev_c_rng_total, fail_fn(
                "VISUAL_MISMATCH",
                f"{prefix}_menu_item_loadout",
                f"Item Loadout visual diff={vis['min_diff_px']}px",
                best_a=vis["best_a"],
                best_c=vis["best_c"],
            )

    # Strict RNG call-stream comparison across starting inventory roll
    asm_tracer.assert_healthy()
    a_calls_lo = asm_tracer.calls[prev_asm_rng_n:]
    c_total_lo, _, c_calls_lo = th.read_c_det_rng_log(
        c, det_log_addr, prev_total=prev_c_rng_total, advance_cursor=True
    )
    rng_diff = compare_rng_call_streams("ASM_DET", a_calls_lo, "GB_C_DET", c_calls_lo)
    if rng_diff is not None:
        return prev_asm_rng_n, prev_c_rng_total, fail_fn(
            "RNG_CALL_MISMATCH",
            f"{prefix}_item_loadout",
            f"Item Loadout RNG call stream mismatch: {rng_diff}",
            rng_diff=rng_diff,
        )
    prev_asm_rng_n = len(asm_tracer.calls)
    prev_c_rng_total = c_total_lo

    # Enter Dungeon B1F
    asm.tap("a", 6, 20)
    th.wait_asm_ready(asm, (1, 6, 7), max_frames=360, label=f"dual_asm_enter_b1f_{prefix}{qname}")
    c.tap("a", 6, 2)
    th.wait_c_ready(
        c, layout, acceptable_scenes=(10,), acceptable_substates=(0, 1), min_ticks=3, max_frames=240,
        label=f"dual_c_enter_b1f_{prefix}{qname}",
    )
    return prev_asm_rng_n, prev_c_rng_total, None


def run_cold_boot_dual_parity_trace(
    *,
    quest_type: int,
    seed: int,
    max_dungeon_steps: int,
    layout: th.GameModelLayout,
    det_log_addr: int,
    check_visuals: bool,
    repro_cmd: str,
    exercise_drop: bool = False,
    exercise_pause: bool = True,
    chain_second_quest: int | None = None,
    second_quest_steps: int = 8,
) -> dict[str, Any]:
    """Run `asm_deterministic.gb` and `cave_noire_c_deterministic.gb` side by side
    from cold boot through menus, starting inventory roll, Floor 1..N generation,
    and uninterrupted dungeon play (up to natural Quest Clear / Game Over, plus
    optional uninterrupted Return to Guild -> SRAM persistence -> 2nd Quest with
    ZERO mid-run reseeding).
    """
    qname = s32.QUEST_LABELS.get(quest_type, f"q{quest_type}")
    trace_label = f"q{quest_type}_{qname}_seed_0x{seed:04X}"
    menu_visual_tiers: dict[str, str] = {}
    dungeon_visual_tiers: dict[str, int] = {}
    actions_executed: list[str] = []
    total_rng_calls_compared = 0

    with (
        th.RomSession(th.ASM_DET_ROM_PATH, f"ASM_DET_{qname}") as asm,
        th.RomSession(th.C_DET_ROM_PATH, f"GB_C_DET_{qname}") as c,
    ):
        asm_tracer = th.AsmRngTracer(asm).attach()

        def fail_with_bundle(
            kind: str,
            step_label: str,
            detail: str,
            state_diff: dict[str, Any] | None = None,
            rng_diff: dict[str, Any] | None = None,
            best_a: np.ndarray | None = None,
            best_c: np.ndarray | None = None,
        ) -> dict[str, Any]:
            extra: dict[str, Any] = {
                "quest_type": quest_type,
                "seed": f"0x{seed:04X}",
                "step_label": step_label,
                "failure_kind": kind,
                "actions_executed": list(actions_executed),
                "rng_diff": rng_diff,
                "asm_rng_calls_tail": [r.to_dict() for r in asm_tracer.calls[-32:]],
            }
            try:
                _, _, c_calls_tail = th.read_c_det_rng_log(c, det_log_addr)
                extra["c_rng_calls_tail"] = [r.to_dict() for r in c_calls_tail[-32:]]
            except Exception as exc:  # noqa: BLE001
                extra["c_rng_log_error"] = str(exc)
            bdir = th.capture_failure_bundle(
                SUITE_NAME,
                f"{trace_label}_{step_label}",
                detail,
                seed=seed,
                repro_cmd=repro_cmd,
                state_diff=state_diff,
                sessions=(asm, c),
                outcome="FAIL",
                first_divergence={
                    "kind": kind,
                    "step_label": step_label,
                    "detail": detail,
                    "state_diff": state_diff,
                    "rng_diff": rng_diff,
                },
                extra=extra,
            )
            if best_a is not None and best_c is not None:
                _save_diff_heatmap(bdir, best_a, best_c)
            return {
                "ok": False,
                "kind": kind,
                "step_label": step_label,
                "detail": detail,
                "bundle_dir": str(bdir),
                "actions_executed": actions_executed,
                "total_rng_calls": total_rng_calls_compared,
                "menu_visual_tiers": menu_visual_tiers,
                "dungeon_visual_tiers": dungeon_visual_tiers,
            }

        # 1. Cold boot to Guild
        th.boot_asm_to_guild(asm)
        th.boot_c_to_guild(c, layout)

        if seed != 0x1991:
            th.seed_asm_rng(asm, seed, reason="initial deterministic parity seed (pre-quest)")
            th.seed_c_rng(c, layout, seed, reason="initial deterministic parity seed (pre-quest)")
            th.reset_c_det_rng_log(c, det_log_addr, seed)
            asm_tracer.reset()

        asm_tracer.assert_healthy()
        c_total, _, _ = th.read_c_det_rng_log(c, det_log_addr, prev_total=0, advance_cursor=True)
        if len(asm_tracer.calls) != 0 or c_total != 0:
            return fail_with_bundle(
                "RNG_DRIFT_BOOT",
                "guild_boot",
                f"Unexpected RNG calls during boot->Guild: ASM={len(asm_tracer.calls)}, C={c_total}",
            )
        if th.read_asm_rng(asm) != seed or th.read_c_rng(c, layout) != seed:
            return fail_with_bundle(
                "RNG_SEED_MISMATCH",
                "guild_boot",
                f"Initial seed mismatch at Guild: ASM=0x{th.read_asm_rng(asm):04X}, C=0x{th.read_c_rng(c, layout):04X}, expected=0x{seed:04X}",
            )

        if check_visuals:
            vis = compare_settled_framebuffers(asm, c, phase="GUILD", asm_frames=12, c_samples=6)
            menu_visual_tiers["GUILD"] = vis["tier"]
            if not vis["ok"]:
                return fail_with_bundle(
                    "VISUAL_MISMATCH",
                    "menu_guild",
                    f"Guild screen visual diff={vis['min_diff_px']}px",
                    best_a=vis["best_a"],
                    best_c=vis["best_c"],
                )

        # 2. Navigate Guild -> Menus -> Character Sheet -> Item Loadout -> B1F
        prev_asm_rng_n, prev_c_rng_total, err = _enter_quest_from_guild_synced(
            asm, c, layout, det_log_addr, asm_tracer, quest_type,
            check_visuals=check_visuals, menu_visual_tiers=menu_visual_tiers,
            prefix="", prev_asm_rng_n=0, prev_c_rng_total=0, fail_fn=fail_with_bundle,
        )
        if err is not None:
            return err
        total_rng_calls_compared = prev_asm_rng_n

        def verify_boundary(step_idx: int, act_name: str, lbl_prefix: str = "") -> tuple[de.NormalizedSnapshot | None, dict[str, Any] | None]:
            nonlocal prev_asm_rng_n, prev_c_rng_total, total_rng_calls_compared
            a_snap = de.extract_asm_normalized(asm, step_idx, act_name)
            c_snap = de.extract_gb_c_normalized(c, layout, step_idx, act_name)
            s_diffs = de.compare_snapshots(
                a_snap,
                c_snap,
                compare_inventory_with_asm=True,
                compare_rng_with_asm=True,
            )
            if s_diffs:
                return None, fail_with_bundle(
                    "STATE_MISMATCH",
                    f"{lbl_prefix}step_{step_idx:03d}_{act_name}",
                    f"Gameplay state divergence at {lbl_prefix}step {step_idx} ({act_name}): {list(s_diffs.keys())}",
                    state_diff=s_diffs,
                )

            try:
                asm_tracer.assert_healthy()
                a_step_calls = asm_tracer.calls[prev_asm_rng_n:]
                c_tot_now, _, c_step_calls = th.read_c_det_rng_log(
                    c, det_log_addr, prev_total=prev_c_rng_total, advance_cursor=True
                )
            except th.RngInstrumentationError as exc:
                return None, fail_with_bundle(
                    "RNG_INSTRUMENTATION_ERROR",
                    f"{lbl_prefix}step_{step_idx:03d}_{act_name}",
                    str(exc),
                )

            r_diff = compare_rng_call_streams("ASM_DET", a_step_calls, "GB_C_DET", c_step_calls)
            if r_diff is not None:
                return None, fail_with_bundle(
                    "RNG_CALL_MISMATCH",
                    f"{lbl_prefix}step_{step_idx:03d}_{act_name}",
                    f"RNG call stream divergence at {lbl_prefix}step {step_idx} ({act_name}): {r_diff}",
                    rng_diff=r_diff,
                )
            prev_asm_rng_n = len(asm_tracer.calls)
            prev_c_rng_total = c_tot_now
            total_rng_calls_compared += len(c_step_calls)

            if check_visuals:
                vis = compare_settled_framebuffers(
                    asm,
                    c,
                    phase=a_snap.turn_phase,
                    asm_frames=16,
                    c_samples=8,
                    step_frames=2,
                )
                dungeon_visual_tiers[vis["tier"]] = dungeon_visual_tiers.get(vis["tier"], 0) + 1
                if not vis["ok"]:
                    return None, fail_with_bundle(
                        "VISUAL_MISMATCH",
                        f"{lbl_prefix}step_{step_idx:03d}_{act_name}",
                        f"Settled visual mismatch at {lbl_prefix}step {step_idx} ({act_name}, phase={a_snap.turn_phase}): "
                        f"min_diff_px={vis['min_diff_px']}/23040 (first_diff_px={vis['first_diff_px']})",
                        best_a=vis["best_a"],
                        best_c=vis["best_c"],
                    )

            return a_snap, None

        cur_snap, err = verify_boundary(0, "enter_b1f")
        if err is not None:
            return err

        explorer = ParityDungeonExplorer(
            quest_type,
            exercise_drop=exercise_drop,
            exercise_pause=exercise_pause,
        )
        for step_idx in range(1, max_dungeon_steps + 1):
            assert cur_snap is not None
            if cur_snap.turn_phase in ("GAME_OVER", "CLEARED", "TITLE", "GUILD"):
                break
            im_act = c.read_u8(layout.addr("combat.item_menu_action"))
            im_cur = c.read_u8(layout.addr("combat.item_menu_cursor"))
            act = explorer.choose_action(cur_snap, step_idx, item_menu_action=im_act, item_menu_cursor=im_cur)
            actions_executed.append(act)
            _asm_tap_action(asm, act)
            _c_tap_action(c, layout, act)
            cur_snap, err = verify_boundary(step_idx, act)
            if err is not None:
                return err

        first_outcome = cur_snap.turn_phase if cur_snap else "?"
        second_quest_info: dict[str, Any] | None = None

        # Optional uninterrupted Return to Guild -> SRAM persistence check -> 2nd Quest (ZERO reseeding!)
        if chain_second_quest is not None and first_outcome in ("CLEARED", "GAME_OVER"):
            _wait_asm_guild_after_outcome(asm, f"{trace_label}_return_guild")
            c.tap("a", 6, 30)
            th.wait_c_ready(c, layout, acceptable_scenes=(1,), min_ticks=3, max_frames=180, label="dual_c_return_guild")

            # Verify zero unexpected RNG calls across outcome -> Guild AND exact RNG state equality!
            asm_tracer.assert_healthy()
            a_post_calls = asm_tracer.calls[prev_asm_rng_n:]
            c_tot_post, _, c_post_calls = th.read_c_det_rng_log(
                c, det_log_addr, prev_total=prev_c_rng_total, advance_cursor=True
            )
            r_diff_post = compare_rng_call_streams("ASM_DET", a_post_calls, "GB_C_DET", c_post_calls)
            if r_diff_post is not None or th.read_asm_rng(asm) != th.read_c_rng(c, layout):
                return fail_with_bundle(
                    "POST_OUTCOME_RNG_MISMATCH",
                    "return_guild",
                    f"Post-{first_outcome} RNG diverged on Return to Guild: "
                    f"ASM=0x{th.read_asm_rng(asm):04X} ({len(a_post_calls)} calls) vs "
                    f"C=0x{th.read_c_rng(c, layout):04X} ({len(c_post_calls)} calls)",
                    rng_diff=r_diff_post,
                )
            prev_asm_rng_n = len(asm_tracer.calls)
            prev_c_rng_total = c_tot_post

            # Verify SRAM quest unlock persistence matches between ASM ($A002..$A005) and C!
            asm_sram = asm.read_sram(16)
            c_sram = c.read_sram(16)
            asm_unlocks = [asm_sram[2 + i] & 0x0F for i in range(4)]
            c_unlocks = [c_sram[2 + i] & 0x0F for i in range(4)]
            if asm_unlocks != c_unlocks:
                return fail_with_bundle(
                    "SRAM_UNLOCK_MISMATCH",
                    "return_guild_sram",
                    f"Post-{first_outcome} SRAM unlocks mismatch: ASM={asm_unlocks} vs C={c_unlocks}",
                )

            # Start 2nd Quest directly from Guild (NO reseeding!)
            prev_asm_rng_n, prev_c_rng_total, err = _enter_quest_from_guild_synced(
                asm, c, layout, det_log_addr, asm_tracer, chain_second_quest,
                check_visuals=check_visuals, menu_visual_tiers=menu_visual_tiers,
                prefix="q2nd_", prev_asm_rng_n=prev_asm_rng_n, prev_c_rng_total=prev_c_rng_total,
                fail_fn=fail_with_bundle,
            )
            if err is not None:
                return err

            cur2, err = verify_boundary(0, "enter_b1f", lbl_prefix="q2nd_")
            if err is not None:
                return err
            exp2 = ParityDungeonExplorer(chain_second_quest, exercise_drop=False, exercise_pause=False)
            q2_actions: list[str] = []
            for s2 in range(1, second_quest_steps + 1):
                assert cur2 is not None
                if cur2.turn_phase in ("GAME_OVER", "CLEARED", "TITLE", "GUILD"):
                    break
                act2 = exp2.choose_action(
                    cur2, s2,
                    item_menu_action=c.read_u8(layout.addr("combat.item_menu_action")),
                    item_menu_cursor=c.read_u8(layout.addr("combat.item_menu_cursor")),
                )
                q2_actions.append(act2)
                actions_executed.append(f"q2nd:{act2}")
                _asm_tap_action(asm, act2)
                _c_tap_action(c, layout, act2)
                cur2, err = verify_boundary(s2, act2, lbl_prefix="q2nd_")
                if err is not None:
                    return err

            second_quest_info = {
                "quest_type": chain_second_quest,
                "sram_unlocks": asm_unlocks,
                "steps": len(q2_actions),
                "final_rng": f"0x{cur2.rng_state:04X}" if cur2 else "?",
                "final_phase": cur2.turn_phase if cur2 else "?",
            }

        asm_tracer.detach()
        return {
            "ok": True,
            "quest_type": quest_type,
            "seed": f"0x{seed:04X}",
            "steps_completed": len(actions_executed),
            "actions_executed": actions_executed,
            "final_phase": first_outcome,
            "final_floor": cur_snap.quest["floor"] if cur_snap else 0,
            "final_room": cur_snap.player["active_room"] if cur_snap else 0,
            "final_hp": cur_snap.player["hp"] if cur_snap else 0,
            "final_progress": (cur_snap.quest["quest_progress"], cur_snap.quest["quest_target"]) if cur_snap else (0, 0),
            "final_rng": f"0x{cur_snap.rng_state:04X}" if cur_snap else "?",
            "floors_visited": sorted(explorer.floors_visited),
            "rooms_visited": len(explorer.rooms_visited),
            "events_exercised": sorted(explorer.events_exercised),
            "total_rng_calls": total_rng_calls_compared,
            "menu_visual_tiers": menu_visual_tiers,
            "dungeon_visual_tiers": dungeon_visual_tiers,
            "second_quest": second_quest_info,
        }


# ---------------------------------------------------------------------------
# P1: Instrumentation Proof vs. Unmodified Bit-Identical ASM Oracle
# ---------------------------------------------------------------------------

def scenario_p1_instrumentation_proof(
    layout: th.GameModelLayout, det_log_addr: int, rec: th.CheckRecorder
) -> None:
    print("\n=== Dual Parity P1: Instrumentation Proof vs. Unmodified src/game.gb ===")
    with rec.scenario("p1_instrumentation_proof", mandatory=True, min_assertions=9):
        rec.require_fixture(th.ASM_ROM_PATH.exists(), "p1_orig_asm_exists", str(th.ASM_ROM_PATH))
        rec.require_fixture(th.ASM_DET_ROM_PATH.exists(), "p1_det_asm_exists", str(th.ASM_DET_ROM_PATH))
        rec.require_fixture(th.C_DET_ROM_PATH.exists(), "p1_det_c_exists", str(th.C_DET_ROM_PATH))

        # 1a. Exact ROM byte diff audit: ONLY header checksum, boot seed ($017E-$018D),
        #     idle nop ($05E2-$05E4), and cosmetic post-clear trophy RNG nop ($16DE-$16E0) = 24 bytes total.
        orig_bytes = th.ASM_ROM_PATH.read_bytes()
        det_bytes = th.ASM_DET_ROM_PATH.read_bytes()
        rec.exact("P1a asm_deterministic.gb matches exact 128 KB ROM size", len(det_bytes), len(orig_bytes))
        diff_offs = [i for i in range(len(orig_bytes)) if orig_bytes[i] != det_bytes[i]]
        bad_offs = [f"0x{i:04X}" for i in diff_offs if i not in ALLOWED_ASM_DET_DIFF_OFFSETS]
        rec.exact(
            "P1a asm_deterministic.gb modifies ONLY allowed 24 bytes (zero address shifts)",
            (bad_offs, len(diff_offs) <= 24),
            ([], True),
            f"total_diff_bytes={len(diff_offs)}, unexpected={bad_offs[:10]}",
        )

        # 1b. Zero idle-frame RNG advancement on BOTH ASM_DET and GB_C_DET over 180 idle frames
        with (
            th.RomSession(th.ASM_DET_ROM_PATH, "p1_asm_idle") as asm,
            th.RomSession(th.C_DET_ROM_PATH, "p1_c_idle") as c,
        ):
            tracer = th.AsmRngTracer(asm).attach()
            th.boot_asm_to_guild(asm)
            th.boot_c_to_guild(c, layout)
            asm.tick(180)
            c.tick(180)
            tracer.assert_healthy()
            c_tot, c_seed, _ = th.read_c_det_rng_log(c, det_log_addr, prev_total=0, advance_cursor=True)
            rec.exact(
                "P1b ASM_DET: 0 idle RNG calls & $C011-$C012 stays 0x1991 across boot + 180 idle frames",
                (len(tracer.calls), th.read_asm_rng(asm)),
                (0, 0x1991),
            )
            rec.exact(
                "P1b GB_C_DET: 0 idle RNG calls & rng_state stays 0x1991 across boot + 180 idle frames",
                (c_tot, c_seed, th.read_c_rng(c, layout)),
                (0, 0x1991, 0x1991),
            )
            tracer.detach()

        # 1c. Matched-checkpoint agreement vs. UNMODIFIED src/game.gb across:
        #     (i) starting loadout roll, (ii) Q1 F1 + Q2 F2 floor gen (state + gameplay RNG calls),
        #     (iii) live combat turn (seeded identically immediately before attack).
        for qtype, flr, ck_seed in ((1, 1, 0x0105), (2, 2, 0x0C00)):
            with (
                th.RomSession(th.ASM_ROM_PATH, "p1_orig_oracle") as orig,
                th.RomSession(th.ASM_DET_ROM_PATH, "p1_det_oracle") as det,
            ):
                orig_tr = th.AsmRngTracer(orig).attach()
                det_tr = th.AsmRngTracer(det).attach()
                s32.enter_asm_dungeon(orig, qtype, flr, ck_seed, 1)
                th.wait_asm_ready(orig, (1, 6, 7), 180, label="p1_orig_ready")
                s32.enter_asm_dungeon(det, qtype, flr, ck_seed, 1)
                th.wait_asm_ready(det, (1, 6, 7), 180, label="p1_det_ready")
                orig_tr.assert_healthy(allow_idle=True)
                det_tr.assert_healthy(allow_idle=False)
                o_snap = de.extract_asm_normalized(orig, 0, "init")
                d_snap = de.extract_asm_normalized(det, 0, "init")
                diffs = de.compare_snapshots(o_snap, d_snap, compare_inventory_with_asm=False)
                # Filter unmodified ASM's per-VBlank $05E2 idle calls (site 0) and check gameplay RNG calls
                o_gp_calls = [r for r in orig_tr.calls if r.site_id in (1, 2, 3, 4, 5, 6, 7, 8, 9)]
                d_gp_calls = [r for r in det_tr.calls if r.site_id in (1, 2, 3, 4, 5, 6, 7, 8, 9)]
                # Compare the floor-generation suffix (last len(d_floor_calls) gameplay calls)
                # Both enter_asm_dungeon seeded right before pressing A on Item Loadout, so floor-gen calls match 1-to-1!
                o_floor_calls = [r for r in orig_tr.calls if r.site_id in (1, 2, 3, 4, 5, 6, 7, 9)]
                d_floor_calls = [r for r in det_tr.calls if r.site_id in (1, 2, 3, 4, 5, 6, 7, 9)]
                rec.equiv(
                    f"P1c checkpoint state equivalence vs unmodified src/game.gb (Q{qtype} F{flr} seed=0x{ck_seed:04X})",
                    diffs,
                    {},
                    f"diffs={diffs}; orig_gp={len(o_gp_calls)} det_gp={len(d_gp_calls)}",
                )
                rec.exact(
                    f"P1c checkpoint floor-gen RNG site order matches unmodified src/game.gb (Q{qtype} F{flr})",
                    [(r.site_id, r.bound) for r in d_floor_calls],
                    [(r.site_id, r.bound) for r in o_floor_calls],
                    f"floor_gen_calls={len(d_floor_calls)}",
                )
                orig_tr.detach()
                det_tr.detach()

        # 1d. Live combat turn checkpoint agreement vs unmodified src/game.gb (Q1 F1 0x0105 approach + attack)
        with (
            th.RomSession(th.ASM_ROM_PATH, "p1_orig_cbt") as orig,
            th.RomSession(th.ASM_DET_ROM_PATH, "p1_det_cbt") as det,
        ):
            s32.enter_asm_dungeon(orig, 1, 1, 0x0105, 1)
            th.wait_asm_ready(orig, (1, 6, 7), 180, label="p1_orig_cbt_init")
            s32.enter_asm_dungeon(det, 1, 1, 0x0105, 1)
            th.wait_asm_ready(det, (1, 6, 7), 180, label="p1_det_cbt_init")
            # Walk into auto-target lock-on ($C125=7)
            for act in ("up", "up"):
                _asm_tap_action(orig, act)
                _asm_tap_action(det, act)
            # Align unmodified ASM RNG to det's exact state right before pressing A to attack
            pre_atk_rng = th.read_asm_rng(det)
            th.seed_asm_rng(orig, pre_atk_rng, reason="checkpoint match vs unmodified ASM right before attack")
            orig_tr = th.AsmRngTracer(orig).attach()
            det_tr = th.AsmRngTracer(det).attach()
            _asm_tap_action(orig, "a")
            _asm_tap_action(det, "a")
            o_cbt_calls = [r for r in orig_tr.calls if r.site_id in (11, 12)]
            d_cbt_calls = [r for r in det_tr.calls if r.site_id in (11, 12)]
            o_post = de.extract_asm_normalized(orig, 1, "attack")
            d_post = de.extract_asm_normalized(det, 1, "attack")
            cbt_diffs = de.compare_snapshots(o_post, d_post, compare_inventory_with_asm=False)
            rec.equiv(
                "P1d live combat attack checkpoint vs unmodified src/game.gb (exact damage/HP/combat RNG)",
                (cbt_diffs, len(d_cbt_calls) >= 1, [r.site_id for r in d_cbt_calls]),
                ({}, True, [r.site_id for r in o_cbt_calls]),
                f"combat_rng_calls={len(d_cbt_calls)} pre_rng=0x{pre_atk_rng:04X}",
            )
            orig_tr.detach()
            det_tr.detach()


# ---------------------------------------------------------------------------
# P2: Deep Uninterrupted Cold-Boot Playthroughs Across ALL 4 Quests
#     (Natural Multi-Floor Clears + Return to Guild + 2nd Quest + Natural Game Over)
# ---------------------------------------------------------------------------

def scenario_p2_deep_uninterrupted_playthroughs(
    layout: th.GameModelLayout,
    det_log_addr: int,
    seed: int,
    quests: tuple[int, ...],
    max_steps: int,
    check_visuals: bool,
    rec: th.CheckRecorder,
) -> None:
    print(f"\n=== Dual Parity P2: Deep Uninterrupted Cold-Boot Playthroughs (seed=0x{seed:04X}) ===")
    min_a = len(quests) * 2 + (2 if quests == (1, 2, 3, 4) else 0)
    with rec.scenario("p2_deep_uninterrupted_four_quests", mandatory=True, min_assertions=min_a):
        for qt in quests:
            qname = s32.QUEST_LABELS[qt]
            # On Q1 (Monster) and Q4 (Fairy, 0-kill `$16DE` wrap boundary!), also chain:
            # Quest Clear -> Return to Guild -> SRAM unlock persistence -> Start 2nd Quest -> B1F play!
            chain_q = 2 if qt == 1 else (1 if qt == 4 else None)
            cmd = f"{REPRO_CMD_BASE} --seed 0x{seed:04X} --quest {qt} --steps {max_steps}"
            res = run_cold_boot_dual_parity_trace(
                quest_type=qt,
                seed=seed,
                max_dungeon_steps=max_steps,
                layout=layout,
                det_log_addr=det_log_addr,
                check_visuals=check_visuals,
                repro_cmd=cmd,
                exercise_drop=(qt == 1),
                exercise_pause=True,
                chain_second_quest=chain_q,
                second_quest_steps=6,
            )
            detail = (
                f"outcome={res.get('final_phase')}, steps={res.get('steps_completed', 0)}, "
                f"floors={res.get('floors_visited')}, rooms={res.get('rooms_visited')}, "
                f"prog={res.get('final_progress')}, rng_calls={res.get('total_rng_calls', 0)}, "
                f"events={res.get('events_exercised')}, "
                f"2nd_quest={res.get('second_quest')}, "
                f"menu_vis={res.get('menu_visual_tiers')}, dung_vis={res.get('dungeon_visual_tiers')}"
                if res["ok"]
                else f"FIRST_DIVERGENCE [{res['kind']}] at {res['step_label']}: {res['detail']} (bundle={res['bundle_dir']})"
            )
            rec.equiv(
                f"P2 Q{qt} ({qname}) deep cold-boot uninterrupted parity (seed=0x{seed:04X})",
                res["ok"],
                True,
                detail,
            )
            if seed == 0x1991:
                # On default seed 0x1991, ALL 4 quests naturally reach CLEARED across multiple floors!
                rec.exact(
                    f"P2 Q{qt} ({qname}) reached 100% natural cold-boot CLEARED across >=2 floors",
                    (res.get("final_phase"), len(res.get("floors_visited", [])) >= 2),
                    ("CLEARED", True),
                    f"floors={res.get('floors_visited')}, steps={res.get('steps_completed')}, 2nd_q={res.get('second_quest')}",
                )
            else:
                rec.invariant(
                    f"P2 Q{qt} ({qname}) exercised deep multi-step gameplay (>=15 RNG calls)",
                    res.get("total_rng_calls", 0) >= 15,
                    f"total_rng_calls={res.get('total_rng_calls', 0)}",
                )

        # Natural Combat Game Over -> Return to Guild -> NO false unlock -> Start 2nd Quest (0 reseeding!)
        if quests == (1, 2, 3, 4):
            go_cmd = f"{REPRO_CMD_BASE} --seed 0x0105 --quest 1 --steps 90"
            go_res = run_cold_boot_dual_parity_trace(
                quest_type=1,
                seed=0x0105,
                max_dungeon_steps=90,
                layout=layout,
                det_log_addr=det_log_addr,
                check_visuals=check_visuals,
                repro_cmd=go_cmd,
                exercise_drop=False,
                exercise_pause=False,
                chain_second_quest=2,
                second_quest_steps=6,
            )
            rec.equiv(
                "P2 Natural Combat GAME_OVER -> Guild -> 2nd Quest uninterrupted parity (Q1 seed=0x0105)",
                go_res["ok"],
                True,
                f"outcome={go_res.get('final_phase')}, steps={go_res.get('steps_completed')}, "
                f"floors={go_res.get('floors_visited')}, rng_calls={go_res.get('total_rng_calls')}, "
                f"2nd_quest={go_res.get('second_quest')}"
                if go_res["ok"]
                else f"FIRST_DIVERGENCE [{go_res['kind']}] at {go_res['step_label']}: {go_res['detail']}",
            )
            rec.exact(
                "P2 Natural Combat GAME_OVER reached naturally + preserved L1 unlock (no false L2) into 2nd Quest",
                (
                    go_res.get("final_phase"),
                    (go_res.get("second_quest") or {}).get("sram_unlocks"),
                ),
                ("GAME_OVER", [1, 1, 1, 1]),
                f"2nd_quest={go_res.get('second_quest')}",
            )


# ---------------------------------------------------------------------------
# P3: Visual Hardening Regressions (TARGET_ADJ Both Phases, VRAM $9497 Repro, Orb Scan)
# ---------------------------------------------------------------------------

def _capture_monster_cell_fb(session: th.RomSession, row: int, col: int) -> np.ndarray:
    fb = v35._capture_fb(session)
    return fb[row * 16 : (row + 1) * 16, col * 16 : (col + 1) * 16, :].copy()


def scenario_p3_visual_hardening(
    layout: th.GameModelLayout, det_log_addr: int, rec: th.CheckRecorder
) -> None:
    print("\n=== Dual Parity P3: Visual Hardening (TARGET_ADJ Both Phases, $9497 Repro, Full-Screen Orb Scan) ===")
    with rec.scenario("p3_visual_hardening", mandatory=True, min_assertions=5):
        # V1: TARGET_ADJ Freeze Correctness on BOTH Idle Animation Phases (Frame 0 AND Frame 1)
        #     independently on ASM_DET and GB_C_DET!
        #     Uses Q1 L1 F1 seed 0x0105 where 1 step `up` puts player directly adjacent to a Tarantula.
        #     Wait in EXPLORE until we observe phase A, enter TARGET_ADJ and verify monster pixels
        #     remain frozen at phase A across 32 frames; then repeat starting on opposite phase B!
        for impl_name, is_asm in (("ASM_DET", True), ("GB_C_DET", False)):
            frozen_hashes: list[str] = []
            both_phases_preserved = True
            phase_details: list[str] = []
            for target_phase in (0, 1):
                rom = th.ASM_DET_ROM_PATH if is_asm else th.C_DET_ROM_PATH
                with th.RomSession(rom, f"v1_{impl_name}_p{target_phase}") as sess:
                    if is_asm:
                        s32.enter_asm_dungeon(sess, 1, 1, 0x0105, 1)
                        th.wait_asm_ready(sess, (1,), 180, label="v1_asm_init")
                        _asm_tap_action(sess, "up")
                        mons = [m for m in th.extract_asm_monsters(sess) if m.room_id == sess.read_u8(0xC500)]
                    else:
                        s32.enter_c_dungeon(sess, layout, 1, 1, 0x0105, 1)
                        _c_tap_action(sess, layout, "up")
                        mons = [m for m in th.extract_c_monsters(sess, layout) if m.room_id == sess.read_u8(layout.addr("dungeon.active_room"))]
                    # Find adjacent monster right above player (pr - 1, pc) -> pressing `up` enters TARGET_ADJ!
                    if is_asm:
                        pr, pc = sess.read_u8(0xC503), sess.read_u8(0xC504)
                    else:
                        pr, pc = sess.read_u8(layout.addr("dungeon.player_row")), sess.read_u8(layout.addr("dungeon.player_col"))
                    # Walk up one more step to stand right next to the Tarantula (row 2, col 4 -> auto-target or manual)
                    # Actually check which monster is 2 tiles away (so 1 step up puts us adjacent, OR already adjacent)
                    adj = None
                    for m in mons:
                        if abs(m.row - pr) + abs(m.col - pc) == 1:
                            adj = m
                            break
                    if adj is None:
                        # One more step up puts us adjacent in 0x0105
                        if is_asm:
                            _asm_tap_action(sess, "up")
                            # If auto-targeted, press B to cancel and stay adjacent in EXPLORE!
                            if sess.read_u8(0xC125) == 7:
                                _asm_tap_action(sess, "b")
                            pr, pc = sess.read_u8(0xC503), sess.read_u8(0xC504)
                            mons = [m for m in th.extract_asm_monsters(sess) if m.room_id == sess.read_u8(0xC500)]
                        else:
                            _c_tap_action(sess, layout, "up")
                            if sess.read_u8(layout.addr("combat.substate")) == 1:
                                _c_tap_action(sess, layout, "b")
                            pr, pc = sess.read_u8(layout.addr("dungeon.player_row")), sess.read_u8(layout.addr("dungeon.player_col"))
                            mons = [m for m in th.extract_c_monsters(sess, layout) if m.room_id == sess.read_u8(layout.addr("dungeon.active_room"))]
                        for m in mons:
                            if abs(m.row - pr) + abs(m.col - pc) == 1:
                                adj = m
                                break
                    rec.require_fixture(adj is not None, f"v1_{impl_name}_adj_mon", f"pos=({pr},{pc}) mons={mons}")
                    assert adj is not None
                    # Determine direction to enter manual TARGET_ADJ ($C125=6)
                    dr, dc = adj.row - pr, adj.col - pc
                    dir_btn = {(-1, 0): "up", (1, 0): "down", (0, -1): "left", (0, 1): "right"}[(dr, dc)]

                    # Sample the monster's 2 distinct idle animation frames in EXPLORE
                    seen_frames: dict[str, np.ndarray] = {}
                    for _ in range(48):
                        cell_fb = _capture_monster_cell_fb(sess, adj.row, adj.col)
                        h = str(hash(cell_fb.tobytes()))
                        if h not in seen_frames:
                            seen_frames[h] = cell_fb
                        if len(seen_frames) == 2:
                            break
                        sess.tick(2)
                    rec.require_fixture(len(seen_frames) == 2, f"v1_{impl_name}_two_idle_frames", f"seen={len(seen_frames)}")
                    ordered_hashes = sorted(seen_frames.keys())
                    want_h = ordered_hashes[target_phase]

                    # Wait in EXPLORE right at the start of `want_h` (so the 4-6f button tap lands inside `want_h`!)
                    # First wait until NOT want_h, then wait until transitions INTO want_h
                    for _ in range(64):
                        if str(hash(_capture_monster_cell_fb(sess, adj.row, adj.col).tobytes())) != want_h:
                            break
                        sess.tick(1)
                    for _ in range(64):
                        if str(hash(_capture_monster_cell_fb(sess, adj.row, adj.col).tobytes())) == want_h:
                            break
                        sess.tick(1)

                    pre_cell = _capture_monster_cell_fb(sess, adj.row, adj.col)
                    # Enter TARGET_ADJ (reticule corners are at corners of the 16x16 cell; inner 8x8 center [4:12, 4:12]
                    # is untouched by the 4-corner reticule so we can compare exact monster body pixels directly!)
                    pre_inner = pre_cell[4:12, 4:12, :].copy()
                    if is_asm:
                        _asm_tap_action(sess, dir_btn)
                    else:
                        _c_tap_action(sess, layout, dir_btn)

                    # Verify monster inner pixels stayed frozen at `pre_inner` across 32 frames (>1 full idle period!)
                    max_drift = 0
                    for _ in range(16):
                        cur_inner = _capture_monster_cell_fb(sess, adj.row, adj.col)[4:12, 4:12, :]
                        d_px = int(np.any(cur_inner != pre_inner, axis=2).sum())
                        if d_px > max_drift:
                            max_drift = d_px
                        sess.tick(2)
                    frozen_hashes.append(str(hash(pre_inner.tobytes())))
                    if max_drift != 0:
                        both_phases_preserved = False
                    phase_details.append(f"phase{target_phase}:drift={max_drift}px")

            distinct_bodies = len(set(frozen_hashes)) == 2
            rec.exact(
                f"P3-V1 {impl_name} TARGET_ADJ preserves BOTH idle animation phases (0 px drift across 32f on frame 0 & frame 1)",
                (both_phases_preserved, distinct_bodies),
                (True, True),
                f"{', '.join(phase_details)}; distinct_frozen_phases={distinct_bodies}",
            )

        # V2: Minimal Original-ROM VRAM $9497 (`warp==$FF`) Quirk Reproducer
        #     Captures exact PC ($2A6A / $2A90), BC=$9497, A=$20, $C427=$FF, before/after VRAM byte,
        #     exact affected pixels (y=27, 10 px across BG(3,4) & BG(3,14)), and screenshots + diff PNG.
        repro_dir = th.FAILURE_ROOT / SUITE_NAME / "vram_9497_quirk_repro"
        repro_dir.mkdir(parents=True, exist_ok=True)
        hook_hits: list[dict[str, Any]] = []
        with (
            th.RomSession(th.ASM_DET_ROM_PATH, "v2_asm_9497") as asm,
            th.RomSession(th.C_DET_ROM_PATH, "v2_c_9497") as c,
        ):
            def _on_2a6a(_ctx: Any) -> None:
                reg = asm.pb.register_file
                bc = ((int(reg.B) & 0xFF) << 8) | (int(reg.C) & 0xFF)
                hook_hits.append({
                    "pc": "0x2A6A",
                    "instruction": "ld [bc], a",
                    "BC": f"0x{bc:04X}",
                    "A": f"0x{int(reg.A) & 0xFF:02X}",
                    "C427_warp_a": f"0x{asm.read_u8(0xC427):02X}",
                    "C428_warp_b": f"0x{asm.read_u8(0xC428):02X}",
                    "vram_9497_before": f"0x{asm.read_u8(0x9497):02X}",
                })

            def _on_2a90(_ctx: Any) -> None:
                reg = asm.pb.register_file
                bc = ((int(reg.B) & 0xFF) << 8) | (int(reg.C) & 0xFF)
                hook_hits.append({
                    "pc": "0x2A90",
                    "instruction": "ld [bc], a",
                    "BC": f"0x{bc:04X}",
                    "A": f"0x{int(reg.A) & 0xFF:02X}",
                    "C427_warp_a": f"0x{asm.read_u8(0xC427):02X}",
                    "C428_warp_b": f"0x{asm.read_u8(0xC428):02X}",
                    "vram_9497_before": f"0x{asm.read_u8(0x9497):02X}",
                })

            asm.pb.hook_register(0, 0x2A6A, _on_2a6a, None)
            asm.pb.hook_register(0, 0x2A90, _on_2a90, None)
            th.boot_asm_to_guild(asm)
            th.boot_c_to_guild(c, layout)
            asm.replay([("a", 6, 40), ("a", 6, 25), ("a", 6, 35), ("a", 6, 45), ("a", 6, 45), ("wait", 260), ("a", 6, 20)])
            th.wait_asm_ready(asm, (1, 6, 7), 360, label="v2_asm_b1f")
            c.replay([("a", 6, 25), ("a", 6, 20), ("a", 6, 25), ("a", 6, 25), ("a", 6, 25), ("wait", 240), ("a", 6, 2)])
            th.wait_c_ready(c, layout, (10,), (0, 1), 3, 240, label="v2_c_b1f")
            asm.pb.hook_deregister(0, 0x2A6A)
            asm.pb.hook_deregister(0, 0x2A90)

            asm_9497_after = asm.read_u8(0x9497)
            c_9497_after = c.read_u8(0x9497)
            vis = compare_settled_framebuffers(asm, c, phase="EXPLORE", asm_frames=16, c_samples=8)
            diff_mask = np.any(vis["best_a"] != vis["best_c"], axis=2)
            ys, xs = np.where(diff_mask)
            coords = [(int(y), int(x)) for y, x in zip(ys, xs)]
            asm.capture_screen(repro_dir / "asm_det_screen.png")
            c.capture_screen(repro_dir / "c_det_screen.png")
            _save_diff_heatmap(repro_dir, vis["best_a"], vis["best_c"], name="vram_9497_diff_heatmap.png")
            (repro_dir / "vram_9497_repro.json").write_text(
                json.dumps(
                    {
                        "seed": "0x1991",
                        "quest": "Q1 Monster L1 B1F (cold boot, minimal trace)",
                        "hook_hits": hook_hits,
                        "vram_9497_after_asm": f"0x{asm_9497_after:02X}",
                        "vram_9497_after_c": f"0x{c_9497_after:02X}",
                        "tile_49_bg_cells": [
                            (tr, tc)
                            for tr in range(16)
                            for tc in range(20)
                            if asm.read_u8(0x9800 + tr * 32 + tc) == 0x49
                        ],
                        "affected_pixel_count": len(coords),
                        "affected_pixels_yx": coords,
                        "visual_tier": vis["tier"],
                        "repro_cmd": f"{REPRO_CMD_BASE} --seed 0x1991 --quest 1",
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            rec.exact(
                "P3-V2 Minimal VRAM $9497 quirk reproducer: exact PC ($2A6A/$2A90), BC=$9497, 0xE7->0x20, 10 exact px",
                (
                    any(h["BC"] == "0x9497" and h["A"] == "0x20" and h["C427_warp_a"] == "0xFF" for h in hook_hits),
                    asm_9497_after,
                    c_9497_after,
                    len(coords),
                    vis["ok"] and vis["tier"] == "DOCUMENTED-EXCEPTION",
                ),
                (True, 0x20, 0xE7, 10, True),
                f"hits={len(hook_hits)}, pixels_y={sorted(set(int(y) for y in ys))}, bundle={repro_dir}",
            )

        # V3: Tightened Full-Screen Orb Scan (0/23,040 px including bottom 2-row HUD!)
        with (
            th.RomSession(th.ASM_DET_ROM_PATH, "v3_asm_orb") as asm,
            th.RomSession(th.C_DET_ROM_PATH, "v3_c_orb") as c,
        ):
            s32.enter_asm_dungeon(asm, 1, 1, 0x0105, 1)
            th.wait_asm_ready(asm, (1,), 180, label="v3_asm_orb_init")
            s32.enter_c_dungeon(c, layout, 1, 1, 0x0105, 1)
            # Clear monsters symmetrically and place Orb ($07) in slot 0 so we test full-screen 0/23,040 px!
            asm.write_bytes(0xC5C0, bytes(36 * 16))
            occ1 = asm.read_u16_le(0x2059 + 2)
            for rr in range(8):
                for cc in range(10):
                    if asm.read_u8(occ1 + rr * 32 + cc) >= 2:
                        asm.write_u8(occ1 + rr * 32 + cc, 0)
            c.write_bytes(layout.monster_field_addr(0, "class_id"), bytes(36 * layout.monster_stride))
            inv = bytes([0x07, 0, 0, 0, 0, 0, 0, 0])
            asm.write_bytes(0xC140, inv)
            c.write_bytes(layout.addr("inventory"), inv)
            for act, ast, csub in (("a", (2,), (2,)), ("a", (3,), (5,)), ("a", (0x18,), (6,))):
                th.tap_asm(asm, act, acceptable_states=ast, label=f"v3_asm_orb_{act}")
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=csub, label=f"v3_c_orb_{act}")
            vis_orb = compare_settled_framebuffers(asm, c, phase="POPUP_ORB", asm_frames=16, c_samples=8)
            rec.equiv(
                "P3-V3 Orb Scan ($C125=$18): FULL-SCREEN 0/23,040 px parity (HUD $AC..$AF fixed, no HUD mask!)",
                (vis_orb["ok"], vis_orb["tier"], vis_orb["min_diff_px"]),
                (True, "PIXEL-EXACT" if vis_orb["tier"] == "PIXEL-EXACT" else "ANIM-CYCLE", 0),
                f"tier={vis_orb['tier']}, first_diff_px={vis_orb['first_diff_px']}",
            )
            # Also verify Quest Clear settled screen ($C008=9, $C009=4) is compared strictly
            # (0/23,040 px for Q2/Q3/Q4; 0 px outside Q1 trophy-showcase box [72:104, 16:152])
            asm.write_u8(0xC103, 2)
            asm.write_u8(0xC16A, 3)
            asm.write_u8(0xD201, 2)
            asm.write_u8(0xD202, 3)
            asm.write_u8(0xD203, 4)
            pr = c.read_u8(layout.addr("dungeon.player_row"))
            pc = c.read_u8(layout.addr("dungeon.player_col"))
            tbase1 = asm.read_u16_le(0x2047 + 2)
            croom0 = layout.room_field_addr(0, "tiles")
            asm.write_u8(tbase1 + pr * 32 + pc, 0x11)
            c.write_u8(layout.addr("dungeon.quest_complete"), 1)
            c.write_u8(layout.addr("dungeon.quest_progress"), 3)
            c.write_u8(croom0 + pr * 10 + pc, 0x11)
            th.tap_asm(asm, "a", acceptable_states=(1,), label="v3_asm_orb_dis")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,), label="v3_c_orb_dis")
            _asm_tap_action(asm, "a")
            _c_tap_action(c, layout, "a")
            qc_vis = compare_settled_framebuffers(asm, c, phase="CLEARED")
            rec.exact(
                "P3-V3 Quest Clear Q1 settled screen ($C009=4): 0 px outside exact trophy box [72:104, 16:152]",
                (
                    asm.read_u8(0xC008) == 9 and asm.read_u8(0xC009) == 4,
                    c.read_u8(layout.addr("dungeon.run_outcome")) == 2,
                    qc_vis["ok"],
                    qc_vis["tier"] in ("PIXEL-EXACT", "DOCUMENTED-EXCEPTION"),
                    qc_vis["min_diff_px"],
                ),
                (True, True, True, True, 0),
                qc_vis.get("exception_note", f"tier={qc_vis['tier']}"),
            )


# ---------------------------------------------------------------------------
# P4: [FOCUSED STATE-ALIGNED] 3-Way Deterministic Parity (ASM_DET == GB_C_DET == NATIVE_C_DET)
# ---------------------------------------------------------------------------

def _run_native_det_trace(
    quest_type: int,
    quest_level: int,
    floor: int,
    seed: int,
    actions: tuple[str, ...],
    initial_inventory: tuple[int, ...] | None = None,
) -> list[tuple[de.NormalizedSnapshot, list[th.RngCallRecord]]]:
    lines = [f"init_floor {quest_type} {quest_level} {floor} 0x{seed:04X}"]
    if initial_inventory is not None:
        inv_hex = " ".join(f"{b:02X}" for b in initial_inventory[:8])
        lines.append(f"set_inv {inv_hex}")
        lines.append("snapshot init_aligned")
    for act in actions:
        lines.append(f"step {act}")
    script = "\n".join(lines) + "\n"
    env = dict(os.environ)
    msys_bin = "C:/msys64/ucrt64/bin"
    if os.name == "nt" and Path(msys_bin).exists():
        env["PATH"] = msys_bin + os.pathsep + env.get("PATH", "")
    proc = subprocess.run(
        [str(NATIVE_DET_EXE), str(th.ASM_ROM_PATH)],
        input=script,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"native_trace_runner_det failed (rc={proc.returncode}): {proc.stderr}")
    out: list[tuple[de.NormalizedSnapshot, list[th.RngCallRecord]]] = []
    for ln in proc.stdout.splitlines():
        if not ln.strip():
            continue
        obj = json.loads(ln)
        snap = de.parse_native_normalized(obj)
        calls = [
            th.RngCallRecord(
                seq=int(e["seq"]),
                site_id=int(e["site_id"]),
                site_name=th.RNG_SITE_NAMES.get(int(e["site_id"]), f"SITE_{e['site_id']}"),
                bound=int(e["bound"]),
                pre_state=int(e["pre_state"]),
                post_state=int(e["post_state"]),
                result=int(e["result"]),
            )
            for e in obj.get("rng_calls", [])
        ]
        out.append((snap, calls))
    if initial_inventory is not None and len(out) >= 2:
        # `init_floor` already emitted floor-gen RNG calls into out[0]; `snapshot init_aligned`
        # has 0 new RNG calls, so combine out[0]'s RNG calls with out[1]'s aligned inventory snapshot!
        out = [(out[1][0], out[0][1] + out[1][1]), *out[2:]]
    return out


def scenario_p4_three_way_focused_state_aligned(
    layout: th.GameModelLayout, det_log_addr: int, rec: th.CheckRecorder
) -> None:
    print("\n=== Dual Parity P4 [FOCUSED STATE-ALIGNED]: 3-Way (ASM_DET == GB_C_DET == NATIVE_C_DET) ===")
    with rec.scenario("p4_three_way_focused_aligned", mandatory=True, min_assertions=6):
        rec.require_fixture(NATIVE_DET_EXE.exists(), "p4_native_det_exists", str(NATIVE_DET_EXE))

        cases = (
            ("combat_autotarget_0105", 1, 1, 1, 0x0105, ("up", "up", "a", "a", "b")),
            ("room_cross_mercy_0C00", 1, 1, 2, 0x0C00, ("up", "up", "right", "right", "b", "down")),
        )
        for cname, qt, ql, flr, cseed, acts in cases:
            with (
                th.RomSession(th.ASM_DET_ROM_PATH, f"p4_asm_{cname}") as asm,
                th.RomSession(th.C_DET_ROM_PATH, f"p4_c_{cname}") as c,
            ):
                th.boot_asm_to_guild(asm)
                asm.tap("a", 6, 40)
                asm.replay(s32.QUEST_MAP_STEPS[qt])
                asm.replay([("a", 6, 25), ("a", 6, 35), ("a", 6, 45), ("a", 6, 45), ("wait", 260)])
                asm.write_u8(0xC104, ((flr // 10) << 4) | (flr % 10))
                asm.write_bytes(0xC190, bytes(32))
                th.seed_asm_rng(asm, cseed, reason="focused 3-way pre-floor alignment")
                tracer = th.AsmRngTracer(asm).attach()
                asm.tap("a", 6, 20)
                th.wait_asm_ready(asm, (1, 6, 7), 240, label=f"p4_asm_init_{cname}")

                th.boot_c_to_guild(c, layout)
                c.tap("a", 6, 25)
                c.replay(s32.QUEST_MAP_STEPS[qt])
                c.replay([("a", 6, 20), ("a", 6, 25), ("a", 6, 25), ("a", 6, 25), ("wait", 240)])
                c.write_u8(layout.addr("current_floor"), flr)
                c.write_bytes(layout.addr("dungeon.item_pool"), bytes(32))
                th.seed_c_rng(c, layout, cseed, reason="focused 3-way pre-floor alignment")
                th.reset_c_det_rng_log(c, det_log_addr, cseed)
                c.tap("a", 6, 2)
                th.wait_c_ready(c, layout, (10,), (0, 1), min_ticks=3, max_frames=240, label=f"p4_c_init_{cname}")

                asm_snaps = [de.extract_asm_normalized(asm, 0, "init")]
                c_snaps = [de.extract_gb_c_normalized(c, layout, 0, "init")]
                nat_res = _run_native_det_trace(qt, ql, flr, cseed, acts, initial_inventory=c_snaps[0].inventory)

                tracer.assert_healthy()
                a_prev = len(tracer.calls)
                a_calls_steps = [list(tracer.calls)]
                c_prev, _, c_init_calls = th.read_c_det_rng_log(c, det_log_addr, prev_total=0, advance_cursor=True)
                c_calls_steps = [c_init_calls]

                for s_i, act in enumerate(acts, 1):
                    _asm_tap_action(asm, act)
                    _c_tap_action(c, layout, act)
                    asm_snaps.append(de.extract_asm_normalized(asm, s_i, act))
                    c_snaps.append(de.extract_gb_c_normalized(c, layout, s_i, act))
                    tracer.assert_healthy()
                    a_calls_steps.append(list(tracer.calls[a_prev:]))
                    a_prev = len(tracer.calls)
                    c_prev, _, c_sc = th.read_c_det_rng_log(c, det_log_addr, prev_total=c_prev, advance_cursor=True)
                    c_calls_steps.append(c_sc)

                tracer.detach()
                nat_snaps = [x[0] for x in nat_res]
                nat_calls_steps = [x[1] for x in nat_res]

                div_ac = de.compare_snapshot_sequences("ASM", "GB_C", asm_snaps, c_snaps, compare_rng_with_asm=True)
                div_cn = de.compare_snapshot_sequences("GB_C", "NATIVE_C", c_snaps, nat_snaps, compare_rng_with_asm=True)
                rec.equiv(f"P4 [FOCUSED] {cname}: ASM_DET == GB_C_DET state + rng_state (0 diffs)", div_ac, None, str(div_ac))
                rec.equiv(f"P4 [FOCUSED] {cname}: GB_C_DET == NATIVE_C_DET state + rng_state (0 diffs)", div_cn, None, str(div_cn))

                rng_mismatches: list[str] = []
                for s_i in range(len(nat_calls_steps)):
                    d1 = compare_rng_call_streams("ASM_DET", a_calls_steps[s_i], "GB_C_DET", c_calls_steps[s_i])
                    d2 = compare_rng_call_streams("GB_C_DET", c_calls_steps[s_i], "NATIVE_C_DET", nat_calls_steps[s_i])
                    if d1:
                        rng_mismatches.append(f"step{s_i} ASM vs GB_C: {d1}")
                    if d2:
                        rng_mismatches.append(f"step{s_i} GB_C vs NATIVE_C: {d2}")
                rec.equiv(
                    f"P4 [FOCUSED] {cname}: 3-way RNG call stream identical across all {len(nat_calls_steps)} boundaries",
                    rng_mismatches,
                    [],
                    f"total_calls={a_prev}; mismatches={rng_mismatches[:2]}",
                )


# ---------------------------------------------------------------------------
# P5: Multi-Seed Cold-Boot Sweep (Fast Gate + Configurable --sweep N)
# ---------------------------------------------------------------------------

def scenario_p5_multi_seed_sweep(
    layout: th.GameModelLayout,
    det_log_addr: int,
    extra_seeds: int,
    sweep_steps: int,
    check_visuals: bool,
    rec: th.CheckRecorder,
) -> None:
    # Fast gate seeds cover all 4 quests across distinct natural layouts/clears:
    #   Q2 0x0105 (clears F1-F2 ~53 steps), Q3 0x0105 (clears F1-F3 ~54 steps),
    #   Q4 0x0105 (clears F1-F3 ~55 steps), Q2 0x0421 (clears F1-F3 ~86 steps)
    base_seeds = [(2, 0x0105), (3, 0x0105), (4, 0x0105)]
    for k in range(extra_seeds):
        qt = (k % 4) + 1
        sd = (0x0421 + k * 0x0137) % 0x11D7
        base_seeds.append((qt, sd))

    print(f"\n=== Dual Parity P5: Multi-Seed Cold-Boot Sweep ({len(base_seeds)} uninterrupted traces) ===")
    with rec.scenario("p5_multi_seed_sweep", mandatory=True, min_assertions=len(base_seeds)):
        for qt, sd in base_seeds:
            qname = s32.QUEST_LABELS[qt]
            res = run_cold_boot_dual_parity_trace(
                quest_type=qt,
                seed=sd,
                max_dungeon_steps=sweep_steps,
                layout=layout,
                det_log_addr=det_log_addr,
                check_visuals=check_visuals,
                repro_cmd=f"{REPRO_CMD_BASE} --seed 0x{sd:04X} --quest {qt} --steps {sweep_steps}",
                exercise_drop=False,
                exercise_pause=False,
            )
            rec.equiv(
                f"P5 Q{qt} ({qname}) seed=0x{sd:04X}: uninterrupted state + RNG-stream + visual parity",
                res["ok"],
                True,
                f"outcome={res.get('final_phase')}, steps={res.get('steps_completed', 0)}, "
                f"floors={res.get('floors_visited')}, rooms={res.get('rooms_visited')}, "
                f"rng_calls={res.get('total_rng_calls', 0)}"
                if res["ok"]
                else f"[{res['kind']}] {res['step_label']}: {res['detail']}",
            )


# ---------------------------------------------------------------------------
# P6: Comprehensive Negative Controls (RNG, Overflow, Unknown Site, State, Nearby Pixel, Gates)
# ---------------------------------------------------------------------------

def scenario_p6_negative_controls(
    layout: th.GameModelLayout, det_log_addr: int, rec: th.CheckRecorder
) -> None:
    print("\n=== Dual Parity P6: Negative Controls (RNG, Overflow, Unknown Site, State, Nearby Pixel, Gates) ===")
    with rec.scenario("p6_negative_controls", mandatory=True, min_assertions=10):
        with (
            th.RomSession(th.ASM_DET_ROM_PATH, "p6_asm") as asm,
            th.RomSession(th.C_DET_ROM_PATH, "p6_c") as c,
        ):
            tracer = th.AsmRngTracer(asm).attach()
            th.boot_asm_to_guild(asm)
            th.boot_c_to_guild(c, layout)
            asm.replay([("a", 6, 40), ("a", 6, 25), ("a", 6, 35), ("a", 6, 45), ("a", 6, 45), ("wait", 260)])
            c.replay([("a", 6, 25), ("a", 6, 20), ("a", 6, 25), ("a", 6, 25), ("a", 6, 25), ("wait", 240)])
            asm.tap("a", 6, 20)
            th.wait_asm_ready(asm, (1, 6, 7), 240, label="p6_asm_b1f")
            c.tap("a", 6, 2)
            th.wait_c_ready(c, layout, (10,), (0, 1), min_ticks=3, max_frames=240, label="p6_c_b1f")

            c_tot, _, c_calls = th.read_c_det_rng_log(c, det_log_addr, prev_total=0, advance_cursor=False)

            # N1: Extra RNG call on C stream -> fails at exact call index!
            mut_extra = list(c_calls) + [
                th.RngCallRecord(
                    seq=len(c_calls), site_id=12, site_name="COMBAT_TABLE",
                    bound=16, pre_state=0x0001, post_state=0x0002, result=1,
                )
            ]
            d_extra = compare_rng_call_streams("ASM_DET", tracer.calls, "GB_C_DET", mut_extra)
            rec.exact(
                "P6-N1 Negative Control (extra RNG call): detected at exact boundary",
                (d_extra is not None, (d_extra or {}).get("reason"), (d_extra or {}).get("mismatch_index")),
                (True, "call_count_mismatch", len(tracer.calls)),
            )

            # N2: Missing RNG call (drop 1 call from C stream) -> fails at exact index!
            mut_missing = list(c_calls[:-1])
            d_miss = compare_rng_call_streams("ASM_DET", tracer.calls, "GB_C_DET", mut_missing)
            rec.exact(
                "P6-N2 Negative Control (missing RNG call): detected at exact boundary",
                (d_miss is not None, (d_miss or {}).get("reason"), (d_miss or {}).get("mismatch_index")),
                (True, "call_count_mismatch", len(c_calls) - 1),
            )

            # N3: Unexpected / unknown ASM call site (`unknown_calls`) AND C `site_id=0` -> fails loudly!
            tracer.unknown_calls.append({"ret_pc": "0x3FFF", "caller_pc": "0x3FFC", "site_id": 0})
            asm_unk_err: Exception | None = None
            try:
                tracer.assert_healthy()
            except th.RngInstrumentationError as exc:
                asm_unk_err = exc
            tracer.unknown_calls.clear()
            rec.exact(
                "P6-N3a Negative Control (unknown ASM RNG call site): assert_healthy raises RngInstrumentationError",
                asm_unk_err is not None,
                True,
                str(asm_unk_err),
            )

            # Corrupt C log entry 0's site_id to 0 (UNKNOWN) -> read_c_det_rng_log fails loudly!
            orig_site0 = c.read_u8(det_log_addr + 20 + 6)
            c.write_u8(det_log_addr + 20 + 6, 0)
            c_unk_err: Exception | None = None
            try:
                th.read_c_det_rng_log(c, det_log_addr, prev_total=0, advance_cursor=False)
            except th.RngInstrumentationError as exc:
                c_unk_err = exc
            c.write_u8(det_log_addr + 20 + 6, orig_site0)
            rec.exact(
                "P6-N3b Negative Control (unknown C site_id=0): read_c_det_rng_log raises RngInstrumentationError",
                c_unk_err is not None,
                True,
                str(c_unk_err),
            )

            # N4: C 64-entry RNG log overflow (both delta=65 > 64 AND latched overflowed=1)!
            orig_tot_bytes = c.read_bytes(det_log_addr + 8, 4)
            c.write_bytes(det_log_addr + 8, (65).to_bytes(4, "little"))
            ov_delta_err: Exception | None = None
            try:
                th.read_c_det_rng_log(c, det_log_addr, prev_total=0, advance_cursor=False)
            except th.RngLogOverflowError as exc:
                ov_delta_err = exc
            c.write_bytes(det_log_addr + 8, orig_tot_bytes)

            c.write_u8(det_log_addr + 6, 1)  # latched overflowed = 1
            ov_latch_err: Exception | None = None
            try:
                th.read_c_det_rng_log(c, det_log_addr, prev_total=0, advance_cursor=False)
            except th.RngLogOverflowError as exc:
                ov_latch_err = exc
            c.write_u8(det_log_addr + 6, 0)
            rec.exact(
                "P6-N4 Negative Control (64-entry C RNG log overflow): both delta=65 and overflowed latch raise RngLogOverflowError",
                (ov_delta_err is not None, ov_latch_err is not None),
                (True, True),
                f"delta_err={ov_delta_err}; latch_err={ov_latch_err}",
            )

            # N5: Missing/corrupt C RNG log magic -> raises RngInstrumentationError!
            orig_magic0 = c.read_u8(det_log_addr)
            c.write_u8(det_log_addr, 0x00)
            magic_err: Exception | None = None
            try:
                th.read_c_det_rng_log(c, det_log_addr, prev_total=0, advance_cursor=False)
            except th.RngInstrumentationError as exc:
                magic_err = exc
            c.write_u8(det_log_addr, orig_magic0)
            rec.exact(
                "P6-N5 Negative Control (missing/corrupt C RNG log magic): raises RngInstrumentationError",
                magic_err is not None,
                True,
                str(magic_err),
            )

            # N6: Gameplay state mutation (-1 HP in WRAM) -> detected in `player`
            orig_hp = c.read_u8(layout.addr("stats.hp"))
            c.write_u8(layout.addr("stats.hp"), max(1, orig_hp - 1))
            a_snap = de.extract_asm_normalized(asm, 0, "neg_state")
            c_snap = de.extract_gb_c_normalized(c, layout, 0, "neg_state")
            st_mut_diff = de.compare_snapshots(a_snap, c_snap, compare_inventory_with_asm=True, compare_rng_with_asm=True)
            c.write_u8(layout.addr("stats.hp"), orig_hp)
            rec.exact(
                "P6-N6 Negative Control (state mutation): -1 HP WRAM mutation detected in `player`",
                "player" in st_mut_diff,
                True,
                f"detected_keys={list(st_mut_diff.keys())}",
            )

            # N7: Unrelated pixel mutation (top-left BG tile) -> FAILS!
            tid = c.read_u8(0x9800)
            signed_t = tid - 256 if tid >= 128 else tid
            tile_addr = 0x9000 + signed_t * 16
            orig_byte = c.read_u8(tile_addr)
            c.write_u8(tile_addr, orig_byte ^ 0xFF)
            c.tick(2)
            vis_mut = compare_settled_framebuffers(asm, c, phase="EXPLORE", asm_frames=12, c_samples=4)
            c.write_u8(tile_addr, orig_byte)
            rec.exact(
                "P6-N7a Negative Control (unrelated pixel mutation): corrupted BG(0,0) tile fails parity",
                (not vis_mut["ok"]) and vis_mut["min_diff_px"] > 0,
                True,
                f"min_diff_px={vis_mut['min_diff_px']} (tile=0x{tid:02X}@0x{tile_addr:04X})",
            )

            # N7b: NEARBY pixel corruption immediately adjacent to the $9497 quirk!
            #      Notice we are in Q1 B1F seed 0x1991 where the $9497 quirk IS ACTIVE!
            #      (i) Corrupt row 2 ($9495, 2 bytes before $9497) of tile 0x49
            #      (ii) Corrupt pixel col 2..4 of row 3 ($9496 bit 4 = col 3) — SAME ROW as $9497!
            #      Both MUST FAIL, proving the surgical $9497 exception never masks nearby corruption!
            orig_9495 = c.read_u8(0x9495)
            c.write_u8(0x9495, orig_9495 ^ 0xFF)
            c.tick(2)
            vis_near_row = compare_settled_framebuffers(asm, c, phase="EXPLORE", asm_frames=12, c_samples=4)
            c.write_u8(0x9495, orig_9495)

            orig_9496 = c.read_u8(0x9496)
            c.write_u8(0x9496, orig_9496 ^ 0x18)  # cols 3 & 4 of row 3 (unmasked cols inside same row!)
            c.tick(2)
            vis_same_row = compare_settled_framebuffers(asm, c, phase="EXPLORE", asm_frames=12, c_samples=4)
            c.write_u8(0x9496, orig_9496)
            rec.exact(
                "P6-N7b Negative Control (nearby $9497 pixel corruption): row-2 ($9495) AND same-row unmasked cols ($9496) both FAIL",
                (not vis_near_row["ok"], vis_near_row["min_diff_px"] > 0, not vis_same_row["ok"], vis_same_row["min_diff_px"] > 0),
                (True, True, True, True),
                f"row2_diff={vis_near_row['min_diff_px']}px, same_row_col34_diff={vis_same_row['min_diff_px']}px",
            )
            tracer.detach()

        # N8: Harness gate enforcement: mandatory skip, empty comparison, and timeout MUST exit nonzero!
        with tempfile.TemporaryDirectory(prefix="cn_dp_gate_") as td:
            tmp_root = Path(td)
            r_skip = th.CheckRecorder("dp_neg_skip", out_root=tmp_root)
            with r_skip.scenario("sc_mand_skip", mandatory=True, min_assertions=1):
                r_skip.skip("sc_mand_skip", "simulated mandatory skip", mandatory=True)
            rc_skip = r_skip.finish()

            r_empty = th.CheckRecorder("dp_neg_empty", out_root=tmp_root)
            with r_empty.scenario("sc_empty_comp", mandatory=True, min_assertions=1):
                pass
            rc_empty = r_empty.finish()

            r_to = th.CheckRecorder("dp_neg_timeout", out_root=tmp_root)
            with r_to.scenario("sc_timeout", mandatory=True, min_assertions=1):
                raise th.ReadinessTimeoutError("simulated emulator timeout", {"target": "ASM"})
            rc_to = r_to.finish()

            rec.exact(
                "P6-N8 Negative Control (gate enforcement): mandatory skip, empty comparison, and timeout all exit nonzero",
                (rc_skip != 0, rc_empty != 0, rc_to != 0),
                (True, True, True),
                f"rc_skip={rc_skip}, rc_empty={rc_empty}, rc_timeout={rc_to}",
            )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Cave Noire deterministic side-by-side dual parity suite.")
    parser.add_argument("--seed", type=parse_seed, default=0x1991, help="uint16 seed (default: 0x1991)")
    parser.add_argument("--quest", default="all", help="all, or 1..4 (default: all)")
    parser.add_argument("--steps", type=int, default=110, help="Max dungeon steps per P2 quest trace (default: 110)")
    parser.add_argument("--sweep", "--extra-seeds", dest="extra_seeds", type=int, default=0,
                        help="Run N additional seeded uninterrupted cold-boot traces in P5")
    parser.add_argument("--sweep-steps", type=int, default=90, help="Max dungeon steps per P5 sweep trace (default: 90)")
    parser.add_argument("--no-visuals", action="store_true", help="Skip settled framebuffer comparison")
    parser.add_argument("--skip-negatives", action="store_true", help="Skip P6 negative controls (interactive use)")
    args = parser.parse_args()

    if args.quest == "all":
        quests = (1, 2, 3, 4)
    else:
        q = int(args.quest)
        if q not in (1, 2, 3, 4):
            raise SystemExit(f"Invalid --quest {args.quest!r}; expected all or 1..4")
        quests = (q,)

    layout, det_log_addr = load_det_c_symbols()
    rec = th.CheckRecorder(SUITE_NAME)

    scenario_p1_instrumentation_proof(layout, det_log_addr, rec)
    scenario_p2_deep_uninterrupted_playthroughs(
        layout,
        det_log_addr,
        seed=args.seed,
        quests=quests,
        max_steps=args.steps,
        check_visuals=not args.no_visuals,
        rec=rec,
    )
    scenario_p3_visual_hardening(layout, det_log_addr, rec)
    scenario_p4_three_way_focused_state_aligned(layout, det_log_addr, rec)
    scenario_p5_multi_seed_sweep(
        layout,
        det_log_addr,
        extra_seeds=args.extra_seeds,
        sweep_steps=args.sweep_steps,
        check_visuals=not args.no_visuals,
        rec=rec,
    )
    if not args.skip_negatives:
        scenario_p6_negative_controls(layout, det_log_addr, rec)

    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
