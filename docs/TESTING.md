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
| `native_c_unit_tests` | `cd c_src && make test-native` | `UNIT` | Compiles pure C modules with host GCC/Clang (`-std=c99 -Wall -Wextra -Werror`) with zero GBDK or PyBoy dependencies. Verifies compiled behavior directly, including cross-checking all 40 quest targets and 10 base-stat tiers against `src/game.gb` bytes. |
| `gbdk_c_build` | `cd c_src && make` | `BUILD` | Compiles and links `c_src/cave_noire_c.gb` (256 KB MBC5) with GBDK-2020/SDCC, emitting `.noi`/`.map` symbols and embedding `_g_model_layout`. |
| `layout_manifest_check` | `tools/run_tests.py` (uses `tools/test_harness.py`) | `UNIT` | Validates `_g_model_layout` embedded in `cave_noire_c.gb` and runs negative mutation checks (corrupted magic, version, struct size, offset order, trailer) to confirm layout drift fails loudly. |
| `c_screen_smoke` | `python tools/verify_c_step2.py` | `SMOKE` | Boots `cave_noire_c.gb` in headless PyBoy, navigates all 7 interactive English screens, asserts exact scene IDs and distinct non-blank (>= 3 shades) framebuffers. **Not an equivalence test.** |
| `step3_1_oracle_diff` | `python tools/verify_c_step3_1.py` | `EXACT` + `INVARIANT` | Replays deterministic input sequences on both `src/game.gb` and `cave_noire_c.gb`, comparing normalized state transitions via `tools/test_harness.py`, plus seeded RNG reproducibility. |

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

## Avoiding Silent Struct-Offset Drift (`_g_model_layout`)

Python emulator tests must **never** hardcode C struct offsets.

1. `c_src/model_layout.c` compiles a small ROM Bank 0 manifest (`const uint8_t g_model_layout[]`) using SDCC's own `sizeof(GameModel)` and `offsetof(GameModel, ...)` macros, wrapped with magic bytes (`"CNLY"`), a schema version byte, and a `0xA5` trailer.
2. `tools/test_harness.py` (`GameModelLayout.load()`) resolves `_g_game` and `_g_model_layout` from `c_src/cave_noire_c.noi`, reads the manifest from `c_src/cave_noire_c.gb`, and validates magic, version, struct size, strictly monotonic field offsets, and trailer before reading any WRAM field.
3. When adding or reordering fields in `GameModel` (`c_src/game_model.h`):
   - Update `g_model_layout[]` in `c_src/model_layout.c` and `LAYOUT_FIELDS` in `tools/test_harness.py` together.
   - Bump `LAYOUT_VERSION` whenever field ordering or semantics change incompatibly.
   - If the two ever drift, `GameModelLayout.load()` raises `RuntimeError` immediately rather than reading wrong WRAM bytes silently.

---

## Deterministic Randomness Protocol

- **ASM Oracle (`src/game.gb`)** is **never patched or modified** for testing. Differential tests inspect and seed its 16-bit LCG WRAM state directly at `$C011–$C012` via `read_asm_rng()` / `seed_asm_rng()` in `tools/test_harness.py`.
- **C Build (`c_src/cave_noire_c.gb`)** exposes `GameModel.rng_state` through `_g_model_layout`, inspected and seeded via `read_c_rng()` / `seed_c_rng()`.
- **Reproducibility:** Pass `--seed <uint16>` to `tools/run_tests.py` or `tools/verify_c_step3_1.py` (default `0x1991`). Two runs with the same seed and identical frame/input schedule must produce exact identical post-roll state and outputs.
- **Equivalence vs. Invariants:** Only assert `EXACT` C-vs-ASM RNG output parity for subsystems whose RNG algorithm and lookup tables have been ported verbatim; otherwise assert per-build seeded reproducibility (`EXACT`) plus cross-build behavioral rules (`INVARIANT`) and disclose the discrepancy explicitly.

---

## Known Discrepancies & Untested Behavior (Current Baseline)

To keep verification claims strictly truthful, the following gaps are explicitly tracked:

1. **Starting inventory slots 1–3 (`INVARIANT`, not `EXACT` vs. ASM):** `c_src/menu_logic.c` currently rolls slots 1–3 using a simplified 16-bit LCG (`* 25173 + 13849`) over an 8-item pool (`STARTING_ITEM_POOL`), whereas the original ASM ROM uses `$C011–$C012` with Bank 2 weighted tables. Slot 0 (`ITEM_HEAL` = `0x01`) and Fairy L1–2 slot 1 (`ITEM_KEY` = `0x14`) are exact; full weighted-pool parity is deferred to **Step 3.4**.
2. **Config / Avatar / Name Entry flow:** Verified via compiled native C unit tests (`c_src/tests/test_menu_logic.c`) and C screen smoke capture (`02_name_entry.png`), not yet differentially oracle-tested against `src/game.gb` in PyBoy.
3. **Quest Confirm cancel (`B` / `NO`) cursor position:** On returning to Quest Select, the ASM ROM resets the map cursor to Monster (bottom-left), whereas C preserves the last map coordinates. Scenario 2 in `tools/verify_c_step3_1.py` navigates explicitly rather than assuming reset behavior.
4. **Framebuffer / VRAM visual parity:** `tools/verify_c_step2.py` verifies distinct, non-blank rendering (`SMOKE`), not pixel-for-pixel equality with `src/game.gb`.
5. **Unported subsystems:** Dungeon generation/rendering, player movement, monsters/combat/items, SRAM saves, and Bank 7 sound are not yet implemented (Steps 3.2–3.5).

---

## Standing Testing Requirements (Steps 3.2+)

Every future implementation handoff and result report MUST:

1. **Specify a testing strategy upfront** — identify which rules belong in native desktop C unit tests (`c_src/tests/`) vs. headless PyBoy integration/oracle tests (`tools/`), and state how RNG will be controlled if randomness is involved.
2. **Extend shared test infrastructure** — build on `tools/test_harness.py`, `c_src/model_layout.c`, `c_src/tests/`, and `tools/run_tests.py` instead of writing standalone one-off harnesses with hardcoded offsets.
3. **Run the full regression suite** — execute `python tools/run_tests.py` before committing and report actual commands, pass/fail counts, assertion tiers, and commit SHA as verification evidence.
4. **Disclose gaps honestly** — explicitly list untested behavior, weaker assertions (`INVARIANT` / `SMOKE`), and known discrepancies vs. the ASM oracle. Never present smoke tests as equivalence tests.
