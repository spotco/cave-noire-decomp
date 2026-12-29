/*
 * Cave Noire — GBDK Hardware View Layer for Dungeons (c_src/dungeon_view.c)
 *
 * Renders the active dungeon room (8x10 cells as 2x2 metatiles), darkness /
 * fog-of-war mask, bottom 2-row HUD bar, player sprite, monster sprites,
 * targeting brackets, and aim cursor using Konami's original Bank 2/5/6 tables.
 *
 * Lives in ROM Bank 0 so it can safely SWITCH_ROM() into Asset Banks 2-6
 * and Portable Code Banks 8-11 (`dungeon_engine`, `combat_monsters`,
 * `items_sram`, `player_world`).
 */

#include <gb/gb.h>
#include <stdint.h>
#include <string.h>
#include "core.h"
#include "gfx_loader.h"
#include "dungeon_common.h"
#include "menu_logic.h"
#include "menu_view.h"
#include "sram_io.h"
#include "dungeon_overlay.h"
#include "dungeon_view.h"
#include "anim_gb.h"
#include "gen/assets_en.h"

/* Per-active-room monster class -> starting VRAM tile index ($D300 in ASM;
 * tiles loaded starting at $B0 = VRAM $8B00 by load_active_room_monster_vram).
 * Shared with Bank 16 `anim_gb.c`.
 */
uint8_t  g_monster_vram_base[28];
uint8_t  g_dungeon_anim_tick;
uint8_t  g_monster_anim_tick;
uint8_t  g_sprite_last_vbl;

/* Active dungeon overlay screen mode (DUNGEON_OV_*) and inventory snapshot
 * so Item Menu slot icons refresh immediately when an item is dropped.
 */
static uint8_t g_dungeon_ov_mode;
static uint8_t g_dungeon_ov_inv[MODEL_INVENTORY_SIZE];

/* Port of Call_000_2082 / Call_000_20cd_UpdateTileAnimations ($D700 / $D800).
 * Shared with Bank 16 `anim_gb.c`.
 */
uint8_t  g_tile_anim_d700[256];
uint8_t  g_tile_anim_d800[64];
uint8_t  g_tile_anim_mode;
uint8_t  g_tile_anim_last_vbl;
uint8_t  g_tile_anim_c259;
uint8_t  g_tile_anim_c25c;
uint8_t  g_tile_anim_c25d;

/* Bank 5 dungeon theme tileset command streams moved to Bank 16 anim_gb.c. */

static uint16_t read_u16_le(const uint8_t *p) {
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static uint8_t gb_rom_read_u8(uint8_t bank, uint16_t gb_addr, void *ctx) {
    uint8_t saved = CURRENT_BANK;
    uint8_t val = 0u;
    (void)ctx;
    if (gb_addr < 0x4000u || gb_addr >= 0x8000u) {
        return 0u;
    }
    if (bank == ASSET_BANK_2) {
        SWITCH_ROM(ASSET_BANK_2);
        val = asset_bank2_data[gb_addr - 0x4000u];
    } else if (bank == ASSET_BANK_3) {
        SWITCH_ROM(ASSET_BANK_3);
        val = asset_bank3_data[gb_addr - 0x4000u];
    } else if (bank == ASSET_BANK_5) {
        SWITCH_ROM(ASSET_BANK_5);
        val = asset_bank5_data[gb_addr - 0x4000u];
    } else if (bank == ASSET_BANK_6) {
        SWITCH_ROM(ASSET_BANK_6);
        val = asset_bank6_data[gb_addr - 0x4000u];
    }
    SWITCH_ROM(saved);
    return val;
}

static const DungeonRomSource GB_ROM_SOURCE = {
    gb_rom_read_u8,
    0
};

const DungeonRomSource *dungeon_view_gb_rom_source(void) {
    return &GB_ROM_SOURCE;
}

/* -------------------------------------------------------------------------
 * Bank-Switching Trampolines for Portable Code Banks 8, 9, 10, 11
 * ------------------------------------------------------------------------- */

static bool tramp_gen_floor(GameModel *m, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    bool ok;
    SWITCH_ROM(CODE_BANK_DUNGEON);
    ok = dungeon_generate_floor(m, rom);
    SWITCH_ROM(saved);
    return ok;
}

static void tramp_spawn_monsters(GameModel *m, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_COMBAT);
    monsters_spawn_floor(m, rom);
    SWITCH_ROM(saved);
}

static void tramp_on_floor_entered(GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_WORLD);
    world_on_floor_entered(m);
    SWITCH_ROM(saved);
}

static uint8_t tramp_find_monster_at(const GameModel *m, uint8_t rid, uint8_t r, uint8_t c) {
    uint8_t saved = CURRENT_BANK;
    uint8_t slot;
    SWITCH_ROM(CODE_BANK_COMBAT);
    slot = monsters_find_at(m, rid, r, c);
    SWITCH_ROM(saved);
    return slot;
}

void gb_anim_record_combat_event(const CombatAnimEvent *ev, void *ctx) {
    (void)ctx;
    if (ev != NULL && g_anim_ev_cnt < ANIM_MAX_EVENTS) {
        g_anim_ev_buf[g_anim_ev_cnt++] = *ev;
    }
}

/* Shared view-layer WRAM state for Bank 19 P5 Quest Clear & Bank 20 P6 Ending. */
AnimClearState  g_clear_anim;
AnimEndingState g_end_anim;
uint8_t         g_qc_defeated_cnt;
uint8_t         g_qc_defeated_mons[99];

static void record_defeated_mon(uint8_t cid) {
    if (cid != 0u && g_qc_defeated_cnt < 99u) {
        g_qc_defeated_mons[g_qc_defeated_cnt++] = cid;
    }
}

static WorldEvent tramp_player_attack_slot(GameModel *m, uint8_t slot, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    uint8_t cid = (slot < DUNGEON_MAX_MONSTERS) ? m->combat.monsters[slot].class_id : 0u;
    WorldEvent ev;
    SWITCH_ROM(CODE_BANK_COMBAT);
    ev = combat_player_attack_slot_ex(m, slot, rom, gb_anim_record_combat_event, NULL);
    SWITCH_ROM(saved);
    if (cid != 0u && m->combat.monsters[slot].class_id == 0u) {
        record_defeated_mon(cid);
    }
    return ev;
}

