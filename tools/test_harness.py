#!/usr/bin/env python3
"""Reusable emulator, symbol, layout-introspection, RNG, failure-capture,
chronological replay, readiness, and assertion utilities for Cave Noire tests.

Design goals:
  - Small, composable primitives (no heavyweight test framework).
  - Zero silent hardcoded C struct offsets: reads `_g_model_layout` v3 (16-bit
    offsets & struct size up to 65535 B) emitted at compile time by SDCC
    (`c_src/model_layout.c`) and validates magic/version/field_count/bounds
    before inspecting `_g_game`.
  - Complete chronological operation logging & verbatim replay on `RomSession`:
    ticks, taps, button press/release, memory writes (u8/u16/bytes), justified
    RNG overrides, and MBC5 SRAM reads/writes.
  - Strict readiness helpers (`wait_asm_ready`, `wait_c_ready`, `tap_asm`,
    `tap_c`) that require explicit acceptable terminal states and raise
    `ReadinessTimeoutError` with full state diagnostics on timeout.
  - Explicit assertion taxonomy AND separate scenario outcome tracking:
      Assertions: EQUIV, REPRO, EXACT, INVARIANT, SMOKE
      Outcomes:   PASS, FAIL, FIXTURE_FAIL, XFAIL (known divergence),
                  XPASS, SKIP (mandatory skips fail the gate)
  - Complete failure/divergence reproduction bundles (schema v3): git commit,
    ROM SHA-256 hashes, seed, action/first-divergence/before-after state,
    chronological event_log, RNG interventions, CLI repro command, PyBoy
    savestates, and screenshots under `scratch/test_failures/`.
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import io
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator

from pyboy import PyBoy

REPO_ROOT = Path(__file__).resolve().parent.parent
ASM_ROM_PATH = REPO_ROOT / "src" / "game.gb"
ASM_SYM_PATH = REPO_ROOT / "src" / "game.sym"
ASM_DET_ROM_PATH = REPO_ROOT / "src" / "asm_deterministic.gb"
ASM_DET_SYM_PATH = REPO_ROOT / "src" / "asm_deterministic.sym"
C_ROM_PATH = REPO_ROOT / "c_src" / "cave_noire_c.gb"
C_NOI_PATH = REPO_ROOT / "c_src" / "cave_noire_c.noi"
C_DET_ROM_PATH = REPO_ROOT / "c_src" / "cave_noire_c_deterministic.gb"
C_DET_NOI_PATH = REPO_ROOT / "c_src" / "cave_noire_c_deterministic.noi"
FAILURE_ROOT = REPO_ROOT / "scratch" / "test_failures"

# Original ASM WRAM RNG address ($C011-$C012, 16-bit LCG state)
ASM_WRAM_RNG_ADDR = 0xC011

RNG_SITE_NAMES: dict[int, str] = {
    0: "UNKNOWN_OR_IDLE",
    1: "FLOOR_TRANSFORM",
    2: "FLOOR_LAYOUT",
    3: "ROOM_HFLIP",
    4: "ROOM_VFLIP",
    5: "ROOM_TEMPLATE",
    6: "TIER5_ROOM",
    7: "CORRIDOR_POS",
    8: "WEIGHTED_ITEM",
    9: "BONUS_ROOM",
    10: "GOLD_AMOUNT",
    11: "COMBAT_MERCY",
    12: "COMBAT_TABLE",
    13: "CLEAR_CUTSCENE",
}

# Maps ASM return PC (pushed on stack by `call $0455`/`call $0456`, i.e. call_pc + 3)
# to semantic CN_RNG_SITE_* ID.
ASM_RET_PC_TO_RNG_SITE: dict[int, int] = {
    0x05E5: 0,   # Bank 0 $05E2: per-VBlank idle tick (suppressed in asm_deterministic.gb)
    0x117B: 1,   # Bank 0 $1178: floor symmetry transform
    0x132E: 2,   # Bank 0 $132B: floor layout index
    0x13A2: 3,   # Bank 0 $139F: room H-flip
    0x13B1: 4,   # Bank 0 $13AE: room V-flip
    0x13D0: 5,   # Bank 0 $13CD: room template pick
    0x2321: 6,   # Bank 0 $231E: 5+ room tier-5 assignment
    0x2554: 7,   # Bank 0 $2551: corridor overlap coordinate
    0x742A: 8,   # Bank 1 $7427: weighted item pick (tree blessing + floor chests)
    0x7491: 9,   # Bank 1 $748E: bonus-slot eligible room pick
    0x50FA: 10,  # Bank 1 $50F7: gold pile amount
    0x5C2A: 11,  # Bank 1 $5C27: room-entry mercy combat damage
    0x5C32: 12,  # Bank 1 $5C2F: combat damage table roll
    0x16E1: 13,  # Bank 0 $16DE: Quest Clear celebration cutscene (ASM-only)
}

LAYOUT_MAGIC = b"CNLY"
LAYOUT_VERSION = 9
LAYOUT_TRAILER = 0xA5
LAYOUT_WRAM_BUDGET_MAX = 4096

LAYOUT_FIELDS = (
    # Core & Menu fields (28: 0..27)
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
    "ui.config_option",
    "ui.config_confirm",
    "ui.name_grid_row",
    "ui.name_grid_col",
    "ui.loadout_revealed",
    "ui.loadout_timer",
    "ui.frame_ticks",
    "ui.bgm_muted",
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
    "dungeon.visited_rooms",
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
    # Combat, Monsters, Items & SRAM fields (33: 67..99)
    "combat.sword_bonus",
    "combat.shield_bonus",
    "combat.temp_atk_bonus",
    "combat.temp_def_bonus",
    "combat.active_buff",
    "combat.buff_turns",
    "combat.poison_turns",
    "combat.substate",
    "combat.auto_target_pending",
    "combat.room_entry_mercy",
    "combat.target_kind",
    "combat.target_slot",
    "combat.cursor_row",
    "combat.cursor_col",
    "combat.item_menu_cursor",
    "combat.item_menu_action",
    "combat.popup_kind",
    "combat.stat_popup_kind",
    "combat.pending_pickup_id",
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
    "combat.monsters[0].anim_state",
    "combat.monsters[0].anim_mask",
    "combat.monsters[0].hp",
    "combat.monsters[0].attack",
    "combat.monsters[0].combat_table",
    "combat.monsters[0].defense",
    "combat.monsters[0].drop_item",
    "combat.monsters[0].flags",
    "combat.monsters[0].extra_state",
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
    11: "CONFIG_MENU",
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
    anim_active_addr: int | None = None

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
        anim_active_addr: int | None = None,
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
            anim_active_addr=anim_active_addr,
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
        return cls.parse(
            rom_path.read_bytes(),
            syms["_g_game"],
            syms["_g_model_layout"],
            anim_active_addr=syms.get("_g_anim_active"),
        )


# ---------------------------------------------------------------------------
# Harness Integrity Exceptions
# ---------------------------------------------------------------------------

class ReadinessTimeoutError(RuntimeError):
    """Raised when an emulator session fails to reach an acceptable terminal state."""

    def __init__(self, message: str, diagnostics: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.diagnostics: dict[str, Any] = diagnostics or {}


class FixtureError(RuntimeError):
    """Raised when a mandatory test precondition/fixture cannot be established."""

    def __init__(self, label: str, detail: str = "") -> None:
        msg = f"{label}: {detail}" if detail else label
        super().__init__(msg)
        self.label = label
        self.detail = detail


class RngInstrumentationError(RuntimeError):
    """Raised when deterministic RNG tracing detects missing/unknown call sites,
    corrupt log metadata, or unbalanced emulator hooks.
    """


class RngLogOverflowError(RngInstrumentationError):
    """Raised when the deterministic C RNG ring buffer overflows without being consumed."""


# ---------------------------------------------------------------------------
# Managed Headless PyBoy Session, Chronological Event Log & Savestate Helpers
# ---------------------------------------------------------------------------

class RomSession:
    """Context-managed headless PyBoy session recording a complete chronological
    execution log (ticks, controller taps, raw press/release, memory writes,
    justified RNG overrides, and SRAM writes) that can be replayed verbatim on
    a fresh session, plus savestate save/load.
    """

    def __init__(self, rom_path: Path, name: str = "rom", *, load_disk_sram: bool | None = None) -> None:
        self.rom_path = Path(rom_path)
        self.name = name
        self.load_disk_sram = load_disk_sram
        self._pb: PyBoy | None = None
        self.frames_elapsed: int = 0
        self.event_log: list[dict[str, Any]] = []
        self.rng_interventions: list[dict[str, Any]] = []

    def __enter__(self) -> "RomSession":
        if not self.rom_path.exists():
            raise FileNotFoundError(f"ROM not found: {self.rom_path}")
        # For canonical repo ROMs under src/ or c_src/, isolate via BytesIO by
        # default so a user's personal *.gb.ram save file never pollutes tests.
        # Temp copies (e.g. cold-reboot SRAM reload tests) still load their temp .ram.
        use_disk_sram = self.load_disk_sram
        if use_disk_sram is None:
            resolved_parent = self.rom_path.resolve().parent
            use_disk_sram = resolved_parent not in (
                (REPO_ROOT / "src").resolve(),
                (REPO_ROOT / "c_src").resolve(),
            )
        if use_disk_sram:
            self._pb = PyBoy(str(self.rom_path), window="null")
        else:
            self._pb = PyBoy(io.BytesIO(self.rom_path.read_bytes()), window="null")
        self.frames_elapsed = 0
        self.event_log = []
        self.rng_interventions = []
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

    def button_press(self, button: str) -> None:
        """Press `button` and record chronologically."""
        self.event_log.append({"op": "button_press", "button": button})
        self.pb.button_press(button)

    def button_release(self, button: str) -> None:
        """Release `button` and record chronologically."""
        self.event_log.append({"op": "button_release", "button": button})
        self.pb.button_release(button)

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

    def write_bytes(self, addr: int, data: bytes) -> None:
        """Write contiguous bytes to memory and record chronologically."""
        for i, b in enumerate(data):
            self._write_u8_raw(addr + i, b)
        self.event_log.append({
            "op": "write_bytes",
            "addr": f"0x{addr:04X}",
            "data_hex": data.hex(),
        })

    def read_sram(self, count: int = 512, offset: int = 0) -> bytes:
        """Read MBC5 cartridge RAM ($A000 + offset ..) safely via MBC5 RAM-enable."""
        self._write_u8_raw(0x0000, 0x0A)
        data = bytes(self.read_u8(0xA000 + offset + i) for i in range(count))
        self._write_u8_raw(0x0000, 0x00)
        return data

    def write_sram(self, data: bytes, offset: int = 0) -> None:
        """Write MBC5 cartridge RAM ($A000 + offset ..) and record chronologically."""
        self._write_u8_raw(0x0000, 0x0A)
        for i, b in enumerate(data):
            self._write_u8_raw(0xA000 + offset + i, b)
        self._write_u8_raw(0x0000, 0x00)
        self.event_log.append({
            "op": "write_sram",
            "offset": offset,
            "data_hex": data.hex(),
        })

    def record_rng_seed(self, target: str, addr: int, seed: int, reason: str = "") -> None:
        """Write 16-bit LE RNG seed and log an explicit, justified `seed_rng` event."""
        v = seed & 0xFFFF
        prev = self.read_u16_le(addr)
        self._write_u8_raw(addr, v & 0xFF)
        self._write_u8_raw(addr + 1, (v >> 8) & 0xFF)
        ev: dict[str, Any] = {
            "op": "seed_rng",
            "target": target,
            "addr": f"0x{addr:04X}",
            "seed": f"0x{v:04X}",
            "prev": f"0x{prev:04X}",
            "frame": self.frames_elapsed,
        }
        if reason:
            ev["reason"] = reason
        self.event_log.append(ev)
        self.rng_interventions.append(dict(ev))

    def replay_event_log(self, events: Iterable[dict[str, Any]]) -> None:
        """Replay a saved chronological `event_log` verbatim onto this session."""
        for ev in events:
            op = ev.get("op")
            if op == "tick":
                self.tick(int(ev["frames"]))
            elif op == "tap":
                self.tap(str(ev["button"]), int(ev["hold"]), int(ev["wait"]))
            elif op == "button_press":
                self.button_press(str(ev["button"]))
            elif op == "button_release":
                self.button_release(str(ev["button"]))
            elif op == "write_u8":
                self.write_u8(int(str(ev["addr"]), 0), int(str(ev["val"]), 0))
            elif op == "write_u16_le":
                self.write_u16_le(int(str(ev["addr"]), 0), int(str(ev["val"]), 0))
            elif op == "write_bytes":
                self.write_bytes(int(str(ev["addr"]), 0), bytes.fromhex(str(ev["data_hex"])))
            elif op == "write_sram":
                self.write_sram(bytes.fromhex(str(ev["data_hex"])), int(ev.get("offset", 0)))
            elif op == "seed_rng":
                self.record_rng_seed(
                    str(ev.get("target", "ROM")),
                    int(str(ev["addr"]), 0),
                    int(str(ev["seed"]), 0),
                    reason=str(ev.get("reason", "")),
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
# Strict Readiness Helpers (Explicit Terminal States, Loud Failure on Timeout)
# ---------------------------------------------------------------------------

def wait_asm_ready(
    session: RomSession,
    acceptable_states: Iterable[int] = (1,),
    max_frames: int = 180,
    require_c100: int | None = 1,
    settle_frames: int = 4,
    label: str = "",
) -> int:
    """Wait until ASM dungeon dispatcher ($C125) reaches one of `acceptable_states`
    with LCD enabled (and optional $C100 == require_c100). Raises ReadinessTimeoutError
    with detailed WRAM diagnostics if `max_frames` expires.
    """
    allowed = tuple(acceptable_states)
    if not allowed:
        raise ValueError("acceptable_states must be non-empty")

    _ASM_STAT_POPUP_ADDR = {
        0: 0xC120,  # HP (Heal $01)
        1: 0xC124,  # MaxHP (HP-Up $12)
        2: 0xC129,  # EffAtk (Attack $08 / Sword)
        3: 0xC12A,  # EffDef (Defense $09 / Shield)
        4: 0xC123,  # Lucky (Luck $06)
        5: 0xC12B,  # Poison icon (Antidote $02)
        6: 0xC120,  # HP (Heal-B $0B)
    }

    for waited in range(1, max_frames + 1):
        session.tick(1)
        c125 = session.read_u8(0xC125)
        c100 = session.read_u8(0xC100)
        lcdc = session.read_u8(0xFF40)
        if (lcdc & 0x80) == 0:
            continue
        # Game Over terminal screen ($C100==9, HP==0) when 0 is accepted
        if 0 in allowed and c125 == 0 and c100 == 9 and session.read_u8(0xC120) == 0:
            if settle_frames > 0:
                session.tick(settle_frames)
            return c125
        if c125 in allowed and (require_c100 is None or c100 == require_c100):
            # Exact Bank 1 $5D9C-$5E12: $C125=$0E stat popup animates 1 pt / 16f and ONLY
            # accepts A/B dismiss once the displayed stat reaches target $C51A (or $C12B==0).
            if c125 == 0x0E:
                c51b = session.read_u8(0xC51B)
                if c51b == 5:
                    if session.read_u8(0xC12B) != 0:
                        continue
                elif c51b in _ASM_STAT_POPUP_ADDR:
                    if session.read_u8(_ASM_STAT_POPUP_ADDR[c51b]) != session.read_u8(0xC51A):
                        continue
            # Exact Bank 1 $44E4: $C125=$18 Orb scan waits for A/B ONLY while $C540==0;
            # when $C540==1 it is running its 16-frame fade-out before $348C -> $C125=1.
            if c125 == 0x18 and session.read_u8(0xC540) != 0:
                continue
            if settle_frames > 0:
                session.tick(settle_frames)
                # Re-verify stability after settle_frames: e.g. ExitDoorAppears ($C100=7)
                # can trigger 1 frame after $C125=1 resumes, so wait until it finishes!
                c125_post = session.read_u8(0xC125)
                c100_post = session.read_u8(0xC100)
                if not (c125_post in allowed and (require_c100 is None or c100_post == require_c100)):
                    continue
                if c125_post == 0x18 and session.read_u8(0xC540) != 0:
                    continue
                c125 = c125_post
            return c125

    diag = {
        "target": "ASM",
        "session": session.name,
        "label": label or "wait_asm_ready",
        "frames_waited": max_frames,
        "frames_elapsed": session.frames_elapsed,
        "acceptable_states": [f"0x{s:02X}" for s in allowed],
        "require_c100": require_c100,
        "c125": f"0x{session.read_u8(0xC125):02X}",
        "c126": f"0x{session.read_u8(0xC126):02X}",
        "c100": f"0x{session.read_u8(0xC100):02X}",
        "c008": f"0x{session.read_u8(0xC008):02X}",
        "c009": f"0x{session.read_u8(0xC009):02X}",
        "lcdc": f"0x{session.read_u8(0xFF40):02X}",
        "active_room": session.read_u8(0xC500),
        "player_pos": (session.read_u8(0xC503), session.read_u8(0xC504)),
        "hp": bcd_to_int(session.read_u8(0xC120)),
        "rng_state": f"0x{read_asm_rng(session):04X}",
        "recent_ops": session.event_log[-5:],
    }
    raise ReadinessTimeoutError(
        f"ASM readiness timeout ({diag['label']}) after {max_frames}f: "
        f"got $C125={diag['c125']}, $C100={diag['c100']}, $C008/09={diag['c008']}/{diag['c009']}, "
        f"LCDC={diag['lcdc']}, room={diag['active_room']}, pos={diag['player_pos']}, "
        f"hp={diag['hp']} (expected $C125 in {diag['acceptable_states']})",
        diagnostics=diag,
    )


def wait_c_ready(
    session: RomSession,
    layout: GameModelLayout,
    acceptable_scenes: Iterable[int] = (10,),
    acceptable_substates: Iterable[int] | None = None,
    min_ticks: int = 3,
    max_frames: int = 1200,
    settle_frames: int = 2,
    label: str = "",
) -> tuple[int, int]:
    """Wait until C ROM completes at least `min_ticks` main-loop VBlanks with LCD on
    and `scene in acceptable_scenes` (plus `combat.substate in acceptable_substates`
    if provided). Raises ReadinessTimeoutError with detailed state diagnostics on timeout.
    """
    allowed_scenes = tuple(acceptable_scenes)
    allowed_subs = tuple(acceptable_substates) if acceptable_substates is not None else None
    ft_addr = layout.addr("ui.frame_ticks")
    scene_addr = layout.addr("scene")
    sub_addr = layout.addr("combat.substate")
    anim_addr = layout.anim_active_addr
    start_ft = session.read_u8(ft_addr)

    for _ in range(max_frames):
        session.tick(1)
        if anim_addr is not None and session.read_u8(anim_addr) != 0:
            start_ft = session.read_u8(ft_addr)
            continue
        lcdc = session.read_u8(0xFF40)
        scene = session.read_u8(scene_addr)
        sub = session.read_u8(sub_addr)
        ft_delta = (session.read_u8(ft_addr) - start_ft) & 0xFF
        if (
            (lcdc & 0x80) != 0
            and scene in allowed_scenes
            and (allowed_subs is None or sub in allowed_subs)
            and ft_delta >= min_ticks
        ):
            if settle_frames > 0:
                session.tick(settle_frames)
            return scene, sub

    scene = session.read_u8(scene_addr)
    sub = session.read_u8(sub_addr)
    diag = {
        "target": "GB_C",
        "session": session.name,
        "label": label or "wait_c_ready",
        "frames_waited": max_frames,
        "frames_elapsed": session.frames_elapsed,
        "acceptable_scenes": list(allowed_scenes),
        "acceptable_substates": list(allowed_subs) if allowed_subs is not None else None,
        "scene": scene,
        "scene_name": SCENE_NAMES.get(scene, "?"),
        "substate": sub,
        "frame_ticks_start": start_ft,
        "frame_ticks_now": session.read_u8(ft_addr),
        "lcdc": f"0x{session.read_u8(0xFF40):02X}",
        "active_room": session.read_u8(layout.addr("dungeon.active_room")),
        "player_pos": (
            session.read_u8(layout.addr("dungeon.player_row")),
            session.read_u8(layout.addr("dungeon.player_col")),
        ),
        "hp": session.read_u8(layout.addr("stats.hp")),
        "last_world_event": session.read_u8(layout.addr("dungeon.last_world_event")),
        "run_outcome": session.read_u8(layout.addr("dungeon.run_outcome")),
        "rng_state": f"0x{read_c_rng(session, layout):04X}",
        "recent_ops": session.event_log[-5:],
    }
    raise ReadinessTimeoutError(
        f"GB_C readiness timeout ({diag['label']}) after {max_frames}f: "
        f"got scene={scene}({diag['scene_name']}), substate={sub}, "
        f"ft_delta={(diag['frame_ticks_now'] - start_ft) & 0xFF}/{min_ticks}, "
        f"LCDC={diag['lcdc']}, room={diag['active_room']}, pos={diag['player_pos']}, "
        f"hp={diag['hp']}, ev={diag['last_world_event']} "
        f"(expected scene in {diag['acceptable_scenes']}, substate in {diag['acceptable_substates']})",
        diagnostics=diag,
    )


def tap_asm(
    session: RomSession,
    btn: str,
    hold: int = 6,
    wait: int = 12,
    acceptable_states: Iterable[int] = (1,),
    max_wait: int = 180,
    require_c100: int | None = 1,
    label: str = "",
) -> int:
    """Tap a button on ASM ROM and strictly wait for an acceptable terminal $C125 state."""
    session.tap(btn, hold=hold, wait=wait)
    return wait_asm_ready(
        session,
        acceptable_states=acceptable_states,
        max_frames=max_wait,
        require_c100=require_c100,
        label=label or f"tap_asm({btn})",
    )


def tap_c(
    session: RomSession,
    layout: GameModelLayout,
    btn: str,
    hold: int = 4,
    wait: int = 2,
    acceptable_scenes: Iterable[int] = (10,),
    acceptable_substates: Iterable[int] | None = None,
    min_ticks: int = 3,
    max_frames: int = 1200,
    label: str = "",
) -> tuple[int, int]:
    """Tap a button on C ROM and strictly wait for an acceptable terminal scene/substate."""
    session.tap(btn, hold=hold, wait=wait)
    return wait_c_ready(
        session,
        layout,
        acceptable_scenes=acceptable_scenes,
        acceptable_substates=acceptable_substates,
        min_ticks=min_ticks,
        max_frames=max_frames,
        label=label or f"tap_c({btn})",
    )


# ---------------------------------------------------------------------------
# Deterministic RNG Inspection & Seeding
# ---------------------------------------------------------------------------

def read_asm_rng(session: RomSession) -> int:
    return session.read_u16_le(ASM_WRAM_RNG_ADDR)


def seed_asm_rng(session: RomSession, seed: int, reason: str = "") -> None:
    """Seed original ASM ROM's 16-bit LCG WRAM ($C011-$C012) without modifying ROM bytes."""
    session.record_rng_seed("ASM", ASM_WRAM_RNG_ADDR, seed, reason=reason)


