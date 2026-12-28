#!/usr/bin/env python3
"""Reusable emulator, symbol, layout-introspection, RNG, failure-capture,
chronological replay, and assertion utilities for Cave Noire tests.

Design goals:
  - Small, composable primitives (no heavyweight test framework).
  - Zero silent hardcoded C struct offsets: reads `_g_model_layout` v2 (16-bit
    offsets & struct size up to 65535 B) emitted at compile time by SDCC
    (`c_src/model_layout.c`) and validates magic/version/field_count/bounds
    before inspecting `_g_game`.
  - Explicit assertion taxonomy:
      EQUIV     : cross-implementation equivalence (C vs. untouched ASM oracle)
      REPRO     : same-seed reproducibility (repeat run / log replay / savestate restore)
      EXACT     : single-build exact value or state assertion
      INVARIANT : behavioral property (BFS connectivity, bounds, chest count,
                  RNG sensitivity) where cross-build byte equality is not claimed
      SMOKE     : basic liveness / non-blank rendering check
  - Deterministic RNG inspection and seeding for both ASM oracle ($C011-$C012,
    leaving src/game.gb unmodified) and C build (`_g_game.rng_state`).
  - Complete failure reproduction bundles: chronological event_log (ticks,
    controller taps, direct memory writes, RNG overrides), ROM SHA-256 hashes,
    git commit ID, seed, state diff, CLI repro command, PyBoy savestates, and
    screenshots under `scratch/test_failures/`.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from pyboy import PyBoy

REPO_ROOT = Path(__file__).resolve().parent.parent
ASM_ROM_PATH = REPO_ROOT / "src" / "game.gb"
ASM_SYM_PATH = REPO_ROOT / "src" / "game.sym"
C_ROM_PATH = REPO_ROOT / "c_src" / "cave_noire_c.gb"
C_NOI_PATH = REPO_ROOT / "c_src" / "cave_noire_c.noi"
FAILURE_ROOT = REPO_ROOT / "scratch" / "test_failures"

# Original ASM WRAM RNG address ($C011-$C012, 16-bit LCG state)
ASM_WRAM_RNG_ADDR = 0xC011

LAYOUT_MAGIC = b"CNLY"
LAYOUT_VERSION = 3
LAYOUT_TRAILER = 0xA5
LAYOUT_WRAM_BUDGET_MAX = 4096

LAYOUT_FIELDS = (
    # Core & Menu fields (26: 0..25)
    "scene",
    "current_floor",
    "rng_state",
    "profile.avatar",
    "profile.name",
    "profile.name_len",
    "quest.quest_type",
    "quest.quest_level",
    "quest.quest_target",
    "quest.unlocked_level",
    "quest.selected_level",
    "stats.hp",
    "stats.max_hp",
    "stats.attack",
    "stats.defense",
    "stats.lucky",
    "inventory",
    "ui.guild_cursor",
    "ui.map_row",
    "ui.map_col",
    "ui.confirm_cursor",
    "ui.name_grid_row",
    "ui.name_grid_col",
    "ui.loadout_revealed",
    "ui.loadout_timer",
    "ui.frame_ticks",
    # Dungeon & Player/World state fields (41: 26..66)
    "dungeon.active_room",
    "dungeon.room_count",
    "dungeon.theme_id",
    "dungeon.max_floor",
    "dungeon.spawn_tier",
    "dungeon.layout_tier",
    "dungeon.floor_transform",
    "dungeon.is_dark_floor",
    "dungeon.start_room",
    "dungeon.stairs_room",
    "dungeon.exit_room",
    "dungeon.key_room",
    "dungeon.fairy_room",
    "dungeon.warp_a_room",
    "dungeon.warp_b_room",
    "dungeon.player_row",
    "dungeon.player_col",
    "dungeon.player_facing",
    "dungeon.last_world_event",
    "dungeon.warning_flags",
    "dungeon.run_outcome",
    "dungeon.turn_count",
    "dungeon.overlay_count",
    "dungeon.quest_complete",
    "dungeon.quest_progress",
    "dungeon.floor_grid",
    "dungeon.item_pool",
    "dungeon.overlay_item",
    "dungeon.overlay_under_tile",
    "dungeon.rooms[0].active",
    "dungeon.rooms[0].template_id",
    "dungeon.rooms[0].flip_flags",
    "dungeon.rooms[0].open_exits",
    "dungeon.rooms[0].secret_exits",
    "dungeon.rooms[0].grid_row",
    "dungeon.rooms[0].grid_col",
    "dungeon.rooms[0].secret_cursor_row",
    "dungeon.rooms[0].secret_cursor_col",
    "dungeon.rooms[0].tiles",
    "dungeon.rooms[0].dark_rows",
    "dungeon.rooms[1].active",
    # Combat, Monsters, Items & SRAM fields (31: 67..97)
    "combat.sword_bonus",
    "combat.shield_bonus",
    "combat.temp_atk_bonus",
    "combat.temp_def_bonus",
    "combat.active_buff",
    "combat.buff_turns",
    "combat.poison_turns",
    "combat.substate",
    "combat.target_kind",
    "combat.target_slot",
    "combat.cursor_row",
    "combat.cursor_col",
    "combat.item_menu_cursor",
    "combat.pending_item_id",
    "combat.last_damage",
    "combat.last_combat_actor",
    "combat.last_orb_scan_result",
    "combat.monster_spawn_counter",
    "combat.fairy_cage_under_tile",
    "combat.replace_class_a",
    "combat.replace_class_b",
    "combat.sram_valid",
    "combat.room_spawn_bucket",
    "combat.room_monster_budget",
    "combat.monsters[0].class_id",
    "combat.monsters[0].room_id",
    "combat.monsters[0].row",
    "combat.monsters[0].col",
    "combat.monsters[0].hp",
    "combat.monsters[0].ai_state",
    "combat.monsters[1].class_id",
)

SCENE_NAMES = {
    0: "TITLE",
    1: "GUILD",
    2: "CONFIG_AVATAR",
    3: "CONFIG_NAME",
    4: "QUEST_SELECT",
    5: "LEVEL_SELECT",
    6: "QUEST_CONFIRM",
    7: "CHARACTER_SHEET",
    8: "ITEM_LOADOUT",
    9: "DUNGEON_READY",
    10: "DUNGEON",
}

_ROM_HASH_CACHE: dict[str, str] = {}
_GIT_INFO_CACHE: tuple[str, bool] | None = None


def bcd_to_int(b: int) -> int:
    return ((b >> 4) * 10) + (b & 0x0F)


def rom_file_sha256(path: Path) -> str:
    """Return cached SHA-256 hex digest of a ROM file on disk."""
    key = str(path.resolve())
    if key not in _ROM_HASH_CACHE:
        _ROM_HASH_CACHE[key] = hashlib.sha256(path.read_bytes()).hexdigest()
    return _ROM_HASH_CACHE[key]


def get_git_build_id() -> tuple[str, bool]:
    """Return cached (HEAD_sha, is_dirty) for build provenance in failure bundles."""
    global _GIT_INFO_CACHE
    if _GIT_INFO_CACHE is None:
        try:
            sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"],
                cwd=str(REPO_ROOT),
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
            dirty_out = subprocess.check_output(
                ["git", "status", "--porcelain"],
                cwd=str(REPO_ROOT),
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
            _GIT_INFO_CACHE = (sha, bool(dirty_out))
        except Exception:  # noqa: BLE001
            _GIT_INFO_CACHE = ("unknown", True)
    return _GIT_INFO_CACHE


# ---------------------------------------------------------------------------
# Symbol Resolution (.noi for GBDK/SDCC, .sym for RGBDS)
# ---------------------------------------------------------------------------

def load_noi_symbols(noi_path: Path = C_NOI_PATH) -> dict[str, int]:
    """Parse GBDK/ASlink `.noi` symbols (`DEF _name 0xADDR`)."""
    if not noi_path.exists():
        raise FileNotFoundError(f"Symbol file not found: {noi_path} (run `cd c_src && make`)")
    out: dict[str, int] = {}
    for line in noi_path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^DEF\s+(\S+)\s+0x([0-9A-Fa-f]+)", line.strip())
        if m:
            out[m.group(1)] = int(m.group(2), 16)
    return out


def load_rgbds_symbols(sym_path: Path = ASM_SYM_PATH) -> dict[str, tuple[int, int]]:
    """Parse RGBDS `.sym` symbols (`BB:AAAA LabelName`)."""
    if not sym_path.exists():
        raise FileNotFoundError(f"Symbol file not found: {sym_path} (run `cd src && make`)")
    out: dict[str, tuple[int, int]] = {}
    for line in sym_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith(";"):
            continue
        parts = line.split()
        if len(parts) == 2 and ":" in parts[0]:
            b_s, a_s = parts[0].split(":", 1)
            out[parts[1]] = (int(b_s, 16), int(a_s, 16))
    return out


# ---------------------------------------------------------------------------
# Compile-Time GameModel Layout Introspection v2 (16-bit offsets, zero hardcoding)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class GameModelLayout:
    base_addr: int
    version: int
    struct_size: int
    offsets: dict[str, int]
    room_stride: int
    monster_stride: int

    def addr(self, field: str) -> int:
        if field not in self.offsets:
            raise KeyError(f"Unknown GameModel layout field: {field!r}")
        return self.base_addr + self.offsets[field]

    def room_field_addr(self, room_idx_0based: int, sub_field: str) -> int:
        """Return WRAM address of `dungeon.rooms[room_idx_0based].<sub_field>`."""
        if not (0 <= room_idx_0based < 9):
            raise IndexError(f"room_idx_0based out of range 0..8: {room_idx_0based}")
        key = f"dungeon.rooms[0].{sub_field}"
        return self.addr(key) + room_idx_0based * self.room_stride

    def monster_field_addr(self, slot_0based: int, sub_field: str) -> int:
        """Return WRAM address of `combat.monsters[slot_0based].<sub_field>`."""
        if not (0 <= slot_0based < 36):
            raise IndexError(f"slot_0based out of range 0..35: {slot_0based}")
        key = f"combat.monsters[0].{sub_field}"
        return self.addr(key) + slot_0based * self.monster_stride

    @classmethod
    def parse(
        cls,
        rom: bytes,
        base_addr: int,
        layout_addr: int,
    ) -> "GameModelLayout":
        expected_fields = len(LAYOUT_FIELDS)
        expected_len = 8 + expected_fields * 2 + 1
        if layout_addr + expected_len > len(rom) or layout_addr >= 0x4000:
            raise RuntimeError(
                f"_g_model_layout at 0x{layout_addr:04X} is outside ROM Bank 0"
            )

        blob = rom[layout_addr : layout_addr + expected_len]
        magic = blob[0:4]
        if magic != LAYOUT_MAGIC:
            raise RuntimeError(
                f"GameModel layout magic mismatch at 0x{layout_addr:04X}: "
                f"got {magic!r}, expected {LAYOUT_MAGIC!r}"
            )
        version = blob[4]
        if version != LAYOUT_VERSION:
            raise RuntimeError(
                f"GameModel layout schema version {version} != harness version {LAYOUT_VERSION}. "
                f"Update LAYOUT_FIELDS in tools/test_harness.py to match c_src/model_layout.c."
            )
        struct_size = blob[5] | (blob[6] << 8)
        field_count = blob[7]
        if field_count != expected_fields:
            raise RuntimeError(
                f"GameModel layout field_count {field_count} != harness count {expected_fields}. "
                f"Sync c_src/model_layout.c and tools/test_harness.py."
            )
        if struct_size == 0 or struct_size > LAYOUT_WRAM_BUDGET_MAX:
            raise RuntimeError(
                f"GameModel sizeof={struct_size} outside valid WRAM budget (1..{LAYOUT_WRAM_BUDGET_MAX})"
            )
        trailer = blob[-1]
        if trailer != LAYOUT_TRAILER:
            raise RuntimeError(
                f"GameModel layout trailer mismatch: got 0x{trailer:02X}, expected 0x{LAYOUT_TRAILER:02X}. "
                f"Field count in c_src/model_layout.c likely diverged from tools/test_harness.py."
            )

        offsets: dict[str, int] = {}
        prev = -1
        for idx, name in enumerate(LAYOUT_FIELDS):
            pos = 8 + idx * 2
            off = blob[pos] | (blob[pos + 1] << 8)
            if off >= struct_size or off <= prev:
                raise RuntimeError(
                    f"Invalid/non-monotonic layout offset for {name}: "
                    f"offset={off}, prev={prev}, sizeof(GameModel)={struct_size}"
                )
            offsets[name] = off
            prev = off

        room_stride = offsets["dungeon.rooms[1].active"] - offsets["dungeon.rooms[0].active"]
        if room_stride <= 0 or offsets["dungeon.rooms[0].active"] + 9 * room_stride > struct_size:
            raise RuntimeError(
                f"Invalid DungeonRoom stride={room_stride} for sizeof(GameModel)={struct_size}"
            )

        monster_stride = offsets["combat.monsters[1].class_id"] - offsets["combat.monsters[0].class_id"]
        if monster_stride <= 0 or offsets["combat.monsters[0].class_id"] + 36 * monster_stride > struct_size:
            raise RuntimeError(
                f"Invalid MonsterSlot stride={monster_stride} for sizeof(GameModel)={struct_size}"
            )

        return cls(
            base_addr=base_addr,
            version=version,
            struct_size=struct_size,
            offsets=offsets,
            room_stride=room_stride,
            monster_stride=monster_stride,
        )

    @classmethod
    def load(
        cls,
        rom_path: Path = C_ROM_PATH,
        noi_path: Path = C_NOI_PATH,
    ) -> "GameModelLayout":
        syms = load_noi_symbols(noi_path)
        for req in ("_g_game", "_g_model_layout"):
            if req not in syms:
                raise RuntimeError(
                    f"Required symbol {req} missing from {noi_path}. "
                    f"Ensure c_src/model_layout.c is linked."
                )
        return cls.parse(rom_path.read_bytes(), syms["_g_game"], syms["_g_model_layout"])


# ---------------------------------------------------------------------------
# Managed Headless PyBoy Session, Chronological Event Log & Savestate Helpers
# ---------------------------------------------------------------------------

class RomSession:
    """Context-managed headless PyBoy session recording a complete chronological
    execution log (ticks, controller taps, direct memory writes, RNG overrides)
    that can be replayed verbatim on a fresh session, plus savestate save/load.
    """

    def __init__(self, rom_path: Path, name: str = "rom") -> None:
        self.rom_path = Path(rom_path)
        self.name = name
        self._pb: PyBoy | None = None
        self.frames_elapsed: int = 0
        self.event_log: list[dict[str, Any]] = []

    def __enter__(self) -> "RomSession":
        if not self.rom_path.exists():
            raise FileNotFoundError(f"ROM not found: {self.rom_path}")
        self._pb = PyBoy(str(self.rom_path), window="null")
        self.frames_elapsed = 0
        self.event_log = []
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._pb is not None:
            self._pb.stop(save=False)
            self._pb = None

    @property
    def is_open(self) -> bool:
        return self._pb is not None

    @property
    def pb(self) -> PyBoy:
        if self._pb is None:
            raise RuntimeError(f"RomSession({self.name}) is not open")
        return self._pb

    def _tick_raw(self, frames: int) -> None:
        for _ in range(frames):
            self.pb.tick()
            self.frames_elapsed += 1

    def _write_u8_raw(self, addr: int, val: int) -> None:
        self.pb.memory[addr] = val & 0xFF

    def tick(self, frames: int = 1) -> None:
        """Advance emulator by `frames` and record chronologically (coalescing adjacent ticks)."""
        if frames <= 0:
            return
        self._tick_raw(frames)
        if self.event_log and self.event_log[-1].get("op") == "tick":
            self.event_log[-1]["frames"] += frames
        else:
            self.event_log.append({"op": "tick", "frames": frames})

    def tap(self, button: str, hold: int = 6, wait: int = 30) -> None:
        """Press/release `button` with deterministic hold/wait and record chronologically."""
        self.event_log.append({"op": "tap", "button": button, "hold": hold, "wait": wait})
        self.pb.button_press(button)
        self._tick_raw(hold)
        self.pb.button_release(button)
        self._tick_raw(wait)

    def replay(self, steps: Iterable[tuple[Any, ...]]) -> None:
        """Replay a compact input sequence."""
        for step in steps:
            if step[0] == "wait":
                self.tick(int(step[1]))
            elif len(step) == 1:
                self.tap(str(step[0]))
            elif len(step) == 3:
                self.tap(str(step[0]), int(step[1]), int(step[2]))
            else:
                raise ValueError(f"Invalid replay step: {step!r}")

    def read_u8(self, addr: int) -> int:
        return int(self.pb.memory[addr])

    def write_u8(self, addr: int, val: int) -> None:
        v = val & 0xFF
        self._write_u8_raw(addr, v)
        self.event_log.append({"op": "write_u8", "addr": f"0x{addr:04X}", "val": f"0x{v:02X}"})

    def read_u16_le(self, addr: int) -> int:
        return self.read_u8(addr) | (self.read_u8(addr + 1) << 8)

    def write_u16_le(self, addr: int, val: int) -> None:
        v = val & 0xFFFF
        self._write_u8_raw(addr, v & 0xFF)
        self._write_u8_raw(addr + 1, (v >> 8) & 0xFF)
        self.event_log.append({"op": "write_u16_le", "addr": f"0x{addr:04X}", "val": f"0x{v:04X}"})

    def record_rng_seed(self, target: str, addr: int, seed: int) -> None:
        """Write 16-bit LE RNG seed and log an explicit `seed_rng` event chronologically."""
        v = seed & 0xFFFF
        self._write_u8_raw(addr, v & 0xFF)
        self._write_u8_raw(addr + 1, (v >> 8) & 0xFF)
        self.event_log.append({
            "op": "seed_rng",
            "target": target,
            "addr": f"0x{addr:04X}",
            "seed": f"0x{v:04X}",
        })

    def replay_event_log(self, events: Iterable[dict[str, Any]]) -> None:
        """Replay a saved chronological `event_log` verbatim onto this session."""
        for ev in events:
            op = ev.get("op")
            if op == "tick":
                self.tick(int(ev["frames"]))
            elif op == "tap":
                self.tap(str(ev["button"]), int(ev["hold"]), int(ev["wait"]))
            elif op == "write_u8":
                self.write_u8(int(str(ev["addr"]), 0), int(str(ev["val"]), 0))
            elif op == "write_u16_le":
                self.write_u16_le(int(str(ev["addr"]), 0), int(str(ev["val"]), 0))
            elif op == "seed_rng":
                self.record_rng_seed(
                    str(ev.get("target", "ROM")),
                    int(str(ev["addr"]), 0),
                    int(str(ev["seed"]), 0),
                )
            else:
                raise ValueError(f"Unknown event_log op: {op!r} in {ev!r}")

    def read_bytes(self, addr: int, count: int) -> bytes:
        return bytes(self.read_u8(addr + i) for i in range(count))

    def save_state_file(self, path: Path) -> Path:
        """Save a PyBoy emulator savestate for post-failure reproduction."""
        path.parent.mkdir(parents=True, exist_ok=True)
        buf = io.BytesIO()
        self.pb.save_state(buf)
        path.write_bytes(buf.getvalue())
        return path

    def load_state_file(self, path: Path) -> None:
        """Restore a PyBoy emulator savestate captured by `save_state_file()`."""
        if not path.exists():
            raise FileNotFoundError(f"Savestate not found: {path}")
        buf = io.BytesIO(path.read_bytes())
        self.pb.load_state(buf)

    def capture_screen(self, save_path: Path | None = None, scale: int = 3) -> tuple[str, int]:
        """Return (sha256_12, distinct_shades) and optionally save an upscaled PNG."""
        img = self.pb.screen.image
        digest = hashlib.sha256(img.tobytes()).hexdigest()[:12]
        shades = len(set(img.get_flattened_data()))
        if save_path is not None:
            save_path.parent.mkdir(parents=True, exist_ok=True)
            img.resize((img.width * scale, img.height * scale), resample=0).save(save_path)
        return digest, shades


# ---------------------------------------------------------------------------
# Deterministic RNG Inspection & Seeding
# ---------------------------------------------------------------------------

def read_asm_rng(session: RomSession) -> int:
    return session.read_u16_le(ASM_WRAM_RNG_ADDR)


def seed_asm_rng(session: RomSession, seed: int) -> None:
    """Seed original ASM ROM's 16-bit LCG WRAM ($C011-$C012) without modifying ROM bytes."""
    session.record_rng_seed("ASM", ASM_WRAM_RNG_ADDR, seed)


