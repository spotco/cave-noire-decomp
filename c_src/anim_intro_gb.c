/*
 * Cave Noire — GBDK Bank 21 P4 Konami Boot Logo, Title Logo Intro &
 * Attract-Mode Story Poem Slides (c_src/anim_intro_gb.c)
 *
 * Compiled into ROM Bank 21 (-Wf-bo21). Calls ONLY Bank-0 primitives
 * (GBDK OAM/vmemcpy, core_*, gfx_*, gb_sound_*) — NEVER calls another
 * banked ROM bank directly.
 *
 * ASM Provenance (verified frame-by-frame against src/bank_000.asm,
 * src/bank_001.asm, src/bank_003.asm & live PyBoy src/asm_deterministic.gb):
 *   - Scene $C008=0 ($060C-$063B, $1E8A, $1EA8):
 *     Konami Logo Boot Scroll: Bank 6 $4000/$42B3/$4463 in BG, blank Window
 *     sliding WY = $20 -> $D0 at 30 Hz (odd $C00B frames, 352f), 0x00 stop-all.
 *   - Scene $C008=1, $C009=0..1 ($064C-$0670, $1EBA-$203D):
 *     Title Logo Intro: Bank 5 $7E8B shimmering dark fog ($5F, $95F0 animated
 *     every 4 frames via Bank 7 $7F8F), white fade-in (C=$20, 132f), 128f hold,
 *     Bank 2 monster $16 -> $8540 Gargoyle OAM (Bank 3 $7E8B/$7E93 toggling
 *     every 32f for 128f), attack flash OAM ($7E9B) + 0x2E SFX, 96f hold, and
 *     90-frame 4-corner outward spiral reveal (Bank 2 $66E8) of the Title Screen
 *     (stored in off-screen Window VRAM $9C00..$9FFF for 0 B WRAM overhead!).
 *   - Scene $C008=1, $C009=2..4 ($0671-$0693):
 *     Settled Title Screen: 384f ($0180) idle timer; triggers 0x19 Title BGM
 *     at $C039=$0080 (256f into settled Title) and transitions to Attract Mode
 *     at $C039=$0000.
 *   - Scene $C008=2 ($0694-$06B9, Bank 1 $76CE-$7811, Bank 3 $6C47-$6D4C):
 *     4 Attract-Mode Story Poem Slides (Bank 5 $6F98..$6FAA / $7CCE..$7DA0 +
 *     Bank 3 OAM $6C69..$6D4C), staggered BGP -> OBP0 3-step fades ($00/$50/$A4,
 *     C=4), extra $01B0 hold on Slide 3, then loops back to Konami Logo ($C008=0).
 *   - Global START handler ($02D9-$02FE):
 *     Pressing START during Konami, Title Intro, or Attract Mode triggers
 *     $C03D=$04 audio fade, restores E4/E4/D0 palettes, and skips to Settled
 *     Title ($C008=1, $C009=2..4). START on Settled Title enters Guild.
 */

#include <gb/gb.h>
#include <stdint.h>
#include <string.h>
#include "core.h"
#include "gfx_loader.h"
#include "sound_gb.h"
#include "anim_gb.h"
#include "title_overlay.h"
#include "gen/assets_en.h"

#ifdef CN_ENABLE_AUTOPLAY
extern uint8_t g_ai_enabled;
#endif
#ifdef CAVE_NOIRE_ENHANCED
extern volatile uint8_t g_enh_ai_active;
#endif

AnimIntroState g_intro_anim;

/* Exact Bank 0 $312A fade-in palette table (used by Title Intro C=$20). */
static const uint8_t INTRO_FADE_IN_PAL[4][2] = {
    { 0x00u, 0x00u },
    { 0x40u, 0x40u },
    { 0x90u, 0x90u },
    { 0xE4u, 0xD0u }
};

/* Exact Bank 1 $780C (fade-in) & $780F (fade-out) Attract-Mode palette tables. */
static const uint8_t ATTRACT_FADE_IN[3]  = { 0x00u, 0x50u, 0xA4u };
static const uint8_t ATTRACT_FADE_OUT[3] = { 0xA4u, 0x50u, 0x00u };

