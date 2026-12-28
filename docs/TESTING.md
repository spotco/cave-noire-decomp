# Cave Noire Testing & Verification Guide

This document defines the reusable testing foundation, verification layers, assertion
taxonomy, deterministic RNG protocol, and standing testing requirements for the Cave Noire
decompilation and C port.

## Quick Start (One Command)

Run the complete verification suite from the repository root:

```bash
python tools/run_tests.py
```

Useful options:
- `python tools/run_tests.py --fast` — skip headless PyBoy emulator suites (runs ASM bit-identical check, native desktop C unit tests, ASan/UBSan sanitizers, disposable-copy mutation tests, GBDK build, and layout manifest drift checks).
- `python tools/run_tests.py --seed 0x1991` — override the uint16 RNG seed used in differential emulator tests.
- `python tools/run_tests.py --stress 10 --seed 0x1991` — append `N` seeded ASM-vs-C differential stress cases across quests 1–4, levels 1–10, and floors 1–`max_floor`.

The runner prints per-suite status (`PASS`, `PASS(XF)` when explicit known divergences exist, `FAIL`, `SKIP`), assertion tiers, timings, and summary counts (separating `known_divergences(XFAIL)` and `unexpected_passes(XPASS)` from passing equivalence checks), and exits with a **nonzero status code** if any suite fails or any mandatory scenario is skipped/empty.

---

## Verification Layers

Prefer **native desktop C unit tests** for pure platform-independent logic (`game_model.h`,
`menu_logic.c`, future dungeon/combat rules) and **headless PyBoy integration/differential
tests** for hardware-dependent behavior (LCD/VRAM rendering, joypad timing, full ROM flow,
and ASM oracle state comparison).