def read_c_rng(session: RomSession, layout: GameModelLayout) -> int:
    return session.read_u16_le(layout.addr("rng_state"))


def seed_c_rng(session: RomSession, layout: GameModelLayout, seed: int) -> None:
    """Seed C build's GameModel.rng_state via compile-time layout descriptor."""
    session.record_rng_seed("C", layout.addr("rng_state"), seed)


# ---------------------------------------------------------------------------
# Normalized State Extraction (Menus & Dungeon — ASM Oracle vs C Build)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class MenuSnapshot:
    source: str
    scene_raw: Any
    guild_cursor: int
    map_selection: int
    quest_type: int
    quest_level: int
    quest_target: int
    name: bytes
    hp: int
    max_hp: int
    attack: int
    defense: int
    lucky: int
    inventory: tuple[int, ...]
    rng_state: int
    extra: dict[str, Any]


@dataclass(frozen=True)
class DungeonRoomSnapshot:
    room_id: int
    template_id: int
    flip_flags: int
    open_exits: int
    secret_exits: int
    tiles: tuple[tuple[int, ...], ...]       # 8 x 10 raw bytes
    dark_rows: tuple[int, ...]               # 8 x 10-bit masks (bit col = 1 if dark)
    grid_row: int = 0
    grid_col: int = 0
    secret_cursor_row: tuple[int, ...] = (0x80, 0x80, 0x80, 0x80)
    secret_cursor_col: tuple[int, ...] = (0x80, 0x80, 0x80, 0x80)


