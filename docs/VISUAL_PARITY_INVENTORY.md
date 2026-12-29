# Cave Noire C Port — Visual Parity Inventory

This document catalogs every screen, HUD element, dungeon overlay, popup, outcome screen, dungeon theme, animation, documented original-ROM quirk, and non-compared transient cutscene in the Cave Noire GBDK-2020 C port (`c_src/cave_noire_c.gb` / `c_src/cave_noire_c_deterministic.gb`) compared against the unmodified English ASM oracle (`src/game.gb` / `src/asm_deterministic.gb`).

Every classification below is enforced automatically by `tools/verify_visual_parity.py` (`visual_parity` mandatory suite in `tools/run_tests.py`), `tools/verify_dual_parity.py`, `tools/paired_session.py`, `tools/verify_c_step3_5_visual.py`, and `tools/verify_c_step3_5_1.py`.

---

## Classification Taxonomy

| Classification | Exact Definition |
| --- | --- |
| **`PIXEL-EXACT`** | `0 / 23,040` differing pixels (`160×144` RGB framebuffer) on a single settled frame vs. ASM. |
| **`FRAME-STREAM-EXACT`** | Frame-by-frame aligned comparison of every VBlank across an active animation lifecycle via `tools/frame_stream.py`: exact active duration (`<= 4f` loop-phase tolerance), `0 / 23,040` differing pixels on every aligned frame (outside explicitly documented hardware quirks), matching palette register sequences (`BGP/OBP0/OBP1`), and exact ordered sound ID sequences & timing. |
| **`ANIM-CYCLE`** | `0 / 23,040` minimum differing pixels across a phase-aligned frame pair within the active animation/blink cycle vs. ASM. |
| **`FRAME-LOCKED-CADENCE`** | Verified live VBlank-to-VBlank period/half-period parity between ASM and C (measured directly over consecutive PyBoy VBlanks), in addition to identical animated tile/sprite content sets. |
| **`ANIM-FROZEN-PHASE`** | In dungeon substates where both ASM and C freeze monster idle frames on entry (`TARGET_ADJ`, `AIM_CURSOR`, `ADJ_ITEM`, `POPUP_ORB` when monsters are present): `0` differing pixels across ALL BG, HUD (`y >= 128`), player, and reticule/overhead pixels outside frozen monster cells, plus exact 4-corner reticule OAM parity. |
| **`DOCUMENTED-EXCEPTION`** | Strictly bounded, mathematically verified pixel mask tied to a specific documented original-ROM hardware bug (never an unported sub-region!), with `0` differing pixels everywhere outside the exact mask and dedicated negative controls proving outside/adjacent corruption fails. |
| **`NOT-MEASURED-LIVE`** | Code-verified against ASM disassembly only; unreachable in standard dungeon gameplay (e.g., Ending-only animation mode) and not measured live at runtime. |
| **`NOT-COMPARED`** | Explicitly disclosed transient cutscene/animation or unported sub-region not compared pixel-for-pixel (never hidden behind a tolerance). |

---

## 1. Menus & Title Screens

| Screen / Substate | ASM Provenance | C Implementation | Classification | Verified Diff |
| --- | --- | --- | --- | --- |
| Settled Cave Noire Title Screen (`$C008=1, $C009=2..4`) | `Call_000_1ec3` / `Call_000_1f15` (Bank 6 `$4000`, Bank 2 `$4055`, Bank 5 `$7E4E`→`$9860`, Bank 5 `$404A`, `"PUSH START KEY"` at `$99E3`, `"©KONAMI 1991"` at `$9964`) | `gfx_load_title_banner_screen()` (`c_src/gfx_screens.c`, Bank 14) | **`PIXEL-EXACT`** | `0 / 23,040 px` |
| Guild Menu (`$C008=4, $C009=2`) | `Bank1_6487` / `Call_000_1c7f` | `gfx_load_guild_screen()` + `draw_guild_sprites()` | **`PIXEL-EXACT`** | `0 / 23,040 px` |
| Config Submenu — Options 1..3 & Confirm OK/NO (`$C008=4, $C009=3`) | `Bank1_67B0` / `Call_000_1c49` + Bank 1 `$6896` sprite text | `gfx_load_config_menu_screen()` + `draw_config_menu_sprites()` | **`PIXEL-EXACT`** | `0 / 23,040 px` |
| Avatar Select — Pentaro & Hinako (`$C008=4, $C009=5`) | `Bank1_6231` / `Call_000_1bf5` + Bank 1 `$62C4` | `gfx_load_name_entry_screen()` + `draw_config_avatar_sprites()` | **`PIXEL-EXACT`** | `0 / 23,040 px` |
| Name Entry Grid (`$C008=4, $C009=6`) | `Bank1_6303` / `Call_001_63af` | `gfx_load_name_entry_screen()` + `draw_config_name_sprites()` | **`PIXEL-EXACT`** | `0 / 23,040 px` |
| Guild Stats Overlay Pages 1 & 2 (`$C008=4, $C009=7..8`) | `Bank1_7812` / `Call_000_1a9a` | `gfx_load_guild_stats_screen()` + `menu_view_enter_guild_stats()` | **`PIXEL-EXACT`** | `0 / 23,040 px` |
| Quest Select Map (`$C008=5, $C009=2`) | `Bank1_5F7D` / `Call_000_1bc5` | `gfx_load_quest_select_screen()` + `draw_quest_select_sprites()` | **`ANIM-CYCLE`** | `0 / 23,040 px` (16f bracket blink) |
| Level Select (`$C008=5, $C009=3`) | `Bank1_5F7D` / `$6030` | `draw_quest_select_sprites()` | **`ANIM-CYCLE`** | `0 / 23,040 px` (16f 4-corner bracket blink, solid arrow `0x1C/0x1E`) |
| Quest Confirm Scroll — All 4 Quests (`$C008=5, $C009=5`) | `Bank1_60FB` / `Call_000_1bd7` + Bank 6 `$7C43` EN text | `gfx_load_quest_confirm_screen_for()` + `draw_quest_confirm_sprites()` | **`PIXEL-EXACT`** | `0 / 23,040 px` |
| Character Sheet (`$C008=5, $C009=7`) | `Call_001_5d75` / `Call_000_1b5d` + `Call_001_5e2b` 32f eyes | `gfx_load_character_sheet_screen()` + `draw_character_sheet_sprites()` | **`ANIM-CYCLE`** | `0 / 23,040 px` (32f eye cycle `{$70,$78,$74,$7C}`) |
| Item Loadout — All 4 Revealed Items (`$C008=6, $C009=1`) | `Bank1_5E88` / `Call_000_1b9f` + Bank 3 `$7EA3` | `gfx_load_item_loadout_screen()` + `draw_item_loadout_sprites()` | **`PIXEL-EXACT`** | `0 / 23,040 px` |

---

## 2. Dungeon Themes, Fog-of-War, HUD & Overlays

