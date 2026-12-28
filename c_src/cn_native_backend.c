/*
 * Cave Noire — Direct Native C99 Backend Binding (c_src/cn_native_backend.c)
 *
 * Connects the portable core contract (`cn_core.c`) directly to Cave Noire's
 * C99 gameplay modules on flat-address-space targets (desktop GCC/Clang,
 * TI-84 CE, browser/WASM) with zero Game Boy bank-switching overhead.
 *
 * Not linked into the GBDK-2020 Game Boy ROM (which provides Bank 0
 * trampolines via `dungeon_view.c` instead).
 */

#include <stddef.h>
#include "cn_core.h"
#include "menu_logic.h"
#include "dungeon_engine.h"
#include "player_world.h"
#include "combat_monsters.h"
#include "items_sram.h"
#include "game_turn.h"

static WorldEvent native_apply_landing(GameModel *m, bool room_changed, const DungeonRomSource *rom) {
    return world_apply_landing_terrain_ex(m, room_changed, rom, NULL, NULL);
}

static WorldEvent native_collapse_crumbled(GameModel *m, const DungeonRomSource *rom) {
    return world_collapse_crumbled_ex(m, rom, NULL, NULL);
}

static GameTurnOps make_direct_turn_ops(const DungeonRomSource *rom) {
    GameTurnOps ops;
    ops.rom                   = rom;
    ops.gen_floor             = dungeon_generate_floor;
    ops.spawn_monsters        = monsters_spawn_floor;
    ops.on_floor_entered      = world_on_floor_entered;
    ops.find_monster_at       = monsters_find_at;
    ops.player_attack_slot    = combat_player_attack_slot;
    ops.damage_monster_slot   = combat_damage_monster_slot;
    ops.check_quest_complete  = combat_check_quest_complete;
    ops.run_monster_turn      = monsters_run_turn;
    ops.change_monsters_room  = monsters_change_in_active_room;
    ops.clear_monsters_room   = monsters_clear_active_room;
    ops.recalc_equipment      = inv_recalc_equipment;
    ops.compact_inventory     = inv_compact;
    ops.open_chest            = item_open_chest;
    ops.pickup_at_player      = item_pickup_at_player;
    ops.begin_pickup          = item_begin_pickup_at_player;
    ops.confirm_pickup        = item_confirm_pickup;
    ops.drop_slot             = item_drop_slot;
    ops.use_slot              = item_use_slot;
    ops.step_aim              = item_step_aim_cursor;
    ops.step_adj              = item_step_adj_item;
    ops.tick_status           = status_tick_turn;
    ops.world_step            = world_step;
    ops.apply_landing_terrain = native_apply_landing;
    ops.collapse_crumbled     = native_collapse_crumbled;
    return ops;
}

static bool direct_turn_enter_floor(GameModel *m, const DungeonRomSource *rom) {
    GameTurnOps ops = make_direct_turn_ops(rom);
    return game_turn_enter_floor(m, &ops);
}

static WorldEvent direct_turn_step(GameModel *m, uint8_t pressed, const DungeonRomSource *rom) {
    GameTurnOps ops = make_direct_turn_ops(rom);
    return game_turn_step(m, pressed, &ops);
}

static const CnBackendOps NATIVE_BACKEND_OPS = {
    game_model_init,
    menu_step,
    direct_turn_enter_floor,
    direct_turn_step,
    sram_is_valid,
    sram_init_blank,
    sram_serialize,
    sram_write_profile,
    sram_write_last_quest,
    sram_write_quest_unlock,
    sram_deserialize,
    sram_load_quest_progress,
    sram_read_attempts,
    sram_inc_attempts,
    sram_read_clears,
    sram_inc_clears
};

const CnBackendOps *cn_native_backend(void) {
    return &NATIVE_BACKEND_OPS;
}

CnStatus cn_native_init(
    CnNativeInstance *inst,
    const CnGameData *data,
    const CnSaveStore *save,
    uint16_t          initial_rng_seed,
    CnEventBuffer    *events
) {
    if (inst == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    return cn_game_init(
        &inst->game,
        &inst->model_storage,
        data,
        &NATIVE_BACKEND_OPS,
        save,
        initial_rng_seed,
        events
    );
}
