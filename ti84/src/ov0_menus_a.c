/*
 * Cave Noire TI-84 Plus / SE — Overlay 0: Title, Hero Select, Guild, Config, Stats
 * (ti84/src/ov0_menus_a.c)
 *
 * Linked at 0xA800..0xBFFF (<= 6,144 B, zero mutable globals).
 * Pixel-faithful to `ti84/design/01_start_and_guild.png` and `04_menus_and_overlays.png`.
 */

#include <string.h>
#include "cn_ti84.h"

#ifdef CN_NATIVE_BUILD
#define OV_ENTRY_FN ov0_entry
#else
#define OV_ENTRY_FN ov_entry
#endif

static const char CHAR_GRID[31] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ.!  ";

static void draw_hand(uint8_t x, uint8_t y) {
    k_draw_art((uint16_t)(CND_OFF_UI_ICONS + UI_OFF_HAND), (int16_t)x, (int16_t)y, 8u, 8u, 1u);
}

static void draw_hero16(uint8_t idx, uint8_t x, uint8_t y, uint8_t or_mode) {
    k_draw_art((uint16_t)(CND_OFF_HEROES_16X16 + (uint16_t)idx * 32u), (int16_t)x, (int16_t)y, 16u, 16u, or_mode);
}

static void append_str(char *dst, const char *src) {
    while (*dst) dst++;
    while (*src) *dst++ = *src++;
    *dst = '\0';
}

static void run_title(void) {
    CnState *s = g_cn;
    uint8_t enh = (uint8_t)(s->save.flags & 1u);
    uint8_t dirty = 1u, last_blink = 0xFFu;
#ifdef CAVE_NOIRE_ENHANCED
    enh = 1u;
#endif
    while (!s->exit_req && s->screen == SCR_TITLE) {
        uint8_t p = k_poll();
        uint8_t bl = (uint8_t)((s->anim_tick >> 3) & 1u);
        if (dirty || bl != last_blink) {
            dirty = 0u; last_blink = bl;
            k_fb_clear(0u);
            if (enh) {
                k_draw_art(CND_OFF_SCR_TITLE_BANNER, 2, 1, 92u, 26u, 0u);
                k_fb_fill_rect(24u, 29u, 48u, 7u, 1u);
                k_draw_text_c(0u, 30u, 0u, 0u, 96u, "ENHANCED");
                if (!bl) k_draw_text_c(0u, 39u, 1u, 0u, 96u, "PUSH 2ND");
                k_draw_text_c(1u, 49u, 1u, 0u, 96u, "C KONAMI 1991");
                k_draw_text_c(1u, 57u, 1u, 0u, 96u, "GH SPOTCO@CAVE-NOIRE");
            } else {
                k_draw_art(CND_OFF_SCR_TITLE_BANNER, 2, 3, 92u, 26u, 0u);
                if (!bl) k_draw_text_c(0u, 34u, 1u, 0u, 96u, "PUSH 2ND");
                k_draw_text_c(1u, 45u, 1u, 0u, 96u, "C KONAMI 1991");
                k_draw_text_c(1u, 55u, 1u, 0u, 96u, "GH SPOTCO@CAVE-NOIRE");
            }
            k_present();
        }
        if (p & KEY_SEL) {
            enh ^= 1u;
            s->save.flags = (uint8_t)((s->save.flags & ~1u) | enh);
            k_beep(80u, 4u);
            dirty = 1u;
        } else if (p & KEY_B) {
            k_beep(60u, 5u);
            s->screen = SCR_CHAR_SELECT;
        } else if ((p & (KEY_A | KEY_START)) || s->auto_active) {
            k_beep(50u, 8u);
            s->screen = (s->save.flags & 2u) ? SCR_GUILD : SCR_CHAR_SELECT;
        } else {
            k_delay_ms(25u);
        }
    }
}

