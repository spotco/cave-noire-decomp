/*
 * Cave Noire — GBDK Bank 20 P6 Result Certificates, L6/L10 Crest Shrine,
 * Master Ending & Staff Roll (c_src/anim_ending_gb.c)
 *
 * Compiled into ROM Bank 20 (-Wf-bo20). Calls ONLY Bank-0 primitives
 * (GBDK OAM/vmemcpy, core_*, gfx_*, gb_sound_*) — NEVER calls another
 * banked ROM bank directly.
 *
 * ASM Provenance (verified frame-by-frame against src/bank_000.asm,
 * src/bank_001.asm, src/bank_003.asm & live PyBoy src/asm_deterministic.gb):
 *   - Stage A ($C008=9, $C009=5..6, 8): Bank 0 $098E-$09E6, Bank 1 $70BF-$7150
 *     Result / Continue Certificate (all 4 quests, levels 1..10 incl. 'M'),
 *     0x0F Guild BGM or 0x24/0x23 all-4 L6/L10 fanfare, Guildmaster mouth anim,
 *     CONTINUE? YES (0x35 -> Guild) / NO ($C03D=$18 + C=6 fade -> Title)
 *   - Stage B ($C008=9, $C009=7)      : Bank 1 $7151-$728F, Bank 0 $1E00
 *     L6 & L10 Crest Presentation + Crest Shrine, 0x62 placement SFX,
 *     YES/NO (partial) or BGP shimmer flash -> Ending (all 4 quests cleared)
 *   - Stage C ($C008=11, $C009=0..10) : Bank 0 $0A48-$0ADB, Bank 1 $7290-$741D
 *     L6 Good Ending & L10 Master Ending: Walk-Down with LIVE 60 Hz BG Tile
 *     Animation Mode 10 ($2201, $9320/$9330) + $C03D=$30 fade, Staff Roll
 *     (0x22 BGM, Bank 3 $7B32 credits, $C03D=$23 fade, 0x18 Fin), Ending Card
 *     (cloud/sparkle scroll, 448f or A dismiss) -> Title
 */

#include <gb/gb.h>
#include <stdint.h>
#include <string.h>
#include "core.h"
#include "gfx_loader.h"
#include "sound_gb.h"
#include "anim_gb.h"
#include "gen/assets_en.h"
#ifdef CAVE_NOIRE_ENHANCED
extern volatile uint8_t g_enh_ai_active;
#endif

/* Exact Bank 0 $3132 (fade-out) and $312A (fade-in) palette step tables. */
static const uint8_t END_FADE_OUT_PAL[4][2] = {
    { 0xE4u, 0xD0u },
    { 0x90u, 0x90u },
    { 0x40u, 0x40u },
    { 0x00u, 0x00u }
};

static const uint8_t END_FADE_IN_PAL[4][2] = {
    { 0x00u, 0x00u },
    { 0x40u, 0x40u },
    { 0x90u, 0x90u },
    { 0xE4u, 0xD0u }
};

/* Exact Bank 1 $7092 Guildmaster mouth/blink tile sequence (8 frames). */
static const uint8_t CERT_GM_TILES[8] = {
    0x22u, 0x22u, 0x24u, 0x22u, 0x20u, 0x24u, 0x20u, 0x20u
};

/* Exact Bank 1 $709A..$70AD & $726F..$728C Shrine crest VRAM destinations & quads. */
static const uint16_t SHRINE_CREST_ADDR[4] = {
    0x9929u, 0x98A9u, 0x98E7u, 0x98EBu
};

static const uint8_t SHRINE_CREST_QUAD[4][4] = {
    { 0x54u, 0x56u, 0x55u, 0x57u }, /* Q1 Monster */
    { 0x50u, 0x52u, 0x51u, 0x53u }, /* Q2 Gold */
    { 0x58u, 0x5Au, 0x59u, 0x5Bu }, /* Q3 Orb */
    { 0x5Cu, 0x5Eu, 0x5Du, 0x5Fu }  /* Q4 Fairy */
};

static const uint8_t SHRINE_CENTER_QUAD[4] = {
    0x60u, 0x62u, 0x61u, 0x63u      /* L10 Master center emblem at $98E9 */
};

