/*
 * Cave Noire — Native Desktop C99 Unit Tests for Dungeon Engine
 * (c_src/tests/test_dungeon_engine.c)
 *
 * Compiles and executes directly on the host (GCC/Clang, -std=c99) with zero
 * GBDK or PyBoy dependencies. Runs the exact production `dungeon_engine.c`
 * against `src/game.gb` Bank 2/3 tables and verifies:
 *   1. Exact Konami 16-bit LCG RNG formula over all 4,567 canonical states
 *   2. State model size & layout capacity (> 255B, <= 4096B SM83 WRAM budget)
 *   3. Deterministic generation across quests, levels, floors, and seeds
 *   4. Room graph connectivity (BFS), 8x8 grid integrity, and corridor symmetry
 *   5. Terrain, player spawn, stairs, Fairy Cage/Key, warp, exit, and overlay invariants
 *   6. Darkness / fog-of-war initialization and 3x3 visibility reveal rules
 */

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "game_model.h"
#include "menu_logic.h"
#include "dungeon_engine.h"

static int g_pass_exact = 0;
static int g_pass_invariant = 0;
static int g_failures = 0;

static void check_exact(const char *name, int cond, const char *detail) {
    if (cond) {
        g_pass_exact++;
    } else {
        g_failures++;
        fprintf(stderr, "FAIL [UNIT/EXACT] %s: %s\n", name, detail);
    }
}

static void check_invariant(const char *name, int cond, const char *detail) {
    if (cond) {
        g_pass_invariant++;
    } else {
        g_failures++;
        fprintf(stderr, "FAIL [UNIT/INVARIANT] %s: %s\n", name, detail);
    }
}

typedef struct {
    const uint8_t *bytes;
    size_t         len;
} HostRom;

static uint8_t host_rom_read(uint8_t bank, uint16_t gb_addr, void *ctx) {
    const HostRom *hr = (const HostRom *)ctx;
    size_t off;
    if (bank == 0u) {
        off = (size_t)gb_addr;
    } else {
        if (gb_addr < 0x4000u || gb_addr >= 0x8000u) return 0u;
        off = (size_t)bank * 0x4000u + (size_t)(gb_addr - 0x4000u);
    }
    if (off >= hr->len) return 0u;
    return hr->bytes[off];
}

static uint8_t *load_rom(const char *path, size_t *out_len) {
    FILE *f = fopen(path, "rb");
    long sz;
    uint8_t *buf;
    if (!f) return NULL;
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return NULL; }
    sz = ftell(f);
    if (sz <= 0) { fclose(f); return NULL; }
    rewind(f);
    buf = (uint8_t *)malloc((size_t)sz);
    if (!buf) { fclose(f); return NULL; }
    if (fread(buf, 1, (size_t)sz, f) != (size_t)sz) {
        free(buf);
        fclose(f);
        return NULL;
    }
    fclose(f);
    *out_len = (size_t)sz;
    return buf;
}

/* 1. Exact Konami LCG RNG verification across all 4,567 canonical states */
static void test_konami_lcg_exact(void) {
    uint32_t s;
    int mismatches = 0;
    for (s = 0u; s < 0x11D7u; s++) {
        uint16_t st = (uint16_t)s;
        uint8_t out = dungeon_rng_next(&st, 17u);
        uint32_t exp_st = (s * 23u + 0x0929u) % 0x11D7u;
        uint8_t exp_out = (uint8_t)((exp_st & 0xFFu) % 17u);
        if (st != (uint16_t)exp_st || out != exp_out) {
            mismatches++;
        }
    }
    check_exact("lcg_all_4567_states", mismatches == 0, "state = (state*23 + 0x0929) % 0x11D7");

    /* bound == 0 maps to mod 255 */
    {
        uint16_t st1 = 0x0400u, st2 = 0x0400u;
        uint8_t a = dungeon_rng_next(&st1, 0u);
        uint8_t b = dungeon_rng_next(&st2, 255u);
        check_exact("lcg_bound0_equals_255", a == b && st1 == st2, "bound 0 must match bound 255");
    }
}

