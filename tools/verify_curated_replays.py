#!/usr/bin/env python3
"""Curated Replay Fixture Verifier & Mandatory Regression Gate (`curated_replays`).

Verifies the durable JSON replay fixture library under `fixtures/replays/`
against `PairedParitySession` (`src/asm_deterministic.gb` == `c_src/cave_noire_c_deterministic.gb`,
full mapped gameplay state + ordered RNG call stream + settled 160x144 framebuffer
+ 512/512 low-nibble SRAM parity, zero mid-run reseeding).

Default Mandatory Gate Mode (`python tools/verify_curated_replays.py`):
  - CR1: Manifest, Schema v1, Hygiene (JSON-only, compact), Coverage, Summary Totals & ROM Identity Audit
  - CR2: Curated Representative Playthroughs, Dark Floor, Game Over & 5-Quest Persistence Chain (EQUIV)
  - CR3: All 6 Confirmed Bug-Regression Fixtures + Live Trigger Confirmation (EQUIV)
  - CR4: Replay Stability (Repeatability) & Live Negative Controls (tampered action, tampered seed,
         tampered expected RNG, strict-identity fail-closed) (EXACT)

Optional Stress Modes (kept separate from the default mandatory gate):
  - `--extended`          : Also replays ALL `"extended"` tier fixtures in `fixtures/replays/`.
  - `--sweep N [--seed S]`: Runs N additional live AI dual-parity seeds via `run_ai_parity`.
  - `--strict-identity`   : Fails closed if on-disk ROM/symbol SHA-256 differs from fixture provenance.
  - `--fixture ID`        : Replay a single fixture by `fixture_id` (diagnostic mode).

Usage:
    python tools/verify_curated_replays.py
    python tools/verify_curated_replays.py --strict-identity
    python tools/verify_curated_replays.py --extended
    python tools/verify_curated_replays.py --sweep 4 --seed 0x2025
"""

from __future__ import annotations

import argparse
import copy
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import sys
import time
from typing import Any, Sequence

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
FIXTURES_DIR = REPO_ROOT / "fixtures" / "replays"
MANIFEST_PATH = FIXTURES_DIR / "manifest.json"
sys.path.insert(0, str(TOOLS_DIR))

import ai_player as aip  # noqa: E402
import paired_session as ps  # noqa: E402
import run_ai_parity as rap  # noqa: E402
import test_harness as th  # noqa: E402

SUITE_NAME = "curated_replays"
SCHEMA_VERSION = 1

VALID_TIERS: tuple[str, ...] = ("gate", "extended")
VALID_CATEGORIES: tuple[str, ...] = (
    "long_playthrough",
    "persistence_chain",
    "outcome_game_over",
    "bug_regression",
)
ALLOWED_COMMITTED_VISUAL_MODES: tuple[str, ...] = ("fast", "full")

# Forbidden bulky / binary / media extensions inside fixtures/replays/
FORBIDDEN_SUFFIXES: frozenset[str] = frozenset({
    ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp",
    ".gb", ".gbc", ".ips", ".ram", ".state", ".sav",
    ".bin", ".sym", ".noi", ".map", ".o", ".ihx", ".cdb",
    ".wav", ".mp3", ".ogg", ".zip", ".tar", ".gz",
})

MAX_FIXTURE_FILE_BYTES = 32 * 1024
MAX_TOTAL_FIXTURES_BYTES = 256 * 1024

HEX_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
HEX_U16_RE = re.compile(r"^0x[0-9A-Fa-f]{4}$")

# Required live-confirmed trigger mechanic for each bug-regression fixture (no unmapped fallback)
BUG_REQUIRED_MECHANICS: dict[str, str] = {
    "bug_01_exit_door_poison": "exit_door_poison_tick",
    "bug_02_aim_cursor_hud_dirty": "aim_cursor_fire_confirm",
    "bug_03_fairy_down_facing": "fairy_rescue_down_to_right",
    "bug_04_lethal_monster_loop": "lethal_monster_full_loop",
    "bug_05_autotarget_crumble_defer": "crumble_defer_autotarget",
    "bug_06_warning_sprite_explore": "warning_sprite_explore_only",
}

# Bug fixtures that must be strictly shorter than their parent AI trace (prefix-minimized)
BUG_MINIMIZED_PREFIX_IDS: frozenset[str] = frozenset({
    "bug_02_aim_cursor_hud_dirty",
    "bug_03_fairy_down_facing",
    "bug_05_autotarget_crumble_defer",
    "bug_06_warning_sprite_explore",
})

WARNING_OAM_TILES: frozenset[int] = frozenset({0x42, 0x56, 0x5A})


@dataclass
class ReplayOutcome:
    fixture_id: str
    ok: bool
    parity_ok: bool
    checkpoint_ok: bool
    identity_ok: bool
    identity_status: str
    step_count: int = 0
    final_scene: str = ""
    final_phase: str = ""
    final_rng_state: str = ""
    total_rng_calls: int = 0
    quests_cleared: int = 0
    game_overs: int = 0
    max_floor_reached: int = 0
    sram_unlocked_levels: list[int] = field(default_factory=lambda: [1, 1, 1, 1])
    sram_parity_ok: bool = True
    mechanics_exercised: list[str] = field(default_factory=list)
    visual_tier_counts: dict[str, int] = field(default_factory=dict)
    wall_time_s: float = 0.0
    failure_kind: str = ""
    failure_detail: str = ""
    checkpoint_mismatches: dict[str, dict[str, Any]] = field(default_factory=dict)
    identity_mismatches: dict[str, dict[str, Any]] = field(default_factory=dict)
    bundle_dir: str = ""

    def expected_dict(self) -> dict[str, Any]:
        return {
            "step_count": self.step_count,
            "final_scene": self.final_scene,
            "final_phase": self.final_phase,
            "final_rng_state": self.final_rng_state,
            "total_rng_calls": self.total_rng_calls,
            "quests_cleared": self.quests_cleared,
            "game_overs": self.game_overs,
            "max_floor_reached": self.max_floor_reached,
            "sram_unlocked_levels": list(self.sram_unlocked_levels),
            "mechanics_exercised": sorted(set(self.mechanics_exercised)),
        }


def _visible_warning_oam_tiles(rom_sess: th.RomSession) -> list[int]:
    """Return sorted overhead warning tile IDs ($42/$56/$5A) currently visible (Y != 0) in OAM."""
    tiles: list[int] = []
    for slot in range(40):
        base = 0xFE00 + slot * 4
        y = rom_sess.read_u8(base)
        if y == 0:
            continue
        tile = rom_sess.read_u8(base + 2)
        if tile in WARNING_OAM_TILES:
            tiles.append(tile)
    return sorted(tiles)


def compute_current_rom_identities(
    *,
    asm_rom: Path = th.ASM_DET_ROM_PATH,
    c_rom: Path = th.C_DET_ROM_PATH,
    c_noi: Path = th.C_DET_NOI_PATH,
) -> dict[str, Any]:
    """Compute fresh SHA-256 & layout identities for current on-disk deterministic builds."""
    for p in (asm_rom, c_rom, c_noi):
        if not p.is_file():
            raise FileNotFoundError(f"Missing deterministic build artifact: {p}")
    layout = th.GameModelLayout.load(c_rom, c_noi)
    return {
        "asm_det_sha256": ps.sha256_file_fresh(asm_rom),
        "c_det_sha256": ps.sha256_file_fresh(c_rom),
        "c_det_noi_sha256": ps.sha256_file_fresh(c_noi),
        "layout_version": layout.version,
        "layout_struct_size": layout.struct_size,
    }


