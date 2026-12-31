/*
 * Cave Noire TI-84 Plus / SE — Shared Kernel & Overlay Interface (ti84/include/cn_ti84.h)
 *
 * Real-hardware memory map (strictly TI-84 Plus / SE Port $25 compliant):
 *   0x9D95..0xA7FF (2,667 B): Resident Kernel (crt0_ti84.s + cn_kernel.c)
 *   0xA800..0xBFFF (6,144 B): Swappable Overlay Slot (ov0..ov5 from Flash CNDATA.8xv)
 *   0x9340..0x963F (  768 B): plotSScreen     -> Ti84FrameBuffer (g_fb)
 *   0x9872..0x9B71 (  768 B): appBackUpScreen -> CnState (g_cn)
 *   0x86EC..0x89EB (  768 B): saveSScreen     -> CnFloor (g_fl)
 *   0x8A3A..0x8B79 (  320 B): statVars[0..319]-> g_tmp scratch buffer
 *   0x8B7A..0x8C4C (  210 B): statVars[320..] -> Kernel _BSS (zero initialized data!)
 */

#ifndef CN_TI84_H
#define CN_TI84_H

#include <stdint.h>
#include <stddef.h>
#include "ti84_lcd.h"
#include "cn_data_layout.h"

#define CN_OV_BASE_ADDR   0xAF80u
#define CN_OV_MAX_BYTES   (0xC000u - CN_OV_BASE_ADDR) /* 4,224 B */

/* Keypad action bitmask matching crt0_ti84.s `_ti84_hw_poll_raw` */
#define KEY_DOWN   0x01u
#define KEY_LEFT   0x02u
#define KEY_RIGHT  0x04u
#define KEY_UP     0x08u
#define KEY_A      0x10u  /* 2ND */
#define KEY_B      0x20u  /* ALPHA */
#define KEY_START  0x40u  /* ENTER */
#define KEY_SEL    0x80u  /* MODE */
#define KEY_DIRS   0x0Fu

/* Facing indices matching heroes_8x8.png sprite columns 0..3 */
#define FACE_LEFT   0u
#define FACE_RIGHT  1u
#define FACE_UP     2u
#define FACE_DOWN   3u

/* Screens */
enum {
    SCR_TITLE = 0,
    SCR_CHAR_SELECT,
    SCR_GUILD,
    SCR_CONFIG,
    SCR_STATS,
    SCR_QUEST_MAP,
    SCR_QUEST_CONFIRM,
    SCR_TREE_LOADOUT,
    SCR_DUNGEON,
    SCR_ITEM_MENU,
    SCR_PAUSE,
    SCR_MAP,
    SCR_CHAR_SHEET,
    SCR_PICKUP,
    SCR_QUEST_CLEAR,
    SCR_CERT,
    SCR_SHRINE,
    SCR_GAME_OVER,
    SCR_EXIT
};

/* Quest Types (1..4) */
#define Q_MONSTER  1u
#define Q_GOLD     2u
#define Q_ORB      3u
#define Q_FAIRY    4u

/* 16 Room Tile IDs (0..15, nibble-packed 2 tiles/byte in CnFloor) */
enum {
    T_FLOOR = 0,
    T_FLOOR_ALT,
    T_WALL_H,
    T_WALL_V,
    T_WALL_CORNER,
    T_WALL_BLOCK,
    T_PILLAR,
    T_CRACK,
    T_HOLE,
    T_STAIRS,
    T_EXIT_DOOR,
    T_LAVA,
    T_BRIDGE,
    T_WARP,
    T_FAIRY_CAGE,
    T_FOG
};