/* 2. State model size & layout manifest capacity validation */
static void test_model_capacity(void) {
    check_exact("model_exceeds_u8_manifest", sizeof(GameModel) > 255u,
                "GameModel > 255B requires 16-bit v2 layout manifest");
    check_exact("model_fits_u16_manifest", sizeof(GameModel) <= 65535u,
                "GameModel must fit 16-bit layout offsets");
    check_exact("model_fits_sm83_wram_budget", sizeof(GameModel) <= 4096u,
                "GameModel must stay within 4096B conservative SM83 WRAM ceiling");
}

/* 3. Verify floor depth & darkness tables directly against known ROM values */
static void test_floor_tables(const DungeonRomSource *rom) {
    static const uint8_t EXP_MAX_FLOORS[10] = { 8u, 12u, 15u, 18u, 24u, 29u, 35u, 39u, 39u, 39u };
    uint8_t q, lvl;
    for (q = 1u; q <= 4u; q++) {
        for (lvl = 1u; lvl <= 10u; lvl++) {
            uint8_t mf = dungeon_max_floor_for(q, lvl, rom);
            if (mf != EXP_MAX_FLOORS[lvl - 1u]) {
                char msg[96];
                snprintf(msg, sizeof(msg), "Q%u L%u got=%u exp=%u", q, lvl, mf, EXP_MAX_FLOORS[lvl - 1u]);
                check_exact("max_floor_table", 0, msg);
            } else {
                g_pass_exact++;
            }
        }
        /* Floor 1 is always lit; Floor 4 is always dark across all 4 quests */
        check_exact("floor1_lit", !dungeon_is_floor_dark(q, 1u, rom), "Floor 1 must be lit");
        check_exact("floor4_dark", dungeon_is_floor_dark(q, 4u, rom), "Floor 4 must be dark");
    }
}

/* Helper: check room has at least one cell equal to `tile_id` */
static bool room_has_tile(const DungeonRoom *rm, uint8_t tile_id) {
    uint8_t r, c;
    for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
        for (c = 0; c < DUNGEON_ROOM_COLS; c++) {
            if (rm->tiles[r][c] == tile_id) return true;
        }
    }
    return false;
}

/* Helper: check room has an overlay matching `overlay_byte` */
static bool room_has_overlay(const DungeonState *d, const DungeonRoom *rm, uint8_t overlay_byte) {
    uint8_t r, c;
    for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
        for (c = 0; c < DUNGEON_ROOM_COLS; c++) {
            uint8_t t = rm->tiles[r][c];
            if ((t & DUNGEON_OVERLAY_FLAG) != 0u) {
                uint8_t slot = (uint8_t)(t & 0x7Fu);
                if (slot < DUNGEON_MAX_OVERLAYS && d->overlay_item[slot] == overlay_byte) {
                    return true;
                }
            }
        }
    }
    return false;
}

