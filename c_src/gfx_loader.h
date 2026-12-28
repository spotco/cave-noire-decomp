#ifndef CAVE_NOIRE_GFX_LOADER_H
#define CAVE_NOIRE_GFX_LOADER_H

#include <stdint.h>

/* Core Konami graphics primitives ported from Bank 0 ($16F9-$1928) */
void gfx_decompress_rle(uint8_t *dst, const uint8_t *src);
void gfx_decompress_rle_with_dest(const uint8_t *src);
void gfx_decode_tile_data_by_mode(uint8_t mode, uint8_t *dst, const uint8_t *src, uint16_t tile_count);
void gfx_remap_tile_palette(uint8_t *dst, uint16_t tile_count, uint8_t remap);
void gfx_execute_command_stream(uint8_t bank, uint16_t gb_addr);

/* Bank-switched helpers reading Cave Noire's exported EN asset banks */
void gfx_decompress_rle_banked(uint8_t bank, uint16_t dst_vram, uint16_t src_gb_addr);
void gfx_decompress_rle_with_dest_banked(uint8_t bank, uint16_t src_gb_addr);
void gfx_copy_raw_banked(uint8_t bank, uint16_t dst_vram, uint16_t src_gb_addr, uint16_t len);
void gfx_print_quest_confirm_text(uint8_t quest_type);
void gfx_load_all_item_sprite_tiles(void);
void gfx_load_item_icon_to_vram(uint8_t item_id, uint16_t dst_vram);
void gfx_read_item_name_chars(uint8_t item_id, uint8_t out_chars[8]);
void gfx_read_bank1_sprite_text_oam(uint8_t out[68]);
void gfx_read_bank_bytes(uint8_t bank, uint16_t gb_addr, uint8_t *out, uint16_t len);
uint16_t gfx_read_bank_u16(uint8_t bank, uint16_t gb_addr);
void gfx_load_tile_anim_buffers(uint8_t anim_mode, uint8_t d700_buf[256], uint8_t d800_buf[64]);

/* High-level English screen loaders (compiled in ROM Bank 14: gfx_screens.c) */
void gfx_load_title_banner_screen(void);
void gfx_load_guild_screen(void);
void gfx_load_config_menu_screen(void);
void gfx_load_guild_stats_screen(void);
void gfx_load_quest_select_screen(void);
void gfx_load_quest_confirm_screen_for(uint8_t quest_type);
void gfx_load_name_entry_screen(void);
void gfx_load_character_sheet_screen(uint8_t avatar);
void gfx_load_item_loadout_screen(void);
void gfx_load_dungeon_item_menu_bg(void);
void gfx_load_pause_menu_bg(void);
void gfx_load_pickup_gold_bg(void);
void gfx_load_pickup_item_bg(uint8_t item_id);
void gfx_load_floor_map_bg(void);
void gfx_load_quest_clear_screen(
    uint8_t quest_type,
    uint8_t avatar,
    const uint8_t *name,
    uint8_t progress
);
void gfx_load_game_over_screen(uint8_t avatar);

#endif /* CAVE_NOIRE_GFX_LOADER_H */
