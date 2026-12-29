/*
 * Cave Noire — Portable C99 Inventory, All-30-Items, Status & SRAM Engine
 * (c_src/items_sram.c)
 *
 * Faithful humanized C99 port of:
 *   - Bank 1 $4E5A-$5781 : 8-slot inventory, chests, ground pickup/gold ($50DF),
 *                          sword/shield equipment ($510A/$510E), buff tables
 *                          ($5125-$5189), and all 31 item IDs ($01-$1F)
 *   - Bank 0 $0B46/$0DB5/$33B6 : Poison tick & buff duration countdown
 *   - Bank 0 $0EDB-$1033 : 512-byte Konami SRAM ($A000-$A1FF) format
 *
 * ZERO GBDK / hardware dependencies: compiles cleanly into ROM Bank 10
 * (-Wf-bo10) under GBDK-2020/SDCC and natively under host GCC/Clang (-std=c99).
 */

#include <stddef.h>
#include <string.h>
#include "items_sram.h"
#include "dungeon_common.h"

/* Exact Bank 1 level-indexed tables (indices 0..9 = quest_level 1..10). */
static const uint8_t ATK_DEF_BUFF_TURNS[10] = { 5u, 6u, 7u, 8u, 9u, 10u, 11u, 12u, 13u, 14u };
static const uint8_t ATK_DEF_BUFF_MAG[10]   = { 4u, 4u, 4u, 4u, 4u,  4u,  5u,  5u,  6u,  6u };
static const uint8_t CLOAK_BUFF_TURNS[10]   = { 8u, 8u, 8u, 9u, 9u,  9u, 10u, 12u, 13u, 16u };
static const uint8_t FIRE_SPELL_DAMAGE[10]  = { 12u, 12u, 12u, 12u, 12u, 13u, 13u, 13u, 13u, 15u };

/* PlayerFacing deltas (0=R, 1=L, 2=U, 3=D; Bank 0 $368E). */
static const int8_t FACE_DR[4] = {  0,  0, -1,  1 };
static const int8_t FACE_DC[4] = {  1, -1,  0,  0 };

/* Single non-inline Bank 10 helper (avoids SDCC static-inline code bloat across banks). */
static void items_refresh_crack_warning(DungeonState *d) {
    int16_t nr, nc;
    uint8_t f;
    if (d == NULL || d->active_room < 1u || d->active_room > d->room_count) {
        return;
    }
    f  = (uint8_t)(d->player_facing & 3u);
    nr = (int16_t)d->player_row + (int16_t)FACE_DR[f];
    nc = (int16_t)d->player_col + (int16_t)FACE_DC[f];
    d->warning_flags &= (uint8_t)(~WORLD_WARN_CRACK_AHEAD);
    if (nr >= 0 && nr < (int16_t)DUNGEON_ROOM_ROWS &&
        nc >= 0 && nc < (int16_t)DUNGEON_ROOM_COLS) {
        uint8_t t = d->rooms[d->active_room - 1u].tiles[(uint8_t)nr][(uint8_t)nc];
        if (t == TILE_CRACK || t == TILE_CRACK_RAW) {
            d->warning_flags |= WORLD_WARN_CRACK_AHEAD;
        }
    }
}

/* Exact Bank 1 $55DD Orb ($07) floor-scan priority list: (item_id, result_code). */
static const uint8_t ORB_SCAN_TABLE[9][2] = {
    { ITEM_ORB,      0x07u },
    { ITEM_SWORD_1,  0x08u },
    { ITEM_SWORD_2,  0x08u },
    { ITEM_SWORD_3,  0x08u },
    { ITEM_SWORD_4,  0x08u },
    { ITEM_SHIELD_1, 0x09u },
    { ITEM_SHIELD_2, 0x09u },
    { ITEM_SHIELD_3, 0x09u },
    { ITEM_SHIELD_4, 0x09u }
};

static uint8_t level_idx(const GameModel *m) {
    uint8_t lvl = m->quest.quest_level;
    if (lvl < 1u) lvl = 1u;
    if (lvl > MODEL_MAX_LEVEL) lvl = MODEL_MAX_LEVEL;
    return (uint8_t)(lvl - 1u);
}

static bool is_valid_room(const DungeonState *d, uint8_t rid) {
    return (rid >= 1u && rid <= d->room_count && rid <= DUNGEON_MAX_ROOMS);
}

static uint8_t find_monster_at_local(const GameModel *m, uint8_t room_id, uint8_t r, uint8_t c) {
    uint8_t i;
    for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
        if (cn_monster_occupies(&m->combat.monsters[i], room_id, r, c)) {
            return i;
        }
    }
    return 0xFFu;
}

/* -------------------------------------------------------------------------
 * Inventory Management (Bank 1 $4E5A-$4EC7)
 * ------------------------------------------------------------------------- */

uint8_t inv_count(const GameModel *m) {
    uint8_t i, cnt = 0u;
    if (m == NULL) return 0u;
    for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
        if (m->inventory[i] != ITEM_NONE) {
            cnt++;
        }
    }
    return cnt;
}

uint8_t inv_count_of_type(const GameModel *m, uint8_t item_id) {
    uint8_t i, cnt = 0u;
    if (m == NULL) return 0u;
    for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
        if (m->inventory[i] == item_id) {
            cnt++;
        }
    }
    return cnt;
}

void inv_compact(GameModel *m) {
    uint8_t i, w = 0u;
    if (m == NULL) return;
    for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
        if (m->inventory[i] != ITEM_NONE) {
            m->inventory[w++] = m->inventory[i];
        }
    }
    while (w < MODEL_INVENTORY_SIZE) {
        m->inventory[w++] = ITEM_NONE;
    }
}

uint8_t inv_find_type(const GameModel *m, uint8_t item_id) {
    uint8_t i;
    if (m == NULL) return 0xFFu;
    for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
        if (m->inventory[i] == item_id) {
            return i;
        }
    }
    return 0xFFu;
}

void inv_recalc_equipment(GameModel *m) {
    uint8_t id;
    uint8_t best_sw = 0u, best_sh = 0u;
    if (m == NULL) return;

    /* Exact Call_001_4ea0_FindAnySword: searches $1B down to $18 */
    for (id = ITEM_SWORD_4; id >= ITEM_SWORD_1; id--) {
        if (inv_find_type(m, id) != 0xFFu) {
            best_sw = cn_sword_bonus_for(id);
            break;
        }
    }
    /* Exact Call_001_4eae_FindAnyShield: searches $1F down to $1C */
    for (id = ITEM_SHIELD_4; id >= ITEM_SHIELD_1; id--) {
        if (inv_find_type(m, id) != 0xFFu) {
            best_sh = cn_shield_bonus_for(id);
            break;
        }
    }
    m->combat.sword_bonus  = best_sw;
    m->combat.shield_bonus = best_sh;

    /* Exact Call_001_50a2_CountItemType7ToC16C */
    if (m->quest.quest_type == QUEST_ORB) {
        m->dungeon.quest_progress = inv_count_of_type(m, ITEM_ORB);
        m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
    }
}

bool inv_add(GameModel *m, uint8_t item_id) {
    uint8_t cnt;
    if (m == NULL || item_id == ITEM_NONE) return false;
    inv_compact(m);
    cnt = inv_count(m);
    if (cnt >= MODEL_INVENTORY_SIZE) {
        return false;
    }
    m->inventory[cnt] = item_id;
    inv_recalc_equipment(m);
    return true;
}

