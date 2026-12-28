/*
 * Cave Noire — Portable C99 Core Contract (c_src/cn_core.h)
 *
 * Single platform-independent API for consuming Cave Noire's verified gameplay
 * engine from Game Boy (GBDK-2020), desktop native C/C++, TI-84 CE, or
 * browser/WASM frontends without touching mutable `GameModel` internals or
 * duplicating Bank 0 / Bank 1 persistence timing rules.
 *
 * Guarantees & Contracts:
 *   1. Instance Isolation & Reentrancy:
 *      - Zero mutable static/global state inside the portable core.
 *      - Multiple independent `CnGame` / `CnNativeInstance` instances coexist
 *        and interleave steps safely.
 *      - Calling `cn_game_step()`, `cn_game_reset()`, or `cn_game_shutdown()`
 *        reentrantly from inside an active `CnEventSink` callback is rejected
 *        with `CN_ERR_REENTRANT`.
 *   2. Input & Timing Semantics:
 *      - `cn_game_step(g, pressed_input, events, out_res)` advances one logical
 *        tick (1 Game Boy frame at ~60 Hz during menu pacing/blink; turn-based
 *        in `SCENE_DUNGEON`, advancing turns strictly on committed player
 *        actions with ASM Bank 0 $3392 priority: R > L > U > D > A > B).
 *      - `pressed_input` is a bitmask of newly-pressed edge bits (`INPUT_*`).
 *      - `SCENE_ITEM_LOADOUT -> SCENE_DUNGEON_READY` immediately attempts floor
 *        generation in the same step, landing in `SCENE_DUNGEON` on success or
 *        falling back safely to `SCENE_GUILD` (`CN_EV_FLOOR_GEN_FAILED`).
 *      - All step/store results are written via fixed-width output structs (no
 *        struct-by-value return across GBDK bank trampolines; ABI-stable across
 *        C, C++, SM83, and WASM FFI).
 *   3. Read-Only Views:
 *      - All `cn_view_*()` functions copy out self-contained value snapshots
 *        with zero borrowed pointers. Snapshots remain valid indefinitely after
 *        subsequent `cn_game_step()` or `cn_game_shutdown()` calls.
 *   4. Semantic Events, Canonical Phase Order, Lifetime & Overflow:
 *      - Events are emitted in a deterministic canonical phase order at step
 *        completion: primary action -> monster combat/poison -> floor descent
 *        -> quest completion -> terminal outcome + clear persistence -> target
 *        / substate transitions -> turn counter -> scene change. Multiple
 *        monster attacks in one turn coalesce into the net combat event.
 *      - Buffered events persist until the caller calls `cn_event_buffer_clear()`.
 *      - Overflow NEVER silently drops gameplay-critical information:
 *          * `cn_event_buffer_push()` returns `CN_EV_STORED`,
 *            `CN_EV_EVICTED_NORMAL` (critical event preserved by evicting the
 *            oldest `NORMAL` event in chronological order), or `CN_EV_DROPPED`.
 *          * `CnStepResult.events_dropped` is set (1) whenever any event was
 *            evicted/dropped; `CnStepResult.critical_events_lost` is set (1)
 *            only if a `CRITICAL` event could not be stored in the buffer;
 *            `CnStepResult.sink_error` is set (1) if the streaming sink
 *            returned false. `status` becomes `CN_ERR_EVENT_OVERFLOW` when
 *            `critical_events_lost != 0` or `sink_error != 0`.
 *          * On Game Boy (GBDK-2020), any installed `CnEventSink.emit` must
 *            reside in ROM Bank 0 or Bank 13.
 *   5. Explicit Persistence (512-byte Konami SRAM Format):
 *      - Core automatically invokes `CnSaveStore` at ASM-verified transitions:
 *        Config Erase All ($077E), Name Entry Finish ($0F20), Quest Select
 *        reload ($0F68), Level Select confirm ($0FA5), Quest Confirm OK
 *        attempt counter ($0FCF), Quest Cleared counter + unlock ($0D75/$0FB7).
 *      - If `cn_game_init()` returns `CN_ERR_IO`, the instance IS initialized
 *        and playable in memory (unsaved), with `last_save_error == CN_ERR_IO`
 *        and `CN_EV_SAVE_FAILED` emitted.
 *      - Native file/localStorage backends should write atomically (temp file
 *        + rename) inside `unmap_rw(dirty=true)` and return false on error.
 *      - `cn_game_load_from_buffer()` validates magic/header before mutating
 *        state (never corrupting live state on `CN_ERR_INVALID_SAVE`); loading
 *        during an active dungeon cleanly resets dungeon state to `SCENE_GUILD`.
 *
 * ZERO GBDK, OS, stdio, or dynamic memory allocation dependencies.
 */

