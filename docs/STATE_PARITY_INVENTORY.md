# Cave Noire — Gameplay-State Parity Inventory (`docs/STATE_PARITY_INVENTORY.md`)

This document inventories gameplay-relevant state across the original Game Boy ASM disassembly (`src/bank_000.asm`–`src/bank_007.asm`) and the portable C99 port (`c_src/game_model.h`, introspected via compile-time `_g_model_layout` v9 — 116 fields, `sizeof(GameModel) = 2,018 B` SM83 — with zero hardcoded offsets).

Each entry records its **ASM source**, **C source**, **semantic mapping**, **comparison boundary**, and honest classification:
- **COMPARED** — Actively compared at every applicable action boundary in paired dual parity (`tools/paired_session.py`, `tools/diff_engine.py`, `tools/verify_paired_play.py`, `tools/verify_dual_parity.py`).
- **INTENTIONALLY NON-COMPARABLE** — Hardware-internal, timing-dependent, or representation-divergent state whose semantic effects are covered via other mapped fields/behaviors, with explicit justification.
- **UNRESOLVED / PARTIAL** — State whose mapping or comparison across all edge cases is not yet complete; never represented as full-state proof.

---

## 1. Core Flow, Scene, Quest & Player Stats

| Field / Concept | ASM Source | C Source (`GameModel`) | Semantic Mapping & Normalization | Comparison Boundary | Status |
|---|---|---|---|---|---|
| Outer scene & substate | `$C008`, `$C009`, `$C100`, `$C125`, `hp==0` | `scene`, `combat.substate`, `combat.popup_kind`, `dungeon.run_outcome` | Normalized semantic scene/phase (`TITLE`, `GUILD`, `GUILD_STATS_P1/P2`, `CONFIG_*`, `QUEST_SELECT`, `LEVEL_SELECT`, `QUEST_CONFIRM`, `CHARACTER_SHEET`, `ITEM_LOADOUT`, `EXPLORE`, `TARGET_ADJ`, `ITEM_MENU`, `ITEM_SLOT`, `AIM_CURSOR`, `ADJ_ITEM`, `POPUP_*`, `PAUSE_*`, `GAME_OVER`, `CLEARED`) | Every menu & dungeon boundary | **COMPARED** |
| 16-bit PRNG state & call stream | `$C011–$C012` + `$0456/$04A9` PyBoy hooks | `rng_state` + `_g_det_rng_log` v2 (Bank 0 `det_rng.c`) | Exact 16-bit LCG state + ordered `(site_id, bound, pre_state, post_state, result)` | Every menu & dungeon boundary (deterministic builds; non-comparable with unmodified `src/game.gb` across multi-frame idle ticks) | **COMPARED** |
| Player profile (avatar, name) | `$C127`, `$C138–$C13F` (8 B charmap, `$3A`=space) | `profile.avatar`, `profile.name[8]` | Exact bytes | `CONFIG_AVATAR`, `CONFIG_NAME`, `QUEST_SELECT`, `CHARACTER_SHEET`, SRAM | **COMPARED** |
| Profile name cursor length | `$C53C` | `profile.name_len` | `0..8` during `CONFIG_NAME` (verified in `step3_4_5f_persistence`, not directly compared mid-dungeon) | `CONFIG_NAME` (partial: `name[8]` + grid cursor compared in paired play) | **PARTIAL** |
| Quest type, level, target, progress, complete | `$C101`, `$C102`, `$C16A–$C170`, `$C128`, `$C103` | `quest.quest_type/level/target`, `dungeon.quest_progress/complete` | ASM BCD counters decoded to binary; `$C103 >= 2` ↔ `quest_complete == 1` | `QUEST_CONFIRM` + every dungeon boundary | **COMPARED** |
| Selected & unlocked quest levels | `$C160–$C163` (unlocked, `0x0B`=Master Clear), `$C165–$C168` (selected) | `quest.unlocked_level[4]`, `quest.selected_level[4]` | Selected level compared on `LEVEL_SELECT`; unlocked levels verified via 512/512 SRAM `$A002–$A005` | `LEVEL_SELECT` + every SRAM boundary | **COMPARED** |
| Player HP, MaxHP, Base/Eff ATK, Base/Eff DEF, Lucky | `$C120–$C124`, `$C129–$C12A` (BCD) | `stats.{hp,max_hp,attack,defense,lucky}`, computed eff ATK/DEF | ASM BCD decoded to binary | `CHARACTER_SHEET` + every dungeon boundary | **COMPARED** |
| Player position, active room, facing | `$C500`, `$C503`, `$C504`, `$C510` | `dungeon.{active_room,player_row,player_col,player_facing}` | Exact integers | Every dungeon boundary | **COMPARED** |
| Target / aim cursor | `$C521`, `$C522`, `$C524` | `combat.{target_kind,target_slot,cursor_row,cursor_col}` | `MONSTER` slot normalized (`$C524 - 2`); `CHEST`/`NONE` slot normalized to `0` because ASM `$35FA` puts first-free slot in `$C524` and opens by `(row, col)` | Every dungeon boundary | **COMPARED** |
| Status effects (poison, buff, mercy) | `$C131` (poison), `$C14B` (buff), `$C14C` (turns), `$C25F` (mercy) | `combat.{poison_turns,active_buff,buff_turns,room_entry_mercy}` | Exact integers | Every dungeon boundary | **COMPARED** |
| Menu cursors (Guild, Config, Name, Map, Confirm, Item, Pause) | `$C02B` (Guild/Config/Name/Map/ItemAction/Pause), `$C031` (Confirm/ItemSlot) | `ui.{guild_cursor,config_option,config_confirm,name_grid_row/col,map_row/col,confirm_cursor}`, `combat.{item_menu_action,item_menu_cursor}` | Exact semantic normalization (Config confirm `4/5` ↔ `config_confirm=1/2`; Confirm OK/NO is `$C031` in ASM, not `$C02B`) | Corresponding active menu/sub-menu boundary | **COMPARED** |

