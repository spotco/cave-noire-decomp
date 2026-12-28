/*
 * Cave Noire — Portable Core Contract Test Suite (c_src/tests/test_portable_contract.c)
 *
 * Verifies Step 3.4.6 portable core contract guarantees under host GCC/Clang
 * and ASan/UBSan (incorporating independent Claude Opus 5.5 review feedback):
 *   1. Data interface & ROM/bank/source adapter equivalence (EN + JP ROMs),
 *      pointer-range validation & error codes
 *   2. Instance lifecycle, reentrancy guard, invalid-arg guards & interleaved-vs-solo
 *      multi-instance isolation determinism
 *   3. Input/step semantics, menu-to-dungeon auto-entry & injected floor-gen failure
 *   4. Read-only view snapshots: overlays, dark fog, monster caps & post-shutdown lifetime
 *   5. Semantic events: canonical phase order, accurate combat/counterattack & gold
 *      payloads (H1/H2/H3), 3-state overflow (stored/evicted/dropped), critical
 *      preservation, all-critical loss, and separate sink_error reporting
 *   6. 512-byte persistence: save/load/erase/counters, invalid-save non-corruption,
 *      mid-dungeon load safety, I/O error injection, Config Erase All byte-level wipe,
 *      Quest Clear unlock/counter write, and Player Death / Hole Fall events
 *   7. Trace parity: representative traces via `cn_game_step()` + `cn_view_*()` match
 *      the direct `game_turn_step()` native path (native-to-native contract parity;
 *      ASM equivalence is verified separately by 3-way `diff_engine.py` & PyBoy suites).
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdbool.h>
#include <string.h>

#include "cn_core.h"
#include "menu_logic.h"
#include "dungeon_engine.h"
#include "player_world.h"
#include "combat_monsters.h"
#include "items_sram.h"
#include "game_turn.h"

static int g_pass = 0;
static int g_fail = 0;

static void check_true(const char *name, bool cond) {
    if (cond) {
        g_pass++;
    } else {
        g_fail++;
        fprintf(stderr, "  FAIL [CONTRACT] %s\n", name);
    }
}

static void check_eq(const char *name, uint32_t actual, uint32_t expected) {
    if (actual == expected) {
        g_pass++;
    } else {
        g_fail++;
        fprintf(stderr, "  FAIL [CONTRACT] %s: actual=%" PRIu32 " (0x%" PRIX32 ") != expected=%" PRIu32 " (0x%" PRIX32 ")\n",
                name, actual, actual, expected, expected);
    }
}

typedef struct {
    uint8_t *bytes;
    size_t   size;
} LoadedRom;

static bool load_file(const char *path, LoadedRom *out) {
    FILE *fp = fopen(path, "rb");
    long sz;
    if (!fp) return false;
    if (fseek(fp, 0, SEEK_END) != 0) { fclose(fp); return false; }
    sz = ftell(fp);
    if (sz <= 0 || fseek(fp, 0, SEEK_SET) != 0) { fclose(fp); return false; }
    out->bytes = (uint8_t *)malloc((size_t)sz);
    if (!out->bytes) { fclose(fp); return false; }
    if (fread(out->bytes, 1, (size_t)sz, fp) != (size_t)sz) {
        free(out->bytes);
        fclose(fp);
        return false;
    }
    out->size = (size_t)sz;
    fclose(fp);
    return true;
}

static uint8_t custom_rom_read(uint8_t bank, uint16_t gb_addr, void *ctx) {
    const LoadedRom *rom = (const LoadedRom *)ctx;
    size_t off;
    if (gb_addr < 0x4000u || gb_addr >= 0x8000u) return 0u;
    off = (size_t)bank * 0x4000u + (size_t)(gb_addr - 0x4000u);
    return (off < rom->size) ? rom->bytes[off] : 0u;
}

/* -------------------------------------------------------------------------
 * 1. Data Interface & Adapter Equivalence (EN + JP ROMs)
 * ------------------------------------------------------------------------- */
