/*
 * Cave Noire — GBDK Hardware View Layer for Menus (c_src/menu_view.c)
 *
 * Compiled into ROM Bank 14 (-Wf-bo14) to keep ROM Bank 0 lean.
 * Keeps all GBDK OAM / sprite / VRAM rendering isolated from menu_logic.c.
 */

#include <gb/gb.h>
#include <stdint.h>
#include "core.h"
#include "gfx_loader.h"
#include "menu_logic.h"
#include "menu_view.h"

/* Quest Select 4-corner bracket OAM templates (Provenance: Bank 1 $5FE8):
 *   Index 0 = Monster (bottom-left), 1 = Gold (top-left),
 *   2 = Orb (top-right),             3 = Fairy (bottom-right)
 */
static const uint8_t QUEST_BRACKET_OAM[4][4][4] = {
    /* 0: Monster */ { {0x60,0x20,0x16,0x00}, {0x60,0x38,0x16,0x20}, {0x70,0x20,0x16,0x40}, {0x70,0x38,0x16,0x60} },
    /* 1: Gold    */ { {0x38,0x10,0x16,0x00}, {0x38,0x28,0x16,0x20}, {0x48,0x10,0x16,0x40}, {0x48,0x28,0x16,0x60} },
    /* 2: Orb     */ { {0x38,0x78,0x16,0x00}, {0x38,0x90,0x16,0x20}, {0x48,0x78,0x16,0x40}, {0x48,0x90,0x16,0x60} },
    /* 3: Fairy   */ { {0x60,0x70,0x16,0x00}, {0x60,0x88,0x16,0x20}, {0x70,0x70,0x16,0x40}, {0x70,0x88,0x16,0x60} }
};

/* English Quest Confirm target digit positions (Provenance: Bank 1 $6211-$6230 EN):
 *   { y, x_tens, x_ones } per quest_type 1..4
 */
static const uint8_t CONFIRM_TARGET_POS[4][3] = {
    /* 1: Monster ("Slay N monsters.") */ { 0x50u, 0x5Au, 0x62u },
    /* 2: Gold    ("Get N gold.")      */ { 0x58u, 0x58u, 0x60u },
    /* 3: Orb     ("Find N orbs.")     */ { 0x60u, 0x44u, 0x4Cu },
    /* 4: Fairy   ("Rescue N fairies.")*/ { 0x60u, 0x48u, 0x50u }
};

/* Exact Bank 1 $68D2 Config submenu pointing hand cursor OAM (cursor 1..5). */
static const uint8_t CONFIG_CURSOR_OAM[6][8] = {
    /* 0: unused */ { 0x00u, 0x00u, 0x00u, 0x00u, 0x00u, 0x00u, 0x00u, 0x00u },
    /* 1: Exit   */ { 0x30u, 0x28u, 0x00u, 0x00u, 0x30u, 0x30u, 0x02u, 0x00u },
    /* 2: Rename */ { 0x48u, 0x28u, 0x00u, 0x00u, 0x48u, 0x30u, 0x02u, 0x00u },
    /* 3: Erase  */ { 0x60u, 0x28u, 0x00u, 0x00u, 0x60u, 0x30u, 0x02u, 0x00u },
    /* 4: OK     */ { 0x80u, 0x28u, 0x00u, 0x00u, 0x80u, 0x30u, 0x02u, 0x00u },
    /* 5: NO     */ { 0x80u, 0x58u, 0x00u, 0x00u, 0x80u, 0x60u, 0x02u, 0x00u }
};

/* Exact Bank 1 $62C4 Avatar select OAM (6 sprites: arrow + Pentaro + Hinako). */
static const uint8_t AVATAR_BASE_OAM[6][4] = {
    { 0x20u, 0x18u, 0x06u, 0x00u },
    { 0x20u, 0x20u, 0x08u, 0x00u },
    { 0x20u, 0x30u, 0x6Cu, 0x10u },
    { 0x20u, 0x38u, 0x6Eu, 0x10u },
    { 0x20u, 0x70u, 0x7Cu, 0x10u },
    { 0x20u, 0x78u, 0x7Eu, 0x10u }
};