---

## 2. Floor Metadata & Inactive Rooms (All Rooms `1..room_count`)

| Field / Concept | ASM Source | C Source (`GameModel`) | Semantic Mapping & Normalization | Comparison Boundary | Status |
|---|---|---|---|---|---|
| Floor depth, max floor, theme, tiers, transform, dark flag | `$C104` (BCD), `$C114` (BCD), `$C107`, `$C105`, `$C106`, `$C200`, `$C116` | `current_floor`, `dungeon.{max_floor,theme_id,spawn_tier,layout_tier,floor_transform,is_dark_floor}` | ASM BCD decoded to binary for `floor` and `max_floor` | Every dungeon boundary (`floor_meta` + `quest`) | **COMPARED** |
| Special room assignments | `$C421` (`room_count`), `$C422–$C428` (`start`, `stairs`, `exit`, `key`, `fairy`, `warp_a`, `warp_b`) | `dungeon.{room_count,start_room,stairs_room,exit_room,key_room,fairy_room,warp_a_room,warp_b_room}` | Exact integers (`0xFF` = absent) | Every dungeon boundary (`floor_meta`) | **COMPARED** |
| 8×8 floor room-placement grid | `$C4C0–$C4FF` (64 B) | `dungeon.floor_grid[64]` | Exact 64 bytes | Every dungeon boundary (`floor_meta`) | **COMPARED** |
| Visited rooms map | Per-room header `+$12` (`read_u16_le($206B + 2*rid) + $12`, nonzero = visited; `Call_000_313a`) | `dungeon.visited_rooms` (bit `rid - 1`) | Packed into bitmask `sum(1 << (rid-1))` over `1..room_count` | Every dungeon boundary (`floor_meta`) | **COMPARED** |
| BGM mute toggle | `$C112` (Bank 1 `$65CC`) | `ui.bgm_muted` | `0` = ON, `1` = OFF | Every dungeon boundary (`floor_meta`) | **COMPARED** |
| **All room headers (active + inactive rooms `1..room_count`)** | Room header `+$01` (`template_id`), `+$02` (`flip_flags`), `+$03` (`all_exits`), `+$0D` (`open_exits`), `+$0E` (`grid_row<<3\|grid_col`), `+$18..$1F` (`secret_cursor`) | `dungeon.rooms[0..room_count-1]` | Exact per-room metadata across ALL rooms on floor | Every dungeon boundary (`all_rooms`) | **COMPARED** |
| **All room 8×10 tiles (active + inactive rooms)** | `$C800+` (`read_u16_le($2047 + 2*rid)`, stride 32) resolved via 128-byte `$D500–$D57F` | `dungeon.rooms[0..room_count-1].tiles[8][10]` resolved via 128-byte `dungeon.overlay_item[128]` | Raw terrain byte or normalized `"OV:0xXX"` item/chest byte across ALL rooms | Every dungeon boundary (`all_rooms`) | **COMPARED** |
| **All room 8×10 darkness fog masks (active + inactive rooms)** | `$C460+` bitfield (`_asm_dark_bit`) | `dungeon.rooms[0..room_count-1].dark_rows[8]` | 8 × 10-bit row masks across ALL rooms | Every dungeon boundary (`all_rooms`) | **COMPARED** |
| Per-room monster size budget | Room header `+$11` (Bank 1 `$4AE1`, `$4B2C`) | `combat.room_monster_budget[0..room_count-1]` | Exact sum of monster size weights (<=20) per room | Every dungeon boundary (`all_rooms`) | **COMPARED** |
| Room corridor join coordinates (`corridor_pos[4]`) | Derived during floor gen / implicit in room borders | `dungeon.rooms[].corridor_pos[4]` | Reflected directly in `open_exits` and actual border `tiles[8][10]` | Indirect via `all_rooms.tiles` | **INTENTIONALLY NON-COMPARABLE** (generator scratch; observable outcome in `tiles`) |

