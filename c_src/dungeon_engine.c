/*
 * Cave Noire — Portable C99 Procedural Dungeon Engine (c_src/dungeon_engine.c)
 *
 * Faithful humanized C99 port of Konami's original Cave Noire floor generator,
 * room symmetry/corridor carver, feature/item placement, and visibility rules:
 *   - Bank 0 $0456-$04A9 : 16-bit LCG RNG (`dungeon_rng_next`)
 *   - Bank 0 $1178-$13E7 : Floor depth, darkness, tiers, layouts, room picks
 *   - Bank 0 $2298-$2AAC : 8x8 floor grid transform, corridor alignment/carving,
 *                          terrain flip/normalization, special feature placement
 *   - Bank 0 $2D6B-$2DB4 : Item icon groups & terrain-class lookup table
 *   - Bank 1 $741F-$7677 : Weighted floor item pool, chests/gold, 3x3 fog reveal
 *
 * ZERO GBDK / hardware dependencies: compiles identically under GBDK-2020/SDCC
 * and desktop GCC/Clang (-std=c99 -Wall -Wextra -Werror).
 */

#include <string.h>
#include "dungeon_engine.h"
#include "det_rng.h"

#define ROM_BANK_2 2u
#define ROM_BANK_3 3u

/* Exact Bank 0 $2D6B item icon-group table (32 bytes, index = ItemId 0x00..0x1F). */
static const uint8_t ITEM_ICON_GROUP_TABLE[32] = {
    0x01u, 0x25u, 0x25u, 0x15u, 0x14u, 0x15u, 0x34u, 0x64u,
    0x35u, 0x36u, 0x35u, 0x15u, 0x33u, 0x11u, 0x11u, 0x11u,
    0x85u, 0x85u, 0x26u, 0x35u, 0x77u, 0x14u, 0x11u, 0x11u,
    0x47u, 0x48u, 0x47u, 0x48u, 0x55u, 0x56u, 0x56u, 0x56u
};

/* Exact Bank 0 $2D8B terrain-class lookup table (42 bytes, index = raw tile 0x00..0x29). */
static const uint8_t TERRAIN_CLASS_TABLE[42] = {
    0x80u, 0x80u, 0x80u, 0x80u, 0x80u, 0x80u, 0x80u, 0x80u, /* 0x00..0x07 */
    0x80u, 0x00u, 0x80u, 0x80u, 0x80u, 0x80u, 0x05u, 0x04u, /* 0x08..0x0F */
    0x07u, 0x08u, 0x80u, 0x01u, 0x80u, 0x00u, 0x00u, 0x00u, /* 0x10..0x17 */
    0x80u, 0x02u, 0x02u, 0x02u, 0x80u, 0x0Du, 0x05u, 0x03u, /* 0x18..0x1F */
    0x0Bu, 0x00u, 0x0Cu, 0x0Du, 0x00u, 0x00u, 0x00u, 0x00u, /* 0x20..0x27 */
    0x00u, 0x00u                                            /* 0x28..0x29 */
};

/* Exact Bank 1 $7591 bonus-slot item IDs (1-based index 1..10). */
static const uint8_t BONUS_ITEM_IDS[11] = {
    0x00u, /* unused 0 */
    0x07u, /* 1: Orb */
    0x18u, /* 2: Sword +1 */
    0x19u, /* 3: Sword +2 */
    0x1Au, /* 4: Sword +3 */
    0x1Bu, /* 5: Sword +5 */
    0x1Cu, /* 6: Shield +1 */
    0x1Du, /* 7: Shield +2 */
    0x1Eu, /* 8: Shield +3 */
    0x1Fu, /* 9: Shield +5 */
    0x14u  /* 10: Fairy Key (handled in special features) */
};

static uint8_t rom_u8(const DungeonRomSource *rom, uint8_t bank, uint16_t addr) {
    return rom->read_u8(bank, addr, rom->ctx);
}

static uint16_t rom_u16(const DungeonRomSource *rom, uint8_t bank, uint16_t addr) {
    uint16_t lo = (uint16_t)rom_u8(rom, bank, addr);
    uint16_t hi = (uint16_t)rom_u8(rom, bank, (uint16_t)(addr + 1u));
    return (uint16_t)(lo | (hi << 8));
}

static uint8_t bcd_to_bin(uint8_t bcd) {
    return (uint8_t)(((bcd >> 4) * 10u) + (bcd & 0x0Fu));
}

/* Exact port of Call_000_0456_CalculateRecordAddress ($0456-$04A9).
 * Computes next 16-bit LCG state via exact 17-bit carry arithmetic matching
 * the original SM83 assembly: state = (state * 23 + 0x0929) % 0x11D7.
 * Under `-DCN_DETERMINISTIC_RNG=1`, routes through Bank 0 `cn_det_rng_next()`
 * so every RNG call site, bound, pre/post state, and result is recorded.
 */
static uint8_t dungeon_rng_next_site(uint16_t *rng_state, uint8_t bound, uint8_t site_id) {
#ifdef CN_DETERMINISTIC_RNG
    return cn_det_rng_next(rng_state, bound, site_id);
#else
    uint16_t orig = *rng_state;
    uint32_t hl3  = ((uint32_t)orig << 3) & 0xFFFFu;
    uint32_t c    = 0u;
    uint32_t hl;
    (void)site_id;

    hl = hl3 + hl3;
    if (hl > 0xFFFFu) {
        c = 1u;
        hl &= 0xFFFFu;
    }
    hl += hl3;
    if (hl > 0xFFFFu) {
        c = 1u;
        hl &= 0xFFFFu;
    }
    hl += 0x0929u;
    if (hl > 0xFFFFu) {
        c = 1u;
        hl &= 0xFFFFu;
    }
    if (hl < orig) {
        c = 0u;
    }
    hl = (hl - (uint32_t)orig) & 0xFFFFu;

    {
        uint32_t val = (c << 16) | hl;
        val %= 0x11D7u;
        *rng_state = (uint16_t)val;
        if (bound == 0u) {
            bound = 0xFFu;
        }
        return (uint8_t)((val & 0xFFu) % (uint32_t)bound);
    }
#endif
}

uint8_t dungeon_rng_next(uint16_t *rng_state, uint8_t bound) {
    return dungeon_rng_next_site(rng_state, bound, CN_RNG_SITE_UNKNOWN);
}

void dungeon_state_clear(DungeonState *d) {
    uint8_t r, dir;
    memset(d, 0, sizeof(*d));
    d->warp_a_room   = DUNGEON_ROOM_NONE;
    d->warp_b_room   = DUNGEON_ROOM_NONE;
    d->player_facing = FACING_DOWN;
    d->crack_tap_dir = WORLD_FACING_NONE;
    for (r = 0; r < DUNGEON_MAX_ROOMS; r++) {
        for (dir = 0; dir < 4u; dir++) {
            d->rooms[r].secret_cursor_row[dir] = DUNGEON_CURSOR_NONE;
            d->rooms[r].secret_cursor_col[dir] = DUNGEON_CURSOR_NONE;
        }
    }
}

