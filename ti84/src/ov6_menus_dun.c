/*
 * Cave Noire TI-84 Plus / SE — Overlay 6: In-Dungeon Menus & Popups
 * (ti84/src/ov6_menus_dun.c)
 *
 * Linked at 0xAF80..0xBFFF (<= 4,224 B, zero mutable globals).
 * Pixel-faithful to `ti84/design/04_menus_and_overlays.png` & `05_progression_and_endings.png`:
 *   - Item Menu (4x2 inventory grid, USE / TOSS / END, HP & Gold header, item name)
 *   - Pause Menu (ornate hanging medieval chains, MAP / STATS / SFX / QUIT)
 *   - Visited Floor Minimap (4x4 explored network, corridors, S/E markers, blinking room)
 *   - Character Status Sheet (name, HP, 16x16 face portrait, ATK / LUCK / DEF / BODY)
 *   - Bouncing Hero Item Pickup Popup (item icon + name plaque + stat/effect hint)
 */

#include <string.h>
#include "cn_ti84.h"

#ifdef CN_NATIVE_BUILD
#define OV_ENTRY_FN ov6_entry
#else
#define OV_ENTRY_FN ov_entry
#endif

static void append_str(char *dst, const char *src) {
    while (*dst) dst++;
    while (*src) *dst++ = *src++;
    *dst = '\0';
}

static void append_u8(char *dst, uint8_t v) {
    char nb[4];
    k_u8_to_str(v, nb);
    append_str(dst, nb);
}

static void draw_hand(uint8_t x, uint8_t y) {
    k_draw_art((uint16_t)(CND_OFF_UI_ICONS + UI_OFF_HAND), (int16_t)x, (int16_t)y, 8u, 8u, 1u);
}

static void compact_inv(void) {
    uint8_t i, w = 0u;
    for (i = 0u; i < 8u; i++) {
        if (g_cn->inventory[i] != IT_NONE) g_cn->inventory[w++] = g_cn->inventory[i];
    }
    while (w < 8u) g_cn->inventory[w++] = IT_NONE;
}

/* =========================================================================
 * 1. Item Menu (4x2 grid, USE / TOSS / END — exact ti84/design/04 layout!)
 * ========================================================================= */
