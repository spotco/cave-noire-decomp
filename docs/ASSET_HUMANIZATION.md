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

### Non-Charmap / Baked-Tile & Mixed-Binary Text Regions (Out of Scope for Step 4.1 -> Humanized in Step 9 / P9 Tier 3)

The following text-bearing regions in Cave Noire do **not** use a reusable text charmap and
were therefore kept outside Step 4.1's charmap pipeline; all three are now cleanly dissected and
humanized as structured JSON/PNG assets in **Step 9 (P9) Tier 3** below:

1. **Bank 6 `$7C43` Quest Confirmation Scroll Text (`src/assets/{en,jp}/bank6_screen_gfx_2.bin`):**
   - Pointer table at `$7C43 + quest_type * 2` (`Q1=$7CD8`, `Q2=$7C4D`, `Q3=$7C6A`, `Q4=$7CA1`)
     stores `[vram_dst (2B), rows (1B), rows * 13B]` raw BG tilemap indices referencing
     **pre-baked proportional 8×8 tile graphics** specific to the Quest Confirm screen (`$701A`
     RLE tileset), not a general alphabet charmap. *(Now humanized in Tier 3 Group 2 as
     `b6_quest_confirm_sentences_{en,jp}` + `b6_quest_confirm_bg_tiles_{en,jp}`.)*
2. **Bank 3 Mixed OAM Templates (`src/assets/{en,jp}/bank3_oam_templates_1.bin` `$6C69–$6DD0` [360 B] and `bank3_oam_templates_2.bin` `$6FE5–$70D3` [239 B]):**
   - Interleave animated cutscene/HUD sprite geometry, positional OAM records, and localized
     custom-tile labels (e.g., Attract-mode slides, Quest Clear / Certificate / Shrine overlays)
     whose tile indices reference screen-specific VRAM graphics rather than Charmaps A/B/C.
     *(Now humanized in Tier 3 Group 1 as `b3_oam_templates_{1,2}_{en,jp}`.)*
3. **Screen-Specific RLE Tilemaps & Baked UI Tiles (`bank3_tilemap_row_9922.bin`, `bank3_ui_tiles.bin`, `bank4_screen_gfx.bin`, `bank5_screen_gfx.bin`, `bank6_screen_gfx_1/2.bin`):**
   - Menu labels baked directly into 2bpp screen tilesets and RLE BG tilemaps (`Guild`, `Pause`,
     `Game Over`, `Quest Select`, `Character Sheet`, `Item Loadout`). *(Now humanized in Tier 3
     Groups 1 & 3 with 0 uncovered EN!=JP bytes and explicit bounded-quirk guards.)*

---

## Step 4.2 — Editable Graphics Pipeline & Lossless Round-Trip Tooling

### Architecture & Bank-Image Guarantee

Step 4.2 introduces a deterministic, zero-overhead editable graphics pipeline (`tools/gfx_assets.py`
+ declarative `tools/gfx_manifest.json`) integrated optionally into `tools/export_assets_c.py` via
`--gfx-dir <dir>`:

```text
Assembled 16 KB ROM Bank Image (export_assets_c.build_bank_image(bank, lang))
        │
        ├──(--extract)──► Editable DMG 4-shade Indexed PNGs + index.json (scratch/ or --out)
        │                       │
        │                  (artist edit)
        │                       │
        └──(--pack / --gfx-dir)◄┘  (strict palette/dims/overlap validation + optimal DP RLE)
                │
                ▼  (tools/export_assets_c.py -> c_src/gen/assets_bank{2,5,6,7}.c)
        GBDK-2020 C ROM banks (0 extra ROM bytes, 0 extra WRAM bytes, 0 default ROM drift)
```

