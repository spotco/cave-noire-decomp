/*
 * Cave Noire — GBDK Bank 19 P5 Quest Clear Fly-In & Q1 Monster Trophy Parade
 * (c_src/anim_clear_gb.c)
 *
 * Compiled into ROM Bank 19 (-Wf-bo19). Calls ONLY Bank-0 primitives
 * (GBDK OAM/vmemcpy, core_*, gfx_*, gb_sound_*, gb_qc_set_scanline_mask)
 * — NEVER calls another banked ROM bank directly.
 *
 * ASM Provenance (verified frame-by-frame against src/bank_000.asm,
 * src/bank_001.asm, src/bank_003.asm, src/asm_deterministic.gb & src/game.gb):
 *   - Stage 0 ($C008=8, $C100=$0C): Bank 0 $0BD4-$0C10, $0D5D-$0D86
 *     (0x00 + 0x66 Exit Door ascent, $C149=$80 = 128f @ 60 Hz)
 *   - Stage 1 ($C008=9, $C009=0)  : Bank 0 $0949-$0957 ($307D C=2 12f white fade -> 0x00)
 *   - Stage 2 ($C008=9, $C009=1..2): Bank 1 $6A52/$6AC3/$6AFC + Bank 0 $1C9D
 *     (Sky fly-in scroll, 0x26 BGM or $27..$2B, C=4 fade-in, $C0/$E0 scroll, C=6 fade-out,
 *      Quest Clear VRAM/BG load + Q1 $C1FD=$FF LY scanline mask)
 *   - Stage 3 ($C008=9, $C009=3)  : Bank 1 $6B95-$6F8A
 *     (Q1 hero fall + Call_000_16b2, Q2 bags 0x60 & coins 0x5F, Q3 orbs 0x61,
 *      Q4 fairies 0x6C, 0x00 + Bank 2 PlayPcmVoiceSample 25f, 32f wait, 18-sprite banner + 0x4D)
 *   - Stage 4 ($C008=9, $C009=4)  : Bank 1 $6F8B-$7091, Bank 0 $13E8/$14C5/$1664/$2D1C
 *     (Settled hero 32f toggle, Q4 16f fairy flap, Q1 128f cycling Monster Trophy Parade
 *      with 8-VBlank $9700 VRAM transfer, 4x4 portrait, name/index/cm/kg OAM)
 */

#include <gb/gb.h>
#include <stdint.h>
#include <string.h>
#include "core.h"
#include "dungeon_common.h"
#include "gfx_loader.h"
#include "dungeon_overlay.h"
#include "sound_gb.h"
#include "anim_gb.h"
#include "gen/assets_en.h"

/* Exact Bank 0 $3132 (fade-out) and $312A (fade-in) palette step tables: {BGP/OBP0, OBP1}. */
static const uint8_t QC_FADE_OUT_PAL[4][2] = {
    { 0xE4u, 0xD0u },
    { 0x90u, 0x90u },
    { 0x40u, 0x40u },
    { 0x00u, 0x00u }
};

static const uint8_t QC_FADE_IN_PAL[4][2] = {
    { 0x00u, 0x00u },
    { 0x40u, 0x40u },
    { 0x90u, 0x90u },
    { 0xE4u, 0xD0u }
};

/* Exact Bank 0 $1CE3 Quest Clear Bank 4 command streams (Call_000_1cbe). */
static const uint16_t QC_1CBE_CMD[4] = {
    0x4012u, 0x4018u, 0x401Eu, 0x4024u
};

/* Exact Bank 0 $1DA1 Quest Clear Bank 4 BG tilemap RLE streams (Call_000_1d83). */
static const uint16_t QC_1D83_RLE[4] = {
    0x5952u, 0x5A17u, 0x5ABBu, 0x5B75u
};

/* Exact Bank 1 $7915 monster tile-pair counts (multiplied by 2 in $6FE9 for tile count). */
static const uint8_t QC_MON_TILES_HALF[28] = {
    0u, 0u, 2u, 2u, 2u, 2u, 2u, 2u, 2u, 4u, 2u, 4u, 8u, 4u,
    8u, 8u, 8u, 8u, 4u, 2u, 2u, 2u, 2u, 2u, 2u, 2u, 4u, 8u
};

/* Exact Bank 1 $7931 monster portrait size class (1..4, decremented to 0..3 for Bank 3 $6EE0). */
static const uint8_t QC_MON_SIZE_CLASS[28] = {
    0u, 1u, 1u, 1u, 1u, 1u, 1u, 1u, 1u, 2u, 1u, 3u, 4u, 3u,
    4u, 4u, 4u, 4u, 2u, 1u, 1u, 1u, 1u, 1u, 1u, 1u, 2u, 4u
};

/* Exact Bank 3 $6EE8..$6F27 4x4 monster portrait BG layouts (4 size classes x 4 quads of 4 bytes). */
static const uint8_t QC_PORTRAIT_MAP[4][16] = {
    { 0x00u, 0x00u, 0x00u, 0x70u, 0x00u, 0x00u, 0x72u, 0x00u,
      0x00u, 0x71u, 0x00u, 0x00u, 0x73u, 0x00u, 0x00u, 0x00u },
    { 0x00u, 0x00u, 0x70u, 0x72u, 0x00u, 0x00u, 0x74u, 0x76u,
      0x71u, 0x73u, 0x00u, 0x00u, 0x75u, 0x77u, 0x00u, 0x00u },
    { 0x00u, 0x70u, 0x00u, 0x71u, 0x72u, 0x00u, 0x73u, 0x00u,
      0x00u, 0x74u, 0x00u, 0x75u, 0x76u, 0x00u, 0x77u, 0x00u },
    { 0x70u, 0x72u, 0x71u, 0x73u, 0x74u, 0x76u, 0x75u, 0x77u,
      0x78u, 0x7Au, 0x79u, 0x7Bu, 0x7Cu, 0x7Eu, 0x7Du, 0x7Fu }
};

/* Exact Bank 3 $6ED8 Q2 Bag / Q3 Orb (0..3) and Q2 Coin (4..7) 2x2 BG quads. */
static const uint8_t QC_TROPHY_QUAD[2][4] = {
    { 0x70u, 0x72u, 0x71u, 0x73u },
    { 0x76u, 0x78u, 0x77u, 0x79u }
};

enum {
    QC_STAGE_EXIT_ASCENT   = 1u, /* $C008=8, $C100=$0C: 128f hero ascent + 0x00/0x66 */
    QC_STAGE_EXIT_FADE_OUT = 2u, /* $C008=9, $C009=0  : 12f white fade-out (C=2) -> 0x00 */
    QC_STAGE_SKY_INIT      = 3u, /* $C008=9, $C009=1  : Bank1_6A52 sky load + 0x26 BGM */
    QC_STAGE_SKY_RUN       = 4u, /* $C008=9, $C009=2  : Bank1_6AC3 fade-in, scroll, fade-out, $6AFC */
    QC_STAGE_INTRO_RUN     = 5u, /* $C008=9, $C009=3  : Bank1_6B95 Q1..Q4 fall/tally/PCM/banner/0x4D */
    QC_STAGE_SETTLED       = 6u  /* $C008=9, $C009=4  : Bank1_6F8B settled + Q1 trophy parade */
};