static bool tramp_damage_monster_slot(
    GameModel *m, uint8_t slot, uint8_t dmg, bool allow_fx, const DungeonRomSource *rom
) {
    uint8_t saved = CURRENT_BANK;
    uint8_t cid = (slot < DUNGEON_MAX_MONSTERS) ? m->combat.monsters[slot].class_id : 0u;
    bool killed;
    SWITCH_ROM(CODE_BANK_COMBAT);
    killed = combat_damage_monster_slot(m, slot, dmg, allow_fx, rom);
    SWITCH_ROM(saved);
    if (killed) {
        record_defeated_mon(cid);
    }
    if (g_item_anim.in_step != 0u && g_item_anim.spell_ev_cnt < 4u) {
        SpellHitEvent *se = &g_item_anim.spell_ev[g_item_anim.spell_ev_cnt++];
        se->slot   = slot;
        se->damage = dmg;
        se->killed = killed ? 1u : 0u;
    }
    return killed;
}

static bool tramp_check_quest_complete(GameModel *m, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    bool done;
    SWITCH_ROM(CODE_BANK_COMBAT);
    done = combat_check_quest_complete(m, rom);
    SWITCH_ROM(saved);
    return done;
}

static bool tramp_run_monster_turn(GameModel *m, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    bool hit;
    SWITCH_ROM(CODE_BANK_COMBAT);
    hit = monsters_run_turn_ex(m, rom, gb_anim_record_combat_event, NULL);
    SWITCH_ROM(saved);
    return hit;
}

static uint8_t tramp_change_monsters_room(GameModel *m, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    uint8_t cnt;
    SWITCH_ROM(CODE_BANK_COMBAT);
    cnt = monsters_change_in_active_room(m, rom);
    if (g_item_anim.in_step != 0u) {
        SWITCH_ROM(CODE_BANK_ANIM_ITEMS);
        anim_items_snapshot_post_change(m);
    }
    SWITCH_ROM(saved);
    return cnt;
}

static uint8_t tramp_clear_monsters_room(GameModel *m, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    uint8_t cnt;
    SWITCH_ROM(CODE_BANK_COMBAT);
    cnt = monsters_clear_active_room(m, rom);
    SWITCH_ROM(saved);
    return cnt;
}

static void tramp_recalc_equipment(GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ITEMS);
    inv_recalc_equipment(m);
    SWITCH_ROM(saved);
}

static void tramp_compact_inventory(GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ITEMS);
    inv_compact(m);
    SWITCH_ROM(saved);
}

static WorldEvent tramp_open_chest(GameModel *m, uint8_t ov_slot) {
    uint8_t saved = CURRENT_BANK;
    WorldEvent ev;
    SWITCH_ROM(CODE_BANK_ITEMS);
    ev = item_open_chest(m, ov_slot);
    SWITCH_ROM(saved);
    return ev;
}

static WorldEvent tramp_pickup_at_player(GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    WorldEvent ev;
    SWITCH_ROM(CODE_BANK_ITEMS);
    ev = item_pickup_at_player(m);
    SWITCH_ROM(saved);
    return ev;
}

static WorldEvent tramp_begin_pickup(GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    WorldEvent ev;
    SWITCH_ROM(CODE_BANK_ITEMS);
    ev = item_begin_pickup_at_player(m);
    SWITCH_ROM(saved);
    return ev;
}

static bool tramp_confirm_pickup(GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    bool need_stat;
    SWITCH_ROM(CODE_BANK_ITEMS);
    need_stat = item_confirm_pickup(m);
    SWITCH_ROM(saved);
    return need_stat;
}

static WorldEvent tramp_drop_slot(GameModel *m, uint8_t slot) {
    uint8_t saved = CURRENT_BANK;
    WorldEvent ev;
    SWITCH_ROM(CODE_BANK_ITEMS);
    ev = item_drop_slot(m, slot);
    SWITCH_ROM(saved);
    return ev;
}

static void tramp_use_slot(
    GameModel *m, uint8_t slot, const DungeonRomSource *rom, ItemEffectResult *out
) {
    uint8_t saved = CURRENT_BANK;
    uint8_t item_id = (slot < MODEL_INVENTORY_SIZE) ? m->inventory[slot] : ITEM_NONE;
    SWITCH_ROM(CODE_BANK_ITEMS);
    item_use_slot(m, slot, rom, out);
    SWITCH_ROM(saved);
    if (g_item_anim.in_step != 0u &&
        (out->code == ITEM_RES_DONE || out->code == ITEM_RES_CHANGE_ROOM)) {
        g_item_anim.used_menu_item = item_id;
    }
}

static void tramp_step_aim(
    GameModel *m, uint8_t pressed, const DungeonRomSource *rom, ItemEffectResult *out
) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ITEMS);
    item_step_aim_cursor(m, pressed, rom, out);
    SWITCH_ROM(saved);
}

static void tramp_step_adj(GameModel *m, uint8_t pressed, ItemEffectResult *out) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ITEMS);
    item_step_adj_item(m, pressed, out);
    SWITCH_ROM(saved);
}

static void tramp_tick_status(GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ITEMS);
    status_tick_turn(m);
    SWITCH_ROM(saved);
}

static void tramp_state_clear(DungeonState *d) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_DUNGEON);
    dungeon_state_clear(d);
    SWITCH_ROM(saved);
}

static WorldEvent tramp_world_step(GameModel *m, uint8_t pressed, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    WorldEvent ev;
    SWITCH_ROM(CODE_BANK_WORLD);
    ev = world_step_ex(m, pressed, rom, tramp_gen_floor, tramp_state_clear);
    SWITCH_ROM(saved);
    return ev;
}

static WorldEvent tramp_apply_landing_terrain(GameModel *m, bool room_changed, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    WorldEvent ev;
    SWITCH_ROM(CODE_BANK_WORLD);
    ev = world_apply_landing_terrain_ex(m, room_changed, rom, tramp_gen_floor, tramp_state_clear);
    SWITCH_ROM(saved);
    return ev;
}

static WorldEvent tramp_collapse_crumbled(GameModel *m, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    WorldEvent ev;
    SWITCH_ROM(CODE_BANK_WORLD);
    ev = world_collapse_crumbled_ex(m, rom, tramp_gen_floor, tramp_state_clear);
    SWITCH_ROM(saved);
    return ev;
}