bool inv_consume_slot(GameModel *m, uint8_t slot) {
    if (m == NULL || slot >= MODEL_INVENTORY_SIZE || m->inventory[slot] == ITEM_NONE) {
        return false;
    }
    /* Exact ASM Bank 1 $4EBC/$4EC8: zeroes the slot WITHOUT compacting immediately;
     * compaction happens on next Item Menu open ($4DE9) or pickup ($36F4).
     */
    m->inventory[slot] = ITEM_NONE;
    inv_recalc_equipment(m);
    return true;
}

bool inv_consume_type(GameModel *m, uint8_t item_id) {
    uint8_t slot;
    if (m == NULL || item_id == ITEM_NONE) return false;
    slot = inv_find_type(m, item_id);
    if (slot == 0xFFu) {
        return false;
    }
    return inv_consume_slot(m, slot);
}

/* -------------------------------------------------------------------------
 * Chest Opening, Ground Pickup & Dropping ($4F3D / $36E0 / $4EC8 / $50DF)
 * ------------------------------------------------------------------------- */

WorldEvent item_open_chest(GameModel *m, uint8_t overlay_slot) {
    DungeonState *d;
    if (m == NULL || overlay_slot >= DUNGEON_MAX_OVERLAYS) {
        return WORLD_EVENT_NONE;
    }
    d = &m->dungeon;
    if ((d->overlay_item[overlay_slot] & DUNGEON_CHEST_CLOSED_BIT) == 0u) {
        return WORLD_EVENT_NONE;
    }
    /* Clear bit 7 to reveal the item on the floor (does NOT add to inventory yet). */
    d->overlay_item[overlay_slot] &= (uint8_t)(~DUNGEON_CHEST_CLOSED_BIT);
    d->turn_count++;
    d->view_dirty |= VIEW_DIRTY_ROOM;
    d->last_world_event = WORLD_EVENT_CHEST_OPENED;
    return WORLD_EVENT_CHEST_OPENED;
}

WorldEvent item_pickup_at_player(GameModel *m) {
    DungeonState *d;
    DungeonRoom *rm;
    uint8_t raw, slot, ov, item_id;

    if (m == NULL || m->scene != SCENE_DUNGEON) {
        return WORLD_EVENT_NONE;
    }
    d = &m->dungeon;
    if (!is_valid_room(d, d->active_room)) {
        return WORLD_EVENT_NONE;
    }
    rm  = &d->rooms[d->active_room - 1u];
    raw = rm->tiles[d->player_row][d->player_col];
    if ((raw & DUNGEON_OVERLAY_FLAG) == 0u) {
        return WORLD_EVENT_NONE;
    }
    slot = (uint8_t)(raw & 0x7Fu);
    ov = d->overlay_item[slot];
    if (ov == 0u || (ov & DUNGEON_CHEST_CLOSED_BIT) != 0u) {
        return WORLD_EVENT_NONE;
    }
    item_id = (uint8_t)(ov & 0x7Fu);

    /* Gold piles ($10 / $11) do not require an inventory slot (jr_000_371a / $50DF). */
    if (item_id == ITEM_GOLD_A || item_id == ITEM_GOLD_B) {
        uint8_t bound, rolled;
        d->overlay_item[slot] = 0u;
        rm->tiles[d->player_row][d->player_col] = d->overlay_under_tile[slot];

        if (item_id == ITEM_GOLD_A) {
            bound = (uint8_t)((m->current_floor >> 1) + 1u);
        } else {
            bound = (uint8_t)(m->stats.lucky >> 1);
        }
        rolled = cn_clamp_99((uint16_t)cn_rng_next_site(&m->rng_state, bound, CN_RNG_SITE_GOLD_AMOUNT) + 1u);
        if (m->quest.quest_type == QUEST_GOLD) {
            d->quest_progress = cn_clamp_99((uint16_t)d->quest_progress + (uint16_t)rolled);
        }
        m->combat.last_damage = rolled; /* Expose rolled gold amount for inspection */
        d->turn_count++;
        d->view_dirty |= (VIEW_DIRTY_ROOM | VIEW_DIRTY_HUD);
        d->last_world_event = WORLD_EVENT_GOLD_PICKED_UP;
        return WORLD_EVENT_GOLD_PICKED_UP;
    }

    /* Normal items require a free inventory slot (< 8 items, jr_000_36f3). */
    inv_compact(m);
    if (inv_count(m) >= MODEL_INVENTORY_SIZE) {
        return WORLD_EVENT_NONE;
    }

    d->overlay_item[slot] = 0u;
    rm->tiles[d->player_row][d->player_col] = d->overlay_under_tile[slot];

    /* Immediate-apply items caught by Bank 1 $50AC on pickup dismiss:
     *   $06 (Luck)   -> permanent +1 Lucky (not kept in slot)
     *   $12 (HP-Up)  -> permanent +1 MaxHP & +1 HP (not kept in slot)
     */
    if (item_id == ITEM_LUCK) {
        m->stats.lucky = cn_clamp_99((uint16_t)m->stats.lucky + 1u);
    } else if (item_id == ITEM_HP_UP) {
        m->stats.max_hp = cn_clamp_99((uint16_t)m->stats.max_hp + 1u);
        m->stats.hp     = cn_clamp_99((uint16_t)m->stats.hp + 1u);
    } else {
        (void)inv_add(m, item_id);
    }

    d->turn_count++;
    d->view_dirty |= (VIEW_DIRTY_ROOM | VIEW_DIRTY_HUD);
    d->last_world_event = WORLD_EVENT_ITEM_PICKED_UP;
    return WORLD_EVENT_ITEM_PICKED_UP;
}

