# Cave Noire — Complete Extracted Asset Catalog (`docs/ASSET_CATALOG.md`)

This guide maps every extracted **art**, **text**, and **sound** asset in Cave Noire to the
exact screen, entity, or audio event where it appears in-game — so you always know which
extracted file to edit and how to rebuild the full ROM.

---

## Quick Start: Extract -> Edit -> Rebuild

```powershell
# 1. Source toolchain environment
. E:\decomp\env.ps1

# 2. Extract a complete editable copy of ALL art, text, and sound assets (gitignored)
python tools/asset_workspace.py --extract --lang en --out scratch/extracted_assets

# 3. Edit any PNG, JSON, or WAV under scratch/extracted_assets/ (see tables below)
#    Tip: for PNGs, see docs/OSPHOTO_WORKFLOW.md for agentic osphoto editing!

# 4. Rebuild full C ROM incorporating all modified + unmodified extracted assets:
python tools/asset_workspace.py --build --assets scratch/extracted_assets --out-rom scratch/cave_noire_custom.gb

#    Or build with CAVE_NOIRE_ENHANCED enabled:
python tools/asset_workspace.py --build --assets scratch/extracted_assets --enhanced --out-rom scratch/cave_noire_custom_enhanced.gb

#    Or rebuild directly inside c_src/:
cd c_src && make -B assets all ASSET_DIR=../scratch/extracted_assets

#    Or rebuild a custom RGBDS ASM ROM (staged in temp dir; never dirties src/game.gb):
python tools/asset_workspace.py --build --assets scratch/extracted_assets --target asm --out-rom scratch/cave_noire_custom_asm.gb
```

### Editing Rules (Enforced Fail-Closed at Pack Time)
- **DMG 4-Shade PNGs (`gfx/**/*.png`):** Exact dimensions required, opaque alpha (`255`), and strictly 4 grayscale shades:
  - Shade `0` (lightest / white): `#FFFFFF` `(255, 255, 255)`
  - Shade `1` (light gray): `#AAAAAA` `(170, 170, 170)`
  - Shade `2` (dark gray): `#555555` `(85, 85, 85)`
  - Shade `3` (darkest / black): `#000000` `(0, 0, 0)`
- **RLE Slot Budget:** Compressed Tier 2 / Tier 3 streams must fit within their original bank slot (`slot_capacity`); the optimal-DP encoder automatically maximizes compression and raises a clear error if an edit overflows.
- **Trailing Partial-Tile Sidecars:** 9 non-16B-aligned RLE tilesets have a companion `.trailing.json` sidecar beside their `.png` — keep it alongside the PNG.
- **Unmodified Assets:** Every file you do **not** edit packs back verbatim with zero byte drift.

---

## 1. Title Screen, Boot Logo & Attract Mode

> **Want to change the Title Screen?** Touch the files in this table!

