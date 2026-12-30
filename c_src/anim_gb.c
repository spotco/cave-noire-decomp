/*
 * Cave Noire — GBDK Bank 16 Animation & Sprite Renderer (c_src/anim_gb.c)
 *
 * Compiled into ROM Bank 16 (-Wf-bo16). Calls ONLY Bank-0 primitives
 * (GBDK OAM/vmemcpy, gfx_loader.c Bank-0 ROM/sound helpers, dungeon_view.c
 * dv_vram_draw_cell) — NEVER calls another banked ROM bank directly.
 *
 * ASM Provenance (verified against src/bank_000.asm, src/bank_001.asm & live PyBoy):
 *   - Player melee slash & damage digits : Bank 1 $5A59-$5BD8, $58D5-$59EA, Bank 0 $3960
 *   - Monster windup reticule & shake    : Bank 1 $59F1-$5A58, $581D-$58D4, $58EE-$5917
 *   - Low-HP warning chimes (1..3 HP)    : Bank 1 $5BBA-$5BC5 (0x57 / 0x6E / 0x6F)
 *   - Pre-Game-Over 64-tick collapse     : Bank 0 $0C13-$0C38, $0D0F-$0D1F ($C149=$40, $64/$66, 0x3C)
 *   - Game Over 4-step fade-to-white     : Bank 1 $70AE-$70CC / Bank 0 $3105 (6f x 4 = 24f)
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
static const uint8_t DARK_EYE_OAM_0[1][4] = {
    { 0x8Cu, 0x10u, 0x8Cu, 0x30u }
};
static const uint8_t DARK_EYE_OAM_1[2][4] = {
    { 0x4Au, 0x10u, 0x4Au, 0x30u },
    { 0x48u, 0x10u, 0x48u, 0x30u }
};
static const uint8_t DARK_EYE_OAM_2[2][4] = {
    { 0x8Cu, 0x30u, 0x46u, 0x00u },
    { 0x46u, 0x00u, 0x8Cu, 0x10u }
};
static const uint8_t DARK_EYE_OAM_3[4][4] = {
    { 0x4Au, 0x30u, 0x46u, 0x00u },
    { 0x46u, 0x00u, 0x4Au, 0x10u },
    { 0x48u, 0x30u, 0x46u, 0x00u },
    { 0x46u, 0x00u, 0x48u, 0x10u }
};

/* Animation state machine phases */
enum {
    APHASE_IDLE           = 0u,
    APHASE_PLAYER_MELEE   = 1u, /* Bank 1 $5A91 / $58D5 (40 or 56 ticks) */
    APHASE_MON_SWING_INIT = 2u, /* Bank 1 $59F1 (1 tick: 0x3B swing SFX) */
    APHASE_MON_WINDUP     = 3u, /* Bank 1 $5A26 (24 ticks: player 4-corner reticule) */
    APHASE_MON_HIT        = 4u, /* Bank 1 $58E7-$5917 (40 or 56 ticks: shake + digits) */
    APHASE_MON_COMMIT     = 5u, /* Bank 1 $5A49 (1 tick: HUD HP update + low-HP chime) */
    APHASE_DEATH_PRE      = 6u, /* 1-tick $0B33 transition before $0C13 death trigger */
    APHASE_DEATH_HOLD     = 7u, /* Bank 0 $0C13/$0D0F (64 ticks = 128 VBlanks, $64/$66) */
    APHASE_DEATH_FADE     = 8u, /* Bank 1 $70BF / $3105 (24 VBlanks 4-step white fade) */
    APHASE_SETTLE_FLUSH   = 9u  /* 1-tick OAM pipeline flush after melee-only combat */
};

/* Bank-0 accessible queue & shared view-layer WRAM (shared with Bank 17 anim_items_gb.c) */
uint8_t         g_anim_active;
CombatAnimEvent g_anim_ev_buf[ANIM_MAX_EVENTS];
uint8_t         g_anim_ev_cnt;
AnimOamEntry    g_oam_next[40];
AnimSharedState g_anim_sh;
AnimItemState   g_item_anim;
AnimTransState  g_trans_anim;

static uint8_t    g_phase;
static uint8_t    g_vbl_sub;       /* 0/1 sub-frame counter for 30 Hz ASM tick rate */
static uint8_t    g_timer;         /* ASM $c530 / $c033 / $c149 countdown or counter */
static uint8_t    g_ev_idx;        /* Current event index in g_anim_ev_buf */
static uint8_t    g_hud_mon_turn;  /* 1 while $C108=1 (HUD portrait $92..$95) */
static uint8_t    g_mon_idle_cnt;  /* 30 Hz counter for Call_001_4946 every 16 ticks */
static uint8_t    g_seq_mon_first; /* 1 on first windup tick of a sequential 2nd+ monster */
static uint8_t    g_drop_pending;  /* 1 if kill drop cell awaits next-VBlank flush ($D000) */
static uint8_t    g_drop_r;
static uint8_t    g_drop_c;
static uint8_t    g_drop_fp;
static uint8_t    g_oam_buf_mode;  /* 0=write shadow_OAM directly, 1=write g_oam_next */
static uint8_t    g_settle_flags;  /* Deferred return flags for APHASE_SETTLE_FLUSH */
static uint8_t    g_anim_started;  /* 0 until first anim_tick() anchors g_anim_last_vbl */
static uint8_t    g_anim_last_vbl; /* Atomic 8-bit VBlank clock lock */

/* Convenience aliases into shared WRAM struct (zero code bloat, zero WRAM duplication) */
#define g_pre_active_room g_anim_sh.pre_active_room
#define g_pre_hp          g_anim_sh.pre_hp
#define g_pre_poison      g_anim_sh.pre_poison
#define g_pre_progress    g_anim_sh.pre_progress
#define g_pre_complete    g_anim_sh.pre_complete
#define g_pre_dark_xor    g_anim_sh.pre_dark_xor
#define g_pre_room_tiles  g_anim_sh.pre_room_tiles
#define g_vis_hp          g_anim_sh.vis_hp
#define g_vis_poison      g_anim_sh.vis_poison
#define g_vis_progress    g_anim_sh.vis_progress
#define g_vis_pr          g_anim_sh.vis_pr
#define g_vis_pc          g_anim_sh.vis_pc
#define g_vis_pf          g_anim_sh.vis_pf
#define g_vis_fl_tens     g_anim_sh.vis_fl_tens
#define g_vis_fl_ones     g_anim_sh.vis_fl_ones
#define g_vis_mon_cnt     g_anim_sh.vis_mon_cnt
#define g_vis_mons        g_anim_sh.vis_mons
#define g_pending_death   g_anim_sh.pending_death
#define g_pending_exit    g_anim_sh.pending_exit
#define g_need_redraw     g_anim_sh.need_redraw
#define g_oam_hi_water    g_anim_sh.oam_hi_water

static void set_oam(uint8_t idx, uint8_t y, uint8_t x, uint8_t tile, uint8_t attr) {
    AnimOamEntry *e = (g_oam_buf_mode != 0u)
        ? &g_oam_next[idx]
        : &((AnimOamEntry *)shadow_OAM)[idx];
    e->y    = y;
    e->x    = x;
    e->tile = tile;
    e->attr = attr;
}

static void hide_oam(uint8_t idx) {
    AnimOamEntry *e = (g_oam_buf_mode != 0u)
        ? &g_oam_next[idx]
        : &((AnimOamEntry *)shadow_OAM)[idx];
    e->y = 0u;
    e->x = 0u;
}

static void commit_oam_pipeline(void) {
    memcpy((void *)shadow_OAM, g_oam_next, (uint16_t)g_oam_hi_water << 2);
}

static uint8_t divmod10_u8(uint8_t val, uint8_t *out_ones) {
    uint8_t tens = 0u;
    while (val >= 10u) {
        val = (uint8_t)(val - 10u);
        tens++;
    }
    *out_ones = val;
    return tens;
}

static void read_monster_metasprite_rec(uint8_t anim_idx, uint8_t part_count, uint8_t out_rec[20]) {
    uint16_t rec_addr = gfx_read_bank_u16(ASSET_BANK_2, (uint16_t)(0x5FB2u + ((uint16_t)anim_idx << 1)));
    gfx_read_bank_bytes(ASSET_BANK_2, rec_addr, out_rec, (uint16_t)(part_count * 5u));
}

/* Bank 5 dungeon theme tileset command streams (moved from Bank 0 dungeon_view.c). */
static const uint16_t THEME_CMD_STREAM[4] = {
    0x4000u, /* Theme 0: Monster dungeon */
    0x4006u, /* Theme 1: Gold dungeon */
    0x400Cu, /* Theme 2: Orb dungeon */
    0x4012u  /* Theme 3: Fairy dungeon */
};
static const uint8_t VFX_ITEM_IDS[5]   = { ITEM_FIRE, ITEM_CHANGE, ITEM_KEY, ITEM_FAIGAA, ITEM_ORB };
static const uint16_t VFX_STREAM_AD[5] = { 0x405Eu, 0x4064u, 0x406Au, 0x4070u, 0x4076u };

void anim_load_dungeon_vram_tiles(const GameModel *m) {
    uint8_t quest  = m->quest.quest_type;
    uint8_t theme  = m->dungeon.theme_id & 3u;
    uint8_t avatar = m->profile.avatar & 1u;
    uint16_t hud_rle_addr;
    uint16_t spr_cmd_addr;
    uint16_t cloak_cmd_addr;

    if (quest < QUEST_MONSTER || quest > QUEST_FAIRY) {
        quest = QUEST_MONSTER;
    }

    gfx_execute_command_stream(ASSET_BANK_6, 0x400Bu);
    gfx_execute_command_stream(ASSET_BANK_6, 0x4AB5u);
    gfx_execute_command_stream(ASSET_BANK_5, 0x4018u);
    gfx_execute_command_stream(ASSET_BANK_5, (avatar == 0u) ? 0x4038u : 0x403Eu);

    hud_rle_addr   = gfx_read_bank_u16(ASSET_BANK_5, (uint16_t)(0x4054u + ((uint16_t)quest << 1)));
    spr_cmd_addr   = gfx_read_bank_u16(ASSET_BANK_5, (uint16_t)(0x5CC0u + ((uint16_t)avatar << 1)));
    cloak_cmd_addr = gfx_read_bank_u16(ASSET_BANK_5, (uint16_t)(0x5CC0u + ((uint16_t)(avatar | 2u) << 1)));

    gfx_decompress_rle_banked(ASSET_BANK_5, 0x8800u, hud_rle_addr);
    gfx_execute_command_stream(ASSET_BANK_5, THEME_CMD_STREAM[theme]);
    gfx_execute_command_stream(ASSET_BANK_5, spr_cmd_addr);
    gfx_execute_command_stream(ASSET_BANK_5, cloak_cmd_addr);
}

