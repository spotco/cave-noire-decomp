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

/* High-level game scenes for pre-dungeon menu flow (Step 3.1) and dungeon (Step 3.2+). */
typedef enum {
    SCENE_TITLE           = 0u,  /* Konami / Title splash (Start -> Guild) */
    SCENE_GUILD           = 1u,  /* Guild menu: Quest vs Config */
    SCENE_CONFIG_AVATAR   = 2u,  /* Config step 1: Pentaro vs Hinako */
    SCENE_CONFIG_NAME     = 3u,  /* Config step 2: 8-char name entry grid */
    SCENE_QUEST_SELECT    = 4u,  /* Overworld map: choose Quest 1..4 */
    SCENE_LEVEL_SELECT    = 5u,  /* Overworld map: choose Level 1..10 */
    SCENE_QUEST_CONFIRM   = 6u,  /* Mission scroll: OK vs NO */
    SCENE_CHARACTER_SHEET = 7u,  /* Character sheet: name, portrait, stats */
    SCENE_ITEM_LOADOUT    = 8u,  /* 4 starting items revealed sequentially */
    SCENE_DUNGEON_READY   = 9u,  /* Menu->Dungeon transition handoff */
    SCENE_DUNGEON         = 10u, /* Active dungeon floor (Step 3.2+) */
    SCENE_CONFIG_MENU     = 11u  /* Config submenu: Exit / Rename / Erase ($67B0) */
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
#ifdef CAVE_NOIRE_ENHANCED
    , GUILD_OPTION_AUTO = 2u
#endif
} GuildOption;

typedef enum {
    CONFIRM_OPTION_OK = 0u,
    CONFIRM_OPTION_NO = 1u
} ConfirmOption;

/* Config submenu options matching Bank 1 $67B0-$6895 ($C02B / $C151). */
typedef enum {
    CONFIG_OPT_EXIT   = 1u, /* Return to Guild ($0772) */
    CONFIG_OPT_RENAME = 2u, /* Change Avatar/Name keeping progress ($0778) */
    CONFIG_OPT_ERASE  = 3u  /* Erase ALL SRAM data + re-register ($077E) */
} ConfigOption;

typedef enum {
    CONFIG_CONFIRM_NONE = 0u, /* Navigating options 1..3 */
    CONFIG_CONFIRM_OK   = 1u, /* Confirm prompt: OK ($C02B=4) */
    CONFIG_CONFIRM_NO   = 2u  /* Confirm prompt: NO ($C02B=5, default) */
} ConfigConfirmState;

/* All 31 real item IDs ($01-$1F, matching original Bank 6 ItemNames / $C140 / $D500). */
typedef enum {
    ITEM_NONE     = 0x00u,
    ITEM_HEAL     = 0x01u, /* Kaifuku: HP += Lucky, clamped to MaxHP (guaranteed slot 0) */
    ITEM_ANTIDOTE = 0x02u, /* Dokukeshi: cure poison */
    ITEM_FIRE     = 0x03u, /* Fire: single-target spell (12..15 dmg by quest level) */
    ITEM_STAIRS   = 0x04u, /* Oriru: carve stairs down ($10) on adjacent $09 tile */
    ITEM_BOULDER  = 0x05u, /* Ganseki: fill hole/lava/crack ($09) or place boulder ($1C) */
    ITEM_LUCK     = 0x06u, /* Luck: permanent +1 Lucky on pickup (no slot kept) */
    ITEM_ORB      = 0x07u, /* Orb: Quest 3 objective; use scans floor for Orb/equip */
    ITEM_ATTACK   = 0x08u, /* Kougeki: temp +4..+6 ATK for 5..14 turns */
    ITEM_DEFENSE  = 0x09u, /* Mamori: temp +4..+6 DEF for 5..14 turns */
    ITEM_CLOAK    = 0x0Au, /* Toumei: invisibility for 8..16 turns */
    ITEM_HEAL_B   = 0x0Bu, /* Duplicate Kaifuku ID (identical Lucky-scaled heal) */
    ITEM_FLIGHT   = 0x0Cu, /* Tobu: free-aim in-room teleport */
    ITEM_LAMPLIT  = 0x0Du, /* Akari: illuminate dark room */
    ITEM_FAIGAA   = 0x0Eu, /* Faigaa: 2x2 area spell (14 dmg per occupied cell) */
    ITEM_UNUSED_F = 0x0Fu, /* Unused no-op in Bank 1 $519D dispatch */
    ITEM_GOLD_A   = 0x10u, /* Exposed floor gold pile (scales by floor/2 + 1) */
    ITEM_GOLD_B   = 0x11u, /* Exposed floor gold pile (scales by Lucky/2) */
    ITEM_HP_UP    = 0x12u, /* HP no Moto: permanent +1 MaxHP & +1 HP on pickup */
    ITEM_CHANGE   = 0x13u, /* Change: transform all monsters in current room */
    ITEM_KEY      = 0x14u, /* Kagi: unlock adjacent Fairy Cage ($22); Fairy L1-2 slot 1 */
    ITEM_UNUSED15 = 0x15u, /* Unused no-op */
    ITEM_UNUSED16 = 0x16u, /* Unused no-op */
    ITEM_UNUSED17 = 0x17u, /* Unused no-op */
    ITEM_SWORD_1  = 0x18u, /* Mahou no Ken (+1 ATK) */
    ITEM_SWORD_2  = 0x19u, /* Honoo no Ken (+2 ATK) */
    ITEM_SWORD_3  = 0x1Au, /* Inazuma no Ken (+3 ATK) */
    ITEM_SWORD_4  = 0x1Bu, /* Densetsu no Ken (+5 ATK) */
    ITEM_SHIELD_1 = 0x1Cu, /* Ki no Tate (+1 DEF) */
    ITEM_SHIELD_2 = 0x1Du, /* Tetsu no Tate (+2 DEF) */
    ITEM_SHIELD_3 = 0x1Eu, /* Hagane no Tate (+3 DEF) */
    ITEM_SHIELD_4 = 0x1Fu  /* Densetsu no Tate (+5 DEF) */
} ItemId;

