#!/usr/bin/env python3
"""Read-Only Perfect-Information AI Player for Cave Noire (Item 4).

Design & Non-Negotiable Contracts:
  1. Strictly Read-Only Observation (`AiObservation`):
     - `observe_paired_session(sess)` reads ONLY from `sess.c` (`GB_C_DET`)
       via `GameModelLayout` (`read_u8`/`read_u16_le`).
     - NEVER reads `sess.asm`, NEVER mutates WRAM/SRAM/RNG, and NEVER
       compares, repairs, or synchronizes either side of a parity session.
     - Intentionally omits `rng_state` and future-floor predictions from
       `AiObservation` so decisions depend solely on current game state.
  2. Legitimate Player Actions Only:
     - `CaveNoireAI.choose_action(obs)` returns ONLY legitimate Game Boy
       button actions from `paired_session.SUPPORTED_ACTIONS`:
       `"up"`, `"down"`, `"left"`, `"right"`, `"a"`, `"b"`, `"start"`, `"select"`.
  3. Deterministic & Reproducible:
     - Zero Python `random` usage, zero wall-clock dependencies, deterministic
       tie-breaking and cycle/oscillation tracking.

Accessible vs. Unavailable Observation Fields:
  - Accessible (read-only current-floor perfect info):
      * Scene, dungeon substate, popup kind, menu cursors, unlocked/selected levels
      * Player HP/MaxHP/ATK/DEF/Lucky/effective ATK & DEF, sword/shield/temp buffs,
        poison turns, room-entry mercy, position `(active_room, row, col, facing)`,
        warning flags, turn count, run outcome
      * Quest type/level/progress/target/complete, current floor / max floor,
        dark-floor flag, special rooms (`start`, `stairs`, `exit`, `key`, `fairy`,
        `warp_a`, `warp_b`), `visited_rooms`, `floor_grid[64]`
      * 8-slot inventory, item menu action/cursor, pending item, target/aim cursor
      * All rooms `1..room_count`: raw tiles, resolved overlay items (including
        closed-chest contents), `open_exits`, `secret_exits`, `secret_cursors`,
        `dark_rows`, grid coordinates
      * All active floor monsters across all 36 slots: class, footprint, room,
        row, col, HP, ATK, DEF, combat table, drop item, flags, sleeping mimic flag
  - Unavailable / Excluded by Contract:
      * RNG state (`rng_state`) and future RNG rolls
      * ASM WRAM / PPU / APU state (never touched by the AI)
      * Un-generated future floors (`floor + 1..max_floor`)
"""

from __future__ import annotations

from dataclasses import dataclass
import heapq
from typing import Any, Sequence

import diff_engine as de
import test_harness as th

# ---------------------------------------------------------------------------
# Game Constants (matching c_src/game_model.h & c_src/dungeon_common.h)
# ---------------------------------------------------------------------------

ITEM_NONE = 0x00
ITEM_HEAL = 0x01
ITEM_ANTIDOTE = 0x02
ITEM_FIRE = 0x03
ITEM_STAIRS = 0x04
ITEM_BOULDER = 0x05
ITEM_LUCK = 0x06
ITEM_ORB = 0x07
ITEM_ATTACK = 0x08
ITEM_DEFENSE = 0x09
ITEM_CLOAK = 0x0A
ITEM_HEAL_B = 0x0B
ITEM_FLIGHT = 0x0C
ITEM_LAMPLIT = 0x0D
ITEM_FAIGAA = 0x0E
ITEM_GOLD_A = 0x10
ITEM_GOLD_B = 0x11
ITEM_HP_UP = 0x12
ITEM_CHANGE = 0x13
ITEM_KEY = 0x14
ITEM_SWORD_1 = 0x18
ITEM_SWORD_2 = 0x19
ITEM_SWORD_3 = 0x1A
ITEM_SWORD_4 = 0x1B
ITEM_SHIELD_1 = 0x1C
ITEM_SHIELD_2 = 0x1D
ITEM_SHIELD_3 = 0x1E
ITEM_SHIELD_4 = 0x1F

SWORD_BONUS = {0x18: 1, 0x19: 2, 0x1A: 3, 0x1B: 5}
SHIELD_BONUS = {0x1C: 1, 0x1D: 2, 0x1E: 3, 0x1F: 5}
FIRE_SPELL_DMG = (12, 12, 12, 12, 12, 13, 13, 13, 13, 15)

TILE_FLOOR = 0x09
TILE_HOLE = 0x0E
TILE_CRUMBLED = 0x0F
TILE_STAIRS_DOWN = 0x10
TILE_EXIT_DOOR = 0x11
TILE_LAVA_A = 0x19
TILE_LAVA_B = 0x1A
TILE_LAVA_PIER = 0x1B
TILE_BOULDER = 0x1C
TILE_PILLAR_BODY = 0x1E
TILE_CRUMBLE = 0x1F
TILE_WARP = 0x20
TILE_FAIRY_CAGE = 0x22

# Exact Bank 0 $2D8B TERRAIN_CLASS_TABLE (42 entries)
TERRAIN_CLASS_TABLE: tuple[int, ...] = (
    0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x80,
    0x80, 0x00, 0x80, 0x80, 0x80, 0x80, 0x05, 0x04,
    0x07, 0x08, 0x80, 0x01, 0x80, 0x00, 0x00, 0x00,
    0x80, 0x02, 0x02, 0x02, 0x80, 0x0D, 0x05, 0x03,
    0x0B, 0x00, 0x0C, 0x0D, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00,
)

# Monster footprint (w, h) indexed by class_id 0..27 (Bank 1 $7931)
MONSTER_FOOTPRINT: tuple[tuple[int, int], ...] = (
    (1, 1), (1, 1), (1, 1), (1, 1), (1, 1), (1, 1), (1, 1), (1, 1),
    (1, 1), (2, 1), (1, 1), (1, 2), (2, 2), (1, 2), (2, 2), (2, 2),
    (2, 2), (2, 2), (2, 1), (1, 1), (1, 1), (1, 1), (1, 1), (1, 1),
    (1, 1), (1, 1), (2, 1), (2, 2),
)

# Cardinal actions (action_name, dr, dc, dir_index N=0/E=1/S=2/W=3)
CARDINAL_MOVES: tuple[tuple[str, int, int, int], ...] = (
    ("up", -1, 0, 0),
    ("right", 0, 1, 1),
    ("down", 1, 0, 2),
    ("left", 0, -1, 3),
)
DIR_GRID_DELTA: tuple[tuple[int, int], ...] = ((-1, 0), (0, 1), (1, 0), (0, -1))
QUEST_MAP_POS: dict[int, tuple[int, int]] = {
    1: (1, 0),  # Monster: bottom-left
    2: (0, 0),  # Gold: top-left
    3: (0, 1),  # Orb: top-right
    4: (1, 1),  # Fairy: bottom-right
}

LEGITIMATE_ACTIONS: frozenset[str] = frozenset(
    {"up", "down", "left", "right", "a", "b", "start", "select"}
)

# ---------------------------------------------------------------------------
# Read-Only Observation Dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AiRoomObs:
    room_id: int
    template_id: int
    flip_flags: int
    open_exits: int
    secret_exits: int
    grid_row: int
    grid_col: int
    secret_cursors: tuple[tuple[int, int] | None, ...]  # (N, E, S, W)
    tiles: tuple[tuple[int, ...], ...]                  # 8x10 raw terrain (or 0x80|ov_slot)
    overlay_items: tuple[tuple[int, ...], ...]          # 8x10 resolved overlay byte (0=none, bit7=closed chest)
    dark_rows: tuple[int, ...]                          # 8x10-bit dark masks


@dataclass(frozen=True)
class AiMonsterObs:
    slot: int
    class_id: int
    room_id: int
    row: int
    col: int
    width: int
    height: int
    hp: int
    attack: int
    defense: int
    combat_table: int
    drop_item: int
    flags: int
    anim_state: int
    anim_mask: int
    is_sleeping_mimic: bool

    def occupied_cells(self) -> tuple[tuple[int, int], ...]:
        cells: list[tuple[int, int]] = []
        for dr in range(self.height):
            for dc in range(self.width):
                r, c = self.row + dr, self.col + dc
                if 0 <= r < 8 and 0 <= c < 10:
                    cells.append((r, c))
        return tuple(cells)


@dataclass(frozen=True)
class AiObservation:
    """Immutable, strictly read-only snapshot of current Cave Noire game state.

    Excludes RNG state and ASM internals by design.
    """
    scene: str
    substate: str
    # Player stats & position
    hp: int
    max_hp: int
    attack: int
    defense: int
    lucky: int
    eff_attack: int
    eff_defense: int
    sword_bonus: int
    shield_bonus: int
    temp_atk_bonus: int
    temp_def_bonus: int
    active_buff: int
    buff_turns: int
    poison_turns: int
    room_entry_mercy: int
    active_room: int
    player_row: int
    player_col: int
    player_facing: int
    warning_flags: int
    run_outcome: int
    turn_count: int
    # Quest & Floor metadata
    quest_type: int
    quest_level: int
    quest_target: int
    quest_progress: int
    quest_complete: int
    floor: int
    max_floor: int
    room_count: int
    is_dark_floor: int
    start_room: int
    stairs_room: int
    exit_room: int
    key_room: int
    fairy_room: int
    warp_a_room: int
    warp_b_room: int
    visited_rooms: int
    floor_grid: tuple[int, ...]
    # Inventory & Rooms & Monsters
    inventory: tuple[int, ...]
    rooms: tuple[AiRoomObs, ...]
    monsters: tuple[AiMonsterObs, ...]
    # Menu & Interactive UI cursors
    guild_cursor: int
    map_row: int
    map_col: int
    confirm_cursor: int
    unlocked_level: tuple[int, ...]
    selected_level: tuple[int, ...]
    loadout_revealed: int
    item_menu_action: int
    item_menu_cursor: int
    pending_item_id: int
    target_kind: int  # 0=NONE, 1=MONSTER, 2=CHEST
    target_slot: int
    auto_target_pending: int
    cursor_row: int
    cursor_col: int

    def room_by_id(self, room_id: int) -> AiRoomObs | None:
        if 1 <= room_id <= len(self.rooms):
            rm = self.rooms[room_id - 1]
            if rm.room_id == room_id:
                return rm
        for rm in self.rooms:
            if rm.room_id == room_id:
                return rm
        return None

    def inv_count(self) -> int:
        return sum(1 for x in self.inventory if x != ITEM_NONE)