@dataclass(frozen=True)
class DungeonSnapshot:
    source: str
    floor: int
    theme_id: int
    max_floor: int
    spawn_tier: int
    layout_tier: int
    floor_transform: int
    is_dark_floor: int
    room_count: int
    active_room: int
    start_room: int
    stairs_room: int
    exit_room: int
    key_room: int
    fairy_room: int
    warp_a_room: int
    warp_b_room: int
    player_row: int
    player_col: int
    floor_grid: tuple[int, ...]              # 64 bytes (8x8)
    overlay_items: tuple[int, ...]           # 64 bytes (slot 1..63)
    rooms: tuple[DungeonRoomSnapshot, ...]   # `room_count` active rooms
    rng_state: int
    hp: int = 0
    player_facing: int = 3
    quest_complete: int = 0
    quest_progress: int = 0
    turn_count: int | None = None
    last_world_event: int | None = None
    warning_flags: int | None = None
    run_outcome: int | None = None


@dataclass(frozen=True)
class MonsterSnapshot:
    slot: int
    class_id: int
    room_id: int
    row: int
    col: int
    hp: int
    ai_state: int


def extract_asm_monsters(session: RomSession) -> tuple[MonsterSnapshot, ...]:
    """Read active monsters from ASM WRAM $C5C0-$C7FF (36 x 16-byte slots)."""
    out: list[MonsterSnapshot] = []
    for slot in range(36):
        base = 0xC5C0 + slot * 16
        cls_id = session.read_u8(base + 0x00)
        if cls_id != 0:
            out.append(
                MonsterSnapshot(
                    slot=slot,
                    class_id=cls_id,
                    room_id=session.read_u8(base + 0x01),
                    row=session.read_u8(base + 0x02),
                    col=session.read_u8(base + 0x03),
                    hp=bcd_to_int(session.read_u8(base + 0x06)),
                    ai_state=session.read_u8(base + 0x0F),
                )
            )
    return tuple(out)