/* Exact Bank 1 $6443 / $6447 Name Entry 4x15 grid cursor pixel coordinates. */
static const uint8_t NAME_GRID_Y[4]  = { 0x58u, 0x68u, 0x78u, 0x88u };
static const uint8_t NAME_GRID_X[15] = {
    0x18u, 0x20u, 0x28u, 0x30u, 0x38u,
    0x48u, 0x50u, 0x58u, 0x60u, 0x68u,
    0x78u, 0x80u, 0x88u, 0x90u, 0x98u
};

static void set_oam_sprite(uint8_t idx, uint8_t y, uint8_t x, uint8_t tile, uint8_t attr) {
    set_sprite_tile(idx, tile);
    set_sprite_prop(idx, attr);
    move_sprite(idx, x, y);
}

static void hide_oam_from(uint8_t first) {
    uint8_t i;
    for (i = first; i < 40u; i++) {
        move_sprite(i, 0u, 0u);
    }
}

static void draw_two_digit_sprites(uint8_t s0, uint8_t y, uint8_t x0, uint8_t x1, uint8_t val, uint8_t attr) {
    uint8_t tens = (uint8_t)(val / 10u);
    uint8_t ones = (uint8_t)(val % 10u);
    if (tens > 0u) {
        set_oam_sprite(s0, y, x0, (uint8_t)(tens * 2u), attr);
    } else {
        move_sprite(s0, 0u, 0u);
    }
    set_oam_sprite((uint8_t)(s0 + 1u), y, x1, (uint8_t)(ones * 2u), attr);
}

static void draw_guild_sprites(const GameModel *m) {
#ifdef CAVE_NOIRE_ENHANCED
    /* Enhanced Guild Menu: 3 rows (Quest y=0x20, Config y=0x30, Auto y=0x40)
     * plus 8x16 OBJ ':ON' (0x20/0x22) / ':OFF' (0x24/0x26) at x=0x48/0x50.
     */
    static const uint8_t ENH_GUILD_Y[3] = { 0x20u, 0x30u, 0x40u };
    uint8_t idx = (m->ui.guild_cursor <= GUILD_OPTION_AUTO) ? m->ui.guild_cursor : 0u;
    uint8_t y = ENH_GUILD_Y[idx];
    uint8_t st = (m->ui.auto_enabled != 0u) ? 0x20u : 0x24u;
    set_oam_sprite(0u, y, 0x20u, 0x00u, 0x00u);
    set_oam_sprite(1u, y, 0x28u, 0x02u, 0x00u);
    set_oam_sprite(2u, 0x40u, 0x48u, st, 0x00u);
    set_oam_sprite(3u, 0x40u, 0x50u, (uint8_t)(st + 2u), 0x00u);
    hide_oam_from(4u);
#else
    /* Provenance: Bank 1 $64AF/$64C5/$64CD (8x16 pointing hand sprite pair) */
    uint8_t y = (m->ui.guild_cursor == GUILD_OPTION_QUEST) ? 0x28u : 0x40u;
    set_oam_sprite(0u, y, 0x20u, 0x00u, 0x00u);
    set_oam_sprite(1u, y, 0x28u, 0x02u, 0x00u);
    hide_oam_from(2u);
#endif
}