WorldEvent item_begin_pickup_at_player(GameModel *m) {
    DungeonState *d;
    DungeonRoom *rm;
    uint8_t raw, slot, ov, item_id, cnt;

    if (m == NULL || m->scene != SCENE_DUNGEON) {
        return WORLD_EVENT_NONE;
    }
    d = &m->dungeon;
    if (!is_valid_room(d, d->active_room)) {
        return WORLD_EVENT_NONE;
    }
    rm  = &d->rooms[d->active_room - 1u];
    raw = rm->tiles[d->player_row][d->player_col];
    if ((raw & DUNGEON_OVERLAY_FLAG) == 0u) {
        return WORLD_EVENT_NONE;
    }
    slot = (uint8_t)(raw & 0x7Fu);
    ov = d->overlay_item[slot];
    if (ov == 0u || (ov & DUNGEON_CHEST_CLOSED_BIT) != 0u) {
        return WORLD_EVENT_NONE;
    }
    item_id = (uint8_t)(ov & 0x7Fu);

    /* Gold piles ($10 / $11): jr_000_371a -> $C125=4 popup (POPUP_PICKUP_GOLD) */
    if (item_id == ITEM_GOLD_A || item_id == ITEM_GOLD_B) {
        uint8_t bound, rolled;
        d->overlay_item[slot] = 0u;
        rm->tiles[d->player_row][d->player_col] = d->overlay_under_tile[slot];

        if (item_id == ITEM_GOLD_A) {
            bound = (uint8_t)((m->current_floor >> 1) + 1u);
        } else {
            bound = (uint8_t)(m->stats.lucky >> 1);
        }
        rolled = cn_clamp_99((uint16_t)cn_rng_next_site(&m->rng_state, bound, CN_RNG_SITE_GOLD_AMOUNT) + 1u);
        if (m->quest.quest_type == QUEST_GOLD) {
            d->quest_progress = cn_clamp_99((uint16_t)d->quest_progress + (uint16_t)rolled);
        }
        m->combat.last_damage       = rolled;
        m->combat.substate          = SUBSTATE_POPUP;
        m->combat.popup_kind        = POPUP_PICKUP_GOLD;
        m->combat.pending_pickup_id = ITEM_NONE;
        d->turn_count++;
        d->view_dirty |= (VIEW_DIRTY_ROOM | VIEW_DIRTY_HUD);
        d->last_world_event = WORLD_EVENT_GOLD_PICKED_UP;
        return WORLD_EVENT_GOLD_PICKED_UP;
    }

    /* Regular item: jr_000_36f3 compacts inventory & checks count < 8; full falls through to menu! */
    inv_compact(m);
    cnt = inv_count(m);
    if (cnt >= MODEL_INVENTORY_SIZE) {
        return WORLD_EVENT_NONE;
    }

    m->inventory[cnt]           = item_id;
    m->combat.pending_pickup_id = item_id;
    /* Exact ASM Bank1_503F: Orb count ($C16C) updates immediately on pickup popup entry! */
    if (m->quest.quest_type == QUEST_ORB) {
        m->dungeon.quest_progress = inv_count_of_type(m, ITEM_ORB);
    }
    d->overlay_item[slot]       = 0u;
    rm->tiles[d->player_row][d->player_col] = d->overlay_under_tile[slot];
    m->combat.substate          = SUBSTATE_POPUP;
    m->combat.popup_kind        = POPUP_PICKUP_ITEM;
    d->view_dirty |= (VIEW_DIRTY_ROOM | VIEW_DIRTY_HUD);
    d->last_world_event = WORLD_EVENT_ITEM_PICKED_UP;
    return WORLD_EVENT_ITEM_PICKED_UP;
}

bool item_confirm_pickup(GameModel *m) {
    uint8_t item_id;
    if (m == NULL) {
        return false;
    }
    item_id = m->combat.pending_pickup_id;
    m->combat.pending_pickup_id = ITEM_NONE;

    /* Exact Bank 1 $50AC dispatch:
     *   $1C..$1F Shield -> recalc + POPUP_STAT ($C125=$0E)
     *   $18..$1B Sword  -> recalc + POPUP_STAT ($C125=$0E)
     *   $06 Luck        -> consume + Lucky+1 + POPUP_STAT ($C125=$0E)
     *   $12 HP-Up       -> consume + MaxHP+1 & HP+1 + POPUP_STAT ($C125=$0E)
     *   others          -> recount Orbs + finish turn
     */
    if (item_id >= ITEM_SWORD_1 && item_id <= ITEM_SHIELD_4) {
        inv_recalc_equipment(m);
        m->combat.substate        = SUBSTATE_POPUP;
        m->combat.popup_kind      = POPUP_STAT;
        m->combat.stat_popup_kind = (item_id <= ITEM_SWORD_4) ? 2u : 3u;
        m->dungeon.turn_count++;
        m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
        return true;
    }
    if (item_id == ITEM_LUCK) {
        (void)inv_consume_type(m, ITEM_LUCK);
        m->stats.lucky = cn_clamp_99((uint16_t)m->stats.lucky + 1u);
        m->combat.substate        = SUBSTATE_POPUP;
        m->combat.popup_kind      = POPUP_STAT;
        m->combat.stat_popup_kind = 4u;
        m->dungeon.turn_count++;
        m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
        return true;
    }
    if (item_id == ITEM_HP_UP) {
        (void)inv_consume_type(m, ITEM_HP_UP);
        m->stats.max_hp = cn_clamp_99((uint16_t)m->stats.max_hp + 1u);
        m->stats.hp     = cn_clamp_99((uint16_t)m->stats.hp + 1u);
        m->combat.substate        = SUBSTATE_POPUP;
        m->combat.popup_kind      = POPUP_STAT;
        m->combat.stat_popup_kind = 1u;
        m->dungeon.turn_count++;
        m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
        return true;
    }

    if (m->quest.quest_type == QUEST_ORB) {
        m->dungeon.quest_progress = inv_count_of_type(m, ITEM_ORB);
    }
    m->combat.substate   = SUBSTATE_EXPLORE;
    m->combat.popup_kind = POPUP_NONE;
    m->dungeon.turn_count++;
    m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
    return false;
}

WorldEvent item_drop_slot(GameModel *m, uint8_t inv_slot) {
    DungeonState *d;
    DungeonRoom *rm;
    uint8_t item_id, raw, ov_slot;

    if (m == NULL || inv_slot >= MODEL_INVENTORY_SIZE) {
        return WORLD_EVENT_NONE;
    }
    item_id = m->inventory[inv_slot];
    if (item_id == ITEM_NONE) {
        return WORLD_EVENT_NONE;
    }
    d = &m->dungeon;
    if (!is_valid_room(d, d->active_room)) {
        return WORLD_EVENT_NONE;
    }
    rm  = &d->rooms[d->active_room - 1u];
    raw = rm->tiles[d->player_row][d->player_col];
    if ((raw & DUNGEON_OVERLAY_FLAG) != 0u) {
        return WORLD_EVENT_NONE;
    }

    for (ov_slot = 0u; ov_slot < DUNGEON_MAX_OVERLAYS; ov_slot++) {
        if (d->overlay_item[ov_slot] == 0u) {
            d->overlay_item[ov_slot]       = (uint8_t)(item_id & 0x7Fu);
            d->overlay_under_tile[ov_slot] = raw;
            rm->tiles[d->player_row][d->player_col] = (uint8_t)(DUNGEON_OVERLAY_FLAG | ov_slot);
            if ((uint8_t)(ov_slot + 1u) > d->overlay_count) {
                d->overlay_count = (uint8_t)(ov_slot + 1u);
            }
            (void)inv_consume_slot(m, inv_slot);
            d->turn_count++;
            d->view_dirty |= (VIEW_DIRTY_ROOM | VIEW_DIRTY_HUD);
            d->last_world_event = WORLD_EVENT_ITEM_DROPPED;
            return WORLD_EVENT_ITEM_DROPPED;
        }
    }
    return WORLD_EVENT_NONE;
}

/* -------------------------------------------------------------------------
 * All-30-Items Effect Dispatch (Bank 1 $5190-$5781)
 * ------------------------------------------------------------------------- */

static bool find_adjacent_matching_tile(
    const GameModel *m,
    uint8_t match_tile,
    uint8_t start_facing,
    uint8_t *out_facing,
    uint8_t *out_r,
    uint8_t *out_c
) {
    const DungeonState *d = &m->dungeon;
    const DungeonRoom *rm;
    uint8_t k;

    if (!is_valid_room(d, d->active_room)) {
        return false;
    }
    rm = &d->rooms[d->active_room - 1u];

    for (k = 0u; k < 4u; k++) {
        uint8_t f = (uint8_t)((start_facing + k) & 3u);
        int16_t nr = (int16_t)d->player_row + (int16_t)FACE_DR[f];
        int16_t nc = (int16_t)d->player_col + (int16_t)FACE_DC[f];
        if (nr >= 0 && nr < (int16_t)DUNGEON_ROOM_ROWS &&
            nc >= 0 && nc < (int16_t)DUNGEON_ROOM_COLS) {
            uint8_t raw = rm->tiles[(uint8_t)nr][(uint8_t)nc];
            if (raw == match_tile) {
                *out_facing = f;
                *out_r      = (uint8_t)nr;
                *out_c      = (uint8_t)nc;
                return true;
            }
        }
    }
    return false;
}