void anim_load_spell_vfx_tiles(uint8_t item_id) {
    uint8_t i;
    for (i = 0u; i < 5u; i++) {
        if (VFX_ITEM_IDS[i] == item_id) {
            gfx_execute_command_stream(ASSET_BANK_5, VFX_STREAM_AD[i]);
            return;
        }
    }
}

static void hud_two_digits_bg(uint16_t vram_addr, uint8_t val) {
    uint8_t *dst = (uint8_t *)vram_addr;
    uint8_t ones;
    uint8_t tens = divmod10_u8(val, &ones);
    dst[0] = (tens > 0u) ? (uint8_t)(0x9Eu + tens) : 0x00u;
    dst[1] = (uint8_t)(0x9Eu + ones);
}

void anim_draw_dungeon_hud_ex(
    const GameModel *m,
    uint8_t hp_val,
    uint8_t poison_val,
    uint8_t prog_val,
    uint8_t active_item,
    uint8_t buff_id,
    uint8_t buff_turns
) {
    uint8_t face_off = 0u;

    memset((void *)0x9A00u, 0, 64u);
    dv_write_bank2_data_blocks(0x4027u);

    if (buff_id != 0u) {
        gfx_load_item_icon_to_vram(buff_id, 0x8A80u);
    }
    if (active_item != ITEM_NONE) {
        gfx_load_item_icon_to_vram(active_item, 0x8AC0u);
        anim_load_spell_vfx_tiles(active_item);
    }

    hud_two_digits_bg(0x9A02u, hp_val);
    hud_two_digits_bg(0x9A05u, m->stats.max_hp);
    hud_two_digits_bg(0x9A25u, prog_val);
    hud_two_digits_bg(0x9A28u, m->quest.quest_target);

    if (active_item != ITEM_NONE) {
        face_off = 0x1Eu;
    } else if (poison_val > 0u) {
        face_off = 0x08u;
        *(uint8_t *)0x9A2Cu = (uint8_t)(0x9Eu + poison_val);
    }

    {
        uint8_t base = (uint8_t)(0x8Eu + face_off);
        *(uint8_t *)0x9A0Au = base;
        *(uint8_t *)0x9A2Au = (uint8_t)(base + 1u);
        *(uint8_t *)0x9A0Bu = (uint8_t)(base + 2u);
        *(uint8_t *)0x9A2Bu = (uint8_t)(base + 3u);
    }

    if (buff_id != 0u) {
        *(uint8_t *)0x9A0Du = 0xA8u;
        *(uint8_t *)0x9A2Du = 0xA9u;
        *(uint8_t *)0x9A0Eu = 0xAAu;
        *(uint8_t *)0x9A2Eu = 0xABu;
    }
    if (buff_turns > 0u) {
        uint8_t ones;
        uint8_t tens = divmod10_u8(buff_turns, &ones);
        if (tens > 0u) {
            *(uint8_t *)0x9A0Fu = (uint8_t)(0x9Eu + tens);
        }
        *(uint8_t *)0x9A2Fu = (uint8_t)(0x9Eu + ones);
    }
}

/* -------------------------------------------------------------------------
 * Shared 30 Hz BG Tile Animations (moved from Bank 0 dungeon_view.c)
 * ------------------------------------------------------------------------- */

static void tile_anim_write16(uint16_t dst, uint8_t *src) {
    if (g_vbl_tile_defer != 0u) {
        uint8_t i;
        uint8_t queued = 0u;
        disable_interrupts();
        for (i = 0u; i < g_vbl_tile_cnt; i++) {
            if (g_vbl_tile_dst[i] == dst) {
                g_vbl_tile_src[i] = src;
                queued = 1u;
                break;
            }
        }
        if (queued == 0u && g_vbl_tile_cnt < 2u) {
            uint8_t idx = g_vbl_tile_cnt;
            g_vbl_tile_dst[idx] = dst;
            g_vbl_tile_src[idx] = src;
            g_vbl_tile_cnt      = (uint8_t)(idx + 1u);
            queued = 1u;
        }
        enable_interrupts();
        if (queued != 0u) {
            return;
        }
    }
    vmemcpy((uint8_t *)dst, src, 16u);
}

void anim_step_room_tile_anim_once(void) {
    uint8_t t = ++g_tile_anim_c259;

    if ((t & 1u) != 0u) {
        if ((t & 2u) != 0u) {
            uint8_t idx = (uint8_t)(((t >> 2) & 3u) << 4);
            tile_anim_write16(0x95F0u, &g_tile_anim_d800[idx]);
        }
        return;
    }

    switch (g_tile_anim_mode) {
        case 1u: {
            uint8_t off = (uint8_t)(((--g_tile_anim_c25c) & 7u) << 1);
            tile_anim_write16(0x9310u, &g_tile_anim_d700[off]);
            tile_anim_write16(0x9320u, &g_tile_anim_d700[0x20u + off]);
            break;
        }
        case 2u: {
            uint8_t off = (uint8_t)(((--g_tile_anim_c25c) & 7u) << 1);
            tile_anim_write16(0x9290u, &g_tile_anim_d700[off]);
            tile_anim_write16(0x92A0u, &g_tile_anim_d700[0x20u + off]);
            break;
        }
        case 3u: {
            uint8_t s = (uint8_t)((--g_tile_anim_c25c) & 3u);
            if (s == 1u) {
                uint8_t idx = (uint8_t)(((++g_tile_anim_c25d) & 3u) << 4);
                tile_anim_write16(0x93F0u, &g_tile_anim_d700[idx]);
            } else if (s == 0u) {
                uint8_t tmp[16];
                uint8_t k;
                vmemcpy(tmp, (uint8_t *)0x9400u, 16u);
                for (k = 0u; k < 16u; k++) {
                    tmp[k] = (uint8_t)((tmp[k] << 1) | (tmp[k] >> 7));
                }
                vmemcpy((uint8_t *)0x9400u, tmp, 16u);
            }
            break;
        }
        case 4u: {
            uint8_t s = --g_tile_anim_c25c;
            if ((s & 1u) == 0u) {
                uint8_t idx = (uint8_t)(((s >> 1) & 3u) << 4);
                tile_anim_write16(0x93F0u, &g_tile_anim_d700[idx]);
            }
            break;
        }
        case 5u: {
            uint8_t s = ++g_tile_anim_c25c;
            uint8_t idx = (uint8_t)(((s >> 1) & 7u) << 4);
            if ((s & 1u) == 0u) {
                tile_anim_write16(0x9400u, &g_tile_anim_d700[idx]);
            } else {
                tile_anim_write16(0x9410u, &g_tile_anim_d700[0x80u + idx]);
            }
            break;
        }
        case 6u:
        case 7u:
        case 8u:
        case 9u: {
            static const uint8_t PULSE_OFF[8] = {
                0x00u, 0x10u, 0x00u, 0x10u, 0x00u, 0x10u, 0x20u, 0x10u
            };
            static const uint16_t PULSE_DST[4] = {
                0x9480u, 0x9310u, 0x94F0u, 0x9500u
            };
            uint8_t off = PULSE_OFF[((++g_tile_anim_c25c) >> 2) & 7u];
            tile_anim_write16(PULSE_DST[g_tile_anim_mode - 6u], &g_tile_anim_d700[off]);
            break;
        }
        case 10u: {
            uint8_t s = ++g_tile_anim_c25c;
            uint8_t off = ((s & 8u) != 0u) ? 0x10u : 0x00u;
            if ((s & 1u) != 0u) {
                tile_anim_write16(0x9330u, &g_tile_anim_d700[0x20u + off]);
            } else {
                tile_anim_write16(0x9320u, &g_tile_anim_d700[off]);
            }
            break;
        }
        default:
            break;
    }
}

void anim_step_room_tile_animations(void) {
    uint8_t now = VBL_NOW8();
    uint8_t steps = (uint8_t)((uint8_t)(now - g_tile_anim_last_vbl) >> 1);
    if (steps == 0u) {
        return;
    }
    g_tile_anim_last_vbl = (uint8_t)(g_tile_anim_last_vbl + (uint8_t)(steps << 1));
    if (steps > 4u) {
        steps = 4u;
    }
    g_vbl_tile_defer = 1u;
    while (steps--) {
        anim_step_room_tile_anim_once();
    }
    g_vbl_tile_defer = 0u;
}

/* -------------------------------------------------------------------------
 * Shared Dungeon Sprite Renderer (moved from Bank 0 dungeon_view.c)
 * ------------------------------------------------------------------------- */

static uint8_t draw_single_monster_oam(
    const DungeonRoom *rm,
    uint8_t            cid,
    uint8_t            row,
    uint8_t            col,
    uint8_t            anim_idx,
    uint8_t            oam_idx
) {
    uint8_t base_tile  = g_monster_vram_base[cid];
    uint8_t part_count = (uint8_t)(cn_monster_size_tier(cid) >> 1);
    uint8_t rec[20];
    uint8_t p;

    if (part_count == 0u || part_count > 4u || (uint8_t)(oam_idx + (uint8_t)(part_count << 1)) > 40u) {
        return oam_idx;
    }
    read_monster_metasprite_rec(anim_idx, part_count, rec);

    for (p = 0u; p < part_count; p++) {
        uint8_t cr = (uint8_t)(row + rec[p * 5u + 0u]);
        uint8_t cc = (uint8_t)(col + rec[p * 5u + 1u]);
        uint8_t sy = (uint8_t)(cr * 16u + 16u);
        uint8_t sx = (uint8_t)(cc * 16u + 8u);
        bool dark  = (cr < DUNGEON_ROOM_ROWS && cc < DUNGEON_ROOM_COLS &&
                      ((rm->dark_rows[cr] & (uint16_t)(1u << cc)) != 0u));
        uint8_t lt, la, rt, ra;

        if (dark) {
            uint8_t grp = (uint8_t)((anim_idx >> 3) & 3u);
            uint8_t rev = (uint8_t)(part_count - 1u - p);
            const uint8_t *e;
            if (grp == 0u)      e = DARK_EYE_OAM_0[0];
            else if (grp == 1u) e = DARK_EYE_OAM_1[rev & 1u];
            else if (grp == 2u) e = DARK_EYE_OAM_2[rev & 1u];
            else                e = DARK_EYE_OAM_3[rev & 3u];
            lt = e[0]; la = e[1]; rt = e[2]; ra = e[3];
        } else {
            lt = (uint8_t)(base_tile + rec[p * 5u + 2u]);
            rt = (uint8_t)(base_tile + rec[p * 5u + 3u]);
            la = rec[p * 5u + 4u];
            ra = la;
        }
        set_oam(oam_idx++, sy, sx, lt, la);
        set_oam(oam_idx++, sy, (uint8_t)(sx + 8u), rt, ra);
    }
    return oam_idx;
}

