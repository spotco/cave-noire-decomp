/*
 * Cave Noire — GBDK Hardware View Layer for Dungeons (c_src/dungeon_view.h)
 *
 * Isolates all Game Boy VRAM / OAM / bank-switching operations from the
 * portable C99 dungeon engine (`c_src/dungeon_engine.c`).
 */

#ifndef CAVE_NOIRE_DUNGEON_VIEW_H
#define CAVE_NOIRE_DUNGEON_VIEW_H

#include "game_model.h"
#include "dungeon_engine.h"
#include "player_world.h"

/* ROM bank holding compiled dungeon_engine.o and player_world.o (via -Wf-bo8 in
 * Makefile; keeps both modules 100% pure C99 with zero GBDK pragmas/keywords).
 */
#define CODE_BANK_DUNGEON 8u

/* Generate a floor by switching into CODE_BANK_DUNGEON, calling the portable
 * C99 dungeon_generate_floor(), and restoring CURRENT_BANK cleanly.
 */
bool dungeon_view_generate_floor(GameModel *m);

/* Safe scene transition wrapper calling dungeon_try_enter_floor() in Bank 8.
 * Enters SCENE_DUNGEON only on success; falls back to SCENE_GUILD on failure.
 */
bool dungeon_view_try_enter_floor(GameModel *m);

/* Bank-switching trampoline calling world_step() in Bank 8. */
WorldEvent dungeon_view_step_world(GameModel *m, uint8_t pressed_input);

/* Return the GBDK banked-ROM reader feeding asset_bank2_data / asset_bank3_data
 * into the platform-independent dungeon engine.
 */
const DungeonRomSource *dungeon_view_gb_rom_source(void);

/* Load authentic dungeon VRAM tilesets, draw the active room (with fog-of-war),
 * draw the bottom HUD bar, and position the player & warning OAM sprites.
 */
void dungeon_view_enter(const GameModel *m);

/* Synchronize BG/HUD/OAM with `m->dungeon.view_dirty` and clear dirty bits. */
void dungeon_view_sync(GameModel *m);

/* Refresh dungeon OAM sprites (player facing, warnings, floor HUD digits). */
void dungeon_view_update_sprites(const GameModel *m);

#endif /* CAVE_NOIRE_DUNGEON_VIEW_H */
