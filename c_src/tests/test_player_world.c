/*
 * Cave Noire — Native Desktop C Unit Tests for Player & World Interaction
 * (c_src/tests/test_player_world.c)
 *
 * Compiled with host GCC/Clang (-std=c99 -Wall -Wextra -Werror) with ZERO
 * GBDK or emulator dependencies. Verifies Step 3.3 pure gameplay rules:
 *   - 4-direction movement, facing updates, and turn-count accounting
 *   - Room boundaries, floor-grid edges, and solid collision (walls/pillars/chests)
 *   - Open-corridor cross-room transitions (N/E/S/W) & dark-floor 3x3 reveals
 *   - Secret passage '?' warning, bidirectional carving ($402D/$4086), traversal
 *   - Warp tile ($20) paired-room round-trip teleportation
 *   - Stairs down ($10) progression, max_floor cap, and generator-failure rollback
 *   - Hole ($0E) 4-HP fall damage, descent, lethality, and max_floor clamping
 *   - Lava ($19/$1A/$1B) instant death vs safe bridge deck ($15/$16/$17)
 *   - Crumble floor ($1F -> $0F) and trap-floor warning
 *   - Floor crack ($1D/$23) '!!' warning, normal walk, double-tap 2-tile jump,
 *     and blocked jump landing
 *   - Exit door ($11) quest_complete gating & post-run return to SCENE_GUILD
 *   - Deterministic multi-step replay across ROM-generated floors
 *
 * Usage:
 *   ./build/test_player_world ../src/game.gb
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>

#include "game_model.h"
#include "menu_logic.h"
#include "dungeon_engine.h"
#include "player_world.h"

static int g_pass = 0;
static int g_fail = 0;

static void check_eq_u32(const char *label, uint32_t actual, uint32_t expected) {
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
    if (gb_addr < 0x4000u || gb_addr >= 0x8000u) {
        return 0u;
    }
    off = (size_t)bank * 0x4000u + (size_t)(gb_addr - 0x4000u);
    if (off >= hr->size) {
        return 0u;
    }
    return hr->data[off];
}

static uint8_t bad_rom_read(uint8_t bank, uint16_t gb_addr, void *ctx) {
    (void)bank;
    (void)gb_addr;
    (void)ctx;
    return 0u; /* Forces layout_count == 0 generation failure */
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

