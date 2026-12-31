/*
 * Cave Noire TI-84 Plus / SE — Overlay 1: Quest Map, Confirm, Blessing Tree & Endings
 * (ti84/src/ov1_menus_b.c)
 *
 * Linked at 0xA800..0xBFFF (<= 6,144 B, zero mutable globals).
 * Pixel-faithful to `ti84/design/02_dungeon_select_and_tree.png` and
 * `ti84/design/05_progression_and_endings.png`.
 */

#include <string.h>
#include "cn_ti84.h"

#ifdef CN_NATIVE_BUILD
#define OV_ENTRY_FN ov1_entry
#else
#define OV_ENTRY_FN ov_entry
#endif

static const char *const Q_SHORT_NAMES[4] = {
    ">Q1:MONSTER", ">Q2:GOLD", ">Q3:ORB", ">Q4:FAIRY"
};
static const char *const Q_VERBS[4] = { "SLAY ", "GET ", "FIND ", "SAVE " };
static const char *const Q_NOUNS[4] = { "MONSTERS.", "GOLD.", "ORBS.", "FAIRIES." };

static const uint8_t MAP_BOX[4][4] = {
    {  9u, 28u, 20u, 17u }, /* Q1 Monster (SW) */
    {  7u, 10u, 19u, 16u }, /* Q2 Gold    (NW) */
    { 70u,  9u, 17u, 17u }, /* Q3 Orb     (NE) */
    { 66u, 27u, 22u, 17u }  /* Q4 Fairy   (SE) */
};

static const uint8_t TREE_POOLS[4][6] = {
    { IT_HEAL, IT_FIRE,    IT_SWD_1, IT_SHD_1, IT_ATTACK,  IT_ANTIDOTE },
    { IT_HEAL, IT_BOULDER, IT_CLOAK, IT_FLIGHT,IT_SWD_1,   IT_SHD_1 },
    { IT_HEAL, IT_ORB,     IT_LAMPLIT,IT_FIRE, IT_SWD_1,   IT_SHD_1 },
    { IT_HEAL, IT_KEY,     IT_KEY,   IT_FIRE,  IT_SWD_1,   IT_SHD_1 }
};

static void draw_hand(uint8_t x, uint8_t y) {
    k_draw_art((uint16_t)(CND_OFF_UI_ICONS + UI_OFF_HAND), (int16_t)x, (int16_t)y, 8u, 8u, 1u);
}

static void draw_hero8(uint8_t pose, uint8_t x, uint8_t y) {
    k_draw_art((uint16_t)(CND_OFF_HEROES_8X8 + ((uint16_t)g_cn->save.hero_gender * 10u + pose) * 8u),
                (int16_t)x, (int16_t)y, 8u, 8u, 0u);
}

static char *ap(char *d, const char *s) {
    while (*s) *d++ = *s++;
    *d = '\0';
    return d;
}

static char *ap_u8(char *d, uint8_t v) {
    k_u8_to_str(v, d);
    while (*d) d++;
    return d;
}

static char *ap_lv(char *d, uint8_t lv) {
    return (lv == 10u) ? ap(d, "M") : ap_u8(d, lv);
}

