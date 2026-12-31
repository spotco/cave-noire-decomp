/*
 * Cave Noire TI-84 Plus / SE — Direct-Linked Resident Kernel (ti84/src/cn_kernel.c)
 *
 * Exports all `k_*` functions directly to `kernel.map` so every overlay calls
 * kernel services with a single 3-byte Z80 `CALL` (zero indirect-call overhead!).
 */

#include <string.h>
#include "cn_ti84.h"

#ifndef CN_NATIVE_BUILD
/* Freestanding SDCC __sdcccall(1) memset/memcpy (avoids z80.lib ABI mismatch!) */
void *memset(void *dst, int c, size_t n) {
    uint8_t *p = (uint8_t *)dst;
    uint8_t v = (uint8_t)c;
    while (n--) *p++ = v;
    return dst;
}
void *memcpy(void *dst, const void *src, size_t n) {
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    while (n--) *d++ = *s++;
    return dst;
}
#endif

extern void     ti84_lcd_present(const Ti84FrameBuffer *fb);
extern uint16_t ti84_hw_poll_raw(void);
extern uint8_t  ti84_cndata_init(void);
extern void     ti84_cndata_read(uint16_t offset, uint8_t *dst, uint16_t len);
extern uint8_t  ti84_save_load(uint8_t *buf, uint16_t len);
extern void     ti84_save_store(const uint8_t *buf, uint16_t len);
extern void     ti84_beep(uint8_t period, uint8_t cycles);
extern void     ti84_delay_ms(uint8_t ms);

#ifdef CN_NATIVE_BUILD
Ti84FrameBuffer g_fb_mem;
CnState         g_cn_mem;
CnFloor         g_fl_mem;
uint8_t         g_tmp_mem[320];
#endif

static uint8_t  g_cur_ov;
static uint16_t g_ov_off[10];
static uint16_t g_ov_len[10];

void k_fb_clear(uint8_t fill_byte) {
    memset(g_fb->bytes, fill_byte, TI84_FB_BYTES);
}

void k_fb_set_px(uint8_t x, uint8_t y, uint8_t ink) {
    uint16_t off;
    uint8_t mask;
    if (x >= 96u || y >= 64u) return;
    off = (uint16_t)(((uint16_t)y << 3) + ((uint16_t)y << 2) + (x >> 3));
    mask = (uint8_t)(0x80u >> (x & 7u));
    if (ink) g_fb->bytes[off] |= mask;
    else     g_fb->bytes[off] &= (uint8_t)(~mask);
}

void k_fb_hline(uint8_t x, uint8_t y, uint8_t len, uint8_t ink) {
    while (len--) k_fb_set_px(x++, y, ink);
}

void k_fb_vline(uint8_t x, uint8_t y, uint8_t len, uint8_t ink) {
    while (len--) k_fb_set_px(x, y++, ink);
}

void k_fb_fill_rect(uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint8_t ink) {
    while (h--) k_fb_hline(x, y++, w, ink);
}

void k_fb_stroke_rect(uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint8_t ink) {
    k_fb_hline(x, y, w, ink);
    k_fb_hline(x, (uint8_t)(y + h - 1u), w, ink);
    k_fb_vline(x, y, h, ink);
    k_fb_vline((uint8_t)(x + w - 1u), y, h, ink);
}

void k_fb_draw_box(uint8_t x, uint8_t y, uint8_t w, uint8_t h) {
    k_fb_fill_rect((uint8_t)(x + 1u), (uint8_t)(y + 1u), (uint8_t)(w - 2u), (uint8_t)(h - 2u), 0u);
    k_fb_hline((uint8_t)(x + 1u), y, (uint8_t)(w - 2u), 1u);
    k_fb_hline((uint8_t)(x + 1u), (uint8_t)(y + h - 1u), (uint8_t)(w - 2u), 1u);
    k_fb_vline(x, (uint8_t)(y + 1u), (uint8_t)(h - 2u), 1u);
    k_fb_vline((uint8_t)(x + w - 1u), (uint8_t)(y + 1u), (uint8_t)(h - 2u), 1u);
}

