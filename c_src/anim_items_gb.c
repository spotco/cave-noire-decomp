/*
 * Cave Noire — GBDK Bank 17 P2 Spell, Item & Fairy Rescue Animations
 * (c_src/anim_items_gb.c)
 *
 * Compiled into ROM Bank 17 (-Wf-bo17). Calls ONLY Bank-0 primitives
 * (GBDK OAM/vmemcpy, gfx_loader.c Bank-0 ROM/sound helpers, dungeon_view.c
 * dv_vram_draw_cell_dark / dv_prepare_dungeon_for_anim /
 * gb_anim_step_tile_anim_once) — NEVER calls another banked ROM bank directly.
 *
 * ASM Provenance (verified against src/bank_000.asm, src/bank_001.asm & live PyBoy):
 *   - Fire ($03)          : Bank 1 $5449-$547D, $58D5-$59E8, $5A80-$5B05 (48t flame + 24t dmg)
 *   - Faigaa ($0E)        : Bank 1 $5497-$5546, $43AF-$44E1 (72t 10-spr inferno + N x 23t dmg)
 *   - Change ($13)        : Bank 1 $56B3-$5725, $4194-$41D8 (32t $74/$70 poof + swap + 24t hold)
 *   - Boulder ($05)       : Bank 1 $5563-$55AB, $4141-$416A (cell redraw + 32t SCY/SCX shake)
 *   - Lamplit ($0D)       : Bank 1 $55F0-$56B2 + Bank 2 $66E8 clockwise spiral reveal
 *   - Cloak ($0A)         : Bank 1 $5403-$542D, $416B-$4193 + Bank 0 $2229 (24t + 0x54 + 64f morph)
 *   - Fairy Rescue ($14)  : Bank 1 $5758-$5781, $41D9-$43AE + Bank 2 $66AC (11 subphases, 121f/151f orbit)
 *   - Flight ($0C)/Stairs : Bank 1 $5343-$539B / $53CE-$5402 (VBlank cell/OAM update, 0 LCD flash)
 */

#include <gb/gb.h>
#include <stdint.h>
#include <string.h>
#include "dungeon_common.h"
#include "gfx_loader.h"
#include "sound_gb.h"
#include "anim_gb.h"
#include "gen/assets_en.h"

/* Exact Bank 1 $4CEE-$4D11 dark-floor glowing-eye OAM table */
static const uint8_t DARK_EYE_0[1][4] = {
    { 0x8Cu, 0x10u, 0x8Cu, 0x30u }
};
static const uint8_t DARK_EYE_1[2][4] = {
    { 0x4Au, 0x10u, 0x4Au, 0x30u },
    { 0x48u, 0x10u, 0x48u, 0x30u }
};
static const uint8_t DARK_EYE_2[2][4] = {
    { 0x8Cu, 0x30u, 0x46u, 0x00u },
    { 0x46u, 0x00u, 0x8Cu, 0x10u }
};
static const uint8_t DARK_EYE_3[4][4] = {
    { 0x4Au, 0x30u, 0x46u, 0x00u },
    { 0x46u, 0x00u, 0x4Au, 0x10u },
    { 0x48u, 0x30u, 0x46u, 0x00u },
    { 0x46u, 0x00u, 0x48u, 0x10u }
};

/* Exact Bank 1 $59DD Fire / Faigaa vertical jitter table */
static const int8_t FIRE_Y_JITTER[4] = { -2, 1, -1, 2 };

/* Exact Bank 1 $44B9 Faigaa 10-sprite 2x2 inferno layout: {dy, dx, tile, attr} */
static const uint8_t FAIGAA_SPR[10][4] = {
    { 0xF0u, 0x08u, 0x70u, 0x10u },
    { 0xF0u, 0x10u, 0x72u, 0x10u },
    { 0x00u, 0x00u, 0x74u, 0x10u },
    { 0x00u, 0x08u, 0x76u, 0x10u },
    { 0x00u, 0x10u, 0x78u, 0x10u },
    { 0x00u, 0x18u, 0x74u, 0x30u },
    { 0x10u, 0x00u, 0x7Au, 0x10u },
    { 0x10u, 0x08u, 0x7Cu, 0x10u },
    { 0x10u, 0x10u, 0x7Cu, 0x30u },
    { 0x10u, 0x18u, 0x7Au, 0x30u }
};

/* Exact Bank 1 $415B Boulder 8-entry screen-shake offsets: {SCY, SCX} */
static const uint8_t BOULDER_SHAKE[8][2] = {
    { 0xFEu, 0xFFu }, /* idx 0: -2, -1 */
    { 0x02u, 0x01u }, /* idx 1: +2, +1 */
    { 0x01u, 0xFEu }, /* idx 2: +1, -2 */
    { 0xFFu, 0x02u }, /* idx 3: -1, +2 */
    { 0x02u, 0xFFu }, /* idx 4: +2, -1 */
    { 0xFEu, 0xFFu }, /* idx 5: -2, -1 */
    { 0x02u, 0x01u }, /* idx 6: +2, +1 */
    { 0xFEu, 0x01u }  /* idx 7: -2, +1 */
};

/* Exact Bank 1 $41D7 Change poof & $42A3 Fairy monster-vanish poof tables */
static const uint8_t CHANGE_POOF_TILES[2] = { 0x74u, 0x70u };
static const uint8_t FAIRY_POOF_TILES[4]  = { 0x76u, 0x74u, 0x72u, 0x70u };

/* Exact Bank 1 $42F9/$4301/$4305/$4320 Fairy slide, orbit start, duration & quad facing */
static const int8_t  FAIRY_SLIDE_DY[4]   = {  0,  0, -1,  1 };
static const int8_t  FAIRY_SLIDE_DX[4]   = {  1, -1,  0,  0 };
static const uint8_t FAIRY_INIT_ANGLE[4] = {  0u, 60u, 30u, 90u };
static const uint8_t FAIRY_ORBIT_LEN[4]  = { 121u, 121u, 121u, 151u };
static const uint8_t FAIRY_QUAD_FACE[4]  = { FACING_RIGHT, FACING_UP, FACING_LEFT, FACING_DOWN };

/* Verbatim Bank 2 $66E8 Lamplit/Fairy spiral reveal order (104 bytes; zero bank-switch cost) */
static const uint8_t SPIRAL_TBL_66E8[104] = {
    0x00u, 0x10u, 0x11u, 0x01u, 0x02u, 0x21u, 0x12u, 0x20u, 0x30u, 0x31u, 0x22u, 0x13u, 0x03u, 0x40u, 0x41u, 0x32u,
    0x23u, 0x42u, 0x33u, 0x24u, 0x14u, 0x04u, 0x50u, 0x51u, 0x52u, 0x43u, 0x34u, 0x25u, 0x15u, 0x05u, 0x60u, 0x61u,
    0x62u, 0x53u, 0x54u, 0x44u, 0x45u, 0x35u, 0x26u, 0x16u, 0x06u, 0x70u, 0x71u, 0x72u, 0x63u, 0x64u, 0x55u, 0x46u,
    0x36u, 0x27u, 0x17u, 0x07u, 0x80u, 0x81u, 0x82u, 0x73u, 0x74u, 0x65u, 0x66u, 0x56u, 0x47u, 0x37u, 0x28u, 0x18u,
    0x08u, 0x90u, 0x91u, 0x92u, 0x93u, 0x83u, 0x84u, 0x85u, 0x75u, 0x76u, 0x67u, 0x57u, 0x58u, 0x48u, 0x38u, 0x29u,
    0x19u, 0x09u, 0xA0u, 0xA1u, 0xA2u, 0xA3u, 0x94u, 0x95u, 0x86u, 0x77u, 0x68u, 0x59u, 0x49u, 0x39u, 0x3Au, 0x2Au,
    0x1Au, 0x0Au, 0x96u, 0x87u, 0x78u, 0x97u, 0x88u, 0x98u
};

/* Verbatim Bank 2 $66AC Fairy quarter-circle orbit lookup (30 x 2 bytes; zero bank-switch cost) */
static const uint8_t ORBIT_TBL_66AC[60] = {
    0x00u, 0x18u, 0x01u, 0x17u, 0x02u, 0x17u, 0x03u, 0x17u, 0x04u, 0x17u, 0x06u, 0x17u, 0x07u, 0x16u, 0x08u, 0x16u,
    0x09u, 0x15u, 0x0Au, 0x15u, 0x0Cu, 0x14u, 0x0Du, 0x14u, 0x0Eu, 0x13u, 0x0Fu, 0x12u, 0x10u, 0x11u, 0x10u, 0x10u,
    0x11u, 0x10u, 0x12u, 0x0Fu, 0x13u, 0x0Eu, 0x14u, 0x0Du, 0x14u, 0x0Cu, 0x15u, 0x0Au, 0x15u, 0x09u, 0x16u, 0x08u,
    0x16u, 0x07u, 0x17u, 0x06u, 0x17u, 0x04u, 0x17u, 0x03u, 0x17u, 0x02u, 0x17u, 0x01u
};

static const uint8_t DUNGEON_BGM_RES_TBL[4] = {
    SND_BGM_DUNGEON_0_RES, SND_BGM_DUNGEON_1_RES, SND_BGM_DUNGEON_2, SND_BGM_DUNGEON_3_RES
};

static uint8_t item_divmod10(uint8_t val, uint8_t *out_ones) {
    uint8_t tens = 0u;
    while (val >= 10u) {
        val = (uint8_t)(val - 10u);
        tens++;
    }
    *out_ones = val;
    return tens;
}

static void item_set_oam(uint8_t idx, uint8_t y, uint8_t x, uint8_t tile, uint8_t attr) {
    AnimOamEntry *e = &g_oam_next[idx];
    e->y    = y;
    e->x    = x;
    e->tile = tile;
    e->attr = attr;
}

static void item_hide_oam(uint8_t idx) {
    AnimOamEntry *e = &g_oam_next[idx];
    e->y = 0u;
    e->x = 0u;
}

static void item_commit_oam(void) {
    memcpy((void *)shadow_OAM, g_oam_next, (uint16_t)g_anim_sh.oam_hi_water << 2);
}

static void item_hud_write_two_digits(uint16_t addr, uint8_t val) {
    uint8_t buf[2];
    uint8_t ones;
    uint8_t tens = item_divmod10(val, &ones);
    buf[0] = (tens > 0u) ? (uint8_t)(0x9Eu + tens) : 0x00u;
    buf[1] = (uint8_t)(0x9Eu + ones);
    vmemcpy((uint8_t *)addr, buf, 2u);
}

/* Update HUD center icon ($9A0A..$9A2C) in VBlank (exact Call_000_2bc2):
 *   mode 0 = normal/poison, mode 1 = active item ($AC..$AF), mode 2 = monster turn ($92..$95)
 */