| Visual Surface | ASM Provenance | C Implementation | Classification | Verified Diff |
| --- | --- | --- | --- | --- |
| Theme 0 (Monster), Theme 1 (Gold), Theme 2 (Orb), Theme 3 (Fairy) Lit Rooms | Bank 5 `$4000/$4006/$400C/$4012`, Bank 2 `$63E0` metatiles | `load_dungeon_vram_tiles()` + `draw_active_room_bg()` (`c_src/dungeon_view.c`) | **`ANIM-CYCLE`** (or `DOCUMENTED-EXCEPTION` when `$9497` quirk fires) | `0 / 23,040 px` |
| Dark Floor Fog-of-War + 3×3 Reveal + Glowing Eyes | Bank 1 `$4CE6-$4D11` (`$8C/$46/$48/$4A`) | `draw_active_room_bg()` + `DARK_EYE_OAM_*` | **`ANIM-CYCLE`** | `0 / 23,040 px` |
| Bottom 2-Row HUD (`y >= 128`): HP/MaxHP, Quest Progress/Target, Floor Digits | `Call_000_2ae6` / `Call_000_2c52` | `draw_dungeon_hud()` + `dungeon_view_update_sprites()` | **`PIXEL-EXACT`** | `0 px` across `y >= 128` |
| HUD Status/Buff Icons: Poison (`$96..$99` + turns `$9A2C`), Attack/Defense/Cloak (`$A8..$AB` + vertical turns `$9A0F/$9A2F`, Cloak hero `+0x30` silhouette tiles), Active Item (`$AC..$AF`) | `Call_000_2bc2` / `Call_000_2c45` / `Call_000_32b9` (`$32E5`) | `draw_dungeon_hud()` + `dungeon_view_update_sprites()` | **`PIXEL-EXACT`** | `0 / 23,040 px` |
| Overhead Icons: Secret `?` (`$42`), Crack `!!` (`$5A`), Trap (`$56`), Orb Scan (`$70/$74/$78`) | `Call_000_330d` / `Call_000_332d` (OBP1) | `dungeon_view_update_sprites()` | **`PIXEL-EXACT`** | `0 / 23,040 px` |
| Targeting & Aim Reticules (`TARGET_ADJ`, `AIM_CURSOR`, `ADJ_ITEM`) — 1×1, 1×2, 2×1, 2×2 | Bank 1 `$580F-$58D4` (`$2C`/`$2E`, 16f blink) | `dungeon_view_update_sprites()` | **`ANIM-CYCLE`** / **`ANIM-FROZEN-PHASE`** | `0 px` outside frozen monsters + exact 4-corner OAM |
| Dungeon Item Menu — Action (`$C125=2`) & 2×4 Slot Grid (`$C125=3`) | `Bank1_4DBF`, Bank 0 `$3A33/$3A50/$3B4E` | `gfx_load_dungeon_item_menu_bg()` + `DUNGEON_OV_ITEM_MENU` | **`ANIM-CYCLE`** | `0 / 23,040 px` |
| Pause Menu (`$C125=$0F`, Map/Status/BGM ON-OFF/Retire) | `Bank1_650F` / `Call_001_6535` | `gfx_load_pause_menu_bg()` + `DUNGEON_OV_PAUSE_MENU` | **`PIXEL-EXACT`** | `0 / 23,040 px` |
| Pause Visited Floor Map (`$C125=$11`) | `Call_001_661e` / `Call_001_6637` / `Call_001_6737` | `gfx_load_floor_map_bg()` + `ov_draw_floor_map_grid()` | **`PIXEL-EXACT`** | `0 / 23,040 px` |
| Pause Status Sheet (`$C125=$10`, incl. Poison footer `$1A/$1C` & 32f eye blink) | `Call_001_5e2b` / `Call_001_5e46` | `DUNGEON_OV_POPUP_STAT` (`SUBSTATE_PAUSE_STATUS`) | **`ANIM-CYCLE`** | `0 / 23,040 px` |

---

## 3. Popups & Terminal Outcome Screens

| Screen / Popup | ASM Provenance | C Implementation | Classification | Verified Diff |
| --- | --- | --- | --- | --- |
| Gold Pickup Popup (`$C125=4`) | `Jump_001_5003` / `Call_000_1af2` | `gfx_load_pickup_gold_bg()` + `DUNGEON_OV_POPUP_GOLD` | **`PIXEL-EXACT`** | `0 / 23,040 px` |
| Item Pickup Popup (`$C125=5`) | `Bank1_503F` / `Call_000_1b16` | `gfx_load_pickup_item_bg()` + `DUNGEON_OV_POPUP_ITEM` | **`ANIM-CYCLE`** | `0 / 23,040 px` |
| Stat Popup (`$C125=$0E`) — Heal (`$01`, kind 0), MaxHP (`$12`, kind 1), Attack/Sword (`$08`, kind 2), Defense/Shield (`$09`, kind 3), Luck (`$06`, kind 4), Antidote (`$02`, kind 5), Heal-B (`$0B`, kind 6) + Poison Footer Icon (`$1A/$1C`) | `Call_001_5d96` + `Call_001_5e46` + `Call_000_1066` (Bank 3 `$7D7F`/`$7E05` 6-sprite reactions, 8f/16f) | `DUNGEON_OV_POPUP_STAT` (`combat.stat_popup_kind`) | **`ANIM-CYCLE`** | **`0 / 23,040 px`** (zero portrait mask!) |
| Orb Scan (`$C125=$18`, live room + HUD `$AC..$AF` + overhead icon) | `Bank1_44E4`, Bank 0 `$330D`, `Call_000_2bc2` | `draw_dungeon_hud()` + `dungeon_view_update_sprites()` | **`PIXEL-EXACT`** / **`ANIM-CYCLE`** / **`ANIM-FROZEN-PHASE`** | `0 / 23,040 px` (full screen incl. HUD) |
| Quest Clear — Q1 Monster (`$C008=9, $C009=4`) | `Bank1_6AFC` + `Bank1_6B95` + `Bank1_6F8B` + `Call_000_16b2`/`Call_000_1664`/`Call_000_16a9` + LY scanline mask `$0092` (`$C1FD=$FF`) | `anim_clear_gb.c` (Bank 19) + `gb_lcd_qc_mask_isr` + view-layer `g_qc_defeated_mons[99]` (full 128f cycling trophy parade: 8-VBlank `$9700` transfer, 4×4 portrait, name/index/cm/kg OAM, zero mask!) | **`ANIM-CYCLE`** & **`FRAME-STREAM-EXACT`** | **`0 / 23,040 px`** (ZERO trophy-box mask!) |
| Quest Clear — Q2 Gold (`$C008=9, $C009=4`) | `Bank1_6AFC` + `Bank1_6B95` (name `$9845`, gold bags `$9920`/coins `$9960`, hero `(0x89,0x2A)` 32f, 18-sprite banner) | `anim_clear_gb.c` (Bank 19) | **`ANIM-CYCLE`** & **`FRAME-STREAM-EXACT`** | **`0 / 23,040 px`** |
| Quest Clear — Q3 Orb (`$C008=9, $C009=4`) | `Bank1_6AFC` + `Bank1_6B95` (name `$9845`, orbs `$9940`, hero `(0x60, QC_Q3_HERO_X[n-1])` 32f, 18-sprite banner) | `anim_clear_gb.c` (Bank 19) | **`ANIM-CYCLE`** & **`FRAME-STREAM-EXACT`** | **`0 / 23,040 px`** |
| Quest Clear — Q4 Fairy (`$C008=9, $C009=4`) | `Bank1_6AFC` + `Bank1_6B95` (name `$9845`, hero `(0x89,0x76)` `$54/$56↔$58/$5A` 32f, 18-sprite banner, Bank 3 `$6F4C` fairy positions 16f flap) | `anim_clear_gb.c` (Bank 19) | **`ANIM-CYCLE`** & **`FRAME-STREAM-EXACT`** | **`0 / 23,040 px`** |
| Game Over — Avatar 0 (Pentaro, `$C008=10, $C009=2`) | `Bank1_70AE` / `Call_000_1dde` (Bank 6 `$7D0F` 879B RLE) | `gfx_load_game_over_screen(0)` | **`DOCUMENTED-EXCEPTION`** | `0 / 23,032 px` outside exact 8-px `$936F` quirk (`y=127, x=80..87`) |
| Game Over — Avatar 1 (Hinako, `$C008=10, $C009=2`) | `Bank1_70AE` / `Call_000_1dde` + Bank 6 `$7D15` | `gfx_load_game_over_screen(1)` | **`PIXEL-EXACT`** | **`0 / 23,040 px`** |

