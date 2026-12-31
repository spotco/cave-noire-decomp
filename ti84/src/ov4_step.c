/*
 * Cave Noire TI-84 Plus / SE — Overlay 4: Dungeon Movement & World Interactions
 * (ti84/src/ov4_step.c)
 *
 * Linked at 0xAF80..0xBFFF (<= 4,224 B, zero mutable globals).
 */

#include <string.h>
#include "cn_ti84.h"

#ifdef CN_NATIVE_BUILD
#define OV_ENTRY_FN ov4_entry
#else
#define OV_ENTRY_FN ov_entry
#endif

static const int8_t  G_DR[4]  = { -1,  0,  1,  0 };
static const int8_t  G_DC[4]  = {  0,  1,  0, -1 };
static const uint8_t G_OPP[4] = {  2u, 3u, 0u, 1u };
static const int8_t  F_DR[4]  = {  0,  0, -1,  1 };
static const int8_t  F_DC[4]  = { -1,  1,  0,  0 };

static void set_hud_msg(const char *msg, uint8_t dur) {
    uint8_t i;
    for (i = 0u; i < 5u && msg[i]; i++) g_cn->hud_msg[i] = msg[i];
    g_cn->hud_msg[i] = '\0';
    g_cn->hud_msg_timer = dur;
}

static uint8_t find_item_at(uint8_t room, uint8_t r, uint8_t c) {
    uint8_t i, rc = (uint8_t)((r << 4) | (c & 0x0Fu));
    for (i = 0u; i < CN_MAX_FLOOR_ITEMS; i++) {
        if (g_fl->items[i].room == room && g_fl->items[i].rc == rc && g_fl->items[i].item_id) {
            return i;
        }
    }
    return 0xFFu;
}

static void open_doorway(uint8_t room, uint8_t dir) {
    if (dir == 0u)      { k_set_tile(room, 0u, 4u, T_FLOOR); k_set_tile(room, 0u, 5u, T_FLOOR); }
    else if (dir == 2u) { k_set_tile(room, 7u, 4u, T_FLOOR); k_set_tile(room, 7u, 5u, T_FLOOR); }
    else if (dir == 3u) { k_set_tile(room, 3u, 0u, T_FLOOR); k_set_tile(room, 4u, 0u, T_FLOOR); }
    else                { k_set_tile(room, 3u, 9u, T_FLOOR); k_set_tile(room, 4u, 9u, T_FLOOR); }
}

static uint8_t open_chest_slot(uint8_t cidx, uint8_t r, uint8_t c) {
    g_fl->items[cidx].item_id &= (uint8_t)(~CHEST_CLOSED_BIT);
    k_vfx_add(VFX_SPARKLE, (int8_t)(c * 8u + 4u), (int8_t)(r * 8u + 4u), 6u, 0u, NULL);
    g_cn->vfx_frames = 5u;
    k_beep(60u, 5u);
    return DUN_RET_TURN_DONE;
}

static void refresh_warnings(void) {
    CnState *s = g_cn;
    uint8_t flg = 0u;
    uint8_t sec = (uint8_t)(g_fl->room_exits[s->p_room - 1u] >> 4);
    int8_t nr = (int8_t)s->p_row + F_DR[s->p_facing & 3u];
    int8_t nc = (int8_t)s->p_col + F_DC[s->p_facing & 3u];

    if ((sec & 1u) && s->p_row <= 1u && s->p_col >= 3u && s->p_col <= 6u) flg |= WARN_SECRET;
    if ((sec & 4u) && s->p_row >= 6u && s->p_col >= 3u && s->p_col <= 6u) flg |= WARN_SECRET;
    if ((sec & 8u) && s->p_col <= 1u && s->p_row >= 2u && s->p_row <= 5u) flg |= WARN_SECRET;
    if ((sec & 2u) && s->p_col >= 8u && s->p_row >= 2u && s->p_row <= 5u) flg |= WARN_SECRET;

    if (nr >= 0 && nr < 8 && nc >= 0 && nc < 10) {
        if (k_get_tile(s->p_room, (uint8_t)nr, (uint8_t)nc) == T_CRACK) flg |= WARN_CRACK;
    }
    s->warning_flags = flg;
}

