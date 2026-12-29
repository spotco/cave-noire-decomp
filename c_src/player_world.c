/*
 * Cave Noire — Portable C99 Player & World Interaction (c_src/player_world.c)
 *
 * Faithful humanized C99 port of Konami's Cave Noire dungeon movement and
 * world-interaction rules:
 *   - Bank 0 $2DB5-$2E00 : Room-local <-> floor-global coordinate conversion
 *   - Bank 0 $3392-$368F : Input priority, facing updates, directional moves,
 *                          secret-cursor hit detection, solid collision
 *   - Bank 0 $3696-$3742 : A-button current-tile interaction (stairs/warp/exit)
 *   - Bank 0 $3743-$3791 : Proximity warnings ('?', '!!', $0F floor)
 *   - Bank 0 $3E89-$3FFF & Bank 1 $4000-$4089 : Secret passage carving
 *   - Bank 1 $408A-$415B : Paired-room warp teleport
 *   - Bank 1 $6902-$695E & Bank 0 $3540 : Lava death, 4-HP hole fall, crumble
 *
 * ZERO GBDK / hardware dependencies: compiles identically under GBDK-2020/SDCC
 * (ROM Bank 8) and desktop GCC/Clang (-std=c99 -Wall -Wextra -Werror).
 */

#include <stddef.h>
#include "player_world.h"
#include "dungeon_common.h"

/* Bank-safe helpers: when caller provides explicit Bank 0 trampolines (GBDK),
 * dispatch through them; on native builds (NULL), call Bank 8 functions directly.
 * Zero mutable globals — 100% reentrant across independent game instances.
 */
static bool call_gen_floor(GameModel *m, const DungeonRomSource *rom, WorldGenFloorFn fn) {
    if (fn != NULL) {
        return fn(m, rom);
    }
    return dungeon_generate_floor(m, rom);
}

static void call_state_clear(DungeonState *d, WorldStateClearFn fn) {
    if (fn != NULL) {
        fn(d);
        return;
    }
    dungeon_state_clear(d);
}

/* Directional deltas indexed by PlayerFacing (exact Bank 0 $368E table):
 *   0=RIGHT (0,+1), 1=LEFT (0,-1), 2=UP (-1,0), 3=DOWN (+1,0)
 */
static const int8_t FACING_DR[4] = {  0,  0, -1,  1 };
static const int8_t FACING_DC[4] = {  1, -1,  0,  0 };

/* Cardinal grid deltas indexed by DungeonDir (0=N, 1=E, 2=S, 3=W). */
static const int8_t  DIR_DR[4]  = { -1,  0,  1,  0 };
static const int8_t  DIR_DC[4]  = {  0,  1,  0, -1 };
static const uint8_t DIR_OPP[4] = { DIR_SOUTH, DIR_WEST, DIR_NORTH, DIR_EAST };

/* Exact Bank 1 $402D (N/S) and $4086 (E/W) carved secret-corridor tile LUTs. */
static const uint8_t NS_CARVE_TILES[4] = { 0x09u, 0x26u, 0x27u, 0x24u };
static const uint8_t EW_CARVE_TILES[4] = { 0x09u, 0x28u, 0x29u, 0x25u };

static bool is_crack_tile(uint8_t raw_tile) {
    return (raw_tile == TILE_CRACK || raw_tile == TILE_CRACK_RAW);
}

static bool is_valid_room_id(const DungeonState *d, uint8_t room_id) {
    return (room_id >= 1u && room_id <= d->room_count && room_id <= DUNGEON_MAX_ROOMS);
}

/* True if (r, c) in `rm` is a non-overlay solid wall (matching Bank 1 $4000/$4031).
 * Out-of-bounds lateral neighbors are treated as solid walls (matching $00 padding).
 */
static bool is_carve_wall_neighbor(const DungeonState *d, const DungeonRoom *rm, int16_t r, int16_t c) {
    uint8_t raw;
    if (r < 0 || r >= (int16_t)DUNGEON_ROOM_ROWS ||
        c < 0 || c >= (int16_t)DUNGEON_ROOM_COLS) {
        return true;
    }
    raw = rm->tiles[(uint8_t)r][(uint8_t)c];
    if ((raw & DUNGEON_OVERLAY_FLAG) != 0u) {
        return false;
    }
    return ((cn_tile_class(raw, d) & 0x80u) != 0u);
}

