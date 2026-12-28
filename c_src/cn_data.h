/*
 * Cave Noire — Portable C99 Game Data Interface & ROM Adapter (c_src/cn_data.h)
 *
 * Platform-independent read-only data contract for Cave Noire's gameplay tables
 * (Bank 2: monster stats/drops/fx, combat damage tables, item pools, bonus
 * nibbles, floor/dark/spawn/layout tiers, corridor wall LUTs, Boulder LUTs;
 * Bank 3: floor layouts, room templates, connector/feature/encounter tables).
 *
 * Consumers can supply:
 *   1. A full Game Boy ROM byte buffer (`cn_data_init_rom_buffer`, >= 64 KB)
 *   2. A stripped 32 KB Bank 2 + Bank 3 table pack (`cn_data_init_banks`)
 *   3. An existing banked `DungeonRomSource` callback (`cn_data_init_rom_source`,
 *      used on GBDK-2020 with zero extra RAM copies)
 *
 * ZERO GBDK, OS, stdio, or heap-allocation dependencies.
 */

#ifndef CAVE_NOIRE_CN_DATA_H
#define CAVE_NOIRE_CN_DATA_H

#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
#include "game_model.h"
#include "dungeon_engine.h"

#ifdef __cplusplus
extern "C" {
#endif

#define CN_ROM_BANK_SIZE     0x4000UL  /* 16 KB per Game Boy ROM bank */
#define CN_MIN_ROM_BYTES     0x10000UL /* Banks 0..3 minimum (64 KB) */
#define CN_DATA_BANK_2       2u        /* Gameplay tables bank 2 ($4000-$7FFF) */
#define CN_DATA_BANK_3       3u        /* Floor/room/encounter bank 3 ($4000-$7FFF) */

/* Shared status codes for `cn_data` and `cn_core` APIs. */
typedef enum {
    CN_OK                   = 0u,
    CN_ERR_INVALID_ARG      = 1u,
    CN_ERR_NOT_INITIALIZED  = 2u,
    CN_ERR_OUT_OF_RANGE     = 3u,
    CN_ERR_INVALID_DATA     = 4u,
    CN_ERR_INVALID_SAVE     = 5u,
    CN_ERR_IO               = 6u,
    CN_ERR_FLOOR_GEN_FAILED = 7u,
    CN_ERR_EVENT_OVERFLOW   = 8u,
    CN_ERR_REENTRANT        = 9u
} CnStatus;

/* Immutable backing mode for `CnGameData`. */
typedef enum {
    CN_DATA_MODE_NONE       = 0u,
    CN_DATA_MODE_ROM_BUFFER = 1u, /* Contiguous Game Boy ROM bytes (>= 64 KB) */
    CN_DATA_MODE_BANK_PACK  = 2u, /* Separate 16 KB Bank 2 & Bank 3 slices (32 KB) */
    CN_DATA_MODE_ROM_SOURCE = 3u  /* Caller-provided banked DungeonRomSource */
} CnDataMode;

/* Read-only typed monster class descriptor decoded from Bank 2 tables. */
typedef struct {
    uint8_t class_id;      /* 2..27 */
    uint8_t anim_state;    /* Bank 2 $5EA2 +0 */
    uint8_t anim_mask;     /* Bank 2 $5EA2 +1 */
    uint8_t max_hp;        /* Binary (decoded from BCD $5EA2 +2) */
    uint8_t attack;        /* Binary (decoded from BCD $5EA2 +3) */
    uint8_t combat_table;  /* Bank 2 $615A row index (0..6) */
    uint8_t defense;       /* Binary (decoded from BCD $5EA2 +5; 99 = immune) */
    uint8_t footprint;     /* 1=1x1, 2=1x2, 3=2x1, 4=2x2 */
    uint8_t width;         /* 1 or 2 tiles */
    uint8_t height;        /* 1 or 2 tiles */
    uint8_t size_tier;     /* 2, 4, or 8 room-budget units */
    uint8_t drop_item;     /* Bank 2 $5F48 ItemId (0 = none) */
    uint8_t drop_pattern;  /* Bank 2 $5F62 drop placement pattern (0..3) */
    uint8_t death_fx;      /* Bank 2 $5F96 light effect (0=none, 1=light, 2=dark) */
} CnMonsterClassInfo;

/* Portable game data container (caller-allocated; zero heap allocations).
 * Lifetime contract:
 *   - Borrowed ROM/bank buffers must outlive `CnGameData` and any `CnGame` using it.
 *   - `CnGameData` must not be relocated by memcpy after init (`rom_source.ctx`
 *     points back to `data` in ROM_BUFFER and BANK_PACK modes).
 */
typedef struct {
    uint8_t          mode;       /* CnDataMode */
    uint8_t          valid;      /* 1 if initialized & validated */
    const uint8_t   *bank2;      /* 16 KB Bank 2 pointer (ROM_BUFFER / BANK_PACK) */
    const uint8_t   *bank3;      /* 16 KB Bank 3 pointer (ROM_BUFFER / BANK_PACK) */
    DungeonRomSource rom_source; /* Active reader exposed to core gameplay engines */
} CnGameData;

/* Initialize from a contiguous Cave Noire GB ROM image (>= 64 KB, EN or JP).
 * Uses uint32_t size so 16-bit targets (SM83) never truncate >= 64 KB checks.
 * Validates Bank 2 & Bank 3 table sentinels; returns CN_ERR_INVALID_DATA if malformed.
 */
CnStatus cn_data_init_rom_buffer(CnGameData *data, const uint8_t *rom_bytes, uint32_t rom_size);

/* Initialize from standalone 16 KB Bank 2 and 16 KB Bank 3 table slices (32 KB total).
 * Allows native / TI-84 / browser consumers to bundle gameplay tables without a full ROM.
 */
CnStatus cn_data_init_banks(
    CnGameData    *data,
    const uint8_t *bank2,
    uint32_t       bank2_size,
    const uint8_t *bank3,
    uint32_t       bank3_size
);

/* Adapt an existing banked `DungeonRomSource` (e.g. GBDK Bank 0 ROM switcher).
 * Note: `data->rom_source` points to `data` as ctx in buffer/pack modes, or directly
 * wraps `src` in ROM_SOURCE mode, so `CnGameData` must not be moved by memcpy after init.
 */
CnStatus cn_data_init_rom_source(CnGameData *data, const DungeonRomSource *src);

/* Return the underlying `DungeonRomSource` for core engine calls, or NULL if invalid.
 * Inline so banked callers (e.g. Bank 13 `cn_core.o`) never need a cross-bank call.
 */
static inline const DungeonRomSource *cn_data_rom_source(const CnGameData *data) {
    if (data == NULL || data->valid == 0u) {
        return NULL;
    }
    return &data->rom_source;
}

/* Validate Bank 2 & Bank 3 gameplay table invariants (sentinels & bounds). */
bool cn_data_validate(const CnGameData *data);

/* Low-level checked byte read (bank 2 or 3, gb_addr $4000..$7FFF). Returns 0 if out of range. */
uint8_t cn_data_read_u8(const CnGameData *data, uint8_t bank, uint16_t gb_addr);

/* Typed table queries (read-only). */
CnStatus cn_data_get_monster_class(
    const CnGameData   *data,
    uint8_t             class_id,
    CnMonsterClassInfo *out
);

CnStatus cn_data_get_combat_entry(
    const CnGameData *data,
    uint8_t           table_idx,
    uint8_t           roll,
    uint8_t          *out_mode,
    uint8_t          *out_scale
);

CnStatus cn_data_get_item_pool(
    const CnGameData *data,
    uint8_t           quest_type,
    uint8_t           quest_level,
    uint8_t           out_weights[DUNGEON_ITEM_POOL_SIZE]
);

uint8_t cn_data_max_floor(const CnGameData *data, uint8_t quest_type, uint8_t quest_level);
bool    cn_data_is_floor_dark(const CnGameData *data, uint8_t quest_type, uint8_t floor);
uint8_t cn_data_quest_target(uint8_t quest_type, uint8_t quest_level);

#ifdef __cplusplus
}
#endif

#endif /* CAVE_NOIRE_CN_DATA_H */