/* Active temporary buff kind (provenance: WRAM $C14B). */
typedef enum {
    BUFF_NONE    = 0x00u,
    BUFF_ATTACK  = 0x08u,
    BUFF_DEFENSE = 0x09u,
    BUFF_CLOAK   = 0x0Au
} BuffKind;

/* In-dungeon interactive substate (provenance: WRAM $C125). */
typedef enum {
    SUBSTATE_EXPLORE      = 0u, /* Normal exploration ($C125=1) */
    SUBSTATE_TARGET_ADJ   = 1u, /* Adjacent monster attack / closed chest open ($C125=6/7) */
    SUBSTATE_ITEM_MENU    = 2u, /* Action selector: Use / Drop / Close ($C125=2, $C02B) */
    SUBSTATE_AIM_CURSOR   = 3u, /* Free-moving aim cursor: Fire/Boulder/Flight/Faigaa ($C125=8/11) */
    SUBSTATE_ADJ_ITEM     = 4u, /* Adjacent tile confirm: Stairs ($04) / Key ($14) ($C125=9/10) */
    SUBSTATE_ITEM_SLOT    = 5u, /* 2x4 inventory slot grid for Use or Drop ($C125=3, $C031) */
    SUBSTATE_POPUP        = 6u, /* Dismissible pickup/stat/orb-scan dialog ($C125=4/5/$0E/$18) */
    SUBSTATE_PAUSE_MENU   = 7u, /* START pause menu: Map / Status / BGM / Retire ($C125=$0F) */
    SUBSTATE_PAUSE_STATUS = 8u, /* Pause -> Character Sheet status view ($C125=$10) */
    SUBSTATE_PAUSE_MAP    = 9u  /* Pause -> Visited Floor Map view ($C125=$11) */
} DungeonSubstate;

/* Pause Menu option cursor (provenance: Bank 1 $650F-$65E8, WRAM $C02B). */
typedef enum {
    PAUSE_OPT_MAP    = 0u,
    PAUSE_OPT_STATUS = 1u,
    PAUSE_OPT_BGM    = 2u,
#ifdef CAVE_NOIRE_ENHANCED
    PAUSE_OPT_AUTO   = 3u,
    PAUSE_OPT_RETIRE = 4u
#else
    PAUSE_OPT_RETIRE = 3u
#endif
} PauseMenuOption;

/* Item Menu top-level action selector (provenance: WRAM $C02B). */
typedef enum {
    ITEM_ACTION_USE   = 0u,
    ITEM_ACTION_DROP  = 1u,
    ITEM_ACTION_CLOSE = 2u
} ItemMenuAction;

