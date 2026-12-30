/*
 * Cave Noire — Platform-Independent Menu & Game Flow Logic (c_src/menu_logic.c)
 *
 * Implements the complete pre-dungeon flow (Title -> Guild -> Config/Name ->
 * Quest & Level Select -> Quest Confirm -> Character Sheet -> Item Loadout ->
 * Dungeon Ready) in humanized, GBDK-free C99.
 *
 * Behavioral provenance:
 *   - Guild menu input:          Bank 1 $64D5-$6505 (Quest=0, Config=1)
 *   - Name default fallback:     Bank 1 $6456-$6486 ("Pentaro " / "Hinako  ")
 *   - Quest 2x2 map grid:        Bank 1 $6040-$609D (0=Monster,1=Gold,2=Orb,3=Fairy)
 *   - Level select clamp:        Bank 1 $609E-$60FA (1..min(unlocked, 10))
 *   - Quest target table:        Bank 2 $6E10-$6E37
 *   - Quest confirm OK/NO:       Bank 1 $611F-$6168
 *   - Base stats by level:       Bank 0 $31AD-$31F3
 *   - Starting inventory roll:   Bank 1 $5F2C-$5F57
 *   - Loadout reveal pacing:     Bank 1 $5EF2-$5F2B (48 ticks/slot)
 */

#include <string.h>
#include "menu_logic.h"
#include "dungeon_common.h"

/* Default player names in Cave Noire's custom charmap (Bank 1 $6477-$6486):
 *   0x00..0x19 = 'A'..'Z', 0x1A..0x33 = 'a'..'z', 0x34='.', 0x35='!', 0x3A=' '
 */
static const uint8_t DEFAULT_NAME_PENTARO[MODEL_NAME_LEN] = {
    0x0Fu, 0x1Eu, 0x27u, 0x2Du, 0x1Au, 0x2Bu, 0x28u, 0x3Au /* "Pentaro " */
};

static const uint8_t DEFAULT_NAME_HINAKO[MODEL_NAME_LEN] = {
    0x07u, 0x22u, 0x27u, 0x1Au, 0x24u, 0x28u, 0x3Au, 0x3Au /* "Hinako  " */
};

/* Exact Bank 2 $6750 tree-blessing default starting pool:
 *   $02 (Antidote) x1, $03 (Fire) x1, $0A (Cloak) x1, $0D (Lamplit) x1
 */
static void load_default_tree_pool(uint8_t pool[DUNGEON_ITEM_POOL_SIZE]) {
    memset(pool, 0, DUNGEON_ITEM_POOL_SIZE);
    pool[ITEM_ANTIDOTE] = 1u;
    pool[ITEM_FIRE]     = 1u;
    pool[ITEM_CLOAK]    = 1u;
    pool[ITEM_LAMPLIT]  = 1u;
}

/* Exact port of Call_001_741f_PickFromWeightTable on the 32-entry pool. */
static uint8_t roll_from_tree_pool(GameModel *m) {
    uint8_t i;
    uint16_t sum = 0u;
    uint8_t roll;

    for (i = 0u; i < DUNGEON_ITEM_POOL_SIZE; i++) {
        sum = (uint16_t)(sum + m->dungeon.item_pool[i]);
    }
    if (sum == 0u || sum > 255u) {
        load_default_tree_pool(m->dungeon.item_pool);
        sum = 4u;
    }
    roll = cn_rng_next_site(&m->rng_state, (uint8_t)sum, CN_RNG_SITE_WEIGHTED_ITEM);
    for (i = 0u; i < DUNGEON_ITEM_POOL_SIZE; i++) {
        uint8_t w = m->dungeon.item_pool[i];
        if (w == 0u) {
            continue;
        }
        if (roll < w) {
            m->dungeon.item_pool[i]--;
            return i;
        }
        roll = (uint8_t)(roll - w);
    }
    return ITEM_ANTIDOTE;
}

