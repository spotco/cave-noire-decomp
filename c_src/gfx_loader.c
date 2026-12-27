/*
 * Cave Noire — RLE Decompressor & Command-Stream Graphics Loader (ROM Bank 0)
 *
 * Faithful C port of Konami's Bank 0 graphics engine:
 *   - Call_000_16f9_ExecuteCommandStream
 *   - Call_000_174c_DecompressIndexedData
 *   - Call_000_175e_ResolveRecordPointer
 *   - Call_000_178a_ConditionalCallAtHlAndAdvance
 *   - Call_000_1795_DecodeTileDataByMode
 *   - Call_000_183d_ShiftBitsThroughBytePairs
 *   - Call_000_188e_LoadWordFromDEAndIncrement
 *   - Call_000_1894_DecompressRle
 *
 * Lives in ROM Bank 0 so it can freely SWITCH_ROM() into asset Banks 2-6.
 */

#include <gb/gb.h>
#include <stdint.h>
#include "core.h"
#include "gfx_loader.h"
#include "gen/assets_en.h"

static const uint8_t *bank_base_ptr(uint8_t bank) {
    switch (bank) {
        case ASSET_BANK_2: return asset_bank2_data;
        case ASSET_BANK_3: return asset_bank3_data;
        case ASSET_BANK_4: return asset_bank4_data;
        case ASSET_BANK_5: return asset_bank5_data;
        case ASSET_BANK_6: return asset_bank6_data;
        default:           return asset_bank4_data;
    }
}