/* Active popup kind while in SUBSTATE_POPUP (provenance: WRAM $C125=4/5/$0E/$18). */
typedef enum {
    POPUP_NONE        = 0u,
    POPUP_PICKUP_GOLD = 1u, /* $C125=4: Gold picked up (A/B dismiss -> post-turn) */
    POPUP_PICKUP_ITEM = 2u, /* $C125=5: Item picked up (A dismiss -> stat popup or post-turn) */
    POPUP_STAT        = 3u, /* $C125=$0E: Camp stats update screen (A/B dismiss -> post-turn) */
    POPUP_ORB_SCAN    = 4u  /* $C125=$18: Orb floor-scan message (A/B dismiss -> EXPLORE, 0 turns) */
} PopupKind;

/* Adjacent target kind for SUBSTATE_TARGET_ADJ. */
typedef enum {
    TARGET_NONE    = 0u,
    TARGET_MONSTER = 1u,
    TARGET_CHEST   = 2u
} TargetKind;

/* Cardinal direction bitmasks matching Bank 2 $61D8/$61E8/$61F8 exit tables. */
typedef enum {
    DIR_BIT_NORTH = 0x01u,
    DIR_BIT_EAST  = 0x02u,
    DIR_BIT_SOUTH = 0x04u,
    DIR_BIT_WEST  = 0x08u
} DungeonDirBit;

/* Cardinal direction indices (matching room corridor/secret cursor arrays). */
typedef enum {
    DIR_NORTH = 0u,
    DIR_EAST  = 1u,
    DIR_SOUTH = 2u,
    DIR_WEST  = 3u
} DungeonDir;

/* Player facing direction (provenance: WRAM $C510 & Bank 0 $368E / $32B9 OAM tiles). */
typedef enum {
    FACING_RIGHT = 0u, /* dr= 0, dc=+1, OAM tiles $00/$02 */
    FACING_LEFT  = 1u, /* dr= 0, dc=-1, OAM tiles $04/$06 */
    FACING_UP    = 2u, /* dr=-1, dc= 0, OAM tiles $08/$0A */
    FACING_DOWN  = 3u  /* dr=+1, dc= 0, OAM tiles $0C/$0E */
} PlayerFacing;

/* Outcome of the most recent world/combat/item interaction step (Steps 3.3-3.4). */
typedef enum {
    WORLD_EVENT_NONE              = 0u,
    WORLD_EVENT_MOVED             = 1u,
    WORLD_EVENT_ROOM_CHANGED      = 2u,
    WORLD_EVENT_BLOCKED           = 3u,
    WORLD_EVENT_SECRET_OPENED     = 4u,
    WORLD_EVENT_WARPED            = 5u,
    WORLD_EVENT_STAIRS_DESCENDED  = 6u,
    WORLD_EVENT_HOLE_FELL         = 7u,
    WORLD_EVENT_LAVA_DEATH        = 8u,
    WORLD_EVENT_CRACK_JUMPED      = 9u,
    WORLD_EVENT_QUEST_CLEARED     = 10u,
    WORLD_EVENT_FLOOR_GEN_FAILED  = 11u,
    WORLD_EVENT_RETURNED_TO_GUILD = 12u,
    /* Step 3.4 combat, monster & item events */
    WORLD_EVENT_TARGET_SELECTED   = 13u,
    WORLD_EVENT_PLAYER_ATTACKED   = 14u,
    WORLD_EVENT_MONSTER_KILLED    = 15u,
    WORLD_EVENT_CHEST_OPENED      = 16u,
    WORLD_EVENT_ITEM_PICKED_UP    = 17u,
    WORLD_EVENT_GOLD_PICKED_UP    = 18u,
    WORLD_EVENT_ITEM_USED         = 19u,
    WORLD_EVENT_ITEM_DROPPED      = 20u,
    WORLD_EVENT_PLAYER_POISONED   = 21u,
    WORLD_EVENT_PLAYER_DIED       = 22u,
    WORLD_EVENT_MONSTER_ATTACKED  = 23u,
    WORLD_EVENT_FAIRY_RESCUED     = 24u,
    WORLD_EVENT_EXIT_APPEARED     = 25u,
    WORLD_EVENT_WAITED            = 26u
} WorldEvent;