/* 4x15 Name Entry character grid matching 03_name_entry.png layout:
 *   Row 0: A B C D E  F G H I J  K L M N O
 *   Row 1: P Q R S T  U V W X Y  Z a b c d
 *   Row 2: e f g h i  j k l m n  o p q r s
 *   Row 3: t u v w x  y z . ' ' ! ... (col 14 = 0xFF sentinel for END)
 */
#define NAME_GRID_ROWS     4u
#define NAME_GRID_COLS     15u
#define NAME_GRID_END_CODE 0xFFu

uint8_t quest_target_for(uint8_t quest_type, uint8_t level) {
    return cn_quest_target_for(quest_type, level);
}

PlayerStats base_stats_for_level(uint8_t level) {
    PlayerStats s;
    cn_base_stats_for_level(level, &s);
    return s;
}

/* 2x2 quest map layout matching Bank 1 $608E:
 *   row 0: [QUEST_GOLD (2),    QUEST_ORB   (3)]
 *   row 1: [QUEST_MONSTER (1), QUEST_FAIRY (4)]
 */
uint8_t quest_kind_from_map_pos(uint8_t row, uint8_t col) {
    if (row == 0u) {
        return (col == 0u) ? QUEST_GOLD : QUEST_ORB;
    }
    return (col == 0u) ? QUEST_MONSTER : QUEST_FAIRY;
}

/* Inverse mapping matching Bank 1 $5F75 ($C02B 0..3 -> map_row/map_col). */
void quest_map_pos_from_kind(uint8_t quest_type, uint8_t *out_row, uint8_t *out_col) {
    uint8_t r = 1u, c = 0u; /* Default: Monster (bottom-left) */
    if (quest_type == QUEST_GOLD) {
        r = 0u; c = 0u;
    } else if (quest_type == QUEST_ORB) {
        r = 0u; c = 1u;
    } else if (quest_type == QUEST_FAIRY) {
        r = 1u; c = 1u;
    }
    if (out_row != NULL) *out_row = r;
    if (out_col != NULL) *out_col = c;
}

/* Exact Bank 1 $6352-$6376: $C02B = row * 15 + col ($00..$3A written directly; $3B = END). */
uint8_t menu_name_grid_char(uint8_t row, uint8_t col) {
    uint8_t idx = (uint8_t)(row * NAME_GRID_COLS + col);
    if (idx >= 0x3Bu) {
        return NAME_GRID_END_CODE;
    }
    return idx;
}

void menu_ensure_default_name(PlayerProfile *profile) {
    uint8_t i;
    bool all_spaces = true;
    for (i = 0; i < MODEL_NAME_LEN; i++) {
        if (profile->name[i] != MODEL_NAME_CHAR_SPACE) {
            all_spaces = false;
            break;
        }
    }
    if (all_spaces) {
        const uint8_t *src = (profile->avatar == AVATAR_PENTARO)
            ? DEFAULT_NAME_PENTARO
            : DEFAULT_NAME_HINAKO;
        for (i = 0; i < MODEL_NAME_LEN; i++) {
            profile->name[i] = src[i];
        }
        profile->name_len = (profile->avatar == AVATAR_PENTARO) ? 7u : 6u;
    }
}

void menu_roll_starting_inventory(GameModel *m) {
    uint8_t i;
    for (i = 0; i < MODEL_INVENTORY_SIZE; i++) {
        m->inventory[i] = ITEM_NONE;
    }
    /* Load exact Bank 2 $6750 default tree-blessing pool ($02/$03/$0A/$0D x1) */
    load_default_tree_pool(m->dungeon.item_pool);

    /* Exact Bank 1 $5F2C roll order: slot 0=Heal, slot 2, slot 3, then slot 1 */
    m->inventory[0] = ITEM_HEAL;
    m->inventory[2] = roll_from_tree_pool(m);
    m->inventory[3] = roll_from_tree_pool(m);

    /* Slot 1: guaranteed Key on Fairy Quest levels 1-2 (Bank 1 $5F3D-$5F50) */
    if (m->quest.quest_type == QUEST_FAIRY && m->quest.quest_level < 3u) {
        m->inventory[1] = ITEM_KEY;
    } else {
        m->inventory[1] = roll_from_tree_pool(m);
    }
}