| Suite | Command | Tier | What It Verifies |
| --- | --- | --- | --- |
| `asm_bit_identical` | `cd src && make verify` | `BIT-IDENTICAL` | Rebuilds `src/game.gb` (EN) and `src/game_jp.gb` (JP) and checks exact MD5 match against archived reference ROMs (`9cf7725b41ee950f58c33e060718c2cf` EN, `10d92861e262069ce31559e12b927aa0` JP). Preserves the unmodified ASM oracle. |
| `native_c_unit_tests` | `cd c_src && make test-native` | `UNIT` + `FUZZ` | Compiles pure C99 modules (`menu_logic.c`, `dungeon_engine.c`, `player_world.c`, `combat_monsters.c`, `items_sram.c`, `game_turn.c`, `cn_data.c`, `cn_core.c`, `cn_native_backend.c`) with host GCC/Clang (`-std=c99 -Wall -Wextra -Werror`) with zero GBDK or PyBoy dependencies. Runs 7 binaries (`test_menu_logic` 228, `test_dungeon_engine` 4,891, `test_player_world` 163, `test_combat_items_sram` 697, `test_portable_contract` 2,179 — 8,158 unit/contract assertions total — plus `examples/headless_consumer` and `test_fuzz_invariants`: **120,000 reproducible randomized actions**, deterministic hash `0xFDC7CD38`) and builds `cave_noire_tui` & `native_trace_runner`. |
| `native_c_sanitizers` | `cd c_src && make test-sanitizers` | `UNIT` + `SAN` | Compiles and runs all 5 native C99 unit/contract suites, `examples/headless_consumer`, `frontend/cn_tui` (`cave_noire_tui`), `test_fuzz_invariants` (**120,000 actions**), and `native_trace_runner` (9 binaries total) under `-fsanitize=address,undefined -fno-sanitize-recover=all` (`tools/run_sanitizers.py`, using host GCC/Clang or transparent WSL Ubuntu GCC on Windows hosts whose MinGW lacks libasan/libubsan). Never silently skips. |
| `native_c_coverage` *(diagnostic)* | `cd c_src && make test-coverage` (`python tools/report_coverage.py`) | `DIAGNOSTIC` | Compiles the portable C99 core & 5 native unit/contract suites into a disposable temp directory with `gcc -O0 --coverage`, summarizes per-file line & branch coverage (`3,558/4,230` lines = `84.1%`, `2,098/3,260` branches = `64.4%` at Step 3.4.6) plus uncovered functions via `gcov -b --json-format`, and prints the Gameplay Behavior Differential Coverage Matrix. **Informational only** — no 100% threshold is imposed and coverage is never equated with behavioral parity. |
| `mutation_sensitivity` | `python tools/run_mutation_tests.py` | `MUTATION` | Copies `c_src/` to a disposable temporary directory (never touching tracked files), applies **13 curated mutations** (including `fx2_death_skips_lit_floor_darkening` and `gold_pickup_skips_immediate_quest_complete`), confirms all **13/13** are **KILLED**, and runs a control proving the pre-3.4.5B tautological Mimic check let `mimic_no_attack_after_waking` survive. |
| `gbdk_c_build` | `cd c_src && make` | `BUILD` | Compiles and links `c_src/cave_noire_c.gb` (256 KB MBC5, Bank 0 runtime/gfx/dungeon_view/SRAM/audio trampolines, Banks 1–7 exported EN assets + Bank 7 audio/tile-anim tables, Bank 8 `dungeon_engine`, Bank 9 `combat_monsters`, Bank 10 `items_sram`, Bank 11 `player_world`, Bank 12 `menu_logic` + `game_turn`, Bank 13 `cn_core`, Bank 14 `cn_data` + `menu_view` + `dungeon_overlay`, Bank 15 `sound_gb`) with GBDK-2020/SDCC with zero compiler/linker warnings, emitting `.noi`/`.map` symbols and embedding `_g_model_layout` v6. |
| `layout_manifest_check` | `tools/run_tests.py` (uses `tools/test_harness.py`) | `UNIT` | Validates 16-bit `_g_model_layout` v6 (`sizeof(GameModel)=1886B` SM83 / `1898B` host `<= 4096B` WRAM ceiling, 105 fields, `room_stride=115B`, `monster_stride=14B`) and runs 6 negative drift checks (corrupted magic, version, WRAM overflow, field count, offset order, trailer). |
| `repro_infra_check` | `python tools/verify_repro_infra.py` | `REPRO` + `EXACT` | Captures a live paired ASM+C failure bundle and verifies schema v3 metadata (git commit ID, ROM SHA-256 hashes, chronological `event_log`), verbatim log replay (`replay_event_log()`), and paired savestate capture/restore (`load_state_file()`). |
| `harness_integrity` | `python tools/verify_harness_integrity.py` | `HARNESS` | Self-tests the harness itself (Steps 3.4.5A/B/C): deliberate ASM & C readiness timeouts (`ReadinessTimeoutError` + repro bundle), deliberate missing fixture (`FIXTURE_FAIL`), zero-assertion & mandatory-skip gate failure, failed assertion bundle, `XFAIL` vs `PASS`/`XPASS` separation, full replay of ALL `RomSession` ops (`button_press`/`button_release`/`write_bytes`/`write_sram`/`seed_rng` with reason), static audit verifying zero raw `.pb.button_*`/`.pb.memory[]` bypasses in `verify_c_*.py`, unequal snapshot-count failure in `compare_snapshot_sequences()`, and 3-way `replay_divergence_bundle()` verification. |
| `diff_foundation` | `python tools/verify_diff_foundation.py --seed 0x1991` | `3-WAY DIFF` | Exercises the 3-way normalized snapshot & replay engine (`tools/diff_engine.py`) across `ASM` (PyBoy), `GB_C` (PyBoy), and `NATIVE_C` (`native_trace_runner`): CLI-seeded 3-way floor + `A`/`B` Item Menu parity (`EQUIV`), seed `0x0105` approach & auto-target lock-on (`EQUIV`), seed `0x0C00` wall-bump + `B` Wait + `A`/`B` Item Menu (`EQUIV`), seed `0x0C00` cross-room `room_entry_mercy` `$C25F` `0->1->0` lifecycle (`EQUIV`), seed `0x0C00` poison 5-turn / 4-HP countdown (`EQUIV`), seed `0x0105` simultaneous `B+Up` input priority (`EQUIV`), and 3-way dark-floor + two-stage Item Menu (`Heal`, `Attack`, `Cloak`, `Lamplit`, `EQUIV` — upgraded from host-only in Step 3.4.5E). |
| `c_screen_smoke` | `python tools/verify_c_step2.py` | `SMOKE` + `EXACT` | Boots `cave_noire_c.gb` in headless PyBoy, navigates all 7 interactive menu screens, asserts exact scene IDs and distinct non-blank (>= 3 shades) framebuffers. **Not an equivalence test.** |
| `step3_1_oracle_diff` | `python tools/verify_c_step3_1.py` | `EQUIV` + `REPRO` + `INVARIANT` | Replays deterministic menu input sequences on both `src/game.gb` and `cave_noire_c.gb`, checking cross-build equivalence (`EQUIV`), same-seed repeatability (`REPRO`), and invariants (`INVARIANT`). |
| `step3_2_dungeon` | `python tools/verify_c_step3_2.py` | `EQUIV` + `REPRO` + `INVARIANT` + `SMOKE` | Runs a fast curated differential matrix (all 4 quests, levels 1 & 4, lit & dark floors, 2–8 rooms, Gold/Fairy/Orb/Warp/final-floor `$07` rules) against untouched `src/game.gb`, plus optional `--stress N` seeded differential stress mode. |
| `step3_3_player_world` | `python tools/verify_c_step3_3.py` | `EQUIV` + `REPRO` + `EXACT` + `INVARIANT` + `SMOKE` | Differentially tests ASM-vs-C movement, wall-bump collision/facing, cross-room transitions, and stairs descent (`EQUIV`, strict timeouts, no silent fallback), plus C emulator integration for dark-floor 3x3 reveals, secret passage `?` warning/carving/traversal, warp round-trips, hole/lava hazards, exit door clear, and same-seed action replay (`REPRO`). |
| `step3_4_combat_items` | `python tools/verify_c_step3_4.py` | `EQUIV` + `REPRO` + `EXACT` + `INVARIANT` + `SMOKE` | Differentially tests ASM-vs-C starting tree-blessing inventory & remaining 32-byte item pool (`$6750`), byte-for-byte floor monster spawning across all 4 quests, Step 0–2 approach + auto-target lock-on (`$C125=7`) + direct `A` first-strike `CalculateDamage` parity (zero mid-scenario WRAM teleportation!), C two-stage item-menu/spell/buff integration (mandatory fixtures), and MBC5 cartridge SRAM persistence & cold-reboot reload. |
| `step3_4_5d_monsters` | `python tools/verify_c_step3_4_5d.py` | `3-WAY 26-CLS` + `COMBAT` | 3-way (`ASM` vs `GB_C` vs `NATIVE_C`) verification of ALL 26 monster classes (`class_id=2..27`), all 4 footprints (`1x1, 1x2, 2x1, 2x2`), all 23 moving classes across 11 natural floors × 5 turns, all 5 player-reactive classes present in `active_room`, multi-turn combat with Sword+2 & low-HP Table 1 (`hp<3`) sequential kills, Shield+5 `2*atk<def` (`base=1`) boundary, `DEF=99` passive class 23 immunity, and sleeping Mimic (`class 25`) auto-target skip, manual target & kill. |
| `step3_4_5e_items_world` | `python tools/verify_c_step3_4_5e.py` | `3-WAY ITEMS+WORLD` | 12-scenario 3-way (`ASM` vs `GB_C` vs `NATIVE_C`, **0 mid-scenario RNG interventions**, 139 assertions) suite covering: two-stage Item Menu (`$C125=2/3`) & empty-inv lock, Drop normal/Sword/Shield (`$C125=$0E`) & blocked drop, Heal-B/Antidote/Defense/Orb (`$C125=$18`), Fire/Faigaa/Change, Stairs (`max_floor` guard) & Boulder hole/bevel/block, Flight hazards (monster reject/Crumble/Hole/Lava), Crumble collapse (`$1F->$0F->$0E`/stay-fall) + Hole `$1E` + Cracks `$1D/$23`, Fairy rescue full side-effects, Orb live-count Exit Door lock/re-lock, Chest 2-step + `$06/$12/$18/$10` pickups, Secret passage carve + blocked/clear Warps, and Stairs descent poison tick without buff tick (3.4.5C overlap). |
| `step3_4_5f_persistence` | `python tools/verify_c_step3_4_5f.py` | `ASM<->C SRAM+MENUS` | 6-scenario ASM-vs-C differential suite (44 assertions, 512/512 low-nibble SRAM parity across MBC2 `0xF0` ↔ MBC5 `0x00`): blank SRAM init (`$0EF5`), Config Submenu (`$67B0` Exit/Rename/Erase + OK/NO prompt), Avatar (`$6231`), Name Entry (`$6300` 4×15 wrap, backspace, slot-7 overwrite, `END` `$3B`), blank-name `$3A x 8` SRAM save vs Quest Select default name fill (`$6456`), Quest Cursor (`$A007`/`$A008`) & Level Select early persist (`$60F1`), Master Clear (`0x0B`) load/preserve/advance & re-clear no-downgrade (`$5D5C`/`$0FB7`), attempt/clear BCD counters (`$0FCF`/`$1007`), and live bidirectional `ASM ↔ C` `.ram` interop. |
| `step3_4_5g_stress_edges` | `python tools/verify_c_step3_4_5g.py` | `3-WAY EDGES+4Q` | 7-scenario 3-way (`ASM` vs `GB_C` vs `NATIVE_C`, 105 assertions: `48 EQUIV`, `54 EXACT`, `3 INVARIANT`) suite closing 3.4.5D/E follow-ups: **G1** `[CONTROLLED-RNG]` live surviving Mimic (`cls 25`) wake & immediate retaliation + follow-up retaliation; **G2** `[UNCONTROLLED-RNG]` explicit reactive AI path assertions (Chaser `cls 2`, Skittish `cls 8`, Charger `cls 5` telegraph + charge); **G3** `[CONTROLLED-RNG]` live Room-Entry Mercy (`$C25F`) combat damage cap (`1` HP on entry, uncapped next turn); **G4** Cloak (`$0A`) stealth `[UNCONTROLLED]` & Defense (`$09`)/Attack (`$08`) live buff combat `[CONTROLLED]`; **G5** `[UNCONTROLLED-RNG]` multi-tile death drops (`$5F62` pat `1/2/3`) & death light/dark effects (`$5F96` `fx=1` dark illuminate, `fx=2` lit-floor full darken); **G6** Boulder (`$05`) on Lava/Crack/monster reject & Stairs/Key rejections `[UNCONTROLLED]` + Gold-B (`$11`) pickup & immediate `quest_complete=1` `[CONTROLLED]`; **G7** `[UNCONTROLLED-RNG]` 14-action multi-turn traces across all 4 quests (Q1 Monster L2 F1, Q2 Gold L2 F2, Q3 Orb L3 F2, Q4 Fairy L2 F1) with 0 mid-scenario RNG overrides. |
| `step3_4_7_alt_frontend` | `python tools/verify_c_step3_4_7.py` | `4-WAY TUI+SRAM` | 10-scenario (`82` checks: `32 EQUIV`, `26 EXACT`, `24 INVARIANT`) suite verifying the standalone pure-C99 desktop TUI frontend (`c_src/frontend/cn_tui.c` -> `c_src/build/cave_noire_tui`): static public-contract boundary check (includes ONLY `cn_core.h`, zero `GameModel` internals), EN/JP full-ROM vs 32 KB `--banks-only` parity, full 12-scene menu-to-dungeon rendering + water tile `0x13` (`'w'`) + event log, **4-way trace parity** (`ASM == GB_C == NATIVE_C == ALT_FRONTEND` across seed `0x0105` auto-target, seed `0x0C00` wall-bump/wait/menu & room-entry mercy, and all 4 quests Q1–Q4 via natural menu entry), and live bidirectional `ASM (MBC2) <-> ALT_FRONTEND` 512-byte atomic `.ram` persistence interop (including Master Clear `0x0B`, unwritable-save recovery, and truncated/directory save-read protection without clobbering disk files). |
| `step3_5_visual` | `python tools/verify_c_step3_5_visual.py` | `TIER1-3+APU` | 8-scenario (`66` checks: `23 EQUIV`, `35 EXACT`, `5 INVARIANT`, `3 SMOKE`) visual & audio verification suite (Step 3.5 complete): **Tier 1** OAM/VRAM integrity (zero blank sprites, full `1x1`/`1x2`/`2x1`/`2x2` footprints, 4-corner reticules), **Tier 2** order-independent BG/OAM pixel-hash parity vs `src/game.gb` (Tarantulas, multi-tile Pester/Knight/Ogre, dark eyes, sleeping Mimic, Fire/Faigaa aim cursors), **Tier 3** 100% pixel-exact (`0/23,040` px diff vs `src/game.gb`) 160×144 framebuffer parity across **12 canonical screens** (Guild, Config Submenu, Avatar Select, Name Entry, Guild Stats Overlay Page 1 & Page 2 via `START+LEFT+B`, Quest Select, Level Select, Lit Room F1, Dark Room F4, Item Menu Action `$C125=2`, Item Menu Slot `$C125=3`), plus Popups (`GOLD`/`ITEM`/`STAT`) & Outcomes (`GAME_OVER`/`QUEST_CLEAR`), live Bank 7 animated BG tiles (`$95F0` 4-frame dark fog + `$9310` theme tile), and live 4-channel Game Boy APU (`rNR52`, `$FF11–$FF25`) + Bank 2 PCM Voice (`$792B`) playback. |