static void spawn_exit_door_now(void) {
    uint8_t er = g_fl->exit_room ? g_fl->exit_room : 1u;
    k_set_tile(er, 2u, 4u, T_EXIT_DOOR);
    set_hud_msg("EXIT", 4u);
}

static uint8_t try_unlock_cage(uint8_t r, uint8_t c) {
    CnState *s = g_cn;
    uint8_t i, found = 0xFFu;
    for (i = 0u; i < 8u; i++) {
        if (s->inventory[i] == IT_KEY) { found = i; break; }
    }
    if (found == 0xFFu && s->keys == 0u) {
        set_hud_msg("KEY?", 3u);
        k_beep(170u, 6u);
        return DUN_RET_NONE;
    }
    if (found != 0xFFu) s->inventory[found] = IT_NONE;
    if (s->keys) s->keys--;

    k_set_tile(s->p_room, r, c, T_FLOOR);
    k_vfx_add(VFX_SPARKLE, (int8_t)(c * 8u + 4u), (int8_t)(r * 8u + 4u), 8u, 0u, NULL);
    k_vfx_add(VFX_FLOAT_TEXT, (int8_t)(c * 8u), (int8_t)(r * 8u), 8u, 0u, "FREE");
    s->vfx_frames = 8u;
    k_beep(45u, 8u);
    if (s->quest_type == Q_FAIRY) {
        if (s->quest_prog < 99u) s->quest_prog++;
        if (!s->quest_complete && s->quest_prog >= s->quest_target) {
            s->quest_complete = 1u;
            spawn_exit_door_now();
        }
    }
    return DUN_RET_TURN_DONE;
}

static uint8_t try_pickup_or_gold(uint8_t idx) {
    CnState *s = g_cn;
    CnFloorItem *it = &g_fl->items[idx];
    uint8_t iid = (uint8_t)(it->item_id & 0x7Fu);
    if (iid == IT_GOLD) {
        uint8_t amt = it->amount ? it->amount : 1u;
        char txt[4];
        if ((uint16_t)s->gold + amt > 99u) s->gold = 99u;
        else s->gold = (uint8_t)(s->gold + amt);
        txt[0] = '+'; k_u8_to_str(amt, &txt[1]);
        k_vfx_add(VFX_FLOAT_TEXT, (int8_t)(s->p_col * 8u), (int8_t)(s->p_row * 8u), 8u, 0u, txt);
        s->vfx_frames = 6u;
        k_beep(55u, 5u);
        it->room = 0u; it->item_id = 0u;
        if (s->quest_type == Q_GOLD) {
            s->quest_prog = s->gold;
            if (!s->quest_complete && s->quest_prog >= s->quest_target) {
                s->quest_complete = 1u;
                spawn_exit_door_now();
            }
        }
        return DUN_RET_TURN_DONE;
    }
    {
        uint8_t slot;
        for (slot = 0u; slot < 8u; slot++) {
            if (s->inventory[slot] == IT_NONE) {
                s->inventory[slot] = iid;
                s->pickup_item = iid;
                s->pickup_amount = 1u;
                s->pickup_is_gold = 0u;
                it->room = 0u; it->item_id = 0u;
                if (iid == IT_KEY) s->keys++;
                return DUN_RET_PICKUP;
            }
        }
        set_hud_msg("FULL", 3u);
        k_beep(160u, 5u);
    }
    return DUN_RET_NONE;
}

static uint8_t enter_neighbor_room(uint8_t dir, uint8_t nr, uint8_t nc) {
    CnState *s = g_cn;
    uint8_t pos = g_fl->room_pos[s->p_room - 1u];
    int8_t gr = (int8_t)(pos >> 4) + G_DR[dir];
    int8_t gc = (int8_t)(pos & 0x0Fu) + G_DC[dir];
    uint8_t dst;
    if (gr < 0 || gr >= 4 || gc < 0 || gc >= 4) return DUN_RET_NONE;
    dst = g_fl->grid[(uint8_t)gr * 4u + (uint8_t)gc];
    if (dst == 0u) return DUN_RET_NONE;

    s->p_room = dst; s->p_row = nr; s->p_col = nc; s->wipe_dir = dir;
    g_fl->visited_mask |= (uint16_t)(1u << (dst - 1u));
    memset(g_fl->fog_vis, 0, 10u);
    k_reveal_3x3(nr, nc);
    refresh_warnings();
    k_beep(75u, 3u);
    return DUN_RET_ROOM_MOVED;
}

