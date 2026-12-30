/*
 * Cave Noire — GBDK Bank 18 P3 Screen Transitions & UI Animations
 * (c_src/anim_trans_gb.c)
 *
 * Compiled into ROM Bank 18 (-Wf-bo18). Calls ONLY Bank-0 primitives
 * (GBDK OAM/vmemcpy, core_*, gfx_*, dv_*, gb_sound_*, gb_anim_step_tile_anim_once)
 * — NEVER calls another banked ROM bank directly.
 *
 * ASM Provenance (verified against src/bank_000.asm, src/bank_001.asm & live PyBoy):
 *   - Room-to-Room & Warp ($20) fade : Bank 0 $3073/$307D/$30BB/$30FC/$3103/$312A/$3132
 *   - Initial B1F floor banner       : Bank 0 $08DC-$0913, $196A, $0EC9 (0x2C, 0x4E, 0x3F/0x53)
 *   - Stairs B(N+1)F floor banner    : Bank 0 $0B78-$0B97, $0D87-$0DAD, $0C8A (0x3F/0x53, 120f)
 *   - Hole ($0E/$1E) fall & landing  : Bank 1 $6954/$6976, Bank 0 $0CBF/$0D20/$2265/$3540/$3E4F
 *                                      (15t pause -> 0x42 -> 80f sink -> 120f B NF -> 0x5C + 80t)
 *   - Lava ($19-$1B) burn & sink     : Bank 1 $692C/$696C, Bank 0 $0CD1/$0D48/$2265
 *                                      (0x00 + 0x49 -> 96f slow sink -> P1 $0C13 death)
 *   - Game Over -> Guild fade        : Bank 0 $0A23-$0A47 ($C03D=$04, C=6 28f white fade -> 0x0F)
 *   - Stat Popup ($C125=$0E) roll-up : Bank 1 $5D75-$5E88 + Bank 0 $1066 ($C51C=$40, 1pt/16f,
 *     & Antidote cure countdown        0x63/0x65/0x5A/0x64, Antidote 64f poison cure -> 0x63)
 */

#include <gb/gb.h>
#include <stdint.h>
#include <string.h>
#include "core.h"
#include "dungeon_common.h"
#include "gfx_loader.h"
#include "sound_gb.h"
#include "anim_gb.h"
#include "gen/assets_en.h"

/* Exact Bank 0 $3132 (fade-out) and $312A (fade-in) palette step tables: {BGP/OBP0, OBP1}. */
static const uint8_t FADE_OUT_PAL[4][2] = {
    { 0xE4u, 0xD0u },
    { 0x90u, 0x90u },
    { 0x40u, 0x40u },
    { 0x00u, 0x00u }
};

static const uint8_t FADE_IN_PAL[4][2] = {
    { 0x00u, 0x00u },
    { 0x40u, 0x40u },
    { 0x90u, 0x90u },
    { 0xE4u, 0xD0u }
};

/* Exact Bank 1 $5DF6 per-stat-kind increment SFX (0=HP, 1=MaxHP, 2=Atk, 3=Def, 4=Luck, 5=Anti, 6=HP-B). */
static const uint8_t STAT_INC_SFX[7] = {
    SND_SFX_STAT_UP, /* 0: Heal */
    SND_SFX_HP_UP,   /* 1: MaxHP */
    SND_SFX_STAT_UP, /* 2: Attack / Sword */
    SND_SFX_STAT_UP, /* 3: Defense / Shield */
    SND_SFX_LUCK_UP, /* 4: Lucky */
    SND_SFX_STAT_UP, /* 5: Antidote */
    SND_SFX_STAT_UP  /* 6: Heal-B */
};

/* Exact Bank 1 $4CEE-$4D11 dark-floor glowing-eye OAM table (for Hole landing). */
static const uint8_t TR_DARK_EYE_0[1][4] = { { 0x8Cu, 0x10u, 0x8Cu, 0x30u } };
static const uint8_t TR_DARK_EYE_1[2][4] = {
    { 0x4Au, 0x10u, 0x4Au, 0x30u }, { 0x48u, 0x10u, 0x48u, 0x30u }
};
static const uint8_t TR_DARK_EYE_2[2][4] = {
    { 0x8Cu, 0x30u, 0x46u, 0x00u }, { 0x46u, 0x00u, 0x8Cu, 0x10u }
};
static const uint8_t TR_DARK_EYE_3[4][4] = {
    { 0x4Au, 0x30u, 0x46u, 0x00u }, { 0x46u, 0x00u, 0x4Au, 0x10u },
    { 0x48u, 0x30u, 0x46u, 0x00u }, { 0x46u, 0x00u, 0x48u, 0x10u }
};

static uint8_t tr_divmod10(uint8_t val, uint8_t *out_ones) {
    uint8_t tens = 0u;
    while (val >= 10u) {
        val = (uint8_t)(val - 10u);
        tens++;
    }
    *out_ones = val;
    return tens;
}

static void tr_set_oam(uint8_t idx, uint8_t y, uint8_t x, uint8_t tile, uint8_t attr) {
    AnimOamEntry *e = &g_oam_next[idx];
    e->y    = y;
    e->x    = x;
    e->tile = tile;
    e->attr = attr;
}

static void tr_hide_oam(uint8_t idx) {
    AnimOamEntry *e = &g_oam_next[idx];
    e->y = 0u;
    e->x = 0u;
}

static void tr_commit_oam(void) {
    memcpy((void *)shadow_OAM, g_oam_next, (uint16_t)g_anim_sh.oam_hi_water << 2);
}

static void tr_stage_palettes(uint8_t bgp, uint8_t obp0, uint8_t obp1) {
    disable_interrupts();
    g_vbl_bgp       = bgp;
    g_vbl_obp0      = obp0;
    g_vbl_obp1      = obp1;
    g_vbl_pal_dirty = 1u;
    enable_interrupts();
}

static void tr_stage_scroll(uint8_t scy, uint8_t scx) {
    disable_interrupts();
    g_vbl_scy          = scy;
    g_vbl_scx          = scx;
    g_vbl_scroll_dirty = 1u;
    enable_interrupts();
}

static void tr_hud_write_two_digits(uint16_t addr, uint8_t val) {
    uint8_t buf[2];
    uint8_t ones;
    uint8_t tens = tr_divmod10(val, &ones);
    buf[0] = (tens > 0u) ? (uint8_t)(0x9Eu + tens) : 0x00u;
    buf[1] = (uint8_t)(0x9Eu + ones);
    vmemcpy((uint8_t *)addr, buf, 2u);
}

/* Update HUD center portrait ($9A0A..$9A2C): mode 0 = hero/poison, mode 2 = monster ($92..$95). */
static void tr_hud_write_center(uint8_t mode, uint8_t poison_turns) {
    uint8_t top[2];
    uint8_t bot[3];
    uint8_t base;

    if (mode == 2u) {
        base   = 0x92u;
        bot[2] = (poison_turns > 0u) ? (uint8_t)(0x9Eu + poison_turns) : 0x00u;
    } else if (poison_turns > 0u) {
        base   = 0x96u;
        bot[2] = (uint8_t)(0x9Eu + poison_turns);
    } else {
        base   = 0x8Eu;
        bot[2] = 0x00u;
    }
    top[0] = base;
    top[1] = (uint8_t)(base + 2u);
    bot[0] = (uint8_t)(base + 1u);
    bot[1] = (uint8_t)(base + 3u);
    vmemcpy((uint8_t *)0x9A0Au, top, 2u);
    vmemcpy((uint8_t *)0x9A2Au, bot, 3u);
}

/* Exact Bank 0 Call_000_2265_ClearTileRowPair ($2265-$2297):
 * atomically stages bottom-up row pair erase (`rem` in 1..16 -> row `16 - rem`)
 * of the player's 8x16 sprite tiles into VBlank ISR (`g_vbl_clr_addr`).
 */
static void tr_clear_player_tile_row_pair(uint8_t facing, uint8_t cloaked, uint8_t rem) {
    uint16_t addr;
    if (rem == 0u || rem > 16u) {
        return;
    }
    addr = (uint16_t)((cloaked != 0u ? 0x8300u : 0x8000u) +
                      ((uint16_t)(facing & 3u) << 6) +
                      ((uint16_t)(16u - rem) << 1));
    disable_interrupts();
    g_vbl_clr_addr = addr;
    enable_interrupts();
}

static void tr_hud_write_buff(uint8_t active_buff, uint8_t buff_turns) {
    uint8_t top[3];
    uint8_t bot[3];
    if (active_buff != 0u) {
        top[0] = 0xA8u; top[1] = 0xAAu;
        bot[0] = 0xA9u; bot[1] = 0xABu;
    } else {
        top[0] = 0x00u; top[1] = 0x00u;
        bot[0] = 0x00u; bot[1] = 0x00u;
    }
    if (buff_turns > 0u) {
        uint8_t ones;
        uint8_t tens = tr_divmod10(buff_turns, &ones);
        top[2] = (tens > 0u) ? (uint8_t)(0x9Eu + tens) : 0x00u;
        bot[2] = (uint8_t)(0x9Eu + ones);
    } else {
        top[2] = 0x00u;
        bot[2] = 0x00u;
    }
    vmemcpy((uint8_t *)0x9A0Du, top, 3u);
    vmemcpy((uint8_t *)0x9A2Du, bot, 3u);
}

static void tr_hide_reticule_oam(void) {
    uint8_t i;
    for (i = 2u; i < 40u; i++) {
        uint8_t t = g_oam_next[i].tile;
        if (g_oam_next[i].y != 0u &&
            (t == 0x2Cu || t == 0x2Eu || t == 0x56u || t == 0x58u)) {
            tr_hide_oam(i);
        }
    }
}