static bool tile_blocks_movement(uint8_t raw_tile, const DungeonState *d) {
    /* Exact Bank 0 $2D8B/$3625: solid iff class bit 7 is set.
     * Note: $1E has class $05 (continuation hole below $0E/$1E/$1D/$23), NOT a solid wall!
     */
    return ((cn_tile_class(raw_tile, d) & 0x80u) != 0u);
}

static bool is_crack_ahead_in_room(const DungeonState *d, uint8_t facing) {
    const DungeonRoom *rm;
    int16_t nr, nc;

    if (!is_valid_room_id(d, d->active_room)) {
        return false;
    }
    facing &= 3u;
    rm = &d->rooms[d->active_room - 1u];
    nr = (int16_t)d->player_row + (int16_t)FACING_DR[facing];
    nc = (int16_t)d->player_col + (int16_t)FACING_DC[facing];
    if (nr < 0 || nr >= (int16_t)DUNGEON_ROOM_ROWS ||
        nc < 0 || nc >= (int16_t)DUNGEON_ROOM_COLS) {
        return false;
    }
    return is_crack_tile(rm->tiles[(uint8_t)nr][(uint8_t)nc]);
}

void world_update_warnings(DungeonState *d) {
    const DungeonRoom *rm;
    uint8_t flags = WORLD_WARN_NONE;
    uint8_t dir;

    if (d == NULL || !is_valid_room_id(d, d->active_room)) {
        if (d != NULL) {
            d->warning_flags = WORLD_WARN_NONE;
        }
        return;
    }
    rm = &d->rooms[d->active_room - 1u];

    /* 1. Secret passage proximity ('?', Bank 0 $3743: Chebyshev distance <= 1). */
    for (dir = 0u; dir < 4u; dir++) {
        uint8_t sr = rm->secret_cursor_row[dir];
        uint8_t sc = rm->secret_cursor_col[dir];
        if (sr != DUNGEON_CURSOR_NONE && sc != DUNGEON_CURSOR_NONE) {
            int16_t dr = (int16_t)sr - (int16_t)d->player_row;
            int16_t dc = (int16_t)sc - (int16_t)d->player_col;
            if (dr < 0) dr = (int16_t)(-dr);
            if (dc < 0) dc = (int16_t)(-dc);
            if (dr <= 1 && dc <= 1) {
                flags |= WORLD_WARN_SECRET_NEAR;
                break;
            }
        }
    }

    /* 2. Standing on crumbled trap floor ($0F, Bank 0 $3772). */
    if (d->player_row < DUNGEON_ROOM_ROWS && d->player_col < DUNGEON_ROOM_COLS) {
        if (rm->tiles[d->player_row][d->player_col] == TILE_CRUMBLED) {
            flags |= WORLD_WARN_TRAP_FLOOR;
        }
    }

    /* 3. Facing a floor crack ($1D/$23, Bank 0 $3787 / $2F3F). */
    if (is_crack_ahead_in_room(d, d->player_facing)) {
        flags |= WORLD_WARN_CRACK_AHEAD;
    }

    d->warning_flags = flags;
}

void world_on_floor_entered(GameModel *m) {
    if (m == NULL) {
        return;
    }
    m->dungeon.crack_tap_dir   = WORLD_FACING_NONE;
    m->dungeon.crack_tap_timer = 0u;
    m->dungeon.view_dirty      = VIEW_DIRTY_ALL;
    m->dungeon.visited_rooms   = is_valid_room_id(&m->dungeon, m->dungeon.active_room)
        ? (uint16_t)(1u << (m->dungeon.active_room - 1u))
        : 0u;
    world_update_warnings(&m->dungeon);
}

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
) {
    const DungeonRoom *rm;
    int16_t g_row, g_col;
    uint8_t grid_r, grid_c, local_r, local_c, dest_room;

    if (d == NULL || !is_valid_room_id(d, start_room)) {
        return false;
    }
    if (start_row >= DUNGEON_ROOM_ROWS || start_col >= DUNGEON_ROOM_COLS) {
        return false;
    }

    facing &= 3u;
    rm = &d->rooms[start_room - 1u];

    /* Floor-global coordinates (Bank 0 $2DB5): 8 rows per room, 10 cols per room. */
    g_row = (int16_t)rm->grid_row * (int16_t)DUNGEON_ROOM_ROWS + (int16_t)start_row +
            (int16_t)FACING_DR[facing] * (int16_t)steps;
    g_col = (int16_t)rm->grid_col * (int16_t)DUNGEON_ROOM_COLS + (int16_t)start_col +
            (int16_t)FACING_DC[facing] * (int16_t)steps;

    if (g_row < 0 || g_row >= (int16_t)(DUNGEON_GRID_DIM * DUNGEON_ROOM_ROWS) ||
        g_col < 0 || g_col >= (int16_t)(DUNGEON_GRID_DIM * DUNGEON_ROOM_COLS)) {
        return false;
    }

    /* Decode global -> (grid_r, grid_c, local_r, local_c) (Bank 0 $2DDC). */
    grid_r  = (uint8_t)((uint16_t)g_row / DUNGEON_ROOM_ROWS);
    local_r = (uint8_t)((uint16_t)g_row % DUNGEON_ROOM_ROWS);
    grid_c  = (uint8_t)((uint16_t)g_col / DUNGEON_ROOM_COLS);
    local_c = (uint8_t)((uint16_t)g_col % DUNGEON_ROOM_COLS);

    dest_room = d->floor_grid[grid_r * DUNGEON_GRID_DIM + grid_c];
    if (!is_valid_room_id(d, dest_room)) {
        return false;
    }

    if (out_room != NULL) *out_room = dest_room;
    if (out_row  != NULL) *out_row  = local_r;
    if (out_col  != NULL) *out_col  = local_c;
    return true;
}