static void prepare_new_run(void) {
    static const uint8_t BSTAT[4][4] = {
        { 10u, 4u, 4u, 4u }, { 11u, 4u, 4u, 5u },
        { 12u, 4u, 4u, 6u }, { 13u, 5u, 6u, 7u }
    };
    CnState *s = g_cn;
    uint8_t i, lv = s->quest_level, tier = (uint8_t)((lv - 1u) / 3u);
    uint8_t qi = (uint8_t)((s->quest_type - 1u) & 3u);
    if (tier > 3u) tier = 3u;

    memset(&s->hp, 0, (size_t)((uint8_t *)&s->auto_idle_ticks - (uint8_t *)&s->hp));
    s->hp = s->max_hp = BSTAT[tier][0];
    s->base_atk = BSTAT[tier][1];
    s->base_def = BSTAT[tier][2];
    s->luck     = BSTAT[tier][3];
    s->quest_target = k_quest_target_for(s->quest_type, lv);
    s->floor_num = 1u;
    s->last_killed_cid = 2u;
    memset(s->vfx, 0, sizeof(s->vfx));

    {
        const uint8_t *tp = TREE_POOLS[qi];
        s->start_items[0] = tp[0];
        s->start_items[1] = tp[1];
        s->start_items[2] = tp[(uint8_t)(2u + k_rng(2u))];
        s->start_items[3] = tp[(uint8_t)(4u + k_rng(2u))];
    }
    for (i = 0u; i < 4u; i++) {
        s->inventory[i] = s->start_items[i];
        if (s->start_items[i] == IT_KEY) s->keys++;
    }
}

static void run_quest_map(void) {
    CnState *s = g_cn;
    uint8_t dirty = 1u;
    if (s->quest_type < 1u || s->quest_type > 4u) s->quest_type = 1u;

    while (!s->exit_req && s->screen == SCR_QUEST_MAP) {
        uint8_t p = k_poll();
        uint8_t qi = (uint8_t)(s->quest_type - 1u);
        uint8_t max_lv = s->save.max_unlocked[qi];
        if (max_lv < 1u) max_lv = 1u;
        if (s->quest_level < 1u || s->quest_level > max_lv) s->quest_level = max_lv;

        if (dirty || (s->anim_tick & 3u) == 0u) {
            char lvbuf[10];
            dirty = 0u;
            /* Blit full 96x50 (600 B) world map straight into plotSScreen[0..599]! */
            k_cndata_read(CND_OFF_SCR_QUEST_MAP, g_fb->bytes, 600u);

            if ((s->anim_tick & 4u) == 0u) {
                const uint8_t *mb = MAP_BOX[qi];
                uint8_t bx = mb[0], by = mb[1];
                uint8_t rx = (uint8_t)(bx + mb[2]), ry = (uint8_t)(by + mb[3]);
                uint8_t k;
                for (k = 0u; k < 2u; k++) {
                    uint8_t yy = k ? (uint8_t)(ry - 1u) : by;
                    uint8_t vy = k ? (uint8_t)(ry - 4u) : by;
                    k_fb_hline(bx, yy, 4u, 1u); k_fb_hline((uint8_t)(rx - 4u), yy, 4u, 1u);
                    k_fb_vline(bx, vy, 4u, 1u); k_fb_vline((uint8_t)(rx - 1u), vy, 4u, 1u);
                }
            }

            k_fb_fill_rect(0u, 51u, 96u, 13u, 0u);
            k_fb_hline(0u, 51u, 96u, 1u);
            k_draw_text(0u, 2u, 55u, 1u, Q_SHORT_NAMES[qi]);
            ap_lv(ap(ap_lv(ap(lvbuf, "LV"), s->quest_level), "/"), max_lv);
            k_draw_text(0u, 66u, 55u, 1u, lvbuf);

            k_present();
        }

        if (s->auto_active && (s->anim_tick & 3u) == 0u) {
            uint8_t tq = (s->ai_target_q >= 1u && s->ai_target_q <= 4u) ? s->ai_target_q : 1u;
            if (s->quest_type != tq) { s->quest_type = tq; dirty = 1u; }
            else s->screen = SCR_QUEST_CONFIRM;
        }
        if (p) {
            dirty = 1u;
            if (p & KEY_RIGHT) s->quest_type = (uint8_t)((s->quest_type & 3u) + 1u);
            if (p & KEY_LEFT)  s->quest_type = (uint8_t)(((s->quest_type + 2u) & 3u) + 1u);
            if (p & KEY_UP)    s->quest_level = (s->quest_level < max_lv) ? (uint8_t)(s->quest_level + 1u) : 1u;
            if (p & KEY_DOWN)  s->quest_level = (s->quest_level > 1u) ? (uint8_t)(s->quest_level - 1u) : max_lv;
            if (p & KEY_DIRS)  k_beep(85u, 2u);
            if (p & KEY_B)     { s->screen = SCR_GUILD; k_beep(110u, 3u); }
            if (p & (KEY_A | KEY_START)) { k_beep(55u, 6u); s->screen = SCR_QUEST_CONFIRM; }
        } else {
            k_delay_ms(25u);
        }
    }
}

