# Cave Noire — AI Player & Long-Running Dual-Parity Testing Report (Item 4)

## 1. Overview & Non-Negotiable Contracts

Item 4 delivers two complementary, deterministic AI players for Cave Noire and uses them to stress-test the C port against the original 1991 Game Boy assembly over thousands of uninterrupted dual-parity steps:

1. **Python Perfect-Information AI (`tools/ai_player.py`) + Long-Run Dual-Parity Runner (`tools/run_ai_parity.py`):**
   Drives `PairedParitySession` (`src/asm_deterministic.gb` alongside `c_src/cave_noire_c_deterministic.gb`) from cold boot through menus, multi-floor exploration, combat, item use/drop, dark floors, Fairy rescue, Quest Clear, Game Over, and multi-quest SRAM persistence chains with **zero mid-run reseeding** and **stop-on-first-discrepancy** enforcement.
2. **Portable C99 Autoplay Engine (`c_src/cn_ai.{h,c}`) + Game Boy Cartridge Feasibility Build (`make autoplay` -> `c_src/cave_noire_c_autoplay.gb`):**
   A pure C99 (`-std=c99 -Wall -Wextra -Werror`), zero-GBDK, zero-mutable-global AI consuming **only** public `cn_view_*()` snapshots from `c_src/cn_core.h`, proven both across a 64-game native C99 matrix (`c_src/tests/test_ai_player.c`, ASan+UBSan clean) and **running live on Game Boy SM83 hardware/PyBoy** from ROM Bank 1 to autonomously clear Quest 1 Level 1.

### Read-Only Observation & Zero-Sync-Repair Contract

| Invariant | Python AI (`tools/ai_player.py`) | Portable C99 AI (`c_src/cn_ai.{h,c}`) |
|---|---|---|
| Observation API | `observe_paired_session(sess)` reads **only** `sess.c` (`GB_C_DET`) via `GameModelLayout` (`read_u8`/`read_u16_le`) | Calls **only** public `cn_view_*()` value-snapshot APIs from `cn_core.h` |
| ASM access | **Forbidden** (verified by `_ForbiddenAsmProxy` in `AI-1`) | None (portable C99 has zero ASM visibility) |
| WRAM/SRAM/RNG mutation | **Zero** (`event_log` length & RNG state verified unchanged in `AI-1`) | **Zero** (`const CnGame *g`, zero `GameModel` dereferences) |
| Output actions | Strictly legitimate `up/down/left/right/a/b/start/select` | Strictly legitimate `INPUT_*` joypad bitmasks |
| Determinism | 100% deterministic (zero `random`, deterministic tie-breaking) | 100% deterministic (zero mutable statics, caller-owned `CnAiState`) |
| Mid-run repair / reseed | **Never** (halts immediately with schema-v3 bundle on first mismatch) | N/A |

### Accessible vs. Unavailable Observation Fields

| Category | Python `AiObservation` (`tools/ai_player.py`) | Portable C99 `cn_view_*()` (`c_src/cn_ai.c`) |
|---|---|---|
| Scene, substate, popup kind, menu cursors, unlocked/selected levels | Accessible (`scene`, `substate`, cursors, `unlocked_level[4]`, `selected_level[4]`) | Accessible (`CnSessionView`, `CnQuestView`, `CnUiView`) |
| Player stats, effective ATK/DEF, equipment, buffs, poison, position, warnings | Accessible (`hp..eff_defense`, `active_buff`, `poison_turns`, `warning_flags`) | Accessible (`CnPlayerView`) |
| Inventory (8 slots), menu action/cursor, pending item, target/aim cursor | Accessible (`inventory[8]`, `item_menu_*`, `target_*`, `cursor_{row,col}`) | Accessible (`CnInventoryView`, `CnUiView`) |
| Floor metadata (`floor_grid[64]`, special rooms, warps, dark floor) | Accessible (`CnDungeonView`-equivalent fields) | Accessible (`CnDungeonView`) |
| All rooms `1..room_count`: tiles, resolved overlay items (incl. chest contents), `open_exits`, `secret_exits`, `dark_rows` | Accessible (`AiRoomObs[1..room_count]`) | Accessible one room at a time via `cn_view_room()` |
| Exact `secret_cursor_{row,col}` coordinates | Accessible (read from `_g_model_layout` v9) | **Unavailable** in `CnRoomView`; `cn_ai.c` combines `secret_exits` bitmask + `CnPlayerView.warning_flags` (`WORLD_WARN_SECRET_NEAR` `'?'`) to locate and carve secret walls with zero `cn_core.h` ABI changes |
| All active floor monsters (class, footprint, HP, ATK, DEF, flags, sleeping mimic) | Accessible (`AiMonsterObs` across 36 slots, incl. `drop_item`) | Accessible via `cn_view_monsters()` (`drop_item` not exposed in `CnMonsterView`) |
| `rng_state` & future RNG rolls | **Intentionally excluded** from `AiObservation` | Unused (ignored even though `CnSessionView.rng_state` exists) |
| Un-generated future floors (`floor + 1..max_floor`) | Unavailable | Unavailable |