Key design principles:
1. **Assembled 16 KB Bank Operation (Zero Slice-Boundary Hazards):**
   - `tools/gfx_assets.py` always reads and patches complete 16,384-byte bank images produced by
     `export_assets_c.build_bank_image(bank, lang)` rather than raw `src/assets/` diff slices.
     This cleanly handles localized streams that span diff-slice boundaries (for example, the JP
     Bank 2 8×16 font at `$44A6–$48AB` crosses the `$47C4/$47C5` slice boundary because Aeon Genesis's
     EN IPS patch left Konami's trailing JP font bytes intact after EN's `$47C4` EOF terminator).
2. **Strict DMG 4-Shade Indexed PNG Codec:**
   - Standard DMG 4-shade grayscale palette:
     `0 = (255, 255, 255)`, `1 = (170, 170, 170)`, `2 = (85, 85, 85)`, `3 = (0, 0, 0)`.
   - Packing strictly rejects wrong dimensions, non-opaque alpha, any non-DMG RGB pixel color, and
     non-blank pixels in unused trailing padding cells.
   - Explicit per-asset tile grid layouts declared in `tools/gfx_manifest.json`:
     - `row_major`: standard 8×8 tile sheets left-to-right, top-to-bottom.
     - `sprite_8x16`: Game Boy 8×16 OBJ/font vertical pairs (`tile 2k` top, `tile 2k+1` bottom).
     - `metatile_2x2_col`: column-major 2×2 icons (`0=TL, 1=BL, 2=TR, 3=BR`, matching `gfx_load_item_icon_to_vram`).
3. **Konami RLE Decoder & Optimal Dynamic-Programming Encoder (`compress_rle_optimal`):**
   - Exact Python decoder matching `Call_000_1894_DecompressRle` (`c_src/gfx_loader.c`):
     `0x00` EOF, `0x01..0x7F` repeat run, `0x81..0xFF` literal run, `0x80 0x00` EOF,
     `0x80 0x01..0x7F` incrementing run, and `0x80 0x81..0xFF` 1bpp-to-2bpp plane expansion
     (modes `0..6`).
   - Globally optimal dynamic-programming encoder (`compress_rle_optimal`) evaluates all opcodes
     (literals via monotonic deque, repeat runs, incrementing runs, and plane expansion modes `1..6`,
     covering all 6 distinct 1bpp-to-2bpp pair mappings) and raises `ValueError` if any edited image
     exceeds its manifest `slot_capacity`.
   - When `--gfx-dir` is omitted (default build), `export_assets_c.py` does not even import Pillow and
     produces 100% byte-identical C arrays and ROMs. Even when `--gfx-dir` is passed with unmodified
     Tier 2 PNGs, unchanged streams keep their original bank bytes verbatim so selective 1-asset edits
     never cause unintended churn in untouched RLE banks.

---

### Tier 1 — Uncompressed 2bpp Assets (100% Byte-for-Byte SHA-256 Round-Trip)

All **59 unique Tier 1 assets** (**537 tiles** / **8,592 raw 2bpp bytes**, spanning **8,617 region bytes**
including Bank 6 item record headers) round-trip `bank -> PNG -> pack -> bank` **100% byte-for-byte**
for both EN and JP:

| Group (`tools/gfx_manifest.json`) | Bank & GB Range | Assets | Tiles | Region Size | Layout | Region SHA-256 (prefix) | Status |
| --- | --- | ---: | ---: | ---: | --- | --- | --- |
| `bank2_monsters` (classes 2–27) | Bank 2 `$4A62–$5EA1` | 25 | 324 | 5,184 B | `sprite_8x16` | `c5815252718a70b3` | **100% EXACT** |
| `bank5_avatars` (Pentaro/Hinako + Cloak) | Bank 5 `$5CF0–$616F` | 6 | 72 | 1,152 B | `sprite_8x16` | `39f178cc9e201db1` | **100% EXACT** |
| `bank6_item_icons` (items `0x01–0x1F`) | Bank 6 `$5051–$56E9` | 26 | 104 | 1,689 B | `metatile_2x2_col` | `fe8c58300faaf992` | **100% EXACT** |
| `bank6_dungeon_ui_raw` (HUD/Item UI) | Bank 6 `$56EA–$5929` | 1 | 36 | 576 B | `row_major` (`12×3`) | `623922a1a804493c` | **100% EXACT** |
| `bank5_hud_raw` (single HUD tile) | Bank 5 `$5841–$5850` | 1 | 1 | 16 B | `row_major` (`1×1`) | `b82bb47e9833498c` | **100% EXACT** |
| **Total Tier 1** | Banks 2, 5, 6 | **59** | **537** | **8,617 B** | — | — | **59/59 EXACT** |

