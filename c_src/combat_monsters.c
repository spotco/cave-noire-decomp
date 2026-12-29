/*
 * Cave Noire — Portable C99 Monsters, Combat & AI Engine (c_src/combat_monsters.c)
 *
 * Faithful humanized C99 port of Konami's monster spawning, damage/poison
 * formula, death drops, quest objective checks, and monster AI turn loop:
 *   - Bank 1 $496B-$4B56 : Floor monster spawning, Bank 3 $6A75, Bank 2 $5EA2
 *   - Bank 1 $5A59-$5D5B : Damage formula (Bank 2 $615A), drops ($5F48/$5F62),
 *                          death effects ($5F96), Monster quest completion
 *   - Bank 1 $451F-$496A & $7899-$7FF0 : Per-turn monster attack & movement AI
 *
 * ZERO GBDK / hardware dependencies: compiles cleanly into ROM Bank 9 (-Wf-bo9)
 * under GBDK-2020/SDCC and natively under host GCC/Clang (-std=c99 -Werror).
 */

#include <stddef.h>
#include <string.h>
#include "combat_monsters.h"
#include "dungeon_common.h"

/* Exact Bank 1 $794D per-spawn-tier replacement class pairs for Change ($13). */
static const uint8_t FLOOR_REPLACE_PAIRS[8][2] = {
    {  3u, 22u }, {  8u, 22u }, {  7u, 22u }, { 25u, 22u },
    {  3u, 22u }, { 25u, 22u }, {  8u, 22u }, {  3u,  5u }
};

/* Monster AI direction deltas matching Call_001_7aff / $45E8-$45FD:
 *   0 = RIGHT (0, +1), 1 = UP (-1, 0), 2 = LEFT (0, -1), 3 = DOWN (+1, 0)
 */
static const int8_t AI_DR[4] = {  0, -1,  0,  1 };
static const int8_t AI_DC[4] = {  1,  0, -1,  0 };

/* Diagonal deltas matching Bank 1 $7B53 / $7A8D ($7B6F-$7BC2):
 *   0 = DL (+1, -1), 1 = DR (+1, +1), 2 = UR (-1, +1), 3 = UL (-1, -1)
 */
static const int8_t DIAG_DR[4] = {  1,  1, -1, -1 };
static const int8_t DIAG_DC[4] = { -1,  1,  1, -1 };

/* Player facing deltas (Bank 0 $368E: 0=R, 1=L, 2=U, 3=D). */
static const int8_t PFACE_DR[4] = {  0,  0, -1,  1 };
static const int8_t PFACE_DC[4] = {  1, -1,  0,  0 };

static bool is_valid_room(const DungeonState *d, uint8_t rid) {
    return (rid >= 1u && rid <= d->room_count && rid <= DUNGEON_MAX_ROOMS);
}

static bool cell_has_player(const GameModel *m, uint8_t room_id, uint8_t r, uint8_t c) {
    return (m->dungeon.active_room == room_id &&
            m->dungeon.player_row == r &&
            m->dungeon.player_col == c);
}

uint8_t monsters_find_at(const GameModel *m, uint8_t room_id, uint8_t row, uint8_t col) {
    uint8_t i;
    if (m == NULL || row >= DUNGEON_ROOM_ROWS || col >= DUNGEON_ROOM_COLS) {
        return MONSTER_SLOT_NONE;
    }
    for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
        if (cn_monster_occupies(&m->combat.monsters[i], room_id, row, col)) {
            return i;
        }
    }
    return MONSTER_SLOT_NONE;
}

static bool cell_occupied_other(
    const GameModel *m,
    uint8_t ignore_slot,
    uint8_t room_id,
    uint8_t r,
    uint8_t c
) {
    uint8_t i;
    if (cell_has_player(m, room_id, r, c)) {
        return true;
    }
    for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
        if (i == ignore_slot) {
            continue;
        }
        if (cn_monster_occupies(&m->combat.monsters[i], room_id, r, c)) {
            return true;
        }
    }
    return false;
}

static bool footprint_unoccupied(
    const GameModel *m,
    uint8_t ignore_slot,
    uint8_t room_id,
    uint8_t r,
    uint8_t c,
    uint8_t fp
) {
    if (r >= DUNGEON_ROOM_ROWS || c >= DUNGEON_ROOM_COLS) {
        return false;
    }
    if (cell_occupied_other(m, ignore_slot, room_id, r, c)) {
        return false;
    }
    if (fp == 2u) {
        if ((uint8_t)(c + 1u) >= DUNGEON_ROOM_COLS) return false;
        return !cell_occupied_other(m, ignore_slot, room_id, r, (uint8_t)(c + 1u));
    }
    if (fp == 3u) {
        if ((uint8_t)(r + 1u) >= DUNGEON_ROOM_ROWS) return false;
        return !cell_occupied_other(m, ignore_slot, room_id, (uint8_t)(r + 1u), c);
    }
    if (fp == 4u) {
        if ((uint8_t)(r + 1u) >= DUNGEON_ROOM_ROWS || (uint8_t)(c + 1u) >= DUNGEON_ROOM_COLS) {
            return false;
        }
        return !cell_occupied_other(m, ignore_slot, room_id, r, (uint8_t)(c + 1u)) &&
               !cell_occupied_other(m, ignore_slot, room_id, (uint8_t)(r + 1u), c) &&
               !cell_occupied_other(m, ignore_slot, room_id, (uint8_t)(r + 1u), (uint8_t)(c + 1u));
    }
    return true;
}