static uint8_t qc_bin_to_bcd(uint8_t val) {
    uint8_t tens = 0u;
    if (val >= 99u) {
        return 0x99u;
    }
    while (val >= 10u) {
        val = (uint8_t)(val - 10u);
        tens++;
    }
    return (uint8_t)((tens << 4) | val);
}

/* Exact SM83 `add a, e; daa` (Call_000_039a_AddBCD8ToC). */
static uint8_t qc_sm83_add_daa(uint8_t a, uint8_t e, uint8_t *out_c) {
    uint8_t h = (uint8_t)((((a & 0x0Fu) + (e & 0x0Fu)) > 0x0Fu) ? 1u : 0u);
    uint16_t s = (uint16_t)a + (uint16_t)e;
    uint8_t c = (uint8_t)((s > 0xFFu) ? 1u : 0u);
    uint8_t r = (uint8_t)s;
    uint8_t adj = 0u;
    if (h != 0u || (r & 0x0Fu) > 9u) {
        adj |= 0x06u;
    }
    if (c != 0u || r > 0x99u) {
        adj |= 0x60u;
        c = 1u;
    }
    *out_c = c;
    return (uint8_t)(r + adj);
}

static void qc_stage_palettes(uint8_t bgp, uint8_t obp0, uint8_t obp1) {
    disable_interrupts();
    g_vbl_bgp       = bgp;
    g_vbl_obp0      = obp0;
    g_vbl_obp1      = obp1;
    g_vbl_pal_dirty = 1u;
    enable_interrupts();
}

static void qc_stage_scy(uint8_t scy) {
    disable_interrupts();
    g_vbl_scy          = scy;
    g_vbl_scx          = 0u;
    g_vbl_scroll_dirty = 1u;
    enable_interrupts();
}

/* Queue a single 2x2 BG quad at `vram_addr` for atomic VBlank commit. */
static void qc_queue_quad(uint16_t vram_addr, const uint8_t q[4]) {
    uint8_t idx;
    disable_interrupts();
    idx = g_vbl_quad_cnt;
    if (idx < 4u) {
        g_vbl_quad_addr[idx] = vram_addr;
        g_vbl_quad_q[(idx << 2) + 0u] = q[0];
        g_vbl_quad_q[(idx << 2) + 1u] = q[1];
        g_vbl_quad_q[(idx << 2) + 2u] = q[2];
        g_vbl_quad_q[(idx << 2) + 3u] = q[3];
        g_vbl_quad_cnt = (uint8_t)(idx + 1u);
    }
    enable_interrupts();
}

/* Queue all 4 quads of the Q1 4x4 monster portrait at $9922/$9924/$9962/$9964
 * (Call_000_14c5 / Call_000_14ec).
 */
static void qc_queue_portrait_4x4(const uint8_t tiles16[16]) {
    static const uint16_t ADDRS[4] = { 0x9922u, 0x9924u, 0x9962u, 0x9964u };
    uint8_t k;
    disable_interrupts();
    g_vbl_quad_cnt = 0u;
    for (k = 0u; k < 4u; k++) {
        uint8_t off = (uint8_t)(k << 2);
        g_vbl_quad_addr[k] = ADDRS[k];
        g_vbl_quad_q[off + 0u] = tiles16[off + 0u];
        g_vbl_quad_q[off + 1u] = tiles16[off + 1u];
        g_vbl_quad_q[off + 2u] = tiles16[off + 2u];
        g_vbl_quad_q[off + 3u] = tiles16[off + 3u];
    }
    g_vbl_quad_cnt = 4u;
    enable_interrupts();
}

static void qc_load_oam_bytes(uint8_t bank, uint16_t gb_addr, uint8_t start_slot, uint8_t byte_len) {
    gfx_read_bank_bytes(bank, gb_addr, (uint8_t *)&g_oam_next[start_slot], byte_len);
}

/* Exact Bank 1 Call_001_7075 / Call_001_708b: write 2 BCD digits into OAM slots `s` and `s+1`.
 * If `suppress_zero != 0` and tens == 0, hides slot `s` (y = 0).
 */
static void qc_set_bcd_oam_digits(uint8_t start_slot, uint8_t bcd, uint8_t suppress_zero) {
    uint8_t hi = (uint8_t)((bcd >> 4) & 0x0Fu);
    uint8_t lo = (uint8_t)(bcd & 0x0Fu);
    if (suppress_zero != 0u && hi == 0u) {
        g_oam_next[start_slot].y = 0u;
    }
    g_oam_next[start_slot].tile = (uint8_t)(hi << 1);
    g_oam_next[(uint8_t)(start_slot + 1u)].tile = (uint8_t)(lo << 1);
}

/* Exact Bank 0 Call_000_3105 / Call_000_30fe palette fade step.
 * Returns 1 while still fading, 0 when fade completes (after 4*(c_lim+1) calls).
 */
static uint8_t qc_step_palette_fade(uint8_t is_fade_in, uint8_t c_lim) {
    if (g_clear_anim.fade_step >= 4u) {
        return 0u;
    }
    {
        uint8_t p0 = is_fade_in ? QC_FADE_IN_PAL[g_clear_anim.fade_step][0]
                                : QC_FADE_OUT_PAL[g_clear_anim.fade_step][0];
        uint8_t p1 = is_fade_in ? QC_FADE_IN_PAL[g_clear_anim.fade_step][1]
                                : QC_FADE_OUT_PAL[g_clear_anim.fade_step][1];
        qc_stage_palettes(p0, p0, p1);
    }
    {
        uint8_t prev = g_clear_anim.fade_cnt;
        g_clear_anim.fade_cnt = (uint8_t)(prev + 1u);
        if (prev < c_lim) {
            return 1u;
        }
    }
    g_clear_anim.fade_cnt = 0u;
    g_clear_anim.fade_step++;
    return 1u;
}

/* Exact Bank 1 Call_001_6a52: load sky fly-in VRAM, repeated BG, hero sprites, and play BGM. */
static void qc_load_sky_screen(const GameModel *m) {
    uint8_t i;
    uint8_t qtype = m->quest.quest_type;
    uint8_t level = (qtype >= 1u && qtype <= 4u) ? m->quest.selected_level[qtype - 1u] : 1u;
    uint8_t above = 0u;

    core_lcd_off();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0x00u, 0x00u, 0x00u);

    /* Call_000_1c9d */
    gfx_execute_command_stream(ASSET_BANK_4, 0x4000u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_4, 0x592Du);
    gfx_execute_command_stream(ASSET_BANK_4, (m->profile.avatar == 0u) ? 0x402Au : 0x4030u);

    /* Call_001_6aad_RepeatBgMapBlock: copy $9800..$983F 15 times to $9840..$9BFF */
    for (i = 0u; i < 15u; i++) {
        memcpy((uint8_t *)(0x9840u + ((uint16_t)i << 6)), (const uint8_t *)0x9800u, 64u);
    }

    /* Call_000_1415_Copy32BytesToDa00: 8 soaring hero sprites from Bank 3 $6D4D */
    memset(g_oam_next, 0, sizeof(g_oam_next));
    qc_load_oam_bytes(ASSET_BANK_3, 0x6D4Du, 0u, 32u);
    memcpy((void *)shadow_OAM, g_oam_next, sizeof(g_oam_next));

    g_clear_anim.cnt       = (qtype == QUEST_ORB) ? 0x00E0u : 0x00C0u;
    g_clear_anim.scy       = 0u;
    g_clear_anim.sub       = 0u;
    g_clear_anim.fade_step = 0u;
    g_clear_anim.fade_cnt  = 0u;

    core_lcd_on();
    g_clear_anim.last_vbl = VBL_NOW8();

    /* Exact Bank 1 $6A79-$6A98: play 0x26 Quest Clear BGM (or $27..$2B if all 3 other quests
     * are already cleared at >= level and level is in 6..10).
     */
    gb_sound_play(SND_BGM_QUEST_CLEAR);
    for (i = 0u; i < 4u; i++) {
        if ((uint8_t)(i + 1u) != qtype && m->quest.unlocked_level[i] > level) {
            above++;
        }
    }
    if (above == 3u && level >= 6u && level <= 10u) {
        gb_sound_play((uint8_t)(0x27u + (uint8_t)(level - 6u)));
    }
}