static const GameTurnOps GB_TURN_OPS = {
    &GB_ROM_SOURCE,
    tramp_gen_floor,
    tramp_spawn_monsters,
    tramp_on_floor_entered,
    tramp_find_monster_at,
    tramp_player_attack_slot,
    tramp_damage_monster_slot,
    tramp_check_quest_complete,
    tramp_run_monster_turn,
    tramp_change_monsters_room,
    tramp_clear_monsters_room,
    tramp_recalc_equipment,
    tramp_compact_inventory,
    tramp_open_chest,
    tramp_pickup_at_player,
    tramp_begin_pickup,
    tramp_confirm_pickup,
    tramp_drop_slot,
    tramp_use_slot,
    tramp_step_aim,
    tramp_step_adj,
    tramp_tick_status,
    tramp_world_step,
    tramp_apply_landing_terrain,
    tramp_collapse_crumbled
};

bool dungeon_view_generate_floor(GameModel *m) {
    return tramp_gen_floor(m, &GB_ROM_SOURCE);
}

/* -------------------------------------------------------------------------
 * Bank-0 Portable Core Contract Adapter (`CnBackendOps` + Bank 13 Trampolines)
 * ------------------------------------------------------------------------- */

static void tramp_model_init(GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_FLOW);
    game_model_init(m);
    SWITCH_ROM(saved);
}

static bool tramp_menu_step(GameModel *m, uint8_t pressed) {
    uint8_t saved = CURRENT_BANK;
    bool changed;
    SWITCH_ROM(CODE_BANK_FLOW);
    changed = menu_step(m, pressed);
    SWITCH_ROM(saved);
    return changed;
}

static bool tramp_turn_enter_floor(GameModel *m, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    bool ok;
    (void)rom;
    SWITCH_ROM(CODE_BANK_FLOW);
    ok = game_turn_enter_floor(m, &GB_TURN_OPS);
    SWITCH_ROM(saved);
    return ok;
}

static WorldEvent tramp_turn_step(GameModel *m, uint8_t pressed, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    WorldEvent ev;
    (void)rom;
    SWITCH_ROM(CODE_BANK_FLOW);
    ev = game_turn_step(m, pressed, &GB_TURN_OPS);
    SWITCH_ROM(saved);
    return ev;
}

static const CnBackendOps GB_CORE_BACKEND = {
    tramp_model_init,
    tramp_menu_step,
    tramp_turn_enter_floor,
    tramp_turn_step,
    sram_tramp_is_valid,
    sram_tramp_init_blank,
    sram_tramp_serialize,
    sram_tramp_write_profile,
    sram_tramp_write_last_quest,
    sram_tramp_write_quest_unlock,
    sram_tramp_deserialize,
    sram_tramp_load_quest_progress,
    sram_tramp_read_attempts,
    sram_tramp_inc_attempts,
    sram_tramp_read_clears,
    sram_tramp_inc_clears
};

CnStatus gb_core_init(CnGame *g, CnGameData *data, GameModel *model_storage, CnEventBuffer *events) {
    uint8_t saved = CURRENT_BANK;
    CnSaveStore save;
    CnStatus st;

    sram_io_gb_save_store_init(&save);
    SWITCH_ROM(CODE_BANK_DATA);
    st = cn_data_init_rom_source(data, &GB_ROM_SOURCE);
    if (st == CN_OK) {
        SWITCH_ROM(CODE_BANK_CONTRACT);
        st = cn_game_init(g, model_storage, data, &GB_CORE_BACKEND, &save, 0u, events);
    }
    SWITCH_ROM(saved);
    return st;
}

CnStatus gb_core_step(CnGame *g, uint8_t pressed_input, CnEventBuffer *events, CnStepResult *out_res) {
    uint8_t saved = CURRENT_BANK;
    CnStatus st;
    SWITCH_ROM(CODE_BANK_CONTRACT);
    st = cn_game_step(g, pressed_input, events, out_res);
    SWITCH_ROM(saved);
    return st;
}

void gb_core_event_buffer_init(CnEventBuffer *buf, CnEvent *storage, uint8_t capacity) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_CONTRACT);
    cn_event_buffer_init(buf, storage, capacity);
    SWITCH_ROM(saved);
}

void gb_core_event_buffer_clear(CnEventBuffer *buf) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_CONTRACT);
    cn_event_buffer_clear(buf);
    SWITCH_ROM(saved);
}

void gb_core_clear_view_dirty(CnGame *g, uint8_t dirty_mask) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_CONTRACT);
    cn_game_clear_view_dirty(g, dirty_mask);
    SWITCH_ROM(saved);
}

/* Bank-0 trampolines for Bank 14 UI view modules (`menu_view.o`, `dungeon_overlay.o`). */
void gb_menu_view_enter_scene(const GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_DATA);
    menu_view_enter_scene(m);
    SWITCH_ROM(saved);
}

void gb_menu_view_update_sprites(const GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_DATA);
    menu_view_update_sprites(m);
    SWITCH_ROM(saved);
}

void gb_menu_view_show_guild_stats(uint8_t page) {
    uint8_t clears[4][10];
    uint8_t attempts[4][10];
    const uint8_t *sram_ptr = (const uint8_t *)0xA000u;
    uint8_t q, l;
    uint8_t saved = CURRENT_BANK;

    SWITCH_RAM(0u);
    ENABLE_RAM;
    for (q = 0u; q < 4u; q++) {
        for (l = 0u; l < 10u; l++) {
            clears[q][l]   = sram_tramp_read_clears(sram_ptr, (uint8_t)(q + 1u), (uint8_t)(l + 1u));
            attempts[q][l] = sram_tramp_read_attempts(sram_ptr, (uint8_t)(q + 1u), (uint8_t)(l + 1u));
        }
    }
    DISABLE_RAM;

    SWITCH_ROM(CODE_BANK_DATA);
    menu_view_enter_guild_stats(page, clears, attempts);
    SWITCH_ROM(saved);
}

static uint8_t tramp_overlay_mode_for(const GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    uint8_t mode;
    SWITCH_ROM(CODE_BANK_DATA);
    mode = dungeon_overlay_mode_for(m);
    SWITCH_ROM(saved);
    return mode;
}

static void tramp_overlay_enter(const GameModel *m, uint8_t ov_mode) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_DATA);
    dungeon_overlay_enter(m, ov_mode);
    SWITCH_ROM(saved);
}

static void tramp_overlay_refresh_slots(const GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_DATA);
    dungeon_overlay_refresh_item_slots(m);
    SWITCH_ROM(saved);
}

static void tramp_overlay_update_sprites(const GameModel *m, uint8_t ov_mode, uint8_t anim_tick) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_DATA);
    dungeon_overlay_update_sprites(m, ov_mode, anim_tick);
    SWITCH_ROM(saved);
}

/* -------------------------------------------------------------------------
 * VRAM / BG / HUD / OAM Rendering Helpers
 * ------------------------------------------------------------------------- */

