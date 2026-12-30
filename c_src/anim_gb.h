/*
 * Cave Noire — GBDK Bank 16/17 Animation & Sprite Renderer (c_src/anim_gb.h)
 *
 * Bank 16 (`anim_gb.c`, -Wf-bo16):
 *   - Shared dungeon OAM rendering (player, floor digits, warnings, reticules,
 *     monsters, dark glowing eyes) and 30 Hz BG tile animations
 *   - P1 Combat animations (player melee slash + crit double-slash + in-place
 *     floating damage digits + kill SFX/drop reveal; monster counterattack
 *     24-tick player reticule windup + 0x3B swing + player shake + damage/poison
 *     digits + HUD HP update + low-HP warning chimes 0x57/0x6E/0x6F)
 *   - P1 Pre-Game-Over 64-tick ($C149=$40, 128 VBlanks) player collapse pose
 *     ($64/$66) + 0x3C defeat jingle + 24-VBlank palette fade -> Game Over 0x25
 *
 * Bank 17 (`anim_items_gb.c`, -Wf-bo17):
 *   - P2 Spell & item animations: Fire ($03), Faigaa ($0E), Change ($13),
 *     Boulder ($05), Lamplit ($0D), Cloak ($0A), Flight ($0C), Stairs ($04),
 *     light/dark monster death spiral ($5F96), and Fairy Cage unlock & rescue
 *     orbit ($14 Key on $22 Cage: 121f R/L/U & 151f DOWN ending FACING_RIGHT)
 *   - Seamless Bank-0 handoff to Bank 16 P1 combat/death animations whenever a
 *     monster counterattacks or lethal hazard follows a spell/item!
 */

#ifndef CAVE_NOIRE_ANIM_GB_H
#define CAVE_NOIRE_ANIM_GB_H

#include <stdint.h>
#include "game_model.h"
#include "combat_monsters.h"
#include "cn_core.h"

#define CODE_BANK_ANIM        16u
#define CODE_BANK_ANIM_ITEMS  17u
#define CODE_BANK_ANIM_TRANS  18u
#define CODE_BANK_ANIM_CLEAR  19u
#define CODE_BANK_ANIM_ENDING 20u
#define CODE_BANK_ANIM_INTRO  21u

/* Single-instruction atomic 8-bit VBlank counter read on SM83 (eliminates
 * non-atomic 16-bit sys_time tearing across 0xXXFF -> 0x(XX+1)00 boundaries).
 */
#define VBL_NOW8() (*(volatile const uint8_t *)&sys_time)

/* Return flags from gb_anim_tick() indicating post-animation actions for Bank 0. */
#define ANIM_TICK_RUNNING          0x00u
#define ANIM_TICK_DONE             0x01u
#define ANIM_TICK_PLAY_GAME_OVER   0x02u
#define ANIM_TICK_PLAY_EXIT_DOOR   0x04u
#define ANIM_TICK_NEED_ROOM_REDRAW 0x08u
#define ANIM_TICK_HANDOFF_P1       0x10u
#define ANIM_TICK_ENTER_GUILD      0x20u /* Bank 18 -> main() only */
#define ANIM_TICK_HANDOFF_HOLE     0x20u /* Bank 17 -> Bank 0 gb_anim_tick() only */
#define ANIM_TICK_STAT_SETTLED     0x40u
#define ANIM_TICK_HANDOFF_LAVA     0x80u /* Bank 17 -> Bank 0 gb_anim_tick() only */

/* Compact active-room monster visual snapshot (max 4 spawned per room; 8 gives 2x margin). */
#define ANIM_MAX_VIS_MONSTERS 8u
#define ANIM_MAX_EVENTS       8u

typedef struct {
    uint8_t slot;
    uint8_t class_id;
    uint8_t row;
    uint8_t col;
    uint8_t anim_state;
    uint8_t anim_mask;
} VisMonster;

typedef struct {
    uint8_t y;
    uint8_t x;
    uint8_t tile;
    uint8_t attr;
} AnimOamEntry;

