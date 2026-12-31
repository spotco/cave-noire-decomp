/*
 * Cave Noire TI-84 Plus / SE — Overlay 4: All 26 Monsters, Combat, AI & Spells
 * (ti84/src/ov4_combat.c)
 *
 * Linked at 0xAF80..0xBFFF (<= 4,224 B, zero mutable globals).
 * Implements:
 *   - All 26 monster classes (cid 2..27) with true 1x1, 2x1, 1x2, 2x2 footprints
 *   - Authentic Bank 2 stat records & 7x16 combat/poison tables streamed from CNDATA
 *   - Full combat animations: diagonal sword slash, floating damage/MISS/PSN numbers,
 *     flashing monster attack reticule + LCD screen shake, hurt blink, death dissolve
 *     sparkles, monster drops, Mimic chest disguise, Boulrock stationary, Gas passive,
 *     Fire bolt burst, Blaze 2x2 explosion, and Change morph spell!
 */

#include <string.h>
#include "cn_ti84.h"

#ifdef CN_NATIVE_BUILD
#define OV_ENTRY_FN ov5_entry
#else
#define OV_ENTRY_FN ov_entry
#endif

static const int8_t F_DR[4] = {  0,  0, -1,  1 };
static const int8_t F_DC[4] = { -1,  1,  0,  0 };

/* Tiered monster class pools spanning all 26 Cave Noire monsters (cid 2..27) */
static const uint8_t TIER_MONS[4][8] = {
    /* Tier 0 (L1-2) */ {  2u,  3u,  4u,  6u,  7u,  8u,  9u, 25u },
    /* Tier 1 (L3-4) */ {  3u,  8u,  9u, 10u, 11u, 13u, 18u, 19u },
    /* Tier 2 (L5-7) */ { 11u, 12u, 13u, 18u, 20u, 21u, 22u, 26u },
    /* Tier 3 (L8-10)*/ {  5u, 14u, 15u, 16u, 17u, 23u, 24u, 27u }
};

static const uint8_t FIRE_DMG[10] = { 12u, 12u, 12u, 12u, 12u, 13u, 13u, 13u, 13u, 15u };

static uint8_t footprint_free(uint8_t ignore, uint8_t room, uint8_t r, uint8_t c, uint8_t w, uint8_t h) {
    uint8_t dr, dc;
    if ((uint8_t)(r + h) > 7u || (uint8_t)(c + w) > 9u || r < 1u || c < 1u) return 0u;
    for (dr = 0u; dr < h; dr++) {
        for (dc = 0u; dc < w; dc++) {
            uint8_t cr = (uint8_t)(r + dr), cc = (uint8_t)(c + dc);
            uint8_t t = k_get_tile(room, cr, cc);
            uint8_t occ;
            if (t != T_FLOOR && t != T_FLOOR_ALT && t != T_BRIDGE) return 0u;
            if (room == g_cn->p_room && cr == g_cn->p_row && cc == g_cn->p_col) return 0u;
            occ = k_find_mon_at(room, cr, cc);
            if (occ != 0xFFu && occ != ignore) return 0u;
        }
    }
    return 1u;
}

static void init_monster(uint8_t slot, uint8_t cid, uint8_t room, uint8_t r, uint8_t c) {
    CnMonster *m = &g_cn->mons[slot];
    CnMonMeta meta;
    k_cndata_read((uint16_t)(CND_OFF_MON_META + (uint16_t)(cid - 2u) * 16u), (uint8_t *)&meta, 16u);
    memset(m, 0, sizeof(CnMonster));
    m->cid = cid;
    m->room = room;
    m->r = r;
    m->c = c;
    m->hp = meta.hp ? meta.hp : 4u;
    m->max_hp = m->hp;
    m->atk = meta.atk ? meta.atk : 3u;
    m->def = meta.def;
    m->tbl = (meta.tbl < 7u) ? meta.tbl : 0u;
    m->w = meta.w_cells;
    m->h = meta.h_cells;
    if (cid == 25u) m->flags |= MFLAG_MIMIC_HIDDEN;
    if (cid == 23u) m->flags |= MFLAG_PASSIVE;
    if (cid == 4u)  m->flags |= MFLAG_BOULROCK;
    /* Periodic item drop (large 2x2 monsters always drop!) */
    g_cn->spawn_counter++;
    if ((g_cn->spawn_counter & 3u) == 0u || (m->w == 2u && m->h == 2u)) {
        static const uint8_t DROPS[4] = { IT_HEAL, IT_GOLD, IT_FIRE, IT_ANTIDOTE };
        m->drop_item = DROPS[k_rng(4u)];
    }
}

