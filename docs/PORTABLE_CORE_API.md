# Cave Noire Portable Core Contract (`cn_core.h` & `cn_data.h`)

Step 3.4.6 introduces a small, documented, platform-independent C99 contract for
consuming Cave Noire's verified gameplay logic from **Game Boy (GBDK-2020)**,
**desktop native C/C++**, **TI-84 CE**, or **browser/WASM** frontends without
reaching into mutable `GameModel` internals or duplicating ASM-matched
persistence timing.

---

## 1. Pre-3.4.6 Audit & Dependency Summary

Before refactoring, consumers had to include 7 internal headers, wire a 24-field
`GameTurnOps` dispatch table, and replicate 6 scene-transition persistence hooks:

- **Mutable global hooks removed:** `c_src/player_world.c` previously held two
  file-scope static globals (`g_gen_floor_hook`, `g_state_clear_hook`), making
  nested or interleaved calls non-reentrant. Both were replaced by explicit
  parameters (`-4 B` `_INITIALIZED` WRAM). All portable C99 core modules now
  hold **zero mutable static/global state**.
- **Persistence timing consolidated:** The 6 ASM-verified SRAM hooks previously
  in `c_src/main.c` (`$077E` Config Erase All, `$0F20` Name Entry save, `$0F68`
  Quest Select reload, `$0FA5` Level Select cursor save, `$0FCF` Quest Confirm
  attempt counter, `$0D75/$0FB7` Quest Clear counter & unlock) now live once
  inside `c_src/cn_core.c`, shared by GBDK and native consumers alike.
- **ROM data dependency surface:** Pure gameplay logic reads only **Bank 2**
  (16 KB: monster stats/drops/fx, combat tables, item pools, bonus nibbles,
  floor/dark/spawn/layout tables, corridor wall LUTs, Boulder LUTs) and
  **Bank 3** (16 KB: floor layouts, room templates, connector/feature/encounter
  tables) — **32 KB total**, with zero dependence on Banks 0–1 or 4–7.

---

## 2. Public Contract Surface

Include `c_src/cn_core.h` (which includes `c_src/cn_data.h` and `c_src/game_model.h`
enums/constants; both headers carry `extern "C"` guards for C++ / Emscripten):

### 2.1 Game Data (`cn_data.h` / `cn_data.c`)

- `cn_data_init_rom_buffer(data, rom_bytes, rom_size)` — contiguous EN or JP
  Cave Noire ROM image (`uint32_t rom_size >= 64 KB`, safe on 16-bit targets).
- `cn_data_init_banks(data, bank2, bank2_size, bank3, bank3_size)` — standalone
  32 KB Bank 2 + Bank 3 gameplay table pack (no GB ROM header/code/graphics).
- `cn_data_init_rom_source(data, src)` — zero-copy adapter over a banked
  `DungeonRomSource` (used by GBDK-2020).
- `cn_data_validate(data)` verifies Bank 2 `$6D4E` `$AAAA` sentinel, Bank 2
  pointer tables (`$6D4E`, `$725A`, `$615A` inside `$4000..$7FFF`), Bank 3
  `$4014..$401D` layout counts, and representative `$5EA2` monster records.
- Typed read-only accessors (`cn_data_get_monster_class`, `cn_data_get_combat_entry`,
  `cn_data_get_item_pool`, `cn_data_max_floor`, `cn_data_is_floor_dark`,
  `cn_data_quest_target`, `cn_data_read_u8`) clamp all banked reads strictly to
  Banks 2–3 `$4000..$7FFF`.
- **Lifetime:** Borrowed ROM/bank buffers must outlive `CnGameData` and any
  `CnGame` referencing it; do not relocate `CnGameData` by `memcpy` after init.

### 2.2 Instance Lifecycle & Input Timing (`cn_core.h` / `cn_core.c`)

- **Native / flat-memory consumers** link `cn_native_backend.c` and allocate a
  self-contained `CnNativeInstance` (`cn_native_init(&inst, &data, &save, seed, &events)`).
- **GBDK consumers** bind `CnGame` to `g_game` (`_g_game` remains intact for
  `_g_model_layout` v6 PyBoy inspection) via Bank 0 trampolines (`gb_core_init` /
  `gb_core_step`).
- `cn_game_step(g, pressed_input, events, out_res)` advances **one logical tick**
  (~60 Hz frame for menu blink and 48-tick Item Loadout reveals; turn-based in
  `SCENE_DUNGEON` with ASM Bank 0 `$3392` priority `R > L > U > D > A > B`).
  `pressed_input` is a bitmask of newly-pressed edge bits (`INPUT_*`).
