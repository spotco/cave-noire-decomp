/*
 * Cave Noire — Dungeon Item Menu & Popup View Layer (c_src/dungeon_overlay.h)
 *
 * Compiled into ROM Bank 14 (-Wf-bo14) to keep ROM Bank 0 lean.
 * Renders SUBSTATE_ITEM_MENU ($C125=2), SUBSTATE_ITEM_SLOT ($C125=3),
 * POPUP_PICKUP_GOLD ($C125=4), POPUP_PICKUP_ITEM ($C125=5),
 * POPUP_STAT ($C125=$0E), and POPUP_ORB_SCAN ($C125=$18).
 */

#ifndef CAVE_NOIRE_DUNGEON_OVERLAY_H
#define CAVE_NOIRE_DUNGEON_OVERLAY_H

#include <stdint.h>
#include "game_model.h"

/* Overlay screen mode values tracked by dungeon_view.c */
#define DUNGEON_OV_NONE          0u
#define DUNGEON_OV_ITEM_MENU     1u
#define DUNGEON_OV_POPUP_GOLD    2u
#define DUNGEON_OV_POPUP_ITEM    3u
#define DUNGEON_OV_POPUP_STAT    4u
#define DUNGEON_OV_POPUP_SCAN    5u
#define DUNGEON_OV_OUTCOME_CLEAR 6u
#define DUNGEON_OV_OUTCOME_OVER  7u
#define DUNGEON_OV_PAUSE_MENU    8u
#define DUNGEON_OV_PAUSE_MAP     9u

/* Compute target DUNGEON_OV_* mode for the current GameModel state. */
uint8_t dungeon_overlay_mode_for(const GameModel *m);

/* Load VRAM/BG for the given DUNGEON_OV_* mode (LCD off -> on). */
void dungeon_overlay_enter(const GameModel *m, uint8_t ov_mode);

/* Refresh item-slot VRAM/BG tiles inside an already-open Item Menu (e.g. after Drop). */
void dungeon_overlay_refresh_item_slots(const GameModel *m);

/* Update per-VBlank OAM sprites for the active overlay mode. */
void dungeon_overlay_update_sprites(const GameModel *m, uint8_t ov_mode, uint8_t anim_tick);

#endif /* CAVE_NOIRE_DUNGEON_OVERLAY_H */