static void item_hud_write_center(uint8_t mode, uint8_t poison_turns) {
    uint8_t top[2];
    uint8_t bot[3];
    uint8_t base;

    if (mode == 2u) {
        base   = 0x92u;
        bot[2] = (poison_turns > 0u) ? (uint8_t)(0x9Eu + poison_turns) : 0x00u;
    } else if (mode == 1u) {
        base   = 0xACu;
        bot[2] = 0x00u;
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

static void item_hud_write_buff_turns(uint8_t active_buff, uint8_t buff_turns) {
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
        uint8_t tens = item_divmod10(buff_turns, &ones);
        top[2] = (tens > 0u) ? (uint8_t)(0x9Eu + tens) : 0x00u;
        bot[2] = (uint8_t)(0x9Eu + ones);
    } else {
        top[2] = 0x00u;
        bot[2] = 0x00u;
    }
    vmemcpy((uint8_t *)0x9A0Du, top, 3u);
    vmemcpy((uint8_t *)0x9A2Du, bot, 3u);
}

/* Called via Bank-0 trampoline right after monsters_change_in_active_room()
 * and BEFORE monsters_run_turn() moves the newly transformed monsters.
 */
void anim_items_snapshot_post_change(const GameModel *m) {
    uint8_t i;
    g_item_anim.post_change_cnt = 0u;
    for (i = 0u; i < DUNGEON_MAX_MONSTERS && g_item_anim.post_change_cnt < ANIM_MAX_VIS_MONSTERS; i++) {
        const MonsterSlot *ms = &m->combat.monsters[i];
        if (ms->class_id >= 2u && ms->class_id < 28u && ms->room_id == m->dungeon.active_room) {
            VisMonster *vm = &g_item_anim.post_change_mons[g_item_anim.post_change_cnt++];
            vm->slot       = i;
            vm->class_id   = ms->class_id;
            vm->row        = ms->row;
            vm->col        = ms->col;
            vm->anim_state = ms->anim_state;
            vm->anim_mask  = ms->anim_mask;
        }
    }
}

static uint8_t item_find_vis_mon(uint8_t slot) {
    uint8_t i;
    for (i = 0u; i < g_anim_sh.vis_mon_cnt; i++) {
        if (g_anim_sh.vis_mons[i].slot == slot && g_anim_sh.vis_mons[i].class_id != 0u) {
            return i;
        }
    }
    return 0xFFu;
}

static uint8_t item_draw_damage_oam(uint8_t oam_idx, uint8_t y, uint8_t x, uint8_t dmg) {
    if (dmg >= 10u) {
        uint8_t ones;
        uint8_t tens = item_divmod10(dmg, &ones);
        item_set_oam(oam_idx++, y, x, (uint8_t)(0x10u + (tens << 1)), 0x10u);
        item_set_oam(oam_idx++, y, (uint8_t)(x + 8u), (uint8_t)(0x10u + (ones << 1)), 0x10u);
        return oam_idx;
    }
    item_hide_oam(oam_idx++);
    item_set_oam(oam_idx++, y, (uint8_t)(x + 4u), (uint8_t)(0x10u + (dmg << 1)), 0x10u);
    return oam_idx;
}

static uint8_t item_draw_monster_oam(
    uint8_t cid,
    uint8_t row,
    uint8_t col,
    uint8_t anim_idx,
    uint8_t oam_idx
) {
    uint8_t base_tile  = g_monster_vram_base[cid];
    uint8_t part_count = (uint8_t)(cn_monster_size_tier(cid) >> 1);
    uint8_t rec[20];
    uint8_t p;

    if (part_count == 0u || part_count > 4u || (uint8_t)(oam_idx + (uint8_t)(part_count << 1)) > 40u) {
        return oam_idx;
    }
    {
        uint16_t rec_addr = gfx_read_bank_u16(ASSET_BANK_2, (uint16_t)(0x5FB2u + ((uint16_t)anim_idx << 1)));
        gfx_read_bank_bytes(ASSET_BANK_2, rec_addr, rec, (uint16_t)(part_count * 5u));
    }

    for (p = 0u; p < part_count; p++) {
        uint8_t cr = (uint8_t)(row + rec[p * 5u + 0u]);
        uint8_t cc = (uint8_t)(col + rec[p * 5u + 1u]);
        uint8_t sy = (uint8_t)(cr * 16u + 16u);
        uint8_t sx = (uint8_t)(cc * 16u + 8u);
        uint8_t lt, la, rt, ra;

        if (g_item_anim.c23d_tile != 0u) {
            lt = g_item_anim.c23d_tile;
            rt = (uint8_t)(lt + 2u);
            la = 0x10u;
            ra = 0x10u;
        } else if (g_item_anim.c23e_tile != 0u) {
            lt = g_item_anim.c23e_tile;
            rt = lt;
            la = 0x00u;
            ra = 0x20u;
        } else if (cr < DUNGEON_ROOM_ROWS && cc < DUNGEON_ROOM_COLS &&
                   ((g_item_anim.vis_dark_rows[cr] & (uint16_t)(1u << cc)) != 0u)) {
            uint8_t grp = (uint8_t)((anim_idx >> 3) & 3u);
            uint8_t rev = (uint8_t)(part_count - 1u - p);
            const uint8_t *e;
            if (grp == 0u)      e = DARK_EYE_0[0];
            else if (grp == 1u) e = DARK_EYE_1[rev & 1u];
            else if (grp == 2u) e = DARK_EYE_2[rev & 1u];
            else                e = DARK_EYE_3[rev & 3u];
            lt = e[0]; la = e[1]; rt = e[2]; ra = e[3];
        } else {
            lt = (uint8_t)(base_tile + rec[p * 5u + 2u]);
            rt = (uint8_t)(base_tile + rec[p * 5u + 3u]);
            la = rec[p * 5u + 4u];
            ra = la;
        }
        item_set_oam(oam_idx++, sy, sx, lt, la);
        item_set_oam(oam_idx++, sy, (uint8_t)(sx + 8u), rt, ra);
    }
    return oam_idx;
}

static void item_render_frame(
    const GameModel *m,
    uint8_t          p_cloak_mode,
    uint8_t          overlay_mode,
    uint8_t          oy,
    uint8_t          ox,
    uint8_t          replace_mon_idx,
    uint8_t          mon_dmg
) {
    uint8_t py = (uint8_t)(g_anim_sh.vis_pr * 16u + 16u);
    uint8_t px = (uint8_t)(g_anim_sh.vis_pc * 16u + 8u);
    uint8_t oam_idx = 4u;
    uint8_t i;

    {
        uint8_t p_tile;
        if (p_cloak_mode == 1u) {
            p_tile = 0x70u;
        } else {
            p_tile = (uint8_t)((g_anim_sh.vis_pf & 3u) << 2);
            if (p_cloak_mode == 0u && m->combat.active_buff == BUFF_CLOAK) {
                p_tile = (uint8_t)(p_tile + 0x30u);
            }
        }
        item_set_oam(0u, py, px, p_tile, 0x00u);
        item_set_oam(1u, py, (uint8_t)(px + 8u), (uint8_t)(p_tile + 2u), 0x00u);
    }

    if (g_anim_sh.vis_fl_tens > 0u) {
        item_set_oam(2u, 0x90u, 0x90u, (uint8_t)(0x10u + (g_anim_sh.vis_fl_tens << 1)), 0x10u);
    } else {
        item_hide_oam(2u);
    }
    item_set_oam(3u, 0x90u, 0x98u, (uint8_t)(0x10u + (g_anim_sh.vis_fl_ones << 1)), 0x10u);

    if (overlay_mode == 1u) {
        item_set_oam(oam_idx++, oy, ox, 0x74u, 0x10u);
        item_set_oam(oam_idx++, oy, (uint8_t)(ox + 8u), 0x76u, 0x10u);
        item_set_oam(oam_idx++, (uint8_t)(oy - 16u), ox, 0x70u, 0x10u);
        item_set_oam(oam_idx++, (uint8_t)(oy - 16u), (uint8_t)(ox + 8u), 0x72u, 0x10u);
    } else if (overlay_mode == 2u) {
        for (i = 0u; i < 10u; i++) {
            item_set_oam(
                oam_idx++,
                (uint8_t)(oy + FAIGAA_SPR[i][0]),
                (uint8_t)(ox + FAIGAA_SPR[i][1]),
                FAIGAA_SPR[i][2],
                FAIGAA_SPR[i][3]
            );
        }
    } else if (overlay_mode == 3u) {
        if (g_item_anim.fairy_y > 0u && g_item_anim.fairy_y < 160u) {
            uint8_t ft = ((g_item_anim.fairy_flap & 0x08u) != 0u) ? 0x50u : 0x4Cu;
            item_set_oam(oam_idx++, g_item_anim.fairy_y, g_item_anim.fairy_x, ft, 0x10u);
            item_set_oam(oam_idx++, g_item_anim.fairy_y, (uint8_t)(g_item_anim.fairy_x + 8u), (uint8_t)(ft + 2u), 0x10u);
        }
    }

    for (i = 0u; i < g_anim_sh.vis_mon_cnt; i++) {
        const VisMonster *vm = &g_anim_sh.vis_mons[i];
        uint8_t cid = vm->class_id;
        if (cid < 2u || cid >= 28u) {
            continue;
        }
        if (i == replace_mon_idx) {
            uint8_t fp = cn_monster_footprint(cid);
            uint8_t dy = (fp == 3u || fp == 4u) ? 8u : 0u;
            uint8_t dx = (fp == 2u || fp == 4u) ? 8u : 0u;
            uint8_t my = (uint8_t)(vm->row * 16u + 16u + dy);
            uint8_t mx = (uint8_t)(vm->col * 16u + 8u + dx);
            oam_idx = item_draw_damage_oam(oam_idx, my, mx, mon_dmg);
        } else {
            uint8_t anim_idx = (uint8_t)(vm->anim_state & 0x7Fu);
            if ((g_monster_anim_tick & 0x20u) != 0u) {
                anim_idx = (uint8_t)(anim_idx ^ vm->anim_mask);
            }
            oam_idx = item_draw_monster_oam(cid, vm->row, vm->col, anim_idx, oam_idx);
        }
    }

    if (oam_idx > g_anim_sh.oam_hi_water) {
        g_anim_sh.oam_hi_water = oam_idx;
    }
    if (oam_idx < g_anim_sh.oam_hi_water) {
        memset(&g_oam_next[oam_idx], 0, (uint16_t)(g_anim_sh.oam_hi_water - oam_idx) << 2);
    }
}

static const uint16_t SPIRAL_BIT16[10] = {
    0x0001u, 0x0002u, 0x0004u, 0x0008u, 0x0010u,
    0x0020u, 0x0040u, 0x0080u, 0x0100u, 0x0200u
};

static void stage_vbl_quad1(uint16_t addr, const uint8_t q[4]) {
    uint8_t queued = 0u;
    disable_interrupts();
    if (g_vbl_quad_cnt < 2u) {
        uint8_t idx = g_vbl_quad_cnt;
        uint8_t off = (uint8_t)(idx << 2);
        g_vbl_quad_addr[idx]   = addr;
        g_vbl_quad_q[off]      = q[0];
        g_vbl_quad_q[off + 1u] = q[1];
        g_vbl_quad_q[off + 2u] = q[2];
        g_vbl_quad_q[off + 3u] = q[3];
        g_vbl_quad_cnt         = (uint8_t)(idx + 1u);
        queued = 1u;
    }
    enable_interrupts();
    if (queued == 0u) {
        vmemcpy((uint8_t *)addr, &q[0], 2u);
        vmemcpy((uint8_t *)(addr + 32u), &q[2], 2u);
    }
}

static void stage_vbl_quad2(uint16_t a0, const uint8_t q0[4], uint16_t a1, const uint8_t q1[4]) {
    stage_vbl_quad1(a0, q0);
    stage_vbl_quad1(a1, q1);
}

static void item_flush_drop(const GameModel *m) {
    if (g_item_anim.drop_pending != 0u) {
        uint8_t r  = g_item_anim.drop_r;
        uint8_t c  = g_item_anim.drop_c;
        uint8_t fp = g_item_anim.drop_fp;
        uint8_t q[4];
        if (fp <= 1u) {
            uint8_t is_dk = (uint8_t)((g_item_anim.vis_dark_rows[r] & SPIRAL_BIT16[c]) != 0u ? 1u : 0u);
            dv_get_cell_quad_dark(m, r, c, is_dk, q);
            stage_vbl_quad1((uint16_t)(0x9800u + (uint16_t)(r * 2u) * 32u + (uint16_t)(c << 1)), q);
        } else {
            uint8_t h = (fp == 3u || fp == 4u) ? 2u : 1u;
            uint8_t w = (fp == 2u || fp == 4u) ? 2u : 1u;
            uint8_t dr, dc;
            for (dr = 0u; dr < h; dr++) {
                for (dc = 0u; dc < w; dc++) {
                    uint8_t rr = (uint8_t)(r + dr);
                    uint8_t cc = (uint8_t)(c + dc);
                    uint8_t is_dk = (uint8_t)((g_item_anim.vis_dark_rows[rr] & SPIRAL_BIT16[cc]) != 0u ? 1u : 0u);
                    dv_get_cell_quad_dark(m, rr, cc, is_dk, q);
                    stage_vbl_quad1((uint16_t)(0x9800u + (uint16_t)(rr * 2u) * 32u + (uint16_t)(cc << 1)), q);
                }
            }
        }
        g_item_anim.drop_pending = 0u;
    }
}

static uint8_t step_spiral_once(const GameModel *m) {
    /* Exact ASM Bank 1 $5624 loops unbounded until a dark cell is found; on a
     * fully lit room, 416 banked lookups take ~14f of DMG CPU time, which we
     * match via empty_budget=60u when no target cells remain.
     * Fast 8-bit unsigned locals ensure scanning 100+ empty entries finishes well
     * within a single active-display frame (<15,000 T-states -> zero missed VBlanks!).
     */
    uint8_t has_target = 0u;
    uint8_t empty_budget = 60u;
    uint8_t idx = g_item_anim.spiral_idx;
    uint8_t rot = g_item_anim.spiral_rot;
    uint8_t lim = g_item_anim.spiral_limit;
    uint8_t dk  = g_item_anim.spiral_darken;
    uint8_t cr       = g_item_anim.spiral_cr;
    uint8_t cc       = g_item_anim.spiral_cc;
    uint8_t is_fairy = (uint8_t)(g_item_anim.kind == ITEM_ANIM_FAIRY);
    uint8_t lit_pace = (uint8_t)(is_fairy == 0u && dk == 0u && (g_item_anim.aux & 0x01u) != 0u);
    uint8_t ri;
    (void)m;

    if (lit_pace != 0u) {
        for (ri = 0u; ri < DUNGEON_ROOM_ROWS; ri++) {
            if (g_item_anim.vis_dark_rows[ri] != 0u) {
                has_target = 1u;
                break;
            }
        }
    }

    while (idx < lim) {
        uint8_t b  = SPIRAL_TBL_66E8[idx];
        uint8_t lo = (uint8_t)(b & 0x0Fu);
        uint8_t hi = (uint8_t)(b >> 4);
        uint8_t nr, nc;

        rot = (uint8_t)((rot + 1u) & 3u);
        if (rot == 0u) {
            nr = (uint8_t)(cr + lo);
            nc = (uint8_t)(cc + hi);
        } else if (rot == 1u) {
            nr = (uint8_t)(cr + hi);
            nc = (uint8_t)(cc - lo);
        } else if (rot == 2u) {
            nr = (uint8_t)(cr - lo);
            nc = (uint8_t)(cc - hi);
        } else {
            idx++;
            nr = (uint8_t)(cr - hi);
            nc = (uint8_t)(cc + lo);
        }

        if (nr < DUNGEON_ROOM_ROWS && nc < DUNGEON_ROOM_COLS) {
            uint16_t bit = SPIRAL_BIT16[nc];
            if (dk == 0u) {
                if ((g_item_anim.vis_dark_rows[nr] & bit) != 0u) {
                    g_item_anim.vis_dark_rows[nr] &= (uint16_t)(~bit);
                    g_item_anim.spiral_idx       = idx;
                    g_item_anim.spiral_rot       = rot;
                    g_item_anim.spiral_pend_addr = (uint16_t)(0x9800u + (uint16_t)(nr * 2u) * 32u + (uint16_t)(nc << 1));
                    dv_get_cell_quad_dark(m, nr, nc, 0u, g_item_anim.spiral_pend_q);
                    g_item_anim.spiral_pend_ok   = 1u;
                    if (is_fairy == 0u) {
                        for (ri = 0u; ri < g_anim_sh.vis_mon_cnt; ri++) {
                            if (g_anim_sh.vis_mons[ri].class_id != 0u &&
                                g_anim_sh.vis_mons[ri].row == nr &&
                                g_anim_sh.vis_mons[ri].col == nc) {
                                g_item_anim.aux |= 0x02u;
                                break;
                            }
                        }
                    }
                    return 0u;
                }
            } else {
                /* Exact ASM Bank 1 $56AB-$56B2: darkening consumes 1 tick on EVERY
                 * in-bounds (nr, nc) visit (including revisited center/axis entries),
                 * only staging a VRAM quad if the dark bit was previously 0.
                 */
                g_item_anim.spiral_idx = idx;
                g_item_anim.spiral_rot = rot;
                if ((g_item_anim.vis_dark_rows[nr] & bit) == 0u) {
                    g_item_anim.vis_dark_rows[nr] |= bit;
                    g_item_anim.spiral_pend_addr = (uint16_t)(0x9800u + (uint16_t)(nr * 2u) * 32u + (uint16_t)(nc << 1));
                    dv_get_cell_quad_dark(m, nr, nc, 1u, g_item_anim.spiral_pend_q);
                    g_item_anim.spiral_pend_ok   = 1u;
                    if (is_fairy == 0u) {
                        for (ri = 0u; ri < g_anim_sh.vis_mon_cnt; ri++) {
                            if (g_anim_sh.vis_mons[ri].class_id != 0u &&
                                g_anim_sh.vis_mons[ri].row == nr &&
                                g_anim_sh.vis_mons[ri].col == nc) {
                                g_item_anim.aux |= 0x02u;
                                break;
                            }
                        }
                    }
                }
                return 0u;
            }
        }
        if (lit_pace != 0u && has_target == 0u && --empty_budget == 0u) {
            g_item_anim.spiral_idx = idx;
            g_item_anim.spiral_rot = rot;
            return 0u;
        }
    }
    g_item_anim.spiral_idx = idx;
    g_item_anim.spiral_rot = rot;
    return 1u;
}

static void init_spiral(uint8_t cr, uint8_t cc, uint8_t limit, uint8_t darken) {
    uint8_t r;
    uint8_t any_dark = 0u;
    g_item_anim.spiral_idx     = 0u;
    g_item_anim.spiral_rot     = 0xFFu;
    g_item_anim.spiral_limit   = limit;
    g_item_anim.spiral_darken  = darken;
    g_item_anim.spiral_cr      = cr;
    g_item_anim.spiral_cc      = cc;
    g_item_anim.spiral_pend_ok = 0u;
    if (darken == 0u) {
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            if (g_item_anim.vis_dark_rows[r] != 0u) {
                any_dark = 1u;
                break;
            }
        }
    }
    /* Bit 0: pace already-lit Lamplit room scan; bit 2: 1-time OAM digit clear on spiral death */
    g_item_anim.aux = (darken == 0u && any_dark == 0u) ? 0x01u : 0x00u;
}