/* 27 Item IDs matching ti84/assets/catalog.json & items_8x8.png */
enum {
    IT_NONE = 0,
    IT_HEAL = 1,
    IT_ANTIDOTE = 2,
    IT_FIRE = 3,
    IT_STAIRS = 4,
    IT_BOULDER = 5,
    IT_LUCK = 6,
    IT_ORB = 7,
    IT_ATTACK = 8,
    IT_DEFENSE = 9,
    IT_CLOAK = 10,
    IT_HEAL_PLUS = 11,
    IT_FLIGHT = 12,
    IT_LAMPLIT = 13,
    IT_BLAZE = 14,
    IT_GOLD = 15,
    IT_HP_BOOST = 16,
    IT_CHANGE = 17,
    IT_KEY = 18,
    IT_SWD_1 = 19,
    IT_SWD_2 = 20,
    IT_SWD_3 = 21,
    IT_SWD_4 = 22,
    IT_SHD_1 = 23,
    IT_SHD_2 = 24,
    IT_SHD_3 = 25,
    IT_SHD_4 = 26
};

#define CHEST_CLOSED_BIT  0x80u

/* UI Icon offsets inside CND_OFF_UI_ICONS */
#define UI_OFF_HAND     0u
#define UI_OFF_FOG_EYES 8u
#define UI_OFF_HEART    16u
#define UI_OFF_SKULL    21u
#define UI_OFF_COIN     26u
#define UI_OFF_ORB      31u
#define UI_OFF_FAIRY    36u
#define UI_OFF_KEY      41u
#define UI_OFF_SWORD    46u
#define UI_OFF_SHIELD   51u

/* Monster flags */
#define MFLAG_MIMIC_HIDDEN 0x01u
#define MFLAG_PASSIVE      0x02u
#define MFLAG_BOULROCK     0x04u
#define MFLAG_AWAKENED     0x08u
#define MFLAG_HURT_FLASH   0x10u

/* Warning flags */
#define WARN_SECRET   0x01u
#define WARN_CRACK    0x02u
#define WARN_TRAP     0x04u

/* VFX kinds */
enum {
    VFX_NONE = 0,
    VFX_FLOAT_TEXT,
    VFX_SLASH,
    VFX_RETICULE,
    VFX_BURST,
    VFX_LIGHT_RING,
    VFX_SPARKLE
};

/* Aiming modes */
enum {
    AIM_NONE = 0,
    AIM_FIRE,
    AIM_STAIRS,
    AIM_BOULDER,
    AIM_FLIGHT,
    AIM_BLAZE
};

/* 9 Swappable Overlays in Flash CNDATA.8xv (up to 10 slots) */
#define OV_MENUS_A   0u  /* Title, Char Select, Guild, Config, Stats */
#define OV_MENUS_B   1u  /* Quest Map, Confirm, Blessing Tree, Clear, Cert, Shrine, GameOver */
#define OV_RENDER    2u  /* Live Dungeon + HUD + Full 1-bit VFX + Transitions + Aiming */
#define OV_GEN       3u  /* Procedural 4-Quest x 10-Level Floor Generator */
#define OV_STEP      4u  /* Dungeon Movement & World Interactions */
#define OV_COMBAT    5u  /* All 26 Monsters, Bank 2 Combat, AI & Spells */
#define OV_MENUS_DUN 6u  /* Item Menu, Pause, Minimap, Char Sheet, Pickup Popup */
#define OV_ITEMS     7u  /* All 27 Usable Items, Aim Apply & Equip Recalc */
#define OV_AUTO      8u  /* Tactical Auto-Play AI (15-second idle takeover!) */

/* Exact 15-second inactivity threshold @ 15 MHz TI-84+ SE (845 ticks = 15.0 s exact!) */
#define CN_AUTO_IDLE_TICKS 845u

/* OV0 commands */
enum {
    OV0_TITLE = 0,
    OV0_CHAR_SELECT,
    OV0_GUILD,
    OV0_CONFIG,
    OV0_STATS
};

/* OV1 commands */
enum {
    OV1_QUEST_MAP = 0,
    OV1_QUEST_CONFIRM,
    OV1_TREE_LOADOUT,
    OV1_QUEST_CLEAR,
    OV1_CERT,
    OV1_SHRINE,
    OV1_GAME_OVER
};