/* Attract-Mode slide descriptors (Slides 0..3: Bank 5 cmd, Bank 5 RLE, Bank 3 OAM, len). */
typedef struct {
    uint16_t cmd_addr;
    uint16_t rle_addr;
    uint16_t oam_addr;
    uint8_t  oam_len;
} AttractSlideDesc;

static const AttractSlideDesc ATTRACT_SLIDES[4] = {
    { 0x6F98u, 0x7CCEu, 0x6C69u, 0x40u }, /* Slide 0: Call_000_1a31 */
    { 0x6F9Eu, 0x7CFFu, 0x6CA9u, 0x3Cu }, /* Slide 1: Call_000_1a52 */
    { 0x6FA4u, 0x7D43u, 0x6CE5u, 0x34u }, /* Slide 2: Call_000_1a6a */
    { 0x6FAAu, 0x7DA0u, 0x6D19u, 0x34u }  /* Slide 3: Call_000_1a82 */
};

enum {
    INTRO_STAGE_KONAMI_SCROLL = 1u, /* $C008=0, $C009=1: WY $20 -> $D0 */
    INTRO_STAGE_TITLE_INIT    = 2u, /* $C008=1, $C009=0: load fog + shadow map */
    INTRO_STAGE_TITLE_RUN     = 3u, /* $C008=1, $C009=1: sub 0..5 fog/Gargoyle/spiral */
    INTRO_STAGE_TITLE_SETTLE  = 4u, /* $C008=1, $C009=3: 1-frame settle into $C009=4 */
    INTRO_STAGE_ATTRACT_INIT  = 5u, /* $C008=2, $C009=0: load Slide 0 */
    INTRO_STAGE_ATTRACT_RUN   = 6u  /* $C008=2, $C009=1: Slides 0..3 fades & loop */
};

static void intro_stage_palettes(uint8_t bgp, uint8_t obp0, uint8_t obp1) {
    disable_interrupts();
    g_vbl_bgp       = bgp;
    g_vbl_obp0      = obp0;
    g_vbl_obp1      = obp1;
    g_vbl_pal_dirty = 1u;
    enable_interrupts();
}

static void intro_load_oam_bytes(uint8_t bank, uint16_t gb_addr, uint8_t start_slot, uint8_t byte_len) {
    gfx_read_bank_bytes(bank, gb_addr, (uint8_t *)&g_oam_next[start_slot], byte_len);
}

/* Exact Bank 0 Call_000_1ec3_CopyTilemapAndEnableLcd:
 * Loads settled Cave Noire Title Screen directly (used when START skips intro/attract).
 */
static void intro_load_settled_title(void) {
    disable_interrupts();
    g_vbl_pal_dirty = 0u;
    g_vbl_tile_cnt  = 0u;
    enable_interrupts();
    g_intro_anim.spiral_pend = 0u;

    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    memset(g_oam_next, 0, sizeof(g_oam_next));
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, 0xD0u);

    gfx_execute_command_stream(ASSET_BANK_6, 0x4000u);
    gfx_execute_command_stream(ASSET_BANK_2, 0x4055u);
    gfx_decompress_rle_banked(ASSET_BANK_5, 0x9860u, 0x7E50u);
    gfx_execute_command_stream(ASSET_BANK_5, 0x404Au);
    gfx_copy_raw_banked(ASSET_BANK_2, 0x99E3u, 0x4002u, 14u); /* "PUSH START KEY" */
    gfx_copy_raw_banked(ASSET_BANK_2, 0x9964u, 0x401Au, 12u); /* "©KONAMI 1991" */
    core_lcd_on();
    title_overlay_apply(0x9800u);
}

/* Exact Bank 0 $1EBA ($1ECC + $1EE2 + $0E37):
 * Initializes shimmering dark-fog screen + loads Cave Noire Title shadow map
 * into off-screen Window VRAM $9C00..$9FFF (WY=$90 -> hidden, 0 B WRAM cost!).
 */
