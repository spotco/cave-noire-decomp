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

/* Single non-inline Bank 12 helper (avoids SDCC static-inline code bloat across banks). */
static void refresh_crack_warning_local(DungeonState *d) {
    int16_t nr, nc;
    uint8_t f;
    if (d == NULL || d->active_room < 1u || d->active_room > d->room_count) {
        return;
    }
    f  = (uint8_t)(d->player_facing & 3u);
    nr = (int16_t)d->player_row + (int16_t)TFACE_DR[f];
    nc = (int16_t)d->player_col + (int16_t)TFACE_DC[f];
    d->warning_flags &= (uint8_t)(~WORLD_WARN_CRACK_AHEAD);
    if (nr >= 0 && nr < (int16_t)DUNGEON_ROOM_ROWS &&
        nc >= 0 && nc < (int16_t)DUNGEON_ROOM_COLS) {
        uint8_t t = d->rooms[d->active_room - 1u].tiles[(uint8_t)nr][(uint8_t)nc];
        if (t == TILE_CRACK || t == TILE_CRACK_RAW) {
            d->warning_flags |= WORLD_WARN_CRACK_AHEAD;
        }
    }
}

static bool extract_dir(uint8_t pressed, uint8_t *out_facing) {
    if (pressed & INPUT_RIGHT) { *out_facing = FACING_RIGHT; return true; }
    if (pressed & INPUT_LEFT)  { *out_facing = FACING_LEFT;  return true; }
    if (pressed & INPUT_UP)    { *out_facing = FACING_UP;    return true; }
    if (pressed & INPUT_DOWN)  { *out_facing = FACING_DOWN;  return true; }
    return false;
}

static void unlock_next_level_on_clear(GameModel *m) {
    /* Exact Bank1_5D5C_CheckQuestProgressTable + Jump_000_0fb7_StoreClampedValue:
     *   - If already Master Cleared (0x0B), no-op.
     *   - next = quest_level + 1 (so clearing L10 produces 0x0B!).
     *   - Only advance unlocked_level and selected_level ($A008 = min(next, 10))
     *     when next > unlocked_level[qidx] (never downgrade when re-clearing a lower level).
     */
    uint8_t q = m->quest.quest_type;
    if (q >= QUEST_MONSTER && q <= QUEST_FAIRY) {
        uint8_t qidx = (uint8_t)(q - 1u);
        uint8_t cur  = m->quest.unlocked_level[qidx];
        uint8_t next;
        if (cur >= MODEL_MASTER_CLEARED) {
            return;
        }
        next = (uint8_t)(m->quest.quest_level + 1u);
        if (next > MODEL_MASTER_CLEARED) {
            next = MODEL_MASTER_CLEARED;
        }
        if (next > cur) {
            m->quest.unlocked_level[qidx] = next;
            m->quest.selected_level[qidx] = (next >= MODEL_MASTER_CLEARED) ? MODEL_MAX_LEVEL : next;
        }
    }
}

static void tick_poison_only(GameModel *m) {
    /* Exact Bank 0 $33B6-$33C5 + $0B46 (runs on stairs descent before $0B78). */
    if (m->dungeon.run_outcome != RUN_ACTIVE || m->combat.poison_turns == 0u) {
        return;
    }
    m->combat.poison_turns--;
    if (m->combat.poison_turns > 0u) {
        if (m->stats.hp > 1u) {
            m->stats.hp--;
        } else {
            m->stats.hp = 0u;
            m->dungeon.run_outcome = RUN_GAME_OVER;
            m->dungeon.last_world_event = WORLD_EVENT_PLAYER_DIED;
        }
    }
    m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
}

static void run_post_turn_ex(GameModel *m, const GameTurnOps *ops, bool is_room_entry) {
    if (m->scene != SCENE_DUNGEON || m->dungeon.run_outcome != RUN_ACTIVE) {
        return;
    }
    /* Exact Bank 0 $33AE: clear prior turn's room-entry mercy on turn completion. */
    m->combat.room_entry_mercy = 0u;

    if (ops->tick_status != NULL) {
        ops->tick_status(m);
    }
    if (m->dungeon.run_outcome != RUN_ACTIVE) {
        return;
    }
    /* Exact Bank 0 $30AD: room transition & warp set $C25F=1 right before monster turn,
     * and leave it set until the next turn completes ($33AE).
     */
    if (is_room_entry) {
        m->combat.room_entry_mercy = 1u;
    }
    if (ops->run_monster_turn != NULL) {
        (void)ops->run_monster_turn(m, ops->rom);
    }
    /* Exact Bank 0 $0B28-$0B37: Bank1_5D30_CheckQuestSpecialFlag runs AFTER poison &
     * monster retaliation on the next active frame, so a player who dies on the same
     * turn they reach the kill target enters Game Over with quest_complete == 0 ($C103=0).
     */
    if (m->dungeon.run_outcome == RUN_ACTIVE && ops->check_quest_complete != NULL) {
        if (ops->check_quest_complete(m, ops->rom)) {
            m->dungeon.last_world_event = WORLD_EVENT_EXIT_APPEARED;
        }
    }
}

static void run_post_turn(GameModel *m, const GameTurnOps *ops) {
    run_post_turn_ex(m, ops, false);
}