/* OV2 (Render & VFX) commands */
enum {
    OV2_RENDER_PRESENT = 0,
    OV2_PLAY_VFX,
    OV2_ANIM_ROOM_WIPE,
    OV2_ANIM_DESCEND,
    OV2_ANIM_EXIT,
    OV2_ANIM_DEATH,
    OV2_AIM_LOOP
};

/* OV3 (Dungeon) commands & return codes */
enum {
    OV3_GEN_FLOOR = 0,
    OV3_STEP_INPUT
};
enum {
    DUN_RET_NONE = 0,
    DUN_RET_TURN_DONE,
    DUN_RET_ATTACK,
    DUN_RET_ROOM_MOVED,
    DUN_RET_NEXT_FLOOR,
    DUN_RET_FELL_HOLE,
    DUN_RET_OPEN_ITEMS,
    DUN_RET_OPEN_PAUSE,
    DUN_RET_PICKUP,
    DUN_RET_QUEST_CLEAR,
    DUN_RET_PLAYER_DIED,
    DUN_RET_AUTO_USE_ITEM
};

/* OV4 (Combat) commands */
enum {
    OV4_SPAWN_FLOOR = 0,
    OV4_PLAYER_ATTACK,
    OV4_MONSTER_TURN,
    OV4_SPELL_FIRE,
    OV4_SPELL_BLAZE,
    OV4_SPELL_CHANGE
};

/* OV6 (In-Dungeon Menus) & OV7 (Items) commands & return codes */
enum {
    OV6_ITEM_MENU = 0,
    OV6_PAUSE_MENU,
    OV6_FLOOR_MAP,
    OV6_CHAR_SHEET,
    OV6_PICKUP_POPUP
};
enum {
    OV7_USE_ITEM = 0,
    OV7_APPLY_AIM,
    OV7_RECALC_EQUIP
};
enum {
    OV5_RET_DONE = 0,
    OV5_RET_USE_ITEM,
    OV5_RET_TURN_USED,
    OV5_RET_SPELL_FIRE,
    OV5_RET_SPELL_BLAZE,
    OV5_RET_SPELL_CHANGE,
    OV5_RET_START_AIM,
    OV5_RET_DESCEND_STAIRS,
    OV5_RET_QUIT_TO_GUILD
};

/* Persistent Save Record (64 bytes -> CNSAVE AppVar) */
typedef struct CnSaveData {
    uint8_t magic[4];
    uint8_t hero_gender;
    uint8_t name_len;
    char    name[8];
    uint8_t clears[4][10];
    uint8_t max_unlocked[4];
    uint8_t sfx_on;
    uint8_t flags;
    uint8_t auto_enabled;       /* 1=AUTO ON (15s idle takeover), 0=AUTO OFF */
    uint8_t reserved[3];
} CnSaveData;

/* Active Monster Slot (14 B x 12 = 168 B) */
typedef struct CnMonster {
    uint8_t cid;
    uint8_t room;
    uint8_t r;
    uint8_t c;
    uint8_t hp;
    uint8_t max_hp;
    uint8_t atk;
    uint8_t def;
    uint8_t tbl;
    uint8_t w;
    uint8_t h;
    uint8_t flags;
    uint8_t drop_item;
    uint8_t ai_state;
} CnMonster;

/* Active VFX Slot (11 B x 6 = 66 B) */
typedef struct CnVfx {
    uint8_t kind;
    int8_t  x;
    int8_t  y;
    uint8_t timer;
    uint8_t max_timer;
    uint8_t param;
    char    text[5];
} CnVfx;

/* Floor Item / Chest Slot (4 B x 20 = 80 B) */
typedef struct CnFloorItem {
    uint8_t room;
    uint8_t rc;
    uint8_t item_id;
    uint8_t amount;
} CnFloorItem;