static void intro_load_title_intro_screen(void) {
    disable_interrupts();
    g_vbl_pal_dirty = 0u;
    g_vbl_tile_cnt  = 0u;
    enable_interrupts();

    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    memset(g_oam_next, 0, sizeof(g_oam_next));
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0x00u, 0x00u, 0x00u);

    /* Call_000_196a_ExecuteCommandStream4000 */
    gfx_execute_command_stream(ASSET_BANK_6, 0x4000u);

    /* Call_000_1a03: monster class $16 (4 tiles @ Bank 2 $5122) -> VRAM tile $54 ($8540) */
    gfx_copy_raw_banked(ASSET_BANK_2, 0x8540u, 0x5122u, 64u);
    gfx_execute_command_stream(ASSET_BANK_2, 0x4055u);

    /* Decompress Title Screen map into hidden Window tilemap $9C00..$9FFF (mirrors $C800) */
    gfx_decompress_rle_banked(ASSET_BANK_5, 0x9C60u, 0x7E50u);
    gfx_copy_raw_banked(ASSET_BANK_2, 0x9DE3u, 0x4002u, 14u);
    gfx_copy_raw_banked(ASSET_BANK_2, 0x9D64u, 0x401Au, 12u);

    /* Fill visible BG $9800..$9A3F with dark fog tile $5F (Bank 5 $7E8B) + $404A tiles */
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_5, 0x7E8Bu);
    gfx_execute_command_stream(ASSET_BANK_5, 0x404Au);

    /* Call_000_2082(0): load Bank 7 $7F8F 4-frame dark fog into g_tile_anim_d800 */
    gfx_load_tile_anim_buffers(0u, g_tile_anim_d700, g_tile_anim_d800);

    core_lcd_on();
    title_overlay_apply(0x9C00u);

    g_intro_anim.stage       = INTRO_STAGE_TITLE_RUN;
    g_intro_anim.sub         = 0u;
    g_intro_anim.fade_step   = 0u;
    g_intro_anim.fade_cnt    = 0u;
    g_intro_anim.spiral_idx  = 0xFFu;
    g_intro_anim.spiral_pend = 0u;
    g_intro_anim.anim_cnt    = 0u;
    g_intro_anim.anim_tog    = 0u;
    g_intro_anim.fog_cnt     = 1u; /* Match ASM $C009=0 first VBlank $20cd increment */
    g_intro_anim.cnt         = 0u;
    memset(g_intro_anim.oam_stage, 0, sizeof(g_intro_anim.oam_stage));
}

/* Exact Bank 1 $76CE / $76F0 / $76FF / $770E: load Attract-Mode Slide `idx` (0..3). */
static void intro_load_attract_slide(uint8_t idx) {
    const AttractSlideDesc *d = &ATTRACT_SLIDES[idx];

    disable_interrupts();
    g_vbl_pal_dirty = 0u;
    g_vbl_tile_cnt  = 0u;
    enable_interrupts();

    core_lcd_off();
    if (idx == 0u) {
        core_clear_vram();
        core_clear_oam();
        core_set_scroll(0u, 0u, 7u, 0x90u);
        core_set_palettes(0x00u, 0x00u, 0x00u);
    } else {
        /* Exact $76F0/$76FF/$770E: clear BG tilemap $9800-$9BFF & OAM ONLY,
         * preserving shared Bank 6 $4AAE poem font tiles loaded on Slide 0!
         */
        memset((void *)0x9800u, 0, 0x0400u);
    }
    memset(g_oam_next, 0, sizeof(g_oam_next));

    gfx_execute_command_stream(ASSET_BANK_5, d->cmd_addr);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_5, d->rle_addr);
    if (idx == 0u) {
        gfx_execute_command_stream(ASSET_BANK_6, 0x4AAEu);
    }
    intro_load_oam_bytes(ASSET_BANK_3, d->oam_addr, 0u, d->oam_len);
    if (idx == 0u) {
        memcpy((void *)shadow_OAM, g_oam_next, sizeof(g_oam_next));
    }

    core_lcd_on();
}

/* Exact Bank 0 Call_000_20cd_UpdateTileAnimations (mode 0 -> dark fog tile $5F at $95F0). */
static void intro_queue_fog_tile_vbl(void) {
    uint8_t s = ++g_intro_anim.fog_cnt;
    if ((s & 3u) == 3u) {
        disable_interrupts();
        g_vbl_tile_dst[0] = 0x95F0u;
        g_vbl_tile_src[0] = &g_tile_anim_d800[((s >> 2) & 3u) << 4];
        g_vbl_tile_cnt    = 1u;
        enable_interrupts();
    }
}