/* Exact Bank 1 $6AFC: load Quest Clear room VRAM/BG, centered player name, progress digits,
 * and enable Q1 scanline mask ($C1FD=$FF) before turning LCD ON.
 */
static void qc_load_clear_screen(const GameModel *m) {
    uint8_t qtype = m->quest.quest_type;
    uint8_t qidx = (qtype >= 1u && qtype <= 4u) ? (uint8_t)(qtype - 1u) : 0u;
    uint8_t avatar = m->profile.avatar;
    uint8_t trailing = 0u;
    uint8_t pad, count, i;

    core_lcd_off();
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0xE0u);
    g_vbl_pal_dirty     = 0u;
    g_vbl_scroll_dirty  = 0u;
    g_vbl_quad_cnt      = 0u;
    g_vbl_qc_xfr_active = 0u;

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
    for (i = 8u; i > 0u; i--) {
        if (m->profile.name[i - 1u] != 0x3Au) {
            break;
        }
        trailing++;
    }
    pad = (uint8_t)(trailing >> 1);
    count = (uint8_t)(8u - pad);
    for (i = 0u; i < count; i++) {
        uint8_t ch = m->profile.name[i];
        uint8_t top = (ch == 0x3Au) ? 0x00u : (uint8_t)(0x80u + (ch << 1));
        uint8_t bot = (top == 0x00u) ? 0x00u : (uint8_t)(top + 1u);
        uint8_t *dst = (uint8_t *)(0x9845u + (uint16_t)pad + (uint16_t)i);
        dst[0]  = top;
        dst[32] = bot;
    }

    /* Bank3_6E82_LoadQuestObjectiveHudOam + Call_001_7075: progress digits at OAM slots 0..1 */
    memset(g_oam_next, 0, sizeof(g_oam_next));
    qc_load_oam_bytes(ASSET_BANK_3, (uint16_t)(0x6D6Du + ((uint16_t)qidx << 3)), 0u, 8u);
    qc_set_bcd_oam_digits(0u, qc_bin_to_bcd(m->dungeon.quest_progress), 1u);

    /* Exact Bank 1 $6B30-$6B3B: Q1 enables $C1FD=$FF scanline BGP=0 mask over y=65..111 */
    if (qidx == 0u) {
        gb_qc_set_scanline_mask(1u);
    }

    core_lcd_on();
    g_clear_anim.last_vbl = VBL_NOW8();
    g_clear_anim.sub      = 0u;
    g_clear_anim.cnt      = 0u;
    g_clear_anim.stage    = QC_STAGE_INTRO_RUN;
}

/* Exact Bank 1 Call_001_6bae: init hero fall OAM ($DA08..$DA0F) & arc parameters. */
static void qc_init_hero_fall(void) {
    qc_load_oam_bytes(ASSET_BANK_3, 0x6D8Du, 2u, 8u);
    g_clear_anim.c1f0 = 0x80u;
    g_clear_anim.c1f1 = 0x01u;
    g_clear_anim.c1f2 = 0x00u;
    g_clear_anim.c1f3 = 0x00u;
    g_clear_anim.sub++;
}

/* Exact Bank 1 Call_001_6d32_Subtract16BitValue + Jump_001_6d4c:
 * updates hero Y = Y - (c1f1:c1f0) using fractional accumulator c1f2.
 * Returns new hero Y.
 */
static uint8_t qc_sub_hero_y(void) {
    uint8_t borrow = (g_clear_anim.c1f2 < g_clear_anim.c1f0) ? 1u : 0u;
    uint8_t new_y;
    g_clear_anim.c1f2 = (uint8_t)(g_clear_anim.c1f2 - g_clear_anim.c1f0);
    new_y = (uint8_t)(g_oam_next[2].y - g_clear_anim.c1f1 - borrow);
    g_oam_next[2].y = new_y;
    g_oam_next[3].y = new_y;
    return new_y;
}

static void qc_sub12_vel(void) {
    uint8_t borrow = (g_clear_anim.c1f0 < 0x0Cu) ? 1u : 0u;
    g_clear_anim.c1f0 = (uint8_t)(g_clear_anim.c1f0 - 0x0Cu);
    g_clear_anim.c1f1 = (uint8_t)(g_clear_anim.c1f1 - borrow);
}

/* Exact Bank 1 Call_001_6c4d: hero parabolic fall until Y >= $88. */
static void qc_step_hero_fall_common(void) {
    uint8_t y = qc_sub_hero_y();
    if (y >= 0x88u) {
        g_clear_anim.sub++;
        return;
    }
    if (y == 0x60u) {
        g_oam_next[2].tile = 0x44u;
        g_oam_next[3].tile = 0x46u;
    }
    qc_sub12_vel();
}

/* Exact Bank 1 Call_001_6bc5: Q1/Q4 hero arcs down-right (+0.5 px/f). */
static void qc_step_hero_fall_right(void) {
    uint8_t borrow = (g_clear_anim.c1f3 < 0x80u) ? 1u : 0u;
    g_clear_anim.c1f3 = (uint8_t)(g_clear_anim.c1f3 - 0x80u);
    if (borrow != 0u) {
        g_oam_next[2].x++;
        g_oam_next[3].x++;
    }
    qc_step_hero_fall_common();
}

/* Exact Bank 0 Call_000_16b2_InitRoomData:
 *   - Under CN_DETERMINISTIC_RNG: ASM $16DE has 3x nop (0 RNG calls!).
 *   - Under release build (#ifndef CN_DETERMINISTIC_RNG): mirrors exact $16DE
 *     RNG consumption against m->rng_state (2*bound calls per killed monster).
 */
