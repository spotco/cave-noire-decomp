# Cave Noire — Deterministic Side-by-Side Parity Mode (`docs/PARITY_MODE.md`)

This document specifies the **Dual Parity Mode** for Cave Noire: running a test-only deterministic build of the original Game Boy ASM ROM (`src/asm_deterministic.gb`) alongside a deterministic build of the C port (`c_src/cave_noire_c_deterministic.gb`, compiled with `-DCN_DETERMINISTIC_RNG=1`, plus `c_src/build_det/native_trace_runner_det`) through identical inputs, comparing mapped gameplay state, ordered RNG call streams, and settled rendered output at every supported action boundary, and halting on the first discrepancy.

---

## 1. Original ASM RNG Architecture & Timing Analysis

Auditing the full 128 KB disassembly (`src/bank_000.asm`–`src/bank_007.asm`) establishes the exact randomness mechanism of Konami's Cave Noire:

- **Single PRNG State:** 16-bit LCG stored little-endian in WRAM at `$C011` (low byte) and `$C012` (high byte).
  - Unmodified boot (`Jump_000_0150_MainLoop`, Bank 0 `$0157–$0162`) clears WRAM `$C000–$DDFE` to `$00`, leaving `$C011–$C012 = $0000`.
- **Transition Function:** `Call_000_0455` (`xor a` -> bound `0` = `255`) falling directly into `Call_000_0456_CalculateRecordAddress` (`$0456–$04A9`):
  - Exact 17-bit carry arithmetic: `state = (state * 23 + 0x0929) % 0x11D7` (`4567`).
  - Return value in `A`: `(state & 0xFF) % (bound == 0 ? 255 : bound)`.
- **Zero Hardware-Timer Entropy:** Executable code in Banks 0–1 never reads `rDIV` (`$FF04`), `rTIMA` (`$FF05`), or `rLY` (`$FF44`) for gameplay randomness. (`rLY` is read only for LCD scanline palette IRQ `$0093` and LCD-off VBlank wait `$0E23`; `rDIV` occurrences in `bank_007.asm` are inside mis-decoded sound bytecode data, not executable instructions.)
- **Frame Counters (`$C00B`, `$C01A`, `$C01C`, `$C026`):** Used strictly for visual animations (title scroll `$1EA8`, OAM triple-buffer rotation `$2FB7`, VRAM copy queue `$2C80`), never for gameplay RNG.
- **Timing-Driven Idle RNG Advance (`$05E2`):**
  - `src/bank_000.asm` `$05E2` inside `Call_000_05de_GameStateUpdate` (executed once per VBlank frame across Title, Menus, Transitions, and Dungeon idle frames):
    ```asm
    Call_000_05de_GameStateUpdate:
        ld hl, $c00b        ; $05de
        inc [hl]            ; $05e1
        call Call_000_0455  ; $05e2  <-- ONLY timing-driven RNG call; return value in A is discarded
        call Call_000_0317_TestAndClearByte ; $05e5
    ```
- **Post-Clear Cosmetic Celebration RNG (`$16DE`):**
  - Sole caller in the entire 128 KB ROM: `Call_000_16b2_InitRoomData` (`$16B2–$16E6`), invoked by `Bank1_6B95_DispatchQuestIntroByType` (`$6BE0`) during the Quest Clear trophy celebration screen to roll decorative monster-size numbers into scratch `$C800` (which is overwritten immediately on next floor entry).
  - Empirical audit of unmodified `src/game.gb` across all 4 quests (`Quest Clear -> Guild`):
    - **Q2 (Gold) & Q3 (Orb):** `0` RNG calls (`$6B95` skips `$6BE0`).
    - **Q1 (Monster, 3 kills in `$D201..$D203`):** `6` RNG calls at `$16DE` (2 per kill).
    - **Q4 (Fairy, 0 kills `$C16A == 0`):** **Original-ROM loop wrap quirk!** `Call_000_16b2` does `inc c; ld a, [$c16a]; cp c; jr nz, jr_000_16b7` — when `$C16A == 0`, `c` wraps `1..255..0` (256 iterations), reading uninitialized `$D200[1..255] = 0`, indexing Bank 3 `$6C13 + $FC = $6D0F` (`bound = 202`), and rolling **261** cosmetic RNG calls!
  - Suppressing `$16DE` (`3 × nop`) in `src/asm_deterministic.gb` isolates cosmetic celebration RNG alongside `$05E2` idle RNG, enabling **100% uninterrupted `Quest Clear -> Guild -> 2nd Quest` parity with zero reseeding across all 4 quests (including 0-kill Q4 Fairy)** while keeping unmodified `src/game.gb` bit-identical.

### Complete RNG Callsite Inventory (14 Total Callsites in Original ROM)

Every `call Call_000_0455` and `call Call_000_0456_CalculateRecordAddress` in the entire ROM maps 1-to-1 as follows:

