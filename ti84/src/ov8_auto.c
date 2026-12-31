/*
 * Cave Noire TI-84 Plus / SE — Overlay 8: Tactical Auto-Play AI (ti84/src/ov8_auto.c)
 *
 * Linked at 0xAF80..0xBFFF (<= 4,224 B, zero mutable globals).
 * Uses `g_tmp[0..239]` (`statVars`) for 80-cell BFS pathfinding (0 B permanent RAM!).
 * Activates only after 15 seconds of inactivity when AUTO is ON; ANY keypress
 * immediately cancels Auto Mode and hands control back to the player!
 */

#include <string.h>
#include "cn_ti84.h"

#ifdef CN_NATIVE_BUILD
#define OV_ENTRY_FN ov8_entry
#else
#define OV_ENTRY_FN ov_entry
#endif

static const int8_t  G_DR[4] = { -1,  0,  1,  0 }; /* 0=N, 1=E, 2=S, 3=W */
static const int8_t  G_DC[4] = {  0,  1,  0, -1 };
static const int8_t  F_DR[4] = {  0,  0, -1,  1 }; /* FACE_L/R/U/D */
static const int8_t  F_DC[4] = { -1,  1,  0,  0 };

static uint8_t find_inv(uint8_t iid) {
    uint8_t i;
    for (i = 0u; i < 8u; i++) {
        if (g_cn->inventory[i] == iid) return i;
    }
    return 0xFFu;
}

static uint8_t find_item_at(uint8_t room, uint8_t r, uint8_t c) {
    uint8_t i, rc = (uint8_t)((r << 4) | (c & 0x0Fu));
    for (i = 0u; i < CN_MAX_FLOOR_ITEMS; i++) {
        if (g_fl->items[i].room == room && g_fl->items[i].rc == rc && g_fl->items[i].item_id) return i;
    }
    return 0xFFu;
}

static uint8_t inv_has_space(void) {
    return find_inv(IT_NONE) != 0xFFu;
}

static uint8_t cell_walkable_ai(uint8_t room, uint8_t r, uint8_t c) {
    uint8_t t = k_get_tile(room, r, c);
    if (k_is_solid(t) || t == T_LAVA || t == T_HOLE || t == T_CRACK) return 0u;
    return 1u;
}

/* 80-cell room BFS stored in g_tmp[0..239]:
 *   g_tmp[0..79]   = queue (cell index r*10+c)
 *   g_tmp[80..159] = dist (0xFF = unvisited)
 *   g_tmp[160..239]= first_face (0..3)
 */
static uint8_t bfs_step_toward(uint8_t tr, uint8_t tc, uint8_t stop_adjacent) {
    uint8_t *q    = g_tmp;
    uint8_t *dist = g_tmp + 80;
    uint8_t *fdir = g_tmp + 160;
    uint8_t head = 0u, tail = 0u;
    uint8_t sr = g_cn->p_row, sc = g_cn->p_col;
    uint8_t sidx = (uint8_t)(sr * 10u + sc);
    uint8_t tidx = (uint8_t)(tr * 10u + tc);

    if (sidx == tidx) return 0xFFu;
    memset(dist, 0xFF, 80u);
    dist[sidx] = 0u;
    q[tail++] = sidx;

    while (head < tail) {
        uint8_t cur = q[head++];
        uint8_t cr = (uint8_t)(cur / 10u), cc = (uint8_t)(cur % 10u);
        uint8_t d;

        for (d = 0u; d < 4u; d++) {
            int8_t nr = (int8_t)cr + F_DR[d];
            int8_t nc = (int8_t)cc + F_DC[d];
            uint8_t nidx, fd;
            if (nr < 0 || nr >= 8 || nc < 0 || nc >= 10) continue;
            nidx = (uint8_t)((uint8_t)nr * 10u + (uint8_t)nc);
            fd = (cur == sidx) ? d : fdir[cur];

            if (nidx == tidx) {
                if (stop_adjacent || cell_walkable_ai(g_cn->p_room, (uint8_t)nr, (uint8_t)nc)) return fd;
            }
            if (dist[nidx] != 0xFFu) continue;
            if (!cell_walkable_ai(g_cn->p_room, (uint8_t)nr, (uint8_t)nc)) continue;
            if (k_find_mon_at(g_cn->p_room, (uint8_t)nr, (uint8_t)nc) != 0xFFu) continue;
            dist[nidx] = (uint8_t)(dist[cur] + 1u);
            fdir[nidx] = fd;
            if (tail < 80u) q[tail++] = nidx;
        }
    }
    return 0xFFu;
}