static void qc_run_16b2_trophy_rng(GameModel *m) {
#ifdef CN_DETERMINISTIC_RNG
    (void)m;
#else
    uint8_t raw_limit = qc_bin_to_bcd(m->dungeon.quest_progress);
    uint8_t c = 0u;
    do {
        uint8_t cid = (c < 99u) ? g_qc_defeated_mons[c] : 2u;
        uint8_t bounds[2];
        if (cid < 2u || cid >= 28u) {
            cid = 2u;
        }
        gfx_read_bank_bytes(ASSET_BANK_3, (uint16_t)(0x6C13u + ((uint16_t)(cid - 2u) << 1)), bounds, 2u);
        if (bounds[0] != 0u) {
            (void)cn_rng_next(&m->rng_state, bounds[0]);
        }
        if (bounds[1] != 0u) {
            (void)cn_rng_next(&m->rng_state, bounds[1]);
        }
        c++;
    } while (c != raw_limit);
#endif
}

/* Exact Bank 1 Call_001_6b62: decrement 16-bit counter; return 1 if still non-zero. */
static uint8_t qc_dec_cnt(void) {
    if (g_clear_anim.cnt == 0u) {
        return 0u;
    }
    g_clear_anim.cnt--;
    return (g_clear_anim.cnt != 0u) ? 1u : 0u;
}

/* Exact Bank 1 Call_001_6b77: increment 15-bit counter (mask high byte with $7F). */
static void qc_inc_cnt(void) {
    g_clear_anim.cnt = (uint16_t)((g_clear_anim.cnt + 1u) & 0x7FFFu);
}

/* Exact Bank 1 $6C0A: wait cnt -> 0x00 Stop All -> unmask Q1 -> Bank 2 PCM (25f) -> cnt=$20. */
static void qc_step_pcm_stage(void) {
    if (qc_dec_cnt() != 0u) {
        return;
    }
    gb_sound_play(SND_STOP_ALL);
    gb_qc_set_scanline_mask(0u); /* Disable LY=LYC before 25f di PCM so no stale LCD_IFLAG fires on ei */
    /* Align PCM onset to LY == 115 (matching ASM Bank1_6B95 PlayPcmVoiceSample
     * active-display onset scanline before VBlank) for exact lag-0 25-frame RMS envelope parity!
     */
    while (LY_REG != 115u) {
    }
    gb_sound_play_pcm_bank2();
    g_clear_anim.cnt = 0x0020u;
    g_clear_anim.sub++;
}

/* Exact Bank 1 Call_001_6bed: wait cnt -> 18-sprite QUEST CLEAR banner -> hero $48/$4A -> $C009=4 + 0x4D. */
static uint8_t qc_step_banner_stage(uint8_t is_q4) {
    if (qc_dec_cnt() != 0u) {
        return 0u;
    }
    qc_load_oam_bytes(ASSET_BANK_5, 0x7EEDu, 4u, 72u); /* Slots 4..21 ($DA10..$DA57) */
    g_oam_next[2].tile = is_q4 ? 0x54u : 0x48u;
    g_oam_next[3].tile = is_q4 ? 0x56u : 0x4Au;
    g_clear_anim.stage = QC_STAGE_SETTLED;
    g_clear_anim.sub   = 0u;
    gb_sound_play(SND_SFX_QC_BANNER); /* Exact $6C05: 0x4D */
    return 1u;
}

/* Exact Bank 1 Call_001_6c87: set c1f3/c1f4 = -(b-1)*128 ($FF80*(b-1)), c1f5=0. */
static void qc_q2_set_xvel(uint8_t b) {
    uint16_t v = (uint16_t)(0u - ((uint16_t)(b - 1u) << 7));
    g_clear_anim.c1f3 = (uint8_t)(v & 0xFFu);
    g_clear_anim.c1f4 = (uint8_t)(v >> 8);
    g_clear_anim.c1f5 = 0u;
}

/* Exact Bank 1 Call_001_6d5d: advance bag/coin X by (c1f4:c1f3) and decrement Y by 1. */
static void qc_q2_step_toss_pos(void) {
    uint16_t sum = (uint16_t)g_clear_anim.c1f5 + (uint16_t)g_clear_anim.c1f3;
    uint8_t carry = (uint8_t)(sum >> 8);
    uint8_t new_x;
    g_clear_anim.c1f5 = (uint8_t)(sum & 0xFFu);
    new_x = (uint8_t)(g_oam_next[4].x + g_clear_anim.c1f4 + carry);
    g_oam_next[4].x = new_x;
    g_oam_next[5].x = (uint8_t)(new_x + 8u);
    g_oam_next[4].y--;
    g_oam_next[5].y--;
}

/* Exact Bank 1 Call_001_6d94: 16f spin animation of tossed gold bag/coin.
 * Returns 1 when quarter-phase wraps to 0 (ready to stamp BG quad & play SFX).
 */
static uint8_t qc_q2_step_spin(void) {
    uint8_t ph;
    int8_t db = 0, dc = 0;
    uint8_t d = 0u, e = 0u;

    qc_inc_cnt();
    ph = (uint8_t)(g_clear_anim.cnt & 0x0Fu);
    if (ph == 0x04u) {
        db = 4; dc = 2; d = 0x00u; e = 0x20u;
    } else if (ph == 0x08u) {
        db = -2; dc = -4; d = 0x20u; e = 0x20u;
    } else if (ph == 0x0Cu) {
        db = 2; dc = 4; d = 0x00u; e = 0x20u;
    } else if (ph == 0x00u) {
        db = -4; dc = -2; d = 0x00u; e = 0x00u;
    } else {
        return 0u;
    }
    g_oam_next[4].tile = (uint8_t)(g_oam_next[4].tile + (uint8_t)db);
    g_oam_next[4].attr = d;
    g_oam_next[5].tile = (uint8_t)(g_oam_next[5].tile + (uint8_t)dc);
    g_oam_next[5].attr = e;
    if (ph == 0x00u) {
        g_clear_anim.sub--;
        return 1u;
    }
    return 0u;
}

/* Exact Bank 1 Call_001_6f6d: flap all 9 Q4 fairy slots ($DA58..$DA9F, slots 22..39) every 16f. */
static void qc_q4_flap_fairies(void) {
    uint8_t t = (uint8_t)(0x60u + ((g_clear_anim.cnt & 0x10u) >> 2));
    uint8_t k;
    for (k = 0u; k < 9u; k++) {
        uint8_t s = (uint8_t)(22u + (uint8_t)(k << 1));
        g_oam_next[s].tile = t;
        g_oam_next[(uint8_t)(s + 1u)].tile = (uint8_t)(t + 2u);
    }
}

/* Exact Bank 3 Bank3_6E5A: toggle standing hero tiles +4/-4 every 32f. */
static void qc_animate_standing_hero(void) {
    uint8_t ph = (uint8_t)(g_clear_anim.cnt & 0x3Fu);
    if (ph == 0x20u) {
        g_oam_next[2].tile = (uint8_t)(g_oam_next[2].tile + 4u);
        g_oam_next[3].tile = (uint8_t)(g_oam_next[3].tile + 4u);
    } else if (ph == 0x00u) {
        g_oam_next[2].tile = (uint8_t)(g_oam_next[2].tile - 4u);
        g_oam_next[3].tile = (uint8_t)(g_oam_next[3].tile - 4u);
    }
}

