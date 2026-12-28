#!/usr/bin/env python3
"""Emulator Integration & Differential Oracle Verification for Step 3.2 (Dungeon Engine).

Clearly distinguishes 5 assertion tiers in all reports:
  - [EQUIV]     : cross-implementation equivalence (C ROM vs. untouched `src/game.gb`)
  - [REPRO]     : same-seed reproducibility (independent repeat run on the same build)
  - [EXACT]     : single-build exact scene/theme/state checks
  - [INVARIANT] : BFS room connectivity, bounds, chest count (pool ID parity deferred to Step 3.4)
  - [SMOKE]     : rendered viewport liveness (>= 3 distinct shades)

Modes:
  - Default (fast curated regression matrix):
      * Scenario 1: C dungeon entry, same-seed REPRO, START->Guild, and all 4 quest themes
      * Scenario 2: 6 curated ASM-vs-C differential configurations spanning all 4 quests,
        levels 1 & 4, lit & dark floors, 2..8 rooms, exposed gold ($10), Fairy Cage ($22)
        + Key ($14), Orb bonus chest ($87), warp pairs ($20), and final-floor $07 override
  - Optional seeded stress mode (`--stress N`):
      * Deterministically generates `N` additional `(quest, level, floor, seed)` differential
        cases across quests 1..4, levels 1..10, and floors 1..max_floor.

On any failure, writes a complete replayable reproduction bundle (chronological event_log,
ROM SHA-256 hashes, git commit ID, seed, state diff, paired PyBoy `.state` files, and
screenshots) under `scratch/test_failures/step3_2_dungeon/`.

Usage:
    python tools/verify_c_step3_2.py [--seed 0x0777] [--stress 0] [--out scratch/c_step3_2_screens]
"""

from __future__ import annotations

import argparse
import random
import sys
from collections import deque
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_harness as th  # noqa: E402

DEFAULT_OUT = th.REPO_ROOT / "scratch" / "c_step3_2_screens"

# Navigation steps from Guild (cursor=0 Quest) to Quest Select icon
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

MAX_FLOORS_BY_LEVEL = (8, 12, 15, 18, 24, 29, 35, 39, 39, 39)


@dataclass(frozen=True)
class DiffCase:
    name: str
    quest_type: int
    quest_level: int
    floor: int
    seed: int
    shot_name: str | None = None
    expect_dark: bool | None = None
    expect_tile: int | None = None
    expect_overlay: int | None = None
    expect_final_floor: bool = False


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
    quest_level: int = 1,
) -> th.DungeonSnapshot:
    """Drive C ROM from boot to Item Loadout, set level/floor/RNG seed, then enter SCENE_DUNGEON."""
    th.boot_c_to_guild(session, layout)
    session.tap("a", 6, 25)
    session.replay(QUEST_MAP_STEPS[quest_type])
    session.replay([
        ("a", 6, 20),  # Lock quest
        ("a", 6, 25),  # Lock level 1 -> Confirm
        ("a", 6, 25),  # Confirm OK -> CharSheet
        ("a", 6, 25),  # CharSheet -> Item Loadout
        ("wait", 240), # Wait for 4 items to reveal
    ])
    if quest_level != 1:
        session.write_u8(layout.addr("quest.quest_level"), quest_level)
    session.write_u8(layout.addr("current_floor"), floor)
    # Zero the 32-byte depleting item pool so floor gen deterministically reloads the
    # exact quest_type/quest_level table from Bank 2 $6D4E (matching NATIVE_C and ASM).
    session.write_bytes(layout.addr("dungeon.item_pool"), bytes(32))
    th.seed_c_rng(session, layout, seed, reason="pre-window floor generation seed")
    session.tap("a", 6, 2)
    # Strictly wait for dungeon_generate_floor() + dungeon_view_enter() (LCD off -> on)
    # to settle on SCENE_DUNGEON (10); fail loudly on timeout.
    th.wait_c_ready(
        session,
        layout,
        acceptable_scenes=(10,),
        acceptable_substates=(0,),
        min_ticks=2,
        max_frames=240,
        settle_frames=2,
        label=f"enter_c_dungeon(q={quest_type},lvl={quest_level},f={floor})",
    )
    return th.extract_c_dungeon_state(session, layout)