void game_model_init(GameModel *m) {
    uint8_t i;
    m->scene = SCENE_TITLE;
    m->current_floor = 1u;
#ifdef CN_DETERMINISTIC_RNG
    m->rng_state = (uint16_t)CN_DETERMINISTIC_SEED;
    cn_det_rng_reset(m->rng_state);
#else
    m->rng_state = 0x1991u;
#endif

    m->profile.avatar = AVATAR_PENTARO;
    for (i = 0; i < MODEL_NAME_LEN; i++) {
        m->profile.name[i] = MODEL_NAME_CHAR_SPACE;
    }
    m->profile.name_len = 0u;

    m->quest.quest_type = QUEST_NONE;
    m->quest.quest_level = 0u;
    m->quest.quest_target = 0u;
    for (i = 0; i < MODEL_QUEST_COUNT; i++) {
        m->quest.unlocked_level[i] = 1u;
        m->quest.selected_level[i] = 1u;
    }

    m->stats.hp = 0u;
    m->stats.max_hp = 0u;
    m->stats.attack = 0u;
    m->stats.defense = 0u;
    m->stats.lucky = 0u;

    for (i = 0; i < MODEL_INVENTORY_SIZE; i++) {
        m->inventory[i] = ITEM_NONE;
    }

    m->ui.guild_cursor = GUILD_OPTION_QUEST;
    m->ui.map_row = 1u; /* Bottom-left = Quest 1 (Monster) */
    m->ui.map_col = 0u;
    m->ui.confirm_cursor = CONFIRM_OPTION_OK;
    m->ui.config_option = CONFIG_OPT_EXIT;
    m->ui.config_confirm = CONFIG_CONFIRM_NONE;
    m->ui.name_grid_row = 0u;
    m->ui.name_grid_col = 0u;
    m->ui.loadout_revealed = 0u;
    m->ui.loadout_timer = 0u;
    m->ui.frame_ticks = 0u;
#ifdef CAVE_NOIRE_ENHANCED
    m->ui.auto_enabled = 0u;
#endif

    memset(&m->dungeon, 0, sizeof(m->dungeon));
    memset(&m->combat, 0, sizeof(m->combat));
    m->combat.fairy_cage_under_tile = TILE_FLOOR;
}

static void step_title(GameModel *m, uint8_t pressed) {
    if (pressed & (INPUT_START | INPUT_A)) {
        m->ui.guild_cursor = GUILD_OPTION_QUEST;
        m->scene = SCENE_GUILD;
    }
}