static void run_char_select(void) {
    CnState *s = g_cn;
    uint8_t cx = 0u, cy = 0u;
    uint8_t name_edited = (uint8_t)((s->save.flags & 2u) ? 1u : 0u);
    uint8_t dirty = 1u, last_blink = 0xFFu;

    while (!s->exit_req && s->screen == SCR_CHAR_SELECT) {
        uint8_t p = k_poll();
        uint8_t bl = (uint8_t)((s->anim_tick >> 2) & 1u);

        if (dirty || bl != last_blink) {
            uint8_t r, c, i;
            dirty = 0u; last_blink = bl;
            k_fb_clear(0u);
            k_fb_draw_box(16u, 2u, 20u, 20u);
            k_fb_draw_box(60u, 2u, 20u, 20u);
            if (s->save.hero_gender == 0u) k_fb_stroke_rect(15u, 1u, 22u, 22u, 1u);
            else                           k_fb_stroke_rect(59u, 1u, 22u, 22u, 1u);
            draw_hero16(2u, 18u, 4u, 0u);
            draw_hero16(3u, 62u, 4u, 0u);
            k_draw_text(1u, 9u, 9u, 1u, "M");
            k_draw_text(1u, 83u, 9u, 1u, "F");
            draw_hand(40u, 8u);

            /* Fixed 6px character slots cleanly aligned over every underline! */
            for (i = 0u; i < 7u; i++) {
                uint8_t sx = (uint8_t)(27u + i * 6u);
                if (i < s->save.name_len) {
                    char ch[2];
                    ch[0] = s->save.name[i]; ch[1] = '\0';
                    k_draw_text(0u, sx, 25u, 1u, ch);
                    k_fb_hline(sx, 31u, 4u, 1u);
                } else if (i == s->save.name_len) {
                    k_fb_hline(sx, 31u, 4u, bl);
                } else {
                    k_fb_hline(sx, 31u, 4u, 1u);
                }
            }

            for (r = 0u; r < 3u; r++) {
                for (c = 0u; c < 10u; c++) {
                    char ch[2];
                    ch[0] = CHAR_GRID[r * 10u + c];
                    ch[1] = '\0';
                    if (ch[0] != ' ') {
                        uint8_t gx = (uint8_t)(8u + c * 8u);
                        uint8_t gy = (uint8_t)(35u + r * 9u);
                        if (r == cy && c == cx && !(cy == 2u && cx == 8u)) {
                            k_fb_fill_rect((uint8_t)(gx - 1u), (uint8_t)(gy - 1u), 7u, 7u, 1u);
                            k_draw_text(0u, gx, gy, 0u, ch);
                        } else {
                            k_draw_text(0u, gx, gy, 1u, ch);
                        }
                    }
                }
            }
            /* Crisp inverted/outlined END pill focus indicator! */
            if (cy == 2u && cx == 8u) {
                k_fb_draw_box(71u, 51u, 20u, 9u);
                k_draw_text_c(1u, 53u, 1u, 71u, 20u, "END");
            } else {
                k_fb_fill_rect(72u, 52u, 18u, 7u, 1u);
                k_draw_text_c(1u, 53u, 0u, 72u, 18u, "END");
            }
            k_present();
        }

        if (p & KEY_LEFT)  {
            uint8_t max_c = (cy == 2u) ? 8u : 9u;
            cx = (cx == 0u) ? max_c : (uint8_t)(cx - 1u);
            k_beep(90u, 2u); dirty = 1u;
        }
        if (p & KEY_RIGHT) {
            uint8_t max_c = (cy == 2u) ? 8u : 9u;
            cx = (cx >= max_c) ? 0u : (uint8_t)(cx + 1u);
            k_beep(90u, 2u); dirty = 1u;
        }
        if (p & KEY_UP) {
            cy = (cy == 0u) ? 2u : (uint8_t)(cy - 1u);
            if (cy == 2u && cx > 8u) cx = 8u;
            k_beep(90u, 2u); dirty = 1u;
        }
        if (p & KEY_DOWN) {
            cy = (cy >= 2u) ? 0u : (uint8_t)(cy + 1u);
            if (cy == 2u && cx > 8u) cx = 8u;
            k_beep(90u, 2u); dirty = 1u;
        }
        if (p & KEY_SEL) {
            s->save.hero_gender ^= 1u;
            if (!name_edited) {
                if (s->save.hero_gender == 0u) {
                    memcpy(s->save.name, "PENTARO", 8u); s->save.name_len = 7u;
                } else {
                    memcpy(s->save.name, "HINAKO", 7u); s->save.name_len = 6u;
                }
            }
            k_beep(65u, 4u); dirty = 1u;
        }
        if (p & KEY_B) {
            if (s->save.name_len > 1u) {
                s->save.name[--s->save.name_len] = '\0';
                name_edited = 1u;
                k_beep(110u, 3u); dirty = 1u;
            }
        }
        if (p & KEY_START) {
            s->save.flags |= 2u;
            k_save_store();
            k_beep(45u, 8u);
            s->screen = SCR_GUILD;
        } else if (p & KEY_A) {
            if (cy == 2u && cx == 8u) {
                s->save.flags |= 2u;
                k_save_store();
                k_beep(45u, 8u);
                s->screen = SCR_GUILD;
            } else {
                char ch = CHAR_GRID[cy * 10u + cx];
                if (ch != ' ') {
                    if (!name_edited) { s->save.name_len = 0u; name_edited = 1u; }
                    if (s->save.name_len < 7u) {
                        s->save.name[s->save.name_len++] = ch;
                        s->save.name[s->save.name_len] = '\0';
                        k_beep(70u, 3u); dirty = 1u;
                    }
                }
            }
        }
        if (!p) k_delay_ms(25u);
    }
}