| Site ID | Enum (`c_src/det_rng.h`) | ASM Location | C Location | Bound | Purpose |
|---:|---|---|---|---|---|
| `0` | `CN_RNG_SITE_UNKNOWN` (ASM idle) | `Bank 0 $05E2` (`0455`) | *(suppressed)* | `0` (255) | Per-VBlank idle-frame RNG tick (suppressed in `asm_deterministic.gb`) |
| `1` | `CN_RNG_SITE_FLOOR_TRANSFORM` | `Bank 0 $1178` (`0455`) | `dungeon_engine.c` (`dungeon_generate_floor`) | `0` (255) | Floor 8-way symmetry transform (`& 7`) |
| `2` | `CN_RNG_SITE_FLOOR_LAYOUT` | `Bank 0 $132B` (`0456`) | `dungeon_engine.c` (`dungeon_generate_floor`) | `layout_count` | Floor room-graph layout template selection |
| `3` | `CN_RNG_SITE_ROOM_HFLIP` | `Bank 0 $139F` (`0455`) | `dungeon_engine.c` (`pick_room_template`) | `0` (255) | Room horizontal flip (`& 2`) |
| `4` | `CN_RNG_SITE_ROOM_VFLIP` | `Bank 0 $13AE` (`0455`) | `dungeon_engine.c` (`pick_room_template`) | `0` (255) | Room vertical flip (`& 1`) |
| `5` | `CN_RNG_SITE_ROOM_TEMPLATE` | `Bank 0 $13CD` (`0456`) | `dungeon_engine.c` (`pick_room_template`) | `count` | Room template index pick |
| `6` | `CN_RNG_SITE_TIER5_ROOM` | `Bank 0 $231E` (`0456`) | `dungeon_engine.c` (`dungeon_generate_floor`) | `room_count` | 5+ room floor special tier-5 room assignment |
| `7` | `CN_RNG_SITE_CORRIDOR_POS` | `Bank 0 $2551` (`0455`) | `dungeon_engine.c` (`pick_overlap_coord`) | `0` (255) | Corridor overlap coordinate (`& 0x1F`) |
| `8` | `CN_RNG_SITE_WEIGHTED_ITEM` | `Bank 1 $7427` (`0456`) | `menu_logic.c` (`roll_from_tree_pool`), `dungeon_engine.c` (`roll_weighted_item`) | `weight_sum` | Tree-blessing starting inventory & floor chest weighted item roll |
| `9` | `CN_RNG_SITE_BONUS_ROOM` | `Bank 1 $748E` (`0456`) | `dungeon_engine.c` (`dungeon_generate_floor`) | `eligible_item_rooms` | Floor guaranteed bonus-slot room pick |
| `10` | `CN_RNG_SITE_GOLD_AMOUNT` | `Bank 1 $50F7` (`0456`) | `items_sram.c` (`item_pickup_at_player`, `item_begin_pickup_at_player`) | `gold_bound` | Gold pile amount (`+ 1`) |
| `11` | `CN_RNG_SITE_COMBAT_MERCY` | `Bank 1 $5C27` (`0456`) | `combat_monsters.c` (`combat_calculate_damage`) | `2` | Room-entry anti-ambush mercy (`$C25F`) damage (`0` or `1`) |
| `12` | `CN_RNG_SITE_COMBAT_TABLE` | `Bank 1 $5C2F` (`0456`) | `combat_monsters.c` (`combat_calculate_damage`) | `16` | Combat damage table roll (`$615A` row index `0..15`) |
| `13` | `CN_RNG_SITE_CLEAR_CUTSCENE` | `Bank 0 $16DE` (`0456`) | *(suppressed in `asm_deterministic.gb`)* | `non-zero` | Post-clear `Bank1_6B95` cosmetic celebration trophy-size RNG (suppressed for uninterrupted multi-quest parity) |

---

## 2. Test-Only Deterministic Builds & Hardened Instrumentation

Both builds are **strictly test-only** and never replace the unmodified references:

1. **Unmodified Bit-Identical ASM Reference (intact):**
   - `cd src && make verify` builds `src/game.gb` (EN MD5 `9cf7725b41ee950f58c33e060718c2cf`) and `src/game_jp.gb` (JP MD5 `10d92861e262069ce31559e12b927aa0`).
2. **Deterministic ASM Build (`src/asm_deterministic.gb`):**
   - Built via `cd src && make deterministic` (`rgbasm -D DETERMINISTIC_RNG`).
   - Exact diff vs. unmodified `src/game.gb` (**24 bytes total, 0 address shifts across all 8 ROM banks**, audited by `P1a`):
     - `$014E–$014F` (2 bytes): Cartridge header global checksum (`rgbfix`).
     - `$017E–$018D` (16 bytes): Initializes `$C011–$C012` to `DETERMINISTIC_SEED` (`$1991`) in place of redundant zero-stores to WRAM bytes already cleared at `$0157–$0162`.
     - `$05E2–$05E4` (3 bytes): `nop; nop; nop` suppressing per-VBlank idle `call Call_000_0455`.
     - `$16DE–$16E0` (3 bytes): `nop; nop; nop` suppressing cosmetic Quest Clear trophy-size `call Call_000_0456_CalculateRecordAddress`.
   - Live RNG tracing (`AsmRngTracer` in `tools/test_harness.py`): PyBoy hooks at Bank 0 `$0456` (enter) and `$04A9` (exit). `assert_healthy()` raises `RngInstrumentationError` if hooks are detached, if any enter/exit pair is unbalanced, or if ANY unknown/unregistered return PC (`site_id == 0` or not in `ASM_RET_PC_TO_RNG_SITE`) fires.
