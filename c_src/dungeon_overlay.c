/*
 * Cave Noire — Dungeon Item Menu & Popup View Layer (c_src/dungeon_overlay.c)
 *
 * Compiled into ROM Bank 14 (-Wf-bo14). Calls Bank 0 primitives in gfx_loader.c,
 * core.c, and GBDK OAM helpers.
 *
 * Provenance:
 *   - Item Menu ($C125=2/3) : Bank 1 $4DBF, Bank 0 $1ABB/$1AC7/$1AD3/$38FD/$3A33/$3A50/$3A8F
 *   - Gold Popup ($C125=4)  : Bank 1 $5003, Bank 0 $1AF2/$3919
 *   - Item Popup ($C125=5)  : Bank 1 $503F, Bank 0 $1B16/$392C/$3ACA/$3AED
 *   - Stat Popup ($C125=$0E): Bank 1 $5D75, Bank 0 $1B5D, Bank 3 $6DD1/$7D27
 *   - Orb Scan  ($C125=$18) : Bank 1 $661E, Bank 0 $1C6D
 */

#include <gb/gb.h>
#include <stdint.h>
#include "core.h"
#include "gfx_loader.h"
#include "dungeon_overlay.h"
#include "gen/assets_en.h"

/* Exact Bank 1 $5E84 resting portrait eye blink tiles (cycles every 32f). */
static const uint8_t STATUS_EYE_TILES[4] = { 0x70u, 0x78u, 0x74u, 0x7Cu };

/* Exact Bank 3 $6D6D..$6D8C Quest Clear progress digit X positions {tens_x, ones_x} for Q1..Q4. */
static const uint8_t QC_DIGIT_X[4][2] = {
    { 0x3Cu, 0x44u },
    { 0x54u, 0x5Cu },
    { 0x46u, 0x52u },
    { 0x48u, 0x50u }
};

/* Exact settled Q3 (Orb) hero final X for quest_progress 1..9 (Bank1_6DF0..$6EA8). */
static const uint8_t QC_Q3_HERO_X[9] = {
    0x5Fu, 0x67u, 0x70u, 0x78u, 0x80u, 0x88u, 0x90u, 0x98u, 0xA0u
};

/* Exact settled Q4 (Fairy) rescued fairy final (Y, X) positions from Bank 3 $6F4C
 * trajectory tables (flattened for counts n=1..9, start index = n*(n-1)/2).
 */
static const uint8_t QC_Q4_FAIRY_START[9] = {
    0u, 1u, 3u, 6u, 10u, 15u, 21u, 28u, 36u
};
static const uint8_t QC_Q4_FAIRY_POS[45][2] = {
    /* n=1 */ { 0x58u, 0x50u },
    /* n=2 */ { 0x58u, 0x3Fu }, { 0x58u, 0x60u },
    /* n=3 */ { 0x58u, 0x3Fu }, { 0x58u, 0x60u }, { 0x68u, 0x50u },
    /* n=4 */ { 0x59u, 0x1Fu }, { 0x58u, 0x3Fu }, { 0x58u, 0x60u }, { 0x59u, 0x80u },
    /* n=5 */ { 0x59u, 0x30u }, { 0x58u, 0x50u }, { 0x59u, 0x6Fu }, { 0x69u, 0x40u }, { 0x69u, 0x5Fu },
    /* n=6 */ { 0x59u, 0x1Fu }, { 0x58u, 0x3Fu }, { 0x68u, 0x2Fu }, { 0x58u, 0x60u }, { 0x59u, 0x80u }, { 0x68u, 0x70u },
    /* n=7 */ { 0x58u, 0x1Fu }, { 0x58u, 0x3Fu }, { 0x58u, 0x60u }, { 0x59u, 0x80u }, { 0x68u, 0x2Fu }, { 0x68u, 0x50u }, { 0x68u, 0x70u },
    /* n=8 */ { 0x58u, 0x18u }, { 0x59u, 0x37u }, { 0x59u, 0x57u }, { 0x59u, 0x77u }, { 0x68u, 0x28u }, { 0x68u, 0x47u }, { 0x68u, 0x68u }, { 0x69u, 0x88u },
    /* n=9 */ { 0x59u, 0x0Fu }, { 0x59u, 0x30u }, { 0x58u, 0x50u }, { 0x59u, 0x6Fu }, { 0x59u, 0x90u }, { 0x69u, 0x1Fu }, { 0x69u, 0x40u }, { 0x69u, 0x5Fu }, { 0x69u, 0x80u }
};