/* Proximity / terrain warning flags (provenance: Bank 0 $3743/$3772/$3787). */
typedef enum {
    WORLD_WARN_NONE        = 0x00u,
    WORLD_WARN_SECRET_NEAR = 0x01u, /* '?'  secret passage within Chebyshev distance 1 */
    WORLD_WARN_CRACK_AHEAD = 0x02u, /* '!!' crack ($1D/$23) directly ahead in player_facing */
    WORLD_WARN_TRAP_FLOOR  = 0x04u  /* Standing on $0F crumbled floor */
} WorldWarningBits;

/* High-level outcome of an active dungeon run. */
typedef enum {
    RUN_ACTIVE    = 0u,
    RUN_GAME_OVER = 1u,
    RUN_CLEARED   = 2u
} DungeonRunOutcome;

/* Dirty flags signalling the hardware view layer what needs redrawing. */
typedef enum {
    VIEW_DIRTY_NONE  = 0x00u,
    VIEW_DIRTY_ROOM  = 0x01u,
    VIEW_DIRTY_HUD   = 0x02u,
    VIEW_DIRTY_FLOOR = 0x04u,
    VIEW_DIRTY_ALL   = 0x07u
} DungeonViewDirtyBits;

/* Key dungeon terrain tile IDs (provenance: Bank 0 $2D8B / sprite_index.yaml). */
typedef enum {
    TILE_VOID        = 0x00u,
    TILE_FLOOR       = 0x09u, /* Standard walkable dungeon floor */
    TILE_HOLE        = 0x0Eu,
    TILE_CRUMBLED    = 0x0Fu, /* Crumbled trap floor ($1F -> $0F on step) */
    TILE_STAIRS_DOWN = 0x10u,
    TILE_EXIT_DOOR   = 0x11u,
    TILE_BRIDGE_A    = 0x15u,
    TILE_BRIDGE_B    = 0x16u,
    TILE_BRIDGE_C    = 0x17u,
    TILE_PILLAR_CAP  = 0x18u,
    TILE_LAVA_A      = 0x19u,
    TILE_LAVA_B      = 0x1Au,
    TILE_LAVA_PIER   = 0x1Bu,
    TILE_BOULDER     = 0x1Cu, /* Placed boulder obstacle (Ganseki $05) */
    TILE_CRACK       = 0x1Du,
    TILE_PILLAR_BODY = 0x1Eu,
    TILE_CRUMBLE     = 0x1Fu, /* Crumbles into $0F when stepped on (Bank 1 $6932) */
    TILE_WARP        = 0x20u,
    TILE_DARK_FOG    = 0x21u, /* Rendered metatile for hidden fog-of-war cells */
    TILE_FAIRY_CAGE  = 0x22u,
    TILE_CRACK_RAW   = 0x23u
} DungeonTileId;

#define MODEL_NAME_LEN           8u
#define MODEL_INVENTORY_SIZE     8u
#define MODEL_STARTING_ITEMS     4u
#define MODEL_QUEST_COUNT        4u
#define MODEL_MAX_LEVEL          10u /* Levels 1..9 + Master (10) */
#define MODEL_MASTER_CLEARED     11u /* 0x0B in $A002-$A005: Master (L10) cleared */
#define MODEL_NAME_CHAR_SPACE    0x3Au
#define MODEL_LOADOUT_STEP_TICKS 48u /* 0x30 frames per item reveal ($5F07) */

#define DUNGEON_MAX_ROOMS        9u
#define DUNGEON_GRID_DIM         8u  /* 8x8 floor room-placement grid */
#define DUNGEON_GRID_CELLS       64u
#define DUNGEON_ROOM_ROWS        8u  /* Playable/visible room height */
#define DUNGEON_ROOM_COLS        10u /* Playable/visible room width */
#define DUNGEON_MAX_OVERLAYS     128u /* Overlay slots 0..127 matching ASM $D500-$D57F / $D600-$D67F */
#define DUNGEON_ITEM_POOL_SIZE   32u
#define DUNGEON_MAX_MONSTERS     36u /* 36 floor-wide monster slots ($C5C0-$C7FF) */
#define DUNGEON_ROOM_NONE        0xFFu
#define DUNGEON_CURSOR_NONE      0x80u
#define DUNGEON_OVERLAY_FLAG     0x80u /* Bit 7 of tile = index into overlay_item[] */
#define DUNGEON_CHEST_CLOSED_BIT 0x80u /* Bit 7 of overlay_item[] = unopened chest */
#define WORLD_HOLE_FALL_DAMAGE   4u    /* HP lost when falling into a hole ($3554) */
#define WORLD_CRACK_JUMP_WINDOW  16u   /* Frame window for double-tap crack jump */
#define WORLD_FACING_NONE        0xFFu
#define COMBAT_DAMAGE_POISON     0xFFu /* Special damage code inflicting 5-turn poison */
#define COMBAT_POISON_DURATION   5u    /* Turns of poison inflicted by venomous hit ($5B98) */
#define SRAM_SAVE_SIZE           512u  /* Original $A000-$A1FF SRAM block */