3. **Deterministic C Build (`c_src/cave_noire_c_deterministic.gb` & `c_src/build_det/native_trace_runner_det`):**
   - Built via `cd c_src && make deterministic` (`-DCN_DETERMINISTIC_RNG=1`, isolated `c_src/build_det/`).
   - Routes all 12 gameplay RNG sites through `cn_det_rng_next()` (`c_src/det_rng.{h,c}` in ROM Bank 0), recording every call into `_g_det_rng_log` **v2** (660 B, 4-byte aligned identically on SM83 and x86_64):
     - Header (20 B): `magic="CNRN"`, `version=2`, `capacity=64`, `overflowed` latch (`uint8_t`), `uint32_t total_calls`, `uint32_t consumed_calls`, `uint16_t seed_init`, 2 B align pad.
     - Entries (640 B): 64 × 10 B ring buffer (`seq`, `pre_state`, `post_state`, `site_id`, `bound`, `result`).
   - **Hardened Overflow & Corruption Enforcement:** If `(total_calls - consumed_calls) >= 64` at write time, C latches `overflowed = 1`. On every boundary read (`read_c_det_rng_log` in `tools/test_harness.py`, and `emit_snapshot` in `native_trace_runner.c`), any bad magic/version/capacity, latched `overflowed != 0`, `delta > 64`, backward `total_calls`, `seq` discontinuity, or `site_id == 0` raises `RngLogOverflowError` / `RngInstrumentationError` (or exits nonzero with code 4 in native runner) — silent truncation or wrap is impossible.

### Checkpoint Agreement with Unmodified `src/game.gb` (Scope & Limits)
`P1c` and `P1d` verify `src/asm_deterministic.gb` directly against **unmodified `src/game.gb`** under matched pre-checkpoint seeds:
- **Checked states & transitions:** Q1 L1 F1 (`seed=0x0105`, 6 floor-gen calls), Q2 L1 F2 (`seed=0x0C00`, 8 floor-gen calls), and a live combat attack turn on Q1 F1 (`seed=0x0105`, pre-attack LCG `0x062D`, 2 combat RNG calls: player attack + monster retaliation). Verified exact match on all normalized room tiles, overlays, monsters, player HP/pos, and gameplay RNG site/bound order.
- **Limits of this evidence:** Because unmodified `src/game.gb` advances `$C011–$C012` every VBlank (`$05E2`), unmodified-vs-deterministic checkpoint agreement is proven per seeded window (loadout/floor-gen, individual combat turn) rather than across arbitrary multi-minute natural wall-clock timing. Unmodified `src/game.gb` and natural-RNG suites remain mandatory independent gates in `tools/run_tests.py`.

---

## 3. Exact Parity Scope Matrix & Visual Classifications

### 3.1 Mapped Gameplay State (Zero Tolerance at Every Action Boundary)

| Domain | Compared Fields | ASM vs. GB_C (Det) | GB_C vs. NATIVE_C (Det) |
|---|---|---|---|
| Scene & Turn Phase | `turn_phase` (`TITLE`, `GUILD`, `EXPLORE`, `TARGET_ADJ`, `ITEM_MENU`, `ITEM_SLOT`, `AIM_CURSOR`, `ADJ_ITEM`, `POPUP_GOLD`, `POPUP_ITEM`, `POPUP_STAT`, `POPUP_ORB`, `PAUSE_MENU`, `PAUSE_STATUS`, `PAUSE_MAP`, `GAME_OVER`, `CLEARED`) | **EXACT** | **EXACT** |
| Target / Cursor | `target.{kind, slot, row, col}` (`CHEST`/`NONE` slot normalized to `0`) | **EXACT** | **EXACT** |
| Player Core | `active_room`, `row`, `col`, `facing`, `hp`, `max_hp`, `attack`, `defense`, `lucky`, `eff_attack`, `eff_defense`, `run_outcome` | **EXACT** | **EXACT** |
| Status Effects | `poison_turns`, `active_buff`, `buff_turns`, `room_entry_mercy` (`$C25F`) | **EXACT** | **EXACT** |
| Quest & Floor | `quest_type`, `quest_level`, `quest_target`, `quest_progress`, `quest_complete`, `floor`, `room_count`, `is_dark_floor` | **EXACT** | **EXACT** |
| Inventory | All 8 slots (`$C140–$C147` vs `GameModel.inventory[0..7]`) | **EXACT** | **EXACT** |
| Active Room & Fog | `8×10` terrain tiles + normalized overlays (`OV:0xXX`) + `8×10`-bit `dark_rows` | **EXACT** | **EXACT** |
| Monsters | Active `(slot, class_id, room_id, row, col, hp)` across all 36 slots | **EXACT** | **EXACT** |
| RNG State & Stream | 16-bit LCG state + full per-step ordered `(site_id, bound, pre_state, post_state, result)` | **EXACT** | **EXACT** |
| Post-Outcome SRAM | Unlocked quest levels (`$A002–$A005` low nibbles) verified across Clear/Game Over -> Guild | **EXACT** | — |

### 3.2 Settled Rendered Output Classification (Every Screen Classified Honestly)