static uint16_t read_u16_le(const uint8_t *p) {
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static uint8_t reverse_bits(uint8_t b) {
    uint8_t out = 0;
    uint8_t i;
    for (i = 0; i < 8u; i++) {
        out = (uint8_t)((out << 1) | (b & 1u));
        b >>= 1;
    }
    return out;
}

/* Port of Call_000_1894_DecompressRle ($1894-$1911).
 *
 * Stream control bytes:
 *   0x00       : end of stream
 *   0x01..0x7F : repeat next byte `ctrl` times
 *   0x81..0xFF : copy `(ctrl & 0x7F)` literal bytes
 *   0x80       : extended sub-command:
 *                  c2 == 0x00       -> end of stream
 *                  0x01..0x7F       -> incrementing run: write val, val+1, ... (`c2` bytes)
 *                  0x81..0xFF       -> 1bpp-to-2bpp plane expansion (`mode = c2 & 0x7F`, `cnt = *src++`)
 */
void gfx_decompress_rle(uint8_t *dst, const uint8_t *src) {
    for (;;) {
        uint8_t ctrl = *src++;
        if (ctrl == 0x00u) {
            return;
        }
        if ((ctrl & 0x80u) == 0u) {
            uint8_t val = *src++;
            while (ctrl--) {
                *dst++ = val;
            }
        } else if (ctrl == 0x80u) {
            uint8_t c2 = *src++;
            if (c2 == 0x00u) {
                return;
            }
            if ((c2 & 0x80u) == 0u) {
                uint8_t val = *src++;
                while (c2--) {
                    *dst++ = val++;
                }
            } else {
                uint8_t mode = (uint8_t)(c2 & 0x7Fu);
                uint8_t cnt = *src++;
                while (cnt--) {
                    uint8_t v = *src++;
                    uint8_t other;
                    if (mode == 3u) {
                        other = v;
                    } else if (mode == 6u) {
                        other = (uint8_t)~v;
                    } else if (mode & 4u) {
                        other = 0xFFu;
                    } else {
                        other = 0x00u;
                    }
                    if (mode & 1u) {
                        *dst++ = v;
                        *dst++ = other;
                    } else {
                        *dst++ = other;
                        *dst++ = v;
                    }
                }
            }
        } else {
            uint8_t cnt = (uint8_t)(ctrl & 0x7Fu);
            while (cnt--) {
                *dst++ = *src++;
            }
        }
    }
}

/* Port of Call_000_188e_LoadWordFromDEAndIncrement ($188E). */
void gfx_decompress_rle_with_dest(const uint8_t *src) {
    uint16_t dest_addr = read_u16_le(src);
    gfx_decompress_rle((uint8_t *)dest_addr, src + 2);
}

/* Port of Call_000_1795_DecodeTileDataByMode ($1795-$182D).
 *   mode 0 (or >3): raw copy
 *   mode 1        : vertical flip (8 rows x 2 bytes per tile)
 *   mode 2        : horizontal flip (bit-reverse each byte)
 *   mode 3        : vertical + horizontal flip
 */
void gfx_decode_tile_data_by_mode(uint8_t mode, uint8_t *dst, const uint8_t *src, uint16_t tile_count) {
    if (mode == 1u) {
        while (tile_count--) {
            uint8_t r;
            for (r = 0; r < 4u; r++) {
                uint8_t a0 = src[r * 2u];
                uint8_t a1 = src[r * 2u + 1u];
                uint8_t b0 = src[(7u - r) * 2u];
                uint8_t b1 = src[(7u - r) * 2u + 1u];
                dst[r * 2u] = b0;
                dst[r * 2u + 1u] = b1;
                dst[(7u - r) * 2u] = a0;
                dst[(7u - r) * 2u + 1u] = a1;
            }
            src += 16;
            dst += 16;
        }
    } else if (mode == 2u) {
        uint16_t n = tile_count << 4;
        while (n--) {
            *dst++ = reverse_bits(*src++);
        }
    } else if (mode == 3u) {
        while (tile_count--) {
            uint8_t r;
            for (r = 0; r < 4u; r++) {
                uint8_t a0 = reverse_bits(src[r * 2u]);
                uint8_t a1 = reverse_bits(src[r * 2u + 1u]);
                uint8_t b0 = reverse_bits(src[(7u - r) * 2u]);
                uint8_t b1 = reverse_bits(src[(7u - r) * 2u + 1u]);
                dst[r * 2u] = b0;
                dst[r * 2u + 1u] = b1;
                dst[(7u - r) * 2u] = a0;
                dst[(7u - r) * 2u + 1u] = a1;
            }
            src += 16;
            dst += 16;
        }
    } else {
        uint16_t n = tile_count << 4;
        while (n--) {
            *dst++ = *src++;
        }
    }
}

/* Port of Call_000_183d_ShiftBitsThroughBytePairs ($183D-$188C).
 * Remaps each 2bpp pixel color c (0..3) in-place using 2-bit slots in `remap`:
 *   c=0 -> (remap >> 6) & 3
 *   c=1 -> (remap >> 4) & 3
 *   c=2 -> (remap >> 2) & 3
 *   c=3 -> (remap >> 0) & 3
 */
void gfx_remap_tile_palette(uint8_t *dst, uint16_t tile_count, uint8_t remap) {
    uint16_t pairs = tile_count << 3; /* 8 byte-pairs per 16-byte tile */
    while (pairs--) {
        uint8_t lo = dst[0];
        uint8_t hi = dst[1];
        uint8_t new_lo = 0;
        uint8_t new_hi = 0;
        uint8_t bit;
        for (bit = 0; bit < 8u; bit++) {
            uint8_t c = (uint8_t)((lo & 1u) | ((hi & 1u) << 1));
            uint8_t mapped = (uint8_t)((remap >> ((3u - c) * 2u)) & 3u);
            new_lo = (uint8_t)((new_lo >> 1) | ((mapped & 1u) << 7));
            new_hi = (uint8_t)((new_hi >> 1) | ((mapped & 2u) << 6));
            lo >>= 1;
            hi >>= 1;
        }
        dst[0] = new_lo;
        dst[1] = new_hi;
        dst += 2;
    }
}

/* Port of Call_000_16f9_ExecuteCommandStream ($16F9-$1794). */
void gfx_execute_command_stream(uint8_t bank, uint16_t gb_addr) {
    const uint8_t *base = bank_base_ptr(bank);
    const uint8_t *p = base + (gb_addr - 0x4000u);
    uint8_t saved_bank = CURRENT_BANK;

    SWITCH_ROM(bank);
    for (;;) {
        uint8_t op = *p++;
        if (op == 1u) {
            uint16_t src_addr = read_u16_le(p);
            uint16_t tile_idx = read_u16_le(p + 2);
            uint16_t vram_dst = (uint16_t)((tile_idx << 4) + 0x7800u);
            p += 4;
            gfx_decompress_rle((uint8_t *)vram_dst, base + (src_addr - 0x4000u));
        } else if (op == 2u) {
            uint16_t dst_tile_idx = read_u16_le(p);
            uint16_t dst_vram = (uint16_t)((dst_tile_idx << 4) + 0x7800u);
            uint8_t tile_count = p[2];
            uint8_t b0 = p[3];
            uint8_t b1 = p[4];
            uint8_t hi_nib = (uint8_t)(b1 >> 4);
            p += 5;
            if (hi_nib != 0u) {
                uint16_t src_tile_idx = (uint16_t)(((uint16_t)(b1 & 0x01u) << 8) | b0);
                uint16_t src_vram = (uint16_t)((src_tile_idx << 4) + 0x7800u);
                gfx_decode_tile_data_by_mode(
                    (uint8_t)(hi_nib >> 1),
                    (uint8_t *)dst_vram,
                    (const uint8_t *)src_vram,
                    (uint16_t)tile_count
                );
            }
            if (hi_nib & 1u) {
                uint8_t remap = *p++;
                gfx_remap_tile_palette((uint8_t *)dst_vram, (uint16_t)tile_count, remap);
            }
        } else if (op == 3u) {
            uint16_t src_addr = read_u16_le(p);
            uint16_t dst_tile_idx = read_u16_le(p + 2);
            uint16_t dst_vram = (uint16_t)((dst_tile_idx << 4) + 0x7800u);
            uint8_t tile_count = p[4];
            p += 5;
            gfx_decode_tile_data_by_mode(
                0u,
                (uint8_t *)dst_vram,
                base + (src_addr - 0x4000u),
                (uint16_t)tile_count
            );
        } else {
            break;
        }
    }
    SWITCH_ROM(saved_bank);
}

void gfx_decompress_rle_banked(uint8_t bank, uint16_t dst_vram, uint16_t src_gb_addr) {
    uint8_t saved_bank = CURRENT_BANK;
    SWITCH_ROM(bank);
    gfx_decompress_rle((uint8_t *)dst_vram, bank_base_ptr(bank) + (src_gb_addr - 0x4000u));
    SWITCH_ROM(saved_bank);
}

void gfx_decompress_rle_with_dest_banked(uint8_t bank, uint16_t src_gb_addr) {
    uint8_t saved_bank = CURRENT_BANK;
    SWITCH_ROM(bank);
    gfx_decompress_rle_with_dest(bank_base_ptr(bank) + (src_gb_addr - 0x4000u));
    SWITCH_ROM(saved_bank);
}

void gfx_copy_raw_banked(uint8_t bank, uint16_t dst_vram, uint16_t src_gb_addr, uint16_t len) {
    uint8_t saved_bank = CURRENT_BANK;
    const uint8_t *src;
    uint8_t *dst = (uint8_t *)dst_vram;
    SWITCH_ROM(bank);
    src = bank_base_ptr(bank) + (src_gb_addr - 0x4000u);
    while (len--) {
        *dst++ = *src++;
    }
    SWITCH_ROM(saved_bank);
}

/* Port of Call_000_1912_PrintSpaces ($1912) for Bank 6 $7C43 Quest Confirm text.
 * Bank 6 $7C43 + quest_type * 2 -> pointer to [vram_dst (2B), rows (1B), rows * 13B].
 */
void gfx_print_quest_confirm_text(uint8_t quest_type) {
    uint8_t saved_bank = CURRENT_BANK;
    const uint8_t *base = asset_bank6_data;
    uint16_t ptr_off;
    uint16_t entry_addr;
    const uint8_t *p;
    uint16_t vram_dst;
    uint8_t rows;

    if (quest_type < 1u || quest_type > 4u) {
        return;
    }
    SWITCH_ROM(ASSET_BANK_6);
    ptr_off = (uint16_t)((0x7C43u - 0x4000u) + ((uint16_t)quest_type << 1));
    entry_addr = read_u16_le(base + ptr_off);
    p = base + (entry_addr - 0x4000u);
    vram_dst = read_u16_le(p);
    rows = p[2];
    p += 3;
    while (rows--) {
        uint8_t *dst = (uint8_t *)vram_dst;
        uint8_t col;
        for (col = 0; col < 13u; col++) {
            *dst++ = *p++;
        }
        vram_dst += 0x0020u;
    }
    SWITCH_ROM(saved_bank);
}

/* Port of Call_001_5eaa_LoopCall1BB1 + Call_000_1bb1_DecodeTileDataBlock:
 * loads all 31 item 2x2 sprite icons from Bank 6 $5011 into VRAM $8000+.
 */
void gfx_load_all_item_sprite_tiles(void) {
    uint8_t saved_bank = CURRENT_BANK;
    const uint8_t *base = asset_bank6_data;
    uint8_t *dst = (uint8_t *)0x8000u;
    uint8_t item_id;

    SWITCH_ROM(ASSET_BANK_6);
    for (item_id = 1u; item_id < 0x20u; item_id++) {
        uint16_t ptr_off = (uint16_t)((0x5011u - 0x4000u) + ((uint16_t)item_id << 1));
        uint16_t rec_addr = read_u16_le(base + ptr_off);
        const uint8_t *rec = base + (rec_addr - 0x4000u);
        uint8_t tile_count = rec[0];
        uint16_t byte_count = (uint16_t)tile_count << 4;
        const uint8_t *src = rec + 1;
        while (byte_count--) {
            *dst++ = *src++;
        }
    }
    SWITCH_ROM(saved_bank);
}

/* -------------------------------------------------------------------------
 * High-Level English Screen Loaders (ported directly from Bank 0 / Bank 1)
 * ------------------------------------------------------------------------- */

/* Guild Menu (Bank1_6487 -> Call_000_1c7f_LoadVramGraphics) */
void gfx_load_guild_screen(void) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0x64u, 0xE4u);
    gfx_decompress_rle_banked(ASSET_BANK_6, 0x8000u, 0x45C4u);
    gfx_execute_command_stream(ASSET_BANK_4, 0x6E1Cu);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_4, 0x760Fu);
    core_lcd_on();
}