void monster_init_slot(
    GameModel *m,
    uint8_t slot,
    uint8_t class_id,
    uint8_t room_id,
    uint8_t row,
    uint8_t col,
    const DungeonRomSource *rom,
    bool count_spawn
) {
    MonsterSlot *ms;
    uint16_t rec_addr;

    if (m == NULL || slot >= DUNGEON_MAX_MONSTERS) {
        return;
    }
    ms = &m->combat.monsters[slot];
    memset(ms, 0, sizeof(*ms));
    if (class_id < 2u || class_id >= 28u) {
        return;
    }

    ms->class_id = class_id;
    ms->room_id  = room_id;
    ms->row      = row;
    ms->col      = col;

    /* Copy 6-byte class stat record from Bank 2 $5EA2 (Call_000_1142). */
    rec_addr = (uint16_t)(0x5EA2u + (uint16_t)class_id * 6u);
    ms->anim_state   = cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(rec_addr + 0u));
    ms->anim_mask    = cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(rec_addr + 1u));
    ms->hp           = cn_bcd_to_bin(cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(rec_addr + 2u)));
    ms->attack       = cn_bcd_to_bin(cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(rec_addr + 3u)));
    ms->combat_table = cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(rec_addr + 4u));
    ms->defense      = cn_bcd_to_bin(cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(rec_addr + 5u)));

    /* Item drop assignment (Call_001_4a7b + Call_001_75bb_CheckMonsterSpawn). */
    if (count_spawn) {
        m->combat.monster_spawn_counter++;
    }
    if ((m->combat.monster_spawn_counter & 7u) == 0u || cn_monster_footprint(class_id) == 4u) {
        uint8_t drop = (class_id < 28u)
            ? cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(0x5F48u + class_id))
            : 0u;
        ms->drop_item = drop;
        if (drop == 0u) {
            m->combat.monster_spawn_counter = 7u;
        }
    }

    /* Per-class initial flags/AI state (Jump_001_7899 dispatch table). */
    if (class_id == 7u || class_id == 11u || class_id == 14u || class_id == 18u) {
        ms->ai_state = 1u;
    } else if (class_id == 23u) {
        ms->flags |= 0x20u; /* Passive: never attacks */
    } else if (class_id == 24u) {
        ms->flags |= 0x01u; /* Directional-only attack */
    } else if (class_id == 25u) {
        ms->extra_state = ms->hp; /* Mimic: remembers starting HP to wake on damage */
    }
}

void monsters_spawn_floor(GameModel *m, const DungeonRomSource *rom) {
    DungeonState *d;
    uint8_t i, slot_i;
    uint8_t tier;

    if (m == NULL) {
        return;
    }
    d = &m->dungeon;
    memset(m->combat.monsters, 0, sizeof(m->combat.monsters));
    memset(m->combat.room_monster_budget, 0, sizeof(m->combat.room_monster_budget));

    /* Call_001_4d72_LookupFloorReplacementClasses */
    tier = (d->spawn_tier < 7u) ? d->spawn_tier : 7u;
    m->combat.replace_class_a = FLOOR_REPLACE_PAIRS[tier][0];
    m->combat.replace_class_b = FLOOR_REPLACE_PAIRS[tier][1];

    if (rom == NULL || rom->read_u8 == NULL) {
        return;
    }

    /* Call_001_4997_ResolveActiveMonsterSpawnStats across all active rooms 1..room_count */
    for (i = 0u; i < d->room_count && i < DUNGEON_MAX_ROOMS; i++) {
        uint8_t room_id = (uint8_t)(i + 1u);
        const DungeonRoom *rm = &d->rooms[i];
        uint16_t hdr_ptr = cn_rom_u16(rom, CN_ROM_BANK_3, (uint16_t)(0x6A75u + (uint16_t)rm->template_id * 2u));
        uint8_t bucket   = (uint8_t)(m->combat.room_spawn_bucket[i] & 7u);
        uint16_t cls_ptr = (uint16_t)(hdr_ptr + 4u + (uint16_t)bucket * 4u);

        for (slot_i = 0u; slot_i < 4u; slot_i++) {
            uint8_t cls = cn_rom_u8(rom, CN_ROM_BANK_3, (uint16_t)(cls_ptr + slot_i));
            uint8_t packed, r, c, fp, sz, empty_idx;

            if (cls < 2u || cls >= 28u) {
                continue;
            }
            packed = cn_rom_u8(rom, CN_ROM_BANK_3, (uint16_t)(hdr_ptr + slot_i));
            r  = (uint8_t)(packed & 0x0Fu);
            c  = (uint8_t)((packed >> 4) & 0x0Fu);
            fp = cn_monster_footprint(cls);

            /* Exact Call_001_49f7_GetAdjustedCoordinate multi-tile flip adjustment */
            if (fp == 2u) {
                if ((rm->flip_flags & 2u) != 0u) c++;
            } else if (fp == 3u) {
                if ((rm->flip_flags & 1u) != 0u) r++;
            } else if (fp == 4u) {
                if ((rm->flip_flags & 1u) != 0u) r++;
                if ((rm->flip_flags & 2u) != 0u) c++;
            }
            if ((rm->flip_flags & 1u) != 0u) {
                r = (uint8_t)(7u - r);
            }
            if ((rm->flip_flags & 2u) != 0u) {
                c = (uint8_t)(9u - c);
            }

            if (!footprint_unoccupied(m, MONSTER_SLOT_NONE, room_id, r, c, fp)) {
                continue;
            }

            /* Find first empty slot (Call_001_4abe) */
            empty_idx = MONSTER_SLOT_NONE;
            {
                uint8_t k;
                for (k = 0u; k < DUNGEON_MAX_MONSTERS; k++) {
                    if (m->combat.monsters[k].class_id == 0u) {
                        empty_idx = k;
                        break;
                    }
                }
            }
            if (empty_idx == MONSTER_SLOT_NONE) {
                continue;
            }

            /* Per-room size budget check (Call_001_4ae1: sum < 21, i.e. <= 20) */
            sz = cn_monster_size_tier(cls);
            if ((uint16_t)m->combat.room_monster_budget[i] + (uint16_t)sz >= 21u) {
                continue;
            }
            m->combat.room_monster_budget[i] = (uint8_t)(m->combat.room_monster_budget[i] + sz);

            monster_init_slot(m, empty_idx, cls, room_id, r, c, rom, true);
        }
    }
}

