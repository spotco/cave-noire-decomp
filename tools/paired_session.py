#!/usr/bin/env python3
"""Shared Deterministic Dual-Parity Interactive & Scripted Session Engine.

Drives the deterministic ASM oracle (`src/asm_deterministic.gb`) and the
deterministic GBDK C Game Boy ROM (`c_src/cave_noire_c_deterministic.gb`)
together in lockstep from cold boot, advancing both to corresponding semantic
action boundaries and verifying at every step:

  1. Fail-closed instrumentation health (`AsmRngTracer.assert_healthy()` and
     `_g_det_rng_log` v2 validation: catches detached hooks, unknown call sites,
     64-entry log overflow, corrupt magic/sequence, and readiness timeouts).
  2. Complete ordered gameplay RNG call-stream equality (`site_id`, `bound`,
     `pre_state`, `post_state`, `result`) and 16-bit LCG `rng_state` equality.
  3. Mapped gameplay state equality:
       - Menus (Title, Guild, Guild Stats Pages 1-2, Config Submenu/Avatar/Name,
         Quest Select, Level Select, Quest Confirm, Character Sheet, Item Loadout):
         semantic scene, cursors, profile/name, quest/stats/loadout, RNG state,
         and 512/512 low-nibble SRAM parity across persistence boundaries.
       - Dungeon (EXPLORE, TARGET_ADJ, ITEM_MENU, ITEM_SLOT, AIM_CURSOR,
         ADJ_ITEM, POPUP_*, PAUSE_*, CLEARED, GAME_OVER): full normalized
         `diff_engine.compare_snapshots(..., compare_inventory_with_asm=True,
         compare_rng_with_asm=True)`.
  4. Settled 160x144 framebuffer comparison under the declared `visual_mode`
     policy (`"fast"`, `"full"`, or `"off"`), preserving every honest visual
     classification (`PIXEL-EXACT`, `ANIM-CYCLE`, `ANIM-FROZEN-PHASE`,
     `DOCUMENTED-EXCEPTION`, `NOT-COMPARED`, `MISMATCH`).

Never silently reseeds or repairs state mid-run. On the first discrepancy or
instrumentation failure, halts immediately and persists a complete replayable
schema-v3 failure bundle under `scratch/test_failures/paired_play/`.

Used verbatim by both interactive play (`tools/play_paired.py`) and automated
verification (`tools/verify_paired_play.py`).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
from pathlib import Path
import time
from typing import Any, Callable, Sequence

import numpy as np

import diff_engine as de
import frame_stream as fs
import test_harness as th
import verify_c_step3_5_visual as v35
import verify_dual_parity as vdp

DEFAULT_SEED = 0x1991
PAIRED_FAILURE_SUITE = "paired_play"


class ReplayIdentityError(RuntimeError):
    """Raised when paired replay binary/symbol identities are missing or mismatched."""

    def __init__(self, message: str, report: dict[str, Any]) -> None:
        super().__init__(message)
        self.report = report


def sha256_file_fresh(path: Path) -> str:
    """Compute SHA-256 hex digest directly from disk (uncached) to detect in-place rebuilds."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonicalize_sig_value(val: Any) -> Any:
    """Convert nested state/RNG diff structures into a stable JSON-comparable form."""
    if isinstance(val, dict):
        return {str(k): _canonicalize_sig_value(val[k]) for k in sorted(val.keys(), key=str)}
    if isinstance(val, (list, tuple)):
        return [_canonicalize_sig_value(x) for x in val]
    if isinstance(val, bytes):
        return list(val)
    if isinstance(val, (int, float, str, bool)) or val is None:
        return val
    return str(val)


def build_divergence_signature(
    *,
    step_index: int,
    action: str,
    kind: str,
    state_diff: dict[str, Any] | None = None,
    rng_diff: dict[str, Any] | None = None,
    detail: str = "",
    best_a: np.ndarray | None = None,
    best_c: np.ndarray | None = None,
) -> dict[str, Any]:
    """Build a canonical divergence signature capturing step, action, kind, and
    the exact differing field(s)/values (or visual bbox / RNG mismatch / error).
    """
    sig: dict[str, Any] = {
        "step_index": int(step_index),
        "action": str(action),
        "kind": str(kind),
    }
    if rng_diff is not None:
        sig["basis"] = "rng_diff"
        sig["fields"] = _canonicalize_sig_value(rng_diff)
    elif kind == "VISUAL_MISMATCH" and state_diff is not None:
        vis_fields = _canonicalize_sig_value(state_diff)
        if best_a is not None and best_c is not None:
            dm = np.any(best_a != best_c, axis=2)
            ys, xs = np.where(dm)
            if len(ys) > 0:
                vis_fields["diff_bbox"] = [int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())]
                vis_fields["diff_px"] = int(len(ys))
        sig["basis"] = "visual_diff"
        sig["fields"] = vis_fields
    elif state_diff is not None:
        sig["basis"] = "state_diff"
        sig["fields"] = _canonicalize_sig_value(state_diff)
    else:
        sig["basis"] = "detail"
        sig["fields"] = {"detail": str(detail)}
    return sig

SUPPORTED_ACTIONS: tuple[str, ...] = (
    "up",
    "down",
    "left",
    "right",
    "a",
    "b",
    "start",
    "select",
    "b+up",
    "b+down",
    "b+left",
    "b+right",
    "start+left+b",
    "start+a+b",
)

# ASM dungeon settled $C125 substates accepted at action boundaries
ASM_DUNGEON_SETTLED_STATES: tuple[int, ...] = (
    1, 2, 3, 4, 5, 6, 7, 8, 9, 0x0A, 0x0B, 0x0E, 0x0F, 0x10, 0x11, 0x18,
)


@dataclass(frozen=True)
class ComparisonPolicy:
    """Explicit comparison policy recorded in every session and failure bundle."""
    visual_mode: str = "fast"  # "fast" | "full" | "off"
    check_state: bool = True
    check_rng_stream: bool = True
    check_sram_on_menu_boundaries: bool = True
    audio_compared: bool = False  # Honestly disclosed: paired interactive mode does not yet compare live audio

    def validate(self) -> None:
        if self.visual_mode not in ("fast", "full", "off"):
            raise ValueError(f"Invalid visual_mode={self.visual_mode!r}; expected 'fast', 'full', or 'off'")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ComparisonPolicy":
        return cls(
            visual_mode=str(data.get("visual_mode", "fast")),
            check_state=bool(data.get("check_state", True)),
            check_rng_stream=bool(data.get("check_rng_stream", True)),
            check_sram_on_menu_boundaries=bool(data.get("check_sram_on_menu_boundaries", True)),
            audio_compared=bool(data.get("audio_compared", False)),
        )


@dataclass
class StepTimings:
    total_ms: float = 0.0
    asm_step_ms: float = 0.0
    c_step_ms: float = 0.0
    state_rng_ms: float = 0.0
    visual_ms: float = 0.0


@dataclass
class StepOutcome:
    step_index: int
    action: str
    ok: bool
    scene: str
    phase: str
    rng_state: int
    rng_calls_count: int
    visual_tier: str
    visual_note: str = ""
    comparisons_run: int = 0
    timings: StepTimings = field(default_factory=StepTimings)
    failure_kind: str = ""
    failure_detail: str = ""
    bundle_dir: Path | None = None
    repro_cmd: str = ""
    summary_text: str = ""
    state_diff: dict[str, Any] | None = None
    rng_diff: dict[str, Any] | None = None
    best_a: np.ndarray | None = None
    best_c: np.ndarray | None = None


def _sram_low_nibbles(session: th.RomSession, count: int = 512) -> tuple[int, ...]:
    return tuple(b & 0x0F for b in session.read_sram(count=count))


def _first_sram_diff(a: tuple[int, ...], c: tuple[int, ...]) -> dict[str, Any] | None:
    for idx, (va, vc) in enumerate(zip(a, c)):
        if va != vc:
            return {"addr": f"0xA{idx:03X}", "ASM": f"0x{va:X}", "C": f"0x{vc:X}"}
    return None


def _asm_semantic_scene(asm: th.RomSession) -> tuple[str, tuple[int, int]]:
    """Classify ASM's current settled top-level semantic scene."""
    c008 = asm.read_u8(0xC008)
    c009 = asm.read_u8(0xC009)
    if c008 == 0 or (c008 == 1 and c009 >= 2):
        return "TITLE", (c008, c009)
    if c008 == 4:
        if c009 == 2:
            return "GUILD", (c008, c009)
        if c009 == 3:
            return "CONFIG_MENU", (c008, c009)
        if c009 == 5:
            return "CONFIG_AVATAR", (c008, c009)
        if c009 == 6:
            return "CONFIG_NAME", (c008, c009)
        if c009 == 7:
            return "GUILD_STATS_P1", (c008, c009)
        if c009 == 8:
            return "GUILD_STATS_P2", (c008, c009)
        return f"GUILD_TRANSITION({c008},{c009})", (c008, c009)
    if c008 == 5:
        if c009 == 2:
            return "QUEST_SELECT", (c008, c009)
        if c009 == 3:
            return "LEVEL_SELECT", (c008, c009)
        if c009 == 5:
            return "QUEST_CONFIRM", (c008, c009)
        if c009 == 7:
            return "CHARACTER_SHEET", (c008, c009)
        return f"QUEST_TRANSITION({c008},{c009})", (c008, c009)
    if c008 == 6:
        return "ITEM_LOADOUT", (c008, c009)
    if c008 == 8:
        hp = th.bcd_to_int(asm.read_u8(0xC120))
        if hp == 0:
            return "GAME_OVER", (c008, c009)
        return "DUNGEON", (c008, c009)
    if c008 == 9:
        return "CLEARED", (c008, c009)
    if c008 == 10:
        return "GAME_OVER", (c008, c009)
    return f"ASM_OTHER({c008},{c009})", (c008, c009)


