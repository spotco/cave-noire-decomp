#!/usr/bin/env python3
"""Compile and run all native C99 test binaries + native_trace_runner under ASan + UBSan.

Supports:
  1. Native host GCC/Clang when `-fsanitize=address,undefined` links cleanly.
  2. Transparent WSL Ubuntu GCC fallback on Windows hosts whose MinGW GCC lacks
     libasan/libubsan (never silently skips — fails loudly if neither is available).

Usage:
    python tools/run_sanitizers.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
C_SRC = REPO_ROOT / "c_src"
ROM_PATH = REPO_ROOT / "src" / "game.gb"

SAN_FLAGS = [
    "-std=c99",
    "-Wall",
    "-Wextra",
    "-Werror",
    "-O1",
    "-g",
    "-fno-omit-frame-pointer",
    "-fsanitize=address,undefined",
    "-fno-sanitize-recover=all",
    "-I.",
]

TARGETS = [
    ("test_menu_logic", ["tests/test_menu_logic.c", "menu_logic.c"]),
    ("test_dungeon_engine", ["tests/test_dungeon_engine.c", "dungeon_engine.c", "menu_logic.c"]),
    ("test_player_world", ["tests/test_player_world.c", "player_world.c", "dungeon_engine.c", "menu_logic.c"]),
    (
        "test_combat_items_sram",
        [
            "tests/test_combat_items_sram.c",
            "combat_monsters.c",
            "items_sram.c",
            "game_turn.c",
            "player_world.c",
            "dungeon_engine.c",
            "menu_logic.c",
        ],
    ),
    (
        "test_portable_contract",
        [
            "tests/test_portable_contract.c",
            "cn_data.c",
            "cn_core.c",
            "cn_native_backend.c",
            "combat_monsters.c",
            "items_sram.c",
            "game_turn.c",
            "player_world.c",
            "dungeon_engine.c",
            "menu_logic.c",
        ],
    ),
    (
        "headless_consumer",
        [
            "examples/headless_consumer.c",
            "cn_data.c",
            "cn_core.c",
            "cn_native_backend.c",
            "combat_monsters.c",
            "items_sram.c",
            "game_turn.c",
            "player_world.c",
            "dungeon_engine.c",
            "menu_logic.c",
        ],
    ),
    (
        "cave_noire_tui",
        [
            "frontend/cn_tui.c",
            "cn_data.c",
            "cn_core.c",
            "cn_native_backend.c",
            "combat_monsters.c",
            "items_sram.c",
            "game_turn.c",
            "player_world.c",
            "dungeon_engine.c",
            "menu_logic.c",
        ],
    ),
    (
        "test_fuzz_invariants",
        [
            "tests/test_fuzz_invariants.c",
            "combat_monsters.c",
            "items_sram.c",
            "game_turn.c",
            "player_world.c",
            "dungeon_engine.c",
            "menu_logic.c",
        ],
    ),
    (
        "test_ai_player",
        [
            "tests/test_ai_player.c",
            "cn_ai.c",
            "cn_data.c",
            "cn_core.c",
            "cn_native_backend.c",
            "combat_monsters.c",
            "items_sram.c",
            "game_turn.c",
            "player_world.c",
            "dungeon_engine.c",
            "menu_logic.c",
        ],
    ),
    (
        "native_trace_runner",
        [
            "tests/native_trace_runner.c",
            "combat_monsters.c",
            "items_sram.c",
            "game_turn.c",
            "player_world.c",
            "dungeon_engine.c",
            "menu_logic.c",
        ],
    ),
]

TRACE_SMOKE_SCRIPT = (
    "init_floor 1 1 1 0x0105\n"
    "step up\n"
    "step up\n"
    "step up\n"
    "step a\n"
)


def _to_wsl_path(p: Path) -> str:
    s = str(p.resolve())
    if len(s) >= 2 and s[1] == ":":
        drive = s[0].lower()
        rest = s[2:].replace("\\", "/")
        return f"/mnt/{drive}{rest}"
    return s.replace("\\", "/")


def _probe_host_cc() -> str | None:
    for cand in ("clang", "gcc"):
        cc = shutil.which(cand)
        if not cc:
            continue
        with tempfile.TemporaryDirectory(prefix="cn_san_probe_") as td:
            out = Path(td) / "probe"
            proc = subprocess.run(
                [cc, "-x", "c", *SAN_FLAGS, "-o", str(out), "-"],
                input="int main(void){return 0;}\n",
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                check=False,
            )
            if proc.returncode == 0:
                return cc
    return None


def _run_native_host(cc: str) -> int:
    san_dir = C_SRC / "build" / "san"
    san_dir.mkdir(parents=True, exist_ok=True)
    print(f"Running native ASan+UBSan via host compiler: {cc}")
    env = dict(os.environ)
    env["ASAN_OPTIONS"] = "detect_leaks=1:halt_on_error=1"
    env["UBSAN_OPTIONS"] = "print_stacktrace=1:halt_on_error=1"

    for name, srcs in TARGETS:
        exe = san_dir / (name + (".exe" if os.name == "nt" else ""))
        cmd = [cc, *SAN_FLAGS, "-o", str(exe), *srcs]
        p = subprocess.run(cmd, cwd=str(C_SRC), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if p.returncode != 0:
            print(f"FAIL [SAN-BUILD] {name}:\n{p.stdout}")
            return 1

    for name, _ in TARGETS:
        exe = san_dir / (name + (".exe" if os.name == "nt" else ""))
        if name == "native_trace_runner":
            p = subprocess.run(
                [str(exe), str(ROM_PATH)],
                input=TRACE_SMOKE_SCRIPT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            if p.returncode != 0 or len(p.stdout.strip().splitlines()) != 5:
                print(f"FAIL [SAN-RUN  ] {name}: rc={p.returncode}\n{p.stderr}")
                return 1
            print(f"  PASS [SAN-RUN  ] {name} (ASan+UBSan, 5 snapshots clean)")
        elif name == "cave_noire_tui":
            p = subprocess.run(
                [str(exe), str(ROM_PATH), "--banks-only", "--no-save", "--script", "-", "--trace-json"],
                input=TRACE_SMOKE_SCRIPT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            if p.returncode != 0 or len(p.stdout.strip().splitlines()) != 5:
                print(f"FAIL [SAN-RUN  ] {name}: rc={p.returncode}\n{p.stderr}")
                return 1
            print(f"  PASS [SAN-RUN  ] {name} (ASan+UBSan, 5 snapshots clean)")
        else:
            p = subprocess.run([str(exe), str(ROM_PATH)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
            if p.returncode != 0:
                print(f"FAIL [SAN-RUN  ] {name}:\n{p.stdout}")
                return 1
            print(f"  PASS [SAN-RUN  ] {name} (ASan+UBSan): {p.stdout.strip()}")

    print(f"[native_c_sanitizers] passed={len(TARGETS)} (ASan+UBSan), failed=0")
    return 0


def _run_via_wsl() -> int:
    if not shutil.which("wsl"):
        print("FAIL [SAN-ENV  ] Host compiler lacks libasan/libubsan and WSL is unavailable.")
        return 1

    wsl_csrc = _to_wsl_path(C_SRC)
    wsl_rom = _to_wsl_path(ROM_PATH)
    flags_str = " ".join(SAN_FLAGS)

    lines = [
        "set -euo pipefail",
        f"cd '{wsl_csrc}'",
        "CC=$(command -v gcc || command -v clang)",
        'echo "Running native ASan+UBSan via WSL: $($CC --version | head -n 1)"',
        "TMP_SAN=$(mktemp -d /tmp/cn_san.XXXXXX)",
        'trap "rm -rf \"$TMP_SAN\"" EXIT',
        "export ASAN_OPTIONS=detect_leaks=1:halt_on_error=1",
        "export UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1",
    ]
    for name, srcs in TARGETS:
        src_str = " ".join(srcs)
        lines.append(f'$CC {flags_str} -o "$TMP_SAN/{name}" {src_str}')
    for name, _ in TARGETS:
        if name == "native_trace_runner":
            lines.append(
                f'OUT=$(printf "{TRACE_SMOKE_SCRIPT.replace(chr(10), "\\n")}" | "$TMP_SAN/{name}" "{wsl_rom}")'
            )
            lines.append('CNT=$(printf "%s\n" "$OUT" | wc -l)')
            lines.append('test "$CNT" -eq 5')
            lines.append(f'echo "  PASS [SAN-RUN  ] {name} (ASan+UBSan, $CNT snapshots clean)"')
        elif name == "cave_noire_tui":
            lines.append(
                f'OUT=$(printf "{TRACE_SMOKE_SCRIPT.replace(chr(10), "\\n")}" | "$TMP_SAN/{name}" "{wsl_rom}" --banks-only --no-save --script - --trace-json)'
            )
            lines.append('CNT=$(printf "%s\n" "$OUT" | wc -l)')
            lines.append('test "$CNT" -eq 5')
            lines.append(f'echo "  PASS [SAN-RUN  ] {name} (ASan+UBSan, $CNT snapshots clean)"')
        else:
            lines.append(f'RES=$("$TMP_SAN/{name}" "{wsl_rom}")')
            lines.append(f'echo "  PASS [SAN-RUN  ] {name} (ASan+UBSan): $RES"')
    lines.append(f'echo "[native_c_sanitizers] passed={len(TARGETS)} (ASan+UBSan), failed=0"')

    script = "\n".join(lines) + "\n"
    proc = subprocess.run(
        ["wsl", "bash", "-s"],
        input=script.encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    print(proc.stdout.decode("utf-8", errors="replace").rstrip())
    return proc.returncode


def main() -> int:
    cc = _probe_host_cc()
    if cc is not None:
        return _run_native_host(cc)
    if os.name == "nt":
        return _run_via_wsl()
    print("FAIL [SAN-ENV  ] No host compiler with -fsanitize=address,undefined support found.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