enum {
    END_STAGE_CERT_FADEOUT   = 1u,  /* $C008=9, $C009=5 sub 0: C=6 fade-out -> cert load */
    END_STAGE_CERT_FADEIN    = 2u,  /* $C008=9, $C009=5 sub 1: C=6 fade-in */
    END_STAGE_CERT_WAIT      = 3u,  /* $C008=9, $C009=6: interactive cert (YES/NO or A->crest) */
    END_STAGE_NO_FADEOUT     = 4u,  /* $C008=9, $C009=8: C=6 white fade-out -> Title */
    END_STAGE_CREST_WAIT     = 5u,  /* $C008=9, $C009=7 sub 0: crest icon + WY=$70, wait A */
    END_STAGE_SHRINE_WAIT1   = 6u,  /* $C008=9, $C009=7 sub 1: 64f wait -> place crest + 0x62 */
    END_STAGE_SHRINE_WAIT2   = 7u,  /* $C008=9, $C009=7 sub 2: 32f wait -> flash or cursor */
    END_STAGE_SHRINE_FLASH   = 8u,  /* $C008=9, $C009=7 sub 2 (above==3): BGP shimmer, wait A */
    END_STAGE_SHRINE_CURSOR  = 9u,  /* $C008=9, $C009=7 sub 3 (above!=3): YES/NO cursor */
    END_STAGE_END_FADEOUT0   = 10u, /* $C008=11, $C009=0: C=2 fade-out -> load walk-down + Mode 10 */
    END_STAGE_END_FADEIN1    = 11u, /* $C008=11, $C009=1: C=2 fade-in */
    END_STAGE_END_WALK_PAUSE = 12u, /* $C008=11, $C009=2 sub 0: 64f pause (+ L10 bubble) -> Mode 10 ON */
    END_STAGE_END_WALK_DOWN  = 13u, /* $C008=11, $C009=2 sub 1: walk Y $40->$A8 ($C03D=$30 @ $90) */
    END_STAGE_END_WALK_FOUT  = 14u, /* $C008=11, $C009=2 sub 2: C=6 fade-out -> Mode 10 OFF, load roll */
    END_STAGE_END_ROLL_FIN   = 15u, /* $C008=11, $C009=3: C=6 fade-in -> 0x22 BGM */
    END_STAGE_END_ROLL_RUN   = 16u, /* $C008=11, $C009=4: Staff Roll scroll + Bank 3 $7B32 + $C03D=$23 */
    END_STAGE_END_ROLL_EXIT  = 17u, /* $C008=11, $C009=5: walk Y -> $A1 (0x18 Fin @ $40) */
    END_STAGE_END_CARD_FOUT0 = 18u, /* $C008=11, $C009=6..7: C=0x0C fade-out -> load L6/L10 card */
    END_STAGE_END_CARD_FIN   = 19u, /* $C008=11, $C009=8: C=0x0C fade-in -> cnt=$01C0 */
    END_STAGE_END_CARD_WAIT  = 20u, /* $C008=11, $C009=9: 448f or A dismiss, scroll clouds/sparkles */
    END_STAGE_END_CARD_FOUT1 = 21u  /* $C008=11, $C009=10: C=0x0C fade-out -> Title */
};

static void end_stage_palettes(uint8_t bgp, uint8_t obp0, uint8_t obp1) {
    disable_interrupts();
    g_vbl_bgp       = bgp;
    g_vbl_obp0      = obp0;
    g_vbl_obp1      = obp1;
    g_vbl_pal_dirty = 1u;
    enable_interrupts();
}

static void end_stage_scy(uint8_t scy) {
    disable_interrupts();
    g_vbl_scy          = scy;
    g_vbl_scx          = 0u;
    g_vbl_scroll_dirty = 1u;
    enable_interrupts();
}

/* Queue one 60 Hz Mode 10 VBlank tile update ($9320 / $9330, Call_000_2201)
 * through the existing Bank-0 VBlank ISR slot (g_vbl_tile_dst/src[0]).
 */
static void end_queue_mode10_vbl(void) {
    uint8_t s   = ++g_tile_anim_c25c;
    uint8_t off = ((s & 8u) != 0u) ? 0x10u : 0x00u;
    disable_interrupts();
    if ((s & 1u) != 0u) {
        g_vbl_tile_dst[0] = 0x9330u;
        g_vbl_tile_src[0] = &g_tile_anim_d700[0x20u + off];
    } else {
        g_vbl_tile_dst[0] = 0x9320u;
        g_vbl_tile_src[0] = &g_tile_anim_d700[off];
    }
    g_vbl_tile_cnt = 1u;
    enable_interrupts();
}

