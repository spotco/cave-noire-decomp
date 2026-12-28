/*
 * Cave Noire — Portable C99 Inventory, All-30-Items, Status & SRAM Engine
 * (c_src/items_sram.h)
 *
 * Pure C99 implementation (ROM Bank 10 via -Wf-bo10 on GBDK-2020) with ZERO
 * GBDK or hardware dependencies:
 *   - Bank 1 $4E5A-$5781 : 8-slot inventory, chests, pickup/gold, all 30 items
 *   - Bank 0 $0B46/$0DB5/$33B6 : Poison tick & Attack/Defense/Cloak buff timers
 *   - Bank 0 $0EDB-$1033 : 512-byte Konami SRAM ($A000-$A1FF) serializer/loader
 */

#ifndef CAVE_NOIRE_ITEMS_SRAM_H
#define CAVE_NOIRE_ITEMS_SRAM_H

#include <stdint.h>
#include <stdbool.h>
#include "game_model.h"
#include "dungeon_engine.h"

/* Result code returned from item-use / cursor-confirm so Bank 0 turn logic can
 * dispatch monster damage/transform into Bank 9 without cross-bank direct calls.
 */
typedef enum {
    ITEM_RES_NONE          = 0u,
    ITEM_RES_DONE          = 1u,  /* Effect applied & turn consumed (no stat popup) */
    ITEM_RES_NEED_AIM      = 2u,  /* Entered SUBSTATE_AIM_CURSOR ($03/$05/$0C/$0E) */
    ITEM_RES_NEED_ADJ      = 3u,  /* Entered SUBSTATE_ADJ_ITEM ($04/$14) */
    ITEM_RES_FIRE_HIT      = 4u,  /* Apply targets[0] <- target_dmg[0] (allow death fx) */
    ITEM_RES_FAIGAA_HIT    = 5u,  /* Apply targets[0..target_count-1] <- target_dmg[] */
    ITEM_RES_CHANGE_ROOM   = 6u,  /* Transform all monsters in active_room */
    ITEM_RES_STAT_POPUP    = 7u,  /* Stat applied; enter SUBSTATE_POPUP (POPUP_STAT, $C125=$0E) */
    ITEM_RES_ORB_SCAN      = 8u,  /* Orb scan ready; enter SUBSTATE_POPUP (POPUP_ORB_SCAN, $C125=$18, 0 turns) */
    ITEM_RES_FLIGHT_LANDED = 9u,  /* Flight teleported player; run landing terrain hazards + post-turn */
    ITEM_RES_FAIRY_RESCUE  = 10u  /* Fairy unlocked; clear active-room monsters + post-turn */
} ItemEffectCode;

typedef struct {
    uint8_t code;          /* ItemEffectCode */
    uint8_t target_count;  /* 0..4 monster slots for Fire / Faigaa */
    uint8_t targets[4];    /* MonsterSlot indices */
    uint8_t target_dmg[4]; /* Damage per target */
} ItemEffectResult;

/* Inventory helpers (Bank 1 $4E5A-$4EC7). */
uint8_t inv_count(const GameModel *m);
uint8_t inv_count_of_type(const GameModel *m, uint8_t item_id);
void    inv_compact(GameModel *m);
uint8_t inv_find_type(const GameModel *m, uint8_t item_id);
void    inv_recalc_equipment(GameModel *m);
bool    inv_add(GameModel *m, uint8_t item_id);
bool    inv_consume_slot(GameModel *m, uint8_t slot);
bool    inv_consume_type(GameModel *m, uint8_t item_id);

/* Open closed chest at overlay `slot` (1..63), revealing its item on the floor ($4F3D). */
WorldEvent item_open_chest(GameModel *m, uint8_t overlay_slot);

/* Pick up exposed item or gold pile under the player's feet immediately (unit helper). */
WorldEvent item_pickup_at_player(GameModel *m);

/* ASM-exact two-stage pickup ($36E0 -> $C125=4/5 -> $50AC -> $C125=$0E):
 *   - item_begin_pickup_at_player: stages Gold ($C125=4) or Item ($C125=5) popup.
 *   - item_confirm_pickup: applies $06/$12/Sword/Shield ($C125=$0E -> returns true)
 *     or recounts Orbs and finishes pickup (returns false).
 */
WorldEvent item_begin_pickup_at_player(GameModel *m);
bool       item_confirm_pickup(GameModel *m);

/* Drop item in inventory `slot` (0..7) onto the player's current cell ($4EC8). */
WorldEvent item_drop_slot(GameModel *m, uint8_t slot);

/* Use item in inventory `slot` (0..7) — dispatches all 31 real IDs $01-$1F ($5190). */
void item_use_slot(
    GameModel *m,
    uint8_t slot,
    const DungeonRomSource *rom,
    ItemEffectResult *out
);

/* Handle directional/A/B input during SUBSTATE_AIM_CURSOR ($C125=8/11). */
void item_step_aim_cursor(
    GameModel *m,
    uint8_t pressed_input,
    const DungeonRomSource *rom,
    ItemEffectResult *out
);

/* Handle directional/A/B input during SUBSTATE_ADJ_ITEM ($C125=9/10). */
void item_step_adj_item(
    GameModel *m,
    uint8_t pressed_input,
    ItemEffectResult *out
);

/* Per-turn poison tick (1 HP, 5-turn duration) and Attack/Defense/Cloak buff countdown. */
void status_tick_turn(GameModel *m);

/* Portable Konami 512-byte SRAM ($A000-$A1FF) serializer/deserializer (Bank 0 $0EDB-$1033). */
bool    sram_is_valid(const uint8_t buf[SRAM_SAVE_SIZE]);
void    sram_init_blank(uint8_t buf[SRAM_SAVE_SIZE]);
void    sram_serialize(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]);
void    sram_write_profile(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]);
void    sram_write_last_quest(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]);
void    sram_write_quest_unlock(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]);
bool    sram_deserialize(GameModel *m, const uint8_t buf[SRAM_SAVE_SIZE]);
bool    sram_load_quest_progress(GameModel *m, const uint8_t buf[SRAM_SAVE_SIZE]);
uint8_t sram_read_attempts(const uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level);
void    sram_inc_attempts(uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level);
uint8_t sram_read_clears(const uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level);
void    sram_inc_clears(uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level);

#endif /* CAVE_NOIRE_ITEMS_SRAM_H */
