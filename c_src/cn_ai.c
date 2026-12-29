/*
 * Cave Noire — Portable C99 Autoplay AI Engine (c_src/cn_ai.c)
 *
 * Pure C99 (-std=c99 -Wall -Wextra -Werror) AI player with:
 *   - ZERO direct `GameModel` access (ONLY `cn_view_*()` read-only snapshots)
 *   - ZERO GBDK/hardware/OS/stdio/heap dependencies
 *   - ZERO mutable static or global variables
 *   - Compact stack usage & fast 2-level BFS (9-room graph + 8x10 room grid)
 *     so it executes comfortably on a 4.19 MHz SM83 Game Boy CPU in ROM Bank 1!
 */

#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include "cn_ai.h"

/* -------------------------------------------------------------------------
 * Constants & Read-Only Lookup Tables (const ROM data only)
 * ------------------------------------------------------------------------- */

#define AI_MODE_NONE 0u
#define AI_MODE_USE  1u
#define AI_MODE_DROP 2u

#define AI_EDGE_N    0u
#define AI_EDGE_E    1u
#define AI_EDGE_S    2u
#define AI_EDGE_W    3u
#define AI_EDGE_WARP 4u
#define AI_EDGE_NONE 0xFFu

#define AI_MAX_ROOM_MONS 12u

/* Exact Bank 0 $2D8B terrain class table (42 bytes). */
static const uint8_t AI_TILE_CLASS[42] = {
    0x80u, 0x80u, 0x80u, 0x80u, 0x80u, 0x80u, 0x80u, 0x80u,
    0x80u, 0x00u, 0x80u, 0x80u, 0x80u, 0x80u, 0x05u, 0x04u,
    0x07u, 0x08u, 0x80u, 0x01u, 0x80u, 0x00u, 0x00u, 0x00u,
    0x80u, 0x02u, 0x02u, 0x02u, 0x80u, 0x0Du, 0x05u, 0x03u,
    0x0Bu, 0x00u, 0x0Cu, 0x0Du, 0x00u, 0x00u, 0x00u, 0x00u,
    0x00u, 0x00u
};

/* Cardinal order: 0=N (UP), 1=E (RIGHT), 2=S (DOWN), 3=W (LEFT). */
static const int8_t  AI_DR[4]     = { -1,  0,  1,  0 };
static const int8_t  AI_DC[4]     = {  0,  1,  0, -1 };
static const uint8_t AI_DIR_IN[4] = { INPUT_UP, INPUT_RIGHT, INPUT_DOWN, INPUT_LEFT };
static const uint8_t AI_EQUIP_BONUS[4] = { 1u, 2u, 3u, 5u };
static const uint8_t AI_FIRE_DMG[10] = { 12u, 12u, 12u, 12u, 12u, 13u, 13u, 13u, 13u, 15u };

/* -------------------------------------------------------------------------
 * Bank-Safe View Dispatch Helpers (strictly public `cn_view_*()` only!)
 * ------------------------------------------------------------------------- */

static CnStatus v_session(const CnGame *g, const CnAiViewOps *v, CnSessionView *out) {
    return (v != NULL && v->view_session != NULL) ? v->view_session(g, out) : cn_view_session(g, out);
}

static CnStatus v_player(const CnGame *g, const CnAiViewOps *v, CnPlayerView *out) {
    return (v != NULL && v->view_player != NULL) ? v->view_player(g, out) : cn_view_player(g, out);
}

static CnStatus v_quest(const CnGame *g, const CnAiViewOps *v, CnQuestView *out) {
    return (v != NULL && v->view_quest != NULL) ? v->view_quest(g, out) : cn_view_quest(g, out);
}

static CnStatus v_inventory(const CnGame *g, const CnAiViewOps *v, CnInventoryView *out) {
    return (v != NULL && v->view_inventory != NULL) ? v->view_inventory(g, out) : cn_view_inventory(g, out);
}

static CnStatus v_ui(const CnGame *g, const CnAiViewOps *v, CnUiView *out) {
    return (v != NULL && v->view_ui != NULL) ? v->view_ui(g, out) : cn_view_ui(g, out);
}

static CnStatus v_dungeon(const CnGame *g, const CnAiViewOps *v, CnDungeonView *out) {
    return (v != NULL && v->view_dungeon != NULL) ? v->view_dungeon(g, out) : cn_view_dungeon(g, out);
}

static CnStatus v_room(const CnGame *g, const CnAiViewOps *v, uint8_t rid, CnRoomView *out) {
    return (v != NULL && v->view_room != NULL) ? v->view_room(g, rid, out) : cn_view_room(g, rid, out);
}

static uint8_t v_monsters(
    const CnGame *g, const CnAiViewOps *v, uint8_t rf, CnMonsterView *buf, uint8_t cap
) {
    return (v != NULL && v->view_monsters != NULL)
        ? v->view_monsters(g, rf, buf, cap)
        : cn_view_monsters(g, rf, buf, cap);
}

/* -------------------------------------------------------------------------
 * Terrain, Monster & Item Value Helpers
 * ------------------------------------------------------------------------- */

static bool ai_is_solid(uint8_t raw, uint8_t ov) {
    if ((raw & DUNGEON_OVERLAY_FLAG) != 0u) {
        return ((ov & DUNGEON_CHEST_CLOSED_BIT) != 0u);
    }
    if (raw == TILE_FAIRY_CAGE) {
        return true;
    }
    return (raw < 42u) ? ((AI_TILE_CLASS[raw] & 0x80u) != 0u) : false;
}

static bool ai_is_lava(uint8_t raw) {
    return ((raw & DUNGEON_OVERLAY_FLAG) == 0u) &&
           (raw == TILE_LAVA_A || raw == TILE_LAVA_B || raw == TILE_LAVA_PIER);
}

static bool ai_is_hole(uint8_t raw) {
    return ((raw & DUNGEON_OVERLAY_FLAG) == 0u) &&
           (raw == TILE_HOLE || raw == TILE_PILLAR_BODY);
}

static bool ai_cell_walkable(const CnRoomView *rv, uint8_t r, uint8_t c, bool allow_holes) {
    uint8_t raw = rv->tiles[r][c];
    uint8_t ov  = rv->overlay_items[r][c];
    if (ai_is_solid(raw, ov) || ai_is_lava(raw)) {
        return false;
    }
    if (!allow_holes && ai_is_hole(raw)) {
        return false;
    }
    return true;
}

static bool ai_mon_occupies(const CnMonsterView *m, uint8_t r, uint8_t c) {
    return (r >= m->row && r < (uint8_t)(m->row + m->height) &&
            c >= m->col && c < (uint8_t)(m->col + m->width));
}

static bool ai_mon_adjacent(const CnMonsterView *m, uint8_t pr, uint8_t pc) {
    uint8_t dr, dc;
    for (dr = 0u; dr < m->height; dr++) {
        for (dc = 0u; dc < m->width; dc++) {
            uint8_t mr = (uint8_t)(m->row + dr);
            uint8_t mc = (uint8_t)(m->col + dc);
            uint8_t d1 = (mr >= pr) ? (uint8_t)(mr - pr) : (uint8_t)(pr - mr);
            uint8_t d2 = (mc >= pc) ? (uint8_t)(mc - pc) : (uint8_t)(pc - mc);
            if ((uint8_t)(d1 + d2) == 1u) {
                return true;
            }
        }
    }
    return false;
}

static uint8_t ai_inv_find(const CnInventoryView *iv, uint8_t item_id) {
    uint8_t i;
    for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
        if (iv->slots[i] == item_id) {
            return i;
        }
    }
    return 0xFFu;
}

static uint8_t ai_sword_bonus(uint8_t id) {
    return (id >= ITEM_SWORD_1 && id <= ITEM_SWORD_4) ? AI_EQUIP_BONUS[id - ITEM_SWORD_1] : 0u;
}

static uint8_t ai_shield_bonus(uint8_t id) {
    return (id >= ITEM_SHIELD_1 && id <= ITEM_SHIELD_4) ? AI_EQUIP_BONUS[id - ITEM_SHIELD_1] : 0u;
}

