#!/usr/bin/env python3
"""Deterministic editable audio extraction & repacking pipeline for Cave Noire.

Extracts ALL Cave Noire audio assets from assembled 16 KB ROM bank images
(Bank 2 `$798D-$7FFF` 1-bit PCM voice sample and Bank 7 `$4CE6-$7CEE` Konami
sound engine tables, waveforms, envelopes, vibrato, percussion map, and 114
BGM/SFX catalog slots) into human-editable WAV + JSON files with 100%
byte-for-byte lossless round-trip when unmodified, and strict validation when
edited.

Clean-room policy: this script contains ZERO proprietary ROM bytes or audio
samples. Extracted `.wav` / `.json` / `.bin` files must be written to a
gitignored workspace such as `scratch/extracted_assets/audio/`.

Usage:
    python tools/audio_assets.py --extract --out scratch/extracted_assets/audio
    python tools/audio_assets.py --pack --in scratch/extracted_assets/audio --out scratch/audio_banks
    python tools/audio_assets.py --verify
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import wave
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
import export_assets_c as eac  # noqa: E402

# Bank 2 1-bit PCM Voice Sample ($798D-$7FFF, 1,651 bytes)
PCM_BANK = 2
PCM_REGION_START = 0x798D
PCM_REGION_END = 0x7FFF  # inclusive
PCM_REGION_SIZE = PCM_REGION_END - PCM_REGION_START + 1  # 1651 bytes
PCM_WAVE_RAM_LEN = 16  # $798D-$799C
PCM_BITSTREAM_START = 0x799D
PCM_SENTINEL_ADDR = 0x7FB1
PCM_SENTINEL_BYTE = 0x33
PCM_BITSTREAM_LEN = PCM_SENTINEL_ADDR - PCM_BITSTREAM_START  # 1556 bytes (12,448 1-bit samples)
# Exact DMG hardware playback rate: 1,128 T-states per 8 bits = 141 T-states/sample -> 4,194,304 / 141 ≈ 29,747 Hz
PCM_SAMPLE_RATE_HZ = 29747

# Bank 7 Konami Sound Engine Data ($4CE6-$7CEE, 12,297 bytes; $7CEF-$7FFF is BG tile anims)
SND_BANK = 7
SND_REGION_START = 0x4CE6
SND_REGION_END = 0x7CEE  # inclusive
SND_REGION_SIZE = SND_REGION_END - SND_REGION_START + 1  # 12297 bytes

NOTE_FREQ_ADDR = 0x4CE6
NOTE_FREQ_COUNT = 85  # 170 bytes ($4CE6-$4D8F)

WAVE_PTR_ADDR = 0x4D90
WAVE_PTR_COUNT = 16   # 32 bytes ($4D90-$4DAF)
WAVE_DATA_ADDR = 0x4DB0
WAVE_DATA_COUNT = 8   # 8 x 16 = 128 bytes ($4DB0-$4E2F)

ENV_PTR_ADDR = 0x4E30
ENV_PTR_COUNT = 28    # 56 bytes ($4E30-$4E67)

SND_PTR_ADDR = 0x4FB0
SND_SLOT_COUNT = 0x72  # 114 slots ($4FB0-$5093)

PERC_MAP_ADDR = 0x531C
PERC_MAP_COUNT = 16   # 16 bytes ($531C-$532B)

VIB_PTR_ADDR = 0x5400
VIB_PTR_COUNT = 18    # 36 bytes ($5400-$5423)

# Human-readable names for all documented Cave Noire Bank 7 sound slots (docs/AUDIO_PARITY_INVENTORY.md)
SOUND_SLOT_NAMES: dict[int, tuple[str, str]] = {
    0x00: ("SND_STOP_ALL", "Stop all channels (silence)"),
    0x0F: ("SND_BGM_GUILD", "Guild Menu BGM"),
    0x10: ("SND_BGM_DARK_START", "Dark Floor BGM (start)"),
    0x11: ("SND_BGM_DARK_RESUME", "Dark Floor BGM (resume)"),
    0x12: ("SND_BGM_EXIT_START", "Exit Door Escape BGM (start)"),
    0x13: ("SND_BGM_EXIT_RESUME", "Exit Door Escape BGM (resume)"),
    0x14: ("SND_BGM_THEME0_START", "Dungeon Theme 0 (Monster) BGM (start)"),
    0x15: ("SND_BGM_THEME0_RESUME", "Dungeon Theme 0 (Monster) BGM (resume)"),
    0x16: ("SND_BGM_THEME3_START", "Dungeon Theme 3 (Fairy) BGM (start)"),
    0x17: ("SND_BGM_THEME3_RESUME", "Dungeon Theme 3 (Fairy) BGM (resume)"),
    0x18: ("SND_BGM_ENDING_FIN", "Staff Roll Fin / Ending Card Fanfare"),
    0x19: ("SND_BGM_TITLE", "Title Screen & Attract Mode BGM"),
    0x1A: ("SND_BGM_THEME2", "Dungeon Theme 2 (Orb) BGM"),
    0x1B: ("SND_BGM_THEME1_START", "Dungeon Theme 1 (Gold) BGM (start)"),
    0x1C: ("SND_BGM_THEME1_RESUME", "Dungeon Theme 1 (Gold) BGM (resume)"),
    0x1D: ("SND_BGM_FAIRY_RESCUE", "Fairy Rescue Orbit BGM"),
    0x1E: ("SND_BGM_ORB_NONE", "Orb Scan Jingle (None)"),
    0x1F: ("SND_BGM_ORB_ORB", "Orb Scan Jingle (Orb Found)"),
    0x20: ("SND_BGM_ORB_SWORD", "Orb Scan Jingle (Sword Found)"),
    0x21: ("SND_BGM_ORB_SHIELD", "Orb Scan Jingle (Shield Found)"),
    0x22: ("SND_BGM_STAFF_ROLL", "Good/Master Ending Staff Roll BGM"),
    0x23: ("SND_BGM_MASTER_CLEAR", "All-4 L10 Master Clear Fanfare"),
    0x24: ("SND_BGM_GOOD_CLEAR", "All-4 L6 Good Clear Fanfare"),
    0x25: ("SND_BGM_GAME_OVER", "Game Over BGM"),
    0x26: ("SND_BGM_QUEST_CLEAR", "Quest Clear Sky Fly-In BGM"),
    0x27: ("SND_BGM_CLEAR_TIER6", "All-4 L6 Tier Sky Fanfare"),
    0x28: ("SND_BGM_CLEAR_TIER7", "All-4 L7 Tier Sky Fanfare"),
    0x29: ("SND_BGM_CLEAR_TIER8", "All-4 L8 Tier Sky Fanfare"),
    0x2A: ("SND_BGM_CLEAR_TIER9", "All-4 L9 Tier Sky Fanfare"),
    0x2B: ("SND_BGM_CLEAR_TIER10", "All-4 L10 Tier Sky Fanfare"),
    0x2C: ("SND_STOP_BGM", "Stop BGM only (mute)"),
    0x2D: ("SND_SFX_EXIT_APPEAR", "Exit Door Appeared"),
    0x2E: ("SND_SFX_ATTACK", "Player Attack Hit (1-4 dmg) & Title Intro Gargoyle Flash"),
    0x2F: ("SND_SFX_TARGET_LOCK", "Adjacent Target Acquired"),
    0x30: ("SND_SFX_CURSOR", "Guild / Avatar / Name / Aim Cursor & Dungeon Wait"),
    0x31: ("SND_SFX_NAME_TYPE", "Name Entry Character Type"),
    0x32: ("SND_SFX_MENU_CURSOR", "Config / Quest / Pause / Item Menu Cursor"),
    0x33: ("SND_SFX_LEVEL_CURSOR", "Level Select Up/Down"),
    0x34: ("SND_SFX_CONFIRM_CURSOR", "Quest Confirm / Item Slot Grid Cursor"),
    0x35: ("SND_SFX_CONFIRM", "Guild / Name Finish Confirm"),
    0x36: ("SND_SFX_PICKUP_ITEM", "Item Pickup Popup (Common)"),
    0x37: ("SND_SFX_PICKUP_RARE", "Item Pickup Popup (Rare/Equipment/Orb/Key)"),
    0x38: ("SND_SFX_MONSTER_KILL", "Monster Killed"),
    0x39: ("SND_SFX_DROP_ITEM", "Item Dropped"),
    0x3A: ("SND_SFX_MON_HIT_MD", "Monster Hits Player (6-11 dmg)"),
    0x3B: ("SND_SFX_MON_WINDUP", "Monster Counterattack Windup"),
    0x3C: ("SND_SFX_DEFEAT", "Pre-Game-Over Defeat Jingle"),
    0x3D: ("SND_SFX_LOADOUT_REVEAL", "Item Loadout Slot Reveal"),
    0x3F: ("SND_SFX_DESCENT_AV0", "Floor Descent Jingle (Pentaro)"),
    0x40: ("SND_SFX_WATER", "Shallow Water Step"),
    0x41: ("SND_SFX_CRUMBLE", "Crumbled Floor Collapse"),
    0x42: ("SND_SFX_HOLE_FALL", "Hole Fall Whoosh"),
    0x43: ("SND_SFX_SECRET_OPEN", "Secret Wall Opened"),
    0x44: ("SND_SFX_FIRE", "Fire Spell"),
    0x45: ("SND_SFX_CRACK", "Crumble Floor Crack"),
    0x46: ("SND_SFX_STAIRS_ITEM", "Stairs Item Use"),
    0x47: ("SND_SFX_BOULDER", "Boulder Spell"),
    0x48: ("SND_SFX_GOLD", "Gold Pickup"),
    0x49: ("SND_SFX_LAVA", "Lava Burn"),
    0x4A: ("SND_SFX_WARP", "Warp Pad"),
    0x4B: ("SND_SFX_BLOCKED", "Action Blocked / Wall Bump"),
    0x4C: ("SND_SFX_CHEST_OPEN", "Chest Opened"),
    0x4D: ("SND_SFX_CLEAR_BANNER", "Quest Clear Banner Drop Fanfare"),
    0x4E: ("SND_SFX_FLOOR_BANNER", "B1F Floor-Entry Banner Chime"),
    0x4F: ("SND_SFX_FLIGHT", "Flight Item"),
    0x50: ("SND_SFX_PLAYER_POISON", "Monster Applies Poison"),
    0x53: ("SND_SFX_DESCENT_AV1", "Floor Descent Jingle (Hinako)"),
    0x54: ("SND_SFX_CLOAK", "Cloak Morph"),
    0x55: ("SND_SFX_LAMPLIT", "Lamplit / Light Death Spiral"),
    0x56: ("SND_SFX_DARK_DEATH", "Dark Death Spiral"),
    0x57: ("SND_SFX_LOW_HP_1", "Low-HP Warning (HP = 1)"),
    0x59: ("SND_SFX_MENU_OK", "Menu OK Confirm"),
    0x5A: ("SND_SFX_LUCK_UP", "Stat Popup Roll-Up (Luck)"),
    0x5B: ("SND_SFX_HIT_0", "Player Attack Miss (0 dmg)"),
    0x5C: ("SND_SFX_HOLE_LAND", "Hole Landing Crash"),
    0x5D: ("SND_SFX_HIT_MD", "Player Attack Hit (5-11 dmg)"),
    0x5E: ("SND_SFX_CHANGE", "Change Spell"),
    0x5F: ("SND_SFX_TALLY_GOLD_1", "Quest Clear Q2 1-Gold Coin Tally"),
    0x60: ("SND_SFX_TALLY_GOLD_10", "Quest Clear Q2 10-Gold Bag Tally"),
    0x61: ("SND_SFX_TALLY_ORB", "Quest Clear Q3 Orb Placement"),
    0x62: ("SND_SFX_SHRINE_CREST", "Crest Shrine Emblem Placement"),
    0x63: ("SND_SFX_STAT_UP", "Heal / Antidote / Attack / Defense Item Use"),
    0x64: ("SND_SFX_STAT_DOWN", "Stat Popup Decrement (Drop Equip)"),
    0x65: ("SND_SFX_MAXHP_UP", "Stat Popup Roll-Up (HP-Up)"),
    0x66: ("SND_SFX_EXIT_ASCENT", "Quest Clear Exit Door Ascent"),
    0x67: ("SND_SFX_FAIRY_VANISH", "Fairy Rescue Monster Vanish Poof"),
    0x69: ("SND_SFX_MON_HIT_0", "Monster Attack Miss (0 dmg)"),
    0x6A: ("SND_SFX_MON_HIT_SM", "Monster Hits Player (1-5 dmg)"),
    0x6B: ("SND_SFX_MON_HIT_LG", "Monster Hits Player (>=12 dmg)"),
    0x6C: ("SND_SFX_TALLY_FAIRY", "Quest Clear Q4 Fairy Fly-Out"),
    0x6D: ("SND_SFX_FAIRY_UNLOCK", "Key / Fairy Cage Unlock"),
    0x6E: ("SND_SFX_LOW_HP_2", "Low-HP Warning (HP = 2)"),
    0x6F: ("SND_SFX_LOW_HP_3", "Low-HP Warning (HP = 3)"),
    0x70: ("SND_SFX_FAIGAA", "Faigaa 2x2 Spell"),
    0x71: ("SND_SFX_HIT_LG", "Player Attack Heavy Hit (>=12 dmg)"),
}

CHANNEL_BIT_NAMES = [
    (0x01, "ch0_sfx_pulse1"),
    (0x02, "ch1_sfx_pulse2"),
    (0x04, "ch2_sfx_noise"),
    (0x08, "ch3_bgm_pulse1"),
    (0x10, "ch4_bgm_pulse2"),
    (0x20, "ch5_bgm_wave"),
    (0x40, "ch6_bgm_perc"),
]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _u16(buf: bytes, gb_addr: int) -> int:
    off = gb_addr - 0x4000
    return buf[off] | (buf[off + 1] << 8)


def _put_u16(buf: bytearray, gb_addr: int, val: int) -> None:
    if not (0 <= val <= 0xFFFF):
        raise ValueError(f"u16 out of range at 0x{gb_addr:04X}: {val}")
    off = gb_addr - 0x4000
    buf[off] = val & 0xFF
    buf[off + 1] = (val >> 8) & 0xFF


def _parse_int(val: Any) -> int:
    if isinstance(val, bool):
        raise ValueError(f"Expected int/hex, got bool {val!r}")
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        return int(val, 0)
    raise ValueError(f"Expected int/hex, got {val!r}")


# ---------------------------------------------------------------------------
# Bank 2 1-Bit PCM Voice Sample <-> 8-bit Mono WAV
# ---------------------------------------------------------------------------

def pcm_bitstream_to_wav_samples(bitstream: bytes) -> bytes:
    """Decode Bank 2 1-bit MSB-first PCM bitstream into 8-bit unsigned PCM samples.
    Bit 1 -> 0xE0 (high DAC level), Bit 0 -> 0x20 (low DAC level).
    """
    out = bytearray(len(bitstream) * 8)
    idx = 0
    for byte in bitstream:
        for bit in range(7, -1, -1):
            out[idx] = 0xE0 if ((byte >> bit) & 1) else 0x20
            idx += 1
    return bytes(out)


def wav_samples_to_pcm_bitstream(samples: bytes, *, max_bytes: int = PCM_BITSTREAM_LEN) -> bytes:
    """Encode 8-bit unsigned mono WAV samples (>= 0x80 -> bit 1, < 0x80 -> bit 0)
    into Bank 2 MSB-first 1-bit PCM bytes, ensuring no payload byte equals 0x33
    (which would prematurely terminate `PlayPcmVoiceSample`!).
    """
    n_bytes = (len(samples) + 7) // 8
    if n_bytes > max_bytes:
        raise ValueError(
            f"PCM WAV has {len(samples)} samples ({n_bytes} packed bytes), "
            f"exceeding Bank 2 slot capacity {max_bytes} bytes ({max_bytes * 8} samples)"
        )
    out = bytearray(n_bytes)
    for bi in range(n_bytes):
        val = 0
        for bit in range(8):
            si = bi * 8 + bit
            s = samples[si] if si < len(samples) else 0x80
            if s >= 0x80:
                val |= 1 << (7 - bit)
        if val == PCM_SENTINEL_BYTE:
            # Flip LSB so edited WAVs never accidentally hit the 0x33 EOF sentinel
            val = 0x32
        out[bi] = val
    return bytes(out)


def _write_mono_u8_wav(path: Path, samples: bytes, sample_rate: int = PCM_SAMPLE_RATE_HZ) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(1)
        wf.setframerate(sample_rate)
        wf.writeframes(samples)


def _read_mono_u8_wav(path: Path) -> tuple[bytes, int]:
    with wave.open(str(path), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if ch != 1:
        raise ValueError(f"{path}: expected 1-channel (mono) WAV, got {ch} channels")
    if sw == 1:
        return raw, rate
    if sw == 2:
        # Convert signed 16-bit little-endian to unsigned 8-bit cleanly
        out = bytearray(len(raw) // 2)
        for i in range(0, len(raw), 2):
            s16 = int.from_bytes(raw[i : i + 2], "little", signed=True)
            out[i // 2] = ((s16 + 32768) >> 8) & 0xFF
        return bytes(out), rate
    raise ValueError(f"{path}: unsupported WAV sample width {sw} bytes (expected 1 or 2)")


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------

def extract_audio_to_dir(out_dir: Path, *, lang: str = "en") -> dict[str, Any]:
    """Extract ALL Bank 2 PCM & Bank 7 Konami audio assets into `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    b2 = eac.build_bank_image(PCM_BANK, lang)
    b7 = eac.build_bank_image(SND_BANK, lang)

    # 1. Bank 2 1-bit PCM Voice Sample ($798D-$7FFF)
    pcm_region = b2[PCM_REGION_START - 0x4000 : PCM_REGION_END - 0x4000 + 1]
    wave_ram = pcm_region[:PCM_WAVE_RAM_LEN]
    bitstream = pcm_region[PCM_WAVE_RAM_LEN : PCM_WAVE_RAM_LEN + PCM_BITSTREAM_LEN]
    sentinel = pcm_region[PCM_WAVE_RAM_LEN + PCM_BITSTREAM_LEN]
    assert sentinel == PCM_SENTINEL_BYTE, f"Expected 0x33 sentinel at $7FB1, got 0x{sentinel:02X}"
    trailing = pcm_region[PCM_WAVE_RAM_LEN + PCM_BITSTREAM_LEN + 1 :]

    wav_samples = pcm_bitstream_to_wav_samples(bitstream)
    wav_path = out_dir / "bank2_pcm_voice.wav"
    _write_mono_u8_wav(wav_path, wav_samples, PCM_SAMPLE_RATE_HZ)

    pcm_meta = {
        "schema_version": 1,
        "id": "bank2_pcm_voice",
        "bank": PCM_BANK,
        "gb_addr": f"0x{PCM_REGION_START:04X}-0x{PCM_REGION_END:04X}",
        "wav_file": "bank2_pcm_voice.wav",
        "sample_rate_hz": PCM_SAMPLE_RATE_HZ,
        "bitstream_bytes": PCM_BITSTREAM_LEN,
        "sample_count": PCM_BITSTREAM_LEN * 8,
        "sentinel_addr": f"0x{PCM_SENTINEL_ADDR:04X}",
        "sentinel_byte": f"0x{PCM_SENTINEL_BYTE:02X}",
        "wave_ram_hex": wave_ram.hex(),
        "trailing_bytes_hex": trailing.hex(),
        "original_bitstream_sha256": _sha256(bitstream),
        "notes": (
            "Played on Quest Clear banner drop (25.006 frames) via Bank 2 PlayPcmVoiceSample. "
            "Edit bank2_pcm_voice.wav (mono 8-bit or 16-bit WAV, <= 12,448 samples) to replace "
            "the voice clip; unmodified WAV preserves original bytes 100% verbatim."
        ),
    }
    (out_dir / "bank2_pcm_voice.json").write_text(
        json.dumps(pcm_meta, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    # 2. Bank 7 baseline binary ($4CE6-$7CEE)
    snd_region = b7[SND_REGION_START - 0x4000 : SND_REGION_END - 0x4000 + 1]
    (out_dir / "bank7_sequences_raw.bin").write_bytes(snd_region)

    # 3. Note Frequency Table ($4CE6-$4D8F, 85 entries)
    notes = [_u16(b7, NOTE_FREQ_ADDR + i * 2) for i in range(NOTE_FREQ_COUNT)]
    (out_dir / "bank7_note_freq_table.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "bank": SND_BANK,
                "gb_addr": f"0x{NOTE_FREQ_ADDR:04X}-0x{NOTE_FREQ_ADDR + NOTE_FREQ_COUNT * 2 - 1:04X}",
                "count": NOTE_FREQ_COUNT,
                "notes": "85-entry Game Boy APU 11-bit period values (0..2047) for notes 0..84.",
                "periods": notes,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )

    # 4. CH3 Wave RAM Instruments ($4D90-$4E2F)
    wave_ptrs = [f"0x{_u16(b7, WAVE_PTR_ADDR + i * 2):04X}" for i in range(WAVE_PTR_COUNT)]
    wave_patterns = []
    for wi in range(WAVE_DATA_COUNT):
        addr = WAVE_DATA_ADDR + wi * 16
        raw = b7[addr - 0x4000 : addr - 0x4000 + 16]
        wave_patterns.append(
            {
                "index": wi,
                "gb_addr": f"0x{addr:04X}",
                "bytes_hex": raw.hex(),
                "nibbles": [n for byte in raw for n in ((byte >> 4) & 0xF, byte & 0xF)],
            }
        )
    (out_dir / "bank7_waveforms.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "bank": SND_BANK,
                "ptr_table_addr": f"0x{WAVE_PTR_ADDR:04X}",
                "wave_ptrs": wave_ptrs,
                "patterns": wave_patterns,
                "notes": "8 unique 32-sample 4-bit CH3 Wave RAM instruments ($4DB0-$4E2F). Edit nibbles (32 ints 0..15) or bytes_hex.",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )

    # 5. Volume Envelope Tables ($4E30-$4FAF)
    env_ptrs = [_u16(b7, ENV_PTR_ADDR + i * 2) for i in range(ENV_PTR_COUNT)]
    seen_env_addrs: set[int] = set()
    env_scripts = []
    for addr in sorted(set(env_ptrs)):
        if addr in seen_env_addrs or addr >= SND_PTR_ADDR:
            continue
        seen_env_addrs.add(addr)
        end = addr
        while end <= SND_PTR_ADDR + 1 and b7[end - 0x4000] != 0xFF:
            end += 1
        raw = b7[addr - 0x4000 : end - 0x4000 + 1]
        env_scripts.append(
            {
                "gb_addr": f"0x{addr:04X}",
                "len": len(raw),
                "bytes_hex": raw.hex(),
            }
        )
    (out_dir / "bank7_envelopes.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "bank": SND_BANK,
                "ptr_table_addr": f"0x{ENV_PTR_ADDR:04X}",
                "ptrs": [f"0x{p:04X}" for p in env_ptrs],
                "scripts": env_scripts,
                "notes": "Volume envelope byte scripts ($4E68-$4FAF, 0xFF terminated). Preserve len when editing in place.",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )

    # 6. Vibrato Tables ($5400-$54B4)
    vib_ptrs = [_u16(b7, VIB_PTR_ADDR + i * 2) for i in range(VIB_PTR_COUNT)]
    vib_scripts = []
    for addr in sorted(set(vib_ptrs)):
        end = addr
        while end < 0x5500 and b7[end - 0x4000] != 0xFF:
            end += 1
        raw = b7[addr - 0x4000 : end - 0x4000 + 1]
        vib_scripts.append(
            {
                "gb_addr": f"0x{addr:04X}",
                "len": len(raw),
                "bytes_hex": raw.hex(),
            }
        )
    (out_dir / "bank7_vibrato.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "bank": SND_BANK,
                "ptr_table_addr": f"0x{VIB_PTR_ADDR:04X}",
                "ptrs": [f"0x{p:04X}" for p in vib_ptrs],
                "scripts": vib_scripts,
                "notes": "Vibrato delta scripts ($5424-$54B4, 0xFF terminated). Preserve len when editing in place.",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )

    # 7. Percussion SFX Map ($531C-$532B)
    perc_bytes = [int(b7[PERC_MAP_ADDR - 0x4000 + i]) for i in range(PERC_MAP_COUNT)]
    (out_dir / "bank7_percussion_map.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "bank": SND_BANK,
                "gb_addr": f"0x{PERC_MAP_ADDR:04X}-0x{PERC_MAP_ADDR + PERC_MAP_COUNT - 1:04X}",
                "sfx_ids": [f"0x{v:02X}" for v in perc_bytes],
                "notes": "Maps BGM percussion note nibble (0..15) to SFX sound ID.",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )

    # 8. Full 114-Slot Sound Catalog ($4FB0-$5093 + headers)
    slots = []
    for sid in range(SND_SLOT_COUNT):
        hdr_addr = _u16(b7, SND_PTR_ADDR + sid * 2)
        sym, desc = SOUND_SLOT_NAMES.get(sid, (f"SND_SLOT_{sid:02X}", "Unused / internal slot"))
        entry: dict[str, Any] = {
            "id": f"0x{sid:02X}",
            "symbol": sym,
            "description": desc,
            "header_addr": f"0x{hdr_addr:04X}",
        }
        if SND_REGION_START <= hdr_addr <= SND_REGION_END - 1:
            prio = int(b7[hdr_addr - 0x4000])
            mask = int(b7[hdr_addr - 0x4000 + 1])
            ch_list = []
            p = hdr_addr + 2
            for bit, cname in CHANNEL_BIT_NAMES:
                if mask & bit:
                    ch_ptr = _u16(b7, p)
                    ch_list.append({"channel": cname, "seq_addr": f"0x{ch_ptr:04X}"})
                    p += 2
            entry["priority"] = f"0x{prio:02X}"
            entry["channel_mask"] = f"0x{mask:02X}"
            entry["channels"] = ch_list
        slots.append(entry)

    (out_dir / "bank7_sound_catalog.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "bank": SND_BANK,
                "ptr_table_addr": f"0x{SND_PTR_ADDR:04X}",
                "slot_count": SND_SLOT_COUNT,
                "notes": (
                    "All 114 Konami sound engine slots (0x00..0x71). Edit header_addr/priority/channels "
                    "(or add a 'patches': [{'gb_addr': '0x....', 'bytes_hex': '...'}] list at top level "
                    "to patch raw Bank 7 sequence bytes in place)."
                ),
                "patches": [],
                "slots": slots,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )

    index_doc = {
        "schema_version": 1,
        "lang": lang,
        "bank2_pcm": {
            "gb_addr": f"0x{PCM_REGION_START:04X}-0x{PCM_REGION_END:04X}",
            "size": PCM_REGION_SIZE,
            "sha256": _sha256(pcm_region),
            "files": ["bank2_pcm_voice.wav", "bank2_pcm_voice.json"],
        },
        "bank7_audio": {
            "gb_addr": f"0x{SND_REGION_START:04X}-0x{SND_REGION_END:04X}",
            "size": SND_REGION_SIZE,
            "sha256": _sha256(snd_region),
            "files": [
                "bank7_sequences_raw.bin",
                "bank7_note_freq_table.json",
                "bank7_waveforms.json",
                "bank7_envelopes.json",
                "bank7_vibrato.json",
                "bank7_percussion_map.json",
                "bank7_sound_catalog.json",
            ],
        },
    }
    (out_dir / "index.json").write_text(
        json.dumps(index_doc, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return index_doc


# ---------------------------------------------------------------------------
# Packing & Bank Override Hook
# ---------------------------------------------------------------------------

def _pack_bank2_pcm(bank_buf: bytearray, audio_dir: Path) -> list[str]:
    meta_path = audio_dir / "bank2_pcm_voice.json"
    wav_path = audio_dir / "bank2_pcm_voice.wav"
    if not meta_path.is_file() and not wav_path.is_file():
        return []
    if not meta_path.is_file():
        raise FileNotFoundError(f"Missing {meta_path}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    wave_ram = bytes.fromhex(meta["wave_ram_hex"])
    if len(wave_ram) != PCM_WAVE_RAM_LEN:
        raise ValueError(f"bank2_pcm_voice.json: wave_ram_hex must be {PCM_WAVE_RAM_LEN} bytes")
    trailing = bytes.fromhex(meta["trailing_bytes_hex"])
    expected_trailing = PCM_REGION_SIZE - PCM_WAVE_RAM_LEN - PCM_BITSTREAM_LEN - 1
    if len(trailing) != expected_trailing:
        raise ValueError(f"bank2_pcm_voice.json: trailing_bytes_hex must be {expected_trailing} bytes")

    wav_file = audio_dir / meta.get("wav_file", "bank2_pcm_voice.wav")
    if not wav_file.is_file():
        raise FileNotFoundError(f"Missing PCM WAV file: {wav_file}")
    samples, _rate = _read_mono_u8_wav(wav_file)

    # Re-encode WAV to 1-bit bitstream; if samples match original decoded WAV verbatim,
    # preserve exact original bitstream bytes (0 drift even if original had any special byte).
    orig_bitstream = bytes(
        bank_buf[PCM_BITSTREAM_START - 0x4000 : PCM_SENTINEL_ADDR - 0x4000]
    )
    if samples == pcm_bitstream_to_wav_samples(orig_bitstream):
        bitstream = orig_bitstream
    else:
        encoded = wav_samples_to_pcm_bitstream(samples, max_bytes=PCM_BITSTREAM_LEN)
        if len(encoded) < PCM_BITSTREAM_LEN:
            # Pad with silent alternating 0x55 (neutral mid-DC) or keep sentinel at end
            bitstream = encoded + bytes([0x55] * (PCM_BITSTREAM_LEN - len(encoded)))
        else:
            bitstream = encoded

    region = wave_ram + bitstream + bytes([PCM_SENTINEL_BYTE]) + trailing
    assert len(region) == PCM_REGION_SIZE
    off = PCM_REGION_START - 0x4000
    bank_buf[off : off + PCM_REGION_SIZE] = region
    return ["bank2_pcm_voice"]


def _pack_bank7_audio(bank_buf: bytearray, audio_dir: Path) -> list[str]:
    patched: list[str] = []

    raw_path = audio_dir / "bank7_sequences_raw.bin"
    if raw_path.is_file():
        raw = raw_path.read_bytes()
        if len(raw) != SND_REGION_SIZE:
            raise ValueError(f"{raw_path}: length {len(raw)} != {SND_REGION_SIZE}")
        off = SND_REGION_START - 0x4000
        bank_buf[off : off + SND_REGION_SIZE] = raw
        patched.append("bank7_sequences_raw")

    # Note Frequency Table
    notes_path = audio_dir / "bank7_note_freq_table.json"
    if notes_path.is_file():
        doc = json.loads(notes_path.read_text(encoding="utf-8"))
        periods = doc["periods"]
        if len(periods) != NOTE_FREQ_COUNT:
            raise ValueError(f"{notes_path}: expected {NOTE_FREQ_COUNT} periods, got {len(periods)}")
        for i, val in enumerate(periods):
            iv = _parse_int(val)
            if not (0 <= iv <= 0x07FF):
                raise ValueError(f"{notes_path}: period[{i}]={iv} outside 11-bit range 0..2047")
            _put_u16(bank_buf, NOTE_FREQ_ADDR + i * 2, iv)
        patched.append("bank7_note_freq_table")

    # Waveforms
    waves_path = audio_dir / "bank7_waveforms.json"
    if waves_path.is_file():
        doc = json.loads(waves_path.read_text(encoding="utf-8"))
        wptrs = doc["wave_ptrs"]
        if len(wptrs) != WAVE_PTR_COUNT:
            raise ValueError(f"{waves_path}: expected {WAVE_PTR_COUNT} wave_ptrs")
        for i, p in enumerate(wptrs):
            _put_u16(bank_buf, WAVE_PTR_ADDR + i * 2, _parse_int(p))
        for pat in doc["patterns"]:
            addr = _parse_int(pat["gb_addr"])
            if not (WAVE_DATA_ADDR <= addr <= WAVE_DATA_ADDR + (WAVE_DATA_COUNT - 1) * 16):
                raise ValueError(f"{waves_path}: wave addr 0x{addr:04X} out of bounds")
            if "nibbles" in pat:
                nibs = pat["nibbles"]
                if len(nibs) != 32:
                    raise ValueError(f"{waves_path}: wave at 0x{addr:04X} must have 32 nibbles")
                b_from_nib = bytes(((int(nibs[k]) & 0xF) << 4) | (int(nibs[k + 1]) & 0xF) for k in range(0, 32, 2))
                # If bytes_hex was explicitly edited to differ from original while nibbles wasn't,
                # check consistency; prefer nibbles if bytes_hex matches original bank bytes.
                b_hex = bytes.fromhex(pat["bytes_hex"]) if "bytes_hex" in pat else b_from_nib
                if len(b_hex) != 16:
                    raise ValueError(f"{waves_path}: bytes_hex must be 16 bytes")
                cur = bytes(bank_buf[addr - 0x4000 : addr - 0x4000 + 16])
                if b_from_nib != b_hex:
                    # Pick whichever one differs from baseline; if both differ, fail loudly!
                    if b_from_nib == cur:
                        raw_w = b_hex
                    elif b_hex == cur:
                        raw_w = b_from_nib
                    else:
                        raise ValueError(
                            f"{waves_path}: wave at 0x{addr:04X} has conflicting edits in nibbles and bytes_hex"
                        )
                else:
                    raw_w = b_from_nib
            else:
                raw_w = bytes.fromhex(pat["bytes_hex"])
                if len(raw_w) != 16:
                    raise ValueError(f"{waves_path}: bytes_hex must be 16 bytes")
            bank_buf[addr - 0x4000 : addr - 0x4000 + 16] = raw_w
        patched.append("bank7_waveforms")

    # Envelopes
    env_path = audio_dir / "bank7_envelopes.json"
    if env_path.is_file():
        doc = json.loads(env_path.read_text(encoding="utf-8"))
        ptrs = doc["ptrs"]
        if len(ptrs) != ENV_PTR_COUNT:
            raise ValueError(f"{env_path}: expected {ENV_PTR_COUNT} ptrs")
        for i, p in enumerate(ptrs):
            _put_u16(bank_buf, ENV_PTR_ADDR + i * 2, _parse_int(p))
        for sc in doc["scripts"]:
            addr = _parse_int(sc["gb_addr"])
            raw_s = bytes.fromhex(sc["bytes_hex"])
            if len(raw_s) != int(sc["len"]):
                raise ValueError(
                    f"{env_path}: script at 0x{addr:04X} len {len(raw_s)} != slot len {sc['len']}"
                )
            if not (0x4E68 <= addr and addr + len(raw_s) <= SND_PTR_ADDR + 2):
                raise ValueError(f"{env_path}: script at 0x{addr:04X} out of envelope region")
            bank_buf[addr - 0x4000 : addr - 0x4000 + len(raw_s)] = raw_s
        patched.append("bank7_envelopes")

    # Vibrato
    vib_path = audio_dir / "bank7_vibrato.json"
    if vib_path.is_file():
        doc = json.loads(vib_path.read_text(encoding="utf-8"))
        ptrs = doc["ptrs"]
        if len(ptrs) != VIB_PTR_COUNT:
            raise ValueError(f"{vib_path}: expected {VIB_PTR_COUNT} ptrs")
        for i, p in enumerate(ptrs):
            _put_u16(bank_buf, VIB_PTR_ADDR + i * 2, _parse_int(p))
        for sc in doc["scripts"]:
            addr = _parse_int(sc["gb_addr"])
            raw_s = bytes.fromhex(sc["bytes_hex"])
            if len(raw_s) != int(sc["len"]):
                raise ValueError(
                    f"{vib_path}: script at 0x{addr:04X} len {len(raw_s)} != slot len {sc['len']}"
                )
            if not (0x5424 <= addr and addr + len(raw_s) <= 0x5500):
                raise ValueError(f"{vib_path}: script at 0x{addr:04X} out of vibrato region")
            bank_buf[addr - 0x4000 : addr - 0x4000 + len(raw_s)] = raw_s
        patched.append("bank7_vibrato")

    # Percussion map
    perc_path = audio_dir / "bank7_percussion_map.json"
    if perc_path.is_file():
        doc = json.loads(perc_path.read_text(encoding="utf-8"))
        ids = doc["sfx_ids"]
        if len(ids) != PERC_MAP_COUNT:
            raise ValueError(f"{perc_path}: expected {PERC_MAP_COUNT} sfx_ids")
        for i, sid in enumerate(ids):
            v = _parse_int(sid)
            if not (0 <= v <= 0xFF):
                raise ValueError(f"{perc_path}: sfx_id[{i}] out of byte range")
            bank_buf[PERC_MAP_ADDR - 0x4000 + i] = v
        patched.append("bank7_percussion_map")

    # Sound catalog slot pointers, headers, and explicit byte patches
    cat_path = audio_dir / "bank7_sound_catalog.json"
    if cat_path.is_file():
        doc = json.loads(cat_path.read_text(encoding="utf-8"))
        slots = doc["slots"]
        if len(slots) != SND_SLOT_COUNT:
            raise ValueError(f"{cat_path}: expected {SND_SLOT_COUNT} slots")
        for idx, slot in enumerate(slots):
            sid = _parse_int(slot["id"])
            if sid != idx:
                raise ValueError(f"{cat_path}: slot[{idx}] has id {slot['id']}")
            hdr_addr = _parse_int(slot["header_addr"])
            _put_u16(bank_buf, SND_PTR_ADDR + sid * 2, hdr_addr)
            if "priority" in slot and "channel_mask" in slot and "channels" in slot:
                if not (SND_REGION_START <= hdr_addr <= SND_REGION_END - 1):
                    raise ValueError(f"{cat_path}: slot 0x{sid:02X} header_addr 0x{hdr_addr:04X} out of bounds")
                prio = _parse_int(slot["priority"])
                mask = _parse_int(slot["channel_mask"])
                bank_buf[hdr_addr - 0x4000] = prio & 0xFF
                bank_buf[hdr_addr - 0x4000 + 1] = mask & 0xFF
                p = hdr_addr + 2
                for ch in slot["channels"]:
                    _put_u16(bank_buf, p, _parse_int(ch["seq_addr"]))
                    p += 2
        for patch in doc.get("patches", []):
            paddr = _parse_int(patch["gb_addr"])
            pdata = bytes.fromhex(patch["bytes_hex"])
            if not (SND_REGION_START <= paddr and paddr + len(pdata) - 1 <= SND_REGION_END):
                raise ValueError(f"{cat_path}: patch at 0x{paddr:04X} ({len(pdata)} B) out of Bank 7 audio bounds")
            bank_buf[paddr - 0x4000 : paddr - 0x4000 + len(pdata)] = pdata
        patched.append("bank7_sound_catalog")

    return patched


def apply_audio_dir_overrides(
    bank: int, bank_img: bytes, audio_dir: Path
) -> tuple[bytes, list[str]]:
    """Patch Bank 2 (PCM voice) or Bank 7 (Konami audio) from an extracted `audio_dir`."""
    if bank not in (PCM_BANK, SND_BANK):
        return bank_img, []
    buf = bytearray(bank_img)
    if bank == PCM_BANK:
        patched = _pack_bank2_pcm(buf, audio_dir)
    else:
        patched = _pack_bank7_audio(buf, audio_dir)
    assert len(buf) == 0x4000
    return bytes(buf), patched


def verify_audio_roundtrip() -> int:
    """Self-test 100% lossless round-trip + live edit propagation + negative controls."""
    with tempfile.TemporaryDirectory(prefix="cn_audio_verify_") as td:
        out_dir = Path(td) / "audio"
        idx = extract_audio_to_dir(out_dir, lang="en")
        assert (out_dir / "bank2_pcm_voice.wav").is_file()
        assert (out_dir / "bank7_sound_catalog.json").is_file()

        b2_orig = eac.build_bank_image(2, "en")
        b7_orig = eac.build_bank_image(7, "en")
        b2_rt, p2 = apply_audio_dir_overrides(2, b2_orig, out_dir)
        b7_rt, p7 = apply_audio_dir_overrides(7, b7_orig, out_dir)
        if b2_rt != b2_orig:
            raise AssertionError("Bank 2 PCM lossless round-trip mismatch!")
        if b7_rt != b7_orig:
            raise AssertionError("Bank 7 audio lossless round-trip mismatch!")

        # Test live WAV edit propagation
        samples, rate = _read_mono_u8_wav(out_dir / "bank2_pcm_voice.wav")
        mut = bytearray(samples)
        mut[0:8] = bytes([0xE0, 0x20, 0xE0, 0x20, 0xE0, 0x20, 0xE0, 0x20])
        _write_mono_u8_wav(out_dir / "bank2_pcm_voice.wav", bytes(mut), rate)
        b2_ed, _ = apply_audio_dir_overrides(2, b2_orig, out_dir)
        assert b2_ed[PCM_BITSTREAM_START - 0x4000] == 0xAA, "WAV edit did not propagate to Bank 2 $799D!"
        assert b2_ed[: PCM_BITSTREAM_START - 0x4000] == b2_orig[: PCM_BITSTREAM_START - 0x4000]

        # Test live Bank 7 waveform edit propagation
        wpath = out_dir / "bank7_waveforms.json"
        wdoc = json.loads(wpath.read_text(encoding="utf-8"))
        orig_n0 = wdoc["patterns"][0]["nibbles"][0]
        wdoc["patterns"][0]["nibbles"][0] = (orig_n0 + 1) & 0xF
        wpath.write_text(json.dumps(wdoc, indent=2), encoding="utf-8")
        b7_ed, _ = apply_audio_dir_overrides(7, b7_orig, out_dir)
        assert b7_ed[WAVE_DATA_ADDR - 0x4000] != b7_orig[WAVE_DATA_ADDR - 0x4000]

        # Negative control: oversized WAV must fail loudly
        _write_mono_u8_wav(out_dir / "bank2_pcm_voice.wav", bytes([0x80] * (PCM_BITSTREAM_LEN * 8 + 16)), rate)
        try:
            apply_audio_dir_overrides(2, b2_orig, out_dir)
            raise AssertionError("Oversized PCM WAV should have raised ValueError!")
        except ValueError:
            pass

        print(
            f"OK: Audio round-trip 100% lossless "
            f"(Bank 2 PCM sha256={idx['bank2_pcm']['sha256'][:12]}, "
            f"Bank 7 audio sha256={idx['bank7_audio']['sha256'][:12]}, "
            f"patched={p2 + p7}, edit+NC verified)"
        )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract/pack Cave Noire Bank 2 PCM & Bank 7 audio assets.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--extract", action="store_true")
    group.add_argument("--pack", action="store_true")
    group.add_argument("--verify", action="store_true")
    parser.add_argument("--lang", choices=("en", "jp"), default="en")
    parser.add_argument("--in", dest="in_dir", type=Path, default=None)
    parser.add_argument("--out", dest="out_dir", type=Path, default=None)
    args = parser.parse_args()

    if args.verify:
        return verify_audio_roundtrip()

    if args.extract:
        out_dir = args.out_dir or (REPO_ROOT / "scratch" / "extracted_assets" / "audio")
        idx = extract_audio_to_dir(out_dir, lang=args.lang)
        print(
            f"Extracted audio assets ({args.lang.upper()}) to {out_dir} "
            f"(Bank 2 PCM {idx['bank2_pcm']['size']} B + Bank 7 audio {idx['bank7_audio']['size']} B)"
        )
        return 0

    if args.pack:
        if args.in_dir is None or args.out_dir is None:
            raise SystemExit("--pack requires --in <audio_dir> and --out <bank_out_dir>")
        args.out_dir.mkdir(parents=True, exist_ok=True)
        for bank in (2, 7):
            base = eac.build_bank_image(bank, args.lang)
            patched, names = apply_audio_dir_overrides(bank, base, args.in_dir)
            dest = args.out_dir / f"bank{bank}_{args.lang}.bin"
            dest.write_bytes(patched)
            print(f"Packed Bank {bank} -> {dest} ({len(patched)} B, patched={names})")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