def enter_asm_dungeon(
    session: th.RomSession,
    quest_type: int,
    floor: int,
    seed: int,
    quest_level: int = 1,
) -> th.DungeonSnapshot:
    """Drive untouched ASM ROM (`src/game.gb`) to dungeon generation hook point (c008==8,
    c421==0), set level, BCD floor & WRAM RNG ($C011-$C012), and let Call_000_2298 execute.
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
    session.tick(196)
    if quest_level != 1:
        session.write_u8(0xC102, quest_level)
    bcd_floor = ((floor // 10) << 4) | (floor % 10)
    session.write_u8(0xC104, bcd_floor)
    # Zero WRAM $C190-$C1AF item pool so Call_001_75a8 deterministically reloads the
    # exact quest_type/quest_level table from Bank 2 $6D4E (matching GB_C and NATIVE_C).
    session.write_bytes(0xC190, bytes(32))
    th.seed_asm_rng(session, seed, reason="pre-window floor generation seed")
    session.tick(55)
    if session.read_u8(0xC421) == 0:
        raise th.ReadinessTimeoutError(
            f"ASM enter_asm_dungeon(q={quest_type},lvl={quest_level},f={floor}) "
            f"did not populate room_count ($C421=0, $C008=0x{session.read_u8(0xC008):02X}, "
            f"$C009=0x{session.read_u8(0xC009):02X}, $C125=0x{session.read_u8(0xC125):02X})",
            diagnostics={
                "c421": session.read_u8(0xC421),
                "c008": session.read_u8(0xC008),
                "c009": session.read_u8(0xC009),
                "c125": session.read_u8(0xC125),
            },
        )
    return th.extract_asm_dungeon_state(session)


def strip_overlay_bits(tiles: tuple[tuple[int, ...], ...]) -> tuple[tuple[int, ...], ...]:
    """Replace overlay tiles (bit 7 set) with a canonical marker (0xFE) for geometry-only comparison."""
    return tuple(
        tuple(0xFE if (v & 0x80) else v for v in row)
        for row in tiles
    )


def any_room_has_tile(snap: th.DungeonSnapshot, tile_id: int) -> bool:
    return any(tile_id in row for rm in snap.rooms for row in rm.tiles)


def run_diff_case(
    case: DiffCase,
    layout: th.GameModelLayout,
    out_dir: Path,
    rec: th.CheckRecorder,
    repro_cmd: str,
    verbose_rooms: bool = True,
) -> None:
    """Run one full ASM-vs-C differential floor generation case with automatic repro capture."""
    with th.RomSession(th.ASM_ROM_PATH, f"ASM_{case.name}") as asm, th.RomSession(
        th.C_ROM_PATH, f"C_{case.name}"
    ) as c:
        rec.set_repro_context(sessions=(asm, c), seed=case.seed, repro_cmd=repro_cmd)
        a_snap = enter_asm_dungeon(asm, case.quest_type, case.floor, case.seed, case.quest_level)
        c_snap = enter_c_dungeon(c, layout, case.quest_type, case.floor, case.seed, case.quest_level)

        rec.equiv_match(
            f"{case.name} metadata",
            a_snap,
            c_snap,
            (
                "room_count", "is_dark_floor", "floor_transform",
                "layout_tier", "spawn_tier", "max_floor",
                "start_room", "stairs_room", "warp_a_room", "warp_b_room",
                "player_row", "player_col",
            ),
        )
        rec.equiv(f"{case.name} 8x8 floor_grid", c_snap.floor_grid, a_snap.floor_grid)

        if verbose_rooms:
            for idx in range(min(a_snap.room_count, c_snap.room_count)):
                ar, cr = a_snap.rooms[idx], c_snap.rooms[idx]
                rid = idx + 1
                rec.equiv(
                    f"{case.name} R{rid} header (tpl, flip, open/secret exits)",
                    (cr.template_id, cr.flip_flags, cr.open_exits, cr.secret_exits),
                    (ar.template_id, ar.flip_flags, ar.open_exits, ar.secret_exits),
                )
                rec.equiv(
                    f"{case.name} R{rid} 8x10 terrain & overlay mask",
                    strip_overlay_bits(cr.tiles),
                    strip_overlay_bits(ar.tiles),
                )
                rec.equiv(f"{case.name} R{rid} dark_rows", cr.dark_rows, ar.dark_rows)
        else:
            # Compact aggregated room checks for stress runs (still fails with full per-room diff!)
            c_hdrs = [(r.template_id, r.flip_flags, r.open_exits, r.secret_exits) for r in c_snap.rooms]
            a_hdrs = [(r.template_id, r.flip_flags, r.open_exits, r.secret_exits) for r in a_snap.rooms]
            c_geom = [strip_overlay_bits(r.tiles) for r in c_snap.rooms]
            a_geom = [strip_overlay_bits(r.tiles) for r in a_snap.rooms]
            c_dark = [r.dark_rows for r in c_snap.rooms]
            a_dark = [r.dark_rows for r in a_snap.rooms]
            rec.equiv(f"{case.name} all {c_snap.room_count} room headers", c_hdrs, a_hdrs)
            rec.equiv(f"{case.name} all {c_snap.room_count} room 8x10 geometries", c_geom, a_geom)
            rec.equiv(f"{case.name} all {c_snap.room_count} room dark_rows", c_dark, a_dark)

        if case.expect_dark is not None:
            rec.exact(f"{case.name} dark_floor={int(case.expect_dark)}", c_snap.is_dark_floor, int(case.expect_dark))
        if case.expect_tile is not None:
            c_has = any_room_has_tile(c_snap, case.expect_tile)
            a_has = any_room_has_tile(a_snap, case.expect_tile)
            rec.equiv(
                f"{case.name} feature tile 0x{case.expect_tile:02X} present in ASM & C",
                (c_has, a_has),
                (True, True),
            )
        if case.expect_overlay is not None:
            c_has_ov = case.expect_overlay in c_snap.overlay_items
            a_has_ov = case.expect_overlay in a_snap.overlay_items
            rec.equiv(
                f"{case.name} guaranteed overlay 0x{case.expect_overlay:02X} present in ASM & C",
                (c_has_ov, a_has_ov),
                (True, True),
            )
        if 1 <= c_snap.warp_a_room <= c_snap.room_count and 1 <= c_snap.warp_b_room <= c_snap.room_count:
            c_wa = any(0x20 in row for row in c_snap.rooms[c_snap.warp_a_room - 1].tiles)
            c_wb = any(0x20 in row for row in c_snap.rooms[c_snap.warp_b_room - 1].tiles)
            a_wa = any(0x20 in row for row in a_snap.rooms[a_snap.warp_a_room - 1].tiles)
            a_wb = any(0x20 in row for row in a_snap.rooms[a_snap.warp_b_room - 1].tiles)
            rec.equiv(
                f"{case.name} warp pair ({c_snap.warp_a_room},{c_snap.warp_b_room}) tile 0x20 parity",
                (c_wa, c_wb),
                (a_wa, a_wb),
            )
        if case.expect_final_floor:
            rec.equiv(
                f"{case.name} final-floor template $07 & no stairs $10",
                (all(r.template_id == 0x07 for r in c_snap.rooms), any_room_has_tile(c_snap, 0x10)),
                (all(r.template_id == 0x07 for r in a_snap.rooms), any_room_has_tile(a_snap, 0x10)),
            )

        bfs_ok, bfs_detail = check_bfs_connected(c_snap)
        rec.invariant(f"{case.name} BFS room graph connectivity", bfs_ok, bfs_detail)

        c_ov = [x for x in c_snap.overlay_items if x]
        a_ov = [x for x in a_snap.overlay_items if x]
        rec.invariant(
            f"{case.name} overlay count matches ASM (chest pool IDs deferred to Step 3.4)",
            len(c_ov) == len(a_ov),
            f"ASM={[hex(x) for x in a_ov]}, C={[hex(x) for x in c_ov]}",
        )

        if case.shot_name is not None:
            digest, shades = c.capture_screen(out_dir / case.shot_name)
            rec.smoke(f"{case.name} rendered non-blank", shades >= 3, f"shades={shades}, hash={digest}")
    rec.clear_repro_context()


def scenario_1_c_entry_repro_and_themes(
    layout: th.GameModelLayout,
    seed: int,
    out_dir: Path,
    rec: th.CheckRecorder,
) -> None:
    print(f"\n=== Scenario 1: C Dungeon Entry, Same-Seed Reproducibility & 4 Themes (seed=0x{seed:04X}) ===")
    repro_cmd = f"python tools/verify_c_step3_2.py --seed 0x{seed:04X}"

    with th.RomSession(th.C_ROM_PATH, "C_run1") as c1:
        rec.set_repro_context(sessions=(c1,), seed=seed, repro_cmd=repro_cmd)
        snap1 = enter_c_dungeon(c1, layout, quest_type=1, floor=1, seed=seed)
        rec.exact("C entered SCENE_DUNGEON (10)", c1.read_u8(layout.addr("scene")), 10, "DUNGEON")
        d1, s1 = c1.capture_screen(out_dir / "01_dungeon_monster_b1f.png")
        rec.smoke("Monster B1F rendered non-blank", s1 >= 3, f"shades={s1}, hash={d1}")

        turns_before = c1.read_u16_le(layout.addr("dungeon.turn_count"))
        c1.tap("start", 6, 20)
        rec.exact("START enters SUBSTATE_PAUSE_MENU (7)", c1.read_u8(layout.addr("combat.substate")), 7, "PAUSE_MENU")
        rec.exact("START keeps SCENE_DUNGEON (10)", c1.read_u8(layout.addr("scene")), 10, "DUNGEON")
        c1.tap("b", 6, 20)
        rec.exact("B exits Pause Menu -> SUBSTATE_EXPLORE (0)", c1.read_u8(layout.addr("combat.substate")), 0, "EXPLORE")
        rec.exact("Pause open+close consumes 0 turns", c1.read_u16_le(layout.addr("dungeon.turn_count")), turns_before)

        # Navigate Pause -> Retire (option 3) and confirm with START+A+B -> SCENE_TITLE (0)
        c1.tap("start", 6, 15)
        for _ in range(3):
            c1.tap("down", 6, 10)
        c1.button_press("start")
        c1.button_press("a")
        c1.button_press("b")
        c1.tick(8)
        c1.button_release("b")
        c1.button_release("a")
        c1.button_release("start")
        c1.tick(20)
        rec.exact("Pause Retire (START+A+B) exits -> SCENE_TITLE (0)", c1.read_u8(layout.addr("scene")), 0, "TITLE")

    with th.RomSession(th.C_ROM_PATH, "C_run2") as c2:
        rec.set_repro_context(sessions=(c2,), seed=seed, repro_cmd=repro_cmd)
        snap2 = enter_c_dungeon(c2, layout, quest_type=1, floor=1, seed=seed)
        rec.repro(
            f"C Monster B1F reproducible for seed 0x{seed:04X}",
            snap1,
            snap2,
            f"rooms={snap1.room_count}, tpl={snap1.rooms[0].template_id}, pos=({snap1.player_row},{snap1.player_col})",
        )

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


def scenario_2_curated_differential_matrix(
    layout: th.GameModelLayout,
    seed: int,
    out_dir: Path,
    rec: th.CheckRecorder,
) -> None:
    print(f"\n=== Scenario 2: Curated Differential Matrix vs. ASM Oracle (base seed=0x{seed:04X}) ===")
    repro_cmd = f"python tools/verify_c_step3_2.py --seed 0x{seed:04X}"
    curated = [
        DiffCase(
            name="Monster_L1_F4_Dark",
            quest_type=1, quest_level=1, floor=4,
            seed=canonical_lcg_seed(seed),
            shot_name="05_dungeon_monster_dark_f4.png",
            expect_dark=True,
        ),
        DiffCase(
            name="Gold_L1_F3_GoldPile",
            quest_type=2, quest_level=1, floor=3,
            seed=canonical_lcg_seed(seed ^ 0x0333),
            expect_dark=False,
            expect_overlay=0x10, # Exposed gold pile
        ),
        DiffCase(
            name="Fairy_L1_F3_CageKey",
            quest_type=4, quest_level=1, floor=3,
            seed=canonical_lcg_seed(seed ^ 0x0444),
            expect_dark=False,
            expect_tile=0x22,    # Fairy Cage
            expect_overlay=0x14, # Exposed Fairy Key
        ),
        DiffCase(
            name="Orb_L1_F6_MultiRoom",
            quest_type=3, quest_level=1, floor=6,
            seed=canonical_lcg_seed(seed ^ 0x05A5),
            shot_name="06_dungeon_orb_f6.png",
            expect_dark=False,
            expect_overlay=0x87, # Closed Orb chest
        ),
        DiffCase(
            name="Monster_L4_F5_MidLevel",
            quest_type=1, quest_level=4, floor=5,
            seed=canonical_lcg_seed(seed ^ 0x0888),
        ),
        DiffCase(
            name="Monster_L1_F8_Final8Room",
            quest_type=1, quest_level=1, floor=8,
            seed=canonical_lcg_seed(seed ^ 0x0666),
            expect_final_floor=True,
        ),
    ]
    for case in curated:
        run_diff_case(case, layout, out_dir, rec, repro_cmd, verbose_rooms=False)


def scenario_3_seeded_stress_matrix(
    layout: th.GameModelLayout,
    seed: int,
    stress_count: int,
    out_dir: Path,
    rec: th.CheckRecorder,
) -> None:
    print(f"\n=== Scenario 3: Seeded Differential Stress Mode (N={stress_count}, seed=0x{seed:04X}) ===")
    rng = random.Random(seed)
    repro_cmd = f"python tools/verify_c_step3_2.py --seed 0x{seed:04X} --stress {stress_count}"
    for i in range(stress_count):
        q = (i % 4) + 1
        lvl = rng.choice((1, 2, 4, 6, 8, 10))
        max_fl = MAX_FLOORS_BY_LEVEL[lvl - 1]
        if i % 5 == 0:
            fl = 4 # Guarantee dark-floor coverage
        elif i % 5 == 4:
            fl = max_fl # Guarantee final-floor coverage
        else:
            fl = rng.randint(1, max_fl)
        case_seed = rng.randrange(0, 0x11D7)
        case = DiffCase(
            name=f"Stress{i+1:02d}_Q{q}_L{lvl}_F{fl}_S{case_seed:04X}",
            quest_type=q,
            quest_level=lvl,
            floor=fl,
            seed=case_seed,
            expect_final_floor=(fl == max_fl),
        )
        run_diff_case(case, layout, out_dir, rec, repro_cmd, verbose_rooms=False)


def main() -> int:
    parser = argparse.ArgumentParser(description="Emulator integration & differential oracle tests for Step 3.2.")
    parser.add_argument("--seed", type=parse_seed, default=0x0777, help="uint16 RNG seed (default: 0x0777)")
    parser.add_argument("--stress", type=int, default=0, help="Run N additional seeded ASM-vs-C differential stress cases")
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
    scenario_1_c_entry_repro_and_themes(layout, seed, args.out, rec)
    scenario_2_curated_differential_matrix(layout, seed, args.out, rec)
    if args.stress > 0:
        scenario_3_seeded_stress_matrix(layout, seed, args.stress, args.out, rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