/* Helper: build a clean 1-room walled arena (outer border = $01 wall, interior = $09 floor). */
static void setup_arena_room(GameModel *m, uint8_t grid_r, uint8_t grid_c) {
    uint8_t r, c;
    DungeonRoom *rm;
    game_model_init(m);
    m->scene = SCENE_DUNGEON;
    m->current_floor = 1u;
    m->quest.quest_type = QUEST_MONSTER;
    m->quest.quest_level = 1u;
    m->stats = base_stats_for_level(1u);
    dungeon_state_clear(&m->dungeon);
    m->dungeon.room_count  = 1u;
    m->dungeon.active_room = 1u;
    m->dungeon.start_room  = 1u;
    m->dungeon.max_floor   = 3u;
    m->dungeon.floor_grid[grid_r * 8u + grid_c] = 1u;

    rm = &m->dungeon.rooms[0];
    rm->active   = 1u;
    rm->grid_row = grid_r;
    rm->grid_col = grid_c;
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

/* 1. Basic 4-direction movement, facing updates, boundary & solid collision. */
static void test_movement_and_collision(void) {
    GameModel m;
    DungeonRoom *rm;
    setup_arena_room(&m, 0u, 0u);
    rm = &m.dungeon.rooms[0];

    check_eq_u32("init_facing_down", m.dungeon.player_facing, FACING_DOWN);
    check_eq_u32("init_turn_count", m.dungeon.turn_count, 0u);

    /* Move Right, Down, Left, Up in open interior */
    check_eq_u32("move_right_ev", world_try_move(&m, FACING_RIGHT, false, NULL), WORLD_EVENT_MOVED);
    check_eq_u32("move_right_col", m.dungeon.player_col, 5u);
    check_eq_u32("move_right_facing", m.dungeon.player_facing, FACING_RIGHT);

    check_eq_u32("move_down_ev", world_try_move(&m, FACING_DOWN, false, NULL), WORLD_EVENT_MOVED);
    check_eq_u32("move_down_row", m.dungeon.player_row, 4u);
    check_eq_u32("move_down_facing", m.dungeon.player_facing, FACING_DOWN);

    check_eq_u32("move_left_ev", world_try_move(&m, FACING_LEFT, false, NULL), WORLD_EVENT_MOVED);
    check_eq_u32("move_left_col", m.dungeon.player_col, 4u);

    check_eq_u32("move_up_ev", world_try_move(&m, FACING_UP, false, NULL), WORLD_EVENT_MOVED);
    check_eq_u32("move_up_row", m.dungeon.player_row, 3u);
    check_eq_u32("move_4_turns", m.dungeon.turn_count, 4u);

    /* Solid wall ($01), pillar cap ($18), closed chest ($89); note $1E is a continuation hole (class $05), NOT solid! */
    rm->tiles[3][5] = 0x01u;
    rm->tiles[3][3] = TILE_PILLAR_CAP;
    rm->tiles[2][4] = TILE_BOULDER;
    m.dungeon.overlay_item[1] = (uint8_t)(DUNGEON_CHEST_CLOSED_BIT | ITEM_HEAL);
    rm->tiles[4][4] = (uint8_t)(DUNGEON_OVERLAY_FLAG | 1u);

    check_eq_u32("block_wall", world_try_move(&m, FACING_RIGHT, false, NULL), WORLD_EVENT_BLOCKED);
    check_eq_u32("block_wall_facing", m.dungeon.player_facing, FACING_RIGHT);
    check_eq_u32("block_wall_col_unchanged", m.dungeon.player_col, 4u);

    check_eq_u32("block_pillar_cap", world_try_move(&m, FACING_LEFT, false, NULL), WORLD_EVENT_BLOCKED);
    check_eq_u32("block_boulder", world_try_move(&m, FACING_UP, false, NULL), WORLD_EVENT_BLOCKED);
    check_eq_u32("block_boulder_no_hp_loss", m.stats.hp, 10u);
    check_eq_u32("block_closed_chest", world_try_move(&m, FACING_DOWN, false, NULL), WORLD_EVENT_BLOCKED);
    check_eq_u32("blocked_does_not_inc_turn", m.dungeon.turn_count, 4u);

    /* Exposed item overlay (bit 7 clear -> class $0A) IS walkable */
    m.dungeon.overlay_item[2] = ITEM_GOLD_A;
    rm->tiles[3][5] = (uint8_t)(DUNGEON_OVERLAY_FLAG | 2u);
    check_eq_u32("walk_exposed_item", world_try_move(&m, FACING_RIGHT, false, NULL), WORLD_EVENT_MOVED);
    check_eq_u32("walk_exposed_col", m.dungeon.player_col, 5u);

    /* Outer 8x8 floor-grid boundary clamping (room at grid (0,0), walk off row 0 north) */
    rm->tiles[0][5] = TILE_FLOOR;
    m.dungeon.player_row = 0u;
    m.dungeon.player_col = 5u;
    check_eq_u32("block_floor_grid_north_edge", world_try_move(&m, FACING_UP, false, NULL), WORLD_EVENT_BLOCKED);
    check_eq_u32("grid_north_row_unchanged", m.dungeon.player_row, 0u);

    /* Empty neighbor grid cell to the east */
    rm->tiles[3][9] = TILE_FLOOR;
    m.dungeon.player_row = 3u;
    m.dungeon.player_col = 9u;
    check_eq_u32("block_empty_neighbor_east", world_try_move(&m, FACING_RIGHT, false, NULL), WORLD_EVENT_BLOCKED);
    check_eq_u32("empty_neighbor_room_unchanged", m.dungeon.active_room, 1u);
}

/* 2. Cross-room transitions in all 4 directions + dark-floor 3x3 fog reveals. */
static void test_room_transitions_and_fog(void) {
    GameModel m;
    uint8_t i, r, c;
    static const uint8_t GR[5] = { 2u, 1u, 2u, 3u, 2u }; /* center=1, N=2, E=3, S=4, W=5 */
    static const uint8_t GC[5] = { 2u, 2u, 3u, 2u, 1u };

    game_model_init(&m);
    m.scene = SCENE_DUNGEON;
    m.current_floor = 1u;
    m.stats = base_stats_for_level(1u);
    dungeon_state_clear(&m.dungeon);
    m.dungeon.room_count    = 5u;
    m.dungeon.active_room   = 1u;
    m.dungeon.start_room    = 1u;
    m.dungeon.max_floor     = 3u;
    m.dungeon.is_dark_floor = 1u;

    for (i = 0u; i < 5u; i++) {
        DungeonRoom *rm = &m.dungeon.rooms[i];
        rm->active   = (uint8_t)(i + 1u);
        rm->grid_row = GR[i];
        rm->grid_col = GC[i];
        m.dungeon.floor_grid[GR[i] * 8u + GC[i]] = rm->active;
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            rm->dark_rows[r] = 0x03FFu; /* fully dark */
            for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                rm->tiles[r][c] = TILE_FLOOR;
            }
        }
    }

    /* Cross North: room 1 (0,4) -> room 2 (7,4), then South back to room 1 (0,4) */
    m.dungeon.player_row = 0u;
    m.dungeon.player_col = 4u;
    check_eq_u32("cross_north_ev", world_try_move(&m, FACING_UP, false, NULL), WORLD_EVENT_ROOM_CHANGED);
    check_eq_u32("cross_north_room", m.dungeon.active_room, 2u);
    check_eq_u32("cross_north_row", m.dungeon.player_row, 7u);
    check_eq_u32("cross_north_col", m.dungeon.player_col, 4u);
    check_true("cross_north_fog_revealed_center", !dungeon_tile_is_dark(&m.dungeon.rooms[1], 7u, 4u));
    check_true("cross_north_fog_revealed_diag", !dungeon_tile_is_dark(&m.dungeon.rooms[1], 6u, 3u));
    check_true("cross_north_fog_far_still_dark", dungeon_tile_is_dark(&m.dungeon.rooms[1], 0u, 0u));

    check_eq_u32("cross_south_back_ev", world_try_move(&m, FACING_DOWN, false, NULL), WORLD_EVENT_ROOM_CHANGED);
    check_eq_u32("cross_south_back_room", m.dungeon.active_room, 1u);
    check_eq_u32("cross_south_back_row", m.dungeon.player_row, 0u);

    /* Cross East: room 1 (3,9) -> room 3 (3,0), then West back */
    m.dungeon.player_row = 3u;
    m.dungeon.player_col = 9u;
    check_eq_u32("cross_east_ev", world_try_move(&m, FACING_RIGHT, false, NULL), WORLD_EVENT_ROOM_CHANGED);
    check_eq_u32("cross_east_room", m.dungeon.active_room, 3u);
    check_eq_u32("cross_east_col", m.dungeon.player_col, 0u);
    check_true("cross_east_fog_revealed", !dungeon_tile_is_dark(&m.dungeon.rooms[2], 3u, 1u));

    check_eq_u32("cross_west_back_ev", world_try_move(&m, FACING_LEFT, false, NULL), WORLD_EVENT_ROOM_CHANGED);
    check_eq_u32("cross_west_back_room", m.dungeon.active_room, 1u);
    check_eq_u32("cross_west_back_col", m.dungeon.player_col, 9u);

    /* Cross South: room 1 (7,5) -> room 4 (0,5) */
    m.dungeon.player_row = 7u;
    m.dungeon.player_col = 5u;
    check_eq_u32("cross_south_ev", world_try_move(&m, FACING_DOWN, false, NULL), WORLD_EVENT_ROOM_CHANGED);
    check_eq_u32("cross_south_room", m.dungeon.active_room, 4u);
    check_eq_u32("cross_south_row", m.dungeon.player_row, 0u);

    /* Cross West from room 1 (4,0) -> room 5 (4,9) */
    m.dungeon.active_room = 1u;
    m.dungeon.player_row  = 4u;
    m.dungeon.player_col  = 0u;
    check_eq_u32("cross_west_ev", world_try_move(&m, FACING_LEFT, false, NULL), WORLD_EVENT_ROOM_CHANGED);
    check_eq_u32("cross_west_room", m.dungeon.active_room, 5u);
    check_eq_u32("cross_west_col", m.dungeon.player_col, 9u);
}