static void read_bank2_quad(uint16_t gb_addr, uint8_t out[4]) {
    uint8_t saved = CURRENT_BANK;
    const uint8_t *p = asset_bank2_data + (gb_addr - 0x4000u);
    SWITCH_ROM(ASSET_BANK_2);
    out[0] = p[0];
    out[1] = p[1];
    out[2] = p[2];
    out[3] = p[3];
    SWITCH_ROM(saved);
}

/* Port of Call_000_0eb1_WriteDataBlocks (Bank 2 tilemap stream at $4027 / $4011). */
void dv_write_bank2_data_blocks(uint16_t gb_addr) {
    uint8_t saved = CURRENT_BANK;
    const uint8_t *src;
    uint8_t *dst;

    SWITCH_ROM(ASSET_BANK_2);
    src = asset_bank2_data + (gb_addr - 0x4000u);
    dst = (uint8_t *)read_u16_le(src);
    src += 2;
    for (;;) {
        uint8_t b = *src++;
        if (b == 0xFFu) {
            break;
        }
        if (b == 0xFEu) {
            dst = (uint8_t *)read_u16_le(src);
            src += 2;
            continue;
        }
        *dst++ = b;
    }
    SWITCH_ROM(saved);
}

static void load_dungeon_vram_tiles(const GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ANIM);
    anim_load_dungeon_vram_tiles(m);
    SWITCH_ROM(saved);
}

/* Shared Bank-0 metatile address lookup for draw_active_room_bg_ex & dv_vram_draw_cell_dark.
 * Caller must already have ROM switched to CODE_BANK_DUNGEON.
 */
static uint16_t dv_cell_meta_addr(
    const DungeonState *d,
    const DungeonRoom  *rm,
    uint16_t            theme_ptr,
    uint8_t             r,
    uint8_t             c,
    uint8_t             is_dark
) {
    if (is_dark != 0u) {
        return (uint16_t)(theme_ptr + ((uint16_t)TILE_DARK_FOG << 2));
    }
    {
        uint8_t raw = rm->tiles[r][c];
        if ((raw & DUNGEON_OVERLAY_FLAG) != 0u) {
            uint8_t slot = (uint8_t)(raw & 0x7Fu);
            uint8_t ov   = d->overlay_item[slot];
            uint8_t id   = ((ov & DUNGEON_CHEST_CLOSED_BIT) != 0u) ? 0u : (uint8_t)(ov & 0x7Fu);
            uint8_t grp  = dungeon_item_icon_group(id);
            return (uint16_t)(0x6688u + ((uint16_t)grp << 2));
        }
        return (uint16_t)(theme_ptr + ((uint16_t)(raw & 0x7Fu) << 2));
    }
}

/* Port of Call_000_28d5_DrawTilemapBlock (8x10 cells -> 20x16 BG tiles at $9800). */
static void draw_active_room_bg_ex(const GameModel *m, const uint16_t *dark_override) {
    const DungeonState *d = &m->dungeon;
    uint8_t saved = CURRENT_BANK;
    uint16_t theme_ptr;
    const DungeonRoom *rm;
    uint8_t r, c;

    if (d->active_room < 1u || d->active_room > d->room_count) {
        return;
    }
    rm = &d->rooms[d->active_room - 1u];

    SWITCH_ROM(ASSET_BANK_2);
    theme_ptr = read_u16_le(
        asset_bank2_data + (0x63E0u - 0x4000u) + ((uint16_t)(d->theme_id & 3u) << 1)
    );
    SWITCH_ROM(CODE_BANK_DUNGEON);

    for (r = 0; r < DUNGEON_ROOM_ROWS; r++) {
        uint8_t *row0 = (uint8_t *)(0x9800u + (uint16_t)(r * 2u) * 32u);
        uint8_t *row1 = (uint8_t *)(0x9800u + (uint16_t)(r * 2u + 1u) * 32u);
        uint16_t drow = (dark_override != NULL) ? dark_override[r] : rm->dark_rows[r];
        for (c = 0; c < DUNGEON_ROOM_COLS; c++) {
            uint8_t q[4];
            uint8_t is_dark = (uint8_t)((drow & (uint16_t)(1u << c)) != 0u ? 1u : 0u);
            read_bank2_quad(dv_cell_meta_addr(d, rm, theme_ptr, r, c, is_dark), q);
            {
                uint8_t x = (uint8_t)(c << 1);
                row0[x]      = q[0];
                row0[x + 1u] = q[1];
                row1[x]      = q[2];
                row1[x + 1u] = q[3];
            }
        }
    }
    SWITCH_ROM(saved);
}

static void draw_active_room_bg(const GameModel *m) {
    draw_active_room_bg_ex(m, NULL);
}

static void draw_dungeon_hud_ex(
    const GameModel *m,
    uint8_t hp_val,
    uint8_t poison_val,
    uint8_t prog_val,
    uint8_t active_item,
    uint8_t buff_id,
    uint8_t buff_turns
) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ANIM);
    anim_draw_dungeon_hud_ex(m, hp_val, poison_val, prog_val, active_item, buff_id, buff_turns);
    SWITCH_ROM(saved);
}

/* Port of Call_000_2ae6_DrawHud + Call_000_2c45 + Call_000_2bc2 (bottom 2 rows $9A00-$9A3F). */
static void draw_dungeon_hud_vals(
    const GameModel *m,
    uint8_t hp_val,
    uint8_t poison_val,
    uint8_t prog_val
) {
    uint8_t active_item = ITEM_NONE;
    if (m->combat.substate == SUBSTATE_POPUP && m->combat.popup_kind == POPUP_ORB_SCAN) {
        active_item = ITEM_ORB;
    } else if (m->combat.substate == SUBSTATE_AIM_CURSOR || m->combat.substate == SUBSTATE_ADJ_ITEM) {
        active_item = m->combat.pending_item_id;
    }
    draw_dungeon_hud_ex(m, hp_val, poison_val, prog_val, active_item, m->combat.active_buff, m->combat.buff_turns);
}

static void draw_dungeon_hud(const GameModel *m) {
    draw_dungeon_hud_vals(m, m->stats.hp, m->combat.poison_turns, m->dungeon.quest_progress);
}

