/*
 * Cave Noire — High-Level English Screen Loaders (c_src/gfx_screens.c)
 *
 * Compiled into ROM Bank 14 (-Wf-bo14) alongside menu_view.c and
 * dungeon_overlay.c to relieve ROM Bank 0 pressure with zero extra bank
 * switches. Calls Bank 0 primitives in gfx_loader.c and core.c.
 *
 * Exact ASM Call_000_0e71 palette convention: BGP = B, OBP0 = B, OBP1 = C.
 */

#include <gb/gb.h>
#include <stdint.h>
#include "core.h"
#include "gfx_loader.h"
#include "title_overlay.h"
#include "gen/assets_en.h"

/* Bank 4 Quest Clear command stream table (Call_000_1cbe, $1CE3) */
static const uint16_t QC_1CBE_CMD[4] = {
    0x4012u, 0x4018u, 0x401Eu, 0x4024u
};

/* Bank 4 Quest Clear BG tilemap RLE table (Call_000_1d83, $1DA1) */
static const uint16_t QC_1D83_RLE[4] = {
    0x5952u, 0x5A17u, 0x5ABBu, 0x5B75u
};

/* Port of Call_000_1912_PrintSpaces ($1912) for Bank 6 $7C43 Quest Confirm text (Bank 14). */
static void gs_print_quest_confirm_text(uint8_t quest_type) {
    uint16_t entry_addr;
    uint16_t vram_dst;
    uint8_t hdr[3];
    uint8_t rows;
    uint16_t src_addr;

    if (quest_type < 1u || quest_type > 4u) {
        return;
    }
    entry_addr = gfx_read_bank_u16(ASSET_BANK_6, (uint16_t)(0x7C43u + ((uint16_t)quest_type << 1)));
    gfx_read_bank_bytes(ASSET_BANK_6, entry_addr, hdr, 3u);
    vram_dst = (uint16_t)hdr[0] | ((uint16_t)hdr[1] << 8);
    rows     = hdr[2];
    src_addr = (uint16_t)(entry_addr + 3u);
    while (rows--) {
        gfx_read_bank_bytes(ASSET_BANK_6, src_addr, (uint8_t *)vram_dst, 13u);
        src_addr = (uint16_t)(src_addr + 13u);
        vram_dst = (uint16_t)(vram_dst + 0x0020u);
    }
}

/* Port of Call_001_5eaa_LoopCall1BB1: loads all 31 item icons from Bank 6 $5011 into $8000+ (Bank 14). */
static void gs_load_all_item_sprite_tiles(void) {
    uint16_t dst = 0x8000u;
    uint8_t item_id;
    for (item_id = 1u; item_id < 0x20u; item_id++) {
        uint16_t rec_addr = gfx_read_bank_u16(ASSET_BANK_6, (uint16_t)(0x5011u + ((uint16_t)item_id << 1)));
        uint8_t tile_count = 0u;
        uint16_t byte_count;
        gfx_read_bank_bytes(ASSET_BANK_6, rec_addr, &tile_count, 1u);
        byte_count = (uint16_t)tile_count << 4;
        gfx_read_bank_bytes(ASSET_BANK_6, (uint16_t)(rec_addr + 1u), (uint8_t *)dst, byte_count);
        dst = (uint16_t)(dst + byte_count);
    }
}

/* Settled Cave Noire Title Screen (Call_000_1ec3 / Call_000_1f15, $C008=1, $C009=2..4).
 * Note: Bank 5 $7E4E and Bank 2 $4000/$4018 carry WRAM $C800-based shadow-map headers
 * in ASM, so we decompress/copy their payloads directly into VRAM $9800+.
 */
