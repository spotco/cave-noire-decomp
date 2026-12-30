/*
 * Cave Noire — GBDK-2020 Cartridge Entrypoint (c_src/main.c)
 *
 * Thin hardware main loop driving the portable core contract (`cn_core.h` /
 * `cn_data.h` via Bank 0 trampolines in `dungeon_view.c`) and isolated GBDK
 * view renderers (`menu_view.c`, `dungeon_view.c`).
 *
 * Persistence timing, turn orchestration, and scene lifecycle live entirely
 * inside the portable core contract — `main.c` only translates GBDK joypad
 * edges and renders VRAM/OAM from the current state.
 */

#include <gb/gb.h>
#include <stdint.h>
#include "core.h"
#include "game_model.h"
#include "cn_core.h"
#include "menu_view.h"
#include "dungeon_view.h"
#include "anim_gb.h"
#include "sound_gb.h"
#ifdef CN_ENABLE_AUTOPLAY
#include "cn_ai.h"
extern uint8_t g_ai_enabled;
extern void    gb_autoplay_init(uint8_t target_quest, uint8_t target_level);
extern uint8_t gb_autoplay_choose_input(const CnGame *g);
#endif
#ifdef CAVE_NOIRE_ENHANCED
#include "enhanced_gb.h"
#endif

/* Global game state (exported symbol `_g_game` for deterministic oracle checks
 * via `_g_model_layout` v9). Bound into `g_cn_game` without duplicating WRAM.
 */
GameModel g_game;

static CnGameData    g_cn_data;
static CnGame        g_cn_game;
static CnEvent       g_step_events[8];
static CnEventBuffer g_event_buf;

static uint8_t map_gbdk_joypad(uint8_t gb_bits) {
    uint8_t out = INPUT_NONE;
    if (gb_bits & J_RIGHT)  out |= INPUT_RIGHT;
    if (gb_bits & J_LEFT)   out |= INPUT_LEFT;
    if (gb_bits & J_UP)     out |= INPUT_UP;
    if (gb_bits & J_DOWN)   out |= INPUT_DOWN;
    if (gb_bits & J_A)      out |= INPUT_A;
    if (gb_bits & J_B)      out |= INPUT_B;
    if (gb_bits & J_SELECT) out |= INPUT_SELECT;
    if (gb_bits & J_START)  out |= INPUT_START;
    return out;
}