static void load_monster_class_vram(uint8_t cid, uint8_t *next_tile) {
    uint8_t cnt;
    uint16_t src_addr;
    if (cid < 2u || cid >= 28u || g_monster_vram_base[cid] != 0u) {
        return;
    }
    cnt = asset_bank2_data[(0x4A12u - 0x4000u) + cid];
    if (cnt == 0u || (uint16_t)(*next_tile) + (uint16_t)cnt > 256u) {
        return;
    }
    src_addr = read_u16_le(asset_bank2_data + (0x4A2Au - 0x4000u) + ((uint16_t)cid << 1));
    if (src_addr < 0x4000u || src_addr >= 0x8000u) {
        return;
    }
    g_monster_vram_base[cid] = *next_tile;
    memcpy(
        (uint8_t *)(0x8000u + ((uint16_t)(*next_tile) << 4)),
        asset_bank2_data + (src_addr - 0x4000u),
        (uint16_t)cnt << 4
    );
    *next_tile = (uint8_t)(*next_tile + cnt);
}

/* Port of Call_001_4b57_InitMonsterSlots + Call_000_1932_LoadIndexedTileData:
 * loads Bank 2 uncompressed 2bpp sprite tiles ($4A12 count, $4A2A ptr) into
 * VRAM starting at tile $B0 ($8B00) for every monster class in `active_room`.
 * Must be called with LCD OFF.
 */
static void load_active_room_monster_vram(const GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    uint8_t next_tile = 0xB0u;
    uint8_t i;

    memset(g_monster_vram_base, 0, 28u);
    if (m->dungeon.active_room < 1u || m->dungeon.active_room > m->dungeon.room_count) {
        return;
    }

    SWITCH_ROM(ASSET_BANK_2);
    for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
        if (m->combat.monsters[i].room_id == m->dungeon.active_room) {
            load_monster_class_vram(m->combat.monsters[i].class_id, &next_tile);
        }
    }
    SWITCH_ROM(saved);
}

static bool active_room_needs_monster_vram(const GameModel *m) {
    uint8_t i;
    for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
        uint8_t cid = m->combat.monsters[i].class_id;
        if (cid >= 2u && cid < 28u &&
            m->combat.monsters[i].room_id == m->dungeon.active_room &&
            g_monster_vram_base[cid] == 0u) {
            return true;
        }
    }
    return false;
}

/* VBlank-safe single 2x2 room cell BG metatile update:
 *   force_dark == 0 : draw lit tile (used by Lamplit / Fairy spiral reveal)
 *   force_dark == 1 : draw dark fog tile (used by monster dark-death spiral)
 *   force_dark == 2 : obey rm->dark_rows (standard drop/crumble/boulder redraw)
 */
void dv_get_cell_quad_dark(const GameModel *m, uint8_t r, uint8_t c, uint8_t force_dark, uint8_t out_q[4]) {
    const DungeonState *d = &m->dungeon;
    uint8_t saved = CURRENT_BANK;
    const DungeonRoom *rm;
    uint16_t theme_ptr;
    uint8_t is_dark;

    if (d->active_room < 1u || d->active_room > d->room_count ||
        r >= DUNGEON_ROOM_ROWS || c >= DUNGEON_ROOM_COLS) {
        return;
    }
    rm = &d->rooms[d->active_room - 1u];

    SWITCH_ROM(ASSET_BANK_2);
    theme_ptr = read_u16_le(
        asset_bank2_data + (0x63E0u - 0x4000u) + ((uint16_t)(d->theme_id & 3u) << 1)
    );
    SWITCH_ROM(CODE_BANK_DUNGEON);
    is_dark = (force_dark == 2u) ? (uint8_t)(dungeon_tile_is_dark(rm, r, c) ? 1u : 0u) : force_dark;
    read_bank2_quad(dv_cell_meta_addr(d, rm, theme_ptr, r, c, is_dark), out_q);
    SWITCH_ROM(saved);
}

void dv_vram_draw_cell_dark(const GameModel *m, uint8_t r, uint8_t c, uint8_t force_dark) {
    uint8_t q[4];
    uint16_t row0_addr;

    if (m->dungeon.active_room < 1u || m->dungeon.active_room > m->dungeon.room_count ||
        r >= DUNGEON_ROOM_ROWS || c >= DUNGEON_ROOM_COLS) {
        return;
    }
    dv_get_cell_quad_dark(m, r, c, force_dark, q);
    row0_addr = (uint16_t)(0x9800u + (uint16_t)(r * 2u) * 32u + (uint16_t)(c << 1));
    vmemcpy((uint8_t *)row0_addr, &q[0], 2u);
    vmemcpy((uint8_t *)(row0_addr + 32u), &q[2], 2u);
}

void dv_vram_draw_cell(const GameModel *m, uint8_t r, uint8_t c) {
    dv_vram_draw_cell_dark(m, r, c, 2u);
}

void gb_anim_step_tile_anim_once(void) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ANIM);
    anim_step_room_tile_anim_once();
    SWITCH_ROM(saved);
}

/* Bank-0 trampolines for Bank 16 `anim_gb.o`. */
void dungeon_view_update_sprites(const GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ANIM);
    anim_dungeon_update_sprites(m);
    SWITCH_ROM(saved);
}

static void step_room_tile_animations(void) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ANIM);
    anim_step_room_tile_animations();
    SWITCH_ROM(saved);
}

void gb_anim_begin_step(const GameModel *m, uint8_t input) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ANIM);
    anim_begin_step(m, input);
    SWITCH_ROM(saved);
}

static void init_room_tile_animations(const GameModel *m);

/* Unified Bank-0 VRAM/BG/HUD preparation for both P1 (item_id == ITEM_NONE) and
 * P2 (item_id != ITEM_NONE) animations. Only turns LCD OFF when exiting an overlay
 * (Item Menu / Stat Popup) or entering a new room/floor — Aim/Adj Cursor spells
 * (Fire/Faigaa/Boulder/Fairy/Flight/Stairs) keep LCD ON with zero white flash!
 */