def read_c_rng(session: RomSession, layout: GameModelLayout) -> int:
    return session.read_u16_le(layout.addr("rng_state"))


def seed_c_rng(session: RomSession, layout: GameModelLayout, seed: int, reason: str = "") -> None:
    """Seed C build's GameModel.rng_state via compile-time layout descriptor."""
    session.record_rng_seed("C", layout.addr("rng_state"), seed, reason=reason)


@dataclass(frozen=True)
class RngCallRecord:
    seq: int
    site_id: int
    site_name: str
    bound: int
    pre_state: int
    post_state: int
    result: int
    caller_pc: int | None = None

    def normalized_tuple(self) -> tuple[int, str, int, int, int, int]:
        return (
            self.site_id,
            self.site_name,
            self.bound,
            self.pre_state,
            self.post_state,
            self.result,
        )

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "seq": self.seq,
            "site_id": self.site_id,
            "site_name": self.site_name,
            "bound": self.bound,
            "pre_state": f"0x{self.pre_state:04X}",
            "post_state": f"0x{self.post_state:04X}",
            "result": self.result,
        }
        if self.caller_pc is not None:
            d["caller_pc"] = f"0x{self.caller_pc:04X}"
        return d


class AsmRngTracer:
    """Live PyBoy execution hook tracing every call to ASM Bank 0 $0456-$04A9.

    Captures exact (seq, site_id, bound, pre_state, post_state, result, caller_pc)
    without modifying ROM or WRAM, and fails loudly via `assert_healthy()` on any
    unknown call site, detached hook, or unbalanced enter/exit pair.
    """

    def __init__(self, session: RomSession) -> None:
        self._session = session
        self._pending: list[tuple[int, int, int, int]] = []  # (ret_pc, site_id, bound, pre_state)
        self.calls: list[RngCallRecord] = []
        self.unknown_calls: list[dict[str, Any]] = []
        self.unbalanced_exits: int = 0
        self._attached = False

    def attach(self) -> "AsmRngTracer":
        if self._attached:
            return self
        pb = self._session.pb
        pb.hook_register(0, 0x0456, self._on_enter, None)
        pb.hook_register(0, 0x04A9, self._on_exit, None)
        self._attached = True
        return self

    def detach(self) -> None:
        if not self._attached or not self._session.is_open:
            return
        pb = self._session.pb
        pb.hook_deregister(0, 0x0456)
        pb.hook_deregister(0, 0x04A9)
        self._attached = False

    def reset(self) -> None:
        self._pending.clear()
        self.calls.clear()
        self.unknown_calls.clear()
        self.unbalanced_exits = 0

    def assert_healthy(self, *, allow_idle: bool = False) -> None:
        """Raise RngInstrumentationError if hooks are detached, unbalanced, or saw unknown call sites."""
        if not self._attached:
            raise RngInstrumentationError("AsmRngTracer is not attached to PyBoy session")
        if self._pending:
            raise RngInstrumentationError(
                f"AsmRngTracer has {len(self._pending)} unmatched $0456 enter hook(s): {self._pending}"
            )
        if self.unbalanced_exits:
            raise RngInstrumentationError(
                f"AsmRngTracer observed {self.unbalanced_exits} unmatched $04A9 exit hook(s)"
            )
        bad = [
            u for u in self.unknown_calls
            if not (allow_idle and u.get("ret_pc") == "0x05E5")
        ]
        if bad:
            raise RngInstrumentationError(
                f"AsmRngTracer observed {len(bad)} unknown/unexpected ASM RNG call site(s): {bad[:5]}"
            )

    def _on_enter(self, _ctx: Any) -> None:
        pb = self._session.pb
        reg = pb.register_file
        sp = int(reg.SP)
        ret_pc = int(pb.memory[sp]) | (int(pb.memory[(sp + 1) & 0xFFFF]) << 8)
        site_id = ASM_RET_PC_TO_RNG_SITE.get(ret_pc, 0)
        bound = int(reg.A) & 0xFF
        pre = int(pb.memory[0xC011]) | (int(pb.memory[0xC012]) << 8)
        if ret_pc not in ASM_RET_PC_TO_RNG_SITE or site_id == 0:
            self.unknown_calls.append({
                "ret_pc": f"0x{ret_pc:04X}",
                "caller_pc": f"0x{(ret_pc - 3) & 0xFFFF:04X}",
                "site_id": site_id,
                "bound": bound,
                "pre_state": f"0x{pre:04X}",
            })
        self._pending.append((ret_pc, site_id, bound, pre))

    def _on_exit(self, _ctx: Any) -> None:
        if not self._pending:
            self.unbalanced_exits += 1
            return
        ret_pc, site_id, bound, pre = self._pending.pop()
        pb = self._session.pb
        post = int(pb.memory[0xC011]) | (int(pb.memory[0xC012]) << 8)
        result = int(pb.register_file.A) & 0xFF
        seq = len(self.calls)
        self.calls.append(
            RngCallRecord(
                seq=seq,
                site_id=site_id,
                site_name=RNG_SITE_NAMES.get(site_id, f"SITE_{site_id}"),
                bound=bound,
                pre_state=pre,
                post_state=post,
                result=result,
                caller_pc=(ret_pc - 3) & 0xFFFF,
            )
        )