/* Exact Bank 1 $6FE0 (split across ph==0x1F / 0x20 to match ASM's exact VBlank stagger:
 *   - VBlank +0 (ph==0x1F): $2D1C chunk 0 writes $9700..$971F
 *   - VBlank +1 (ph==0x20): $2C80 blanks 4x4 BG portrait at $9922..$9964
 *   - VBlank +2 (ph==0x20 g_oam_next -> next VBlank): hero flips + 13 OAM sprites hide
 */
static void qc_q1_begin_trophy_vram(void) {
    uint8_t idx = g_clear_anim.c1f0;
    uint8_t cid = (idx < 99u) ? g_qc_defeated_mons[idx] : 2u;
    uint8_t tile_cnt;
    uint16_t src_addr;
    uint8_t mflag = 0u;
    uint8_t i;

    if (cid < 2u || cid >= 28u) {
        cid = 2u;
    }
    tile_cnt = (uint8_t)(QC_MON_TILES_HALF[cid] << 1);
    src_addr = gfx_read_bank_u16(ASSET_BANK_2, (uint16_t)(0x4A2Au + ((uint16_t)cid << 1)));
    gfx_read_bank_bytes(ASSET_BANK_2, src_addr, g_tile_anim_d700, (uint16_t)tile_cnt << 4);
    /* Exact Call_000_13e8 ($13FA-$1402): index into Bank 2 $5EA2 by 6 * cid! */
    gfx_read_bank_bytes(ASSET_BANK_2, (uint16_t)(0x5EA2u + (uint16_t)cid * 6u), &mflag, 1u);
    if ((mflag & 0x04u) != 0u) {
        /* Exact Call_000_183d with A=$07 (c=0,1->0; c=2->1; c=3->3 => new_lo=hi, new_hi=hi&lo)
         * over 16 tiles (128 byte pairs). Fast bitwise form avoids dropping VBlanks!
         */
        uint8_t *p = g_tile_anim_d700;
        for (i = 0u; i < 128u; i++) {
            uint8_t lo = p[0];
            uint8_t hi = p[1];
            p[0] = hi;
            p[1] = (uint8_t)(hi & lo);
            p += 2;
        }
    }

    /* Kick 8-VBlank 32B/frame transfer $C300 -> $9700 (Call_000_2d1c) */
    disable_interrupts();
    g_vbl_qc_xfr_off    = 0u;
    g_vbl_qc_xfr_active = 1u;
    enable_interrupts();
}

static void qc_q1_blank_portrait_and_hide_oam(void) {
    static const uint8_t BLANK16[16] = { 0 };
    uint8_t i;
    qc_queue_portrait_4x4(BLANK16);
    /* Hide 13 OAM sprites: slots 26..38 ($DA68..$DA9B, monster name + cm/kg digits). */
    for (i = 26u; i < 39u; i++) {
        g_oam_next[i].y = 0u;
    }
}

/* Exact Bank 1 Call_001_7016 + Call_001_700a: display Q1 trophy index, monster name,
 * cm/kg stats (using exact ASM Call_000_1664 + Call_000_16a9 Bank 3 $6C13 + 2*c1f0!),
 * and 4x4 BG portrait (BG commits on current VBlank, OAM on next VBlank — exact ASM order!),
 * then advance c1f0 modulo total defeated count.
 */
static void qc_q1_show_trophy(const GameModel *m) {
    uint8_t idx = g_clear_anim.c1f0;
    uint8_t cid = (idx < 99u) ? g_qc_defeated_mons[idx] : 2u;
    uint8_t name8[8];
    uint8_t base3[3];
    uint8_t off2[2];
    uint8_t sz_hi, sz_lo, wt, c_lo, c_hi;
    uint8_t sz_cls;
    uint8_t i;
    uint8_t total = m->dungeon.quest_progress;

    if (cid < 2u || cid >= 28u) {
        cid = 2u;
    }

    /* 1. Trophy index OAM at slots 24..25 ($DA60..$DA67, Call_000_1454) */
    qc_load_oam_bytes(ASSET_BANK_3, 0x6D95u, 24u, 8u);
    qc_set_bcd_oam_digits(24u, qc_bin_to_bcd((uint8_t)(idx + 1u)), 1u);

    /* 2. Monster name OAM at slots 26..33 ($DA68..$DA87, Call_001_6a99 + Call_001_63f6) */
    gfx_read_bank_bytes(ASSET_BANK_3, (uint16_t)(0x6AF5u + ((uint16_t)(cid - 2u) << 3)), name8, 8u);
    for (i = 0u; i < 8u; i++) {
        uint8_t tile = (uint8_t)((name8[i] << 1) + 0x80u);
        uint8_t s = (uint8_t)(26u + i);
        g_oam_next[s].x    = (uint8_t)(0x58u + (uint8_t)(i << 3));
        g_oam_next[s].tile = tile;
        g_oam_next[s].attr = 0x00u;
        g_oam_next[s].y    = (tile == 0xF4u) ? 0x00u : 0x58u;
    }

    /* 3. Trophy size (cm) & weight (kg) via exact Call_000_1664 + Call_000_16a9 */
    gfx_read_bank_bytes(ASSET_BANK_3, (uint16_t)(0x6BC5u + (uint16_t)(cid - 2u) * 3u), base3, 3u);
    gfx_read_bank_bytes(ASSET_BANK_3, (uint16_t)(0x6C13u + ((uint16_t)idx << 1)), off2, 2u);
    sz_lo = qc_sm83_add_daa(base3[1], off2[0], &c_lo);
    sz_hi = qc_sm83_add_daa(base3[0], c_lo, &c_hi);
    if (c_hi != 0u) {
        sz_hi = 0x99u;
        sz_lo = 0x99u;
    }
    wt = qc_sm83_add_daa(base3[2], off2[1], &c_lo);
    if (c_lo != 0u) {
        wt = 0x99u;
    }

    /* Load 5 stat digit templates into slots 34..38 ($DA88..$DA9B, Call_000_1466) */
    qc_load_oam_bytes(ASSET_BANK_3, 0x6D9Du, 34u, 20u);
    if (sz_hi == 0u) {
        g_oam_next[34].y = 0u;
    }
    g_oam_next[34].tile = (uint8_t)(sz_hi << 1);
    qc_set_bcd_oam_digits(35u, sz_lo, (sz_hi == 0u) ? 1u : 0u);
    qc_set_bcd_oam_digits(37u, wt, 0u);
    g_oam_next[38].x = (uint8_t)(g_oam_next[38].x + 4u); /* Exact $7063: shift kg ones +4px past '.' */

    /* 4. Draw 4x4 monster portrait BG map at $9922/$9924/$9962/$9964 (Call_001_700a) */
    sz_cls = QC_MON_SIZE_CLASS[cid];
    if (sz_cls < 1u || sz_cls > 4u) {
        sz_cls = 1u;
    }
    qc_queue_portrait_4x4(QC_PORTRAIT_MAP[sz_cls - 1u]);

    /* 5. Advance trophy index modulo total defeated count */
    idx++;
    if (total == 0u || idx >= total) {
        idx = 0u;
    }
    g_clear_anim.c1f0 = idx;
}