void dv_prepare_dungeon_for_anim(const GameModel *m, uint8_t item_id) {
    uint8_t saved = CURRENT_BANK;
    uint8_t need_full = (uint8_t)(
        g_dungeon_ov_mode != DUNGEON_OV_NONE ||
        (m->dungeon.view_dirty & VIEW_DIRTY_FLOOR) != 0u
    );
    uint8_t need_room = (uint8_t)(
        m->dungeon.active_room != g_anim_sh.pre_active_room ||
        (item_id == ITEM_NONE && active_room_needs_monster_vram(m))
    );
    if (!need_full && !need_room) {
        return;
    }

    core_lcd_off();
    if (need_full) {
        g_dungeon_ov_mode = DUNGEON_OV_NONE;
        core_clear_vram();
        core_clear_oam();
        core_set_scroll(0u, 0u, 7u, 0x90u);
        core_set_palettes(0xE4u, 0xE4u, 0xD0u);
        load_dungeon_vram_tiles(m);
    }

    if (item_id != ITEM_NONE) {
        uint8_t i;
        uint8_t next_tile = 0xB0u;
        memset(g_monster_vram_base, 0, 28u);
        SWITCH_ROM(ASSET_BANK_2);
        for (i = 0u; i < g_anim_sh.vis_mon_cnt; i++) {
            load_monster_class_vram(g_anim_sh.vis_mons[i].class_id, &next_tile);
        }
        if (item_id == ITEM_CHANGE) {
            next_tile = 0xF0u;
            for (i = 0u; i < g_item_anim.post_change_cnt; i++) {
                load_monster_class_vram(g_item_anim.post_change_mons[i].class_id, &next_tile);
            }
        }
        SWITCH_ROM(saved);
    } else {
        load_active_room_monster_vram(m);
    }

    init_room_tile_animations(m);
    draw_active_room_bg_ex(m, (item_id != ITEM_NONE) ? g_anim_sh.pre_dark_rows : NULL);

    {
        uint8_t hud_item = (item_id == ITEM_CHANGE) ? ITEM_CHANGE : ITEM_NONE;
        uint8_t hud_buff = g_anim_sh.pre_buff;
        uint8_t hud_bt   = g_anim_sh.pre_buff_turns;
        if (item_id == ITEM_CLOAK) {
            memcpy(
                (uint8_t *)0x8700u,
                (const uint8_t *)(0x8000u + ((uint16_t)(g_anim_sh.pre_pf & 3u) << 6)),
                64u
            );
            hud_buff = BUFF_CLOAK;
            hud_bt   = m->combat.buff_turns;
            if (m->dungeon.run_outcome == RUN_ACTIVE) {
                hud_bt++;
            }
        } else if (item_id == ITEM_NONE) {
            hud_buff = m->combat.active_buff;
            hud_bt   = m->combat.buff_turns;
        }
        draw_dungeon_hud_ex(m, g_anim_sh.pre_hp, g_anim_sh.pre_poison, g_anim_sh.pre_progress,
                            hud_item, hud_buff, hud_bt);
    }
    core_lcd_on();
}

uint8_t gb_anim_try_start_scene(const GameModel *m, const CnStepResult *res, uint8_t prev_run_outcome) {
    uint8_t saved = CURRENT_BANK;
    uint8_t started;
    if (res->scene == SCENE_DUNGEON && res->prev_scene != SCENE_DUNGEON) {
        g_qc_defeated_cnt = 0u;
        gb_anim_clear_reset_all();
    }
    if (res->prev_scene == SCENE_DUNGEON && res->scene == SCENE_GUILD &&
        prev_run_outcome == RUN_CLEARED) {
        SWITCH_ROM(CODE_BANK_ANIM_ENDING);
        started = anim_ending_try_start(m, res, prev_run_outcome);
        SWITCH_ROM(saved);
        return started;
    }
    SWITCH_ROM(CODE_BANK_ANIM_TRANS);
    started = anim_trans_try_start_scene(m, res);
    SWITCH_ROM(saved);
    return started;
}

uint8_t gb_anim_try_start(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              input,
    uint8_t              prev_run_outcome
) {
    uint8_t saved = CURRENT_BANK;
    uint8_t started;

    g_item_anim.in_step = 0u;
    if (prev_run_outcome == RUN_ACTIVE && m->dungeon.run_outcome == RUN_CLEARED) {
        SWITCH_ROM(CODE_BANK_ANIM_CLEAR);
        started = anim_clear_try_start(m, res, ebuf, prev_run_outcome);
        if (started != 0u) {
            SWITCH_ROM(saved);
            return started;
        }
    }
    SWITCH_ROM(CODE_BANK_ANIM_ITEMS);
    started = anim_items_try_start(m, res, ebuf, prev_run_outcome);
    if (started == 0u &&
        (g_anim_ev_cnt == 0u ||
         g_anim_sh.pre_substate == SUBSTATE_POPUP ||
         m->dungeon.active_room != g_anim_sh.pre_active_room ||
         m->current_floor != g_anim_sh.pre_floor ||
         res->world_event == WORLD_EVENT_WARPED ||
         ((input & INPUT_A) != 0u && res->world_event == WORLD_EVENT_BLOCKED))) {
        SWITCH_ROM(CODE_BANK_ANIM_TRANS);
        started = anim_trans_try_start(m, res, ebuf, input, prev_run_outcome);
    }
    if (started == 0u) {
        SWITCH_ROM(CODE_BANK_ANIM);
        started = anim_try_start(m, res, ebuf, prev_run_outcome);
    }
    SWITCH_ROM(saved);
    return started;
}

uint8_t gb_anim_tick(GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    uint8_t ret;

    if (g_item_anim.kind != ITEM_ANIM_NONE) {
        SWITCH_ROM(CODE_BANK_ANIM_ITEMS);
        ret = anim_items_tick(m);
        if ((ret & ANIM_TICK_HANDOFF_LAVA) != 0u) {
            SWITCH_ROM(CODE_BANK_ANIM_TRANS);
            (void)anim_trans_start_lava(m);
            ret = ANIM_TICK_RUNNING;
        } else if ((ret & ANIM_TICK_HANDOFF_HOLE) != 0u) {
            SWITCH_ROM(CODE_BANK_ANIM_TRANS);
            (void)anim_trans_start_hole_at(m, g_anim_sh.pre_cursor_r, g_anim_sh.pre_cursor_c, g_anim_sh.pre_pf, 1u);
            ret = ANIM_TICK_RUNNING;
        } else if ((ret & ANIM_TICK_HANDOFF_P1) != 0u) {
            SWITCH_ROM(CODE_BANK_ANIM);
            ret = anim_handoff_from_item(m);
        }
        SWITCH_ROM(saved);
        return ret;
    }

    if (g_trans_anim.kind != TRANS_ANIM_NONE) {
        SWITCH_ROM(CODE_BANK_ANIM_TRANS);
        ret = anim_trans_tick(m);
        if ((ret & ANIM_TICK_HANDOFF_P1) != 0u) {
            SWITCH_ROM(CODE_BANK_ANIM);
            ret = anim_handoff_from_item(m);
        }
        SWITCH_ROM(saved);
        return ret;
    }

    if (g_clear_anim.active == 1u) {
        SWITCH_ROM(CODE_BANK_ANIM_CLEAR);
        ret = anim_clear_tick(m);
    } else if (g_end_anim.active != 0u) {
        SWITCH_ROM(CODE_BANK_ANIM_ENDING);
        ret = anim_ending_tick(m);
    } else if (g_intro_anim.active == 1u) {
        SWITCH_ROM(CODE_BANK_ANIM_INTRO);
        ret = anim_intro_tick();
    } else {
        SWITCH_ROM(CODE_BANK_ANIM);
        ret = anim_tick(m);
    }
    SWITCH_ROM(saved);
    return ret;
}

