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
| `native_c_unit_tests` | `cd c_src && make test-native` | `UNIT` | Compiles pure C99 modules (`menu_logic.c`, `dungeon_engine.c`) with host GCC/Clang (`-std=c99 -Wall -Wextra -Werror`) with zero GBDK or PyBoy dependencies. Verifies compiled menu logic (212 assertions) and procedural dungeon engine (4,868 assertions: 4,567 LCG states, 320-floor determinism/BFS connectivity/symmetry/placement/visibility matrix, and ROM table checks). |
| `gbdk_c_build` | `cd c_src && make` | `BUILD` | Compiles and links `c_src/cave_noire_c.gb` (256 KB MBC5, `dungeon_engine.o` in Bank 8) with GBDK-2020/SDCC, emitting `.noi`/`.map` symbols and embedding `_g_model_layout` v2. |
| `layout_manifest_check` | `tools/run_tests.py` (uses `tools/test_harness.py`) | `UNIT` | Validates 16-bit `_g_model_layout` v2 (`sizeof(GameModel) > 255B`, `<= 4096B` SM83 WRAM budget, 56 fields, `DungeonRoom` stride), runs 6 negative drift checks (corrupted magic, version, WRAM overflow, field count, offset order, trailer), and verifies failure-bundle JSON capture. |
| `c_screen_smoke` | `python tools/verify_c_step2.py` | `SMOKE` | Boots `cave_noire_c.gb` in headless PyBoy, navigates all 7 interactive menu screens, asserts exact scene IDs and distinct non-blank (>= 3 shades) framebuffers. **Not an equivalence test.** |
| `step3_1_oracle_diff` | `python tools/verify_c_step3_1.py` | `EXACT` + `INVARIANT` | Replays deterministic menu input sequences on both `src/game.gb` and `cave_noire_c.gb`, comparing normalized state transitions via `tools/test_harness.py`, plus seeded RNG reproducibility. |
| `step3_2_dungeon` | `python tools/verify_c_step3_2.py` | `EXACT` + `INVARIANT` + `SMOKE` | Drives `cave_noire_c.gb` into `SCENE_DUNGEON` across all 4 themes, checks seeded reproducibility (`EXACT`), compares multi-room dark Floor 4 and Floor 6 generation byte-for-byte against untouched `src/game.gb` (`EXACT` geometry/exits/terrain/visibility, `INVARIANT` BFS connectivity & chest count), and saves failure reproduction bundles (seed, state diff, PyBoy savestate, PNG) on any failure. |

---

## Assertion Taxonomy

Every automated check must declare its strength honestly:

- **`BIT-IDENTICAL`** — Byte-for-byte cryptographic hash match against archived reference ROMs.
- **`UNIT`** — Compiled desktop C unit assertion against pure logic or ROM reference tables.
- **`EXACT`** — Exact value or state-transition equality between the C build and the ASM oracle (or exact repeat-run identity under the same RNG seed).
- **`INVARIANT`** — Behavioral guarantee (e.g., slot 0 is always Heal, Fairy L1–2 slot 1 is Key, RNG advances and responds to seed changes) where full byte-exact C-vs-ASM equivalence is not claimed.
- **`SMOKE`** — Basic liveness or visual sanity check (e.g., screen boots without crashing and renders >= 3 distinct shades).

**Never describe `SMOKE` or `INVARIANT` checks as `EXACT` equivalence tests.**

---

## Avoiding Silent Struct-Offset Drift (`_g_model_layout` v2, 16-Bit Capacity)

Python emulator tests must **never** hardcode C struct offsets.

1. `c_src/model_layout.c` compiles a ROM Bank 0 manifest (`const uint8_t g_model_layout[]`, **schema v2**) using SDCC's own `sizeof(GameModel)` and `offsetof(GameModel, ...)` macros encoded as **16-bit little-endian** values (supporting `GameModel` up to 65,535 bytes, with compile-time C99 assertions enforcing `sizeof(GameModel) <= 4096` SM83 WRAM ceiling), wrapped with magic bytes (`"CNLY"`), schema version (`2`), field count (`56`), and a `0xA5` trailer.
2. `tools/test_harness.py` (`GameModelLayout.load()`) resolves `_g_game` and `_g_model_layout` from `c_src/cave_noire_c.noi`, reads the manifest from `c_src/cave_noire_c.gb`, computes `room_stride` directly from `dungeon.rooms[1].active - dungeon.rooms[0].active`, and validates magic, version, field count, WRAM budget, strictly monotonic 16-bit offsets, and trailer before reading any WRAM field.
3. When adding or reordering fields in `GameModel` (`c_src/game_model.h`):
   - Update `g_model_layout[]` and `MODEL_LAYOUT_FIELDS` in `c_src/model_layout.c` and `LAYOUT_FIELDS` in `tools/test_harness.py` together.
   - Bump `LAYOUT_VERSION` whenever field ordering or encoding changes incompatibly.
   - If the two ever drift, `GameModelLayout.load()` raises `RuntimeError` immediately rather than reading wrong WRAM bytes silently.