static void test_data_adapters(const LoadedRom *rom, const LoadedRom *jp_rom) {
    CnGameData d_rom, d_banks, d_src, d_bad;
    DungeonRomSource raw_src;
    uint8_t zeros[CN_ROM_BANK_SIZE];
    uint8_t cls, tbl, roll, q, lvl, flr;

    raw_src.read_u8 = custom_rom_read;
    raw_src.ctx     = (void *)rom;

    check_eq("data_init_rom_ok", cn_data_init_rom_buffer(&d_rom, rom->bytes, (uint32_t)rom->size), CN_OK);
    check_eq("data_init_banks_ok", cn_data_init_banks(
        &d_banks,
        rom->bytes + 2u * CN_ROM_BANK_SIZE, (uint32_t)CN_ROM_BANK_SIZE,
        rom->bytes + 3u * CN_ROM_BANK_SIZE, (uint32_t)CN_ROM_BANK_SIZE), CN_OK);
    check_eq("data_init_src_ok", cn_data_init_rom_source(&d_src, &raw_src), CN_OK);
    check_true("data_rom_source_nonnull", cn_data_rom_source(&d_rom) != NULL);

    /* Direct read_u8 checked bounds */
    check_eq("data_read_u8_sentinel_lo", cn_data_read_u8(&d_rom, CN_DATA_BANK_2, 0x6D4Eu), 0xAAu);
    check_eq("data_read_u8_oob_bank", cn_data_read_u8(&d_rom, 0u, 0x4000u), 0u);
    check_eq("data_read_u8_oob_addr", cn_data_read_u8(&d_rom, CN_DATA_BANK_2, 0xC000u), 0u);

    /* Consistent error codes & negative validation */
    memset(zeros, 0, sizeof(zeros));
    check_eq("data_null_dest", cn_data_init_rom_buffer(NULL, rom->bytes, (uint32_t)rom->size), CN_ERR_INVALID_ARG);
    check_eq("data_null_rom", cn_data_init_rom_buffer(&d_bad, NULL, (uint32_t)rom->size), CN_ERR_INVALID_ARG);
    check_eq("data_null_bank", cn_data_init_banks(&d_bad, NULL, (uint32_t)CN_ROM_BANK_SIZE, zeros, (uint32_t)CN_ROM_BANK_SIZE), CN_ERR_INVALID_ARG);
    check_eq("data_too_short", cn_data_init_rom_buffer(&d_bad, rom->bytes, 0x4000u), CN_ERR_INVALID_DATA);
    check_eq("data_corrupt_banks", cn_data_init_banks(&d_bad, zeros, (uint32_t)sizeof(zeros), zeros, (uint32_t)sizeof(zeros)), CN_ERR_INVALID_DATA);
    check_true("data_corrupt_not_valid", !cn_data_validate(&d_bad));
    check_true("data_corrupt_src_null", cn_data_rom_source(&d_bad) == NULL);

    /* JP ROM validation parity (if game_jp.gb present) */
    if (jp_rom != NULL && jp_rom->bytes != NULL) {
        CnGameData d_jp;
        check_eq("data_init_jp_ok", cn_data_init_rom_buffer(&d_jp, jp_rom->bytes, (uint32_t)jp_rom->size), CN_OK);
        for (cls = 2u; cls < 28u; cls++) {
            CnMonsterClassInfo men, mjp;
            check_eq("mcls_en_jp_en", cn_data_get_monster_class(&d_rom, cls, &men), CN_OK);
            check_eq("mcls_en_jp_jp", cn_data_get_monster_class(&d_jp, cls, &mjp), CN_OK);
            check_true("mcls_en_eq_jp", memcmp(&men, &mjp, sizeof(men)) == 0);
        }
    }

    /* All 26 monster classes match identically across all 3 adapters */
    for (cls = 2u; cls < 28u; cls++) {
        CnMonsterClassInfo m1, m2, m3;
        check_eq("mcls_rom", cn_data_get_monster_class(&d_rom, cls, &m1), CN_OK);
        check_eq("mcls_banks", cn_data_get_monster_class(&d_banks, cls, &m2), CN_OK);
        check_eq("mcls_src", cn_data_get_monster_class(&d_src, cls, &m3), CN_OK);
        check_true("mcls_rom_eq_banks", memcmp(&m1, &m2, sizeof(m1)) == 0);
        check_true("mcls_rom_eq_src", memcmp(&m1, &m3, sizeof(m1)) == 0);
        check_true("mcls_hp_gt_0", m1.max_hp > 0u);
    }
    {
        CnMonsterClassInfo bad_m;
        check_eq("mcls_oob_low", cn_data_get_monster_class(&d_rom, 1u, &bad_m), CN_ERR_OUT_OF_RANGE);
        check_eq("mcls_oob_high", cn_data_get_monster_class(&d_rom, 28u, &bad_m), CN_ERR_OUT_OF_RANGE);
    }

    /* All 7 combat tables x 16 rolls match across all 3 adapters */
    for (tbl = 0u; tbl < 7u; tbl++) {
        for (roll = 0u; roll < 16u; roll++) {
            uint8_t md1, sc1, md2, sc2, md3, sc3;
            check_eq("ctbl_rom", cn_data_get_combat_entry(&d_rom, tbl, roll, &md1, &sc1), CN_OK);
            check_eq("ctbl_banks", cn_data_get_combat_entry(&d_banks, tbl, roll, &md2, &sc2), CN_OK);
            check_eq("ctbl_src", cn_data_get_combat_entry(&d_src, tbl, roll, &md3, &sc3), CN_OK);
            check_true("ctbl_match_3", md1 == md2 && sc1 == sc2 && md1 == md3 && sc1 == sc3);
        }
    }

    /* Quest item pools, max floors, dark flags (floors 1..max_floor) & quest targets match */
    for (q = 1u; q <= 4u; q++) {
        for (lvl = 1u; lvl <= 10u; lvl++) {
            uint8_t p1[DUNGEON_ITEM_POOL_SIZE], p2[DUNGEON_ITEM_POOL_SIZE];
            uint8_t mf = cn_data_max_floor(&d_rom, q, lvl);
            check_eq("pool_rom", cn_data_get_item_pool(&d_rom, q, lvl, p1), CN_OK);
            check_eq("pool_banks", cn_data_get_item_pool(&d_banks, q, lvl, p2), CN_OK);
            check_true("pool_eq", memcmp(p1, p2, sizeof(p1)) == 0);
            check_eq("max_floor_eq", mf, cn_data_max_floor(&d_banks, q, lvl));
            check_eq("max_floor_vs_engine", mf, dungeon_max_floor_for(q, lvl, cn_data_rom_source(&d_rom)));
            check_eq("target_vs_menu", cn_data_quest_target(q, lvl), quest_target_for(q, lvl));
        }
        {
            uint8_t mf10 = cn_data_max_floor(&d_rom, q, 10u);
            for (flr = 1u; flr <= mf10; flr++) {
                check_eq("dark_eq",
                         cn_data_is_floor_dark(&d_rom, q, flr) ? 1u : 0u,
                         dungeon_is_floor_dark(q, flr, cn_data_rom_source(&d_rom)) ? 1u : 0u);
            }
        }
    }
}

/* -------------------------------------------------------------------------
 * 2. Lifecycle, Interleaved-vs-Solo Isolation & Injected Floor-Gen Failure
 * ------------------------------------------------------------------------- */
static bool failing_turn_enter_floor(GameModel *m, const DungeonRomSource *rom) {
    (void)rom;
    m->scene = SCENE_GUILD;
    return false;
}