static void tr_snapshot_monsters(const GameModel *m, uint8_t room_id) {
    uint8_t i;
    g_anim_sh.vis_mon_cnt = 0u;
    for (i = 0u; i < DUNGEON_MAX_MONSTERS && g_anim_sh.vis_mon_cnt < ANIM_MAX_VIS_MONSTERS; i++) {
        const MonsterSlot *ms = &m->combat.monsters[i];
        if (ms->class_id >= 2u && ms->class_id < 28u && ms->room_id == room_id) {
            VisMonster *vm = &g_anim_sh.vis_mons[g_anim_sh.vis_mon_cnt++];
            vm->slot       = i;
            vm->class_id   = ms->class_id;
            vm->row        = ms->row;
            vm->col        = ms->col;
            vm->anim_state = ms->anim_state;
            vm->anim_mask  = ms->anim_mask;
        }
    }
}

/* Render new-floor Hole landing room frame (stunned player $24/$26, shake, or '4' digit).
 *   mode 0 = stunned $24/$26, mode 1 = stunned + dx shake, mode 2 = floating '4' digit
 */
static void tr_render_hole_landing_frame(const GameModel *m, uint8_t mode, int8_t dx) {
    uint8_t py = (uint8_t)(m->dungeon.player_row * 16u + 16u);
    uint8_t px = (uint8_t)(m->dungeon.player_col * 16u + 8u);
    uint8_t oam_idx = 4u;
    uint8_t i;

    if (mode == 2u) {
        tr_hide_oam(0u);
        tr_set_oam(1u, py, (uint8_t)(px + 4u), (uint8_t)(0x10u + (4u << 1)), 0x10u);
    } else {
        uint8_t sx = (mode == 1u) ? (uint8_t)((int16_t)px + (int16_t)dx) : px;
        tr_set_oam(0u, py, sx, 0x24u, 0x00u);
        tr_set_oam(1u, py, (uint8_t)(sx + 8u), 0x26u, 0x00u);
    }

    if (g_anim_sh.vis_fl_tens > 0u) {
        tr_set_oam(2u, 0x90u, 0x90u, (uint8_t)(0x10u + (g_anim_sh.vis_fl_tens << 1)), 0x10u);
    } else {
        tr_hide_oam(2u);
    }
    tr_set_oam(3u, 0x90u, 0x98u, (uint8_t)(0x10u + (g_anim_sh.vis_fl_ones << 1)), 0x10u);

    for (i = 0u; i < g_anim_sh.vis_mon_cnt; i++) {
        const VisMonster *vm = &g_anim_sh.vis_mons[i];
        uint8_t cid = vm->class_id;
        uint8_t part_count;
        uint8_t anim_idx;
        uint8_t base_tile;
        uint8_t rec[20];
        uint8_t p;
        const DungeonRoom *rm = NULL;

        if (cid < 2u || cid >= 28u) {
            continue;
        }
        if (m->dungeon.is_dark_floor != 0u &&
            m->dungeon.active_room >= 1u &&
            m->dungeon.active_room <= m->dungeon.room_count) {
            rm = &m->dungeon.rooms[m->dungeon.active_room - 1u];
        }
        part_count = (uint8_t)(cn_monster_size_tier(cid) >> 1);
        base_tile  = g_monster_vram_base[cid];
        if (part_count == 0u || part_count > 4u || (uint8_t)(oam_idx + (uint8_t)(part_count << 1)) > 40u) {
            continue;
        }
        anim_idx = vm->anim_state;
        if ((g_monster_anim_tick & 0x20u) != 0u) {
            anim_idx ^= vm->anim_mask;
        }
        {
            uint16_t rec_addr = gfx_read_bank_u16(ASSET_BANK_2, (uint16_t)(0x5FB2u + ((uint16_t)anim_idx << 1)));
            gfx_read_bank_bytes(ASSET_BANK_2, rec_addr, rec, (uint16_t)(part_count * 5u));
        }
        for (p = 0u; p < part_count; p++) {
            uint8_t cr = (uint8_t)(vm->row + rec[p * 5u + 0u]);
            uint8_t cc = (uint8_t)(vm->col + rec[p * 5u + 1u]);
            uint8_t sy = (uint8_t)(cr * 16u + 16u);
            uint8_t sx = (uint8_t)(cc * 16u + 8u);
            /* Inline dark-row bitmask check (NO cross-bank call to Bank 8 dungeon_tile_is_dark!). */
            uint8_t is_dk = (uint8_t)(
                rm != NULL && cr < DUNGEON_ROOM_ROWS && cc < DUNGEON_ROOM_COLS &&
                ((rm->dark_rows[cr] & (uint16_t)(1u << cc)) != 0u)
            );
            uint8_t lt, la, rt, ra;
            if (is_dk != 0u) {
                uint8_t grp = (uint8_t)((anim_idx >> 3) & 3u);
                uint8_t rev = (uint8_t)(part_count - 1u - p);
                const uint8_t *e;
                if (grp == 0u)      e = TR_DARK_EYE_0[0];
                else if (grp == 1u) e = TR_DARK_EYE_1[rev & 1u];
                else if (grp == 2u) e = TR_DARK_EYE_2[rev & 1u];
                else                e = TR_DARK_EYE_3[rev & 3u];
                lt = e[0]; la = e[1]; rt = e[2]; ra = e[3];
            } else {
                lt = (uint8_t)(base_tile + rec[p * 5u + 2u]);
                rt = (uint8_t)(base_tile + rec[p * 5u + 3u]);
                la = rec[p * 5u + 4u];
                ra = la;
            }
            tr_set_oam(oam_idx++, sy, sx, lt, la);
            tr_set_oam(oam_idx++, sy, (uint8_t)(sx + 8u), rt, ra);
        }
    }

    if (oam_idx > g_anim_sh.oam_hi_water) {
        g_anim_sh.oam_hi_water = oam_idx;
    }
    for (i = oam_idx; i < g_anim_sh.oam_hi_water; i++) {
        tr_hide_oam(i);
    }
}

/* Draw Stat Popup OAM into g_oam_next using current animated stat values & c518 portrait phase. */
static void tr_draw_stat_two_digits(uint8_t s0, uint8_t y, uint8_t x0, uint8_t x1, uint8_t val) {
    uint8_t ones;
    uint8_t tens = tr_divmod10(val, &ones);
    if (tens > 0u) {
        tr_set_oam(s0, y, x0, (uint8_t)(tens << 1), 0x10u);
    } else {
        tr_hide_oam(s0);
    }
    tr_set_oam((uint8_t)(s0 + 1u), y, x1, (uint8_t)(ones << 1), 0x10u);
}

static void tr_render_stat_popup_oam_ex(const GameModel *m, uint8_t resting_eyes) {
    uint8_t kind = g_trans_anim.aux0;
    uint8_t hp   = m->stats.hp;
    uint8_t mhp  = m->stats.max_hp;
    uint16_t a   = (uint16_t)m->stats.attack + (uint16_t)m->combat.sword_bonus + (uint16_t)m->combat.temp_atk_bonus;
    uint16_t d   = (uint16_t)m->stats.defense + (uint16_t)m->combat.shield_bonus + (uint16_t)m->combat.temp_def_bonus;
    uint8_t atk  = (a > 99u) ? 99u : (uint8_t)a;
    uint8_t def  = (d > 99u) ? 99u : (uint8_t)d;
    uint8_t lck  = m->stats.lucky;
    uint8_t foot_t;
    uint8_t i;
    uint8_t sidx = 12u;

    if (kind == 0u || kind == 6u) {
        hp = g_trans_anim.aux1;
    } else if (kind == 1u) {
        mhp = g_trans_anim.aux1;
        hp  = g_trans_anim.aux3;
    } else if (kind == 2u) {
        atk = g_trans_anim.aux1;
    } else if (kind == 3u) {
        def = g_trans_anim.aux1;
    } else if (kind == 4u) {
        lck = g_trans_anim.aux1;
    }

    tr_draw_stat_two_digits(0u, 0x40u, 0x30u, 0x38u, hp);
    tr_draw_stat_two_digits(2u, 0x40u, 0x48u, 0x50u, mhp);
    tr_draw_stat_two_digits(4u, 0x60u, 0x40u, 0x48u, atk);
    tr_draw_stat_two_digits(6u, 0x80u, 0x40u, 0x48u, def);
    tr_draw_stat_two_digits(8u, 0x60u, 0x88u, 0x90u, lck);

    foot_t = (g_trans_anim.aux4 != 0u) ? 0x1Au : 0x16u;
    tr_set_oam(10u, 0x80u, 0x88u, foot_t, 0x00u);
    tr_set_oam(11u, 0x80u, 0x90u, (uint8_t)(foot_t + 2u), 0x00u);

    for (i = 0u; i < MODEL_NAME_LEN; i++) {
        uint8_t ch = m->profile.name[i];
        if (ch != MODEL_NAME_CHAR_SPACE) {
            tr_set_oam(sidx, 0x20u, (uint8_t)(0x18u + (uint8_t)(i << 3)), (uint8_t)(0x80u + (ch << 1)), 0x00u);
        } else {
            tr_hide_oam(sidx);
        }
        sidx++;
    }

    if (resting_eyes != 0u) {
        /* Exact Bank 1 $5D88 Call_001_5e2b initial resting eyes ($70/$72) */
        tr_set_oam(sidx++, 0x2Cu, 0x7Cu, 0x70u, 0x00u);
        tr_set_oam(sidx++, 0x2Cu, 0x84u, 0x72u, 0x00u);
    } else {
        /* Exact Bank 0 Call_000_1066_CampStatsCommitRedraw: increment c518 and draw 6-sprite reaction */
        g_trans_anim.aux2++;
        {
            uint8_t c518 = g_trans_anim.aux2;
            uint8_t phase = (kind == 6u)
                ? (uint8_t)((c518 & 0x10u) != 0u)
                : (uint8_t)((c518 & 0x08u) != 0u);
            uint16_t tbl_addr = (phase != 0u) ? 0x7E05u : 0x7D7Fu;
            uint16_t rec_addr = gfx_read_bank_u16(ASSET_BANK_3, (uint16_t)(tbl_addr + ((uint16_t)kind << 1)));
            uint8_t buf[24];
            gfx_read_bank_bytes(ASSET_BANK_3, rec_addr, buf, 24u);
            for (i = 0u; i < 6u; i++) {
                uint8_t sy = buf[i * 4u];
                if (sy == 0u) {
                    tr_hide_oam(sidx);
                } else {
                    tr_set_oam(sidx, sy, buf[i * 4u + 1u], buf[i * 4u + 2u], buf[i * 4u + 3u]);
                }
                sidx++;
            }
        }
    }
    for (i = sidx; i < 40u; i++) {
        tr_hide_oam(i);
    }
    g_anim_sh.oam_hi_water = 26u;
}