| Screen / State | Classification | Exact Basis / Measured Result |
|---|---|---|
| Guild (`SCENE_GUILD`) | **EXACT / ANIM-CYCLE (`0/23,040 px`)** | `PIXEL-EXACT` (`0 px` diff) |
| Quest Select / Level Select / Quest Confirm | **EXACT / ANIM-CYCLE (`0/23,040 px`)** | `PIXEL-EXACT` / blink-cycle `0 px` |
| Character Sheet (`SCENE_CHARACTER_SHEET`) | **EXACT (`0/23,040 px`)** | Fixed in `menu_view.c`: OAM name + footer icon + eye (`0 px`) |
| Item Loadout (`SCENE_ITEM_LOADOUT`) | **EXACT (`0/23,040 px`)** | Fixed in `menu_view.c`: added 4 standing avatar OAM sprites (`0 px`) |
| Live Dungeon Room (`EXPLORE`) | **EXACT / ANIM-CYCLE (`0/23,040 px`)** | `0 px` diff (Stage 2 up to 136f for Mode-3 `$9400` 128f rotation); surgical `$9497` exception below when `warp==$FF` |
| Item Menu (`$C125=2/3`), Pause Menu/Map/Status (`$0F/$10/$11`), Gold Popup (`4`), Item Popup (`5`) | **EXACT / ANIM-CYCLE (`0/23,040 px`)** | `0 px` full screen |
| Orb Scan (`$C125=$18`) | **EXACT (`0/23,040 px` full screen) / ANIM-FROZEN-PHASE** | Fixed in `dungeon_view.c`: HUD `$AC..$AF` + `$330D` overhead sprite; `0/23,040 px` full screen when monsters absent, `ANIM-FROZEN-PHASE` (`0 px` on full HUD + room outside frozen monsters) when monsters present |
| Targeting (`TARGET_ADJ`, `AIM_CURSOR`, `ADJ_ITEM`) | **ANIM-FROZEN-PHASE (`0 px` outside frozen monsters + 4/4 reticule OAM)** | Freeze correctness verified independently on **both** idle frame 0 & frame 1 (`0 px` drift over 32f on both ASM & C, `P3-V1`); cross-game frozen phase kept strictly separate from freeze correctness |
| Live Dungeon (`warp == $FF` rooms with BG tile `0x49`) | **EXPLICITLY EXCEPTED (surgical `$9497`)** | Original 1991 ROM `$2A6A`/`$2A90` (`ld [bc], a`) writes `0x20` to VRAM `$9497` when `$C427 == $FF` (Theme 0 `0xE7->0x20` cols `{0,1,5,6,7}`, Theme 3 `0x54->0x20` cols `{1,2,3,5}`). Requires all other 15 bytes of tile `0x49` identical; `0 px` diff everywhere else. Verified by `P3-V2` reproducer (`scratch/test_failures/dual_parity/vram_9497_quirk_repro/`) and `P6-N7b` nearby-corruption negative control |
| Game Over (`Bank1_70AE`) | **EXPLICITLY EXCEPTED (surgical 8 px `$936F`)** | Bank 6 `$7D0F` RLE is 879 bytes (`$9000..$936E`), leaving stale `$936F=0xFF` in ASM vs `0x00` in C (`BG(15,10)==0x36`). Strictly masks ONLY `y=127, x=80..87` (8 px); asserts `0/23,032 px` everywhere else |
| Heal Stat Popup (`$C125=$0E`) | **EXACT / ANIM-CYCLE (`0/23,040 px`)** | Full-screen `0/23,040 px` (including 6-sprite portrait reaction & 1-pt/16f stat roll-up via `anim_trans_gb.c`) |
| Quest Clear (`Bank1_6A52` / `Bank1_6B95` / `Bank1_6F8B`, Q1–Q4) | **EXACT / ANIM-CYCLE & FRAME-STREAM-EXACT (`0/23,040 px`)** | Ported in `c_src/anim_clear_gb.c` (Bank 19): full pre-settled sky fly-in (`$C009=1..3`), Bank 2 25f PCM, Q1 LY scanline mask (`$0092`) & 128f cycling Monster Trophy Parade, Q2 bags/coins, Q3 orbs, Q4 fairies — **`0/23,040 px` across ALL 4 quests (ZERO trophy-box mask!)** |
| Konami Boot Logo, Title Intro Crawl & Attract Mode (P4) | **EXACT / FRAME-STREAM-EXACT (`0/23,040 px`)** | Ported in `c_src/anim_intro_gb.c` (Bank 21): Konami scroll (`WY=$20→$D0`, `351/351f 0px`), Title Intro dark fog/Gargoyle/`0x2E` accent/90f spiral (`578/578f 0px`), 4 Attract-Mode poem slides (`12/12` `0px`), & `$02D9` `START`-skip (`0` RNG calls). Verified in `visual_parity` V11 & `audio_parity` A6-9a/b (`paired_session.py` cold-boots both ROMs symmetrically to Guild) |
| Post-Dismiss Result Certificate, Crest Shrine & Master Ending (P6) | **EXACT / FRAME-LOCKED-CADENCE (`0/23,040 px`)** | Ported in `c_src/anim_ending_gb.c` (Bank 20): Result Certificates (`YES`/`NO`), L6/L10 Crest Shrine, L6/L10 Walk-Down + live 60 Hz Mode 10, Staff Roll & Ending Cards -> Konami Logo (`$C008=0`). Verified in `visual_parity` V10 & `audio_parity` A6-7/A6-8 |

### 3.3 Concrete Bugs Found & Fixed by Dual Parity (All Added as Mandatory Regressions)

