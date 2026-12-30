/*
 * Cave Noire — Konami Bank 7 Sound Engine & Bank 2 PCM Voice (c_src/sound_gb.h)
 *
 * Faithful C port of src/bank_007.asm ($4014-$4CE5, 7-channel GB APU sequencer)
 * reading Cave Noire's verbatim Bank 7 music/SFX bytecode from asset_bank7_data,
 * driven by the exact 64.000 Hz Timer Overflow ISR (TMA=$00, TAC=$07), plus
 * exact-cycle SM83 src/bank_002.asm PlayPcmVoiceSample ($792B, 25.006 frames).
 *
 * `sound_gb.c` is compiled into ROM Bank 15 (-Wf-bo15); `main.c` invokes it via
 * Bank 0 trampolines in `gfx_loader.c`.
 */

#ifndef CAVE_NOIRE_SOUND_GB_H
#define CAVE_NOIRE_SOUND_GB_H

#include <stdint.h>
#include "game_model.h"
#include "cn_core.h"

#define CODE_BANK_SOUND 15u

/* Authentic Cave Noire Bank 7 Sound IDs (verified from Bank 0/1 Call_000_00d9 sites) */
#define SND_STOP_ALL             0x00u

/* BGM tracks (ch 3..6, prio 0x40; _RES variants are Bank 1 $6600 resume loops) */
#define SND_BGM_GUILD            0x0Fu
#define SND_BGM_DARK_FLOOR       0x10u
#define SND_BGM_DARK_FLOOR_RES   0x11u
#define SND_BGM_EXIT_DOOR        0x12u
#define SND_BGM_EXIT_DOOR_RES    0x13u
#define SND_BGM_DUNGEON_0        0x14u /* Monster dungeon theme ($65F4) */
#define SND_BGM_DUNGEON_0_RES    0x15u
#define SND_BGM_DUNGEON_3        0x16u /* Fairy dungeon theme */
#define SND_BGM_DUNGEON_3_RES    0x17u
#define SND_BGM_ENDING_FIN       0x18u /* Staff Roll Fin / Ending Card fanfare (Bank 1 $73B9) */
#define SND_BGM_TITLE            0x19u
#define SND_BGM_DUNGEON_2        0x1Au /* Orb dungeon theme (start & resume) */
#define SND_BGM_DUNGEON_1        0x1Bu /* Gold dungeon theme */
#define SND_BGM_DUNGEON_1_RES    0x1Cu
#define SND_BGM_FAIRY_RESCUE     0x1Du
#define SND_BGM_ORB_SCAN_NONE    0x1Eu /* Orb scan: nothing found ($C268=$0B) */
#define SND_BGM_ORB_SCAN_ORB     0x1Fu /* Orb scan: Orb on floor ($C268=7) */
#define SND_BGM_ORB_SCAN_SWORD   0x20u /* Orb scan: Sword on floor ($C268=8) */
#define SND_BGM_ORB_SCAN_SHIELD  0x21u /* Orb scan: Shield on floor ($C268=9) */
#define SND_BGM_ENDING           0x22u /* Master / L6 Ending Staff Roll BGM (Bank 0 $0A8F) */
#define SND_BGM_ALL_L10_CLEAR    0x23u /* All-4 Quests L10 Master Clear fanfare (Bank 1 $7110) */
#define SND_BGM_ALL_L6_CLEAR     0x24u /* All-4 Quests L6 Clear fanfare (Bank 1 $710A) */
#define SND_BGM_GAME_OVER        0x25u
#define SND_BGM_QUEST_CLEAR      0x26u
#define SND_STOP_BGM             0x2Cu /* Stops BGM ch 3..6 only (keeps SFX alive) */