---

## Assertion & Outcome Taxonomy

Every automated check must declare its assertion strength and scenario outcome honestly:

**Assertion Tiers:**
- **`BIT-IDENTICAL`** — Byte-for-byte cryptographic hash match against archived reference ROMs.
- **`UNIT`** — Compiled desktop C unit assertion against pure logic, failure paths, or ROM reference tables (plus `UNIT+SAN` under ASan/UBSan).
- **`MUTATION`** — Disposable-copy mutation test proving the suite detects (kills) injected behavioral bugs.
- **`EQUIV`** — Cross-implementation equivalence (`GB_C` vs. untouched `src/game.gb` ASM oracle, or `GB_C` vs. `NATIVE_C` `HOST-PARITY`).
- **`REPRO`** — Same-seed reproducibility, chronological log replay, or savestate restoration repeatability on the same build.
- **`EXACT`** — Single-build exact value, scene ID, or metadata assertion.
- **`INVARIANT`** — Behavioral guarantee (e.g., BFS room connectivity, slot 0 Heal, chest count, RNG sensitivity) where cross-implementation byte equality is not claimed.
- **`SMOKE`** — Basic liveness or visual sanity check (e.g., screen boots without crashing and renders >= 3 distinct shades).

**Scenario / Gate Outcomes (tracked separately from assertion counts):**
- **`PASS`** — Scenario met `min_assertions` with zero failures, fixture failures, or known divergences.
- **`FAIL`** — Assertion failure, unexpected readiness timeout (`ReadinessTimeoutError`), or mandatory scenario with 0 assertions. Fails the gate.
- **`FIXTURE_FAIL`** — Mandatory scenario precondition (`require_fixture()`) could not be established. Fails the gate.
- **`XFAIL` (`KNOWN_DIV`)** — Explicitly demonstrated, tracked behavioral divergence against the ASM oracle. Reported separately from `PASS` and never inflates `EQUIV` pass counts; captures reproducible artifacts. If an expected divergence stops occurring, surfaces as **`XPASS`**.
- **`SKIP`** — Skipped check/scenario. Any **`mandatory=True` skip fails the gate**; optional skips remain visible in summary counts.

**Never describe `SMOKE`, `INVARIANT`, `REPRO`, or `XFAIL` checks as passing `EQUIV` cross-implementation equivalence tests.**

---

## Harness Integrity & 3-Way Differential Rules (Steps 3.4.5A / 3.4.5B)

1. **Strict Readiness Timeouts:** `wait_asm_ready()`, `wait_c_ready()`, `tap_asm()`, and `tap_c()` require explicit acceptable terminal states (e.g., `acceptable_states=(1, 7)` when targeting lock-on is valid) and raise `ReadinessTimeoutError` with full WRAM/state diagnostics on timeout.
2. **Zero Unlogged PyBoy Operations:** All inputs, ticks, memory writes, justified RNG overrides (`reason=...`), and MBC5 SRAM writes MUST go through `RomSession` (`tap`, `button_press`, `button_release`, `tick`, `write_u8`, `write_u16_le`, `write_bytes`, `write_sram`, `record_rng_seed`) so `event_log` replays verbatim. Verified statically by `tools/verify_harness_integrity.py`.
3. **No Mid-Scenario State Corrections in `EQUIV` Tests:** Tests claiming end-to-end equivalence must NEVER edit WRAM mid-scenario to realign a diverged entity. Symmetric pre-window fixture setup before the comparison window is allowed when explicitly documented.
4. **3-Way Normalized Snapshots (`tools/diff_engine.py`):** Compares `ASM`, `GB_C`, and `NATIVE_C` (`c_src/build/native_trace_runner`) on semantic gameplay state (player, monsters, `turn_phase`, `target`, inventory, normalized active-room tiles/overlays, dark rows, status including `room_entry_mercy` `$C25F`, quest, RNG where comparable) — never raw C struct bytes, padding, or rendering internals. Fails loudly if snapshot counts differ between implementations (`compare_snapshot_sequences()`). Non-comparable fields are documented explicitly in `FIELD_COMPARABILITY`:
   - `rng_state`: comparable `GB_C ↔ NATIVE_C`; NOT directly comparable with `ASM` across multi-frame actions because `ASM` ticks `$C011` every VBlank idle frame.
   - `monsters_ai_state`: comparable `GB_C ↔ NATIVE_C`; NOT directly comparable with `ASM` (`+$0F` packs class-specific internal flags differently).
   - `inventory`: always comparable `GB_C ↔ NATIVE_C`; comparable with `ASM` when starting inventory is aligned pre-window (`compare_inventory_with_asm=True`).
5. **Failure & Divergence Bundles (schema v3):** `capture_failure_bundle()` writes `repro.json` (schema v3: `outcome`, `git_commit`, `git_dirty`, `seed`, `first_divergence`, `before_state`/`after_state`, `state_diff`, `rng_interventions`, per-session `rom_sha256` & complete chronological `event_log`, `native_script`, and CLI `repro_cmd`), paired PyBoy `.state` files, and screenshots under `scratch/test_failures/`. `replay_divergence_bundle()` replays saved bundles verbatim across `ASM`, `GB_C`, and `NATIVE_C`.

---

