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

/* Global game state (exported symbol `_g_game` for deterministic oracle checks
 * via `_g_model_layout` v6). Bound into `g_cn_game` without duplicating WRAM.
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

    menu_view_enter_scene(&g_game);
    last_bg_scene = g_game.scene;

    while (1) {
        uint8_t input;
        CnStepResult res;

        wait_vbl_done();
        core_poll_joypad();
        input = map_gbdk_joypad(g_joy_pressed);

        gb_core_event_buffer_clear(&g_event_buf);
        (void)gb_core_step(&g_cn_game, input, &g_event_buf, &res);

        if (res.prev_scene == SCENE_DUNGEON) {
            if (res.scene != SCENE_DUNGEON) {
                menu_view_enter_scene(&g_game);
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
                menu_view_enter_scene(&g_game);
            }
            last_bg_scene = res.scene;
        }

        menu_view_update_sprites(&g_game);
    }
}
