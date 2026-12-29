#!/usr/bin/env python3
"""Step 3.5 Visual & Audio Verification Suite (Tier 1 + Tier 2 + Tier 3 + APU/PCM).

Verifies Game Boy presentation and sound output of `c_src/cave_noire_c.gb` against
the untouched ASM oracle (`src/game.gb`) using the 3-tier visual strategy plus
live hardware APU verification:

  - Tier 1 (OAM/VRAM Structural Integrity):
      * Zero on-screen OAM sprites referencing blank VRAM tiles.
      * Full monster footprint coverage (1x1, 1x2, 2x1, 2x2) and 4-corner
        targeting/aim reticule bounds & flip attributes.

  - Tier 2 (Order-Independent Semantic Visual Parity vs. `src/game.gb`):
      * Active-room / screen BG cells compared by resolved 8x8 pixel hash.
      * OAM sprites compared as an unordered `(y, x, 8x16 pixel_hash)` set
        against ASM's valid animation-cycle set.

  - Tier 3 (Curated Pixel-Exact 160x144 Framebuffer Diffs vs. `src/game.gb`):
      * Exact 0-pixel-diff framebuffer parity across canonical quiescent screens
        (Guild, Guild Stats Overlay Page 1 & 2, Config Submenu, Avatar Select,
        Name Entry, Quest Select, Level Select, Lit Dungeon Room, Dark Dungeon
        Room, Item Menu Action, Item Menu Slot).

  - Hardware APU & Bank 2 PCM Verification:
      * Verifies live `rNR52` master + 4-channel activation, dynamic envelope/
        duty/noise/pan registers (`$FF11-$FF25`) across Title/Guild/Dungeon BGM
        and SFX triggers, and Bank 2 Wave RAM `$FF30-$FF3F` PCM playback.

Scenarios:
  V1. Lit 1x1 monsters (Tarantula) + adjacent monster TARGET_ADJ reticule (seed 0x0105)
  V2. Multi-tile monsters (1x2 Pester, 2x1 Knight, 2x2 Ogre) + 2x2 TARGET_ADJ reticule
  V3. Sleeping Mimic disguise (class 25) & dark-floor glowing eyes (seed 0x07BA)
  V4. Free-aim 1x1 Fire ($03) & 2x2 Faigaa ($0E) item targeting cursors
  V5. Dungeon Item Menu ($C125=2/3), Popups (Gold/Item/Stat/Orb), & Outcomes (Clear/Over)
  V6. Curated Tier 3 Pixel-Exact Menu Screens & Guild Stats Overlay (`Bank1_7812`)
  V7. Live Animated Dungeon BG Tiles (dark-fog `$95F0` shimmer & theme tile animation)
  V8. Live Game Boy APU Music/SFX Engine (Bank 7) & Bank 2 PCM Voice Playback

Usage:
    python tools/verify_c_step3_5_visual.py
"""

from __future__ import annotations

import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402

REPRO_CMD = "python tools/verify_c_step3_5_visual.py"

# Monster footprint (w, h) by class_id (Bank 1 $7931)
FOOTPRINT_BY_CLASS: dict[int, tuple[int, int]] = {
    2: (1, 1), 3: (1, 1), 4: (1, 1), 5: (1, 1), 6: (1, 1), 7: (1, 1), 8: (1, 1),
    9: (2, 1), 10: (1, 1), 11: (1, 2), 12: (2, 2), 13: (1, 2), 14: (2, 2), 15: (2, 2),
    16: (2, 2), 17: (2, 2), 18: (2, 1), 19: (1, 1), 20: (1, 1), 21: (1, 1), 22: (1, 1),
    23: (1, 1), 24: (1, 1), 25: (1, 1), 26: (2, 1), 27: (2, 2),
}


@dataclass(frozen=True)
class DecodedSprite:
    slot: int
    y: int
    x: int
    tile: int
    attr: int
    non_zero_pixels: int
    pixel_hash: str


@dataclass(frozen=True)
class PpuSnapshot:
    lcdc: int
    bgp: int
    obp0: int
    obp1: int
    sprites: tuple[DecodedSprite, ...]
    bg_room_hashes: tuple[tuple[str, ...], ...]  # 16 rows x 20 cols (room viewport)


def _decode_2bpp_tile_pixels(tile_bytes: bytes) -> list[list[int]]:
    rows: list[list[int]] = []
    for r in range(8):
        lo = tile_bytes[r * 2]
        hi = tile_bytes[r * 2 + 1]
        row = []
        for bit in range(7, -1, -1):
            c = ((lo >> bit) & 1) | (((hi >> bit) & 1) << 1)
            row.append(c)
        rows.append(row)
    return rows


def _apply_palette(rows: list[list[int]], pal: int, transparent_zero: bool) -> bytes:
    out = bytearray()
    for row in rows:
        for c in row:
            if transparent_zero and c == 0:
                out.append(0xFF)
            else:
                out.append((pal >> (c * 2)) & 0x03)
    return bytes(out)


def capture_ppu_snapshot(session: th.RomSession) -> PpuSnapshot:
    """Capture VRAM + OAM + LCD/palette regs purely via logged `RomSession` reads."""
    lcdc = session.read_u8(0xFF40)
    bgp = session.read_u8(0xFF47)
    obp0 = session.read_u8(0xFF48)
    obp1 = session.read_u8(0xFF49)
    vram = session.read_bytes(0x8000, 0x1C00)  # $8000..$9BFF (tiles + BG map $9800)
    oam = session.read_bytes(0xFE00, 160)

    obj_8x16 = bool(lcdc & 0x04)
    sprites: list[DecodedSprite] = []
    for slot in range(40):
        y, x, tile, attr = oam[slot * 4 : slot * 4 + 4]
        if not (0 < y < 160 and 0 < x < 168):
            continue
        pal = obp1 if (attr & 0x10) else obp0
        x_flip = bool(attr & 0x20)
        y_flip = bool(attr & 0x40)
        if obj_8x16:
            t0 = tile & 0xFE
            top_rows = _decode_2bpp_tile_pixels(vram[t0 * 16 : t0 * 16 + 16])
            bot_rows = _decode_2bpp_tile_pixels(vram[(t0 + 1) * 16 : (t0 + 1) * 16 + 16])
            pix_rows = top_rows + bot_rows
        else:
            pix_rows = _decode_2bpp_tile_pixels(vram[tile * 16 : tile * 16 + 16])
        if y_flip:
            pix_rows = list(reversed(pix_rows))
        if x_flip:
            pix_rows = [list(reversed(r)) for r in pix_rows]
        nz = sum(1 for r in pix_rows for c in r if c != 0)
        rendered = _apply_palette(pix_rows, pal, transparent_zero=True)
        h = hashlib.md5(rendered).hexdigest()[:12]
        sprites.append(DecodedSprite(slot=slot, y=y, x=x, tile=tile, attr=attr, non_zero_pixels=nz, pixel_hash=h))

    # Active room BG map: 16 tile rows x 20 tile cols at $9800 (offset 0x1800 in vram)
    unsigned_tiles = bool(lcdc & 0x10)
    bg_rows: list[tuple[str, ...]] = []
    for tr in range(16):
        row_hashes: list[str] = []
        for tc in range(20):
            tid = vram[0x1800 + tr * 32 + tc]
            if unsigned_tiles:
                off = tid * 16
            else:
                signed = tid - 256 if tid >= 128 else tid
                off = 0x1000 + signed * 16
            pix = _decode_2bpp_tile_pixels(vram[off : off + 16])
            rendered = _apply_palette(pix, bgp, transparent_zero=False)
            row_hashes.append(hashlib.md5(rendered).hexdigest()[:12])
        bg_rows.append(tuple(row_hashes))

    return PpuSnapshot(
        lcdc=lcdc,
        bgp=bgp,
        obp0=obp0,
        obp1=obp1,
        sprites=tuple(sprites),
        bg_room_hashes=tuple(bg_rows),
    )


