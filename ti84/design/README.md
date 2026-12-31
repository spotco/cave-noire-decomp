# Cave Noire — TI-84 Plus / SE (96×64 1-Bit) Approved Asset Design Packet

Approved visual specification for the TI-84 Plus / TI-84 Plus SE port (`96×64` 1-bit monochrome T6A04 LCD).
Unanimously approved by the 3-model visual review council (**AGY Neon**, **AGY Carbon**, **Grok 4.7**) and verified bit-exact via `CAVEN84.8xp` in `spotco/ti84asm`'s Z80 + T6A04 LCD emulator.

## 1. Game Start, Character Select (M/F) & Guild Screen
![01 - Game Start, Character Select & Guild Screen](./01_start_and_guild.png)

## 2. Dungeon Select (Overworld Map & Scroll) & 4-Item Blessing Tree Start
![02 - Dungeon Select & 4-Item Blessing Tree Start](./02_dungeon_select_and_tree.png)

## 3. In-Game Screens — All 4 Dungeon Themes (`10×8` Room + `16×64` HUD)
![03 - In-Game Dungeons (All 4 Themes + 16x64 HUD)](./03_dungeons_all_4_themes.png)

## 4. Item Menu, Pause Menu, Character Sheet, Floor Minimap, Pickup & Guild Stats
![04 - Item Menu, Pause Menu, Stats, Minimap & Pickup](./04_menus_and_overlays.png)

## 5. Progression & Endings (Quest Clear, Result Certificate, Crest Shrine, Game Over)
![05 - Quest Clear, Result Certificate & Crest Shrine](./05_progression_and_endings.png)

## 6. Atlas: Heroes (M/F), All 27 Item Icons, All 4 Dungeon Themes & UI Icons
![06 - Atlas: Heroes, Items, Themes & UI Icons](./06_atlas_heroes_items_tiles.png)

## 7. Atlas: All 26 Enemy Sprites (True Cell Footprints, 2 Idle Frames)
![07 - Atlas: All 26 Enemy Sprites](./07_atlas_all_26_enemies.png)

---

## Screen Geometry & Memory Budget

- **Dungeon Viewport**: `10×8` cells of `8×8` px (`80×64` px) + `16×64` px right-hand HUD = **`96×64` exact**.
- **True Monster Footprints**: `1×1` → `8×8` (15 classes), `2×1` → `16×8` (3 classes), `1×2` → `8×16` (2 classes), `2×2` → `16×16` (6 bosses).
- **Core 1-Bit Asset ROM/RAM Budget** (`1,964 B` total):
  - 4 Dungeon Themes (`4 × 16 × 8×8`): `520 B`
  - Player Heroes M/F (`20 × 8×8` + `4 × 16×16`): `288 B`
  - All 26 Enemies (`2` frames each + metadata): `940 B`
  - All 27 Item Icons (`8×8`): `216 B`