static bool carve_single_secret_side(DungeonState *d, uint8_t room_id, uint8_t dir) {
    DungeonRoom *rm;
    int16_t r, c;
    uint8_t dbit;

    if (!is_valid_room_id(d, room_id) || dir >= 4u) {
        return false;
    }
    rm = &d->rooms[room_id - 1u];
    if (rm->secret_cursor_row[dir] == DUNGEON_CURSOR_NONE ||
        rm->secret_cursor_col[dir] == DUNGEON_CURSOR_NONE) {
        return false;
    }

    r = (int16_t)rm->secret_cursor_row[dir];
    c = (int16_t)rm->secret_cursor_col[dir];

    while (r >= 0 && r < (int16_t)DUNGEON_ROOM_ROWS &&
           c >= 0 && c < (int16_t)DUNGEON_ROOM_COLS) {
        uint8_t mask = 0u;
        uint8_t carved;

        if (dir == DIR_NORTH || dir == DIR_SOUTH) {
            /* Bank 1 $4000-$402D: bit 1 = west wall, bit 0 = east wall. */
            if (is_carve_wall_neighbor(d, rm, r, (int16_t)(c - 1))) {
                mask |= 0x02u;
            }
            if (is_carve_wall_neighbor(d, rm, r, (int16_t)(c + 1))) {
                mask |= 0x01u;
            }
            carved = NS_CARVE_TILES[mask];
        } else {
            /* Bank 1 $4031-$4086: bit 0 = north wall, bit 1 = south wall. */
            if (is_carve_wall_neighbor(d, rm, (int16_t)(r - 1), c)) {
                mask |= 0x01u;
            }
            if (is_carve_wall_neighbor(d, rm, (int16_t)(r + 1), c)) {
                mask |= 0x02u;
            }
            carved = EW_CARVE_TILES[mask];
        }

        rm->tiles[(uint8_t)r][(uint8_t)c] = carved;
        r = (int16_t)(r + DIR_DR[dir]);
        c = (int16_t)(c + DIR_DC[dir]);
    }

    dbit = (uint8_t)(1u << dir);
    rm->secret_cursor_row[dir] = DUNGEON_CURSOR_NONE;
    rm->secret_cursor_col[dir] = DUNGEON_CURSOR_NONE;
    rm->secret_exits &= (uint8_t)(~dbit);
    rm->open_exits   |= dbit;
    return true;
}

bool world_carve_secret_passage(DungeonState *d, uint8_t room_id, uint8_t dir) {
    const DungeonRoom *rm;
    bool carved_any;
    int16_t nr, nc;

    if (d == NULL || !is_valid_room_id(d, room_id) || dir >= 4u) {
        return false;
    }

    carved_any = carve_single_secret_side(d, room_id, dir);
    if (!carved_any) {
        return false;
    }

    /* Also carve the matching opposite corridor in the linked neighbor room. */
    rm = &d->rooms[room_id - 1u];
    nr = (int16_t)rm->grid_row + (int16_t)DIR_DR[dir];
    nc = (int16_t)rm->grid_col + (int16_t)DIR_DC[dir];
    if (nr >= 0 && nr < (int16_t)DUNGEON_GRID_DIM &&
        nc >= 0 && nc < (int16_t)DUNGEON_GRID_DIM) {
        uint8_t n_rid = d->floor_grid[(uint8_t)nr * DUNGEON_GRID_DIM + (uint8_t)nc];
        if (is_valid_room_id(d, n_rid)) {
            (void)carve_single_secret_side(d, n_rid, DIR_OPP[dir]);
        }
    }

    d->view_dirty |= VIEW_DIRTY_ROOM;
    return true;
}