static void draw_config_menu_sprites(const GameModel *m) {
    /* Provenance: Call_001_67e3 (Bank 1 $6896 68B sprite-text + $68D2 cursor) */
    uint8_t text_oam[68];
    uint8_t cid;
    uint8_t i;

    gfx_read_bank1_sprite_text_oam(text_oam);
    for (i = 0u; i < 17u; i++) {
        const uint8_t *e = &text_oam[i * 4u];
        set_oam_sprite(i, e[0], e[1], e[2], e[3]);
    }

    if (m->ui.config_confirm == CONFIG_CONFIRM_OK) {
        cid = 4u;
    } else if (m->ui.config_confirm == CONFIG_CONFIRM_NO) {
        cid = 5u;
    } else if (m->ui.config_option >= CONFIG_OPT_EXIT && m->ui.config_option <= CONFIG_OPT_ERASE) {
        cid = m->ui.config_option;
    } else {
        cid = 1u;
    }
    set_oam_sprite(17u, CONFIG_CURSOR_OAM[cid][0], CONFIG_CURSOR_OAM[cid][1],
                        CONFIG_CURSOR_OAM[cid][2], CONFIG_CURSOR_OAM[cid][3]);
    set_oam_sprite(18u, CONFIG_CURSOR_OAM[cid][4], CONFIG_CURSOR_OAM[cid][5],
                        CONFIG_CURSOR_OAM[cid][6], CONFIG_CURSOR_OAM[cid][7]);
    hide_oam_from(19u);
}

static void draw_config_avatar_sprites(const GameModel *m) {
    /* Provenance: Bank 1 $62A4 / $62C4 */
    uint8_t i;
    for (i = 0u; i < 6u; i++) {
        uint8_t attr = AVATAR_BASE_OAM[i][3];
        if ((m->profile.avatar == 0u && (i == 2u || i == 3u)) ||
            (m->profile.avatar != 0u && (i == 4u || i == 5u))) {
            attr = 0x00u;
        }
        set_oam_sprite(i, AVATAR_BASE_OAM[i][0], AVATAR_BASE_OAM[i][1], AVATAR_BASE_OAM[i][2], attr);
    }
    hide_oam_from(6u);
}

static void draw_config_name_sprites(const GameModel *m) {
    /* Provenance: Bank 1 $6303 ($62A4) + Call_001_63af ($643B + $640F) */
    uint8_t row = (m->ui.name_grid_row < 4u) ? m->ui.name_grid_row : 0u;
    uint8_t col = (m->ui.name_grid_col < 15u) ? m->ui.name_grid_col : 0u;
    uint8_t gy  = NAME_GRID_Y[row];
    uint8_t gx  = NAME_GRID_X[col];
    uint8_t nlen = (m->profile.name_len < MODEL_NAME_LEN) ? m->profile.name_len : (MODEL_NAME_LEN - 1u);
    uint8_t i;

    /* Slots 0..1: Name-row pointer arrow ($643B) */
    set_oam_sprite(0u, 0x38u, 0x28u, 0x06u, 0x00u);
    set_oam_sprite(1u, 0x38u, 0x30u, 0x08u, 0x00u);

    /* Slots 2..5: Both avatar portraits ($62C4, active avatar attr=0x00) */
    for (i = 2u; i < 6u; i++) {
        uint8_t attr = AVATAR_BASE_OAM[i][3];
        if ((m->profile.avatar == 0u && (i == 2u || i == 3u)) ||
            (m->profile.avatar != 0u && (i == 4u || i == 5u))) {
            attr = 0x00u;
        }
        set_oam_sprite(i, AVATAR_BASE_OAM[i][0], AVATAR_BASE_OAM[i][1], AVATAR_BASE_OAM[i][2], attr);
    }

    /* Slots 6..7: Grid cursor pair ($DA18/$DA1C) */
    set_oam_sprite(6u, gy, gx,                0x00u, 0x00u);
    set_oam_sprite(7u, gy, (uint8_t)(gx + 8u), 0x02u, 0x00u);

    /* Slot 8: Active character underline ($DA20) */
    set_oam_sprite(8u, 0x48u, (uint8_t)(0x38u + (uint8_t)(nlen << 3)), 0x04u, 0x00u);

    /* Slots 9..16: 8 typed player name characters ($DA24..$DA43) */
    for (i = 0u; i < MODEL_NAME_LEN; i++) {
        uint8_t ch = m->profile.name[i];
        if (ch == MODEL_NAME_CHAR_SPACE) {
            move_sprite((uint8_t)(9u + i), 0u, 0u);
        } else {
            set_oam_sprite(
                (uint8_t)(9u + i),
                0x38u,
                (uint8_t)(0x38u + (uint8_t)(i << 3)),
                (uint8_t)(0x80u + (uint8_t)(ch << 1)),
                0x00u
            );
        }
    }
    hide_oam_from(17u);
}