def extract_c_monsters(session: RomSession, layout: GameModelLayout) -> tuple[MonsterSnapshot, ...]:
    """Read active monsters from C WRAM via `_g_model_layout` v3."""
    out: list[MonsterSnapshot] = []
    for slot in range(36):
        cls_id = session.read_u8(layout.monster_field_addr(slot, "class_id"))
        if cls_id != 0:
            out.append(
                MonsterSnapshot(
                    slot=slot,
                    class_id=cls_id,
                    room_id=session.read_u8(layout.monster_field_addr(slot, "room_id")),
                    row=session.read_u8(layout.monster_field_addr(slot, "row")),
                    col=session.read_u8(layout.monster_field_addr(slot, "col")),
                    hp=session.read_u8(layout.monster_field_addr(slot, "hp")),
                    ai_state=session.read_u8(layout.monster_field_addr(slot, "ai_state")),
                )
            )
    return tuple(out)


def extract_asm_menu_state(session: RomSession) -> MenuSnapshot:
    qtype = session.read_u8(0xC101)
    tgt_addr = {1: 0xC16B, 2: 0xC16E, 3: 0xC16D, 4: 0xC170}.get(qtype)
    tgt = bcd_to_int(session.read_u8(tgt_addr)) if tgt_addr else 0
    return MenuSnapshot(
        source="ASM",
        scene_raw=(session.read_u8(0xC008), session.read_u8(0xC009)),
        guild_cursor=session.read_u8(0xC02B),
        map_selection=session.read_u8(0xC02B) + 1,
        quest_type=qtype,
        quest_level=session.read_u8(0xC102),
        quest_target=tgt,
        name=session.read_bytes(0xC138, 8),
        hp=bcd_to_int(session.read_u8(0xC120)),
        max_hp=bcd_to_int(session.read_u8(0xC124)),
        attack=bcd_to_int(session.read_u8(0xC121)),
        defense=bcd_to_int(session.read_u8(0xC122)),
        lucky=bcd_to_int(session.read_u8(0xC123)),
        inventory=tuple(session.read_u8(0xC140 + i) for i in range(4)),
        rng_state=read_asm_rng(session),
        extra={"frames": session.frames_elapsed},
    )