/* Helper: verify comprehensive invariants on a generated floor */
static void verify_floor_invariants(const GameModel *m, const char *tag) {
    const DungeonState *d = &m->dungeon;
    uint8_t grid_seen[DUNGEON_MAX_ROOMS];
    uint8_t visited[DUNGEON_MAX_ROOMS];
    uint8_t queue[DUNGEON_MAX_ROOMS];
    uint8_t q_head = 0u, q_tail = 0u;
    uint8_t i, r, c;
    uint8_t total_overlays = 0u;

    static const int8_t  DR[4]  = { -1,  0,  1,  0 };
    static const int8_t  DC[4]  = {  0,  1,  0, -1 };
    static const uint8_t OPP[4] = { DIR_SOUTH, DIR_WEST, DIR_NORTH, DIR_EAST };

    check_invariant(tag, d->room_count >= 1u && d->room_count <= DUNGEON_MAX_ROOMS, "room_count in 1..9");
    check_invariant(tag, d->start_room >= 1u && d->start_room <= d->room_count, "start_room in range");
    check_invariant(tag, d->active_room == d->start_room, "active_room starts at start_room");
    check_invariant(tag, d->stairs_room >= 1u && d->stairs_room <= d->room_count, "stairs_room in range");
    check_invariant(tag, d->exit_room >= 1u && d->exit_room <= d->room_count, "exit_room in range");

    /* Each active room appears exactly once on 8x8 floor_grid at its recorded coords */
    memset(grid_seen, 0, sizeof(grid_seen));
    for (r = 0; r < DUNGEON_GRID_DIM; r++) {
        for (c = 0; c < DUNGEON_GRID_DIM; c++) {
            uint8_t rid = d->floor_grid[r * 8u + c];
            if (rid != 0u) {
                if (rid > d->room_count) {
                    check_invariant(tag, 0, "floor_grid contains room_id > room_count");
                } else {
                    grid_seen[rid - 1u]++;
                    if (d->rooms[rid - 1u].grid_row != r || d->rooms[rid - 1u].grid_col != c) {
                        check_invariant(tag, 0, "room grid_row/grid_col mismatches floor_grid");
                    }
                }
            }
        }
    }
    {
        int all_once = 1;
        for (i = 0; i < d->room_count; i++) {
            if (grid_seen[i] != 1u || d->rooms[i].active != (uint8_t)(i + 1u)) {
                all_once = 0;
            }
        }
        check_invariant(tag, all_once, "every active room appears once on floor_grid");
    }

    /* Exit symmetry, corridor alignment, open door tiles, secret cursor bounds */
    {
        int exits_ok = 1;
        for (i = 0; i < d->room_count; i++) {
            const DungeonRoom *rm = &d->rooms[i];
            uint8_t all_ex = (uint8_t)(rm->open_exits | rm->secret_exits);
            uint8_t dir;
            if ((rm->open_exits & rm->secret_exits) != 0u) {
                exits_ok = 0;
            }
            for (dir = 0; dir < 4u; dir++) {
                uint8_t bit = (uint8_t)(1u << dir);
                if ((all_ex & bit) == 0u) continue;
                {
                    int16_t nr = (int16_t)rm->grid_row + (int16_t)DR[dir];
                    int16_t nc = (int16_t)rm->grid_col + (int16_t)DC[dir];
                    if (nr < 0 || nr >= 8 || nc < 0 || nc >= 8) { exits_ok = 0; continue; }
                    {
                        uint8_t n_rid = d->floor_grid[(uint8_t)nr * 8u + (uint8_t)nc];
                        if (n_rid < 1u || n_rid > d->room_count) { exits_ok = 0; continue; }
                        {
                            const DungeonRoom *nb = &d->rooms[n_rid - 1u];
                            uint8_t nb_all = (uint8_t)(nb->open_exits | nb->secret_exits);
                            if ((nb_all & (uint8_t)(1u << OPP[dir])) == 0u) exits_ok = 0;
                            if (rm->corridor_pos[dir] != nb->corridor_pos[OPP[dir]]) exits_ok = 0;
                        }
                    }
                }
                if (rm->open_exits & bit) {
                    uint8_t pos = rm->corridor_pos[dir];
                    uint8_t edge_tile = 0u;
                    if (dir == DIR_NORTH && pos < 10u) edge_tile = rm->tiles[0][pos];
                    else if (dir == DIR_SOUTH && pos < 10u) edge_tile = rm->tiles[7][pos];
                    else if (dir == DIR_EAST && pos < 8u) edge_tile = rm->tiles[pos][9];
                    else if (dir == DIR_WEST && pos < 8u) edge_tile = rm->tiles[pos][0];
                    if (edge_tile != TILE_FLOOR) exits_ok = 0;
                } else {
                    if (rm->secret_cursor_row[dir] >= DUNGEON_ROOM_ROWS ||
                        rm->secret_cursor_col[dir] >= DUNGEON_ROOM_COLS) {
                        exits_ok = 0;
                    }
                }
            }
        }
        check_invariant(tag, exits_ok, "symmetric exits, aligned corridors, carved open doors & valid secret cursors");
    }

    /* BFS connectivity from start_room via exits + warp pair must reach all rooms */
    memset(visited, 0, sizeof(visited));
    visited[d->start_room - 1u] = 1u;
    queue[q_tail++] = d->start_room;
    while (q_head < q_tail) {
        uint8_t cur_id = queue[q_head++];
        const DungeonRoom *rm = &d->rooms[cur_id - 1u];
        uint8_t all_ex = (uint8_t)(rm->open_exits | rm->secret_exits);
        uint8_t dir;
        for (dir = 0; dir < 4u; dir++) {
            if ((all_ex & (uint8_t)(1u << dir)) == 0u) continue;
            {
                int16_t nr = (int16_t)rm->grid_row + (int16_t)DR[dir];
                int16_t nc = (int16_t)rm->grid_col + (int16_t)DC[dir];
                if (nr >= 0 && nr < 8 && nc >= 0 && nc < 8) {
                    uint8_t n_rid = d->floor_grid[(uint8_t)nr * 8u + (uint8_t)nc];
                    if (n_rid >= 1u && n_rid <= d->room_count && !visited[n_rid - 1u]) {
                        visited[n_rid - 1u] = 1u;
                        queue[q_tail++] = n_rid;
                    }
                }
            }
        }
        /* Warp pair also connects warp_a <-> warp_b */
        if (d->warp_a_room >= 1u && d->warp_a_room <= d->room_count &&
            d->warp_b_room >= 1u && d->warp_b_room <= d->room_count) {
            uint8_t dest = 0u;
            if (cur_id == d->warp_a_room) dest = d->warp_b_room;
            else if (cur_id == d->warp_b_room) dest = d->warp_a_room;
            if (dest != 0u && !visited[dest - 1u]) {
                visited[dest - 1u] = 1u;
                queue[q_tail++] = dest;
            }
        }
    }
    check_invariant(tag, q_tail == d->room_count, "all rooms reachable from start_room via BFS");

    /* Player spawn is in bounds and on walkable terrain */
    {
        const DungeonRoom *srm = &d->rooms[d->start_room - 1u];
        int in_bounds = (d->player_row < DUNGEON_ROOM_ROWS && d->player_col < DUNGEON_ROOM_COLS);
        int walkable = in_bounds && dungeon_tile_is_walkable(srm->tiles[d->player_row][d->player_col], d);
        check_invariant(tag, walkable, "player spawn in bounds on walkable tile");
    }

    /* Stairs down present on floor < max_floor (unless Fairy Cage shares stairs_room) */
    if (m->current_floor < d->max_floor) {
        const DungeonRoom *strm = &d->rooms[d->stairs_room - 1u];
        bool has_stairs = room_has_tile(strm, TILE_STAIRS_DOWN);
        bool fairy_overlap = (m->quest.quest_type == QUEST_FAIRY &&
                              d->stairs_room == d->fairy_room &&
                              room_has_tile(strm, TILE_FAIRY_CAGE));
        check_invariant(tag, has_stairs || fairy_overlap, "stairs down placed on floor < max_floor");
    } else {
        /* Final floor uses template 0x07 and omits stairs down */
        int final_ok = 1;
        for (i = 0; i < d->room_count; i++) {
            if (d->rooms[i].template_id != 0x07u || room_has_tile(&d->rooms[i], TILE_STAIRS_DOWN)) {
                final_ok = 0;
            }
        }
        check_invariant(tag, final_ok, "final floor uses template $07 and has no stairs down");
    }

    /* Overlay slot integrity across all rooms */
    {
        int ov_ok = 1;
        for (i = 0; i < d->room_count; i++) {
            for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
                for (c = 0; c < DUNGEON_ROOM_COLS; c++) {
                    uint8_t t = d->rooms[i].tiles[r][c];
                    if ((t & DUNGEON_OVERLAY_FLAG) != 0u) {
                        uint8_t slot = (uint8_t)(t & 0x7Fu);
                        if (slot == 0u || slot >= DUNGEON_MAX_OVERLAYS || d->overlay_item[slot] == 0u) {
                            ov_ok = 0;
                        }
                        total_overlays++;
                    }
                }
            }
        }
        check_invariant(tag, ov_ok && total_overlays == d->overlay_count,
                        "overlay tiles reference valid non-zero slots matching overlay_count");
    }

    /* Visibility rules: lit floor has 0 dark bits; dark floor reveals 3x3 around spawn */
    if (!d->is_dark_floor) {
        int all_lit = 1;
        for (i = 0; i < d->room_count; i++) {
            for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
                if (d->rooms[i].dark_rows[r] != 0u) all_lit = 0;
            }
        }
        check_invariant(tag, all_lit, "lit floor has zero dark cells");
    } else {
        const DungeonRoom *srm = &d->rooms[d->start_room - 1u];
        int dark_ok = 1;
        for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
            for (c = 0; c < DUNGEON_ROOM_COLS; c++) {
                int dr = (int)r - (int)d->player_row;
                int dc = (int)c - (int)d->player_col;
                bool in_3x3 = (dr >= -1 && dr <= 1 && dc >= -1 && dc <= 1);
                bool is_dark = dungeon_tile_is_dark(srm, r, c);
                if (in_3x3 && is_dark) dark_ok = 0;
                if (!in_3x3 && !is_dark) dark_ok = 0;
            }
        }
        /* Non-start rooms must remain fully dark */
        for (i = 0; i < d->room_count; i++) {
            if ((uint8_t)(i + 1u) == d->start_room) continue;
            for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
                if (d->rooms[i].dark_rows[r] != 0x03FFu) dark_ok = 0;
            }
        }
        check_invariant(tag, dark_ok, "dark floor reveals exact 3x3 around spawn and hides rest");
    }
}