static uint8_t run_item_menu(void) {
    CnState *s = g_cn;
    uint8_t act = 0u; /* 0=USE, 1=TOSS, 2=END */
    uint8_t sel = 0u; /* 0..7 grid slot */
    uint8_t in_grid = 1u;
    uint8_t dirty = 1u;

    compact_inv();

    while (!s->exit_req) {
        uint8_t p = k_poll();
        if (dirty) {
            uint8_t i;
            char hdr[14], gbuf[8], iname[10];
            dirty = 0u;

            k_fb_clear(0u);
            k_fb_draw_menu_frame();

            /* Top stats row: HP 10/12   G:42 */
            hdr[0] = 'H'; hdr[1] = 'P'; hdr[2] = ' '; hdr[3] = '\0';
            append_u8(hdr, s->hp); append_str(hdr, "/"); append_u8(hdr, s->max_hp);
            k_draw_text(1u, 6u, 5u, 1u, hdr);
            gbuf[0] = 'G'; gbuf[1] = ':'; gbuf[2] = '\0';
            append_u8(gbuf, s->gold);
            k_draw_text(1u, 70u, 5u, 1u, gbuf);
            k_fb_hline(4u, 12u, 88u, 1u);

            /* Action row: USE  TOSS  END */
            k_draw_text(0u, 6u,  14u, 1u, (act == 0u) ? ">USE"  : " USE");
            k_draw_text(0u, 36u, 14u, 1u, (act == 1u) ? ">TOSS" : " TOSS");
            k_draw_text(0u, 70u, 14u, 1u, (act == 2u) ? ">END"  : " END");

            /* 4x2 Inventory Grid */
            for (i = 0u; i < 8u; i++) {
                uint8_t r = (uint8_t)(i >> 2), c = (uint8_t)(i & 3u);
                uint8_t bx = (uint8_t)(9u + c * 20u);
                uint8_t by = (uint8_t)(22u + r * 14u);
                uint8_t iid = s->inventory[i];
                k_fb_draw_box(bx, by, 14u, 12u);
                if (in_grid && i == sel) k_fb_stroke_rect((uint8_t)(bx - 1u), (uint8_t)(by - 1u), 16u, 14u, 1u);
                if (iid) {
                    k_draw_art((uint16_t)(CND_OFF_ITEMS_8X8 + (uint16_t)iid * 8u),
                               (int16_t)(bx + 3u), (int16_t)(by + 2u), 8u, 8u, 0u);
                }
            }

            /* Selected item name plaque */
            k_fb_draw_box(8u, 51u, 80u, 9u);
            if (s->inventory[sel]) {
                k_cndata_read((uint16_t)(CND_OFF_ITEM_NAMES + (uint16_t)s->inventory[sel] * 10u),
                              (uint8_t *)iname, 10u);
                iname[9] = '\0';
                k_draw_text_c(0u, 53u, 1u, 8u, 80u, iname);
            } else {
                k_draw_text_c(0u, 53u, 1u, 8u, 80u, "- EMPTY -");
            }
            k_present();
        }

        if (p & KEY_B) { k_beep(110u, 3u); return OV5_RET_DONE; }
        if (p & KEY_SEL) { act = (act >= 2u) ? 0u : (uint8_t)(act + 1u); k_beep(85u, 2u); dirty = 1u; }
        if (in_grid) {
            if (p & KEY_LEFT)  { sel = (sel & 3u) ? (uint8_t)(sel - 1u) : (uint8_t)(sel + 3u); k_beep(90u, 2u); dirty = 1u; }
            if (p & KEY_RIGHT) { sel = ((sel & 3u) == 3u) ? (uint8_t)(sel - 3u) : (uint8_t)(sel + 1u); k_beep(90u, 2u); dirty = 1u; }
            if (p & KEY_UP) {
                if (sel >= 4u) sel = (uint8_t)(sel - 4u);
                else in_grid = 0u;
                k_beep(90u, 2u); dirty = 1u;
            }
            if (p & KEY_DOWN) {
                if (sel < 4u) sel = (uint8_t)(sel + 4u);
                else in_grid = 0u;
                k_beep(90u, 2u); dirty = 1u;
            }
            if (p & (KEY_A | KEY_START)) {
                if (act == 2u) return OV5_RET_DONE;
                if (s->inventory[sel] == IT_NONE) { k_beep(150u, 3u); continue; }
                if (act == 1u) {
                    /* TOSS item onto current floor cell (if empty) or discard */
                    uint8_t fi;
                    for (fi = 0u; fi < CN_MAX_FLOOR_ITEMS; fi++) {
                        if (g_fl->items[fi].room == 0u) {
                            g_fl->items[fi].room = s->p_room;
                            g_fl->items[fi].rc = (uint8_t)((s->p_row << 4) | (s->p_col & 0x0Fu));
                            g_fl->items[fi].item_id = s->inventory[sel];
                            g_fl->items[fi].amount = 1u;
                            break;
                        }
                    }
                    s->inventory[sel] = IT_NONE;
                    compact_inv();
                    k_beep(120u, 4u);
                    return OV5_RET_TURN_USED;
                } else {
                    s->aim_slot = sel;
                    return OV5_RET_USE_ITEM;
                }
            }
        } else {
            if (p & KEY_LEFT)  { act = (act == 0u) ? 2u : (uint8_t)(act - 1u); k_beep(90u, 2u); dirty = 1u; }
            if (p & KEY_RIGHT) { act = (act >= 2u) ? 0u : (uint8_t)(act + 1u); k_beep(90u, 2u); dirty = 1u; }
            if (p & (KEY_UP | KEY_DOWN)) { in_grid = 1u; k_beep(90u, 2u); dirty = 1u; }
            if (p & (KEY_A | KEY_START)) {
                if (act == 2u) return OV5_RET_DONE;
                in_grid = 1u; dirty = 1u; k_beep(80u, 3u);
            }
        }
        if (!p) k_delay_ms(25u);
    }
    return OV5_RET_DONE;
}

