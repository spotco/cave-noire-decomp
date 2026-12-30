# Cave Noire C Port — Parity Roadmap & Plans (`docs/PLANS.md`)

**Last Updated:** 2026-12-29  
**Branch:** `master` (`spotco/cave-noire-decomp`)  
**Verified Baseline Commit:** `5c53f81` (32/32 full regression gate PASS, 0 failures, 0 skips, 0 XFAILs)

This document tracks completed progress, currently paused in-progress work, and planned next steps on the road to **full frame-to-frame audiovisual parity** with the unmodified English Game Boy ROM (`src/game.gb`, MD5 `9cf7725b41ee950f58c33e060718c2cf`) while preserving the portable C99 `cn_core` boundary and bit-identical EN/JP ASM references (`cd src && make verify`).

---

## 1. Current Progress — Completed & Reviewed Milestones (7 of 9 Parity Items Done)

All 7 completed milestones below were implemented sequentially, audited independently via adversarial static + live PyBoy probes, verified across all 3 GBDK-2020 ROM builds (`cave_noire_c.gb`, `cave_noire_c_deterministic.gb`, `cave_noire_c_autoplay.gb`), and validated by the full **32-suite regression gate** (`python tools/run_tests.py`):

| # | Milestone | Commit | Verified Status & Key Evidence |
|---|---|---|---|
| **P1** | **Frame-Stream Harness + Combat Animations, Damage Numbers & Combat Audio** | `0287dff` | **DONE** — Built reusable `tools/frame_stream.py` comparator & live interactive frame streaming in `tools/play_paired.py`; expanded MBC5 to 32 banks (`-Wm-yo32`); ported Bank 16 (`c_src/anim_gb.c`) player melee slash, crit double-slash (`$2A/$28` attr `0x30`, double hit SFX), floating damage digits (`0`/single/multi-digit/poison), monster counterattack 24-tick windup (`0x3B`), low-HP warning chimes (`0x6F`/`0x6E`/`0x57`), and 64-tick pre-Game-Over collapse (`$64/$66`, `0x3C`) + 24-VBlank white fade (`0x25`). Verified `0 px` across `V6-1..V6-10` + 3 negative controls (`V6-NC1..NC3`) and `audio_parity` A3. |
| **P2** | **Spell & Item Animations + Fairy Rescue Orbits** | `5d74ac7` | **DONE** — Ported Bank 17 (`c_src/anim_items_gb.c`) animations for `Fire` (`$03`), `Faigaa` (`$0E`), `Change` (`$13`), `Flight` (`$0C`, incl. Crumble/Hole/Lava handoffs), `Boulder` (`$05`, 32-tick `SCY/SCX` shake), `Lamplit` (`$0D`, 104-cell spiral), `Cloak` (`$0A`, 24t pause + 64f morph), `Stairs` (`$04`), `$5F96` monster light/dark death spirals (`fx=1`/`fx=2`), and Fairy Rescue (`$14` Key on `$22` Cage) for both `121f` (R/L/U) and `151f` / 450° (`DOWN` ending `FACING_RIGHT`) orbits + dark-room octagon fog reveal. Verified `0 px` across `V7` (27/27) + 4 negative controls (`V7-NC1..NC4`). |
| **P3** | **Screen Transitions, Floor Banners, Hazard Cutscenes & Stat Popup UI** | `36579f1` | **DONE** — Ported Bank 18 (`c_src/anim_trans_gb.c`) B1F & Stairs `"B NF"` floor-entry banners (`0x4E`, Av0 `0x3F`, Av1 `0x53`, incl. 2-digit `B10F`), Room-to-Room & Warp (`$20`, incl. blocked Warp `0x4A`) 30 Hz white fades, non-lethal & lethal Hole fall (`0x42`/`0x5C`, aligning `player_world.c`/`game_turn.c` to ASM's Floor `N+1` descent before 4 HP damage), Crumble collapse under waiting player (`0x41`), Lava burn (`0x49`), Game Over -> Guild `C=6` white fade, Stat Popup 1-pt/16f incremental roll-up/down (`0x63`/`0x64`/`0x65`/`0x5A`, 0-delta silence), and Antidote ~64f poison cure countdown. Added permanent Cross-Bank ROM Reference Audit (`V8-0`). Verified `0 px` across `V8` (39/39) + 4 negative controls (`V8-NC1..NC4`) and 7 new P3 audio checks in A3. |
| **P8** | **Live `$C03D` BGM Fade Transitions** | `97da81d` (+ `09b15e3`) | **DONE** — Exhaustively audited all **10/10** ASM `$C03D` fade call sites across `bank_000.asm` & `bank_001.asm`; wired `gb_sound_fade_out()` into Title `START` (`$04`), Game Over dismiss (`$04`), Stairs Lit↔Dark switch (`$28`), Lethal Hole (`$28`), Fairy Rescue pre/post (`$20`/`$10`), bonus Orb Scan dismiss (`$10`, `TRANS_ANIM_ORB_DISMISS`), plus P6 Certificate `NO` (`$18`), Ending Walk-Down (`$30`), and Staff Roll (`$23`). Fixed pre-existing SM83 torn 16-bit `sys_time` read race via atomic `VBL_NOW8()`. Verified live mid-fade RMS attenuation & silence frames in `audio_parity` `A6-1..A6-8` + disposable-ROM negative control `A6-NC`. |
| **P5** | **Quest Clear Sky Fly-In & Q1 Monster Trophy Parade** | `dc6e9ce` | **DONE** — Ported Bank 19 (`c_src/anim_clear_gb.c`) Exit Door ascent (`0x66`), sky fly-in (`$C009=1..3`), Q1–Q4 tallies (`0x60`/`0x5F`/`0x61`/`0x6C`), Bank 2 25f PCM onset alignment, banner (`0x4D`), Q1 LY=LYC scanline mask ISR, 8-VBlank `$9700` portrait streaming, exact `$1664`/`$16A9` DAA math, and deterministic-vs-release `$16B2` LCG RNG parity. **Removed the `4,352 px` Q1 trophy-box mask completely** — all 4 quests (Q1–Q4) now verify **`0/23,040 px` full-screen** (`V9` 10/10 + 3 negative controls `V9-NC1..NC3`). |
| **P6** | **Result Certificates, L6/L10 Crest Shrine, Good/Master Endings & Live Mode 10** | `09b15e3` | **DONE** — Ported Bank 20 (`c_src/anim_ending_gb.c`) Result/Continue Certificate (`$C009=5..6`, `YES -> Guild` / `NO -> $C03D=$18 -> Konami`), L6/L10 Crest Presentation & Crest Shrine (`$C009=7`, `0x62`, shimmer flash), All-4 L6 Good Ending & All-4 L10 Master Ending (`$C008=11`, both avatars, `0x24`/`0x23`/`0x27..0x2B`/`0x22`/`0x18`), Staff Roll (`0/23,040 px` across 5 checkpoints), and **LIVE 60 Hz BG Tile Animation Mode 10 (`$2201`, `$9320`/`$9330`)** promoted to `FRAME-LOCKED-CADENCE`. Verified `V10` (10/10) + 3 negative controls (`V10-NC1..NC3`) and `A6-7`/`A6-8`. |
| **P4** | **Konami Boot Logo, Title Intro Crawl & Attract Mode** | `5c53f81` | **DONE** — Ported Bank 21 (`c_src/anim_intro_gb.c`) Konami boot logo scroll (`WY=$20->$D0`, `351/351f 0px`), Title logo intro crawl (dark fog `$5F` shimmer, Gargoyle, `0x2E` accent at exact `f=390`, 90f 4-corner spiral reveal using off-screen Window VRAM `$9C00` at 0 B WRAM, `578/578f 0px`), exact `257f` `0x19` BGM / `385f` Attract trigger, all 4 Attract-Mode poem slides (`12/12` `0/23,040 px` + Konami loop), global `START`-skip (`$02D9–$02FE`) across all phases, and all 4 `$06B2` return-to-Konami paths (Cold boot, Pause Retire, Attract loop, P6 Cert `NO` & Ending Card). Verified `V11` (12/12) + 3 negative controls (`V11-NC1..NC3`) and `A6-9a`/`A6-9b`. |

### Verified Baseline Metrics at `5c53f81`
- **Full Regression Gate (`python tools/run_tests.py`):** `32/32` suites PASS (`0` failed, `0` skipped, `0` XFAILs).
- **Visual Parity (`tools/verify_visual_parity.py`):** `196/196` PASS across 11 scenarios (`V1–V11`), `0` illegal cross-bank ROM calls across Banks 14–21 (`V8-0`).
- **Audio Parity (`tools/verify_audio_parity.py`):** `76/76` PASS across 6 scenarios (`A1–A6`), all 10/10 `$C03D` fade sites live-verified.
- **Curated Replays (`tools/verify_curated_replays.py`):** `53/53` PASS (`21/21` fixtures live `ASM_DET == GB_C_DET`, strict ROM identity).
- **Portable Core & ASM Oracle:** `src/` 100% untouched (EN/JP bit-identical); `cn_core` pure C99 & synchronous (`_g_model_layout` v9, `sizeof(GameModel)=2018 B` SM83); `10/10` ASan+UBSan sanitizers & `120,000`-action fuzz PASS.
- **GBDK-2020 Resource Budget (`5c53f81`, `-Wm-yo32` 512 KB MBC5, 0 SDCC warnings):**
  - **ROM Bank 0 free:** `1,095 B` (release `0x3BB9`), `1,171 B` (deterministic `0x3B6D`), `521 B` (autoplay `0x3DF7`).
  - **Animation/Cutscene Banks:** Bank 16 (`anim_gb.o`, `12.9 KB`), Bank 17 (`anim_items_gb.o`, `14.4 KB`), Bank 18 (`anim_trans_gb.o`, `11.7 KB`), Bank 19 (`anim_clear_gb.o`, `8.7 KB`), Bank 20 (`anim_ending_gb.o`, `4.0 KB`), Bank 21 (`anim_intro_gb.o`, `2.3 KB`); Banks 22–31 unused.
  - **WRAM free:** `4,243 B` (release), `3,583 B` (det), `4,131 B` (autoplay, live peak stack `1,380 B`).

---

## 2. In Progress (Paused) — P7: Final Cutscene Audio Parity Sweep

**Status:** Paused mid-implementation (local WIP stashed; see local untracked resume note under `temp/`).

### What the ROM-Wide Audio Sweep Already Identified (Stashed WIP)
Auditing every `Call_000_00d9` / `Jump_000_00d9` call site across `src/bank_000.asm` and `src/bank_001.asm` surfaced 4 remaining subtle SFX discrepancies (fixes drafted in stashed WIP):
1. **Melee kill `$5F96` light/dark death effects (`c_src/anim_gb.c`):** Fire kills played `0x55` (`SND_SFX_LAMPLIT`) / `0x56` (`SND_SFX_DARKEN`), whereas melee kills omitted the SFX (`Bank 1 $5AD3/$5ADE`).
2. **Crumble floor step vs. walk-off SFX (`c_src/sound_gb.c`):** Stepping onto `$1F` crumble cracking to `$0F` should play `0x45` (`Bank 1 $6937`), and walking off `$0F` collapsing it to `$0E` behind the player should play `0x41` (`Bank 0 $0CF3`).
3. **Pickup popup SFX for `HP-Up ($12)` & `Luck ($06)` (`c_src/sound_gb.c`):** Opening `POPUP_PICKUP_ITEM` plays `0x36` (`Bank 1 $5071–$509F`), while `0x65`/`0x5A` play subsequently on `POPUP_STAT` roll-up (`Bank 1 $5DF6`).
4. **Explore-mode poison low-HP warning chimes (`c_src/sound_gb.c`):** Non-combat poison ticks in `EXPLORE` dropping HP to `1..3` trigger `0x57`/`0x6E`/`0x6F` (`Bank 0 $0B46 -> $3734 -> Bank 1 $5BC5`).
5. **Minor P4 hygiene (`c_src/anim_intro_gb.c`):** Clear `g_intro_anim.spiral_pend = 0u;` inside `intro_load_settled_title()`.

### Remaining Work to Complete P7
1. Finish and verify the new P7 audio sweep scenario (`A7` / extended `A3`/`A6`) in `tools/verify_audio_parity.py` covering full **APU-timeline + waveform-envelope parity** for:
   - Cutscene BGM & fanfares: `0x1D` (Fairy Rescue), `0x24` (All-4 L6 Cert), `0x23` (All-4 L10 Cert), `0x27..0x2B` (L6–L10 sky fanfares), `0x22` (Ending Staff Roll), `0x18` (Ending Fin).
   - Cutscene & sweep SFX: `0x57` (HP=1), `0x6E` (HP=2), `0x6F` (HP=3), `0x62` (Crest Shrine), `0x67` (Fairy vanish), `0x56` (darken death), `0x45`/`0x41` (crumble), plus P7 negative controls proving swapped/muted cutscene tracks or SFX fail loudly.
2. Update `docs/AUDIO_PARITY_INVENTORY.md` (zero remaining unported cutscene audio exceptions; only intentional clean `NR32=0x00` post-PCM mute documented) and `docs/TESTING.md`.
3. Rebuild all 3 ROMs (`make`, `make deterministic`, `make autoplay`, 0 warnings, `V8-0` 0 illegal cross-bank refs), refresh `fixtures/replays/` (`python tools/curate_replays.py --refresh-fixtures`), run full `python tools/run_tests.py`, pass independent Reviewer audit, and commit.

---

## 3. Planned Next Steps

### Step 9 — P9: Remaining Mixed Asset Blobs *(Not Started)*
- Dissect and humanize remaining raw binary asset blobs documented in `docs/ASSET_HUMANIZATION.md` where deterministic round-trip is feasible:
  1. **Bank 4 / 5 / 6 mixed command-stream + RLE tilemap + baked screen tilesets** (`bank4_screen_gfx.bin`, `bank5_screen_gfx.bin`, `bank6_screen_gfx_1/2.bin`) — declarative JSON/tilemap + extract-on-demand PNG layers, explicitly preserving/bounding:
     - EN Bank 5 `$6534` Pause Menu tilemap RLE overrun quirk (`1,126 B` crossing into `bank5_tail.bin`, decompressing `1,722 B` vs JP's clean `576 B`).
     - Non-16-byte-aligned EN RLE tilesets: Bank 3 `$7568` (`844 B`, `mod 16 = 12`), Bank 6 `$701A` (`2,047 B`, `mod 16 = 15`, `$97FF = 0x8F`), and Bank 6 `$7D1B` (`879 B`, `mod 16 = 15`, Avatar 0 Game Over `$936F` quirk).
  2. **Bank 6 `$7C43` Quest Confirmation scroll sentence tiles** (`Q1=$7CD8`, `Q2=$7C4D`, `Q3=$7C6A`, `Q4=$7CA1`) — structured tilemap layout + editable baked-tile PNGs.
  3. **Bank 3 mixed OAM template blobs** (`bank3_oam_templates_1.bin` `$6C69–$6DD0` 360 B, `bank3_oam_templates_2.bin` `$6FE5–$70D3` 239 B, `bank3_tilemap_row_9922.bin` 36 B) — structured JSON OAM/metasprite tables with deterministic binary round-trip.
- **Acceptance Criteria:** 0 default ROM drift, 0 committed PNGs, strict negative controls inside `tools/verify_gfx_assets.py`, updated `docs/ASSET_HUMANIZATION.md`, full 32-suite gate PASS, independent Reviewer audit.

### Step 10 — Final Full-Gate Verification & Release Audit *(Not Started)*
- Run full `python tools/run_tests.py` (all mandatory suites, 0 failures, 0 skips, 0 XFAILs).
- Run extended sweeps:
  - `python tools/verify_dual_parity.py --sweep 8`
  - `python tools/verify_curated_replays.py --extended --strict-identity`
- Verify bit-identical `cd src && make verify` (EN & JP), final ROM/WRAM budgets across all 3 GBDK builds, and complete doc/inventory consistency (`VISUAL_PARITY_INVENTORY.md`, `AUDIO_PARITY_INVENTORY.md`, `STATE_PARITY_INVENTORY.md`, `PARITY_MODE.md`, `ASSET_HUMANIZATION.md`, `TESTING.md`).

### Downstream — Step 5: Library Packaging & Expanded Frontends *(Ready After P1–P9)*
- Package the portable core (`cn_core`, `cn_data`, `cn_native_backend`, optional `cn_ai`) with CMake/Meson static library build + CI matrix, WASM/Emscripten web target, and desktop SDL/native graphical frontend consuming the existing `cn_core.h` contract (unchanged throughout P1–P8).