---

### Tier 2 — Standalone RLE 2bpp Assets (Optimal-DP Lossless Round-Trip)

All **21 Tier 2 RLE streams** across 6 groups (17 shared + 2 EN + 2 JP = **1,010 tiles**) round-trip
`bank -> decompress -> PNG -> 2bpp -> compress_rle_optimal -> decompress == original 2bpp` with
every stream strictly `<= slot_capacity`, achieving **+780 bytes** net compression savings over the
original Konami / Aeon Genesis encoders:

| Asset ID | Lang | Bank & Addr | Tiles | Layout | Orig RLE | Slot Cap | Optimal DP | Saved | Status |
| --- | --- | --- | ---: | --- | ---: | ---: | ---: | ---: | --- |
| `b2_font_8x16_en` | `en` | B2 `$44A6` | 120 | `sprite_8x16` (`12×5`) | 799 B | 799 B | 679 B | **+120 B** | **LOSSLESS** |
| `b2_font_8x16_jp` | `jp` | B2 `$44A6` | 120 | `sprite_8x16` (`12×5`) | 1,030 B | 1,030 B | 1,005 B | **+25 B** | **LOSSLESS** |
| `b2_title_logo` | `common` | B2 `$405B` | 79 | `row_major` (`16×5`) | 1,078 B | 1,078 B | 1,022 B | **+56 B** | **LOSSLESS** |
| `b5_theme0_monster` | `common` | B5 `$407C` | 90 | `row_major` (`16×6`) | 1,330 B | 1,330 B | 1,316 B | **+14 B** | **LOSSLESS** |
| `b5_theme1_gold` | `common` | B5 `$45AE` | 73 | `row_major` (`16×5`) | 1,137 B | 1,137 B | 1,123 B | **+14 B** | **LOSSLESS** |
| `b5_theme2_orb` | `common` | B5 `$4A1F` | 90 | `row_major` (`16×6`) | 1,363 B | 1,363 B | 1,320 B | **+43 B** | **LOSSLESS** |
| `b5_theme3_fairy` | `common` | B5 `$4F72` | 94 | `row_major` (`16×6`) | 1,429 B | 1,429 B | 1,388 B | **+41 B** | **LOSSLESS** |
| `b6_title_hud_font_digits` | `common` | B6 `$401C` | 10 | `row_major` (`10×1`) | 84 B | 84 B | 84 B | +0 B | **LOSSLESS** |
| `b6_title_hud_font_alpha` | `common` | B6 `$4070` | 34 | `row_major` (`17×2`) | 309 B | 309 B | 289 B | **+20 B** | **LOSSLESS** |
| `b6_item_font_8x16_en` | `en` | B6 `$45F1` | 126 | `sprite_8x16` (`9×7`) | 1,021 B | 1,021 B | 694 B | **+327 B** | **LOSSLESS** |
| `b6_item_font_8x16_jp` | `jp` | B6 `$45F1` | 126 | `sprite_8x16` (`9×7`) | 1,187 B | 1,187 B | 1,130 B | **+57 B** | **LOSSLESS** |
| `b7_anim_mode01_02` | `common` | B7 `$7D05` | 4 | `row_major` (`4×1`) | 66 B | 66 B | 66 B | +0 B | **LOSSLESS** |
| `b7_anim_mode03` | `common` | B7 `$7D47` | 4 | `row_major` (`4×1`) | 66 B | 66 B | 66 B | +0 B | **LOSSLESS** |
| `b7_anim_mode04` | `common` | B7 `$7D89` | 4 | `row_major` (`4×1`) | 62 B | 62 B | 58 B | **+4 B** | **LOSSLESS** |
| `b7_anim_mode05` | `common` | B7 `$7DC7` | 16 | `row_major` (`4×4`) | 190 B | 190 B | 132 B | **+58 B** | **LOSSLESS** |
| `b7_anim_mode06` | `common` | B7 `$7E85` | 3 | `row_major` (`3×1`) | 49 B | 49 B | 49 B | +0 B | **LOSSLESS** |
| `b7_anim_mode07` | `common` | B7 `$7EB6` | 3 | `row_major` (`3×1`) | 50 B | 50 B | 50 B | +0 B | **LOSSLESS** |
| `b7_anim_mode08` | `common` | B7 `$7EE8` | 3 | `row_major` (`3×1`) | 50 B | 50 B | 50 B | +0 B | **LOSSLESS** |
| `b7_anim_mode09` | `common` | B7 `$7F1A` | 3 | `row_major` (`3×1`) | 50 B | 50 B | 50 B | +0 B | **LOSSLESS** |
| `b7_anim_mode10` | `common` | B7 `$7F4C` | 4 | `row_major` (`4×1`) | 67 B | 67 B | 66 B | **+1 B** | **LOSSLESS** |
| `b7_anim_dark_fog` | `common` | B7 `$7F91` (`$7F8F` hdr) | 4 | `row_major` (`4×1`) | 66 B | 66 B | 66 B | +0 B | **LOSSLESS** |
| **Total Tier 2 (21 streams)** | **EN+JP** | **Banks 2, 5, 6, 7** | **1,010** | — | **11,483 B** | **11,483 B** | **10,703 B** | **+780 B** | **21/21 LOSSLESS** |

