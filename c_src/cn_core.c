/*
 * Cave Noire — Portable C99 Core Contract Implementation (c_src/cn_core.c)
 *
 * Compiles into ROM Bank 13 (-Wf-bo13) on GBDK-2020 and natively under host
 * GCC/Clang (-std=c99 -Wall -Wextra -Werror) with ZERO mutable globals, ZERO
 * GBDK/hardware headers, and ZERO dynamic allocation.
 */

#include <string.h>
#include "cn_core.h"
#include "dungeon_common.h"

/* -------------------------------------------------------------------------
 * Event Buffer Helpers (Priority-Preserving Overflow & Explicit Reporting)
 * ------------------------------------------------------------------------- */

typedef struct {
    uint8_t events_dropped;
    uint8_t critical_lost;
    uint8_t sink_error;
} EmitTrack;

static void sat_inc_u16(uint16_t *p) {
    if (*p < 0xFFFFu) {
        (*p)++;
    }
}

void cn_event_buffer_init(CnEventBuffer *buf, CnEvent *storage, uint8_t capacity) {
    if (buf == NULL) {
        return;
    }
    memset(buf, 0, sizeof(*buf));
    buf->items    = storage;
    buf->capacity = (storage != NULL) ? capacity : 0u;
}

void cn_event_buffer_clear(CnEventBuffer *buf) {
    if (buf == NULL) {
        return;
    }
    buf->count                  = 0u;
    buf->dropped_categories     = CN_EV_CAT_NONE;
    buf->overflowed             = 0u;
    buf->dropped_count          = 0u;
    buf->dropped_critical_count = 0u;
}

CnEventPushResult cn_event_buffer_push(CnEventBuffer *buf, const CnEvent *ev) {
    if (buf == NULL || ev == NULL) {
        return CN_EV_DROPPED;
    }
    if (buf->items == NULL || buf->capacity == 0u) {
        buf->overflowed = 1u;
        sat_inc_u16(&buf->dropped_count);
        buf->dropped_categories |= ev->category;
        if (ev->priority == CN_EV_PRIO_CRITICAL) {
            sat_inc_u16(&buf->dropped_critical_count);
        }
        return CN_EV_DROPPED;
    }
    if (buf->count > buf->capacity) {
        buf->count = buf->capacity;
    }
    if (buf->count < buf->capacity) {
        buf->items[buf->count++] = *ev;
        return CN_EV_STORED;
    }

    /* Buffer is full: preserve gameplay-critical events by evicting the oldest
     * NORMAL event while preserving chronological order of remaining entries.
     */
    buf->overflowed = 1u;
    if (ev->priority == CN_EV_PRIO_CRITICAL) {
        uint8_t i;
        for (i = 0u; i < buf->capacity; i++) {
            if (buf->items[i].priority == CN_EV_PRIO_NORMAL) {
                uint8_t j;
                sat_inc_u16(&buf->dropped_count);
                buf->dropped_categories |= buf->items[i].category;
                for (j = i; (uint8_t)(j + 1u) < buf->capacity; j++) {
                    buf->items[j] = buf->items[j + 1u];
                }
                buf->items[buf->capacity - 1u] = *ev;
                return CN_EV_EVICTED_NORMAL;
            }
        }
        sat_inc_u16(&buf->dropped_critical_count);
    }
    sat_inc_u16(&buf->dropped_count);
    buf->dropped_categories |= ev->category;
    return CN_EV_DROPPED;
}

static void emit_ev_struct(
    CnGame        *g,
    CnEventBuffer *events,
    EmitTrack     *trk,
    const CnEvent *ev
) {
    if (events != NULL) {
        CnEventPushResult pr = cn_event_buffer_push(events, ev);
        if (pr == CN_EV_EVICTED_NORMAL) {
            if (trk != NULL) trk->events_dropped = 1u;
        } else if (pr == CN_EV_DROPPED) {
            if (trk != NULL) {
                trk->events_dropped = 1u;
                if (ev->priority == CN_EV_PRIO_CRITICAL) {
                    trk->critical_lost = 1u;
                }
            }
        }
    }
    if (g != NULL && g->sink.emit != NULL) {
        if (!g->sink.emit(ev, g->sink.ctx)) {
            sat_inc_u16(&g->sink_dropped_count);
            if (ev->priority == CN_EV_PRIO_CRITICAL) {
                sat_inc_u16(&g->sink_dropped_critical_count);
            }
            if (trk != NULL) trk->sink_error = 1u;
        }
    }
}

static void emit_ev(
    CnGame        *g,
    CnEventBuffer *events,
    EmitTrack     *trk,
    uint8_t        type,
    uint8_t        priority,
    uint8_t        category,
    uint8_t        a,
    uint8_t        b,
    uint8_t        c,
    uint8_t        d,
    uint16_t       value
) {
    CnEvent ev;
    ev.type      = type;
    ev.priority  = priority;
    ev.category  = category;
    ev.a         = a;
    ev.b         = b;
    ev.c         = c;
    ev.d         = d;
    ev._reserved = 0u;
    ev.value     = value;
    emit_ev_struct(g, events, trk, &ev);
}

/* -------------------------------------------------------------------------
 * Built-In RAM-Backed Save Store
 * ------------------------------------------------------------------------- */

static uint8_t *mem_save_map_rw(void *ctx) {
    CnMemSaveBacking *bk = (CnMemSaveBacking *)ctx;
    if (bk == NULL || bk->buf_512 == NULL || bk->fail_map != 0u) {
        return NULL;
    }
    sat_inc_u16(&bk->map_count);
    return bk->buf_512;
}

static bool mem_save_unmap_rw(bool dirty, void *ctx) {
    CnMemSaveBacking *bk = (CnMemSaveBacking *)ctx;
    if (bk == NULL || bk->fail_unmap != 0u) {
        return false;
    }
    if (dirty) {
        sat_inc_u16(&bk->flush_count);
    }
    return true;
}

void cn_save_store_memory_init(
    CnMemSaveBacking *backing,
    uint8_t           buf_512[SRAM_SAVE_SIZE],
    CnSaveStore      *out_store
) {
    if (out_store != NULL) {
        memset(out_store, 0, sizeof(*out_store));
    }
    if (backing == NULL || out_store == NULL) {
        return;
    }
    memset(backing, 0, sizeof(*backing));
    backing->buf_512    = buf_512;
    out_store->map_rw   = mem_save_map_rw;
    out_store->unmap_rw = mem_save_unmap_rw;
    out_store->ctx      = backing;
}

