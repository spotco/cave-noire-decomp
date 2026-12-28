/*
 * Cave Noire — Konami Bank 7 Sound Engine & Bank 2 PCM Voice (c_src/sound_gb.h)
 *
 * Faithful C port of src/bank_007.asm ($4014-$4CE5, 7-channel GB APU sequencer)
 * reading Cave Noire's verbatim Bank 7 music/SFX bytecode from asset_bank7_data,
 * plus src/bank_002.asm PlayPcmVoiceSample ($792B) streaming asset_bank2_data.
 *
 * `sound_gb.c` is compiled into ROM Bank 15 (-Wf-bo15); `main.c` invokes it via
 * Bank 0 trampolines (`gb_sound_init`, `gb_sound_play`, `gb_sound_update`,
 * `gb_sound_play_pcm_bank2`).
 */

#ifndef CAVE_NOIRE_SOUND_GB_H
#define CAVE_NOIRE_SOUND_GB_H

#include <stdint.h>

#define CODE_BANK_SOUND 15u

/* Authentic Cave Noire Bank 7 Sound IDs (verified from Call_000_00d9 call sites) */
#define SND_STOP_ALL         0x00u
#define SND_BGM_GUILD        0x0Fu
#define SND_BGM_DUNGEON_0    0x14u /* Monster dungeon theme ($65F4) */
#define SND_BGM_DUNGEON_1    0x1Bu /* Gold dungeon theme */
#define SND_BGM_DUNGEON_2    0x1Au /* Orb dungeon theme */
#define SND_BGM_DUNGEON_3    0x16u /* Fairy dungeon theme */
#define SND_BGM_TITLE        0x19u
#define SND_BGM_GAME_OVER    0x25u
#define SND_BGM_QUEST_CLEAR  0x26u
#define SND_SFX_ENTER_DUNG   0x2Cu
#define SND_SFX_EXIT_APPEAR  0x2Du
#define SND_SFX_TARGET_LOCK  0x2Fu
#define SND_SFX_CURSOR       0x30u
#define SND_SFX_NAME_TYPE    0x31u
#define SND_SFX_AVATAR_OK    0x32u
#define SND_SFX_LEVEL_STEP   0x33u
#define SND_SFX_CONFIRM      0x35u
#define SND_SFX_PICKUP_ITEM  0x36u
#define SND_SFX_PICKUP_RARE  0x37u
#define SND_SFX_HEAL_BUFF    0x38u
#define SND_SFX_DROP_ITEM    0x39u
#define SND_SFX_DEFEAT       0x3Cu
#define SND_SFX_LOADOUT_ITEM 0x3Du
#define SND_SFX_WATER        0x40u
#define SND_SFX_STAIRS       0x42u
#define SND_SFX_CRACK        0x43u
#define SND_SFX_MAGIC        0x44u
#define SND_SFX_HOLE         0x45u
#define SND_SFX_GOLD         0x48u
#define SND_SFX_WARP         0x4Au
#define SND_SFX_ATTACK       0x3Bu /* Exact Bank 1 $5A21 melee hit (CH4 noise) */
#define SND_SFX_CHEST_OPEN   0x4Cu
#define SND_SFX_CONFIG_OK    0x59u
#define SND_SFX_PLAYER_HIT   0x63u
#define SND_SFX_VICTORY      0x66u

/* Bank-0 ROM-access helpers called from Bank 15 sound_gb.c */
uint8_t  snd_read_bank7_u8(uint16_t gb_addr);
uint16_t snd_read_bank7_u16(uint16_t gb_addr);
void     snd_copy_bank7_wave_ram(uint16_t gb_addr);

/* Bank-15 sound driver entrypoints (call via Bank-0 wrappers below) */
void sound_driver_init(void);
void sound_driver_play(uint8_t sound_id);
void sound_driver_update(void);

/* Bank-0 trampolines safe to call from main.c / any bank-0 code */
void gb_sound_init(void);
void gb_sound_play(uint8_t sound_id);
void gb_sound_update(void);
void gb_sound_play_pcm_bank2(void);

#endif /* CAVE_NOIRE_SOUND_GB_H */