static void end_queue_quad(uint16_t vram_addr, const uint8_t q[4]) {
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

static void end_write_quad_direct(uint16_t vram_addr, const uint8_t q[4]) {
    uint8_t *dst = (uint8_t *)vram_addr;
    dst[0]  = q[0];
    dst[1]  = q[1];
    dst[32] = q[2];
    dst[33] = q[3];
}

static void end_load_oam_bytes(uint8_t bank, uint16_t gb_addr, uint8_t start_slot, uint8_t byte_len) {
    gfx_read_bank_bytes(bank, gb_addr, (uint8_t *)&g_oam_next[start_slot], byte_len);
}

/* Exact Bank 0 Call_000_3105 / Call_000_30fe palette fade step. */
static uint8_t end_step_palette_fade(uint8_t is_fade_in, uint8_t c_lim) {
    if (g_end_anim.fade_step >= 4u) {
        return 0u;
    }
    {
        uint8_t p0 = is_fade_in ? END_FADE_IN_PAL[g_end_anim.fade_step][0]
                                : END_FADE_OUT_PAL[g_end_anim.fade_step][0];
        uint8_t p1 = is_fade_in ? END_FADE_IN_PAL[g_end_anim.fade_step][1]
                                : END_FADE_OUT_PAL[g_end_anim.fade_step][1];
        end_stage_palettes(p0, p0, p1);
    }
    {
        uint8_t prev = g_end_anim.fade_cnt;
        g_end_anim.fade_cnt = (uint8_t)(prev + 1u);
        if (prev < c_lim) {
            return 1u;
        }
    }
    g_end_anim.fade_cnt = 0u;
    g_end_anim.fade_step++;
    return 1u;
}

/* Exact Bank 1 Call_001_6b46_CountEntriesAboveThreshold:
 * counts how many of the OTHER 3 quests already cleared >= `level`.
 */
static uint8_t end_count_other_cleared(const GameModel *m) {
    uint8_t qtype = m->quest.quest_type;
    uint8_t level = m->quest.quest_level;
    uint8_t i;
    uint8_t above = 0u;
    for (i = 0u; i < 4u; i++) {
        if ((uint8_t)(i + 1u) != qtype && m->quest.unlocked_level[i] > level) {
            above++;
        }
    }
    return above;
}

static uint8_t end_is_milestone_level(uint8_t level) {
    return (level == 6u || level == 10u) ? 1u : 0u;
}

static uint8_t end_trailing_spaces(const uint8_t name[8]) {
    uint8_t i;
    uint8_t tr = 0u;
    for (i = 8u; i > 0u; i--) {
        if (name[i - 1u] != 0x3Au) {
            break;
        }
        tr++;
    }
    return tr;
}

/* Exact Bank 1 $70CD..$7115: load Result / Continue Certificate screen & play BGM/fanfare. */
static void end_load_certificate_screen(const GameModel *m) {
    uint8_t level = m->quest.quest_level;
    uint8_t is_ms = end_is_milestone_level(level);
    uint8_t above = end_count_other_cleared(m);
    uint8_t i;
    uint8_t shift;

    core_lcd_off();
    core_clear_oam();
    core_set_scroll(0u, 0u, 7u, is_ms ? 0x90u : 0x70u);
    core_set_palettes(0x00u, 0x00u, 0x00u);
    g_vbl_pal_dirty    = 0u;
    g_vbl_scroll_dirty = 0u;
    g_vbl_quad_cnt     = 0u;

    /* Call_000_1da9_LoadVramExecuteCommandsLoadWord */
    gfx_decompress_rle_banked(ASSET_BANK_6, 0x8540u, 0x45C4u);
    gfx_execute_command_stream(ASSET_BANK_4, 0x4077u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_4, 0x6BA3u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_4, is_ms ? 0x6CB2u : 0x6C6Bu);

    /* Call_000_156f_InitDa00Data: 27 OAM templates ($6FE5, 108B) + level tile + centered name */
    memset(g_oam_next, 0, sizeof(g_oam_next));
    end_load_oam_bytes(ASSET_BANK_3, 0x6FE5u, 0u, 0x6Cu);
    g_oam_next[1].tile = (uint8_t)(level << 1);

    /* Call_000_1514_InitDa4eData: player name sprites at slots 19..26 ($DA4E) */
    shift = (uint8_t)((end_trailing_spaces(m->profile.name) >> 1) << 3);
    for (i = 0u; i < 8u; i++) {
        uint8_t s = (uint8_t)(19u + i);
        uint8_t t = (uint8_t)((m->profile.name[i] << 1) + 0x80u);
        g_oam_next[s].tile = t;
        if (t == 0xF4u) {
            g_oam_next[s].y = 0u;
        }
        g_oam_next[s].x = (uint8_t)(g_oam_next[s].x + shift);
    }

    if (is_ms != 0u) {
        g_oam_next[2].y = 0u;
        g_oam_next[3].y = 0u;
    }

    memcpy((void *)shadow_OAM, g_oam_next, sizeof(g_oam_next));
    core_lcd_on();

    /* Exact Bank 1 $70F0..$7115: 0x0F Guild BGM, overridden by 0x24/0x23 on all-4 L6/L10 */
    gb_sound_play(SND_BGM_GUILD);
    if (above == 3u && is_ms != 0u) {
        gb_sound_play((level == 6u) ? SND_BGM_ALL_L6_CLEAR : SND_BGM_ALL_L10_CLEAR);
    }

    g_end_anim.above     = above;
    g_end_anim.fade_step = 0u;
    g_end_anim.fade_cnt  = 0u;
    g_end_anim.stage     = END_STAGE_CERT_FADEIN;
}

/* Exact Bank 1 $7189..$71C7: load L6 / L10 Crest Shrine BG, Window, name, title & existing crests. */
static void end_load_shrine_screen(const GameModel *m) {
    uint8_t qtype = m->quest.quest_type;
    uint8_t level = m->quest.quest_level;
    uint8_t pad, count, i;
    uint8_t above = 0u;
    uint8_t banner[10];

    core_lcd_off();
    core_clear_oam();
    memset(g_oam_next, 0, sizeof(g_oam_next));
    g_vbl_pal_dirty    = 0u;
    g_vbl_scroll_dirty = 0u;
    g_vbl_quad_cnt     = 0u;

    /* Call_000_1e00_ExecuteCommandStreams */
    gfx_execute_command_stream(ASSET_BANK_4, 0x4082u);
    if (level == 10u) {
        gfx_execute_command_stream(ASSET_BANK_4, 0x4088u);
    }
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_4, 0x6CF5u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_4, 0x6DE0u);

    /* Centered 8x16 player name in Window at $9C05 (DrawPlayerNameAndHudOam) */
    pad   = (uint8_t)(end_trailing_spaces(m->profile.name) >> 1);
    count = (uint8_t)(8u - pad);
    for (i = 0u; i < count; i++) {
        uint8_t ch  = m->profile.name[i];
        uint8_t top = (ch == 0x3Au) ? 0x00u : (uint8_t)(0x80u + (ch << 1));
        uint8_t bot = (top == 0x00u) ? 0x00u : (uint8_t)(top + 1u);
        uint8_t *dst = (uint8_t *)(0x9C05u + (uint16_t)pad + (uint16_t)i);
        dst[0]  = top;
        dst[32] = bot;
    }

    /* Call_000_150b (Bank3_6E26): 5x2 rank banner at $9C42..$9C46 / $9C62..$9C66 */
    gfx_read_bank_bytes(ASSET_BANK_3, (level == 6u) ? 0x6F38u : 0x6F42u, banner, 10u);
    for (i = 0u; i < 5u; i++) {
        *(uint8_t *)(0x9C42u + i) = banner[i];
        *(uint8_t *)(0x9C62u + i) = banner[5u + i];
    }

    /* Call_001_722a_CountEntriesAboveThreshold: center L10 emblem + already-earned crests */
    if (level == 10u) {
        end_write_quad_direct(0x98E9u, SHRINE_CENTER_QUAD);
    }
    for (i = 0u; i < 4u; i++) {
        if ((uint8_t)(i + 1u) != qtype && m->quest.unlocked_level[i] > level) {
            end_write_quad_direct(SHRINE_CREST_ADDR[i], SHRINE_CREST_QUAD[i]);
            above++;
        }
    }

    g_end_anim.above = above;
    core_set_scroll(0u, 0u, 7u, (above == 3u) ? 0x68u : 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0xD0u);
    core_lcd_on();

    g_end_anim.cnt       = 0x0040u;
    g_end_anim.fade_step = 0u;
    g_end_anim.fade_cnt  = 0u;
    g_end_anim.stage     = END_STAGE_SHRINE_WAIT1;
}

