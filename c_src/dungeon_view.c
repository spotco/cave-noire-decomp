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
#include "core.h"
#include "gfx_loader.h"
#include "menu_logic.h"
#include "sram_io.h"
#include "dungeon_view.h"
#include "gen/assets_en.h"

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
    hud_rle_addr = read_u16_le(asset_bank5_data + (0x4054u - 0x4000u) + ((uint16_t)quest << 1));
    spr_cmd_addr = read_u16_le(asset_bank5_data + (0x5CC0u - 0x4000u) + ((uint16_t)avatar << 1));
    SWITCH_ROM(saved);

    gfx_decompress_rle_banked(ASSET_BANK_5, 0x8800u, hud_rle_addr);

    /* Theme-specific dungeon wall/floor/terrain tileset (Bank 5 $4000/$4006/$400C/$4012) */
    gfx_execute_command_stream(ASSET_BANK_5, THEME_CMD_STREAM[theme]);

    /* Player sprite tiles (Bank 5 $5CC0 + avatar*2 -> $8000+) */
    gfx_execute_command_stream(ASSET_BANK_5, spr_cmd_addr);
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
                    uint8_t ov   = (slot < DUNGEON_MAX_OVERLAYS) ? d->overlay_item[slot] : 0u;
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

/* Port of Call_000_2ae6_DrawHud (bottom 2 rows $9A00-$9A3F). */
static void draw_dungeon_hud(const GameModel *m) {
    uint8_t *hud = (uint8_t *)0x9A00u;
    uint8_t i;

    for (i = 0; i < 64u; i++) {
        hud[i] = 0x00u;
    }
    write_bank2_data_blocks(0x4027u);

    /* HP / MaxHP and Quest progress / target digits (tile base $9E) */
    draw_hud_two_digits_bg(0x9A02u, m->stats.hp);
    draw_hud_two_digits_bg(0x9A05u, m->stats.max_hp);
    draw_hud_two_digits_bg(0x9A25u, m->dungeon.quest_progress);
    draw_hud_two_digits_bg(0x9A28u, m->quest.quest_target);

    /* Avatar face icon in center of HUD ($8E..$91, or $92..$95 if exit open) */
    {
        uint8_t base = m->dungeon.quest_complete ? 0x92u : 0x8Eu;
        *(uint8_t *)0x9A0Au = base;
        *(uint8_t *)0x9A2Au = (uint8_t)(base + 1u);
        *(uint8_t *)0x9A0Bu = (uint8_t)(base + 2u);
        *(uint8_t *)0x9A2Bu = (uint8_t)(base + 3u);
    }

    /* Active buff turns indicator on right of HUD when buffed ($C14C) */
    if (m->combat.buff_turns > 0u) {
        draw_hud_two_digits_bg(0x9A0Eu, m->combat.buff_turns);
    }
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

    /* Player 8x16 sprite pair (Provenance: Call_000_32b9; blinks when cloaked $0A). */
    if (m->combat.active_buff == BUFF_CLOAK && (m->ui.frame_ticks & 4u) != 0u) {
        move_sprite(0u, 0u, 0u);
        move_sprite(1u, 0u, 0u);
    } else {
        set_oam(0u, py, px, p_tile, 0x00u);
        set_oam(1u, py, (uint8_t)(px + 8u), (uint8_t)(p_tile + 2u), 0x00u);
    }

    /* Floor number digits on right side of bottom HUD (Provenance: Call_000_2c52). */
    if (fl_tens > 0u) {
        set_oam(2u, 0x90u, 0x90u, (uint8_t)(0x10u + (fl_tens << 1)), 0x10u);
    } else {
        move_sprite(2u, 0u, 0u);
    }
    set_oam(3u, 0x90u, 0x98u, (uint8_t)(0x10u + (fl_ones << 1)), 0x10u);

    /* Overhead proximity / poison warning icon ('?'=$42, '!!'=$5A, trap=$56). */
    if ((d->warning_flags != WORLD_WARN_NONE) && py >= 16u) {
        uint8_t wy = (uint8_t)(py - 16u);
        uint8_t wtile = 0x42u;
        if (d->warning_flags & WORLD_WARN_CRACK_AHEAD) {
            wtile = 0x5Au;
        } else if (d->warning_flags & WORLD_WARN_SECRET_NEAR) {
            wtile = 0x42u;
        } else if (d->warning_flags & WORLD_WARN_TRAP_FLOOR) {
            wtile = 0x56u;
        }
        set_oam(4u, wy, px, wtile, 0x00u);
        set_oam(5u, wy, (uint8_t)(px + 8u), (uint8_t)(wtile + 2u), 0x00u);
    } else {
        move_sprite(4u, 0u, 0u);
        move_sprite(5u, 0u, 0u);
    }

    /* Targeting / aim cursor blinking corner bracket (tiles $2C/$2E, Bank 0 $3BA0). */
    if ((m->combat.substate == SUBSTATE_TARGET_ADJ ||
         m->combat.substate == SUBSTATE_AIM_CURSOR ||
         m->combat.substate == SUBSTATE_ADJ_ITEM) &&
        oam_idx + 2u <= 40u) {
        uint8_t cy = (uint8_t)(m->combat.cursor_row * 16u + 16u);
        uint8_t cx = (uint8_t)(m->combat.cursor_col * 16u + 8u);
        uint8_t ctile = ((m->ui.frame_ticks & 8u) != 0u) ? 0x2Eu : 0x2Cu;
        set_oam(oam_idx++, cy, cx, ctile, 0x00u);
        set_oam(oam_idx++, cy, (uint8_t)(cx + 8u), ctile, 0x20u);
    }

    /* Active-room monster sprites (OAM slots up to 40). */
    if (d->active_room >= 1u && d->active_room <= d->room_count) {
        const DungeonRoom *rm = &d->rooms[d->active_room - 1u];
        for (i = 0u; i < DUNGEON_MAX_MONSTERS && oam_idx + 2u <= 40u; i++) {
            const MonsterSlot *ms = &m->combat.monsters[i];
            if (ms->class_id == 0u || ms->room_id != d->active_room) {
                continue;
            }
            {
                uint8_t my = (uint8_t)(ms->row * 16u + 16u);
                uint8_t mx = (uint8_t)(ms->col * 16u + 8u);
                bool dark = ((rm->dark_rows[ms->row] & (uint16_t)(1u << ms->col)) != 0u);
                /* Dark-tile monster shows glowing-eyes tile ($46/$48); lit shows distinct marker */
                uint8_t mtile = dark ? 0x46u : 0x30u;
                set_oam(oam_idx++, my, mx, mtile, 0x10u);
                set_oam(oam_idx++, my, (uint8_t)(mx + 8u), (uint8_t)(mtile + 2u), 0x10u);
            }
        }
    }

    /* Hide any remaining OAM slots cleanly. */
    while (oam_idx < 40u) {
        move_sprite(oam_idx++, 0u, 0u);
    }
}

void dungeon_view_enter(const GameModel *m) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    /* Exact dungeon palettes (Call_000_0e6d_SetPaletteRegistersE4D0) */
    core_set_palettes(0xE4u, 0xE4u, 0xD0u);

    load_dungeon_vram_tiles(m);
    draw_active_room_bg(m);
    draw_dungeon_hud(m);
    dungeon_view_update_sprites(m);

    core_lcd_on();
}

void dungeon_view_sync(GameModel *m) {
    uint8_t dirty = m->dungeon.view_dirty;
    if ((dirty & VIEW_DIRTY_FLOOR) != 0u) {
        dungeon_view_enter(m);
    } else if ((dirty & (VIEW_DIRTY_ROOM | VIEW_DIRTY_HUD)) != 0u) {
        core_lcd_off();
        if ((dirty & VIEW_DIRTY_ROOM) != 0u) {
            draw_active_room_bg(m);
        }
        if ((dirty & VIEW_DIRTY_HUD) != 0u) {
            draw_dungeon_hud(m);
        }
        dungeon_view_update_sprites(m);
        core_lcd_on();
    } else {
        dungeon_view_update_sprites(m);
    }
    m->dungeon.view_dirty = VIEW_DIRTY_NONE;
}
