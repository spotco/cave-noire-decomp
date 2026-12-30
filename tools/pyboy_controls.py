#!/usr/bin/env python3
"""Shared console control-reference banner printed whenever a visible PyBoy window launches."""

from __future__ import annotations

SDL2_CONTROLS_TEXT = """\
======================================================================
  PyBoy Controls (SDL2 Window)
----------------------------------------------------------------------
  Game Boy Controls:
    Arrow Keys          : D-Pad (Up / Down / Left / Right)
    A                   : Game Boy A button (Confirm / Attack / Interact)
    S                   : Game Boy B button (Cancel / Item Menu / Wait)
    Enter (Return)      : START (Start Game / Pause Menu)
    Backspace           : SELECT

  Cave Noire Shortcuts:
    Pause -> QUIT       : Hold Enter + A + S (START + A + B)
                          (In Enhanced build, pressing A on QUIT also works)
    Guild Stats Overlay : Hold Enter + Left + S (START + Left + B)

  PyBoy Emulator Hotkeys:
    Space (hold)        : Fast-forward (uncapped speed)
    Z / X               : Save state / Load state
    P                   : Pause / Resume emulation
    , / .               : Step back (rewind) / Step forward
    O                   : Save screenshot
    I / U               : Toggle GIF / MP4 recording
    C                   : Cycle DMG color palette
    F11                 : Toggle fullscreen
    Esc                 : Quit PyBoy
======================================================================\
"""

PAIRED_CONTROLS_TEXT = """\
======================================================================
  Cave Noire Paired Dual-Parity Controls (ASM + C Side-by-Side)
----------------------------------------------------------------------
  Game Boy Controls:
    Arrow Keys / WASD   : D-Pad (Up / Down / Left / Right)
    Z / J               : Game Boy A button
    X / K / Backspace   : Game Boy B button
    Enter / Space       : START
    Tab                 : SELECT

  Cave Noire Combos & Parity Tools:
    1                   : B + Up
    2                   : START + Left + B (Guild Stats Overlay)
    3                   : START + A + B (Pause Menu QUIT / Retire)
    V                   : Cycle visual verification mode (fast / full / off)
    P / F5              : Save diagnostic snapshot bundle
    Esc / Q             : Quit
======================================================================\
"""


def print_pyboy_controls(mode: str = "sdl2") -> None:
    """Print full reference controls to stdout before launching a visible window."""
    if mode == "paired":
        print(PAIRED_CONTROLS_TEXT, flush=True)
    else:
        print(SDL2_CONTROLS_TEXT, flush=True)