#ifndef CAVE_NOIRE_CN_CORE_H
#define CAVE_NOIRE_CN_CORE_H

#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
#include "game_model.h"
#include "cn_data.h"
#include "game_turn.h"

#ifdef __cplusplus
extern "C" {
#endif

/* -------------------------------------------------------------------------
 * Semantic Events (Caller-Owned Bounded Buffer & Optional Streaming Sink)
 * ------------------------------------------------------------------------- */

typedef enum {
    CN_EV_PRIO_NORMAL   = 0u,
    CN_EV_PRIO_CRITICAL = 1u
} CnEventPriority;

typedef enum {
    CN_EV_CAT_NONE        = 0x00u,
    CN_EV_CAT_SCENE       = 0x01u,
    CN_EV_CAT_WORLD       = 0x02u,
    CN_EV_CAT_COMBAT      = 0x04u,
    CN_EV_CAT_ITEM        = 0x08u,
    CN_EV_CAT_QUEST       = 0x10u,
    CN_EV_CAT_PERSISTENCE = 0x20u
} CnEventCategory;

typedef enum {
    CN_EV_STORED         = 0u, /* Stored directly without overflow */
    CN_EV_EVICTED_NORMAL = 1u, /* Critical event stored by evicting oldest NORMAL */
    CN_EV_DROPPED        = 2u  /* Incoming event could not be stored */
} CnEventPushResult;

typedef enum {
    CN_EV_NONE             = 0u,
    /* Critical lifecycle / scene / outcome / persistence events */
    CN_EV_SCENE_CHANGED    = 1u,  /* a=prev_scene, b=new_scene */
    CN_EV_FLOOR_ENTERED    = 2u,  /* a=floor, b=room_count, c=is_dark, d=theme_id */
    CN_EV_FLOOR_GEN_FAILED = 3u,  /* a=attempted_floor */
    CN_EV_QUEST_COMPLETED  = 4u,  /* a=quest_type, b=progress, c=target (Exit Door opened) */
    CN_EV_QUEST_CLEARED    = 5u,  /* a=quest_type, b=quest_level, c=unlocked_level */
    CN_EV_PLAYER_DIED      = 6u,  /* a=cause WorldEvent */
    CN_EV_SAVE_LOADED      = 7u,  /* a=1 loaded existing / 0 blank-init, b=CnSaveOpKind */
    CN_EV_SAVE_WRITTEN     = 8u,  /* a=CnSaveOpKind */
    CN_EV_SAVE_FAILED      = 9u,  /* a=CnSaveOpKind, b=CnStatus */
    /* Normal gameplay / UI events (STAIRS_DESCENDED -> FLOOR_ENTERED,
     * EXIT_APPEARED -> QUEST_COMPLETED, TARGET_SELECTED -> TARGET_CHANGED) */
    CN_EV_PLAYER_MOVED     = 10u, /* a=room, b=row, c=col, d=facing */
    CN_EV_ROOM_CHANGED     = 11u, /* a=prev_room, b=new_room, c=row, d=col */
    CN_EV_ACTION_BLOCKED   = 12u, /* a=facing, b=row, c=col */
    CN_EV_SECRET_OPENED    = 13u, /* a=room, b=facing */
    CN_EV_WARPED           = 14u, /* a=prev_room, b=new_room, c=row, d=col */
    CN_EV_HOLE_FELL        = 15u, /* a=new_floor, b=hp_after */
    CN_EV_PLAYER_ATTACKED  = 16u, /* a=player_damage, b=killed(0/1) */
    CN_EV_MONSTER_ATTACKED = 17u, /* a=net_damage (0xFF=poison), b=hp_after */
    CN_EV_PLAYER_POISONED  = 18u, /* a=poison_turns */
    CN_EV_CHEST_OPENED     = 19u, /* a=room, b=row, c=col */
    CN_EV_ITEM_PICKED_UP   = 20u, /* a=item_id, b=inv_count */
    CN_EV_GOLD_PICKED_UP   = 21u, /* a=gold_amount, b=quest_progress */
    CN_EV_ITEM_USED        = 22u, /* a=item_id, b=substate */
    CN_EV_ITEM_DROPPED     = 23u, /* a=item_id, b=inv_count */
    CN_EV_FAIRY_RESCUED    = 24u, /* a=quest_progress, b=quest_target */
    CN_EV_TARGET_CHANGED   = 25u, /* a=target_kind, b=target_slot, c=row, d=col */
    CN_EV_SUBSTATE_CHANGED = 26u, /* a=prev_substate, b=new_substate, c=popup_kind */
    CN_EV_TURN_ADVANCED    = 27u, /* value=turn_count */
    CN_EV_WAITED           = 28u  /* a=room, b=row, c=col */
} CnEventType;

typedef enum {
    CN_SAVE_OP_LOAD_OR_INIT = 1u,
    CN_SAVE_OP_FULL         = 2u,
    CN_SAVE_OP_ERASE_ALL    = 3u,
    CN_SAVE_OP_PROFILE      = 4u,
    CN_SAVE_OP_RELOAD_QUEST = 5u,
    CN_SAVE_OP_LAST_QUEST   = 6u,
    CN_SAVE_OP_ATTEMPT      = 7u,
    CN_SAVE_OP_CLEAR_UNLOCK = 8u
} CnSaveOpKind;

typedef struct {
    uint8_t  type;     /* CnEventType */
    uint8_t  priority; /* CnEventPriority */
    uint8_t  category; /* CnEventCategory bit */
    uint8_t  a;
    uint8_t  b;
    uint8_t  c;
    uint8_t  d;
    uint8_t  _reserved;
    uint16_t value;
} CnEvent;

typedef struct {
    CnEvent *items;                  /* Caller-owned array of `capacity` entries */
    uint8_t  capacity;               /* Max entries in `items` */
    uint8_t  count;                  /* Current stored entries (0..capacity) */
    uint8_t  dropped_categories;     /* Bitmask of CnEventCategory dropped */
    uint8_t  overflowed;             /* 1 if any event could not fit directly */
    uint16_t dropped_count;          /* Saturating count of evicted/rejected events */
    uint16_t dropped_critical_count; /* Saturating count of lost CRITICAL events */
} CnEventBuffer;

/* Optional streaming event callback. Return false to signal delivery failure.
 * On GBDK-2020, `emit` must live in ROM Bank 0 or Bank 13.
 */
typedef bool (*CnEventSinkFn)(const CnEvent *ev, void *ctx);

typedef struct {
    CnEventSinkFn emit;
    void         *ctx;
} CnEventSink;

void              cn_event_buffer_init(CnEventBuffer *buf, CnEvent *storage, uint8_t capacity);
void              cn_event_buffer_clear(CnEventBuffer *buf);
CnEventPushResult cn_event_buffer_push(CnEventBuffer *buf, const CnEvent *ev);

/* -------------------------------------------------------------------------
 * Explicit 512-Byte Persistence Adapter (`CnSaveStore`)
 * ------------------------------------------------------------------------- */

typedef struct {
    uint8_t *(*map_rw)(void *ctx);
    bool     (*unmap_rw)(bool dirty, void *ctx);
    void    *ctx;
} CnSaveStore;

/* Built-in RAM-backed save store helper for native tests, tools, and frontends.
 * Uses fixed-width uint8_t flags for deterministic FFI/WASM layout.
 */
typedef struct {
    uint8_t *buf_512;
    uint8_t  fail_map;   /* 1 to inject map/read I/O failure */
    uint8_t  fail_unmap; /* 1 to inject unmap/flush I/O failure */
    uint16_t map_count;
    uint16_t flush_count;
} CnMemSaveBacking;

void cn_save_store_memory_init(
    CnMemSaveBacking *backing,
    uint8_t           buf_512[SRAM_SAVE_SIZE],
    CnSaveStore      *out_store
);

/* -------------------------------------------------------------------------
 * Bank-Safe Engine Backend Dispatch (Bank 0 Trampolines on GB, Direct on Native)
 * ------------------------------------------------------------------------- */

typedef struct {
    void        (*model_init)(GameModel *m);
    bool        (*menu_step)(GameModel *m, uint8_t pressed);
    bool        (*turn_enter_floor)(GameModel *m, const DungeonRomSource *rom);
    WorldEvent  (*turn_step)(GameModel *m, uint8_t pressed, const DungeonRomSource *rom);
    bool        (*sram_is_valid)(const uint8_t buf[SRAM_SAVE_SIZE]);
    void        (*sram_init_blank)(uint8_t buf[SRAM_SAVE_SIZE]);
    void        (*sram_serialize)(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]);
    void        (*sram_write_profile)(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]);
    void        (*sram_write_last_quest)(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]);
    void        (*sram_write_quest_unlock)(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]);
    bool        (*sram_deserialize)(GameModel *m, const uint8_t buf[SRAM_SAVE_SIZE]);
    bool        (*sram_load_quest_progress)(GameModel *m, const uint8_t buf[SRAM_SAVE_SIZE]);
    uint8_t     (*sram_read_attempts)(const uint8_t buf[SRAM_SAVE_SIZE], uint8_t q, uint8_t lvl);
    void        (*sram_inc_attempts)(uint8_t buf[SRAM_SAVE_SIZE], uint8_t q, uint8_t lvl);
    uint8_t     (*sram_read_clears)(const uint8_t buf[SRAM_SAVE_SIZE], uint8_t q, uint8_t lvl);
    void        (*sram_inc_clears)(uint8_t buf[SRAM_SAVE_SIZE], uint8_t q, uint8_t lvl);
} CnBackendOps;

