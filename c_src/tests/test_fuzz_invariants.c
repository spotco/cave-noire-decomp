/*
 * Cave Noire — Reproducible Native C99 Invariant Fuzzer (Step 3.4.5G)
 * (c_src/tests/test_fuzz_invariants.c)
 *
 * Drives >= 120,000 reproducible randomized actions across the portable C99 core
 * (menu_logic, dungeon_engine, player_world, combat_monsters, items_sram, game_turn)
 * under both standard native GCC and ASan + UBSan (`make test-sanitizers`).
 *
 * Exercises:
 *   - All 4 quests (Monster, Gold, Orb, Fairy), levels 1..10, lit & dark floors
 *   - Menu flow (Title, Guild, Config Submenu Exit/Rename/Erase, Avatar, Name Entry,
 *     Quest/Level Select, Confirm, CharSheet, Loadout)
 *   - Full dungeon turn loop across ALL substates (EXPLORE, TARGET_ADJ, ITEM_MENU,
 *     ITEM_SLOT, AIM_CURSOR, ADJ_ITEM, POPUP), simultaneous multi-button inputs,
 *     all usable item IDs ($01-$1F), drops, pickups, stairs, warps, holes, lava,
 *     crumbles, Fairy rescue, Orb scans, and 512-byte SRAM serialize/deserialize
 *     round-trips (including Master Clear 0x0B & MBC2 0xF0 high-nibble injection)
 *   - Strict per-action state invariants + deterministic same-seed replay hash check.
 *
 * Usage:
 *   ./build/test_fuzz_invariants ../src/game.gb [actions=120000] [seed=0xC0FE345F]
 */

#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "game_model.h"
#include "dungeon_common.h"
#include "menu_logic.h"
#include "dungeon_engine.h"
#include "player_world.h"
#include "combat_monsters.h"
#include "items_sram.h"
#include "game_turn.h"

typedef struct {
    const uint8_t *bytes;
    size_t         len;
} RomBuf;

static uint8_t rom_read_u8(uint8_t bank, uint16_t gb_addr, void *ctx) {
    const RomBuf *rb = (const RomBuf *)ctx;
    size_t off;
    if (rb == NULL || rb->bytes == NULL || gb_addr < 0x4000u || gb_addr >= 0x8000u) {
        return 0u;
    }
    off = (size_t)bank * 0x4000u + (size_t)(gb_addr - 0x4000u);
    return (off < rb->len) ? rb->bytes[off] : 0u;
}

static WorldEvent native_apply_landing_terrain(
    GameModel *m, bool room_changed, const DungeonRomSource *rom
) {
    return world_apply_landing_terrain_ex(
        m, room_changed, rom, dungeon_generate_floor, dungeon_state_clear
    );
}

static WorldEvent native_collapse_crumbled(GameModel *m, const DungeonRomSource *rom) {
    return world_collapse_crumbled_ex(
        m, rom, dungeon_generate_floor, dungeon_state_clear
    );
}

static GameTurnOps make_native_ops(const DungeonRomSource *rom) {
    GameTurnOps ops;
    ops.rom                    = rom;
    ops.gen_floor              = dungeon_generate_floor;
    ops.spawn_monsters         = monsters_spawn_floor;
    ops.on_floor_entered       = world_on_floor_entered;
    ops.find_monster_at        = monsters_find_at;
    ops.player_attack_slot     = combat_player_attack_slot;
    ops.damage_monster_slot    = combat_damage_monster_slot;
    ops.check_quest_complete   = combat_check_quest_complete;
    ops.run_monster_turn       = monsters_run_turn;
    ops.change_monsters_room   = monsters_change_in_active_room;
    ops.clear_monsters_room    = monsters_clear_active_room;
    ops.recalc_equipment       = inv_recalc_equipment;
    ops.compact_inventory      = inv_compact;
    ops.open_chest             = item_open_chest;
    ops.pickup_at_player       = item_pickup_at_player;
    ops.begin_pickup           = item_begin_pickup_at_player;
    ops.confirm_pickup         = item_confirm_pickup;
    ops.drop_slot              = item_drop_slot;
    ops.use_slot               = item_use_slot;
    ops.step_aim               = item_step_aim_cursor;
    ops.step_adj               = item_step_adj_item;
    ops.tick_status            = status_tick_turn;
    ops.world_step             = world_step;
    ops.apply_landing_terrain  = native_apply_landing_terrain;
    ops.collapse_crumbled      = native_collapse_crumbled;
    return ops;
}