def check_fixture_rom_identities(
    fixture: dict[str, Any],
    current_identities: dict[str, Any],
) -> tuple[bool, str, dict[str, dict[str, Any]]]:
    """Compare fixture provenance ROM/symbol/layout identities against current on-disk builds."""
    prov = fixture.get("provenance") or {}
    rec_ids = prov.get("rom_identities") or {}
    mismatches: dict[str, dict[str, Any]] = {}
    for key in ("asm_det_sha256", "c_det_sha256", "c_det_noi_sha256", "layout_version", "layout_struct_size"):
        exp_val = rec_ids.get(key)
        act_val = current_identities.get(key)
        if exp_val is None:
            mismatches[key] = {"expected": None, "actual": act_val}
        elif isinstance(exp_val, str):
            if exp_val.lower() != str(act_val).lower():
                mismatches[key] = {"expected": exp_val, "actual": act_val}
        elif exp_val != act_val:
            mismatches[key] = {"expected": exp_val, "actual": act_val}
    if not mismatches:
        return True, "IDENTITY_EXACT", {}
    return False, "IDENTITY_DRIFT", mismatches


def extract_seed_int(fixture: dict[str, Any]) -> int:
    """Parse and validate `seed` (structured `{hex, int}` per schema v1)."""
    seed_obj = fixture.get("seed")
    if isinstance(seed_obj, dict):
        if "hex" not in seed_obj or "int" not in seed_obj:
            raise ValueError(f"seed dict missing 'hex' or 'int': {seed_obj!r}")
        s_hex = str(seed_obj["hex"])
        s_int = int(seed_obj["int"])
        if not HEX_U16_RE.match(s_hex):
            raise ValueError(f"seed.hex malformed: {s_hex!r}")
        if int(s_hex, 16) != s_int or not (0 <= s_int <= 0xFFFF):
            raise ValueError(f"seed.hex/seed.int mismatch or out of uint16 range: {seed_obj!r}")
        return s_int
    raise ValueError(f"seed must be object {{\"hex\": \"0xXXXX\", \"int\": N}}, got {type(seed_obj).__name__}")


def validate_fixture_schema(
    fixture: dict[str, Any],
    *,
    expected_id: str | None = None,
) -> list[str]:
    """Strictly validate a schema-v1 replay fixture JSON object. Returns list of error strings."""
    errors: list[str] = []
    if fixture.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version={fixture.get('schema_version')!r}, expected {SCHEMA_VERSION}")

    fid = fixture.get("fixture_id")
    if not isinstance(fid, str) or not fid:
        errors.append("fixture_id must be a non-empty string")
    elif expected_id is not None and fid != expected_id:
        errors.append(f"fixture_id={fid!r} does not match expected {expected_id!r}")

    if fixture.get("tier") not in VALID_TIERS:
        errors.append(f"tier={fixture.get('tier')!r} not in {VALID_TIERS}")
    if fixture.get("category") not in VALID_CATEGORIES:
        errors.append(f"category={fixture.get('category')!r} not in {VALID_CATEGORIES}")
    if not isinstance(fixture.get("description"), str) or not fixture["description"].strip():
        errors.append("description must be a non-empty string")

    try:
        extract_seed_int(fixture)
    except ValueError as exc:
        errors.append(str(exc))

    sram_hex = fixture.get("initial_sram_hex")
    if not isinstance(sram_hex, str):
        errors.append("initial_sram_hex must be a string ('' for blank or 1024-char hex)")
    elif sram_hex != "":
        if len(sram_hex) != 1024:
            errors.append(f"initial_sram_hex length={len(sram_hex)}, expected 0 or 1024 (512 bytes)")
        else:
            try:
                raw = bytes.fromhex(sram_hex)
                if all(b == 0 for b in raw):
                    errors.append("initial_sram_hex should be compact '' when all 512 bytes are 0x00")
            except ValueError as exc:
                errors.append(f"initial_sram_hex invalid hex: {exc}")

    actions = fixture.get("actions")
    if not isinstance(actions, list) or len(actions) == 0:
        errors.append("actions must be a non-empty list")
    else:
        bad_acts = [a for a in actions if not isinstance(a, str) or a not in ps.SUPPORTED_ACTIONS]
        if bad_acts:
            errors.append(f"unsupported actions found: {bad_acts[:5]}")

    pol = fixture.get("comparison_policy")
    if not isinstance(pol, dict):
        errors.append("comparison_policy must be a dict")
    else:
        for req_k in ("visual_mode", "check_state", "check_rng_stream", "check_sram_on_menu_boundaries", "audio_compared"):
            if req_k not in pol:
                errors.append(f"comparison_policy missing {req_k!r}")
        if pol.get("visual_mode") not in ALLOWED_COMMITTED_VISUAL_MODES:
            errors.append(
                f"comparison_policy.visual_mode={pol.get('visual_mode')!r} not in {ALLOWED_COMMITTED_VISUAL_MODES} "
                f"(committed fixtures must not disable visual parity with 'off')"
            )
        if pol.get("check_state") is not True or pol.get("check_rng_stream") is not True:
            errors.append("comparison_policy must keep check_state=True and check_rng_stream=True")
        if pol.get("check_sram_on_menu_boundaries") is not True:
            errors.append("comparison_policy must keep check_sram_on_menu_boundaries=True")

    prov = fixture.get("provenance")
    if not isinstance(prov, dict):
        errors.append("provenance must be a dict")
    else:
        if not isinstance(prov.get("origin_commit"), str) or len(prov["origin_commit"]) < 7:
            errors.append("provenance.origin_commit missing or too short")
        if not isinstance(prov.get("source_trace"), str) or not prov["source_trace"]:
            errors.append("provenance.source_trace missing")
        rids = prov.get("rom_identities")
        if not isinstance(rids, dict):
            errors.append("provenance.rom_identities must be a dict")
        else:
            for hk in ("asm_det_sha256", "c_det_sha256", "c_det_noi_sha256"):
                hv = rids.get(hk)
                if not isinstance(hv, str) or not HEX_SHA256_RE.match(hv):
                    errors.append(f"provenance.rom_identities.{hk} must be 64-char lowercase hex")
            if not isinstance(rids.get("layout_version"), int) or rids["layout_version"] < 1:
                errors.append("provenance.rom_identities.layout_version must be positive int")
            if not isinstance(rids.get("layout_struct_size"), int) or rids["layout_struct_size"] < 256:
                errors.append("provenance.rom_identities.layout_struct_size must be int >= 256")

    exp = fixture.get("expected")
    if not isinstance(exp, dict):
        errors.append("expected must be a dict")
    else:
        req_exp = (
            "step_count", "final_scene", "final_phase", "final_rng_state",
            "total_rng_calls", "quests_cleared", "game_overs", "max_floor_reached",
            "sram_unlocked_levels", "mechanics_exercised",
        )
        for k in req_exp:
            if k not in exp:
                errors.append(f"expected missing {k!r}")
        if isinstance(actions, list) and exp.get("step_count") != len(actions):
            errors.append(f"expected.step_count={exp.get('step_count')} != len(actions)={len(actions)}")
        if not isinstance(exp.get("final_rng_state"), str) or not HEX_U16_RE.match(exp["final_rng_state"]):
            errors.append(f"expected.final_rng_state malformed: {exp.get('final_rng_state')!r}")
        ul = exp.get("sram_unlocked_levels")
        if not isinstance(ul, list) or len(ul) != 4 or not all(isinstance(x, int) and 1 <= x <= 11 for x in ul):
            errors.append(f"expected.sram_unlocked_levels must be 4 ints in 1..11, got {ul!r}")
        mechs = exp.get("mechanics_exercised")
        if not isinstance(mechs, list) or not all(isinstance(m, str) and m for m in mechs):
            errors.append("expected.mechanics_exercised must be a list of non-empty strings")

    return errors