static bool descend_next_floor_safe(
    GameModel *m,
    const DungeonRomSource *rom,
    WorldGenFloorFn gen_floor_fn,
    WorldStateClearFn state_clear_fn
) {
    uint8_t prev_floor = m->current_floor;
    m->current_floor = (uint8_t)(prev_floor + 1u);
    if (call_gen_floor(m, rom, gen_floor_fn)) {
        world_on_floor_entered(m);
        return true;
    }
    /* Safe rollback on generator failure (never leave an invalid dungeon state). */
    m->current_floor = prev_floor;
    call_state_clear(&m->dungeon, state_clear_fn);
    m->dungeon.last_world_event = WORLD_EVENT_FLOOR_GEN_FAILED;
    m->ui.guild_cursor = GUILD_OPTION_QUEST;
    m->scene = SCENE_GUILD;
    return false;
}

static bool is_hole_or_crack_tile(uint8_t t) {
    return (t == TILE_HOLE || t == TILE_PILLAR_BODY || t == TILE_CRACK || t == TILE_CRACK_RAW);
}

/* Collapse existing $0F crumbled tiles in active room into holes ($0E/$1E)
 * (exact port of Bank 1 $6992 + $69BC + $69E9). Returns true if any collapsed.
 */
static bool collapse_crumbled_in_active_room(DungeonState *d) {
    DungeonRoom *rm;
    uint8_t r, c;
    bool any = false;

    if (d == NULL || !is_valid_room_id(d, d->active_room)) {
        return false;
    }
    rm = &d->rooms[d->active_room - 1u];

    for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
        for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
            if (rm->tiles[r][c] != TILE_CRUMBLED) {
                continue;
            }
            any = true;
            /* Call_001_69e9_UpdateVerticalTilePair: $1E if tile above is $0E/$1E/$1D/$23, else $0E */
            if (r > 0u && is_hole_or_crack_tile(rm->tiles[(uint8_t)(r - 1u)][c])) {
                rm->tiles[r][c] = TILE_PILLAR_BODY; /* $1E continuation hole */
            } else {
                rm->tiles[r][c] = TILE_HOLE;        /* $0E top-edge hole */
            }
            /* Update tile directly below ($0E -> $1E, $1D -> $23) */
            if ((uint8_t)(r + 1u) < DUNGEON_ROOM_ROWS) {
                uint8_t below = rm->tiles[(uint8_t)(r + 1u)][c];
                if (below == TILE_HOLE) {
                    rm->tiles[(uint8_t)(r + 1u)][c] = TILE_PILLAR_BODY;
                } else if (below == TILE_CRACK) {
                    rm->tiles[(uint8_t)(r + 1u)][c] = TILE_CRACK_RAW;
                }
            }
        }
    }
    if (any) {
        d->view_dirty |= VIEW_DIRTY_ROOM;
    }
    return any;
}

