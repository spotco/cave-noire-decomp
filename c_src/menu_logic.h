/*
 * Cave Noire — Platform-Independent Menu & Game Flow Logic (c_src/menu_logic.h)
 *
 * Pure C99 state machine with ZERO GBDK/hardware dependencies.
 */

#ifndef CAVE_NOIRE_MENU_LOGIC_H
#define CAVE_NOIRE_MENU_LOGIC_H

#include <stdint.h>
#include <stdbool.h>
#include "game_model.h"

void        game_model_init(GameModel *m);
uint8_t     quest_target_for(uint8_t quest_type, uint8_t level);
PlayerStats base_stats_for_level(uint8_t level);
uint8_t     quest_kind_from_map_pos(uint8_t row, uint8_t col);
void        quest_map_pos_from_kind(uint8_t quest_type, uint8_t *out_row, uint8_t *out_col);
void        menu_ensure_default_name(PlayerProfile *profile);
void        menu_roll_starting_inventory(GameModel *m);
uint8_t     menu_name_grid_char(uint8_t row, uint8_t col);

/* Advances the menu state machine by one frame with newly-pressed InputBits.
 * Returns true if `m->scene` changed (signaling the view layer to redraw). */
bool        menu_step(GameModel *m, uint8_t pressed);

#endif /* CAVE_NOIRE_MENU_LOGIC_H */