---

## 2. Python Perfect-Information AI Architecture & Measured Dual-Parity Matrix

### Architecture & Heuristics (`tools/ai_player.py`)

- **Menu Navigation:** Automatically routes from `TITLE` / `GUILD` -> `QUEST_SELECT` (2×2 map) -> `LEVEL_SELECT` (clamped to unlocked SRAM level) -> `QUEST_CONFIRM` -> `CHARACTER_SHEET` -> `ITEM_LOADOUT` -> `DUNGEON`, and handles `CLEARED` / `GAME_OVER` -> `GUILD` transitions for multi-quest queues.
- **Full-Floor Multi-Room Weighted Dijkstra:** Builds a single unified state graph over `(room_id, row, col)` across all rooms `1..room_count` (at most 720 nodes), incorporating open corridors, secret-wall carving (`secret_cursors`), and paired Warp pads (`$20` via `a`), while avoiding lethal Lava (`$19-$1B`), Holes (`$0E/$1E`), and high-threat monster-adjacent cells when possible.
- **Quest Policies:**
  - **Q1 Monster:** Prioritizes in-room upgrades (Swords/Shields/HP-Up/Luck/Heal/Fire/Faigaa) and winnable low-HP monsters (`defense < 99`), descends stairs once floor targets are exhausted, routes to Exit Door (`$11`) when `quest_complete == 1`.
  - **Q2 Gold:** Targets exposed gold piles (`$10/$11`), gold chests (`$90/$91`), and upgrades; descends stairs when floor is cleared of gold.
  - **Q3 Orb:** Targets exposed Orbs (`$07`) and Orb chests (`$87`), protects Orbs from ever being dropped, descends stairs until `quest_complete == 1`.
  - **Q4 Fairy:** Collects Key (`$14`), routes adjacent to Fairy Cage (`$22`), uses Key via 2-stage Item Menu (`ITEM_MENU -> ITEM_SLOT -> ADJ_ITEM`), descends/exits once target fairies are rescued.
- **Survival, Spells & Inventory Management:** Uses `Heal`/`Heal-B` at low HP, `Antidote` when poisoned, `Cloak`/`Attack`/`Defense` buffs in high-threat fights, `Fire`/`Faigaa` (with non-solid-tile BFS for 1×1 `AIM_CURSOR` and free-aim for 2×2 `Faigaa`), `Lamplit` on dark rooms, and steps onto plain `$09` floor to drop low-priority items if inventory is full when a quest/upgrade item is on the floor.

### Measured Long-Running Dual-Parity Sweep (`ASM_DET == GB_C_DET`, Zero Reseeds)

Executed via `tools/run_ai_parity.py` with full mapped state comparison (player, status, quest, inventory, all rooms, extended monster state, 512/512 SRAM low-nibbles), complete ordered RNG call-stream comparison, and settled 160×144 framebuffer comparison (`visual_mode="fast"`). All 25 structured replay traces (+ 4 summary JSONs) were exported to `scratch/ai_corpus/` (gitignored local output ready for Item 5 curation; reproducible verbatim on any checkout via the commands below):

```bash
python tools/run_ai_parity.py --quest all --levels 1 --seeds 0x1991,0x0105,0x0421 --max-steps 260 --visual-mode fast --corpus-dir scratch/ai_corpus --summary-json scratch/ai_corpus/summary_l1.json
python tools/run_ai_parity.py --quest all --levels 2 --seeds 0x1991,0x0105 --max-steps 300 --visual-mode fast --corpus-dir scratch/ai_corpus --summary-json scratch/ai_corpus/summary_l2.json
python tools/run_ai_parity.py --quest all --levels 3 --seeds 0x1991 --max-steps 320 --visual-mode fast --corpus-dir scratch/ai_corpus --summary-json scratch/ai_corpus/summary_l3.json
python tools/run_ai_parity.py --chain "1:1,1:2,2:1,3:1,4:1" --seeds 0x1991 --max-steps 550 --visual-mode fast --corpus-dir scratch/ai_corpus --summary-json scratch/ai_corpus/summary_chain.json
```