uint8_t dungeon_item_icon_group(uint8_t item_id) {
    if (item_id >= 32u) {
        return 0u;
    }
    return (uint8_t)((ITEM_ICON_GROUP_TABLE[item_id] >> 4) & 0x0Fu);
}

/* Port of Call_000_1224_LoadIndexedTableByte (Bank 2 $7216 + quest*10 + (level-1)). */
uint8_t dungeon_max_floor_for(uint8_t quest_type, uint8_t quest_level, const DungeonRomSource *rom) {
    uint16_t addr;
    if (quest_type < QUEST_MONSTER || quest_type > QUEST_FAIRY) {
        quest_type = QUEST_MONSTER;
    }
    if (quest_level < 1u) {
        quest_level = 1u;
    } else if (quest_level > MODEL_MAX_LEVEL) {
        quest_level = MODEL_MAX_LEVEL;
    }
    addr = (uint16_t)(0x7216u + (uint16_t)quest_type * 10u + (uint16_t)(quest_level - 1u));
    return bcd_to_bin(rom_u8(rom, ROM_BANK_2, addr));
}

/* Port of Call_000_11f2_DrawMonsterStats (Bank 2 $725A dark-floor bit table). */
bool dungeon_is_floor_dark(uint8_t quest_type, uint8_t floor, const DungeonRomSource *rom) {
    uint16_t ptr;
    uint8_t byte;
    uint8_t bit_n;
    uint8_t i;

    if (quest_type < QUEST_MONSTER || quest_type > QUEST_FAIRY) {
        quest_type = QUEST_MONSTER;
    }
    ptr = rom_u16(rom, ROM_BANK_2, (uint16_t)(0x725Au + (uint16_t)quest_type * 2u));
    byte = rom_u8(rom, ROM_BANK_2, (uint16_t)(ptr + (floor >> 3)));
    bit_n = (uint8_t)(floor & 7u);
    if (bit_n == 0u) {
        bit_n = 8u;
    }
    for (i = 0; i < bit_n; i++) {
        uint8_t msb = (uint8_t)((byte >> 7) & 1u);
        byte = (uint8_t)((byte << 1) | msb);
    }
    return ((byte & 0x80u) != 0u);
}

/* Port of Call_000_2ef1_ReadRoomTileAndOverlay tile-class resolution. */
uint8_t dungeon_tile_class(uint8_t raw_tile, const DungeonState *d) {
    if ((raw_tile & DUNGEON_OVERLAY_FLAG) != 0u) {
        uint8_t idx = (uint8_t)(raw_tile & 0x7Fu);
        if (d != NULL) {
            return ((d->overlay_item[idx] & DUNGEON_CHEST_CLOSED_BIT) != 0u) ? 0x89u : 0x0Au;
        }
        return 0x0Au;
    }
    if (raw_tile < 42u) {
        return TERRAIN_CLASS_TABLE[raw_tile];
    }
    return 0x00u;
}

bool dungeon_tile_is_solid(uint8_t raw_tile, const DungeonState *d) {
    return ((dungeon_tile_class(raw_tile, d) & 0x80u) != 0u);
}

bool dungeon_tile_is_walkable(uint8_t raw_tile, const DungeonState *d) {
    if (dungeon_tile_is_solid(raw_tile, d)) {
        return false;
    }
    /* Solid decoration pillar body ($1E) and lethal lava ($19-$1B) are non-walkable. */
    if (raw_tile == TILE_PILLAR_BODY || raw_tile == TILE_LAVA_A ||
        raw_tile == TILE_LAVA_B || raw_tile == TILE_LAVA_PIER) {
        return false;
    }
    return true;
}

bool dungeon_tile_is_dark(const DungeonRoom *room, uint8_t row, uint8_t col) {
    if (row >= DUNGEON_ROOM_ROWS || col >= DUNGEON_ROOM_COLS) {
        return false;
    }
    return ((room->dark_rows[row] & (uint16_t)(1u << col)) != 0u);
}

void dungeon_reveal_cell(DungeonRoom *room, uint8_t row, uint8_t col) {
    if (row < DUNGEON_ROOM_ROWS && col < DUNGEON_ROOM_COLS) {
        room->dark_rows[row] &= (uint16_t)(~(uint16_t)(1u << col));
    }
}

/* Exact port of Bank1_75E8_CountFloorRoomSlots (3x3 visibility reveal). */
void dungeon_reveal_around(DungeonRoom *room, uint8_t center_row, uint8_t center_col) {
    int8_t dr, dc;
    for (dr = -1; dr <= 1; dr++) {
        for (dc = -1; dc <= 1; dc++) {
            int16_t r = (int16_t)center_row + (int16_t)dr;
            int16_t c = (int16_t)center_col + (int16_t)dc;
            if (r >= 0 && r < (int16_t)DUNGEON_ROOM_ROWS &&
                c >= 0 && c < (int16_t)DUNGEON_ROOM_COLS) {
                dungeon_reveal_cell(room, (uint8_t)r, (uint8_t)c);
            }
        }
    }
}

void dungeon_reveal_room(DungeonRoom *room) {
    uint8_t r;
    for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
        room->dark_rows[r] = 0u;
    }
}

/* -------------------------------------------------------------------------
 * Internal Helpers (faithful to Bank 0 $1178-$2AAC & Bank 1 $741F-$75B9)
 * ------------------------------------------------------------------------- */

/* Read packed nibble from a floor-indexed Bank 2 table (odd floor -> low, even -> high). */
static uint8_t read_floor_nibble(const DungeonRomSource *rom, uint16_t base_ptr, uint8_t floor) {
    uint8_t byte = rom_u8(rom, ROM_BANK_2, (uint16_t)(base_ptr + (floor >> 1)));
    return ((floor & 1u) != 0u) ? (uint8_t)(byte & 0x0Fu) : (uint8_t)((byte >> 4) & 0x0Fu);
}

/* Port of Call_000_23a5_ReadIndexedTableByBitmask (Bank 2 $61D8/$61E8/$61F8). */
static uint8_t transform_exit_nibble(uint8_t nib, uint8_t xform, const DungeonRomSource *rom) {
    uint8_t v = (uint8_t)(nib & 0x0Fu);
    if (xform & 1u) v = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x61D8u + v)); /* V-flip */
    if (xform & 2u) v = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x61E8u + v)); /* H-flip */
    if (xform & 4u) v = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x61F8u + v)); /* 90 deg CCW */
    return (uint8_t)(v & 0x0Fu);
}