/* SFX tracks (ch 0..2) */
#define SND_SFX_EXIT_APPEAR      0x2Du
#define SND_SFX_ATTACK           0x2Eu /* Player-hits-Monster small dmg 1..4 ($5B17, CH4) */
#define SND_SFX_TARGET_LOCK      0x2Fu
#define SND_SFX_CURSOR           0x30u /* Guild / Avatar / Name / Item / Aim / Wait */
#define SND_SFX_NAME_TYPE        0x31u
#define SND_SFX_CURSOR_ALT       0x32u /* Config / Quest Select / Pause cursor */
#define SND_SFX_LEVEL_STEP       0x33u
#define SND_SFX_CURSOR_CONFIRM   0x34u /* Quest Confirm OK/NO cursor */
#define SND_SFX_CONFIRM          0x35u /* Guild -> Quest/Config, Name Finish -> Guild */
#define SND_SFX_PICKUP_ITEM      0x36u
#define SND_SFX_PICKUP_RARE      0x37u
#define SND_SFX_MONSTER_KILL     0x38u /* Monster defeated ($5B66, CH1+CH4) */
#define SND_SFX_DROP_ITEM        0x39u
#define SND_SFX_MON_HIT_MD       0x3Au /* Monster-hits-Player 6..11 dmg ($5B40) */
#define SND_SFX_MONSTER_SWING    0x3Bu /* Monster attack windup swing ($5A21, CH4) */
#define SND_SFX_DEFEAT           0x3Cu /* Pre-death cutscene jingle (prio 0x90, ch 3..6) */
#define SND_SFX_LOADOUT_ITEM     0x3Du
#define SND_SFX_BANNER_AV0       0x3Fu /* Pentaro floor-entry / stairs jingle ($08FE/$0B7F) */
#define SND_SFX_WATER            0x40u
#define SND_SFX_CRUMBLE          0x41u /* Crumble collapse $0F->$0E ($0CF3) */
#define SND_SFX_STAIRS           0x42u /* Legacy alias; true ASM role is Hole fall ($697B) */
#define SND_SFX_HOLE_FALL        0x42u /* Hole fall whoosh (Bank 1 $697B) */
#define SND_SFX_SECRET_OPEN      0x43u
#define SND_SFX_FIRE             0x44u
#define SND_SFX_HOLE             0x45u /* Crumble crack $1F->$0F (Bank 1 $6937) */
#define SND_SFX_STAIRS_ITEM      0x46u
#define SND_SFX_BOULDER          0x47u
#define SND_SFX_GOLD             0x48u
#define SND_SFX_LAVA_BURN        0x49u /* Lava burn hazard ($0CD6) */
#define SND_SFX_WARP             0x4Au
#define SND_SFX_BLOCKED          0x4Bu
#define SND_SFX_CHEST_OPEN       0x4Cu
#define SND_SFX_QC_BANNER        0x4Du /* Quest Clear banner drop fanfare (Bank 1 $6C05) */
#define SND_SFX_BANNER_BELL      0x4Eu /* B1F floor-entry banner chime ($08EB) */
#define SND_SFX_FLIGHT           0x4Fu
#define SND_SFX_PLAYER_POISON    0x50u /* Monster applies poison ($5B2F) */
#define SND_SFX_BANNER_AV1       0x53u /* Hinako floor-entry / stairs jingle ($0902/$0B83) */
#define SND_SFX_CLOAK            0x54u
#define SND_SFX_LAMPLIT          0x55u
#define SND_SFX_DARKEN           0x56u /* Monster death darken-room spiral (Bank 1 $5ADC) */
#define SND_SFX_LOW_HP_1         0x57u
#define SND_SFX_MENU_OK          0x59u /* Quest/Level/Confirm/CharSheet/Config OK */
#define SND_SFX_LUCK_UP          0x5Au
#define SND_SFX_PLAYER_HIT_0     0x5Bu /* Player-hits-Monster 0 dmg ($5B11) */
#define SND_SFX_HOLE_CRASH       0x5Cu /* Hole landing crash ($3540) */
#define SND_SFX_PLAYER_HIT_MD    0x5Du /* Player-hits-Monster 5..11 dmg ($5B1D) */
#define SND_SFX_CHANGE           0x5Eu
#define SND_SFX_QC_GOLD_COIN     0x5Fu /* Q2 Quest Clear 1-gold coin tally (Bank 1 $6D25) */
#define SND_SFX_QC_GOLD_BAG      0x60u /* Q2 Quest Clear 10-gold bag tally (Bank 1 $6CCC) */
#define SND_SFX_QC_ORB_PLACE     0x61u /* Q3 Quest Clear orb placement (Bank 1 $6E8C) */
#define SND_SFX_CREST_PLACE      0x62u /* L6/L10 Crest Shrine emblem placement (Bank 1 $71D4) */
#define SND_SFX_STAT_UP          0x63u /* Heal / Heal_B / Antidote / Attack / Defense */
#define SND_SFX_STAT_DOWN        0x64u /* Equip drop stat decrement (Bank 1 $5DE3) */
#define SND_SFX_HP_UP            0x65u /* MaxHP up ($12) */
#define SND_SFX_VICTORY          0x66u /* Exit Door ascent jingle (Bank 0 $0C0E) */
#define SND_SFX_FAIRY_VANISH     0x67u /* Fairy vanishes active-room monsters ($425D) */
#define SND_SFX_MON_HIT_0        0x69u /* Monster-hits-Player 0 dmg ($5B34) */
#define SND_SFX_MON_HIT_SM       0x6Au /* Monster-hits-Player 1..5 dmg ($5B3A) */
#define SND_SFX_MON_HIT_LG       0x6Bu /* Monster-hits-Player >=12 dmg ($5B43) */
#define SND_SFX_QC_FAIRY_POP     0x6Cu /* Q4 Quest Clear fairy fly-out (Bank 1 $6EF5) */
#define SND_SFX_FAIRY_UNLOCK     0x6Du /* Fairy Cage unlock ($576E) */
#define SND_SFX_LOW_HP_2         0x6Eu
#define SND_SFX_LOW_HP_3         0x6Fu
#define SND_SFX_FAIGAA           0x70u
#define SND_SFX_PLAYER_HIT_LG    0x71u /* Player-hits-Monster >=12 dmg ($5B20) */

