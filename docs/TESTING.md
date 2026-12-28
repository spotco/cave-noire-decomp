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
- `python tools/run_tests.py --fast` — skip headless PyBoy emulator suites (runs ASM bit-identical check, native desktop C unit tests, GBDK build, and layout manifest drift checks).
- `python tools/run_tests.py --seed 0x1991` — override the uint16 RNG seed used in differential emulator tests.
- `python tools/run_tests.py --stress 10 --seed 0x1991` — append `N` seeded ASM-vs-C differential stress cases across quests 1–4, levels 1–10, and floors 1–`max_floor`.

The runner prints per-suite status, assertion tiers, timing, and failure diagnostics, and exits with a **nonzero status code** if any suite fails.

---

## Verification Layers

Prefer **native desktop C unit tests** for pure platform-independent logic (`game_model.h`,
`menu_logic.c`, future dungeon/combat rules) and **headless PyBoy integration/differential
tests** for hardware-dependent behavior (LCD/VRAM rendering, joypad timing, full ROM flow,
and ASM oracle state comparison).

| Suite | Command | Tier | What It Verifies |
| --- | --- | --- | --- |
| `asm_bit_identical` | `cd src && make verify` | `BIT-IDENTICAL` | Rebuilds `src/game.gb` (EN) and `src/game_jp.gb` (JP) and checks exact MD5 match against archived reference ROMs (`9cf7725b41ee950f58c33e060718c2cf` EN, `10d92861e262069ce31559e12b927aa0` JP). Preserves the unmodified ASM oracle. |
| `native_c_unit_tests` | `cd c_src && make test-native` | `UNIT` | Compiles pure C99 modules (`menu_logic.c`, `dungeon_engine.c`, `player_world.c`, `combat_monsters.c`, `items_sram.c`, `game_turn.c`) with host GCC/Clang (`-std=c99 -Wall -Wextra -Werror`) with zero GBDK or PyBoy dependencies. Runs 4 binaries (`test_menu_logic`, `test_dungeon_engine`, `test_player_world`, `test_combat_items_sram` — 5,685 assertions total) covering menus, procedural dungeon generation, movement/world interactions, all 26 monster classes vs Bank 2 `$5EA2`, floor monster spawns, exact combat/poison formulas, class AI, all 30 items, buff/poison ticks, 512-byte Konami SRAM serialization, and full turn-loop level unlock. |
| `gbdk_c_build` | `cd c_src && make` | `BUILD` | Compiles and links `c_src/cave_noire_c.gb` (256 KB MBC5, Bank 0 runtime/views/SRAM bridge, Bank 8 `dungeon_engine`, Bank 9 `combat_monsters`, Bank 10 `items_sram`, Bank 11 `player_world`, Bank 12 `menu_logic` + `game_turn`) with GBDK-2020/SDCC with zero linker warnings, emitting `.noi`/`.map` symbols and embedding `_g_model_layout` v3. |
| `layout_manifest_check` | `tools/run_tests.py` (uses `tools/test_harness.py`) | `UNIT` | Validates 16-bit `_g_model_layout` v3 (`sizeof(GameModel)=1879B <= 4096B` SM83 WRAM ceiling, 98 fields, `room_stride=115B`, `monster_stride=14B`) and runs 6 negative drift checks (corrupted magic, version, WRAM overflow, field count, offset order, trailer). |
| `repro_infra_check` | `python tools/verify_repro_infra.py` | `REPRO` + `EXACT` | Captures a live paired ASM+C failure bundle and verifies schema v2 metadata (git commit ID, ROM SHA-256 hashes, chronological `event_log`), verbatim log replay (`replay_event_log()`), and paired savestate capture/restore (`load_state_file()`). |
| `c_screen_smoke` | `python tools/verify_c_step2.py` | `SMOKE` + `EXACT` | Boots `cave_noire_c.gb` in headless PyBoy, navigates all 7 interactive menu screens, asserts exact scene IDs and distinct non-blank (>= 3 shades) framebuffers. **Not an equivalence test.** |
| `step3_1_oracle_diff` | `python tools/verify_c_step3_1.py` | `EQUIV` + `REPRO` + `INVARIANT` | Replays deterministic menu input sequences on both `src/game.gb` and `cave_noire_c.gb`, checking cross-build equivalence (`EQUIV`), same-seed repeatability (`REPRO`), and invariants (`INVARIANT`). |
| `step3_2_dungeon` | `python tools/verify_c_step3_2.py` | `EQUIV` + `REPRO` + `INVARIANT` + `SMOKE` | Runs a fast curated differential matrix (all 4 quests, levels 1 & 4, lit & dark floors, 2–8 rooms, Gold/Fairy/Orb/Warp/final-floor `$07` rules) against untouched `src/game.gb`, plus optional `--stress N` seeded differential stress mode. |
| `step3_3_player_world` | `python tools/verify_c_step3_3.py` | `EQUIV` + `REPRO` + `EXACT` + `INVARIANT` + `SMOKE` | Differentially tests ASM-vs-C movement, wall-bump collision/facing, cross-room transitions, and stairs descent (`EQUIV`), plus C emulator integration for dark-floor 3x3 reveals, secret passage `?` warning/carving/traversal, warp round-trips, hole/lava hazards, exit door clear, and same-seed action replay (`REPRO`). |
| `step3_4_combat_items` | `python tools/verify_c_step3_4.py` | `EQUIV` + `REPRO` + `EXACT` + `INVARIANT` + `SMOKE` | Differentially tests ASM-vs-C starting tree-blessing inventory & remaining 32-byte item pool (`$6750`), byte-for-byte floor monster spawning (slot, class, room, row, col, HP) across all 4 quests, and live 2-step melee damage parity (`EQUIV`), plus C emulator integration for item menu (`B`), Heal, Attack/Cloak buffs & timers, Lamplit dark reveal, Change room transform, Fire aim-cursor kill (`EXACT`/`SMOKE`), and MBC5 cartridge SRAM (`$A000–$A1FF`) persistence & cold-reboot reload (`EXACT`/`REPRO`). |

