#!/usr/bin/env python3
"""Initial Disposable-Copy Mutation-Testing Harness for Cave Noire Native C99 Core (Step 3.4.5B).

Copies `c_src/` into a disposable temporary workspace (never modifying tracked files),
applies curated behavioral mutations one at a time, compiles a disposable native binary,
and verifies the test suite KILLS every curated mutation.

Also includes a historical sensitivity demonstration reproducing the pre-3.4.5B
tautological Mimic assertion (`m.stats.hp <= 10u`), confirming that the Mimic attack
mutation *survived* the old weak assertion and is *killed* by the hardened suite.

Usage:
    python tools/run_mutation_tests.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_harness as th  # noqa: E402

C_SRC = th.REPO_ROOT / "c_src"
ROM_PATH = th.ASM_ROM_PATH

COMBAT_SRCS = [
    "tests/test_combat_items_sram.c",
    "combat_monsters.c",
    "items_sram.c",
    "game_turn.c",
    "player_world.c",
    "dungeon_engine.c",
    "menu_logic.c",
]


@dataclass(frozen=True)
class MutationSpec:
    name: str
    rel_path: str
    target: str
    replacement: str
    description: str


CURATED_MUTATIONS: tuple[MutationSpec, ...] = (
    MutationSpec(
        name="mimic_no_attack_after_waking",
        rel_path="combat_monsters.c",
        target="if (ms->class_id == 25u && ms->anim_state == 6u && ms->hp == ms->extra_state) {",
        replacement="if (ms->class_id == 25u) {",
        description="Prevents Mimics (class 25) from ever attacking even after taking damage and waking.",
    ),
    MutationSpec(
        name="damage_ignore_def99_immunity",
        rel_path="combat_monsters.c",
        target="if (def >= 99u) {\n                return 0u;\n            }",
        replacement="if (def >= 250u) {\n                return 0u;\n            }",
        description="Disables DEF>=99 melee immunity check in combat_calculate_damage().",
    ),
    MutationSpec(
        name="poison_no_hp_loss",
        rel_path="items_sram.c",
        target="if (m->stats.hp > 1u) {\n                m->stats.hp--;",
        replacement="if (m->stats.hp > 99u) {\n                m->stats.hp--;",
        description="Prevents poison status tick from reducing player HP.",
    ),
    MutationSpec(
        name="sram_magic_byte_corrupted",
        rel_path="items_sram.c",
        target="    sram_write_quest_unlock(m, buf);\n    buf[0x000] = 0x01u;",
        replacement="    sram_write_quest_unlock(m, buf);\n    buf[0x000] = 0x02u;",
        description="Corrupts Konami SRAM initialization magic byte at $A000 in sram_serialize().",
    ),
    MutationSpec(
        name="chaser_wrong_target_sign",
        rel_path="combat_monsters.c",
        target="tr = (int16_t)m->dungeon.player_row - (int16_t)PFACE_DR[f];\n    tc = (int16_t)m->dungeon.player_col - (int16_t)PFACE_DC[f];",
        replacement="tr = (int16_t)m->dungeon.player_row + (int16_t)PFACE_DR[f];\n    tc = (int16_t)m->dungeon.player_col + (int16_t)PFACE_DC[f];",
        description="Reintroduces pre-3.4.5D bug where chasers (2, 20, 23) target ahead of player instead of behind ($7C00).",
    ),
    MutationSpec(
        name="diagonal_wrong_vectors",
        rel_path="combat_monsters.c",
        target="static const int8_t DIAG_DC[4] = { -1,  1,  1, -1 };",
        replacement="static const int8_t DIAG_DC[4] = {  1, -1, -1,  1 };",
        description="Reintroduces pre-3.4.5D bug with swapped diagonal vectors for class 10 ($7B53).",
    ),
    MutationSpec(
        name="fairy_rescue_missing_room_clear",
        rel_path="game_turn.c",
        target="if (ops->clear_monsters_room != NULL) {\n                (void)ops->clear_monsters_room(m, ops->rom);\n            }",
        replacement="if (ops->clear_monsters_room == NULL) {\n                (void)ops->clear_monsters_room(m, ops->rom);\n            }",
        description="Reintroduces pre-3.4.5E bug where Fairy Rescue ($14 Key) fails to clear active-room monsters ($4289).",
    ),
    MutationSpec(
        name="orb_exit_door_ignores_live_count",
        rel_path="player_world.c",
        target="if (d->quest_complete != 0u && d->quest_progress >= m->quest.quest_target) {",
        replacement="if (d->quest_complete != 0u) {",
        description="Reintroduces pre-3.4.5E bug where Exit Door ($11) stays unlocked after dropping Orbs below target ($36D5).",
    ),
    MutationSpec(
        name="flight_skips_landing_hazards",
        rel_path="items_sram.c",
        target="/* Signal coordinator to apply landing hazards (Hole/Lava/Crumble, Bank 1 $6902) */\n            out->code = ITEM_RES_FLIGHT_LANDED;",
        replacement="/* Signal coordinator to apply landing hazards (Hole/Lava/Crumble, Bank 1 $6902) */\n            out->code = ITEM_RES_DONE;",
        description="Reintroduces pre-3.4.5E bug where Flight ($0C) ignores Lava/Hole/Crumble hazards on landing ($5399->$6902).",
    ),
    MutationSpec(
        name="sram_master_clear_0b_clamped_to_10",
        rel_path="items_sram.c",
        target="        if (ul > MODEL_MASTER_CLEARED) ul = MODEL_MASTER_CLEARED;\n        m->quest.unlocked_level[i] = ul;",
        replacement="        if (ul > MODEL_MAX_LEVEL) ul = MODEL_MAX_LEVEL;\n        m->quest.unlocked_level[i] = ul;",
        description="Reintroduces pre-3.4.5F bug clamping Master Clear (0x0B) down to 10 in sram_load_quest_progress().",
    ),
    MutationSpec(
        name="clear_l10_fails_to_set_master_0b",
        rel_path="game_turn.c",
        target="        if (next > MODEL_MASTER_CLEARED) {\n            next = MODEL_MASTER_CLEARED;\n        }",
        replacement="        if (next > MODEL_MAX_LEVEL) {\n            next = MODEL_MAX_LEVEL;\n        }",
        description="Reintroduces pre-3.4.5F bug where clearing Level 10 fails to write Master Clear (0x0B).",
    ),
    MutationSpec(
        name="fx2_death_skips_lit_floor_darkening",
        rel_path="combat_monsters.c",
        target="        } else if (fx == 2u) {\n            /* Exact Bank 1 $5ADC-$5B05 ($C258=1, $C125=$13): darkens ALL 80 tiles",
        replacement="        } else if (fx == 2u && d->is_dark_floor) {\n            /* Exact Bank 1 $5ADC-$5B05 ($C258=1, $C125=$13): darkens ALL 80 tiles",
        description="Reintroduces pre-3.4.5G bug where fx=2 monster death (cls 8/15) skips darkening lit floors.",
    ),
    MutationSpec(
        name="gold_pickup_skips_immediate_quest_complete",
        rel_path="game_turn.c",
        target="                    if ((p_ev == WORLD_EVENT_GOLD_PICKED_UP ||\n"
               "                         (p_ev == WORLD_EVENT_ITEM_PICKED_UP &&\n"
               "                          m->quest.quest_type == QUEST_ORB &&\n"
               "                          m->combat.pending_pickup_id == ITEM_ORB)) &&\n"
               "                        ops->check_quest_complete != NULL) {\n"
               "                        (void)ops->check_quest_complete(m, ops->rom);\n"
               "                    }",
        replacement="                    if ((p_ev == WORLD_EVENT_ITEM_PICKED_UP &&\n"
                    "                         m->quest.quest_type == QUEST_ORB &&\n"
                    "                         m->combat.pending_pickup_id == ITEM_ORB) &&\n"
                    "                        ops->check_quest_complete != NULL) {\n"
                    "                        (void)ops->check_quest_complete(m, ops->rom);\n"
                    "                    }",
        description="Reintroduces pre-3.4.5G bug where Gold pickup ($10/$11) fails to trigger quest_complete & Exit Door before POPUP_GOLD.",
    ),
    MutationSpec(
        name="orb_pickup_skips_immediate_quest_complete",
        rel_path="game_turn.c",
        target="                    if ((p_ev == WORLD_EVENT_GOLD_PICKED_UP ||\n"
               "                         (p_ev == WORLD_EVENT_ITEM_PICKED_UP &&\n"
               "                          m->quest.quest_type == QUEST_ORB &&\n"
               "                          m->combat.pending_pickup_id == ITEM_ORB)) &&\n"
               "                        ops->check_quest_complete != NULL) {\n"
               "                        (void)ops->check_quest_complete(m, ops->rom);\n"
               "                    }",
        replacement="                    if (p_ev == WORLD_EVENT_GOLD_PICKED_UP && ops->check_quest_complete != NULL) {\n"
                    "                        (void)ops->check_quest_complete(m, ops->rom);\n"
                    "                    }",
        description="Reintroduces pre-dual-parity bug where Orb pickup ($07) fails to trigger quest_complete & Exit Door before POPUP_ITEM.",
    ),
)


def _find_host_cc() -> tuple[str, dict[str, str]]:
    env = dict(os.environ)
    msys_bin = Path("C:/msys64/ucrt64/bin")
    if os.name == "nt" and msys_bin.exists():
        env["PATH"] = str(msys_bin) + os.pathsep + env.get("PATH", "")
    cc = shutil.which("gcc", path=env.get("PATH")) or shutil.which("clang", path=env.get("PATH"))
    if not cc:
        raise RuntimeError("No native C compiler (gcc/clang) found on PATH or C:/msys64/ucrt64/bin")
    return cc, env


def _compile_and_run(work_dir: Path, cc: str, env: dict[str, str], exe_name: str) -> tuple[bool, int, str]:
    exe = work_dir / (exe_name + (".exe" if os.name == "nt" else ""))
    build = subprocess.run(
        [cc, "-std=c99", "-Wall", "-Wextra", "-Werror", "-O2", "-I.", "-o", str(exe), *COMBAT_SRCS],
        cwd=str(work_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if build.returncode != 0:
        return False, build.returncode, f"COMPILE_ERROR:\n{build.stdout}"
    run = subprocess.run(
        [str(exe), str(ROM_PATH)],
        cwd=str(work_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return True, run.returncode, run.stdout


def _copy_c_src(dst: Path) -> None:
    shutil.copytree(
        C_SRC,
        dst,
        ignore=shutil.ignore_patterns("build", "gen", "*.gb", "*.ihx", "*.map", "*.noi", "*.sym", "*.cdb", "*.ram"),
    )


def main() -> int:
    cc, env = _find_host_cc()
    rec = th.CheckRecorder("mutation_sensitivity")

    with tempfile.TemporaryDirectory(prefix="cn_mut_") as td:
        tmp = Path(td)

        # 1. Verify clean disposable baseline passes
        print("\n=== Mutation Baseline: Disposable Copy Clean Run ===")
        with rec.scenario("mutation_clean_baseline", mandatory=True, min_assertions=2):
            base_dir = tmp / "baseline"
            _copy_c_src(base_dir)
            compiled, rc, out = _compile_and_run(base_dir, cc, env, "test_base")
            rec.exact("disposable baseline compiles cleanly", compiled, True)
            rec.exact("disposable baseline passes all assertions (rc=0)", rc, 0, out.strip().splitlines()[-1] if out.strip() else "")

        # 2. Run every curated mutation in its own isolated disposable copy
        print("\n=== Curated Mutation Sensitivity Suite ===")
        for mut in CURATED_MUTATIONS:
            with rec.scenario(f"mutation_{mut.name}", mandatory=True, min_assertions=2):
                mdir = tmp / f"mut_{mut.name}"
                _copy_c_src(mdir)
                fpath = mdir / mut.rel_path
                src = fpath.read_text(encoding="utf-8")
                occ = src.count(mut.target)
                rec.require_fixture(
                    occ == 1,
                    f"mutation_patch_unique_{mut.name}",
                    f"expected exactly 1 occurrence of target in {mut.rel_path}, found {occ}",
                )
                fpath.write_text(src.replace(mut.target, mut.replacement, 1), encoding="utf-8", newline="\n")

                compiled, rc, out = _compile_and_run(mdir, cc, env, f"test_{mut.name}")
                rec.exact(f"mutated build ({mut.name}) compiles cleanly", compiled, True)
                fail_lines = [ln.strip() for ln in out.splitlines() if ln.startswith("FAIL")]
                rec.exact(
                    f"mutation KILLED: {mut.name} ({mut.description})",
                    rc != 0,
                    True,
                    f"killed by: {fail_lines[:3]}",
                )

        # 3. Historical sensitivity control: prove old tautological Mimic check (`hp <= 10u`)
        #    let `mimic_no_attack_after_waking` SURVIVE, whereas hardened suite KILLS it!
        print("\n=== Sensitivity Control: Pre-3.4.5B Weak Mimic Assertion vs Hardened Suite ===")
        with rec.scenario("mutation_control_old_weak_mimic_test", mandatory=True, min_assertions=2):
            cdir = tmp / "control_weak_mimic"
            _copy_c_src(cdir)
            # Apply the Mimic no-attack mutation
            cm_path = cdir / "combat_monsters.c"
            cm_src = cm_path.read_text(encoding="utf-8")
            cm_mut = CURATED_MUTATIONS[0]
            cm_path.write_text(cm_src.replace(cm_mut.target, cm_mut.replacement, 1), encoding="utf-8", newline="\n")
            # Downgrade ONLY the Mimic test in this disposable copy back to the old tautological check
            tpath = cdir / "tests" / "test_combat_items_sram.c"
            tsrc = tpath.read_text(encoding="utf-8")
            hardened_block = (
                "    {\n"
                "        bool attacked = monsters_run_turn(&m, rom);\n"
                "        check_true(\"woken_mimic_retaliates_attack\", attacked);\n"
                "        check_true(\"woken_mimic_deals_damage\", m.stats.hp < 10u);\n"
                "        check_eq(\"woken_mimic_last_actor_monster\", m.combat.last_combat_actor, 2u);\n"
                "    }"
            )
            old_weak_block = (
                "    monsters_run_turn(&m, rom);\n"
                "    check_true(\"woken_mimic_retaliates\", m.stats.hp <= 10u);"
            )
            rec.require_fixture(tsrc.count(hardened_block) == 1, "locate_hardened_mimic_block", "hardened Mimic block not found")
            # Restrict disposable historical-control copy to pre-3.4.5B tests (exclude 3.4.5C/D additions)
            tsrc_weak = tsrc.replace(hardened_block, old_weak_block, 1)
            tsrc_weak = tsrc_weak.replace(
                "    test_step3_4_5c_turn_semantics(&rom);\n    test_step3_4_5d_monsters_and_combat(&rom);\n    test_step3_4_5e_items_and_world(&rom);",
                "    /* pre-3.4.5B historical control: 3.4.5C/D/E tests omitted */\n    (void)test_step3_4_5c_turn_semantics;\n    (void)test_step3_4_5d_monsters_and_combat;\n    (void)test_step3_4_5e_items_and_world;",
                1,
            )
            tpath.write_text(tsrc_weak, encoding="utf-8", newline="\n")

            compiled, rc, out = _compile_and_run(cdir, cc, env, "test_weak_control")
            rec.exact("disposable weak-control build compiles cleanly", compiled, True)
            rec.exact(
                "control confirms old tautological Mimic check let mimic_no_attack_after_waking SURVIVE (rc=0)",
                rc,
                0,
                out.strip().splitlines()[-1] if out.strip() else "",
            )

    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