/* =========================================================================
 * 2. Pause Menu (hanging medieval chains, MAP/STATS/SFX/AUTO/QUIT — zero clip!)
 * ========================================================================= */
static uint8_t run_pause_menu(void) {
    CnState *s = g_cn;
    uint8_t sel = 0u, dirty = 1u;

    while (!s->exit_req && s->screen == SCR_PAUSE) {
        uint8_t p = k_poll();
        if (s->auto_active) { s->screen = SCR_DUNGEON; return OV5_RET_DONE; }
        if (dirty) {
            dirty = 0u;
            k_fb_clear(0u);
            k_fb_draw_menu_frame();
            k_draw_art(CND_OFF_SCR_PAUSE_CHAIN, 6, 6, 10u, 50u, 1u);
            k_draw_art(CND_OFF_SCR_PAUSE_CHAIN, 80, 6, 10u, 50u, 1u);

            /* 5 evenly spaced rows (y=8,18,28,38,48) cleanly between chains (x=19..74) */
            draw_hand(19u, (uint8_t)(7u + sel * 10u));
            k_draw_text(0u, 29u,  8u, 1u, "MAP");
            k_draw_text(0u, 29u, 18u, 1u, "STATS");
            k_draw_text(0u, 29u, 28u, 1u, "SFX");
            k_draw_text(1u, 61u, 28u, 1u, s->save.sfx_on ? "ON" : "OFF");
            k_draw_text(0u, 29u, 38u, 1u, "AUTO");
            if (s->save.auto_enabled) {
                k_fb_fill_rect(59u, 37u, 13u, 7u, 1u);
                k_draw_text_c(1u, 38u, 0u, 59u, 13u, "ON");
            } else {
                k_draw_text(1u, 61u, 38u, 1u, "OFF");
            }
            k_draw_text(0u, 29u, 48u, 1u, "QUIT");
            k_present();
        }

        if (p & KEY_UP)   { sel = (sel == 0u) ? 4u : (uint8_t)(sel - 1u); k_beep(90u, 2u); dirty = 1u; }
        if (p & KEY_DOWN) { sel = (sel >= 4u) ? 0u : (uint8_t)(sel + 1u); k_beep(90u, 2u); dirty = 1u; }
        if (p & (KEY_B | KEY_START)) { s->screen = SCR_DUNGEON; k_beep(100u, 3u); return OV5_RET_DONE; }
        if (p & KEY_A) {
            if (sel == 0u)      { k_beep(55u, 5u); s->screen = SCR_MAP; return OV5_RET_DONE; }
            else if (sel == 1u) { k_beep(55u, 5u); s->screen = SCR_CHAR_SHEET; return OV5_RET_DONE; }
            else if (sel == 2u) { s->save.sfx_on ^= 1u; k_save_store(); k_beep(55u, 5u); dirty = 1u; }
            else if (sel == 3u) {
                s->save.auto_enabled ^= 1u;
                s->auto_idle_ticks = 0u;
                s->auto_active = 0u;
                k_save_store();
                k_beep(s->save.auto_enabled ? 50u : 110u, 5u);
                dirty = 1u;
            } else {
                k_beep(55u, 5u);
                return OV5_RET_QUIT_TO_GUILD;
            }
        }
        if (!p) k_delay_ms(25u);
    }
    return OV5_RET_DONE;
}

/* =========================================================================
 * 3. Visited Floor Minimap (exact ti84/design/04 layout!)
 * ========================================================================= */
