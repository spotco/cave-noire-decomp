#!/usr/bin/env python3
"""Default Paired Deterministic Dual-Parity Interactive Launcher for Cave Noire.

Runs the deterministic ASM oracle (`src/asm_deterministic.gb`) and deterministic
GBDK C Game Boy build (`c_src/cave_noire_c_deterministic.gb`) side-by-side BY
DEFAULT, accepting the same human (or scripted/replayed) inputs, advancing both
to corresponding semantic action boundaries, and verifying mapped gameplay state,
ordered RNG calls, and settled visual output throughout play.

Stops immediately on the first parity discrepancy, preserves a complete
replayable failure bundle under `scratch/test_failures/paired_play/`, and prints
an exact `--replay` command.

Explicit standalone / natural-RNG diagnostic modes remain available when
intentionally requested via `--mode`:
  --mode paired            (DEFAULT) Deterministic ASM + C side-by-side parity
  --mode standalone-c      Diagnostic standalone unmodified release C ROM (natural RNG)
  --mode standalone-asm    Diagnostic standalone unmodified ASM oracle ROM (natural RNG)
  --mode natural-rng-c     Alias for standalone-c
  --mode natural-rng-asm   Alias for standalone-asm

Usage:
    python tools/play_paired.py                              # default paired GUI window
    python tools/play_paired.py --seed 0x0105                # custom uint16 seed
    python tools/play_paired.py --visuals full               # full visual cycle check
    python tools/play_paired.py --tui                        # interactive terminal mode
    python tools/play_paired.py --script "a,a,a,a,a,a,up"    # non-interactive scripted run
    python tools/play_paired.py --replay <bundle_dir>        # replay saved failure bundle
    python tools/play_paired.py --mode standalone-c          # explicit standalone C ROM
    python tools/play_paired.py --mode standalone-asm        # explicit standalone ASM ROM
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
from typing import Sequence

import numpy as np
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
import paired_session as ps  # noqa: E402
import pyboy_controls  # noqa: E402
import test_harness as th  # noqa: E402

SCALE = 3
PANEL_W = 160 * SCALE
PANEL_H = 144 * SCALE

STANDALONE_MODES = (
    "standalone-c",
    "standalone-asm",
    "standalone-enhanced",
    "natural-rng-c",
    "natural-rng-asm",
)
ALL_MODES = ("paired",) + STANDALONE_MODES

KEY_HELP = (
    "Controls: Arrows/WASD=D-Pad | Z/J=A | X/K=B | Enter=Start | Tab=Select | "
    "1=B+Up | 2=Start+Left+B (Stats) | 3=Start+A+B | V=Visuals | P/F5=Save Snapshot | Esc/Q=Quit"
)


def parse_seed(text: str) -> int:
    val = int(text, 0)
    if not (0 <= val <= 0xFFFF):
        raise argparse.ArgumentTypeError(f"seed must fit uint16 (0..0xFFFF), got {text!r}")
    return val


def resolve_mode_roms(
    mode: str,
    asm_rom_arg: str | None = None,
    c_rom_arg: str | None = None,
    c_noi_arg: str | None = None,
) -> dict[str, Path | str]:
    """Resolve ROM paths for the selected launch mode without silent fallback."""
    if mode == "paired":
        return {
            "mode": "paired",
            "asm_rom": Path(asm_rom_arg) if asm_rom_arg else th.ASM_DET_ROM_PATH,
            "c_rom": Path(c_rom_arg) if c_rom_arg else th.C_DET_ROM_PATH,
            "c_noi": Path(c_noi_arg) if c_noi_arg else th.C_DET_NOI_PATH,
        }
    if mode in ("standalone-c", "natural-rng-c"):
        return {
            "mode": "standalone-c",
            "rom": Path(c_rom_arg) if c_rom_arg else th.C_ROM_PATH,
            "label": "Release C ROM (natural RNG, standalone diagnostic)",
        }
    if mode == "standalone-enhanced":
        return {
            "mode": "standalone-enhanced",
            "rom": Path(c_rom_arg) if c_rom_arg else (th.REPO_ROOT / "c_src" / "cave_noire_c_enhanced.gb"),
            "label": "Enhanced C ROM (-DCAVE_NOIRE_ENHANCED=1, standalone)",
        }
    if mode in ("standalone-asm", "natural-rng-asm"):
        return {
            "mode": "standalone-asm",
            "rom": Path(asm_rom_arg) if asm_rom_arg else th.ASM_ROM_PATH,
            "label": "Unmodified Original ASM ROM (natural RNG, standalone diagnostic)",
        }
    raise ValueError(f"Unknown mode: {mode!r}")


def _parse_script_actions(spec: str) -> list[str]:
    p = Path(spec)
    if p.is_file():
        raw = p.read_text(encoding="utf-8")
        tokens = []
        for line in raw.splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            for part in line.replace(",", " ").split():
                tokens.append(part.strip().lower())
        return tokens
    return [tok.strip().lower() for tok in spec.replace(",", " ").split() if tok.strip()]


def _run_standalone_diagnostic(rom_path: Path, label: str, mute: bool) -> int:
    if not rom_path.is_file():
        print(f"ERROR: ROM not found: {rom_path}", file=sys.stderr)
        return 1
    print(f"DIAGNOSTIC MODE: {label}")
    print(f"ROM: {rom_path}")
    print("NOTE: Paired dual-parity checks are DISABLED in standalone diagnostic mode.")
    pyboy_controls.print_pyboy_controls("sdl2")
    from pyboy import PyBoy

    pb = PyBoy(str(rom_path), window="SDL2", sound_emulated=not mute)
    pb.set_emulation_speed(1)
    try:
        while pb.tick():
            pass
    except KeyboardInterrupt:
        pass
    finally:
        pb.stop()
    return 0


def _run_scripted(sess: ps.PairedParitySession, actions: Sequence[str], quiet: bool = False) -> int:
    boot = sess.last_outcome
    assert boot is not None
    if not quiet:
        print(
            f"[step 000] boot_to_guild -> {'OK' if boot.ok else 'FAIL'} | {boot.summary_text} | "
            f"vis={boot.visual_tier} | {boot.timings.total_ms:.1f}ms"
        )
    if not boot.ok:
        print(f"HALTED ON BOOT [{boot.failure_kind}]: {boot.failure_detail}")
        print(f"Bundle: {boot.bundle_dir}")
        print(f"Replay: {boot.repro_cmd}")
        return 1

    for act in actions:
        out = sess.step(act)
        if not quiet:
            print(
                f"[step {out.step_index:03d}] {act:12s} -> {'OK' if out.ok else 'FAIL'} | "
                f"{out.summary_text} | vis={out.visual_tier} | {out.timings.total_ms:.1f}ms"
            )
        if not out.ok:
            print(f"\nPARITY DISCREPANCY HALT [{out.failure_kind}] at step {out.step_index} ({act})")
            print(f"Detail: {out.failure_detail}")
            if out.state_diff:
                print(f"State diff: {out.state_diff}")
            if out.rng_diff:
                print(f"RNG diff:   {out.rng_diff}")
            print(f"Bundle:     {out.bundle_dir}")
            print(f"Replay:     {out.repro_cmd}")
            return 1

    lat = sess.latency_summary()
    print(
        f"\nPAIRED SCRIPT PASSED: {len(actions)} actions, 0 discrepancies | "
        f"visual_tiers={sess.visual_tier_counts} | "
        f"latency p50={lat['p50_ms']:.1f}ms p95={lat['p95_ms']:.1f}ms max={lat['max_ms']:.1f}ms"
    )
    return 0


def _read_terminal_key() -> str | None:
    """Read a single keypress from terminal (Windows msvcrt or POSIX termios)."""
    if os.name == "nt":
        import msvcrt

        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            ch2 = msvcrt.getwch()
            return {"H": "up", "P": "down", "K": "left", "M": "right"}.get(ch2)
        if ch == "\x1b":
            return "QUIT"
        if ch == "\r":
            return "start"
        if ch == "\t":
            return "select"
        return {
            "w": "up", "s": "down", "a": "left", "d": "right",
            "z": "a", "j": "a", "x": "b", "k": "b",
            "1": "b+up", "2": "start+left+b", "3": "start+a+b",
            "v": "TOGGLE_VIS", "p": "SAVE_SNAP", "q": "QUIT",
        }.get(ch.lower())
    else:
        import termios
        import tty

        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            ch = sys.stdin.read(1)
            if ch == "\x1b":
                return "QUIT"
            if ch in ("\r", "\n"):
                return "start"
            if ch == "\t":
                return "select"
            return {
                "w": "up", "s": "down", "a": "left", "d": "right",
                "z": "a", "j": "a", "x": "b", "k": "b",
                "1": "b+up", "2": "start+left+b", "3": "start+a+b",
                "v": "TOGGLE_VIS", "p": "SAVE_SNAP", "q": "QUIT",
            }.get(ch.lower())
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _run_tui_interactive(sess: ps.PairedParitySession) -> int:
    print("Cave Noire Paired Deterministic Play (TUI Mode)")
    print(f"Seed: 0x{sess.seed:04X} | Visual policy: {sess.policy.visual_mode} | Audio compared: False")
    pyboy_controls.print_pyboy_controls("paired")
    boot = sess.last_outcome
    assert boot is not None
    print(f"[boot] {boot.summary_text} | vis={boot.visual_tier} | {boot.timings.total_ms:.1f}ms")
    if not boot.ok:
        print(f"HALTED ON BOOT [{boot.failure_kind}]: {boot.failure_detail}\nReplay: {boot.repro_cmd}")
        return 1

    vis_cycle = ("fast", "full", "off")
    while True:
        key = _read_terminal_key()
        if key is None:
            continue
        if key == "QUIT":
            break
        if key == "TOGGLE_VIS":
            idx = (vis_cycle.index(sess.policy.visual_mode) + 1) % len(vis_cycle)
            sess.policy = ps.ComparisonPolicy(visual_mode=vis_cycle[idx])
            print(f"[policy] visual_mode -> {sess.policy.visual_mode}")
            continue
        if key == "SAVE_SNAP":
            bdir = sess.save_diagnostic_bundle()
            print(f"[snapshot] saved -> {bdir}")
            continue

        out = sess.step(key)
        print(
            f"[step {out.step_index:03d}] {key:12s} -> {'OK' if out.ok else 'FAIL'} | "
            f"{out.summary_text} | vis={out.visual_tier} | {out.timings.total_ms:.1f}ms"
        )
        if not out.ok:
            print(f"\n!!! PARITY DISCREPANCY HALT [{out.failure_kind}] !!!")
            print(f"Detail: {out.failure_detail}")
            print(f"Bundle: {out.bundle_dir}")
            print(f"Replay: {out.repro_cmd}")
            return 1

    lat = sess.latency_summary()
    print(f"Session ended cleanly after {sess.step_count} steps (p50={lat['p50_ms']:.1f}ms, p95={lat['p95_ms']:.1f}ms).")
    return 0


def _run_tk_interactive(sess: ps.PairedParitySession) -> int:
    pyboy_controls.print_pyboy_controls("paired")
    import tkinter as tk
    from PIL import ImageTk

    root = tk.Tk()
    root.title(f"Cave Noire — Paired Deterministic Dual Parity (seed 0x{sess.seed:04X})")
    root.configure(bg="#141418")
    root.resizable(False, False)

    header = tk.Label(
        root,
        text=(
            f"PAIRED DETERMINISTIC PARITY (DEFAULT DEV MODE)  |  Seed: 0x{sess.seed:04X}  |  "
            f"Visuals: {sess.policy.visual_mode}  |  Audio compared: no"
        ),
        bg="#1e2a3a",
        fg="#eef4ff",
        font=("Consolas", 10, "bold"),
        anchor="w",
        padx=10,
        pady=6,
    )
    header.pack(fill="x")

    panes = tk.Frame(root, bg="#141418", padx=8, pady=6)
    panes.pack()

    left_col = tk.Frame(panes, bg="#141418")
    left_col.grid(row=0, column=0, padx=(0, 6))
    tk.Label(left_col, text="GB_C_DET (c_src/cave_noire_c_deterministic.gb)", bg="#141418", fg="#9ad1ff", font=("Consolas", 9, "bold")).pack(anchor="w")
    c_lbl = tk.Label(left_col, bg="#000000", width=PANEL_W, height=PANEL_H)
    c_lbl.pack()

    right_col = tk.Frame(panes, bg="#141418")
    right_col.grid(row=0, column=1, padx=(6, 0))
    tk.Label(right_col, text="ASM_DET Oracle (src/asm_deterministic.gb)", bg="#141418", fg="#ffd38a", font=("Consolas", 9, "bold")).pack(anchor="w")
    a_lbl = tk.Label(right_col, bg="#000000", width=PANEL_W, height=PANEL_H)
    a_lbl.pack()

    status_var = tk.StringVar(value="Booting paired sessions...")
    status_lbl = tk.Label(
        root,
        textvariable=status_var,
        bg="#182b1e",
        fg="#d9ffe3",
        font=("Consolas", 10),
        anchor="w",
        justify="left",
        padx=10,
        pady=6,
        wraplength=PANEL_W * 2 + 12,
    )
    status_lbl.pack(fill="x")

    help_lbl = tk.Label(
        root,
        text=KEY_HELP,
        bg="#141418",
        fg="#a8b0bc",
        font=("Consolas", 8),
        anchor="w",
        padx=10,
        pady=4,
    )
    help_lbl.pack(fill="x")

    photo_refs: dict[str, object] = {}
    exit_code = [0]
    vis_cycle = ("fast", "full", "off")
    busy = [False]

    def _render_screens(out: ps.StepOutcome) -> None:
        c_fb, a_fb = sess.get_framebuffers()
        if not out.ok and out.best_a is not None and out.best_c is not None:
            diff_mask = np.any(out.best_a != out.best_c, axis=2)
            a_show = out.best_a.copy()
            a_show[diff_mask] = np.array([255, 0, 128], dtype=np.uint8)
            c_show = out.best_c
        else:
            c_show, a_show = c_fb, a_fb

        c_img = ImageTk.PhotoImage(Image.fromarray(c_show, mode="RGB").resize((PANEL_W, PANEL_H), resample=0))
        a_img = ImageTk.PhotoImage(Image.fromarray(a_show, mode="RGB").resize((PANEL_W, PANEL_H), resample=0))
        photo_refs["c"] = c_img
        photo_refs["a"] = a_img
        c_lbl.configure(image=c_img)
        a_lbl.configure(image=a_img)

        if out.ok:
            status_lbl.configure(bg="#182b1e", fg="#d9ffe3")
            note = f" ({out.visual_note})" if out.visual_note else ""
            status_var.set(
                f"Step {out.step_index:03d} [{out.action}] OK  |  {out.summary_text}  |  "
                f"Visual: {out.visual_tier}{note}  |  {out.timings.total_ms:.1f}ms "
                f"(ASM {out.timings.asm_step_ms:.0f} / C {out.timings.c_step_ms:.0f} / vis {out.timings.visual_ms:.0f})"
            )
        else:
            exit_code[0] = 1
            status_lbl.configure(bg="#5c1620", fg="#ffe5e8")
            status_var.set(
                f"HALTED [{out.failure_kind}] step {out.step_index} ({out.action}): {out.failure_detail}\n"
                f"Bundle: {out.bundle_dir}\nReplay: {out.repro_cmd}"
            )
            print(f"\nPARITY DISCREPANCY HALT [{out.failure_kind}] at step {out.step_index} ({out.action})")
            print(f"Detail: {out.failure_detail}")
            print(f"Bundle: {out.bundle_dir}")
            print(f"Replay: {out.repro_cmd}")

    boot = sess.last_outcome
    assert boot is not None
    _render_screens(boot)

    KEYSYM_TO_ACTION: dict[str, str] = {
        "Up": "up", "w": "up", "W": "up",
        "Down": "down", "s": "down", "S": "down",
        "Left": "left", "a": "left", "A": "left",
        "Right": "right", "d": "right", "D": "right",
        "z": "a", "Z": "a", "j": "a", "J": "a",
        "x": "b", "X": "b", "k": "b", "K": "b", "BackSpace": "b",
        "Return": "start", "space": "start",
        "Tab": "select",
        "1": "b+up",
        "2": "start+left+b",
        "3": "start+a+b",
    }

    def _render_anim_pair(c_fb: np.ndarray, a_fb: np.ndarray) -> None:
        c_img = ImageTk.PhotoImage(Image.fromarray(c_fb, mode="RGB").resize((PANEL_W, PANEL_H), resample=0))
        a_img = ImageTk.PhotoImage(Image.fromarray(a_fb, mode="RGB").resize((PANEL_W, PANEL_H), resample=0))
        photo_refs["c"] = c_img
        photo_refs["a"] = a_img
        c_lbl.configure(image=c_img)
        a_lbl.configure(image=a_img)
        root.update_idletasks()
        root.update()

    def _on_key(event: tk.Event) -> None:
        ks = event.keysym
        if ks in ("Escape", "q", "Q"):
            root.destroy()
            return
        if ks in ("v", "V") and not sess.halted:
            idx = (vis_cycle.index(sess.policy.visual_mode) + 1) % len(vis_cycle)
            sess.policy = ps.ComparisonPolicy(visual_mode=vis_cycle[idx])
            header.configure(
                text=(
                    f"PAIRED DETERMINISTIC PARITY (DEFAULT DEV MODE)  |  Seed: 0x{sess.seed:04X}  |  "
                    f"Visuals: {sess.policy.visual_mode}  |  Audio compared: no"
                )
            )
            return
        if ks in ("F5", "p", "P") and not sess.halted:
            bdir = sess.save_diagnostic_bundle()
            status_var.set(f"Saved manual replayable snapshot bundle -> {bdir}")
            return
        if sess.halted or busy[0]:
            return

        act = KEYSYM_TO_ACTION.get(ks)
        if act is None:
            return
        busy[0] = True
        try:
            out = sess.step(act, on_frame_pair=_render_anim_pair)
            _render_screens(out)
        finally:
            busy[0] = False

    root.bind("<KeyPress>", _on_key)
    root.focus_force()
    root.mainloop()

    lat = sess.latency_summary()
    print(
        f"Paired session closed: steps={sess.step_count}, halted={sess.halted}, "
        f"visual_tiers={sess.visual_tier_counts}, latency={lat}"
    )
    return exit_code[0]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Cave Noire default paired deterministic dual-parity development launcher."
    )
    parser.add_argument(
        "--mode",
        choices=ALL_MODES,
        default="paired",
        help="Launch mode (default: paired deterministic dual parity)",
    )
    parser.add_argument("--seed", type=parse_seed, default=ps.DEFAULT_SEED, help="Initial uint16 RNG seed (default: 0x1991)")
    parser.add_argument(
        "--visuals",
        choices=("fast", "full", "off"),
        default="fast",
        help="Visual comparison policy (default: fast)",
    )
    parser.add_argument("--sram", type=str, default=None, help="Optional initial 512-byte SRAM file for both paired ROMs")
    parser.add_argument("--script", type=str, default=None, help="Comma/space-separated action list or file path for non-interactive paired run")
    parser.add_argument("--replay", type=str, default=None, help="Replay a saved failure/snapshot bundle directory or repro.json")
    parser.add_argument(
        "--allow-identity-mismatch",
        "--diagnostic-override",
        dest="allow_identity_mismatch",
        action="store_true",
        help="Explicit diagnostic override: allow --replay when ROM/symbol hashes differ from the bundle (or for legacy bundles missing hashes)",
    )
    parser.add_argument(
        "--expect-divergence",
        action="store_true",
        help="With --replay, exit 0 ONLY on an identity-verified EXACT_REPRODUCTION (matching step, action, kind, and normalized divergence signature)",
    )
    parser.add_argument("--tui", action="store_true", help="Use terminal keyboard mode instead of the side-by-side Tk window")
    parser.add_argument("--mute", action="store_true", help="Mute audio in explicit standalone diagnostic modes")
    parser.add_argument("--asm-rom", type=str, default=None, help="Override ASM ROM path")
    parser.add_argument("--c-rom", type=str, default=None, help="Override C ROM path")
    parser.add_argument("--c-noi", type=str, default=None, help="Override C .noi symbol file path")
    parser.add_argument("--failure-root", type=str, default=None, help="Override failure bundle output directory")
    parser.add_argument("--label", type=str, default=None, help="Session label prefix for saved failure bundles")
    parser.add_argument("--quiet", action="store_true", help="Reduce per-step stdout in scripted mode")
    args = parser.parse_args(argv)

    failure_root = Path(args.failure_root) if args.failure_root else th.FAILURE_ROOT

    if args.replay:
        try:
            rep = ps.replay_paired_bundle(
                Path(args.replay),
                override_asm_rom=Path(args.asm_rom) if args.asm_rom else None,
                override_c_rom=Path(args.c_rom) if args.c_rom else None,
                override_c_noi=Path(args.c_noi) if args.c_noi else None,
                allow_identity_mismatch=args.allow_identity_mismatch,
                failure_root=failure_root,
            )
        except (ps.ReplayIdentityError, FileNotFoundError, th.RngInstrumentationError, th.RngLogOverflowError, ValueError) as exc:
            print(f"REPLAY ERROR (fail-closed): {exc}", file=sys.stderr)
            return 1

        id_rep = rep["identity_report"]
        print(
            f"Replay identity: {id_rep['status']} "
            f"(identity_verified={id_rep['identity_verified']}, override_used={id_rep['override_used']})"
        )
        if id_rep["mismatches"]:
            print(f"Identity mismatches (DIAGNOSTIC OVERRIDE): {id_rep['mismatches']}")
        if id_rep["missing_identities"]:
            print(f"Missing recorded identities (LEGACY/INCOMPLETE): {id_rep['missing_identities']}")
        if id_rep["git_commit_differs"]:
            print(
                f"Note: git commit differs from bundle "
                f"(recorded={id_rep['expected'].get('git_commit')}, current={id_rep['git_commit_current']})"
            )

        print(
            f"Replay result: match={rep['match_classification']}, ok={rep['ok']}, "
            f"reproduced_exact={rep['reproduced_exact']}, signature_matched={rep['signature_matched']}, "
            f"steps={rep['steps_executed']}"
        )
        if rep.get("expected_signature") is not None or rep.get("actual_signature") is not None:
            print(f"Expected signature ({rep.get('signature_source')}): {rep.get('expected_signature')}")
            print(f"Actual signature:   {rep.get('actual_signature')}")
        elif rep.get("actual_divergence"):
            print(f"Actual divergence:   {rep['actual_divergence']}")
        if args.expect_divergence:
            return 0 if rep["reproduced_exact"] else 1
        return 0 if rep["ok"] else 1

    resolved = resolve_mode_roms(args.mode, args.asm_rom, args.c_rom, args.c_noi)
    if resolved["mode"] != "paired":
        return _run_standalone_diagnostic(Path(resolved["rom"]), str(resolved["label"]), mute=args.mute)

    init_sram = Path(args.sram).read_bytes() if args.sram else None
    policy = ps.ComparisonPolicy(visual_mode=args.visuals)

    try:
        with ps.PairedParitySession(
            seed=args.seed,
            policy=policy,
            asm_rom_path=Path(resolved["asm_rom"]),
            c_rom_path=Path(resolved["c_rom"]),
            c_noi_path=Path(resolved["c_noi"]),
            initial_sram=init_sram,
            session_label=args.label,
            failure_root=failure_root,
        ) as sess:
            if args.script is not None:
                actions = _parse_script_actions(args.script)
                return _run_scripted(sess, actions, quiet=args.quiet)
            if args.tui:
                return _run_tui_interactive(sess)
            return _run_tk_interactive(sess)
    except (FileNotFoundError, th.RngInstrumentationError, th.RngLogOverflowError, ValueError) as exc:
        print(f"ERROR (fail-closed): {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