/* Exact Bank 1 Bank1_7290_InitFloorTransitionScreen: Ending walk-down + Mode 10 init. */
static void end_load_walkdown_screen(const GameModel *m) {
    uint8_t level  = m->quest.quest_level;
    uint8_t avatar = m->profile.avatar;

    core_lcd_off();
    core_clear_oam();
    memset(g_oam_next, 0, sizeof(g_oam_next));
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0x00u, 0x00u, 0x00u);
    g_vbl_pal_dirty    = 0u;
    g_vbl_scroll_dirty = 0u;

    /* Call_000_1e25_ExecuteCommandStreamAndLoadWordByC102 */
    gfx_execute_command_stream(ASSET_BANK_3, 0x7B21u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_3, (level == 10u) ? 0x7992u : 0x782Fu);

    /* Call_000_15bb_CopyConditionalDataBlock: hero OAM slots 0..1 */
    end_load_oam_bytes(ASSET_BANK_3, (avatar == 0u) ? 0x706Du : 0x7075u, 0u, 8u);
    memcpy((void *)shadow_OAM, g_oam_next, sizeof(g_oam_next));

    /* Jump_000_2082_InitDataStream($0A): load BG Tile Animation Mode 10 into $D700 */
    g_tile_anim_mode = 10u;
    g_tile_anim_c259 = 0u;
    g_tile_anim_c25c = 0u;
    g_tile_anim_c25d = 0u;
    gfx_load_tile_anim_buffers(10u, g_tile_anim_d700, g_tile_anim_d800);

    core_lcd_on();

    g_end_anim.fade_step = 0u;
    g_end_anim.fade_cnt  = 0u;
    g_end_anim.cnt       = 0x0040u;
    g_end_anim.stage     = END_STAGE_END_FADEIN1;
}