---

## 4. Animation Cadence & Timing Parity (`FRAME-LOCKED-CADENCE`)

In ASM, the live dungeon main loop runs on a 2-VBlank split (`$C025` in `jr_000_0210`), driving `Call_000_20cd_UpdateTileAnimations`, monster idle ticks, and reticule blinks at an effective **30 Hz** tick rate. C locks all dungeon tile animations, monster idle toggles, and overlay/reticule timers directly to GBDK's hardware 60 Hz VBlank ISR counter (`sys_time`), ensuring frame-locked VBlank cadence parity regardless of per-room monster count.

| Animation | ASM Provenance | Measured ASM Period (VBlanks) | Measured C Period (VBlanks) | Classification |
| --- | --- | --- | --- | --- |
| Dark-Fog Tile `$95F0` (4 Bank 7 frames) | `Call_000_20cd` (`t & 3 == 3` at 30 Hz) | `8` VBlanks / step (`32`f full cycle) | `8` VBlanks / step (`32`f full cycle, ±1f `vmemcpy` jitter, 0 drift) | **`FRAME-LOCKED-CADENCE`** |
| Theme Tile Anim Mode 1 (Theme 0 `$9310`/`$9320`, 8-step scroll) | `Call_000_20ec` (even ticks at 30 Hz) | `4` VBlanks / step (`32`f cycle) | `4` VBlanks / step (`32`f cycle) | **`FRAME-LOCKED-CADENCE`** |
| Theme Tile Anim Mode 2 (Theme 1 `$9290`/`$92A0`, 8-step scroll) | `Call_000_2108` (even ticks at 30 Hz) | `4` VBlanks / step (`32`f cycle) | `4` VBlanks / step (`32`f cycle) | **`FRAME-LOCKED-CADENCE`** |
| Theme Tile Anim Mode 3 (Theme 3 `$93F0` + `$9400` 8-bit rot) | `Call_000_2124` (even ticks at 30 Hz) | `16` VBlanks / step (`64`f `$93F0`, `128`f `$9400`) | `16` VBlanks / step (`64`f `$93F0`, `128`f `$9400`) | **`FRAME-LOCKED-CADENCE`** |
| Theme Tile Anim Mode 4 (Theme 2 `$93F0`, 4-frame) | `Call_000_217d` (even ticks at 30 Hz) | `8` VBlanks / step (`32`f cycle) | `8` VBlanks / step (`32`f cycle) | **`FRAME-LOCKED-CADENCE`** |
| Theme Tile Anim Modes 6–9 (Themes 0–3 `$9480`/`$9310`/`$94F0`/`$9500`, 8-entry pulse) | `Call_000_21bf..$21e3` (`(++c25c >> 2) & 7` at 15 Hz) | `16` VBlanks / step (`128`f cycle) | `16` VBlanks / step (`128`f cycle) | **`FRAME-LOCKED-CADENCE`** |
| Theme Tile Anim Mode 10 (`$9320` + `$9330` at `$D720+off`, Ending Walk-Down `$C001=7`) | `Call_000_2201` (60 Hz VBlank alternation during `$C008=11, $C009=2`) | `8` VBlanks / step (`16`f half-period on `$9320`/`$9330`, frames `[6,14,22,...]` & `[7,15,23,...]`) | `8` VBlanks / step (exact VBlank-for-VBlank match `0f` lag via `end_queue_mode10_vbl`) | **`FRAME-LOCKED-CADENCE`** (`V10-4c` + `V10-NC3`) |
| Monster 2-Frame Idle Toggle | Bank 1 `Call_001_4bb5` (30 Hz bit 4) | `32` VBlanks half-period (`64`f cycle) | `32` VBlanks half-period (`64`f cycle) | **`FRAME-LOCKED-CADENCE`** |
| Targeting / Aim Reticule Blink (`$2C`/`$2E`) | Bank 1 `$580F` (30 Hz bit 3) | `16` VBlanks half-period (`32`f cycle) | `16` VBlanks half-period (`32`f cycle) | **`FRAME-LOCKED-CADENCE`** |
| Quest Select & Level Select 4-Corner Bracket Blink (`0x16`, arrow `0x1C/0x1E` solid) | Bank 1 `$5F7D` (60 Hz bit 4) | `16` VBlanks half-period (`32`f cycle) | `16` VBlanks half-period (`32`f cycle) | **`FRAME-LOCKED-CADENCE`** |
| Item Menu Hand (`$C125=2`) & Slot Box (`$C125=3`) Blink | Bank 0 `$3A33` / `$3A50` (60 Hz bit 3) | `8` VBlanks half-period (`16`f cycle) | `8` VBlanks half-period (`16`f cycle) | **`FRAME-LOCKED-CADENCE`** |
| Stat Popup 6-Sprite Portrait Reaction | `Call_000_1066` (60 Hz bit 3 for kinds 0..5, bit 4 for kind 6) | `8`f (kind 0 Heal) / `16`f (kind 6 Heal-B) | `8`f (kind 0 Heal) / `16`f (kind 6 Heal-B) | **`FRAME-LOCKED-CADENCE`** |
| Character Sheet & Pause Status Eye Blink | `Call_001_5e2b` (60 Hz `(tick >> 5) & 3`) | `32` VBlanks / frame (`128`f cycle) | `32` VBlanks / frame (`128`f cycle) | **`FRAME-LOCKED-CADENCE`** |
| Quest Clear Standing Hero & Q4 Rescued Fairy Flap | `Bank3_6E5A` (32f) / `Call_001_6f6d` (16f) | `32`f hero / `16`f fairy | `32`f hero / `16`f fairy | **`FRAME-LOCKED-CADENCE`** |

---

## 4b. In-Dungeon P1 Combat & Pre-Game-Over Frame-Stream Parity (`FRAME-STREAM-EXACT`)

Verified frame-by-frame across every active VBlank (`tools/frame_stream.py` + `verify_visual_parity.py` V6, 2,270+ active frames at `0 px` diff across `V6-1..V6-10` + 3 negative controls `V6-NC1..NC3`):