static uint8_t ai_est_player_dmg(const CnPlayerView *pv, const CnMonsterView *m) {
    uint16_t a2;
    uint8_t base, dmg;
    if (m->defense >= 99u) {
        return 0u;
    }
    a2 = (uint16_t)pv->eff_attack * 2u;
    base = (a2 <= (uint16_t)m->defense) ? 1u : (uint8_t)(a2 - (uint16_t)m->defense);
    /* Approximate 20/31 ~ 5/8 */
    dmg = (uint8_t)(((uint16_t)base * 5u) >> 3);
    return (dmg == 0u) ? 1u : dmg;
}

static uint8_t ai_est_mon_dmg(const CnPlayerView *pv, const CnMonsterView *m) {
    uint16_t a2;
    uint8_t base, dmg;
    if ((m->flags & 0x20u) != 0u || m->is_sleeping_mimic != 0u) {
        return 0u;
    }
    a2 = (uint16_t)m->attack * 2u;
    base = (a2 <= (uint16_t)pv->eff_defense) ? 1u : (uint8_t)(a2 - (uint16_t)pv->eff_defense);
    /* Conservative ~26/31 ~ 7/8 */
    dmg = (uint8_t)(((uint16_t)base * 7u) >> 3);
    return (dmg == 0u) ? 1u : dmg;
}

static uint8_t ai_item_keep_prio(
    uint8_t id,
    const CnPlayerView *pv,
    const CnQuestView *qv,
    const CnInventoryView *iv,
    uint8_t cur_floor
) {
    if (id == ITEM_NONE) return 0u;
    if (id == ITEM_ORB) return (qv->quest_type == QUEST_ORB) ? 250u : 10u;
    if (id == ITEM_KEY) return (qv->quest_type == QUEST_FAIRY) ? 240u : 8u;
    if (id >= ITEM_SWORD_1 && id <= ITEM_SWORD_4) {
        uint8_t b = ai_sword_bonus(id);
        if (b >= pv->sword_bonus) {
            uint8_t i, dup = 0u;
            for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
                if (ai_sword_bonus(iv->slots[i]) == pv->sword_bonus) dup++;
            }
            return (b > pv->sword_bonus || dup <= 1u) ? 210u : 15u;
        }
        return 12u;
    }
    if (id >= ITEM_SHIELD_1 && id <= ITEM_SHIELD_4) {
        uint8_t b = ai_shield_bonus(id);
        if (b >= pv->shield_bonus) {
            uint8_t i, dup = 0u;
            for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
                if (ai_shield_bonus(iv->slots[i]) == pv->shield_bonus) dup++;
            }
            return (b > pv->shield_bonus || dup <= 1u) ? 205u : 15u;
        }
        return 12u;
    }
    if (id == ITEM_HEAL || id == ITEM_HEAL_B) return 185u;
    if (id == ITEM_FAIGAA) return (qv->quest_type == QUEST_MONSTER) ? 140u : 100u;
    if (id == ITEM_FIRE)   return (qv->quest_type == QUEST_MONSTER) ? 135u : 95u;
    if (id == ITEM_ATTACK) return (qv->quest_type == QUEST_MONSTER) ? 120u : 75u;
    if (id == ITEM_DEFENSE) return 115u;
    if (id == ITEM_CLOAK)  return (qv->quest_type != QUEST_MONSTER) ? 112u : 80u;
    if (id == ITEM_ANTIDOTE) return (pv->poison_turns > 0u) ? 110u : 65u;
    if (id == ITEM_STAIRS) return (cur_floor < qv->max_floor) ? 70u : 18u;
    if (id == ITEM_LAMPLIT) return 45u;
    return 25u;
}

static bool ai_is_quest_item(uint8_t id, const CnQuestView *qv, const CnInventoryView *iv) {
    if (qv->quest_type == QUEST_GOLD && qv->quest_complete == 0u) {
        return (id == ITEM_GOLD_A || id == ITEM_GOLD_B);
    }
    if (qv->quest_type == QUEST_ORB) {
        return (id == ITEM_ORB);
    }
    if (qv->quest_type == QUEST_FAIRY && qv->quest_complete == 0u) {
        return (id == ITEM_KEY && ai_inv_find(iv, ITEM_KEY) == 0xFFu);
    }
    return false;
}

static bool ai_is_must_have(
    uint8_t id, const CnPlayerView *pv, const CnQuestView *qv, const CnInventoryView *iv
) {
    if (ai_is_quest_item(id, qv, iv)) return true;
    if (id == ITEM_HP_UP || id == ITEM_LUCK) return true;
    if (ai_sword_bonus(id) > pv->sword_bonus) return true;
    if (ai_shield_bonus(id) > pv->shield_bonus) return true;
    if ((id == ITEM_HEAL || id == ITEM_HEAL_B) &&
        ai_inv_find(iv, ITEM_HEAL) == 0xFFu && ai_inv_find(iv, ITEM_HEAL_B) == 0xFFu) {
        return true;
    }
    return false;
}

static bool ai_want_floor_item(
    uint8_t id, const CnPlayerView *pv, const CnQuestView *qv, const CnInventoryView *iv
) {
    if (id == ITEM_NONE) return false;
    if (ai_is_quest_item(id, qv, iv)) return true;
    if (id == ITEM_HP_UP || id == ITEM_LUCK) return true;
    if (ai_sword_bonus(id) > pv->sword_bonus) return true;
    if (ai_shield_bonus(id) > pv->shield_bonus) return true;
    if (iv->count < MODEL_INVENTORY_SIZE) {
        if (id == ITEM_HEAL || id == ITEM_HEAL_B || id == ITEM_FIRE ||
            id == ITEM_FAIGAA || id == ITEM_ATTACK || id == ITEM_DEFENSE ||
            id == ITEM_CLOAK || id == ITEM_ANTIDOTE) {
            return true;
        }
    }
    return false;
}

static uint8_t ai_find_drop_slot(
    const CnPlayerView *pv,
    const CnQuestView *qv,
    const CnInventoryView *iv,
    uint8_t cur_floor,
    uint8_t incoming_id
) {
    uint8_t i, best_slot = 0xFFu, best_p = 255u;
    uint8_t in_p = (incoming_id != ITEM_NONE)
        ? ai_item_keep_prio(incoming_id, pv, qv, iv, cur_floor)
        : 180u;
    for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
        uint8_t id = iv->slots[i];
        uint8_t p;
        if (id == ITEM_NONE) continue;
        if (qv->quest_type == QUEST_ORB && id == ITEM_ORB) continue;
        if (qv->quest_type == QUEST_FAIRY && id == ITEM_KEY) continue;
        p = ai_item_keep_prio(id, pv, qv, iv, cur_floor);
        if (p < best_p && p < in_p) {
            best_p = p;
            best_slot = i;
        }
    }
    return best_slot;
}

/* -------------------------------------------------------------------------
 * Menu Navigation Policy
 * ------------------------------------------------------------------------- */

static uint8_t ai_choose_menu_input(
    CnAiState *ai,
    const CnSessionView *sv,
    const CnQuestView *qv,
    const CnUiView *uv
) {
    uint8_t tq = ai->target_quest;
    uint8_t tl = ai->target_level;

    ai->pending_mode = AI_MODE_NONE;
    ai->pending_drop_step = 0u;

    switch (sv->scene) {
        case SCENE_TITLE:
            return INPUT_START;

        case SCENE_GUILD:
            return (uv->guild_cursor != GUILD_OPTION_QUEST) ? INPUT_UP : INPUT_A;

        case SCENE_QUEST_SELECT: {
            uint8_t want_r = (tq == QUEST_GOLD || tq == QUEST_ORB) ? 0u : 1u;
            uint8_t want_c = (tq == QUEST_ORB  || tq == QUEST_FAIRY) ? 1u : 0u;
            if (uv->map_row != want_r) {
                return (want_r == 0u) ? INPUT_UP : INPUT_DOWN;
            }
            if (uv->map_col != want_c) {
                return (want_c == 0u) ? INPUT_LEFT : INPUT_RIGHT;
            }
            return INPUT_A;
        }

        case SCENE_LEVEL_SELECT: {
            uint8_t q = (qv->quest_type >= QUEST_MONSTER && qv->quest_type <= QUEST_FAIRY)
                ? qv->quest_type : tq;
            uint8_t qidx = (uint8_t)(q - 1u);
            uint8_t max_u = qv->unlocked_level[qidx];
            uint8_t want_l, cur_l;
            if (max_u < 1u) max_u = 1u;
            if (max_u > MODEL_MAX_LEVEL) max_u = MODEL_MAX_LEVEL;
            want_l = (tl > max_u) ? max_u : tl;
            cur_l  = qv->selected_level[qidx];
            if (cur_l < want_l) return INPUT_UP;
            if (cur_l > want_l) return INPUT_DOWN;
            return INPUT_A;
        }

        case SCENE_QUEST_CONFIRM:
            return (uv->confirm_cursor != CONFIRM_OPTION_OK) ? INPUT_LEFT : INPUT_A;

        case SCENE_CHARACTER_SHEET:
            return INPUT_A;

        case SCENE_ITEM_LOADOUT:
            return (uv->loadout_revealed >= MODEL_STARTING_ITEMS) ? INPUT_A : INPUT_NONE;

        case SCENE_CONFIG_MENU:
        case SCENE_CONFIG_AVATAR:
        case SCENE_CONFIG_NAME:
            return INPUT_B;

        default:
            return INPUT_A;
    }
}

