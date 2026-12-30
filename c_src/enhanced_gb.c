/*
 * Cave Noire — Minimal Bank-0 Trampoline & 60 Hz VBlank Watcher (c_src/enhanced_gb.c)
 *
 * All enhanced graphics, tilemap updates, and AUTO AI selection logic live in
 * ROM Bank 22 (`enhanced_b22.c` + `gen/assets_enhanced.c`) to keep Bank 0 lean.
 */

#ifdef CAVE_NOIRE_ENHANCED

#include <gb/gb.h>
#include <stdint.h>
#include "enhanced_gb.h"
#include "gen/assets_enhanced.h"

extern GameModel g_game;
extern void      enh_b22_apply_overlay(uint8_t op, uint16_t map_base);
extern uint8_t   enh_b22_choose_auto_input(const CnGame *g, const GameModel *m);

volatile uint16_t g_enh_idle_frames;
volatile uint8_t  g_enh_idle_ready;
volatile uint8_t  g_enh_ai_active;
uint8_t           g_enh_ai_quest_picked;

static void enh_call_overlay(uint8_t op, uint16_t map_base) {
    uint8_t saved = CURRENT_BANK;
    SWITCH_ROM(ENH_ASSET_BANK);
    enh_b22_apply_overlay(op, map_base);
    SWITCH_ROM(saved);
}

void enh_apply_title_banner(uint16_t map_base) { enh_call_overlay(0u, map_base); }
void enh_apply_guild_overlay(void)             { enh_call_overlay(1u, 0u); }
void enh_apply_pause_overlay(void)             { enh_call_overlay(2u, 0u); }

void enh_reset_quest_pick(void) {
    g_enh_ai_quest_picked = 0u;
}

/* Exact 60 Hz VBlank ISR: catches ANY user button press immediately (even during
 * multi-frame AI BFS or transitions) and counts exact 15-second (900 VBlank) idle time.
 */
void enh_vbl_isr(void) {
    if (joypad() != 0u || g_game.ui.auto_enabled == 0u) {
        g_enh_idle_frames = 0u;
        g_enh_idle_ready  = 0u;
        g_enh_ai_active   = 0u;
        return;
    }
    if (g_enh_idle_frames < ENH_AUTO_IDLE_FRAMES) {
        g_enh_idle_frames++;
    }
    if (g_enh_idle_frames >= ENH_AUTO_IDLE_FRAMES) {
        g_enh_idle_ready = 1u;
    }
}

uint8_t enh_choose_auto_input(const CnGame *g, const GameModel *m) {
    uint8_t saved = CURRENT_BANK;
    uint8_t act;
    SWITCH_ROM(ENH_ASSET_BANK);
    act = enh_b22_choose_auto_input(g, m);
    SWITCH_ROM(saved);
    /* Cancel in-flight AI decision immediately if the player touched a button mid-BFS */
    if (g_enh_idle_ready == 0u) {
        g_enh_ai_active = 0u;
        return INPUT_NONE;
    }
    return act;
}

#endif /* CAVE_NOIRE_ENHANCED */