static void run_quest_confirm(void) {
    CnState *s = g_cn;
    uint8_t sel = 0u, dirty = 1u;
    uint8_t qi = (uint8_t)((s->quest_type - 1u) & 3u);
    uint8_t tgt = k_quest_target_for(s->quest_type, s->quest_level);
    char hdr[16], line1[16];

    ap_lv(ap(ap_u8(ap(hdr, "QUEST "), s->quest_type), " LV"), s->quest_level);
    ap_u8(ap(line1, Q_VERBS[qi]), tgt);

    k_fb_clear(0u);
    k_fb_draw_box(2u, 4u, 12u, 56u);
    k_fb_vline(5u, 6u, 52u, 1u); k_fb_vline(10u, 6u, 52u, 1u);
    k_fb_draw_box(84u, 7u, 10u, 50u);
    k_fb_vline(89u, 9u, 46u, 1u);
    k_fb_hline(14u, 8u, 70u, 1u); k_fb_hline(14u, 55u, 70u, 1u);
    k_draw_text_c(0u, 14u, 1u, 14u, 70u, hdr);
    k_fb_hline(18u, 21u, 61u, 1u);
    k_draw_text_c(0u, 26u, 1u, 14u, 70u, line1);
    k_draw_text_c(0u, 34u, 1u, 14u, 70u, Q_NOUNS[qi]);

    while (!s->exit_req && s->screen == SCR_QUEST_CONFIRM) {
        uint8_t p = k_poll();
        if (dirty) {
            dirty = 0u;
            k_fb_fill_rect(22u, 43u, 52u, 10u, 0u);
            draw_hand(sel ? 46u : 23u, 44u);
            k_draw_text(0u, 33u, 45u, 1u, "OK");
            k_draw_text(0u, 56u, 45u, 1u, "NO");
            k_present();
        }

        if (s->auto_active && (s->anim_tick & 3u) == 0u) {
            prepare_new_run(); k_beep(45u, 6u); s->screen = SCR_TREE_LOADOUT;
        }
        if (p) {
            if (p & (KEY_LEFT | KEY_RIGHT)) { sel ^= 1u; k_beep(90u, 2u); dirty = 1u; }
            if (p & KEY_B) { s->screen = SCR_QUEST_MAP; k_beep(110u, 3u); }
            if (p & (KEY_A | KEY_START)) {
                if (sel == 0u) { prepare_new_run(); k_beep(45u, 8u); s->screen = SCR_TREE_LOADOUT; }
                else { k_beep(110u, 3u); s->screen = SCR_QUEST_MAP; }
            }
        } else {
            k_delay_ms(25u);
        }
    }
}