void anim_dungeon_update_sprites(const GameModel *m) {
    const DungeonState *d = &m->dungeon;
    uint8_t py = (uint8_t)(d->player_row * 16u + 16u);
    uint8_t px = (uint8_t)(d->player_col * 16u + 8u);
    uint8_t p_tile = (uint8_t)((d->player_facing & 3u) << 2);
    uint8_t fl_tens = (uint8_t)(m->current_floor / 10u);
    uint8_t fl_ones = (uint8_t)(m->current_floor % 10u);
    uint8_t oam_idx = 6u;
    uint8_t i;

    {
        uint8_t now = VBL_NOW8();
        uint8_t dt = (uint8_t)(now - g_sprite_last_vbl);
        g_sprite_last_vbl = now;
        g_dungeon_anim_tick = now;
        if (m->combat.substate == SUBSTATE_EXPLORE) {
            g_monster_anim_tick = (uint8_t)(g_monster_anim_tick + dt);
        }
    }

    if (m->combat.active_buff == BUFF_CLOAK) {
        p_tile = (uint8_t)(p_tile + 0x30u);
    }
    set_oam(0u, py, px, p_tile, 0x00u);
    set_oam(1u, py, (uint8_t)(px + 8u), (uint8_t)(p_tile + 2u), 0x00u);

    if (fl_tens > 0u) {
        set_oam(2u, 0x90u, 0x90u, (uint8_t)(0x10u + (fl_tens << 1)), 0x10u);
    } else {
        move_sprite(2u, 0u, 0u);
    }
    set_oam(3u, 0x90u, 0x98u, (uint8_t)(0x10u + (fl_ones << 1)), 0x10u);

    if (m->combat.substate == SUBSTATE_POPUP && m->combat.popup_kind == POPUP_ORB_SCAN && py >= 16u) {
        uint8_t otile = 0u;
        if (m->combat.last_orb_scan_result == 7u)      otile = 0x70u;
        else if (m->combat.last_orb_scan_result == 8u) otile = 0x74u;
        else if (m->combat.last_orb_scan_result == 9u) otile = 0x78u;
        if (otile != 0u) {
            uint8_t wy = (uint8_t)(py - 16u);
            set_oam(4u, wy, px, otile, 0x10u);
            set_oam(5u, wy, (uint8_t)(px + 8u), (uint8_t)(otile + 2u), 0x10u);
        } else {
            move_sprite(4u, 0u, 0u);
            move_sprite(5u, 0u, 0u);
        }
    } else if (m->combat.substate == SUBSTATE_EXPLORE &&
               (d->warning_flags != WORLD_WARN_NONE) && py >= 16u) {
        uint8_t wy = (uint8_t)(py - 16u);
        uint8_t wtile = 0x42u;
        if (d->warning_flags & WORLD_WARN_CRACK_AHEAD) {
            wtile = 0x5Au;
        } else if (d->warning_flags & WORLD_WARN_TRAP_FLOOR) {
            wtile = 0x56u;
        } else if (d->warning_flags & WORLD_WARN_SECRET_NEAR) {
            wtile = 0x42u;
        }
        set_oam(4u, wy, px, wtile, 0x10u);
        set_oam(5u, wy, (uint8_t)(px + 8u), (uint8_t)(wtile + 2u), 0x10u);
    } else {
        move_sprite(4u, 0u, 0u);
        move_sprite(5u, 0u, 0u);
    }

    if (m->combat.substate == SUBSTATE_TARGET_ADJ ||
        m->combat.substate == SUBSTATE_AIM_CURSOR ||
        m->combat.substate == SUBSTATE_ADJ_ITEM) {
        uint8_t row = m->combat.cursor_row;
        uint8_t col = m->combat.cursor_col;
        uint8_t fp  = 1u;
        uint8_t by, bx, dx_r, dy_b, ctile, cpal;

        if (m->combat.substate == SUBSTATE_TARGET_ADJ &&
            m->combat.target_kind == TARGET_MONSTER &&
            m->combat.target_slot < DUNGEON_MAX_MONSTERS) {
            const MonsterSlot *tms = &m->combat.monsters[m->combat.target_slot];
            if (tms->class_id >= 2u && tms->class_id < 28u) {
                row = tms->row;
                col = tms->col;
                fp  = cn_monster_footprint(tms->class_id);
            }
        } else if (m->combat.substate == SUBSTATE_AIM_CURSOR &&
                   m->combat.pending_item_id == ITEM_FAIGAA) {
            fp = 4u;
        }

        by   = (uint8_t)(row * 16u + 16u);
        bx   = (uint8_t)(col * 16u + 8u);
        dx_r = (fp == 2u || fp == 4u) ? 24u : 8u;
        dy_b = (fp == 3u || fp == 4u) ? 24u : 8u;
        if ((g_dungeon_anim_tick & 0x10u) != 0u) {
            ctile = 0x2Eu;
            cpal  = 0x10u;
        } else {
            ctile = 0x2Cu;
            cpal  = 0x00u;
        }
        set_oam(oam_idx++, (uint8_t)(by - 8u),   bx,                   ctile, (uint8_t)(cpal | 0x00u));
        set_oam(oam_idx++, (uint8_t)(by - 8u),   (uint8_t)(bx + dx_r), ctile, (uint8_t)(cpal | 0x20u));
        set_oam(oam_idx++, (uint8_t)(by + dy_b), bx,                   ctile, (uint8_t)(cpal | 0x40u));
        set_oam(oam_idx++, (uint8_t)(by + dy_b), (uint8_t)(bx + dx_r), ctile, (uint8_t)(cpal | 0x60u));
    }

    if (d->active_room >= 1u && d->active_room <= d->room_count) {
        const DungeonRoom *rm = &d->rooms[d->active_room - 1u];
        for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
            const MonsterSlot *ms = &m->combat.monsters[i];
            uint8_t cid = ms->class_id;
            uint8_t anim_idx;

            if (cid < 2u || cid >= 28u || ms->room_id != d->active_room) {
                continue;
            }
            anim_idx = (uint8_t)(ms->anim_state & 0x7Fu);
            if ((g_monster_anim_tick & 0x20u) != 0u) {
                anim_idx = (uint8_t)(anim_idx ^ ms->anim_mask);
            }
            oam_idx = draw_single_monster_oam(rm, cid, ms->row, ms->col, anim_idx, oam_idx);
        }
    }

    if (oam_idx < 40u) {
        memset((void *)&shadow_OAM[oam_idx], 0, (uint16_t)(40u - oam_idx) << 2);
    }
}

/* -------------------------------------------------------------------------
 * P1 Combat & Pre-Game-Over Animation Helpers (VBlank-safe HUD & OAM)
 * ------------------------------------------------------------------------- */

static void hud_vram_write_two_digits(uint16_t addr, uint8_t val) {
    uint8_t buf[2];
    uint8_t ones;
    uint8_t tens = divmod10_u8(val, &ones);
    buf[0] = (tens > 0u) ? (uint8_t)(0x9Eu + tens) : 0x00u;
    buf[1] = (uint8_t)(0x9Eu + ones);
    vmemcpy((uint8_t *)addr, buf, 2u);
}

/* Exact Call_000_2bc2_DrawStatTiles VBlank HUD face/poison update (LCD stays ON!). */
static void hud_vram_write_face_and_poison(uint8_t mon_turn, uint8_t poison_turns) {
    uint8_t top[2];
    uint8_t bot[3];
    uint8_t base;

    if (mon_turn != 0u) {
        base = 0x92u;
    } else if (poison_turns > 0u) {
        base = 0x96u;
    } else {
        base = 0x8Eu;
    }
    top[0] = base;
    top[1] = (uint8_t)(base + 2u);
    bot[0] = (uint8_t)(base + 1u);
    bot[1] = (uint8_t)(base + 3u);
    bot[2] = (poison_turns > 0u) ? (uint8_t)(0x9Eu + poison_turns) : 0x00u;
    vmemcpy((uint8_t *)0x9A0Au, top, 2u);
    vmemcpy((uint8_t *)0x9A2Au, bot, 3u);
}

static uint8_t find_vis_monster(uint8_t slot) {
    uint8_t i;
    for (i = 0u; i < g_vis_mon_cnt; i++) {
        if (g_vis_mons[i].slot == slot && g_vis_mons[i].class_id != 0u) {
            return i;
        }
    }
    return 0xFFu;
}

static void snapshot_vis_monsters(const GameModel *m, uint8_t room_id) {
    uint8_t i;
    g_vis_mon_cnt = 0u;
    for (i = 0u; i < DUNGEON_MAX_MONSTERS && g_vis_mon_cnt < ANIM_MAX_VIS_MONSTERS; i++) {
        const MonsterSlot *ms = &m->combat.monsters[i];
        if (ms->class_id >= 2u && ms->class_id < 28u && ms->room_id == room_id) {
            VisMonster *vm = &g_vis_mons[g_vis_mon_cnt++];
            vm->slot       = i;
            vm->class_id   = ms->class_id;
            vm->row        = ms->row;
            vm->col        = ms->col;
            vm->anim_state = ms->anim_state;
            vm->anim_mask  = ms->anim_mask;
        }
    }
}

