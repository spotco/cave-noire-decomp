# Cave Noire — C Port Module & Asset Map

This document maps the 128 KB Game Boy disassembly (`src/`) and extracted data assets (`src/assets/`) onto the planned GBDK-2020 C codebase (`c_src/`).

Because the Aeon Genesis English translation (`cavenoire.ips`) modifies **0 bytes of executable CPU code**, `src/` (RGBDS ASM) builds bit-identical **EN** (`make` / `make en`, MD5 `9cf7725b41ee950f58c33e060718c2cf`) and **JP** (`make jp`, MD5 `10d92861e262069ce31559e12b927aa0`) ROMs from the same code and separated assets. The C port therefore ports **only Konami's game logic** and imports `src/assets/en/` + `src/assets/common/` directly as banked `const uint8_t[]` arrays.

---

## 1. ROM Bank Architecture (Current Disassembly)

| Bank | Address Range | Role | Code vs. Data | Localized EN Assets |
|---|---|---|---|---|
| **Bank 0** | `$0000–$3FFF` | Core engine, interrupts, RLE/GFX loader, dungeon gen, movement/targeting | Executable ASM (`bank_000.asm`) | None (0 bytes changed) |
| **Bank 1** | `$4000–$7FFF` | Monsters, items, combat, menus, transitions, endings, item placement | Executable ASM (`bank_001.asm`) + 3 `INCBIN` data tables | `bank1_hud_oam.bin`, `bank1_default_names.bin`, `bank1_sprite_text_oam.bin` |
| **Bank 2** | `$4000–$7FFF` | Game tables, 8×16 font, 98-byte PCM voice player | 98 B code (`PlayPcmVoiceSample` `$792B–$798C`) + `INCBIN` data | `bank2_font_8x16.rle` |
| **Bank 3** | `$4000–$7FFF` | Monster names, OAM templates, UI tiles, tiny OAM/name copy helpers | 297 B code (`$6C47–$6C68`, `$6DD1–$6ED7`) + `INCBIN` data | `bank3_monster_names.bin`, `bank3_oam_templates_{1,2}.bin`, `bank3_tilemap_row_9922.bin`, `bank3_ui_tiles.bin` |
| **Bank 4** | `$4000–$7FFF` | Screen/dialogue RLE graphics & command streams | **100% pure data** (`INCBIN`) | `bank4_screen_gfx.bin` |
| **Bank 5** | `$4000–$7FFF` | Screen/menu RLE graphics & tilemaps | **100% pure data** (`INCBIN`) | `bank5_screen_gfx.bin` |
| **Bank 6** | `$4000–$7FFF` | Item names + screen/menu RLE graphics & tilemaps | **100% pure data** (`INCBIN`) | `bank6_item_names.bin`, `bank6_screen_gfx_{1,2}.bin` |
| **Bank 7** | `$4000–$7FFF` | Konami sound driver, BGM/SFX data, animated dungeon tiles | Sound code (`Bank7_4014_InitSoundDriver`, `Bank7_40DC_UpdateSoundDriver`, `Jump_007_4acf`) + data | None (0 bytes changed) |

---

## 2. Planned C Module Inventory (`c_src/`)

### Phase 2 (Skeleton + First Rendered English Screen)

| Planned C File | Source ASM Range(s) | Key Routines & Responsibilities |
|---|---|---|
| `c_src/wram.h` | `bank_000.asm` WRAM sections + `RAM-Map.md` | Shared structs (`SystemState`, `PlayerQuestState`, `RoomCombatState`, `MonsterSlot[36]`, `OamEntry[40]`). **Drafted in Step 1.** |
| `c_src/assets_*.c` | `src/assets/en/*` & `src/assets/common/*` | Auto-generated banked `const uint8_t[]` arrays exported directly from `src/assets/` (no IPS, no hand-copied bytes). |
| `c_src/core.c` | Bank 0 `$0000–$04FF` | Boot (`$0150`), VBlank/LCDC/Timer interrupts (`$0040–$00D4`), `hOamDma` (`$FF90`), joypad polling (`$02CD`), BCD math (`$0374–$03B7`), 16-bit multiply/divide (`$03CF–$0419`), LCG RNG (`$0456–$04A9`), OAM triple-buffer rotation (`$030A–$0321`). |
| `c_src/gfx_loader.c` | Bank 0 `$0E00–$0EFE`, `$16F9–$1FFF` | Palettes/LCD helpers, `ExecuteCommandStream` (`$16F9`), `DecodeTileDataByMode` (`$1795`), `DecompressRle` (`$1894` — literal/repeat + `$80` 1bpp-to-2bpp plane modes), screen/tilemap loaders calling Banks 4–6. |
| `c_src/hud_oam.c` | Bank 0 `$1415–$1603`, Bank 3 `$6C47–$6C68`, `$6DD1–$6ED7` | Shadow OAM template copying, player name rendering (`DrawPlayerNameAndHudOam`), floor banner & quest objective HUD sprites. |

### Phase 3.1 — Menus & Game Flow

