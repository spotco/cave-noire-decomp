#!/usr/bin/env python3
"""Deterministic Curation & Minimization Tool for Cave Noire Replay Fixtures (Item 5).

Converts and optionally minimizes recorded traces from `scratch/ai_corpus/` (or
any `ai_dual_parity_trace` JSON) into compact, self-contained schema-v1 replay
fixtures under `fixtures/replays/`, verifying every curated fixture live through
`PairedParitySession` (`ASM_DET == GB_C_DET`) to populate exact deterministic
`expected` checkpoints and `provenance.rom_identities`, and regenerating
`fixtures/replays/manifest.json`.

Also supports self-contained `--refresh-fixtures` to re-verify all committed
`fixtures/replays/*.json` live against the current deterministic builds and
refresh `provenance.rom_identities`, `expected`, and `manifest.json` without
requiring `scratch/ai_corpus/` on disk!

Usage:
    # Curate the entire default 21-fixture library (13 gate + 8 extended) from scratch/ai_corpus/:
    python tools/curate_replays.py --curate-default

    # Self-contained refresh of all committed fixtures/replays/*.json (no scratch/ai_corpus/ needed):
    python tools/curate_replays.py --refresh-fixtures

    # Curate/minimize a single trace into fixtures/replays/<id>.json and refresh manifest.json:
    python tools/curate_replays.py \
        --trace scratch/ai_corpus/q3_orb_l1_s0105.json \
        --id bug_06_warning_sprite_explore \
        --tier gate \
        --category bug_regression \
        --max-steps 64 \
        --bug-id bug_06_warning_sprite_explore \
        --description "Item 5 Bug #6: Minimized Q3 L1 0x0105 prefix (64/75 steps) through step 61-63 warning OAM suppression in TARGET_ADJ"
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from typing import Any, Sequence

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))

import paired_session as ps  # noqa: E402
import test_harness as th  # noqa: E402
import verify_curated_replays as vcr  # noqa: E402


@dataclass(frozen=True)
class CuratedSpec:
    fixture_id: str
    source_trace: str  # Repo-relative POSIX path
    tier: str          # "gate" | "extended"
    category: str      # "long_playthrough" | "persistence_chain" | "outcome_game_over" | "bug_regression"
    description: str
    max_steps: int | None = None
    bug_id: str | None = None


DEFAULT_CURATION_SPECS: tuple[CuratedSpec, ...] = (
    # --- Mandatory "gate" Representative Playthroughs, Dark Floor, Game Over & Persistence Chain ---
    CuratedSpec(
        fixture_id="play_q1_monster_l2_s1991",
        source_trace="scratch/ai_corpus/q1_monster_l2_s1991.json",
        tier="gate",
        category="long_playthrough",
        description="Representative Q1 Monster L2 clear (seed 0x1991, 3 floors, 6 rooms, chests/warps/spells/combat, unlocked L2 SRAM)",
    ),
    CuratedSpec(
        fixture_id="play_q2_gold_l1_s1991",
        source_trace="scratch/ai_corpus/q2_gold_l1_s1991.json",
        tier="gate",
        category="long_playthrough",
        description="Representative Q2 Gold L1 clear (seed 0x1991, 3 floors, chests/gold/warps/spells/combat, blank SRAM)",
    ),
    CuratedSpec(
        fixture_id="play_q3_orb_l1_s0105",
        source_trace="scratch/ai_corpus/q3_orb_l1_s0105.json",
        tier="gate",
        category="long_playthrough",
        description="Representative Q3 Orb L1 clear (seed 0x0105, 3 floors, multi-floor Orbs/chests/warps/Exit Door, blank SRAM)",
    ),
    CuratedSpec(
        fixture_id="play_q4_fairy_l1_s0105",
        source_trace="scratch/ai_corpus/q4_fairy_l1_s0105.json",
        tier="gate",
        category="long_playthrough",
        description="Representative Q4 Fairy L1 clear (seed 0x0105, 3 floors, Key + Fairy Cage rescue + warps, blank SRAM)",
    ),
    CuratedSpec(
        fixture_id="play_q4_fairy_l2_dark_s1991",
        source_trace="scratch/ai_corpus/q4_fairy_l2_s1991.json",
        tier="gate",
        category="long_playthrough",
        description="Representative L2 dark-floor clear (Q4 L2 seed 0x1991, 4 floors, dark-floor fog/3x3 reveals, 7 items, 2 Fairy rescues)",
    ),
    CuratedSpec(
        fixture_id="gameover_q2_gold_l3_s1991",
        source_trace="scratch/ai_corpus/q2_gold_l3_s1991.json",
        tier="gate",
        category="outcome_game_over",
        description="Representative natural combat Game Over (Q2 L3 seed 0x1991, 2 floors, 5 items used, lethal combat + Game Over visual/SRAM)",
    ),
    CuratedSpec(
        fixture_id="chain_5quest_persist_s1991",
        source_trace="scratch/ai_corpus/chain_1l1_1l2_2l1_3l1_4l1_s1991.json",
        tier="gate",
        category="persistence_chain",
        description="Uninterrupted zero-reseed 5-quest persistence chain (1:1->1:2->2:1->3:1->4:1, 362 steps, 5/5 CLEARED, SRAM unlocks [3,2,2,2])",
    ),
    # --- Mandatory "gate" Bug-Regression Fixtures (Item 4 Bugs #1-#5 + Item 5 Bug #6) ---
    CuratedSpec(
        fixture_id="bug_01_exit_door_poison",
        source_trace="scratch/ai_corpus/q1_monster_l1_s1991.json",
        tier="gate",
        category="bug_regression",
        description="Item 4 Bug #1 (terminal step 56/56): Q1 L1 0x1991 Exit Door ($11) ticks poison (1->0) before Quest Clear dispatch ($0B46->$0BD4)",
        max_steps=56,
        bug_id="bug_01_exit_door_poison",
    ),
    CuratedSpec(
        fixture_id="bug_02_aim_cursor_hud_dirty",
        source_trace="scratch/ai_corpus/q4_fairy_l1_s1991.json",
        tier="gate",
        category="bug_regression",
        description="Item 4 Bug #2 (minimized 49/88 steps): Q4 L1 0x1991 step 48 ITEM_FIRE AIM_CURSOR confirm redraws VRAM $9A0A (0xAC->0x8E) + step 49 check",
        max_steps=49,
        bug_id="bug_02_aim_cursor_hud_dirty",
    ),
    CuratedSpec(
        fixture_id="bug_03_fairy_down_facing",
        source_trace="scratch/ai_corpus/q4_fairy_l1_s0421.json",
        tier="gate",
        category="bug_regression",
        description="Item 4 Bug #3 (minimized 67/69 steps): Q4 L1 0x0421 step 66 Fairy rescue from above (FACING_DOWN->FACING_RIGHT) + step 67 check",
        max_steps=67,
        bug_id="bug_03_fairy_down_facing",
    ),
    CuratedSpec(
        fixture_id="bug_04_lethal_monster_loop",
        source_trace="scratch/ai_corpus/q2_gold_l2_s1991.json",
        tier="gate",
        category="bug_regression",
        description="Item 4 Bug #4 (terminal step 154/154): Q2 L2 0x1991 Cloak expiry + lethal monster turn completing higher-index slots [1,3,4] before Game Over",
        max_steps=154,
        bug_id="bug_04_lethal_monster_loop",
    ),
    CuratedSpec(
        fixture_id="bug_05_autotarget_crumble_defer",
        source_trace="scratch/ai_corpus/q1_monster_l3_s1991.json",
        tier="gate",
        category="bug_regression",
        description="Item 4 Bug #5 (minimized 83/112 steps): Q1 L3 0x1991 step 82 auto-target TARGET_ADJ defers $0F crumble + step 83 collapse ($0F->$1E)",
        max_steps=83,
        bug_id="bug_05_autotarget_crumble_defer",
    ),
    CuratedSpec(
        fixture_id="bug_06_warning_sprite_explore",
        source_trace="scratch/ai_corpus/q3_orb_l1_s0105.json",
        tier="gate",
        category="bug_regression",
        description="Item 5 Bug #6 (minimized 64/75 steps): Q3 L1 0x0105 steps 61-64 overhead warning OAM ($5A) shown only in EXPLORE, suppressed in TARGET_ADJ & cleared on re-face",
        max_steps=64,
        bug_id="bug_06_warning_sprite_explore",
    ),
    # --- Extended "extended" Tier Stress Playthroughs (8 diverse L1/L2/L3 & alt-seed runs) ---
    CuratedSpec(
        fixture_id="ext_q1_monster_l1_s0421",
        source_trace="scratch/ai_corpus/q1_monster_l1_s0421.json",
        tier="extended",
        category="long_playthrough",
        description="Extended Q1 Monster L1 clear on alternate seed 0x0421 (113 steps, 2 floors, blank SRAM)",
    ),
    CuratedSpec(
        fixture_id="ext_q1_monster_l2_s0105",
        source_trace="scratch/ai_corpus/q1_monster_l2_s0105.json",
        tier="extended",
        category="long_playthrough",
        description="Extended Q1 Monster L2 clear on alternate seed 0x0105 (87 steps, 2 floors, 3 items, unlocked L2 SRAM)",
    ),
    CuratedSpec(
        fixture_id="ext_q2_gold_l1_s0421",
        source_trace="scratch/ai_corpus/q2_gold_l1_s0421.json",
        tier="extended",
        category="long_playthrough",
        description="Extended Q2 Gold L1 clear on alternate seed 0x0421 (104 steps, 3 floors, 4 items, buffs/chests)",
    ),
    CuratedSpec(
        fixture_id="ext_q2_gold_l2_s0105",
        source_trace="scratch/ai_corpus/q2_gold_l2_s0105.json",
        tier="extended",
        category="long_playthrough",
        description="Extended Q2 Gold L2 clear on alternate seed 0x0105 (128 steps, 3 floors, 7 rooms, unlocked L2 SRAM)",
    ),
    CuratedSpec(
        fixture_id="ext_q3_orb_l2_s0105",
        source_trace="scratch/ai_corpus/q3_orb_l2_s0105.json",
        tier="extended",
        category="long_playthrough",
        description="Extended Q3 Orb L2 dark-floor clear on seed 0x0105 (134 steps, 4 floors, dark-floor fog)",
    ),
    CuratedSpec(
        fixture_id="ext_q3_orb_l3_s1991",
        source_trace="scratch/ai_corpus/q3_orb_l3_s1991.json",
        tier="extended",
        category="long_playthrough",
        description="Extended Q3 Orb L3 deep 5-floor dark-floor clear on seed 0x1991 (257 steps, 5 floors, 12 rooms, dark-floor fog)",
    ),
    CuratedSpec(
        fixture_id="ext_q4_fairy_l2_s0105",
        source_trace="scratch/ai_corpus/q4_fairy_l2_s0105.json",
        tier="extended",
        category="long_playthrough",
        description="Extended Q4 Fairy L2 dark-floor clear on seed 0x0105 (150 steps, 4 floors, dark-floor fog, 2 Fairy rescues)",
    ),
    CuratedSpec(
        fixture_id="ext_q4_fairy_l3_s1991",
        source_trace="scratch/ai_corpus/q4_fairy_l3_s1991.json",
        tier="extended",
        category="outcome_game_over",
        description="Extended Q4 Fairy L3 natural Game Over on seed 0x1991 (215 steps, 3 floors, 1 Fairy rescue before lethal combat)",
    ),
)


def _normalize_sram_hex(raw_hex: str | None) -> str:
    if not raw_hex:
        return ""
    raw = bytes.fromhex(raw_hex)
    if len(raw) != 512:
        raise ValueError(f"Expected 512-byte SRAM, got {len(raw)} bytes")
    if all(b == 0 for b in raw):
        return ""
    return raw.hex()


def _verify_and_write_fixture(
    fixture: dict[str, Any],
    *,
    fixtures_dir: Path,
    cur_ids: dict[str, Any],
    orig_steps: int,
    bug_id: str | None,
) -> dict[str, Any]:
    fid = str(fixture["fixture_id"])
    res = vcr.replay_fixture_live(
        fixture,
        strict_identity=True,
        current_identities=cur_ids,
        check_expected=False,
        session_label_prefix="curate_",
    )
    if not res.ok or not res.parity_ok:
        raise RuntimeError(
            f"Curation live verification FAILED for {fid}: "
            f"{res.failure_kind}: {res.failure_detail} (bundle={res.bundle_dir})"
        )

    if fixture.get("category") == "bug_regression":
        key = bug_id or fid
        req_mech = vcr.BUG_REQUIRED_MECHANICS.get(key)
        if req_mech is None:
            raise RuntimeError(f"Bug fixture {fid} is not registered in BUG_REQUIRED_MECHANICS")
        if req_mech not in res.mechanics_exercised:
            raise RuntimeError(
                f"Bug fixture {fid} did NOT trigger required mechanic {req_mech!r}! "
                f"Observed mechanics: {res.mechanics_exercised}"
            )

    fixture["expected"] = res.expected_dict()

    schema_errs = vcr.validate_fixture_schema(fixture, expected_id=fid)
    if schema_errs:
        raise RuntimeError(f"Generated fixture {fid} failed schema check: {schema_errs}")

    fixtures_dir.mkdir(parents=True, exist_ok=True)
    out_path = fixtures_dir / f"{fid}.json"
    out_path.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(
        f"  [CURATED] {fid:32s} tier={fixture['tier']:8s} cat={fixture['category']:17s} "
        f"steps={res.step_count:3d}/{orig_steps:3d} scene={res.final_scene:9s} "
        f"rng={res.final_rng_state} calls={res.total_rng_calls:3d} "
        f"sram={res.sram_unlocked_levels} time={res.wall_time_s:5.2f}s"
    )
    return fixture


def curate_single_trace(
    spec: CuratedSpec,
    *,
    fixtures_dir: Path = vcr.FIXTURES_DIR,
    current_identities: dict[str, Any] | None = None,
    origin_commit: str | None = None,
) -> dict[str, Any]:
    """Convert, optionally minimize, live-verify, and write one schema-v1 fixture JSON."""
    src_path = Path(spec.source_trace)
    if not src_path.is_absolute():
        src_path = REPO_ROOT / src_path
    if not src_path.is_file():
        raise FileNotFoundError(f"Source trace not found: {src_path}")

    trace = json.loads(src_path.read_text(encoding="utf-8"))
    raw_actions = list(trace.get("actions") or [])
    if not raw_actions:
        raise ValueError(f"Source trace {src_path} has no actions")

    orig_steps = len(raw_actions)
    if spec.max_steps is not None:
        if spec.max_steps <= 0 or spec.max_steps > orig_steps:
            raise ValueError(
                f"Invalid max_steps={spec.max_steps} for {spec.fixture_id} (source has {orig_steps} steps)"
            )
        actions = raw_actions[:spec.max_steps]
    else:
        actions = raw_actions

    seed_int = int(str(trace["seed"]), 0)
    sram_hex = _normalize_sram_hex(trace.get("initial_sram_hex"))
    policy = ps.ComparisonPolicy.from_dict(trace.get("comparison_policy") or {})
    quest_seq = list(trace.get("quest_sequence") or [])

    cur_ids = current_identities or vcr.compute_current_rom_identities()
    commit_sha = origin_commit or th.get_git_build_id()[0]

    try:
        rel_trace = src_path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        rel_trace = spec.source_trace.replace("\\", "/")

    provenance: dict[str, Any] = {
        "origin_commit": commit_sha,
        "rom_identities": dict(cur_ids),
        "source_trace": rel_trace,
        "minimized_from_steps": orig_steps,
    }
    if spec.bug_id:
        provenance["bug_id"] = spec.bug_id

    draft_fixture: dict[str, Any] = {
        "schema_version": vcr.SCHEMA_VERSION,
        "fixture_id": spec.fixture_id,
        "tier": spec.tier,
        "category": spec.category,
        "description": spec.description,
        "seed": {
            "hex": f"0x{seed_int:04X}",
            "int": seed_int,
        },
        "initial_sram_hex": sram_hex,
        "quest_sequence": quest_seq,
        "comparison_policy": policy.to_dict(),
        "provenance": provenance,
        "expected": {},
        "actions": actions,
    }

    return _verify_and_write_fixture(
        draft_fixture,
        fixtures_dir=fixtures_dir,
        cur_ids=cur_ids,
        orig_steps=orig_steps,
        bug_id=spec.bug_id,
    )


def refresh_existing_fixtures(
    fixtures_dir: Path = vcr.FIXTURES_DIR,
    *,
    current_identities: dict[str, Any] | None = None,
    origin_commit: str | None = None,
) -> None:
    """Self-contained live refresh of all committed `fixtures/replays/*.json` (no scratch corpus needed)."""
    cur_ids = current_identities or vcr.compute_current_rom_identities()
    commit_sha = origin_commit or th.get_git_build_id()[0]

    fixture_paths = sorted(p for p in fixtures_dir.glob("*.json") if p.name != "manifest.json")
    if not fixture_paths:
        raise RuntimeError(f"No fixtures found in {fixtures_dir}")

    print(f"Refreshing {len(fixture_paths)} committed fixtures live (commit={commit_sha[:12]})...")
    for fpath in fixture_paths:
        data = json.loads(fpath.read_text(encoding="utf-8"))
        prov = data.setdefault("provenance", {})
        prov["origin_commit"] = commit_sha
        prov["rom_identities"] = dict(cur_ids)
        orig_steps = int(prov.get("minimized_from_steps", len(data.get("actions") or [])))
        bug_id = prov.get("bug_id")
        _verify_and_write_fixture(
            data,
            fixtures_dir=fixtures_dir,
            cur_ids=cur_ids,
            orig_steps=orig_steps,
            bug_id=bug_id,
        )

    rebuild_manifest(fixtures_dir=fixtures_dir, current_identities=cur_ids, origin_commit=commit_sha)


def rebuild_manifest(
    fixtures_dir: Path = vcr.FIXTURES_DIR,
    *,
    current_identities: dict[str, Any] | None = None,
    origin_commit: str | None = None,
) -> dict[str, Any]:
    """Scan `fixtures/replays/*.json` and write a canonical sorted `manifest.json`."""
    cur_ids = current_identities or vcr.compute_current_rom_identities()
    commit_sha = origin_commit or th.get_git_build_id()[0]

    tier_order = {"gate": 0, "extended": 1}
    cat_order = {
        "long_playthrough": 0,
        "outcome_game_over": 1,
        "persistence_chain": 2,
        "bug_regression": 3,
    }

    records: list[dict[str, Any]] = []
    for fpath in sorted(fixtures_dir.glob("*.json")):
        if fpath.name == "manifest.json":
            continue
        data = json.loads(fpath.read_text(encoding="utf-8"))
        errs = vcr.validate_fixture_schema(data, expected_id=fpath.stem)
        if errs:
            raise RuntimeError(f"Invalid fixture {fpath.name} during manifest rebuild: {errs}")
        exp = data["expected"]
        records.append({
            "fixture_id": data["fixture_id"],
            "file": fpath.name,
            "tier": data["tier"],
            "category": data["category"],
            "seed": data["seed"]["hex"],
            "quest_sequence": data.get("quest_sequence") or [],
            "step_count": exp["step_count"],
            "final_scene": exp["final_scene"],
            "final_rng_state": exp["final_rng_state"],
            "total_rng_calls": exp["total_rng_calls"],
            "quests_cleared": exp["quests_cleared"],
            "game_overs": exp["game_overs"],
            "max_floor_reached": exp["max_floor_reached"],
            "description": data["description"],
        })

    records.sort(
        key=lambda r: (
            tier_order.get(r["tier"], 9),
            cat_order.get(r["category"], 9),
            r["fixture_id"],
        )
    )

    gate_cnt = sum(1 for r in records if r["tier"] == "gate")
    ext_cnt = sum(1 for r in records if r["tier"] == "extended")
    bug_cnt = sum(1 for r in records if r["category"] == "bug_regression")
    gate_steps = sum(r["step_count"] for r in records if r["tier"] == "gate")
    ext_steps = sum(r["step_count"] for r in records if r["tier"] == "extended")

    manifest = {
        "schema_version": vcr.SCHEMA_VERSION,
        "origin_commit": commit_sha,
        "rom_identities": dict(cur_ids),
        "summary": {
            "total_fixtures": len(records),
            "gate_fixtures": gate_cnt,
            "extended_fixtures": ext_cnt,
            "bug_regression_fixtures": bug_cnt,
            "total_gate_steps": gate_steps,
            "total_extended_steps": ext_steps,
            "total_all_steps": gate_steps + ext_steps,
        },
        "fixtures": records,
    }
    manifest_path = fixtures_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(
        f"\nUpdated {manifest_path}: total={len(records)} "
        f"(gate={gate_cnt}, extended={ext_cnt}, bug_regressions={bug_cnt})"
    )
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Curate and minimize deterministic replay fixtures under fixtures/replays/."
    )
    parser.add_argument(
        "--curate-default",
        action="store_true",
        help="Curate/refresh the full default 21-fixture library from scratch/ai_corpus/",
    )
    parser.add_argument(
        "--refresh-fixtures",
        action="store_true",
        help="Re-verify and refresh all committed fixtures/replays/*.json live (no scratch/ai_corpus/ required)",
    )
    parser.add_argument("--trace", default="", help="Path to source trace JSON to curate")
    parser.add_argument("--id", dest="fixture_id", default="", help="Target fixture_id")
    parser.add_argument("--tier", choices=vcr.VALID_TIERS, default="gate")
    parser.add_argument("--category", choices=vcr.VALID_CATEGORIES, default="long_playthrough")
    parser.add_argument("--description", default="", help="Human-readable fixture description")
    parser.add_argument("--max-steps", type=int, default=None, help="Optional action prefix length for minimization")
    parser.add_argument("--bug-id", default=None, help="Optional bug_id tag for bug_regression fixtures")
    parser.add_argument("--rebuild-manifest", action="store_true", help="Only rebuild fixtures/replays/manifest.json")
    args = parser.parse_args(argv)

    cur_ids = vcr.compute_current_rom_identities()
    commit_sha = th.get_git_build_id()[0]

    if args.curate_default:
        print(f"Curating default {len(DEFAULT_CURATION_SPECS)}-fixture library (commit={commit_sha[:12]})...")
        for spec in DEFAULT_CURATION_SPECS:
            curate_single_trace(spec, current_identities=cur_ids, origin_commit=commit_sha)
        rebuild_manifest(current_identities=cur_ids, origin_commit=commit_sha)
        return 0

    if args.refresh_fixtures:
        refresh_existing_fixtures(current_identities=cur_ids, origin_commit=commit_sha)
        return 0

    if args.trace:
        if not args.fixture_id or not args.description:
            parser.error("--trace requires both --id and --description")
        spec = CuratedSpec(
            fixture_id=args.fixture_id,
            source_trace=args.trace,
            tier=args.tier,
            category=args.category,
            description=args.description,
            max_steps=args.max_steps,
            bug_id=args.bug_id,
        )
        curate_single_trace(spec, current_identities=cur_ids, origin_commit=commit_sha)
        rebuild_manifest(current_identities=cur_ids, origin_commit=commit_sha)
        return 0

    if args.rebuild_manifest:
        rebuild_manifest(current_identities=cur_ids, origin_commit=commit_sha)
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