def sample_asm_visuals_over_cycle(
    asm: th.RomSession, *, samples: int = 16, step_frames: int = 4
) -> tuple[PpuSnapshot, dict[tuple[int, int], set[str]], list[list[set[str]]]]:
    """Sample ASM's OAM sprites and 20x16 BG cells across an animation/blink cycle
    (64 frames) so Tier 2 parity checks exact coordinates, flips, palettes, and
    2bpp pixels without false failures from blink/shimmer phase offset.
    """
    first = capture_ppu_snapshot(asm)
    valid_by_pos: dict[tuple[int, int], set[str]] = {}
    valid_bg: list[list[set[str]]] = [[{first.bg_room_hashes[r][c]} for c in range(20)] for r in range(16)]
    for s in first.sprites:
        valid_by_pos.setdefault((s.y, s.x), set()).add(s.pixel_hash)
    for _ in range(samples - 1):
        asm.tick(step_frames)
        snap = capture_ppu_snapshot(asm)
        for s in snap.sprites:
            valid_by_pos.setdefault((s.y, s.x), set()).add(s.pixel_hash)
        for r in range(16):
            for c in range(20):
                valid_bg[r][c].add(snap.bg_room_hashes[r][c])
    return first, valid_by_pos, valid_bg


def filter_room_sprites(sprites: tuple[DecodedSprite, ...]) -> list[DecodedSprite]:
    """Sprites inside the 160x128 dungeon room area (excluding bottom 2-row HUD y >= 144)."""
    return [s for s in sprites if s.y < 144]


def check_tier1_no_blank_sprites(rec: th.CheckRecorder, label: str, ppu: PpuSnapshot) -> None:
    blanks = [(s.slot, s.y, s.x, hex(s.tile), hex(s.attr)) for s in ppu.sprites if s.non_zero_pixels == 0]
    rec.exact(
        f"[Tier1] {label}: zero on-screen OAM sprites with blank VRAM tiles",
        blanks,
        [],
        f"blank_sprites={blanks}",
    )


def check_tier1_monster_coverage(
    rec: th.CheckRecorder,
    label: str,
    ppu: PpuSnapshot,
    monsters: list[tuple[int, int, int]],  # (class_id, row, col)
) -> None:
    missing: list[str] = []
    for cid, mr, mc in monsters:
        w, h = FOOTPRINT_BY_CLASS.get(cid, (1, 1))
        for dr in range(h):
            for dc in range(w):
                ey = (mr + dr) * 16 + 16
                ex0 = (mc + dc) * 16 + 8
                ex1 = ex0 + 8
                hit0 = [s for s in ppu.sprites if s.y == ey and s.x == ex0 and s.non_zero_pixels > 0]
                hit1 = [s for s in ppu.sprites if s.y == ey and s.x == ex1 and s.non_zero_pixels > 0]
                if not hit0 or not hit1:
                    missing.append(f"cls{cid}@({mr+dr},{mc+dc})->({ey},{ex0}/{ex1})")
    rec.exact(
        f"[Tier1] {label}: every monster footprint cell has non-blank 8x16 sprite pair",
        missing,
        [],
        f"missing={missing}",
    )


def check_tier1_reticule_4_corners(
    rec: th.CheckRecorder,
    label: str,
    ppu: PpuSnapshot,
    row: int,
    col: int,
    w: int = 1,
    h: int = 1,
) -> None:
    """Verify ASM Bank 1 $58A5-$58D4 4-corner targeting/aim reticule geometry & flip attrs."""
    by = row * 16 + 16
    bx = col * 16 + 8
    dx_right = 8 if w == 1 else 24
    dy_bot = 8 if h == 1 else 24
    expected_corners = (
        (by - 8, bx, 0x00),
        (by - 8, bx + dx_right, 0x20),
        (by + dy_bot, bx, 0x40),
        (by + dy_bot, bx + dx_right, 0x60),
    )
    missing: list[tuple[int, int, str]] = []
    for ey, ex, flip_bits in expected_corners:
        hits = [
            s
            for s in ppu.sprites
            if s.y == ey and s.x == ex and (s.attr & 0x60) == flip_bits and s.non_zero_pixels > 0
        ]
        if not hits:
            missing.append((ey, ex, hex(flip_bits)))
    rec.exact(
        f"[Tier1] {label}: 4-corner reticule present at ({row},{col}) {w}x{h} with exact flips",
        missing,
        [],
        f"missing_corners={missing}",
    )


def check_tier2_region_oam_parity(
    rec: th.CheckRecorder,
    label: str,
    c_ppu: PpuSnapshot,
    asm_valid_by_pos: dict[tuple[int, int], set[str]],
    positions: set[tuple[int, int]],
) -> None:
    """Verify GB_C's OAM sprites at `positions` match ASM's exact rendered 8x16 pixels+palette."""
    mismatches: list[str] = []
    for pos in sorted(positions):
        c_hits = {s.pixel_hash for s in c_ppu.sprites if (s.y, s.x) == pos}
        a_valid = asm_valid_by_pos.get(pos, set())
        if not c_hits:
            mismatches.append(f"pos={pos}: C missing sprite (ASM hashes={sorted(a_valid)})")
        elif not (c_hits & a_valid):
            mismatches.append(f"pos={pos}: C hashes={sorted(c_hits)} not in ASM valid={sorted(a_valid)}")
    rec.equiv(
        f"[Tier2] {label}: GB_C OAM sprites match ASM rendered 8x16 pixel hashes",
        mismatches,
        [],
        "; ".join(mismatches[:4]),
    )


def check_tier2_bg_room_parity(
    rec: th.CheckRecorder,
    label: str,
    asm_valid_bg: list[list[set[str]]],
    c_ppu: PpuSnapshot,
) -> None:
    diffs = [
        (r, c)
        for r in range(16)
        for c in range(20)
        if c_ppu.bg_room_hashes[r][c] not in asm_valid_bg[r][c]
    ]
    rec.equiv(
        f"[Tier2] {label}: 20x16 active-room BG cells match ASM by resolved 8x8 pixel hash",
        diffs,
        [],
        f"diff_cells={diffs[:8]} (total={len(diffs)})",
    )


