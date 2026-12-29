# Cave Noire — Asset Humanization Guide

This document tracks the build-time humanization of Cave Noire's separated ROM assets
(`src/assets/{common,en,jp}/`) into editable, version-controlled, human-readable source
files under `src/assets/` with **zero runtime overhead** and **100% byte-identical ROM output**.

---

## Step 4.1 — Name Table Encoding & Deterministic Charmap Tooling

### Architecture & Zero-Runtime-Overhead Guarantee

All text encoding happens strictly at build time in Python (`tools/text_assets.py`) before
`tools/export_assets_c.py` emits `c_src/gen/assets_bank*.c`:

```text
src/assets/text/charmaps.json
src/assets/text/{en,jp,common}/*.json
        │
        ▼  (build time: tools/text_assets.py)
  Exact ROM byte arrays
        │
        ▼  (tools/export_assets_c.py -> c_src/gen/assets_bank{1,2,3,6}.c)
  GBDK-2020 C ROM banks (0 extra ROM bytes, 0 extra WRAM bytes, 0 extra CPU cycles)
```

Because `c_src/gen/assets_bank*.c` receives the exact same static `const uint8_t` byte arrays
at the exact same bank offsets (`$4000–$7FFF`), rebuilding all three C ROM targets
(`cave_noire_c.gb`, `cave_noire_c_deterministic.gb`, `cave_noire_c_autoplay.gb`) emits
**100% byte-identical ROM images** (exact SHA-256 preserved, `21/21` curated replays pass at
`--strict-identity`), and `cd src && make verify` remains bit-identical for both EN
(`9cf7725b41ee950f58c33e060718c2cf`) and JP (`10d92861e262069ce31559e12b927aa0`).

---

### The 3 Cave Noire Charmaps (`src/assets/text/charmaps.json`)

Every codepoint below was verified directly against the decompressed 2bpp Game Boy font
bitmaps in `src/assets/{common,en,jp}/`:

#### 1. Charmap A — `bank2_font_8x16` (Bank 2 `$44A6`, 60 × `8×16` glyphs `$00–$3B`, pad `$3A`)
Used by player default names (`Bank 1 $6477`) and monster names (`Bank 3 $6AF5`).

| Variant | Charmap ID | Source Font Asset | Codepoints | Notes |
| --- | --- | --- | --- | --- |
| **EN** | `charmap_a_en` | `src/assets/en/bank2_font_8x16.rle` | `$00–$19` `A–Z`, `$1A–$33` `a–z`, `$34` `.`, `$35` `!`, `$3A` `' '` (pad), `$3B` `[END]` | Aeon Genesis EN font replacement (`$36–$39` blank/unused). |
| **JP** | `charmap_a_jp` | `src/assets/jp/bank2_font_8x16.rle` | `$00–$25` `ア..ヨ`, `$26–$27` `ワ ヲ`, `$28–$2D` `ラ..ン`, `$2E–$36` `ァ..ョ`, `$37` `゛`, `$38` `゜`, `$39` `ー`, `$3A` `' '` (pad), `$3B` `[オワリ]` | Original Konami katakana font (RLE stream spans `$44A6–$48AB`). Note Konami orders `ワ($26)/ヲ($27)` **before** `ラ..ロ($28–$2C)`. Voiced/semi-voiced kana are stored as explicit 2-byte sequences (`base + ゛/゜`), preserving exact 8-tile width losslessly. |

#### 2. Charmap B — `bank6_item_font_8x16` (Bank 6 `$45F1`, 63 × `8×16` glyphs `$00–$3E`, pad `$3F`)
Used by item names (`Bank 6 $4F13`) and Config menu sprite-text OAM (`Bank 1 $6896`, where `OAM tile = 0x80 + code * 2`).