/* -------------------------------------------------------------------------
 * Internal Helpers
 * ------------------------------------------------------------------------- */

static bool is_ready(const CnGame *g) {
    return (g != NULL && g->initialized != 0u && g->model != NULL &&
            g->data != NULL && g->data->valid != 0u && g->backend != NULL);
}

static bool backend_is_complete(const CnBackendOps *b) {
    return (b != NULL &&
            b->model_init != NULL &&
            b->menu_step != NULL &&
            b->turn_enter_floor != NULL &&
            b->turn_step != NULL &&
            b->sram_is_valid != NULL &&
            b->sram_init_blank != NULL &&
            b->sram_serialize != NULL &&
            b->sram_write_profile != NULL &&
            b->sram_write_last_quest != NULL &&
            b->sram_write_quest_unlock != NULL &&
            b->sram_deserialize != NULL &&
            b->sram_load_quest_progress != NULL &&
            b->sram_read_attempts != NULL &&
            b->sram_inc_attempts != NULL &&
            b->sram_read_clears != NULL &&
            b->sram_inc_clears != NULL);
}

static uint8_t count_inv_slots(const GameModel *m) {
    uint8_t i, n = 0u;
    for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
        if (m->inventory[i] != ITEM_NONE) {
            n++;
        }
    }
    return n;
}

static uint8_t max_floor_local(const CnGameData *data, uint8_t quest_type, uint8_t quest_level) {
    const DungeonRomSource *src = cn_data_rom_source(data);
    uint16_t addr;
    if (src == NULL || quest_type < QUEST_MONSTER || quest_type > QUEST_FAIRY ||
        quest_level < 1u || quest_level > MODEL_MAX_LEVEL) {
        return 0u;
    }
    addr = (uint16_t)(0x7216u + (uint16_t)quest_type * 10u + (uint16_t)(quest_level - 1u));
    return cn_bcd_to_bin(cn_rom_u8(src, CN_ROM_BANK_2, addr));
}

static CnStatus run_save_op(
    CnGame        *g,
    uint8_t        op_kind,
    CnEventBuffer *events,
    EmitTrack     *trk
) {
    uint8_t *buf;
    bool dirty = false;
    bool was_valid = false;
    bool ok = true;

    if (g->save.map_rw == NULL) {
        return CN_OK; /* Persistence explicitly disabled */
    }
    buf = g->save.map_rw(g->save.ctx);
    if (buf == NULL) {
        g->last_save_error = (uint8_t)CN_ERR_IO;
        emit_ev(g, events, trk, CN_EV_SAVE_FAILED, CN_EV_PRIO_CRITICAL,
                CN_EV_CAT_PERSISTENCE, op_kind, (uint8_t)CN_ERR_IO, 0u, 0u, 0u);
        return CN_ERR_IO;
    }

    switch (op_kind) {
        case CN_SAVE_OP_LOAD_OR_INIT:
            was_valid = g->backend->sram_is_valid(buf);
            if (!was_valid) {
                g->backend->sram_init_blank(buf);
                dirty = true;
            }
            (void)g->backend->sram_deserialize(g->model, buf);
            break;

        case CN_SAVE_OP_FULL:
            if (!g->backend->sram_is_valid(buf)) {
                g->backend->sram_init_blank(buf);
            }
            g->backend->sram_serialize(g->model, buf);
            dirty = true;
            break;

        case CN_SAVE_OP_ERASE_ALL:
            g->backend->sram_init_blank(buf);
            dirty = true;
            break;

        case CN_SAVE_OP_PROFILE:
            if (!g->backend->sram_is_valid(buf)) {
                g->backend->sram_init_blank(buf);
            }
            g->backend->sram_write_profile(g->model, buf);
            dirty = true;
            break;

        case CN_SAVE_OP_RELOAD_QUEST:
            was_valid = g->backend->sram_load_quest_progress(g->model, buf);
            break;

        case CN_SAVE_OP_LAST_QUEST:
            if (!g->backend->sram_is_valid(buf)) {
                g->backend->sram_init_blank(buf);
            }
            g->backend->sram_write_last_quest(g->model, buf);
            dirty = true;
            break;

        case CN_SAVE_OP_ATTEMPT:
            /* Consistent policy with CLEAR_UNLOCK: init blank if header missing */
            if (!g->backend->sram_is_valid(buf)) {
                g->backend->sram_init_blank(buf);
            }
            g->backend->sram_inc_attempts(buf, g->model->quest.quest_type, g->model->quest.quest_level);
            dirty = true;
            break;

        case CN_SAVE_OP_CLEAR_UNLOCK:
            if (!g->backend->sram_is_valid(buf)) {
                g->backend->sram_init_blank(buf);
            }
            g->backend->sram_inc_clears(buf, g->model->quest.quest_type, g->model->quest.quest_level);
            g->backend->sram_write_quest_unlock(g->model, buf);
            dirty = true;
            break;

        default:
            break;
    }

    if (g->save.unmap_rw != NULL) {
        ok = g->save.unmap_rw(dirty, g->save.ctx);
    }
    if (!ok) {
        g->last_save_error = (uint8_t)CN_ERR_IO;
        emit_ev(g, events, trk, CN_EV_SAVE_FAILED, CN_EV_PRIO_CRITICAL,
                CN_EV_CAT_PERSISTENCE, op_kind, (uint8_t)CN_ERR_IO, 0u, 0u, 0u);
        return CN_ERR_IO;
    }

    /* Commit model flags ONLY after unmap/flush succeeds (M5). */
    if (op_kind == CN_SAVE_OP_ERASE_ALL) {
        g->model->combat.sram_valid = 1u;
    }
    g->last_save_error = (uint8_t)CN_OK;

    if (op_kind == CN_SAVE_OP_LOAD_OR_INIT || op_kind == CN_SAVE_OP_RELOAD_QUEST) {
        emit_ev(g, events, trk, CN_EV_SAVE_LOADED, CN_EV_PRIO_CRITICAL,
                CN_EV_CAT_PERSISTENCE, was_valid ? 1u : 0u, op_kind, 0u, 0u, 0u);
    } else if (dirty) {
        emit_ev(g, events, trk, CN_EV_SAVE_WRITTEN, CN_EV_PRIO_CRITICAL,
                CN_EV_CAT_PERSISTENCE, op_kind, 0u, 0u, 0u, 0u);
    }
    return CN_OK;
}