def read_c_det_rng_log(
    session: RomSession,
    log_addr: int,
    *,
    prev_total: int | None = None,
    advance_cursor: bool = False,
) -> tuple[int, int, list[RngCallRecord]]:
    """Read `_g_det_rng_log` v2 (660 B) from deterministic C ROM WRAM.

    Strictly validates magic, version, capacity, overflow latch, delta <= 64,
    contiguous sequence numbers, and non-zero site_id. When `prev_total` is
    provided, returns ONLY the delta records since `prev_total` and raises
    `RngLogOverflowError` if more than 64 calls occurred without consumption.
    When `advance_cursor=True`, updates WRAM `consumed_calls = total_calls`.
    """
    blob = session.read_bytes(log_addr, 660)
    magic = blob[0:4]
    if magic != b"CNRN":
        raise RngInstrumentationError(f"_g_det_rng_log bad magic at 0x{log_addr:04X}: {magic!r}")
    version = blob[4]
    cap = blob[5]
    overflowed = blob[6]
    if version != 2 or cap != 64:
        raise RngInstrumentationError(f"_g_det_rng_log unexpected version={version} cap={cap} (expected v2, cap=64)")
    total_calls = int.from_bytes(blob[8:12], "little")
    consumed_calls = int.from_bytes(blob[12:16], "little")
    seed_init = int.from_bytes(blob[16:18], "little")

    if overflowed != 0:
        raise RngLogOverflowError(
            f"C deterministic RNG log latched overflowed={overflowed} "
            f"(total_calls={total_calls}, consumed_calls={consumed_calls}, cap={cap})"
        )

    start_seq = consumed_calls if prev_total is None else prev_total
    if total_calls < start_seq:
        raise RngInstrumentationError(
            f"C deterministic RNG log total_calls moved backward: {total_calls} < {start_seq}"
        )
    delta = total_calls - start_seq
    if delta > cap:
        raise RngLogOverflowError(
            f"C deterministic RNG log overflow: {delta} unconsumed calls exceed capacity {cap} "
            f"(start_seq={start_seq}, total_calls={total_calls})"
        )

    out: list[RngCallRecord] = []
    for seq in range(start_seq, total_calls):
        slot = seq & (cap - 1)
        off = 20 + slot * 10
        e_seq = blob[off] | (blob[off + 1] << 8)
        pre = blob[off + 2] | (blob[off + 3] << 8)
        post = blob[off + 4] | (blob[off + 5] << 8)
        site_id = blob[off + 6]
        bound = blob[off + 7]
        result = blob[off + 8]
        if e_seq != (seq & 0xFFFF):
            raise RngInstrumentationError(
                f"C deterministic RNG log seq discontinuity at slot {slot}: entry.seq={e_seq}, expected={seq & 0xFFFF}"
            )
        if site_id == 0:
            raise RngInstrumentationError(
                f"C deterministic RNG log recorded UNKNOWN site_id=0 at seq={seq}"
            )
        out.append(
            RngCallRecord(
                seq=seq,
                site_id=site_id,
                site_name=RNG_SITE_NAMES.get(site_id, f"SITE_{site_id}"),
                bound=bound,
                pre_state=pre,
                post_state=post,
                result=result,
            )
        )

    if advance_cursor and total_calls != consumed_calls:
        session.write_bytes(log_addr + 12, total_calls.to_bytes(4, "little"))

    return total_calls, seed_init, out