def extract_c_menu_state(session: RomSession, layout: GameModelLayout) -> MenuSnapshot:
    row = session.read_u8(layout.addr("ui.map_row"))
    col = session.read_u8(layout.addr("ui.map_col"))
    map_sel = (2 if col == 0 else 3) if row == 0 else (1 if col == 0 else 4)
    scene_id = session.read_u8(layout.addr("scene"))
    return MenuSnapshot(
        source="C",
        scene_raw=(scene_id, SCENE_NAMES.get(scene_id, "?")),
        guild_cursor=session.read_u8(layout.addr("ui.guild_cursor")),
        map_selection=map_sel,
        quest_type=session.read_u8(layout.addr("quest.quest_type")),
        quest_level=session.read_u8(layout.addr("quest.quest_level")),
        quest_target=session.read_u8(layout.addr("quest.quest_target")),
        name=session.read_bytes(layout.addr("profile.name"), 8),
        hp=session.read_u8(layout.addr("stats.hp")),
        max_hp=session.read_u8(layout.addr("stats.max_hp")),
        attack=session.read_u8(layout.addr("stats.attack")),
        defense=session.read_u8(layout.addr("stats.defense")),
        lucky=session.read_u8(layout.addr("stats.lucky")),
        inventory=tuple(session.read_u8(layout.addr("inventory") + i) for i in range(4)),
        rng_state=read_c_rng(session, layout),
        extra={
            "frames": session.frames_elapsed,
            "loadout_revealed": session.read_u8(layout.addr("ui.loadout_revealed")),
            "confirm_cursor": session.read_u8(layout.addr("ui.confirm_cursor")),
        },
    )