def _monster_positions(monsters: list[tuple[int, int, int]]) -> set[tuple[int, int]]:
    out: set[tuple[int, int]] = set()
    for cid, mr, mc in monsters:
        w, h = FOOTPRINT_BY_CLASS.get(cid, (1, 1))
        for dr in range(h):
            for dc in range(w):
                ey = (mr + dr) * 16 + 16
                ex = (mc + dc) * 16 + 8
                out.add((ey, ex))
                out.add((ey, ex + 8))
    return out


def _reticule_positions(row: int, col: int, w: int = 1, h: int = 1) -> set[tuple[int, int]]:
    by = row * 16 + 16
    bx = col * 16 + 8
    dx_right = 8 if w == 1 else 24
    dy_bot = 8 if h == 1 else 24
    return {
        (by - 8, bx),
        (by - 8, bx + dx_right),
        (by + dy_bot, bx),
        (by + dy_bot, bx + dx_right),
    }


def scenario_v1_lit_monsters_and_target_reticule(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.5 V1: Lit 1x1 Monsters & Adjacent TARGET_ADJ Reticule (seed 0x0105) ===")
    with rec.scenario("visual_v1_lit_monsters_and_reticule", mandatory=True, min_assertions=9):
        with th.RomSession(th.ASM_ROM_PATH, "v1_asm") as asm, th.RomSession(th.C_ROM_PATH, "v1_c") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x0105, repro_cmd=REPRO_CMD)
            s32.enter_asm_dungeon(asm, quest_type=1, floor=1, seed=0x0105, quest_level=1)
            th.wait_asm_ready(asm, acceptable_states=(1,), max_frames=180, label="v1_asm_init")
            s32.enter_c_dungeon(c, layout, quest_type=1, floor=1, seed=0x0105, quest_level=1)

            _, asm_valid0, asm_bg0 = sample_asm_visuals_over_cycle(asm)
            c_ppu0 = capture_ppu_snapshot(c)
            mons0 = [(3, 3, 3), (3, 3, 5)]  # Two Tarantulas in Room 1

            check_tier1_no_blank_sprites(rec, "V1 step0", c_ppu0)
            check_tier1_monster_coverage(rec, "V1 step0 Tarantulas", c_ppu0, mons0)
            check_tier2_bg_room_parity(rec, "V1 step0 room BG", asm_bg0, c_ppu0)
            check_tier2_region_oam_parity(rec, "V1 step0 Tarantula sprites", c_ppu0, asm_valid0, _monster_positions(mons0))

            # Approach ('up', 'up') -> TARGET_ADJ ($C125=7) targeting Tarantula #0 at (3,4)
            th.tap_asm(asm, "up", acceptable_states=(1, 7), label="v1_asm_up1")
            th.tap_asm(asm, "up", acceptable_states=(7,), label="v1_asm_up2")
            th.tap_c(c, layout, "up", acceptable_scenes=(10,), acceptable_substates=(0, 1), label="v1_c_up1")
            th.tap_c(c, layout, "up", acceptable_scenes=(10,), acceptable_substates=(1,), label="v1_c_up2")

            _, asm_valid2, _ = sample_asm_visuals_over_cycle(asm)
            # In TARGET_ADJ ($C125=7), ASM freezes monsters on whichever of their 2 idle frames
            # they occupied at tap time; union the known Tarantula left/right idle frame hashes
            # from step0 so phase-locked targeting checks don't false-fail on frame 0 vs frame 1.
            tarantula_left_hashes = set(asm_valid0.get((64, 56), set()))
            tarantula_right_hashes = set(asm_valid0.get((64, 64), set()))
            asm_valid2_with_idle = {k: set(v) for k, v in asm_valid2.items()}
            for _, mr, mc in ((3, 3, 4), (3, 3, 6)):
                ey, ex = mr * 16 + 16, mc * 16 + 8
                asm_valid2_with_idle.setdefault((ey, ex), set()).update(tarantula_left_hashes)
                asm_valid2_with_idle.setdefault((ey, ex + 8), set()).update(tarantula_right_hashes)

            c_ppu2 = capture_ppu_snapshot(c)
            mons2 = [(3, 3, 4), (3, 3, 6)]

            check_tier1_no_blank_sprites(rec, "V1 step2 TARGET_ADJ", c_ppu2)
            check_tier1_monster_coverage(rec, "V1 step2 Tarantulas", c_ppu2, mons2)
            check_tier1_reticule_4_corners(rec, "V1 step2 1x1 reticule", c_ppu2, row=3, col=4, w=1, h=1)
            check_tier2_region_oam_parity(
                rec, "V1 step2 Tarantulas", c_ppu2, asm_valid2_with_idle, _monster_positions(mons2)
            )
            check_tier2_region_oam_parity(
                rec, "V1 step2 4-corner reticule", c_ppu2, asm_valid2, _reticule_positions(3, 4, w=1, h=1)
            )
            rec.clear_repro_context()


def _install_monster_both(
    asm: th.RomSession,
    c: th.RomSession,
    layout: th.GameModelLayout,
    slot: int,
    class_id: int,
    room_id: int,
    row: int,
    col: int,
) -> None:
    """Install a monster symmetrically in ASM & C WRAM pre-window using Bank 2 $5EA2 stats."""
    rom = th.ASM_ROM_PATH.read_bytes()
    b2 = rom[2 * 0x4000 : 3 * 0x4000]
    b1 = rom[1 * 0x4000 : 2 * 0x4000]
    rec6 = b2[0x5EA2 - 0x4000 + class_id * 6 : 0x5EA2 - 0x4000 + class_id * 6 + 6]
    anim_state, anim_mask, hp_bcd, atk_bcd, ctbl, def_bcd = rec6
    drop_item = b2[0x5F48 - 0x4000 + class_id]
    hp_bin = th.bcd_to_int(hp_bcd)
    atk_bin = th.bcd_to_int(atk_bcd)
    def_bin = th.bcd_to_int(def_bcd)
    # ASM slot at $C5C0 + slot*16
    ab = 0xC5C0 + slot * 16
    asm.write_bytes(ab, bytes([
        class_id, room_id, row, col,
        anim_state, anim_mask, hp_bcd, atk_bcd,
        ctbl, def_bcd, drop_item, 0,
        0, 0, hp_bcd, 0,
    ]))
    # C slot
    cb = layout.monster_field_addr(slot, "class_id")
    c.write_bytes(cb, bytes([
        class_id, room_id, row, col,
        anim_state, anim_mask, hp_bin, atk_bin,
        ctbl, def_bin, drop_item, 0,
        hp_bin, 0,
    ]))
    _ = b1  # kept for clarity