/* Update non-attacking monsters in slots < up_to_slot to their post-turn coords/wake state. */
static void sync_vis_monsters_before_slot(const GameModel *m, uint8_t up_to_slot) {
    uint8_t i;
    for (i = 0u; i < g_vis_mon_cnt; i++) {
        VisMonster *vm = &g_vis_mons[i];
        if (vm->class_id == 0u || vm->slot >= up_to_slot) {
            continue;
        }
        {
            const MonsterSlot *ms = &m->combat.monsters[vm->slot];
            if (ms->class_id == 0u || ms->room_id != m->dungeon.active_room) {
                vm->class_id = 0u;
            } else {
                vm->row        = ms->row;
                vm->col        = ms->col;
                vm->anim_state = ms->anim_state;
                vm->anim_mask  = ms->anim_mask;
            }
        }
    }
}

/* Draw floor digits into OAM slots 2..3 (matching Call_000_2c52). */
static void anim_draw_floor_digits(void) {
    if (g_vis_fl_tens > 0u) {
        set_oam(2u, 0x90u, 0x90u, (uint8_t)(0x10u + (g_vis_fl_tens << 1)), 0x10u);
    } else {
        hide_oam(2u);
    }
    set_oam(3u, 0x90u, 0x98u, (uint8_t)(0x10u + (g_vis_fl_ones << 1)), 0x10u);
}

/* Draw 1-digit (centered x+4) or 2-digit damage number (or poison $96/$98) at (y, x). */
static uint8_t draw_damage_oam(uint8_t oam_idx, uint8_t y, uint8_t x, uint8_t dmg) {
    if (dmg == COMBAT_DAMAGE_POISON) {
        set_oam(oam_idx++, y, x, 0x96u, 0x10u);
        set_oam(oam_idx++, y, (uint8_t)(x + 8u), 0x98u, 0x10u);
        return oam_idx;
    }
    if (dmg >= 10u) {
        uint8_t ones;
        uint8_t tens = divmod10_u8(dmg, &ones);
        set_oam(oam_idx++, y, x, (uint8_t)(0x10u + (tens << 1)), 0x10u);
        set_oam(oam_idx++, y, (uint8_t)(x + 8u), (uint8_t)(0x10u + (ones << 1)), 0x10u);
        return oam_idx;
    }
    /* Single digit 0..9: left slot hidden, right slot centered at x + 4 (ASM $3997: x1 - 4). */
    hide_oam(oam_idx++);
    set_oam(oam_idx++, y, (uint8_t)(x + 4u), (uint8_t)(0x10u + (dmg << 1)), 0x10u);
    return oam_idx;
}

/* Render full animated combat frame:
 *   p_mode: 0=normal, 1=shake(dx), 2=damage/poison digits, 3=death collapse ($64/$66)
 *   show_reticule: 1 to draw 4-corner reticule around player (ret_alt: 0=$2C/OBP0, 1=$2E/OBP1)
 *   slash_mode: 0=none, 1=normal($28/$2A, 0x10), 2=crit mirror($2A/$28, 0x30) at (slash_y, slash_x)
 *   replace_mon_idx: vis_mons index replaced by damage digits (0xFF = none)
 */
static void render_anim_frame(
    const GameModel *m,
    uint8_t          p_mode,
    int8_t           p_dx,
    uint8_t          p_dmg,
    uint8_t          show_reticule,
    uint8_t          ret_alt,
    uint8_t          slash_mode,
    uint8_t          slash_y,
    uint8_t          slash_x,
    uint8_t          replace_mon_idx,
    uint8_t          mon_dmg
) {
    uint8_t py = (uint8_t)(g_vis_pr * 16u + 16u);
    uint8_t px = (uint8_t)(g_vis_pc * 16u + 8u);
    uint8_t oam_idx = 4u;
    uint8_t i;

    g_oam_buf_mode = 1u;

    /* Slots 0..1: Player sprite (or player damage digits / death collapse / hidden) */
    if (p_mode == 4u) {
        hide_oam(0u);
        hide_oam(1u);
    } else if (p_mode == 2u) {
        (void)draw_damage_oam(0u, py, px, p_dmg);
    } else if (p_mode == 3u) {
        set_oam(0u, py, px, 0x64u, 0x00u);
        set_oam(1u, py, (uint8_t)(px + 8u), 0x66u, 0x00u);
    } else {
        uint8_t p_tile = (uint8_t)((g_vis_pf & 3u) << 2);
        uint8_t sx = (p_mode == 1u) ? (uint8_t)((int16_t)px + (int16_t)p_dx) : px;
        if (m->combat.active_buff == BUFF_CLOAK) {
            p_tile = (uint8_t)(p_tile + 0x30u);
        }
        set_oam(0u, py, sx, p_tile, 0x00u);
        set_oam(1u, py, (uint8_t)(sx + 8u), (uint8_t)(p_tile + 2u), 0x00u);
    }

    /* Slots 2..3: Floor digits */
    anim_draw_floor_digits();

    /* Slots 4..5: Melee slash overlay (higher OAM priority than monsters!) */
    if (slash_mode == 2u) {
        set_oam(oam_idx++, slash_y, slash_x, 0x2Au, 0x30u);
        set_oam(oam_idx++, slash_y, (uint8_t)(slash_x + 8u), 0x28u, 0x30u);
    } else if (slash_mode == 1u) {
        set_oam(oam_idx++, slash_y, slash_x, 0x28u, 0x10u);
        set_oam(oam_idx++, slash_y, (uint8_t)(slash_x + 8u), 0x2Au, 0x10u);
    }

    /* 4-corner player reticule during monster windup (Bank 1 $581D) */
    if (show_reticule != 0u) {
        uint8_t ctile = (ret_alt != 0u) ? 0x2Eu : 0x2Cu;
        uint8_t cpal  = (ret_alt != 0u) ? 0x10u : 0x00u;
        set_oam(oam_idx++, (uint8_t)(py - 8u), px,                  ctile, (uint8_t)(cpal | 0x00u));
        set_oam(oam_idx++, (uint8_t)(py - 8u), (uint8_t)(px + 8u),  ctile, (uint8_t)(cpal | 0x20u));
        set_oam(oam_idx++, (uint8_t)(py + 8u), px,                  ctile, (uint8_t)(cpal | 0x40u));
        set_oam(oam_idx++, (uint8_t)(py + 8u), (uint8_t)(px + 8u),  ctile, (uint8_t)(cpal | 0x60u));
    }

    /* Active-room monsters (with optional in-place damage digit replacement) */
    if (m->dungeon.active_room >= 1u && m->dungeon.active_room <= m->dungeon.room_count) {
        const DungeonRoom *rm = &m->dungeon.rooms[m->dungeon.active_room - 1u];
        for (i = 0u; i < g_vis_mon_cnt; i++) {
            const VisMonster *vm = &g_vis_mons[i];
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
                oam_idx = draw_damage_oam(oam_idx, my, mx, mon_dmg);
            } else {
                uint8_t anim_idx = (uint8_t)(vm->anim_state & 0x7Fu);
                if ((g_monster_anim_tick & 0x20u) != 0u) {
                    anim_idx = (uint8_t)(anim_idx ^ vm->anim_mask);
                }
                oam_idx = draw_single_monster_oam(rm, cid, vm->row, vm->col, anim_idx, oam_idx);
            }
        }
    }

    if (oam_idx > g_oam_hi_water) {
        g_oam_hi_water = oam_idx;
    }
    if (oam_idx < g_oam_hi_water) {
        memset(&g_oam_next[oam_idx], 0, (uint16_t)(g_oam_hi_water - oam_idx) << 2);
    }
    g_oam_buf_mode = 0u;
}

