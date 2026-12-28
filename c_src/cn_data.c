/*
 * Cave Noire — Portable C99 Game Data Interface & ROM Adapter (c_src/cn_data.c)
 *
 * Compiles into ROM Bank 14 (-Wf-bo14) on GBDK-2020 and natively under host
 * GCC/Clang (-std=c99 -Wall -Wextra -Werror) with ZERO GBDK/OS dependencies.
 */

#include <string.h>
#include "cn_data.h"
#include "dungeon_common.h"

static uint8_t bank_pack_read_u8(uint8_t bank, uint16_t gb_addr, void *ctx) {
    const CnGameData *d = (const CnGameData *)ctx;
    uint16_t off;
    if (d == NULL || gb_addr < 0x4000u || gb_addr >= 0x8000u) {
        return 0u;
    }
    off = (uint16_t)(gb_addr - 0x4000u);
    if (bank == CN_ROM_BANK_2 && d->bank2 != NULL) {
        return d->bank2[off];
    }
    if (bank == CN_ROM_BANK_3 && d->bank3 != NULL) {
        return d->bank3[off];
    }
    return 0u;
}

static uint8_t read_u8_raw(const DungeonRomSource *src, uint8_t bank, uint16_t addr) {
    if (src == NULL || src->read_u8 == NULL) {
        return 0u;
    }
    /* Strict banked-ROM range guard so malformed ROM pointers never read WRAM/VRAM/SRAM. */
    if ((bank != CN_ROM_BANK_2 && bank != CN_ROM_BANK_3) ||
        addr < 0x4000u || addr >= 0x8000u) {
        return 0u;
    }
    return src->read_u8(bank, addr, src->ctx);
}

static uint16_t read_u16_raw(const DungeonRomSource *src, uint8_t bank, uint16_t addr) {
    uint16_t lo;
    uint16_t hi;
    if (addr < 0x4000u || addr >= 0x7FFFu) {
        return 0u;
    }
    lo = (uint16_t)read_u8_raw(src, bank, addr);
    hi = (uint16_t)read_u8_raw(src, bank, (uint16_t)(addr + 1u));
    return (uint16_t)(lo | (hi << 8));
}

bool cn_data_validate(const CnGameData *data) {
    const DungeonRomSource *src;
    uint8_t tier, tbl, q;
    uint16_t sentinel;

    if (data == NULL || data->mode == CN_DATA_MODE_NONE || data->rom_source.read_u8 == NULL) {
        return false;
    }
    src = &data->rom_source;

    /* Bank 2 $6D4E index 0 is Konami's $AAAA unused-quest sentinel. */
    sentinel = read_u16_raw(src, CN_ROM_BANK_2, 0x6D4Eu);
    if (sentinel != 0xAAAAu) {
        return false;
    }

    /* Validate Bank 2 quest item-pool pointers ($6D4E) and dark-floor pointers ($725A). */
    for (q = QUEST_MONSTER; q <= QUEST_FAIRY; q++) {
        uint16_t q_ptr = read_u16_raw(src, CN_ROM_BANK_2, (uint16_t)(0x6D4Eu + (uint16_t)q * 2u));
        uint16_t d_ptr = read_u16_raw(src, CN_ROM_BANK_2, (uint16_t)(0x725Au + (uint16_t)q * 2u));
        if (q_ptr < 0x4000u || q_ptr > 0x7FE0u || d_ptr < 0x4000u || d_ptr > 0x7FF0u) {
            return false;
        }
    }

    /* Validate Bank 2 combat table row pointers ($615A, 7 tables x 16 bytes). */
    for (tbl = 0u; tbl < 7u; tbl++) {
        uint16_t row_ptr = read_u16_raw(src, CN_ROM_BANK_2, (uint16_t)(0x615Au + (uint16_t)tbl * 2u));
        if (row_ptr < 0x4000u || row_ptr > 0x7FF0u) {
            return false;
        }
    }

    /* Bank 3 $4014..$401D: all 10 layout tiers must have non-zero template counts. */
    for (tier = 0u; tier < 10u; tier++) {
        uint8_t cnt = read_u8_raw(src, CN_ROM_BANK_3, (uint16_t)(0x4014u + tier));
        if (cnt == 0u) {
            return false;
        }
    }

    /* Bank 2 $5EA2: sanity-check representative monster classes (2=Slime, 25=Mimic). */
    if (read_u8_raw(src, CN_ROM_BANK_2, (uint16_t)(0x5EA2u + 2u * 6u + 2u)) == 0u ||
        read_u8_raw(src, CN_ROM_BANK_2, (uint16_t)(0x5EA2u + 25u * 6u + 2u)) == 0u) {
        return false;
    }

    return true;
}

