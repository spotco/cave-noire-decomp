/*
 * Cave Noire — WRAM & HRAM Memory Blueprint (c_src/wram.h)
 *
 * Maps the original Game Boy WRAM ($C000-$DFFF) and HRAM ($FF80-$FFFE) layout
 * into C structs and documented address constants for the GBDK-2020 C port.
 *
 * Derived from:
 *   - src/bank_000.asm (WRAM0 SECTION definitions & engine usage)
 *   - src/bank_001.asm (gameplay, monster, item, menu usage)
 *   - cave-noire-decomp.wiki/RAM-Map.md, Monster-System.md, Quest-System.md
 *
 * NOTE: During Step 1 this file is a blueprint header (GBDK-2020 is installed in
 * Step 2). It is standard C99 with zero external dependencies beyond <stdint.h>.
 */

#ifndef CAVE_NOIRE_WRAM_H
#define CAVE_NOIRE_WRAM_H

#include <stdint.h>

/* -------------------------------------------------------------------------
 * Core Enums & Constants
 * ------------------------------------------------------------------------- */

typedef enum {
    QUEST_NONE    = 0,
    QUEST_MONSTER = 1, /* Defeat N monsters  (progress $C16A / target $C16B) */
    QUEST_GOLD    = 2, /* Collect N gold     (progress $C128 / target $C16E) */
    QUEST_ORB     = 3, /* Collect N orbs     (progress $C16C / target $C16D) */
    QUEST_FAIRY   = 4  /* Rescue N fairies   (progress $C16F / target $C170) */
} QuestType;

#define INVENTORY_SLOTS     8
#define PLAYER_NAME_LEN     8
#define MONSTER_MAX_SLOTS   36  /* $24 entries x 16 bytes = $C5C0..$C7FF */
#define ROOM_ROWS           8
#define ROOM_COLS           10
#define OAM_ENTRY_COUNT     40  /* 40 sprites x 4 bytes = $A0 bytes */

/* -------------------------------------------------------------------------
 * Structured Sub-Objects
 * ------------------------------------------------------------------------- */

/* Game Boy hardware OAM sprite entry (4 bytes). */
typedef struct {
    uint8_t y;
    uint8_t x;
    uint8_t tile;
    uint8_t attr;
} OamEntry;

/* Monster slot in WRAM $C5C0-$C7FF (16 bytes x 36 slots). */
typedef struct {
    uint8_t class_id;       /* +$00: 0 = empty; else index into Bank 2 $5EA2 stat table */
    uint8_t room_id;        /* +$01: room-of-origin tag on current floor (matches $C500/$C420) */
    uint8_t row;            /* +$02: tile row (Y) inside room */
    uint8_t col;            /* +$03: tile col (X) inside room */
    uint8_t anim_state;     /* +$04: blink/animation state (XOR'd with +$05 every 16 ticks; nonzero base on 4-OAM big monsters) */
    uint8_t stat_05;        /* +$05: copied from Bank 2 $5EA2 +1 (blink mask / attribute) */
    uint8_t hp;             /* +$06: current HP; slot zeroed when <= 0 */
    uint8_t stat_07;        /* +$07: copied from Bank 2 $5EA2 +3 (per-class combat/stat byte) */
    uint8_t stat_08;        /* +$08: copied from Bank 2 $5EA2 +4 (per-class combat/stat byte) */
    uint8_t stat_09;        /* +$09: copied from Bank 2 $5EA2 +5 (static class attribute) */
    uint8_t reserved_0a[5]; /* +$0A..$0E: runtime flags/timers/internal state */
    uint8_t dir_rng_state;  /* +$0F: 2-3 bit direction/AI state (also feeds combat RNG) */
} MonsterSlot;

/* -------------------------------------------------------------------------
 * Logical WRAM Regions ($C000-$DFFF)
 *
 * In the C port, globals can live either in normal C BSS/WRAM structs or
 * pinned to exact addresses during side-by-side oracle testing against the ASM.
 * ------------------------------------------------------------------------- */