void gfx_load_title_banner_screen(void) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0xD0u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x4000u);
    gfx_execute_command_stream(ASSET_BANK_2, 0x4055u);
    gfx_decompress_rle_banked(ASSET_BANK_5, 0x9860u, 0x7E50u); /* $7E4E + 2B dest header */
    gfx_execute_command_stream(ASSET_BANK_5, 0x404Au);
    gfx_copy_raw_banked(ASSET_BANK_2, 0x99E3u, 0x4002u, 14u);  /* "PUSH START KEY" */
    gfx_copy_raw_banked(ASSET_BANK_2, 0x9964u, 0x401Au, 12u);  /* "©KONAMI 1991" */
    core_lcd_on();
    title_overlay_apply(0x9800u);
}

/* Guild Menu (Bank1_6487 -> Call_000_1c7f_LoadVramGraphics) */
void gfx_load_guild_screen(void) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0x64u);
    gfx_decompress_rle_banked(ASSET_BANK_6, 0x8000u, 0x45C4u);
    gfx_execute_command_stream(ASSET_BANK_4, 0x6E1Cu);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_4, 0x760Fu);
    core_lcd_on();
#ifdef CAVE_NOIRE_ENHANCED
    enh_apply_guild_overlay();
#endif
}

/* Config Submenu (Bank1_67B0 -> Call_000_1c49_LoadScreenData) */
void gfx_load_config_menu_screen(void) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0x90u);
    gfx_decompress_rle_banked(ASSET_BANK_6, 0x8000u, 0x45C4u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x4AAEu);
    gfx_execute_command_stream(ASSET_BANK_4, 0x77E3u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_4, 0x78B6u);
    core_lcd_on();
}

/* Guild Stats Overlay (Bank1_7812 -> Call_000_1a9a_ExecuteCommandStreamSequence) */
void gfx_load_guild_stats_screen(void) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0xD0u);
    gfx_execute_command_stream(ASSET_BANK_5, 0x6DD7u);
    gfx_execute_command_stream(ASSET_BANK_5, 0x4018u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_5, 0x6ED0u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x400Bu);
}

/* Quest / Level Select Map (Bank1_5F7D -> Call_000_1bc5).
 * Note: ASM Call_000_1bc5 preserves VRAM from Guild (including tile $7F byte 15
 * at $97FF = 0x8F), which carries through to Quest Confirm (Call_000_1bd7).
 */
void gfx_load_quest_select_screen(void) {
    core_lcd_off();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0xD0u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x67DDu);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_6, 0x6E93u);
    core_lcd_on();
}

/* Quest Confirmation Scroll + Mission Text (Bank1_60FB -> Call_000_1bd7).
 * Note: ASM Call_000_1bd7 intentionally does NOT clear VRAM between Quest Select
 * and Quest Confirm; Bank 6 $701A decompresses 2,047 bytes ($9000..$97FE),
 * preserving tile $7F byte 15 ($97FF = 0x8F) from Quest Select.
 */
void gfx_load_quest_confirm_screen_for(uint8_t quest_type) {
    core_lcd_off();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0xD0u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x7005u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_6, 0x7B4Cu);
    gs_print_quest_confirm_text(quest_type);
    core_lcd_on();
}

/* Name Entry Grid with 8x16 English Font (Bank1_6231 -> Call_000_1bf5) */
void gfx_load_name_entry_screen(void) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0x40u);
    gfx_copy_raw_banked(ASSET_BANK_5, 0x8600u, 0x5CF0u, 0x0100u);
    gfx_copy_raw_banked(ASSET_BANK_5, 0x8700u, 0x5F70u, 0x0100u);
    gfx_execute_command_stream(ASSET_BANK_2, 0x4491u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_2, 0x4933u);
    core_lcd_on();
}

/* Character Sheet (Call_001_5d75 -> Call_000_1b5d_LoadVariantGraphics) */
void gfx_load_character_sheet_screen(uint8_t avatar) {
    core_lcd_off();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0xD0u);
    gfx_copy_raw_banked(
        ASSET_BANK_5,
        0x8700u,
        (avatar == 0u) ? 0x5CF0u : 0x5F70u,
        0x0100u
    );
    gfx_execute_command_stream(ASSET_BANK_2, 0x44A0u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x5D91u);
    gfx_execute_command_stream(ASSET_BANK_6, (avatar == 0u) ? 0x5DA6u : 0x5DACu);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_6, 0x668Cu);
    core_lcd_on();
}