static void clear_exposed_overlay_at(DungeonState *d, DungeonRoom *rm, uint8_t r, uint8_t c) {
    uint8_t raw = rm->tiles[r][c];
    if ((raw & DUNGEON_OVERLAY_FLAG) != 0u) {
        uint8_t slot = (uint8_t)(raw & 0x7Fu);
        if ((d->overlay_item[slot] & DUNGEON_CHEST_CLOSED_BIT) == 0u) {
            d->overlay_item[slot] = 0u;
            rm->tiles[r][c] = d->overlay_under_tile[slot];
        }
    }
}

void item_use_slot(
    GameModel *m,
    uint8_t slot,
    const DungeonRomSource *rom,
    ItemEffectResult *out
) {
    uint8_t item_id, lidx;

    if (out == NULL) {
        return;
    }
    memset(out, 0, sizeof(*out));
    if (m == NULL || slot >= MODEL_INVENTORY_SIZE) {
        return;
    }
    item_id = m->inventory[slot];
    if (item_id == ITEM_NONE) {
        return;
    }
    lidx = level_idx(m);
    (void)rom;

    switch (item_id) {
        case ITEM_HEAL:
        case ITEM_HEAL_B:
            /* $51DB / $51E4: HP = min(MaxHP, HP + Lucky), enters $C125=$0E stat popup */
            {
                uint16_t nhp = (uint16_t)m->stats.hp + (uint16_t)m->stats.lucky;
                if (nhp > m->stats.max_hp) {
                    nhp = m->stats.max_hp;
                }
                m->stats.hp = (uint8_t)nhp;
            }
            m->combat.stat_popup_kind = (item_id == ITEM_HEAL) ? 0u : 6u;
            (void)inv_consume_type(m, item_id);
            m->dungeon.turn_count++;
            m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
            m->dungeon.last_world_event = WORLD_EVENT_ITEM_USED;
            out->code = ITEM_RES_STAT_POPUP;
            return;

        case ITEM_ANTIDOTE:
            /* $520A: cure poison, enters $C125=$0E stat popup */
            m->combat.poison_turns = 0u;
            m->combat.stat_popup_kind = 5u;
            (void)inv_consume_type(m, item_id);
            m->dungeon.turn_count++;
            m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
            m->dungeon.last_world_event = WORLD_EVENT_ITEM_USED;
            out->code = ITEM_RES_STAT_POPUP;
            return;

        case ITEM_ATTACK:
            /* $5218: clear temp bonuses, set temp ATK bonus + level-indexed turns ($C125=$0E) */
            m->combat.temp_atk_bonus = ATK_DEF_BUFF_MAG[lidx];
            m->combat.temp_def_bonus = 0u;
            m->combat.active_buff    = BUFF_ATTACK;
            m->combat.buff_turns     = ATK_DEF_BUFF_TURNS[lidx];
            m->combat.stat_popup_kind = 2u;
            (void)inv_consume_type(m, item_id);
            m->dungeon.turn_count++;
            m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
            m->dungeon.last_world_event = WORLD_EVENT_ITEM_USED;
            out->code = ITEM_RES_STAT_POPUP;
            return;

        case ITEM_DEFENSE:
            /* $5239: clear temp bonuses, set temp DEF bonus + level-indexed turns ($C125=$0E) */
            m->combat.temp_atk_bonus = 0u;
            m->combat.temp_def_bonus = ATK_DEF_BUFF_MAG[lidx];
            m->combat.active_buff    = BUFF_DEFENSE;
            m->combat.buff_turns     = ATK_DEF_BUFF_TURNS[lidx];
            m->combat.stat_popup_kind = 3u;
            (void)inv_consume_type(m, item_id);
            m->dungeon.turn_count++;
            m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
            m->dungeon.last_world_event = WORLD_EVENT_ITEM_USED;
            out->code = ITEM_RES_STAT_POPUP;
            return;

        case ITEM_CLOAK:
            /* $5403: clear temp ATK/DEF bonuses, set Cloak invisibility turns (no $0E popup) */
            m->combat.temp_atk_bonus = 0u;
            m->combat.temp_def_bonus = 0u;
            m->combat.active_buff    = BUFF_CLOAK;
            m->combat.buff_turns     = CLOAK_BUFF_TURNS[lidx];
            (void)inv_consume_type(m, item_id);
            m->dungeon.turn_count++;
            m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
            m->dungeon.last_world_event = WORLD_EVENT_ITEM_USED;
            out->code = ITEM_RES_DONE;
            return;

        case ITEM_ORB:
            /* $55AC -> $660F: scan floor $D500 overlays for Orb/Sword/Shield without
             * consuming Orb AND without consuming a turn ($C125=$18 -> A/B -> $C125=1).
             */
            {
                uint8_t k, s;
                uint8_t found_code = 0x0Bu; /* Nothing special left on floor */
                for (k = 0u; k < 9u && found_code == 0x0Bu; k++) {
                    uint8_t want = ORB_SCAN_TABLE[k][0];
                    for (s = 0u; s < DUNGEON_MAX_OVERLAYS; s++) {
                        if ((m->dungeon.overlay_item[s] & 0x7Fu) == want) {
                            found_code = ORB_SCAN_TABLE[k][1];
                            break;
                        }
                    }
                }
                m->combat.last_orb_scan_result = found_code;
                m->dungeon.turn_count++;
                m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
                m->dungeon.last_world_event = WORLD_EVENT_ITEM_USED;
                out->code = ITEM_RES_ORB_SCAN;
                return;
            }

        case ITEM_LAMPLIT:
            /* $55F0: reveal current dark room completely ($C253=$68 covers full 8x10) */
            if (is_valid_room(&m->dungeon, m->dungeon.active_room)) {
                DungeonRoom *rm = &m->dungeon.rooms[m->dungeon.active_room - 1u];
                uint8_t r;
                for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
                    rm->dark_rows[r] = 0u;
                }
                m->dungeon.view_dirty |= VIEW_DIRTY_ROOM;
            }
            (void)inv_consume_type(m, item_id);
            m->dungeon.turn_count++;
            m->dungeon.last_world_event = WORLD_EVENT_ITEM_USED;
            out->code = ITEM_RES_DONE;
            return;

        case ITEM_CHANGE:
            /* $56B3: transform all monsters in active_room via Bank 9 */
            (void)inv_consume_type(m, item_id);
            m->dungeon.turn_count++;
            m->dungeon.last_world_event = WORLD_EVENT_ITEM_USED;
            out->code = ITEM_RES_CHANGE_ROOM;
            return;

        case ITEM_FIRE:
        case ITEM_BOULDER:
        case ITEM_FLIGHT:
        case ITEM_FAIGAA:
            /* $542E / $5547 / $5327 / $547E: open free-moving aim cursor at player pos */
            m->combat.pending_item_id = item_id;
            m->combat.cursor_row      = m->dungeon.player_row;
            m->combat.cursor_col      = m->dungeon.player_col;
            if (item_id == ITEM_FAIGAA) {
                /* 2x2 cursor clamped to row 0..6, col 0..8 (Call_000_3d79) */
                if (m->combat.cursor_row > 6u) m->combat.cursor_row = 6u;
                if (m->combat.cursor_col > 8u) m->combat.cursor_col = 8u;
            }
            m->combat.substate = SUBSTATE_AIM_CURSOR;
            out->code = ITEM_RES_NEED_AIM;
            return;

        case ITEM_STAIRS:
            /* $539C: scan 4 adjacent tiles for raw TILE_FLOOR ($09) */
            {
                uint8_t nf = 0u, nr = 0u, nc = 0u;
                if (find_adjacent_matching_tile(m, TILE_FLOOR, m->dungeon.player_facing, &nf, &nr, &nc)) {
                    m->dungeon.player_facing  = nf;
                    items_refresh_crack_warning(&m->dungeon);
                    m->combat.pending_item_id = ITEM_STAIRS;
                    m->combat.cursor_row      = nr;
                    m->combat.cursor_col      = nc;
                    m->combat.substate        = SUBSTATE_ADJ_ITEM;
                    out->code = ITEM_RES_NEED_ADJ;
                }
                return;
            }

        case ITEM_KEY:
            /* $5726: scan 4 adjacent tiles for TILE_FAIRY_CAGE ($22) */
            {
                uint8_t nf = 0u, nr = 0u, nc = 0u;
                if (find_adjacent_matching_tile(m, TILE_FAIRY_CAGE, m->dungeon.player_facing, &nf, &nr, &nc)) {
                    m->dungeon.player_facing  = nf;
                    items_refresh_crack_warning(&m->dungeon);
                    m->combat.pending_item_id = ITEM_KEY;
                    m->combat.cursor_row      = nr;
                    m->combat.cursor_col      = nc;
                    m->combat.substate        = SUBSTATE_ADJ_ITEM;
                    out->code = ITEM_RES_NEED_ADJ;
                }
                return;
            }

        /* No-op in item-use menu: unused IDs ($0F/$15-$17), gold ($10/$11),
         * passive equipment ($18-$1F) — exact Bank 1 $525C behavior.
         */
        default:
            return;
    }
}