static void run_tree_loadout(void) {
    CnState *s = g_cn;
    static const uint8_t BX[4] = { 13u, 31u, 49u, 67u };
    uint8_t revealed = 0u, reveal_tick = 0u, sel = 0u;
    char iname[10];

    k_fb_clear(0u);
    k_fb_draw_menu_frame();
    k_draw_art(CND_OFF_SCR_BLESSING_TREE, 28, 3, 40u, 24u, 1u);
    k_draw_art((uint16_t)(CND_OFF_HEROES_16X16 + (uint16_t)s->save.hero_gender * 32u), 40, 45, 16u, 16u, 1u);

    while (!s->exit_req && s->screen == SCR_TREE_LOADOUT) {
        uint8_t p = k_poll();
        uint8_t i;

        if (revealed < 4u) {
            if (++reveal_tick >= 4u) {
                reveal_tick = 0u;
                revealed++;
                k_beep((uint8_t)(80u - revealed * 10u), 5u);
            }
        }

        k_fb_fill_rect(12u, 24u, 72u, 21u, 0u);
        for (i = 0u; i < 4u; i++) {
            uint8_t bx = BX[i];
            k_fb_draw_box(bx, 29u, 14u, 14u);
            if (i < revealed) {
                if (revealed == 4u && i == sel) k_fb_stroke_rect((uint8_t)(bx - 1u), 28u, 16u, 16u, 1u);
                k_draw_art((uint16_t)(CND_OFF_ITEMS_8X8 + (uint16_t)s->start_items[i] * 8u), (int16_t)(bx + 3u), 32, 8u, 8u, 0u);
            } else if (i == revealed && reveal_tick >= 2u) {
                k_fb_fill_rect((uint8_t)(bx + 6u), (uint8_t)(24u + reveal_tick * 2u), 2u, 2u, 1u);
            }
        }

        k_fb_fill_rect(5u, 51u, 35u, 7u, 0u);
        if (revealed == 4u) {
            k_cndata_read((uint16_t)(CND_OFF_ITEM_NAMES + (uint16_t)s->start_items[sel] * 10u), (uint8_t *)iname, 10u);
            iname[9] = '\0';
            k_draw_text(1u, 6u, 52u, 1u, iname);
            k_draw_text(1u, 64u, 52u, 1u, "2ND:GO");
        } else {
            k_draw_text(1u, 6u, 52u, 1u, "BLESSING");
        }

        k_present();

        if (revealed == 4u) {
            if (s->auto_active && ++reveal_tick >= 6u) { k_beep(40u, 8u); s->screen = SCR_DUNGEON; }
            if (p & KEY_LEFT)  { sel = (sel == 0u) ? 3u : (uint8_t)(sel - 1u); k_beep(90u, 2u); }
            if (p & KEY_RIGHT) { sel = (sel >= 3u) ? 0u : (uint8_t)(sel + 1u); k_beep(90u, 2u); }
            if (p & (KEY_A | KEY_START)) { k_beep(40u, 10u); s->screen = SCR_DUNGEON; }
        } else if (p & (KEY_A | KEY_START)) {
            revealed = 4u;
        }
        if (!p) k_delay_ms(25u);
    }
}

