#!/usr/bin/env python3
"""End-to-End Z80 Emulator Verification of Auto Mode UI + 15-Second Inactivity Logic."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
TI84_DIR = TOOLS_DIR.parent
BUILD_DIR = TI84_DIR / "build"
QA_DIR = BUILD_DIR / "qa_auto"

sys.path.insert(0, str(TOOLS_DIR))
from emu_ti84 import CaveNoireTI84Emulator  # noqa: E402

CN_BASE = 0x9872
# Exact CnState offsets:
# CnSaveData = 64 B: auto_enabled at +60
# screen=64, turns=96..97, p_room=110, p_row=111, p_col=112
# hud_msg=129..134, hud_msg_timer=135, hero_dead_pose=136
# auto_idle_ticks=137..138, auto_active=139, auto_quest_picked=140
OFF_SAVE_AUTO   = CN_BASE + 60
OFF_SCREEN      = CN_BASE + 64
OFF_TURNS       = CN_BASE + 96
OFF_PROOM       = CN_BASE + 110
OFF_PROW        = CN_BASE + 111
OFF_PCOL        = CN_BASE + 112
OFF_IDLE_TICKS  = CN_BASE + 137
OFF_AUTO_ACTIVE = CN_BASE + 139


def make_contact_sheet(frames: list[Image.Image], out_path: Path, cols: int = 3) -> None:
    pw, ph = frames[0].size
    pad = 12
    rows = (len(frames) + cols - 1) // cols
    sheet = Image.new("RGB", (pad + cols * (pw + pad), pad + rows * (ph + pad)), (22, 26, 30))
    for i, im in enumerate(frames):
        r, c = divmod(i, cols)
        sheet.paste(im, (pad + c * (pw + pad), pad + r * (ph + pad)))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def make_save(auto_on: int = 0) -> bytes:
    save = bytearray(64)
    save[0:4] = b"CNS1"
    save[4] = 0
    save[5] = 7
    save[6:13] = b"PENTARO"
    save[54:58] = bytes([3, 3, 3, 3])
    save[58] = 1
    save[59] = 2
    save[60] = auto_on
    return bytes(save)


def idle_ticks(emu: CaveNoireTI84Emulator) -> int:
    return emu.mem[OFF_IDLE_TICKS] | (emu.mem[OFF_IDLE_TICKS + 1] << 8)


def main() -> None:
    QA_DIR.mkdir(parents=True, exist_ok=True)
    prog = BUILD_DIR / "CAVENOIR.8xp"
    cndata = BUILD_DIR / "CNDATA.8xv"

    emu = CaveNoireTI84Emulator(prog, cndata, cnsave_bytes=make_save(0), enforce_exec_limit=True)
    shots: list[Image.Image] = []

    def snap(name: str) -> Image.Image:
        im = emu.current_image(scale=4)
        im.save(QA_DIR / f"{name}.png")
        shots.append(im)
        return im

    def tap(key: str, expect_redraw: bool = True) -> None:
        from emu_ti84 import KEY_MAP
        grp, bit = KEY_MAP[key]
        emu.pressed_keys = {grp: bit}
        emu.run_ticks(700_000)
        emu.pressed_keys = {}
        if expect_redraw:
            for _ in range(10):
                if emu.run_frames(1):
                    break
            emu.run_ticks(500_000)
        else:
            emu.run_ticks(700_000)

    # 1. Boot -> Title -> Guild (AUTO OFF)
    emu.run_frames(2)
    tap("2ND")  # -> Guild
    assert emu.mem[OFF_SCREEN] == 2, f"Expected SCR_GUILD (2), got {emu.mem[OFF_SCREEN]}"
    snap("01_guild_quest_auto_off")

    # Move down 3 times to AUTO row in Guild
    for _ in range(3):
        tap("DOWN")
    snap("02_guild_cursor_auto_off")
    assert emu.mem[OFF_SAVE_AUTO] == 0

    # Toggle AUTO ON in Guild!
    tap("2ND")
    assert emu.mem[OFF_SAVE_AUTO] == 1, "Guild AUTO toggle did not enable auto_enabled!"
    saved = emu.get_cnsave_bytes()
    assert saved is not None and saved[60] == 1, "CNSAVE did not persist auto_enabled=1!"
    snap("03_guild_cursor_auto_on")

    # 2. Verify exact 15-second inactivity threshold (845 ticks = 15.0s exact @ 15 MHz):
    # Wait ~3 seconds (45M T-states) -> idle ticks must rise (~170), auto_active MUST still be 0!
    emu.run_ticks(45_000_000)
    t_mid = idle_ticks(emu)
    assert t_mid > 50 and t_mid < 845, f"Expected 50 < auto_idle_ticks < 845, got {t_mid}"
    assert emu.mem[OFF_AUTO_ACTIVE] == 0, "Auto activated too early (before 15 seconds)!"

    # Any keypress must IMMEDIATELY reset auto_idle_ticks back near 0!
    tap("UP")
    assert idle_ticks(emu) < 20, f"Keypress did not reset auto_idle_ticks (got {idle_ticks(emu)})!"
    assert emu.mem[OFF_AUTO_ACTIVE] == 0

    # Now wait until the real 15-second counter hits 845 ticks in Guild (~225M T-states = 15.0s @ 15 MHz)!
    waited_ticks = 0
    while emu.mem[OFF_AUTO_ACTIVE] == 0 and waited_ticks < 280_000_000:
        emu.run_ticks(5_000_000)
        waited_ticks += 5_000_000
    assert emu.mem[OFF_AUTO_ACTIVE] == 1, f"Auto Mode never triggered after 15s! idle_ticks={idle_ticks(emu)}"
    assert 210_000_000 <= waited_ticks <= 240_000_000, (
        f"Expected ~15.0s (225M T-states @ 15 MHz), got {waited_ticks} T-states ({waited_ticks/15e6:.2f}s)"
    )

    # Let Auto Mode navigate Guild -> Quest Map -> Confirm -> Tree -> Dungeon hands-free!
    for _ in range(250):
        emu.run_ticks(1_000_000)
        if emu.mem[OFF_SCREEN] == 8:  # SCR_DUNGEON!
            break
    assert emu.mem[OFF_SCREEN] == 8, f"Auto Mode did not enter Dungeon (screen={emu.mem[OFF_SCREEN]})!"

    # Let AI play several real dungeon turns (moves/attacks/items)!
    turns0 = emu.mem[OFF_TURNS] | (emu.mem[OFF_TURNS + 1] << 8)
    for _ in range(80):
        emu.run_ticks(2_000_000)
        turns1 = emu.mem[OFF_TURNS] | (emu.mem[OFF_TURNS + 1] << 8)
        if turns1 >= turns0 + 4:
            break
    assert turns1 > turns0, f"Auto AI did not execute dungeon turns! turns={turns1}"
    snap("04_dungeon_auto_active")

    # 3. Manual Interrupt -> Pause Menu -> Verify instant takeover + Pause AUTO ON/OFF UI!
    # Hold ENTER long enough to catch k_poll during AI pacing/render, then enter Pause Menu
    from emu_ti84 import KEY_MAP
    grp, bit = KEY_MAP["ENTER"]
    emu.pressed_keys = {grp: bit}
    emu.run_ticks(2_500_000)
    emu.pressed_keys = {}
    emu.run_frames(1)
    emu.run_ticks(500_000)
    assert emu.mem[OFF_AUTO_ACTIVE] == 0, "Pressing ENTER did not immediately cancel auto_active!"
    assert emu.mem[OFF_SCREEN] == 10, f"Expected SCR_PAUSE (10), got {emu.mem[OFF_SCREEN]}"

    # Move down 3 rows to AUTO in Pause Menu (MAP=0, STATS=1, SFX=2, AUTO=3, QUIT=4)
    for _ in range(3):
        tap("DOWN")
    snap("05_pause_cursor_auto_on")

    # Toggle AUTO OFF in Pause Menu!
    tap("2ND")
    assert emu.mem[OFF_SAVE_AUTO] == 0, "Pause AUTO toggle did not disable auto_enabled!"
    snap("06_pause_cursor_auto_off")

    # Return to Dungeon (ALPHA) and verify AI stays OFF even after waiting!
    tap("ALPHA")
    assert emu.mem[OFF_SCREEN] == 8
    turns_off0 = emu.mem[OFF_TURNS] | (emu.mem[OFF_TURNS + 1] << 8)
    emu.run_ticks(50_000_000)
    turns_off1 = emu.mem[OFF_TURNS] | (emu.mem[OFF_TURNS + 1] << 8)
    assert emu.mem[OFF_AUTO_ACTIVE] == 0 and idle_ticks(emu) == 0, "Idle timer ran while AUTO OFF!"
    assert turns_off1 == turns_off0, "AI moved while AUTO was OFF!"

    # Re-enable AUTO ON in Pause Menu, return to Dungeon, wait 15s -> verify AI resumes mid-dungeon!
    emu.pressed_keys = {grp: bit}
    emu.run_ticks(2_500_000)
    emu.pressed_keys = {}
    emu.run_frames(1)
    emu.run_ticks(500_000)
    for _ in range(3):
        tap("DOWN")
    tap("2ND")  # AUTO ON
    assert emu.mem[OFF_SAVE_AUTO] == 1
    tap("ALPHA")  # back to Dungeon
    assert emu.mem[OFF_SCREEN] == 8

    # Wait 15s idle in Dungeon -> AI takes over mid-dungeon!
    for _ in range(100):
        emu.run_ticks(5_000_000)
        if emu.mem[OFF_AUTO_ACTIVE] == 1:
            break
    assert emu.mem[OFF_AUTO_ACTIVE] == 1, f"Auto did not take over mid-dungeon! idle={idle_ticks(emu)}"
    for _ in range(60):
        emu.run_ticks(2_000_000)
        turns_resumed = emu.mem[OFF_TURNS] | (emu.mem[OFF_TURNS + 1] << 8)
        if turns_resumed > turns_off1:
            break
    assert turns_resumed > turns_off1, "Auto AI did not resume taking turns mid-dungeon!"

    assert emu.exit_via_clear(), "Failed clean CLEAR exit after Auto Mode test!"

    make_contact_sheet(shots, QA_DIR / "auto_ui_review.png", cols=3)
    print(
        json.dumps(
            {
                "status": "PASS",
                "guild_auto_toggle_persisted": True,
                "15s_idle_seconds_at_15mhz": round(waited_ticks / 15_000_000.0, 2),
                "auto_entered_dungeon_turns": turns1 - turns0,
                "manual_cancel_instant": True,
                "pause_auto_off_stays_idle": True,
                "mid_dungeon_auto_resume_turns": turns_resumed - turns_off1,
                "exit_clean": True,
                "ui_review_sheet": str(QA_DIR / "auto_ui_review.png"),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