uint8_t combat_calculate_damage_ex(
    GameModel *m,
    bool attacker_is_player,
    uint8_t monster_slot,
    const DungeonRomSource *rom,
    uint8_t *out_is_crit
) {
    const MonsterSlot *ms;
    uint8_t atk, def, def_hp, tbl_idx, roll, entry, mode, scale;
    uint16_t row_ptr;

    if (out_is_crit != NULL) {
        *out_is_crit = 0u;
    }
    if (m == NULL || monster_slot >= DUNGEON_MAX_MONSTERS) {
        return 0u;
    }
    ms = &m->combat.monsters[monster_slot];
    if (ms->class_id == 0u) {
        return 0u;
    }

    if (attacker_is_player) {
        atk     = cn_effective_attack(m);
        def     = ms->defense;
        def_hp  = ms->hp;
        /* Exact Bank1_5D22_CheckLowPlayerHP: HP < 3 switches to desperate table 1 */
        tbl_idx = (m->stats.hp < 3u) ? 1u : 0u;
    } else {
        /* Exact Bank 1 $5C14-$5C2B: room-entry anti-ambush mercy ($C25F != 0)
         * bypasses the combat table completely: 0 dmg if player HP < 2, else rng(2) (0 or 1).
         */
        if (m->combat.room_entry_mercy != 0u) {
            if (m->stats.hp < 2u) {
                return 0u;
            }
            return cn_rng_next_site(&m->rng_state, 2u, CN_RNG_SITE_COMBAT_MERCY);
        }
        atk     = ms->attack;
        def     = cn_effective_defense(m);
        def_hp  = m->stats.hp;
        tbl_idx = (ms->combat_table < 7u) ? ms->combat_table : 0u;
    }

    roll = cn_rng_next_site(&m->rng_state, 16u, CN_RNG_SITE_COMBAT_TABLE);
    if (rom != NULL && rom->read_u8 != NULL) {
        row_ptr = cn_rom_u16(rom, CN_ROM_BANK_2, (uint16_t)(0x615Au + (uint16_t)tbl_idx * 2u));
        entry   = cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(row_ptr + roll));
    } else {
        entry = 0x3Fu; /* Fallback full-scale normal hit when no ROM provided */
    }

    mode  = (uint8_t)((entry >> 5) & 7u);
    scale = (uint8_t)(entry & 0x1Fu);
    if (out_is_crit != NULL && scale >= 0x1Eu) {
        *out_is_crit = 1u;
    }

    switch (mode) {
        case 0u:
            /* $5C8A: (defender_hp * scale) / 31 */
            return cn_clamp_99(((uint16_t)def_hp * (uint16_t)scale) / 31u);

        case 1u: {
            /* $5CA6: if def >= 99 -> 0; else base = (2*atk < def) ? 1 : (2*atk - def);
             *        damage = (base * scale) / 31, clamped to 99.
             */
            uint16_t a2;
            uint8_t base;
            if (def >= 99u) {
                return 0u;
            }
            a2 = (uint16_t)atk * 2u;
            if (a2 > 255u) {
                a2 = 0x99u;
            }
            if (a2 < (uint16_t)def) {
                base = 1u;
            } else {
                base = (uint8_t)(a2 - (uint16_t)def);
            }
            return cn_clamp_99(((uint16_t)base * (uint16_t)scale) / 31u);
        }

        case 2u:
            /* $5CDF: fixed damage = scale */
            return cn_clamp_99(scale);

        case 3u:
            /* $5CE9: venom/poison proc ($FF) */
            return COMBAT_DAMAGE_POISON;

        default:
            return 0u;
    }
}

uint8_t combat_calculate_damage(
    GameModel *m,
    bool attacker_is_player,
    uint8_t monster_slot,
    const DungeonRomSource *rom
) {
    return combat_calculate_damage_ex(m, attacker_is_player, monster_slot, rom, NULL);
}

static bool place_dropped_item(DungeonState *d, uint8_t room_id, uint8_t r, uint8_t c, uint8_t item_id) {
    DungeonRoom *rm;
    uint8_t raw, slot;

    if (!is_valid_room(d, room_id) || r >= DUNGEON_ROOM_ROWS || c >= DUNGEON_ROOM_COLS || item_id == 0u) {
        return false;
    }
    rm  = &d->rooms[room_id - 1u];
    raw = rm->tiles[r][c];
    if ((raw & DUNGEON_OVERLAY_FLAG) != 0u) {
        return false;
    }
    /* Exact Call_001_4fc5: only drop onto class-0 walkable floor */
    if (cn_tile_class(raw, d) != 0x00u) {
        return false;
    }
    for (slot = 0u; slot < DUNGEON_MAX_OVERLAYS; slot++) {
        if (d->overlay_item[slot] == 0u) {
            d->overlay_item[slot]       = (uint8_t)(item_id & 0x7Fu);
            d->overlay_under_tile[slot] = raw;
            rm->tiles[r][c]             = (uint8_t)(DUNGEON_OVERLAY_FLAG | slot);
            if ((uint8_t)(slot + 1u) > d->overlay_count) {
                d->overlay_count = (uint8_t)(slot + 1u);
            }
            d->view_dirty |= VIEW_DIRTY_ROOM;
            return true;
        }
    }
    return false;
}

static void unpack_room_feature_coord(uint8_t packed, uint8_t flip_flags, uint8_t *out_r, uint8_t *out_c) {
    uint8_t r = (uint8_t)(packed & 0x0Fu);
    uint8_t c = (uint8_t)((packed >> 4) & 0x0Fu);
    if ((flip_flags & 1u) != 0u) r = (uint8_t)(7u - r);
    if ((flip_flags & 2u) != 0u) c = (uint8_t)(9u - c);
    *out_r = r;
    *out_c = c;
}

bool combat_check_quest_complete(GameModel *m, const DungeonRomSource *rom) {
    DungeonState *d;
    uint8_t progress;

    if (m == NULL) {
        return false;
    }
    d = &m->dungeon;

    /* For Orb quest, progress is always live count of ITEM_ORB in inventory ($50A2). */
    if (m->quest.quest_type == QUEST_ORB) {
        uint8_t i, cnt = 0u;
        for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
            if (m->inventory[i] == ITEM_ORB) {
                cnt++;
            }
        }
        d->quest_progress = cnt;
    }

    if (d->quest_complete != 0u) {
        return false;
    }
    progress = d->quest_progress;
    if (m->quest.quest_target == 0u || progress < m->quest.quest_target) {
        return false;
    }

    d->quest_complete = 1u;
    d->view_dirty |= (VIEW_DIRTY_HUD | VIEW_DIRTY_ROOM);

    /* Place Exit Door ($11) in exit_room at feature byte 2 (Call_000_2aad). */
    if (is_valid_room(d, d->exit_room) && rom != NULL && rom->read_u8 != NULL) {
        DungeonRoom *erm = &d->rooms[d->exit_room - 1u];
        uint16_t fptr = cn_rom_u16(rom, CN_ROM_BANK_3, (uint16_t)(0x5655u + (uint16_t)erm->template_id * 2u));
        uint8_t packed = cn_rom_u8(rom, CN_ROM_BANK_3, (uint16_t)(fptr + 2u));
        uint8_t er = 0u, ec = 0u;
        unpack_room_feature_coord(packed, erm->flip_flags, &er, &ec);
        if (er < DUNGEON_ROOM_ROWS && ec < DUNGEON_ROOM_COLS) {
            erm->tiles[er][ec] = TILE_EXIT_DOOR;
        }
    }
    return true;
}