/* $C000-$C03F: System / Frame / Video / Input / Bank / RNG State */
typedef struct {
    uint8_t boot_flag;          /* $C000 */
    uint8_t vram_update_flag1;  /* $C001: screen/VRAM update gate */
    uint8_t vram_update_flag2;  /* $C002: secondary VRAM transfer flag */
    uint8_t main_mode;          /* $C003: top-level loop mode */
    uint8_t pad_04[4];
    uint8_t scene_state;        /* $C008: outer scene state */
    uint8_t scene_substate;     /* $C009: outer scene substate */
    uint8_t pad_0a;
    uint8_t frame_counter;      /* $C00B */
    uint8_t floor_setup_flag;   /* $C00C */
    uint8_t irq_sound_flags;    /* $C00D: bit 0 = timer/sound lock, bit 1 = sound active */
    uint8_t joy_held;           /* $C00E: current joypad state */
    uint8_t joy_pressed;        /* $C00F: newly pressed joypad bits */
    uint8_t pad_10;
    uint16_t lcg_rng;           /* $C011-$C012: 16-bit LCG pseudo-RNG state */
    uint8_t sound_busy_flag;    /* $C013 */
    uint8_t pad_14;
    uint8_t bgp_shadow;         /* $C015: BGP palette shadow */
    uint8_t obp0_shadow;        /* $C016: OBP0 palette shadow */
    uint8_t obp1_shadow;        /* $C017: OBP1 palette shadow */
    uint8_t pad_18;
    uint8_t oam_rotate_idx;     /* $C019: OAM buffer rotation index */
    uint8_t oam_buffer_flag;    /* $C01A: active shadow OAM buffer selector */
    uint8_t vblank_flag;        /* $C01B: set to wait for next VBlank */
    uint8_t lcdc_shadow;        /* $C01C */
    uint8_t scy_shadow;         /* $C01D */
    uint8_t scx_shadow;         /* $C01E */
    uint8_t wy_shadow;          /* $C01F */
    uint8_t wx_shadow;          /* $C020 */
    uint8_t pad_21[3];
    uint8_t active_rom_bank;    /* $C024: currently mapped MBC1 ROM bank */
    uint8_t video_dirty_flag;   /* $C025 */
    uint8_t copy_queue_flag;    /* $C026 */
    uint8_t cursor_x;           /* $C027: menu/grid cursor X */
    uint8_t cursor_y;           /* $C028: menu/grid cursor Y */
    uint8_t prev_cursor_x;      /* $C029 */
    uint8_t prev_cursor_y;      /* $C02A */
    uint8_t menu_selection;     /* $C02B: active menu index / toggle */
    uint8_t hud_digit_temp;     /* $C02C */
    uint8_t tile_cursor_x;      /* $C02D */
    uint8_t tile_cursor_y;      /* $C02E */
    uint8_t prev_tile_x;        /* $C02F */
    uint8_t prev_tile_y;        /* $C030 */
    uint8_t selected_slot;      /* $C031: selected inventory/menu slot */
    uint8_t sprite_anim_flag;   /* $C032 */
    uint8_t input_dir_a;        /* $C033 */
    uint8_t input_dir_b;        /* $C034 */
    uint8_t tile_load_idx;      /* $C035 */
    uint8_t anim_state_c036;    /* $C036: transition/animation state */
    uint8_t anim_frame_c037;    /* $C037 */
    uint8_t floor_room_flag;    /* $C038 */
    uint16_t wait_counter_c039; /* $C039-$C03A: general 16-bit timer/counter */
    uint8_t special_check_c03b; /* $C03B */
    uint8_t special_event_c03c; /* $C03C: special map/event dispatcher index */
    uint8_t joy_repeat_state;   /* $C03D */
    uint8_t palette_fade_step;  /* $C03E */
} SystemState;