/* Collapse existing $0F crumbled tiles before completing an in-place turn (exact
 * Bank 0 $0B9B -> $0CEF). If collapsing caused the player to fall through a hole
 * to the next floor, spawns the new floor's monsters and returns true (caller
 * should NOT run old floor's post-turn).
 */
static bool run_inplace_crumble_collapse(GameModel *m, const GameTurnOps *ops) {
    uint8_t prev_floor = m->current_floor;
    if (ops->collapse_crumbled == NULL || m->scene != SCENE_DUNGEON ||
        m->dungeon.run_outcome != RUN_ACTIVE) {
        return false;
    }
    (void)ops->collapse_crumbled(m, ops->rom);
    if (m->scene != SCENE_DUNGEON) {
        return true;
    }
    /* Exact ASM order: even lethal hole falls descend & populate Floor N+1
     * monsters before 4-HP landing damage triggers $0C13 death collapse!
     */
    if (m->current_floor != prev_floor) {
        m->combat.room_entry_mercy = 0u;
        if (ops->spawn_monsters != NULL) {
            ops->spawn_monsters(m, ops->rom);
        }
        return true;
    }
    if (m->dungeon.run_outcome != RUN_ACTIVE) {
        return true;
    }
    return false;
}

static void run_inplace_post_turn(GameModel *m, const GameTurnOps *ops) {
    if (run_inplace_crumble_collapse(m, ops)) {
        return;
    }
    run_post_turn(m, ops);
}

/* Complete a deferred same-room move after $C125=7 auto-target resolves (A or B):
 * exact Bank 0 $0B9B (collapse prior $0F) -> $0BAD (apply landing terrain) -> $0BBF.
 */
static void run_deferred_move_post_turn(GameModel *m, const GameTurnOps *ops) {
    if (run_inplace_crumble_collapse(m, ops)) {
        return;
    }
    if (ops->apply_landing_terrain != NULL && m->scene == SCENE_DUNGEON &&
        m->dungeon.run_outcome == RUN_ACTIVE) {
        uint8_t prev_floor = m->current_floor;
        (void)ops->apply_landing_terrain(m, false, ops->rom);
        if (m->scene != SCENE_DUNGEON) {
            return;
        }
        if (m->current_floor != prev_floor) {
            m->combat.room_entry_mercy = 0u;
            if (ops->spawn_monsters != NULL) {
                ops->spawn_monsters(m, ops->rom);
            }
            return;
        }
        if (m->dungeon.run_outcome != RUN_ACTIVE) {
            return;
        }
    }
    run_post_turn(m, ops);
}

static uint8_t count_inventory_local(const GameModel *m) {
    uint8_t i, cnt = 0u;
    for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
        if (m->inventory[i] != ITEM_NONE) {
            cnt++;
        }
    }
    return cnt;
}

static void open_item_menu(GameModel *m, const GameTurnOps *ops) {
    /* Exact Bank 1 $4DBF: compact inventory; if empty, force Close (2), else Use (0). */
    if (ops->compact_inventory != NULL) {
        ops->compact_inventory(m);
    }
    m->combat.substate         = SUBSTATE_ITEM_MENU;
    m->combat.item_menu_cursor = 0u;
    m->combat.item_menu_action = (count_inventory_local(m) == 0u)
        ? ITEM_ACTION_CLOSE
        : ITEM_ACTION_USE;
    m->dungeon.last_world_event = WORLD_EVENT_NONE;
}

static void apply_item_effect_result(
    GameModel *m,
    const ItemEffectResult *res,
    const GameTurnOps *ops
) {
    uint8_t k;
    switch (res->code) {
        case ITEM_RES_DONE:
            run_inplace_post_turn(m, ops);
            break;

        case ITEM_RES_STAT_POPUP:
            m->combat.substate   = SUBSTATE_POPUP;
            m->combat.popup_kind = POPUP_STAT;
            break;

        case ITEM_RES_ORB_SCAN:
            m->combat.substate   = SUBSTATE_POPUP;
            m->combat.popup_kind = POPUP_ORB_SCAN;
            break;

        case ITEM_RES_FLIGHT_LANDED:
            /* Exact Bank 1 $5399 -> $348C -> $0B9B -> $0BAD: collapse prior $0F, then
             * evaluate landing tile hazard (Lava death / Hole 4-HP fall / Crumble $1F->$0F).
             */
            if (run_inplace_crumble_collapse(m, ops)) {
                break;
            }
            if (ops->apply_landing_terrain != NULL) {
                uint8_t prev_floor = m->current_floor;
                (void)ops->apply_landing_terrain(m, false, ops->rom);
                if (m->scene != SCENE_DUNGEON) {
                    break;
                }
                if (m->current_floor != prev_floor) {
                    m->combat.room_entry_mercy = 0u;
                    if (ops->spawn_monsters != NULL) {
                        ops->spawn_monsters(m, ops->rom);
                    }
                    break;
                }
                if (m->dungeon.run_outcome != RUN_ACTIVE) {
                    break;
                }
            }
            run_post_turn(m, ops);
            break;

        case ITEM_RES_FAIRY_RESCUE:
            if (ops->clear_monsters_room != NULL) {
                (void)ops->clear_monsters_room(m, ops->rom);
            }
            refresh_crack_warning_local(&m->dungeon);
            run_inplace_post_turn(m, ops);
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
            run_inplace_post_turn(m, ops);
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
            run_inplace_post_turn(m, ops);
            break;

        case ITEM_RES_CHANGE_ROOM:
            if (ops->change_monsters_room != NULL) {
                (void)ops->change_monsters_room(m, ops->rom);
            }
            run_inplace_post_turn(m, ops);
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
        if ((d->overlay_item[ov_idx] & DUNGEON_CHEST_CLOSED_BIT) != 0u) {
            *out_kind = TARGET_CHEST;
            *out_slot = ov_idx;
            *out_r    = (uint8_t)nr;
            *out_c    = (uint8_t)nc;
            return true;
        }
    }
    return false;
}