bool combat_damage_monster_slot(
    GameModel *m,
    uint8_t slot,
    uint8_t damage,
    bool allow_death_effect,
    const DungeonRomSource *rom
) {
    MonsterSlot *ms;
    DungeonState *d;
    uint8_t cls, rid, r, c, drop, sz;

    if (m == NULL || slot >= DUNGEON_MAX_MONSTERS) {
        return false;
    }
    ms = &m->combat.monsters[slot];
    d  = &m->dungeon;
    if (ms->class_id == 0u) {
        return false;
    }

    if (damage == COMBAT_DAMAGE_POISON) {
        damage = 0u;
    }
    if (ms->hp > damage) {
        ms->hp = (uint8_t)(ms->hp - damage);
        return false;
    }

    /* Monster defeated! */
    cls  = ms->class_id;
    rid  = ms->room_id;
    r    = ms->row;
    c    = ms->col;
    drop = ms->drop_item;

    /* 1. Spawn drop item using Bank 2 $5F62 drop pattern (Call_001_4f77). */
    if (drop != 0u) {
        uint8_t pat = (cls < 28u && rom != NULL && rom->read_u8 != NULL)
            ? cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(0x5F62u + cls))
            : 0u;
        if (pat == 0u) {
            (void)place_dropped_item(d, rid, r, c, drop);
        } else if (pat == 1u) {
            (void)place_dropped_item(d, rid, r, (uint8_t)(c + 1u), drop);
        } else if (pat == 2u) {
            (void)place_dropped_item(d, rid, (uint8_t)(r + 1u), c, drop);
        } else {
            (void)place_dropped_item(d, rid, r, c, drop);
            (void)place_dropped_item(d, rid, r, (uint8_t)(c + 1u), drop);
            (void)place_dropped_item(d, rid, (uint8_t)(r + 1u), c, drop);
            (void)place_dropped_item(d, rid, (uint8_t)(r + 1u), (uint8_t)(c + 1u), drop);
        }
    }

    /* 2. Release monster slot & room size budget (Call_001_4b08). */
    sz = cn_monster_size_tier(cls);
    if (is_valid_room(d, rid)) {
        uint8_t bidx = (uint8_t)(rid - 1u);
        if (m->combat.room_monster_budget[bidx] > sz) {
            m->combat.room_monster_budget[bidx] = (uint8_t)(m->combat.room_monster_budget[bidx] - sz);
        } else {
            m->combat.room_monster_budget[bidx] = 0u;
        }
    }
    memset(ms, 0, sizeof(*ms));

    /* 3. Death visual/light effect from Bank 2 $5F96 (Call_001_5a91). */
    if (allow_death_effect && cls < 28u && is_valid_room(d, rid) &&
        rom != NULL && rom->read_u8 != NULL) {
        uint8_t fx = cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(0x5F96u + cls));
        DungeonRoom *rm = &d->rooms[rid - 1u];
        if (fx == 1u) {
            uint8_t rr;
            for (rr = 0u; rr < DUNGEON_ROOM_ROWS; rr++) {
                rm->dark_rows[rr] = 0u;
            }
            d->view_dirty |= VIEW_DIRTY_ROOM;
        } else if (fx == 2u) {
            /* Exact Bank 1 $5ADC-$5B05 ($C258=1, $C125=$13): darkens ALL 80 tiles
             * of the room even on lit floors, with NO 3x3 lit patch around the player!
             */
            uint8_t rr;
            for (rr = 0u; rr < DUNGEON_ROOM_ROWS; rr++) {
                rm->dark_rows[rr] = 0x03FFu;
            }
            d->view_dirty |= VIEW_DIRTY_ROOM;
        }
    }

    /* 4. Increment Monster Quest progress (Call_001_5b57). Exit Door check
     *    ($0B28 Bank1_5D30) runs in game_turn.c run_post_turn_ex AFTER poison &
     *    monster retaliation so same-turn lethal retaliation keeps quest_complete==0.
     */
    if (m->quest.quest_type == QUEST_MONSTER && d->quest_progress < 99u) {
        d->quest_progress++;
        d->view_dirty |= VIEW_DIRTY_HUD;
    }

    return true;
}

WorldEvent combat_player_attack_slot_ex(
    GameModel *m,
    uint8_t slot,
    const DungeonRomSource *rom,
    CombatAnimHookFn hook,
    void *ctx
) {
    uint8_t dmg;
    uint8_t is_crit = 0u;
    bool killed;

    if (m == NULL || slot >= DUNGEON_MAX_MONSTERS || m->combat.monsters[slot].class_id == 0u) {
        return WORLD_EVENT_NONE;
    }
    dmg = combat_calculate_damage_ex(m, true, slot, rom, &is_crit);
    m->combat.last_damage       = dmg;
    m->combat.last_combat_actor = 1u;

    killed = combat_damage_monster_slot(m, slot, dmg, true, rom);
    if (hook != NULL) {
        CombatAnimEvent ev;
        ev.actor_kind   = COMBAT_ANIM_ACTOR_PLAYER;
        ev.monster_slot = slot;
        ev.damage       = dmg;
        ev.flags        = (uint8_t)((is_crit ? COMBAT_ANIM_FLAG_CRIT : 0u) |
                                    (killed  ? COMBAT_ANIM_FLAG_KILLED : 0u));
        ev.hp_after     = killed ? 0u : m->combat.monsters[slot].hp;
        hook(&ev, ctx);
    }
    m->dungeon.turn_count++;
    m->dungeon.last_world_event = killed ? WORLD_EVENT_MONSTER_KILLED : WORLD_EVENT_PLAYER_ATTACKED;
    return (WorldEvent)m->dungeon.last_world_event;
}

WorldEvent combat_player_attack_slot(
    GameModel *m,
    uint8_t slot,
    const DungeonRomSource *rom
) {
    return combat_player_attack_slot_ex(m, slot, rom, NULL, NULL);
}

/* -------------------------------------------------------------------------
 * Monster AI Movement & Attack Helpers (Bank 1 $451F-$496A & $7966-$7FF0)
 * ------------------------------------------------------------------------- */

