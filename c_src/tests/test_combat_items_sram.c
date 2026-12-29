/*
 * Cave Noire — Native Desktop C Unit Tests for Step 3.4:
 * Monsters, Combat, All 30 Items, Status Effects & SRAM
 * (c_src/tests/test_combat_items_sram.c)
 *
 * Compiled with host GCC/Clang (-std=c99 -Wall -Wextra -Werror) with ZERO
 * GBDK or emulator dependencies.
 *
 * Usage:
 *   ./build/test_combat_items_sram ../src/game.gb
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>

#include "game_model.h"
#include "dungeon_common.h"
#include "menu_logic.h"
#include "dungeon_engine.h"
#include "player_world.h"
#include "combat_monsters.h"
#include "items_sram.h"
#include "game_turn.h"

static int g_pass = 0;
static int g_fail = 0;

static void check_eq(const char *label, uint32_t actual, uint32_t expected) {
    if (actual == expected) {
        g_pass++;
    } else {
        g_fail++;
        fprintf(stderr, "FAIL [UNIT] %s: actual=%u (0x%X) != expected=%u (0x%X)\n",
                label, actual, actual, expected, expected);
    }
}

static void check_true(const char *label, bool cond) {
    if (cond) {
        g_pass++;
    } else {
        g_fail++;
        fprintf(stderr, "FAIL [UNIT] %s: condition was false\n", label);
    }
}

typedef struct {
    uint8_t *data;
    size_t   size;
} HostRom;

static uint8_t host_rom_read(uint8_t bank, uint16_t gb_addr, void *ctx) {
    const HostRom *hr = (const HostRom *)ctx;
    size_t off;
    if (gb_addr < 0x4000u || gb_addr >= 0x8000u) return 0u;
    off = (size_t)bank * 0x4000u + (size_t)(gb_addr - 0x4000u);
    if (off >= hr->size) return 0u;
    return hr->data[off];
}

static bool load_rom(const char *path, HostRom *out) {
    FILE *fp = fopen(path, "rb");
    long sz;
    if (!fp) return false;
    if (fseek(fp, 0, SEEK_END) != 0) { fclose(fp); return false; }
    sz = ftell(fp);
    if (sz <= 0 || fseek(fp, 0, SEEK_SET) != 0) { fclose(fp); return false; }
    out->data = (uint8_t *)malloc((size_t)sz);
    if (!out->data) { fclose(fp); return false; }
    if (fread(out->data, 1, (size_t)sz, fp) != (size_t)sz) {
        free(out->data);
        fclose(fp);
        return false;
    }
    out->size = (size_t)sz;
    fclose(fp);
    return true;
}

static WorldEvent native_apply_landing(GameModel *m, bool room_changed, const DungeonRomSource *rom) {
    return world_apply_landing_terrain_ex(m, room_changed, rom, NULL, NULL);
}

static WorldEvent native_collapse_crumbled(GameModel *m, const DungeonRomSource *rom) {
    return world_collapse_crumbled_ex(m, rom, NULL, NULL);
}

static GameTurnOps make_native_ops(const DungeonRomSource *rom) {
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

/* Clean walled 1-room arena (interior r=1..6, c=1..8 all TILE_FLOOR). */
static void setup_arena(GameModel *m, uint8_t quest_type, uint8_t quest_level) {
    uint8_t r, c;
    DungeonRoom *rm;
    game_model_init(m);
    m->scene              = SCENE_DUNGEON;
    m->current_floor      = 1u;
    m->quest.quest_type   = quest_type;
    m->quest.quest_level  = quest_level;
    m->quest.quest_target = quest_target_for(quest_type, quest_level);
    m->stats              = base_stats_for_level(quest_level);
    dungeon_state_clear(&m->dungeon);
    m->dungeon.room_count  = 1u;
    m->dungeon.active_room = 1u;
    m->dungeon.start_room  = 1u;
    m->dungeon.exit_room   = 1u;
    m->dungeon.max_floor   = 5u;
    m->dungeon.floor_grid[0] = 1u;

    rm = &m->dungeon.rooms[0];
    rm->active      = 1u;
    rm->template_id = 0u;
    rm->grid_row    = 0u;
    rm->grid_col    = 0u;
    for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
        for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
            bool border = (r == 0u || r == DUNGEON_ROOM_ROWS - 1u ||
                           c == 0u || c == DUNGEON_ROOM_COLS - 1u);
            rm->tiles[r][c] = border ? 0x01u : TILE_FLOOR;
        }
    }
    m->dungeon.player_row = 3u;
    m->dungeon.player_col = 4u;
    world_on_floor_entered(m);
}

/* -------------------------------------------------------------------------
 * 1. Monster Class Stat Table ($5EA2) & Floor Spawning Determinism
 * ------------------------------------------------------------------------- */
static void test_monster_stats_and_spawning(const DungeonRomSource *rom) {
    GameModel m;
    uint8_t cls;

    setup_arena(&m, QUEST_MONSTER, 1u);

    /* Verify every class 2..27 matches Bank 2 $5EA2 byte-for-byte */
    for (cls = 2u; cls < 28u; cls++) {
        uint16_t addr = (uint16_t)(0x5EA2u + (uint16_t)cls * 6u);
        uint8_t exp_anim = cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(addr + 0u));
        uint8_t exp_mask = cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(addr + 1u));
        uint8_t exp_hp   = cn_bcd_to_bin(cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(addr + 2u)));
        uint8_t exp_atk  = cn_bcd_to_bin(cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(addr + 3u)));
        uint8_t exp_tbl  = cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(addr + 4u));
        uint8_t exp_def  = cn_bcd_to_bin(cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(addr + 5u)));

        monster_init_slot(&m, 0u, cls, 1u, 2u, 2u, rom, false);
        check_eq("stat_class_id", m.combat.monsters[0].class_id, cls);
        check_eq("stat_anim",     m.combat.monsters[0].anim_state, exp_anim);
        check_eq("stat_mask",     m.combat.monsters[0].anim_mask, exp_mask);
        check_eq("stat_hp",       m.combat.monsters[0].hp, exp_hp);
        check_eq("stat_atk",      m.combat.monsters[0].attack, exp_atk);
        check_eq("stat_tbl",      m.combat.monsters[0].combat_table, exp_tbl);
        check_eq("stat_def",      m.combat.monsters[0].defense, exp_def);
    }

    /* Spot-check documented species: Crab (6), Tarantula (3), Minotaur (19), Pester (18), Immune (23) */
    monster_init_slot(&m, 0u, 6u, 1u, 2u, 2u, rom, false);
    check_eq("crab_hp_5", m.combat.monsters[0].hp, 5u);
    check_eq("crab_def_5", m.combat.monsters[0].defense, 5u);
    monster_init_slot(&m, 1u, 3u, 1u, 2u, 4u, rom, false);
    check_eq("tarantula_hp_6", m.combat.monsters[1].hp, 6u);
    check_eq("tarantula_tbl_4", m.combat.monsters[1].combat_table, 4u);
    monster_init_slot(&m, 2u, 23u, 1u, 2u, 6u, rom, false);
    check_eq("cls23_passive_flag", (m.combat.monsters[2].flags & 0x20u), 0x20u);
    check_eq("cls23_def_99", m.combat.monsters[2].defense, 99u);
    monster_init_slot(&m, 3u, 18u, 1u, 4u, 2u, rom, false);
    check_eq("pester_ai_init_1", m.combat.monsters[3].ai_state, 1u);
    check_eq("pester_fp_2", cn_monster_footprint(18u), 2u);
    check_true("pester_occupies_left", cn_monster_occupies(&m.combat.monsters[3], 1u, 4u, 2u));
    check_true("pester_occupies_right", cn_monster_occupies(&m.combat.monsters[3], 1u, 4u, 3u));
    check_true("pester_not_row5", !cn_monster_occupies(&m.combat.monsters[3], 1u, 5u, 2u));

    /* Floor spawning across all 4 quests: 0 RNG consumed, budget <= 20, deterministic */
    for (uint8_t q = 1u; q <= 4u; q++) {
        GameModel a, b;
        uint16_t rng_before;
        uint8_t i, active_cnt = 0u;

        game_model_init(&a);
        a.quest.quest_type  = q;
        a.quest.quest_level = 3u;
        a.current_floor     = 2u;
        a.rng_state         = (uint16_t)(0x0500u + q * 37u);
        check_true("gen_floor_ok", dungeon_generate_floor(&a, rom));
        rng_before = a.rng_state;
        monsters_spawn_floor(&a, rom);
        check_eq("spawn_zero_rng", a.rng_state, rng_before);

        for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
            const MonsterSlot *ms = &a.combat.monsters[i];
            if (ms->class_id != 0u) {
                active_cnt++;
                check_true("spawn_valid_room", ms->room_id >= 1u && ms->room_id <= a.dungeon.room_count);
                check_true("spawn_valid_coords", ms->row < DUNGEON_ROOM_ROWS && ms->col < DUNGEON_ROOM_COLS);
                check_true("spawn_not_on_player", !cn_monster_occupies(ms, a.dungeon.active_room, a.dungeon.player_row, a.dungeon.player_col));
            }
        }
        check_true("spawned_at_least_one", active_cnt > 0u);
        for (i = 0u; i < a.dungeon.room_count; i++) {
            check_true("room_budget_le_20", a.combat.room_monster_budget[i] <= 20u);
        }

        /* Repeat spawn yields byte-identical monster array */
        game_model_init(&b);
        b.quest.quest_type  = q;
        b.quest.quest_level = 3u;
        b.current_floor     = 2u;
        b.rng_state         = (uint16_t)(0x0500u + q * 37u);
        dungeon_generate_floor(&b, rom);
        monsters_spawn_floor(&b, rom);
        check_true("spawn_deterministic", memcmp(a.combat.monsters, b.combat.monsters, sizeof(a.combat.monsters)) == 0);
    }
}

/* -------------------------------------------------------------------------
 * 2. Combat Formula ($615A), Equipment Bonuses, Drops & Poison
 * ------------------------------------------------------------------------- */
static void test_combat_formula_and_drops(const DungeonRomSource *rom) {
    GameModel m;
    uint16_t seed;
    bool saw_poison = false;
    bool saw_zero_vs_immune = true;

    setup_arena(&m, QUEST_MONSTER, 1u);
    /* Base L1 stats: HP=10, ATK=4, DEF=4, LCK=4 */
    check_eq("eff_atk_base", cn_effective_attack(&m), 4u);
    check_eq("eff_def_base", cn_effective_defense(&m), 4u);

    /* Equipment non-stacking best sword (+1,+2,+3,+5) & shield (+1,+2,+3,+5) */
    inv_add(&m, ITEM_SWORD_1);
    check_eq("sword1_bonus", m.combat.sword_bonus, 1u);
    check_eq("eff_atk_sw1", cn_effective_attack(&m), 5u);
    inv_add(&m, ITEM_SWORD_4);
    check_eq("sword4_replaces_sw1", m.combat.sword_bonus, 5u);
    check_eq("eff_atk_sw4", cn_effective_attack(&m), 9u);
    inv_add(&m, ITEM_SHIELD_3);
    check_eq("shield3_bonus", m.combat.shield_bonus, 3u);
    check_eq("eff_def_sh3", cn_effective_defense(&m), 7u);
    inv_consume_type(&m, ITEM_SWORD_4);
    check_eq("sword_falls_back_to_sw1", m.combat.sword_bonus, 1u);

    /* Damage against DEF=99 immune monster (class 23) is always 0 on mode-1 rolls */
    monster_init_slot(&m, 0u, 23u, 1u, 3u, 5u, rom, false);
    for (seed = 0u; seed < 32u; seed++) {
        m.rng_state = seed;
        uint8_t d = combat_calculate_damage(&m, true, 0u, rom);
        if (d != 0u) saw_zero_vs_immune = false;
    }
    check_true("melee_vs_def99_always_0", saw_zero_vs_immune);

    /* Player ATK=5 (Sword+1) vs Minotaur (class 19, DEF=3): base = 2*5 - 3 = 7 -> max dmg 7! */
    monster_init_slot(&m, 0u, 19u, 1u, 3u, 5u, rom, false);
    {
        uint8_t max_d = 0u, min_d = 99u;
        for (seed = 0u; seed < 64u; seed++) {
            m.rng_state = seed;
            uint8_t d = combat_calculate_damage(&m, true, 0u, rom);
            if (d > max_d) max_d = d;
            if (d < min_d) min_d = d;
        }
        check_eq("sw1_vs_minotaur_max_7", max_d, 7u);
        check_true("sw1_vs_minotaur_min_ge_3", min_d >= 3u);
    }

    /* Low-HP desperate bonus table (HP < 3 uses Bank 2 table 1 which has higher scales) */
    m.stats.hp = 2u;
    {
        uint8_t min_low = 99u;
        for (seed = 0u; seed < 64u; seed++) {
            m.rng_state = seed;
            uint8_t d = combat_calculate_damage(&m, true, 0u, rom);
            if (d < min_low) min_low = d;
        }
        check_true("low_hp_table1_min_ge_4", min_low >= 4u);
    }

    /* Tarantula (class 3, combat_table 4) can roll COMBAT_DAMAGE_POISON (0xFF) */
    m.stats.hp = 10u;
    monster_init_slot(&m, 1u, 3u, 1u, 3u, 5u, rom, false);
    for (seed = 0u; seed < 64u; seed++) {
        m.rng_state = seed;
        if (combat_calculate_damage(&m, false, 1u, rom) == COMBAT_DAMAGE_POISON) {
            saw_poison = true;
            break;
        }
    }
    check_true("tarantula_can_roll_poison", saw_poison);

    /* Kill monster with forced drop item -> drops onto floor, increments Monster Quest progress */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.quest.quest_target = 1u; /* 1 kill opens Exit Door */
    monster_init_slot(&m, 0u, 6u, 1u, 3u, 5u, rom, false);
    m.combat.monsters[0].drop_item = ITEM_HEAL;
    check_true("kill_crab_returns_true", combat_damage_monster_slot(&m, 0u, 10u, true, rom));
    check_eq("crab_slot_cleared", m.combat.monsters[0].class_id, 0u);
    check_eq("monster_quest_progress_1", m.dungeon.quest_progress, 1u);
    check_true("quest_complete_opened", combat_check_quest_complete(&m, rom));
    check_eq("quest_complete_flag_1", m.dungeon.quest_complete, 1u);
    /* Verify drop item placed at (3,5) as exposed overlay */
    {
        uint8_t raw = m.dungeon.rooms[0].tiles[3][5];
        check_true("drop_overlay_placed", (raw & DUNGEON_OVERLAY_FLAG) != 0u);
        check_eq("drop_item_is_heal", m.dungeon.overlay_item[raw & 0x7Fu], ITEM_HEAL);
    }
}