static void run_floor_map(void) {
    CnState *s = g_cn;
    CnFloor *fl = g_fl;
    uint8_t dirty = 1u, last_bl = 0xFFu;

    while (!s->exit_req && s->screen == SCR_MAP) {
        uint8_t p = k_poll();
        uint8_t bl = (uint8_t)((s->anim_tick >> 2) & 1u);
        if (dirty || bl != last_bl) {
            uint8_t i;
            char flb[6];
            dirty = 0u; last_bl = bl;
            k_fb_clear(0u);
            k_fb_draw_menu_frame();
            k_fb_fill_rect(5u, 4u, 86u, 7u, 1u);
            k_draw_text(1u, 9u, 5u, 0u, "FLOOR MAP");
            flb[0] = 'B'; flb[1] = '\0';
            append_u8(flb, s->floor_num); append_str(flb, "F");
            k_draw_text(0u, 70u, 5u, 0u, flb);

            /* 4x4 explored room grid (ox=23, oy=13, step=11 -> fits 4 rows cleanly above y=55!) */
            for (i = 0u; i < fl->room_count; i++) {
                uint8_t rid = (uint8_t)(i + 1u);
                uint8_t pos, gr, gc, rx, ry, ex;
                if ((fl->visited_mask & (uint16_t)(1u << i)) == 0u) continue;
                pos = fl->room_pos[i];
                gr = (uint8_t)(pos >> 4); gc = (uint8_t)(pos & 0x0Fu);
                rx = (uint8_t)(24u + gc * 12u);
                ry = (uint8_t)(13u + gr * 10u);
                k_fb_stroke_rect(rx, ry, 9u, 8u, 1u);
                ex = (uint8_t)(fl->room_exits[i] & 0x0Fu);
                if (ex & 1u) k_fb_fill_rect((uint8_t)(rx + 3u), (uint8_t)(ry - 2u), 3u, 3u, 0u);
                if (ex & 4u) k_fb_fill_rect((uint8_t)(rx + 3u), (uint8_t)(ry + 7u), 3u, 3u, 0u);
                if (ex & 2u) k_fb_fill_rect((uint8_t)(rx + 8u), (uint8_t)(ry + 3u), 4u, 2u, 0u);
                if (ex & 8u) k_fb_fill_rect((uint8_t)(rx - 3u), (uint8_t)(ry + 3u), 4u, 2u, 0u);

                if (rid == s->p_room) {
                    if (bl) k_fb_fill_rect((uint8_t)(rx + 3u), (uint8_t)(ry + 2u), 3u, 4u, 1u);
                } else if (rid == fl->stairs_room) {
                    k_draw_text(1u, (uint8_t)(rx + 3u), (uint8_t)(ry + 2u), 1u, "S");
                } else if (s->quest_complete && rid == fl->exit_room) {
                    k_draw_text(1u, (uint8_t)(rx + 3u), (uint8_t)(ry + 2u), 1u, "E");
                }
            }
            k_draw_text_c(1u, 55u, 1u, 0u, 96u, "S:STAIR  E:EXIT");
            k_present();
        }

        if ((p & (KEY_A | KEY_B | KEY_START)) || s->auto_active) { s->screen = SCR_PAUSE; k_beep(100u, 3u); }
        else { k_delay_ms(25u); }
    }
}

/* =========================================================================
 * 4. Character Status Sheet (exact ti84/design/04 layout!)
 * ========================================================================= */
static void run_char_sheet(void) {
    CnState *s = g_cn;
    uint8_t dirty = 1u;

    while (!s->exit_req && s->screen == SCR_CHAR_SHEET) {
        uint8_t p = k_poll();
        if (dirty) {
            char buf[12];
            dirty = 0u;
            k_fb_clear(0u);
            k_fb_draw_menu_frame();
            k_fb_hline(3u, 16u, 64u, 1u);
            k_fb_hline(3u, 29u, 90u, 1u);
            k_fb_vline(67u, 3u, 26u, 1u);
            k_draw_text(0u, 8u, 7u, 1u, s->save.name);

            buf[0] = 'H'; buf[1] = 'P'; buf[2] = ' '; buf[3] = '\0';
            append_u8(buf, s->hp); append_str(buf, "/"); append_u8(buf, s->max_hp);
            k_draw_text(0u, 8u, 20u, 1u, buf);

            /* 16x16 Hero Face Portrait (2=Pentaro, 3=Hinako) */
            k_draw_art((uint16_t)(CND_OFF_HEROES_16X16 + (uint16_t)(2u + s->save.hero_gender) * 32u),
                       72, 8, 16u, 16u, 0u);

            k_fb_vline(48u, 29u, 32u, 1u);
            k_fb_hline(3u, 45u, 90u, 1u);

            buf[0] = 'A'; buf[1] = 'T'; buf[2] = 'K'; buf[3] = ' '; buf[4] = '\0';
            append_u8(buf, (uint8_t)(s->base_atk + s->sword_bonus + s->temp_atk));
            k_draw_text(0u, 7u, 35u, 1u, buf);

            buf[0] = 'L'; buf[1] = 'U'; buf[2] = 'C'; buf[3] = 'K'; buf[4] = ' '; buf[5] = '\0';
            append_u8(buf, s->luck);
            k_draw_text(0u, 52u, 35u, 1u, buf);

            buf[0] = 'D'; buf[1] = 'E'; buf[2] = 'F'; buf[3] = ' '; buf[4] = '\0';
            append_u8(buf, (uint8_t)(s->base_def + s->shield_bonus + s->temp_def));
            k_draw_text(0u, 7u, 51u, 1u, buf);

            k_draw_text(0u, 52u, 51u, 1u, s->poison_flag ? "PSN!" : "OK");
            k_present();
        }

        if ((p & (KEY_A | KEY_B | KEY_START)) || s->auto_active) { s->screen = SCR_PAUSE; k_beep(100u, 3u); }
        else { k_delay_ms(25u); }
    }
}