/* Exact Bank 1 Bank1_6B95_DispatchQuestIntroByType ($C008=9, $C009=3). */
static uint8_t qc_step_intro_one_vbl(GameModel *m) {
    uint8_t qtype = m->quest.quest_type;
    uint8_t sub   = g_clear_anim.sub;

    if (qtype == QUEST_MONSTER) {
        /* Q1 ($6BA2): 0=init fall, 1=fall+16b2, 2=wait16+PCM+unmask, 3=wait32+banner+0x4D */
        if (sub == 0u) {
            qc_init_hero_fall();
        } else if (sub == 1u) {
            qc_step_hero_fall_right();
            if (g_clear_anim.sub == 2u) {
                qc_run_16b2_trophy_rng(m);
                g_clear_anim.c1f0 = 0u;
                g_clear_anim.cnt  = 0x0010u;
            }
        } else if (sub == 2u) {
            qc_step_pcm_stage();
        } else {
            return qc_step_banner_stage(0u);
        }
        return 0u;
    }

    if (qtype == QUEST_GOLD) {
        /* Q2 ($6C23): 0=init, 1=fall left, 2..4=tens bags (0x60), 5..7=ones coins (0x5F), 8=PCM, 9=banner */
        if (sub == 0u) {
            qc_init_hero_fall();
        } else if (sub == 1u) {
            uint8_t borrow = (g_clear_anim.c1f3 < 0x80u) ? 1u : 0u;
            g_clear_anim.c1f3 = (uint8_t)(g_clear_anim.c1f3 - 0x80u);
            if (borrow != 0u) {
                g_oam_next[2].x--;
                g_oam_next[3].x--;
            }
            qc_step_hero_fall_common();
        } else if (sub == 2u) {
            uint8_t bcd = qc_bin_to_bcd(m->dungeon.quest_progress);
            uint8_t tens = (uint8_t)((bcd >> 4) & 0x0Fu);
            g_clear_anim.c1f0 = tens;
            if (tens == 0u) {
                g_clear_anim.sub++;
            } else {
                uint16_t bg = (uint16_t)(0x9920u + (uint16_t)(10u - tens));
                g_clear_anim.c1f1 = (uint8_t)(bg & 0xFFu);
                g_clear_anim.c1f2 = (uint8_t)(bg >> 8);
                qc_q2_set_xvel(tens);
                qc_load_oam_bytes(ASSET_BANK_3, 0x6DB1u, 4u, 8u);
                g_clear_anim.sub++;
            }
        } else if (sub == 3u) {
            if (g_clear_anim.c1f0 == 0u) {
                g_clear_anim.sub = (uint8_t)(g_clear_anim.sub + 2u);
            } else {
                qc_q2_step_toss_pos();
                g_oam_next[4].y--;
                g_oam_next[5].y--;
                if (g_oam_next[4].y == 0x58u) {
                    g_clear_anim.sub++;
                }
            }
        } else if (sub == 4u) {
            if (qc_q2_step_spin() != 0u) {
                uint16_t bg = (uint16_t)g_clear_anim.c1f1 | ((uint16_t)g_clear_anim.c1f2 << 8);
                qc_queue_quad(bg, QC_TROPHY_QUAD[0]);
                bg = (uint16_t)(bg + 2u);
                g_clear_anim.c1f1 = (uint8_t)(bg & 0xFFu);
                g_clear_anim.c1f2 = (uint8_t)(bg >> 8);
                gb_sound_play(SND_SFX_QC_GOLD_BAG); /* 0x60 */
                g_clear_anim.c1f0--;
                if (g_clear_anim.c1f0 != 0u) {
                    g_clear_anim.c1f4++;
                    g_clear_anim.c1f5 = 0u;
                    qc_load_oam_bytes(ASSET_BANK_3, 0x6DB1u, 4u, 8u);
                }
            }
        } else if (sub == 5u) {
            uint8_t ones = (uint8_t)(qc_bin_to_bcd(m->dungeon.quest_progress) & 0x0Fu);
            if (ones == 0u) {
                g_clear_anim.c1f0 = 0u;
                g_clear_anim.sub++;
            } else {
                uint16_t bg = (uint16_t)(0x9960u + (uint16_t)(10u - ones));
                g_clear_anim.c1f0 = ones;
                g_clear_anim.c1f1 = (uint8_t)(bg & 0xFFu);
                g_clear_anim.c1f2 = (uint8_t)(bg >> 8);
                qc_q2_set_xvel(ones);
                qc_load_oam_bytes(ASSET_BANK_3, 0x6DB9u, 4u, 8u);
                g_clear_anim.sub++;
            }
        } else if (sub == 6u) {
            if ((g_clear_anim.c1f0 & 0x0Fu) == 0u) {
                g_clear_anim.cnt = 0x0020u;
                g_clear_anim.sub = (uint8_t)(g_clear_anim.sub + 2u);
            } else {
                qc_q2_step_toss_pos();
                if (g_oam_next[4].y == 0x68u) {
                    g_clear_anim.sub++;
                }
            }
        } else if (sub == 7u) {
            if (qc_q2_step_spin() != 0u) {
                uint16_t bg = (uint16_t)g_clear_anim.c1f1 | ((uint16_t)g_clear_anim.c1f2 << 8);
                qc_queue_quad(bg, QC_TROPHY_QUAD[1]);
                bg = (uint16_t)(bg + 2u);
                g_clear_anim.c1f1 = (uint8_t)(bg & 0xFFu);
                g_clear_anim.c1f2 = (uint8_t)(bg >> 8);
                gb_sound_play(SND_SFX_QC_GOLD_COIN); /* 0x5F */
                g_clear_anim.c1f0--;
                if (g_clear_anim.c1f0 != 0u) {
                    g_clear_anim.c1f4++;
                    g_clear_anim.c1f5 = 0u;
                    qc_load_oam_bytes(ASSET_BANK_3, 0x6DB9u, 4u, 8u);
                }
            }
        } else if (sub == 8u) {
            qc_step_pcm_stage();
        } else {
            return qc_step_banner_stage(0u);
        }
        return 0u;
    }

    if (qtype == QUEST_ORB) {
        /* Q3 ($6DDE): 0=init+xvel, 1=fall to Y=$60, 2=64f/orb (0x61), 3=PCM, 4=banner */
        if (sub == 0u) {
            uint8_t n = m->dungeon.quest_progress;
            uint16_t xv = 0x00AAu;
            if (n < 1u) n = 1u;
            if (n > 9u) n = 9u;
            qc_init_hero_fall();
            xv = (uint16_t)(xv - (uint16_t)(n - 1u) * 0x0055u);
            g_clear_anim.c1f4 = (uint8_t)(xv & 0xFFu);
            g_clear_anim.c1f5 = (uint8_t)(xv >> 8);
        } else if (sub == 1u) {
            uint16_t sum = (uint16_t)g_clear_anim.c1f3 + (uint16_t)g_clear_anim.c1f4;
            uint8_t carry = (uint8_t)(sum >> 8);
            uint8_t nx, ny;
            g_clear_anim.c1f3 = (uint8_t)(sum & 0xFFu);
            nx = (uint8_t)(g_oam_next[2].x + g_clear_anim.c1f5 + carry);
            g_oam_next[2].x = nx;
            g_oam_next[3].x = (uint8_t)(nx + 8u);
            ny = qc_sub_hero_y();
            if (ny != 0x60u) {
                qc_sub12_vel();
            } else {
                uint8_t n = m->dungeon.quest_progress;
                uint16_t bg;
                if (n < 1u) n = 1u;
                if (n > 9u) n = 9u;
                g_oam_next[2].tile = 0x44u;
                g_oam_next[3].tile = 0x46u;
                g_clear_anim.c1f0 = n;
                bg = (uint16_t)(0x9940u + (uint16_t)(9u - n));
                g_clear_anim.c1f1 = (uint8_t)(bg & 0xFFu);
                g_clear_anim.c1f2 = (uint8_t)(bg >> 8);
                g_clear_anim.sub++;
            }
        } else if (sub == 2u) {
            uint8_t ph;
            qc_inc_cnt();
            ph = (uint8_t)(g_clear_anim.cnt & 0x3Fu);
            if (ph == 0x18u) {
                uint8_t ox = (uint8_t)(g_oam_next[2].x - 0x16u);
                qc_load_oam_bytes(ASSET_BANK_3, 0x6DC1u, 4u, 8u);
                g_oam_next[4].x = ox;
                g_oam_next[5].x = (uint8_t)(ox + 8u);
            } else if (ph == 0x20u || ph == 0x28u) {
                uint8_t t = (uint8_t)(g_oam_next[4].tile + 4u);
                g_oam_next[4].tile = t;
                g_oam_next[5].tile = (uint8_t)(t + 2u);
            } else if (ph == 0x30u) {
                uint16_t bg = (uint16_t)g_clear_anim.c1f1 | ((uint16_t)g_clear_anim.c1f2 << 8);
                g_oam_next[4].y = 0u;
                g_oam_next[5].y = 0u;
                qc_queue_quad(bg, QC_TROPHY_QUAD[0]);
                bg = (uint16_t)(bg + 2u);
                g_clear_anim.c1f1 = (uint8_t)(bg & 0xFFu);
                g_clear_anim.c1f2 = (uint8_t)(bg >> 8);
                gb_sound_play(SND_SFX_QC_ORB_PLACE); /* 0x61 */
                g_clear_anim.c1f0--;
            } else if (ph == 0x00u) {
                if (g_clear_anim.c1f0 != 0u) {
                    uint8_t nx = (uint8_t)(g_oam_next[2].x + 0x10u);
                    g_oam_next[2].x = nx;
                    g_oam_next[3].x = (uint8_t)(nx + 8u);
                } else {
                    g_clear_anim.cnt = 0x0020u;
                    g_clear_anim.sub++;
                }
            }
        } else if (sub == 3u) {
            qc_step_pcm_stage();
        } else {
            return qc_step_banner_stage(0u);
        }
        return 0u;
    }

    /* Q4 Fairy ($6EB2): 0=init, 1=fall right ($50/$52), 2..3=fairy fly-out (0x6C), 4=PCM, 5=banner ($54/$56) */
    if (sub == 0u) {
        qc_init_hero_fall();
    } else if (sub == 1u) {
        qc_step_hero_fall_right();
        if (g_oam_next[2].tile == 0x44u) {
            g_oam_next[2].tile = 0x50u;
            g_oam_next[3].tile = 0x52u;
        }
        if (g_clear_anim.sub == 2u) {
            uint8_t n = m->dungeon.quest_progress;
            uint16_t ptr;
            if (n < 1u) n = 1u;
            if (n > 9u) n = 9u;
            /* Exact Bank 1 $6EC2 -> $6BC5 -> $6BE7: sets $C039=$0010 before fairy 1 */
            g_clear_anim.cnt  = 0x0010u;
            g_clear_anim.c1f0 = n;
            ptr = gfx_read_bank_u16(ASSET_BANK_3, (uint16_t)(0x6F4Cu + ((uint16_t)(n - 1u) << 1)));
            g_clear_anim.c1f4 = (uint8_t)(ptr & 0xFFu);
            g_clear_anim.c1f5 = (uint8_t)(ptr >> 8);
        }
    } else if (sub == 2u) {
        uint16_t ptr = (uint16_t)g_clear_anim.c1f4 | ((uint16_t)g_clear_anim.c1f5 << 8);
        uint8_t b3[3];
        uint8_t slot = (uint8_t)(20u + (uint8_t)(g_clear_anim.c1f0 << 1));
        gfx_read_bank_bytes(ASSET_BANK_3, ptr, b3, 3u);
        ptr = (uint16_t)(ptr + 3u);
        g_clear_anim.c1f1 = b3[0];
        g_clear_anim.c1f2 = b3[1];
        g_clear_anim.c1f3 = b3[2];
        g_clear_anim.c1f4 = (uint8_t)(ptr & 0xFFu);
        g_clear_anim.c1f5 = (uint8_t)(ptr >> 8);
        g_clear_anim.c1f6 = 0u;
        g_clear_anim.c1f7 = 0u;
        qc_load_oam_bytes(ASSET_BANK_3, 0x6DC9u, slot, 8u);
        gb_sound_play(SND_SFX_QC_FAIRY_POP); /* 0x6C */
        g_clear_anim.sub++;
    } else if (sub == 3u) {
        uint8_t slot = (uint8_t)(20u + (uint8_t)(g_clear_anim.c1f0 << 1));
        uint8_t b = g_clear_anim.c1f2;
        uint8_t c = g_clear_anim.c1f3;
        uint16_t sx = (uint16_t)g_clear_anim.c1f6 + (uint16_t)b;
        uint8_t carry_x = (uint8_t)(sx >> 8);
        uint8_t nx;
        uint16_t sy;
        uint8_t borrow_y;
        uint8_t ny;

        g_clear_anim.c1f6 = (uint8_t)(sx & 0xFFu);
        nx = g_oam_next[slot].x;
        if ((b & 0x80u) != 0u) {
            nx--;
        }
        nx = (uint8_t)(nx + carry_x);
        g_oam_next[slot].x = nx;
        g_oam_next[(uint8_t)(slot + 1u)].x = (uint8_t)(nx + 8u);

        sy = (uint16_t)g_clear_anim.c1f7 + (uint16_t)c;
        borrow_y = (uint8_t)(sy >> 8);
        g_clear_anim.c1f7 = (uint8_t)(sy & 0xFFu);
        ny = (uint8_t)(g_oam_next[slot].y - borrow_y);
        g_oam_next[slot].y = ny;
        g_oam_next[(uint8_t)(slot + 1u)].y = ny;

        qc_inc_cnt();
        qc_q4_flap_fairies();
        g_clear_anim.c1f1--;
        if (g_clear_anim.c1f1 == 0u) {
            g_clear_anim.c1f0--;
            if (g_clear_anim.c1f0 != 0u) {
                g_clear_anim.sub--;
            } else {
                g_clear_anim.cnt = 0x0020u;
                g_clear_anim.sub++;
            }
        }
    } else if (sub == 4u) {
        qc_step_pcm_stage();
    } else {
        return qc_step_banner_stage(1u);
    }
    return 0u;
}