static uint32_t xorshift32(uint32_t *st) {
    uint32_t x = *st;
    if (x == 0u) x = 0x9E3779B9u;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    *st = x;
    return x;
}

static uint32_t fnv1a_bytes(uint32_t h, const void *ptr, size_t n) {
    const uint8_t *p = (const uint8_t *)ptr;
    size_t i;
    for (i = 0u; i < n; i++) {
        h ^= (uint32_t)p[i];
        h *= 16777619u;
    }
    return h;
}

static uint32_t hash_model_state(const GameModel *m) {
    uint32_t h = 2166136261u;
    h = fnv1a_bytes(h, &m->scene, 1u);
    h = fnv1a_bytes(h, &m->current_floor, 1u);
    h = fnv1a_bytes(h, &m->rng_state, sizeof(m->rng_state));
    h = fnv1a_bytes(h, &m->profile, sizeof(m->profile));
    h = fnv1a_bytes(h, &m->quest, sizeof(m->quest));
    h = fnv1a_bytes(h, &m->stats, sizeof(m->stats));
    h = fnv1a_bytes(h, m->inventory, MODEL_INVENTORY_SIZE);
    h = fnv1a_bytes(h, &m->ui, sizeof(m->ui));
    h = fnv1a_bytes(h, &m->dungeon.active_room, 1u);
    h = fnv1a_bytes(h, &m->dungeon.player_row, 1u);
    h = fnv1a_bytes(h, &m->dungeon.player_col, 1u);
    h = fnv1a_bytes(h, &m->dungeon.quest_progress, 1u);
    h = fnv1a_bytes(h, &m->dungeon.quest_complete, 1u);
    h = fnv1a_bytes(h, &m->dungeon.run_outcome, 1u);
    h = fnv1a_bytes(h, &m->combat.substate, 1u);
    h = fnv1a_bytes(h, &m->combat.poison_turns, 1u);
    h = fnv1a_bytes(h, &m->combat.active_buff, 1u);
    h = fnv1a_bytes(h, &m->combat.buff_turns, 1u);
    h = fnv1a_bytes(h, &m->combat.room_entry_mercy, 1u);
    h = fnv1a_bytes(h, m->combat.monsters, sizeof(m->combat.monsters));
    return h;
}

static uint32_t g_failures = 0u;

static void inv_fail(uint32_t step, uint32_t seed, const char *msg) {
    if (g_failures < 20u) {
        fprintf(stderr, "FAIL [FUZZ step=%u seed=0x%08X] %s\n", step, seed, msg);
    }
    g_failures++;
}