/* -------------------------------------------------------------------------
 * 3. Monster AI Movement & Attack Rules
 * ------------------------------------------------------------------------- */
static void test_monster_ai(const DungeonRomSource *rom) {
    GameModel m;

    /* 3a. Barokusu (class 4) is stationary; Crab (class 6) oscillates horizontally */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 6u;
    m.dungeon.player_col = 1u;
    monster_init_slot(&m, 0u, 4u, 1u, 2u, 2u, rom, false);
    monster_init_slot(&m, 1u, 6u, 1u, 2u, 7u, rom, false); /* Crab ai_state=0 -> right (+col) */

    monsters_run_turn(&m, rom);
    check_eq("barokusu_stays_r", m.combat.monsters[0].row, 2u);
    check_eq("barokusu_stays_c", m.combat.monsters[0].col, 2u);
    check_eq("crab_moves_right_to_8", m.combat.monsters[1].col, 8u);
    check_eq("crab_same_row", m.combat.monsters[1].row, 2u);

    /* Next turn: col 9 is wall, so Crab reverses to col 7 (ai_state = 2)! */
    monsters_run_turn(&m, rom);
    check_eq("crab_reverses_to_7", m.combat.monsters[1].col, 7u);
    check_eq("crab_ai_state_left", m.combat.monsters[1].ai_state, 2u);

    /* 3b. Adjacent monster attacks player; Cloak ($0A) prevents monster attack! */
    setup_arena(&m, QUEST_MONSTER, 1u);
    monster_init_slot(&m, 0u, 6u, 1u, 3u, 5u, rom, false);
    m.combat.active_buff = BUFF_CLOAK;
    m.combat.buff_turns  = 5u;
    check_true("cloak_prevents_monster_attack", !monsters_run_turn(&m, rom));
    check_eq("hp_unchanged_under_cloak", m.stats.hp, 10u);

    m.combat.active_buff = BUFF_NONE;
    m.combat.buff_turns  = 0u;
    m.combat.monsters[0].row = 3u;
    m.combat.monsters[0].col = 5u;
    m.rng_state = 0x0001u;
    check_true("adjacent_monster_attacks", monsters_run_turn(&m, rom));
    check_true("player_took_damage", m.stats.hp < 10u);

    /* 3c. Passive class 23 never attacks even when adjacent */
    setup_arena(&m, QUEST_MONSTER, 1u);
    monster_init_slot(&m, 0u, 23u, 1u, 3u, 5u, rom, false);
    check_true("passive_cls23_no_attack", !monsters_run_turn(&m, rom));
    check_eq("hp_full_vs_cls23", m.stats.hp, 10u);

    /* 3d. Mimic (class 25) sleeps until damaged, then retaliates with real damage */
    setup_arena(&m, QUEST_MONSTER, 1u);
    monster_init_slot(&m, 0u, 25u, 1u, 3u, 5u, rom, false);
    check_eq("mimic_starts_sleeping", m.combat.monsters[0].anim_state, 6u);
    check_true("sleeping_mimic_does_not_attack", !monsters_run_turn(&m, rom));
    check_eq("hp_unchanged_while_mimic_sleeps", m.stats.hp, 10u);
    combat_damage_monster_slot(&m, 0u, 1u, false, rom);
    m.rng_state = 0x0001u;
    {
        bool attacked = monsters_run_turn(&m, rom);
        check_true("woken_mimic_retaliates_attack", attacked);
        check_true("woken_mimic_deals_damage", m.stats.hp < 10u);
        check_eq("woken_mimic_last_actor_monster", m.combat.last_combat_actor, 2u);
    }
}

/* -------------------------------------------------------------------------
 * 4. All 30 Items, Chests, Pickup, Gold & Status Ticks
 * ------------------------------------------------------------------------- */
static void test_all_items_and_status(const DungeonRomSource *rom) {
    GameModel m;
    GameTurnOps ops = make_native_ops(rom);
    ItemEffectResult res;

    /* 4a. Chest 2-step open -> walk on -> pickup ($06 Luck & $12 HP-Up instant apply!) */
    setup_arena(&m, QUEST_GOLD, 1u);
    m.dungeon.overlay_item[1]       = (uint8_t)(DUNGEON_CHEST_CLOSED_BIT | ITEM_LUCK);
    m.dungeon.overlay_under_tile[1] = TILE_FLOOR;
    m.dungeon.rooms[0].tiles[3][5]  = (uint8_t)(DUNGEON_OVERLAY_FLAG | 1u);

    /* Step right bumps closed chest -> enters TARGET_ADJ */
    check_eq("bump_chest_selects", game_turn_step(&m, INPUT_RIGHT, &ops), WORLD_EVENT_TARGET_SELECTED);
    check_eq("substate_target_adj", m.combat.substate, SUBSTATE_TARGET_ADJ);
    check_eq("target_is_chest", m.combat.target_kind, TARGET_CHEST);
    /* Press A -> opens chest (clears bit 7), NOT in inventory yet */
    check_eq("confirm_opens_chest", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_CHEST_OPENED);
    check_eq("chest_revealed_item", m.dungeon.overlay_item[1], ITEM_LUCK);
    check_eq("luck_not_yet_applied", m.stats.lucky, 4u);
    /* Walk onto revealed item -> A opens $C125=5 pickup popup -> A confirms -> $C125=$0E stat popup -> A finishes */
    check_eq("walk_onto_revealed", game_turn_step(&m, INPUT_RIGHT, &ops), WORLD_EVENT_MOVED);
    check_eq("pickup_luck_event", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_ITEM_PICKED_UP);
    check_eq("pickup_luck_popup_item", m.combat.substate, SUBSTATE_POPUP);
    check_eq("pickup_luck_popup_kind_item", m.combat.popup_kind, POPUP_PICKUP_ITEM);
    game_turn_step(&m, INPUT_A, &ops); /* $50AC applies +1 Lucky and enters POPUP_STAT ($0E) */
    check_eq("pickup_luck_popup_stat", m.combat.popup_kind, POPUP_STAT);
    check_eq("luck_incremented_to_5", m.stats.lucky, 5u);
    check_eq("luck_not_in_inv", inv_count(&m), 0u);
    game_turn_step(&m, INPUT_A, &ops); /* Dismiss stat popup -> EXPLORE */
    check_eq("pickup_luck_back_explore", m.combat.substate, SUBSTATE_EXPLORE);
    check_eq("tile_restored_floor", m.dungeon.rooms[0].tiles[3][5], TILE_FLOOR);

    /* $12 HP-Up: +1 MaxHP AND +1 HP on pickup, not kept in inventory */
    m.stats.hp = 6u;
    m.dungeon.overlay_item[2]       = ITEM_HP_UP;
    m.dungeon.overlay_under_tile[2] = TILE_FLOOR;
    m.dungeon.rooms[0].tiles[3][5]  = (uint8_t)(DUNGEON_OVERLAY_FLAG | 2u);
    check_eq("pickup_hp_up", item_pickup_at_player(&m), WORLD_EVENT_ITEM_PICKED_UP);
    check_eq("hp_up_maxhp_11", m.stats.max_hp, 11u);
    check_eq("hp_up_hp_7", m.stats.hp, 7u);
    check_eq("hp_up_not_in_inv", inv_count(&m), 0u);

    /* $10 & $11 Gold piles: no inventory slot needed, rolls >= 1, adds to Gold quest */
    m.dungeon.overlay_item[3]       = ITEM_GOLD_A;
    m.dungeon.overlay_under_tile[3] = TILE_FLOOR;
    m.dungeon.rooms[0].tiles[3][5]  = (uint8_t)(DUNGEON_OVERLAY_FLAG | 3u);
    check_eq("pickup_gold_a", item_pickup_at_player(&m), WORLD_EVENT_GOLD_PICKED_UP);
    check_true("gold_progress_gt_0", m.dungeon.quest_progress >= 1u);

    /* 4b. $01 Heal & $0B Heal-B (Lucky-scaled, clamped to MaxHP; slot zeroed without immediate compaction) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.stats.hp = 3u; m.stats.max_hp = 10u; m.stats.lucky = 4u;
    inv_add(&m, ITEM_HEAL);
    inv_add(&m, ITEM_HEAL_B);
    item_use_slot(&m, 0u, rom, &res);
    check_eq("heal_stat_popup", res.code, ITEM_RES_STAT_POPUP);
    check_eq("heal_3_plus_4_eq_7", m.stats.hp, 7u);
    check_eq("heal_slot0_zeroed_no_compact", m.inventory[0], ITEM_NONE);
    check_eq("heal_slot1_kept_healb", m.inventory[1], ITEM_HEAL_B);
    item_use_slot(&m, 1u, rom, &res);
    check_eq("healb_stat_popup", res.code, ITEM_RES_STAT_POPUP);
    check_eq("healb_clamped_10", m.stats.hp, 10u);

    /* 4c. Poison tick (exact Bank 0 $33B6+$0B46: 5 turns -> 4 HP total, turn 5 cures with 0 dmg) & $02 Antidote */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.combat.poison_turns = COMBAT_POISON_DURATION;
    status_tick_turn(&m);
    check_eq("poison_tick1_hp_9", m.stats.hp, 9u);
    check_eq("poison_tick1_rem_4", m.combat.poison_turns, 4u);
    status_tick_turn(&m);
    check_eq("poison_tick2_hp_8", m.stats.hp, 8u);
    status_tick_turn(&m);
    check_eq("poison_tick3_hp_7", m.stats.hp, 7u);
    status_tick_turn(&m);
    check_eq("poison_tick4_hp_6", m.stats.hp, 6u);
    check_eq("poison_tick4_rem_1", m.combat.poison_turns, 1u);
    /* Turn 5: decrements 1 -> 0 and cures cleanly with ZERO HP loss! */
    status_tick_turn(&m);
    check_eq("poison_tick5_cure_no_hp_loss", m.stats.hp, 6u);
    check_eq("poison_tick5_rem_0", m.combat.poison_turns, 0u);

    /* Antidote clears active poison immediately */
    m.combat.poison_turns = 4u;
    inv_add(&m, ITEM_ANTIDOTE);
    item_use_slot(&m, 0u, rom, &res);
    check_eq("antidote_stat_popup", res.code, ITEM_RES_STAT_POPUP);
    check_eq("antidote_clears_poison", m.combat.poison_turns, 0u);
    status_tick_turn(&m);
    check_eq("cured_no_hp_drain", m.stats.hp, 6u);

    /* Poison lethal check (must still have poison_turns > 0 after decrement!) */
    m.stats.hp = 1u;
    m.combat.poison_turns = 2u;
    status_tick_turn(&m);
    check_eq("poison_lethal_hp_0", m.stats.hp, 0u);
    check_eq("poison_lethal_gameover", m.dungeon.run_outcome, RUN_GAME_OVER);

    /* 4d. $08 Attack, $09 Defense, $0A Cloak (mutual exclusion + exact duration countdown) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    inv_add(&m, ITEM_ATTACK);
    inv_add(&m, ITEM_DEFENSE);
    inv_add(&m, ITEM_CLOAK);
    item_use_slot(&m, 0u, rom, &res);
    check_eq("atk_buff_active", m.combat.active_buff, BUFF_ATTACK);
    check_eq("atk_buff_mag_4", m.combat.temp_atk_bonus, 4u);
    check_eq("atk_buff_turns_5", m.combat.buff_turns, 5u);
    check_eq("eff_atk_8", cn_effective_attack(&m), 8u);
    /* Using Defense (slot 1, since slot 0 was zeroed) clears Attack temp bonus */
    item_use_slot(&m, 1u, rom, &res);
    check_eq("def_buff_active", m.combat.active_buff, BUFF_DEFENSE);
    check_eq("def_clears_temp_atk", m.combat.temp_atk_bonus, 0u);
    check_eq("def_buff_mag_4", m.combat.temp_def_bonus, 4u);
    /* Using Cloak (slot 2) clears both temp ATK/DEF */
    item_use_slot(&m, 2u, rom, &res);
    check_eq("cloak_active", m.combat.active_buff, BUFF_CLOAK);
    check_eq("cloak_clears_temp_def", m.combat.temp_def_bonus, 0u);
    check_eq("cloak_turns_8", m.combat.buff_turns, 8u);
    for (uint8_t t = 0u; t < 8u; t++) status_tick_turn(&m);
    check_eq("cloak_expired_buff_none", m.combat.active_buff, BUFF_NONE);
    check_eq("cloak_expired_turns_0", m.combat.buff_turns, 0u);

    /* 4e. $03 Fire (aim cursor + 12 dmg at L1, 15 at L10) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    monster_init_slot(&m, 0u, 3u, 1u, 3u, 6u, rom, false); /* Tarantula 6 HP at (3,6) */
    inv_add(&m, ITEM_FIRE);
    item_use_slot(&m, 0u, rom, &res);
    check_eq("fire_enters_aim", res.code, ITEM_RES_NEED_AIM);
    check_eq("fire_substate_aim", m.combat.substate, SUBSTATE_AIM_CURSOR);
    /* Move cursor right x2 to (3,6), confirm A */
    item_step_aim_cursor(&m, INPUT_RIGHT, rom, &res);
    item_step_aim_cursor(&m, INPUT_RIGHT, rom, &res);
    check_eq("fire_cursor_col_6", m.combat.cursor_col, 6u);
    item_step_aim_cursor(&m, INPUT_A, rom, &res);
    check_eq("fire_hit_code", res.code, ITEM_RES_FIRE_HIT);
    check_eq("fire_dmg_l1_12", res.target_dmg[0], 12u);
    check_eq("fire_target_slot_0", res.targets[0], 0u);
    check_true("fire_kills_tarantula", combat_damage_monster_slot(&m, res.targets[0], res.target_dmg[0], true, rom));
    check_eq("fire_consumed", inv_count(&m), 0u);

    /* 4f. $0E Faigaa (2x2 AoE: 14 dmg per occupied cell, 28 to 1x2 Pester!) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    monster_init_slot(&m, 0u, 18u, 1u, 3u, 4u, rom, false); /* 1x2 Pester at (3,4) & (3,5) */
    monster_init_slot(&m, 1u, 6u,  1u, 4u, 4u, rom, false); /* 1x1 Crab at (4,4) */
    inv_add(&m, ITEM_FAIGAA);
    item_use_slot(&m, 0u, rom, &res);
    check_eq("faigaa_enters_aim", res.code, ITEM_RES_NEED_AIM);
    item_step_aim_cursor(&m, INPUT_A, rom, &res); /* 2x2 at (3,4)..(4,5) covers BOTH! */
    check_eq("faigaa_hit_code", res.code, ITEM_RES_FAIGAA_HIT);
    check_eq("faigaa_hits_2_monsters", res.target_count, 2u);
    check_eq("faigaa_pester_28_dmg", res.target_dmg[0], 28u);
    check_eq("faigaa_crab_14_dmg", res.target_dmg[1], 14u);

    /* 4g. $04 Stairs (Oriru): places TILE_STAIRS_DOWN ($10) on adjacent $09 tile */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_facing = FACING_RIGHT;
    inv_add(&m, ITEM_STAIRS);
    item_use_slot(&m, 0u, rom, &res);
    check_eq("stairs_enters_adj", res.code, ITEM_RES_NEED_ADJ);
    item_step_adj_item(&m, INPUT_A, &res);
    check_eq("stairs_placed_done", res.code, ITEM_RES_DONE);
    check_eq("stairs_tile_is_10", m.dungeon.rooms[0].tiles[3][5], TILE_STAIRS_DOWN);

    /* 4h. $05 Boulder (Ganseki): fills Lava ($19) -> Floor ($09), places Boulder ($1C) on Floor */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.rooms[0].tiles[3][5] = TILE_LAVA_A;
    m.dungeon.rooms[0].tiles[4][5] = TILE_LAVA_A;
    inv_add(&m, ITEM_BOULDER);
    inv_add(&m, ITEM_BOULDER);
    item_use_slot(&m, 0u, rom, &res);
    item_step_aim_cursor(&m, INPUT_RIGHT, rom, &res);
    item_step_aim_cursor(&m, INPUT_A, rom, &res);
    check_eq("boulder_fills_lava", m.dungeon.rooms[0].tiles[3][5], TILE_FLOOR);
    check_eq("boulder_updates_lava_below", m.dungeon.rooms[0].tiles[4][5], TILE_LAVA_PIER);
    /* Second boulder on plain floor (3,6) places TILE_BOULDER ($1C) */
    item_use_slot(&m, 1u, rom, &res);
    item_step_aim_cursor(&m, INPUT_RIGHT, rom, &res);
    item_step_aim_cursor(&m, INPUT_RIGHT, rom, &res);
    item_step_aim_cursor(&m, INPUT_A, rom, &res);
    check_eq("boulder_places_1c_on_floor", m.dungeon.rooms[0].tiles[3][6], TILE_BOULDER);

    /* 4i. $0C Flight (Tobu) & $0D Lamplit (Akari) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.is_dark_floor = 1u;
    for (uint8_t r = 0u; r < DUNGEON_ROOM_ROWS; r++) m.dungeon.rooms[0].dark_rows[r] = 0x03FFu;
    inv_add(&m, ITEM_FLIGHT);
    inv_add(&m, ITEM_LAMPLIT);
    item_use_slot(&m, 0u, rom, &res);
    item_step_aim_cursor(&m, INPUT_RIGHT, rom, &res);
    item_step_aim_cursor(&m, INPUT_DOWN, rom, &res);
    item_step_aim_cursor(&m, INPUT_A, rom, &res);
    check_eq("flight_returns_landed", res.code, ITEM_RES_FLIGHT_LANDED);
    check_eq("flight_teleports_row", m.dungeon.player_row, 4u);
    check_eq("flight_teleports_col", m.dungeon.player_col, 5u);
    check_true("flight_reveals_landing", (m.dungeon.rooms[0].dark_rows[4] & (1u << 5)) == 0u);
    item_use_slot(&m, 1u, rom, &res);
    check_eq("lamplit_clears_all_dark", m.dungeon.rooms[0].dark_rows[0], 0u);
    check_eq("lamplit_clears_row7", m.dungeon.rooms[0].dark_rows[7], 0u);

    /* 4j. $13 Change: transforms ONLY active-room monsters, leaves other rooms untouched! */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.room_count = 2u;
    m.dungeon.rooms[1].active = 2u;
    m.combat.replace_class_a = 3u;  /* Tarantula */
    m.combat.replace_class_b = 22u;
    monster_init_slot(&m, 0u, 6u,  1u, 2u, 2u, rom, false); /* Room 1 Crab -> $5F7C[6]=0 -> cls 3 */
    monster_init_slot(&m, 1u, 19u, 2u, 2u, 2u, rom, false); /* Room 2 Minotaur -> untouched! */
    inv_add(&m, ITEM_CHANGE);
    item_use_slot(&m, 0u, rom, &res);
    check_eq("change_returns_change_room", res.code, ITEM_RES_CHANGE_ROOM);
    check_eq("change_transformed_1", monsters_change_in_active_room(&m, rom), 1u);
    check_eq("room1_crab_became_tarantula", m.combat.monsters[0].class_id, 3u);
    check_eq("room1_tarantula_hp_6", m.combat.monsters[0].hp, 6u);
    check_eq("room2_minotaur_untouched", m.combat.monsters[1].class_id, 19u);

    /* 4k. $14 Key (Kagi): unlocks Fairy Cage ($22), restores $C266, cures poison,
     *     reveals radius-3 dark octagon, clears active-room monsters & completes Fairy Quest!
     */
    setup_arena(&m, QUEST_FAIRY, 1u);
    m.dungeon.is_dark_floor = 1u;
    for (uint8_t r = 0u; r < DUNGEON_ROOM_ROWS; r++) m.dungeon.rooms[0].dark_rows[r] = 0x03FFu;
    m.combat.poison_turns = 5u;
    m.combat.fairy_cage_under_tile = TILE_STAIRS_DOWN;
    m.dungeon.rooms[0].tiles[3][5] = TILE_FAIRY_CAGE;
    inv_add(&m, ITEM_KEY);
    item_use_slot(&m, 0u, rom, &res);
    check_eq("key_enters_adj", res.code, ITEM_RES_NEED_ADJ);
    item_step_adj_item(&m, INPUT_A, &res);
    check_eq("key_unlocks_cage_fairy_res", res.code, ITEM_RES_FAIRY_RESCUE);
    check_eq("cage_restored_hidden_stairs", m.dungeon.rooms[0].tiles[3][5], TILE_STAIRS_DOWN);
    check_eq("fairy_cures_poison", m.combat.poison_turns, 0u);
    check_eq("fairy_reveals_cage_dark_row3", (m.dungeon.rooms[0].dark_rows[3] & (1u << 5)), 0u);
    check_eq("fairy_reveals_radius3_oct", (m.dungeon.rooms[0].dark_rows[0] & (1u << 5)), 0u);
    check_true("fairy_keeps_corner_dark", (m.dungeon.rooms[0].dark_rows[0] & (1u << 0)) != 0u);
    check_eq("fairy_progress_1", m.dungeon.quest_progress, 1u);
    check_true("fairy_quest_completes", combat_check_quest_complete(&m, rom));

    /* 4l. $07 Orb scan (0 turns, not consumed) + unused no-op IDs ($0F, $15, $16, $17) + drop item */
    setup_arena(&m, QUEST_ORB, 1u);
    m.dungeon.overlay_item[1] = (uint8_t)(DUNGEON_CHEST_CLOSED_BIT | ITEM_SWORD_2);
    inv_add(&m, ITEM_ORB);
    inv_add(&m, ITEM_UNUSED_F);
    item_use_slot(&m, 0u, rom, &res);
    check_eq("orb_scan_code", res.code, ITEM_RES_ORB_SCAN);
    check_eq("orb_scan_finds_sword", m.combat.last_orb_scan_result, 0x08u);
    check_eq("orb_not_consumed", inv_count_of_type(&m, ITEM_ORB), 1u);
    check_eq("orb_consumes_1_turn", m.dungeon.turn_count, 1u);
    item_use_slot(&m, 1u, rom, &res);
    check_eq("unused_0f_noop", res.code, ITEM_RES_NONE);
    check_eq("drop_orb_ok", item_drop_slot(&m, 0u), WORLD_EVENT_ITEM_DROPPED);
    check_eq("orb_progress_recounted_0", m.dungeon.quest_progress, 0u);
}