void k_fb_draw_menu_frame(void) {
    uint8_t i;
    k_fb_stroke_rect(0u, 0u, 96u, 64u, 1u);
    k_fb_stroke_rect(2u, 2u, 92u, 60u, 1u);
    for (i = 1u; i < 95u; i = (uint8_t)(i + (i == 1u ? 5u : (i >= 88u ? 4u : 6u)))) {
        k_fb_set_px(i, 1u, 1u); k_fb_set_px(i, 62u, 1u);
    }
    for (i = 6u; i < 58u; i = (uint8_t)(i + 6u)) {
        k_fb_set_px(1u, i, 1u); k_fb_set_px(94u, i, 1u);
    }
}

void k_fb_blit_tile(uint8_t col, uint8_t row, const uint8_t *tile8) {
    uint16_t off = (uint16_t)(((uint16_t)row << 6) + ((uint16_t)row << 5) + col);
    uint8_t r;
    for (r = 0u; r < 8u; r++) {
        g_fb->bytes[off] = tile8[r];
        off = (uint16_t)(off + 12u);
    }
}

void k_fb_blit_1bpp(int16_t dx, int16_t dy, const uint8_t *src, uint8_t w, uint8_t h, uint8_t or_mode) {
    uint8_t stride = (uint8_t)((w + 7u) >> 3);
    uint8_t r, c;
    for (r = 0u; r < h; r++) {
        int16_t py = dy + (int16_t)r;
        if (py < 0 || py >= 64) continue;
        for (c = 0u; c < w; c++) {
            int16_t px = dx + (int16_t)c;
            uint8_t bit;
            if (px < 0 || px >= 96) continue;
            bit = (uint8_t)((src[(uint16_t)r * stride + (c >> 3)] >> (7u - (c & 7u))) & 1u);
            if (!or_mode || bit) k_fb_set_px((uint8_t)px, (uint8_t)py, bit);
        }
    }
}

static uint8_t draw_text_impl(uint8_t font_id, uint8_t x, uint8_t y, uint8_t ink, const char *str, uint8_t dry) {
    uint16_t base = font_id ? CND_OFF_FONT_3X5 : CND_OFF_FONT_4X5;
    uint8_t cx = x;
    uint8_t gl[6];
    while (*str) {
        uint8_t ch = (uint8_t)(*str++);
        uint8_t gw, r, c;
        if (ch >= 'a' && ch <= 'z') ch = (uint8_t)(ch - 32u);
        if (ch < 0x20u || ch > 0x5Fu) ch = 0x20u;
        ti84_cndata_read((uint16_t)(base + (uint16_t)(ch - 0x20u) * 6u), gl, 6u);
        gw = gl[0];
        if (!dry) {
            for (r = 0u; r < 5u; r++) {
                uint8_t bits = gl[1u + r];
                for (c = 0u; c < gw; c++) {
                    if (bits & (uint8_t)(0x80u >> c)) k_fb_set_px((uint8_t)(cx + c), (uint8_t)(y + r), ink);
                }
            }
        }
        cx = (uint8_t)(cx + gw + 1u);
    }
    return (cx > x) ? (uint8_t)(cx - x - 1u) : 0u;
}

uint8_t k_draw_text(uint8_t font_id, uint8_t x, uint8_t y, uint8_t ink, const char *str) {
    return draw_text_impl(font_id, x, y, ink, str, 0u);
}

void k_draw_text_c(uint8_t font_id, uint8_t y, uint8_t ink, uint8_t bx, uint8_t bw, const char *str) {
    uint8_t tw = draw_text_impl(font_id, 0u, 0u, ink, str, 1u);
    draw_text_impl(font_id, (tw < bw) ? (uint8_t)(bx + ((bw - tw) >> 1)) : bx, y, ink, str, 0u);
}

void k_u8_to_str(uint8_t val, char *buf) {
    uint8_t p = 0u, d;
    if (val >= 100u) { d = (uint8_t)(val / 100u); val = (uint8_t)(val - d * 100u); buf[p++] = (char)('0' + d); }
    if (p || val >= 10u) { d = (uint8_t)(val / 10u); val = (uint8_t)(val - d * 10u); buf[p++] = (char)('0' + d); }
    buf[p++] = (char)('0' + val);
    buf[p] = '\0';
}

