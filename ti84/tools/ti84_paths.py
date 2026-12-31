#!/usr/bin/env python3
"""Path resolver linking cave-noire-decomp/ti84/ to a local spotco/ti84asm checkout.

Resolution priority:
  1. Explicit `override` argument
  2. `TI84ASM_DIR` environment variable
  3. `ti84/config.local.json` ("ti84asm_dir")
  4. Common local sibling/default paths (`../ti84asm`, `../../dev/ti84asm`, `E:/dev/ti84asm`)

No third-party downloadable binaries (spasm.exe, Wabbitemu.exe, etc.) are stored in this repo.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

TI84_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = TI84_DIR.parent
CONFIG_LOCAL = TI84_DIR / "config.local.json"


@dataclass(frozen=True)
class Ti84Toolchain:
    ti84asm_dir: Path
    spasm_exe: Path
    include_dir: Path
    ti83plus_inc: Path
    emu_run_py: Path
    ti84usb_py: Path
    venv_python: Path

    def summary(self) -> dict[str, object]:
        return {
            "ti84asm_dir": str(self.ti84asm_dir),
            "spasm_exe": {"path": str(self.spasm_exe), "exists": self.spasm_exe.is_file()},
            "ti83plus_inc": {"path": str(self.ti83plus_inc), "exists": self.ti83plus_inc.is_file()},
            "emu_run_py": {"path": str(self.emu_run_py), "exists": self.emu_run_py.is_file()},
            "ti84usb_py": {"path": str(self.ti84usb_py), "exists": self.ti84usb_py.is_file()},
            "venv_python": {"path": str(self.venv_python), "exists": self.venv_python.is_file()},
        }


def resolve_ti84asm_dir(override: str | Path | None = None) -> Path:
    candidates: list[Path] = []
    if override:
        candidates.append(Path(override))
    env_dir = os.environ.get("TI84ASM_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    if CONFIG_LOCAL.is_file():
        data = json.loads(CONFIG_LOCAL.read_text(encoding="utf-8"))
        if data.get("ti84asm_dir"):
            raw = Path(data["ti84asm_dir"])
            candidates.append(raw if raw.is_absolute() else (TI84_DIR / raw).resolve())
    candidates.extend([
        (REPO_ROOT.parent / "ti84asm").resolve(),
        (REPO_ROOT.parent.parent / "dev" / "ti84asm").resolve(),
        Path("E:/dev/ti84asm"),
    ])

    for cand in candidates:
        if cand.is_dir() and (cand / "include" / "ti83plus.inc").is_file():
            return cand

    searched = "\n  - ".join(str(c) for c in candidates)
    raise FileNotFoundError(
        "Could not locate local spotco/ti84asm checkout.\n"
        "Set TI84ASM_DIR or copy ti84/config.example.json -> ti84/config.local.json.\n"
        f"Searched:\n  - {searched}"
    )


def get_toolchain(override: str | Path | None = None) -> Ti84Toolchain:
    root = resolve_ti84asm_dir(override)
    venv_py = root / ".venv" / "Scripts" / "python.exe"
    if not venv_py.is_file():
        venv_py = root / ".venv" / "bin" / "python"
    return Ti84Toolchain(
        ti84asm_dir=root,
        spasm_exe=root / "tools" / "spasm.exe",
        include_dir=root / "include",
        ti83plus_inc=root / "include" / "ti83plus.inc",
        emu_run_py=root / "tools" / "emu_run.py",
        ti84usb_py=root / "tools" / "ti84usb.py",
        venv_python=venv_py,
    )


if __name__ == "__main__":
    tc = get_toolchain()
    print(json.dumps(tc.summary(), indent=2))