/* Item Loadout Screen (Bank1_5E88 -> Call_000_1b9f + item sprite tiles) */
void gfx_load_item_loadout_screen(void) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0x64u);
    gfx_execute_command_stream(ASSET_BANK_5, 0x6673u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_5, 0x6A38u);
    gs_load_all_item_sprite_tiles();
    core_lcd_on();
}

/* Dungeon Item Menu BG (Bank1_4DBF -> Call_000_1abb + Call_000_1ac7).
 * Caller keeps LCD off to load slot icons & BG indices, then calls core_lcd_on().
 */
void gfx_load_dungeon_item_menu_bg(void) {
    core_lcd_off();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0xD0u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x4A94u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_6, 0x4D97u);
}

/* Dungeon Pause Menu BG (Bank1_650F -> Call_000_1c22_LoadTilePatterns). */
void gfx_load_pause_menu_bg(void) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0xD0u);
    gfx_decompress_rle_banked(ASSET_BANK_6, 0x8000u, 0x45C4u);
    gfx_decompress_rle_banked(ASSET_BANK_6, 0x8040u, 0x448Eu);
    gfx_execute_command_stream(ASSET_BANK_5, 0x6170u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_5, 0x6534u);
    core_lcd_on();
#ifdef CAVE_NOIRE_ENHANCED
    enh_apply_pause_overlay();
#endif
}

/* Gold Pickup Popup BG (Jump_001_5003 -> Call_000_1af2). */
void gfx_load_pickup_gold_bg(void) {
    core_lcd_off();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0xD0u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x4AD7u);
    gfx_load_item_icon_to_vram(0x10u, 0x9100u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_6, 0x5B96u);
    core_lcd_on();
}

/* Item Pickup Popup BG (Bank1_503F -> Call_000_1b16). */
void gfx_load_pickup_item_bg(uint8_t item_id) {
    core_lcd_off();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0x64u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x4AD7u);
    gfx_load_item_icon_to_vram(item_id, 0x9100u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x4AAEu);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_6, 0x5CABu);
    core_lcd_on();
}

/* Floor Map / Orb Scan Popup BG (Call_001_661e -> Call_000_1c6d).
 * Caller draws centered metatile grid with LCD off, then calls core_lcd_on().
 */
void gfx_load_floor_map_bg(void) {
    core_lcd_off();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0xD0u);
    gfx_execute_command_stream(ASSET_BANK_5, 0x6B86u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_5, 0x6D2Fu);
}

static void draw_qc_2x2_tile(uint16_t addr, uint8_t tl, uint8_t tr, uint8_t bl, uint8_t br) {
    uint8_t *bg0 = (uint8_t *)addr;
    uint8_t *bg1 = bg0 + 32;
    bg0[0] = tl;
    bg0[1] = tr;
    bg1[0] = bl;
    bg1[1] = br;
}

/* Settled Quest Clear Screen (Bank1_6AFC + Bank1_6B95 $C008=9, $C009=4):
 * Calls exact Call_000_1cbe, Call_000_1ceb, Call_000_1d83, draws centered player
 * name at $9845 (Bank 3 DrawPlayerNameAndHudOam), and populates settled Q2 gold
 * bags/coins ($9920/$9960) and Q3 orbs ($9940).
 */
