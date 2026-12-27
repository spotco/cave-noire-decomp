/*
 * Cave Noire — Platform-Independent Game State Model (c_src/game_model.h)
 *
 * Pure C99 domain structs and enums with ZERO GBDK / hardware dependencies.
 * Original WRAM addresses are noted only as provenance, not layout constraints.
 */

#ifndef CAVE_NOIRE_GAME_MODEL_H
#define CAVE_NOIRE_GAME_MODEL_H

#include <stdint.h>
#include <stdbool.h>

/* Platform-independent joypad button bitmask (mapped by runtime layer). */
typedef enum {
    INPUT_NONE   = 0x00u,
    INPUT_RIGHT  = 0x01u,
    INPUT_LEFT   = 0x02u,
    INPUT_UP     = 0x04u,
    INPUT_DOWN   = 0x08u,
    INPUT_A      = 0x10u,
    INPUT_B      = 0x20u,
    INPUT_SELECT = 0x40u,
    INPUT_START  = 0x80u
} InputBits;

/* High-level game scenes for pre-dungeon menu flow (Step 3.1) and dungeon handoff. */
typedef enum {
    SCENE_TITLE           = 0u, /* Konami / Title splash (Start -> Guild) */
    SCENE_GUILD           = 1u, /* Guild menu: Quest vs Config */
    SCENE_CONFIG_AVATAR   = 2u, /* Config step 1: Pentaro vs Hinako */
    SCENE_CONFIG_NAME     = 3u, /* Config step 2: 8-char name entry grid */
    SCENE_QUEST_SELECT    = 4u, /* Overworld map: choose Quest 1..4 */
    SCENE_LEVEL_SELECT    = 5u, /* Overworld map: choose Level 1..10 */
    SCENE_QUEST_CONFIRM   = 6u, /* Mission scroll: OK vs NO */
    SCENE_CHARACTER_SHEET = 7u, /* Character sheet: name, portrait, stats */
    SCENE_ITEM_LOADOUT    = 8u, /* 4 starting items revealed sequentially */
    SCENE_DUNGEON_READY   = 9u  /* Step 3.2 dungeon entry handoff */
} SceneId;

/* Quest types matching original $C101 (1-based). */
typedef enum {
    QUEST_NONE    = 0u,
    QUEST_MONSTER = 1u, /* Bottom-left on map  (target table Bank 2 $6E10) */
    QUEST_GOLD    = 2u, /* Top-left on map     (target table Bank 2 $6E1A) */
    QUEST_ORB     = 3u, /* Top-right on map    (target table Bank 2 $6E24) */
    QUEST_FAIRY   = 4u  /* Bottom-right on map (target table Bank 2 $6E2E) */
} QuestKind;

/* Character avatar / default-name slot matching original $C127. */
typedef enum {
    AVATAR_PENTARO = 0u,
    AVATAR_HINAKO  = 1u
} AvatarKind;

typedef enum {
    GUILD_OPTION_QUEST  = 0u,
    GUILD_OPTION_CONFIG = 1u
} GuildOption;

typedef enum {
    CONFIRM_OPTION_OK = 0u,
    CONFIRM_OPTION_NO = 1u
} ConfirmOption;

/* Key starting item IDs (matching original Bank 6 ItemNames / $C140 inventory). */
typedef enum {
    ITEM_NONE     = 0x00u,
    ITEM_HEAL     = 0x01u, /* Guaranteed in slot 0 ($5F2C) */
    ITEM_ANTIDOTE = 0x02u,
    ITEM_FIRE     = 0x03u,
    ITEM_STAIRS   = 0x04u,
    ITEM_BOULDER  = 0x05u,
    ITEM_LUCK     = 0x06u,
    ITEM_ATTACK   = 0x08u,
    ITEM_DEFENSE  = 0x09u,
    ITEM_CLOAK    = 0x0Au,
    ITEM_FLIGHT   = 0x0Bu,
    ITEM_LAMPLIT  = 0x0Du,
    ITEM_KEY      = 0x14u  /* Guaranteed in slot 1 for Fairy Quest Levels 1-2 */
} ItemId;

#define MODEL_NAME_LEN          8u
#define MODEL_INVENTORY_SIZE    8u
#define MODEL_STARTING_ITEMS    4u
#define MODEL_QUEST_COUNT       4u
#define MODEL_MAX_LEVEL         10u /* Levels 1..9 + Master (10) */
#define MODEL_NAME_CHAR_SPACE   0x3Au
#define MODEL_LOADOUT_STEP_TICKS 48u /* 0x30 frames per item reveal ($5F07) */

typedef struct {
    uint8_t avatar;                      /* AvatarKind (0=Pentaro, 1=Hinako) */
    uint8_t name[MODEL_NAME_LEN];        /* Cave Noire charmap bytes, $3A=space */
    uint8_t name_len;                    /* Active cursor index 0..8 */
} PlayerProfile;

typedef struct {
    uint8_t hp;                          /* Binary 10..13 at quest start */
    uint8_t max_hp;
    uint8_t attack;
    uint8_t defense;
    uint8_t lucky;
} PlayerStats;

typedef struct {
    uint8_t quest_type;                  /* QuestKind (1..4) */
    uint8_t quest_level;                 /* 1..10 */
    uint8_t quest_target;                /* Numeric target from Bank 2 $6E10-$6E37 */
    uint8_t unlocked_level[MODEL_QUEST_COUNT]; /* Max selectable level per quest (1..10) */
    uint8_t selected_level[MODEL_QUEST_COUNT]; /* Remembered level per quest (1..10) */
} QuestSelection;

typedef struct {
    uint8_t guild_cursor;                /* GuildOption (0=Quest, 1=Config) */
    uint8_t map_row;                     /* 0=top (Gold/Orb), 1=bottom (Monster/Fairy) */
    uint8_t map_col;                     /* 0=left (Gold/Monster), 1=right (Orb/Fairy) */
    uint8_t confirm_cursor;              /* ConfirmOption (0=OK, 1=NO) */
    uint8_t name_grid_row;               /* 0..3 */
    uint8_t name_grid_col;               /* 0..14 */
    uint8_t loadout_revealed;            /* 0..4 items revealed on loadout screen */
    uint8_t loadout_timer;               /* Countdown ticks until next item reveal */
    uint8_t frame_ticks;                 /* Wrapping frame counter for cursor blink */
} MenuUiState;

/* Root game state struct (platform-independent, oracle-inspectable). */
typedef struct {
    uint8_t        scene;                /* SceneId */
    uint8_t        current_floor;        /* 1-based dungeon floor */
    uint16_t       rng_state;            /* 16-bit LCG RNG state */
    PlayerProfile  profile;
    QuestSelection quest;
    PlayerStats    stats;
    uint8_t        inventory[MODEL_INVENTORY_SIZE];
    MenuUiState    ui;
} GameModel;

#endif /* CAVE_NOIRE_GAME_MODEL_H */