static void sync_all_vis_monsters_final(const GameModel *m) {
    uint8_t i;
    for (i = 0u; i < g_anim_sh.vis_mon_cnt; i++) {
        VisMonster *vm = &g_anim_sh.vis_mons[i];
        if (vm->class_id == 0u) continue;
        {
            const MonsterSlot *ms = &m->combat.monsters[vm->slot];
            if (ms->class_id == 0u || ms->room_id != m->dungeon.active_room) {
                vm->class_id = 0u;
            } else {
                vm->class_id   = ms->class_id;
                vm->row        = ms->row;
                vm->col        = ms->col;
                vm->anim_state = ms->anim_state;
                vm->anim_mask  = ms->anim_mask;
            }
        }
    }
}

static uint8_t finish_item_anim(const GameModel *m) {
    if (g_item_anim.hud_item_shown != 0u) {
        g_item_anim.hud_item_shown = 0u;
    }
    if (g_item_anim.spiral_pend_ok != 0u) {
        stage_vbl_quad1(g_item_anim.spiral_pend_addr, g_item_anim.spiral_pend_q);
        g_item_anim.spiral_pend_ok = 0u;
    }
    g_vbl_scy             = 0u;
    g_vbl_scx             = 0u;
    g_vbl_scroll_dirty    = 1u;
    g_item_anim.c23d_tile = 0u;
    g_item_anim.c23e_tile = 0u;

    /* If post-turn monster counterattacks or player death occurred, hand off to Bank 16! */
    if (g_anim_ev_cnt > 0u || g_anim_sh.pending_death != 0u) {
        item_flush_drop(m);
        g_item_anim.kind = ITEM_ANIM_NONE;
        item_hud_write_center(0u, g_anim_sh.vis_poison);
        return ANIM_TICK_HANDOFF_P1;
    }

    /* No P1 combat follows: mirror ASM $348C -> $0BBF 1-tick monster-turn HUD
     * portrait ($C108=1 -> $92..$95 unconditionally in ASM Jump_000_0bbf_InitGameState2,
     * verified live on both lit and dark 0-monster rooms) before returning to $8E..$91.
     */
    /* Write HUD center portrait BEFORE item_flush_drop(m) so the 4 HUD tiles
     * commit inside VBlank well before LY=128 (matching ITEM_ANIM_FIRE spiral path).
     */
    g_anim_sh.vis_poison = m->combat.poison_turns;
    item_hud_write_center(2u, g_anim_sh.vis_poison);
    if (g_anim_sh.vis_progress != m->dungeon.quest_progress) {
        g_anim_sh.vis_progress = m->dungeon.quest_progress;
        item_hud_write_two_digits(0x9A25u, g_anim_sh.vis_progress);
    }
    if (g_anim_sh.vis_hp != m->stats.hp) {
        g_anim_sh.vis_hp = m->stats.hp;
        item_hud_write_two_digits(0x9A02u, g_anim_sh.vis_hp);
    }
    item_flush_drop(m);
    item_hud_write_buff_turns(m->combat.active_buff, m->combat.buff_turns);
    if (g_anim_sh.pre_poison > 0u && m->stats.hp < g_anim_sh.pre_hp &&
        m->stats.hp >= 1u && m->stats.hp <= 3u) {
        gb_sound_play_low_hp(m->stats.hp);
    }

    if (m->dungeon.active_room == g_anim_sh.pre_active_room &&
        g_anim_sh.pre_active_room >= 1u && g_anim_sh.pre_active_room <= m->dungeon.room_count) {
        const DungeonRoom *rm = &m->dungeon.rooms[g_anim_sh.pre_active_room - 1u];
        uint8_t r, c;
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            if (rm->dark_rows[r] != g_item_anim.vis_dark_rows[r]) {
                g_item_anim.vis_dark_rows[r] = rm->dark_rows[r];
                for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                    dv_vram_draw_cell(m, r, c);
                }
            } else {
                for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                    if (rm->tiles[r][c] != g_anim_sh.pre_room_tiles[r][c]) {
                        /* Defer newly spawned Exit Door ($11) until ANIM_TICK_PLAY_EXIT_DOOR
                         * (matching ASM Jump_000_0c39_ExitDoorAppears after settle!).
                         */
                        if (g_anim_sh.pending_exit != 0u && rm->tiles[r][c] == TILE_EXIT_DOOR) {
                            continue;
                        }
                        dv_vram_draw_cell(m, r, c);
                        g_anim_sh.pre_room_tiles[r][c] = rm->tiles[r][c];
                    }
                }
            }
        }
    }

    sync_all_vis_monsters_final(m);
    g_anim_sh.vis_pr = m->dungeon.player_row;
    g_anim_sh.vis_pc = m->dungeon.player_col;
    g_anim_sh.vis_pf = m->dungeon.player_facing;
    item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
    g_item_anim.kind  = ITEM_ANIM_SETTLE_HUD;
    g_item_anim.timer = 1u;
    return ANIM_TICK_RUNNING;
}

