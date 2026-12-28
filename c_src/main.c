/*
 * Cave Noire — Step 3.4 C Port Entrypoint (GBDK-2020)
 *
 * Thin hardware main loop bridging GBDK joypad/VBlank/SRAM into the platform-
 * independent GameModel / menu_logic / dungeon_engine / combat_monsters /
 * items_sram / player_world / game_turn modules and isolated view renderers.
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
#include "sram_io.h"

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

    SWITCH_ROM(CODE_BANK_FLOW);
    game_model_init(&g_game);
    SWITCH_ROM(1u);
    (void)sram_io_load_or_init(&g_game);
    menu_view_enter_scene(&g_game);
    last_bg_scene = g_game.scene;

    while (1) {
        uint8_t input;
        bool changed;

        wait_vbl_done();
        core_poll_joypad();
        input = map_gbdk_joypad(g_joy_pressed);

        if (g_game.scene == SCENE_DUNGEON) {
            WorldEvent ev = dungeon_view_step_world(&g_game, input);
            if (ev == WORLD_EVENT_QUEST_CLEARED) {
                /* Exact Bank 0 $0D75-$0D78: increment clear counter ($A026) & save unlock ($A002-$A005, $A008). */
                sram_io_record_clear(g_game.quest.quest_type, g_game.quest.quest_level);
                sram_io_save_quest_unlock(&g_game);
            }
            if (g_game.scene != SCENE_DUNGEON) {
                menu_view_enter_scene(&g_game);
                last_bg_scene = g_game.scene;
            } else {
                dungeon_view_sync(&g_game);
            }
            continue;
        }

        {
            uint8_t prev_scene = g_game.scene;
            SWITCH_ROM(CODE_BANK_FLOW);
            changed = menu_step(&g_game, input);
            SWITCH_ROM(1u);

            /* Exact Bank 0 $077E: Config Option 3 (Erase All) wipes SRAM before Avatar Select. */
            if (prev_scene == SCENE_CONFIG_MENU && g_game.scene == SCENE_CONFIG_AVATAR &&
                g_game.ui.config_option == CONFIG_OPT_ERASE) {
                sram_io_erase_all(&g_game);
            }
            /* Exact Bank 0 $07B4 ($0F20): save avatar & name only when finishing Name Entry. */
            if (prev_scene == SCENE_CONFIG_NAME && g_game.scene == SCENE_GUILD) {
                sram_io_save_profile(&g_game);
            }
            /* Exact Bank 0 $07F1 ($5F58 -> $0F68): reload quest progress & cursor on Quest Select. */
            if (prev_scene == SCENE_GUILD && g_game.scene == SCENE_QUEST_SELECT) {
                (void)sram_io_reload_quest_progress(&g_game);
            }
            /* Exact Bank 1 $60F1 ($0FA5): persist $A007/$A008 immediately on Level Select confirm. */
            if (prev_scene == SCENE_LEVEL_SELECT && g_game.scene == SCENE_QUEST_CONFIRM) {
                sram_io_save_last_quest(&g_game);
            }
            /* Exact Bank 0 $0881 ($0FCF): record attempt counter on Quest Confirm OK. */
            if (prev_scene == SCENE_QUEST_CONFIRM && g_game.scene == SCENE_CHARACTER_SHEET) {
                sram_io_record_attempt(g_game.quest.quest_type, g_game.quest.quest_level);
            }
        }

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