static void tr_load_floor_banner(uint8_t floor_num, uint8_t obp1) {
    uint8_t ones;
    uint8_t tens = tr_divmod10(floor_num, &ones);
    dv_set_ov_mode(0u);
    core_lcd_off();
    /* Clear only visible BG tilemap ($9800-$9A3F, 576 B) + shadow_OAM so LCD-off
     * duration matches ASM's exact 2-3 VBlanks!
     */
    memset((uint8_t *)0x9800u, 0, 0x0240u);
    memset((void *)shadow_OAM, 0, 160u);
    core_set_scroll(0u, 0u, 7u, 0x90u);
    core_set_palettes(0xE4u, 0xE4u, obp1);
    gfx_execute_command_stream(ASSET_BANK_6, 0x4000u);
    dv_write_bank2_data_blocks(0x4011u);
    *(uint8_t *)0x98E9u = (tens > 0u) ? (uint8_t)(0x10u + tens) : 0x00u;
    *(uint8_t *)0x98EAu = (uint8_t)(0x10u + ones);
    core_lcd_on();
}

static void tr_clear_tilemap_lcd(uint8_t obp1) {
    core_lcd_off();
    memset((uint8_t *)0x9800u, 0, 0x0240u);
    memset((void *)shadow_OAM, 0, 160u);
    core_set_palettes(0xE4u, 0xE4u, obp1);
    core_lcd_on();
}

static void tr_begin_common(uint8_t kind) {
    g_trans_anim.kind     = kind;
    g_trans_anim.subphase = 0u;
    g_trans_anim.timer    = 0u;
    g_trans_anim.step     = 0u;
    g_trans_anim.sub_cnt  = 0u;
    g_trans_anim.vbl_sub  = 0u;
    g_trans_anim.started  = 0u;
    g_trans_anim.last_vbl = VBL_NOW8();
    g_anim_active         = 1u;
}

/* -------------------------------------------------------------------------
 * Non-Dungeon / Cross-Scene Transitions (Loadout -> B1F, Game Over -> Guild)
 * ------------------------------------------------------------------------- */
uint8_t anim_trans_try_start_scene(const GameModel *m, const CnStepResult *res) {
    /* 1. Item Loadout -> B1F Floor-Entry Banner (Bank 0 $08CA-$0913) */
    if (res->prev_scene != SCENE_DUNGEON && res->scene == SCENE_DUNGEON) {
        tr_begin_common(TRANS_ANIM_FLOOR_BANNER_INIT);
        gb_sound_play(SND_STOP_BGM); /* Exact $08CA: 0x2C on A press */
        tr_load_floor_banner(m->current_floor, 0x64u);
        gb_sound_play(SND_SFX_BANNER_BELL); /* Exact $08EB: 0x4E */
        g_trans_anim.timer    = 66u; /* Locks 0x3F/0x53 at f=68 matching ASM $08F0 */
        g_trans_anim.last_vbl = VBL_NOW8();
        return 1u;
    }

    /* 2. Game Over -> Guild white fade (Bank 0 $0A23-$0A47) */
    if (res->prev_scene == SCENE_DUNGEON && res->scene == SCENE_GUILD &&
        m->dungeon.last_world_event == WORLD_EVENT_RETURNED_TO_GUILD) {
        /* Only Game Over (not Quest Clear or Pause Retire) runs $0A35 C=6 white fade */
        tr_begin_common(TRANS_ANIM_GAME_OVER_FADE);
        gb_sound_fade_out(0x04u); /* Exact $0A2D: $C03D = $04 */
        g_trans_anim.step     = 0u;
        g_trans_anim.sub_cnt  = 0u;
        /* Apply step 0 (E4/E4/D0) immediately on press (matching ASM $0A37) */
        tr_stage_palettes(0xE4u, 0xE4u, 0xD0u);
        g_trans_anim.last_vbl = VBL_NOW8();
        return 1u;
    }

    return 0u;
}

/* Shared Lava Burn ($19-$1B) entrypoint (walk-onto-lava & Flight-onto-lava handoff).
 * Exact ASM Bank 0 $0CD1/$0D48: keep pre-move OAM on f=0, stage row 15 erase via
 * g_vbl_clr_addr, stage on-lava OAM in g_oam_next for f=1, play 0x00 + 0x49.
 */
uint8_t anim_trans_start_lava(const GameModel *m) {
    uint8_t lr = m->dungeon.player_row;
    uint8_t lc = m->dungeon.player_col;
    uint8_t lf = m->dungeon.player_facing & 3u;
    uint8_t cloaked = (uint8_t)(g_anim_sh.pre_buff == BUFF_CLOAK);
    uint8_t pt = (uint8_t)(lf << 2);
    if (cloaked != 0u) pt = (uint8_t)(pt + 0x30u);

    tr_begin_common(TRANS_ANIM_LAVA_DEATH);
    g_trans_anim.aux0  = lr;
    g_trans_anim.aux1  = lc;
    g_trans_anim.aux2  = lf;
    g_trans_anim.aux3  = (uint8_t)(lr * 16u + 16u);
    g_trans_anim.step  = 1u;
    g_trans_anim.timer = 96u; /* Exact Bank 0 $0CE0: $60 frames at 60 Hz */
    g_anim_sh.oam_hi_water = 40u;
    memcpy(g_oam_next, (const void *)shadow_OAM, sizeof(g_oam_next));
    /* Clear any lingering aim reticule (Flight->Lava) in g_oam_next for f=3 commit,
     * while keeping shadow_OAM intact at pre-step/pre-flight pose for f=0/f=2!
     */
    tr_hide_reticule_oam();
    tr_set_oam(0u, g_trans_anim.aux3, (uint8_t)(lc * 16u + 8u), pt, 0x00u);
    tr_set_oam(1u, g_trans_anim.aux3, (uint8_t)(lc * 16u + 16u), (uint8_t)(pt + 2u), 0x00u);
    /* Clear bottom row 15 immediately at VBlank f=0 (matching ASM f=0 nz=15) */
    tr_clear_player_tile_row_pair(lf, cloaked, 1u);
    gb_sound_play(SND_STOP_ALL);
    gb_sound_play(SND_SFX_LAVA_BURN);
    g_trans_anim.last_vbl = VBL_NOW8();
    return 1u;
}

/* Shared Hole Fall ($0E/$1E) entrypoint at explicit coordinates (Flight -> Hole & walk -> Hole). */
uint8_t anim_trans_start_hole_at(const GameModel *m, uint8_t hr, uint8_t hc, uint8_t hf, uint8_t from_flight) {
    uint8_t pt = (uint8_t)((hf & 3u) << 2);
    (void)m;

    tr_begin_common(TRANS_ANIM_HOLE_FALL);
    g_trans_anim.aux0 = hr;
    g_trans_anim.aux1 = hc;
    g_trans_anim.aux2 = hf;
    g_trans_anim.aux3 = (uint8_t)(hr * 16u + 16u);
    if (from_flight != 0u) {
        /* 0x4F already ran AFTER floor-gen; 16t matches ASM Bank 0 $0CBF/$697B pause to 0x42! */
        g_trans_anim.timer = 16u;
    } else {
        uint8_t dt_gen = (uint8_t)(VBL_NOW8() - g_anim_sh.pre_vbl);
        uint8_t ticks_used = (uint8_t)(dt_gen >> 1);
        uint8_t t_i;
        g_vbl_tile_defer = 0u;
        for (t_i = 0u; t_i < ticks_used && t_i < 24u; t_i++) {
            gb_anim_step_tile_anim_once();
        }
        g_trans_anim.timer = (ticks_used >= 15u) ? 1u : (uint8_t)(16u - ticks_used);
    }
    g_trans_anim.vbl_sub   = 0u;
    g_anim_sh.oam_hi_water = 40u;
    memcpy(g_oam_next, (const void *)shadow_OAM, sizeof(g_oam_next));
    tr_hide_reticule_oam();
    if (g_anim_sh.pre_buff == BUFF_CLOAK) pt = (uint8_t)(pt + 0x30u);
    tr_set_oam(0u, g_trans_anim.aux3, (uint8_t)(hc * 16u + 8u), pt, 0x00u);
    tr_set_oam(1u, g_trans_anim.aux3, (uint8_t)(hc * 16u + 16u), (uint8_t)(pt + 2u), 0x00u);
    tr_commit_oam();
    g_trans_anim.last_vbl = VBL_NOW8();
    return 1u;
}

/* -------------------------------------------------------------------------
 * In-Dungeon P3 Transitions & Stat Popup Animations
 * ------------------------------------------------------------------------- */
