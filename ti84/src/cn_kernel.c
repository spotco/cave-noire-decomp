/*
 * Cave Noire TI-84 Plus / SE — Direct-Linked Resident Kernel (ti84/src/cn_kernel.c)
 *
 * Exports all `k_*` functions directly to `kernel.map` so every overlay calls
 * kernel services with a single 3-byte Z80 `CALL` (zero indirect-call overhead!).
 */

#include <string.h>
#include "cn_ti84.h"

extern void     ti84_lcd_present(const Ti84FrameBuffer *fb);
extern uint16_t ti84_hw_poll_raw(void);
extern uint8_t  ti84_cndata_init(void);
extern void     ti84_cndata_read(uint16_t offset, uint8_t *dst, uint16_t len);
extern uint8_t  ti84_save_load(uint8_t *buf, uint16_t len);
extern void     ti84_save_store(const uint8_t *buf, uint16_t len);
extern void     ti84_beep(uint8_t period, uint8_t cycles);
extern void     ti84_delay_ms(uint8_t ms);
#ifdef CN_NATIVE_BUILD
static uint16_t ti84_entropy16(void) { return 0x1357u; }
static uint16_t ti84_xorshift16(uint16_t x) {
    if (!x) x = 0xACE1u;
    x ^= (uint16_t)(x << 7); x ^= (uint16_t)(x >> 9); x ^= (uint16_t)(x << 8);
    return x;
}
#else
extern uint16_t ti84_entropy16(void);
extern uint16_t ti84_xorshift16(uint16_t x);
extern void     ti84_blit_bytes(uint8_t *dst, const uint8_t *src, uint8_t stride, uint8_t h, uint8_t or_mode);
#endif

#ifdef CN_NATIVE_BUILD
Ti84FrameBuffer g_fb_mem;
CnState         g_cn_mem;
CnFloor         g_fl_mem;
uint8_t         g_tmp_mem[320];
#endif

static uint8_t  g_cur_ov;
static uint16_t g_ov_tbl[20];
static uint8_t  g_key_latch;
static uint8_t  g_rep_key;
static uint8_t  g_rep_cnt;
static uint8_t  g_ent_cnt;

void k_fb_clear(uint8_t fill_byte) {
    memset(g_fb->bytes, fill_byte, TI84_FB_BYTES);
}

#ifdef CN_NATIVE_BUILD
void k_fb_set_px(uint8_t x, uint8_t y, uint8_t ink) {
    uint16_t off;
    uint8_t mask;
    if (x >= 96u || y >= 64u) return;
    off = (uint16_t)(((uint16_t)y << 3) + ((uint16_t)y << 2) + (x >> 3));
    mask = (uint8_t)(0x80u >> (x & 7u));
    if (ink) g_fb->bytes[off] |= mask;
    else     g_fb->bytes[off] &= (uint8_t)(~mask);
}
#endif

static uint8_t *fb_byte(uint8_t x, uint8_t y) {
    return &g_fb->bytes[(uint16_t)(((uint16_t)y << 3) + ((uint16_t)y << 2) + (x >> 3))];
}

void k_fb_hline(uint8_t x, uint8_t y, uint8_t len, uint8_t ink) {
    if (((x | len) & 7u) == 0u && y < 64u) {
        uint8_t *p = fb_byte(x, y);
        uint8_t v = ink ? 0xFFu : 0x00u;
        len >>= 3;
        while (len--) *p++ = v;
        return;
    }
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
    uint8_t x1 = (uint8_t)(x + 1u), y1 = (uint8_t)(y + 1u);
    uint8_t w2 = (uint8_t)(w - 2u), h2 = (uint8_t)(h - 2u);
    k_fb_fill_rect(x1, y1, w2, h2, 0u);
    k_fb_hline(x1, y, w2, 1u);
    k_fb_hline(x1, (uint8_t)(y + h - 1u), w2, 1u);
    k_fb_vline(x, y1, h2, 1u);
    k_fb_vline((uint8_t)(x + w - 1u), y1, h2, 1u);
}