---

## 3. Hidden / Internal Dungeon & Combat State

| Field / Concept | ASM Source | C Source (`GameModel`) | Semantic Mapping & Normalization | Comparison Boundary | Status |
|---|---|---|---|---|---|
| Depleting weighted floor/chest item pool (32 B) | `$C190–$C1AF` | `dungeon.item_pool[32]` | Exact 32-byte weight array | Every dungeon boundary (`hidden_state`) | **COMPARED** |
| Fairy Cage preserved under-tile | `$C266` (cleared by `$22C6`, written by `$2A0C` when cage placed) | `combat.fairy_cage_under_tile` | Exact tile ID (`0x00` when no cage placed on floor; `$09`/`$10` when cage placed) | Every dungeon boundary (`hidden_state`) | **COMPARED** |
| Monster spawn counter (every-8th-drop counter) | `$C18E` (Bank 1 `$4A7B`, `$75BB`, `$75D5`) | `combat.monster_spawn_counter` | Exact uint8 | Every dungeon boundary (`hidden_state`) | **COMPARED** |
| Change scroll (`$13`) replacement class pair | `$C264`, `$C265` (Bank 1 `$4D72`, `$570F`) | `combat.replace_class_a`, `combat.replace_class_b` | Exact class IDs | Every dungeon boundary (`hidden_state`) | **COMPARED** |
| Per-room monster encounter spawn bucket | `$C449–$C451` (Bank 0 `$2308`) | `combat.room_spawn_bucket[0..room_count-1]` | Exact bucket indices (`0..7`, `5` for tier-5 room) | Every dungeon boundary (`hidden_state`) | **COMPARED** |
| Last Orb Scan (`$07`) floor-scan hint code | `$C268` (Bank 0 `$330D`, Bank 1 `$55D7`) | `combat.last_orb_scan_result` | Exact hint code (`0..3`) | Every dungeon boundary (`hidden_state`) | **COMPARED** |
| Equipment & temporary ATK/DEF bonuses | `$C12D` (sword), `$C12E` (temp ATK), `$C12F` (shield), `$C130` (temp DEF) (BCD) | `combat.{sword_bonus,temp_atk_bonus,shield_bonus,temp_def_bonus}` | ASM BCD decoded to binary | Every dungeon boundary (`hidden_state`) | **COMPARED** |
| Stat Popup reaction kind | `$C51B` (`0=Heal`, `1=MaxHP`, `2=Atk/Sword`, `3=Def/Shield`, `4=Luck`, `5=Antidote`, `6=Heal-B`) | `combat.stat_popup_kind` (`_g_model_layout` v9) | Exact integer (`0..6`) driving `Call_000_1066` 6-sprite portrait reaction | Indirect / visual (`0/23,040 px` across all 7 kinds `0..6` in `verify_visual_parity.py` V3; `$C51B` not read directly by state diff) | **INTENTIONALLY NON-COMPARABLE** (verified indirectly via visual parity + layout v9) |
| Transient turn/UI/event scratch (`turn_count`, `last_world_event`, `warning_flags`, `last_damage`, `last_combat_actor`, `pending_pickup_id`, `pending_item_id`, `auto_target_pending`, `view_dirty`, `frame_ticks`, `crack_tap_*`) | Transient per-frame scratch (`$C126`, `$C514`, `$C516`, `$C532`, `$C00B`) or C-only frontend signals | `dungeon.{turn_count,last_world_event,warning_flags,view_dirty,crack_tap_*}`, `combat.{last_damage,last_combat_actor,pending_*,auto_target_pending}` | `auto_target_pending` reflected in ASM `$C125` (`6` vs `7`); `warning_flags` verified visually via overhead OAM (`?`/`!!`); `last_damage` reflected in HP deltas; `turn_count` / `view_dirty` are C-only | Indirect / visual / HP delta | **INTENTIONALLY NON-COMPARABLE** |

