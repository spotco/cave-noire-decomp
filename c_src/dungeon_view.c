/*
 * Cave Noire — GBDK Hardware View Layer for Dungeons (c_src/dungeon_view.c)
 *
 * Renders the active dungeon room (8x10 cells as 2x2 metatiles), darkness /
 * fog-of-war mask, bottom 2-row HUD bar, and player spawn sprite using
 * Konami's original Bank 2/5/6 graphics tables.
 *
 * Lives in ROM Bank 0 so it can safely SWITCH_ROM() into asset Banks 2-6.
 */

#include <gb/gb.h>
#include <stdint.h>
#include "core.h"
#include "gfx_loader.h"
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

bool dungeon_view_generate_floor(GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    bool ok;
    SWITCH_ROM(CODE_BANK_DUNGEON);
    ok = dungeon_generate_floor(m, &GB_ROM_SOURCE);
    SWITCH_ROM(saved);
    return ok;
}

bool dungeon_view_try_enter_floor(GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    bool ok;
    SWITCH_ROM(CODE_BANK_DUNGEON);
    ok = dungeon_try_enter_floor(m, &GB_ROM_SOURCE);
    if (ok) {
        world_on_floor_entered(m);
    }
    SWITCH_ROM(saved);
    return ok;
}

WorldEvent dungeon_view_step_world(GameModel *m, uint8_t pressed_input) {
    uint8_t saved = CURRENT_BANK;
    WorldEvent ev;
    SWITCH_ROM(CODE_BANK_DUNGEON);
    ev = world_step(m, pressed_input, &GB_ROM_SOURCE);
    SWITCH_ROM(saved);
    return ev;
}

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

    /* Player 8x16 sprite pair (Provenance: Call_000_32b9: facing * 4, +2). */
    set_oam(0u, py, px, p_tile, 0x00u);
    set_oam(1u, py, (uint8_t)(px + 8u), (uint8_t)(p_tile + 2u), 0x00u);

    /* Floor number digits on right side of bottom HUD (Provenance: Call_000_2c52). */
    if (fl_tens > 0u) {
        set_oam(2u, 0x90u, 0x90u, (uint8_t)(0x10u + (fl_tens << 1)), 0x10u);
    } else {
        move_sprite(2u, 0u, 0u);
    }
    set_oam(3u, 0x90u, 0x98u, (uint8_t)(0x10u + (fl_ones << 1)), 0x10u);

    /* Overhead proximity warning icon ('?' = $42, '!!' = $5A, trap = $56). */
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