static bool monster_cell_passable(
    const GameModel *m,
    uint8_t slot,
    uint8_t room_id,
    int16_t r,
    int16_t c,
    bool ignore_hazards,
    bool lava_only
) {
    const DungeonRoom *rm;
    uint8_t raw, tc;

    /* Exact Call_001_4800_TryAddBoundedCoords interior bounds: r in 1..6, c in 1..8 */
    if (r <= 0 || r >= 7 || c <= 0 || c >= 9) {
        return false;
    }
    if (!is_valid_room(&m->dungeon, room_id)) {
        return false;
    }
    if (cell_occupied_other(m, slot, room_id, (uint8_t)r, (uint8_t)c)) {
        return false;
    }
    rm  = &m->dungeon.rooms[room_id - 1u];
    raw = rm->tiles[(uint8_t)r][(uint8_t)c];
    tc  = cn_tile_class(raw, &m->dungeon);
    if (lava_only) {
        return ((tc & 0x0Fu) == 0x02u);
    }
    if ((tc & 0x80u) != 0u) {
        return false;
    }
    if (!ignore_hazards && (tc == 0x05u || tc == 0x02u)) {
        return false;
    }
    return true;
}

static bool monster_can_step(
    const GameModel *m,
    uint8_t slot,
    int8_t dr,
    int8_t dc,
    bool ignore_hazards,
    bool lava_only
) {
    const MonsterSlot *ms = &m->combat.monsters[slot];
    uint8_t fp = cn_monster_footprint(ms->class_id);
    int16_t r = (int16_t)ms->row;
    int16_t c = (int16_t)ms->col;

    /* Exact leading-edge cell checks matching Bank 1 $45B0-$47FF (only newly
     * entered cells are tested for bounds, terrain, and occupancy).
     */
    if (fp == 1u) {
        return monster_cell_passable(m, slot, ms->room_id, (int16_t)(r + dr), (int16_t)(c + dc), ignore_hazards, lava_only);
    }
    if (fp == 2u) {
        /* 1x2 horizontal [r, c..c+1] ($4613-$468E) */
        if (dr == 0 && dc > 0) {
            return monster_cell_passable(m, slot, ms->room_id, r, (int16_t)(c + 2), ignore_hazards, lava_only);
        }
        if (dr == 0 && dc < 0) {
            return monster_cell_passable(m, slot, ms->room_id, r, (int16_t)(c - 1), ignore_hazards, lava_only);
        }
        return monster_cell_passable(m, slot, ms->room_id, (int16_t)(r + dr), (int16_t)(c + dc), ignore_hazards, lava_only) &&
               monster_cell_passable(m, slot, ms->room_id, (int16_t)(r + dr), (int16_t)(c + dc + 1), ignore_hazards, lava_only);
    }
    if (fp == 3u) {
        /* 2x1 vertical [r..r+1, c] ($46A9-$4724) */
        if (dc == 0 && dr < 0) {
            return monster_cell_passable(m, slot, ms->room_id, (int16_t)(r - 1), c, ignore_hazards, lava_only);
        }
        if (dc == 0 && dr > 0) {
            return monster_cell_passable(m, slot, ms->room_id, (int16_t)(r + 2), c, ignore_hazards, lava_only);
        }
        return monster_cell_passable(m, slot, ms->room_id, (int16_t)(r + dr), (int16_t)(c + dc), ignore_hazards, lava_only) &&
               monster_cell_passable(m, slot, ms->room_id, (int16_t)(r + dr + 1), (int16_t)(c + dc), ignore_hazards, lava_only);
    }
    /* fp == 4u: 2x2 [r..r+1, c..c+1] ($473F-$47E2) */
    if (dr == 0 && dc > 0) {
        return monster_cell_passable(m, slot, ms->room_id, r, (int16_t)(c + 2), ignore_hazards, lava_only) &&
               monster_cell_passable(m, slot, ms->room_id, (int16_t)(r + 1), (int16_t)(c + 2), ignore_hazards, lava_only);
    }
    if (dr == 0 && dc < 0) {
        return monster_cell_passable(m, slot, ms->room_id, r, (int16_t)(c - 1), ignore_hazards, lava_only) &&
               monster_cell_passable(m, slot, ms->room_id, (int16_t)(r + 1), (int16_t)(c - 1), ignore_hazards, lava_only);
    }
    if (dc == 0 && dr < 0) {
        return monster_cell_passable(m, slot, ms->room_id, (int16_t)(r - 1), c, ignore_hazards, lava_only) &&
               monster_cell_passable(m, slot, ms->room_id, (int16_t)(r - 1), (int16_t)(c + 1), ignore_hazards, lava_only);
    }
    return monster_cell_passable(m, slot, ms->room_id, (int16_t)(r + 2), c, ignore_hazards, lava_only) &&
           monster_cell_passable(m, slot, ms->room_id, (int16_t)(r + 2), (int16_t)(c + 1), ignore_hazards, lava_only);
}

static bool monster_try_step(
    GameModel *m,
    uint8_t slot,
    int8_t dr,
    int8_t dc,
    bool ignore_hazards,
    bool lava_only
) {
    if (!monster_can_step(m, slot, dr, dc, ignore_hazards, lava_only)) {
        return false;
    }
    m->combat.monsters[slot].row = (uint8_t)((int16_t)m->combat.monsters[slot].row + dr);
    m->combat.monsters[slot].col = (uint8_t)((int16_t)m->combat.monsters[slot].col + dc);
    return true;
}

/* Check if `monsters[slot]` is orthogonally adjacent to the player (Bank 1 $4860-$4945). */
static bool monster_adjacent_to_player(const GameModel *m, uint8_t slot) {
    const MonsterSlot *ms = &m->combat.monsters[slot];
    uint8_t fp, pr, pc, r0, r1, c0, c1;

    if (ms->class_id == 0u || ms->room_id != m->dungeon.active_room) {
        return false;
    }
    if ((ms->flags & 0x20u) != 0u || m->combat.active_buff == BUFF_CLOAK) {
        return false;
    }
    /* Sleeping Mimic (class 25) does not attack until woken by taking damage. */
    if (ms->class_id == 25u && ms->anim_state == 6u && ms->hp == ms->extra_state) {
        return false;
    }

    pr = m->dungeon.player_row;
    pc = m->dungeon.player_col;

    /* Directional-only attacker (class 24, flags bit 0) checks only facing direction. */
    if ((ms->flags & 0x01u) != 0u) {
        uint8_t dir = (uint8_t)(ms->ai_state & 3u);
        int16_t tr = (int16_t)ms->row + (int16_t)AI_DR[dir];
        int16_t tc = (int16_t)ms->col + (int16_t)AI_DC[dir];
        return (tr == (int16_t)pr && tc == (int16_t)pc);
    }

    fp = cn_monster_footprint(ms->class_id);
    r0 = ms->row;
    c0 = ms->col;
    r1 = (fp == 3u || fp == 4u) ? (uint8_t)(r0 + 1u) : r0;
    c1 = (fp == 2u || fp == 4u) ? (uint8_t)(c0 + 1u) : c0;

    /* Orthogonally adjacent to any cell in [r0..r1] x [c0..c1] */
    if (pr >= r0 && pr <= r1) {
        if ((c0 > 0u && pc == (uint8_t)(c0 - 1u)) || pc == (uint8_t)(c1 + 1u)) {
            return true;
        }
    }
    if (pc >= c0 && pc <= c1) {
        if ((r0 > 0u && pr == (uint8_t)(r0 - 1u)) || pr == (uint8_t)(r1 + 1u)) {
            return true;
        }
    }
    return false;
}

