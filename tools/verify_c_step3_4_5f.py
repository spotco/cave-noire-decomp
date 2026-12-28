#!/usr/bin/env python3
"""Step 3.4.5F Differential Verification: Persistence, SRAM Interop, Master Clear & Config/Name Menus.

Compares the untouched ASM oracle (`src/game.gb`, MBC2 4-bit nibble SRAM) and
compiled Game Boy C port (`c_src/cave_noire_c.gb`, MBC5 SRAM) across:

  F1. Blank SRAM initialization (`$0EF5`) — 512/512 low-nibble parity.
  F2. Config Submenu (`$67B0`: Opt 1 Exit, Opt 2 Rename + OK/NO prompt), Avatar
      Select (`$6231`: B no-op, Hinako), and Name Entry (`$6300`: 4x15 wrap,
      B at 0 no-op, backspace, slot-7 overwrite + 2-step slot-7 backspace,
      START no-op, END `$3B` save `$0F20` preserving progress & counters).
  F3. Config Option 3 (Erase All Data `$0EF5`) — wipes unlocked levels, Master
      Clear `0x0B`, and counters; END with blank name saves `$3A x 8` to SRAM
      while Quest Select (`$07EE`) fills default `"Pentaro "` in RAM only.
  F4. Quest Cursor (`$A007`/`$A008`), Master Clear (`0x0B`) loading (`$0F68`),
      Quest Select B no-op, Level Select early `$A007`/`$A008` persist (`$60F1`)
      before Confirm OK/NO, and Confirm OK attempt counter (`$0881`).
  F5. Quest Clear SRAM updates (`$0D75`/`$0D78` -> `$5D5C`/`$0FB7`):
      - L10 Master Clear -> `$A002 == 0x0B (11)`, `$A008 == 10`, clear counter +1
      - L1 under unlocked=1 -> `$A002 == 2`, `$A008 == 2`, clear counter +1
      - L1 under unlocked=5 -> `$A002 == 5` (no downgrade), `$A008 == 1`, clear +1
  F6. Bidirectional live `.ram` interoperability:
      - ASM -> C: raw MBC2 `.ram` (with `0xF0` upper nibbles, custom profile,
        Master Clear `0x0B`, cursor, counters) loaded cold into C, verified &
        advanced without clobbering `0x0B`.
      - C -> ASM: raw MBC5 `.ram` produced live by C loaded cold into untouched
        ASM, verified without triggering wipe, cursor/Master Clear/counters intact.

Zero mid-scenario RNG interventions; every PyBoy operation goes through
`RomSession`. All 512 SRAM bytes are compared on low nibbles (`b & 0x0F`) because
original `src/game.gb` uses MBC2 4-bit RAM (upper nibble reads back `0xF0`) while
C uses MBC5 8-bit RAM (upper nibble `0x00`).

Usage:
    python tools/verify_c_step3_4_5f.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_harness as th  # noqa: E402
import verify_c_step3_2 as s32  # noqa: E402

REPRO_CMD = "python tools/verify_c_step3_4_5f.py"

DEFAULT_NAME_PENTARO = bytes([0x0F, 0x1E, 0x27, 0x2D, 0x1A, 0x2B, 0x28, 0x3A])
BLANK_NAME = bytes([0x3A] * 8)


def sram_low_nibbles(session: th.RomSession, count: int = 512) -> tuple[int, ...]:
    """Read 512 bytes of cartridge SRAM masked to low nibbles (MBC2/MBC5 canonical view)."""
    return tuple(b & 0x0F for b in session.read_sram(count=count))


def decode_sram_name(nibbles: tuple[int, ...]) -> bytes:
    return bytes(((nibbles[0x10 + i * 2 + 1] & 0xF) << 4) | (nibbles[0x10 + i * 2] & 0xF) for i in range(8))


def decode_sram_counter(nibbles: tuple[int, ...], base: int, quest: int, level: int) -> int:
    off = base + quest * 2 + (level - 1) * 16
    return (nibbles[off + 1] & 0xF) * 10 + (nibbles[off] & 0xF)


def build_test_sram(
    *,
    avatar: int = 0,
    unlocked: tuple[int, int, int, int] = (1, 1, 1, 1),
    last_q: int = 1,
    last_l: int = 1,
    name: bytes = BLANK_NAME,
    attempts: dict[tuple[int, int], int] | None = None,
    clears: dict[tuple[int, int], int] | None = None,
) -> bytes:
    buf = bytearray(512)
    buf[0x000] = 0x01
    buf[0x001] = avatar & 1
    for i, ul in enumerate(unlocked):
        buf[0x002 + i] = ul & 0x0F
    buf[0x006] = 0x01
    buf[0x007] = last_q & 0x0F
    buf[0x008] = last_l & 0x0F
    for i, ch in enumerate(name[:8]):
        buf[0x010 + i * 2] = ch & 0x0F
        buf[0x010 + i * 2 + 1] = (ch >> 4) & 0x0F
    for (q, l), val in (attempts or {}).items():
        off = 0x1E + q * 2 + (l - 1) * 16
        buf[off] = val % 10
        buf[off + 1] = (val // 10) % 10
    for (q, l), val in (clears or {}).items():
        off = 0x26 + q * 2 + (l - 1) * 16
        buf[off] = val % 10
        buf[off + 1] = (val // 10) % 10
    return bytes(buf)


def first_sram_diff(a: tuple[int, ...], c: tuple[int, ...]) -> str:
    for i, (va, vc) in enumerate(zip(a, c)):
        if va != vc:
            return f"first diff at $A{i:03X}: ASM=0x{va:X}, C=0x{vc:X}"
    return "match"


def _trigger_exit_clear_both(
    asm: th.RomSession,
    c: th.RomSession,
    layout: th.GameModelLayout,
    quest_type: int,
    quest_level: int,
) -> None:
    """Enter Floor 1 symmetrically on ASM & C, place completed Exit Door ($11) at player,
    and press A so BOTH execute their native quest-clear SRAM update paths ($0D75/$0D78).
    """
    s32.enter_asm_dungeon(asm, quest_type=quest_type, floor=1, seed=0x1991, quest_level=quest_level)
    th.wait_asm_ready(asm, acceptable_states=(1,), max_frames=180, label=f"f5_asm_q{quest_type}_l{quest_level}")
    s32.enter_c_dungeon(c, layout, quest_type=quest_type, floor=1, seed=0x1991, quest_level=quest_level)

    # Symmetric pre-clear Exit Door fixture on player's tile with progress == target & complete == 1
    ar, ac = asm.read_u8(0xC503), asm.read_u8(0xC504)
    arid = asm.read_u8(0xC500)
    arbase = asm.read_u16_le(0x2047 + arid * 2)
    asm.write_u8(arbase + ar * 32 + ac, 0x11)
    asm.write_u8(0xC103, 2)
    prog_addr = {1: (0xC16A, 0xC16B), 2: (0xC128, 0xC16E), 3: (0xC16C, 0xC16D), 4: (0xC16F, 0xC170)}[quest_type]
    asm.write_u8(prog_addr[0], asm.read_u8(prog_addr[1]))

    snap = th.extract_c_dungeon_state(c, layout)
    ctile = layout.room_field_addr(snap.active_room - 1, "tiles") + snap.player_row * 10 + snap.player_col
    c.write_u8(ctile, 0x11)
    c.write_u8(layout.addr("dungeon.quest_complete"), 1)
    c.write_u8(layout.addr("dungeon.quest_progress"), c.read_u8(layout.addr("quest.quest_target")))

    asm.tap("a", 6, 30)
    for _ in range(300):
        asm.tick(1)
        if asm.read_u8(0xC008) == 9:
            break
    th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,), label=f"f5_c_clear_q{quest_type}_l{quest_level}")


def scenario_f1_blank_sram_init(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5F-1: Blank SRAM Initialization Parity ($0EF5, 512/512 Low Nibbles) ===")
    with rec.scenario("f1_blank_sram_init_parity", mandatory=True, min_assertions=3):
        with th.RomSession(th.ASM_ROM_PATH, "ASM_f1") as asm, th.RomSession(th.C_ROM_PATH, "C_f1") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x1991, repro_cmd=REPRO_CMD)
            asm.write_sram(bytes(512))
            c.write_sram(bytes(512))
            th.boot_asm_to_guild(asm)
            th.boot_c_to_guild(c, layout)

            a_sram = sram_low_nibbles(asm)
            c_sram = sram_low_nibbles(c)
            rec.equiv("Blank init 512/512 SRAM low nibbles match ASM ($0EF5)", c_sram, a_sram, first_sram_diff(a_sram, c_sram))
            rec.exact("Header $A000..$A008 == [1,0,1,1,1,1,1,1,1]", list(c_sram[:9]), [1, 0, 1, 1, 1, 1, 1, 1, 1])
            rec.exact("Blank name $A010..$A01F == $3A x 8", decode_sram_name(c_sram), BLANK_NAME)
            rec.clear_repro_context()


def scenario_f2_config_menu_avatar_name_entry(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5F-2: Config Submenu ($67B0), Avatar ($6231) & Name Entry ($6300) Parity ===")
    init_sram = build_test_sram(
        avatar=0,
        unlocked=(5, 3, 2, 1),
        last_q=2,
        last_l=3,
        name=bytes([0x00, 0x3A, 0x3A, 0x3A, 0x3A, 0x3A, 0x3A, 0x3A]),
        attempts={(1, 1): 4},
        clears={(1, 1): 2},
    )
    with rec.scenario("f2_config_menu_avatar_name_entry", mandatory=True, min_assertions=10):
        with th.RomSession(th.ASM_ROM_PATH, "ASM_f2") as asm, th.RomSession(th.C_ROM_PATH, "C_f2") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x1991, repro_cmd=REPRO_CMD)
            asm.write_sram(init_sram)
            c.write_sram(init_sram)
            th.boot_asm_to_guild(asm)
            th.boot_c_to_guild(c, layout)

            # 1. Config Submenu Option 1 (Exit) -> returns to Guild
            for sess, wait_a in ((asm, 40), (c, 25)):
                sess.replay([("down", 6, 20), ("a", 6, wait_a), ("a", 6, wait_a)])
            rec.exact("ASM Config Opt 1 returns to Guild (4,2)", (asm.read_u8(0xC008), asm.read_u8(0xC009)), (4, 2))
            rec.exact("C Config Opt 1 returns to SCENE_GUILD (1)", c.read_u8(layout.addr("scene")), 1)

            # 2. Config Submenu Option 2 (Rename) -> Confirm defaults to NO -> A returns to Guild
            for sess, wait_a in ((asm, 40), (c, 25)):
                sess.replay([("down", 6, 20), ("a", 6, wait_a), ("down", 6, 20), ("a", 6, 30), ("a", 6, wait_a)])
            rec.exact("ASM Config Opt 2 NO returns to Guild (4,2)", (asm.read_u8(0xC008), asm.read_u8(0xC009)), (4, 2))
            rec.exact("C Config Opt 2 NO returns to SCENE_GUILD (1)", c.read_u8(layout.addr("scene")), 1)

            # 3. Config Option 2 -> Confirm OK -> Avatar (B no-op, Right=Hinako, A -> Name Entry)
            # -> Name Entry: wrap Left/Right, B at 0 no-op, type A, B, bksp, C, fill to slot 7,
            # overwrite slot 7 with D, B#1 clear slot 7, B#2 clear slot 6, START no-op, wrap to END (3,14), A!
            seq = [
                ("down", 6, 20), ("a", 6, 40),       # Enter Config Submenu
                ("down", 6, 20), ("a", 6, 30),       # Option 2 Rename -> Confirm prompt
                ("left", 6, 20), ("a", 6, 40),       # Confirm OK -> Avatar Select
                ("b", 6, 20),                        # B is no-op in Avatar Select ($6279)
                ("right", 6, 20), ("a", 6, 40),      # Hinako -> Name Entry (0,0)
                ("left", 6, 15), ("right", 6, 15),   # Wrap (0,0)->(0,14)->(0,0)
                ("b", 6, 15),                        # B at pos 0 is no-op ($6385)
                ("a", 6, 15), ("right", 6, 15), ("a", 6, 15),  # 'A', 'B'
                ("b", 6, 15),                        # Backspace 'B'
                ("right", 6, 15), ("a", 6, 15),      # 'C' -> "AC"
                ("a", 6, 12), ("a", 6, 12), ("a", 6, 12),
                ("a", 6, 12), ("a", 6, 12), ("a", 6, 12),      # "ACCCCCCC" (cursor=7)
                ("right", 6, 12), ("a", 6, 12),      # Overwrite slot 7 -> "ACCCCCCD" (col=3)
                ("b", 6, 12),                        # B#1 clears slot 7 staying at 7 -> "ACCCCCC "
                ("b", 6, 12),                        # B#2 clears slot 6 moving to 6 -> "ACCCCC  "
                ("start", 6, 20),                    # START is no-op in Name Entry
                ("left", 6, 12), ("left", 6, 12), ("left", 6, 12), ("left", 6, 12),  # wrap col 3 -> 14
                ("up", 6, 12),                       # wrap row 0 -> 3 => END (3,14 = $3B)
                ("a", 6, 40),                        # Save profile ($0F20) & return to Guild!
            ]
            asm.replay(seq)
            c.replay(seq)

            rec.exact("ASM finished Name Entry back to Guild (4,2)", (asm.read_u8(0xC008), asm.read_u8(0xC009)), (4, 2))
            rec.exact("C finished Name Entry back to SCENE_GUILD (1)", c.read_u8(layout.addr("scene")), 1)

            a_sram = sram_low_nibbles(asm)
            c_sram = sram_low_nibbles(c)
            rec.equiv("Post-Config Rename 512/512 SRAM low nibbles match ASM byte-for-byte", c_sram, a_sram, first_sram_diff(a_sram, c_sram))
            rec.exact("Saved avatar == Hinako (1)", c_sram[0x001], 1)
            rec.exact("Saved custom name == 'ACCCCC  '", decode_sram_name(c_sram), bytes([0x00, 0x02, 0x02, 0x02, 0x02, 0x02, 0x3A, 0x3A]))
            rec.exact("Rename preserved unlocked_level=[5,3,2,1] & counters (4,2)",
                      (list(c_sram[2:6]), decode_sram_counter(c_sram, 0x1E, 1, 1), decode_sram_counter(c_sram, 0x26, 1, 1)),
                      ([5, 3, 2, 1], 4, 2))
            rec.clear_repro_context()


def scenario_f3_config_erase_all_and_blank_default(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5F-3: Config Option 3 (Erase All $0EF5) & Blank-Name Default ($6456) Parity ===")
    rich_sram = build_test_sram(
        avatar=1,
        unlocked=(0x0B, 5, 4, 3),
        last_q=3,
        last_l=4,
        name=bytes([0x00, 0x01, 0x02, 0x3A, 0x3A, 0x3A, 0x3A, 0x3A]),
        attempts={(1, 1): 5, (1, 10): 3},
        clears={(1, 10): 2},
    )
    with rec.scenario("f3_config_erase_all", mandatory=True, min_assertions=5):
        with th.RomSession(th.ASM_ROM_PATH, "ASM_f3") as asm, th.RomSession(th.C_ROM_PATH, "C_f3") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x1991, repro_cmd=REPRO_CMD)
            asm.write_sram(rich_sram)
            c.write_sram(rich_sram)
            th.boot_asm_to_guild(asm)
            th.boot_c_to_guild(c, layout)

            # Guild Down -> Config -> Down x2 (Opt 3 Erase) -> A -> Left (OK) -> A (wipes SRAM!)
            # -> A (Pentaro) -> wrap Left, Up -> A (END with blank name $3A x 8) -> Guild
            seq = [
                ("down", 6, 20), ("a", 6, 40),
                ("down", 6, 20), ("down", 6, 20), ("a", 6, 30),
                ("left", 6, 20), ("a", 6, 40),
                ("a", 6, 40),
                ("left", 6, 15), ("up", 6, 15), ("a", 6, 40),
            ]
            asm.replay(seq)
            c.replay(seq)

            a_sram = sram_low_nibbles(asm)
            c_sram = sram_low_nibbles(c)
            rec.equiv("Post-Erase-All 512/512 SRAM low nibbles match ASM byte-for-byte", c_sram, a_sram, first_sram_diff(a_sram, c_sram))
            rec.exact("Erase All reset unlocked=[1,1,1,1] & zeroed counters",
                      (list(c_sram[2:6]), decode_sram_counter(c_sram, 0x1E, 1, 1), decode_sram_counter(c_sram, 0x26, 1, 10)),
                      ([1, 1, 1, 1], 0, 0))
            rec.exact("Blank END saved $3A x 8 to SRAM (not 'Pentaro ')", decode_sram_name(c_sram), BLANK_NAME)

            # Enter Quest Select ($07EE) -> fills default 'Pentaro ' in RAM WITHOUT mutating SRAM!
            asm.tap("a", 6, 40)
            c.tap("a", 6, 25)
            rec.equiv_match(
                "Quest Select fills default 'Pentaro ' in RAM on both ASM & C",
                th.extract_asm_menu_state(asm),
                th.extract_c_menu_state(c, layout),
                ("map_selection", "name"),
                expected=(1, DEFAULT_NAME_PENTARO),
            )
            rec.equiv("SRAM remains $3A x 8 after Quest Select default fill", sram_low_nibbles(c), sram_low_nibbles(asm))
            rec.clear_repro_context()


def scenario_f4_quest_cursor_master_load_and_attempts(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5F-4: Quest Cursor ($A007/$A008), Master 0x0B Load, B No-Op & Attempts ($0881) ===")
    init_sram = build_test_sram(
        avatar=1,
        unlocked=(0x0B, 5, 10, 3),
        last_q=3,  # Orb
        last_l=7,
        name=bytes([0x00, 0x01, 0x3A, 0x3A, 0x3A, 0x3A, 0x3A, 0x3A]),
    )
    with rec.scenario("f4_quest_cursor_and_attempts", mandatory=True, min_assertions=8):
        with th.RomSession(th.ASM_ROM_PATH, "ASM_f4") as asm, th.RomSession(th.C_ROM_PATH, "C_f4") as c:
            rec.set_repro_context(sessions=(asm, c), seed=0x1991, repro_cmd=REPRO_CMD)
            asm.write_sram(init_sram)
            c.write_sram(init_sram)
            th.boot_asm_to_guild(asm)
            th.boot_c_to_guild(c, layout)

            # Enter Quest Select -> cursor MUST start on Orb (3), unlocked=[11,5,10,3], selected=[10,5,7,3]!
            asm.tap("a", 6, 40)
            c.tap("a", 6, 25)
            a_ul = [asm.read_u8(0xC160 + i) for i in range(4)]
            c_ul = [c.read_u8(layout.addr("quest.unlocked_level") + i) for i in range(4)]
            a_sel = [asm.read_u8(0xC165 + i) for i in range(4)]
            c_sel = [c.read_u8(layout.addr("quest.selected_level") + i) for i in range(4)]
            rec.equiv("Master Clear 0x0B preserved in unlocked_level[0..3]", c_ul, a_ul, f"got={c_ul}")
            rec.equiv("selected_level[0..3] clamps 0x0B->10 and loads $A008=7 on Orb", c_sel, a_sel, f"got={c_sel}")
            rec.equiv_match(
                "Quest cursor restored to Orb (3) from $A007",
                th.extract_asm_menu_state(asm),
                th.extract_c_menu_state(c, layout),
                ("map_selection",),
                expected=(3,),
            )

            # B in Quest Select is a no-op on both ASM & C ($6053)
            asm.tap("b", 6, 25)
            c.tap("b", 6, 25)
            rec.exact("ASM Quest Select B stays in (5,2)", (asm.read_u8(0xC008), asm.read_u8(0xC009)), (5, 2))
            rec.exact("C Quest Select B stays in SCENE_QUEST_SELECT (4)", c.read_u8(layout.addr("scene")), 4)

            # Level Select Orb: Up (7->8), A (Confirm -> persists $A007=3, $A008=8 via $60F1!), B (cancel!)
            for sess in (asm, c):
                sess.replay([("a", 6, 25), ("up", 6, 20), ("a", 6, 40), ("b", 6, 40)])
            a_sram1 = sram_low_nibbles(asm)
            c_sram1 = sram_low_nibbles(c)
            rec.equiv("Level Select A persisted $A007=3/$A008=8 before Confirm OK (512/512 match)", c_sram1, a_sram1, first_sram_diff(a_sram1, c_sram1))
            rec.exact("SRAM $A007=3, $A008=8 and Orb L8 attempts still 0 after cancel",
                      (c_sram1[7], c_sram1[8], decode_sram_counter(c_sram1, 0x1E, 3, 8)), (3, 8, 0))

            # Re-enter Confirm -> OK -> Character Sheet (records attempt via $0881!)
            for sess in (asm, c):
                sess.replay([("a", 6, 25), ("a", 6, 40), ("a", 6, 45)])
            a_sram2 = sram_low_nibbles(asm)
            c_sram2 = sram_low_nibbles(c)
            rec.equiv("Confirm OK recorded attempt counter for Orb L8 (512/512 match)", c_sram2, a_sram2, first_sram_diff(a_sram2, c_sram2))
            rec.clear_repro_context()


def scenario_f5_master_clear_0b_and_clear_counters(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5F-5: Quest Clear SRAM Updates (L10 Master 0x0B, L1 Advance, L1 Under Higher Unlock) ===")
    cases = (
        ("l10_master_0b", 1, 10, 10, 0x0B, 10),
        ("l1_unlock_2",   1, 1,  1,  2,    2),
        ("l1_no_downgrade_u5", 1, 1, 5, 5, 1),
    )
    with rec.scenario("f5_master_clear_0b_and_clear_counters", mandatory=True, min_assertions=9):
        for tag, q, lvl, init_ul, exp_ul, exp_a008 in cases:
            init_sram = build_test_sram(unlocked=(init_ul, 1, 1, 1), last_q=q, last_l=lvl)
            with th.RomSession(th.ASM_ROM_PATH, f"ASM_{tag}") as asm, th.RomSession(th.C_ROM_PATH, f"C_{tag}") as c:
                rec.set_repro_context(sessions=(asm, c), seed=0x1991, repro_cmd=REPRO_CMD)
                asm.write_sram(init_sram)
                c.write_sram(init_sram)
                _trigger_exit_clear_both(asm, c, layout, quest_type=q, quest_level=lvl)

                a_sram = sram_low_nibbles(asm)
                c_sram = sram_low_nibbles(c)
                rec.equiv(f"{tag}: 512/512 SRAM low nibbles match ASM after clear", c_sram, a_sram, first_sram_diff(a_sram, c_sram))
                rec.exact(f"{tag}: $A002=={exp_ul} and $A008=={exp_a008}", (c_sram[2], c_sram[8]), (exp_ul, exp_a008))
                rec.exact(f"{tag}: attempt==1 and clear==1 for Q{q} L{lvl}",
                          (decode_sram_counter(c_sram, 0x1E, q, lvl), decode_sram_counter(c_sram, 0x26, q, lvl)),
                          (1, 1))
                rec.clear_repro_context()


def scenario_f6_bidirectional_sram_interop(layout: th.GameModelLayout, rec: th.CheckRecorder) -> None:
    print("\n=== 3.4.5F-6: Bidirectional Original ASM (MBC2) <-> C (MBC5) Live SRAM Interop ===")
    with rec.scenario("f6_bidirectional_sram_interop", mandatory=True, min_assertions=9):
        # Direction 1: ASM creates a live Master-Cleared MBC2 .ram (with 0xF0 high nibbles!) -> C boots & plays!
        asm_seed_sram = build_test_sram(unlocked=(10, 4, 2, 1), last_q=1, last_l=10)
        with th.RomSession(th.ASM_ROM_PATH, "ASM_export") as asm:
            asm.write_sram(asm_seed_sram)
            th.boot_asm_to_guild(asm)
            # Rename in ASM to Hinako + "AB"
            asm.replay([
                ("down", 6, 20), ("a", 6, 40),
                ("down", 6, 20), ("a", 6, 30),
                ("left", 6, 20), ("a", 6, 40),
                ("right", 6, 20), ("a", 6, 40),
                ("a", 6, 15), ("right", 6, 15), ("a", 6, 15),
                ("left", 6, 15), ("left", 6, 15), ("up", 6, 15), ("a", 6, 40),
            ])
            # Clear Monster L10 in ASM -> produces genuine ASM Master-Cleared MBC2 .ram!
            asm.tap("a", 6, 40)  # Quest Select (Monster L10)
            asm.replay([("a", 6, 25), ("a", 6, 40), ("a", 6, 45), ("a", 6, 45), ("wait", 260), ("a", 6, 40)])
            th.wait_asm_ready(asm, acceptable_states=(1,), max_frames=240, label="f6_asm_enter_l10")
            ar, ac = asm.read_u8(0xC503), asm.read_u8(0xC504)
            arid = asm.read_u8(0xC500)
            arbase = asm.read_u16_le(0x2047 + arid * 2)
            asm.write_u8(arbase + ar * 32 + ac, 0x11)
            asm.write_u8(0xC103, 2)
            asm.write_u8(0xC16A, asm.read_u8(0xC16B))
            asm.tap("a", 6, 30)
            for _ in range(300):
                asm.tick(1)
                if asm.read_u8(0xC008) == 9:
                    break
            asm_raw_ram = asm.read_sram(count=512)

        rec.exact("ASM exported genuine MBC2 SRAM with 0xF0 high nibble & Master 0x0B",
                  (asm_raw_ram[0], asm_raw_ram[2]), (0xF1, 0xFB))

        # Load raw ASM MBC2 .ram cold into C!
        with th.RomSession(th.C_ROM_PATH, "C_import_from_ASM") as c:
            rec.set_repro_context(sessions=(c,), seed=0x1991, repro_cmd=REPRO_CMD)
            c.write_sram(asm_raw_ram)
            th.boot_c_to_guild(c, layout)
            c.tap("a", 6, 25)  # Enter Quest Select
            rec.equiv("C loaded ASM avatar (Hinako) & name ('AB      ')",
                      (c.read_u8(layout.addr("profile.avatar")), c.read_bytes(layout.addr("profile.name"), 8)),
                      (1, bytes([0x00, 0x01, 0x3A, 0x3A, 0x3A, 0x3A, 0x3A, 0x3A])))
            rec.equiv("C preserved ASM Master Clear 0x0B & unlocked=[11,4,2,1]",
                      [c.read_u8(layout.addr("quest.unlocked_level") + i) for i in range(4)],
                      [11, 4, 2, 1])
            rec.equiv("C clamped Monster selected_level to 10 while keeping 0x0B",
                      [c.read_u8(layout.addr("quest.selected_level") + i) for i in range(4)],
                      [10, 4, 2, 1])

            # Now in C: select Orb (Up, Right), Level 2 (A -> A -> OK -> Dungeon), clear Orb L2 -> unlocks Orb L3!
            c.replay([("up", 6, 20), ("right", 6, 20), ("a", 6, 20), ("a", 6, 25), ("a", 6, 25), ("a", 6, 25), ("wait", 240)])
            th.seed_c_rng(c, layout, 0x1991, reason="pre-floor seed for C->ASM interop Orb L2 clear")
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,), label="f6_c_enter_orb_l2")
            snap = th.extract_c_dungeon_state(c, layout)
            ctile = layout.room_field_addr(snap.active_room - 1, "tiles") + snap.player_row * 10 + snap.player_col
            c.write_u8(ctile, 0x11)
            c.write_u8(layout.addr("dungeon.quest_complete"), 1)
            c.write_u8(layout.addr("dungeon.quest_progress"), c.read_u8(layout.addr("quest.quest_target")))
            th.tap_c(c, layout, "a", acceptable_scenes=(10,), acceptable_substates=(0,), label="f6_c_clear_orb_l2")
            c_raw_ram = c.read_sram(count=512)
            rec.clear_repro_context()

        c_nib = tuple(b & 0x0F for b in c_raw_ram)
        rec.exact("C preserved ASM's Monster 0x0B, advanced Orb to 3 ($A008=3) & kept Q1 L10 clear=1",
                  (c_nib[2], c_nib[4], c_nib[7], c_nib[8],
                   decode_sram_counter(c_nib, 0x26, 1, 10), decode_sram_counter(c_nib, 0x26, 3, 2)),
                  (11, 3, 3, 3, 1, 1))

        # Direction 2: Feed C's live MBC5 .ram straight back into untouched ASM!
        with th.RomSession(th.ASM_ROM_PATH, "ASM_import_from_C") as asm2:
            rec.set_repro_context(sessions=(asm2,), seed=0x1991, repro_cmd=REPRO_CMD)
            asm2.write_sram(c_raw_ram)
            th.boot_asm_to_guild(asm2)
            asm2.tap("a", 6, 40)  # Enter Quest Select ($07EE/$07F1)
            a2_menu = th.extract_asm_menu_state(asm2)
            rec.equiv("ASM booted C's .ram without wiping: Hinako & 'AB      ' intact",
                      (asm2.read_u8(0xC127), a2_menu.name),
                      (1, bytes([0x00, 0x01, 0x3A, 0x3A, 0x3A, 0x3A, 0x3A, 0x3A])))
            rec.equiv("ASM restored Quest Cursor to Orb (3) & unlocked=[11,4,3,1], selected=[10,4,3,1]",
                      (a2_menu.map_selection,
                       [asm2.read_u8(0xC160 + i) for i in range(4)],
                       [asm2.read_u8(0xC165 + i) for i in range(4)]),
                      (3, [11, 4, 3, 1], [10, 4, 3, 1]))
            # Confirm Orb L3 in ASM -> verifies ASM increments attempt counter cleanly on top of C's SRAM!
            asm2.replay([("a", 6, 25), ("a", 6, 40), ("a", 6, 45)])
            a2_nib = sram_low_nibbles(asm2)
            rec.equiv("ASM preserved C's counters & incremented Orb L3 attempts to 1",
                      (a2_nib[2], decode_sram_counter(a2_nib, 0x26, 1, 10),
                       decode_sram_counter(a2_nib, 0x26, 3, 2), decode_sram_counter(a2_nib, 0x1E, 3, 3)),
                      (11, 1, 1, 1))
            rec.equiv("ASM kept Master Clear 0x0B intact in SRAM $A002 after round-trip", a2_nib[2], 11)
            rec.clear_repro_context()


def main() -> int:
    layout = th.GameModelLayout.load()
    rec = th.CheckRecorder("step3_4_5f_persistence_menus")

    scenario_f1_blank_sram_init(layout, rec)
    scenario_f2_config_menu_avatar_name_entry(layout, rec)
    scenario_f3_config_erase_all_and_blank_default(layout, rec)
    scenario_f4_quest_cursor_master_load_and_attempts(layout, rec)
    scenario_f5_master_clear_0b_and_clear_counters(layout, rec)
    scenario_f6_bidirectional_sram_interop(layout, rec)

    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
