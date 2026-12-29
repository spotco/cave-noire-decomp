# Cave Noire — Curated Replay Fixtures & Regression Library (Item 5)

## 1. Overview

The durable replay fixture library under `fixtures/replays/` locks down long, realistic, multi-floor playthroughs, natural Game Overs, dark-floor navigation, a 5-quest zero-reseed SRAM persistence chain, and permanent regression traces for **all 6 confirmed parity bugs** (Item 4 Bugs #1–#5 + Item 5 Bug #6) as compact, self-contained schema-v1 JSON files.

Every fixture is replayed from cold boot through `PairedParitySession` (`tools/paired_session.py`), driving `src/asm_deterministic.gb` (`ASM_DET`) and `c_src/cave_noire_c_deterministic.gb` (`GB_C_DET`) in lockstep with **zero mid-run reseeds**, verifying at every single action boundary:
- Full mapped gameplay state parity (player, status, quest, inventory, all rooms, extended 36-slot monster state),
- Exact ordered gameplay RNG call-stream parity (`site_id`, `bound`, `pre_state`, `post_state`, `result`),
- Settled 160×144 framebuffer visual parity (`visual_mode="fast"` or `"full"`; `"off"` is rejected by schema v1 for committed fixtures),
- 512/512 low-nibble SRAM parity across persistence boundaries and final state, and
- Exact deterministic final checkpoints (`step_count`, `final_scene`, `final_phase`, `final_rng_state`, `total_rng_calls`, `quests_cleared`, `game_overs`, `max_floor_reached`, `sram_unlocked_levels`, and live-confirmed `mechanics_exercised`).

> **Bug #6 Caught & Locked Down During Item 5 Curation:** Replaying `play_q3_orb_l1_s0105` (steps 61–63) live caught a 6th genuine visual/state parity bug verified against `src/bank_000.asm` (`$33CC` + `$3407-$3412`): ASM clears and restricts overhead warning sprites (`$5A` crack / `$56` trap / `$42` secret) exclusively to `$C125=1` (`SUBSTATE_EXPLORE`) with priority `CRACK > TRAP > SECRET`, whereas C (`c_src/dungeon_view.c`) drew warning sprites during `SUBSTATE_TARGET_ADJ` and did not refresh `WORLD_WARN_CRACK_AHEAD` across facing-only changes and cancel/return-to-`EXPLORE` paths in `c_src/game_turn.c` and `c_src/items_sram.c`. Fixed in C, locked down natively in `c_src/tests/test_combat_items_sram.c` (`9p`), and locked down in dual parity by `bug_06_warning_sprite_explore`.

---

## 2. Committed Fixture Catalog (`fixtures/replays/`)

**Library Footprint:** 22 JSON files (`manifest.json` + 21 fixtures) totaling **89.5 KB (91,625 bytes)** — covering **1,475 steps** across the 13 mandatory `"gate"` fixtures and **2,663 steps** across all 21 `"gate"` + `"extended"` fixtures.

*(Note on provenance of step counts: per-run dark-floor step counts cited below originate from Item 4's `scratch/ai_corpus/summary_l*.json` run metadata; the committed schema-v1 fixtures record and verify boolean `dark_floor_fog` in `expected.mechanics_exercised` during live replay.)*

### Mandatory `"gate"` Tier (13 Fixtures — Executed by `tools/run_tests.py` Suite `curated_replays`)

| Fixture ID | Category | Quest(s) | Seed | Initial SRAM | Steps | Final Scene / Phase | Final RNG | RNG Calls | Max Floor | Final SRAM Unlocks | Key Mechanics Exercised |
|---|---|---|---|---|---:|---|---|---:|---:|---|---|
| `play_q1_monster_l2_s1991` | `long_playthrough` | Q1 L2 | `0x1991` | unlocked | 88 | `CLEARED` | `0x048A` | 46 | 3 | `[3,1,1,1]` | chests, warps, Fire aim, melee, stairs, Exit Door clear |
| `play_q2_gold_l1_s1991` | `long_playthrough` | Q2 L1 | `0x1991` | blank | 83 | `CLEARED` | `0x0E3D` | 36 | 3 | `[1,2,1,1]` | gold/chests, warps, Fire aim, melee, stairs, Exit Door clear |
| `play_q3_orb_l1_s0105` | `long_playthrough` | Q3 L1 | `0x0105` | blank | 75 | `CLEARED` | `0x02E4` | 31 | 3 | `[1,1,2,1]` | multi-floor Orbs, chests, warps, crack-facing `TARGET_ADJ`, Exit Door |
| `play_q4_fairy_l1_s0105` | `long_playthrough` | Q4 L1 | `0x0105` | blank | 65 | `CLEARED` | `0x0856` | 28 | 3 | `[1,1,1,2]` | Key + Fairy Cage rescue, warps, Fire aim, stairs, Exit Door |
| `play_q4_fairy_l2_dark_s1991` | `long_playthrough` | Q4 L2 | `0x1991` | unlocked | 175 | `CLEARED` | `0x026B` | 61 | 4 | `[1,1,1,3]` | **`dark_floor_fog`** (70 dark steps in Item 4 corpus), buffs, poison, 7 items, 2 Fairy rescues |
| `gameover_q2_gold_l3_s1991` | `outcome_game_over` | Q2 L3 | `0x1991` | unlocked | 154 | `GAME_OVER` | `0x0B56` | 39 | 2 | `[1,3,1,1]` | natural lethal combat, Game Over visual + SRAM, buffs, poison, 5 items |
| `chain_5quest_persist_s1991` | `persistence_chain` | `1:1→1:2→2:1→3:1→4:1` | `0x1991` | blank | 362 | `GUILD` | `0x072C` | 149 | 3 | `[3,2,2,2]` | **5/5 consecutive clears, 0 reseeds**, SRAM unlocks across all 4 quests, Fairy, poison, warps |
| `bug_01_exit_door_poison` | `bug_regression` *(full-run terminal)* | Q1 L1 | `0x1991` | blank | 56/56 | `CLEARED` | `0x0D62` | 28 | 2 | `[2,1,1,1]` | **Trigger:** `exit_door_poison_tick` (terminal step 56 Exit Door `$11` ticks poison `1→0` before Quest Clear) |
| `bug_02_aim_cursor_hud_dirty` | `bug_regression` *(prefix-minimized)* | Q4 L1 | `0x1991` | blank | 49/88 | `DUNGEON` / `EXPLORE` | `0x0A78` | 26 | 2 | `[1,1,1,1]` | **Trigger:** `aim_cursor_fire_confirm` (step 48 `ITEM_FIRE` confirm redraws VRAM `$9A0A` `0xAC→0x8E` + step 49 check) |
| `bug_03_fairy_down_facing` | `bug_regression` *(prefix-minimized)* | Q4 L1 | `0x0421` | blank | 67/69 | `DUNGEON` / `EXPLORE` | `0x0E8F` | 30 | 3 | `[1,1,1,1]` | **Trigger:** `fairy_rescue_down_to_right` (step 66 Fairy rescue from above `DOWN→RIGHT` + step 67 check) |
| `bug_04_lethal_monster_loop` | `bug_regression` *(full-run terminal)* | Q2 L2 | `0x1991` | unlocked | 154/154 | `GAME_OVER` | `0x0B82` | 49 | 3 | `[1,2,1,1]` | **Trigger:** `lethal_monster_full_loop` (terminal step 154 Cloak expiry + lethal turn still executing higher-index slots `[1,3,4]` before Game Over) |
| `bug_05_autotarget_crumble_defer` | `bug_regression` *(prefix-minimized)* | Q1 L3 | `0x1991` | unlocked | 83/112 | `DUNGEON` / `EXPLORE` | `0x084A` | 41 | 2 | `[3,1,1,1]` | **Trigger:** `crumble_defer_autotarget` (step 82 `TARGET_ADJ` defers `$0F` crumble + step 83 collapse `$0F→$1E`) |
| `bug_06_warning_sprite_explore` | `bug_regression` *(prefix-minimized)* | Q3 L1 | `0x0105` | blank | 64/75 | `DUNGEON` / `EXPLORE` | `0x0909` | 30 | 3 | `[1,1,1,1]` | **Trigger:** `warning_sprite_explore_only` (steps 61–64 live OAM check: warning `$5A` shown in `EXPLORE`, suppressed in `TARGET_ADJ`, cleared on re-face) |

*Note on Bug Fixture Trimming:* `bug_02`, `bug_03`, `bug_05`, and `bug_06` are **prefix-minimized** below their parent corpus trace (`step_count < minimized_from_steps`, asserted in CR3). `bug_01` (step 56/56) and `bug_04` (step 154/154) trigger on the **terminal step** of their parent playthrough, so their minimal cold-boot prefix is the full run.

### Extended `"extended"` Tier (8 Fixtures — Executed via `--extended` Stress Mode)

| Fixture ID | Category | Quest | Seed | Initial SRAM | Steps | Final Scene | Final RNG | RNG Calls | Max Floor | Final SRAM Unlocks | Key Mechanics Exercised |
|---|---|---|---|---|---:|---|---|---:|---:|---|---|
| `ext_q1_monster_l1_s0421` | `long_playthrough` | Q1 L1 | `0x0421` | blank | 113 | `CLEARED` | `0x11C6` | 25 | 2 | `[2,1,1,1]` | alternate seed `0x0421`, Fire aim, melee, warps, Exit Door |
| `ext_q1_monster_l2_s0105` | `long_playthrough` | Q1 L2 | `0x0105` | unlocked | 87 | `CLEARED` | `0x0886` | 35 | 2 | `[3,1,1,1]` | alternate seed `0x0105`, L2 buffs, chests, Fire aim, melee |
| `ext_q2_gold_l1_s0421` | `long_playthrough` | Q2 L1 | `0x0421` | blank | 104 | `CLEARED` | `0x0B7C` | 34 | 3 | `[1,2,1,1]` | alternate seed `0x0421`, buffs, chests, 4 items |
| `ext_q2_gold_l2_s0105` | `long_playthrough` | Q2 L2 | `0x0105` | unlocked | 128 | `CLEARED` | `0x10A1` | 44 | 3 | `[1,3,1,1]` | alternate seed `0x0105`, L2 7 rooms, buffs, chests, warps |
| `ext_q3_orb_l2_s0105` | `long_playthrough` | Q3 L2 | `0x0105` | unlocked | 134 | `CLEARED` | `0x1044` | 52 | 4 | `[1,1,3,1]` | alternate seed `0x0105`, **`dark_floor_fog`** (34 dark steps in Item 4 corpus), 4 floors |
| `ext_q3_orb_l3_s1991` | `long_playthrough` | Q3 L3 | `0x1991` | unlocked | 257 | `CLEARED` | `0x0F42` | 74 | 5 | `[1,1,4,1]` | deep 5-floor L3 **`dark_floor_fog`** (41 dark steps in Item 4 corpus, 12 rooms, poison, buffs) |
| `ext_q4_fairy_l2_s0105` | `long_playthrough` | Q4 L2 | `0x0105` | unlocked | 150 | `CLEARED` | `0x0B7A` | 54 | 4 | `[1,1,1,3]` | alternate seed `0x0105`, **`dark_floor_fog`** (27 dark steps in Item 4 corpus), 2 Fairy rescues (`DOWN→RIGHT`) |
| `ext_q4_fairy_l3_s1991` | `outcome_game_over` | Q4 L3 | `0x1991` | unlocked | 215 | `GAME_OVER` | `0x0370` | 44 | 3 | `[1,1,1,3]` | L3 natural Game Over after rescuing 1 Fairy, chests, poison, warps |

---

## 3. Fixture Schema v1 Specification

Every file `fixtures/replays/<fixture_id>.json` conforms strictly to `schema_version: 1` (enforced by `validate_fixture_schema()` in `tools/verify_curated_replays.py`):

```json
{
  "schema_version": 1,
  "fixture_id": "bug_06_warning_sprite_explore",
  "tier": "gate",
  "category": "bug_regression",
  "description": "Item 5 Bug #6 (minimized 64/75 steps): ...",
  "seed": {
    "hex": "0x0105",
    "int": 261
  },
  "initial_sram_hex": "",
  "quest_sequence": [{ "quest": 3, "level": 1 }],
  "comparison_policy": {
    "visual_mode": "fast",
    "check_state": true,
    "check_rng_stream": true,
    "check_sram_on_menu_boundaries": true,
    "audio_compared": false
  },
  "provenance": {
    "origin_commit": "<git-sha>",
    "rom_identities": {
      "asm_det_sha256": "<64-hex>",
      "c_det_sha256": "<64-hex>",
      "c_det_noi_sha256": "<64-hex>",
      "layout_version": 9,
      "layout_struct_size": 2018
    },
    "source_trace": "scratch/ai_corpus/q3_orb_l1_s0105.json",
    "minimized_from_steps": 75,
    "bug_id": "bug_06_warning_sprite_explore"
  },
  "expected": {
    "step_count": 64,
    "final_scene": "DUNGEON",
    "final_phase": "EXPLORE",
    "final_rng_state": "0x0909",
    "total_rng_calls": 30,
    "quests_cleared": 0,
    "game_overs": 0,
    "max_floor_reached": 3,
    "sram_unlocked_levels": [1, 1, 1, 1],
    "mechanics_exercised": [
      "aim_cursor_fire_confirm",
      "aim_cursor_spell",
      "chest_open",
      "item_use",
      "melee_combat",
      "stairs_descent",
      "warning_sprite_explore_only",
      "warp_pad"
    ]
  },
  "actions": ["a", "up", "..."]
}
```

### Field Notes
- **`initial_sram_hex`**: Compact `""` when blank 512×`0x00`, or exact 1,024-character lowercase hex string (512 bytes) for unlocked higher-difficulty SRAM images (L2/L3).
- **`comparison_policy.visual_mode`**: Must be `"fast"` or `"full"` for committed fixtures (`"off"` is rejected by schema v1).
- **`provenance.rom_identities`**: Records the exact SHA-256 hashes of `src/asm_deterministic.gb`, `c_src/cave_noire_c_deterministic.gb`, and `c_src/cave_noire_c_deterministic.noi` plus `_g_model_layout` `layout_version` and `layout_struct_size` at curation time.
  - Default verification checks both `layout_version` and `layout_struct_size` compatibility, reports exact vs rebuilt ROM identity status transparently, and enforces 0 dual-parity discrepancies + exact deterministic `expected` checkpoints.
  - Passing `--strict-identity` fails closed if any on-disk ROM, `.noi`, or layout identity differs from `provenance.rom_identities`.
- **`fixtures/replays/manifest.json`**: Canonical sorted index (`gate` then `extended`) with summary totals (`total_fixtures`, `gate_fixtures`, `extended_fixtures`, `bug_regression_fixtures`, `total_gate_steps`, `total_extended_steps`, `total_all_steps`), all cross-checked against disk files in CR1.

---

## 4. Curation & Minimization Workflow (`tools/curate_replays.py`)

Fixtures can be curated from `scratch/ai_corpus/` traces **or** refreshed self-contained from existing committed fixtures under `fixtures/replays/`:

```powershell
# Self-contained live refresh of all committed fixtures/replays/*.json (no scratch/ai_corpus/ required):
python tools/curate_replays.py --refresh-fixtures

# Rebuild & live-verify the entire default 21-fixture library from scratch/ai_corpus/:
python tools/curate_replays.py --curate-default

# Curate and prefix-minimize a single trace into fixtures/replays/<id>.json:
python tools/curate_replays.py `
  --trace scratch/ai_corpus/q3_orb_l1_s0105.json `
  --id bug_06_warning_sprite_explore `
  --tier gate `
  --category bug_regression `
  --max-steps 64 `
  --bug-id bug_06_warning_sprite_explore `
  --description "Item 5 Bug #6 (minimized 64/75 steps): Q3 L1 0x0105 warning OAM suppression in TARGET_ADJ"

# Regenerate manifest.json only:
python tools/curate_replays.py --rebuild-manifest
```

`curate_replays.py` **never writes an unverified fixture**: it replays every candidate live through `PairedParitySession`, refuses to save if any parity discrepancy occurs (or if a `bug_regression` fixture is unmapped or fails to fire its live trigger), populates exact `expected` checkpoints and `provenance.rom_identities`, validates against schema v1, and updates `fixtures/replays/manifest.json`.

---

## 5. Verification Commands & Modes (`tools/verify_curated_replays.py`)

Registered as mandatory suite **`curated_replays`** in `tools/run_tests.py` (`CheckRecorder`, `require_scenarios=True`, `fast_skip=True`, `requires_suites=("asm_det_build", "gbdk_c_det_build")`):

| Mode | Command | What It Runs |
|---|---|---|
| **Default Mandatory Gate** | `python tools/verify_curated_replays.py` | **CR1** (manifest/schema/hygiene/summary totals/coverage/layout & ROM identity audit), **CR2** (7 gate playthroughs + Game Over + 5-quest persistence chain), **CR3** (all 6 confirmed bug regressions with live hardware/state trigger confirmation), **CR4** (repeatability + 4 live negative controls: wrong action, tampered seed +1, live tampered `expected.final_rng_state`, `--strict-identity` fail-closed). |
| **Strict ROM Identity Gate** | `python tools/verify_curated_replays.py --strict-identity` | Same as default gate, plus fails closed on any SHA-256 or layout mismatch between on-disk deterministic ROM/`.noi` files and `provenance.rom_identities`. |
| **Extended Stress Suite** | `python tools/verify_curated_replays.py --extended` | Runs CR1–CR4 **plus CR5**, replaying all 8 `"extended"` tier fixtures (all 21 committed fixtures, 2,663 total steps). |
| **Live AI Seed Sweep** | `python tools/verify_curated_replays.py --sweep 4 --seed 0x2025` | Runs CR1–CR4 **plus CR6**, executing `N` fresh live AI dual-parity seeds via `run_ai_parity` across Q1–Q4 on top of the curated library. |
| **Single-Fixture Diagnostic** | `python tools/verify_curated_replays.py --fixture bug_06_warning_sprite_explore` | Replays one fixture and prints its full JSON `ReplayOutcome`. |
| **Full 30-Suite Regression Gate** | `python tools/run_tests.py` | Runs all 30 mandatory suites including `asm_bit_identical` (`cd src && make verify`), `ai_player` (autoplay Bank 0/1 budgets), and `curated_replays`. |

---

## 6. Strict Repository Hygiene Rules

Enforced automatically in **CR1 (`cr1_manifest_schema_hygiene`)**:
1. **JSON-only under `fixtures/replays/`:** Zero subdirectories and zero non-`.json` files are permitted.
2. **Forbidden artifacts:** Screenshots (`.png`/`.bmp`/`.jpg`), savestates (`.state`/`.sav`), SRAM dumps (`.ram`), ROMs (`.gb`/`.gbc`), symbol/map dumps (`.sym`/`.noi`/`.map`), and raw archives are strictly forbidden inside `fixtures/replays/` and remain gitignored under `scratch/`.
3. **Compactness budget:** Every individual fixture must be `<= 32 KB` and the entire `fixtures/replays/` directory must remain `<= 256 KB`.