## Avoiding Silent Struct-Offset Drift (`_g_model_layout` v6, 16-Bit Capacity)

Python emulator tests must **never** hardcode C struct offsets.

1. `c_src/model_layout.c` compiles a ROM Bank 0 manifest (`const uint8_t g_model_layout[]`, **schema v6**) using SDCC's own `sizeof(GameModel)` and `offsetof(GameModel, ...)` macros encoded as **16-bit little-endian** values (supporting `GameModel` up to 65,535 bytes, with compile-time C99 assertions enforcing `sizeof(GameModel) <= 4096` SM83 WRAM ceiling), wrapped with magic bytes (`"CNLY"`), schema version (`6`), field count (`105`), and a `0xA5` trailer.
2. `tools/test_harness.py` (`GameModelLayout.load()`) resolves `_g_game` and `_g_model_layout` from `c_src/cave_noire_c.noi`, reads the manifest from `c_src/cave_noire_c.gb`, computes `room_stride` directly from `dungeon.rooms[1].active - dungeon.rooms[0].active` and `monster_stride` directly from `combat.monsters[1].class_id - combat.monsters[0].class_id`, and validates magic, version, field count, WRAM budget, strictly monotonic 16-bit offsets, and trailer before reading any WRAM field.
3. When adding or reordering fields in `GameModel` (`c_src/game_model.h`):
   - Update `g_model_layout[]` and `MODEL_LAYOUT_FIELDS` in `c_src/model_layout.c` and `LAYOUT_FIELDS` in `tools/test_harness.py` together.
   - Bump `LAYOUT_VERSION` whenever field ordering or encoding changes incompatibly.
   - If the two ever drift, `GameModelLayout.load()` raises `RuntimeError` immediately rather than reading wrong WRAM bytes silently.

---

## Failure Reproduction Bundles

When an emulator check fails under `CheckRecorder` with a reproduction context (`set_repro_context()`), `tools/test_harness.py` automatically writes a self-contained, replayable reproduction folder under `scratch/test_failures/<suite>/<label>/` containing:
- `repro.json` (schema v2): `git_commit` + `git_dirty`, per-session `rom_sha256`, exact RNG `seed`, failure detail, structured ASM vs. C `state_diff`, complete chronological `event_log` (recording standalone `tick`, controller `tap`, direct `write_u8`/`write_u16_le`, and `seed_rng` overrides in exact order), `frames_elapsed`, and exact CLI `repro_cmd`.
- `<session>.state`: PyBoy binary savestate for each open session (restorable via `RomSession.load_state_file()`).
- `<session>_screen.png`: 3x upscaled screenshot at the point of failure.

Saved `event_log` entries can be replayed verbatim onto a fresh `RomSession` via `RomSession.replay_event_log()`, verified continuously by `tools/verify_repro_infra.py`.

---

## Deterministic Randomness Protocol

- **ASM Oracle (`src/game.gb`)** is **never patched or modified** for testing. Differential tests inspect and seed its 16-bit LCG WRAM state directly at `$C011–$C012` via `read_asm_rng()` / `seed_asm_rng()` in `tools/test_harness.py`.
- **C Build (`c_src/cave_noire_c.gb`)** exposes `GameModel.rng_state` through `_g_model_layout`, inspected and seeded via `read_c_rng()` / `seed_c_rng()`.
- **Reproducibility:** Pass `--seed <uint16>` to `tools/run_tests.py` or `tools/verify_c_step3_1.py` (default `0x1991`). Two runs with the same seed and identical frame/input schedule must produce exact identical post-roll state and outputs.
- **Equivalence vs. Invariants:** Only assert `EXACT` C-vs-ASM RNG output parity for subsystems whose RNG algorithm and lookup tables have been ported verbatim; otherwise assert per-build seeded reproducibility (`EXACT`) plus cross-build behavioral rules (`INVARIANT`) and disclose the discrepancy explicitly.

---

## Known Discrepancies & Untested Behavior (Current Baseline)

To keep verification claims strictly truthful, demonstrated divergences and remaining gaps are explicitly tracked:

### Resolved in Step 3.4.5C (Replaced by Mandatory Positive 3-Way `EQUIV` Regressions)
- ~~Auto-target / first-strike lock-on (`3.4.5C-auto-target`)~~ → Fixed (`try_auto_target_adjacent_monster()` matching Bank 0 `$3D8F–$3E07` + `Bank1_57BB`; `$3C3E` vs `$3C32` `B`-cancel semantics) and promoted to 3-way `EQUIV` (`diff_foundation` S2, `step3_4_combat_items` S3).
- ~~Wall-bump turn consumption (`3.4.5C-wall-bump-turn`)~~ → Fixed (`WORLD_EVENT_BLOCKED` advances turn & monsters matching `$C126=7 -> $3E3F -> $C10A=2`) and promoted to 3-way `EQUIV` (`diff_foundation` S3).
- ~~Dungeon `A`/`B` input bindings, `Call_000_3392` `R>L>U>D>A>B` priority, room-entry mercy (`$C25F`), poison 5-turn/4-HP timing (`$33B6+$0B46`), and monster occupancy guards~~ → Fixed and covered by 3-way `EQUIV` (`diff_foundation` S1, S3–S6) + native unit tests (`test_combat_items_sram` section 7).

### Resolved in Step 3.4.5D (All 26 Monster Classes & Combat Boundaries — Verified 3-Way `EQUIV`)
- Audited all 26 monster classes (`2..27`) against `src/bank_001.asm` (`$451F–$4945`, `$59F1–$5D5B`, `$7899–$7FF0`) and fixed 10 defects in `c_src/combat_monsters.c`: chasers (`2, 20, 23`) targeting behind player (`$7C00`), wall-follower `$7C81` `bit 5` re-entry fallback, charger (`5`) off-room 8-step wander table `$7A9B` + hazard-ignore, diagonal mover (`10`) exact DL/DR/UR/UL vectors + billiard reflection (`$7E3E`), class `14` reverse hazard-ignore (`$7EF7`), hazard-ignore on classes `22, 26, 27`, Mimic (`25`) wake-before-retaliate (`$7FBA`), multi-tile leading-edge passability (`$4613–$47FF`), and Bank 2 table lookup bounds (`< 28u` for classes `26, 27`). Covered by 131 new native unit assertions (`618` total in `test_combat_items_sram`) and 3-way `ASM`/`GB_C`/`NATIVE_C` suite `step3_4_5d_monsters` (all 26 classes present in tested traces; does not imply every reactive or combat branch was demonstrated).