static void get_vis_mon_center(uint8_t vidx, uint8_t *out_y, uint8_t *out_x) {
    if (vidx == 0xFFu) {
        *out_y = 64u;
        *out_x = 72u;
        return;
    }
    {
        const VisMonster *vm = &g_anim_sh.vis_mons[vidx];
        uint8_t fp = cn_monster_footprint(vm->class_id);
        uint8_t dy = (fp == 3u || fp == 4u) ? 8u : 0u;
        uint8_t dx = (fp == 2u || fp == 4u) ? 8u : 0u;
        *out_y = (uint8_t)(vm->row * 16u + 16u + dy);
        *out_x = (uint8_t)(vm->col * 16u + 8u + dx);
    }
}

static void commit_spell_kill(const GameModel *m, uint8_t vidx, uint8_t defer_hud_prog) {
    gb_sound_play(SND_SFX_MONSTER_KILL);
    if (vidx != 0xFFu) {
        g_item_anim.drop_r       = g_anim_sh.vis_mons[vidx].row;
        g_item_anim.drop_c       = g_anim_sh.vis_mons[vidx].col;
        g_item_anim.drop_fp      = cn_monster_footprint(g_anim_sh.vis_mons[vidx].class_id);
        g_item_anim.drop_pending = 1u;
        g_anim_sh.vis_mons[vidx].class_id = 0u;
    }
    if (defer_hud_prog == 0u && m->quest.quest_type == QUEST_MONSTER && g_anim_sh.vis_progress < 99u) {
        g_anim_sh.vis_progress++;
        item_hud_write_two_digits(0x9A25u, g_anim_sh.vis_progress);
    }
}

static uint8_t maybe_start_fire_death_spiral(const GameModel *m, uint8_t cr, uint8_t cc) {
    uint8_t r;
    if (m->dungeon.active_room < 1u || m->dungeon.active_room > m->dungeon.room_count) {
        return 0u;
    }
    {
        const DungeonRoom *rm = &m->dungeon.rooms[m->dungeon.active_room - 1u];
        uint8_t became_lit = 0u;
        uint8_t became_dark = 0u;
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            uint16_t pre = g_item_anim.vis_dark_rows[r];
            uint16_t cur = rm->dark_rows[r];
            if ((pre & (uint16_t)(~cur)) != 0u) became_lit = 1u;
            if ((cur & (uint16_t)(~pre)) != 0u) became_dark = 1u;
        }
        if (became_lit != 0u) {
            init_spiral(cr, cc, 0x68u, 0u);
            g_item_anim.aux  |= 0x04u;
            g_item_anim.kind  = ITEM_ANIM_SPIRAL_DEATH;
            g_item_anim.timer = 0u;
            return 1u;
        }
        if (became_dark != 0u) {
            init_spiral(cr, cc, 0x68u, 1u);
            g_item_anim.aux  |= 0x04u;
            g_item_anim.kind  = ITEM_ANIM_SPIRAL_DEATH;
            g_item_anim.timer = 0u;
            return 2u;
        }
    }
    return 0u;
}

/* -------------------------------------------------------------------------
 * Entrypoint: Detect & Start P2 Spell / Item / Fairy Animation
 * ------------------------------------------------------------------------- */

