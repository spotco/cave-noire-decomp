/*
 * Cave Noire — GBDK Hardware Cartridge SRAM Bridge (c_src/sram_io.c)
 *
 * Lives in ROM Bank 0 so it can safely enable MBC5 SRAM ($A000-$A1FF, RAM
 * bank 0) and call the portable serializer/deserializer in ROM Bank 10.
 */

#include <gb/gb.h>
#include <stdint.h>
#include "sram_io.h"
#include "items_sram.h"
#include "dungeon_view.h"

#define GB_SRAM_PTR ((uint8_t *)0xA000u)

static uint8_t *gb_sram_map_rw(void *ctx) {
    (void)ctx;
    SWITCH_RAM(0u);
    ENABLE_RAM;
    return GB_SRAM_PTR;
}

static bool gb_sram_unmap_rw(bool dirty, void *ctx) {
    (void)dirty;
    (void)ctx;
    DISABLE_RAM;
    return true;
}

void sram_io_gb_save_store_init(CnSaveStore *out_store) {
    if (out_store == NULL) {
        return;
    }
    out_store->map_rw   = gb_sram_map_rw;
    out_store->unmap_rw = gb_sram_unmap_rw;
    out_store->ctx      = NULL;
}

bool sram_tramp_is_valid(const uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t saved = CURRENT_BANK;
    bool ok;
    SWITCH_ROM(CODE_BANK_ITEMS);
    ok = sram_is_valid(buf);
    SWITCH_ROM(saved);
    return ok;
}

void sram_tramp_init_blank(uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ITEMS);
    sram_init_blank(buf);
    SWITCH_ROM(saved);
}

void sram_tramp_serialize(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ITEMS);
    sram_serialize(m, buf);
    SWITCH_ROM(saved);
}

void sram_tramp_write_profile(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ITEMS);
    sram_write_profile(m, buf);
    SWITCH_ROM(saved);
}

void sram_tramp_write_last_quest(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ITEMS);
    sram_write_last_quest(m, buf);
    SWITCH_ROM(saved);
}

void sram_tramp_write_quest_unlock(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ITEMS);
    sram_write_quest_unlock(m, buf);
    SWITCH_ROM(saved);
}

bool sram_tramp_deserialize(GameModel *m, const uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t saved = CURRENT_BANK;
    bool ok;
    SWITCH_ROM(CODE_BANK_ITEMS);
    ok = sram_deserialize(m, buf);
    SWITCH_ROM(saved);
    return ok;
}

bool sram_tramp_load_quest_progress(GameModel *m, const uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t saved = CURRENT_BANK;
    bool ok;
    SWITCH_ROM(CODE_BANK_ITEMS);
    ok = sram_load_quest_progress(m, buf);
    SWITCH_ROM(saved);
    return ok;
}

uint8_t sram_tramp_read_attempts(const uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level) {
    uint8_t saved = CURRENT_BANK;
    uint8_t val;
    SWITCH_ROM(CODE_BANK_ITEMS);
    val = sram_read_attempts(buf, quest_type, quest_level);
    SWITCH_ROM(saved);
    return val;
}

void sram_tramp_inc_attempts(uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ITEMS);
    sram_inc_attempts(buf, quest_type, quest_level);
    SWITCH_ROM(saved);
}

uint8_t sram_tramp_read_clears(const uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level) {
    uint8_t saved = CURRENT_BANK;
    uint8_t val;
    SWITCH_ROM(CODE_BANK_ITEMS);
    val = sram_read_clears(buf, quest_type, quest_level);
    SWITCH_ROM(saved);
    return val;
}

void sram_tramp_inc_clears(uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ITEMS);
    sram_inc_clears(buf, quest_type, quest_level);
    SWITCH_ROM(saved);
}