# ---------------------------------------------------------------------------
# Read-Only Extractors (GB_C_DET via GameModelLayout, and Native Snapshots)
# ---------------------------------------------------------------------------

def _decode_c_scene_substate(
    raw_scene: int,
    run_outcome: int,
    raw_sub: int,
    popup_kind: int,
    guild_stats_page: int = 0,
) -> tuple[str, str]:
    scene_map = {
        0: "TITLE",
        1: "GUILD_STATS_P1" if guild_stats_page == 1 else ("GUILD_STATS_P2" if guild_stats_page == 2 else "GUILD"),
        2: "CONFIG_AVATAR",
        3: "CONFIG_NAME",
        4: "QUEST_SELECT",
        5: "LEVEL_SELECT",
        6: "QUEST_CONFIRM",
        7: "CHARACTER_SHEET",
        8: "ITEM_LOADOUT",
        9: "DUNGEON_READY",
        10: "CLEARED" if run_outcome == 2 else ("GAME_OVER" if run_outcome == 1 else "DUNGEON"),
        11: "CONFIG_MENU",
    }
    scene = scene_map.get(raw_scene, f"SCENE_{raw_scene}")
    if scene != "DUNGEON":
        return scene, "NONE"
    sub_map = {
        0: "EXPLORE",
        1: "TARGET_ADJ",
        2: "ITEM_MENU",
        3: "AIM_CURSOR",
        4: "ADJ_ITEM",
        5: "ITEM_SLOT",
        7: "PAUSE_MENU",
        8: "PAUSE_STATUS",
        9: "PAUSE_MAP",
    }
    if raw_sub == 6:
        pk_map = {1: "POPUP_GOLD", 2: "POPUP_ITEM", 3: "POPUP_STAT", 4: "POPUP_ORB"}
        return scene, pk_map.get(popup_kind, "POPUP")
    return scene, sub_map.get(raw_sub, f"SUB_{raw_sub}")


def observe_c_rom_session(
    c_sess: th.RomSession,
    layout: th.GameModelLayout,
    *,
    guild_stats_page: int = 0,
) -> AiObservation:
    """Strictly read-only extractor from a GBDK C `RomSession` via `GameModelLayout`.

    Performs ONLY `read_u8`/`read_u16_le` reads. Never writes WRAM/SRAM/RNG.
    """
    ru8 = c_sess.read_u8
    ru16 = c_sess.read_u16_le
    addr = layout.addr

    raw_scene = ru8(addr("scene"))
    run_outcome = ru8(addr("dungeon.run_outcome"))
    raw_sub = ru8(addr("combat.substate"))
    popup_kind = ru8(addr("combat.popup_kind"))
    scene, substate = _decode_c_scene_substate(
        raw_scene, run_outcome, raw_sub, popup_kind, guild_stats_page=guild_stats_page
    )

    hp = ru8(addr("stats.hp"))
    max_hp = ru8(addr("stats.max_hp"))
    attack = ru8(addr("stats.attack"))
    defense = ru8(addr("stats.defense"))
    lucky = ru8(addr("stats.lucky"))
    sw = ru8(addr("combat.sword_bonus"))
    sh = ru8(addr("combat.shield_bonus"))
    tatk = ru8(addr("combat.temp_atk_bonus"))
    tdef = ru8(addr("combat.temp_def_bonus"))

    inv = tuple(ru8(addr("inventory") + i) for i in range(8))
    unlocked = tuple(ru8(addr("quest.unlocked_level") + i) for i in range(4))
    selected = tuple(ru8(addr("quest.selected_level") + i) for i in range(4))

    room_count = ru8(addr("dungeon.room_count")) if raw_scene == 10 else 0
    overlay_table = (
        tuple(ru8(addr("dungeon.overlay_item") + i) for i in range(128))
        if room_count > 0
        else ()
    )

    rooms: list[AiRoomObs] = []
    for idx in range(min(room_count, 9)):
        tiles_base = layout.room_field_addr(idx, "tiles")
        dark_base = layout.room_field_addr(idx, "dark_rows")
        scr_base = layout.room_field_addr(idx, "secret_cursor_row")
        scc_base = layout.room_field_addr(idx, "secret_cursor_col")

        raw_rows: list[tuple[int, ...]] = []
        ov_rows: list[tuple[int, ...]] = []
        for r in range(8):
            r_raw: list[int] = []
            r_ov: list[int] = []
            for col in range(10):
                t = ru8(tiles_base + r * 10 + col)
                r_raw.append(t)
                if t & 0x80:
                    oidx = t & 0x7F
                    r_ov.append(overlay_table[oidx] if oidx < len(overlay_table) else 0)
                else:
                    r_ov.append(0)
            raw_rows.append(tuple(r_raw))
            ov_rows.append(tuple(r_ov))

        scursors: list[tuple[int, int] | None] = []
        for d in range(4):
            sr = ru8(scr_base + d)
            sc = ru8(scc_base + d)
            scursors.append(None if ((sr & 0x80) or (sc & 0x80)) else (sr, sc))

        rooms.append(
            AiRoomObs(
                room_id=ru8(layout.room_field_addr(idx, "active")),
                template_id=ru8(layout.room_field_addr(idx, "template_id")),
                flip_flags=ru8(layout.room_field_addr(idx, "flip_flags")),
                open_exits=ru8(layout.room_field_addr(idx, "open_exits")),
                secret_exits=ru8(layout.room_field_addr(idx, "secret_exits")),
                grid_row=ru8(layout.room_field_addr(idx, "grid_row")),
                grid_col=ru8(layout.room_field_addr(idx, "grid_col")),
                secret_cursors=tuple(scursors),
                tiles=tuple(raw_rows),
                overlay_items=tuple(ov_rows),
                dark_rows=tuple(ru16(dark_base + r * 2) for r in range(8)),
            )
        )

    monsters: list[AiMonsterObs] = []
    if room_count > 0:
        for slot in range(36):
            cls_id = ru8(layout.monster_field_addr(slot, "class_id"))
            if cls_id == 0:
                continue
            w, h = MONSTER_FOOTPRINT[cls_id] if cls_id < len(MONSTER_FOOTPRINT) else (1, 1)
            anim_st = ru8(layout.monster_field_addr(slot, "anim_state"))
            anim_mk = ru8(layout.monster_field_addr(slot, "anim_mask"))
            mhp = ru8(layout.monster_field_addr(slot, "hp"))
            extra = ru8(layout.monster_field_addr(slot, "extra_state"))
            monsters.append(
                AiMonsterObs(
                    slot=slot,
                    class_id=cls_id,
                    room_id=ru8(layout.monster_field_addr(slot, "room_id")),
                    row=ru8(layout.monster_field_addr(slot, "row")),
                    col=ru8(layout.monster_field_addr(slot, "col")),
                    width=w,
                    height=h,
                    hp=mhp,
                    attack=ru8(layout.monster_field_addr(slot, "attack")),
                    defense=ru8(layout.monster_field_addr(slot, "defense")),
                    combat_table=ru8(layout.monster_field_addr(slot, "combat_table")),
                    drop_item=ru8(layout.monster_field_addr(slot, "drop_item")),
                    flags=ru8(layout.monster_field_addr(slot, "flags")),
                    anim_state=anim_st,
                    anim_mask=anim_mk,
                    is_sleeping_mimic=(cls_id == 25 and anim_mk == 0 and mhp == extra),
                )
            )

    floor_grid = (
        tuple(ru8(addr("dungeon.floor_grid") + i) for i in range(64))
        if room_count > 0
        else ()
    )

    return AiObservation(
        scene=scene,
        substate=substate,
        hp=hp,
        max_hp=max_hp,
        attack=attack,
        defense=defense,
        lucky=lucky,
        eff_attack=min(99, attack + sw + tatk),
        eff_defense=min(99, defense + sh + tdef),
        sword_bonus=sw,
        shield_bonus=sh,
        temp_atk_bonus=tatk,
        temp_def_bonus=tdef,
        active_buff=ru8(addr("combat.active_buff")),
        buff_turns=ru8(addr("combat.buff_turns")),
        poison_turns=ru8(addr("combat.poison_turns")),
        room_entry_mercy=ru8(addr("combat.room_entry_mercy")),
        active_room=ru8(addr("dungeon.active_room")),
        player_row=ru8(addr("dungeon.player_row")),
        player_col=ru8(addr("dungeon.player_col")),
        player_facing=ru8(addr("dungeon.player_facing")),
        warning_flags=ru8(addr("dungeon.warning_flags")),
        run_outcome=run_outcome,
        turn_count=ru16(addr("dungeon.turn_count")),
        quest_type=ru8(addr("quest.quest_type")),
        quest_level=ru8(addr("quest.quest_level")),
        quest_target=ru8(addr("quest.quest_target")),
        quest_progress=ru8(addr("dungeon.quest_progress")),
        quest_complete=ru8(addr("dungeon.quest_complete")),
        floor=ru8(addr("current_floor")),
        max_floor=ru8(addr("dungeon.max_floor")),
        room_count=room_count,
        is_dark_floor=ru8(addr("dungeon.is_dark_floor")),
        start_room=ru8(addr("dungeon.start_room")),
        stairs_room=ru8(addr("dungeon.stairs_room")),
        exit_room=ru8(addr("dungeon.exit_room")),
        key_room=ru8(addr("dungeon.key_room")),
        fairy_room=ru8(addr("dungeon.fairy_room")),
        warp_a_room=ru8(addr("dungeon.warp_a_room")),
        warp_b_room=ru8(addr("dungeon.warp_b_room")),
        visited_rooms=ru16(addr("dungeon.visited_rooms")),
        floor_grid=floor_grid,
        inventory=inv,
        rooms=tuple(rooms),
        monsters=tuple(monsters),
        guild_cursor=ru8(addr("ui.guild_cursor")),
        map_row=ru8(addr("ui.map_row")),
        map_col=ru8(addr("ui.map_col")),
        confirm_cursor=ru8(addr("ui.confirm_cursor")),
        unlocked_level=unlocked,
        selected_level=selected,
        loadout_revealed=ru8(addr("ui.loadout_revealed")),
        item_menu_action=ru8(addr("combat.item_menu_action")),
        item_menu_cursor=ru8(addr("combat.item_menu_cursor")),
        pending_item_id=ru8(addr("combat.pending_item_id")),
        target_kind=ru8(addr("combat.target_kind")),
        target_slot=ru8(addr("combat.target_slot")),
        auto_target_pending=ru8(addr("combat.auto_target_pending")),
        cursor_row=ru8(addr("combat.cursor_row")),
        cursor_col=ru8(addr("combat.cursor_col")),
    )