void k_cndata_read(uint16_t off, uint8_t *dst, uint16_t len) {
    ti84_cndata_read(off, dst, len);
}

void k_draw_art(uint16_t cnd_off, int16_t dx, int16_t dy, uint8_t w, uint8_t h, uint8_t or_mode) {
    uint16_t sz = (uint16_t)((w + 7u) >> 3) * (uint16_t)h;
    ti84_cndata_read(cnd_off, g_tmp, sz);
    k_fb_blit_1bpp(dx, dy, g_tmp, w, h, or_mode);
}

void k_present(void) { ti84_lcd_present(g_fb); }

uint8_t k_poll(void) {
    CnState *s = g_cn;
    uint16_t raw = ti84_hw_poll_raw();
    uint8_t cur = (uint8_t)(raw & 0xFFu);
    uint8_t pressed = (uint8_t)(cur & (uint8_t)(~s->held_keys));
    s->held_keys = cur;
    if (raw & 0x0100u) s->exit_req = 1u;
    s->anim_tick++;
    if (cur || !s->save.auto_enabled) {
        s->auto_idle_ticks = 0u;
        s->auto_active = 0u;
        s->auto_quest_picked = 0u;
    } else if (++s->auto_idle_ticks >= CN_AUTO_IDLE_TICKS) {
        s->auto_idle_ticks = CN_AUTO_IDLE_TICKS;
        s->auto_active = 1u;
    }
    return pressed;
}

uint8_t k_rng(uint8_t bound) {
    uint16_t s = g_cn->rng;
    uint16_t v;
    while (s >= 0x11D7u) s = (uint16_t)(s - 0x11D7u);
    v = (uint16_t)(s << 3);
    while (v >= 0x11D7u) v = (uint16_t)(v - 0x11D7u);
    v = (uint16_t)(v + v + (uint16_t)(s << 2) + (uint16_t)(s << 1) + s + 0x0929u);
    while (v >= 0x11D7u) v = (uint16_t)(v - 0x11D7u);
    g_cn->rng = v;
    if (bound <= 1u) return 0u;
    return (uint8_t)((uint8_t)(v & 0xFFu) % bound);
}

void k_beep(uint8_t period, uint8_t cycles) {
    if (g_cn->save.sfx_on) ti84_beep(period, cycles);
}

void k_delay_ms(uint8_t ms) {
    ti84_delay_ms(ms);
}

void k_save_store(void) {
    ti84_save_store((const uint8_t *)&g_cn->save, (uint16_t)sizeof(CnSaveData));
}

uint8_t k_get_tile(uint8_t room, uint8_t r, uint8_t c) {
    uint8_t idx, b;
    if (room < 1u || room > CN_MAX_ROOMS || r >= 8u || c >= 10u) return T_WALL_BLOCK;
    idx = (uint8_t)((r << 3) + (r << 1) + c);
    b = g_fl->room_tiles[room - 1u][idx >> 1];
    return (idx & 1u) ? (uint8_t)(b >> 4) : (uint8_t)(b & 0x0Fu);
}

void k_set_tile(uint8_t room, uint8_t r, uint8_t c, uint8_t tid) {
    uint8_t idx, *p;
    if (room < 1u || room > CN_MAX_ROOMS || r >= 8u || c >= 10u) return;
    idx = (uint8_t)((r << 3) + (r << 1) + c);
    p = &g_fl->room_tiles[room - 1u][idx >> 1];
    if (idx & 1u) *p = (uint8_t)((*p & 0x0Fu) | ((tid & 0x0Fu) << 4));
    else          *p = (uint8_t)((*p & 0xF0u) | (tid & 0x0Fu));
}

uint8_t k_is_solid(uint8_t tid) {
    return (tid >= T_WALL_H && tid <= T_PILLAR) || tid == T_FAIRY_CAGE;
}

