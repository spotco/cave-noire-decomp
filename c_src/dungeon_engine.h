/*
 * Cave Noire — Portable C99 Procedural Dungeon Engine (c_src/dungeon_engine.h)
 *
 * Pure C99 implementation with ZERO GBDK or hardware dependencies.
 * Reads Cave Noire's Bank 2 & Bank 3 dungeon data tables through a minimal
 * caller-provided ROM reader callback (`DungeonRomSource`), allowing the exact
 * same compiled engine to run on Game Boy (GBDK-2020) and desktop (GCC/Clang).
 */

#ifndef CAVE_NOIRE_DUNGEON_ENGINE_H
#define CAVE_NOIRE_DUNGEON_ENGINE_H

#include <stdint.h>
#include <stdbool.h>
#include "game_model.h"

/* Portable banked-ROM reader (gb_addr is $4000..$7FFF for banks 2/3). */
typedef uint8_t (*DungeonRomReadFn)(uint8_t bank, uint16_t gb_addr, void *ctx);

typedef struct {
    DungeonRomReadFn read_u8;
    void            *ctx;
} DungeonRomSource;

/* Exact port of Konami's 16-bit LCG RNG (Bank 0 $0456-$04A9).
 * Advances `*rng_state` and returns `(state & 0xFF) % bound` (bound==0 -> 255).
 */
uint8_t dungeon_rng_next(uint16_t *rng_state, uint8_t bound);

/* Reset all DungeonState fields to clean zero/sentinel defaults. */
void dungeon_state_clear(DungeonState *d);

/* Table queries (pure, read-only against Bank 2). */
uint8_t dungeon_max_floor_for(uint8_t quest_type, uint8_t quest_level, const DungeonRomSource *rom);
bool    dungeon_is_floor_dark(uint8_t quest_type, uint8_t floor, const DungeonRomSource *rom);

/* Tile classification & walkability (Bank 0 $2D8B + $D500 overlay resolution). */
uint8_t dungeon_tile_class(uint8_t raw_tile, const DungeonState *d);
bool    dungeon_tile_is_solid(uint8_t raw_tile, const DungeonState *d);
bool    dungeon_tile_is_walkable(uint8_t raw_tile, const DungeonState *d);

/* Visibility / fog-of-war helpers (Bank 1 $75E8 / $7676). */
bool dungeon_tile_is_dark(const DungeonRoom *room, uint8_t row, uint8_t col);
void dungeon_reveal_cell(DungeonRoom *room, uint8_t row, uint8_t col);
void dungeon_reveal_around(DungeonRoom *room, uint8_t center_row, uint8_t center_col);
void dungeon_reveal_room(DungeonRoom *room);

/* Lookup item-use / ground icon group nibble (Bank 0 $2D6B). */
uint8_t dungeon_item_icon_group(uint8_t item_id);

/* Generate a complete procedural floor into `m->dungeon` using `m->quest`,
 * `m->current_floor`, and `m->rng_state`, then place player at start spawn
 * and apply initial 3x3 visibility reveal. On error, resets `m->dungeon`
 * cleanly (`active_room = 0`, `room_count = 0`) and returns false.
 */
bool dungeon_generate_floor(GameModel *m, const DungeonRomSource *rom);

/* Safe scene transition wrapper: calls `dungeon_generate_floor()` and enters
 * `SCENE_DUNGEON` only on success. On failure, resets dungeon state and falls
 * back to `SCENE_GUILD` so the game never enters an invalid dungeon state.
 */
bool dungeon_try_enter_floor(GameModel *m, const DungeonRomSource *rom);

#endif /* CAVE_NOIRE_DUNGEON_ENGINE_H */