static uint8_t execute_step(uint8_t face) {
    CnState *s = g_cn;
    int8_t nr = (int8_t)s->p_row + F_DR[face & 3u];
    int8_t nc = (int8_t)s->p_col + F_DC[face & 3u];
    uint8_t mslot, cidx, tid;
    s->p_facing = (uint8_t)(face & 3u);

    /* Room transition across open doorway */
    if (nr < 0 || nr >= 8 || nc < 0 || nc >= 10) {
        uint8_t gdir = (nr < 0) ? 0u : ((nr >= 8) ? 2u : ((nc < 0) ? 3u : 1u));
        uint8_t pos = g_fl->room_pos[s->p_room - 1u];
        int8_t gr = (int8_t)(pos >> 4) + G_DR[gdir];
        int8_t gc = (int8_t)(pos & 0x0Fu) + G_DC[gdir];
        uint8_t dst;
        if (gr < 0 || gr >= 4 || gc < 0 || gc >= 4) return DUN_RET_TURN_DONE;
        dst = g_fl->grid[(uint8_t)gr * 4u + (uint8_t)gc];
        if (!dst) return DUN_RET_TURN_DONE;
        s->p_room = dst;
        s->p_row = (nr < 0) ? 7u : ((nr >= 8) ? 0u : s->p_row);
        s->p_col = (nc < 0) ? 9u : ((nc >= 10) ? 0u : s->p_col);
        s->wipe_dir = gdir;
        g_fl->visited_mask |= (uint16_t)(1u << (dst - 1u));
        if (s->ai_room_visits[dst - 1u] < 250u) s->ai_room_visits[dst - 1u]++;
        memset(g_fl->fog_vis, 0, 10u);
        k_reveal_3x3(s->p_row, s->p_col);
        k_beep(75u, 2u);
        return DUN_RET_ROOM_MOVED;
    }

    mslot = k_find_mon_at(s->p_room, (uint8_t)nr, (uint8_t)nc);
    if (mslot != 0xFFu) { s->pending_slot = mslot; return DUN_RET_ATTACK; }

    cidx = find_item_at(s->p_room, (uint8_t)nr, (uint8_t)nc);
    if (cidx != 0xFFu && (g_fl->items[cidx].item_id & CHEST_CLOSED_BIT)) {
        g_fl->items[cidx].item_id &= (uint8_t)(~CHEST_CLOSED_BIT);
        k_vfx_add(VFX_SPARKLE, (int8_t)(nc * 8 + 4), (int8_t)(nr * 8 + 4), 6u, 0u, NULL);
        s->vfx_frames = 5u;
        k_beep(60u, 4u);
        return DUN_RET_TURN_DONE;
    }

    tid = k_get_tile(s->p_room, (uint8_t)nr, (uint8_t)nc);
    if (tid == T_FAIRY_CAGE) {
        uint8_t kslot = find_inv(IT_KEY);
        if (kslot != 0xFFu) {
            s->inventory[kslot] = IT_NONE;
            if (s->keys) s->keys--;
            k_set_tile(s->p_room, (uint8_t)nr, (uint8_t)nc, T_FLOOR);
            k_vfx_add(VFX_SPARKLE, (int8_t)(nc * 8 + 4), (int8_t)(nr * 8 + 4), 8u, 0u, NULL);
            k_vfx_add(VFX_FLOAT_TEXT, (int8_t)(nc * 8), (int8_t)(nr * 8), 8u, 0u, "FREE");
            s->vfx_frames = 7u;
            k_beep(45u, 6u);
            if (s->quest_type == Q_FAIRY && ++s->quest_prog >= s->quest_target && !s->quest_complete) {
                uint8_t er = g_fl->exit_room ? g_fl->exit_room : 1u;
                s->quest_complete = 1u;
                k_set_tile(er, 2u, 4u, T_EXIT_DOOR);
            }
            return DUN_RET_TURN_DONE;
        }
        return DUN_RET_TURN_DONE;
    }

    if (!cell_walkable_ai(s->p_room, (uint8_t)nr, (uint8_t)nc)) return DUN_RET_TURN_DONE;
    s->p_row = (uint8_t)nr; s->p_col = (uint8_t)nc;
    k_reveal_3x3(s->p_row, s->p_col);

    /* Auto-collect Gold or loose items */
    cidx = find_item_at(s->p_room, s->p_row, s->p_col);
    if (cidx != 0xFFu && (g_fl->items[cidx].item_id & CHEST_CLOSED_BIT) == 0u) {
        CnFloorItem *it = &g_fl->items[cidx];
        uint8_t iid = (uint8_t)(it->item_id & 0x7Fu);
        if (iid == IT_GOLD) {
            uint8_t amt = it->amount ? it->amount : 1u;
            s->gold = ((uint16_t)s->gold + amt > 99u) ? 99u : (uint8_t)(s->gold + amt);
            it->room = 0u; it->item_id = 0u;
            if (s->quest_type == Q_GOLD) {
                s->quest_prog = s->gold;
                if (!s->quest_complete && s->quest_prog >= s->quest_target) {
                    uint8_t er = g_fl->exit_room ? g_fl->exit_room : 1u;
                    s->quest_complete = 1u;
                    k_set_tile(er, 2u, 4u, T_EXIT_DOOR);
                }
            }
            k_beep(55u, 4u);
        } else {
            uint8_t es = find_inv(IT_NONE);
            if (es != 0xFFu) {
                s->inventory[es] = iid;
                if (iid == IT_KEY) s->keys++;
                it->room = 0u; it->item_id = 0u;
                k_beep(50u, 4u);
            }
        }
    }
    return DUN_RET_TURN_DONE;
}