/* Advance to the next queued combat event, or death sequence, or finish. */
static uint8_t advance_next_event(const GameModel *m) {
    while (g_ev_idx < g_anim_ev_cnt) {
        const CombatAnimEvent *ev = &g_anim_ev_buf[g_ev_idx];
        if (ev->actor_kind == COMBAT_ANIM_ACTOR_PLAYER) {
            uint8_t is_crit = (uint8_t)(ev->flags & COMBAT_ANIM_FLAG_CRIT);
            g_phase = APHASE_PLAYER_MELEE;
            g_timer = is_crit ? 0x38u : 0x28u;
            gb_sound_play_player_hit(ev->damage);
            return ANIM_TICK_RUNNING;
        }
        if (ev->actor_kind == COMBAT_ANIM_ACTOR_MONSTER) {
            /* Update any earlier non-attacking monsters and wake sleeping Mimics.
             * When transitioning from a preceding player melee event (g_ev_idx > 0),
             * switch HUD center portrait ($C108=1, $92..$95) immediately (matching
             * ASM $0BBF-$0BD3 / $0BCB). For direct monster turns (g_ev_idx == 0),
             * APHASE_MON_SWING_INIT switches it on frame 0 alongside 0x3B.
             */
            sync_vis_monsters_before_slot(m, (uint8_t)(ev->monster_slot + 1u));
            if (g_ev_idx > 0u && g_hud_mon_turn == 0u) {
                g_hud_mon_turn = 1u;
                hud_vram_write_face_and_poison(1u, g_vis_poison);
            }
            g_phase = APHASE_MON_SWING_INIT;
            g_timer = 0u;
            return ANIM_TICK_RUNNING;
        }
        g_ev_idx++;
    }

    /* All combat events finished: sync remaining moved monsters */
    sync_vis_monsters_before_slot(m, DUNGEON_MAX_MONSTERS);

    /* If player died this turn, enter 1-tick $0B33 pre-trigger (or direct $0C13 if
     * no combat events preceded death, e.g. poison/lava).
     */
    if (g_pending_death != 0u) {
        if (g_hud_mon_turn != 0u) {
            g_hud_mon_turn = 0u;
            hud_vram_write_face_and_poison(0u, g_vis_poison);
        }
        g_pending_death = 0u;
        if (g_anim_ev_cnt > 0u) {
            g_phase = APHASE_DEATH_PRE;
            return ANIM_TICK_RUNNING;
        }
        g_vis_hp = 0u;
        g_phase = APHASE_DEATH_HOLD;
        /* Exact ASM $0C2A: $40 for normal/poison/hole/R2R death; $41 for Lava (already hidden, no APHASE_DEATH_PRE) */
        g_timer = (g_anim_sh.hide_player_on_death == 1u) ? 0x41u : 0x40u;
        gb_sound_play(SND_STOP_ALL);
        gb_sound_play(SND_SFX_DEFEAT);
        render_anim_frame(
            m,
            (g_anim_sh.hide_player_on_death != 0u) ? 4u : 3u,
            0, 0u, 0u, 0u, 0u, 0u, 0u, 0xFFu, 0u
        );
        return ANIM_TICK_RUNNING;
    }

    /* Animation sequence completely finished! Sync buff HUD tiles (and any
     * non-combat HUD deltas like pre-combat poison re-poisoning or Fairy Rescue)
     * in VBlank so settled HUD is always 100% exact without an LCD-off flash.
     * Exact Bank 0 $0B46 -> $3734 -> Bank 1 $5BC5: if poison dropped HP into 1..3
     * and no monster hit dealt damage (which already fired low-HP in APHASE_MON_COMMIT),
     * play 0x57/0x6E/0x6F now (matching ASM Melee Kill 0x38 + 0x6F on same tick).
     */
    if (g_pre_poison > 0u && m->stats.hp < g_pre_hp &&
        m->stats.hp >= 1u && m->stats.hp <= 3u) {
        uint8_t k, mon_dealt_dmg = 0u;
        for (k = 0u; k < g_anim_ev_cnt; k++) {
            if (g_anim_ev_buf[k].actor_kind == COMBAT_ANIM_ACTOR_MONSTER &&
                g_anim_ev_buf[k].damage > 0u &&
                g_anim_ev_buf[k].damage != COMBAT_DAMAGE_POISON) {
                mon_dealt_dmg = 1u;
                break;
            }
        }
        if (mon_dealt_dmg == 0u) {
            gb_sound_play_low_hp(m->stats.hp);
        }
    }
    if (g_vis_hp != m->stats.hp) {
        g_vis_hp = m->stats.hp;
        hud_vram_write_two_digits(0x9A02u, g_vis_hp);
    }
    if (g_vis_progress != m->dungeon.quest_progress) {
        g_vis_progress = m->dungeon.quest_progress;
        hud_vram_write_two_digits(0x9A25u, g_vis_progress);
    }
    if (g_vis_poison != m->combat.poison_turns) {
        g_vis_poison = m->combat.poison_turns;
    }
    {
        uint8_t top[3];
        uint8_t bot[3];
        if (m->combat.active_buff != 0u) {
            top[0] = 0xA8u; top[1] = 0xAAu;
            bot[0] = 0xA9u; bot[1] = 0xABu;
        } else {
            top[0] = 0x00u; top[1] = 0x00u;
            bot[0] = 0x00u; bot[1] = 0x00u;
        }
        if (m->combat.buff_turns > 0u) {
            uint8_t ones;
            uint8_t tens = divmod10_u8(m->combat.buff_turns, &ones);
            top[2] = (tens > 0u) ? (uint8_t)(0x9Eu + tens) : 0x00u;
            bot[2] = (uint8_t)(0x9Eu + ones);
        } else {
            top[2] = 0x00u;
            bot[2] = 0x00u;
        }
        vmemcpy((uint8_t *)0x9A0Du, top, 3u);
        vmemcpy((uint8_t *)0x9A2Du, bot, 3u);
    }
    g_phase              = APHASE_IDLE;
    g_sprite_last_vbl    = VBL_NOW8();
    g_tile_anim_last_vbl = g_sprite_last_vbl;
    {
        uint8_t ret = ANIM_TICK_DONE;
        if (g_pending_exit != 0u) {
            ret |= ANIM_TICK_PLAY_EXIT_DOOR;
            g_pending_exit = 0u;
        }
        if (g_need_redraw != 0u) {
            ret |= ANIM_TICK_NEED_ROOM_REDRAW;
            g_need_redraw = 0u;
        }
        return ret;
    }
}

static uint16_t compute_dark_xor(const GameModel *m) {
    uint16_t x = 0u;
    uint8_t r;
    if (m->dungeon.active_room >= 1u && m->dungeon.active_room <= m->dungeon.room_count) {
        const DungeonRoom *rm = &m->dungeon.rooms[m->dungeon.active_room - 1u];
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            x ^= (uint16_t)(rm->dark_rows[r] + (uint16_t)r);
        }
    }
    return x;
}

void anim_begin_step(const GameModel *m, uint8_t input) {
    g_anim_ev_cnt              = 0u;
    g_item_anim.used_menu_item = ITEM_NONE;
    g_item_anim.spell_ev_cnt   = 0u;
    g_item_anim.post_change_cnt = 0u;
    g_item_anim.in_step        = 1u;
    g_anim_sh.pre_vbl          = VBL_NOW8();
    if (m->scene != SCENE_DUNGEON || m->dungeon.run_outcome != RUN_ACTIVE) {
        g_pre_active_room = 0u;
        return;
    }
    g_pre_active_room          = m->dungeon.active_room;
    g_anim_sh.pre_floor        = m->current_floor;
    g_pre_hp                   = m->stats.hp;
    if (m->combat.substate != SUBSTATE_EXPLORE ||
        (input & (INPUT_RIGHT | INPUT_LEFT | INPUT_UP | INPUT_DOWN)) != 0u) {
        uint8_t a = (uint8_t)(m->stats.attack + m->combat.sword_bonus + m->combat.temp_atk_bonus);
        uint8_t d = (uint8_t)(m->stats.defense + m->combat.shield_bonus + m->combat.temp_def_bonus);
        g_anim_sh.pre_max_hp  = m->stats.max_hp;
        g_anim_sh.pre_eff_atk = (a > 99u) ? 99u : a;
        g_anim_sh.pre_eff_def = (d > 99u) ? 99u : d;
        g_anim_sh.pre_lucky   = m->stats.lucky;
    }
    g_pre_poison               = m->combat.poison_turns;
    g_pre_progress             = m->dungeon.quest_progress;
    g_pre_complete             = m->dungeon.quest_complete;
    g_anim_sh.pre_is_dark      = m->dungeon.is_dark_floor;
    g_anim_sh.hide_player_on_death = 0u;
    g_anim_sh.step_crumble_fx  = 0u;
    g_anim_sh.pre_substate     = m->combat.substate;
    g_anim_sh.pre_popup_kind   = m->combat.popup_kind;
    g_anim_sh.pre_pending_item = m->combat.pending_item_id;
    g_anim_sh.pre_cursor_r     = m->combat.cursor_row;
    g_anim_sh.pre_cursor_c     = m->combat.cursor_col;
    g_anim_sh.pre_pr           = m->dungeon.player_row;
    g_anim_sh.pre_pc           = m->dungeon.player_col;
    g_anim_sh.pre_pf           = m->dungeon.player_facing;
    g_anim_sh.pre_buff         = m->combat.active_buff;
    g_anim_sh.pre_buff_turns   = m->combat.buff_turns;
    g_pre_dark_xor             = compute_dark_xor(m);
    if (g_pre_active_room >= 1u && g_pre_active_room <= m->dungeon.room_count) {
        const DungeonRoom *rm = &m->dungeon.rooms[g_pre_active_room - 1u];
        memcpy(g_pre_room_tiles, rm->tiles, sizeof(g_pre_room_tiles));
        memcpy(g_anim_sh.pre_dark_rows, rm->dark_rows, sizeof(g_anim_sh.pre_dark_rows));
        /* Pre-step Hole OAM move BEFORE cn_step() spends ~12f generating floor N+1
         * so player visually steps onto the hole at f=4 matching ASM!
         */
        if (m->combat.substate == SUBSTATE_EXPLORE &&
            (input & (INPUT_RIGHT | INPUT_LEFT | INPUT_UP | INPUT_DOWN)) != 0u) {
            uint8_t hr = g_anim_sh.pre_pr;
            uint8_t hc = g_anim_sh.pre_pc;
            uint8_t hf = g_anim_sh.pre_pf;
            uint8_t inb = 1u;
            if ((input & INPUT_RIGHT) != 0u) { hf = FACING_RIGHT; if (hc + 1u < DUNGEON_ROOM_COLS) hc++; else inb = 0u; }
            else if ((input & INPUT_LEFT) != 0u) { hf = FACING_LEFT; if (hc > 0u) hc--; else inb = 0u; }
            else if ((input & INPUT_UP) != 0u) { hf = FACING_UP; if (hr > 0u) hr--; else inb = 0u; }
            else if ((input & INPUT_DOWN) != 0u) { hf = FACING_DOWN; if (hr + 1u < DUNGEON_ROOM_ROWS) hr++; else inb = 0u; }
            if (inb != 0u) {
                uint8_t t = rm->tiles[hr][hc];
                if (t == TILE_HOLE || t == TILE_PILLAR_BODY) {
                    uint8_t py = (uint8_t)(hr * 16u + 16u);
                    uint8_t px = (uint8_t)(hc * 16u + 8u);
                    uint8_t pt = (uint8_t)((hf & 3u) << 2);
                    if (g_anim_sh.pre_buff == BUFF_CLOAK) pt = (uint8_t)(pt + 0x30u);
                    /* Pre-step Hole OAM move (DMA applies at next VBlank f=1 so f=0 stays
                     * at pre-step pose and floor-gen finishes by f=19 <= ASM f=16+4).
                     */
                    move_sprite(0u, px, py);
                    set_sprite_tile(0u, pt);
                    set_sprite_prop(0u, 0x00u);
                    move_sprite(1u, (uint8_t)(px + 8u), py);
                    set_sprite_tile(1u, (uint8_t)(pt + 2u));
                    set_sprite_prop(1u, 0x00u);
                }
            }
        }
    }
    snapshot_vis_monsters(m, g_pre_active_room);
}

static uint8_t is_deferred_kill_drop_cell(uint8_t r, uint8_t c) {
    uint8_t i;
    for (i = 0u; i < g_anim_ev_cnt; i++) {
        const CombatAnimEvent *ev = &g_anim_ev_buf[i];
        if (ev->actor_kind == COMBAT_ANIM_ACTOR_PLAYER &&
            (ev->flags & COMBAT_ANIM_FLAG_KILLED) != 0u) {
            uint8_t vidx = find_vis_monster(ev->monster_slot);
            if (vidx != 0xFFu) {
                uint8_t vr = g_vis_mons[vidx].row;
                uint8_t vc = g_vis_mons[vidx].col;
                uint8_t fp = cn_monster_footprint(g_vis_mons[vidx].class_id);
                uint8_t h  = (fp == 3u || fp == 4u) ? 2u : 1u;
                uint8_t w  = (fp == 2u || fp == 4u) ? 2u : 1u;
                if (r >= vr && r < (uint8_t)(vr + h) &&
                    c >= vc && c < (uint8_t)(vc + w)) {
                    return 1u;
                }
            }
        }
    }
    return 0u;
}