---

## 4. Inventory & Floor Overlays (64-vs-128 Capacity Investigation)

| Field / Concept | ASM Source | C Source (`GameModel`) | Semantic Mapping & Normalization | Comparison Boundary | Status |
|---|---|---|---|---|---|
| 8-slot player inventory | `$C140–$C147` | `inventory[8]` | Exact 8 item IDs (`0` = empty; preserves uncompacted holes until next Item Menu open/pickup) | `ITEM_LOADOUT` + every dungeon boundary | **COMPARED** |
| Floor overlay items (`$D500–$D57F`, **128 slots `0..127`**) | `$D500–$D57F` (`Call_000_22c6` clears 128 B; `Call_001_4f0e` scans `b=$80` slots `0..127`) | `dungeon.overlay_item[128]` (`DUNGEON_MAX_OVERLAYS = 128u`, slots `0..127`) | Normalized per room cell as `"OV:0xXX"` across ALL 128 slots in ALL rooms (no silent truncation at 64!) | Every dungeon boundary (`all_rooms.tiles`) | **COMPARED** |
| Floor overlay preserved under-tiles (`$D600–$D67F`, **128 slots `0..127`**) | `$D600–$D67F` (`Call_000_22c6` clears 128 B; `Call_001_4f30` saves overwritten terrain) | `dungeon.overlay_under_tile[128]` | Normalized per room overlay cell `(r, c) -> under_tile` across ALL rooms | Every dungeon boundary (`all_rooms.overlay_under_tiles`) | **COMPARED** |
| Raw overlay slot allocation indices & `overlay_count` | Free-slot index `0..127` in `$D500` | `dungeon.overlay_count` (high-water helper) | Behaviorally verified at boundary 64 and boundary 128 (`verify_paired_play.py` `PP6f`); cell-level semantic comparison uses normalized `"OV:0xXX"` + `under_tile` | `PP6f` + `all_rooms` | **COMPARED** (semantic + capacity boundary) |

### Demonstrated 64-vs-128 Overlay Capacity Investigation & Fix
- **Root Cause Found in ASM:** Auditing `src/bank_000.asm` (`$22D4–$22ED`) and `src/bank_001.asm` (`Call_001_4f0e_FindFirstZeroByte` `$4F0E–$4F1B`, `ld hl, $d500; ld b, $80`) proved ASM supports **128 full overlay slots (`0..127`, `$D500..$D57F` + `$D600..$D67F`)**. C previously had `DUNGEON_MAX_OVERLAYS = 64u` and skipped slot `0`, giving only **63 usable slots (`1..63`)** — AND `tools/test_harness.py` previously read only `64` bytes from `$D500` (which would have silently truncated ASM slots `64..127`).
- **Live Oracle Reproduction:** Filling 63 slots on both ROMs and dropping `inv[0]` Heal caused ASM to succeed into slot `63` (`$D53F = 0x01`, `inv[0] = 0x00`) while C rejected the drop (`inv[0] = 0x01`).
- **Resolution & Regression:** Raised `DUNGEON_MAX_OVERLAYS` to `128u` (slots `0..127`, matching ASM `$D500..$D57F` 1-to-1; `+128 B` WRAM, `sizeof(GameModel) = 2,017 B <= 4,096 B` budget), updated `tools/test_harness.py` to read all 128 bytes of `$D500..$D57F` and `$D600..$D67F`, and added mandatory regressions in `c_src/tests/test_combat_items_sram.c` (`9g`) and `tools/verify_paired_play.py` (`PP6f`: proves 64th drop succeeds into slot 63 on both AND 129th drop rejects identically on both).