/* Port of Call_000_2a92_TransformPackedNibbles:
 *   packed low nibble  = row (0..7), flipped to 7 - row if (flip_flags & 1)
 *   packed high nibble = col (0..9), flipped to 9 - col if (flip_flags & 2)
 */
static void unpack_feature_coord(uint8_t packed, uint8_t flip_flags, uint8_t *out_row, uint8_t *out_col) {
    uint8_t row = (uint8_t)(packed & 0x0Fu);
    uint8_t col = (uint8_t)((packed >> 4) & 0x0Fu);
    if (flip_flags & 1u) {
        row = (uint8_t)(7u - row);
    }
    if (flip_flags & 2u) {
        col = (uint8_t)(9u - col);
    }
    *out_row = row;
    *out_col = col;
}

/* Read byte `offset` (0..4) of Bank 3 $5655 room feature coordinate record. */
static uint8_t read_room_feature_byte(const DungeonRomSource *rom, uint8_t template_id, uint8_t offset) {
    uint16_t rec = rom_u16(rom, ROM_BANK_3, (uint16_t)(0x5655u + (uint16_t)template_id * 2u));
    return rom_u8(rom, ROM_BANK_3, (uint16_t)(rec + offset));
}

/* Port of Call_000_253e_GetRandomInRange: random coordinate in [max(a0,b0), min(a1,b1)]. */
static uint8_t pick_overlap_coord(
    uint8_t a_min, uint8_t a_max,
    uint8_t b_min, uint8_t b_max,
    uint16_t *rng_state
) {
    uint8_t lo = (a_min > b_min) ? a_min : b_min;
    uint8_t hi = (a_max < b_max) ? a_max : b_max;
    if (hi <= lo) {
        return lo;
    }
    {
        uint8_t span = (uint8_t)(hi - lo);
        uint8_t r = (uint8_t)(dungeon_rng_next_site(rng_state, 0u, CN_RNG_SITE_CORRIDOR_POS) & 0x1Fu);
        /* Match ASM sub-loop: (-((r % span) - span)) + lo = (span - (r % span)) + lo */
        uint8_t mod = (uint8_t)(r % span);
        return (uint8_t)(lo + (span - mod));
    }
}

/* Port of Call_000_138b_LoadRecordAndFlags: pick room template_id & flip_flags. */
static void pick_room_template(
    uint8_t all_exits,
    uint8_t theme_id,
    uint8_t floor,
    uint8_t max_floor,
    uint16_t *rng_state,
    const DungeonRomSource *rom,
    uint8_t *out_template_id,
    uint8_t *out_flip_flags
) {
    uint8_t mask = (uint8_t)(all_exits & 0x0Fu);
    uint8_t cfg  = rom_u8(rom, ROM_BANK_3, (uint16_t)(0x491Du + mask));
    uint8_t flip = (uint8_t)(cfg & 0x03u);

    /* Bit 7: randomize H-flip (bit 1); Bit 6: randomize V-flip (bit 0) */
    if (cfg & 0x80u) {
        uint8_t r = (uint8_t)(dungeon_rng_next_site(rng_state, 0u, CN_RNG_SITE_ROOM_HFLIP) & 0x02u);
        flip = (uint8_t)((flip & ~0x02u) | r);
    }
    if (cfg & 0x40u) {
        uint8_t r = (uint8_t)(dungeon_rng_next_site(rng_state, 0u, CN_RNG_SITE_ROOM_VFLIP) & 0x01u);
        flip = (uint8_t)((flip & ~0x01u) | r);
    }
    *out_flip_flags = (uint8_t)(flip & 0x03u);

    {
        uint16_t theme_tbl = rom_u16(rom, ROM_BANK_3, (uint16_t)(0x492Du + (uint16_t)theme_id * 2u));
        uint16_t list_ptr  = rom_u16(rom, ROM_BANK_3, (uint16_t)(theme_tbl + (uint16_t)mask * 2u));
        uint8_t  count     = rom_u8(rom, ROM_BANK_3, list_ptr);
        uint8_t  pick      = dungeon_rng_next_site(rng_state, count, CN_RNG_SITE_ROOM_TEMPLATE);
        uint8_t  tpl       = rom_u8(rom, ROM_BANK_3, (uint16_t)(list_ptr + 1u + pick));
        if (floor >= max_floor) {
            tpl = 0x07u; /* Final floor uses the open cross template ($07) */
        }
        *out_template_id = tpl;
    }
}

/* Port of Call_000_23c2 / 23eb / 2415: transform 8x8 floor_grid in-place. */
static void transform_floor_grid(uint8_t grid[DUNGEON_GRID_CELLS], uint8_t xform) {
    uint8_t tmp[DUNGEON_GRID_CELLS];
    uint8_t r, c;

    if (xform & 1u) { /* Vertical flip (rows reversed) */
        memcpy(tmp, grid, DUNGEON_GRID_CELLS);
        for (r = 0; r < 8u; r++) {
            for (c = 0; c < 8u; c++) {
                grid[(7u - r) * 8u + c] = tmp[r * 8u + c];
            }
        }
    }
    if (xform & 2u) { /* Horizontal flip (cols reversed) */
        memcpy(tmp, grid, DUNGEON_GRID_CELLS);
        for (r = 0; r < 8u; r++) {
            for (c = 0; c < 8u; c++) {
                grid[r * 8u + (7u - c)] = tmp[r * 8u + c];
            }
        }
    }
    if (xform & 4u) { /* 90 deg CCW rotation: dst(7 - c, r) = src(r, c) */
        memcpy(tmp, grid, DUNGEON_GRID_CELLS);
        for (r = 0; r < 8u; r++) {
            for (c = 0; c < 8u; c++) {
                grid[(7u - c) * 8u + r] = tmp[r * 8u + c];
            }
        }
    }
}

