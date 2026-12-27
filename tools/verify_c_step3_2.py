#!/usr/bin/env python3
"""Emulator Integration & Differential Oracle Verification for Step 3.2 (Dungeon Engine).

Verifies the compiled GBDK-2020 C ROM (`c_src/cave_noire_c.gb`) end-to-end and
compares live procedural floor generation against the untouched original ASM
oracle (`src/game.gb`):

  - Scenario 1: Full C menu->dungeon entry (`SCENE_DUNGEON`), exact same-seed
    reproducibility, START return to Guild, and visual smoke checks across all
    4 quest dungeon themes (Monster, Gold, Orb, Fairy).
  - Scenario 2: Multi-room dark Floor 4 differential oracle comparison vs.
    `src/game.gb` (exact byte-for-byte room count, floor_grid, templates,
    flips, exits, carved corridors, 8x10 terrain tiles, stairs, player spawn,
    and 3x3 fog-of-war visibility masks).
  - Scenario 3: Multi-room Floor 6 (3+ rooms) differential oracle comparison
    vs. `src/game.gb` (exact geometry, exits, corridors, stairs, and BFS
    connectivity; chest item IDs explicitly checked as INVARIANT due to
    starting item-pool parity deferred to Step 3.4).

On any assertion failure, captures a structured reproduction bundle (seed,
state diff, replay log, PyBoy savestate, and screenshot) under
`scratch/test_failures/step3_2_dungeon/`.

Usage:
    python tools/verify_c_step3_2.py [--seed 0x0777] [--out scratch/c_step3_2_screens]
"""

from __future__ import annotations

import argparse
import sys
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_harness as th  # noqa: E402

DEFAULT_OUT = th.REPO_ROOT / "scratch" / "c_step3_2_screens"

# Navigation steps from Guild (cursor=0 Quest) to Quest Select icon & Confirm -> Loadout
QUEST_MAP_STEPS = {
    1: [],                              # Monster (bottom-left default)
    2: [("up", 6, 20)],                 # Gold (top-left)
    3: [("up", 6, 20), ("right", 6, 20)], # Orb (top-right)
    4: [("right", 6, 20)],              # Fairy (bottom-right)
}

QUEST_LABELS = {
    1: "monster",
    2: "gold",
    3: "orb",
    4: "fairy",
}


def parse_seed(text: str) -> int:
    val = int(text, 0)
    if not (0 <= val <= 0xFFFF):
        raise argparse.ArgumentTypeError(f"seed must fit uint16 (0..0xFFFF), got {text!r}")
    return val


def canonical_lcg_seed(seed: int) -> int:
    """Reduce arbitrary uint16 seed into Konami LCG canonical range 0..0x11D6."""
    return seed % 0x11D7