---

## 5. Persistence (Cartridge SRAM `$A000–$A1FF`)

| Field / Concept | ASM Source | C Source | Semantic Mapping & Normalization | Comparison Boundary | Status |
|---|---|---|---|---|---|
| Full 512-byte SRAM save image (`$A000` magic, `$A001` avatar, `$A002–$A005` unlocked incl. `0x0B` Master Clear, `$A007–$A008` quest/level cursor, `$A010–$A01F` name nibbles, `$A01E–$A06D` 40×2-nibble BCD attempt/clear counters, remaining bytes) | MBC2 4-bit SRAM (`$A000–$A1FF`, upper nibble reads `0xF0`) | MBC5 8-bit SRAM (`$A000–$A1FF`, upper nibble `0x00`) | All **512/512 low nibbles (`byte & 0x0F`)** compared byte-for-byte | Boot, Guild return, Config save/erase, Level Select, Quest Confirm, Quest Clear, Game Over, **and every dungeon boundary** (`sram_low_nibbles`) | **COMPARED** |
| High nibbles (`byte & 0xF0`) of SRAM | MBC2 hardware forces `0xF0` | MBC5 stores `0x00` | Cartridge mapper hardware difference (verified interoperable bidirectionally in `step3_4_5f_persistence`) | — | **INTENTIONALLY NON-COMPARABLE** |

---

## 6. Monster Behavior State (All 36 Floor-Wide Slots `$C5C0–$C7FF`)