static void run_guild(void) {
    CnState *s = g_cn;
    uint8_t sel = 0u, dirty = 1u;

    while (!s->exit_req && s->screen == SCR_GUILD) {
        uint8_t p = k_poll();
        if (s->auto_active) {
            /* Pick random quest 1..4 at its highest unlocked level (matches enhanced_b22.c!) */
            if (!s->auto_quest_picked) {
                uint8_t q = (uint8_t)(1u + k_rng(4u));
                uint8_t mlv = s->save.max_unlocked[q - 1u];
                if (mlv < 1u) mlv = 1u;
                if (mlv > 10u) mlv = 10u;
                s->ai_target_q = q;
                s->ai_target_lv = mlv;
                s->auto_quest_picked = 1u;
            }
            k_beep(55u, 4u);
            s->screen = SCR_QUEST_MAP;
            return;
        }
        if (dirty) {
            uint8_t x, y;
            dirty = 0u;
            k_fb_clear(0u);
            for (y = 8u; y < 44u; y = (uint8_t)(y + 12u)) {
                for (x = 2u; x < 54u; x = (uint8_t)(x + 12u)) k_fb_hline(x, y, 3u, 1u);
            }
            k_draw_art(CND_OFF_SCR_GUILD_MASTER, 57, 10, 36u, 36u, 0u);

            /* 4-row Guild Menu Box (x=3..53, y=2..43 -> clear of Guildmaster & counter!) */
            k_fb_draw_box(3u, 2u, 51u, 42u);
            draw_hand(5u, (uint8_t)(5u + sel * 9u));
            k_draw_text(0u, 14u,  6u, 1u, "QUEST");
            k_draw_text(0u, 14u, 15u, 1u, "CONFIG");
            k_draw_text(0u, 14u, 24u, 1u, "STATS");
            k_draw_text(0u, 14u, 33u, 1u, "AUTO");
            if (s->save.auto_enabled) {
                k_fb_fill_rect(38u, 32u, 13u, 7u, 1u);
                k_draw_text_c(1u, 33u, 0u, 38u, 13u, "ON");
            } else {
                k_draw_text(1u, 39u, 33u, 1u, "OFF");
            }

            k_fb_hline(0u, 46u, 96u, 1u);
            k_fb_hline(0u, 48u, 96u, 1u);
            for (x = 3u; x < 96u; x = (uint8_t)(x + 6u)) {
                k_fb_vline(x, 49u, 15u, 1u);
                k_fb_vline((uint8_t)(x + 1u), 49u, 15u, 1u);
            }
            k_fb_fill_rect(24u, 50u, 48u, 12u, 0u);
            k_fb_stroke_rect(24u, 50u, 48u, 12u, 1u);
            k_fb_set_px(26u, 52u, 1u); k_fb_set_px(69u, 52u, 1u);
            k_fb_set_px(26u, 59u, 1u); k_fb_set_px(69u, 59u, 1u);
            k_draw_text_c(0u, 53u, 1u, 0u, 96u, "GUILD");
            k_present();
        }

        if (p & KEY_UP)   { sel = (sel == 0u) ? 3u : (uint8_t)(sel - 1u); k_beep(90u, 2u); dirty = 1u; }
        if (p & KEY_DOWN) { sel = (sel >= 3u) ? 0u : (uint8_t)(sel + 1u); k_beep(90u, 2u); dirty = 1u; }
        if (p & KEY_B)    { s->screen = SCR_TITLE; k_beep(110u, 3u); }
        if (p & (KEY_A | KEY_START)) {
            if (sel == 3u) {
                s->save.auto_enabled ^= 1u;
                s->auto_idle_ticks = 0u;
                s->auto_active = 0u;
                k_save_store();
                k_beep(s->save.auto_enabled ? 50u : 110u, 5u);
                dirty = 1u;
            } else {
                k_beep(55u, 6u);
                if (sel == 0u)      s->screen = SCR_QUEST_MAP;
                else if (sel == 1u) s->screen = SCR_CONFIG;
                else                s->screen = SCR_STATS;
            }
        }
        if (!p) k_delay_ms(25u);
    }
}