/* Exact port of Call_000_3d8f_MonsterOrObjectOccupancyCheck ($3D8F-$3E07) +
 * Bank1_57BB_CheckMonsterAtTarget ($57BB-$57DA):
 * After stepping within the same room (and not cloaked), scans the 4 orthogonal
 * neighbors in facing-dependent priority order for an auto-targetable monster
 * (skipping class 24 and sleeping class 25 Mimics whose anim_mask == 0).
 */
static bool try_auto_target_adjacent_monster(GameModel *m, const GameTurnOps *ops) {
    static const uint8_t SCAN_ORDER[4][4] = {
        /* FACING_RIGHT (0): $3D9B -> R, D, U, L */ { 0u, 3u, 2u, 1u },
        /* FACING_LEFT  (1): $3DAB -> L, U, D, R */ { 1u, 2u, 3u, 0u },
        /* FACING_UP    (2): $3DBB -> U, R, L, D */ { 2u, 0u, 1u, 3u },
        /* FACING_DOWN  (3): $3DCB -> D, L, R, U */ { 3u, 1u, 0u, 2u }
    };
    DungeonState *d = &m->dungeon;
    uint8_t base_f = (uint8_t)(d->player_facing & 3u);
    uint8_t k;

    if (ops->find_monster_at == NULL || m->combat.active_buff == BUFF_CLOAK) {
        return false;
    }
    if (d->active_room < 1u || d->active_room > d->room_count) {
        return false;
    }

    for (k = 0u; k < 4u; k++) {
        uint8_t f = SCAN_ORDER[base_f][k];
        int16_t nr = (int16_t)d->player_row + (int16_t)TFACE_DR[f];
        int16_t nc = (int16_t)d->player_col + (int16_t)TFACE_DC[f];
        uint8_t mslot;
        const MonsterSlot *ms;

        if (nr < 0 || nr >= (int16_t)DUNGEON_ROOM_ROWS ||
            nc < 0 || nc >= (int16_t)DUNGEON_ROOM_COLS) {
            continue;
        }
        mslot = ops->find_monster_at(m, d->active_room, (uint8_t)nr, (uint8_t)nc);
        if (mslot == MONSTER_SLOT_NONE || mslot >= DUNGEON_MAX_MONSTERS) {
            continue;
        }
        ms = &m->combat.monsters[mslot];
        /* Bank1_57BB ($57C9-$57DA): skip class 24 ($18) and sleeping Mimic (class 25, anim_mask==0). */
        if (ms->class_id == 24u) {
            continue;
        }
        if (ms->class_id == 25u && ms->anim_mask == 0u) {
            continue;
        }

        d->player_facing              = f;
        refresh_crack_warning_local(d);
        m->combat.substate            = SUBSTATE_TARGET_ADJ;
        m->combat.auto_target_pending = 1u;
        m->combat.target_kind         = TARGET_MONSTER;
        m->combat.target_slot         = mslot;
        m->combat.cursor_row          = (uint8_t)nr;
        m->combat.cursor_col          = (uint8_t)nc;
        d->view_dirty                |= VIEW_DIRTY_HUD;
        d->last_world_event           = WORLD_EVENT_TARGET_SELECTED;
        return true;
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
    m->combat.substate            = SUBSTATE_EXPLORE;
    m->combat.auto_target_pending = 0u;
    m->combat.room_entry_mercy    = 0u;
    m->combat.target_kind         = TARGET_NONE;
    m->combat.target_slot         = 0u;
    m->combat.item_menu_cursor    = 0u;
    m->combat.item_menu_action    = ITEM_ACTION_USE;
    m->combat.popup_kind          = POPUP_NONE;
    m->combat.stat_popup_kind     = 0u;
    m->combat.pending_pickup_id   = ITEM_NONE;
    m->combat.pending_item_id     = ITEM_NONE;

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

    /* 1. Adjacent target select (manual $C125=6 or step auto-target lock-on $C125=7) */
    if (sub == SUBSTATE_TARGET_ADJ) {
        uint8_t f = 0u;
        m->ui.frame_ticks++;

        /* Exact Call_000_3392 priority: R > L > U > D > A > B */
        if (extract_dir(pressed_input, &f)) {
            uint8_t kind = 0u, tslot = 0u, tr = 0u, tc = 0u;
            if (probe_adjacent_target(m, f, ops, &kind, &tslot, &tr, &tc)) {
                d->player_facing      = f;
                refresh_crack_warning_local(d);
                m->combat.target_kind = kind;
                m->combat.target_slot = tslot;
                m->combat.cursor_row  = tr;
                m->combat.cursor_col  = tc;
                d->last_world_event   = WORLD_EVENT_TARGET_SELECTED;
                return WORLD_EVENT_TARGET_SELECTED;
            }
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & INPUT_A) != 0u) {
            WorldEvent ev = WORLD_EVENT_NONE;
            uint8_t kind  = m->combat.target_kind;
            uint8_t tslot = m->combat.target_slot;
            bool was_auto = (m->combat.auto_target_pending != 0u);
            m->combat.substate            = SUBSTATE_EXPLORE;
            m->combat.auto_target_pending = 0u;
            m->combat.target_kind         = TARGET_NONE;

            if (kind == TARGET_MONSTER && ops->player_attack_slot != NULL) {
                ev = ops->player_attack_slot(m, tslot, ops->rom);
                if (was_auto) {
                    run_deferred_move_post_turn(m, ops);
                } else {
                    run_inplace_post_turn(m, ops);
                }
            } else if (kind == TARGET_CHEST && ops->open_chest != NULL) {
                ev = ops->open_chest(m, tslot);
                if (was_auto) {
                    run_deferred_move_post_turn(m, ops);
                } else {
                    run_inplace_post_turn(m, ops);
                }
            }
            return ev;
        }
        if ((pressed_input & INPUT_B) != 0u) {
            bool was_auto = (m->combat.auto_target_pending != 0u);
            m->combat.substate            = SUBSTATE_EXPLORE;
            m->combat.auto_target_pending = 0u;
            m->combat.target_kind         = TARGET_NONE;
            d->last_world_event           = WORLD_EVENT_NONE;
            refresh_crack_warning_local(d);
            /* Exact Bank 0 $3C3E vs $3C32: cancelling $C125=7 finishes the step's turn
             * (including deferred $0B9B crumble collapse + $0BAD landing terrain);
             * cancelling manual $C125=6 returns to EXPLORE without consuming a turn.
             */
            if (was_auto) {
                run_deferred_move_post_turn(m, ops);
                if (d->last_world_event == WORLD_EVENT_HOLE_FELL) {
                    return WORLD_EVENT_HOLE_FELL;
                }
            }
            return WORLD_EVENT_NONE;
        }
        return WORLD_EVENT_NONE;
    }

    /* 2a. Inventory Action Menu ($C125=2: 0=Use, 1=Drop, 2=Close; exact Bank 0 $3792-$3823) */
    if (sub == SUBSTATE_ITEM_MENU) {
        uint8_t cnt = count_inventory_local(m);
        m->ui.frame_ticks++;

        /* Exact Call_000_3392 priority: R > L > U > D > A > B */
        if ((pressed_input & INPUT_RIGHT) != 0u) {
            if (cnt == 0u) {
                m->combat.item_menu_action = ITEM_ACTION_CLOSE;
            } else {
                m->combat.item_menu_action = (uint8_t)((m->combat.item_menu_action + 1u) % 3u);
            }
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & INPUT_LEFT) != 0u) {
            if (cnt == 0u) {
                m->combat.item_menu_action = ITEM_ACTION_CLOSE;
            } else {
                m->combat.item_menu_action = (uint8_t)((m->combat.item_menu_action + 2u) % 3u);
            }
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & INPUT_A) != 0u) {
            if (m->combat.item_menu_action == ITEM_ACTION_CLOSE || cnt == 0u) {
                m->combat.substate  = SUBSTATE_EXPLORE;
                d->last_world_event = WORLD_EVENT_NONE;
                return WORLD_EVENT_NONE;
            }
            /* Enter 2x4 slot grid ($C125=3) at slot 0 ($37DD / $37FB) */
            m->combat.item_menu_cursor = 0u;
            m->combat.substate         = SUBSTATE_ITEM_SLOT;
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & INPUT_B) != 0u) {
            m->combat.substate  = SUBSTATE_EXPLORE;
            d->last_world_event = WORLD_EVENT_NONE;
            return WORLD_EVENT_NONE;
        }
        return WORLD_EVENT_NONE;
    }

    /* 2b. Inventory 2x4 Slot Grid ($C125=3; exact Bank 0 $3824-$38A7) */
    if (sub == SUBSTATE_ITEM_SLOT) {
        uint8_t row = (uint8_t)((m->combat.item_menu_cursor >> 2) & 1u);
        uint8_t col = (uint8_t)(m->combat.item_menu_cursor & 3u);
        uint8_t tries;
        m->ui.frame_ticks++;

        if ((pressed_input & INPUT_RIGHT) != 0u) {
            for (tries = 0u; tries < 4u; tries++) {
                col = (uint8_t)((col + 1u) & 3u);
                if (m->inventory[(uint8_t)((row << 2) | col)] != ITEM_NONE) {
                    m->combat.item_menu_cursor = (uint8_t)((row << 2) | col);
                    break;
                }
            }
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & INPUT_LEFT) != 0u) {
            for (tries = 0u; tries < 4u; tries++) {
                col = (uint8_t)((col + 3u) & 3u);
                if (m->inventory[(uint8_t)((row << 2) | col)] != ITEM_NONE) {
                    m->combat.item_menu_cursor = (uint8_t)((row << 2) | col);
                    break;
                }
            }
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & (INPUT_UP | INPUT_DOWN)) != 0u) {
            uint8_t nrow = (uint8_t)(row ^ 1u);
            if (m->inventory[(uint8_t)((nrow << 2) | col)] != ITEM_NONE) {
                m->combat.item_menu_cursor = (uint8_t)((nrow << 2) | col);
            }
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & INPUT_A) != 0u) {
            if (m->combat.item_menu_action == ITEM_ACTION_DROP && ops->drop_slot != NULL) {
                uint8_t dropped_id = m->inventory[m->combat.item_menu_cursor];
                WorldEvent ev = ops->drop_slot(m, m->combat.item_menu_cursor);
                if (ev == WORLD_EVENT_ITEM_DROPPED) {
                    /* Exact Bank 0 $3881 -> $528A/$52CD: dropping Sword/Shield shows $C125=$0E stat popup */
                    if (dropped_id >= ITEM_SWORD_1 && dropped_id <= ITEM_SHIELD_4) {
                        m->combat.substate        = SUBSTATE_POPUP;
                        m->combat.popup_kind      = POPUP_STAT;
                        m->combat.stat_popup_kind = (dropped_id <= ITEM_SWORD_4) ? 2u : 3u;
                    } else {
                        m->combat.substate = SUBSTATE_EXPLORE;
                        run_inplace_post_turn(m, ops);
                    }
                }
                return ev;
            }
            if (m->combat.item_menu_action == ITEM_ACTION_USE && ops->use_slot != NULL) {
                ItemEffectResult res;
                ops->use_slot(m, m->combat.item_menu_cursor, ops->rom, &res);
                if (res.code == ITEM_RES_STAT_POPUP || res.code == ITEM_RES_ORB_SCAN) {
                    apply_item_effect_result(m, &res, ops);
                    return (WorldEvent)d->last_world_event;
                }
                if (res.code == ITEM_RES_DONE || res.code == ITEM_RES_CHANGE_ROOM) {
                    m->combat.substate = SUBSTATE_EXPLORE;
                    apply_item_effect_result(m, &res, ops);
                    return (WorldEvent)d->last_world_event;
                }
                /* ITEM_RES_NEED_AIM / ITEM_RES_NEED_ADJ already switched substate;
                 * ITEM_RES_NONE (no-op or blocked Stairs/Key) stays in SUBSTATE_ITEM_SLOT ($525C)!
                 */
                return WORLD_EVENT_NONE;
            }
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & INPUT_B) != 0u) {
            /* Exact Bank 0 $3898: B from slot grid returns to action menu ($C125=2) */
            m->combat.substate  = SUBSTATE_ITEM_MENU;
            d->last_world_event = WORLD_EVENT_NONE;
            return WORLD_EVENT_NONE;
        }
        return WORLD_EVENT_NONE;
    }

    /* 2c. Dismissible Popups ($C125=4 Gold, $C125=5 Item, $C125=$0E Stat, $C125=$18 Orb) */
    if (sub == SUBSTATE_POPUP) {
        uint8_t pk = m->combat.popup_kind;
        m->ui.frame_ticks++;

        if (pk == POPUP_PICKUP_ITEM) {
            /* Exact Bank 1 $50AF: ONLY A confirms item pickup */
            if ((pressed_input & INPUT_A) != 0u) {
                bool need_stat = false;
                if (ops->confirm_pickup != NULL) {
                    need_stat = ops->confirm_pickup(m);
                } else {
                    m->combat.substate   = SUBSTATE_EXPLORE;
                    m->combat.popup_kind = POPUP_NONE;
                }
                if (!need_stat) {
                    run_inplace_post_turn(m, ops);
                }
                return (WorldEvent)d->last_world_event;
            }
            return WORLD_EVENT_NONE;
        }

        /* POPUP_PICKUP_GOLD ($502F), POPUP_STAT ($5E12), POPUP_ORB_SCAN ($44EC->$451C):
         * A or B dismisses and finishes the turn via $348C (post-turn).
         */
        if ((pressed_input & (INPUT_A | INPUT_B)) != 0u) {
            m->combat.substate   = SUBSTATE_EXPLORE;
            m->combat.popup_kind = POPUP_NONE;
            d->view_dirty       |= VIEW_DIRTY_HUD;
            run_inplace_post_turn(m, ops);
            return (WorldEvent)d->last_world_event;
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
            if (m->combat.substate == SUBSTATE_EXPLORE) {
                refresh_crack_warning_local(d);
            }
            if (res.code != ITEM_RES_NONE) {
                apply_item_effect_result(m, &res, ops);
                return (WorldEvent)d->last_world_event;
            }
        }
        return WORLD_EVENT_NONE;
    }

    /* 4b. START Pause Menu ($C125=$0F; exact Bank 1 $650F-$661D):
     *   0 = Map ($C125=$11), 1 = Status ($C125=$10), 2 = BGM ON/OFF ($C112),
     *   3 = Retire (requires START+A+B -> SCENE_TITLE; B alone is a no-op!).
     *   Zero turns consumed; all player/dungeon/monster/status state preserved.
     */
    if (sub == SUBSTATE_PAUSE_MENU) {
        m->ui.frame_ticks++;

        if (m->combat.item_menu_action == PAUSE_OPT_RETIRE &&
            ((pressed_input & (INPUT_START | INPUT_A | INPUT_B)) == (INPUT_START | INPUT_A | INPUT_B)
#ifdef CAVE_NOIRE_ENHANCED
             || (pressed_input & INPUT_A) != 0u
#endif
            )) {
            m->combat.substate  = SUBSTATE_EXPLORE;
            d->run_outcome      = RUN_ACTIVE;
            d->last_world_event = WORLD_EVENT_RETURNED_TO_GUILD;
            m->ui.guild_cursor  = GUILD_OPTION_QUEST;
            m->scene            = SCENE_TITLE;
            return WORLD_EVENT_RETURNED_TO_GUILD;
        }

        if ((pressed_input & INPUT_UP) != 0u) {
            if (m->combat.item_menu_action > PAUSE_OPT_MAP) {
                m->combat.item_menu_action--;
            }
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & INPUT_DOWN) != 0u) {
            if (m->combat.item_menu_action < PAUSE_OPT_RETIRE) {
                m->combat.item_menu_action++;
            }
            return WORLD_EVENT_NONE;
        }