/* -------------------------------------------------------------------------
 * Game Instance & Lifecycle
 * ------------------------------------------------------------------------- */

typedef struct {
    GameModel          *model;   /* Owned externally (g_game on GB, or CnNativeInstance) */
    const CnGameData   *data;    /* Immutable gameplay table interface */
    const CnBackendOps *backend; /* Bank-safe dispatch table */
    CnSaveStore         save;    /* Optional persistence store (map_rw == NULL -> disabled) */
    CnEventSink         sink;    /* Optional streaming event sink */
    uint8_t             initialized;
    uint8_t             in_step; /* Reentrancy guard during active step/emit */
    uint8_t             last_save_error;
    uint8_t             _pad;
    uint16_t            sink_dropped_count;
    uint16_t            sink_dropped_critical_count;
} CnGame;

/* Self-contained instance storage for native / TI-84 / browser consumers. */
typedef struct {
    CnGame    game;
    GameModel model_storage;
} CnNativeInstance;

/* Fixed-width ABI-stable step result (all fields uint8_t, zero enum/bool ABI drift). */
typedef struct {
    uint8_t status;               /* CnStatus */
    uint8_t prev_scene;           /* SceneId before step */
    uint8_t scene;                /* SceneId after step */
    uint8_t world_event;          /* WorldEvent */
    uint8_t scene_changed;        /* 0/1 */
    uint8_t turn_advanced;        /* 0/1 */
    uint8_t save_error;           /* 0/1 */
    uint8_t events_dropped;       /* 0/1: any NORMAL or CRITICAL event evicted/dropped */
    uint8_t critical_events_lost; /* 0/1: a CRITICAL event could not be stored */
    uint8_t sink_error;           /* 0/1: streaming CnEventSink returned false */
} CnStepResult;