---

### Explicit Overlap & Alias Constraints (Enforced by Manifest & Packer)

1. **Bank 2 Monster Alias (`cid=13` Salamand & `cid=18` Pester):**
   - Class 13 (`$4F22–$5021`, 16 tiles) and Class 18 (`$4FA2–$5021`, 8 tiles) share bytes `$4FA2–$5021`
     (`cid=18` literally points to `cid=13[8:16]`).
   - To eliminate conflicting-edit ambiguity, `tools/gfx_manifest.json` exports the **25 unique chunks**
     with `cid13_salamand_and_cid18_pester.png` carrying explicit `aliases` metadata for `cid=18`.
2. **Bank 6 Item 14 / Item 15–17 1-Byte Overlap (`$53DE == 0x04`) & Shared Item Pointers:**
   - Item 14 (`Blaze`, record `$539E`, tile data `$539F–$53DE`) shares its very last byte (`$53DE`,
     tile 3 row 7 hi-bitplane) with Item 15/16/17's record `tile_count` header byte (`0x04`).
   - `b6_item_14_blaze` enforces a hard `byte_constraints` invariant (`rel_offset=63, gb_addr=0x53DE, expected=0x04`);
     packing fails loudly with `ValueError` if an edit alters `$53DE` away from `0x04`.
   - Shared item pointers `[15, 16, 17] -> $53DE` (`item_15_16_17_gold.png`) and
     `[21, 22, 23, 24] -> $54E2` (`item_21_22_23_24_sword_magic.png`) are represented once each with
     explicit `aliases` metadata, yielding 26 unique icon PNGs for all 31 item IDs (`0x01–0x1F`).
3. **Bank 7 Animation Pointer Alias & `$D800` Header:**
   - Bank 7 `$7CEF` points both `anim_mode = 1` and `anim_mode = 2` to `$7D05` (`anim_mode01_02.png`).
   - `b7_anim_dark_fog` preserves the 2-byte `$D800` destination header at `$7F8F–$7F90` and packs the
     RLE stream strictly within `$7F91–$7FD2` (`66 B`).

