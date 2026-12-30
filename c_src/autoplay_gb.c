/*
 * Cave Noire — Game Boy Autoplay Bank-0 Trampolines (c_src/autoplay_gb.c)
 *
 * Compiled and linked ONLY for the optional `make autoplay` target
 * (`c_src/cave_noire_c_autoplay.gb`, `-DCN_ENABLE_AUTOPLAY=1`).
 * Never linked into default release `cave_noire_c.gb` or `cave_noire_c_deterministic.gb`!
 *
 * Bridges Bank 1 (`cn_ai.o`, `-Wf-bo1`) to Bank 13 (`cn_core.o`, `cn_view_*()`)
 * cleanly through a compact Bank-0 dispatcher to preserve comfortable Bank 0 headroom.
 */

#if defined(CN_ENABLE_AUTOPLAY) || defined(CAVE_NOIRE_ENHANCED)

#include <gb/gb.h>
#include <stdint.h>
#include "cn_core.h"
#include "cn_ai.h"
#include "dungeon_view.h"

#define CODE_BANK_AI 1u

/* Exported autoplay telemetry (visible via cave_noire_c_autoplay.noi in PyBoy).
 * Zero-initialized by GBDK crt0 at boot.
 */
CnAiState g_ai_state;
uint8_t   g_ai_enabled;
uint16_t  g_ai_decisions;
uint8_t   g_ai_last_vbl_frames;
uint8_t   g_ai_max_vbl_frames;
uint16_t  g_ai_total_vbl_frames;

/* Compact shared Bank 1 -> Bank 13 -> Bank 1 dispatcher for 2-arg views. */
static CnStatus call_view_b13(uint8_t kind, const CnGame *g, void *out) {
    CnStatus st = CN_ERR_INVALID_ARG;
    SWITCH_ROM(CODE_BANK_CONTRACT);
    switch (kind) {
        case 0u: st = cn_view_session(g, (CnSessionView *)out); break;
        case 1u: st = cn_view_player(g, (CnPlayerView *)out); break;
        case 2u: st = cn_view_quest(g, (CnQuestView *)out); break;
        case 3u: st = cn_view_inventory(g, (CnInventoryView *)out); break;
        case 4u: st = cn_view_ui(g, (CnUiView *)out); break;
        case 5u: st = cn_view_dungeon(g, (CnDungeonView *)out); break;
        default: break;
    }
    SWITCH_ROM(CODE_BANK_AI);
    return st;
}

static CnStatus tramp_view_session(const CnGame *g, CnSessionView *out)     { return call_view_b13(0u, g, out); }
static CnStatus tramp_view_player(const CnGame *g, CnPlayerView *out)       { return call_view_b13(1u, g, out); }
static CnStatus tramp_view_quest(const CnGame *g, CnQuestView *out)         { return call_view_b13(2u, g, out); }
static CnStatus tramp_view_inventory(const CnGame *g, CnInventoryView *out) { return call_view_b13(3u, g, out); }
static CnStatus tramp_view_ui(const CnGame *g, CnUiView *out)               { return call_view_b13(4u, g, out); }
static CnStatus tramp_view_dungeon(const CnGame *g, CnDungeonView *out)     { return call_view_b13(5u, g, out); }

static CnStatus tramp_view_room(const CnGame *g, uint8_t room_id, CnRoomView *out) {
    CnStatus st;
    SWITCH_ROM(CODE_BANK_CONTRACT);
    st = cn_view_room(g, room_id, out);
    SWITCH_ROM(CODE_BANK_AI);
    return st;
}

static uint8_t tramp_view_monsters(
    const CnGame *g, uint8_t room_filter, CnMonsterView *out_buf, uint8_t max_count
) {
    uint8_t cnt;
    SWITCH_ROM(CODE_BANK_CONTRACT);
    cnt = cn_view_monsters(g, room_filter, out_buf, max_count);
    SWITCH_ROM(CODE_BANK_AI);
    return cnt;
}

static const CnAiViewOps GB_AI_VIEW_OPS = {
    tramp_view_session,
    tramp_view_player,
    tramp_view_quest,
    tramp_view_inventory,
    tramp_view_ui,
    tramp_view_dungeon,
    tramp_view_room,
    tramp_view_monsters
};

void gb_autoplay_init(uint8_t target_quest, uint8_t target_level) {
    uint8_t saved = CURRENT_BANK;
    g_ai_enabled = 1u;
    SWITCH_ROM(CODE_BANK_AI);
    cn_ai_init(&g_ai_state, target_quest, target_level);
    SWITCH_ROM(saved);
}

uint8_t gb_autoplay_choose_input(const CnGame *g) {
    uint8_t saved = CURRENT_BANK;
    uint8_t v0 = *(volatile const uint8_t *)&sys_time;
    uint8_t dv;
    uint8_t act;

    SWITCH_ROM(CODE_BANK_AI);
    act = cn_ai_choose_input_ex(&g_ai_state, g, &GB_AI_VIEW_OPS);
    SWITCH_ROM(saved);

    dv = (uint8_t)(*(volatile const uint8_t *)&sys_time - v0);
    g_ai_decisions++;
    g_ai_last_vbl_frames = dv;
    if (g_ai_last_vbl_frames > g_ai_max_vbl_frames) {
        g_ai_max_vbl_frames = g_ai_last_vbl_frames;
    }
    g_ai_total_vbl_frames = (uint16_t)(g_ai_total_vbl_frames + dv);
    return act;
}

#endif /* CN_ENABLE_AUTOPLAY || CAVE_NOIRE_ENHANCED */