uint8_t OV_ENTRY_FN(uint8_t cmd) {
    CnState *s = g_cn;
    CnFloor *fl = g_fl;
    uint8_t i, d, cur_t, slot, step;
    (void)cmd;

    /* Pace AI smoothly (~120 ms/turn) while polling keypad to allow instant manual cancel! */
    for (i = 0u; i < 4u; i++) {
        uint8_t p = k_poll();
        if (s->exit_req) return DUN_RET_NONE;
        if (!s->auto_active) return (p & KEY_START) ? DUN_RET_OPEN_PAUSE : DUN_RET_NONE;
        k_delay_ms(25u);
    }

    /* Reset per-floor visit tracking on new floor */
    if (s->ai_last_floor != s->floor_num) {
        s->ai_last_floor = s->floor_num;
        s->ai_stall = 0u;
        memset(s->ai_room_visits, 0, 12u);
        if (s->p_room >= 1u && s->p_room <= 12u) s->ai_room_visits[s->p_room - 1u] = 1u;
    }

    cur_t = k_get_tile(s->p_room, s->p_row, s->p_col);
    if (cur_t == T_EXIT_DOOR && s->quest_complete) return DUN_RET_QUEST_CLEAR;

    /* 1. Survival & Utility Items */
    if (s->poison_flag && (slot = find_inv(IT_ANTIDOTE)) != 0xFFu) {
        s->aim_slot = slot; return DUN_RET_AUTO_USE_ITEM;
    }
    if (s->hp <= (uint8_t)(s->max_hp >> 1)) {
        slot = find_inv(IT_HEAL);
        if (slot == 0xFFu) slot = find_inv(IT_HEAL_PLUS);
        if (slot != 0xFFu) { s->aim_slot = slot; return DUN_RET_AUTO_USE_ITEM; }
    }
    if ((slot = find_inv(IT_HP_BOOST)) != 0xFFu || (slot = find_inv(IT_LUCK)) != 0xFFu) {
        s->aim_slot = slot; return DUN_RET_AUTO_USE_ITEM;
    }
    if ((fl->dark_mask & (uint16_t)(1u << (s->p_room - 1u))) && (slot = find_inv(IT_LAMPLIT)) != 0xFFu) {
        s->aim_slot = slot; return DUN_RET_AUTO_USE_ITEM;
    }

    /* 2. Adjacent Monster Melee Attack or Ranged Fire Spell */
    for (d = 0u; d < 4u; d++) {
        int8_t nr = (int8_t)s->p_row + F_DR[d];
        int8_t nc = (int8_t)s->p_col + F_DC[d];
        if (nr >= 0 && nr < 8 && nc >= 0 && nc < 10) {
            uint8_t ms = k_find_mon_at(s->p_room, (uint8_t)nr, (uint8_t)nc);
            if (ms != 0xFFu && (s->mons[ms].flags & (MFLAG_PASSIVE | MFLAG_MIMIC_HIDDEN)) == 0u) {
                s->p_facing = d;
                s->pending_slot = ms;
                return DUN_RET_ATTACK;
            }
        }
    }
    if ((slot = find_inv(IT_FIRE)) != 0xFFu) {
        for (i = 0u; i < 12u; i++) {
            const CnMonster *m = &s->mons[i];
            if (!m->cid || m->room != s->p_room || (m->flags & MFLAG_MIMIC_HIDDEN)) continue;
            if (m->r == s->p_row) {
                s->aim_slot = slot;
                s->aim_dir = (m->c > s->p_col) ? FACE_RIGHT : FACE_LEFT;
                s->aim_r = m->r; s->aim_c = m->c;
                return DUN_RET_AUTO_USE_ITEM;
            }
            if (m->c == s->p_col) {
                s->aim_slot = slot;
                s->aim_dir = (m->r > s->p_row) ? FACE_DOWN : FACE_UP;
                s->aim_r = m->r; s->aim_c = m->c;
                return DUN_RET_AUTO_USE_ITEM;
            }
        }
    }

    /* 3. If Quest Complete -> Path straight to Exit Door! */
    if (s->quest_complete && s->p_room == fl->exit_room) {
        step = bfs_step_toward(2u, 4u, 0u);
        if (step != 0xFFu) return execute_step(step);
    }

    /* 4. Priority targets in current room: Fairy Cage (w/ key), Items/Chests, Monsters */
    if (s->quest_type == Q_FAIRY && find_inv(IT_KEY) != 0xFFu) {
        uint8_t r, c;
        for (r = 1u; r < 7u; r++) {
            for (c = 1u; c < 9u; c++) {
                if (k_get_tile(s->p_room, r, c) == T_FAIRY_CAGE) {
                    step = bfs_step_toward(r, c, 1u);
                    if (step != 0xFFu) return execute_step(step);
                }
            }
        }
    }

    for (i = 0u; i < CN_MAX_FLOOR_ITEMS; i++) {
        const CnFloorItem *it = &fl->items[i];
        uint8_t iid;
        if (it->room != s->p_room || !it->item_id) continue;
        iid = (uint8_t)(it->item_id & 0x7Fu);
        if (iid != IT_GOLD && !inv_has_space()) continue;
        step = bfs_step_toward((uint8_t)(it->rc >> 4), (uint8_t)(it->rc & 0x0Fu), (it->item_id & CHEST_CLOSED_BIT) ? 1u : 0u);
        if (step != 0xFFu) return execute_step(step);
    }

    for (i = 0u; i < 12u; i++) {
        const CnMonster *m = &s->mons[i];
        if (!m->cid || m->room != s->p_room || (m->flags & (MFLAG_PASSIVE | MFLAG_MIMIC_HIDDEN))) continue;
        step = bfs_step_toward(m->r, m->c, 1u);
        if (step != 0xFFu) return execute_step(step);
    }

    /* 5. Descend stairs if standing on them & we've explored rooms */
    if (cur_t == T_STAIRS && !s->quest_complete && (s->ai_stall >= 6u || fl->visited_mask == (uint16_t)((1u << fl->room_count) - 1u))) {
        return DUN_RET_NEXT_FLOOR;
    }

    /* 6. Navigate to least-visited neighboring room (or toward exit_room / stairs_room!) */
    {
        uint8_t ex = (uint8_t)(fl->room_exits[s->p_room - 1u] & 0x0Fu);
        uint8_t pos = fl->room_pos[s->p_room - 1u];
        uint8_t best_d = 0xFFu, best_score = 255u;
        for (d = 0u; d < 4u; d++) {
            int8_t gr, gc;
            uint8_t nb, sc;
            if ((ex & (uint8_t)(1u << d)) == 0u) continue;
            gr = (int8_t)(pos >> 4) + G_DR[d];
            gc = (int8_t)(pos & 0x0Fu) + G_DC[d];
            if (gr < 0 || gr >= 4 || gc < 0 || gc >= 4) continue;
            nb = fl->grid[(uint8_t)gr * 4u + (uint8_t)gc];
            if (!nb) continue;
            sc = s->ai_room_visits[nb - 1u];
            if (s->quest_complete && nb == fl->exit_room) sc = 0u;
            if (sc < best_score) { best_score = sc; best_d = d; }
        }
        if (best_d != 0xFFu) {
            static const uint8_t DOOR_R[4] = { 0u, 3u, 7u, 3u };
            static const uint8_t DOOR_C[4] = { 4u, 9u, 4u, 0u };
            static const uint8_t DOOR_F[4] = { FACE_UP, FACE_RIGHT, FACE_DOWN, FACE_LEFT };
            if (s->p_row == DOOR_R[best_d] && s->p_col == DOOR_C[best_d]) {
                s->ai_stall++;
                return execute_step(DOOR_F[best_d]);
            }
            step = bfs_step_toward(DOOR_R[best_d], DOOR_C[best_d], 0u);
            if (step != 0xFFu) return execute_step(step);
        }
    }

    /* 7. Fallback: head to Stairs if present in room */
    if (s->p_room == fl->stairs_room) {
        step = bfs_step_toward(3u, 5u, 0u);
        if (step != 0xFFu) return execute_step(step);
    }

    return DUN_RET_TURN_DONE;
}