| Variant | Charmap ID | Source Font Asset | Codepoints | Notes |
| --- | --- | --- | --- | --- |
| **EN** | `charmap_b_en` | `src/assets/en/bank6_screen_gfx_1.bin` (`+$0163`) | `$00–$06` `A–G`, `$07–$0D` `I–O`, `$0E–$17` `Q–Z`, `$18–$31` `a–z`, `$32` `!`, `$33` `?`, `$34` `[SWORD]`, `$35` `[SHIELD]`, `$3C` `H`, `$3D` `P`, `$3E` `.`, `$3F` `' '` (pad) | Aeon Genesis EN font preserves Konami's `H=$3C` and `P=$3D` slots (originally for `"HPのもと"`), omitting `H`/`P` from `$00–$17`. `$36–$3B` are blank/unused. |
| **JP** | `charmap_b_jp` | `src/assets/jp/bank6_screen_gfx_1.bin` (`+$0163`) | `$00–$2D` mixed hiragana + in-place katakana (`$0A=コ`, `$10=ル`, `$16=ト`, `$1A=オ`, `$24=カ`, `$25=ス`, `$26=っ`, `$2C=ゃ`), `$2E–$3B` `ラ ッ キ チ ェ ン シ フ ァ ゛ ゜ ー イ ヤ`, `$3C` `H`, `$3D` `P`, `$3E` `。`, `$3F` `' '` (pad) | Original Konami mixed hiragana/katakana item & Config menu font; explicit 2-byte `゛`/`゜` voiced kana (`コ゛ールト゛`, `と゛くけし`, `もと゛る`). |

#### 3. Charmap C — `bank6_title_8x8` (Bank 6 `$401C`/`$4070`, shared EN/JP, `8×8`, pad `$00`)
Loaded by Bank 6 `$4000` command stream (`$401C` → VRAM `$9100` tiles `$10–$19`; `$4070` → VRAM `$91A0` tiles `$1A–$3B`).

| Variant | Charmap ID | Source Font Asset | Codepoints | Notes |
| --- | --- | --- | --- | --- |
| **Common** | `charmap_c_common` | `src/assets/common/bank6_head.bin` | `$00` `' '`, `$10–$19` `0–9`, `$1B–$34` `A–Z`, `$35` `.`, `$36` `!`, `$37` `[1]`, `$38` `[9]`, `$39` `©`, `$3A` `[B]`, `$3B` `[F]` | Shared between JP and EN ROMs. Styled `[1]`/`[9]` and `[B]`/`[F]` occupy distinct tile indices from standard `1`/`9`/`B`/`F`. |

---

### Humanized Table Inventory & Round-Trip Provenance (Step 4.1)

All 9 humanized source tables encode byte-for-byte identically to their tracked binary counterparts:

| Source File (`src/assets/text/`) | Target Binary (`src/assets/`) | Bank & GB Addr | Size | Charmap | Provenance | Verified SHA-256 |
| --- | --- | --- | ---: | --- | --- | --- |
| `en/default_names.json` | `en/bank1_default_names.bin` | Bank 1 `$6477–$6486` | 16 B | `charmap_a_en` | EN translation (`Pentaro`, `Hinako`) | `c9a226790e0329b80dad12550761c4ae875a1bfe48624d06295e6a42502a7e79` |
| `jp/default_names.json` | `jp/bank1_default_names.bin` | Bank 1 `$6477–$6486` | 16 B | `charmap_a_jp` | Original JP (`コナミ タロウ`, `コナミ ハナコ`) | `2ff5dc27f5c42d274a2222626118d6595ff81d02e344f861c63f43f207fdec10` |
| `en/monster_names.json` | `en/bank3_monster_names.bin` | Bank 3 `$6AF5–$6BC4` | 208 B | `charmap_a_en` | EN translation (26 monsters, class IDs 2–27) | `f5e14ca2fe8a54768548326093e6cb6a9106b0db7461c8f1b9f68417442f243f` |
| `jp/monster_names.json` | `jp/bank3_monster_names.bin` | Bank 3 `$6AF5–$6BC4` | 208 B | `charmap_a_jp` | Original JP (26 monsters, class IDs 2–27) | `9752c565635649c965607705ab91ef3dcc66e2dbb38ea472796fa2f610532b57` |
| `en/item_names.json` | `en/bank6_item_names.bin` | Bank 6 `$4F13–$5012` | 256 B | `charmap_b_en` | EN translation (32 slots, IDs `$00–$1F`) | `301105ef26736975bc138dae84f71cccd2876ebdf0480cff0f9df45e20dc0eb0` |
| `jp/item_names.json` | `jp/bank6_item_names.bin` | Bank 6 `$4F13–$5012` | 256 B | `charmap_b_jp` | Original JP (32 slots, IDs `$00–$1F`) | `0f75239bcdbf9f17873de877190149988a49711e04ec746199bbd76d9d9306ad` |
| `en/config_menu_oam.json` | `en/bank1_sprite_text_oam.bin` | Bank 1 `$6896–$68D9` | 68 B | `charmap_b_en` | EN translation (17 OAM sprites: `End`, `Rename`, `Data Wipe`) | `3f8a7754ff453fabb3d1ada58a60bbb78b98bbbcda51c6c4fe64c26cc6877c4e` |
| `jp/config_menu_oam.json` | `jp/bank1_sprite_text_oam.bin` | Bank 1 `$6896–$68D9` | 68 B | `charmap_b_jp` | Original JP (17 OAM sprites: `もと゛る`, `なまえをかえます`, `をけします`) | `879c00112d7859a46b301744361af2abdc7d16dda0b762832e4d722074aa8cee` |
| `common/title_hud_strings.json` | `common/bank2_tables_pre_font.bin` `[0:39]` | Bank 2 `$4000–$4026` | 39 B | `charmap_c_common` | Shared JP/EN (`PUSH START KEY`, `[B]  [F]`, `©KONAMI [1][9][9][1]`) | `ac6b1c27bbe43c25a7c6a1a4e4c21c45b3f66341ae0d45a6356ce381f60a719f` |

---

### Build Pipeline & CLI Usage

- **Verify all 9 tables byte-for-byte + lossless round-trip:**
  ```bash
  python tools/text_assets.py --verify
  ```
- **Inspect human-readable decoded tables:**
  ```bash
  python tools/text_assets.py --dump --lang en
  python tools/text_assets.py --dump --lang jp
  ```
- **Emit deterministic `.bin` files to an external directory (never overwrites tracked `src/assets/`):**
  ```bash
  python tools/text_assets.py --build-bin --lang en --out scratch/text_bins_en
  ```
- **C build integration (`tools/export_assets_c.py` + `c_src/Makefile`):**
  - `tools/export_assets_c.py` compiles `bank1_default_names`, `bank1_sprite_text_oam`,
    `bank3_monster_names`, `bank6_item_names`, and the Bank 2 `$4000–$4026` title/HUD prefix
    directly from `src/assets/text/` by default (`--source text`), with optional
    `--verify-against-bin` parity checking and `--source bin` fallback for A/B comparison.
  - `c_src/Makefile` tracks `../src/assets/text/charmaps.json`,
    `../src/assets/text/common/*`, `../src/assets/text/$(LANG)/*`, and `../tools/text_assets.py`
    in `ASSET_DEPS`, so editing any JSON text source triggers automatic regeneration of
    `c_src/gen/assets_bank*.c`.