/* -------------------------------------------------------------------------
 * Level 1: Floor-Wide Room Graph Summary & 9-Room BFS
 * ------------------------------------------------------------------------- */

typedef struct {
    uint8_t  exits[DUNGEON_MAX_ROOMS];  /* open_exits | secret_exits */
    uint8_t  grid_r[DUNGEON_MAX_ROOMS];
    uint8_t  grid_c[DUNGEON_MAX_ROOMS];
    uint16_t mask_exit;
    uint16_t mask_stairs;
    uint16_t mask_cage;
    uint16_t mask_warp;
    uint16_t mask_qitem;
    uint16_t mask_upgrade;
    uint16_t mask_mon;
} FloorRoomSummary;

static void ai_scan_floor_rooms(
    const CnGame *g,
    const CnAiViewOps *v,
    const CnPlayerView *pv,
    const CnQuestView *qv,
    const CnInventoryView *iv,
    const CnDungeonView *dv,
    CnRoomView *scratch_rv,
    CnMonsterView *scratch_mons,
    FloorRoomSummary *out
) {
    uint8_t i, r, c, k;
    memset(out, 0, sizeof(*out));

    for (i = 0u; i < dv->room_count && i < DUNGEON_MAX_ROOMS; i++) {
        uint8_t rid = (uint8_t)(i + 1u);
        uint16_t rbit = (uint16_t)(1u << i);
        uint8_t mcnt;

        if (v_room(g, v, rid, scratch_rv) != CN_OK) {
            continue;
        }
        out->exits[i]  = (uint8_t)(scratch_rv->open_exits | scratch_rv->secret_exits);
        out->grid_r[i] = scratch_rv->grid_row;
        out->grid_c[i] = scratch_rv->grid_col;

        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                uint8_t raw = scratch_rv->tiles[r][c];
                uint8_t ov  = scratch_rv->overlay_items[r][c];
                if ((raw & DUNGEON_OVERLAY_FLAG) == 0u) {
                    if (raw == TILE_EXIT_DOOR)   out->mask_exit   |= rbit;
                    if (raw == TILE_STAIRS_DOWN) out->mask_stairs |= rbit;
                    if (raw == TILE_FAIRY_CAGE)  out->mask_cage   |= rbit;
                    if (raw == TILE_WARP)        out->mask_warp   |= rbit;
                } else if (ov != 0u) {
                    uint8_t iid = (uint8_t)(ov & 0x7Fu);
                    if (ai_is_quest_item(iid, qv, iv)) {
                        out->mask_qitem |= rbit;
                    } else if (ai_want_floor_item(iid, pv, qv, iv)) {
                        out->mask_upgrade |= rbit;
                    }
                }
            }
        }

        if (qv->quest_type == QUEST_MONSTER) {
            mcnt = v_monsters(g, v, rid, scratch_mons, AI_MAX_ROOM_MONS);
            if (mcnt > AI_MAX_ROOM_MONS) mcnt = AI_MAX_ROOM_MONS;
            for (k = 0u; k < mcnt; k++) {
                if (scratch_mons[k].defense < 99u) {
                    out->mask_mon |= rbit;
                    break;
                }
            }
        }
    }
}

static uint8_t ai_bfs_room_edge(
    const CnDungeonView *dv,
    const FloorRoomSummary *fs,
    uint8_t start_rid,
    uint16_t target_mask
) {
    uint8_t q[DUNGEON_MAX_ROOMS];
    uint8_t first_e[DUNGEON_MAX_ROOMS];
    uint8_t head = 0u, tail = 0u;
    uint16_t vis = 0u;

    if (start_rid < 1u || start_rid > dv->room_count || target_mask == 0u) {
        return AI_EDGE_NONE;
    }
    if ((target_mask & (uint16_t)(1u << (start_rid - 1u))) != 0u) {
        return AI_EDGE_NONE; /* Already in a target room */
    }

    q[tail] = start_rid;
    first_e[tail] = AI_EDGE_NONE;
    tail++;
    vis |= (uint16_t)(1u << (start_rid - 1u));

    while (head < tail) {
        uint8_t cr = q[head];
        uint8_t fe = first_e[head];
        uint8_t idx = (uint8_t)(cr - 1u);
        uint8_t d;
        head++;

        for (d = 0u; d < 4u; d++) {
            int8_t nr, nc;
            uint8_t nrid;
            uint16_t nbit;
            if ((fs->exits[idx] & (uint8_t)(1u << d)) == 0u) {
                continue;
            }
            nr = (int8_t)fs->grid_r[idx] + AI_DR[d];
            nc = (int8_t)fs->grid_c[idx] + AI_DC[d];
            if (nr < 0 || nr >= (int8_t)DUNGEON_GRID_DIM ||
                nc < 0 || nc >= (int8_t)DUNGEON_GRID_DIM) {
                continue;
            }
            nrid = dv->floor_grid[(uint8_t)nr * DUNGEON_GRID_DIM + (uint8_t)nc];
            if (nrid < 1u || nrid > dv->room_count) {
                continue;
            }
            nbit = (uint16_t)(1u << (nrid - 1u));
            if ((vis & nbit) != 0u) {
                continue;
            }
            if ((target_mask & nbit) != 0u) {
                return (fe == AI_EDGE_NONE) ? d : fe;
            }
            vis |= nbit;
            q[tail] = nrid;
            first_e[tail] = (fe == AI_EDGE_NONE) ? d : fe;
            tail++;
        }

        /* Warp edge */
        if (dv->warp_a_room >= 1u && dv->warp_a_room <= dv->room_count &&
            dv->warp_b_room >= 1u && dv->warp_b_room <= dv->room_count) {
            uint8_t wdest = 0u;
            if (cr == dv->warp_a_room) wdest = dv->warp_b_room;
            else if (cr == dv->warp_b_room) wdest = dv->warp_a_room;
            if (wdest != 0u) {
                uint16_t wbit = (uint16_t)(1u << (wdest - 1u));
                if ((vis & wbit) == 0u) {
                    if ((target_mask & wbit) != 0u) {
                        return (fe == AI_EDGE_NONE) ? AI_EDGE_WARP : fe;
                    }
                    vis |= wbit;
                    q[tail] = wdest;
                    first_e[tail] = (fe == AI_EDGE_NONE) ? AI_EDGE_WARP : fe;
                    tail++;
                }
            }
        }
    }
    return AI_EDGE_NONE;
}

/* -------------------------------------------------------------------------
 * Level 2: In-Room 8x10 BFS (Compact Stack Frame)
 * ------------------------------------------------------------------------- */

/* Goal grid bitmask: 80 cells packed into 10 bytes (1 bit per cell r*10+c). */
static void gmask_set(uint8_t mask[10], uint8_t r, uint8_t c) {
    uint8_t idx = (uint8_t)(r * DUNGEON_ROOM_COLS + c);
    mask[idx >> 3] |= (uint8_t)(1u << (idx & 7u));
}

static bool gmask_get(const uint8_t mask[10], uint8_t r, uint8_t c) {
    uint8_t idx = (uint8_t)(r * DUNGEON_ROOM_COLS + c);
    return ((mask[idx >> 3] & (uint8_t)(1u << (idx & 7u))) != 0u);
}

