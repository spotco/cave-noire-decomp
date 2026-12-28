#!/usr/bin/env python3
"""Shared 3-Way Normalized Gameplay Snapshot & Replay Differential Engine (Step 3.4.5B).

Compares up to three implementations across identical high-level action scripts:
  - `ASM`      : untouched original Game Boy ROM (`src/game.gb`) in headless PyBoy
  - `GB_C`     : compiled GBDK-2020 C ROM (`c_src/cave_noire_c.gb`) in headless PyBoy
  - `NATIVE_C` : compiled native desktop C99 core (`c_src/build/native_trace_runner`)

Design principles:
  - Compares ONLY normalized semantic gameplay state at action boundaries —
    never raw C struct bytes, padding, VRAM, OAM, or incidental frame counters.
  - Explicitly documents which fields are comparable across each pair of
    implementations and WHY unavailable/non-comparable fields are excluded
    (`FIELD_COMPARABILITY`).
  - Explicitly records which subset of implementations participated in each trace.
  - Records and justifies every RNG intervention (never erases a divergence under test).
  - Reports the EXACT FIRST DIVERGENCE (step index, action, before/after snapshots,
    field-level diff) and persists complete reproducible artifacts (schema v3
    `repro.json`, PyBoy `.state`/screenshots/`event_log`, and native trace script).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402

ALL_IMPLS = ("ASM", "GB_C", "NATIVE_C")

NATIVE_RUNNER_EXE = (
    th.REPO_ROOT / "c_src" / "build" / ("native_trace_runner.exe" if os.name == "nt" else "native_trace_runner")
)

# Explicit field comparability policy across implementation pairs.
# Every non-comparable field has an explicit technical justification.
FIELD_COMPARABILITY: dict[str, dict[str, Any]] = {
    "turn_phase": {
        "pairs": [("ASM", "GB_C"), ("GB_C", "NATIVE_C"), ("ASM", "NATIVE_C")],
        "note": "Normalized semantic phase (EXPLORE, TARGET_ADJ, ITEM_MENU, AIM_CURSOR, ADJ_ITEM, GAME_OVER, CLEARED, GUILD).",
    },
    "target": {
        "pairs": [("ASM", "GB_C"), ("GB_C", "NATIVE_C"), ("ASM", "NATIVE_C")],
        "note": "Normalized {kind, slot, row, col} when in TARGET_ADJ/AIM_CURSOR; NONE otherwise.",
    },
    "player": {
        "pairs": [("ASM", "GB_C"), ("GB_C", "NATIVE_C"), ("ASM", "NATIVE_C")],
        "note": "active_room, row, col, facing, hp, max_hp, attack, defense, lucky, eff_attack, eff_defense, run_outcome.",
    },
    "status.poison_turns": {
        "pairs": [("ASM", "GB_C"), ("GB_C", "NATIVE_C"), ("ASM", "NATIVE_C")],
        "note": "Remaining poison turns (ASM $C131 vs C combat.poison_turns).",
    },
    "status.active_buff": {
        "pairs": [("ASM", "GB_C"), ("GB_C", "NATIVE_C"), ("ASM", "NATIVE_C")],
        "note": "Active buff item ID (0=none, 0x08=ATK, 0x09=DEF, 0x0A=Cloak; ASM $C14B vs C combat.active_buff).",
    },
    "status.buff_turns": {
        "pairs": [("ASM", "GB_C"), ("GB_C", "NATIVE_C"), ("ASM", "NATIVE_C")],
        "note": "Remaining buff turns (ASM $C14C vs C combat.buff_turns).",
    },
    "status.room_entry_mercy": {
        "pairs": [("ASM", "GB_C"), ("GB_C", "NATIVE_C"), ("ASM", "NATIVE_C")],
        "note": "Room-entry anti-ambush mercy flag (ASM $C25F vs C combat.room_entry_mercy): set on room cross/warp, cleared on next turn completion.",
    },
    "quest": {
        "pairs": [("ASM", "GB_C"), ("GB_C", "NATIVE_C"), ("ASM", "NATIVE_C")],
        "note": "quest_type, quest_level, quest_target, quest_progress, quest_complete, floor, room_count, is_dark_floor.",
    },
    "inventory": {
        "pairs": [("GB_C", "NATIVE_C")],
        "optional_asm": True,
        "note": "8-slot item IDs. Always comparable GB_C<->NATIVE_C; comparable with ASM only when starting inventory was aligned pre-window (scenario.compare_inventory_with_asm=True).",
    },
    "active_room_tiles": {
        "pairs": [("ASM", "GB_C"), ("GB_C", "NATIVE_C"), ("ASM", "NATIVE_C")],
        "note": "8x10 active room terrain with overlay cells normalized as 'OV:0xXX' (item byte) rather than raw overlay slot indices.",
    },
    "active_room_dark_rows": {
        "pairs": [("ASM", "GB_C"), ("GB_C", "NATIVE_C"), ("ASM", "NATIVE_C")],
        "note": "8x10-bit dark fog masks for the active room.",
    },
    "monsters_core": {
        "pairs": [("ASM", "GB_C"), ("GB_C", "NATIVE_C"), ("ASM", "NATIVE_C")],
        "note": "Active monsters [(slot, class_id, room_id, row, col, hp)] across all 36 slots.",
    },
    "monsters_ai_state": {
        "pairs": [("GB_C", "NATIVE_C")],
        "note": "NOT comparable with ASM: ASM packs class-specific internal bits into monster +$0F differently from C's ai_state.",
    },
    "rng_state": {
        "pairs": [("GB_C", "NATIVE_C")],
        "note": "NOT comparable with ASM across multi-frame actions: ASM ticks $C011 LCG on every VBlank idle frame while C advances RNG only on gameplay draws.",
    },
}


@dataclass(frozen=True)
class NormalizedSnapshot:
    impl: str
    step_index: int
    action: str
    turn_phase: str
    raw_phase: int
    target: dict[str, Any]
    player: dict[str, Any]
    status: dict[str, Any]
    quest: dict[str, Any]
    inventory: tuple[int, ...]
    active_room_tiles: tuple[tuple[Any, ...], ...]
    active_room_dark_rows: tuple[int, ...]
    monsters: tuple[dict[str, Any], ...]
    rng_state: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def compact_summary(self) -> dict[str, Any]:
        return {
            "impl": self.impl,
            "step_index": self.step_index,
            "action": self.action,
            "turn_phase": self.turn_phase,
            "raw_phase": self.raw_phase,
            "target": self.target,
            "player": {
                "room": self.player["active_room"],
                "pos": [self.player["row"], self.player["col"]],
                "facing": self.player["facing"],
                "hp": self.player["hp"],
                "run_outcome": self.player["run_outcome"],
            },
            "status": self.status,
            "active_monsters": [
                (m["slot"], m["class_id"], m["row"], m["col"], m["hp"])
                for m in self.monsters
                if m["room_id"] == self.player["active_room"]
            ],
            "rng_state": f"0x{self.rng_state:04X}",
        }


def _asm_turn_phase(session: th.RomSession) -> tuple[str, int]:
    c008 = session.read_u8(0xC008)
    c125 = session.read_u8(0xC125)
    hp = th.bcd_to_int(session.read_u8(0xC120))
    if c008 == 4:
        return "GUILD", c125
    if hp == 0:
        return "GAME_OVER", c125
    if c125 == 1:
        return "EXPLORE", c125
    if c125 in (6, 7):
        return "TARGET_ADJ", c125
    if c125 == 2:
        return "ITEM_MENU", c125
    if c125 in (8, 0x0B):
        return "AIM_CURSOR", c125
    return f"OTHER(0x{c125:02X})", c125


def _asm_target(session: th.RomSession, phase: str) -> dict[str, Any]:
    if phase not in ("TARGET_ADJ", "AIM_CURSOR"):
        return {"kind": "NONE", "slot": 0, "row": 0, "col": 0}
    c524 = session.read_u8(0xC524)
    row = session.read_u8(0xC521)
    col = session.read_u8(0xC522)
    if phase == "AIM_CURSOR":
        return {"kind": "NONE", "slot": 0, "row": row, "col": col}
    if c524 & 0x80:
        return {"kind": "CHEST", "slot": c524 & 0x7F, "row": row, "col": col}
    if c524 >= 2:
        return {"kind": "MONSTER", "slot": c524 - 2, "row": row, "col": col}
    return {"kind": "NONE", "slot": 0, "row": row, "col": col}


def _normalize_room_tiles(
    raw_tiles: tuple[tuple[int, ...], ...], overlay_items: tuple[int, ...]
) -> tuple[tuple[Any, ...], ...]:
    rows: list[tuple[Any, ...]] = []
    for row in raw_tiles:
        out_row: list[Any] = []
        for raw in row:
            if raw & 0x80:
                idx = raw & 0x7F
                ov = overlay_items[idx] if idx < len(overlay_items) else 0
                out_row.append(f"OV:0x{ov:02X}")
            else:
                out_row.append(raw)
        rows.append(tuple(out_row))
    return tuple(rows)


def extract_asm_normalized(
    session: th.RomSession, step_index: int, action: str
) -> NormalizedSnapshot:
    d = th.extract_asm_dungeon_state(session)
    phase, raw_phase = _asm_turn_phase(session)
    qtype = session.read_u8(0xC101)
    prog_addr = {1: 0xC16A, 2: 0xC128, 3: 0xC16C, 4: 0xC16F}.get(qtype)
    tgt_addr = {1: 0xC16B, 2: 0xC16E, 3: 0xC16D, 4: 0xC170}.get(qtype)
    hp = d.hp
    run_outcome = 1 if hp == 0 else 0
    rm = d.rooms[d.active_room - 1] if 1 <= d.active_room <= len(d.rooms) else None
    mons = tuple(
        {
            "slot": m.slot,
            "class_id": m.class_id,
            "room_id": m.room_id,
            "row": m.row,
            "col": m.col,
            "hp": m.hp,
            "ai_state": m.ai_state,
        }
        for m in th.extract_asm_monsters(session)
    )
    return NormalizedSnapshot(
        impl="ASM",
        step_index=step_index,
        action=action,
        turn_phase=phase,
        raw_phase=raw_phase,
        target=_asm_target(session, phase),
        player={
            "active_room": d.active_room,
            "row": d.player_row,
            "col": d.player_col,
            "facing": d.player_facing,
            "hp": hp,
            "max_hp": th.bcd_to_int(session.read_u8(0xC124)),
            "attack": th.bcd_to_int(session.read_u8(0xC121)),
            "defense": th.bcd_to_int(session.read_u8(0xC122)),
            "lucky": th.bcd_to_int(session.read_u8(0xC123)),
            "eff_attack": th.bcd_to_int(session.read_u8(0xC129)),
            "eff_defense": th.bcd_to_int(session.read_u8(0xC12A)),
            "run_outcome": run_outcome,
        },
        status={
            "poison_turns": session.read_u8(0xC131),
            "active_buff": session.read_u8(0xC14B),
            "buff_turns": session.read_u8(0xC14C),
            "room_entry_mercy": session.read_u8(0xC25F),
        },
        quest={
            "quest_type": qtype,
            "quest_level": session.read_u8(0xC102),
            "quest_target": th.bcd_to_int(session.read_u8(tgt_addr)) if tgt_addr else 0,
            "quest_progress": th.bcd_to_int(session.read_u8(prog_addr)) if prog_addr else 0,
            "quest_complete": d.quest_complete,
            "floor": d.floor,
            "room_count": d.room_count,
            "is_dark_floor": d.is_dark_floor,
        },
        inventory=tuple(session.read_u8(0xC140 + i) for i in range(8)),
        active_room_tiles=_normalize_room_tiles(rm.tiles, d.overlay_items) if rm else (),
        active_room_dark_rows=rm.dark_rows if rm else (),
        monsters=mons,
        rng_state=d.rng_state,
    )


def _c_turn_phase(scene: int, substate: int, run_outcome: int) -> str:
    if scene == 1:
        return "GUILD"
    if run_outcome == 1:
        return "GAME_OVER"
    if run_outcome == 2:
        return "CLEARED"
    return {
        0: "EXPLORE",
        1: "TARGET_ADJ",
        2: "ITEM_MENU",
        3: "AIM_CURSOR",
        4: "ADJ_ITEM",
    }.get(substate, f"OTHER({substate})")


def extract_gb_c_normalized(
    session: th.RomSession, layout: th.GameModelLayout, step_index: int, action: str
) -> NormalizedSnapshot:
    d = th.extract_c_dungeon_state(session, layout)
    scene = session.read_u8(layout.addr("scene"))
    sub = session.read_u8(layout.addr("combat.substate"))
    run_outcome = d.run_outcome or 0
    phase = _c_turn_phase(scene, sub, run_outcome)

    tkind_map = {0: "NONE", 1: "MONSTER", 2: "CHEST"}
    if sub in (1, 3):
        target = {
            "kind": tkind_map.get(session.read_u8(layout.addr("combat.target_kind")), "OTHER"),
            "slot": session.read_u8(layout.addr("combat.target_slot")),
            "row": session.read_u8(layout.addr("combat.cursor_row")),
            "col": session.read_u8(layout.addr("combat.cursor_col")),
        }
    else:
        target = {"kind": "NONE", "slot": 0, "row": 0, "col": 0}

    atk = session.read_u8(layout.addr("stats.attack"))
    dfn = session.read_u8(layout.addr("stats.defense"))
    sw = session.read_u8(layout.addr("combat.sword_bonus"))
    sh = session.read_u8(layout.addr("combat.shield_bonus"))
    ta = session.read_u8(layout.addr("combat.temp_atk_bonus"))
    td = session.read_u8(layout.addr("combat.temp_def_bonus"))

    rm = d.rooms[d.active_room - 1] if 1 <= d.active_room <= len(d.rooms) else None
    mons = tuple(
        {
            "slot": m.slot,
            "class_id": m.class_id,
            "room_id": m.room_id,
            "row": m.row,
            "col": m.col,
            "hp": m.hp,
            "ai_state": m.ai_state,
        }
        for m in th.extract_c_monsters(session, layout)
    )
    return NormalizedSnapshot(
        impl="GB_C",
        step_index=step_index,
        action=action,
        turn_phase=phase,
        raw_phase=sub,
        target=target,
        player={
            "active_room": d.active_room,
            "row": d.player_row,
            "col": d.player_col,
            "facing": d.player_facing,
            "hp": d.hp,
            "max_hp": session.read_u8(layout.addr("stats.max_hp")),
            "attack": atk,
            "defense": dfn,
            "lucky": session.read_u8(layout.addr("stats.lucky")),
            "eff_attack": min(99, atk + sw + ta),
            "eff_defense": min(99, dfn + sh + td),
            "run_outcome": run_outcome,
        },
        status={
            "poison_turns": session.read_u8(layout.addr("combat.poison_turns")),
            "active_buff": session.read_u8(layout.addr("combat.active_buff")),
            "buff_turns": session.read_u8(layout.addr("combat.buff_turns")),
            "room_entry_mercy": session.read_u8(layout.addr("combat.room_entry_mercy")),
        },
        quest={
            "quest_type": session.read_u8(layout.addr("quest.quest_type")),
            "quest_level": session.read_u8(layout.addr("quest.quest_level")),
            "quest_target": session.read_u8(layout.addr("quest.quest_target")),
            "quest_progress": d.quest_progress,
            "quest_complete": d.quest_complete,
            "floor": d.floor,
            "room_count": d.room_count,
            "is_dark_floor": d.is_dark_floor,
        },
        inventory=tuple(session.read_u8(layout.addr("inventory") + i) for i in range(8)),
        active_room_tiles=_normalize_room_tiles(rm.tiles, d.overlay_items) if rm else (),
        active_room_dark_rows=rm.dark_rows if rm else (),
        monsters=mons,
        rng_state=d.rng_state,
    )


def parse_native_normalized(obj: dict[str, Any]) -> NormalizedSnapshot:
    return NormalizedSnapshot(
        impl=str(obj["impl"]),
        step_index=int(obj["step_index"]),
        action=str(obj["action"]),
        turn_phase=str(obj["turn_phase"]),
        raw_phase=int(obj["raw_phase"]),
        target=dict(obj["target"]),
        player=dict(obj["player"]),
        status=dict(obj["status"]),
        quest=dict(obj["quest"]),
        inventory=tuple(int(x) for x in obj["inventory"]),
        active_room_tiles=tuple(tuple(row) for row in obj["active_room_tiles"]),
        active_room_dark_rows=tuple(int(x) for x in obj["active_room_dark_rows"]),
        monsters=tuple(dict(m) for m in obj["monsters"]),
        rng_state=int(obj["rng_state"]),
    )


def _pair_allowed(field_key: str, left_impl: str, right_impl: str) -> bool:
    pairs = FIELD_COMPARABILITY[field_key]["pairs"]
    return (left_impl, right_impl) in pairs or (right_impl, left_impl) in pairs


def compare_snapshots(
    left: NormalizedSnapshot,
    right: NormalizedSnapshot,
    compare_inventory_with_asm: bool = False,
) -> dict[str, dict[str, Any]]:
    """Return dict of differing comparable fields between `left` and `right`."""
    li, ri = left.impl, right.impl
    diffs: dict[str, dict[str, Any]] = {}

    def chk(key: str, lv: Any, rv: Any, force_allow: bool = False) -> None:
        if not (force_allow or _pair_allowed(key, li, ri)):
            return
        if lv != rv:
            diffs[key] = {li: lv, ri: rv}

    chk("turn_phase", left.turn_phase, right.turn_phase)
    chk("target", left.target, right.target)
    chk("player", left.player, right.player)
    chk("status.poison_turns", left.status["poison_turns"], right.status["poison_turns"])
    chk("status.active_buff", left.status["active_buff"], right.status["active_buff"])
    chk("status.buff_turns", left.status["buff_turns"], right.status["buff_turns"])
    chk("status.room_entry_mercy", left.status["room_entry_mercy"], right.status["room_entry_mercy"])
    chk("quest", left.quest, right.quest)

    inv_allow = _pair_allowed("inventory", li, ri) or (
        compare_inventory_with_asm and ("ASM" in (li, ri))
    )
    chk("inventory", left.inventory, right.inventory, force_allow=inv_allow)

    chk("active_room_tiles", left.active_room_tiles, right.active_room_tiles)
    chk("active_room_dark_rows", left.active_room_dark_rows, right.active_room_dark_rows)

    def strip_ai(mons: tuple[dict[str, Any], ...]) -> list[tuple[Any, ...]]:
        return [(m["slot"], m["class_id"], m["room_id"], m["row"], m["col"], m["hp"]) for m in mons]

    chk("monsters_core", strip_ai(left.monsters), strip_ai(right.monsters))
    chk(
        "monsters_ai_state",
        [(m["slot"], m["ai_state"]) for m in left.monsters],
        [(m["slot"], m["ai_state"]) for m in right.monsters],
    )
    chk("rng_state", left.rng_state, right.rng_state)
    return diffs


@dataclass
class TraceScenario:
    name: str
    quest_type: int
    quest_level: int
    floor: int
    seed: int
    actions: tuple[str, ...]
    initial_inventory: tuple[int, ...] | None = None
    initial_hp: int | None = None
    initial_poison: int | None = None
    initial_stats: dict[str, int] | None = None
    step_rng_seeds: dict[int, dict[str, tuple[int, str]]] | None = None
    compare_inventory_with_asm: bool = False
    asm_acceptable_states: tuple[int, ...] = (1, 6, 7)
    c_acceptable_substates: tuple[int, ...] = (0, 1, 2, 3, 4)
    repro_cmd: str = ""


def _int_to_bcd(val: int) -> int:
    val = max(0, min(99, int(val)))
    return ((val // 10) << 4) | (val % 10)


def _equip_bonuses_from_inv(inv: tuple[int, ...]) -> tuple[int, int]:
    sw_map = {0x18: 1, 0x19: 2, 0x1A: 3, 0x1B: 5}
    sh_map = {0x1C: 1, 0x1D: 2, 0x1E: 3, 0x1F: 5}
    best_sw = max((sw_map.get(x, 0) for x in inv), default=0)
    best_sh = max((sh_map.get(x, 0) for x in inv), default=0)
    return best_sw, best_sh


@dataclass
class PairDivergence:
    left_impl: str
    right_impl: str
    step_index: int
    action: str
    before_left: dict[str, Any] | None
    before_right: dict[str, Any] | None
    after_left: dict[str, Any]
    after_right: dict[str, Any]
    field_diffs: dict[str, dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DiffTraceResult:
    scenario_name: str
    implementations: tuple[str, ...]
    snapshots: dict[str, list[NormalizedSnapshot]]
    first_divergences: dict[str, PairDivergence | None]  # key: "LEFT_vs_RIGHT"
    rng_interventions: dict[str, list[dict[str, Any]]]
    native_script: str
    bundle_dir: Path | None = None


def _run_native_trace(
    scenario: TraceScenario,
    override_stats_tuple: tuple[int, int, int, int, int, int] | None = None,
) -> tuple[list[NormalizedSnapshot], str, list[dict[str, Any]]]:
    if not NATIVE_RUNNER_EXE.exists():
        raise FileNotFoundError(
            f"Native trace runner not built: {NATIVE_RUNNER_EXE} (run `cd c_src && make test-native`)"
        )
    has_fixture = (
        scenario.initial_inventory is not None
        or scenario.initial_hp is not None
        or scenario.initial_poison is not None
        or scenario.initial_stats is not None
        or override_stats_tuple is not None
    )
    lines = [
        f"init_floor {scenario.quest_type} {scenario.quest_level} {scenario.floor} 0x{scenario.seed:04X}",
    ]
    if override_stats_tuple is not None:
        hp, mhp, atk, dfn, lck, qt = override_stats_tuple
        lines.append(f"set_stats {hp} {mhp} {atk} {dfn} {lck} {qt}")
    if scenario.initial_inventory is not None:
        inv_hex = " ".join(f"{b:02X}" for b in scenario.initial_inventory[:8])
        lines.append(f"set_inv {inv_hex}")
    if scenario.initial_hp is not None:
        lines.append(f"set_hp {scenario.initial_hp}")
    if scenario.initial_poison is not None:
        lines.append(f"set_poison {scenario.initial_poison}")
    if has_fixture:
        # Re-emit step 0 snapshot after pre-window symmetric fixture setup
        lines = [
            f"# pre-window floor + fixture setup for {scenario.name}",
            *lines,
            "snapshot init_fixture",
        ]
    nat_rng_log: list[dict[str, Any]] = [
        {
            "op": "init_floor",
            "seed": f"0x{scenario.seed:04X}",
            "reason": "pre-window floor generation seed",
        }
    ]
    for idx, act in enumerate(scenario.actions, 1):
        if scenario.step_rng_seeds and idx in scenario.step_rng_seeds and "NATIVE_C" in scenario.step_rng_seeds[idx]:
            rseed, rreason = scenario.step_rng_seeds[idx]["NATIVE_C"]
            lines.append(f"seed_rng 0x{rseed:04X} {rreason}")
            nat_rng_log.append({"op": "seed_rng", "step": idx, "seed": f"0x{rseed:04X}", "reason": rreason})
        lines.append(f"step {act}")
    script = "\n".join(lines) + "\n"

    env = dict(os.environ)
    msys_bin = "C:/msys64/ucrt64/bin"
    if os.name == "nt" and Path(msys_bin).exists():
        env["PATH"] = msys_bin + os.pathsep + env.get("PATH", "")

    proc = subprocess.run(
        [str(NATIVE_RUNNER_EXE), str(th.ASM_ROM_PATH)],
        input=script,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"native_trace_runner failed (rc={proc.returncode}): {proc.stderr.strip()}"
        )
    snaps = [parse_native_normalized(json.loads(ln)) for ln in proc.stdout.splitlines() if ln.strip()]
    if has_fixture:
        # Drop the pre-fixture init snapshot and keep post-fixture step 0
        snaps = [snaps[1], *snaps[2:]]
    return snaps, script, nat_rng_log


def compare_snapshot_sequences(
    left_impl: str,
    right_impl: str,
    ls: list[NormalizedSnapshot],
    rs: list[NormalizedSnapshot],
    compare_inventory_with_asm: bool = False,
) -> PairDivergence | None:
    """Compare two snapshot sequences boundary-by-boundary.
    Fails explicitly (never silently truncates) if snapshot counts differ.
    """
    for step_i in range(min(len(ls), len(rs))):
        diffs = compare_snapshots(
            ls[step_i],
            rs[step_i],
            compare_inventory_with_asm=compare_inventory_with_asm,
        )
        if diffs:
            return PairDivergence(
                left_impl=left_impl,
                right_impl=right_impl,
                step_index=step_i,
                action=ls[step_i].action,
                before_left=ls[step_i - 1].compact_summary() if step_i > 0 else None,
                before_right=rs[step_i - 1].compact_summary() if step_i > 0 else None,
                after_left=ls[step_i].compact_summary(),
                after_right=rs[step_i].compact_summary(),
                field_diffs=diffs,
            )
    if len(ls) != len(rs):
        common = min(len(ls), len(rs))
        return PairDivergence(
            left_impl=left_impl,
            right_impl=right_impl,
            step_index=common,
            action="snapshot_count_mismatch",
            before_left=ls[common - 1].compact_summary() if common > 0 else None,
            before_right=rs[common - 1].compact_summary() if common > 0 else None,
            after_left=ls[-1].compact_summary() if ls else {},
            after_right=rs[-1].compact_summary() if rs else {},
            field_diffs={"snapshot_count": {left_impl: len(ls), right_impl: len(rs)}},
        )
    return None


def replay_divergence_bundle(
    bundle_dir: Path,
    layout: th.GameModelLayout | None = None,
) -> dict[str, Any]:
    """Replay a captured `diff_engine` schema v3 divergence bundle from scratch across
    its recorded PyBoy `event_log`s (ASM / GB_C) and `native_script` (NATIVE_C),
    returning frame/screen parity and re-extracted terminal snapshots.
    """
    repro_path = bundle_dir / "repro.json"
    if not repro_path.exists():
        raise FileNotFoundError(f"Bundle repro.json not found: {repro_path}")
    payload = json.loads(repro_path.read_text(encoding="utf-8"))
    if layout is None:
        layout = th.GameModelLayout.load()

    replayed_snaps: dict[str, NormalizedSnapshot] = {}
    session_checks: dict[str, dict[str, Any]] = {}
    actions = payload.get("extra", {}).get("actions", [])
    last_step = len(actions)
    last_action = actions[-1] if actions else "init"

    for smeta in payload.get("sessions", []):
        sname = smeta["name"]
        rom_path = Path(smeta["rom"])
        is_asm = sname.startswith("ASM_") or rom_path.resolve() == th.ASM_ROM_PATH.resolve()
        impl = "ASM" if is_asm else "GB_C"
        with th.RomSession(rom_path, f"replay_{sname}") as sess:
            sess.replay_event_log(smeta["event_log"])
            shash, _ = sess.capture_screen()
            snap = (
                extract_asm_normalized(sess, last_step, last_action)
                if is_asm
                else extract_gb_c_normalized(sess, layout, last_step, last_action)
            )
            replayed_snaps[impl] = snap
            session_checks[impl] = {
                "frames_match": sess.frames_elapsed == smeta["frames_elapsed"],
                "frames": sess.frames_elapsed,
                "expected_frames": smeta["frames_elapsed"],
                "screen_match": shash == smeta["screen_hash"],
                "screen_hash": shash,
                "expected_screen_hash": smeta["screen_hash"],
            }

    nat_script = payload.get("extra", {}).get("native_script", "")
    if nat_script:
        env = dict(os.environ)
        msys_bin = "C:/msys64/ucrt64/bin"
        if os.name == "nt" and Path(msys_bin).exists():
            env["PATH"] = msys_bin + os.pathsep + env.get("PATH", "")
        proc = subprocess.run(
            [str(NATIVE_RUNNER_EXE), str(th.ASM_ROM_PATH)],
            input=nat_script,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"native_trace_runner replay failed: {proc.stderr}")
        n_snaps = [parse_native_normalized(json.loads(ln)) for ln in proc.stdout.splitlines() if ln.strip()]
        replayed_snaps["NATIVE_C"] = n_snaps[-1]

    return {
        "bundle_dir": str(bundle_dir),
        "session_checks": session_checks,
        "replayed_snaps": replayed_snaps,
        "original_first_divergence": payload.get("first_divergence"),
    }


def run_differential_trace(
    scenario: TraceScenario,
    layout: th.GameModelLayout | None = None,
    impls: tuple[str, ...] = ALL_IMPLS,
    capture_on_divergence: bool = True,
    suite_name: str = "diff_foundation",
    out_root: Path = th.FAILURE_ROOT,
) -> DiffTraceResult:
    """Execute `scenario` across `impls` (any subset of ASM, GB_C, NATIVE_C), compare
    every pair at every action boundary, and capture reproducible artifacts on divergence.
    """
    for im in impls:
        if im not in ALL_IMPLS:
            raise ValueError(f"Unknown implementation {im!r}; expected subset of {ALL_IMPLS}")
    if "GB_C" in impls and layout is None:
        layout = th.GameModelLayout.load()

    snapshots: dict[str, list[NormalizedSnapshot]] = {}
    rng_interventions: dict[str, list[dict[str, Any]]] = {}
    native_script = ""

    asm_sess: th.RomSession | None = None
    c_sess: th.RomSession | None = None

    try:
        # 1. Run ASM if requested
        if "ASM" in impls:
            asm_sess = th.RomSession(th.ASM_ROM_PATH, f"ASM_{scenario.name}")
            asm_sess.__enter__()
            s32.enter_asm_dungeon(
                asm_sess,
                quest_type=scenario.quest_type,
                floor=scenario.floor,
                seed=scenario.seed,
                quest_level=scenario.quest_level,
            )
            th.wait_asm_ready(asm_sess, acceptable_states=(1,), max_frames=120, label=f"{scenario.name}_asm_init")
            if scenario.initial_inventory is not None:
                inv8 = tuple(scenario.initial_inventory[:8])
                asm_sess.write_bytes(0xC140, bytes(inv8))
                sw_b, sh_b = _equip_bonuses_from_inv(inv8)
                base_atk = th.bcd_to_int(asm_sess.read_u8(0xC121))
                base_def = th.bcd_to_int(asm_sess.read_u8(0xC122))
                asm_sess.write_u8(0xC12D, _int_to_bcd(sw_b))
                asm_sess.write_u8(0xC12F, _int_to_bcd(sh_b))
                asm_sess.write_u8(0xC129, _int_to_bcd(min(99, base_atk + sw_b)))
                asm_sess.write_u8(0xC12A, _int_to_bcd(min(99, base_def + sh_b)))
            if scenario.initial_stats is not None:
                st = scenario.initial_stats
                if "max_hp" in st:
                    asm_sess.write_u8(0xC124, _int_to_bcd(st["max_hp"]))
                if "hp" in st:
                    asm_sess.write_u8(0xC120, _int_to_bcd(st["hp"]))
                    asm_sess.write_u8(0xC12C, 1 if st["hp"] < 3 else 0)
                if "attack" in st:
                    asm_sess.write_u8(0xC121, _int_to_bcd(st["attack"]))
                    sw_b = th.bcd_to_int(asm_sess.read_u8(0xC12D))
                    asm_sess.write_u8(0xC129, _int_to_bcd(min(99, st["attack"] + sw_b)))
                if "defense" in st:
                    asm_sess.write_u8(0xC122, _int_to_bcd(st["defense"]))
                    sh_b = th.bcd_to_int(asm_sess.read_u8(0xC12F))
                    asm_sess.write_u8(0xC12A, _int_to_bcd(min(99, st["defense"] + sh_b)))
                if "lucky" in st:
                    asm_sess.write_u8(0xC123, _int_to_bcd(st["lucky"]))
            if scenario.initial_hp is not None:
                asm_sess.write_u8(0xC120, _int_to_bcd(scenario.initial_hp))
                asm_sess.write_u8(0xC12C, 1 if scenario.initial_hp < 3 else 0)
            if scenario.initial_poison is not None:
                asm_sess.write_u8(0xC131, scenario.initial_poison)

            asm_snaps = [extract_asm_normalized(asm_sess, 0, "init")]
            for idx, act in enumerate(scenario.actions, 1):
                if scenario.step_rng_seeds and idx in scenario.step_rng_seeds and "ASM" in scenario.step_rng_seeds[idx]:
                    rseed, rreason = scenario.step_rng_seeds[idx]["ASM"]
                    th.seed_asm_rng(asm_sess, rseed, reason=rreason)
                if "+" in act:
                    btns = [b.strip() for b in act.split("+") if b.strip()]
                    for b in btns:
                        asm_sess.button_press(b)
                    asm_sess.tick(6)
                    for b in btns:
                        asm_sess.button_release(b)
                    asm_sess.tick(10)
                    th.wait_asm_ready(
                        asm_sess,
                        acceptable_states=scenario.asm_acceptable_states,
                        max_frames=240,
                        label=f"{scenario.name}_asm_step{idx}_{act}",
                    )
                else:
                    th.tap_asm(
                        asm_sess,
                        act,
                        acceptable_states=scenario.asm_acceptable_states,
                        max_wait=240,
                        label=f"{scenario.name}_asm_step{idx}_{act}",
                    )
                asm_snaps.append(extract_asm_normalized(asm_sess, idx, act))
            snapshots["ASM"] = asm_snaps
            rng_interventions["ASM"] = list(asm_sess.rng_interventions)

        # 2. Run GB_C if requested
        if "GB_C" in impls:
            assert layout is not None
            c_sess = th.RomSession(th.C_ROM_PATH, f"GB_C_{scenario.name}")
            c_sess.__enter__()
            s32.enter_c_dungeon(
                c_sess,
                layout,
                quest_type=scenario.quest_type,
                floor=scenario.floor,
                seed=scenario.seed,
                quest_level=scenario.quest_level,
            )
            if scenario.initial_inventory is not None:
                inv8 = tuple(scenario.initial_inventory[:8])
                c_sess.write_bytes(layout.addr("inventory"), bytes(inv8))
                sw_b, sh_b = _equip_bonuses_from_inv(inv8)
                c_sess.write_u8(layout.addr("combat.sword_bonus"), sw_b)
                c_sess.write_u8(layout.addr("combat.shield_bonus"), sh_b)
            if scenario.initial_stats is not None:
                st = scenario.initial_stats
                if "max_hp" in st:
                    c_sess.write_u8(layout.addr("stats.max_hp"), st["max_hp"])
                if "hp" in st:
                    c_sess.write_u8(layout.addr("stats.hp"), st["hp"])
                if "attack" in st:
                    c_sess.write_u8(layout.addr("stats.attack"), st["attack"])
                if "defense" in st:
                    c_sess.write_u8(layout.addr("stats.defense"), st["defense"])
                if "lucky" in st:
                    c_sess.write_u8(layout.addr("stats.lucky"), st["lucky"])
            if scenario.initial_hp is not None:
                c_sess.write_u8(layout.addr("stats.hp"), scenario.initial_hp)
            if scenario.initial_poison is not None:
                c_sess.write_u8(layout.addr("combat.poison_turns"), scenario.initial_poison)

            c_snaps = [extract_gb_c_normalized(c_sess, layout, 0, "init")]
            for idx, act in enumerate(scenario.actions, 1):
                if scenario.step_rng_seeds and idx in scenario.step_rng_seeds and "GB_C" in scenario.step_rng_seeds[idx]:
                    rseed, rreason = scenario.step_rng_seeds[idx]["GB_C"]
                    th.seed_c_rng(c_sess, layout, rseed, reason=rreason)
                if "+" in act:
                    btns = [b.strip() for b in act.split("+") if b.strip()]
                    for b in btns:
                        c_sess.button_press(b)
                    c_sess.tick(6)
                    for b in btns:
                        c_sess.button_release(b)
                    c_sess.tick(10)
                    th.wait_c_ready(
                        c_sess,
                        layout,
                        acceptable_scenes=(1, 10),
                        acceptable_substates=scenario.c_acceptable_substates,
                        label=f"{scenario.name}_gbc_step{idx}_{act}",
                    )
                else:
                    th.tap_c(
                        c_sess,
                        layout,
                        act,
                        acceptable_scenes=(1, 10),
                        acceptable_substates=scenario.c_acceptable_substates,
                        label=f"{scenario.name}_gbc_step{idx}_{act}",
                    )
                c_snaps.append(extract_gb_c_normalized(c_sess, layout, idx, act))
            snapshots["GB_C"] = c_snaps
            rng_interventions["GB_C"] = list(c_sess.rng_interventions)

        # 3. Run NATIVE_C if requested
        if "NATIVE_C" in impls:
            # Align NATIVE_C pre-window starting inventory & base stats with GB_C/ASM when entering
            # higher quest levels via enter_*_dungeon() (which uses menu-level-1 base stats pre-window).
            eff_scen = scenario
            override_stats_tuple: tuple[int, int, int, int, int, int] | None = None
            ref_snap = snapshots.get("GB_C", [None])[0] or snapshots.get("ASM", [None])[0]
            if ref_snap is not None:
                rp, rq = ref_snap.player, ref_snap.quest
                override_stats_tuple = (
                    int(rp["hp"]),
                    int(rp["max_hp"]),
                    int(rp["attack"]),
                    int(rp["defense"]),
                    int(rp["lucky"]),
                    int(rq["quest_target"]),
                )
            elif scenario.initial_stats is not None:
                st = scenario.initial_stats
                override_stats_tuple = (
                    int(st.get("hp", 10)),
                    int(st.get("max_hp", 10)),
                    int(st.get("attack", 4)),
                    int(st.get("defense", 4)),
                    int(st.get("lucky", 4)),
                    3,
                )
            if scenario.initial_inventory is None and "GB_C" in snapshots:
                eff_scen = TraceScenario(
                    name=scenario.name,
                    quest_type=scenario.quest_type,
                    quest_level=scenario.quest_level,
                    floor=scenario.floor,
                    seed=scenario.seed,
                    actions=scenario.actions,
                    initial_inventory=snapshots["GB_C"][0].inventory,
                    initial_hp=scenario.initial_hp,
                    initial_poison=scenario.initial_poison,
                    initial_stats=scenario.initial_stats,
                    step_rng_seeds=scenario.step_rng_seeds,
                    compare_inventory_with_asm=scenario.compare_inventory_with_asm,
                    asm_acceptable_states=scenario.asm_acceptable_states,
                    c_acceptable_substates=scenario.c_acceptable_substates,
                    repro_cmd=scenario.repro_cmd,
                )
            nat_snaps, native_script, nat_rng_log = _run_native_trace(
                eff_scen, override_stats_tuple=override_stats_tuple
            )
            snapshots["NATIVE_C"] = nat_snaps
            rng_interventions["NATIVE_C"] = nat_rng_log

        # 4. Pairwise comparison at every action boundary (failing loudly on unequal snapshot counts!)
        expected_snaps = len(scenario.actions) + 1
        for im, snaps in snapshots.items():
            if len(snaps) != expected_snaps:
                raise RuntimeError(
                    f"{scenario.name}: implementation {im} produced {len(snaps)} snapshot(s), "
                    f"expected {expected_snaps} (init + {len(scenario.actions)} actions)"
                )

        first_divergences: dict[str, PairDivergence | None] = {}
        pairs: list[tuple[str, str]] = []
        for i in range(len(impls)):
            for j in range(i + 1, len(impls)):
                pairs.append((impls[i], impls[j]))

        for li, ri in pairs:
            pkey = f"{li}_vs_{ri}"
            first_divergences[pkey] = compare_snapshot_sequences(
                li,
                ri,
                snapshots[li],
                snapshots[ri],
                compare_inventory_with_asm=scenario.compare_inventory_with_asm,
            )

        # 5. Capture reproducible artifact bundle if any pair diverged
        bundle_dir: Path | None = None
        any_div = {k: v.to_dict() for k, v in first_divergences.items() if v is not None}
        if capture_on_divergence and any_div:
            open_sessions = [s for s in (asm_sess, c_sess) if s is not None]
            first_key = next(iter(any_div))
            bundle_dir = th.capture_failure_bundle(
                suite_name=suite_name,
                label=scenario.name,
                detail=f"First divergence in {first_key} at step {any_div[first_key]['step_index']} ({any_div[first_key]['action']})",
                seed=scenario.seed,
                repro_cmd=scenario.repro_cmd or f"python tools/verify_diff_foundation.py --seed 0x{scenario.seed:04X}",
                state_diff=any_div,
                sessions=open_sessions,
                out_root=out_root,
                outcome="DIVERGENCE",
                first_divergence=any_div[first_key],
                extra={
                    "implementations": list(impls),
                    "actions": list(scenario.actions),
                    "field_comparability": FIELD_COMPARABILITY,
                    "native_script": native_script,
                    "rng_interventions_all": rng_interventions,
                    "per_step_summaries": {
                        im: [sn.compact_summary() for sn in snaps]
                        for im, snaps in snapshots.items()
                    },
                },
            )

        return DiffTraceResult(
            scenario_name=scenario.name,
            implementations=impls,
            snapshots=snapshots,
            first_divergences=first_divergences,
            rng_interventions=rng_interventions,
            native_script=native_script,
            bundle_dir=bundle_dir,
        )
    finally:
        if asm_sess is not None:
            asm_sess.__exit__(None, None, None)
        if c_sess is not None:
            c_sess.__exit__(None, None, None)