def extract_c_dungeon_state(session: RomSession, layout: GameModelLayout) -> DungeonSnapshot:
    room_count = session.read_u8(layout.addr("dungeon.room_count"))
    rooms: list[DungeonRoomSnapshot] = []
    for idx in range(min(room_count, 9)):
        tiles_base = layout.room_field_addr(idx, "tiles")
        dark_base = layout.room_field_addr(idx, "dark_rows")
        grid = tuple(
            tuple(session.read_u8(tiles_base + r * 10 + c) for c in range(10))
            for r in range(8)
        )
        dark = tuple(session.read_u16_le(dark_base + r * 2) for r in range(8))
        scr_base = layout.room_field_addr(idx, "secret_cursor_row")
        scc_base = layout.room_field_addr(idx, "secret_cursor_col")
        rooms.append(
            DungeonRoomSnapshot(
                room_id=session.read_u8(layout.room_field_addr(idx, "active")),
                template_id=session.read_u8(layout.room_field_addr(idx, "template_id")),
                flip_flags=session.read_u8(layout.room_field_addr(idx, "flip_flags")),
                open_exits=session.read_u8(layout.room_field_addr(idx, "open_exits")),
                secret_exits=session.read_u8(layout.room_field_addr(idx, "secret_exits")),
                tiles=grid,
                dark_rows=dark,
                grid_row=session.read_u8(layout.room_field_addr(idx, "grid_row")),
                grid_col=session.read_u8(layout.room_field_addr(idx, "grid_col")),
                secret_cursor_row=tuple(session.read_u8(scr_base + d) for d in range(4)),
                secret_cursor_col=tuple(session.read_u8(scc_base + d) for d in range(4)),
            )
        )
    return DungeonSnapshot(
        source="C",
        floor=session.read_u8(layout.addr("current_floor")),
        theme_id=session.read_u8(layout.addr("dungeon.theme_id")),
        max_floor=session.read_u8(layout.addr("dungeon.max_floor")),
        spawn_tier=session.read_u8(layout.addr("dungeon.spawn_tier")),
        layout_tier=session.read_u8(layout.addr("dungeon.layout_tier")),
        floor_transform=session.read_u8(layout.addr("dungeon.floor_transform")),
        is_dark_floor=session.read_u8(layout.addr("dungeon.is_dark_floor")),
        room_count=room_count,
        active_room=session.read_u8(layout.addr("dungeon.active_room")),
        start_room=session.read_u8(layout.addr("dungeon.start_room")),
        stairs_room=session.read_u8(layout.addr("dungeon.stairs_room")),
        exit_room=session.read_u8(layout.addr("dungeon.exit_room")),
        key_room=session.read_u8(layout.addr("dungeon.key_room")),
        fairy_room=session.read_u8(layout.addr("dungeon.fairy_room")),
        warp_a_room=session.read_u8(layout.addr("dungeon.warp_a_room")),
        warp_b_room=session.read_u8(layout.addr("dungeon.warp_b_room")),
        player_row=session.read_u8(layout.addr("dungeon.player_row")),
        player_col=session.read_u8(layout.addr("dungeon.player_col")),
        floor_grid=tuple(session.read_u8(layout.addr("dungeon.floor_grid") + i) for i in range(64)),
        overlay_items=tuple(session.read_u8(layout.addr("dungeon.overlay_item") + i) for i in range(64)),
        rooms=tuple(rooms),
        rng_state=read_c_rng(session, layout),
        hp=session.read_u8(layout.addr("stats.hp")),
        player_facing=session.read_u8(layout.addr("dungeon.player_facing")),
        quest_complete=session.read_u8(layout.addr("dungeon.quest_complete")),
        quest_progress=session.read_u8(layout.addr("dungeon.quest_progress")),
        turn_count=session.read_u16_le(layout.addr("dungeon.turn_count")),
        last_world_event=session.read_u8(layout.addr("dungeon.last_world_event")),
        warning_flags=session.read_u8(layout.addr("dungeon.warning_flags")),
        run_outcome=session.read_u8(layout.addr("dungeon.run_outcome")),
    )


def _asm_dark_bit(session: RomSession, tile_wram_addr: int) -> int:
    """Decode ASM $C460 darkness bit for a room tile WRAM address ($C800..$CAFF)."""
    bit_pos = tile_wram_addr & 7
    if bit_pos == 0:
        bit_pos = 8
    byte_idx = (tile_wram_addr >> 3) & 0xFF
    val = session.read_u8(0xC460 + byte_idx)
    for _ in range(bit_pos):
        val = ((val >> 1) | ((val & 1) << 7)) & 0xFF
    return val & 1