/* P2 spell/item animation kinds (g_item_anim.kind). */
enum {
    ITEM_ANIM_NONE           = 0u,
    ITEM_ANIM_FIRE           = 1u, /* $03 Fire: 48t 4-sprite flame + 24t dmg + kill/fx */
    ITEM_ANIM_FAIGAA         = 2u, /* $0E Faigaa: 72t 10-sprite 2x2 + N x 23t dmg */
    ITEM_ANIM_CHANGE         = 3u, /* $13 Change: 32t poof + swap + 24t hold */
    ITEM_ANIM_BOULDER        = 4u, /* $05 Boulder: cell redraw + 32t SCY/SCX shake */
    ITEM_ANIM_LAMPLIT        = 5u, /* $0D Lamplit: Bank 2 $66E8 clockwise spiral reveal */
    ITEM_ANIM_CLOAK          = 6u, /* $0A Cloak: 24t pause + 0x54 + 64f 60Hz VRAM morph */
    ITEM_ANIM_FAIRY          = 7u, /* $14 Key on $22 Cage: exact 11-phase rescue + orbit */
    ITEM_ANIM_FLIGHT         = 8u, /* $0C Flight: 0x4F + VBlank 3x3 reveal + handoff */
    ITEM_ANIM_STAIRS         = 9u, /* $04 Stairs: 0x46 + VBlank cell redraw + handoff */
    ITEM_ANIM_SPIRAL_DEATH   = 10u, /* Monster $5F96 light/dark death spiral after Fire */
    ITEM_ANIM_SETTLE_HUD     = 11u  /* 1-tick $C108=1 monster-turn HUD portrait settle */
};

/* P3 transition & UI animation kinds (g_trans_anim.kind). */
enum {
    TRANS_ANIM_NONE              = 0u,
    TRANS_ANIM_ROOM_FADE         = 1u, /* Room-to-Room 24f fade-out -> swap -> 24f fade-in */
    TRANS_ANIM_WARP_FADE         = 2u, /* Warp ($20) 0x4A + 24f fade-out -> swap -> 24f fade-in */
    TRANS_ANIM_FLOOR_BANNER_INIT = 3u, /* Loadout -> B1F: 0x2C, B1F, 0x4E(64f), 0x3F/53(128f), BGM */
    TRANS_ANIM_STAIRS_BANNER     = 4u, /* Stairs: B NF, 0x3F/53(120f) -> new floor */
    TRANS_ANIM_HOLE_FALL         = 5u, /* Hole: 15t pause -> 0x42 -> 80f sink -> 120f B NF -> 0x5C + 80t */
    TRANS_ANIM_LAVA_DEATH        = 6u, /* Lava: 0x00+0x49 -> 96f slow sink -> P1 death (player hidden) */
    TRANS_ANIM_GAME_OVER_FADE    = 7u, /* Game Over -> Guild: fade_out(4) + 28f white fade -> Guild */
    TRANS_ANIM_STAT_POPUP        = 8u, /* Stat Popup ($C125=$0E): 1-pt/16f roll-up & Antidote 64f cure */
    TRANS_ANIM_ORB_DISMISS       = 9u  /* Orb Scan ($44F9): fade_out(0x10) + 16t (32f) -> $6600 BGM */
};

typedef struct {
    uint8_t  kind;
    uint8_t  subphase;
    uint8_t  timer;
    uint8_t  step;
    uint8_t  sub_cnt;
    uint8_t  vbl_sub;
    uint8_t  started;
    uint8_t  last_vbl;
    uint8_t  aux0;
    uint8_t  aux1;
    uint8_t  aux2;
    uint8_t  aux3;
    uint8_t  aux4;
} AnimTransState;

typedef struct {
    uint8_t slot;
    uint8_t damage;
    uint8_t killed;
} SpellHitEvent;

/* Shared view-layer WRAM state accessed by Bank 0, Bank 16, Bank 17, and Bank 18. */
typedef struct {
    uint8_t    pre_active_room;
    uint8_t    pre_floor;
    uint8_t    pre_hp;
    uint8_t    pre_max_hp;
    uint8_t    pre_eff_atk;
    uint8_t    pre_eff_def;
    uint8_t    pre_lucky;
    uint8_t    pre_poison;
    uint8_t    pre_progress;
    uint8_t    pre_complete;
    uint8_t    pre_is_dark;
    uint8_t    pre_substate;
    uint8_t    pre_popup_kind;
    uint8_t    pre_pending_item;
    uint8_t    pre_cursor_r;
    uint8_t    pre_cursor_c;
    uint8_t    pre_pr;
    uint8_t    pre_pc;
    uint8_t    pre_pf;
    uint8_t    pre_buff;
    uint8_t    pre_buff_turns;
    uint8_t    hide_player_on_death;
    uint8_t    step_crumble_fx; /* bit0: $0F->$0E/$1E collapse, bit1: $1F->$0F crack, bit2: Flight->$1F */
    uint8_t    pre_vbl;
    uint16_t   pre_dark_xor;
    uint16_t   pre_dark_rows[DUNGEON_ROOM_ROWS];
    uint8_t    pre_room_tiles[DUNGEON_ROOM_ROWS][DUNGEON_ROOM_COLS];

    /* Live visual state shared across P2 -> P1 handoff */
    uint8_t    vis_hp;
    uint8_t    vis_poison;
    uint8_t    vis_progress;
    uint8_t    vis_pr;
    uint8_t    vis_pc;
    uint8_t    vis_pf;
    uint8_t    vis_fl_tens;
    uint8_t    vis_fl_ones;
    uint8_t    vis_mon_cnt;
    VisMonster vis_mons[ANIM_MAX_VIS_MONSTERS];
    uint8_t    pending_death;
    uint8_t    pending_exit;
    uint8_t    need_redraw;
    uint8_t    oam_hi_water;
} AnimSharedState;