def observe_paired_session(session: Any) -> AiObservation:
    """Strictly read-only extractor from a `PairedParitySession`.

    Reads ONLY from `session.c` (`GB_C_DET`) via `session.layout`.
    NEVER accesses `session.asm`, NEVER mutates state, NEVER compares/repairs.
    """
    c_sess = session.c
    if c_sess is None or not c_sess.is_open:
        raise RuntimeError("PairedParitySession C emulator is not open")
    return observe_c_rom_session(
        c_sess,
        session.layout,
        guild_stats_page=int(getattr(session, "_c_guild_stats_page", 0)),
    )


def observe_native_snapshot(snap: de.NormalizedSnapshot | dict[str, Any]) -> AiObservation:
    """Read-only adapter converting a JSON native snapshot or `NormalizedSnapshot`
    into `AiObservation` (active-room view when only single-room snapshot data is present).
    """
    d = snap.to_dict() if isinstance(snap, de.NormalizedSnapshot) else dict(snap)
    phase = str(d.get("turn_phase", "EXPLORE"))
    p = d.get("player") or {}
    st = d.get("status") or {}
    q = d.get("quest") or {}
    tgt = d.get("target") or {}
    inv = tuple(int(x) for x in (d.get("inventory") or (0,) * 8))[:8]
    if len(inv) < 8:
        inv = inv + (0,) * (8 - len(inv))

    if phase in ("TITLE", "GUILD", "CLEARED", "GAME_OVER"):
        scene, substate = phase, "NONE"
    else:
        scene, substate = "DUNGEON", phase

    active_room = int(p.get("active_room", 1))
    raw_tiles_in = d.get("active_room_tiles") or []
    dark_in = tuple(int(x) for x in (d.get("active_room_dark_rows") or (0,) * 8))

    rooms: list[AiRoomObs] = []
    if len(raw_tiles_in) == 8:
        t_rows: list[tuple[int, ...]] = []
        ov_rows: list[tuple[int, ...]] = []
        for row in raw_tiles_in:
            r_t: list[int] = []
            r_ov: list[int] = []
            for cell in row:
                if isinstance(cell, str) and cell.startswith("OV:0x"):
                    ov = int(cell[5:], 16)
                    r_t.append(0x80)
                    r_ov.append(ov)
                else:
                    r_t.append(int(cell))
                    r_ov.append(0)
            t_rows.append(tuple(r_t))
            ov_rows.append(tuple(r_ov))
        rooms.append(
            AiRoomObs(
                room_id=active_room,
                template_id=0,
                flip_flags=0,
                open_exits=0x0F,
                secret_exits=0,
                grid_row=0,
                grid_col=0,
                secret_cursors=(None, None, None, None),
                tiles=tuple(t_rows),
                overlay_items=tuple(ov_rows),
                dark_rows=dark_in if len(dark_in) == 8 else (0,) * 8,
            )
        )

    mons: list[AiMonsterObs] = []
    for m in d.get("monsters") or []:
        cls_id = int(m.get("class_id", 0))
        if cls_id == 0:
            continue
        w, h = MONSTER_FOOTPRINT[cls_id] if cls_id < len(MONSTER_FOOTPRINT) else (1, 1)
        mons.append(
            AiMonsterObs(
                slot=int(m.get("slot", 0)),
                class_id=cls_id,
                room_id=int(m.get("room_id", 0)),
                row=int(m.get("row", 0)),
                col=int(m.get("col", 0)),
                width=w,
                height=h,
                hp=int(m.get("hp", 1)),
                attack=int(m.get("attack", 4)),
                defense=int(m.get("defense", 2)),
                combat_table=int(m.get("combat_table", 0)),
                drop_item=int(m.get("drop_item", 0)),
                flags=int(m.get("flags", 0)),
                anim_state=int(m.get("anim_state", 0)),
                anim_mask=int(m.get("anim_mask", 1)),
                is_sleeping_mimic=(cls_id == 25 and int(m.get("anim_mask", 1)) == 0),
            )
        )

    tk_str = str(tgt.get("kind", "NONE"))
    tk = 1 if tk_str == "MONSTER" else (2 if tk_str == "CHEST" else 0)

    return AiObservation(
        scene=scene,
        substate=substate,
        hp=int(p.get("hp", 10)),
        max_hp=int(p.get("max_hp", 10)),
        attack=int(p.get("attack", 4)),
        defense=int(p.get("defense", 4)),
        lucky=int(p.get("lucky", 4)),
        eff_attack=int(p.get("eff_attack", p.get("attack", 4))),
        eff_defense=int(p.get("eff_defense", p.get("defense", 4))),
        sword_bonus=max(0, int(p.get("eff_attack", 4)) - int(p.get("attack", 4))),
        shield_bonus=max(0, int(p.get("eff_defense", 4)) - int(p.get("defense", 4))),
        temp_atk_bonus=0,
        temp_def_bonus=0,
        active_buff=int(st.get("active_buff", 0)),
        buff_turns=int(st.get("buff_turns", 0)),
        poison_turns=int(st.get("poison_turns", 0)),
        room_entry_mercy=int(st.get("room_entry_mercy", 0)),
        active_room=active_room,
        player_row=int(p.get("row", 0)),
        player_col=int(p.get("col", 0)),
        player_facing=int(p.get("facing", 3)),
        warning_flags=0,
        run_outcome=int(p.get("run_outcome", 0)),
        turn_count=int(d.get("step_index", 0)),
        quest_type=int(q.get("quest_type", 1)),
        quest_level=int(q.get("quest_level", 1)),
        quest_target=int(q.get("quest_target", 3)),
        quest_progress=int(q.get("quest_progress", 0)),
        quest_complete=int(q.get("quest_complete", 0)),
        floor=int(q.get("floor", 1)),
        max_floor=int(q.get("max_floor", 9)),
        room_count=int(q.get("room_count", len(rooms))),
        is_dark_floor=int(q.get("is_dark_floor", 0)),
        start_room=1,
        stairs_room=0xFF,
        exit_room=0xFF,
        key_room=0xFF,
        fairy_room=0xFF,
        warp_a_room=0xFF,
        warp_b_room=0xFF,
        visited_rooms=0,
        floor_grid=(),
        inventory=inv,
        rooms=tuple(rooms),
        monsters=tuple(mons),
        guild_cursor=0,
        map_row=1,
        map_col=0,
        confirm_cursor=0,
        unlocked_level=(1, 1, 1, 1),
        selected_level=(1, 1, 1, 1),
        loadout_revealed=4,
        item_menu_action=0,
        item_menu_cursor=0,
        pending_item_id=0,
        target_kind=tk,
        target_slot=int(tgt.get("slot", 0)),
        auto_target_pending=0,
        cursor_row=int(tgt.get("row", 0)),
        cursor_col=int(tgt.get("col", 0)),
    )


# ---------------------------------------------------------------------------
# Terrain, Combat & Value Heuristics
# ---------------------------------------------------------------------------

def tile_class(raw: int, ov: int) -> int:
    if raw & 0x80:
        return 0x89 if (ov & 0x80) else 0x0A
    return TERRAIN_CLASS_TABLE[raw] if raw < len(TERRAIN_CLASS_TABLE) else 0x00


