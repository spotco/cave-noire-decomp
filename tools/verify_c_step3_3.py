#!/usr/bin/env python3
"""Emulator Integration & Differential Verification for Step 3.3 (Player & World Interaction).

Exercises the compiled GBDK ROM (`c_src/cave_noire_c.gb`) and untouched ASM oracle
(`src/game.gb`) across:
  1. [EQUIV]     Differential ASM-vs-C movement, wall-bump facing & collision,
                 cross-room open-corridor transition, and stairs floor descent
  2. [EXACT/INV] C dark-floor 3x3 fog-of-war reveals on movement
  3. [EXACT]     C secret passage '?' proximity warning, bidirectional carving,
                 cursor clearance, and walking through into the neighbor room
  4. [EXACT]     C warp tile ($20) paired-room round-trip teleportation
  5. [EXACT]     C terrain hazards (hole 4-HP drop + descent, lava instant death)
                 and exit door ($11) quest-clear -> return to Guild
  6. [REPRO/SMK] Same-seed deterministic multi-step action-sequence replay &
                 non-blank viewport rendering

On any failure, automatically writes a replayable failure bundle under
`scratch/test_failures/step3_3_player_world/`.

Usage:
    python tools/verify_c_step3_3.py [--seed 0x1991] [--out scratch/c_step3_3_screens]
"""

from __future__ import annotations

import argparse
import sys
from collections import deque
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402

DEFAULT_OUT = th.REPO_ROOT / "scratch" / "c_step3_3_screens"

# Mirror of Bank 0 $2D8B terrain class table (42 entries)
TERRAIN_CLASS = (
    0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x80,
    0x80, 0x00, 0x80, 0x80, 0x80, 0x80, 0x05, 0x04,
    0x07, 0x08, 0x80, 0x01, 0x80, 0x00, 0x00, 0x00,
    0x80, 0x02, 0x02, 0x02, 0x80, 0x0D, 0x05, 0x03,
    0x0B, 0x00, 0x0C, 0x0D, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00,
)

# PlayerFacing order matching Bank 0 $C510 / $368E
DIRS = (
    (0, "right", 0, 1),
    (1, "left", 0, -1),
    (2, "up", -1, 0),
    (3, "down", 1, 0),
)

# WorldEvent constants matching c_src/game_model.h
EV_MOVED = 1
EV_ROOM_CHANGED = 2
EV_BLOCKED = 3
EV_SECRET_OPENED = 4
EV_WARPED = 5
EV_STAIRS_DESCENDED = 6
EV_HOLE_FELL = 7
EV_LAVA_DEATH = 8
EV_QUEST_CLEARED = 10
EV_RETURNED_TO_GUILD = 12

WARN_SECRET_NEAR = 0x01
RUN_ACTIVE = 0
RUN_GAME_OVER = 1
RUN_CLEARED = 2


def is_safe_walkable(snap: th.DungeonSnapshot, room_id: int, r: int, c: int) -> bool:
    """True if (room_id, r, c) is walkable and free of lethal/drop hazards or closed chests."""
    rm = snap.rooms[room_id - 1]
    raw = rm.tiles[r][c]
    if raw & 0x80:
        slot = raw & 0x7F
        ov = snap.overlay_items[slot] if slot < len(snap.overlay_items) else 0
        return (ov & 0x80) == 0
    if raw in (0x0E, 0x19, 0x1A, 0x1B, 0x1E):
        return False
    tclass = TERRAIN_CLASS[raw] if raw < len(TERRAIN_CLASS) else 0x00
    return (tclass & 0x80) == 0


def is_solid_wall(snap: th.DungeonSnapshot, room_id: int, r: int, c: int) -> bool:
    rm = snap.rooms[room_id - 1]
    raw = rm.tiles[r][c]
    if raw & 0x80:
        slot = raw & 0x7F
        ov = snap.overlay_items[slot] if slot < len(snap.overlay_items) else 0
        return (ov & 0x80) != 0
    if raw == 0x1E:
        return False  # Exact Bank 0 $2D8B: $1E is class 0x05 (continuation hole), not a solid wall!
    tclass = TERRAIN_CLASS[raw] if raw < len(TERRAIN_CLASS) else 0x00
    return (tclass & 0x80) != 0


