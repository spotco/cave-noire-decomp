#!/usr/bin/env python3
"""Reusable emulator, symbol, layout-introspection, RNG, and assertion utilities
for Cave Noire differential and integration tests.

Design goals:
  - Small, composable primitives (no heavyweight test framework).
  - Zero silent hardcoded C struct offsets: reads `_g_model_layout` emitted at
    compile time by SDCC (`c_src/model_layout.c`) and validates magic/version/
    bounds before inspecting `_g_game`.
  - Explicit assertion taxonomy:
      EXACT     : exact value or state-transition equivalence vs ASM oracle/ROM
      INVARIANT : behavioral property (e.g., seeded reproducibility, guaranteed
                  slot rules) where byte-exact equivalence is not claimed
      SMOKE     : basic liveness / non-blank rendering check
  - Deterministic RNG inspection and seeding for both ASM oracle ($C011-$C012,
    leaving src/game.gb unmodified) and C build (`_g_game.rng_state`).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from pyboy import PyBoy

REPO_ROOT = Path(__file__).resolve().parent.parent
ASM_ROM_PATH = REPO_ROOT / "src" / "game.gb"
ASM_SYM_PATH = REPO_ROOT / "src" / "game.sym"
C_ROM_PATH = REPO_ROOT / "c_src" / "cave_noire_c.gb"
C_NOI_PATH = REPO_ROOT / "c_src" / "cave_noire_c.noi"

# Original ASM WRAM RNG address ($C011-$C012, 16-bit LCG state)
ASM_WRAM_RNG_ADDR = 0xC011

LAYOUT_MAGIC = b"CNLY"
LAYOUT_VERSION = 1
LAYOUT_TRAILER = 0xA5
LAYOUT_FIELDS = (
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
}


def bcd_to_int(b: int) -> int:
    return ((b >> 4) * 10) + (b & 0x0F)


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
# Compile-Time GameModel Layout Introspection (zero hardcoded offsets)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class GameModelLayout:
    base_addr: int
    version: int
    struct_size: int
    offsets: dict[str, int]

    def addr(self, field: str) -> int:
        if field not in self.offsets:
            raise KeyError(f"Unknown GameModel layout field: {field!r}")
        return self.base_addr + self.offsets[field]

    @classmethod
    def parse(
        cls,
        rom: bytes,
        base_addr: int,
        layout_addr: int,
    ) -> "GameModelLayout":
        expected_len = 6 + len(LAYOUT_FIELDS) + 1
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
        struct_size = blob[5]
        trailer = blob[-1]
        if trailer != LAYOUT_TRAILER:
            raise RuntimeError(
                f"GameModel layout trailer mismatch: got 0x{trailer:02X}, expected 0x{LAYOUT_TRAILER:02X}. "
                f"Field count in c_src/model_layout.c likely diverged from tools/test_harness.py."
            )

        offsets: dict[str, int] = {}
        prev = -1
        for idx, name in enumerate(LAYOUT_FIELDS):
            off = blob[6 + idx]
            if off >= struct_size or off <= prev:
                raise RuntimeError(
                    f"Invalid/non-monotonic layout offset for {name}: "
                    f"offset={off}, prev={prev}, sizeof(GameModel)={struct_size}"
                )
            offsets[name] = off
            prev = off

        return cls(
            base_addr=base_addr,
            version=version,
            struct_size=struct_size,
            offsets=offsets,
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
# Managed Headless PyBoy Session & Deterministic Input Replay
# ---------------------------------------------------------------------------

class RomSession:
    """Context-managed headless PyBoy session with input replay & memory helpers."""

    def __init__(self, rom_path: Path, name: str = "rom") -> None:
        self.rom_path = Path(rom_path)
        self.name = name
        self._pb: PyBoy | None = None
        self.frames_elapsed: int = 0

    def __enter__(self) -> "RomSession":
        if not self.rom_path.exists():
            raise FileNotFoundError(f"ROM not found: {self.rom_path}")
        self._pb = PyBoy(str(self.rom_path), window="null")
        self.frames_elapsed = 0
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._pb is not None:
            self._pb.stop(save=False)
            self._pb = None

    @property
    def pb(self) -> PyBoy:
        if self._pb is None:
            raise RuntimeError(f"RomSession({self.name}) is not open")
        return self._pb

    def tick(self, frames: int = 1) -> None:
        for _ in range(frames):
            self.pb.tick()
            self.frames_elapsed += 1

    def tap(self, button: str, hold: int = 6, wait: int = 30) -> None:
        self.pb.button_press(button)
        self.tick(hold)
        self.pb.button_release(button)
        self.tick(wait)

    def replay(self, steps: Iterable[tuple[Any, ...]]) -> None:
        """Replay a deterministic input sequence.
        Each item is either:
          ("wait", frames)
          (button_name,)
          (button_name, hold, wait)
        """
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
        self.pb.memory[addr] = val & 0xFF

    def read_u16_le(self, addr: int) -> int:
        return self.read_u8(addr) | (self.read_u8(addr + 1) << 8)

    def write_u16_le(self, addr: int, val: int) -> None:
        self.write_u8(addr, val & 0xFF)
        self.write_u8(addr + 1, (val >> 8) & 0xFF)

    def read_bytes(self, addr: int, count: int) -> bytes:
        return bytes(self.read_u8(addr + i) for i in range(count))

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
    session.write_u16_le(ASM_WRAM_RNG_ADDR, seed)


def read_c_rng(session: RomSession, layout: GameModelLayout) -> int:
    return session.read_u16_le(layout.addr("rng_state"))


def seed_c_rng(session: RomSession, layout: GameModelLayout, seed: int) -> None:
    """Seed C build's GameModel.rng_state via compile-time layout descriptor."""
    session.write_u16_le(layout.addr("rng_state"), seed)


