/*
 * Cave Noire TI-84 Plus / SE — Overlay 2: Live Dungeon Renderer, HUD & Full VFX
 * (ti84/src/ov2_render.c)
 *
 * Linked at 0xA800..0xBFFF (<= 6,144 B, zero mutable globals).
 * Renders:
 *   - 10x8 room (80x64) with active theme tiles, dark-room fog, glowing monster eyes
 *   - Floor items & closed chests
 *   - All 26 monster classes at true 1x1 / 2x1 / 1x2 / 2x2 footprints with 2-frame idle
 *   - Pentaro / Hinako hero (normal, cloak, dead, cheering poses)
 *   - Right-hand 16x64 HUD matching approved `ti84/design/03_dungeons_all_4_themes.png`
 *   - ALL 1-bit animations: floating damage/miss/heal/poison numbers, sword slash arc,
 *     flashing monster reticule + screen shake, Fire/Blaze burst rings, Lamplit/Orb
 *     light waves, death dissolve sparkles, room wipe, stairs descend, exit ascend,
 *     hero death collapse, and interactive spell/item aiming cursor!
 */

#include "cn_ti84.h"

#ifdef CN_NATIVE_BUILD
#define OV_ENTRY_FN ov2_entry
#else
#define OV_ENTRY_FN ov_entry
#endif

static uint8_t is_cell_lit(uint8_t r, uint8_t c) {
    uint8_t rm_bit = (uint8_t)(g_cn->p_room - 1u);
    uint8_t idx;
    if ((g_fl->dark_mask & (uint16_t)(1u << rm_bit)) == 0u) return 1u;
    idx = (uint8_t)((r << 3) + (r << 1) + c);
    return (g_fl->fog_vis[idx >> 3] & (uint8_t)(1u << (idx & 7u))) != 0u;
}