def extract_asm_dungeon_state(session: RomSession) -> DungeonSnapshot:
    room_count = session.read_u8(0xC421)
    rooms: list[DungeonRoomSnapshot] = []
    for rid in range(1, min(room_count, 9) + 1):
        hdr = session.read_u16_le(0x206B + 2 * rid)
        base = session.read_u16_le(0x2047 + 2 * rid)
        all_ex = session.read_u8(hdr + 0x03) & 0x0F
        open_ex = session.read_u8(hdr + 0x0D) & 0x0F
        grid_rows: list[tuple[int, ...]] = []
        dark_rows: list[int] = []
        for r in range(8):
            row_vals = []
            dmask = 0
            for c in range(10):
                addr = base + r * 32 + c
                row_vals.append(session.read_u8(addr))
                if _asm_dark_bit(session, addr):
                    dmask |= (1 << c)
            grid_rows.append(tuple(row_vals))
            dark_rows.append(dmask)
        gpos = session.read_u8(hdr + 0x0E)
        sc_rows = tuple(session.read_u8(hdr + 0x18 + 2 * d) for d in range(4))
        sc_cols = tuple(session.read_u8(hdr + 0x19 + 2 * d) for d in range(4))
        rooms.append(
            DungeonRoomSnapshot(
                room_id=rid,
                template_id=session.read_u8(hdr + 0x01),
                flip_flags=session.read_u8(hdr + 0x02),
                open_exits=open_ex,
                secret_exits=all_ex & (~open_ex) & 0x0F,
                tiles=tuple(grid_rows),
                dark_rows=tuple(dark_rows),
                grid_row=(gpos >> 3) & 0x07,
                grid_col=gpos & 0x07,
                secret_cursor_row=sc_rows,
                secret_cursor_col=sc_cols,
            )
        )
    return DungeonSnapshot(
        source="ASM",
        floor=bcd_to_int(session.read_u8(0xC104)),
        theme_id=session.read_u8(0xC107),
        max_floor=bcd_to_int(session.read_u8(0xC114)),
        spawn_tier=session.read_u8(0xC105),
        layout_tier=session.read_u8(0xC106),
        floor_transform=session.read_u8(0xC200),
        is_dark_floor=session.read_u8(0xC116),
        room_count=room_count,
        active_room=session.read_u8(0xC500),
        start_room=session.read_u8(0xC422),
        stairs_room=session.read_u8(0xC423),
        exit_room=session.read_u8(0xC424),
        key_room=session.read_u8(0xC425),
        fairy_room=session.read_u8(0xC426),
        warp_a_room=session.read_u8(0xC427),
        warp_b_room=session.read_u8(0xC428),
        player_row=session.read_u8(0xC503),
        player_col=session.read_u8(0xC504),
        floor_grid=tuple(session.read_u8(0xC4C0 + i) for i in range(64)),
        overlay_items=tuple(session.read_u8(0xD500 + i) for i in range(64)),
        rooms=tuple(rooms),
        rng_state=read_asm_rng(session),
        hp=bcd_to_int(session.read_u8(0xC120)),
        player_facing=session.read_u8(0xC510),
        quest_complete=1 if session.read_u8(0xC103) >= 2 else 0,
    )


# ---------------------------------------------------------------------------
# Common Boot Sequences
# ---------------------------------------------------------------------------

def boot_asm_to_guild(session: RomSession) -> None:
    session.replay([
        ("wait", 500),
        ("start", 10, 60),
        ("start", 10, 60),
    ])
    snap = extract_asm_menu_state(session)
    if snap.scene_raw != (4, 2):
        raise AssertionError(f"ASM failed to reach Guild (4, 2); got {snap.scene_raw}")


def boot_c_to_guild(session: RomSession, layout: GameModelLayout) -> None:
    session.tick(150)
    snap0 = extract_c_menu_state(session, layout)
    if snap0.scene_raw[0] != 0:
        raise AssertionError(f"C build did not boot on SCENE_TITLE (0); got {snap0.scene_raw}")
    session.tap("start", hold=6, wait=25)
    snap1 = extract_c_menu_state(session, layout)
    if snap1.scene_raw[0] != 1:
        raise AssertionError(f"C build failed to reach SCENE_GUILD (1); got {snap1.scene_raw}")


# ---------------------------------------------------------------------------
# Failure Reproduction Bundle Capture
# ---------------------------------------------------------------------------

