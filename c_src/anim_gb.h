/*
 * Cave Noire — GBDK Bank 16 Animation & Sprite Renderer (c_src/anim_gb.h)
 *
 * Compiled into ROM Bank 16 (-Wf-bo16) so ROM Bank 0 retains comfortable
 * headroom across all 3 cartridge builds (release, deterministic, autoplay).
 *
 * Implements:
 *   - Shared dungeon OAM rendering (player, floor digits, warnings, reticules,
 *     monsters, dark glowing eyes) and 30 Hz BG tile animations (moved from
 *     Bank 0 dungeon_view.c)
 *   - P1 Combat animations (player melee slash + crit double-slash + in-place
 *     floating damage digits + kill SFX/drop reveal; monster counterattack
 *     24-tick player reticule windup + 0x3B swing + player shake + damage/poison
 *     digits + HUD HP update + low-HP warning chimes 0x57/0x6E/0x6F)
 *   - P1 Pre-Game-Over 64-tick ($C149=$40, 128 VBlanks) player collapse pose
 *     ($64/$66) + 0x3C defeat jingle + 24-VBlank palette fade -> Game Over 0x25
 */

#ifndef CAVE_NOIRE_ANIM_GB_H
#define CAVE_NOIRE_ANIM_GB_H

#include <stdint.h>
#include "game_model.h"
#include "combat_monsters.h"
#include "cn_core.h"

#define CODE_BANK_ANIM 16u

/* Return flags from gb_anim_tick() indicating post-animation actions for Bank 0. */
#define ANIM_TICK_RUNNING          0x00u
#define ANIM_TICK_DONE             0x01u
#define ANIM_TICK_PLAY_GAME_OVER   0x02u
#define ANIM_TICK_PLAY_EXIT_DOOR   0x04u
#define ANIM_TICK_NEED_ROOM_REDRAW 0x08u

/* Shared dungeon view VRAM/tile-anim state (defined in dungeon_view.c WRAM). */
extern uint8_t  g_monster_vram_base[28];
extern uint8_t  g_tile_anim_d700[256];
extern uint8_t  g_tile_anim_d800[64];
extern uint8_t  g_tile_anim_mode;
extern uint16_t g_tile_anim_last_vbl;
extern uint8_t  g_tile_anim_c259;
extern uint8_t  g_tile_anim_c25c;
extern uint8_t  g_tile_anim_c25d;
extern uint8_t  g_dungeon_anim_tick;
extern uint8_t  g_monster_anim_tick;
extern uint16_t g_sprite_last_vbl;

/* Exported animation-active flag & combat event queue in WRAM. */
#define ANIM_MAX_EVENTS 8u
extern uint8_t         g_anim_active;
extern CombatAnimEvent g_anim_ev_buf[ANIM_MAX_EVENTS];
extern uint8_t         g_anim_ev_cnt;

/* Exact ASM $C015/$C016/$C017 VBlank palette shadow registers (zero mid-frame tearing) */
extern volatile uint8_t g_vbl_pal_dirty;
extern volatile uint8_t g_vbl_bgp;
extern volatile uint8_t g_vbl_obp0;
extern volatile uint8_t g_vbl_obp1;
void gb_vbl_sync_palettes(void);

/* Bank-0 helpers exposed by dungeon_view.c for Bank 16 anim_gb.c. */
void dv_vram_draw_cell(const GameModel *m, uint8_t r, uint8_t c);
void dv_prepare_dungeon_for_anim(
    const GameModel *m,
    uint8_t pre_room,
    uint8_t pre_hp,
    uint8_t pre_poison,
    uint8_t pre_progress
);

/* Bank-0 combat telemetry hook passed to Bank 9 combat_monsters.c trampolines. */
void gb_anim_record_combat_event(const CombatAnimEvent *ev, void *ctx);

/* Bank-16 entrypoints (always invoke via Bank-0 wrappers in dungeon_view.c!). */
void    anim_step_room_tile_anim_once(void);
void    anim_step_room_tile_animations(void);
void    anim_dungeon_update_sprites(const GameModel *m);
void    anim_begin_step(const GameModel *m);
uint8_t anim_try_start(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              prev_run_outcome
);
uint8_t anim_tick(const GameModel *m);

/* Bank-0 trampolines in dungeon_view.c for main.c. */
void    gb_anim_begin_step(const GameModel *m);
uint8_t gb_anim_try_start(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              prev_run_outcome
);
uint8_t gb_anim_tick(const GameModel *m);
void    gb_anim_reset(void);

#endif /* CAVE_NOIRE_ANIM_GB_H */