/* Apply post-step terrain effect after committing player onto (active_room, row, col). */
static WorldEvent apply_landing_terrain(
    GameModel *m,
    bool room_changed,
    bool jumped_crack,
    const DungeonRomSource *rom,
    WorldGenFloorFn gen_floor_fn,
    WorldStateClearFn state_clear_fn
) {
    DungeonState *d = &m->dungeon;
    DungeonRoom *rm = &d->rooms[d->active_room - 1u];
    uint8_t raw = rm->tiles[d->player_row][d->player_col];
    uint8_t tclass = cn_tile_class(raw, d);

    /* 1. Lava ($19, $1A, $1B -> class $02): instant lethal hazard (Bank 1 $692C). */
    if (tclass == 0x02u) {
        m->stats.hp = 0u;
        d->run_outcome = RUN_GAME_OVER;
        d->view_dirty |= VIEW_DIRTY_HUD;
        d->last_world_event = WORLD_EVENT_LAVA_DEATH;
        world_update_warnings(d);
        return WORLD_EVENT_LAVA_DEATH;
    }

    /* 2. Hole ($0E / $1E -> class $05): 4 HP fall damage + floor descent (Bank 0 $3554 / Bank 1 $6954).
     * Exact ASM order: ALWAYS descend to floor N+1 (if current_floor < max_floor) BEFORE checking
     * whether the 4 HP landing damage is lethal, so lethal falls still display "B (N+1)F" and die on floor N+1!
     */
    if (tclass == 0x05u) {
        if (m->stats.hp > WORLD_HOLE_FALL_DAMAGE) {
            m->stats.hp = (uint8_t)(m->stats.hp - WORLD_HOLE_FALL_DAMAGE);
        } else {
            m->stats.hp = 0u;
        }
        d->view_dirty |= VIEW_DIRTY_HUD;

        if (m->current_floor < d->max_floor && rom != NULL && rom->read_u8 != NULL) {
            if (!descend_next_floor_safe(m, rom, gen_floor_fn, state_clear_fn)) {
                if (m->stats.hp == 0u) {
                    d->run_outcome = RUN_GAME_OVER;
                }
                return WORLD_EVENT_FLOOR_GEN_FAILED;
            }
        }
        if (m->stats.hp == 0u) {
            d->run_outcome = RUN_GAME_OVER;
        }
        d->last_world_event = WORLD_EVENT_HOLE_FELL;
        world_update_warnings(d);
        return WORLD_EVENT_HOLE_FELL;
    }

    /* 3. Crumbling floor ($1F -> class $03): turns into $0F (Bank 1 $6932). */
    if (tclass == 0x03u) {
        rm->tiles[d->player_row][d->player_col] = TILE_CRUMBLED;
        d->view_dirty |= VIEW_DIRTY_ROOM;
    }

    if (jumped_crack) {
        d->last_world_event = WORLD_EVENT_CRACK_JUMPED;
    } else if (room_changed) {
        d->last_world_event = WORLD_EVENT_ROOM_CHANGED;
    } else {
        d->last_world_event = WORLD_EVENT_MOVED;
    }

    world_update_warnings(d);
    return d->last_world_event;
}

/* True if any active monster occupies (room_id, row, col). */
static bool cell_has_monster(const GameModel *m, uint8_t room_id, uint8_t row, uint8_t col) {
    uint8_t i;
    for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
        if (cn_monster_occupies(&m->combat.monsters[i], room_id, row, col)) {
            return true;
        }
    }
    return false;
}

/* True if stepping onto (room_id, r, c) within the same room triggers ASM Bank 0
 * $346D -> $C125=7 auto-target lock-on (which defers $0B9B crumble collapse and
 * $0BAD landing terrain until the player confirms or cancels TARGET_ADJ).
 */
static bool will_auto_target_in_room(const GameModel *m, uint8_t room_id, uint8_t r, uint8_t c) {
    uint8_t i, f;
    if (m->combat.active_buff == BUFF_CLOAK) {
        return false;
    }
    for (f = 0u; f < 4u; f++) {
        int16_t nr = (int16_t)r + (int16_t)FACING_DR[f];
        int16_t nc = (int16_t)c + (int16_t)FACING_DC[f];
        if (nr < 0 || nr >= (int16_t)DUNGEON_ROOM_ROWS ||
            nc < 0 || nc >= (int16_t)DUNGEON_ROOM_COLS) {
            continue;
        }
        for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
            const MonsterSlot *ms = &m->combat.monsters[i];
            if (!cn_monster_occupies(ms, room_id, (uint8_t)nr, (uint8_t)nc)) {
                continue;
            }
            if (ms->class_id == 24u) {
                continue;
            }
            if (ms->class_id == 25u && ms->anim_mask == 0u) {
                continue;
            }
            return true;
        }
    }
    return false;
}

