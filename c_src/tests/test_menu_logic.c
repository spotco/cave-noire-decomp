/*
 * Cave Noire — Native Desktop C Unit Tests (c_src/tests/test_menu_logic.c)
 *
 * Compiles and executes directly on the host (GCC/Clang, -std=c99) with zero
 * GBDK or emulator dependencies. Verifies compiled menu_logic.c behavior and
 * cross-checks compiled lookup functions directly against src/game.gb ROM bytes.
 */

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "game_model.h"
#include "menu_logic.h"

static int g_pass_exact = 0;
static int g_pass_invariant = 0;
static int g_failures = 0;

static void check_exact(const char *name, int cond, const char *detail) {
    if (cond) {
        g_pass_exact++;
    } else {
        g_failures++;
        fprintf(stderr, "FAIL [UNIT/EXACT] %s: %s\n", name, detail);
    }
}

static void check_invariant(const char *name, int cond, const char *detail) {
    if (cond) {
        g_pass_invariant++;
    } else {
        g_failures++;
        fprintf(stderr, "FAIL [UNIT/INVARIANT] %s: %s\n", name, detail);
    }
}

static uint8_t bcd_to_u8(uint8_t b) {
    return (uint8_t)(((b >> 4) * 10u) + (b & 0x0Fu));
}

static uint8_t *load_rom_bytes(const char *path, size_t *out_len) {
    FILE *f = fopen(path, "rb");
    long sz;
    uint8_t *buf;
    if (!f) return NULL;
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return NULL; }
    sz = ftell(f);
    if (sz <= 0) { fclose(f); return NULL; }
    rewind(f);
    buf = (uint8_t *)malloc((size_t)sz);
    if (!buf) { fclose(f); return NULL; }
    if (fread(buf, 1, (size_t)sz, f) != (size_t)sz) {
        free(buf);
        fclose(f);
        return NULL;
    }
    fclose(f);
    *out_len = (size_t)sz;
    return buf;
}

/* 1. Verify ALL 40 quest targets & ALL 10 base stat tiers directly against src/game.gb */
static void test_rom_tables_compiled(const char *rom_path) {
    size_t rom_len = 0;
    uint8_t *rom = load_rom_bytes(rom_path, &rom_len);
    uint8_t q, lvl;

    check_exact("rom_loaded", rom != NULL && rom_len == 131072u, "src/game.gb 128KB required");
    if (!rom) return;

    /* Bank 2 $6E10-$6E37 -> file offset 0x0AE10 (4 quests x 10 BCD levels) */
    for (q = 1u; q <= 4u; q++) {
        for (lvl = 1u; lvl <= 10u; lvl++) {
            size_t off = (size_t)(2u * 0x4000u + (0x6E10u - 0x4000u) + (q - 1u) * 10u + (lvl - 1u));
            uint8_t expected = bcd_to_u8(rom[off]);
            uint8_t actual = quest_target_for(q, lvl);
            if (actual != expected) {
                char msg[96];
                snprintf(msg, sizeof(msg), "quest=%u lvl=%u got=%u expected=%u", q, lvl, actual, expected);
                check_exact("quest_target_vs_rom", 0, msg);
            } else {
                g_pass_exact++;
            }
        }
    }

    /* Clamping & invalid quest edge cases */
    check_exact("quest_target_invalid_0", quest_target_for(0u, 1u) == 0u, "type 0 must return 0");
    check_exact("quest_target_invalid_5", quest_target_for(5u, 1u) == 0u, "type 5 must return 0");
    check_exact("quest_target_lvl_0_clamp", quest_target_for(QUEST_MONSTER, 0u) == 3u, "lvl 0 clamps to 1");
    check_exact("quest_target_lvl_99_clamp", quest_target_for(QUEST_GOLD, 99u) == 99u, "lvl 99 clamps to 10");

    /* Bank 0 $31CC (10 rows x 4 BCD bytes: HP, ATK, DEF, LCK) */
    for (lvl = 1u; lvl <= 10u; lvl++) {
        size_t off = (size_t)(0x31CCu + (lvl - 1u) * 4u);
        uint8_t exp_hp  = bcd_to_u8(rom[off + 0u]);
        uint8_t exp_atk = bcd_to_u8(rom[off + 1u]);
        uint8_t exp_def = bcd_to_u8(rom[off + 2u]);
        uint8_t exp_lck = bcd_to_u8(rom[off + 3u]);
        PlayerStats s = base_stats_for_level(lvl);
        int ok = (s.hp == exp_hp && s.max_hp == exp_hp &&
                  s.attack == exp_atk && s.defense == exp_def && s.lucky == exp_lck);
        if (!ok) {
            char msg[128];
            snprintf(msg, sizeof(msg), "lvl=%u got=(%u/%u,%u,%u,%u) exp=(%u,%u,%u,%u)",
                     lvl, s.hp, s.max_hp, s.attack, s.defense, s.lucky,
                     exp_hp, exp_atk, exp_def, exp_lck);
            check_exact("base_stats_vs_rom", 0, msg);
        } else {
            g_pass_exact++;
        }
    }

    free(rom);
}