/* Port of Call_000_2626: load 8x10 template, H/V flip with tile LUTs, top-edge pass. */
static void build_room_terrain(DungeonRoom *room, const DungeonRomSource *rom) {
    uint16_t tpl_ptr = rom_u16(rom, ROM_BANK_3, (uint16_t)(0x55D5u + (uint16_t)room->template_id * 2u));
    uint8_t r, c;

    for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
        for (c = 0; c < DUNGEON_ROOM_COLS; c++) {
            room->tiles[r][c] = rom_u8(rom, ROM_BANK_3, (uint16_t)(tpl_ptr + (uint16_t)r * 10u + c));
        }
    }

    /* H-flip first (Bank 2 $625D tile mirror LUT) — matches Call_000_269c */
    if (room->flip_flags & 2u) {
        for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
            for (c = 0; c < 5u; c++) {
                uint8_t a = room->tiles[r][c];
                uint8_t b = room->tiles[r][9u - c];
                room->tiles[r][c]      = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x625Du + b));
                room->tiles[r][9u - c] = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x625Du + a));
            }
        }
    }

    /* V-flip second (Bank 2 $6232 tile mirror LUT) — matches Call_000_2660 */
    if (room->flip_flags & 1u) {
        for (r = 0; r < 4u; r++) {
            for (c = 0; c < DUNGEON_ROOM_COLS; c++) {
                uint8_t a = room->tiles[r][c];
                uint8_t b = room->tiles[7u - r][c];
                room->tiles[r][c]      = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x6232u + b));
                room->tiles[7u - r][c] = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x6232u + a));
            }
        }
    }

    /* Top-edge terrain normalization (Call_000_26d9_ProcessTenEntries) */
    for (c = 0; c < DUNGEON_ROOM_COLS; c++) {
        uint8_t in_run = 0u;
        for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
            uint8_t t = room->tiles[r][c];
            uint8_t repl = 0u;
            bool special = false;
            if (t == 0x2Au) {
                t = 0x07u;
                room->tiles[r][c] = t;
            }
            if (t == TILE_LAVA_A || t == TILE_LAVA_B) {
                repl = TILE_LAVA_PIER;
                special = true;
            } else if (t == TILE_PILLAR_BODY) {
                repl = TILE_HOLE;
                special = true;
            } else if (t == TILE_CRACK_RAW) {
                repl = TILE_CRACK;
                special = true;
            }
            if (special) {
                if (in_run == 0u) {
                    in_run = 1u;
                    room->tiles[r][c] = repl;
                }
            } else {
                in_run = 0u;
            }
        }
    }
}

/* Port of Call_000_2724_InitMonsterPlacementTable: carve open corridors or store secret cursors. */
static void carve_room_corridors(DungeonRoom *room, const DungeonRomSource *rom) {
    uint8_t all_exits = (uint8_t)(room->open_exits | room->secret_exits);
    uint8_t open      = room->open_exits;

    /* North exit (DIR_NORTH, bit 0): scan downward from row 0 at col = corridor_pos[0] */
    if (all_exits & DIR_BIT_NORTH) {
        uint8_t col = room->corridor_pos[DIR_NORTH];
        if (col < DUNGEON_ROOM_COLS) {
            if (open & DIR_BIT_NORTH) {
                uint8_t r;
                for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
                    if (room->tiles[r][col] == TILE_FLOOR) break;
                    room->tiles[r][col] = TILE_FLOOR;
                    if (col + 1u < DUNGEON_ROOM_COLS) {
                        uint8_t right_t = room->tiles[r][col + 1u];
                        room->tiles[r][col + 1u] = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x638Au + right_t));
                    }
                    if (col > 0u) {
                        uint8_t left_t = room->tiles[r][col - 1u];
                        room->tiles[r][col - 1u] = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x63B5u + left_t));
                    }
                }
            } else {
                uint8_t r;
                for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
                    if (room->tiles[r][col] == TILE_FLOOR) {
                        if (r > 0u) {
                            room->secret_cursor_row[DIR_NORTH] = (uint8_t)(r - 1u);
                            room->secret_cursor_col[DIR_NORTH] = col;
                        }
                        break;
                    }
                }
            }
        }
    }

    /* South exit (DIR_SOUTH, bit 2): scan upward from row 7 at col = corridor_pos[2] */
    if (all_exits & DIR_BIT_SOUTH) {
        uint8_t col = room->corridor_pos[DIR_SOUTH];
        if (col < DUNGEON_ROOM_COLS) {
            if (open & DIR_BIT_SOUTH) {
                int8_t r;
                for (r = (int8_t)(DUNGEON_ROOM_ROWS - 1u); r >= 0; r--) {
                    if (room->tiles[r][col] == TILE_FLOOR) break;
                    room->tiles[r][col] = TILE_FLOOR;
                    if (col + 1u < DUNGEON_ROOM_COLS) {
                        uint8_t right_t = room->tiles[r][col + 1u];
                        room->tiles[r][col + 1u] = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x6334u + right_t));
                    }
                    if (col > 0u) {
                        uint8_t left_t = room->tiles[r][col - 1u];
                        room->tiles[r][col - 1u] = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x635Fu + left_t));
                    }
                }
            } else {
                int8_t r;
                for (r = (int8_t)(DUNGEON_ROOM_ROWS - 1u); r >= 0; r--) {
                    if (room->tiles[r][col] == TILE_FLOOR) {
                        if (r + 1 < (int8_t)DUNGEON_ROOM_ROWS) {
                            room->secret_cursor_row[DIR_SOUTH] = (uint8_t)(r + 1);
                            room->secret_cursor_col[DIR_SOUTH] = col;
                        }
                        break;
                    }
                }
            }
        }
    }

    /* East exit (DIR_EAST, bit 1): scan leftward from col 9 at row = corridor_pos[1] */
    if (all_exits & DIR_BIT_EAST) {
        uint8_t row = room->corridor_pos[DIR_EAST];
        if (row < DUNGEON_ROOM_ROWS) {
            if (open & DIR_BIT_EAST) {
                int8_t c;
                for (c = (int8_t)(DUNGEON_ROOM_COLS - 1u); c >= 0; c--) {
                    if (room->tiles[row][c] == TILE_FLOOR) break;
                    room->tiles[row][c] = TILE_FLOOR;
                    if (row > 0u) {
                        uint8_t up_t = room->tiles[row - 1u][c];
                        room->tiles[row - 1u][c] = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x6288u + up_t));
                    }
                    if (row + 1u < DUNGEON_ROOM_ROWS) {
                        uint8_t dn_t = room->tiles[row + 1u][c];
                        room->tiles[row + 1u][c] = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x62B3u + dn_t));
                    }
                }
            } else {
                int8_t c;
                for (c = (int8_t)(DUNGEON_ROOM_COLS - 1u); c >= 0; c--) {
                    if (room->tiles[row][c] == TILE_FLOOR) {
                        if (c + 1 < (int8_t)DUNGEON_ROOM_COLS) {
                            room->secret_cursor_row[DIR_EAST] = row;
                            room->secret_cursor_col[DIR_EAST] = (uint8_t)(c + 1);
                        }
                        break;
                    }
                }
            }
        }
    }

    /* West exit (DIR_WEST, bit 3): scan rightward from col 0 at row = corridor_pos[3] */
    if (all_exits & DIR_BIT_WEST) {
        uint8_t row = room->corridor_pos[DIR_WEST];
        if (row < DUNGEON_ROOM_ROWS) {
            if (open & DIR_BIT_WEST) {
                uint8_t c;
                for (c = 0; c < DUNGEON_ROOM_COLS; c++) {
                    if (room->tiles[row][c] == TILE_FLOOR) break;
                    room->tiles[row][c] = TILE_FLOOR;
                    if (row > 0u) {
                        uint8_t up_t = room->tiles[row - 1u][c];
                        room->tiles[row - 1u][c] = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x62DEu + up_t));
                    }
                    if (row + 1u < DUNGEON_ROOM_ROWS) {
                        uint8_t dn_t = room->tiles[row + 1u][c];
                        room->tiles[row + 1u][c] = rom_u8(rom, ROM_BANK_2, (uint16_t)(0x6309u + dn_t));
                    }
                }
            } else {
                uint8_t c;
                for (c = 0; c < DUNGEON_ROOM_COLS; c++) {
                    if (room->tiles[row][c] == TILE_FLOOR) {
                        if (c > 0u) {
                            room->secret_cursor_row[DIR_WEST] = row;
                            room->secret_cursor_col[DIR_WEST] = (uint8_t)(c - 1u);
                        }
                        break;
                    }
                }
            }
        }
    }
}