uint8_t anim_items_try_start(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              prev_run_outcome
) {
    uint8_t used_item = ITEM_NONE;
    uint8_t fairy_rescued = 0u;
    uint8_t died_now = (uint8_t)(prev_run_outcome == RUN_ACTIVE && m->dungeon.run_outcome == RUN_GAME_OVER);
    uint8_t i;
    uint8_t kind = ITEM_ANIM_NONE;

    if (res->prev_scene != SCENE_DUNGEON || res->scene != SCENE_DUNGEON) {
        return 0u;
    }
    if (res->turn_advanced == 0u && ebuf->count == 0u) {
        return 0u;
    }
    /* Allow Flight ($0C) to start even when landing on Hole ($0E/$1E) already
     * advanced m->current_floor to Floor N+1 (exact ASM: 0x4F -> move -> 0x42 Hole).
     */
    if (m->current_floor != g_anim_sh.pre_floor &&
        !(g_anim_sh.pre_substate == SUBSTATE_AIM_CURSOR &&
          g_anim_sh.pre_pending_item == ITEM_FLIGHT)) {
        return 0u;
    }

    for (i = 0u; i < ebuf->count; i++) {
        uint8_t t = ebuf->items[i].type;
        if (t == CN_EV_FAIRY_RESCUED) {
            fairy_rescued = 1u;
        } else if (t == CN_EV_ITEM_USED) {
            used_item = ebuf->items[i].a;
        }
    }
    if (g_item_anim.used_menu_item != ITEM_NONE) {
        used_item = g_item_anim.used_menu_item;
    }

    if (fairy_rescued != 0u ||
        (g_anim_sh.pre_substate == SUBSTATE_ADJ_ITEM &&
         g_anim_sh.pre_pending_item == ITEM_KEY &&
         m->combat.substate == SUBSTATE_EXPLORE &&
         res->turn_advanced != 0u)) {
        kind      = ITEM_ANIM_FAIRY;
        used_item = ITEM_KEY;
    } else if (g_item_anim.spell_ev_cnt > 0u &&
               g_anim_sh.pre_substate == SUBSTATE_AIM_CURSOR &&
               g_anim_sh.pre_pending_item == ITEM_FIRE) {
        kind      = ITEM_ANIM_FIRE;
        used_item = ITEM_FIRE;
    } else if (g_item_anim.spell_ev_cnt > 0u &&
               g_anim_sh.pre_substate == SUBSTATE_AIM_CURSOR &&
               g_anim_sh.pre_pending_item == ITEM_FAIGAA) {
        kind      = ITEM_ANIM_FAIGAA;
        used_item = ITEM_FAIGAA;
    } else if (g_anim_sh.pre_substate == SUBSTATE_AIM_CURSOR &&
               g_anim_sh.pre_pending_item == ITEM_FLIGHT &&
               m->combat.substate == SUBSTATE_EXPLORE &&
               res->turn_advanced != 0u) {
        kind      = ITEM_ANIM_FLIGHT;
        used_item = ITEM_FLIGHT;
    } else if (g_anim_sh.pre_substate == SUBSTATE_AIM_CURSOR &&
               g_anim_sh.pre_pending_item == ITEM_BOULDER &&
               m->combat.substate == SUBSTATE_EXPLORE &&
               res->turn_advanced != 0u) {
        kind      = ITEM_ANIM_BOULDER;
        used_item = ITEM_BOULDER;
    } else if (g_anim_sh.pre_substate == SUBSTATE_ADJ_ITEM &&
               g_anim_sh.pre_pending_item == ITEM_STAIRS &&
               m->combat.substate == SUBSTATE_EXPLORE &&
               res->turn_advanced != 0u) {
        kind      = ITEM_ANIM_STAIRS;
        used_item = ITEM_STAIRS;
    } else if (used_item == ITEM_CHANGE) {
        kind = ITEM_ANIM_CHANGE;
    } else if (used_item == ITEM_BOULDER) {
        kind = ITEM_ANIM_BOULDER;
    } else if (used_item == ITEM_LAMPLIT) {
        kind = ITEM_ANIM_LAMPLIT;
    } else if (used_item == ITEM_CLOAK) {
        kind = ITEM_ANIM_CLOAK;
    } else {
        return 0u;
    }

    g_anim_sh.vis_hp        = g_anim_sh.pre_hp;
    g_anim_sh.vis_poison    = g_anim_sh.pre_poison;
    g_anim_sh.vis_progress  = g_anim_sh.pre_progress;
    g_anim_sh.vis_pr        = g_anim_sh.pre_pr;
    g_anim_sh.vis_pc        = g_anim_sh.pre_pc;
    g_anim_sh.vis_pf        = g_anim_sh.pre_pf;
    g_anim_sh.vis_fl_tens   = item_divmod10(m->current_floor, &g_anim_sh.vis_fl_ones);
    g_anim_sh.pending_death = died_now;
    g_anim_sh.pending_exit  = (uint8_t)(g_anim_sh.pre_complete == 0u && m->dungeon.quest_complete != 0u);
    g_anim_sh.need_redraw   = 0u;
    g_anim_sh.oam_hi_water  = 40u;

    g_item_anim.kind            = kind;
    g_item_anim.subphase        = 0u;
    g_item_anim.timer           = 0u;
    g_item_anim.aux             = 0u;
    g_item_anim.orbit_rem       = 0u;
    g_item_anim.vbl_sub         = 1u;
    g_item_anim.started         = 0u;
    g_item_anim.last_vbl        = VBL_NOW8();
    g_item_anim.target_r        = g_anim_sh.pre_cursor_r;
    g_item_anim.target_c        = g_anim_sh.pre_cursor_c;
    g_item_anim.fairy_y         = 0u;
    g_item_anim.fairy_x         = 0u;
    g_item_anim.fairy_flap      = 0u;
    g_item_anim.had_monsters    = (uint8_t)(g_anim_sh.vis_mon_cnt > 0u);
    g_item_anim.c23d_tile       = 0u;
    g_item_anim.c23e_tile       = 0u;
    g_item_anim.cloak_vram_step = 0u;
    g_item_anim.hud_item_shown  = 0u;
    g_item_anim.drop_pending    = 0u;
    g_item_anim.spiral_pend_ok  = 0u;
    g_item_anim.spell_ev_idx    = 0u;
    memcpy(g_item_anim.vis_dark_rows, g_anim_sh.pre_dark_rows, sizeof(g_item_anim.vis_dark_rows));

    /* On Flight -> Hole, Floor 1 is already displayed (AIM_CURSOR); do NOT call
     * dv_prepare_dungeon_for_anim() which would see VIEW_DIRTY_FLOOR and draw Floor 2
     * prematurely before the player sinks into the Floor 1 hole!
     */
    if (!(kind == ITEM_ANIM_FLIGHT && m->current_floor != g_anim_sh.pre_floor)) {
        dv_prepare_dungeon_for_anim(m, used_item);
    }

    g_anim_active = 1u;
    memcpy(g_oam_next, (const void *)shadow_OAM, sizeof(g_oam_next));
    {
        uint8_t hi = 16u;
        for (i = 16u; i < 40u; i++) {
            if (g_oam_next[i].y != 0u) {
                hi = (uint8_t)(i + 1u);
            }
        }
        g_anim_sh.oam_hi_water = hi;
    }

    if (kind == ITEM_ANIM_FIRE) {
        g_item_anim.timer          = 0x48u;
        g_item_anim.hud_item_shown = 1u;
        g_item_anim.vbl_sub        = 1u;
        g_item_anim.last_vbl       = VBL_NOW8();
        gb_sound_play(SND_SFX_FIRE);
        item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
        return 1u;
    } else if (kind == ITEM_ANIM_FAIGAA) {
        g_item_anim.subphase       = 0u;
        g_item_anim.timer          = 0x48u;
        g_item_anim.hud_item_shown = 1u;
        g_item_anim.vbl_sub        = 1u;
        gb_sound_play(SND_SFX_FAIGAA);
        item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
    } else if (kind == ITEM_ANIM_CHANGE) {
        g_item_anim.subphase       = 0u;
        g_item_anim.timer          = 0x20u;
        g_item_anim.aux            = 0u;
        g_item_anim.hud_item_shown = 1u;
        g_item_anim.vbl_sub        = 1u;
        gb_sound_play(SND_SFX_CHANGE);
        item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
        item_commit_oam();
    } else if (kind == ITEM_ANIM_BOULDER) {
        uint8_t tr = g_item_anim.target_r;
        uint8_t tc = g_item_anim.target_c;
        /* Exact ASM Bank 1 $5588 -> $558D -> $5590: keep HUD icon & reticule
         * visible on onset frame f=0, then clear HUD icon, redraw boulder (+ r+1 bevel),
         * clear reticule, and begin 32-tick shake on tick 0!
         */
        if (g_anim_sh.pre_active_room >= 1u && g_anim_sh.pre_active_room <= m->dungeon.room_count) {
            const DungeonRoom *rm = &m->dungeon.rooms[g_anim_sh.pre_active_room - 1u];
            g_anim_sh.pre_room_tiles[tr][tc] = rm->tiles[tr][tc];
            if ((uint8_t)(tr + 1u) < DUNGEON_ROOM_ROWS) {
                g_anim_sh.pre_room_tiles[tr + 1u][tc] = rm->tiles[tr + 1u][tc];
            }
        }
        g_item_anim.subphase = 2u; /* f=1 clear HUD icon; f=2 draw boulder + shake */
        g_item_anim.timer    = 0x20u;
        g_item_anim.vbl_sub  = 1u;
        gb_sound_play(SND_SFX_BOULDER);
    } else if (kind == ITEM_ANIM_LAMPLIT) {
        init_spiral(g_anim_sh.pre_pr, g_anim_sh.pre_pc, 0x68u, 0u);
        g_item_anim.timer   = 1u; /* f=1 timer 1->0, f=3 pre-scan #1, f=5 flush #1 at LY=144 */
        g_item_anim.vbl_sub = 0u;
        gb_sound_play(SND_SFX_LAMPLIT);
        item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
        item_commit_oam();
    } else if (kind == ITEM_ANIM_CLOAK) {
        g_item_anim.subphase = 0u;
        g_item_anim.timer    = 0x18u;
        g_item_anim.vbl_sub  = 1u;
        item_render_frame(m, 1u, 0u, 0u, 0u, 0xFFu, 0u);
        item_commit_oam();
    } else if (kind == ITEM_ANIM_FAIRY) {
        uint8_t cr = g_item_anim.target_r;
        uint8_t cc = g_item_anim.target_c;
        if (g_anim_sh.pre_active_room >= 1u && g_anim_sh.pre_active_room <= m->dungeon.room_count) {
            g_anim_sh.pre_room_tiles[cr][cc] = m->dungeon.rooms[g_anim_sh.pre_active_room - 1u].tiles[cr][cc];
        }
        g_item_anim.hud_item_shown = 1u;
        g_item_anim.subphase       = 0u;
        g_item_anim.vbl_sub        = 1u;
        gb_sound_play(SND_SFX_FAIRY_UNLOCK);
        g_vbl_tile_defer = 1u;
        gb_anim_step_tile_anim_once();
        g_vbl_tile_defer = 0u;
    } else if (kind == ITEM_ANIM_FLIGHT) {
        uint8_t r, c;
        uint8_t landed_crumble = 0u;
        uint8_t landed_lava = 0u;
        uint8_t landed_hole = 0u;
        uint8_t nr = g_anim_sh.pre_cursor_r;
        uint8_t nc = g_anim_sh.pre_cursor_c;
        if (m->current_floor != g_anim_sh.pre_floor) {
            landed_hole = 1u;
        } else {
            nr = m->dungeon.player_row;
            nc = m->dungeon.player_col;
            if (g_anim_sh.pre_active_room >= 1u && g_anim_sh.pre_active_room <= m->dungeon.room_count) {
                const DungeonRoom *rm = &m->dungeon.rooms[g_anim_sh.pre_active_room - 1u];
                uint8_t lt = g_anim_sh.pre_room_tiles[nr][nc];
                if (lt == TILE_CRUMBLE && rm->tiles[nr][nc] == TILE_CRUMBLED) {
                    landed_crumble = 1u;
                } else if (lt == TILE_HOLE || lt == TILE_PILLAR_BODY) {
                    landed_hole = 1u;
                } else if (died_now != 0u &&
                           (lt == TILE_LAVA_A || lt == TILE_LAVA_B || lt == TILE_LAVA_PIER)) {
                    landed_lava = 1u;
                }
                for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
                    uint16_t diff = (uint16_t)(g_item_anim.vis_dark_rows[r] ^ rm->dark_rows[r]);
                    if (diff != 0u) {
                        g_item_anim.vis_dark_rows[r] = rm->dark_rows[r];
                        for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                            if ((diff & (uint16_t)(1u << c)) != 0u) {
                                dv_vram_draw_cell(m, r, c);
                            }
                        }
                    }
                    if (landed_crumble == 0u) {
                        for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                            if (rm->tiles[r][c] != g_anim_sh.pre_room_tiles[r][c]) {
                                if (g_anim_sh.pre_room_tiles[r][c] == TILE_CRUMBLED &&
                                    (rm->tiles[r][c] == TILE_HOLE || rm->tiles[r][c] == TILE_PILLAR_BODY)) {
                                    g_anim_sh.step_crumble_fx |= 0x01u;
                                }
                                dv_vram_draw_cell(m, r, c);
                                g_anim_sh.pre_room_tiles[r][c] = rm->tiles[r][c];
                            }
                        }
                    }
                }
            }
        }
        /* Exact ASM Bank 1 $5343->$348C:
         *   f=0: HUD keeps Flight icon ($AC), old pos, reticule ON, 0x4F plays
         *   f=1..2: pre-flight OAM + reticule ON
         *   f=3: VBlank moves player + clears reticule (+ crumbles $1F->$0F) + HUD Hero ($8E)
         *   If landed on Lava: hold pre-flight OAM f=0..2, hand off f=2 -> 0x00+0x49, on-lava f=3!
         *   If landed on Hole: hold pre-flight OAM f=0..2, hand off f=2 -> on-hole f=3 -> 0x42 at f=32!
         */
        gb_sound_play(SND_SFX_FLIGHT);
        if (landed_lava != 0u) {
            g_item_anim.subphase = 21u; /* f=1 clear HUD, f=2 handoff -> ANIM_TICK_HANDOFF_LAVA */
        } else if (landed_hole != 0u) {
            g_item_anim.subphase = 31u; /* f=1 clear HUD, f=2 handoff -> ANIM_TICK_HANDOFF_HOLE */
        } else if (landed_crumble != 0u) {
            gb_sound_play(0x45u);
            g_item_anim.spiral_pend_addr = (uint16_t)(0x9800u + (uint16_t)(nr * 2u) * 32u + (uint16_t)(nc << 1));
            dv_get_cell_quad_dark(m, nr, nc, 2u, g_item_anim.spiral_pend_q);
            g_item_anim.spiral_pend_ok   = 1u;
            g_anim_sh.pre_room_tiles[nr][nc] = TILE_CRUMBLED;
            g_anim_sh.step_crumble_fx |= 0x04u;
            g_item_anim.subphase = 13u; /* Crumble path: f0=$AC, f1-2=$8E, f3=$92+$0F, f4=$92+move, f5=$8E */
        } else {
            g_item_anim.subphase = 3u;  /* Floor path: f0=$AC, f1-2=$92, f3=$8E, f4-5=$8E+move */
        }
        g_item_anim.timer   = 1u;
        g_item_anim.vbl_sub = 1u;
    } else if (kind == ITEM_ANIM_STAIRS) {
        uint8_t tr = g_item_anim.target_r;
        uint8_t tc = g_item_anim.target_c;
        /* Exact ASM Bank 1 $53F2 -> $53F5 -> $5400 ($348C):
         *   f=0: HUD keeps Stairs icon ($AC..$AF), floor, reticule ON
         *   f=1..2: HUD switches to monster turn ($92..$95), floor, reticule ON
         *   f=3..4: VBlank draws Stairs tile + HUD returns to hero ($8E..$91), reticule ON
         *   f=5: VBlank clears reticule (Konami 1-tick OAM pipeline)
         */
        if (g_anim_sh.pre_active_room >= 1u && g_anim_sh.pre_active_room <= m->dungeon.room_count) {
            g_anim_sh.pre_room_tiles[tr][tc] = m->dungeon.rooms[g_anim_sh.pre_active_room - 1u].tiles[tr][tc];
        }
        g_item_anim.subphase = 3u;
        g_item_anim.timer    = 1u;
        g_item_anim.vbl_sub  = 1u;
        gb_sound_play(SND_SFX_STAIRS_ITEM);
    }

    g_item_anim.last_vbl = VBL_NOW8();
    return 1u;
}