static void render_dungeon_base(void) {
    CnState *s = g_cn;
    CnFloor *fl = g_fl;
    uint8_t r, c, i;
    uint8_t anim_f = (uint8_t)((s->anim_tick >> 2) & 1u);
    char num[6];

    for (r = 0u; r < 8u; r++) {
        for (c = 0u; c < 10u; c++) {
            uint8_t tid = is_cell_lit(r, c) ? k_get_tile(s->p_room, r, c) : T_FOG;
            k_fb_blit_tile(c, r, fl->tiles_gfx[tid]);
        }
    }

    for (i = 0u; i < CN_MAX_FLOOR_ITEMS; i++) {
        const CnFloorItem *it = &fl->items[i];
        uint8_t ir, ic, spr_id;
        if (it->room != s->p_room || it->item_id == 0u) continue;
        ir = (uint8_t)(it->rc >> 4);
        ic = (uint8_t)(it->rc & 0x0Fu);
        if (!is_cell_lit(ir, ic)) continue;
        spr_id = (it->item_id & CHEST_CLOSED_BIT) ? 0u : (uint8_t)(it->item_id & 0x7Fu);
        k_draw_art((uint16_t)(CND_OFF_ITEMS_8X8 + (uint16_t)spr_id * 8u), (int16_t)(ic * 8u), (int16_t)(ir * 8u), 8u, 8u, 0u);
    }

    for (i = 0u; i < 12u; i++) {
        const CnMonster *m = &s->mons[i];
        CnMonMeta meta;
        if (m->cid == 0u || m->room != s->p_room) continue;
        if (m->flags & MFLAG_HURT_FLASH) continue;
        if (!is_cell_lit(m->r, m->c)) {
            k_draw_art((uint16_t)(CND_OFF_UI_ICONS + UI_OFF_FOG_EYES), (int16_t)(m->c * 8u), (int16_t)(m->r * 8u), 8u, 8u, 0u);
            continue;
        }
        if (m->flags & MFLAG_MIMIC_HIDDEN) {
            k_draw_art(CND_OFF_ITEMS_8X8, (int16_t)(m->c * 8u), (int16_t)(m->r * 8u), 8u, 8u, 0u);
            continue;
        }
        k_cndata_read((uint16_t)(CND_OFF_MON_META + (uint16_t)(m->cid - 2u) * 16u), (uint8_t *)&meta, 16u);
        k_draw_art(anim_f ? meta.f1_off : meta.f0_off, (int16_t)(m->c * 8u), (int16_t)(m->r * 8u),
                    (uint8_t)(meta.w_cells * 8u), (uint8_t)(meta.h_cells * 8u), 0u);
    }

    {
        uint8_t pose = s->hero_dead_pose ? s->hero_dead_pose
                                         : (uint8_t)((s->cloak_turns ? 4u : 0u) + (s->p_facing & 3u));
        uint16_t hoff = (uint16_t)(CND_OFF_HEROES_8X8 + ((uint16_t)s->save.hero_gender * 10u + pose) * 8u);
        k_draw_art(hoff, (int16_t)(s->p_col * 8u), (int16_t)(s->p_row * 8u), 8u, 8u, 0u);
    }

    /* Right-hand 16x64 HUD */
    k_fb_fill_rect(80u, 0u, 16u, 64u, 0u);
    k_fb_vline(80u, 0u, 64u, 1u);

    k_fb_fill_rect(82u, 1u, 13u, 7u, 1u);
    num[0] = 'B';
    k_u8_to_str(s->floor_num, &num[1]);
    if (s->floor_num < 10u) { num[2] = 'F'; num[3] = '\0'; }
    k_draw_text_c(1u, 2u, 0u, 82u, 13u, num);

    k_draw_art((uint16_t)(CND_OFF_UI_ICONS + UI_OFF_HEART), 82, 11, 5u, 5u, 1u);
    k_u8_to_str(s->hp, num);
    k_draw_text(1u, (s->hp < 10u) ? 90u : 88u, 11u, 1u, num);
    k_fb_stroke_rect(82u, 18u, 13u, 4u, 1u);
    if (s->hp && s->max_hp) {
        uint8_t fw = (uint8_t)(((uint16_t)s->hp * 11u) / s->max_hp);
        if (fw == 0u) fw = 1u;
        if (fw > 11u) fw = 11u;
        k_fb_fill_rect(83u, 19u, fw, 2u, 1u);
    }

    {
        static const uint8_t QICON[4] = { UI_OFF_SKULL, UI_OFF_COIN, UI_OFF_ORB, UI_OFF_FAIRY };
        k_draw_art((uint16_t)(CND_OFF_UI_ICONS + QICON[(s->quest_type - 1u) & 3u]), 82, 26, 5u, 5u, 1u);
        k_u8_to_str(s->quest_prog, num);
        k_draw_text(1u, (s->quest_prog < 10u) ? 91u : 88u, 26u, 1u, num);
        num[0] = '/';
        k_u8_to_str(s->quest_target, &num[1]);
        k_draw_text(1u, 84u, 33u, 1u, num);
    }

    k_fb_hline(82u, 40u, 13u, 1u);

    {
        const char *badge = NULL;
        uint8_t eff_atk = (uint8_t)(s->base_atk + s->sword_bonus + s->temp_atk);
        uint8_t eff_def = (uint8_t)(s->base_def + s->shield_bonus + s->temp_def);
        if (s->hud_msg_timer)                    badge = s->hud_msg;
        else if (s->quest_complete)              badge = "EXIT";
        else if (s->warning_flags & WARN_CRACK)  badge = "!!";
        else if (s->warning_flags & WARN_SECRET) badge = "?";
        else if (s->poison_flag)                 badge = "PSN";
        else if (s->auto_active)                 badge = "AUT";
        else if (s->cloak_turns)                 badge = "CLK";
        else if (s->atk_turns)                   badge = "ATK+";
        else if (s->def_turns)                   badge = "DEF+";

        if (badge) {
            uint8_t bx = (badge[0] && badge[1] && badge[2] && badge[3]) ? 81u : 82u;
            uint8_t bw = (bx == 81u) ? 15u : 13u;
            k_fb_fill_rect(bx, 43u, bw, 7u, 1u);
            k_draw_text_c(1u, 44u, 0u, bx, bw, badge);
            num[0] = 'A'; k_u8_to_str(eff_atk, &num[1]);
            k_draw_text(1u, 83u, 56u, 1u, num);
        } else {
            num[0] = 'A'; k_u8_to_str(eff_atk, &num[1]);
            k_draw_text(1u, 83u, 43u, 1u, num);
            num[0] = 'D'; k_u8_to_str(eff_def, &num[1]);
            k_draw_text(1u, 83u, 50u, 1u, num);
            if (s->keys) {
                k_draw_art((uint16_t)(CND_OFF_UI_ICONS + UI_OFF_KEY), 83, 56, 5u, 5u, 1u);
                k_u8_to_str(s->keys, num);
                k_draw_text(1u, 90u, 56u, 1u, num);
            } else {
                num[0] = 'L'; num[1] = 'V';
                if (s->quest_level >= 10u) { num[2] = 'M'; num[3] = '\0'; }
                else k_u8_to_str(s->quest_level, &num[2]);
                k_draw_text(1u, 82u, 57u, 1u, num);
            }
        }
    }
}