/* Load quest+level 32-byte item weight table from Bank 2 $6D4E (Call_000_1248). */
static void load_quest_level_item_pool(
    DungeonState *d,
    uint8_t quest_type,
    uint8_t quest_level,
    const DungeonRomSource *rom
) {
    uint16_t q_ptr = rom_u16(rom, ROM_BANK_2, (uint16_t)(0x6D4Eu + (uint16_t)quest_type * 2u));
    uint16_t l_ptr = rom_u16(rom, ROM_BANK_2, (uint16_t)(q_ptr + (uint16_t)(quest_level - 1u) * 2u));
    uint8_t i;
    for (i = 0; i < DUNGEON_ITEM_POOL_SIZE; i++) {
        d->item_pool[i] = rom_u8(rom, ROM_BANK_2, (uint16_t)(l_ptr + i));
    }
}

/* Port of Call_001_75a8_RollWeightedItemType + Call_001_741f_PickFromWeightTable. */
static uint8_t roll_weighted_item(
    DungeonState *d,
    uint8_t quest_type,
    uint8_t quest_level,
    uint16_t *rng_state,
    const DungeonRomSource *rom
) {
    uint8_t attempt;
    for (attempt = 0; attempt < 2u; attempt++) {
        uint16_t sum = 0u;
        uint8_t i;
        for (i = 0; i < DUNGEON_ITEM_POOL_SIZE; i++) {
            sum += d->item_pool[i];
        }
        if (sum == 0u || sum > 255u) {
            load_quest_level_item_pool(d, quest_type, quest_level, rom);
            continue;
        }
        {
            uint8_t r = dungeon_rng_next_site(rng_state, (uint8_t)sum, CN_RNG_SITE_WEIGHTED_ITEM);
            for (i = 0; i < DUNGEON_ITEM_POOL_SIZE; i++) {
                if (r < d->item_pool[i]) {
                    d->item_pool[i]--;
                    return i;
                }
                r = (uint8_t)(r - d->item_pool[i]);
            }
        }
    }
    return ITEM_HEAL;
}

/* Port of Bank1_4F27_TryPickupItemFromTile / Call_001_4f30: allocate overlay slot & stamp tile. */
static bool place_overlay_item(
    DungeonState *d,
    uint8_t room_id,
    uint8_t row,
    uint8_t col,
    uint8_t overlay_byte
) {
    uint8_t slot;
    if (room_id < 1u || room_id > d->room_count) return false;
    if (row >= DUNGEON_ROOM_ROWS || col >= DUNGEON_ROOM_COLS) return false;

    /* Scan all 128 slots 0..127, matching ASM Call_001_4f0e ($D500..$D57F, b=$80). */
    for (slot = 0u; slot < DUNGEON_MAX_OVERLAYS; slot++) {
        if (d->overlay_item[slot] == 0u) {
            DungeonRoom *rm = &d->rooms[room_id - 1u];
            d->overlay_item[slot] = overlay_byte;
            d->overlay_under_tile[slot] = rm->tiles[row][col];
            rm->tiles[row][col] = (uint8_t)(DUNGEON_OVERLAY_FLAG | slot);
            if ((uint8_t)(slot + 1u) > d->overlay_count) {
                d->overlay_count = (uint8_t)(slot + 1u);
            }
            return true;
        }
    }
    return false;
}

/* Clean rollback helper when generation detects malformed/invalid data. */
static bool fail_floor_generation(
    DungeonState *d,
    const uint8_t saved_pool[DUNGEON_ITEM_POOL_SIZE],
    uint8_t saved_quest_complete,
    uint8_t saved_quest_progress,
    uint16_t saved_turn_count
) {
    dungeon_state_clear(d);
    memcpy(d->item_pool, saved_pool, DUNGEON_ITEM_POOL_SIZE);
    d->quest_complete = saved_quest_complete;
    d->quest_progress = saved_quest_progress;
    d->turn_count     = saved_turn_count;
    return false;
}

/* -------------------------------------------------------------------------
 * Public Entrypoint: Full Procedural Floor Generation
 * ------------------------------------------------------------------------- */