void item_step_aim_cursor(
    GameModel *m,
    uint8_t pressed_input,
    const DungeonRomSource *rom,
    ItemEffectResult *out
) {
    DungeonState *d;
    DungeonRoom *rm;
    uint8_t item_id;

    if (out == NULL) {
        return;
    }
    memset(out, 0, sizeof(*out));
    if (m == NULL || m->combat.substate != SUBSTATE_AIM_CURSOR) {
        return;
    }
    d = &m->dungeon;
    if (!is_valid_room(d, d->active_room)) {
        m->combat.substate = SUBSTATE_EXPLORE;
        m->combat.pending_item_id = ITEM_NONE;
        return;
    }
    rm      = &d->rooms[d->active_room - 1u];
    item_id = m->combat.pending_item_id;

    /* B cancels aim cursor back to explore without consuming item ($3CE8). */
    if ((pressed_input & INPUT_B) != 0u) {
        m->combat.pending_item_id = ITEM_NONE;
        m->combat.substate        = SUBSTATE_EXPLORE;
        d->view_dirty            |= VIEW_DIRTY_HUD;
        return;
    }

    /* Directional cursor movement ($3CA7 for 1x1, $3D64 for Faigaa 2x2). */
    if ((pressed_input & (INPUT_RIGHT | INPUT_LEFT | INPUT_UP | INPUT_DOWN)) != 0u) {
        int8_t dr = 0, dc = 0;
        int16_t nr, nc;
        if (pressed_input & INPUT_RIGHT)      dc = 1;
        else if (pressed_input & INPUT_LEFT)  dc = -1;
        else if (pressed_input & INPUT_UP)    dr = -1;
        else if (pressed_input & INPUT_DOWN)  dr = 1;

        nr = (int16_t)m->combat.cursor_row + dr;
        nc = (int16_t)m->combat.cursor_col + dc;

        if (item_id == ITEM_FAIGAA) {
            if (nr < 0) nr = 0;
            if (nr > 6) nr = 6;
            if (nc < 0) nc = 0;
            if (nc > 8) nc = 8;
            m->combat.cursor_row = (uint8_t)nr;
            m->combat.cursor_col = (uint8_t)nc;
        } else {
            if (nr >= 0 && nr < (int16_t)DUNGEON_ROOM_ROWS &&
                nc >= 0 && nc < (int16_t)DUNGEON_ROOM_COLS) {
                uint8_t tc = cn_tile_class(rm->tiles[(uint8_t)nr][(uint8_t)nc], d);
                if ((tc & 0x80u) == 0u) {
                    m->combat.cursor_row = (uint8_t)nr;
                    m->combat.cursor_col = (uint8_t)nc;
                }
            }
        }
        return;
    }

    /* A confirms the aimed item effect ($3CD5 / $5343 / $5449 / $5497 / $5563). */
    if ((pressed_input & INPUT_A) == 0u) {
        return;
    }

    {
        uint8_t r = m->combat.cursor_row;
        uint8_t c = m->combat.cursor_col;

        if (item_id == ITEM_FLIGHT) {
            /* Bank1_5343: destination must be non-solid & monster-free */
            uint8_t tc = cn_tile_class(rm->tiles[r][c], d);
            if ((tc & 0x80u) != 0u || find_monster_at_local(m, d->active_room, r, c) != 0xFFu) {
                return;
            }
            d->player_row = r;
            d->player_col = c;
            /* Reveal 3x3 around landing cell on dark floors */
            cn_reveal_around(rm, r, c);
            (void)inv_consume_type(m, ITEM_FLIGHT);
            m->combat.pending_item_id = ITEM_NONE;
            m->combat.substate        = SUBSTATE_EXPLORE;
            d->turn_count++;
            d->view_dirty |= (VIEW_DIRTY_ROOM | VIEW_DIRTY_HUD);
            d->last_world_event = WORLD_EVENT_ITEM_USED;
            /* Signal coordinator to apply landing hazards (Hole/Lava/Crumble, Bank 1 $6902) */
            out->code = ITEM_RES_FLIGHT_LANDED;
            return;
        }

        if (item_id == ITEM_FIRE) {
            /* Bank1_5449: target cell must hold a monster */
            uint8_t mslot = find_monster_at_local(m, d->active_room, r, c);
            if (mslot == 0xFFu) {
                return;
            }
            (void)inv_consume_type(m, ITEM_FIRE);
            m->combat.pending_item_id = ITEM_NONE;
            m->combat.substate        = SUBSTATE_EXPLORE;
            d->turn_count++;
            d->view_dirty |= VIEW_DIRTY_HUD;
            d->last_world_event = WORLD_EVENT_ITEM_USED;
            out->code          = ITEM_RES_FIRE_HIT;
            out->target_count  = 1u;
            out->targets[0]    = mslot;
            out->target_dmg[0] = FIRE_SPELL_DAMAGE[level_idx(m)];
            return;
        }

        if (item_id == ITEM_FAIGAA) {
            /* $5497-$5546: 2x2 block at (r,c)..(r+1,c+1); 14 dmg per cell occupied */
            uint8_t raw_slots[4];
            uint8_t k, j;
            bool any = false;
            raw_slots[0] = find_monster_at_local(m, d->active_room, r, c);
            raw_slots[1] = find_monster_at_local(m, d->active_room, r, (uint8_t)(c + 1u));
            raw_slots[2] = find_monster_at_local(m, d->active_room, (uint8_t)(r + 1u), c);
            raw_slots[3] = find_monster_at_local(m, d->active_room, (uint8_t)(r + 1u), (uint8_t)(c + 1u));

            for (k = 0u; k < 4u; k++) {
                if (raw_slots[k] != 0xFFu) {
                    any = true;
                    break;
                }
            }
            if (!any) {
                return;
            }

            /* Deduplicate and accumulate 14 damage per occupied cell (Call_001_5524) */
            for (k = 0u; k < 4u; k++) {
                uint8_t s = raw_slots[k];
                uint8_t cnt = 1u;
                if (s == 0xFFu) continue;
                for (j = (uint8_t)(k + 1u); j < 4u; j++) {
                    if (raw_slots[j] == s) {
                        raw_slots[j] = 0xFFu;
                        cnt++;
                    }
                }
                out->targets[out->target_count]    = s;
                out->target_dmg[out->target_count] = cn_clamp_99((uint16_t)cnt * 14u);
                out->target_count++;
            }

            (void)inv_consume_type(m, ITEM_FAIGAA);
            m->combat.pending_item_id = ITEM_NONE;
            m->combat.substate        = SUBSTATE_EXPLORE;
            d->turn_count++;
            d->view_dirty |= VIEW_DIRTY_HUD;
            d->last_world_event = WORLD_EVENT_ITEM_USED;
            out->code = ITEM_RES_FAIGAA_HIT;
            return;
        }

        if (item_id == ITEM_BOULDER) {
            /* Bank1_5563 + Call_001_6a21: must be unoccupied & non-solid */
            uint8_t raw, tc, t6208;
            if ((r == d->player_row && c == d->player_col) ||
                find_monster_at_local(m, d->active_room, r, c) != 0xFFu) {
                return;
            }
            clear_exposed_overlay_at(d, rm, r, c);
            raw = rm->tiles[r][c];
            tc  = cn_tile_class(raw, d);
            if ((tc & 0x80u) != 0u) {
                return;
            }

            /* Bank 2 $6208 lookup: bit 7 set -> place boulder ($1C);
             * bit 7 clear (hole/lava/crack) -> fill with floor ($09) & update row+1.
             */
            if (rom != NULL && rom->read_u8 != NULL && raw < 42u) {
                t6208 = cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(0x6208u + raw));
            } else {
                bool is_hazard = (raw == TILE_HOLE || raw == TILE_LAVA_A ||
                                  raw == TILE_LAVA_B || raw == TILE_LAVA_PIER ||
                                  raw == TILE_CRACK || raw == TILE_CRACK_RAW ||
                                  raw == TILE_PILLAR_BODY);
                t6208 = is_hazard ? 0x0Eu : 0x80u;
            }

            if ((t6208 & 0x80u) != 0u) {
                rm->tiles[r][c] = TILE_BOULDER;
            } else {
                rm->tiles[r][c] = TILE_FLOOR;
                if ((uint8_t)(r + 1u) < DUNGEON_ROOM_ROWS) {
                    uint8_t below = rm->tiles[(uint8_t)(r + 1u)][c];
                    if ((below & DUNGEON_OVERLAY_FLAG) == 0u && below < 42u) {
                        uint8_t b_val = 0u;
                        if (rom != NULL && rom->read_u8 != NULL) {
                            b_val = (uint8_t)(cn_rom_u8(rom, CN_ROM_BANK_2, (uint16_t)(0x6208u + below)) & 0x7Fu);
                        } else if (below == TILE_HOLE || below == TILE_PILLAR_BODY) {
                            b_val = TILE_HOLE;
                        } else if (below == TILE_LAVA_A || below == TILE_LAVA_B || below == TILE_LAVA_PIER) {
                            b_val = TILE_LAVA_PIER;
                        } else if (below == TILE_CRACK || below == TILE_CRACK_RAW) {
                            b_val = TILE_CRACK;
                        }
                        if (b_val != 0u) {
                            rm->tiles[(uint8_t)(r + 1u)][c] = b_val;
                        }
                    }
                }
            }

            (void)inv_consume_type(m, ITEM_BOULDER);
            m->combat.pending_item_id = ITEM_NONE;
            m->combat.substate        = SUBSTATE_EXPLORE;
            d->turn_count++;
            d->view_dirty |= (VIEW_DIRTY_ROOM | VIEW_DIRTY_HUD);
            d->last_world_event = WORLD_EVENT_ITEM_USED;
            out->code = ITEM_RES_DONE;
            return;
        }
    }
}

