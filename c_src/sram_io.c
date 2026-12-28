/*
 * Cave Noire — GBDK Hardware Cartridge SRAM Bridge (c_src/sram_io.c)
 *
 * Lives in ROM Bank 0 so it can safely enable MBC5 SRAM ($A000-$A1FF) and
 * call the portable serializer/deserializer in ROM Bank 10 (`items_sram.c`).
 */

#include <gb/gb.h>
#include <stdint.h>
#include "sram_io.h"
#include "items_sram.h"
#include "dungeon_view.h"

#define GB_SRAM_PTR ((uint8_t *)0xA000u)

bool sram_io_load_or_init(GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    bool loaded;

    ENABLE_RAM;
    SWITCH_ROM(CODE_BANK_ITEMS);
    if (!sram_is_valid(GB_SRAM_PTR)) {
        sram_init_blank(GB_SRAM_PTR);
    }
    loaded = sram_deserialize(m, GB_SRAM_PTR);
    SWITCH_ROM(saved);
    DISABLE_RAM;
    return loaded;
}

void sram_io_save(const GameModel *m) {
    uint8_t saved = CURRENT_BANK;

    ENABLE_RAM;
    SWITCH_ROM(CODE_BANK_ITEMS);
    sram_serialize(m, GB_SRAM_PTR);
    SWITCH_ROM(saved);
    DISABLE_RAM;
}

void sram_io_erase_all(GameModel *m) {
    uint8_t saved = CURRENT_BANK;

    ENABLE_RAM;
    SWITCH_ROM(CODE_BANK_ITEMS);
    sram_init_blank(GB_SRAM_PTR);
    if (m != NULL) {
        m->combat.sram_valid = 1u;
    }
    SWITCH_ROM(saved);
    DISABLE_RAM;
}

void sram_io_save_profile(const GameModel *m) {
    uint8_t saved = CURRENT_BANK;

    ENABLE_RAM;
    SWITCH_ROM(CODE_BANK_ITEMS);
    sram_write_profile(m, GB_SRAM_PTR);
    SWITCH_ROM(saved);
    DISABLE_RAM;
}

void sram_io_save_last_quest(const GameModel *m) {
    uint8_t saved = CURRENT_BANK;

    ENABLE_RAM;
    SWITCH_ROM(CODE_BANK_ITEMS);
    sram_write_last_quest(m, GB_SRAM_PTR);
    SWITCH_ROM(saved);
    DISABLE_RAM;
}

void sram_io_save_quest_unlock(const GameModel *m) {
    uint8_t saved = CURRENT_BANK;

    ENABLE_RAM;
    SWITCH_ROM(CODE_BANK_ITEMS);
    sram_write_quest_unlock(m, GB_SRAM_PTR);
    SWITCH_ROM(saved);
    DISABLE_RAM;
}

bool sram_io_reload_quest_progress(GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    bool ok;

    ENABLE_RAM;
    SWITCH_ROM(CODE_BANK_ITEMS);
    ok = sram_load_quest_progress(m, GB_SRAM_PTR);
    SWITCH_ROM(saved);
    DISABLE_RAM;
    return ok;
}

void sram_io_record_attempt(uint8_t quest_type, uint8_t quest_level) {
    uint8_t saved = CURRENT_BANK;

    ENABLE_RAM;
    SWITCH_ROM(CODE_BANK_ITEMS);
    if (sram_is_valid(GB_SRAM_PTR)) {
        sram_inc_attempts(GB_SRAM_PTR, quest_type, quest_level);
    }
    SWITCH_ROM(saved);
    DISABLE_RAM;
}

void sram_io_record_clear(uint8_t quest_type, uint8_t quest_level) {
    uint8_t saved = CURRENT_BANK;

    ENABLE_RAM;
    SWITCH_ROM(CODE_BANK_ITEMS);
    if (sram_is_valid(GB_SRAM_PTR)) {
        sram_inc_clears(GB_SRAM_PTR, quest_type, quest_level);
    }
    SWITCH_ROM(saved);
    DISABLE_RAM;
}