### Resolved in Step 3.4.5E (Items, Menu Sub-Dialog, World & Quests — Verified 3-Way `EQUIV`)
- Audited Bank 0 (`$2D8B`, `$3392–$38A7`, `$0B9B–$0CEF`), Bank 1 (`$408A–$451E`, `$4DBF–$5399`, `$5D40–$5E12`, `$6902–$69BC`) and confirmed 11 defects against `src/game.gb` before fixing them:
  1. **Two-stage Item Menu (`$C125=2 -> $C125=3`):** Action-first (`0=Use, 1=Drop, 2=Close`, empty inventory locked to Close) -> 2×4 slot grid skipping empty slots, `B` back to `$C125=2`, no-op items stay in `$C125=3`, slot zeroes on use/drop (`$4EBC/$4EC8`) without immediate compaction until next menu open (`$4DE9`) or pickup (`$36F4`). Converted `diff_foundation` Scenario 7 from host-only to full 3-way `ASM == GB_C == NATIVE_C` `EQUIV`.
  2. **Popup phases (`$C125=4/5/$0E/$18`):** `POPUP_GOLD` (`4`), `POPUP_ITEM` (`5`, updates Orb `$C16C` on entry, `A`-only dismiss), `POPUP_STAT` (`$0E`, used by Heal/Heal-B/Antidote/Attack/Defense/Drop Equip/Pickup `$06`/`$12`/Equip), and `POPUP_ORB` (`$18`, consumes 1 turn on `$451C -> $348C` dismiss without consuming Orb).
  3. **Flight (`$0C`) landing hazards (`$5399 -> $348C -> $6902`):** Landing on Lava kills instantly, Hole deals 4 HP + descends floor, Crumble (`$1F`) turns into `$0F`.
  4. **Crumble collapse (`$1F -> $0F -> $0E/$1E`) & Tile `$1E` (`$2D8B` class `0x05`):** Existing `$0F` collapses next turn (`$6992+$69BC+$0CEF`), collapsing under a waiting player's feet triggers Hole fall, and `$1E` is a walkable continuation hole (NOT a solid pillar).
  5. **Cracks (`$1D`/`$23`, class `0x0D`):** ASM has NO 2-tile crack-jump mechanic (`$1D`/`$23` are directly walkable on press 1 with `!!` overhead warning); removed the non-ASM Step 3.3 stall-and-jump code.
  6. **Fairy rescue (`$14` Key on `$22` Cage, `$41D9–$4381`):** Restores `$C266`, reveals octagonal radius-3 dark fog (`|dr|<=3 && |dc|<=3 && |dr|+|dc|<=4`), cures poison, clears all active-room monsters (`$4289 -> $5782 -> $4B08`, releasing room budget without drops or kill credit, leaving other rooms untouched), consumes Key, and increments `$C16F`.
  7. **Orb live-count Exit Door (`$11`, `$36CE–$36DF`):** Requires BOTH `quest_complete != 0` AND live `quest_progress >= quest_target`; dropping an Orb re-locks the Exit Door (opening Item Menu on `A`).
  8. **Blocked Warp (`$20`, `$408A–$410B -> $0C55`):** Checks monster-free AND class `0x0B`; when blocked, does not teleport, sets `room_entry_mercy = 1`, AND runs the monster turn (`Bank1_451F`).
  9. **Boulder (`$05`) row+1 bevel update:** Filling `$0E` above `$1E` converts `$1E -> $0E` (and `$1D -> $23`).
  10. **Baseline tests updated after exposing pre-ASM assumptions:** `test_player_world.c` (removed false `$1E` solid-pillar and non-ASM crack-jump tests, added ASM-exact `$1E` hole & direct `$1D/$23` walk tests), `verify_c_step3_3.py` S5c & `verify_c_step3_4.py` S5 (pre-ASM fixtures only wrote `quest_complete=1` without `quest_progress=quest_target`).

### ASM-Grounded 31-ID Item Coverage Matrix (`$01–$1F`, Bank 1 `$519D` / `$50AC` / `$371A`)
ASM does NOT have "30 homogeneous usable items": `$01–$1F` (31 non-zero IDs) partition into **15 active usable items** (`$519D`), **2 immediate-on-pickup stat items** (`$50AC`), **2 instant gold piles** (`$371A`/`$50DF`), **8 passive equipment items** (`$50AC`/`$528A`/`$52CD`), and **4 unused/reserved IDs** (`$525C` no-op). All 12 `step3_4_5e_items_world` scenarios run **3-way `ASM == GB_C == NATIVE_C` with 0 mid-scenario RNG interventions** (symmetric pre-window fixtures only).

| ID(s) | ASM Category & Name | Effect & Boundary Cases Tested | Tier & Suite | Untested / Gaps |
| --- | --- | --- | --- | --- |
| `$01` | Active (`$519D`): Heal | `+Lucky` HP, `POPUP_STAT`, max-HP cap, dark floor | `ASM 3-way EQUIV` (`diff` S7), `UNIT` | Low-HP overflow edge |
| `$02` | Active (`$519D`): Antidote | Clears `poison_turns` to 0, `POPUP_STAT` | `ASM 3-way EQUIV` (`E3`), `UNIT` | Use when unpoisoned (still consumes) |
| `$03` | Active (`$519D`): Fire | Aim cursor + 12 dmg kill (`Tarantula` 6 HP) | `ASM 3-way EQUIV` (`E4`), `UNIT` | Non-lethal Fire, Fire vs empty/wall/multi-tile |
| `$04` | Active (`$519D`): Stairs | Carves `$10` on adj `$09`; rejected at `floor==max_floor` & when surrounded by non-`$09` tiles | `ASM 3-way EQUIV` (`E5`, `G6b`), `UNIT` | `B` cancel from `ADJ_ITEM` |
| `$05` | Active (`$519D`): Boulder | `$0E -> $09` + row+1 `$1E -> $0E`; `$09 -> $1C`; Lava `$19+$19 -> ($09,$1B)`; Crack `$1D+$23 -> ($09,$1D)`; monster-cell reject | `ASM 3-way EQUIV` (`E5`, `G6a`), `UNIT` | Solid-wall aim clamping edge |
| `$06` | Pickup (`$50AC`): Luck | Chest pickup `+1 Lucky` (`POPUP_STAT`, not kept); `$519D` no-op | `ASM 3-way EQUIV` (`E10`), `UNIT` | Luck cap at 99 (`$50AC`) |
| `$07` | Active (`$519D`): Orb | `POPUP_ORB` (`$18`), not consumed, consumes 1 turn on dismiss; pickup/drop updates `$C16C` & Exit Door | `ASM 3-way EQUIV` (`E3`, `E9`), `UNIT` | Natural floor spawn count vs multi-floor Orb totals |
| `$08` | Active (`$519D`): Attack | `active_buff=$08`, `+4` temp atk, `buff_turns=4`, `POPUP_STAT`, live 1-hit kill vs `DEF=6` `cls 9` | `ASM 3-way EQUIV` (`diff` S7, `G4b`), `UNIT` | — |
| `$09` | Active (`$519D`): Defense | `active_buff=$09`, `+4` temp def, `buff_turns=4`, `POPUP_STAT`, live damage halving (`6->3`) vs `cls 9` | `ASM 3-way EQUIV` (`E3`, `G4b`), `UNIT` | — |
| `$0A` | Active (`$519D`): Cloak | `active_buff=$0A`, clears prior atk/def buff, live stealth skips adjacent Tarantula attack | `ASM 3-way EQUIV` (`diff` S7, `G4a`), `UNIT` | — |
| `$0B` | Active (`$519D`): Heal-B | `+Lucky` HP (`4->8`, then poison `->7`), `POPUP_STAT` | `ASM 3-way EQUIV` (`E3`), `UNIT` | — |
| `$0C` | Active (`$519D`): Flight | Rejects monster tile; lands on Crumble (`$1F->$0F`), Lava (Game Over), Hole (`-4 HP` + floor 2) | `ASM 3-way EQUIV` (`E6`), `UNIT` | Flight onto closed chest/wall/stairs/warp |
| `$0D` | Active (`$519D`): Lamplit | Clears active-room `dark_rows` | `ASM 3-way EQUIV` (`diff` S7), `UNIT` | Use on lit floor (no-op visual, consumes item) |
| `$0E` | Active (`$519D`): Faigaa | 2×2 aim cursor kills 2 Crabs simultaneously | `ASM 3-way EQUIV` (`E4`), `UNIT` | Non-lethal 6-dmg survival, 2×2 edge-of-room clipping |
| `$0F, $15–$17` | Unused/Reserved (`$525C`) | No-op in Use menu (stays in `ITEM_SLOT`, not consumed) | `ASM 3-way EQUIV` (`E1` `$0F`), `UNIT` | `$15–$17` live ASM check (same `$525C` vector) |
| `$10, $11` | Gold (`$371A`/`$50DF`) | `$10` chest & `$11` Gold-B (`lucky>>1`) -> `POPUP_GOLD`, immediate `quest_complete=1` & Exit Door | `ASM 3-way EQUIV` (`E10` `$10`, `G6c` `$11`), `UNIT` | — |
| `$12` | Pickup (`$50AC`): HP-Up | Chest pickup `+1 MaxHP & +1 HP` (`POPUP_STAT`, not kept) | `ASM 3-way EQUIV` (`E10`), `UNIT` | MaxHP cap at 99 |
| `$13` | Active (`$519D`): Change | Transforms room-1 Crab, leaves room-2 Crab untouched | `ASM 3-way EQUIV` (`E4`), `UNIT` | Change on boss/multi-tile/empty room |
| `$14` | Active (`$519D`): Key | Rescues Fairy (`$22`): restores `$10`, octagon fog, poison cure, clears active-room monsters; rejects non-cage | `ASM 3-way EQUIV` (`E8`, `G6b`), `UNIT` | Multiple cages on same floor |
| `$18–$1B` | Equip (`$50AC`/`$528A`): Swords `+1/+2/+3/+5` | Pickup `$18` (`+1`), no-op in Use (`$19`), Drop `$19` (`POPUP_STAT` recalc), active combat (`$19` in 3.4.5D) | `ASM 3-way EQUIV` (`E1`, `E2`, `E10`, `3.4.5D`), `UNIT` (all 4) | `$1A`/`$1B` live ASM equip/drop (same `$528A` table) |
| `$1C–$1F` | Equip (`$50AC`/`$52CD`): Shields `+1/+2/+3/+5` | Drop `$1E` (`+3` `POPUP_STAT` recalc), active combat (`$1F` `+5` in 3.4.5D) | `ASM 3-way EQUIV` (`E2`, `3.4.5D`), `UNIT` (all 4) | `$1C`/`$1D` live ASM equip/drop (same `$52CD` table) |

