/*
 * Cave Noire — Compile-Time GameModel Layout Descriptor v3 (c_src/model_layout.c)
 *
 * Emits a read-only manifest in ROM Bank 0 computed by SDCC via offsetof()
 * and sizeof(). External emulator test harnesses locate `_g_model_layout` from
 * `cave_noire_c.noi` and decode 16-bit field offsets dynamically, eliminating
 * silent hardcoded struct offsets and catching layout drift immediately.
 *
 * Schema v3 (16-bit capacity — supports GameModel > 255 bytes up to 65535 B,
 * extended with Step 3.4 CombatState, equipment/buff/poison, targeting,
 * MonsterSlot[36] + stride anchor, and SRAM state):
 *   bytes 0..3 : magic "CNLY"
 *   byte  4    : version (3)
 *   bytes 5..6 : uint16_t LE sizeof(GameModel)
 *   byte  7    : field_count (N)
 *   bytes 8..(8 + 2*N - 1) : N x uint16_t LE offsetof(GameModel, <field>)
 *   last byte  : trailer sentinel 0xA5
 *
 * Uses 0 bytes of WRAM and keeps production headers/logic free of test-only code.
 */

#include <stddef.h>
#include <stdint.h>
#include "game_model.h"

#define MODEL_LAYOUT_VERSION  9u
#define MODEL_LAYOUT_TRAILER  0xA5u
#define MODEL_LAYOUT_FIELDS   116u
#define MODEL_WRAM_BUDGET_MAX 4096u /* Conservative SM83 WRAM ceiling (out of 8 KB) */

#define U16_LO(v) ((uint8_t)((uint16_t)(v) & 0xFFu))
#define U16_HI(v) ((uint8_t)(((uint16_t)(v) >> 8) & 0xFFu))
#define U16_LE(v) U16_LO(v), U16_HI(v)

/* Compile-time capacity assertions (portable C99, zero runtime footprint). */
typedef char assert_model_fits_u16[(sizeof(GameModel) <= 65535u) ? 1 : -1];
typedef char assert_model_fits_wram[(sizeof(GameModel) <= MODEL_WRAM_BUDGET_MAX) ? 1 : -1];
typedef char assert_model_exceeds_u8[(sizeof(GameModel) > 255u) ? 1 : -1];