| What You See On Screen | Extracted Asset Path (under `scratch/extracted_assets/`) | Bank & Addr | Size / Format |
| --- | --- | --- | --- |
| **"CAVE NOIRE" Title Logo artwork** (79 tiles, rows 3–8) | `gfx/tier2/bank2_title_logo/title_logo.png` | B2 `$405B` | `128×40` DMG PNG (RLE) |
| **Title Logo BG layout map** (places logo tiles at `$9860`) | `gfx/tier3/bank5_screen_tilemaps/b5_title_logo_shadow_tilemap.json` | B5 `$7E4E` | RLE Tilemap JSON |
| **Title Intro dark fog BG fill** (shimmering fog before spiral) | `gfx/tier3/bank5_screen_tilemaps/b5_title_blank_bg_tilemap.json` | B5 `$7E8B` | RLE Tilemap JSON |
| **Title Intro shimmering fog tile** (`$5F`, 4-frame animation) | `gfx/tier2/bank7_anim_bg_tiles/dark_fog.png` | B7 `$7F91` | `32×8` DMG PNG (RLE) |
| **Title Intro Gargoyle sprite** (`cid=22`) | `gfx/tier1/bank2_monsters/cid22_flame_eye.png` | B2 `$5122` | `16×16` DMG PNG (Raw) |
| **"PUSH START KEY" & "©KONAMI 1991"** strings | `text/common/title_hud_strings.json` | B2 `$4000–$4026` | Charmap C JSON |
| **8×8 Title & HUD Font (`0–9`, `A–Z`, `©`, `.`, `!`)** | `gfx/tier2/bank6_title_hud_font_8x8/font_8x8_digits.png` & `font_8x8_alpha.png` | B6 `$401C` / `$4070` | `80×8` & `136×16` DMG PNG |
| **C-Build Title Credit (`gh spotco@cave-noire-decomp`) & `Enhanced` banner** | `c_src/title_overlay.h` (compiled into C builds; `"Enhanced"` enabled via `-DCAVE_NOIRE_ENHANCED=1`) | Bank 14 & 21 | 1bpp C header |
| **Konami Boot Logo artwork** (scrolling intro logo) | `gfx/tier3/bank6_screen_tiles/b6_konami_logo_part1.png` & `b6_konami_logo_part2.png` | B6 `$42BE` / `$4331` | `112×8` & `128×24` PNG |
| **Konami Boot Logo BG tilemap** | `gfx/tier3/bank6_screen_tilemaps/b6_konami_logo_tilemap.json` | B6 `$4463` | RLE Tilemap JSON |
| **Attract Mode Story Poem Slides 0–3** (backgrounds) | `gfx/tier3/bank5_screen_tiles/b5_attract_slide{0..3}_bg_tiles.png` + `gfx/tier3/bank5_screen_tilemaps/b5_attract_slide{0..3}_tilemap.json` | B5 `$6FB0–$7DA0` | DMG PNG + Tilemap JSON |
| **Attract Mode Story Poem Sprites/Text OAM** | `gfx/tier3/bank3_oam_templates/bank3_oam_templates_1_en.json` | B3 `$6C69` | OAM Table JSON |
| **Title & Attract Mode BGM (`0x19`) & Gargoyle Flash SFX (`0x2E`)** | `audio/bank7_sound_catalog.json` (slots `0x19`, `0x2E`) | B7 `$4CE6–$7CEE` | Audio JSON + raw seq |

---

## 2. Menus, Guild, Quest Select, Character Sheet & Config

| Screen / Element | Extracted Asset Path(s) | Bank & Addr |
| --- | --- | --- |
| **Guild Menu** (tiles, window, BG map) | `gfx/tier3/bank4_screen_tiles/b4_guild_bg_tiles_en.png`, `b4_guild_window_tiles.png`, `gfx/tier3/bank4_screen_tilemaps/b4_guild_bg_tilemap.json` | B4 `$6E27`, `$74FB`, `$760F` |
| **Guild Stats Overlay** (`START+LEFT+B`, Pages 1 & 2) | `gfx/tier3/bank5_screen_tiles/b5_guild_stats_bg_tiles.png`, `gfx/tier3/bank5_screen_tilemaps/b5_guild_stats_bg_tilemap.json` | B5 `$6DDD`, `$6ED0` |
| **Config Submenu** (BG + sprite-text labels `End`/`Rename`/`Data Wipe`) | `gfx/tier3/bank4_screen_tiles/b4_config_bg_tiles_en.png`, `gfx/tier3/bank4_screen_tilemaps/b4_config_bg_tilemap.json`, `text/en/config_menu_oam.json` | B4 `$77E9`/`$78B6`, B1 `$6896` |
| **Default Hero Names (`Pentaro`, `Hinako`)** | `text/en/default_names.json` (or `text/jp/default_names.json`) | B1 `$6477` |
| **Quest / Level Select Map** | `gfx/tier3/bank6_screen_tiles/b6_quest_select_bg_tiles_en.png`, `gfx/tier3/bank6_screen_tilemaps/b6_quest_select_bg_tilemap.json` | B6 `$67ED`, `$6E93` |
| **Quest Confirmation Scroll & 4 Mission Prompts** | `gfx/tier3/bank6_quest_confirm/b6_quest_confirm_bg_tiles_en.png`, `b6_quest_confirm_scroll_tiles.png`, `b6_quest_confirm_bg_tilemap.json`, `quest_confirm_sentences_en.json` | B6 `$701A–$7D0E` |
| **Character Sheet & Avatar Portraits** | `gfx/tier3/bank6_screen_tiles/b6_char_sheet_bg_tiles_en.png`, `b6_char_sheet_av{0,1}_portrait.png`, `b6_char_sheet_obj_8160_en.png`, `b6_char_sheet_obj_8200.png`, `gfx/tier3/bank6_screen_tilemaps/b6_char_sheet_bg_tilemap.json` | B6 `$5DB2–$668C` |
| **Item Loadout Screen** | `gfx/tier3/bank5_screen_tiles/b5_item_loadout_bg_tiles.png`, `b5_item_loadout_win_tiles.png`, `gfx/tier3/bank5_screen_tilemaps/b5_item_loadout_bg_tilemap.json` | B5 `$667E–$6A38` |
| **Menu Cursors & UI Numbers (OAM)** | `gfx/tier3/bank6_screen_tiles/b6_menu_cursor_obj_8000.png`, `b6_ui_cursor_and_num_obj_en.png` | B6 `$45C4`, `$448E` |