/* 2. Test 2x2 quest map navigation, edge clamping, and level clamping */
static void test_quest_map_and_level_clamping(void) {
    GameModel m;
    game_model_init(&m);

    /* Boot Title -> Guild -> Quest Select */
    check_exact("init_scene_title", m.scene == SCENE_TITLE, "must start on SCENE_TITLE");
    check_exact("title_start_to_guild", menu_step(&m, INPUT_START) && m.scene == SCENE_GUILD, "Start -> Guild");

    /* Guild Up/Down wrapping (exact Bank 1 $64DC / $6505 = {$42,$00,$01,$41}) */
    menu_step(&m, INPUT_UP);
    check_exact("guild_up_wraps_0_to_1", m.ui.guild_cursor == GUILD_OPTION_CONFIG, "Up from 0 wraps -> 1");
    menu_step(&m, INPUT_DOWN);
    check_exact("guild_down_wraps_1_to_0", m.ui.guild_cursor == GUILD_OPTION_QUEST, "Down from 1 wraps -> 0");
    menu_step(&m, INPUT_DOWN);
    check_exact("guild_down_0_to_1", m.ui.guild_cursor == GUILD_OPTION_CONFIG, "Down from 0 -> 1");
    menu_step(&m, INPUT_UP);
    check_exact("guild_up_1_to_0", m.ui.guild_cursor == GUILD_OPTION_QUEST, "Up from 1 -> 0");
    menu_step(&m, INPUT_A);
    check_exact("guild_a_to_qsel", m.scene == SCENE_QUEST_SELECT, "A -> Quest Select");

    /* Verify initial Monster (bottom-left) and all 4 corners + clamping */
    check_exact("qsel_start_monster", quest_kind_from_map_pos(m.ui.map_row, m.ui.map_col) == QUEST_MONSTER, "start Monster");
    menu_step(&m, INPUT_LEFT);
    menu_step(&m, INPUT_DOWN);
    check_exact("qsel_bl_clamp", quest_kind_from_map_pos(m.ui.map_row, m.ui.map_col) == QUEST_MONSTER, "BL clamp");
    menu_step(&m, INPUT_UP);
    check_exact("qsel_up_gold", quest_kind_from_map_pos(m.ui.map_row, m.ui.map_col) == QUEST_GOLD, "Up -> Gold");
    menu_step(&m, INPUT_RIGHT);
    check_exact("qsel_right_orb", quest_kind_from_map_pos(m.ui.map_row, m.ui.map_col) == QUEST_ORB, "Right -> Orb");
    menu_step(&m, INPUT_DOWN);
    check_exact("qsel_down_fairy", quest_kind_from_map_pos(m.ui.map_row, m.ui.map_col) == QUEST_FAIRY, "Down -> Fairy");

    /* Unlock Fairy up to level 5 and verify Up/Down clamping */
    m.quest.unlocked_level[QUEST_FAIRY - 1u] = 5u;
    menu_step(&m, INPUT_A);
    check_exact("qsel_a_to_lvl", m.scene == SCENE_LEVEL_SELECT && m.quest.quest_type == QUEST_FAIRY, "A -> Level Select");
    for (int i = 0; i < 8; i++) menu_step(&m, INPUT_UP);
    check_exact("lvl_clamps_unlocked", m.quest.selected_level[QUEST_FAIRY - 1u] == 5u, "clamps at unlocked=5");
    for (int i = 0; i < 8; i++) menu_step(&m, INPUT_DOWN);
    check_exact("lvl_clamps_min_1", m.quest.selected_level[QUEST_FAIRY - 1u] == 1u, "clamps at min=1");

    /* Set to level 5, confirm, check target=5 and stats=(11,4,4,5) */
    for (int i = 0; i < 4; i++) menu_step(&m, INPUT_UP);
    menu_step(&m, INPUT_A);
    check_exact("confirm_fairy_l5", m.scene == SCENE_QUEST_CONFIRM && m.quest.quest_level == 5u && m.quest.quest_target == 5u, "Fairy L5 target=5");

    /* Confirm NO returns to Quest Select */
    menu_step(&m, INPUT_RIGHT);
    check_exact("confirm_cursor_no", m.ui.confirm_cursor == CONFIRM_OPTION_NO, "Right -> NO");
    menu_step(&m, INPUT_A);
    check_exact("confirm_no_cancels", m.scene == SCENE_QUEST_SELECT, "A on NO -> Quest Select");

    /* Re-confirm OK -> Character Sheet with L5 base stats */
    menu_step(&m, INPUT_A);
    menu_step(&m, INPUT_A);
    menu_step(&m, INPUT_A);
    check_exact("charsheet_l5_stats",
                m.scene == SCENE_CHARACTER_SHEET &&
                m.stats.hp == 11u && m.stats.max_hp == 11u &&
                m.stats.attack == 4u && m.stats.defense == 4u && m.stats.lucky == 5u,
                "L5 stats must be HP 11/11 ATK 4 DEF 4 LCK 5");
}

