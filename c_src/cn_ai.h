/*
 * Cave Noire — Portable C99 Autoplay AI Engine (c_src/cn_ai.h)
 *
 * Pure platform-independent C99 AI player consuming ONLY the public read-only
 * `cn_view_*()` snapshot APIs from `cn_core.h` and returning legitimate
 * `INPUT_*` joypad bitmasks.
 *
 * Guarantees & Contracts:
 *   - Pure C99 (-std=c99 -Wall -Wextra -Werror)
 *   - ZERO GBDK / hardware / OS / stdio / heap dependencies
 *   - ZERO mutable static/global state (all state lives in caller-owned `CnAiState`)
 *   - ZERO direct `GameModel` internal field access (uses ONLY `cn_view_*()`)
 *   - Lean RAM footprint (`sizeof(CnAiState) <= 128` bytes) suitable for Game Boy WRAM
 *   - Compiles into ROM Bank 1 (`-Wf-bo1`) for the optional `make autoplay` ROM build
 */

#ifndef CAVE_NOIRE_CN_AI_H
#define CAVE_NOIRE_CN_AI_H

#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
#include "cn_core.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Optional Bank-0 view trampoline table for banked targets (e.g. GBDK-2020
 * calling Bank 13 `cn_view_*()` from Bank 1 `cn_ai.o`). Pass NULL on native
 * or flat-memory builds to invoke `cn_view_*()` directly.
 */
typedef struct {
    CnStatus (*view_session)(const CnGame *g, CnSessionView *out);
    CnStatus (*view_player)(const CnGame *g, CnPlayerView *out);
    CnStatus (*view_quest)(const CnGame *g, CnQuestView *out);
    CnStatus (*view_inventory)(const CnGame *g, CnInventoryView *out);
    CnStatus (*view_ui)(const CnGame *g, CnUiView *out);
    CnStatus (*view_dungeon)(const CnGame *g, CnDungeonView *out);
    CnStatus (*view_room)(const CnGame *g, uint8_t room_id, CnRoomView *out);
    uint8_t  (*view_monsters)(const CnGame *g, uint8_t room_filter, CnMonsterView *out_buf, uint8_t max_count);
} CnAiViewOps;

/* Caller-owned AI tactical state (strictly <= 128 bytes for GB WRAM budget). */
typedef struct {
    uint8_t  target_quest;      /* Desired QuestKind (1..4) */
    uint8_t  target_level;      /* Desired quest level (1..10) */
    uint8_t  pending_mode;      /* 0=none, 1=use, 2=drop */
    uint8_t  pending_slot;      /* 0..7 inventory slot for pending_mode */
    uint8_t  pending_aim_r;     /* Target row for AIM_CURSOR (Fire/Faigaa) */
    uint8_t  pending_aim_c;     /* Target col for AIM_CURSOR */
    uint8_t  pending_has_aim;   /* 1 if pending_aim_{r,c} is valid */
    uint8_t  pending_drop_step; /* 1 if stepping to plain floor to drop spare item */
    uint8_t  last_floor;        /* Track floor changes to reset per-floor state */
    uint8_t  last_quest;        /* Track quest changes */
    uint8_t  last_room;         /* Track active room changes */
    uint8_t  last_progress;     /* Track quest progress changes */
    uint8_t  stall_steps;       /* Consecutive dungeon turns without progress */
    uint8_t  secret_dir_active; /* Direction 0..3 currently probing secret wall (0xFF=none) */
    uint16_t secret_tried_mask; /* Bitmask of candidate wall indices already bumped */
    uint8_t  room_visits[DUNGEON_MAX_ROOMS]; /* Per-room visit counter on current floor */
    uint8_t  cell_visits[DUNGEON_ROOM_ROWS * DUNGEON_ROOM_COLS]; /* Active-room cell visits */
} CnAiState;

/* Compile-time WRAM budget guard: keep CnAiState compact (<= 128 bytes). */
typedef char cn_ai_assert_state_size[(sizeof(CnAiState) <= 128u) ? 1 : -1];

/* Initialize AI state targeting `(target_quest, target_level)` (clamped to 1..4, 1..10). */
void cn_ai_init(CnAiState *ai, uint8_t target_quest, uint8_t target_level);

/* Update target quest and level without clearing unrelated fields. */
void cn_ai_set_target(CnAiState *ai, uint8_t target_quest, uint8_t target_level);

/* Choose one legitimate `INPUT_*` bitmask by reading `g` strictly through
 * public `cn_view_*()` snapshot APIs (direct calls, for native/flat targets).
 */
uint8_t cn_ai_choose_input(CnAiState *ai, const CnGame *g);

/* Same as `cn_ai_choose_input`, using caller-provided `CnAiViewOps` trampolines
 * when non-NULL (for banked ROM targets such as Game Boy Bank 1 -> Bank 13).
 */
uint8_t cn_ai_choose_input_ex(CnAiState *ai, const CnGame *g, const CnAiViewOps *views);

#ifdef __cplusplus
}
#endif

#endif /* CAVE_NOIRE_CN_AI_H */
