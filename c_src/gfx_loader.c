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
#include <string.h>
#include "core.h"
#include "gfx_loader.h"
#include "sound_gb.h"
#include "gen/assets_en.h"

static const uint8_t *bank_base_ptr(uint8_t bank) {
    switch (bank) {
        case ASSET_BANK_2: return asset_bank2_data;
        case ASSET_BANK_3: return asset_bank3_data;
        case ASSET_BANK_4: return asset_bank4_data;
        case ASSET_BANK_5: return asset_bank5_data;
        case ASSET_BANK_6: return asset_bank6_data;
        case ASSET_BANK_7: return asset_bank7_data;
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

static uint8_t       *g_rle_dst;
static const uint8_t *g_rle_src;

/* Exact SM83 port of Call_000_1894_DecompressRle ($1894-$1911).
 * Matches Konami's original LCD-off VRAM decompression speed (~4-5 frames for
 * Character Sheet / Stat Popup / Floor Banner) while saving >200 B in Bank 0.
 */
void gfx_decompress_rle(uint8_t *dst, const uint8_t *src) {
    g_rle_dst = dst;
    g_rle_src = src;
    __asm
        push bc
        push de
        push hl
        ld   hl, #_g_rle_dst
        ld   a, (hl+)
        ld   h, (hl)
        ld   l, a
        ld   de, #_g_rle_src
        ld   a, (de)
        inc  de
        ld   b, a
        ld   a, (de)
        ld   d, a
        ld   e, b
    00801$:
        ld   a, (de)
        or   a
        jr   z, 00899$
        inc  de
        ld   b, a
        and  #0x7F
        cp   b
        jr   z, 00803$
        or   a
        jr   z, 00810$
        ld   b, a
    00802$:
        ld   a, (de)
        inc  de
        ld   (hl+), a
        dec  b
        jr   nz, 00802$
        jr   00801$
    00803$:
        ld   a, (de)
        inc  de
    00804$:
        ld   (hl+), a
        dec  b
        jr   nz, 00804$
        jr   00801$
    00810$:
        ld   a, (de)
        inc  de
        or   a
        jr   z, 00899$
        ld   b, a
        and  #0x7F
        cp   b
        jr   z, 00820$
        ld   c, a
        ld   a, (de)
        inc  de
        ld   b, a
    00811$:
        bit  0, c
        jr   z, 00812$
        ld   a, (de)
        ld   (hl+), a
    00812$:
        ld   a, c
        cp   #0x03
        jr   z, 00814$
        cp   #0x06
        jr   z, 00815$
        bit  2, c
        jr   nz, 00813$
        xor  a
        jr   00816$
    00813$:
        ld   a, #0xFF
        jr   00816$
    00814$:
        ld   a, (de)
        jr   00816$
    00815$:
        ld   a, (de)
        cpl
    00816$:
        ld   (hl+), a
        bit  0, c
        jr   nz, 00817$
        ld   a, (de)
        ld   (hl+), a
    00817$:
        inc  de
        dec  b
        jr   nz, 00811$
        jr   00801$
    00820$:
        ld   a, (de)
        inc  de
    00821$:
        ld   (hl+), a
        inc  a
        dec  b
        jr   nz, 00821$
        jr   00801$
    00899$:
        pop  hl
        pop  de
        pop  bc
    __endasm;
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
        memcpy(dst, src, tile_count << 4);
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
    uint8_t m_lo[4];
    uint8_t m_hi[4];

    m_lo[0] = (remap & 0x40u) ? 0x80u : 0x00u;
    m_hi[0] = (remap & 0x80u) ? 0x80u : 0x00u;
    m_lo[1] = (remap & 0x10u) ? 0x80u : 0x00u;
    m_hi[1] = (remap & 0x20u) ? 0x80u : 0x00u;
    m_lo[2] = (remap & 0x04u) ? 0x80u : 0x00u;
    m_hi[2] = (remap & 0x08u) ? 0x80u : 0x00u;
    m_lo[3] = (remap & 0x01u) ? 0x80u : 0x00u;
    m_hi[3] = (remap & 0x02u) ? 0x80u : 0x00u;

    while (pairs--) {
        uint8_t lo = dst[0];
        uint8_t hi = dst[1];
        uint8_t new_lo = 0;
        uint8_t new_hi = 0;
        uint8_t bit;
        for (bit = 0; bit < 8u; bit++) {
            uint8_t c = (uint8_t)((lo & 1u) | ((hi & 1u) << 1));
            new_lo = (uint8_t)((new_lo >> 1) | m_lo[c]);
            new_hi = (uint8_t)((new_hi >> 1) | m_hi[c]);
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
    SWITCH_ROM(bank);
    memcpy((uint8_t *)dst_vram, bank_base_ptr(bank) + (src_gb_addr - 0x4000u), len);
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
        memcpy(dst, rec + 1, byte_count);
        dst += byte_count;
    }
    SWITCH_ROM(saved_bank);
}

/* Port of Call_000_1bb1_DecodeTileDataBlock / Call_000_1ad3:
 * loads one item's 2x2 tile icon from Bank 6 $5011[item_id] into dst_vram.
 */
void gfx_load_item_icon_to_vram(uint8_t item_id, uint16_t dst_vram) {
    uint8_t saved_bank = CURRENT_BANK;
    const uint8_t *base = asset_bank6_data;
    uint16_t ptr_off;
    uint16_t rec_addr;
    const uint8_t *rec;
    uint8_t tile_count;

    if (item_id == 0u || item_id >= 0x20u) {
        return;
    }
    SWITCH_ROM(ASSET_BANK_6);
    ptr_off = (uint16_t)((0x5011u - 0x4000u) + ((uint16_t)item_id << 1));
    rec_addr = read_u16_le(base + ptr_off);
    rec = base + (rec_addr - 0x4000u);
    tile_count = rec[0];
    memcpy((uint8_t *)dst_vram, rec + 1, (uint16_t)tile_count << 4);
    SWITCH_ROM(saved_bank);
}

/* Port of Call_000_115f_SwitchBank6ThenCopyIndexedEntryToC550:
 * reads 8-byte English item name from Bank 6 $4F13[item_id * 8].
 */
void gfx_read_item_name_chars(uint8_t item_id, uint8_t out_chars[8]) {
    uint8_t saved_bank = CURRENT_BANK;
    if (item_id >= 0x20u) {
        item_id = 0u;
    }
    SWITCH_ROM(ASSET_BANK_6);
    memcpy(out_chars, asset_bank6_data + ASSET_OFF_ITEM_NAMES + ((uint16_t)item_id << 3), 8u);
    SWITCH_ROM(saved_bank);
}

/* Reads Bank 1 $6896 (68B) Config menu sprite-text OAM template. */
void gfx_read_bank1_sprite_text_oam(uint8_t out[68]) {
    uint8_t saved_bank = CURRENT_BANK;
    SWITCH_ROM(ASSET_BANK_1);
    memcpy(out, bank1_sprite_text_oam, 68u);
    SWITCH_ROM(saved_bank);
}

void gfx_read_bank_bytes(uint8_t bank, uint16_t gb_addr, uint8_t *out, uint16_t len) {
    uint8_t saved_bank = CURRENT_BANK;
    if (gb_addr < 0x4000u || gb_addr >= 0x8000u) {
        return;
    }
    SWITCH_ROM(bank);
    memcpy(out, bank_base_ptr(bank) + (gb_addr - 0x4000u), len);
    SWITCH_ROM(saved_bank);
}

uint16_t gfx_read_bank_u16(uint8_t bank, uint16_t gb_addr) {
    uint8_t saved_bank = CURRENT_BANK;
    uint16_t val = 0u;
    if (gb_addr >= 0x4000u && gb_addr < 0x7FFFu) {
        SWITCH_ROM(bank);
        val = read_u16_le(bank_base_ptr(bank) + (gb_addr - 0x4000u));
        SWITCH_ROM(saved_bank);
    }
    return val;
}

/* Port of Call_000_2082: decompress Bank 7 $7F8F dark-fog frames (64B) into
 * d800_buf and Bank 7 word[$7CEF + anim_mode*2] into d700_buf (when mode > 0).
 */
void gfx_load_tile_anim_buffers(uint8_t anim_mode, uint8_t d700_buf[256], uint8_t d800_buf[64]) {
    uint8_t saved_bank = CURRENT_BANK;
    const uint8_t *base = asset_bank7_data;

    SWITCH_ROM(ASSET_BANK_7);
    if (anim_mode > 0u && anim_mode <= 10u) {
        uint16_t ptr_off = (uint16_t)((0x7CEFu - 0x4000u) + ((uint16_t)anim_mode << 1));
        uint16_t src_addr = read_u16_le(base + ptr_off);
        if (src_addr >= 0x4CE6u && src_addr < 0x8000u) {
            gfx_decompress_rle(d700_buf, base + (src_addr - 0x4000u));
        }
    }
    /* $7F8F has a 2-byte $D800 dest header followed by RLE stream (64 bytes out) */
    gfx_decompress_rle(d800_buf, base + ((0x7F8Fu + 2u) - 0x4000u));
    SWITCH_ROM(saved_bank);
}

/* High-level English screen loaders now live in Bank 14 (c_src/gfx_screens.c). */

/* -------------------------------------------------------------------------
 * Bank-0 Sound Helpers & Bank-15 Trampolines (`sound_gb.c`) + Bank-2 PCM
 * ------------------------------------------------------------------------- */

uint8_t snd_read_bank7_u8(uint16_t gb_addr) {
    uint8_t saved = CURRENT_BANK;
    uint8_t val = 0u;
    if (gb_addr >= 0x4000u && gb_addr < 0x8000u) {
        SWITCH_ROM(ASSET_BANK_7);
        val = asset_bank7_data[gb_addr - 0x4000u];
        SWITCH_ROM(saved);
    }
    return val;
}

uint16_t snd_read_bank7_u16(uint16_t gb_addr) {
    uint8_t saved = CURRENT_BANK;
    uint16_t val = 0u;
    if (gb_addr >= 0x4000u && gb_addr < 0x7FFFu) {
        SWITCH_ROM(ASSET_BANK_7);
        val = read_u16_le(asset_bank7_data + (gb_addr - 0x4000u));
        SWITCH_ROM(saved);
    }
    return val;
}

void snd_copy_bank7_wave_ram(uint16_t gb_addr) {
    uint8_t saved = CURRENT_BANK;
    uint8_t i;
    if (gb_addr < 0x4000u || gb_addr > 0x7FF0u) {
        return;
    }
    SWITCH_ROM(ASSET_BANK_7);
    {
        const uint8_t *src = asset_bank7_data + (gb_addr - 0x4000u);
        volatile uint8_t *dst = (volatile uint8_t *)0xFF30u;
        for (i = 0u; i < 16u; i++) {
            dst[i] = src[i];
        }
    }
    SWITCH_ROM(saved);
}

/* Reentrancy lock mirroring ASM $C00D bits 0..1 (set during main sound calls
 * or active TIM ISR so 64 Hz Timer Overflow never races with main-thread writes).
 */
static volatile uint8_t g_snd_lock    = 0u;
static volatile uint8_t g_snd_pending = 0u;

static uint8_t snd_lock_bank(void) {
    uint8_t saved = CURRENT_BANK;
    g_snd_lock = 1u;
    SWITCH_ROM(CODE_BANK_SOUND);
    return saved;
}

static void snd_unlock_bank_and_drain(uint8_t saved) {
    for (;;) {
        disable_interrupts();
        if (g_snd_pending == 0u) {
            SWITCH_ROM(saved);
            g_snd_lock = 0u;
            enable_interrupts();
            return;
        }
        g_snd_pending = 0u;
        enable_interrupts();
        sound_driver_update();
    }
}

void gb_sound_init(void) {
    uint8_t saved = snd_lock_bank();
    g_snd_pending = 0u;
    sound_driver_init();
    SWITCH_ROM(saved);
    g_snd_lock = 0u;
}

void gb_sound_play(uint8_t sound_id) {
    uint8_t saved = snd_lock_bank();
    sound_driver_play(sound_id);
    snd_unlock_bank_and_drain(saved);
}

void gb_sound_fade_out(uint8_t rate) {
    uint8_t saved = snd_lock_bank();
    sound_driver_fade_out(rate);
    snd_unlock_bank_and_drain(saved);
}

void gb_sound_play_player_hit(uint8_t dmg) {
    uint8_t saved = snd_lock_bank();
    sound_play_player_hit_sfx(dmg);
    snd_unlock_bank_and_drain(saved);
}

void gb_sound_play_monster_hit(uint8_t dmg) {
    uint8_t saved = snd_lock_bank();
    sound_play_monster_hit_sfx(dmg);
    snd_unlock_bank_and_drain(saved);
}

void gb_sound_play_low_hp(uint8_t hp) {
    uint8_t saved = snd_lock_bank();
    sound_play_low_hp_sfx(hp);
    snd_unlock_bank_and_drain(saved);
}

void gb_sound_play_dungeon_bgm(const GameModel *m, uint8_t resume) {
    uint8_t saved = snd_lock_bank();
    sound_play_dungeon_bgm(m, resume);
    snd_unlock_bank_and_drain(saved);
}

/* 64.000 Hz Timer Overflow ISR (TMA=$00, TAC=$07, every 65,536 T-states),
 * mirroring src/bank_000.asm Jump_000_00b2_TimerInterruptHandler ($00B2).
 * Installed via add_low_priority_TIM so VBlank preempts cleanly; lock check is
 * guarded briefly by di/ei to prevent nested-TIM races.
 */
void gb_sound_timer_isr(void) {
    uint8_t saved;
    disable_interrupts();
    if (g_snd_lock != 0u) {
        g_snd_pending = 1u;
        enable_interrupts();
        return;
    }
    g_snd_lock = 1u;
    enable_interrupts();
    saved = CURRENT_BANK;
    SWITCH_ROM(CODE_BANK_SOUND);
    sound_driver_update();
    SWITCH_ROM(saved);
    g_snd_lock = 0u;
}

void gb_sound_dispatch_step(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              input,
    const SndStepPrev   *prev
) {
    uint8_t saved = CURRENT_BANK;
    uint8_t play_pcm;
    g_snd_lock = 1u;
    SWITCH_ROM(CODE_BANK_SOUND);
    play_pcm = sound_dispatch_step(m, res, ebuf, input, prev);
    if (play_pcm != 0u) {
        g_snd_pending = 0u;
        SWITCH_ROM(saved);
        g_snd_lock = 0u;
        gb_sound_play_pcm_bank2();
        gb_sound_play(SND_BGM_QUEST_CLEAR);
        return;
    }
    snd_unlock_bank_and_drain(saved);
}

/* Cycle-exact SM83 port of Bank 2 PlayPcmVoiceSample ($792B-$798C):
 * loads 16-byte DC wave from Bank 2 $798D into Wave RAM ($FF30-$FF3F) and
 * streams 1-bit PCM from Bank 2 $799D until sentinel 0x33 modulating NR32 at
 * exact 148T intra-byte / 92T byte-boundary timing (1,128T/byte = 25.006f).
 */
void gb_sound_play_pcm_bank2(void) {
    uint8_t saved = CURRENT_BANK;
    const uint8_t *src;
    volatile uint8_t *wave = (volatile uint8_t *)0xFF30u;
    uint8_t i;

    g_snd_lock = 1u;
    SWITCH_ROM(ASSET_BANK_2);
    NR52_REG = 0x8Fu;
    NR51_REG = 0xFFu;
    NR50_REG = 0x77u;
    NR30_REG = 0x00u;

    src = asset_bank2_data + (0x798Du - 0x4000u);
    for (i = 0u; i < 16u; i++) {
        wave[i] = src[i];
    }

    NR30_REG = 0x80u;
    NR31_REG = 0x00u;
    NR32_REG = 0x20u;
    NR33_REG = 0x00u;
    NR34_REG = 0x80u;

    /* Verbatim SM83 loop from src/bank_002.asm:$795F-$798B */
    __asm
        push bc
        push de
        push hl
        ld   hl, #(_asset_bank2_data + 0x399D)
        ld   b, #0x08
        ld   c, #0x1C
        ld   e, #0x33
        ld   a, (hl+)
        ld   d, a
        di
    00901$:
        xor  a
        rl   d
        rra
        rra
        rra
        ldh  (c), a
        dec  b
        jr   z, 00903$
        xor  a
    00902$:
        inc  a
        cp   #0x03
        jr   nz, 00902$
        nop
        nop
        nop
        nop
        nop
        jr   00901$
    00903$:
        ld   a, (hl+)
        ld   d, a
        cp   e
        jr   z, 00904$
        ld   b, #0x08
        jr   00901$
    00904$:
        ei
        pop  hl
        pop  de
        pop  bc
    __endasm;

    NR32_REG = 0x00u;
    g_snd_pending = 0u;
    SWITCH_ROM(saved);
    g_snd_lock = 0u;
}
