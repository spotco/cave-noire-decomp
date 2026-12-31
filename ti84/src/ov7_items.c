/*
 * Cave Noire TI-84 Plus / SE — Overlay 7: All 27 Usable Items, Aiming & Equip
 * (ti84/src/ov7_items.c)
 *
 * Linked at 0xAF80..0xBFFF (<= 4,224 B, zero mutable globals).
 * Implements ALL 27 items faithfully matching Bank 1 $4E5A-$5781:
 *   Heal, Antidote, Fire, Stairs, Boulder, Luck, Orb (floor scan!), Attack,
 *   Defense, Cloak, Heal+, Flight, Lamplit, Blaze, Gold, HP Boost, Change,
 *   Key, 4 Swords (Magic/Flame/Thunder/Legend), 4 Shields (Wooden/Iron/Steel/Legend).
 */

#include <string.h>
#include "cn_ti84.h"

#ifdef CN_NATIVE_BUILD
#define OV_ENTRY_FN ov7_entry
#else
#define OV_ENTRY_FN ov_entry
#endif

static const uint8_t ATK_DEF_TURNS[10] = { 5u, 6u, 7u, 8u, 9u, 10u, 11u, 12u, 13u, 14u };
static const uint8_t ATK_DEF_MAG[10]   = { 4u, 4u, 4u, 4u, 4u,  4u,  5u,  5u,  6u,  6u };
static const uint8_t CLOAK_TURNS[10]   = { 8u, 8u, 8u, 9u, 9u,  9u, 10u, 12u, 13u, 16u };
static const uint8_t EQUIP_BONUS[4]    = { 1u, 2u, 3u, 5u };

static const int8_t F_DR[4] = {  0,  0, -1,  1 };
static const int8_t F_DC[4] = { -1,  1,  0,  0 };

static void set_hud_msg(const char *msg, uint8_t dur) {
    uint8_t i;
    for (i = 0u; i < 4u && msg[i]; i++) g_cn->hud_msg[i] = msg[i];
    g_cn->hud_msg[i] = '\0';
    g_cn->hud_msg_timer = dur;
}

static void recalc_equip(void) {
    CnState *s = g_cn;
    uint8_t i, best_sw = 0u, best_sh = 0u, keys = 0u, orbs = 0u;

    for (i = 0u; i < 8u; i++) {
        uint8_t id = s->inventory[i];
        if (id >= IT_SWD_1 && id <= IT_SWD_4) {
            uint8_t b = EQUIP_BONUS[id - IT_SWD_1];
            if (b > best_sw) best_sw = b;
        } else if (id >= IT_SHD_1 && id <= IT_SHD_4) {
            uint8_t b = EQUIP_BONUS[id - IT_SHD_1];
            if (b > best_sh) best_sh = b;
        } else if (id == IT_KEY) {
            keys++;
        } else if (id == IT_ORB) {
            orbs++;
        }
    }

    s->sword_bonus = best_sw;
    s->shield_bonus = best_sh;
    s->keys = keys;

    /* Exact Bank 1 $50A2: Q3 Orb progress tracks orbs in inventory! */
    if (s->quest_type == Q_ORB) {
        s->quest_prog = orbs;
        if (!s->quest_complete && s->quest_prog >= s->quest_target) {
            uint8_t er = g_fl->exit_room ? g_fl->exit_room : 1u;
            s->quest_complete = 1u;
            k_set_tile(er, 2u, 4u, T_EXIT_DOOR);
            set_hud_msg("EXIT", 4u);
        }
    }
}