static WorldEvent world_try_move_internal(
    GameModel *m,
    uint8_t facing,
    bool jump_crack,
    const DungeonRomSource *rom,
    WorldGenFloorFn gen_floor_fn,
    WorldStateClearFn state_clear_fn
) {
    DungeonState *d;
    uint8_t t_room, t_row, t_col;
    DungeonRoom *target_rm;
    uint8_t raw;
    uint8_t dir;
    bool room_changed;

    if (m == NULL || m->scene != SCENE_DUNGEON) {
        return WORLD_EVENT_NONE;
    }
    d = &m->dungeon;
    if (d->run_outcome != RUN_ACTIVE || !is_valid_room_id(d, d->active_room)) {
        d->last_world_event = WORLD_EVENT_NONE;
        return WORLD_EVENT_NONE;
    }

    /* Facing updates immediately even if the move ends up blocked (Bank 0 $3583). */
    facing &= 3u;
    d->player_facing = facing;

    if (!world_resolve_step_target(
            d, d->active_room, d->player_row, d->player_col, facing, 1u,
            &t_room, &t_row, &t_col)) {
        d->last_world_event = WORLD_EVENT_BLOCKED;
        world_update_warnings(d);
        return WORLD_EVENT_BLOCKED;
    }

    target_rm = &d->rooms[t_room - 1u];

    /* Secret passage check runs BEFORE solid-wall check (Bank 0 $361E / $364A). */
    for (dir = 0u; dir < 4u; dir++) {
        if (target_rm->secret_cursor_row[dir] == t_row &&
            target_rm->secret_cursor_col[dir] == t_col) {
            (void)world_carve_secret_passage(d, t_room, dir);
            d->turn_count++;
            d->last_world_event = WORLD_EVENT_SECRET_OPENED;
            world_update_warnings(d);
            return WORLD_EVENT_SECRET_OPENED;
        }
    }

    raw = target_rm->tiles[t_row][t_col];

    /* Optional 2-tile jump over floor crack ($1D / $23). */
    if (jump_crack && is_crack_tile(raw)) {
        uint8_t j_room, j_row, j_col;
        if (world_resolve_step_target(
                d, d->active_room, d->player_row, d->player_col, facing, 2u,
                &j_room, &j_row, &j_col)) {
            DungeonRoom *land_rm = &d->rooms[j_room - 1u];
            uint8_t land_raw = land_rm->tiles[j_row][j_col];
            if (!tile_blocks_movement(land_raw, d) &&
                !cell_has_monster(m, j_room, j_row, j_col)) {
                room_changed = (j_room != d->active_room);
                d->active_room    = j_room;
                d->visited_rooms |= (uint16_t)(1u << (j_room - 1u));
                d->player_row     = j_row;
                d->player_col     = j_col;
                cn_reveal_around(land_rm, j_row, j_col);
                d->turn_count++;
                if (room_changed || d->is_dark_floor) {
                    d->view_dirty |= VIEW_DIRTY_ROOM;
                }
                return apply_landing_terrain(m, room_changed, true, rom, gen_floor_fn, state_clear_fn);
            }
        }
        d->last_world_event = WORLD_EVENT_BLOCKED;
        world_update_warnings(d);
        return WORLD_EVENT_BLOCKED;
    }

    /* Solid walls, pillar bodies ($1E), unopened chests ($89), and monsters block movement. */
    if (tile_blocks_movement(raw, d) || cell_has_monster(m, t_room, t_row, t_col)) {
        d->last_world_event = WORLD_EVENT_BLOCKED;
        world_update_warnings(d);
        return WORLD_EVENT_BLOCKED;
    }

    /* Commit normal 1-tile move. Collapse any prior $0F crumbled tiles in the
     * active room BEFORE applying landing terrain (exact Bank 0 $0B9B -> $0BAD).
     */
    room_changed = (t_room != d->active_room);
    d->active_room    = t_room;
    d->visited_rooms |= (uint16_t)(1u << (t_room - 1u));
    d->player_row     = t_row;
    d->player_col     = t_col;
    cn_reveal_around(target_rm, t_row, t_col);
    d->turn_count++;
    if (room_changed || d->is_dark_floor) {
        d->view_dirty |= VIEW_DIRTY_ROOM;
    }
    if (!room_changed && will_auto_target_in_room(m, t_room, t_row, t_col)) {
        d->last_world_event = WORLD_EVENT_MOVED;
        world_update_warnings(d);
        return WORLD_EVENT_MOVED;
    }
    (void)collapse_crumbled_in_active_room(d);

    return apply_landing_terrain(m, room_changed, false, rom, gen_floor_fn, state_clear_fn);
}

WorldEvent world_try_move(
    GameModel *m,
    uint8_t facing,
    bool jump_crack,
    const DungeonRomSource *rom
) {
    return world_try_move_internal(m, facing, jump_crack, rom, NULL, NULL);
}

static bool find_warp_tile_in_room(const DungeonRoom *rm, uint8_t *out_r, uint8_t *out_c) {
    uint8_t r, c;
    for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
        for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
            if (rm->tiles[r][c] == TILE_WARP) {
                *out_r = r;
                *out_c = c;
                return true;
            }
        }
    }
    return false;
}