typedef struct {
    uint8_t       kind;            /* ITEM_ANIM_* (0 = inactive) */
    uint8_t       subphase;        /* ASM $C541 */
    uint8_t       timer;           /* ASM $C542 / $C530 */
    uint8_t       aux;             /* ASM $C543 */
    uint8_t       orbit_rem;       /* ASM $C544 (121 or 151) */
    uint8_t       vbl_sub;         /* 0/1 sub-frame for 30 Hz */
    uint8_t       started;         /* 0 until first VBlank anchors last_vbl */
    uint8_t       last_vbl;        /* atomic 8-bit sys_time clock lock */
    uint8_t       target_r;
    uint8_t       target_c;
    uint8_t       fairy_y;
    uint8_t       fairy_x;
    uint8_t       fairy_flap;      /* ASM $C542 for Fairy wing flap */
    uint8_t       had_monsters;    /* 1 if active room had monsters on Fairy unlock */
    uint8_t       c23d_tile;       /* Change poof override ($70/$74, 0=normal) */
    uint8_t       c23e_tile;       /* Fairy vanish poof override ($76..$70, 0=normal) */
    uint8_t       cloak_vram_step; /* 0..64 60 Hz counter for Cloak $2229 */
    uint8_t       hud_item_shown;  /* 1 while $C514 active-item icon ($AC..$AF) shown */
    uint8_t       drop_pending;
    uint8_t       drop_r;
    uint8_t       drop_c;
    uint8_t       drop_fp;
    uint8_t       spiral_idx;      /* ASM $C252 */
    uint8_t       spiral_rot;      /* ASM $C255 (starts 0xFF) */
    uint8_t       spiral_limit;    /* ASM $C253 ($68 Lamplit, $0D Fairy) */
    uint8_t       spiral_darken;   /* ASM $C258 (0=reveal, 1=darken) */
    uint8_t       spiral_cr;       /* ASM $C256 center row */
    uint8_t       spiral_cc;       /* ASM $C257 center col */
    uint8_t       spiral_pend_ok;  /* 1 if precomputed 4-tile quad queued for VBlank LY=144 draw */
    uint16_t      spiral_pend_addr;
    uint8_t       spiral_pend_q[4];
    uint16_t      vis_dark_rows[DUNGEON_ROOM_ROWS];

    /* Captured during gb_core_step() via Bank 0 trampolines */
    uint8_t       in_step;
    uint8_t       used_menu_item;
    uint8_t       spell_ev_cnt;
    uint8_t       spell_ev_idx;
    SpellHitEvent spell_ev[4];
    uint8_t       post_change_cnt;
    VisMonster    post_change_mons[ANIM_MAX_VIS_MONSTERS];
} AnimItemState;

typedef struct {
    uint8_t  active;     /* 0=inactive, 1=pre-settled fly-in ($C009=0..3), 2=settled ($C009=4) */
    uint8_t  stage;
    uint8_t  sub;        /* ASM $C152 */
    uint16_t cnt;        /* ASM $C039/$C03A */
    uint8_t  fade_step;  /* ASM $C036 */
    uint8_t  fade_cnt;   /* ASM $C037 */
    uint8_t  scy;        /* ASM $C01D */
    uint8_t  c1f0;
    uint8_t  c1f1;
    uint8_t  c1f2;
    uint8_t  c1f3;
    uint8_t  c1f4;
    uint8_t  c1f5;
    uint8_t  c1f6;
    uint8_t  c1f7;
    uint8_t  started;
    uint8_t  last_vbl;
} AnimClearState;