static void spawn_floor(void) {
    CnState *s = g_cn;
    uint8_t tier = (uint8_t)((s->quest_level + s->floor_num - 2u) / 3u);
    uint8_t slot = 0u, rm, tries;
    if (tier > 3u) tier = 3u;
    memset(s->mons, 0, sizeof(s->mons));

    /* Guarantee 1 starter monster in room 1 (away from player) on Q1 Monster so action starts fast! */
    if (s->quest_type == Q_MONSTER && footprint_free(0xFFu, 1u, 2u, 6u, 1u, 1u)) {
        init_monster(slot++, TIER_MONS[tier][0], 1u, 2u, 6u);
    }

    for (rm = 2u; rm <= g_fl->room_count && slot < 12u; rm++) {
        uint8_t per_rm = (uint8_t)(1u + (k_rng(2u)));
        uint8_t k;
        for (k = 0u; k < per_rm && slot < 12u; k++) {
            uint8_t cid = TIER_MONS[tier][k_rng(8u)];
            CnMonMeta meta;
            k_cndata_read((uint16_t)(CND_OFF_MON_META + (uint16_t)(cid - 2u) * 16u), (uint8_t *)&meta, 16u);
            for (tries = 0u; tries < 10u; tries++) {
                uint8_t r = (uint8_t)(1u + k_rng((uint8_t)(7u - meta.h_cells)));
                uint8_t c = (uint8_t)(1u + k_rng((uint8_t)(9u - meta.w_cells)));
                if (footprint_free(0xFFu, rm, r, c, meta.w_cells, meta.h_cells)) {
                    init_monster(slot++, cid, rm, r, c);
                    break;
                }
            }
        }
    }
}

/* Authentic Konami Bank 2 $5C8A-$5CE9 combat formula (modes 0..3, scale / 31)! */
static uint8_t roll_combat_damage(uint8_t tbl, uint8_t atk, uint8_t def, uint8_t def_hp, uint8_t *poisoned) {
    uint8_t entry, mode, scale, roll;
    *poisoned = 0u;
    roll = k_rng(16u);
    k_cndata_read((uint16_t)(CND_OFF_COMBAT_TABLES + (uint16_t)(tbl % 7u) * 16u + roll), &entry, 1u);
    mode = (uint8_t)((entry >> 5) & 7u);
    scale = (uint8_t)(entry & 0x1Fu);
    if (mode == 0u) {
        return (uint8_t)(((uint16_t)def_hp * (uint16_t)scale) / 31u);
    }
    if (mode == 1u) {
        uint16_t a2;
        uint8_t base;
        if (def >= 99u) return 0u;
        a2 = (uint16_t)atk << 1;
        base = (a2 < (uint16_t)def) ? 1u : (uint8_t)(a2 - (uint16_t)def);
        return (uint8_t)(((uint16_t)base * (uint16_t)scale) / 31u);
    }
    if (mode == 2u) {
        return scale;
    }
    if (mode == 3u) {
        *poisoned = 1u;
        return 1u;
    }
    return 0u;
}

static void drop_monster_loot(const CnMonster *m) {
    uint8_t i;
    if (m->drop_item == 0u) return;
    for (i = 0u; i < CN_MAX_FLOOR_ITEMS; i++) {
        if (g_fl->items[i].room == 0u) {
            g_fl->items[i].room = m->room;
            g_fl->items[i].rc = (uint8_t)((m->r << 4) | (m->c & 0x0Fu));
            g_fl->items[i].item_id = m->drop_item;
            g_fl->items[i].amount = (m->drop_item == IT_GOLD) ? 2u : 1u;
            return;
        }
    }
}

static void damage_monster(uint8_t slot, uint8_t dmg, uint8_t slash_fx) {
    CnState *s = g_cn;
    CnMonster *m = &s->mons[slot];
    int8_t mx = (int8_t)(m->c * 8u);
    int8_t my = (int8_t)(m->r * 8u);
    char txt[4];

    m->flags &= (uint8_t)(~MFLAG_MIMIC_HIDDEN);
    m->flags |= MFLAG_AWAKENED;

    if (slash_fx) {
        k_vfx_add(VFX_SLASH, mx, my, 5u, (uint8_t)(s->anim_tick & 1u), NULL);
    }

    if (dmg == 0u) {
        k_vfx_add(VFX_FLOAT_TEXT, mx, my, 8u, 0u, "MIS");
        k_beep(150u, 3u);
        s->vfx_frames = 7u;
        return;
    }

    txt[0] = '-';
    k_u8_to_str(dmg, &txt[1]);
    k_vfx_add(VFX_FLOAT_TEXT, mx, my, 8u, 0u, txt);
    m->flags |= MFLAG_HURT_FLASH;
    k_beep(55u, 6u);

    if (m->hp <= dmg) {
        /* Monster defeated! Dissolve sparkles + drop + Q1 quest progress! */
        s->last_killed_cid = m->cid;
        k_vfx_add(VFX_SPARKLE, (int8_t)(mx + (int8_t)(m->w * 4u)), (int8_t)(my + (int8_t)(m->h * 4u)), 8u, 0u, NULL);
        drop_monster_loot(m);
        m->cid = 0u;
        k_beep(38u, 9u);
        if (s->quest_type == Q_MONSTER) {
            if (s->quest_prog < 99u) s->quest_prog++;
            if (!s->quest_complete && s->quest_prog >= s->quest_target) {
                uint8_t er = g_fl->exit_room ? g_fl->exit_room : 1u;
                s->quest_complete = 1u;
                k_set_tile(er, 2u, 4u, T_EXIT_DOOR);
                s->hud_msg[0] = 'E'; s->hud_msg[1] = 'X'; s->hud_msg[2] = 'I';
                s->hud_msg[3] = 'T'; s->hud_msg[4] = '\0';
                s->hud_msg_timer = 5u;
            }
        }
    } else {
        m->hp = (uint8_t)(m->hp - dmg);
    }
    s->vfx_frames = 8u;
}