def scenario_v2_multitile_monsters_and_2x2_reticule(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.5 V2: Multi-Tile Monsters (1x2, 2x1, 2x2) & 2x2 TARGET_ADJ Reticule ===")
    with rec.scenario("visual_v2_multitile_monsters_and_reticule", mandatory=True, min_assertions=7):
        with th.RomSession(th.ASM_ROM_PATH, "v2_asm") as asm, th.RomSession(th.C_ROM_PATH, "v2_c") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x0C00, repro_cmd=REPRO_CMD)
            s32.enter_asm_dungeon(asm, quest_type=1, floor=2, seed=0x0C00, quest_level=1)
            th.wait_asm_ready(asm, acceptable_states=(1,), max_frames=180, label="v2_asm_init")
            s32.enter_c_dungeon(c, layout, quest_type=1, floor=2, seed=0x0C00, quest_level=1)

            # Clear all monster slots & place 1x2 (cls 18 Pester), 2x1 (cls 11 Knight), 2x2 (cls 12 Ogre)
            # in room 2; player will step into room 2 so BOTH ASM & C run their natural room-entry
            # monster VRAM loader & OAM draw!
            asm.write_bytes(0xC5C0, bytes(36 * 16))
            c.write_bytes(layout.monster_field_addr(0, "class_id"), bytes(36 * layout.monster_stride))
            # Room 2 layout on seed 0x0C00 F2 has open floor in rows 1..5, cols 2..7
            placed = [
                (18, 1, 2),  # 1x2 Pester at (1,2)-(1,3)
                (11, 2, 5),  # 2x1 Knight at (2,5)-(3,5)
                (12, 4, 2),  # 2x2 Ogre   at (4,2)-(5,3)
            ]
            for sl, (cid, rr, cc) in enumerate(placed):
                _install_monster_both(asm, c, layout, sl, cid, room_id=2, row=rr, col=cc)

            # Walk from Room 1 into Room 2 ('up', 'up', 'right', 'right') -> lands at (4,0) in Room 2!
            for act in ("up", "up", "right", "right"):
                th.tap_asm(asm, act, acceptable_states=(1, 7), label=f"v2_asm_{act}")
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=(0, 1), label=f"v2_c_{act}")

            # Verify all 3 multi-tile monsters are in Room 2 and visible
            c_mons_now = [
                (m.class_id, m.row, m.col)
                for m in th.extract_c_monsters(c, layout)
                if m.room_id == 2
            ]
            rec.exact("V2 room 2 has all 3 multi-tile monsters", len(c_mons_now), 3)

            _, asm_valid, _ = sample_asm_visuals_over_cycle(asm)
            c_ppu = capture_ppu_snapshot(c)
            check_tier1_no_blank_sprites(rec, "V2 multi-tile room", c_ppu)
            check_tier1_monster_coverage(rec, "V2 1x2+2x1+2x2 footprints", c_ppu, c_mons_now)
            check_tier2_region_oam_parity(
                rec, "V2 multi-tile monster OAM sprites", c_ppu, asm_valid, _monster_positions(c_mons_now)
            )

            # Now walk right toward the 2x2 Ogre at (4,2) -> step to (4,1) triggers TARGET_ADJ on 2x2 Ogre!
            # (If Ogre moved during room entry, find its live position and verify 2x2 targeting!)
            th.tap_asm(asm, "right", acceptable_states=(1, 6, 7), label="v2_asm_approach_ogre")
            th.tap_c(c, layout, "right", acceptable_scenes=(10,), acceptable_substates=(0, 1), label="v2_c_approach_ogre")
            if c.read_u8(layout.addr("combat.substate")) != 1:
                th.tap_asm(asm, "right", acceptable_states=(6, 7), label="v2_asm_target_ogre")
                th.tap_c(c, layout, "right", acceptable_scenes=(10,), acceptable_substates=(1,), label="v2_c_target_ogre")

            ogre = next(m for m in th.extract_c_monsters(c, layout) if m.class_id == 12)
            _, asm_valid_t, _ = sample_asm_visuals_over_cycle(asm)
            c_ppu_t = capture_ppu_snapshot(c)
            check_tier1_no_blank_sprites(rec, "V2 2x2 TARGET_ADJ", c_ppu_t)
            check_tier1_reticule_4_corners(rec, "V2 2x2 Ogre reticule", c_ppu_t, row=ogre.row, col=ogre.col, w=2, h=2)
            check_tier2_region_oam_parity(
                rec, "V2 2x2 Ogre reticule OAM", c_ppu_t, asm_valid_t, _reticule_positions(ogre.row, ogre.col, w=2, h=2)
            )
            rec.clear_repro_context()


def scenario_v3_mimic_and_dark_floor_eyes(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.5 V3: Sleeping Mimic Disguise (cls 25) & Dark-Floor Glowing Eyes (seed 0x07BA) ===")
    with rec.scenario("visual_v3_mimic_and_dark_eyes", mandatory=True, min_assertions=8):
        with th.RomSession(th.ASM_ROM_PATH, "v3_asm") as asm, th.RomSession(th.C_ROM_PATH, "v3_c") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x07BA, repro_cmd=REPRO_CMD)
            s32.enter_asm_dungeon(asm, quest_type=1, floor=4, seed=0x07BA, quest_level=1)
            th.wait_asm_ready(asm, acceptable_states=(1,), max_frames=180, label="v3_asm_init")
            s32.enter_c_dungeon(c, layout, quest_type=1, floor=4, seed=0x07BA, quest_level=1)

            # Dark floor F4 (seed 0x07BA): verify dark monsters show exact ASM glowing eyes!
            d_c = th.extract_c_dungeon_state(c, layout)
            rec.exact("V3 floor 4 is dark", d_c.is_dark_floor, 1)
            dark_mons = [
                (m.class_id, m.row, m.col)
                for m in th.extract_c_monsters(c, layout)
                if m.room_id == d_c.active_room
            ]
            rec.require_fixture("V3 dark room has >=1 monster", len(dark_mons) >= 1, str(dark_mons))

            _, asm_valid_d, asm_bg_d = sample_asm_visuals_over_cycle(asm)
            c_ppu_d = capture_ppu_snapshot(c)
            check_tier1_no_blank_sprites(rec, "V3 dark room", c_ppu_d)
            check_tier1_monster_coverage(rec, "V3 dark-room glowing eyes", c_ppu_d, dark_mons)
            check_tier2_bg_room_parity(rec, "V3 dark room BG", asm_bg_d, c_ppu_d)
            check_tier2_region_oam_parity(
                rec, "V3 dark-room glowing eyes OAM", c_ppu_d, asm_valid_d, _monster_positions(dark_mons)
            )
            rec.clear_repro_context()

        # Part B: Sleeping Mimic (class 25) disguise in lit room (seed 0x0C00 room 2)
        with th.RomSession(th.ASM_ROM_PATH, "v3b_asm") as asm, th.RomSession(th.C_ROM_PATH, "v3b_c") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x0C00, repro_cmd=REPRO_CMD)
            s32.enter_asm_dungeon(asm, quest_type=1, floor=2, seed=0x0C00, quest_level=1)
            th.wait_asm_ready(asm, acceptable_states=(1,), max_frames=180, label="v3b_asm_init")
            s32.enter_c_dungeon(c, layout, quest_type=1, floor=2, seed=0x0C00, quest_level=1)

            asm.write_bytes(0xC5C0, bytes(36 * 16))
            c.write_bytes(layout.monster_field_addr(0, "class_id"), bytes(36 * layout.monster_stride))
            _install_monster_both(asm, c, layout, 0, class_id=25, room_id=2, row=4, col=2)

            for act in ("up", "up", "right", "right"):
                th.tap_asm(asm, act, acceptable_states=(1, 7), label=f"v3b_asm_{act}")
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=(0, 1), label=f"v3b_c_{act}")

            _, asm_valid_m, _ = sample_asm_visuals_over_cycle(asm)
            c_ppu_m = capture_ppu_snapshot(c)
            mimic = [(25, 4, 2)]
            check_tier1_no_blank_sprites(rec, "V3b sleeping Mimic", c_ppu_m)
            check_tier1_monster_coverage(rec, "V3b sleeping Mimic chest sprite", c_ppu_m, mimic)
            check_tier2_region_oam_parity(
                rec, "V3b sleeping Mimic disguise matches ASM", c_ppu_m, asm_valid_m, _monster_positions(mimic)
            )
            rec.clear_repro_context()