/* Exact Bank 1 $7325..$7357: load Staff Roll BG, hero OAM & Bank 3 $7B32 stream pointer. */
static void end_load_staff_roll_screen(const GameModel *m) {
    uint8_t avatar = m->profile.avatar;
    uint8_t i;

    disable_interrupts();
    g_vbl_tile_cnt = 0u;
    enable_interrupts();

    core_lcd_off();
    /* Exact Call_000_0dde_ClearWramPages: clear BG+Window tilemaps ($9800-$9FFF)
     * ONLY, preserving hero walk sprite tiles loaded at $8000-$81FF by $7290!
     */
    memset((void *)0x9800u, 0, 0x0800u);
    core_clear_oam();
    memset(g_oam_next, 0, sizeof(g_oam_next));
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0x00u, 0x00u, 0x00u);
    g_vbl_pal_dirty    = 0u;
    g_vbl_scroll_dirty = 0u;

    /* Call_000_1e41_ExecuteCommandStreamsAndLoadWord */
    gfx_execute_command_stream(ASSET_BANK_6, 0x4011u);
    gfx_execute_command_stream(ASSET_BANK_3, 0x7B2Cu);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_3, 0x7B0Bu);

    /* Call_001_6aad_RepeatBgMapBlock: repeat $9800..$983F 15 times */
    for (i = 0u; i < 15u; i++) {
        memcpy((uint8_t *)(0x9840u + ((uint16_t)i << 6)), (const uint8_t *)0x9800u, 64u);
    }

    /* Call_000_15d6_CopySelectedBytesToDA00: hero at top Y=0 */
    end_load_oam_bytes(ASSET_BANK_3, (avatar == 0u) ? 0x707Du : 0x7085u, 0u, 8u);
    memcpy((void *)shadow_OAM, g_oam_next, sizeof(g_oam_next));

    core_lcd_on();

    g_end_anim.fade_step = 0u;
    g_end_anim.fade_cnt  = 0u;
    g_end_anim.scy       = 0u;
    g_end_anim.cnt       = 0u;
    g_end_anim.row_idx   = 0u;
    g_end_anim.sr_addr   = 0x7B32u;
    g_end_anim.stage     = END_STAGE_END_ROLL_FIN;
}

/* Exact Bank 1 Bank1_73C9_InitFloorBannerScreen: load L6 Good Ending or L10 Master Ending Card. */
static void end_load_ending_card_screen(const GameModel *m) {
    uint8_t level  = m->quest.quest_level;
    uint8_t avatar = m->profile.avatar;

    core_lcd_off();
    core_clear_oam();
    memset(g_oam_next, 0, sizeof(g_oam_next));
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0x00u, 0x00u, 0x00u);
    g_vbl_pal_dirty    = 0u;
    g_vbl_scroll_dirty = 0u;

    /* Call_000_1e5c_LoadScreenData + Call_000_1603_CopySelectedDataToDA00 */
    if (level == 10u) {
        gfx_execute_command_stream(ASSET_BANK_4, 0x408Eu);
        gfx_decompress_rle_with_dest_banked(ASSET_BANK_4, 0x7F40u);
        end_load_oam_bytes(ASSET_BANK_3, (avatar == 0u) ? 0x7EEBu : 0x7EF3u, 0u, 8u);
        end_load_oam_bytes(ASSET_BANK_3, 0x7ED3u, 2u, 24u);
    } else {
        gfx_execute_command_stream(ASSET_BANK_2, 0x72D0u);
        gfx_decompress_rle_with_dest_banked(ASSET_BANK_5, 0x7DC8u);
        if (avatar == 0u) {
            end_load_oam_bytes(ASSET_BANK_3, 0x7EFBu, 0u, 0x3Cu);
            end_load_oam_bytes(ASSET_BANK_3, 0x7F37u, 15u, 0x28u);
        } else {
            end_load_oam_bytes(ASSET_BANK_3, 0x7F5Fu, 0u, 0x40u);
            end_load_oam_bytes(ASSET_BANK_3, 0x7F9Fu, 16u, 0x30u);
        }
    }

    memcpy((void *)shadow_OAM, g_oam_next, sizeof(g_oam_next));
    core_lcd_on();

    g_end_anim.fade_step = 0u;
    g_end_anim.fade_cnt  = 0u;
    g_end_anim.stage     = END_STAGE_END_CARD_FIN;
}

/* Exact Bank 1 Call_001_7308: update hero walk-down tiles for slots 0..1. */
static void end_update_hero_walk_tiles(uint8_t frame_lo) {
    uint8_t t = (uint8_t)(g_end_anim.walk_base + ((frame_lo & 0x10u) >> 2));
    g_oam_next[0].tile = t;
    g_oam_next[1].tile = (uint8_t)(t + 2u);
}

/* Write one Staff Roll entry from Bank 3 `g_end_anim.sr_addr` directly to VRAM
 * via VBlank-safe `vmemcpy()` matching Call_000_2d3e / Call_000_0eb1.
 */
static void end_try_draw_staff_roll_entry(uint8_t row_idx) {
    uint8_t trig = 0u;
    uint16_t addr = g_end_anim.sr_addr;
    uint8_t hdr[2];
    uint8_t run[24];

    gfx_read_bank_bytes(ASSET_BANK_3, addr, &trig, 1u);
    if (trig == 0u || trig != row_idx) {
        return;
    }
    addr++;

    /* Parse exact 0eb1 block stream: [lo, hi, tile..., (0xFE -> lo, hi, ...)..., 0xFF] */
    for (;;) {
        uint16_t dst;
        uint8_t rlen = 0u;
        uint8_t b = 0u;
        gfx_read_bank_bytes(ASSET_BANK_3, addr, hdr, 2u);
        addr = (uint16_t)(addr + 2u);
        dst  = (uint16_t)hdr[0] | ((uint16_t)hdr[1] << 8);
        for (;;) {
            gfx_read_bank_bytes(ASSET_BANK_3, addr, &b, 1u);
            addr++;
            if (b == 0xFFu || b == 0xFEu) {
                if (rlen > 0u) {
                    vmemcpy((uint8_t *)dst, run, rlen);
                }
                if (b == 0xFFu) {
                    g_end_anim.sr_addr = addr;
                    return;
                }
                break;
            }
            if (rlen < sizeof(run)) {
                run[rlen++] = b;
            }
        }
    }
}