static bool gmask_any(const uint8_t mask[10]) {
    uint8_t i;
    for (i = 0u; i < 10u; i++) {
        if (mask[i] != 0u) return true;
    }
    return false;
}

static uint8_t ai_bfs_in_room(
    const CnRoomView *rv,
    uint8_t pr,
    uint8_t pc,
    const uint8_t goals[10],
    const uint8_t mon_blocked[10],
    bool avoid_monsters,
    bool allow_holes
) {
    uint8_t vis[10];
    uint8_t q[80];
    uint8_t fdir[80];
    uint8_t head = 0u, tail = 0u;
    uint8_t start_idx;

    if (!gmask_any(goals)) {
        return INPUT_NONE;
    }
    if (gmask_get(goals, pr, pc)) {
        return INPUT_NONE;
    }

    memset(vis, 0, sizeof(vis));
    start_idx = (uint8_t)(pr * DUNGEON_ROOM_COLS + pc);
    vis[start_idx >> 3] |= (uint8_t)(1u << (start_idx & 7u));
    q[tail] = start_idx;
    fdir[tail] = INPUT_NONE;
    tail++;

    while (head < tail) {
        uint8_t cur = q[head];
        uint8_t fa  = fdir[head];
        uint8_t r   = (uint8_t)(cur / DUNGEON_ROOM_COLS);
        uint8_t c   = (uint8_t)(cur % DUNGEON_ROOM_COLS);
        uint8_t d;
        head++;

        for (d = 0u; d < 4u; d++) {
            int8_t nr = (int8_t)r + AI_DR[d];
            int8_t nc = (int8_t)c + AI_DC[d];
            uint8_t nidx, nact;
            bool is_goal;

            if (nr < 0 || nr >= (int8_t)DUNGEON_ROOM_ROWS ||
                nc < 0 || nc >= (int8_t)DUNGEON_ROOM_COLS) {
                continue;
            }
            nidx = (uint8_t)((uint8_t)nr * DUNGEON_ROOM_COLS + (uint8_t)nc);
            if ((vis[nidx >> 3] & (uint8_t)(1u << (nidx & 7u))) != 0u) {
                continue;
            }
            is_goal = gmask_get(goals, (uint8_t)nr, (uint8_t)nc);
            nact = (fa == INPUT_NONE) ? AI_DIR_IN[d] : fa;

            if (is_goal) {
                if (!ai_is_lava(rv->tiles[(uint8_t)nr][(uint8_t)nc])) {
                    return nact;
                }
                continue;
            }

            if (!ai_cell_walkable(rv, (uint8_t)nr, (uint8_t)nc, allow_holes)) {
                continue;
            }
            if (avoid_monsters && gmask_get(mon_blocked, (uint8_t)nr, (uint8_t)nc)) {
                continue;
            }

            vis[nidx >> 3] |= (uint8_t)(1u << (nidx & 7u));
            q[tail] = nidx;
            fdir[tail] = nact;
            tail++;
        }
    }
    return INPUT_NONE;
}

/* Route out of `active_room` along `edge` (0=N, 1=E, 2=S, 3=W, 4=WARP).
 * Handles open corridors, warps, and secret-wall carving via `secret_exits`
 * + `warning_flags` (`WORLD_WARN_SECRET_NEAR`).
 */
static uint8_t ai_step_toward_room_edge(
    CnAiState *ai,
    const CnPlayerView *pv,
    const CnRoomView *rv,
    const uint8_t mon_blocked[10],
    uint8_t edge
) {
    uint8_t goals[10];
    uint8_t r, c, act;

    memset(goals, 0, sizeof(goals));

    if (edge == AI_EDGE_WARP) {
        if ((rv->tiles[pv->row][pv->col] & DUNGEON_OVERLAY_FLAG) == 0u &&
            rv->tiles[pv->row][pv->col] == TILE_WARP) {
            return INPUT_A;
        }
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                if ((rv->tiles[r][c] & DUNGEON_OVERLAY_FLAG) == 0u &&
                    rv->tiles[r][c] == TILE_WARP) {
                    gmask_set(goals, r, c);
                }
            }
        }
        act = ai_bfs_in_room(rv, pv->row, pv->col, goals, mon_blocked, true, false);
        if (act == INPUT_NONE) {
            act = ai_bfs_in_room(rv, pv->row, pv->col, goals, mon_blocked, false, false);
        }
        return act;
    }

    if (edge > 3u) {
        return INPUT_NONE;
    }

    /* Case A: Open corridor exit */
    if ((rv->open_exits & (uint8_t)(1u << edge)) != 0u) {
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                bool on_edge =
                    (edge == AI_EDGE_N && r == 0u) ||
                    (edge == AI_EDGE_S && r == (DUNGEON_ROOM_ROWS - 1u)) ||
                    (edge == AI_EDGE_W && c == 0u) ||
                    (edge == AI_EDGE_E && c == (DUNGEON_ROOM_COLS - 1u));
                if (on_edge && ai_cell_walkable(rv, r, c, false)) {
                    gmask_set(goals, r, c);
                }
            }
        }
        if (gmask_get(goals, pv->row, pv->col)) {
            return AI_DIR_IN[edge];
        }
        act = ai_bfs_in_room(rv, pv->row, pv->col, goals, mon_blocked, true, false);
        if (act == INPUT_NONE) {
            act = ai_bfs_in_room(rv, pv->row, pv->col, goals, mon_blocked, false, false);
        }
        return act;
    }

    /* Case B: Secret passage wall on side `edge` — find outermost walkable floor
     * cells facing solid wall on side `edge`, walk along them, and bump `edge`
     * whenever `WORLD_WARN_SECRET_NEAR` is active (or untried candidate)!
     */
    if ((rv->secret_exits & (uint8_t)(1u << edge)) != 0u) {
        if (ai->secret_dir_active != edge) {
            ai->secret_dir_active = edge;
            ai->secret_tried_mask = 0u;
        }
        if (edge == AI_EDGE_N || edge == AI_EDGE_S) {
            for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                uint8_t found_r = 0xFFu;
                if (edge == AI_EDGE_N) {
                    for (r = 1u; r < DUNGEON_ROOM_ROWS; r++) {
                        if (rv->tiles[r][c] == TILE_FLOOR) {
                            if (ai_is_solid(rv->tiles[(uint8_t)(r - 1u)][c], rv->overlay_items[(uint8_t)(r - 1u)][c])) {
                                found_r = r;
                            }
                            break;
                        }
                    }
                } else {
                    for (r = (uint8_t)(DUNGEON_ROOM_ROWS - 1u); r > 0u; r--) {
                        uint8_t rr = (uint8_t)(r - 1u);
                        if (rv->tiles[rr][c] == TILE_FLOOR) {
                            if (ai_is_solid(rv->tiles[r][c], rv->overlay_items[r][c])) {
                                found_r = rr;
                            }
                            break;
                        }
                    }
                }
                if (found_r != 0xFFu && (ai->secret_tried_mask & (uint16_t)(1u << c)) == 0u) {
                    gmask_set(goals, found_r, c);
                }
            }
            if (gmask_get(goals, pv->row, pv->col)) {
                ai->secret_tried_mask |= (uint16_t)(1u << pv->col);
                if ((pv->warning_flags & WORLD_WARN_SECRET_NEAR) != 0u) {
                    return AI_DIR_IN[edge];
                }
                /* Not near secret yet -> clear bit from current goals and continue walking */
                goals[(uint8_t)(pv->row * DUNGEON_ROOM_COLS + pv->col) >> 3] &=
                    (uint8_t)(~(1u << ((uint8_t)(pv->row * DUNGEON_ROOM_COLS + pv->col) & 7u)));
            }
        } else {
            for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
                uint8_t found_c = 0xFFu;
                if (edge == AI_EDGE_W) {
                    for (c = 1u; c < DUNGEON_ROOM_COLS; c++) {
                        if (rv->tiles[r][c] == TILE_FLOOR) {
                            if (ai_is_solid(rv->tiles[r][(uint8_t)(c - 1u)], rv->overlay_items[r][(uint8_t)(c - 1u)])) {
                                found_c = c;
                            }
                            break;
                        }
                    }
                } else {
                    for (c = (uint8_t)(DUNGEON_ROOM_COLS - 1u); c > 0u; c--) {
                        uint8_t cc = (uint8_t)(c - 1u);
                        if (rv->tiles[r][cc] == TILE_FLOOR) {
                            if (ai_is_solid(rv->tiles[r][c], rv->overlay_items[r][c])) {
                                found_c = cc;
                            }
                            break;
                        }
                    }
                }
                if (found_c != 0xFFu && (ai->secret_tried_mask & (uint16_t)(1u << r)) == 0u) {
                    gmask_set(goals, r, found_c);
                }
            }
            if (gmask_get(goals, pv->row, pv->col)) {
                ai->secret_tried_mask |= (uint16_t)(1u << pv->row);
                if ((pv->warning_flags & WORLD_WARN_SECRET_NEAR) != 0u) {
                    return AI_DIR_IN[edge];
                }
                goals[(uint8_t)(pv->row * DUNGEON_ROOM_COLS + pv->col) >> 3] &=
                    (uint8_t)(~(1u << ((uint8_t)(pv->row * DUNGEON_ROOM_COLS + pv->col) & 7u)));
            }
        }

        if (!gmask_any(goals)) {
            /* Reset tried mask if we scanned all without hitting (e.g. obstacle shifted) */
            ai->secret_tried_mask = 0u;
            return INPUT_NONE;
        }
        act = ai_bfs_in_room(rv, pv->row, pv->col, goals, mon_blocked, true, false);
        if (act == INPUT_NONE) {
            act = ai_bfs_in_room(rv, pv->row, pv->col, goals, mon_blocked, false, false);
        }
        return act;
    }

    return INPUT_NONE;
}