/* -------------------------------------------------------------------------
 * Lifecycle API
 * ------------------------------------------------------------------------- */

CnStatus cn_game_init(
    CnGame             *g,
    GameModel          *model_storage,
    const CnGameData   *data,
    const CnBackendOps *backend,
    const CnSaveStore  *save,
    uint16_t            initial_rng_seed,
    CnEventBuffer      *events
) {
    EmitTrack trk;
    CnStatus st;

    memset(&trk, 0, sizeof(trk));
    if (g == NULL || model_storage == NULL || data == NULL || data->valid == 0u ||
        !backend_is_complete(backend)) {
        return CN_ERR_INVALID_ARG;
    }
    memset(g, 0, sizeof(*g));
    g->model   = model_storage;
    g->data    = data;
    g->backend = backend;
    if (save != NULL) {
        g->save = *save;
    }

    g->backend->model_init(g->model);
    if (initial_rng_seed != 0u) {
        g->model->rng_state = initial_rng_seed;
    }
    g->initialized = 1u;

    if (g->save.map_rw != NULL) {
        st = run_save_op(g, CN_SAVE_OP_LOAD_OR_INIT, events, &trk);
        if (st != CN_OK) {
            /* Instance remains initialized and playable in memory (unsaved). */
            return st;
        }
    }
    return (trk.critical_lost || trk.sink_error) ? CN_ERR_EVENT_OVERFLOW : CN_OK;
}

CnStatus cn_game_reset(
    CnGame        *g,
    uint16_t       rng_seed,
    bool           reload_save,
    CnEventBuffer *events
) {
    uint8_t prev_scene;
    EmitTrack trk;
    CnStatus st = CN_OK;

    memset(&trk, 0, sizeof(trk));
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    if (g->in_step != 0u) {
        return CN_ERR_REENTRANT;
    }
    prev_scene = g->model->scene;
    g->last_save_error             = (uint8_t)CN_OK;
    g->sink_dropped_count          = 0u;
    g->sink_dropped_critical_count = 0u;

    g->backend->model_init(g->model);
    if (rng_seed != 0u) {
        g->model->rng_state = rng_seed;
    }
    if (reload_save && g->save.map_rw != NULL) {
        st = run_save_op(g, CN_SAVE_OP_LOAD_OR_INIT, events, &trk);
    }
    if (g->model->scene != prev_scene) {
        emit_ev(g, events, &trk, CN_EV_SCENE_CHANGED, CN_EV_PRIO_CRITICAL,
                CN_EV_CAT_SCENE, prev_scene, g->model->scene, 0u, 0u, 0u);
    }
    if (st != CN_OK) {
        return st;
    }
    return (trk.critical_lost || trk.sink_error) ? CN_ERR_EVENT_OVERFLOW : CN_OK;
}