static void test_lifecycle_isolation_and_failures(const CnGameData *data) {
    CnNativeInstance solo, a, b;
    CnSessionView sa, s_solo;
    CnPlayerView pa, p_solo;
    CnRoomView ra_snap, ra_bad;
    CnStepResult r;
    static const uint8_t seq_a[] = { INPUT_RIGHT, INPUT_B, INPUT_UP, INPUT_A, INPUT_B, INPUT_DOWN };
    static const uint8_t seq_b[] = { INPUT_B, INPUT_LEFT, INPUT_A, INPUT_B, INPUT_RIGHT, INPUT_UP };
    size_t i;

    /* Uninitialized guards & floor > max_floor bounds check */
    memset(&a, 0, sizeof(a));
    check_eq("uninit_step_err", cn_game_step(&a.game, INPUT_A, NULL, &r), CN_ERR_NOT_INITIALIZED);
    check_eq("uninit_view_err", cn_view_session(&a.game, &sa), CN_ERR_NOT_INITIALIZED);
    check_eq("init_null_data", cn_native_init(&a, NULL, NULL, 0x1234u, NULL), CN_ERR_INVALID_ARG);

    /* Solo run for Instance A */
    check_eq("solo_init", cn_native_init(&solo, data, NULL, 0x0105u, NULL), CN_OK);
    check_eq("floor_oob_rejected", cn_game_enter_dungeon_floor(&solo.game, QUEST_MONSTER, 1u, 99u, 0x0105u, NULL), CN_ERR_OUT_OF_RANGE);
    check_eq("solo_enter", cn_game_enter_dungeon_floor(&solo.game, QUEST_MONSTER, 1u, 1u, 0x0105u, NULL), CN_OK);
    for (i = 0u; i < sizeof(seq_a); i++) {
        (void)cn_game_step(&solo.game, seq_a[i], NULL, NULL);
    }

    /* Interleaved run: A (same seed/inputs) interleaved step-for-step with B (different quest/seed) */
    check_eq("iso_init_a", cn_native_init(&a, data, NULL, 0x0105u, NULL), CN_OK);
    check_eq("iso_init_b", cn_native_init(&b, data, NULL, 0x0C00u, NULL), CN_OK);
    check_eq("iso_seed_rng", cn_game_seed_rng(&a.game, 0x0105u), CN_OK);
    check_eq("iso_enter_a", cn_game_enter_dungeon_floor(&a.game, QUEST_MONSTER, 1u, 1u, 0x0105u, NULL), CN_OK);
    check_eq("iso_enter_b", cn_game_enter_dungeon_floor(&b.game, QUEST_ORB, 3u, 2u, 0x0C00u, NULL), CN_OK);

    /* Snapshot room view before steps & shutdown */
    check_eq("view_room_a", cn_view_room(&a.game, 1u, &ra_snap), CN_OK);
    check_eq("view_room_oob", cn_view_room(&a.game, 99u, &ra_bad), CN_ERR_OUT_OF_RANGE);
    check_eq("view_room_a_id", ra_snap.room_id, 1u);

    /* Monster view cap guard */
    {
        CnMonsterView tiny[3];
        memset(tiny, 0x5A, sizeof(tiny));
        uint8_t total = cn_view_monsters(&b.game, 0u, tiny, 2u);
        check_true("view_monsters_nonempty", total >= 1u);
        check_eq("view_monsters_guard_intact", tiny[2].class_id, 0x5Au);
    }

    for (i = 0u; i < sizeof(seq_a); i++) {
        (void)cn_game_step(&a.game, seq_a[i], NULL, NULL);
        (void)cn_game_step(&b.game, seq_b[i], NULL, NULL);
    }

    /* M20: Solo vs Interleaved Instance A must be byte-for-byte identical! */
    check_eq("iso_sess_solo", cn_view_session(&solo.game, &s_solo), CN_OK);
    check_eq("iso_sess_a", cn_view_session(&a.game, &sa), CN_OK);
    check_eq("iso_player_solo", cn_view_player(&solo.game, &p_solo), CN_OK);
    check_eq("iso_player_a", cn_view_player(&a.game, &pa), CN_OK);
    check_true("iso_interleaved_eq_solo_session", memcmp(&s_solo, &sa, sizeof(sa)) == 0);
    check_true("iso_interleaved_eq_solo_player", memcmp(&p_solo, &pa, sizeof(pa)) == 0);

    /* Clear view_dirty via public API */
    cn_game_clear_view_dirty(&a.game, VIEW_DIRTY_ALL);
    check_eq("clear_dirty_view", cn_view_session(&a.game, &sa), CN_OK);
    check_eq("clear_dirty_zero", sa.view_dirty, 0u);

    /* Reset & Shutdown */
    check_eq("reset_a", cn_game_reset(&a.game, 0x1991u, false, NULL), CN_OK);
    check_eq("shutdown_a", cn_game_shutdown(&a.game), CN_OK);
    check_eq("post_shutdown_step", cn_game_step(&a.game, INPUT_A, NULL, &r), CN_ERR_NOT_INITIALIZED);
    check_eq("ra_snap_valid_post_shutdown", ra_snap.room_id, 1u);
    check_eq("iso_b_still_alive", cn_game_step(&b.game, INPUT_B, NULL, &r), CN_OK);

    /* M17: Injected floor-generation failure safely falls back to SCENE_GUILD + emits CN_EV_FLOOR_GEN_FAILED */
    {
        CnBackendOps fail_be = *cn_native_backend();
        CnGame fg;
        GameModel fmod;
        CnEvent evs[8];
        CnEventBuffer evb;
        fail_be.turn_enter_floor = failing_turn_enter_floor;
        cn_event_buffer_init(&evb, evs, 8u);
        check_eq("fgen_init", cn_game_init(&fg, &fmod, data, &fail_be, NULL, 0x1991u, NULL), CN_OK);
        check_eq("fgen_fail_err", cn_game_enter_dungeon_floor(&fg, QUEST_MONSTER, 1u, 1u, 0x1991u, &evb), CN_ERR_FLOOR_GEN_FAILED);
        check_eq("fgen_fallback_guild", cn_view_session(&fg, &sa), CN_OK);
        check_eq("fgen_is_guild", sa.scene, SCENE_GUILD);
        check_true("fgen_ev_emitted", evb.count >= 2u && evb.items[0].type == CN_EV_FLOOR_GEN_FAILED && evb.items[1].type == CN_EV_SCENE_CHANGED);
    }
}

/* -------------------------------------------------------------------------
 * 3. Events: 3-State Overflow, Critical Preservation, Sink Error & Reentrancy
 * ------------------------------------------------------------------------- */
typedef struct {
    CnGame *reenter_target;
    CnStatus reenter_status;
    uint8_t seen_types[32];
    uint8_t count;
    uint8_t fail_after;
} TestSinkCtx;

static bool test_sink_emit(const CnEvent *ev, void *ctx) {
    TestSinkCtx *sc = (TestSinkCtx *)ctx;
    if (sc->reenter_target != NULL) {
        sc->reenter_status = cn_game_step(sc->reenter_target, INPUT_B, NULL, NULL);
        sc->reenter_target = NULL;
    }
    if (sc->count >= sc->fail_after) {
        return false;
    }
    if (sc->count < 32u) {
        sc->seen_types[sc->count] = ev->type;
    }
    sc->count++;
    return true;
}