/* -------------------------------------------------------------------------
 * 5. Konami 512-Byte SRAM Format ($A000-$A1FF)
 * ------------------------------------------------------------------------- */
static void test_sram_persistence(void) {
    uint8_t sram[SRAM_SAVE_SIZE];
    GameModel a, b;
    static const uint8_t CUSTOM_NAME[8] = { 0x00u, 0x01u, 0x02u, 0x1Au, 0x34u, 0x35u, 0x3Au, 0x3Au };

    memset(sram, 0, sizeof(sram));
    check_true("zeroed_sram_invalid", !sram_is_valid(sram));
    check_true("deserialize_rejects_invalid", !sram_deserialize(&a, sram));

    /* Blank init matches Bank 0 $0EF5 byte-for-byte */
    sram_init_blank(sram);
    check_true("blank_sram_valid", sram_is_valid(sram));
    check_eq("sram_magic_01", sram[0x000], 0x01u);
    check_eq("sram_avatar_0", sram[0x001], 0x00u);
    check_eq("sram_q1_lvl1",  sram[0x002], 0x01u);
    check_eq("sram_q4_lvl1",  sram[0x005], 0x01u);
    check_eq("sram_last_q",   sram[0x007], 0x01u);
    check_eq("sram_last_l",   sram[0x008], 0x01u);
    check_eq("sram_blank_name_lo", sram[0x010], 0x0Au);
    check_eq("sram_blank_name_hi", sram[0x011], 0x03u);

    /* Serialize custom profile, unlocked levels & last quest/level, then deserialize */
    game_model_init(&a);
    a.profile.avatar = AVATAR_HINAKO;
    memcpy(a.profile.name, CUSTOM_NAME, MODEL_NAME_LEN);
    a.quest.unlocked_level[0] = 4u;
    a.quest.unlocked_level[1] = 2u;
    a.quest.unlocked_level[2] = 10u;
    a.quest.unlocked_level[3] = 7u;
    a.quest.quest_type        = QUEST_ORB;
    a.quest.quest_level       = 6u;
    a.quest.selected_level[2] = 6u;

    sram_serialize(&a, sram);
    /* Verify nibble-unpacked name at $010..$01F (char 3 = 0x1A -> lo=0x0A, hi=0x01) */
    check_eq("sram_nibble_lo", sram[0x016], 0x0Au);
    check_eq("sram_nibble_hi", sram[0x017], 0x01u);

    game_model_init(&b);
    check_true("deserialize_ok", sram_deserialize(&b, sram));
    check_eq("sram_restored_avatar", b.profile.avatar, AVATAR_HINAKO);
    check_true("sram_restored_name", memcmp(b.profile.name, CUSTOM_NAME, MODEL_NAME_LEN) == 0);
    check_eq("sram_restored_ul0", b.quest.unlocked_level[0], 4u);
    check_eq("sram_restored_ul2", b.quest.unlocked_level[2], 10u);
    check_eq("sram_restored_sel2", b.quest.selected_level[2], 6u);
    check_eq("sram_restored_map_orb_r", b.ui.map_row, 0u);
    check_eq("sram_restored_map_orb_c", b.ui.map_col, 1u);
    check_eq("sram_valid_flag", b.combat.sram_valid, 1u);

    /* Step 3.4.5F: Master Clear (0x0B) + MBC2 high-nibble (0xF0) interop + granular writers */
    sram[0x000] = 0xF1u; /* MBC2 high nibble set */
    sram[0x002] = 0xFBu; /* Monster Master Cleared (0x0B) with MBC2 upper nibble */
    sram[0x007] = 0xF4u; /* Last quest = Fairy (4) */
    sram[0x008] = 0xF5u; /* Last level = 5 */
    game_model_init(&b);
    check_true("sram_mbc2_master_deserialize", sram_deserialize(&b, sram));
    check_eq("sram_master_clear_0b_preserved", b.quest.unlocked_level[0], MODEL_MASTER_CLEARED);
    check_eq("sram_master_sel_clamped_10", b.quest.selected_level[0], MODEL_MAX_LEVEL);
    check_eq("sram_restored_map_fairy_r", b.ui.map_row, 1u);
    check_eq("sram_restored_map_fairy_c", b.ui.map_col, 1u);
    check_eq("sram_restored_fairy_sel5", b.quest.selected_level[3], 5u);
    sram_serialize(&b, sram);
    check_eq("sram_master_clear_0b_reserialized", sram[0x002], MODEL_MASTER_CLEARED);
    /* sram_write_profile touches ONLY $A001 and $A010..$A01F */
    b.profile.avatar = AVATAR_PENTARO;
    b.quest.unlocked_level[0] = 1u;
    sram_write_profile(&b, sram);
    check_eq("sram_profile_write_keeps_0b", sram[0x002], MODEL_MASTER_CLEARED);
    check_eq("sram_profile_write_avatar0", sram[0x001], AVATAR_PENTARO);

    /* BCD attempt ($01E+) & clear ($026+) counters across quests/levels + clamp 99 */
    check_eq("attempts_start_0", sram_read_attempts(sram, QUEST_MONSTER, 1u), 0u);
    for (uint8_t k = 0u; k < 12u; k++) sram_inc_attempts(sram, QUEST_MONSTER, 1u);
    check_eq("attempts_12", sram_read_attempts(sram, QUEST_MONSTER, 1u), 12u);
    /* Verify no collision with name bytes ($010..$01F) */
    check_eq("name_untouched_by_attempts", sram[0x016], 0x0Au);
    for (uint8_t k = 0u; k < 105u; k++) sram_inc_clears(sram, QUEST_FAIRY, 10u);
    check_eq("clears_clamped_99", sram_read_clears(sram, QUEST_FAIRY, 10u), 99u);
}

/* -------------------------------------------------------------------------
 * 6. Full End-to-End Turn Loop: Select -> Attack -> Kill -> Exit -> Unlock
 * ------------------------------------------------------------------------- */
