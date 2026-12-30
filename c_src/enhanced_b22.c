/*
 * Cave Noire — Enhanced-Mode ROM Bank 22 Implementation (c_src/enhanced_b22.c)
 *
 * Compiled into ROM Bank 22 (-Wf-bo22) alongside `gen/assets_enhanced.o`,
 * keeping ROM Bank 0 comfortably under budget (<16 KB) with ZERO overflow.
 */

#ifdef CAVE_NOIRE_ENHANCED

#include <gb/gb.h>
#include <stdint.h>
#include "enhanced_gb.h"
#include "gen/assets_enhanced.h"

extern void    gb_autoplay_init(uint8_t target_quest, uint8_t target_level);
extern uint8_t gb_autoplay_choose_input(const CnGame *g);

static const uint8_t ENH_TITLE_MAP[8] = {
    0x52u, 0x53u, 0x54u, 0x55u, 0x56u, 0x57u, 0x58u, 0x59u
};

static const uint8_t ENH_GUILD_ROW2[4] = { 0x58u, 0x59u, 0x5Au, 0x5Bu }; /* Quest top */
static const uint8_t ENH_GUILD_ROW3[4] = { 0x5Cu, 0x5Du, 0x5Eu, 0x5Fu }; /* Quest bot */
static const uint8_t ENH_GUILD_ROW4[4] = { 0x60u, 0x61u, 0x62u, 0x63u }; /* Config top */
static const uint8_t ENH_GUILD_ROW5[4] = { 0x64u, 0x65u, 0x66u, 0x67u }; /* Config bot */
static const uint8_t ENH_GUILD_ROW6[4] = { 0xA0u, 0xA1u, 0xA2u, 0x00u }; /* Auto top */
static const uint8_t ENH_GUILD_ROW7[4] = { 0xA3u, 0xA4u, 0xA5u, 0x00u }; /* Auto bot */

static const uint8_t ENH_PAUSE_AUTO_TOP[4] = { 0xA0u, 0xA1u, 0xA2u, 0xA3u };
static const uint8_t ENH_PAUSE_AUTO_BOT[4] = { 0xA4u, 0xA5u, 0xA6u, 0xA7u };
static const uint8_t ENH_PAUSE_BLANK4[4]   = { 0x00u, 0x00u, 0x00u, 0x00u };
static const uint8_t ENH_PAUSE_QUIT_TOP[4] = { 0x12u, 0x13u, 0x14u, 0x11u };
static const uint8_t ENH_PAUSE_QUIT_BOT[4] = { 0x17u, 0x18u, 0x19u, 0x16u };

static uint8_t g_enh_pick_salt;

void enh_b22_apply_overlay(uint8_t op, uint16_t map_base) {
    if (op == 0u) {
        vmemcpy((void *)(0x9000u + (0x52u << 4)), ENH_GFX_TITLE_ENHANCED, ENH_GFX_TITLE_ENHANCED_BYTES);
        vmemcpy((void *)(map_base + 0x0126u), ENH_TITLE_MAP, sizeof(ENH_TITLE_MAP));
    } else if (op == 1u) {
        vmemcpy((void *)0x8A00u, ENH_GFX_GUILD_AUTO_LABEL, ENH_GFX_GUILD_AUTO_LABEL_BYTES);
        vmemcpy((void *)0x8200u, ENH_GFX_GUILD_STATE_ON, ENH_GFX_GUILD_STATE_ON_BYTES);
        vmemcpy((void *)0x8240u, ENH_GFX_GUILD_STATE_OFF, ENH_GFX_GUILD_STATE_OFF_BYTES);
        vmemcpy((void *)0x9845u, ENH_GUILD_ROW2, 4u);
        vmemcpy((void *)0x9865u, ENH_GUILD_ROW3, 4u);
        vmemcpy((void *)0x9885u, ENH_GUILD_ROW4, 4u);
        vmemcpy((void *)0x98A5u, ENH_GUILD_ROW5, 4u);
        vmemcpy((void *)0x98C5u, ENH_GUILD_ROW6, 4u);
        vmemcpy((void *)0x98E5u, ENH_GUILD_ROW7, 4u);
    } else {
        vmemcpy((void *)0x8A00u, ENH_GFX_PAUSE_AUTO_LABEL, ENH_GFX_PAUSE_AUTO_LABEL_BYTES);
        vmemcpy((void *)0x9988u, ENH_PAUSE_AUTO_TOP, 4u);
        vmemcpy((void *)0x99A8u, ENH_PAUSE_AUTO_BOT, 4u);
        vmemcpy((void *)0x99C8u, ENH_PAUSE_BLANK4,   4u);
        vmemcpy((void *)0x99E8u, ENH_PAUSE_QUIT_TOP, 4u);
        vmemcpy((void *)0x9A08u, ENH_PAUSE_QUIT_BOT, 4u);
    }
}

uint8_t enh_b22_choose_auto_input(const CnGame *g, const GameModel *m) {
    g_enh_ai_active = 1u;

    if (m->scene == SCENE_GUILD && g_enh_ai_quest_picked == 0u) {
        uint8_t entropy = (uint8_t)(
            (uint8_t)m->rng_state ^
            (uint8_t)(m->rng_state >> 8) ^
            (uint8_t)sys_time ^
            DIV_REG ^
            g_enh_pick_salt
        );
        uint8_t q = (uint8_t)((entropy & 3u) + 1u);
        uint8_t max_lvl = m->quest.unlocked_level[q - 1u];
        g_enh_pick_salt = (uint8_t)(g_enh_pick_salt + 37u);
        if (max_lvl < 1u) {
            max_lvl = 1u;
        }
        if (max_lvl > MODEL_MAX_LEVEL) {
            max_lvl = MODEL_MAX_LEVEL;
        }
        gb_autoplay_init(q, max_lvl);
        g_enh_ai_quest_picked = 1u;
    } else if (m->scene == SCENE_DUNGEON && g_enh_ai_quest_picked == 0u) {
        uint8_t q = (m->quest.quest_type >= QUEST_MONSTER && m->quest.quest_type <= QUEST_FAIRY)
            ? m->quest.quest_type : QUEST_MONSTER;
        uint8_t lvl = (m->quest.quest_level >= 1u && m->quest.quest_level <= MODEL_MAX_LEVEL)
            ? m->quest.quest_level : 1u;
        gb_autoplay_init(q, lvl);
        g_enh_ai_quest_picked = 1u;
    }

    if (m->scene == SCENE_DUNGEON) {
        if (m->combat.substate == SUBSTATE_PAUSE_MENU) {
            return (m->combat.item_menu_action == PAUSE_OPT_RETIRE) ? INPUT_UP : INPUT_B;
        }
        if (m->combat.substate == SUBSTATE_PAUSE_STATUS ||
            m->combat.substate == SUBSTATE_PAUSE_MAP) {
            return INPUT_B;
        }
    }

    return gb_autoplay_choose_input(g);
}

#endif /* CAVE_NOIRE_ENHANCED */