### Resolved in Step 3.4.5F (Persistence, Bidirectional SRAM Interop, Master Clear `0x0B` & Config/Name Menus — Verified `EQUIV`)
- Audited Bank 0 (`$06D9–$08A0`, `$0D75–$0D84`, `$0EDB–$1033`) and Bank 1 (`$5D5C–$5D74`, `$5F58–$6505`, `$67B0–$6895`) and fixed 5 confirmed defects against `src/game.gb`:
  1. **Master Clear `0x0B` (`MODEL_MASTER_CLEARED = 11`):** Fixed `unlock_next_level_on_clear()`, `sram_serialize()`, and `sram_load_quest_progress()` to preserve `0x0B` in `$A002..$A005` (clamping only `selected_level[i]` and `$A008` to `10`), advance `$A008` on unlock (`L1→2`, `L10→10`), and avoid downgrading or altering `$A008` when re-clearing a lower level.
  2. **Quest Cursor (`$A007`/`$A008`) & Granular SRAM Writers:** Restored `ui.map_row`/`ui.map_col` from `$A007` (`Bank1_5F58` `$5F75`), added granular `sram_write_profile` (`$0F20`), `sram_write_last_quest` (`$0FA5` on Level Select `A` `$60F1` BEFORE Confirm OK/NO), `sram_write_quest_unlock` (`$0FB7`), `sram_load_quest_progress` (`$0F68` on Quest Select entry `$07F1`), and `sram_io_erase_all` (`$0EF5`).
  3. **Config Submenu (`SCENE_CONFIG_MENU`, Bank 1 `$67B0/$67FF`):** Implemented ASM's 3-option Config submenu (`1=Exit`, `2=Rename` preserving progress/counters, `3=Erase All Data` wiping SRAM) with OK/NO confirmation defaulting to `NO`.
  4. **Avatar Select (`$6231`) & Name Entry (`$62DC/$6300`):** Fixed `B` no-op in Avatar Select and Quest Select, exact 4×15 wrapping Name Entry grid (`$00..$3A` direct codes + `$3B` `END`), exact `$C53C` slot-7 overwrite and 2-step slot-7 `B` backspace (`$6380–$63A8`), `START` no-op, and saving blank `$3A x 8` to SRAM (`$0F20`) while filling default `"Pentaro "`/`"Hinako  "` in RAM on Quest Select (`$07EE/$6456`).
  5. **Bidirectional MBC2 (`src/game.gb`, `0xF0` high nibble) ↔ MBC5 (`cave_noire_c.gb`, `0x00` high nibble) Interop:** Verified 512/512 low-nibble parity and live `.ram` round-trip in both directions (`ASM → C` and `C → ASM`) in `tools/verify_c_step3_4_5f.py`, plus 2 new Master Clear mutations (`11/11` killed).
  6. **Baseline tests updated after fixing pre-ASM Config shortcuts:** `test_menu_logic.c`, `verify_c_step2.py`, and `verify_c_step3_4.py` S5 (previously bypassed the Config Submenu and used non-ASM `START` in Name Entry).

### Resolved in Step 3.4.5G (Stress, Coverage & Combat/Item Follow-Ups — Verified 3-Way `EQUIV` + 120k ASan/UBSan Fuzz)
- Added 7-scenario 3-way (`ASM == GB_C == NATIVE_C`) suite `tools/verify_c_step3_4_5g.py` (105 assertions: `48 EQUIV`, `54 EXACT`, `3 INVARIANT`) and 120,000-action deterministic native C99 invariant fuzzer (`c_src/tests/test_fuzz_invariants.c`, `hash=0xFDC7CD38`, `det=0xE9D29408` identical on Windows MinGW and WSL Ubuntu GCC 13.3 ASan+UBSan).
- Caught and fixed **2 confirmed C gameplay defects against `src/game.gb`** plus 2 harness pre-window alignment defects:
  1. **`fx == 2` Monster Death Darkening (`c_src/combat_monsters.c`, Bank 1 `$5ADC–$5B05`):** Live ASM probe proved killing `cls 8`/`cls 15` (`$5F96 fx=2`) darkens **all 80 tiles (`0x03FF x 8`) with NO 3×3 lit patch around the player, even on LIT floors (`is_dark_floor == 0`)**. Removed `&& d->is_dark_floor` and the 3×3 player reveal loop; guarded by `g5b_fx2_lit` (3-way `EQUIV`), `test_combat_items_sram.c`, and curated mutation `fx2_death_skips_lit_floor_darkening`.
  2. **Immediate Gold-Pickup Quest Completion (`c_src/game_turn.c`, Bank 0 `$371A` → Bank 1 `$50DF` → `$5B57`):** Live ASM probe proved picking up Gold (`$10`/`$11`) immediately checks `quest_progress >= quest_target` and spawns Exit Door (`$11`) **while entering `POPUP_GOLD` (`$C125=4`)** rather than waiting until popup dismiss. Fixed `game_turn_step()` to invoke `check_quest_complete()` immediately on `WORLD_EVENT_GOLD_PICKED_UP`; guarded by `g6c_gold_b` (3-way `EQUIV`), `test_combat_items_sram.c`, and curated mutation `gold_pickup_skips_immediate_quest_complete`.
  3. **Harness Alignment Fixes (Not C Bugs):** Fixed `tools/diff_engine.py` `_asm_monster_stats()` which had mistakenly read Bank 2 `$5F2C` instead of `Jump_001_7899` initial `flags`/`ai_state` for fixture monsters, and zeroed the 32-byte depleting `item_pool` (`$C190` / `d->item_pool`) before floor gen in `tools/verify_c_step3_2.py` so higher-level floors deterministically reload the exact `quest_type`/`quest_level` table from Bank 2 `$6D4E` across `ASM`, `GB_C`, and `NATIVE_C`.
  4. **Clarification on Mimic Spawning:** In Cave Noire ASM, Mimics are spawned as `class_id = 25` monsters in `$C5C0` during `monsters_spawn_floor` (starting dormant with `anim_state = 6, anim_mask = 0`) rather than as a `$D500` chest-item ID. Both sleeping skip, live wake-and-immediate-retaliation (`G1`), and multi-turn kill (`3.4.5D` S5) are verified 3-way `EQUIV`.