static void test_full_turn_loop_and_level_unlock(const DungeonRomSource *rom) {
    GameModel m;
    GameTurnOps ops = make_native_ops(rom);

    setup_arena(&m, QUEST_MONSTER, 1u);
    m.quest.quest_target = 1u;
    m.stats.attack = 10u; /* Guaranteed 1-shot on 5 HP Crab */
    monster_init_slot(&m, 0u, 6u, 1u, 3u, 5u, rom, false);

    /* Step 1: press Right -> selects adjacent Crab (turn_count still 0!) */
    check_eq("e2e_select_crab", game_turn_step(&m, INPUT_RIGHT, &ops), WORLD_EVENT_TARGET_SELECTED);
    check_eq("e2e_select_no_turn", m.dungeon.turn_count, 0u);

    /* Step 2: press A -> attacks & kills Crab, opens Exit Door! */
    game_turn_step(&m, INPUT_A, &ops);
    check_eq("e2e_crab_dead", m.combat.monsters[0].class_id, 0u);
    check_eq("e2e_quest_complete", m.dungeon.quest_complete, 1u);
    check_eq("e2e_turn_1", m.dungeon.turn_count, 1u);

    /* Step 3: step onto Exit Door & press A -> RUN_CLEARED + Monster L2 unlocked & selected! */
    m.dungeon.rooms[0].tiles[3][4] = TILE_EXIT_DOOR;
    check_eq("e2e_exit_cleared", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_QUEST_CLEARED);
    check_eq("e2e_run_cleared", m.dungeon.run_outcome, RUN_CLEARED);
    check_eq("e2e_unlocked_l2", m.quest.unlocked_level[0], 2u);
    check_eq("e2e_selected_advances_l2", m.quest.selected_level[0], 2u);

    /* Step 3.4.5F: Clearing L10 (Master) sets unlocked_level=0x0B (11) and selected_level=10! */
    setup_arena(&m, QUEST_MONSTER, 10u);
    m.quest.unlocked_level[0] = 10u;
    m.quest.selected_level[0] = 10u;
    m.quest.quest_target      = 25u;
    m.dungeon.quest_complete  = 1u;
    m.dungeon.quest_progress  = 25u;
    m.dungeon.rooms[0].tiles[3][4] = TILE_EXIT_DOOR;
    check_eq("e2e_l10_master_cleared", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_QUEST_CLEARED);
    check_eq("e2e_l10_unlocked_0b", m.quest.unlocked_level[0], MODEL_MASTER_CLEARED);
    check_eq("e2e_l10_selected_10", m.quest.selected_level[0], MODEL_MAX_LEVEL);

    /* Step 3.4.5F: Re-clearing L1 when unlocked=5 must NOT downgrade unlocked_level or advance selected_level */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.quest.unlocked_level[0] = 5u;
    m.quest.selected_level[0] = 1u;
    m.quest.quest_target      = 3u;
    m.dungeon.quest_complete  = 1u;
    m.dungeon.quest_progress  = 3u;
    m.dungeon.rooms[0].tiles[3][4] = TILE_EXIT_DOOR;
    check_eq("e2e_l1_u5_cleared", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_QUEST_CLEARED);
    check_eq("e2e_l1_u5_keeps_5", m.quest.unlocked_level[0], 5u);
    check_eq("e2e_l1_u5_keeps_sel1", m.quest.selected_level[0], 1u);
}

/* -------------------------------------------------------------------------
 * 7. Step 3.4.5C Turn Semantics: Auto-Target, Wall-Bump, A/B Priority,
 *    Room-Entry Mercy ($C25F), Stairs Poison Tick, Monster Occupancy Guards
 * ------------------------------------------------------------------------- */
static void test_step3_4_5c_turn_semantics(const DungeonRomSource *rom) {
    GameModel m;
    GameTurnOps ops = make_native_ops(rom);

    /* 7a. Stepping adjacent to an active monster enters auto-target ($C125=7) WITHOUT
     *     running monster turn yet; pressing A strikes first, while pressing B finishes
     *     the step's deferred monster turn ($3C3E). Manual bump ($C125=6) + B is free ($3C32).
     */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 5u;
    m.dungeon.player_col = 4u;
    monster_init_slot(&m, 0u, 3u, 1u, 3u, 4u, rom, false); /* Tarantula at (3,4) */
    monster_init_slot(&m, 1u, 6u, 1u, 2u, 2u, rom, false); /* Crab at (2,2), moves right -> (2,3) on monster turn */
    check_eq("autotarget_step_up", game_turn_step(&m, INPUT_UP, &ops), WORLD_EVENT_TARGET_SELECTED);
    check_eq("autotarget_pos_r4", m.dungeon.player_row, 4u);
    check_eq("autotarget_substate", m.combat.substate, SUBSTATE_TARGET_ADJ);
    check_eq("autotarget_pending_1", m.combat.auto_target_pending, 1u);
    check_eq("autotarget_target_slot_0", m.combat.target_slot, 0u);
    check_eq("autotarget_no_free_hit_hp_10", m.stats.hp, 10u);
    check_eq("autotarget_crab_held_at_c2", m.combat.monsters[1].col, 2u);
    /* Cancel auto-target with B -> finishes the step's monster turn! */
    game_turn_step(&m, INPUT_B, &ops);
    check_eq("autotarget_b_returns_explore", m.combat.substate, SUBSTATE_EXPLORE);
    check_eq("autotarget_b_clears_pending", m.combat.auto_target_pending, 0u);
    check_eq("autotarget_b_advances_crab_to_c3", m.combat.monsters[1].col, 3u);

    /* Manual bump ($C125=6): B cancels cleanly WITHOUT advancing Crab! */
    m.stats.hp = 10u;
    check_eq("manual_bump_select", game_turn_step(&m, INPUT_UP, &ops), WORLD_EVENT_TARGET_SELECTED);
    check_eq("manual_bump_pending_0", m.combat.auto_target_pending, 0u);
    game_turn_step(&m, INPUT_B, &ops);
    check_eq("manual_b_returns_explore", m.combat.substate, SUBSTATE_EXPLORE);
    check_eq("manual_b_does_not_advance_crab", m.combat.monsters[1].col, 3u);

    /* Auto-target skips sleeping Mimic (class 25, anim_mask==0) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 5u;
    m.dungeon.player_col = 4u;
    monster_init_slot(&m, 0u, 25u, 1u, 3u, 4u, rom, false);
    check_eq("sleeping_mimic_anim_mask_0", m.combat.monsters[0].anim_mask, 0u);
    check_eq("step_adj_sleeping_mimic_no_lock", game_turn_step(&m, INPUT_UP, &ops), WORLD_EVENT_MOVED);
    check_eq("step_adj_sleeping_mimic_stays_explore", m.combat.substate, SUBSTATE_EXPLORE);

    /* 7b. A on plain floor opens Item Menu; B closes it; B on plain floor Waits/Passes 1 turn */
    setup_arena(&m, QUEST_MONSTER, 1u);
    monster_init_slot(&m, 0u, 6u, 1u, 2u, 2u, rom, false);
    game_turn_step(&m, INPUT_A, &ops);
    check_eq("a_plain_floor_opens_item_menu", m.combat.substate, SUBSTATE_ITEM_MENU);
    check_eq("item_menu_open_no_monster_turn", m.combat.monsters[0].col, 2u);
    game_turn_step(&m, INPUT_B, &ops);
    check_eq("b_closes_item_menu", m.combat.substate, SUBSTATE_EXPLORE);
    check_eq("item_menu_close_no_monster_turn", m.combat.monsters[0].col, 2u);

    check_eq("b_plain_floor_waits", game_turn_step(&m, INPUT_B, &ops), WORLD_EVENT_WAITED);
    check_eq("b_wait_increments_turn", m.dungeon.turn_count, 1u);
    check_eq("b_wait_advances_crab_to_c3", m.combat.monsters[0].col, 3u);

    /* 7c. Wall bump consumes a turn and advances monsters ($C126=7 -> $3E3F -> $C10A=2) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 3u;
    m.dungeon.player_col = 8u; /* Adjacent to right wall at col 9 */
    monster_init_slot(&m, 0u, 6u, 1u, 2u, 2u, rom, false);
    check_eq("wall_bump_event", game_turn_step(&m, INPUT_RIGHT, &ops), WORLD_EVENT_BLOCKED);
    check_eq("wall_bump_advances_crab", m.combat.monsters[0].col, 3u);
    check_eq("wall_bump_increments_turn", m.dungeon.turn_count, 1u);

    /* 7d. Simultaneous B+Right resolves Direction first (R>L>U>D>A>B); never walks into monster */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 3u;
    m.dungeon.player_col = 4u;
    monster_init_slot(&m, 0u, 6u, 1u, 3u, 5u, rom, false);
    check_eq("b_plus_right_targets_monster", game_turn_step(&m, (uint8_t)(INPUT_B | INPUT_RIGHT), &ops), WORLD_EVENT_TARGET_SELECTED);
    check_eq("b_plus_right_no_overlap", m.dungeon.player_col, 4u);
    check_eq("b_plus_right_enters_target", m.combat.substate, SUBSTATE_TARGET_ADJ);

    /* 7e. Room-entry mercy ($C25F): caps damage to 0/1 (0 if hp < 2), never poisons */
    setup_arena(&m, QUEST_MONSTER, 1u);
    monster_init_slot(&m, 0u, 3u, 1u, 3u, 5u, rom, false); /* Venomous Tarantula */
    m.combat.room_entry_mercy = 1u;
    m.stats.hp = 10u;
    {
        uint16_t s;
        bool saw_0 = false, saw_1 = false, saw_bad = false;
        for (s = 0u; s < 64u; s++) {
            m.rng_state = s;
            uint8_t d = combat_calculate_damage(&m, false, 0u, rom);
            if (d == 0u) saw_0 = true;
            else if (d == 1u) saw_1 = true;
            else saw_bad = true; /* Must never exceed 1 or return COMBAT_DAMAGE_POISON! */
        }
        check_true("mercy_only_0_or_1_no_poison", !saw_bad && saw_0 && saw_1);
    }
    m.stats.hp = 1u;
    {
        uint16_t s;
        bool all_zero = true;
        for (s = 0u; s < 32u; s++) {
            m.rng_state = s;
            if (combat_calculate_damage(&m, false, 0u, rom) != 0u) all_zero = false;
        }
        check_true("mercy_hp_1_always_0_damage", all_zero);
    }

    /* 7f. Stairs descent ticks poison ($0B46) WITHOUT ticking active buff ($0DB5) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.rooms[0].tiles[3][4] = TILE_STAIRS_DOWN;
    m.combat.poison_turns = 3u;
    m.combat.active_buff  = BUFF_ATTACK;
    m.combat.buff_turns   = 5u;
    m.rng_state           = 0x0C00u;
    check_eq("stairs_descent_event", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_STAIRS_DESCENDED);
    check_eq("stairs_ticks_poison_rem_2", m.combat.poison_turns, 2u);
    check_eq("stairs_ticks_poison_hp_9", m.stats.hp, 9u);
    check_eq("stairs_preserves_buff_turns_5", m.combat.buff_turns, 5u);

    /* 7g. Cracks ($1D/$23) are directly walkable on first press (ASM Bank 0 $2D8B/$3622),
     *     and Warp ($20) destination blocked by monster keeps player in room 1 + sets mercy=1.
     */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.rooms[0].tiles[3][5] = TILE_CRACK;
    m.dungeon.player_facing = FACING_DOWN;
    check_eq("crack_walk_direct_first_press", game_turn_step(&m, INPUT_RIGHT, &ops), WORLD_EVENT_MOVED);
    check_eq("crack_walk_col_5", m.dungeon.player_col, 5u);

    /* Warp blocked if destination warp cell has a monster (no teleport, mercy=1) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.room_count = 2u;
    m.dungeon.rooms[1] = m.dungeon.rooms[0];
    m.dungeon.rooms[1].active = 2u;
    m.dungeon.warp_a_room = 1u;
    m.dungeon.warp_b_room = 2u;
    m.dungeon.rooms[0].tiles[3][4] = TILE_WARP;
    m.dungeon.rooms[1].tiles[3][4] = TILE_WARP;
    monster_init_slot(&m, 0u, 6u, 2u, 3u, 4u, rom, false);
    check_eq("warp_blocked_by_dest_monster", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_BLOCKED);
    check_eq("warp_player_stays_room_1", m.dungeon.active_room, 1u);
    check_eq("warp_blocked_sets_mercy", m.combat.room_entry_mercy, 1u);
    /* Clear monster -> warp succeeds AND sets room_entry_mercy=1! */
    m.combat.monsters[0].class_id = 0u;
    check_eq("warp_succeeds_when_dest_clear", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_WARPED);
    check_eq("warp_moved_to_room_2", m.dungeon.active_room, 2u);
    check_eq("warp_sets_room_entry_mercy", m.combat.room_entry_mercy, 1u);
    /* Next turn (B wait) clears room_entry_mercy back to 0! */
    game_turn_step(&m, INPUT_B, &ops);
    check_eq("next_turn_clears_room_entry_mercy", m.combat.room_entry_mercy, 0u);

    /* 7h. B4: Lethal poison on Stairs ($10) kills player on Floor 1 BEFORE descending ($0B46-$0B50)! */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.current_floor = 1u;
    m.dungeon.max_floor = 3u;
    m.dungeon.rooms[0].tiles[3][4] = 0x10u; /* Stairs ($10) */
    m.stats.hp = 1u;
    m.combat.poison_turns = 2u;
    check_eq("stairs_lethal_poison_ev", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_PLAYER_DIED);
    check_eq("stairs_lethal_poison_stays_f1", m.current_floor, 1u);
    check_eq("stairs_lethal_poison_hp_0", m.stats.hp, 0u);
    check_eq("stairs_lethal_poison_gameover", m.dungeon.run_outcome, RUN_GAME_OVER);

    /* 7i. B3: Crumble collapse under waiting player ($0F->$0E on B) propagates WORLD_EVENT_HOLE_FELL
     *     and spawns Floor 2 monsters even when lethal (HP<=4)!
     */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.current_floor = 1u;
    m.dungeon.max_floor = 3u;
    m.dungeon.rooms[0].tiles[3][4] = TILE_CRUMBLED;
    m.stats.hp = 4u;
    check_eq("crumble_wait_lethal_hole_ev", game_turn_step(&m, INPUT_B, &ops), WORLD_EVENT_HOLE_FELL);
    check_eq("crumble_wait_lethal_floor_2", m.current_floor, 2u);
    check_eq("crumble_wait_lethal_gameover", m.dungeon.run_outcome, RUN_GAME_OVER);

    /* 7j. M7b: Lethal poison on Room-to-Room exit kills player in OLD room (room 1) before fading! */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.room_count = 2u;
    m.dungeon.rooms[1] = m.dungeon.rooms[0];
    m.dungeon.rooms[1].active = 2u;
    m.dungeon.rooms[0].grid_row = 1u; m.dungeon.rooms[0].grid_col = 1u;
    m.dungeon.rooms[1].grid_row = 1u; m.dungeon.rooms[1].grid_col = 2u;
    m.dungeon.floor_grid[1u * DUNGEON_GRID_DIM + 1u] = 1u;
    m.dungeon.floor_grid[1u * DUNGEON_GRID_DIM + 2u] = 2u;
    m.dungeon.rooms[0].open_exits = DIR_BIT_EAST;
    m.dungeon.rooms[1].open_exits = DIR_BIT_WEST;
    m.dungeon.rooms[0].tiles[3][9] = TILE_FLOOR;
    m.dungeon.rooms[1].tiles[3][0] = TILE_FLOOR;
    m.dungeon.player_row = 3u;
    m.dungeon.player_col = 9u;
    m.stats.hp = 1u;
    m.combat.poison_turns = 2u;
    check_eq("r2r_lethal_poison_ev", game_turn_step(&m, INPUT_RIGHT, &ops), WORLD_EVENT_PLAYER_DIED);
    check_eq("r2r_lethal_poison_stays_room1", m.dungeon.active_room, 1u);
    check_eq("r2r_lethal_poison_gameover", m.dungeon.run_outcome, RUN_GAME_OVER);
}

