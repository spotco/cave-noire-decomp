#!/usr/bin/env python3
"""Verification suite for:
  1. Always-on C-build Title Screen credit ("gh spotco@cave-noire-decomp") in row 17
     with strict 0/21,888 px parity outside row 17 and negative control outside row 17.
  2. `#define CAVE_NOIRE_ENHANCED` build (`c_src/cave_noire_c_enhanced.gb`):
       - Non-enhanced parity build has 0 px diff in row 9 (`y=72..79`).
       - Enhanced build visibly renders "Enhanced" in row 9 (`y=72..79`, >120 dark px)
         and intentionally breaks ASM parity there while retaining row-17 credit.
  3. Full audio asset round-trip (`tools/audio_assets.py --verify`).

Usage:
    python tools/verify_enhanced_and_assets.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))
import audio_assets as aa  # noqa: E402
import test_harness as th  # noqa: E402
import verify_dual_parity as vdp  # noqa: E402

ENHANCED_ROM = REPO_ROOT / "c_src" / "cave_noire_c_enhanced.gb"


def _capture_settled_title(rom_path: Path, name: str) -> np.ndarray:
    with th.RomSession(rom_path, name) as sess:
        sess.tick(120)
        sess.tap("start", 6, 30)
        return sess._pb.screen.ndarray[:, :, :3].copy()


def main() -> int:
    rec = th.CheckRecorder("enhanced_and_assets")

    with rec.scenario("title_credit_and_enhanced_toggle", mandatory=True, min_assertions=7):
        rec.exact("c_src/cave_noire_c_enhanced.gb exists", ENHANCED_ROM.is_file(), True)

        fb_asm = _capture_settled_title(th.ASM_ROM_PATH, "enh_asm")
        fb_c = _capture_settled_title(th.C_ROM_PATH, "enh_c_par")
        fb_enh = _capture_settled_title(ENHANCED_ROM, "enh_c_enh")

        credit_mask = vdp.title_credit_overlay_mask()
        dm_par = np.any(fb_asm != fb_c, axis=2)
        par_outside = int((dm_par & (~credit_mask)).sum())
        par_credit = int((dm_par & credit_mask).sum())
        par_row9 = int(dm_par[72:80, :].sum())

        rec.equiv(
            "Non-enhanced C build: 0/21,888 px diff vs ASM outside excluded Row-17 credit",
            par_outside,
            0,
            f"par_outside={par_outside}",
        )
        rec.exact(
            "Non-enhanced C build: 'gh spotco@cave-noire-decomp' visibly rendered in Row 17 (>=100 px)",
            par_credit >= 100,
            True,
            f"par_credit={par_credit}",
        )
        rec.equiv(
            "Non-enhanced C build: Row 9 (y=72..79) is 100% blank (no 'Enhanced' text)",
            par_row9,
            0,
            f"par_row9={par_row9}",
        )

        # Negative control: 1-pixel mutation in Row 9 MUST fail the excluded-credit check!
        fb_c_bad = fb_c.copy()
        fb_c_bad[75, 80] = (0, 0, 0)
        nc_outside = int((np.any(fb_asm != fb_c_bad, axis=2) & (~credit_mask)).sum())
        rec.exact(
            "NC: 1-px change outside Row-17 credit band (in Row 9) fails parity check",
            nc_outside > 0,
            True,
            f"nc_outside={nc_outside}",
        )

        # Enhanced build checks
        dm_enh_vs_c = np.any(fb_c != fb_enh, axis=2)
        enh_row9_diff = int(dm_enh_vs_c[72:80, 48:112].sum())
        enh_outside_row9 = int(dm_enh_vs_c.sum() - enh_row9_diff)
        dm_enh_vs_asm = np.any(fb_asm != fb_enh, axis=2)
        enh_credit = int((dm_enh_vs_asm & credit_mask).sum())

        rec.exact(
            "CAVE_NOIRE_ENHANCED build: 'Enhanced' visibly rendered on Title Row 9 (>=120 px, breaks parity)",
            enh_row9_diff >= 120,
            True,
            f"enh_row9_diff={enh_row9_diff}",
        )
        rec.exact(
            "CAVE_NOIRE_ENHANCED build: Title diff vs parity build is strictly isolated to Row 9 'Enhanced' & Row-17 credit preserved",
            (enh_outside_row9, enh_credit == par_credit),
            (0, True),
            f"enh_outside_row9={enh_outside_row9}, enh_credit={enh_credit} vs par_credit={par_credit}",
        )

    with rec.scenario("audio_assets_roundtrip", mandatory=True, min_assertions=1):
        rc = aa.verify_audio_roundtrip()
        rec.exact("Bank 2 PCM + Bank 7 Konami audio lossless round-trip + edit + NC", rc, 0)

    return rec.finish()


if __name__ == "__main__":
    raise SystemExit(main())