static void test_events_overflow_sink_and_reentrancy(const CnGameData *data) {
    CnEvent storage[3];
    CnEventBuffer buf;
    CnEvent e;
    CnNativeInstance inst;
    TestSinkCtx sctx;
    CnEventSink sink;
    CnStepResult r;

    /* 3a. 3-state push result: STORED / EVICTED_NORMAL / DROPPED */
    cn_event_buffer_init(&buf, storage, 3u);
    memset(&e, 0, sizeof(e));
    e.priority = CN_EV_PRIO_NORMAL;
    e.category = CN_EV_CAT_WORLD;
    e.type = CN_EV_PLAYER_MOVED; e.a = 1u;
    check_eq("ev_push_1", cn_event_buffer_push(&buf, &e), CN_EV_STORED);
    e.a = 2u;
    check_eq("ev_push_2", cn_event_buffer_push(&buf, &e), CN_EV_STORED);
    e.a = 3u;
    check_eq("ev_push_3", cn_event_buffer_push(&buf, &e), CN_EV_STORED);

    e.type = CN_EV_WAITED; e.a = 4u;
    check_eq("ev_norm_dropped", cn_event_buffer_push(&buf, &e), CN_EV_DROPPED);
    check_eq("ev_dropped_1", buf.dropped_count, 1u);
    check_eq("ev_crit_lost_0", buf.dropped_critical_count, 0u);

    e.type = CN_EV_PLAYER_DIED;
    e.priority = CN_EV_PRIO_CRITICAL;
    e.category = CN_EV_CAT_COMBAT;
    e.a = 99u;
    check_eq("ev_crit_evicts_normal", cn_event_buffer_push(&buf, &e), CN_EV_EVICTED_NORMAL);
    check_eq("ev_crit_lost_still_0", buf.dropped_critical_count, 0u);
    check_eq("ev_order_0_is_a2", buf.items[0].a, 2u);
    check_eq("ev_order_1_is_a3", buf.items[1].a, 3u);
    check_eq("ev_order_2_is_crit", buf.items[2].type, CN_EV_PLAYER_DIED);

    /* Fill remaining slots with CRITICAL, then 4th CRITICAL must return DROPPED & inc crit_lost */
    e.type = CN_EV_SCENE_CHANGED; e.category = CN_EV_CAT_SCENE;
    check_eq("ev_crit_evict_2", cn_event_buffer_push(&buf, &e), CN_EV_EVICTED_NORMAL);
    e.type = CN_EV_QUEST_CLEARED; e.category = CN_EV_CAT_QUEST;
    check_eq("ev_crit_evict_3", cn_event_buffer_push(&buf, &e), CN_EV_EVICTED_NORMAL);
    check_eq("ev_crit_lost_still_0_b", buf.dropped_critical_count, 0u);

    e.type = CN_EV_SAVE_FAILED; e.category = CN_EV_CAT_PERSISTENCE;
    check_eq("ev_all_crit_dropped", cn_event_buffer_push(&buf, &e), CN_EV_DROPPED);
    check_eq("ev_crit_lost_1", buf.dropped_critical_count, 1u);

    cn_event_buffer_clear(&buf);
    check_eq("ev_clear_count", buf.count, 0u);

    /* 3b. Reentrancy guard + separate sink_error reporting */
    check_eq("ev_inst_init", cn_native_init(&inst, data, NULL, 0x1991u, NULL), CN_OK);
    memset(&sctx, 0, sizeof(sctx));
    sctx.reenter_target = &inst.game;
    sctx.fail_after     = 1u;
    sink.emit = test_sink_emit;
    sink.ctx  = &sctx;
    cn_game_set_event_sink(&inst.game, &sink);

    check_eq("ev_sink_fail_reported",
             cn_game_enter_dungeon_floor(&inst.game, QUEST_MONSTER, 1u, 1u, 0x1991u, NULL),
             CN_ERR_EVENT_OVERFLOW);
    check_eq("ev_reentrancy_rejected", sctx.reenter_status, CN_ERR_REENTRANT);
    check_eq("ev_sink_dropped_crit_1", inst.game.sink_dropped_critical_count, 1u);

    /* Detach sink; verify NORMAL drop sets events_dropped=1 without critical_events_lost */
    cn_game_set_event_sink(&inst.game, NULL);
    cn_event_buffer_init(&buf, storage, 3u);
    (void)cn_game_step(&inst.game, INPUT_B, &buf, &r);
    (void)cn_game_step(&inst.game, INPUT_B, &buf, &r);
    check_eq("ev_norm_step_events_dropped", r.events_dropped, 1u);
    check_eq("ev_norm_step_crit_lost_0", r.critical_events_lost, 0u);
    check_eq("ev_norm_step_status_ok", r.status, CN_OK);
}

/* -------------------------------------------------------------------------
 * 4. Combat Counterattack Payload (H1/H3), Gold-B Payload (H2),
 *    Quest Clear SRAM, Player Death, Hole Fall & Erase All (M18/M19)
 * ------------------------------------------------------------------------- */