typedef struct {
    uint8_t avatar;                           /* AvatarKind (0=Pentaro, 1=Hinako) */
    uint8_t name[MODEL_NAME_LEN];             /* Cave Noire charmap bytes, $3A=space */
    uint8_t name_len;                         /* Active cursor index 0..8 */
} PlayerProfile;

typedef struct {
    uint8_t hp;                               /* Binary 0..99 (10..13 at quest start) */
    uint8_t max_hp;
    uint8_t attack;
    uint8_t defense;
    uint8_t lucky;
} PlayerStats;

typedef struct {
    uint8_t quest_type;                       /* QuestKind (1..4) */
    uint8_t quest_level;                      /* 1..10 */
    uint8_t quest_target;                     /* Numeric target from Bank 2 $6E10-$6E37 */
    uint8_t unlocked_level[MODEL_QUEST_COUNT]; /* Max selectable level per quest (1..10) */
    uint8_t selected_level[MODEL_QUEST_COUNT]; /* Remembered level per quest (1..10) */
} QuestSelection;

typedef struct {
    uint8_t guild_cursor;                     /* GuildOption (0=Quest, 1=Config) */
    uint8_t map_row;                          /* 0=top (Gold/Orb), 1=bottom (Monster/Fairy) */
    uint8_t map_col;                          /* 0=left (Gold/Monster), 1=right (Orb/Fairy) */
    uint8_t confirm_cursor;                   /* ConfirmOption (0=OK, 1=NO) */
    uint8_t config_option;                    /* ConfigOption (1=Exit,2=Rename,3=Erase) */
    uint8_t config_confirm;                   /* ConfigConfirmState (0=none,1=OK,2=NO) */
    uint8_t name_grid_row;                    /* 0..3 */
    uint8_t name_grid_col;                    /* 0..14 */
    uint8_t loadout_revealed;                 /* 0..4 items revealed on loadout screen */
    uint8_t loadout_timer;                    /* Countdown ticks until next item reveal */
    uint8_t frame_ticks;                      /* Wrapping frame counter for cursor blink */
    uint8_t bgm_muted;                        /* $C112: 0=BGM ON, 1=BGM OFF (Pause opt 2) */
#ifdef CAVE_NOIRE_ENHANCED
    uint8_t auto_enabled;                     /* Enhanced only: 0=AUTO OFF (default), 1=AUTO ON */
#endif
} MenuUiState;

/* Single generated room on the current dungeon floor (provenance: $C300/$C800/$C460). */
typedef struct {
    uint8_t  active;                          /* 0=unused, 1..9=room_id */
    uint8_t  template_id;                     /* Bank 3 $55D5 room template index */
    uint8_t  flip_flags;                      /* bit 0 = V-flip, bit 1 = H-flip */
    uint8_t  open_exits;                      /* DIR_BIT_* mask of open corridors */
    uint8_t  secret_exits;                    /* DIR_BIT_* mask of secret walls */
    uint8_t  grid_row;                        /* 0..7 row on 8x8 floor grid */
    uint8_t  grid_col;                        /* 0..7 col on 8x8 floor grid */
    uint8_t  corridor_pos[4];                 /* N(col), E(row), S(col), W(row) */
    uint8_t  secret_cursor_row[4];            /* N/E/S/W secret carve start row (0x80=none) */
    uint8_t  secret_cursor_col[4];            /* N/E/S/W secret carve start col (0x80=none) */
    uint8_t  tiles[DUNGEON_ROOM_ROWS][DUNGEON_ROOM_COLS]; /* Raw terrain or 0x80|overlay_idx */
    uint16_t dark_rows[DUNGEON_ROOM_ROWS];    /* Bit `col` == 1 => tile hidden in darkness */
} DungeonRoom;

