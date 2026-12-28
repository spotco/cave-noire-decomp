/*
 * Cave Noire — Portable C99 Full-Turn Dungeon Coordinator (c_src/game_turn.c)
 *
 * Orchestrates Cave Noire's complete dungeon turn loop in portable C99:
 *   - Floor entry: generate floor -> recalc equipment -> spawn monsters -> init
 *   - Input dispatch across SUBSTATE_EXPLORE, SUBSTATE_TARGET_ADJ (2-step
 *     select-then-confirm melee/chest), SUBSTATE_ITEM_MENU (use/drop 8 slots),
 *     SUBSTATE_AIM_CURSOR (Fire/Boulder/Flight/Faigaa), SUBSTATE_ADJ_ITEM (Stairs/Key)
 *   - Post-turn pipeline: quest objective check -> poison & buff tick ->
 *     36-slot monster AI/attack turn -> quest clear level unlock
 *
 * ZERO GBDK / hardware dependencies.
 */

#include <stddef.h>
#include "game_turn.h"

static const int8_t TFACE_DR[4] = {  0,  0, -1,  1 };
static const int8_t TFACE_DC[4] = {  1, -1,  0,  0 };

static bool extract_dir(uint8_t pressed, uint8_t *out_facing) {
    if (pressed & INPUT_RIGHT) { *out_facing = FACING_RIGHT; return true; }
    if (pressed & INPUT_LEFT)  { *out_facing = FACING_LEFT;  return true; }
    if (pressed & INPUT_UP)    { *out_facing = FACING_UP;    return true; }
    if (pressed & INPUT_DOWN)  { *out_facing = FACING_DOWN;  return true; }
    return false;
}

static void unlock_next_level_on_clear(GameModel *m) {
    uint8_t q = m->quest.quest_type;
    if (q >= QUEST_MONSTER && q <= QUEST_FAIRY) {
        uint8_t qidx = (uint8_t)(q - 1u);
        uint8_t next = (uint8_t)(m->quest.quest_level + 1u);
        if (next > MODEL_MAX_LEVEL) {
            next = MODEL_MAX_LEVEL;
        }
        if (next > m->quest.unlocked_level[qidx]) {
            m->quest.unlocked_level[qidx] = next;
        }
    }
}

static void run_post_turn(GameModel *m, const GameTurnOps *ops) {
    if (m->scene != SCENE_DUNGEON || m->dungeon.run_outcome != RUN_ACTIVE) {
        return;
    }
    if (ops->check_quest_complete != NULL) {
        if (ops->check_quest_complete(m, ops->rom)) {
            m->dungeon.last_world_event = WORLD_EVENT_EXIT_APPEARED;
        }
    }
    if (ops->tick_status != NULL) {
        ops->tick_status(m);
    }
    if (m->dungeon.run_outcome != RUN_ACTIVE) {
        return;
    }
    if (ops->run_monster_turn != NULL) {
        (void)ops->run_monster_turn(m, ops->rom);
    }
}

static void apply_item_effect_result(
    GameModel *m,
    const ItemEffectResult *res,
    const GameTurnOps *ops
) {
    uint8_t k;
    switch (res->code) {
        case ITEM_RES_DONE:
            run_post_turn(m, ops);
            break;

        case ITEM_RES_FIRE_HIT:
            if (res->target_count > 0u && ops->damage_monster_slot != NULL) {
                bool killed = ops->damage_monster_slot(
                    m, res->targets[0], res->target_dmg[0], true, ops->rom
                );
                m->combat.last_damage       = res->target_dmg[0];
                m->combat.last_combat_actor = 1u;
                m->dungeon.last_world_event = killed ? WORLD_EVENT_MONSTER_KILLED : WORLD_EVENT_ITEM_USED;
            }
            run_post_turn(m, ops);
            break;

        case ITEM_RES_FAIGAA_HIT:
            if (ops->damage_monster_slot != NULL) {
                bool any_killed = false;
                for (k = 0u; k < res->target_count && k < 4u; k++) {
                    if (ops->damage_monster_slot(
                            m, res->targets[k], res->target_dmg[k], false, ops->rom)) {
                        any_killed = true;
                    }
                }
                m->combat.last_damage       = (res->target_count > 0u) ? res->target_dmg[0] : 0u;
                m->combat.last_combat_actor = 1u;
                if (any_killed) {
                    m->dungeon.last_world_event = WORLD_EVENT_MONSTER_KILLED;
                }
            }
            run_post_turn(m, ops);
            break;

        case ITEM_RES_CHANGE_ROOM:
            if (ops->change_monsters_room != NULL) {
                (void)ops->change_monsters_room(m, ops->rom);
            }
            run_post_turn(m, ops);
            break;

        default:
            break;
    }
}