- **Verification Summary (Step 3.4.5G):** `18/18` suites PASS (`--stress 5 --seed 0x1991`), `5,979` deterministic native unit assertions, `120,000` reproducible randomized native actions under ASan+UBSan (`6/6` sanitizer binaries clean), `13/13` curated mutations killed, `2,748/3,271` lines (`84.0%`) & `1,625/2,525` branches (`64.4%`) informational `gcov` diagnostic across the 4 native unit suites.

### Resolved in Step 3.4.6 (Portable Core Contract & ROM Data Adapter — Verified Native + GBDK)
- Added portable C99 public contract ([`docs/PORTABLE_CORE_API.md`](PORTABLE_CORE_API.md)): `c_src/cn_data.{h,c}` (ROM buffer, 32 KB Bank 2+3 pack, and banked `DungeonRomSource` adapters with pointer-range validation and EN+JP parity), `c_src/cn_core.{h,c}` (instance lifecycle, reentrancy guard, fixed-width ABI out-parameter `CnStepResult`, read-only value-snapshot views `cn_view_*()`, caller-owned 3-state priority-preserving `CnEventBuffer` + streaming `CnEventSink`, and zero-copy 512-byte `CnSaveStore` consolidating all 6 ASM-timed SRAM hooks), and `c_src/cn_native_backend.c`.
- Removed the only two mutable static globals in portable C99 code (`g_gen_floor_hook`, `g_state_clear_hook` in `c_src/player_world.c`, `-4 B` `_INITIALIZED` WRAM), wired GBDK `c_src/main.c` through `cn_core` (Bank 13 `15,221 B`, Bank 14 `4,246 B`, Bank 0 `+196 B` net after deleting dead legacy wrappers, WRAM `2,029 B / 8,192 B` = `24.8%`, `_g_model_layout` v6 unchanged), and added `c_src/tests/test_portable_contract.c` (`2,179` assertions) + `c_src/examples/headless_consumer.c`.
- Conducted an independent read-only review via `agy --model claude-opus-5-5-medium` and incorporated all 4 HIGH findings (accurate `PLAYER_ATTACKED.a` across same-step counterattacks, accurate `GOLD_PICKED_UP.a`, zero pre-mutation of `GameModel` fields, explicit GBDK init failure handling) plus key MEDIUM/LOW fixes (3-state push result & split `events_dropped`/`critical_events_lost`/`sink_error`, reentrancy guard, out-param bank ABI, fixed-width FFI structs, `extern "C"` guards, single-source quest/stat tables, ROM pointer clamping, mid-dungeon load safety, dead Bank 0 removal, and expanded contract tests).
- **Important distinction:** Native contract-vs-direct trace checks in `test_portable_contract.c` prove **native-to-native contract parity** (not ASM equivalence by themselves); ASM equivalence continues to be verified by the 3-way `diff_engine.py` and PyBoy differential suites driving `cave_noire_c.gb` (now wired through `cn_core`).

### Resolved in Step 3.4.7 (Minimal Alternate Desktop Frontend & 4-Way Trace Parity)
- Built a playable, zero-external-dependency pure-C99 desktop terminal frontend (`c_src/frontend/cn_tui.c`, built via `cd c_src && make frontend` -> `c_src/build/cave_noire_tui`) consuming **exclusively** `#include "cn_core.h"` with zero internal `GameModel`/engine accesses (statically verified).
- Supports interactive keyboard play (Windows `_getch` + POSIX `termios`), full-ROM and 32 KB Bank 2+3 (`--banks-only`) data adapters across both EN and JP ROMs, atomic file-backed 512-byte `.ram` persistence (`CnSaveStore`), all 12 scenes rendered purely from `cn_view_*()` snapshots & `CnEventBuffer`, and scripted `--script` / `--trace-json` / `--dump-screen` replay.
- Added `tools/verify_c_step3_4_7.py` (10 scenarios, 82 checks: `32 EQUIV`, `26 EXACT`, `24 INVARIANT`) and extended `tools/diff_engine.py` (`FIELD_COMPARABILITY` with `ALT_FRONTEND`) and `tools/run_sanitizers.py` (`9/9` ASan+UBSan binaries) to prove **4-way trace parity** (`ASM == GB_C == NATIVE_C == ALT_FRONTEND`), live bidirectional `ASM (MBC2) <-> ALT_FRONTEND` `.ram` interop including Master Clear `0x0B`, and safe save-read error handling (truncated/directory `--save` paths emit `SAVE ERROR` without clobbering disk files).

### Resolved in Step 3.5 (GBDK Presentation, Menus, Animations, Outcomes, Sound & Tier 1–3 Visual + APU Verification)
- **Part 1 (Monsters & Targeting):** Ported Bank 2 monster VRAM loader (`$4A12/$4A2A` -> VRAM `$8B00+`), multi-tile/Mimic/dark-eye metasprite OAM renderer (`$5FB2` + Bank 1 `$4CE6`), exact 4-corner footprint-aware targeting/aim reticule (`Bank 1 $580F–$58D4`), and per-VBlank dungeon animation tick in `c_src/dungeon_view.c`.
- **Part 2 (Item Menu, Popups, Config/Name Entry, Guild Stats Overlay, Outcomes, Animated BG Tiles & Bank 7 Audio / Bank 2 PCM):**
  1. **Bank 7 Asset Export:** Extracted `src/assets/common/bank7_audio_and_anim.bin` (`$4CE6–$7FFF`, 13,082 B) and exported `c_src/gen/assets_bank7.c` into ROM Bank 7 (`ASSET_BANK_7`) with zero ROM dependency.
  2. **Dungeon Item Menu, Popups & Outcome Screens (`c_src/dungeon_overlay.{h,c}`, Bank 14):** Ported Item Menu Action (`$C125=2`, Bank 6 `$4A94/$4D97`, Bank 0 `$38FD/$3A33`) and Slot Grid (`$C125=3`, slot icons `$9400+`, 8-sprite box `$3B4E`, bottom icon & English name `$3A8F`), Gold Pickup (`$C125=4`, `$1AF2/$3919`), Item Pickup (`$C125=5`, `$1B16/$392C/$3AED`), Stat Popup (`$C125=$0E`, `$1B5D`), Orb Scan Floor Map (`$C125=$18`, `$1C6D`), Quest Clear (`Bank1_6A52`, `$1C9D`), and Game Over (`Bank1_70AE`, `$1DDE`) with automatic dungeon VRAM restoration.
  3. **Menus & Guild Stats Overlay (`c_src/menu_view.c`, Bank 14 + `c_src/gfx_loader.c`):** Fixed ASM `Call_000_0e71` (`OBP0=B, OBP1=C`) palette ordering across all menu screens, implemented Config Submenu (`$1C49` + Bank 1 `$6896`/`$68D2`), Avatar Select (`$62C4`), Name Entry (`$63AF`/`$640F`/`$6443`/`$6447`), Guild Stats Overlay (`Bank1_7812` via `START+LEFT+B`, Pages 1 & 2 reading live SRAM counters), exact Quest/Level Select bottom digits & hand cursor (`$6030`), and `memset()` VRAM clear in `c_src/core.c`.
  4. **Animated Dungeon BG Tiles (`c_src/dungeon_view.c`):** Ported `Call_000_1302 -> Call_000_2082 -> Call_000_20cd_UpdateTileAnimations` decompressing Bank 7 `$7F8F` (4-frame dark-fog shimmer `$95F0`) and Bank 7 `$7CEF[mode]` (theme water/lava/pulse tiles via `vmemcpy()`).
  5. **Konami Bank 7 Sound Engine & Bank 2 PCM (`c_src/sound_gb.{h,c}`, Bank 15 + `c_src/gfx_loader.c`):** Ported the 7-channel GB APU sequencer (`src/bank_007.asm` `$4014–$4CE5`, driving `$FF10–$FF26` & Wave RAM `$FF30–$FF3F` directly from Bank 7 bytecode with vibrato, software envelopes, raw SFX loops, tempo accumulator, stereo pan, and SFX-over-BGM masking) plus `PlayPcmVoiceSample` (`Bank 2 $792B`, triggered on Title `SELECT`), wired to `CnEventBuffer` and scene transitions in `c_src/main.c`.
  6. **Final GBDK Budget (`c_src/cave_noire_c.map`):** Bank 0 `14,806 / 16,384 B` (`1,578 B` free), Bank 7 `16,384 B`, Bank 14 `9,544 / 16,384 B` (`6,840 B` free), Bank 15 `7,692 / 16,384 B` (`8,692 B` free), WRAM `2,877 / 8,192 B` (`35.1%`, `_g_model_layout` v6 `1,886 B` unchanged), `0` compiler/linker warnings.
  7. **Verification (`tools/verify_c_step3_5_visual.py`):** **66/66 PASS** (`23 EQUIV`, `35 EXACT`, `5 INVARIANT`, `3 SMOKE`, `8/8` scenarios), including **12 canonical screens at 100.00% pixel-exact (`0/23,040` px diff)** against `src/game.gb` (Guild, Config Submenu, Avatar Select, Name Entry, Guild Stats Page 1 & 2, Quest Select, Level Select, Lit Room F1, Dark Room F4, Item Menu Action, Item Menu Slot).