void item_step_adj_item(
    GameModel *m,
    uint8_t pressed_input,
    ItemEffectResult *out
) {
    DungeonState *d;
    DungeonRoom *rm;
    uint8_t item_id;

    if (out == NULL) {
        return;
    }
    memset(out, 0, sizeof(*out));
    if (m == NULL || m->combat.substate != SUBSTATE_ADJ_ITEM) {
        return;
    }
    d = &m->dungeon;
    if (!is_valid_room(d, d->active_room)) {
        m->combat.substate = SUBSTATE_EXPLORE;
        m->combat.pending_item_id = ITEM_NONE;
        return;
    }
    rm      = &d->rooms[d->active_room - 1u];
    item_id = m->combat.pending_item_id;

    if ((pressed_input & INPUT_B) != 0u) {
        m->combat.pending_item_id = ITEM_NONE;
        m->combat.substate        = SUBSTATE_EXPLORE;
        d->view_dirty            |= VIEW_DIRTY_HUD;
        items_refresh_crack_warning(d);
        return;
    }

    /* Direction switches between valid adjacent TILE_FLOOR cells for Stairs ($04). */
    if (item_id == ITEM_STAIRS &&
        (pressed_input & (INPUT_RIGHT | INPUT_LEFT | INPUT_UP | INPUT_DOWN)) != 0u) {
        uint8_t f = FACING_RIGHT;
        int16_t nr, nc;
        if (pressed_input & INPUT_RIGHT)      f = FACING_RIGHT;
        else if (pressed_input & INPUT_LEFT)  f = FACING_LEFT;
        else if (pressed_input & INPUT_UP)    f = FACING_UP;
        else if (pressed_input & INPUT_DOWN)  f = FACING_DOWN;

        nr = (int16_t)d->player_row + (int16_t)FACE_DR[f];
        nc = (int16_t)d->player_col + (int16_t)FACE_DC[f];
        if (nr >= 0 && nr < (int16_t)DUNGEON_ROOM_ROWS &&
            nc >= 0 && nc < (int16_t)DUNGEON_ROOM_COLS &&
            rm->tiles[(uint8_t)nr][(uint8_t)nc] == TILE_FLOOR) {
            d->player_facing     = f;
            items_refresh_crack_warning(d);
            m->combat.cursor_row = (uint8_t)nr;
            m->combat.cursor_col = (uint8_t)nc;
        }
        return;
    }

    if ((pressed_input & INPUT_A) == 0u) {
        return;
    }

    if (item_id == ITEM_STAIRS) {
        /* $53CE: only carve stairs if current_floor < max_floor */
        if (m->current_floor >= d->max_floor) {
            return;
        }
        clear_exposed_overlay_at(d, rm, m->combat.cursor_row, m->combat.cursor_col);
        rm->tiles[m->combat.cursor_row][m->combat.cursor_col] = TILE_STAIRS_DOWN;
        (void)inv_consume_type(m, ITEM_STAIRS);
        m->combat.pending_item_id = ITEM_NONE;
        m->combat.substate        = SUBSTATE_EXPLORE;
        d->turn_count++;
        d->view_dirty |= (VIEW_DIRTY_ROOM | VIEW_DIRTY_HUD);
        d->last_world_event = WORLD_EVENT_ITEM_USED;
        items_refresh_crack_warning(d);
        out->code = ITEM_RES_DONE;
        return;
    }

    if (item_id == ITEM_KEY) {
        /* Bank1_5758_ConfirmFairyCageKey + $C540=4 ($41D9-$4381):
         *  1. Restore $C266 ($09 floor or $10 hidden stairs) at Fairy Cage cell
         *  2. Reveal octagonal radius-3 dark fog around cage ($4211, |dr|<=3, |dc|<=3, |dr|+|dc|<=4)
         *  3. Cure active poison (Call_000_33be at $4223)
         *  4. Clear all active-room monsters via Bank 9 hook (Call_001_5782 at $4289)
         *  5. Consume Key ($14) & increment Fairy quest progress ($C16F)
         */
        uint8_t cr = m->combat.cursor_row;
        uint8_t cc = m->combat.cursor_col;
        uint8_t under = m->combat.fairy_cage_under_tile;
        uint8_t r, c;
        if (under == TILE_VOID) {
            under = TILE_FLOOR;
        }
        rm->tiles[cr][cc] = under;

        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            uint8_t dr = (r >= cr) ? (uint8_t)(r - cr) : (uint8_t)(cr - r);
            if (dr > 3u) continue;
            for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                uint8_t dc = (c >= cc) ? (uint8_t)(c - cc) : (uint8_t)(cc - c);
                if (dc <= 3u && (uint8_t)(dr + dc) <= 4u) {
                    rm->dark_rows[r] &= (uint16_t)(~(uint16_t)(1u << c));
                }
            }
        }

        m->combat.poison_turns = 0u;
        /* Exact Bank 1 $42DB-$4323 Fairy rescue orbit: facings 0/1/2 orbit 121f (360 deg,
         * preserving facing), while FACING_DOWN (3) orbits 151f ($4308=$97, 450 deg)
         * so the hero ends facing FACING_RIGHT (0)!
         */
        if (d->player_facing == FACING_DOWN) {
            d->player_facing = FACING_RIGHT;
        }
        items_refresh_crack_warning(d);
        if (m->quest.quest_type == QUEST_FAIRY && d->quest_progress < 99u) {
            d->quest_progress++;
        }
        (void)inv_consume_type(m, ITEM_KEY);
        m->combat.pending_item_id = ITEM_NONE;
        m->combat.substate        = SUBSTATE_EXPLORE;
        d->turn_count++;
        d->view_dirty |= (VIEW_DIRTY_ROOM | VIEW_DIRTY_HUD);
        d->last_world_event = WORLD_EVENT_FAIRY_RESCUED;
        out->code = ITEM_RES_FAIRY_RESCUE;
        return;
    }
}