/* Wall-follower / perimeter patrol (Jump_001_7c23_UpdateOffset0FState, e.g. Tarantula). */
static void ai_wall_follow(GameModel *m, uint8_t slot) {
    MonsterSlot *ms = &m->combat.monsters[slot];
    uint8_t st = ms->ai_state;
    uint8_t dir = (uint8_t)(st & 3u);

    if ((st & 0x80u) == 0u) {
        if (monster_try_step(m, slot, AI_DR[dir], AI_DC[dir], false, false)) {
            return;
        }
        st = (uint8_t)(((st + 1u) & 0x43u) | 0x80u);
        ms->ai_state = st;
        dir = (uint8_t)(st & 3u);
        (void)monster_try_step(m, slot, AI_DR[dir], AI_DC[dir], false, false);
        return;
    }

    /* Hugging wall: try turning right ((dir - 1) & 3) first ($7C49-$7C8F) */
    {
        uint8_t right_dir = (uint8_t)((dir + 3u) & 3u);
        if (monster_can_step(m, slot, AI_DR[right_dir], AI_DC[right_dir], false, false)) {
            if ((st & 0x20u) != 0u) {
                /* Exact $7C81-$7C84: clear bits 7 & 5, re-enter $7C23 free-roam check */
                ms->ai_state = (uint8_t)(st & 3u);
                dir = ms->ai_state;
                if (!monster_try_step(m, slot, AI_DR[dir], AI_DC[dir], false, false)) {
                    st = (uint8_t)(((dir + 1u) & 0x43u) | 0x80u);
                    ms->ai_state = st;
                    dir = (uint8_t)(st & 3u);
                    (void)monster_try_step(m, slot, AI_DR[dir], AI_DC[dir], false, false);
                }
            } else {
                ms->ai_state = (uint8_t)(((st | 0x24u) - 1u) & 0xE3u);
                dir = (uint8_t)(ms->ai_state & 3u);
                (void)monster_try_step(m, slot, AI_DR[dir], AI_DC[dir], false, false);
            }
            return;
        }
    }
    if (monster_try_step(m, slot, AI_DR[dir], AI_DC[dir], false, false)) {
        ms->ai_state = (uint8_t)(st & 0xC3u);
        return;
    }
    ms->ai_state = (uint8_t)((st + 1u) & 0xC3u);
    dir = (uint8_t)(ms->ai_state & 3u);
    (void)monster_try_step(m, slot, AI_DR[dir], AI_DC[dir], false, false);
}

/* Straight-line patroller reversing on obstacle ($7DDD / $7DA0 / $7EA0 / $7EF7 / $7F47). */
static void ai_patrol_reverse(GameModel *m, uint8_t slot, bool toggle_anim, bool ignore_hazards_on_reverse) {
    MonsterSlot *ms = &m->combat.monsters[slot];
    uint8_t dir = (uint8_t)(ms->ai_state & 3u);

    if (monster_try_step(m, slot, AI_DR[dir], AI_DC[dir], false, false)) {
        return;
    }
    if (toggle_anim) {
        ms->anim_state ^= 1u;
    }
    ms->ai_state = (uint8_t)((dir + 2u) & 3u);
    dir = ms->ai_state;
    (void)monster_try_step(m, slot, AI_DR[dir], AI_DC[dir], ignore_hazards_on_reverse, false);
}

/* Chaser toward cell BEHIND player (exact Bank 1 $7BCC-$7C1B: classes 2, 20, 23). */
static void ai_chase_player(GameModel *m, uint8_t slot) {
    MonsterSlot *ms = &m->combat.monsters[slot];
    int16_t tr, tc;
    uint8_t f;

    if (ms->room_id != m->dungeon.active_room || m->combat.active_buff == BUFF_CLOAK) {
        ai_wall_follow(m, slot);
        return;
    }
    /* Call_001_7c00_GetAdjacentPosition: targets (player - facing_delta)! */
    f  = (uint8_t)(m->dungeon.player_facing & 3u);
    tr = (int16_t)m->dungeon.player_row - (int16_t)PFACE_DR[f];
    tc = (int16_t)m->dungeon.player_col - (int16_t)PFACE_DC[f];

    if (tc != (int16_t)ms->col) {
        int8_t dc = (tc > (int16_t)ms->col) ? 1 : -1;
        if (monster_try_step(m, slot, 0, dc, false, false)) {
            return;
        }
    }
    if (tr != (int16_t)ms->row) {
        int8_t dr = (tr > (int16_t)ms->row) ? 1 : -1;
        (void)monster_try_step(m, slot, dr, 0, false, false);
    }
}

/* Line-of-sight charger (exact Bank 1 $7C9A-$7CF7 + $7A9B: class 5). */
static void ai_charger(GameModel *m, uint8_t slot) {
    MonsterSlot *ms = &m->combat.monsters[slot];
    if (ms->room_id != m->dungeon.active_room) {
        /* Exact Jump_001_7a9b: R, U, L, D, D, L, U, R with ignore_hazards=true */
        static const uint8_t WANDER_DIR[8] = { 0u, 1u, 2u, 3u, 3u, 2u, 1u, 0u };
        uint8_t d;
        ms->ai_state++;
        d = WANDER_DIR[ms->ai_state & 7u];
        (void)monster_try_step(m, slot, AI_DR[d], AI_DC[d], true, false);
        return;
    }
    if (m->combat.active_buff == BUFF_CLOAK) {
        return;
    }
    if ((ms->ai_state & 0x80u) == 0u) {
        if (m->dungeon.player_col == ms->col) {
            ms->ai_state = (m->dungeon.player_row >= ms->row) ? 0x83u : 0x81u;
        } else if (m->dungeon.player_row == ms->row) {
            ms->ai_state = (m->dungeon.player_col >= ms->col) ? 0x80u : 0x82u;
        }
        return;
    }
    {
        uint8_t dir = (uint8_t)(ms->ai_state & 3u);
        if (!monster_try_step(m, slot, AI_DR[dir], AI_DC[dir], true, false)) {
            ms->ai_state = 0u;
        }
    }
}