def check_bfs_connected(snap: th.DungeonSnapshot) -> tuple[bool, str]:
    """Verify all `room_count` rooms are reachable from `start_room` via exits + warps."""
    if snap.room_count < 1 or not (1 <= snap.start_room <= snap.room_count):
        return False, f"invalid room_count={snap.room_count}, start_room={snap.start_room}"

    pos_by_id: dict[int, tuple[int, int]] = {}
    for idx, rid in enumerate(snap.floor_grid):
        if rid != 0:
            pos_by_id[rid] = (idx // 8, idx % 8)

    if len(pos_by_id) != snap.room_count:
        return False, f"floor_grid has {len(pos_by_id)} rooms != room_count={snap.room_count}"

    dr = (-1, 0, 1, 0)
    dc = (0, 1, 0, -1)
    visited: set[int] = {snap.start_room}
    q: deque[int] = deque([snap.start_room])

    while q:
        cur = q.popleft()
        rm = snap.rooms[cur - 1]
        r0, c0 = pos_by_id[cur]
        all_ex = rm.open_exits | rm.secret_exits
        for d in range(4):
            if not (all_ex & (1 << d)):
                continue
            nr, nc = r0 + dr[d], c0 + dc[d]
            if 0 <= nr < 8 and 0 <= nc < 8:
                nb = snap.floor_grid[nr * 8 + nc]
                if 1 <= nb <= snap.room_count and nb not in visited:
                    visited.add(nb)
                    q.append(nb)
        if 1 <= snap.warp_a_room <= snap.room_count and 1 <= snap.warp_b_room <= snap.room_count:
            dest = snap.warp_b_room if cur == snap.warp_a_room else (
                snap.warp_a_room if cur == snap.warp_b_room else 0
            )
            if dest and dest not in visited:
                visited.add(dest)
                q.append(dest)

    ok = len(visited) == snap.room_count
    return ok, f"visited={len(visited)}/{snap.room_count} from start={snap.start_room}"


def enter_c_dungeon(
    session: th.RomSession,
    layout: th.GameModelLayout,
    quest_type: int,
    floor: int,
    seed: int,
) -> th.DungeonSnapshot:
    """Drive C ROM from boot to Item Loadout, set floor & RNG seed, then enter SCENE_DUNGEON."""
    th.boot_c_to_guild(session, layout)
    # Guild -> Quest Select -> choose quest -> Level 1 -> Confirm OK -> CharSheet -> Item Loadout
    session.tap("a", 6, 25)
    session.replay(QUEST_MAP_STEPS[quest_type])
    session.replay([
        ("a", 6, 20),  # Lock quest
        ("a", 6, 25),  # Lock level 1 -> Confirm
        ("a", 6, 25),  # Confirm OK -> CharSheet
        ("a", 6, 25),  # CharSheet -> Item Loadout
        ("wait", 240), # Wait for 4 items to reveal
    ])
    session.write_u8(layout.addr("current_floor"), floor)
    th.seed_c_rng(session, layout, seed)
    session.tap("a", 6, 2)
    # Wait for dungeon_generate_floor() + dungeon_view_enter() (LCD off -> on) to settle
    for _ in range(120):
        session.tick(1)
        if session.read_u8(layout.addr("scene")) == 10 and (session.read_u8(0xFF40) & 0x80):
            session.tick(4)
            break
    return th.extract_c_dungeon_state(session, layout)


def enter_asm_dungeon(
    session: th.RomSession,
    quest_type: int,
    floor: int,
    seed: int,
) -> th.DungeonSnapshot:
    """Drive untouched ASM ROM (`src/game.gb`) to dungeon generation hook point (c008==8,
    c421==0), set BCD floor & WRAM RNG ($C011-$C012), and let Call_000_2298 execute.
    """
    th.boot_asm_to_guild(session)
    session.tap("a", 6, 40)
    session.replay(QUEST_MAP_STEPS[quest_type])
    session.replay([
        ("a", 6, 25),  # Lock quest
        ("a", 6, 35),  # Lock level 1 -> Confirm
        ("a", 6, 45),  # Confirm OK -> CharSheet
        ("a", 6, 45),  # CharSheet -> Item Loadout
        ("wait", 260), # Wait for 4 items to reveal
    ])
    session.tap("a", 6, 1)
    # Advance until scene_state ($C008)==8 and just before Call_000_2298 runs (~frame 196)
    for _ in range(196):
        session.tick(1)
    bcd_floor = ((floor // 10) << 4) | (floor % 10)
    session.write_u8(0xC104, bcd_floor)
    th.seed_asm_rng(session, seed)
    for _ in range(35):
        session.tick(1)
    return th.extract_asm_dungeon_state(session)


def strip_overlay_bits(tiles: tuple[tuple[int, ...], ...]) -> tuple[tuple[int, ...], ...]:
    """Replace overlay tiles (bit 7 set) with a canonical marker (0xFE) for geometry-only comparison."""
    return tuple(
        tuple(0xFE if (v & 0x80) else v for v in row)
        for row in tiles
    )


def scenario_1_c_entry_determinism_and_themes(
    layout: th.GameModelLayout,
    seed: int,
    out_dir: Path,
    rec: th.CheckRecorder,
) -> None:
    print(f"\n=== Scenario 1: C Dungeon Entry, Seeded Reproducibility & 4 Themes (seed=0x{seed:04X}) ===")
    repro_cmd = f"python tools/verify_c_step3_2.py --seed 0x{seed:04X}"

    with th.RomSession(th.C_ROM_PATH, "C_run1") as c1:
        rec.set_repro_context(sessions=(c1,), seed=seed, repro_cmd=repro_cmd)
        snap1 = enter_c_dungeon(c1, layout, quest_type=1, floor=1, seed=seed)
        rec.exact("C entered SCENE_DUNGEON (10)", c1.read_u8(layout.addr("scene")), 10, "DUNGEON")
        d1, s1 = c1.capture_screen(out_dir / "01_dungeon_monster_b1f.png")
        rec.smoke("Monster B1F rendered non-blank", s1 >= 3, f"shades={s1}, hash={d1}")

        # START must return cleanly from SCENE_DUNGEON -> SCENE_GUILD (1)
        c1.tap("start", 6, 30)
        rec.exact("START exits SCENE_DUNGEON -> SCENE_GUILD (1)", c1.read_u8(layout.addr("scene")), 1, "GUILD")

    with th.RomSession(th.C_ROM_PATH, "C_run2") as c2:
        rec.set_repro_context(sessions=(c2,), seed=seed, repro_cmd=repro_cmd)
        snap2 = enter_c_dungeon(c2, layout, quest_type=1, floor=1, seed=seed)
        rec.exact(
            f"C Monster B1F reproducible for seed 0x{seed:04X}",
            snap1,
            snap2,
            f"rooms={snap1.room_count}, tpl={snap1.rooms[0].template_id}, pos=({snap1.player_row},{snap1.player_col})",
        )

    # Render & smoke-test all 4 quest themes (Monster, Gold, Orb, Fairy)
    seen_hashes: set[str] = {d1}
    for q in (2, 3, 4):
        label = QUEST_LABELS[q]
        with th.RomSession(th.C_ROM_PATH, f"C_{label}") as cq:
            rec.set_repro_context(sessions=(cq,), seed=seed, repro_cmd=repro_cmd)
            sq = enter_c_dungeon(cq, layout, quest_type=q, floor=1, seed=seed)
            rec.exact(f"{label.title()} B1F theme_id", sq.theme_id, q - 1)
            rec.invariant(
                f"{label.title()} B1F spawn in bounds",
                0 <= sq.player_row < 8 and 0 <= sq.player_col < 10,
                f"pos=({sq.player_row},{sq.player_col})",
            )
            dq, shades_q = cq.capture_screen(out_dir / f"0{q}_dungeon_{label}_b1f.png")
            distinct = dq not in seen_hashes
            seen_hashes.add(dq)
            rec.smoke(
                f"{label.title()} B1F rendered non-blank & distinct theme",
                shades_q >= 3 and distinct,
                f"shades={shades_q}, hash={dq}",
            )
    rec.clear_repro_context()


def scenario_2_dark_floor4_oracle_diff(
    layout: th.GameModelLayout,
    seed: int,
    out_dir: Path,
    rec: th.CheckRecorder,
) -> None:
    print(f"\n=== Scenario 2: Multi-Room Dark Floor 4 Differential Oracle (ASM vs C, seed=0x{seed:04X}) ===")
    repro_cmd = f"python tools/verify_c_step3_2.py --seed 0x{seed:04X}"
    with th.RomSession(th.ASM_ROM_PATH, "ASM_F4") as asm, th.RomSession(th.C_ROM_PATH, "C_F4") as c:
        rec.set_repro_context(sessions=(asm, c), seed=seed, repro_cmd=repro_cmd)
        a_snap = enter_asm_dungeon(asm, quest_type=1, floor=4, seed=seed)
        c_snap = enter_c_dungeon(c, layout, quest_type=1, floor=4, seed=seed)

        rec.exact_match(
            "Floor 4 metadata (rooms, dark, xform, tiers, start/stairs, spawn)",
            a_snap,
            c_snap,
            (
                "room_count", "is_dark_floor", "floor_transform",
                "layout_tier", "spawn_tier", "max_floor",
                "start_room", "stairs_room", "player_row", "player_col",
            ),
        )
        rec.exact("Floor 4 is_dark_floor == 1", c_snap.is_dark_floor, 1)
        rec.exact("Floor 4 8x8 floor_grid exact match vs ASM", c_snap.floor_grid, a_snap.floor_grid)

        for idx in range(min(a_snap.room_count, c_snap.room_count)):
            ar, cr = a_snap.rooms[idx], c_snap.rooms[idx]
            rid = idx + 1
            rec.exact(
                f"Floor 4 Room {rid} header (template, flip, open/secret exits) vs ASM",
                (cr.template_id, cr.flip_flags, cr.open_exits, cr.secret_exits),
                (ar.template_id, ar.flip_flags, ar.open_exits, ar.secret_exits),
            )
            rec.exact(
                f"Floor 4 Room {rid} 8x10 terrain tiles exact match vs ASM",
                strip_overlay_bits(cr.tiles),
                strip_overlay_bits(ar.tiles),
            )
            rec.exact(
                f"Floor 4 Room {rid} fog-of-war dark_rows exact match vs ASM",
                cr.dark_rows,
                ar.dark_rows,
            )

        bfs_ok, bfs_detail = check_bfs_connected(c_snap)
        rec.invariant("Floor 4 BFS room graph connectivity", bfs_ok, bfs_detail)
        d4, s4 = c.capture_screen(out_dir / "05_dungeon_monster_dark_f4.png")
        rec.smoke("Dark Floor 4 rendered non-blank", s4 >= 3, f"shades={s4}, hash={d4}")
    rec.clear_repro_context()


def scenario_3_multiroom_floor6_oracle_diff(
    layout: th.GameModelLayout,
    seed: int,
    out_dir: Path,
    rec: th.CheckRecorder,
) -> None:
    seed_f6 = canonical_lcg_seed(seed ^ 0x05A5)
    print(f"\n=== Scenario 3: Multi-Room Floor 6 Differential Oracle (ASM vs C, seed=0x{seed_f6:04X}) ===")
    repro_cmd = f"python tools/verify_c_step3_2.py --seed 0x{seed:04X}"
    with th.RomSession(th.ASM_ROM_PATH, "ASM_F6") as asm, th.RomSession(th.C_ROM_PATH, "C_F6") as c:
        rec.set_repro_context(sessions=(asm, c), seed=seed_f6, repro_cmd=repro_cmd)
        a_snap = enter_asm_dungeon(asm, quest_type=1, floor=6, seed=seed_f6)
        c_snap = enter_c_dungeon(c, layout, quest_type=1, floor=6, seed=seed_f6)

        rec.exact_match(
            "Floor 6 metadata (rooms, lit, xform, tiers, start/stairs, spawn)",
            a_snap,
            c_snap,
            (
                "room_count", "is_dark_floor", "floor_transform",
                "layout_tier", "spawn_tier", "max_floor",
                "start_room", "stairs_room", "player_row", "player_col",
            ),
        )
        rec.invariant("Floor 6 has >= 3 connected rooms", c_snap.room_count >= 3, f"rooms={c_snap.room_count}")
        rec.exact("Floor 6 8x8 floor_grid exact match vs ASM", c_snap.floor_grid, a_snap.floor_grid)

        for idx in range(min(a_snap.room_count, c_snap.room_count)):
            ar, cr = a_snap.rooms[idx], c_snap.rooms[idx]
            rid = idx + 1
            rec.exact(
                f"Floor 6 Room {rid} header (template, flip, open/secret exits) vs ASM",
                (cr.template_id, cr.flip_flags, cr.open_exits, cr.secret_exits),
                (ar.template_id, ar.flip_flags, ar.open_exits, ar.secret_exits),
            )
            rec.exact(
                f"Floor 6 Room {rid} 8x10 geometry & chest-placement mask exact match vs ASM",
                strip_overlay_bits(cr.tiles),
                strip_overlay_bits(ar.tiles),
            )

        bfs_ok, bfs_detail = check_bfs_connected(c_snap)
        rec.invariant("Floor 6 BFS room graph connectivity", bfs_ok, bfs_detail)
        c_ov = [x for x in c_snap.overlay_items if x]
        a_ov = [x for x in a_snap.overlay_items if x]
        rec.invariant(
            "Floor 6 chest/overlay count matches ASM (item-pool ID parity deferred to Step 3.4)",
            len(c_ov) == len(a_ov),
            f"ASM_overlays={[hex(x) for x in a_ov]}, C_overlays={[hex(x) for x in c_ov]}",
        )
        d6, s6 = c.capture_screen(out_dir / "06_dungeon_monster_f6.png")
        rec.smoke("Floor 6 rendered non-blank", s6 >= 3, f"shades={s6}, hash={d6}")
    rec.clear_repro_context()


def main() -> int:
    parser = argparse.ArgumentParser(description="Emulator integration & oracle tests for Step 3.2 Dungeon Engine.")
    parser.add_argument("--seed", type=parse_seed, default=0x0777, help="uint16 RNG seed (default: 0x0777)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    seed = canonical_lcg_seed(args.seed)
    layout = th.GameModelLayout.load()
    print(
        f"Resolved _g_game=0x{layout.base_addr:04X} via _g_model_layout v{layout.version} "
        f"(sizeof(GameModel)={layout.struct_size}B, {len(layout.offsets)} fields, room_stride={layout.room_stride}B)"
    )

    rec = th.CheckRecorder("step3_2_dungeon")
    scenario_1_c_entry_determinism_and_themes(layout, seed, args.out, rec)
    scenario_2_dark_floor4_oracle_diff(layout, seed, args.out, rec)
    scenario_3_multiroom_floor6_oracle_diff(layout, seed, args.out, rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