typedef struct {
    uint8_t  active;     /* 0=inactive, 1=running P6 Certificate/Shrine/Ending */
    uint8_t  stage;      /* END_STAGE_* */
    uint8_t  cursor;     /* ASM $C02B (0=YES, 1=NO) */
    uint8_t  above;      /* ASM $C421 (other quests cleared >= level, 0..3) */
    uint16_t cnt;        /* ASM $C039/$C03A */
    uint8_t  fade_step;  /* ASM $C036 (also BGP shimmer counter in Shrine) */
    uint8_t  fade_cnt;   /* ASM $C037 */
    uint8_t  walk_base;  /* ASM $C513 */
    uint8_t  scy;        /* ASM $C01D */
    uint8_t  row_idx;    /* ASM $C03A row counter during Staff Roll */
    uint16_t sr_addr;    /* Bank 3 $7B32 stream read pointer */
} AnimEndingState;

typedef struct {
    uint8_t  active;       /* 0=inactive, 1=Konami/TitleIntro/Attract, 2=Settled Title idle */
    uint8_t  stage;        /* INTRO_STAGE_* */
    uint8_t  sub;          /* ASM $C03E (Title intro) or $C03C (Attract slide) */
    uint8_t  fade_step;    /* ASM $C036 */
    uint8_t  fade_cnt;     /* ASM $C037 */
    uint8_t  wy;           /* ASM $C01F Konami WY ($20..$D0) */
    uint8_t  c00b_odd;     /* 30 Hz Konami WY parity matching ASM $C00B rra */
    uint8_t  spiral_idx;   /* ASM $C252 */
    uint8_t  spiral_pend;  /* 1 if 4 spiral offsets queued for VBlank copy */
    uint8_t  anim_cnt;     /* ASM $C510 Gargoyle blink counter */
    uint8_t  anim_tog;     /* ASM $C511 Gargoyle flip toggle */
    uint8_t  fog_cnt;      /* ASM $C259 Dark fog $95F0 animation counter */
    uint16_t cnt;          /* ASM $C039/$C03A 16-bit timer */
    uint16_t slide3_cnt;   /* ASM $C1F0/$C1F1 extra $01B0 hold on Attract Slide 3 */
    uint16_t spiral_off[4];
    uint8_t  oam_stage[16]; /* 2-frame OAM pipeline for Title Intro slots 0..3 ($DA00->$DB00->$DD00) */
} AnimIntroState;

/* Shared dungeon view VRAM/tile-anim state (defined in dungeon_view.c WRAM). */
extern uint8_t  g_monster_vram_base[28];
extern uint8_t  g_tile_anim_d700[256];
extern uint8_t  g_tile_anim_d800[64];
extern uint8_t  g_tile_anim_mode;
extern uint8_t  g_tile_anim_last_vbl;
extern uint8_t  g_tile_anim_c259;
extern uint8_t  g_tile_anim_c25c;
extern uint8_t  g_tile_anim_c25d;
extern uint8_t  g_dungeon_anim_tick;
extern uint8_t  g_monster_anim_tick;
extern uint8_t  g_sprite_last_vbl;

/* Exported animation-active flag, OAM pipeline & shared state in WRAM. */
extern uint8_t         g_anim_active;
extern CombatAnimEvent g_anim_ev_buf[ANIM_MAX_EVENTS];
extern uint8_t         g_anim_ev_cnt;
extern AnimOamEntry    g_oam_next[40];
extern AnimSharedState g_anim_sh;
extern AnimItemState   g_item_anim;
extern AnimTransState  g_trans_anim;
extern AnimClearState  g_clear_anim;
extern AnimEndingState g_end_anim;
extern AnimIntroState  g_intro_anim;

/* View-layer defeated monster class_id log (mirrors ASM $D201..$D263 for Q1 trophy parade). */
extern uint8_t         g_qc_defeated_cnt;
extern uint8_t         g_qc_defeated_mons[99];

/* Exact ASM $C015-$C01E VBlank palette, scroll & tear-free VRAM staging */
extern volatile uint8_t  g_vbl_pal_dirty;
extern volatile uint8_t  g_vbl_bgp;
extern volatile uint8_t  g_vbl_obp0;
extern volatile uint8_t  g_vbl_obp1;
extern volatile uint8_t  g_vbl_scroll_dirty;
extern volatile uint8_t  g_vbl_scy;
extern volatile uint8_t  g_vbl_scx;
extern volatile uint8_t  g_vbl_quad_cnt;
extern volatile uint16_t g_vbl_quad_addr[4];
extern volatile uint8_t  g_vbl_quad_q[16];
extern volatile uint8_t  g_vbl_tile_defer;
extern volatile uint8_t  g_vbl_tile_cnt;
extern volatile uint16_t g_vbl_tile_dst[2];
extern uint8_t          *volatile g_vbl_tile_src[2];
extern volatile uint16_t g_vbl_clr_addr;
extern volatile uint8_t  g_vbl_qc_xfr_active;
extern volatile uint8_t  g_vbl_qc_xfr_off;
extern volatile uint8_t  g_qc_scanline_mask;
void gb_vbl_sync_palettes(void);
void gb_lcd_qc_mask_isr(void);
void gb_qc_set_scanline_mask(uint8_t enable);