| Field / Concept | ASM Source (`$C5C0 + slot*16`) | C Source (`combat.monsters[slot]`, `_g_model_layout` v9) | Semantic Mapping & Normalization | Comparison Boundary | Status |
|---|---|---|---|---|---|
| Active presence, species, room, coordinates, current HP | `+$00` (`class_id`), `+$01` (`room_id`), `+$02` (`row`), `+$03` (`col`), `+$06` (`hp` BCD) | `class_id`, `room_id`, `row`, `col`, `hp` | Exact across all 36 slots (active & inactive rooms); ASM BCD `hp` decoded | Every dungeon boundary (`monsters`) | **COMPARED** |
| Combat stats & drop item | `+$07` (`attack` BCD), `+$08` (`combat_table`), `+$09` (`defense` BCD), `+$0A` (`drop_item`) | `attack`, `combat_table`, `defense`, `drop_item` | Exact across all 36 slots; ASM BCD `attack`/`defense` decoded | Every dungeon boundary (`monsters_extended`) | **COMPARED** |
| Animation blink mask & Mimic wake state | `+$05` (`anim_mask`), `+$0E` (`extra_state` initial HP BCD on Mimic `cls 25`) | `anim_mask`, `extra_state` | Exact `anim_mask`; for Mimic (`class_id == 25`), normalized `mimic_awake = (anim_mask != 0)` and `mimic_initial_hp` (`extra_state`) | Every dungeon boundary (`monsters_extended`) | **COMPARED** |
| Per-tick animation frame toggle (`anim_state`) | `+$04` (XOR'd in-place with `+$05` every 16 VBlank ticks in dungeon idle) | `anim_state` (C renders idle toggle via separate `g_monster_anim_tick` in `dungeon_view.c`) | Timing-dependent VBlank animation phase on non-Mimic monsters; Mimic wake transition (`6 -> 4` / `anim_mask 0 -> 1`) is covered via `mimic_awake` + `TARGET_ADJ` visual freeze regression | — | **INTENTIONALLY NON-COMPARABLE** |
| Internal AI direction/timer/flag packing (`+$0B..+$0F`) | `+$0B`, `+$0C`, `+$0D` (`flags`), `+$0E` (non-Mimic class scratch), `+$0F` (`ai_state` / class-specific counter/direction bits in `Jump_001_7899`) | `flags`, `ai_state` | ASM packs class-specific movement/charge/turn counters differently per class across `+$0B..+$0F` (still compared `GB_C <-> NATIVE_C` in `diff_engine.py`, and observable AI movement/combat outcomes across all 26 classes are compared in `step3_4_5d_monsters`, `step3_4_5g_stress_edges`, and `dual_parity`) | `GB_C <-> NATIVE_C` exact; `ASM <-> C` observable behavior | **UNRESOLVED / INTENTIONALLY NON-COMPARABLE** (per-class internal bit mapping not unified with ASM; behavioral parity verified via position/HP/RNG/visual outcomes) |

---

## 7. Post-`CLEARED` (`$C008=9, $C009=4`) ASM WRAM Scratch-Reuse Exception

When both ASM and C settle on the Quest Clear celebration screen (`CLEARED`, ASM `$C008=9, $C009=4`), ASM's celebration setup (`Bank1_6B95` / `Bank1_6F8B`) reuses specific dungeon WRAM scratch regions (verified empirically across Q1–Q4):
- **Q1 Monster:** ASM overwrites ONLY room 1 tilemap (`$C800`) and monster slot 0 (`$C5C0..$C5CF`, `Call_001_7016` trophy-parade monster stats). Rooms `2..room_count`, monster slots `1..35`, and `dark_rows` (`$C460+`) are untouched and remain compared.
- **Q2 Gold & Q3 Orb:** ASM overwrites NOTHING — `active_room_tiles`, `all_rooms`, `dark_rows`, and all 36 monster slots remain compared.
- **Q4 Fairy:** On a 0-kill clear (`$C16A == 0`), `Call_000_16b2` wraps 256 iterations × 2 bytes = exact 512 bytes (`$C800..$C9FF`), overwriting **Rooms 1–6** (`$2049..$2053`: `$C800..$C8FD` and `$C900..$C9FD`). Rooms `7..9` (`$CA00..$CAFD`), `dark_rows` (`$C460+`), and all 36 monster slots are untouched and remain compared.

Both `tools/diff_engine.py` (`compare_snapshots`) and `tools/paired_session.py` (`_compare_extended_dungeon_state`) scope their post-`CLEARED` skip strictly to those exact clobbered buffers (never skipping `dark_rows`, never skipping Q2/Q3 tiles or monsters, never skipping Q4 rooms `7..9`, and never skipping Q1 rooms `2..N` or monster slots `1..35`).

---

## 8. Honest Scope Summary (What Is NOT Claimed)

Even with the expanded state coverage above (`floor_meta`, `all_rooms` including inactive rooms and 128-slot overlays, `hidden_state`, `monsters_extended`, and `512/512` `sram_low_nibbles`), this is **not** a claim of exhaustive whole-WRAM or full-system equivalence:
- **Unmapped / Non-Compared Gameplay Internals:** Per-class ASM monster scratch bytes `+$0B..+$0F` (`ai_state`/telegraph/wander sub-counters on inactive/idle turns before they manifest as movement or attacks), `profile.name_len` (`$C53C`) outside `step3_4_5f_persistence`, and transient single-frame animation/cutscene sub-states.
- **Audio & Remaining Visuals:** Live audio is not yet compared in paired interactive mode (`audio_compared: false`, verified separately in `audio_parity` A1–A6); visual parity across all interactive screens, HUDs, themes, popups, Quest Clear (ALL 4 quests Q1–Q4 full-screen `0/23,040 px` including pre-settled sky fly-in & Q1 Monster Trophy Parade, zero trophy-box mask), Game Over, and live animation cadences is documented in `docs/VISUAL_PARITY_INVENTORY.md` (with P4 Title intro crawl, P6 Result Certificate, and P7 Master Clear ending explicitly `NOT-COMPARED`).