/* Exact Bank 0 Call_000_30fe_UpdatePaletteFade312a (fade-in with C=c_lim). */
static uint8_t intro_step_title_fade_in(uint8_t c_lim) {
    if (g_intro_anim.fade_step >= 4u) {
        return 0u;
    }
    {
        uint8_t p0 = INTRO_FADE_IN_PAL[g_intro_anim.fade_step][0];
        uint8_t p1 = INTRO_FADE_IN_PAL[g_intro_anim.fade_step][1];
        intro_stage_palettes(p0, p0, p1);
    }
    {
        uint8_t prev = g_intro_anim.fade_cnt;
        g_intro_anim.fade_cnt = (uint8_t)(prev + 1u);
        if (prev < c_lim) {
            return 1u;
        }
    }
    g_intro_anim.fade_cnt = 0u;
    g_intro_anim.fade_step++;
    return 1u;
}

/* Exact Bank 1 $77D5-$7811 Attract-Mode 3-step BGP/OBP0 fade (C=4 -> 5f per step).
 *   mode == 1: BGP fade-in  ($00, $50, $A4), OBP0 stays $00
 *   mode == 2: OBP0 fade-in ($00, $50, $A4), BGP stays $A4
 *   mode == 0: BGP & OBP0 fade-out ($A4, $50, $00)
 * Returns 1 while fading (carry set in ASM), 0 when all 3 steps complete.
 */
static uint8_t intro_step_attract_fade(uint8_t mode) {
    uint8_t st = g_intro_anim.fade_step;
    uint8_t p;

    if (st >= 3u) {
        return 0u;
    }
    p = (mode == 0u) ? ATTRACT_FADE_OUT[st] : ATTRACT_FADE_IN[st];
    if (mode == 1u) {
        intro_stage_palettes(p, 0x00u, 0x00u);
    } else if (mode == 2u) {
        intro_stage_palettes(0xA4u, p, 0x00u);
    } else {
        intro_stage_palettes(p, p, 0x00u);
    }

    {
        uint8_t prev = g_intro_anim.fade_cnt;
        g_intro_anim.fade_cnt = (uint8_t)(prev + 1u);
        if (prev < 4u) {
            return 1u;
        }
    }
    g_intro_anim.fade_cnt = 0u;
    g_intro_anim.fade_step++;
    return 1u;
}

/* Exact Bank 0 Call_000_1fbb_SetCenteredRectCorners:
 * Advances spiral_idx ($C252) to next valid (d < 10, e < 9) entry in Bank 2 $66E8
 * and queues the 4 symmetric tile offsets for VBlank copy ($9C00+off -> $9800+off).
 */
static void intro_queue_spiral_step(void) {
    uint8_t d, e;
    for (;;) {
        uint8_t b = 0u;
        g_intro_anim.spiral_idx++;
        gfx_read_bank_bytes(ASSET_BANK_2, (uint16_t)(0x66E8u + (uint16_t)g_intro_anim.spiral_idx), &b, 1u);
        e = (uint8_t)(b & 0x0Fu);
        d = (uint8_t)(b >> 4);
        if (d < 10u && e < 9u) {
            break;
        }
    }
    g_intro_anim.spiral_off[0] = (uint16_t)(((uint16_t)(e + 9u) << 5) + (uint16_t)(d + 10u));
    g_intro_anim.spiral_off[1] = (uint16_t)(((uint16_t)(8u - e) << 5) + (uint16_t)(9u - d));
    g_intro_anim.spiral_off[2] = (uint16_t)(((uint16_t)(e + 9u) << 5) + (uint16_t)(9u - d));
    g_intro_anim.spiral_off[3] = (uint16_t)(((uint16_t)(8u - e) << 5) + (uint16_t)(d + 10u));
    g_intro_anim.spiral_pend   = 1u;
}

static void intro_flush_spiral_vram(void) {
    uint8_t k;
    for (k = 0u; k < 4u; k++) {
        uint16_t off = g_intro_anim.spiral_off[k];
        uint8_t val;
        while ((STAT_REG & 0x02u) != 0u) {}
        val = *(const uint8_t *)(0x9C00u + off);
        while ((STAT_REG & 0x02u) != 0u) {}
        *(uint8_t *)(0x9800u + off) = val;
    }
    g_intro_anim.spiral_pend = 0u;
}