def reset_c_det_rng_log(session: RomSession, log_addr: int, seed: int) -> None:
    """Reset `_g_det_rng_log` counters/overflow flag and record `seed_init` when seeding pre-window."""
    session.write_u8(log_addr + 6, 0)                      # overflowed = 0
    session.write_bytes(log_addr + 8, (0).to_bytes(4, "little"))   # total_calls = 0
    session.write_bytes(log_addr + 12, (0).to_bytes(4, "little"))  # consumed_calls = 0
    session.write_u16_le(log_addr + 16, seed & 0xFFFF)     # seed_init = seed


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
    overlay_items: tuple[int, ...]           # 128 bytes (slot 0..127, matching ASM $D500..$D57F)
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
    overlay_under_tiles: tuple[int, ...] = ()  # 128 bytes (slot 0..127, matching ASM $D600..$D67F)
    visited_rooms: int = 0
    room_monster_budgets: tuple[int, ...] = ()


@dataclass(frozen=True)
class MonsterSnapshot:
    slot: int
    class_id: int
    room_id: int
    row: int
    col: int
    hp: int
    ai_state: int
    anim_state: int = 0
    anim_mask: int = 0
    attack: int = 0
    combat_table: int = 0
    defense: int = 0
    drop_item: int = 0
    flags: int = 0
    extra_state: int = 0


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
                    anim_state=session.read_u8(base + 0x04),
                    anim_mask=session.read_u8(base + 0x05),
                    attack=bcd_to_int(session.read_u8(base + 0x07)),
                    combat_table=session.read_u8(base + 0x08),
                    defense=bcd_to_int(session.read_u8(base + 0x09)),
                    drop_item=session.read_u8(base + 0x0A),
                    flags=session.read_u8(base + 0x0D),
                    extra_state=bcd_to_int(session.read_u8(base + 0x0E)),
                )
            )
    return tuple(out)