static void player_attack(void) {
    CnState *s = g_cn;
    uint8_t slot = s->pending_slot;
    uint8_t eff_atk, dmg, psn;
    if (slot >= 12u || s->mons[slot].cid == 0u) return;
    eff_atk = (uint8_t)(s->base_atk + s->sword_bonus + s->temp_atk);
    dmg = roll_combat_damage((s->hp < 3u) ? 1u : 0u, eff_atk, s->mons[slot].def, s->mons[slot].hp, &psn);
    damage_monster(slot, dmg, 1u);
}

static uint8_t is_adjacent_to_player(const CnMonster *m) {
    uint8_t dr, dc;
    for (dr = 0u; dr < m->h; dr++) {
        for (dc = 0u; dc < m->w; dc++) {
            int8_t d1 = (int8_t)(m->r + dr) - (int8_t)g_cn->p_row;
            int8_t d2 = (int8_t)(m->c + dc) - (int8_t)g_cn->p_col;
            if (d1 < 0) d1 = (int8_t)(-d1);
            if (d2 < 0) d2 = (int8_t)(-d2);
            if ((d1 + d2) == 1) return 1u;
        }
    }
    return 0u;
}

static void monster_turn(void) {
    CnState *s = g_cn;
    uint8_t i;
    if (s->cloak_turns) return; /* Cloaked hero is invisible to monsters! */

    for (i = 0u; i < 12u && s->hp > 0u; i++) {
        CnMonster *m = &s->mons[i];
        if (m->cid == 0u || m->room != s->p_room) continue;
        if (m->flags & MFLAG_PASSIVE) continue;

        if (is_adjacent_to_player(m)) {
            if (m->flags & MFLAG_MIMIC_HIDDEN) {
                /* Mimic springs ambush! */
                m->flags &= (uint8_t)(~MFLAG_MIMIC_HIDDEN);
                k_vfx_add(VFX_SPARKLE, (int8_t)(m->c * 8u + 4u), (int8_t)(m->r * 8u + 4u), 6u, 0u, NULL);
                k_beep(120u, 5u);
            }
            {
                uint8_t eff_def = (uint8_t)(s->base_def + s->shield_bonus + s->temp_def);
                uint8_t psn = 0u;
                uint8_t dmg = roll_combat_damage(m->tbl, m->atk, eff_def, s->hp, &psn);
                int8_t hx = (int8_t)(s->p_col * 8u), hy = (int8_t)(s->p_row * 8u);
                k_vfx_add(VFX_RETICULE, hx, hy, 6u, 0u, NULL);
                if (dmg > 0u) {
                    char txt[4];
                    txt[0] = '-'; k_u8_to_str(dmg, &txt[1]);
                    k_vfx_add(VFX_FLOAT_TEXT, hx, hy, 8u, 0u, psn ? "PSN" : txt);
                    s->shake_timer = 5u;
                    if (s->hp <= dmg) s->hp = 0u;
                    else s->hp = (uint8_t)(s->hp - dmg);
                    if (psn) s->poison_flag = 1u;
                    k_beep(140u, 8u);
                } else {
                    k_vfx_add(VFX_FLOAT_TEXT, hx, hy, 7u, 0u, "MIS");
                    k_beep(95u, 3u);
                }
                s->vfx_frames = 8u;
            }
        } else if ((m->flags & (MFLAG_MIMIC_HIDDEN | MFLAG_BOULROCK)) == 0u) {
            /* Chase player along primary or secondary axis */
            int8_t dr = (int8_t)s->p_row - (int8_t)m->r;
            int8_t dc = (int8_t)s->p_col - (int8_t)m->c;
            int8_t sr = (dr > 0) ? 1 : ((dr < 0) ? -1 : 0);
            int8_t sc = (dc > 0) ? 1 : ((dc < 0) ? -1 : 0);
            int8_t adr = (dr < 0) ? (int8_t)(-dr) : dr;
            int8_t adc = (dc < 0) ? (int8_t)(-dc) : dc;
            if (adr >= adc) {
                if (sr && footprint_free(i, m->room, (uint8_t)(m->r + sr), m->c, m->w, m->h)) m->r = (uint8_t)(m->r + sr);
                else if (sc && footprint_free(i, m->room, m->r, (uint8_t)(m->c + sc), m->w, m->h)) m->c = (uint8_t)(m->c + sc);
            } else {
                if (sc && footprint_free(i, m->room, m->r, (uint8_t)(m->c + sc), m->w, m->h)) m->c = (uint8_t)(m->c + sc);
                else if (sr && footprint_free(i, m->room, (uint8_t)(m->r + sr), m->c, m->w, m->h)) m->r = (uint8_t)(m->r + sr);
            }
        }
    }
}