- **Mandatory regression suite & verification scope:**
  - `tools/verify_text_assets.py` is registered as mandatory fast-tier suite
    `text_assets_roundtrip` in `tools/run_tests.py` (runs in both `--fast` and the full
    regression gate, with `requires_suites=("gbdk_c_build", "gbdk_c_det_build")`).
  - **Checked on every `verify_text_assets.py` run:**
    1. Byte-for-byte & SHA-256 parity of all 9 JSON tables against `src/assets/{en,jp,common}/*.bin` plus CLI `--verify` / `--build-bin`.
    2. Lossless `bin -> decode -> encode == bin` round-trip plus explicit charmap quirk checks (`H=$3C`/`P=$3D`, `[SWORD]`/`[SHIELD]`, pad bytes `$3A`/`$3F`/`$00`, JP Charmap A `ワ=$26`/`ヲ=$27` before `ラ..ロ=$28–$2C`, and JP 2-byte `゛`/`゜`).
    3. Full 8-file `export_assets_c.py` parity (`assets_bank1.c`..`assets_bank7.c` + `assets_en.h`) between `--source text` and `--source bin` for both EN and JP.
    4. End-to-end exporter consumption proof via a temporary `--text-dir` mutation (`"Heal"` → `"Heel"` changes only `assets_bank6.c[0x0F1D]` `0x18 → 0x1C` and fails `--verify-against-bin`), on-disk `c_src/gen/` freshness across all 8 files, `c_src/cave_noire_c_deterministic.gb` SHA-256 parity against `fixtures/replays/manifest.json`, and compiled Bank 2/3/6 text-table embedding in `c_src/cave_noire_c.gb` (and `c_src/cave_noire_c_autoplay.gb` when present).
  - **Checked separately by `python tools/verify_curated_replays.py --strict-identity`:**
    - Full `21/21` deterministic dual-parity playthrough & bug-regression replay validation locking `asm_det_sha256`, `c_det_sha256`, `c_det_noi_sha256`, and `GameModel` layout identity against `fixtures/replays/manifest.json`.

---

### Licensing & Provenance Boundary

`src/assets/text/` mirrors only the localized/shared text tables already tracked under this
repository's separated `src/assets/{common,en,jp}/` directory (originating from the 1991
Konami JP release and the Aeon Genesis EN translation layer) in human-readable UTF-8 JSON
form for local decompilation build reproducibility, localization research, and round-trip
verification. No full Game Boy ROM images or IPS patches are redistributed; every source
file records explicit bank/address and original-vs-translation provenance in its header.

---

### Non-Charmap / Baked-Tile & Mixed-Binary Text Regions (Explicitly Out of Scope for Step 4.1)

The following text-bearing regions in Cave Noire do **not** use a reusable text charmap and
therefore remain binary tile/OAM assets (to be documented or addressed in tile/graphics humanization):

1. **Bank 6 `$7C43` Quest Confirmation Scroll Text (`src/assets/{en,jp}/bank6_screen_gfx_2.bin`):**
   - Pointer table at `$7C43 + quest_type * 2` (`Q1=$7CD8`, `Q2=$7C4D`, `Q3=$7C6A`, `Q4=$7CA1`)
     stores `[vram_dst (2B), rows (1B), rows * 13B]` raw BG tilemap indices referencing
     **pre-baked proportional 8×8 tile graphics** specific to the Quest Confirm screen (`$701A`
     RLE tileset), not a general alphabet charmap.
2. **Bank 3 Mixed OAM Templates (`src/assets/{en,jp}/bank3_oam_templates_1.bin` `$6C69–$6DD0` [360 B] and `bank3_oam_templates_2.bin` `$6FE5–$70D3` [239 B]):**
   - Interleave animated cutscene/HUD sprite geometry, positional OAM records, and localized
     custom-tile labels (e.g., Quest Clear / HUD overlays) whose tile indices reference
     screen-specific VRAM graphics rather than Charmaps A/B/C.
3. **Screen-Specific RLE Tilemaps & Baked UI Tiles (`bank3_tilemap_row_9922.bin`, `bank3_ui_tiles.bin`, `bank4_screen_gfx.bin`, `bank5_screen_gfx.bin`, `bank6_screen_gfx_1/2.bin`):**
   - Menu labels baked directly into 2bpp screen tilesets and RLE BG tilemaps (`Guild`, `Pause`,
     `Game Over`, `Quest Select`, `Character Sheet`, `Item Loadout`).

---

## Step 4.2 — Structured Data & Graphics Humanization (Upcoming)

*(Reserved for Step 4.2 asset humanization deliverables.)*
