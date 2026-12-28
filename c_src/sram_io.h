/*
 * Cave Noire — GBDK Hardware Cartridge SRAM Bridge (c_src/sram_io.h)
 *
 * Isolates MBC5 external RAM enable/disable ($0000 = $0A/$00) and $A000-$A1FF
 * access from the portable Konami SRAM serializer in `c_src/items_sram.c`.
 */

#ifndef CAVE_NOIRE_SRAM_IO_H
#define CAVE_NOIRE_SRAM_IO_H

#include <stdbool.h>
#include "game_model.h"

/* Load profile, unlocked levels & last selection from $A000 SRAM if valid;
 * otherwise initialize a blank Konami SRAM block (matching Bank 0 $0EF5).
 */
bool sram_io_load_or_init(GameModel *m);

/* Persist player profile, unlocked levels & last quest/level to $A000 SRAM. */
void sram_io_save(const GameModel *m);

/* Granular ASM-matched SRAM operations ($0EF5 / $0F20 / $0F68 / $0FA5 / $0FB7). */
void sram_io_erase_all(GameModel *m);
void sram_io_save_profile(const GameModel *m);
void sram_io_save_last_quest(const GameModel *m);
void sram_io_save_quest_unlock(const GameModel *m);
bool sram_io_reload_quest_progress(GameModel *m);

/* Increment BCD attempt counter for (quest_type, quest_level) in $A000 SRAM. */
void sram_io_record_attempt(uint8_t quest_type, uint8_t quest_level);

/* Increment BCD clear counter for (quest_type, quest_level) in $A000 SRAM. */
void sram_io_record_clear(uint8_t quest_type, uint8_t quest_level);

#endif /* CAVE_NOIRE_SRAM_IO_H */