uint8_t anim_try_start(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              prev_run_outcome
) {
    uint8_t died_now = (uint8_t)(prev_run_outcome == RUN_ACTIVE && m->dungeon.run_outcome == RUN_GAME_OVER);
    uint8_t i;

    if (res->prev_scene != SCENE_DUNGEON || res->scene != SCENE_DUNGEON) {
        g_anim_ev_cnt = 0u;
        return 0u;
    }
    if (g_anim_ev_cnt == 0u && died_now == 0u) {
        return 0u;
    }

    /* If overlay was open (e.g. Item Menu / Stat Popup) or player entered a new room /
     * floor and got ambushed, restore dungeon tileset, room BG & pre-hit HUD first!
     */
    dv_prepare_dungeon_for_anim(m, ITEM_NONE);
    if (m->dungeon.active_room != g_pre_active_room) {
        snapshot_vis_monsters(m, m->dungeon.active_room);
    }

    g_vis_pr        = m->dungeon.player_row;
    g_vis_pc        = m->dungeon.player_col;
    g_vis_pf        = m->dungeon.player_facing;
    g_vis_hp        = g_pre_hp;
    g_vis_poison    = g_pre_poison;
    g_vis_progress  = g_pre_progress;
    g_pending_death = died_now;
    g_pending_exit  = (uint8_t)(g_pre_complete == 0u && m->dungeon.quest_complete != 0u);
    g_need_redraw   = 0u;
    g_hud_mon_turn  = 0u;
    g_mon_idle_cnt  = 0u;
    g_seq_mon_first = 0u;
    g_drop_pending  = 0u;
    g_ev_idx        = 0u;
    /* Start at vbl_sub=1 for player melee (hit SFX already fired in anim_try_start,
     * so tick 0 occupies a full 2 VBlanks before tick 1), or vbl_sub=0 for direct
     * monster-turn start so 0x3B fires on the very next VBlank without an extra
     * pre-onset tile-anim step (matching ASM a_on=2 and keeping $C259 locked!).
     */
    g_vbl_sub       = (g_anim_ev_cnt > 0u &&
                       g_anim_ev_buf[0].actor_kind == COMBAT_ANIM_ACTOR_MONSTER) ? 0u : 1u;

    /* If poison ticked down BEFORE monster turn (status_tick_turn), reflect pre-monster
     * poison HP loss right away (including the case where a monster re-poisons back to 5
     * on the same turn!).
     */
    if (g_anim_ev_cnt == 0u && died_now != 0u) {
        g_vis_hp     = 0u;
        g_vis_poison = m->combat.poison_turns;
    } else if (g_pre_poison > 0u) {
        uint8_t pre_p_after = (uint8_t)(g_pre_poison - 1u);
        if (m->combat.poison_turns < g_pre_poison ||
            (g_pre_poison > 1u && m->combat.poison_turns == COMBAT_POISON_DURATION)) {
            g_vis_poison = pre_p_after;
            if (g_vis_poison > 0u && g_vis_hp > 0u) {
                g_vis_hp--;
                hud_vram_write_two_digits(0x9A02u, g_vis_hp);
            }
            hud_vram_write_face_and_poison(0u, g_vis_poison);
        }
    }

    /* Sync any non-drop terrain mutations (chest opened, crumble floor 0x1F->0x0F,
     * secret wall, item drop/use) immediately in VBlank without LCD-off flash.
     * Killed-monster drop cells stay deferred until the exact 0x38 kill boundary.
     * Note: opening a chest mutates overlay_item[slot] while keeping tiles[r][c]==0x80|slot.
     */
    {
        uint8_t has_chest_open = 0u;
        for (i = 0u; i < ebuf->count; i++) {
            uint8_t t = ebuf->items[i].type;
            if (t == CN_EV_ITEM_USED || t == CN_EV_SECRET_OPENED) {
                g_need_redraw = 1u;
            } else if (t == CN_EV_CHEST_OPENED) {
                has_chest_open = 1u;
            }
        }
        if (m->dungeon.active_room == g_pre_active_room &&
            g_pre_active_room >= 1u && g_pre_active_room <= m->dungeon.room_count) {
            const DungeonRoom *rm = &m->dungeon.rooms[g_pre_active_room - 1u];
            uint8_t r, c;
            for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
                for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                    uint8_t nt = rm->tiles[r][c];
                    uint8_t ov_dirty = (uint8_t)(has_chest_open != 0u && (nt & DUNGEON_OVERLAY_FLAG) != 0u);
                    if ((nt != g_pre_room_tiles[r][c] || ov_dirty != 0u) &&
                        !is_deferred_kill_drop_cell(r, c)) {
                        if (g_pre_room_tiles[r][c] == TILE_CRUMBLED &&
                            (nt == TILE_HOLE || nt == TILE_PILLAR_BODY)) {
                            g_anim_sh.step_crumble_fx |= 0x01u;
                        } else if (g_pre_room_tiles[r][c] == TILE_CRUMBLE &&
                                   nt == TILE_CRUMBLED) {
                            g_anim_sh.step_crumble_fx |= 0x02u;
                        }
                        dv_vram_draw_cell(m, r, c);
                        g_pre_room_tiles[r][c] = nt;
                    }
                }
            }
            if (compute_dark_xor(m) != g_pre_dark_xor) {
                g_need_redraw = 1u;
            }
        }
    }

    g_anim_active   = 1u;
    g_anim_started  = 0u;
    g_anim_last_vbl = VBL_NOW8();
    /* Exact ASM Bank 0 $34C5 Call_000_32a3 -> $0B46 -> $0C13: when walking out a
     * room-exit border cell dies to lethal poison before room fade, player OAM
     * slots 0..1 were already hidden by $32A3!
     */
    if (g_pending_death != 0u && g_anim_ev_cnt == 0u &&
        m->dungeon.last_world_event == WORLD_EVENT_PLAYER_DIED &&
        ((g_anim_sh.pre_pr == 0u && m->dungeon.player_facing == FACING_UP) ||
         (g_anim_sh.pre_pr == (DUNGEON_ROOM_ROWS - 1u) && m->dungeon.player_facing == FACING_DOWN) ||
         (g_anim_sh.pre_pc == 0u && m->dungeon.player_facing == FACING_LEFT) ||
         (g_anim_sh.pre_pc == (DUNGEON_ROOM_COLS - 1u) && m->dungeon.player_facing == FACING_RIGHT))) {
        g_anim_sh.hide_player_on_death = 2u;
    }
    g_vis_fl_tens   = divmod10_u8(m->current_floor, &g_vis_fl_ones);
    g_oam_hi_water = 40u;
    memcpy(g_oam_next, (const void *)shadow_OAM, sizeof(g_oam_next));
    /* Shrink high-water mark to actual visible sprite slots + margin for fast DMA copy */
    {
        uint8_t hi = 12u;
        for (i = 12u; i < 40u; i++) {
            if (g_oam_next[i].y != 0u) {
                hi = (uint8_t)(i + 1u);
            }
        }
        g_oam_hi_water = hi;
    }
    (void)advance_next_event(m);
    if (g_vbl_sub == 1u || (uint8_t)(VBL_NOW8() - g_anim_sh.pre_vbl) >= 3u) {
        g_vbl_tile_defer = 1u;
        anim_step_room_tile_anim_once();
        g_vbl_tile_defer = 0u;
    }
    g_anim_last_vbl = VBL_NOW8();
    return 1u;
}

/* Seamless handoff from Bank 17 P2 spell/item animation into Bank 16 P1 combat
 * counterattacks or pre-Game-Over collapse (exact ASM $348C -> $0B98 -> $0BBF).
 */
uint8_t anim_handoff_from_item(const GameModel *m) {
    g_vis_pr        = m->dungeon.player_row;
    g_vis_pc        = m->dungeon.player_col;
    g_vis_pf        = m->dungeon.player_facing;
    g_hud_mon_turn  = 0u;
    g_mon_idle_cnt  = 0u;
    g_seq_mon_first = 0u;
    g_drop_pending  = 0u;
    g_ev_idx        = 0u;
    g_vbl_sub       = 0u;
    g_anim_started  = 0u;
    g_anim_last_vbl = VBL_NOW8();

    /* Reflect pre-monster poison tick (status_tick_turn) before counterattacks */
    if (g_anim_ev_cnt == 0u && g_pending_death != 0u) {
        g_vis_hp     = 0u;
        g_vis_poison = m->combat.poison_turns;
    } else if (g_vis_poison > 0u) {
        uint8_t pre_p_after = (uint8_t)(g_vis_poison - 1u);
        if (m->combat.poison_turns < g_vis_poison ||
            (g_vis_poison > 1u && m->combat.poison_turns == COMBAT_POISON_DURATION)) {
            g_vis_poison = pre_p_after;
            if (g_vis_poison > 0u && g_vis_hp > 0u) {
                g_vis_hp--;
                hud_vram_write_two_digits(0x9A02u, g_vis_hp);
            }
            hud_vram_write_face_and_poison(0u, g_vis_poison);
        }
    }

    /* Update buff turns on HUD (post-status_tick_turn) before monster turn */
    {
        uint8_t top[3];
        uint8_t bot[3];
        if (m->combat.active_buff != 0u) {
            top[0] = 0xA8u; top[1] = 0xAAu;
            bot[0] = 0xA9u; bot[1] = 0xABu;
        } else {
            top[0] = 0x00u; top[1] = 0x00u;
            bot[0] = 0x00u; bot[1] = 0x00u;
        }
        if (m->combat.buff_turns > 0u) {
            uint8_t ones;
            uint8_t tens = divmod10_u8(m->combat.buff_turns, &ones);
            top[2] = (tens > 0u) ? (uint8_t)(0x9Eu + tens) : 0x00u;
            bot[2] = (uint8_t)(0x9Eu + ones);
        } else {
            top[2] = 0x00u;
            bot[2] = 0x00u;
        }
        vmemcpy((uint8_t *)0x9A0Du, top, 3u);
        vmemcpy((uint8_t *)0x9A2Du, bot, 3u);
    }

    (void)advance_next_event(m);
    if (g_phase == APHASE_DEATH_HOLD) {
        /* Match anim_try_start direct-death timing: hold standing player pose for
         * 1 tick while vbl_sub==1 updates HUD HP=" 0" + poison, then commit $64/$66
         * collapse on the next vbl_sub==0 for exact 64-tick hold + 24f white fade.
         */
        g_vbl_sub = 1u;
        g_vbl_tile_defer = 1u;
        anim_step_room_tile_anim_once();
        g_vbl_tile_defer = 0u;
    }
    g_anim_last_vbl = VBL_NOW8();
    return ANIM_TICK_RUNNING;
}