static uint8_t end_handle_yes_no_confirm(void) {
    if (g_end_anim.cursor == 0u) {
        gb_sound_play(SND_SFX_CONFIRM); /* Exact $09C8: 0x35 -> Guild (0x0F keeps playing!) */
        g_end_anim.active = 0u;
        return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_ENTER_GUILD);
    }
    /* Exact $09B6..$09C5: P8 $C03D Site #8 ($18) + C=6 white fade -> Title */
    gb_sound_fade_out(0x18u);
    g_end_anim.fade_step = 0u;
    g_end_anim.fade_cnt  = 0u;
    g_end_anim.stage     = END_STAGE_NO_FADEOUT;
    return ANIM_TICK_RUNNING;
}

static void end_toggle_yes_no_cursor(void) {
    uint8_t x;
    gb_sound_play(SND_SFX_CURSOR); /* Exact $14FD: 0x30 */
    g_end_anim.cursor ^= 1u;
    x = (g_end_anim.cursor == 0u) ? 0x20u : 0x60u;
    g_oam_next[2].x = x;
    g_oam_next[3].x = (uint8_t)(x + 8u);
}

/* -------------------------------------------------------------------------
 * Bank 20 Public Entrypoints (invoked via Bank 0 trampolines in dungeon_view.c)
 * ------------------------------------------------------------------------- */

uint8_t anim_ending_try_start(const GameModel *m, const CnStepResult *res, uint8_t prev_run_outcome) {
    (void)m;
    if (res->prev_scene != SCENE_DUNGEON ||
        res->scene != SCENE_GUILD ||
        prev_run_outcome != RUN_CLEARED) {
        return 0u;
    }

    /* Preserve settled Quest Clear OAM for the 28f white fade-out ($C009=5 sub 0). */
    memcpy(g_oam_next, (const void *)shadow_OAM, sizeof(g_oam_next));
    memset(&g_end_anim, 0, sizeof(g_end_anim));
    g_end_anim.active = 1u;
    g_end_anim.stage  = END_STAGE_CERT_FADEOUT;
    g_anim_active     = 1u;
    return 1u;
}

uint8_t anim_ending_tick(GameModel *m) {
    uint8_t st = g_end_anim.stage;
    uint8_t pressed;

    if (g_end_anim.active == 0u) {
        return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_ENTER_GUILD);
    }

    /* Exact Konami 1-frame OAM pipeline: commit previous tick's g_oam_next -> shadow_OAM */
    memcpy((void *)shadow_OAM, g_oam_next, sizeof(g_oam_next));

    /* Poll joypad every VBlank so rising edges are crisp on all interactive P6 stages. */
    core_poll_joypad();
    pressed = g_joy_pressed;
#ifdef CAVE_NOIRE_ENHANCED
    if (g_enh_ai_active != 0u && pressed == 0u && (sys_time & 0x0Fu) == 0u) {
        g_end_anim.cursor = 0u;
        pressed |= J_A;
    }