/* 4. Broad matrix: determinism + connectivity + terrain/placement/visibility invariants */
static void test_generation_matrix(const DungeonRomSource *rom) {
    static const uint8_t  LEVELS[4] = { 1u, 4u, 7u, 10u };
    static const uint16_t SEEDS[4]  = { 0x0042u, 0x0515u, 0x0C3Au, 0x1100u };
    uint8_t q, li, fi, si;

    for (q = 1u; q <= 4u; q++) {
        for (li = 0; li < 4u; li++) {
            uint8_t lvl = LEVELS[li];
            uint8_t max_fl = dungeon_max_floor_for(q, lvl, rom);
            uint8_t floors[5];
            floors[0] = 1u;
            floors[1] = 3u;
            floors[2] = 4u;      /* Dark floor across all quests */
            floors[3] = 7u;      /* Deeper multi-room floor */
            floors[4] = max_fl;  /* Final floor override ($07, no stairs) */

            for (fi = 0; fi < 5u; fi++) {
                uint8_t fl = floors[fi];
                for (si = 0; si < 4u; si++) {
                    GameModel a, b;
                    char tag[64];
                    snprintf(tag, sizeof(tag), "Q%u_L%u_F%u_S%04X", q, lvl, fl, SEEDS[si]);

                    game_model_init(&a);
                    game_model_init(&b);
                    a.quest.quest_type = b.quest.quest_type = q;
                    a.quest.quest_level = b.quest.quest_level = lvl;
                    a.current_floor = b.current_floor = fl;
                    a.rng_state = b.rng_state = SEEDS[si];

                    check_exact(tag, dungeon_generate_floor(&a, rom), "generate floor A");
                    check_exact(tag, dungeon_generate_floor(&b, rom), "generate floor B");
                    check_exact(tag,
                                memcmp(&a.dungeon, &b.dungeon, sizeof(DungeonState)) == 0 &&
                                a.rng_state == b.rng_state,
                                "identical seed produces byte-identical DungeonState & post-RNG");

                    verify_floor_invariants(&a, tag);
                }
            }
        }
    }
}

