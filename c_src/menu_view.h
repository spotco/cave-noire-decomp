#ifndef CAVE_NOIRE_MENU_VIEW_H
#define CAVE_NOIRE_MENU_VIEW_H

#include <stdint.h>
#include "game_model.h"

/* Enter a menu scene (loads VRAM tiles, BG map, palettes, and initial sprites).
 * Compiled into ROM Bank 14 (-Wf-bo14); invoke via Bank 0 wrapper from main.c.
 */
void menu_view_enter_scene(const GameModel *m);

/* Update per-frame OAM sprites for the active menu scene. */
void menu_view_update_sprites(const GameModel *m);

/* Guild Stats Overlay (Bank1_7812, START+LEFT+B in Guild):
 *   page = 0 -> Quests 1 & 2, page = 1 -> Quests 3 & 4
 *   clears[q][l], attempts[q][l] = binary 0..99 counts for quest q (0..3), level l (0..9).
 */
void menu_view_enter_guild_stats(
    uint8_t page,
    const uint8_t clears[4][10],
    const uint8_t attempts[4][10]
);

/* Outcome screens (Bank1_6A52 Quest Clear / Bank1_70AE Game Over). */
void menu_view_enter_outcome_screen(uint8_t outcome, uint8_t avatar);

#endif /* CAVE_NOIRE_MENU_VIEW_H */