static void test_combat_gold_and_outcome_events(const CnGameData *data) {
    CnNativeInstance inst;
    uint8_t sram[SRAM_SAVE_SIZE];
    CnMemSaveBacking backing;
    CnSaveStore store;
    CnEvent evs[16];
    CnEventBuffer evb;
    CnStepResult r;
    uint8_t i, att = 0u, clr = 0u;
    bool found_patk = false, found_matk = false, found_gold = false;
    bool found_cleared = false, found_died = false, found_hole = false;
    uint8_t patk_dmg = 0u, matk_dmg = 0u, gold_amt = 0u;

    memset(sram, 0xFF, sizeof(sram));
    cn_save_store_memory_init(&backing, sram, &store);
    cn_event_buffer_init(&evb, evs, 16u);
    check_eq("cg_init", cn_native_init(&inst, data, &store, 0x1991u, NULL), CN_OK);

    /* 4a. H1 regression: player strikes surviving monster AND monster retaliates in same step!
     *     Verify PLAYER_ATTACKED.a == actual player damage (not monster's counter damage!).
     */
    check_eq("cg_enter", cn_game_enter_dungeon_floor(&inst.game, QUEST_MONSTER, 1u, 1u, 0x1991u, NULL), CN_OK);
    memset(inst.model_storage.combat.monsters, 0, sizeof(inst.model_storage.combat.monsters));
    inst.model_storage.dungeon.rooms[0].tiles[3][5] = TILE_FLOOR;
    monster_init_slot(&inst.model_storage, 0u, 20u, 1u, 3u, 5u, cn_data_rom_source(data), false); /* cls 20: HP=14, ATK=7, DEF=7 */
    inst.model_storage.stats.hp = 20u;
    inst.model_storage.combat.sword_bonus = 5u; /* eff_atk = 9 -> 2*9-7 = 11 base dmg (non-lethal on 14 HP!) */
    cn_game_seed_rng(&inst.game, 0x1145u);
    (void)cn_game_step(&inst.game, INPUT_RIGHT, NULL, NULL); /* target cls 20 */
    {
        uint8_t mhp_before = inst.model_storage.combat.monsters[0].hp;
        uint8_t php_before = inst.model_storage.stats.hp;
        cn_event_buffer_clear(&evb);
        check_eq("cg_strike_ok", cn_game_step(&inst.game, INPUT_A, &evb, &r), CN_OK);
        uint8_t actual_pdmg = (uint8_t)(mhp_before - inst.model_storage.combat.monsters[0].hp);
        uint8_t actual_mdmg = (uint8_t)(php_before - inst.model_storage.stats.hp);
        check_true("cg_both_hit", actual_pdmg > 0u && actual_mdmg > 0u && actual_pdmg != actual_mdmg);
        for (i = 0u; i < evb.count; i++) {
            if (evb.items[i].type == CN_EV_PLAYER_ATTACKED) { found_patk = true; patk_dmg = evb.items[i].a; }
            if (evb.items[i].type == CN_EV_MONSTER_ATTACKED) { found_matk = true; matk_dmg = evb.items[i].a; }
        }
        check_true("cg_found_patk", found_patk);
        check_true("cg_found_matk", found_matk);
        check_eq("cg_patk_matches_actual_pdmg", patk_dmg, actual_pdmg);
        check_eq("cg_matk_matches_actual_mdmg", matk_dmg, actual_mdmg);
    }

    /* 4b. H2 regression: Gold-B ($11) pickup emits accurate gold amount + QUEST_COMPLETED */
    check_eq("cg_enter_q2", cn_game_enter_dungeon_floor(&inst.game, QUEST_GOLD, 1u, 1u, 0x1991u, NULL), CN_OK);
    memset(inst.model_storage.combat.monsters, 0, sizeof(inst.model_storage.combat.monsters));
    inst.model_storage.dungeon.overlay_item[20] = ITEM_GOLD_B;
    inst.model_storage.dungeon.overlay_under_tile[20] = TILE_FLOOR;
    inst.model_storage.dungeon.rooms[0].tiles[inst.model_storage.dungeon.player_row][inst.model_storage.dungeon.player_col] =
        (uint8_t)(DUNGEON_OVERLAY_FLAG | 20u);
    cn_game_seed_rng(&inst.game, 0x0F17u); /* rolls 2 gold == target 2! */
    cn_event_buffer_clear(&evb);
    check_eq("cg_gold_ok", cn_game_step(&inst.game, INPUT_A, &evb, &r), CN_OK);
    for (i = 0u; i < evb.count; i++) {
        if (evb.items[i].type == CN_EV_GOLD_PICKED_UP) { found_gold = true; gold_amt = evb.items[i].a; }
    }
    check_true("cg_found_gold", found_gold);
    check_eq("cg_gold_amt_2", gold_amt, 2u);
    (void)cn_game_step(&inst.game, INPUT_A, NULL, NULL); /* dismiss POPUP_GOLD */

    /* 4c. M19: Quest Clear emits CN_EV_QUEST_CLEARED + writes clear counter & L2 unlock to SRAM */
    inst.model_storage.dungeon.rooms[0].tiles[inst.model_storage.dungeon.player_row][inst.model_storage.dungeon.player_col] = TILE_EXIT_DOOR;
    cn_event_buffer_clear(&evb);
    check_eq("cg_clear_ok", cn_game_step(&inst.game, INPUT_A, &evb, &r), CN_OK);
    for (i = 0u; i < evb.count; i++) {
        if (evb.items[i].type == CN_EV_QUEST_CLEARED) found_cleared = true;
    }
    check_true("cg_ev_quest_cleared", found_cleared);
    check_eq("cg_sram_gold_unlocked_2", sram[3] & 0x0Fu, 2u);
    check_eq("cg_sram_counters", cn_game_read_save_counters(&inst.game, sram, QUEST_GOLD, 1u, &att, &clr), CN_OK);
    check_eq("cg_sram_clears_1", clr, 1u);

    /* 4d. M19: Hole Fall & Lava Death emit CN_EV_HOLE_FELL / CN_EV_PLAYER_DIED */
    check_eq("cg_enter_hole", cn_game_enter_dungeon_floor(&inst.game, QUEST_MONSTER, 1u, 1u, 0x1991u, NULL), CN_OK);
    memset(inst.model_storage.combat.monsters, 0, sizeof(inst.model_storage.combat.monsters));
    inst.model_storage.dungeon.rooms[0].tiles[3][5] = TILE_HOLE;
    cn_event_buffer_clear(&evb);
    check_eq("cg_hole_step", cn_game_step(&inst.game, INPUT_RIGHT, &evb, &r), CN_OK);
    for (i = 0u; i < evb.count; i++) {
        if (evb.items[i].type == CN_EV_HOLE_FELL) found_hole = true;
    }
    check_true("cg_ev_hole_fell", found_hole);

    inst.model_storage.dungeon.rooms[inst.model_storage.dungeon.active_room - 1u].tiles
        [inst.model_storage.dungeon.player_row][inst.model_storage.dungeon.player_col + 1u] = TILE_LAVA_A;
    memset(inst.model_storage.combat.monsters, 0, sizeof(inst.model_storage.combat.monsters));
    cn_event_buffer_clear(&evb);
    check_eq("cg_lava_step", cn_game_step(&inst.game, INPUT_RIGHT, &evb, &r), CN_OK);
    for (i = 0u; i < evb.count; i++) {
        if (evb.items[i].type == CN_EV_PLAYER_DIED) found_died = true;
    }
    check_true("cg_ev_player_died", found_died);

    /* 4e. M19: Config Erase All wipes Gold L2 unlock & clear counter back to blank SRAM */
    check_eq("cg_reset", cn_game_reset(&inst.game, 0x1991u, true, NULL), CN_OK);
    (void)cn_game_step(&inst.game, INPUT_A, NULL, NULL);    /* Title -> Guild */
    (void)cn_game_step(&inst.game, INPUT_DOWN, NULL, NULL); /* Config */
    (void)cn_game_step(&inst.game, INPUT_A, NULL, NULL);    /* Config Menu (opt 1=Exit) */
    (void)cn_game_step(&inst.game, INPUT_DOWN, NULL, NULL); /* opt 2=Rename */
    (void)cn_game_step(&inst.game, INPUT_DOWN, NULL, NULL); /* opt 3=Erase All */
    (void)cn_game_step(&inst.game, INPUT_A, NULL, NULL);    /* Confirm (NO) */
    (void)cn_game_step(&inst.game, INPUT_LEFT, NULL, NULL); /* OK */
    (void)cn_game_step(&inst.game, INPUT_A, NULL, NULL);    /* Execute ERASE_ALL! */
    check_eq("cg_erased_gold_unlock_1", sram[3] & 0x0Fu, 1u);
    check_eq("cg_erased_counters", cn_game_read_save_counters(&inst.game, sram, QUEST_GOLD, 1u, &att, &clr), CN_OK);
    check_eq("cg_erased_clears_0", clr, 0u);
}

/* -------------------------------------------------------------------------
 * 5. Persistence Contract (Invalid Save, Mid-Dungeon Load, I/O Errors)
 * ------------------------------------------------------------------------- */
