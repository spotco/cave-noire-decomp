/*
 * Cave Noire Enhanced — Standalone WebAssembly (wasm32) Bridge (webgame/wasm_entry.c)
 *
 * Compiles the exact portable C99 Cave Noire core + `cn_ai.c` + Konami Bank 7
 * sound engine (`sound_wasm.c`) with `-DCAVE_NOIRE_ENHANCED=1` into a single
 * zero-dependency standalone `.wasm` module.
 */

#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>

#include "game_model.h"
#include "cn_data.h"
#include "cn_core.h"
#include "cn_ai.h"

#define WASM_EXPORT(name) __attribute__((export_name(name)))

/* Bank 7 sound engine hooks (webgame/sound_wasm.c) */
extern void     wasm_snd_init(void);
extern void     wasm_snd_play(uint8_t sound_id);
extern void     wasm_snd_fade_out(uint8_t rate);
extern void     wasm_snd_tick_64hz(void);
extern uint8_t *wasm_snd_bank7_ptr(void);
extern uint8_t *wasm_snd_apu_ptr(void);

/* -------------------------------------------------------------------------
 * Minimal Freestanding C Runtime (memset / memcpy / memmove / memcmp)
 * ------------------------------------------------------------------------- */

void *memset(void *dst, int c, size_t n) {
    uint8_t *p = (uint8_t *)dst;
    uint8_t v = (uint8_t)c;
    while (n--) *p++ = v;
    return dst;
}

void *memcpy(void *dst, const void *src, size_t n) {
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    while (n--) *d++ = *s++;
    return dst;
}

void *memmove(void *dst, const void *src, size_t n) {
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    if (d < s) {
        while (n--) *d++ = *s++;
    } else if (d > s) {
        d += n;
        s += n;
        while (n--) *--d = *--s;
    }
    return dst;
}

int memcmp(const void *a, const void *b, size_t n) {
    const uint8_t *pa = (const uint8_t *)a;
    const uint8_t *pb = (const uint8_t *)b;
    while (n--) {
        if (*pa != *pb) return (int)*pa - (int)*pb;
        pa++;
        pb++;
    }
    return 0;
}

/* -------------------------------------------------------------------------
 * Flat JS-Readable Game Snapshot Struct (fixed layout, verified via size)
 * ------------------------------------------------------------------------- */

typedef struct {
    uint8_t class_id;
    uint8_t row;
    uint8_t col;
    uint8_t width;
    uint8_t height;
    uint8_t hp;
    uint8_t flags;
    uint8_t is_sleeping_mimic;
    uint8_t slot_index;
    uint8_t defense;
    uint8_t anim_state;
    uint8_t anim_mask;
} WasmMonsterSnap; /* 12 bytes */

typedef struct {
    uint8_t  type;
    uint8_t  a;
    uint8_t  b;
    uint8_t  c;
    uint8_t  d;
    uint8_t  _pad;
    uint16_t value;
} WasmEventSnap; /* 8 bytes */

