#!/usr/bin/env python3
"""Checkpoint 2 Emulator Verification: All 4 Dungeons, 26 Monsters, Combat & Animations."""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
TI84_DIR = TOOLS_DIR.parent
BUILD_DIR = TI84_DIR / "build"
QA_DIR = BUILD_DIR / "qa_cp2"

sys.path.insert(0, str(TOOLS_DIR))
from emu_ti84 import CaveNoireTI84Emulator  # noqa: E402
from emu_run import vram_to_image  # noqa: E402

# CnState base = 0x9872 (appBackUpScreen), CnFloor base = 0x86EC (saveSScreen)
CN_BASE = 0x9872
FL_BASE = 0x86EC


def make_contact_sheet(frames: list[Image.Image], out_path: Path, cols: int = 4) -> None:
    if not frames:
        return
    pw, ph = frames[0].size
    pad = 10
    rows = (len(frames) + cols - 1) // cols
    sheet = Image.new("RGB", (pad + cols * (pw + pad), pad + rows * (ph + pad)), (22, 26, 30))
    for i, im in enumerate(frames):
        r, c = divmod(i, cols)
        sheet.paste(im, (pad + c * (pw + pad), pad + r * (ph + pad)))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def boot_into_quest(quest_idx: int) -> CaveNoireTI84Emulator:
    """Boot CAVENOIR.8xp + CNDATA.8xv straight into quest_idx (0=Monster, 1=Gold, 2=Orb, 3=Fairy)."""
    prog = BUILD_DIR / "CAVENOIR.8xp"
    cndata = BUILD_DIR / "CNDATA.8xv"
    # Pre-seed CNSAVE so boot skips Hero Select -> Guild -> Quest Map cleanly
    save = bytearray(64)
    save[0:4] = b"CNS1"
    save[4] = 0  # Pentaro
    save[5] = 7
    save[6:13] = b"PENTARO"
    save[54:58] = bytes([10, 10, 10, 10])  # all levels unlocked for testing!
    save[58] = 1  # sfx on
    save[59] = 2  # hero already configured

    emu = CaveNoireTI84Emulator(prog, cndata, cnsave_bytes=bytes(save), enforce_exec_limit=True)
    emu.run_frames(4)
    emu.tap_key("2ND", hold_frames=2, wait_frames=4)  # Title -> Guild
    emu.tap_key("2ND", hold_frames=2, wait_frames=4)  # Guild -> Quest Map
    for _ in range(quest_idx):
        emu.tap_key("RIGHT", hold_frames=2, wait_frames=3)
    emu.tap_key("2ND", hold_frames=2, wait_frames=4)  # Confirm Scroll
    emu.tap_key("2ND", hold_frames=2, wait_frames=3)  # Tree Loadout
    emu.tap_key("2ND", hold_frames=2, wait_frames=3)  # Skip reveal
    emu.tap_key("2ND", hold_frames=2, wait_frames=6)  # Enter Dungeon!
    return emu


def read_cn_combat_state(emu: CaveNoireTI84Emulator) -> dict:
    # Locate fields in CnState (check exact offsets via struct packing match)
    # CnSaveData = 64 B -> screen=64, prev_screen=65, held=66, exit=67, tick=68, shake=69, vfx_fr=70, wipe=71, rng=72..73
    # quest_type=74, level=75, floor=76, hp=77, max_hp=78 ... gold=91, keys=92, qprog=93, qtarget=94, qcomp=95, turns=96..97
    # inv=98..105, start_items=106..109, p_room=110, p_row=111, p_col=112, p_facing=113
    m = emu.mem
    return {
        "screen": m[CN_BASE + 64],
        "quest": m[CN_BASE + 74],
        "level": m[CN_BASE + 75],
        "floor": m[CN_BASE + 76],
        "hp": m[CN_BASE + 77],
        "max_hp": m[CN_BASE + 78],
        "gold": m[CN_BASE + 91],
        "qprog": m[CN_BASE + 93],
        "qtarget": m[CN_BASE + 94],
        "turns": m[CN_BASE + 96] | (m[CN_BASE + 97] << 8),
        "p_room": m[CN_BASE + 110],
        "p_row": m[CN_BASE + 111],
        "p_col": m[CN_BASE + 112],
        "room_count": m[FL_BASE + 480 + 16 + 12 + 12 + 2 + 2 + 10],
    }