static void test_persistence_contract(const CnGameData *data) {
    uint8_t sram[SRAM_SAVE_SIZE];
    uint8_t corrupt[SRAM_SAVE_SIZE];
    CnMemSaveBacking backing;
    CnSaveStore store;
    CnNativeInstance inst, inst2;
    CnEvent ev_store[32];
    CnEventBuffer evb;
    CnQuestView qv;
    CnSessionView sv;
    CnStepResult r;
    uint8_t att = 0u, clr = 0u;
    uint16_t i;

    memset(sram, 0xFF, sizeof(sram));
    cn_save_store_memory_init(&backing, sram, &store);
    cn_event_buffer_init(&evb, ev_store, 32u);

    check_eq("pers_init", cn_native_init(&inst, data, &store, 0x1991u, &evb), CN_OK);
    check_true("pers_flushed_blank", backing.flush_count >= 1u);
    check_true("pers_ev_loaded", evb.count == 1u && evb.items[0].type == CN_EV_SAVE_LOADED && evb.items[0].a == 0u);

    /* Explicit store reload + erase buffer APIs */
    check_eq("pers_store_reload", cn_game_store_load_or_init(&inst.game, &evb), CN_OK);
    check_eq("pers_erase_buf", cn_game_erase_save_buffer(&inst.game, corrupt), CN_OK);
    check_eq("pers_erased_magic", corrupt[0] & 0x0Fu, 0x01u);

    /* Title -> Guild -> Quest Select -> Gold -> Level -> Confirm -> CharSheet -> Loadout -> Dungeon */
    cn_event_buffer_clear(&evb);
    (void)cn_game_step(&inst.game, INPUT_A, &evb, &r); check_eq("pers_guild", r.scene, SCENE_GUILD);
    (void)cn_game_step(&inst.game, INPUT_A, &evb, &r); check_eq("pers_qsel", r.scene, SCENE_QUEST_SELECT);
    (void)cn_game_step(&inst.game, INPUT_UP, &evb, &r);
    (void)cn_game_step(&inst.game, INPUT_A, &evb, &r); check_eq("pers_lsel", r.scene, SCENE_LEVEL_SELECT);
    (void)cn_game_step(&inst.game, INPUT_A, &evb, &r); check_eq("pers_confirm", r.scene, SCENE_QUEST_CONFIRM);
    check_eq("pers_sram_last_quest_gold", sram[7] & 0x0Fu, QUEST_GOLD);
    (void)cn_game_step(&inst.game, INPUT_A, &evb, &r); check_eq("pers_csheet", r.scene, SCENE_CHARACTER_SHEET);
    check_eq("pers_read_counters", cn_game_read_save_counters(&inst.game, sram, QUEST_GOLD, 1u, &att, &clr), CN_OK);
    check_eq("pers_gold_l1_attempts_1", att, 1u);
    (void)cn_game_step(&inst.game, INPUT_A, &evb, &r); check_eq("pers_loadout", r.scene, SCENE_ITEM_LOADOUT);
    for (i = 0u; i < 200u; i++) {
        (void)cn_game_step(&inst.game, INPUT_NONE, NULL, NULL);
    }
    cn_event_buffer_clear(&evb);
    check_eq("pers_enter_dungeon_ok", cn_game_step(&inst.game, INPUT_A, &evb, &r), CN_OK);
    check_eq("pers_enter_dungeon_scene", r.scene, SCENE_DUNGEON);
    check_true("pers_enter_ev_order",
               evb.count >= 2u &&
               evb.items[0].type == CN_EV_SCENE_CHANGED &&
               evb.items[1].type == CN_EV_FLOOR_ENTERED);

    /* Corrupt save load returns CN_ERR_INVALID_SAVE without mutating live state */
    memset(corrupt, 0x00, sizeof(corrupt));
    check_eq("pers_view_quest_pre", cn_view_quest(&inst.game, &qv), CN_OK);
    check_eq("pers_load_corrupt_err", cn_game_load_from_buffer(&inst.game, corrupt), CN_ERR_INVALID_SAVE);
    {
        CnQuestView qv2;
        check_eq("pers_view_quest_post", cn_view_quest(&inst.game, &qv2), CN_OK);
        check_true("pers_live_state_uncorrupted", memcmp(&qv, &qv2, sizeof(qv)) == 0);
    }

    /* M7: Loading a valid save mid-dungeon cleanly resets dungeon to SCENE_GUILD */
    {
        uint8_t exported[SRAM_SAVE_SIZE];
        memset(exported, 0, sizeof(exported));
        check_eq("pers_export_ok", cn_game_save_to_buffer(&inst.game, exported), CN_OK);
        check_eq("pers_mid_dungeon_load_ok", cn_game_load_from_buffer(&inst.game, exported), CN_OK);
        check_eq("pers_mid_dungeon_view", cn_view_session(&inst.game, &sv), CN_OK);
        check_eq("pers_mid_dungeon_exited_to_guild", sv.scene, SCENE_GUILD);

        check_eq("pers_init_inst2", cn_native_init(&inst2, data, NULL, 0x0001u, NULL), CN_OK);
        check_eq("pers_load_inst2", cn_game_load_from_buffer(&inst2.game, exported), CN_OK);
        check_eq("pers_inst2_quest", cn_view_quest(&inst2.game, &qv), CN_OK);
        check_eq("pers_inst2_last_q_gold", qv.quest_type, QUEST_GOLD);
    }

    /* I/O failure injection on unmap/flush and map_rw */
    backing.fail_unmap = 1u;
    cn_event_buffer_clear(&evb);
    check_eq("pers_store_save_io_err", cn_game_store_save_full(&inst.game, &evb), CN_ERR_IO);
    check_true("pers_io_err_event", evb.count == 1u && evb.items[0].type == CN_EV_SAVE_FAILED);
    backing.fail_unmap = 0u;

    backing.fail_map = 1u;
    cn_event_buffer_clear(&evb);
    check_eq("pers_reset_to_title", cn_game_reset(&inst.game, 0x1991u, false, NULL), CN_OK);
    (void)cn_game_step(&inst.game, INPUT_A, NULL, NULL);
    check_eq("pers_step_io_err", cn_game_step(&inst.game, INPUT_A, &evb, &r), CN_ERR_IO);
    check_eq("pers_step_save_error_flag", r.save_error, 1u);
    check_true("pers_step_save_failed_ev", evb.count >= 1u && evb.items[0].type == CN_EV_SAVE_FAILED);
    backing.fail_map = 0u;
}

/* -------------------------------------------------------------------------
 * 6. Native-to-Native Contract Trace Parity (`cn_game_step` vs `game_turn_step`)
 * ------------------------------------------------------------------------- */
static WorldEvent direct_apply_landing(GameModel *m, bool rc, const DungeonRomSource *rom) {
    return world_apply_landing_terrain_ex(m, rc, rom, NULL, NULL);
}
static WorldEvent direct_collapse(GameModel *m, const DungeonRomSource *rom) {
    return world_collapse_crumbled_ex(m, rom, NULL, NULL);
}