def _sanitize_name(text: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_")
    return clean[:64] or "failure"


def capture_failure_bundle(
    suite_name: str,
    label: str,
    detail: str,
    seed: int | None = None,
    repro_cmd: str | None = None,
    state_diff: dict[str, Any] | None = None,
    sessions: Iterable[RomSession] = (),
    out_root: Path = FAILURE_ROOT,
) -> Path:
    """Persist structured, replayable reproduction artifacts (git commit ID, ROM
    SHA-256 hashes, seed, state diff, chronological event_log, PyBoy savestates,
    and screenshots) for a failing test check.
    """
    bundle_dir = out_root / _sanitize_name(suite_name) / _sanitize_name(label)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    git_commit, git_dirty = get_git_build_id()

    session_meta: list[dict[str, Any]] = []
    for sess in sessions:
        if not sess.is_open:
            continue
        sname = _sanitize_name(sess.name)
        st_path = sess.save_state_file(bundle_dir / f"{sname}.state")
        digest, shades = sess.capture_screen(bundle_dir / f"{sname}_screen.png")
        session_meta.append({
            "name": sess.name,
            "rom": str(sess.rom_path),
            "rom_sha256": rom_file_sha256(sess.rom_path),
            "frames_elapsed": sess.frames_elapsed,
            "event_log": list(sess.event_log),
            "savestate": st_path.name,
            "screenshot": f"{sname}_screen.png",
            "screen_hash": digest,
            "screen_shades": shades,
        })

    payload = {
        "schema_version": 2,
        "suite": suite_name,
        "label": label,
        "detail": detail,
        "git_commit": git_commit,
        "git_dirty": git_dirty,
        "seed": f"0x{seed:04X}" if seed is not None else None,
        "repro_cmd": repro_cmd,
        "state_diff": state_diff,
        "sessions": session_meta,
    }
    (bundle_dir / "repro.json").write_text(
        json.dumps(payload, indent=2, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return bundle_dir


# ---------------------------------------------------------------------------
# Explicit Assertion Taxonomy & Diagnostics
# ---------------------------------------------------------------------------

class CheckRecorder:
    """Records EQUIV, REPRO, EXACT, INVARIANT, and SMOKE checks with automatic
    failure reproduction bundle capture.
    """

    def __init__(self, suite_name: str) -> None:
        self.suite_name = suite_name
        self.counts = {
            "EQUIV": 0,
            "REPRO": 0,
            "EXACT": 0,
            "INVARIANT": 0,
            "SMOKE": 0,
        }
        self.failures: list[str] = []
        self._repro_seed: int | None = None
        self._repro_cmd: str | None = None
        self._repro_sessions: tuple[RomSession, ...] = ()

    def set_repro_context(
        self,
        sessions: Iterable[RomSession] = (),
        seed: int | None = None,
        repro_cmd: str | None = None,
    ) -> None:
        self._repro_sessions = tuple(sessions)
        self._repro_seed = seed
        self._repro_cmd = repro_cmd

    def clear_repro_context(self) -> None:
        self._repro_sessions = ()
        self._repro_seed = None
        self._repro_cmd = None

    def _record(
        self,
        tier: str,
        label: str,
        ok: bool,
        detail: str = "",
        state_diff: dict[str, Any] | None = None,
    ) -> None:
        if ok:
            self.counts[tier] += 1
            suffix = f" ({detail})" if detail else ""
            print(f"  PASS [{tier:9s}] {label}{suffix}")
        else:
            bundle_note = ""
            if self._repro_sessions or self._repro_seed is not None or state_diff is not None:
                bdir = capture_failure_bundle(
                    suite_name=self.suite_name,
                    label=label,
                    detail=detail,
                    seed=self._repro_seed,
                    repro_cmd=self._repro_cmd,
                    state_diff=state_diff,
                    sessions=self._repro_sessions,
                )
                bundle_note = f" [repro: {bdir}]"
            msg = f"  FAIL [{tier:9s}] {label}: {detail}{bundle_note}"
            print(msg)
            self.failures.append(msg)

    def equiv(
        self,
        label: str,
        c_val: Any,
        asm_val: Any,
        detail: str = "",
        state_diff: dict[str, Any] | None = None,
    ) -> None:
        """Cross-implementation equivalence check (C build vs. ASM oracle)."""
        ok = c_val == asm_val
        info = detail if ok else f"C={c_val!r} != ASM={asm_val!r}" + (f" ({detail})" if detail else "")
        diff = state_diff if not ok else None
        if not ok and diff is None:
            diff = {"ASM": asm_val, "C": c_val}
        self._record("EQUIV", label, ok, info, state_diff=diff)

    def equiv_match(
        self,
        label: str,
        asm_snap: Any,
        c_snap: Any,
        fields: Iterable[str],
        expected: tuple[Any, ...] | None = None,
    ) -> None:
        """Cross-implementation multi-field equivalence check (ASM oracle vs. C build)."""
        flist = list(fields)
        asm_vals = tuple(getattr(asm_snap, f) for f in flist)
        c_vals = tuple(getattr(c_snap, f) for f in flist)
        ok = (asm_vals == c_vals) and (expected is None or c_vals == expected)
        if ok:
            desc = ", ".join(f"{k}={v!r}" for k, v in zip(flist, c_vals))
            self._record("EQUIV", label, True, desc)
        else:
            diff: dict[str, Any] = {
                "ASM": dict(zip(flist, asm_vals)),
                "C": dict(zip(flist, c_vals)),
            }
            if expected is not None:
                diff["expected"] = dict(zip(flist, expected))
            info = f"ASM={diff['ASM']} | C={diff['C']}"
            if expected is not None:
                info += f" | expected={diff['expected']}"
            self._record("EQUIV", label, False, info, state_diff=diff)

    def repro(
        self,
        label: str,
        run1: Any,
        run2: Any,
        detail: str = "",
        state_diff: dict[str, Any] | None = None,
    ) -> None:
        """Same-seed reproducibility / replay / savestate-restore check."""
        ok = run1 == run2
        info = detail if ok else f"run1={run1!r} != run2={run2!r}" + (f" ({detail})" if detail else "")
        diff = state_diff if not ok else None
        if not ok and diff is None:
            diff = {"run1": run1, "run2": run2}
        self._record("REPRO", label, ok, info, state_diff=diff)

    def exact(
        self,
        label: str,
        actual: Any,
        expected: Any,
        detail: str = "",
        state_diff: dict[str, Any] | None = None,
    ) -> None:
        """Single-build exact value / scene / table assertion."""
        ok = actual == expected
        info = detail if ok else f"actual={actual!r} != expected={expected!r}" + (f" ({detail})" if detail else "")
        diff = state_diff if not ok else None
        if not ok and diff is None:
            diff = {"actual": actual, "expected": expected}
        self._record("EXACT", label, ok, info, state_diff=diff)

    def exact_match(
        self,
        label: str,
        asm_snap: Any,
        c_snap: Any,
        fields: Iterable[str],
        expected: tuple[Any, ...] | None = None,
    ) -> None:
        """Backwards-compatible alias for `equiv_match()`."""
        self.equiv_match(label, asm_snap, c_snap, fields, expected=expected)

    def invariant(
        self,
        label: str,
        cond: bool,
        detail: str = "",
        state_diff: dict[str, Any] | None = None,
    ) -> None:
        self._record("INVARIANT", label, cond, detail, state_diff=state_diff if not cond else None)

    def smoke(self, label: str, cond: bool, detail: str = "") -> None:
        self._record("SMOKE", label, cond, detail)

    def finish(self) -> int:
        total = sum(self.counts.values())
        summary = (
            f"[{self.suite_name}] "
            f"passed={total} (EQUIV={self.counts['EQUIV']}, REPRO={self.counts['REPRO']}, "
            f"EXACT={self.counts['EXACT']}, INVARIANT={self.counts['INVARIANT']}, "
            f"SMOKE={self.counts['SMOKE']}), failed={len(self.failures)}"
        )
        print(summary)
        return 1 if self.failures else 0