/* -------------------------------------------------------------------------
 * 30 Hz Step Machine for All P2 Spell, Item & Fairy Rescue Animations
 * ------------------------------------------------------------------------- */

static uint8_t step_fairy_30hz(const GameModel *m) {
    uint8_t sp = g_item_anim.subphase;

    /* Subphase 0 ($41F3): replace Cage tile in VBlank, spawn Fairy, init octagon spiral, 0x20 fade, cure poison */
    if (sp == 0u) {
        uint8_t cr = g_item_anim.target_r;
        uint8_t cc = g_item_anim.target_c;
        dv_vram_draw_cell_dark(m, cr, cc, 0u);
        g_item_anim.fairy_flap = 1u;
        g_item_anim.fairy_y    = (uint8_t)(cr * 16u + 16u);
        g_item_anim.fairy_x    = (uint8_t)(cc * 16u + 8u);
        init_spiral(cr, cc, 0x0Du, 0u);
        g_item_anim.aux = 0x40u;
        gb_sound_fade_out(0x20u);
        g_anim_sh.vis_poison = 0u;
        g_item_anim.subphase = 1u;
        item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
        return ANIM_TICK_RUNNING;
    }

    /* Subphase 1 ($4229): octagon dark-fog reveal while decrementing 64-tick timer */
    if (sp == 1u) {
        if (g_item_anim.aux > 0u) {
            g_item_anim.aux--;
        }
        g_item_anim.fairy_flap++;
        if (step_spiral_once(m) != 0u) {
            g_item_anim.subphase = 2u;
        }
        item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
        return ANIM_TICK_RUNNING;
    }

    /* Subphase 2 ($4245): finish remaining 64-tick hold */
    if (sp == 2u) {
        g_item_anim.fairy_flap++;
        if (g_item_anim.aux > 0u) {
            g_item_anim.aux--;
            item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
            return ANIM_TICK_RUNNING;
        }
        g_item_anim.aux      = 0x18u;
        g_item_anim.subphase = 3u;
        item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
        return ANIM_TICK_RUNNING;
    }

    /* Subphase 3 ($4256): 24-tick hold -> check active-room monsters -> 0x67 or skip */
    if (sp == 3u) {
        g_item_anim.fairy_flap++;
        g_item_anim.aux--;
        if (g_item_anim.aux > 0u) {
            item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
            return ANIM_TICK_RUNNING;
        }
        if (g_item_anim.had_monsters != 0u) {
            g_item_anim.aux      = 7u;
            g_item_anim.subphase = 4u;
            gb_sound_play(SND_SFX_FAIRY_VANISH);
        } else {
            g_item_anim.aux       = 1u;
            g_item_anim.c23e_tile = 0u;
            g_item_anim.subphase  = 5u;
        }
        item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
        return ANIM_TICK_RUNNING;
    }

    /* Subphase 4 ($4278): 7-tick symmetric poof ($76/$74/$72/$70) then clear monsters */
    if (sp == 4u) {
        g_item_anim.fairy_flap++;
        g_item_anim.c23e_tile = FAIRY_POOF_TILES[(g_item_anim.aux >> 1) & 3u];
        g_item_anim.aux--;
        if (g_item_anim.aux > 0u) {
            item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
            return ANIM_TICK_RUNNING;
        }
        g_item_anim.c23e_tile = 0u;
        g_anim_sh.vis_mon_cnt = 0u;
        g_item_anim.aux       = 0x10u;
        g_item_anim.subphase  = 5u;
        item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
        return ANIM_TICK_RUNNING;
    }

    /* Subphase 5 ($4269): 16-tick (or 1-tick) pause */
    if (sp == 5u) {
        g_item_anim.fairy_flap++;
        g_item_anim.aux--;
        if (g_item_anim.aux > 0u) {
            item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
            return ANIM_TICK_RUNNING;
        }
        g_item_anim.aux      = 7u;
        g_item_anim.subphase = 6u;
        item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
        return ANIM_TICK_RUNNING;
    }

    /* Subphase 6 ($42A7): 7-tick pause -> play 0x1D Fairy Rescue BGM */
    if (sp == 6u) {
        g_item_anim.fairy_flap++;
        g_item_anim.aux--;
        if (g_item_anim.aux > 0u) {
            item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
            return ANIM_TICK_RUNNING;
        }
        g_item_anim.aux      = 8u;
        g_item_anim.subphase = 7u;
        gb_sound_play(SND_BGM_FAIRY_RESCUE);
        item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
        return ANIM_TICK_RUNNING;
    }

    /* Subphase 7 ($42BC): 7 ticks slide 1px away from player, tick 8 init orbit */
    if (sp == 7u) {
        g_item_anim.aux--;
        if (g_item_anim.aux > 0u) {
            uint8_t pf = (uint8_t)(g_anim_sh.pre_pf & 3u);
            g_item_anim.fairy_y = (uint8_t)((int16_t)g_item_anim.fairy_y + (int16_t)FAIRY_SLIDE_DY[pf]);
            g_item_anim.fairy_x = (uint8_t)((int16_t)g_item_anim.fairy_x + (int16_t)FAIRY_SLIDE_DX[pf]);
            g_item_anim.fairy_flap++;
            item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
            return ANIM_TICK_RUNNING;
        }
        {
            uint8_t pf = (uint8_t)(g_anim_sh.pre_pf & 3u);
            g_item_anim.fairy_flap++;
            g_item_anim.aux       = FAIRY_INIT_ANGLE[pf];
            g_item_anim.orbit_rem = FAIRY_ORBIT_LEN[pf];
            g_item_anim.subphase  = 8u;
        }
        item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
        return ANIM_TICK_RUNNING;
    }

    /* Subphase 8 ($4309): Exact Bank 2 $66AC quarter-circle orbit (121f R/L/U, 151f DOWN) */
    if (sp == 8u) {
        uint8_t ang  = g_item_anim.aux;
        uint8_t quad = 0u;
        uint8_t idx  = ang;
        uint8_t p0, p1;
        int8_t dy = 0, dx = 0;

        while (idx >= 30u) {
            idx = (uint8_t)(idx - 30u);
            quad++;
        }
        p0 = ORBIT_TBL_66AC[(uint8_t)(idx << 1)];
        p1 = ORBIT_TBL_66AC[(uint8_t)((idx << 1) + 1u)];
        if (quad == 0u) {
            dy = (int8_t)(-(int8_t)p0);
            dx = (int8_t)p1;
        } else if (quad == 1u) {
            dy = (int8_t)(-(int8_t)p1);
            dx = (int8_t)(-(int8_t)p0);
        } else if (quad == 2u) {
            dy = (int8_t)p0;
            dx = (int8_t)(-(int8_t)p1);
        } else {
            dy = (int8_t)p1;
            dx = (int8_t)p0;
        }
        {
            uint8_t py = (uint8_t)(g_anim_sh.vis_pr * 16u + 16u);
            uint8_t px = (uint8_t)(g_anim_sh.vis_pc * 16u + 8u);
            g_item_anim.fairy_y = (uint8_t)((int16_t)py + (int16_t)dy);
            g_item_anim.fairy_x = (uint8_t)((int16_t)px + (int16_t)dx);
        }
        g_item_anim.fairy_flap++;
        ang++;
        if (ang >= 120u) {
            ang = 0u;
        }
        g_item_anim.aux = ang;
        g_anim_sh.vis_pf = FAIRY_QUAD_FACE[quad & 3u];
        g_item_anim.orbit_rem--;
        if (g_item_anim.orbit_rem == 0u) {
            g_item_anim.subphase = 9u;
        }
        item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
        return ANIM_TICK_RUNNING;
    }

    /* Subphase 9 ($4343): Fairy flies straight up off screen until Y wraps >= 0xF0 */
    if (sp == 9u) {
        uint8_t ny;
        g_item_anim.fairy_flap++;
        ny = (uint8_t)(g_item_anim.fairy_y - 1u);
        g_item_anim.fairy_y = ny;
        if (ny >= 0xF0u) {
            g_item_anim.aux      = 0x30u;
            g_item_anim.subphase = 10u;
            gb_sound_fade_out(0x10u);
        }
        item_render_frame(m, 0u, 3u, 0u, 0u, 0xFFu, 0u);
        return ANIM_TICK_RUNNING;
    }

    /* Subphase 10 ($4361): 48-tick fade hold -> HUD progress + resume dungeon BGM */
    g_item_anim.aux--;
    if (g_item_anim.aux > 0u) {
        return ANIM_TICK_RUNNING;
    }
    g_item_anim.hud_item_shown = 0u;
    if (m->quest.quest_type == QUEST_FAIRY && g_anim_sh.vis_progress < 99u) {
        g_anim_sh.vis_progress++;
        item_hud_write_two_digits(0x9A25u, g_anim_sh.vis_progress);
    }
    if (m->ui.bgm_muted != 0u) {
        gb_sound_play(SND_STOP_BGM);
    } else if (g_anim_sh.pre_complete != 0u) {
        gb_sound_play(SND_BGM_EXIT_DOOR_RES);
    } else if (m->dungeon.is_dark_floor != 0u) {
        gb_sound_play(SND_BGM_DARK_FLOOR_RES);
    } else {
        gb_sound_play(DUNGEON_BGM_RES_TBL[m->dungeon.theme_id & 3u]);
    }
    return finish_item_anim(m);
}