def step_coord(
    snap: th.DungeonSnapshot, room_id: int, r: int, c: int, dr: int, dc: int
) -> tuple[int, int, int] | None:
    rm = snap.rooms[room_id - 1]
    gr = rm.grid_row * 8 + r + dr
    gc = rm.grid_col * 10 + c + dc
    if not (0 <= gr < 64 and 0 <= gc < 80):
        return None
    dest_room = snap.floor_grid[(gr // 8) * 8 + (gc // 10)]
    if not (1 <= dest_room <= snap.room_count):
        return None
    return (dest_room, gr % 8, gc % 10)


def bfs_path(
    snap: th.DungeonSnapshot,
    goal_pred: Callable[[int, int, int], bool],
    avoid_cells: set[tuple[int, int, int]] | None = None,
) -> list[str] | None:
    """Find shortest safe walkable button sequence from player's current cell to `goal_pred`."""
    start = (snap.active_room, snap.player_row, snap.player_col)
    if goal_pred(*start):
        return []
    blocked = avoid_cells or set()
    q: deque[tuple[int, int, int]] = deque([start])
    parent: dict[tuple[int, int, int], tuple[tuple[int, int, int], str]] = {}

    while q:
        cur = q.popleft()
        rm_id, r, c = cur
        for _, btn, dr, dc in DIRS:
            nxt = step_coord(snap, rm_id, r, c, dr, dc)
            if nxt is None or nxt in parent or nxt == start or nxt in blocked:
                continue
            if not is_safe_walkable(snap, *nxt):
                continue
            parent[nxt] = (cur, btn)
            if goal_pred(*nxt):
                path: list[str] = []
                node = nxt
                while node != start:
                    prev, b = parent[node]
                    path.append(b)
                    node = prev
                path.reverse()
                return path
            q.append(nxt)
    return None


def wait_c_ready(
    session: th.RomSession,
    layout: th.GameModelLayout,
    min_ticks: int = 3,
    acceptable_scenes: tuple[int, ...] = (10,),
    acceptable_substates: tuple[int, ...] | None = None,
    label: str = "",
) -> tuple[int, int]:
    """Strict wrapper around `th.wait_c_ready()` that raises ReadinessTimeoutError on timeout."""
    return th.wait_c_ready(
        session,
        layout,
        acceptable_scenes=acceptable_scenes,
        acceptable_substates=acceptable_substates,
        min_ticks=min_ticks,
        label=label,
    )


def tap_c(
    session: th.RomSession,
    layout: th.GameModelLayout,
    btn: str,
    acceptable_scenes: tuple[int, ...] = (10,),
    acceptable_substates: tuple[int, ...] | None = None,
    label: str = "",
) -> tuple[int, int]:
    return th.tap_c(
        session,
        layout,
        btn,
        acceptable_scenes=acceptable_scenes,
        acceptable_substates=acceptable_substates,
        label=label or f"tap_c({btn})",
    )


def wait_asm_idle(
    session: th.RomSession,
    max_frames: int = 180,
    acceptable_states: tuple[int, ...] = (1,),
    label: str = "",
) -> int:
    """Strict wrapper around `th.wait_asm_ready()` that raises ReadinessTimeoutError on timeout."""
    return th.wait_asm_ready(
        session,
        acceptable_states=acceptable_states,
        max_frames=max_frames,
        label=label or "wait_asm_idle",
    )


def tap_asm(
    session: th.RomSession,
    btn: str,
    max_wait: int = 180,
    acceptable_states: tuple[int, ...] = (1,),
    label: str = "",
) -> int:
    return th.tap_asm(
        session,
        btn,
        acceptable_states=acceptable_states,
        max_wait=max_wait,
        label=label or f"tap_asm({btn})",
    )


def read_asm_monster_cells(session: th.RomSession) -> set[tuple[int, int, int]]:
    """Read live ASM monster coordinates from $C5C0 (36 x 16-byte slots) via shared extractor."""
    return {(m.room_id, m.row, m.col) for m in th.extract_asm_monsters(session)}


def find_adjacent_wall_dir(snap: th.DungeonSnapshot) -> tuple[int, str] | None:
    for facing, btn, dr, dc in DIRS:
        nxt = step_coord(snap, snap.active_room, snap.player_row, snap.player_col, dr, dc)
        if nxt is None or is_solid_wall(snap, *nxt):
            # Also ensure it's NOT a secret passage cursor
            rm = snap.rooms[snap.active_room - 1]
            if nxt is not None and nxt[0] == snap.active_room:
                if any(
                    rm.secret_cursor_row[d] == nxt[1] and rm.secret_cursor_col[d] == nxt[2]
                    for d in range(4)
                ):
                    continue
            return (facing, btn)
    return None


def scenario_1_asm_vs_c_diff(
    layout: th.GameModelLayout, seed: int, out_dir: Path, rec: th.CheckRecorder, repro_cmd: str
) -> None:
    print("\n=== Scenario 1: Differential ASM-vs-C Movement, Room Crossing & Stairs Descent ===")
    # Use a curated open-corridor, monster-free multi-room seed (0x0C00) so Scenario 1
    # deterministically exercises in-room movement, wall-bump facing/collision,
    # open-corridor room crossing, and stairs descent in BOTH ASM & C regardless of --seed.
    lcg_seed = 0x0C00
    _ = seed

    with rec.scenario("s1_asm_vs_c_movement_rooms_stairs", mandatory=True, min_assertions=8):
        with th.RomSession(th.ASM_ROM_PATH, "ASM_s33_diff") as asm, th.RomSession(
            th.C_ROM_PATH, "C_s33_diff"
        ) as c:
            rec.set_repro_context(sessions=(asm, c), seed=lcg_seed, repro_cmd=repro_cmd)

            # Quest 1 Lv1 Floor 2 guarantees multi-room layout (room_count >= 2) + stairs ($10) -> Floor 3
            a0 = s32.enter_asm_dungeon(asm, quest_type=1, floor=2, seed=lcg_seed, quest_level=1)
            wait_asm_idle(asm, 120, label="s1_initial_idle")
            a0 = th.extract_asm_dungeon_state(asm)
            c0 = s32.enter_c_dungeon(c, layout, quest_type=1, floor=2, seed=lcg_seed, quest_level=1)

            rec.equiv_match(
                "spawn state parity (room, row, col, facing)",
                a0,
                c0,
                ("active_room", "player_row", "player_col", "player_facing", "floor", "room_count"),
            )

            # 1a. Find a safe path from start to a cell adjacent to a solid wall, bump it!
            monster_cells = read_asm_monster_cells(asm)
            path_to_wall = bfs_path(
                c0,
                lambda rid, r, c: rid == c0.active_room and any(
                    (nxt := step_coord(c0, rid, r, c, dr, dc)) is not None
                    and nxt[0] == rid
                    and is_solid_wall(c0, *nxt)
                    and not any(
                        c0.rooms[rid - 1].secret_cursor_row[d] == nxt[1]
                        and c0.rooms[rid - 1].secret_cursor_col[d] == nxt[2]
                        for d in range(4)
                    )
                    for _, _, dr, dc in DIRS
                ),
                avoid_cells=monster_cells,
            )
            rec.require_fixture(path_to_wall is not None, "path_to_wall", "no safe path to solid wall on seed 0x0C00")
            rec.invariant("found path to solid wall for bump test", True)
            assert path_to_wall is not None
            for btn in path_to_wall:
                tap_asm(asm, btn)
                tap_c(c, layout, btn)
            a_pre = th.extract_asm_dungeon_state(asm)
            c_pre = th.extract_c_dungeon_state(c, layout)
            rec.equiv_match(
                "in-room walk parity before wall bump",
                a_pre,
                c_pre,
                ("active_room", "player_row", "player_col", "player_facing"),
            )

            wall_dir = find_adjacent_wall_dir(c_pre)
            rec.require_fixture(wall_dir is not None, "adjacent_wall_dir", "no solid wall adjacent to player")
            rec.invariant("wall adjacent to player", True)
            assert wall_dir is not None
            exp_facing, wall_btn = wall_dir
            tap_asm(asm, wall_btn)
            tap_c(c, layout, wall_btn)
            a_bump = th.extract_asm_dungeon_state(asm)
            c_bump = th.extract_c_dungeon_state(c, layout)
            rec.equiv_match(
                "wall bump parity (position unchanged, facing updated)",
                a_bump,
                c_bump,
                ("active_room", "player_row", "player_col", "player_facing"),
                expected=(c_pre.active_room, c_pre.player_row, c_pre.player_col, exp_facing),
            )
            rec.exact("C wall bump reports WORLD_EVENT_BLOCKED", c_bump.last_world_event, EV_BLOCKED)

            # 1b. Cross into a neighbor room via an open corridor!
            c_cur = th.extract_c_dungeon_state(c, layout)
            monster_cells = read_asm_monster_cells(asm)
            path_to_neighbor = bfs_path(
                c_cur,
                lambda rid, r, c: rid != c_cur.active_room,
                avoid_cells=monster_cells,
            )
            rec.require_fixture(path_to_neighbor is not None, "path_to_neighbor", "no monster-free path to neighbor room")
            rec.invariant("found monster-free path to neighbor room", True)
            assert path_to_neighbor is not None
            for btn in path_to_neighbor:
                tap_asm(asm, btn)
                tap_c(c, layout, btn)
            a_cross = th.extract_asm_dungeon_state(asm)
            c_cross = th.extract_c_dungeon_state(c, layout)
            rec.equiv_match(
                "cross-room transition parity",
                a_cross,
                c_cross,
                ("active_room", "player_row", "player_col", "player_facing"),
            )
            rec.exact("C room crossing reports WORLD_EVENT_ROOM_CHANGED", c_cross.last_world_event, EV_ROOM_CHANGED)
            _, shades = c.capture_screen(out_dir / "01_c_after_room_cross.png")
            rec.smoke("C viewport non-blank after room transition", shades >= 3, f"shades={shades}")

            # 1c. Walk to stairs ($10) in BOTH ASM & C (no silent fallback to C-only!) and press A to descend.
            c_cur = th.extract_c_dungeon_state(c, layout)
            monster_cells = read_asm_monster_cells(asm)
            path_to_stairs = bfs_path(
                c_cur,
                lambda rid, r, c: c_cur.rooms[rid - 1].tiles[r][c] == 0x10,
                avoid_cells=monster_cells,
            )
            rec.require_fixture(
                path_to_stairs is not None,
                "path_to_stairs_both",
                f"no monster-free path to stairs ($10) on seed 0x{lcg_seed:04X}; monsters={sorted(monster_cells)}",
            )
            assert path_to_stairs is not None
            for btn in path_to_stairs:
                tap_asm(asm, btn)
                tap_c(c, layout, btn)
            a_st = th.extract_asm_dungeon_state(asm)
            c_st = th.extract_c_dungeon_state(c, layout)
            rec.equiv_match(
                "arrival on stairs ($10) parity",
                a_st,
                c_st,
                ("active_room", "player_row", "player_col"),
            )
            asm.tap("a", hold=6, wait=12)
            asm.tick(80)
            wait_asm_idle(asm, 240, label="s1_stairs_descent")
            tap_c(c, layout, "a")
            a_fnext = th.extract_asm_dungeon_state(asm)
            c_fnext = th.extract_c_dungeon_state(c, layout)
            rec.equiv("stairs A-press descends both ASM & C to floor 3", c_fnext.floor, a_fnext.floor, "floor=3")
            rec.exact("C stairs descent reports WORLD_EVENT_STAIRS_DESCENDED", c_fnext.last_world_event, EV_STAIRS_DESCENDED)
            rec.invariant(
                "next floor has valid room geometry after descent",
                1 <= c_fnext.active_room <= c_fnext.room_count and s32.check_bfs_connected(c_fnext)[0],
                f"rooms={c_fnext.room_count}, active={c_fnext.active_room}",
            )

            rec.clear_repro_context()


def scenario_2_dark_fog_reveal(
    layout: th.GameModelLayout, seed: int, out_dir: Path, rec: th.CheckRecorder, repro_cmd: str
) -> None:
    print("\n=== Scenario 2: Dark-Floor 3x3 Fog-of-War Reveal on Movement ===")
    lcg_seed = s32.canonical_lcg_seed(seed)

    with rec.scenario("s2_dark_fog_reveal", mandatory=True, min_assertions=4):
        with th.RomSession(th.C_ROM_PATH, "C_s33_dark") as c:
            rec.set_repro_context(sessions=(c,), seed=lcg_seed, repro_cmd=repro_cmd)
            # Quest 1 Lv1 Floor 4 is a guaranteed dark floor in Bank 2 $725A
            snap0 = s32.enter_c_dungeon(c, layout, quest_type=1, floor=4, seed=lcg_seed, quest_level=1)
            rec.exact("floor 4 is dark floor", snap0.is_dark_floor, 1)

            def dark_count(s: th.DungeonSnapshot) -> int:
                rm = s.rooms[s.active_room - 1]
                return sum(bin(mask).count("1") for mask in rm.dark_rows)

            before_dark = dark_count(snap0)
            # Step 2 walkable tiles within the starting room
            path = bfs_path(
                snap0,
                lambda rid, r, c: rid == snap0.active_room
                and (abs(r - snap0.player_row) + abs(c - snap0.player_col) == 2),
            )
            rec.require_fixture(path is not None, "dark_floor_2step_path", f"no 2-step walkable path on seed 0x{lcg_seed:04X}")
            rec.invariant("found 2-step walkable path on dark floor", True)
            assert path is not None
            for btn in path:
                tap_c(c, layout, btn)
            snap1 = th.extract_c_dungeon_state(c, layout)
            after_dark = dark_count(snap1)
            rec.invariant(
                "movement reveals additional dark tiles",
                after_dark < before_dark,
                f"dark_cells {before_dark} -> {after_dark}",
            )
            rm1 = snap1.rooms[snap1.active_room - 1]
            center_lit = (rm1.dark_rows[snap1.player_row] & (1 << snap1.player_col)) == 0
            rec.exact("player destination cell lit after move", center_lit, True)
            _, shades = c.capture_screen(out_dir / "02_c_dark_reveal.png")
            rec.smoke("dark floor viewport non-blank after reveal", shades >= 3, f"shades={shades}")

            rec.clear_repro_context()


def scenario_3_secret_passage(
    layout: th.GameModelLayout, out_dir: Path, rec: th.CheckRecorder, repro_cmd: str
) -> None:
    print("\n=== Scenario 3: Secret Passage '?' Warning, Bidirectional Carve & Traversal ===")
    # Known deterministic Quest 1 Lv4 floor seed with a directly reachable secret cursor
    chosen_seed = 0x0456

    with rec.scenario("s3_secret_passage", mandatory=True, min_assertions=5):
        with th.RomSession(th.C_ROM_PATH, "C_s33_secret") as c:
            rec.set_repro_context(sessions=(c,), seed=chosen_seed, repro_cmd=repro_cmd)
            s0 = s32.enter_c_dungeon(c, layout, quest_type=1, floor=1, seed=chosen_seed, quest_level=4)

            target_info = None
            for rm in s0.rooms:
                for d in range(4):
                    sr, sc = rm.secret_cursor_row[d], rm.secret_cursor_col[d]
                    if sr == 0x80 or sc == 0x80:
                        continue
                    p = bfs_path(
                        s0,
                        lambda rid, r, c, _rid=rm.room_id, _sr=sr, _sc=sc: rid == _rid
                        and abs(r - _sr) + abs(c - _sc) == 1,
                    )
                    if p is not None:
                        target_info = (rm.room_id, d, sr, sc, p)
                        break
                if target_info is not None:
                    break

            rec.require_fixture(target_info is not None, "secret_cursor_reachable", f"no reachable secret cursor on seed 0x{chosen_seed:04X}")
            assert target_info is not None
            tgt_room, tgt_dir, sr, sc, path = target_info
            for btn in path:
                tap_c(c, layout, btn)

            s_adj = th.extract_c_dungeon_state(c, layout)
            rec.exact(
                "secret proximity '?' warning set adjacent to cursor",
                (s_adj.warning_flags or 0) & WARN_SECRET_NEAR,
                WARN_SECRET_NEAR,
            )

            # Determine direction button from player (player_row, player_col) toward (sr, sc)
            dr = sr - s_adj.player_row
            dc = sc - s_adj.player_col
            bump_btn = next(btn for _, btn, _dr, _dc in DIRS if _dr == dr and _dc == dc)
            tap_c(c, layout, bump_btn)
            s_carved = th.extract_c_dungeon_state(c, layout)

            rec.exact("bumping secret cursor triggers WORLD_EVENT_SECRET_OPENED", s_carved.last_world_event, EV_SECRET_OPENED)
            rm_after = s_carved.rooms[tgt_room - 1]
            rec.exact("carved room cursor cleared to 0x80", rm_after.secret_cursor_row[tgt_dir], 0x80)
            rec.exact("carved room open_exits bit set", (rm_after.open_exits >> tgt_dir) & 1, 1)

            # Walk straight in `bump_btn` until entering the linked neighbor room!
            crossed = False
            for _ in range(5):
                tap_c(c, layout, bump_btn)
                s_walk = th.extract_c_dungeon_state(c, layout)
                if s_walk.active_room != tgt_room:
                    crossed = True
                    break
            rec.exact("walked through newly carved secret passage into neighbor room", crossed, True)
            _, shades = c.capture_screen(out_dir / "03_c_secret_crossed.png")
            rec.smoke("viewport non-blank after secret passage crossing", shades >= 3, f"shades={shades}")

            rec.clear_repro_context()


def scenario_4_warp_roundtrip(
    layout: th.GameModelLayout, out_dir: Path, rec: th.CheckRecorder, repro_cmd: str
) -> None:
    print("\n=== Scenario 4: Paired-Room Warp Tile ($20) Round-Trip ===")
    # Known deterministic Quest 3 Lv4 Floor 1 seed with warp=(1,2) and walkable path to $20
    warp_seed = 0x0101

    with rec.scenario("s4_warp_roundtrip", mandatory=True, min_assertions=5):
        with th.RomSession(th.C_ROM_PATH, "C_s33_warp") as c:
            rec.set_repro_context(sessions=(c,), seed=warp_seed, repro_cmd=repro_cmd)
            s0 = s32.enter_c_dungeon(c, layout, quest_type=3, floor=1, seed=warp_seed, quest_level=4)
            rec.invariant(
                "floor has valid warp pair",
                1 <= s0.warp_a_room <= s0.room_count and 1 <= s0.warp_b_room <= s0.room_count,
                f"warp=({s0.warp_a_room}, {s0.warp_b_room})",
            )

            # Pre-window fixture: clear monsters so this terrain-only warp test walks to $20
            # without triggering auto-target lock-on or destination-tile monster occupancy blocking.
            for slot in range(36):
                c.write_u8(layout.monster_field_addr(slot, "class_id"), 0)

            path_to_warp = bfs_path(s0, lambda rid, r, c: s0.rooms[rid - 1].tiles[r][c] == 0x20)
            rec.require_fixture(path_to_warp is not None, "warp_tile_reachable", f"no path to warp tile ($20) on seed 0x{warp_seed:04X}")
            rec.invariant("found walkable path to warp tile ($20)", True)
            assert path_to_warp is not None
            for btn in path_to_warp:
                tap_c(c, layout, btn)
            s_on = th.extract_c_dungeon_state(c, layout)
            src_room = s_on.active_room
            exp_dest = s0.warp_b_room if src_room == s0.warp_a_room else s0.warp_a_room

            tap_c(c, layout, "a")
            s_dst = th.extract_c_dungeon_state(c, layout)
            rec.exact("A on warp teleports to paired room", s_dst.active_room, exp_dest)
            rec.exact("warp reports WORLD_EVENT_WARPED", s_dst.last_world_event, EV_WARPED)
            rec.exact("warp stays on same floor", s_dst.floor, s0.floor)

            tap_c(c, layout, "a")
            s_back = th.extract_c_dungeon_state(c, layout)
            rec.exact("second A on warp returns to original room", s_back.active_room, src_room)
            _, shades = c.capture_screen(out_dir / "04_c_warp_roundtrip.png")
            rec.smoke("viewport non-blank after warp round-trip", shades >= 3, f"shades={shades}")

            rec.clear_repro_context()


def scenario_5_hazards_and_exit_door(
    layout: th.GameModelLayout, seed: int, rec: th.CheckRecorder, repro_cmd: str
) -> None:
    print("\n=== Scenario 5: C Emulator Hazards (Hole, Lava) & Exit Door Quest Clear ===")
    lcg_seed = s32.canonical_lcg_seed(seed)

    with rec.scenario("s5_hazards_and_exit_door", mandatory=True, min_assertions=11):
        # 5a. Hole ($0E): place hole directly right of player (if in bounds, else left), step onto it
        with th.RomSession(th.C_ROM_PATH, "C_s33_hole") as c:
            rec.set_repro_context(sessions=(c,), seed=lcg_seed, repro_cmd=repro_cmd)
            s0 = s32.enter_c_dungeon(c, layout, quest_type=1, floor=1, seed=lcg_seed, quest_level=1)
            idx = s0.active_room - 1
            tbase = layout.room_field_addr(idx, "tiles")
            btn, tr, tc = ("right", s0.player_row, s0.player_col + 1) if s0.player_col < 8 else ("left", s0.player_row, s0.player_col - 1)
            c.write_u8(tbase + tr * 10 + tc, 0x0E)  # TILE_HOLE
            tap_c(c, layout, btn)
            s1 = th.extract_c_dungeon_state(c, layout)
            rec.exact("hole fall reduces HP by 4", s1.hp, s0.hp - 4)
            rec.exact("hole fall descends to floor 2", s1.floor, 2)
            rec.exact("hole fall reports WORLD_EVENT_HOLE_FELL", s1.last_world_event, EV_HOLE_FELL)
            rec.clear_repro_context()

        # 5b. Lava ($19): instant death -> RUN_GAME_OVER -> A returns to SCENE_GUILD
        with th.RomSession(th.C_ROM_PATH, "C_s33_lava") as c:
            rec.set_repro_context(sessions=(c,), seed=lcg_seed, repro_cmd=repro_cmd)
            s0 = s32.enter_c_dungeon(c, layout, quest_type=1, floor=1, seed=lcg_seed, quest_level=1)
            idx = s0.active_room - 1
            tbase = layout.room_field_addr(idx, "tiles")
            btn, tr, tc = ("right", s0.player_row, s0.player_col + 1) if s0.player_col < 8 else ("left", s0.player_row, s0.player_col - 1)
            c.write_u8(tbase + tr * 10 + tc, 0x19)  # TILE_LAVA_A
            tap_c(c, layout, btn)
            s1 = th.extract_c_dungeon_state(c, layout)
            rec.exact("lava zeroes HP", s1.hp, 0)
            rec.exact("lava sets RUN_GAME_OVER", s1.run_outcome, RUN_GAME_OVER)
            rec.exact("lava reports WORLD_EVENT_LAVA_DEATH", s1.last_world_event, EV_LAVA_DEATH)
            tap_c(c, layout, "a", acceptable_scenes=(1,))
            rec.exact("A after Game Over returns to SCENE_GUILD (1)", c.read_u8(layout.addr("scene")), 1)
            rec.clear_repro_context()

        # 5c. Exit door ($11): locked when quest_complete==0, clears run when quest_complete==1 -> Guild
        with th.RomSession(th.C_ROM_PATH, "C_s33_exit") as c:
            rec.set_repro_context(sessions=(c,), seed=lcg_seed, repro_cmd=repro_cmd)
            s0 = s32.enter_c_dungeon(c, layout, quest_type=1, floor=1, seed=lcg_seed, quest_level=1)
            idx = s0.active_room - 1
            tbase = layout.room_field_addr(idx, "tiles")
            c.write_u8(tbase + s0.player_row * 10 + s0.player_col, 0x11)  # TILE_EXIT_DOOR
            # Pressing A on locked Exit Door opens Item Menu (substate 2) without clearing, matching ASM $36D3->$36B9
            tap_c(c, layout, "a", acceptable_substates=(0, 2))
            s_locked = th.extract_c_dungeon_state(c, layout)
            rec.exact("exit door locked when quest_complete==0", s_locked.run_outcome, RUN_ACTIVE)
            rec.exact("A on locked exit door opens Item Menu (substate 2)", c.read_u8(layout.addr("combat.substate")), 2)
            tap_c(c, layout, "b", acceptable_substates=(0,))

            c.write_u8(layout.addr("dungeon.quest_complete"), 1)
            c.write_u8(layout.addr("dungeon.quest_progress"), c.read_u8(layout.addr("quest.quest_target")))
            tap_c(c, layout, "a", acceptable_substates=(0,))
            s_cleared = th.extract_c_dungeon_state(c, layout)
            rec.exact("exit door clears run when quest_complete==1 and quest_progress>=target", s_cleared.run_outcome, RUN_CLEARED)
            rec.exact("exit door reports WORLD_EVENT_QUEST_CLEARED", s_cleared.last_world_event, EV_QUEST_CLEARED)
            # First A opens P6 Result Certificate (~56f fade); second A confirms CONTINUE? YES -> Guild
            c.tap("a", 6, 80)
            tap_c(c, layout, "a", acceptable_scenes=(1,))
            rec.exact("A after Quest Cleared (Certificate YES) returns to SCENE_GUILD (1)", c.read_u8(layout.addr("scene")), 1)
            rec.clear_repro_context()


def scenario_6_deterministic_repro(
    layout: th.GameModelLayout, seed: int, rec: th.CheckRecorder, repro_cmd: str
) -> None:
    print("\n=== Scenario 6: Same-Seed Deterministic Action-Sequence Replay (REPRO) ===")
    lcg_seed = s32.canonical_lcg_seed(seed)
    seq = ["right", "down", "left", "up", "right", "right", "down", "a"]

    def run_once(tag: str) -> tuple[th.DungeonSnapshot, str]:
        with th.RomSession(th.C_ROM_PATH, tag) as c:
            rec.set_repro_context(sessions=(c,), seed=lcg_seed, repro_cmd=repro_cmd)
            s32.enter_c_dungeon(c, layout, quest_type=2, floor=1, seed=lcg_seed, quest_level=1)
            for btn in seq:
                tap_c(c, layout, btn, acceptable_substates=(0, 1, 2))
            snap = th.extract_c_dungeon_state(c, layout)
            shash, _ = c.capture_screen()
            rec.clear_repro_context()
            return snap, shash

    with rec.scenario("s6_deterministic_repro", mandatory=True, min_assertions=2):
        snap1, hash1 = run_once("C_s33_repro_1")
        snap2, hash2 = run_once("C_s33_repro_2")
        rec.repro("identical final DungeonSnapshot across two seeded runs", snap1, snap2)
        rec.repro("identical final framebuffer hash across two seeded runs", hash1, hash2, f"sha={hash1}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Step 3.3 Player & World Interaction.")
    parser.add_argument("--seed", type=s32.parse_seed, default=0x1991, help="uint16 RNG seed (default: 0x1991)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Screenshot output directory")
    args = parser.parse_args()

    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder("step3_3_player_world")
    repro_cmd = f"python tools/verify_c_step3_3.py --seed 0x{args.seed:04X}"

    scenario_1_asm_vs_c_diff(layout, args.seed, args.out, rec, repro_cmd)
    scenario_2_dark_fog_reveal(layout, args.seed, args.out, rec, repro_cmd)
    scenario_3_secret_passage(layout, args.out, rec, repro_cmd)
    scenario_4_warp_roundtrip(layout, args.out, rec, repro_cmd)
    scenario_5_hazards_and_exit_door(layout, args.seed, rec, repro_cmd)
    scenario_6_deterministic_repro(layout, args.seed, rec, repro_cmd)

    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
