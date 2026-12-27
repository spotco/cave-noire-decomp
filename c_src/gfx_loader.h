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

/* High-level English screen loaders ported from Bank 0 / Bank 1 */
void gfx_load_title_banner_screen(void);
void gfx_load_guild_screen(void);
void gfx_load_quest_select_screen(void);
void gfx_load_quest_confirm_screen_for(uint8_t quest_type);
void gfx_load_name_entry_screen(void);
void gfx_load_character_sheet_screen(uint8_t avatar);
void gfx_load_item_loadout_screen(void);

#endif /* CAVE_NOIRE_GFX_LOADER_H */