/* Main Game State (lives in appBackUpScreen 0x9872, <= 768 B!) */
typedef struct CnState {
    CnSaveData save;            /* 64 B */
    uint8_t screen;
    uint8_t prev_screen;
    uint8_t held_keys;
    uint8_t exit_req;
    uint8_t anim_tick;
    uint8_t shake_timer;
    uint8_t vfx_frames;
    uint8_t wipe_dir;
    uint16_t rng;

    uint8_t quest_type;
    uint8_t quest_level;
    uint8_t floor_num;
    uint8_t hp;
    uint8_t max_hp;
    uint8_t base_atk;
    uint8_t base_def;
    uint8_t luck;
    uint8_t sword_bonus;
    uint8_t shield_bonus;
    uint8_t temp_atk;
    uint8_t temp_def;
    uint8_t atk_turns;
    uint8_t def_turns;
    uint8_t cloak_turns;
    uint8_t poison_flag;
    uint8_t poison_timer;
    uint8_t gold;
    uint8_t keys;
    uint8_t quest_prog;
    uint8_t quest_target;
    uint8_t quest_complete;
    uint16_t turn_count;

    uint8_t inventory[8];
    uint8_t start_items[4];

    uint8_t p_room;
    uint8_t p_row;
    uint8_t p_col;
    uint8_t p_facing;
    uint8_t warning_flags;
    uint8_t crack_tap_dir;
    uint8_t crack_tap_timer;

    uint8_t pending_slot;
    uint8_t aim_mode;
    uint8_t aim_slot;
    uint8_t aim_r;
    uint8_t aim_c;
    uint8_t aim_dir;
    uint8_t aim_confirmed;

    uint8_t pickup_item;
    uint8_t pickup_amount;
    uint8_t pickup_is_gold;
    uint8_t last_killed_cid;
    uint8_t spawn_counter;

    char    hud_msg[6];
    uint8_t hud_msg_timer;
    uint8_t hero_dead_pose;

    /* 15-second Auto-Play AI Runtime State */
    uint16_t auto_idle_ticks;
    uint8_t  auto_active;
    uint8_t  auto_quest_picked;
    uint8_t  ai_target_q;
    uint8_t  ai_target_lv;
    uint8_t  ai_last_floor;
    uint8_t  ai_stall;
    uint8_t  ai_room_visits[12];

    CnMonster mons[12];         /* 168 B */
    CnVfx     vfx[6];           /* 60 B */
} CnState;

#define CN_MAX_ROOMS       12u
#define CN_MAX_FLOOR_ITEMS 20u

/* Floor Map & Tile Cache (lives in saveSScreen 0x86EC, <= 768 B!) */
typedef struct CnFloor {
    uint8_t room_tiles[CN_MAX_ROOMS][40];
    uint8_t grid[16];
    uint8_t room_pos[CN_MAX_ROOMS];
    uint8_t room_exits[CN_MAX_ROOMS];
    uint16_t visited_mask;
    uint16_t dark_mask;
    uint8_t fog_vis[10];
    uint8_t room_count;
    uint8_t stairs_room;
    uint8_t exit_room;
    uint8_t warp_room_a;
    uint8_t warp_room_b;
    uint8_t theme_id;
    CnFloorItem items[CN_MAX_FLOOR_ITEMS];
    uint8_t tiles_gfx[16][8];
} CnFloor;

/* Monster metadata record packed in CNDATA (exact 16 B) */
typedef struct CnMonMeta {
    uint8_t  cid;
    uint8_t  w_cells;
    uint8_t  h_cells;
    uint8_t  fp;
    uint8_t  hp;
    uint8_t  atk;
    uint8_t  def;
    uint8_t  tbl;
    uint16_t f0_off;
    uint16_t f1_off;
    uint8_t  frame_bytes;
    uint8_t  tr0;
    uint8_t  tr1;
    uint8_t  tr2;
} CnMonMeta;