| Sequence | ASM Provenance | C Implementation (`c_src/anim_gb.c`, Bank 16) | Classification | Verified Coverage |
| --- | --- | --- | --- | --- |
| **Player Melee Slash & Floating Damage Digits** | Bank 1 `$5A59–$5BD8`, `$58D5–$59EA`, Bank 0 `$3960` (`$28/$2A` OBP1 `0x10`; crit double-slash `$2A/$28` `0x30` + 2nd hit SFX at `$5979`; 40/56 ticks; in-place monster OAM replacement; single-digit centered `x+4`, multi-digit `>= 10`; `0x38` kill SFX + drop reveal + HUD kill count `$9A25`) | `APHASE_PLAYER_MELEE` + `APHASE_SETTLE_FLUSH` with Konami 1-tick OAM pipeline (`g_oam_next` → `shadow_OAM`, matching `$DA00 → $C000`) | **`FRAME-STREAM-EXACT`** | `V6-1` (0-dmg miss `0x5B`), `V6-2` (normal single-digit `0x2E`), `V6-3` (multi-digit `>= 10` `0x71` + kill `0x38` + drop reveal), `V6-7` (crit double-slash `0x3E` + 2nd hit SFX), `V6-9` (simultaneous kill + lethal retaliation), `V6-NC1/NC2` |
| **Monster Counterattack Windup, Shake, Damage/Poison & Low-HP Chimes** | Bank 1 `$59F1–$5A58`, `$581D–$58D4`, `$58EE–$5917`, `$5BBA–$5BC5` (`$C108=1` HUD monster face `$92..$95`; `0x3B` swing SFX + 24-tick 4-corner player reticule `$2C/$2E` blinking on `$C033` bit 3; hit/poison SFX `0x69`/`0x6A`/`0x3A`/`0x6B`/`0x50`; `±1px` 30 Hz player shake when `dmg != 0`; in-place damage digits or poison `$96/$98`; HUD HP/poison update; low-HP chimes `0x6F`/`0x6E`/`0x57` for HP `3/2/1`) | `APHASE_MON_SWING_INIT` → `APHASE_MON_WINDUP` → `APHASE_MON_HIT` → `APHASE_MON_COMMIT` (continuing 30 Hz monster idle toggles via `g_mon_idle_cnt` & BG tile anims, plus seamless sequential multi-monster turns) | **`FRAME-STREAM-EXACT`** | `V6-1` (0-dmg no-shake `0x3B→0x69`), `V6-2` (shake + single-digit `0x3B→0x6A`), `V6-4` (poison `0x3B→0x50` + `$96/$98`), `V6-5` (all 3 low-HP chimes `0x6F`/`0x6E`/`0x57`), `V6-8` (2-monster sequential poison + hit with HUD `'5'`) |
| **Pre-Game-Over 64-Tick Collapse & 24-VBlank White Fade** | Bank 0 `$0C13–$0C38`, `$0D0F–$0D1F` (`$C149=$40` = 64 ticks / 128 VBlanks holding fainted player OAM `$64/$66` OBP0 `0x00`, `0x00` + `0x3C` `prio=0x90` defeat jingle), followed by Bank 1 `$70AE–$70CC` / Bank 0 `$3105` (24-VBlank 4-step white palette fade `E4/E4/D0 → 90/90/90 → 40/40/40 → 00/00/00` with continuing 30 Hz BG tile anims) → Game Over (`0x25` BGM) | `APHASE_DEATH_PRE` → `APHASE_DEATH_HOLD` (`0x40` ticks) → `APHASE_DEATH_FADE` (24f atomic VBlank palette sync via `gb_vbl_sync_palettes` + 30 Hz BG tile anims) → `gfx_load_game_over_screen()` + `0x25` | **`FRAME-STREAM-EXACT`** (with documented ASM `rLYC=$70` 3-frame fade raster-split quirk below) | `V6-6` (289/289 frames `0 px`, `['0x3b','0x6b','0x0','0x3c','0x25']`), `V6-9` (kill + lethal retal, 372/372 frames `0 px`), `V6-10` (poison death `2→1`, 160/160 frames `0 px`), `V6-NC3` |

---

## 4c. In-Dungeon P2 Spell, Item & Fairy Rescue Orbit Frame-Stream Parity (`FRAME-STREAM-EXACT`)

Verified frame-by-frame across every active VBlank (`tools/frame_stream.py` + `verify_visual_parity.py` V7, 3,200+ active frames at `0 px` diff across `V7-1a..V7-8c` + 4 mandatory negative controls `V7-NC1..NC4`):