static void cast_fire(void) {
    CnState *s = g_cn;
    uint8_t step, dmg = FIRE_DMG[(s->quest_level > 0u && s->quest_level <= 10u) ? (s->quest_level - 1u) : 0u];
    int8_t r = (int8_t)s->p_row, c = (int8_t)s->p_col;
    uint8_t dir = s->aim_dir & 3u;
    k_beep(70u, 8u);
    for (step = 0u; step < 5u; step++) {
        uint8_t slot;
        r = (int8_t)(r + F_DR[dir]);
        c = (int8_t)(c + F_DC[dir]);
        if (r < 0 || r >= 8 || c < 0 || c >= 10) break;
        if (k_is_solid(k_get_tile(s->p_room, (uint8_t)r, (uint8_t)c))) {
            k_vfx_add(VFX_BURST, (int8_t)(c * 8 + 4), (int8_t)(r * 8 + 4), 6u, 0u, NULL);
            s->vfx_frames = 6u;
            break;
        }
        slot = k_find_mon_at(s->p_room, (uint8_t)r, (uint8_t)c);
        if (slot != 0xFFu) {
            k_vfx_add(VFX_BURST, (int8_t)(c * 8 + 4), (int8_t)(r * 8 + 4), 7u, 0u, NULL);
            damage_monster(slot, dmg, 0u);
            return;
        }
    }
    k_vfx_add(VFX_BURST, (int8_t)(s->aim_c * 8u + 4u), (int8_t)(s->aim_r * 8u + 4u), 6u, 0u, NULL);
    s->vfx_frames = 6u;
}

static void cast_blaze(void) {
    CnState *s = g_cn;
    uint8_t i;
    k_vfx_add(VFX_BURST, (int8_t)(s->aim_c * 8u + 8u), (int8_t)(s->aim_r * 8u + 8u), 8u, 1u, NULL);
    s->shake_timer = 5u;
    s->vfx_frames = 8u;
    k_beep(55u, 12u);
    for (i = 0u; i < 12u; i++) {
        CnMonster *m = &s->mons[i];
        if (m->cid == 0u || m->room != s->p_room) continue;
        if (m->r <= (uint8_t)(s->aim_r + 1u) && (uint8_t)(m->r + m->h) > s->aim_r &&
            m->c <= (uint8_t)(s->aim_c + 1u) && (uint8_t)(m->c + m->w) > s->aim_c) {
            damage_monster(i, 15u, 0u);
        }
    }
}

static void cast_change(void) {
    CnState *s = g_cn;
    uint8_t i;
    k_beep(60u, 8u);
    for (i = 0u; i < 12u; i++) {
        CnMonster *m = &s->mons[i];
        if (m->cid == 0u || m->room != s->p_room) continue;
        init_monster(i, 2u, m->room, m->r, m->c); /* Morph into 1x1 Skeleton! */
        k_vfx_add(VFX_SPARKLE, (int8_t)(m->c * 8u + 4u), (int8_t)(m->r * 8u + 4u), 8u, 0u, NULL);
    }
    s->vfx_frames = 8u;
}

uint8_t OV_ENTRY_FN(uint8_t cmd) {
    switch (cmd) {
        case OV4_SPAWN_FLOOR:   spawn_floor(); break;
        case OV4_PLAYER_ATTACK: player_attack(); break;
        case OV4_MONSTER_TURN:  monster_turn(); break;
        case OV4_SPELL_FIRE:    cast_fire(); break;
        case OV4_SPELL_BLAZE:   cast_blaze(); break;
        case OV4_SPELL_CHANGE:  cast_change(); break;
        default: break;
    }
    return 0u;
}