/* -------------------------------------------------------------------------
 * 8. Step 3.4.5D Exhaustive Monster Classes (2..27), Footprints, AI Families,
 *    Combat Damage Boundaries (Tables 0..6, Modes 0..3) & Multi-Turn Combat
 * ------------------------------------------------------------------------- */
static void test_step3_4_5d_monsters_and_combat(const DungeonRomSource *rom) {
    GameModel m;
    GameTurnOps ops = make_native_ops(rom);
    uint8_t cls;

    /* 8a. Verify Bank 1 $7931 footprints, $7915 size tiers, and $7899 class init for ALL 26 classes (2..27) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    for (cls = 2u; cls < 28u; cls++) {
        uint8_t rom_fp = cn_rom_u8(rom, 1u, (uint16_t)(0x7931u + cls));
        uint8_t rom_sz = cn_rom_u8(rom, 1u, (uint16_t)(0x7915u + cls));
        check_eq("fp_matches_rom_7931", cn_monster_footprint(cls), rom_fp);
        check_eq("sz_matches_rom_7915", cn_monster_size_tier(cls), rom_sz);

        m.combat.monster_spawn_counter = 7u; /* Next spawn hits &7==0 -> guaranteed drop lookup */
        monster_init_slot(&m, 0u, cls, 1u, 2u, 2u, rom, true);
        if (cls == 7u || cls == 11u || cls == 14u || cls == 18u) {
            check_eq("init_ai_state_1", m.combat.monsters[0].ai_state, 1u);
        } else {
            check_eq("init_ai_state_0", m.combat.monsters[0].ai_state, 0u);
        }
        if (cls == 23u) check_eq("init_cls23_passive", m.combat.monsters[0].flags, 0x20u);
        if (cls == 24u) check_eq("init_cls24_dir_only", m.combat.monsters[0].flags, 0x01u);
        if (cls == 25u) check_eq("init_cls25_extra_hp", m.combat.monsters[0].extra_state, m.combat.monsters[0].hp);
    }

    /* 8b. Chasers (2, 20, 23): target cell BEHIND player (player - facing_delta) ($7C00).
     * Place chaser at (2,4) while player is at (4,4) facing RIGHT:
     *   behind=(4,3) -> chaser MUST step LEFT to (2,3) (ahead=(4,5) would step RIGHT to (2,5)!).
     */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 4u;
    m.dungeon.player_col = 4u;
    m.dungeon.player_facing = FACING_RIGHT; /* Behind player is (4,3)! */
    monster_init_slot(&m, 0u, 2u, 1u, 2u, 4u, rom, false); /* Starts at (2,4) -> steps LEFT to (2,3) */
    monsters_run_turn(&m, rom);
    check_eq("chaser_cls2_moves_left_toward_behind_col", m.combat.monsters[0].col, 3u);
    /* Player at (4,4) facing UP -> behind=(5,4); chaser at (4,2) steps RIGHT, chaser at (3,6) steps LEFT,
     * and chaser at (4,6) facing UP vs DOWN verifies row sign too!
     */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 4u;
    m.dungeon.player_col = 4u;
    m.dungeon.player_facing = FACING_UP; /* Behind player is (5,4)! */
    monster_init_slot(&m, 0u, 20u, 1u, 2u, 4u, rom, false); /* Above player at (2,4) -> moves DOWN to (3,4) */
    monster_init_slot(&m, 1u, 23u, 1u, 4u, 2u, rom, false); /* Left of player at (4,2) -> moves RIGHT to (4,3) */
    monsters_run_turn(&m, rom);
    check_eq("chaser_cls20_moves_down", m.combat.monsters[0].row, 3u);
    check_eq("chaser_cls23_moves_right", m.combat.monsters[1].col, 3u);
    /* Under Cloak, chasers fall back to wall_follow instead of chasing */
    m.combat.active_buff = BUFF_CLOAK;
    m.combat.buff_turns  = 5u;
    m.combat.monsters[0].ai_state = 0u; /* wall-follow starts RIGHT */
    monsters_run_turn(&m, rom);
    check_eq("chaser_cloaked_wall_follows_right", m.combat.monsters[0].col, 5u);

    /* 8c. Wall-follower (3): wall-hug + right-turn + $7C81 re-entry with blocked fallback */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 6u;
    m.dungeon.player_col = 1u;
    monster_init_slot(&m, 0u, 3u, 1u, 1u, 8u, rom, false); /* Top-right corner, dir=0 (RIGHT blocked, UP blocked -> turns) */
    monsters_run_turn(&m, rom);
    check_true("wall_follow_sets_hug_bit", (m.combat.monsters[0].ai_state & 0x80u) != 0u);
    /* Force bit7|bit5 right-turn-open + straight-blocked ($7C81 re-entry) */
    m.combat.monsters[0].row = 1u;
    m.combat.monsters[0].col = 8u;
    m.combat.monsters[0].ai_state = 0xA0u; /* dir=0 (RIGHT blocked), right_dir=3 (DOWN open), bit5=1 */
    monsters_run_turn(&m, rom);
    /* $7C81 clears to dir=0, RIGHT blocked -> sets bit7, dir=1 (UP blocked), stays with ai_state=0x81 */
    check_eq("wall_follow_bit5_reentry_state", m.combat.monsters[0].ai_state, 0x81u);

    /* 8d. Stationary (4, 21): never move across 3 turns, attack when adjacent */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 6u;
    m.dungeon.player_col = 1u;
    monster_init_slot(&m, 0u, 4u,  1u, 2u, 2u, rom, false);
    monster_init_slot(&m, 1u, 21u, 1u, 2u, 4u, rom, false);
    for (uint8_t t = 0u; t < 3u; t++) monsters_run_turn(&m, rom);
    check_eq("cls4_stationary_r", m.combat.monsters[0].row, 2u);
    check_eq("cls4_stationary_c", m.combat.monsters[0].col, 2u);
    check_eq("cls21_stationary_r", m.combat.monsters[1].row, 2u);
    check_eq("cls21_stationary_c", m.combat.monsters[1].col, 4u);

    /* 8e. Charger (5): in-room LOS lock & charge OVER hazards ($7CE6), off-room 8-step wander ($7A9B) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 3u;
    m.dungeon.player_col = 7u;
    m.dungeon.rooms[0].tiles[3][3] = TILE_HOLE; /* Hazard in charge path — charger ignores! */
    monster_init_slot(&m, 0u, 5u, 1u, 3u, 2u, rom, false);
    monsters_run_turn(&m, rom); /* Locks onto player's row -> 0x80 (RIGHT) */
    check_eq("charger_locks_right", m.combat.monsters[0].ai_state, 0x80u);
    check_eq("charger_holds_on_lock_turn", m.combat.monsters[0].col, 2u);
    monsters_run_turn(&m, rom); /* Charges RIGHT over TILE_HOLE at (3,3)! */
    check_eq("charger_steps_over_hole", m.combat.monsters[0].col, 3u);
    /* Off-room wander follows exact $7A9B {R, U, L, D, D, L, U, R} */
    m.dungeon.room_count = 2u;
    m.dungeon.rooms[1] = m.dungeon.rooms[0];
    m.dungeon.rooms[1].active = 2u;
    monster_init_slot(&m, 1u, 5u, 2u, 3u, 4u, rom, false); /* Room 2, ai_state=0 -> inc -> idx 1 = UP! */
    monsters_run_turn(&m, rom);
    check_eq("charger_offroom_step1_up", m.combat.monsters[1].row, 2u);
    monsters_run_turn(&m, rom); /* idx 2 = LEFT -> (2,3) */
    check_eq("charger_offroom_step2_left", m.combat.monsters[1].col, 3u);

    /* 8f. Skittish (8): stationary when dist >= 3, flees UP->LEFT->DOWN->RIGHT when dist < 3 */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 4u;
    m.dungeon.player_col = 4u;
    monster_init_slot(&m, 0u, 8u, 1u, 1u, 4u, rom, false); /* dist=3 -> holds */
    monsters_run_turn(&m, rom);
    check_eq("skittish_dist3_holds", m.combat.monsters[0].row, 1u);
    m.combat.monsters[0].row = 3u;
    m.combat.monsters[0].col = 5u; /* dist=2 -> UP to (2,5) gives dist=3! */
    monsters_run_turn(&m, rom);
    check_eq("skittish_dist2_flees_up", m.combat.monsters[0].row, 2u);

    /* 8g. Diagonal billiard mover (10): DL/DR/UR/UL + wall bounce + corner bounce ($7E26-$7E96) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 1u;
    m.dungeon.player_col = 8u;
    monster_init_slot(&m, 0u, 10u, 1u, 5u, 2u, rom, false); /* ai_state=0 -> DL (+1,-1) to (6,1) */
    monsters_run_turn(&m, rom);
    check_eq("diag_step1_dl_r", m.combat.monsters[0].row, 6u);
    check_eq("diag_step1_dl_c", m.combat.monsters[0].col, 1u);
    /* At bottom-left corner (6,1), LEFT blocked AND DOWN blocked -> CARD1 (LEFT) blocked -> inc -> DR blocked -> inc -> UR (-1,+1) to (5,2)! */
    monsters_run_turn(&m, rom);
    check_eq("diag_corner_bounces_ur_r", m.combat.monsters[0].row, 5u);
    check_eq("diag_corner_bounces_ur_c", m.combat.monsters[0].col, 2u);

    /* 8h. Class 24 directional-only attacker ($7DD4 + $4870 + $7E07) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 3u;
    m.dungeon.player_col = 3u; /* LEFT of class 24 at (3,4) while class 24 faces RIGHT (ai_state=0)! */
    monster_init_slot(&m, 0u, 24u, 1u, 3u, 4u, rom, false);
    check_true("cls24_ignores_player_behind", !monsters_run_turn(&m, rom));
    check_eq("cls24_moved_right_to_5", m.combat.monsters[0].col, 5u);
    /* Put player in FRONT (RIGHT) at (3,6) -> class 24 attacks! */
    m.dungeon.player_col = 6u;
    m.rng_state = 0x0001u;
    check_true("cls24_attacks_player_ahead", monsters_run_turn(&m, rom));
    /* Put wall at (3,6) -> class 24 reverses & toggles anim_state ^= 1 */
    m.dungeon.player_row = 6u; m.dungeon.player_col = 1u;
    m.dungeon.rooms[0].tiles[3][6] = 0x01u;
    {
        uint8_t prev_anim = m.combat.monsters[0].anim_state;
        monsters_run_turn(&m, rom);
        check_eq("cls24_reverse_toggles_anim", m.combat.monsters[0].anim_state, (uint8_t)(prev_anim ^ 1u));
        check_eq("cls24_reverses_left_to_4", m.combat.monsters[0].col, 4u);
    }

    /* 8i. Multi-tile footprints (1x2: 9,18,26; 2x1: 11,13; 2x2: 12,14,15,16,17,27), lava-only (13),
     *     hazard-avoid (12/15/16/17) vs hazard-ignore (14-reverse/22/26/27), Minotaur (19), Mimic wake (25)
     */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 6u;
    m.dungeon.player_col = 8u;
    /* Class 13 (2x1 lava-dweller): moves ONLY onto lava! */
    m.dungeon.rooms[0].tiles[2][2] = TILE_LAVA_A;
    m.dungeon.rooms[0].tiles[3][2] = TILE_LAVA_A;
    m.dungeon.rooms[0].tiles[4][2] = TILE_LAVA_A;
    monster_init_slot(&m, 0u, 13u, 1u, 2u, 2u, rom, false); /* ai_state=0 -> dec -> 3 (DOWN): (4,2) is lava -> moves to (3,2)! */
    monsters_run_turn(&m, rom);
    check_eq("cls13_lava_dweller_steps_down_to_r3", m.combat.monsters[0].row, 3u);
    monsters_run_turn(&m, rom); /* dec -> 2 (LEFT): (3,1),(4,1) are floor -> blocked! */
    check_eq("cls13_blocked_by_non_lava", m.combat.monsters[0].col, 2u);

    /* Class 12 (2x2 avoids hole) vs Class 27 (2x2 ignores hole) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 6u; m.dungeon.player_col = 8u;
    m.dungeon.rooms[0].tiles[2][2] = TILE_HOLE;
    m.dungeon.rooms[0].tiles[2][5] = TILE_HOLE;
    monster_init_slot(&m, 0u, 12u, 1u, 3u, 2u, rom, false); /* ai_state 0->1 (UP) hits hole at (2,2) -> blocked */
    monster_init_slot(&m, 1u, 27u, 1u, 3u, 5u, rom, false); /* ai_state 0->1 (UP) ignores hole at (2,5) -> moves to (2,5)! */
    monsters_run_turn(&m, rom);
    check_eq("cls12_avoids_hole_stays_r3", m.combat.monsters[0].row, 3u);
    check_eq("cls27_ignores_hole_moves_r2", m.combat.monsters[1].row, 2u);

    /* Class 22 (1x1 oscillator ignores hole) & Class 26 (1x2 8-step figure ignores hole) & Class 19 Minotaur */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 6u; m.dungeon.player_col = 8u;
    m.dungeon.rooms[0].tiles[2][3] = TILE_HOLE;
    m.dungeon.rooms[0].tiles[4][4] = TILE_HOLE;
    monster_init_slot(&m, 0u, 22u, 1u, 2u, 2u, rom, false); /* idx 1 -> RIGHT (+1) onto hole (2,3) */
    monster_init_slot(&m, 1u, 26u, 1u, 4u, 2u, rom, false); /* idx 1 -> RIGHT (+1) leading cell (4,4) is hole -> moves to (4,3) */
    monster_init_slot(&m, 2u, 19u, 1u, 4u, 6u, rom, false); /* idx 1 -> UP (-1) to (3,6) */
    monsters_run_turn(&m, rom);
    check_eq("cls22_ignores_hole_to_c3", m.combat.monsters[0].col, 3u);
    check_eq("cls26_ignores_hole_to_c3", m.combat.monsters[1].col, 3u);
    check_eq("cls19_minotaur_moves_up_to_r3", m.combat.monsters[2].row, 3u);

    /* Mimic (25) wakes (anim_state 6->4, anim_mask 0->1) EVEN WHEN retaliating immediately! */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.player_row = 4u; m.dungeon.player_col = 4u;
    monster_init_slot(&m, 0u, 25u, 1u, 3u, 4u, rom, false);
    combat_damage_monster_slot(&m, 0u, 1u, false, rom);
    m.rng_state = 0x0001u;
    check_true("mimic_retaliates_on_wake", monsters_run_turn(&m, rom));
    check_eq("mimic_anim_state_4_after_retaliate", m.combat.monsters[0].anim_state, 4u);
    check_eq("mimic_anim_mask_1_after_retaliate", m.combat.monsters[0].anim_mask, 1u);
    /* Now stepping away & back adjacent auto-targets the woken Mimic! */
    m.dungeon.player_row = 5u;
    check_eq("woken_mimic_now_auto_targeted", game_turn_step(&m, INPUT_UP, &ops), WORLD_EVENT_TARGET_SELECTED);
    check_eq("woken_mimic_substate_target", m.combat.substate, SUBSTATE_TARGET_ADJ);

    /* 8j. Combat damage boundaries: 2*atk == def (base=0), 2*atk < def (base=1), mode 2 fixed dmg,
     *     tables 0..6, Change on classes 26 & 27, multi-tile drops ($5F62), death light effects ($5F96)
     */
    setup_arena(&m, QUEST_MONSTER, 1u);
    /* 2*atk == def -> base=0 -> 0 damage across ALL 16 table-0 rolls (all mode 1)! */
    m.stats.attack = 4u;
    monster_init_slot(&m, 0u, 6u, 1u, 3u, 5u, rom, false);
    m.combat.monsters[0].defense = 8u; /* 2*4 == 8 */
    {
        uint16_t s;
        bool all_zero = true;
        for (s = 0u; s < 64u; s++) {
            m.rng_state = s;
            if (combat_calculate_damage(&m, true, 0u, rom) != 0u) all_zero = false;
        }
        check_true("2atk_eq_def_always_0", all_zero);
    }
    /* 2*atk < def -> base=1 -> damage is 1 ONLY on scale==31 (rolls 0,1 in table 0), 0 otherwise! */
    m.combat.monsters[0].defense = 9u; /* 2*4 < 9 */
    {
        uint16_t s;
        bool saw_0 = false, saw_1 = false, saw_gt1 = false;
        for (s = 0u; s < 64u; s++) {
            m.rng_state = s;
            uint8_t d = combat_calculate_damage(&m, true, 0u, rom);
            if (d == 0u) saw_0 = true;
            else if (d == 1u) saw_1 = true;
            else saw_gt1 = true;
        }
        check_true("2atk_lt_def_only_0_or_1", saw_0 && saw_1 && !saw_gt1);
    }
    /* Mode 2 fixed damage: table 6 (class 2) deals fixed 2 even when player DEF is high (e.g. 50)! */
    m.stats.defense = 50u;
    monster_init_slot(&m, 0u, 2u, 1u, 3u, 5u, rom, false); /* combat_table = 6 (has 2:2 entries!) */
    {
        uint16_t s;
        bool saw_2 = false;
        for (s = 0u; s < 64u; s++) {
            m.rng_state = s;
            if (combat_calculate_damage(&m, false, 0u, rom) == 2u) saw_2 = true;
        }
        check_true("table6_mode2_fixed_2_ignores_def50", saw_2);
    }
    /* Change ($13) on classes 26 & 27 reads $5F7C[26..27]==1 -> replace_class_b! */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.combat.replace_class_a = 3u;
    m.combat.replace_class_b = 22u;
    monster_init_slot(&m, 0u, 26u, 1u, 2u, 2u, rom, false);
    monster_init_slot(&m, 1u, 27u, 1u, 4u, 4u, rom, false);
    check_eq("change_cls26_27_count_2", monsters_change_in_active_room(&m, rom), 2u);
    check_eq("change_cls26_to_rep_b", m.combat.monsters[0].class_id, 22u);
    check_eq("change_cls27_to_rep_b", m.combat.monsters[1].class_id, 22u);

    /* Death drop pattern 3 (class 12, 2x2) drops across all 4 cells; fx=1 (cls 16) lights dark room; fx=2 (cls 8) re-darkens */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.is_dark_floor = 1u;
    for (uint8_t r = 0u; r < DUNGEON_ROOM_ROWS; r++) m.dungeon.rooms[0].dark_rows[r] = 0x03FFu;
    monster_init_slot(&m, 0u, 16u, 1u, 2u, 2u, rom, false); /* cls 16: pat=3, drop=0x11, fx=1 (illuminate) */
    check_true("kill_cls16_drops_and_lights", combat_damage_monster_slot(&m, 0u, 99u, true, rom));
    check_eq("cls16_fx1_illuminates_room", m.dungeon.rooms[0].dark_rows[0], 0u);
    check_true("cls16_pat3_drops_at_2_2", (m.dungeon.rooms[0].tiles[2][2] & DUNGEON_OVERLAY_FLAG) != 0u);
    check_true("cls16_pat3_drops_at_3_3", (m.dungeon.rooms[0].tiles[3][3] & DUNGEON_OVERLAY_FLAG) != 0u);
    monster_init_slot(&m, 1u, 8u, 1u, 5u, 6u, rom, false); /* cls 8: fx=2 (darkens all 80 tiles including player row, even on lit floors!) */
    check_true("kill_cls8_redarkens", combat_damage_monster_slot(&m, 1u, 99u, true, rom));
    check_eq("cls8_fx2_redarkens_row0", m.dungeon.rooms[0].dark_rows[0], 0x03FFu);
    check_eq("cls8_fx2_redarkens_player_row", m.dungeon.rooms[0].dark_rows[3], 0x03FFu);
    /* Verify fx=2 ALSO darkens a lit floor (is_dark_floor == 0) matching Bank 1 $5ADC */
    m.dungeon.is_dark_floor = 0u;
    for (uint8_t r = 0u; r < DUNGEON_ROOM_ROWS; r++) m.dungeon.rooms[0].dark_rows[r] = 0u;
    monster_init_slot(&m, 1u, 8u, 1u, 5u, 6u, rom, false);
    check_true("kill_cls8_on_lit_floor", combat_damage_monster_slot(&m, 1u, 99u, true, rom));
    check_eq("cls8_fx2_darkens_lit_floor", m.dungeon.rooms[0].dark_rows[0], 0x03FFu);
}

