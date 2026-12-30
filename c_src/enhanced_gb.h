/*
 * Cave Noire — Enhanced-Mode Only Runtime & Bank-22 Asset Helpers (c_src/enhanced_gb.h)
 *
 * Compiled and linked ONLY when CAVE_NOIRE_ENHANCED is defined (`make enhanced`).
 * Non-enhanced parity builds NEVER include or link this module.
 */

#ifndef CAVE_NOIRE_ENHANCED_GB_H
#define CAVE_NOIRE_ENHANCED_GB_H

#ifdef CAVE_NOIRE_ENHANCED

#include <stdint.h>
#include "game_model.h"
#include "cn_core.h"

/* 15 seconds of player inactivity at 60 Hz Game Boy VBlank cadence */
#define ENH_AUTO_IDLE_FRAMES 900u

/* Exported enhanced AUTO runtime telemetry (visible via cave_noire_c_enhanced.noi) */
extern volatile uint16_t g_enh_idle_frames;
extern volatile uint8_t  g_enh_idle_ready;
extern volatile uint8_t  g_enh_ai_active;
extern uint8_t           g_enh_ai_quest_picked;

/* Bank-22 enhanced-only asset overlays (safe to call from any ROM bank) */
void enh_apply_title_banner(uint16_t map_base);
void enh_apply_guild_overlay(void);
void enh_apply_pause_overlay(void);

/* 60 Hz VBlank ISR watcher + automatic AI takeover controller */
void    enh_vbl_isr(void);
void    enh_reset_quest_pick(void);
uint8_t enh_choose_auto_input(const CnGame *g, const GameModel *m);

#endif /* CAVE_NOIRE_ENHANCED */

#endif /* CAVE_NOIRE_ENHANCED_GB_H */