/* Execute one 30 Hz ASM animation tick (called every 2 VBlanks for combat/death hold). */
static uint8_t step_anim_30hz(const GameModel *m) {
    if (g_phase == APHASE_PLAYER_MELEE) {
        const CombatAnimEvent *ev = &g_anim_ev_buf[g_ev_idx];
        uint8_t vidx = find_vis_monster(ev->monster_slot);
        uint8_t is_crit = (uint8_t)(ev->flags & COMBAT_ANIM_FLAG_CRIT);
        uint8_t my = 64u, mx = 72u;

        if (vidx != 0xFFu) {
            uint8_t fp = cn_monster_footprint(g_vis_mons[vidx].class_id);
            uint8_t dy = (fp == 3u || fp == 4u) ? 8u : 0u;
            uint8_t dx = (fp == 2u || fp == 4u) ? 8u : 0u;
            my = (uint8_t)(g_vis_mons[vidx].row * 16u + 16u + dy);
            mx = (uint8_t)(g_vis_mons[vidx].col * 16u + 8u + dx);
        }

        g_timer--;
        if (g_timer >= 0x18u) {
            /* Slash phase (16 ticks normal, 32 ticks crit) */
            uint8_t smode = 1u;
            if (is_crit != 0u) {
                if (g_timer == 0x28u) {
                    /* Exact Bank 1 $5979: crit double-slash plays hit SFX a 2nd time! */
                    gb_sound_play_player_hit(ev->damage);
                }
                if (g_timer >= 0x28u) {
                    smode = 2u; /* Mirrored X-flip slash $2A/$28 attr 0x30 */
                }
            }
            render_anim_frame(m, 0u, 0, 0u, 0u, 0u, smode, my, mx, 0xFFu, 0u);
        } else {
            /* Damage number phase (24 ticks: monster OAM replaced by damage digits) */
            render_anim_frame(m, 0u, 0, 0u, 0u, 0u, 0u, 0u, 0u, vidx, ev->damage);
        }

        if (g_timer == 0u) {
            /* Commit kill effects at exact ASM $5AA2-$5B8F boundary */
            if ((ev->flags & COMBAT_ANIM_FLAG_KILLED) != 0u) {
                gb_sound_play(SND_SFX_MONSTER_KILL);
                if (vidx != 0xFFu) {
                    g_drop_r       = g_vis_mons[vidx].row;
                    g_drop_c       = g_vis_mons[vidx].col;
                    g_drop_fp      = cn_monster_footprint(g_vis_mons[vidx].class_id);
                    g_drop_pending = 1u;
                    g_vis_mons[vidx].class_id = 0u;
                    /* Light/dark death effects ($5F96 / Bank 1 $5AD3/$5ADE) modify dark_rows */
                    if (compute_dark_xor(m) != g_pre_dark_xor) {
                        uint16_t dark_or = 0u;
                        uint8_t dr;
                        if (m->dungeon.active_room >= 1u && m->dungeon.active_room <= m->dungeon.room_count) {
                            const DungeonRoom *drm = &m->dungeon.rooms[m->dungeon.active_room - 1u];
                            for (dr = 0u; dr < DUNGEON_ROOM_ROWS; dr++) {
                                dark_or |= drm->dark_rows[dr];
                            }
                        }
                        g_need_redraw = 1u;
                        gb_sound_play((dark_or == 0u) ? SND_SFX_LAMPLIT : SND_SFX_DARKEN);
                    }
                }
                if (m->quest.quest_type == QUEST_MONSTER && g_vis_progress < 99u) {
                    g_vis_progress++;
                    hud_vram_write_two_digits(0x9A25u, g_vis_progress);
                }
            }
            g_ev_idx++;
            {
                uint8_t ret = advance_next_event(m);
                if ((ret & ANIM_TICK_DONE) != 0u) {
                    /* Keep final damage digit + updated HUD kill count visible for 1 more
                     * 30 Hz tick via Konami's $DA00->$C000 pipeline before revealing drop tile.
                     */
                    g_settle_flags = ret;
                    render_anim_frame(m, 0u, 0, 0u, 0u, 0u, 0u, 0u, 0u, 0xFFu, 0u);
                    g_phase = APHASE_SETTLE_FLUSH;
                    return ANIM_TICK_RUNNING;
                }
                return ret;
            }
        }
        return ANIM_TICK_RUNNING;
    }

    if (g_phase == APHASE_SETTLE_FLUSH) {
        if (g_hud_mon_turn != 0u) {
            g_hud_mon_turn = 0u;
            hud_vram_write_face_and_poison(0u, g_vis_poison);
        }
        if (g_drop_pending != 0u) {
            dv_vram_draw_cell(m, g_drop_r, g_drop_c);
            if (g_drop_fp == 2u || g_drop_fp == 4u) dv_vram_draw_cell(m, g_drop_r, (uint8_t)(g_drop_c + 1u));
            if (g_drop_fp == 3u || g_drop_fp == 4u) dv_vram_draw_cell(m, (uint8_t)(g_drop_r + 1u), g_drop_c);
            if (g_drop_fp == 4u)                    dv_vram_draw_cell(m, (uint8_t)(g_drop_r + 1u), (uint8_t)(g_drop_c + 1u));
            g_drop_pending = 0u;
        }
        if ((g_settle_flags & ANIM_TICK_PLAY_EXIT_DOOR) != 0u &&
            m->dungeon.active_room == g_pre_active_room &&
            g_pre_active_room >= 1u && g_pre_active_room <= m->dungeon.room_count) {
            const DungeonRoom *rm = &m->dungeon.rooms[g_pre_active_room - 1u];
            uint8_t r, c;
            for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
                for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                    if (rm->tiles[r][c] == TILE_EXIT_DOOR && g_pre_room_tiles[r][c] != TILE_EXIT_DOOR) {
                        dv_vram_draw_cell(m, r, c);
                        g_pre_room_tiles[r][c] = TILE_EXIT_DOOR;
                    }
                }
            }
        }
        g_phase              = APHASE_IDLE;
        g_sprite_last_vbl    = VBL_NOW8();
        g_tile_anim_last_vbl = g_sprite_last_vbl;
        return g_settle_flags;
    }

    /* Monster idle animation continues every 16 30Hz ticks during monster turn ($4946:
     * tests pre-increment value `(c23b++ & 0x0F) == 0`).
     */
    if (g_phase >= APHASE_MON_SWING_INIT && g_phase <= APHASE_MON_COMMIT) {
        if ((g_mon_idle_cnt++ & 0x0Fu) == 0u) {
            g_monster_anim_tick = (uint8_t)(g_monster_anim_tick ^ 0x20u);
        }
    }

    if (g_phase == APHASE_MON_SWING_INIT) {
        /* Exact Bank 1 $59F1: set $C108=1 HUD face ($92..$95) & play 0x3B swing SFX */
        if (g_hud_mon_turn == 0u) {
            g_hud_mon_turn = 1u;
            hud_vram_write_face_and_poison(1u, g_vis_poison);
        }
        gb_sound_play(SND_SFX_MONSTER_SWING);
        render_anim_frame(m, 0u, 0, 0u, 0u, 0u, 0u, 0u, 0u, 0xFFu, 0u);
        g_phase = APHASE_MON_WINDUP;
        g_timer = 0u;
        return ANIM_TICK_RUNNING;
    }

    if (g_phase == APHASE_MON_WINDUP) {
        /* Exact Bank 1 $5A26: $c033 counts 0 -> 24, reticule blinks on bit 3 */
        uint8_t ret_alt = (uint8_t)((g_timer & 0x08u) != 0u ? 1u : 0u);
        if (g_seq_mon_first != 0u) {
            /* First tick after sequential monster commit: restore normal player
             * pose before reticule appears on the following tick (matching ASM).
             */
            g_seq_mon_first = 0u;
            g_timer++;
            render_anim_frame(m, 0u, 0, 0u, 0u, 0u, 0u, 0u, 0u, 0xFFu, 0u);
            return ANIM_TICK_RUNNING;
        }
        g_timer++;
        if (g_timer < 0x18u) {
            render_anim_frame(m, 0u, 0, 0u, 1u, ret_alt, 0u, 0u, 0u, 0xFFu, 0u);
            return ANIM_TICK_RUNNING;
        }
        /* Tick 24 ($c033 == 0x18): play hit/poison SFX, start shake immediately
         * while reticule shows 1 final tick (matching ASM f=132)!
         */
        {
            const CombatAnimEvent *ev = &g_anim_ev_buf[g_ev_idx];
            uint8_t is_crit = (uint8_t)(ev->flags & COMBAT_ANIM_FLAG_CRIT);
            int8_t dx = 0;
            gb_sound_play_monster_hit(ev->damage);
            g_timer = is_crit ? 0x38u : 0x28u;
            g_timer--; /* Immediate first UpdateEffectAnimation decrement on same tick */
            if (ev->damage != 0u) {
                dx = ((g_timer & 1u) != 0u) ? -1 : 1;
            }
            render_anim_frame(m, (ev->damage != 0u) ? 1u : 0u, dx, 0u, 1u, ret_alt, 0u, 0u, 0u, 0xFFu, 0u);
            g_phase = APHASE_MON_HIT;
            return ANIM_TICK_RUNNING;
        }
    }

    if (g_phase == APHASE_MON_HIT) {
        const CombatAnimEvent *ev = &g_anim_ev_buf[g_ev_idx];
        g_timer--;
        if (g_timer >= 0x18u) {
            int8_t dx = 0;
            if (ev->damage != 0u) {
                dx = ((g_timer & 1u) != 0u) ? -1 : 1;
            }
            render_anim_frame(m, (ev->damage != 0u) ? 1u : 0u, dx, 0u, 0u, 0u, 0u, 0u, 0u, 0xFFu, 0u);
        } else {
            render_anim_frame(m, 2u, 0, ev->damage, 0u, 0u, 0u, 0u, 0u, 0xFFu, 0u);
        }
        if (g_timer == 0u) {
            g_phase = APHASE_MON_COMMIT;
        }
        return ANIM_TICK_RUNNING;
    }

    if (g_phase == APHASE_MON_COMMIT) {
        /* Exact Bank 1 $5A49 -> $5B57/$5B90: apply HP/poison to HUD & fire low-HP chime */
        const CombatAnimEvent *ev = &g_anim_ev_buf[g_ev_idx];
        if (ev->damage == COMBAT_DAMAGE_POISON) {
            g_vis_poison = COMBAT_POISON_DURATION;
            hud_vram_write_face_and_poison(g_hud_mon_turn, g_vis_poison);
        } else if (ev->damage > 0u) {
            g_vis_hp = ev->hp_after;
            hud_vram_write_two_digits(0x9A02u, g_vis_hp);
            if (g_vis_hp >= 1u && g_vis_hp <= 3u) {
                gb_sound_play_low_hp(g_vis_hp);
            }
        }
        /* Keep damage digit on screen for 1 VBlank with updated HUD HP & monster
         * idle sprite (matching ASM $5A49/$5B57) before restoring normal player pose.
         */
        render_anim_frame(m, 2u, 0, ev->damage, 0u, 0u, 0u, 0u, 0u, 0xFFu, 0u);
        g_ev_idx++;
        {
            uint8_t ret = advance_next_event(m);
            if ((ret & ANIM_TICK_DONE) != 0u) {
                g_settle_flags = ret;
                g_phase = APHASE_SETTLE_FLUSH;
                return ANIM_TICK_RUNNING;
            }
            if (g_phase == APHASE_MON_SWING_INIT) {
                /* Sequential monster attack in the same turn: fire next monster's
                 * 0x3B swing SFX immediately on commit tick (matching ASM 160f/208f)
                 * while keeping M1's final digit staged for 1 tick before windup.
                 */
                gb_sound_play(SND_SFX_MONSTER_SWING);
                g_phase         = APHASE_MON_WINDUP;
                g_timer         = 0u;
                g_seq_mon_first = 1u;
            }
            return ret;
        }
    }

    if (g_phase == APHASE_DEATH_PRE) {
        /* Exact Bank 0 $0C13 trigger on the tick after HP hits 0 ($0B33):
         * normal player pose (0x0C/0x0E) is staged into g_oam_next for next tick
         * (keeping final damage digit visible on LCD for this tick), while $0C13
         * plays 0x00 + 0x3C and APHASE_DEATH_HOLD stages $64/$66 on the following tick.
         */
        g_vis_hp = 0u;
        hud_vram_write_two_digits(0x9A02u, 0u);
        hud_vram_write_face_and_poison(0u, g_vis_poison);
        render_anim_frame(m, 0u, 0, 0u, 0u, 0u, 0u, 0u, 0u, 0xFFu, 0u);
        g_phase = APHASE_DEATH_HOLD;
        g_timer = 0x41u; /* 1 tick normal player ($0B33) + 64 ticks ($40) $64/$66 collapse */
        gb_sound_play(SND_STOP_ALL);
        gb_sound_play(SND_SFX_DEFEAT);
        return ANIM_TICK_RUNNING;
    }

    if (g_phase == APHASE_DEATH_HOLD) {
        /* Exact Bank 0 $0D0F: 64 ticks (128 VBlanks) holding $64/$66 collapse pose */
        g_timer--;
        if (g_timer == 0x40u) {
            render_anim_frame(
                m,
                (g_anim_sh.hide_player_on_death != 0u) ? 4u : 3u,
                0, 0u, 0u, 0u, 0u, 0u, 0u, 0xFFu, 0u
            );
            return ANIM_TICK_RUNNING;
        }
        if (g_timer > 0u) {
            return ANIM_TICK_RUNNING;
        }
        /* Transition to 24-VBlank 4-step white palette fade (Bank 1 $70BF / $3105)
         * plus exact 2-VBlank white-blanking hold ($70CD Call_000_0e2d + LoadVram)
         * so C matches ASM's 9-frame all-white tail and exact 159f 0x3C->0x25 span.
         */
        g_phase = APHASE_DEATH_FADE;
        g_timer = 26u;
        return ANIM_TICK_RUNNING;
    }

    return ANIM_TICK_DONE;
}