1. **C Gameplay — Immediate Orb Pickup `quest_complete=1` (`c_src/game_turn.c`):** Caught by P2 Q3 `0x1991` step 53 (`POPUP_ITEM` entry). Picking up Orb `$07` in Quest 3 immediately sets `quest_complete=1` and spawns Exit Door on `POPUP_ITEM` entry (Bank 1 `$503F -> $5068 -> $0B28/$5D30`). Regression: `test_combat_items_sram.c` (`9i`) + `dual_parity` P2 Q3.
2. **C Gameplay — Simultaneous Kill + Lethal Retaliation `quest_complete` Order (`c_src/combat_monsters.c`, `c_src/game_turn.c`):** Caught by P5 `--sweep 8` Q1 `0x0421` step 65. Killing the final target monster and dying to retaliation on the same turn must enter `GAME_OVER` with `quest_complete == 0` (`$C103 == 0`), matching ASM `$0B28/$0B33`. Regression: `test_combat_items_sram.c` (`9j`) + `dual_parity` `--sweep`.
3. **C Visual — `TARGET_ADJ` Monster Idle Animation Freeze (`c_src/dungeon_view.c`):** Added `g_monster_anim_tick` so monsters advance idle animation only in `SUBSTATE_EXPLORE` and preserve whichever idle frame was displayed before entering `TARGET_ADJ`. Regression: `dual_parity` `P3-V1` (both idle phases).
4. **C Visual — `SCENE_CHARACTER_SHEET` (`c_src/menu_view.c`):** Moved player name from BG `$9842/$9862` to OAM (`Y=32, X=24+i*8`), added status footer icon (`0x16/0x18`) and portrait eye (`0x78/0x7A`) -> `0/23,040 px`. Regression: `dual_parity` P2.
5. **C Visual — `SCENE_ITEM_LOADOUT` (`c_src/menu_view.c`):** Added the 4 standing avatar OAM sprites (`0x80..0x86` Pentaro / `0x88..0x8E` Hinako) before the blessing tree -> `0/23,040 px`. Regression: `dual_parity` P2.
6. **C Visual — Orb Scan / Active Item / Poison / Buff HUD (`c_src/dungeon_view.c`, `c_src/items_sram.c`, `c_src/game_turn.c`):** Ported `Call_000_2c45` (`$8A80`/`$8AC0`), `Call_000_2bc2` (`$AC..$AF`, `$96..$99` + `$9A2C`, `$A8..$AB` + vertical `$9A0F/$9A2F`), and `Call_000_330d` overhead orb sprite (`$70/$74/$78`) -> full-screen `0/23,040 px` Orb Scan with zero HUD mask. Regression: `dual_parity` `P3-V3` + `step3_5_1_hardening` S3.
7. **C Visual — HUD Face Tile `$92..$95` Condition (`c_src/dungeon_view.c`):** Caught by P2 Q2 `0x1991` step 33. `$92..$95` is driven by transient monster-turn `$C108` bit 0, not `quest_complete` (`$C103`). Fixed to keep `$8E..$91` on settled player turns. Regression: `dual_parity` P2 Q2.
8. **C Visual — Overhead Warning & Orb Sprite Palette `OBP1` (`c_src/dungeon_view.c`):** Caught by P5 Q2 `0x0105` step 10. `Call_000_332d` (`$334C`) uses `attr = 0x10` (`OBP1`), not `0x00` (`OBP0`). Regression: `dual_parity` P5 Q2.
9. **C Gameplay/Menu — Guild Cursor Wrapping (`c_src/menu_logic.c`):** Caught immediately by paired interactive play (`play_paired.py` step 16 `UP` on Quest). Bank 1 `$64DC`/`$6505 = {$42, $00, $01, $41}` wraps `UP`/`DOWN` between `0` (Quest) and `1` (Config) instead of clamping. Fixed `step_guild()` and added mandatory regressions in `c_src/tests/test_menu_logic.c` and `tools/verify_paired_play.py` (`PP1`).
10. **C Gameplay — 64-vs-128 Overlay Capacity (`c_src/game_model.h`, `dungeon_engine.c`, `items_sram.c`, `combat_monsters.c`, `game_turn.c`) & `$C266` Zero-Init (`dungeon_engine.c`):** ASM `Call_001_4f0e` (`$4F0E`, `ld hl, $d500; ld b, $80`) supports **128 full overlay slots (`0..127`)**, whereas C previously capped at 63 (`1..63`) and `test_harness.py` truncated ASM reads at 64. Live oracle reproduction confirmed the 64th drop succeeded into ASM `$D53F` while failing in C. Raised C to `DUNGEON_MAX_OVERLAYS = 128u` (slots `0..127`, `+128 B` WRAM, `sizeof(GameModel) = 2,017 B`), zeroed `fairy_cage_under_tile` (`$C266`) on floors without cages, and updated `test_harness.py` to read all 128 bytes of `$D500..$D57F` + `$D600..$D67F`. Regression: `test_combat_items_sram.c` (`9g`) + `verify_paired_play.py` (`PP6f`).

---

## 4. Commands, Coverage by Quest & Seed, and Negative Controls

### Exact Commands
- **Normal Development Regression Gate (26 mandatory suites, fail-closed; includes `dual_parity`, `paired_play`, and `runner_gate_check`):**
  ```bash
  python tools/run_tests.py
  ```