static WorldEvent world_try_interact_a_internal(
    GameModel *m,
    const DungeonRomSource *rom,
    WorldGenFloorFn gen_floor_fn,
    WorldStateClearFn state_clear_fn
) {
    DungeonState *d;
    DungeonRoom *rm;
    uint8_t raw, tclass;

    if (m == NULL || m->scene != SCENE_DUNGEON) {
        return WORLD_EVENT_NONE;
    }
    d = &m->dungeon;
    if (d->run_outcome != RUN_ACTIVE || !is_valid_room_id(d, d->active_room)) {
        d->last_world_event = WORLD_EVENT_NONE;
        return WORLD_EVENT_NONE;
    }

    rm = &d->rooms[d->active_room - 1u];
    raw = rm->tiles[d->player_row][d->player_col];
    tclass = cn_tile_class(raw, d);

    /* 1. Stairs down ($10 -> class $07): descend to next floor (Bank 0 $36BF). */
    if (tclass == 0x07u) {
        if (m->current_floor < d->max_floor && rom != NULL && rom->read_u8 != NULL) {
            d->turn_count++;
            if (!descend_next_floor_safe(m, rom, gen_floor_fn, state_clear_fn)) {
                return WORLD_EVENT_FLOOR_GEN_FAILED;
            }
            d->last_world_event = WORLD_EVENT_STAIRS_DESCENDED;
            return WORLD_EVENT_STAIRS_DESCENDED;
        }
        d->last_world_event = WORLD_EVENT_NONE;
        return WORLD_EVENT_NONE;
    }

    /* 2. Warp tile ($20 -> class $0B): teleport to paired room (Bank 1 $408A). */
    if (tclass == 0x0Bu) {
        uint8_t dest_room = DUNGEON_ROOM_NONE;
        if (d->active_room == d->warp_a_room) {
            dest_room = d->warp_b_room;
        } else if (d->active_room == d->warp_b_room) {
            dest_room = d->warp_a_room;
        }
        if (is_valid_room_id(d, dest_room)) {
            DungeonRoom *dest_rm = &d->rooms[dest_room - 1u];
            uint8_t wr = 0u, wc = 0u;
            if (find_warp_tile_in_room(dest_rm, &wr, &wc)) {
                /* Exact Bank 1 $40C9-$40D8: destination must be monster-free AND class $0B */
                if (cell_has_monster(m, dest_room, wr, wc) ||
                    cn_tile_class(dest_rm->tiles[wr][wc], d) != 0x0Bu) {
                    d->last_world_event = WORLD_EVENT_BLOCKED;
                    return WORLD_EVENT_BLOCKED;
                }
                d->active_room    = dest_room;
                d->visited_rooms |= (uint16_t)(1u << (dest_room - 1u));
                d->player_row     = wr;
                d->player_col     = wc;
                cn_reveal_around(dest_rm, wr, wc);
                d->turn_count++;
                d->view_dirty |= VIEW_DIRTY_ROOM;
                d->last_world_event = WORLD_EVENT_WARPED;
                world_update_warnings(d);
                return WORLD_EVENT_WARPED;
            }
        }
        d->last_world_event = WORLD_EVENT_NONE;
        return WORLD_EVENT_NONE;
    }

    /* 3. Exit door ($11 -> class $08): clear run ONLY when quest_complete != 0 AND
     *    live quest_progress >= quest_target (exact Bank 0 $36CE-$36DF; dropping an
     *    Orb below target re-locks the Exit Door!).
     */
    if (tclass == 0x08u) {
        if (d->quest_complete != 0u && d->quest_progress >= m->quest.quest_target) {
            d->turn_count++;
            d->run_outcome = RUN_CLEARED;
            d->view_dirty |= VIEW_DIRTY_HUD;
            d->last_world_event = WORLD_EVENT_QUEST_CLEARED;
            return WORLD_EVENT_QUEST_CLEARED;
        }
        d->last_world_event = WORLD_EVENT_NONE;
        return WORLD_EVENT_NONE;
    }

    d->last_world_event = WORLD_EVENT_NONE;
    return WORLD_EVENT_NONE;
}

WorldEvent world_try_interact_a(GameModel *m, const DungeonRomSource *rom) {
    return world_try_interact_a_internal(m, rom, NULL, NULL);
}

static bool extract_direction(uint8_t pressed, uint8_t *out_facing) {
    /* Lowest-bit priority matching Bank 0 $3392 (RIGHT, LEFT, UP, DOWN). */
    if (pressed & INPUT_RIGHT) { *out_facing = FACING_RIGHT; return true; }
    if (pressed & INPUT_LEFT)  { *out_facing = FACING_LEFT;  return true; }
    if (pressed & INPUT_UP)    { *out_facing = FACING_UP;    return true; }
    if (pressed & INPUT_DOWN)  { *out_facing = FACING_DOWN;  return true; }
    return false;
}