def is_solid_tile(raw: int, ov: int) -> bool:
    if (tile_class(raw, ov) & 0x80) != 0:
        return True
    # Treat Fairy Cage as solid obstacle in pathing (must stand adjacent to use Key)
    if (raw & 0x80) == 0 and raw == TILE_FAIRY_CAGE:
        return True
    return False


def is_lava_tile(raw: int, ov: int) -> bool:
    return (raw & 0x80) == 0 and raw in (TILE_LAVA_A, TILE_LAVA_B, TILE_LAVA_PIER)


def is_hole_tile(raw: int, ov: int) -> bool:
    return (raw & 0x80) == 0 and raw in (TILE_HOLE, TILE_PILLAR_BODY)


def estimate_player_hit_dmg(obs: AiObservation, m: AiMonsterObs) -> int:
    """Expected average player melee damage against monster `m`."""
    if m.defense >= 99:
        return 0
    base = max(1, 2 * obs.eff_attack - m.defense)
    # Table 0 average scale ~20/31 (~65% of base)
    return max(1, (base * 20) // 31)


def estimate_monster_hit_dmg(obs: AiObservation, m: AiMonsterObs) -> int:
    """Conservative upper-ish damage estimate from monster `m` in 1 hit."""
    if (m.flags & 0x20) != 0:  # Passive monster (class 23) never attacks
        return 0
    if m.is_sleeping_mimic:
        return 0
    base = max(1, 2 * m.attack - obs.eff_defense)
    # Use ~26/31 so AI respects high rolls
    return max(1, (base * 26) // 31)


def estimate_hits_to_kill(obs: AiObservation, m: AiMonsterObs) -> int:
    dmg = estimate_player_hit_dmg(obs, m)
    if dmg <= 0:
        return 999
    return (m.hp + dmg - 1) // dmg


def item_keep_priority(item_id: int, obs: AiObservation) -> int:
    """Higher score = more valuable to keep in inventory (0 = empty)."""
    if item_id == ITEM_NONE:
        return 0
    if item_id == ITEM_ORB:
        return 1000 if obs.quest_type == 3 else 10
    if item_id == ITEM_KEY:
        return 950 if obs.quest_type == 4 else 5
    if item_id in SWORD_BONUS:
        bonus = SWORD_BONUS[item_id]
        # Keep strictly the best sword; duplicate/inferior swords are disposable
        best_count = sum(1 for x in obs.inventory if SWORD_BONUS.get(x, 0) == obs.sword_bonus)
        if bonus >= obs.sword_bonus:
            return 850 if (bonus > obs.sword_bonus or best_count == 1) else 15
        return 12
    if item_id in SHIELD_BONUS:
        bonus = SHIELD_BONUS[item_id]
        best_count = sum(1 for x in obs.inventory if SHIELD_BONUS.get(x, 0) == obs.shield_bonus)
        if bonus >= obs.shield_bonus:
            return 840 if (bonus > obs.shield_bonus or best_count == 1) else 15
        return 12
    if item_id in (ITEM_HEAL, ITEM_HEAL_B):
        return 750
    if item_id == ITEM_FAIGAA:
        return 520 if obs.quest_type == 1 else 360
    if item_id == ITEM_FIRE:
        return 500 if obs.quest_type == 1 else 340
    if item_id == ITEM_ATTACK:
        return 460 if obs.quest_type == 1 else 260
    if item_id == ITEM_DEFENSE:
        return 440
    if item_id == ITEM_CLOAK:
        return 420 if obs.quest_type != 1 else 280
    if item_id == ITEM_ANTIDOTE:
        return 400 if obs.poison_turns > 0 else 240
    if item_id == ITEM_STAIRS:
        return 300 if obs.floor < obs.max_floor else 18
    if item_id == ITEM_LAMPLIT:
        return 220 if obs.is_dark_floor else 60
    if item_id == ITEM_FLIGHT:
        return 140
    if item_id == ITEM_BOULDER:
        return 90
    if item_id == ITEM_CHANGE:
        return 80
    return 25


def is_desirable_floor_item(item_id: int, obs: AiObservation) -> bool:
    """True if picking up `item_id` is actively useful."""
    if item_id == ITEM_NONE:
        return False
    if item_id in (ITEM_GOLD_A, ITEM_GOLD_B):
        return obs.quest_type == 2 and obs.quest_complete == 0
    if item_id == ITEM_ORB:
        return obs.quest_type == 3
    if item_id == ITEM_KEY:
        return obs.quest_type == 4 and obs.quest_complete == 0 and ITEM_KEY not in obs.inventory
    if item_id in (ITEM_HP_UP, ITEM_LUCK):
        return True
    if item_id in SWORD_BONUS:
        return SWORD_BONUS[item_id] > obs.sword_bonus
    if item_id in SHIELD_BONUS:
        return SHIELD_BONUS[item_id] > obs.shield_bonus
    if item_id in (ITEM_HEAL, ITEM_HEAL_B, ITEM_FIRE, ITEM_FAIGAA, ITEM_ATTACK, ITEM_DEFENSE, ITEM_CLOAK, ITEM_ANTIDOTE):
        return obs.inv_count() < 8
    return False


def is_must_have_item(item_id: int, obs: AiObservation) -> bool:
    """Items worth dropping a low-priority item for when inventory is full."""
    if item_id == ITEM_ORB and obs.quest_type == 3:
        return True
    if item_id == ITEM_KEY and obs.quest_type == 4 and obs.quest_complete == 0:
        return True
    if item_id in (ITEM_HP_UP, ITEM_LUCK):
        return True
    if item_id in SWORD_BONUS and SWORD_BONUS[item_id] > obs.sword_bonus:
        return True
    if item_id in SHIELD_BONUS and SHIELD_BONUS[item_id] > obs.shield_bonus:
        return True
    if item_id in (ITEM_HEAL, ITEM_HEAL_B) and ITEM_HEAL not in obs.inventory and ITEM_HEAL_B not in obs.inventory:
        return True
    return False


def find_drop_candidate_slot(obs: AiObservation, incoming_item: int = ITEM_NONE) -> int | None:
    """Choose the lowest-priority inventory slot safe to drop (never Orb in Q3 or Key in Q4)."""
    best_slot: int | None = None
    best_prio = 10_000
    in_prio = item_keep_priority(incoming_item, obs) if incoming_item != ITEM_NONE else 500
    # Count duplicates of best sword/shield so we only drop redundant gear
    for idx, it in enumerate(obs.inventory):
        if it == ITEM_NONE:
            continue
        if obs.quest_type == 3 and it == ITEM_ORB:
            continue
        if obs.quest_type == 4 and it == ITEM_KEY:
            continue
        prio = item_keep_priority(it, obs)
        if prio < best_prio and prio < in_prio:
            best_prio = prio
            best_slot = idx
    return best_slot


# ---------------------------------------------------------------------------
# Full-Floor Multi-Room Weighted Dijkstra Pathing
# ---------------------------------------------------------------------------

def _room_warp_pos(rm: AiRoomObs) -> tuple[int, int] | None:
    for r in range(8):
        for c in range(10):
            if (rm.tiles[r][c] & 0x80) == 0 and rm.tiles[r][c] == TILE_WARP:
                return (r, c)
    return None


def _floor_shortest_action(
    obs: AiObservation,
    goals: set[tuple[int, int, int]],
    *,
    avoid_monsters: bool = True,
    allow_holes: bool = False,
    allow_secrets: bool = True,
    visit_penalties: dict[tuple[int, int, int], int] | None = None,
) -> tuple[str | None, int]:
    """Compute optimal first action (`up/down/left/right/a`) from player's current
    `(active_room, player_row, player_col)` to the nearest goal in `goals` across
    ALL rooms on the floor (open corridors, secret walls, and warp pads).

    Returns `(first_action, total_cost)` or `(None, 10**9)` if unreachable.
    """
    if not goals:
        return None, 10**9
    start = (obs.active_room, obs.player_row, obs.player_col)
    if start in goals:
        return None, 0

    room_map: dict[int, AiRoomObs] = {rm.room_id: rm for rm in obs.rooms}
    if obs.active_room not in room_map:
        return None, 10**9

    # Precompute monster-occupied cells and monster-adjacent danger cells
    mon_cells: set[tuple[int, int, int]] = set()
    danger_cells: set[tuple[int, int, int]] = set()
    for m in obs.monsters:
        if m.room_id not in room_map:
            continue
        dmg = estimate_monster_hit_dmg(obs, m)
        for mr, mc in m.occupied_cells():
            mon_cells.add((m.room_id, mr, mc))
            if dmg > 0 and (obs.quest_type != 1 or obs.hp <= dmg + 2):
                for _, dr, dc, _ in CARDINAL_MOVES:
                    nr, nc = mr + dr, mc + dc
                    if 0 <= nr < 8 and 0 <= nc < 10:
                        danger_cells.add((m.room_id, nr, nc))

    # Precompute warp links
    warp_dest: dict[tuple[int, int, int], tuple[int, int, int]] = {}
    if (
        obs.warp_a_room in room_map
        and obs.warp_b_room in room_map
        and obs.warp_a_room != obs.warp_b_room
    ):
        wa = _room_warp_pos(room_map[obs.warp_a_room])
        wb = _room_warp_pos(room_map[obs.warp_b_room])
        if wa is not None and wb is not None:
            pa = (obs.warp_a_room, wa[0], wa[1])
            pb = (obs.warp_b_room, wb[0], wb[1])
            if pb not in mon_cells:
                warp_dest[pa] = pb
            if pa not in mon_cells:
                warp_dest[pb] = pa

    # Precompute secret-wall edges: from (rid, r, c) stepping in dir `d` into `secret_cursors[d]`
    # opens the wall and leads through to the neighbor room on `floor_grid`.
    secret_edges: dict[tuple[int, int, int, int], tuple[int, int, int, int]] = {}
    if allow_secrets and len(obs.floor_grid) == 64:
        for rm in obs.rooms:
            for d_idx in range(4):
                scur = rm.secret_cursors[d_idx]
                if scur is None:
                    continue
                sr, sc = scur
                ddr, ddc = DIR_GRID_DELTA[d_idx]
                # Player stands 1 tile opposite of d_idx from (sr, sc)
                pr0, pc0 = sr - ddr, sc - ddc
                if not (0 <= pr0 < 8 and 0 <= pc0 < 10):
                    continue
                ngr, ngc = rm.grid_row + ddr, rm.grid_col + ddc
                if not (0 <= ngr < 8 and 0 <= ngc < 8):
                    continue
                nrid = obs.floor_grid[ngr * 8 + ngc]
                nrm = room_map.get(nrid)
                if nrm is None:
                    continue
                # Find landing cell inside neighbor room along the opposite edge
                opp_d = (d_idx + 2) & 3
                opp_scur = nrm.secret_cursors[opp_d]
                if opp_scur is not None:
                    # Step 1 cell further into neighbor room from opposite secret cursor
                    lr = opp_scur[0] + ddr
                    lc = opp_scur[1] + ddc
                    if not (0 <= lr < 8 and 0 <= lc < 10):
                        lr, lc = opp_scur
                else:
                    lr = 7 if d_idx == 0 else (0 if d_idx == 2 else sr)
                    lc = 0 if d_idx == 1 else (9 if d_idx == 3 else sc)
                # Compute steps to carve + traverse
                if d_idx == 0:
                    dist_edge = sr + 2
                elif d_idx == 2:
                    dist_edge = (7 - sr) + 2
                elif d_idx == 1:
                    dist_edge = (9 - sc) + 2
                else:
                    dist_edge = sc + 2
                secret_edges[(rm.room_id, pr0, pc0, d_idx)] = (nrid, lr, lc, dist_edge + 2)

    # Dijkstra with deterministic tie-breaking: (cost, tie_idx, rid, r, c, first_act)
    pq: list[tuple[int, int, int, int, int, str | None]] = [(0, 0, start[0], start[1], start[2], None)]
    best_cost: dict[tuple[int, int, int], int] = {start: 0}
    tie = 0

    while pq:
        cost, _, rid, r, c, first_act = heapq.heappop(pq)
        node = (rid, r, c)
        if cost > best_cost.get(node, 10**9):
            continue
        if node in goals and first_act is not None:
            return first_act, cost

        rm = room_map.get(rid)
        if rm is None:
            continue

        # 1. Cardinal steps (in-room, cross-room open corridor, or secret wall carve)
        for act_name, dr, dc, d_idx in CARDINAL_MOVES:
            nr, nc = r + dr, c + dc
            # Check secret carve trigger first (player bumps into secret cursor wall!)
            se = secret_edges.get((rid, r, c, d_idx))
            if se is not None:
                nrid, lr, lc, scost = se
                nxt = (nrid, lr, lc)
                ncost = cost + scost
                if ncost < best_cost.get(nxt, 10**9):
                    best_cost[nxt] = ncost
                    tie += 1
                    heapq.heappush(pq, (ncost, tie, nrid, lr, lc, first_act or act_name))
                continue

            if 0 <= nr < 8 and 0 <= nc < 10:
                nrid, nlr, nlc = rid, nr, nc
            else:
                # Cross-room transition via floor_grid
                if len(obs.floor_grid) != 64:
                    continue
                ngr = rm.grid_row + dr
                ngc = rm.grid_col + dc
                if not (0 <= ngr < 8 and 0 <= ngc < 8):
                    continue
                nrid = obs.floor_grid[ngr * 8 + ngc]
                if nrid not in room_map:
                    continue
                nlr = nr % 8
                nlc = nc % 10

            nrm = room_map[nrid]
            raw = nrm.tiles[nlr][nlc]
            ov = nrm.overlay_items[nlr][nlc]
            nxt = (nrid, nlr, nlc)

            if nxt not in goals:
                if is_solid_tile(raw, ov):
                    continue
                if is_lava_tile(raw, ov):
                    continue
                if is_hole_tile(raw, ov) and not allow_holes:
                    continue
                if avoid_monsters and nxt in mon_cells:
                    continue
            else:
                # Still never walk into Lava!
                if is_lava_tile(raw, ov):
                    continue
                if is_hole_tile(raw, ov) and not allow_holes:
                    continue

            step_cost = 10
            if (raw & 0x80) == 0 and raw in (TILE_CRUMBLE, TILE_CRUMBLED):
                step_cost += 6
            if nxt in danger_cells and obs.active_buff != ITEM_CLOAK:
                step_cost += 8
            if visit_penalties:
                step_cost += min(30, visit_penalties.get(nxt, 0) * 3)
            # Slight extra cost when avoiding monsters is disabled and stepping into a monster
            if nxt in mon_cells and nxt not in goals:
                step_cost += 25

            ncost = cost + step_cost
            if ncost < best_cost.get(nxt, 10**9):
                best_cost[nxt] = ncost
                tie += 1
                heapq.heappush(pq, (ncost, tie, nrid, nlr, nlc, first_act or act_name))

        # 2. Warp pad transition ('a' while standing on 0x20)
        wd = warp_dest.get(node)
        if wd is not None:
            ncost = cost + 12
            if ncost < best_cost.get(wd, 10**9):
                best_cost[wd] = ncost
                tie += 1
                heapq.heappush(pq, (ncost, tie, wd[0], wd[1], wd[2], first_act or "a"))

    return None, 10**9


# ---------------------------------------------------------------------------
# Deterministic Perfect-Information CaveNoireAI Policy
# ---------------------------------------------------------------------------

class CaveNoireAI:
    """Deterministic perfect-information AI player for Cave Noire.

    Drives menus and all 4 dungeon quests (Q1 Monster, Q2 Gold, Q3 Orb, Q4 Fairy)
    exclusively through legitimate player button inputs based solely on read-only
    `AiObservation` snapshots.
    """

    def __init__(
        self,
        target_quest: int = 1,
        target_level: int = 1,
        *,
        quest_queue: Sequence[tuple[int, int]] | None = None,
        use_lamplit: bool = True,
    ) -> None:
        if quest_queue:
            self.quest_queue: list[tuple[int, int]] = [(int(q), int(l)) for q, l in quest_queue]
        else:
            self.quest_queue = [(int(target_quest), int(target_level))]
        self.queue_index: int = 0
        self.use_lamplit = use_lamplit

        # Ephemeral per-run tactical state (purely AI-internal, never mutates game)
        self.pending_item_op: tuple[str, int, tuple[int, int] | None] | None = None
        self.pending_drop_return: tuple[int, int, int] | None = None
        self._last_floor_key: tuple[int, int, int] | None = None
        self._floor_visits: dict[tuple[int, int, int], int] = {}
        self._last_progress_sig: tuple[int, int, int, int] | None = None
        self._stall_steps: int = 0
        self._in_run: bool = False
        self._runs_finished: int = 0

    @property
    def current_target(self) -> tuple[int, int]:
        idx = min(self.queue_index, len(self.quest_queue) - 1)
        return self.quest_queue[idx]

    def _reset_floor_tracking(self) -> None:
        self._floor_visits.clear()
        self.pending_item_op = None
        self.pending_drop_return = None
        self._stall_steps = 0

    def _choose_menu_action(self, obs: AiObservation) -> str:
        tq, tl = self.current_target
        sc = obs.scene

        if sc == "TITLE":
            return "start"
        if sc in ("CLEARED", "GAME_OVER"):
            if self._in_run:
                self._in_run = False
                self._runs_finished += 1
                if self.queue_index + 1 < len(self.quest_queue):
                    self.queue_index += 1
            self._reset_floor_tracking()
            return "a"
        if sc == "GUILD":
            self._reset_floor_tracking()
            return "up" if obs.guild_cursor != 0 else "a"
        if sc == "QUEST_SELECT":
            want_r, want_c = QUEST_MAP_POS.get(tq, (1, 0))
            if obs.map_row != want_r:
                return "up" if want_r == 0 else "down"
            if obs.map_col != want_c:
                return "left" if want_c == 0 else "right"
            return "a"
        if sc == "LEVEL_SELECT":
            qidx = max(0, min(3, (obs.quest_type or tq) - 1))
            max_u = min(10, max(1, obs.unlocked_level[qidx]))
            want_l = max(1, min(tl, max_u))
            cur_l = obs.selected_level[qidx]
            if cur_l < want_l:
                return "up"
            if cur_l > want_l:
                return "down"
            return "a"
        if sc == "QUEST_CONFIRM":
            return "left" if obs.confirm_cursor != 0 else "a"
        if sc == "CHARACTER_SHEET":
            return "a"
        if sc == "ITEM_LOADOUT":
            return "a"
        if sc in ("CONFIG_MENU", "CONFIG_AVATAR", "CONFIG_NAME", "GUILD_STATS_P1", "GUILD_STATS_P2"):
            return "b"
        return "a"

    def _adjacent_monsters(self, obs: AiObservation) -> list[AiMonsterObs]:
        out: list[AiMonsterObs] = []
        pr, pc = obs.player_row, obs.player_col
        for m in obs.monsters:
            if m.room_id != obs.active_room:
                continue
            for mr, mc in m.occupied_cells():
                if abs(mr - pr) + abs(mc - pc) == 1:
                    out.append(m)
                    break
        return out

    def _find_best_fire_or_faigaa_target(
        self, obs: AiObservation
    ) -> tuple[int, tuple[int, int]] | None:
        """Return `(inv_slot, (aim_r, aim_c))` if using Fire or Faigaa is worthwhile."""
        room_mons = [
            m for m in obs.monsters
            if m.room_id == obs.active_room and not m.is_sleeping_mimic
        ]
        if not room_mons:
            return None

        # Prefer Faigaa on 2+ monsters or high-HP/immune monster
        if ITEM_FAIGAA in obs.inventory:
            best_score = 0
            best_pos: tuple[int, int] | None = None
            for r in range(7):
                for c in range(9):
                    hit_slots: set[int] = set()
                    total_val = 0
                    for m in room_mons:
                        occ = sum(
                            1
                            for mr, mc in m.occupied_cells()
                            if r <= mr <= r + 1 and c <= mc <= c + 1
                        )
                        if occ > 0:
                            hit_slots.add(m.slot)
                            dmg = min(m.hp, occ * 14)
                            kill_bonus = 20 if dmg >= m.hp else 0
                            tough_bonus = 15 if (m.defense >= 99 or m.hp >= 8 or estimate_monster_hit_dmg(obs, m) >= 4) else 0
                            total_val += dmg + kill_bonus + tough_bonus
                    if len(hit_slots) >= 2 or total_val >= 28:
                        if total_val > best_score:
                            best_score = total_val
                            best_pos = (r, c)
            if best_pos is not None:
                return obs.inventory.index(ITEM_FAIGAA), best_pos

        # Fire on immune monster, high-HP/dangerous monster, or tough Q1 monster when low HP
        if ITEM_FIRE in obs.inventory:
            dmg_f = FIRE_SPELL_DMG[max(0, min(9, obs.quest_level - 1))]
            best_m: AiMonsterObs | None = None
            best_sc = 0
            for m in room_mons:
                threat = estimate_monster_hit_dmg(obs, m)
                hits = estimate_hits_to_kill(obs, m)
                worth = (
                    m.defense >= 99
                    or (hits >= 3 and (obs.quest_type == 1 or threat >= 3))
                    or (obs.hp <= threat + 2 and m.hp <= dmg_f)
                )
                if worth:
                    sc = (50 if m.hp <= dmg_f else 20) + threat * 5 + m.hp
                    if sc > best_sc:
                        best_sc = sc
                        best_m = m
            if best_m is not None:
                return obs.inventory.index(ITEM_FIRE), (best_m.row, best_m.col)
        return None

    def _choose_explore_item_action(self, obs: AiObservation, rm: AiRoomObs) -> str | None:
        """Decide if the AI should open Item Menu (`a` on empty floor) for survival,
        Key rescue, buffs, spells, or dropping a spare item when full.
        """
        raw_here = rm.tiles[obs.player_row][obs.player_col]
        ov_here = rm.overlay_items[obs.player_row][obs.player_col]
        standing_on_overlay = (raw_here & 0x80) != 0 and ov_here != 0
        standing_on_special = (raw_here & 0x80) == 0 and raw_here in (TILE_STAIRS_DOWN, TILE_WARP, TILE_EXIT_DOOR)
        can_open_menu_here = (not standing_on_overlay) and (not standing_on_special)
        standing_on_crumbled = (raw_here & 0x80) == 0 and raw_here == TILE_CRUMBLED

        # Avoid in-place menu actions while standing on $0F crumbled floor (would collapse!)
        if standing_on_crumbled and obs.hp <= 5:
            return None

        adj_mons = self._adjacent_monsters(obs)
        max_adj_dmg = max((estimate_monster_hit_dmg(obs, m) for m in adj_mons), default=0)

        # 1. Heal when HP is low (highest survival priority!)
        heal_slot: int | None = None
        if ITEM_HEAL in obs.inventory:
            heal_slot = obs.inventory.index(ITEM_HEAL)
        elif ITEM_HEAL_B in obs.inventory:
            heal_slot = obs.inventory.index(ITEM_HEAL_B)

        need_heal = (
            heal_slot is not None
            and obs.hp < obs.max_hp
            and (
                obs.hp <= max(4, obs.max_hp // 2)
                or (max_adj_dmg > 0 and obs.hp <= max_adj_dmg + 2)
                or (obs.poison_turns >= 2 and obs.hp <= obs.poison_turns + 2)
            )
        )
        if need_heal and can_open_menu_here and not standing_on_crumbled:
            assert heal_slot is not None
            self.pending_item_op = ("use", heal_slot, None)
            return "a"

        # 2. Antidote if poisoned and HP is meaningful
        if (
            obs.poison_turns >= 2
            and ITEM_ANTIDOTE in obs.inventory
            and (obs.hp <= obs.poison_turns + 4 or obs.hp <= obs.max_hp - 3)
            and can_open_menu_here
            and not standing_on_crumbled
        ):
            self.pending_item_op = ("use", obs.inventory.index(ITEM_ANTIDOTE), None)
            return "a"

        # 3. Key adjacent to Fairy Cage ($22)
        if ITEM_KEY in obs.inventory and can_open_menu_here and not standing_on_crumbled:
            for _, dr, dc, _ in CARDINAL_MOVES:
                nr, nc = obs.player_row + dr, obs.player_col + dc
                if 0 <= nr < 8 and 0 <= nc < 10:
                    if (rm.tiles[nr][nc] & 0x80) == 0 and rm.tiles[nr][nc] == TILE_FAIRY_CAGE:
                        self.pending_item_op = ("use", obs.inventory.index(ITEM_KEY), None)
                        return "a"

        # 4. If we stepped onto a clean floor tile specifically to drop a spare item
        if (
            self.pending_drop_return is not None
            and obs.inv_count() >= 8
            and (raw_here & 0x80) == 0
            and raw_here == TILE_FLOOR
        ):
            dslot = find_drop_candidate_slot(obs)
            if dslot is not None:
                self.pending_item_op = ("drop", dslot, None)
                return "a"
            self.pending_drop_return = None

        # 5. Cloak when low HP & escaping / running non-combat quests with adjacent danger
        if (
            obs.active_buff == 0
            and ITEM_CLOAK in obs.inventory
            and can_open_menu_here
            and not standing_on_crumbled
            and (
                (obs.quest_complete and adj_mons and obs.hp <= max_adj_dmg + 4)
                or (obs.quest_type != 1 and max_adj_dmg >= 3 and obs.hp <= max(5, max_adj_dmg + 2))
            )
        ):
            self.pending_item_op = ("use", obs.inventory.index(ITEM_CLOAK), None)
            return "a"

        # 6. Attack / Defense buff before tough fights
        if (
            obs.active_buff == 0
            and adj_mons
            and can_open_menu_here
            and not standing_on_crumbled
            and any(m.hp >= 5 or estimate_monster_hit_dmg(obs, m) >= 3 for m in adj_mons)
        ):
            if ITEM_ATTACK in obs.inventory and obs.quest_type == 1:
                self.pending_item_op = ("use", obs.inventory.index(ITEM_ATTACK), None)
                return "a"
            if ITEM_DEFENSE in obs.inventory and max_adj_dmg >= 3:
                self.pending_item_op = ("use", obs.inventory.index(ITEM_DEFENSE), None)
                return "a"

        # 7. Fire / Faigaa spell on tough/immune/grouped monsters in active room
        if can_open_menu_here and not standing_on_crumbled and obs.active_buff != ITEM_CLOAK:
            spell = self._find_best_fire_or_faigaa_target(obs)
            if spell is not None:
                sp_slot, aim_pos = spell
                self.pending_item_op = ("use", sp_slot, aim_pos)
                return "a"

        # 8. Lamplit on dark floor if room still largely dark
        if (
            self.use_lamplit
            and obs.is_dark_floor
            and ITEM_LAMPLIT in obs.inventory
            and can_open_menu_here
            and not standing_on_crumbled
        ):
            dark_bits = sum(bin(mask & 0x3FF).count("1") for mask in rm.dark_rows)
            if dark_bits >= 35:
                self.pending_item_op = ("use", obs.inventory.index(ITEM_LAMPLIT), None)
                return "a"

        return None

    def _collect_floor_targets(self, obs: AiObservation) -> list[tuple[str, set[tuple[int, int, int]], bool]]:
        """Return ordered priority list of `(goal_kind, goal_cells, avoid_monsters)`."""
        plans: list[tuple[str, set[tuple[int, int, int]], bool]] = []
        inv = obs.inventory
        inv_full = obs.inv_count() >= 8
        can_drop_for_must = find_drop_candidate_slot(obs) is not None

        # Priority 1: Quest Complete -> Exit Door ($11)
        if obs.quest_complete:
            exits: set[tuple[int, int, int]] = set()
            for rm in obs.rooms:
                for r in range(8):
                    for c in range(10):
                        if (rm.tiles[r][c] & 0x80) == 0 and rm.tiles[r][c] == TILE_EXIT_DOOR:
                            exits.add((rm.room_id, r, c))
            if exits:
                plans.append(("exit_door", exits, True))
                plans.append(("exit_door_force", exits, False))
                return plans

        # Priority 2: Quest 4 Fairy with Key -> adjacent cell to Fairy Cage ($22)
        if obs.quest_type == 4 and ITEM_KEY in inv:
            cage_adj: set[tuple[int, int, int]] = set()
            for rm in obs.rooms:
                for r in range(8):
                    for c in range(10):
                        if (rm.tiles[r][c] & 0x80) == 0 and rm.tiles[r][c] == TILE_FAIRY_CAGE:
                            for _, dr, dc, _ in CARDINAL_MOVES:
                                nr, nc = r + dr, c + dc
                                if 0 <= nr < 8 and 0 <= nc < 10:
                                    t = rm.tiles[nr][nc]
                                    ov = rm.overlay_items[nr][nc]
                                    if not is_solid_tile(t, ov) and not is_lava_tile(t, ov) and not is_hole_tile(t, ov):
                                        cage_adj.add((rm.room_id, nr, nc))
            if cage_adj:
                plans.append(("fairy_cage", cage_adj, True))
                plans.append(("fairy_cage_force", cage_adj, False))

        # Priority 3: Quest Objective Items & Must-Have Pickups (exposed OR in closed chests)
        quest_item_cells: set[tuple[int, int, int]] = set()
        upgrade_item_cells: set[tuple[int, int, int]] = set()
        for rm in obs.rooms:
            for r in range(8):
                for c in range(10):
                    ov = rm.overlay_items[r][c]
                    if ov == 0:
                        continue
                    closed = (ov & 0x80) != 0
                    iid = ov & 0x7F
                    is_q_item = (
                        (obs.quest_type == 2 and iid in (ITEM_GOLD_A, ITEM_GOLD_B))
                        or (obs.quest_type == 3 and iid == ITEM_ORB)
                        or (obs.quest_type == 4 and iid == ITEM_KEY and ITEM_KEY not in inv)
                    )
                    want_upgrade = is_desirable_floor_item(iid, obs) or (
                        inv_full and can_drop_for_must and is_must_have_item(iid, obs)
                    )
                    if not (is_q_item or want_upgrade):
                        continue
                    if closed:
                        # Target walkable cells adjacent to closed chest
                        for _, dr, dc, _ in CARDINAL_MOVES:
                            nr, nc = r + dr, c + dc
                            if 0 <= nr < 8 and 0 <= nc < 10:
                                nt = rm.tiles[nr][nc]
                                nov = rm.overlay_items[nr][nc]
                                if not is_solid_tile(nt, nov) and not is_lava_tile(nt, nov) and not is_hole_tile(nt, nov):
                                    if is_q_item:
                                        quest_item_cells.add((rm.room_id, nr, nc))
                                    else:
                                        upgrade_item_cells.add((rm.room_id, nr, nc))
                    else:
                        if is_q_item:
                            quest_item_cells.add((rm.room_id, r, c))
                        else:
                            upgrade_item_cells.add((rm.room_id, r, c))

        if quest_item_cells:
            plans.append(("quest_items", quest_item_cells, True))

        # In Q1 Monster, grab immediate upgrades in active room before hunting
        active_upgrades = {p for p in upgrade_item_cells if p[0] == obs.active_room}
        if active_upgrades:
            plans.append(("active_upgrades", active_upgrades, True))

        # Priority 4: Quest 1 Monster Hunting (winnable monsters, prefer easiest/safest)
        if obs.quest_type == 1:
            easy_mons: set[tuple[int, int, int]] = set()
            all_killable: set[tuple[int, int, int]] = set()
            for m in obs.monsters:
                if m.defense >= 99:
                    continue
                if m.is_sleeping_mimic and obs.hp < obs.max_hp - 2:
                    continue
                hits = estimate_hits_to_kill(obs, m)
                retal = max(0, hits - 1) * estimate_monster_hit_dmg(obs, m)
                if retal >= obs.hp and ITEM_HEAL not in inv and ITEM_HEAL_B not in inv:
                    continue
                for mr, mc in m.occupied_cells():
                    if hits <= 2 and retal < max(3, obs.hp - 2):
                        easy_mons.add((m.room_id, mr, mc))
                    all_killable.add((m.room_id, mr, mc))
            if easy_mons:
                plans.append(("q1_easy_monsters", easy_mons, False))
            if all_killable:
                plans.append(("q1_monsters", all_killable, False))

        # Grab remaining floor upgrades if close / useful
        if upgrade_item_cells:
            plans.append(("floor_upgrades", upgrade_item_cells, True))

        if quest_item_cells:
            plans.append(("quest_items_force", quest_item_cells, False))

        # Priority 5: Stairs Down ($10) when floor < max_floor
        if obs.floor < obs.max_floor:
            stairs: set[tuple[int, int, int]] = set()
            for rm in obs.rooms:
                for r in range(8):
                    for c in range(10):
                        if (rm.tiles[r][c] & 0x80) == 0 and rm.tiles[r][c] == TILE_STAIRS_DOWN:
                            stairs.add((rm.room_id, r, c))
            if stairs:
                plans.append(("stairs", stairs, True))
                plans.append(("stairs_force", stairs, False))

        # Fallback: fight any remaining killable monster (e.g. blocking corridor or last floor Q1)
        any_mons: set[tuple[int, int, int]] = set()
        for m in obs.monsters:
            if m.defense < 99:
                for mr, mc in m.occupied_cells():
                    any_mons.add((m.room_id, mr, mc))
        if any_mons:
            plans.append(("fallback_monsters", any_mons, False))

        return plans

    def choose_action(self, obs: AiObservation) -> str:
        """Select one deterministic, legitimate button action from `obs`."""
        if obs.scene != "DUNGEON":
            act = self._choose_menu_action(obs)
            assert act in LEGITIMATE_ACTIONS
            return act

        self._in_run = True

        # Reset floor visit tracking when entering a new floor or quest
        fkey = (obs.quest_type, obs.quest_level, obs.floor)
        if fkey != self._last_floor_key:
            self._last_floor_key = fkey
            self._reset_floor_tracking()

        cur_pos = (obs.active_room, obs.player_row, obs.player_col)
        self._floor_visits[cur_pos] = self._floor_visits.get(cur_pos, 0) + 1

        prog_sig = (obs.floor, obs.quest_progress, obs.quest_complete, obs.inv_count())
        if prog_sig != self._last_progress_sig:
            self._last_progress_sig = prog_sig
            self._stall_steps = 0
        else:
            self._stall_steps += 1

        sub = obs.substate

        # 1. Dismissible Popups
        if sub in ("POPUP_GOLD", "POPUP_ITEM", "POPUP_STAT", "POPUP_ORB", "POPUP"):
            return "a"

        # 2. Pause Menus -> exit safely (remember B on Retire option 3 is a no-op!)
        if sub == "PAUSE_MENU":
            return "up" if obs.item_menu_action == 3 else "b"
        if sub in ("PAUSE_STATUS", "PAUSE_MAP"):
            return "b"

        # 3. Adjacent Item Confirm (Key / Stairs)
        if sub == "ADJ_ITEM":
            self.pending_item_op = None
            return "a"

        # 4. Aim Cursor (Fire / Faigaa / Flight / Boulder)
        if sub == "AIM_CURSOR":
            aim_target = self.pending_item_op[2] if self.pending_item_op is not None else None
            if aim_target is None:
                self.pending_item_op = None
                return "b"
            tr, tc = aim_target
            if obs.cursor_row == tr and obs.cursor_col == tc:
                self.pending_item_op = None
                return "a"
            if obs.pending_item_id == ITEM_FAIGAA:
                # 2x2 Faigaa cursor moves freely over walls (0..6, 0..8)
                if obs.cursor_row < tr:
                    return "down"
                if obs.cursor_row > tr:
                    return "up"
                if obs.cursor_col < tc:
                    return "right"
                return "left"
            # 1x1 aim cursor (Fire/Flight/Boulder) cannot cross solid walls -> BFS non-solid cells!
            rm_aim = obs.room_by_id(obs.active_room)
            if rm_aim is not None:
                q_aim: list[tuple[int, int, str | None]] = [(obs.cursor_row, obs.cursor_col, None)]
                vis_aim: set[tuple[int, int]] = {(obs.cursor_row, obs.cursor_col)}
                qi = 0
                while qi < len(q_aim):
                    cr, cc, fa = q_aim[qi]
                    qi += 1
                    for act_name, dr, dc, _ in CARDINAL_MOVES:
                        nr, nc = cr + dr, cc + dc
                        if 0 <= nr < 8 and 0 <= nc < 10 and (nr, nc) not in vis_aim:
                            if (tile_class(rm_aim.tiles[nr][nc], rm_aim.overlay_items[nr][nc]) & 0x80) == 0:
                                if (nr, nc) == (tr, tc):
                                    return fa or act_name
                                vis_aim.add((nr, nc))
                                q_aim.append((nr, nc, fa or act_name))
            self.pending_item_op = None
            return "b"

        # 5. Inventory Action Menu (0=Use, 1=Drop, 2=Close)
        if sub == "ITEM_MENU":
            if self.pending_item_op is None:
                return "b"
            mode, slot, _ = self.pending_item_op
            if slot >= 8 or obs.inventory[slot] == ITEM_NONE:
                self.pending_item_op = None
                return "b"
            want_mode = 0 if mode == "use" else 1
            if obs.item_menu_action == want_mode:
                return "a"
            return "right"

        # 6. Inventory 2x4 Slot Grid
        if sub == "ITEM_SLOT":
            if self.pending_item_op is None:
                return "b"
            mode, want_slot, aim_pos = self.pending_item_op
            if want_slot >= 8 or obs.inventory[want_slot] == ITEM_NONE:
                self.pending_item_op = None
                return "b"
            cur = obs.item_menu_cursor
            if cur == want_slot:
                if aim_pos is None:
                    self.pending_item_op = None
                return "a"
            cur_r, cur_c = cur >> 2, cur & 3
            want_r, want_c = want_slot >> 2, want_slot & 3
            if cur_r != want_r:
                # Up/Down only moves if target slot in other row is non-empty!
                if obs.inventory[(want_r << 2) | cur_c] != ITEM_NONE:
                    return "down"
                # Otherwise align column first on current row
                return "right" if cur_c < want_c else "left"
            return "right" if cur_c < want_c else "left"

        # 7. Adjacent Target Select (Monster or Closed Chest)
        if sub == "TARGET_ADJ":
            if obs.target_kind == 2:  # CHEST
                return "a"
            if obs.target_kind == 1:  # MONSTER
                tmon = next((m for m in obs.monsters if m.slot == obs.target_slot), None)
                if tmon is not None:
                    # Never waste turns punching an immune monster (DEF >= 99)
                    if tmon.defense >= 99:
                        return "b"
                    # If manual target and dangerously low HP with Heal available and cannot 1-shot -> cancel to heal!
                    dmg_to_m = estimate_player_hit_dmg(obs, tmon)
                    dmg_from_m = estimate_monster_hit_dmg(obs, tmon)
                    has_heal = ITEM_HEAL in obs.inventory or ITEM_HEAL_B in obs.inventory
                    if (
                        obs.auto_target_pending == 0
                        and has_heal
                        and dmg_to_m < tmon.hp
                        and obs.hp <= dmg_from_m + 1
                    ):
                        return "b"
                return "a"
            return "b"

        # 8. Normal Exploration (`EXPLORE`)
        rm = obs.room_by_id(obs.active_room)
        if rm is None:
            return "b"

        raw_here = rm.tiles[obs.player_row][obs.player_col]
        ov_here = rm.overlay_items[obs.player_row][obs.player_col]

        # 8a. Step onto Exit Door when quest complete -> clear!
        if obs.quest_complete and (raw_here & 0x80) == 0 and raw_here == TILE_EXIT_DOOR:
            return "a"

        # 8b. Check survival / Key / spell / pending drop item actions first
        item_act = self._choose_explore_item_action(obs, rm)
        if item_act is not None:
            return item_act

        # 8c. Standing on an exposed pickup item or gold pile
        if (raw_here & 0x80) != 0 and ov_here != 0 and (ov_here & 0x80) == 0:
            iid = ov_here & 0x7F
            if iid in (ITEM_GOLD_A, ITEM_GOLD_B):
                if obs.quest_type == 2 or obs.quest_complete == 0:
                    return "a"
            elif obs.inv_count() < 8 and is_desirable_floor_item(iid, obs):
                self.pending_drop_return = None
                return "a"
            elif obs.inv_count() >= 8 and is_must_have_item(iid, obs):
                if find_drop_candidate_slot(obs, iid) is not None:
                    # Step onto an adjacent plain $09 floor tile to drop, then return!
                    for act_name, dr, dc, _ in CARDINAL_MOVES:
                        nr, nc = obs.player_row + dr, obs.player_col + dc
                        if 0 <= nr < 8 and 0 <= nc < 10:
                            nt = rm.tiles[nr][nc]
                            nov = rm.overlay_items[nr][nc]
                            if (nt & 0x80) == 0 and nt == TILE_FLOOR and nov == 0:
                                if not any(
                                    m.room_id == obs.active_room and (nr, nc) in m.occupied_cells()
                                    for m in obs.monsters
                                ):
                                    self.pending_drop_return = cur_pos
                                    return act_name

        # 8d. Adjacent to a closed chest we want -> bump into chest to open!
        for act_name, dr, dc, _ in CARDINAL_MOVES:
            nr, nc = obs.player_row + dr, obs.player_col + dc
            if 0 <= nr < 8 and 0 <= nc < 10:
                nov = rm.overlay_items[nr][nc]
                if (nov & 0x80) != 0:
                    iid = nov & 0x7F
                    want = (
                        (obs.quest_type == 2 and iid in (ITEM_GOLD_A, ITEM_GOLD_B))
                        or (obs.quest_type == 3 and iid == ITEM_ORB)
                        or (obs.quest_type == 4 and iid == ITEM_KEY and ITEM_KEY not in obs.inventory)
                        or is_desirable_floor_item(iid, obs)
                        or (obs.inv_count() >= 8 and is_must_have_item(iid, obs) and find_drop_candidate_slot(obs, iid) is not None)
                    )
                    if want and obs.active_buff != ITEM_CLOAK:
                        return act_name

        # 8e. Adjacent to a killable monster in Q1 -> bump directly into it to fight!
        if obs.quest_type == 1 and obs.quest_complete == 0 and obs.active_buff != ITEM_CLOAK:
            for act_name, dr, dc, _ in CARDINAL_MOVES:
                nr, nc = obs.player_row + dr, obs.player_col + dc
                for m in obs.monsters:
                    if m.room_id == obs.active_room and (nr, nc) in m.occupied_cells():
                        if m.defense < 99 and not m.is_sleeping_mimic:
                            return act_name

        # 8f. Standing on Stairs Down when we want to descend!
        plans = self._collect_floor_targets(obs)
        if (
            not obs.quest_complete
            and obs.floor < obs.max_floor
            and (raw_here & 0x80) == 0
            and raw_here == TILE_STAIRS_DOWN
        ):
            # Descend immediately if top priority is stairs (or we are stalled!)
            if (plans and plans[0][0].startswith("stairs")) or self._stall_steps >= 45:
                return "a"

        # 8g. Route via full-floor multi-room weighted Dijkstra!
        for kind, goals, avoid_m in plans:
            if cur_pos in goals:
                if kind.startswith("stairs"):
                    return "a"
                if kind.startswith("exit"):
                    return "a"
                continue
            act, _ = _floor_shortest_action(
                obs,
                goals,
                avoid_monsters=avoid_m,
                allow_holes=False,
                allow_secrets=True,
                visit_penalties=self._floor_visits,
            )
            if act is not None:
                return act

        # 8h. Desperation fallback: if stuck with no path, allow stairs item or hole if HP > 5
        if (
            not obs.quest_complete
            and obs.floor < obs.max_floor
            and ITEM_STAIRS in obs.inventory
            and (raw_here & 0x80) == 0
            and raw_here == TILE_FLOOR
        ):
            for _, dr, dc, _ in CARDINAL_MOVES:
                nr, nc = obs.player_row + dr, obs.player_col + dc
                if 0 <= nr < 8 and 0 <= nc < 10 and rm.tiles[nr][nc] == TILE_FLOOR:
                    self.pending_item_op = ("use", obs.inventory.index(ITEM_STAIRS), None)
                    return "a"

        if obs.hp > 5 and obs.floor < obs.max_floor:
            holes = {
                (r_o.room_id, r, c)
                for r_o in obs.rooms
                for r in range(8)
                for c in range(10)
                if is_hole_tile(r_o.tiles[r][c], r_o.overlay_items[r][c])
            }
            act, _ = _floor_shortest_action(
                obs, holes, avoid_monsters=False, allow_holes=True, allow_secrets=True
            )
            if act is not None:
                return act

        # Final safe step onto any walkable non-hazard adjacent tile, else wait ('b')
        best_safe: tuple[int, str] | None = None
        for act_name, dr, dc, _ in CARDINAL_MOVES:
            nr, nc = obs.player_row + dr, obs.player_col + dc
            if 0 <= nr < 8 and 0 <= nc < 10:
                t = rm.tiles[nr][nc]
                ov = rm.overlay_items[nr][nc]
                if not is_solid_tile(t, ov) and not is_lava_tile(t, ov) and not is_hole_tile(t, ov):
                    vc = self._floor_visits.get((obs.active_room, nr, nc), 0)
                    if best_safe is None or vc < best_safe[0]:
                        best_safe = (vc, act_name)
        if best_safe is not None:
            return best_safe[1]
        return "b"


# ---------------------------------------------------------------------------
# Legitimate 512-Byte Konami SRAM Builder (for higher-level L2-L10 benchmarks)
# ---------------------------------------------------------------------------

def build_unlocked_sram(
    unlocked_levels: Sequence[int] = (1, 1, 1, 1),
    *,
    avatar: int = 0,
    last_quest: int = 1,
    last_level: int = 1,
) -> bytes:
    """Build a clean, valid 512-byte Konami SRAM block matching `sram_init_blank`
    with specified per-quest `unlocked_levels` (1..10).
    """
    buf = bytearray(512)
    buf[0x000] = 0x01
    buf[0x001] = avatar & 0x01
    for i in range(4):
        ul = max(1, min(11, int(unlocked_levels[i]) if i < len(unlocked_levels) else 1))
        buf[0x002 + i] = ul
    buf[0x006] = 0x01
    buf[0x007] = max(1, min(4, int(last_quest)))
    buf[0x008] = max(1, min(10, int(last_level)))
    # Unpacked blank name ($3A x 8 -> lo=$0A, hi=$03) at $010..$01F
    for i in range(8):
        buf[0x010 + i * 2] = 0x0A
        buf[0x010 + i * 2 + 1] = 0x03
    return bytes(buf)