/* Compile-time ABI size checks for core FFI structs. */
typedef char cn_assert_event_size[(sizeof(CnEvent) == 10u) ? 1 : -1];
typedef char cn_assert_step_result_size[(sizeof(CnStepResult) == 10u) ? 1 : -1];

CnStatus cn_game_init(
    CnGame             *g,
    GameModel          *model_storage,
    const CnGameData   *data,
    const CnBackendOps *backend,
    const CnSaveStore  *save,
    uint16_t            initial_rng_seed,
    CnEventBuffer      *events
);

CnStatus cn_game_reset(
    CnGame        *g,
    uint16_t       rng_seed,
    bool           reload_save,
    CnEventBuffer *events
);

CnStatus cn_game_shutdown(CnGame *g);
void     cn_game_set_event_sink(CnGame *g, const CnEventSink *sink);
CnStatus cn_game_seed_rng(CnGame *g, uint16_t seed);
void     cn_game_clear_view_dirty(CnGame *g, uint8_t dirty_mask);

/* Advance one frame/tick; writes full outcome into `*out_res` (if non-NULL) and
 * returns `out_res->status`.
 */
CnStatus cn_game_step(
    CnGame        *g,
    uint8_t        pressed_input,
    CnEventBuffer *events,
    CnStepResult  *out_res
);