static void run_quest_clear(void) {
    CnState *s = g_cn;
    uint8_t qi = (uint8_t)((s->quest_type - 1u) & 3u);
    uint8_t lvi = (uint8_t)(s->quest_level - 1u);
    CnMonMeta meta;
    char mname[12], sub[20], stat[20];
    uint8_t cid = (s->last_killed_cid >= 2u && s->last_killed_cid <= 27u) ? s->last_killed_cid : 2u;

    if (s->save.clears[qi][lvi] < 99u) s->save.clears[qi][lvi]++;
    if (s->quest_level < 10u && s->save.max_unlocked[qi] <= s->quest_level) {
        s->save.max_unlocked[qi] = (uint8_t)(s->quest_level + 1u);
    }
    k_save_store();

    k_cndata_read((uint16_t)(CND_OFF_MON_META + (uint16_t)(cid - 2u) * 16u), (uint8_t *)&meta, 16u);
    k_cndata_read((uint16_t)(CND_OFF_MON_NAMES + (uint16_t)(cid - 2u) * 10u), (uint8_t *)mname, 10u);
    mname[9] = '\0';

    ap(ap_lv(ap(sub, "CLEAR LV"), s->quest_level), "! GRATS.");

    ap(ap_u8(ap(ap_u8(ap(ap_u8(stat, (uint8_t)(meta.tr0 + (s->turn_count & 15u))), " KG "),
                         (uint8_t)(1u + (meta.tr1 & 7u))), "."), (uint8_t)(meta.tr2 & 7u)), " M");

    k_beep(50u, 8u); k_beep(38u, 10u);

    k_fb_clear(0u);
    k_fb_fill_rect(4u, 2u, 88u, 9u, 1u);
    k_draw_text_c(0u, 4u, 0u, 0u, 96u, "QUEST CLEAR!");
    k_draw_text_c(1u, 14u, 1u, 0u, 96u, sub);
    k_fb_draw_box(8u, 22u, 80u, 22u);
    k_draw_art(meta.f0_off, 13, 25, (uint8_t)(meta.w_cells * 8u), (uint8_t)(meta.h_cells * 8u), 0u);
    k_draw_text(0u, 34u, 26u, 1u, mname);
    k_draw_text(1u, 34u, 35u, 1u, stat);
    k_draw_text_c(1u, 57u, 1u, 0u, 96u, "PRESS 2ND");

    while (!s->exit_req && s->screen == SCR_QUEST_CLEAR) {
        uint8_t p = k_poll();
        if ((s->anim_tick & 3u) == 1u) {
            uint8_t bounce = (uint8_t)((s->anim_tick >> 2) & 1u);
            k_fb_fill_rect(44u, 45u, 8u, 9u, 0u);
            draw_hero8(9u, 44u, (uint8_t)(46u - bounce));
            k_present();
        }
        if ((p & (KEY_A | KEY_START)) || (s->auto_active && (s->anim_tick & 15u) == 15u)) {
            k_beep(55u, 5u);
            s->screen = (s->quest_level == 6u || s->quest_level == 10u) ? SCR_SHRINE : SCR_CERT;
        } else {
            k_delay_ms(25u);
        }
    }
}

static void draw_next_end(uint8_t hx, uint8_t y, uint8_t sel) {
    draw_hand(sel ? 48u : hx, (uint8_t)(y - 1u));
    k_draw_text(0u, (uint8_t)(hx + 10u), y, 1u, "NEXT");
    k_draw_text(0u, 58u, y, 1u, "END");
}

static uint8_t step_next_end(uint8_t p, uint8_t *sel) {
    CnState *s = g_cn;
    uint8_t chg = 0u;
    if (p & (KEY_LEFT | KEY_RIGHT)) { *sel ^= 1u; k_beep(90u, 2u); chg = 1u; }
    if ((p & (KEY_A | KEY_START)) || (s->auto_active && (s->anim_tick & 15u) == 15u)) {
        if ((*sel == 0u || s->auto_active) && s->quest_level < 10u) {
            s->quest_level++;
            prepare_new_run();
            s->screen = SCR_TREE_LOADOUT;
        } else {
            s->auto_quest_picked = 0u;
            s->screen = SCR_GUILD;
        }
    }
    if (!p) k_delay_ms(25u);
    return chg;
}

static void run_cert(void) {
    CnState *s = g_cn;
    uint8_t sel = 0u, dirty = 1u, x;
    char lvline[12];
    ap(ap_lv(ap(lvline, "LEVEL "), s->quest_level), "!");

    k_fb_clear(0u);
    k_fb_draw_box(4u, 4u, 58u, 36u);
    k_draw_text(0u, 9u, 9u, 1u, s->save.name);
    k_draw_text(1u, 9u, 18u, 1u, "HAS CLEARED");
    k_draw_text(0u, 9u, 27u, 1u, lvline);
    k_draw_art(CND_OFF_SCR_CERT_GIRL, 66, 15, 28u, 28u, 1u);
    k_fb_hline(0u, 44u, 96u, 1u);
    for (x = 2u; x < 96u; x = (uint8_t)(x + 6u)) k_fb_vline(x, 45u, 19u, 1u);
    k_fb_stroke_rect(10u, 48u, 76u, 13u, 1u);

    while (!s->exit_req && s->screen == SCR_CERT) {
        uint8_t p = k_poll();
        if (dirty) {
            dirty = 0u;
            k_fb_fill_rect(11u, 49u, 74u, 11u, 0u);
            draw_next_end(15u, 52u, sel);
            k_present();
        }
        if (step_next_end(p, &sel)) dirty = 1u;
    }
}

