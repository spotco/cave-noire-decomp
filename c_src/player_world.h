/*
 * Cave Noire — Portable C99 Player & World Interaction (c_src/player_world.h)
 *
 * Pure C99 turn-based player movement, collision, cross-room transitions,
 * secret passage carving, terrain hazards, and A-button world interactions
 * with ZERO GBDK or hardware dependencies.
 *
 * Out of scope for Step 3.3: monster AI, combat, inventory item-use effects,
 * and audio.
 */

#ifndef CAVE_NOIRE_PLAYER_WORLD_H
#define CAVE_NOIRE_PLAYER_WORLD_H

#include <stdint.h>
#include <stdbool.h>
#include "game_model.h"
#include "dungeon_engine.h"

/* Refresh proximity/terrain warning flags (`?`, `!!`, crumbled floor) on the
 * current room and player position/facing (provenance: Bank 0 $3743/$3772/$3787).
 */
void world_update_warnings(DungeonState *d);

/* Initialize interaction warnings & view-dirty flags immediately after floor entry. */
void world_on_floor_entered(GameModel *m);

/* Resolve a destination cell `steps` tiles from `(start_room, start_row, start_col)`
 * in `facing` using floor-global coordinates (provenance: Bank 0 $2DB5/$2DDC).
 * Returns false if out of 8x8 floor-grid bounds or destination grid slot is empty.
 */
bool world_resolve_step_target(
    const DungeonState *d,
    uint8_t start_room,
    uint8_t start_row,
    uint8_t start_col,
    uint8_t facing,
    uint8_t steps,
    uint8_t *out_room,
    uint8_t *out_row,
    uint8_t *out_col
);

/* Carve a secret passage in `room_id` along cardinal `dir` (DIR_NORTH..DIR_WEST)
 * AND the paired opposite side in its linked neighbor room, using Konami's exact
 * Bank 1 $402D (N/S) and $4086 (E/W) neighbor-wall tile tables.
 * Returns true if at least one active secret cursor was carved.
 */
bool world_carve_secret_passage(DungeonState *d, uint8_t room_id, uint8_t dir);

/* Attempt a single turn-based directional move in `facing` (FACING_RIGHT..FACING_DOWN).
 * Always updates `d->player_facing`, handles secret-wall carving, solid blocking,
 * optional 2-tile crack jumping (`jump_crack`), cross-room transitions, dark-floor
 * 3x3 fog reveals, and terrain hazards (hole fall, lava death, crumble floor).
 */
WorldEvent world_try_move(
    GameModel *m,
    uint8_t facing,
    bool jump_crack,
    const DungeonRomSource *rom
);

/* Perform A-button interaction on the player's current cell (Bank 0 $3696):
 *   - Stairs down ($10) -> descend floor + regenerate with safe rollback
 *   - Warp tile ($20)   -> teleport to paired room's warp tile + 3x3 reveal
 *   - Exit door ($11)   -> clear dungeon run when `quest_complete != 0`
 */
WorldEvent world_try_interact_a(GameModel *m, const DungeonRomSource *rom);

/* Per-frame input handler for SCENE_DUNGEON.
 * Manages crack-jump double-tap timing, directional priority (matching Bank 0
 * $3392), A-button interactions, and post-run / Start exit back to SCENE_GUILD.
 */
WorldEvent world_step(GameModel *m, uint8_t pressed_input, const DungeonRomSource *rom);

/* Bank-safe variant allowing Bank 0 callers on GBDK to supply Bank 0 trampolines
 * for `gen_floor` and `state_clear` so Bank 11 (`player_world.o`) never issues
 * direct cross-bank calls into Bank 8 (`dungeon_engine.o`).
 */
typedef bool (*WorldGenFloorFn)(GameModel *m, const DungeonRomSource *rom);
typedef void (*WorldStateClearFn)(DungeonState *d);

WorldEvent world_step_ex(
    GameModel *m,
    uint8_t pressed_input,
    const DungeonRomSource *rom,
    WorldGenFloorFn gen_floor_fn,
    WorldStateClearFn state_clear_fn
);

/* Apply post-step terrain hazard checks on the player's current cell (exact
 * Bank 1 $6902: Lava death $19-$1B, Hole 4-HP fall & floor descent $0E/$1E,
 * Crumble floor $1F->$0F). Used after movement AND Flight ($0C) landings.
 */
WorldEvent world_apply_landing_terrain_ex(
    GameModel *m,
    bool room_changed,
    const DungeonRomSource *rom,
    WorldGenFloorFn gen_floor_fn,
    WorldStateClearFn state_clear_fn
);

/* Collapse any existing crumbled floor ($0F) tiles in the active room into
 * holes ($0E or $1E if tile above is $0E/$1E/$1D/$23, updating tile below
 * $0E->$1E / $1D->$23; exact Bank 1 $6992 + $69BC + $0CEF). If the player is
 * standing on a collapsed tile, triggers hole fall immediately.
 */
WorldEvent world_collapse_crumbled_ex(
    GameModel *m,
    const DungeonRomSource *rom,
    WorldGenFloorFn gen_floor_fn,
    WorldStateClearFn state_clear_fn
);

#endif /* CAVE_NOIRE_PLAYER_WORLD_H */
