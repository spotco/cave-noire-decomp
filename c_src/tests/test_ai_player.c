/*
 * Cave Noire — Native C99 Portable AI Player Matrix & Verification Suite
 * (c_src/tests/test_ai_player.c)
 *
 * Verifies `c_src/cn_ai.{h,c}` natively under host GCC/Clang and ASan+UBSan:
 *   1. Contract guards: `sizeof(CnAiState) <= 128`, null-safety, legitimate
 *      `INPUT_*` outputs only, read-only behavior (zero mutation of CnGame).
 *   2. Deterministic repeatability: identical seed/quest/level produces byte-
 *      for-byte identical action streams, turn counts, outcomes, and final RNG.
 *   3. Multi-instance isolation: two interleaved AI+game instances match solo runs.
 *   4. Reproducible 64-game matrix: ALL 4 quests (Q1-Q4) x 4 difficulty levels
 *      (L1, L2, L3, L4) x 4 seeds = 64 full end-to-end cold-boot games (menus +
 *      multi-floor dungeon play), measuring exact clear rates, step counts, and
 *      throughput (decisions/sec).
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <time.h>

#include "cn_core.h"
#include "cn_ai.h"

static int g_pass = 0;
static int g_fail = 0;

static void check_true(const char *name, bool cond) {
    if (cond) {
        g_pass++;
    } else {
        g_fail++;
        fprintf(stderr, "  FAIL [AI] %s\n", name);
    }
}

static bool load_rom_file(const char *path, uint8_t **out_buf, size_t *out_sz) {
    FILE *fp = fopen(path, "rb");
    long sz;
    uint8_t *buf;
    if (!fp) return false;
    if (fseek(fp, 0, SEEK_END) != 0) { fclose(fp); return false; }
    sz = ftell(fp);
    if (sz <= 0 || fseek(fp, 0, SEEK_SET) != 0) { fclose(fp); return false; }
    buf = (uint8_t *)malloc((size_t)sz);
    if (!buf) { fclose(fp); return false; }
    if (fread(buf, 1, (size_t)sz, fp) != (size_t)sz) {
        free(buf);
        fclose(fp);
        return false;
    }
    fclose(fp);
    *out_buf = buf;
    *out_sz  = (size_t)sz;
    return true;
}

static void build_unlocked_sram(uint8_t buf[SRAM_SAVE_SIZE], uint8_t unlocked_lvl) {
    uint8_t i;
    memset(buf, 0, SRAM_SAVE_SIZE);
    buf[0x000] = 0x01u;
    buf[0x001] = 0u;
    for (i = 0u; i < 4u; i++) {
        buf[0x002u + i] = unlocked_lvl;
    }
    buf[0x006] = 0x01u;
    buf[0x007] = 0x01u;
    buf[0x008] = 0x01u;
    for (i = 0u; i < MODEL_NAME_LEN; i++) {
        buf[0x010u + i * 2u]      = 0x0Au;
        buf[0x010u + i * 2u + 1u] = 0x03u;
    }
}

typedef struct {
    uint8_t  outcome; /* RUN_CLEARED, RUN_GAME_OVER, RUN_ACTIVE (step limit) */
    uint16_t decisions;
    uint16_t turns;
    uint8_t  max_floor;
    uint8_t  final_progress;
    uint8_t  target;
    uint16_t final_rng;
    uint32_t action_hash;
} AiRunResult;

