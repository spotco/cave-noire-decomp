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
#include "sound_gb.h"

/* Global game state (exported symbol `_g_game` for deterministic oracle checks
 * via `_g_model_layout` v7). Bound into `g_cn_game` without duplicating WRAM.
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

static const uint8_t DUNGEON_THEME_BGM[4] = {
    SND_BGM_DUNGEON_0,
    SND_BGM_DUNGEON_1,
    SND_BGM_DUNGEON_2,
    SND_BGM_DUNGEON_3
};

static void dispatch_step_audio(
    const CnStepResult *res,
    const CnEventBuffer *ebuf,
    uint8_t input,
    uint8_t prev_bgm_muted
) {
    uint8_t i;

    if (res->scene_changed != 0u) {
        if (res->scene == SCENE_GUILD) {
            gb_sound_play(SND_BGM_GUILD);
        } else if (res->scene == SCENE_DUNGEON) {
            if (g_game.ui.bgm_muted == 0u) {
                gb_sound_play(DUNGEON_THEME_BGM[g_game.dungeon.theme_id & 3u]);
            } else {
                gb_sound_play(SND_STOP_ALL);
            }
        } else if (res->scene == SCENE_TITLE) {
            gb_sound_play(SND_BGM_TITLE);
        } else if (res->prev_scene == SCENE_QUEST_CONFIRM && res->scene == SCENE_CHARACTER_SHEET) {
            gb_sound_play(SND_SFX_ENTER_DUNG);
        } else if (res->prev_scene == SCENE_CONFIG_AVATAR && res->scene == SCENE_CONFIG_NAME) {
            gb_sound_play(SND_SFX_AVATAR_OK);
        } else if (res->scene == SCENE_CONFIG_MENU || res->prev_scene == SCENE_CONFIG_MENU) {
            gb_sound_play(SND_SFX_CONFIG_OK);
        } else {
            gb_sound_play(SND_SFX_CONFIRM);
        }
    } else if (res->scene == SCENE_DUNGEON && g_game.ui.bgm_muted != prev_bgm_muted) {
        /* Pause Menu Option 2 BGM toggle (exact Bank 1 $65C9 / $C112). */
        if (g_game.ui.bgm_muted != 0u) {
            gb_sound_play(SND_STOP_ALL);
        } else {
            gb_sound_play(DUNGEON_THEME_BGM[g_game.dungeon.theme_id & 3u]);
        }
    } else if (res->scene != SCENE_DUNGEON && input != INPUT_NONE) {
        if (res->scene == SCENE_LEVEL_SELECT && (input & (INPUT_UP | INPUT_DOWN)) != 0u) {
            gb_sound_play(SND_SFX_LEVEL_STEP);
        } else if (res->scene == SCENE_CONFIG_NAME && (input & INPUT_A) != 0u) {
            gb_sound_play(SND_SFX_NAME_TYPE);
        } else if ((input & (INPUT_UP | INPUT_DOWN | INPUT_LEFT | INPUT_RIGHT)) != 0u) {
            gb_sound_play(SND_SFX_CURSOR);
        } else if ((input & (INPUT_A | INPUT_B)) != 0u) {
            gb_sound_play(SND_SFX_CONFIRM);
        }
    }

    for (i = 0u; i < ebuf->count; i++) {
        const CnEvent *ev = &ebuf->items[i];
        switch (ev->type) {
            case CN_EV_QUEST_CLEARED:
                /* Exact Bank 1 $6C13 (Call_000_1566): stop BGM, play Bank 2 PCM voice, then Quest Clear BGM. */
                gb_sound_play(SND_STOP_ALL);
                gb_sound_play_pcm_bank2();
                gb_sound_play(SND_BGM_QUEST_CLEAR);
                break;
            case CN_EV_PLAYER_DIED:
                gb_sound_play(SND_STOP_ALL);
                gb_sound_play(SND_SFX_DEFEAT);
                gb_sound_play(SND_BGM_GAME_OVER);
                break;
            case CN_EV_QUEST_COMPLETED:
                gb_sound_play(SND_SFX_EXIT_APPEAR);
                break;
            case CN_EV_FLOOR_ENTERED:
                if (res->prev_scene == SCENE_DUNGEON) {
                    gb_sound_play(SND_SFX_STAIRS);
                }
                break;
            case CN_EV_HOLE_FELL:
                gb_sound_play(SND_SFX_HOLE);
                break;
            case CN_EV_WARPED:
                gb_sound_play(SND_SFX_WARP);
                break;
            case CN_EV_PLAYER_ATTACKED:
                gb_sound_play(SND_SFX_ATTACK);
                break;
            case CN_EV_MONSTER_ATTACKED:
                gb_sound_play(SND_SFX_PLAYER_HIT);
                break;
            case CN_EV_CHEST_OPENED:
                gb_sound_play(SND_SFX_CHEST_OPEN);
                break;
            case CN_EV_GOLD_PICKED_UP:
                gb_sound_play(SND_SFX_GOLD);
                break;
            case CN_EV_ITEM_PICKED_UP:
                if (ev->a >= ITEM_SWORD_1 || ev->a == ITEM_ORB || ev->a == ITEM_KEY) {
                    gb_sound_play(SND_SFX_PICKUP_RARE);
                } else {
                    gb_sound_play(SND_SFX_PICKUP_ITEM);
                }
                break;
            case CN_EV_ITEM_USED:
                if (ev->a == ITEM_FIRE || ev->a == ITEM_FAIGAA) {
                    gb_sound_play(SND_SFX_MAGIC);
                } else {
                    gb_sound_play(SND_SFX_HEAL_BUFF);
                }
                break;
            case CN_EV_ITEM_DROPPED:
                gb_sound_play(SND_SFX_DROP_ITEM);
                break;
            case CN_EV_FAIRY_RESCUED:
                gb_sound_play(SND_SFX_PICKUP_RARE);
                break;
            case CN_EV_TARGET_CHANGED:
                gb_sound_play(SND_SFX_TARGET_LOCK);
                break;
            default:
                break;
        }
    }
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
    gb_menu_view_enter_scene(&g_game);
    last_bg_scene = g_game.scene;
    if (g_game.scene == SCENE_TITLE) {
        gb_sound_play(SND_BGM_TITLE);
    } else if (g_game.scene == SCENE_GUILD) {
        gb_sound_play(SND_BGM_GUILD);
    }

    {
        uint8_t guild_stats_page = 0u; /* 0=off, 1=Q1&Q2, 2=Q3&Q4 (Bank1_7812) */

        while (1) {
            uint8_t input;
            uint8_t prev_bgm_muted;
            CnStepResult res;

            wait_vbl_done();
            gb_sound_update();
            core_poll_joypad();

            /* Guild Stats Overlay (Bank1_7812: START+LEFT+B in Guild) */
            if (guild_stats_page != 0u) {
                if ((g_joy_pressed & J_B) != 0u) {
                    guild_stats_page = 0u;
                    gb_sound_play(SND_SFX_CONFIRM);
                    gb_menu_view_enter_scene(&g_game);
                } else if ((g_joy_pressed & (J_LEFT | J_RIGHT | J_A)) != 0u) {
                    gb_sound_play(SND_SFX_CURSOR);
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
                gb_sound_play(SND_SFX_CONFIRM);
                gb_menu_view_show_guild_stats(0u);
                continue;
            }

            input = map_gbdk_joypad(g_joy_pressed);
            /* Exact Bank 0 Call_000_0322 ($65CB): Pause Menu Retire checks HELD START+A+B. */
            if (g_game.scene == SCENE_DUNGEON &&
                g_game.combat.substate == SUBSTATE_PAUSE_MENU &&
                g_game.combat.item_menu_action == PAUSE_OPT_RETIRE &&
                (g_joy_held & (J_START | J_A | J_B)) == (J_START | J_A | J_B) &&
                (g_joy_pressed & (J_START | J_A | J_B)) != 0u) {
                input = (uint8_t)(INPUT_START | INPUT_A | INPUT_B);
            }

            prev_bgm_muted = g_game.ui.bgm_muted;
            gb_core_event_buffer_clear(&g_event_buf);
            (void)gb_core_step(&g_cn_game, input, &g_event_buf, &res);
            dispatch_step_audio(&res, &g_event_buf, input, prev_bgm_muted);

            if (res.prev_scene == SCENE_DUNGEON) {
                if (res.scene != SCENE_DUNGEON) {
                    gb_menu_view_enter_scene(&g_game);
                    last_bg_scene = res.scene;
                } else {
                    dungeon_view_sync(&g_game);
                }
                continue;
            }

            if (res.scene == SCENE_DUNGEON) {
                dungeon_view_enter(&g_game);
                gb_core_clear_view_dirty(&g_cn_game, VIEW_DIRTY_ALL);
                last_bg_scene = res.scene;
                continue;
            }

            if (res.scene_changed != 0u) {
                /* Avoid redundant VRAM reload between paired sub-scenes on same BG */
                bool same_bg =
                    ((last_bg_scene == SCENE_QUEST_SELECT && res.scene == SCENE_LEVEL_SELECT) ||
                     (last_bg_scene == SCENE_LEVEL_SELECT && res.scene == SCENE_QUEST_SELECT) ||
                     (last_bg_scene == SCENE_CONFIG_AVATAR && res.scene == SCENE_CONFIG_NAME) ||
                     (last_bg_scene == SCENE_CONFIG_NAME && res.scene == SCENE_CONFIG_AVATAR));
                if (!same_bg) {
                    gb_menu_view_enter_scene(&g_game);
                }
                last_bg_scene = res.scene;
            }

            gb_menu_view_update_sprites(&g_game);
        }
    }
}