void main(void) {
    uint8_t last_bg_scene;
    CnStatus init_st;

    gb_core_event_buffer_init(&g_event_buf, g_step_events, 8u);
    init_st = gb_core_init(&g_cn_game, &g_cn_data, &g_game, &g_event_buf);

    /* H4 fix: never silently freeze on failed core init; if ROM data failed
     * validation (not merely SRAM I/O), signal visibly via inverted BGP and halt.
     */
    if (init_st != CN_OK && init_st != CN_ERR_IO && g_cn_game.initialized == 0u) {
        core_set_palettes(0x1Bu, 0x1Bu, 0x1Bu);
        while (1) {
            wait_vbl_done();
        }
    }

    gb_sound_init();
    /* Exact ASM 64.000 Hz Timer Overflow IRQ (src/bank_000.asm:290-316, 588-619):
     * 16,384 Hz / 256 = 64.000 Hz (TMA=0x00, TAC=0x07, every 65,536 T-states).
     * Use add_low_priority_TIM (matching ASM $00B2 leading `ei`) so VBlank OAM
     * DMA always preempts the sound driver at scanline 144 and never drifts into
     * active display.
     */
    disable_interrupts();
    add_VBL(gb_vbl_sync_palettes);
#ifdef CAVE_NOIRE_ENHANCED
    add_VBL(enh_vbl_isr);
#endif
    add_LCD(gb_lcd_qc_mask_isr);
    add_low_priority_TIM(gb_sound_timer_isr);
    TMA_REG = 0x00u;
    TAC_REG = 0x07u;
    set_interrupts(VBL_IFLAG | TIM_IFLAG);
    enable_interrupts();

    last_bg_scene = g_game.scene;
    if (g_game.scene == SCENE_TITLE) {
        gb_anim_intro_op(0u);
    } else {
        gb_menu_view_enter_scene(&g_game);
        if (g_game.scene == SCENE_GUILD) {
            gb_sound_play(SND_BGM_GUILD);
        }
    }
#ifdef CN_ENABLE_AUTOPLAY
    gb_autoplay_init(QUEST_MONSTER, 1u);
#endif

    {
        uint8_t guild_stats_page = 0u; /* 0=off, 1=Q1&Q2, 2=Q3&Q4 (Bank1_7812) */

        while (1) {
            uint8_t input;
            uint8_t prev_run_outcome;
            SndStepPrev sprev;
            CnStepResult res;

            wait_vbl_done();

            /* Active P1 combat / pre-Game-Over animation runs synchronously to completion,
             * ignoring joypad input and pausing ui.frame_ticks until settled (matching ASM).
             */
            if (g_anim_active != 0u) {
                uint8_t af = gb_anim_tick(&g_game);
                if ((af & ANIM_TICK_DONE) != 0u) {
                    if ((af & ANIM_TICK_ENTER_GUILD) != 0u) {
                        last_bg_scene = g_game.scene;
#ifdef CAVE_NOIRE_ENHANCED
                        enh_reset_quest_pick();
#endif
                        if (g_game.scene == SCENE_TITLE) {
                            gb_anim_reset();
                            gb_anim_intro_op(0u);
                            continue;
                        }
                        gb_menu_view_enter_scene(&g_game);
                    } else if ((af & ANIM_TICK_STAT_SETTLED) != 0u) {
                        g_game.dungeon.view_dirty = VIEW_DIRTY_NONE;
                    } else if ((af & ANIM_TICK_NEED_ROOM_REDRAW) != 0u ||
                        g_game.dungeon.run_outcome != RUN_ACTIVE ||
                        g_game.combat.substate != SUBSTATE_EXPLORE) {
                        if ((af & ANIM_TICK_NEED_ROOM_REDRAW) != 0u) {
                            g_game.dungeon.view_dirty |= VIEW_DIRTY_ROOM;
                        }
                        dungeon_view_sync(&g_game);
                    } else {
                        /* Normal settled animation end: room/HUD/floor already loaded;
                         * avoid LCD-off white flash by refreshing OAM directly!
                         */
                        g_game.dungeon.view_dirty = VIEW_DIRTY_NONE;
                        dungeon_view_update_sprites(&g_game);
                    }
                    if ((af & ANIM_TICK_PLAY_GAME_OVER) != 0u) {
                        gb_sound_play(SND_BGM_GAME_OVER);
                    }
                    if ((af & ANIM_TICK_PLAY_EXIT_DOOR) != 0u) {
                        gb_sound_play(SND_SFX_EXIT_APPEAR);
                        if (g_game.ui.bgm_muted == 0u) {
                            /* Match ASM Jump_000_0c39_ExitDoorAppears ($0C48 -> $0C52):
                             * 0x2D plays 1 tick (2 VBlanks) before 0x12 Exit Door BGM.
                             */
                            wait_vbl_done();
                            wait_vbl_done();
                            gb_sound_play(SND_BGM_EXIT_DOOR);
                        }
                    }
                    gb_anim_reset();
                }
                continue;
            }

            core_poll_joypad();

            /* Guild Stats Overlay (Bank1_7812: START+LEFT+B in Guild — silent in ASM) */
            if (guild_stats_page != 0u) {
                if ((g_joy_pressed & J_B) != 0u) {
                    guild_stats_page = 0u;
                    gb_menu_view_enter_scene(&g_game);
                } else if ((g_joy_pressed & (J_LEFT | J_RIGHT | J_A)) != 0u) {
                    if ((g_joy_pressed & J_A) != 0u && guild_stats_page == 2u) {
                        guild_stats_page = 0u;
                        gb_menu_view_enter_scene(&g_game);
                    } else {
                        guild_stats_page = (guild_stats_page == 1u) ? 2u : 1u;
                        gb_menu_view_show_guild_stats((uint8_t)(guild_stats_page - 1u));
                    }
                }
                continue;
            }
            if (g_game.scene == SCENE_GUILD &&
                (g_joy_held & (J_START | J_LEFT | J_B)) == (J_START | J_LEFT | J_B) &&
                (g_joy_pressed & (J_START | J_LEFT | J_B)) != 0u) {
                guild_stats_page = 1u;
                gb_menu_view_show_guild_stats(0u);
                continue;
            }

            input = map_gbdk_joypad(g_joy_pressed);
#ifdef CN_ENABLE_AUTOPLAY
            if ((input & INPUT_SELECT) != 0u) {
                g_ai_enabled = (uint8_t)(g_ai_enabled ^ 1u);
                input = INPUT_NONE;
            } else if (g_ai_enabled != 0u && input == INPUT_NONE) {
                /* Pace autoplay every 2 VBlanks so LCD/VRAM updates settle cleanly */
                if ((sys_time & 1u) == 0u) {
                    input = gb_autoplay_choose_input(&g_cn_game);
                }
            }
#endif
#ifdef CAVE_NOIRE_ENHANCED
            if (g_game.ui.auto_enabled != 0u &&
                g_enh_idle_ready != 0u &&
                input == INPUT_NONE) {
                if ((sys_time & 1u) == 0u) {
                    input = enh_choose_auto_input(&g_cn_game, &g_game);
                }
            }
#endif
            /* Exact Bank 0 Call_000_0322 ($65CB): Pause Menu Retire checks HELD START+A+B
             * (purely held state, matching ASM $C00E & $B0 == $B0 without edge gate).
             */
            if (g_game.scene == SCENE_DUNGEON &&
                g_game.combat.substate == SUBSTATE_PAUSE_MENU &&
                g_game.combat.item_menu_action == PAUSE_OPT_RETIRE &&
                (g_joy_held & (J_START | J_A | J_B)) == (J_START | J_A | J_B)) {
                input = (uint8_t)(INPUT_START | INPUT_A | INPUT_B);
            }

            {
                uint8_t qidx = (g_game.quest.quest_type >= 1u &&
                                g_game.quest.quest_type <= MODEL_QUEST_COUNT)
                    ? (uint8_t)(g_game.quest.quest_type - 1u) : 0u;
                prev_run_outcome            = g_game.dungeon.run_outcome;
                sprev.prev_bgm_muted        = g_game.ui.bgm_muted;
                sprev.prev_loadout_revealed = g_game.ui.loadout_revealed;
                sprev.prev_selected_level   = g_game.quest.selected_level[qidx];
                sprev.prev_is_dark          = g_game.dungeon.is_dark_floor;
                sprev.prev_popup_kind       = g_game.combat.popup_kind;
                sprev.prev_substate         = g_game.combat.substate;
                sprev.prev_pending_item_id  = g_game.combat.pending_item_id;
                sprev.anim_active           = 0u;
                sprev.prev_tile             = (g_game.scene == SCENE_DUNGEON &&
                                               g_game.dungeon.active_room >= 1u &&
                                               g_game.dungeon.active_room <= DUNGEON_MAX_ROOMS)
                    ? g_game.dungeon.rooms[g_game.dungeon.active_room - 1u]
                        .tiles[g_game.dungeon.player_row][g_game.dungeon.player_col]
                    : 0u;
            }
            if (g_game.scene == SCENE_DUNGEON && input != INPUT_NONE) {
                gb_anim_begin_step(&g_game, input);
            }
            gb_core_event_buffer_clear(&g_event_buf);
            (void)gb_core_step(&g_cn_game, input, &g_event_buf, &res);
            {
                uint8_t do_snd = (uint8_t)(
                    res.scene_changed != 0u ||
                    input != INPUT_NONE ||
                    g_game.ui.bgm_muted != sprev.prev_bgm_muted ||
                    g_game.ui.loadout_revealed != sprev.prev_loadout_revealed ||
                    (res.prev_scene != SCENE_DUNGEON && g_event_buf.count != 0u)
                );

                /* Render/enter new screen FIRST (with LCD off/on if needed), then
                 * trigger audio with LCD ON (matching ASM floor/scene entry order
                 * and avoiding LCD-off frame-boundary jumps at BGM onset).
                 * Only enter Bank-15 sound dispatch when an event/input occurred so
                 * idle frames never hold g_snd_lock across the 64 Hz Timer ISR.
                 */
                if (res.prev_scene == SCENE_DUNGEON) {
                    if (res.scene != SCENE_DUNGEON) {
                        gb_anim_reset();
                        gb_anim_clear_reset_all();
#ifdef CAVE_NOIRE_ENHANCED
                        if (res.scene == SCENE_GUILD || res.scene == SCENE_TITLE) {
                            enh_reset_quest_pick();
                        }
#endif
                        if (res.scene == SCENE_TITLE) {
                            /* Exact Bank 0 $031E -> $06B2: Pause Retire returns to Konami Logo */
                            last_bg_scene = SCENE_TITLE;
                            gb_anim_intro_op(0u);
                            sprev.anim_active = 1u;
                        } else if ((prev_run_outcome == RUN_GAME_OVER || prev_run_outcome == RUN_CLEARED) &&
                            gb_anim_try_start_scene(&g_game, &res, prev_run_outcome) != 0u) {
                            sprev.anim_active = 1u;
                        } else {
                            gb_menu_view_enter_scene(&g_game);
                            last_bg_scene = res.scene;
                        }
                    } else if (input != INPUT_NONE &&
                               gb_anim_try_start(&g_game, &res, &g_event_buf, input, prev_run_outcome) != 0u) {
                        sprev.anim_active = 1u;
                    } else {
                        dungeon_view_sync(&g_game);
                    }
                    if (do_snd != 0u) {
                        gb_sound_dispatch_step(&g_game, &res, &g_event_buf, input, &sprev);
                    }
                    continue;
                }

                if (res.scene == SCENE_DUNGEON) {
                    gb_core_clear_view_dirty(&g_cn_game, VIEW_DIRTY_ALL);
                    last_bg_scene = res.scene;
                    if (gb_anim_try_start_scene(&g_game, &res, prev_run_outcome) != 0u) {
                        sprev.anim_active = 1u;
                    } else {
                        dungeon_view_enter(&g_game);
                    }
                    if (do_snd != 0u) {
                        gb_sound_dispatch_step(&g_game, &res, &g_event_buf, input, &sprev);
                    }
                    continue;
                }

                if (res.scene_changed != 0u) {
#ifdef CAVE_NOIRE_ENHANCED
                    if (res.scene == SCENE_GUILD || res.scene == SCENE_TITLE) {
                        enh_reset_quest_pick();
                    }
#endif
                    /* Avoid redundant VRAM reload between paired sub-scenes on same BG */
                    bool same_bg =
                        ((last_bg_scene == SCENE_QUEST_SELECT && res.scene == SCENE_LEVEL_SELECT) ||
                         (last_bg_scene == SCENE_LEVEL_SELECT && res.scene == SCENE_QUEST_SELECT) ||
                         (last_bg_scene == SCENE_CONFIG_AVATAR && res.scene == SCENE_CONFIG_NAME) ||
                         (last_bg_scene == SCENE_CONFIG_NAME && res.scene == SCENE_CONFIG_AVATAR));
                    /* Exact Bank 0 $02DF: Title START triggers $C03D=$04 fade before Guild load */
                    if (res.prev_scene == SCENE_TITLE && res.scene == SCENE_GUILD) {
                        g_intro_anim.active = 0u;
                        gb_sound_fade_out(0x04u);
                    }
                    /* Menu confirm SFX fires immediately on button press (matching ASM),
                     * while Title -> Guild starts Guild BGM after screen load with LCD ON.
                     */
                    if (res.scene != SCENE_GUILD && do_snd != 0u) {
                        gb_sound_dispatch_step(&g_game, &res, &g_event_buf, input, &sprev);
                        do_snd = 0u;
                    }
                    if (!same_bg) {
                        gb_menu_view_enter_scene(&g_game);
                    }
                    last_bg_scene = res.scene;
                }

                if (do_snd != 0u) {
                    gb_sound_dispatch_step(&g_game, &res, &g_event_buf, input, &sprev);
                }

                if (res.scene == SCENE_TITLE && g_intro_anim.active == 2u) {
                    gb_anim_intro_op(1u);
                }

                gb_menu_view_update_sprites(&g_game);
            }
        }
    }
}