def extract_c_monsters(session: RomSession, layout: GameModelLayout) -> tuple[MonsterSnapshot, ...]:
    """Read active monsters from C WRAM via `_g_model_layout` v8."""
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
                    anim_state=session.read_u8(layout.monster_field_addr(slot, "anim_state")),
                    anim_mask=session.read_u8(layout.monster_field_addr(slot, "anim_mask")),
                    attack=session.read_u8(layout.monster_field_addr(slot, "attack")),
                    combat_table=session.read_u8(layout.monster_field_addr(slot, "combat_table")),
                    defense=session.read_u8(layout.monster_field_addr(slot, "defense")),
                    drop_item=session.read_u8(layout.monster_field_addr(slot, "drop_item")),
                    flags=session.read_u8(layout.monster_field_addr(slot, "flags")),
                    extra_state=session.read_u8(layout.monster_field_addr(slot, "extra_state")),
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
        overlay_items=tuple(session.read_u8(layout.addr("dungeon.overlay_item") + i) for i in range(128)),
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
        overlay_under_tiles=tuple(session.read_u8(layout.addr("dungeon.overlay_under_tile") + i) for i in range(128)),
        visited_rooms=session.read_u16_le(layout.addr("dungeon.visited_rooms")),
        room_monster_budgets=tuple(session.read_u8(layout.addr("combat.room_monster_budget") + i) for i in range(min(room_count, 9))),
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
        overlay_items=tuple(session.read_u8(0xD500 + i) for i in range(128)),
        rooms=tuple(rooms),
        rng_state=read_asm_rng(session),
        hp=bcd_to_int(session.read_u8(0xC120)),
        player_facing=session.read_u8(0xC510),
        quest_complete=1 if session.read_u8(0xC103) >= 2 else 0,
        overlay_under_tiles=tuple(session.read_u8(0xD600 + i) for i in range(128)),
        visited_rooms=sum(
            (1 << (rid - 1))
            for rid in range(1, min(room_count, 9) + 1)
            if session.read_u8(session.read_u16_le(0x206B + 2 * rid) + 0x12) != 0
        ),
        room_monster_budgets=tuple(
            session.read_u8(session.read_u16_le(0x206B + 2 * rid) + 0x11)
            for rid in range(1, min(room_count, 9) + 1)
        ),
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
    session.tick(115)
    snap0 = extract_c_menu_state(session, layout)
    if snap0.scene_raw[0] != 0:
        raise AssertionError(f"C build did not boot on SCENE_TITLE (0); got {snap0.scene_raw}")
    # Tap 1 skips Konami Logo / Title Intro / Attract Mode -> Settled Title (matching ASM $02D9)
    session.tap("start", hold=6, wait=25)
    # Tap 2 enters Guild from Settled Title (matching ASM boot_asm_to_guild)
    if extract_c_menu_state(session, layout).scene_raw[0] == 0:
        session.tap("start", hold=6, wait=25)
    snap1 = extract_c_menu_state(session, layout)
    if snap1.scene_raw[0] != 1:
        raise AssertionError(f"C build failed to reach SCENE_GUILD (1); got {snap1.scene_raw}")