bool dungeon_generate_floor(GameModel *m, const DungeonRomSource *rom) {
    DungeonState *d;
    uint8_t quest_type;
    uint8_t quest_level;
    uint8_t floor;
    uint8_t layout_count;
    uint8_t layout_idx;
    uint16_t layout_tbl;
    uint16_t layout_ptr;
    uint8_t exit_bytes[DUNGEON_MAX_ROOMS];
    uint8_t r_min[DUNGEON_MAX_ROOMS], r_max[DUNGEON_MAX_ROOMS];
    uint8_t c_min[DUNGEON_MAX_ROOMS], c_max[DUNGEON_MAX_ROOMS];
    uint8_t assigned_dirs[DUNGEON_MAX_ROOMS];
    uint8_t bonus_slots[10]; /* equivalent to WRAM $C272..$C27B */
    uint8_t eligible_item_rooms;
    uint8_t saved_pool[DUNGEON_ITEM_POOL_SIZE];
    uint8_t saved_quest_complete;
    uint8_t saved_quest_progress;
    uint16_t saved_turn_count;
    uint8_t i, r, c;

    if (m == NULL || rom == NULL || rom->read_u8 == NULL) {
        return false;
    }

    d = &m->dungeon;
    quest_type = m->quest.quest_type;
    if (quest_type < QUEST_MONSTER || quest_type > QUEST_FAIRY) {
        quest_type = QUEST_MONSTER;
    }
    quest_level = m->quest.quest_level;
    if (quest_level < 1u) {
        quest_level = 1u;
    } else if (quest_level > MODEL_MAX_LEVEL) {
        quest_level = MODEL_MAX_LEVEL;
    }
    floor = m->current_floor;
    if (floor < 1u) {
        floor = 1u;
    }

    /* Preserve depleting item pool, quest completion, and turn counter across floors. */
    memcpy(saved_pool, d->item_pool, DUNGEON_ITEM_POOL_SIZE);
    saved_quest_complete = d->quest_complete;
    saved_quest_progress = d->quest_progress;
    saved_turn_count     = d->turn_count;

    dungeon_state_clear(d);
    memcpy(d->item_pool, saved_pool, DUNGEON_ITEM_POOL_SIZE);
    d->quest_complete = saved_quest_complete;
    d->quest_progress = saved_quest_progress;
    d->turn_count     = saved_turn_count;

    /* 1. Theme, max floor, darkness flag, spawn tier & layout tier (Bank 0 $1178-$123D). */
    d->theme_id      = (uint8_t)((quest_type - 1u) & 3u);
    d->max_floor     = dungeon_max_floor_for(quest_type, quest_level, rom);
    d->is_dark_floor = dungeon_is_floor_dark(quest_type, floor, rom) ? 1u : 0u;

    /* Initialize dark bitmask across all rooms (all 10 columns dark if dark floor). */
    if (d->is_dark_floor) {
        for (i = 0; i < DUNGEON_MAX_ROOMS; i++) {
            for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
                d->rooms[i].dark_rows[r] = 0x03FFu;
            }
        }
    }

    /* Floor symmetry transform (Call_000_1178: rng(0) & 7). */
    d->floor_transform = (uint8_t)(dungeon_rng_next_site(&m->rng_state, 0u, CN_RNG_SITE_FLOOR_TRANSFORM) & 7u);

    {
        uint16_t sp_q  = rom_u16(rom, ROM_BANK_2, (uint16_t)(0x7276u + (uint16_t)quest_type * 2u));
        uint16_t sp_l  = rom_u16(rom, ROM_BANK_2, (uint16_t)(sp_q + (uint16_t)(quest_level - 1u) * 2u));
        uint8_t  sp    = read_floor_nibble(rom, sp_l, floor);
        uint16_t lt_l  = rom_u16(rom, ROM_BANK_2, (uint16_t)(0x7262u + (uint16_t)quest_level * 2u));
        uint8_t  lt    = read_floor_nibble(rom, lt_l, floor);

        if (sp > 7u) sp = 7u;
        d->spawn_tier = sp;

        if (d->is_dark_floor && lt > 0u) {
            lt--;
        }
        if (lt > 9u) lt = 9u;
        d->layout_tier = lt;
    }

    /* 2. Pick floor layout template from Bank 3 $4000/$4014 (Call_000_1320). */
    layout_count = rom_u8(rom, ROM_BANK_3, (uint16_t)(0x4014u + d->layout_tier));
    if (layout_count == 0u) {
        return fail_floor_generation(d, saved_pool, saved_quest_complete, saved_quest_progress, saved_turn_count);
    }
    layout_idx   = dungeon_rng_next_site(&m->rng_state, layout_count, CN_RNG_SITE_FLOOR_LAYOUT);
    layout_tbl   = rom_u16(rom, ROM_BANK_3, (uint16_t)(0x4000u + (uint16_t)d->layout_tier * 2u));
    layout_ptr   = rom_u16(rom, ROM_BANK_3, (uint16_t)(layout_tbl + (uint16_t)layout_idx * 2u));

    d->room_count  = rom_u8(rom, ROM_BANK_3, (uint16_t)(layout_ptr + 0u));
    d->start_room  = rom_u8(rom, ROM_BANK_3, (uint16_t)(layout_ptr + 1u));
    d->stairs_room = rom_u8(rom, ROM_BANK_3, (uint16_t)(layout_ptr + 2u));
    d->exit_room   = rom_u8(rom, ROM_BANK_3, (uint16_t)(layout_ptr + 3u));
    d->key_room    = rom_u8(rom, ROM_BANK_3, (uint16_t)(layout_ptr + 4u));
    d->fairy_room  = rom_u8(rom, ROM_BANK_3, (uint16_t)(layout_ptr + 5u));
    d->warp_a_room = rom_u8(rom, ROM_BANK_3, (uint16_t)(layout_ptr + 6u));
    d->warp_b_room = rom_u8(rom, ROM_BANK_3, (uint16_t)(layout_ptr + 7u));

    if (d->room_count < 1u || d->room_count > DUNGEON_MAX_ROOMS ||
        d->start_room < 1u || d->start_room > d->room_count) {
        return fail_floor_generation(d, saved_pool, saved_quest_complete, saved_quest_progress, saved_turn_count);
    }
    for (i = 0; i < d->room_count; i++) {
        exit_bytes[i] = rom_u8(rom, ROM_BANK_3, (uint16_t)(layout_ptr + 16u + i));
    }

    /* Port of Call_000_2308_InitMonsterStatSubRecord ($2308-$2327):
     * every room starts with spawn_tier as its monster encounter bucket, and
     * floors with >= 5 rooms draw 1 RNG call to assign one room tier 5.
     */
    for (i = 0; i < DUNGEON_MAX_ROOMS; i++) {
        m->combat.room_spawn_bucket[i] = d->spawn_tier;
    }
    if (d->room_count >= 5u) {
        uint8_t special_idx = dungeon_rng_next_site(&m->rng_state, d->room_count, CN_RNG_SITE_TIER5_ROOM);
        if (special_idx < DUNGEON_MAX_ROOMS) {
            m->combat.room_spawn_bucket[special_idx] = 5u;
        }
    }

    /* 3. Expand 8x8 room-grid bitmask & pick each room's exits, template & flip flags
     *    (Call_000_2338 + Call_000_235c + Call_000_2384 + Call_000_138b).
     */
    {
        uint8_t next_id = 1u;
        for (r = 0; r < DUNGEON_GRID_DIM; r++) {
            uint8_t row_bits = rom_u8(rom, ROM_BANK_3, (uint16_t)(layout_ptr + 8u + r));
            for (c = 0; c < DUNGEON_GRID_DIM; c++) {
                if ((row_bits & (uint8_t)(0x80u >> c)) != 0u && next_id <= d->room_count) {
                    DungeonRoom *rm = &d->rooms[next_id - 1u];
                    uint8_t raw_ex = exit_bytes[next_id - 1u];
                    uint8_t all_ex  = transform_exit_nibble((uint8_t)(raw_ex & 0x0Fu), d->floor_transform, rom);
                    uint8_t open_ex = transform_exit_nibble((uint8_t)((raw_ex >> 4) & 0x0Fu), d->floor_transform, rom);

                    d->floor_grid[r * 8u + c] = next_id;
                    rm->active       = next_id;
                    rm->open_exits   = open_ex;
                    rm->secret_exits = (uint8_t)(all_ex & (uint8_t)(~open_ex) & 0x0Fu);

                    pick_room_template(
                        all_ex, d->theme_id, floor, d->max_floor,
                        &m->rng_state, rom,
                        &rm->template_id, &rm->flip_flags
                    );
                    next_id++;
                }
            }
        }
        if ((uint8_t)(next_id - 1u) != d->room_count) {
            return fail_floor_generation(d, saved_pool, saved_quest_complete, saved_quest_progress, saved_turn_count);
        }
    }

    /* Apply V-flip / H-flip / 90 deg CCW rotation to the 8x8 floor grid and record room coords. */
    transform_floor_grid(d->floor_grid, d->floor_transform);
    for (r = 0; r < DUNGEON_GRID_DIM; r++) {
        for (c = 0; c < DUNGEON_GRID_DIM; c++) {
            uint8_t rid = d->floor_grid[r * 8u + c];
            if (rid >= 1u && rid <= d->room_count) {
                d->rooms[rid - 1u].grid_row = r;
                d->rooms[rid - 1u].grid_col = c;
            }
        }
    }

    /* 4. Unpack & reflect per-room connector ranges (Call_000_245c / Bank 3 $5455). */
    for (i = 0; i < d->room_count; i++) {
        DungeonRoom *rm = &d->rooms[i];
        uint16_t addr = (uint16_t)(0x5455u + (uint16_t)rm->template_id * 2u);
        uint8_t b0 = rom_u8(rom, ROM_BANK_3, addr);
        uint8_t b1 = rom_u8(rom, ROM_BANK_3, (uint16_t)(addr + 1u));
        uint8_t rn0 = (uint8_t)((b0 >> 4) & 0x0Fu);
        uint8_t rn1 = (uint8_t)(b0 & 0x0Fu);
        uint8_t cn0 = (uint8_t)((b1 >> 4) & 0x0Fu);
        uint8_t cn1 = (uint8_t)(b1 & 0x0Fu);

        if (rm->flip_flags & 1u) {
            uint8_t nr0 = (uint8_t)(7u - rn1);
            uint8_t nr1 = (uint8_t)(7u - rn0);
            rn0 = nr0; rn1 = nr1;
        }
        if (rm->flip_flags & 2u) {
            uint8_t nc0 = (uint8_t)(9u - cn1);
            uint8_t nc1 = (uint8_t)(9u - cn0);
            cn0 = nc0; cn1 = nc1;
        }
        r_min[i] = rn0; r_max[i] = rn1;
        c_min[i] = cn0; c_max[i] = cn1;
        assigned_dirs[i] = 0u;
    }

    /* 5. Pairwise corridor coordinate alignment between adjacent rooms (Call_000_24a8). */
    for (i = 0; i < d->room_count; i++) {
        DungeonRoom *rm = &d->rooms[i];
        uint8_t all_ex = (uint8_t)(rm->open_exits | rm->secret_exits);
        uint8_t todo   = (uint8_t)(all_ex ^ assigned_dirs[i]);
        uint8_t dir;

        static const int8_t  DR[4]  = { -1,  0,  1,  0 };
        static const int8_t  DC[4]  = {  0,  1,  0, -1 };
        static const uint8_t OPP[4] = { DIR_SOUTH, DIR_WEST, DIR_NORTH, DIR_EAST };

        for (dir = 0; dir < 4u; dir++) {
            uint8_t dbit = (uint8_t)(1u << dir);
            if ((todo & dbit) == 0u) {
                continue;
            }
            {
                int16_t nr = (int16_t)rm->grid_row + (int16_t)DR[dir];
                int16_t nc = (int16_t)rm->grid_col + (int16_t)DC[dir];
                if (nr >= 0 && nr < (int16_t)DUNGEON_GRID_DIM &&
                    nc >= 0 && nc < (int16_t)DUNGEON_GRID_DIM) {
                    uint8_t n_rid = d->floor_grid[(uint8_t)nr * 8u + (uint8_t)nc];
                    if (n_rid >= 1u && n_rid <= d->room_count) {
                        uint8_t n_idx = (uint8_t)(n_rid - 1u);
                        uint8_t pos;
                        if (dir == DIR_NORTH || dir == DIR_SOUTH) {
                            pos = pick_overlap_coord(c_min[i], c_max[i], c_min[n_idx], c_max[n_idx], &m->rng_state);
                        } else {
                            pos = pick_overlap_coord(r_min[i], r_max[i], r_min[n_idx], r_max[n_idx], &m->rng_state);
                        }
                        rm->corridor_pos[dir] = pos;
                        d->rooms[n_idx].corridor_pos[OPP[dir]] = pos;
                        assigned_dirs[i]     |= dbit;
                        assigned_dirs[n_idx] |= (uint8_t)(1u << OPP[dir]);
                    }
                }
            }
        }
    }

    /* 6. Build 8x10 terrain for every room & carve open corridors / secret cursors. */
    for (i = 0; i < d->room_count; i++) {
        build_room_terrain(&d->rooms[i], rom);
        carve_room_corridors(&d->rooms[i], rom);
    }

    /* 7. Count item-eligible rooms & roll optional guaranteed bonus slot (Bank 1 $743F). */
    eligible_item_rooms = 0u;
    for (i = 0; i < d->room_count; i++) {
        if (read_room_feature_byte(rom, d->rooms[i].template_id, 4u) != 0xFFu) {
            eligible_item_rooms++;
        }
    }
    memset(bonus_slots, 0xFF, sizeof(bonus_slots));
    if (eligible_item_rooms > 0u) {
        uint8_t pick = dungeon_rng_next_site(&m->rng_state, eligible_item_rooms, CN_RNG_SITE_BONUS_ROOM);
        uint16_t b_q = rom_u16(rom, ROM_BANK_2, (uint16_t)(0x6DA6u + (uint16_t)quest_type * 2u));
        uint16_t b_l = rom_u16(rom, ROM_BANK_2, (uint16_t)(b_q + (uint16_t)(quest_level - 1u) * 2u));
        uint8_t nib  = read_floor_nibble(rom, b_l, floor);
        if (nib >= 1u && nib <= 10u) {
            bonus_slots[nib - 1u] = pick;
        }
    }

    /* 8. Place floor special features (Call_000_2981_PlaceFloorSpecialFeatures). */
    /* 8a. Stairs down ($10) if floor < max_floor */
    if (floor < d->max_floor && d->stairs_room >= 1u && d->stairs_room <= d->room_count) {
        DungeonRoom *rm = &d->rooms[d->stairs_room - 1u];
        uint8_t packed = read_room_feature_byte(rom, rm->template_id, 1u);
        uint8_t sr, sc;
        unpack_feature_coord(packed, rm->flip_flags, &sr, &sc);
        if (sr < DUNGEON_ROOM_ROWS && sc < DUNGEON_ROOM_COLS) {
            rm->tiles[sr][sc] = TILE_STAIRS_DOWN;
        }
    }

    /* 8b. Fairy Cage ($22) & Fairy Key ($14 exposed overlay) on Fairy Quest when bonus_slots[9] active.
     * Exact ASM $22C6/$2A0C: $C266 starts cleared (0x00) and is only populated when a cage is placed.
     */
    m->combat.fairy_cage_under_tile = 0u;
    if (quest_type == QUEST_FAIRY && !d->quest_complete && bonus_slots[9] != 0xFFu) {
        if (d->fairy_room >= 1u && d->fairy_room <= d->room_count) {
            DungeonRoom *rm = &d->rooms[d->fairy_room - 1u];
            uint8_t packed = read_room_feature_byte(rom, rm->template_id, 1u);
            uint8_t fr, fc;
            unpack_feature_coord(packed, rm->flip_flags, &fr, &fc);
            if (fr < DUNGEON_ROOM_ROWS && fc < DUNGEON_ROOM_COLS) {
                /* Save overwritten tile ($10 if fairy_room == stairs_room, else $09; $C266) */
                m->combat.fairy_cage_under_tile = rm->tiles[fr][fc];
                rm->tiles[fr][fc] = TILE_FAIRY_CAGE;
            }
        }
        if (d->key_room >= 1u && d->key_room <= d->room_count) {
            DungeonRoom *rm = &d->rooms[d->key_room - 1u];
            uint8_t packed = read_room_feature_byte(rom, rm->template_id, 2u);
            uint8_t kr, kc;
            unpack_feature_coord(packed, rm->flip_flags, &kr, &kc);
            place_overlay_item(d, d->key_room, kr, kc, ITEM_KEY);
        }
    }

    /* 8c. Warp tile pair ($20) in warp_a_room and warp_b_room if valid */
    if (d->warp_a_room >= 1u && d->warp_a_room <= d->room_count) {
        DungeonRoom *rm = &d->rooms[d->warp_a_room - 1u];
        uint8_t packed = read_room_feature_byte(rom, rm->template_id, 3u);
        if (packed != 0xFFu) {
            uint8_t wr, wc;
            unpack_feature_coord(packed, rm->flip_flags, &wr, &wc);
            if (wr < DUNGEON_ROOM_ROWS && wc < DUNGEON_ROOM_COLS) {
                rm->tiles[wr][wc] = TILE_WARP;
            }
        }
    }
    if (d->warp_b_room >= 1u && d->warp_b_room <= d->room_count) {
        DungeonRoom *rm = &d->rooms[d->warp_b_room - 1u];
        uint8_t packed = read_room_feature_byte(rom, rm->template_id, 3u);
        if (packed != 0xFFu) {
            uint8_t wr, wc;
            unpack_feature_coord(packed, rm->flip_flags, &wr, &wc);
            if (wr < DUNGEON_ROOM_ROWS && wc < DUNGEON_ROOM_COLS) {
                rm->tiles[wr][wc] = TILE_WARP;
            }
        }
    }

    /* Clear bonus_slots[9] ($C27B) before floor chest loop (matches $2990-$2992). */
    bonus_slots[9] = 0xFFu;

    /* 8d. Exit door ($11) if quest objective is already complete */
    if (d->quest_complete && d->exit_room >= 1u && d->exit_room <= d->room_count) {
        DungeonRoom *rm = &d->rooms[d->exit_room - 1u];
        uint8_t packed = read_room_feature_byte(rom, rm->template_id, 2u);
        uint8_t er, ec;
        unpack_feature_coord(packed, rm->flip_flags, &er, &ec);
        if (er < DUNGEON_ROOM_ROWS && ec < DUNGEON_ROOM_COLS) {
            rm->tiles[er][ec] = TILE_EXIT_DOOR;
        }
    }

    /* 9. Place floor chests & loose gold piles across eligible rooms (Bank 1 $74BB). */
    {
        uint8_t slot_idx = 0u;
        for (i = 0; i < d->room_count; i++) {
            DungeonRoom *rm = &d->rooms[i];
            uint8_t packed = read_room_feature_byte(rom, rm->template_id, 4u);
            uint8_t ir, ic;
            uint8_t bonus_hit = 0u;
            uint8_t k;

            if (packed == 0xFFu) {
                continue;
            }
            unpack_feature_coord(packed, rm->flip_flags, &ir, &ic);

            /* Match Call_001_759c: scan backwards from index 9 down to 0 -> 1-based b */
            for (k = 10u; k > 0u; k--) {
                if (bonus_slots[k - 1u] == slot_idx) {
                    bonus_hit = k;
                    break;
                }
            }

            if (bonus_hit != 0u) {
                if (!(quest_type == QUEST_ORB && bonus_hit == 1u && d->quest_complete)) {
                    uint8_t item_id = BONUS_ITEM_IDS[bonus_hit];
                    place_overlay_item(d, (uint8_t)(i + 1u), ir, ic, (uint8_t)(DUNGEON_CHEST_CLOSED_BIT | item_id));
                }
            } else if ((slot_idx & 1u) != 0u) {
                uint8_t item_id = roll_weighted_item(d, quest_type, quest_level, &m->rng_state, rom);
                place_overlay_item(d, (uint8_t)(i + 1u), ir, ic, (uint8_t)(DUNGEON_CHEST_CLOSED_BIT | item_id));
            } else if (quest_type == QUEST_GOLD) {
                /* Gold Quest places exposed gold pile ($10, bit 7 clear) on even eligible slots. */
                place_overlay_item(d, (uint8_t)(i + 1u), ir, ic, ITEM_GOLD_A);
            }

            slot_idx++;
        }
    }

    /* 10. Place player in start_room & apply initial 3x3 visibility reveal (Call_000_31f4 + Bank1_75E8). */
    {
        DungeonRoom *start_rm = &d->rooms[d->start_room - 1u];
        uint8_t packed = read_room_feature_byte(rom, start_rm->template_id, 0u);
        uint8_t pr, pc;
        unpack_feature_coord(packed, start_rm->flip_flags, &pr, &pc);
        if (pr >= DUNGEON_ROOM_ROWS || pc >= DUNGEON_ROOM_COLS) {
            return fail_floor_generation(d, saved_pool, saved_quest_complete, saved_quest_progress, saved_turn_count);
        }
        d->active_room   = d->start_room;
        d->player_row    = pr;
        d->player_col    = pc;
        d->player_facing = FACING_DOWN;
        d->run_outcome   = RUN_ACTIVE;
        d->view_dirty    = VIEW_DIRTY_ALL;
        dungeon_reveal_around(start_rm, d->player_row, d->player_col);
    }

    return true;
}

bool dungeon_try_enter_floor(GameModel *m, const DungeonRomSource *rom) {
    if (m == NULL) {
        return false;
    }
    if (dungeon_generate_floor(m, rom)) {
        m->scene = SCENE_DUNGEON;
        return true;
    }
    dungeon_state_clear(&m->dungeon);
    m->ui.guild_cursor = GUILD_OPTION_QUEST;
    m->scene = SCENE_GUILD;
    return false;
}
