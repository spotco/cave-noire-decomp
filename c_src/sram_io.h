/*
 * Cave Noire — GBDK Hardware Cartridge SRAM Bridge (c_src/sram_io.h)
 *
 * Isolates MBC5 external RAM enable/disable ($0000 = $0A/$00, RAM bank 0) and
 * Bank 10 (`items_sram.o`) trampolines from the portable core contract.
 */

#ifndef CAVE_NOIRE_SRAM_IO_H
#define CAVE_NOIRE_SRAM_IO_H

#include <stdbool.h>
#include "game_model.h"
#include "cn_core.h"

/* Populate `out_store` with GBDK's zero-copy MBC5 SRAM store (`SWITCH_RAM(0)`,
 * `ENABLE_RAM` -> $A000 / `DISABLE_RAM`). Uses output pointer (no struct return).
 */
void sram_io_gb_save_store_init(CnSaveStore *out_store);

/* Bank-0 trampolines for Bank 10 (`items_sram.o`) SRAM helpers used by `CnBackendOps`. */
bool    sram_tramp_is_valid(const uint8_t buf[SRAM_SAVE_SIZE]);
void    sram_tramp_init_blank(uint8_t buf[SRAM_SAVE_SIZE]);
void    sram_tramp_serialize(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]);
void    sram_tramp_write_profile(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]);
void    sram_tramp_write_last_quest(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]);
void    sram_tramp_write_quest_unlock(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]);
bool    sram_tramp_deserialize(GameModel *m, const uint8_t buf[SRAM_SAVE_SIZE]);
bool    sram_tramp_load_quest_progress(GameModel *m, const uint8_t buf[SRAM_SAVE_SIZE]);
uint8_t sram_tramp_read_attempts(const uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level);
void    sram_tramp_inc_attempts(uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level);
uint8_t sram_tramp_read_clears(const uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level);
void    sram_tramp_inc_clears(uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level);

#endif /* CAVE_NOIRE_SRAM_IO_H */