static void draw_quest_select_sprites(const GameModel *m) {
    uint8_t qkind = (m->ui.map_row == 0u)
        ? ((m->ui.map_col == 0u) ? QUEST_GOLD : QUEST_ORB)
        : ((m->ui.map_col == 0u) ? QUEST_MONSTER : QUEST_FAIRY);
    uint8_t qidx = (uint8_t)(qkind - 1u);
    uint8_t lvl = m->quest.selected_level[qidx];
    /* Exact ASM Bank 1 $5F7D / $6030: 4-corner bracket blinks every 16 VBlanks
     * in BOTH Quest Select and Level Select; bottom arrow stays solid and shifts
     * from X=0x18/0x20 (Quest Select) to X=0x58/0x60 (Level Select).
     */
    uint8_t blink_hide = (uint8_t)(((uint8_t)sys_time & 0x10u) != 0u);
    uint8_t arrow_x = (m->scene == SCENE_LEVEL_SELECT) ? 0x58u : 0x18u;
    uint8_t i;

    for (i = 0; i < 4u; i++) {
        if (blink_hide) {
            move_sprite(i, 0u, 0u);
        } else {
            set_oam_sprite(
                i,
                QUEST_BRACKET_OAM[qidx][i][0],
                QUEST_BRACKET_OAM[qidx][i][1],
                QUEST_BRACKET_OAM[qidx][i][2],
                QUEST_BRACKET_OAM[qidx][i][3]
            );
        }
    }

    /* Quest digit & Level digit at bottom (Provenance: Bank 1 $5FBE-$5FD0, $6030) */
    set_oam_sprite(4u, 0x90u, 0x48u, (uint8_t)(qkind * 2u), 0x10u);
    set_oam_sprite(5u, 0x90u, 0x88u, (uint8_t)(lvl * 2u), 0x10u);
    set_oam_sprite(6u, 0x90u, arrow_x,                0x1Cu, 0x00u);
    set_oam_sprite(7u, 0x90u, (uint8_t)(arrow_x + 8u), 0x1Eu, 0x00u);
    hide_oam_from(8u);
}

static void draw_quest_confirm_sprites(const GameModel *m) {
    uint8_t q = m->quest.quest_type;
    uint8_t qidx = (q >= 1u && q <= 4u) ? (uint8_t)(q - 1u) : 0u;
    uint8_t lvl = m->quest.quest_level;
    uint8_t tgt = m->quest.quest_target;

    /* Quest & Level digits (Provenance: Bank 1 $6201 EN) */
    set_oam_sprite(0u, 0x38u, 0x54u, (uint8_t)(q * 2u), 0x10u);
    set_oam_sprite(1u, 0x38u, 0x84u, (uint8_t)(lvl * 2u), 0x10u);

    /* Target digits in exact English sentence gap (Provenance: Bank 1 $6211-$6230 EN) */
    draw_two_digit_sprites(
        2u,
        CONFIRM_TARGET_POS[qidx][0],
        CONFIRM_TARGET_POS[qidx][1],
        CONFIRM_TARGET_POS[qidx][2],
        tgt,
        0x10u
    );

    /* OK / NO hand cursor (2-sprite pair, Provenance: Bank 1 $6209) */
    {
        uint8_t cx = (m->ui.confirm_cursor == CONFIRM_OPTION_OK) ? 0x38u : 0x58u;
        set_oam_sprite(4u, 0x78u, cx, 0x18u, 0x00u);
        set_oam_sprite(5u, 0x78u, (uint8_t)(cx + 8u), 0x1Au, 0x00u);
    }
    hide_oam_from(6u);
}