# ---------------------------------------------------------------------------
# Failure Reproduction Bundle Capture
# ---------------------------------------------------------------------------

def _sanitize_name(text: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", text)[:64].strip("._ ")
    return clean or "failure"


def capture_failure_bundle(
    suite_name: str,
    label: str,
    detail: str,
    seed: int | None = None,
    repro_cmd: str | None = None,
    state_diff: dict[str, Any] | None = None,
    sessions: Iterable[RomSession] = (),
    out_root: Path = FAILURE_ROOT,
    outcome: str = "FAIL",
    first_divergence: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> Path:
    """Persist structured, replayable reproduction artifacts (schema v3: git commit ID,
    ROM SHA-256 hashes, seed, outcome, first_divergence, state diff, chronological
    event_log including button press/release/SRAM/RNG interventions, PyBoy savestates,
    and screenshots) for a failing check or documented known divergence.
    """
    bundle_dir = out_root / _sanitize_name(suite_name) / _sanitize_name(label)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    git_commit, git_dirty = get_git_build_id()

    session_meta: list[dict[str, Any]] = []
    rng_interventions: dict[str, list[dict[str, Any]]] = {}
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
            "rng_interventions": list(sess.rng_interventions),
            "savestate": st_path.name,
            "screenshot": f"{sname}_screen.png",
            "screen_hash": digest,
            "screen_shades": shades,
        })
        if sess.rng_interventions:
            rng_interventions[sess.name] = list(sess.rng_interventions)

    payload: dict[str, Any] = {
        "schema_version": 3,
        "suite": suite_name,
        "label": label,
        "outcome": outcome,
        "detail": detail,
        "git_commit": git_commit,
        "git_dirty": git_dirty,
        "seed": f"0x{seed:04X}" if seed is not None else None,
        "repro_cmd": repro_cmd,
        "first_divergence": first_divergence,
        "state_diff": state_diff,
        "rng_interventions": rng_interventions,
        "sessions": session_meta,
    }
    if extra:
        payload["extra"] = extra
    (bundle_dir / "repro.json").write_text(
        json.dumps(payload, indent=2, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return bundle_dir


# ---------------------------------------------------------------------------
# Explicit Assertion Taxonomy, Scenario Tracking & Diagnostics
# ---------------------------------------------------------------------------

@dataclass
class ScenarioRecord:
    name: str
    mandatory: bool
    min_assertions: int
    outcome: str = "PASS"  # PASS, FAIL, FIXTURE_FAIL, XFAIL, SKIP
    assertions_passed: int = 0
    assertions_failed: int = 0
    known_divergences: int = 0
    detail: str = ""


class CheckRecorder:
    """Records EQUIV, REPRO, EXACT, INVARIANT, and SMOKE assertions separately from
    scenario outcomes (PASS, FAIL, FIXTURE_FAIL, XFAIL, XPASS, SKIP), with automatic
    failure reproduction bundle capture and strict gate enforcement.
    """

    def __init__(self, suite_name: str, out_root: Path = FAILURE_ROOT) -> None:
        self.suite_name = suite_name
        self.out_root = out_root
        self.counts = {
            "EQUIV": 0,
            "REPRO": 0,
            "EXACT": 0,
            "INVARIANT": 0,
            "SMOKE": 0,
        }
        self.failures: list[str] = []
        self.fixture_failures: list[str] = []
        self.known_divergences: list[str] = []
        self.unexpected_passes: list[str] = []
        self.skips: list[tuple[str, str, bool]] = []
        self.scenarios: list[ScenarioRecord] = []
        self._active_scenario: ScenarioRecord | None = None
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

    def _capture_if_context(
        self,
        label: str,
        detail: str,
        outcome: str,
        state_diff: dict[str, Any] | None = None,
        first_divergence: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> str:
        if (
            self._repro_sessions
            or self._repro_seed is not None
            or state_diff is not None
            or first_divergence is not None
        ):
            bdir = capture_failure_bundle(
                suite_name=self.suite_name,
                label=label,
                detail=detail,
                seed=self._repro_seed,
                repro_cmd=self._repro_cmd,
                state_diff=state_diff,
                sessions=self._repro_sessions,
                out_root=self.out_root,
                outcome=outcome,
                first_divergence=first_divergence,
                extra=extra,
            )
            return f" [repro: {bdir}]"
        return ""

    @contextmanager
    def scenario(
        self,
        name: str,
        mandatory: bool = True,
        min_assertions: int = 1,
    ) -> Iterator[ScenarioRecord]:
        """Track a named scenario's lifecycle, capturing FixtureError / ReadinessTimeoutError
        and enforcing that mandatory scenarios execute at least `min_assertions` checks.
        """
        sc = ScenarioRecord(name=name, mandatory=mandatory, min_assertions=min_assertions)
        prev = self._active_scenario
        self._active_scenario = sc
        try:
            yield sc
        except FixtureError as exc:
            sc.outcome = "FIXTURE_FAIL"
            sc.detail = str(exc)
            self.fixture_fail(f"{name}: {exc.label}", exc.detail)
        except ReadinessTimeoutError as exc:
            sc.outcome = "FAIL"
            sc.detail = str(exc)
            self._record_timeout(f"{name}", str(exc), exc.diagnostics)
        finally:
            self._active_scenario = prev
            total_checks = sc.assertions_passed + sc.assertions_failed + sc.known_divergences
            if sc.outcome == "PASS":
                if sc.assertions_failed > 0:
                    sc.outcome = "FAIL"
                elif total_checks < sc.min_assertions:
                    msg = (
                        f"mandatory scenario '{name}' executed only {total_checks} check(s) "
                        f"(min_assertions={sc.min_assertions})"
                    )
                    sc.detail = msg
                    if sc.mandatory:
                        sc.outcome = "FAIL"
                        self._record("EXACT", f"{name} [coverage_gate]", False, msg)
                    else:
                        sc.outcome = "SKIP"
                        self.skip(name, msg, mandatory=False)
                elif sc.known_divergences > 0:
                    sc.outcome = "XFAIL"
            self.scenarios.append(sc)

    def require_fixture(self, cond: bool, label: str, detail: str = "") -> None:
        """Enforce a mandatory scenario precondition. Raises FixtureError if false."""
        if not cond:
            raise FixtureError(label, detail)

    def fixture_fail(self, label: str, detail: str = "") -> None:
        """Record an explicit mandatory fixture/setup failure (prevents a green gate)."""
        bundle_note = self._capture_if_context(
            label=label,
            detail=detail,
            outcome="FIXTURE_FAIL",
            state_diff={"fixture_error": detail or label},
        )
        msg = f"  FIXT [FIXT_FAIL] {label}: {detail}{bundle_note}"
        print(msg)
        self.fixture_failures.append(msg)
        if self._active_scenario is not None:
            self._active_scenario.outcome = "FIXTURE_FAIL"
            self._active_scenario.detail = detail or label

    def _record_timeout(self, label: str, detail: str, diagnostics: dict[str, Any]) -> None:
        bundle_note = self._capture_if_context(
            label=f"{label}_timeout",
            detail=detail,
            outcome="TIMEOUT",
            state_diff={"timeout_diagnostics": diagnostics},
        )
        msg = f"  FAIL [TIMEOUT  ] {label}: {detail}{bundle_note}"
        print(msg)
        self.failures.append(msg)
        if self._active_scenario is not None:
            self._active_scenario.assertions_failed += 1
            self._active_scenario.outcome = "FAIL"
            self._active_scenario.detail = detail

    def skip(self, label: str, reason: str, mandatory: bool = False) -> None:
        """Record a skipped check/scenario. Mandatory skips prevent a green gate."""
        tag = "MAND_SKIP" if mandatory else "SKIP     "
        msg = f"  SKIP [{tag}] {label}: {reason}"
        print(msg)
        self.skips.append((label, reason, mandatory))
        if self._active_scenario is not None and self._active_scenario.outcome == "PASS":
            self._active_scenario.outcome = "SKIP"
            self._active_scenario.detail = reason
        if mandatory:
            self.failures.append(msg)

    def known_divergence(
        self,
        label: str,
        detail: str,
        state_diff: dict[str, Any] | None = None,
        first_divergence: dict[str, Any] | None = None,
        bug_id: str = "",
        capture_repro: bool = True,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Record an explicitly demonstrated known divergence (XFAIL / KNOWN_DIV).
        Distinguished strictly from PASS and EQUIV, while preserving artifacts.
        """
        prefix = f"[{bug_id}] " if bug_id else ""
        full_detail = f"{prefix}{detail}"
        bundle_note = ""
        if capture_repro:
            bundle_note = self._capture_if_context(
                label=label,
                detail=full_detail,
                outcome="XFAIL",
                state_diff=state_diff,
                first_divergence=first_divergence,
                extra=extra,
            )
        msg = f"  XFAIL[KNOWN_DIV] {label}: {full_detail}{bundle_note}"
        print(msg)
        self.known_divergences.append(msg)
        if self._active_scenario is not None:
            self._active_scenario.known_divergences += 1

    def expect_divergence(
        self,
        label: str,
        diverged: bool,
        detail: str,
        state_diff: dict[str, Any] | None = None,
        first_divergence: dict[str, Any] | None = None,
        bug_id: str = "",
        capture_repro: bool = True,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Record an expected known divergence when `diverged` is True, or XPASS if fixed."""
        if diverged:
            self.known_divergence(
                label,
                detail,
                state_diff=state_diff,
                first_divergence=first_divergence,
                bug_id=bug_id,
                capture_repro=capture_repro,
                extra=extra,
            )
        else:
            msg = f"  XPASS[FIXED?   ] {label}: expected divergence did not occur ({detail})"
            print(msg)
            self.unexpected_passes.append(msg)
            if self._active_scenario is not None:
                self._active_scenario.assertions_passed += 1

    def _record(
        self,
        tier: str,
        label: str,
        ok: bool,
        detail: str = "",
        state_diff: dict[str, Any] | None = None,
        first_divergence: dict[str, Any] | None = None,
    ) -> None:
        if ok:
            self.counts[tier] += 1
            if self._active_scenario is not None:
                self._active_scenario.assertions_passed += 1
            suffix = f" ({detail})" if detail else ""
            print(f"  PASS [{tier:9s}] {label}{suffix}")
        else:
            bundle_note = self._capture_if_context(
                label=label,
                detail=detail,
                outcome="FAIL",
                state_diff=state_diff,
                first_divergence=first_divergence,
            )
            msg = f"  FAIL [{tier:9s}] {label}: {detail}{bundle_note}"
            print(msg)
            self.failures.append(msg)
            if self._active_scenario is not None:
                self._active_scenario.assertions_failed += 1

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

    @property
    def mandatory_skip_count(self) -> int:
        return sum(1 for _, _, mand in self.skips if mand)

    def has_gate_failure(self) -> bool:
        return bool(self.failures or self.fixture_failures or self.mandatory_skip_count > 0)

    def finish(self) -> int:
        total_pass = sum(self.counts.values())
        summary = (
            f"[{self.suite_name}] "
            f"passed={total_pass} (EQUIV={self.counts['EQUIV']}, REPRO={self.counts['REPRO']}, "
            f"EXACT={self.counts['EXACT']}, INVARIANT={self.counts['INVARIANT']}, "
            f"SMOKE={self.counts['SMOKE']}), "
            f"failed={len(self.failures)}, fixture_failed={len(self.fixture_failures)}, "
            f"known_divergences={len(self.known_divergences)}, xpass={len(self.unexpected_passes)}, "
            f"skipped={len(self.skips)} (mandatory_skipped={self.mandatory_skip_count})"
        )
        print(summary)
        if self.scenarios:
            sc_counts = {"PASS": 0, "FAIL": 0, "FIXTURE_FAIL": 0, "XFAIL": 0, "SKIP": 0}
            for sc in self.scenarios:
                sc_counts[sc.outcome] = sc_counts.get(sc.outcome, 0) + 1
            print(
                f"[{self.suite_name}] scenarios={len(self.scenarios)} "
                f"(PASS={sc_counts['PASS']}, FAIL={sc_counts['FAIL']}, "
                f"FIXTURE_FAIL={sc_counts['FIXTURE_FAIL']}, XFAIL={sc_counts['XFAIL']}, "
                f"SKIP={sc_counts['SKIP']})"
            )
        return 1 if self.has_gate_failure() else 0
