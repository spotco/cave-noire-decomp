/*
 * Cave Noire — Step 2 C Port Entrypoint (GBDK-2020)
 *
 * Boots directly into Cave Noire's English screens rendered entirely in C from
 * the exported src/assets/en/ + src/assets/common/ banks (zero IPS dependency).
 *
 * Interactive controls (for inspecting Step 2 rendered screens in Gearboy/PyBoy):
 *   A / START / RIGHT : Next English screen
 *   B / LEFT          : Previous English screen
 *
 * Screens:
 *   0: Guild Menu (Call_000_1c7f_LoadVramGraphics)
 *   1: Quest Select Map (Call_000_1bc5)
 *   2: Quest Confirmation Scroll (Call_000_1bd7)
 *   3: Name Entry Grid + 8x16 EN Font (Call_000_1bf5)
 *   4: Title / Intro Banner (Call_000_1e8a)
 */

#include <gb/gb.h>
#include <stdint.h>
#include "core.h"
#include "gfx_loader.h"

#define SCREEN_COUNT 5u

static void load_screen(uint8_t idx) {
    switch (idx) {
        case 0u: gfx_load_guild_screen();         break;
        case 1u: gfx_load_quest_select_screen();  break;
        case 2u: gfx_load_quest_confirm_screen(); break;
        case 3u: gfx_load_name_entry_screen();    break;
        case 4u: gfx_load_title_banner_screen();  break;
        default: gfx_load_guild_screen();         break;
    }
}

void main(void) {
    uint8_t screen_idx = 0u;

    load_screen(screen_idx);

    while (1) {
        wait_vbl_done();
        core_poll_joypad();

        if (g_joy_pressed & (J_A | J_START | J_RIGHT)) {
            screen_idx++;
            if (screen_idx >= SCREEN_COUNT) {
                screen_idx = 0u;
            }
            load_screen(screen_idx);
        } else if (g_joy_pressed & (J_B | J_LEFT)) {
            if (screen_idx == 0u) {
                screen_idx = SCREEN_COUNT - 1u;
            } else {
                screen_idx--;
            }
            load_screen(screen_idx);
        }
    }
}