/* Exact Bank 1 Bank1_6F8B_DispatchQuestEndingByType ($C008=9, $C009=4). */
static void qc_step_settled_one_vbl(const GameModel *m) {
    uint8_t qtype = m->quest.quest_type;
    if (qtype == QUEST_MONSTER) {
        if (g_clear_anim.sub == 0u) {
            qc_inc_cnt();
            if ((g_clear_anim.cnt & 0x0Fu) == 0u) {
                gb_qc_set_scanline_mask(0u);
                g_clear_anim.sub = 1u;
            }
        } else {
            uint8_t ph;
            qc_inc_cnt();
            qc_animate_standing_hero();
            ph = (uint8_t)(g_clear_anim.cnt & 0x7Fu);
            if (ph == 0x1Fu && m->dungeon.quest_progress > 0u) {
                qc_q1_begin_trophy_vram();
            } else if (ph == 0x20u && m->dungeon.quest_progress > 0u) {
                qc_q1_blank_portrait_and_hide_oam();
            } else if (ph == 0x2Au && m->dungeon.quest_progress > 0u) {
                qc_q1_show_trophy(m);
            }
        }
    } else if (qtype == QUEST_FAIRY) {
        qc_q4_flap_fairies();
        qc_inc_cnt();
        qc_animate_standing_hero();
    } else {
        qc_inc_cnt();
        qc_animate_standing_hero();
    }
}