/* Exact Bank 0 $2D6B item icon-group table (high nibble = icon group 0..8). */
static const uint8_t OV_ITEM_ICON_GROUP[32] = {
    0x01u, 0x25u, 0x25u, 0x15u, 0x14u, 0x15u, 0x34u, 0x64u,
    0x35u, 0x36u, 0x35u, 0x15u, 0x33u, 0x11u, 0x11u, 0x11u,
    0x85u, 0x85u, 0x26u, 0x35u, 0x77u, 0x14u, 0x11u, 0x11u,
    0x47u, 0x48u, 0x47u, 0x48u, 0x55u, 0x56u, 0x56u, 0x56u
};

/* Exact Bank 1 $4E4A BG tilemap addresses for inventory slots 0..7. */
static const uint16_t ITEM_SLOT_BG_ADDR[8] = {
    0x98C3u, 0x98C7u, 0x98CBu, 0x98CFu,
    0x9943u, 0x9947u, 0x994Bu, 0x994Fu
};

/* Exact Bank 1 $6770 16x4 Floor Map room metatile table indexed by (open_exits & 0x0F). */
static const uint8_t FLOOR_MAP_EXITS_TILES[16][4] = {
    { 0x01u, 0x03u, 0x02u, 0x04u }, { 0x05u, 0x06u, 0x02u, 0x04u },
    { 0x01u, 0x0Bu, 0x02u, 0x0Cu }, { 0x05u, 0x0Fu, 0x02u, 0x0Cu },
    { 0x01u, 0x03u, 0x09u, 0x0Au }, { 0x05u, 0x06u, 0x09u, 0x0Au },
    { 0x01u, 0x0Bu, 0x09u, 0x0Eu }, { 0x05u, 0x0Fu, 0x09u, 0x0Eu },
    { 0x07u, 0x03u, 0x08u, 0x04u }, { 0x10u, 0x06u, 0x08u, 0x04u },
    { 0x07u, 0x0Bu, 0x08u, 0x0Cu }, { 0x10u, 0x0Fu, 0x08u, 0x0Cu },
    { 0x07u, 0x03u, 0x0Du, 0x0Au }, { 0x10u, 0x06u, 0x0Du, 0x0Au },
    { 0x07u, 0x0Bu, 0x0Du, 0x0Eu }, { 0x10u, 0x0Fu, 0x0Du, 0x0Eu }
};

/* Exact Bank 1 $654D Pause Menu cursor Y coordinates for Map / Status / BGM / (Auto) / Retire. */
#ifdef CAVE_NOIRE_ENHANCED
static const uint8_t PAUSE_MENU_CURSOR_Y[5] = { 0x28u, 0x40u, 0x58u, 0x70u, 0x88u };
#else
static const uint8_t PAUSE_MENU_CURSOR_Y[4] = { 0x28u, 0x40u, 0x58u, 0x78u };
#endif

/* Cached Pause Floor Map active-room marker screen coordinates (Call_001_6737). */
static uint8_t g_pause_map_marker_y;
static uint8_t g_pause_map_marker_x;

/* Exact Bank 0 $3A4D X positions for Use / Drop / Close action hand. */
static const uint8_t ITEM_ACTION_X[3] = { 0x18u, 0x40u, 0x68u };

/* Exact Bank 0 $3A7F (Y, X) base coordinates for 2x4 inventory slot box. */
static const uint8_t ITEM_SLOT_BOX_POS[8][2] = {
    { 0x28u, 0x10u }, { 0x28u, 0x30u }, { 0x28u, 0x50u }, { 0x28u, 0x70u },
    { 0x48u, 0x10u }, { 0x48u, 0x30u }, { 0x48u, 0x50u }, { 0x48u, 0x70u }
};

/* Exact Bank 0 $3B4E 8-sprite slot cursor box offsets {dy, dx, tile, attr}. */
static const uint8_t ITEM_SLOT_BOX_OAM[8][4] = {
    { 0x10u, 0x08u, 0x14u, 0x00u },
    { 0x10u, 0x10u, 0x16u, 0x00u },
    { 0x10u, 0x18u, 0x16u, 0x00u },
    { 0x10u, 0x20u, 0x14u, 0x20u },
    { 0x20u, 0x08u, 0x14u, 0x40u },
    { 0x20u, 0x10u, 0x16u, 0x40u },
    { 0x20u, 0x18u, 0x16u, 0x40u },
    { 0x20u, 0x20u, 0x14u, 0x60u }
};