/* 5. Quest-specific placement rules (Fairy Cage+Key, Gold piles, Exit Door, Warp pair, Reveal Room) */
static void test_special_placement_rules(const DungeonRomSource *rom) {
    GameModel m;

    /* Fairy Quest L1 Floor 3: bonus nibble == 10 -> Fairy Cage ($22) + Key ($14) */
    game_model_init(&m);
    m.quest.quest_type = QUEST_FAIRY;
    m.quest.quest_level = 1u;
    m.current_floor = 3u;
    m.rng_state = 0x0333u;
    check_exact("fairy_f3_gen", dungeon_generate_floor(&m, rom), "generate Fairy L1 F3");
    check_exact("fairy_f3_cage",
                room_has_tile(&m.dungeon.rooms[m.dungeon.fairy_room - 1u], TILE_FAIRY_CAGE),
                "Fairy L1 F3 must place Fairy Cage ($22) in fairy_room");
    check_exact("fairy_f3_key",
                room_has_overlay(&m.dungeon, &m.dungeon.rooms[m.dungeon.key_room - 1u], ITEM_KEY),
                "Fairy L1 F3 must place exposed Key ($14) in key_room");

    /* Gold Quest L1 Floor 3 (bonus nibble == 0): slot 0 is guaranteed exposed Gold ($10) */
    game_model_init(&m);
    m.quest.quest_type = QUEST_GOLD;
    m.quest.quest_level = 1u;
    m.current_floor = 3u;
    m.rng_state = 0x0222u;
    check_exact("gold_f3_gen", dungeon_generate_floor(&m, rom), "generate Gold L1 F3");
    {
        bool found_gold = false;
        uint8_t i;
        for (i = 0; i < m.dungeon.room_count; i++) {
            if (room_has_overlay(&m.dungeon, &m.dungeon.rooms[i], ITEM_GOLD_A)) {
                found_gold = true;
            }
        }
        check_invariant("gold_f3_exposed_gold", found_gold, "Gold quest places exposed gold pile ($10)");
    }

    /* Quest complete -> Exit Door ($11) placed in exit_room */
    game_model_init(&m);
    m.quest.quest_type = QUEST_MONSTER;
    m.quest.quest_level = 1u;
    m.current_floor = 1u;
    m.rng_state = 0x0111u;
    m.dungeon.quest_complete = 1u;
    check_exact("exit_door_gen", dungeon_generate_floor(&m, rom), "generate completed quest floor");
    check_exact("exit_door_present",
                room_has_tile(&m.dungeon.rooms[m.dungeon.exit_room - 1u], TILE_EXIT_DOOR),
                "quest_complete must place Exit Door ($11) in exit_room");

    /* Warp pair check on deep floor (layout_tier >= 6, e.g. Monster L1 F8 -> tier 8) */
    game_model_init(&m);
    m.quest.quest_type = QUEST_MONSTER;
    m.quest.quest_level = 1u;
    m.current_floor = 8u;
    m.rng_state = 0x0444u;
    check_exact("warp_f8_gen", dungeon_generate_floor(&m, rom), "generate deep floor with warps");
    if (m.dungeon.warp_a_room != DUNGEON_ROOM_NONE && m.dungeon.warp_b_room != DUNGEON_ROOM_NONE) {
        check_exact("warp_a_placed",
                    room_has_tile(&m.dungeon.rooms[m.dungeon.warp_a_room - 1u], TILE_WARP),
                    "warp_a_room contains TILE_WARP ($20)");
        check_exact("warp_b_placed",
                    room_has_tile(&m.dungeon.rooms[m.dungeon.warp_b_room - 1u], TILE_WARP),
                    "warp_b_room contains TILE_WARP ($20)");
    }

    /* dungeon_reveal_room clears all darkness bits on a dark floor */
    game_model_init(&m);
    m.quest.quest_type = QUEST_ORB;
    m.quest.quest_level = 1u;
    m.current_floor = 4u;
    m.rng_state = 0x0555u;
    check_exact("dark_reveal_gen", dungeon_generate_floor(&m, rom), "generate dark floor");
    check_exact("dark_flag_set", m.dungeon.is_dark_floor == 1u, "Floor 4 is dark");
    dungeon_reveal_room(&m.dungeon.rooms[m.dungeon.start_room - 1u]);
    {
        uint8_t r;
        int cleared = 1;
        for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
            if (m.dungeon.rooms[m.dungeon.start_room - 1u].dark_rows[r] != 0u) cleared = 0;
        }
        check_exact("reveal_room_clears_fog", cleared, "dungeon_reveal_room clears all fog bits");
    }

    /* Seed sensitivity on multi-layout floor (Floor 3, layout_count >= 4) */
    {
        GameModel x, y;
        game_model_init(&x);
        game_model_init(&y);
        x.quest.quest_type = y.quest.quest_type = QUEST_MONSTER;
        x.quest.quest_level = y.quest.quest_level = 4u;
        x.current_floor = y.current_floor = 3u;
        x.rng_state = 0x0010u;
        y.rng_state = 0x0999u;
        dungeon_generate_floor(&x, rom);
        dungeon_generate_floor(&y, rom);
        check_invariant("different_seeds_vary_dungeon",
                        memcmp(&x.dungeon, &y.dungeon, sizeof(DungeonState)) != 0,
                        "distinct RNG seeds generate distinct multi-room floors");
    }
}

