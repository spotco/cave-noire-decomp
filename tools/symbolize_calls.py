#!/usr/bin/env python3
"""Replace real executable raw hex `call`/`jp $xxxx` targets in bank_000.asm with
symbolic labels (using existing game.sym names or inserting entry-point labels in
the target ROM bank when mgbdis omitted them due to cross-bank calls).

Skips mis-decoded jump-table data bytes and targets that do not land on an
instruction boundary. Strictly byte-identical (verified via `make verify`).

Usage:
    python tools/symbolize_calls.py
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"

SWITCH_CALLS = {
    "04aa": 1,
    "04b7": 2,
    "04bc": 3,
    "04c1": 4,
    "04c6": 5,
    "04cb": 6,
    "04cc": 6,
    "04d0": 7,
}

# Descriptive names for cross-bank entry points that mgbdis did not label
CUSTOM_ENTRY_NAMES: dict[tuple[int, int], str] = {
    # Bank 1 cross-bank entry points called from Bank 0
    (1, 0x4031): "Bank1_4031_CheckNorthSouthNeighborWalls",
    (1, 0x451F): "Bank1_451F_UpdateMonsterSlotsAndHits",
    (1, 0x496B): "Bank1_496B_InitFloorMonsterSpawns",
    (1, 0x4D12): "Bank1_4D12_StartMonsterTurnLoop",
    (1, 0x4DBF): "Bank1_4DBF_ResetMenuCursorVars",
    (1, 0x4EC8): "Bank1_4EC8_SelectInventorySlot",
    (1, 0x4F27): "Bank1_4F27_TryPickupItemFromTile",
    (1, 0x503F): "Bank1_503F_EnterItemPickupView",
    (1, 0x528A): "Bank1_528A_ApplySwordAttackBonus",
    (1, 0x52CD): "Bank1_52CD_ApplyShieldDefenseBonus",
    (1, 0x5343): "Bank1_5343_ItemConfirmActionA",
    (1, 0x5449): "Bank1_5449_ItemConfirmActionB",
    (1, 0x5563): "Bank1_5563_ItemConfirmActionC",
    (1, 0x5758): "Bank1_5758_ConfirmFairyCageKey",
    (1, 0x57BB): "Bank1_57BB_CheckMonsterAtTarget",
    (1, 0x580F): "Bank1_580F_LoadObjectSpriteMode0C",
    (1, 0x5816): "Bank1_5816_LoadObjectSpriteMode01",
    (1, 0x58EE): "Bank1_58EE_ShowCombatDamageAnimation",
    (1, 0x5D22): "Bank1_5D22_CheckLowPlayerHP",
    (1, 0x5D30): "Bank1_5D30_CheckQuestSpecialFlag",
    (1, 0x5D5C): "Bank1_5D5C_CheckQuestProgressTable",
    (1, 0x5E88): "Bank1_5E88_InitStatusScreenView",
    (1, 0x5EF2): "Bank1_5EF2_UpdateStatusScreenState",
    (1, 0x5F58): "Bank1_5F58_LoadQuestLevelProgress",
    (1, 0x5F7D): "Bank1_5F7D_InitQuestSelectScreen",
    (1, 0x5F96): "Bank1_5F96_InitQuestCursorSprites",
    (1, 0x6040): "Bank1_6040_HandleQuestTypeInput",
    (1, 0x609E): "Bank1_609E_HandleQuestLevelInput",
    (1, 0x60FB): "Bank1_60FB_InitQuestConfirmScreen",
    (1, 0x611F): "Bank1_611F_HandleQuestConfirmInput",
    (1, 0x6231): "Bank1_6231_InitGuildMenuScreen",
    (1, 0x625F): "Bank1_625F_UpdateGuildMenuInput",
    (1, 0x62DC): "Bank1_62DC_InitNameEntryCursor",
    (1, 0x6300): "Bank1_6300_UpdateNameEntryInput",
    (1, 0x63F8): "Bank1_63F8_DrawPlayerNameTiles",
    (1, 0x6456): "Bank1_6456_SetDefaultPlayerNameIfBlank",
    (1, 0x6487): "Bank1_6487_InitTitleOrOptionsScreen",
    (1, 0x64D5): "Bank1_64D5_UpdateTitleOrOptionsInput",
    (1, 0x67FF): "Bank1_67FF_UpdateCampMenuInput",
    (1, 0x6902): "Bank1_6902_CheckFloorExitCondition",
    (1, 0x695F): "Bank1_695F_DispatchFloorExitState",
    (1, 0x6992): "Bank1_6992_HandleRoomTransitionA",
    (1, 0x69BC): "Bank1_69BC_HandleRoomTransitionB",
    (1, 0x6A52): "Bank1_6A52_InitEndingOrIntroScreen",
    (1, 0x6AC3): "Bank1_6AC3_UpdateScreenStateC152",
    (1, 0x6B95): "Bank1_6B95_DispatchQuestIntroByType",
    (1, 0x6F8B): "Bank1_6F8B_DispatchQuestEndingByType",
    (1, 0x70AE): "Bank1_70AE_InitResultScreen",
    (1, 0x70BF): "Bank1_70BF_UpdateResultScreenState",
    (1, 0x7129): "Bank1_7129_UpdateResultMilestone",
    (1, 0x7151): "Bank1_7151_ClearResultOamEntries",
    (1, 0x7177): "Bank1_7177_UpdateEndingSequence",
    (1, 0x7290): "Bank1_7290_InitFloorTransitionScreen",
    (1, 0x72AF): "Bank1_72AF_UpdateFloorTransitionState",
    (1, 0x7358): "Bank1_7358_TickWaitCounterC039",
    (1, 0x73A6): "Bank1_73A6_AnimateLoadoutTimer",
    (1, 0x73C9): "Bank1_73C9_InitFloorBannerScreen",
    (1, 0x73E0): "Bank1_73E0_TickFloorBannerDelay",
    (1, 0x743F): "Bank1_743F_GenerateFloorItems",
    (1, 0x74BB): "Bank1_74BB_ProcessFloorRoomSlots",
    (1, 0x75E8): "Bank1_75E8_CountFloorRoomSlots",
    (1, 0x771D): "Bank1_771D_DispatchSpecialEventC03C",
    (1, 0x7812): "Bank1_7812_InitStatsOverlayScreen",
    (1, 0x781E): "Bank1_781E_InitDungeonViewScreen",
    # Bank 3 cross-bank entry points
    (3, 0x6C4E): "CopyScreenOamToDa00_Variant1",
    (3, 0x6C55): "CopyScreenOamToDa00_Variant2",
    (3, 0x6C5C): "CopyScreenOamToDa00_Variant3",
    (3, 0x6E0C): "Bank3_6E0C_ToggleC02bAndRedraw",
    (3, 0x6E26): "Bank3_6E26_DrawFloorBannerByLevel",
    (3, 0x6E47): "Bank3_6E47_WriteSpriteRow",
    (3, 0x6E5A): "Bank3_6E5A_AnimateCursorOam",
    (3, 0x6E82): "Bank3_6E82_LoadQuestObjectiveHudOam",
    # Bank 7 sound driver entry points
    (7, 0x4014): "Bank7_4014_InitSoundDriver",
    (7, 0x40DC): "Bank7_40DC_UpdateSoundDriver",
}


def load_sym_table(sym_path: Path) -> dict[int, dict[int, str]]:
    syms: dict[int, dict[int, str]] = {b: {} for b in (0, 1, 2, 3, 7)}
    for line in sym_path.read_text(encoding="utf-8").splitlines():
        parts = line.strip().split()
        if len(parts) == 2 and ":" in parts[0]:
            b = int(parts[0].split(":")[0], 16)
            a = int(parts[0].split(":")[1], 16)
            name = parts[1]
            if b in syms and a < 0x8000:
                cur = syms[b].get(a)

                def score(n: str) -> tuple[int, int]:
                    if not n.startswith(("Call_", "Jump_", "jr_")):
                        return (3, len(n))
                    if n.startswith(("Call_", "Jump_")):
                        return (2, len(n))
                    return (1, len(n))

                if cur is None or score(name) > score(cur):
                    syms[b][a] = name
    return syms


def build_addr_line_map(lines: list[str]) -> dict[int, int]:
    out: dict[int, int] = {}
    for i, l in enumerate(lines):
        m = re.search(r"; \$([0-9a-f]{4}):", l)
        if m:
            out[int(m.group(1), 16)] = i
    return out


def infer_active_bank(lines: list[str], idx: int) -> int:
    for j in range(idx - 1, max(-1, idx - 40), -1):
        l = lines[j]
        if "ld [$2100], a" in l and j > 0:
            m = re.search(r"ld a, \$([0-9a-f]{2})", lines[j - 1])
            if m:
                return int(m.group(1), 16)
        m = re.search(r"\b(?:call|jp)\b.*04(aa|b7|bc|c1|c6|cb|cc|d0)", l, re.I)
        if m:
            return SWITCH_CALLS["04" + m.group(1).lower()]
        if re.match(r"^(Call|Jump)_", l):
            return 1
    return 1


def main() -> None:
    sym_path = SRC_DIR / "game.sym"
    syms = load_sym_table(sym_path)

    bank_files = {b: SRC_DIR / f"bank_{b:03d}.asm" for b in (0, 1, 2, 3, 7)}
    bank_lines = {
        b: p.read_text(encoding="utf-8").splitlines() for b, p in bank_files.items()
    }
    addr_maps = {b: build_addr_line_map(lines) for b, lines in bank_lines.items()}

    # Ensure hOamDma HRAM section exists in bank_000.asm
    b0_text_check = "\n".join(bank_lines[0])
    if "hOamDma::" not in b0_text_check:
        insert_idx = None
        for i, l in enumerate(bank_lines[0]):
            if l.startswith('SECTION "ROM Bank $000"'):
                insert_idx = i
                break
        assert insert_idx is not None
        hram_block = [
            'SECTION "HRAM OAM DMA", HRAM[$ff90]',
            "hOamDma:: ds 10 ; copied from ROM by Call_000_02ff_CopyDmaRoutineToHram",
            "",
        ]
        bank_lines[0][insert_idx:insert_idx] = hram_block
        addr_maps[0] = build_addr_line_map(bank_lines[0])

    # Identify all target labels to insert in Banks 1, 3, 7 and replacements in Bank 0
    labels_to_insert: dict[int, dict[int, str]] = {b: {} for b in (1, 2, 3, 7)}
    replacements_b0 = 0
    hram_replacements = 0
    skipped = 0

    b0 = bank_lines[0]
    for i, l in enumerate(b0):
        m = re.match(
            r"^(\s+(?:call|jp)\s+(?:(?:nz|z|nc|c),\s*)?)\$([0-9a-f]{4})(\s*; \$([0-9a-f]{4}):.*)$",
            l,
        )
        if not m:
            continue
        prefix, hex_addr, comment = m.group(1), m.group(2), m.group(3)
        tgt = int(hex_addr, 16)

        if tgt == 0xFF90:
            b0[i] = f"{prefix}hOamDma{comment}"
            hram_replacements += 1
            continue

        if tgt >= 0x8000 or tgt < 0x4000:
            skipped += 1
            continue

        tb = infer_active_bank(b0, i)
        if tgt not in addr_maps.get(tb, {}):
            skipped += 1
            continue

        # Check prev 2 lines for RST_00 jump-table guard
        prev2 = " ".join(b0[max(0, i - 2) : i])
        if "rst RST_00" in prev2:
            skipped += 1
            continue

        sym_name = syms.get(tb, {}).get(tgt)
        if sym_name is None:
            sym_name = CUSTOM_ENTRY_NAMES.get((tb, tgt), f"Bank{tb}_{tgt:04X}")
            labels_to_insert[tb][tgt] = sym_name

        b0[i] = f"{prefix}{sym_name}{comment}"
        replacements_b0 += 1

    # Insert missing labels into Banks 1, 2, 3, 7 (bottom-to-top to preserve indices)
    inserted_total = 0
    for tb, to_add in labels_to_insert.items():
        if not to_add:
            continue
        lines = bank_lines[tb]
        amap = addr_maps[tb]
        for tgt in sorted(to_add.keys(), reverse=True):
            lbl = to_add[tgt]
            line_idx = amap[tgt]
            # Avoid duplicate insertion if label already exists right above
            if line_idx > 0 and lines[line_idx - 1].strip().startswith(f"{lbl}:"):
                continue
            lines.insert(line_idx, f"{lbl}::")
            inserted_total += 1

    # Write modified banks with LF endings
    for b in (0, 1, 2, 3, 7):
        bank_files[b].write_text("\n".join(bank_lines[b]) + "\n", encoding="utf-8", newline="\n")

    print(
        f"Symbolized {replacements_b0} ROMX call/jp sites + {hram_replacements} HRAM call(s) "
        f"(inserted {inserted_total} missing entry labels; skipped {skipped} data/unaligned sites)."
    )


if __name__ == "__main__":
    main()