---

### Step 9 (P9) — Tier 3 Mixed Asset Humanization (Banks 3, 4, 5, 6)

Step 9 (P9) extends the clean-room Step 4.2 pipeline (`tools/gfx_assets.py` + `tools/gfx_manifest.json`
schema v2 + `tools/export_assets_c.py --gfx-dir`) to dissect and humanize ALL remaining mixed binary
blobs across Banks 3, 4, 5, and 6 for **both EN and JP**, achieving **100% coverage of every
localized EN-vs-JP differing byte** across all 8 localized mixed blobs (`0` uncovered diff bytes),
with **zero committed PNGs**, **zero pixel/byte payloads in `tools/gfx_manifest.json`**, and
**zero default ROM drift**:

#### Summary of All 145 Tier 3 Manifest Entries (225 Total Across Tiers 1–3)

| P9 Group / Category | Encoding | Entries | Coverage & Details | Round-Trip & DP Result |
| --- | --- | ---: | --- | --- |
| **Group 1a:** Bank 3 OAM Templates 1 & 2 | `oam_table` | 4 (2 EN + 2 JP) | `$6C69–$6DD0` (`360 B`, 16 records / 90 OAM: Attract-mode slides 0–3, Quest Clear sky/HUD/trophies) + `$6FE5–$70F8` (`276 B`, 9 records / 69 OAM: Result Cert, Crest Shrine, Ending — cleanly spans `$70D3/$70D4` diff boundary in assembled Bank 3) | **100% SHA-256 EXACT** (EN & JP) |
| **Group 1b:** Bank 3 `$9922` Tilemap Row & Banners | `raw_tilemap_table` | 2 (1 EN + 1 JP) | `$6F28–$6F4B` (`36 B`: 3 records — `clear_quad_9922` 4×4B + `cert_banner_level6` 2×5B + `cert_banner_other` 2×5B) | **100% SHA-256 EXACT** (EN & JP) |
| **Group 2:** Bank 6 `$7C43` Quest Confirm Sentences | `quest_confirm_sentences` | 2 (1 EN + 1 JP) | `$7C45–$7D0E` (`202 B`: 1-indexed `$7C43` pointer table `Q1=$7CD8, Q2=$7C4D, Q3=$7C6A, Q4=$7CA1` + 4 `[vram_dst, rows, rows*13]` BG tilemap grids; `$7C43–$7C44` cleanly belongs to preceding `$7B4C` RLE EOF) | **100% SHA-256 EXACT** (EN & JP) |
| **Group 3a:** Bank 3/4/5/6 Command Streams | `cmd_stream_table` | 4 (common) | **62 unique `$16F9` command streams** (+ 1 documented tail alias `B6 $4AAE` -> op[5] of `$4A94`): B3 (2), B4 (25), B5 (21), B6 (14 unique + 1 alias), `563 B` total | **100% SHA-256 EXACT** (EN & JP) |
| **Group 3b:** Bank 3/4/5/6 Screen RLE 2bpp Tilesets | `konami_rle_2bpp` | 92 (48 common + 22 EN + 22 JP) | **3,829 editable whole tiles** across Banks 3/4/5/6 (incl. companion Quest Confirm `$701A`, cross-slice `B3 $7568`, `B4 $41F4`, `B6 $592A`, all **9 non-16B-aligned streams** via `.trailing.json` sidecars, and `B6 $42BE/$4331` Konami Logo shared-tail) | **92/92 LOSSLESS** (`<= slot_capacity`) |
| **Group 3c:** Bank 3/4/5/6 Screen RLE Tilemaps | `konami_rle_tilemap` | 40 (29 common + 5 EN + 6 JP) | Editable 2D BG/Window tilemap JSONs (`vram_dst`, `row_stride=32`, `rows`) across Banks 3/4/5/6, including JP's clean Bank 5 `$6534` (`317 B -> 576 B`) | **40/40 LOSSLESS** (`<= slot_capacity`) |
| **Group 3d:** EN Bank 5 `$6534` Overrun Quirk Guard | `bounded_quirk_rle` | 1 (EN) | Explicit verbatim bounds guard for EN Bank 5 `$6534–$699B` (`1,126 B` RLE -> `1,722 B`, crossing `$6672` into Item Loadout `$6673–$699B`) | **VERBATIM GUARDED** (fail-closed) |
| **Total Tier 3 (P9)** | **7 encodings** | **145 entries** | **12 exact tables (`2,311 B`) + 132 RLE streams (`53,446 B -> 50,715 B`, `+2,731 B` DP savings) + 1 bounded quirk** | **145/145 PASS** |

