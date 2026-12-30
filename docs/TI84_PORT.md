# Cave Noire -> TI-84 Plus / SE (`E:\dev\ti84asm`) Asset Pipeline & Build Guide

This document describes how Cave Noire's extracted Game Boy assets (`160×144`, 2bpp 4-shade)
are automatically re-interpreted for the **TI-84 Plus / TI-84 Plus Silver Edition**
(`96×64`, 1bpp monochrome T6A04 LCD, 15 MHz Z80) and built into a runnable `.8xp` program
(plus the roadmap to a multi-page `.8xk` Flash App consuming the portable C99 `cn_core`).

---

## 1. Screen & Asset Re-Interpretation Mapping

| Asset Class | Game Boy DMG (`160×144` 2bpp) | TI-84 Plus SE (`96×64` 1bpp) | Generated `.inc` (`E:\dev\ti84asm\include\cavenoire_assets\`) | Size |
| --- | --- | --- | --- | ---: |
| **Title Screen** | `160×144` (Bank 2 logo + Bank 5 map + Row-17 credit + optional Row-9 `Enhanced`) | `96×64` full-screen 1bpp (Bayer-dithered logo + `"PUSH 2ND"` + `"gh spotco@"` / `"cave-noire-decomp"`, plus inverted `"ENHANCED"` badge under `-DCAVE_NOIRE_ENHANCED`) | `cn_title.inc` | `768 B` |
| **Dungeon Room (`10×8` grid)** | `10×8` of `16×16` tiles (`160×128`) + `160×16` bottom HUD | **`10×8` of `8×8` tiles (`80×64`) + `16×64` right-hand HUD** (`= 96×64` exact fit!) | `cn_themes.inc` (4 themes × 8 tiles) | `264 B` |
| **Monsters (all 26 classes)** | `16×16` .. `32×32` 2bpp (`tier1/bank2_monsters/*.png`) | Half-scale `8×8` 1bpp, 2 idle animation frames per monster (`cid=02..27`) | `cn_monsters.inc` | `416 B` |
| **Player Avatars** | `Pentaro` & `Hinako` (Normal + Cloak, 4 dirs, `16×16`) | `8×8` 1bpp (all 4 facing directions × 4 avatar sheets) | `cn_avatars.inc` | `128 B` |
| **Item Icons (all 26 unique)** | `16×16` `metatile_2x2_col` (`tier1/bank6_item_icons/*.png`) | `8×8` 1bpp (dark-preserving 2×2 pooling) | `cn_items.inc` | `208 B` |
| **UI / HUD Font** | `8×8` & `8×16` Game Boy fonts | Compact `4×5` uppercase/digit/symbol font (`ASCII $20..$5F`) | `cn_font_4x5.inc` | `320 B` |
| **Text Strings** | `src/assets/text/en/*.json` | Null-terminated Z80 `.db` tables + pointer arrays (heroes, 26 monsters, 26 items) | `cn_strings.inc` | `~550 B` |
| **Audio (Bank 2 PCM)** | Bank 2 `$799D–$7FB0` 1-bit PCM voice (`1,556 B`) | Directly 1-bit compatible with TI-84 2.5mm link-port (`out ($00), a`) bit-banging! | `cn_pcm_voice.inc` *(optional)* | `1,556 B` |

**Total Core Graphics Footprint:** **`2,104 bytes`** — easily fits inside a TI-84 Plus `.8xp` RAM program (`~24 KB` user RAM)!

---

## 2. Step-by-Step Build & Test Workflow

### Step A — Extract (or Edit) Cave Noire Assets
```powershell
. E:\decomp\env.ps1
python tools/asset_workspace.py --extract --lang en --out scratch/extracted_assets
# (Optional) Edit any PNG/JSON under scratch/extracted_assets/ (e.g. with osphoto)
```

### Step B — Re-Interpret & Export Assets to `E:\dev\ti84asm`
```powershell
python tools/export_assets_ti84.py `
  --assets scratch/extracted_assets `
  --out E:\dev\ti84asm\include\cavenoire_assets `
  --preview E:\dev\ti84asm\build\cavenoire_preview
```
This writes all `.inc` files + `cn_assets_manifest.json` + zoomed preview PNGs (`title_96x64_std.png`, `title_96x64_enhanced.png`, `sprites_8x8_sheet_3x.png`).

### Step C — Assemble the TI-84 Plus `.8xp` Program
```powershell
# Standard build (always includes "gh spotco@cave-noire-decomp" on title screen):
E:\dev\ti84asm\build.ps1 src\cavenoir.asm

# Enhanced build (-DCAVE_NOIRE_ENHANCED -> adds "ENHANCED" badge on title screen):
E:\dev\ti84asm\tools\spasm.exe -DCAVE_NOIRE_ENHANCED `
  -I E:\dev\ti84asm\include `
  E:\dev\ti84asm\src\cavenoir.asm `
  E:\dev\ti84asm\build\CAVENOIE.8xp
```

### Step D — Emulate & Capture Real 96×64 LCD Screenshots (No Calculator Needed)
```powershell
E:\dev\ti84asm\.venv\Scripts\python.exe tools/test_ti84_cavenoir.py
```
This drives `E:\dev\ti84asm\tools\emu_run.py`'s cycle-accurate Z80 + T6A04 emulator through:
- Screen 0: Title Screen (both standard & `CAVE_NOIRE_ENHANCED` builds),
- Screen 1: Live `10×8` Dungeon Room + `16×64` Right HUD (walking avatar + cycling themes),
- Screen 2: Asset Gallery (browsing monsters & items),
- Clean `CLEAR` exit back to TI-OS (`PC == 0x0000`, 6 MHz restored, interrupts re-enabled).

### Step E — Send & Run on a Real TI-84 Plus / SE Over USB
```powershell
E:\dev\ti84asm\build.ps1 src\cavenoir.asm -Send -Run
```

---

## 3. Scaling to Full Playable Cave Noire on TI-84 Plus SE (Multi-Page `.8xk` Flash App)

The portable C99 core (`c_src/cn_core.c`, `dungeon_engine.c`, `combat_monsters.c`, `items_sram.c`, `player_world.c`, `game_turn.c`, `menu_logic.c`, `cn_data.c`) is already **100% GBDK-free** and uses **`~2,018 B` of RAM** (`GameModel` struct) — well within the TI-84 Plus SE's `24 KB` user RAM (and `96 KB` extra RAM pages)!

Because compiled Z80 code for the full gameplay engine (`~30–40 KB`) exceeds the TI-84 Plus OS's `8,811 B` RAM execution limit for unsigned `.8xp` programs:
1. **Compile `cn_core` for Z80:** Use `sdcc -mz80` (already bundled at `E:\decomp\tools\gbdk\bin\sdcc.exe`!) with bank switching across 2–3 `16 KB` Flash App pages (`$4000–$7FFF`, mapped via port `$06`).
2. **Link with TI-84 Hardware Frontend (`cavenoir.asm`):** Keep the Z80 LCD `fastCopy`, key matrix scanner (`port $01`), and `cavenoire_assets/*.inc` renderer on Page 0 (`$4000–$7FFF`), calling `cn_game_step()` on keypresses and storing the 512-byte Konami SRAM save inside a TI-OS **AppVar** (`CAVENOIR.8xv`).
3. **Package & Sign as `.8xk` Flash App:** Assemble the TI-83+/84+ Flash App header (`$80, $0F` master field, `rabbitsign` / `spasm` multi-page app signing) and transfer via `ti84usb.py` (which already recognizes `0x24: FlashApp`).