CnStatus cn_game_shutdown(CnGame *g) {
    if (g == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    if (g->in_step != 0u) {
        return CN_ERR_REENTRANT;
    }
    memset(g, 0, sizeof(*g));
    return CN_OK;
}

void cn_game_set_event_sink(CnGame *g, const CnEventSink *sink) {
    if (g == NULL || g->in_step != 0u) {
        return;
    }
    if (sink == NULL) {
        memset(&g->sink, 0, sizeof(g->sink));
    } else {
        g->sink = *sink;
    }
}

CnStatus cn_game_seed_rng(CnGame *g, uint16_t seed) {
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    g->model->rng_state = seed;
    return CN_OK;
}

void cn_game_clear_view_dirty(CnGame *g, uint8_t dirty_mask) {
    if (!is_ready(g)) {
        return;
    }
    g->model->dungeon.view_dirty &= (uint8_t)(~dirty_mask);
}

/* -------------------------------------------------------------------------
 * Direct Deterministic Floor Entry & Per-Frame Step
 * ------------------------------------------------------------------------- */

CnStatus cn_game_enter_dungeon_floor(
    CnGame        *g,
    uint8_t        quest_type,
    uint8_t        quest_level,
    uint8_t        floor,
    uint16_t       seed,
    CnEventBuffer *events
) {
    GameModel *m;
    uint8_t prev_scene, max_f;
    EmitTrack trk;

    memset(&trk, 0, sizeof(trk));
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    if (g->in_step != 0u) {
        return CN_ERR_REENTRANT;
    }
    if (quest_type < QUEST_MONSTER || quest_type > QUEST_FAIRY ||
        quest_level < 1u || quest_level > MODEL_MAX_LEVEL || floor < 1u) {
        return CN_ERR_OUT_OF_RANGE;
    }
    max_f = max_floor_local(g->data, quest_type, quest_level);
    if (max_f == 0u || floor > max_f) {
        return CN_ERR_OUT_OF_RANGE;
    }

    m          = g->model;
    prev_scene = m->scene;

    /* Reset transient run status/progress cleanly for a deterministic floor start (M13). */
    m->dungeon.quest_complete = 0u;
    m->dungeon.quest_progress = 0u;
    m->dungeon.turn_count     = 0u;
    m->combat.poison_turns    = 0u;
    m->combat.active_buff     = 0u;
    m->combat.buff_turns      = 0u;
    m->combat.temp_atk_bonus  = 0u;
    m->combat.temp_def_bonus  = 0u;

    m->quest.quest_type   = quest_type;
    m->quest.quest_level  = quest_level;
    m->quest.quest_target = cn_quest_target_for(quest_type, quest_level);
    cn_base_stats_for_level(quest_level, &m->stats);
    m->current_floor      = floor;
    m->rng_state          = seed;

    g->in_step = 1u;
    if (!g->backend->turn_enter_floor(m, cn_data_rom_source(g->data))) {
        emit_ev(g, events, &trk, CN_EV_FLOOR_GEN_FAILED, CN_EV_PRIO_CRITICAL,
                CN_EV_CAT_WORLD, floor, 0u, 0u, 0u, 0u);
        if (m->scene != prev_scene) {
            emit_ev(g, events, &trk, CN_EV_SCENE_CHANGED, CN_EV_PRIO_CRITICAL,
                    CN_EV_CAT_SCENE, prev_scene, m->scene, 0u, 0u, 0u);
        }
        g->in_step = 0u;
        return CN_ERR_FLOOR_GEN_FAILED;
    }

    if (m->scene != prev_scene) {
        emit_ev(g, events, &trk, CN_EV_SCENE_CHANGED, CN_EV_PRIO_CRITICAL,
                CN_EV_CAT_SCENE, prev_scene, m->scene, 0u, 0u, 0u);
    }
    emit_ev(g, events, &trk, CN_EV_FLOOR_ENTERED, CN_EV_PRIO_CRITICAL,
            CN_EV_CAT_WORLD, m->current_floor, m->dungeon.room_count,
            m->dungeon.is_dark_floor, m->dungeon.theme_id, 0u);
    g->in_step = 0u;

    return (trk.critical_lost || trk.sink_error) ? CN_ERR_EVENT_OVERFLOW : CN_OK;
}

CnStatus cn_game_step(
    CnGame        *g,
    uint8_t        pressed_input,
    CnEventBuffer *events,
    CnStepResult  *out_res
) {
    CnStepResult res;
    GameModel *m;
    const DungeonRomSource *rom;
    uint8_t prev_scene, prev_substate, prev_popup, prev_room, prev_floor;
    uint8_t prev_quest_complete, prev_quest_progress, prev_run_outcome;
    uint8_t prev_hp, prev_poison;
    uint8_t prev_target_kind, prev_target_slot, prev_target_hp;
    uint8_t prev_cursor_row, prev_cursor_col;
    uint8_t prev_menu_item_id;
    uint16_t prev_turn_count;
    EmitTrack trk;

    memset(&res, 0, sizeof(res));
    memset(&trk, 0, sizeof(trk));

    if (!is_ready(g)) {
        res.status = (uint8_t)CN_ERR_NOT_INITIALIZED;
        if (out_res != NULL) *out_res = res;
        return CN_ERR_NOT_INITIALIZED;
    }
    if (g->in_step != 0u) {
        res.status = (uint8_t)CN_ERR_REENTRANT;
        if (out_res != NULL) *out_res = res;
        return CN_ERR_REENTRANT;
    }

    m   = g->model;
    rom = cn_data_rom_source(g->data);

    prev_scene          = m->scene;
    prev_substate       = m->combat.substate;
    prev_popup          = m->combat.popup_kind;
    prev_room           = m->dungeon.active_room;
    prev_floor          = m->current_floor;
    prev_quest_complete = m->dungeon.quest_complete;
    prev_quest_progress = m->dungeon.quest_progress;
    prev_run_outcome    = m->dungeon.run_outcome;
    prev_hp             = m->stats.hp;
    prev_poison         = m->combat.poison_turns;
    prev_target_kind    = m->combat.target_kind;
    prev_target_slot    = m->combat.target_slot;
    prev_target_hp      = (prev_target_kind == TARGET_MONSTER && prev_target_slot < DUNGEON_MAX_MONSTERS)
        ? m->combat.monsters[prev_target_slot].hp : 0u;
    prev_cursor_row     = m->combat.cursor_row;
    prev_cursor_col     = m->combat.cursor_col;
    prev_menu_item_id   = (m->combat.item_menu_cursor < MODEL_INVENTORY_SIZE)
        ? m->inventory[m->combat.item_menu_cursor] : ITEM_NONE;
    prev_turn_count     = m->dungeon.turn_count;

    res.prev_scene = prev_scene;
    g->in_step = 1u;

    /* A. Active Dungeon Step — never pre-mutate GameModel fields (H3) */
    if (prev_scene == SCENE_DUNGEON) {
        WorldEvent ev = g->backend->turn_step(m, pressed_input, rom);
        res.world_event = (uint8_t)ev;

        /* 1. Primary action/world semantic event */
        switch (ev) {
            case WORLD_EVENT_MOVED:
                emit_ev(g, events, &trk, CN_EV_PLAYER_MOVED, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_WORLD, m->dungeon.active_room, m->dungeon.player_row,
                        m->dungeon.player_col, m->dungeon.player_facing, 0u);
                break;
            case WORLD_EVENT_ROOM_CHANGED:
                emit_ev(g, events, &trk, CN_EV_ROOM_CHANGED, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_WORLD, prev_room, m->dungeon.active_room,
                        m->dungeon.player_row, m->dungeon.player_col, 0u);
                break;
            case WORLD_EVENT_BLOCKED:
                emit_ev(g, events, &trk, CN_EV_ACTION_BLOCKED, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_WORLD, m->dungeon.player_facing, m->dungeon.player_row,
                        m->dungeon.player_col, 0u, 0u);
                break;
            case WORLD_EVENT_SECRET_OPENED:
                emit_ev(g, events, &trk, CN_EV_SECRET_OPENED, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_WORLD, m->dungeon.active_room, m->dungeon.player_facing, 0u, 0u, 0u);
                break;
            case WORLD_EVENT_WARPED:
                emit_ev(g, events, &trk, CN_EV_WARPED, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_WORLD, prev_room, m->dungeon.active_room,
                        m->dungeon.player_row, m->dungeon.player_col, 0u);
                break;
            case WORLD_EVENT_HOLE_FELL:
                emit_ev(g, events, &trk, CN_EV_HOLE_FELL, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_WORLD, m->current_floor, m->stats.hp, 0u, 0u, 0u);
                break;
            case WORLD_EVENT_FLOOR_GEN_FAILED:
                emit_ev(g, events, &trk, CN_EV_FLOOR_GEN_FAILED, CN_EV_PRIO_CRITICAL,
                        CN_EV_CAT_WORLD, (uint8_t)(prev_floor + 1u), 0u, 0u, 0u, 0u);
                res.status = (uint8_t)CN_ERR_FLOOR_GEN_FAILED;
                break;
            case WORLD_EVENT_PLAYER_ATTACKED:
            case WORLD_EVENT_MONSTER_KILLED: {
                /* H1 fix: compute player damage safely even when a monster retaliated
                 * and overwrote `last_damage` in the same step!
                 */
                uint8_t pdmg = m->combat.last_damage;
                if (m->combat.last_combat_actor != 1u &&
                    prev_target_kind == TARGET_MONSTER && prev_target_slot < DUNGEON_MAX_MONSTERS) {
                    const MonsterSlot *tms = &m->combat.monsters[prev_target_slot];
                    uint8_t cur_hp = (tms->class_id == 0u) ? 0u : tms->hp;
                    pdmg = (prev_target_hp >= cur_hp) ? (uint8_t)(prev_target_hp - cur_hp) : 0u;
                }
                emit_ev(g, events, &trk, CN_EV_PLAYER_ATTACKED, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_COMBAT, pdmg,
                        (ev == WORLD_EVENT_MONSTER_KILLED) ? 1u : 0u, 0u, 0u, 0u);
                break;
            }
            case WORLD_EVENT_CHEST_OPENED:
                emit_ev(g, events, &trk, CN_EV_CHEST_OPENED, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_ITEM, m->dungeon.active_room, m->dungeon.player_row,
                        m->dungeon.player_col, 0u, 0u);
                break;
            case WORLD_EVENT_ITEM_PICKED_UP:
                emit_ev(g, events, &trk, CN_EV_ITEM_PICKED_UP, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_ITEM, m->combat.pending_pickup_id, count_inv_slots(m), 0u, 0u, 0u);
                break;
            case WORLD_EVENT_GOLD_PICKED_UP: {
                /* H2 fix: derive gold delta from quest_progress on Quest 2 so any
                 * subsequent combat write to `last_damage` cannot clobber it.
                 */
                uint8_t gold_amt = (m->quest.quest_type == QUEST_GOLD && m->dungeon.quest_progress >= prev_quest_progress)
                    ? (uint8_t)(m->dungeon.quest_progress - prev_quest_progress)
                    : m->combat.last_damage;
                emit_ev(g, events, &trk, CN_EV_GOLD_PICKED_UP, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_ITEM, gold_amt, m->dungeon.quest_progress, 0u, 0u, 0u);
                break;
            }
            case WORLD_EVENT_ITEM_USED:
                emit_ev(g, events, &trk, CN_EV_ITEM_USED, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_ITEM,
                        (m->combat.pending_item_id != ITEM_NONE) ? m->combat.pending_item_id : prev_menu_item_id,
                        m->combat.substate, 0u, 0u, 0u);
                break;
            case WORLD_EVENT_ITEM_DROPPED:
                emit_ev(g, events, &trk, CN_EV_ITEM_DROPPED, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_ITEM, prev_menu_item_id, count_inv_slots(m), 0u, 0u, 0u);
                break;
            case WORLD_EVENT_FAIRY_RESCUED:
                emit_ev(g, events, &trk, CN_EV_FAIRY_RESCUED, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_QUEST, m->dungeon.quest_progress, m->quest.quest_target, 0u, 0u, 0u);
                break;
            case WORLD_EVENT_WAITED:
                emit_ev(g, events, &trk, CN_EV_WAITED, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_WORLD, m->dungeon.active_room, m->dungeon.player_row,
                        m->dungeon.player_col, 0u, 0u);
                break;
            default:
                break;
        }

        /* 2. Monster combat / poison response during turn (derived without pre-mutating model) */
        {
            uint8_t post_ev = m->dungeon.last_world_event;
            bool poisoned_now = (m->combat.poison_turns > prev_poison);
            bool monster_acted =
                (post_ev == WORLD_EVENT_MONSTER_ATTACKED ||
                 post_ev == WORLD_EVENT_PLAYER_POISONED ||
                 post_ev == WORLD_EVENT_PLAYER_DIED ||
                 (m->combat.last_combat_actor == 2u && (m->stats.hp < prev_hp || poisoned_now)));
            if (monster_acted && post_ev != WORLD_EVENT_LAVA_DEATH && post_ev != WORLD_EVENT_HOLE_FELL) {
                uint8_t net_dmg = poisoned_now
                    ? COMBAT_DAMAGE_POISON
                    : ((prev_hp >= m->stats.hp) ? (uint8_t)(prev_hp - m->stats.hp) : 0u);
                emit_ev(g, events, &trk, CN_EV_MONSTER_ATTACKED, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_COMBAT, net_dmg, m->stats.hp, 0u, 0u, 0u);
            }
            if (poisoned_now) {
                emit_ev(g, events, &trk, CN_EV_PLAYER_POISONED, CN_EV_PRIO_NORMAL,
                        CN_EV_CAT_COMBAT, m->combat.poison_turns, 0u, 0u, 0u, 0u);
            }
        }

        /* 3. Floor descent */
        if (m->scene == SCENE_DUNGEON && m->current_floor != prev_floor) {
            emit_ev(g, events, &trk, CN_EV_FLOOR_ENTERED, CN_EV_PRIO_CRITICAL,
                    CN_EV_CAT_WORLD, m->current_floor, m->dungeon.room_count,
                    m->dungeon.is_dark_floor, m->dungeon.theme_id, 0u);
        }

        /* 4. Quest objective completed (Exit Door unlocked) */
        if (prev_quest_complete == 0u && m->dungeon.quest_complete != 0u) {
            emit_ev(g, events, &trk, CN_EV_QUEST_COMPLETED, CN_EV_PRIO_CRITICAL,
                    CN_EV_CAT_QUEST, m->quest.quest_type, m->dungeon.quest_progress,
                    m->quest.quest_target, 0u, 0u);
        }

        /* 5. Terminal run outcomes & ASM-matched Quest Clear persistence ($0D75-$0D78) */
        if (prev_run_outcome == RUN_ACTIVE && m->dungeon.run_outcome == RUN_GAME_OVER) {
            emit_ev(g, events, &trk, CN_EV_PLAYER_DIED, CN_EV_PRIO_CRITICAL,
                    CN_EV_CAT_COMBAT, (uint8_t)m->dungeon.last_world_event, 0u, 0u, 0u, 0u);
        }
        if (ev == WORLD_EVENT_QUEST_CLEARED) {
            uint8_t qidx = (m->quest.quest_type >= 1u && m->quest.quest_type <= MODEL_QUEST_COUNT)
                ? (uint8_t)(m->quest.quest_type - 1u) : 0u;
            emit_ev(g, events, &trk, CN_EV_QUEST_CLEARED, CN_EV_PRIO_CRITICAL,
                    CN_EV_CAT_QUEST, m->quest.quest_type, m->quest.quest_level,
                    m->quest.unlocked_level[qidx], 0u, 0u);
            if (run_save_op(g, CN_SAVE_OP_CLEAR_UNLOCK, events, &trk) != CN_OK) {
                res.save_error = 1u;
            }
        }

        /* 6. Targeting / Substate transitions */
        if (m->combat.target_kind != prev_target_kind ||
            m->combat.target_slot != prev_target_slot ||
            m->combat.cursor_row  != prev_cursor_row  ||
            m->combat.cursor_col  != prev_cursor_col) {
            emit_ev(g, events, &trk, CN_EV_TARGET_CHANGED, CN_EV_PRIO_NORMAL,
                    CN_EV_CAT_WORLD, m->combat.target_kind, m->combat.target_slot,
                    m->combat.cursor_row, m->combat.cursor_col, 0u);
        }
        if (m->combat.substate != prev_substate || m->combat.popup_kind != prev_popup) {
            emit_ev(g, events, &trk, CN_EV_SUBSTATE_CHANGED, CN_EV_PRIO_NORMAL,
                    CN_EV_CAT_SCENE, prev_substate, m->combat.substate,
                    m->combat.popup_kind, 0u, 0u);
        }

        /* 7. Turn counter & Scene exit */
        if (m->dungeon.turn_count != prev_turn_count) {
            res.turn_advanced = 1u;
            emit_ev(g, events, &trk, CN_EV_TURN_ADVANCED, CN_EV_PRIO_NORMAL,
                    CN_EV_CAT_WORLD, 0u, 0u, 0u, 0u, m->dungeon.turn_count);
        }
        if (m->scene != prev_scene) {
            res.scene_changed = 1u;
            emit_ev(g, events, &trk, CN_EV_SCENE_CHANGED, CN_EV_PRIO_CRITICAL,
                    CN_EV_CAT_SCENE, prev_scene, m->scene, 0u, 0u, 0u);
        }
    } else {
        /* B. Menu Scene Step + ASM-Matched Persistence Transitions */
        (void)g->backend->menu_step(m, pressed_input);

        /* Bank 0 $077E: Config Option 3 (Erase All) wipes SRAM before Avatar Select. */
        if (prev_scene == SCENE_CONFIG_MENU && m->scene == SCENE_CONFIG_AVATAR &&
            m->ui.config_option == CONFIG_OPT_ERASE) {
            if (run_save_op(g, CN_SAVE_OP_ERASE_ALL, events, &trk) != CN_OK) {
                res.save_error = 1u;
            }
        }
        /* Bank 0 $07B4 ($0F20): save avatar & name on finishing Name Entry. */
        if (prev_scene == SCENE_CONFIG_NAME && m->scene == SCENE_GUILD) {
            if (run_save_op(g, CN_SAVE_OP_PROFILE, events, &trk) != CN_OK) {
                res.save_error = 1u;
            }
        }
        /* Bank 0 $07F1 ($5F58 -> $0F68): reload quest progress & cursor on Quest Select. */
        if (prev_scene == SCENE_GUILD && m->scene == SCENE_QUEST_SELECT) {
            if (run_save_op(g, CN_SAVE_OP_RELOAD_QUEST, events, &trk) != CN_OK) {
                res.save_error = 1u;
            }
        }
        /* Bank 1 $60F1 ($0FA5): persist $A007/$A008 on Level Select confirm. */
        if (prev_scene == SCENE_LEVEL_SELECT && m->scene == SCENE_QUEST_CONFIRM) {
            if (run_save_op(g, CN_SAVE_OP_LAST_QUEST, events, &trk) != CN_OK) {
                res.save_error = 1u;
            }
        }
        /* Bank 0 $0881 ($0FCF): increment attempt counter on Quest Confirm OK. */
        if (prev_scene == SCENE_QUEST_CONFIRM && m->scene == SCENE_CHARACTER_SHEET) {
            if (run_save_op(g, CN_SAVE_OP_ATTEMPT, events, &trk) != CN_OK) {
                res.save_error = 1u;
            }
        }

        /* Auto-enter dungeon floor immediately on SCENE_DUNGEON_READY (same-frame parity). */
        if (m->scene == SCENE_DUNGEON_READY) {
            uint8_t target_floor = m->current_floor;
            if (g->backend->turn_enter_floor(m, rom)) {
                emit_ev(g, events, &trk, CN_EV_SCENE_CHANGED, CN_EV_PRIO_CRITICAL,
                        CN_EV_CAT_SCENE, prev_scene, m->scene, 0u, 0u, 0u);
                emit_ev(g, events, &trk, CN_EV_FLOOR_ENTERED, CN_EV_PRIO_CRITICAL,
                        CN_EV_CAT_WORLD, m->current_floor, m->dungeon.room_count,
                        m->dungeon.is_dark_floor, m->dungeon.theme_id, 0u);
            } else {
                res.status = (uint8_t)CN_ERR_FLOOR_GEN_FAILED;
                emit_ev(g, events, &trk, CN_EV_FLOOR_GEN_FAILED, CN_EV_PRIO_CRITICAL,
                        CN_EV_CAT_WORLD, target_floor, 0u, 0u, 0u, 0u);
                emit_ev(g, events, &trk, CN_EV_SCENE_CHANGED, CN_EV_PRIO_CRITICAL,
                        CN_EV_CAT_SCENE, prev_scene, m->scene, 0u, 0u, 0u);
            }
            res.scene_changed = (m->scene != prev_scene) ? 1u : 0u;
        } else if (m->scene != prev_scene) {
            res.scene_changed = 1u;
            emit_ev(g, events, &trk, CN_EV_SCENE_CHANGED, CN_EV_PRIO_CRITICAL,
                    CN_EV_CAT_SCENE, prev_scene, m->scene, 0u, 0u, 0u);
        }
    }

    g->in_step = 0u;

    res.scene                = m->scene;
    res.events_dropped       = trk.events_dropped;
    res.critical_events_lost = trk.critical_lost;
    res.sink_error           = trk.sink_error;
    if (res.status == (uint8_t)CN_OK) {
        if (res.save_error != 0u) {
            res.status = (uint8_t)CN_ERR_IO;
        } else if (res.critical_events_lost != 0u || res.sink_error != 0u) {
            res.status = (uint8_t)CN_ERR_EVENT_OVERFLOW;
        }
    }
    if (out_res != NULL) {
        *out_res = res;
    }
    return (CnStatus)res.status;
}

/* -------------------------------------------------------------------------
 * Explicit 512-Byte Persistence API
 * ------------------------------------------------------------------------- */

CnStatus cn_game_save_to_buffer(const CnGame *g, uint8_t buf[SRAM_SAVE_SIZE]) {
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    if (buf == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    if (!g->backend->sram_is_valid(buf)) {
        g->backend->sram_init_blank(buf);
    }
    g->backend->sram_serialize(g->model, buf);
    return CN_OK;
}

CnStatus cn_game_load_from_buffer(CnGame *g, const uint8_t buf[SRAM_SAVE_SIZE]) {
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    if (g->in_step != 0u) {
        return CN_ERR_REENTRANT;
    }
    if (buf == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    /* Validate BEFORE mutating live state so invalid saves never corrupt `g`. */
    if (!g->backend->sram_is_valid(buf)) {
        return CN_ERR_INVALID_SAVE;
    }
    /* M7 fix: if currently inside a dungeon run, cleanly exit to Guild before
     * applying loaded quest/profile state so mid-run dungeon state never desyncs.
     */
    if (g->model->scene == SCENE_DUNGEON) {
        g->backend->model_init(g->model);
        g->model->scene = SCENE_GUILD;
    }
    return g->backend->sram_deserialize(g->model, buf) ? CN_OK : CN_ERR_INVALID_SAVE;
}

CnStatus cn_game_erase_save_buffer(const CnGame *g, uint8_t buf[SRAM_SAVE_SIZE]) {
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    if (buf == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    g->backend->sram_init_blank(buf);
    return CN_OK;
}

CnStatus cn_game_read_save_counters(
    const CnGame  *g,
    const uint8_t  buf[SRAM_SAVE_SIZE],
    uint8_t        quest_type,
    uint8_t        quest_level,
    uint8_t       *out_attempts,
    uint8_t       *out_clears
) {
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    if (buf == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    if (quest_type < QUEST_MONSTER || quest_type > QUEST_FAIRY ||
        quest_level < 1u || quest_level > MODEL_MAX_LEVEL) {
        return CN_ERR_OUT_OF_RANGE;
    }
    if (!g->backend->sram_is_valid(buf)) {
        return CN_ERR_INVALID_SAVE;
    }
    if (out_attempts != NULL) {
        *out_attempts = g->backend->sram_read_attempts(buf, quest_type, quest_level);
    }
    if (out_clears != NULL) {
        *out_clears = g->backend->sram_read_clears(buf, quest_type, quest_level);
    }
    return CN_OK;
}

CnStatus cn_game_store_load_or_init(CnGame *g, CnEventBuffer *events) {
    EmitTrack trk;
    CnStatus st;
    memset(&trk, 0, sizeof(trk));
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    if (g->in_step != 0u) {
        return CN_ERR_REENTRANT;
    }
    if (g->save.map_rw == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    st = run_save_op(g, CN_SAVE_OP_LOAD_OR_INIT, events, &trk);
    if (st != CN_OK) {
        return st;
    }
    return (trk.critical_lost || trk.sink_error) ? CN_ERR_EVENT_OVERFLOW : CN_OK;
}

CnStatus cn_game_store_save_full(CnGame *g, CnEventBuffer *events) {
    EmitTrack trk;
    CnStatus st;
    memset(&trk, 0, sizeof(trk));
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    if (g->in_step != 0u) {
        return CN_ERR_REENTRANT;
    }
    if (g->save.map_rw == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    st = run_save_op(g, CN_SAVE_OP_FULL, events, &trk);
    if (st != CN_OK) {
        return st;
    }
    return (trk.critical_lost || trk.sink_error) ? CN_ERR_EVENT_OVERFLOW : CN_OK;
}

/* -------------------------------------------------------------------------
 * Read-Only Value-Snapshot Views
 * ------------------------------------------------------------------------- */

CnStatus cn_view_session(const CnGame *g, CnSessionView *out) {
    const GameModel *m;
    if (out == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    m = g->model;
    out->scene            = m->scene;
    out->current_floor    = m->current_floor;
    out->rng_state        = m->rng_state;
    out->run_outcome      = m->dungeon.run_outcome;
    out->substate         = m->combat.substate;
    out->popup_kind       = m->combat.popup_kind;
    out->view_dirty       = m->dungeon.view_dirty;
    out->sram_valid       = m->combat.sram_valid;
    out->turn_count       = m->dungeon.turn_count;
    out->last_world_event = m->dungeon.last_world_event;
    return CN_OK;
}

CnStatus cn_view_player(const CnGame *g, CnPlayerView *out) {
    const GameModel *m;
    if (out == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    m = g->model;
    out->avatar            = m->profile.avatar;
    memcpy(out->name, m->profile.name, MODEL_NAME_LEN);
    out->name_len          = m->profile.name_len;
    out->hp                = m->stats.hp;
    out->max_hp            = m->stats.max_hp;
    out->attack            = m->stats.attack;
    out->defense           = m->stats.defense;
    out->lucky             = m->stats.lucky;
    out->eff_attack        = cn_effective_attack(m);
    out->eff_defense       = cn_effective_defense(m);
    out->sword_bonus       = m->combat.sword_bonus;
    out->shield_bonus      = m->combat.shield_bonus;
    out->temp_atk_bonus    = m->combat.temp_atk_bonus;
    out->temp_def_bonus    = m->combat.temp_def_bonus;
    out->active_buff       = m->combat.active_buff;
    out->buff_turns        = m->combat.buff_turns;
    out->poison_turns      = m->combat.poison_turns;
    out->room_entry_mercy  = m->combat.room_entry_mercy;
    out->active_room       = m->dungeon.active_room;
    out->row               = m->dungeon.player_row;
    out->col               = m->dungeon.player_col;
    out->facing            = m->dungeon.player_facing;
    out->warning_flags     = m->dungeon.warning_flags;
    out->last_damage       = m->combat.last_damage;
    out->last_combat_actor = m->combat.last_combat_actor;
    return CN_OK;
}

CnStatus cn_view_quest(const CnGame *g, CnQuestView *out) {
    const GameModel *m;
    if (out == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    m = g->model;
    out->quest_type     = m->quest.quest_type;
    out->quest_level    = m->quest.quest_level;
    out->quest_target   = m->quest.quest_target;
    out->quest_progress = m->dungeon.quest_progress;
    out->quest_complete = m->dungeon.quest_complete;
    out->max_floor      = m->dungeon.max_floor;
    memcpy(out->unlocked_level, m->quest.unlocked_level, MODEL_QUEST_COUNT);
    memcpy(out->selected_level, m->quest.selected_level, MODEL_QUEST_COUNT);
    return CN_OK;
}

CnStatus cn_view_inventory(const CnGame *g, CnInventoryView *out) {
    const GameModel *m;
    if (out == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    m = g->model;
    memcpy(out->slots, m->inventory, MODEL_INVENTORY_SIZE);
    out->count                = count_inv_slots(m);
    out->menu_action          = m->combat.item_menu_action;
    out->menu_cursor          = m->combat.item_menu_cursor;
    out->pending_pickup_id    = m->combat.pending_pickup_id;
    out->pending_item_id      = m->combat.pending_item_id;
    out->last_orb_scan_result = m->combat.last_orb_scan_result;
    return CN_OK;
}

CnStatus cn_view_ui(const CnGame *g, CnUiView *out) {
    const GameModel *m;
    if (out == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    m = g->model;
    out->guild_cursor        = m->ui.guild_cursor;
    out->map_row             = m->ui.map_row;
    out->map_col             = m->ui.map_col;
    out->confirm_cursor      = m->ui.confirm_cursor;
    out->config_option       = m->ui.config_option;
    out->config_confirm      = m->ui.config_confirm;
    out->name_grid_row       = m->ui.name_grid_row;
    out->name_grid_col       = m->ui.name_grid_col;
    out->loadout_revealed    = m->ui.loadout_revealed;
    out->loadout_timer       = m->ui.loadout_timer;
    out->frame_ticks         = m->ui.frame_ticks;
    out->bgm_muted           = m->ui.bgm_muted;
    out->target_kind         = m->combat.target_kind;
    out->target_slot         = m->combat.target_slot;
    out->auto_target_pending = m->combat.auto_target_pending;
    out->cursor_row          = m->combat.cursor_row;
    out->cursor_col          = m->combat.cursor_col;
    return CN_OK;
}

CnStatus cn_view_dungeon(const CnGame *g, CnDungeonView *out) {
    const DungeonState *d;
    if (out == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    d = &g->model->dungeon;
    out->active_room     = d->active_room;
    out->room_count      = d->room_count;
    out->theme_id        = d->theme_id;
    out->max_floor       = d->max_floor;
    out->spawn_tier      = d->spawn_tier;
    out->layout_tier     = d->layout_tier;
    out->floor_transform = d->floor_transform;
    out->is_dark_floor   = d->is_dark_floor;
    out->start_room      = d->start_room;
    out->stairs_room     = d->stairs_room;
    out->exit_room       = d->exit_room;
    out->key_room        = d->key_room;
    out->fairy_room      = d->fairy_room;
    out->warp_a_room     = d->warp_a_room;
    out->warp_b_room     = d->warp_b_room;
    out->overlay_count   = d->overlay_count;
    out->visited_rooms   = d->visited_rooms;
    memcpy(out->floor_grid, d->floor_grid, DUNGEON_GRID_CELLS);
    return CN_OK;
}

CnStatus cn_view_room(const CnGame *g, uint8_t room_id, CnRoomView *out) {
    const DungeonState *d;
    const DungeonRoom *rm;
    uint8_t r, c;

    if (out == NULL) {
        return CN_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    if (!is_ready(g)) {
        return CN_ERR_NOT_INITIALIZED;
    }
    d = &g->model->dungeon;
    if (room_id < 1u || room_id > d->room_count || room_id > DUNGEON_MAX_ROOMS) {
        return CN_ERR_OUT_OF_RANGE;
    }
    rm = &d->rooms[room_id - 1u];
    out->room_id      = room_id;
    out->template_id  = rm->template_id;
    out->flip_flags   = rm->flip_flags;
    out->open_exits   = rm->open_exits;
    out->secret_exits = rm->secret_exits;
    out->grid_row     = rm->grid_row;
    out->grid_col     = rm->grid_col;

    for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
        out->dark_rows[r] = rm->dark_rows[r];
        for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
            uint8_t raw = rm->tiles[r][c];
            out->tiles[r][c] = raw;
            if ((raw & DUNGEON_OVERLAY_FLAG) != 0u) {
                uint8_t idx = (uint8_t)(raw & 0x7Fu);
                out->overlay_items[r][c] = (idx < DUNGEON_MAX_OVERLAYS) ? d->overlay_item[idx] : 0u;
            } else {
                out->overlay_items[r][c] = 0u;
            }
        }
    }
    return CN_OK;
}

bool cn_room_view_is_dark(const CnRoomView *rv, uint8_t row, uint8_t col) {
    if (rv == NULL || row >= DUNGEON_ROOM_ROWS || col >= DUNGEON_ROOM_COLS) {
        return false;
    }
    return ((rv->dark_rows[row] & (uint16_t)(1u << col)) != 0u);
}

uint8_t cn_view_monsters(
    const CnGame  *g,
    uint8_t        room_filter,
    CnMonsterView *out_buf,
    uint8_t        max_count
) {
    uint8_t i, total = 0u;
    if (!is_ready(g)) {
        return 0u;
    }
    for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
        const MonsterSlot *ms = &g->model->combat.monsters[i];
        if (ms->class_id == 0u) {
            continue;
        }
        if (room_filter != 0u && ms->room_id != room_filter) {
            continue;
        }
        if (out_buf != NULL && total < max_count) {
            uint8_t fp = cn_monster_footprint(ms->class_id);
            CnMonsterView *mv = &out_buf[total];
            mv->slot              = i;
            mv->class_id          = ms->class_id;
            mv->room_id           = ms->room_id;
            mv->row               = ms->row;
            mv->col               = ms->col;
            mv->width             = (fp == 2u || fp == 4u) ? 2u : 1u;
            mv->height            = (fp == 3u || fp == 4u) ? 2u : 1u;
            mv->hp                = ms->hp;
            mv->attack            = ms->attack;
            mv->defense           = ms->defense;
            mv->combat_table      = ms->combat_table;
            mv->anim_state        = ms->anim_state;
            mv->anim_mask         = ms->anim_mask;
            mv->flags             = ms->flags;
            mv->ai_state          = ms->ai_state;
            mv->is_sleeping_mimic = (ms->class_id == 25u && ms->anim_state == 6u && ms->hp == ms->extra_state) ? 1u : 0u;
        }
        total++;
    }
    return total;
}