/* Bank-0 helpers exposed by dungeon_view.c for Bank 16, Bank 17 & Bank 18. */
#define DV_ENTER_FULL  0x01u
#define DV_ENTER_BLACK 0x02u

void dv_get_cell_quad_dark(const GameModel *m, uint8_t r, uint8_t c, uint8_t force_dark, uint8_t out_q[4]);
void dv_vram_draw_cell_dark(const GameModel *m, uint8_t r, uint8_t c, uint8_t force_dark);
void dv_vram_draw_cell(const GameModel *m, uint8_t r, uint8_t c);
void dv_prepare_dungeon_for_anim(const GameModel *m, uint8_t item_id);
void dv_write_bank2_data_blocks(uint16_t gb_addr);
void dv_set_ov_mode(uint8_t ov_mode);
void dv_step_room_tile_animations(void);
void dv_enter_room_ex(const GameModel *m, uint8_t flags, uint8_t hud_hp);
void dv_enter_stat_popup_screen(const GameModel *m);
void gb_anim_step_tile_anim_once(void);

/* Bank-0 telemetry hooks called by Bank 9 trampolines in dungeon_view.c. */
void gb_anim_record_combat_event(const CombatAnimEvent *ev, void *ctx);

/* Bank-16 entrypoints (always invoke via Bank-0 wrappers in dungeon_view.c!). */
void    anim_load_dungeon_vram_tiles(const GameModel *m);
void    anim_load_spell_vfx_tiles(uint8_t item_id);
void    anim_draw_dungeon_hud_ex(
    const GameModel *m,
    uint8_t hp_val,
    uint8_t poison_val,
    uint8_t prog_val,
    uint8_t active_item,
    uint8_t buff_id,
    uint8_t buff_turns
);
void    anim_step_room_tile_anim_once(void);
void    anim_step_room_tile_animations(void);
void    anim_dungeon_update_sprites(const GameModel *m);
void    anim_begin_step(const GameModel *m, uint8_t input);
uint8_t anim_try_start(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              prev_run_outcome
);
uint8_t anim_handoff_from_item(const GameModel *m);
uint8_t anim_tick(const GameModel *m);

/* Bank-17 entrypoints (always invoke via Bank-0 wrappers in dungeon_view.c!). */
void    anim_items_snapshot_post_change(const GameModel *m);
uint8_t anim_items_try_start(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              prev_run_outcome
);
uint8_t anim_items_tick(const GameModel *m);

/* Bank-18 entrypoints (always invoke via Bank-0 wrappers in dungeon_view.c!). */
uint8_t anim_trans_try_start_scene(const GameModel *m, const CnStepResult *res);
uint8_t anim_trans_start_lava(const GameModel *m);
uint8_t anim_trans_start_hole_at(const GameModel *m, uint8_t hr, uint8_t hc, uint8_t hf, uint8_t from_flight);
uint8_t anim_trans_try_start(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              input,
    uint8_t              prev_run_outcome
);
uint8_t anim_trans_tick(const GameModel *m);

/* Bank-19 entrypoints (always invoke via Bank-0 wrappers in dungeon_view.c!). */
uint8_t anim_clear_try_start(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              prev_run_outcome
);
uint8_t anim_clear_tick(GameModel *m);
void    anim_clear_tick_settled(const GameModel *m);

/* Bank-20 entrypoints (always invoke via Bank-0 wrappers in dungeon_view.c!). */
uint8_t anim_ending_try_start(const GameModel *m, const CnStepResult *res, uint8_t prev_run_outcome);
uint8_t anim_ending_tick(GameModel *m);

/* Bank-21 entrypoints (always invoke via Bank-0 wrappers in dungeon_view.c!). */
void    anim_intro_op(uint8_t op);
uint8_t anim_intro_tick(void);

/* Bank-0 trampolines in dungeon_view.c for main.c. */
void    gb_anim_intro_op(uint8_t op);
void    gb_anim_begin_step(const GameModel *m, uint8_t input);
uint8_t gb_anim_try_start_scene(const GameModel *m, const CnStepResult *res, uint8_t prev_run_outcome);
uint8_t gb_anim_try_start(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              input,
    uint8_t              prev_run_outcome
);
uint8_t gb_anim_tick(GameModel *m);
void    gb_anim_reset(void);
void    gb_anim_clear_reset_all(void);

#endif /* CAVE_NOIRE_ANIM_GB_H */