/* 3. Secret passage '?' proximity warning, bidirectional carving ($402D/$4086), and traversal. */
static void test_secret_passages(void) {
    GameModel m;
    DungeonRoom *r1, *r2;
    uint8_t r, c;

    setup_arena_room(&m, 2u, 2u);
    m.dungeon.room_count = 2u;
    m.dungeon.floor_grid[2u * 8u + 3u] = 2u;
    r1 = &m.dungeon.rooms[0];
    r2 = &m.dungeon.rooms[1];
    r2->active   = 2u;
    r2->grid_row = 2u;
    r2->grid_col = 3u;
    for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
        for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
            bool border = (r == 0u || r == DUNGEON_ROOM_ROWS - 1u ||
                           c == 0u || c == DUNGEON_ROOM_COLS - 1u);
            r2->tiles[r][c] = border ? 0x01u : TILE_FLOOR;
        }
    }

    /* Secret East passage on row 3: room 1 cols 8..9 are walls, room 2 cols 0..1 are walls */
    r1->tiles[3][8] = 0x01u;
    r1->tiles[3][9] = 0x01u;
    r1->tiles[2][8] = 0x01u; r1->tiles[4][8] = 0x01u; /* N+S walls -> $25 */
    r1->tiles[2][9] = 0x01u; r1->tiles[4][9] = 0x01u; /* N+S walls -> $25 */
    r1->secret_exits = DIR_BIT_EAST;
    r1->secret_cursor_row[DIR_EAST] = 3u;
    r1->secret_cursor_col[DIR_EAST] = 8u;

    r2->tiles[3][0] = 0x01u;
    r2->tiles[3][1] = 0x01u;
    r2->tiles[2][0] = 0x01u; r2->tiles[4][0] = 0x01u;
    r2->tiles[2][1] = 0x01u; r2->tiles[4][1] = TILE_FLOOR; /* N wall only -> $28 */
    r2->secret_exits = DIR_BIT_WEST;
    r2->secret_cursor_row[DIR_WEST] = 3u;
    r2->secret_cursor_col[DIR_WEST] = 1u;

    /* Far from secret wall -> no '?' warning */
    m.dungeon.player_row = 3u;
    m.dungeon.player_col = 4u;
    world_update_warnings(&m.dungeon);
    check_eq_u32("secret_warn_far_clear", m.dungeon.warning_flags & WORLD_WARN_SECRET_NEAR, 0u);

    /* Adjacent to cursor (3,8) at (3,7) -> '?' warning active */
    m.dungeon.player_col = 7u;
    world_update_warnings(&m.dungeon);
    check_eq_u32("secret_warn_near_set", m.dungeon.warning_flags & WORLD_WARN_SECRET_NEAR, WORLD_WARN_SECRET_NEAR);

    /* Bump East into (3,8) -> carves BOTH rooms, player stays at (3,7) */
    check_eq_u32("secret_bump_ev", world_try_move(&m, FACING_RIGHT, false, NULL), WORLD_EVENT_SECRET_OPENED);
    check_eq_u32("secret_player_stays", m.dungeon.player_col, 7u);
    check_eq_u32("secret_r1_tile_8", r1->tiles[3][8], 0x25u);
    check_eq_u32("secret_r1_tile_9", r1->tiles[3][9], 0x25u);
    check_eq_u32("secret_r2_tile_1", r2->tiles[3][1], 0x28u);
    check_eq_u32("secret_r2_tile_0", r2->tiles[3][0], 0x25u);
    check_eq_u32("secret_r1_cursor_cleared", r1->secret_cursor_row[DIR_EAST], DUNGEON_CURSOR_NONE);
    check_eq_u32("secret_r2_cursor_cleared", r2->secret_cursor_row[DIR_WEST], DUNGEON_CURSOR_NONE);
    check_eq_u32("secret_r1_open_bit", r1->open_exits & DIR_BIT_EAST, DIR_BIT_EAST);
    check_eq_u32("secret_r2_open_bit", r2->open_exits & DIR_BIT_WEST, DIR_BIT_WEST);
    check_eq_u32("secret_warn_cleared_after_carve", m.dungeon.warning_flags & WORLD_WARN_SECRET_NEAR, 0u);

    /* Now walk straight through the newly carved passage into room 2! */
    check_eq_u32("secret_walk_1", world_try_move(&m, FACING_RIGHT, false, NULL), WORLD_EVENT_MOVED);
    check_eq_u32("secret_walk_2", world_try_move(&m, FACING_RIGHT, false, NULL), WORLD_EVENT_MOVED);
    check_eq_u32("secret_walk_cross", world_try_move(&m, FACING_RIGHT, false, NULL), WORLD_EVENT_ROOM_CHANGED);
    check_eq_u32("secret_arrived_r2", m.dungeon.active_room, 2u);
    check_eq_u32("secret_arrived_col", m.dungeon.player_col, 0u);
}