static void check_model_invariants(const GameModel *m, uint32_t step, uint32_t seed) {
    uint8_t i, r, c;

    if (m->scene > SCENE_CONFIG_MENU) {
        inv_fail(step, seed, "invalid scene id");
        return;
    }
    if (m->profile.avatar > AVATAR_HINAKO) {
        inv_fail(step, seed, "avatar out of range");
    }
    if (m->profile.name_len > MODEL_NAME_LEN) {
        inv_fail(step, seed, "name_len > 8");
    }
    if (m->ui.name_grid_row >= 4u || m->ui.name_grid_col >= 15u) {
        inv_fail(step, seed, "name_grid cursor out of bounds");
    }
    if (m->ui.map_row >= 2u || m->ui.map_col >= 2u) {
        inv_fail(step, seed, "quest map cursor out of bounds");
    }
    for (i = 0u; i < MODEL_QUEST_COUNT; i++) {
        if (m->quest.unlocked_level[i] < 1u || m->quest.unlocked_level[i] > MODEL_MASTER_CLEARED) {
            inv_fail(step, seed, "unlocked_level out of 1..0x0B");
        }
        if (m->quest.selected_level[i] < 1u || m->quest.selected_level[i] > MODEL_MAX_LEVEL) {
            inv_fail(step, seed, "selected_level out of 1..10");
        }
    }

    if (m->scene != SCENE_DUNGEON) {
        return;
    }

    if (m->stats.max_hp > 99u || m->stats.hp > m->stats.max_hp ||
        m->stats.attack > 99u || m->stats.defense > 99u || m->stats.lucky > 99u) {
        inv_fail(step, seed, "player stats out of bounds or hp > max_hp");
    }
    if (m->dungeon.room_count < 1u || m->dungeon.room_count > DUNGEON_MAX_ROOMS) {
        inv_fail(step, seed, "room_count out of 1..9");
        return;
    }
    if (m->dungeon.active_room < 1u || m->dungeon.active_room > m->dungeon.room_count) {
        inv_fail(step, seed, "active_room out of 1..room_count");
        return;
    }
    if (m->dungeon.player_row >= DUNGEON_ROOM_ROWS || m->dungeon.player_col >= DUNGEON_ROOM_COLS) {
        inv_fail(step, seed, "player coordinates out of 8x10 room");
    }
    if (m->dungeon.player_facing >= 4u) {
        inv_fail(step, seed, "player_facing >= 4");
    }
    if (m->current_floor < 1u || m->current_floor > m->dungeon.max_floor) {
        inv_fail(step, seed, "current_floor outside 1..max_floor");
    }
    if (m->dungeon.quest_progress > 99u) {
        inv_fail(step, seed, "quest_progress > 99");
    }
    if (m->combat.substate > SUBSTATE_PAUSE_MAP) {
        inv_fail(step, seed, "invalid dungeon substate");
    }
    if (m->combat.item_menu_action > PAUSE_OPT_RETIRE) {
        inv_fail(step, seed, "invalid item_menu_action");
    }
    if (m->combat.item_menu_cursor >= MODEL_INVENTORY_SIZE) {
        inv_fail(step, seed, "item_menu_cursor >= 8");
    }
    if (m->combat.cursor_row >= DUNGEON_ROOM_ROWS || m->combat.cursor_col >= DUNGEON_ROOM_COLS) {
        inv_fail(step, seed, "aim/target cursor out of bounds");
    }
    if (m->dungeon.run_outcome == RUN_GAME_OVER && m->stats.hp != 0u) {
        inv_fail(step, seed, "RUN_GAME_OVER with hp != 0");
    }

    /* Validate all 36 monster slots & footprints */
    for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
        const MonsterSlot *ms = &m->combat.monsters[i];
        uint8_t fp, r1, c1;
        if (ms->class_id == 0u) {
            continue;
        }
        if (ms->class_id < 2u || ms->class_id > 27u) {
            inv_fail(step, seed, "monster class_id outside 2..27");
        }
        if (ms->room_id < 1u || ms->room_id > m->dungeon.room_count) {
            inv_fail(step, seed, "monster room_id outside 1..room_count");
        }
        if (ms->hp == 0u || ms->hp > 99u) {
            inv_fail(step, seed, "active monster hp == 0 or > 99");
        }
        fp = cn_monster_footprint(ms->class_id);
        r1 = (fp == 3u || fp == 4u) ? (uint8_t)(ms->row + 1u) : ms->row;
        c1 = (fp == 2u || fp == 4u) ? (uint8_t)(ms->col + 1u) : ms->col;
        if (r1 >= DUNGEON_ROOM_ROWS || c1 >= DUNGEON_ROOM_COLS) {
            inv_fail(step, seed, "monster footprint out of 8x10 room");
        }
    }

    /* Validate active-room overlay integrity */
    {
        const DungeonRoom *rm = &m->dungeon.rooms[m->dungeon.active_room - 1u];
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                uint8_t raw = rm->tiles[r][c];
                if ((raw & DUNGEON_OVERLAY_FLAG) != 0u) {
                    uint8_t osl = (uint8_t)(raw & 0x7Fu);
                    if (osl == 0u || osl >= DUNGEON_MAX_OVERLAYS || m->dungeon.overlay_item[osl] == 0u) {
                        inv_fail(step, seed, "dangling overlay reference on room tile");
                    }
                }
            }
        }
    }
}

