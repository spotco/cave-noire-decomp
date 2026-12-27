/*
 * Cave Noire — GBDK Hardware View Layer for Menus (c_src/menu_view.h)
 *
 * Translates platform-independent GameModel state into VRAM screens and OAM sprites.
 */

#ifndef CAVE_NOIRE_MENU_VIEW_H
#define CAVE_NOIRE_MENU_VIEW_H

#include "game_model.h"

void menu_view_enter_scene(const GameModel *m);
void menu_view_update_sprites(const GameModel *m);

#endif /* CAVE_NOIRE_MENU_VIEW_H */