static AiRunResult run_ai_game(
    const CnGameData *data,
    uint8_t quest_type,
    uint8_t quest_level,
    uint16_t seed,
    uint16_t max_decisions
) {
    CnNativeInstance inst;
    CnMemSaveBacking backing;
    CnSaveStore store;
    uint8_t sram[SRAM_SAVE_SIZE];
    CnAiState ai;
    CnSessionView sv;
    CnQuestView qv;
    CnStepResult res;
    AiRunResult out;
    uint16_t step;

    memset(&out, 0, sizeof(out));
    build_unlocked_sram(sram, (quest_level > 1u) ? quest_level : 1u);
    cn_save_store_memory_init(&backing, sram, &store);
    (void)cn_native_init(&inst, data, &store, seed, NULL);
    cn_ai_init(&ai, quest_type, quest_level);

    out.action_hash = 2166136261u;
    for (step = 0u; step < max_decisions; step++) {
        uint8_t inp = cn_ai_choose_input(&ai, &inst.game);
        /* Verify only legitimate single-button or NONE inputs */
        if ((inp & (uint8_t)(~(INPUT_RIGHT | INPUT_LEFT | INPUT_UP | INPUT_DOWN |
                               INPUT_A | INPUT_B | INPUT_SELECT | INPUT_START))) != 0u) {
            g_fail++;
            fprintf(stderr, "  FAIL [AI] invalid input bitmask 0x%02X\n", (unsigned)inp);
            break;
        }
        out.action_hash = (out.action_hash ^ (uint32_t)inp) * 16777619u;
        out.decisions++;

        (void)cn_game_step(&inst.game, inp, NULL, &res);
        (void)cn_view_session(&inst.game, &sv);
        if (sv.scene == SCENE_DUNGEON) {
            if (sv.current_floor > out.max_floor) {
                out.max_floor = sv.current_floor;
            }
            if (sv.run_outcome != RUN_ACTIVE) {
                out.outcome = sv.run_outcome;
                break;
            }
        }
    }

    (void)cn_view_session(&inst.game, &sv);
    (void)cn_view_quest(&inst.game, &qv);
    out.turns          = sv.turn_count;
    out.final_progress = qv.quest_progress;
    out.target         = qv.quest_target;
    out.final_rng      = sv.rng_state;
    return out;
}