static void step_guild(GameModel *m, uint8_t pressed) {
#ifdef CAVE_NOIRE_ENHANCED
    if (pressed & INPUT_UP) {
        m->ui.guild_cursor = (m->ui.guild_cursor == GUILD_OPTION_QUEST)
            ? GUILD_OPTION_AUTO
            : (uint8_t)(m->ui.guild_cursor - 1u);
    } else if (pressed & INPUT_DOWN) {
        m->ui.guild_cursor = (m->ui.guild_cursor >= GUILD_OPTION_AUTO)
            ? GUILD_OPTION_QUEST
            : (uint8_t)(m->ui.guild_cursor + 1u);
    } else if ((pressed & (INPUT_LEFT | INPUT_RIGHT)) != 0u &&
               m->ui.guild_cursor == GUILD_OPTION_AUTO) {
        m->ui.auto_enabled = (uint8_t)(m->ui.auto_enabled ^ 1u);
    } else if (pressed & INPUT_A) {
        if (m->ui.guild_cursor == GUILD_OPTION_QUEST) {
            menu_ensure_default_name(&m->profile);
            if (m->quest.quest_type >= QUEST_MONSTER && m->quest.quest_type <= QUEST_FAIRY) {
                quest_map_pos_from_kind(m->quest.quest_type, &m->ui.map_row, &m->ui.map_col);
            } else {
                m->ui.map_row = 1u;
                m->ui.map_col = 0u;
            }
            m->scene = SCENE_QUEST_SELECT;
        } else if (m->ui.guild_cursor == GUILD_OPTION_CONFIG) {
            m->ui.config_option = CONFIG_OPT_EXIT;
            m->ui.config_confirm = CONFIG_CONFIRM_NONE;
            m->scene = SCENE_CONFIG_MENU;
        } else {
            m->ui.auto_enabled = (uint8_t)(m->ui.auto_enabled ^ 1u);
        }
    }
#else
    /* Exact Bank 1 $64DC / $6505 = {$42,$00,$01,$41}: UP/DOWN wrap between 0 (Quest) and 1 (Config). */
    if (pressed & (INPUT_UP | INPUT_DOWN)) {
        m->ui.guild_cursor = (m->ui.guild_cursor == GUILD_OPTION_QUEST)
            ? GUILD_OPTION_CONFIG
            : GUILD_OPTION_QUEST;
    } else if (pressed & INPUT_A) {
        if (m->ui.guild_cursor == GUILD_OPTION_QUEST) {
            /* Exact Bank 0 $07EE-$07F1: fill default name if blank, restore last quest cursor ($A007). */
            menu_ensure_default_name(&m->profile);
            if (m->quest.quest_type >= QUEST_MONSTER && m->quest.quest_type <= QUEST_FAIRY) {
                quest_map_pos_from_kind(m->quest.quest_type, &m->ui.map_row, &m->ui.map_col);
            } else {
                m->ui.map_row = 1u;
                m->ui.map_col = 0u;
            }
            m->scene = SCENE_QUEST_SELECT;
        } else {
            /* Exact Bank 0 $074D -> Bank 1 $67B0: enter 3-option Config submenu at option 1 (Exit). */
            m->ui.config_option = CONFIG_OPT_EXIT;
            m->ui.config_confirm = CONFIG_CONFIRM_NONE;
            m->scene = SCENE_CONFIG_MENU;
        }
    }
#endif
}

static void clear_profile_fields(PlayerProfile *profile) {
    uint8_t i;
    profile->avatar = AVATAR_PENTARO;
    for (i = 0u; i < MODEL_NAME_LEN; i++) {
        profile->name[i] = MODEL_NAME_CHAR_SPACE;
    }
    profile->name_len = 0u;
}