| Sweep Group | Quests × Seeds | Runs | Cleared | Game Over | Parity OK | Total Steps | Dungeon Steps | RNG Calls Compared | Dark-Floor Steps | Items Used | Fairy Rescues |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Level 1 Matrix** (`0x1991, 0x0105, 0x0421`) | Q1–Q4 × 3 | 12 | **12/12 (100.0%)** | 0 | **12/12** | 1,020 | 936 | 356 | 0 | 21 | 3 |
| **Level 2 Matrix** (`0x1991, 0x0105`) | Q1–Q4 × 2 | 8 | **7/8 (87.5%)** | 1 | **8/8** | 1,131 | 1,083 | 393 | 164 | 34 | 4 |
| **Level 3 Matrix** (`0x1991`) | Q1–Q4 × 1 | 4 | **2/4 (50.0%)** | 2 | **4/4** | 738 | 714 | 199 | 41 | 17 | 1 |
| **5-Quest Persistence Chain** (`1:1->1:2->2:1->3:1->4:1`, `0x1991`) | 5 consecutive quests, 0 reseeds | 1 (5 quests) | **5/5 (100.0%)** | 0 | **1/1** | 362 | 324 | 149 | 0 | 8 | 1 |
| **TOTAL** | **29 full quest attempts** | **25 sessions** | **26/29 (89.7%)** | **3** | **25/25 (0 discrepancies)** | **3,251** | **3,057** | **1,097** | **205** | **80** | **9** |

**Settled Framebuffer Classifications across all 3,276 verified boundaries (25 boots + 3,251 steps):**
- `PIXEL-EXACT`: **1,666** (50.9%)
- `ANIM-CYCLE`: **1,343** (41.0%)
- `ANIM-FROZEN-PHASE`: **189** (5.8%)
- `DOCUMENTED-EXCEPTION`: **78** (2.4% — original ROM `$9497`/`$936F`/Q1 trophy box)
- `MISMATCH`: **0** (0.0%)

---

## 3. Five Genuine C-Port Bugs Discovered & Fixed by Long-Run AI Testing

Running uninterrupted AI play under strict stop-on-first-discrepancy dual parity uncovered **5 genuine, previously undetected C-port defects** (4 gameplay/parity bugs and 1 visual HUD bug). Each was traced back to the exact 1991 SM83 assembly instruction, fixed in `c_src/`, and locked down with permanent native C regression tests in `c_src/tests/test_combat_items_sram.c` (`9k`–`9o`):

| # | Triggering AI Run & Step | Discrepancy Kind | Root Cause (Verified Against 1991 ASM) | Fix & Regression Test |
|---|---|---|---|---|
| **1** | Q1 L1 `0x1991`, step 56 (`a` on Exit Door `$11`) | `STATE_MISMATCH` (`status.poison_turns`: ASM `0` vs C `1`) | ASM Bank 0 `$33AE-$33C5` + `$0B46-$0B4D` clears `room_entry_mercy` and ticks poison **before** dispatching `$C10A=3` (Quest Clear at `$0BD4`); lethal poison on the Exit Door preempts Quest Clear with Game Over! C skipped `tick_poison_only()` on Exit Door. | `c_src/game_turn.c`: run `room_entry_mercy = 0` + `tick_poison_only()` before Quest Clear (returning `WORLD_EVENT_PLAYER_DIED` if HP hits 0). Regression: `9k` (`dp_exit_pois*`). |
| **2** | Q4 L1 `0x1991`, step 48 (`a` confirming `ITEM_FIRE` aim) | `VISUAL_MISMATCH` (`170 px` in HUD `x=80..95, y=129..143`) | Exiting `SUBSTATE_AIM_CURSOR` (`Fire`/`Faigaa`/`Flight`/`Boulder`) or `SUBSTATE_ADJ_ITEM` (`Stairs`/cancel) forgot to set `VIEW_DIRTY_HUD`, leaving the aimed item's HUD icon (`$AC..$AF`) stuck on screen instead of redrawing the hero icon (`$8E..$91`). | `c_src/items_sram.c`: set `d->view_dirty |= VIEW_DIRTY_HUD` on all 6 confirm/cancel exits from `item_step_aim_cursor()` and `item_step_adj_item()`. Regression: `9l` (`dp_*_hud_dirty`). |
| **3** | Q4 L1 `0x0421`, step 66 (`a` confirming Fairy Key from above) | `STATE_MISMATCH` (`player.facing`: ASM `0` RIGHT vs C `3` DOWN) | ASM Bank 1 `$42DB-$4323` Fairy Rescue orbit runs 121 frames (360°, preserving facing) for R/L/U, but **151 frames** (`$4308 = $97`, 450°) for `FACING_DOWN`, leaving the hero facing `FACING_RIGHT (0)`. | `c_src/items_sram.c`: set `d->player_facing = FACING_RIGHT` when rescuing a Fairy while `FACING_DOWN`. Regression: `9m` (`dp_fairy_final_facing` for all 4 facings). |
| **4** | Q2 L2 `0x1991`, step 154 (`right` into monster as Cloak expired) | `STATE_MISMATCH` (`monsters_core`: slots `1,3,4` moved in ASM, frozen in C) | ASM Bank 1 `$451F-$4584` iterates all 36 monster slots `0..35` to completion before Bank 0 `$0B33` checks `HP == 0 -> Game Over`. C had an unfaithful `if (run_outcome != RUN_ACTIVE) break;` inside `monsters_run_turn()`. | `c_src/combat_monsters.c`: remove early-break on player death in `monsters_run_turn()`. Regression: `9n` (`dp_lethal_turn_slot1_still_moved`). |
| **5** | Q1 L3 `0x1991`, step 82 (`left` off `$0F` crumbled tile into auto-target) | `STATE_MISMATCH` (`active_room_tiles` `(4,4)`: ASM `0x0F` vs C `0x1E`) | ASM Bank 0 `$346D` enters `$C125=7` auto-target lock-on **before** `$0B9B` (collapse prior `$0F`) and `$0BAD` (landing terrain), deferring both until `TARGET_ADJ` resolves (`A` or `B`). C collapsed `$0F` immediately inside `world_try_move_internal()`. | `c_src/player_world.c` & `c_src/game_turn.c`: defer crumble collapse & landing terrain when entering same-room auto-target lock-on, executing `$0B9B -> $0BAD -> $0BBF` via `run_deferred_move_post_turn()` on `A`/`B`. Regression: `9o` (`dp_auto_crumble_*`). |