CnStatus cn_game_enter_dungeon_floor(
    CnGame        *g,
    uint8_t        quest_type,
    uint8_t        quest_level,
    uint8_t        floor,
    uint16_t       seed,
    CnEventBuffer *events
);

/* -------------------------------------------------------------------------
 * Explicit Save / Load Operations (512-Byte Konami Format)
 * ------------------------------------------------------------------------- */

CnStatus cn_game_save_to_buffer(const CnGame *g, uint8_t buf[SRAM_SAVE_SIZE]);
CnStatus cn_game_load_from_buffer(CnGame *g, const uint8_t buf[SRAM_SAVE_SIZE]);
CnStatus cn_game_erase_save_buffer(const CnGame *g, uint8_t buf[SRAM_SAVE_SIZE]);
CnStatus cn_game_read_save_counters(
    const CnGame  *g,
    const uint8_t  buf[SRAM_SAVE_SIZE],
    uint8_t        quest_type,
    uint8_t        quest_level,
    uint8_t       *out_attempts,
    uint8_t       *out_clears
);

CnStatus cn_game_store_load_or_init(CnGame *g, CnEventBuffer *events);
CnStatus cn_game_store_save_full(CnGame *g, CnEventBuffer *events);

/* -------------------------------------------------------------------------
 * Read-Only Frontend Views (Self-Contained Value Snapshots — No Borrowed Ptrs)
 * ------------------------------------------------------------------------- */

typedef struct {
    uint8_t  scene;
    uint8_t  current_floor;
    uint16_t rng_state;
    uint8_t  run_outcome;
    uint8_t  substate;
    uint8_t  popup_kind;
    uint8_t  view_dirty;
    uint8_t  sram_valid;
    uint16_t turn_count;
    uint8_t  last_world_event;
} CnSessionView;

typedef struct {
    uint8_t avatar;
    uint8_t name[MODEL_NAME_LEN];
    uint8_t name_len;
    uint8_t hp;
    uint8_t max_hp;
    uint8_t attack;
    uint8_t defense;
    uint8_t lucky;
    uint8_t eff_attack;
    uint8_t eff_defense;
    uint8_t sword_bonus;
    uint8_t shield_bonus;
    uint8_t temp_atk_bonus;
    uint8_t temp_def_bonus;
    uint8_t active_buff;
    uint8_t buff_turns;
    uint8_t poison_turns;
    uint8_t room_entry_mercy;
    uint8_t active_room;
    uint8_t row;
    uint8_t col;
    uint8_t facing;
    uint8_t warning_flags;
    uint8_t last_damage;
    uint8_t last_combat_actor;
} CnPlayerView;

typedef struct {
    uint8_t quest_type;
    uint8_t quest_level;
    uint8_t quest_target;
    uint8_t quest_progress;
    uint8_t quest_complete;
    uint8_t max_floor;
    uint8_t unlocked_level[MODEL_QUEST_COUNT];
    uint8_t selected_level[MODEL_QUEST_COUNT];
} CnQuestView;