### Remaining Divergences, Uncompared Fields & Explicit Exceptions
**Important:** `known_divergences(XFAIL) = 0` means all currently implemented differential assertions pass — it does **NOT** mean zero known discrepancies or exhaustive gameplay parity remain.
1. **Deferred `START` Pause (`$C125=$0F`):** In `SUBSTATE_EXPLORE`, pressing `START` in C still returns to Guild (`world_step()`, matching existing unit/differential expectations) rather than ASM's `$C125=$0F` dungeon map/pause screen (the Floor Map renderer itself IS ported for `POPUP_ORB_SCAN` `$C125=$18`).
2. **Overlay Table Capacity (`DUNGEON_MAX_OVERLAYS = 64` in C vs. `128` in ASM `$D500..$D57F`):** Natural floors populate ~10–18 overlays, well below 64, and full-table rejection is verified in `test_combat_items_sram.c` (`9g`), but the theoretical ceiling differs (`64` vs `128`) to keep `GameModel` comfortably under SM83's 4 KB WRAM budget (`1,886 B`).
3. **Uncompared snapshot fields across `ASM` (`FIELD_COMPARABILITY`):** `rng_state` (ASM ticks `$C011` on every VBlank idle frame) and `monsters_ai_state` (ASM packs class-specific internal bits into `+$0F` differently) remain `GB_C ↔ NATIVE_C` only. Controlled-RNG combat scenarios (`G1`, `G3`, `G4b`, `G6c`) explicitly record and justify every seed override (accounting for ASM's exact 1- or 2-VBlank pre-roll ticks), separately from uncontrolled-RNG scenarios (`G2`, `G4a`, `G5a`, `G5b`, `G6a`, `G6b`, `G7`, `E1–E12`).
4. **Remaining Untested Corner Cases & Visual/Audio Exceptions:**
   - **Gameplay edge cases:** Live ASM traces for combat tables `3/4/5` (all 7 tables `0..6` and all 4 damage modes `0..3` are verified exhaustively in native unit tests), `$15–$17` reserved IDs (same `$525C` no-op handler as tested `$0F`), `$1A`/`$1B`/`$1C`/`$1D` live ASM drop (same `$528A`/`$52CD` tables as tested `$18`/`$19`/`$1E`/`$1F`), and natural multi-floor full-run clears from Floor 1 to `max_floor` without pre-window setup.
   - **Presentation/Audio exceptions:** Attack/spell/hit animation cutscenes (slash/fireball/screen-shake delays) are omitted from the synchronous turn loop to preserve deterministic 1-step timing; Title screen uses the static banner without the full multi-stage intro scroll; Bank 2 PCM voice is triggered on Title `SELECT` (rather than blocking automated Title `START` -> Guild tests); Quest Confirm still has a 5-pixel BG/digit kerning difference vs ASM and is not yet in the 0-px Tier 3 set; audio verification asserts live APU hardware register activity (`rNR52`, `$FF11–$FF25`) rather than waveform-level PCM comparison against ASM.

---

## Planned 3-Tier Visual Testing Strategy (Step 3.5 — GBDK Presentation)

Raw VRAM/OAM/framebuffer `memcmp` is intentionally **not** applied to every gameplay-logic test (ASM shuffles OAM slots to avoid the 10-sprites/scanline limit, animation/blink counters cause 1-frame phase jitter, and core logic tests must remain frontend-agnostic for desktop/web ports). Instead, Step 3.5 adds three visual verification tiers:

- **Tier 1 — OAM/VRAM Structural Integrity (fast, runs across `GB_C` emulator checks):** Verify every active on-screen OAM entry (`0 < y < 160`, `0 < x < 168`) references non-zero VRAM tile data and expected sprite bounding boxes (catches invisible placeholder tiles and half-missing cursors immediately).
- **Tier 2 — Order-Independent Semantic Visual Parity (`ASM` vs. `GB_C`):** Compare BG screen cells by resolved 8×8 pixel hash (independent of dynamic VRAM tile index) and OAM sprites as an unordered set of `(x, y, 8×16 pixel_hash, palette)` (independent of ASM OAM slot shuffling).
- **Tier 3 — Curated Pixel-Exact Framebuffer Diffs (`ASM` vs. `GB_C`):** Exact framebuffer/PNG diffing against `src/game.gb` on a curated matrix of canonical quiescent screens & dungeon states (all menus, all 4 themes, dark floor, targeting, Item Menu, popups, chests, HUD, Game Over, Quest Clear).

---

## Standing Testing Requirements (Steps 3.2+)

Every future implementation handoff and result report MUST:

1. **Specify a testing strategy upfront** — identify which rules belong in native desktop C unit tests (`c_src/tests/`) vs. headless PyBoy integration/oracle tests (`tools/`), and state how RNG will be controlled if randomness is involved.
2. **Extend shared test infrastructure** — build on `tools/test_harness.py`, `c_src/model_layout.c`, `c_src/tests/`, and `tools/run_tests.py` instead of writing standalone one-off harnesses with hardcoded offsets.
3. **Run the full regression suite** — execute `python tools/run_tests.py` before committing and report actual commands, pass/fail counts, assertion tiers, and commit SHA as verification evidence.
4. **Disclose gaps honestly** — explicitly list untested behavior, weaker assertions (`INVARIANT` / `SMOKE`), and known discrepancies vs. the ASM oracle. Never present smoke tests as equivalence tests.