CnStatus cn_data_init_rom_buffer(CnGameData *data, const uint8_t *rom_bytes, uint32_t rom_size) {
    if (data == NULL || rom_bytes == NULL) {
        if (data != NULL) memset(data, 0, sizeof(*data));
        return CN_ERR_INVALID_ARG;
    }
    memset(data, 0, sizeof(*data));
    if (rom_size < CN_MIN_ROM_BYTES) {
        return CN_ERR_INVALID_DATA;
    }

    data->mode               = CN_DATA_MODE_ROM_BUFFER;
    data->bank2              = rom_bytes + (size_t)CN_ROM_BANK_2 * (size_t)CN_ROM_BANK_SIZE;
    data->bank3              = rom_bytes + (size_t)CN_ROM_BANK_3 * (size_t)CN_ROM_BANK_SIZE;
    data->rom_source.read_u8 = bank_pack_read_u8;
    data->rom_source.ctx     = data;

    if (!cn_data_validate(data)) {
        memset(data, 0, sizeof(*data));
        return CN_ERR_INVALID_DATA;
    }
    data->valid = 1u;
    return CN_OK;
}

CnStatus cn_data_init_banks(
    CnGameData    *data,
    const uint8_t *bank2,
    uint32_t       bank2_size,
    const uint8_t *bank3,
    uint32_t       bank3_size
) {
    if (data == NULL || bank2 == NULL || bank3 == NULL) {
        if (data != NULL) memset(data, 0, sizeof(*data));
        return CN_ERR_INVALID_ARG;
    }
    memset(data, 0, sizeof(*data));
    if (bank2_size < CN_ROM_BANK_SIZE || bank3_size < CN_ROM_BANK_SIZE) {
        return CN_ERR_INVALID_DATA;
    }

    data->mode               = CN_DATA_MODE_BANK_PACK;
    data->bank2              = bank2;
    data->bank3              = bank3;
    data->rom_source.read_u8 = bank_pack_read_u8;
    data->rom_source.ctx     = data;

    if (!cn_data_validate(data)) {
        memset(data, 0, sizeof(*data));
        return CN_ERR_INVALID_DATA;
    }
    data->valid = 1u;
    return CN_OK;
}

CnStatus cn_data_init_rom_source(CnGameData *data, const DungeonRomSource *src) {
    if (data == NULL || src == NULL || src->read_u8 == NULL) {
        if (data != NULL) memset(data, 0, sizeof(*data));
        return CN_ERR_INVALID_ARG;
    }
    memset(data, 0, sizeof(*data));

    data->mode       = CN_DATA_MODE_ROM_SOURCE;
    data->rom_source = *src;

    if (!cn_data_validate(data)) {
        memset(data, 0, sizeof(*data));
        return CN_ERR_INVALID_DATA;
    }
    data->valid = 1u;
    return CN_OK;
}

uint8_t cn_data_read_u8(const CnGameData *data, uint8_t bank, uint16_t gb_addr) {
    if (data == NULL || data->valid == 0u) {
        return 0u;
    }
    if ((bank != CN_ROM_BANK_2 && bank != CN_ROM_BANK_3) ||
        gb_addr < 0x4000u || gb_addr >= 0x8000u) {
        return 0u;
    }
    return read_u8_raw(&data->rom_source, bank, gb_addr);
}