static void assert_trace_matches_direct(
    const char       *label,
    const CnGameData *data,
    uint8_t           quest_type,
    uint8_t           quest_level,
    uint8_t           floor,
    uint16_t          seed,
    const uint8_t    *inputs,
    size_t            n_inputs
) {
    CnNativeInstance inst;
    GameModel direct;
    GameTurnOps ops;
    const DungeonRomSource *rom = cn_data_rom_source(data);
    size_t i;

    check_eq(label, cn_native_init(&inst, data, NULL, seed, NULL), CN_OK);
    check_eq(label, cn_game_enter_dungeon_floor(&inst.game, quest_type, quest_level, floor, seed, NULL), CN_OK);

    ops.rom                   = rom;
    ops.gen_floor             = dungeon_generate_floor;
    ops.spawn_monsters        = monsters_spawn_floor;
    ops.on_floor_entered      = world_on_floor_entered;
    ops.find_monster_at       = monsters_find_at;
    ops.player_attack_slot    = combat_player_attack_slot;
    ops.damage_monster_slot   = combat_damage_monster_slot;
    ops.check_quest_complete  = combat_check_quest_complete;
    ops.run_monster_turn      = monsters_run_turn;
    ops.change_monsters_room  = monsters_change_in_active_room;
    ops.clear_monsters_room   = monsters_clear_active_room;
    ops.recalc_equipment      = inv_recalc_equipment;
    ops.compact_inventory     = inv_compact;
    ops.open_chest            = item_open_chest;
    ops.pickup_at_player      = item_pickup_at_player;
    ops.begin_pickup          = item_begin_pickup_at_player;
    ops.confirm_pickup        = item_confirm_pickup;
    ops.drop_slot             = item_drop_slot;
    ops.use_slot              = item_use_slot;
    ops.step_aim              = item_step_aim_cursor;
    ops.step_adj              = item_step_adj_item;
    ops.tick_status           = status_tick_turn;
    ops.world_step            = world_step;
    ops.apply_landing_terrain = direct_apply_landing;
    ops.collapse_crumbled     = direct_collapse;

    game_model_init(&direct);
    direct.quest.quest_type   = quest_type;
    direct.quest.quest_level  = quest_level;
    direct.quest.quest_target = quest_target_for(quest_type, quest_level);
    direct.stats              = base_stats_for_level(quest_level);
    direct.current_floor      = floor;
    direct.rng_state          = seed;
    check_true(label, game_turn_enter_floor(&direct, &ops));

    for (i = 0u; i <= n_inputs; i++) {
        CnSessionView sv;
        CnPlayerView pv;
        CnQuestView qv;
        CnInventoryView iv;
        CnRoomView rv;
        CnMonsterView mvs[DUNGEON_MAX_MONSTERS];
        uint8_t mc, k, dm_count = 0u;

        check_eq(label, cn_view_session(&inst.game, &sv), CN_OK);
        check_eq(label, cn_view_player(&inst.game, &pv), CN_OK);
        check_eq(label, cn_view_quest(&inst.game, &qv), CN_OK);
        check_eq(label, cn_view_inventory(&inst.game, &iv), CN_OK);

        check_eq(label, sv.scene, direct.scene);
        check_eq(label, sv.current_floor, direct.current_floor);
        check_eq(label, sv.rng_state, direct.rng_state);
        check_eq(label, sv.substate, direct.combat.substate);
        check_eq(label, sv.run_outcome, direct.dungeon.run_outcome);
        check_eq(label, pv.active_room, direct.dungeon.active_room);
        check_eq(label, pv.row, direct.dungeon.player_row);
        check_eq(label, pv.col, direct.dungeon.player_col);
        check_eq(label, pv.facing, direct.dungeon.player_facing);
        check_eq(label, pv.hp, direct.stats.hp);
        check_eq(label, pv.poison_turns, direct.combat.poison_turns);
        check_eq(label, pv.room_entry_mercy, direct.combat.room_entry_mercy);
        /* H3 parity check: last_damage & last_combat_actor must match direct path too! */
        check_eq(label, pv.last_damage, direct.combat.last_damage);
        check_eq(label, pv.last_combat_actor, direct.combat.last_combat_actor);
        check_eq(label, qv.quest_progress, direct.dungeon.quest_progress);
        check_eq(label, qv.quest_complete, direct.dungeon.quest_complete);
        check_true(label, memcmp(iv.slots, direct.inventory, MODEL_INVENTORY_SIZE) == 0);

        if (sv.scene == SCENE_DUNGEON) {
            check_eq(label, cn_view_room(&inst.game, pv.active_room, &rv), CN_OK);
            check_true(label, memcmp(rv.tiles, direct.dungeon.rooms[pv.active_room - 1u].tiles,
                                     sizeof(rv.tiles)) == 0);
            check_true(label, memcmp(rv.dark_rows, direct.dungeon.rooms[pv.active_room - 1u].dark_rows,
                                     sizeof(rv.dark_rows)) == 0);
            mc = cn_view_monsters(&inst.game, 0u, mvs, DUNGEON_MAX_MONSTERS);
            for (k = 0u; k < DUNGEON_MAX_MONSTERS; k++) {
                if (direct.combat.monsters[k].class_id != 0u) dm_count++;
            }
            check_eq(label, mc, dm_count);
            for (k = 0u; k < mc; k++) {
                const MonsterSlot *ms = &direct.combat.monsters[mvs[k].slot];
                check_eq(label, mvs[k].class_id, ms->class_id);
                check_eq(label, mvs[k].room_id, ms->room_id);
                check_eq(label, mvs[k].row, ms->row);
                check_eq(label, mvs[k].col, ms->col);
                check_eq(label, mvs[k].hp, ms->hp);
            }
        }

        if (i < n_inputs) {
            (void)cn_game_step(&inst.game, inputs[i], NULL, NULL);
            (void)game_turn_step(&direct, inputs[i], &ops);
        }
    }
}