void k_fb_draw_menu_frame(void) {
    uint8_t i;
    k_fb_stroke_rect(0u, 0u, 96u, 64u, 1u);
    k_fb_stroke_rect(2u, 2u, 92u, 60u, 1u);
    for (i = 6u; i < 94u; i = (uint8_t)(i + 6u)) {
        k_fb_set_px(i, 1u, 1u); k_fb_set_px(i, 62u, 1u);
        if (i < 58u) { k_fb_set_px(1u, i, 1u); k_fb_set_px(94u, i, 1u); }
    }
}

#ifdef CN_NATIVE_BUILD
void k_fb_blit_tile(uint8_t col, uint8_t row, const uint8_t *tile8) {
    uint16_t off = (uint16_t)(((uint16_t)row << 6) + ((uint16_t)row << 5) + col);
    uint8_t r;
    for (r = 0u; r < 8u; r++) {
        g_fb->bytes[off] = tile8[r];
        off = (uint16_t)(off + 12u);
    }
}
#endif

void k_fb_blit_1bpp(int16_t dx, int16_t dy, const uint8_t *src, uint8_t w, uint8_t h, uint8_t or_mode) {
    uint8_t stride = (uint8_t)((w + 7u) >> 3);
    uint8_t r, c;
    if ((((uint16_t)dx | (uint16_t)dy) & 0xFF80u) == 0u && (((uint8_t)dx | w) & 7u) == 0u) {
        uint8_t *dst = fb_byte((uint8_t)dx, (uint8_t)dy);
#ifdef CN_NATIVE_BUILD
        for (r = 0u; r < h; r++) {
            for (c = 0u; c < stride; c++) dst[c] = or_mode ? (uint8_t)(dst[c] | src[c]) : src[c];
            src += stride;
            dst += 12u;
        }
#else
        ti84_blit_bytes(dst, src, stride, h, or_mode);
#endif
        return;
    }
    for (r = 0u; r < h; r++, src += stride) {
        uint8_t py = (uint8_t)((int8_t)dy + (int8_t)r);
        if (py >= 64u) continue;
        for (c = 0u; c < w; c++) {
            uint8_t px = (uint8_t)((int8_t)dx + (int8_t)c);
            uint8_t bit;
            if (px >= 96u) continue;
            bit = (uint8_t)((src[c >> 3] >> (7u - (c & 7u))) & 1u);
            if (!or_mode || bit) k_fb_set_px(px, py, bit);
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
    uint8_t p = 0u, d = 0u;
    while (val >= 100u) { val = (uint8_t)(val - 100u); d++; }
    if (d) buf[p++] = (char)('0' + d);
    d = 0u;
    while (val >= 10u) { val = (uint8_t)(val - 10u); d++; }
    if (p || d) buf[p++] = (char)('0' + d);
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

static uint8_t hw_scan_latch(void) {
    CnState *s = g_cn;
    uint16_t raw = ti84_hw_poll_raw();
    uint8_t cur = (uint8_t)(raw & 0xFFu);
    uint8_t edge = (uint8_t)(cur & (uint8_t)(~s->held_keys));
    g_ent_cnt++;
    if (edge) {
        g_key_latch |= edge;
        s->rng = ti84_xorshift16((uint16_t)(s->rng ^ g_ent_cnt));
    }
    s->held_keys = cur;
    if (raw & 0x0100u) s->exit_req = 1u;
    return cur;
}

uint8_t k_poll(void) {
    CnState *s = g_cn;
    uint8_t cur = hw_scan_latch();
    uint8_t pressed = g_key_latch;
    uint8_t dirs = (uint8_t)(cur & KEY_DIRS);
    g_key_latch = 0u;
    if (!dirs) {
        g_rep_key = 0u;
    } else if (dirs != g_rep_key) {
        g_rep_key = dirs;
        g_rep_cnt = (s->screen == SCR_DUNGEON) ? 9u : 26u;
    } else if (--g_rep_cnt == 0u) {
        pressed |= dirs;
        g_rep_cnt = 4u;
    }
    s->anim_tick++;
    if (cur || pressed || !s->save.auto_enabled) {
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
    uint16_t x = ti84_xorshift16(g_cn->rng);
    g_cn->rng = x;
    if (bound <= 1u) return 0u;
    return (uint8_t)((uint8_t)(x >> 8) % bound);
}

void k_beep(uint8_t period, uint8_t cycles) {
    if (g_cn->save.sfx_on) ti84_beep(period, cycles);
}

void k_delay_ms(uint8_t ms) {
    while (ms) {
        uint8_t step = (ms > 4u) ? 4u : ms;
        ti84_delay_ms(step);
        hw_scan_latch();
        ms = (uint8_t)(ms - step);
    }
}

void k_save_store(void) {
    ti84_save_store((const uint8_t *)&g_cn->save, (uint16_t)sizeof(CnSaveData));
}

static uint8_t *tile_ptr(uint8_t room, uint8_t r, uint8_t c, uint8_t *hi) {
    uint8_t idx;
    if (room < 1u || room > CN_MAX_ROOMS || r >= 8u || c >= 10u) return NULL;
    idx = (uint8_t)((r << 3) + (r << 1) + c);
    *hi = (uint8_t)(idx & 1u);
    return &g_fl->room_tiles[room - 1u][idx >> 1];
}

uint8_t k_get_tile(uint8_t room, uint8_t r, uint8_t c) {
    uint8_t hi;
    uint8_t *p = tile_ptr(room, r, c, &hi);
    if (!p) return T_WALL_BLOCK;
    return hi ? (uint8_t)(*p >> 4) : (uint8_t)(*p & 0x0Fu);
}

void k_set_tile(uint8_t room, uint8_t r, uint8_t c, uint8_t tid) {
    uint8_t hi;
    uint8_t *p = tile_ptr(room, r, c, &hi);
    if (!p) return;
    if (hi) *p = (uint8_t)((*p & 0x0Fu) | ((tid & 0x0Fu) << 4));
    else    *p = (uint8_t)((*p & 0xF0u) | (tid & 0x0Fu));
}

uint8_t k_is_solid(uint8_t tid) {
    return (tid >= T_WALL_H && tid <= T_PILLAR) || tid == T_FAIRY_CAGE;
}

void k_reveal_3x3(uint8_t cr, uint8_t cc) {
    int8_t dr, dc;
    for (dr = -1; dr <= 1; dr++) {
        uint8_t nr = (uint8_t)((int8_t)cr + dr);
        if (nr >= 8u) continue;
        for (dc = -1; dc <= 1; dc++) {
            uint8_t nc = (uint8_t)((int8_t)cc + dc);
            if (nc < 10u) {
                uint8_t idx = (uint8_t)((nr << 3) + (nr << 1) + nc);
                g_fl->fog_vis[idx >> 3] |= (uint8_t)(1u << (idx & 7u));
            }
        }
    }
}

uint8_t k_find_mon_at(uint8_t room, uint8_t r, uint8_t c) {
    uint8_t i;
    const CnMonster *m = g_cn->mons;
    for (i = 0u; i < 12u; i++, m++) {
        if (m->cid && m->room == room &&
            (uint8_t)(r - m->r) < m->h &&
            (uint8_t)(c - m->c) < m->w) {
            return i;
        }
    }
    return 0xFFu;
}

void k_vfx_add(uint8_t kind, int8_t x, int8_t y, uint8_t dur, uint8_t param, const char *txt) {
    uint8_t i, j;
    for (i = 0u; i < 6u; i++) {
        CnVfx *v = &g_cn->vfx[i];
        if (v->kind == VFX_NONE) {
            v->kind = kind; v->x = x; v->y = y;
            v->timer = dur; v->max_timer = dur; v->param = param;
            j = 0u;
            if (txt) { while (j < 4u && txt[j]) { v->text[j] = txt[j]; j++; } }
            v->text[j] = '\0';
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
        uint16_t off = g_ov_tbl[(uint8_t)(ov_id << 1)];
        uint16_t len = g_ov_tbl[(uint8_t)((ov_id << 1) + 1u)];
        if (len == 0u || len > CN_OV_MAX_BYTES) return 0u;
        ti84_cndata_read(off, (uint8_t *)CN_OV_BASE_ADDR, len);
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
    if (s->hp && !s->cloak_turns) {
        const CnMonster *m = s->mons;
        uint8_t i = 12u;
        while (i--) {
            if (m->cid && m->room == s->p_room && !(m->flags & MFLAG_PASSIVE)) {
                call_overlay(OV_COMBAT, OV4_MONSTER_TURN);
                flush_vfx();
                break;
            }
            m++;
        }
    }
    if (!s->hp) kill_hero();
}

static void enter_floor(uint8_t fl_num) {
    g_cn->rng ^= ti84_entropy16();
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

    memset(s, 0, sizeof(CnState));
    memset(g_fl, 0, sizeof(CnFloor));
    g_cur_ov = 0xFFu;
    s->rng = ti84_entropy16();

    if (!ti84_cndata_init()) return 0;

    ti84_cndata_read(4u, (uint8_t *)g_ov_tbl, 40u);

    if (!ti84_save_load((uint8_t *)&s->save, (uint16_t)sizeof(CnSaveData)) ||
        *(const uint16_t *)&s->save.magic[0] != 0x4E43u ||
        *(const uint16_t *)&s->save.magic[2] != 0x3153u) {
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
            switch (act) {
                case DUN_RET_ATTACK:
                    call_overlay(OV_COMBAT, OV4_PLAYER_ATTACK); flush_vfx(); finish_player_turn(); break;
                case DUN_RET_AUTO_USE_ITEM: {
                    uint8_t r = call_overlay(OV_ITEMS, OV7_USE_ITEM);
                    if (r == OV5_RET_START_AIM) r = call_overlay(OV_ITEMS, OV7_APPLY_AIM);
                    call_overlay(OV_ITEMS, OV7_RECALC_EQUIP);
                    apply_item_result(r);
                    break;
                }
                case DUN_RET_TURN_DONE:  flush_vfx(); finish_player_turn(); break;
                case DUN_RET_ROOM_MOVED: call_overlay(OV_RENDER, OV2_ANIM_ROOM_WIPE); finish_player_turn(); break;
                case DUN_RET_NEXT_FLOOR: call_overlay(OV_RENDER, OV2_ANIM_DESCEND); enter_floor((uint8_t)(s->floor_num + 1u)); break;
                case DUN_RET_FELL_HOLE:
                    if (s->hp <= 4u) { kill_hero(); }
                    else {
                        s->hp = (uint8_t)(s->hp - 4u); s->shake_timer = 6u;
                        k_vfx_add(VFX_FLOAT_TEXT, (int8_t)(s->p_col << 3), (int8_t)(s->p_row << 3), 8u, 0u, "-4");
                        s->vfx_frames = 6u; flush_vfx();
                        call_overlay(OV_RENDER, OV2_ANIM_DESCEND);
                        enter_floor((uint8_t)(s->floor_num + 1u));
                    }
                    break;
                case DUN_RET_OPEN_ITEMS:  s->screen = SCR_ITEM_MENU; break;
                case DUN_RET_OPEN_PAUSE:  s->screen = SCR_PAUSE; break;
                case DUN_RET_PICKUP:      s->screen = SCR_PICKUP; break;
                case DUN_RET_QUEST_CLEAR: call_overlay(OV_RENDER, OV2_ANIM_EXIT); s->screen = SCR_QUEST_CLEAR; break;
                case DUN_RET_PLAYER_DIED: kill_hero(); break;
                default: break;
            }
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