/* 4. Terrain hazards: lava, bridges, hole fall & lethality, crumble floor, cracks. */
static void test_terrain_hazards_and_cracks(const DungeonRomSource *rom) {
    GameModel m;
    DungeonRoom *rm;

    /* 4a. Bridge deck safe vs Lava instant death */
    setup_arena_room(&m, 1u, 1u);
    rm = &m.dungeon.rooms[0];
    rm->tiles[3][5] = TILE_BRIDGE_A;
    rm->tiles[3][6] = TILE_BRIDGE_B;
    rm->tiles[3][7] = TILE_LAVA_A;
    check_eq_u32("bridge_a_safe", world_try_move(&m, FACING_RIGHT, false, rom), WORLD_EVENT_MOVED);
    check_eq_u32("bridge_b_safe", world_try_move(&m, FACING_RIGHT, false, rom), WORLD_EVENT_MOVED);
    check_eq_u32("bridge_hp_intact", m.stats.hp, 10u);
    check_eq_u32("lava_death_ev", world_try_move(&m, FACING_RIGHT, false, rom), WORLD_EVENT_LAVA_DEATH);
    check_eq_u32("lava_hp_zero", m.stats.hp, 0u);
    check_eq_u32("lava_run_game_over", m.dungeon.run_outcome, RUN_GAME_OVER);
    /* Further movement ignored during Game Over; A returns to Guild */
    check_eq_u32("gameover_blocks_move", world_try_move(&m, FACING_LEFT, false, rom), WORLD_EVENT_NONE);
    check_eq_u32("gameover_a_returns_guild", world_step(&m, INPUT_A, rom), WORLD_EVENT_RETURNED_TO_GUILD);
    check_eq_u32("gameover_scene_guild", m.scene, SCENE_GUILD);

    /* 4b. Hole ($0E): 4 HP fall damage + floor descent when survivable */
    setup_arena_room(&m, 1u, 1u);
    m.dungeon.rooms[0].tiles[3][5] = TILE_HOLE;
    m.stats.hp = 10u;
    m.current_floor = 1u;
    m.dungeon.max_floor = 3u;
    check_eq_u32("hole_fall_ev", world_try_move(&m, FACING_RIGHT, false, rom), WORLD_EVENT_HOLE_FELL);
    check_eq_u32("hole_fall_hp_6", m.stats.hp, 6u);
    check_eq_u32("hole_fall_floor_2", m.current_floor, 2u);
    check_eq_u32("hole_fall_still_active", m.dungeon.run_outcome, RUN_ACTIVE);

    /* 4c. Hole ($0E) lethal when HP <= 4: exact ASM ($0CBF/$0D20/$3540/$3E4F)
     * descends to Floor N+1 BEFORE applying the 4 HP landing damage!
     */
    setup_arena_room(&m, 1u, 1u);
    m.dungeon.rooms[0].tiles[3][5] = TILE_HOLE;
    m.stats.hp = 4u;
    check_eq_u32("hole_lethal_ev", world_try_move(&m, FACING_RIGHT, false, rom), WORLD_EVENT_HOLE_FELL);
    check_eq_u32("hole_lethal_hp_0", m.stats.hp, 0u);
    check_eq_u32("hole_lethal_gameover", m.dungeon.run_outcome, RUN_GAME_OVER);
    check_eq_u32("hole_lethal_floor_inc", m.current_floor, 2u);

    /* 4d. Hole ($0E) on max_floor deals 4 HP damage without exceeding max_floor */
    setup_arena_room(&m, 1u, 1u);
    m.current_floor = 3u;
    m.dungeon.max_floor = 3u;
    m.stats.hp = 10u;
    m.dungeon.rooms[0].tiles[3][5] = TILE_HOLE;
    check_eq_u32("hole_max_floor_ev", world_try_move(&m, FACING_RIGHT, false, rom), WORLD_EVENT_HOLE_FELL);
    check_eq_u32("hole_max_floor_hp_6", m.stats.hp, 6u);
    check_eq_u32("hole_max_floor_clamped", m.current_floor, 3u);

    /* 4e. Crumble floor ($1F -> $0F -> $0E/$1E) and trap warning */
    setup_arena_room(&m, 1u, 1u);
    m.dungeon.rooms[0].tiles[3][5] = TILE_CRUMBLE;
    check_eq_u32("crumble_move_ev", world_try_move(&m, FACING_RIGHT, false, rom), WORLD_EVENT_MOVED);
    check_eq_u32("crumble_became_0f", m.dungeon.rooms[0].tiles[3][5], TILE_CRUMBLED);
    check_eq_u32("crumble_trap_warn", m.dungeon.warning_flags & WORLD_WARN_TRAP_FLOOR, WORLD_WARN_TRAP_FLOOR);
    /* Next step off $0F collapses it to $0E hole */
    check_eq_u32("crumble_step_off_ev", world_try_move(&m, FACING_RIGHT, false, rom), WORLD_EVENT_MOVED);
    check_eq_u32("crumble_collapsed_to_0e", m.dungeon.rooms[0].tiles[3][5], TILE_HOLE);

    /* 4e2. Continuation hole ($1E) falls just like $0E (ASM Bank 0 $2D8B class $05!) */
    setup_arena_room(&m, 1u, 1u);
    m.dungeon.rooms[0].tiles[3][5] = TILE_PILLAR_BODY; /* $1E */
    m.stats.hp = 10u;
    m.current_floor = 1u;
    m.dungeon.max_floor = 3u;
    check_eq_u32("hole_1e_fall_ev", world_try_move(&m, FACING_RIGHT, false, rom), WORLD_EVENT_HOLE_FELL);
    check_eq_u32("hole_1e_fall_hp_6", m.stats.hp, 6u);
    check_eq_u32("hole_1e_fall_floor_2", m.current_floor, 2u);

    /* 4f. Floor crack ($1D/$23): '!!' warning when facing it, directly walkable on press 1 (ASM Bank 0 $2D8B/$3622) */
    setup_arena_room(&m, 1u, 1u);
    m.dungeon.rooms[0].tiles[3][5] = TILE_CRACK;
    m.dungeon.player_facing = FACING_RIGHT;
    world_update_warnings(&m.dungeon);
    check_eq_u32("crack_warn_set", m.dungeon.warning_flags & WORLD_WARN_CRACK_AHEAD, WORLD_WARN_CRACK_AHEAD);
    /* Walking toward crack from a different facing steps directly onto it on first press (matches ASM) */
    m.dungeon.player_facing = FACING_DOWN;
    check_eq_u32("crack_direct_walk_ev", world_step(&m, INPUT_RIGHT, rom), WORLD_EVENT_MOVED);
    check_eq_u32("crack_direct_walk_col_5", m.dungeon.player_col, 5u);
    check_eq_u32("crack_direct_walk_hp_10", m.stats.hp, 10u);
}