/* -------------------------------------------------------------------------
 * Bank 19 Public Entrypoints (called via Bank 0 trampolines in dungeon_view.c)
 * ------------------------------------------------------------------------- */

uint8_t anim_clear_try_start(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              prev_run_outcome
) {
    uint8_t i;
    uint8_t cleared = 0u;
    (void)res;

    if (prev_run_outcome != RUN_ACTIVE || m->dungeon.run_outcome != RUN_CLEARED) {
        return 0u;
    }
    for (i = 0u; i < ebuf->count; i++) {
        if (ebuf->items[i].type == CN_EV_QUEST_CLEARED) {
            cleared = 1u;
            break;
        }
    }
    if (cleared == 0u) {
        return 0u;
    }

    /* Stage 0 ($0BD4-$0C10): preserve live dungeon room & sprites, copy player OAM to
     * slots 2..3 ($40/$54 OBP1 exit glow), set player rising tiles $60/$62 at slots 0..1,
     * relocate floor digits from slots 2..3 -> slots 38..39 ($DA98..$DA9F matching ASM!).
     */
    memcpy(g_oam_next, (const void *)shadow_OAM, sizeof(g_oam_next));
    g_oam_next[38] = g_oam_next[2];
    g_oam_next[39] = g_oam_next[3];

    g_oam_next[2]      = g_oam_next[0];
    g_oam_next[3]      = g_oam_next[1];
    g_oam_next[0].tile = 0x60u;
    g_oam_next[1].tile = 0x62u;
    g_oam_next[2].tile = 0x40u;
    g_oam_next[3].tile = 0x54u;
    g_oam_next[2].attr = 0x10u;
    g_oam_next[3].attr = 0x10u;

    memset(&g_clear_anim, 0, sizeof(g_clear_anim));
    g_clear_anim.active   = 1u;
    g_clear_anim.stage    = QC_STAGE_EXIT_ASCENT;
    g_clear_anim.cnt      = 0x0080u; /* Exact $0BD4: $C149 = $80 (128f @ 60 Hz) */
    g_clear_anim.started  = 0u;
    g_clear_anim.last_vbl = VBL_NOW8();
    g_anim_active         = 1u;

    /* Exact Bank 0 $0C09-$0C10: 0x00 Stop All + 0x66 Exit Door Ascent SFX */
    gb_sound_play(SND_STOP_ALL);
    gb_sound_play(SND_SFX_VICTORY);
    return 1u;
}

static uint8_t qc_tick_one_vbl(GameModel *m) {
    uint8_t st = g_clear_anim.stage;

    /* Exact Konami 1-tick OAM pipeline: commit previous tick's g_oam_next -> shadow_OAM */
    memcpy((void *)shadow_OAM, g_oam_next, sizeof(g_oam_next));

    if (st == QC_STAGE_EXIT_ASCENT) {
        if (g_oam_next[0].y < 0xF0u) {
            g_oam_next[0].y--;
            g_oam_next[1].y--;
        }
        if (g_clear_anim.cnt > 0u) {
            g_clear_anim.cnt--;
            return ANIM_TICK_RUNNING;
        }
        g_clear_anim.stage     = QC_STAGE_EXIT_FADE_OUT;
        g_clear_anim.fade_step = 0u;
        g_clear_anim.fade_cnt  = 0u;
        return ANIM_TICK_RUNNING;
    }

    if (st == QC_STAGE_EXIT_FADE_OUT) {
        /* Exact $0949/$307D: C=2 white fade-out (3f/step = 12f), then 0x00 -> sky init */
        if (qc_step_palette_fade(0u, 2u) != 0u) {
            return ANIM_TICK_RUNNING;
        }
        gb_sound_play(SND_STOP_ALL);
        g_clear_anim.stage = QC_STAGE_SKY_INIT;
        return ANIM_TICK_RUNNING;
    }

    if (st == QC_STAGE_SKY_INIT) {
        qc_load_sky_screen(m);
        g_clear_anim.stage = QC_STAGE_SKY_RUN;
        return ANIM_TICK_RUNNING;
    }

    if (st == QC_STAGE_SKY_RUN) {
        if (g_clear_anim.sub == 0u) {
            g_clear_anim.scy--;
            qc_stage_scy(g_clear_anim.scy);
            if (qc_step_palette_fade(1u, 4u) == 0u) {
                g_clear_anim.c1f0 = 0u;
                g_clear_anim.sub  = 1u;
            }
        } else if (g_clear_anim.sub == 1u) {
            g_clear_anim.scy--;
            qc_stage_scy(g_clear_anim.scy);
            if (qc_dec_cnt() == 0u) {
                g_clear_anim.fade_step = 0u;
                g_clear_anim.fade_cnt  = 0u;
                g_clear_anim.sub       = 2u;
            }
        } else if (g_clear_anim.sub == 2u) {
            g_clear_anim.scy--;
            qc_stage_scy(g_clear_anim.scy);
            if (qc_step_palette_fade(0u, 6u) == 0u) {
                g_clear_anim.sub = 3u;
            }
        } else {
            qc_load_clear_screen(m);
        }
        return ANIM_TICK_RUNNING;
    }

    if (st == QC_STAGE_INTRO_RUN) {
        if (qc_step_intro_one_vbl(m) != 0u) {
            g_clear_anim.active = 2u;
            dv_set_ov_mode(DUNGEON_OV_OUTCOME_CLEAR);
            return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_STAT_SETTLED);
        }
        return ANIM_TICK_RUNNING;
    }

    return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_STAT_SETTLED);
}

uint8_t anim_clear_tick(GameModel *m) {
    if (g_clear_anim.active != 1u) {
        return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_STAT_SETTLED);
    }
    return qc_tick_one_vbl(m);
}

/* Settled $C008=9, $C009=4 per-VBlank update (called from dungeon_view_sync when active==2). */
void anim_clear_tick_settled(const GameModel *m) {
    memcpy((void *)shadow_OAM, g_oam_next, sizeof(g_oam_next));
    qc_step_settled_one_vbl(m);
}