---

## 4. Portable C99 AI (`c_src/cn_ai.{h,c}`) & Native 64-Game Matrix

### Architecture (`c_src/cn_ai.h`, `c_src/cn_ai.c`)

- **Strict Portable Contract:** Includes only standard C99 headers + `cn_core.h`. Zero GBDK headers, zero `GameModel` dereferences, zero mutable statics/globals. All state lives in caller-owned `CnAiState` (**106 bytes**, compile-time asserted `<= 128 B`).
- **Two-Level SM83-Friendly Pathfinding:**
  - **Level 1 (Room Graph BFS, <= 9 rooms):** Scans each room `1..room_count` sequentially into a single stack `CnRoomView` (183 B), building bitmasks for Exit Door, Stairs, Fairy Cage, Warps, quest items, upgrades, and killable monsters, then runs a 9-node BFS to select the optimal room exit edge (open corridor, secret wall, or warp).
  - **Level 2 (In-Room 8×10 BFS, <= 80 cells):** Compact bit-packed 10-byte goal/visited masks + 80-byte BFS queue, handling hazards, closed chests, monsters, secret-wall probing via `WORLD_WARN_SECRET_NEAR`, 1×1 `AIM_CURSOR` wall-avoidance BFS, and anti-oscillation visit counts.
- **Bank-Safe View Trampolines:** `cn_ai_choose_input(ai, g)` calls `cn_view_*()` directly on native/flat targets; `cn_ai_choose_input_ex(ai, g, &GB_AI_VIEW_OPS)` accepts optional Bank-0 trampolines so Bank 1 `cn_ai.o` safely invokes Bank 13 `cn_view_*()` on Game Boy without adding GBDK pragmas to `cn_ai.c`.

### Native C99 Matrix & Sanitizer Results (`c_src/tests/test_ai_player.c`)

64 cold-boot end-to-end games (`4 quests × 4 levels L1–L4 × 4 seeds [0x1991, 0x0105, 0x0421, 0x0777]`):

| Breakdown | Metric |
|---|---|
| **Overall Clear Rate** | **31 / 64 (48.4%)** (`28` Game Over, `5` step limit) |
| **By Level** | **L1: 15/16 (93.8%)**, **L2: 10/16 (62.5%)**, **L3: 3/16 (18.8%)**, **L4: 3/16 (18.8%)** |
| **By Quest** | **Q1: 8/16**, **Q2: 7/16**, **Q3: 9/16**, **Q4: 7/16** |
| **Throughput (GCC `-O2`)** | **26,696 decisions in 0.014–0.016 s (~1.67–1.91 million decisions/sec)** |
| **Determinism & Isolation** | 4/4 Q1–Q4 L1 exact replay hash + final RNG match; `memcmp` zero-mutation proof; interleaved 2-instance isolation matches solo; `98/98` checks PASS |
| **ASan + UBSan (`run_sanitizers.py`)** | **10/10 targets PASS** (zero memory errors, zero leaks, zero UB) |