static uint8_t step_item_30hz(const GameModel *m) {
    uint8_t kind = g_item_anim.kind;

    if (kind == ITEM_ANIM_SETTLE_HUD) {
        item_flush_drop(m);
        if (g_anim_sh.vis_progress != m->dungeon.quest_progress) {
            g_anim_sh.vis_progress = m->dungeon.quest_progress;
            item_hud_write_two_digits(0x9A25u, g_anim_sh.vis_progress);
        }
        item_hud_write_center(0u, g_anim_sh.vis_poison);
        /* When Exit Door is about to appear, ASM shows 1 tick of $8E..$91 with Floor
         * before Jump_000_0c39_ExitDoorAppears plays 0x2D+0x12 and draws TILE_EXIT_DOOR!
         */
        if (g_anim_sh.pending_exit != 0u && g_item_anim.timer > 0u) {
            g_item_anim.timer--;
            return ANIM_TICK_RUNNING;
        }
        if (g_anim_sh.pending_exit != 0u &&
            m->dungeon.active_room == g_anim_sh.pre_active_room &&
            g_anim_sh.pre_active_room >= 1u && g_anim_sh.pre_active_room <= m->dungeon.room_count) {
            const DungeonRoom *rm = &m->dungeon.rooms[g_anim_sh.pre_active_room - 1u];
            uint8_t r, c;
            for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
                for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                    if (rm->tiles[r][c] == TILE_EXIT_DOOR &&
                        g_anim_sh.pre_room_tiles[r][c] != TILE_EXIT_DOOR) {
                        dv_vram_draw_cell(m, r, c);
                        g_anim_sh.pre_room_tiles[r][c] = TILE_EXIT_DOOR;
                    }
                }
            }
        }
        g_item_anim.kind     = ITEM_ANIM_NONE;
        g_sprite_last_vbl    = VBL_NOW8();
        g_tile_anim_last_vbl = VBL_NOW8();
        {
            uint8_t ret = ANIM_TICK_DONE;
            if (g_anim_sh.pending_exit != 0u) {
                ret |= ANIM_TICK_PLAY_EXIT_DOOR;
                g_anim_sh.pending_exit = 0u;
            }
            if (g_anim_sh.need_redraw != 0u) {
                ret |= ANIM_TICK_NEED_ROOM_REDRAW;
                g_anim_sh.need_redraw = 0u;
            }
            return ret;
        }
    }

    if (kind == ITEM_ANIM_FIRE) {
        const SpellHitEvent *sev = &g_item_anim.spell_ev[0];
        uint8_t vidx = item_find_vis_mon(sev->slot);
        uint8_t my, mx;
        get_vis_mon_center(vidx, &my, &mx);

        g_item_anim.timer--;
        if (g_item_anim.timer >= 0x18u) {
            int8_t jit = FIRE_Y_JITTER[(g_item_anim.timer >> 2) & 3u];
            item_render_frame(m, 0u, 1u, (uint8_t)((int16_t)my + (int16_t)jit), mx, 0xFFu, 0u);
            return ANIM_TICK_RUNNING;
        }
        item_render_frame(m, 0u, 0u, 0u, 0u, vidx, sev->damage);
        if (g_item_anim.timer == 0u) {
            uint8_t mr = (vidx != 0xFFu) ? g_anim_sh.vis_mons[vidx].row : g_item_anim.target_r;
            uint8_t mc = (vidx != 0xFFu) ? g_anim_sh.vis_mons[vidx].col : g_item_anim.target_c;
            g_item_anim.hud_item_shown = 0u;
            if (sev->killed != 0u) {
                if (vidx != 0xFFu) {
                    g_item_anim.drop_r       = g_anim_sh.vis_mons[vidx].row;
                    g_item_anim.drop_c       = g_anim_sh.vis_mons[vidx].col;
                    g_item_anim.drop_fp      = cn_monster_footprint(g_anim_sh.vis_mons[vidx].class_id);
                    g_item_anim.drop_pending = 1u;
                    g_anim_sh.vis_mons[vidx].class_id = 0u;
                }
                {
                    uint8_t sp_dir = maybe_start_fire_death_spiral(m, mr, mc);
                    if (sp_dir != 0u) {
                        /* Match ASM $5AF2: write HUD center + progress inside VBlank before LY=128,
                         * fire 0x38 then 0x55/0x56 in exact ASM order, and stage lit drop.
                         */
                        item_hud_write_center(0u, g_anim_sh.vis_poison);
                        if (m->quest.quest_type == QUEST_MONSTER && g_anim_sh.vis_progress < 99u) {
                            g_anim_sh.vis_progress++;
                            item_hud_write_two_digits(0x9A25u, g_anim_sh.vis_progress);
                        }
                        gb_sound_play(SND_SFX_MONSTER_KILL);
                        gb_sound_play((sp_dir == 1u) ? SND_SFX_LAMPLIT : SND_SFX_DARKEN);
                        item_flush_drop(m);
                        return ANIM_TICK_RUNNING;
                    }
                }
                /* Commit HUD center portrait + progress inside VBlank BEFORE 0x38 sound
                 * dispatch (whose snd_unlock_bank_and_drain can push VRAM writes past LY=128),
                 * while keeping 0x38 strictly BEFORE finish_item_anim's poison 0x6F.
                 */
                if (g_anim_ev_cnt == 0u && g_anim_sh.pending_death == 0u) {
                    g_anim_sh.vis_poison = m->combat.poison_turns;
                    item_hud_write_center(2u, g_anim_sh.vis_poison);
                    if (g_anim_sh.vis_progress != m->dungeon.quest_progress) {
                        g_anim_sh.vis_progress = m->dungeon.quest_progress;
                        item_hud_write_two_digits(0x9A25u, g_anim_sh.vis_progress);
                    }
                    if (g_anim_sh.vis_hp != m->stats.hp) {
                        g_anim_sh.vis_hp = m->stats.hp;
                        item_hud_write_two_digits(0x9A02u, g_anim_sh.vis_hp);
                    }
                }
                gb_sound_play(SND_SFX_MONSTER_KILL);
                return finish_item_anim(m);
            }
            return finish_item_anim(m);
        }
        return ANIM_TICK_RUNNING;
    }

    if (kind == ITEM_ANIM_FAIGAA) {
        if (g_item_anim.subphase == 0u) {
            g_item_anim.timer--;
            if (g_item_anim.timer > 0u) {
                int8_t jit = FIRE_Y_JITTER[(g_item_anim.timer >> 2) & 3u];
                uint8_t by = (uint8_t)(g_item_anim.target_r * 16u + 16u);
                uint8_t bx = (uint8_t)(g_item_anim.target_c * 16u + 8u);
                item_render_frame(m, 0u, 2u, (uint8_t)((int16_t)by + (int16_t)jit), bx, 0xFFu, 0u);
                return ANIM_TICK_RUNNING;
            }
            /* End of 72-tick inferno -> 1-tick normal monster frame before target 0 digits (ASM $43FB) */
            item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
            g_item_anim.subphase     = 1u;
            g_item_anim.spell_ev_idx = 0u;
            g_item_anim.timer        = 0x17u;
            return ANIM_TICK_RUNNING;
        }
        {
            const SpellHitEvent *sev = &g_item_anim.spell_ev[g_item_anim.spell_ev_idx];
            uint8_t vidx = item_find_vis_mon(sev->slot);
            g_item_anim.timer--;
            item_render_frame(m, 0u, 0u, 0u, 0u, vidx, sev->damage);
            if (g_item_anim.timer == 0u) {
                if (sev->killed != 0u) {
                    commit_spell_kill(m, vidx, 0u);
                }
                g_item_anim.spell_ev_idx++;
                if (g_item_anim.spell_ev_idx < g_item_anim.spell_ev_cnt) {
                    g_item_anim.timer = 0x17u;
                    return ANIM_TICK_RUNNING;
                }
                g_item_anim.hud_item_shown = 0u;
                return finish_item_anim(m);
            }
            return ANIM_TICK_RUNNING;
        }
    }

    if (kind == ITEM_ANIM_CHANGE) {
        if (g_item_anim.subphase == 0u) {
            g_item_anim.timer--;
            if (g_item_anim.timer == 0u) {
                g_item_anim.timer     = 0x18u;
                g_item_anim.c23d_tile = 0u;
                g_item_anim.subphase  = 1u;
                g_anim_sh.vis_mon_cnt = g_item_anim.post_change_cnt;
                memcpy(g_anim_sh.vis_mons, g_item_anim.post_change_mons, sizeof(g_anim_sh.vis_mons));
                item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
                return ANIM_TICK_RUNNING;
            }
            if ((g_item_anim.timer & 0x02u) != 0u) {
                g_item_anim.aux++;
                if (g_item_anim.aux >= 2u) {
                    g_item_anim.aux = 0u;
                }
                g_item_anim.c23d_tile = CHANGE_POOF_TILES[g_item_anim.aux];
                item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
            }
            return ANIM_TICK_RUNNING;
        }
        g_item_anim.timer--;
        if (g_item_anim.timer == 0u) {
            g_item_anim.hud_item_shown = 0u;
            return finish_item_anim(m);
        }
        return ANIM_TICK_RUNNING;
    }

    if (kind == ITEM_ANIM_BOULDER) {
        if (g_item_anim.subphase != 0u) {
            uint8_t tr = g_item_anim.target_r;
            uint8_t tc = g_item_anim.target_c;
            uint8_t q0[4];
            uint16_t a0 = (uint16_t)(0x9800u + (uint16_t)(tr * 2u) * 32u + (uint16_t)(tc << 1));
            if (g_item_anim.subphase == 2u) {
                item_hud_write_center(0u, g_anim_sh.vis_poison);
            }
            g_item_anim.subphase = 0u;
            /* Stage Boulder cell (+ r+1 bevel) & scroll atomically for VBlank f=2->3;
             * clear reticule in g_oam_next (committed at f=3 -> visible cleared on f=4!).
             */
            dv_get_cell_quad_dark(m, tr, tc, 2u, q0);
            if ((uint8_t)(tr + 1u) < DUNGEON_ROOM_ROWS) {
                uint8_t q1[4];
                uint16_t a1 = (uint16_t)(0x9800u + (uint16_t)((tr + 1u) * 2u) * 32u + (uint16_t)(tc << 1));
                dv_get_cell_quad_dark(m, (uint8_t)(tr + 1u), tc, 2u, q1);
                stage_vbl_quad2(a0, q0, a1, q1);
            } else {
                stage_vbl_quad1(a0, q0);
            }
            item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
        }
        g_item_anim.timer--;
        if (g_item_anim.timer == 0u) {
            g_vbl_scy          = 0u;
            g_vbl_scx          = 0u;
            g_vbl_scroll_dirty = 1u;
            return finish_item_anim(m);
        }
        {
            uint8_t idx = (uint8_t)(g_item_anim.timer & 7u);
            g_vbl_scy          = BOULDER_SHAKE[idx][0];
            g_vbl_scx          = BOULDER_SHAKE[idx][1];
            g_vbl_scroll_dirty = 1u;
        }
        return ANIM_TICK_RUNNING;
    }

    if (kind == ITEM_ANIM_LAMPLIT || kind == ITEM_ANIM_SPIRAL_DEATH) {
        if (g_item_anim.timer > 0u) {
            g_item_anim.timer--;
            return ANIM_TICK_RUNNING;
        }
        {
            uint8_t done = step_spiral_once(m);
            if ((g_item_anim.aux & 0x06u) != 0u) {
                g_item_anim.aux &= (uint8_t)~0x06u;
                item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
            }
            if (done != 0u) {
                return finish_item_anim(m);
            }
        }
        return ANIM_TICK_RUNNING;
    }

    if (kind == ITEM_ANIM_CLOAK) {
        g_item_anim.timer--;
        if (g_item_anim.timer == 0u) {
            g_item_anim.subphase        = 1u;
            g_item_anim.cloak_vram_step = 0u;
            gb_sound_play(SND_SFX_CLOAK);
        }
        return ANIM_TICK_RUNNING;
    }

    if (kind == ITEM_ANIM_FAIRY) {
        return step_fairy_30hz(m);
    }

    if (kind == ITEM_ANIM_FLIGHT) {
        if (g_item_anim.subphase == 20u) {
            /* f=2: keep pre-flight OAM+reticule for f=2, hand off to Bank 18 Lava (0x00+0x49, on-lava f=3) */
            g_item_anim.kind = ITEM_ANIM_NONE;
            return ANIM_TICK_HANDOFF_LAVA;
        }
        if (g_item_anim.subphase == 30u) {
            /* f=2: keep pre-flight OAM+reticule for f=2, hand off to Bank 18 Hole (on-hole f=3, 0x42 f=32) */
            g_item_anim.kind = ITEM_ANIM_NONE;
            return ANIM_TICK_HANDOFF_HOLE;
        }
        if (g_item_anim.subphase == 2u) {
            g_item_anim.subphase = 1u;
            return ANIM_TICK_RUNNING;
        }
        if (g_item_anim.subphase == 1u) {
            g_item_anim.subphase = 0u;
            g_anim_sh.vis_pr = m->dungeon.player_row;
            g_anim_sh.vis_pc = m->dungeon.player_col;
            item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
            item_commit_oam();
            return ANIM_TICK_RUNNING;
        }
        if (g_item_anim.subphase == 12u) {
            g_item_anim.subphase = 11u;
            if (g_item_anim.spiral_pend_ok != 0u) {
                stage_vbl_quad1(g_item_anim.spiral_pend_addr, g_item_anim.spiral_pend_q);
                g_item_anim.spiral_pend_ok = 0u;
            }
            return ANIM_TICK_RUNNING;
        }
        if (g_item_anim.subphase == 11u) {
            g_item_anim.subphase = 10u;
            g_anim_sh.vis_pr = m->dungeon.player_row;
            g_anim_sh.vis_pc = m->dungeon.player_col;
            item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
            item_commit_oam();
            return ANIM_TICK_RUNNING;
        }
        if (g_item_anim.subphase == 9u) {
            if (g_anim_ev_cnt > 0u || g_anim_sh.pending_death != 0u) {
                return finish_item_anim(m);
            }
            item_hud_write_center(0u, g_anim_sh.vis_poison);
            g_item_anim.kind     = ITEM_ANIM_NONE;
            g_sprite_last_vbl    = VBL_NOW8();
            g_tile_anim_last_vbl = VBL_NOW8();
            return ANIM_TICK_DONE;
        }
        return ANIM_TICK_RUNNING;
    }

    if (kind == ITEM_ANIM_STAIRS) {
        if (g_item_anim.subphase == 2u) {
            uint8_t tr = g_item_anim.target_r;
            uint8_t tc = g_item_anim.target_c;
            uint8_t q[4];
            g_item_anim.subphase = 1u;
            dv_get_cell_quad_dark(m, tr, tc, 2u, q);
            stage_vbl_quad1((uint16_t)(0x9800u + (uint16_t)(tr * 2u) * 32u + (uint16_t)(tc << 1)), q);
            return ANIM_TICK_RUNNING;
        }
        if (g_item_anim.subphase == 1u) {
            g_item_anim.subphase = 0u;
            item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
            item_commit_oam();
            return ANIM_TICK_RUNNING;
        }
        return ANIM_TICK_RUNNING;
    }

    return finish_item_anim(m);
}