/* Random valid input biased toward gameplay actions + occasional simultaneous presses */
static uint8_t pick_fuzz_input(uint32_t *rng, uint8_t substate) {
    static const uint8_t DIRS[4] = { INPUT_RIGHT, INPUT_LEFT, INPUT_UP, INPUT_DOWN };
    uint32_t r = xorshift32(rng);
    uint8_t p = (uint8_t)(r % 100u);

    if (substate == SUBSTATE_POPUP || substate == SUBSTATE_PAUSE_STATUS || substate == SUBSTATE_PAUSE_MAP) {
        return (p < 70u) ? INPUT_A : INPUT_B;
    }
    if (substate == SUBSTATE_PAUSE_MENU) {
        if (p < 35u) return (p < 18u) ? INPUT_UP : INPUT_DOWN;
        if (p < 70u) return INPUT_A;
        if (p < 95u) return INPUT_B;
        return (uint8_t)(INPUT_START | INPUT_A | INPUT_B);
    }
    if (substate == SUBSTATE_ITEM_MENU || substate == SUBSTATE_ITEM_SLOT) {
        if (p < 40u) return DIRS[(r >> 8) & 3u];
        if (p < 80u) return INPUT_A;
        return INPUT_B;
    }
    if (substate == SUBSTATE_AIM_CURSOR || substate == SUBSTATE_ADJ_ITEM) {
        if (p < 55u) return DIRS[(r >> 8) & 3u];
        if (p < 85u) return INPUT_A;
        return INPUT_B;
    }
    if (p < 56u) return DIRS[(r >> 8) & 3u];
    if (p < 72u) return INPUT_A;
    if (p < 84u) return INPUT_B;
    if (p < 91u) return (uint8_t)(INPUT_B | DIRS[(r >> 8) & 3u]); /* Simultaneous B+Dir */
    if (p < 96u) return (uint8_t)(INPUT_A | DIRS[(r >> 8) & 3u]); /* Simultaneous A+Dir */
    if (p < 99u) return INPUT_START;
    return INPUT_NONE;
}

static uint32_t run_fuzz_workload(
    const DungeonRomSource *rom,
    uint32_t total_actions,
    uint32_t base_seed,
    uint32_t *out_floors_entered,
    uint32_t *out_menu_steps,
    uint32_t *out_sram_roundtrips,
    uint32_t *out_items_injected
) {
    GameTurnOps ops = make_native_ops(rom);
    GameModel m;
    uint8_t sram[SRAM_SAVE_SIZE];
    uint32_t rng = base_seed;
    uint32_t done = 0u;
    uint32_t floors = 0u, menus = 0u, srams = 0u, items = 0u;
    uint32_t acc_hash = 2166136261u;

    sram_init_blank(sram);

    while (done < total_actions) {
        uint8_t q = (uint8_t)((xorshift32(&rng) % 4u) + 1u);
        uint8_t lvl = (uint8_t)((xorshift32(&rng) % 10u) + 1u);
        uint16_t fseed = (uint16_t)(xorshift32(&rng) & 0xFFFFu);
        uint32_t run_budget = 600u;
        uint32_t k;

        if (fseed == 0u) fseed = 0x1991u;
        game_model_init(&m);

        /* Exercise menu flow + Config/Name Entry + SRAM round-trip every 4th run */
        if ((floors & 3u) == 0u) {
            uint8_t tmp_sram[SRAM_SAVE_SIZE];
            static const uint8_t MENU_INPUTS[7] = {
                INPUT_RIGHT, INPUT_LEFT, INPUT_UP, INPUT_DOWN, INPUT_A, INPUT_B, INPUT_START
            };
            (void)sram_deserialize(&m, sram);
            m.scene = SCENE_GUILD;
            for (k = 0u; k < 25u && done < total_actions; k++) {
                uint8_t inp = MENU_INPUTS[xorshift32(&rng) % 7u];
                (void)menu_step(&m, inp);
                check_model_invariants(&m, done, base_seed);
                done++;
                menus++;
            }
            /* Test SRAM round-trip with MBC2 0xF0 high-nibble mask + Master Clear 0x0B */
            if ((floors & 7u) == 0u) {
                m.quest.unlocked_level[q - 1u] = MODEL_MASTER_CLEARED;
            }
            sram_serialize(&m, sram);
            memcpy(tmp_sram, sram, SRAM_SAVE_SIZE);
            for (k = 0u; k < 16u; k++) tmp_sram[k] |= 0xF0u;
            if (!sram_deserialize(&m, tmp_sram)) {
                inv_fail(done, base_seed, "MBC2-masked SRAM failed deserialize");
            }
            srams++;
        }

        /* Enter dungeon on chosen quest/level/seed */
        game_model_init(&m);
        m.quest.quest_type  = q;
        m.quest.quest_level = lvl;
        m.quest.quest_target = quest_target_for(q, lvl);
        m.quest.unlocked_level[q - 1u] = (lvl == 10u) ? 10u : (uint8_t)(lvl + 1u);
        m.quest.selected_level[q - 1u] = lvl;
        m.stats = base_stats_for_level(lvl);
        m.current_floor = 1u;
        m.rng_state = fseed;
        menu_roll_starting_inventory(&m);
        m.scene = SCENE_DUNGEON_READY;

        if (!game_turn_enter_floor(&m, &ops)) {
            continue;
        }
        floors++;
        check_model_invariants(&m, done, base_seed);

        for (k = 0u; k < run_budget && done < total_actions; k++) {
            uint8_t inp;
            /* Periodically grant a random valid item ID ($01-$1F) so all item handlers get fuzzed */
            if ((k & 31u) == 15u && m.combat.substate == SUBSTATE_EXPLORE && m.dungeon.run_outcome == RUN_ACTIVE) {
                uint8_t iid = (uint8_t)((xorshift32(&rng) % 31u) + 1u);
                if (inv_add(&m, iid)) {
                    items++;
                }
            }
            inp = pick_fuzz_input(&rng, m.combat.substate);
            (void)game_turn_step(&m, inp, &ops);
            check_model_invariants(&m, done, base_seed);
            done++;

            if (m.scene != SCENE_DUNGEON || m.dungeon.run_outcome != RUN_ACTIVE) {
                if (m.dungeon.run_outcome == RUN_CLEARED) {
                    sram_inc_clears(sram, m.quest.quest_type, m.quest.quest_level);
                    sram_write_quest_unlock(&m, sram);
                }
                break;
            }
        }
        acc_hash ^= hash_model_state(&m);
        acc_hash *= 16777619u;
    }

    if (out_floors_entered) *out_floors_entered = floors;
    if (out_menu_steps)     *out_menu_steps     = menus;
    if (out_sram_roundtrips)*out_sram_roundtrips= srams;
    if (out_items_injected) *out_items_injected = items;
    return acc_hash;
}