/* $C100-$C1FF: Player, Quest, Inventory, Progression & Event State */
typedef struct {
    uint8_t main_state;          /* $C100 (wMainState): main dungeon/menu dispatcher */
    uint8_t quest_type;          /* $C101 (wQuestType): 1=Monster, 2=Gold, 3=Orb, 4=Fairy */
    uint8_t quest_level;         /* $C102 (wQuestLevel): 1..10 (10 = Master) */
    uint8_t quest_special_flag;  /* $C103 */
    uint8_t current_floor;       /* $C104 (wCurrentFloor): 1-based floor depth */
    uint8_t floor_spawn_tier;    /* $C105 */
    uint8_t floor_sub_tier;      /* $C106 */
    uint8_t floor_dir_state;     /* $C107 */
    uint8_t exit_door_open;      /* $C108: set when quest objective met */
    uint8_t vram_pending_flag;   /* $C109 */
    uint8_t floor_transition_op; /* $C10A: 1=stairs down, 2=exit/special */
    uint8_t pad_0b;
    uint8_t room_update_flag;    /* $C10C */
    uint8_t pad_0d;
    uint8_t floor_exit_state;    /* $C10E */
    uint8_t input_gate_c10f;     /* $C10F */
    uint8_t input_gate_c110;     /* $C110 */
    uint8_t pad_11;
    uint8_t hud_row_flag;        /* $C112 */
    uint8_t pad_13;
    uint8_t floor_stairs_room;   /* $C114 */
    uint8_t room_occ_flag;       /* $C115 */
    uint8_t monster_tier_flag;   /* $C116 */
    uint8_t pad_17[9];

    /* Player stats ($C120-$C130) */
    uint8_t player_hp;           /* $C120 (wPlayerHP): BCD-encoded */
    uint8_t player_attack;       /* $C121 (wPlayerAttack): base attack */
    uint8_t player_defense;      /* $C122 (wPlayerDefense): base defense */
    uint8_t player_lucky;        /* $C123 (wPlayerLucky): Lucky stat */
    uint8_t player_max_hp;       /* $C124 (wPlayerMaxHP): BCD-encoded */
    uint8_t movement_state;      /* $C125 (wMovementState): dungeon action state machine */
    uint8_t movement_substate;   /* $C126 (wMovementSubstate): paired substate */
    uint8_t player_gender_slot;  /* $C127: 0=Pentaro, 1=Hinako (default name selector / save slot) */
    uint8_t gold_progress;       /* $C128 (wGoldQuestProgress): BCD */
    uint8_t effective_attack;    /* $C129 (wEffectiveAttack): clamped 99 BCD */
    uint8_t effective_defense;   /* $C12A (wEffectiveDefense): clamped 99 BCD */
    uint8_t combat_flag_c12b;    /* $C12B */
    uint8_t dmg_temp_c12c;       /* $C12C */
    uint8_t attack_bonus_1;      /* $C12D (wAttackBonus1): equipped sword bonus */
    uint8_t attack_bonus_2;      /* $C12E (wAttackBonus2): temp boost */
    uint8_t defense_bonus_1;     /* $C12F (wDefenseBonus1): equipped shield bonus */
    uint8_t defense_bonus_2;     /* $C130 (wDefenseBonus2): temp boost */
    uint8_t combat_flag_c131;    /* $C131 */
    uint8_t pad_32[6];

    /* Player name & inventory ($C138-$C147) */
    uint8_t player_name[PLAYER_NAME_LEN]; /* $C138-$C13F: custom charmap, $3A=space */
    uint8_t inventory[INVENTORY_SLOTS];   /* $C140-$C147 (wInventory): item IDs, 0=empty */

    /* Timers & menu/screen substates ($C148-$C169) */
    uint8_t state_flag_c148;     /* $C148 */
    uint8_t wait_frames;         /* $C149: generic wait-N-frames timer */
    uint8_t state_flag_c14a;     /* $C14A */
    uint8_t countdown_lo;        /* $C14B */
    uint8_t countdown_hi;        /* $C14C */
    uint8_t status_screen_state; /* $C14D */
    uint8_t oam_tile_var;        /* $C14E */
    uint8_t menu_anim_c14f;      /* $C14F */
    uint8_t menu_var_c150;       /* $C150 */
    uint8_t screen_var_c151;     /* $C151 */
    uint8_t cutscene_state;      /* $C152: intro/ending/transition dispatcher state */
    uint8_t pad_53[13];
    uint8_t quest_clear_levels[4]; /* $C160-$C163 (and $C164-$C167 progress mirror) */
    uint8_t pad_64[6];

    /* Quest objective counters ($C16A-$C170) */
    uint8_t monster_progress;    /* $C16A (wMonsterQuestProgress) */
    uint8_t monster_target;      /* $C16B (wMonsterQuestTarget) */
    uint8_t orb_progress;        /* $C16C (wOrbQuestProgress) */
    uint8_t orb_target;          /* $C16D (wOrbQuestTarget) */
    uint8_t gold_target;         /* $C16E (wGoldQuestTarget) */
    uint8_t fairy_progress;      /* $C16F (wFairyQuestProgress) */
    uint8_t fairy_target;        /* $C170 (wFairyQuestTarget) */
} PlayerQuestState;