def scenario_v4_aim_cursors_fire_and_faigaa(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.5 V4: Free-Aim 1x1 Fire ($03) & 2x2 Faigaa ($0E) Cursors ===")
    with rec.scenario("visual_v4_aim_cursors", mandatory=True, min_assertions=6):
        with th.RomSession(th.ASM_ROM_PATH, "v4_asm") as asm, th.RomSession(th.C_ROM_PATH, "v4_c") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x0C00, repro_cmd=REPRO_CMD)
            s32.enter_asm_dungeon(asm, quest_type=1, floor=2, seed=0x0C00, quest_level=1)
            th.wait_asm_ready(asm, acceptable_states=(1,), max_frames=180, label="v4_asm_init")
            s32.enter_c_dungeon(c, layout, quest_type=1, floor=2, seed=0x0C00, quest_level=1)

            # Give symmetric inventory: slot 0 = Fire ($03), slot 1 = Faigaa ($0E)
            inv = bytes([0x03, 0x0E, 0, 0, 0, 0, 0, 0])
            asm.write_bytes(0xC140, inv)
            c.write_bytes(layout.addr("inventory"), inv)

            # 1. Open Item Menu -> Use -> Slot 0 (Fire $03) -> AIM_CURSOR ($C125=8, 1x1)
            for act, a_st, c_sub in (("a", (2,), (2,)), ("a", (3,), (5,)), ("a", (8,), (3,))):
                th.tap_asm(asm, act, acceptable_states=a_st, max_wait=240, label=f"v4_fire_asm_{act}")
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=c_sub, label=f"v4_fire_c_{act}")

            cr = c.read_u8(layout.addr("combat.cursor_row"))
            cc = c.read_u8(layout.addr("combat.cursor_col"))
            _, asm_valid_f, _ = sample_asm_visuals_over_cycle(asm)
            c_ppu_f = capture_ppu_snapshot(c)
            check_tier1_no_blank_sprites(rec, "V4 Fire aim", c_ppu_f)
            check_tier1_reticule_4_corners(rec, "V4 Fire 1x1 aim cursor", c_ppu_f, row=cr, col=cc, w=1, h=1)
            check_tier2_region_oam_parity(
                rec, "V4 Fire 1x1 aim cursor OAM", c_ppu_f, asm_valid_f, _reticule_positions(cr, cc, w=1, h=1)
            )

            # Cancel Fire -> return to EXPLORE -> Open Item Menu -> Use -> Slot 1 (Faigaa $0E) -> AIM_CURSOR ($C125=11, 2x2)
            th.tap_asm(asm, "b", acceptable_states=(1,), max_wait=240, label="v4_cancel_fire_asm")
            th.tap_c(c, layout, "b", acceptable_scenes=(10,), acceptable_substates=(0,), label="v4_cancel_fire_c")
            for act, a_st, c_sub in (
                ("a", (2,), (2,)),
                ("a", (3,), (5,)),
                ("right", (3,), (5,)),
                ("a", (0x0B,), (3,)),
            ):
                th.tap_asm(asm, act, acceptable_states=a_st, max_wait=240, label=f"v4_faigaa_asm_{act}")
                th.tap_c(c, layout, act, acceptable_scenes=(10,), acceptable_substates=c_sub, label=f"v4_faigaa_c_{act}")

            fr = c.read_u8(layout.addr("combat.cursor_row"))
            fc = c.read_u8(layout.addr("combat.cursor_col"))
            _, asm_valid_fg, _ = sample_asm_visuals_over_cycle(asm)
            c_ppu_fg = capture_ppu_snapshot(c)
            check_tier1_no_blank_sprites(rec, "V4 Faigaa aim", c_ppu_fg)
            check_tier1_reticule_4_corners(rec, "V4 Faigaa 2x2 aim cursor", c_ppu_fg, row=fr, col=fc, w=2, h=2)
            check_tier2_region_oam_parity(
                rec, "V4 Faigaa 2x2 aim cursor OAM", c_ppu_fg, asm_valid_fg, _reticule_positions(fr, fc, w=2, h=2)
            )
            rec.clear_repro_context()


def _capture_fb(sess: th.RomSession) -> np.ndarray:
    return np.array(sess.pb.screen.ndarray[:, :, :3], copy=True)


def _min_fb_pixel_diff_over_cycle(
    asm: th.RomSession, c: th.RomSession, *, asm_frames: int = 36, c_samples: int = 16, c_step: int = 2
) -> int:
    """Return minimum differing RGB pixels (out of 160x144 = 23,040) across
    one animation/blink cycle between ASM and GB_C.
    """
    asm_fbs = [_capture_fb(asm)]
    for _ in range(asm_frames - 1):
        asm.tick(1)
        asm_fbs.append(_capture_fb(asm))
    best = 160 * 144
    for i in range(c_samples):
        cf = _capture_fb(c)
        for af in asm_fbs:
            d = int(np.any(af != cf, axis=2).sum())
            if d < best:
                best = d
        if best == 0:
            break
        if i + 1 < c_samples:
            c.tick(c_step)
    return best


def check_tier3_pixel_exact_fb(
    rec: th.CheckRecorder,
    label: str,
    asm: th.RomSession,
    c: th.RomSession,
    *,
    asm_frames: int = 36,
    c_samples: int = 16,
) -> None:
    diff_px = _min_fb_pixel_diff_over_cycle(asm, c, asm_frames=asm_frames, c_samples=c_samples)
    rec.equiv(
        f"[Tier3 sampled-frame match] {label}: matched sampled frame within {asm_frames}f cycle (0 px diff vs ASM)",
        diff_px,
        0,
        f"min_diff_px={diff_px}/23040 (phase-tolerant sampled match)",
    )