- **Partial Fast Run (skips PyBoy suites; explicitly labeled PARTIAL RUN, NOT the full gate):**
  ```bash
  python tools/run_tests.py --fast
  ```
- **Default Paired Interactive Development Play (side-by-side `GB_C_DET` + `ASM_DET`):**
  ```bash
  python tools/play_paired.py
  # or from c_src/:
  cd c_src && make play
  ```
- **Paired Interactive Options & Explicit Diagnostic Modes:**
  ```bash
  python tools/play_paired.py --seed 0x0105 --visuals fast   # custom seed & fast incremental visuals (default)
  python tools/play_paired.py --visuals full                 # full animation-cycle framebuffer sweep
  python tools/play_paired.py --visuals off                  # state + RNG parity only (recorded in policy)
  python tools/play_paired.py --tui                          # terminal keyboard mode (no GUI window)
  python tools/play_paired.py --script "a,a,a,a,a,a,up,up"   # scripted run via same PairedParitySession engine
  python tools/play_paired.py --replay "<bundle_dir>"        # identity-verified verbatim replay of a saved failure bundle
  python tools/play_paired.py --replay "<bundle_dir>" --asm-rom <other.gb> --allow-identity-mismatch  # explicit diagnostic override
  python tools/play_paired.py --mode standalone-c            # explicit diagnostic: release C ROM (natural RNG)
  python tools/play_paired.py --mode standalone-asm          # explicit diagnostic: unmodified ASM ROM (natural RNG)
  ```
- **Focused Dual-Parity & Paired-Play Verification Suites:**
  ```bash
  python tools/verify_dual_parity.py --seed 0x1991           # 43 checks across 6 scenarios (~45s)
  python tools/verify_dual_parity.py --sweep 8               # 51 checks across 16 traces / 10 seeds (~90s)
  python tools/verify_paired_play.py                         # 44 checks across 6 scenarios (~21s)
  python tools/verify_runner_gate.py                         # 31 runner fail-closed negative controls (~5s)
  ```

### Uninterrupted Cold-Boot Coverage (`P2` + `P5 --sweep 8`, ZERO Mid-Run State/RNG Interventions)

| Suite | Quest | Seed | Outcome Reached | Steps | Floors | Rooms | RNG Calls | Extra Verified |
|---|---|---|---|---:|---|---:|---:|---|
| `P2` (fast gate) | Q1 Monster L1 | `0x1991` | **CLEARED** | 57 | F1–F2 | 2 | 45 | Drop+re-pickup, Heal use, Pause, Clear -> Guild -> SRAM `[2,1,1,1]` -> 2nd Quest Q2 (6 steps, 0 reseeds) |
| `P2` (fast gate) | Q2 Gold L1 | `0x1991` | **CLEARED** | 45 | F1–F2 | 3 | 24 | Warp, Gold popup, Pause, Exit Door clear |
| `P2` (fast gate) | Q3 Orb L1 | `0x1991` | **CLEARED** | 70 | F1–F3 | 5 | 31 | Chests, Warp, room transitions, Orb immediate complete, Exit Door clear |
| `P2` (fast gate) | Q4 Fairy L1 | `0x1991` | **CLEARED** | 103 | F1–F3 | 5 | 47 | Chests, Key -> Fairy Cage rescue, Clear -> Guild -> SRAM `[1,1,1,2]` -> 2nd Quest Q1 (6 steps, 0 reseeds) |
| `P2` (fast gate) | Q1 Monster L1 | `0x0105` | **GAME_OVER** | 53 | F1–F2 | 3 | 38 | Natural combat death -> Game Over (`0/23,032 px`) -> Guild -> SRAM `[1,1,1,1]` -> 2nd Quest Q2 (6 steps, 0 reseeds) |
| `P5` (fast gate) | Q2 Gold L1 | `0x0105` | **CLEARED** | 53 | F1–F2 | 3 | 32 | Overhead warning sprite `OBP1`, multi-turn play, full clear |
| `P5` (fast gate) | Q3 Orb L1 | `0x0105` | **CLEARED** | 54 | F1–F3 | 5 | 31 | Multi-floor exploration, chests, full clear |
| `P5` (fast gate) | Q4 Fairy L1 | `0x0105` | **CLEARED** | 55 | F1–F3 | 5 | 28 | Multi-floor Key + Fairy rescue cutscene (`$C125=$15`), full clear |
| `P5 --sweep 8` | Q1 Monster L1 | `0x0421` | **GAME_OVER** | 65 | F1–F2 | 3 | 35 | Simultaneous 3/3 kill + lethal retaliation (`quest_complete==0`) |
| `P5 --sweep 8` | Q2 Gold L1 | `0x0558` | `EXPLORE` (90 steps) | 90 | F1–F2 | 2 | 30 | Deep multi-turn exploration |
| `P5 --sweep 8` | Q3 Orb L1 | `0x068F` | **CLEARED** | 64 | F1–F3 | 5 | 28 | Multi-floor full clear |
| `P5 --sweep 8` | Q4 Fairy L1 | `0x07C6` | `EXPLORE` (90 steps) | 90 | F1–F2 | 2 | 20 | Deep multi-turn exploration |
| `P5 --sweep 8` | Q1 Monster L1 | `0x08FD` | `EXPLORE` (90 steps) | 90 | F1–F3 | 5 | 52 | Multi-floor combat & exploration |
| `P5 --sweep 8` | Q2 Gold L1 | `0x0A34` | `EXPLORE` (90 steps) | 90 | F1–F2 | 2 | 22 | Deep multi-turn exploration |
| `P5 --sweep 8` | Q3 Orb L1 | `0x0B6B` | **CLEARED** | 87 | F1–F3 | 5 | 33 | Multi-floor full clear |
| `P5 --sweep 8` | Q4 Fairy L1 | `0x0CA2` | **CLEARED** | 51 | F1–F3 | 4 | 32 | Multi-floor `ADJ_ITEM` Key rescue & full clear |