/* -------------------------------------------------------------------------
 * Per-Turn Status & Buff Countdown (Bank 0 $0B46 / $33B6 / $0DB5)
 * ------------------------------------------------------------------------- */

void status_tick_turn(GameModel *m) {
    if (m == NULL || m->scene != SCENE_DUNGEON || m->dungeon.run_outcome != RUN_ACTIVE) {
        return;
    }

    /* 1. Poison tick (exact Bank 0 $33B6-$33C5 + $0B46 Call_000_3734):
     *    Decrement poison_turns FIRST; only if still > 0 after decrement, deal 1 HP
     *    damage (so initial poison_turns=5 deals 4 HP total across turns 1..4 and cures
     *    cleanly with 0 damage on turn 5).
     */
    if (m->combat.poison_turns > 0u) {
        m->combat.poison_turns--;
        if (m->combat.poison_turns > 0u) {
            if (m->stats.hp > 1u) {
                m->stats.hp--;
            } else {
                m->stats.hp = 0u;
                m->dungeon.run_outcome      = RUN_GAME_OVER;
                m->dungeon.last_world_event = WORLD_EVENT_PLAYER_DIED;
            }
        }
        m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
        if (m->dungeon.run_outcome != RUN_ACTIVE) {
            return;
        }
    }

    /* 2. Temporary buff countdown (Call_000_0db5_TickCountdownTimer) */
    if (m->combat.buff_turns > 0u) {
        m->combat.buff_turns--;
        m->dungeon.view_dirty |= VIEW_DIRTY_HUD;
        if (m->combat.buff_turns == 0u) {
            m->combat.active_buff    = BUFF_NONE;
            m->combat.temp_atk_bonus = 0u;
            m->combat.temp_def_bonus = 0u;
        }
    }
}

/* -------------------------------------------------------------------------
 * Portable 512-Byte Konami SRAM Format ($A000-$A1FF, Bank 0 $0EDB-$1033)
 * ------------------------------------------------------------------------- */

bool sram_is_valid(const uint8_t buf[SRAM_SAVE_SIZE]) {
    if (buf == NULL) return false;
    return ((buf[0x000] & 0x0Fu) == 0x01u);
}

void sram_init_blank(uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t i;
    if (buf == NULL) return;
    memset(buf, 0, SRAM_SAVE_SIZE);
    /* Exact Call_000_0ef5_SetA000AndA002ToA008ToOne */
    buf[0x000] = 0x01u;
    buf[0x001] = AVATAR_PENTARO;
    for (i = 0x002u; i <= 0x008u; i++) {
        buf[i] = 0x01u;
    }
    /* Unpacked blank name ($3A x 8 -> lo=$0A, hi=$03) at $010..$01F */
    for (i = 0u; i < MODEL_NAME_LEN; i++) {
        buf[0x010u + i * 2u]      = (uint8_t)(MODEL_NAME_CHAR_SPACE & 0x0Fu);
        buf[0x010u + i * 2u + 1u] = (uint8_t)((MODEL_NAME_CHAR_SPACE >> 4) & 0x0Fu);
    }
}

void sram_write_profile(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t i;
    if (m == NULL || buf == NULL) return;
    if (!sram_is_valid(buf)) {
        sram_init_blank(buf);
    }
    /* Exact Call_000_0f20_CopyToSram: writes ONLY $A001 (avatar) and $A010..$A01F (name nibbles). */
    buf[0x001] = (uint8_t)(m->profile.avatar & 0x01u);
    for (i = 0u; i < MODEL_NAME_LEN; i++) {
        uint8_t ch = m->profile.name[i];
        buf[0x010u + i * 2u]      = (uint8_t)(ch & 0x0Fu);
        buf[0x010u + i * 2u + 1u] = (uint8_t)((ch >> 4) & 0x0Fu);
    }
}

void sram_write_last_quest(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t q, l;
    if (m == NULL || buf == NULL) return;
    if (!sram_is_valid(buf)) {
        sram_init_blank(buf);
    }
    /* Exact Call_000_0fa5_CopyC101C102ToA007A008 */
    q = m->quest.quest_type;
    if (q >= QUEST_MONSTER && q <= QUEST_FAIRY) {
        uint8_t qidx = (uint8_t)(q - 1u);
        l = m->quest.selected_level[qidx];
        if (l < 1u) l = 1u;
        if (l > MODEL_MAX_LEVEL) l = MODEL_MAX_LEVEL;
        buf[0x007] = q;
        buf[0x008] = l;
    }
}

