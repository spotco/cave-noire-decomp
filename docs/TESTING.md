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
| `native_c_unit_tests` | `cd c_src && make test-native` | `UNIT` | Compiles pure C99 modules (`menu_logic.c`, `dungeon_engine.c`, `player_world.c`, `combat_monsters.c`, `items_sram.c`, `game_turn.c`) with host GCC/Clang (`-std=c99 -Wall -Wextra -Werror`) with zero GBDK or PyBoy dependencies. Runs 4 binaries (`test_menu_logic`, `test_dungeon_engine`, `test_player_world`, `test_combat_items_sram` — 5,884 assertions total) and builds `native_trace_runner`. |
| `native_c_sanitizers` | `cd c_src && make test-sanitizers` | `UNIT` + `SAN` | Compiles and runs all 4 native C99 unit suites plus `native_trace_runner` under `-fsanitize=address,undefined -fno-sanitize-recover=all` (`tools/run_sanitizers.py`, using host GCC/Clang or transparent WSL Ubuntu GCC on Windows hosts whose MinGW lacks libasan/libubsan). Never silently skips. |
| `native_c_coverage` *(diagnostic)* | `cd c_src && make test-coverage` (`python tools/report_coverage.py`) | `DIAGNOSTIC` | Compiles the portable C99 core & 4 native unit suites into a disposable temp directory with `gcc -O0 --coverage`, summarizes per-file line & branch coverage plus uncovered functions via `gcov -b --json-format`, and prints the Gameplay Behavior Differential Coverage Matrix. **Informational only** — no 100% threshold is imposed and coverage is never equated with behavioral parity. |
| `mutation_sensitivity` | `python tools/run_mutation_tests.py` | `MUTATION` | Copies `c_src/` to a disposable temporary directory (never touching tracked files), applies curated mutations (`mimic_no_attack_after_waking`, `damage_ignore_def99_immunity`, `poison_no_hp_loss`, `sram_magic_byte_corrupted`), confirms every mutation is **KILLED**, and runs a control proving the pre-3.4.5B tautological Mimic check let `mimic_no_attack_after_waking` survive. |
| `gbdk_c_build` | `cd c_src && make` | `BUILD` | Compiles and links `c_src/cave_noire_c.gb` (256 KB MBC5, Bank 0 runtime/views/SRAM bridge, Bank 8 `dungeon_engine`, Bank 9 `combat_monsters`, Bank 10 `items_sram`, Bank 11 `player_world`, Bank 12 `menu_logic` + `game_turn`) with GBDK-2020/SDCC with zero linker warnings, emitting `.noi`/`.map` symbols and embedding `_g_model_layout` v4. |
| `layout_manifest_check` | `tools/run_tests.py` (uses `tools/test_harness.py`) | `UNIT` | Validates 16-bit `_g_model_layout` v4 (`sizeof(GameModel)=1881B <= 4096B` SM83 WRAM ceiling, 100 fields, `room_stride=115B`, `monster_stride=14B`) and runs 6 negative drift checks (corrupted magic, version, WRAM overflow, field count, offset order, trailer). |
| `repro_infra_check` | `python tools/verify_repro_infra.py` | `REPRO` + `EXACT` | Captures a live paired ASM+C failure bundle and verifies schema v3 metadata (git commit ID, ROM SHA-256 hashes, chronological `event_log`), verbatim log replay (`replay_event_log()`), and paired savestate capture/restore (`load_state_file()`). |
| `harness_integrity` | `python tools/verify_harness_integrity.py` | `HARNESS` | Self-tests the harness itself (Steps 3.4.5A/B/C): deliberate ASM & C readiness timeouts (`ReadinessTimeoutError` + repro bundle), deliberate missing fixture (`FIXTURE_FAIL`), zero-assertion & mandatory-skip gate failure, failed assertion bundle, `XFAIL` vs `PASS`/`XPASS` separation, full replay of ALL `RomSession` ops (`button_press`/`button_release`/`write_bytes`/`write_sram`/`seed_rng` with reason), static audit verifying zero raw `.pb.button_*`/`.pb.memory[]` bypasses in `verify_c_*.py`, unequal snapshot-count failure in `compare_snapshot_sequences()`, and 3-way `replay_divergence_bundle()` verification. |
| `diff_foundation` | `python tools/verify_diff_foundation.py --seed 0x1991` | `3-WAY DIFF` + `HOST-PARITY` | Exercises the 3-way normalized snapshot & replay engine (`tools/diff_engine.py`) across `ASM` (PyBoy), `GB_C` (PyBoy), and `NATIVE_C` (`native_trace_runner`): CLI-seeded 3-way floor + `A`/`B` Item Menu parity (`EQUIV`), seed `0x0105` approach & auto-target lock-on (`EQUIV`), seed `0x0C00` wall-bump + `B` Wait + `A`/`B` Item Menu (`EQUIV`), seed `0x0C00` cross-room `room_entry_mercy` `$C25F` `0->1->0` lifecycle (`EQUIV`), seed `0x0C00` poison 5-turn / 4-HP countdown (`EQUIV`), seed `0x0105` simultaneous `B+Up` input priority (`EQUIV`), and explicit 2-way `GB_C`/`NATIVE_C` dark-floor + items `HOST-PARITY`. |
| `c_screen_smoke` | `python tools/verify_c_step2.py` | `SMOKE` + `EXACT` | Boots `cave_noire_c.gb` in headless PyBoy, navigates all 7 interactive menu screens, asserts exact scene IDs and distinct non-blank (>= 3 shades) framebuffers. **Not an equivalence test.** |
| `step3_1_oracle_diff` | `python tools/verify_c_step3_1.py` | `EQUIV` + `REPRO` + `INVARIANT` | Replays deterministic menu input sequences on both `src/game.gb` and `cave_noire_c.gb`, checking cross-build equivalence (`EQUIV`), same-seed repeatability (`REPRO`), and invariants (`INVARIANT`). |
| `step3_2_dungeon` | `python tools/verify_c_step3_2.py` | `EQUIV` + `REPRO` + `INVARIANT` + `SMOKE` | Runs a fast curated differential matrix (all 4 quests, levels 1 & 4, lit & dark floors, 2–8 rooms, Gold/Fairy/Orb/Warp/final-floor `$07` rules) against untouched `src/game.gb`, plus optional `--stress N` seeded differential stress mode. |
| `step3_3_player_world` | `python tools/verify_c_step3_3.py` | `EQUIV` + `REPRO` + `EXACT` + `INVARIANT` + `SMOKE` | Differentially tests ASM-vs-C movement, wall-bump collision/facing, cross-room transitions, and stairs descent (`EQUIV`, strict timeouts, no silent fallback), plus C emulator integration for dark-floor 3x3 reveals, secret passage `?` warning/carving/traversal, warp round-trips, hole/lava hazards, exit door clear, and same-seed action replay (`REPRO`). |
| `step3_4_combat_items` | `python tools/verify_c_step3_4.py` | `EQUIV` + `REPRO` + `EXACT` + `INVARIANT` + `SMOKE` | Differentially tests ASM-vs-C starting tree-blessing inventory & remaining 32-byte item pool (`$6750`), byte-for-byte floor monster spawning across all 4 quests, Step 0–2 approach + auto-target lock-on (`$C125=7`) + direct `A` first-strike `CalculateDamage` parity (zero mid-scenario WRAM teleportation!), C item-menu (`A` binding)/spell/buff integration (mandatory fixtures), and MBC5 cartridge SRAM persistence & cold-reboot reload. |
| `step3_4_5d_monsters` | `python tools/verify_c_step3_4_5d.py` | `3-WAY 26-CLS` + `COMBAT` | 3-way (`ASM` vs `GB_C` vs `NATIVE_C`) verification of ALL 26 monster classes (`class_id=2..27`), all 4 footprints (`1x1, 1x2, 2x1, 2x2`), all 23 moving classes across 11 natural floors × 5 turns, all 5 player-reactive classes in `active_room`, multi-turn combat with Sword+2 & low-HP Table 1 (`hp<3`) sequential kills, Shield+5 `2*atk<def` (`base=1`) boundary, `DEF=99` passive class 23 immunity, and sleeping Mimic (`class 25`) auto-target skip, manual target & kill. |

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