def compare_expected_checkpoints(
    expected: dict[str, Any],
    actual: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Compare expected deterministic fixture checkpoints against live replay checkpoints."""
    mismatches: dict[str, dict[str, Any]] = {}
    exact_keys = (
        "step_count",
        "final_scene",
        "final_phase",
        "final_rng_state",
        "total_rng_calls",
        "quests_cleared",
        "game_overs",
        "max_floor_reached",
        "sram_unlocked_levels",
    )
    for key in exact_keys:
        exp_val = expected.get(key)
        act_val = actual.get(key)
        if key == "final_rng_state" and isinstance(exp_val, str) and isinstance(act_val, str):
            if exp_val.upper() != act_val.upper():
                mismatches[key] = {"expected": exp_val, "actual": act_val}
        elif exp_val != act_val:
            mismatches[key] = {"expected": exp_val, "actual": act_val}

    exp_mechs = sorted(set(expected.get("mechanics_exercised") or ()))
    act_mechs = sorted(set(actual.get("mechanics_exercised") or ()))
    missing_mechs = [m for m in exp_mechs if m not in act_mechs]
    if missing_mechs:
        mismatches["mechanics_exercised"] = {
            "expected_missing": missing_mechs,
            "actual": act_mechs,
        }
    return mismatches


def replay_fixture_live(
    fixture: dict[str, Any],
    *,
    strict_identity: bool = False,
    current_identities: dict[str, Any] | None = None,
    check_expected: bool = True,
    session_label_prefix: str = "curated_",
    failure_root: Path = th.FAILURE_ROOT,
) -> ReplayOutcome:
    """Replay a single schema-v1 fixture from cold boot through `PairedParitySession`.

    Verifies:
      - Optional strict ROM/symbol SHA-256 identity enforcement (`strict_identity=True`)
      - Zero-reseed dual parity (`ASM_DET == GB_C_DET`: state, RNG stream, visual, SRAM)
      - Live mechanic detection (including strict Item 4/5 bug trigger confirmations)
      - Exact final deterministic checkpoints (`expected.*`) when `check_expected=True`
    """
    fid = str(fixture.get("fixture_id", "unknown"))
    t0 = time.perf_counter()

    cur_ids = current_identities or compute_current_rom_identities()
    id_ok, id_status, id_mismatches = check_fixture_rom_identities(fixture, cur_ids)
    if strict_identity and not id_ok:
        return ReplayOutcome(
            fixture_id=fid,
            ok=False,
            parity_ok=False,
            checkpoint_ok=False,
            identity_ok=False,
            identity_status="IDENTITY_MISMATCH",
            wall_time_s=round(time.perf_counter() - t0, 2),
            failure_kind="IDENTITY_MISMATCH",
            failure_detail=f"Strict ROM/build identity check failed: {id_mismatches}",
            identity_mismatches=id_mismatches,
        )

    seed = extract_seed_int(fixture)
    sram_hex = str(fixture.get("initial_sram_hex") or "")
    init_sram = bytes.fromhex(sram_hex) if sram_hex else None
    policy = ps.ComparisonPolicy.from_dict(fixture.get("comparison_policy") or {})
    actions: list[str] = list(fixture.get("actions") or [])

    mechanics: set[str] = set()
    quests_cleared = 0
    game_overs = 0
    max_floor_reached = 0
    total_rng_calls = 0
    pending_deferred_crumble: tuple[int, int, int, int] | None = None
    saw_warn_suppressed_in_target_adj = False
    saw_crack_oam_in_explore = False
    saw_warn_cleared_on_target_reface = False

    with ps.PairedParitySession(
        seed=seed,
        policy=policy,
        initial_sram=init_sram,
        session_label=f"{session_label_prefix}{fid}",
        failure_root=failure_root,
    ) as sess:
        assert sess.asm is not None and sess.c is not None
        boot = sess.last_outcome
        assert boot is not None
        total_rng_calls += boot.rng_calls_count
        if not boot.ok:
            return ReplayOutcome(
                fixture_id=fid,
                ok=False,
                parity_ok=False,
                checkpoint_ok=False,
                identity_ok=id_ok,
                identity_status=id_status,
                step_count=0,
                final_scene=boot.scene,
                final_phase=boot.phase,
                final_rng_state=f"0x{boot.rng_state:04X}",
                total_rng_calls=total_rng_calls,
                wall_time_s=round(time.perf_counter() - t0, 2),
                failure_kind=boot.failure_kind,
                failure_detail=boot.failure_detail,
                identity_mismatches=id_mismatches,
                bundle_dir=str(boot.bundle_dir or ""),
            )

        last_out = boot
        for step_idx, act in enumerate(actions, 1):
            pre_obs = aip.observe_paired_session(sess)
            pre_room = pre_obs.room_by_id(pre_obs.active_room) if pre_obs.scene == "DUNGEON" else None
            pre_c_hud_tile = sess.c.read_u8(0x9A0A) if pre_obs.substate == "AIM_CURSOR" else 0
            pre_monsters = (
                {
                    m.slot: (m.room_id, m.row, m.col, m.hp, m.anim_state, m.flags)
                    for m in pre_obs.monsters
                }
                if pre_obs.scene == "DUNGEON"
                else {}
            )
            pre_active_room_slots = (
                sorted(m.slot for m in pre_obs.monsters if m.room_id == pre_obs.active_room)
                if pre_obs.scene == "DUNGEON"
                else []
            )

            out = sess.step(act)
            last_out = out
            total_rng_calls += out.rng_calls_count
            if not out.ok:
                return ReplayOutcome(
                    fixture_id=fid,
                    ok=False,
                    parity_ok=False,
                    checkpoint_ok=False,
                    identity_ok=id_ok,
                    identity_status=id_status,
                    step_count=step_idx,
                    final_scene=out.scene,
                    final_phase=out.phase,
                    final_rng_state=f"0x{out.rng_state:04X}",
                    total_rng_calls=total_rng_calls,
                    quests_cleared=quests_cleared,
                    game_overs=game_overs,
                    max_floor_reached=max_floor_reached,
                    mechanics_exercised=sorted(mechanics),
                    visual_tier_counts=dict(sess.visual_tier_counts),
                    wall_time_s=round(time.perf_counter() - t0, 2),
                    failure_kind=out.failure_kind,
                    failure_detail=f"step {step_idx} ({act}): {out.failure_detail}",
                    identity_mismatches=id_mismatches,
                    bundle_dir=str(out.bundle_dir or ""),
                )

            post_obs = aip.observe_paired_session(sess)
            if post_obs.scene in ("DUNGEON", "CLEARED", "GAME_OVER"):
                if post_obs.floor > max_floor_reached:
                    max_floor_reached = post_obs.floor
            if post_obs.scene == "CLEARED" and pre_obs.scene != "CLEARED":
                quests_cleared += 1
            if post_obs.scene == "GAME_OVER" and pre_obs.scene != "GAME_OVER":
                game_overs += 1

            # --- Live mechanic & Bug #1-#6 trigger detection ---
            if post_obs.scene == "DUNGEON":
                if post_obs.is_dark_floor != 0:
                    mechanics.add("dark_floor_fog")
                if post_obs.poison_turns > 0:
                    mechanics.add("poison_active")
                if post_obs.active_buff != 0:
                    mechanics.add("buff_active")

                # Bug #6 live OAM inspection: warning sprites suppressed in TARGET_ADJ,
                # visible ($5A) in EXPLORE when facing a crack, and cleared on TARGET_ADJ re-face!
                if post_obs.substate == "TARGET_ADJ" and post_obs.warning_flags != 0:
                    if not _visible_warning_oam_tiles(sess.asm) and not _visible_warning_oam_tiles(sess.c):
                        saw_warn_suppressed_in_target_adj = True
                if post_obs.substate == "EXPLORE" and (post_obs.warning_flags & 0x02) != 0:
                    if 0x5A in _visible_warning_oam_tiles(sess.asm) and 0x5A in _visible_warning_oam_tiles(sess.c):
                        saw_crack_oam_in_explore = True
                if (
                    saw_crack_oam_in_explore
                    and pre_obs.scene == "DUNGEON"
                    and pre_obs.substate == "EXPLORE"
                    and (pre_obs.warning_flags & 0x02) != 0
                    and post_obs.substate == "TARGET_ADJ"
                    and (post_obs.warning_flags & 0x02) == 0
                    and not _visible_warning_oam_tiles(sess.asm)
                    and not _visible_warning_oam_tiles(sess.c)
                ):
                    saw_warn_cleared_on_target_reface = True
                if saw_warn_suppressed_in_target_adj and saw_warn_cleared_on_target_reface:
                    mechanics.add("warning_sprite_explore_only")

            if pre_obs.scene == "DUNGEON":
                if post_obs.scene == "DUNGEON" and post_obs.floor > pre_obs.floor:
                    mechanics.add("stairs_descent")
                if pre_obs.substate == "ITEM_SLOT" and act == "a" and pre_obs.item_menu_action == 0:
                    mechanics.add("item_use")
                if pre_obs.substate == "TARGET_ADJ" and act == "a":
                    if pre_obs.target_kind == 2:
                        mechanics.add("chest_open")
                    elif pre_obs.target_kind == 1:
                        mechanics.add("melee_combat")

                # Bug #2 live VRAM HUD check: $9A0A transitions 0xAC (aimed item) -> 0x8E/0x96 (hero/poison)
                if pre_obs.substate == "AIM_CURSOR" and act == "a" and post_obs.substate == "EXPLORE":
                    mechanics.add("aim_cursor_spell")
                    if pre_obs.pending_item_id == aip.ITEM_FIRE:
                        expected_hud = 0x96 if post_obs.poison_turns > 0 else 0x8E
                        post_c_hud_tile = sess.c.read_u8(0x9A0A)
                        post_asm_hud_tile = sess.asm.read_u8(0x9A0A)
                        if (
                            pre_c_hud_tile == 0xAC
                            and post_c_hud_tile == expected_hud
                            and post_asm_hud_tile == expected_hud
                        ):
                            mechanics.add("aim_cursor_fire_confirm")

                # Bug #3: Fairy rescue from above (FACING_DOWN=3 -> FACING_RIGHT=0)
                if pre_obs.quest_type == 4 and post_obs.quest_progress > pre_obs.quest_progress:
                    mechanics.add("fairy_rescue")
                    if (
                        pre_obs.substate == "ADJ_ITEM"
                        and pre_obs.player_facing == 3
                        and act == "a"
                        and post_obs.player_facing == 0
                    ):
                        mechanics.add("fairy_rescue_down_to_right")

                if pre_room is not None:
                    pre_tile = pre_room.tiles[pre_obs.player_row][pre_obs.player_col]
                    if (
                        pre_tile == aip.TILE_WARP
                        and act == "a"
                        and post_obs.scene == "DUNGEON"
                        and post_obs.active_room != pre_obs.active_room
                    ):
                        mechanics.add("warp_pad")
                    # Bug #1: Exit Door ($11) ticks poison before Quest Clear dispatch
                    if pre_tile == aip.TILE_EXIT_DOOR and act == "a" and post_obs.scene == "CLEARED":
                        mechanics.add("exit_door_clear")
                        if pre_obs.poison_turns > 0 and post_obs.poison_turns == pre_obs.poison_turns - 1:
                            mechanics.add("exit_door_poison_tick")

                # Bug #4: Lethal Game Over step must still execute higher-index monster slots
                if pre_obs.hp > 0 and post_obs.scene == "GAME_OVER" and post_obs.hp == 0:
                    mechanics.add("game_over_lethal_combat")
                    post_monsters = {
                        m.slot: (m.room_id, m.row, m.col, m.hp, m.anim_state, m.flags)
                        for m in post_obs.monsters
                    }
                    changed_slots = sorted(
                        s
                        for s in (set(pre_monsters) | set(post_monsters))
                        if pre_monsters.get(s) != post_monsters.get(s)
                    )
                    if (
                        pre_active_room_slots
                        and len(changed_slots) >= 2
                        and any(s > pre_active_room_slots[0] for s in changed_slots)
                    ):
                        mechanics.add("lethal_monster_full_loop")

                # Bug #5: stepping off $0F crumbled floor into same-room TARGET_ADJ defers
                # collapse until TARGET_ADJ resolves -> $1E
                if (
                    post_obs.scene == "DUNGEON"
                    and pre_room is not None
                    and post_obs.active_room == pre_obs.active_room
                    and post_obs.floor == pre_obs.floor
                ):
                    post_room = post_obs.room_by_id(post_obs.active_room)
                    if (
                        post_room is not None
                        and (pre_obs.player_row, pre_obs.player_col) != (post_obs.player_row, post_obs.player_col)
                        and pre_room.tiles[pre_obs.player_row][pre_obs.player_col] == aip.TILE_CRUMBLED
                        and post_obs.substate == "TARGET_ADJ"
                        and post_room.tiles[pre_obs.player_row][pre_obs.player_col] == aip.TILE_CRUMBLED
                    ):
                        pending_deferred_crumble = (
                            post_obs.floor,
                            post_obs.active_room,
                            pre_obs.player_row,
                            pre_obs.player_col,
                        )
                    elif (
                        pending_deferred_crumble is not None
                        and pre_obs.substate == "TARGET_ADJ"
                        and post_obs.substate == "EXPLORE"
                    ):
                        df, dr_id, drow, dcol = pending_deferred_crumble
                        if (
                            post_room is not None
                            and post_obs.floor == df
                            and post_obs.active_room == dr_id
                            and post_room.tiles[drow][dcol] == aip.TILE_PILLAR_BODY
                        ):
                            mechanics.add("crumble_defer_autotarget")
                        pending_deferred_crumble = None
                elif post_obs.floor != pre_obs.floor or post_obs.active_room != pre_obs.active_room:
                    pending_deferred_crumble = None

        if quests_cleared >= 2:
            mechanics.add("multi_quest_sram_persistence")

        asm_sram = tuple(b & 0x0F for b in sess.asm.read_sram(512))
        c_sram = tuple(b & 0x0F for b in sess.c.read_sram(512))
        sram_parity_ok = (asm_sram == c_sram)
        sram_unlocked = [c_sram[2 + i] for i in range(4)]

        outcome = ReplayOutcome(
            fixture_id=fid,
            ok=sram_parity_ok,
            parity_ok=sram_parity_ok,
            checkpoint_ok=True,
            identity_ok=id_ok,
            identity_status=id_status,
            step_count=sess.step_count,
            final_scene=last_out.scene,
            final_phase=last_out.phase,
            final_rng_state=f"0x{last_out.rng_state:04X}",
            total_rng_calls=total_rng_calls,
            quests_cleared=quests_cleared,
            game_overs=game_overs,
            max_floor_reached=max_floor_reached,
            sram_unlocked_levels=sram_unlocked,
            sram_parity_ok=sram_parity_ok,
            mechanics_exercised=sorted(mechanics),
            visual_tier_counts=dict(sess.visual_tier_counts),
            wall_time_s=round(time.perf_counter() - t0, 2),
            identity_mismatches=id_mismatches,
        )

        if not sram_parity_ok:
            outcome.failure_kind = "FINAL_SRAM_MISMATCH"
            outcome.failure_detail = (
                f"Final 512B low-nibble SRAM diverged: ASM unlocked={[asm_sram[2+i] for i in range(4)]} "
                f"vs C unlocked={sram_unlocked}"
            )
            return outcome

        if check_expected and isinstance(fixture.get("expected"), dict):
            cp_mm = compare_expected_checkpoints(fixture["expected"], outcome.expected_dict())
            outcome.checkpoint_mismatches = cp_mm
            outcome.checkpoint_ok = (len(cp_mm) == 0)
            if not outcome.checkpoint_ok:
                outcome.ok = False
                outcome.failure_kind = "CHECKPOINT_MISMATCH"
                outcome.failure_detail = f"Deterministic checkpoint mismatch in keys={sorted(cp_mm.keys())}: {cp_mm}"

        return outcome


def load_manifest_and_fixtures(
    fixtures_dir: Path = FIXTURES_DIR,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    manifest_path = fixtures_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    fixtures: list[dict[str, Any]] = []
    for entry in manifest.get("fixtures") or []:
        fpath = fixtures_dir / entry["file"]
        fixtures.append(json.loads(fpath.read_text(encoding="utf-8")))
    return manifest, fixtures


# ---------------------------------------------------------------------------
# Mandatory Verification Scenarios (CR1 - CR4) + Extended / Sweep Modes
# ---------------------------------------------------------------------------

def run_cr1_manifest_schema_hygiene(
    rec: th.CheckRecorder,
    *,
    strict_identity: bool,
    current_identities: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    print("\n=== CR1: Manifest, Schema v1, Hygiene, Summary Totals & ROM Identity Audit ===")
    manifest: dict[str, Any] = {}
    fixtures: list[dict[str, Any]] = []

    with rec.scenario("cr1_manifest_schema_hygiene", mandatory=True, min_assertions=12):
        rec.exact("fixtures/replays/manifest.json exists", MANIFEST_PATH.is_file(), True)

        # Hygiene check: zero non-JSON / binary / screenshot / savestate files under fixtures/replays/
        all_files = sorted(p for p in FIXTURES_DIR.rglob("*") if p.is_file())
        subdirs = sorted(p for p in FIXTURES_DIR.rglob("*") if p.is_dir())
        non_json = [str(p.relative_to(FIXTURES_DIR)) for p in all_files if p.suffix.lower() != ".json"]
        forbidden = [str(p.relative_to(FIXTURES_DIR)) for p in all_files if p.suffix.lower() in FORBIDDEN_SUFFIXES]
        total_bytes = sum(p.stat().st_size for p in all_files)
        oversized = [
            f"{p.name} ({p.stat().st_size}B)"
            for p in all_files
            if p.name != "manifest.json" and p.stat().st_size > MAX_FIXTURE_FILE_BYTES
        ]

        rec.exact(
            "fixtures/replays/ contains ONLY compact .json files (zero binaries/screenshots/subdirs)",
            (len(non_json), len(forbidden), len(subdirs)),
            (0, 0, 0),
            f"non_json={non_json}, forbidden={forbidden}, subdirs={[str(d) for d in subdirs]}",
        )
        rec.invariant(
            f"fixtures/replays/ stays compact (<= {MAX_TOTAL_FIXTURES_BYTES // 1024} KB total, <= {MAX_FIXTURE_FILE_BYTES // 1024} KB/file)",
            total_bytes <= MAX_TOTAL_FIXTURES_BYTES and len(oversized) == 0,
            f"total_bytes={total_bytes}, oversized={oversized}",
        )

        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        entries = manifest.get("fixtures") or []
        rec.exact(
            "manifest.json has schema_version=1 and non-empty fixtures list",
            (manifest.get("schema_version"), isinstance(entries, list) and len(entries) >= 21),
            (SCHEMA_VERSION, True),
        )

        manifest_files = {e["file"] for e in entries if isinstance(e, dict) and "file" in e}
        disk_fixture_files = {p.name for p in FIXTURES_DIR.glob("*.json") if p.name != "manifest.json"}
        rec.exact(
            "manifest.json file list matches fixtures/replays/*.json 1-to-1",
            manifest_files,
            disk_fixture_files,
        )

        schema_errors: list[str] = []
        id_exact_count = 0
        id_drift_list: list[str] = []
        seen_ids: set[str] = set()

        for entry in entries:
            fpath = FIXTURES_DIR / entry["file"]
            data = json.loads(fpath.read_text(encoding="utf-8"))
            fid = str(data.get("fixture_id", ""))
            if fid in seen_ids:
                schema_errors.append(f"duplicate fixture_id {fid!r}")
            seen_ids.add(fid)

            errs = validate_fixture_schema(data, expected_id=fpath.stem)
            if (
                entry.get("fixture_id") != fid
                or entry.get("tier") != data.get("tier")
                or entry.get("category") != data.get("category")
                or entry.get("step_count") != data["expected"]["step_count"]
            ):
                errs.append(f"manifest metadata disagrees with {fpath.name}")
            if errs:
                schema_errors.append(f"{fpath.name}: {'; '.join(errs)}")

            id_ok, _, id_mm = check_fixture_rom_identities(data, current_identities)
            if id_ok:
                id_exact_count += 1
            else:
                id_drift_list.append(f"{fid}({','.join(sorted(id_mm.keys()))})")

            fixtures.append(data)

        rec.exact(
            f"all {len(fixtures)} curated fixtures pass strict schema v1 validation",
            len(schema_errors),
            0,
            "; ".join(schema_errors[:5]),
        )

        # Validate manifest.json summary totals against actual fixtures on disk
        gate_fx = [f for f in fixtures if f["tier"] == "gate"]
        ext_fx = [f for f in fixtures if f["tier"] == "extended"]
        bug_fx = [f for f in fixtures if f["category"] == "bug_regression"]
        expected_summary = {
            "total_fixtures": len(fixtures),
            "gate_fixtures": len(gate_fx),
            "extended_fixtures": len(ext_fx),
            "bug_regression_fixtures": len(bug_fx),
            "total_gate_steps": sum(f["expected"]["step_count"] for f in gate_fx),
            "total_extended_steps": sum(f["expected"]["step_count"] for f in ext_fx),
            "total_all_steps": sum(f["expected"]["step_count"] for f in fixtures),
        }
        rec.exact(
            "manifest.json summary totals match actual fixture files exactly",
            manifest.get("summary"),
            expected_summary,
        )

        # Coverage audit of mandatory gate & extended tiers
        gate_quests = {q["quest"] for f in gate_fx for q in (f.get("quest_sequence") or [])}
        gate_cats = {f["category"] for f in gate_fx}
        gate_bug_ids = {f["fixture_id"] for f in gate_fx if f["category"] == "bug_regression"}
        has_dark_gate = any("dark_floor_fog" in (f["expected"].get("mechanics_exercised") or []) for f in gate_fx)
        has_chain_gate = any(
            f["category"] == "persistence_chain" and f["expected"]["quests_cleared"] >= 5
            for f in gate_fx
        )

        rec.exact("gate tier covers all 4 quests (Q1-Q4)", gate_quests, {1, 2, 3, 4})
        rec.exact(
            "gate tier covers playthrough, dark-floor, game-over, and 5-quest persistence chain",
            (
                {"long_playthrough", "persistence_chain", "outcome_game_over", "bug_regression"}.issubset(gate_cats),
                has_dark_gate,
                has_chain_gate,
                len(gate_fx) >= 13,
            ),
            (True, True, True, True),
            f"gate_count={len(gate_fx)}",
        )
        rec.exact(
            "gate tier includes all 6 confirmed bug-regression fixtures (bug_01..bug_06)",
            set(BUG_REQUIRED_MECHANICS.keys()).issubset(gate_bug_ids),
            True,
            f"present={sorted(gate_bug_ids)}",
        )
        rec.invariant(
            "extended tier provides >= 8 diverse L1/L2/L3/alt-seed stress playthroughs",
            len(ext_fx) >= 8,
            f"extended_count={len(ext_fx)}",
        )

        # ROM/build identity transparency (always check layout_version + layout_struct_size;
        # enforce exact SHA-256 match under --strict-identity)
        print(
            f"  ROM identity audit: current asm_det={current_identities['asm_det_sha256'][:12]} "
            f"c_det={current_identities['c_det_sha256'][:12]} "
            f"layout=v{current_identities['layout_version']}/{current_identities['layout_struct_size']}B "
            f"| exact_match={id_exact_count}/{len(fixtures)} | strict={strict_identity}"
        )
        if strict_identity:
            rec.exact(
                "--strict-identity: every fixture matches current on-disk ROM/symbol/layout identity exactly",
                len(id_drift_list),
                0,
                f"drifted={id_drift_list[:5]}",
            )
        else:
            rec.exact(
                "all fixtures declare compatible layout_version & layout_struct_size matching current C build",
                all(
                    f["provenance"]["rom_identities"]["layout_version"] == current_identities["layout_version"]
                    and f["provenance"]["rom_identities"]["layout_struct_size"] == current_identities["layout_struct_size"]
                    for f in fixtures
                ),
                True,
            )

        print(
            f"  Library summary: total={len(fixtures)} fixtures (gate={len(gate_fx)}, extended={len(ext_fx)}), "
            f"steps=(gate={expected_summary['total_gate_steps']}, ext={expected_summary['total_extended_steps']}), "
            f"size={total_bytes / 1024.0:.1f} KB"
        )

    return manifest, fixtures


def run_cr2_gate_playthroughs(
    rec: th.CheckRecorder,
    fixtures: Sequence[dict[str, Any]],
    *,
    strict_identity: bool,
    current_identities: dict[str, Any],
) -> dict[str, ReplayOutcome]:
    print("\n=== CR2: Curated Gate Playthroughs, Dark Floor, Game Over & 5-Quest Persistence Chain ===")
    gate_play = [
        f for f in fixtures
        if f["tier"] == "gate" and f["category"] in ("long_playthrough", "persistence_chain", "outcome_game_over")
    ]
    outcomes: dict[str, ReplayOutcome] = {}

    with rec.scenario("cr2_gate_playthroughs_and_chain", mandatory=True, min_assertions=len(gate_play) * 2):
        for fx in gate_play:
            fid = fx["fixture_id"]
            res = replay_fixture_live(
                fx,
                strict_identity=strict_identity,
                current_identities=current_identities,
                check_expected=True,
                session_label_prefix="cr2_",
            )
            outcomes[fid] = res
            print(
                f"  [{fid:30s}] steps={res.step_count:3d} scene={res.final_scene:9s} "
                f"rng={res.final_rng_state} calls={res.total_rng_calls:3d} "
                f"cleared={res.quests_cleared} over={res.game_overs} "
                f"sram={res.sram_unlocked_levels} time={res.wall_time_s:5.2f}s "
                f"parity={res.parity_ok} cp={res.checkpoint_ok}"
            )
            rec.equiv(
                f"{fid}: 0 dual-parity discrepancies (state+RNG+visual+512B SRAM)",
                res.parity_ok,
                True,
                f"{res.failure_kind}: {res.failure_detail} bundle={res.bundle_dir}",
            )
            rec.exact(
                f"{fid}: exact deterministic checkpoints match (scene/phase/RNG/calls/outcomes/SRAM/mechanics)",
                res.checkpoint_ok,
                True,
                f"mismatches={res.checkpoint_mismatches}",
            )

    return outcomes


def run_cr3_bug_regressions(
    rec: th.CheckRecorder,
    fixtures: Sequence[dict[str, Any]],
    *,
    strict_identity: bool,
    current_identities: dict[str, Any],
) -> dict[str, ReplayOutcome]:
    print("\n=== CR3: All 6 Confirmed Bug-Regression Fixtures (Item 4 Bugs #1-#5 + Item 5 Bug #6) ===")
    bug_fx = [f for f in fixtures if f["tier"] == "gate" and f["category"] == "bug_regression"]
    outcomes: dict[str, ReplayOutcome] = {}

    with rec.scenario("cr3_minimized_bug_regressions", mandatory=True, min_assertions=len(bug_fx) * 3 + len(BUG_MINIMIZED_PREFIX_IDS)):
        for fx in bug_fx:
            fid = fx["fixture_id"]
            res = replay_fixture_live(
                fx,
                strict_identity=strict_identity,
                current_identities=current_identities,
                check_expected=True,
                session_label_prefix="cr3_",
            )
            outcomes[fid] = res
            req_mech = BUG_REQUIRED_MECHANICS.get(fid)
            mech_fired = bool(req_mech is not None and req_mech in res.mechanics_exercised)
            orig_steps = int((fx.get("provenance") or {}).get("minimized_from_steps", res.step_count))
            print(
                f"  [{fid:32s}] steps={res.step_count:3d}/{orig_steps:3d} scene={res.final_scene:9s} "
                f"phase={res.final_phase:7s} rng={res.final_rng_state} calls={res.total_rng_calls:2d} "
                f"trigger({req_mech or 'UNMAPPED'})={mech_fired} time={res.wall_time_s:4.2f}s"
            )
            rec.equiv(
                f"{fid}: 0 dual-parity discrepancies across bug regression trace",
                res.parity_ok,
                True,
                f"{res.failure_kind}: {res.failure_detail} bundle={res.bundle_dir}",
            )
            rec.exact(
                f"{fid}: exact deterministic checkpoints match",
                res.checkpoint_ok,
                True,
                f"mismatches={res.checkpoint_mismatches}",
            )
            rec.exact(
                f"{fid}: mapped bug trigger '{req_mech or 'UNMAPPED'}' explicitly confirmed live",
                (req_mech is not None, mech_fired),
                (True, True),
                f"observed={res.mechanics_exercised}",
            )
            if fid in BUG_MINIMIZED_PREFIX_IDS:
                rec.invariant(
                    f"{fid}: genuinely prefix-minimized below parent trace ({res.step_count} < {orig_steps})",
                    res.step_count < orig_steps,
                    f"step_count={res.step_count}, minimized_from_steps={orig_steps}",
                )

    return outcomes


def run_cr4_stability_and_negative_controls(
    rec: th.CheckRecorder,
    fixtures: Sequence[dict[str, Any]],
    prior_outcomes: dict[str, ReplayOutcome],
    *,
    current_identities: dict[str, Any],
) -> None:
    print("\n=== CR4: Replay Stability (Repeatability) & Live Negative Controls ===")
    by_id = {f["fixture_id"]: f for f in fixtures}
    base_fx = by_id["bug_02_aim_cursor_hud_dirty"]
    base_act_fx = by_id["bug_01_exit_door_poison"]

    with rec.scenario("cr4_stability_and_negative_controls", mandatory=True, min_assertions=5):
        # 1. Repeatability: replay curated fixture a second time and verify bit-for-bit identical checkpoints
        first_res = prior_outcomes.get(base_fx["fixture_id"])
        if first_res is None:
            first_res = replay_fixture_live(
                base_fx, current_identities=current_identities, session_label_prefix="cr4_rep1_"
            )
        second_res = replay_fixture_live(
            base_fx, current_identities=current_identities, session_label_prefix="cr4_rep2_"
        )
        sig1 = (
            first_res.final_scene,
            first_res.final_phase,
            first_res.final_rng_state,
            first_res.total_rng_calls,
            first_res.sram_unlocked_levels,
            first_res.mechanics_exercised,
        )
        sig2 = (
            second_res.final_scene,
            second_res.final_phase,
            second_res.final_rng_state,
            second_res.total_rng_calls,
            second_res.sram_unlocked_levels,
            second_res.mechanics_exercised,
        )
        print(f"  [Repeatability] {base_fx['fixture_id']}: run1={sig1[:4]} == run2={sig2[:4]} ({second_res.wall_time_s:.2f}s)")
        rec.exact(
            "Repeatability: replaying curated fixture twice yields identical RNG/calls/scene/phase/SRAM",
            (second_res.ok, sig2),
            (True, sig1),
        )

        # 2. Wrong-action / tampered-trace negative control: flip 1 action -> live replay MUST FAIL
        tampered_act = copy.deepcopy(base_act_fx)
        orig_a = tampered_act["actions"][8]
        tampered_act["actions"][8] = "left" if orig_a != "left" else "right"
        res_act = replay_fixture_live(
            tampered_act,
            current_identities=current_identities,
            check_expected=True,
            session_label_prefix="cr4_nc_action_",
        )
        print(
            f"  [NC Wrong-Action] flipped step 9 {orig_a!r}->{tampered_act['actions'][8]!r}: "
            f"ok={res_act.ok}, kind={res_act.failure_kind}, mismatches={sorted(res_act.checkpoint_mismatches.keys())} "
            f"({res_act.wall_time_s:.2f}s)"
        )
        rec.exact(
            "Negative Control (wrong action): altering 1 action causes live checkpoint verification to FAIL",
            (res_act.ok, res_act.checkpoint_ok, res_act.failure_kind, len(res_act.checkpoint_mismatches) > 0),
            (False, False, "CHECKPOINT_MISMATCH", True),
            f"detail={res_act.failure_detail}",
        )

        # 3. Tampered-seed negative control: seed + 1 -> live replay MUST FAIL
        tampered_seed = copy.deepcopy(base_fx)
        bad_seed = (extract_seed_int(base_fx) + 1) & 0xFFFF
        tampered_seed["seed"] = {"hex": f"0x{bad_seed:04X}", "int": bad_seed}
        res_seed = replay_fixture_live(
            tampered_seed,
            current_identities=current_identities,
            check_expected=True,
            session_label_prefix="cr4_nc_seed_",
        )
        print(
            f"  [NC Tampered-Seed] seed {base_fx['seed']['hex']}->0x{bad_seed:04X}: "
            f"ok={res_seed.ok}, kind={res_seed.failure_kind}, mismatches={sorted(res_seed.checkpoint_mismatches.keys())} "
            f"({res_seed.wall_time_s:.2f}s)"
        )
        rec.exact(
            "Negative Control (tampered seed +1): causes live checkpoint verification to FAIL",
            (res_seed.ok, res_seed.checkpoint_ok, res_seed.failure_kind, "final_rng_state" in res_seed.checkpoint_mismatches),
            (False, False, "CHECKPOINT_MISMATCH", True),
            f"mismatches={res_seed.checkpoint_mismatches}",
        )

        # 4. Tampered-expected-RNG negative control: corrupt expected.final_rng_state -> LIVE replay MUST FAIL
        tampered_exp = copy.deepcopy(base_fx)
        orig_rng = int(tampered_exp["expected"]["final_rng_state"], 16)
        tampered_exp["expected"]["final_rng_state"] = f"0x{(orig_rng ^ 0x0001):04X}"
        res_exp = replay_fixture_live(
            tampered_exp,
            current_identities=current_identities,
            check_expected=True,
            session_label_prefix="cr4_nc_exp_rng_",
        )
        print(
            f"  [NC Tampered-Expected-RNG] expected {base_fx['expected']['final_rng_state']}->"
            f"{tampered_exp['expected']['final_rng_state']}: ok={res_exp.ok}, kind={res_exp.failure_kind}, "
            f"mismatches={sorted(res_exp.checkpoint_mismatches.keys())} ({res_exp.wall_time_s:.2f}s)"
        )
        rec.exact(
            "Negative Control (tampered expected.final_rng_state): live replay verifier rejects mismatch",
            (res_exp.ok, res_exp.checkpoint_ok, res_exp.failure_kind, "final_rng_state" in res_exp.checkpoint_mismatches),
            (False, False, "CHECKPOINT_MISMATCH", True),
            f"mismatches={res_exp.checkpoint_mismatches}",
        )

        # 5. Strict-identity negative control: mismatched asm_det_sha256 under --strict-identity fails closed
        tampered_id = copy.deepcopy(base_fx)
        tampered_id["provenance"]["rom_identities"]["asm_det_sha256"] = "0" * 64
        res_id = replay_fixture_live(
            tampered_id,
            strict_identity=True,
            current_identities=current_identities,
            check_expected=True,
            session_label_prefix="cr4_nc_strict_id_",
        )
        print(
            f"  [NC Strict-Identity] bad asm_det_sha256 -> ok={res_id.ok}, "
            f"kind={res_id.failure_kind}, status={res_id.identity_status}"
        )
        rec.exact(
            "Negative Control (--strict-identity): mismatched asm_det_sha256 fails closed",
            (res_id.ok, res_id.identity_ok, res_id.failure_kind),
            (False, False, "IDENTITY_MISMATCH"),
            f"detail={res_id.failure_detail}",
        )


def run_cr5_extended_fixtures(
    rec: th.CheckRecorder,
    fixtures: Sequence[dict[str, Any]],
    *,
    strict_identity: bool,
    current_identities: dict[str, Any],
) -> None:
    print("\n=== CR5 (--extended): Extended Curated L1/L2/L3 & Alternate-Seed Stress Fixtures ===")
    ext_fx = [f for f in fixtures if f["tier"] == "extended"]
    with rec.scenario("cr5_extended_playthroughs", mandatory=True, min_assertions=len(ext_fx) * 2):
        for fx in ext_fx:
            fid = fx["fixture_id"]
            res = replay_fixture_live(
                fx,
                strict_identity=strict_identity,
                current_identities=current_identities,
                check_expected=True,
                session_label_prefix="cr5_",
            )
            print(
                f"  [{fid:30s}] steps={res.step_count:3d} scene={res.final_scene:9s} "
                f"rng={res.final_rng_state} calls={res.total_rng_calls:3d} "
                f"floors<={res.max_floor_reached} sram={res.sram_unlocked_levels} "
                f"time={res.wall_time_s:5.2f}s parity={res.parity_ok} cp={res.checkpoint_ok}"
            )
            rec.equiv(
                f"{fid}: 0 dual-parity discrepancies (state+RNG+visual+512B SRAM)",
                res.parity_ok,
                True,
                f"{res.failure_kind}: {res.failure_detail} bundle={res.bundle_dir}",
            )
            rec.exact(
                f"{fid}: exact deterministic checkpoints match",
                res.checkpoint_ok,
                True,
                f"mismatches={res.checkpoint_mismatches}",
            )


def run_cr6_live_sweep(
    rec: th.CheckRecorder,
    *,
    sweep_count: int,
    base_seed: int,
) -> None:
    print(f"\n=== CR6 (--sweep {sweep_count}): Live AI Dual-Parity Seed Sweep (base_seed=0x{base_seed:04X}) ===")
    with rec.scenario("cr6_live_ai_seed_sweep", mandatory=True, min_assertions=sweep_count):
        for idx in range(sweep_count):
            quest = (idx % 4) + 1
            seed = (base_seed + idx) & 0xFFFF
            m = rap.run_single_ai_parity(
                quest_type=quest,
                quest_level=1,
                seed=seed,
                max_steps=260,
                visual_mode="fast",
                label_prefix="sweep_",
            )
            print(
                f"  [sweep {idx + 1}/{sweep_count}] Q{quest} L1 seed=0x{seed:04X}: "
                f"parity_ok={m.parity_ok} outcome={m.outcome} steps={m.steps} "
                f"rng_calls={m.rng_calls_compared} time={m.wall_time_s:.2f}s"
            )
            rec.equiv(
                f"live sweep #{idx + 1} (Q{quest} L1 seed=0x{seed:04X}): 0 dual-parity discrepancies",
                m.parity_ok,
                True,
                f"{m.failure_kind}: {m.failure_detail} bundle={m.bundle_dir}",
            )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify curated deterministic replay fixtures under PairedParitySession."
    )
    parser.add_argument(
        "--extended",
        action="store_true",
        help="Replay ALL 'gate' + 'extended' curated fixtures (outside default gate budget)",
    )
    parser.add_argument(
        "--sweep",
        type=int,
        default=0,
        help="Run N additional live AI dual-parity seeds via run_ai_parity on top of curated library",
    )
    parser.add_argument(
        "--seed",
        default="0x2025",
        help="Base uint16 seed for --sweep N (default: 0x2025)",
    )
    parser.add_argument(
        "--strict-identity",
        action="store_true",
        help="Fail closed if on-disk ROM/symbol SHA-256 differs from fixture provenance",
    )
    parser.add_argument(
        "--fixture",
        default="",
        help="Replay only a single fixture_id (diagnostic mode)",
    )
    args = parser.parse_args(argv)

    t0 = time.perf_counter()
    current_identities = compute_current_rom_identities()

    if args.fixture:
        _, fixtures = load_manifest_and_fixtures()
        matches = [f for f in fixtures if f["fixture_id"] == args.fixture]
        if not matches:
            print(f"ERROR: fixture_id {args.fixture!r} not found in {MANIFEST_PATH}")
            return 1
        res = replay_fixture_live(
            matches[0],
            strict_identity=args.strict_identity,
            current_identities=current_identities,
            check_expected=True,
        )
        print(json.dumps(res.__dict__, indent=2))
        return 0 if res.ok else 1

    rec = th.CheckRecorder(SUITE_NAME)
    _, fixtures = run_cr1_manifest_schema_hygiene(
        rec,
        strict_identity=args.strict_identity,
        current_identities=current_identities,
    )
    cr2_out = run_cr2_gate_playthroughs(
        rec,
        fixtures,
        strict_identity=args.strict_identity,
        current_identities=current_identities,
    )
    cr3_out = run_cr3_bug_regressions(
        rec,
        fixtures,
        strict_identity=args.strict_identity,
        current_identities=current_identities,
    )
    all_prior = {**cr2_out, **cr3_out}
    run_cr4_stability_and_negative_controls(
        rec,
        fixtures,
        all_prior,
        current_identities=current_identities,
    )

    if args.extended:
        run_cr5_extended_fixtures(
            rec,
            fixtures,
            strict_identity=args.strict_identity,
            current_identities=current_identities,
        )

    if args.sweep > 0:
        run_cr6_live_sweep(rec, sweep_count=args.sweep, base_seed=int(args.seed, 0))

    elapsed = time.perf_counter() - t0
    print(f"\n[curated_replays] total wall time: {elapsed:.2f}s")
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