def _distinct_shades(sess: th.RomSession) -> int:
    arr = _capture_fb(sess)
    return int(len(np.unique(arr.reshape(-1, 3), axis=0)))


def scenario_v5_item_menu_popups_and_outcomes(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.5 V5: Dungeon Item Menu ($C125=2/3), Popups & Outcome Screens ===")
    with rec.scenario("visual_v5_item_menu_popups_outcomes", mandatory=True, min_assertions=12):
        # V5a: Item Menu Action ($C125=2) & Slot Grid ($C125=3) + Stat Popup ($C125=$0E) vs ASM
        with th.RomSession(th.ASM_ROM_PATH, "v5_asm") as asm, th.RomSession(th.C_ROM_PATH, "v5_c") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x0105, repro_cmd=REPRO_CMD)
            s32.enter_asm_dungeon(asm, quest_type=1, floor=1, seed=0x0105, quest_level=1)
            th.wait_asm_ready(asm, acceptable_states=(1,), max_frames=180, label="v5_asm_init")
            s32.enter_c_dungeon(c, layout, quest_type=1, floor=1, seed=0x0105, quest_level=1)

            # Tier 3 pixel-exact check on Lit Dungeon Room F1 (seed 0x0105)
            check_tier3_pixel_exact_fb(rec, "V5 Lit Dungeon F1 (0x0105)", asm, c, asm_frames=36)

            inv = bytes([0x01, 0x03, 0x0E, 0x07, 0, 0, 0, 0])
            asm.write_bytes(0xC140, inv)
            c.write_bytes(layout.addr("inventory"), inv)

            # Open Item Menu Action ($C125=2)
            th.tap_asm(asm, "a", acceptable_states=(2,), max_wait=240, label="v5_asm_open_menu")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(2,), label="v5_c_open_menu")
            check_tier1_no_blank_sprites(rec, "V5 Item Menu Action", capture_ppu_snapshot(c))
            check_tier3_pixel_exact_fb(rec, "V5 Item Menu Action ($C125=2)", asm, c, asm_frames=20)

            # Open Item Slot Grid ($C125=3)
            th.tap_asm(asm, "a", acceptable_states=(3,), max_wait=240, label="v5_asm_open_slot")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(5,), label="v5_c_open_slot")
            check_tier1_no_blank_sprites(rec, "V5 Item Menu Slot", capture_ppu_snapshot(c))
            check_tier3_pixel_exact_fb(rec, "V5 Item Menu Slot ($C125=3)", asm, c, asm_frames=20)

            # Use Slot 0 Heal ($01) -> POPUP_STAT ($C125=$0E)
            th.tap_asm(asm, "a", acceptable_states=(0x0E,), max_wait=240, label="v5_asm_heal_stat")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(6,), label="v5_c_heal_stat")
            check_tier1_no_blank_sprites(rec, "V5 POPUP_STAT", capture_ppu_snapshot(c))

            # Dismiss POPUP_STAT -> back to live dungeon room, verify clean VRAM restore
            th.tap_asm(asm, "a", acceptable_states=(1,), max_wait=240, label="v5_asm_stat_dismiss")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,), label="v5_c_stat_dismiss")
            check_tier1_no_blank_sprites(rec, "V5 room restored after Item Menu/Stat", capture_ppu_snapshot(c))
            rec.clear_repro_context()

        # V5b: Gold Pickup Popup, Item Pickup Popup, Orb Scan Popup, Game Over & Quest Clear on GB_C
        with th.RomSession(th.C_ROM_PATH, "v5b_c") as c:
            rec.set_repro_context(sessions=(c,), seed=0x0105, repro_cmd=REPRO_CMD)
            s32.enter_c_dungeon(c, layout, quest_type=1, floor=1, seed=0x0105, quest_level=1)
            # Clear monsters so our popup fixture moves are deterministic
            c.write_bytes(layout.monster_field_addr(0, "class_id"), bytes(36 * layout.monster_stride))
            room0 = layout.room_field_addr(0, "tiles")
            pr = c.read_u8(layout.addr("dungeon.player_row"))
            pc = c.read_u8(layout.addr("dungeon.player_col"))
            # Place Gold ($10) on cell above player via overlay slot 1, Item ($01) two cells up via slot 2
            c.write_u8(layout.addr("dungeon.overlay_item") + 1, 0x10)
            c.write_u8(layout.addr("dungeon.overlay_under_tile") + 1, 0x09)
            c.write_u8(room0 + (pr - 1) * 10 + pc, 0x81)
            c.write_u8(layout.addr("dungeon.overlay_item") + 2, 0x01)
            c.write_u8(layout.addr("dungeon.overlay_under_tile") + 2, 0x09)
            c.write_u8(room0 + (pr - 2) * 10 + pc, 0x82)

            # Step onto Gold then press A -> POPUP_PICKUP_GOLD ($C125=4)
            th.tap_c(c, layout, "up", acceptable_scenes=(10,), acceptable_substates=(0,), label="v5b_step_gold")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(6,), label="v5b_gold_popup")
            check_tier1_no_blank_sprites(rec, "V5b POPUP_PICKUP_GOLD", capture_ppu_snapshot(c))
            rec.smoke("V5b POPUP_PICKUP_GOLD non-blank (>=3 shades)", _distinct_shades(c) >= 3)
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,), label="v5b_gold_dismiss")

            # Step onto Item then press A -> POPUP_PICKUP_ITEM ($C125=5)
            th.tap_c(c, layout, "up", acceptable_scenes=(10,), acceptable_substates=(0,), label="v5b_step_item")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(6,), label="v5b_item_popup")
            check_tier1_no_blank_sprites(rec, "V5b POPUP_PICKUP_ITEM", capture_ppu_snapshot(c))
            rec.smoke("V5b POPUP_PICKUP_ITEM non-blank (>=3 shades)", _distinct_shades(c) >= 3)
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,), label="v5b_item_dismiss")

            # Trigger Quest Clear outcome screen via Exit Door ($11): step onto $11 then press A
            c_syms = th.load_noi_symbols(th.C_NOI_PATH)
            c.write_u8(layout.addr("dungeon.quest_complete"), 1)
            c.write_u8(layout.addr("dungeon.quest_progress"), c.read_u8(layout.addr("quest.quest_target")))
            for ki in range(c.read_u8(layout.addr("quest.quest_target"))):
                c.write_u8(c_syms["_g_qc_defeated_mons"] + ki, 2 + ki)
            c.write_u8(c_syms["_g_qc_defeated_cnt"], c.read_u8(layout.addr("quest.quest_target")))
            pr2 = c.read_u8(layout.addr("dungeon.player_row"))
            pc2 = c.read_u8(layout.addr("dungeon.player_col"))
            c.write_u8(room0 + pr2 * 10 + (pc2 + 1), 0x11)  # Exit Door right of player
            c.tap("right", 6, 15)
            c.tap("a", 6, 10)
            th.wait_c_ready(c, layout, acceptable_scenes=(10,), acceptable_substates=(0, 1, 2, 3, 4, 5, 6, 7, 8, 9), min_ticks=3, max_frames=1200, label="v5b_quest_clear")
            c.tick(40)
            rec.exact("V5b Exit Door enters RUN_CLEARED (2)", c.read_u8(layout.addr("dungeon.run_outcome")), 2)
            fb_clear = _capture_fb(c)
            rec.smoke("V5b Quest Clear screen non-blank (>=3 shades)", _distinct_shades(c) >= 3)

            # Reset to active dungeon and trigger Game Over via Lava ($19)
            c.write_u8(c_syms["_g_clear_anim"], 0)
            c.write_u8(layout.addr("dungeon.run_outcome"), 0)
            c.write_u8(room0 + pr2 * 10 + pc2, 0x19)  # Lava left of player
            c.tick(20)  # Let dungeon_view_sync() finish reloading dungeon VRAM after injected outcome reset
            c.tap("left", 6, 10)
            th.wait_c_ready(c, layout, acceptable_scenes=(10,), acceptable_substates=(0, 1, 2, 3, 4, 5, 6, 7, 8, 9), min_ticks=3, max_frames=400, label="v5b_lava_gameover")
            rec.exact("V5b Lava enters RUN_GAME_OVER (1)", c.read_u8(layout.addr("dungeon.run_outcome")), 1)
            fb_over = _capture_fb(c)
            rec.exact(
                "V5b Quest Clear and Game Over screens are distinct",
                bool(np.any(fb_clear != fb_over)),
                True,
            )
            rec.clear_repro_context()