---

## 3. Dungeon Terrain, HUD, Popups & Animated Tiles

| Element | Extracted Asset Path(s) | Bank & Addr | Size |
| --- | --- | --- | --- |
| **Theme 0 (Monster Quest) Terrain Tileset** | `gfx/tier2/bank5_dungeon_themes/theme0_monster.png` | B5 `$407C` | `128×48` (90 tiles) |
| **Theme 1 (Gold Quest) Terrain Tileset** | `gfx/tier2/bank5_dungeon_themes/theme1_gold.png` | B5 `$45AE` | `128×40` (73 tiles) |
| **Theme 2 (Orb Quest) Terrain Tileset** | `gfx/tier2/bank5_dungeon_themes/theme2_orb.png` | B5 `$4A1F` | `128×48` (90 tiles) |
| **Theme 3 (Fairy Quest) Terrain Tileset** | `gfx/tier2/bank5_dungeon_themes/theme3_fairy.png` | B5 `$4F72` | `128×48` (94 tiles) |
| **Animated Water/Lava/Torch/Shrine BG Tiles (Modes 1–10 + Dark Fog)** | `gfx/tier2/bank7_anim_bg_tiles/anim_mode{01_02,03..10}.png`, `dark_fog.png` | B7 `$7D05–$7F91` | `24×8` / `32×8` / `32×32` |
| **Dungeon Bottom HUD & Quest Icons** | `gfx/tier1/bank6_dungeon_ui_raw/dungeon_ui_raw.png`, `gfx/tier1/bank5_hud_raw/hud_raw_tile.png`, `gfx/tier3/bank5_screen_tiles/b5_dungeon_hud_tiles_en.png`, `b5_quest_q{1..4}_hud_tiles_en.png` | B6 `$56EA`, B5 `$5507–$59DB` | Raw + RLE PNGs |
| **Dungeon FX & Fairy Sprites (Slash, Reticule, Fairy, `?`/`!!`)** | `gfx/tier3/bank5_screen_tiles/b5_dungeon_obj_{8280,82c0,8400}.png`, `b5_dungeon_fairy_obj_84c0.png` | B5 `$5642–$572A` | RLE PNGs |
| **Dungeon Item Menu (`$C125=2/3`)** | `gfx/tier3/bank6_screen_tiles/b6_item_menu_bg_tiles_en.png`, `b6_item_menu_obj_8140.png`, `gfx/tier3/bank6_screen_tilemaps/b6_item_menu_bg_tilemap.json` | B6 `$45AB`, `$4AE7`, `$4D97` | RLE PNG + Tilemap |
| **Dungeon Pause Menu & Visited Floor Map** | `gfx/tier3/bank5_screen_tiles/b5_pause_menu_bg_tiles_en.png`, `b5_pause_menu_obj_tiles.png`, `b5_floor_map_bg_tiles.png`, `b5_floor_map_obj_tiles.png`, `gfx/tier3/bank5_screen_tilemaps/b5_floor_map_bg_tilemap.json` *(Note: EN Pause tilemap `$6534` is guarded by `b5_pause_tilemap_en_overrun_quirk`)* | B5 `$617B–$6D2F` | RLE PNG + Tilemap |
| **Gold & Item Pickup Popups** | `gfx/tier3/bank6_screen_tiles/b6_pickup_popup_bg_tiles_en.png`, `b6_pickup_popup_obj_tiles.png`, `gfx/tier3/bank6_screen_tilemaps/b6_pickup_{gold,item}_tilemap.json` | B6 `$592A–$5CAB` | RLE PNG + Tilemap |
| **Game Over Screen** | `gfx/tier3/bank6_screen_tiles/b6_game_over_bg_tiles_en.png`, `b6_game_over_av1_patch.png`, `gfx/tier3/bank5_screen_tilemaps/b5_game_over_bg_tilemap.json` | B6 `$7D1B`/`$7F8C`, B5 `$7E98` | RLE PNG + Tilemap |