*(Combined Tiers 1–3 totals: **225 declarative manifest entries**, **5,376 editable 2bpp tiles** across Tier 1/2/3 PNGs, and **+3,511 B** combined Tier 2 + Tier 3 optimal-DP RLE compression savings.)*

#### Explicit Quirk Handling (100% Lossless, Zero Silent Truncation)

1. **EN Bank 5 `$6534–$699B` Pause Menu Tilemap RLE Overrun (`b5_pause_tilemap_en_overrun_quirk`):**
   - In **JP**, `$6534` is humanized cleanly as an editable `konami_rle_tilemap` (`$6534–$6672`, `317 B` RLE -> `576 B`, DP `312 B`).
   - In **EN**, Aeon Genesis's missing/shifted EOF terminator causes the RLE stream at `$6536` to run `1,126 B` through `$699B` (crossing `bank5_screen_gfx.bin` end `$6671` right through `CMD $6673` and the Item Loadout tileset `$667E–$699B`, decompressing `1,722 B`).
   - Rather than truncating or corrupting this quirk, `tools/gfx_manifest.json` tracks it explicitly as `bounded_quirk_rle`. `apply_gfx_dir_overrides()` validates the quirk guard **last** on the patched Bank 5 buffer, raising `ValueError` loudly if anyone tampers with its bounds or edits the overlapping `$667E` tileset in EN while the guard is active.
2. **All 9 Non-16-Byte-Aligned RLE Tilesets (Editable Whole-Tile PNGs + `.trailing.json` Sidecars):**
   - Every stream whose decompressed size has `len % 16 != 0` extracts all `len // 16` whole tiles into a standard editable DMG 4-shade indexed PNG AND writes the exact `len % 16` trailing partial-tile raw bytes into a companion `.trailing.json` sidecar inside `--out <dir>` (never in `gfx_manifest.json`). On pack, both files are strictly validated and concatenated before `compress_rle_optimal()`, raising `ValueError` if the sidecar is missing or altered in length:
     - **Bank 3 `$7568` EN** (`b3_shrine_ui_tiles_en`): `844 B` = **52 whole tiles + 12 trailing bytes** (JP: `736 B` = 46 whole tiles).
     - **Bank 6 `$701A` EN** (`b6_quest_confirm_bg_tiles_en`): `2,047 B` = **127 whole tiles + 15 trailing bytes**, preserving VRAM `$97FF = 0x8F` from Quest Select (JP: `2,048 B` = 128 whole tiles).
     - **Bank 6 `$7D1B` EN** (`b6_game_over_bg_tiles_en`): `879 B` = **54 whole tiles + 15 trailing bytes**, preserving the Avatar 0 Game Over `$936F` quirk (JP: `880 B` = 55 whole tiles).
     - **6 additional streams discovered during full bank audit:** `B4 $4D66` common (`257 B` = 16t + 1 B, even in original Konami JP), `B4 $5E72` EN (`1,647 B` = 102t + 15 B), `B4 $6346` EN (`1,912 B` = 119t + 8 B), `B4 $6E27` EN (`2,049 B` = 128t + 1 B), `B6 $4AE7` EN (`927 B` = 57t + 15 B), and `B6 $592A` EN (`801 B` = 50t + 1 B).