### Focused State-Aligned Diagnostics (Reported Separately from Uninterrupted Play)
- **`P4` (`p4_three_way_focused_aligned`):** 3-way (`ASM_DET == GB_C_DET == NATIVE_C_DET`) pre-floor seeded alignment on Q1 F1 (`0x0105`, combat auto-target) and Q1 F2 (`0x0C00`, cross-room mercy), verifying 0 state diffs and 1-to-1 RNG call stream equality across all 3 implementations.

### Negative Controls (`P6` — All Mandatory, Verified Failing Loudly)
- **N1:** Extra RNG call on C stream -> fails at exact call index (`call_count_mismatch`).
- **N2:** Missing RNG call (1 dropped from C stream) -> fails at exact call index (`call_count_mismatch`).
- **N3a / N3b:** Unknown ASM return PC (`0x3FFF`) in `AsmRngTracer.assert_healthy()` AND C `site_id == 0` -> raise `RngInstrumentationError`.
- **N4:** C 64-entry RNG log overflow (`delta = 65 > 64` AND latched `overflowed = 1`) -> raise `RngLogOverflowError`.
- **N5:** Corrupt/missing C RNG log magic (`"CNRN"` corrupted) -> raises `RngInstrumentationError`.
- **N6:** Gameplay state mutation (`-1 HP` in WRAM) -> detected in `player`.
- **N7a / N7b:** Unrelated pixel corruption (`BG(0,0)`) AND **nearby pixel corruption adjacent to the active `$9497` quirk** (corrupting row 2 `$9495` AND unmasked columns 3–4 on the SAME row 3 `$9496` of tile `0x49`) -> both FAIL parity!
- **N8:** Harness gate enforcement: mandatory skip, empty mandatory scenario (`0` assertions), and `ReadinessTimeoutError` all exit nonzero (`rc = 1`).

---

## 5. Default Paired Interactive Development (`tools/play_paired.py`)

`tools/paired_session.py` (`PairedParitySession`) and `tools/play_paired.py` make deterministic dual parity the default interactive development launch path:

- **Default Behavior (`--mode paired`):** Launches a side-by-side Tk window (`GB_C_DET` left, `ASM_DET` right, 3x scale) with a live telemetry bar (seed, step, scene/phase, player/floor/HP, RNG state & call count, visual tier, and per-action latency). Fails closed immediately if deterministic ROMs or `_g_det_rng_log` symbols are missing (never silently falls back to standalone).
- **Explicit Diagnostic Modes:** `--mode standalone-c` / `--mode natural-rng-c` runs unmodified release `c_src/cave_noire_c.gb` (verified to exclude `_g_det_rng_log`), and `--mode standalone-asm` / `--mode natural-rng-asm` runs unmodified bit-identical `src/game.gb`.
- **Fail-Closed Discrepancy Handling, Identity-Verified Replay & Signatures:** Halts immediately on any state, RNG call-stream, visual, instrumentation, overflow, or timeout error; writes a complete schema-v3 failure bundle under `scratch/test_failures/paired_play/` (`git_commit`, fresh on-disk ASM/C ROM + `.noi` SHA-256 hashes, `_g_model_layout` metadata, seed, initial SRAM, comparison policy, complete `action_history`, canonical `divergence_signature`, diffs, paired screenshots + diff heatmap, paired savestates, and exact `--replay` command).
  - **Strict Identity Gate:** Normal `--replay` verifies on-disk ASM ROM, C ROM, `.noi`, and layout identities before replaying and fails closed (`ReplayIdentityError`) if any recorded identity is missing or differs (including an in-place rebuilt ROM at the recorded path).
  - **Explicit Diagnostic Override:** Intentional experiments against a different ROM or legacy bundle require `--allow-identity-mismatch` (`--diagnostic-override`) and are explicitly reported as `DIAGNOSTIC_OVERRIDE_MISMATCH` / `DIAGNOSTIC_SIGNATURE_MATCH` — never `IDENTITY_VERIFIED` `EXACT_REPRODUCTION`.
  - **Exact vs. Weak Reproduction Classification:** `EXACT_REPRODUCTION` requires both verified binary identity AND an identical normalized `divergence_signature` (`step_index`, `action`, `kind`, and exact differing fields/values). Same step/action/kind with different differing values is classified `WEAK_MATCH_SAME_KIND_DIFFERENT_SIGNATURE`; legacy bundles lacking a signature/diff are classified `WEAK_MATCH_LEGACY_NO_SIGNATURE`.