---

## 4. Avatars, Monsters, Items & Fonts

| Category | Extracted Asset Path(s) | Notes |
| --- | --- | --- |
| **Player Avatars (Pentaro & Hinako — Normal, Cloak, Extra)** | `gfx/tier1/bank5_avatars/{pentaro,hinako}_{normal,cloak,extra}.png` + `gfx/tier3/bank5_screen_tiles/b5_avatar_av{0,1}_overlay.png` | `sprite_8x16` layout, 100% uncompressed raw 2bpp |
| **All 26 Monster Classes (`cid=02..27`)** | `gfx/tier1/bank2_monsters/cid02_skeleton.png` .. `cid27_dragon.png` *(25 files; `cid13_salamand_and_cid18_pester.png` covers aliased `cid=13` & `cid=18`)* | `sprite_8x16` layout (`16×16`, `32×16`, `64×16`, `64×32`) |
| **Monster Names (26 entries)** | `text/en/monster_names.json` (and `text/jp/monster_names.json`) | Charmap A (`8` chars max per name) |
| **All 26 Unique Item Icons (IDs `0x01–0x1F`)** | `gfx/tier1/bank6_item_icons/item_01_heal.png` .. `item_31_shield_legend.png` | `metatile_2x2_col` (`16×16`); note `item_14_blaze.png` enforces `$53DE == 0x04` overlap invariant |
| **Item Names (32 slots)** | `text/en/item_names.json` (and `text/jp/item_names.json`) | Charmap B (`8` chars max per name) |
| **8×16 Name & Monster Font (Charmap A)** | `gfx/tier2/bank2_font_8x16/font_8x16_en.png` | `96×80` (`sprite_8x16`, 60 glyphs) |
| **8×16 Item & Config Font (Charmap B)** | `gfx/tier2/bank6_item_font_8x16/item_font_8x16_en.png` | `72×112` (`sprite_8x16`, 63 glyphs) |
| **8×8 Title & HUD Font (Charmap C)** | `gfx/tier2/bank6_title_hud_font_8x8/font_8x8_{digits,alpha}.png` | `80×8` & `136×16` |
| **Charmap Definitions** | `text/charmaps.json` | Maps Unicode text <-> byte codes for Charmaps A, B, C |

---

## 5. Quest Clear, Certificates, Crest Shrine & Endings