uint8_t anim_trans_try_start(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              input,
    uint8_t              prev_run_outcome
) {
    uint8_t i;
    uint8_t has_floor = 0u;
    uint8_t has_hole  = 0u;
    uint8_t has_warp  = 0u;
    uint8_t died_now  = (uint8_t)(prev_run_outcome == RUN_ACTIVE && m->dungeon.run_outcome == RUN_GAME_OVER);

    if (res->prev_scene != SCENE_DUNGEON || res->scene != SCENE_DUNGEON) {
        return 0u;
    }

    for (i = 0u; i < ebuf->count; i++) {
        uint8_t t = ebuf->items[i].type;
        if (t == CN_EV_FLOOR_ENTERED)   has_floor = 1u;
        else if (t == CN_EV_HOLE_FELL)  has_hole  = 1u;
        else if (t == CN_EV_WARPED)     has_warp  = 1u;
    }

    /* 1. Hole Fall ($0E/$1E -> Bank 1 $6954/$6976, Bank 0 $0CBF/$0D20/$3540/$3E4F)
     *    Also handles $0CE4-$0CF8 20-tick crumble collapse ($0F->$0E on B/bump) before fall!
     */
    if (has_hole != 0u) {
        uint8_t hr = g_anim_sh.pre_pr;
        uint8_t hc = g_anim_sh.pre_pc;
        uint8_t hf = g_anim_sh.pre_pf;
        uint8_t from_crumble = (uint8_t)(
            g_anim_sh.pre_room_tiles[hr][hc] == TILE_CRUMBLED &&
            ((input & (INPUT_RIGHT | INPUT_LEFT | INPUT_UP | INPUT_DOWN)) == 0u ||
             res->world_event == WORLD_EVENT_HOLE_FELL)
        );
        /* Only offset onto adjacent hole if stepping onto a hole tile directly */
        if (from_crumble != 0u) {
            /* Check if player actually stepped onto an adjacent hole vs stood on $0F */
            uint8_t dr_r = hr, dr_c = hc, dr_f = hf;
            if ((input & INPUT_RIGHT) != 0u && dr_c + 1u < DUNGEON_ROOM_COLS) { dr_f = FACING_RIGHT; dr_c++; }
            else if ((input & INPUT_LEFT) != 0u && dr_c > 0u) { dr_f = FACING_LEFT; dr_c--; }
            else if ((input & INPUT_UP) != 0u && dr_r > 0u) { dr_f = FACING_UP; dr_r--; }
            else if ((input & INPUT_DOWN) != 0u && dr_r + 1u < DUNGEON_ROOM_ROWS) { dr_f = FACING_DOWN; dr_r++; }
            if ((dr_r != hr || dr_c != hc) &&
                (g_anim_sh.pre_room_tiles[dr_r][dr_c] == TILE_HOLE ||
                 g_anim_sh.pre_room_tiles[dr_r][dr_c] == TILE_PILLAR_BODY)) {
                from_crumble = 0u;
                hr = dr_r; hc = dr_c; hf = dr_f;
            }
        } else {
            /* Exact Call_000_3392 direction priority R > L > U > D */
            if ((input & INPUT_RIGHT) != 0u) { hf = FACING_RIGHT; if (hc + 1u < DUNGEON_ROOM_COLS) hc++; }
            else if ((input & INPUT_LEFT) != 0u) { hf = FACING_LEFT; if (hc > 0u) hc--; }
            else if ((input & INPUT_UP) != 0u) { hf = FACING_UP; if (hr > 0u) hr--; }
            else if ((input & INPUT_DOWN) != 0u) { hf = FACING_DOWN; if (hr + 1u < DUNGEON_ROOM_ROWS) hr++; }
        }

        (void)anim_trans_start_hole_at(m, hr, hc, hf, 0u);
        if (from_crumble != 0u) {
            /* Exact Bank 0 $0CE4-$0CF8: 20-tick $C14A crumble countdown:
             * 10 ticks -> 0x41 + redraw $0F->$0E -> 10 ticks -> Subphase 0 (16t -> 0x42)!
             */
            uint8_t dt_gen = (uint8_t)(VBL_NOW8() - g_anim_sh.pre_vbl);
            uint8_t ticks_used = (uint8_t)(dt_gen >> 1);
            g_trans_anim.subphase = 5u;
            g_trans_anim.timer    = (ticks_used >= 9u) ? 1u : (uint8_t)(10u - ticks_used);
        }
        return 1u;
    }

    /* 2. Stairs Descent ($10 -> Bank 0 $0B78/$0D87/$0C8A: 120f "B NF" banner + 0x3F/0x53) */
    if (has_floor != 0u) {
        uint8_t bgm_changed = (uint8_t)(
            m->ui.bgm_muted == 0u &&
            m->dungeon.quest_complete == 0u &&
            m->dungeon.is_dark_floor != g_anim_sh.pre_is_dark
        );
        tr_begin_common(TRANS_ANIM_STAIRS_BANNER);
        g_trans_anim.aux1  = bgm_changed;
        tr_load_floor_banner(m->current_floor, 0xD0u);
        if (g_anim_sh.pre_poison > 0u && m->stats.hp < g_anim_sh.pre_hp &&
            m->stats.hp >= 1u && m->stats.hp <= 3u) {
            gb_sound_play_low_hp(m->stats.hp);
        }
        gb_sound_play((m->profile.avatar == 0u) ? SND_SFX_BANNER_AV0 : SND_SFX_BANNER_AV1);
        if (bgm_changed != 0u) {
            gb_sound_fade_out(0x28u); /* Exact Bank 0 $0B92: $C03D = $28 */
        }
        g_trans_anim.timer    = 118u; /* Exact Bank 0 $0DA8: 120f "B NF" banner (lit & dark) */
        g_trans_anim.last_vbl = VBL_NOW8();
        return 1u;
    }

    /* 3. Lava Burn ($19-$1B -> Bank 0 $0CD1/$0D48: 0x00 + 0x49 + 96f slow sink -> P1 death) */
    if (died_now != 0u && g_anim_ev_cnt == 0u &&
        m->dungeon.active_room == g_anim_sh.pre_active_room &&
        g_anim_sh.pre_active_room >= 1u && g_anim_sh.pre_active_room <= m->dungeon.room_count) {
        uint8_t lt = g_anim_sh.pre_room_tiles[m->dungeon.player_row][m->dungeon.player_col];
        if (lt == TILE_LAVA_A || lt == TILE_LAVA_B || lt == TILE_LAVA_PIER) {
            return anim_trans_start_lava(m);
        }
    }

    /* 4. Warp ($20, unblocked OR blocked-by-monster) or Room-to-Room Fade ($3073/$307D/$30BB) */
    {
        uint8_t is_blocked_warp = (uint8_t)(
            (input & INPUT_A) != 0u &&
            g_anim_sh.pre_substate == SUBSTATE_EXPLORE &&
            g_anim_sh.pre_active_room >= 1u &&
            g_anim_sh.pre_room_tiles[g_anim_sh.pre_pr][g_anim_sh.pre_pc] == TILE_WARP &&
            res->world_event == WORLD_EVENT_BLOCKED
        );
        if (has_warp != 0u || is_blocked_warp != 0u ||
            (g_anim_sh.pre_active_room != 0u &&
             m->current_floor == g_anim_sh.pre_floor &&
             m->dungeon.active_room != g_anim_sh.pre_active_room)) {
            uint8_t post_hp = m->stats.hp;
            uint8_t post_p  = m->combat.poison_turns;
            /* Exact ASM Bank 0 $0B46 + $0B62/$0C55: tick poison & buff HUD BEFORE $3073 fade-out! */
            if (g_anim_ev_cnt > 0u) {
                /* Pre-monster post-tick HP/poison (before arrival monster hit) */
                post_hp = g_anim_sh.pre_hp;
                post_p  = g_anim_sh.pre_poison;
                if (post_p > 0u) {
                    post_p--;
                    if (post_p > 0u && post_hp > 0u) {
                        post_hp--;
                    }
                }
            }
            if (post_hp != g_anim_sh.pre_hp) {
                tr_hud_write_two_digits(0x9A02u, post_hp);
                if (g_anim_sh.pre_poison > 0u && post_hp < g_anim_sh.pre_hp &&
                    post_hp >= 1u && post_hp <= 3u) {
                    gb_sound_play_low_hp(post_hp);
                }
            }
            if (post_p != g_anim_sh.pre_poison) {
                tr_hud_write_center(0u, post_p);
            }
            if (m->combat.active_buff != g_anim_sh.pre_buff ||
                m->combat.buff_turns != g_anim_sh.pre_buff_turns) {
                tr_hud_write_buff(m->combat.active_buff, m->combat.buff_turns);
            }

            tr_begin_common((has_warp != 0u || is_blocked_warp != 0u) ? TRANS_ANIM_WARP_FADE : TRANS_ANIM_ROOM_FADE);
            g_trans_anim.aux0     = post_hp;
            g_trans_anim.aux1     = post_p;
            g_trans_anim.subphase = 0u; /* 0 = fade-out, 1 = swap room, 2 = fade-in */
            g_trans_anim.step     = 0u;
            g_trans_anim.sub_cnt  = 0u;
            g_trans_anim.vbl_sub  = 0u;
            g_anim_sh.oam_hi_water = 40u;
            memcpy(g_oam_next, (const void *)shadow_OAM, sizeof(g_oam_next));
            if (has_warp != 0u || is_blocked_warp != 0u) {
                gb_sound_play(SND_SFX_WARP);
            } else {
                /* Exact Bank 0 $34C5 Call_000_32a3: hide player OAM slots 0..1 during Room fade-out */
                tr_hide_oam(0u);
                tr_hide_oam(1u);
                tr_commit_oam();
            }
            g_trans_anim.last_vbl = VBL_NOW8();
            return 1u;
        }
    }

    /* 5. Stat Popup ($C125=$0E) 1-pt/16f Roll-Up, Antidote 64f Cure, & 0-Delta Entry */
    if ((m->combat.substate == SUBSTATE_POPUP &&
         m->combat.popup_kind == POPUP_STAT &&
         g_anim_sh.pre_substate != SUBSTATE_POPUP) ||
        (m->combat.substate == SUBSTATE_POPUP &&
         m->combat.popup_kind == POPUP_STAT &&
         g_anim_sh.pre_substate == SUBSTATE_POPUP &&
         m->combat.pending_pickup_id == ITEM_NONE)) {
        uint8_t kind = m->combat.stat_popup_kind;
        uint8_t pre_v = 0u;
        uint8_t tgt_v = 0u;
        uint8_t need_anim = 0u;
        uint8_t from_pickup = (uint8_t)(g_anim_sh.pre_substate == SUBSTATE_POPUP);

        if (kind > 6u) kind = 0u;
        if (kind == 5u) {
            /* Antidote: animate 64f cure countdown only when player was poisoned */
            need_anim = (uint8_t)(g_anim_sh.pre_poison != 0u);
        } else {
            if (kind == 0u || kind == 6u) {
                pre_v = g_anim_sh.pre_hp;
                tgt_v = m->stats.hp;
            } else if (kind == 1u) {
                pre_v = g_anim_sh.pre_max_hp;
                tgt_v = m->stats.max_hp;
            } else if (kind == 2u) {
                uint16_t a = (uint16_t)m->stats.attack + (uint16_t)m->combat.sword_bonus + (uint16_t)m->combat.temp_atk_bonus;
                pre_v = g_anim_sh.pre_eff_atk;
                tgt_v = (a > 99u) ? 99u : (uint8_t)a;
            } else if (kind == 3u) {
                uint16_t d = (uint16_t)m->stats.defense + (uint16_t)m->combat.shield_bonus + (uint16_t)m->combat.temp_def_bonus;
                pre_v = g_anim_sh.pre_eff_def;
                tgt_v = (d > 99u) ? 99u : (uint8_t)d;
            } else if (kind == 4u) {
                pre_v = g_anim_sh.pre_lucky;
                tgt_v = m->stats.lucky;
            }
            need_anim = (uint8_t)(pre_v != tgt_v);
        }

        /* If triggered by dropping Sword/Shield, fire 0x39 BEFORE LCD-off load (exact ASM) */
        for (i = 0u; i < ebuf->count; i++) {
            if (ebuf->items[i].type == CN_EV_ITEM_DROPPED) {
                gb_sound_play(SND_SFX_DROP_ITEM);
                break;
            }
        }
        tr_begin_common(TRANS_ANIM_STAT_POPUP);
        g_trans_anim.aux0    = kind;
        g_trans_anim.aux1    = pre_v;
        g_trans_anim.aux2    = 0u; /* $C518 portrait counter (starts 0, incremented after resting eyes) */
        g_trans_anim.aux3    = g_anim_sh.pre_hp;
        g_trans_anim.aux4    = (uint8_t)(g_anim_sh.pre_poison != 0u ? 1u : 0u);
        g_trans_anim.step    = tgt_v;
        g_trans_anim.sub_cnt = 0u;
        dv_enter_stat_popup_screen(m);
        /* Prime initial OAM with resting eyes ($70/$72, exact Bank 1 $5D88 Call_001_5e2b) */
        tr_render_stat_popup_oam_ex(m, 1u);
        tr_commit_oam();
        if (need_anim == 0u) {
            /* 0-delta Stat Popup (Heal at full HP, unpoisoned Antidote, capped stat):
             * exact ASM $5D88 -> $5DA9/$5E01 -> $5E12: 2f resting eyes, ZERO SFX!
             */
            g_trans_anim.subphase = 2u;
            g_trans_anim.timer    = 2u;
        } else {
            g_trans_anim.timer = (from_pickup != 0u) ? 0x3Cu : 0x3Eu;
        }
        g_trans_anim.last_vbl = VBL_NOW8();
        return 1u;
    }

    /* 6. Orb Scan ($C125=$18) Popup Dismiss ($44F9-$451C): $C03D=$10 + 16t (32f) -> $6600 BGM */
    if (g_anim_sh.pre_substate == SUBSTATE_POPUP &&
        g_anim_sh.pre_popup_kind == POPUP_ORB_SCAN &&
        m->combat.substate == SUBSTATE_EXPLORE) {
        tr_begin_common(TRANS_ANIM_ORB_DISMISS);
        gb_sound_fade_out(0x10u); /* Exact Bank 1 $44F9: $C03D = $10 */
        g_trans_anim.timer    = 16u; /* Exact Bank 1 $44FC: $C039 = $10 (16t @ 30Hz = 32f) */
        g_trans_anim.vbl_sub  = 0u;
        g_trans_anim.last_vbl = VBL_NOW8();
        return 1u;
    }

    return 0u;
}

