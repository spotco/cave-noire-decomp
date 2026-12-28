#!/usr/bin/env python3
"""Baseline Native C99 Line & Branch Coverage + Differential Coverage Matrix (Step 3.4.5B).

Compiles the portable C99 core and all 4 native unit test suites in a disposable
temporary directory with GCC `--coverage`, runs them against `src/game.gb`, and
summarizes per-file line & branch coverage plus top uncovered functions/areas via
`gcov -b --json-format`.

Explicitly does NOT impose a 100% threshold and does NOT equate line/branch
coverage with behavioral parity against the ASM oracle.

Usage:
    python tools/report_coverage.py [--json scratch/coverage_baseline.json]
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
C_SRC = REPO_ROOT / "c_src"
ROM_PATH = REPO_ROOT / "src" / "game.gb"

PORTABLE_CORE_FILES = (
    "menu_logic.c",
    "dungeon_engine.c",
    "player_world.c",
    "combat_monsters.c",
    "items_sram.c",
    "game_turn.c",
    "cn_data.c",
    "cn_core.c",
    "cn_native_backend.c",
    "dungeon_common.h",
)

# Shared core object compilation so .gcda counters accumulate across all native suites
CORE_UNITS = (
    "menu_logic.c",
    "dungeon_engine.c",
    "player_world.c",
    "combat_monsters.c",
    "items_sram.c",
    "game_turn.c",
    "cn_data.c",
    "cn_core.c",
    "cn_native_backend.c",
)

TEST_SUITES = (
    ("test_menu_logic", "tests/test_menu_logic.c", ("menu_logic.o",)),
    ("test_dungeon_engine", "tests/test_dungeon_engine.c", ("dungeon_engine.o", "menu_logic.o")),
    ("test_player_world", "tests/test_player_world.c", ("player_world.o", "dungeon_engine.o", "menu_logic.o")),
    (
        "test_combat_items_sram",
        "tests/test_combat_items_sram.c",
        (
            "combat_monsters.o",
            "items_sram.o",
            "game_turn.o",
            "player_world.o",
            "dungeon_engine.o",
            "menu_logic.o",
        ),
    ),
    (
        "test_portable_contract",
        "tests/test_portable_contract.c",
        (
            "cn_data.o",
            "cn_core.o",
            "cn_native_backend.o",
            "combat_monsters.o",
            "items_sram.o",
            "game_turn.o",
            "player_world.o",
            "dungeon_engine.o",
            "menu_logic.o",
        ),
    ),
)

# Honest inventory of gameplay behaviors vs. current differential test coverage.
BEHAVIOR_DIFF_MATRIX: tuple[tuple[str, str, str], ...] = (
    ("Guild / Quest Select / Level / Confirm / CharSheet", "EQUIV (ASM vs GB_C)", "step3_1_oracle_diff"),
    ("Starting tree-blessing inventory ($6750) & item_pool", "EQUIV (ASM vs GB_C)", "step3_4_combat_items (S1)"),
    ("Procedural floor generation (rooms, exits, dark, warps, overlays)", "EQUIV (ASM vs GB_C)", "step3_2_dungeon (curated + --stress)"),
    ("Floor monster spawning (slot, class, room, row, col, hp)", "EQUIV (ASM vs GB_C)", "step3_4_combat_items (S2)"),
    ("Open-floor movement, facing & Tarantula approach", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "diff_foundation (S1-S4)"),
    ("Approach auto-target lock-on ($C125=7) & first-strike", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "diff_foundation (S2), step3_4 (S3)"),
    ("Wall-bump monster-turn consumption ($C126=7 -> $C10A=2)", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "diff_foundation (S3), step3_3 (S1)"),
    ("Dungeon A/B controls (A=Item Menu, B=Wait) & B+Dir priority", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "diff_foundation (S1, S3, S6)"),
    ("Cross-room open-corridor transition & room-entry mercy ($C25F)", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "diff_foundation (S4), step3_3 (S1)"),
    ("Poison 5-turn / 4-HP timing ($33B6+$0B46)", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "diff_foundation (S5) + UNIT"),
    ("Stairs descent & floor advancement", "EQUIV (ASM vs GB_C); poison tick UNIT", "step3_3_player_world (S1) + UNIT"),
    ("Live melee CalculateDamage formula (table 0, matched seed)", "EQUIV (ASM vs GB_C)", "step3_4_combat_items (S3)"),
    ("Two-stage Item Menu ($C125=2/3 Use/Drop/Close), drop equip & no-op guard", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5e_items_world (E1-E2), diff S7"),
    ("Stat/utility items: Heal/Heal-B, Antidote, Attack, Defense, Cloak, Lamplit, Orb scan", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5e_items_world (E3), diff S7, step3_4 (S4)"),
    ("Spell items: Fire ($03), 2x2 Faigaa ($0E), room-scoped Change ($13)", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5e_items_world (E4), step3_4 (S4)"),
    ("Stairs ($04) + max_floor boundary & Boulder ($05) hole/bevel/block", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5e_items_world (E5)"),
    ("Flight ($0C) monster rejection & landing hazards (Crumble/Hole/Lava)", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5e_items_world (E6)"),
    ("Crumble collapse ($1F->$0F->$0E), stay-fall, Hole $1E & Cracks $1D/$23", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5e_items_world (E7)"),
    ("Fairy rescue ($14+$22): cage, fog reveal, poison cure, room clear, budget", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5e_items_world (E8)"),
    ("Orb progress ($C16C) & live-count Exit Door ($11) lock/re-lock on drop", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5e_items_world (E9)"),
    ("Chest ($1A) 2-step open & pickups ($06 Luck, $12 HP-Up, $18 Sword, $10 Gold-A)", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5e_items_world (E10)"),
    ("Secret passage carving (!! warning + carve) & Warps (clear + monster-blocked)", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5e_items_world (E11), step3_3 (S3-S4)"),
    ("Stairs descent ($10) poison tick without buff tick (3.4.5C overlap)", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5e_items_world (E12) + UNIT"),
    ("Room-entry mercy ($C25F) live combat cap (1 HP cap on entry, uncapped next turn)", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5g_stress_edges (G3), diff S4 + UNIT"),
    ("All 26 monster AI classes (2..27), all 4 footprints & explicit reactive AI (Chaser/Skittish/Charger)", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5d_monsters (S1), step3_4_5g_stress_edges (G2) + UNIT"),
    ("Live surviving Mimic (cls 25) wake & immediate same-turn retaliation", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5g_stress_edges (G1), step3_4_5d (S5) + UNIT"),
    ("Live buff combat: Cloak ($0A) stealth, Attack ($08) & Defense ($09)", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5g_stress_edges (G4a-G4b) + UNIT"),
    ("Multi-tile death drops ($5F62 pat=1/2/3) & death light/dark fx ($5F96 fx=1/2 lit+dark)", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5g_stress_edges (G5a-G5b) + UNIT"),
    ("Multi-turn combat: Sword+2, low-HP table 1, Shield+5 2*atk<def, DEF=99, passive cls 23", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5d_monsters (S2-S4) + UNIT"),
    ("Combat tables 0..6 & damage modes 0/1/2/3", "UNIT (all 7 tables/4 modes) + 3-way EQUIV (tables 0/1/2/6)", "test_combat_items_sram (S8), step3_4_5d/g"),
    ("Boulder ($05) on Lava/Crack/Wall/Monster, Stairs/Key rejections, Gold-B ($11) pickup", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5g_stress_edges (G6a-G6c) + UNIT"),
    ("Drop-on-full-overlay table (C 64 slots vs ASM 128 slots)", "UNIT ONLY (capacity diff documented)", "test_combat_items_sram (9g)"),
    ("Longer varied multi-turn traces across all 4 quests (0 mid-scenario RNG overrides)", "EQUIV 3-way (ASM vs GB_C vs NATIVE_C)", "step3_4_5g_stress_edges (G7 Q1-Q4)"),
    ("Native randomized invariant fuzzing (120,000 reproducible actions under ASan+UBSan)", "NATIVE ASan+UBSan FUZZ (det hash verified)", "test_fuzz_invariants, native_c_sanitizers"),
    ("Bidirectional ASM <-> C SRAM interop, Master Clear (0x0B), cursor & counters", "EQUIV (ASM vs GB_C, 512/512 nibbles) + UNIT", "step3_4_5f_persistence (F1, F4-F6)"),
    ("Config Submenu ($67B0 Exit/Rename/Erase), Avatar & Name Entry ($6300)", "EQUIV (ASM vs GB_C) + UNIT", "step3_4_5f_persistence (F2-F3), test_menu_logic"),
    ("Portable Core Contract (`cn_core.h`/`cn_data.h`): views, events, overflow, save, isolation", "UNIT+SAN (native) + GB_C consumer (all 18 suites)", "test_portable_contract, headless_consumer"),
)


def _find_tools() -> tuple[str, str, dict[str, str]]:
    env = dict(os.environ)
    msys_bin = Path("C:/msys64/ucrt64/bin")
    if os.name == "nt" and msys_bin.exists():
        env["PATH"] = str(msys_bin) + os.pathsep + env.get("PATH", "")
    cc = shutil.which("gcc", path=env.get("PATH"))
    gcov = shutil.which("gcov", path=env.get("PATH"))
    if not cc or not gcov:
        raise RuntimeError("gcc and gcov are required for native coverage reporting")
    return cc, gcov, env


def _load_gcov_json(gcov_exe: str, work_dir: Path, obj_name: str, env: dict[str, str]) -> dict[str, Any]:
    proc = subprocess.run(
        [gcov_exe, "--branch-probabilities", "--json-format", "--stdout", obj_name],
        cwd=str(work_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip().startswith("{"):
        return json.loads(proc.stdout)
    # Fallback for gcov versions writing .gcov.json.gz
    proc2 = subprocess.run(
        [gcov_exe, "--branch-probabilities", "--json-format", obj_name],
        cwd=str(work_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if proc2.returncode != 0:
        raise RuntimeError(f"gcov failed on {obj_name}: {proc2.stderr.strip()}")
    gz = work_dir / f"{obj_name}.gcov.json.gz"
    if not gz.exists():
        cands = list(work_dir.glob(f"{Path(obj_name).stem}*.gcov.json.gz"))
        if not cands:
            raise RuntimeError(f"Expected gcov JSON output for {obj_name}, found none")
        gz = cands[0]
    with gzip.open(gz, "rt", encoding="utf-8") as fp:
        return json.load(fp)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate baseline native C line & branch coverage report.")
    parser.add_argument("--json", type=Path, default=None, help="Optional path to write JSON coverage report")
    args = parser.parse_args()

    cc, gcov_exe, env = _find_tools()
    exe_ext = ".exe" if os.name == "nt" else ""

    with tempfile.TemporaryDirectory(prefix="cn_cov_") as td:
        work = Path(td) / "c_src"
        shutil.copytree(
            C_SRC,
            work,
            ignore=shutil.ignore_patterns("build", "gen", "*.gb", "*.ihx", "*.map", "*.noi", "*.sym", "*.cdb", "*.ram"),
        )

        # 1. Compile shared core objects with --coverage -O0
        for src in CORE_UNITS:
            obj = Path(src).stem + ".o"
            p = subprocess.run(
                [cc, "-std=c99", "-Wall", "-Wextra", "-Werror", "-O0", "--coverage", "-I.", "-c", "-o", obj, src],
                cwd=str(work),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            if p.returncode != 0:
                print(f"ERROR compiling {src} with --coverage:\n{p.stdout}")
                return 1

        # 2. Link & run all 4 native suites so .gcda accumulates across the entire suite
        for name, tsrc, objs in TEST_SUITES:
            exe = f"{name}{exe_ext}"
            p = subprocess.run(
                [cc, "-std=c99", "-Wall", "-Wextra", "-Werror", "-O0", "--coverage", "-I.", "-o", exe, tsrc, *objs],
                cwd=str(work),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            if p.returncode != 0:
                print(f"ERROR linking {name}:\n{p.stdout}")
                return 1
            r = subprocess.run(
                [str(work / exe), str(ROM_PATH)],
                cwd=str(work),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            if r.returncode != 0:
                print(f"ERROR running {name} under coverage:\n{r.stdout}")
                return 1

        # 3. Collect per-file line, branch & function coverage via gcov JSON
        file_stats: dict[str, dict[str, Any]] = {}
        for src in CORE_UNITS:
            obj = Path(src).stem + ".o"
            data = _load_gcov_json(gcov_exe, work, obj, env)
            for fobj in data.get("files", []):
                fname = Path(fobj["file"]).name
                if fname not in PORTABLE_CORE_FILES:
                    continue
                st = file_stats.setdefault(
                    fname,
                    {"lines": {}, "branches": {}, "functions": {}},
                )
                for ln in fobj.get("lines", []):
                    lno = int(ln["line_number"])
                    cnt = int(ln["count"])
                    st["lines"][lno] = max(st["lines"].get(lno, 0), cnt)
                    for bidx, br in enumerate(ln.get("branches", [])):
                        bkey = (lno, bidx)
                        bcnt = int(br.get("count", 0))
                        st["branches"][bkey] = max(st["branches"].get(bkey, 0), bcnt)
                for fn in fobj.get("functions", []):
                    fn_name = fn.get("demangled_name") or fn.get("name", "?")
                    ec = int(fn.get("execution_count", 0))
                    prev = st["functions"].get(fn_name)
                    if prev is None or ec > prev["execution_count"]:
                        st["functions"][fn_name] = {
                            "execution_count": ec,
                            "start_line": int(fn.get("start_line", 0)),
                            "end_line": int(fn.get("end_line", 0)),
                        }

    # 4. Print clean baseline report
    print("\n=== Baseline Native C99 Line & Branch Coverage (Informational — Not a Parity Gate) ===")
    print(f"{'FILE':20s} {'LINES':14s} {'LINE%':7s} {'BRANCHES':14s} {'BR%':7s} {'UNCOV_FNS'}")
    print("-" * 88)

    tot_l_hit = tot_l_all = tot_b_hit = tot_b_all = 0
    report_files: list[dict[str, Any]] = []

    for fname in PORTABLE_CORE_FILES:
        st = file_stats.get(fname)
        if not st:
            continue
        l_all = len(st["lines"])
        l_hit = sum(1 for v in st["lines"].values() if v > 0)
        b_all = len(st["branches"])
        b_hit = sum(1 for v in st["branches"].values() if v > 0)
        tot_l_hit += l_hit
        tot_l_all += l_all
        tot_b_hit += b_hit
        tot_b_all += b_all

        l_pct = (100.0 * l_hit / l_all) if l_all else 0.0
        b_pct = (100.0 * b_hit / b_all) if b_all else 0.0

        uncov_fns = [
            f"{fn}(L{info['start_line']})"
            for fn, info in sorted(st["functions"].items(), key=lambda kv: kv[1]["start_line"])
            if info["execution_count"] == 0
        ]
        uncov_lines = sorted(lno for lno, c in st["lines"].items() if c == 0)

        print(
            f"{fname:20s} {l_hit:4d}/{l_all:<9d} {l_pct:5.1f}%  "
            f"{b_hit:4d}/{b_all:<9d} {b_pct:5.1f}%  "
            f"{', '.join(uncov_fns[:4]) if uncov_fns else 'none'}"
        )
        report_files.append({
            "file": fname,
            "lines_hit": l_hit,
            "lines_total": l_all,
            "line_pct": round(l_pct, 2),
            "branches_hit": b_hit,
            "branches_total": b_all,
            "branch_pct": round(b_pct, 2),
            "uncovered_functions": uncov_fns,
            "uncovered_line_count": len(uncov_lines),
            "sample_uncovered_lines": uncov_lines[:20],
        })

    tot_lp = (100.0 * tot_l_hit / tot_l_all) if tot_l_all else 0.0
    tot_bp = (100.0 * tot_b_hit / tot_b_all) if tot_b_all else 0.0
    print("-" * 88)
    print(
        f"{'TOTAL':20s} {tot_l_hit:4d}/{tot_l_all:<9d} {tot_lp:5.1f}%  "
        f"{tot_b_hit:4d}/{tot_b_all:<9d} {tot_bp:5.1f}%"
    )

    print("\n=== Gameplay Behavior Differential Coverage Matrix ===")
    print(f"{'BEHAVIOR':56s} {'STATUS':42s} {'SUITE / STEP'}")
    print("-" * 124)
    for beh, status, ref in BEHAVIOR_DIFF_MATRIX:
        print(f"{beh:56s} {status:42s} {ref}")

    print(
        "\nNOTE: Coverage is a baseline diagnostic only (no 100% threshold imposed). "
        "High line/branch coverage does NOT imply behavioral equivalence with src/game.gb."
    )

    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(
                {
                    "summary": {
                        "lines_hit": tot_l_hit,
                        "lines_total": tot_l_all,
                        "line_pct": round(tot_lp, 2),
                        "branches_hit": tot_b_hit,
                        "branches_total": tot_b_all,
                        "branch_pct": round(tot_bp, 2),
                    },
                    "files": report_files,
                    "behavior_differential_matrix": [
                        {"behavior": b, "status": s, "reference": r}
                        for b, s, r in BEHAVIOR_DIFF_MATRIX
                    ],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(f"Wrote JSON coverage report: {args.json}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