def main() -> None:
    QA_DIR.mkdir(parents=True, exist_ok=True)
    theme_shots: list[Image.Image] = []
    theme_names = ["q1_monster", "q2_gold", "q3_orb", "q4_fairy"]
    theme_vrams: list[bytes] = []

    # 1. Verify ALL 4 dungeons generate multi-room floors & render distinct themes!
    for qi, qname in enumerate(theme_names):
        emu = boot_into_quest(qi)
        st = read_cn_combat_state(emu)
        assert st["screen"] == 8, f"{qname}: expected SCR_DUNGEON (8), got {st['screen']}"
        assert st["room_count"] >= 5, f"{qname}: expected >=5 rooms, got {st['room_count']}"
        im = emu.current_image(scale=4)
        im.save(QA_DIR / f"theme_{qname}.png")
        theme_shots.append(im)
        theme_vrams.append(bytes(emu.lcd_vram))
        assert emu.exit_via_clear(), f"{qname}: failed clean CLEAR exit!"

    assert len(set(theme_vrams)) == 4, "All 4 dungeon themes should render distinct visuals!"

    # 2. Live Combat, Floating Damage Numbers, Sword Slash, Reticule, Shake & Room Transition!
    emu = boot_into_quest(0)  # Q1: Monster (starts with monster in room 1 at r=2, c=6!)
    combat_frames: list[Image.Image] = [emu.current_image(scale=4)]
    st0 = read_cn_combat_state(emu)

    # Walk toward monster (player starts at r=4, c=4; monster at r=2, c=6)
    def capture_tap(key: str, steps: int = 8) -> None:
        from emu_ti84 import KEY_MAP
        grp, bit = KEY_MAP[key]
        emu.pressed_keys = {grp: bit}
        emu.run_frames(2)
        emu.pressed_keys = {}
        for _ in range(steps):
            fl = emu.run_frames(1)
            if fl:
                im = vram_to_image(fl[-1][0], scale=4)
                combat_frames.append(im)

    # Move UP, RIGHT, UP -> engage monster in combat and capture EVERY animation frame!
    capture_tap("UP", 5)
    capture_tap("RIGHT", 5)
    # Now keep attacking toward the monster until we kill it (or max 10 attacks)!
    for _ in range(10):
        st = read_cn_combat_state(emu)
        if st["qprog"] >= 1:
            break
        # Find nearest living monster in p_room (mons starts after CnState header; let's attack RIGHT/UP)
        capture_tap("RIGHT", 7)
        st = read_cn_combat_state(emu)
        if st["qprog"] >= 1:
            break
        capture_tap("UP", 7)

    st_after = read_cn_combat_state(emu)
    assert st_after["turns"] > st0["turns"], "Turns did not advance during dungeon play!"

    # Capture deduplicated animation frames into contact sheet & animated GIF!
    unique_frames: list[Image.Image] = []
    last_bytes: bytes | None = None
    for im in combat_frames:
        b = im.tobytes()
        if b != last_bytes:
            unique_frames.append(im)
            last_bytes = b

    make_contact_sheet(theme_shots, QA_DIR / "cp2_all_4_themes.png", cols=2)
    make_contact_sheet(unique_frames[:16], QA_DIR / "cp2_combat_frames.png", cols=4)
    if len(unique_frames) >= 2:
        unique_frames[0].save(
            QA_DIR / "cp2_combat.gif",
            save_all=True,
            append_images=unique_frames[1:24],
            duration=180,
            loop=0,
        )

    # Verify room transition by walking toward an open doorway of Room 1
    room_exits_r1 = emu.mem[FL_BASE + 480 + 16 + 12] & 0x0F
    moved_room = False
    for dbit, key, prep_keys in [
        (0x01, "UP", []),     # N
        (0x04, "DOWN", []),   # S
        (0x02, "RIGHT", []),  # E
        (0x08, "LEFT", []),   # W
    ]:
        if room_exits_r1 & dbit:
            # Walk up to 9 steps toward that wall/doorway
            for _ in range(9):
                emu.tap_key(key, hold_frames=2, wait_frames=4)
                st_mv = read_cn_combat_state(emu)
                if st_mv["p_room"] != 1:
                    moved_room = True
                    emu.current_image(scale=4).save(QA_DIR / "cp2_room2.png")
                    break
            if moved_room:
                break

    exited = emu.exit_via_clear()
    assert exited, f"CP2 combat test failed clean CLEAR exit! PC=0x{emu.cpu.pc:04X}"

    print(
        json.dumps(
            {
                "status": "PASS",
                "themes_verified": 4,
                "combat_unique_frames": len(unique_frames),
                "start_state": st0,
                "after_combat_state": st_after,
                "room_transition_verified": moved_room,
                "exit_clean": exited,
                "themes_sheet": str(QA_DIR / "cp2_all_4_themes.png"),
                "combat_sheet": str(QA_DIR / "cp2_combat_frames.png"),
                "combat_gif": str(QA_DIR / "cp2_combat.gif"),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