typedef struct {
    /* Session & scene (0..15) */
    uint8_t  scene;
    uint8_t  current_floor;
    uint8_t  max_floor;
    uint8_t  run_outcome;
    uint8_t  substate;
    uint8_t  popup_kind;
    uint8_t  last_world_event;
    uint8_t  sram_valid;
    uint16_t turn_count;
    uint16_t rng_state;
    uint16_t visited_rooms;
    uint8_t  event_count;
    uint8_t  stat_popup_kind;

    /* Player profile & stats (16..46) */
    uint8_t  avatar;
    uint8_t  name[MODEL_NAME_LEN];
    uint8_t  name_len;
    uint8_t  hp;
    uint8_t  max_hp;
    uint8_t  attack;
    uint8_t  defense;
    uint8_t  lucky;
    uint8_t  eff_attack;
    uint8_t  eff_defense;
    uint8_t  sword_bonus;
    uint8_t  shield_bonus;
    uint8_t  active_buff;
    uint8_t  buff_turns;
    uint8_t  poison_turns;
    uint8_t  player_row;
    uint8_t  player_col;
    uint8_t  player_facing;
    uint8_t  warning_flags;
    uint8_t  active_room;
    uint8_t  room_count;
    uint8_t  theme_id;
    uint8_t  is_dark_floor;
    uint8_t  _pad1;

    /* Quest & UI state (47..82) */
    uint8_t  quest_type;
    uint8_t  quest_level;
    uint8_t  quest_target;
    uint8_t  quest_progress;
    uint8_t  quest_complete;
    uint8_t  unlocked_level[MODEL_QUEST_COUNT];
    uint8_t  selected_level[MODEL_QUEST_COUNT];
    uint8_t  guild_cursor;
    uint8_t  map_row;
    uint8_t  map_col;
    uint8_t  confirm_cursor;
    uint8_t  config_option;
    uint8_t  config_confirm;
    uint8_t  name_grid_row;
    uint8_t  name_grid_col;
    uint8_t  loadout_revealed;
    uint8_t  bgm_muted;
    uint8_t  auto_enabled;
    uint8_t  target_kind;
    uint8_t  target_slot;
    uint8_t  cursor_row;
    uint8_t  cursor_col;
    uint8_t  item_menu_action;
    uint8_t  item_menu_cursor;
    uint8_t  pending_pickup_id;
    uint8_t  pending_item_id;
    uint8_t  last_damage;
    uint8_t  last_orb_scan_result;
    uint8_t  mon_count;
    uint8_t  last_combat_actor;

    /* Inventory (83..90) */
    uint8_t  inventory[MODEL_INVENTORY_SIZE];

    /* Active room 8x10 arrays (91..330) */
    uint8_t  tiles[DUNGEON_ROOM_ROWS * DUNGEON_ROOM_COLS];
    uint8_t  overlay_items[DUNGEON_ROOM_ROWS * DUNGEON_ROOM_COLS];
    uint8_t  dark_mask[DUNGEON_ROOM_ROWS * DUNGEON_ROOM_COLS];

    /* Floor map (331..403) + 1 pad -> 404 */
    uint8_t  floor_grid[DUNGEON_GRID_CELLS];
    uint8_t  room_open_exits[DUNGEON_MAX_ROOMS];
    uint8_t  _pad3;

    /* Active room monsters (405..548, 12 * 12 = 144 bytes) + 1 pad -> 550 */
    WasmMonsterSnap mons[12];
    uint8_t  _pad4;

    /* Last step full semantic events (550..677, 16 * 8 = 128 bytes) */
    WasmEventSnap events[16];
} WasmSnapshot;

/* -------------------------------------------------------------------------
 * Static Linear Memory Storage
 * ------------------------------------------------------------------------- */

static uint8_t          g_bank2[CN_ROM_BANK_SIZE];
static uint8_t          g_bank3[CN_ROM_BANK_SIZE];
static uint8_t          g_sram[SRAM_SAVE_SIZE];
static CnGameData       g_data;
static CnMemSaveBacking g_save_bk;
static CnSaveStore      g_save;
static CnNativeInstance g_inst;
static CnAiState        g_ai;
static uint8_t          g_ai_quest_picked;
static uint8_t          g_ai_pick_salt;
static CnEvent          g_ev_storage[16];
static CnEventBuffer    g_ev_buf;
static WasmSnapshot     g_snap;
static uint8_t          g_defeated_mons[64];
static uint8_t          g_defeated_count;