/* -------------------------------------------------------------------------
 * Per-VBlank Entrypoint (Hardware sys_time VBlank Clock Lock)
 * ------------------------------------------------------------------------- */

static uint8_t anim_items_tick_one_vbl(const GameModel *m) {
    /* Cloak subphase 1 ($C001=4, Call_000_2229_CopyVramStep) runs at 60 Hz,
     * pausing 30 Hz BG tile animations (matching ASM jr_000_0237).
     */
    if (g_item_anim.kind == ITEM_ANIM_CLOAK && g_item_anim.subphase == 1u) {
        uint8_t step = ++g_item_anim.cloak_vram_step;
        if (step >= 0x40u) {
            item_render_frame(m, 0u, 0u, 0u, 0u, 0xFFu, 0u);
            item_commit_oam();
            return finish_item_anim(m);
        }
        if ((step & 0x03u) == 0u) {
            uint8_t b = (uint8_t)(((step >> 2) & 0x0Fu) << 1);
            uint16_t src_base = (uint16_t)(0x8300u + ((uint16_t)(g_anim_sh.pre_pf & 3u) << 6) + b);
            uint16_t dst_base = (uint16_t)(0x8700u + b);
            uint8_t tmp[2];
            vmemcpy(tmp, (uint8_t *)src_base, 2u);
            vmemcpy((uint8_t *)dst_base, tmp, 2u);
            vmemcpy(tmp, (uint8_t *)(src_base + 0x20u), 2u);
            vmemcpy((uint8_t *)(dst_base + 0x20u), tmp, 2u);
        }
        return ANIM_TICK_RUNNING;
    }

    if (g_item_anim.vbl_sub == 0u) {
        uint8_t prev_kind = g_item_anim.kind;
        uint8_t r;
        g_item_anim.vbl_sub = 1u;
        if (prev_kind != ITEM_ANIM_FLIGHT && prev_kind != ITEM_ANIM_STAIRS) {
            item_commit_oam();
        }
        r = step_item_30hz(m);
        if (prev_kind == ITEM_ANIM_LAMPLIT ||
            prev_kind == ITEM_ANIM_FAIRY ||
            prev_kind == ITEM_ANIM_SPIRAL_DEATH ||
            g_item_anim.kind == ITEM_ANIM_SPIRAL_DEATH) {
            /* Defer 16B $95F0/$9310 tile updates into VBlank ISR (LY=144 -> zero tear). */
            g_vbl_tile_defer = 1u;
            gb_anim_step_tile_anim_once();
            g_vbl_tile_defer = 0u;
        }
        return r;
    }
    g_item_anim.vbl_sub = 0u;
    if (g_item_anim.kind == ITEM_ANIM_BOULDER) {
        if (g_item_anim.subphase == 2u) {
            item_hud_write_center(0u, g_anim_sh.vis_poison);
            g_item_anim.subphase = 1u;
        } else {
            /* Commit cleared-reticule g_oam_next on f=3 (DMA loads for f=4!) */
            item_commit_oam();
        }
        g_vbl_tile_defer = 1u;
        gb_anim_step_tile_anim_once();
        g_vbl_tile_defer = 0u;
        return ANIM_TICK_RUNNING;
    }
    if (g_item_anim.kind == ITEM_ANIM_LAMPLIT ||
        g_item_anim.kind == ITEM_ANIM_FAIRY ||
        g_item_anim.kind == ITEM_ANIM_SPIRAL_DEATH) {
        /* Stage pending drop or precomputed spiral/octagon quad for next VBlank ISR (LY=144). */
        if (g_item_anim.drop_pending != 0u) {
            item_flush_drop(m);
        } else if (g_item_anim.spiral_pend_ok != 0u) {
            stage_vbl_quad1(g_item_anim.spiral_pend_addr, g_item_anim.spiral_pend_q);
            g_item_anim.spiral_pend_ok = 0u;
        }
        return ANIM_TICK_RUNNING;
    }
    if (g_item_anim.kind == ITEM_ANIM_FLIGHT) {
        if (g_item_anim.subphase == 21u) {
            /* Flight -> Lava f=1: clear Flight HUD icon, keep pre-flight OAM + reticule */
            item_hud_write_center(0u, g_anim_sh.vis_poison);
            g_item_anim.subphase = 20u;
            return ANIM_TICK_RUNNING;
        }
        if (g_item_anim.subphase == 31u) {
            /* Flight -> Hole f=1: clear Flight HUD icon, keep pre-flight OAM + reticule */
            item_hud_write_center(0u, g_anim_sh.vis_poison);
            g_item_anim.subphase = 30u;
            gb_anim_step_tile_anim_once();
            return ANIM_TICK_RUNNING;
        }
        if (g_item_anim.subphase == 3u) {
            item_hud_write_center(2u, g_anim_sh.vis_poison);
            g_item_anim.subphase = 2u;
        } else if (g_item_anim.subphase == 1u) {
            item_hud_write_center(0u, g_anim_sh.vis_poison);
        } else if (g_item_anim.subphase == 0u) {
            if (g_anim_ev_cnt > 0u || g_anim_sh.pending_death != 0u) {
                return finish_item_anim(m);
            }
            g_item_anim.kind     = ITEM_ANIM_NONE;
            g_sprite_last_vbl    = VBL_NOW8();
            g_tile_anim_last_vbl = VBL_NOW8();
            return ANIM_TICK_DONE;
        } else if (g_item_anim.subphase == 13u) {
            item_hud_write_center(0u, g_anim_sh.vis_poison);
            g_item_anim.subphase = 12u;
        } else if (g_item_anim.subphase == 11u) {
            item_hud_write_center(2u, g_anim_sh.vis_poison);
        } else if (g_item_anim.subphase == 10u) {
            /* Keep Monster face ($92) on f=5 alongside moved player + $0F (matching ASM f=4) */
            g_item_anim.subphase = 9u;
        }
        gb_anim_step_tile_anim_once();
        return ANIM_TICK_RUNNING;
    }
    if (g_item_anim.kind == ITEM_ANIM_STAIRS) {
        if (g_item_anim.subphase == 3u) {
            item_hud_write_center(2u, g_anim_sh.vis_poison);
            g_item_anim.subphase = 2u;
        } else if (g_item_anim.subphase == 1u) {
            item_hud_write_center(0u, g_anim_sh.vis_poison);
        } else if (g_item_anim.subphase == 0u) {
            if (g_anim_ev_cnt > 0u || g_anim_sh.pending_death != 0u) {
                return finish_item_anim(m);
            }
            g_item_anim.kind     = ITEM_ANIM_NONE;
            g_sprite_last_vbl    = VBL_NOW8();
            g_tile_anim_last_vbl = VBL_NOW8();
            return ANIM_TICK_DONE;
        }
        gb_anim_step_tile_anim_once();
        return ANIM_TICK_RUNNING;
    }
    if (g_item_anim.kind != ITEM_ANIM_SETTLE_HUD) {
        item_flush_drop(m);
    }
    gb_anim_step_tile_anim_once();
    return ANIM_TICK_RUNNING;
}

uint8_t anim_items_tick(const GameModel *m) {
    uint8_t now;
    uint8_t dt;

    if (g_item_anim.kind == ITEM_ANIM_NONE) {
        return ANIM_TICK_DONE;
    }
    now = VBL_NOW8();
    if (g_item_anim.started == 0u) {
        g_item_anim.started = 1u;
        dt = (uint8_t)(now - g_item_anim.last_vbl);
        if (dt == 0u) {
            dt = 1u;
        } else if (dt > 2u) {
            dt = 2u;
        }
        g_item_anim.last_vbl = now;
    } else {
        dt = (uint8_t)(now - g_item_anim.last_vbl);
        if (dt == 0u) {
            return ANIM_TICK_RUNNING;
        }
        if (dt > 4u) {
            dt = 4u;
        }
        g_item_anim.last_vbl = now;
    }
    while (dt--) {
        uint8_t r = anim_items_tick_one_vbl(m);
        if ((r & (ANIM_TICK_DONE | ANIM_TICK_HANDOFF_P1 | ANIM_TICK_HANDOFF_LAVA | ANIM_TICK_HANDOFF_HOLE)) != 0u) {
            return r;
        }
        /* Defer remaining catch-up ticks by 1 frame whenever a VBlank BG quad is
         * staged, so the BG quad flushes cleanly on its own VBlank before the next
         * OAM commit (preserving exact 0-drift duration AND zero BG/OAM collapse).
         */
        if (dt != 0u && g_vbl_quad_cnt != 0u) {
            g_item_anim.last_vbl = (uint8_t)(now - dt);
            break;
        }
    }
    return ANIM_TICK_RUNNING;
}