# ---------------------------------------------------------------------------
# Normalized State Extraction (ASM Oracle vs C Build)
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
# Explicit Assertion Taxonomy & Diagnostics
# ---------------------------------------------------------------------------

class CheckRecorder:
    """Records EXACT, INVARIANT, and SMOKE checks with clear failure diagnostics."""

    def __init__(self, suite_name: str) -> None:
        self.suite_name = suite_name
        self.counts = {"EXACT": 0, "INVARIANT": 0, "SMOKE": 0}
        self.failures: list[str] = []

    def _record(self, tier: str, label: str, ok: bool, detail: str = "") -> None:
        if ok:
            self.counts[tier] += 1
            suffix = f" ({detail})" if detail else ""
            print(f"  PASS [{tier:9s}] {label}{suffix}")
        else:
            msg = f"  FAIL [{tier:9s}] {label}: {detail}"
            print(msg)
            self.failures.append(msg)

    def exact(self, label: str, actual: Any, expected: Any, detail: str = "") -> None:
        ok = actual == expected
        info = detail if ok else f"actual={actual!r} != expected={expected!r}" + (f" ({detail})" if detail else "")
        self._record("EXACT", label, ok, info)

    def exact_match(
        self,
        label: str,
        asm_snap: MenuSnapshot,
        c_snap: MenuSnapshot,
        fields: Iterable[str],
        expected: tuple[Any, ...] | None = None,
    ) -> None:
        flist = list(fields)
        asm_vals = tuple(getattr(asm_snap, f) for f in flist)
        c_vals = tuple(getattr(c_snap, f) for f in flist)
        ok = (asm_vals == c_vals) and (expected is None or c_vals == expected)
        if ok:
            desc = ", ".join(f"{k}={v!r}" for k, v in zip(flist, c_vals))
            self._record("EXACT", label, True, desc)
        else:
            info = f"ASM={dict(zip(flist, asm_vals))} | C={dict(zip(flist, c_vals))}"
            if expected is not None:
                info += f" | expected={dict(zip(flist, expected))}"
            self._record("EXACT", label, False, info)

    def invariant(self, label: str, cond: bool, detail: str = "") -> None:
        self._record("INVARIANT", label, cond, detail)

    def smoke(self, label: str, cond: bool, detail: str = "") -> None:
        self._record("SMOKE", label, cond, detail)

    def finish(self) -> int:
        total = sum(self.counts.values())
        summary = (
            f"[{self.suite_name}] "
            f"passed={total} (EXACT={self.counts['EXACT']}, "
            f"INVARIANT={self.counts['INVARIANT']}, SMOKE={self.counts['SMOKE']}), "
            f"failed={len(self.failures)}"
        )
        print(summary)
        return 1 if self.failures else 0