| Screen / Cutscene | Extracted Asset Path(s) |
| --- | --- |
| **Quest Clear Sky Fly-In & Q1–Q4 Tallies** | `gfx/tier3/bank4_screen_tiles/b4_qc_*.png`, `gfx/tier3/bank4_screen_tilemaps/b4_qc_*.json`, `gfx/tier3/bank3_tilemap_row_9922/tilemap_row_9922_en.json` |
| **Result / Continue Certificate** | `gfx/tier3/bank4_screen_tiles/b4_cert_*.png`, `gfx/tier3/bank4_screen_tilemaps/b4_cert_*.json`, `gfx/tier3/bank3_oam_templates/bank3_oam_templates_2_en.json` |
| **L6 / L10 Crest Presentation & Crest Shrine** | `gfx/tier3/bank4_screen_tiles/b4_crest_present_*.png`, `gfx/tier3/bank4_screen_tilemaps/b4_crest_present_*.json`, `gfx/tier3/bank3_screen_tiles/b3_shrine_*.png`, `gfx/tier3/bank3_screen_tilemaps/b3_shrine_*.json` |
| **Good Ending, Master Ending & Staff Roll** | `gfx/tier3/bank4_screen_tiles/b4_master_ending_*.png`, `gfx/tier3/bank4_screen_tilemaps/b4_master_ending_bg_tilemap.json`, `gfx/tier3/bank5_screen_tilemaps/b5_good_ending_bg_tilemap.json`, `gfx/tier3/bank3_screen_tiles/b3_ending_crest_tiles.png`, `gfx/tier3/bank6_screen_tiles/b6_ending_staff_extra_font.png` |
| **Command Stream Tables (Banks 3, 4, 5, 6)** | `gfx/tier3/bank{3,4,5,6}_cmd_streams/bank{3,4,5,6}_cmd_streams.json` |

---

## 6. Sound & Music Assets (`audio/`)

| Audio Asset | Extracted Path (under `scratch/extracted_assets/audio/`) | Bank & Addr | How to Edit |
| --- | --- | --- | --- |
| **Quest Clear 1-Bit PCM Voice Clip** | `audio/bank2_pcm_voice.wav` + `audio/bank2_pcm_voice.json` | B2 `$798D–$7FFF` | Edit/replace `bank2_pcm_voice.wav` (mono 8-bit or 16-bit WAV, max `12,448` samples @ `29,747 Hz`) |
| **All 114 BGM & SFX Track Slots (`0x00–0x71`)** | `audio/bank7_sound_catalog.json` | B7 `$4FB0–$5357` | Reassign slot `header_addr`/priorities/channels, or add hex byte patches in `"patches": [...]` |
| **85-Note Pitch Frequency Table** | `audio/bank7_note_freq_table.json` | B7 `$4CE6–$4D8F` | Edit 11-bit Game Boy APU period values (`0..2047`) to retune/transpose music |
| **CH3 Wave RAM Instruments (8 waves × 32 nibbles)** | `audio/bank7_waveforms.json` | B7 `$4D90–$4E2F` | Edit 4-bit sample nibbles (`0..15`) to reshape bass/lead synth timbres |
| **Volume Envelope Scripts (28 ptrs)** | `audio/bank7_envelopes.json` | B7 `$4E30–$4FB0` | Edit envelope hex scripts (preserving per-slot length) |
| **Vibrato Modulation Tables (18 ptrs)** | `audio/bank7_vibrato.json` | B7 `$5400–$54B4` | Edit vibrato hex scripts (preserving per-slot length) |
| **Percussion Note -> SFX Map (16 entries)** | `audio/bank7_percussion_map.json` | B7 `$531C–$532B` | Remap drum pattern nibbles to different SFX IDs |
| **Baseline Bank 7 Sequence Blob** | `audio/bank7_sequences_raw.bin` | B7 `$4CE6–$7CEE` | Verbatim baseline (`12,297 B`) overlaid by all JSON tables above |

For full sound ID documentation (`0x0F` Guild, `0x19` Title, `0x14–0x1C` Dungeon Themes, `0x2E` Attack, etc.), see [docs/AUDIO_PARITY_INVENTORY.md](AUDIO_PARITY_INVENTORY.md).