#endif

    switch (st) {
        case END_STAGE_CERT_FADEOUT:
            if (end_step_palette_fade(0u, 6u) == 0u) {
                end_load_certificate_screen(m);
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_CERT_FADEIN:
            if (end_step_palette_fade(1u, 6u) == 0u) {
                g_end_anim.cursor = 0u;
                g_end_anim.cnt    = 0u;
                g_end_anim.stage  = END_STAGE_CERT_WAIT;
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_CERT_WAIT: {
            uint8_t is_ms = end_is_milestone_level(m->quest.quest_level);
            /* Exact Bank 1 Call_001_7139: animate Guildmaster while hi-byte == 0 */
            g_end_anim.cnt = (uint16_t)((g_end_anim.cnt + 1u) & 0x7FFFu);
            if ((g_end_anim.cnt >> 8) == 0u) {
                g_oam_next[0].tile = CERT_GM_TILES[(g_end_anim.cnt >> 2) & 7u];
            }
            if (is_ms == 0u && (pressed & (J_RIGHT | J_LEFT)) != 0u) {
                end_toggle_yes_no_cursor();
            }
            if ((pressed & J_A) != 0u) {
                if (is_ms != 0u) {
                    /* Exact Bank 1 Bank1_7151_ClearResultOamEntries -> Crest Presentation */
                    uint8_t i;
                    uint8_t ct;
                    for (i = 1u; i <= 26u; i++) {
                        g_oam_next[i].y = 0u;
                    }
                    end_load_oam_bytes(ASSET_BANK_3, 0x7055u, 2u, 16u);
                    ct = (uint8_t)(((m->quest.quest_type - 1u) << 2) + 0x44u);
                    g_oam_next[4].tile = ct;
                    g_oam_next[5].tile = (uint8_t)(ct + 2u);
                    WY_REG = 0x70u;
                    g_end_anim.stage = END_STAGE_CREST_WAIT;
                    return ANIM_TICK_RUNNING;
                }
                return end_handle_yes_no_confirm();
            }
            return ANIM_TICK_RUNNING;
        }

        case END_STAGE_NO_FADEOUT:
            if (end_step_palette_fade(0u, 6u) == 0u) {
                m->scene = SCENE_TITLE;
                gb_sound_play(SND_STOP_ALL);
                g_end_anim.active = 0u;
                return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_ENTER_GUILD);
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_CREST_WAIT:
            if ((pressed & J_A) != 0u) {
                end_load_shrine_screen(m);
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_SHRINE_WAIT1:
            if (g_end_anim.cnt > 0u) {
                g_end_anim.cnt--;
            }
            if (g_end_anim.cnt == 0u) {
                uint8_t qidx = (m->quest.quest_type >= 1u && m->quest.quest_type <= 4u)
                    ? (uint8_t)(m->quest.quest_type - 1u) : 0u;
                end_queue_quad(SHRINE_CREST_ADDR[qidx], SHRINE_CREST_QUAD[qidx]);
                gb_sound_play(SND_SFX_CREST_PLACE); /* Exact $71D4: 0x62 */
                g_end_anim.cnt   = 0x0020u;
                g_end_anim.stage = END_STAGE_SHRINE_WAIT2;
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_SHRINE_WAIT2:
            if (g_end_anim.cnt > 0u) {
                g_end_anim.cnt--;
            }
            if (g_end_anim.cnt == 0u) {
                if (g_end_anim.above == 3u) {
                    /* Exact Bank 1 $71F6: start BGP shimmer immediately on frame cnt==0 */
                    g_end_anim.fade_step = 1u;
                    end_stage_palettes((uint8_t)(((1u & 0x0Cu) << 2) | 0xC4u), 0xE4u, 0xD0u);
                    g_end_anim.stage = END_STAGE_SHRINE_FLASH;
                } else {
                    end_load_oam_bytes(ASSET_BANK_3, 0x7065u, 2u, 8u);
                    g_end_anim.cursor = 0u;
                    g_end_anim.stage  = END_STAGE_SHRINE_CURSOR;
                }
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_SHRINE_FLASH: {
            uint8_t bgp;
            g_end_anim.fade_step++;
            bgp = (uint8_t)(((g_end_anim.fade_step & 0x0Cu) << 2) | 0xC4u);
            end_stage_palettes(bgp, 0xE4u, 0xD0u);
            if ((pressed & J_A) != 0u) {
                g_end_anim.fade_step = 0u;
                g_end_anim.fade_cnt  = 0u;
                g_end_anim.stage     = END_STAGE_END_FADEOUT0;
            }
            return ANIM_TICK_RUNNING;
        }

        case END_STAGE_SHRINE_CURSOR:
            if ((pressed & (J_RIGHT | J_LEFT)) != 0u) {
                end_toggle_yes_no_cursor();
            }
            if ((pressed & J_A) != 0u) {
                return end_handle_yes_no_confirm();
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_END_FADEOUT0:
            if (end_step_palette_fade(0u, 2u) == 0u) {
                end_load_walkdown_screen(m);
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_END_FADEIN1:
            if (end_step_palette_fade(1u, 2u) == 0u) {
                g_end_anim.stage = END_STAGE_END_WALK_PAUSE;
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_END_WALK_PAUSE:
            if (g_end_anim.cnt > 0u) {
                g_end_anim.cnt--;
            }
            if (g_end_anim.cnt != 0u) {
                if (m->quest.quest_level != 6u && g_end_anim.cnt == 0x0020u) {
                    /* Exact Bank 1 $72C8 -> $15F1: L10 Master celebration bubble */
                    end_load_oam_bytes(ASSET_BANK_3, 0x708Du, 2u, 0x6Cu);
                }
            } else {
                /* Exact Bank 1 $72CB..$72D8: enable LIVE 60 Hz Mode 10 VBlank tile anim! */
                g_end_anim.walk_base = (uint8_t)(g_oam_next[0].tile + 4u);
                g_end_anim.cnt       = 0u;
                g_end_anim.stage     = END_STAGE_END_WALK_DOWN;
                end_queue_mode10_vbl();
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_END_WALK_DOWN:
            end_queue_mode10_vbl();
            g_end_anim.cnt = (uint16_t)((g_end_anim.cnt + 1u) & 0x7FFFu);
            if ((g_end_anim.cnt & 7u) == 0u) {
                g_oam_next[0].y++;
                g_oam_next[1].y++;
                end_update_hero_walk_tiles((uint8_t)g_end_anim.cnt);
                if (g_oam_next[1].y == 0x90u) {
                    /* Exact Bank 1 $72F0: P8 $C03D Site #9 (rate $30) */
                    gb_sound_fade_out(0x30u);
                }
                if (g_oam_next[1].y == 0xA8u) {
                    g_end_anim.fade_step = 0u;
                    g_end_anim.fade_cnt  = 0u;
                    g_end_anim.stage     = END_STAGE_END_WALK_FOUT;
                }
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_END_WALK_FOUT:
            if (end_step_palette_fade(0u, 6u) == 0u) {
                end_load_staff_roll_screen(m);
            } else {
                end_queue_mode10_vbl();
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_END_ROLL_FIN:
            if (end_step_palette_fade(1u, 6u) == 0u) {
                gb_sound_play(SND_BGM_ENDING); /* Exact Bank 0 $0A8F: 0x22 */
                g_end_anim.stage = END_STAGE_END_ROLL_RUN;
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_END_ROLL_RUN: {
            uint8_t lo = (uint8_t)(g_end_anim.cnt + 1u);
            g_end_anim.cnt = (uint16_t)lo;
            if ((lo & 7u) != 0u) {
                return ANIM_TICK_RUNNING;
            }
            end_update_hero_walk_tiles(lo);
            if (g_end_anim.row_idx < 6u) {
                g_oam_next[0].y++;
                g_oam_next[1].y++;
            } else {
                g_end_anim.scy++;
                end_stage_scy(g_end_anim.scy);
            }
            if ((lo & 0x3Fu) == 0u) {
                g_end_anim.row_idx++;
                if (g_end_anim.row_idx == 0x5Eu) {
                    g_end_anim.fade_step = 0u;
                    g_end_anim.fade_cnt  = 0u;
                    g_end_anim.cnt       = (uint16_t)lo | ((uint16_t)g_end_anim.row_idx << 8);
                    g_end_anim.stage     = END_STAGE_END_ROLL_EXIT;
                    return ANIM_TICK_RUNNING;
                }
                if (g_end_anim.row_idx == 0x5Cu) {
                    /* Exact Bank 1 $7385: P8 $C03D Site #10 (rate $23) */
                    gb_sound_fade_out(0x23u);
                }
                end_try_draw_staff_roll_entry(g_end_anim.row_idx);
            }
            return ANIM_TICK_RUNNING;
        }

        case END_STAGE_END_ROLL_EXIT:
            g_end_anim.cnt = (uint16_t)((g_end_anim.cnt + 1u) & 0x7FFFu);
            if ((g_end_anim.cnt & 7u) == 0u) {
                g_oam_next[0].y++;
                g_oam_next[1].y++;
                end_update_hero_walk_tiles((uint8_t)g_end_anim.cnt);
                if (g_oam_next[1].y == 0x40u) {
                    gb_sound_play(SND_BGM_ENDING_FIN); /* Exact Bank 1 $73B9: 0x18 */
                } else if (g_oam_next[1].y == 0xA1u) {
                    g_end_anim.fade_step = 0u;
                    g_end_anim.fade_cnt  = 0u;
                    g_end_anim.stage     = END_STAGE_END_CARD_FOUT0;
                }
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_END_CARD_FOUT0:
            if (end_step_palette_fade(0u, 0x0Cu) == 0u) {
                end_load_ending_card_screen(m);
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_END_CARD_FIN:
            if (end_step_palette_fade(1u, 0x0Cu) == 0u) {
                g_end_anim.cnt   = 0x01C0u;
                g_end_anim.stage = END_STAGE_END_CARD_WAIT;
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_END_CARD_WAIT:
            if (g_end_anim.cnt > 0u) {
                g_end_anim.cnt--;
            }
            if (g_end_anim.cnt == 0u || (pressed & J_A) != 0u) {
                g_end_anim.fade_step = 0u;
                g_end_anim.fade_cnt  = 0u;
                g_end_anim.stage     = END_STAGE_END_CARD_FOUT1;
                return ANIM_TICK_RUNNING;
            }
            if ((g_end_anim.cnt & 7u) == 0u) {
                uint8_t start_s, cnt_s, k;
                if (m->quest.quest_level == 10u) {
                    start_s = 2u;  cnt_s = 6u;
                } else if (m->profile.avatar == 0u) {
                    start_s = 15u; cnt_s = 10u;
                } else {
                    start_s = 16u; cnt_s = 12u;
                }
                for (k = 0u; k < cnt_s; k++) {
                    g_oam_next[(uint8_t)(start_s + k)].x++;
                }
            }
            return ANIM_TICK_RUNNING;

        case END_STAGE_END_CARD_FOUT1:
            if (end_step_palette_fade(0u, 0x0Cu) == 0u) {
                m->scene = SCENE_TITLE;
                gb_sound_play(SND_STOP_ALL);
                g_end_anim.active = 0u;
                return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_ENTER_GUILD);
            }
            return ANIM_TICK_RUNNING;

        default:
            g_end_anim.active = 0u;
            return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_ENTER_GUILD);
    }
}
