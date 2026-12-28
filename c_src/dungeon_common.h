/*
 * Cave Noire — Shared Portable C99 Inline Primitives (c_src/dungeon_common.h)
 *
 * Small static-inline helpers shared across banked portable C99 modules
 * (Bank 8 dungeon_engine, Bank 9 combat_monsters, Bank 10 items_sram,
 * Bank 11 player_world, Bank 0 menu_logic) so no banked module ever needs
 * cross-bank direct calls on SM83 / GBDK-2020.
 *
 * ZERO GBDK / hardware dependencies.
 */

#ifndef CAVE_NOIRE_DUNGEON_COMMON_H
#define CAVE_NOIRE_DUNGEON_COMMON_H

#include <stdint.h>
#include <stdbool.h>
#include "game_model.h"
#include "dungeon_engine.h"
#include "det_rng.h"

#define CN_ROM_BANK_2 2u
#define CN_ROM_BANK_3 3u

static inline uint8_t cn_bcd_to_bin(uint8_t bcd) {
    return (uint8_t)(((bcd >> 4) * 10u) + (bcd & 0x0Fu));
}

static inline uint8_t cn_bin_to_bcd(uint8_t bin) {
    if (bin > 99u) {
        bin = 99u;
    }
    return (uint8_t)(((bin / 10u) << 4) | (bin % 10u));
}

static inline uint8_t cn_clamp_99(uint16_t val) {
    return (val > 99u) ? 99u : (uint8_t)val;
}

static inline uint8_t cn_rom_u8(const DungeonRomSource *rom, uint8_t bank, uint16_t addr) {
    if (rom == NULL || rom->read_u8 == NULL) {
        return 0u;
    }
    return rom->read_u8(bank, addr, rom->ctx);
}

static inline uint16_t cn_rom_u16(const DungeonRomSource *rom, uint8_t bank, uint16_t addr) {
    uint16_t lo = (uint16_t)cn_rom_u8(rom, bank, addr);
    uint16_t hi = (uint16_t)cn_rom_u8(rom, bank, (uint16_t)(addr + 1u));
    return (uint16_t)(lo | (hi << 8));
}

/* Exact port of Call_000_0456_CalculateRecordAddress ($0456-$04A9).
 * Computes state = (state * 23 + 0x0929) % 0x11D7 with exact 17-bit carry.
 * Under `-DCN_DETERMINISTIC_RNG=1`, routes through Bank 0 `cn_det_rng_next()`
 * so every RNG call site, bound, pre/post state, and result is recorded.
 */