- `SCENE_ITEM_LOADOUT → SCENE_DUNGEON_READY` immediately enters floor generation
  in the same step (falling back cleanly to `SCENE_GUILD` with
  `CN_ERR_FLOOR_GEN_FAILED` + `CN_EV_FLOOR_GEN_FAILED` on generator error).
- `cn_game_reset()`, `cn_game_shutdown()`, `cn_game_seed_rng()`,
  `cn_game_enter_dungeon_floor()`, and `cn_game_clear_view_dirty()` complete the
  lifecycle. Nested calls from inside an active `CnEventSink` callback are
  rejected with `CN_ERR_REENTRANT`.
- All step/store outputs use fixed-width `uint8_t`/`uint16_t` out-parameter
  structs (`sizeof(CnEvent) == 10 B`, `sizeof(CnStepResult) == 10 B`), avoiding
  enum/bool FFI drift and SDCC SM83 struct-by-value bank-trampoline hazards.

### 2.3 Read-Only State Views

- `cn_view_session`, `cn_view_player`, `cn_view_quest`, `cn_view_inventory`,
  `cn_view_ui`, `cn_view_dungeon`, `cn_view_room` (with resolved `overlay_items`
  and `cn_room_view_is_dark`), and `cn_view_monsters` (filtered by room, bounded
  by `max_count`).
- **Lifetime & Validity:** Every view is a self-contained value copy with zero
  borrowed pointers. Snapshots remain valid after subsequent `cn_game_step()` or
  `cn_game_shutdown()` calls. Uninitialized or out-of-range calls zero the
  output struct and return `CN_ERR_NOT_INITIALIZED` / `CN_ERR_OUT_OF_RANGE`.

### 2.4 Semantic Events, Ordering, Lifetime & Overflow Tradeoff

**Measured GB Tradeoff:** Embedding an internal event queue inside `GameModel`
would expand WRAM for every build and churn `_g_model_layout` v6. Instead,
`CnEventBuffer` is **caller-owned** (`CnEvent` = 10 bytes; GBDK allocates an
8-slot `80 B` static buffer in `main.c`, while native/web frontends can pass
32+ slots or a streaming `CnEventSink`).

- **Canonical Phase Order:** Events are emitted at step completion in fixed
  order: primary action → monster combat/poison (coalesced per turn) → floor
  descent → quest completion → terminal outcome + clear persistence → target /
  substate change → turn counter → scene change.
- **Lifetime:** Events append into `CnEventBuffer` and persist until the caller
  invokes `cn_event_buffer_clear()`.
- **Overflow & Delivery Failure (No Silent Critical Loss):**
  - `cn_event_buffer_push()` returns `CN_EV_STORED`, `CN_EV_EVICTED_NORMAL`
    (when a `CN_EV_PRIO_CRITICAL` event evicts the oldest `NORMAL` event while
    preserving chronological order), or `CN_EV_DROPPED`.
  - `CnStepResult` distinguishes `events_dropped` (any drop/eviction),
    `critical_events_lost` (a `CRITICAL` event could not fit because all slots
    held `CRITICAL` events), and `sink_error` (streaming `CnEventSink.emit`
    returned `false`). `status` returns `CN_ERR_EVENT_OVERFLOW` whenever
    `critical_events_lost != 0` or `sink_error != 0`.
  - On GBDK-2020, any installed `CnEventSink.emit` must live in Bank 0 or 13.

### 2.5 Explicit 512-Byte Persistence (`CnSaveStore` & Buffer API)

- **Zero-copy `CnSaveStore`:** `map_rw(ctx)` maps/reads the 512-byte Konami
  SRAM block (`SWITCH_RAM(0); ENABLE_RAM; return (uint8_t*)0xA000` on GBDK, or
  backing RAM/file/localStorage on native/web); `unmap_rw(dirty, ctx)` flushes
  (atomic temp-file + rename recommended on desktop) and returns `false` on I/O
  error. Model flags are committed only after `unmap_rw` succeeds.
- If `cn_game_init()` returns `CN_ERR_IO`, the instance remains initialized and
  playable in memory (unsaved) with `CN_EV_SAVE_FAILED` emitted.
- Standalone buffer APIs: `cn_game_save_to_buffer`, `cn_game_load_from_buffer`
  (validates header before mutating state; exits active dungeon cleanly to
  `SCENE_GUILD` on valid load), `cn_game_erase_save_buffer`,
  `cn_game_read_save_counters`, `cn_game_store_load_or_init`, and
  `cn_game_store_save_full`.

---

## 3. Measured GBDK-2020 ROM Bank & WRAM Costs (Before vs. After)

