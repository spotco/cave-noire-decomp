/*
 * Cave Noire — Compile-Time GameModel Layout Descriptor (c_src/model_layout.c)
 *
 * Emits a tiny read-only manifest in ROM Bank 0 computed by SDCC via offsetof()
 * and sizeof(). External emulator test harnesses locate `_g_model_layout` from
 * `cave_noire_c.noi` and decode field offsets dynamically, eliminating silent
 * hardcoded struct offsets and catching layout drift immediately.
 *
 * Uses 0 bytes of WRAM and keeps game_model.h / menu_logic.c completely free
 * of test-only code.
 */

#include <stddef.h>
#include <stdint.h>
#include "game_model.h"

#define MODEL_LAYOUT_VERSION 1u
#define MODEL_LAYOUT_TRAILER 0xA5u

const uint8_t g_model_layout[] = {
    'C', 'N', 'L', 'Y',                                /* 0..3: magic */
    MODEL_LAYOUT_VERSION,                              /* 4: schema version */
    (uint8_t)sizeof(GameModel),                        /* 5: sizeof(GameModel) */
    (uint8_t)offsetof(GameModel, scene),               /* 6 */
    (uint8_t)offsetof(GameModel, current_floor),       /* 7 */
    (uint8_t)offsetof(GameModel, rng_state),           /* 8 */
    (uint8_t)offsetof(GameModel, profile.avatar),      /* 9 */
    (uint8_t)offsetof(GameModel, profile.name),        /* 10 */
    (uint8_t)offsetof(GameModel, profile.name_len),    /* 11 */
    (uint8_t)offsetof(GameModel, quest.quest_type),    /* 12 */
    (uint8_t)offsetof(GameModel, quest.quest_level),   /* 13 */
    (uint8_t)offsetof(GameModel, quest.quest_target),  /* 14 */
    (uint8_t)offsetof(GameModel, quest.unlocked_level),/* 15 */
    (uint8_t)offsetof(GameModel, quest.selected_level),/* 16 */
    (uint8_t)offsetof(GameModel, stats.hp),            /* 17 */
    (uint8_t)offsetof(GameModel, stats.max_hp),        /* 18 */
    (uint8_t)offsetof(GameModel, stats.attack),        /* 19 */
    (uint8_t)offsetof(GameModel, stats.defense),       /* 20 */
    (uint8_t)offsetof(GameModel, stats.lucky),         /* 21 */
    (uint8_t)offsetof(GameModel, inventory),           /* 22 */
    (uint8_t)offsetof(GameModel, ui.guild_cursor),     /* 23 */
    (uint8_t)offsetof(GameModel, ui.map_row),          /* 24 */
    (uint8_t)offsetof(GameModel, ui.map_col),          /* 25 */
    (uint8_t)offsetof(GameModel, ui.confirm_cursor),   /* 26 */
    (uint8_t)offsetof(GameModel, ui.name_grid_row),    /* 27 */
    (uint8_t)offsetof(GameModel, ui.name_grid_col),    /* 28 */
    (uint8_t)offsetof(GameModel, ui.loadout_revealed), /* 29 */
    (uint8_t)offsetof(GameModel, ui.loadout_timer),    /* 30 */
    (uint8_t)offsetof(GameModel, ui.frame_ticks),      /* 31 */
    MODEL_LAYOUT_TRAILER                               /* 32: sentinel */
};
