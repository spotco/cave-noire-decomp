#!/usr/bin/env python3
"""Interactive Live TI-84 Plus / SE Z80 Emulator for Cave Noire (`CAVENOIR.8xp` + `CNDATA.8xv`).

Runs the real compiled Z80 machine code on a cycle-accurate Z80 + T6A04 96x64 LCD +
TI-OS Flash AppVar emulator with full keyboard & clickable TI-84 keypad support and
persistent `CNSAVE` save state (`ti84/build/CNSAVE.bin`).

Controls:
  Arrows / WASD       : Up / Down / Left / Right
  Z / Space / Shift   : 2ND   (A — Confirm / Interact / Attack)
  X / Backspace       : ALPHA (B — Item Menu / Cancel)
  Enter               : ENTER (START — Pause Menu)
  M / Tab             : MODE  (SELECT — Wait / Toggle Hero M-F / Enhanced Title)
  Escape              : CLEAR (Clean Exit to TI-OS)
"""

from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from PIL import ImageTk

TOOLS_DIR = Path(__file__).resolve().parent
TI84_DIR = TOOLS_DIR.parent
BUILD_DIR = TI84_DIR / "build"

sys.path.insert(0, str(TOOLS_DIR))
from emu_ti84 import KEY_MAP, CaveNoireTI84Emulator  # noqa: E402
from emu_run import vram_to_image  # noqa: E402

# Map Tkinter keysyms -> logical TI-84 key names in KEY_MAP
TK_TO_TI84: dict[str, str] = {
    "Up": "UP",
    "Down": "DOWN",
    "Left": "LEFT",
    "Right": "RIGHT",
    "w": "UP",
    "W": "UP",
    "s": "DOWN",
    "S": "DOWN",
    "a": "LEFT",
    "A": "LEFT",
    "d": "RIGHT",
    "D": "RIGHT",
    "z": "2ND",
    "Z": "2ND",
    "space": "2ND",
    "Shift_L": "2ND",
    "Shift_R": "2ND",
    "x": "ALPHA",
    "X": "ALPHA",
    "BackSpace": "ALPHA",
    "Return": "ENTER",
    "KP_Enter": "ENTER",
    "m": "MODE",
    "M": "MODE",
    "Tab": "MODE",
    "Escape": "CLEAR",
}


