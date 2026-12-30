# Cave Noire C Port — Audio Parity Inventory & Verification Matrix

This document catalogs every audio subsystem, BGM track, SFX trigger, fade/mute interaction, Bank 2 1-bit PCM voice routine, parity tier, PyBoy/DMG measurement limit, and explicitly excluded cutscene in Cave Noire (`src/game.gb` ASM oracle vs `c_src/cave_noire_c.gb` GBDK-2020 C port).

Verified automatically by mandatory suite `audio_parity` ([verify_audio_parity.py](file:///E:/decomp/cave-noire-decomp/tools/verify_audio_parity.py)) and `step3_5_1_hardening` ([verify_c_step3_5_1.py](file:///E:/decomp/cave-noire-decomp/tools/verify_c_step3_5_1.py)).

---

## 1. Architecture & Timing Summary

| Component | ASM Oracle (`src/game.gb`) | GBDK-2020 C Port (`c_src/`) | Parity Tier |
|---|---|---|---|
| **Sequencer Tick Source** | Timer Overflow IRQ (`TMA=$00, TAC=$07`: `16,384 Hz / 256 = 64.000 Hz`, every `65,536 T-states`), `bank_000.asm:$00B2` (leading `ei` lets VBlank preempt) | `gb_sound_timer_isr()` installed via `add_low_priority_TIM()` with `TMA_REG=0x00, TAC_REG=0x07`, `VBL_IFLAG \| TIM_IFLAG` (`gfx_loader.c`, `main.c`), letting VBlank OAM DMA preempt cleanly at scanline 144 | `CYCLE/DURATION-EXACT` |
| **LCD-Off Audio Continuity** | Timer IRQ continues firing at `64.000 Hz` during LCD-off VRAM loads | Timer IRQ continues firing at `64.000 Hz` during `core_lcd_off()` VRAM loads (verified live in `audio_parity` A2 during `Guild -> Quest Select`) | `CYCLE/DURATION-EXACT` |
| **Reentrancy & Bank Safety** | `$C00D` lock bits 0..1 + `$C024` bank save/restore | `g_snd_lock` atomic flag + `CURRENT_BANK` / `SWITCH_ROM` save/restore in Bank 0 | `APU-EVENT-TIMELINE` |
| **Bank 7 Sequencer Engine** | `bank_007.asm` (`$4014–$4CE5`), 7 channels (`ch0..2` SFX, `ch3..6` BGM), verbatim Bank 7 bytecode `$4CE6–$7CEE`, 85-entry note table `0..84` | `c_src/sound_gb.c` (ROM Bank 15), reads verbatim Bank 7 tables via Bank 0 helpers, 85-entry clamp `0..84`, shadow register reset in `end_channel(0/5)` (verified live in A2 via exact `NR10` sweep-set match + CH1 duty/envelope resume), 64-step guard with timer clamp | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` |
| **5-Step BGM Fade-Out** | `$C03D` rate / `$D0DA` counter / `$D0DB` step (`Call_007_4083` `$4083–$40C7`, `Call_007_480f` attenuation) | `sound_driver_fade_out(rate)` / `g_snd_fade_rate` (`gb_sound_fade_out`) ported in `sound_gb.c` and verified both at the driver level (`audio_parity` A2) AND live end-to-end across **ALL 10/10** ASM `$C03D` gameplay transitions (`audio_parity` A6-1..A6-8): Title `START` (`$04`), Game Over dismiss (`$04`), Stairs Lit↔Dark switch (`$28`), Lethal Hole fall (`$28`), Fairy Rescue pre/post-orbit (`$20`/`$10`), Orb Scan dismiss (`$10`), Result Certificate `NO` (`$18`), Ending Walk-Down (`$30`), and Staff Roll (`$23`). | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` (driver & all 10/10 live transitions) |
| **Bank 2 1-Bit PCM Voice** | `bank_002.asm:$792B–$798C` (`PlayPcmVoiceSample`): `148T` intra-byte / `92T` byte-boundary = `1,128T`/byte across 1,556 bytes `$799D..$7FB0` (sentinel `0x33` at `$7FB1`) = `1,756,016 T` = **25.006 frames** | `gb_sound_play_pcm_bank2()` (`gfx_loader.c`): **verbatim 45-byte SM83 inline loop** bit-for-bit identical to `$795F–$798B` (**25.006 frames**), followed by clean `NR32_REG = 0x00u;` after `ei`. Strict 25f duration + waveform gate lives in `audio_parity` A4; legacy `step3_5_1` S2 retains broad CH3 liveness + disposable-ROM PCM-disable regression. | `CYCLE/DURATION-EXACT` + `WAVEFORM-ENVELOPE` |

---

## 2. Explicit Parity Tiers

1. **`CYCLE/DURATION-EXACT`**: Bit-exact SM83 cycle count / hardware timer frequency / exact active-frame duration (`±1` VBlank beat quantization) or exact `0.00` RMS silence.
2. **`APU-EVENT-TIMELINE`**: Frame-by-frame Game Boy APU register timelines (`NR52`, `NR51`, `NR11/12/14`, `NR21/22/24`, `NR30/32`, `NR42/43`) aligned at onset — asserting exact active channel masks, 64 Hz note/envelope transition timing (`±3%`, rejecting 59.73 Hz `-6.68%` drift), SFX duration parity, and channel masking/restore behavior.
3. **`WAVEFORM-ENVELOPE`**: Stereo `pb.sound.ndarray` RMS envelope correlation, mean/max RMS bounds, and zero-crossing rate (ZCR) spectral similarity.
4. **`NOT-COMPARED` / Excluded**: Cutscene-only tracks, unported transitional animations, or intentional hardware-cleanliness improvements explicitly documented in Section 6.

---

## 3. BGM Track Catalog (`ch 3..6`, `prio = 0x40`)

| ID (Start) | ID (Resume `$6600`) | Track Name | Trigger Condition | Parity Tier | Verified In |
|---|---|---|---|---|---|
| `0x19` | — | Title BGM | Settled `SCENE_TITLE` at `$C039=$0080` (`256f` after Title settle); continues uninterrupted through Attract Mode (`$C008=2`) until Konami Logo loop (`0x00`) | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A1 & A6-9b, `visual_parity` V11-2c, `step3_5_1` S2 |
| `0x0F` | — | Guild BGM | `SCENE_GUILD` (entry from Title / Dungeon / Name Finish) | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A1, `step3_5_1` S2 |
| `0x14` | `0x15` | Dungeon Theme 0 (Monster) | `theme_id == 0`, lit, quest active | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A1 & A2 |
| `0x1B` | `0x1C` | Dungeon Theme 1 (Gold) | `theme_id == 1`, lit, quest active | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A1 |
| `0x1A` | `0x1A` | Dungeon Theme 2 (Orb) | `theme_id == 2`, lit, quest active | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A1 |
| `0x16` | `0x17` | Dungeon Theme 3 (Fairy) | `theme_id == 3`, lit, quest active | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A1 |
| `0x10` | `0x11` | Dark Floor BGM | `is_dark_floor != 0`, quest active | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A1 |
| `0x12` | `0x13` | Exit Door Escape BGM | `quest_complete != 0` / `CN_EV_QUEST_COMPLETED` | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A1 |
| `0x1D` | `0x1D` | Fairy Rescue BGM | Fairy Rescue orbit (`anim_items_gb.c` subphase 6, matching Bank 1 `$42A7`; pre-orbit `$20` & post-orbit `$10` `$C03D` fades) | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A6-5a/5b & A7-1a, `visual_parity` V7-8a/8b/8c |
| `0x1E..0x21` | `0x1E..0x21` | Orb Scan Jingles (`None/Orb/Sword/Shield`) | `ITEM_ORB` use (`$C268`: `7->0x1F, 8->0x20, 9->0x21, else 0x1E`); dismiss runs 32f `$C03D=$10` fade (`TRANS_ANIM_ORB_DISMISS`, Bank 1 `$44F9`) then resumes dungeon BGM (`$6600` -> `0x15`) or `0x2C` | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A3 & A6-6 (scan + `$10` dismiss fade + BGM restore) |
| `0x25` | — | Game Over BGM | `CN_EV_PLAYER_DIED` (played after `0x00` + `0x3C` 64-tick collapse & 24-VBlank white fade completes, matching ASM `$0C13` → `$70AE`) | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A1 & A3, `visual_parity` V6-6 |
| `0x26` (`$27..$2B`) | — | Quest Clear BGM (+ all 5 L6–L10 all-cleared tier sky fanfares `$27..$2B` at Bank 1 `$6A7E`/`$6A94`) | `CN_EV_QUEST_CLEARED` sky fly-in (`Bank1_6A52`, `anim_clear_gb.c`) | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A1, A6-8 & A7-2a/2d/2e (all 5 `0x27..0x2B`), `visual_parity` V9-1..V9-4 |
| `0x24` / `0x23` | — | All-4 Quests L6 Clear (`0x24`) & L10 Master Clear (`0x23`) Certificate Fanfares | Result Certificate (`Bank1_70BF` `$710A/$7110`, `anim_ending_gb.c`) when all 4 quests cleared `>= level` | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A6-8 & A7-2b (`0x24`) / A7-2f (`0x23`), `visual_parity` V10-3/V10-4 |
| `0x22` | — | L6 Good Ending / L10 Master Ending Staff Roll BGM | Ending Staff Roll start (`Bank 0 $0A8F`, `anim_ending_gb.c`) | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A6-8 & A7-2g (`0x22`), `visual_parity` V10-4d |
| `0x18` | — | Staff Roll Fin / Ending Card Fanfare | Staff Roll hero exit `Y == $40` (`Bank 1 $73B9`, `anim_ending_gb.c`) | `APU-EVENT-TIMELINE` + `WAVEFORM-ENVELOPE` | `audio_parity` A6-8 & A7-2h (`0x18`), `visual_parity` V10-4e |
| `0x2C` | — | Stop BGM (`SND_STOP_BGM`) | Pause Opt 2 Mute & Loadout -> Dungeon (stops `ch 3..6` only; SFX `ch 0..2` remain active) | `CYCLE/DURATION-EXACT` (`0.00` RMS) | `audio_parity` A2, `step3_5_1` S2 |
| `0x00` | — | Stop All (`SND_STOP_ALL`) | Full silence on Konami Logo boot/loop init (`$062D`) & before Quest Clear PCM / Game Over / Lava Burn | `APU-EVENT-TIMELINE` | `audio_parity` A1, A4 & A6-9b; silence gated via `0x2C` in A2 & S2 |

---

## 4. SFX Trigger Catalog (`ch 0..2`)

### 4.1 Menus & Navigation
| Sound ID | Channels | Prio | Trigger | Verified In |
|---|---|---|---|---|
| `0x30` | `ch0` (CH1) | `0x50` | Guild / Avatar / Name Entry / Aim Cursor / Dungeon Wait (`B`, when no monster attacks) | `audio_parity` A3 |
| `0x31` | `ch0` (CH1) | `0x50` | Name Entry character type (`A`) | `sound_gb.c` |
| `0x32` | `ch0` (CH1) | `0x50` | Config Menu / Quest Select / Pause Menu / Item Menu (`$C125=2`) cursor | `audio_parity` A3 |
| `0x33` | `ch0` (CH1) | `0x50` | Level Select up/down (only when `selected_level` changes) | `sound_gb.c` |
| `0x34` | `ch0` (CH1) | `0x50` | Quest Confirm OK/NO & Item Slot grid (`$C125=3`) cursor | `audio_parity` A3 |
| `0x35` | `ch0` (CH1) | `0x88` | Confirm: Guild -> Quest/Config, Name Entry Finish -> Guild | `audio_parity` A3 |
| `0x59` | `ch0` (CH1) | `0x88` | OK: Quest->Level, Level->Confirm, Confirm OK->Char Sheet, Char Sheet->Loadout, Avatar->Name, Config confirm | `audio_parity` A3 |
| `0x3D` | `ch0` (CH1) | `0x80` | Item Loadout reveal (each `loadout_revealed` increment) | `sound_gb.c` |
| *(silent)* | — | — | Guild Stats overlay (`START+LEFT+B`, Bank 1 `$7812`) — zero SFX in both ASM & C | `main.c` |

### 4.2 Combat & Monster Interaction
| Sound ID | Channels | Prio | ASM Call Site | Trigger | Verified In |
|---|---|---|---|---|---|
| `0x5B` | `ch0, ch2` (CH1+CH4) | `0x80` | Bank 1 `$5B11` | Player hits monster: `0` dmg (`ev->b == 0`) | `visual_parity` V6-1 |
| `0x2E` | `ch2` (CH4) | `0x80` | Bank 1 `$5B17`, Bank 0 `$1F96` | Player hits monster `1..4` dmg (`SND_SFX_ATTACK`) **AND** P4 Title Logo Intro Gargoyle attack flash (`f=390`, `anim_intro_gb.c`) | `audio_parity` A2, A3, A5 & A6-9a; `visual_parity` V6-2 & V11-2a; `step3_5_1` S2 |
| `0x5D` | `ch2` (CH4) | `0x80` | Bank 1 `$5B1D` | Player hits monster: `5..11` dmg | `sound_gb.c` |
| `0x71` | `ch0, ch2` (CH1+CH4) | `0x80` | Bank 1 `$5B20` | Player hits monster: `>=12` dmg | `visual_parity` V6-3 |
| `0x38` | `ch0, ch2` (CH1+CH4) | `0x80` | Bank 1 `$5B66` | Monster killed (`ev->b != 0`) | `audio_parity` A3, A5; `visual_parity` V6-3 |
| `0x3B` | `ch0, ch2` (CH1+CH4) | `0x80` | Bank 1 `$5A21` | Monster counterattack windup swing (start of 24-tick player reticule) | `audio_parity` A3; `visual_parity` V6-1..V6-6 |
| `0x50` | `ch0, ch2` (CH1+CH4) | `0x80` | Bank 1 `$5B2F` | Monster applies poison (`ev->a == 0xFF`) | `visual_parity` V6-4 |
| `0x69` | `ch0, ch2` (CH1+CH4) | `0x80` | Bank 1 `$5B34` | Monster hits player: `0` dmg | `visual_parity` V6-1 |
| `0x6A` | `ch2` (CH4) | `0x80` | Bank 1 `$5B3A` | Monster hits player: `1..5` dmg | `audio_parity` A3; `visual_parity` V6-2, V6-5 |
| `0x3A` | `ch0, ch2` (CH1+CH4) | `0x80` | Bank 1 `$5B40` | Monster hits player: `6..11` dmg | `audio_parity` A3 |
| `0x6B` | `ch0, ch2` (CH1+CH4) | `0x80` | Bank 1 `$5B43` | Monster hits player: `>=12` dmg | `visual_parity` V6-6 |
| `0x6F` / `0x6E` / `0x57` | `ch1` (CH2) | `0x80` | Bank 1 `$5BC5` | Low-HP warning chime when monster damage, hole landing, or poison tick (`$0B46 -> $3734`, both `EXPLORE` and animated P1/P2/P3 turns: Melee Kill, Cloak, Stairs, Room Fade, Orb Dismiss) drops HP to `3` (`0x6F`), `2` (`0x6E`), or `1` (`0x57`) | `audio_parity` A3 (`0x6F`) & A7-3a/3b/3c + A7-4h (all 3 + animated); `visual_parity` V6-5 |
| `0x3C` | `ch3..6` (BGM) | `0x90` | Bank 0 `$0C13` | Pre-Game-Over defeat jingle (played after `0x00` over the 64-tick `$C149=$40` collapse before `0x25` Game Over BGM) | `audio_parity` A3; `visual_parity` V6-6 |
| `0x2F` | `ch0` (CH1) | `0x80` | Bank 0 `$3486/$3C11` | Adjacent target acquired (`TARGET_MONSTER` / `TARGET_CHEST`) | `sound_gb.c` |

### 4.3 Items, Pickups & Dungeon World
| Sound ID | Channels | Prio | Trigger | Verified In |
|---|---|---|---|---|
| `0x63` | `ch0` (CH1) | `0x88` | Item Use: `ITEM_HEAL`, `ITEM_HEAL_B`, `ITEM_ANTIDOTE`, `ITEM_ATTACK`, `ITEM_DEFENSE` | `audio_parity` A3, A5 |
| `0x44` | `ch2` (CH4) | `0x70` | Item Use: `ITEM_FIRE` | `audio_parity` A3; `visual_parity` V7-1a/1b |
| `0x70` | `ch0, ch2` (CH1+CH4) | `0x70` | Item Use: `ITEM_FAIGAA` | `audio_parity` A3; `visual_parity` V7-2 |
| `0x46` | `ch0` (CH1) | `0x70` | Item Use: `ITEM_STAIRS` | `visual_parity` V7-7b |
| `0x47` | `ch0, ch2` (CH1+CH4) | `0x70` | Item Use: `ITEM_BOULDER` | `audio_parity` A3; `visual_parity` V7-5 |
| `0x54` | `ch0` (CH1) | `0x70` | Item Use: `ITEM_CLOAK` (after 24-tick hold, Bank 1 `$4183`) | `visual_parity` V7-7a |
| `0x4F` | `ch0` (CH1) | `0x70` | Item Use: `ITEM_FLIGHT` | `visual_parity` V7-4 |
| `0x55` | `ch0` (CH1) | `0x80` | Item Use: `ITEM_LAMPLIT` (`$5611`) **AND** monster death `fx=1` illuminate (`$5AD3`) | `visual_parity` V7-6 |
| `0x56` | `ch0, ch2` (CH1+CH4) | `0x80` | Monster death `fx=2` darken room (`$5ADE`, melee & Fire/Faigaa kill) | `audio_parity` A7-4e |
| `0x5E` | `ch0` (CH1) | `0x70` | Item Use: `ITEM_CHANGE` | `visual_parity` V7-3 |
| `0x6D` | `ch0, ch1, ch2` | `0x70` | Item Use: `ITEM_KEY` / Fairy Cage unlock (`$22` Cage) | `visual_parity` V7-8a/8b/8c |
| `0x67` | `ch0, ch2` (CH1+CH4) | `0x80` | Fairy Rescue active-room monster vanish poof (`SND_SFX_FAIRY_VANISH`, Bank 1 `$425F`) | `audio_parity` A7-1b; `visual_parity` V7-8b |
| `0x36` | `ch0, ch1` (CH1+CH2) | `0x80` | Item Pickup popup (common, incl. `ITEM_HP_UP $12` & `ITEM_LUCK $06`, Bank 1 `$5071–$509F`) | `audio_parity` A7-4a |
| `0x37` | `ch0, ch1, ch2` | `0x80` | Item Pickup popup (rare: equipment `>= $18`, Quest 3 Orb, Quest 4 Key) | `sound_gb.c` |
| `0x65` | `ch0` (CH1) | `0x8A` | `POPUP_STAT` roll-up: `ITEM_HP_UP ($12)` (`Bank 1 $5DF6`) | `audio_parity` A7-4b |
| `0x5A` | `ch0` (CH1) | `0x88` | `POPUP_STAT` roll-up: `ITEM_LUCK ($06)` (`Bank 1 $5DF6`) | `anim_trans_gb.c` |
| `0x48` | `ch0` (CH1) | `0x80` | Gold Pickup (`CN_EV_GOLD_PICKED_UP`) | `audio_parity` A3 |
| `0x4C` | `ch0, ch2` (CH1+CH4) | `0x80` | Chest Opened (`CN_EV_CHEST_OPENED`) | `audio_parity` A3 |
| `0x39` | `ch0` (CH1) | `0x80` | Item Dropped (`CN_EV_ITEM_DROPPED`) | `audio_parity` A3 |
| `0x2D` | `ch0, ch1, ch2` | `0x90` | Exit Door Appeared (`CN_EV_QUEST_COMPLETED`) | `audio_parity` A1; `visual_parity` V7-8c |
| `0x42` | `ch0` (CH1) | `0x80` | Hole Fall Whoosh (`Bank1_697B`, after 15t pause on `$0E/$1E`; NOT Stairs!) | `audio_parity` A3; `visual_parity` V8-5 |
| `0x5C` | `ch0, ch2` (CH1+CH4) | `0x80` | Hole Landing Crash (`Bank 0 $3540`, on Floor `N+1` landing before `SCX=±2` shake) | `audio_parity` A3; `visual_parity` V8-5 |
| `0x49` | `ch0, ch2` (CH1+CH4) | `0x80` | Lava Burn (`Bank 0 $0CD6`, preceded by `0x00` Stop All, before 96f slow sink) | `audio_parity` A3; `visual_parity` V8-6a |
| `0x4E` | `ch0` (CH1) | `0x80` | Initial B1F Floor-Entry Banner Chime (`Bank 0 $08EB`, Loadout -> B1F) | `audio_parity` A3; `visual_parity` V8-1 |
| `0x3F` / `0x53` | `ch0` (CH1) | `0x80` | Avatar-Specific Floor Descent Jingle (`Bank 0 $08FE/$0B7F`: `0x3F` Pentaro Av0, `0x53` Hinako Av1; B1F & Stairs) | `audio_parity` A3; `visual_parity` V8-1, V8-3 |
| `0x64` | `ch0` (CH1) | `0x88` | Stat Popup Decrement (`Bank 1 $5DE3`, e.g., dropping equipped Sword/Shield) | `audio_parity` A3; `visual_parity` V8-7c |
| `0x45` | `ch2` (CH4) | `0x80` | Crumble Floor Crack (`0x1F -> 0x0F`, Bank 1 `$6937`; separated +20t after `0x41` on `$0F -> $1F`) | `audio_parity` A7-4c/4f; `visual_parity` V7-4 (Flight crumble) |
| `0x4A` | `ch0` (CH1) | `0x80` | Warped (`CN_EV_WARPED`, Bank 0 `$3073`) | `visual_parity` V8-4 |
| `0x43` | `ch0, ch2` (CH1+CH4) | `0x80` | Secret Wall Opened (`CN_EV_SECRET_OPENED`) | `sound_gb.c` |
| `0x4B` | `ch0` (CH1) | `0x80` | Action Blocked / Wall Bump (`CN_EV_ACTION_BLOCKED`) | `audio_parity` A2, A3 |
| `0x40` | `ch2` (CH4) | `0x80` | Shallow Water Step (`tile == 0x13`; precedes `0x41` by 20t on `$0F -> $13`) | `audio_parity` A7-4f |
| `0x41` | `ch0, ch2` (CH1+CH4) | `0x80` | Crumbled Floor Collapse (`0x0F -> 0x0E`, Bank 0 `$0CF3`, incl. `TARGET_ADJ` deferral & non-clobbering `$0F -> $1F`/`$13`) | `audio_parity` A7-4d/4f/4g |
| `0x66` | `ch0, ch2` (CH1+CH4) | `0x90` | P5 Quest Clear Exit Door Ascent (`Bank 0 $0C0E`, after `0x00` Stop All) | `audio_parity` A3; `visual_parity` V9-1..V9-4 |
| `0x60` / `0x5F` | `ch0` (CH1) | `0x80` | P5 Quest Clear Q2 Gold Tally: 10-gold bag (`0x60`, Bank 1 `$6D17`) & 1-gold coin (`0x5F`, `$6DA7`) | `audio_parity` A3; `visual_parity` V9-2 |
| `0x61` | `ch0` (CH1) | `0x80` | P5 Quest Clear Q3 Orb Placement (`Bank 1 $6E6D`) | `audio_parity` A3; `visual_parity` V9-3 |
| `0x6C` | `ch0` (CH1) | `0x80` | P5 Quest Clear Q4 Fairy Fly-Out (`Bank 1 $6EF2`) | `audio_parity` A3; `visual_parity` V9-4 |
| `0x4D` | `ch0, ch1` (CH1+CH2) | `0x90` | P5 Quest Clear Banner Drop Fanfare (`Bank 1 $6C05`, 32f after Bank 2 25f PCM) | `audio_parity` A3; `visual_parity` V9-1..V9-4 |
| `0x62` | `ch0, ch1, ch2` (CH1+CH3+CH4) | `0x80` | P6 L6/L10 Crest Shrine Emblem Placement (`Bank 1 $71D4`, `anim_ending_gb.c`) | `audio_parity` A6-8 & A7-2c; `visual_parity` V10-2..V10-4 |

---

## 5. Negative Controls & Discrimination Proof

Audio regression checks are explicitly separated into three verification mechanisms:

| Mechanism | Control | Suite | What It Proves |
|---|---|---|---|
| **Live disposable-ROM mutation** | `audio_mut_wrong_attack_sfx` (`SND_SFX_ATTACK` `0x2E -> 0x63`) | `audio_parity` A5 NC5 | Compiling & running a mutated C ROM with a wrong Attack SFX fails live A3 comparison against ASM. |
| **Live disposable-ROM mutation** | `audio_mut_disable_live_fade` (`gb_sound_fade_out(0x04u)` -> `gb_sound_play(SND_STOP_BGM)` in `anim_trans_gb.c`) | `audio_parity` A6-NC | Replacing live Game Over `$C03D=$04` fade-out with a direct `0x2C` BGM cut fails live progressive mid-fade RMS & silence-onset detection. |
| **Live disposable-ROM mutation** | `audio_mut_disable_pcm` (early `return` in `gb_sound_play_pcm_bank2`) | `step3_5_1` S2 | Disabling Bank 2 PCM drops CH3 PCM frames & RMS to `0.0` and fails S2. |
| **Live disposable-ROM mutation** | `audio_mut_disable_sfx` (drop `sound_id >= 0x2D` in `sound_driver_play`) | `step3_5_1` S2 | Disabling SFX drops muted Attack CH4 activity & RMS to `0.0` and fails S2. |
| **Live captured-trace cross-checks** | `NC1a` (`0x2E` vs `0x63`), `NC1b` (`0x63` vs `0x38`), `A7-NC1` (`0x18` vs `0x22`), `A7-NC2` (`0x2B` vs `0x27`), `A7-NC3` (`0x6F` vs `0x57`), `A7-NC4` (`0x67` vs `0x62`), `A7-NC5` (muted silence vs `0x22`) | `audio_parity` A5 & A7 | Real non-silent BGM/SFX traces from swapped cutscene/gameplay sound IDs (and muted cutscene BGM) fail `compare_bgm_traces` / `compare_sfx_traces` loudly. |
| **Synthetic comparator unit controls** | `NC1c` (reversed `regs[::-1]` with identical waveform & register set), `NC2` (`59.73 Hz` `-6.68%` tempo drift), `NC3` (`54f` slow PCM), `NC4` (`0.10` RMS mute leak) | `audio_parity` A5 NC1c/2/3/4 | Proves order-sensitivity of SFX register timelines, 64 Hz tempo discrimination, 25f PCM duration bounds, and silence threshold enforcement. |

---

## 6. PyBoy / DMG Measurement Limits

1. **VBlank vs Timer Beat Quantization (`59.7275 Hz` vs `64.000 Hz`)**: PyBoy flushes `pb.sound.ndarray` once per VBlank (`70,224 T-states`), whereas Cave Noire's Timer Overflow IRQ ticks every `65,536 T-states` (`1.0715` audio ticks per VBlank). Register/envelope transitions captured at VBlank boundaries therefore exhibit natural `±1` VBlank beat quantization between runs with different boot/input phase, while the average tempo rate over a 180-frame window matches `64.000 Hz` within `±3%` (sharply distinguishing `64.000 Hz` from the old `59.7275 Hz` `-6.68%` VBlank bug).
2. **Digital APU Synthesis vs Analog DMG Speaker**: PyBoy models DMG digital APU channels, envelopes, wave RAM, LFSR noise, panning, and `NR32` volume-DAC modulation faithfully, without analog speaker/RC-filter coloration.
3. **Bank 2 PCM Windowing**: ASM's `PlayPcmVoiceSample` exits with `NR32=$20` (CH3 DAC still on DC wave `$798D`) for 52 frames until Quest Clear BGM (`0x26`) overwrites CH3. PC-bracketed hooks (`2:$796A..2:$798B` in ASM; verbatim loop entry..exit in C) isolate the exact 25-frame modulated PCM waveform on both ROMs without conflating ASM's 52-frame leftover DC hum.

---

## 7. Exhaustive `$C03D` BGM Fade Call-Site Matrix (10/10 ASM Sites Audited)

Every write to `$C03D` in `src/bank_000.asm` and `src/bank_001.asm` has been audited statically and verified live in PyBoy:

| # | ASM Location | Rate | Gameplay Transition | C Port Status & Verification |
|---|---|---|---|---|
| 1 | `bank_000.asm:$02E1` | `$04` | Konami / Title Intro / Attract `START` skip -> Settled Title **AND** Settled Title `START` -> Guild (`0x0F`) | **Ported** (`anim_intro_gb.c` & `main.c`, `gb_sound_fade_out(0x04u)`; `audio_parity` A6-1, `visual_parity` V11-4) |
| 2 | `bank_000.asm:$0A2F` | `$04` | Game Over dismiss (`A`) -> 28f white fade -> Guild (`0x0F`) | **Ported** (`anim_trans_gb.c` `TRANS_ANIM_GAME_OVER_FADE`; `audio_parity` A6-2 + A6-NC) |
| 3 | `bank_000.asm:$0B94` | `$28` | Stairs floor descent BGM switch (lit ↔ dark floor) | **Ported** (`anim_trans_gb.c` `TRANS_ANIM_STAIRS_BANNER`; `audio_parity` A6-3) |
| 4 | `bank_000.asm:$0D31` | `$28` | Lethal Hole fall (`pre_hp < 5`) full 5-step fade (~187f) -> silence | **Ported** (`anim_trans_gb.c` `TRANS_ANIM_HOLE_FALL`; `audio_parity` A6-4) |
| 5 | `bank_001.asm:$4220` | `$20` | Fairy Rescue pre-orbit fade-out -> silence -> `0x1D` | **Ported** (`anim_items_gb.c` `ITEM_ANIM_FAIRY`; `audio_parity` A6-5a) |
| 6 | `bank_001.asm:$435B` | `$10` | Fairy Rescue post-orbit fade-out -> silence -> `$6600` resume | **Ported** (`anim_items_gb.c` `ITEM_ANIM_FAIRY`; `audio_parity` A6-5b) |
| 7 | `bank_001.asm:$44F9` | `$10` | Orb Scan (`$07`) popup dismiss 32f fade-out -> `$6600` resume | **Ported** (`anim_trans_gb.c` `TRANS_ANIM_ORB_DISMISS`; `audio_parity` A6-6, A6-6b, A6-6c) |
| 8 | `bank_000.asm:$09B8` | `$18` | Result Certificate (`$C008=9, $C009=6`) `"CONTINUE? NO"` -> Title (`0x00`) | **Ported** (`anim_ending_gb.c` `END_STAGE_NO_FADEOUT`; live ASM vs C verified in `audio_parity` A6-7) |
| 9 | `bank_001.asm:$72F0` | `$30` | L6/L10 Ending Walk-Down (`$C008=$0B`, `y == $90`) | **Ported** (`anim_ending_gb.c` `END_STAGE_END_WALK_DOWN`; live ASM vs C verified in `audio_parity` A6-8) |
| 10 | `bank_001.asm:$7385` | `$23` | L6/L10 Staff Roll (`$C008=$0B`, scroll counter `$5C`) | **Ported** (`anim_ending_gb.c` `END_STAGE_END_ROLL_RUN`; live ASM vs C verified in `audio_parity` A6-8) |

*(Pause Menu -> Retire `START+A+B` `$0322` uses `$062D` `0x00` Stop All directly with no `$C03D` fade in ASM.)*

---

## 8. Documented Exclusions & Exhaustive ROM-Wide Call-Site Audit

An exhaustive ROM-wide audit confirmed **95/95** ASM `Call_000_00d9` / `Jump_000_00d9_SoundTrampoline` call sites (`43` Bank 0 + `52` Bank 1), **10/10** `$C03D` BGM fade sites, and **1/1** Bank 2 1-bit PCM routine (`PlayPcmVoiceSample`) are ported and verified live against `src/game.gb` (unused Bank 7 table slots `0x01..0x0E`, `0x3E`, `0x51`, `0x52`, `0x58`, `0x68` have zero callers in ASM). **Zero unported cutscene audio exceptions remain.** Only the following intentional hardware-cleanliness difference is documented:

| Item | Sound ID(s) | Reason / Status |
|---|---|---|
| **ASM 52-frame post-PCM DC hum** | CH3 `NR32=$20` leftover | ASM leaves `NR32=$20` after `PlayPcmVoiceSample` returns; C intentionally clears `NR32_REG = 0x00u;` after `ei` for clean silence between PCM and Quest Clear BGM (`0x26`). |