int main(int argc, char **argv) {
    const char *rom_path = (argc > 1) ? argv[1] : "../src/game.gb";
    uint32_t total_actions = (argc > 2) ? (uint32_t)strtoul(argv[2], NULL, 0) : 120000u;
    uint32_t base_seed     = (argc > 3) ? (uint32_t)strtoul(argv[3], NULL, 0) : 0xC0FE345Fu;
    FILE *fp;
    long sz;
    uint8_t *buf;
    RomBuf rb;
    DungeonRomSource rom;
    uint32_t floors = 0u, menus = 0u, srams = 0u, items = 0u;
    uint32_t main_hash, det_a, det_b;

    fp = fopen(rom_path, "rb");
    if (!fp) {
        fprintf(stderr, "ERROR: cannot open ROM '%s'\n", rom_path);
        return 1;
    }
    fseek(fp, 0, SEEK_END);
    sz = ftell(fp);
    rewind(fp);
    if (sz != 131072L) {
        fprintf(stderr, "ERROR: expected 128KB ROM, got %ld\n", sz);
        fclose(fp);
        return 1;
    }
    buf = (uint8_t *)malloc((size_t)sz);
    if (!buf || fread(buf, 1, (size_t)sz, fp) != (size_t)sz) {
        fprintf(stderr, "ERROR: failed reading ROM\n");
        free(buf);
        fclose(fp);
        return 1;
    }
    fclose(fp);

    rb.bytes = buf;
    rb.len   = (size_t)sz;
    rom.read_u8 = rom_read_u8;
    rom.ctx     = &rb;

    /* 1. Main 120,000-action fuzz workload */
    main_hash = run_fuzz_workload(&rom, total_actions, base_seed, &floors, &menus, &srams, &items);

    /* 2. Reproducibility proof: identical 5,000-action slice must produce identical hash */
    det_a = run_fuzz_workload(&rom, 5000u, base_seed ^ 0x5A5AA5A5u, NULL, NULL, NULL, NULL);
    det_b = run_fuzz_workload(&rom, 5000u, base_seed ^ 0x5A5AA5A5u, NULL, NULL, NULL, NULL);
    if (det_a != det_b) {
        inv_fail(0u, base_seed, "non-deterministic fuzz replay hash mismatch");
    }

    free(buf);

    printf("[native_c_fuzz] actions=%u floors=%u menu_steps=%u sram_rt=%u items_granted=%u seed=0x%08X hash=0x%08X det=0x%08X failed=%u\n",
           total_actions, floors, menus, srams, items, base_seed, main_hash, det_a, g_failures);
    return (g_failures == 0u) ? 0 : 1;
}