| Sequence | ASM Provenance | C Implementation (`c_src/anim_items_gb.c`, Bank 17) | Classification | Verified Coverage |
| --- | --- | --- | --- | --- |
| **`Fire` (`$03`) Single-Target Spell + P1 Counterattack Chaining** | Bank 1 `$5449–$547D`, `$58D5–$59E8`, `$5A80–$5B05` (48-tick 4-sprite flame `$70/$72/$74/$76` with Bank 1 `$59DD` Y-jitter + 24-tick floating damage digits + `0x38` kill SFX / drop reveal / HUD kill count; seamless handoff into monster counterattack or death) | `ITEM_ANIM_FIRE` + Bank 0→16 `anim_handoff_from_item()` | **`FRAME-STREAM-EXACT`** | `V7-1a` (lethal kill + drop `147/147f 0px`, `['0x44','0x38']`), `V7-1b` (non-lethal + P1 counterattack `274/274f 0px`, `['0x44','0x3b','0x3a']`), `V7-NC1` |
| **`Faigaa` (`$0E`) 2×2 Area Inferno + Multi-Monster Kills** | Bank 1 `$5497–$5546`, `$43AF–$44E1` (72-tick 10-sprite 2×2 flame `$44B9` `$70..$7C` with `0x10`/`0x30` X-flip + 1-tick settle + sequential `N × 23`-tick damage digits & per-kill `0x38` / HUD increments) | `ITEM_ANIM_FAIGAA` (`FAIGAA_SPR[10]`, per-monster `SpellHitEvent` telemetry) | **`FRAME-STREAM-EXACT`** | `V7-2` (2-monster 2×2 kill `239/239f 0px`, `['0x70','0x38','0x38']`) |
| **`Change` (`$13`) Room-Wide Monster Transform** | Bank 1 `$56B3–$5725`, `$4194–$41D8` (`0x5E` SFX + 32-tick alternating `$74/$70` poof sprites + VRAM swap to transformed monster classes + 24-tick post-morph hold) | `ITEM_ANIM_CHANGE` + `anim_items_snapshot_post_change()` | **`FRAME-STREAM-EXACT`** | `V7-3` (`115/115f 0px`, `['0x5e']`), `V7-NC3` |
| **`Flight` (`$0C`) In-Room Teleport + Crumble Landing** | Bank 1 `$5343–$539B`, `$6937` (`0x4F` SFX, VBlank 3×3 reveal + player move; Crumble `$1F→$0F` landing triggers `0x45` SFX and atomic VBlank tile crumble) | `ITEM_ANIM_FLIGHT` (atomic VBlank `g_vbl_quad` staging, zero LCD-off flash) | **`FRAME-STREAM-EXACT`** | `V7-4` (normal floor `0px` `['0x4f']` & Crumble `$1F→$0F` `0px` `['0x4f','0x45']`) |
| **`Boulder` (`$05`) Placement / Hole-Fill + 32-Tick Shake** | Bank 1 `$5563–$55AB`, `$4141–$416A` (`0x47` SFX, cell + south-bevel redraw, 32-tick 8-entry `$415B` `SCY/SCX` screen shake) | `ITEM_ANIM_BOULDER` (atomic VBlank `g_vbl_scroll_dirty` + `g_vbl_quad` + deferred tile anim -> zero mid-frame tearing) | **`FRAME-STREAM-EXACT`** | `V7-5` (floor `66/66f 0px` & `TILE_HOLE=$0E` fill `66/66f 0px`, `['0x47']`), `V7-NC2` |
| **`Lamplit` (`$0D`) Dark-Room Spiral Reveal (+ Monster Death Spiral)** | Bank 1 `$55F0–$56B2`, `$5F96` + Bank 2 `$66E8` (104-byte clockwise spiral reveal order; `0x55` SFX; 8-frame `$95F0` fog anim) | `ITEM_ANIM_LAMPLIT` / `ITEM_ANIM_SPIRAL_DEATH` (`SPIRAL_TBL_66E8[104]`, atomic VBlank-ISR quad & `$95F0` staging) | **`FRAME-STREAM-EXACT`** | `V7-6` (real dark floor `Q1 F4 0x07BA` `149/149f 0px` & lit room `17/17f 0px`, `['0x55']`) |
| **`Cloak` (`$0A`) Invisibility Morph** | Bank 1 `$5403–$542D`, `$416B–$4193` + Bank 0 `$2229` (24-tick hero hold + `0x54` SFX + 64-frame 60 Hz scanline-by-scanline VRAM morph from hero `$8000+` into silhouette `$8300+` while pausing 30 Hz BG anims) | `ITEM_ANIM_CLOAK` (`cloak_vram_step` 60 Hz `vmemcpy` morph) | **`FRAME-STREAM-EXACT`** | `V7-7a` (`66/66f 0px`, `['0x54']`) |
| **`Stairs` (`$04`) Adjacent Carve** | Bank 1 `$53CE–$5402` (`0x46` SFX, VBlank `$10` stairs tile redraw + Konami 1-tick OAM reticule pipeline) | `ITEM_ANIM_STAIRS` (atomic VBlank `g_vbl_quad` redraw) | **`FRAME-STREAM-EXACT`** | `V7-7b` (`6/6f 0px`, `['0x46']`) |
| **`Fairy Cage` Unlock & Rescue Orbit (`$14` Key on `$22` Cage)** | Bank 1 `$5758–$5781`, `$41D9–$43AE` + Bank 2 `$66AC` (60-byte quarter-circle orbit table): 11 exact subphases — `0x6D` unlock, cage redraw, `0x20` BGM fade, octagon fog reveal (`$0D` spiral), active-room monster vanish (`0x67` + `$76..$70` poof), `0x1D` Fairy Rescue BGM, 7-tick slide, exact `121f` (`RIGHT`/`LEFT`/`UP`) & `151f`/450° (`DOWN`, ending `FACING_RIGHT=0`) orbit + hero facing tracking, upward fly-off, `0x10` fade, HUD fairy count + dungeon BGM resume, and final-Fairy Exit Door (`0x2D`+`0x12`) | `ITEM_ANIM_FAIRY` (`step_fairy_30hz`, `ORBIT_TBL_66AC[60]`, live `gb_sound_fade_out(0x20 / 0x10)`, zero LCD-off flash on Exit Door) | **`FRAME-STREAM-EXACT`** | `V7-8a` (`RIGHT` 121f `682/682f 0px`, `['0x6d','0x1d','0x17']`), `V7-8b` (`DOWN` 151f + monster vanish `785/785f 0px`, `['0x6d','0x67','0x1d','0x17']`, `FACING_RIGHT=0`), `V7-8c` (Final Fairy -> Exit Door `685/685f 0px`, `['0x6d','0x1d','0x17','0x2d','0x12']`), `V7-NC4` |

---

## 4d. P3 Screen Transitions, Floor Banners, Hazard Cutscenes & Stat/Antidote UI Animations (`FRAME-STREAM-EXACT`)

Verified frame-by-frame across every active VBlank (`tools/frame_stream.py` + `verify_visual_parity.py` V8, 39 checks including automated Cross-Bank ROM Reference Audit `V8-0` across Banks 14–18 + 4 mandatory negative controls `V8-NC1..NC4`):