def _c_semantic_scene(c: th.RomSession, layout: th.GameModelLayout, guild_stats_page: int) -> tuple[str, int]:
    """Classify C's current settled top-level semantic scene."""
    sc = c.read_u8(layout.addr("scene"))
    if sc == 0:
        return "TITLE", sc
    if sc == 1:
        if guild_stats_page == 1:
            return "GUILD_STATS_P1", sc
        if guild_stats_page == 2:
            return "GUILD_STATS_P2", sc
        return "GUILD", sc
    if sc == 2:
        return "CONFIG_AVATAR", sc
    if sc == 3:
        return "CONFIG_NAME", sc
    if sc == 4:
        return "QUEST_SELECT", sc
    if sc == 5:
        return "LEVEL_SELECT", sc
    if sc == 6:
        return "QUEST_CONFIRM", sc
    if sc == 7:
        return "CHARACTER_SHEET", sc
    if sc == 8:
        return "ITEM_LOADOUT", sc
    if sc == 9:
        return "DUNGEON_READY", sc
    if sc == 10:
        outcome = c.read_u8(layout.addr("dungeon.run_outcome"))
        if outcome == 2:
            return "CLEARED", sc
        if outcome == 1:
            return "GAME_OVER", sc
        return "DUNGEON", sc
    if sc == 11:
        return "CONFIG_MENU", sc
    return f"C_OTHER({sc})", sc


def _is_asm_settled_menu_or_dungeon(asm: th.RomSession) -> bool:
    """True when ASM is at a stable interactive input-ready semantic boundary."""
    lcdc = asm.read_u8(0xFF40)
    if (lcdc & 0x80) == 0:
        return False
    c008 = asm.read_u8(0xC008)
    c009 = asm.read_u8(0xC009)
    if (c008 == 0 and c009 == 2) or (c008 == 1 and c009 >= 2):
        return True
    if c008 == 4 and c009 in (2, 3, 5, 6, 7, 8):
        return True
    if c008 == 5 and c009 in (2, 3, 5, 7):
        return True
    if c008 == 6 and c009 == 1 and asm.read_u8(0xC14D) >= 5:
        return True
    if c008 == 9 and c009 == 4:
        return True
    if c008 == 10 and c009 >= 2:
        return True
    if c008 == 8 and c009 == 1:
        c100 = asm.read_u8(0xC100)
        c125 = asm.read_u8(0xC125)
        if c100 == 1 and c125 in ASM_DUNGEON_SETTLED_STATES:
            if c125 == 0x18 and asm.read_u8(0xC540) != 0:
                return False
            return True
    return False


def _tap_buttons(sess: th.RomSession, action: str, hold: int, wait: int) -> None:
    if "+" in action:
        btns = action.split("+")
        for b in btns:
            sess.button_press(b)
        sess.tick(hold)
        for b in reversed(btns):
            sess.button_release(b)
        sess.tick(wait)
    else:
        sess.tap(action, hold=hold, wait=wait)


def _compare_framebuffers_incremental(
    asm: th.RomSession,
    c: th.RomSession,
    *,
    phase: str,
    visual_mode: str,
) -> dict[str, Any]:
    """Compare settled 160x144 framebuffers with fast early-exit on 0-px match,
    falling back to the exact `verify_dual_parity.compare_settled_framebuffers`
    classification (including Stage 2 136f Mode-3 rotation, surgical `$9497`/`$936F`
    original-ROM quirks, `ANIM-FROZEN-PHASE` reticule OAM, settled Quest Clear
    `0/23,040 px` across ALL 4 quests (Q1–Q4, incl. Q1 trophy parade), and `NOT-COMPARED` only
    for pre-title Konami/intro crawl (`$C008=0` or `$C008=1, $C009<2`).
    """
    if visual_mode == "off":
        return {
            "ok": True,
            "tier": "OFF",
            "min_diff_px": 0,
            "first_diff_px": 0,
            "exception_note": "visual comparison disabled by policy (visual_mode=off)",
            "best_a": v35._capture_fb(asm),
            "best_c": v35._capture_fb(c),
        }

    if phase == "CLEARED":
        return vdp.compare_settled_framebuffers(asm, c, phase="CLEARED")

    if phase == "TITLE":
        first_a = v35._capture_fb(asm)
        first_c = v35._capture_fb(c)
        c008, c009 = asm.read_u8(0xC008), asm.read_u8(0xC009)
        if c008 == 1 and c009 >= 2:
            dm = np.any(first_a != first_c, axis=2)
            diff = int(dm.sum())
            if diff == 0:
                return {
                    "ok": True,
                    "tier": "PIXEL-EXACT",
                    "min_diff_px": 0,
                    "first_diff_px": 0,
                    "best_a": first_a,
                    "best_c": first_c,
                }
            credit_mask = vdp.title_credit_overlay_mask()
            outside_diff = int((dm & (~credit_mask)).sum())
            inside_diff = int((dm & credit_mask).sum())
            if outside_diff == 0 and inside_diff > 0:
                return {
                    "ok": True,
                    "tier": "DOCUMENTED-EXCEPTION",
                    "min_diff_px": 0,
                    "first_diff_px": diff,
                    "exception_note": (
                        f"Intentional C-build title credit 'gh spotco@cave-noire-decomp' "
                        f"at row 17 y=136..143 x=8..151 ({inside_diff} px); 0/21,888 px diff outside"
                    ),
                    "best_a": first_a,
                    "best_c": first_c,
                }
            return {
                "ok": False,
                "tier": "MISMATCH",
                "min_diff_px": outside_diff if outside_diff > 0 else diff,
                "first_diff_px": diff,
                "best_a": first_a,
                "best_c": first_c,
            }
        c_shades = len({tuple(px) for px in first_c.reshape(-1, 3)})
        return {
            "ok": c_shades >= 3,
            "tier": "NOT-COMPARED" if c_shades >= 3 else "MISMATCH",
            "min_diff_px": int(np.any(first_a != first_c, axis=2).sum()),
            "first_diff_px": int(np.any(first_a != first_c, axis=2).sum()),
            "exception_note": f"Konami pre-title crawl ($C008={c008}, $C009={c009}) not compared (C shades={c_shades})",
            "best_a": first_a,
            "best_c": first_c,
        }

    # Immediate single-frame check (~1-2 ms): exits instantly when pixel-exact!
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

    # Pre-check surgical $9497 warp==$FF mask (0.05ms): avoids running the full
    # 136-frame Stage 2 search when the only differing pixels are the exact known
    # $9497 tile-0x49 row-3 bits (0 px everywhere else!).
    quirk_mask = (
        vdp._warp_ff_vram_9497_mask(asm, c)
        if phase in ("EXPLORE", "TARGET_ADJ", "AIM_CURSOR", "ADJ_ITEM", "POPUP_ORB")
        else None
    )
    if quirk_mask is not None:
        dm0 = np.any(first_a != first_c, axis=2)
        if int((dm0 & (~quirk_mask)).sum()) == 0:
            return {
                "ok": True,
                "tier": "DOCUMENTED-EXCEPTION",
                "min_diff_px": 0,
                "first_diff_px": first_diff,
                "exception_note": (
                    f"Original ROM $2A46/$2A6C warp==$FF VRAM $9497 quirk "
                    f"({first_diff}px in tile 0x49 row 3; 0px elsewhere)"
                ),
                "best_a": first_a,
                "best_c": first_c,
            }

    # Fast incremental phase search before full Stage 2: checks as frames arrive
    # so common 2f-16f blink/idle/reaction phase mismatches resolve in ~10-25ms instead of >100ms!
    if visual_mode == "fast" and phase != "GAME_OVER":
        def _check_pair(af: np.ndarray, cf: np.ndarray) -> dict[str, Any] | None:
            dm = np.any(af != cf, axis=2)
            if not dm.any():
                return {
                    "ok": True,
                    "tier": "ANIM-CYCLE",
                    "min_diff_px": 0,
                    "first_diff_px": first_diff,
                    "best_a": af,
                    "best_c": cf,
                }
            if quirk_mask is not None and int((dm & (~quirk_mask)).sum()) == 0:
                dpx = int(dm.sum())
                return {
                    "ok": True,
                    "tier": "DOCUMENTED-EXCEPTION",
                    "min_diff_px": 0,
                    "first_diff_px": first_diff,
                    "exception_note": (
                        f"Original ROM $2A46/$2A6C warp==$FF VRAM $9497 quirk "
                        f"({dpx}px in tile 0x49 row 3; 0px elsewhere)"
                    ),
                    "best_a": af,
                    "best_c": cf,
                }
            return None

        a_fbs = [first_a]
        c_fbs = [first_c]
        for i in range(1, 16):
            asm.tick(2)
            af = v35._capture_fb(asm)
            a_fbs.append(af)
            for cf in c_fbs:
                hit = _check_pair(af, cf)
                if hit is not None:
                    return hit
            if i < 6:
                c.tick(2)
                cf = v35._capture_fb(c)
                c_fbs.append(cf)
                for af2 in a_fbs:
                    hit = _check_pair(af2, cf)
                    if hit is not None:
                        return hit

        # Fast-path ANIM-FROZEN-PHASE check for TARGET_ADJ / AIM_CURSOR / ADJ_ITEM / POPUP_ORB:
        # avoids running the 136-frame Stage 2 loop when monsters are frozen on opposite idle frames,
        # while STILL requiring 0 px diff outside monster cells + exact 4/4 reticule OAM parity!
        if phase in ("TARGET_ADJ", "AIM_CURSOR", "ADJ_ITEM", "POPUP_ORB"):
            mon_mask = vdp._active_monster_pixel_mask(asm)
            if mon_mask.any():
                eff_mask = mon_mask | quirk_mask if quirk_mask is not None else mon_mask
                best_out = first_diff
                best_a, best_c = first_a, first_c
                best_total = first_diff
                for af in a_fbs:
                    for cf in c_fbs:
                        dm = np.any(af != cf, axis=2)
                        out_px = int((dm & (~eff_mask)).sum())
                        if out_px < best_out:
                            best_out = out_px
                            best_total = int(dm.sum())
                            best_a, best_c = af, cf
                            if best_out == 0:
                                break
                    if best_out == 0:
                        break
                if best_out == 0:
                    if phase in ("TARGET_ADJ", "AIM_CURSOR", "ADJ_ITEM"):
                        _, a_valid_pos, _ = v35.sample_asm_visuals_over_cycle(asm, samples=8, step_frames=2)
                        c_ppu = v35.capture_ppu_snapshot(c)
                        ret_sprites = [s for s in c_ppu.sprites if s.tile in (0x2C, 0x2E)]
                        ret_ok = len(ret_sprites) == 4 and all(
                            s.pixel_hash in a_valid_pos.get((s.y, s.x), set()) for s in ret_sprites
                        )
                        if ret_ok:
                            return {
                                "ok": True,
                                "tier": "ANIM-FROZEN-PHASE",
                                "min_diff_px": 0,
                                "first_diff_px": first_diff,
                                "exception_note": (
                                    f"{phase} frozen monster idle frame phase "
                                    f"({best_total}px inside monster cell; 0px outside + 4/4 reticule OAM exact)"
                                ),
                                "best_a": best_a,
                                "best_c": best_c,
                            }
                    else:
                        return {
                            "ok": True,
                            "tier": "ANIM-FROZEN-PHASE",
                            "min_diff_px": 0,
                            "first_diff_px": first_diff,
                            "exception_note": (
                                f"POPUP_ORB frozen monster idle frame phase "
                                f"({best_total}px inside monster cell; 0px across full HUD + room BG + player)"
                            ),
                            "best_a": best_a,
                            "best_c": best_c,
                        }

    # Exact fallback to canonical dual-parity comparator (handles Stage 2 136f,
    # surgical $9497 / $936F quirks, 0-px POPUP_STAT reaction, and TARGET_ADJ/POPUP_ORB freeze)
    return vdp.compare_settled_framebuffers(
        asm,
        c,
        phase=phase,
        asm_frames=68 if phase in ("CHARACTER_SHEET", "PAUSE_STATUS") else 16,
        c_samples=4 if phase in ("CHARACTER_SHEET", "PAUSE_STATUS") else 8,
    )


