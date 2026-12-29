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
#include "gen/assets_en.h"

/* Per-active-room monster class -> starting VRAM tile index ($D300 in ASM;
 * tiles loaded starting at $B0 = VRAM $8B00 by load_active_room_monster_vram).
 */
static uint8_t g_monster_vram_base[28];
static uint8_t g_dungeon_anim_tick;
static uint8_t g_monster_anim_tick;
static uint16_t g_sprite_last_vbl;

/* Active dungeon overlay screen mode (DUNGEON_OV_*) and inventory snapshot
 * so Item Menu slot icons refresh immediately when an item is dropped.
 */
static uint8_t g_dungeon_ov_mode;
static uint8_t g_dungeon_ov_inv[MODEL_INVENTORY_SIZE];

/* Port of Call_000_2082 / Call_000_20cd_UpdateTileAnimations ($D700 / $D800). */
static uint8_t g_tile_anim_d700[256];
static uint8_t g_tile_anim_d800[64];
static uint8_t g_tile_anim_mode;
static uint16_t g_tile_anim_last_vbl;
static uint8_t g_tile_anim_c259;
static uint8_t g_tile_anim_c25c;
static uint8_t g_tile_anim_c25d;

/* Exact Bank 1 $4CEE-$4D11 dark-floor glowing-eye OAM table:
 *   grp = (anim_idx >> 3) & 3 (0=1x1, 1=2x1, 2=1x2, 3=2x2),
 *   indexed by rev_idx = (part_count - 1 - p) -> { left_tile, left_attr, right_tile, right_attr }.
 */
static const uint8_t DARK_EYE_OAM_0[1][4] = {
    { 0x8Cu, 0x10u, 0x8Cu, 0x30u }
};
static const uint8_t DARK_EYE_OAM_1[2][4] = {
    { 0x4Au, 0x10u, 0x4Au, 0x30u },
    { 0x48u, 0x10u, 0x48u, 0x30u }
};
static const uint8_t DARK_EYE_OAM_2[2][4] = {
    { 0x8Cu, 0x30u, 0x46u, 0x00u },
    { 0x46u, 0x00u, 0x8Cu, 0x10u }
};
static const uint8_t DARK_EYE_OAM_3[4][4] = {
    { 0x4Au, 0x30u, 0x46u, 0x00u },
    { 0x46u, 0x00u, 0x4Au, 0x10u },
    { 0x48u, 0x30u, 0x46u, 0x00u },
    { 0x46u, 0x00u, 0x48u, 0x10u }
};

/* Bank 5 dungeon theme tileset command streams (Bank 0 $1982/$198E/$199A/$19A6). */
static const uint16_t THEME_CMD_STREAM[4] = {
    0x4000u, /* Theme 0: Monster dungeon */
    0x4006u, /* Theme 1: Gold dungeon */
    0x400Cu, /* Theme 2: Orb dungeon */
    0x4012u  /* Theme 3: Fairy dungeon */
};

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

static WorldEvent tramp_player_attack_slot(GameModel *m, uint8_t slot, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    WorldEvent ev;
    SWITCH_ROM(CODE_BANK_COMBAT);
    ev = combat_player_attack_slot(m, slot, rom);
    SWITCH_ROM(saved);
    return ev;
}

static bool tramp_damage_monster_slot(
    GameModel *m, uint8_t slot, uint8_t dmg, bool allow_fx, const DungeonRomSource *rom
) {
    uint8_t saved = CURRENT_BANK;
    bool killed;
    SWITCH_ROM(CODE_BANK_COMBAT);
    killed = combat_damage_monster_slot(m, slot, dmg, allow_fx, rom);
    SWITCH_ROM(saved);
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
    hit = monsters_run_turn(m, rom);
    SWITCH_ROM(saved);
    return hit;
}