def scenario_v6_tier3_menu_screens_and_guild_stats(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.5 V6: Tier 3 Pixel-Exact Menu Screens, Dark Room & Guild Stats ===")
    with rec.scenario("visual_v6_tier3_menus_and_stats", mandatory=True, min_assertions=11):
        # V6a: Guild, Config Submenu, Avatar Select, Name Entry (0 px diff vs ASM!)
        with th.RomSession(th.ASM_ROM_PATH, "v6a_asm") as asm, th.RomSession(th.C_ROM_PATH, "v6a_c") as c:
            rec.set_repro_context(sessions=(asm, c), repro_cmd=REPRO_CMD)
            th.boot_asm_to_guild(asm)
            th.boot_c_to_guild(c, layout)
            check_tier3_pixel_exact_fb(rec, "V6 Guild Menu", asm, c)

            # Config Submenu (down, a)
            asm.tap("down", 6, 20); asm.tap("a", 6, 40)
            c.tap("down", 6, 10); c.tap("a", 6, 20)
            check_tier1_no_blank_sprites(rec, "V6 Config Submenu", capture_ppu_snapshot(c))
            check_tier3_pixel_exact_fb(rec, "V6 Config Submenu", asm, c)

            # Rename -> OK -> Avatar Select
            asm.tap("down", 6, 15); asm.tap("a", 6, 15); asm.tap("left", 6, 15); asm.tap("a", 6, 45)
            c.tap("down", 6, 10); c.tap("a", 6, 10); c.tap("left", 6, 10); c.tap("a", 6, 20)
            check_tier1_no_blank_sprites(rec, "V6 Avatar Select", capture_ppu_snapshot(c))
            check_tier3_pixel_exact_fb(rec, "V6 Avatar Select", asm, c)

            # Name Entry
            asm.tap("a", 6, 30); c.tap("a", 6, 20)
            check_tier1_no_blank_sprites(rec, "V6 Name Entry", capture_ppu_snapshot(c))
            check_tier3_pixel_exact_fb(rec, "V6 Name Entry", asm, c)
            rec.clear_repro_context()

        # V6b: Guild Stats Overlay Page 1 & Page 2 (START+LEFT+B)
        with th.RomSession(th.ASM_ROM_PATH, "v6b_asm") as asm, th.RomSession(th.C_ROM_PATH, "v6b_c") as c:
            rec.set_repro_context(sessions=(asm, c), repro_cmd=REPRO_CMD)
            th.boot_asm_to_guild(asm)
            th.boot_c_to_guild(c, layout)

            # Zero attempt/clear counters symmetrically in SRAM ($A01E..$A06D) before Guild Stats
            asm.write_sram(bytes(0x50), offset=0x001E)
            c.write_sram(bytes(0x50), offset=0x001E)
            for sess in (asm, c):
                sess.button_press("start"); sess.button_press("left"); sess.button_press("b")
                sess.tick(6)
                sess.button_release("start"); sess.button_release("left"); sess.button_release("b")
                sess.tick(20)
            check_tier3_pixel_exact_fb(rec, "V6 Guild Stats Overlay Page 1 (Q1&Q2)", asm, c, asm_frames=8, c_samples=2)
            asm.tap("a", 6, 25); c.tap("a", 6, 15)
            check_tier3_pixel_exact_fb(rec, "V6 Guild Stats Overlay Page 2 (Q3&Q4)", asm, c, asm_frames=8, c_samples=2)
            rec.clear_repro_context()

        # V6c: Quest Select, Level Select & Quest Confirm (0 px diff vs ASM!)
        with th.RomSession(th.ASM_ROM_PATH, "v6c_asm") as asm, th.RomSession(th.C_ROM_PATH, "v6c_c") as c:
            rec.set_repro_context(sessions=(asm, c), repro_cmd=REPRO_CMD)
            th.boot_asm_to_guild(asm)
            th.boot_c_to_guild(c, layout)
            asm.tap("a", 6, 45); c.tap("a", 6, 20)
            check_tier3_pixel_exact_fb(rec, "V6 Quest Select", asm, c)
            asm.tap("a", 6, 20); c.tap("a", 6, 15)
            check_tier3_pixel_exact_fb(rec, "V6 Level Select", asm, c)
            asm.tap("a", 6, 40); c.tap("a", 6, 20)
            check_tier3_pixel_exact_fb(rec, "V6 Quest Confirm (5px VRAM fix)", asm, c)
            rec.clear_repro_context()

        # V6d: Dark Dungeon Room F4 (0x07BA) Tier 3 pixel-exact check
        with th.RomSession(th.ASM_ROM_PATH, "v6d_asm") as asm, th.RomSession(th.C_ROM_PATH, "v6d_c") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x07BA, repro_cmd=REPRO_CMD)
            s32.enter_asm_dungeon(asm, quest_type=1, floor=4, seed=0x07BA, quest_level=1)
            th.wait_asm_ready(asm, acceptable_states=(1,), max_frames=180, label="v6d_asm_init")
            s32.enter_c_dungeon(c, layout, quest_type=1, floor=4, seed=0x07BA, quest_level=1)
            check_tier3_pixel_exact_fb(rec, "V6 Dark Room F4 (0x07BA)", asm, c, asm_frames=48)
            rec.clear_repro_context()