CnStatus cn_data_get_monster_class(
    const CnGameData   *data,
    uint8_t             class_id,
    CnMonsterClassInfo *out
) {
    const DungeonRomSource *src;
    uint16_t rec_addr;
    uint8_t fp;

    if (out == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    if (data == NULL || data->valid == 0u) {
        return CN_ERR_NOT_INITIALIZED;
    }
    if (class_id < 2u || class_id >= 28u) {
        return CN_ERR_OUT_OF_RANGE;
    }

    src      = &data->rom_source;
    rec_addr = (uint16_t)(0x5EA2u + (uint16_t)class_id * 6u);
    fp       = cn_monster_footprint(class_id);

    out->class_id     = class_id;
    out->anim_state   = read_u8_raw(src, CN_ROM_BANK_2, (uint16_t)(rec_addr + 0u));
    out->anim_mask    = read_u8_raw(src, CN_ROM_BANK_2, (uint16_t)(rec_addr + 1u));
    out->max_hp       = cn_bcd_to_bin(read_u8_raw(src, CN_ROM_BANK_2, (uint16_t)(rec_addr + 2u)));
    out->attack       = cn_bcd_to_bin(read_u8_raw(src, CN_ROM_BANK_2, (uint16_t)(rec_addr + 3u)));
    out->combat_table = read_u8_raw(src, CN_ROM_BANK_2, (uint16_t)(rec_addr + 4u));
    out->defense      = cn_bcd_to_bin(read_u8_raw(src, CN_ROM_BANK_2, (uint16_t)(rec_addr + 5u)));
    out->footprint    = fp;
    out->width        = (fp == 2u || fp == 4u) ? 2u : 1u;
    out->height       = (fp == 3u || fp == 4u) ? 2u : 1u;
    out->size_tier    = cn_monster_size_tier(class_id);
    out->drop_item    = read_u8_raw(src, CN_ROM_BANK_2, (uint16_t)(0x5F48u + class_id));
    out->drop_pattern = read_u8_raw(src, CN_ROM_BANK_2, (uint16_t)(0x5F62u + class_id));
    out->death_fx     = read_u8_raw(src, CN_ROM_BANK_2, (uint16_t)(0x5F96u + class_id));
    return CN_OK;
}

CnStatus cn_data_get_combat_entry(
    const CnGameData *data,
    uint8_t           table_idx,
    uint8_t           roll,
    uint8_t          *out_mode,
    uint8_t          *out_scale
) {
    uint16_t row_ptr;
    uint8_t entry;

    if (out_mode == NULL || out_scale == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    *out_mode  = 0u;
    *out_scale = 0u;
    if (data == NULL || data->valid == 0u) {
        return CN_ERR_NOT_INITIALIZED;
    }
    if (table_idx >= 7u || roll >= 16u) {
        return CN_ERR_OUT_OF_RANGE;
    }
    row_ptr    = read_u16_raw(&data->rom_source, CN_ROM_BANK_2, (uint16_t)(0x615Au + (uint16_t)table_idx * 2u));
    entry      = read_u8_raw(&data->rom_source, CN_ROM_BANK_2, (uint16_t)(row_ptr + roll));
    *out_mode  = (uint8_t)((entry >> 5) & 7u);
    *out_scale = (uint8_t)(entry & 0x1Fu);
    return CN_OK;
}

CnStatus cn_data_get_item_pool(
    const CnGameData *data,
    uint8_t           quest_type,
    uint8_t           quest_level,
    uint8_t           out_weights[DUNGEON_ITEM_POOL_SIZE]
) {
    uint16_t q_ptr, l_ptr;
    uint8_t i;

    if (out_weights == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    memset(out_weights, 0, DUNGEON_ITEM_POOL_SIZE);
    if (data == NULL || data->valid == 0u) {
        return CN_ERR_NOT_INITIALIZED;
    }
    if (quest_type < QUEST_MONSTER || quest_type > QUEST_FAIRY ||
        quest_level < 1u || quest_level > MODEL_MAX_LEVEL) {
        return CN_ERR_OUT_OF_RANGE;
    }

    q_ptr = read_u16_raw(&data->rom_source, CN_ROM_BANK_2, (uint16_t)(0x6D4Eu + (uint16_t)quest_type * 2u));
    l_ptr = read_u16_raw(&data->rom_source, CN_ROM_BANK_2, (uint16_t)(q_ptr + (uint16_t)(quest_level - 1u) * 2u));
    for (i = 0u; i < DUNGEON_ITEM_POOL_SIZE; i++) {
        out_weights[i] = read_u8_raw(&data->rom_source, CN_ROM_BANK_2, (uint16_t)(l_ptr + i));
    }
    return CN_OK;
}

uint8_t cn_data_max_floor(const CnGameData *data, uint8_t quest_type, uint8_t quest_level) {
    uint16_t addr;
    if (data == NULL || data->valid == 0u ||
        quest_type < QUEST_MONSTER || quest_type > QUEST_FAIRY ||
        quest_level < 1u || quest_level > MODEL_MAX_LEVEL) {
        return 0u;
    }
    addr = (uint16_t)(0x7216u + (uint16_t)quest_type * 10u + (uint16_t)(quest_level - 1u));
    return cn_bcd_to_bin(read_u8_raw(&data->rom_source, CN_ROM_BANK_2, addr));
}

bool cn_data_is_floor_dark(const CnGameData *data, uint8_t quest_type, uint8_t floor) {
    uint16_t ptr;
    uint8_t byte_val, bit_n, i;
    if (data == NULL || data->valid == 0u ||
        quest_type < QUEST_MONSTER || quest_type > QUEST_FAIRY || floor == 0u) {
        return false;
    }
    ptr      = read_u16_raw(&data->rom_source, CN_ROM_BANK_2, (uint16_t)(0x725Au + (uint16_t)quest_type * 2u));
    byte_val = read_u8_raw(&data->rom_source, CN_ROM_BANK_2, (uint16_t)(ptr + (floor >> 3)));
    bit_n    = (uint8_t)(floor & 7u);
    if (bit_n == 0u) {
        bit_n = 8u;
    }
    for (i = 0u; i < bit_n; i++) {
        uint8_t msb = (uint8_t)((byte_val >> 7) & 1u);
        byte_val = (uint8_t)((byte_val << 1) | msb);
    }
    return ((byte_val & 0x80u) != 0u);
}

uint8_t cn_data_quest_target(uint8_t quest_type, uint8_t quest_level) {
    return cn_quest_target_for(quest_type, quest_level);
}