static uint8_t tramp_change_monsters_room(GameModel *m, const DungeonRomSource *rom) {
    uint8_t saved = CURRENT_BANK;
    uint8_t cnt;
    SWITCH_ROM(CODE_BANK_COMBAT);
    cnt = monsters_change_in_active_room(m, rom);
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
    SWITCH_ROM(CODE_BANK_ITEMS);
    item_use_slot(m, slot, rom, out);
    SWITCH_ROM(saved);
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

/* Port of Call_000_0eb1_WriteDataBlocks (Bank 2 tilemap stream at $4027). */
static void write_bank2_data_blocks(uint16_t gb_addr) {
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

/* Port of Call_000_19c1_LoadStatScreenTiles + theme tileset + Call_000_19b2 player tiles. */
static void load_dungeon_vram_tiles(const GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    uint8_t quest = m->quest.quest_type;
    uint8_t theme = m->dungeon.theme_id & 3u;
    uint8_t avatar = m->profile.avatar & 1u;
    uint16_t hud_rle_addr;
    uint16_t spr_cmd_addr;
    uint16_t cloak_cmd_addr;

    if (quest < QUEST_MONSTER || quest > QUEST_FAIRY) {
        quest = QUEST_MONSTER;
    }

    /* Common UI/HUD tiles from Bank 6 & Bank 5 */
    gfx_execute_command_stream(ASSET_BANK_6, 0x400Bu);
    gfx_execute_command_stream(ASSET_BANK_6, 0x4AB5u);
    gfx_execute_command_stream(ASSET_BANK_5, 0x4018u);
    gfx_execute_command_stream(ASSET_BANK_5, (avatar == 0u) ? 0x4038u : 0x403Eu);

    /* Quest-specific HUD objective label tiles (Bank 5 word[$4054 + quest*2] -> $8800) */
    SWITCH_ROM(ASSET_BANK_5);
    hud_rle_addr   = read_u16_le(asset_bank5_data + (0x4054u - 0x4000u) + ((uint16_t)quest << 1));
    spr_cmd_addr   = read_u16_le(asset_bank5_data + (0x5CC0u - 0x4000u) + ((uint16_t)avatar << 1));
    cloak_cmd_addr = read_u16_le(asset_bank5_data + (0x5CC0u - 0x4000u) + ((uint16_t)(avatar | 2u) << 1));
    SWITCH_ROM(saved);

    gfx_decompress_rle_banked(ASSET_BANK_5, 0x8800u, hud_rle_addr);

    /* Theme-specific dungeon wall/floor/terrain tileset (Bank 5 $4000/$4006/$400C/$4012) */
    gfx_execute_command_stream(ASSET_BANK_5, THEME_CMD_STREAM[theme]);

    /* Player sprite tiles: normal ($8000+) & Cloak silhouette ($8300+, Call_000_3213) */
    gfx_execute_command_stream(ASSET_BANK_5, spr_cmd_addr);
    gfx_execute_command_stream(ASSET_BANK_5, cloak_cmd_addr);
}

/* Port of Call_000_28d5_DrawTilemapBlock (8x10 cells -> 20x16 BG tiles at $9800). */
static void draw_active_room_bg(const GameModel *m) {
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
        for (c = 0; c < DUNGEON_ROOM_COLS; c++) {
            uint16_t meta_addr;
            uint8_t q[4];
            if (dungeon_tile_is_dark(rm, r, c)) {
                meta_addr = (uint16_t)(theme_ptr + ((uint16_t)TILE_DARK_FOG << 2));
            } else {
                uint8_t raw = rm->tiles[r][c];
                if ((raw & DUNGEON_OVERLAY_FLAG) != 0u) {
                    uint8_t slot = (uint8_t)(raw & 0x7Fu);
                    uint8_t ov   = d->overlay_item[slot];
                    uint8_t id   = ((ov & DUNGEON_CHEST_CLOSED_BIT) != 0u) ? 0u : (uint8_t)(ov & 0x7Fu);
                    uint8_t grp  = dungeon_item_icon_group(id);
                    meta_addr = (uint16_t)(0x6688u + ((uint16_t)grp << 2));
                } else {
                    meta_addr = (uint16_t)(theme_ptr + ((uint16_t)(raw & 0x7Fu) << 2));
                }
            }
            read_bank2_quad(meta_addr, q);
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

static void draw_hud_two_digits_bg(uint16_t vram_addr, uint8_t val) {
    uint8_t *dst = (uint8_t *)vram_addr;
    uint8_t tens = (uint8_t)(val / 10u);
    uint8_t ones = (uint8_t)(val % 10u);
    dst[0] = (tens > 0u) ? (uint8_t)(0x9Eu + tens) : 0x00u;
    dst[1] = (uint8_t)(0x9Eu + ones);
}

/* Port of Call_000_2ae6_DrawHud + Call_000_2c45 + Call_000_2bc2 (bottom 2 rows $9A00-$9A3F). */
static void draw_dungeon_hud(const GameModel *m) {
    uint8_t *hud = (uint8_t *)0x9A00u;
    uint8_t active_item = ITEM_NONE;
    uint8_t face_off = 0u;
    uint8_t i;

    for (i = 0; i < 64u; i++) {
        hud[i] = 0x00u;
    }
    write_bank2_data_blocks(0x4027u);

    /* Load active buff icon ($C14B -> $8A80) and active/aimed/orb item icon ($C514 -> $8AC0) */
    if (m->combat.active_buff != 0u) {
        gfx_load_item_icon_to_vram(m->combat.active_buff, 0x8A80u);
    }
    if (m->combat.substate == SUBSTATE_POPUP && m->combat.popup_kind == POPUP_ORB_SCAN) {
        active_item = ITEM_ORB;
    } else if (m->combat.substate == SUBSTATE_AIM_CURSOR || m->combat.substate == SUBSTATE_ADJ_ITEM) {
        active_item = m->combat.pending_item_id;
    }
    if (active_item != ITEM_NONE) {
        gfx_load_item_icon_to_vram(active_item, 0x8AC0u);
    }

    /* HP / MaxHP and Quest progress / target digits (tile base $9E) */
    draw_hud_two_digits_bg(0x9A02u, m->stats.hp);
    draw_hud_two_digits_bg(0x9A05u, m->stats.max_hp);
    draw_hud_two_digits_bg(0x9A25u, m->dungeon.quest_progress);
    draw_hud_two_digits_bg(0x9A28u, m->quest.quest_target);

    /* Poison ($C131 -> $96..$99 + turns at $9A2C) or active item ($C514 -> $AC..$AF) */
    if (m->combat.poison_turns > 0u) {
        face_off = 0x08u;
        *(uint8_t *)0x9A2Cu = (uint8_t)(0x9Eu + m->combat.poison_turns);
    } else {
        *(uint8_t *)0x9A2Cu = 0x00u;
    }
    if (active_item != ITEM_NONE) {
        face_off = 0x1Eu;
        *(uint8_t *)0x9A2Cu = 0x00u;
    }

    /* Avatar/status/item icon in center of HUD ($8E..$91 normal, $96..$99 poison, $AC..$AF active item).
     * Provenance: Call_000_2bc2 ($2BFA): $92..$95 is only shown during transient monster-turn ($C108 bit 0),
     * NEVER permanently on quest_complete ($C103).
     */
    {
        uint8_t base = (uint8_t)(0x8Eu + face_off);
        *(uint8_t *)0x9A0Au = base;
        *(uint8_t *)0x9A2Au = (uint8_t)(base + 1u);
        *(uint8_t *)0x9A0Bu = (uint8_t)(base + 2u);
        *(uint8_t *)0x9A2Bu = (uint8_t)(base + 3u);
    }

    /* Active buff icon ($A8..$AB at $9A0D/$9A2D/$9A0E/$9A2E) + vertical turn count ($9A0F/$9A2F) */
    if (m->combat.active_buff != 0u) {
        *(uint8_t *)0x9A0Du = 0xA8u;
        *(uint8_t *)0x9A2Du = 0xA9u;
        *(uint8_t *)0x9A0Eu = 0xAAu;
        *(uint8_t *)0x9A2Eu = 0xABu;
    } else {
        *(uint8_t *)0x9A0Du = 0x00u;
        *(uint8_t *)0x9A2Du = 0x00u;
        *(uint8_t *)0x9A0Eu = 0x00u;
        *(uint8_t *)0x9A2Eu = 0x00u;
    }
    if (m->combat.buff_turns > 0u) {
        uint8_t bt = m->combat.buff_turns;
        uint8_t tens = (uint8_t)(bt / 10u);
        uint8_t ones = (uint8_t)(bt % 10u);
        *(uint8_t *)0x9A0Fu = (tens > 0u) ? (uint8_t)(0x9Eu + tens) : 0x00u;
        *(uint8_t *)0x9A2Fu = (uint8_t)(0x9Eu + ones);
    } else {
        *(uint8_t *)0x9A0Fu = 0x00u;
        *(uint8_t *)0x9A2Fu = 0x00u;
    }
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

    for (i = 0u; i < 28u; i++) {
        g_monster_vram_base[i] = 0u;
    }
    if (m->dungeon.active_room < 1u || m->dungeon.active_room > m->dungeon.room_count) {
        return;
    }

    SWITCH_ROM(ASSET_BANK_2);
    for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
        uint8_t cid = m->combat.monsters[i].class_id;
        uint8_t cnt;
        uint16_t src_addr;
        const uint8_t *src;
        uint8_t *dst;

        if (cid < 2u || cid >= 28u || m->combat.monsters[i].room_id != m->dungeon.active_room) {
            continue;
        }
        if (g_monster_vram_base[cid] != 0u) {
            continue;
        }
        cnt = asset_bank2_data[(0x4A12u - 0x4000u) + cid];
        if (cnt == 0u || (uint16_t)next_tile + (uint16_t)cnt > 256u) {
            continue;
        }
        src_addr = read_u16_le(asset_bank2_data + (0x4A2Au - 0x4000u) + ((uint16_t)cid << 1));
        if (src_addr < 0x4000u || src_addr >= 0x8000u) {
            continue;
        }
        g_monster_vram_base[cid] = next_tile;
        dst = (uint8_t *)(0x8000u + ((uint16_t)next_tile << 4));
        src = asset_bank2_data + (src_addr - 0x4000u);
        memcpy(dst, src, (uint16_t)cnt << 4);
        next_tile = (uint8_t)(next_tile + cnt);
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

static void read_monster_metasprite_rec(uint8_t anim_idx, uint8_t part_count, uint8_t out_rec[20]) {
    uint8_t saved = CURRENT_BANK;
    uint16_t rec_addr;
    const uint8_t *src;
    uint8_t n = (uint8_t)(part_count * 5u);
    uint8_t i;

    SWITCH_ROM(ASSET_BANK_2);
    rec_addr = read_u16_le(asset_bank2_data + (0x5FB2u - 0x4000u) + ((uint16_t)anim_idx << 1));
    src = asset_bank2_data + (rec_addr - 0x4000u);
    for (i = 0u; i < n; i++) {
        out_rec[i] = src[i];
    }
    SWITCH_ROM(saved);
}

static void set_oam(uint8_t idx, uint8_t y, uint8_t x, uint8_t tile, uint8_t attr) {
    set_sprite_tile(idx, tile);
    set_sprite_prop(idx, attr);
    move_sprite(idx, x, y);
}

void dungeon_view_update_sprites(const GameModel *m) {
    const DungeonState *d = &m->dungeon;
    uint8_t py = (uint8_t)(d->player_row * 16u + 16u);
    uint8_t px = (uint8_t)(d->player_col * 16u + 8u);
    uint8_t p_tile = (uint8_t)((d->player_facing & 3u) << 2);
    uint8_t fl_tens = (uint8_t)(m->current_floor / 10u);
    uint8_t fl_ones = (uint8_t)(m->current_floor % 10u);
    uint8_t oam_idx = 6u;
    uint8_t i;

    {
        uint16_t now = sys_time;
        uint8_t dt = (uint8_t)(now - g_sprite_last_vbl);
        g_sprite_last_vbl = now;
        g_dungeon_anim_tick = (uint8_t)now;
        if (m->combat.substate == SUBSTATE_EXPLORE) {
            g_monster_anim_tick = (uint8_t)(g_monster_anim_tick + dt);
        }
    }

    /* Player 8x16 sprite pair (Provenance: Call_000_32b9 $32E5: Cloak $0A adds +0x30). */
    if (m->combat.active_buff == BUFF_CLOAK) {
        p_tile = (uint8_t)(p_tile + 0x30u);
    }
    set_oam(0u, py, px, p_tile, 0x00u);
    set_oam(1u, py, (uint8_t)(px + 8u), (uint8_t)(p_tile + 2u), 0x00u);

    /* Floor number digits on right side of bottom HUD (Provenance: Call_000_2c52). */
    if (fl_tens > 0u) {
        set_oam(2u, 0x90u, 0x90u, (uint8_t)(0x10u + (fl_tens << 1)), 0x10u);
    } else {
        move_sprite(2u, 0u, 0u);
    }
    set_oam(3u, 0x90u, 0x98u, (uint8_t)(0x10u + (fl_ones << 1)), 0x10u);

    /* Overhead Orb Scan result ($330D: $C268==7/8/9 -> $70/$74/$78) or proximity warning icon
     * Provenance: Call_000_332d ($334C): both use OBP1 (attr = 0x10).
     */
    if (m->combat.substate == SUBSTATE_POPUP && m->combat.popup_kind == POPUP_ORB_SCAN && py >= 16u) {
        uint8_t otile = 0u;
        if (m->combat.last_orb_scan_result == 7u)      otile = 0x70u;
        else if (m->combat.last_orb_scan_result == 8u) otile = 0x74u;
        else if (m->combat.last_orb_scan_result == 9u) otile = 0x78u;
        if (otile != 0u) {
            uint8_t wy = (uint8_t)(py - 16u);
            set_oam(4u, wy, px, otile, 0x10u);
            set_oam(5u, wy, (uint8_t)(px + 8u), (uint8_t)(otile + 2u), 0x10u);
        } else {
            move_sprite(4u, 0u, 0u);
            move_sprite(5u, 0u, 0u);
        }
    } else if (m->combat.substate == SUBSTATE_EXPLORE &&
               (d->warning_flags != WORLD_WARN_NONE) && py >= 16u) {
        /* Exact Bank 0 $33CC + $3407-$3412: overhead warnings ONLY appear in $C125=1 (EXPLORE)
         * with priority CRACK ($5A) > TRAP ($56) > SECRET ($42).
         */
        uint8_t wy = (uint8_t)(py - 16u);
        uint8_t wtile = 0x42u;
        if (d->warning_flags & WORLD_WARN_CRACK_AHEAD) {
            wtile = 0x5Au;
        } else if (d->warning_flags & WORLD_WARN_TRAP_FLOOR) {
            wtile = 0x56u;
        } else if (d->warning_flags & WORLD_WARN_SECRET_NEAR) {
            wtile = 0x42u;
        }
        set_oam(4u, wy, px, wtile, 0x10u);
        set_oam(5u, wy, (uint8_t)(px + 8u), (uint8_t)(wtile + 2u), 0x10u);
    } else {
        move_sprite(4u, 0u, 0u);
        move_sprite(5u, 0u, 0u);
    }

    /* Exact Bank 1 $580F-$58D4 4-corner targeting / aim reticule:
     *   - Expands to 1x1, 1x2, 2x1, or 2x2 for multi-tile monsters and Faigaa ($0E)
     *   - Top corners at (by - 8), bottom Y-flipped corners at (by + 8 or by + 24)
     *   - Blinks between tile $2C / OBP0 (0x00) and tile $2E / OBP1 (0x10)
     */
    if (m->combat.substate == SUBSTATE_TARGET_ADJ ||
        m->combat.substate == SUBSTATE_AIM_CURSOR ||
        m->combat.substate == SUBSTATE_ADJ_ITEM) {
        uint8_t row = m->combat.cursor_row;
        uint8_t col = m->combat.cursor_col;
        uint8_t fp  = 1u;
        uint8_t by, bx, dx_r, dy_b, ctile, cpal;

        if (m->combat.substate == SUBSTATE_TARGET_ADJ &&
            m->combat.target_kind == TARGET_MONSTER &&
            m->combat.target_slot < DUNGEON_MAX_MONSTERS) {
            const MonsterSlot *tms = &m->combat.monsters[m->combat.target_slot];
            if (tms->class_id >= 2u && tms->class_id < 28u) {
                row = tms->row;
                col = tms->col;
                fp  = cn_monster_footprint(tms->class_id);
            }
        } else if (m->combat.substate == SUBSTATE_AIM_CURSOR &&
                   m->combat.pending_item_id == ITEM_FAIGAA) {
            fp = 4u;
        }

        by    = (uint8_t)(row * 16u + 16u);
        bx    = (uint8_t)(col * 16u + 8u);
        dx_r  = (fp == 2u || fp == 4u) ? 24u : 8u;
        dy_b  = (fp == 3u || fp == 4u) ? 24u : 8u;
        /* Exact ASM 16-VBlank half-period reticule blink (30 Hz loop bit 3). */
        if ((g_dungeon_anim_tick & 0x10u) != 0u) {
            ctile = 0x2Eu;
            cpal  = 0x10u;
        } else {
            ctile = 0x2Cu;
            cpal  = 0x00u;
        }
        set_oam(oam_idx++, (uint8_t)(by - 8u),    bx,                    ctile, (uint8_t)(cpal | 0x00u));
        set_oam(oam_idx++, (uint8_t)(by - 8u),    (uint8_t)(bx + dx_r),  ctile, (uint8_t)(cpal | 0x20u));
        set_oam(oam_idx++, (uint8_t)(by + dy_b),  bx,                    ctile, (uint8_t)(cpal | 0x40u));
        set_oam(oam_idx++, (uint8_t)(by + dy_b),  (uint8_t)(bx + dx_r),  ctile, (uint8_t)(cpal | 0x60u));
    }

    /* Active-room monster metasprites (Port of Call_001_4bb5_DrawMonster):
     *   - Multi-tile footprints (1x1=1 part, 1x2/2x1=2 parts, 2x2=4 parts)
     *   - Lit cells use Bank 2 $5FB2 layouts + VRAM base ($B0+)
     *   - Dark cells use exact Bank 1 $4CE6 glowing-eye OAM entries ($8C/$46/$48/$4A)
     */
    if (d->active_room >= 1u && d->active_room <= d->room_count) {
        const DungeonRoom *rm = &d->rooms[d->active_room - 1u];
        for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
            const MonsterSlot *ms = &m->combat.monsters[i];
            uint8_t cid = ms->class_id;
            uint8_t base_tile, anim_idx, part_count, p;
            uint8_t rec[20];

            if (cid < 2u || cid >= 28u || ms->room_id != d->active_room) {
                continue;
            }
            base_tile  = g_monster_vram_base[cid];
            part_count = (uint8_t)(cn_monster_size_tier(cid) >> 1);
            if (part_count == 0u || part_count > 4u || (uint8_t)(oam_idx + (uint8_t)(part_count << 1)) > 40u) {
                continue;
            }
            anim_idx = (uint8_t)(ms->anim_state & 0x7Fu);
            /* Exact ASM 32-VBlank half-period monster idle toggle (30 Hz loop bit 4). */
            if ((g_monster_anim_tick & 0x20u) != 0u) {
                anim_idx = (uint8_t)(anim_idx ^ ms->anim_mask);
            }
            read_monster_metasprite_rec(anim_idx, part_count, rec);

            for (p = 0u; p < part_count; p++) {
                uint8_t cr = (uint8_t)(ms->row + rec[p * 5u + 0u]);
                uint8_t cc = (uint8_t)(ms->col + rec[p * 5u + 1u]);
                uint8_t sy = (uint8_t)(cr * 16u + 16u);
                uint8_t sx = (uint8_t)(cc * 16u + 8u);
                bool dark  = (cr < DUNGEON_ROOM_ROWS && cc < DUNGEON_ROOM_COLS &&
                              ((rm->dark_rows[cr] & (uint16_t)(1u << cc)) != 0u));
                uint8_t lt, la, rt, ra;

                if (dark) {
                    uint8_t grp = (uint8_t)((anim_idx >> 3) & 3u);
                    uint8_t rev = (uint8_t)(part_count - 1u - p);
                    const uint8_t *e;
                    if (grp == 0u)      e = DARK_EYE_OAM_0[0];
                    else if (grp == 1u) e = DARK_EYE_OAM_1[rev & 1u];
                    else if (grp == 2u) e = DARK_EYE_OAM_2[rev & 1u];
                    else                e = DARK_EYE_OAM_3[rev & 3u];
                    lt = e[0]; la = e[1]; rt = e[2]; ra = e[3];
                } else {
                    lt = (uint8_t)(base_tile + rec[p * 5u + 2u]);
                    rt = (uint8_t)(base_tile + rec[p * 5u + 3u]);
                    la = rec[p * 5u + 4u];
                    ra = la;
                }
                set_oam(oam_idx++, sy, sx, lt, la);
                set_oam(oam_idx++, sy, (uint8_t)(sx + 8u), rt, ra);
            }
        }
    }

    /* Hide any remaining OAM slots cleanly. */
    while (oam_idx < 40u) {
        move_sprite(oam_idx++, 0u, 0u);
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
    g_tile_anim_last_vbl = sys_time;
    g_tile_anim_c259 = 0u;
    g_tile_anim_c25c = 0u;
    g_tile_anim_c25d = 0u;
    gfx_load_tile_anim_buffers(mode, g_tile_anim_d700, g_tile_anim_d800);
}

/* Advance one 30 Hz tick of Call_000_20cd_UpdateTileAnimations. */
static void step_room_tile_anim_once(void) {
    uint8_t t = ++g_tile_anim_c259;

    if ((t & 1u) != 0u) {
        if ((t & 2u) != 0u) {
            uint8_t idx = (uint8_t)(((t >> 2) & 3u) << 4);
            vmemcpy((uint8_t *)0x95F0u, &g_tile_anim_d800[idx], 16u);
        }
        return;
    }

    switch (g_tile_anim_mode) {
        case 1u: {
            uint8_t off = (uint8_t)(((--g_tile_anim_c25c) & 7u) << 1);
            vmemcpy((uint8_t *)0x9310u, &g_tile_anim_d700[off], 16u);
            vmemcpy((uint8_t *)0x9320u, &g_tile_anim_d700[0x20u + off], 16u);
            break;
        }
        case 2u: {
            uint8_t off = (uint8_t)(((--g_tile_anim_c25c) & 7u) << 1);
            vmemcpy((uint8_t *)0x9290u, &g_tile_anim_d700[off], 16u);
            vmemcpy((uint8_t *)0x92A0u, &g_tile_anim_d700[0x20u + off], 16u);
            break;
        }
        case 3u: {
            uint8_t s = (uint8_t)((--g_tile_anim_c25c) & 3u);
            if (s == 1u) {
                uint8_t idx = (uint8_t)(((++g_tile_anim_c25d) & 3u) << 4);
                vmemcpy((uint8_t *)0x93F0u, &g_tile_anim_d700[idx], 16u);
            } else if (s == 0u) {
                uint8_t tmp[16];
                uint8_t k;
                vmemcpy(tmp, (uint8_t *)0x9400u, 16u);
                for (k = 0u; k < 16u; k++) {
                    tmp[k] = (uint8_t)((tmp[k] << 1) | (tmp[k] >> 7));
                }
                vmemcpy((uint8_t *)0x9400u, tmp, 16u);
            }
            break;
        }
        case 4u: {
            uint8_t s = --g_tile_anim_c25c;
            if ((s & 1u) == 0u) {
                uint8_t idx = (uint8_t)(((s >> 1) & 3u) << 4);
                vmemcpy((uint8_t *)0x93F0u, &g_tile_anim_d700[idx], 16u);
            }
            break;
        }
        case 5u: {
            uint8_t s = ++g_tile_anim_c25c;
            uint8_t idx = (uint8_t)(((s >> 1) & 7u) << 4);
            if ((s & 1u) == 0u) {
                vmemcpy((uint8_t *)0x9400u, &g_tile_anim_d700[idx], 16u);
            } else {
                vmemcpy((uint8_t *)0x9410u, &g_tile_anim_d700[0x80u + idx], 16u);
            }
            break;
        }
        case 6u:
        case 7u:
        case 8u:
        case 9u: {
            static const uint8_t PULSE_OFF[8] = {
                0x00u, 0x10u, 0x00u, 0x10u, 0x00u, 0x10u, 0x20u, 0x10u
            };
            static const uint16_t PULSE_DST[4] = {
                0x9480u, 0x9310u, 0x94F0u, 0x9500u
            };
            uint8_t off = PULSE_OFF[((++g_tile_anim_c25c) >> 2) & 7u];
            vmemcpy((uint8_t *)PULSE_DST[g_tile_anim_mode - 6u], &g_tile_anim_d700[off], 16u);
            break;
        }
        case 10u: {
            uint8_t s = ++g_tile_anim_c25c;
            uint8_t off = ((s & 8u) != 0u) ? 0x10u : 0x00u;
            if ((s & 1u) != 0u) {
                vmemcpy((uint8_t *)0x9330u, &g_tile_anim_d700[0x20u + off], 16u);
            } else {
                vmemcpy((uint8_t *)0x9320u, &g_tile_anim_d700[off], 16u);
            }
            break;
        }
        default:
            break;
    }
}

/* Port of Call_000_20cd_UpdateTileAnimations locked to true 30 Hz hardware
 * VBlank cadence (every 2 sys_time VBlanks, matching ASM $C025 split VBlank)
 * regardless of whether the main loop takes 1 or 2 VBlanks per iteration.
 */
static void step_room_tile_animations(void) {
    uint16_t now = sys_time;
    uint8_t steps = (uint8_t)((uint16_t)(now - g_tile_anim_last_vbl) >> 1);
    if (steps == 0u) {
        return;
    }
    g_tile_anim_last_vbl = (uint16_t)(g_tile_anim_last_vbl + ((uint16_t)steps << 1));
    if (steps > 4u) {
        steps = 4u;
    }
    while (steps--) {
        step_room_tile_anim_once();
    }
}

void dungeon_view_enter(const GameModel *m) {
    g_dungeon_ov_mode = DUNGEON_OV_NONE;
    g_monster_anim_tick = 0u;
    g_sprite_last_vbl = sys_time;
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    /* Exact dungeon palettes (Call_000_0e6d_SetPaletteRegistersE4D0) */
    core_set_palettes(0xE4u, 0xE4u, 0xD0u);

    load_dungeon_vram_tiles(m);
    load_active_room_monster_vram(m);
    init_room_tile_animations(m);
    draw_active_room_bg(m);
    draw_dungeon_hud(m);
    dungeon_view_update_sprites(m);

    core_lcd_on();
}

void dungeon_view_sync(GameModel *m) {
    uint8_t want_ov = tramp_overlay_mode_for(m);
    uint8_t dirty = m->dungeon.view_dirty;

    if (want_ov != DUNGEON_OV_NONE) {
        g_sprite_last_vbl = sys_time;
        g_dungeon_anim_tick = (uint8_t)g_sprite_last_vbl;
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