---

## Assertion Taxonomy

Every automated check must declare its strength honestly:

- **`BIT-IDENTICAL`** — Byte-for-byte cryptographic hash match against archived reference ROMs.
- **`UNIT`** — Compiled desktop C unit assertion against pure logic, failure paths, or ROM reference tables.
- **`EQUIV`** — Cross-implementation equivalence (`C` build vs. untouched `src/game.gb` ASM oracle).
- **`REPRO`** — Same-seed reproducibility, chronological log replay, or savestate restoration repeatability on the same build.
- **`EXACT`** — Single-build exact value, scene ID, or metadata assertion.
- **`INVARIANT`** — Behavioral guarantee (e.g., BFS room connectivity, slot 0 Heal, chest count, RNG sensitivity) where cross-implementation byte equality is not claimed.
- **`SMOKE`** — Basic liveness or visual sanity check (e.g., screen boots without crashing and renders >= 3 distinct shades).

**Never describe `SMOKE`, `INVARIANT`, or `REPRO` checks as `EQUIV` cross-implementation equivalence tests.**

---

## Avoiding Silent Struct-Offset Drift (`_g_model_layout` v3, 16-Bit Capacity)

Python emulator tests must **never** hardcode C struct offsets.

1. `c_src/model_layout.c` compiles a ROM Bank 0 manifest (`const uint8_t g_model_layout[]`, **schema v3**) using SDCC's own `sizeof(GameModel)` and `offsetof(GameModel, ...)` macros encoded as **16-bit little-endian** values (supporting `GameModel` up to 65,535 bytes, with compile-time C99 assertions enforcing `sizeof(GameModel) <= 4096` SM83 WRAM ceiling), wrapped with magic bytes (`"CNLY"`), schema version (`3`), field count (`98`), and a `0xA5` trailer.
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

To keep verification claims strictly truthful, the following gaps are explicitly tracked:

1. **Multi-turn monster AI & item-effect differential scope (`UNIT` + C `EXACT`, partial `EQUIV`):** `step3_4_combat_items` verifies ASM-vs-C `EQUIV` for starting tree-blessing inventory & remaining 32-byte item pool (`$6750`), byte-for-byte floor monster spawning across all 4 quests (slot, class, room, row, col, HP), and live 2-step melee damage (`Call_001_5c00_CalculateDamage`). Per-class monster AI behaviors (`$78D7`), all 30 items (`$01–$1F`), chest open/pickup/drop, poison/buff timers, and 512-byte Konami SRAM layout are verified via 434 native desktop C unit assertions (`test_combat_items_sram.c`) plus C emulator integration (`EXACT`/`REPRO`), while live multi-turn ASM-vs-C differential tests of every monster AI class and every individual item effect remain untested in PyBoy.
2. **SRAM persistence differential scope (`EXACT` + `REPRO` on C build):** MBC5 cartridge SRAM (`$A000–$A1FF`) format, nibble-unpacked names, BCD attempt/clear counters, and level unlocks are verified against the Bank 0 `$0EDB–$1033` layout in native C unit tests and live C ROM reboot tests (`step3_4_combat_items` Scenario 5), but cross-loading a `cave_noire_c.gb` `.ram` file directly into `src/game.gb` (and vice versa) has not yet been automated in PyBoy.
3. **Config / Avatar / Name Entry flow:** Verified via compiled native C unit tests (`c_src/tests/test_menu_logic.c`), C screen smoke capture (`02_name_entry.png`), and C SRAM save/reload (`step3_4_combat_items` Scenario 5), not yet differentially oracle-tested against `src/game.gb` in PyBoy.
4. **Framebuffer / VRAM visual parity, monster sprites & animations (`SMOKE`):** `tools/verify_c_step2.py`, `tools/verify_c_step3_2.py`, `tools/verify_c_step3_3.py`, and `tools/verify_c_step3_4.py` verify distinct, non-blank rendering (`SMOKE`), not pixel-for-pixel VRAM equality with `src/game.gb`. Monster rendering in `dungeon_view.c` uses compact OAM tiles (lit vs dark glowing-eyes) and a simplified text/HUD overlay for the item menu and targeting brackets rather than Konami's full Bank 3/5 multi-tile monster metasprites, attack/spell animations, and animated Bank 7 dungeon tiles (`$D700`), which belong to **Step 3.5 (Polish & Audio)**.
5. **Step 3.3 hazard/crack differential scope:** `step3_3_player_world` tests ASM-vs-C `EQUIV` for movement, wall-bump collision/facing, cross-room open-corridor transitions, and stairs floor-number progression; secret passage carving, warp round-trips, dark-floor reveals, hole fall damage, lava death, and exit door clear are tested in `cave_noire_c.gb` (`EXACT`) plus comprehensive native C unit tests (`test_player_world.c`), rather than live ASM differential tests.
6. **Unported subsystems (Step 3.5):** Bank 7 sound engine / music / SFX / PCM audio, ending/victory cutscene presentation, and full pixel/sprite animation polish remain out of scope for Step 3.4.

---

## Standing Testing Requirements (Steps 3.2+)

Every future implementation handoff and result report MUST:

1. **Specify a testing strategy upfront** — identify which rules belong in native desktop C unit tests (`c_src/tests/`) vs. headless PyBoy integration/oracle tests (`tools/`), and state how RNG will be controlled if randomness is involved.
2. **Extend shared test infrastructure** — build on `tools/test_harness.py`, `c_src/model_layout.c`, `c_src/tests/`, and `tools/run_tests.py` instead of writing standalone one-off harnesses with hardcoded offsets.
3. **Run the full regression suite** — execute `python tools/run_tests.py` before committing and report actual commands, pass/fail counts, assertion tiers, and commit SHA as verification evidence.
4. **Disclose gaps honestly** — explicitly list untested behavior, weaker assertions (`INVARIANT` / `SMOKE`), and known discrepancies vs. the ASM oracle. Never present smoke tests as equivalence tests.