/* Skittish / flee when Manhattan distance < 3 (Bank 1 $7CF8: class 8). */
static void ai_skittish(GameModel *m, uint8_t slot) {
    MonsterSlot *ms = &m->combat.monsters[slot];
    int16_t dc, dr, ad, ae;

    if (ms->room_id != m->dungeon.active_room) {
        ai_wall_follow(m, slot);
        return;
    }
    if (m->combat.active_buff == BUFF_CLOAK) {
        return;
    }
    dc = (int16_t)m->dungeon.player_col - (int16_t)ms->col;
    dr = (int16_t)m->dungeon.player_row - (int16_t)ms->row;
    ad = (dc < 0) ? (int16_t)(-dc) : dc;
    ae = (dr < 0) ? (int16_t)(-dr) : dr;
    if (ad + ae >= 3) {
        return;
    }

    /* Try stepping away along each of the 4 cardinal directions */
    {
        static const int8_t TRY_DR[4] = { -1,  0,  1,  0 };
        static const int8_t TRY_DC[4] = {  0, -1,  0,  1 };
        uint8_t k;
        for (k = 0u; k < 4u; k++) {
            int16_t ndc = dc - TRY_DC[k];
            int16_t ndr = dr - TRY_DR[k];
            int16_t nad = (ndc < 0) ? (int16_t)(-ndc) : ndc;
            int16_t nae = (ndr < 0) ? (int16_t)(-ndr) : ndr;
            if (nad + nae >= 3 && monster_try_step(m, slot, TRY_DR[k], TRY_DC[k], false, false)) {
                return;
            }
        }
    }
}

static void ai_step_monster(GameModel *m, uint8_t slot) {
    MonsterSlot *ms = &m->combat.monsters[slot];
    uint8_t cls = ms->class_id;

    switch (cls) {
        case 2u:
        case 20u:
        case 23u:
            ai_chase_player(m, slot);
            break;

        case 3u:
            ai_wall_follow(m, slot);
            break;

        case 4u:
        case 21u:
            /* Stationary (Barokusu) */
            break;

        case 5u:
            ai_charger(m, slot);
            break;

        case 6u:
        case 7u:
        case 9u:
        case 11u:
        case 18u:
            ai_patrol_reverse(m, slot, false, false);
            break;

        case 14u:
            /* 2x2 vertical patrol ($7EF7): avoids hazards forward, ignores on reverse ($7AE3) */
            ai_patrol_reverse(m, slot, false, true);
            break;

        case 24u:
            ai_patrol_reverse(m, slot, true, false);
            break;

        case 8u:
            ai_skittish(m, slot);
            break;

        case 10u: {
            /* Diagonal billiard-ball mover (exact Bank 1 $7E26-$7E96) */
            static const uint8_t CARD1[4] = { 2u, 3u, 0u, 1u }; /* $7E73: L, D, R, U */
            static const uint8_t CARD2[4] = { 3u, 0u, 1u, 2u }; /* $7E85: D, R, U, L */
            uint8_t d = (uint8_t)(ms->ai_state & 3u);
            if (monster_try_step(m, slot, DIAG_DR[d], DIAG_DC[d], true, false)) {
                break;
            }
            /* Call_001_7e3e: reflect off blocked cardinal edge(s) or 180 on corner */
            if (!monster_can_step(m, slot, AI_DR[CARD1[d]], AI_DC[CARD1[d]], true, false)) {
                ms->ai_state++;
                d = (uint8_t)(ms->ai_state & 3u);
                if (!monster_can_step(m, slot, DIAG_DR[d], DIAG_DC[d], true, false)) {
                    ms->ai_state++;
                }
            } else if (!monster_can_step(m, slot, AI_DR[CARD2[d]], AI_DC[CARD2[d]], true, false)) {
                ms->ai_state--;
                d = (uint8_t)(ms->ai_state & 3u);
                if (!monster_can_step(m, slot, DIAG_DR[d], DIAG_DC[d], true, false)) {
                    ms->ai_state--;
                }
            } else {
                ms->ai_state = (uint8_t)(ms->ai_state + 2u);
            }
            d = (uint8_t)(ms->ai_state & 3u);
            (void)monster_try_step(m, slot, DIAG_DR[d], DIAG_DC[d], true, false);
            break;
        }

        case 12u:
        case 15u:
        case 16u: {
            /* 2x2 rotational step avoiding hazards ($7F14) */
            uint8_t d;
            ms->ai_state++;
            d = (uint8_t)(ms->ai_state & 3u);
            (void)monster_try_step(m, slot, AI_DR[d], AI_DC[d], false, false);
            break;
        }

        case 27u: {
            /* 2x2 rotational step ignoring hazards ($7FE4 -> $7AE3) */
            uint8_t d;
            ms->ai_state++;
            d = (uint8_t)(ms->ai_state & 3u);
            (void)monster_try_step(m, slot, AI_DR[d], AI_DC[d], true, false);
            break;
        }

        case 13u: {
            /* 2x1 lava-dweller ($7EC8) */
            uint8_t d;
            ms->ai_state--;
            d = (uint8_t)(ms->ai_state & 3u);
            (void)monster_try_step(m, slot, AI_DR[d], AI_DC[d], false, true);
            break;
        }

        case 17u: {
            /* 2x2 horizontal oscillator avoiding hazards ($7F29) */
            static const int8_t DC17[4] = { 1, 1, -1, -1 };
            ms->ai_state++;
            (void)monster_try_step(m, slot, 0, DC17[ms->ai_state & 3u], false, false);
            break;
        }

        case 19u: {
            /* Minotaur 4-square loop ($7F77) */
            static const int8_t DR19[4] = {  0, -1,  0,  1 };
            static const int8_t DC19[4] = { -1,  0,  1,  0 };
            uint8_t tries;
            for (tries = 0u; tries < 3u; tries++) {
                uint8_t d;
                ms->ai_state++;
                d = (uint8_t)(ms->ai_state & 3u);
                if (monster_try_step(m, slot, DR19[d], DC19[d], false, false)) {
                    break;
                }
            }
            break;
        }

        case 22u: {
            /* 1x1 horizontal oscillator ignoring hazards ($7F97 -> $7FA5) */
            static const int8_t DC22[4] = { 1, 1, -1, -1 };
            ms->ai_state++;
            (void)monster_try_step(m, slot, 0, DC22[ms->ai_state & 3u], true, false);
            break;
        }

        case 25u:
            /* Mimic ($7FBA): waking is handled before attack check in monsters_run_turn() */
            break;

        case 26u: {
            /* 1x2 8-step figure ignoring hazards ($7FD7 -> $7AB1) */
            static const uint8_t D26[8] = { 3u, 0u, 1u, 2u, 3u, 2u, 1u, 0u };
            uint8_t d;
            ms->ai_state++;
            d = D26[ms->ai_state & 7u];
            (void)monster_try_step(m, slot, AI_DR[d], AI_DC[d], true, false);
            break;
        }

        default:
            break;
    }
}