static void sync_snapshot_internal(void) {
    CnSessionView   sv;
    CnPlayerView    pv;
    CnQuestView     qv;
    CnInventoryView iv;
    CnUiView        uv;
    CnDungeonView   dv;
    CnRoomView      rv;
    CnMonsterView   mviews[12];
    uint8_t         i, r, c, mcnt;

    memset(&g_snap, 0, sizeof(g_snap));
    if (cn_view_session(&g_inst.game, &sv) != CN_OK) return;
    (void)cn_view_player(&g_inst.game, &pv);
    (void)cn_view_quest(&g_inst.game, &qv);
    (void)cn_view_inventory(&g_inst.game, &iv);
    (void)cn_view_ui(&g_inst.game, &uv);
    (void)cn_view_dungeon(&g_inst.game, &dv);

    g_snap.scene            = sv.scene;
    g_snap.current_floor    = sv.current_floor;
    g_snap.max_floor        = qv.max_floor;
    g_snap.run_outcome      = sv.run_outcome;
    g_snap.substate         = sv.substate;
    g_snap.popup_kind       = sv.popup_kind;
    g_snap.last_world_event = sv.last_world_event;
    g_snap.sram_valid       = sv.sram_valid;
    g_snap.turn_count       = sv.turn_count;
    g_snap.rng_state        = sv.rng_state;
    g_snap.visited_rooms    = dv.visited_rooms;
    g_snap.stat_popup_kind  = g_inst.model_storage.combat.stat_popup_kind;

    g_snap.avatar           = pv.avatar;
    memcpy(g_snap.name, pv.name, MODEL_NAME_LEN);
    g_snap.name_len         = pv.name_len;
    g_snap.hp               = pv.hp;
    g_snap.max_hp           = pv.max_hp;
    g_snap.attack           = pv.attack;
    g_snap.defense          = pv.defense;
    g_snap.lucky            = pv.lucky;
    g_snap.eff_attack       = pv.eff_attack;
    g_snap.eff_defense      = pv.eff_defense;
    g_snap.sword_bonus      = pv.sword_bonus;
    g_snap.shield_bonus     = pv.shield_bonus;
    g_snap.active_buff      = pv.active_buff;
    g_snap.buff_turns       = pv.buff_turns;
    g_snap.poison_turns     = pv.poison_turns;
    g_snap.player_row       = pv.row;
    g_snap.player_col       = pv.col;
    g_snap.player_facing    = pv.facing;
    g_snap.warning_flags    = pv.warning_flags;
    g_snap.active_room      = dv.active_room;
    g_snap.room_count       = dv.room_count;
    g_snap.theme_id         = dv.theme_id;
    g_snap.is_dark_floor    = dv.is_dark_floor;

    g_snap.quest_type       = qv.quest_type;
    g_snap.quest_level      = qv.quest_level;
    g_snap.quest_target     = qv.quest_target;
    g_snap.quest_progress   = qv.quest_progress;
    g_snap.quest_complete   = qv.quest_complete;
    for (i = 0u; i < MODEL_QUEST_COUNT; i++) {
        g_snap.unlocked_level[i] = qv.unlocked_level[i];
        g_snap.selected_level[i] = qv.selected_level[i];
    }

    g_snap.guild_cursor         = uv.guild_cursor;
    g_snap.map_row              = uv.map_row;
    g_snap.map_col              = uv.map_col;
    g_snap.confirm_cursor       = uv.confirm_cursor;
    g_snap.config_option        = uv.config_option;
    g_snap.config_confirm       = uv.config_confirm;
    g_snap.name_grid_row        = uv.name_grid_row;
    g_snap.name_grid_col        = uv.name_grid_col;
    g_snap.loadout_revealed     = uv.loadout_revealed;
    g_snap.bgm_muted            = uv.bgm_muted;
#ifdef CAVE_NOIRE_ENHANCED
    g_snap.auto_enabled         = g_inst.model_storage.ui.auto_enabled;
#else
    g_snap.auto_enabled         = 0u;
#endif
    g_snap.target_kind          = uv.target_kind;
    g_snap.target_slot          = uv.target_slot;
    g_snap.cursor_row           = uv.cursor_row;
    g_snap.cursor_col           = uv.cursor_col;
    g_snap.item_menu_action     = iv.menu_action;
    g_snap.item_menu_cursor     = iv.menu_cursor;
    g_snap.pending_pickup_id    = iv.pending_pickup_id;
    g_snap.pending_item_id      = iv.pending_item_id;
    g_snap.last_damage          = pv.last_damage;
    g_snap.last_orb_scan_result = iv.last_orb_scan_result;
    g_snap.last_combat_actor    = pv.last_combat_actor;

    memcpy(g_snap.inventory, iv.slots, MODEL_INVENTORY_SIZE);
    memcpy(g_snap.floor_grid, dv.floor_grid, DUNGEON_GRID_CELLS);

    for (i = 0u; i < dv.room_count && i < DUNGEON_MAX_ROOMS; i++) {
        if (cn_view_room(&g_inst.game, (uint8_t)(i + 1u), &rv) == CN_OK) {
            g_snap.room_open_exits[i] = rv.open_exits;
        }
    }

    if (sv.scene == SCENE_DUNGEON && dv.active_room >= 1u && dv.active_room <= dv.room_count) {
        if (cn_view_room(&g_inst.game, dv.active_room, &rv) == CN_OK) {
            for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
                for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                    uint8_t idx = (uint8_t)(r * DUNGEON_ROOM_COLS + c);
                    g_snap.tiles[idx]         = rv.tiles[r][c];
                    g_snap.overlay_items[idx] = rv.overlay_items[r][c];
                    g_snap.dark_mask[idx]     = ((rv.dark_rows[r] & (uint16_t)(1u << c)) != 0u) ? 1u : 0u;
                }
            }
        }
        mcnt = cn_view_monsters(&g_inst.game, dv.active_room, mviews, 12u);
        if (mcnt > 12u) mcnt = 12u;
        g_snap.mon_count = mcnt;
        for (i = 0u; i < mcnt; i++) {
            const MonsterSlot *ms = &g_inst.model_storage.combat.monsters[mviews[i].slot];
            g_snap.mons[i].class_id          = mviews[i].class_id;
            g_snap.mons[i].row               = mviews[i].row;
            g_snap.mons[i].col               = mviews[i].col;
            g_snap.mons[i].width             = mviews[i].width;
            g_snap.mons[i].height            = mviews[i].height;
            g_snap.mons[i].hp                = mviews[i].hp;
            g_snap.mons[i].flags             = mviews[i].flags;
            g_snap.mons[i].is_sleeping_mimic = mviews[i].is_sleeping_mimic;
            g_snap.mons[i].slot_index        = mviews[i].slot;
            g_snap.mons[i].defense           = mviews[i].defense;
            g_snap.mons[i].anim_state        = ms->anim_state;
            g_snap.mons[i].anim_mask         = ms->anim_mask;
        }
    }

    g_snap.event_count = (g_ev_buf.count > 16u) ? 16u : g_ev_buf.count;
    for (i = 0u; i < g_snap.event_count; i++) {
        g_snap.events[i].type  = g_ev_buf.items[i].type;
        g_snap.events[i].a     = g_ev_buf.items[i].a;
        g_snap.events[i].b     = g_ev_buf.items[i].b;
        g_snap.events[i].c     = g_ev_buf.items[i].c;
        g_snap.events[i].d     = g_ev_buf.items[i].d;
        g_snap.events[i]._pad  = 0u;
        g_snap.events[i].value = g_ev_buf.items[i].value;
    }
}

