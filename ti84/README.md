# Cave Noire — TI-84 Plus / TI-84 Plus SE Port

Target hardware: **TI-84 Plus / TI-84 Plus Silver Edition** (Z80 @ 15 MHz, 96×64 1-bit monochrome T6A04 LCD).

## Directory Layout (Ready for C Port from `../c_src/`)

- [`design/`](./design/README.md) — Council-approved visual design packet (`01_start_and_guild.png` … `07_atlas_all_26_enemies.png`).
- `assets/` — Hand-crafted editable 1-bit PNG source art (4 dungeon themes × 16 tiles, Pentaro & Hinako M/F sprites & portraits, all 26 enemies at true footprints, all 27 item icons, UI icons, and screen art).
- `include/` — Portable C99 headers for the TI-84 port (`ti84_lcd.h`, `ti84_input.h`, `ti84_assets.h`).
- `src/` — Portable C99 TI-84 port implementation (`ti84_lcd.c` 96×64 1bpp framebuffer HAL, ready for game frontends linking against `../c_src/`) + runnable Z80 scene previewer (`preview.asm`).
- `tests/` — Native desktop C99 unit tests (`test_ti84_lcd.c`) matching `c_src/Makefile` conventions.
- `tools/` — Local `spotco/ti84asm` path resolver (`ti84_paths.py`), `osphoto` art/packet scripts (`author_pixel_art.mjs`, `render_packet.mjs`), dual Z80/C99 asset compiler (`build_assets.py`), and hardware emulator verifier (`verify_ti84.py`).

## Screen Scale & Memory Budget

- **Dungeon Gameplay**: `10×8` room grid at `8×8` px/cell (`80×64` px) + `16×64` px right-hand HUD = **`96×64` exact**.
- **True Multi-Cell Monster Footprints**: `1×1` → `8×8` (15 classes), `2×1` → `16×8` (3 classes), `1×2` → `8×16` (2 classes), `2×2` → `16×16` (6 bosses).
- **Core 1-Bit Asset Budget**: `1,964 B` total across all 4 dungeon themes, both heroes, all 26 monsters (2 frames each), and all 27 item icons.

## Toolchain Setup (No Checked-In Binaries)

This folder does **not** commit `spasm.exe`, `.8xp` binaries, calculator ROM dumps, or Wabbitemu. Instead it links locally to a checkout of [`spotco/ti84asm`](https://github.com/spotco/ti84asm):

1. Clone and set up `spotco/ti84asm` locally (see its README for `tools/spasm.exe` and `.venv`).
2. Configure the local path using either:
   - Copy `ti84/config.example.json` → `ti84/config.local.json` (gitignored) and set `"ti84asm_dir"`, **or**
   - Set environment variable `TI84ASM_DIR=E:\dev\ti84asm`.
3. Verify toolchain resolution:
   ```powershell
   python ti84/tools/ti84_paths.py
   ```

## Build, Test & Emulate

```powershell
# 1. Generate both Z80 .inc and C99 gen/cn_assets_ti84.c asset tables
python ti84/tools/build_assets.py

# 2. Run native desktop C99 unit tests (96x64 1bpp HAL + generated C asset tables)
cd ti84 && make test-native

# 3. Assemble & verify runnable CAVEN84.8xp bit-exact on ti84asm's Z80 + T6A04 emulator
E:\dev\ti84asm\.venv\Scripts\python.exe ti84\tools\verify_ti84.py

# 4. Regenerate editable PNGs & ti84/design/ packet sheets via osphoto
osphoto session start --name ti84 --hidden --json
osphoto run ti84/tools/author_pixel_art.mjs --session ti84 --json
osphoto run ti84/tools/render_packet.mjs --session ti84 --json
osphoto session stop ti84 --json
```