static void ov_set_oam(uint8_t idx, uint8_t y, uint8_t x, uint8_t tile, uint8_t attr) {
    set_sprite_tile(idx, tile);
    set_sprite_prop(idx, attr);
    move_sprite(idx, x, y);
}

static void ov_draw_two_digits(uint8_t s0, uint8_t y, uint8_t x0, uint8_t x1, uint8_t val, uint8_t attr) {
    uint8_t tens = (uint8_t)(val / 10u);
    uint8_t ones = (uint8_t)(val % 10u);
    if (tens > 0u) {
        ov_set_oam(s0, y, x0, (uint8_t)(tens << 1), attr);
    } else {
        move_sprite(s0, 0u, 0u);
    }
    ov_set_oam((uint8_t)(s0 + 1u), y, x1, (uint8_t)(ones << 1), attr);
}

static void ov_draw_item_name_oam(uint8_t start_slot, uint8_t y, uint8_t item_id) {
    uint8_t chars[8];
    uint8_t k;
    gfx_read_item_name_chars(item_id, chars);
    for (k = 0u; k < 8u; k++) {
        uint8_t tile = (uint8_t)(0x80u + (chars[k] << 1));
        if (tile == 0xFEu || chars[k] == 0x3Fu) {
            move_sprite((uint8_t)(start_slot + k), 0u, 0u);
        } else {
            ov_set_oam(
                (uint8_t)(start_slot + k),
                y,
                (uint8_t)(0x40u + (uint8_t)(k * 9u)),
                tile,
                0x00u
            );
        }
    }
}

static void ov_write_item_slots_vram(const GameModel *m) {
    uint8_t s;
    for (s = 0u; s < MODEL_INVENTORY_SIZE; s++) {
        uint8_t item_id = m->inventory[s];
        uint8_t *bg = (uint8_t *)ITEM_SLOT_BG_ADDR[s];
        if (item_id != ITEM_NONE) {
            uint8_t base = (uint8_t)(0x40u + (uint8_t)(s << 2));
            gfx_load_item_icon_to_vram(item_id, (uint16_t)(0x9400u + ((uint16_t)s << 6)));
            bg[0]     = base;
            bg[1]     = (uint8_t)(base + 2u);
            bg[0x20u] = (uint8_t)(base + 1u);
            bg[0x21u] = (uint8_t)(base + 3u);
        } else {
            bg[0]     = 0x00u;
            bg[1]     = 0x00u;
            bg[0x20u] = 0x00u;
            bg[0x21u] = 0x00u;
        }
    }
}

/* Exact port of Call_001_6637_DrawCenteredMetatileGrid ($6637-$675F):
 *   - Computes min/max row & col over VISITED rooms only (visited_only=true), or all rooms.
 *   - Center offsets: off_r = 3 - ((min_r + max_r) >> 1), off_c = 3 - ((min_c + max_c) >> 1).
 *   - Writes exact Bank 1 $6770 2x2 open_exits tiles at 0x9820 + (dr << 6) + (dc << 1) + 2.
 *   - Caches active-room marker position ((dr << 4) + 0x18, (dc << 4) + 0x18) for OAM.
 */