void k_reveal_3x3(uint8_t cr, uint8_t cc) {
    int8_t dr, dc;
    for (dr = -1; dr <= 1; dr++) {
        for (dc = -1; dc <= 1; dc++) {
            int8_t nr = (int8_t)cr + dr;
            int8_t nc = (int8_t)cc + dc;
            if (nr >= 0 && nr < 8 && nc >= 0 && nc < 10) {
                uint8_t idx = (uint8_t)(nr * 10 + nc);
                g_fl->fog_vis[idx >> 3] |= (uint8_t)(1u << (idx & 7u));
            }
        }
    }
}

uint8_t k_find_mon_at(uint8_t room, uint8_t r, uint8_t c) {
    uint8_t i;
    for (i = 0u; i < 12u; i++) {
        const CnMonster *m = &g_cn->mons[i];
        if (m->cid && m->room == room &&
            r >= m->r && r < (uint8_t)(m->r + m->h) &&
            c >= m->c && c < (uint8_t)(m->c + m->w)) {
            return i;
        }
    }
    return 0xFFu;
}

void k_vfx_add(uint8_t kind, int8_t x, int8_t y, uint8_t dur, uint8_t param, const char *txt) {
    uint8_t i;
    for (i = 0u; i < 6u; i++) {
        CnVfx *v = &g_cn->vfx[i];
        if (v->kind == VFX_NONE) {
            v->kind = kind; v->x = x; v->y = y;
            v->timer = dur; v->max_timer = dur; v->param = param;
            memset(v->text, 0, 5u);
            if (txt) {
                uint8_t j;
                for (j = 0u; j < 4u && txt[j]; j++) v->text[j] = txt[j];
            }
            return;
        }
    }
}

static const uint8_t QUEST_TARGETS[4][10] = {
    {  3u,  4u,  5u,  7u, 10u, 12u, 15u, 18u, 20u, 25u },
    {  2u,  4u,  6u,  9u, 15u, 25u, 38u, 55u, 79u, 99u },
    {  1u,  2u,  3u,  4u,  5u,  6u,  6u,  6u,  7u,  8u },
    {  1u,  2u,  3u,  4u,  5u,  6u,  7u,  8u,  9u,  9u }
};

uint8_t k_quest_target_for(uint8_t qtype, uint8_t level) {
    return QUEST_TARGETS[(qtype - 1u) & 3u][(level > 10u ? 9u : (uint8_t)(level - 1u))];
}

static uint8_t call_overlay(uint8_t ov_id, uint8_t cmd) {
#ifdef CN_NATIVE_BUILD
    switch (ov_id) {
        case OV_MENUS_A:   return ov0_entry(cmd);
        case OV_MENUS_B:   return ov1_entry(cmd);
        case OV_RENDER:    return ov2_entry(cmd);
        case OV_GEN:       return ov3_entry(cmd);
        case OV_STEP:      return ov4_entry(cmd);
        case OV_COMBAT:    return ov5_entry(cmd);
        case OV_MENUS_DUN: return ov6_entry(cmd);
        case OV_ITEMS:     return ov7_entry(cmd);
        case OV_AUTO:      return ov8_entry(cmd);
        default:           return 0u;
    }
#else
    typedef uint8_t (*OvEntryFn)(uint8_t);
    if (ov_id >= 10u) return 0u;
    if (g_cur_ov != ov_id) {
        if (g_ov_len[ov_id] == 0u || g_ov_len[ov_id] > CN_OV_MAX_BYTES) return 0u;
        ti84_cndata_read(g_ov_off[ov_id], (uint8_t *)CN_OV_BASE_ADDR, g_ov_len[ov_id]);
        g_cur_ov = ov_id;
    }
    return ((OvEntryFn)CN_OV_BASE_ADDR)(cmd);
#endif
}

static void flush_vfx(void) {
    if (g_cn->vfx_frames || g_cn->shake_timer) call_overlay(OV_RENDER, OV2_PLAY_VFX);
}

static void kill_hero(void) {
    g_cn->hp = 0u;
    call_overlay(OV_RENDER, OV2_ANIM_DEATH);
    g_cn->screen = SCR_GAME_OVER;
}