/* -------------------------------------------------------------------------
 * Active-Room Tactical Action Selection
 * ------------------------------------------------------------------------- */

static uint8_t ai_choose_explore_items(
    CnAiState *ai,
    const CnSessionView *sv,
    const CnPlayerView *pv,
    const CnQuestView *qv,
    const CnInventoryView *iv,
    const CnRoomView *rv,
    const CnMonsterView *mons,
    uint8_t mcnt
) {
    uint8_t raw_here = rv->tiles[pv->row][pv->col];
    uint8_t ov_here  = rv->overlay_items[pv->row][pv->col];
    bool on_overlay  = ((raw_here & DUNGEON_OVERLAY_FLAG) != 0u && ov_here != 0u);
    bool on_special  = ((raw_here & DUNGEON_OVERLAY_FLAG) == 0u &&
                        (raw_here == TILE_STAIRS_DOWN || raw_here == TILE_WARP || raw_here == TILE_EXIT_DOOR));
    bool on_crumbled = ((raw_here & DUNGEON_OVERLAY_FLAG) == 0u && raw_here == TILE_CRUMBLED);
    bool can_menu    = (!on_overlay && !on_special && !on_crumbled);
    uint8_t max_adj_dmg = 0u;
    uint8_t k, slot;

    if (!can_menu) {
        return INPUT_NONE;
    }

    for (k = 0u; k < mcnt; k++) {
        if (ai_mon_adjacent(&mons[k], pv->row, pv->col)) {
            uint8_t d = ai_est_mon_dmg(pv, &mons[k]);
            if (d > max_adj_dmg) max_adj_dmg = d;
        }
    }

    /* 1. Heal when HP is low */
    slot = ai_inv_find(iv, ITEM_HEAL);
    if (slot == 0xFFu) slot = ai_inv_find(iv, ITEM_HEAL_B);
    if (slot != 0xFFu && pv->hp < pv->max_hp) {
        uint8_t thresh = (uint8_t)(pv->max_hp >> 1);
        if (thresh < 4u) thresh = 4u;
        if (pv->hp <= thresh ||
            (max_adj_dmg > 0u && pv->hp <= (uint8_t)(max_adj_dmg + 2u)) ||
            (pv->poison_turns >= 2u && pv->hp <= (uint8_t)(pv->poison_turns + 2u))) {
            ai->pending_mode    = AI_MODE_USE;
            ai->pending_slot    = slot;
            ai->pending_has_aim = 0u;
            return INPUT_A;
        }
    }

    /* 2. Antidote if poisoned */
    slot = ai_inv_find(iv, ITEM_ANTIDOTE);
    if (slot != 0xFFu && pv->poison_turns >= 2u &&
        (pv->hp <= (uint8_t)(pv->poison_turns + 4u) || pv->hp + 3u <= pv->max_hp)) {
        ai->pending_mode    = AI_MODE_USE;
        ai->pending_slot    = slot;
        ai->pending_has_aim = 0u;
        return INPUT_A;
    }

    /* 3. Key adjacent to Fairy Cage ($22) */
    slot = ai_inv_find(iv, ITEM_KEY);
    if (slot != 0xFFu) {
        uint8_t d;
        for (d = 0u; d < 4u; d++) {
            int8_t nr = (int8_t)pv->row + AI_DR[d];
            int8_t nc = (int8_t)pv->col + AI_DC[d];
            if (nr >= 0 && nr < (int8_t)DUNGEON_ROOM_ROWS &&
                nc >= 0 && nc < (int8_t)DUNGEON_ROOM_COLS) {
                uint8_t t = rv->tiles[(uint8_t)nr][(uint8_t)nc];
                if ((t & DUNGEON_OVERLAY_FLAG) == 0u && t == TILE_FAIRY_CAGE) {
                    ai->pending_mode    = AI_MODE_USE;
                    ai->pending_slot    = slot;
                    ai->pending_has_aim = 0u;
                    return INPUT_A;
                }
            }
        }
    }

    /* 4. Pending drop on plain $09 floor */
    if (ai->pending_drop_step != 0u && iv->count >= MODEL_INVENTORY_SIZE && raw_here == TILE_FLOOR) {
        slot = ai_find_drop_slot(pv, qv, iv, sv->current_floor, ITEM_NONE);
        ai->pending_drop_step = 0u;
        if (slot != 0xFFu) {
            ai->pending_mode    = AI_MODE_DROP;
            ai->pending_slot    = slot;
            ai->pending_has_aim = 0u;
            return INPUT_A;
        }
    }

    /* 5. Cloak for survival when low HP with nearby threats */
    slot = ai_inv_find(iv, ITEM_CLOAK);
    if (slot != 0xFFu && pv->active_buff == BUFF_NONE && max_adj_dmg >= 2u &&
        ((qv->quest_complete != 0u && pv->hp <= (uint8_t)(max_adj_dmg + 4u)) ||
         (qv->quest_type != QUEST_MONSTER && pv->hp <= (uint8_t)(max_adj_dmg + 2u)))) {
        ai->pending_mode    = AI_MODE_USE;
        ai->pending_slot    = slot;
        ai->pending_has_aim = 0u;
        return INPUT_A;
    }

    /* 6. Attack / Defense buff against tough adjacent monsters */
    if (pv->active_buff == BUFF_NONE && max_adj_dmg >= 3u) {
        if (qv->quest_type == QUEST_MONSTER) {
            slot = ai_inv_find(iv, ITEM_ATTACK);
            if (slot != 0xFFu) {
                ai->pending_mode    = AI_MODE_USE;
                ai->pending_slot    = slot;
                ai->pending_has_aim = 0u;
                return INPUT_A;
            }
        }
        slot = ai_inv_find(iv, ITEM_DEFENSE);
        if (slot != 0xFFu) {
            ai->pending_mode    = AI_MODE_USE;
            ai->pending_slot    = slot;
            ai->pending_has_aim = 0u;
            return INPUT_A;
        }
    }

    /* 7. Fire spell on tough/immune active-room monster */
    slot = ai_inv_find(iv, ITEM_FIRE);
    if (slot != 0xFFu && pv->active_buff != BUFF_CLOAK && mcnt > 0u) {
        uint8_t lidx = (qv->quest_level >= 1u && qv->quest_level <= 10u) ? (uint8_t)(qv->quest_level - 1u) : 0u;
        uint8_t fdmg = AI_FIRE_DMG[lidx];
        for (k = 0u; k < mcnt; k++) {
            const CnMonsterView *m = &mons[k];
            uint8_t mdmg = ai_est_mon_dmg(pv, m);
            if (m->is_sleeping_mimic != 0u) continue;
            if (m->defense >= 99u ||
                (m->hp >= 8u && qv->quest_type == QUEST_MONSTER) ||
                (pv->hp <= (uint8_t)(mdmg + 2u) && m->hp <= fdmg)) {
                ai->pending_mode    = AI_MODE_USE;
                ai->pending_slot    = slot;
                ai->pending_aim_r   = m->row;
                ai->pending_aim_c   = m->col;
                ai->pending_has_aim = 1u;
                return INPUT_A;
            }
        }
    }

    return INPUT_NONE;
}