---

## Failure Reproduction Bundles

When an emulator check fails under `CheckRecorder` with a reproduction context (`set_repro_context()`), `tools/test_harness.py` automatically writes a self-contained reproduction folder under `scratch/test_failures/<suite>/<label>/` containing:
- `repro.json`: exact RNG seed, failure detail, structured ASM vs. C `state_diff`, input replay log, frame counts, and exact CLI command to reproduce.
- `<session>.state`: PyBoy binary savestate for each open session.
- `<session>_screen.png`: 3x upscaled screenshot at the point of failure.

---

## Deterministic Randomness Protocol

- **ASM Oracle (`src/game.gb`)** is **never patched or modified** for testing. Differential tests inspect and seed its 16-bit LCG WRAM state directly at `$C011–$C012` via `read_asm_rng()` / `seed_asm_rng()` in `tools/test_harness.py`.
- **C Build (`c_src/cave_noire_c.gb`)** exposes `GameModel.rng_state` through `_g_model_layout`, inspected and seeded via `read_c_rng()` / `seed_c_rng()`.
- **Reproducibility:** Pass `--seed <uint16>` to `tools/run_tests.py` or `tools/verify_c_step3_1.py` (default `0x1991`). Two runs with the same seed and identical frame/input schedule must produce exact identical post-roll state and outputs.
- **Equivalence vs. Invariants:** Only assert `EXACT` C-vs-ASM RNG output parity for subsystems whose RNG algorithm and lookup tables have been ported verbatim; otherwise assert per-build seeded reproducibility (`EXACT`) plus cross-build behavioral rules (`INVARIANT`) and disclose the discrepancy explicitly.

---

## Known Discrepancies & Untested Behavior (Current Baseline)

To keep verification claims strictly truthful, the following gaps are explicitly tracked:

1. **Starting inventory & floor chest item-pool parity (`INVARIANT`, not `EXACT` vs. ASM):** `c_src/menu_logic.c` currently rolls starting slots 1–3 using a simplified 16-bit LCG over an 8-item pool without touching `dungeon.item_pool`, whereas `src/game.gb` draws from Bank 2 `$6750` (tree-blessing pool) and leaves 1 item in `$C190` before refilling `$6D4E` on the first floor chest. Slot 0 (`ITEM_HEAL` = `0x01`), Fairy L1–2 slot 1 (`ITEM_KEY` = `0x14`), floor geometry/corridors/stairs/darkness/chest-locations, and per-build seeded reproducibility are `EXACT`; full depleting item-pool parity across menu→dungeon is deferred to **Step 3.4**.
2. **Config / Avatar / Name Entry flow:** Verified via compiled native C unit tests (`c_src/tests/test_menu_logic.c`) and C screen smoke capture (`02_name_entry.png`), not yet differentially oracle-tested against `src/game.gb` in PyBoy.
3. **Framebuffer / VRAM visual parity & tile animations:** `tools/verify_c_step2.py` and `tools/verify_c_step3_2.py` verify distinct, non-blank rendering (`SMOKE`), not pixel-for-pixel VRAM equality with `src/game.gb`; animated Bank 7 dungeon tiles (`$D700`) and monster sprites are deferred to Steps 3.4–3.5.
4. **Unported subsystems:** Player movement/collision/warps/secret-passage carving, monsters/combat/items, SRAM saves, and Bank 7 sound are out of scope for Step 3.2 (Steps 3.3–3.5).

---

## Standing Testing Requirements (Steps 3.2+)

Every future implementation handoff and result report MUST:

1. **Specify a testing strategy upfront** — identify which rules belong in native desktop C unit tests (`c_src/tests/`) vs. headless PyBoy integration/oracle tests (`tools/`), and state how RNG will be controlled if randomness is involved.
2. **Extend shared test infrastructure** — build on `tools/test_harness.py`, `c_src/model_layout.c`, `c_src/tests/`, and `tools/run_tests.py` instead of writing standalone one-off harnesses with hardcoded offsets.
3. **Run the full regression suite** — execute `python tools/run_tests.py` before committing and report actual commands, pass/fail counts, assertion tiers, and commit SHA as verification evidence.
4. **Disclose gaps honestly** — explicitly list untested behavior, weaker assertions (`INVARIANT` / `SMOKE`), and known discrepancies vs. the ASM oracle. Never present smoke tests as equivalence tests.