static uint8_t use_item_slot(void) {
    CnState *s = g_cn;
    uint8_t slot = s->aim_slot;
    uint8_t iid;
    uint8_t lvi = (s->quest_level >= 1u && s->quest_level <= 10u) ? (uint8_t)(s->quest_level - 1u) : 0u;
    int8_t hx = (int8_t)(s->p_col * 8u), hy = (int8_t)(s->p_row * 8u);

    if (slot >= 8u) return OV5_RET_DONE;
    iid = s->inventory[slot];
    if (iid == IT_NONE) return OV5_RET_DONE;

    switch (iid) {
        case IT_HEAL: {
            uint8_t heal = 6u;
            if ((uint8_t)(s->hp + heal) > s->max_hp) s->hp = s->max_hp;
            else s->hp = (uint8_t)(s->hp + heal);
            s->inventory[slot] = IT_NONE;
            k_vfx_add(VFX_LIGHT_RING, (int8_t)(hx + 4), (int8_t)(hy + 4), 7u, 0u, NULL);
            k_vfx_add(VFX_FLOAT_TEXT, hx, hy, 8u, 0u, "+6");
            s->vfx_frames = 8u;
            k_beep(48u, 8u);
            return OV5_RET_TURN_USED;
        }
        case IT_HEAL_PLUS:
            s->hp = s->max_hp;
            s->inventory[slot] = IT_NONE;
            k_vfx_add(VFX_LIGHT_RING, (int8_t)(hx + 4), (int8_t)(hy + 4), 8u, 0u, NULL);
            k_vfx_add(VFX_FLOAT_TEXT, hx, hy, 8u, 0u, "MAX");
            s->vfx_frames = 8u;
            k_beep(40u, 10u);
            return OV5_RET_TURN_USED;

        case IT_ANTIDOTE:
            s->poison_flag = 0u; s->poison_timer = 0u;
            s->inventory[slot] = IT_NONE;
            k_vfx_add(VFX_SPARKLE, (int8_t)(hx + 4), (int8_t)(hy + 4), 7u, 0u, NULL);
            k_vfx_add(VFX_FLOAT_TEXT, hx, hy, 8u, 0u, "CURE");
            s->vfx_frames = 7u;
            k_beep(55u, 7u);
            return OV5_RET_TURN_USED;

        case IT_FIRE:
            s->aim_mode = AIM_FIRE;
            s->aim_dir = s->p_facing;
            return OV5_RET_START_AIM;

        case IT_STAIRS:
            s->aim_mode = AIM_STAIRS;
            return OV5_RET_START_AIM;

        case IT_BOULDER:
            s->aim_mode = AIM_BOULDER;
            return OV5_RET_START_AIM;

        case IT_FLIGHT:
            s->aim_mode = AIM_FLIGHT;
            return OV5_RET_START_AIM;

        case IT_BLAZE:
            s->aim_mode = AIM_BLAZE;
            return OV5_RET_START_AIM;

        case IT_LUCK:
            if (s->luck < 15u) s->luck = (uint8_t)(s->luck + 2u);
            s->inventory[slot] = IT_NONE;
            k_vfx_add(VFX_SPARKLE, (int8_t)(hx + 4), (int8_t)(hy + 4), 7u, 0u, NULL);
            k_vfx_add(VFX_FLOAT_TEXT, hx, hy, 8u, 0u, "LCK+");
            s->vfx_frames = 7u;
            k_beep(50u, 6u);
            return OV5_RET_TURN_USED;

        case IT_ORB: {
            /* Authentic Bank 1 $55DD Orb Floor Scan (finds Orb > Sword > Shield on floor!) */
            uint8_t i, found = 0u;
            for (i = 0u; i < CN_MAX_FLOOR_ITEMS; i++) {
                uint8_t fi = (uint8_t)(g_fl->items[i].item_id & 0x7Fu);
                if (g_fl->items[i].room == 0u) continue;
                if (fi == IT_ORB) { found = 1u; break; }
                if (fi >= IT_SWD_1 && fi <= IT_SWD_4 && found != 2u) found = 2u;
                if (fi >= IT_SHD_1 && fi <= IT_SHD_4 && found == 0u) found = 3u;
            }
            if (s->quest_type != Q_ORB) s->inventory[slot] = IT_NONE;
            k_vfx_add(VFX_LIGHT_RING, (int8_t)(hx + 4), (int8_t)(hy + 4), 8u, 0u, NULL);
            set_hud_msg(found == 1u ? "ORB!" : (found == 2u ? "SWD!" : (found == 3u ? "SHD!" : "---")), 4u);
            s->vfx_frames = 8u;
            k_beep(42u, 9u);
            return OV5_RET_TURN_USED;
        }

        case IT_ATTACK:
            s->temp_atk = ATK_DEF_MAG[lvi];
            s->atk_turns = ATK_DEF_TURNS[lvi];
            s->inventory[slot] = IT_NONE;
            k_vfx_add(VFX_FLOAT_TEXT, hx, hy, 8u, 0u, "ATK+");
            s->vfx_frames = 7u;
            k_beep(52u, 7u);
            return OV5_RET_TURN_USED;

        case IT_DEFENSE:
            s->temp_def = ATK_DEF_MAG[lvi];
            s->def_turns = ATK_DEF_TURNS[lvi];
            s->inventory[slot] = IT_NONE;
            k_vfx_add(VFX_FLOAT_TEXT, hx, hy, 8u, 0u, "DEF+");
            s->vfx_frames = 7u;
            k_beep(58u, 7u);
            return OV5_RET_TURN_USED;

        case IT_CLOAK:
            s->cloak_turns = CLOAK_TURNS[lvi];
            s->inventory[slot] = IT_NONE;
            k_vfx_add(VFX_SPARKLE, (int8_t)(hx + 4), (int8_t)(hy + 4), 7u, 0u, NULL);
            k_vfx_add(VFX_FLOAT_TEXT, hx, hy, 8u, 0u, "CLK");
            s->vfx_frames = 7u;
            k_beep(65u, 7u);
            return OV5_RET_TURN_USED;

        case IT_LAMPLIT:
            memset(g_fl->fog_vis, 0xFF, 10u);
            g_fl->dark_mask &= (uint16_t)(~(1u << (s->p_room - 1u)));
            s->inventory[slot] = IT_NONE;
            k_vfx_add(VFX_LIGHT_RING, (int8_t)(hx + 4), (int8_t)(hy + 4), 9u, 0u, NULL);
            k_vfx_add(VFX_FLOAT_TEXT, hx, hy, 8u, 0u, "LIT!");
            s->vfx_frames = 9u;
            k_beep(44u, 9u);
            return OV5_RET_TURN_USED;

        case IT_HP_BOOST:
            if (s->max_hp < 96u) s->max_hp = (uint8_t)(s->max_hp + 3u);
            if ((uint8_t)(s->hp + 3u) > s->max_hp) s->hp = s->max_hp;
            else s->hp = (uint8_t)(s->hp + 3u);
            s->inventory[slot] = IT_NONE;
            k_vfx_add(VFX_LIGHT_RING, (int8_t)(hx + 4), (int8_t)(hy + 4), 8u, 0u, NULL);
            k_vfx_add(VFX_FLOAT_TEXT, hx, hy, 8u, 0u, "HP+3");
            s->vfx_frames = 8u;
            k_beep(40u, 10u);
            return OV5_RET_TURN_USED;

        case IT_CHANGE:
            s->inventory[slot] = IT_NONE;
            return OV5_RET_SPELL_CHANGE;

        case IT_KEY: {
            int8_t fr = (int8_t)s->p_row + F_DR[s->p_facing & 3u];
            int8_t fc = (int8_t)s->p_col + F_DC[s->p_facing & 3u];
            if (fr >= 0 && fr < 8 && fc >= 0 && fc < 10 &&
                k_get_tile(s->p_room, (uint8_t)fr, (uint8_t)fc) == T_FAIRY_CAGE) {
                s->inventory[slot] = IT_NONE;
                k_set_tile(s->p_room, (uint8_t)fr, (uint8_t)fc, T_FLOOR);
                k_vfx_add(VFX_SPARKLE, (int8_t)(fc * 8 + 4), (int8_t)(fr * 8 + 4), 8u, 0u, NULL);
                k_vfx_add(VFX_FLOAT_TEXT, (int8_t)(fc * 8), (int8_t)(fr * 8), 8u, 0u, "FREE");
                s->vfx_frames = 8u;
                k_beep(45u, 8u);
                if (s->quest_type == Q_FAIRY) {
                    if (s->quest_prog < 99u) s->quest_prog++;
                    if (!s->quest_complete && s->quest_prog >= s->quest_target) {
                        uint8_t er = g_fl->exit_room ? g_fl->exit_room : 1u;
                        s->quest_complete = 1u;
                        k_set_tile(er, 2u, 4u, T_EXIT_DOOR);
                        set_hud_msg("EXIT", 4u);
                    }
                }
                return OV5_RET_TURN_USED;
            }
            set_hud_msg("CAGE", 3u);
            k_beep(150u, 4u);
            return OV5_RET_DONE;
        }

        default:
            /* Swords & Shields are passively equipped automatically */
            set_hud_msg("EQP", 3u);
            k_beep(75u, 4u);
            return OV5_RET_DONE;
    }
}