/* -------------------------------------------------------------------------
 * Exported WASM API
 * ------------------------------------------------------------------------- */

WASM_EXPORT("wasm_get_bank2_ptr")
uint8_t *wasm_get_bank2_ptr(void) { return g_bank2; }

WASM_EXPORT("wasm_get_bank3_ptr")
uint8_t *wasm_get_bank3_ptr(void) { return g_bank3; }

WASM_EXPORT("wasm_get_bank7_ptr")
uint8_t *wasm_get_bank7_ptr(void) { return wasm_snd_bank7_ptr(); }

WASM_EXPORT("wasm_get_apu_ptr")
uint8_t *wasm_get_apu_ptr(void) { return wasm_snd_apu_ptr(); }

WASM_EXPORT("wasm_get_sram_ptr")
uint8_t *wasm_get_sram_ptr(void) { return g_sram; }

WASM_EXPORT("wasm_get_snapshot_ptr")
WasmSnapshot *wasm_get_snapshot_ptr(void) { return &g_snap; }

WASM_EXPORT("wasm_get_snapshot_size")
uint32_t wasm_get_snapshot_size(void) { return (uint32_t)sizeof(WasmSnapshot); }

WASM_EXPORT("wasm_get_events_offset")
uint32_t wasm_get_events_offset(void) { return (uint32_t)offsetof(WasmSnapshot, events); }

WASM_EXPORT("wasm_get_mons_offset")
uint32_t wasm_get_mons_offset(void) { return (uint32_t)offsetof(WasmSnapshot, mons); }

