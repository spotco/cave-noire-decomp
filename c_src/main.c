/*
 * Cave Noire — Step 3.1 C Port Entrypoint (GBDK-2020)
 *
 * Thin hardware main loop bridging GBDK joypad/VBlank into the platform-
 * independent GameModel / menu_logic state machine and menu_view renderer.
 */

#include <gb/gb.h>
#include <stdint.h>
#include "core.h"
#include "game_model.h"
#include "menu_logic.h"
#include "menu_view.h"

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
        changed = menu_step(&g_game, input);

        if (changed) {
            /* Avoid redundant VRAM reload between paired sub-scenes on same BG */
            bool same_bg =
                ((last_bg_scene == SCENE_QUEST_SELECT && g_game.scene == SCENE_LEVEL_SELECT) ||
                 (last_bg_scene == SCENE_LEVEL_SELECT && g_game.scene == SCENE_QUEST_SELECT) ||
                 (last_bg_scene == SCENE_CONFIG_AVATAR && g_game.scene == SCENE_CONFIG_NAME) ||
                 (last_bg_scene == SCENE_CONFIG_NAME && g_game.scene == SCENE_CONFIG_AVATAR) ||
                 (last_bg_scene == SCENE_ITEM_LOADOUT && g_game.scene == SCENE_DUNGEON_READY));
            if (!same_bg) {
                menu_view_enter_scene(&g_game);
            }
            last_bg_scene = g_game.scene;
        }
        menu_view_update_sprites(&g_game);
    }
}
