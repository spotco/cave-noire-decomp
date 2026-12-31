# Cave Noire — TI-84 Plus / TI-84 Plus SE Port

Target hardware: **Real TI-84 Plus / TI-84 Plus Silver Edition** (Z80 @ 15 MHz, 96×64 1-bit monochrome T6A04 LCD, stock TI-OS — no shell or Flash-App signing required).

## Architecture (Real TI-84 Plus / SE Hardware Compliant)

- **`CAVENOIR.8xp`** (`4,587 B`, strictly `<= 8,192 B` stock TI-OS `Asm()` limit):
  - **Resident Kernel** (`$9D95..$AF7F`): Z80 startup & hardware HAL (`src/crt0_ti84.s` — 15 MHz mode, dynamic `$AF80..$BFFF` `4,224 B` overlay window allocation via `_EnoughMem`/`_InsertMem` and cleanup via `_DelMem`, 15 MHz-safe T6A04 LCD fastCopy, Port `$01` keypad, carry-safe multi-page `_FlashToRam` AppVar reader, `CNSAVE` persistence, Port `$00` 1-bit SFX, calibrated 1 ms delay, clean `CLEAR` exit restoring 6 MHz + `apdAble` + `IY=$89F0` + `EI`) + direct-linked kernel (`src/cn_kernel.c`).
  - **Swappable Overlay Window** (`$AF80..$BFFF`, `4,224 B` max per overlay, strictly `< $C000` Port `$25` RAM execution limit): 9 focused C99 overlays (`ov0_menus_a` … `ov8_auto`) loaded on demand from Flash-archived `CNDATA.8xv` (< 1.5 ms per swap), including 15-second inactivity **Auto Mode** (`ov8_auto.c`).
  - **Zero extra `userMem` spent on game state**: uses standard TI-83+/84+ safe RAM (`plotSScreen $9340` framebuffer, `appBackUpScreen $9872` `CnState`, `saveSScreen $86EC` nibble-packed 12-room `CnFloor` + cached theme tiles, `statVars $8A3A` scratch & kernel `_DATA`/`_BSS`).
- **`CNDATA.8xv`** (`~35.5 KB`, archived in Flash → **0 B user RAM**): packs all 4 dungeon themes, Pentaro & Hinako M/F sprites & portraits, all 26 monsters at true cell footprints (`1×1`, `2×1`, `1×2`, `2×2`) × 2 idle frames, all 27 item icons, UI/HUD icons, 4×5 & 3×5 fonts, 8 screen illustrations, authentic Konami Bank 2 monster stats & 7×16 combat tables, strings, and all 9 compiled Z80 overlays.
- **`CNSAVE`** (`64 B` RAM AppVar, created automatically): persists hero gender, custom name, SFX preference, Auto Mode preference, and per-quest/per-level clear counts & unlocks across sessions.

## Controls (TI-84 Plus / SE Keypad)

| TI-84 Key | Action |
|---|---|
| `▲ ▼ ◄ ►` | Move / Melee Attack / Navigate Menus & Aim Cursor |
| `2ND` (`A`) | Confirm / Interact (Stairs, Exit, Warp, Chest, Fairy Cage, Pickup) |
| `ALPHA` (`B`) | Open Item Menu / Cancel / Backspace |
| `ENTER` (`START`) | Pause Menu (Floor Minimap, Character Sheet, SFX Toggle, Auto Toggle, Quit to Guild) |
| `MODE` (`SELECT`) | Wait 1 Turn / Toggle Hero Gender (M/F) / Toggle Enhanced Title / Cycle Item Action |
| `CLEAR` | Clean Exit to TI-OS (restores 6 MHz, APD, `IY`, and interrupts) |

## Directory Layout

- [`design/`](./design/README.md) — Council-approved visual design packet (`01_start_and_guild.png` … `07_atlas_all_26_enemies.png`).
- `assets/` — Editable 1-bit PNG source art + `catalog.json`.
- `include/` — Portable C99 headers (`cn_ti84.h`, `ti84_lcd.h`, `ti84_input.h`, `ti84_assets.h`).
- `src/` — Complete TI-84 C99 + Z80 ASM port (`crt0_ti84.s`, `ov_entry.s`, `cn_kernel.c`, `ov0_menus_a.c` … `ov8_auto.c`, `ti84_lcd.c`).
- `tests/` — Native desktop C99 unit tests (`test_ti84_lcd.c`).
- `tools/` — Local `spotco/ti84asm` path resolver (`ti84_paths.py`), asset packer (`pack_cndata.py`), TI-83F `.8xp`/`.8xv` builder (`ti8x_pack.py`), full Z80 build pipeline (`build_port.py`), cycle-accurate Z80 + T6A04 + TI-OS bcall emulator harness (`emu_ti84.py`), interactive live desktop emulator (`play_ti84.py`), and automated QA suites (`test_cp1_menus.py`, `test_cp2_dungeon.py`, `test_cp3_full.py`, `test_auto_mode.py`).

## Build, Test & Install on a Real TI-84 Plus / SE

No downloadable binaries (`spasm.exe`, `.8xp`, `.8xv`, ROMs) are checked in. Point `ti84/config.local.json` (or `TI84ASM_DIR`) at your local [`spotco/ti84asm`](https://github.com/spotco/ti84asm) checkout, and ensure SDCC (`-mz80`) is on `PATH` (via `. E:\decomp\env.ps1`).

```powershell
# 1. Build CAVENOIR.8xp (<= 8,192 B) + archived CNDATA.8xv
. E:\decomp\env.ps1
E:\dev\ti84asm\.venv\Scripts\python.exe ti84\tools\build_port.py

# 2. Run all 4 cycle-accurate Z80 emulator test suites (Menus, Dungeons/Combat, Items/Endings/Flash, Auto Mode)
E:\dev\ti84asm\.venv\Scripts\python.exe ti84\tools\test_cp1_menus.py
E:\dev\ti84asm\.venv\Scripts\python.exe ti84\tools\test_cp2_dungeon.py
E:\dev\ti84asm\.venv\Scripts\python.exe ti84\tools\test_cp3_full.py
E:\dev\ti84asm\.venv\Scripts\python.exe ti84\tools\test_auto_mode.py

# 3. Play interactively on desktop (Tkinter live Z80 emulator)
E:\dev\ti84asm\.venv\Scripts\python.exe ti84\tools\play_ti84.py

# 4. Run native desktop C99 unit tests
cd ti84 && make test-native

# 5. Transfer & run on a real TI-84 Plus / SE over USB (using spotco/ti84asm's ti84usb.py)
E:\dev\ti84asm\.venv\Scripts\python.exe E:\dev\ti84asm\tools\ti84usb.py send ti84\build\CNDATA.8xv --archive
E:\dev\ti84asm\.venv\Scripts\python.exe E:\dev\ti84asm\tools\ti84usb.py send ti84\build\CAVENOIR.8xp --ram
E:\dev\ti84asm\.venv\Scripts\python.exe E:\dev\ti84asm\tools\ti84usb.py run CAVENOIR --asm
```