/* Snapshot of pre-step UI/world fields needed for Bank-15 audio dispatch */
typedef struct {
    uint8_t prev_bgm_muted;
    uint8_t prev_loadout_revealed;
    uint8_t prev_selected_level;
    uint8_t prev_is_dark;
    uint8_t prev_popup_kind;
    uint8_t prev_substate;
    uint8_t prev_tile;
    uint8_t prev_pending_item_id;
    uint8_t anim_active; /* 1 when anim_gb handles P1 combat/death SFX timing */
} SndStepPrev;

/* Bank-0 ROM-access helpers called from Bank 15 sound_gb.c */
uint8_t  snd_read_bank7_u8(uint16_t gb_addr);
uint16_t snd_read_bank7_u16(uint16_t gb_addr);
void     snd_copy_bank7_wave_ram(uint16_t gb_addr);

/* Bank-15 sound driver entrypoints (call via Bank-0 wrappers below) */
void    sound_driver_init(void);
void    sound_driver_play(uint8_t sound_id);
void    sound_driver_fade_out(uint8_t rate);
void    sound_driver_update(void);
void    sound_play_player_hit_sfx(uint8_t dmg);
void    sound_play_monster_hit_sfx(uint8_t dmg);
void    sound_play_low_hp_sfx(uint8_t hp);
void    sound_play_dungeon_bgm(const GameModel *m, uint8_t resume);
uint8_t sound_dispatch_step(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              input,
    const SndStepPrev   *prev
);

/* Bank-0 trampolines & Timer ISR safe to call from main.c / any bank-0 code */
void gb_sound_init(void);
void gb_sound_play(uint8_t sound_id);
void gb_sound_fade_out(uint8_t rate);
void gb_sound_timer_isr(void);
void gb_sound_play_pcm_bank2(void);
void gb_sound_play_player_hit(uint8_t dmg);
void gb_sound_play_monster_hit(uint8_t dmg);
void gb_sound_play_low_hp(uint8_t hp);
void gb_sound_play_dungeon_bgm(const GameModel *m, uint8_t resume);
void gb_sound_dispatch_step(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              input,
    const SndStepPrev   *prev
);

#endif /* CAVE_NOIRE_SOUND_GB_H */