| Sequence | ASM Provenance | C Implementation (`c_src/anim_trans_gb.c`, Bank 18) | Classification | Verified Coverage |
| --- | --- | --- | --- | --- |
| **Initial B1F Floor-Entry Banner (`Loadout → B1F`)** | Bank 0 `$08DC–$092F`, `$196A`, `$0EC9` (`0x2C` BGM stop → `"B 1F"` banner → `0x4E` chime + 64f → avatar-specific `0x3F` Pentaro / `0x53` Hinako jingle + 128f → clear + `0x2C` → room load + dungeon BGM) | `TRANS_ANIM_FLOOR_BANNER_INIT` (`tr_load_floor_banner`, `dv_write_bank2_data_blocks`, verbatim SM83 `Call_000_1894_DecompressRle` in `gfx_loader.c`) | **`FRAME-STREAM-EXACT`** | `V8-1` Av0 (`212/212f 0px`, `['0x2c','0x4e','0x3f','0x2c','0x14']`) & Av1 (`212/212f 0px`, `['0x2c','0x4e','0x53','0x2c','0x14']`) |
| **Room-to-Room & Warp (`$20`, Unblocked & Blocked) 30 Hz Palette Fade** | Bank 0 `$0B46–$0B77`, `$0C55–$0C88`, `$3073/$307D/$30BB/$30FC/$3103/$312A/$3132`, `$34C5`, Bank 1 `$40DE–$40E7` (poison/buff HUD sync BEFORE fade-out; lethal poison dies in old room before fading; Room hides player OAM during fade-out; unblocked & blocked Warp play `0x4A` + white fade; 1-tick `$92..$95` HUD settle) | `TRANS_ANIM_ROOM_FADE` / `TRANS_ANIM_WARP_FADE` (`gb_vbl_sync_palettes` atomic VBlank palette sync; `game_turn.c` pre-fade lethal poison check) | **`FRAME-STREAM-EXACT`** (w/ ASM `rLYC=$70` quirk below) | `V8-2` Room-to-Room (`61/61f 0px`), `V8-9f` poisoned+buffed R2R (`60/60f 0px`), `V8-9g` lethal-poison R2R (`158/158f 0px`), `V8-4` Warp (`61/61f 0px`, `['0x4a']`), `V8-9i` blocked Warp (`61/61f 0px`, `['0x4a']`), `V8-NC1` |
| **Stairs Descent (`B NF → B (N+1)F`, Lit, Dark & Lethal Poison)** | Bank 0 `$0B46–$0B50`, `$0B78–$0B97`, `$0D87–$0DAD`, `$0C8A` (poison ticked BEFORE descending — lethal poison kills on Floor `N`; `"B NF"` banner + `0x3F`/`0x53` avatar jingle + `gb_sound_fade_out(0x28)` on dark/lit BGM change + 120f hold → new floor) | `TRANS_ANIM_STAIRS_BANNER` (`tr_load_floor_banner`, `game_turn.c` pre-stairs poison tick) | **`FRAME-STREAM-EXACT`** | `V8-3` lit Av0/Av1 (`132/132f 0px`), `V8-9h` dark floor F3→F4 (`135/135f 0px`, `['0x3f','0x10']`), `V8-9c` lethal poison on Stairs (`158/158f 0px`, stays F1), `V8-NC2` |
| **Hole (`$0E/$1E`, Crumble→Hole, Flight→Hole & Dark Floor)** | Bank 1 `$6954/$6976`, Bank 0 `$0CBF/$0CE4–$0CF8/$0D20/$2265/$3540/$3E4F` (Crumble `$0F→$0E` 20t `0x41` collapse; Flight `0x4F` → hole; 15t pause → `0x42` whoosh → 80f sink w/ atomic `g_vbl_clr_addr` row erase → 120f `"B (N+1)F"` → Floor `N+1` w/ `0x5C` BEFORE `0x10` dark BGM, inline dark-eye OAM with 0 cross-bank calls, 40t `SCX=±2` shake, 40t `'4'` digit → settle or Floor `N+1` P1 death) | `TRANS_ANIM_HOLE_FALL` (`anim_trans_start_hole_at`, atomic `g_vbl_clr_addr`, `player_world.c` & `game_turn.c` descend & populate Floor `N+1` across all 4 hole paths) | **`FRAME-STREAM-EXACT`** | `V8-5` non-lethal (`382/382f 0px`) & lethal (`537/537f 0px`), `V8-9a` dark floor F3→F4 (`['0x42','0x5c','0x10']`), `V8-9b` Crumble `$0F→$0E` on `B` (`430/430f 0px`, `['0x41','0x42','0x5c']`), `V8-9d`/`V8-9e` Flight→Hole non-lethal (`411/411f 0px`) & lethal (`565/565f 0px`) |
| **Lava (`$19–$1B`) Burn & `Flight → Lava` → Hidden-Player Death Collapse** | Bank 1 `$692C/$696C`, Bank 0 `$0CD1/$0D48/$2265` (`0x00` + `0x49` → 96f 60 Hz slow sink 1px/4f w/ 2f OAM pipeline & atomic `ClearTileRowPair` → P1 `$0C13` death hold with player OAM hidden → 24f white fade → `0x25` Game Over) | `TRANS_ANIM_LAVA_DEATH` (`anim_trans_start_lava`, `ANIM_TICK_HANDOFF_LAVA`, `hide_player_on_death=1` in Bank 16 P1) | **`FRAME-STREAM-EXACT`** | `V8-6a` (`256/256f 0px`, `['0x0','0x49','0x0','0x3c','0x25']`), `V7-4c` Flight→Lava (`257/257f 0px`, `['0x4f','0x0','0x49','0x0','0x3c','0x25']`) |
| **Game Over → Guild White Fade** | Bank 0 `$0A23–$0A47` (`gb_sound_fade_out(0x04)` + `C=6` 28f 60 Hz white fade → clear `E4/E4/E4` → `0x0F` Guild BGM + Guild screen; other menu transitions confirmed direct LCD-off loads without `$3105` fades) | `TRANS_ANIM_GAME_OVER_FADE` | **`FRAME-STREAM-EXACT`** (w/ ASM `rLYC=$70` quirk below) | `V8-6b` (`42/42f 0px`, `['0xf']`) |
| **Stat Popup (`$C125=$0E`) 1-pt/16f Roll-Up/Down, Pickups & 0-Delta** | Bank 1 `$5D75–$5E88` + Bank 0 `$1066` (2f resting eyes `$70/$72` → `$C51C=$40` 64f initial wait → 1 pt per `0x10` (16f) for HP, MaxHP+HP, EffAtk, EffDef, Lucky w/ `0x63/0x65/0x5A/0x64` SFX, zero spurious `0x36/0x37` on pickup confirm, 0-delta Heal/Antidote silent 2f resting eyes, blocking `A`/`B` dismiss until settled) | `TRANS_ANIM_STAT_POPUP` | **`FRAME-STREAM-EXACT`** | `V8-7a` Heal `5→9` (`119/119f 0px`, `A` blocked), `V8-7b` Attack `+4 ATK` (`119/119f 0px`), `V8-7c` Drop Sword (`70/70f 0px`), `V8-9j` 0-delta Heal & Antidote (`10/10f 0px`, `[]`), `V8-9k` Sword/MaxHP/Luck pickups (`70-71f 0px`, `0x63/0x65/0x5A`), `V8-NC3` |
| **Antidote (`$02`) ~64f Poison-Icon Cure Countdown** | Bank 1 `$5DFD–$5E12` (64f countdown holding poison footer icon `$1A/$1C` → clears to normal status `$16/$18` + `0x63` SFX, blocking `A`/`B` dismiss until settled) | `TRANS_ANIM_STAT_POPUP` (`kind=5`) | **`FRAME-STREAM-EXACT`** | `V8-8` (`71/71f 0px`, `['0x63']`, `B` blocked mid-countdown), `V8-NC4` |

---

## 4e. P5 Quest Clear Fly-In & Q1 Monster Trophy Parade Frame-Stream Parity (`FRAME-STREAM-EXACT`)

Verified frame-by-frame across every active VBlank (`tools/frame_stream.py` + `verify_visual_parity.py` V9, 3,100+ active & settled frames at `0/23,040 px` across Q1–Q4, Av0 & Av1, against BOTH `src/asm_deterministic.gb` AND unmodified `src/game.gb`, plus automated Cross-Bank ROM Reference Audit `V8-0` across Banks 14–19 + 3 mandatory negative controls `V9-NC1..NC3` + full-screen `V5-NC6` inside/outside trophy-box check):

| Sequence | ASM Provenance | C Implementation (`c_src/anim_clear_gb.c`, Bank 19) | Classification | Verified Coverage |
| --- | --- | --- | --- | --- |
| **Stage 0–2: Exit Door Ascent (`128f`), White Fade-Out (`12f`), Sky Fly-In Scroll (`$C0`/`$E0` + `0x26`/`$27..$2B`)** | Bank 0 `$0BD4–$0C10`, `$0D5D–$0D86`, `$0949–$0957`, `$1C9D`; Bank 1 `$6A52`, `$6AC3`, `$6AFC` (`0x00+0x66`, rising hero `$60/$62` + glow `$40/$54`, C=2 fade-out → `0x00`, repeated `$9800` sky, 8 soaring sprites `$6D4D`, `0x26` BGM, C=4 fade-in, `$C0`/`$E0` scroll, C=6 fade-out, Quest Clear room load + Q1 `$C1FD=$FF`) | `QC_STAGE_EXIT_ASCENT` → `QC_STAGE_EXIT_FADE_OUT` → `QC_STAGE_SKY_INIT` → `QC_STAGE_SKY_RUN` (`gb_vbl_sync_palettes` atomic VBlank palette & `SCY` sync) | **`FRAME-STREAM-EXACT`** (w/ ASM `rLYC=$70` scroll-fade quirk below) | `V9-1a` Q1 Av0 (`545/545f 0px`), `V9-1c` Q1 Av1 vs `src/game.gb`, `V9-2` Q2 Gold (`725/725f 0px`), `V9-3` Q3 Orb `$E0` (`734/734f 0px`), `V9-4` Q4 Fairy Av1, `V9-NC1` |
| **Stage 3: Q1–Q4 Parabolic Hero Fall, Tally Animations, Bank 2 25f PCM & 18-Sprite Banner (`0x4D`)** | Bank 1 `$6B95–$6F8A`, Bank 0 `$16B2` (`Q1` LY mask `y=65..111` + `Call_000_16b2` RNG matching both det/release builds; `Q2` spinning gold bags `0x60` & coins `0x5F`; `Q3` 64f/orb `0x61`; `Q4` fairy trajectories `0x6C` + 16f flap; `0x00` + 25.006f Bank 2 `PlayPcmVoiceSample` at `LY=115`; 32f wait; 18-sprite banner `$7EED` + `0x4D`) | `QC_STAGE_INTRO_RUN` + Bank 0 atomic `gb_lcd_qc_mask_isr` (`LYC=65→0x00, LYC=112→0xE4`, strictly enabled only during Q1 `$C009=3`) + `gb_sound_play_pcm_bank2()` | **`FRAME-STREAM-EXACT`** (w/ documented ASM post-PCM 1-frame mid-frame `hOamDma` quirk on Q1 Av1 `f512` & Q4 Av1 `f711`) | `V9-1a..V9-4`, `V9-NC3` (LY mask removal fails), `audio_parity` A3 (`0x66/0x4D/0x60/0x5F/0x61/0x6C`) & A4 (25f PCM lag-0 `corr >= 0.90`) |
| **Stage 4: Settled Celebration & Q1 128f Cycling Monster Trophy Parade** | Bank 1 `$6F8B–$7091`, Bank 0 `$13E8` (`$5EA2 + 6*cid`, bit 2 `0x07` remap), `$14C5`/`$14EC`, `$1664` + `$16A9` (SM83 DAA BCD cm/kg reading Bank 3 `$6C13 + 2*idx`), `$2D1C` (8-VBlank 32B/f `$9700` transfer) | `QC_STAGE_SETTLED` (`anim_clear_tick_settled`) + view-layer `g_qc_defeated_mons[99]` (captures both melee & `Fire`/`Faigaa` kills without touching `GameModel`) + exact `$2D1C`/`$2C80`/OAM VBlank stagger | **`FRAME-STREAM-EXACT`** & **`ANIM-CYCLE`** | `V9-1b` (`280/280f 0/23,040 px` across Skeleton→Tarantula→Death), `V9-1c` (`280/280f 0/23,040 px` on 1×2/2×1/2×2 monsters vs `src/game.gb`), `V9-5` (live natural melee + `Fire` kill capture), `V9-NC2`, `V5-NC6` (inside & outside trophy box) |