/* -------------------------------------------------------------------------
 * Public API Implementation
 * ------------------------------------------------------------------------- */

void cn_ai_init(CnAiState *ai, uint8_t target_quest, uint8_t target_level) {
    if (ai == NULL) return;
    memset(ai, 0, sizeof(*ai));
    ai->secret_dir_active = 0xFFu;
    cn_ai_set_target(ai, target_quest, target_level);
}

void cn_ai_set_target(CnAiState *ai, uint8_t target_quest, uint8_t target_level) {
    if (ai == NULL) return;
    if (target_quest < QUEST_MONSTER || target_quest > QUEST_FAIRY) {
        target_quest = QUEST_MONSTER;
    }
    if (target_level < 1u) target_level = 1u;
    if (target_level > MODEL_MAX_LEVEL) target_level = MODEL_MAX_LEVEL;
    ai->target_quest = target_quest;
    ai->target_level = target_level;
}

uint8_t cn_ai_choose_input(CnAiState *ai, const CnGame *g) {
    return cn_ai_choose_input_ex(ai, g, NULL);
}

uint8_t cn_ai_choose_input_ex(CnAiState *ai, const CnGame *g, const CnAiViewOps *views) {
    CnSessionView   sv;
    CnPlayerView    pv;
    CnQuestView     qv;
    CnInventoryView iv;
    CnUiView        uv;
    CnDungeonView   dv;
    CnRoomView      rv;
    CnMonsterView   mons[AI_MAX_ROOM_MONS];
    uint8_t         mcnt;
    uint8_t         mon_blocked[10];
    uint8_t         goals[10];
    uint8_t         r, c, d, k, act;

    if (ai == NULL || g == NULL) {
        return INPUT_NONE;
    }
    if (v_session(g, views, &sv) != CN_OK ||
        v_quest(g, views, &qv) != CN_OK ||
        v_ui(g, views, &uv) != CN_OK) {
        return INPUT_NONE;
    }

    /* Menu scenes or terminal dungeon screens (Cleared / Game Over) */
    if (sv.scene != SCENE_DUNGEON) {
        return ai_choose_menu_input(ai, &sv, &qv, &uv);
    }
    if (sv.run_outcome != RUN_ACTIVE) {
        ai->pending_mode      = AI_MODE_NONE;
        ai->pending_drop_step = 0u;
        ai->last_floor        = 0u;
        return INPUT_A;
    }

    if (v_player(g, views, &pv) != CN_OK ||
        v_inventory(g, views, &iv) != CN_OK ||
        v_dungeon(g, views, &dv) != CN_OK) {
        return INPUT_B;
    }

    /* Track floor / room / progress transitions cleanly */
    if (sv.current_floor != ai->last_floor || qv.quest_type != ai->last_quest) {
        ai->last_floor        = sv.current_floor;
        ai->last_quest        = qv.quest_type;
        ai->last_room         = pv.active_room;
        ai->last_progress     = qv.quest_progress;
        ai->stall_steps       = 0u;
        ai->pending_mode      = AI_MODE_NONE;
        ai->pending_drop_step = 0u;
        ai->secret_dir_active = 0xFFu;
        ai->secret_tried_mask = 0u;
        memset(ai->room_visits, 0, sizeof(ai->room_visits));
        memset(ai->cell_visits, 0, sizeof(ai->cell_visits));
    } else if (pv.active_room != ai->last_room) {
        ai->last_room         = pv.active_room;
        ai->secret_dir_active = 0xFFu;
        ai->secret_tried_mask = 0u;
        memset(ai->cell_visits, 0, sizeof(ai->cell_visits));
    }

    if (pv.active_room >= 1u && pv.active_room <= DUNGEON_MAX_ROOMS) {
        if (ai->room_visits[pv.active_room - 1u] < 250u) {
            ai->room_visits[pv.active_room - 1u]++;
        }
    }
    if (pv.row < DUNGEON_ROOM_ROWS && pv.col < DUNGEON_ROOM_COLS) {
        uint8_t cidx = (uint8_t)(pv.row * DUNGEON_ROOM_COLS + pv.col);
        if (ai->cell_visits[cidx] < 250u) {
            ai->cell_visits[cidx]++;
        }
    }
    if (qv.quest_progress != ai->last_progress) {
        ai->last_progress = qv.quest_progress;
        ai->stall_steps   = 0u;
    } else if (ai->stall_steps < 250u) {
        ai->stall_steps++;
    }

    /* 1. Substate Handlers */
    switch (sv.substate) {
        case SUBSTATE_POPUP:
            return INPUT_A;

        case SUBSTATE_PAUSE_MENU:
            return (iv.menu_action == PAUSE_OPT_RETIRE) ? INPUT_UP : INPUT_B;

        case SUBSTATE_PAUSE_STATUS:
        case SUBSTATE_PAUSE_MAP:
            return INPUT_B;

        case SUBSTATE_ADJ_ITEM:
            ai->pending_mode = AI_MODE_NONE;
            return INPUT_A;

        case SUBSTATE_AIM_CURSOR:
            if (ai->pending_has_aim == 0u) {
                ai->pending_mode = AI_MODE_NONE;
                return INPUT_B;
            }
            if (uv.cursor_row == ai->pending_aim_r && uv.cursor_col == ai->pending_aim_c) {
                ai->pending_mode    = AI_MODE_NONE;
                ai->pending_has_aim = 0u;
                return INPUT_A;
            }
            if (iv.pending_item_id == ITEM_FAIGAA) {
                if (uv.cursor_row < ai->pending_aim_r) return INPUT_DOWN;
                if (uv.cursor_row > ai->pending_aim_r) return INPUT_UP;
                if (uv.cursor_col < ai->pending_aim_c) return INPUT_RIGHT;
                return INPUT_LEFT;
            }
            /* 1x1 aim cursor (Fire) cannot pass through solid walls: BFS non-solid cells */
            if (v_room(g, views, pv.active_room, &rv) == CN_OK) {
                uint8_t aim_g[10];
                uint8_t empty_b[10];
                uint8_t aim_act;
                memset(aim_g, 0, sizeof(aim_g));
                memset(empty_b, 0, sizeof(empty_b));
                gmask_set(aim_g, ai->pending_aim_r, ai->pending_aim_c);
                aim_act = ai_bfs_in_room(&rv, uv.cursor_row, uv.cursor_col, aim_g, empty_b, false, true);
                if (aim_act != INPUT_NONE) {
                    return aim_act;
                }
            }
            ai->pending_mode    = AI_MODE_NONE;
            ai->pending_has_aim = 0u;
            return INPUT_B;

        case SUBSTATE_ITEM_MENU: {
            uint8_t want_act;
            if (ai->pending_mode == AI_MODE_NONE ||
                ai->pending_slot >= MODEL_INVENTORY_SIZE ||
                iv.slots[ai->pending_slot] == ITEM_NONE) {
                ai->pending_mode = AI_MODE_NONE;
                return INPUT_B;
            }
            want_act = (ai->pending_mode == AI_MODE_USE) ? ITEM_ACTION_USE : ITEM_ACTION_DROP;
            return (iv.menu_action == want_act) ? INPUT_A : INPUT_RIGHT;
        }

        case SUBSTATE_ITEM_SLOT: {
            uint8_t cur, cr, cc, wr, wc;
            if (ai->pending_mode == AI_MODE_NONE ||
                ai->pending_slot >= MODEL_INVENTORY_SIZE ||
                iv.slots[ai->pending_slot] == ITEM_NONE) {
                ai->pending_mode = AI_MODE_NONE;
                return INPUT_B;
            }
            cur = iv.menu_cursor;
            if (cur == ai->pending_slot) {
                if (ai->pending_has_aim == 0u) {
                    ai->pending_mode = AI_MODE_NONE;
                }
                return INPUT_A;
            }
            cr = (uint8_t)(cur >> 2);
            cc = (uint8_t)(cur & 3u);
            wr = (uint8_t)(ai->pending_slot >> 2);
            wc = (uint8_t)(ai->pending_slot & 3u);
            if (cr != wr) {
                if (iv.slots[(uint8_t)((wr << 2) | cc)] != ITEM_NONE) {
                    return INPUT_DOWN;
                }
                return (cc < wc) ? INPUT_RIGHT : INPUT_LEFT;
            }
            return (cc < wc) ? INPUT_RIGHT : INPUT_LEFT;
        }

        case SUBSTATE_TARGET_ADJ:
            if (uv.target_kind == TARGET_CHEST) {
                return INPUT_A;
            }
            if (uv.target_kind == TARGET_MONSTER) {
                mcnt = v_monsters(g, views, pv.active_room, mons, AI_MAX_ROOM_MONS);
                if (mcnt > AI_MAX_ROOM_MONS) mcnt = AI_MAX_ROOM_MONS;
                for (k = 0u; k < mcnt; k++) {
                    if (mons[k].slot == uv.target_slot) {
                        if (mons[k].defense >= 99u) {
                            return INPUT_B;
                        }
                        if (uv.auto_target_pending == 0u) {
                            uint8_t pdmg = ai_est_player_dmg(&pv, &mons[k]);
                            uint8_t mdmg = ai_est_mon_dmg(&pv, &mons[k]);
                            bool has_heal = (ai_inv_find(&iv, ITEM_HEAL) != 0xFFu ||
                                             ai_inv_find(&iv, ITEM_HEAL_B) != 0xFFu);
                            if (has_heal && pdmg < mons[k].hp && pv.hp <= (uint8_t)(mdmg + 1u)) {
                                return INPUT_B;
                            }
                        }
                        break;
                    }
                }
                return INPUT_A;
            }
            return INPUT_B;

        default:
            break;
    }

    /* 2. Normal Exploration (`SUBSTATE_EXPLORE`) */
    if (v_room(g, views, pv.active_room, &rv) != CN_OK) {
        return INPUT_B;
    }

    mcnt = v_monsters(g, views, pv.active_room, mons, AI_MAX_ROOM_MONS);
    if (mcnt > AI_MAX_ROOM_MONS) mcnt = AI_MAX_ROOM_MONS;
    memset(mon_blocked, 0, sizeof(mon_blocked));
    for (k = 0u; k < mcnt; k++) {
        uint8_t dr, dc;
        for (dr = 0u; dr < mons[k].height; dr++) {
            for (dc = 0u; dc < mons[k].width; dc++) {
                uint8_t mr = (uint8_t)(mons[k].row + dr);
                uint8_t mc = (uint8_t)(mons[k].col + dc);
                if (mr < DUNGEON_ROOM_ROWS && mc < DUNGEON_ROOM_COLS) {
                    gmask_set(mon_blocked, mr, mc);
                }
            }
        }
    }

    /* 2a. Standing on Exit Door when quest complete -> Clear! */
    if (qv.quest_complete != 0u &&
        (rv.tiles[pv.row][pv.col] & DUNGEON_OVERLAY_FLAG) == 0u &&
        rv.tiles[pv.row][pv.col] == TILE_EXIT_DOOR) {
        return INPUT_A;
    }

    /* 2b. Survival / Key / Spells / Pending Drop via Item Menu */
    act = ai_choose_explore_items(ai, &sv, &pv, &qv, &iv, &rv, mons, mcnt);
    if (act != INPUT_NONE) {
        return act;
    }

    /* 2c. Standing on exposed item/gold pickup */
    {
        uint8_t raw = rv.tiles[pv.row][pv.col];
        uint8_t ov  = rv.overlay_items[pv.row][pv.col];
        if ((raw & DUNGEON_OVERLAY_FLAG) != 0u && ov != 0u && (ov & DUNGEON_CHEST_CLOSED_BIT) == 0u) {
            uint8_t iid = (uint8_t)(ov & 0x7Fu);
            if (iid == ITEM_GOLD_A || iid == ITEM_GOLD_B) {
                if (qv.quest_type == QUEST_GOLD || qv.quest_complete == 0u) {
                    return INPUT_A;
                }
            } else if (iv.count < MODEL_INVENTORY_SIZE && ai_want_floor_item(iid, &pv, &qv, &iv)) {
                return INPUT_A;
            } else if (iv.count >= MODEL_INVENTORY_SIZE && ai_is_must_have(iid, &pv, &qv, &iv) &&
                       ai_find_drop_slot(&pv, &qv, &iv, sv.current_floor, iid) != 0xFFu) {
                for (d = 0u; d < 4u; d++) {
                    int8_t nr = (int8_t)pv.row + AI_DR[d];
                    int8_t nc = (int8_t)pv.col + AI_DC[d];
                    if (nr >= 0 && nr < (int8_t)DUNGEON_ROOM_ROWS &&
                        nc >= 0 && nc < (int8_t)DUNGEON_ROOM_COLS) {
                        if (rv.tiles[(uint8_t)nr][(uint8_t)nc] == TILE_FLOOR &&
                            !gmask_get(mon_blocked, (uint8_t)nr, (uint8_t)nc)) {
                            ai->pending_drop_step = 1u;
                            return AI_DIR_IN[d];
                        }
                    }
                }
            }
        }
    }

    /* 2d. Adjacent closed chest we want -> bump to open! */
    if (pv.active_buff != BUFF_CLOAK) {
        for (d = 0u; d < 4u; d++) {
            int8_t nr = (int8_t)pv.row + AI_DR[d];
            int8_t nc = (int8_t)pv.col + AI_DC[d];
            if (nr >= 0 && nr < (int8_t)DUNGEON_ROOM_ROWS &&
                nc >= 0 && nc < (int8_t)DUNGEON_ROOM_COLS) {
                uint8_t ov = rv.overlay_items[(uint8_t)nr][(uint8_t)nc];
                if ((ov & DUNGEON_CHEST_CLOSED_BIT) != 0u) {
                    uint8_t iid = (uint8_t)(ov & 0x7Fu);
                    if (ai_want_floor_item(iid, &pv, &qv, &iv) ||
                        (iv.count >= MODEL_INVENTORY_SIZE && ai_is_must_have(iid, &pv, &qv, &iv) &&
                         ai_find_drop_slot(&pv, &qv, &iv, sv.current_floor, iid) != 0xFFu)) {
                        return AI_DIR_IN[d];
                    }
                }
            }
        }
    }

    /* 2e. Adjacent killable monster in Q1 -> fight! */
    if (qv.quest_type == QUEST_MONSTER && qv.quest_complete == 0u && pv.active_buff != BUFF_CLOAK) {
        for (d = 0u; d < 4u; d++) {
            int8_t nr = (int8_t)pv.row + AI_DR[d];
            int8_t nc = (int8_t)pv.col + AI_DC[d];
            if (nr >= 0 && nr < (int8_t)DUNGEON_ROOM_ROWS &&
                nc >= 0 && nc < (int8_t)DUNGEON_ROOM_COLS) {
                for (k = 0u; k < mcnt; k++) {
                    if (mons[k].defense < 99u && mons[k].is_sleeping_mimic == 0u &&
                        ai_mon_occupies(&mons[k], (uint8_t)nr, (uint8_t)nc)) {
                        return AI_DIR_IN[d];
                    }
                }
            }
        }
    }

    /* 2f. Active-room objective goals (Exit, Fairy Cage, Quest Items, Q1 Monsters, Upgrades) */
    /* Priority A: Exit Door in active room */
    if (qv.quest_complete != 0u) {
        memset(goals, 0, sizeof(goals));
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                if ((rv.tiles[r][c] & DUNGEON_OVERLAY_FLAG) == 0u && rv.tiles[r][c] == TILE_EXIT_DOOR) {
                    gmask_set(goals, r, c);
                }
            }
        }
        act = ai_bfs_in_room(&rv, pv.row, pv.col, goals, mon_blocked, true, false);
        if (act == INPUT_NONE) act = ai_bfs_in_room(&rv, pv.row, pv.col, goals, mon_blocked, false, false);
        if (act != INPUT_NONE) return act;
    }

    /* Priority B: Fairy Cage in active room when holding Key */
    if (qv.quest_type == QUEST_FAIRY && qv.quest_complete == 0u && ai_inv_find(&iv, ITEM_KEY) != 0xFFu) {
        memset(goals, 0, sizeof(goals));
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                if ((rv.tiles[r][c] & DUNGEON_OVERLAY_FLAG) == 0u && rv.tiles[r][c] == TILE_FAIRY_CAGE) {
                    for (d = 0u; d < 4u; d++) {
                        int8_t nr = (int8_t)r + AI_DR[d];
                        int8_t nc = (int8_t)c + AI_DC[d];
                        if (nr >= 0 && nr < (int8_t)DUNGEON_ROOM_ROWS &&
                            nc >= 0 && nc < (int8_t)DUNGEON_ROOM_COLS &&
                            ai_cell_walkable(&rv, (uint8_t)nr, (uint8_t)nc, false)) {
                            gmask_set(goals, (uint8_t)nr, (uint8_t)nc);
                        }
                    }
                }
            }
        }
        act = ai_bfs_in_room(&rv, pv.row, pv.col, goals, mon_blocked, true, false);
        if (act == INPUT_NONE) act = ai_bfs_in_room(&rv, pv.row, pv.col, goals, mon_blocked, false, false);
        if (act != INPUT_NONE) return act;
    }

    /* Priority C: Quest items & upgrades in active room */
    if (qv.quest_complete == 0u) {
        memset(goals, 0, sizeof(goals));
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                uint8_t ov = rv.overlay_items[r][c];
                uint8_t iid;
                if (ov == 0u) continue;
                iid = (uint8_t)(ov & 0x7Fu);
                if (!ai_want_floor_item(iid, &pv, &qv, &iv) &&
                    !(iv.count >= MODEL_INVENTORY_SIZE && ai_is_must_have(iid, &pv, &qv, &iv) &&
                      ai_find_drop_slot(&pv, &qv, &iv, sv.current_floor, iid) != 0xFFu)) {
                    continue;
                }
                if ((ov & DUNGEON_CHEST_CLOSED_BIT) != 0u) {
                    for (d = 0u; d < 4u; d++) {
                        int8_t nr = (int8_t)r + AI_DR[d];
                        int8_t nc = (int8_t)c + AI_DC[d];
                        if (nr >= 0 && nr < (int8_t)DUNGEON_ROOM_ROWS &&
                            nc >= 0 && nc < (int8_t)DUNGEON_ROOM_COLS &&
                            ai_cell_walkable(&rv, (uint8_t)nr, (uint8_t)nc, false)) {
                            gmask_set(goals, (uint8_t)nr, (uint8_t)nc);
                        }
                    }
                } else if (r != pv.row || c != pv.col) {
                    gmask_set(goals, r, c);
                }
            }
        }
        act = ai_bfs_in_room(&rv, pv.row, pv.col, goals, mon_blocked, true, false);
        if (act == INPUT_NONE) act = ai_bfs_in_room(&rv, pv.row, pv.col, goals, mon_blocked, false, false);
        if (act != INPUT_NONE) return act;
    }

    /* Priority D: Killable monsters in active room for Q1 */
    if (qv.quest_type == QUEST_MONSTER && qv.quest_complete == 0u && mcnt > 0u) {
        memset(goals, 0, sizeof(goals));
        for (k = 0u; k < mcnt; k++) {
            if (mons[k].defense < 99u && mons[k].is_sleeping_mimic == 0u) {
                gmask_set(goals, mons[k].row, mons[k].col);
            }
        }
        act = ai_bfs_in_room(&rv, pv.row, pv.col, goals, mon_blocked, false, false);
        if (act != INPUT_NONE) return act;
    }

    /* 2g. Multi-Room Floor-Wide Planning (Level 1 Room BFS across all rooms 1..room_count) */
    {
        FloorRoomSummary fs;
        CnRoomView scan_rv;
        CnMonsterView scan_mons[AI_MAX_ROOM_MONS];
        uint16_t tgt_mask = 0u;
        uint8_t edge = AI_EDGE_NONE;

        ai_scan_floor_rooms(g, views, &pv, &qv, &iv, &dv, &scan_rv, scan_mons, &fs);

        if (qv.quest_complete != 0u) {
            tgt_mask = fs.mask_exit;
        } else if (qv.quest_type == QUEST_FAIRY && ai_inv_find(&iv, ITEM_KEY) != 0xFFu && fs.mask_cage != 0u) {
            tgt_mask = fs.mask_cage;
        } else if (fs.mask_qitem != 0u) {
            tgt_mask = fs.mask_qitem;
        } else if (qv.quest_type == QUEST_MONSTER && fs.mask_mon != 0u && ai->stall_steps < 60u) {
            tgt_mask = fs.mask_mon;
        } else if (fs.mask_upgrade != 0u && ai->stall_steps < 40u) {
            tgt_mask = fs.mask_upgrade;
        } else if (sv.current_floor < qv.max_floor && fs.mask_stairs != 0u) {
            tgt_mask = fs.mask_stairs;
        } else if (fs.mask_mon != 0u) {
            tgt_mask = fs.mask_mon;
        }

        /* If target is stairs in the CURRENT room -> route to stairs & descend! */
        if (qv.quest_complete == 0u &&
            sv.current_floor < qv.max_floor &&
            (tgt_mask & (uint16_t)(1u << (pv.active_room - 1u))) != 0u &&
            (fs.mask_stairs & (uint16_t)(1u << (pv.active_room - 1u))) != 0u) {
            if ((rv.tiles[pv.row][pv.col] & DUNGEON_OVERLAY_FLAG) == 0u &&
                rv.tiles[pv.row][pv.col] == TILE_STAIRS_DOWN) {
                return INPUT_A;
            }
            memset(goals, 0, sizeof(goals));
            for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
                for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                    if ((rv.tiles[r][c] & DUNGEON_OVERLAY_FLAG) == 0u && rv.tiles[r][c] == TILE_STAIRS_DOWN) {
                        gmask_set(goals, r, c);
                    }
                }
            }
            act = ai_bfs_in_room(&rv, pv.row, pv.col, goals, mon_blocked, true, false);
            if (act == INPUT_NONE) act = ai_bfs_in_room(&rv, pv.row, pv.col, goals, mon_blocked, false, false);
            if (act != INPUT_NONE) return act;
        }

        edge = ai_bfs_room_edge(&dv, &fs, pv.active_room, tgt_mask);
        if (edge != AI_EDGE_NONE) {
            act = ai_step_toward_room_edge(ai, &pv, &rv, mon_blocked, edge);
            if (act != INPUT_NONE) {
                return act;
            }
        }

        /* Fallback: if stuck, try routing to stairs room regardless */
        if (qv.quest_complete == 0u && sv.current_floor < qv.max_floor && fs.mask_stairs != 0u) {
            if ((fs.mask_stairs & (uint16_t)(1u << (pv.active_room - 1u))) != 0u) {
                if ((rv.tiles[pv.row][pv.col] & DUNGEON_OVERLAY_FLAG) == 0u &&
                    rv.tiles[pv.row][pv.col] == TILE_STAIRS_DOWN) {
                    return INPUT_A;
                }
            } else {
                edge = ai_bfs_room_edge(&dv, &fs, pv.active_room, fs.mask_stairs);
                if (edge != AI_EDGE_NONE) {
                    act = ai_step_toward_room_edge(ai, &pv, &rv, mon_blocked, edge);
                    if (act != INPUT_NONE) return act;
                }
            }
        }
    }

    /* 2h. Anti-oscillation fallback: step to least-visited safe adjacent tile */
    {
        uint8_t best_act = INPUT_B;
        uint8_t best_v = 255u;
        for (d = 0u; d < 4u; d++) {
            int8_t nr = (int8_t)pv.row + AI_DR[d];
            int8_t nc = (int8_t)pv.col + AI_DC[d];
            if (nr >= 0 && nr < (int8_t)DUNGEON_ROOM_ROWS &&
                nc >= 0 && nc < (int8_t)DUNGEON_ROOM_COLS) {
                if (ai_cell_walkable(&rv, (uint8_t)nr, (uint8_t)nc, false)) {
                    uint8_t vc = ai->cell_visits[(uint8_t)((uint8_t)nr * DUNGEON_ROOM_COLS + (uint8_t)nc)];
                    if (vc < best_v) {
                        best_v = vc;
                        best_act = AI_DIR_IN[d];
                    }
                }
            }
        }
        return best_act;
    }
}