/* 3. Test Config Submenu ($67B0), Avatar ($6231), Name Entry ($6300) & default names ($6456) */
static void test_config_and_default_names(void) {
    static const uint8_t exp_hinako[8] = {0x07u, 0x22u, 0x27u, 0x1Au, 0x24u, 0x28u, 0x3Au, 0x3Au};
    static const uint8_t exp_blank[8]  = {0x3Au, 0x3Au, 0x3Au, 0x3Au, 0x3Au, 0x3Au, 0x3Au, 0x3Au};
    GameModel m;
    game_model_init(&m);

    /* Title -> Guild -> Config Submenu ($67B0): Option 1 (Exit) returns to Guild */
    menu_step(&m, INPUT_START);
    menu_step(&m, INPUT_DOWN);
    menu_step(&m, INPUT_A);
    check_exact("enter_config_menu", m.scene == SCENE_CONFIG_MENU && m.ui.config_option == CONFIG_OPT_EXIT, "Config -> Submenu opt 1");
    menu_step(&m, INPUT_A);
    check_exact("config_opt1_exit", m.scene == SCENE_GUILD, "Config opt 1 exits to Guild");

    /* Option 2 (Rename): confirm defaults to NO, NO returns to Guild; OK enters Avatar keeping progress */
    m.quest.unlocked_level[0] = 5u;
    menu_step(&m, INPUT_DOWN);
    menu_step(&m, INPUT_A);
    menu_step(&m, INPUT_DOWN); /* Option 2 = Rename */
    check_exact("config_opt2_sel", m.ui.config_option == CONFIG_OPT_RENAME, "Down -> opt 2 Rename");
    menu_step(&m, INPUT_A);
    check_exact("config_confirm_defaults_no", m.ui.config_confirm == CONFIG_CONFIRM_NO, "Confirm defaults to NO");
    menu_step(&m, INPUT_A);
    check_exact("config_confirm_no_exits", m.scene == SCENE_GUILD, "A on NO returns to Guild");

    menu_step(&m, INPUT_DOWN);
    menu_step(&m, INPUT_A);
    menu_step(&m, INPUT_DOWN);
    menu_step(&m, INPUT_A);
    menu_step(&m, INPUT_LEFT); /* OK */
    menu_step(&m, INPUT_A);
    check_exact("enter_config_avatar", m.scene == SCENE_CONFIG_AVATAR && m.quest.unlocked_level[0] == 5u, "Rename OK -> Avatar keeping progress");
    menu_step(&m, INPUT_B);
    check_exact("avatar_b_noop", m.scene == SCENE_CONFIG_AVATAR, "B is no-op in Avatar Select ($6279)");
    menu_step(&m, INPUT_RIGHT);
    check_exact("avatar_hinako", m.profile.avatar == AVATAR_HINAKO, "Right -> Hinako");
    menu_step(&m, INPUT_A);
    check_exact("enter_config_name", m.scene == SCENE_CONFIG_NAME, "A -> Name Entry");

    /* Grid wrap-around ($6324-$6348): Left from (0,0) -> (0,14); Up -> (3,14) = END ($3B) */
    menu_step(&m, INPUT_LEFT);
    check_exact("name_wrap_left", m.ui.name_grid_row == 0u && m.ui.name_grid_col == 14u, "Left wraps to col 14");
    menu_step(&m, INPUT_RIGHT);
    check_exact("name_wrap_right", m.ui.name_grid_row == 0u && m.ui.name_grid_col == 0u, "Right wraps to col 0");

    /* Type 'A' (0,0), backspace it with B; B at pos 0 is no-op; START is no-op; END saves blank $3A x 8 */
    menu_step(&m, INPUT_A);
    check_exact("name_typed_A", m.profile.name_len == 1u && m.profile.name[0] == 0x00u, "typed 'A'");
    menu_step(&m, INPUT_B);
    check_exact("name_backspace", m.profile.name_len == 0u && m.profile.name[0] == MODEL_NAME_CHAR_SPACE, "B deletes char");
    menu_step(&m, INPUT_B);
    check_exact("name_b_at_0_noop", m.scene == SCENE_CONFIG_NAME && m.profile.name_len == 0u, "B at 0 stays in Name Entry");
    menu_step(&m, INPUT_START);
    check_exact("name_start_noop", m.scene == SCENE_CONFIG_NAME, "START is no-op in Name Entry");

    /* Navigate via wrap to END (3,14): Left -> (0,14), Up -> (3,14), A -> Guild with blank name */
    menu_step(&m, INPUT_LEFT);
    menu_step(&m, INPUT_UP);
    check_exact("name_wrap_to_end", m.ui.name_grid_row == 3u && m.ui.name_grid_col == 14u, "wrap to END (3,14)");
    menu_step(&m, INPUT_A);
    check_exact("name_end_keeps_blank_for_sram",
                m.scene == SCENE_GUILD && memcmp(m.profile.name, exp_blank, 8u) == 0,
                "END leaves blank $3A x 8 for $0F20 SRAM save");
    /* Entering Quest Select ($07EE) fills default "Hinako  " */
    menu_step(&m, INPUT_A);
    check_exact("quest_select_fills_default_hinako",
                m.scene == SCENE_QUEST_SELECT && memcmp(m.profile.name, exp_hinako, 8u) == 0,
                "Quest Select fills default 'Hinako  '");

    /* Custom name + slot-7 overwrite & exact 2-step slot-7 backspace ($639D) + Option 3 Erase All */
    m.scene = SCENE_GUILD;
    m.ui.guild_cursor = GUILD_OPTION_CONFIG;
    menu_step(&m, INPUT_A);
    menu_step(&m, INPUT_DOWN);
    menu_step(&m, INPUT_DOWN); /* Option 3 = Erase All */
    menu_step(&m, INPUT_A);
    menu_step(&m, INPUT_LEFT); /* OK */
    menu_step(&m, INPUT_A);
    check_exact("config_opt3_erases_progress",
                m.scene == SCENE_CONFIG_AVATAR && m.quest.unlocked_level[0] == 1u && m.profile.avatar == AVATAR_PENTARO,
                "Erase OK wipes unlocked_level to 1 and enters Avatar");
    menu_step(&m, INPUT_A); /* Enter Name Entry */
    /* Fill 8 'A's, overwrite slot 7 with 'B', B#1 clears slot 7 staying at 7, B#2 clears slot 6 moving to 6 */
    for (int i = 0; i < 8; i++) menu_step(&m, INPUT_A);
    menu_step(&m, INPUT_RIGHT);
    menu_step(&m, INPUT_A);
    check_exact("name_slot7_overwrite", m.profile.name_len == 7u && m.profile.name[7] == 0x01u, "slot 7 overwritten with B");
    menu_step(&m, INPUT_B);
    check_exact("name_slot7_bksp1", m.profile.name_len == 7u && m.profile.name[7] == MODEL_NAME_CHAR_SPACE, "B#1 clears slot 7 staying at 7");
    menu_step(&m, INPUT_B);
    check_exact("name_slot7_bksp2", m.profile.name_len == 6u && m.profile.name[6] == MODEL_NAME_CHAR_SPACE, "B#2 clears slot 6 moving to 6");
    /* Move to END (3,14) via wrap: col 1 -> Left x2 -> col 14, Up -> row 3 */
    menu_step(&m, INPUT_LEFT);
    menu_step(&m, INPUT_LEFT);
    menu_step(&m, INPUT_UP);
    menu_step(&m, INPUT_A);
    check_exact("custom_name_preserved",
                m.scene == SCENE_GUILD && m.profile.name[0] == 0x00u &&
                m.profile.name[5] == 0x00u && m.profile.name[6] == MODEL_NAME_CHAR_SPACE,
                "custom 6-char name preserved on END");
}

