/*
 * Cave Noire — Portable C99 Monsters, Combat & AI Engine (c_src/combat_monsters.h)
 *
 * Pure C99 implementation (ROM Bank 9 via -Wf-bo9 on GBDK-2020) with ZERO
 * GBDK or hardware dependencies:
 *   - Bank 1 $496B-$4B56 : Floor monster spawning, Bank 2 $5EA2 stats, drops
 *   - Bank 1 $5A59-$5D5B : Exact Bank 2 $615A damage & poison formula, quest check
 *   - Bank 1 $451F-$496A & $7899-$7FF0 : Monster AI & per-turn attack/movement
 */

#ifndef CAVE_NOIRE_COMBAT_MONSTERS_H
#define CAVE_NOIRE_COMBAT_MONSTERS_H

#include <stdint.h>
#include <stdbool.h>
#include "game_model.h"
#include "dungeon_engine.h"

#define MONSTER_SLOT_NONE 0xFFu

/* Optional pure-C99 combat telemetry hook (NULL on native/TUI/AI -> zero overhead,
 * zero static state; used by GBDK view layer for per-hit P1 combat animations).
 */
#define COMBAT_ANIM_ACTOR_PLAYER  1u
#define COMBAT_ANIM_ACTOR_MONSTER 2u
#define COMBAT_ANIM_FLAG_CRIT     0x01u /* Bank 1 $5BD0: (entry & 0x1F) >= 0x1E */
#define COMBAT_ANIM_FLAG_KILLED   0x02u

typedef struct {
    uint8_t actor_kind;   /* COMBAT_ANIM_ACTOR_PLAYER or COMBAT_ANIM_ACTOR_MONSTER */
    uint8_t monster_slot; /* 0..35 */
    uint8_t damage;       /* 0..99 or COMBAT_DAMAGE_POISON (0xFF) */
    uint8_t flags;        /* COMBAT_ANIM_FLAG_* */
    uint8_t hp_after;     /* defender HP after hit */
} CombatAnimEvent;

typedef void (*CombatAnimHookFn)(const CombatAnimEvent *ev, void *ctx);

/* Initialize one MonsterSlot from Bank 2 $5EA2 + drop table $5F48 + class init $7899. */
void monster_init_slot(
    GameModel *m,
    uint8_t slot,
    uint8_t class_id,
    uint8_t room_id,
    uint8_t row,
    uint8_t col,
    const DungeonRomSource *rom,
    bool count_spawn
);

/* Populate all floor monsters deterministically from Bank 3 $6A75 + Bank 2 $5EA2
 * (exact port of Bank1_496B_InitFloorMonsterSpawns, consumes 0 RNG).
 */
void monsters_spawn_floor(GameModel *m, const DungeonRomSource *rom);

/* Return slot index (0..35) of the active monster occupying (room_id, row, col),
 * or MONSTER_SLOT_NONE (0xFF) if empty.
 */
uint8_t monsters_find_at(const GameModel *m, uint8_t room_id, uint8_t row, uint8_t col);

/* Exact port of Call_001_5c00_CalculateDamage (Bank 2 $615A combat table).
 * Returns damage (0..99) or COMBAT_DAMAGE_POISON (0xFF) for venom proc.
 */
uint8_t combat_calculate_damage_ex(
    GameModel *m,
    bool attacker_is_player,
    uint8_t monster_slot,
    const DungeonRomSource *rom,
    uint8_t *out_is_crit
);

uint8_t combat_calculate_damage(
    GameModel *m,
    bool attacker_is_player,
    uint8_t monster_slot,
    const DungeonRomSource *rom
);

/* Apply `damage` to `monsters[slot]`, handling kill, item drop ($5F62),
 * room-budget release, death effect ($5F96), and Monster Quest progress.
 * Returns true if the monster died.
 */
bool combat_damage_monster_slot(
    GameModel *m,
    uint8_t slot,
    uint8_t damage,
    bool allow_death_effect,
    const DungeonRomSource *rom
);

/* Execute a player melee attack against `monsters[slot]` (Bank 1 $5A59). */
WorldEvent combat_player_attack_slot_ex(
    GameModel *m,
    uint8_t slot,
    const DungeonRomSource *rom,
    CombatAnimHookFn hook,
    void *ctx
);

WorldEvent combat_player_attack_slot(
    GameModel *m,
    uint8_t slot,
    const DungeonRomSource *rom
);

/* Check if current quest objective is met; if newly met, open exit door ($11)
 * in `exit_room` and return true.
 */
bool combat_check_quest_complete(GameModel *m, const DungeonRomSource *rom);

/* Execute one full monster turn across all 36 floor slots (Bank 1 $451F + $78D7).
 * Handles adjacent monster attacks (including poison), invisibility cloak ($0A),
 * and class-specific movement AI. Returns true if any monster attacked the player.
 */
bool monsters_run_turn_ex(
    GameModel *m,
    const DungeonRomSource *rom,
    CombatAnimHookFn hook,
    void *ctx
);

bool monsters_run_turn(GameModel *m, const DungeonRomSource *rom);

/* Transform all monsters in `d->active_room` via Change ($13, Bank 1 $56D2).
 * Returns count of transformed monsters.
 */
uint8_t monsters_change_in_active_room(GameModel *m, const DungeonRomSource *rom);

/* Remove all monsters in `d->active_room` without drops or monster-quest kill
 * credit (exact Bank 1 $4289 -> $5782 -> $4B08 Fairy Rescue side effect).
 * Returns count of removed monsters.
 */
uint8_t monsters_clear_active_room(GameModel *m, const DungeonRomSource *rom);

#endif /* CAVE_NOIRE_COMBAT_MONSTERS_H */