typedef struct {
    uint8_t slots[MODEL_INVENTORY_SIZE];
    uint8_t count;
    uint8_t menu_action;
    uint8_t menu_cursor;
    uint8_t pending_pickup_id;
    uint8_t pending_item_id;
    uint8_t last_orb_scan_result;
} CnInventoryView;

typedef struct {
    uint8_t guild_cursor;
    uint8_t map_row;
    uint8_t map_col;
    uint8_t confirm_cursor;
    uint8_t config_option;
    uint8_t config_confirm;
    uint8_t name_grid_row;
    uint8_t name_grid_col;
    uint8_t loadout_revealed;
    uint8_t loadout_timer;
    uint8_t frame_ticks;
    uint8_t bgm_muted;
    uint8_t target_kind;
    uint8_t target_slot;
    uint8_t auto_target_pending;
    uint8_t cursor_row;
    uint8_t cursor_col;
} CnUiView;

typedef struct {
    uint8_t active_room;
    uint8_t room_count;
    uint8_t theme_id;
    uint8_t max_floor;
    uint8_t spawn_tier;
    uint8_t layout_tier;
    uint8_t floor_transform;
    uint8_t is_dark_floor;
    uint8_t start_room;
    uint8_t stairs_room;
    uint8_t exit_room;
    uint8_t key_room;
    uint8_t fairy_room;
    uint8_t warp_a_room;
    uint8_t  warp_b_room;
    uint8_t  overlay_count;
    uint16_t visited_rooms;
    uint8_t  floor_grid[DUNGEON_GRID_CELLS];
} CnDungeonView;

typedef struct {
    uint8_t  room_id;
    uint8_t  template_id;
    uint8_t  flip_flags;
    uint8_t  open_exits;
    uint8_t  secret_exits;
    uint8_t  grid_row;
    uint8_t  grid_col;
    uint8_t  tiles[DUNGEON_ROOM_ROWS][DUNGEON_ROOM_COLS];
    uint8_t  overlay_items[DUNGEON_ROOM_ROWS][DUNGEON_ROOM_COLS];
    uint16_t dark_rows[DUNGEON_ROOM_ROWS];
} CnRoomView;

typedef struct {
    uint8_t slot;
    uint8_t class_id;
    uint8_t room_id;
    uint8_t row;
    uint8_t col;
    uint8_t width;
    uint8_t height;
    uint8_t hp;
    uint8_t attack;
    uint8_t defense;
    uint8_t combat_table;
    uint8_t anim_state;
    uint8_t anim_mask;
    uint8_t flags;
    uint8_t ai_state;
    uint8_t is_sleeping_mimic;
} CnMonsterView;

CnStatus cn_view_session(const CnGame *g, CnSessionView *out);
CnStatus cn_view_player(const CnGame *g, CnPlayerView *out);
CnStatus cn_view_quest(const CnGame *g, CnQuestView *out);
CnStatus cn_view_inventory(const CnGame *g, CnInventoryView *out);
CnStatus cn_view_ui(const CnGame *g, CnUiView *out);
CnStatus cn_view_dungeon(const CnGame *g, CnDungeonView *out);
CnStatus cn_view_room(const CnGame *g, uint8_t room_id, CnRoomView *out);
bool     cn_room_view_is_dark(const CnRoomView *rv, uint8_t row, uint8_t col);

uint8_t cn_view_monsters(
    const CnGame  *g,
    uint8_t        room_filter,
    CnMonsterView *out_buf,
    uint8_t        max_count
);

/* -------------------------------------------------------------------------
 * Native / Non-GBDK Convenience Binding (`c_src/cn_native_backend.c`)
 * ------------------------------------------------------------------------- */

const CnBackendOps *cn_native_backend(void);

CnStatus cn_native_init(
    CnNativeInstance  *inst,
    const CnGameData  *data,
    const CnSaveStore *save,
    uint16_t           initial_rng_seed,
    CnEventBuffer     *events
);

#ifdef __cplusplus
}
#endif

#endif /* CAVE_NOIRE_CN_CORE_H */