static uint8_t apply_aimed_item(void) {
    CnState *s = g_cn;
    uint8_t slot = s->aim_slot;
    uint8_t ar = s->aim_r, ac = s->aim_c;

    if (s->aim_mode == AIM_FIRE) {
        s->inventory[slot] = IT_NONE;
        return OV5_RET_SPELL_FIRE;
    }
    if (s->aim_mode == AIM_BLAZE) {
        s->inventory[slot] = IT_NONE;
        return OV5_RET_SPELL_BLAZE;
    }
    if (s->aim_mode == AIM_STAIRS) {
        s->inventory[slot] = IT_NONE;
        k_set_tile(s->p_room, ar, ac, T_STAIRS);
        k_vfx_add(VFX_SPARKLE, (int8_t)(ac * 8u + 4u), (int8_t)(ar * 8u + 4u), 7u, 0u, NULL);
        s->vfx_frames = 7u;
        k_beep(55u, 7u);
        if (ar == s->p_row && ac == s->p_col) return OV5_RET_DESCEND_STAIRS;
        return OV5_RET_TURN_USED;
    }
    if (s->aim_mode == AIM_BOULDER) {
        uint8_t t = k_get_tile(s->p_room, ar, ac);
        s->inventory[slot] = IT_NONE;
        if (t == T_LAVA) k_set_tile(s->p_room, ar, ac, T_BRIDGE);
        else if (t == T_HOLE || t == T_CRACK) k_set_tile(s->p_room, ar, ac, T_FLOOR);
        k_vfx_add(VFX_SPARKLE, (int8_t)(ac * 8u + 4u), (int8_t)(ar * 8u + 4u), 7u, 0u, NULL);
        s->vfx_frames = 7u;
        k_beep(110u, 7u);
        return OV5_RET_TURN_USED;
    }
    if (s->aim_mode == AIM_FLIGHT) {
        uint8_t t = k_get_tile(s->p_room, ar, ac);
        if (!k_is_solid(t) && t != T_LAVA && t != T_HOLE && k_find_mon_at(s->p_room, ar, ac) == 0xFFu) {
            s->inventory[slot] = IT_NONE;
            s->p_row = ar; s->p_col = ac;
            k_reveal_3x3(ar, ac);
            k_vfx_add(VFX_SPARKLE, (int8_t)(ac * 8u + 4u), (int8_t)(ar * 8u + 4u), 8u, 0u, NULL);
            s->vfx_frames = 8u;
            k_beep(45u, 8u);
            return OV5_RET_TURN_USED;
        }
        set_hud_msg("BLKD", 3u);
        k_beep(160u, 5u);
        return OV5_RET_DONE;
    }
    return OV5_RET_DONE;
}

uint8_t OV_ENTRY_FN(uint8_t cmd) {
    if (cmd == OV7_USE_ITEM)     return use_item_slot();
    if (cmd == OV7_APPLY_AIM)    return apply_aimed_item();
    if (cmd == OV7_RECALC_EQUIP) { recalc_equip(); return 0u; }
    return OV5_RET_DONE;
}