WorldEvent world_step_ex(
    GameModel *m,
    uint8_t pressed_input,
    const DungeonRomSource *rom,
    WorldGenFloorFn gen_floor_fn,
    WorldStateClearFn state_clear_fn
) {
    DungeonState *d;
    uint8_t facing = 0u;

    if (m == NULL || m->scene != SCENE_DUNGEON) {
        return WORLD_EVENT_NONE;
    }
    d = &m->dungeon;
    m->ui.frame_ticks++;

    /* Post-run terminal states (Game Over / Quest Cleared) return to Guild on A/Start. */
    if (d->run_outcome != RUN_ACTIVE) {
        if (pressed_input & (INPUT_A | INPUT_START)) {
            call_state_clear(d, state_clear_fn);
            d->last_world_event = WORLD_EVENT_RETURNED_TO_GUILD;
            m->ui.guild_cursor = GUILD_OPTION_QUEST;
            m->scene = SCENE_GUILD;
            return WORLD_EVENT_RETURNED_TO_GUILD;
        }
        return WORLD_EVENT_NONE;
    }

    /* Advance crack-jump double-tap countdown window. */
    if (d->crack_tap_timer > 0u) {
        d->crack_tap_timer--;
        if (d->crack_tap_timer == 0u) {
            d->crack_tap_dir = WORLD_FACING_NONE;
        }
    }

    /* Directional input (exact ASM Bank 0 $3392 + $357D + $3622: direct 1-tile move
     * onto all walkable tiles including $1D/$23 cracks, which show '!!' warning only).
     */
    if (extract_direction(pressed_input, &facing)) {
        d->crack_tap_dir   = WORLD_FACING_NONE;
        d->crack_tap_timer = 0u;
        return world_try_move_internal(m, facing, false, rom, gen_floor_fn, state_clear_fn);
    }

    /* A-button current-tile interaction (stairs, warp, exit door). */
    if (pressed_input & INPUT_A) {
        d->crack_tap_dir   = WORLD_FACING_NONE;
        d->crack_tap_timer = 0u;
        return world_try_interact_a_internal(m, rom, gen_floor_fn, state_clear_fn);
    }

    return WORLD_EVENT_NONE;
}

WorldEvent world_step(GameModel *m, uint8_t pressed_input, const DungeonRomSource *rom) {
    return world_step_ex(m, pressed_input, rom, NULL, NULL);
}

WorldEvent world_apply_landing_terrain_ex(
    GameModel *m,
    bool room_changed,
    const DungeonRomSource *rom,
    WorldGenFloorFn gen_floor_fn,
    WorldStateClearFn state_clear_fn
) {
    if (m == NULL || m->scene != SCENE_DUNGEON || m->dungeon.run_outcome != RUN_ACTIVE ||
        !is_valid_room_id(&m->dungeon, m->dungeon.active_room)) {
        return WORLD_EVENT_NONE;
    }
    return apply_landing_terrain(m, room_changed, false, rom, gen_floor_fn, state_clear_fn);
}

WorldEvent world_collapse_crumbled_ex(
    GameModel *m,
    const DungeonRomSource *rom,
    WorldGenFloorFn gen_floor_fn,
    WorldStateClearFn state_clear_fn
) {
    if (m == NULL || m->scene != SCENE_DUNGEON || m->dungeon.run_outcome != RUN_ACTIVE ||
        !is_valid_room_id(&m->dungeon, m->dungeon.active_room)) {
        return WORLD_EVENT_NONE;
    }
    if (!collapse_crumbled_in_active_room(&m->dungeon)) {
        return WORLD_EVENT_NONE;
    }
    /* Exact Bank 0 $0CEF: after $0F tiles collapse into $0E/$1E, check player cell! */
    {
        const DungeonRoom *rm = &m->dungeon.rooms[m->dungeon.active_room - 1u];
        uint8_t raw = rm->tiles[m->dungeon.player_row][m->dungeon.player_col];
        if (cn_tile_class(raw, &m->dungeon) == 0x05u) {
            return apply_landing_terrain(m, false, false, rom, gen_floor_fn, state_clear_fn);
        }
    }
    world_update_warnings(&m->dungeon);
    return WORLD_EVENT_NONE;
}