static void draw_and_tick_vfx(void) {
    uint8_t i;
    for (i = 0u; i < 6u; i++) {
        CnVfx *v = &g_cn->vfx[i];
        uint8_t el;
        if (v->kind == VFX_NONE || v->timer == 0u) continue;
        el = (uint8_t)(v->max_timer - v->timer);

        if (v->kind == VFX_FLOAT_TEXT) {
            int8_t fy = (int8_t)(v->y - (int8_t)(el >> 1));
            int8_t fx = v->x;
            uint8_t len = 0u, tw;
            while (v->text[len] && len < 4u) len++;
            tw = (uint8_t)(len * 4u + 1u);
            if (fx < 2) fx = 2;
            if ((uint8_t)(fx + tw + 3u) > 79u) fx = (int8_t)(76u - tw);
            if (fy < 2) fy = 2;
            k_fb_fill_rect((uint8_t)(fx - 2), (uint8_t)(fy - 2), (uint8_t)(tw + 3u), 9u, 0u);
            k_fb_stroke_rect((uint8_t)(fx - 2), (uint8_t)(fy - 2), (uint8_t)(tw + 3u), 9u, 1u);
            k_draw_text(1u, (uint8_t)fx, (uint8_t)fy, 1u, v->text);
        } else if (v->kind == VFX_SLASH) {
            uint8_t k;
            for (k = 0u; k < 8u; k++) {
                if (k <= (uint8_t)(el * 2u + 2u)) {
                    uint8_t px = (uint8_t)(v->x + k);
                    uint8_t py = (v->param & 1u) ? (uint8_t)(v->y + 7u - k) : (uint8_t)(v->y + k);
                    k_fb_set_px(px, py, 0u);
                    if (py > 0u) k_fb_set_px(px, (uint8_t)(py - 1u), 1u);
                    if (px < 79u) k_fb_set_px((uint8_t)(px + 1u), py, 1u);
                }
            }
        } else if (v->kind == VFX_RETICULE) {
            if ((el & 1u) == 0u) {
                uint8_t rx = (uint8_t)v->x, ry = (uint8_t)v->y;
                k_fb_stroke_rect(rx, ry, 8u, 8u, 1u);
                k_fb_hline((uint8_t)(rx + 2u), (uint8_t)(ry + 3u), 4u, 0u);
                k_fb_vline((uint8_t)(rx + 3u), (uint8_t)(ry + 2u), 4u, 0u);
            }
        } else if (v->kind == VFX_BURST) {
            uint8_t rad = (uint8_t)(el * 2u + 2u);
            int8_t bx = (int8_t)(v->x - (int8_t)rad);
            int8_t by = (int8_t)(v->y - (int8_t)rad);
            uint8_t bw = (uint8_t)(rad * 2u);
            if (bx < 0) bx = 0;
            if (by < 0) by = 0;
            if (bx + bw > 79) bw = (uint8_t)(79 - bx);
            k_fb_stroke_rect((uint8_t)bx, (uint8_t)by, bw, (uint8_t)(rad * 2u), 1u);
            if (rad > 3u && bw > 2u) {
                k_fb_stroke_rect((uint8_t)(bx + 1), (uint8_t)(by + 1), (uint8_t)(bw - 2u), (uint8_t)(rad * 2u - 2u), 0u);
            }
        } else if (v->kind == VFX_LIGHT_RING) {
            uint8_t rad = (uint8_t)(el * 3u + 3u);
            uint8_t cx = (uint8_t)v->x, cy = (uint8_t)v->y;
            if (cx >= rad) k_fb_set_px((uint8_t)(cx - rad), cy, 1u);
            if ((uint8_t)(cx + rad) < 80u) k_fb_set_px((uint8_t)(cx + rad), cy, 1u);
            k_fb_set_px(cx, (uint8_t)(cy - rad), 1u);
            k_fb_set_px(cx, (uint8_t)(cy + rad), 1u);
        } else if (v->kind == VFX_SPARKLE) {
            uint8_t d = (uint8_t)(el + 1u);
            uint8_t cx = (uint8_t)v->x, cy = (uint8_t)v->y;
            if (cx >= d) {
                k_fb_set_px((uint8_t)(cx - d), (uint8_t)(cy - d), 1u);
                k_fb_set_px((uint8_t)(cx - d), (uint8_t)(cy + d), 1u);
            }
            if ((uint8_t)(cx + d) < 80u) {
                k_fb_set_px((uint8_t)(cx + d), (uint8_t)(cy - d), 1u);
                k_fb_set_px((uint8_t)(cx + d), (uint8_t)(cy + d), 1u);
            }
        }

        v->timer--;
        if (v->timer == 0u) v->kind = VFX_NONE;
    }
}