static void ov_draw_floor_map_grid(const GameModel *m, bool visited_only) {
    const DungeonState *d = &m->dungeon;
    uint8_t min_r = 7u, max_r = 0u, min_c = 7u, max_c = 0u;
    uint8_t r, c;
    int8_t off_r, off_c;

    g_pause_map_marker_y = 0u;
    g_pause_map_marker_x = 0u;

    for (r = 0u; r < DUNGEON_GRID_DIM; r++) {
        for (c = 0u; c < DUNGEON_GRID_DIM; c++) {
            uint8_t rid = d->floor_grid[r * DUNGEON_GRID_DIM + c];
            if (rid == 0u || rid > d->room_count) {
                continue;
            }
            if (visited_only && ((d->visited_rooms & (uint16_t)(1u << (rid - 1u))) == 0u)) {
                continue;
            }
            if (r < min_r) min_r = r;
            if (r > max_r) max_r = r;
            if (c < min_c) min_c = c;
            if (c > max_c) max_c = c;
        }
    }
    if (min_r > max_r) {
        return;
    }
    off_r = (int8_t)(3 - (int8_t)((min_r + max_r) >> 1));
    off_c = (int8_t)(3 - (int8_t)((min_c + max_c) >> 1));

    for (r = 0u; r < DUNGEON_GRID_DIM; r++) {
        for (c = 0u; c < DUNGEON_GRID_DIM; c++) {
            uint8_t rid = d->floor_grid[r * DUNGEON_GRID_DIM + c];
            if (rid == 0u || rid > d->room_count) {
                continue;
            }
            if (visited_only && ((d->visited_rooms & (uint16_t)(1u << (rid - 1u))) == 0u)) {
                continue;
            }
            {
                uint8_t dr = (uint8_t)((int8_t)r + off_r);
                uint8_t dc = (uint8_t)((int8_t)c + off_c);
                uint8_t exits = d->rooms[rid - 1u].open_exits & 0x0Fu;
                const uint8_t *t4 = FLOOR_MAP_EXITS_TILES[exits];
                uint8_t *bg0 = (uint8_t *)(0x9820u + ((uint16_t)dr << 6) + ((uint16_t)dc << 1) + 2u);
                uint8_t *bg1 = bg0 + 32;
                bg0[0] = t4[0];
                bg0[1] = t4[1];
                bg1[0] = t4[2];
                bg1[1] = t4[3];
                if (rid == d->active_room) {
                    g_pause_map_marker_y = (uint8_t)((dr << 4) + 0x18u);
                    g_pause_map_marker_x = (uint8_t)((dc << 4) + 0x18u);
                }
            }
        }
    }
}

uint8_t dungeon_overlay_mode_for(const GameModel *m) {
    uint8_t sub = m->combat.substate;
    if (m->dungeon.run_outcome == RUN_CLEARED) {
        return DUNGEON_OV_OUTCOME_CLEAR;
    }
    if (m->dungeon.run_outcome == RUN_GAME_OVER) {
        return DUNGEON_OV_OUTCOME_OVER;
    }
    if (sub == SUBSTATE_PAUSE_MENU) {
        return DUNGEON_OV_PAUSE_MENU;
    }
    if (sub == SUBSTATE_PAUSE_STATUS) {
        return DUNGEON_OV_POPUP_STAT;
    }
    if (sub == SUBSTATE_PAUSE_MAP) {
        return DUNGEON_OV_PAUSE_MAP;
    }
    if (sub == SUBSTATE_ITEM_MENU || sub == SUBSTATE_ITEM_SLOT) {
        return DUNGEON_OV_ITEM_MENU;
    }
    if (sub == SUBSTATE_POPUP) {
        switch (m->combat.popup_kind) {
            case POPUP_PICKUP_GOLD: return DUNGEON_OV_POPUP_GOLD;
            case POPUP_PICKUP_ITEM: return DUNGEON_OV_POPUP_ITEM;
            case POPUP_STAT:        return DUNGEON_OV_POPUP_STAT;
            /* Orb Scan ($C125=$18) stays in the live dungeon room in ASM (no screen switch). */
            case POPUP_ORB_SCAN:    return DUNGEON_OV_NONE;
            default:                return DUNGEON_OV_NONE;
        }
    }
    return DUNGEON_OV_NONE;
}

void dungeon_overlay_enter(const GameModel *m, uint8_t ov_mode) {
    switch (ov_mode) {
        case DUNGEON_OV_ITEM_MENU:
            gfx_load_dungeon_item_menu_bg();
            ov_write_item_slots_vram(m);
            core_lcd_on();
            break;
        case DUNGEON_OV_PAUSE_MENU:
            gfx_load_pause_menu_bg();
            break;
        case DUNGEON_OV_PAUSE_MAP:
            gfx_load_floor_map_bg();
            ov_draw_floor_map_grid(m, true);
            core_lcd_on();
            break;
        case DUNGEON_OV_POPUP_GOLD:
            gfx_load_pickup_gold_bg();
            break;
        case DUNGEON_OV_POPUP_ITEM:
            gfx_load_pickup_item_bg(m->combat.pending_pickup_id);
            break;
        case DUNGEON_OV_POPUP_STAT:
            /* Exact Bank 1 Call_001_5d75: name is rendered via OAM sprites (Y=32, X=24+i*8), not BG. */
            gfx_load_character_sheet_screen(m->profile.avatar);
            break;
        case DUNGEON_OV_POPUP_SCAN:
            gfx_load_floor_map_bg();
            ov_draw_floor_map_grid(m, false);
            core_lcd_on();
            break;
        case DUNGEON_OV_OUTCOME_CLEAR:
            gfx_load_quest_clear_screen(
                m->quest.quest_type,
                m->profile.avatar,
                m->profile.name,
                m->dungeon.quest_progress
            );
            break;
        case DUNGEON_OV_OUTCOME_OVER:
            gfx_load_game_over_screen(m->profile.avatar);
            break;
        default:
            break;
    }
}