static void draw_character_sheet_sprites(const GameModel *m) {
    /* Provenance: Bank 3 $7D27 (HP, MaxHP, Atk, Def, Luck digit sprites),
     * Bank 3 $6DD1 (player name OAM at Y=32, X=24+i*8, tile=0x80+ch*2),
     * status footer icon (0x16/0x18), and Bank 1 $5E2B/$5E84 portrait eye blink
     * cycling {$70, $78, $74, $7C} every 32f.
     */
    static const uint8_t CHAR_EYE_TILES[4] = { 0x70u, 0x78u, 0x74u, 0x7Cu };
    uint8_t et = CHAR_EYE_TILES[((uint8_t)sys_time >> 5) & 3u];
    uint8_t sidx = 14u;
    uint8_t i;
    draw_two_digit_sprites(0u, 0x40u, 0x30u, 0x38u, m->stats.hp,      0x10u);
    draw_two_digit_sprites(2u, 0x40u, 0x48u, 0x50u, m->stats.max_hp,  0x10u);
    draw_two_digit_sprites(4u, 0x60u, 0x40u, 0x48u, m->stats.attack,  0x10u);
    draw_two_digit_sprites(6u, 0x80u, 0x40u, 0x48u, m->stats.defense, 0x10u);
    draw_two_digit_sprites(8u, 0x60u, 0x88u, 0x90u, m->stats.lucky,   0x10u);
    set_oam_sprite(10u, 0x80u, 0x88u, 0x16u, 0x00u);
    set_oam_sprite(11u, 0x80u, 0x90u, 0x18u, 0x00u);
    set_oam_sprite(12u, 0x2Cu, 0x7Cu, et, 0x00u);
    set_oam_sprite(13u, 0x2Cu, 0x84u, (uint8_t)(et + 2u), 0x00u);
    for (i = 0u; i < MODEL_NAME_LEN; i++) {
        uint8_t ch = m->profile.name[i];
        if (ch != MODEL_NAME_CHAR_SPACE) {
            set_oam_sprite(sidx++, 0x20u, (uint8_t)(0x18u + (uint8_t)(i << 3)), (uint8_t)(0x80u + (ch << 1)), 0x00u);
        }
    }
    hide_oam_from(sidx);
}

static void draw_item_loadout_sprites(const GameModel *m) {
    /* Provenance: Bank 3 $7EA3 (item icons at X=0x20,0x40,0x60,0x80;
     * standing avatar 4-sprite metasprite before the blessing tree at Y=0x78/0x88, X=0x50/0x58).
     */
    uint8_t i;
    uint8_t av_base = (m->profile.avatar == 0u) ? 0x80u : 0x88u;
    for (i = 0; i < MODEL_STARTING_ITEMS; i++) {
        uint8_t s0 = (uint8_t)(i * 2u);
        uint8_t s1 = (uint8_t)(s0 + 1u);
        if (i < m->ui.loadout_revealed && m->inventory[i] != ITEM_NONE) {
            uint8_t base_tile = (uint8_t)((m->inventory[i] - 1u) * 4u);
            uint8_t x = (uint8_t)(0x20u + i * 0x20u);
            set_oam_sprite(s0, 0x58u, x, base_tile, 0x00u);
            set_oam_sprite(s1, 0x58u, (uint8_t)(x + 8u), (uint8_t)(base_tile + 2u), 0x00u);
        } else {
            move_sprite(s0, 0u, 0u);
            move_sprite(s1, 0u, 0u);
        }
    }
    set_oam_sprite(8u,  0x78u, 0x50u, av_base,                  0x00u);
    set_oam_sprite(9u,  0x88u, 0x50u, (uint8_t)(av_base + 2u),  0x00u);
    set_oam_sprite(10u, 0x78u, 0x58u, (uint8_t)(av_base + 4u),  0x00u);
    set_oam_sprite(11u, 0x88u, 0x58u, (uint8_t)(av_base + 6u),  0x00u);
    hide_oam_from(12u);
}