| Planned C File | Source ASM Range(s) | Key Routines & Responsibilities |
|---|---|---|
| `c_src/game_state.c` | Bank 0 `$0500–$0DFF` | Outer scene state machine (`Call_000_05de_GameStateUpdate`), `MainStateDispatch`, floor transitions, exit door trigger, game-over flow. |
| `c_src/menus.c` | Bank 1 `$5D70–$6900`, Bank 0 `$0EF0–$1048` | Title/options (`Bank1_6487`), Guild menu (`Bank1_6231`), Name entry (`Bank1_62DC`, `Bank1_6456_SetDefaultPlayerNameIfBlank`), Quest/Level select (`Bank1_5F7D`, `$1034` target lookup), Confirmation scroll, Camp/Status menu (`Bank1_5E88`, `Call_001_5d75_RefreshCampMenu`), SRAM save/load (`$A000`). |
| `c_src/cutscenes.c` | Bank 1 `$6902–$743E` | Quest intro animations (`Bank1_6B95`), floor transition banner (`Bank1_7290`, `Bank1_73C9`), result screen (`Bank1_70AE`), quest endings (`Bank1_6F8B`, `Bank1_7177`). |

### Phase 3.2 — Dungeon Engine

| Planned C File | Source ASM Range(s) | Key Routines & Responsibilities |
|---|---|---|
| `c_src/dungeon_gen.c` | Bank 0 `$2300–$2B00`, Bank 1 `$743F–$78FF` | Floor/room layout generation (`$C300` 9-room grid, `$C430` 8×8 rotation/mirroring), boundary scanning (`$2800–$29FF`), stairs/exit/warp/fairy-cage placement, weighted floor item population (`Bank1_743F_GenerateFloorItems`, `Call_001_75a8_RollWeightedItemType`). |
| `c_src/room_render.c` | Bank 0 `$2000–$23FF`, `$2B00–$2FFF` | Room BG tilemap copy queue (`$D100`), 2×2 tile block drawing, HUD HP/objective digit rendering (`$2B5D`, `$2B72`), fog-of-war/darkness reveal, tile animations (`$D700–$D8FF`). |

### Phase 3.3 — Player & World Interaction

| Planned C File | Source ASM Range(s) | Key Routines & Responsibilities |
|---|---|---|
| `c_src/player.c` | Bank 0 `$3000–$3FFF`, Bank 1 `$4000–$413B` | Turn-based movement & collision (`$c125`/`$c126` state machines), targeting cursor (`$3C00–$3FFF`), stairs descent, floor cracks (double-tap jump), lava, secret walls (`$C20F` bitmask + `Bank1_4031_CheckNorthSouthNeighborWalls`), room warps (`Call_001_408a_WarpToOtherRoom`). |

### Phase 3.4 — Monsters, Combat & Items

| Planned C File | Source ASM Range(s) | Key Routines & Responsibilities |
|---|---|---|
| `c_src/monsters.c` | Bank 1 `$413C–$4D60`, `$7900–$7FFF`, Bank 0 `$10AB–$13FF` | 36-slot `$C5C0` monster array, Bank 2 `$5EA2` class stat lookup, replacement classes, multi-tile (4-OAM) rendering, minimap (`Jump_001_4b95_UpdateMinimap`), monster turn loop (`Bank1_4D12`), `$0F` AI state dispatcher (`$7C00–$7FFF`). |
| `c_src/combat.c` | Bank 1 `$5800–$5D70` | `Call_001_5c00_CalculateDamage`, attack/defense staging (`$5C47`, `$5C75`), effective stats with sword/shield/temp bonuses (`$5CF3`, `$5D0E`), hit animation (`Bank1_58EE`), kill/drop rolls, quest objective progress increments. |
| `c_src/items.c` | Bank 1 `$4D60–$57FF` | 8-slot inventory (`Call_001_4e5a_CountInventoryItems`, `Call_001_4e7a_CompactInventory`), pickup/gold roll (`$50DF`), `Call_001_5190_ItemUseEffectDispatch` for all 30 items (Heal, Antidote, Fire, Stairs, Boulder, Cloak, Flight, Lamplit, Change, Kagi/Key, Swords, Shields, etc.). |

### Phase 3.5 — Sound & Voice

| Planned C File | Source ASM Range(s) | Key Routines & Responsibilities |
|---|---|---|
| `c_src/audio.c` | Bank 7 (`$4014`, `$40DC`, `$4ACF`), Bank 2 `$792B–$798C` | Sound init/tick/SFX bridge (`Bank7_4014_InitSoundDriver`, `Bank7_40DC_UpdateSoundDriver`, `Jump_007_4acf`) + 1-bit wave-RAM PCM playback (`PlayPcmVoiceSample`). Can wrap Bank 7 verbatim first, then optionally replace/port last. |

---

## 3. Notes for Step 2 (GBDK-2020 Porting)

- **ROM banking:** The original ROM is 128 KB (8 banks, MBC1). Compiled SDCC/GBDK-2020 C code will need extra code banks; configure GBDK for **256 KB or 512 KB MBC1/MBC5** so C code and extracted EN asset banks have generous headroom.
- **Oracle testing:** Keep `src/game.gb` (bit-identical English RGBDS build) intact alongside `c_src/`. Use `tools/tile_grid.py` and PyBoy/Gearboy to compare C behavior against `src/game.gb` per subsystem.
- **Remaining unaligned raw calls in `bank_000.asm`:** 24 lines were intentionally left untouched by `tools/symbolize_calls.py` (mis-decoded inline jump-table data bytes plus 3 misaligned entry targets `$207F`, `$307D`, `$67B0` where a preceding data byte overlaps the instruction stream in `mgbdis`). All 150 clean executable cross-bank and HRAM calls are now symbolized.