/* 5. A-button interactions: warp round-trip, stairs descent & failure rollback, exit door. */
static void test_a_button_interactions(const DungeonRomSource *rom) {
    GameModel m;
    DungeonRomSource bad_rom = { bad_rom_read, NULL };
    uint8_t r, c;

    /* 5a. Warp tile ($20) round-trip + dark-floor reveal on landing */
    setup_arena_room(&m, 1u, 1u);
    m.dungeon.room_count    = 2u;
    m.dungeon.is_dark_floor = 1u;
    m.dungeon.warp_a_room   = 1u;
    m.dungeon.warp_b_room   = 2u;
    m.dungeon.floor_grid[4u * 8u + 4u] = 2u;
    m.dungeon.rooms[1].active   = 2u;
    m.dungeon.rooms[1].grid_row = 4u;
    m.dungeon.rooms[1].grid_col = 4u;
    for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
        m.dungeon.rooms[1].dark_rows[r] = 0x03FFu;
        for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
            m.dungeon.rooms[1].tiles[r][c] = TILE_FLOOR;
        }
    }
    m.dungeon.rooms[0].tiles[3][4] = TILE_WARP;
    m.dungeon.rooms[1].tiles[5][6] = TILE_WARP;

    check_eq_u32("warp_a_to_b_ev", world_step(&m, INPUT_A, rom), WORLD_EVENT_WARPED);
    check_eq_u32("warp_a_to_b_room", m.dungeon.active_room, 2u);
    check_eq_u32("warp_a_to_b_row", m.dungeon.player_row, 5u);
    check_eq_u32("warp_a_to_b_col", m.dungeon.player_col, 6u);
    check_eq_u32("warp_same_floor", m.current_floor, 1u);
    check_true("warp_reveals_landing_fog", !dungeon_tile_is_dark(&m.dungeon.rooms[1], 5u, 6u));
    check_true("warp_reveals_adj_fog", !dungeon_tile_is_dark(&m.dungeon.rooms[1], 4u, 5u));

    check_eq_u32("warp_b_to_a_ev", world_step(&m, INPUT_A, rom), WORLD_EVENT_WARPED);
    check_eq_u32("warp_b_to_a_room", m.dungeon.active_room, 1u);
    check_eq_u32("warp_b_to_a_row", m.dungeon.player_row, 3u);
    check_eq_u32("warp_b_to_a_col", m.dungeon.player_col, 4u);

    /* 5b. Stairs down ($10) progression & max_floor cap */
    setup_arena_room(&m, 1u, 1u);
    m.quest.quest_type = QUEST_MONSTER;
    m.quest.quest_level = 1u;
    m.current_floor = 1u;
    m.dungeon.max_floor = 3u;
    m.dungeon.rooms[0].tiles[3][4] = TILE_STAIRS_DOWN;
    check_eq_u32("stairs_descend_ev", world_step(&m, INPUT_A, rom), WORLD_EVENT_STAIRS_DESCENDED);
    check_eq_u32("stairs_floor_2", m.current_floor, 2u);
    check_eq_u32("stairs_scene_still_dungeon", m.scene, SCENE_DUNGEON);
    check_true("stairs_valid_active_room",
               m.dungeon.active_room >= 1u && m.dungeon.active_room <= m.dungeon.room_count);

    /* On max_floor, stairs A-press is a no-op */
    setup_arena_room(&m, 1u, 1u);
    m.current_floor = 3u;
    m.dungeon.max_floor = 3u;
    m.dungeon.rooms[0].tiles[3][4] = TILE_STAIRS_DOWN;
    check_eq_u32("stairs_at_max_noop", world_step(&m, INPUT_A, rom), WORLD_EVENT_NONE);
    check_eq_u32("stairs_at_max_floor_3", m.current_floor, 3u);

    /* 5c. Stairs descent with broken ROM rolls back cleanly to SCENE_GUILD */
    setup_arena_room(&m, 1u, 1u);
    m.current_floor = 1u;
    m.dungeon.max_floor = 3u;
    m.dungeon.rooms[0].tiles[3][4] = TILE_STAIRS_DOWN;
    check_eq_u32("stairs_gen_fail_ev", world_step(&m, INPUT_A, &bad_rom), WORLD_EVENT_FLOOR_GEN_FAILED);
    check_eq_u32("stairs_gen_fail_floor_rolled_back", m.current_floor, 1u);
    check_eq_u32("stairs_gen_fail_scene_guild", m.scene, SCENE_GUILD);
    check_eq_u32("stairs_gen_fail_active_room_0", m.dungeon.active_room, 0u);

    /* 5d. Exit door ($11) gated by BOTH quest_complete AND live quest_progress >= quest_target */
    setup_arena_room(&m, 1u, 1u);
    m.dungeon.rooms[0].tiles[3][4] = TILE_EXIT_DOOR;
    m.quest.quest_target = 3u;
    m.dungeon.quest_progress = 2u;
    m.dungeon.quest_complete = 0u;
    check_eq_u32("exit_door_locked_noop", world_step(&m, INPUT_A, rom), WORLD_EVENT_NONE);
    check_eq_u32("exit_door_locked_active", m.dungeon.run_outcome, RUN_ACTIVE);

    /* Even with quest_complete=1, dropping progress below target re-locks Exit Door (Bank 0 $36D5)! */
    m.dungeon.quest_complete = 1u;
    check_eq_u32("exit_door_relocked_low_progress", world_step(&m, INPUT_A, rom), WORLD_EVENT_NONE);
    check_eq_u32("exit_door_relocked_active", m.dungeon.run_outcome, RUN_ACTIVE);

    m.dungeon.quest_progress = 3u;
    check_eq_u32("exit_door_unlocked_clear", world_step(&m, INPUT_A, rom), WORLD_EVENT_QUEST_CLEARED);
    check_eq_u32("exit_door_run_cleared", m.dungeon.run_outcome, RUN_CLEARED);
    check_eq_u32("exit_door_confirm_guild", world_step(&m, INPUT_A, rom), WORLD_EVENT_RETURNED_TO_GUILD);
    check_eq_u32("exit_door_scene_guild", m.scene, SCENE_GUILD);
}