/* =========================================================================
 * 5. Bouncing Hero Item Pickup Popup (exact ti84/design/05 layout!)
 * ========================================================================= */
static void run_pickup_popup(void) {
    CnState *s = g_cn;
    uint8_t iid = s->pickup_item;
    char iname[10];
    uint8_t ticks = 0u;
    const char *sub = "ADDED TO BAG";

    k_cndata_read((uint16_t)(CND_OFF_ITEM_NAMES + (uint16_t)iid * 10u), (uint8_t *)iname, 10u);
    iname[9] = '\0';
    if (iid >= IT_SWD_1 && iid <= IT_SWD_4) sub = "SWORD EQUIPPED";
    else if (iid >= IT_SHD_1 && iid <= IT_SHD_4) sub = "SHIELD EQUIPPED";
    else if (iid == IT_ORB) sub = "QUEST ORB!";
    else if (iid == IT_KEY) sub = "CAGE KEY!";

    k_beep(55u, 5u); k_beep(42u, 7u);

    while (!s->exit_req) {
        uint8_t p = k_poll();
        uint8_t bounce = (uint8_t)((s->anim_tick >> 1) & 3u);
        uint8_t dy = (bounce == 1u) ? 2u : ((bounce == 2u) ? 1u : 0u);

        k_fb_clear(0u);
        k_fb_draw_menu_frame();
        k_fb_draw_box(10u, 9u, 76u, 16u);
        k_draw_art((uint16_t)(CND_OFF_ITEMS_8X8 + (uint16_t)iid * 8u), 15, 13, 8u, 8u, 0u);
        k_draw_text(0u, 27u, 15u, 1u, iname);

        k_draw_text(0u, 44u, 34u, 1u, "FOUND!");
        /* Bouncing Hero + ground shadow ellipse! */
        k_draw_art((uint16_t)(CND_OFF_HEROES_8X8 + ((uint16_t)s->save.hero_gender * 10u + FACE_DOWN) * 8u),
                   22, (int16_t)(33u - dy), 8u, 8u, 0u);
        k_fb_fill_rect(23u, 43u, 6u, 2u, 1u);
        k_draw_text_c(1u, 51u, 1u, 0u, 96u, sub);

        k_present();
        k_delay_ms(35u);
        if (++ticks >= 4u && (p & (KEY_A | KEY_B | KEY_START))) return;
        if (ticks >= 40u) return;
    }
}

uint8_t OV_ENTRY_FN(uint8_t cmd) {
    switch (cmd) {
        case OV6_ITEM_MENU:    return run_item_menu();
        case OV6_PAUSE_MENU:   return run_pause_menu();
        case OV6_FLOOR_MAP:    run_floor_map(); break;
        case OV6_CHAR_SHEET:   run_char_sheet(); break;
        case OV6_PICKUP_POPUP: run_pickup_popup(); break;
        default: break;
    }
    return OV5_RET_DONE;
}