/* 4. Test deterministic RNG seeding, loadout pacing, and starting inventory invariants */
static void test_rng_determinism_and_inventory_invariants(void) {
    GameModel a, b;
    uint16_t seed;

    /* Exact same seed -> bit-identical inventory & post-roll RNG state */
    for (seed = 0x0001u; seed <= 0x0020u; seed++) {
        game_model_init(&a);
        game_model_init(&b);
        a.quest.quest_type = b.quest.quest_type = QUEST_MONSTER;
        a.quest.quest_level = b.quest.quest_level = 1u;
        a.rng_state = seed;
        b.rng_state = seed;
        menu_roll_starting_inventory(&a);
        menu_roll_starting_inventory(&b);
        check_invariant("same_seed_reproducible",
                        memcmp(a.inventory, b.inventory, MODEL_INVENTORY_SIZE) == 0 &&
                        a.rng_state == b.rng_state,
                        "same RNG seed must produce identical inventory");
        check_invariant("slot0_always_heal", a.inventory[0] == ITEM_HEAL, "slot 0 must be Heal");
        check_invariant("four_nonzero_slots",
                        a.inventory[1] != ITEM_NONE && a.inventory[2] != ITEM_NONE &&
                        a.inventory[3] != ITEM_NONE && a.inventory[4] == ITEM_NONE,
                        "slots 0..3 populated, 4..7 empty");
    }

    /* Fairy Quest L1 & L2 MUST guarantee Key (0x14) in slot 1 across seeds */
    for (uint8_t lvl = 1u; lvl <= 2u; lvl++) {
        for (seed = 0x1000u; seed < 0x1010u; seed++) {
            game_model_init(&a);
            a.quest.quest_type = QUEST_FAIRY;
            a.quest.quest_level = lvl;
            a.rng_state = seed;
            menu_roll_starting_inventory(&a);
            check_invariant("fairy_l1_l2_guaranteed_key",
                            a.inventory[0] == ITEM_HEAL && a.inventory[1] == ITEM_KEY,
                            "Fairy L1-2 must put Heal in slot 0 and Key in slot 1");
        }
    }

    /* Loadout reveal pacing: 4 items x 48 ticks = 192 ticks, then A -> DUNGEON_READY */
    game_model_init(&a);
    a.scene = SCENE_CHARACTER_SHEET;
    a.quest.quest_type = QUEST_MONSTER;
    a.quest.quest_level = 1u;
    menu_step(&a, INPUT_A);
    check_exact("loadout_entered", a.scene == SCENE_ITEM_LOADOUT && a.ui.loadout_revealed == 0u, "enters loadout");
    for (int t = 0; t < 191; t++) menu_step(&a, INPUT_NONE);
    check_exact("loadout_still_3_at_191", a.ui.loadout_revealed == 3u, "3 revealed at tick 191");
    menu_step(&a, INPUT_A); /* A ignored while revealing; tick 192 finishes 4th */
    check_exact("loadout_4_at_192", a.ui.loadout_revealed == 4u && a.scene == SCENE_ITEM_LOADOUT, "4 revealed at tick 192");
    menu_step(&a, INPUT_A);
    check_exact("loadout_a_to_dungeon_ready", a.scene == SCENE_DUNGEON_READY, "A -> SCENE_DUNGEON_READY");
}

int main(int argc, char **argv) {
    const char *rom_path = (argc > 1) ? argv[1] : "../src/game.gb";

    test_rom_tables_compiled(rom_path);
    test_quest_map_and_level_clamping();
    test_config_and_default_names();
    test_rng_determinism_and_inventory_invariants();

    printf("[native_c_unit_tests] passed=%d (EXACT=%d, INVARIANT=%d), failed=%d\n",
           g_pass_exact + g_pass_invariant, g_pass_exact, g_pass_invariant, g_failures);
    return (g_failures == 0) ? 0 : 1;
}