void sram_write_quest_unlock(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t i;
    if (m == NULL || buf == NULL) return;
    if (!sram_is_valid(buf)) {
        sram_init_blank(buf);
    }
    /* Exact Jump_000_0fb7_StoreClampedValue: writes unlocked $A002..$A005 (0x01..0x0B)
     * and $A008 (selected_level, clamped 1..10) without touching $A001/$A010 profile!
     */
    for (i = 0u; i < MODEL_QUEST_COUNT; i++) {
        uint8_t ul = m->quest.unlocked_level[i];
        if (ul < 1u) ul = 1u;
        if (ul > MODEL_MASTER_CLEARED) ul = MODEL_MASTER_CLEARED;
        buf[0x002u + i] = ul;
    }
    sram_write_last_quest(m, buf);
}

void sram_serialize(const GameModel *m, uint8_t buf[SRAM_SAVE_SIZE]) {
    if (m == NULL || buf == NULL) return;

    if (!sram_is_valid(buf)) {
        sram_init_blank(buf);
    }

    sram_write_profile(m, buf);
    sram_write_quest_unlock(m, buf);
    buf[0x000] = 0x01u;
}

bool sram_load_quest_progress(GameModel *m, const uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t i, last_q, last_l;
    if (m == NULL || buf == NULL || !sram_is_valid(buf)) {
        return false;
    }

    /* Exact Call_000_0f68_LoadClampedNibblesAndSetIndexed + Bank1_5F58:
     *   - unlocked_level[0..3] preserves 1..0x0B (Master Clear!)
     *   - selected_level[0..3] defaults to min(unlocked_level[i], 10)
     *   - $A007 sets active quest cursor (map_row/map_col) & quest_type
     *   - $A008 sets selected_level[$A007 - 1]
     */
    for (i = 0u; i < MODEL_QUEST_COUNT; i++) {
        uint8_t ul = (uint8_t)(buf[0x002u + i] & 0x0Fu);
        if (ul < 1u) ul = 1u;
        if (ul > MODEL_MASTER_CLEARED) ul = MODEL_MASTER_CLEARED;
        m->quest.unlocked_level[i] = ul;
        m->quest.selected_level[i] = (ul >= MODEL_MASTER_CLEARED) ? MODEL_MAX_LEVEL : ul;
    }

    last_q = (uint8_t)(buf[0x007] & 0x0Fu);
    last_l = (uint8_t)(buf[0x008] & 0x0Fu);
    if (last_q >= QUEST_MONSTER && last_q <= QUEST_FAIRY) {
        uint8_t qidx = (uint8_t)(last_q - 1u);
        uint8_t max_sel = (m->quest.unlocked_level[qidx] >= MODEL_MASTER_CLEARED)
            ? MODEL_MAX_LEVEL
            : m->quest.unlocked_level[qidx];
        if (last_l < 1u) last_l = 1u;
        if (last_l > max_sel) last_l = max_sel;
        m->quest.quest_type           = last_q;
        m->quest.quest_level          = last_l;
        m->quest.selected_level[qidx] = last_l;
        if (last_q == QUEST_GOLD) {
            m->ui.map_row = 0u; m->ui.map_col = 0u;
        } else if (last_q == QUEST_ORB) {
            m->ui.map_row = 0u; m->ui.map_col = 1u;
        } else if (last_q == QUEST_FAIRY) {
            m->ui.map_row = 1u; m->ui.map_col = 1u;
        } else {
            m->ui.map_row = 1u; m->ui.map_col = 0u;
        }
    }
    return true;
}

bool sram_deserialize(GameModel *m, const uint8_t buf[SRAM_SAVE_SIZE]) {
    uint8_t i;
    if (m == NULL || buf == NULL || !sram_is_valid(buf)) {
        return false;
    }

    /* Exact Call_000_0f43_PackNibblesIntoBytes */
    m->profile.avatar = (uint8_t)(buf[0x001] & 0x01u);
    m->profile.name_len = 0u;
    for (i = 0u; i < MODEL_NAME_LEN; i++) {
        uint8_t lo = (uint8_t)(buf[0x010u + i * 2u] & 0x0Fu);
        uint8_t hi = (uint8_t)(buf[0x010u + i * 2u + 1u] & 0x0Fu);
        uint8_t ch = (uint8_t)((hi << 4) | lo);
        m->profile.name[i] = ch;
        if (ch != MODEL_NAME_CHAR_SPACE) {
            m->profile.name_len = (uint8_t)(i + 1u);
        }
    }

    (void)sram_load_quest_progress(m, buf);
    m->combat.sram_valid = 1u;
    return true;
}

static uint16_t sram_counter_offset(uint16_t base, uint8_t quest_type, uint8_t quest_level) {
    /* Exact Call_000_0ff3_ReadPackedNibblePair: base + quest*2 + (level-1)*16 */
    if (quest_type < QUEST_MONSTER || quest_type > QUEST_FAIRY ||
        quest_level < 1u || quest_level > MODEL_MAX_LEVEL) {
        return 0xFFFFu;
    }
    return (uint16_t)(base + (uint16_t)quest_type * 2u + (uint16_t)(quest_level - 1u) * 16u);
}

static uint8_t sram_read_bcd_pair(const uint8_t buf[SRAM_SAVE_SIZE], uint16_t off) {
    uint8_t lo, hi;
    if (buf == NULL || off == 0xFFFFu || (uint16_t)(off + 1u) >= SRAM_SAVE_SIZE) {
        return 0u;
    }
    lo = (uint8_t)(buf[off] & 0x0Fu);
    hi = (uint8_t)(buf[off + 1u] & 0x0Fu);
    return cn_bcd_to_bin((uint8_t)((hi << 4) | lo));
}

static void sram_inc_bcd_pair(uint8_t buf[SRAM_SAVE_SIZE], uint16_t off) {
    uint8_t val, bcd;
    if (buf == NULL || off == 0xFFFFu || (uint16_t)(off + 1u) >= SRAM_SAVE_SIZE) {
        return;
    }
    val = sram_read_bcd_pair(buf, off);
    if (val < 99u) {
        val++;
    }
    bcd = cn_bin_to_bcd(val);
    buf[off]      = (uint8_t)(bcd & 0x0Fu);
    buf[off + 1u] = (uint8_t)((bcd >> 4) & 0x0Fu);
}

uint8_t sram_read_attempts(const uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level) {
    return sram_read_bcd_pair(buf, sram_counter_offset(0x01Eu, quest_type, quest_level));
}

void sram_inc_attempts(uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level) {
    sram_inc_bcd_pair(buf, sram_counter_offset(0x01Eu, quest_type, quest_level));
}

uint8_t sram_read_clears(const uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level) {
    return sram_read_bcd_pair(buf, sram_counter_offset(0x026u, quest_type, quest_level));
}

void sram_inc_clears(uint8_t buf[SRAM_SAVE_SIZE], uint8_t quest_type, uint8_t quest_level) {
    sram_inc_bcd_pair(buf, sram_counter_offset(0x026u, quest_type, quest_level));
}
