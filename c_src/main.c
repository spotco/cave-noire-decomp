/*
 * Cave Noire — Step 3.3 C Port Entrypoint (GBDK-2020)
 *
 * Thin hardware main loop bridging GBDK joypad/VBlank into the platform-
 * independent GameModel / menu_logic / dungeon_engine / player_world modules
 * and isolated menu_view / dungeon_view renderers.
 */

#include <gb/gb.h>
#include <stdint.h>
#include "core.h"
#include "game_model.h"
#include "menu_logic.h"
#include "menu_view.h"
#include "dungeon_engine.h"
#include "player_world.h"
#include "dungeon_view.h"

/* Global game state (exported symbol `_g_game` for deterministic oracle checks). */
GameModel g_game;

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

    game_model_init(&g_game);
    menu_view_enter_scene(&g_game);
    last_bg_scene = g_game.scene;

    while (1) {
        uint8_t input;
        bool changed;

        wait_vbl_done();
        core_poll_joypad();
        input = map_gbdk_joypad(g_joy_pressed);

        if (g_game.scene == SCENE_DUNGEON) {
            (void)dungeon_view_step_world(&g_game, input);
            if (g_game.scene != SCENE_DUNGEON) {
                menu_view_enter_scene(&g_game);
                last_bg_scene = g_game.scene;
            } else {
                dungeon_view_sync(&g_game);
            }
            continue;
        }

        changed = menu_step(&g_game, input);

        if (g_game.scene == SCENE_DUNGEON_READY) {
            if (dungeon_view_try_enter_floor(&g_game)) {
                dungeon_view_enter(&g_game);
                g_game.dungeon.view_dirty = VIEW_DIRTY_NONE;
            } else {
                menu_view_enter_scene(&g_game);
            }
            last_bg_scene = g_game.scene;
            continue;
        }

        if (changed) {
            /* Avoid redundant VRAM reload between paired sub-scenes on same BG */
            bool same_bg =
                ((last_bg_scene == SCENE_QUEST_SELECT && g_game.scene == SCENE_LEVEL_SELECT) ||
                 (last_bg_scene == SCENE_LEVEL_SELECT && g_game.scene == SCENE_QUEST_SELECT) ||
                 (last_bg_scene == SCENE_CONFIG_AVATAR && g_game.scene == SCENE_CONFIG_NAME) ||
                 (last_bg_scene == SCENE_CONFIG_NAME && g_game.scene == SCENE_CONFIG_AVATAR));
            if (!same_bg) {
                if (g_game.scene == SCENE_DUNGEON) {
                    dungeon_view_enter(&g_game);
                    g_game.dungeon.view_dirty = VIEW_DIRTY_NONE;
                } else {
                    menu_view_enter_scene(&g_game);
                }
            }
            last_bg_scene = g_game.scene;
        }

        if (g_game.scene == SCENE_DUNGEON) {
            dungeon_view_update_sprites(&g_game);
        } else {
            menu_view_update_sprites(&g_game);
        }
    }
}