int main(int argc, char **argv) {
    const char *rom_path = (argc > 1) ? argv[1] : "../src/game.gb";
    uint8_t *rom_buf = NULL;
    size_t rom_sz = 0u;
    CnGameData data;
    static const uint16_t SEEDS[4] = { 0x1991u, 0x0105u, 0x0421u, 0x0777u };
    uint8_t q, lvl, s_idx;
    uint32_t total_decisions = 0u;
    uint32_t total_cleared = 0u;
    uint32_t total_gameover = 0u;
    uint32_t total_limit = 0u;
    uint32_t cleared_by_q[4] = { 0u, 0u, 0u, 0u };
    uint32_t cleared_by_l[4] = { 0u, 0u, 0u, 0u };
    clock_t t0, t1;

    if (!load_rom_file(rom_path, &rom_buf, &rom_sz)) {
        fprintf(stderr, "ERROR: Failed to load ROM: %s\n", rom_path);
        return 1;
    }
    if (cn_data_init_rom_buffer(&data, rom_buf, (uint32_t)rom_sz) != CN_OK) {
        fprintf(stderr, "ERROR: cn_data_init_rom_buffer failed\n");
        free(rom_buf);
        return 1;
    }

    /* 1. Contract, Null-Safety & Zero-Byte Mutation Proof */
    check_true("ai_state_size_le_128", sizeof(CnAiState) <= 128u);
    check_true("ai_null_guards", cn_ai_choose_input(NULL, NULL) == INPUT_NONE);
    {
        CnNativeInstance ro_inst, ro_snap;
        CnAiState ro_ai;
        uint8_t inp_menu, inp_dung;

        (void)cn_native_init(&ro_inst, &data, NULL, 0x1991u, NULL);
        cn_ai_init(&ro_ai, QUEST_MONSTER, 1u);
        memcpy(&ro_snap, &ro_inst, sizeof(ro_inst));
        inp_menu = cn_ai_choose_input(&ro_ai, &ro_inst.game);
        check_true("ai_readonly_menu_zero_mutation", memcmp(&ro_snap, &ro_inst, sizeof(ro_inst)) == 0);
        check_true("ai_readonly_menu_legit_input", inp_menu == INPUT_START);

        (void)cn_game_enter_dungeon_floor(&ro_inst.game, QUEST_MONSTER, 1u, 1u, 0x1991u, NULL);
        memcpy(&ro_snap, &ro_inst, sizeof(ro_inst));
        inp_dung = cn_ai_choose_input(&ro_ai, &ro_inst.game);
        check_true("ai_readonly_dungeon_zero_mutation", memcmp(&ro_snap, &ro_inst, sizeof(ro_inst)) == 0);
        check_true("ai_readonly_dungeon_legit_input",
                   (inp_dung & (uint8_t)(~(INPUT_RIGHT | INPUT_LEFT | INPUT_UP | INPUT_DOWN |
                                           INPUT_A | INPUT_B | INPUT_SELECT | INPUT_START))) == 0u);
    }

    /* 2. Deterministic Repeatability & Interleaved Two-Instance Isolation */
    for (q = 1u; q <= 4u; q++) {
        AiRunResult r1 = run_ai_game(&data, q, 1u, 0x1991u, 1200u);
        AiRunResult r2 = run_ai_game(&data, q, 1u, 0x1991u, 1200u);
        check_true("ai_deterministic_outcome", r1.outcome == r2.outcome);
        check_true("ai_deterministic_decisions", r1.decisions == r2.decisions);
        check_true("ai_deterministic_hash", r1.action_hash == r2.action_hash);
        check_true("ai_deterministic_rng", r1.final_rng == r2.final_rng);
        check_true("ai_l1_reaches_dungeon", r1.max_floor >= 1u);
    }
    {
        /* Interleave two independent (CnNativeInstance + CnAiState) runs step-for-step
         * and verify exact identity against running each solo!
         */
        AiRunResult solo_a = run_ai_game(&data, QUEST_MONSTER, 1u, 0x1991u, 1200u);
        AiRunResult solo_b = run_ai_game(&data, QUEST_ORB,     1u, 0x0421u, 1200u);
        CnNativeInstance inst_a, inst_b;
        CnMemSaveBacking bk_a, bk_b;
        CnSaveStore st_a, st_b;
        uint8_t sram_a[SRAM_SAVE_SIZE], sram_b[SRAM_SAVE_SIZE];
        CnAiState ai_a, ai_b;
        CnSessionView sv_a, sv_b;
        uint32_t hash_a = 2166136261u, hash_b = 2166136261u;
        uint16_t dec_a = 0u, dec_b = 0u, step;
        bool done_a = false, done_b = false;

        build_unlocked_sram(sram_a, 1u);
        build_unlocked_sram(sram_b, 1u);
        cn_save_store_memory_init(&bk_a, sram_a, &st_a);
        cn_save_store_memory_init(&bk_b, sram_b, &st_b);
        (void)cn_native_init(&inst_a, &data, &st_a, 0x1991u, NULL);
        (void)cn_native_init(&inst_b, &data, &st_b, 0x0421u, NULL);
        cn_ai_init(&ai_a, QUEST_MONSTER, 1u);
        cn_ai_init(&ai_b, QUEST_ORB,     1u);

        for (step = 0u; step < 1200u && (!done_a || !done_b); step++) {
            if (!done_a) {
                uint8_t inp = cn_ai_choose_input(&ai_a, &inst_a.game);
                hash_a = (hash_a ^ (uint32_t)inp) * 16777619u;
                dec_a++;
                (void)cn_game_step(&inst_a.game, inp, NULL, NULL);
                (void)cn_view_session(&inst_a.game, &sv_a);
                if (sv_a.scene == SCENE_DUNGEON && sv_a.run_outcome != RUN_ACTIVE) done_a = true;
            }
            if (!done_b) {
                uint8_t inp = cn_ai_choose_input(&ai_b, &inst_b.game);
                hash_b = (hash_b ^ (uint32_t)inp) * 16777619u;
                dec_b++;
                (void)cn_game_step(&inst_b.game, inp, NULL, NULL);
                (void)cn_view_session(&inst_b.game, &sv_b);
                if (sv_b.scene == SCENE_DUNGEON && sv_b.run_outcome != RUN_ACTIVE) done_b = true;
            }
        }
        (void)cn_view_session(&inst_a.game, &sv_a);
        (void)cn_view_session(&inst_b.game, &sv_b);
        check_true("ai_interleaved_a_eq_solo",
                   sv_a.run_outcome == solo_a.outcome && dec_a == solo_a.decisions &&
                   hash_a == solo_a.action_hash && sv_a.rng_state == solo_a.final_rng);
        check_true("ai_interleaved_b_eq_solo",
                   sv_b.run_outcome == solo_b.outcome && dec_b == solo_b.decisions &&
                   hash_b == solo_b.action_hash && sv_b.rng_state == solo_b.final_rng);
    }

    /* 3. Full 64-Game Matrix: 4 Quests x 4 Levels (L1..L4) x 4 Seeds */
    t0 = clock();
    for (q = 1u; q <= 4u; q++) {
        for (lvl = 1u; lvl <= 4u; lvl++) {
            for (s_idx = 0u; s_idx < 4u; s_idx++) {
                AiRunResult r = run_ai_game(&data, q, lvl, SEEDS[s_idx], 1600u);
                total_decisions += r.decisions;
                if (r.outcome == RUN_CLEARED) {
                    total_cleared++;
                    cleared_by_q[q - 1u]++;
                    cleared_by_l[lvl - 1u]++;
                } else if (r.outcome == RUN_GAME_OVER) {
                    total_gameover++;
                } else {
                    total_limit++;
                }
                check_true("matrix_entered_dungeon", r.max_floor >= 1u);
            }
        }
    }
    t1 = clock();

    /* Regression thresholds: every quest clears >=1, L1 >= 14/16 (87.5%), overall >= 28/64 */
    for (q = 0u; q < 4u; q++) {
        check_true("every_quest_clears_at_least_once", cleared_by_q[q] >= 1u);
    }
    check_true("l1_clear_rate_regression_guard", cleared_by_l[0] >= 14u);
    check_true("overall_clear_rate_regression_guard", total_cleared >= 28u);

    {
        double elapsed_s = (t1 > t0) ? ((double)(t1 - t0) / (double)CLOCKS_PER_SEC) : 0.001;
        double dps = (double)total_decisions / (elapsed_s > 0.0001 ? elapsed_s : 0.0001);
        printf("  AI Matrix (64 games = 4Q x L1-L4 x 4 seeds): cleared=%u/64 (%.1f%%), "
               "game_over=%u, limit=%u, decisions=%u in %.3fs (%.0f dec/s)\n",
               (unsigned)total_cleared, (100.0 * (double)total_cleared) / 64.0,
               (unsigned)total_gameover, (unsigned)total_limit,
               (unsigned)total_decisions, elapsed_s, dps);
        printf("  By Quest: Q1=%u/16 Q2=%u/16 Q3=%u/16 Q4=%u/16 | "
               "By Level: L1=%u/16 L2=%u/16 L3=%u/16 L4=%u/16 | sizeof(CnAiState)=%uB\n",
               (unsigned)cleared_by_q[0], (unsigned)cleared_by_q[1],
               (unsigned)cleared_by_q[2], (unsigned)cleared_by_q[3],
               (unsigned)cleared_by_l[0], (unsigned)cleared_by_l[1],
               (unsigned)cleared_by_l[2], (unsigned)cleared_by_l[3],
               (unsigned)sizeof(CnAiState));
        printf("[native_c_ai_player] passed=%d, failed=%d (games=64, cleared=%u, sizeof(CnAiState)=%uB)\n",
               g_pass, g_fail, (unsigned)total_cleared, (unsigned)sizeof(CnAiState));
    }

    free(rom_buf);
    return (g_fail == 0) ? 0 : 1;
}