/* $C500-$C55F: Active Room, Player Coords, Item & Combat Staging */
typedef struct {
    uint8_t current_room;        /* $C500: current room index on floor */
    uint8_t floor_grid_x;        /* $C501 */
    uint8_t floor_grid_y;        /* $C502 */
    uint8_t player_row;          /* $C503: player tile row (render-cache) */
    uint8_t player_col;          /* $C504: player tile col (render-cache) */
    uint8_t pad_05[3];
    uint8_t player_facing;       /* $C508: facing direction */
    uint8_t room_global_x;       /* $C509 */
    uint8_t room_global_y;       /* $C50A */
    uint8_t target_row;          /* $C50B */
    uint8_t target_col;          /* $C50C */
    uint8_t pad_0d[3];
    uint8_t dir_scan_idx;        /* $C510: adjacent-tile direction scan index */
    uint8_t redraw_subflag;      /* $C511 */
    uint8_t pressed_dir_idx;     /* $C512: lowest newly-pressed button index */
    uint8_t tile_copy_idx;       /* $C513 */
    uint8_t action_in_progress;  /* $C514 */
    uint8_t item_event_timer;    /* $C515: RNG/Lucky-scaled item effect timer */
    uint8_t active_item_id;      /* $C516: item ID currently being executed */
    uint8_t active_item_slot;    /* $C517 */
    uint8_t camp_cursor;         /* $C518 */
    uint8_t gold_anim_var;       /* $C519 */
    uint8_t equip_check_a;       /* $C51A */
    uint8_t equip_check_b;       /* $C51B */
    uint8_t camp_refresh_cnt;    /* $C51C */
    uint8_t pad_1d[3];
    uint8_t tileset_slot;        /* $C520 */
    uint8_t cursor_tile_row;     /* $C521: clamped target tile row */
    uint8_t cursor_tile_col;     /* $C522: clamped target tile col */
    uint8_t attacker_id;         /* $C523: <2 player, >=2 monster slot */
    uint8_t defender_id;         /* $C524: <2 player, >=2 monster slot */
    uint8_t incoming_adj[4];     /* $C525-$C528: per-monster adjacency staging */
    uint8_t incoming_dmg[4];     /* $C529-$C52C: per-monster damage staging */
    uint8_t pad_2d[3];
    uint8_t combat_target_slot;  /* $C530 */
    uint8_t effect_anim_id;      /* $C531 */
    uint8_t staged_damage;       /* $C532: $FF = no hit this turn */
    uint8_t drop_item_id;        /* $C533 */
    uint8_t drop_roll_flag;      /* $C534 */
    uint8_t staged_atk;          /* $C535 */
    uint8_t staged_def;          /* $C536 */
    uint8_t staged_misc;         /* $C537 */
    uint8_t pad_38;
    uint8_t dir_dmg_scale;       /* $C539: facing/direction damage modifier */
    uint8_t pad_3a[2];
    uint8_t name_grid_cursor;    /* $C53C */
    uint8_t pad_3d[3];
    uint8_t monster_hit_slot;    /* $C540 */
    uint8_t attack_check_idx;    /* $C541: 1..4 per-turn monster attack loop idx */
    uint8_t vram_step_idx;       /* $C542 */
    uint8_t anim_lookup_c543;    /* $C543 */
    uint8_t anim_lookup_c544;    /* $C544 */
    uint8_t anim_lookup_c545;    /* $C545 */
    uint8_t pad_46[10];
    uint8_t item_name_buf[8];    /* $C550-$C557: copied from Bank 6 ItemNames ($4F13) */
} RoomCombatState;