/* Exact Bank 1 Call_001_776c_HandleSpecialMapConditions:
 * Returns 1 while current Attract slide is still running, 0 when cnt hits 0.
 */
static uint8_t intro_tick_attract_slide(void) {
    uint16_t cnt = g_intro_anim.cnt;

    if (cnt == 0x0178u) {
        if (intro_step_attract_fade(1u) != 0u) {
            return 1u;
        }
        g_intro_anim.fade_step = 0u;
        g_intro_anim.cnt--;
        return 1u;
    }
    if (cnt == 0x0160u) {
        if (intro_step_attract_fade(2u) != 0u) {
            return 1u;
        }
        g_intro_anim.fade_step = 0u;
        g_intro_anim.cnt--;
        return 1u;
    }
    if (cnt == 0x0018u) {
        if (intro_step_attract_fade(0u) != 0u) {
            return 1u;
        }
    }

    if (g_intro_anim.sub == 4u && cnt == 0x00F0u) {
        if (g_intro_anim.slide3_cnt > 0u) {
            g_intro_anim.slide3_cnt--;
        }
        if (g_intro_anim.slide3_cnt != 0u) {
            return 1u;
        }
        g_intro_anim.cnt--;
        return 1u;
    }

    g_intro_anim.cnt--;
    return (g_intro_anim.cnt != 0u) ? 1u : 0u;
}

/* -------------------------------------------------------------------------
 * Bank 21 Public Entrypoints (invoked via Bank 0 trampolines in dungeon_view.c)
 * ------------------------------------------------------------------------- */

/* Exact Bank 0 $0614-$0632 ($196A + $1E8A + $0274 + $0E37 + 0x00):
 * Starts Konami Logo Boot Scroll ($C008=0, $C009=0..1, WY=$20 -> $D0).
 */
static void anim_intro_start_konami(void) {
    disable_interrupts();
    g_vbl_pal_dirty    = 0u;
    g_vbl_scroll_dirty = 0u;
    g_vbl_quad_cnt     = 0u;
    g_vbl_tile_cnt     = 0u;
    enable_interrupts();

    core_lcd_off();
    core_clear_vram();
    core_clear_oam();
    memset(g_oam_next, 0, sizeof(g_oam_next));
    core_set_scroll(0u, 0u, 7u, 0x20u);
    core_set_palettes(0xE4u, 0xE4u, 0xE4u);

    gfx_execute_command_stream(ASSET_BANK_6, 0x4000u);
    gfx_execute_command_stream(ASSET_BANK_6, 0x42B3u);
    gfx_decompress_rle_with_dest_banked(ASSET_BANK_6, 0x4463u);

    core_lcd_on();
    gb_sound_play(SND_STOP_ALL);

    memset(&g_intro_anim, 0, sizeof(g_intro_anim));
    g_intro_anim.active   = 1u;
    g_intro_anim.stage    = INTRO_STAGE_KONAMI_SCROLL;
    g_intro_anim.wy       = 0x20u;
    g_intro_anim.c00b_odd = 0u; /* Exact 353f Konami scroll matching ASM $C008=0 */
    g_anim_active         = 1u;
}

uint8_t anim_intro_tick(void) {
    uint8_t pressed;

    if (g_intro_anim.active != 1u) {
        return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_STAT_SETTLED);
    }

    /* Apply staged VBlank WY / spiral tiles FIRST at LY=144 right after wait_vbl_done(),
     * BEFORE OAM memcpy so Row 0/1 (y=0..15) spiral tiles never miss VBlank!
     */
    if (g_intro_anim.stage == INTRO_STAGE_KONAMI_SCROLL) {
        WY_REG = g_intro_anim.wy;
    } else if (g_intro_anim.spiral_pend != 0u) {
        intro_flush_spiral_vram();
    }

    /* Exact Konami OAM pipeline: commit g_oam_next -> shadow_OAM, and advance
     * 2-stage Title Intro OAM buffer (oam_stage -> g_oam_next[0..3]).
     */
    memcpy((void *)shadow_OAM, g_oam_next, sizeof(g_oam_next));
    if (g_intro_anim.stage == INTRO_STAGE_TITLE_RUN || g_intro_anim.stage == INTRO_STAGE_TITLE_SETTLE) {
        memcpy(g_oam_next, g_intro_anim.oam_stage, sizeof(g_intro_anim.oam_stage));
    }

    core_poll_joypad();
    pressed = g_joy_pressed;

