/*
 * Cave Noire — GBDK Hardware View Layer for Dungeons (c_src/dungeon_view.h)
 *
 * Isolates all Game Boy VRAM / OAM / bank-switching operations from the
 * portable C99 dungeon, combat/monster, item/SRAM, and player/world modules.
 */

#ifndef CAVE_NOIRE_DUNGEON_VIEW_H
#define CAVE_NOIRE_DUNGEON_VIEW_H

#include "game_model.h"
#include "dungeon_engine.h"
#include "player_world.h"
#include "combat_monsters.h"
#include "items_sram.h"
#include "game_turn.h"

/* Dedicated ROM banks for pure C99 portable modules (compiled via -Wf-boN in
 * Makefile; zero GBDK pragmas or hardware dependencies inside those modules):
 *   Bank 8  : dungeon_engine.o
 *   Bank 9  : combat_monsters.o
 *   Bank 10 : items_sram.o
 *   Bank 11 : player_world.o
 *   Bank 12 : menu_logic.o + game_turn.o
 */
#define CODE_BANK_DUNGEON 8u
#define CODE_BANK_COMBAT  9u
#define CODE_BANK_ITEMS   10u
#define CODE_BANK_WORLD   11u
#define CODE_BANK_FLOW    12u

/* Generate a floor by switching into CODE_BANK_DUNGEON, calling the portable
 * C99 dungeon_generate_floor(), and restoring CURRENT_BANK cleanly.
 */
bool dungeon_view_generate_floor(GameModel *m);

/* Safe scene transition wrapper calling game_turn_enter_floor() across Banks
 * 8/9/10/11. Enters SCENE_DUNGEON only on success; falls back to SCENE_GUILD.
 */
bool dungeon_view_try_enter_floor(GameModel *m);

/* Bank-switching turn orchestrator calling game_turn_step() across Banks 8-11. */
WorldEvent dungeon_view_step_world(GameModel *m, uint8_t pressed_input);

/* Return the GBDK banked-ROM reader feeding asset_bank2_data / asset_bank3_data
 * into the platform-independent dungeon/combat/item engines.
 */
const DungeonRomSource *dungeon_view_gb_rom_source(void);

/* Load authentic dungeon VRAM tilesets, draw the active room (with fog-of-war),
 * draw the bottom HUD bar, and position player/monster/cursor OAM sprites.
 */
void dungeon_view_enter(const GameModel *m);

/* Synchronize BG/HUD/OAM with `m->dungeon.view_dirty` and clear dirty bits. */
void dungeon_view_sync(GameModel *m);

/* Refresh dungeon OAM sprites (player facing, warnings, floor HUD, monsters, cursors). */
void dungeon_view_update_sprites(const GameModel *m);

#endif /* CAVE_NOIRE_DUNGEON_VIEW_H */
