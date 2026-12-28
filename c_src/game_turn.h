/*
 * Cave Noire — Portable C99 Full-Turn Dungeon Coordinator (c_src/game_turn.h)
 *
 * Pure C99 turn orchestrator connecting Bank 8 (dungeon_engine), Bank 9
 * (combat_monsters), Bank 10 (items_sram), and Bank 11 (player_world) via
 * caller-supplied `GameTurnOps` hooks (direct calls on desktop GCC; bank-
 * switching trampolines from Bank 0 on GBDK-2020).
 *
 * ZERO GBDK / hardware dependencies.
 */

#ifndef CAVE_NOIRE_GAME_TURN_H
#define CAVE_NOIRE_GAME_TURN_H

#include <stdint.h>
#include <stdbool.h>
#include "game_model.h"
#include "dungeon_engine.h"
#include "player_world.h"
#include "combat_monsters.h"
#include "items_sram.h"

typedef struct {
    const DungeonRomSource *rom;
    bool             (*gen_floor)(GameModel *m, const DungeonRomSource *rom);
    void             (*spawn_monsters)(GameModel *m, const DungeonRomSource *rom);
    void             (*on_floor_entered)(GameModel *m);
    uint8_t          (*find_monster_at)(const GameModel *m, uint8_t room_id, uint8_t r, uint8_t c);
    WorldEvent       (*player_attack_slot)(GameModel *m, uint8_t slot, const DungeonRomSource *rom);
    bool             (*damage_monster_slot)(GameModel *m, uint8_t slot, uint8_t dmg, bool allow_fx, const DungeonRomSource *rom);
    bool             (*check_quest_complete)(GameModel *m, const DungeonRomSource *rom);
    bool             (*run_monster_turn)(GameModel *m, const DungeonRomSource *rom);
    uint8_t          (*change_monsters_room)(GameModel *m, const DungeonRomSource *rom);
    uint8_t          (*clear_monsters_room)(GameModel *m, const DungeonRomSource *rom);
    void             (*recalc_equipment)(GameModel *m);
    void             (*compact_inventory)(GameModel *m);
    WorldEvent       (*open_chest)(GameModel *m, uint8_t overlay_slot);
    WorldEvent       (*pickup_at_player)(GameModel *m);
    WorldEvent       (*begin_pickup)(GameModel *m);
    bool             (*confirm_pickup)(GameModel *m);
    WorldEvent       (*drop_slot)(GameModel *m, uint8_t slot);
    void       (*use_slot)(GameModel *m, uint8_t slot, const DungeonRomSource *rom, ItemEffectResult *out);
    void       (*step_aim)(GameModel *m, uint8_t pressed, const DungeonRomSource *rom, ItemEffectResult *out);
    void       (*step_adj)(GameModel *m, uint8_t pressed, ItemEffectResult *out);
    void             (*tick_status)(GameModel *m);
    WorldEvent       (*world_step)(GameModel *m, uint8_t pressed, const DungeonRomSource *rom);
    WorldEvent       (*apply_landing_terrain)(GameModel *m, bool room_changed, const DungeonRomSource *rom);
    WorldEvent       (*collapse_crumbled)(GameModel *m, const DungeonRomSource *rom);
} GameTurnOps;

/* Enter a new dungeon floor safely (generate floor + spawn monsters + init warnings).
 * Falls back cleanly to SCENE_GUILD if floor generation fails.
 */
bool game_turn_enter_floor(GameModel *m, const GameTurnOps *ops);

/* Process one frame of dungeon input across all substates (explore, adjacent
 * target select, item menu, aim cursor, adjacent item confirm), executing
 * post-turn poison/buff ticks, monster AI/attacks, and quest completion checks.
 */
WorldEvent game_turn_step(GameModel *m, uint8_t pressed_input, const GameTurnOps *ops);

#endif /* CAVE_NOIRE_GAME_TURN_H */