/* -------------------------------------------------------------------------
 * Major WRAM Buffers & Address Map Summary
 * -------------------------------------------------------------------------
 *   $C000-$C03F : SystemState (frame, video shadows, joypad, LCG RNG, bank)
 *   $C100-$C1FF : PlayerQuestState (stats, inventory, name, quest counters, $C1F0-$C1F7 HUD/text queue)
 *   $C200-$C2FF : Dungeon/Room generator scratch, HUD tile staging ($C210-$C21F),
 *                 secret-passage room wall bitmask ($C20F), monster spawn staging ($C220-$C23F),
 *                 room tile/overlay read cache ($C240-$C24F), tile anim state ($C259-$C25D),
 *                 item placement staging ($C270-$C27B), monster record copy ($C2E0+)
 *   $C300-$C3FF : Floor room-slot table (9 rooms x metadata / rotation entries)
 *   $C420-$C4FF : Active room index ($C420), stairs/exit/key/fairy/warp room tables ($C421-$C428),
 *                 8x8 room layout bitmask/buffer ($C430-$C4FF)
 *   $C500-$C55F : RoomCombatState (player room/pos, item & combat staging, item name buffer)
 *   $C5C0-$C7FF : MonsterSlot monsters[36] (16 bytes x 36 = 576 bytes)
 *   $C800-$CBFF : Room terrain & overlay tile buffers (1 KB)
 *   $D000-$D07F : Scratch 8x8 tile rotation/copy buffer
 *   $D080-$D0FF : Bank 7 sound driver state (cleared by Bank7_4014_InitSoundDriver)
 *   $D100-$D1FF : Queued VRAM tile-copy command buffer
 *   $D200-$D2FF : Floor/room visibility & discovery map
 *   $D300-$D3FF : Floor item / monster placement table
 *   $D400-$D4FF : Active monster slot working copy / lookup buffer
 *   $D500-$D5FF : Floor item instances buffer
 *   $D600-$D6FF : Room occupancy / overlay scratch buffer
 *   $D700-$D8FF : Animated tile source/destination frames (decompressed from Bank 7)
 *   $DA00-$DA9F : Primary shadow OAM (40 x OamEntry = 160 bytes)
 *   $DB00-$DB9F : Secondary shadow OAM buffer (triple-buffered rotation)
 *   $DC00-$DC9F : Tertiary shadow OAM buffer
 *   $DD00-$DD9F : Fourth OAM / DMA staging buffer (DMA'd by hOamDma at $FF90)
 *   $FF90-$FF99 : HRAM OAM DMA routine (hOamDma)
 * ------------------------------------------------------------------------- */

#define WRAM_MONSTERS_ADDR      0xC5C0u
#define WRAM_ROOM_TILES_ADDR    0xC800u
#define WRAM_SOUND_STATE_ADDR   0xD080u
#define WRAM_COPY_QUEUE_ADDR    0xD100u
#define WRAM_OAM_BUF0_ADDR      0xDA00u
#define WRAM_OAM_BUF1_ADDR      0xDB00u
#define WRAM_OAM_BUF2_ADDR      0xDC00u
#define WRAM_OAM_DMA_SRC_ADDR   0xDD00u
#define HRAM_OAM_DMA_ADDR       0xFF90u

#endif /* CAVE_NOIRE_WRAM_H */