def main() -> int:
    prog_path = Path(sys.argv[1]) if len(sys.argv) >= 2 else (BUILD_DIR / "CAVENOIR.8xp")
    cndata_path = Path(sys.argv[2]) if len(sys.argv) >= 3 else (BUILD_DIR / "CNDATA.8xv")
    save_path = BUILD_DIR / "CNSAVE.bin"

    if not prog_path.is_file() or not cndata_path.is_file():
        print(f"Missing build files: {prog_path} or {cndata_path}. Run build_port.py first!", file=sys.stderr)
        return 1

    cnsave_bytes = save_path.read_bytes() if save_path.is_file() else None
    emu = CaveNoireTI84Emulator(prog_path, cndata_path, cnsave_bytes=cnsave_bytes, enforce_exec_limit=True)

    # Boot briefly so Title Screen renders on the very first frame
    emu.run_ticks(350_000)

    root = tk.Tk()
    root.title("Cave Noire — TI-84 Plus SE Z80 Emulator")
    root.configure(bg="#191e22")
    root.resizable(False, False)

    scale = 6
    lcd_w, lcd_h = 96 * scale, 64 * scale

    header = tk.Label(
        root,
        text="TEXAS INSTRUMENTS  TI-84 Plus Silver Edition  [15 MHz Z80 • 96×64 T6A04 LCD]",
        fg="#9db0a0",
        bg="#191e22",
        font=("Consolas", 9, "bold"),
    )
    header.pack(pady=(8, 4))

    bezel = tk.Frame(root, bg="#2c343b", padx=16, pady=16, relief="ridge", bd=3)
    bezel.pack(padx=14, pady=4)

    lcd_lbl = tk.Label(bezel, bg="#a8b898", width=lcd_w, height=lcd_h, bd=0, highlightthickness=0)
    lcd_lbl.pack()

    # Clickable calculator action bar for mouse play too
    btn_bar = tk.Frame(root, bg="#191e22")
    btn_bar.pack(pady=(6, 2))

    held_keys: set[str] = set()
    mouse_keys: set[str] = set()

    def sync_keys() -> None:
        m: dict[int, int] = {}
        for kname in held_keys | mouse_keys:
            grp, bit = KEY_MAP[kname]
            m[grp] = m.get(grp, 0) | bit
        emu.pressed_keys = m

    def make_calc_btn(parent: tk.Widget, label: str, kname: str, bg: str, fg: str) -> None:
        b = tk.Button(
            parent,
            text=label,
            bg=bg,
            fg=fg,
            activebackground=bg,
            activeforeground=fg,
            font=("Consolas", 9, "bold"),
            width=8,
            relief="raised",
            bd=2,
            takefocus=0,
        )
        b.bind("<ButtonPress-1>", lambda _e: (mouse_keys.add(kname), sync_keys()))
        b.bind("<ButtonRelease-1>", lambda _e: (mouse_keys.discard(kname), sync_keys()))
        b.pack(side="left", padx=4)

    make_calc_btn(btn_bar, "2ND (Z)", "2ND", "#3b6ea5", "#ffffff")
    make_calc_btn(btn_bar, "ALPHA(X)", "ALPHA", "#4a8b5c", "#ffffff")
    make_calc_btn(btn_bar, "MODE (M)", "MODE", "#38414a", "#e4ece4")
    make_calc_btn(btn_bar, "ENTER", "ENTER", "#38414a", "#e4ece4")
    make_calc_btn(btn_bar, "CLEAR", "CLEAR", "#6e3b3b", "#ffffff")

    help_lbl = tk.Label(
        root,
        text="Arrows/WASD: Move  |  Z/Space: 2ND (A)  |  X/Bksp: ALPHA (Items/B)  |  Enter: Pause  |  M/Tab: Mode  |  Esc: CLEAR",
        fg="#cdd8c8",
        bg="#191e22",
        font=("Consolas", 8),
    )
    help_lbl.pack(pady=(4, 2))

    status_lbl = tk.Label(
        root,
        text="Running CAVENOIR.8xp (8,048 B) + Flash CNDATA.8xv (32 KB)",
        fg="#8da090",
        bg="#191e22",
        font=("Consolas", 8),
    )
    status_lbl.pack(pady=(0, 8))

    def persist_save() -> None:
        raw = emu.get_cnsave_bytes()
        if raw is not None:
            save_path.write_bytes(raw)

    def on_key_down(ev: tk.Event) -> str | None:
        kname = TK_TO_TI84.get(ev.keysym)
        if kname:
            held_keys.add(kname)
            sync_keys()
            if ev.keysym == "Tab":
                return "break"
        return None

    def on_key_up(ev: tk.Event) -> None:
        kname = TK_TO_TI84.get(ev.keysym)
        if kname:
            held_keys.discard(kname)
            sync_keys()

    def on_close() -> None:
        persist_save()
        root.destroy()

    root.bind("<KeyPress>", on_key_down)
    root.bind("<KeyRelease>", on_key_up)
    root.protocol("WM_DELETE_WINDOW", on_close)

    photo_ref: list[ImageTk.PhotoImage | None] = [None]
    last_vram: list[bytes] = [b""]
    last_save: list[bytes | None] = [cnsave_bytes]
    exited: list[bool] = [False]

    def render_now() -> None:
        cur = bytes(emu.lcd_vram)
        if cur != last_vram[0]:
            last_vram[0] = cur
            img = vram_to_image(cur, scale=scale, palette="ti84")
            photo = ImageTk.PhotoImage(img)
            photo_ref[0] = photo
            lcd_lbl.config(image=photo)

    def tick() -> None:
        if exited[0]:
            return
        try:
            # Execute ~250k T-states (~16.6 ms @ 15 MHz Z80) per frame for authentic real-time feel!
            emu.run_ticks(250_000)
        except Exception as exc:
            status_lbl.config(text=f"Emulator halted: {exc}", fg="#ff7070")
            exited[0] = True
            return

        render_now()

        cur_save = emu.get_cnsave_bytes()
        if cur_save is not None and cur_save != last_save[0]:
            last_save[0] = cur_save
            save_path.write_bytes(cur_save)

        if emu.cpu.pc == 0x0000:
            exited[0] = True
            persist_save()
            status_lbl.config(text="Clean exit to TI-OS (PC=0x0000, 6 MHz & EI restored). Closing...")
            root.after(700, root.destroy)
            return

        spd = "15 MHz" if emu.cpu_speed else "6 MHz"
        status_lbl.config(
            text=f"TI-84+ SE ({spd})  |  PC: 0x{emu.cpu.pc:04X}  |  Beeps: {emu.beep_count}  |  Save: {'CNSAVE OK' if last_save[0] else 'NEW'}"
        )
        root.after(16, tick)

    render_now()
    root.focus_force()
    root.after(16, tick)
    root.mainloop()
    persist_save()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