#ifdef CN_ENABLE_AUTOPLAY
    if (g_ai_enabled != 0u &&
        g_intro_anim.stage == INTRO_STAGE_KONAMI_SCROLL &&
        g_intro_anim.wy >= 0x22u) {
        pressed |= J_START;
    }
#endif
#ifdef CAVE_NOIRE_ENHANCED
    if (g_enh_ai_active != 0u && pressed == 0u && (sys_time & 0x0Fu) == 0u) {
        pressed |= J_START;
    }
#endif

    switch (g_intro_anim.stage) {
        case INTRO_STAGE_KONAMI_SCROLL:
            if (g_intro_anim.wy >= 0xD0u) {
                g_intro_anim.stage = INTRO_STAGE_TITLE_INIT;
            } else {
                g_intro_anim.c00b_odd ^= 1u;
                if (g_intro_anim.c00b_odd != 0u) {
                    g_intro_anim.wy++;
                }
            }
            break;

        case INTRO_STAGE_TITLE_INIT:
            intro_load_title_intro_screen();
            break;

        case INTRO_STAGE_TITLE_RUN:
            intro_queue_fog_tile_vbl();
            switch (g_intro_anim.sub) {
                case 0u: /* $1F41: white fade-in C=$20 (132f) -> cnt=$0080 */
                    if (intro_step_title_fade_in(0x20u) == 0u) {
                        g_intro_anim.cnt = 0x0080u;
                        g_intro_anim.sub = 1u;
                    }
                    break;

                case 1u: /* $1F4C: 128f hold */
                    g_intro_anim.cnt--;
                    if (g_intro_anim.cnt == 0u) {
                        g_intro_anim.sub = 2u;
                    }
                    break;

                case 2u: /* $1F52: show Gargoyle OAM ($7E8B -> $DA08), cnt=$0080 */
                    gfx_read_bank_bytes(ASSET_BANK_3, 0x7E8Bu, &g_intro_anim.oam_stage[8], 8u);
                    g_intro_anim.cnt = 0x0080u;
                    g_intro_anim.sub = 3u;
                    break;

                case 3u: /* $1F5B: 128f blink every 32f, then $7E9B + 0x2E SFX -> cnt=$0060 */
                    g_intro_anim.cnt--;
                    if (g_intro_anim.cnt == 0u) {
                        gfx_read_bank_bytes(ASSET_BANK_3, 0x7E9Bu, &g_intro_anim.oam_stage[0], 8u);
                        gb_sound_play(SND_SFX_ATTACK); /* Exact $1F96: 0x2E Title intro accent! */
                        g_intro_anim.cnt = 0x0060u;
                        g_intro_anim.sub = 4u;
                    } else {
                        g_intro_anim.anim_cnt++;
                        if ((g_intro_anim.anim_cnt & 0x1Fu) == 0u) {
                            g_intro_anim.anim_tog ^= 1u;
                            gfx_read_bank_bytes(
                                ASSET_BANK_3,
                                (g_intro_anim.anim_tog == 0u) ? 0x7E8Bu : 0x7E93u,
                                &g_intro_anim.oam_stage[8],
                                8u
                            );
                        }
                    }
                    break;

                case 4u: /* $1F4C: 96f hold after 0x2E accent */
                    g_intro_anim.cnt--;
                    if (g_intro_anim.cnt == 0u) {
                        g_intro_anim.sub = 5u;
                    }
                    break;

                case 5u: /* $1FA0: 90-frame 4-corner outward spiral reveal */
                    intro_queue_spiral_step();
                    if (g_intro_anim.spiral_idx >= 0x67u) {
                        g_intro_anim.sub   = 0xFFu;
                        g_intro_anim.stage = INTRO_STAGE_TITLE_SETTLE;
                    } else if (g_intro_anim.spiral_idx >= 0x04u) {
                        g_intro_anim.oam_stage[0]  = 0u;
                        g_intro_anim.oam_stage[4]  = 0u;
                        g_intro_anim.oam_stage[8]  = 0u;
                        g_intro_anim.oam_stage[12] = 0u;
                    }
                    break;

                default:
                    g_intro_anim.stage = INTRO_STAGE_TITLE_SETTLE;
                    break;
            }
            break;

        case INTRO_STAGE_TITLE_SETTLE:
            /* Final 4 spiral tiles just flushed at top of this tick (matching ASM $C009=3
             * VBlank $2d57). Wait 1 display frame so frame 577 renders all 360 tiles before
             * transitioning cleanly to Settled Title ($C008=1, $C009=4).
             */
            if (g_intro_anim.sub == 0xFFu) {
                disable_interrupts();
                g_vbl_tile_cnt = 0u;
                enable_interrupts();
                g_intro_anim.sub = 0xFEu;
                break;
            }
            g_intro_anim.active = 2u;
            g_intro_anim.cnt    = 0x0180u;
            g_anim_active       = 0u;
            return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_STAT_SETTLED);

        case INTRO_STAGE_ATTRACT_INIT:
            intro_load_attract_slide(0u);
            g_intro_anim.sub       = 0u;
            g_intro_anim.fade_step = 0u;
            g_intro_anim.fade_cnt  = 0u;
            g_intro_anim.stage     = INTRO_STAGE_ATTRACT_RUN;
            break;

        case INTRO_STAGE_ATTRACT_RUN:
            if (g_intro_anim.sub == 0u) {
                g_intro_anim.fade_step = 0u;
                g_intro_anim.fade_cnt  = 0u;
                g_intro_anim.cnt       = 0x0178u;
                g_intro_anim.sub       = 1u;
            } else if (intro_tick_attract_slide() == 0u) {
                if (g_intro_anim.sub < 4u) {
                    intro_load_attract_slide(g_intro_anim.sub);
                    g_intro_anim.fade_step = 0u;
                    g_intro_anim.fade_cnt  = 0u;
                    g_intro_anim.cnt       = 0x0178u;
                    if (g_intro_anim.sub == 3u) {
                        g_intro_anim.slide3_cnt = 0x01B0u;
                    }
                    g_intro_anim.sub++;
                } else {
                    /* Exact $06B2: Attract Mode loops back to Konami Logo ($C008=0)! */
                    anim_intro_start_konami();
                    return ANIM_TICK_RUNNING;
                }
            }
            break;

        default:
            anim_intro_start_konami();
            return ANIM_TICK_RUNNING;
    }

    /* Exact Bank 0 $02D9-$02FE: START during Konami, Title Intro, or Attract Mode
     * triggers $C03D=$04 audio fade, restores E4/E4/D0 palettes, and skips directly
     * to Settled Title ($C008=1, $C009=2..4).
     */
    if ((pressed & J_START) != 0u) {
        gb_sound_fade_out(0x04u);
        intro_load_settled_title();
        g_intro_anim.active = 2u;
        g_intro_anim.cnt    = 0x0180u;
        g_anim_active       = 0u;
        return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_STAT_SETTLED);
    }

    return ANIM_TICK_RUNNING;
}

/* Exact Bank 0 $067E-$0691: Settled Title Screen ($C008=1, $C009=4) idle timer.
 * Fires 0x19 Title BGM when cnt == $0080 (256f into settled Title), and enters
 * Attract Mode ($C008=2) when cnt reaches 0 (384f into settled Title).
 */
static void anim_intro_tick_settled(void) {
    if (g_intro_anim.active != 2u) {
        return;
    }
    if (g_intro_anim.cnt == 0x0080u) {
        gb_sound_play(SND_BGM_TITLE);
    }
    if (g_intro_anim.cnt > 0u) {
        g_intro_anim.cnt--;
    }
    if (g_intro_anim.cnt == 0u) {
        g_intro_anim.active = 1u;
        g_intro_anim.stage  = INTRO_STAGE_ATTRACT_INIT;
        g_anim_active       = 1u;
    }
}

void anim_intro_op(uint8_t op) {
    if (op == 0u) {
        anim_intro_start_konami();
    } else {
        anim_intro_tick_settled();
    }
}