static void apply_shake(void) {
    uint8_t r, c;
    if (g_cn->shake_timer == 0u) return;
    if (g_cn->shake_timer & 1u) {
        for (r = 0u; r < 64u; r++) {
            uint8_t *row = &g_fb->bytes[(uint16_t)r * 12u];
            for (c = 9u; c > 0u; c--) row[c] = (uint8_t)((row[c] >> 1) | (row[c - 1u] << 7));
            row[0] >>= 1;
        }
    }
    g_cn->shake_timer--;
}

static void play_vfx_frames(void) {
    CnState *s = g_cn;
    uint8_t n = s->vfx_frames;
    if (s->shake_timer > n) n = s->shake_timer;
    s->vfx_frames = 0u;
    while (n-- && !s->exit_req) {
        uint8_t i;
        render_dungeon_base();
        draw_and_tick_vfx();
        apply_shake();
        k_present();
        s->anim_tick++;
        /* Clear temporary monster hurt-flash every other frame */
        for (i = 0u; i < 12u; i++) s->mons[i].flags &= (uint8_t)(~MFLAG_HURT_FLASH);
        k_delay_ms(30u);
        k_poll();
    }
}

static void anim_room_wipe(void) {
    uint8_t step;
    for (step = 1u; step <= 4u; step++) {
        render_dungeon_base();
        k_fb_fill_rect(0u, 0u, (uint8_t)(80u - step * 20u), 64u, 1u);
        k_present();
        k_delay_ms(20u);
    }
}

static void anim_descend(void) {
    uint8_t step;
    k_beep(90u, 6u); k_beep(130u, 8u);
    for (step = 0u; step < 4u; step++) {
        uint8_t inset = (uint8_t)(step * 8u);
        render_dungeon_base();
        k_fb_fill_rect(0u, 0u, 80u, inset, 1u);
        k_fb_fill_rect(0u, (uint8_t)(64u - inset), 80u, inset, 1u);
        k_present();
        k_delay_ms(30u);
    }
}

static void anim_exit(void) {
    uint8_t step;
    k_beep(55u, 6u); k_beep(40u, 8u);
    for (step = 0u; step < 6u; step++) {
        g_cn->hero_dead_pose = 9u; /* cheering rise pose! */
        render_dungeon_base();
        k_fb_stroke_rect((uint8_t)(g_cn->p_col * 8u - step), (uint8_t)(g_cn->p_row * 8u - step),
                          (uint8_t)(8u + step * 2u), (uint8_t)(8u + step * 2u), (step & 1u));
        k_present();
        k_delay_ms(35u);
    }
    g_cn->hero_dead_pose = 0u;
}