static inline uint8_t cn_rng_next_site(uint16_t *rng_state, uint8_t bound, uint8_t site_id) {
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

static inline uint8_t cn_rng_next(uint16_t *rng_state, uint8_t bound) {
    return cn_rng_next_site(rng_state, bound, CN_RNG_SITE_UNKNOWN);
}

/* Exact Bank 1 $7931 footprint code by monster class_id (0..27):
 *   1 = 1x1, 2 = 1x2 (r, c..c+1), 3 = 2x1 (r..r+1, c), 4 = 2x2 (r..r+1, c..c+1).
 */
static inline uint8_t cn_monster_footprint(uint8_t class_id) {
    static const uint8_t FP[28] = {
        0u, 1u, 1u, 1u, 1u, 1u, 1u, 1u,
        1u, 2u, 1u, 3u, 4u, 3u, 4u, 4u,
        4u, 4u, 2u, 1u, 1u, 1u, 1u, 1u,
        1u, 1u, 2u, 4u
    };
    return (class_id < 28u) ? FP[class_id] : 1u;
}

/* Exact Bank 1 $7915 size/weight tier by monster class_id (0..27). */
static inline uint8_t cn_monster_size_tier(uint8_t class_id) {
    static const uint8_t SZ[28] = {
        0u, 0u, 2u, 2u, 2u, 2u, 2u, 2u,
        2u, 4u, 2u, 4u, 8u, 4u, 8u, 8u,
        8u, 8u, 4u, 2u, 2u, 2u, 2u, 2u,
        2u, 2u, 4u, 8u
    };
    return (class_id < 28u) ? SZ[class_id] : 2u;
}

/* True if active monster `ms` occupies cell (room_id, row, col). */
static inline bool cn_monster_occupies(
    const MonsterSlot *ms,
    uint8_t room_id,
    uint8_t row,
    uint8_t col
) {
    uint8_t fp;
    if (ms->class_id == 0u || ms->room_id != room_id) {
        return false;
    }
    fp = cn_monster_footprint(ms->class_id);
    if (row == ms->row && col == ms->col) {
        return true;
    }
    if (fp == 2u) {
        return (row == ms->row && col == (uint8_t)(ms->col + 1u));
    }
    if (fp == 3u) {
        return (row == (uint8_t)(ms->row + 1u) && col == ms->col);
    }
    if (fp == 4u) {
        return (row >= ms->row && row <= (uint8_t)(ms->row + 1u) &&
                col >= ms->col && col <= (uint8_t)(ms->col + 1u));
    }
    return false;
}

/* Exact Bank 0 $2D8B terrain class lookup with $D500 overlay resolution. */
static inline uint8_t cn_tile_class(uint8_t raw_tile, const DungeonState *d) {
    static const uint8_t TC[42] = {
        0x80u, 0x80u, 0x80u, 0x80u, 0x80u, 0x80u, 0x80u, 0x80u,
        0x80u, 0x00u, 0x80u, 0x80u, 0x80u, 0x80u, 0x05u, 0x04u,
        0x07u, 0x08u, 0x80u, 0x01u, 0x80u, 0x00u, 0x00u, 0x00u,
        0x80u, 0x02u, 0x02u, 0x02u, 0x80u, 0x0Du, 0x05u, 0x03u,
        0x0Bu, 0x00u, 0x0Cu, 0x0Du, 0x00u, 0x00u, 0x00u, 0x00u,
        0x00u, 0x00u
    };
    if ((raw_tile & DUNGEON_OVERLAY_FLAG) != 0u) {
        uint8_t idx = (uint8_t)(raw_tile & 0x7Fu);
        if (d != NULL && idx < DUNGEON_MAX_OVERLAYS) {
            return ((d->overlay_item[idx] & DUNGEON_CHEST_CLOSED_BIT) != 0u) ? 0x89u : 0x0Au;
        }
        return 0x0Au;
    }
    return (raw_tile < 42u) ? TC[raw_tile] : 0x00u;
}

/* Exact Bank 1 $510A / $510E sword & shield equipment bonus lookup. */
static inline uint8_t cn_sword_bonus_for(uint8_t item_id) {
    static const uint8_t BONUS[4] = { 1u, 2u, 3u, 5u };
    if (item_id >= ITEM_SWORD_1 && item_id <= ITEM_SWORD_4) {
        return BONUS[item_id - ITEM_SWORD_1];
    }
    return 0u;
}

static inline uint8_t cn_shield_bonus_for(uint8_t item_id) {
    static const uint8_t BONUS[4] = { 1u, 2u, 3u, 5u };
    if (item_id >= ITEM_SHIELD_1 && item_id <= ITEM_SHIELD_4) {
        return BONUS[item_id - ITEM_SHIELD_1];
    }
    return 0u;
}

/* Exact per-level quest targets from Bank 2 $6E10-$6E37 (decimal values).
 * Single source of truth shared by menu_logic.c, cn_data.c, and cn_core.c.
 */
static inline uint8_t cn_quest_target_for(uint8_t quest_type, uint8_t level) {
    static const uint8_t TBL[MODEL_QUEST_COUNT][MODEL_MAX_LEVEL] = {
        /* QUEST_MONSTER (1) */ {  3u,  4u,  5u,  7u, 10u, 12u, 15u, 18u, 20u, 25u },
        /* QUEST_GOLD    (2) */ {  2u,  4u,  6u,  9u, 15u, 25u, 38u, 55u, 79u, 99u },
        /* QUEST_ORB     (3) */ {  1u,  2u,  3u,  4u,  5u,  6u,  6u,  6u,  7u,  8u },
        /* QUEST_FAIRY   (4) */ {  1u,  2u,  3u,  4u,  5u,  6u,  7u,  8u,  9u,  9u }
    };
    if (quest_type < QUEST_MONSTER || quest_type > QUEST_FAIRY) {
        return 0u;
    }
    if (level < 1u) {
        level = 1u;
    } else if (level > MODEL_MAX_LEVEL) {
        level = MODEL_MAX_LEVEL;
    }
    return TBL[quest_type - 1u][level - 1u];
}

/* Exact BaseStatsByLevel from Bank 0 $31CC. Single source of truth (out-param
 * avoids SDCC SM83 inline struct-by-value codegen crash).
 */
static inline void cn_base_stats_for_level(uint8_t level, PlayerStats *out) {
    if (out == NULL) return;
    if (level >= 10u) {
        out->hp = 13u; out->max_hp = 13u; out->attack = 5u; out->defense = 6u; out->lucky = 7u;
    } else if (level >= 7u) {
        out->hp = 12u; out->max_hp = 12u; out->attack = 4u; out->defense = 4u; out->lucky = 6u;
    } else if (level >= 4u) {
        out->hp = 11u; out->max_hp = 11u; out->attack = 4u; out->defense = 4u; out->lucky = 5u;
    } else {
        out->hp = 10u; out->max_hp = 10u; out->attack = 4u; out->defense = 4u; out->lucky = 4u;
    }
}

/* Effective player ATK / DEF (provenance: Bank 1 $5CF3 / $5D0E). */
static inline uint8_t cn_effective_attack(const GameModel *m) {
    return cn_clamp_99(
        (uint16_t)m->stats.attack +
        (uint16_t)m->combat.sword_bonus +
        (uint16_t)m->combat.temp_atk_bonus
    );
}

static inline uint8_t cn_effective_defense(const GameModel *m) {
    return cn_clamp_99(
        (uint16_t)m->stats.defense +
        (uint16_t)m->combat.shield_bonus +
        (uint16_t)m->combat.temp_def_bonus
    );
}

/* Reveal 3x3 cells around (center_row, center_col) on dark floors (Bank 1 $75E8). */
static inline void cn_reveal_around(DungeonRoom *room, uint8_t center_row, uint8_t center_col) {
    int16_t dr, dc;
    if (room == NULL) return;
    for (dr = -1; dr <= 1; dr++) {
        for (dc = -1; dc <= 1; dc++) {
            int16_t nr = (int16_t)center_row + dr;
            int16_t nc = (int16_t)center_col + dc;
            if (nr >= 0 && nr < (int16_t)DUNGEON_ROOM_ROWS &&
                nc >= 0 && nc < (int16_t)DUNGEON_ROOM_COLS) {
                room->dark_rows[(uint8_t)nr] &= (uint16_t)(~(1u << (uint8_t)nc));
            }
        }
    }
}

#endif /* CAVE_NOIRE_DUNGEON_COMMON_H */