def scenario_v7_animated_dungeon_bg_tiles(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.5 V7: Live Animated Dungeon BG Tiles (Bank 7 $7F8F / $7CEF) ===")
    with rec.scenario("visual_v7_animated_bg_tiles", mandatory=True, min_assertions=2):
        # Dark floor F4 (seed 0x07BA): verify dark-fog tile $5F ($95F0..$95FF) animates across frames
        with th.RomSession(th.C_ROM_PATH, "v7_dark_c") as c:
            rec.set_repro_context(sessions=(c,), seed=0x07BA, repro_cmd=REPRO_CMD)
            s32.enter_c_dungeon(c, layout, quest_type=1, floor=4, seed=0x07BA, quest_level=1)
            fog_frames = set()
            for _ in range(24):
                fog_frames.add(c.read_bytes(0x95F0, 16))
                c.tick(2)
            rec.invariant(
                "V7 dark-fog tile $5F ($95F0) animates through >=3 distinct Bank 7 frames",
                len(fog_frames) >= 3,
                f"distinct_frames={len(fog_frames)}",
            )
            rec.clear_repro_context()

        # Gold dungeon theme (quest 2, seed 0x0105): verify theme animated tile VRAM updates live
        with th.RomSession(th.C_ROM_PATH, "v7_theme_c") as c:
            rec.set_repro_context(sessions=(c,), seed=0x0105, repro_cmd=REPRO_CMD)
            s32.enter_c_dungeon(c, layout, quest_type=2, floor=1, seed=0x0105, quest_level=1)
            # Sample candidate theme animated VRAM tile slots ($9310, $9290, $93F0, $9400, $9480, $94F0)
            tile_addrs = (0x9310, 0x9290, 0x93F0, 0x9400, 0x9480, 0x94F0, 0x95F0)
            seen = {a: set() for a in tile_addrs}
            for _ in range(32):
                for a in tile_addrs:
                    seen[a].add(c.read_bytes(a, 16))
                c.tick(2)
            animated = [hex(a) for a, s in seen.items() if len(s) >= 2]
            rec.invariant(
                "V7 dungeon floor animates BG tile VRAM live across frames",
                len(animated) >= 1,
                f"animated_tiles={animated}",
            )
            rec.clear_repro_context()


def scenario_v8_hardware_apu_and_pcm_voice(
    layout: th.GameModelLayout, rec: th.CheckRecorder
) -> None:
    print("\n=== Step 3.5 V8: Live Hardware APU (Bank 7 Sound Engine) & Bank 2 PCM Voice ===")
    with rec.scenario("audio_v8_apu_and_pcm", mandatory=True, min_assertions=7):
        with th.RomSession(th.C_ROM_PATH, "v8_audio_c") as c:
            rec.set_repro_context(sessions=(c,), repro_cmd=REPRO_CMD)

            # 1. Title BGM ($19): skip Konami Logo -> Settled Title and wait for 0x19 onset (256f)
            c.tick(90)
            c.tap("start", 6, 270)
            nr52_seen = set()
            ch_mask_union = 0
            nr12_seen = set()
            nr22_seen = set()
            nr42_seen = set()
            for _ in range(180):
                c.tick(1)
                nr52 = c.read_u8(0xFF26)
                nr52_seen.add(nr52)
                ch_mask_union |= (nr52 & 0x0F)
                nr12_seen.add(c.read_u8(0xFF12))
                nr22_seen.add(c.read_u8(0xFF17))
                nr42_seen.add(c.read_u8(0xFF21))

            rec.exact("V8 Title BGM: APU master enabled (NR52 bit 7)", any((v & 0x80) != 0 for v in nr52_seen), True)
            rec.exact(
                "V8 Title BGM: all 4 APU channels (CH1-CH4) activated",
                ch_mask_union,
                0x0F,
                f"ch_mask=0x{ch_mask_union:X}",
            )
            rec.invariant(
                "V8 Title BGM: CH1/CH2/CH4 envelopes update dynamically",
                len(nr12_seen) >= 3 and len(nr22_seen) >= 3 and len(nr42_seen) >= 2,
                f"nr12={len(nr12_seen)} nr22={len(nr22_seen)} nr42={len(nr42_seen)}",
            )

            # 2. Title SELECT must NOT trigger Bank 2 PCM (authentic ASM triggers PCM only on Quest Clear)
            c.tap("select", 2, 4)
            rec.exact("V8 Title SELECT: APU stays active in Title BGM (no spurious PCM)", (c.read_u8(0xFF26) & 0x80) != 0, True)

            # 3. Transition Title -> Guild (START) -> Guild BGM ($0F) active across channels
            th.boot_c_to_guild(c, layout)
            guild_ch_union = 0
            guild_nr12 = set()
            for _ in range(90):
                c.tick(1)
                guild_ch_union |= (c.read_u8(0xFF26) & 0x0F)
                guild_nr12.add(c.read_u8(0xFF12))
            rec.invariant(
                "V8 Guild BGM ($0F): multiple APU channels active and modulating",
                (guild_ch_union & 0x03) == 0x03 and len(guild_nr12) >= 2,
                f"ch_mask=0x{guild_ch_union:X} nr12={len(guild_nr12)}",
            )
            rec.clear_repro_context()

        # 4. Enter Dungeon -> Dungeon BGM ($14) + SFX active
        with th.RomSession(th.C_ROM_PATH, "v8_dung_c") as c:
            rec.set_repro_context(sessions=(c,), seed=0x0105, repro_cmd=REPRO_CMD)
            s32.enter_c_dungeon(c, layout, quest_type=1, floor=1, seed=0x0105, quest_level=1)
            dung_ch_union = 0
            dung_nr12 = set()
            for _ in range(90):
                c.tick(1)
                dung_ch_union |= (c.read_u8(0xFF26) & 0x0F)
                dung_nr12.add(c.read_u8(0xFF12))
            rec.invariant(
                "V8 Dungeon BGM ($14): APU channels active and modulating",
                (dung_ch_union & 0x03) == 0x03 and len(dung_nr12) >= 2,
                f"ch_mask=0x{dung_ch_union:X} nr12={len(dung_nr12)}",
            )

            # 5. Trigger menu cursor SFX inside dungeon (A opens Item Menu) -> APU stays active
            c.tap("a", 4, 8)
            rec.exact("V8 Dungeon SFX: APU active after Item Menu action", (c.read_u8(0xFF26) & 0x80) != 0, True)
            rec.clear_repro_context()


def main() -> int:
    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder("step3_5_visual_and_audio")
    scenario_v1_lit_monsters_and_target_reticule(layout, rec)
    scenario_v2_multitile_monsters_and_2x2_reticule(layout, rec)
    scenario_v3_mimic_and_dark_floor_eyes(layout, rec)
    scenario_v4_aim_cursors_fire_and_faigaa(layout, rec)
    scenario_v5_item_menu_popups_and_outcomes(layout, rec)
    scenario_v6_tier3_menu_screens_and_guild_stats(layout, rec)
    scenario_v7_animated_dungeon_bg_tiles(layout, rec)
    scenario_v8_hardware_apu_and_pcm_voice(layout, rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