/* -------------------------------------------------------------------------
 * Per-VBlank Transition & UI Animation Stepper
 * ------------------------------------------------------------------------- */
static uint8_t tr_step_room_or_warp_30hz(const GameModel *m) {
    /* Subphase 0: 4-step fade-out (C=2 -> 3 ticks per step, exact Bank 0 $3103/$3132) */
    if (g_trans_anim.subphase == 0u) {
        if (g_trans_anim.step < 4u) {
            tr_stage_palettes(
                FADE_OUT_PAL[g_trans_anim.step][0],
                FADE_OUT_PAL[g_trans_anim.step][0],
                FADE_OUT_PAL[g_trans_anim.step][1]
            );
            if (g_trans_anim.sub_cnt < 2u) {
                g_trans_anim.sub_cnt++;
            } else {
                g_trans_anim.sub_cnt = 0u;
                g_trans_anim.step++;
            }
            return ANIM_TICK_RUNNING;
        }
        /* Step == 4: swap room with LCD off while palettes are 00/00/00 (exact $3083) */
        dv_enter_room_ex(m, DV_ENTER_BLACK, 0xFFu);
        gb_anim_step_tile_anim_once(); /* Match ASM's 1st post-swap tile-anim step */
        g_trans_anim.subphase = 1u;
        g_trans_anim.step     = 0u;
        g_trans_anim.sub_cnt  = 0u;
        g_trans_anim.last_vbl = VBL_NOW8();
        return ANIM_TICK_RUNNING;
    }

    /* Subphase 1: 4-step fade-in (C=2 -> 3 ticks per step, exact Bank 0 $30FC/$312A) */
    if (g_trans_anim.subphase == 1u) {
        if (g_trans_anim.step < 4u) {
            tr_stage_palettes(
                FADE_IN_PAL[g_trans_anim.step][0],
                FADE_IN_PAL[g_trans_anim.step][0],
                FADE_IN_PAL[g_trans_anim.step][1]
            );
            if (g_trans_anim.sub_cnt < 2u) {
                g_trans_anim.sub_cnt++;
            } else {
                g_trans_anim.sub_cnt = 0u;
                g_trans_anim.step++;
            }
            return ANIM_TICK_RUNNING;
        }
        /* Fade-in settled! Hand off to Bank 16 P1 if any monster attacked on arrival. */
        if (g_anim_ev_cnt > 0u || m->dungeon.run_outcome == RUN_GAME_OVER) {
            g_trans_anim.kind    = TRANS_ANIM_NONE;
            g_tile_anim_last_vbl = (uint8_t)(VBL_NOW8() - 1u);
            g_sprite_last_vbl    = VBL_NOW8();
            tr_snapshot_monsters(m, m->dungeon.active_room);
            g_anim_sh.vis_pr = m->dungeon.player_row;
            g_anim_sh.vis_pc = m->dungeon.player_col;
            g_anim_sh.vis_pf = m->dungeon.player_facing;
            g_anim_sh.vis_hp = g_trans_anim.aux0;
            g_anim_sh.vis_poison = g_trans_anim.aux1;
            g_anim_sh.vis_progress = g_anim_sh.pre_progress;
            g_anim_sh.pending_death = (uint8_t)(m->dungeon.run_outcome == RUN_GAME_OVER);
            g_anim_sh.vis_fl_tens = tr_divmod10(m->current_floor, &g_anim_sh.vis_fl_ones);
            memcpy(g_oam_next, (const void *)shadow_OAM, sizeof(g_oam_next));
            return ANIM_TICK_HANDOFF_P1;
        }
        /* Mirror ASM Jump_000_0bbf_InitGameState2 1-tick monster-turn HUD portrait ($92..$95) */
        tr_hud_write_center(2u, m->combat.poison_turns);
        g_trans_anim.subphase = 2u;
        return ANIM_TICK_RUNNING;
    }

    /* Subphase 2: sync full HUD (HP/progress/poison/buffs after turn tick) and finish */
    tr_hud_write_two_digits(0x9A02u, m->stats.hp);
    tr_hud_write_two_digits(0x9A25u, m->dungeon.quest_progress);
    tr_hud_write_center(0u, m->combat.poison_turns);
    tr_hud_write_buff(m->combat.active_buff, m->combat.buff_turns);
    g_trans_anim.kind    = TRANS_ANIM_NONE;
    g_tile_anim_last_vbl = (uint8_t)(VBL_NOW8() - 1u);
    g_sprite_last_vbl    = VBL_NOW8();
    return ANIM_TICK_DONE;
}