---

## 5. Game Boy Cartridge Feasibility Proof (`make autoplay`)

To prove the portable C99 AI is genuinely viable on original 1989 Game Boy hardware (4.19 MHz Sharp SM83, 8 KB WRAM, 16 KB ROM banks) **without bloating the release or deterministic ROMs**, an optional `make autoplay` target builds `c_src/cave_noire_c_autoplay.gb` (`-DCN_ENABLE_AUTOPLAY=1`), compiling `cn_ai.c` into **ROM Bank 1** (`-Wf-bo1`) and linking a compact Bank-0 view dispatcher in `c_src/autoplay_gb.c` (toggled via `SELECT` in `main.c`).

### Measured ROM & WRAM Footprint (True End Across All Sections in `.map` / `.noi`)

| Region | Default Release (`cave_noire_c.gb`) | Autoplay Build (`cave_noire_c_autoplay.gb`) | Delta | Remaining Budget |
|---|---:|---:|---:|---:|
| **ROM Bank 0 (all sections: `_CODE` + `_HOME` + `_INITIALIZER` + `_GSINIT` + `_GSFINAL`)** | `0x0000..0x3D8B` (15,755 B) | `0x0000..0x3FA1` (16,289 B) | **+534 B** (Bank-0 dispatcher + `main.c` hook) | **95 B free** (to `0x4000`) |
| **ROM Bank 1 (`_CODE_1`)** | 132 B | 14,252 B (`cn_ai.o`: `_cn_ai_init=0x162F1`, `_cn_ai_choose_input_ex=0x16354`) | **+14,120 B** | **2,132 B free** (of 16,384 B) |
| **WRAM (`_DATA` + `_INITIALIZED`)** | `0xC0A0..0xCC78` (3,032 B) | `0xC0A0..0xCCE8` (3,144 B) | **+112 B** (`106 B` `CnAiState` + `6 B` telemetry) | **4,888 B free** for stack (to `0xE000`) |
| **AI Symbols in `.noi`** | **0** (and **0** in `cave_noire_c_deterministic.noi`) | **12** | +12 | Release & deterministic builds 100% unaffected |

### Live Headless PyBoy SM83 Execution & Measured Peak Stack Depth

Booting `c_src/cave_noire_c_autoplay.gb` from blank SRAM in headless PyBoy (zero external input injection — driven 100% by the on-cartridge SM83 AI in Bank 1), with unused WRAM (`0xCCF8..0xDF80`) watermarked with `0xA5` after crt0 initialization to measure exact peak stack depth:

- **Outcome:** **Autonomously cleared Quest 1 Level 1 (`run_outcome == 2`)** across Floors 1 & 2!
- **Total Game Boy Frames:** **1,480 frames (~24.8 seconds** at 59.73 Hz)
- **Dungeon Turns:** **33 turns**
- **On-GB AI Decisions:** **153 decisions** (menus + dungeon)
- **Measured On-GB Decision Latency (`sys_time` VBlank counter):**
  - **Mean:** **1.29 VBlanks / decision (~21.6 ms)**
  - **Peak:** **16 VBlanks (~268 ms)** during full multi-room floor scan (`ai_scan_floor_rooms` across all active rooms via Bank-0 -> Bank-13 trampolines)
- **Measured Peak SM83 Stack Usage (`0xA5` WRAM watermark):**
  - **Lowest touched stack address (`min_SP`):** **`0xDAA1`**
  - **Measured Peak Stack Depth (`0xE000 - 0xDAA1`):** **`1,375 B`** (covering `cn_ai_choose_input_ex` + `ai_scan_floor_rooms` + Bank 13 `cn_view_room` + 64 Hz Timer ISR frames)
  - **Untouched WRAM Safety Margin (`0xDAA1 - 0xCCE8`):** **`3,513 B`** (> 3.4 KB unused WRAM buffer between static data and deepest stack frame!)

**Conclusion:** Running Cave Noire's portable C99 AI natively on an actual 4.19 MHz Game Boy cartridge is **100% feasible**, fits cleanly in Bank 1 (`2,132 B` free) and Bank 0 (`95 B` free across all sections) with **3,513 B of measured stack safety margin**, runs comfortably in real time (~1.3 VBlanks/decision mean), and leaves both default release and deterministic ROMs completely untouched.