void gb_anim_intro_op(uint8_t op) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_ANIM_INTRO);
    anim_intro_op(op);
    SWITCH_ROM(saved);
}

void gb_anim_clear_reset_all(void) {
    disable_interrupts();
    g_clear_anim.active = 0u;
    g_vbl_qc_xfr_active = 0u;
    g_vbl_quad_cnt      = 0u;
    enable_interrupts();
    gb_qc_set_scanline_mask(0u);
}

void gb_anim_reset(void) {
    g_anim_active              = 0u;
    g_anim_ev_cnt              = 0u;
    g_item_anim.kind           = ITEM_ANIM_NONE;
    g_trans_anim.kind          = TRANS_ANIM_NONE;
    g_end_anim.active          = 0u;
    if (g_intro_anim.active == 1u) {
        g_intro_anim.active = 0u;
    }
    if (g_clear_anim.active == 1u) {
        g_clear_anim.active = 0u;
    }
    gb_qc_set_scanline_mask(0u);
    g_item_anim.in_step        = 0u;
    g_item_anim.used_menu_item = ITEM_NONE;
    g_item_anim.spell_ev_cnt   = 0u;
    g_item_anim.post_change_cnt = 0u;
    g_anim_sh.pre_substate     = SUBSTATE_EXPLORE;
    g_anim_sh.pre_pending_item = ITEM_NONE;
    g_anim_sh.hide_player_on_death = 0u;
    g_vbl_pal_dirty            = 0u;
    g_vbl_scroll_dirty         = 0u;
    g_vbl_quad_cnt             = 0u;
    g_vbl_tile_defer           = 0u;
    g_vbl_tile_cnt             = 0u;
    g_vbl_clr_addr             = 0u;
    SCY_REG                    = 0u;
    SCX_REG                    = 0u;
    WY_REG                     = 0x90u;
}

volatile uint8_t  g_vbl_pal_dirty;
volatile uint8_t  g_vbl_bgp;
volatile uint8_t  g_vbl_obp0;
volatile uint8_t  g_vbl_obp1;
volatile uint8_t  g_vbl_scroll_dirty;
volatile uint8_t  g_vbl_scy;
volatile uint8_t  g_vbl_scx;
volatile uint8_t  g_vbl_quad_cnt;
volatile uint16_t g_vbl_quad_addr[4];
volatile uint8_t  g_vbl_quad_q[16];
volatile uint8_t  g_vbl_tile_defer;
volatile uint8_t  g_vbl_tile_cnt;
volatile uint16_t g_vbl_tile_dst[2];
uint8_t          *volatile g_vbl_tile_src[2];
volatile uint16_t g_vbl_clr_addr;
volatile uint8_t  g_vbl_qc_xfr_active;
volatile uint8_t  g_vbl_qc_xfr_off;
volatile uint8_t  g_qc_scanline_mask;

/* Tiny atomic LY=LYC scanline ISR mirroring ASM $0092 when Q1 $C1FD=$FF:
 * sets BGP=0x00 for y=65..111 and restores BGP=0xE4 at y=112.
 * Strictly enabled ONLY during Q1 Quest Clear $C009=3 via gb_qc_set_scanline_mask().
 */
void gb_lcd_qc_mask_isr(void) {
    if (g_qc_scanline_mask == 0u) {
        return;
    }
    if (LYC_REG == 65u) {
        BGP_REG = 0x00u;
        LYC_REG = 112u;
    } else {
        BGP_REG = 0xE4u;
        LYC_REG = 65u;
    }
}

void gb_qc_set_scanline_mask(uint8_t enable) {
    disable_interrupts();
    if (enable != 0u) {
        g_qc_scanline_mask = 1u;
        LYC_REG  = 65u;
        STAT_REG = (uint8_t)((STAT_REG & 0x87u) | 0x40u);
        IF_REG  &= (uint8_t)~LCD_IFLAG;
        IE_REG  |= LCD_IFLAG;
    } else {
        if (g_qc_scanline_mask != 0u) {
            BGP_REG = 0xE4u;
        }
        g_qc_scanline_mask = 0u;
        IE_REG  &= (uint8_t)~LCD_IFLAG;
        STAT_REG &= (uint8_t)~0x40u;
    }
    enable_interrupts();
}

void gb_vbl_sync_palettes(void) {
    if (g_vbl_pal_dirty != 0u) {
        BGP_REG         = g_vbl_bgp;
        OBP0_REG        = g_vbl_obp0;
        OBP1_REG        = g_vbl_obp1;
        g_vbl_pal_dirty = 0u;
    }
    if (g_vbl_scroll_dirty != 0u) {
        SCY_REG            = g_vbl_scy;
        SCX_REG            = g_vbl_scx;
        g_vbl_scroll_dirty = 0u;
    }
    if (g_vbl_quad_cnt != 0u) {
        uint8_t *dst = (uint8_t *)g_vbl_quad_addr[0];
        dst[0]  = g_vbl_quad_q[0];
        dst[1]  = g_vbl_quad_q[1];
        dst[32] = g_vbl_quad_q[2];
        dst[33] = g_vbl_quad_q[3];
        if (g_vbl_quad_cnt > 1u) {
            uint8_t i;
            for (i = 1u; i < g_vbl_quad_cnt; i++) {
                const volatile uint8_t *q = &g_vbl_quad_q[i << 2];
                dst = (uint8_t *)g_vbl_quad_addr[i];
                dst[0]  = q[0];
                dst[1]  = q[1];
                dst[32] = q[2];
                dst[33] = q[3];
            }
        }
        g_vbl_quad_cnt = 0u;
    }
    if (g_vbl_tile_cnt != 0u) {
        uint8_t i;
        for (i = 0u; i < g_vbl_tile_cnt; i++) {
            memcpy((uint8_t *)g_vbl_tile_dst[i], g_vbl_tile_src[i], 16u);
        }
        g_vbl_tile_cnt = 0u;
    }
    if (g_vbl_clr_addr != 0u) {
        uint8_t *p = (uint8_t *)g_vbl_clr_addr;
        p[0] = 0u;
        p[1] = 0u;
        p[0x20u] = 0u;
        p[0x21u] = 0u;
        g_vbl_clr_addr = 0u;
    }
    if (g_clear_anim.active != 0u) {
        if (g_qc_scanline_mask != 0u) {
            BGP_REG = 0xE4u;
            LYC_REG = 65u;
        }
        if (g_vbl_qc_xfr_active != 0u) {
            memcpy((uint8_t *)(0x9700u + (uint16_t)g_vbl_qc_xfr_off),
                   &g_tile_anim_d700[g_vbl_qc_xfr_off], 32u);
            g_vbl_qc_xfr_off = (uint8_t)(g_vbl_qc_xfr_off + 32u);
            if (g_vbl_qc_xfr_off == 0u) {
                g_vbl_qc_xfr_active = 0u;
            }
        }
    }
}

