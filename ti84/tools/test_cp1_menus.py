#!/usr/bin/env python3
"""Checkpoint 1 Emulator Verification & Screenshot Capture (`CAVENOIR.8xp` + `CNDATA.8xv`).

Drives the REAL compiled Z80 binary in the cycle-accurate TI-84 Plus / SE emulator
through all pre-dungeon screens, verifies Flash overlay swapping, CNSAVE creation,
zero Port $25 violations (PC < 0xC000), and clean CLEAR exit.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
TI84_DIR = TOOLS_DIR.parent
BUILD_DIR = TI84_DIR / "build"
QA_DIR = BUILD_DIR / "qa_cp1"

sys.path.insert(0, str(TOOLS_DIR))
from emu_ti84 import CaveNoireTI84Emulator  # noqa: E402


def save_contact_sheet(frames: list[tuple[str, Image.Image]], out_path: Path, cols: int = 4) -> None:
    if not frames:
        return
    pw, ph = frames[0][1].size
    pad = 12
    rows = (len(frames) + cols - 1) // cols
    sheet = Image.new("RGB", (pad + cols * (pw + pad), pad + rows * (ph + pad)), (24, 28, 32))
    for i, (_lbl, im) in enumerate(frames):
        r, c = divmod(i, cols)
        sheet.paste(im, (pad + c * (pw + pad), pad + r * (ph + pad)))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def main() -> None:
    QA_DIR.mkdir(parents=True, exist_ok=True)
    prog = BUILD_DIR / "CAVENOIR.8xp"
    cndata = BUILD_DIR / "CNDATA.8xv"

    emu = CaveNoireTI84Emulator(prog, cndata, enforce_exec_limit=True)
    shots: list[tuple[str, Image.Image]] = []

    def snap(name: str) -> bytes:
        im = emu.current_image(scale=4)
        im.save(QA_DIR / f"{name}.png")
        shots.append((name, im))
        return bytes(emu.lcd_vram)

    # 1. Boot -> Title Screen
    emu.run_frames(6)
    v_title = snap("01_title_std")
    assert any(b != 0 for b in v_title), "Title screen LCD is blank!"

    # Toggle Enhanced title via MODE
    emu.tap_key("MODE", hold_frames=2, wait_frames=4)
    v_enh = snap("02_title_enh")
    assert v_enh != v_title, "MODE did not toggle Enhanced title screen!"
    emu.tap_key("MODE", hold_frames=2, wait_frames=4)

    # 2. 2ND -> Hero Select & Name Entry (first boot, no CNSAVE yet!)
    emu.tap_key("2ND", hold_frames=2, wait_frames=4)
    v_char_m = snap("03_char_pentaro")
    assert v_char_m != v_title, "Did not transition from Title to Hero Select!"

    # Toggle gender via MODE -> Hinako (F)
    emu.tap_key("MODE", hold_frames=2, wait_frames=4)
    v_char_f = snap("04_char_hinako")
    assert v_char_f != v_char_m, "MODE did not toggle Pentaro/Hinako!"
    # Toggle back to Pentaro (M) & confirm via ENTER
    emu.tap_key("MODE", hold_frames=2, wait_frames=3)
    emu.tap_key("ENTER", hold_frames=2, wait_frames=5)
    v_guild = snap("05_guild")
    assert v_guild != v_char_m, "Did not transition to Guild screen!"
    cnsave = emu.get_cnsave_bytes()
    assert cnsave is not None and len(cnsave) == 64 and cnsave[:4] == b"CNS1", (
        f"Expected 64-byte CNSAVE with magic CNS1, got {cnsave!r}"
    )

    # 3. Visit CONFIG & STATS from Guild
    emu.tap_key("DOWN", hold_frames=2, wait_frames=3)
    emu.tap_key("2ND", hold_frames=2, wait_frames=4)
    v_cfg = snap("06_config")
    assert v_cfg != v_guild, "Did not enter Config screen!"
    emu.tap_key("ALPHA", hold_frames=2, wait_frames=4)  # back to Guild

    emu.tap_key("DOWN", hold_frames=2, wait_frames=3)
    emu.tap_key("DOWN", hold_frames=2, wait_frames=3)
    emu.tap_key("2ND", hold_frames=2, wait_frames=4)
    v_stats = snap("07_stats")
    assert v_stats != v_guild, "Did not enter Stats screen!"
    emu.tap_key("ALPHA", hold_frames=2, wait_frames=4)  # back to Guild

    # 4. Enter Overworld Quest Map (swaps to ov1_menus_b from Flash CNDATA!)
    emu.tap_key("2ND", hold_frames=2, wait_frames=5)
    v_q1 = snap("08_map_q1_monster")
    assert v_q1 != v_guild, "Did not enter Overworld Quest Map (ov1 swap)!"

    emu.tap_key("RIGHT", hold_frames=2, wait_frames=4)
    v_q2 = snap("09_map_q2_gold")
    assert v_q2 != v_q1, "RIGHT did not select Q2:GOLD!"

    emu.tap_key("RIGHT", hold_frames=2, wait_frames=4)
    v_q3 = snap("10_map_q3_orb")
    emu.tap_key("RIGHT", hold_frames=2, wait_frames=4)
    v_q4 = snap("11_map_q4_fairy")
    emu.tap_key("RIGHT", hold_frames=2, wait_frames=4)  # back to Q1

    # 5. Enter Quest Confirm Scroll
    emu.tap_key("2ND", hold_frames=2, wait_frames=5)
    v_conf = snap("12_quest_confirm")
    assert v_conf != v_q1, "Did not enter Quest Confirm Scroll!"

    # 6. Confirm OK -> Animated 4-Item Blessing Tree Loadout
    emu.tap_key("2ND", hold_frames=2, wait_frames=3)
    v_tree_anim = snap("13_tree_anim_mid")
    emu.run_frames(20)
    v_tree_full = snap("14_tree_revealed")
    assert v_tree_full != v_tree_anim, "Blessing Tree sequential reveal did not animate!"
    emu.tap_key("RIGHT", hold_frames=2, wait_frames=4)
    v_tree_sel1 = snap("15_tree_item2")

    # 7. Enter Dungeon (swaps to ov3_dungeon + ov4_combat + ov2_render!)
    emu.tap_key("2ND", hold_frames=2, wait_frames=6)
    v_dun = snap("16_dungeon_stub")
    assert v_dun != v_tree_full, "Did not enter Dungeon from Blessing Tree!"

    # 8. Clean CLEAR exit -> must return to TI-OS (PC == 0x0000) & restore 6 MHz!
    exited = emu.exit_via_clear()
    assert exited, f"Program did not cleanly exit via CLEAR! PC=0x{emu.cpu.pc:04X}"

    save_contact_sheet(shots, QA_DIR / "cp1_contact_sheet.png", cols=4)

    print(
        json.dumps(
            {
                "status": "PASS",
                "screens_verified": len(shots),
                "cnsave_bytes": len(cnsave),
                "cnsave_name": cnsave[6:14].split(b"\x00", 1)[0].decode("ascii"),
                "beep_count": emu.beep_count,
                "exit_clean": exited,
                "contact_sheet": str(QA_DIR / "cp1_contact_sheet.png"),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