#ifdef CAVE_NOIRE_ENHANCED
        if ((pressed_input & (INPUT_LEFT | INPUT_RIGHT)) != 0u &&
            m->combat.item_menu_action == PAUSE_OPT_AUTO) {
            m->ui.auto_enabled = (uint8_t)(m->ui.auto_enabled ^ 1u);
            return WORLD_EVENT_NONE;
        }
#endif
        if ((pressed_input & INPUT_A) != 0u) {
            if (m->combat.item_menu_action == PAUSE_OPT_MAP) {
                m->combat.substate = SUBSTATE_PAUSE_MAP;
            } else if (m->combat.item_menu_action == PAUSE_OPT_STATUS) {
                m->combat.substate = SUBSTATE_PAUSE_STATUS;
            } else if (m->combat.item_menu_action == PAUSE_OPT_BGM) {
                m->ui.bgm_muted = (uint8_t)(m->ui.bgm_muted ^ 1u);
            }
#ifdef CAVE_NOIRE_ENHANCED
            else if (m->combat.item_menu_action == PAUSE_OPT_AUTO) {
                m->ui.auto_enabled = (uint8_t)(m->ui.auto_enabled ^ 1u);
            }
#endif
            return WORLD_EVENT_NONE;
        }
        if ((pressed_input & INPUT_B) != 0u) {
            /* Exact Bank 1 $65DD: B on option 3 (Retire) is a no-op! */
            if (m->combat.item_menu_action != PAUSE_OPT_RETIRE) {
                m->combat.substate  = SUBSTATE_EXPLORE;
                d->last_world_event = WORLD_EVENT_NONE;
            }
            return WORLD_EVENT_NONE;
        }
        return WORLD_EVENT_NONE;
    }

    /* 4c. Pause -> Character Sheet ($C125=$10) or Floor Map ($C125=$11):
     *   A or B returns directly to SUBSTATE_EXPLORE with 0 turns consumed ($660F / $6761).
     */
    if (sub == SUBSTATE_PAUSE_STATUS || sub == SUBSTATE_PAUSE_MAP) {
        m->ui.frame_ticks++;
        if ((pressed_input & (INPUT_A | INPUT_B)) != 0u) {
            m->combat.substate  = SUBSTATE_EXPLORE;
            d->last_world_event = WORLD_EVENT_NONE;
        }
        return WORLD_EVENT_NONE;
    }

    /* 5. Normal Exploration (SUBSTATE_EXPLORE, $C125=1)
     * Exact Call_000_3392_GetLowestNewPressedBitIndex priority:
     *   bit 0 RIGHT > bit 1 LEFT > bit 2 UP > bit 3 DOWN > bit 4 A > bit 5 B.
     * Simultaneous B+Dir or A+Dir therefore always resolves as Direction first,
     * never bypassing monster/chest checks.
     */
    {
        uint8_t f = 0u;
        uint16_t prev_turns = d->turn_count;
        uint8_t prev_floor  = m->current_floor;
        WorldEvent ev;

        /* 5a. Directional press (R/L/U/D): probe adjacent monster/chest FIRST, else world move */
        if (extract_dir(pressed_input, &f)) {
            uint8_t kind = 0u, tslot = 0u, tr = 0u, tc = 0u;
            if (probe_adjacent_target(m, f, ops, &kind, &tslot, &tr, &tc)) {
                m->ui.frame_ticks++;
                d->player_facing = f;
                refresh_crack_warning_local(d);
                if (m->combat.active_buff == BUFF_CLOAK) {
                    /* Exact Bank 0 $34DD -> $34FF: Cloak bumping monster/chest passes 1 turn */
                    d->turn_count++;
                    d->last_world_event = WORLD_EVENT_BLOCKED;
                    run_inplace_post_turn(m, ops);
                    return WORLD_EVENT_BLOCKED;
                }
                m->combat.substate            = SUBSTATE_TARGET_ADJ;
                m->combat.auto_target_pending = 0u;
                m->combat.target_kind         = kind;
                m->combat.target_slot         = tslot;
                m->combat.cursor_row          = tr;
                m->combat.cursor_col          = tc;
                d->last_world_event           = WORLD_EVENT_TARGET_SELECTED;
                return WORLD_EVENT_TARGET_SELECTED;
            }

            /* Pass ONLY the resolved directional bit (plus no B-jump confusion unless crack jump
             * is handled via double-tap inside world_step).
             */
            {
                uint8_t prev_room    = d->active_room;
                uint8_t prev_pr      = d->player_row;
                uint8_t prev_pc      = d->player_col;
                uint16_t prev_vis    = d->visited_rooms;

                ev = (ops->world_step != NULL)
                    ? ops->world_step(m, (uint8_t)(1u << f), ops->rom)
                    : WORLD_EVENT_NONE;

                if (m->scene != SCENE_DUNGEON) {
                    return ev;
                }

                /* Hole fall descended floor: clear mercy and spawn new floor's monsters
                 * (exact ASM order: even lethal hole falls descend & populate floor N+1
                 * before the 4-HP landing damage triggers $0C13 death collapse!).
                 */
                if (m->current_floor != prev_floor) {
                    m->combat.room_entry_mercy = 0u;
                    if (ops->spawn_monsters != NULL) {
                        ops->spawn_monsters(m, ops->rom);
                    }
                    return ev;
                }

                /* Exact Bank 0 $3467-$348B: same-room move checks auto-target lock-on ($C125=7)
                 * BEFORE running the monster turn so the player gets first strike!
                 */
                if (ev == WORLD_EVENT_MOVED && d->run_outcome == RUN_ACTIVE) {
                    if (try_auto_target_adjacent_monster(m, ops)) {
                        return WORLD_EVENT_TARGET_SELECTED;
                    }
                    run_post_turn(m, ops);
                    return ev;
                }

                /* Exact Bank 0 $0B46-$0B50 -> $0B62 -> $30AD -> $0BBF: poison ticks BEFORE
                 * Room-to-Room fade ($C10A=0)! Lethal poison kills the player in the OLD room.
                 */
                if (ev == WORLD_EVENT_ROOM_CHANGED && d->run_outcome == RUN_ACTIVE) {
                    if (m->combat.poison_turns > 1u && m->stats.hp <= 1u) {
                        d->active_room   = prev_room;
                        d->player_row    = prev_pr;
                        d->player_col    = prev_pc;
                        d->visited_rooms = prev_vis;
                        m->combat.room_entry_mercy = 0u;
                        tick_poison_only(m);
                        return WORLD_EVENT_PLAYER_DIED;
                    }
                    run_post_turn_ex(m, ops, true);
                    return ev;
                }
            }

            /* Exact Bank 0 $3644 -> $3505 -> $3E3F ($C126=7): bumping a solid wall
             * updates facing AND consumes a turn (collapses $0F, ticks poison/buffs & runs monsters).
             */
            if (ev == WORLD_EVENT_BLOCKED && d->run_outcome == RUN_ACTIVE) {
                d->turn_count++;
                run_inplace_post_turn(m, ops);
                if (d->last_world_event == WORLD_EVENT_HOLE_FELL) {
                    return WORLD_EVENT_HOLE_FELL;
                }
                return ev;
            }

            if (d->turn_count != prev_turns && d->run_outcome == RUN_ACTIVE) {
                run_post_turn(m, ops);
            }
            return ev;
        }

        /* 5b. A button ($369A-$3719): pickup exposed item/gold, else stairs/warp/exit,
         * else open Inventory Action Menu ($C125=2, $36B9).
         */
        if ((pressed_input & INPUT_A) != 0u) {
            if (ops->begin_pickup != NULL) {
                WorldEvent p_ev = ops->begin_pickup(m);
                if (p_ev != WORLD_EVENT_NONE) {
                    m->ui.frame_ticks++;
                    /* Exact Bank 0 $371A -> Bank 1 $50DF/$5068 -> $0B28/$5D30: both Gold pickup
                     * (POPUP_GOLD) and Orb pickup in Quest 3 (POPUP_ITEM after $50A2 recounts $C16C)
                     * immediately trigger quest completion & spawn Exit Door ($11) before popup dismiss.
                     */
                    if ((p_ev == WORLD_EVENT_GOLD_PICKED_UP ||
                         (p_ev == WORLD_EVENT_ITEM_PICKED_UP &&
                          m->quest.quest_type == QUEST_ORB &&
                          m->combat.pending_pickup_id == ITEM_ORB)) &&
                        ops->check_quest_complete != NULL) {
                        (void)ops->check_quest_complete(m, ops->rom);
                    }
                    return p_ev;
                }
            } else if (ops->pickup_at_player != NULL) {
                WorldEvent p_ev = ops->pickup_at_player(m);
                if (p_ev != WORLD_EVENT_NONE) {
                    m->ui.frame_ticks++;
                    d->turn_count++;
                    run_inplace_post_turn(m, ops);
                    return p_ev;
                }
            }

            /* Exact Bank 0 $0B46-$0B50: tick poison BEFORE Stairs descent ($C10A=1)
             * or Warp ($C10A=6) so lethal poison kills the player on the current
             * floor/room (without descending or emitting CN_EV_FLOOR_ENTERED)!
             */
            if (d->active_room >= 1u && d->active_room <= d->room_count) {
                uint8_t cur_raw = d->rooms[d->active_room - 1u].tiles[d->player_row][d->player_col];
                if (cur_raw == 0x10u && m->current_floor < d->max_floor) {
                    m->combat.room_entry_mercy = 0u;
                    tick_poison_only(m);
                    if (d->run_outcome == RUN_GAME_OVER) {
                        d->turn_count++;
                        return WORLD_EVENT_PLAYER_DIED;
                    }
                    ev = (ops->world_step != NULL)
                        ? ops->world_step(m, INPUT_A, ops->rom)
                        : WORLD_EVENT_NONE;
                    if (m->scene != SCENE_DUNGEON) {
                        return ev;
                    }
                    if (m->current_floor != prev_floor && d->run_outcome == RUN_ACTIVE &&
                        ops->spawn_monsters != NULL) {
                        ops->spawn_monsters(m, ops->rom);
                    }
                    return ev;
                }
                if (cur_raw == 0x20u && m->combat.poison_turns > 1u && m->stats.hp <= 1u) {
                    m->combat.room_entry_mercy = 0u;
                    d->turn_count++;
                    tick_poison_only(m);
                    return WORLD_EVENT_PLAYER_DIED;
                }
            }

            ev = (ops->world_step != NULL)
                ? ops->world_step(m, INPUT_A, ops->rom)
                : WORLD_EVENT_NONE;

            if (m->scene != SCENE_DUNGEON) {
                return ev;
            }

            if (ev == WORLD_EVENT_QUEST_CLEARED) {
                /* Exact Bank 0 $33AE-$33C5 + $0B46-$0B4D before $0B50 ($C10A=3 -> $0BD4):
                 * clear room_entry_mercy and tick poison BEFORE Quest Clear (without
                 * ticking buff_turns $0DB5); if poison kills the player (HP -> 0),
                 * Game Over preempts Quest Clear!
                 */
                m->combat.room_entry_mercy = 0u;
                if (m->combat.poison_turns > 0u) {
                    d->run_outcome = RUN_ACTIVE;
                    tick_poison_only(m);
                    if (d->run_outcome == RUN_GAME_OVER) {
                        return WORLD_EVENT_PLAYER_DIED;
                    }
                    d->run_outcome      = RUN_CLEARED;
                    d->last_world_event = WORLD_EVENT_QUEST_CLEARED;
                }
                unlock_next_level_on_clear(m);
                return ev;
            }

            /* Warp ($C10A=6 -> $0C55 -> $30AD -> $0C6E): BOTH unblocked and destination-blocked
             * warps set room_entry_mercy ($C25F=1) and run the monster turn ($451F).
             */
            if ((ev == WORLD_EVENT_WARPED || ev == WORLD_EVENT_BLOCKED) && d->run_outcome == RUN_ACTIVE) {
                run_post_turn_ex(m, ops, true);
                return ev;
            }

            /* Plain floor or locked exit door ($36B9 / $36D3): open Item Menu ($C125=2)! */
            if (ev == WORLD_EVENT_NONE && d->run_outcome == RUN_ACTIVE) {
                open_item_menu(m, ops);
                return WORLD_EVENT_NONE;
            }

            if (d->turn_count != prev_turns && d->run_outcome == RUN_ACTIVE) {
                run_inplace_post_turn(m, ops);
                if (d->last_world_event == WORLD_EVENT_HOLE_FELL) {
                    return WORLD_EVENT_HOLE_FELL;
                }
            }
            return ev;
        }

        /* 5c. B button ($372E -> $C126=6 -> $34FF): Wait / Pass 1 turn (collapses $0F, ticks & monsters). */
        if ((pressed_input & INPUT_B) != 0u) {
            m->ui.frame_ticks++;
            d->turn_count++;
            d->last_world_event = WORLD_EVENT_WAITED;
            run_inplace_post_turn(m, ops);
            if (d->last_world_event == WORLD_EVENT_HOLE_FELL) {
                return WORLD_EVENT_HOLE_FELL;
            }
            return WORLD_EVENT_WAITED;
        }

        /* 5d. START button ($3415 -> $C125=$0F): enter Pause Menu (0 turns consumed). */
        if ((pressed_input & INPUT_START) != 0u) {
            m->ui.frame_ticks++;
            m->combat.substate         = SUBSTATE_PAUSE_MENU;
            m->combat.item_menu_action = PAUSE_OPT_MAP;
            d->last_world_event        = WORLD_EVENT_NONE;
            return WORLD_EVENT_NONE;
        }

        /* Other unused inputs (e.g. INPUT_NONE / INPUT_SELECT) delegate safely. */
        return (ops->world_step != NULL)
            ? ops->world_step(m, pressed_input, ops->rom)
            : WORLD_EVENT_NONE;
    }
}