/* Complete current-floor dungeon state (provenance: $C300-$CBFF, $D500-$D67F, $C420-$C4FF). */
typedef struct {
    uint8_t     active_room;                  /* 1..room_count (0 = not generated) */
    uint8_t     room_count;                   /* 1..9 */
    uint8_t     theme_id;                     /* 0..3 ((quest_type - 1) & 3) */
    uint8_t     max_floor;                    /* Binary max floor for quest/level */
    uint8_t     spawn_tier;                   /* 0..7 ($C105) */
    uint8_t     layout_tier;                  /* 0..9 ($C106) */
    uint8_t     floor_transform;              /* 0..7 ($C200: bit0=V, bit1=H, bit2=RotCCW) */
    uint8_t     is_dark_floor;                /* 0=lit, 1=dark/fog-of-war ($C116) */
    uint8_t     start_room;                   /* 1..room_count ($C422) */
    uint8_t     stairs_room;                  /* 1..room_count ($C423) */
    uint8_t     exit_room;                    /* 1..room_count ($C424) */
    uint8_t     key_room;                     /* 1..room_count ($C425) */
    uint8_t     fairy_room;                   /* 1..room_count ($C426) */
    uint8_t     warp_a_room;                  /* 1..room_count or DUNGEON_ROOM_NONE ($C427) */
    uint8_t     warp_b_room;                  /* 1..room_count or DUNGEON_ROOM_NONE ($C428) */
    uint8_t     player_row;                   /* 0..7 spawn/current row ($C503) */
    uint8_t     player_col;                   /* 0..9 spawn/current col ($C504) */
    uint8_t     player_facing;                /* PlayerFacing ($C510: 0=R,1=L,2=U,3=D) */
    uint8_t     last_world_event;             /* WorldEvent of most recent action */
    uint8_t     warning_flags;                /* WorldWarningBits ('?', '!!', trap) */
    uint8_t     run_outcome;                  /* DungeonRunOutcome (active/over/cleared) */
    uint8_t     crack_tap_dir;                /* Pending double-tap jump facing (0xFF=none) */
    uint8_t     crack_tap_timer;              /* Frames remaining in crack-jump window */
    uint8_t     view_dirty;                   /* DungeonViewDirtyBits for hardware renderer */
    uint16_t    turn_count;                   /* Monotonic committed turn counter */
    uint8_t     overlay_count;                /* Number of populated overlay slots (0..63) */
    uint8_t     quest_complete;               /* 0=in progress, 1=exit door open ($C103>=2) */
    uint8_t     quest_progress;               /* Binary quest objective progress */
    uint16_t    visited_rooms;                /* Bit (room_id-1) set when room entered (+$12) */
    uint8_t     floor_grid[DUNGEON_GRID_CELLS]; /* 8x8 grid: 0=empty, 1..9=room_id ($C4C0) */
    uint8_t     item_pool[DUNGEON_ITEM_POOL_SIZE]; /* Depleting 32-entry weight pool ($C190) */
    uint8_t     overlay_item[DUNGEON_MAX_OVERLAYS]; /* $D500: bit7=closed chest, low7=ItemId */
    uint8_t     overlay_under_tile[DUNGEON_MAX_OVERLAYS]; /* $D600: terrain restored on pickup */
    DungeonRoom rooms[DUNGEON_MAX_ROOMS];     /* Indexed [room_id - 1] */
} DungeonState;

/* Active floor monster slot (provenance: WRAM $C5C0-$C7FF, 36 slots). */
typedef struct {
    uint8_t class_id;                         /* 0=empty; 2..27 Bank 2 $5EA2 index */
    uint8_t room_id;                          /* 1..9 room-of-origin tag (+$01) */
    uint8_t row;                              /* 0..7 tile row (+$02) */
    uint8_t col;                              /* 0..9 tile col (+$03) */
    uint8_t anim_state;                       /* +$04 blink/animation base */
    uint8_t anim_mask;                        /* +$05 XOR blink mask */
    uint8_t hp;                               /* +$06 binary current HP (0..99) */
    uint8_t attack;                           /* +$07 binary attack */
    uint8_t combat_table;                     /* +$08 Bank 2 $615A row index (0..6) */
    uint8_t defense;                          /* +$09 binary defense (0..99, 99=immune) */
    uint8_t drop_item;                        /* +$0A ItemId dropped on kill (0=none) */
    uint8_t flags;                            /* +$0D bit0=dir-only, bit5=passive */
    uint8_t extra_state;                      /* +$0E initial HP for Mimic wake check */
    uint8_t ai_state;                         /* +$0F direction/AI state counter */
} MonsterSlot;