/* Direct Kernel RAM Pointers (compile-time constants on TI-84 Z80 -> tiny code!) */
#ifdef CN_NATIVE_BUILD
extern Ti84FrameBuffer g_fb_mem;
extern CnState         g_cn_mem;
extern CnFloor         g_fl_mem;
extern uint8_t         g_tmp_mem[320];
#define g_fb  (&g_fb_mem)
#define g_cn  (&g_cn_mem)
#define g_fl  (&g_fl_mem)
#define g_tmp (g_tmp_mem)
uint8_t ov0_entry(uint8_t cmd);
uint8_t ov1_entry(uint8_t cmd);
uint8_t ov2_entry(uint8_t cmd);
uint8_t ov3_entry(uint8_t cmd);
uint8_t ov4_entry(uint8_t cmd);
uint8_t ov5_entry(uint8_t cmd);
uint8_t ov6_entry(uint8_t cmd);
uint8_t ov7_entry(uint8_t cmd);
uint8_t ov8_entry(uint8_t cmd);
#else
#define g_fb  ((Ti84FrameBuffer *)0x9340u)  /* plotSScreen     (768 B) */
#define g_cn  ((CnState *)0x9872u)          /* appBackUpScreen (768 B) */
#define g_fl  ((CnFloor *)0x86ECu)          /* saveSScreen     (768 B) */
#define g_tmp ((uint8_t *)0x8A3Au)          /* statVars[0..319](320 B) */
#endif

/* Direct-linked Resident Kernel API (resolved from kernel.map -> 3-byte Z80 CALL!) */
void    k_fb_clear(uint8_t fill_byte);
void    k_fb_set_px(uint8_t x, uint8_t y, uint8_t ink);
void    k_fb_hline(uint8_t x, uint8_t y, uint8_t len, uint8_t ink);
void    k_fb_vline(uint8_t x, uint8_t y, uint8_t len, uint8_t ink);
void    k_fb_fill_rect(uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint8_t ink);
void    k_fb_stroke_rect(uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint8_t ink);
void    k_fb_draw_box(uint8_t x, uint8_t y, uint8_t w, uint8_t h);
void    k_fb_draw_menu_frame(void);
void    k_fb_blit_tile(uint8_t col, uint8_t row, const uint8_t *tile8);
void    k_fb_blit_1bpp(int16_t dx, int16_t dy, const uint8_t *src, uint8_t w, uint8_t h, uint8_t or_mode);

uint8_t k_draw_text(uint8_t font_id, uint8_t x, uint8_t y, uint8_t ink, const char *str);
void    k_draw_text_c(uint8_t font_id, uint8_t y, uint8_t ink, uint8_t bx, uint8_t bw, const char *str);
void    k_u8_to_str(uint8_t val, char *buf);
void    k_cndata_read(uint16_t off, uint8_t *dst, uint16_t len);
void    k_draw_art(uint16_t cnd_off, int16_t dx, int16_t dy, uint8_t w, uint8_t h, uint8_t or_mode);

void    k_present(void);
uint8_t k_poll(void);
uint8_t k_rng(uint8_t bound);
void    k_beep(uint8_t period, uint8_t cycles);
void    k_delay_ms(uint8_t ms);
void    k_save_store(void);

uint8_t k_get_tile(uint8_t room, uint8_t r, uint8_t c);
void    k_set_tile(uint8_t room, uint8_t r, uint8_t c, uint8_t tid);
uint8_t k_is_solid(uint8_t tid);
void    k_reveal_3x3(uint8_t r, uint8_t c);
uint8_t k_find_mon_at(uint8_t room, uint8_t r, uint8_t c);
void    k_vfx_add(uint8_t kind, int8_t x, int8_t y, uint8_t dur, uint8_t param, const char *txt);
uint8_t k_quest_target_for(uint8_t qtype, uint8_t level);

typedef char cn_check_state_size[(sizeof(CnState) <= 768u) ? 1 : -1];
typedef char cn_check_floor_size[(sizeof(CnFloor) <= 768u) ? 1 : -1];
typedef char cn_check_save_size[(sizeof(CnSaveData) == 64u) ? 1 : -1];
typedef char cn_check_monmeta_size[(sizeof(CnMonMeta) == 16u) ? 1 : -1];

#endif /* CN_TI84_H */