class PairedParitySession:
    """Interactive and scripted deterministic dual-parity engine (`ASM_DET` + `GB_C_DET`)."""

    def __init__(
        self,
        *,
        seed: int = DEFAULT_SEED,
        policy: ComparisonPolicy | None = None,
        asm_rom_path: Path = th.ASM_DET_ROM_PATH,
        c_rom_path: Path = th.C_DET_ROM_PATH,
        c_noi_path: Path = th.C_DET_NOI_PATH,
        initial_sram: bytes | None = None,
        session_label: str | None = None,
        failure_root: Path = th.FAILURE_ROOT,
    ) -> None:
        if not (0 <= seed <= 0xFFFF):
            raise ValueError(f"seed must fit uint16 (0..0xFFFF), got {seed!r}")
        self.seed = seed
        self.policy = policy or ComparisonPolicy()
        self.policy.validate()
        self.asm_rom_path = Path(asm_rom_path)
        self.c_rom_path = Path(c_rom_path)
        self.c_noi_path = Path(c_noi_path)
        self.initial_sram = bytes(initial_sram[:512]).ljust(512, b"\x00") if initial_sram is not None else None
        self.session_label = session_label or f"session_0x{seed:04X}_{int(time.time())}"
        self.failure_root = Path(failure_root)

        self._validate_required_artifacts()
        self.layout = th.GameModelLayout.load(self.c_rom_path, self.c_noi_path)
        syms = th.load_noi_symbols(self.c_noi_path)
        if "_g_det_rng_log" not in syms:
            raise th.RngInstrumentationError(
                f"_g_det_rng_log missing from {self.c_noi_path}; rebuild deterministic C ROM via `cd c_src && make deterministic`"
            )
        self.det_log_addr = syms["_g_det_rng_log"]
        self.anim_active_addr = syms.get("_g_anim_active")

        self.asm: th.RomSession | None = None
        self.c: th.RomSession | None = None
        self.asm_tracer: th.AsmRngTracer | None = None
        self._prev_asm_rng_n = 0
        self._prev_c_rng_total = 0
        self._c_guild_stats_page = 0

        self.started = False
        self.halted = False
        self.step_count = 0
        self.action_history: list[str] = []
        self.timings_history: list[StepTimings] = []
        self.visual_tier_counts: dict[str, int] = {}
        self.last_outcome: StepOutcome | None = None
        self.last_bundle_dir: Path | None = None

    def _validate_required_artifacts(self) -> None:
        missing: list[str] = []
        if not self.asm_rom_path.is_file():
            missing.append(f"{self.asm_rom_path} (build via `cd src && make deterministic`)")
        if not self.c_rom_path.is_file():
            missing.append(f"{self.c_rom_path} (build via `cd c_src && make deterministic`)")
        if not self.c_noi_path.is_file():
            missing.append(f"{self.c_noi_path} (build via `cd c_src && make deterministic`)")
        if missing:
            raise FileNotFoundError(
                "Missing mandatory deterministic parity build artifact(s); refusing to fall back to standalone mode:\n  - "
                + "\n  - ".join(missing)
            )

    def __enter__(self) -> "PairedParitySession":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        if self.asm_tracer is not None:
            try:
                self.asm_tracer.detach()
            except Exception:  # noqa: BLE001
                pass
            self.asm_tracer = None
        if self.asm is not None:
            self.asm.__exit__(None, None, None)
            self.asm = None
        if self.c is not None:
            self.c.__exit__(None, None, None)
            self.c = None

    def start(self) -> StepOutcome:
        """Cold-boot both deterministic ROMs to GUILD and verify initial parity."""
        if self.started:
            assert self.last_outcome is not None
            return self.last_outcome

        t0 = time.perf_counter()
        self.asm = th.RomSession(self.asm_rom_path, "ASM_DET")
        self.c = th.RomSession(self.c_rom_path, "GB_C_DET")
        self.asm.__enter__()
        self.c.__enter__()

        # Symmetric blank or provided initial SRAM before boot
        init_sram = self.initial_sram if self.initial_sram is not None else bytes(512)
        self.asm.write_sram(init_sram)
        self.c.write_sram(init_sram)

        self.asm_tracer = th.AsmRngTracer(self.asm).attach()
        self._prev_asm_rng_n = 0
        self._prev_c_rng_total = 0
        self._c_guild_stats_page = 0

        try:
            t_asm0 = time.perf_counter()
            th.boot_asm_to_guild(self.asm)
            asm_ms = (time.perf_counter() - t_asm0) * 1000.0

            t_c0 = time.perf_counter()
            th.boot_c_to_guild(self.c, self.layout)
            c_ms = (time.perf_counter() - t_c0) * 1000.0

            # Explicit initial seed configuration BEFORE step 0 (never mid-run!)
            if self.seed != DEFAULT_SEED:
                th.seed_asm_rng(self.asm, self.seed, reason="paired session initial seed before step 0")
                th.seed_c_rng(self.c, self.layout, self.seed, reason="paired session initial seed before step 0")
                th.reset_c_det_rng_log(self.c, self.det_log_addr, self.seed)
        except Exception as exc:  # noqa: BLE001
            self.started = True
            return self._halt_with_failure(
                step_index=0,
                action="boot_to_guild",
                kind="BOOT_FAILURE",
                detail=f"{type(exc).__name__}: {exc}",
                timings=StepTimings(total_ms=(time.perf_counter() - t0) * 1000.0),
            )

        self.started = True
        outcome = self._verify_current_boundary(
            step_index=0,
            action="boot_to_guild",
            prev_scene="TITLE",
            t_start=t0,
            asm_ms=asm_ms,
            c_ms=c_ms,
            check_sram=True,
        )
        self.last_outcome = outcome
        return outcome

    def get_framebuffers(self) -> tuple[np.ndarray, np.ndarray]:
        """Return current (GB_C_DET_rgb, ASM_DET_rgb) 160x144 uint8 arrays."""
        assert self.asm is not None and self.c is not None
        return v35._capture_fb(self.c), v35._capture_fb(self.asm)

    def _advance_asm_for_action(self, prev_scene: str, action: str) -> None:
        assert self.asm is not None
        asm = self.asm

        if prev_scene == "DUNGEON":
            vdp._asm_tap_action(asm, action)
            return

        if prev_scene in ("CLEARED", "GAME_OVER"):
            if action == "a":
                vdp._wait_asm_guild_after_outcome(asm, f"paired_{prev_scene.lower()}")
                return
            _tap_buttons(asm, action, hold=6, wait=12)
            return

        if prev_scene == "TITLE":
            if action == "start":
                _tap_buttons(asm, "start", hold=10, wait=60)
                if asm.read_u8(0xC008) != 4:
                    _tap_buttons(asm, "start", hold=10, wait=60)
            else:
                _tap_buttons(asm, action, hold=6, wait=15)
        elif prev_scene == "CHARACTER_SHEET" and action == "a":
            _tap_buttons(asm, "a", hold=6, wait=45)
        elif prev_scene == "ITEM_LOADOUT" and action == "a":
            _tap_buttons(asm, "a", hold=6, wait=20)
        elif prev_scene in ("GUILD", "CONFIG_MENU", "CONFIG_AVATAR", "CONFIG_NAME", "QUEST_SELECT", "LEVEL_SELECT", "QUEST_CONFIRM", "GUILD_STATS_P1", "GUILD_STATS_P2"):
            wait_f = 24 if action in ("a", "b", "start+left+b") else 12
            _tap_buttons(asm, action, hold=6, wait=wait_f)
        else:
            _tap_buttons(asm, action, hold=6, wait=20)

        # Wait until ASM reaches a settled interactive boundary (including Item Loadout reveal, B1F entry, or Quest Clear $C009=4)
        for _ in range(2200):
            if _is_asm_settled_menu_or_dungeon(asm):
                c008, c009 = asm.read_u8(0xC008), asm.read_u8(0xC009)
                asm.tick(4)
                if asm.read_u8(0xC008) == c008 and asm.read_u8(0xC009) == c009 and _is_asm_settled_menu_or_dungeon(asm):
                    return
            asm.tick(1)

        raise th.ReadinessTimeoutError(
            f"ASM paired settle timeout from {prev_scene} after action={action!r}: "
            f"$C008={asm.read_u8(0xC008)} $C009={asm.read_u8(0xC009)} "
            f"$C100={asm.read_u8(0xC100)} $C125=0x{asm.read_u8(0xC125):02X} $C14D={asm.read_u8(0xC14D)}",
            diagnostics={
                "prev_scene": prev_scene,
                "action": action,
                "c008": asm.read_u8(0xC008),
                "c009": asm.read_u8(0xC009),
                "c100": asm.read_u8(0xC100),
                "c125": asm.read_u8(0xC125),
                "c14d": asm.read_u8(0xC14D),
            },
        )

    def _advance_c_for_action(self, prev_scene: str, action: str) -> None:
        assert self.c is not None
        c = self.c

        if prev_scene == "DUNGEON":
            vdp._c_tap_action(c, self.layout, action)
            return

        # Track C's Guild Stats overlay local page state (`c_src/main.c`)
        if prev_scene == "GUILD" and action == "start+left+b":
            _tap_buttons(c, action, hold=6, wait=20)
            self._c_guild_stats_page = 1
            return
        if prev_scene == "GUILD_STATS_P1" and action == "a":
            _tap_buttons(c, "a", hold=6, wait=15)
            self._c_guild_stats_page = 2
            return
        if prev_scene == "GUILD_STATS_P2" and action == "a":
            _tap_buttons(c, "a", hold=6, wait=15)
            self._c_guild_stats_page = 0
            return

        if prev_scene in ("CLEARED", "GAME_OVER"):
            if action == "a":
                vdp._wait_c_guild_after_outcome(c, self.layout, f"paired_c_{prev_scene.lower()}")
                return
            _tap_buttons(c, action, hold=6, wait=20)
            return

        if prev_scene == "TITLE" and action == "start":
            _tap_buttons(c, "start", hold=6, wait=25)
            if c.read_u8(self.layout.addr("scene")) == 0:
                _tap_buttons(c, "start", hold=6, wait=25)
            th.wait_c_ready(c, self.layout, acceptable_scenes=(1,), min_ticks=3, max_frames=180, label="paired_c_title_guild")
            return

        if prev_scene == "CHARACTER_SHEET" and action == "a":
            _tap_buttons(c, "a", hold=6, wait=25)
            for _ in range(360):
                if c.read_u8(self.layout.addr("scene")) == 8 and c.read_u8(self.layout.addr("ui.loadout_revealed")) >= 4:
                    c.tick(4)
                    return
                c.tick(1)
            raise th.ReadinessTimeoutError(
                f"C paired loadout reveal timeout: scene={c.read_u8(self.layout.addr('scene'))}, "
                f"revealed={c.read_u8(self.layout.addr('ui.loadout_revealed'))}"
            )

        if prev_scene == "ITEM_LOADOUT" and action == "a":
            _tap_buttons(c, "a", hold=6, wait=2)
            th.wait_c_ready(
                c, self.layout, acceptable_scenes=(10,), acceptable_substates=(0, 1),
                min_ticks=3, max_frames=240, label="paired_c_enter_b1f",
            )
            return

        wait_f = 18 if action in ("a", "b") else 10
        _tap_buttons(c, action, hold=5, wait=wait_f)
        th.wait_c_ready(
            c, self.layout,
            acceptable_scenes=(0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11),
            min_ticks=2,
            max_frames=180,
            label=f"paired_c_menu_{action}",
        )

    def _compare_menu_states(
        self,
        scene: str,
        *,
        check_sram: bool,
    ) -> tuple[dict[str, Any], int]:
        """Compare mapped menu state between ASM_DET and GB_C_DET.
        Returns (diffs_dict, fields_compared_count).
        """
        assert self.asm is not None and self.c is not None
        asm, c = self.asm, self.c
        am = th.extract_asm_menu_state(asm)
        cm = th.extract_c_menu_state(c, self.layout)

        diffs: dict[str, Any] = {}
        checks = 0

        # Always compare 16-bit RNG state
        checks += 1
        if am.rng_state != cm.rng_state:
            diffs["rng_state"] = {"ASM": f"0x{am.rng_state:04X}", "C": f"0x{cm.rng_state:04X}"}

        if scene == "GUILD":
            checks += 1
            if am.guild_cursor != cm.guild_cursor:
                diffs["guild_cursor"] = {"ASM": am.guild_cursor, "C": cm.guild_cursor}
        elif scene == "CONFIG_MENU":
            asm_cur = asm.read_u8(0xC02B)
            c_opt = c.read_u8(self.layout.addr("ui.config_option"))
            c_conf = c.read_u8(self.layout.addr("ui.config_confirm"))
            # ASM $C02B encodes 1..3 (Exit/Rename/Erase) and 4/5 (Confirm OK/NO)
            c_cur = (4 if c_conf == 1 else 5) if c_conf != 0 else c_opt
            checks += 1
            if asm_cur != c_cur:
                diffs["config_cursor"] = {"ASM": asm_cur, "C": c_cur}
        elif scene == "CONFIG_AVATAR":
            asm_av = asm.read_u8(0xC127)
            c_av = c.read_u8(self.layout.addr("profile.avatar"))
            checks += 1
            if asm_av != c_av:
                diffs["avatar"] = {"ASM": asm_av, "C": c_av}
        elif scene == "CONFIG_NAME":
            asm_idx = asm.read_u8(0xC02B)
            c_idx = c.read_u8(self.layout.addr("ui.name_grid_row")) * 15 + c.read_u8(self.layout.addr("ui.name_grid_col"))
            checks += 2
            if asm_idx != c_idx:
                diffs["name_cursor"] = {"ASM": asm_idx, "C": c_idx}
            if am.name != cm.name:
                diffs["name"] = {"ASM": list(am.name), "C": list(cm.name)}
        elif scene == "QUEST_SELECT":
            checks += 2
            if am.map_selection != cm.map_selection:
                diffs["map_selection"] = {"ASM": am.map_selection, "C": cm.map_selection}
            if am.name != cm.name:
                diffs["name"] = {"ASM": list(am.name), "C": list(cm.name)}
        elif scene == "LEVEL_SELECT":
            asm_qidx = asm.read_u8(0xC02B)
            asm_sel_lvl = asm.read_u8(0xC165 + (asm_qidx & 3))
            c_qidx = cm.map_selection - 1
            c_sel_lvl = c.read_u8(self.layout.addr("quest.selected_level") + (c_qidx & 3))
            checks += 2
            if am.map_selection != cm.map_selection:
                diffs["map_selection"] = {"ASM": am.map_selection, "C": cm.map_selection}
            if asm_sel_lvl != c_sel_lvl:
                diffs["selected_level"] = {"ASM": asm_sel_lvl, "C": c_sel_lvl}
        elif scene == "QUEST_CONFIRM":
            checks += 4
            for fname in ("quest_type", "quest_level", "quest_target"):
                av, cv = getattr(am, fname), getattr(cm, fname)
                if av != cv:
                    diffs[fname] = {"ASM": av, "C": cv}
            asm_cc = asm.read_u8(0xC031)
            c_cc = c.read_u8(self.layout.addr("ui.confirm_cursor"))
            if asm_cc != c_cc:
                diffs["confirm_cursor"] = {"ASM": asm_cc, "C": c_cc}
        elif scene == "CHARACTER_SHEET":
            checks += 6
            for fname in ("hp", "max_hp", "attack", "defense", "lucky", "name"):
                av, cv = getattr(am, fname), getattr(cm, fname)
                if av != cv:
                    diffs[fname] = {"ASM": list(av) if isinstance(av, bytes) else av, "C": list(cv) if isinstance(cv, bytes) else cv}
        elif scene == "ITEM_LOADOUT":
            checks += 1
            if am.inventory != cm.inventory:
                diffs["inventory_loadout"] = {"ASM": list(am.inventory), "C": list(cm.inventory)}
        elif scene in ("GUILD_STATS_P1", "GUILD_STATS_P2", "TITLE"):
            # RNG state + scene already checked; SRAM checked below when applicable
            pass

        if check_sram and self.policy.check_sram_on_menu_boundaries:
            checks += 1
            a_sram = _sram_low_nibbles(asm)
            c_sram = _sram_low_nibbles(c)
            sdiff = _first_sram_diff(a_sram, c_sram)
            if sdiff is not None:
                diffs["sram_low_nibbles"] = sdiff

        return diffs, checks

    def _extract_extended_dungeon_state(
        self,
        phase: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Extract extended mapped dungeon state (floor metadata, ALL rooms including
        inactive rooms, 128-slot overlay under-tiles, hidden dungeon/combat fields,
        extended monster behavior state, and 512/512 SRAM low-nibbles) from both
        ASM_DET and GB_C_DET using grounded ASM addresses and `_g_model_layout` v8.
        """
        assert self.asm is not None and self.c is not None
        asm, c, lay = self.asm, self.c, self.layout

        ad = th.extract_asm_dungeon_state(asm)
        cd = th.extract_c_dungeon_state(c, lay)

        def _pack_rooms(d: th.DungeonSnapshot) -> list[dict[str, Any]]:
            packed: list[dict[str, Any]] = []
            for idx, rm in enumerate(d.rooms):
                norm_tiles = de._normalize_room_tiles(rm.tiles, d.overlay_items)
                under_map: dict[str, int] = {}
                for r in range(8):
                    for col in range(10):
                        raw = rm.tiles[r][col]
                        if raw & 0x80:
                            osl = raw & 0x7F
                            ut = d.overlay_under_tiles[osl] if osl < len(d.overlay_under_tiles) else 0
                            under_map[f"{r},{col}"] = ut
                budget = d.room_monster_budgets[idx] if idx < len(d.room_monster_budgets) else 0
                secret_cursors = [
                    None if ((sr & 0x80) != 0 or (sc & 0x80) != 0) else [sr, sc]
                    for sr, sc in zip(rm.secret_cursor_row, rm.secret_cursor_col)
                ]
                packed.append({
                    "room_id": rm.room_id,
                    "template_id": rm.template_id,
                    "flip_flags": rm.flip_flags,
                    "open_exits": rm.open_exits,
                    "secret_exits": rm.secret_exits,
                    "grid_row": rm.grid_row,
                    "grid_col": rm.grid_col,
                    "secret_cursors": secret_cursors,
                    "monster_budget": budget,
                    "tiles": [list(row) for row in norm_tiles],
                    "overlay_under_tiles": under_map,
                    "dark_rows": list(rm.dark_rows),
                })
            return packed

        def _pack_monsters_ext(mons: tuple[th.MonsterSnapshot, ...]) -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for m in mons:
                rec: dict[str, Any] = {
                    "slot": m.slot,
                    "class_id": m.class_id,
                    "room_id": m.room_id,
                    "attack": m.attack,
                    "combat_table": m.combat_table,
                    "defense": m.defense,
                    "drop_item": m.drop_item,
                    "anim_mask": m.anim_mask,
                }
                if m.class_id == 25:  # Mimic: wake flag + initial HP ($0E)
                    rec["mimic_awake"] = bool(m.anim_mask != 0)
                    rec["mimic_initial_hp"] = m.extra_state
                out.append(rec)
            return out

        rc = min(ad.room_count, 9)
        a_hidden: dict[str, Any] = {
            "item_pool": list(asm.read_bytes(0xC190, 32)),
            "fairy_cage_under_tile": asm.read_u8(0xC266),
            "monster_spawn_counter": asm.read_u8(0xC18E),
            "replace_class_a": asm.read_u8(0xC264),
            "replace_class_b": asm.read_u8(0xC265),
            "room_spawn_bucket": list(asm.read_bytes(0xC449, rc)),
            "last_orb_scan_result": asm.read_u8(0xC268),
            "bonuses": {
                "sword": th.bcd_to_int(asm.read_u8(0xC12D)),
                "temp_atk": th.bcd_to_int(asm.read_u8(0xC12E)),
                "shield": th.bcd_to_int(asm.read_u8(0xC12F)),
                "temp_def": th.bcd_to_int(asm.read_u8(0xC130)),
            },
        }
        c_hidden: dict[str, Any] = {
            "item_pool": list(c.read_bytes(lay.addr("dungeon.item_pool"), 32)),
            "fairy_cage_under_tile": c.read_u8(lay.addr("combat.fairy_cage_under_tile")),
            "monster_spawn_counter": c.read_u8(lay.addr("combat.monster_spawn_counter")),
            "replace_class_a": c.read_u8(lay.addr("combat.replace_class_a")),
            "replace_class_b": c.read_u8(lay.addr("combat.replace_class_b")),
            "room_spawn_bucket": list(c.read_bytes(lay.addr("combat.room_spawn_bucket"), min(cd.room_count, 9))),
            "last_orb_scan_result": c.read_u8(lay.addr("combat.last_orb_scan_result")),
            "bonuses": {
                "sword": c.read_u8(lay.addr("combat.sword_bonus")),
                "temp_atk": c.read_u8(lay.addr("combat.temp_atk_bonus")),
                "shield": c.read_u8(lay.addr("combat.shield_bonus")),
                "temp_def": c.read_u8(lay.addr("combat.temp_def_bonus")),
            },
        }
        if phase == "ITEM_MENU":
            a_hidden["item_menu_action"] = asm.read_u8(0xC02B)
            c_hidden["item_menu_action"] = c.read_u8(lay.addr("combat.item_menu_action"))
        elif phase == "ITEM_SLOT":
            a_hidden["item_menu_cursor"] = asm.read_u8(0xC031)
            c_hidden["item_menu_cursor"] = c.read_u8(lay.addr("combat.item_menu_cursor"))
        elif phase == "PAUSE_MENU":
            a_hidden["pause_cursor"] = asm.read_u8(0xC02B)
            c_hidden["pause_cursor"] = c.read_u8(lay.addr("combat.item_menu_action"))

        a_ext = {
            "floor_meta": {
                "theme_id": ad.theme_id,
                "max_floor": ad.max_floor,
                "spawn_tier": ad.spawn_tier,
                "layout_tier": ad.layout_tier,
                "floor_transform": ad.floor_transform,
                "start_room": ad.start_room,
                "stairs_room": ad.stairs_room,
                "exit_room": ad.exit_room,
                "key_room": ad.key_room,
                "fairy_room": ad.fairy_room,
                "warp_a_room": ad.warp_a_room,
                "warp_b_room": ad.warp_b_room,
                "floor_grid": list(ad.floor_grid),
                "visited_rooms": ad.visited_rooms,
                "bgm_muted": asm.read_u8(0xC112),
            },
            "all_rooms": _pack_rooms(ad),
            "hidden_state": a_hidden,
            "monsters_extended": _pack_monsters_ext(th.extract_asm_monsters(asm)),
        }
        c_ext = {
            "floor_meta": {
                "theme_id": cd.theme_id,
                "max_floor": cd.max_floor,
                "spawn_tier": cd.spawn_tier,
                "layout_tier": cd.layout_tier,
                "floor_transform": cd.floor_transform,
                "start_room": cd.start_room,
                "stairs_room": cd.stairs_room,
                "exit_room": cd.exit_room,
                "key_room": cd.key_room,
                "fairy_room": cd.fairy_room,
                "warp_a_room": cd.warp_a_room,
                "warp_b_room": cd.warp_b_room,
                "floor_grid": list(cd.floor_grid),
                "visited_rooms": cd.visited_rooms,
                "bgm_muted": c.read_u8(lay.addr("ui.bgm_muted")),
            },
            "all_rooms": _pack_rooms(cd),
            "hidden_state": c_hidden,
            "monsters_extended": _pack_monsters_ext(th.extract_c_monsters(c, lay)),
        }
        return a_ext, c_ext

    def _compare_extended_dungeon_state(
        self,
        phase: str,
    ) -> tuple[dict[str, Any], int]:
        """Compare extended dungeon categories + 512/512 SRAM low-nibbles.
        Returns (diffs_dict, categories_checked_count).
        """
        assert self.asm is not None and self.c is not None
        a_ext, c_ext = self._extract_extended_dungeon_state(phase)
        diffs: dict[str, Any] = {}
        checks = 0

        # 1. floor_meta
        checks += 1
        fm_diff = {
            k: {"ASM": a_ext["floor_meta"][k], "C": c_ext["floor_meta"][k]}
            for k in a_ext["floor_meta"]
            if a_ext["floor_meta"][k] != c_ext["floor_meta"][k]
        }
        if fm_diff:
            diffs["floor_meta"] = fm_diff

        # 2. all_rooms (active + inactive rooms 1..room_count)
        # Empirically scoped post-CLEARED ($C008=9, $C009=4) ASM WRAM scratch-reuse:
        # ASM leaves Q2/Q3 untouched, clobbers ONLY Q1 room 1 ($C800) and Q4 rooms 1..6
        # ($C800..$C9FF from Call_000_16b2 256x2B wrap), leaving Q4 rooms 7..9 ($CA00+)
        # and all dark_rows ($C460+) untouched.
        checks += 1
        cleared_qtype = self.asm.read_u8(0xC101) if phase == "CLEARED" else 0
        ar_a, ar_c = a_ext["all_rooms"], c_ext["all_rooms"]
        if len(ar_a) != len(ar_c):
            diffs["all_rooms"] = {"room_count": {"ASM": len(ar_a), "C": len(ar_c)}}
        else:
            room_diffs: dict[str, Any] = {}
            for ra, rc in zip(ar_a, ar_c):
                skip_cleared_room_tiles = phase == "CLEARED" and (
                    (cleared_qtype == 4 and ra["room_id"] <= 6)
                    or (cleared_qtype == 1 and ra["room_id"] == 1)
                )
                rd: dict[str, Any] = {}
                for k in ra:
                    if skip_cleared_room_tiles and k in ("tiles", "overlay_under_tiles"):
                        continue
                    if ra[k] != rc[k]:
                        if k == "tiles":
                            cell_d = [
                                {"r": r, "c": col, "ASM": ra[k][r][col], "C": rc[k][r][col]}
                                for r in range(8)
                                for col in range(10)
                                if ra[k][r][col] != rc[k][r][col]
                            ]
                            rd["tiles"] = cell_d[:12]
                        else:
                            rd[k] = {"ASM": ra[k], "C": rc[k]}
                if rd:
                    room_diffs[f"room_{ra['room_id']}"] = rd
            if room_diffs:
                diffs["all_rooms"] = room_diffs

        # 3. hidden_state
        checks += 1
        h_diff = {
            k: {"ASM": a_ext["hidden_state"][k], "C": c_ext["hidden_state"][k]}
            for k in a_ext["hidden_state"]
            if a_ext["hidden_state"][k] != c_ext["hidden_state"][k]
        }
        if h_diff:
            diffs["hidden_state"] = h_diff

        # 4. monsters_extended (all 36 slots across all rooms; skip only slot 0 on Q1 CLEARED
        # where ASM Call_001_7016 writes trophy showcase stats into $C5C0..$C5CF)
        checks += 1
        skip_q1_slot0 = phase == "CLEARED" and cleared_qtype == 1
        ma_ext = [m for m in a_ext["monsters_extended"] if not (skip_q1_slot0 and m["slot"] == 0)]
        mc_ext = [m for m in c_ext["monsters_extended"] if not (skip_q1_slot0 and m["slot"] == 0)]
        if ma_ext != mc_ext:
            diffs["monsters_extended"] = {
                "ASM": ma_ext,
                "C": mc_ext,
            }

        # 5. Persistence (512/512 SRAM low-nibbles)
        if self.policy.check_sram_on_menu_boundaries:
            checks += 1
            sdiff = _first_sram_diff(_sram_low_nibbles(self.asm), _sram_low_nibbles(self.c))
            if sdiff is not None:
                diffs["sram_low_nibbles"] = sdiff

        return diffs, checks

    def _verify_current_boundary(
        self,
        *,
        step_index: int,
        action: str,
        prev_scene: str,
        t_start: float,
        asm_ms: float,
        c_ms: float,
        check_sram: bool,
    ) -> StepOutcome:
        assert self.asm is not None and self.c is not None and self.asm_tracer is not None
        t_chk0 = time.perf_counter()

        # 1. Fail-closed RNG instrumentation health & ordered call stream check
        try:
            self.asm_tracer.assert_healthy()
            asm_step_calls = list(self.asm_tracer.calls[self._prev_asm_rng_n:])
            c_new_total, _, c_step_calls = th.read_c_det_rng_log(
                self.c,
                self.det_log_addr,
                prev_total=self._prev_c_rng_total,
                advance_cursor=True,
            )
            self._prev_asm_rng_n = len(self.asm_tracer.calls)
            self._prev_c_rng_total = c_new_total
        except th.RngLogOverflowError as exc:
            return self._halt_with_failure(
                step_index=step_index,
                action=action,
                kind="RNG_LOG_OVERFLOW",
                detail=str(exc),
                timings=StepTimings(
                    total_ms=(time.perf_counter() - t_start) * 1000.0,
                    asm_step_ms=asm_ms,
                    c_step_ms=c_ms,
                    state_rng_ms=(time.perf_counter() - t_chk0) * 1000.0,
                ),
            )
        except th.RngInstrumentationError as exc:
            return self._halt_with_failure(
                step_index=step_index,
                action=action,
                kind="INSTRUMENTATION_ERROR",
                detail=str(exc),
                timings=StepTimings(
                    total_ms=(time.perf_counter() - t_start) * 1000.0,
                    asm_step_ms=asm_ms,
                    c_step_ms=c_ms,
                    state_rng_ms=(time.perf_counter() - t_chk0) * 1000.0,
                ),
            )

        comparisons_run = 0
        if self.policy.check_rng_stream:
            comparisons_run += 1
            rng_diff = vdp.compare_rng_call_streams("ASM_DET", asm_step_calls, "GB_C_DET", c_step_calls)
            if rng_diff is not None:
                return self._halt_with_failure(
                    step_index=step_index,
                    action=action,
                    kind="RNG_CALL_MISMATCH",
                    detail=f"Ordered RNG call stream diverged ({rng_diff['reason']} at idx={rng_diff['mismatch_index']})",
                    rng_diff=rng_diff,
                    asm_calls=asm_step_calls,
                    c_calls=c_step_calls,
                    timings=StepTimings(
                        total_ms=(time.perf_counter() - t_start) * 1000.0,
                        asm_step_ms=asm_ms,
                        c_step_ms=c_ms,
                        state_rng_ms=(time.perf_counter() - t_chk0) * 1000.0,
                    ),
                )

        # 2. Semantic scene & mapped gameplay state comparison
        a_scene, a_raw_sc = _asm_semantic_scene(self.asm)
        c_scene, c_raw_sc = _c_semantic_scene(self.c, self.layout, self._c_guild_stats_page)
        if a_scene != c_scene:
            return self._halt_with_failure(
                step_index=step_index,
                action=action,
                kind="SCENE_MISMATCH",
                detail=f"Semantic scene mismatch: ASM={a_scene} {a_raw_sc} vs C={c_scene} (scene={c_raw_sc})",
                state_diff={"scene": {"ASM": a_scene, "ASM_raw": a_raw_sc, "C": c_scene, "C_raw": c_raw_sc}},
                asm_calls=asm_step_calls,
                c_calls=c_step_calls,
                timings=StepTimings(
                    total_ms=(time.perf_counter() - t_start) * 1000.0,
                    asm_step_ms=asm_ms,
                    c_step_ms=c_ms,
                    state_rng_ms=(time.perf_counter() - t_chk0) * 1000.0,
                ),
            )

        phase = a_scene
        summary_text = ""
        rng_state = th.read_asm_rng(self.asm)

        if self.policy.check_state:
            if a_scene in ("DUNGEON", "CLEARED", "GAME_OVER"):
                a_snap = de.extract_asm_normalized(self.asm, step_index, action)
                c_snap = de.extract_gb_c_normalized(self.c, self.layout, step_index, action)
                phase = a_snap.turn_phase
                rng_state = a_snap.rng_state
                st_diff = de.compare_snapshots(
                    a_snap, c_snap, compare_inventory_with_asm=True, compare_rng_with_asm=True
                )
                ext_diff, ext_checks = self._compare_extended_dungeon_state(phase)
                if ext_diff:
                    st_diff.update(ext_diff)
                comparisons_run += 10 + ext_checks
                if st_diff:
                    return self._halt_with_failure(
                        step_index=step_index,
                        action=action,
                        kind="STATE_MISMATCH",
                        detail=f"Dungeon mapped state diverged in keys={list(st_diff.keys())}",
                        state_diff=st_diff,
                        asm_calls=asm_step_calls,
                        c_calls=c_step_calls,
                        timings=StepTimings(
                            total_ms=(time.perf_counter() - t_start) * 1000.0,
                            asm_step_ms=asm_ms,
                            c_step_ms=c_ms,
                            state_rng_ms=(time.perf_counter() - t_chk0) * 1000.0,
                        ),
                    )
                p = a_snap.player
                q = a_snap.quest
                summary_text = (
                    f"{phase} Q{q['quest_type']}L{q['quest_level']} F{q['floor']} R{p['active_room']} "
                    f"({p['row']},{p['col']}) HP={p['hp']}/{p['max_hp']} "
                    f"prog={q['quest_progress']}/{q['quest_target']} RNG=0x{rng_state:04X}(+{len(asm_step_calls)})"
                )
            else:
                menu_diff, m_checks = self._compare_menu_states(a_scene, check_sram=check_sram)
                comparisons_run += m_checks
                if menu_diff:
                    return self._halt_with_failure(
                        step_index=step_index,
                        action=action,
                        kind="MENU_STATE_MISMATCH",
                        detail=f"Menu state diverged on {a_scene} in keys={list(menu_diff.keys())}",
                        state_diff=menu_diff,
                        asm_calls=asm_step_calls,
                        c_calls=c_step_calls,
                        timings=StepTimings(
                            total_ms=(time.perf_counter() - t_start) * 1000.0,
                            asm_step_ms=asm_ms,
                            c_step_ms=c_ms,
                            state_rng_ms=(time.perf_counter() - t_chk0) * 1000.0,
                        ),
                    )
                summary_text = f"{a_scene} RNG=0x{rng_state:04X}(+{len(asm_step_calls)})"

        state_rng_ms = (time.perf_counter() - t_chk0) * 1000.0

        # Fail closed if no mandatory comparison actually executed
        if comparisons_run <= 0:
            return self._halt_with_failure(
                step_index=step_index,
                action=action,
                kind="INCOMPLETE_COMPARISON",
                detail="Zero mandatory state/RNG comparisons executed at action boundary",
                timings=StepTimings(
                    total_ms=(time.perf_counter() - t_start) * 1000.0,
                    asm_step_ms=asm_ms,
                    c_step_ms=c_ms,
                    state_rng_ms=state_rng_ms,
                ),
            )

        # 3. Visual comparison under declared policy
        t_vis0 = time.perf_counter()
        vis = _compare_framebuffers_incremental(
            self.asm, self.c, phase=phase, visual_mode=self.policy.visual_mode
        )
        visual_ms = (time.perf_counter() - t_vis0) * 1000.0
        tier = str(vis["tier"])
        self.visual_tier_counts[tier] = self.visual_tier_counts.get(tier, 0) + 1

        timings = StepTimings(
            total_ms=(time.perf_counter() - t_start) * 1000.0,
            asm_step_ms=asm_ms,
            c_step_ms=c_ms,
            state_rng_ms=state_rng_ms,
            visual_ms=visual_ms,
        )
        self.timings_history.append(timings)

        if not vis["ok"]:
            return self._halt_with_failure(
                step_index=step_index,
                action=action,
                kind="VISUAL_MISMATCH",
                detail=f"Framebuffer diverged on {phase}: min_diff_px={vis['min_diff_px']}/23040 (tier={tier})",
                state_diff={"visual_min_diff_px": vis["min_diff_px"], "phase": phase, "tier": tier},
                asm_calls=asm_step_calls,
                c_calls=c_step_calls,
                best_a=vis.get("best_a"),
                best_c=vis.get("best_c"),
                timings=timings,
            )

        return StepOutcome(
            step_index=step_index,
            action=action,
            ok=True,
            scene=a_scene,
            phase=phase,
            rng_state=rng_state,
            rng_calls_count=len(asm_step_calls),
            visual_tier=tier,
            visual_note=str(vis.get("exception_note", "")),
            comparisons_run=comparisons_run,
            timings=timings,
            summary_text=summary_text,
            best_a=vis.get("best_a"),
            best_c=vis.get("best_c"),
        )

    def step(
        self,
        action: str,
        *,
        on_frame_pair: Callable[[np.ndarray, np.ndarray], None] | None = None,
    ) -> StepOutcome:
        """Send one semantic action to both ASM_DET and GB_C_DET, advance both to
        the next settled boundary, verify full state + RNG + visual parity, and
        halt immediately with a complete replayable bundle on any discrepancy.

        When `on_frame_pair(c_fb, a_fb)` is supplied during a dungeon action,
        captures per-VBlank frame streams on both ROMs and replays them in
        lockstep via `on_frame_pair` so interactive GUI play renders live
        combat/death animations rather than snapping to post-settle stills.
        """
        if not self.started:
            raise RuntimeError("PairedParitySession.start() must be called before step()")
        if self.halted:
            assert self.last_outcome is not None
            return self.last_outcome

        norm_act = action.strip().lower()
        if norm_act not in SUPPORTED_ACTIONS:
            raise ValueError(f"Unsupported action {action!r}; supported: {SUPPORTED_ACTIONS}")

        assert self.asm is not None and self.c is not None
        prev_scene, _ = _asm_semantic_scene(self.asm)

        t0 = time.perf_counter()
        self.step_count += 1
        step_idx = self.step_count
        self.action_history.append(norm_act)

        use_stream = (
            on_frame_pair is not None
            and prev_scene == "DUNGEON"
            and self.anim_active_addr is not None
        )
        asm_stream: fs.FrameStream | None = None
        c_stream: fs.FrameStream | None = None

        try:
            t_a0 = time.perf_counter()
            if use_stream:
                asm_stream = fs.capture_action_stream(
                    self.asm,
                    norm_act,
                    is_asm=True,
                    stop_predicate=fs.make_asm_dungeon_settled_predicate(
                        min_frames=6, allow_exit_to_menu=True
                    ),
                    hold_frames=6,
                    max_frames=1800,
                    post_settle_frames=4,
                    capture_sounds=False,
                )
                if not asm_stream.settled:
                    raise th.ReadinessTimeoutError(
                        f"ASM paired stream settle timeout after action={norm_act!r}"
                    )
            else:
                self._advance_asm_for_action(prev_scene, norm_act)
            asm_ms = (time.perf_counter() - t_a0) * 1000.0
        except th.ReadinessTimeoutError as exc:
            outcome = self._halt_with_failure(
                step_index=step_idx,
                action=norm_act,
                kind="ASM_TIMEOUT",
                detail=str(exc),
                state_diff={"timeout_diagnostics": exc.diagnostics},
                timings=StepTimings(total_ms=(time.perf_counter() - t0) * 1000.0),
            )
            self.last_outcome = outcome
            return outcome

        try:
            t_c0 = time.perf_counter()
            if use_stream:
                assert self.anim_active_addr is not None
                c_stream = fs.capture_action_stream(
                    self.c,
                    norm_act,
                    is_asm=False,
                    stop_predicate=fs.make_c_anim_settled_predicate(
                        self.layout, self.anim_active_addr, min_frames=6
                    ),
                    hold_frames=4,
                    max_frames=1200,
                    post_settle_frames=2,
                    capture_sounds=False,
                )
                if not c_stream.settled:
                    raise th.ReadinessTimeoutError(
                        f"C paired stream settle timeout after action={norm_act!r}"
                    )
            else:
                self._advance_c_for_action(prev_scene, norm_act)
            c_ms = (time.perf_counter() - t_c0) * 1000.0
        except th.ReadinessTimeoutError as exc:
            outcome = self._halt_with_failure(
                step_index=step_idx,
                action=norm_act,
                kind="C_TIMEOUT",
                detail=str(exc),
                state_diff={"timeout_diagnostics": exc.diagnostics},
                timings=StepTimings(
                    total_ms=(time.perf_counter() - t0) * 1000.0,
                    asm_step_ms=asm_ms,
                ),
            )
            self.last_outcome = outcome
            return outcome

        if use_stream and on_frame_pair is not None and asm_stream is not None and c_stream is not None:
            a_act = asm_stream.active_frames
            c_act = c_stream.active_frames
            n_frames = max(len(a_act), len(c_act))
            if n_frames > 6:
                for fi in range(0, n_frames, 2):
                    af = a_act[min(fi, len(a_act) - 1)].fb if a_act else v35._capture_fb(self.asm)
                    cf = c_act[min(fi, len(c_act) - 1)].fb if c_act else v35._capture_fb(self.c)
                    on_frame_pair(cf, af)

        cur_a_scene, _ = _asm_semantic_scene(self.asm)
        # Check full 512/512 SRAM low-nibbles on persistence boundaries
        check_sram = (
            cur_a_scene == "GUILD"
            or (prev_scene == "LEVEL_SELECT" and cur_a_scene == "QUEST_CONFIRM")
            or (prev_scene == "QUEST_CONFIRM" and cur_a_scene == "CHARACTER_SHEET")
            or cur_a_scene in ("CLEARED", "GAME_OVER")
        )

        outcome = self._verify_current_boundary(
            step_index=step_idx,
            action=norm_act,
            prev_scene=prev_scene,
            t_start=t0,
            asm_ms=asm_ms,
            c_ms=c_ms,
            check_sram=check_sram,
        )
        self.last_outcome = outcome
        return outcome

    def save_diagnostic_bundle(self, label: str = "manual_snapshot", detail: str = "Manual user diagnostic snapshot") -> Path:
        """Persist a complete replayable snapshot bundle at the current boundary."""
        assert self.asm is not None and self.c is not None
        bundle_label = f"{self.session_label}_{label}_step{self.step_count:03d}"
        repro_cmd = f'python tools/play_paired.py --replay "{self.failure_root / PAIRED_FAILURE_SUITE / bundle_label}"'
        bdir = th.capture_failure_bundle(
            suite_name=PAIRED_FAILURE_SUITE,
            label=bundle_label,
            detail=detail,
            seed=self.seed,
            repro_cmd=repro_cmd,
            sessions=(self.asm, self.c),
            out_root=self.failure_root,
            outcome="SNAPSHOT",
            extra=self._bundle_extra(),
        )
        self.last_bundle_dir = bdir
        return bdir

    def latency_summary(self) -> dict[str, float]:
        if not self.timings_history:
            return {"count": 0.0, "p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0, "mean_ms": 0.0}
        totals = sorted(t.total_ms for t in self.timings_history)
        n = len(totals)
        p50 = totals[n // 2]
        p95 = totals[min(n - 1, int(n * 0.95))]
        return {
            "count": float(n),
            "p50_ms": round(p50, 2),
            "p95_ms": round(p95, 2),
            "max_ms": round(totals[-1], 2),
            "mean_ms": round(sum(totals) / n, 2),
        }

    def _bundle_extra(
        self,
        *,
        asm_calls: list[th.RngCallRecord] | None = None,
        c_calls: list[th.RngCallRecord] | None = None,
        rng_diff: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        extra: dict[str, Any] = {
            "mode": "paired_deterministic",
            "initial_conditions": {
                "seed": f"0x{self.seed:04X}",
                "asm_rom": str(self.asm_rom_path),
                "asm_rom_sha256": sha256_file_fresh(self.asm_rom_path) if self.asm_rom_path.is_file() else None,
                "c_rom": str(self.c_rom_path),
                "c_rom_sha256": sha256_file_fresh(self.c_rom_path) if self.c_rom_path.is_file() else None,
                "c_noi": str(self.c_noi_path),
                "c_noi_sha256": sha256_file_fresh(self.c_noi_path) if self.c_noi_path.is_file() else None,
                "layout_version": self.layout.version,
                "layout_struct_size": self.layout.struct_size,
                "layout_base_addr": f"0x{self.layout.base_addr:04X}",
                "det_log_addr": f"0x{self.det_log_addr:04X}",
                "initial_sram_hex": self.initial_sram.hex() if self.initial_sram is not None else None,
            },
            "comparison_policy": self.policy.to_dict(),
            "action_history": list(self.action_history),
            "steps_completed": self.step_count,
            "visual_tier_counts": dict(self.visual_tier_counts),
            "latency_summary_ms": self.latency_summary(),
        }
        if asm_calls is not None:
            extra["asm_step_rng_calls"] = [x.to_dict() for x in asm_calls]
        if c_calls is not None:
            extra["c_step_rng_calls"] = [x.to_dict() for x in c_calls]
        if rng_diff is not None:
            extra["rng_diff"] = rng_diff
        return extra

    def _halt_with_failure(
        self,
        *,
        step_index: int,
        action: str,
        kind: str,
        detail: str,
        state_diff: dict[str, Any] | None = None,
        rng_diff: dict[str, Any] | None = None,
        asm_calls: list[th.RngCallRecord] | None = None,
        c_calls: list[th.RngCallRecord] | None = None,
        best_a: np.ndarray | None = None,
        best_c: np.ndarray | None = None,
        timings: StepTimings | None = None,
    ) -> StepOutcome:
        self.halted = True
        bundle_label = f"{self.session_label}_step{step_index:03d}_{kind.lower()}"
        bundle_dir = self.failure_root / PAIRED_FAILURE_SUITE / th._sanitize_name(bundle_label)
        repro_cmd = f'python tools/play_paired.py --replay "{bundle_dir}"'

        div_sig = build_divergence_signature(
            step_index=step_index,
            action=action,
            kind=kind,
            state_diff=state_diff,
            rng_diff=rng_diff,
            detail=detail,
            best_a=best_a,
            best_c=best_c,
        )

        open_sessions = tuple(s for s in (self.asm, self.c) if s is not None and s.is_open)
        bdir = th.capture_failure_bundle(
            suite_name=PAIRED_FAILURE_SUITE,
            label=bundle_label,
            detail=detail,
            seed=self.seed,
            repro_cmd=repro_cmd,
            state_diff=state_diff,
            sessions=open_sessions,
            out_root=self.failure_root,
            outcome=kind,
            first_divergence={
                "step_index": step_index,
                "action": action,
                "kind": kind,
                "detail": detail,
                "divergence_signature": div_sig,
            },
            extra=self._bundle_extra(asm_calls=asm_calls, c_calls=c_calls, rng_diff=rng_diff),
        )
        if best_a is not None and best_c is not None:
            vdp._save_diff_heatmap(bdir, best_a, best_c)

        self.last_bundle_dir = bdir
        scene_now = _asm_semantic_scene(self.asm)[0] if (self.asm is not None and self.asm.is_open) else "UNKNOWN"
        rng_now = th.read_asm_rng(self.asm) if (self.asm is not None and self.asm.is_open) else 0
        outcome = StepOutcome(
            step_index=step_index,
            action=action,
            ok=False,
            scene=scene_now,
            phase=scene_now,
            rng_state=rng_now,
            rng_calls_count=len(asm_calls) if asm_calls is not None else 0,
            visual_tier="MISMATCH" if kind == "VISUAL_MISMATCH" else "HALTED",
            timings=timings or StepTimings(),
            failure_kind=kind,
            failure_detail=detail,
            bundle_dir=bdir,
            repro_cmd=repro_cmd,
            summary_text=f"HALTED [{kind}] step {step_index} ({action}): {detail}",
            state_diff=state_diff,
            rng_diff=rng_diff,
            best_a=best_a,
            best_c=best_c,
        )
        self.last_outcome = outcome
        return outcome


def _extract_expected_identities(payload: dict[str, Any]) -> dict[str, Any]:
    extra = payload.get("extra") or {}
    init_cond = extra.get("initial_conditions") or {}
    sess_by_name = {
        str(s.get("name", "")): s for s in (payload.get("sessions") or []) if isinstance(s, dict)
    }
    asm_sha = init_cond.get("asm_rom_sha256") or (sess_by_name.get("ASM_DET") or {}).get("rom_sha256")
    c_sha = init_cond.get("c_rom_sha256") or (sess_by_name.get("GB_C_DET") or {}).get("rom_sha256")
    noi_sha = init_cond.get("c_noi_sha256")
    return {
        "asm_rom_sha256": asm_sha,
        "c_rom_sha256": c_sha,
        "c_noi_sha256": noi_sha,
        "layout_version": init_cond.get("layout_version"),
        "layout_struct_size": init_cond.get("layout_struct_size"),
        "layout_base_addr": init_cond.get("layout_base_addr"),
        "det_log_addr": init_cond.get("det_log_addr"),
        "git_commit": payload.get("git_commit"),
        "git_dirty": payload.get("git_dirty"),
    }


def verify_replay_identities(
    payload: dict[str, Any],
    *,
    asm_rom: Path,
    c_rom: Path,
    c_noi: Path,
    allow_identity_mismatch: bool = False,
) -> dict[str, Any]:
    """Verify on-disk ROM and symbol/build identities against the recorded bundle.

    Fails closed (`ReplayIdentityError`) in normal replay when any recorded ROM
    or `.noi` symbol identity is missing or differs from the on-disk artifacts.
    When `allow_identity_mismatch=True`, returns an explicit diagnostic report
    distinguishing the override from an identity-verified reproduction.
    """
    expected = _extract_expected_identities(payload)
    missing: list[str] = []
    mismatches: dict[str, dict[str, Any]] = {}
    actual: dict[str, Any] = {}

    for key, path in (("asm_rom_sha256", asm_rom), ("c_rom_sha256", c_rom), ("c_noi_sha256", c_noi)):
        if not path.is_file():
            actual[key] = None
            mismatches[key] = {"expected": expected[key], "actual": f"MISSING_FILE({path})"}
            continue
        digest = sha256_file_fresh(path)
        actual[key] = digest
        if not expected[key]:
            missing.append(key)
        elif str(expected[key]).lower() != digest.lower():
            mismatches[key] = {"expected": expected[key], "actual": digest, "path": str(path)}

    # Validate C build layout / det_log symbols if files exist
    if c_rom.is_file() and c_noi.is_file():
        try:
            lay = th.GameModelLayout.load(c_rom, c_noi)
            syms = th.load_noi_symbols(c_noi)
            det_addr = f"0x{syms['_g_det_rng_log']:04X}" if "_g_det_rng_log" in syms else None
            actual["layout_version"] = lay.version
            actual["layout_struct_size"] = lay.struct_size
            actual["layout_base_addr"] = f"0x{lay.base_addr:04X}"
            actual["det_log_addr"] = det_addr
            for skey in ("layout_version", "layout_struct_size", "layout_base_addr", "det_log_addr"):
                if expected.get(skey) is not None and actual.get(skey) != expected.get(skey):
                    mismatches[skey] = {"expected": expected[skey], "actual": actual[skey]}
        except Exception as exc:  # noqa: BLE001
            mismatches["symbol_layout_load"] = {"expected": "valid", "actual": f"{type(exc).__name__}: {exc}"}

    cur_git_sha, cur_git_dirty = th.get_git_build_id()
    git_differs = bool(expected.get("git_commit") and expected["git_commit"] != cur_git_sha)

    identity_verified = (not missing) and (not mismatches)
    if identity_verified:
        status = "IDENTITY_VERIFIED"
    elif mismatches:
        status = "DIAGNOSTIC_OVERRIDE_MISMATCH" if allow_identity_mismatch else "IDENTITY_MISMATCH"
    else:
        status = "DIAGNOSTIC_OVERRIDE_MISSING_IDENTITY" if allow_identity_mismatch else "MISSING_RECORDED_IDENTITY"

    report: dict[str, Any] = {
        "status": status,
        "identity_verified": identity_verified,
        "override_used": bool(allow_identity_mismatch and not identity_verified),
        "missing_identities": missing,
        "mismatches": mismatches,
        "expected": expected,
        "actual": actual,
        "git_commit_current": cur_git_sha,
        "git_dirty_current": cur_git_dirty,
        "git_commit_differs": git_differs,
    }

    if not identity_verified and not allow_identity_mismatch:
        parts: list[str] = []
        if missing:
            parts.append(f"missing recorded identity field(s): {', '.join(missing)}")
        if mismatches:
            m_desc = ", ".join(
                f"{k} (expected={v['expected']}, actual={v['actual']})"
                for k, v in mismatches.items()
            )
            parts.append(f"mismatched build/ROM identity: {m_desc}")
        raise ReplayIdentityError(
            "Refusing normal replay due to unverified build/ROM identity: "
            + "; ".join(parts)
            + ". Pass --allow-identity-mismatch for an explicit diagnostic experiment against a different build or legacy bundle.",
            report=report,
        )

    return report


def _extract_expected_signature(payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """Extract normalized divergence signature from `repro.json`, handling older bundles honestly."""
    orig_div = payload.get("first_divergence") or {}
    if not orig_div:
        return None, "none"
    if isinstance(orig_div.get("divergence_signature"), dict):
        return _canonicalize_sig_value(orig_div["divergence_signature"]), "recorded_signature"

    # Legacy fallback: derive signature from top-level state_diff or extra.rng_diff if present
    extra = payload.get("extra") or {}
    st_diff = payload.get("state_diff")
    rng_diff = extra.get("rng_diff")
    if st_diff is not None or rng_diff is not None:
        derived = build_divergence_signature(
            step_index=int(orig_div.get("step_index", -1)),
            action=str(orig_div.get("action", "")),
            kind=str(orig_div.get("kind", "")),
            state_diff=st_diff,
            rng_diff=rng_diff,
            detail=str(orig_div.get("detail", "")),
        )
        return derived, "derived_from_legacy_diff"

    return None, "legacy_coarse_only"


def _classify_replay_outcome(
    *,
    payload: dict[str, Any],
    actual_outcome: StepOutcome | None,
    identity_report: dict[str, Any],
) -> dict[str, Any]:
    """Classify replay comparison strictly: never call a coarse or identity-overridden
    match an identity-verified exact reproduction.
    """
    orig_div = payload.get("first_divergence") or {}
    expected_sig, sig_source = _extract_expected_signature(payload)
    identity_verified = bool(identity_report["identity_verified"])

    if actual_outcome is None:
        return {
            "ok": True,
            "match_classification": "NO_DIVERGENCE_RESOLVED",
            "reproduced_exact": False,
            "signature_matched": False,
            "coarse_matched": False,
            "identity_verified": identity_verified,
            "signature_source": sig_source,
            "expected_signature": expected_sig,
            "actual_signature": None,
        }

    actual_sig = build_divergence_signature(
        step_index=actual_outcome.step_index,
        action=actual_outcome.action,
        kind=actual_outcome.failure_kind,
        state_diff=actual_outcome.state_diff,
        rng_diff=actual_outcome.rng_diff,
        detail=actual_outcome.failure_detail,
        best_a=actual_outcome.best_a,
        best_c=actual_outcome.best_c,
    )
    coarse_matched = (
        orig_div.get("step_index") == actual_outcome.step_index
        and orig_div.get("action") == actual_outcome.action
        and orig_div.get("kind") == actual_outcome.failure_kind
    )

    if not coarse_matched:
        return {
            "ok": False,
            "match_classification": "DIFFERENT_DIVERGENCE",
            "reproduced_exact": False,
            "signature_matched": False,
            "coarse_matched": False,
            "identity_verified": identity_verified,
            "signature_source": sig_source,
            "expected_signature": expected_sig,
            "actual_signature": actual_sig,
        }

    if expected_sig is None:
        # Older bundle with no signature / diff payload -> honest weaker classification
        return {
            "ok": False,
            "match_classification": "WEAK_MATCH_LEGACY_NO_SIGNATURE",
            "reproduced_exact": False,
            "signature_matched": False,
            "coarse_matched": True,
            "identity_verified": identity_verified,
            "signature_source": sig_source,
            "expected_signature": None,
            "actual_signature": actual_sig,
        }

    sig_matched = (expected_sig == actual_sig)
    if not sig_matched:
        return {
            "ok": False,
            "match_classification": "WEAK_MATCH_SAME_KIND_DIFFERENT_SIGNATURE",
            "reproduced_exact": False,
            "signature_matched": False,
            "coarse_matched": True,
            "identity_verified": identity_verified,
            "signature_source": sig_source,
            "expected_signature": expected_sig,
            "actual_signature": actual_sig,
        }

    if identity_verified:
        return {
            "ok": False,
            "match_classification": "EXACT_REPRODUCTION",
            "reproduced_exact": True,
            "signature_matched": True,
            "coarse_matched": True,
            "identity_verified": True,
            "signature_source": sig_source,
            "expected_signature": expected_sig,
            "actual_signature": actual_sig,
        }

    return {
        "ok": False,
        "match_classification": "DIAGNOSTIC_SIGNATURE_MATCH",
        "reproduced_exact": False,
        "signature_matched": True,
        "coarse_matched": True,
        "identity_verified": False,
        "signature_source": sig_source,
        "expected_signature": expected_sig,
        "actual_signature": actual_sig,
    }


def replay_paired_bundle(
    bundle_or_repro: Path,
    *,
    override_asm_rom: Path | None = None,
    override_c_rom: Path | None = None,
    override_c_noi: Path | None = None,
    allow_identity_mismatch: bool = False,
    failure_root: Path = th.FAILURE_ROOT,
) -> dict[str, Any]:
    """Replay a saved `paired_play` failure/snapshot bundle from cold boot.

    Verifies saved ROM SHA-256 and `.noi`/layout build identities before normal
    replay (failing closed with `ReplayIdentityError` when missing or mismatched).
    Pass `allow_identity_mismatch=True` for explicit diagnostic experiments
    against another ROM or older bundle.
    """
    repro_path = bundle_or_repro / "repro.json" if bundle_or_repro.is_dir() else bundle_or_repro
    if not repro_path.is_file():
        raise FileNotFoundError(f"Replay bundle repro.json not found: {repro_path}")

    payload = json.loads(repro_path.read_text(encoding="utf-8"))
    extra = payload.get("extra") or {}
    init_cond = extra.get("initial_conditions") or {}
    seed_str = init_cond.get("seed") or payload.get("seed") or f"0x{DEFAULT_SEED:04X}"
    seed = int(seed_str, 0)
    policy = ComparisonPolicy.from_dict(extra.get("comparison_policy") or {})
    actions: list[str] = list(extra.get("action_history") or [])
    sram_hex = init_cond.get("initial_sram_hex")
    init_sram = bytes.fromhex(sram_hex) if sram_hex else None

    asm_rom = override_asm_rom or Path(init_cond.get("asm_rom") or th.ASM_DET_ROM_PATH)
    c_rom = override_c_rom or Path(init_cond.get("c_rom") or th.C_DET_ROM_PATH)
    c_noi = override_c_noi or Path(init_cond.get("c_noi") or th.C_DET_NOI_PATH)

    # Strict pre-replay build/ROM/symbol identity verification
    identity_report = verify_replay_identities(
        payload,
        asm_rom=asm_rom,
        c_rom=c_rom,
        c_noi=c_noi,
        allow_identity_mismatch=allow_identity_mismatch,
    )

    orig_div = payload.get("first_divergence") or {}
    replay_label = f"replay_{repro_path.parent.name}"

    with PairedParitySession(
        seed=seed,
        policy=policy,
        asm_rom_path=asm_rom,
        c_rom_path=c_rom,
        c_noi_path=c_noi,
        initial_sram=init_sram,
        session_label=replay_label,
        failure_root=failure_root,
    ) as sess:
        boot_out = sess.last_outcome
        assert boot_out is not None
        if not boot_out.ok:
            cls = _classify_replay_outcome(payload=payload, actual_outcome=boot_out, identity_report=identity_report)
            return {
                **cls,
                "identity_report": identity_report,
                "expected_divergence": orig_div,
                "actual_divergence": {
                    "step_index": 0,
                    "action": "boot_to_guild",
                    "kind": boot_out.failure_kind,
                    "detail": boot_out.failure_detail,
                },
                "steps_executed": 0,
                "latency_summary_ms": sess.latency_summary(),
                "bundle_dir": str(boot_out.bundle_dir) if boot_out.bundle_dir else None,
            }

        for act in actions:
            out = sess.step(act)
            if not out.ok:
                cls = _classify_replay_outcome(payload=payload, actual_outcome=out, identity_report=identity_report)
                return {
                    **cls,
                    "identity_report": identity_report,
                    "expected_divergence": orig_div,
                    "actual_divergence": {
                        "step_index": out.step_index,
                        "action": out.action,
                        "kind": out.failure_kind,
                        "detail": out.failure_detail,
                    },
                    "steps_executed": out.step_index,
                    "latency_summary_ms": sess.latency_summary(),
                    "bundle_dir": str(out.bundle_dir) if out.bundle_dir else None,
                }

        cls = _classify_replay_outcome(payload=payload, actual_outcome=None, identity_report=identity_report)
        return {
            **cls,
            "identity_report": identity_report,
            "expected_divergence": orig_div,
            "actual_divergence": None,
            "steps_executed": len(actions),
            "latency_summary_ms": sess.latency_summary(),
            "visual_tier_counts": dict(sess.visual_tier_counts),
        }