static uint8_t tr_tick_one_vbl(const GameModel *m) {
    uint8_t k = g_trans_anim.kind;

    /* 1. Initial B1F Floor-Entry Banner (60 Hz, Bank 0 $08DC-$092F) */
    if (k == TRANS_ANIM_FLOOR_BANNER_INIT) {
        if (g_trans_anim.subphase == 0u) {
            if (g_trans_anim.timer > 0u) {
                g_trans_anim.timer--;
                return ANIM_TICK_RUNNING;
            }
            gb_sound_play((m->profile.avatar == 0u) ? SND_SFX_BANNER_AV0 : SND_SFX_BANNER_AV1);
            g_trans_anim.subphase = 1u;
            g_trans_anim.timer    = 128u; /* Exact ASM $0907: $80 frames at 60 Hz */
            return ANIM_TICK_RUNNING;
        }
        if (g_trans_anim.subphase == 1u) {
            if (g_trans_anim.timer > 0u) {
                g_trans_anim.timer--;
                return ANIM_TICK_RUNNING;
            }
            /* Exact $091C-$0929: clear banner screen, LCD on, 0x2C, 1f settle, then SetupRoom + BGM */
            tr_clear_tilemap_lcd(0x64u);
            gb_sound_play(SND_STOP_BGM);
            g_trans_anim.subphase = 2u;
            g_trans_anim.timer    = 1u;
            g_trans_anim.last_vbl = VBL_NOW8();
            return ANIM_TICK_RUNNING;
        }
        if (g_trans_anim.timer > 0u) {
            g_trans_anim.timer--;
            return ANIM_TICK_RUNNING;
        }
        dv_enter_room_ex(m, DV_ENTER_FULL, 0xFFu);
        gb_sound_play_dungeon_bgm(m, 0u);
        g_trans_anim.kind = TRANS_ANIM_NONE;
        return ANIM_TICK_DONE;
    }

    /* 2. Stairs B(N+1)F Floor-Entry Banner (60 Hz, Bank 0 $0D87/$0C8A) */
    if (k == TRANS_ANIM_STAIRS_BANNER) {
        if (g_trans_anim.subphase == 0u) {
            if (g_trans_anim.timer > 0u) {
                g_trans_anim.timer--;
                return ANIM_TICK_RUNNING;
            }
            if (m->dungeon.is_dark_floor != 0u) {
                /* Match ASM's 14f LCD-off window on dark-floor load (C's $5F fog
                 * fill finishes ~3f faster than lit tile lookup).
                 */
                tr_clear_tilemap_lcd(0xD0u);
                g_trans_anim.subphase = 1u;
                g_trans_anim.timer    = 2u;
                g_trans_anim.last_vbl = VBL_NOW8();
                return ANIM_TICK_RUNNING;
            }
        } else if (g_trans_anim.timer > 0u) {
            g_trans_anim.timer--;
            return ANIM_TICK_RUNNING;
        }
        dv_enter_room_ex(m, DV_ENTER_FULL, 0xFFu);
        if (g_trans_anim.aux1 != 0u) {
            gb_sound_play_dungeon_bgm(m, 0u);
        }
        g_trans_anim.kind = TRANS_ANIM_NONE;
        return ANIM_TICK_DONE;
    }

    /* 3. Game Over -> Guild White Fade (60 Hz, C=6 -> 7f/step x 4 = 28f, Bank 0 $0A35) */
    if (k == TRANS_ANIM_GAME_OVER_FADE) {
        if (g_trans_anim.subphase == 0u) {
            if (g_trans_anim.step < 4u) {
                tr_stage_palettes(
                    FADE_OUT_PAL[g_trans_anim.step][0],
                    FADE_OUT_PAL[g_trans_anim.step][0],
                    FADE_OUT_PAL[g_trans_anim.step][1]
                );
                if (g_trans_anim.sub_cnt < 6u) {
                    g_trans_anim.sub_cnt++;
                } else {
                    g_trans_anim.sub_cnt = 0u;
                    g_trans_anim.step++;
                }
                return ANIM_TICK_RUNNING;
            }
            /* Hold 00/00/00 for 2f matching ASM $0A3B -> $06BA LCD-off white frames */
            g_trans_anim.subphase = 1u;
            g_trans_anim.timer    = 2u;
            return ANIM_TICK_RUNNING;
        }
        if (g_trans_anim.subphase == 1u) {
            if (g_trans_anim.timer > 0u) {
                g_trans_anim.timer--;
                return ANIM_TICK_RUNNING;
            }
            /* Clear tilemap with E4/E4/E4 (exact Call_000_0274 at f=33) */
            tr_clear_tilemap_lcd(0xE4u);
            g_trans_anim.subphase = 2u;
            g_trans_anim.timer    = 1u;
            g_trans_anim.last_vbl = VBL_NOW8();
            return ANIM_TICK_RUNNING;
        }
        if (g_trans_anim.timer > 0u) {
            g_trans_anim.timer--;
            return ANIM_TICK_RUNNING;
        }
        gb_sound_play(SND_BGM_GUILD);
        g_trans_anim.kind = TRANS_ANIM_NONE;
        return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_ENTER_GUILD);
    }

    /* 4. Room-to-Room & Warp ($20) 30 Hz Palette Fade */
    if (k == TRANS_ANIM_ROOM_FADE || k == TRANS_ANIM_WARP_FADE) {
        if (g_trans_anim.vbl_sub == 0u) {
            uint8_t r;
            g_trans_anim.vbl_sub = 1u;
            r = tr_step_room_or_warp_30hz(m);
            g_vbl_tile_defer = 1u;
            gb_anim_step_tile_anim_once();
            g_vbl_tile_defer = 0u;
            return r;
        }
        g_trans_anim.vbl_sub = 0u;
        return ANIM_TICK_RUNNING;
    }

    /* 5. Lava Burn & 96f Slow Sink -> P1 Death Handoff (Bank 0 $0CD1/$0D48)
     * Exact Konami 2-frame OAM pipeline:
     *   f=0: pre-move OAM + row 15 cleared (done in anim_trans_start_lava)
     *   f=1: on-lava OAM (y=aux3)
     *   f=2: y=aux3+1
     *   f=4,8,12..60: clear row 16-step via g_vbl_clr_addr (OAM stays at previous y)
     *   f=6,10,14..62: commit y=aux3+step (or hide OAM at step==16)
     */
    if (k == TRANS_ANIM_LAVA_DEATH) {
        uint8_t elapsed;
        uint8_t lf = g_trans_anim.aux2;
        uint8_t cloaked = (uint8_t)(g_anim_sh.pre_buff == BUFF_CLOAK);
        uint8_t pt = (uint8_t)(lf << 2);
        if (cloaked != 0u) pt = (uint8_t)(pt + 0x30u);

        g_trans_anim.timer--;
        if (g_trans_anim.timer == 0u) {
            g_trans_anim.kind              = TRANS_ANIM_NONE;
            g_anim_sh.vis_pr               = m->dungeon.player_row;
            g_anim_sh.vis_pc               = m->dungeon.player_col;
            g_anim_sh.vis_pf               = m->dungeon.player_facing;
            g_anim_sh.vis_hp               = 0u;
            g_anim_sh.vis_poison           = m->combat.poison_turns;
            g_anim_sh.vis_progress         = g_anim_sh.pre_progress;
            g_anim_sh.pending_death        = 1u;
            g_anim_sh.hide_player_on_death = 1u;
            g_anim_sh.vis_fl_tens          = tr_divmod10(m->current_floor, &g_anim_sh.vis_fl_ones);
            return ANIM_TICK_HANDOFF_P1;
        }
        elapsed = (uint8_t)(96u - g_trans_anim.timer);
        if (elapsed == 1u) {
            /* f=1: show on-lava intact top 15 rows (y=aux3), stage y=aux3+1 for f=2 */
            tr_commit_oam();
            tr_set_oam(0u, (uint8_t)(g_trans_anim.aux3 + 1u), (uint8_t)(g_trans_anim.aux1 * 16u + 8u), pt, 0x00u);
            tr_set_oam(1u, (uint8_t)(g_trans_anim.aux3 + 1u), (uint8_t)(g_trans_anim.aux1 * 16u + 16u), (uint8_t)(pt + 2u), 0x00u);
        } else if (elapsed == 2u) {
            /* f=2: commit y=aux3+1 */
            tr_commit_oam();
        } else if (elapsed >= 4u) {
            if ((elapsed & 3u) == 0u) {
                if (g_trans_anim.step < 17u) {
                    g_trans_anim.step++;
                    if (g_trans_anim.step <= 15u) {
                        /* Exact ASM $2265: clears rows 15..1 (rem=1..15), skips row 0 at y&0x0F==0! */
                        tr_clear_player_tile_row_pair(lf, cloaked, g_trans_anim.step);
                    }
                    if (g_trans_anim.step >= 17u) {
                        tr_hide_oam(0u);
                        tr_hide_oam(1u);
                    } else {
                        uint8_t ny = (uint8_t)(g_trans_anim.aux3 + g_trans_anim.step);
                        tr_set_oam(0u, ny, (uint8_t)(g_trans_anim.aux1 * 16u + 8u), pt, 0x00u);
                        tr_set_oam(1u, ny, (uint8_t)(g_trans_anim.aux1 * 16u + 16u), (uint8_t)(pt + 2u), 0x00u);
                    }
                }
            } else if ((elapsed & 3u) == 2u) {
                tr_commit_oam();
            }
        }
        return ANIM_TICK_RUNNING;
    }

    /* 6. Hole Fall -> Sink -> "B NF" Banner -> 0x5C Crash + SCX Shake + '-4' Damage */
    if (k == TRANS_ANIM_HOLE_FALL) {
        /* Subphase 5: Exact Bank 0 $0CE4-$0CF8 20-tick crumble collapse ($0F->$0E on B/bump):
         * 10 ticks wait -> play 0x41 + redraw $0F->$0E -> 10 ticks wait -> Subphase 0 (16t -> 0x42)!
         */
        if (g_trans_anim.subphase == 5u || g_trans_anim.subphase == 6u) {
            if (g_trans_anim.vbl_sub == 0u) {
                g_trans_anim.vbl_sub = 1u;
                g_vbl_tile_defer = 1u;
                gb_anim_step_tile_anim_once();
                g_vbl_tile_defer = 0u;
                if (g_trans_anim.timer > 0u) {
                    g_trans_anim.timer--;
                }
                if (g_trans_anim.timer == 0u) {
                    if (g_trans_anim.subphase == 5u) {
                        /* Tick 10 ($C14A == $0A): play 0x41, hide !! warning, & redraw $0F->$0E/$1E */
                        uint8_t r, c;
                        uint16_t theme_ptr = gfx_read_bank_u16(
                            ASSET_BANK_2,
                            (uint16_t)(0x63E0u + ((uint16_t)(m->dungeon.theme_id & 3u) << 1))
                        );
                        gb_sound_play(SND_SFX_CRUMBLE);
                        tr_hide_reticule_oam();
                        tr_commit_oam();
                        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
                            for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                                if (g_anim_sh.pre_room_tiles[r][c] == TILE_CRUMBLED) {
                                    uint8_t above = (r > 0u) ? g_anim_sh.pre_room_tiles[r - 1u][c] : 0u;
                                    uint8_t ht = (above == TILE_HOLE || above == TILE_PILLAR_BODY ||
                                                  above == TILE_CRACK || above == TILE_CRACK_RAW)
                                        ? TILE_PILLAR_BODY : TILE_HOLE;
                                    uint8_t q[4];
                                    uint16_t dst = (uint16_t)(0x9800u + (uint16_t)(r * 2u) * 32u + (uint16_t)(c << 1));
                                    gfx_read_bank_bytes(ASSET_BANK_2, (uint16_t)(theme_ptr + ((uint16_t)ht << 2)), q, 4u);
                                    vmemcpy((uint8_t *)dst, &q[0], 2u);
                                    vmemcpy((uint8_t *)(dst + 32u), &q[2], 2u);
                                    g_anim_sh.pre_room_tiles[r][c] = ht;
                                    if ((uint8_t)(r + 1u) < DUNGEON_ROOM_ROWS) {
                                        uint8_t b = g_anim_sh.pre_room_tiles[r + 1u][c];
                                        if (b == TILE_HOLE || b == TILE_CRACK) {
                                            uint8_t nb = (b == TILE_HOLE) ? TILE_PILLAR_BODY : TILE_CRACK_RAW;
                                            uint16_t bdst = (uint16_t)(dst + 64u);
                                            gfx_read_bank_bytes(ASSET_BANK_2, (uint16_t)(theme_ptr + ((uint16_t)nb << 2)), q, 4u);
                                            vmemcpy((uint8_t *)bdst, &q[0], 2u);
                                            vmemcpy((uint8_t *)(bdst + 32u), &q[2], 2u);
                                            g_anim_sh.pre_room_tiles[r + 1u][c] = nb;
                                        }
                                    }
                                }
                            }
                        }
                        g_trans_anim.subphase = 6u;
                        g_trans_anim.timer    = 10u; /* 10 more ticks (20f) -> Hole pre-fall */
                    } else {
                        g_trans_anim.subphase = 0u;
                        g_trans_anim.timer    = 16u; /* 16t (32f) -> 0x42 at exact f=52 after 0x41! */
                    }
                }
            } else {
                g_trans_anim.vbl_sub = 0u;
            }
            return ANIM_TICK_RUNNING;
        }

        /* Subphase 0: 14-tick (30-32f) 30 Hz pause standing on the hole */
        if (g_trans_anim.subphase == 0u) {
            if (g_trans_anim.vbl_sub == 0u) {
                g_trans_anim.vbl_sub = 1u;
                g_vbl_tile_defer = 1u;
                gb_anim_step_tile_anim_once();
                g_vbl_tile_defer = 0u;
                if (g_trans_anim.timer > 0u) {
                    g_trans_anim.timer--;
                }
                if (g_trans_anim.timer == 0u) {
                    gb_sound_play(SND_SFX_HOLE_FALL); /* Exact Bank 1 $697B: 0x42 */
                    /* Exact ASM 2f OAM lag: clear row 15 now (step=1), OAM stays at aux3 */
                    tr_clear_player_tile_row_pair(
                        g_trans_anim.aux2,
                        (uint8_t)(g_anim_sh.pre_buff == BUFF_CLOAK),
                        1u
                    );
                    g_trans_anim.step     = 1u;
                    g_trans_anim.subphase = 1u;
                    g_trans_anim.timer    = 80u; /* Exact Bank 0 $0CC4: $50 frames at 60 Hz */
                }
            } else {
                g_trans_anim.vbl_sub = 0u;
            }
            return ANIM_TICK_RUNNING;
        }

        /* Subphase 1: 80f at 60 Hz sinking 16px into the hole (Bank 0 $0D20/$0D35) */
        if (g_trans_anim.subphase == 1u) {
            g_trans_anim.timer--;
            if (g_trans_anim.timer == 0u) {
                tr_load_floor_banner(m->current_floor, 0xD0u);
                if (g_anim_sh.pre_hp < 5u) {
                    gb_sound_fade_out(0x28u); /* Exact Bank 0 $0D2F: lethal hole BGM fade */
                }
                g_trans_anim.subphase = 2u;
                g_trans_anim.timer    = 117u; /* Exact ASM $78 parity locks 0x5C/f=410/f=546 */
                g_trans_anim.last_vbl = VBL_NOW8();
                return ANIM_TICK_RUNNING;
            }
            if (g_trans_anim.step < 19u) {
                uint8_t hf = g_trans_anim.aux2;
                uint8_t cloaked = (uint8_t)(g_anim_sh.pre_buff == BUFF_CLOAK);
                uint8_t pt = (uint8_t)((hf & 3u) << 2);
                if (cloaked != 0u) pt = (uint8_t)(pt + 0x30u);
                g_trans_anim.step++;
                if (g_trans_anim.step <= 15u) {
                    tr_clear_player_tile_row_pair(hf, cloaked, g_trans_anim.step);
                }
                if (g_trans_anim.step >= 19u) {
                    tr_hide_oam(0u);
                    tr_hide_oam(1u);
                    tr_commit_oam();
                } else if (g_trans_anim.step >= 3u) {
                    uint8_t ny = (uint8_t)(g_trans_anim.aux3 + (g_trans_anim.step - 2u));
                    tr_set_oam(0u, ny, (uint8_t)(g_trans_anim.aux1 * 16u + 8u), pt, 0x00u);
                    tr_set_oam(1u, ny, (uint8_t)(g_trans_anim.aux1 * 16u + 16u), (uint8_t)(pt + 2u), 0x00u);
                    tr_commit_oam();
                }
            }
            return ANIM_TICK_RUNNING;
        }

        /* Subphase 2: 120f "B (N+1)F" banner hold */
        if (g_trans_anim.subphase == 2u) {
            if (g_trans_anim.timer > 0u) {
                g_trans_anim.timer--;
                return ANIM_TICK_RUNNING;
            }
            /* Load new floor with pre-damage HP on HUD & stunned hero $24/$26 ($3034 -> $3540).
             * Exact ASM Bank 0 $3540 -> $3054 order: play 0x5C crash BEFORE 0x10 Dark Floor BGM!
             */
            dv_enter_room_ex(m, DV_ENTER_FULL, g_anim_sh.pre_hp);
            gb_sound_play(SND_SFX_HOLE_CRASH); /* Exact Bank 0 $3540: 0x5C */
            if (m->ui.bgm_muted == 0u && m->dungeon.quest_complete == 0u &&
                m->dungeon.is_dark_floor != g_anim_sh.pre_is_dark) {
                gb_sound_play_dungeon_bgm(m, 0u);
            }
            tr_snapshot_monsters(m, m->dungeon.active_room);
            g_anim_sh.vis_fl_tens  = tr_divmod10(m->current_floor, &g_anim_sh.vis_fl_ones);
            g_anim_sh.oam_hi_water = 40u;
            tr_render_hole_landing_frame(m, 0u, 0);
            tr_commit_oam();
            g_trans_anim.subphase = 3u;
            g_trans_anim.timer    = 0x51u; /* 40t SCX=±2 + 1t SCX=0 stunned + 40t '4' */
            g_trans_anim.vbl_sub  = 0u;
            g_trans_anim.last_vbl = VBL_NOW8();
            return ANIM_TICK_RUNNING;
        }

        /* Subphase 3: 80 ticks at 30 Hz ($3E4F): 40t SCX=±2 shake + 40t '4' damage ($58EE) */
        if (g_trans_anim.subphase == 3u) {
            if (g_trans_anim.vbl_sub == 0u) {
                g_trans_anim.vbl_sub = 1u;
                tr_commit_oam();
                g_trans_anim.timer--;
                if (g_trans_anim.timer == 0u) {
                    tr_stage_scroll(0u, 0u);
                    tr_hud_write_two_digits(0x9A02u, m->stats.hp);
                    if (m->stats.hp >= 1u && m->stats.hp <= 3u) {
                        gb_sound_play_low_hp(m->stats.hp);
                    }
                    if (m->dungeon.run_outcome == RUN_GAME_OVER || m->stats.hp == 0u) {
                        g_trans_anim.kind              = TRANS_ANIM_NONE;
                        g_tile_anim_last_vbl           = (uint8_t)(VBL_NOW8() - 1u);
                        g_sprite_last_vbl              = VBL_NOW8();
                        g_anim_sh.vis_pr               = m->dungeon.player_row;
                        g_anim_sh.vis_pc               = m->dungeon.player_col;
                        g_anim_sh.vis_pf               = m->dungeon.player_facing;
                        g_anim_sh.vis_hp               = 0u;
                        g_anim_sh.vis_poison           = m->combat.poison_turns;
                        g_anim_sh.vis_progress         = m->dungeon.quest_progress;
                        g_anim_sh.pending_death        = 1u;
                        g_anim_sh.hide_player_on_death = 0u;
                        return ANIM_TICK_HANDOFF_P1;
                    }
                    /* Non-lethal landing: restore standing hero sprite & mirror ASM $0BBF 1-tick HUD ($92..$95) */
                    {
                        uint8_t py = (uint8_t)(m->dungeon.player_row * 16u + 16u);
                        uint8_t px = (uint8_t)(m->dungeon.player_col * 16u + 8u);
                        uint8_t pt = (uint8_t)((m->dungeon.player_facing & 3u) << 2);
                        if (m->combat.active_buff == BUFF_CLOAK) pt = (uint8_t)(pt + 0x30u);
                        tr_set_oam(0u, py, px, pt, 0x00u);
                        tr_set_oam(1u, py, (uint8_t)(px + 8u), (uint8_t)(pt + 2u), 0x00u);
                        tr_commit_oam();
                    }
                    tr_hud_write_center(2u, m->combat.poison_turns);
                    g_trans_anim.subphase = 4u;
                    return ANIM_TICK_RUNNING;
                }
                if (g_trans_anim.timer > 0x28u) {
                    /* First 40 ticks: SCX = ±2 (Bank 0 $3E60: starts 0xFE, alternates 0x02) */
                    tr_stage_scroll(0u, ((g_trans_anim.timer & 1u) == 0u) ? 0xFEu : 0x02u);
                    tr_render_hole_landing_frame(m, 0u, 0);
                } else if (g_trans_anim.timer == 0x28u) {
                    /* 1-tick Konami OAM pipeline settle: SCX = 0 with stunned hero $24/$26 */
                    tr_stage_scroll(0u, 0u);
                    tr_render_hole_landing_frame(m, 0u, 0);
                } else {
                    /* Last 40 ticks: SCX = 0, exact Bank 0 $3E72 -> Bank 1 $58EE floating '4' digit */
                    tr_stage_scroll(0u, 0u);
                    tr_render_hole_landing_frame(m, 2u, 0);
                }
                g_vbl_tile_defer = 1u;
                gb_anim_step_tile_anim_once();
                g_vbl_tile_defer = 0u;
            } else {
                g_trans_anim.vbl_sub = 0u;
            }
            return ANIM_TICK_RUNNING;
        }

        /* Subphase 4: restore hero HUD portrait and finish */
        if (g_trans_anim.vbl_sub == 0u) {
            g_trans_anim.vbl_sub = 1u;
            tr_hud_write_center(0u, m->combat.poison_turns);
            g_trans_anim.kind    = TRANS_ANIM_NONE;
            g_tile_anim_last_vbl = (uint8_t)(VBL_NOW8() - 1u);
            g_sprite_last_vbl    = VBL_NOW8();
            return ANIM_TICK_DONE;
        }
        g_trans_anim.vbl_sub = 0u;
        return ANIM_TICK_RUNNING;
    }

    /* 7. Stat Popup ($C125=$0E) 1-pt/16f Roll-Up & Antidote 64f Cure Countdown (60 Hz) */
    if (k == TRANS_ANIM_STAT_POPUP) {
        if (g_trans_anim.sub_cnt > 0u) {
            g_trans_anim.sub_cnt--;
            tr_render_stat_popup_oam_ex(m, 1u);
            tr_commit_oam();
            return ANIM_TICK_RUNNING;
        }

        /* Subphase 2: 0-delta Stat Popup (2f resting eyes, ZERO SFX -> immediate settle) */
        if (g_trans_anim.subphase == 2u) {
            if (g_trans_anim.timer > 0u) {
                g_trans_anim.timer--;
                tr_render_stat_popup_oam_ex(m, 1u);
                tr_commit_oam();
                return ANIM_TICK_RUNNING;
            }
            tr_render_stat_popup_oam_ex(m, 0u);
            tr_commit_oam();
            g_trans_anim.kind = TRANS_ANIM_NONE;
            return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_STAT_SETTLED);
        }

        /* Subphase 1: 1-frame OAM pipeline flush after final stat/poison commit */
        if (g_trans_anim.subphase == 1u) {
            tr_render_stat_popup_oam_ex(m, 0u);
            tr_commit_oam();
            if (g_trans_anim.timer > 0u) {
                g_trans_anim.timer--;
                return ANIM_TICK_RUNNING;
            }
            g_trans_anim.kind = TRANS_ANIM_NONE;
            return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_STAT_SETTLED);
        }

        if (g_trans_anim.aux0 == 5u) {
            /* Antidote: wait 64 frames ($C51C=$40), then clear poison footer + play 0x63 */
            if (g_trans_anim.aux4 == 0u) {
                g_trans_anim.subphase = 1u;
                g_trans_anim.timer    = 1u;
            } else {
                g_trans_anim.timer--;
                if (g_trans_anim.timer == 0u) {
                    g_trans_anim.aux4     = 0u;
                    g_trans_anim.subphase = 1u;
                    g_trans_anim.timer    = 1u;
                    gb_sound_play(SND_SFX_STAT_UP);
                }
            }
            tr_render_stat_popup_oam_ex(m, 0u);
            tr_commit_oam();
            return ANIM_TICK_RUNNING;
        }

        /* Numeric stat roll-up/down (1 pt per 16 frames after 64f initial wait).
         * Use vbl_sub as a 3-frame OAM digit display delay after SFX (matching ASM's
         * 2-frame $DA00->$C000 pipeline + post-draw increment: portrait toggles at f=72
         * while digit stays old at f=72..73 and updates on f=74!).
         */
        if (g_trans_anim.vbl_sub > 0u) {
            g_trans_anim.vbl_sub--;
            if (g_trans_anim.vbl_sub == 0u) {
                if (g_trans_anim.aux1 < g_trans_anim.step) {
                    g_trans_anim.aux1++;
                    if (g_trans_anim.aux0 == 1u && g_trans_anim.aux3 < 99u) {
                        g_trans_anim.aux3++;
                    }
                } else if (g_trans_anim.aux1 > g_trans_anim.step) {
                    g_trans_anim.aux1--;
                }
                if (g_trans_anim.aux1 == g_trans_anim.step) {
                    tr_render_stat_popup_oam_ex(m, 0u);
                    tr_commit_oam();
                    g_trans_anim.kind = TRANS_ANIM_NONE;
                    return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_STAT_SETTLED);
                }
            }
        }
        if (g_trans_anim.subphase == 0u && g_trans_anim.aux1 == g_trans_anim.step) {
            g_trans_anim.subphase = 1u;
            g_trans_anim.timer    = 1u;
        } else if (g_trans_anim.subphase == 0u) {
            g_trans_anim.timer--;
            if (g_trans_anim.timer == 0u) {
                g_trans_anim.timer = 0x10u; /* Exact Bank 1 $5DB1/$5DD6: reload $10 = 16 frames */
                if (g_trans_anim.aux1 < g_trans_anim.step) {
                    gb_sound_play(STAT_INC_SFX[g_trans_anim.aux0]);
                } else {
                    gb_sound_play(SND_SFX_STAT_DOWN); /* Exact Bank 1 $5DE3: 0x64 */
                }
                g_trans_anim.vbl_sub = 3u;
            }
        }
        tr_render_stat_popup_oam_ex(m, 0u);
        tr_commit_oam();
        return ANIM_TICK_RUNNING;
    }

    /* 8. Orb Scan Popup Dismiss ($44F9-$451C): 16t @ 30Hz (32f) with $C03D=$10 -> $6600 resume */
    if (k == TRANS_ANIM_ORB_DISMISS) {
        if (g_trans_anim.vbl_sub == 0u) {
            g_trans_anim.vbl_sub = 1u;
            g_vbl_tile_defer = 1u;
            gb_anim_step_tile_anim_once();
            g_vbl_tile_defer = 0u;
            if (g_trans_anim.timer > 0u) {
                g_trans_anim.timer--;
            }
            if (g_trans_anim.timer == 0u) {
                gb_sound_play_dungeon_bgm(m, 1u); /* Exact Bank 1 $4516: Call_000_314e ($6600) */
                g_trans_anim.kind = TRANS_ANIM_NONE;
                if (g_anim_ev_cnt > 0u || m->dungeon.run_outcome == RUN_GAME_OVER) {
                    g_tile_anim_last_vbl = (uint8_t)(VBL_NOW8() - 1u);
                    g_sprite_last_vbl    = VBL_NOW8();
                    /* Preserve anim_begin_step()'s pre-turn vis_mons so non-attacking
                     * monsters stay at pre-turn coordinates during P1 counterattack.
                     */
                    g_anim_sh.vis_pr        = m->dungeon.player_row;
                    g_anim_sh.vis_pc        = m->dungeon.player_col;
                    g_anim_sh.vis_pf        = m->dungeon.player_facing;
                    g_anim_sh.vis_hp        = g_anim_sh.pre_hp;
                    g_anim_sh.vis_poison    = g_anim_sh.pre_poison;
                    g_anim_sh.vis_progress  = g_anim_sh.pre_progress;
                    g_anim_sh.pending_death = (uint8_t)(m->dungeon.run_outcome == RUN_GAME_OVER);
                    g_anim_sh.vis_fl_tens   = tr_divmod10(m->current_floor, &g_anim_sh.vis_fl_ones);
                    g_anim_sh.oam_hi_water  = 40u;
                    memcpy(g_oam_next, (const void *)shadow_OAM, sizeof(g_oam_next));
                    return ANIM_TICK_HANDOFF_P1;
                }
                tr_hud_write_two_digits(0x9A02u, m->stats.hp);
                tr_hud_write_center(0u, m->combat.poison_turns);
                tr_hud_write_buff(m->combat.active_buff, m->combat.buff_turns);
                if (m->stats.hp < g_anim_sh.pre_hp && m->stats.hp >= 1u && m->stats.hp <= 3u) {
                    gb_sound_play_low_hp(m->stats.hp);
                }
                g_tile_anim_last_vbl = (uint8_t)(VBL_NOW8() - 1u);
                g_sprite_last_vbl    = VBL_NOW8();
                return ANIM_TICK_DONE;
            }
        } else {
            g_trans_anim.vbl_sub = 0u;
        }
        return ANIM_TICK_RUNNING;
    }

    return ANIM_TICK_DONE;
}

uint8_t anim_trans_tick(const GameModel *m) {
    uint8_t now;
    uint8_t dt;

    if (g_trans_anim.kind == TRANS_ANIM_NONE) {
        return ANIM_TICK_DONE;
    }
    now = VBL_NOW8();
    if (g_trans_anim.started == 0u) {
        g_trans_anim.started  = 1u;
        dt = (uint8_t)(now - g_trans_anim.last_vbl);
        if (dt == 0u) dt = 1u;
        else if (dt > 2u) dt = 2u;
        g_trans_anim.last_vbl = now;
    } else {
        dt = (uint8_t)(now - g_trans_anim.last_vbl);
        if (dt == 0u) {
            return ANIM_TICK_RUNNING;
        }
        if (dt > 4u) dt = 4u;
        g_trans_anim.last_vbl = now;
    }
    while (dt--) {
        uint8_t r = tr_tick_one_vbl(m);
        if ((r & (ANIM_TICK_DONE | ANIM_TICK_HANDOFF_P1)) != 0u) {
            return r;
        }
    }
    return ANIM_TICK_RUNNING;
}