static void test_pause_menu_contract(const CnGameData *data) {
    CnNativeInstance inst;
    CnEvent ev_store[16];
    CnEventBuffer evb;
    CnSessionView sv;
    CnPlayerView pv, pv0;
    CnUiView uv;
    CnDungeonView dv;
    CnStepResult r;

    cn_event_buffer_init(&evb, ev_store, 16u);
    check_eq("pause_init", cn_native_init(&inst, data, NULL, 0x0C00u, NULL), CN_OK);
    check_eq("pause_enter_f2", cn_game_enter_dungeon_floor(&inst.game, QUEST_MONSTER, 1u, 2u, 0x0C00u, NULL), CN_OK);
    check_eq("pause_pv0", cn_view_player(&inst.game, &pv0), CN_OK);
    check_eq("pause_dv0", cn_view_dungeon(&inst.game, &dv), CN_OK);
    check_eq("pause_visited_start", dv.visited_rooms, (uint16_t)(1u << (pv0.active_room - 1u)));

    /* START enters SUBSTATE_PAUSE_MENU (7), stays in SCENE_DUNGEON, consumes 0 turns */
    cn_event_buffer_clear(&evb);
    check_eq("pause_open", cn_game_step(&inst.game, INPUT_START, &evb, &r), CN_OK);
    check_eq("pause_open_scene", r.scene, SCENE_DUNGEON);
    check_eq("pause_open_turn_adv", r.turn_advanced, 0u);
    check_eq("pause_sv_open", cn_view_session(&inst.game, &sv), CN_OK);
    check_eq("pause_sub_menu", sv.substate, SUBSTATE_PAUSE_MENU);

    /* Option 0 (Map) -> A enters SUBSTATE_PAUSE_MAP (9), B returns to EXPLORE (0), 0 turns */
    (void)cn_game_step(&inst.game, INPUT_A, NULL, &r);
    check_eq("pause_map_sub", (cn_view_session(&inst.game, &sv), sv.substate), SUBSTATE_PAUSE_MAP);
    (void)cn_game_step(&inst.game, INPUT_B, NULL, &r);
    check_eq("pause_map_exit_sub", (cn_view_session(&inst.game, &sv), sv.substate), SUBSTATE_EXPLORE);
    check_eq("pause_map_turns_0", sv.turn_count, 0u);

    /* Option 1 (Status) -> A enters SUBSTATE_PAUSE_STATUS (8), A returns to EXPLORE, 0 turns */
    (void)cn_game_step(&inst.game, INPUT_START, NULL, NULL);
    (void)cn_game_step(&inst.game, INPUT_DOWN, NULL, NULL);
    (void)cn_game_step(&inst.game, INPUT_A, NULL, NULL);
    check_eq("pause_status_sub", (cn_view_session(&inst.game, &sv), sv.substate), SUBSTATE_PAUSE_STATUS);
    (void)cn_game_step(&inst.game, INPUT_A, NULL, NULL);
    check_eq("pause_status_exit_sub", (cn_view_session(&inst.game, &sv), sv.substate), SUBSTATE_EXPLORE);
    check_eq("pause_status_turns_0", sv.turn_count, 0u);

    /* Option 2 (BGM) -> A toggles bgm_muted 0 -> 1 -> 0 while staying in PAUSE_MENU */
    (void)cn_game_step(&inst.game, INPUT_START, NULL, NULL);
    (void)cn_game_step(&inst.game, INPUT_DOWN, NULL, NULL);
    (void)cn_game_step(&inst.game, INPUT_DOWN, NULL, NULL);
    check_eq("pause_bgm_init_0", (cn_view_ui(&inst.game, &uv), uv.bgm_muted), 0u);
    (void)cn_game_step(&inst.game, INPUT_A, NULL, NULL);
    check_eq("pause_bgm_off", (cn_view_ui(&inst.game, &uv), uv.bgm_muted), 1u);
    check_eq("pause_bgm_still_menu", (cn_view_session(&inst.game, &sv), sv.substate), SUBSTATE_PAUSE_MENU);
    (void)cn_game_step(&inst.game, INPUT_A, NULL, NULL);
    check_eq("pause_bgm_on_again", (cn_view_ui(&inst.game, &uv), uv.bgm_muted), 0u);

    /* State preservation check: HP, pos, room, turns unchanged */
    check_eq("pause_pv_after", cn_view_player(&inst.game, &pv), CN_OK);
    check_eq("pause_hp_preserved", pv.hp, pv0.hp);
    check_eq("pause_row_preserved", pv.row, pv0.row);
    check_eq("pause_col_preserved", pv.col, pv0.col);

    /* Option 3 (Retire): A alone & B alone are no-ops; START+A+B exits to SCENE_TITLE */
    (void)cn_game_step(&inst.game, INPUT_DOWN, NULL, NULL);
    (void)cn_game_step(&inst.game, INPUT_A, NULL, &r);
    check_eq("pause_retire_a_noop", (cn_view_session(&inst.game, &sv), sv.substate), SUBSTATE_PAUSE_MENU);
    (void)cn_game_step(&inst.game, INPUT_B, NULL, &r);
    check_eq("pause_retire_b_noop", (cn_view_session(&inst.game, &sv), sv.substate), SUBSTATE_PAUSE_MENU);
    cn_event_buffer_clear(&evb);
    (void)cn_game_step(&inst.game, (uint8_t)(INPUT_START | INPUT_A | INPUT_B), &evb, &r);
    check_eq("pause_retire_scene_title", r.scene, SCENE_TITLE);
    check_eq("pause_retire_scene_changed", r.scene_changed, 1u);
}

static void test_trace_parity(const CnGameData *data) {
    static const uint8_t trace_0105[] = {
        INPUT_UP, INPUT_UP, INPUT_B, INPUT_A, INPUT_RIGHT, INPUT_B, INPUT_DOWN
    };
    static const uint8_t trace_0c00[] = {
        INPUT_B, INPUT_UP, INPUT_DOWN, INPUT_LEFT, INPUT_RIGHT, INPUT_A, INPUT_B, INPUT_B
    };
    static const uint8_t trace_orb[] = {
        INPUT_B, INPUT_UP, INPUT_DOWN, INPUT_LEFT, INPUT_RIGHT, INPUT_A, INPUT_RIGHT, INPUT_B
    };

    assert_trace_matches_direct("trace_0105_q1", data, QUEST_MONSTER, 1u, 1u, 0x0105u,
                                trace_0105, sizeof(trace_0105));
    assert_trace_matches_direct("trace_0c00_q1", data, QUEST_MONSTER, 2u, 1u, 0x0C00u,
                                trace_0c00, sizeof(trace_0c00));
    assert_trace_matches_direct("trace_1991_q3", data, QUEST_ORB, 3u, 2u, 0x1991u,
                                trace_orb, sizeof(trace_orb));
}

int main(int argc, char **argv) {
    const char *rom_path = (argc > 1) ? argv[1] : "../src/game.gb";
    LoadedRom rom, jp_rom;
    CnGameData data;

    memset(&jp_rom, 0, sizeof(jp_rom));
    if (!load_file(rom_path, &rom)) {
        fprintf(stderr, "ERROR: Failed to load ROM: %s\n", rom_path);
        return 1;
    }
    (void)load_file("../src/game_jp.gb", &jp_rom);

    test_data_adapters(&rom, jp_rom.bytes ? &jp_rom : NULL);

    if (cn_data_init_rom_buffer(&data, rom.bytes, (uint32_t)rom.size) != CN_OK) {
        fprintf(stderr, "ERROR: cn_data_init_rom_buffer failed\n");
        free(rom.bytes);
        free(jp_rom.bytes);
        return 1;
    }

    test_lifecycle_isolation_and_failures(&data);
    test_events_overflow_sink_and_reentrancy(&data);
    test_combat_gold_and_outcome_events(&data);
    test_persistence_contract(&data);
    test_pause_menu_contract(&data);
    test_trace_parity(&data);

    free(rom.bytes);
    free(jp_rom.bytes);
    printf("[native_c_portable_contract] passed=%d, failed=%d (sizeof(CnGame)=%uB, sizeof(CnEvent)=%uB, sizeof(CnStepResult)=%uB)\n",
           g_pass, g_fail, (unsigned)sizeof(CnGame), (unsigned)sizeof(CnEvent), (unsigned)sizeof(CnStepResult));
    return (g_fail == 0) ? 0 : 1;
}