static void run_shrine(void) {
    CnState *s = g_cn;
    uint8_t sel = 0u, dirty = 1u;
    static const uint8_t SX[4] = { 6u, 16u, 78u, 88u };

    while (!s->exit_req && s->screen == SCR_SHRINE) {
        uint8_t p = k_poll();
        if (dirty || (s->anim_tick & 3u) == 0u) {
            uint8_t y, i;
            dirty = 0u;
            k_fb_clear(0u);
            for (y = 4u; y < 40u; y = (uint8_t)(y + 8u)) {
                for (i = 0u; i < 4u; i++) {
                    uint8_t x = SX[i];
                    if (((s->anim_tick >> 2) + i) & 1u) {
                        k_fb_hline((uint8_t)(x - 1u), y, 3u, 1u);
                        k_fb_vline(x, (uint8_t)(y - 1u), 3u, 1u);
                    } else {
                        k_fb_set_px(x, y, 1u);
                    }
                }
            }
            k_fb_draw_box(28u, 3u, 40u, 38u);
            k_draw_art(CND_OFF_SCR_SHRINE_CREST, 36, 7, 24u, 28u, 1u);
            k_fb_draw_box(6u, 45u, 84u, 16u);
            draw_next_end(14u, 50u, sel);
            k_present();
        }
        if (step_next_end(p, &sel)) dirty = 1u;
    }
}

static void run_game_over(void) {
    CnState *s = g_cn;
    char flbuf[6], tbuf[20];
    uint8_t x;

    ap(ap_u8(ap(flbuf, "B"), s->floor_num), "F");
    ap(ap_u8(ap(tbuf, "T:"), (uint8_t)(s->turn_count > 255u ? 255u : s->turn_count)), " 2ND:GUILD");

    k_fb_clear(0u);
    k_draw_text_c(0u, 5u, 1u, 0u, 96u, "DIED !!");
    k_draw_text_c(1u, 14u, 1u, 0u, 96u, "GO ON! TRY AGAIN!!");
    k_draw_art(CND_OFF_SCR_GAMEOVER_ORB, 39, 23, 18u, 18u, 1u);
    for (x = 6u; x < 90u; x = (uint8_t)(x + 12u)) k_fb_hline(x, 53u, 6u, 1u);
    draw_hero8(FACE_DOWN, 44u, 45u);
    k_draw_text(0u, 5u, 57u, 1u, flbuf);
    k_draw_text(1u, 28u, 57u, 1u, tbuf);
    k_present();

    while (!s->exit_req && s->screen == SCR_GAME_OVER) {
        uint8_t p = k_poll();
        if ((p & (KEY_A | KEY_START | KEY_B)) || (s->auto_active && (s->anim_tick & 15u) == 15u)) {
            s->auto_quest_picked = 0u;
            k_beep(80u, 5u);
            s->screen = SCR_GUILD;
        } else {
            k_delay_ms(25u);
        }
    }
}

uint8_t OV_ENTRY_FN(uint8_t cmd) {
    switch (cmd) {
        case OV1_QUEST_MAP:     run_quest_map(); break;
        case OV1_QUEST_CONFIRM: run_quest_confirm(); break;
        case OV1_TREE_LOADOUT:  run_tree_loadout(); break;
        case OV1_QUEST_CLEAR:   run_quest_clear(); break;
        case OV1_CERT:          run_cert(); break;
        case OV1_SHRINE:        run_shrine(); break;
        case OV1_GAME_OVER:     run_game_over(); break;
        default: break;
    }
    return 0u;
}