/* Exact Bank 1 $67FF-$6895 + Bank 0 $075C-$0781 Config submenu. */
static void step_config_menu(GameModel *m, uint8_t pressed) {
    if (m->ui.config_confirm == CONFIG_CONFIRM_NONE) {
        if (pressed & INPUT_UP) {
            if (m->ui.config_option > CONFIG_OPT_EXIT) {
                m->ui.config_option--;
            }
        } else if (pressed & INPUT_DOWN) {
            if (m->ui.config_option < CONFIG_OPT_ERASE) {
                m->ui.config_option++;
            }
        } else if (pressed & INPUT_A) {
            if (m->ui.config_option == CONFIG_OPT_EXIT) {
                m->ui.guild_cursor = GUILD_OPTION_QUEST;
                m->scene = SCENE_GUILD;
            } else {
                /* Options 2 (Rename) & 3 (Erase) prompt OK/NO defaulting to NO ($C02B=5). */
                m->ui.config_confirm = CONFIG_CONFIRM_NO;
            }
        } else if (pressed & INPUT_B) {
            m->ui.guild_cursor = GUILD_OPTION_QUEST;
            m->scene = SCENE_GUILD;
        }
        return;
    }

    /* Confirm prompt (OK=$C02B 4 / NO=$C02B 5) */
    if (pressed & INPUT_LEFT) {
        m->ui.config_confirm = CONFIG_CONFIRM_OK;
    } else if (pressed & INPUT_RIGHT) {
        m->ui.config_confirm = CONFIG_CONFIRM_NO;
    } else if (pressed & INPUT_B) {
        m->ui.config_confirm = CONFIG_CONFIRM_NONE;
        m->ui.guild_cursor = GUILD_OPTION_QUEST;
        m->scene = SCENE_GUILD;
    } else if (pressed & INPUT_A) {
        if (m->ui.config_confirm == CONFIG_CONFIRM_NO) {
            m->ui.config_confirm = CONFIG_CONFIRM_NONE;
            m->ui.guild_cursor = GUILD_OPTION_QUEST;
            m->scene = SCENE_GUILD;
        } else {
            /* Confirmed OK ($0778 Rename or $077E Erase All) -> enter Avatar Select ($6231). */
            clear_profile_fields(&m->profile);
            if (m->ui.config_option == CONFIG_OPT_ERASE) {
                uint8_t i;
                for (i = 0u; i < MODEL_QUEST_COUNT; i++) {
                    m->quest.unlocked_level[i] = 1u;
                    m->quest.selected_level[i] = 1u;
                }
                m->quest.quest_type = QUEST_MONSTER;
                m->quest.quest_level = 1u;
                m->quest.quest_target = 0u;
                m->ui.map_row = 1u;
                m->ui.map_col = 0u;
            }
            m->ui.config_confirm = CONFIG_CONFIRM_NONE;
            m->scene = SCENE_CONFIG_AVATAR;
        }
    }
}

/* Exact Bank 1 $6231-$629F: Left/Right picks Pentaro/Hinako, A enters Name Entry, B is no-op. */
static void step_config_avatar(GameModel *m, uint8_t pressed) {
    if (pressed & INPUT_RIGHT) {
        m->profile.avatar = AVATAR_HINAKO;
    } else if (pressed & INPUT_LEFT) {
        m->profile.avatar = AVATAR_PENTARO;
    } else if (pressed & INPUT_A) {
        uint8_t i;
        /* Exact Bank 1 $62DC: clear $C138..$C13F to $3A and reset $C53C=0 on Name Entry start. */
        for (i = 0u; i < MODEL_NAME_LEN; i++) {
            m->profile.name[i] = MODEL_NAME_CHAR_SPACE;
        }
        m->profile.name_len = 0u;
        m->ui.name_grid_row = 0u;
        m->ui.name_grid_col = 0u;
        m->scene = SCENE_CONFIG_NAME;
    }
}