const uint8_t g_model_layout[] = {
    'C', 'N', 'L', 'Y',                                           /* magic */
    MODEL_LAYOUT_VERSION,                                         /* version = 3 */
    U16_LE(sizeof(GameModel)),                                    /* 16-bit struct size */
    MODEL_LAYOUT_FIELDS,                                          /* field count */

    /* Core & Menu fields (29: 0..28) */
    U16_LE(offsetof(GameModel, scene)),                           /* 0 */
    U16_LE(offsetof(GameModel, current_floor)),                   /* 1 */
    U16_LE(offsetof(GameModel, rng_state)),                       /* 2 */
    U16_LE(offsetof(GameModel, profile.avatar)),                  /* 3 */
    U16_LE(offsetof(GameModel, profile.name)),                    /* 4 */
    U16_LE(offsetof(GameModel, profile.name_len)),                /* 5 */
    U16_LE(offsetof(GameModel, quest.quest_type)),                /* 6 */
    U16_LE(offsetof(GameModel, quest.quest_level)),               /* 7 */
    U16_LE(offsetof(GameModel, quest.quest_target)),              /* 8 */
    U16_LE(offsetof(GameModel, quest.unlocked_level)),            /* 9 */
    U16_LE(offsetof(GameModel, quest.selected_level)),            /* 10 */
    U16_LE(offsetof(GameModel, stats.hp)),                        /* 11 */
    U16_LE(offsetof(GameModel, stats.max_hp)),                    /* 12 */
    U16_LE(offsetof(GameModel, stats.attack)),                    /* 13 */
    U16_LE(offsetof(GameModel, stats.defense)),                   /* 14 */
    U16_LE(offsetof(GameModel, stats.lucky)),                     /* 15 */
    U16_LE(offsetof(GameModel, inventory)),                       /* 16 */
    U16_LE(offsetof(GameModel, ui.guild_cursor)),                 /* 17 */
    U16_LE(offsetof(GameModel, ui.map_row)),                      /* 18 */
    U16_LE(offsetof(GameModel, ui.map_col)),                      /* 19 */
    U16_LE(offsetof(GameModel, ui.confirm_cursor)),               /* 20 */
    U16_LE(offsetof(GameModel, ui.config_option)),                /* 21 */
    U16_LE(offsetof(GameModel, ui.config_confirm)),               /* 22 */
    U16_LE(offsetof(GameModel, ui.name_grid_row)),                /* 23 */
    U16_LE(offsetof(GameModel, ui.name_grid_col)),                /* 24 */
    U16_LE(offsetof(GameModel, ui.loadout_revealed)),             /* 25 */
    U16_LE(offsetof(GameModel, ui.loadout_timer)),                /* 26 */
    U16_LE(offsetof(GameModel, ui.frame_ticks)),                  /* 27 */
    U16_LE(offsetof(GameModel, ui.bgm_muted)),                    /* 28 */

    /* Dungeon & Player/World state fields (42: 29..70) */
    U16_LE(offsetof(GameModel, dungeon.active_room)),             /* 29 */
    U16_LE(offsetof(GameModel, dungeon.room_count)),              /* 30 */
    U16_LE(offsetof(GameModel, dungeon.theme_id)),                /* 31 */
    U16_LE(offsetof(GameModel, dungeon.max_floor)),               /* 32 */
    U16_LE(offsetof(GameModel, dungeon.spawn_tier)),              /* 33 */
    U16_LE(offsetof(GameModel, dungeon.layout_tier)),             /* 34 */
    U16_LE(offsetof(GameModel, dungeon.floor_transform)),         /* 35 */
    U16_LE(offsetof(GameModel, dungeon.is_dark_floor)),           /* 36 */
    U16_LE(offsetof(GameModel, dungeon.start_room)),              /* 37 */
    U16_LE(offsetof(GameModel, dungeon.stairs_room)),             /* 38 */
    U16_LE(offsetof(GameModel, dungeon.exit_room)),               /* 39 */
    U16_LE(offsetof(GameModel, dungeon.key_room)),                /* 40 */
    U16_LE(offsetof(GameModel, dungeon.fairy_room)),              /* 41 */
    U16_LE(offsetof(GameModel, dungeon.warp_a_room)),             /* 42 */
    U16_LE(offsetof(GameModel, dungeon.warp_b_room)),             /* 43 */
    U16_LE(offsetof(GameModel, dungeon.player_row)),              /* 44 */
    U16_LE(offsetof(GameModel, dungeon.player_col)),              /* 45 */
    U16_LE(offsetof(GameModel, dungeon.player_facing)),           /* 46 */
    U16_LE(offsetof(GameModel, dungeon.last_world_event)),        /* 47 */
    U16_LE(offsetof(GameModel, dungeon.warning_flags)),           /* 48 */
    U16_LE(offsetof(GameModel, dungeon.run_outcome)),             /* 49 */
    U16_LE(offsetof(GameModel, dungeon.turn_count)),              /* 50 */
    U16_LE(offsetof(GameModel, dungeon.overlay_count)),           /* 51 */
    U16_LE(offsetof(GameModel, dungeon.quest_complete)),          /* 52 */
    U16_LE(offsetof(GameModel, dungeon.quest_progress)),          /* 53 */
    U16_LE(offsetof(GameModel, dungeon.visited_rooms)),           /* 54 */
    U16_LE(offsetof(GameModel, dungeon.floor_grid)),              /* 55 */
    U16_LE(offsetof(GameModel, dungeon.item_pool)),               /* 56 */
    U16_LE(offsetof(GameModel, dungeon.overlay_item)),            /* 57 */
    U16_LE(offsetof(GameModel, dungeon.overlay_under_tile)),      /* 58 */
    U16_LE(offsetof(GameModel, dungeon.rooms[0].active)),         /* 59 */
    U16_LE(offsetof(GameModel, dungeon.rooms[0].template_id)),    /* 60 */
    U16_LE(offsetof(GameModel, dungeon.rooms[0].flip_flags)),     /* 61 */
    U16_LE(offsetof(GameModel, dungeon.rooms[0].open_exits)),     /* 62 */
    U16_LE(offsetof(GameModel, dungeon.rooms[0].secret_exits)),   /* 63 */
    U16_LE(offsetof(GameModel, dungeon.rooms[0].grid_row)),       /* 64 */
    U16_LE(offsetof(GameModel, dungeon.rooms[0].grid_col)),       /* 65 */
    U16_LE(offsetof(GameModel, dungeon.rooms[0].secret_cursor_row)), /* 66 */
    U16_LE(offsetof(GameModel, dungeon.rooms[0].secret_cursor_col)), /* 67 */
    U16_LE(offsetof(GameModel, dungeon.rooms[0].tiles)),          /* 68 */
    U16_LE(offsetof(GameModel, dungeon.rooms[0].dark_rows)),      /* 69 */
    U16_LE(offsetof(GameModel, dungeon.rooms[1].active)),         /* 70: room stride anchor */

    /* Combat, Monsters, Items & SRAM fields (45: 71..115) */
    U16_LE(offsetof(GameModel, combat.sword_bonus)),              /* 71 */
    U16_LE(offsetof(GameModel, combat.shield_bonus)),             /* 72 */
    U16_LE(offsetof(GameModel, combat.temp_atk_bonus)),           /* 73 */
    U16_LE(offsetof(GameModel, combat.temp_def_bonus)),           /* 74 */
    U16_LE(offsetof(GameModel, combat.active_buff)),              /* 75 */
    U16_LE(offsetof(GameModel, combat.buff_turns)),               /* 76 */
    U16_LE(offsetof(GameModel, combat.poison_turns)),             /* 77 */
    U16_LE(offsetof(GameModel, combat.substate)),                 /* 78 */
    U16_LE(offsetof(GameModel, combat.auto_target_pending)),      /* 79 */
    U16_LE(offsetof(GameModel, combat.room_entry_mercy)),         /* 80 */
    U16_LE(offsetof(GameModel, combat.target_kind)),              /* 81 */
    U16_LE(offsetof(GameModel, combat.target_slot)),              /* 82 */
    U16_LE(offsetof(GameModel, combat.cursor_row)),               /* 83 */
    U16_LE(offsetof(GameModel, combat.cursor_col)),               /* 84 */
    U16_LE(offsetof(GameModel, combat.item_menu_cursor)),         /* 85 */
    U16_LE(offsetof(GameModel, combat.item_menu_action)),         /* 86 */
    U16_LE(offsetof(GameModel, combat.popup_kind)),               /* 87 */
    U16_LE(offsetof(GameModel, combat.stat_popup_kind)),          /* 88 */
    U16_LE(offsetof(GameModel, combat.pending_pickup_id)),        /* 89 */
    U16_LE(offsetof(GameModel, combat.pending_item_id)),          /* 90 */
    U16_LE(offsetof(GameModel, combat.last_damage)),              /* 91 */
    U16_LE(offsetof(GameModel, combat.last_combat_actor)),        /* 92 */
    U16_LE(offsetof(GameModel, combat.last_orb_scan_result)),     /* 93 */
    U16_LE(offsetof(GameModel, combat.monster_spawn_counter)),    /* 94 */
    U16_LE(offsetof(GameModel, combat.fairy_cage_under_tile)),    /* 95 */
    U16_LE(offsetof(GameModel, combat.replace_class_a)),          /* 96 */
    U16_LE(offsetof(GameModel, combat.replace_class_b)),          /* 97 */
    U16_LE(offsetof(GameModel, combat.sram_valid)),               /* 98 */
    U16_LE(offsetof(GameModel, combat.room_spawn_bucket)),        /* 99 */
    U16_LE(offsetof(GameModel, combat.room_monster_budget)),      /* 100 */
    U16_LE(offsetof(GameModel, combat.monsters[0].class_id)),     /* 101 */
    U16_LE(offsetof(GameModel, combat.monsters[0].room_id)),      /* 102 */
    U16_LE(offsetof(GameModel, combat.monsters[0].row)),          /* 103 */
    U16_LE(offsetof(GameModel, combat.monsters[0].col)),          /* 104 */
    U16_LE(offsetof(GameModel, combat.monsters[0].anim_state)),   /* 105 */
    U16_LE(offsetof(GameModel, combat.monsters[0].anim_mask)),    /* 106 */
    U16_LE(offsetof(GameModel, combat.monsters[0].hp)),           /* 107 */
    U16_LE(offsetof(GameModel, combat.monsters[0].attack)),       /* 108 */
    U16_LE(offsetof(GameModel, combat.monsters[0].combat_table)), /* 109 */
    U16_LE(offsetof(GameModel, combat.monsters[0].defense)),      /* 110 */
    U16_LE(offsetof(GameModel, combat.monsters[0].drop_item)),    /* 111 */
    U16_LE(offsetof(GameModel, combat.monsters[0].flags)),        /* 112 */
    U16_LE(offsetof(GameModel, combat.monsters[0].extra_state)),  /* 113 */
    U16_LE(offsetof(GameModel, combat.monsters[0].ai_state)),     /* 114 */
    U16_LE(offsetof(GameModel, combat.monsters[1].class_id)),     /* 115: monster stride anchor */

    MODEL_LAYOUT_TRAILER                                          /* sentinel */
};

typedef char assert_layout_byte_count[
    (sizeof(g_model_layout) == (8u + MODEL_LAYOUT_FIELDS * 2u + 1u)) ? 1 : -1
];