WASM_EXPORT("wasm_get_defeated_mons_ptr")
uint8_t *wasm_get_defeated_mons_ptr(void) { return g_defeated_mons; }

WASM_EXPORT("wasm_get_defeated_count")
uint32_t wasm_get_defeated_count(void) { return (uint32_t)g_defeated_count; }

WASM_EXPORT("wasm_sound_play")
void wasm_sound_play(uint32_t sound_id) { wasm_snd_play((uint8_t)(sound_id & 0xFFu)); }

WASM_EXPORT("wasm_sound_fade_out")
void wasm_sound_fade_out(uint32_t rate) { wasm_snd_fade_out((uint8_t)(rate & 0xFFu)); }

WASM_EXPORT("wasm_sound_tick_64hz")
void wasm_sound_tick_64hz(void) { wasm_snd_tick_64hz(); }

WASM_EXPORT("wasm_init")
uint32_t wasm_init(uint32_t seed) {
    CnStatus st;
    wasm_snd_init();
    cn_event_buffer_init(&g_ev_buf, g_ev_storage, 16u);
    st = cn_data_init_banks(&g_data, g_bank2, CN_ROM_BANK_SIZE, g_bank3, CN_ROM_BANK_SIZE);
    if (st != CN_OK) return (uint32_t)st;
    cn_save_store_memory_init(&g_save_bk, g_sram, &g_save);
    st = cn_native_init(&g_inst, &g_data, &g_save, (uint16_t)(seed & 0xFFFFu), &g_ev_buf);
    if (st != CN_OK) return (uint32_t)st;
    g_ai_quest_picked = 0u;
    g_ai_pick_salt    = (uint8_t)(seed & 0xFFu);
    g_defeated_count  = 0u;
    cn_ai_init(&g_ai, QUEST_MONSTER, 1u);
    sync_snapshot_internal();
    return (uint32_t)CN_OK;
}

WASM_EXPORT("wasm_step")
uint32_t wasm_step(uint32_t input_bits) {
    CnStepResult res;
    CnStatus st;
    uint8_t pre_scene = g_inst.model_storage.scene;
    uint8_t pre_floor = g_inst.model_storage.current_floor;
    uint8_t pre_room  = g_inst.model_storage.dungeon.active_room;
    uint8_t pre_cid[12];
    uint8_t pre_slot[12];
    uint8_t pre_mcnt = 0u;

    if (pre_scene == SCENE_DUNGEON && pre_room >= 1u && pre_room <= DUNGEON_MAX_ROOMS) {
        CnMonsterView mv[12];
        uint8_t i;
        pre_mcnt = cn_view_monsters(&g_inst.game, pre_room, mv, 12u);
        if (pre_mcnt > 12u) pre_mcnt = 12u;
        for (i = 0u; i < pre_mcnt; i++) {
            pre_slot[i] = mv[i].slot;
            pre_cid[i]  = mv[i].class_id;
        }
    }

    cn_event_buffer_clear(&g_ev_buf);
    st = cn_game_step(&g_inst.game, (uint8_t)(input_bits & 0xFFu), &g_ev_buf, &res);

    if (pre_scene != SCENE_DUNGEON && res.scene == SCENE_DUNGEON) {
        g_defeated_count = 0u;
    } else if (pre_scene == SCENE_DUNGEON && res.scene == SCENE_DUNGEON &&
               g_inst.model_storage.current_floor == pre_floor &&
               g_inst.model_storage.dungeon.active_room == pre_room &&
               pre_mcnt > 0u) {
        /* Record any monster defeated in the active room (for authentic Q1 Trophy Parade) */
        uint8_t had_kill = 0u;
        uint8_t i, j;
        for (i = 0u; i < g_ev_buf.count; i++) {
            if (g_ev_buf.items[i].type == CN_EV_PLAYER_ATTACKED && g_ev_buf.items[i].b != 0u) {
                had_kill = 1u;
                break;
            }
        }
        if (had_kill != 0u) {
            CnMonsterView post_mv[12];
            uint8_t post_mcnt = cn_view_monsters(&g_inst.game, pre_room, post_mv, 12u);
            if (post_mcnt > 12u) post_mcnt = 12u;
            for (i = 0u; i < pre_mcnt; i++) {
                uint8_t alive = 0u;
                for (j = 0u; j < post_mcnt; j++) {
                    if (post_mv[j].slot == pre_slot[i]) {
                        alive = 1u;
                        break;
                    }
                }
                if (alive == 0u && g_defeated_count < 64u) {
                    g_defeated_mons[g_defeated_count++] = pre_cid[i];
                }
            }
        }
    }

    if (res.scene_changed != 0u && (res.scene == SCENE_GUILD || res.scene == SCENE_TITLE)) {
        g_ai_quest_picked = 0u;
    }
    sync_snapshot_internal();
    return (uint32_t)st | ((uint32_t)res.scene_changed << 8) | ((uint32_t)res.turn_advanced << 16);
}