/* 6. Deterministic multi-step action sequence on real ROM-generated floor. */
static void test_deterministic_sequence(const DungeonRomSource *rom) {
    static const uint8_t SEQ[16] = {
        INPUT_RIGHT, INPUT_RIGHT, INPUT_DOWN, INPUT_LEFT,
        INPUT_UP, INPUT_UP, INPUT_RIGHT, INPUT_DOWN,
        INPUT_A, INPUT_LEFT, INPUT_DOWN, INPUT_DOWN,
        INPUT_RIGHT, INPUT_UP, INPUT_LEFT, INPUT_A
    };
    GameModel a, b;
    uint8_t i;

    game_model_init(&a);
    a.quest.quest_type  = QUEST_GOLD;
    a.quest.quest_level = 2u;
    a.stats             = base_stats_for_level(2u);
    a.current_floor     = 1u;
    a.rng_state         = 0x2468u;
    check_true("det_enter_a", dungeon_try_enter_floor(&a, rom));
    world_on_floor_entered(&a);

    game_model_init(&b);
    b.quest.quest_type  = QUEST_GOLD;
    b.quest.quest_level = 2u;
    b.stats             = base_stats_for_level(2u);
    b.current_floor     = 1u;
    b.rng_state         = 0x2468u;
    check_true("det_enter_b", dungeon_try_enter_floor(&b, rom));
    world_on_floor_entered(&b);

    for (i = 0u; i < 16u; i++) {
        WorldEvent ea = world_step(&a, SEQ[i], rom);
        WorldEvent eb = world_step(&b, SEQ[i], rom);
        check_eq_u32("det_step_event_eq", (uint32_t)ea, (uint32_t)eb);
    }
    /* Compare semantic fields directly (avoid raw memcmp over uninitialized struct padding bytes). */
    check_eq_u32("det_final_scene", a.scene, b.scene);
    check_eq_u32("det_final_floor", a.current_floor, b.current_floor);
    check_eq_u32("det_final_rng", a.rng_state, b.rng_state);
    check_eq_u32("det_final_hp", a.stats.hp, b.stats.hp);
    check_eq_u32("det_final_room", a.dungeon.active_room, b.dungeon.active_room);
    check_eq_u32("det_final_row", a.dungeon.player_row, b.dungeon.player_row);
    check_eq_u32("det_final_col", a.dungeon.player_col, b.dungeon.player_col);
    check_eq_u32("det_final_facing", a.dungeon.player_facing, b.dungeon.player_facing);
    check_eq_u32("det_final_turns", a.dungeon.turn_count, b.dungeon.turn_count);
    check_eq_u32("det_final_event", a.dungeon.last_world_event, b.dungeon.last_world_event);
    check_eq_u32("det_final_warnings", a.dungeon.warning_flags, b.dungeon.warning_flags);
    check_eq_u32("det_final_outcome", a.dungeon.run_outcome, b.dungeon.run_outcome);
    check_true("det_final_floor_grid", memcmp(a.dungeon.floor_grid, b.dungeon.floor_grid, sizeof(a.dungeon.floor_grid)) == 0);
    check_true("det_final_overlay_items", memcmp(a.dungeon.overlay_item, b.dungeon.overlay_item, sizeof(a.dungeon.overlay_item)) == 0);
    if (a.dungeon.active_room >= 1u && a.dungeon.active_room <= DUNGEON_MAX_ROOMS) {
        const DungeonRoom *ra = &a.dungeon.rooms[a.dungeon.active_room - 1u];
        const DungeonRoom *rb = &b.dungeon.rooms[b.dungeon.active_room - 1u];
        check_true("det_final_room_tiles", memcmp(ra->tiles, rb->tiles, sizeof(ra->tiles)) == 0);
        check_true("det_final_room_dark", memcmp(ra->dark_rows, rb->dark_rows, sizeof(ra->dark_rows)) == 0);
    }
}

int main(int argc, char **argv) {
    const char *rom_path = (argc > 1) ? argv[1] : "../src/game.gb";
    HostRom hr;
    DungeonRomSource rom;

    if (!load_rom(rom_path, &hr)) {
        fprintf(stderr, "ERROR: Failed to load ROM %s\n", rom_path);
        return 2;
    }
    rom.read_u8 = host_rom_read;
    rom.ctx     = &hr;

    test_movement_and_collision();
    test_room_transitions_and_fog();
    test_secret_passages();
    test_terrain_hazards_and_cracks(&rom);
    test_a_button_interactions(&rom);
    test_deterministic_sequence(&rom);

    free(hr.data);
    printf("[native_c_player_world] passed=%d, failed=%d\n", g_pass, g_fail);
    return (g_fail == 0) ? 0 : 1;
}