static void finish_player_turn(void) {
    CnState *s = g_cn;
    s->turn_count++;
    if (s->hud_msg_timer) s->hud_msg_timer--;
    if (s->atk_turns && --s->atk_turns == 0u) s->temp_atk = 0u;
    if (s->def_turns && --s->def_turns == 0u) s->temp_def = 0u;
    if (s->cloak_turns) s->cloak_turns--;
    if (s->poison_flag && ++s->poison_timer >= 4u) {
        s->poison_timer = 0u;
        if (s->hp) s->hp--;
        k_vfx_add(VFX_FLOAT_TEXT, (int8_t)(s->p_col << 3), (int8_t)(s->p_row << 3), 8u, 0u, "PSN");
        k_beep(160u, 8u);
        s->vfx_frames = 6u;
        flush_vfx();
    }
    if (s->hp) { call_overlay(OV_COMBAT, OV4_MONSTER_TURN); flush_vfx(); }
    if (!s->hp) kill_hero();
}

static void enter_floor(uint8_t fl_num) {
    g_cn->floor_num = fl_num;
    call_overlay(OV_GEN, OV3_GEN_FLOOR);
    call_overlay(OV_COMBAT, OV4_SPAWN_FLOOR);
    call_overlay(OV_ITEMS, OV7_RECALC_EQUIP);
}

static void apply_item_result(uint8_t r) {
    if (r >= OV5_RET_SPELL_FIRE && r <= OV5_RET_SPELL_CHANGE) {
        call_overlay(OV_COMBAT, (uint8_t)(OV4_SPELL_FIRE + (r - OV5_RET_SPELL_FIRE)));
        flush_vfx(); finish_player_turn();
    } else if (r == OV5_RET_TURN_USED) {
        flush_vfx(); finish_player_turn();
    } else if (r == OV5_RET_DESCEND_STAIRS) {
        call_overlay(OV_RENDER, OV2_ANIM_DESCEND);
        enter_floor((uint8_t)(g_cn->floor_num + 1u));
    }
}