/* Exact Bank 1 $6300-$63AE: 4x15 wrapping grid, $C53C cursor (0..7), exact B backspace, END ($3B) only. */
static void step_config_name(GameModel *m, uint8_t pressed) {
    /* Exact Call_000_3392 priority: RIGHT > LEFT > UP > DOWN > A > B (START ignored). */
    if (pressed & INPUT_RIGHT) {
        m->ui.name_grid_col = (uint8_t)((m->ui.name_grid_col + 1u) % NAME_GRID_COLS);
    } else if (pressed & INPUT_LEFT) {
        m->ui.name_grid_col = (m->ui.name_grid_col == 0u)
            ? (uint8_t)(NAME_GRID_COLS - 1u)
            : (uint8_t)(m->ui.name_grid_col - 1u);
    } else if (pressed & INPUT_UP) {
        m->ui.name_grid_row = (m->ui.name_grid_row == 0u)
            ? (uint8_t)(NAME_GRID_ROWS - 1u)
            : (uint8_t)(m->ui.name_grid_row - 1u);
    } else if (pressed & INPUT_DOWN) {
        m->ui.name_grid_row = (uint8_t)((m->ui.name_grid_row + 1u) % NAME_GRID_ROWS);
    } else if (pressed & INPUT_A) {
        uint8_t ch = menu_name_grid_char(m->ui.name_grid_row, m->ui.name_grid_col);
        if (ch == NAME_GRID_END_CODE) {
            /* Exact $63A9 + $07B4: leave blank $3A x 8 as-is for SRAM save ($0F20);
             * default name is applied later when entering Quest Select ($07EE / $6456).
             */
            m->ui.guild_cursor = GUILD_OPTION_QUEST;
            m->scene = SCENE_GUILD;
        } else {
            uint8_t pos = m->profile.name_len;
            if (pos >= MODEL_NAME_LEN) {
                pos = (uint8_t)(MODEL_NAME_LEN - 1u);
            }
            m->profile.name[pos] = ch;
            if (pos < (uint8_t)(MODEL_NAME_LEN - 1u)) {
                m->profile.name_len = (uint8_t)(pos + 1u);
            } else {
                m->profile.name_len = (uint8_t)(MODEL_NAME_LEN - 1u);
            }
        }
    } else if (pressed & INPUT_B) {
        uint8_t pos = m->profile.name_len;
        if (pos == 0u) {
            /* Exact $6385: ret z (no-op at cursor 0; B never exits Name Entry). */
            return;
        }
        if (pos >= (uint8_t)(MODEL_NAME_LEN - 1u) &&
            m->profile.name[MODEL_NAME_LEN - 1u] != MODEL_NAME_CHAR_SPACE) {
            /* Exact $639D: if at slot 7 and slot 7 non-space, clear slot 7 and stay at 7. */
            m->profile.name[MODEL_NAME_LEN - 1u] = MODEL_NAME_CHAR_SPACE;
            m->profile.name_len = (uint8_t)(MODEL_NAME_LEN - 1u);
        } else {
            /* Exact $638A: clear [pos], decrement pos, clear [pos]. */
            if (pos >= MODEL_NAME_LEN) {
                pos = (uint8_t)(MODEL_NAME_LEN - 1u);
            }
            m->profile.name[pos] = MODEL_NAME_CHAR_SPACE;
            pos--;
            m->profile.name[pos] = MODEL_NAME_CHAR_SPACE;
            m->profile.name_len = pos;
        }
    }
}

static void step_quest_select(GameModel *m, uint8_t pressed) {
    /* Exact Bank 1 $6040-$608D: B is a no-op in Quest Select ($6053 -> $6055 ret). */
    if (pressed & INPUT_RIGHT) {
        m->ui.map_col = 1u;
    } else if (pressed & INPUT_LEFT) {
        m->ui.map_col = 0u;
    } else if (pressed & INPUT_UP) {
        m->ui.map_row = 0u;
    } else if (pressed & INPUT_DOWN) {
        m->ui.map_row = 1u;
    } else if (pressed & INPUT_A) {
        m->quest.quest_type = quest_kind_from_map_pos(m->ui.map_row, m->ui.map_col);
        m->scene = SCENE_LEVEL_SELECT;
    }
}

static void step_level_select(GameModel *m, uint8_t pressed) {
    uint8_t qidx = (uint8_t)(m->quest.quest_type - 1u);
    uint8_t max_lvl = m->quest.unlocked_level[qidx];
    if (max_lvl > MODEL_MAX_LEVEL) {
        max_lvl = MODEL_MAX_LEVEL;
    }
    if (pressed & INPUT_UP) {
        if (m->quest.selected_level[qidx] < max_lvl) {
            m->quest.selected_level[qidx]++;
        }
    } else if (pressed & INPUT_DOWN) {
        if (m->quest.selected_level[qidx] > 1u) {
            m->quest.selected_level[qidx]--;
        }
    } else if (pressed & INPUT_A) {
        m->quest.quest_level = m->quest.selected_level[qidx];
        m->quest.quest_target = quest_target_for(m->quest.quest_type, m->quest.quest_level);
        m->ui.confirm_cursor = CONFIRM_OPTION_OK;
        m->scene = SCENE_QUEST_CONFIRM;
    } else if (pressed & INPUT_B) {
        m->scene = SCENE_QUEST_SELECT;
    }
}