---

## 4f. P6 Result Certificates, L6/L10 Crest Shrine, Master Ending & Staff Roll (`PIXEL-EXACT` & `FRAME-LOCKED-CADENCE`)

Verified live against `src/asm_deterministic.gb` (`verify_visual_parity.py` V10 + `V8-0` Cross-Bank ROM Reference Audit across Banks 14–20 + `audio_parity` A6-7/A6-8 + 3 mandatory negative controls `V10-NC1..NC3`):

| Sequence | ASM Provenance | C Implementation (`c_src/anim_ending_gb.c`, Bank 20) | Classification | Verified Coverage |
| --- | --- | --- | --- | --- |
| **Post-Dismiss Result / Continue Certificate (`$C008=9, $C009=5..6, 8`)** | Bank 0 `$098E–$09E6`, `$1DA9`, `$156F`, `$1514`; Bank 1 `$70BF–$7150` (`C=6` fade-out/in, Bank 3 `$6FE5` 27-sprite OAM + level `'1'..'M'` + centered player name, Guildmaster mouth cycle `$7092`, `0x0F` Guild BGM or `0x24`/`0x23` all-4 L6/L10 fanfare, `CONTINUE? YES` `0x35`→Guild / `NO` `$C03D=$18`+`C=6`→Title) | `END_STAGE_CERT_FADEOUT` → `END_STAGE_CERT_FADEIN` → `END_STAGE_CERT_WAIT` → `END_STAGE_NO_FADEOUT` | **`PIXEL-EXACT`** | `V10-1a` Q1 L1 YES (`0/23,040 px`, SRAM `L2`), `V10-1b` Q1 L1 NO cursor (`0/23,040 px` → Title), `V10-2` Q2 L6, `V10-4a` Q4 L10 `'M'`, `V10-NC1`, `audio_parity` A6-7 |
| **Level 6 & Level 10 Crest Presentation & Crest Shrine (`$C008=9, $C009=7`)** | Bank 1 `$7151–$728F`, Bank 0 `$1E00`, `$150B` (Crest icon `$7055` + `WY=$70`; Shrine BG `$6CF5`/Win `$6DE0`, centered name `$9C05`, L6/L10 rank banner `$6F38`/`$6F42`, L10 center emblem `$98E9`, existing quests' crests, 64f → new crest + `0x62` SFX → 32f → YES/NO cursor or all-4 `WY=$68` BGP shimmer flash) | `END_STAGE_CREST_WAIT` → `END_STAGE_SHRINE_WAIT1/2` → `END_STAGE_SHRINE_CURSOR` / `END_STAGE_SHRINE_FLASH` | **`PIXEL-EXACT`** | `V10-2` Q2 L6 partial (`0/23,040 px`, SRAM `L7`), `V10-3` Q1 L6 all-4 (`0/23,040 px`), `V10-4a` Q4 L10 all-4 (`0/23,040 px`), `V10-NC2`, `audio_parity` A6-8 (`0x23`/`0x62`) |
| **L6 Good Ending & L10 Master Ending Walk-Down + Live Mode 10 (`$C008=11, $C009=0..2`)** | Bank 0 `$0A48–$0A85`, `$1E25`, `$2201`; Bank 1 `$7290–$7357` (`C=2` fade, Bank 3 `$782F`/`$7992` + L10 speech bubble `$708D`, **LIVE 60 Hz BG Tile Animation Mode 10** `$9320`/`$9330`, hero walk `Y=$40→$A8`, `$C03D=$30` fade at `$90`, `C=6` fade-out) | `END_STAGE_END_FADEOUT0` → `END_STAGE_END_WALK_FOUT` (`end_queue_mode10_vbl` via Bank-0 VBlank slot) | **`PIXEL-EXACT`** & **`FRAME-LOCKED-CADENCE`** | `V10-3` L6 Av0 (`0/23,040 px`), `V10-4b` L10 Av1 + bubble (`0/23,040 px`), `V10-4c` Mode 10 exact VBlank frames (`[6,14,22,...]` / `[7,15,23,...]`), `V10-NC3`, `audio_parity` A6-8 (`$30`) |
| **Staff Roll & L6/L10 Ending Cards (`$C008=11, $C009=3..10`)** | Bank 0 `$0A86–$0ADB`, `$1E41`, `$1E5C`, `$1603`, `$16E7`; Bank 1 `$7358–$741D` (`0x22` Ending BGM, Bank 3 `$7B32` credits via `$0EB1`, `$C03D=$23` at row `$5C`, `0x18` Fin at `Y=$40`, `C=$0C` fade, L6/L10 Ending Card w/ cloud/sparkle scroll, 448f or `A` dismiss → Title) | `END_STAGE_END_ROLL_FIN` → `END_STAGE_END_CARD_FOUT1` (`end_try_draw_staff_roll_entry`, SRAM `0x0B` preserved) | **`PIXEL-EXACT`** | `V10-3` L6 Card Av0 (`0/23,040 px`), `V10-4d` Staff Roll 5 checkpoints (`0/23,040 px`), `V10-4e` L10 Card Av1 (`0/23,040 px`, SRAM `0x0B`), `audio_parity` A6-8 (`0x22`/`$23`/`0x18`) |

---

## 5. Documented Original-ROM Quirks & Strictly Bounded Exceptions (`DOCUMENTED-EXCEPTION`)

1. **Warp-Absent VRAM `$9497` Quirk (`Call_000_2a46` / `Call_000_2a6c`):**
   - **Condition:** Active floor has no warp pair (`$C427 == $FF`), ASM `$9497 == 0x20`, C `$9497 != 0x20`, and all other 15 bytes of tile `0x49` (`$9490..$9496`, `$9498..$949F`) match identically.
   - **Root Cause:** Konami's 1991 ASM omits a bounds check when `$C427 == $FF`, indexing past the `$2047`/`$206B` room-address table so `BC = $9497` and writing `A = $20` (`TILE_WARP`) directly into live VRAM row 3, plane 1 of BG tile `0x49` (e.g., `0xE7 → 0x20` on Theme 0, corrupting 5 pixel columns `{0,1,5,6,7}` on row 3 of tile `0x49`).
   - **Mask & Negative Control:** Masks ONLY the exact differing bit-columns `(c_9497 ^ 0x20)` on row 3 (`y = tr * 8 + 3`) of tile `0x49`. Negative controls (`verify_dual_parity.py` P6-N7b) prove corrupting adjacent row 2 (`$9495`) or unmasked columns on the same row (`$9496`) FAILS parity.

2. **Game Over Avatar 0 Uninitialized VRAM `$936F` Quirk (`Call_000_1dde`):**
   - **Condition:** Avatar 0 (Pentaro) Game Over (`$C008=10, $C009=2`), BG cell `(15, 10)` uses tile `0x36`, ASM `$936F != 0`, C `$936F == 0`.
   - **Root Cause:** Bank 6 `$7D0F` RLE stream is 879 bytes (`$9000..$936E`), stopping 1 byte short of the last byte of tile `0x36` (`$936F`, row 7 plane 1). Because ASM does not clear VRAM before `Call_000_1dde`, stale `0xFF` from the dungeon tileset leaks onto the 8 pixels `y=127, x=80..87`. Avatar 1 (Hinako) overwrites tile `0x36` via Bank 6 `$7D15` and is `0 / 23,040 px` `PIXEL-EXACT`.
   - **Mask & Negative Control:** Masks ONLY the exact 8 pixels `y=127, x=80..87` (`23,032 / 23,040 px` strictly checked). Negative control (`verify_visual_parity.py` V5-7) proves corrupting adjacent pixel `y=126` or `x=79` FAILS parity.

3. **Post-`CLEARED` (`$C008=9, $C009=4`) ASM WRAM Scratch-Reuse State Exception (`tools/diff_engine.py`, `tools/paired_session.py`):**
   - Because Quest Clear visual parity runs live after ASM reaches `$C008=9, $C009=4` (now verified full-screen **`0 / 23,040 px`** across ALL 4 quests Q1–Q4 with ZERO trophy-box mask!), ASM's celebration setup has already reused specific dungeon WRAM buffers as scratch (empirically verified across Q1–Q4):
     - **Q1 Monster:** overwrites ONLY room 1 tilemap (`$C800`, `active_room == 1`) and monster slot 0 (`$C5C0..$C5CF`, `Call_001_7016` trophy stats). Rooms `2..room_count`, monster slots `1..35`, and `dark_rows` (`$C460+`) are untouched and remain compared.
     - **Q2 Gold & Q3 Orb:** clobbers NOTHING (`active_room_tiles`, `all_rooms`, `dark_rows`, and all 36 monster slots remain compared!).
     - **Q4 Fairy:** On a 0-kill clear (`$C16A == 0`), `Call_000_16b2` wraps 256 iterations × 2 bytes = exact 512 bytes (`$C800..$C9FF`), overwriting **Rooms 1–6** (`$2049..$2053`). Rooms `7..9` (`$CA00..$CAFD`), `dark_rows` (`$C460+`), and all 36 monster slots are untouched and remain compared.
   - Both `tools/diff_engine.py` and `tools/paired_session.py` restrict the post-`CLEARED` skip strictly to those exact clobbered buffers (also documented in `docs/STATE_PARITY_INVENTORY.md`).

4. **Palette-Fade ASM `rLYC=$70` (`y=112`) Scanline-Split Quirk (`src/bank_000.asm:$0048, $0092–$00B1`):**
   - **Condition:** The 3 single palette-step transition frames (`E4→90`, `90→40`, `40→00` / reverse) during ASM `$3105`/`$30FE` palette fades (Pre-Game-Over white fade, Room-to-Room fade, Warp fade, Game Over → Guild fade, and P5 Quest Clear Exit/Sky fades).
   - **Root Cause:** ASM leaves `Jump_000_0092_ScanlineBgPaletteHandler` (`rLYC=$70`, `y=112`) enabled during palette fades, which writes ONLY `rBGP` from `$C015` mid-frame at scanline `y=112` (leaving `y=0..111` and OBP1 floor-digit sprites at `y>=128, x>=136` on the pre-step palette until `LY=144` VBlank updates `rOBP0`/`rOBP1`). During P5 scrolling sky fades (`SCY` stepping `-1 px/f`), `allow_asm_lyc_scroll_dy=1` additionally allows the 1-px vertical scroll boundary between pre-step and post-step halves while proving `0` unexplained pixels across all `23,040` pixels. C intentionally updates `BGP/OBP0/OBP1` and `SCY` atomically in VBlank (`gb_vbl_sync_palettes` via `add_VBL`, zero mid-frame tearing).

5. **ASM Mid-Frame `hOamDma` Hardware Quirks During Quest Clear (`src/bank_000.asm:$2FB2` & Post-`PlayPcmVoiceSample` `ei`):**
   - **Post-PCM Return (1 single frame):** ASM's `PlayPcmVoiceSample` holds `di` for 25.006 frames; when `ei` executes mid-frame, ASM's pending VBlank ISR immediately runs `hOamDma` during active display, locking OAM for ~1 scanline (`y=128` across Hinako on Q1 Av1 `f=512`, `11 px`; or duplicating fairy OAM during rotation on Q4 Av1 `f=711`, `180 px`). Every adjacent frame (`544/545` and `741/742`) is `0 / 23,040 px`.
   - **`$0949 / Call_000_2f90` (`$2FB2`):** During `$C008=9, $C009=0` Exit Fade-Out, ASM calls `hOamDma` directly in the main loop around `LY ≈ 71..78`, blanking 1–2 scanlines of any sprite overlapping `y=71..78`. C keeps OAM DMA strictly in VBlank.

---

## 6. Explicitly Non-Compared Transient Cutscenes (`NOT-COMPARED`)

The following transient, non-interactive cutscene remains explicitly disclosed as `NOT-COMPARED` (P1 melee/monster combat & death, P2 spell/item & Fairy Rescue orbit, P3 screen transitions/banners/hazards/stat popups, P5 Quest Clear sky fly-in & Q1 cycling Monster Trophy Parade, AND P6 Result Certificates, L6/L10 Crest Shrine, L6/L10 Endings, Staff Roll & live Mode 10 are now ported and verified in Sections 4b–4f; only P4 remains on the roadmap):

- **Konami Boot Logo & Pre-Title Crawl (`$C008=0, $C009=0..1` and `$C008=1, $C009=0..1`, P4):** C boots directly to the settled Cave Noire Title Screen (`$C008=1, $C009=2..4`, which IS verified `0 / 23,040 px` `PIXEL-EXACT`).