void dungeon_overlay_refresh_item_slots(const GameModel *m) {
    core_lcd_off();
    ov_write_item_slots_vram(m);
    core_lcd_on();
}

void dungeon_overlay_update_sprites(const GameModel *m, uint8_t ov_mode, uint8_t anim_tick) {
    uint8_t i;

    if (ov_mode == DUNGEON_OV_ITEM_MENU) {
        uint8_t gold = (m->quest.quest_type == QUEST_GOLD) ? m->dungeon.quest_progress : 0u;
        uint8_t act  = m->combat.item_menu_action;
        uint8_t hand_x;
        uint8_t hand_attr;
        uint8_t used = 10u;

        if (act > 2u) {
            act = 2u;
        }
        /* Top status bar digits ($3B26): HP, MaxHP, Gold */
        ov_draw_two_digits(0u, 0x18u, 0x38u, 0x40u, m->stats.hp,     0x10u);
        ov_draw_two_digits(2u, 0x18u, 0x50u, 0x58u, m->stats.max_hp, 0x10u);
        move_sprite(4u, 0u, 0u);
        ov_draw_two_digits(5u, 0x18u, 0x80u, 0x88u, gold,            0x10u);
        move_sprite(7u, 0u, 0u);

        /* Action cursor hand ($3B46 / $3A33): Use / Drop / Close */
        hand_x = ITEM_ACTION_X[act];
        hand_attr = (m->combat.substate == SUBSTATE_ITEM_MENU && (anim_tick & 8u) != 0u)
            ? 0x10u : 0x00u;
        ov_set_oam(8u, 0x28u, hand_x,                0x18u, hand_attr);
        ov_set_oam(9u, 0x28u, (uint8_t)(hand_x + 8u), 0x1Au, hand_attr);

        if (m->combat.substate == SUBSTATE_ITEM_SLOT) {
            uint8_t slot = m->combat.item_menu_cursor & 7u;
            uint8_t by = ITEM_SLOT_BOX_POS[slot][0];
            uint8_t bx = ITEM_SLOT_BOX_POS[slot][1];
            uint8_t item_id = m->inventory[slot];
            uint8_t grp = (item_id < 32u) ? (uint8_t)((OV_ITEM_ICON_GROUP[item_id] >> 4) & 0x0Fu) : 0u;
            uint8_t icon_tile = (uint8_t)(0x18u + (uint8_t)(grp << 2));

            /* 8-sprite blinking selection box ($3B4E -> OAM slots 10..17) */
            if ((anim_tick & 8u) != 0u) {
                for (i = 0u; i < 8u; i++) {
                    move_sprite((uint8_t)(10u + i), 0u, 0u);
                }
            } else {
                for (i = 0u; i < 8u; i++) {
                    ov_set_oam(
                        (uint8_t)(10u + i),
                        (uint8_t)(by + ITEM_SLOT_BOX_OAM[i][0]),
                        (uint8_t)(bx + ITEM_SLOT_BOX_OAM[i][1]),
                        ITEM_SLOT_BOX_OAM[i][2],
                        ITEM_SLOT_BOX_OAM[i][3]
                    );
                }
            }

            /* Selected item icon + English name at bottom ($3B86 -> OAM slots 18..27) */
            if (item_id != ITEM_NONE) {
                ov_set_oam(18u, 0x80u, 0x28u, icon_tile, 0x00u);
                ov_set_oam(19u, 0x80u, 0x30u, (uint8_t)(icon_tile + 2u), 0x00u);
                ov_draw_item_name_oam(20u, 0x80u, item_id);
            } else {
                for (i = 18u; i < 28u; i++) {
                    move_sprite(i, 0u, 0u);
                }
            }
            used = 28u;
        }
        for (i = used; i < 40u; i++) {
            move_sprite(i, 0u, 0u);
        }
    } else if (ov_mode == DUNGEON_OV_POPUP_GOLD) {
        uint8_t total = (m->quest.quest_type == QUEST_GOLD) ? m->dungeon.quest_progress : m->combat.last_damage;
        move_sprite(0u, 0u, 0u);
        move_sprite(1u, 0u, 0u);
        ov_draw_two_digits(2u, 0x38u, 0x48u, 0x50u, m->combat.last_damage, 0x10u);
        move_sprite(4u, 0u, 0u);
        ov_draw_two_digits(5u, 0x68u, 0x48u, 0x50u, total, 0x10u);
        for (i = 7u; i < 40u; i++) {
            move_sprite(i, 0u, 0u);
        }
    } else if (ov_mode == DUNGEON_OV_POPUP_ITEM) {
        uint8_t py = ((anim_tick & 0x10u) != 0u) ? 0x60u : 0x68u;
        uint8_t t0 = (m->profile.avatar == 0u) ? 0x14u : 0x18u;
        ov_set_oam(0u, py, 0x30u, t0, 0x00u);
        ov_set_oam(1u, py, 0x38u, (uint8_t)(t0 + 2u), 0x00u);
        ov_draw_item_name_oam(2u, 0x40u, m->combat.pending_pickup_id);
        for (i = 10u; i < 40u; i++) {
            move_sprite(i, 0u, 0u);
        }
    } else if (ov_mode == DUNGEON_OV_POPUP_STAT) {
        uint16_t atk = (uint16_t)m->stats.attack + (uint16_t)m->combat.sword_bonus + (uint16_t)m->combat.temp_atk_bonus;
        uint16_t def = (uint16_t)m->stats.defense + (uint16_t)m->combat.shield_bonus + (uint16_t)m->combat.temp_def_bonus;
        uint8_t foot_t = (m->combat.poison_turns != 0u) ? 0x1Au : 0x16u;
        uint8_t sidx = 12u;
        if (atk > 99u) atk = 99u;
        if (def > 99u) def = 99u;
        ov_draw_two_digits(0u, 0x40u, 0x30u, 0x38u, m->stats.hp,     0x10u);
        ov_draw_two_digits(2u, 0x40u, 0x48u, 0x50u, m->stats.max_hp, 0x10u);
        ov_draw_two_digits(4u, 0x60u, 0x40u, 0x48u, (uint8_t)atk,    0x10u);
        ov_draw_two_digits(6u, 0x80u, 0x40u, 0x48u, (uint8_t)def,    0x10u);
        ov_draw_two_digits(8u, 0x60u, 0x88u, 0x90u, m->stats.lucky,  0x10u);
        /* Status footer icon (Call_001_5e46: $1A/$1C when poisoned, else $16/$18) */
        ov_set_oam(10u, 0x80u, 0x88u, foot_t, 0x00u);
        ov_set_oam(11u, 0x80u, 0x90u, (uint8_t)(foot_t + 2u), 0x00u);
        /* Player name OAM sprites at slots 12..19 ($DA30..$DA4F, exact Call_001_5e46) */
        for (i = 0u; i < MODEL_NAME_LEN; i++) {
            uint8_t ch = m->profile.name[i];
            if (ch != MODEL_NAME_CHAR_SPACE) {
                ov_set_oam(sidx, 0x20u, (uint8_t)(0x18u + (uint8_t)(i << 3)), (uint8_t)(0x80u + (ch << 1)), 0x00u);
            } else {
                move_sprite(sidx, 0u, 0u);
            }
            sidx++;
        }
        /* Portrait overlay at slots 20..25 ($DA50..$DA67):
         *   - SUBSTATE_POPUP (POPUP_STAT, $C125=$0E): Call_000_1066 6-sprite reaction
         *     from Bank 3 $7D7F (phase 0) / $7E05 (phase 1) indexed by stat_popup_kind (0..6)
         *   - SUBSTATE_PAUSE_STATUS ($C125=$10): Call_001_5e2b 2-sprite resting eye blink
         *     cycling {$70, $78, $74, $7C} every 32f
         */
        if (m->combat.substate == SUBSTATE_POPUP) {
            uint8_t kind = m->combat.stat_popup_kind;
            uint8_t phase;
            uint16_t tbl_addr;
            uint16_t rec_addr;
            uint8_t buf[24];
            if (kind > 6u) {
                kind = 0u;
            }
            phase = (kind == 6u)
                ? (uint8_t)((anim_tick & 0x10u) != 0u)
                : (uint8_t)((anim_tick & 0x08u) != 0u);
            tbl_addr = (phase != 0u) ? 0x7E05u : 0x7D7Fu;
            rec_addr = gfx_read_bank_u16(ASSET_BANK_3, (uint16_t)(tbl_addr + ((uint16_t)kind << 1)));
            gfx_read_bank_bytes(ASSET_BANK_3, rec_addr, buf, 24u);
            /* Atomic 6-sprite shadow-OAM update so VBlank OAM DMA cannot tear phases */
            disable_interrupts();
            for (i = 0u; i < 6u; i++) {
                uint8_t sy = buf[i * 4u];
                uint8_t sx = buf[i * 4u + 1u];
                uint8_t st = buf[i * 4u + 2u];
                uint8_t sa = buf[i * 4u + 3u];
                if (sy == 0u) {
                    move_sprite(sidx, 0u, 0u);
                } else {
                    ov_set_oam(sidx, sy, sx, st, sa);
                }
                sidx++;
            }
            enable_interrupts();
        } else {
            uint8_t et = STATUS_EYE_TILES[(anim_tick >> 5) & 3u];
            ov_set_oam(sidx++, 0x2Cu, 0x7Cu, et, 0x00u);
            ov_set_oam(sidx++, 0x2Cu, 0x84u, (uint8_t)(et + 2u), 0x00u);
        }
        for (i = sidx; i < 40u; i++) {
            move_sprite(i, 0u, 0u);
        }
    } else if (ov_mode == DUNGEON_OV_PAUSE_MENU) {
        /* Exact Bank 1 Call_001_6535: hand cursor (slots 0..1) + BGM ON/OFF (slots 2..4). */
        uint8_t opt = m->combat.item_menu_action;
        uint8_t cy;
        if (opt > PAUSE_OPT_RETIRE) {
            opt = PAUSE_OPT_RETIRE;
        }
        cy = PAUSE_MENU_CURSOR_Y[opt];
        ov_set_oam(0u, cy, 0x38u, 0x00u, 0x00u);
        ov_set_oam(1u, cy, 0x40u, 0x02u, 0x00u);
        ov_set_oam(2u, 0x58u, 0x60u, 0x26u, 0x00u);
        if (m->ui.bgm_muted == 0u) {
            ov_set_oam(3u, 0x58u, 0x68u, 0x28u, 0x00u);
            ov_set_oam(4u, 0x58u, 0x70u, 0x2Au, 0x00u);
        } else {
            ov_set_oam(3u, 0x58u, 0x68u, 0x2Cu, 0x00u);
            ov_set_oam(4u, 0x58u, 0x70u, 0x2Eu, 0x00u);
        }
#ifdef CAVE_NOIRE_ENHANCED
        /* Enhanced AUTO*ON / AUTO*OFF right below BGM*ON reusing Pause Menu dot/ON/OFF sprites */
        ov_set_oam(5u, 0x70u, 0x68u, 0x26u, 0x00u);
        if (m->ui.auto_enabled != 0u) {
            ov_set_oam(6u, 0x70u, 0x70u, 0x28u, 0x00u);
            ov_set_oam(7u, 0x70u, 0x78u, 0x2Au, 0x00u);
        } else {
            ov_set_oam(6u, 0x70u, 0x70u, 0x2Cu, 0x00u);
            ov_set_oam(7u, 0x70u, 0x78u, 0x2Eu, 0x00u);
        }
        for (i = 8u; i < 40u; i++) {
            move_sprite(i, 0u, 0u);
        }
#else
        for (i = 5u; i < 40u; i++) {
            move_sprite(i, 0u, 0u);
        }
#endif
    } else if (ov_mode == DUNGEON_OV_PAUSE_MAP) {
        /* Exact Bank 1 Call_001_6737: active-room player marker sprite pair (slots 0..1). */
        if (g_pause_map_marker_y != 0u) {
            ov_set_oam(0u, g_pause_map_marker_y, g_pause_map_marker_x, 0x00u, 0x10u);
            ov_set_oam(1u, g_pause_map_marker_y, (uint8_t)(g_pause_map_marker_x + 8u), 0x02u, 0x10u);
        } else {
            move_sprite(0u, 0u, 0u);
            move_sprite(1u, 0u, 0u);
        }
        for (i = 2u; i < 40u; i++) {
            move_sprite(i, 0u, 0u);
        }
    } else if (ov_mode == DUNGEON_OV_OUTCOME_CLEAR) {
        /* Exact settled Quest Clear ($C008=9, $C009=4, Bank1_6B95 / Bank1_6F8B):
         *   - Slots 0..1  : Progress digits (Bank 3 $6D6D..$6D8C, y=0x30, OBP1)
         *   - Slots 2..3  : Standing hero toggling +4/-4 every 32f (Bank3_6E5A)
         *   - Slots 4..21 : 18-sprite QUEST CLEAR banner (Bank 5 $7EED, attr=0x80)
         *   - Slots 22+   : Q4 rescued fairies flapping $60/$62 <-> $64/$66 every 16f
         */
        uint8_t qidx = (m->quest.quest_type >= 1u && m->quest.quest_type <= 4u)
            ? (uint8_t)(m->quest.quest_type - 1u) : 0u;
        uint8_t prog = m->dungeon.quest_progress;
        uint8_t hy, hx, ht;
        uint8_t r, c, slot;

        ov_draw_two_digits(0u, 0x30u, QC_DIGIT_X[qidx][0], QC_DIGIT_X[qidx][1], prog, 0x10u);

        if (qidx == 0u) {
            hy = 0x89u; hx = 0x76u; ht = 0x48u;
        } else if (qidx == 1u) {
            hy = 0x89u; hx = 0x2Au; ht = 0x48u;
        } else if (qidx == 2u) {
            uint8_t n = (prog < 1u) ? 1u : ((prog > 9u) ? 9u : prog);
            hy = 0x60u; hx = QC_Q3_HERO_X[n - 1u]; ht = 0x48u;
        } else {
            hy = 0x89u; hx = 0x76u; ht = 0x54u;
        }
        if ((anim_tick & 0x20u) != 0u) {
            ht = (uint8_t)(ht + 4u);
        }
        ov_set_oam(2u, hy, hx, ht, 0x00u);
        ov_set_oam(3u, hy, (uint8_t)(hx + 8u), (uint8_t)(ht + 2u), 0x00u);

        slot = 4u;
        for (r = 0u; r < 3u; r++) {
            uint8_t by = (uint8_t)(0x18u + (uint8_t)(r << 4));
            for (c = 0u; c < 6u; c++) {
                uint8_t bx = (uint8_t)(0x70u + (uint8_t)(c << 3));
                uint8_t bt = (uint8_t)(0x16u + (uint8_t)((slot - 4u) << 1));
                ov_set_oam(slot++, by, bx, bt, 0x80u);
            }
        }

        if (qidx == 3u && prog >= 1u) {
            uint8_t n = (prog > 9u) ? 9u : prog;
            uint8_t base = QC_Q4_FAIRY_START[n - 1u];
            uint8_t ft = ((anim_tick & 0x10u) != 0u) ? 0x64u : 0x60u;
            /* Atomic multi-fairy shadow-OAM update so VBlank DMA cannot tear flap phases */
            disable_interrupts();
            for (i = 0u; i < n && (uint8_t)(slot + 2u) <= 40u; i++) {
                uint8_t fy = QC_Q4_FAIRY_POS[base + i][0];
                uint8_t fx = QC_Q4_FAIRY_POS[base + i][1];
                ov_set_oam(slot++, fy, fx, ft, 0x10u);
                ov_set_oam(slot++, fy, (uint8_t)(fx + 8u), (uint8_t)(ft + 2u), 0x10u);
            }
            enable_interrupts();
        }

        for (i = slot; i < 40u; i++) {
            move_sprite(i, 0u, 0u);
        }
    } else {
        /* DUNGEON_OV_POPUP_SCAN / OUTCOME_OVER: clear OAM */
        for (i = 0u; i < 40u; i++) {
            move_sprite(i, 0u, 0u);
        }
    }
}