static void anim_death(void) {
    uint8_t step;
    k_beep(160u, 12u); k_beep(210u, 14u);
    g_cn->shake_timer = 6u;
    for (step = 0u; step < 8u; step++) {
        g_cn->hero_dead_pose = (step >= 3u) ? 8u : 0u; /* collapse to dead pose 8! */
        render_dungeon_base();
        apply_shake();
        k_present();
        k_delay_ms(40u);
    }
    g_cn->hero_dead_pose = 0u;
}

static void run_aim_loop(void) {
    CnState *s = g_cn;
    s->aim_confirmed = 0u;
    s->aim_r = s->p_row;
    s->aim_c = s->p_col;

    while (!s->exit_req) {
        uint8_t p = k_poll();
        uint8_t ax = (uint8_t)(s->aim_c * 8u);
        uint8_t ay = (uint8_t)(s->aim_r * 8u);

        render_dungeon_base();
        /* Draw blinking targeting box (2x2 for Blaze, 1x1 for Fire/Flight/Boulder/Stairs!) */
        if ((s->anim_tick & 2u) == 0u) {
            uint8_t sz = (s->aim_mode == AIM_BLAZE) ? 16u : 8u;
            k_fb_stroke_rect(ax, ay, sz, sz, 1u);
            k_fb_stroke_rect((uint8_t)(ax + 1u), (uint8_t)(ay + 1u), (uint8_t)(sz - 2u), (uint8_t)(sz - 2u), 0u);
        }
        k_fb_fill_rect(81u, 43u, 15u, 7u, 1u);
        k_draw_text_c(1u, 44u, 0u, 81u, 15u, "AIM");
        k_present();
        k_delay_ms(30u);

        if (s->aim_mode == AIM_FIRE) {
            /* Directional aim: arrows select adjacent direction */
            if (p & KEY_LEFT)  { s->aim_dir = FACE_LEFT;  s->aim_r = s->p_row; s->aim_c = (s->p_col > 0u) ? (uint8_t)(s->p_col - 1u) : 0u; }
            if (p & KEY_RIGHT) { s->aim_dir = FACE_RIGHT; s->aim_r = s->p_row; s->aim_c = (s->p_col < 9u) ? (uint8_t)(s->p_col + 1u) : 9u; }
            if (p & KEY_UP)    { s->aim_dir = FACE_UP;    s->aim_r = (s->p_row > 0u) ? (uint8_t)(s->p_row - 1u) : 0u; s->aim_c = s->p_col; }
            if (p & KEY_DOWN)  { s->aim_dir = FACE_DOWN;  s->aim_r = (s->p_row < 7u) ? (uint8_t)(s->p_row + 1u) : 7u; s->aim_c = s->p_col; }
        } else {
            uint8_t max_r = (s->aim_mode == AIM_BLAZE) ? 6u : 7u;
            uint8_t max_c = (s->aim_mode == AIM_BLAZE) ? 8u : 9u;
            if (p & KEY_LEFT  && s->aim_c > 1u) s->aim_c--;
            if (p & KEY_RIGHT && s->aim_c < (uint8_t)(max_c - 1u)) s->aim_c++;
            if (p & KEY_UP    && s->aim_r > 1u) s->aim_r--;
            if (p & KEY_DOWN  && s->aim_r < (uint8_t)(max_r - 1u)) s->aim_r++;
        }

        if (p & KEY_B) { s->aim_confirmed = 0u; return; }
        if (p & (KEY_A | KEY_START)) { s->aim_confirmed = 1u; return; }
    }
}

uint8_t OV_ENTRY_FN(uint8_t cmd) {
    switch (cmd) {
        case OV2_RENDER_PRESENT:
            render_dungeon_base();
            draw_and_tick_vfx();
            k_present();
            break;
        case OV2_PLAY_VFX:       play_vfx_frames(); break;
        case OV2_ANIM_ROOM_WIPE: anim_room_wipe(); break;
        case OV2_ANIM_DESCEND:   anim_descend(); break;
        case OV2_ANIM_EXIT:      anim_exit(); break;
        case OV2_ANIM_DEATH:     anim_death(); break;
        case OV2_AIM_LOOP:       run_aim_loop(); break;
        default: break;
    }
    return 0u;
}