- **Expanded Gameplay-State Coverage ([`docs/STATE_PARITY_INVENTORY.md`](STATE_PARITY_INVENTORY.md)):** Every dungeon action boundary now compares core normalized state PLUS `floor_meta` (`theme_id`, `max_floor`, `spawn_tier`, `layout_tier`, `floor_transform`, special rooms, `floor_grid[64]`, `visited_rooms`, `bgm_muted`), `all_rooms` (ALL active AND inactive rooms `1..room_count`: headers, normalized `secret_cursors`, `monster_budget`, 128-slot normalized `tiles` + `overlay_under_tiles`, and `dark_rows`), `hidden_state` (`item_pool[32]`, `fairy_cage_under_tile`, `monster_spawn_counter`, `replace_class_a/b`, `room_spawn_bucket`, `last_orb_scan_result`, ATK/DEF bonuses, active sub-menu cursors), `monsters_extended` (`attack`, `combat_table`, `defense`, `drop_item`, `anim_mask`, Mimic `mimic_awake`/`mimic_initial_hp`), and full `512/512` `sram_low_nibbles`. Guarded by targeted negative controls (`PP6a`–`PP6f`).
- **Measured Interactive Responsiveness (Windows host, headless PyBoy backend, with full extended state checks):**
  - Full 29-action cold-boot menu + Config/Name + SRAM + dungeon trace (`--visuals fast`): **`p50 = 13.8 ms`**, **`p95 = 116.7 ms`** (Item Loadout reveal), **`max = 254.2 ms`** (initial cold boot).
  - Live 31-action Q1 `0x1991` combat + `TARGET_ADJ` (including `ANIM-FROZEN-PHASE`) + Heal `POPUP_STAT` + B2F stairs descent (`--visuals fast`): **`p50 = 27.3 ms`**, **`p95 = 125.0 ms`**, **`max = 249.7 ms`**.
  - Seed `0x0105` dungeon trace by visual policy: **`--visuals fast` `p50 = 20.1 ms`**, **`--visuals full` `p50 = 25.9 ms`**, **`--visuals off` `p50 = 11.2 ms`**.
- **Usability & Coverage Limits (Honestly Disclosed):**
  - Paired interactive play is **step-based at semantic action boundaries** (one discrete keypress per turn/menu action), not continuous 60 fps held-button real-time streaming.
  - **Audio parity** is not yet compared during paired interactive play (`audio_compared: false` in `ComparisonPolicy`; live audio remains gated independently by `step3_5_1_hardening` S2).
  - **Remaining unmapped/non-comparable internals** (documented in [`docs/STATE_PARITY_INVENTORY.md`](STATE_PARITY_INVENTORY.md)): per-class ASM monster scratch bytes `+$0B..+$0F` (`ai_state`/telegraph counters, compared `GB_C <-> NATIVE_C` and behaviorally via movement/combat outcomes vs ASM), per-tick `anim_state` toggle, `profile.name_len` outside `step3_4_5f_persistence`, and transient single-frame cutscene/animation scratch. This is **not** a claim of exhaustive whole-WRAM equivalence.
  - **Visual gaps:** None — all P1–P6 visual & cutscene phases (including P4 Konami/Title Intro/Attract Mode in V11 and P6 Certificates/Shrine/Endings in V10) are verified live against ASM in `verify_visual_parity.py`.

---

## 6. Remaining Limitations & Standing Policy

- **Unobserved / Non-Mapped Fields:** `monsters_ai_state` (ASM `+$0F` internal packing vs C `ai_state`, compared `GB_C <-> NATIVE_C` only), C 64-vs-128 overlay slot ceiling, and audio waveform equality (covered separately in `step3_5_1_hardening` S2).
- **Non-Frame-Locked Timing:** Controlled parity compares settled action boundaries and animation-cycle frames (not VBlank-for-VBlank timing), and suppresses `$05E2` idle RNG + `$16DE` celebration RNG. Unmodified `src/game.gb` and natural-RNG tests remain mandatory independent gates.
- **Intentional Always-On C-Build Title Screen Credit & `CAVE_NOIRE_ENHANCED`:**
  - All C builds (`cave_noire_c.gb`, `cave_noire_c_deterministic.gb`, `cave_noire_c_autoplay.gb`, `cave_noire_c_enhanced.gb`) render `"gh spotco@cave-noire-decomp"` on Title Screen BG Row 17 (`y=136..143, x=8..151`, `c_src/title_overlay.h`). This known parity mismatch is surgically excluded via `verify_dual_parity.title_credit_overlay_mask()` (`DOCUMENTED-EXCEPTION`), while all remaining `21,888 px` of the Title Screen remain strictly gated at `0 px` diff vs. ASM.
  - Defining `-DCAVE_NOIRE_ENHANCED=1` (`cd c_src && make enhanced` -> `c_src/cave_noire_c_enhanced.gb`) enables parity-breaking enhancements starting with `"Enhanced"` on Title Screen Row 9 (`y=72..79`); leaving `CAVE_NOIRE_ENHANCED` undefined preserves full ASM parity (except the explicitly excluded Row-17 credit).
- **Pause-on-Discrepancy Rule:** Whenever a genuine parity discrepancy is observed during development, pause feature work, save the reproducer, diagnose and fix confirmed bugs, add a mandatory regression, and rerun affected and full `python tools/run_tests.py` gates before resuming.