/* Port of Call_000_1302 -> Call_000_2082: load active room animated BG tile frames. */
static void init_room_tile_animations(const GameModel *m) {
    const DungeonState *d = &m->dungeon;
    uint8_t mode = 0u;
    if (d->active_room >= 1u && d->active_room <= d->room_count) {
        const DungeonRoom *rm = &d->rooms[d->active_room - 1u];
        uint16_t addr = (uint16_t)(0x54D5u + ((uint16_t)rm->template_id << 2) + (uint16_t)(d->theme_id & 3u));
        mode = gb_rom_read_u8(ASSET_BANK_3, addr, 0);
    }
    g_tile_anim_mode = mode;
    g_tile_anim_last_vbl = VBL_NOW8();
    g_tile_anim_c259 = 0u;
    g_tile_anim_c25c = 0u;
    g_tile_anim_c25d = 0u;
    gfx_load_tile_anim_buffers(mode, g_tile_anim_d700, g_tile_anim_d800);
}

void dv_set_ov_mode(uint8_t ov_mode) {
    g_dungeon_ov_mode = ov_mode;
}

void dv_step_room_tile_animations(void) {
    step_room_tile_animations();
}

void dv_enter_room_ex(const GameModel *m, uint8_t flags, uint8_t hud_hp) {
    uint8_t pal_bg = 0xE4u;
    uint8_t pal_ob1 = 0xD0u;
    if ((flags & DV_ENTER_BLACK) != 0u) {
        pal_bg = 0x00u;
        pal_ob1 = 0x00u;
    }
    g_dungeon_ov_mode   = DUNGEON_OV_NONE;
    g_monster_anim_tick = 0u;
    g_sprite_last_vbl   = VBL_NOW8();
    g_vbl_pal_dirty     = 0u;
    core_lcd_off();
    if ((flags & DV_ENTER_FULL) != 0u) {
        core_clear_vram();
        core_clear_oam();
        core_set_scroll(0u, 0u, 7u, 0x90u);
        load_dungeon_vram_tiles(m);
    }
    core_set_palettes(pal_bg, pal_bg, pal_ob1);
    load_active_room_monster_vram(m);
    init_room_tile_animations(m);
    draw_active_room_bg(m);
    if ((flags & DV_ENTER_FULL) != 0u) {
        uint8_t hp = (hud_hp == 0xFFu) ? m->stats.hp : hud_hp;
        draw_dungeon_hud_vals(m, hp, m->combat.poison_turns, m->dungeon.quest_progress);
    }
    dungeon_view_update_sprites(m);
    core_lcd_on();
}

void dv_enter_stat_popup_screen(const GameModel *m) {
    g_dungeon_ov_mode = DUNGEON_OV_POPUP_STAT;
    tramp_overlay_enter(m, DUNGEON_OV_POPUP_STAT);
}

void dungeon_view_enter(const GameModel *m) {
    dv_enter_room_ex(m, DV_ENTER_FULL, 0xFFu);
}

void dungeon_view_sync(GameModel *m) {
    uint8_t want_ov = tramp_overlay_mode_for(m);
    uint8_t dirty = m->dungeon.view_dirty;

    if (want_ov != DUNGEON_OV_NONE) {
        if (want_ov == DUNGEON_OV_OUTCOME_CLEAR && g_clear_anim.active == 2u) {
            uint8_t saved = CURRENT_BANK;
            SWITCH_ROM(CODE_BANK_ANIM_CLEAR);
            anim_clear_tick_settled(m);
            SWITCH_ROM(saved);
            m->dungeon.view_dirty = VIEW_DIRTY_NONE;
            return;
        }
        g_sprite_last_vbl = VBL_NOW8();
        g_dungeon_anim_tick = g_sprite_last_vbl;
        if (want_ov != g_dungeon_ov_mode) {
            g_dungeon_ov_mode = want_ov;
            memcpy(g_dungeon_ov_inv, m->inventory, MODEL_INVENTORY_SIZE);
            tramp_overlay_enter(m, want_ov);
        } else if (want_ov == DUNGEON_OV_ITEM_MENU &&
                   memcmp(g_dungeon_ov_inv, m->inventory, MODEL_INVENTORY_SIZE) != 0) {
            memcpy(g_dungeon_ov_inv, m->inventory, MODEL_INVENTORY_SIZE);
            tramp_overlay_refresh_slots(m);
        }
        tramp_overlay_update_sprites(m, want_ov, g_dungeon_anim_tick);
        m->dungeon.view_dirty = VIEW_DIRTY_NONE;
        return;
    }

    if (g_dungeon_ov_mode != DUNGEON_OV_NONE || (dirty & VIEW_DIRTY_FLOOR) != 0u) {
        dungeon_view_enter(m);
    } else if ((dirty & (VIEW_DIRTY_ROOM | VIEW_DIRTY_HUD)) != 0u || active_room_needs_monster_vram(m)) {
        core_lcd_off();
        if ((dirty & VIEW_DIRTY_ROOM) != 0u || active_room_needs_monster_vram(m)) {
            load_active_room_monster_vram(m);
        }
        if ((dirty & VIEW_DIRTY_ROOM) != 0u) {
            init_room_tile_animations(m);
            draw_active_room_bg(m);
        }
        if ((dirty & VIEW_DIRTY_HUD) != 0u) {
            draw_dungeon_hud(m);
        }
        dungeon_view_update_sprites(m);
        core_lcd_on();
    } else {
        step_room_tile_animations();
        dungeon_view_update_sprites(m);
    }
    m->dungeon.view_dirty = VIEW_DIRTY_NONE;
}