3. **Bank 6 `$42BE / $4331` Konami Boot Logo Shared-Tail RLE (`b6_konami_logo_part1` + `b6_konami_logo_part2`):**
   - Original Konami `$42BE` (`115 B`, 14 tiles) omitted its `0x00` EOF terminator and spilled directly into `$4331` (`306 B`, 37 tiles), which `CMD $42B3` then re-decompressed onto `$94E0`. Unmodified packing preserves `$42BE–$4330` verbatim; edited/DP packing encodes a clean self-terminated 14-tile stream (`110 B <= 115 B`), producing **100% bit-identical VRAM `$9400–$972F`** under `CMD $42B3`.

#### Remaining Unconverted Regions (Pure Non-Graphics / Unused Common Data Only)

After P9, **0 localized EN-vs-JP differing bytes remain unconverted** across all 8 localized mixed blobs (`bank3_oam_templates_1`, `bank3_tilemap_row_9922`, `bank3_oam_templates_2`, `bank3_ui_tiles`, `bank4_screen_gfx`, `bank5_screen_gfx`, `bank6_screen_gfx_1`, `bank6_screen_gfx_2`). Only a few small shared (`common`, EN == JP) gameplay/metadata/unused tables (such as Bank 5 `$5A15–$5CBF` 683 B, Bank 4 `$5533–$55B2` 128 B and `$7736–$77E2` 173 B, Bank 3 gameplay/ending-script tables, Bank 2 PCM audio, and Bank 7 music sequences) remain outside the graphics pipeline.

---

### Licensing & Provenance Boundary

- **Committed to Git (Clean-Room Tooling & Zero-Pixel Metadata Only):**
  - `tools/gfx_assets.py` (deterministic 2bpp/PNG codec & optimal DP RLE encoder/decoder),
  - `tools/gfx_manifest.json` (declarative addresses, tile counts, layouts, overlap invariants — **ZERO pixel bytes**),
  - `tools/verify_gfx_assets.py` (mandatory fast-tier suite `gfx_assets_roundtrip` in `tools/run_tests.py`).
- **Never Committed to Git:**
  - Extracted proprietary Konami / Aeon Genesis sprite and font PNG sheets are strictly written to a
    user-specified `--out <dir>` or the gitignored `scratch/` directory (`scratch/gfx_edit/`).
  - `tools/verify_gfx_assets.py` enforces a mandatory hygiene gate verifying zero `.png` files exist
    under `src/assets/` or `tools/` (excluding the third-party `tools/mgbdis` submodule) and zero
    `.png` files are tracked by `git ls-files`.

---

### CLI & Build Pipeline Usage

- **Run full EN + JP Tier 1 exact & Tier 2 optimal-DP round-trip verification:**
  ```bash
  python tools/gfx_assets.py --verify
  ```
- **Extract editable DMG 4-shade indexed PNGs + `index.json` into gitignored `scratch/`:**
  ```bash
  python tools/gfx_assets.py --extract --lang en --out scratch/gfx_edit_en
  python tools/gfx_assets.py --extract --lang jp --out scratch/gfx_edit_jp
  ```
- **Repack edited PNGs into patched 16 KB bank images (with strict validation):**
  ```bash
  python tools/gfx_assets.py --pack --lang en --in scratch/gfx_edit_en --out scratch/gfx_banks_en
  ```
- **Build GBDK C asset banks with optional editable PNG overrides:**
  ```bash
  python tools/export_assets_c.py --lang en --out c_src/gen --gfx-dir scratch/gfx_edit_en
  ```
  *(Omitting `--gfx-dir` keeps default builds 100% byte-identical with zero overhead.)*
- **Mandatory regression suite:**
  ```bash
  python tools/verify_gfx_assets.py
  ```
  Registered as mandatory fast-tier suite `gfx_assets_roundtrip` (`fast_skip=False`,
  `require_scenarios=True`) in `tools/run_tests.py`.