void gfx_load_quest_clear_screen(
    uint8_t quest_type,
    uint8_t avatar,
    const uint8_t *name,
    uint8_t progress
) {
    uint8_t qidx = (quest_type >= 1u && quest_type <= 4u) ? (uint8_t)(quest_type - 1u) : 0u;
    uint8_t trailing = 0u;
    uint8_t pad, count, i;

    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0xE0u);

    /* Call_000_1cbe */
    gfx_decompress_rle_banked(ASSET_BANK_6, 0x8000u, 0x448Eu);
    gfx_execute_command_stream(ASSET_BANK_4, 0x400Cu);
    gfx_execute_command_stream(ASSET_BANK_4, QC_1CBE_CMD[qidx]);

    /* Call_000_1ceb */
    if (qidx == 0u) {
        gfx_execute_command_stream(ASSET_BANK_4, (avatar == 0u) ? 0x4036u : 0x403Cu);
    } else if (qidx == 1u) {
        gfx_execute_command_stream(ASSET_BANK_4, (avatar == 0u) ? 0x404Du : 0x4053u);
        gfx_execute_command_stream(ASSET_BANK_4, 0x4042u);
    } else if (qidx == 2u) {
        gfx_execute_command_stream(ASSET_BANK_4, (avatar == 0u) ? 0x405Fu : 0x4065u);
        gfx_execute_command_stream(ASSET_BANK_4, 0x4059u);
        gfx_load_item_icon_to_vram(0x07u, 0x9700u); /* ITEM_ORB */
    } else {
        gfx_execute_command_stream(ASSET_BANK_4, (avatar == 0u) ? 0x406Bu : 0x4071u);
        gfx_execute_command_stream(ASSET_BANK_5, 0x4044u);
    }

    /* Call_000_1d83 */
    gfx_execute_command_stream(ASSET_BANK_2, 0x44A0u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_4, QC_1D83_RLE[qidx]);

    /* Centered 8x16 player name at $9845 (Bank 3 DrawPlayerNameAndHudOam) */
    if (name != 0) {
        for (i = 8u; i > 0u; i--) {
            if (name[i - 1u] != 0x3Au) {
                break;
            }
            trailing++;
        }
        pad = (uint8_t)(trailing >> 1);
        count = (uint8_t)(8u - pad);
        for (i = 0u; i < count; i++) {
            uint8_t ch = name[i];
            uint8_t top = (ch == 0x3Au) ? 0x00u : (uint8_t)(0x80u + (ch << 1));
            uint8_t bot = (top == 0x00u) ? 0x00u : (uint8_t)(top + 1u);
            uint8_t *dst = (uint8_t *)(0x9845u + (uint16_t)pad + (uint16_t)i);
            dst[0] = top;
            dst[32] = bot;
        }
    }

    /* Settled Q2 gold bags ($9920) & coins ($9960), and Q3 orbs ($9940) */
    if (qidx == 1u) {
        uint8_t tens = (uint8_t)(progress / 10u);
        uint8_t ones = (uint8_t)(progress % 10u);
        if (tens > 9u) tens = 9u;
        for (i = 0u; i < tens; i++) {
            draw_qc_2x2_tile(
                (uint16_t)(0x9920u + (uint16_t)(10u - tens) + ((uint16_t)i << 1)),
                0x70u, 0x72u, 0x71u, 0x73u
            );
        }
        for (i = 0u; i < ones; i++) {
            draw_qc_2x2_tile(
                (uint16_t)(0x9960u + (uint16_t)(10u - ones) + ((uint16_t)i << 1)),
                0x76u, 0x78u, 0x77u, 0x79u
            );
        }
    } else if (qidx == 2u) {
        uint8_t n = (progress > 9u) ? 9u : progress;
        for (i = 0u; i < n; i++) {
            draw_qc_2x2_tile(
                (uint16_t)(0x9940u + (uint16_t)(9u - n) + ((uint16_t)i << 1)),
                0x70u, 0x72u, 0x71u, 0x73u
            );
        }
    }

    core_lcd_on();
}

/* Game Over / Retry Screen (Bank1_70AE -> Call_000_1dde). */
void gfx_load_game_over_screen(uint8_t avatar) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0x64u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_5, 0x7E98u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x7D0Fu);
    if (avatar != 0u) {
        gfx_execute_command_stream(ASSET_BANK_6, 0x7D15u);
    }
    core_lcd_on();
}