static void write_stats_col_bg(uint16_t base_addr, const uint8_t vals[10]) {
    uint8_t l;
    for (l = 0u; l < 10u; l++) {
        uint8_t *dst = (uint8_t *)(base_addr + ((uint16_t)l << 5));
        uint8_t v = (vals[l] > 99u) ? 99u : vals[l];
        dst[0] = (uint8_t)(0x9Eu + (uint8_t)(v / 10u));
        dst[1] = (uint8_t)(0x9Eu + (uint8_t)(v % 10u));
    }
}

void menu_view_enter_guild_stats(
    uint8_t page,
    const uint8_t clears[4][10],
    const uint8_t attempts[4][10]
) {
    uint8_t q0 = (page != 0u) ? 2u : 0u; /* 0 -> Q1&Q2, 2 -> Q3&Q4 */
    uint8_t l;

    gfx_load_guild_stats_screen();
    /* Level numbers 1..9 at $98E3, stride $20 (exact Bank 1 $7838) */
    for (l = 0u; l < 9u; l++) {
        *(uint8_t *)(0x98E3u + ((uint16_t)l << 5)) = (uint8_t)(0x9Fu + l);
    }
    /* Quest headers at $988B and $9891 */
    *(uint8_t *)0x988Bu = (uint8_t)(0x9Fu + q0);
    *(uint8_t *)0x9891u = (uint8_t)(0xA0u + q0);

    write_stats_col_bg(0x98E7u, clears[q0]);
    write_stats_col_bg(0x98EAu, attempts[q0]);
    write_stats_col_bg(0x98EDu, clears[q0 + 1u]);
    write_stats_col_bg(0x98F0u, attempts[q0 + 1u]);
    core_lcd_on();
}

void menu_view_enter_scene(const GameModel *m) {
    switch (m->scene) {
        case SCENE_TITLE:
            gfx_load_title_banner_screen();
            break;
        case SCENE_GUILD:
            gfx_load_guild_screen();
            break;
        case SCENE_CONFIG_MENU:
            gfx_load_config_menu_screen();
            break;
        case SCENE_CONFIG_AVATAR:
        case SCENE_CONFIG_NAME:
            gfx_load_name_entry_screen();
            break;
        case SCENE_QUEST_SELECT:
        case SCENE_LEVEL_SELECT:
            gfx_load_quest_select_screen();
            break;
        case SCENE_QUEST_CONFIRM:
            gfx_load_quest_confirm_screen_for(m->quest.quest_type);
            break;
        case SCENE_CHARACTER_SHEET:
            gfx_load_character_sheet_screen(m->profile.avatar);
            break;
        case SCENE_ITEM_LOADOUT:
        case SCENE_DUNGEON_READY:
            gfx_load_item_loadout_screen();
            break;
        default:
            gfx_load_guild_screen();
            break;
    }
    menu_view_update_sprites(m);
}

void menu_view_update_sprites(const GameModel *m) {
    switch (m->scene) {
        case SCENE_GUILD:
            draw_guild_sprites(m);
            break;
        case SCENE_CONFIG_MENU:
            draw_config_menu_sprites(m);
            break;
        case SCENE_CONFIG_AVATAR:
            draw_config_avatar_sprites(m);
            break;
        case SCENE_CONFIG_NAME:
            draw_config_name_sprites(m);
            break;
        case SCENE_QUEST_SELECT:
        case SCENE_LEVEL_SELECT:
            draw_quest_select_sprites(m);
            break;
        case SCENE_QUEST_CONFIRM:
            draw_quest_confirm_sprites(m);
            break;
        case SCENE_CHARACTER_SHEET:
            draw_character_sheet_sprites(m);
            break;
        case SCENE_ITEM_LOADOUT:
        case SCENE_DUNGEON_READY:
            draw_item_loadout_sprites(m);
            break;
        default:
            break;
    }
}
