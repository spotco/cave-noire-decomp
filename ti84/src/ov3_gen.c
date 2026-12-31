/*
 * Cave Noire TI-84 Plus / SE — Overlay 3: Procedural 4-Quest x 10-Level Floor Generator
 * (ti84/src/ov3_gen.c)
 *
 * Linked at 0xAF80..0xBFFF (<= 4,224 B, zero mutable globals).
 */

#include <string.h>
#include "cn_ti84.h"

#ifdef CN_NATIVE_BUILD
#define OV_ENTRY_FN ov3_entry
#else
#define OV_ENTRY_FN ov_entry
#endif

static const int8_t  G_DR[4]  = { -1,  0,  1,  0 };
static const int8_t  G_DC[4]  = {  0,  1,  0, -1 };
static const uint8_t G_OPP[4] = {  2u, 3u, 0u, 1u };

static const uint8_t CHEST_LOOT[16] = {
    IT_HEAL, IT_ANTIDOTE, IT_FIRE, IT_STAIRS, IT_BOULDER, IT_LUCK,
    IT_ATTACK, IT_DEFENSE, IT_CLOAK, IT_HEAL_PLUS, IT_FLIGHT,
    IT_LAMPLIT, IT_BLAZE, IT_HP_BOOST, IT_CHANGE, IT_SWD_1
};

static void add_floor_item(uint8_t room, uint8_t r, uint8_t c, uint8_t item_id, uint8_t amt) {
    uint8_t i;
    for (i = 0u; i < CN_MAX_FLOOR_ITEMS; i++) {
        if (g_fl->items[i].room == 0u) {
            g_fl->items[i].room = room;
            g_fl->items[i].rc = (uint8_t)((r << 4) | (c & 0x0Fu));
            g_fl->items[i].item_id = item_id;
            g_fl->items[i].amount = amt;
            return;
        }
    }
}

static void open_doorway(uint8_t room, uint8_t dir) {
    if (dir == 0u)      { k_set_tile(room, 0u, 4u, T_FLOOR); k_set_tile(room, 0u, 5u, T_FLOOR); }
    else if (dir == 2u) { k_set_tile(room, 7u, 4u, T_FLOOR); k_set_tile(room, 7u, 5u, T_FLOOR); }
    else if (dir == 3u) { k_set_tile(room, 3u, 0u, T_FLOOR); k_set_tile(room, 4u, 0u, T_FLOOR); }
    else                { k_set_tile(room, 3u, 9u, T_FLOOR); k_set_tile(room, 4u, 9u, T_FLOOR); }
}

static void decorate_room(uint8_t room, uint8_t style) {
    uint8_t r, c;
    for (r = 0u; r < 8u; r++) {
        for (c = 0u; c < 10u; c++) {
            uint8_t t = T_FLOOR;
            if ((r == 0u || r == 7u) && (c == 0u || c == 9u)) t = T_WALL_CORNER;
            else if (r == 0u || r == 7u) t = T_WALL_H;
            else if (c == 0u || c == 9u) t = T_WALL_V;
            else if (((r + c) & 3u) == 0u && k_rng(4u) == 0u) t = T_FLOOR_ALT;
            k_set_tile(room, r, c, t);
        }
    }

    if (style == 1u) {
        k_set_tile(room, 2u, 2u, T_PILLAR); k_set_tile(room, 2u, 7u, T_PILLAR);
        k_set_tile(room, 5u, 2u, T_PILLAR); k_set_tile(room, 5u, 7u, T_PILLAR);
    } else if (style == 2u) {
        for (r = 1u; r < 7u; r++) k_set_tile(room, r, 6u, (r == 3u || r == 4u) ? T_BRIDGE : T_LAVA);
    } else if (style == 3u) {
        k_set_tile(room, 2u, 3u, T_CRACK);
        k_set_tile(room, 5u, 6u, T_CRACK);
        k_set_tile(room, 2u, 6u, T_HOLE);
    } else if (style == 4u) {
        k_set_tile(room, 2u, 4u, T_WALL_BLOCK); k_set_tile(room, 2u, 5u, T_WALL_BLOCK);
        k_set_tile(room, 5u, 4u, T_WALL_BLOCK); k_set_tile(room, 5u, 5u, T_WALL_BLOCK);
    }
}