/* Check if adjacent cell in `facing` holds a monster or closed chest. */
static bool probe_adjacent_target(
    const GameModel *m,
    uint8_t facing,
    const GameTurnOps *ops,
    uint8_t *out_kind,
    uint8_t *out_slot,
    uint8_t *out_r,
    uint8_t *out_c
) {
    const DungeonState *d = &m->dungeon;
    int16_t nr, nc;
    uint8_t mslot, raw;

    if (d->active_room < 1u || d->active_room > d->room_count) {
        return false;
    }
    facing &= 3u;
    nr = (int16_t)d->player_row + (int16_t)TFACE_DR[facing];
    nc = (int16_t)d->player_col + (int16_t)TFACE_DC[facing];
    if (nr < 0 || nr >= (int16_t)DUNGEON_ROOM_ROWS ||
        nc < 0 || nc >= (int16_t)DUNGEON_ROOM_COLS) {
        return false;
    }

    if (ops->find_monster_at != NULL) {
        mslot = ops->find_monster_at(m, d->active_room, (uint8_t)nr, (uint8_t)nc);
        if (mslot != MONSTER_SLOT_NONE) {
            *out_kind = TARGET_MONSTER;
            *out_slot = mslot;
            *out_r    = (uint8_t)nr;
            *out_c    = (uint8_t)nc;
            return true;
        }
    }

    raw = d->rooms[d->active_room - 1u].tiles[(uint8_t)nr][(uint8_t)nc];
    if ((raw & DUNGEON_OVERLAY_FLAG) != 0u) {
        uint8_t ov_idx = (uint8_t)(raw & 0x7Fu);
        if (ov_idx > 0u && ov_idx < DUNGEON_MAX_OVERLAYS &&
            (d->overlay_item[ov_idx] & DUNGEON_CHEST_CLOSED_BIT) != 0u) {
            *out_kind = TARGET_CHEST;
            *out_slot = ov_idx;
            *out_r    = (uint8_t)nr;
            *out_c    = (uint8_t)nc;
            return true;
        }
    }
    return false;
}

bool game_turn_enter_floor(GameModel *m, const GameTurnOps *ops) {
    if (m == NULL || ops == NULL || ops->gen_floor == NULL) {
        return false;
    }
    if (!ops->gen_floor(m, ops->rom)) {
        m->ui.guild_cursor = GUILD_OPTION_QUEST;
        m->scene = SCENE_GUILD;
        return false;
    }
    m->scene = SCENE_DUNGEON;
    m->combat.substate        = SUBSTATE_EXPLORE;
    m->combat.target_kind     = TARGET_NONE;
    m->combat.target_slot     = 0u;
    m->combat.pending_item_id = ITEM_NONE;

    if (ops->recalc_equipment != NULL) {
        ops->recalc_equipment(m);
    }
    if (ops->spawn_monsters != NULL) {
        ops->spawn_monsters(m, ops->rom);
    }
    if (ops->on_floor_entered != NULL) {
        ops->on_floor_entered(m);
    }
    return true;
}

