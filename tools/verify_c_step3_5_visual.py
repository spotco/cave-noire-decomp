#!/usr/bin/env python3
"""Step 3.5 Visual Verification Suite (Tier 1 OAM/VRAM Integrity + Tier 2 Semantic Parity).

Verifies Game Boy visual output of `c_src/cave_noire_c.gb` against the untouched
ASM oracle (`src/game.gb`) using the 3-tier strategy documented in `docs/TESTING.md`:

  - Tier 1 (OAM/VRAM Structural Integrity):
      * Every active on-screen OAM sprite (0 < y < 160, 0 < x < 168) MUST reference
        non-zero VRAM tile pixels (catches blank/unloaded VRAM placeholder tiles).
      * Every active-room monster MUST have >= 2*w*h non-blank OAM sprites covering
        its full footprint bounding box (1x1, 1x2, 2x1, 2x2).
      * Every active targeting/aim reticule (TARGET_ADJ, AIM_CURSOR, ADJ_ITEM) MUST
        draw all 4 corner sprites with proper top/bottom Y and left/right X bounds
        and X/Y flip attributes.

  - Tier 2 (Order-Independent Semantic Visual Parity vs. `src/game.gb`):
      * Compares active-room BG cells (20x16 tiles) by resolved 8x8 pixel hash
        (independent of dynamic VRAM tile-slot allocation).
      * Compares monster & targeting OAM sprites as an order-independent set of
        `(y, x, pixel_hash)` against ASM's valid animation-cycle sprite set
        (independent of ASM's OAM slot shuffling and 1-frame blink phase jitter,
        while enforcing exact screen coordinates, flips, palettes, and 2bpp pixels).

Scenarios (Step 3.5 Part 1 — Monsters & Targeting):
  V1. Lit 1x1 monsters (Tarantula) + adjacent monster TARGET_ADJ reticule (seed 0x0105)
  V2. Multi-tile monsters (1x2 Pester, 2x1 Knight, 2x2 Ogre) + 2x2 TARGET_ADJ reticule
  V3. Sleeping Mimic disguise (class 25) & dark-floor glowing eyes (seed 0x07BA)
  V4. Free-aim 1x1 Fire ($03) & 2x2 Faigaa ($0E) item targeting cursors

Usage:
    python tools/verify_c_step3_5_visual.py
"""

from __future__ import annotations

import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path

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


def main() -> int:
    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder("step3_5_visual_monsters_targeting")
    scenario_v1_lit_monsters_and_target_reticule(layout, rec)
    scenario_v2_multitile_monsters_and_2x2_reticule(layout, rec)
    scenario_v3_mimic_and_dark_floor_eyes(layout, rec)
    scenario_v4_aim_cursors_fire_and_faigaa(layout, rec)
    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