Measured directly from `c_src/cave_noire_c.map` (256 KB MBC5, 16 × 16 KB banks,
8 KB WRAM, `_g_model_layout` v6 `sizeof(GameModel) = 1,886 B` SM83 / `1,898 B`
host — **unchanged**):

| Region | Before (Step 3.4.5G) | After (Step 3.4.6) | Delta | Free / Ceiling |
| --- | ---: | ---: | ---: | ---: |
| Bank 0 (`_CODE` + `_HOME`) | `9,212 B` | `9,408 B` | `+196 B` | `6,976 B` free / `16,384 B` |
| Bank 8 (`dungeon_engine.o`) | `10,594 B` | `10,594 B` | `0 B` | `5,790 B` free |
| Bank 9 (`combat_monsters.o`) | `15,164 B` | `15,448 B` | `+284 B` | `936 B` free |
| Bank 10 (`items_sram.o`) | `14,490 B` | `14,774 B` | `+284 B` | `1,610 B` free |
| Bank 11 (`player_world.o`) | `9,806 B` | `10,151 B` | `+345 B` | `6,233 B` free |
| Bank 12 (`menu_logic` + `game_turn`) | `11,667 B` | `11,975 B` | `+308 B` | `4,409 B` free |
| Bank 13 (`cn_core.o`) | `0 B` | `15,221 B` | `+15,221 B` | `1,163 B` free |
| Bank 14 (`cn_data.o`) | `0 B` | `4,246 B` | `+4,246 B` | `12,138 B` free |
| Bank 15 (unused) | `0 B` | `0 B` | `0 B` | `16,384 B` free |
| WRAM (`_DATA` + `_INITIALIZED`) | `1,909 B` (`1,903 + 6`) | `2,029 B` (`2,027 + 2`) | `+120 B` (`-4 B` init) | `~6,163 B` free / `8,192 B` |

- `cn_data.o` was placed in Bank 14 (`-Wf-bo14`) and `cn_core.o` in Bank 13
  (`-Wf-bo13`) after initial measurement showed combining them exceeded 16 KB
  by 208 B.
- Removing legacy `sram_io_*` / `dungeon_view_*` Bank 0 wrappers recovered 521 B
  in Bank 0 (`+196 B` net vs. 3.4.5G).
- Zero linker warnings; minor pre-existing SDCC unreachable-code optimizer
  notices in `dungeon_common.h` / `combat_monsters.c` / `player_world.c` /
  `cn_core.c` (`+1` unreachable notice at `cn_core.c:191`).

---

## 4. Consumers: Headless Example & Minimal Alternate Frontend (Step 3.4.7)

- **Headless contract example:** [`c_src/examples/headless_consumer.c`](../c_src/examples/headless_consumer.c) — minimal non-interactive API demonstration using `#include "cn_core.h"` and `cn_data_init_banks()`.
- **Minimal alternate desktop frontend (Step 3.4.7):** [`c_src/frontend/cn_tui.c`](../c_src/frontend/cn_tui.c) — playable pure-C99 terminal frontend (`cd c_src && make frontend` → `c_src/build/cave_noire_tui`) with zero external libraries and zero `GameModel` internal access:
  - Interactive play: `./c_src/build/cave_noire_tui src/game.gb --banks-only --save cave_noire.ram`
  - Deterministic trace / parity replay: `--script - --trace-json` (verified 4-way against `ASM`, `GB_C`, and `NATIVE_C` in `tools/verify_c_step3_4_7.py`, plus live bidirectional `ASM ↔ TUI` `.ram` interop and ASan+UBSan).

**Remaining Limitations & Step 3.5 Notes:**
- Gameplay data still originates from Cave Noire's 32 KB Bank 2 + Bank 3 binary
  tables (EN and JP share identical gameplay tables; verified in
  `test_portable_contract.c` and `verify_c_step3_4_7.py`). Visual/audio frontends
  (Step 3.5) separately require Banks 1–6 graphics/charmap and Bank 7 sound /
  Bank 2 PCM.
- `game_model.h` enums (`SceneId`, `InputBits`, `ItemId`, `QuestKind`,
  `DungeonSubstate`, `PopupKind`, `WorldEvent`) remain part of the public
  header surface; frontends read state exclusively via `cn_view_*()` and
  `CnEvent` rather than mutating `CnNativeInstance.model_storage`.
- Existing documented gaps remain unchanged and visible: `DUNGEON_MAX_OVERLAYS = 64`
  (vs. ASM 128), deferred `START` pause (`$C125=$0F`), deferred Guild Stats
  Overlay (`Bank1_7812`), and Step 3.5 GBDK presentation/audio.