/* 6. Regression coverage for generation failure paths & safe scene fallback */
static void test_generation_failure_handling(const uint8_t *rom_bytes, size_t rom_len, const DungeonRomSource *valid_rom) {
    GameModel m;
    DungeonRomSource null_fn_rom = { NULL, NULL };
    uint8_t *bad_bytes = (uint8_t *)malloc(rom_len);
    HostRom bad_hr;
    DungeonRomSource bad_rom;
    uint16_t layout_tbl, layout_ptr;

    check_exact("alloc_bad_rom", bad_bytes != NULL, "malloc corrupted ROM copy");
    if (!bad_bytes) return;
    bad_hr.bytes = bad_bytes;
    bad_hr.len = rom_len;
    bad_rom.read_u8 = host_rom_read;
    bad_rom.ctx = &bad_hr;

    /* 6a. NULL model, NULL rom, NULL read_u8 callback */
    check_exact("fail_null_model", !dungeon_generate_floor(NULL, valid_rom), "NULL model rejected");
    check_exact("fail_try_enter_null_model", !dungeon_try_enter_floor(NULL, valid_rom), "NULL model rejected");

    game_model_init(&m);
    m.scene = SCENE_DUNGEON_READY;
    m.quest.quest_type = QUEST_MONSTER;
    m.quest.quest_level = 1u;
    check_exact("fail_null_rom", !dungeon_try_enter_floor(&m, NULL), "NULL rom fails cleanly");
    check_exact("fail_null_rom_fallback",
                m.scene == SCENE_GUILD && m.dungeon.active_room == 0u && m.dungeon.room_count == 0u,
                "NULL rom falls back to SCENE_GUILD with clean dungeon state");

    m.scene = SCENE_DUNGEON_READY;
    check_exact("fail_null_callback", !dungeon_try_enter_floor(&m, &null_fn_rom), "NULL callback fails cleanly");
    check_exact("fail_null_callback_fallback",
                m.scene == SCENE_GUILD && m.dungeon.active_room == 0u,
                "NULL callback never enters SCENE_DUNGEON");

    /* Helper: locate Bank 3 layout tier 1 entry 0 (used by Q1 L1 F1) */
    layout_tbl = (uint16_t)(rom_bytes[3u * 0x4000u + 2u] | ((uint16_t)rom_bytes[3u * 0x4000u + 3u] << 8));
    layout_ptr = (uint16_t)(rom_bytes[3u * 0x4000u + (layout_tbl - 0x4000u)] |
                            ((uint16_t)rom_bytes[3u * 0x4000u + (layout_tbl - 0x4000u) + 1u] << 8));

    /* 6b. layout_count == 0 */
    memcpy(bad_bytes, rom_bytes, rom_len);
    bad_bytes[3u * 0x4000u + (0x4014u - 0x4000u) + 1u] = 0u;
    game_model_init(&m);
    m.scene = SCENE_DUNGEON_READY;
    m.quest.quest_type = QUEST_MONSTER;
    m.quest.quest_level = 1u;
    check_exact("fail_zero_layout_count", !dungeon_try_enter_floor(&m, &bad_rom), "layout_count==0 rejected");
    check_exact("fail_zero_layout_fallback",
                m.scene == SCENE_GUILD && m.dungeon.active_room == 0u && m.dungeon.room_count == 0u,
                "zero layout_count falls back safely");

    /* 6c. room_count == 0 and room_count == 10 (> DUNGEON_MAX_ROOMS) */
    memcpy(bad_bytes, rom_bytes, rom_len);
    bad_bytes[3u * 0x4000u + (layout_ptr - 0x4000u) + 0u] = 0u;
    m.scene = SCENE_DUNGEON_READY;
    check_exact("fail_room_count_0", !dungeon_try_enter_floor(&m, &bad_rom), "room_count==0 rejected");
    check_exact("fail_room_count_0_fallback",
                m.scene == SCENE_GUILD && m.dungeon.active_room == 0u && m.dungeon.room_count == 0u,
                "room_count==0 falls back cleanly");

    bad_bytes[3u * 0x4000u + (layout_ptr - 0x4000u) + 0u] = 10u;
    m.scene = SCENE_DUNGEON_READY;
    check_exact("fail_room_count_10", !dungeon_try_enter_floor(&m, &bad_rom), "room_count==10 rejected");
    check_exact("fail_room_count_10_fallback",
                m.scene == SCENE_GUILD && m.dungeon.active_room == 0u && m.dungeon.room_count == 0u,
                "room_count==10 falls back cleanly");

    /* 6d. Invalid start_room (> room_count or 0) */
    memcpy(bad_bytes, rom_bytes, rom_len);
    bad_bytes[3u * 0x4000u + (layout_ptr - 0x4000u) + 1u] = 0u;
    m.scene = SCENE_DUNGEON_READY;
    check_exact("fail_start_room_0", !dungeon_try_enter_floor(&m, &bad_rom), "start_room==0 rejected");
    check_exact("fail_start_room_0_fallback",
                m.scene == SCENE_GUILD && m.dungeon.active_room == 0u,
                "start_room==0 falls back cleanly");

    bad_bytes[3u * 0x4000u + (layout_ptr - 0x4000u) + 1u] = 5u;
    m.scene = SCENE_DUNGEON_READY;
    check_exact("fail_start_room_oob", !dungeon_try_enter_floor(&m, &bad_rom), "start_room>room_count rejected");
    check_exact("fail_start_room_oob_fallback",
                m.scene == SCENE_GUILD && m.dungeon.active_room == 0u,
                "start_room>room_count falls back cleanly");

    /* 6e. Corrupted 8x8 floor_grid bitmask (fewer bits set than room_count) */
    memcpy(bad_bytes, rom_bytes, rom_len);
    memset(&bad_bytes[3u * 0x4000u + (layout_ptr - 0x4000u) + 8u], 0, 8u);
    m.scene = SCENE_DUNGEON_READY;
    check_exact("fail_corrupt_grid_mask", !dungeon_try_enter_floor(&m, &bad_rom), "empty grid bitmask rejected");
    check_exact("fail_corrupt_grid_fallback",
                m.scene == SCENE_GUILD && m.dungeon.active_room == 0u && m.dungeon.room_count == 0u,
                "corrupt bitmask rolls back dungeon state");

    /* 6f. Out-of-bounds player spawn coordinate (row 15, col 15) */
    memcpy(bad_bytes, rom_bytes, rom_len);
    {
        /* Corrupt every room feature record byte 0 (spawn coord) to 0xFA (col=15, row=10) */
        uint16_t t;
        for (t = 0u; t < 64u; t++) {
            uint16_t rec = (uint16_t)(bad_bytes[3u * 0x4000u + (0x5655u - 0x4000u) + t * 2u] |
                                      ((uint16_t)bad_bytes[3u * 0x4000u + (0x5655u - 0x4000u) + t * 2u + 1u] << 8));
            if (rec >= 0x4000u && rec < 0x8000u) {
                bad_bytes[3u * 0x4000u + (rec - 0x4000u)] = 0xFAu;
            }
        }
    }
    m.scene = SCENE_DUNGEON_READY;
    check_exact("fail_oob_spawn", !dungeon_try_enter_floor(&m, &bad_rom), "out-of-bounds spawn rejected");
    check_exact("fail_oob_spawn_fallback",
                m.scene == SCENE_GUILD && m.dungeon.active_room == 0u && m.dungeon.room_count == 0u,
                "out-of-bounds spawn falls back to SCENE_GUILD with clean state");

    /* 6g. Recovery: valid generation succeeds cleanly after failure fallback */
    m.scene = SCENE_DUNGEON_READY;
    m.rng_state = 0x0456u;
    check_exact("recover_after_failure", dungeon_try_enter_floor(&m, valid_rom), "valid generation recovers cleanly");
    check_exact("recover_enters_dungeon",
                m.scene == SCENE_DUNGEON && m.dungeon.active_room == m.dungeon.start_room && m.dungeon.room_count >= 1u,
                "recovery enters SCENE_DUNGEON with valid active room");

    free(bad_bytes);
}

int main(int argc, char **argv) {
    const char *rom_path = (argc > 1) ? argv[1] : "../src/game.gb";
    size_t rom_len = 0;
    uint8_t *rom_bytes = load_rom(rom_path, &rom_len);
    HostRom hr;
    DungeonRomSource rom;

    check_exact("rom_loaded", rom_bytes != NULL && rom_len == 131072u, "src/game.gb 128KB required");
    if (!rom_bytes) {
        return 1;
    }

    hr.bytes = rom_bytes;
    hr.len = rom_len;
    rom.read_u8 = host_rom_read;
    rom.ctx = &hr;

    test_konami_lcg_exact();
    test_model_capacity();
    test_floor_tables(&rom);
    test_generation_matrix(&rom);
    test_special_placement_rules(&rom);
    test_generation_failure_handling(rom_bytes, rom_len, &rom);

    free(rom_bytes);
    printf("[native_c_dungeon_tests] passed=%d (EXACT=%d, INVARIANT=%d), failed=%d (sizeof(GameModel)=%uB)\n",
           g_pass_exact + g_pass_invariant, g_pass_exact, g_pass_invariant, g_failures,
           (unsigned)sizeof(GameModel));
    return (g_failures == 0) ? 0 : 1;
}