bool monsters_run_turn_ex(
    GameModel *m,
    const DungeonRomSource *rom,
    CombatAnimHookFn hook,
    void *ctx
) {
    uint8_t i;
    bool any_attacked = false;

    if (m == NULL || m->scene != SCENE_DUNGEON || m->dungeon.run_outcome != RUN_ACTIVE) {
        return false;
    }

    for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
        MonsterSlot *ms = &m->combat.monsters[i];
        if (ms->class_id == 0u) {
            continue;
        }

        /* Exact Bank 1 $451F-$4584: ASM processes ALL 36 slots 0..35 to completion
         * before Bank 0 $0B33 checks HP==0 -> Game Over (never early-breaks on death).
         */
        /* Exact Mimic ($7FBA-$7FD6): wake (anim_state 6->4, anim_mask 0->1) BEFORE
         * checking adjacent attack so anim_mask updates even when retaliating immediately!
         */
        if (ms->class_id == 25u && ms->anim_state == 6u) {
            if (ms->hp == ms->extra_state) {
                continue;
            }
            ms->anim_state = (uint8_t)(ms->anim_state - 2u);
            ms->anim_mask++;
        }

        /* Active-room monster checks adjacent attack before moving (Call_001_7966). */
        if (monster_adjacent_to_player(m, i)) {
            uint8_t is_crit = 0u;
            uint8_t dmg = combat_calculate_damage_ex(m, false, i, rom, &is_crit);
            m->combat.last_damage       = dmg;
            m->combat.last_combat_actor = 2u;
            any_attacked = true;

            if (dmg == COMBAT_DAMAGE_POISON) {
                m->combat.poison_turns = COMBAT_POISON_DURATION;
                m->dungeon.last_world_event = WORLD_EVENT_PLAYER_POISONED;
                m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
            } else {
                if (m->stats.hp > dmg) {
                    m->stats.hp = (uint8_t)(m->stats.hp - dmg);
                    m->dungeon.last_world_event = WORLD_EVENT_MONSTER_ATTACKED;
                } else {
                    m->stats.hp = 0u;
                    m->dungeon.run_outcome = RUN_GAME_OVER;
                    m->dungeon.last_world_event = WORLD_EVENT_PLAYER_DIED;
                }
                m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
            }
            if (hook != NULL) {
                CombatAnimEvent ev;
                ev.actor_kind   = COMBAT_ANIM_ACTOR_MONSTER;
                ev.monster_slot = i;
                ev.damage       = dmg;
                ev.flags        = is_crit ? COMBAT_ANIM_FLAG_CRIT : 0u;
                ev.hp_after     = m->stats.hp;
                hook(&ev, ctx);
            }
            continue;
        }

        ai_step_monster(m, i);
    }

    return any_attacked;
}

bool monsters_run_turn(GameModel *m, const DungeonRomSource *rom) {
    return monsters_run_turn_ex(m, rom, NULL, NULL);
}

uint8_t monsters_change_in_active_room(GameModel *m, const DungeonRomSource *rom) {
    uint8_t i, changed = 0u;
    uint8_t cur_room;

    if (m == NULL || !is_valid_room(&m->dungeon, m->dungeon.active_room)) {
        return 0u;
    }
    cur_room = m->dungeon.active_room;

    /* Exact port of Call_001_56d2_ChangeTransformMonstersInRoom */
    for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
        MonsterSlot *ms = &m->combat.monsters[i];
        uint8_t old_cls, r, c, sel, new_cls, old_sz, new_sz;

        if (ms->class_id == 0u || ms->room_id != cur_room) {
            continue;
        }
        old_cls = ms->class_id;
        r       = ms->row;
        c       = ms->col;
        old_sz  = cn_monster_size_tier(old_cls);

        /* Bank 2 $5F7C selector: 0 -> replace_class_a ($C264), nonzero -> replace_class_b ($C265) */
        sel = (old_cls < 28u && rom != NULL && rom->read_u8 != NULL)
            ? cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(0x5F7Cu + old_cls))
            : 0u;
        new_cls = (sel == 0u) ? m->combat.replace_class_a : m->combat.replace_class_b;
        new_sz  = cn_monster_size_tier(new_cls);

        /* Adjust room monster size budget */
        {
            uint8_t bidx = (uint8_t)(cur_room - 1u);
            uint8_t b = m->combat.room_monster_budget[bidx];
            b = (b > old_sz) ? (uint8_t)(b - old_sz) : 0u;
            m->combat.room_monster_budget[bidx] = (uint8_t)(b + new_sz);
        }

        monster_init_slot(m, i, new_cls, cur_room, r, c, rom, false);
        changed++;
    }

    return changed;
}

uint8_t monsters_clear_active_room(GameModel *m, const DungeonRomSource *rom) {
    uint8_t i, removed = 0u;
    uint8_t cur_room;
    (void)rom;

    if (m == NULL || !is_valid_room(&m->dungeon, m->dungeon.active_room)) {
        return 0u;
    }
    cur_room = m->dungeon.active_room;

    /* Exact Bank 1 $4289 -> Call_001_5782 -> Jump_001_4b08_RemoveMonsterSlot:
     * removes every monster tagged with active_room, releasing room budget,
     * with NO item drop and NO monster-quest kill credit.
     */
    for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
        MonsterSlot *ms = &m->combat.monsters[i];
        if (ms->class_id == 0u || ms->room_id != cur_room) {
            continue;
        }
        {
            uint8_t sz = cn_monster_size_tier(ms->class_id);
            uint8_t bidx = (uint8_t)(cur_room - 1u);
            if (m->combat.room_monster_budget[bidx] > sz) {
                m->combat.room_monster_budget[bidx] = (uint8_t)(m->combat.room_monster_budget[bidx] - sz);
            } else {
                m->combat.room_monster_budget[bidx] = 0u;
            }
        }
        memset(ms, 0, sizeof(*ms));
        removed++;
    }
    if (removed > 0u) {
        m->dungeon.view_dirty |= VIEW_DIRTY_ROOM;
    }
    return removed;
}