/* Quest / Level Select Map (Bank1_5F7D -> Call_000_1bc5) */
void gfx_load_quest_select_screen(void) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xD0u, 0xE4u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x67DDu);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_6, 0x6E93u);
    core_lcd_on();
}

/* Quest Confirmation Scroll + Mission Text (Bank1_60FB -> Call_000_1bd7) */
void gfx_load_quest_confirm_screen_for(uint8_t quest_type) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xD0u, 0xE4u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x7005u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_6, 0x7B4Cu);
    gfx_print_quest_confirm_text(quest_type);
    core_lcd_on();
}

/* Name Entry Grid with 8x16 English Font (Bank1_6231 -> Call_000_1bf5) */
void gfx_load_name_entry_screen(void) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0x40u, 0xE4u);
    gfx_copy_raw_banked(ASSET_BANK_5, 0x8600u, 0x5CF0u, 0x0100u);
    gfx_copy_raw_banked(ASSET_BANK_5, 0x8700u, 0x5F70u, 0x0100u);
    gfx_execute_command_stream(ASSET_BANK_2, 0x4491u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_2, 0x4933u);
    core_lcd_on();
}

/* Character Sheet (Call_001_5d75 -> Call_000_1b5d_LoadVariantGraphics) */
void gfx_load_character_sheet_screen(uint8_t avatar) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xD0u, 0xE4u);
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
    core_set_palettes(0xE4u, 0x64u, 0xE4u);
    gfx_execute_command_stream(ASSET_BANK_5, 0x6673u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_5, 0x6A38u);
    gfx_load_all_item_sprite_tiles();
    core_lcd_on();
}

/* Konami / Intro Logo Banner (Call_000_1e8a) */
void gfx_load_title_banner_screen(void) {
    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xD0u, 0xE4u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x42B3u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_6, 0x4463u);
    core_lcd_on();
}