## Avoiding Silent Struct-Offset Drift (`_g_model_layout` v4, 16-Bit Capacity)

Python emulator tests must **never** hardcode C struct offsets.

1. `c_src/model_layout.c` compiles a ROM Bank 0 manifest (`const uint8_t g_model_layout[]`, **schema v4**) using SDCC's own `sizeof(GameModel)` and `offsetof(GameModel, ...)` macros encoded as **16-bit little-endian** values (supporting `GameModel` up to 65,535 bytes, with compile-time C99 assertions enforcing `sizeof(GameModel) <= 4096` SM83 WRAM ceiling), wrapped with magic bytes (`"CNLY"`), schema version (`4`), field count (`100`), and a `0xA5` trailer.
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
- Audited all 26 monster classes (`2..27`) against `src/bank_001.asm` (`$451F–$4945`, `$59F1–$5D5B`, `$7899–$7FF0`) and fixed 10 defects in `c_src/combat_monsters.c`: chasers (`2, 20, 23`) targeting behind player (`$7C00`), wall-follower `$7C81` `bit 5` re-entry fallback, charger (`5`) off-room 8-step wander table `$7A9B` + hazard-ignore, diagonal mover (`10`) exact DL/DR/UR/UL vectors + billiard reflection (`$7E3E`), class `14` reverse hazard-ignore (`$7EF7`), hazard-ignore on classes `22, 26, 27`, Mimic (`25`) wake-before-retaliate (`$7FBA`), multi-tile leading-edge passability (`$4613–$47FF`), and Bank 2 table lookup bounds (`< 28u` for classes `26, 27`). Covered by 131 new native unit assertions (`618` total in `test_combat_items_sram`) and 3-way `ASM`/`GB_C`/`NATIVE_C` suite `step3_4_5d_monsters`.