/* -------------------------------------------------------------------------
 * 9. Step 3.4.5E: Two-Stage Item Menu, All-31-ID Dispatch, Flight Hazards,
 *    Crumble Collapse ($1F->$0F->$0E/$1E), Fairy Side Effects & Orb Re-Lock
 * ------------------------------------------------------------------------- */
static void test_step3_4_5e_items_and_world(const DungeonRomSource *rom) {
    GameModel m;
    GameTurnOps ops = make_native_ops(rom);

    /* 9a. Empty inventory forces ITEM_ACTION_CLOSE (2); L/R stay Close; A closes */
    setup_arena(&m, QUEST_MONSTER, 1u);
    game_turn_step(&m, INPUT_A, &ops);
    check_eq("e_empty_menu_sub", m.combat.substate, SUBSTATE_ITEM_MENU);
    check_eq("e_empty_menu_close", m.combat.item_menu_action, ITEM_ACTION_CLOSE);
    game_turn_step(&m, INPUT_LEFT, &ops);
    check_eq("e_empty_menu_left_locked", m.combat.item_menu_action, ITEM_ACTION_CLOSE);
    game_turn_step(&m, INPUT_A, &ops);
    check_eq("e_empty_menu_a_closes", m.combat.substate, SUBSTATE_EXPLORE);

    /* 9b. Two-stage Item Menu: Use/Drop/Close wrap, 2x4 slot grid, B returns to action menu,
     *     no-op items stay in slot grid, Drop Sword opens POPUP_STAT ($C125=$0E) & recalcs!
     */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.inventory[0] = ITEM_HEAL;
    m.inventory[1] = ITEM_SWORD_2;
    m.inventory[2] = ITEM_UNUSED_F;
    m.inventory[3] = ITEM_ORB;
    m.inventory[4] = ITEM_CLOAK;
    inv_recalc_equipment(&m);
    m.stats.hp = 5u;

    game_turn_step(&m, INPUT_A, &ops); /* Open menu ($C125=2, Use) */
    check_eq("e_menu_action_use", m.combat.item_menu_action, ITEM_ACTION_USE);
    game_turn_step(&m, INPUT_RIGHT, &ops); /* Drop (1) */
    check_eq("e_menu_action_drop", m.combat.item_menu_action, ITEM_ACTION_DROP);
    game_turn_step(&m, INPUT_RIGHT, &ops); /* Close (2) */
    check_eq("e_menu_action_close", m.combat.item_menu_action, ITEM_ACTION_CLOSE);
    game_turn_step(&m, INPUT_RIGHT, &ops); /* Wraps to Use (0) */
    check_eq("e_menu_action_wrap_use", m.combat.item_menu_action, ITEM_ACTION_USE);
    game_turn_step(&m, INPUT_A, &ops); /* Enter 2x4 slot grid ($C125=3) */
    check_eq("e_slot_grid_sub", m.combat.substate, SUBSTATE_ITEM_SLOT);
    check_eq("e_slot_grid_start_0", m.combat.item_menu_cursor, 0u);
    game_turn_step(&m, INPUT_DOWN, &ops); /* Row 1 col 0 -> slot 4 (Cloak) */
    check_eq("e_slot_grid_down_4", m.combat.item_menu_cursor, 4u);
    game_turn_step(&m, INPUT_RIGHT, &ops); /* Row 1 slots 5..7 empty -> stays slot 4 */
    check_eq("e_slot_grid_row1_wrap_4", m.combat.item_menu_cursor, 4u);
    game_turn_step(&m, INPUT_UP, &ops); /* Back to slot 0 */
    game_turn_step(&m, INPUT_RIGHT, &ops); /* Slot 1 (Sword_2, passive no-op on Use!) */
    game_turn_step(&m, INPUT_A, &ops); /* No-op -> stays in SUBSTATE_ITEM_SLOT! */
    check_eq("e_noop_sword_stays_slot", m.combat.substate, SUBSTATE_ITEM_SLOT);
    game_turn_step(&m, INPUT_B, &ops); /* B returns to Action Menu ($C125=2) */
    check_eq("e_slot_b_back_menu", m.combat.substate, SUBSTATE_ITEM_MENU);

    /* Drop Sword_2 (slot 1) -> POPUP_STAT ($C125=$0E) & sword_bonus drops 2 -> 0 */
    game_turn_step(&m, INPUT_RIGHT, &ops); /* Drop (1) */
    game_turn_step(&m, INPUT_A, &ops); /* Slot grid */
    game_turn_step(&m, INPUT_RIGHT, &ops); /* Slot 1 = Sword_2 */
    check_eq("e_drop_sword_ev", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_ITEM_DROPPED);
    check_eq("e_drop_sword_stat_popup", m.combat.substate, SUBSTATE_POPUP);
    check_eq("e_drop_sword_popup_stat", m.combat.popup_kind, POPUP_STAT);
    check_eq("e_drop_sword_bonus_0", m.combat.sword_bonus, 0u);
    check_eq("e_drop_sword_slot1_hole", m.inventory[1], ITEM_NONE);
    game_turn_step(&m, INPUT_A, &ops); /* Dismiss stat popup -> EXPLORE */
    check_eq("e_drop_sword_explore", m.combat.substate, SUBSTATE_EXPLORE);

    /* 9c. Flight ($0C) onto Lava (instant death), Hole (4 HP + descend), Crumble ($1F->$0F) */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.rooms[0].tiles[3][5] = TILE_LAVA_A;
    m.inventory[0] = ITEM_FLIGHT;
    game_turn_step(&m, INPUT_A, &ops); /* menu */
    game_turn_step(&m, INPUT_A, &ops); /* slot */
    game_turn_step(&m, INPUT_A, &ops); /* aim */
    game_turn_step(&m, INPUT_RIGHT, &ops);
    game_turn_step(&m, INPUT_A, &ops); /* land on Lava -> Game Over! */
    check_eq("e_flight_lava_hp_0", m.stats.hp, 0u);
    check_eq("e_flight_lava_gameover", m.dungeon.run_outcome, RUN_GAME_OVER);

    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.rooms[0].tiles[3][5] = TILE_HOLE;
    m.inventory[0] = ITEM_FLIGHT;
    game_turn_step(&m, INPUT_A, &ops);
    game_turn_step(&m, INPUT_A, &ops);
    game_turn_step(&m, INPUT_A, &ops);
    game_turn_step(&m, INPUT_RIGHT, &ops);
    game_turn_step(&m, INPUT_A, &ops); /* land on Hole -> 4 HP + floor 2! */
    check_eq("e_flight_hole_hp_6", m.stats.hp, 6u);
    check_eq("e_flight_hole_floor_2", m.current_floor, 2u);

    /* 9d. Crumble collapse ($1F -> $0F -> $0E/$1E) on step-off AND stay-on-tile fall */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.rooms[0].tiles[3][5] = TILE_CRUMBLE;
    game_turn_step(&m, INPUT_RIGHT, &ops); /* Step onto $1F -> becomes $0F */
    check_eq("e_crumble_step1_0f", m.dungeon.rooms[0].tiles[3][5], TILE_CRUMBLED);
    game_turn_step(&m, INPUT_RIGHT, &ops); /* Step off -> $0F collapses to $0E */
    check_eq("e_crumble_step2_0e", m.dungeon.rooms[0].tiles[3][5], TILE_HOLE);

    setup_arena(&m, QUEST_MONSTER, 1u);
    m.dungeon.rooms[0].tiles[3][5] = TILE_CRUMBLE;
    game_turn_step(&m, INPUT_RIGHT, &ops); /* Step onto $1F -> $0F */
    game_turn_step(&m, INPUT_B, &ops);     /* Wait on $0F -> collapses under feet -> falls to floor 2! */
    check_eq("e_crumble_stay_hp_6", m.stats.hp, 6u);
    check_eq("e_crumble_stay_floor_2", m.current_floor, 2u);

    /* 9e. Orb Quest live-count Exit Door re-lock when dropping Orb below target */
    setup_arena(&m, QUEST_ORB, 1u);
    m.quest.quest_target = 2u;
    m.inventory[0] = ITEM_ORB;
    m.inventory[1] = ITEM_ORB;
    inv_recalc_equipment(&m);
    check_true("e_orb_quest_complete", combat_check_quest_complete(&m, rom));
    m.dungeon.rooms[0].tiles[3][4] = TILE_EXIT_DOOR;
    /* Drop 1 Orb -> quest_progress drops 2 -> 1 (< target 2) -> Exit Door RE-LOCKS! */
    m.dungeon.rooms[0].tiles[3][5] = TILE_FLOOR;
    game_turn_step(&m, INPUT_RIGHT, &ops);
    check_eq("e_drop_orb_ok", item_drop_slot(&m, 0u), WORLD_EVENT_ITEM_DROPPED);
    check_eq("e_orb_prog_1", m.dungeon.quest_progress, 1u);
    game_turn_step(&m, INPUT_LEFT, &ops); /* Back onto Exit Door */
    game_turn_step(&m, INPUT_A, &ops);    /* Must NOT clear; opens Item Menu ($C125=2)! */
    check_eq("e_orb_exit_relocked_active", m.dungeon.run_outcome, RUN_ACTIVE);
    check_eq("e_orb_exit_relocked_menu", m.combat.substate, SUBSTATE_ITEM_MENU);

    /* 9f. Fairy Rescue end-to-end via game_turn_step clears ONLY active-room monsters + cures poison */
    setup_arena(&m, QUEST_FAIRY, 1u);
    m.dungeon.room_count = 2u;
    m.dungeon.rooms[1] = m.dungeon.rooms[0];
    m.dungeon.rooms[1].active = 2u;
    m.dungeon.rooms[0].tiles[3][5] = TILE_FAIRY_CAGE;
    m.combat.fairy_cage_under_tile = TILE_FLOOR;
    m.combat.poison_turns = 5u;
    m.inventory[0] = ITEM_KEY;
    monster_init_slot(&m, 0u, 6u, 1u, 1u, 1u, rom, false); /* Room 1 Crab -> cleared! */
    monster_init_slot(&m, 1u, 6u, 2u, 1u, 1u, rom, false); /* Room 2 Crab -> untouched! */
    game_turn_step(&m, INPUT_A, &ops); /* Menu */
    game_turn_step(&m, INPUT_A, &ops); /* Slot */
    game_turn_step(&m, INPUT_A, &ops); /* Key -> ADJ_ITEM */
    game_turn_step(&m, INPUT_A, &ops); /* Confirm unlock */
    check_eq("e_fairy_rm1_mon_cleared", m.combat.monsters[0].class_id, 0u);
    check_eq("e_fairy_rm2_mon_kept", m.combat.monsters[1].class_id, 6u);
    check_eq("e_fairy_poison_cured", m.combat.poison_turns, 0u);
    check_eq("e_fairy_prog_1", m.dungeon.quest_progress, 1u);

    /* 9g. Overlay table parity with ASM Call_001_4f0e ($D500..$D57F, 128 slots 0..127):
     *     (i) When slots 0..62 (63 slots) are occupied, 64th drop succeeds into slot 63!
     *     (ii) When all 128 slots (0..127) are occupied, 129th drop rejects cleanly without
     *          corrupting inventory or floor tile.
     */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.inventory[0] = ITEM_HEAL;
    for (uint8_t s = 0u; s < 63u; s++) {
        m.dungeon.overlay_item[s] = ITEM_GOLD_A;
    }
    m.dungeon.overlay_count = 63u;
    check_eq("g_drop_64th_overlay_succeeds", item_drop_slot(&m, 0u), WORLD_EVENT_ITEM_DROPPED);
    check_eq("g_drop_64th_overlay_slot63", m.dungeon.overlay_item[63], ITEM_HEAL);
    check_eq("g_drop_64th_overlay_tile", m.dungeon.rooms[0].tiles[3][4], (uint8_t)(DUNGEON_OVERLAY_FLAG | 63u));

    setup_arena(&m, QUEST_MONSTER, 1u);
    m.inventory[0] = ITEM_HEAL;
    for (uint8_t s = 0u; s < DUNGEON_MAX_OVERLAYS; s++) {
        m.dungeon.overlay_item[s] = ITEM_GOLD_A;
    }
    m.dungeon.overlay_count = DUNGEON_MAX_OVERLAYS;
    check_eq("g_drop_full_overlay_rejects", item_drop_slot(&m, 0u), WORLD_EVENT_NONE);
    check_eq("g_drop_full_overlay_keeps_item", m.inventory[0], ITEM_HEAL);
    check_eq("g_drop_full_overlay_tile_intact", m.dungeon.rooms[0].tiles[3][4], TILE_FLOOR);

    /* 9h. Step 3.4.5G: Gold-B ($11) pickup immediately marks quest_complete & spawns Exit Door
     *     while entering POPUP_GOLD (matching ASM Bank 0 $371A -> Bank 1 $50DF -> $5B57).
     */
    setup_arena(&m, QUEST_GOLD, 1u);
    m.quest.quest_target = 1u;
    m.dungeon.exit_room = 1u;
    m.dungeon.rooms[0].template_id = 0u;
    m.dungeon.overlay_item[10] = ITEM_GOLD_B;
    m.dungeon.overlay_under_tile[10] = TILE_FLOOR;
    m.dungeon.rooms[0].tiles[3][4] = (uint8_t)(DUNGEON_OVERLAY_FLAG | 10u);
    check_eq("g_gold_b_begin_ev", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_GOLD_PICKED_UP);
    check_eq("g_gold_b_popup_gold", m.combat.substate, SUBSTATE_POPUP);
    check_eq("g_gold_b_popup_kind", m.combat.popup_kind, POPUP_PICKUP_GOLD);
    check_eq("g_gold_b_immediate_complete", m.dungeon.quest_complete, 1u);

    /* 9i. Dual-Parity Regression: Orb ($07) pickup in Quest 3 immediately marks
     *     quest_complete & spawns Exit Door while entering POPUP_ITEM (matching
     *     ASM Bank 1 $503F -> $5068 Call_001_50a2 -> $0B28/$5D30).
     */
    setup_arena(&m, QUEST_ORB, 1u);
    m.quest.quest_target = 1u;
    m.dungeon.exit_room = 1u;
    m.dungeon.rooms[0].template_id = 0u;
    m.dungeon.overlay_item[11] = ITEM_ORB;
    m.dungeon.overlay_under_tile[11] = TILE_FLOOR;
    m.dungeon.rooms[0].tiles[3][4] = (uint8_t)(DUNGEON_OVERLAY_FLAG | 11u);
    check_eq("dp_orb_begin_ev", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_ITEM_PICKED_UP);
    check_eq("dp_orb_popup_item", m.combat.substate, SUBSTATE_POPUP);
    check_eq("dp_orb_popup_kind", m.combat.popup_kind, POPUP_PICKUP_ITEM);
    check_eq("dp_orb_prog_1", m.dungeon.quest_progress, 1u);
    check_eq("dp_orb_immediate_complete", m.dungeon.quest_complete, 1u);

    /* 9j. Dual-Parity Regression (seed 0x0421 step 65): slaying the final target monster
     *     and dying to another monster's retaliation on the same turn must enter GAME_OVER
     *     with quest_complete == 0 (matching ASM $0B28/$0B33 check order).
     */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.quest.quest_target = 3u;
    m.dungeon.quest_progress = 2u;
    m.dungeon.exit_room = 1u;
    m.dungeon.rooms[0].template_id = 0u;
    m.stats.hp = 1u;
    m.stats.attack = 20u;
    m.stats.defense = 1u;
    monster_init_slot(&m, 0u, 6u, 1u, 3u, 5u, rom, false); /* 1-HP target RIGHT of player (3,4) */
    m.combat.monsters[0].hp = 1u;
    monster_init_slot(&m, 1u, 2u, 1u, 3u, 3u, rom, false); /* Lethal retaliator LEFT of player (3,4) */
    m.combat.monsters[1].attack = 30u;
    m.rng_state = 0x0001u;
    game_turn_step(&m, INPUT_RIGHT, &ops); /* Enter TARGET_ADJ on slot 0 */
    game_turn_step(&m, INPUT_A, &ops);     /* Slay monster 3/3, then die to slot 1 retaliation */
    check_eq("dp_sim_kill_death_prog_3", m.dungeon.quest_progress, 3u);
    check_eq("dp_sim_kill_death_gameover", m.dungeon.run_outcome, RUN_GAME_OVER);
    check_eq("dp_sim_kill_death_complete_0", m.dungeon.quest_complete, 0u);

    /* 9k. Dual-Parity AI Regression (seed 0x1991 Q1 L1 step 56): pressing A on
     *     Exit Door ($11, $C10A=3) runs Bank 0 $33AE-$33C5 + $0B46-$0B4D poison
     *     tick BEFORE $0B50 -> $0BD4 Quest Clear (and without ticking buff_turns):
     *       (a) poison_turns=1 clears cleanly with poison_turns=0, room_entry_mercy=0,
     *           HP unchanged, buff_turns preserved.
     *       (b) poison_turns=3 with HP=5 takes 1 poison damage (HP=4, poison=2) then clears.
     *       (c) poison_turns=3 with HP=1 dies to poison -> RUN_GAME_OVER preempts clear!
     */
    setup_arena(&m, QUEST_MONSTER, 1u);
    m.quest.quest_target = 3u;
    m.dungeon.quest_progress = 3u;
    m.dungeon.quest_complete = 1u;
    m.dungeon.rooms[0].tiles[3][4] = TILE_EXIT_DOOR;
    m.stats.hp = 5u;
    m.combat.poison_turns = 1u;
    m.combat.room_entry_mercy = 1u;
    m.combat.active_buff = BUFF_ATTACK;
    m.combat.buff_turns = 4u;
    check_eq("dp_exit_pois1_ev", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_QUEST_CLEARED);
    check_eq("dp_exit_pois1_cleared", m.dungeon.run_outcome, RUN_CLEARED);
    check_eq("dp_exit_pois1_turns0", m.combat.poison_turns, 0u);
    check_eq("dp_exit_pois1_mercy0", m.combat.room_entry_mercy, 0u);
    check_eq("dp_exit_pois1_hp5", m.stats.hp, 5u);
    check_eq("dp_exit_pois1_buff4", m.combat.buff_turns, 4u);

    setup_arena(&m, QUEST_MONSTER, 1u);
    m.quest.quest_target = 3u;
    m.dungeon.quest_progress = 3u;
    m.dungeon.quest_complete = 1u;
    m.dungeon.rooms[0].tiles[3][4] = TILE_EXIT_DOOR;
    m.stats.hp = 5u;
    m.combat.poison_turns = 3u;
    check_eq("dp_exit_pois3_ev", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_QUEST_CLEARED);
    check_eq("dp_exit_pois3_cleared", m.dungeon.run_outcome, RUN_CLEARED);
    check_eq("dp_exit_pois3_turns2", m.combat.poison_turns, 2u);
    check_eq("dp_exit_pois3_hp4", m.stats.hp, 4u);

    setup_arena(&m, QUEST_MONSTER, 1u);
    m.quest.quest_target = 3u;
    m.dungeon.quest_progress = 3u;
    m.dungeon.quest_complete = 1u;
    m.dungeon.rooms[0].tiles[3][4] = TILE_EXIT_DOOR;
    m.stats.hp = 1u;
    m.combat.poison_turns = 3u;
    check_eq("dp_exit_pois_lethal_ev", game_turn_step(&m, INPUT_A, &ops), WORLD_EVENT_PLAYER_DIED);
    check_eq("dp_exit_pois_lethal_over", m.dungeon.run_outcome, RUN_GAME_OVER);
    check_eq("dp_exit_pois_lethal_hp0", m.stats.hp, 0u);
    check_eq("dp_exit_pois_lethal_no_unlock", m.quest.unlocked_level[0], 1u);

    /* 9l. Dual-Parity AI Visual Regression (seed 0x1991 Q4 L1 step 48): confirming
     *     or cancelling AIM_CURSOR (Fire/Faigaa/Flight/Boulder) or ADJ_ITEM (Stairs/Key)
     *     must set VIEW_DIRTY_HUD so dungeon_view_sync redraws the center HUD icon
     *     from the aimed item ($AC..$AF) back to the normal hero icon ($8E..$91).
     */
    {
        ItemEffectResult res;
        setup_arena(&m, QUEST_FAIRY, 1u);
        monster_init_slot(&m, 0u, 6u, 1u, 3u, 5u, rom, false);
        inv_add(&m, ITEM_FIRE);
        item_use_slot(&m, 0u, rom, &res);
        check_eq("dp_fire_aim_sub", m.combat.substate, SUBSTATE_AIM_CURSOR);
        m.dungeon.view_dirty = VIEW_DIRTY_NONE;
        item_step_aim_cursor(&m, INPUT_RIGHT, rom, &res);
        item_step_aim_cursor(&m, INPUT_A, rom, &res);
        check_eq("dp_fire_aim_confirm_hud_dirty", (m.dungeon.view_dirty & VIEW_DIRTY_HUD) != 0u, 1u);

        setup_arena(&m, QUEST_FAIRY, 1u);
        inv_add(&m, ITEM_FIRE);
        item_use_slot(&m, 0u, rom, &res);
        m.dungeon.view_dirty = VIEW_DIRTY_NONE;
        item_step_aim_cursor(&m, INPUT_B, rom, &res);
        check_eq("dp_fire_aim_cancel_hud_dirty", (m.dungeon.view_dirty & VIEW_DIRTY_HUD) != 0u, 1u);

        setup_arena(&m, QUEST_FAIRY, 1u);
        inv_add(&m, ITEM_STAIRS);
        item_use_slot(&m, 0u, rom, &res);
        m.dungeon.view_dirty = VIEW_DIRTY_NONE;
        item_step_adj_item(&m, INPUT_B, &res);
        check_eq("dp_stairs_adj_cancel_hud_dirty", (m.dungeon.view_dirty & VIEW_DIRTY_HUD) != 0u, 1u);

        /* 9m. Dual-Parity AI Regression (seed 0x0421 Q4 L1 step 66): Fairy Cage
         *     rescue from above (FACING_DOWN) runs 151f (450 deg, Bank 1 $4308=$97)
         *     so hero ends facing FACING_RIGHT (0), whereas R/L/U preserve facing!
         */
        {
            static const int8_t DR[4] = { 0, 0, -1, 1 };
            static const int8_t DC[4] = { 1, -1, 0, 0 };
            static const uint8_t EXPECT_FACE[4] = { FACING_RIGHT, FACING_LEFT, FACING_UP, FACING_RIGHT };
            uint8_t f;
            for (f = 0u; f < 4u; f++) {
                setup_arena(&m, QUEST_FAIRY, 1u);
                m.dungeon.player_facing = f;
                m.dungeon.rooms[0].tiles[(uint8_t)(3 + DR[f])][(uint8_t)(4 + DC[f])] = TILE_FAIRY_CAGE;
                inv_add(&m, ITEM_KEY);
                item_use_slot(&m, 0u, rom, &res);
                check_eq("dp_fairy_face_adj", res.code, ITEM_RES_NEED_ADJ);
                item_step_adj_item(&m, INPUT_A, &res);
                check_eq("dp_fairy_face_rescue", res.code, ITEM_RES_FAIRY_RESCUE);
                check_eq("dp_fairy_final_facing", m.dungeon.player_facing, EXPECT_FACE[f]);
            }
        }

        /* 9n. Dual-Parity AI Regression (seed 0x1991 Q2 L2 step 154): when slot 0
         *     deals lethal damage during monsters_run_turn(), slots 1..35 must
         *     still complete their turns (matching ASM Bank 1 $451F-$4584 before
         *     Bank 0 $0B33 Game Over check).
         */
        setup_arena(&m, QUEST_GOLD, 2u);
        m.stats.hp = 1u;
        m.stats.defense = 1u;
        monster_init_slot(&m, 0u, 6u, 1u, 3u, 5u, rom, false); /* Adjacent lethal attacker */
        m.combat.monsters[0].attack = 30u;
        monster_init_slot(&m, 1u, 6u, 1u, 1u, 4u, rom, false); /* Non-adjacent Crab in slot 1 */
        m.rng_state = 0x0001u;
        {
            uint8_t prev_c1 = m.combat.monsters[1].col;
            (void)monsters_run_turn(&m, rom);
            check_eq("dp_lethal_turn_gameover", m.dungeon.run_outcome, RUN_GAME_OVER);
            check_eq("dp_lethal_turn_hp0", m.stats.hp, 0u);
            check_true("dp_lethal_turn_slot1_still_moved", m.combat.monsters[1].col != prev_c1);
        }

        /* 9o. Dual-Parity AI Regression (seed 0x1991 Q1 L3 step 82): stepping off a
         *     $0F crumbled floor or onto a Hole/Lava cell directly into an adjacent
         *     monster's $C125=7 auto-target lock-on must DEFER both $0B9B crumble
         *     collapse ($0F -> $0E/$1E) and $0BAD landing terrain until TARGET_ADJ
         *     is confirmed (A) or cancelled (B)!
         */
        /* 9o-1: Deferred $0F crumble collapse on B-cancel */
        setup_arena(&m, QUEST_MONSTER, 3u);
        m.dungeon.player_row = 3u;
        m.dungeon.player_col = 5u;
        m.dungeon.rooms[0].tiles[3][5] = TILE_CRUMBLED; /* Standing on $0F */
        monster_init_slot(&m, 0u, 6u, 1u, 2u, 6u, rom, false); /* Adjacent above (3,6) */
        game_turn_step(&m, INPUT_RIGHT, &ops); /* Move (3,5) -> (3,6), enters TARGET_ADJ ($C125=7) */
        check_eq("dp_auto_crumble_in_target", m.combat.substate, SUBSTATE_TARGET_ADJ);
        check_eq("dp_auto_crumble_deferred_0f", m.dungeon.rooms[0].tiles[3][5], TILE_CRUMBLED);
        game_turn_step(&m, INPUT_B, &ops);     /* Cancel $C125=7 -> NOW collapses $0F -> $0E! */
        check_eq("dp_auto_crumble_collapsed_after_b", m.dungeon.rooms[0].tiles[3][5], TILE_HOLE);

        /* 9o-2: Deferred $0F crumble collapse on A-confirm (attack) */
        setup_arena(&m, QUEST_MONSTER, 3u);
        m.dungeon.player_row = 3u;
        m.dungeon.player_col = 5u;
        m.dungeon.rooms[0].tiles[3][5] = TILE_CRUMBLED;
        monster_init_slot(&m, 0u, 6u, 1u, 2u, 6u, rom, false);
        game_turn_step(&m, INPUT_RIGHT, &ops); /* Move (3,5) -> (3,6), enters TARGET_ADJ */
        check_eq("dp_auto_crumble_a_in_target", m.combat.substate, SUBSTATE_TARGET_ADJ);
        check_eq("dp_auto_crumble_a_deferred_0f", m.dungeon.rooms[0].tiles[3][5], TILE_CRUMBLED);
        game_turn_step(&m, INPUT_A, &ops);     /* Confirm attack -> NOW collapses $0F -> $0E! */
        check_eq("dp_auto_crumble_collapsed_after_a", m.dungeon.rooms[0].tiles[3][5], TILE_HOLE);

        /* 9o-3: Deferred Hole ($0E) landing terrain during auto-target lock-on */
        setup_arena(&m, QUEST_MONSTER, 3u);
        m.current_floor = 1u;
        m.dungeon.max_floor = 4u;
        m.stats.hp = 10u;
        m.dungeon.rooms[0].tiles[3][5] = TILE_HOLE;            /* Step onto Hole at (3,5) */
        monster_init_slot(&m, 0u, 6u, 1u, 2u, 5u, rom, false); /* Adjacent above (3,5) */
        game_turn_step(&m, INPUT_RIGHT, &ops); /* Step onto Hole -> enters TARGET_ADJ BEFORE fall! */
        check_eq("dp_auto_hole_in_target", m.combat.substate, SUBSTATE_TARGET_ADJ);
        check_eq("dp_auto_hole_deferred_hp10", m.stats.hp, 10u);
        check_eq("dp_auto_hole_deferred_f1", m.current_floor, 1u);
        game_turn_step(&m, INPUT_B, &ops);     /* Cancel TARGET_ADJ -> NOW takes 4 HP fall & descends! */
        check_eq("dp_auto_hole_applied_hp6", m.stats.hp, 6u);
        check_eq("dp_auto_hole_applied_f2", m.current_floor, 2u);

        /* 9o-4: Deferred Lava ($19) landing terrain during auto-target lock-on */
        setup_arena(&m, QUEST_MONSTER, 3u);
        m.stats.hp = 10u;
        m.dungeon.rooms[0].tiles[3][5] = TILE_LAVA_A;          /* Step onto Lava at (3,5) */
        monster_init_slot(&m, 0u, 6u, 1u, 2u, 5u, rom, false); /* Adjacent above (3,5) */
        game_turn_step(&m, INPUT_RIGHT, &ops); /* Enters TARGET_ADJ BEFORE lava death! */
        check_eq("dp_auto_lava_in_target", m.combat.substate, SUBSTATE_TARGET_ADJ);
        check_eq("dp_auto_lava_deferred_alive", m.dungeon.run_outcome, RUN_ACTIVE);
        game_turn_step(&m, INPUT_A, &ops);     /* Attack -> deferred $0BAD kills player in lava! */
        check_eq("dp_auto_lava_applied_dead", m.dungeon.run_outcome, RUN_GAME_OVER);
        check_eq("dp_auto_lava_applied_hp0", m.stats.hp, 0u);

        /* 9p. Curated-Replay Parity Regression (Bug #6, Q3 L1 0x0105 step 63):
         *     WORLD_WARN_CRACK_AHEAD must stay accurate across ALL facing-only
         *     changes and cancel/return-to-EXPLORE transitions:
         *       - Initial TARGET_ADJ lock-on onto/away from a crack tile
         *       - TARGET_ADJ directional re-aim onto/away from a crack tile
         *       - TARGET_ADJ B-cancel back to EXPLORE
         *       - ADJ_ITEM (Stairs & Key) entry facing change, re-aim, & B-cancel
         *       - Fairy rescue FACING_DOWN -> FACING_RIGHT facing change
         */
        /* 9p-1: TARGET_ADJ initial lock-on, directional re-aim, and B-cancel */
        setup_arena(&m, QUEST_ORB, 1u);
        m.dungeon.player_row = 3u;
        m.dungeon.player_col = 4u;
        m.dungeon.player_facing = FACING_LEFT;
        m.dungeon.rooms[0].tiles[3][3] = TILE_CRACK;           /* Crack to the LEFT */
        monster_init_slot(&m, 0u, 6u, 1u, 3u, 3u, rom, false); /* Monster on crack to LEFT */
        monster_init_slot(&m, 1u, 6u, 1u, 4u, 4u, rom, false); /* Monster on plain floor DOWN */
        world_update_warnings(&m.dungeon);
        check_eq("dp_warn_initial_crack_left", (m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD) != 0u, 1u);
        /* Lock on DOWN (away from crack) -> crack warning clears immediately */
        game_turn_step(&m, INPUT_DOWN, &ops);
        check_eq("dp_warn_target_lock_down_sub", m.combat.substate, SUBSTATE_TARGET_ADJ);
        check_eq("dp_warn_target_lock_down_cleared", (m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD) != 0u, 0u);
        /* Re-aim LEFT (onto crack) while staying in TARGET_ADJ -> crack warning sets */
        game_turn_step(&m, INPUT_LEFT, &ops);
        check_eq("dp_warn_target_reaim_left_sub", m.combat.substate, SUBSTATE_TARGET_ADJ);
        check_eq("dp_warn_target_reaim_left_set", (m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD) != 0u, 1u);
        /* Re-aim DOWN (away from crack) -> crack warning clears again */
        game_turn_step(&m, INPUT_DOWN, &ops);
        check_eq("dp_warn_target_reaim_down_cleared", (m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD) != 0u, 0u);
        /* B-cancel back to EXPLORE -> warning remains accurately cleared */
        game_turn_step(&m, INPUT_B, &ops);
        check_eq("dp_warn_target_cancel_explore", m.combat.substate, SUBSTATE_EXPLORE);
        check_eq("dp_warn_target_cancel_cleared", (m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD) != 0u, 0u);

        /* 9p-2: ADJ_ITEM (Stairs) facing change away from crack, re-aim, and B-cancel */
        setup_arena(&m, QUEST_ORB, 1u);
        m.dungeon.player_row = 3u;
        m.dungeon.player_col = 4u;
        m.dungeon.player_facing = FACING_LEFT;
        m.dungeon.rooms[0].tiles[3][3] = TILE_CRACK; /* LEFT is crack; RIGHT/UP/DOWN are floor */
        world_update_warnings(&m.dungeon);
        check_eq("dp_warn_stairs_pre_crack", (m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD) != 0u, 1u);
        inv_add(&m, ITEM_STAIRS);
        item_use_slot(&m, 0u, rom, &res); /* Scans away from crack onto valid TILE_FLOOR */
        check_eq("dp_warn_stairs_adj_sub", m.combat.substate, SUBSTATE_ADJ_ITEM);
        check_eq("dp_warn_stairs_entry_cleared", (m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD) != 0u, 0u);
        item_step_adj_item(&m, INPUT_RIGHT, &res);
        check_eq("dp_warn_stairs_reaim_cleared", (m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD) != 0u, 0u);
        item_step_adj_item(&m, INPUT_B, &res);
        check_eq("dp_warn_stairs_cancel_explore", m.combat.substate, SUBSTATE_EXPLORE);
        check_eq("dp_warn_stairs_cancel_cleared", (m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD) != 0u, 0u);

        /* 9p-3: ADJ_ITEM (Key) facing change away from crack & Fairy rescue DOWN->RIGHT onto crack */
        setup_arena(&m, QUEST_FAIRY, 1u);
        m.dungeon.player_row = 3u;
        m.dungeon.player_col = 4u;
        m.dungeon.player_facing = FACING_LEFT;
        m.dungeon.rooms[0].tiles[3][3] = TILE_CRACK;      /* Crack to LEFT */
        m.dungeon.rooms[0].tiles[4][4] = TILE_FAIRY_CAGE; /* Fairy Cage DOWN */
        m.dungeon.rooms[0].tiles[3][5] = TILE_CRACK_RAW;  /* Crack to RIGHT (post-rescue facing!) */
        world_update_warnings(&m.dungeon);
        check_eq("dp_warn_key_pre_crack", (m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD) != 0u, 1u);
        inv_add(&m, ITEM_KEY);
        item_use_slot(&m, 0u, rom, &res); /* Turns facing DOWN toward Fairy Cage -> clears crack */
        check_eq("dp_warn_key_entry_adj", m.combat.substate, SUBSTATE_ADJ_ITEM);
        check_eq("dp_warn_key_entry_facing_down", m.dungeon.player_facing, FACING_DOWN);
        check_eq("dp_warn_key_entry_cleared", (m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD) != 0u, 0u);
        /* Cancel Key -> stays facing DOWN with crack cleared */
        item_step_adj_item(&m, INPUT_B, &res);
        check_eq("dp_warn_key_cancel_explore", m.combat.substate, SUBSTATE_EXPLORE);
        check_eq("dp_warn_key_cancel_cleared", (m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD) != 0u, 0u);
        /* Re-enter Key and confirm Fairy rescue: DOWN -> RIGHT now faces TILE_CRACK_RAW -> sets crack! */
        item_use_slot(&m, 0u, rom, &res);
        item_step_adj_item(&m, INPUT_A, &res);
        check_eq("dp_warn_fairy_rescue_res", res.code, ITEM_RES_FAIRY_RESCUE);
        check_eq("dp_warn_fairy_rescue_facing_right", m.dungeon.player_facing, FACING_RIGHT);
        check_eq("dp_warn_fairy_rescue_crack_set", (m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD) != 0u, 1u);
    }
}

int main(int argc, char **argv) {
    const char *rom_path = (argc > 1) ? argv[1] : "../src/game.gb";
    HostRom hr;
    DungeonRomSource rom;

    if (!load_rom(rom_path, &hr)) {
        fprintf(stderr, "ERROR: Failed to load ROM: %s\n", rom_path);
        return 1;
    }
    rom.read_u8 = host_rom_read;
    rom.ctx     = &hr;

    test_monster_stats_and_spawning(&rom);
    test_combat_formula_and_drops(&rom);
    test_monster_ai(&rom);
    test_all_items_and_status(&rom);
    test_sram_persistence();
    test_full_turn_loop_and_level_unlock(&rom);
    test_step3_4_5c_turn_semantics(&rom);
    test_step3_4_5d_monsters_and_combat(&rom);
    test_step3_4_5e_items_and_world(&rom);

    free(hr.data);
    printf("[native_c_combat_items_sram] passed=%d, failed=%d (sizeof(GameModel)=%uB)\n",
           g_pass, g_fail, (unsigned)sizeof(GameModel));
    return (g_fail == 0) ? 0 : 1;
}