uint8_t OV_ENTRY_FN(uint8_t cmd) {
    CnState *s = g_cn;
    CnFloor *fl = g_fl;
    uint8_t target_rooms, i, tries, d;
    (void)cmd;

    memset(fl, 0, sizeof(CnFloor));
    fl->theme_id = (uint8_t)((s->quest_type - 1u) & 3u);
    k_cndata_read((uint16_t)(CND_OFF_THEMES + (uint16_t)fl->theme_id * 128u),
                  (uint8_t *)fl->tiles_gfx, 128u);

    target_rooms = (uint8_t)(5u + (s->quest_level >> 1));
    if (target_rooms > 10u) target_rooms = 10u;

    fl->grid[5] = 1u;
    fl->room_pos[0] = 0x11u;
    fl->room_count = 1u;

    for (tries = 0u; tries < 96u && fl->room_count < target_rooms; tries++) {
        uint8_t src = (uint8_t)(1u + k_rng(fl->room_count));
        uint8_t pos = fl->room_pos[src - 1u];
        uint8_t gr = (uint8_t)(pos >> 4), gc = (uint8_t)(pos & 0x0Fu);
        uint8_t dir = k_rng(4u);
        int8_t nr = (int8_t)gr + G_DR[dir];
        int8_t nc = (int8_t)gc + G_DC[dir];
        uint8_t gidx;
        if (nr < 0 || nr >= 4 || nc < 0 || nc >= 4) continue;
        gidx = (uint8_t)((uint8_t)nr * 4u + (uint8_t)nc);
        if (fl->grid[gidx] != 0u) continue;

        fl->room_count++;
        fl->grid[gidx] = fl->room_count;
        fl->room_pos[fl->room_count - 1u] = (uint8_t)(((uint8_t)nr << 4) | (uint8_t)nc);
        fl->room_exits[src - 1u] |= (uint8_t)(1u << dir);
        fl->room_exits[fl->room_count - 1u] |= (uint8_t)(1u << G_OPP[dir]);
    }

    for (i = 0u; i < fl->room_count; i++) {
        uint8_t pos = fl->room_pos[i];
        uint8_t gr = (uint8_t)(pos >> 4), gc = (uint8_t)(pos & 0x0Fu);
        for (d = 0u; d < 4u; d++) {
            int8_t nr = (int8_t)gr + G_DR[d];
            int8_t nc = (int8_t)gc + G_DC[d];
            uint8_t nb;
            if (nr < 0 || nr >= 4 || nc < 0 || nc >= 4) continue;
            nb = fl->grid[(uint8_t)nr * 4u + (uint8_t)nc];
            if (nb && (fl->room_exits[i] & (uint8_t)(1u << d)) == 0u && k_rng(3u) == 0u) {
                fl->room_exits[i] |= (uint8_t)(0x10u << d);
                fl->room_exits[nb - 1u] |= (uint8_t)(0x10u << G_OPP[d]);
            }
        }
    }

    for (i = 1u; i <= fl->room_count; i++) {
        uint8_t style = (i == 1u) ? 0u : (uint8_t)(k_rng(5u));
        decorate_room(i, style);
        for (d = 0u; d < 4u; d++) {
            if (fl->room_exits[i - 1u] & (uint8_t)(1u << d)) open_doorway(i, d);
        }
        if (i > 1u && (s->quest_level >= 3u || s->floor_num >= 2u) && k_rng(3u) == 0u) {
            fl->dark_mask |= (uint16_t)(1u << (i - 1u));
        }
    }

    fl->stairs_room = fl->room_count;
    k_set_tile(fl->stairs_room, 3u, 5u, T_STAIRS);
    fl->exit_room = (fl->room_count >= 3u) ? 2u : 1u;
    if (s->quest_complete) k_set_tile(fl->exit_room, 2u, 4u, T_EXIT_DOOR);

    if (fl->room_count >= 4u) {
        fl->warp_room_a = 2u;
        fl->warp_room_b = (uint8_t)(fl->room_count - 1u);
        k_set_tile(fl->warp_room_a, 5u, 7u, T_WARP);
        k_set_tile(fl->warp_room_b, 5u, 2u, T_WARP);
    }

    for (i = 1u; i <= fl->room_count; i++) {
        uint8_t ir = (uint8_t)(2u + k_rng(4u));
        uint8_t ic = (uint8_t)(2u + k_rng(5u));
        if (k_get_tile(i, ir, ic) > T_FLOOR_ALT) { ir = 3u; ic = 3u; }
        if (i == 1u && ir == 4u && ic == 4u) ic = 2u;

        if (s->quest_type == Q_GOLD && (i & 1u)) {
            uint8_t g_amt = (uint8_t)(1u + k_rng((uint8_t)(2u + (s->quest_level >> 1))));
            add_floor_item(i, ir, ic, IT_GOLD, g_amt);
        } else {
            uint8_t loot = CHEST_LOOT[k_rng(16u)];
            if (loot == IT_SWD_1) {
                uint8_t tier = (uint8_t)(s->quest_level / 3u);
                if (tier > 3u) tier = 3u;
                loot = k_rng(2u) ? (uint8_t)(IT_SWD_1 + tier) : (uint8_t)(IT_SHD_1 + tier);
            }
            add_floor_item(i, ir, ic, (uint8_t)(CHEST_CLOSED_BIT | loot), 1u);
        }
    }

    if (s->quest_type == Q_ORB) {
        uint8_t rm = (uint8_t)(2u + k_rng((uint8_t)(fl->room_count - 1u)));
        k_set_tile(rm, 4u, 7u, T_FLOOR);
        add_floor_item(rm, 4u, 7u, (uint8_t)(CHEST_CLOSED_BIT | IT_ORB), 1u);
        if (fl->room_count >= 6u) {
            k_set_tile(fl->room_count, 5u, 4u, T_FLOOR);
            add_floor_item(fl->room_count, 5u, 4u, IT_ORB, 1u);
        }
    } else if (s->quest_type == Q_FAIRY) {
        uint8_t c_rm = (uint8_t)(2u + k_rng((uint8_t)(fl->room_count - 1u)));
        k_set_tile(c_rm, 3u, 7u, T_FAIRY_CAGE);
        k_set_tile(1u, 2u, 2u, T_FLOOR);
        add_floor_item(1u, 2u, 2u, IT_KEY, 1u);
        if (fl->room_count >= 5u) {
            uint8_t c2 = (c_rm == fl->room_count) ? 2u : fl->room_count;
            k_set_tile(c2, 4u, 2u, T_FAIRY_CAGE);
            k_set_tile(2u, 5u, 5u, T_FLOOR);
            add_floor_item(2u, 5u, 5u, IT_KEY, 1u);
        }
    } else if (s->quest_type == Q_GOLD) {
        k_set_tile(1u, 2u, 7u, T_FLOOR);
        add_floor_item(1u, 2u, 7u, IT_GOLD, (uint8_t)(2u + (s->quest_level >> 1)));
    }

    s->p_room = 1u; s->p_row = 4u; s->p_col = 4u; s->p_facing = FACE_DOWN;
    s->warning_flags = 0u;
    fl->visited_mask = 1u;
    memset(fl->fog_vis, 0, 10u);
    k_reveal_3x3(4u, 4u);
    return 0u;
}