/* Combat, equipment, status, item-targeting, monster-array & SRAM state (Step 3.4). */
typedef struct {
    uint8_t     sword_bonus;                  /* $C12D: +0/+1/+2/+3/+5 from best sword */
    uint8_t     shield_bonus;                 /* $C12F: +0/+1/+2/+3/+5 from best shield */
    uint8_t     temp_atk_bonus;               /* $C12E: Kougeki ($08) temp bonus */
    uint8_t     temp_def_bonus;               /* $C130: Mamori ($09) temp bonus */
    uint8_t     active_buff;                  /* $C14B: BuffKind (0/$08/$09/$0A) */
    uint8_t     buff_turns;                   /* $C14C: turns remaining on active_buff */
    uint8_t     poison_turns;                 /* $C131: turns remaining on poison (0=OK) */
    uint8_t     substate;                     /* DungeonSubstate (explore/target/menu/aim) */
    uint8_t     auto_target_pending;          /* 1=step lock-on ($C125=7), 0=manual ($C125=6) */
    uint8_t     room_entry_mercy;             /* $C25F: 1 on room entry/warp until next turn */
    uint8_t     target_kind;                  /* TargetKind (none/monster/chest) */
    uint8_t     target_slot;                  /* Monster slot 0..35 or overlay slot 1..63 */
    uint8_t     cursor_row;                   /* Target / aim cursor row (0..7) */
    uint8_t     cursor_col;                   /* Target / aim cursor col (0..9) */
    uint8_t     item_menu_cursor;             /* $C031: 0..7 selected slot in 2x4 item grid */
    uint8_t     item_menu_action;             /* $C02B: ItemMenuAction (0=Use,1=Drop,2=Close) */
    uint8_t     popup_kind;                   /* PopupKind when substate==SUBSTATE_POPUP */
    uint8_t     stat_popup_kind;              /* $C51B: 0=Heal,1=MaxHP,2=Atk/Sw,3=Def/Sh,4=Luck,5=Antidote,6=Heal-B */
    uint8_t     pending_pickup_id;            /* $C516: item ID awaiting $C125=5 A-confirm */
    uint8_t     pending_item_id;              /* $C514 item ID awaiting cursor confirm */
    uint8_t     last_damage;                  /* Most recent combat damage (0xFF=poison) */
    uint8_t     last_combat_actor;            /* 0=none, 1=player, 2=monster */
    uint8_t     last_orb_scan_result;         /* $C268 Orb ($07) floor-scan hint code */
    uint8_t     monster_spawn_counter;        /* $C18E spawn counter (drop every 8th) */
    uint8_t     fairy_cage_under_tile;        /* $C266 tile restored by Kagi ($09/$10) */
    uint8_t     replace_class_a;              /* $C264 Change ($13) candidate class A */
    uint8_t     replace_class_b;              /* $C265 Change ($13) candidate class B */
    uint8_t     sram_valid;                   /* 1 if valid SRAM save loaded/written */
    uint8_t     room_spawn_bucket[DUNGEON_MAX_ROOMS];  /* $C449-$C451 encounter bucket */
    uint8_t     room_monster_budget[DUNGEON_MAX_ROOMS]; /* per-room size budget (<=20) */
    MonsterSlot monsters[DUNGEON_MAX_MONSTERS];         /* 36 floor-wide monster slots */
} CombatState;

/* Root game state struct (platform-independent, oracle-inspectable via _g_model_layout v3). */
typedef struct {
    uint8_t        scene;                     /* SceneId */
    uint8_t        current_floor;             /* 1-based dungeon floor */
    uint16_t       rng_state;                 /* 16-bit LCG RNG state */
    PlayerProfile  profile;
    QuestSelection quest;
    PlayerStats    stats;
    uint8_t        inventory[MODEL_INVENTORY_SIZE];
    MenuUiState    ui;
    DungeonState   dungeon;
    CombatState    combat;
} GameModel;

#endif /* CAVE_NOIRE_GAME_MODEL_H */