int main(void) {
    CnState *s = g_cn;
    uint8_t hdr[44];
    uint8_t i;

    memset(s, 0, sizeof(CnState));
    memset(g_fl, 0, sizeof(CnFloor));
    g_cur_ov = 0xFFu;
    s->rng = 0x05A3u;

    if (!ti84_cndata_init()) return 0;

    ti84_cndata_read(0u, hdr, 44u);
    for (i = 0u; i < 10u; i++) {
        g_ov_off[i] = (uint16_t)hdr[4u + i * 4u] | ((uint16_t)hdr[5u + i * 4u] << 8);
        g_ov_len[i] = (uint16_t)hdr[6u + i * 4u] | ((uint16_t)hdr[7u + i * 4u] << 8);
    }

    if (!ti84_save_load((uint8_t *)&s->save, (uint16_t)sizeof(CnSaveData)) ||
        s->save.magic[0] != 'C' || s->save.magic[1] != 'N' ||
        s->save.magic[2] != 'S' || s->save.magic[3] != '1') {
        memset(&s->save, 0, sizeof(CnSaveData));
        memcpy(s->save.magic, "CNS1", 4u);
        s->save.name_len = 7u;
        memcpy(s->save.name, "PENTARO", 8u);
        memset(s->save.max_unlocked, 1, 4u);
        s->save.sfx_on = 1u;
    }

    s->quest_type = Q_MONSTER;
    s->quest_level = 1u;
    s->screen = SCR_TITLE;

    while (!s->exit_req && s->screen != SCR_EXIT) {
        uint8_t scr = s->screen;
        if (scr <= SCR_STATS) {
            call_overlay(OV_MENUS_A, scr);
        } else if (scr <= SCR_TREE_LOADOUT) {
            call_overlay(OV_MENUS_B, (uint8_t)(scr - SCR_QUEST_MAP));
            if (s->screen == SCR_DUNGEON) enter_floor(1u);
        } else if (scr >= SCR_QUEST_CLEAR && scr <= SCR_GAME_OVER) {
            call_overlay(OV_MENUS_B, (uint8_t)(OV1_QUEST_CLEAR + (scr - SCR_QUEST_CLEAR)));
        } else if (scr == SCR_DUNGEON) {
            uint8_t act;
            call_overlay(OV_RENDER, OV2_RENDER_PRESENT);
            act = s->auto_active ? call_overlay(OV_AUTO, 0u) : call_overlay(OV_STEP, OV3_STEP_INPUT);
            if (act == DUN_RET_ATTACK)          { call_overlay(OV_COMBAT, OV4_PLAYER_ATTACK); flush_vfx(); finish_player_turn(); }
            else if (act == DUN_RET_AUTO_USE_ITEM) {
                uint8_t r = call_overlay(OV_ITEMS, OV7_USE_ITEM);
                if (r == OV5_RET_START_AIM) r = call_overlay(OV_ITEMS, OV7_APPLY_AIM);
                call_overlay(OV_ITEMS, OV7_RECALC_EQUIP);
                apply_item_result(r);
            }
            else if (act == DUN_RET_TURN_DONE)  { flush_vfx(); finish_player_turn(); }
            else if (act == DUN_RET_ROOM_MOVED) { call_overlay(OV_RENDER, OV2_ANIM_ROOM_WIPE); finish_player_turn(); }
            else if (act == DUN_RET_NEXT_FLOOR) { call_overlay(OV_RENDER, OV2_ANIM_DESCEND); enter_floor((uint8_t)(s->floor_num + 1u)); }
            else if (act == DUN_RET_FELL_HOLE)  {
                if (s->hp <= 4u) { kill_hero(); }
                else {
                    s->hp = (uint8_t)(s->hp - 4u); s->shake_timer = 6u;
                    k_vfx_add(VFX_FLOAT_TEXT, (int8_t)(s->p_col * 8u), (int8_t)(s->p_row * 8u), 8u, 0u, "-4");
                    s->vfx_frames = 6u; flush_vfx();
                    call_overlay(OV_RENDER, OV2_ANIM_DESCEND);
                    enter_floor((uint8_t)(s->floor_num + 1u));
                }
            } else if (act == DUN_RET_OPEN_ITEMS) { s->screen = SCR_ITEM_MENU; }
            else if (act == DUN_RET_OPEN_PAUSE)   { s->screen = SCR_PAUSE; }
            else if (act == DUN_RET_PICKUP)       { s->screen = SCR_PICKUP; }
            else if (act == DUN_RET_QUEST_CLEAR)  { call_overlay(OV_RENDER, OV2_ANIM_EXIT); s->screen = SCR_QUEST_CLEAR; }
            else if (act == DUN_RET_PLAYER_DIED)  { kill_hero(); }
        } else if (scr == SCR_ITEM_MENU) {
            uint8_t r = call_overlay(OV_MENUS_DUN, OV6_ITEM_MENU);
            if (r == OV5_RET_USE_ITEM) r = call_overlay(OV_ITEMS, OV7_USE_ITEM);
            if (r == OV5_RET_START_AIM) {
                call_overlay(OV_RENDER, OV2_AIM_LOOP);
                r = s->aim_confirmed ? call_overlay(OV_ITEMS, OV7_APPLY_AIM) : OV5_RET_DONE;
            }
            call_overlay(OV_ITEMS, OV7_RECALC_EQUIP);
            apply_item_result(r);
            if (s->screen == SCR_ITEM_MENU) s->screen = SCR_DUNGEON;
        } else if (scr == SCR_PAUSE) {
            if (call_overlay(OV_MENUS_DUN, OV6_PAUSE_MENU) == OV5_RET_QUIT_TO_GUILD) s->screen = SCR_GUILD;
        } else if (scr == SCR_MAP)        { call_overlay(OV_MENUS_DUN, OV6_FLOOR_MAP); }
        else if (scr == SCR_CHAR_SHEET)   { call_overlay(OV_MENUS_DUN, OV6_CHAR_SHEET); }
        else if (scr == SCR_PICKUP)       { call_overlay(OV_MENUS_DUN, OV6_PICKUP_POPUP); call_overlay(OV_ITEMS, OV7_RECALC_EQUIP); s->screen = SCR_DUNGEON; }
        else { s->screen = SCR_TITLE; }
    }
    return 0;
}
