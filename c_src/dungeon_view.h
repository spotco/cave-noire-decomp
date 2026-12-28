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
#include "cn_core.h"

/* Dedicated ROM banks for pure C99 portable modules (compiled via -Wf-boN in
 * Makefile; zero GBDK pragmas or hardware dependencies inside those modules):
 *   Bank 8  : dungeon_engine.o
 *   Bank 9  : combat_monsters.o
 *   Bank 10 : items_sram.o
 *   Bank 11 : player_world.o
 *   Bank 12 : menu_logic.o + game_turn.o
 *   Bank 13 : cn_core.o
 *   Bank 14 : cn_data.o
 */
#define CODE_BANK_DUNGEON  8u
#define CODE_BANK_COMBAT   9u
#define CODE_BANK_ITEMS    10u
#define CODE_BANK_WORLD    11u
#define CODE_BANK_FLOW     12u
#define CODE_BANK_CONTRACT 13u
#define CODE_BANK_DATA     14u

/* Bank-0 wrappers into Bank 13/14 (`cn_core.o` + `cn_data.o`) for GBDK `main.c`.
 * Uses output pointers (`CnStepResult *`) to avoid struct-by-value bank returns.
 */
CnStatus gb_core_init(CnGame *g, CnGameData *data, GameModel *model_storage, CnEventBuffer *events);
CnStatus gb_core_step(CnGame *g, uint8_t pressed_input, CnEventBuffer *events, CnStepResult *out_res);
void     gb_core_event_buffer_init(CnEventBuffer *buf, CnEvent *storage, uint8_t capacity);
void     gb_core_event_buffer_clear(CnEventBuffer *buf);
void     gb_core_clear_view_dirty(CnGame *g, uint8_t dirty_mask);

/* Bank-0 wrappers into Bank 14 (`menu_view.o`) for GBDK `main.c`. */
void     gb_menu_view_enter_scene(const GameModel *m);
void     gb_menu_view_update_sprites(const GameModel *m);
void     gb_menu_view_show_guild_stats(uint8_t page);

/* Generate a floor by switching into CODE_BANK_DUNGEON, calling the portable
 * C99 dungeon_generate_floor(), and restoring CURRENT_BANK cleanly.
 */
bool dungeon_view_generate_floor(GameModel *m);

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