WorldEvent game_turn_step(GameModel *m, uint8_t pressed_input, const GameTurnOps *ops) {
    DungeonState *d;
    uint8_t sub;

    if (m == NULL || ops == NULL || m->scene != SCENE_DUNGEON) {
        return WORLD_EVENT_NONE;
    }
    d = &m->dungeon;

    /* Terminal run outcomes (Game Over / Cleared) delegate straight to world_step. */
    if (d->run_outcome != RUN_ACTIVE) {
        m->combat.substate = SUBSTATE_EXPLORE;
        return (ops->world_step != NULL)
            ? ops->world_step(m, pressed_input, ops->rom)
            : WORLD_EVENT_NONE;
    }

    sub = m->combat.substate;

    /* 1. Adjacent target select (melee attack / open closed chest, $C125=6) */
    if (sub == SUBSTATE_TARGET_ADJ) {
        uint8_t f = 0u;
        m->ui.frame_ticks++;

        if ((pressed_input & INPUT_B) != 0u) {
            m->combat.substate    = SUBSTATE_EXPLORE;
            m->combat.target_kind = TARGET_NONE;
            d->last_world_event   = WORLD_EVENT_NONE;
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & INPUT_A) != 0u) {
            WorldEvent ev = WORLD_EVENT_NONE;
            uint8_t kind  = m->combat.target_kind;
            uint8_t tslot = m->combat.target_slot;
            m->combat.substate    = SUBSTATE_EXPLORE;
            m->combat.target_kind = TARGET_NONE;

            if (kind == TARGET_MONSTER && ops->player_attack_slot != NULL) {
                ev = ops->player_attack_slot(m, tslot, ops->rom);
                run_post_turn(m, ops);
            } else if (kind == TARGET_CHEST && ops->open_chest != NULL) {
                ev = ops->open_chest(m, tslot);
                run_post_turn(m, ops);
            }
            return ev;
        }
        if (extract_dir(pressed_input, &f)) {
            uint8_t kind = 0u, tslot = 0u, tr = 0u, tc = 0u;
            if (probe_adjacent_target(m, f, ops, &kind, &tslot, &tr, &tc)) {
                d->player_facing      = f;
                m->combat.target_kind = kind;
                m->combat.target_slot = tslot;
                m->combat.cursor_row  = tr;
                m->combat.cursor_col  = tc;
                d->last_world_event   = WORLD_EVENT_TARGET_SELECTED;
                return WORLD_EVENT_TARGET_SELECTED;
            }
        }
        return WORLD_EVENT_NONE;
    }

    /* 2. Inventory / Item-use menu ($C125=2) */
    if (sub == SUBSTATE_ITEM_MENU) {
        m->ui.frame_ticks++;

        if ((pressed_input & INPUT_B) != 0u) {
            m->combat.substate  = SUBSTATE_EXPLORE;
            d->last_world_event = WORLD_EVENT_NONE;
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & (INPUT_UP | INPUT_LEFT)) != 0u) {
            m->combat.item_menu_cursor = (uint8_t)((m->combat.item_menu_cursor + MODEL_INVENTORY_SIZE - 1u) % MODEL_INVENTORY_SIZE);
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & (INPUT_DOWN | INPUT_RIGHT)) != 0u) {
            m->combat.item_menu_cursor = (uint8_t)((m->combat.item_menu_cursor + 1u) % MODEL_INVENTORY_SIZE);
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & INPUT_SELECT) != 0u && ops->drop_slot != NULL) {
            WorldEvent ev = ops->drop_slot(m, m->combat.item_menu_cursor);
            if (ev == WORLD_EVENT_ITEM_DROPPED) {
                m->combat.substate = SUBSTATE_EXPLORE;
                run_post_turn(m, ops);
            }
            return ev;
        }
        if ((pressed_input & INPUT_A) != 0u && ops->use_slot != NULL) {
            ItemEffectResult res;
            ops->use_slot(m, m->combat.item_menu_cursor, ops->rom, &res);
            if (res.code == ITEM_RES_DONE || res.code == ITEM_RES_CHANGE_ROOM) {
                m->combat.substate = SUBSTATE_EXPLORE;
                apply_item_effect_result(m, &res, ops);
                return (WorldEvent)d->last_world_event;
            }
            return WORLD_EVENT_NONE;
        }
        return WORLD_EVENT_NONE;
    }

    /* 3. Free-moving aim cursor ($C125=8/11: Fire, Boulder, Flight, Faigaa) */
    if (sub == SUBSTATE_AIM_CURSOR) {
        m->ui.frame_ticks++;
        if (ops->step_aim != NULL) {
            ItemEffectResult res;
            ops->step_aim(m, pressed_input, ops->rom, &res);
            if (res.code != ITEM_RES_NONE) {
                apply_item_effect_result(m, &res, ops);
                return (WorldEvent)d->last_world_event;
            }
        }
        return WORLD_EVENT_NONE;
    }

    /* 4. Adjacent item confirmation ($C125=9/10: Stairs $04, Key $14) */
    if (sub == SUBSTATE_ADJ_ITEM) {
        m->ui.frame_ticks++;
        if (ops->step_adj != NULL) {
            ItemEffectResult res;
            ops->step_adj(m, pressed_input, &res);
            if (res.code != ITEM_RES_NONE) {
                apply_item_effect_result(m, &res, ops);
                return (WorldEvent)d->last_world_event;
            }
        }
        return WORLD_EVENT_NONE;
    }

    /* 5. Normal Exploration (SUBSTATE_EXPLORE, $C125=1) */
    {
        uint8_t f = 0u;
        uint16_t prev_turns = d->turn_count;
        uint8_t prev_floor  = m->current_floor;
        WorldEvent ev;

        /* B alone opens inventory/item-use menu ($C125=2). */
        if (pressed_input == INPUT_B) {
            m->ui.frame_ticks++;
            m->combat.substate         = SUBSTATE_ITEM_MENU;
            m->combat.item_menu_cursor = 0u;
            return WORLD_EVENT_NONE;
        }

        /* A on exposed floor item or gold pile picks it up ($36E0/$371A). */
        if ((pressed_input & INPUT_A) != 0u &&
            (pressed_input & (INPUT_RIGHT | INPUT_LEFT | INPUT_UP | INPUT_DOWN)) == 0u &&
            ops->pickup_at_player != NULL) {
            WorldEvent p_ev = ops->pickup_at_player(m);
            if (p_ev != WORLD_EVENT_NONE) {
                m->ui.frame_ticks++;
                run_post_turn(m, ops);
                return p_ev;
            }
        }

        /* Directional press toward adjacent monster or closed chest enters TARGET_ADJ. */
        if ((pressed_input & INPUT_B) == 0u && extract_dir(pressed_input, &f)) {
            uint8_t kind = 0u, tslot = 0u, tr = 0u, tc = 0u;
            if (probe_adjacent_target(m, f, ops, &kind, &tslot, &tr, &tc)) {
                m->ui.frame_ticks++;
                d->player_facing = f;
                if (m->combat.active_buff == BUFF_CLOAK) {
                    /* Cloak ($0A): cannot attack monsters or open chests ($3467/$34DD) */
                    d->last_world_event = WORLD_EVENT_BLOCKED;
                    return WORLD_EVENT_BLOCKED;
                }
                m->combat.substate    = SUBSTATE_TARGET_ADJ;
                m->combat.target_kind = kind;
                m->combat.target_slot = tslot;
                m->combat.cursor_row  = tr;
                m->combat.cursor_col  = tc;
                d->last_world_event   = WORLD_EVENT_TARGET_SELECTED;
                return WORLD_EVENT_TARGET_SELECTED;
            }
        }

        /* Standard movement, secret carving, warp, stairs, hazards, exit door (Bank 11). */
        ev = (ops->world_step != NULL)
            ? ops->world_step(m, pressed_input, ops->rom)
            : WORLD_EVENT_NONE;

        if (m->scene != SCENE_DUNGEON) {
            return ev;
        }

        /* Floor changed (stairs or hole fall): spawn new floor's monsters! */
        if (m->current_floor != prev_floor && d->run_outcome == RUN_ACTIVE) {
            if (ops->spawn_monsters != NULL) {
                ops->spawn_monsters(m, ops->rom);
            }
            return ev;
        }

        if (ev == WORLD_EVENT_QUEST_CLEARED) {
            unlock_next_level_on_clear(m);
            return ev;
        }

        /* Any turn-consuming world action advances poison/buffs and runs monster AI. */
        if (d->turn_count != prev_turns && d->run_outcome == RUN_ACTIVE) {
            run_post_turn(m, ops);
        }
        return ev;
    }
}