static uint8_t anim_tick_one_vbl(const GameModel *m) {
    /* APHASE_DEATH_FADE runs at full 60 Hz (4 steps x 6 VBlanks = 24 VBlanks,
     * matching ASM Bank 1 $70AE Call_000_0260_SetC001C002ToTwo + $3105, plus
     * 2 VBlanks of all-white hold matching ASM $70CD WaitClear + $70DA LoadVram).
     * Palettes are staged into g_vbl_bgp/obp0/obp1 (ASM $C015/$C016/$C017) so
     * hardware registers update atomically inside VBlank with zero mid-frame tearing,
     * while 30 Hz BG tile animations continue running (matching ASM $C259/$9480).
     */
    if (g_phase == APHASE_DEATH_FADE) {
        if (g_timer == 26u) {
            g_vbl_bgp = 0xE4u; g_vbl_obp0 = 0xE4u; g_vbl_obp1 = 0xD0u; g_vbl_pal_dirty = 1u;
        } else if (g_timer == 20u) {
            g_vbl_bgp = 0x90u; g_vbl_obp0 = 0x90u; g_vbl_obp1 = 0x90u; g_vbl_pal_dirty = 1u;
        } else if (g_timer == 14u) {
            g_vbl_bgp = 0x40u; g_vbl_obp0 = 0x40u; g_vbl_obp1 = 0x40u; g_vbl_pal_dirty = 1u;
        } else if (g_timer == 8u) {
            g_vbl_bgp = 0x00u; g_vbl_obp0 = 0x00u; g_vbl_obp1 = 0x00u; g_vbl_pal_dirty = 1u;
        }
        if ((g_timer & 1u) != 0u && g_timer > 5u) {
            g_vbl_tile_defer = 1u;
            anim_step_room_tile_anim_once();
            g_vbl_tile_defer = 0u;
        }
        g_timer--;
        /* With verbatim SM83 RLE, Game Over loads in ~1f, so 8f white fade + 1f load
         * matches ASM's exact 9-frame all-white tail ($3105 + $70CD..$70EA).
         */
        if (g_timer == 0u) {
            g_vbl_pal_dirty = 0u;
            g_phase = APHASE_IDLE;
            return (uint8_t)(ANIM_TICK_DONE | ANIM_TICK_PLAY_GAME_OVER);
        }
        return ANIM_TICK_RUNNING;
    }

    /* Active combat & death-hold phases run at exact ASM 30 Hz (2 VBlanks per tick):
     *   vbl_sub == 0 : commit previous tick's OAM pipeline ($DA00->$C000), run 30 Hz step,
     *                  and stage next tick's 30 Hz BG tile update into VBlank ISR buffer
     *   vbl_sub == 1 : flush pending kill drop ($D000); VBlank ISR already applied tile anim
     */
    if (g_phase == APHASE_DEATH_HOLD && g_timer == 0x40u && g_vbl_sub == 1u) {
        /* Direct poison/lava death: update HUD HP=0 & poison on f=1 (matching ASM $0C13) */
        hud_vram_write_two_digits(0x9A02u, 0u);
        hud_vram_write_face_and_poison(0u, g_vis_poison);
    }
    if (g_vbl_sub == 0u) {
        uint8_t r;
        g_vbl_sub = 1u;
        commit_oam_pipeline();
        r = step_anim_30hz(m);
        if ((r & ANIM_TICK_DONE) == 0u) {
            g_vbl_tile_defer = 1u;
            anim_step_room_tile_anim_once();
            g_vbl_tile_defer = 0u;
        }
        return r;
    }
    g_vbl_sub = 0u;
    if (g_drop_pending != 0u && g_phase != APHASE_SETTLE_FLUSH) {
        dv_vram_draw_cell(m, g_drop_r, g_drop_c);
        if (g_drop_fp == 2u || g_drop_fp == 4u) dv_vram_draw_cell(m, g_drop_r, (uint8_t)(g_drop_c + 1u));
        if (g_drop_fp == 3u || g_drop_fp == 4u) dv_vram_draw_cell(m, (uint8_t)(g_drop_r + 1u), g_drop_c);
        if (g_drop_fp == 4u)                    dv_vram_draw_cell(m, (uint8_t)(g_drop_r + 1u), (uint8_t)(g_drop_c + 1u));
        g_drop_pending = 0u;
    }
    return ANIM_TICK_RUNNING;
}

uint8_t anim_tick(const GameModel *m) {
    uint8_t now;
    uint8_t dt;

    if (g_anim_active == 0u) {
        return ANIM_TICK_DONE;
    }
    now = VBL_NOW8();
    if (g_anim_started == 0u) {
        /* Anchor VBlank clock to exact onset (g_anim_last_vbl captured at the end
         * of anim_try_start). Preserve dt==2 if a heavy turn crossed 1 VBlank
         * between onset and the first anim_tick so 30 Hz sound & tile phases stay
         * locked to ASM instead of slipping +1 frame!
         */
        g_anim_started  = 1u;
        dt = (uint8_t)(now - g_anim_last_vbl);
        if (dt == 0u) {
            dt = 1u;
        } else if (dt > 2u) {
            dt = 2u;
        }
        g_anim_last_vbl = now;
    } else {
        dt = (uint8_t)(now - g_anim_last_vbl);
        if (dt == 0u) {
            return ANIM_TICK_RUNNING;
        }
        if (dt > 4u) {
            dt = 4u;
        }
        g_anim_last_vbl = now;
    }
    while (dt--) {
        uint8_t r = anim_tick_one_vbl(m);
        if ((r & ANIM_TICK_DONE) != 0u) {
            return r;
        }
    }
    return ANIM_TICK_RUNNING;
}