static void step_quest_confirm(GameModel *m, uint8_t pressed) {
    if (pressed & INPUT_LEFT) {
        m->ui.confirm_cursor = CONFIRM_OPTION_OK;
    } else if (pressed & INPUT_RIGHT) {
        m->ui.confirm_cursor = CONFIRM_OPTION_NO;
    } else if (pressed & INPUT_B) {
        m->scene = SCENE_QUEST_SELECT;
    } else if (pressed & INPUT_A) {
        if (m->ui.confirm_cursor == CONFIRM_OPTION_OK) {
            m->stats = base_stats_for_level(m->quest.quest_level);
            m->current_floor = 1u;
            m->dungeon.turn_count = 0u;
            m->dungeon.quest_complete = 0u;
            m->dungeon.quest_progress = 0u;
            m->dungeon.run_outcome = RUN_ACTIVE;
            memset(&m->combat, 0, sizeof(m->combat));
            m->combat.fairy_cage_under_tile = TILE_FLOOR;
            m->scene = SCENE_CHARACTER_SHEET;
        } else {
            m->scene = SCENE_QUEST_SELECT;
        }
    }
}

static void step_character_sheet(GameModel *m, uint8_t pressed) {
    if (pressed & INPUT_A) {
        menu_roll_starting_inventory(m);
        m->ui.loadout_revealed = 0u;
        m->ui.loadout_timer = MODEL_LOADOUT_STEP_TICKS;
        m->scene = SCENE_ITEM_LOADOUT;
    }
}

static void step_item_loadout(GameModel *m, uint8_t pressed) {
    if (m->ui.loadout_revealed < MODEL_STARTING_ITEMS) {
        if (m->ui.loadout_timer > 0u) {
            m->ui.loadout_timer--;
        }
        if (m->ui.loadout_timer == 0u) {
            m->ui.loadout_revealed++;
            m->ui.loadout_timer = MODEL_LOADOUT_STEP_TICKS;
        }
    } else if (pressed & INPUT_A) {
        m->scene = SCENE_DUNGEON_READY;
    }
}

static void step_dungeon_ready(GameModel *m, uint8_t pressed) {
    /* Step 3.2 will hand off into dungeon gameplay here; Start returns to Guild. */
    if (pressed & INPUT_START) {
        m->ui.guild_cursor = GUILD_OPTION_QUEST;
        m->scene = SCENE_GUILD;
    }
}

bool menu_step(GameModel *m, uint8_t pressed) {
    uint8_t prev_scene = m->scene;
    m->ui.frame_ticks++;

    switch (m->scene) {
        case SCENE_TITLE:           step_title(m, pressed);           break;
        case SCENE_GUILD:           step_guild(m, pressed);           break;
        case SCENE_CONFIG_MENU:     step_config_menu(m, pressed);     break;
        case SCENE_CONFIG_AVATAR:   step_config_avatar(m, pressed);   break;
        case SCENE_CONFIG_NAME:     step_config_name(m, pressed);     break;
        case SCENE_QUEST_SELECT:    step_quest_select(m, pressed);    break;
        case SCENE_LEVEL_SELECT:    step_level_select(m, pressed);    break;
        case SCENE_QUEST_CONFIRM:   step_quest_confirm(m, pressed);   break;
        case SCENE_CHARACTER_SHEET: step_character_sheet(m, pressed); break;
        case SCENE_ITEM_LOADOUT:    step_item_loadout(m, pressed);    break;
        case SCENE_DUNGEON_READY:   step_dungeon_ready(m, pressed);   break;
        case SCENE_DUNGEON:         step_dungeon_ready(m, pressed);   break;
        default:                    m->scene = SCENE_TITLE;           break;
    }

    return m->scene != prev_scene;
}