uint8_t OV_ENTRY_FN(uint8_t cmd) {
    CnState *s = g_cn;
    uint8_t i, has_mon = 0u;
    (void)cmd;
    for (i = 0u; i < 12u; i++) {
        const CnMonster *m = &s->mons[i];
        if (m->cid && m->room == s->p_room && !(m->flags & MFLAG_MIMIC_HIDDEN)) {
            has_mon = 1u;
            break;
        }
    }
    while (!s->exit_req) {
        uint8_t p = k_poll();

        if (p & KEY_START) return DUN_RET_OPEN_PAUSE;
        if (p & KEY_B)     return DUN_RET_OPEN_ITEMS;
        if (p & KEY_SEL)   { k_beep(100u, 2u); return DUN_RET_TURN_DONE; }

        if (p & KEY_A) {
            uint8_t cur_t = k_get_tile(s->p_room, s->p_row, s->p_col);
            uint8_t fi = find_item_at(s->p_room, s->p_row, s->p_col);
            int8_t fr = (int8_t)s->p_row + F_DR[s->p_facing & 3u];
            int8_t fc = (int8_t)s->p_col + F_DC[s->p_facing & 3u];
            if (cur_t == T_EXIT_DOOR && s->quest_complete) return DUN_RET_QUEST_CLEAR;
            if (cur_t == T_STAIRS) return DUN_RET_NEXT_FLOOR;
            if (cur_t == T_WARP && g_fl->warp_room_a && g_fl->warp_room_b) {
                uint8_t dest = (s->p_room == g_fl->warp_room_a) ? g_fl->warp_room_b : g_fl->warp_room_a;
                s->p_room = dest; s->p_row = 5u;
                s->p_col = (dest == g_fl->warp_room_a) ? 7u : 2u;
                g_fl->visited_mask |= (uint16_t)(1u << (dest - 1u));
                memset(g_fl->fog_vis, 0, 10u);
                k_reveal_3x3(s->p_row, s->p_col);
                k_vfx_add(VFX_SPARKLE, (int8_t)(s->p_col * 8u + 4u), (int8_t)(s->p_row * 8u + 4u), 8u, 0u, NULL);
                s->vfx_frames = 6u;
                k_beep(45u, 8u);
                refresh_warnings();
                return DUN_RET_ROOM_MOVED;
            }
            if (fi != 0xFFu && (g_fl->items[fi].item_id & CHEST_CLOSED_BIT) == 0u) {
                return try_pickup_or_gold(fi);
            }
            if (fr >= 0 && fr < 8 && fc >= 0 && fc < 10) {
                uint8_t mslot = k_find_mon_at(s->p_room, (uint8_t)fr, (uint8_t)fc);
                uint8_t cidx;
                if (mslot != 0xFFu) { s->pending_slot = mslot; return DUN_RET_ATTACK; }
                cidx = find_item_at(s->p_room, (uint8_t)fr, (uint8_t)fc);
                if (cidx != 0xFFu && (g_fl->items[cidx].item_id & CHEST_CLOSED_BIT)) {
                    return open_chest_slot(cidx, (uint8_t)fr, (uint8_t)fc);
                }
                if (k_get_tile(s->p_room, (uint8_t)fr, (uint8_t)fc) == T_FAIRY_CAGE) {
                    return try_unlock_cage((uint8_t)fr, (uint8_t)fc);
                }
            }
            return DUN_RET_NONE;
        }

        if (p & KEY_DIRS) {
            uint8_t face = (p & KEY_LEFT) ? FACE_LEFT : ((p & KEY_RIGHT) ? FACE_RIGHT : ((p & KEY_UP) ? FACE_UP : FACE_DOWN));
            int8_t nr = (int8_t)s->p_row + F_DR[face];
            int8_t nc = (int8_t)s->p_col + F_DC[face];
            uint8_t tid, mslot, cidx;
            s->p_facing = face;

            if (nr < 0)   return enter_neighbor_room(0u, 7u, s->p_col);
            if (nr >= 8)  return enter_neighbor_room(2u, 0u, s->p_col);
            if (nc < 0)   return enter_neighbor_room(3u, s->p_row, 9u);
            if (nc >= 10) return enter_neighbor_room(1u, s->p_row, 0u);

            {
                uint8_t sec = (uint8_t)(g_fl->room_exits[s->p_room - 1u] >> 4);
                uint8_t sdir = 0xFFu;
                if (nr == 0 && (nc == 4 || nc == 5) && (sec & 1u)) sdir = 0u;
                else if (nr == 7 && (nc == 4 || nc == 5) && (sec & 4u)) sdir = 2u;
                else if (nc == 0 && (nr == 3 || nr == 4) && (sec & 8u)) sdir = 3u;
                else if (nc == 9 && (nr == 3 || nr == 4) && (sec & 2u)) sdir = 1u;
                if (sdir != 0xFFu) {
                    uint8_t pos = g_fl->room_pos[s->p_room - 1u];
                    uint8_t nb = g_fl->grid[(uint8_t)(((pos >> 4) + G_DR[sdir]) * 4 + ((pos & 0x0Fu) + G_DC[sdir]))];
                    open_doorway(s->p_room, sdir);
                    g_fl->room_exits[s->p_room - 1u] = (uint8_t)((g_fl->room_exits[s->p_room - 1u] | (1u << sdir)) & ~(0x10u << sdir));
                    if (nb) {
                        open_doorway(nb, G_OPP[sdir]);
                        g_fl->room_exits[nb - 1u] = (uint8_t)((g_fl->room_exits[nb - 1u] | (1u << G_OPP[sdir])) & ~(0x10u << G_OPP[sdir]));
                    }
                    k_vfx_add(VFX_SPARKLE, (int8_t)(nc * 8 + 4), (int8_t)(nr * 8 + 4), 8u, 0u, NULL);
                    s->vfx_frames = 6u;
                    k_beep(50u, 8u);
                    refresh_warnings();
                    return DUN_RET_TURN_DONE;
                }
            }

            mslot = k_find_mon_at(s->p_room, (uint8_t)nr, (uint8_t)nc);
            if (mslot != 0xFFu) { s->pending_slot = mslot; return DUN_RET_ATTACK; }

            cidx = find_item_at(s->p_room, (uint8_t)nr, (uint8_t)nc);
            if (cidx != 0xFFu && (g_fl->items[cidx].item_id & CHEST_CLOSED_BIT)) {
                return open_chest_slot(cidx, (uint8_t)nr, (uint8_t)nc);
            }

            tid = k_get_tile(s->p_room, (uint8_t)nr, (uint8_t)nc);
            if (tid == T_FAIRY_CAGE) return try_unlock_cage((uint8_t)nr, (uint8_t)nc);
            if (k_is_solid(tid)) { refresh_warnings(); return DUN_RET_NONE; }

            if (tid == T_CRACK) {
                if (s->crack_tap_dir != face || s->crack_tap_timer == 0u) {
                    s->crack_tap_dir = face; s->crack_tap_timer = 1u;
                    refresh_warnings();
                    k_beep(140u, 3u);
                    return DUN_RET_NONE;
                }
                s->crack_tap_timer = 0u;
                k_set_tile(s->p_room, (uint8_t)nr, (uint8_t)nc, T_HOLE);
                s->p_row = (uint8_t)nr; s->p_col = (uint8_t)nc;
                return DUN_RET_FELL_HOLE;
            }
            s->crack_tap_timer = 0u;

            s->p_row = (uint8_t)nr; s->p_col = (uint8_t)nc;
            k_reveal_3x3(s->p_row, s->p_col);
            refresh_warnings();

            if (tid == T_HOLE) return DUN_RET_FELL_HOLE;
            if (tid == T_LAVA) { set_hud_msg("LAVA", 5u); return DUN_RET_PLAYER_DIED; }

            cidx = find_item_at(s->p_room, s->p_row, s->p_col);
            if (cidx != 0xFFu && (g_fl->items[cidx].item_id & CHEST_CLOSED_BIT) == 0u) {
                uint8_t res = try_pickup_or_gold(cidx);
                if (res != DUN_RET_NONE) return res;
            }
            return DUN_RET_TURN_DONE;
        }

        if (s->auto_active) return DUN_RET_NONE;
        if (has_mon && (s->anim_tick & 7u) == 0u) return DUN_RET_NONE;
        k_delay_ms(22u);
    }
    return DUN_RET_NONE;
}