static void run_config(void) {
    CnState *s = g_cn;
    uint8_t sel = 0u, erase_arm = 0u, dirty = 1u;

    while (!s->exit_req && s->screen == SCR_CONFIG) {
        uint8_t p = k_poll();
        if (dirty) {
            dirty = 0u;
            k_fb_clear(0u);
            k_fb_draw_menu_frame();
            k_fb_fill_rect(5u, 5u, 86u, 7u, 1u);
            k_draw_text_c(1u, 6u, 0u, 5u, 86u, "CONFIG");

            draw_hand(8u, (uint8_t)(16u + sel * 10u));
            k_draw_text(0u, 18u, 17u, 1u, "RENAME");
            k_draw_text(0u, 18u, 27u, 1u, s->save.sfx_on ? "SFX: ON" : "SFX: OFF");
            k_draw_text(0u, 18u, 37u, 1u, erase_arm ? "ERASE? 2ND" : "ERASE SAVE");
            k_draw_text(0u, 18u, 47u, 1u, "BACK");
            k_present();
        }

        if (s->auto_active) { s->screen = SCR_GUILD; return; }
        if (p & KEY_UP)   { sel = (sel == 0u) ? 3u : (uint8_t)(sel - 1u); erase_arm = 0u; k_beep(90u, 2u); dirty = 1u; }
        if (p & KEY_DOWN) { sel = (sel >= 3u) ? 0u : (uint8_t)(sel + 1u); erase_arm = 0u; k_beep(90u, 2u); dirty = 1u; }
        if (p & KEY_B)    { s->screen = SCR_GUILD; k_beep(110u, 3u); }
        if (p & (KEY_A | KEY_START)) {
            if (sel == 0u) {
                s->screen = SCR_CHAR_SELECT;
            } else if (sel == 1u) {
                s->save.sfx_on ^= 1u;
                k_save_store();
                k_beep(60u, 4u);
                dirty = 1u;
            } else if (sel == 2u) {
                if (!erase_arm) {
                    erase_arm = 1u; dirty = 1u;
                } else {
                    uint8_t q, lv;
                    for (q = 0u; q < 4u; q++) {
                        s->save.max_unlocked[q] = 1u;
                        for (lv = 0u; lv < 10u; lv++) s->save.clears[q][lv] = 0u;
                    }
                    k_save_store();
                    erase_arm = 0u; dirty = 1u;
                    k_beep(140u, 8u);
                }
            } else {
                s->screen = SCR_GUILD;
            }
        }
        if (!p) k_delay_ms(25u);
    }
}

static void run_stats(void) {
    CnState *s = g_cn;
    uint8_t page = 0u, dirty = 1u;

    while (!s->exit_req && s->screen == SCR_STATS) {
        uint8_t p = k_poll();
        if (dirty) {
            uint8_t ri, qi;
            char buf[8];
            dirty = 0u;
            k_fb_clear(0u);
            k_fb_draw_menu_frame();
            k_fb_fill_rect(5u, 5u, 86u, 7u, 1u);
            k_draw_text_c(1u, 6u, 0u, 5u, 86u, page ? "< RESULT 6-M >" : "< ALL RESULT >");

            k_draw_text(1u, 6u, 15u, 1u, "LV");
            k_draw_text(1u, 24u, 15u, 1u, "Q1");
            k_draw_text(1u, 42u, 15u, 1u, "Q2");
            k_draw_text(1u, 60u, 15u, 1u, "Q3");
            k_draw_text(1u, 78u, 15u, 1u, "Q4");
            k_fb_hline(5u, 22u, 86u, 1u);
            k_fb_vline(20u, 14u, 44u, 1u);

            for (ri = 0u; ri < 5u; ri++) {
                uint8_t lv = (uint8_t)(page * 5u + ri + 1u);
                uint8_t y = (uint8_t)(25u + ri * 7u);
                if (lv == 10u) { buf[0] = 'M'; buf[1] = '\0'; }
                else           { k_u8_to_str(lv, buf); }
                k_draw_text(1u, 9u, y, 1u, buf);

                for (qi = 0u; qi < 4u; qi++) {
                    uint8_t cl = s->save.clears[qi][lv - 1u];
                    uint8_t ux = (uint8_t)(23u + qi * 18u);
                    if (lv > s->save.max_unlocked[qi] && cl == 0u) {
                        k_draw_text(1u, ux, y, 1u, "---");
                    } else {
                        k_u8_to_str(cl, buf);
                        append_str(buf, "X");
                        k_draw_text(1u, ux, y, 1u, buf);
                    }
                }
            }
            k_present();
        }

        if (s->auto_active) { s->screen = SCR_GUILD; return; }
        if (p & (KEY_LEFT | KEY_RIGHT | KEY_UP | KEY_DOWN)) { page ^= 1u; k_beep(85u, 2u); dirty = 1u; }
        else if (p & (KEY_A | KEY_B | KEY_START)) { s->screen = SCR_GUILD; k_beep(100u, 3u); }
        else { k_delay_ms(25u); }
    }
}

uint8_t OV_ENTRY_FN(uint8_t cmd) {
    switch (cmd) {
        case OV0_TITLE:       run_title(); break;
        case OV0_CHAR_SELECT: run_char_select(); break;
        case OV0_GUILD:       run_guild(); break;
        case OV0_CONFIG:      run_config(); break;
        case OV0_STATS:       run_stats(); break;
        default: break;
    }
    return 0u;
}