### Remaining Divergences, Uncompared Fields & Verification Gaps
1. **Item Menu Use/Drop sub-dialog & `START` pause overlay (deferred to Steps 3.4.5E / 3.5):** Inside `SUBSTATE_ITEM_MENU` (`$C125=2`), `ASM` opens a two-step Use/Drop sub-choice on `A`, whereas C executes the highlighted item directly on `A` (and drops on `SELECT`). In `SUBSTATE_EXPLORE`, `START` still delegates to `world_step()` (return to Guild) rather than ASM's `$C125=$0F` dungeon status/pause overlay (deferred to Step 3.5). Because of the Use/Drop sub-dialog difference, `diff_foundation` Scenario 7 compares `GB_C` vs `NATIVE_C` (`HOST-PARITY`) without `ASM`.
2. **Uncompared snapshot fields across `ASM` (`FIELD_COMPARABILITY`):** `rng_state` (ASM ticks `$C011` on every VBlank idle frame) and `monsters_ai_state` (ASM packs class-specific internal bits into `+$0F` differently) remain `GB_C ↔ NATIVE_C` only; `inventory` is compared with `ASM` only when starting inventory is aligned pre-window.
3. **Scenarios covered by Unit/C-only tests without live ASM differential traces yet:**
   - **Step 3.4.5C/D unit-verified edges lacking live ASM diff:** Room-entry mercy `$C25F` live combat damage cap (flag lifecycle is 3-way `EQUIV`; 0/1 & no-poison cap is unit-tested), stairs-descent poison tick without buff tick, monster occupancy blocking 2-tile crack jumps/warps, live multi-tile death drop patterns (`$5F62` pat `1..3`) & death light effects (`$5F96` `fx=1,2`), live Mimic non-lethal wake-and-retaliate turn, and live `mode 0` / `mode 2` / `temp_atk`/`temp_def` buff combat rolls against `ASM`.
   - **Step 3.4.5E (All 30 Items & Quest Mechanics):** Full ASM differential parity for all 30 items (`$01–$1F`), ASM Item Menu Use/Drop sub-dialog, Flight hazards, Fairy rescue side-effects, and Orb live-count Exit Door checks.
   - **Step 3.4.5F (SRAM & Config):** Bidirectional `cave_noire_c.gb` ↔ `src/game.gb` `.ram` interop (including Master Clear `0x0B` preservation) and Config Avatar / Name Entry differential parity.
   - **Steps 3.4.6–3.5 (Presentation & Audio):** Framebuffer/VRAM visual parity (`SMOKE` only), Bank 3/5 monster metasprites, interactive item-menu rendering, animated Bank 7 tiles, and Bank 7 sound / Bank 2 PCM.

---

## Standing Testing Requirements (Steps 3.2+)

Every future implementation handoff and result report MUST:

1. **Specify a testing strategy upfront** — identify which rules belong in native desktop C unit tests (`c_src/tests/`) vs. headless PyBoy integration/oracle tests (`tools/`), and state how RNG will be controlled if randomness is involved.
2. **Extend shared test infrastructure** — build on `tools/test_harness.py`, `c_src/model_layout.c`, `c_src/tests/`, and `tools/run_tests.py` instead of writing standalone one-off harnesses with hardcoded offsets.
3. **Run the full regression suite** — execute `python tools/run_tests.py` before committing and report actual commands, pass/fail counts, assertion tiers, and commit SHA as verification evidence.
4. **Disclose gaps honestly** — explicitly list untested behavior, weaker assertions (`INVARIANT` / `SMOKE`), and known discrepancies vs. the ASM oracle. Never present smoke tests as equivalence tests.
