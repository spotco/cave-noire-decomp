/*
 * Cave Noire — GBDK Hardware View Layer for Menus (c_src/menu_view.c)
 *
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

static void set_oam_sprite(uint8_t idx, uint8_t y, uint8_t x, uint8_t tile, uint8_t attr) {
    set_sprite_tile(idx, tile);
    set_sprite_prop(idx, attr);
    move_sprite(idx, x, y);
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
    /* Provenance: Bank 1 $64AF/$64C5/$64CD (8x16 pointing hand sprite pair) */
    uint8_t y = (m->ui.guild_cursor == GUILD_OPTION_QUEST) ? 0x28u : 0x40u;
    set_oam_sprite(0u, y, 0x20u, 0x00u, 0x00u);
    set_oam_sprite(1u, y, 0x28u, 0x02u, 0x00u);
}

static void draw_quest_select_sprites(const GameModel *m) {
    uint8_t qkind = (m->ui.map_row == 0u)
        ? ((m->ui.map_col == 0u) ? QUEST_GOLD : QUEST_ORB)
        : ((m->ui.map_col == 0u) ? QUEST_MONSTER : QUEST_FAIRY);
    uint8_t qidx = (uint8_t)(qkind - 1u);
    uint8_t lvl = m->quest.selected_level[qidx];
    uint8_t blink_hide = (uint8_t)((m->ui.frame_ticks & 0x10u) != 0u);
    uint8_t i;

    for (i = 0; i < 4u; i++) {
        if (m->scene == SCENE_QUEST_SELECT && blink_hide) {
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

    /* Quest digit & Level digit at bottom (Provenance: Bank 1 $5FBE-$5FD0) */
    set_oam_sprite(4u, 0x8Eu, 0x48u, (uint8_t)(qkind * 2u), 0x00u);
    set_oam_sprite(5u, 0x8Eu, 0x88u, (uint8_t)(lvl * 2u), 0x00u);

    if (m->scene == SCENE_LEVEL_SELECT && blink_hide) {
        move_sprite(6u, 0u, 0u);
    } else {
        uint8_t cx = (m->scene == SCENE_LEVEL_SELECT) ? 0x88u : 0x48u;
        set_oam_sprite(6u, 0x82u, cx, 0x18u, 0x00u);
    }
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
        uint8_t cx = (m->ui.confirm_cursor == CONFIRM_OPTION_OK) ? 0x36u : 0x56u;
        set_oam_sprite(4u, 0x78u, cx, 0x18u, 0x00u);
        set_oam_sprite(5u, 0x78u, (uint8_t)(cx + 8u), 0x1Au, 0x00u);
    }
}

static void draw_character_sheet_name_bg(const GameModel *m) {
    /* Draw 8x16 player name into top-left box of Character Sheet ($9842/$9862)
     * Provenance: Bank 3 $6DD1 (tile = 0x80 + ch*2 top, +1 bottom; 0x3A = space -> 0x00).
     */
    uint8_t *row_top = (uint8_t *)0x9842u;
    uint8_t *row_bot = (uint8_t *)0x9862u;
    uint8_t i;
    for (i = 0; i < MODEL_NAME_LEN; i++) {
        uint8_t ch = m->profile.name[i];
        if (ch == MODEL_NAME_CHAR_SPACE) {
            row_top[i] = 0x00u;
            row_bot[i] = 0x00u;
        } else {
            uint8_t tile = (uint8_t)(0x80u + (ch << 1));
            row_top[i] = tile;
            row_bot[i] = (uint8_t)(tile + 1u);
        }
    }
}

static void draw_character_sheet_sprites(const GameModel *m) {
    /* Provenance: Bank 3 $7D27 (HP, MaxHP, Atk, Def, Luck digit sprite coordinates) */
    draw_two_digit_sprites(0u, 0x40u, 0x30u, 0x38u, m->stats.hp,      0x10u);
    draw_two_digit_sprites(2u, 0x40u, 0x48u, 0x50u, m->stats.max_hp,  0x10u);
    draw_two_digit_sprites(4u, 0x60u, 0x40u, 0x48u, m->stats.attack,  0x10u);
    draw_two_digit_sprites(6u, 0x80u, 0x40u, 0x48u, m->stats.defense, 0x10u);
    draw_two_digit_sprites(8u, 0x60u, 0x88u, 0x90u, m->stats.lucky,   0x10u);
}

static void draw_item_loadout_sprites(const GameModel *m) {
    /* Provenance: Bank 3 $7EA3 (exact X positions 0x20, 0x40, 0x60, 0x80) */
    uint8_t i;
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
}

void menu_view_enter_scene(const GameModel *m) {
    switch (m->scene) {
        case SCENE_TITLE:
            gfx_load_title_banner_screen();
            break;
        case SCENE_GUILD:
        case SCENE_CONFIG_MENU:
            gfx_load_guild_screen();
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
            core_lcd_off();
            draw_character_sheet_name_bg(m);
            core_lcd_on();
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