WASM_EXPORT("wasm_reset_ai_pick")
void wasm_reset_ai_pick(void) { g_ai_quest_picked = 0u; }

WASM_EXPORT("wasm_ai_choose_and_step")
uint32_t wasm_ai_choose_and_step(uint32_t entropy) {
    const GameModel *m = &g_inst.model_storage;
    uint8_t act;

    if (m->scene == SCENE_GUILD && g_ai_quest_picked == 0u) {
        uint8_t mix = (uint8_t)(
            (uint8_t)m->rng_state ^
            (uint8_t)(m->rng_state >> 8) ^
            (uint8_t)entropy ^
            g_ai_pick_salt
        );
        uint8_t q = (uint8_t)((mix & 3u) + 1u);
        uint8_t max_lvl = m->quest.unlocked_level[q - 1u];
        g_ai_pick_salt = (uint8_t)(g_ai_pick_salt + 37u);
        if (max_lvl < 1u) max_lvl = 1u;
        if (max_lvl > MODEL_MAX_LEVEL) max_lvl = MODEL_MAX_LEVEL;
        cn_ai_init(&g_ai, q, max_lvl);
        g_ai_quest_picked = 1u;
    } else if (m->scene == SCENE_DUNGEON && g_ai_quest_picked == 0u) {
        uint8_t q = (m->quest.quest_type >= QUEST_MONSTER && m->quest.quest_type <= QUEST_FAIRY)
            ? m->quest.quest_type : QUEST_MONSTER;
        uint8_t lvl = (m->quest.quest_level >= 1u && m->quest.quest_level <= MODEL_MAX_LEVEL)
            ? m->quest.quest_level : 1u;
        cn_ai_init(&g_ai, q, lvl);
        g_ai_quest_picked = 1u;
    }

    if (m->scene == SCENE_DUNGEON && m->combat.substate == SUBSTATE_PAUSE_MENU) {
        act = (m->combat.item_menu_action == PAUSE_OPT_RETIRE) ? INPUT_UP : INPUT_B;
    } else if (m->scene == SCENE_DUNGEON &&
               (m->combat.substate == SUBSTATE_PAUSE_STATUS ||
                m->combat.substate == SUBSTATE_PAUSE_MAP)) {
        act = INPUT_B;
    } else {
        act = cn_ai_choose_input(&g_ai, &g_inst.game);
    }

    return ((uint32_t)act << 24) | wasm_step(act);
}

WASM_EXPORT("wasm_read_sram_stats")
uint32_t wasm_read_sram_stats(uint32_t quest_type, uint32_t quest_level) {
    uint8_t att = 0u, clr = 0u;
    if (cn_game_read_save_counters(&g_inst.game, g_sram, (uint8_t)quest_type, (uint8_t)quest_level, &att, &clr) != CN_OK) {
        return 0u;
    }
    return (uint32_t)clr | ((uint32_t)att << 8);
}

WASM_EXPORT("wasm_sync_snapshot")
void wasm_sync_snapshot(void) { sync_snapshot_internal(); }

WASM_EXPORT("wasm_erase_sram")
void wasm_erase_sram(void) {
    (void)cn_game_erase_save_buffer(&g_inst.game, g_sram);
    (void)cn_game_load_from_buffer(&g_inst.game, g_sram);
    g_ai_quest_picked = 0u;
    sync_snapshot_internal();
}
