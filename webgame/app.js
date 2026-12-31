/*
 * Cave Noire Enhanced — WebAssembly Frontend (webgame/app.js)
 *
 * Authentic 160x144 DMG renderer + Konami Bank 7 4-channel GB APU audio +
 * combat/spell VFX & floating damage numbers + boot/floor/clear/gameover
 * cutscenes + Enhanced 15s AUTO AI.
 */

import { GameBoyApu, SND } from "./apu.js";

const INPUT = {
  NONE:   0x00,
  RIGHT:  0x01,
  LEFT:   0x02,
  UP:     0x04,
  DOWN:   0x08,
  A:      0x10,
  B:      0x20,
  SELECT: 0x40,
  START:  0x80,
};

const SCENE = {
  TITLE: 0,
  GUILD: 1,
  CONFIG_AVATAR: 2,
  CONFIG_NAME: 3,
  QUEST_SELECT: 4,
  LEVEL_SELECT: 5,
  QUEST_CONFIRM: 6,
  CHARACTER_SHEET: 7,
  ITEM_LOADOUT: 8,
  DUNGEON_READY: 9,
  DUNGEON: 10,
  CONFIG_MENU: 11,
};

const SUB = {
  EXPLORE: 0,
  TARGET_ADJ: 1,
  ITEM_MENU: 2,
  AIM_CURSOR: 3,
  ADJ_ITEM: 4,
  ITEM_SLOT: 5,
  POPUP: 6,
  PAUSE_MENU: 7,
  PAUSE_STATUS: 8,
  PAUSE_MAP: 9,
};

/* Exact CnEventType enum from c_src/cn_core.h */
const EV = {
  NONE: 0,
  SCENE_CHANGED: 1,
  FLOOR_ENTERED: 2,
  FLOOR_GEN_FAILED: 3,
  QUEST_COMPLETED: 4,
  QUEST_CLEARED: 5,
  PLAYER_DIED: 6,
  SAVE_LOADED: 7,
  SAVE_WRITTEN: 8,
  SAVE_FAILED: 9,
  PLAYER_MOVED: 10,
  ROOM_CHANGED: 11,
  ACTION_BLOCKED: 12,
  SECRET_OPENED: 13,
  WARPED: 14,
  HOLE_FELL: 15,
  PLAYER_ATTACKED: 16,
  MONSTER_ATTACKED: 17,
  PLAYER_POISONED: 18,
  CHEST_OPENED: 19,
  ITEM_PICKED_UP: 20,
  GOLD_PICKED_UP: 21,
  ITEM_USED: 22,
  ITEM_DROPPED: 23,
  FAIRY_RESCUED: 24,
  TARGET_CHANGED: 25,
  SUBSTATE_CHANGED: 26,
  TURN_ADVANCED: 27,
  WAITED: 28,
};

/* Exact ItemId enum from c_src/game_model.h:81-116 */
const ITEM = {
  NONE:     0x00,
  HEAL:     0x01,
  ANTIDOTE: 0x02,
  FIRE:     0x03,
  STAIRS:   0x04,
  BOULDER:  0x05,
  LUCK:     0x06,
  ORB:      0x07,
  ATTACK:   0x08,
  DEFENSE:  0x09,
  CLOAK:    0x0A,
  HEAL_B:   0x0B,
  FLIGHT:   0x0C,
  LAMPLIT:  0x0D,
  FAIGAA:   0x0E,
  GOLD:     0x10,
  HP_UP:    0x12,
  CHANGE:   0x13,
  KEY:      0x14,
  SWORD_1:  0x18,
};

const QUEST_NAMES = ["", "Monster", "Gold", "Orb", "Fairy"];

/* Exact Bank 0 $2D6B item icon group table (floor overlay strip index 0..8) */
const ITEM_ICON_GROUP = [
  0, 2, 2, 1, 1, 1, 3, 6, 3, 3, 3, 1, 3, 1, 1, 1,
  8, 8, 2, 3, 7, 1, 1, 1, 4, 4, 4, 4, 5, 5, 5, 5,
];

/* Exact Bank 1 $6443 / $6447 Name Entry 4x15 grid coordinates (screen px = OAM - 8 / - 16) */
const NAME_GRID_Y = [0x58 - 16, 0x68 - 16, 0x78 - 16, 0x88 - 16];
const NAME_GRID_X = [
  0x18, 0x20, 0x28, 0x30, 0x38,
  0x48, 0x50, 0x58, 0x60, 0x68,
  0x78, 0x80, 0x88, 0x90, 0x98,
].map((x) => x - 8);

/* Exact Bank 1 $6211-$6230 Quest Confirm target digit positions (screen px) */
const CONFIRM_TARGET_POS = [
  { y: 0x50 - 16, x0: 0x5A - 8, x1: 0x62 - 8 }, // Monster
  { y: 0x58 - 16, x0: 0x58 - 8, x1: 0x60 - 8 }, // Gold
  { y: 0x60 - 16, x0: 0x44 - 8, x1: 0x4C - 8 }, // Orb
  { y: 0x60 - 16, x0: 0x48 - 8, x1: 0x50 - 8 }, // Fairy
];

/* 4-shade DMG Palettes: [lightest (0), light (1), dark (2), darkest (3)] */
const PALETTES = {
  dmg:    [[224, 248, 208], [136, 192, 112], [52, 104, 86],  [8, 24, 32]],
  pocket: [[232, 236, 224], [168, 174, 160], [88, 94, 84],   [20, 24, 20]],
  amber:  [[255, 236, 184], [218, 164, 72],  [128, 76, 24],  [32, 16, 8]],
  bw:     [[255, 255, 255], [176, 176, 176], [88, 88, 88],   [0, 0, 0]],
};

/* DMG 4-step white fade BGP remaps matching c_src/anim_trans_gb.c FADE_OUT_PAL */
const DMG_BGP_MAP = {
  0xE4: [0, 1, 2, 3], // Normal
  0x90: [0, 0, 1, 2], // Light fade 1
  0x40: [0, 0, 0, 1], // Light fade 2
  0x00: [0, 0, 0, 0], // Full white
  0xFF: [3, 3, 3, 3], // Full dark
};

const SRAM_STORAGE_KEY = "cave_noire_enhanced_sram_v1";
const IDLE_FRAMES_LIMIT = 900; // 15 seconds @ 60 Hz

/* Crisp 5x7 pixel font for DMG UI digits, HUD & floating damage numbers */
const FONT_5X7 = {
  " ": [0,0,0,0,0,0,0],
  "!": [4,4,4,4,4,0,4],
  ".": [0,0,0,0,0,0,4],
  ":": [0,4,0,0,0,4,0],
  "/": [1,1,2,4,8,16,16],
  "-": [0,0,0,14,0,0,0],
  "+": [0,4,4,31,4,4,0],
  "?": [14,17,1,2,4,0,4],
  "*": [0,21,14,31,14,21,0],
  "<": [2,4,8,16,8,4,2],
  ">": [8,4,2,1,2,4,8],
  "(": [2,4,8,8,8,4,2],
  ")": [8,4,2,2,2,4,8],
  "0": [14,17,19,21,25,17,14],
  "1": [4,12,4,4,4,4,14],
  "2": [14,17,1,6,8,16,31],
  "3": [14,17,1,6,1,17,14],
  "4": [2,6,10,18,31,2,2],
  "5": [31,16,30,1,1,17,14],
  "6": [6,8,16,30,17,17,14],
  "7": [31,1,2,4,8,8,8],
  "8": [14,17,17,14,17,17,14],
  "9": [14,17,17,15,1,2,12],
  "A": [14,17,17,31,17,17,17],
  "B": [30,17,17,30,17,17,30],
  "C": [14,17,16,16,16,17,14],
  "D": [30,17,17,17,17,17,30],
  "E": [31,16,16,30,16,16,31],
  "F": [31,16,16,30,16,16,16],
  "G": [14,17,16,23,17,17,15],
  "H": [17,17,17,31,17,17,17],
  "I": [14,4,4,4,4,4,14],
  "J": [7,2,2,2,2,18,12],
  "K": [17,18,20,24,20,18,17],
  "L": [16,16,16,16,16,16,31],
  "M": [17,27,21,21,17,17,17],
  "N": [17,25,21,19,17,17,17],
  "O": [14,17,17,17,17,17,14],
  "P": [30,17,17,30,16,16,16],
  "Q": [14,17,17,17,21,18,13],
  "R": [30,17,17,30,20,18,17],
  "S": [15,16,16,14,1,1,30],
  "T": [31,4,4,4,4,4,4],
  "U": [17,17,17,17,17,17,14],
  "V": [17,17,17,17,17,10,4],
  "W": [17,17,17,21,21,27,17],
  "X": [17,17,10,4,10,17,17],
  "Y": [17,17,10,4,4,4,4],
  "Z": [31,1,2,4,8,16,31],
};

/* -------------------------------------------------------------------------
 * Helpers
 * ------------------------------------------------------------------------- */
async function loadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`Failed to load image: ${url}`));
    img.src = url;
  });
}

function decodeCharmapNameRaw(bytes) {
  // EN Cave Noire Charmap A: 0..25=A..Z, 26..51=a..z, 52='.', 53='!', 0x3A=space
  let out = "";
  for (let i = 0; i < bytes.length; i++) {
    const b = bytes[i];
    if (b === 0x3a) out += " ";
    else if (b < 26) out += String.fromCharCode(65 + b);
    else if (b < 52) out += String.fromCharCode(65 + (b - 26));
    else if (b === 52) out += ".";
    else if (b === 53) out += "!";
    else out += " ";
  }
  return out.replace(/\s+$/g, "");
}

function decodeCharmapName(bytes) {
  return decodeCharmapNameRaw(bytes).trim() || "PENTARO";
}

function formatItemName(raw) {
  if (!raw) return "";
  if (raw.startsWith("[SWORD]")) return `${raw.slice(7)} SWD`;
  if (raw.startsWith("[SHIELD]")) return `${raw.slice(8)} SHD`;
  return raw;
}

/* Dynamic snapshot reader aligned to webgame/wasm_entry.c exports */
function readSnapshot(memU8, ptr, monsOff, eventsOff) {
  const u8 = (off) => memU8[ptr + off];
  const u16 = (off) => memU8[ptr + off] | (memU8[ptr + off + 1] << 8);
  const slice = (off, len) => memU8.slice(ptr + off, ptr + off + len);

  const monCount = u8(81);
  const mons = [];
  for (let i = 0; i < monCount; i++) {
    const base = monsOff + i * 12;
    mons.push({
      class_id: u8(base + 0),
      row: u8(base + 1),
      col: u8(base + 2),
      width: u8(base + 3),
      height: u8(base + 4),
      hp: u8(base + 5),
      flags: u8(base + 6),
      is_sleeping_mimic: u8(base + 7),
      slot_index: u8(base + 8),
      defense: u8(base + 9),
      anim_state: u8(base + 10),
      anim_mask: u8(base + 11),
    });
  }

  const evCount = u8(14);
  const events = [];
  for (let i = 0; i < evCount; i++) {
    const base = eventsOff + i * 8;
    events.push({
      type: u8(base + 0),
      a: u8(base + 1),
      b: u8(base + 2),
      c: u8(base + 3),
      d: u8(base + 4),
      value: u16(base + 6),
    });
  }

  return {
    scene: u8(0),
    current_floor: u8(1),
    max_floor: u8(2),
    run_outcome: u8(3),
    substate: u8(4),
    popup_kind: u8(5),
    last_world_event: u8(6),
    sram_valid: u8(7),
    turn_count: u16(8),
    rng_state: u16(10),
    visited_rooms: u16(12),
    stat_popup_kind: u8(15),
    avatar: u8(16),
    name: slice(17, 8),
    name_len: u8(25),
    hp: u8(26),
    max_hp: u8(27),
    attack: u8(28),
    defense: u8(29),
    lucky: u8(30),
    eff_attack: u8(31),
    eff_defense: u8(32),
    sword_bonus: u8(33),
    shield_bonus: u8(34),
    active_buff: u8(35),
    buff_turns: u8(36),
    poison_turns: u8(37),
    player_row: u8(38),
    player_col: u8(39),
    player_facing: u8(40),
    warning_flags: u8(41),
    active_room: u8(42),
    room_count: u8(43),
    theme_id: u8(44),
    is_dark_floor: u8(45),
    quest_type: u8(47),
    quest_level: u8(48),
    quest_target: u8(49),
    quest_progress: u8(50),
    quest_complete: u8(51),
    unlocked_level: Array.from(slice(52, 4)),
    selected_level: Array.from(slice(56, 4)),
    guild_cursor: u8(60),
    map_row: u8(61),
    map_col: u8(62),
    confirm_cursor: u8(63),
    config_option: u8(64),
    config_confirm: u8(65),
    name_grid_row: u8(66),
    name_grid_col: u8(67),
    loadout_revealed: u8(68),
    bgm_muted: u8(69),
    auto_enabled: u8(70),
    target_kind: u8(71),
    target_slot: u8(72),
    cursor_row: u8(73),
    cursor_col: u8(74),
    item_menu_action: u8(75),
    item_menu_cursor: u8(76),
    pending_pickup_id: u8(77),
    pending_item_id: u8(78),
    last_damage: u8(79),
    last_orb_scan_result: u8(80),
    mon_count: monCount,
    last_combat_actor: u8(82),
    inventory: Array.from(slice(83, 8)),
    tiles: slice(91, 80),
    overlay_items: slice(171, 80),
    dark_mask: slice(251, 80),
    floor_grid: slice(331, 64),
    room_open_exits: slice(395, 9),
    mons,
    events,
  };
}

/* -------------------------------------------------------------------------
 * Main Application State, Cutscenes, Animations & VFX
 * ------------------------------------------------------------------------- */
const canvas = document.getElementById("screen");
const ctx = canvas.getContext("2d", { willReadFrequently: true });
const offscreen = document.createElement("canvas");
offscreen.width = 160;
offscreen.height = 144;
const octx = offscreen.getContext("2d", { willReadFrequently: true });

const statusStrip = document.getElementById("statusStrip");
const autoPill = document.getElementById("autoPill");
const eventLogEl = document.getElementById("eventLog");
const paletteSelect = document.getElementById("paletteSelect");
const muteBtn = document.getElementById("muteBtn");
const statsBtn = document.getElementById("statsBtn");
const resetSaveBtn = document.getElementById("resetSaveBtn");

const apu = new GameBoyApu();

const state = {
  wasm: null,
  memU8: null,
  snapPtr: 0,
  sramPtr: 0,
  monsOff: 0,
  eventsOff: 0,
  snap: null,
  assets: {},
  paletteKey: "dmg",
  frame: 0,
  lastTs: 0,
  idleFrames: 0,
  aiActive: false,
  aiStepCooldown: 0,
  logs: [],

  // Authentic DMG BGP fade state (0xE4 normal, 0x90, 0x40, 0x00 white)
  bgp: 0xE4,

  // Boot Intro Cutscene ("konami" -> "gargoyle" -> "spiral" -> null)
  intro: {
    phase: "konami",
    timer: 0,
    titleBgmStarted: false,
  },

  // Guild Stats Overlay (START+LEFT+B or Stats button)
  guildStatsOpen: false,
  guildStatsPage: 0,

  // Quest Clear Result Certificate sub-page
  clearCertPage: false,

  // Transition cutscene overlay (floor banner, room fade, warp, collapse->gameover)
  // { kind, timer, duration, floor, questType, prevSnap, bgp, onDone }
  transition: null,

  // Active combat / spell / item VFX overlays & floating damage popups
  vfx: [],
  floats: [],
  shakeHero: 0,
  shakeMonSlot: -1,
  shakeMonTimer: 0,
  ghostMon: null, // Keeps killed monster briefly visible during hit-flash + dissolve!
  screenShake: 0,

  // Held keys for START+LEFT+B Guild Stats combo
  heldKeys: new Set(),
};

function logEvent(msg) {
  state.logs.unshift(msg);
  if (state.logs.length > 32) state.logs.pop();
  eventLogEl.innerHTML = state.logs.map((l) => `<li>${l}</li>`).join("");
}

function saveSramToStorage() {
  try {
    const sram = state.memU8.slice(state.sramPtr, state.sramPtr + 512);
    let bin = "";
    for (let i = 0; i < sram.length; i++) bin += String.fromCharCode(sram[i]);
    localStorage.setItem(SRAM_STORAGE_KEY, btoa(bin));
  } catch {
    // Ignore storage quota errors
  }
}

function loadSramFromStorage() {
  try {
    const raw = localStorage.getItem(SRAM_STORAGE_KEY);
    if (!raw) return;
    const bin = atob(raw);
    if (bin.length !== 512) return;
    for (let i = 0; i < 512; i++) {
      state.memU8[state.sramPtr + i] = bin.charCodeAt(i);
    }
  } catch {
    // Fresh SRAM
  }
}

function refreshSnapshot() {
  state.memU8 = new Uint8Array(state.wasm.memory.buffer);
  state.snap = readSnapshot(state.memU8, state.snapPtr, state.monsOff, state.eventsOff);
}

/* Spawn crisp floating damage / status number */
function addFloatText(text, px, py, duration = 42, delay = 0) {
  state.floats.push({ text: String(text), x: px, y: py, timer: 0, duration, delay });
}

/* Spawn visual effect (slash, blast, reticule, sparkle, ring, dissolve) */
function addVfx(vfxObj) {
  state.vfx.push({ timer: 0, delay: 0, ...vfxObj });
}

/* Find which monster was hit or killed between prevSnap and nextSnap */
function findAffectedMonster(prevSnap, nextSnap) {
  // 1. Check monster that disappeared (killed)
  for (const pm of prevSnap.mons) {
    const still = nextSnap.mons.find((nm) => nm.slot_index === pm.slot_index);
    if (!still) return { mon: pm, killed: true };
  }
  // 2. Check monster whose HP dropped
  for (const pm of prevSnap.mons) {
    const nm = nextSnap.mons.find((x) => x.slot_index === pm.slot_index);
    if (nm && nm.hp < pm.hp) return { mon: nm, killed: false };
  }
  // 3. Fallback: targeted monster slot or cursor cell
  if (prevSnap.target_kind === 1) {
    const tm = prevSnap.mons.find((m) => m.slot_index === prevSnap.target_slot);
    if (tm) return { mon: tm, killed: false };
  }
  if (prevSnap.substate === SUB.AIM_CURSOR || prevSnap.substate === SUB.TARGET_ADJ) {
    const hit = prevSnap.mons.find(
      (m) =>
        prevSnap.cursor_row >= m.row &&
        prevSnap.cursor_row < m.row + m.height &&
        prevSnap.cursor_col >= m.col &&
        prevSnap.cursor_col < m.col + m.width
    );
    if (hit) return { mon: hit, killed: false };
  }
  // 4. Fallback: monster adjacent in player facing direction
  const dr = [0, 0, -1, 1][prevSnap.player_facing & 3];
  const dc = [1, -1, 0, 0][prevSnap.player_facing & 3];
  const tr = prevSnap.player_row + dr;
  const tc = prevSnap.player_col + dc;
  const adj = prevSnap.mons.find(
    (m) => tr >= m.row && tr < m.row + m.height && tc >= m.col && tc < m.col + m.width
  );
  if (adj) return { mon: adj, killed: false };
  return null;
}

/* -------------------------------------------------------------------------
 * Authentic Audio, VFX, Damage Numbers & Cutscene Event Dispatcher
 * ------------------------------------------------------------------------- */
function dispatchStepEffects(prev, next, inputBits) {
  const events = next.events;
  const hasEv = (t) => events.some((e) => e.type === t);
  const getEv = (t) => events.find((e) => e.type === t);

  const playerAtk = getEv(EV.PLAYER_ATTACKED);
  const monAtk    = getEv(EV.MONSTER_ATTACKED);
  const diedEv    = getEv(EV.PLAYER_DIED);
  const clearEv   = getEv(EV.QUEST_CLEARED);
  const compEv    = getEv(EV.QUEST_COMPLETED);
  const floorEv   = getEv(EV.FLOOR_ENTERED);
  const roomEv    = getEv(EV.ROOM_CHANGED);
  const holeEv    = getEv(EV.HOLE_FELL);
  const warpEv    = getEv(EV.WARPED);
  const itemUsed  = getEv(EV.ITEM_USED);

  // 1. Scene transitions & BGM selection (matching c_src/sound_gb.c)
  if (next.scene !== prev.scene) {
    state.guildStatsOpen = false;
    state.clearCertPage = false;

    if (next.scene === SCENE.GUILD) {
      if (prev.scene === SCENE.TITLE) apu.play(SND.SFX_CONFIRM);
      apu.play(SND.BGM_GUILD);
      logEvent("Entered Guild Hall.");
    } else if (next.scene === SCENE.TITLE) {
      apu.play(SND.BGM_TITLE);
    } else if (next.scene === SCENE.DUNGEON) {
      // Entering B1F: authentic floor banner cutscene!
      apu.play(SND.STOP_BGM);
      apu.play(SND.SFX_BANNER_BELL);
      apu.playDelayed(next.avatar === 0 ? SND.SFX_BANNER_AV0 : SND.SFX_BANNER_AV1, 14);
      state.transition = {
        kind: "floor_banner",
        timer: 0,
        duration: 58,
        floor: next.current_floor,
        questType: next.quest_type,
        questLevel: next.quest_level,
        onDone: () => apu.playDungeonBgm(state.snap, false),
      };
      logEvent(`Entered ${QUEST_NAMES[next.quest_type]} L${next.quest_level} B${next.current_floor}F.`);
    } else if (next.scene === SCENE.ITEM_LOADOUT) {
      apu.play(SND.SFX_MENU_OK);
    } else {
      apu.play(SND.SFX_MENU_OK);
    }
  } else if (inputBits !== INPUT.NONE) {
    // Non-dungeon menu cursor / confirm / cancel sounds
    if (next.scene !== SCENE.DUNGEON) {
      if (next.scene === SCENE.GUILD && prev.auto_enabled !== next.auto_enabled) {
        apu.play(SND.SFX_CONFIRM);
        logEvent(`AUTO AI ${next.auto_enabled ? "ON (15s idle)" : "OFF"}.`);
      } else if (next.scene === SCENE.LEVEL_SELECT && (inputBits & (INPUT.UP | INPUT.DOWN))) {
        apu.play(SND.SFX_LEVEL_STEP);
      } else if (next.scene === SCENE.CONFIG_NAME && (inputBits & INPUT.A)) {
        apu.play(SND.SFX_NAME_TYPE);
      } else if (inputBits & (INPUT.UP | INPUT.DOWN | INPUT.LEFT | INPUT.RIGHT)) {
        apu.play(next.scene === SCENE.QUEST_CONFIRM ? SND.SFX_CURSOR_CONFIRM : SND.SFX_CURSOR);
      } else if (inputBits & INPUT.B) {
        apu.play(SND.SFX_CURSOR_ALT);
      }
    }
  }

  // Loadout item reveal chime
  if (next.scene === SCENE.ITEM_LOADOUT && next.loadout_revealed > prev.loadout_revealed) {
    apu.play(SND.SFX_LOADOUT_ITEM);
  }

  // Pause menu BGM / AUTO toggles & cursor
  if (next.scene === SCENE.DUNGEON) {
    if (prev.bgm_muted !== next.bgm_muted) {
      apu.play(SND.SFX_CONFIRM);
      if (next.bgm_muted) apu.play(SND.STOP_BGM);
      else apu.playDungeonBgm(next, true);
      logEvent(`BGM ${next.bgm_muted ? "OFF" : "ON"}.`);
    }
    if (prev.auto_enabled !== next.auto_enabled) {
      apu.play(SND.SFX_CONFIRM);
      logEvent(`Pause AUTO AI ${next.auto_enabled ? "ON" : "OFF"}.`);
    }
    if (next.substate === SUB.PAUSE_MENU && prev.substate !== SUB.PAUSE_MENU) {
      apu.play(SND.SFX_CURSOR_ALT);
    } else if (
      (next.substate === SUB.PAUSE_MENU || next.substate === SUB.ITEM_MENU || next.substate === SUB.ITEM_SLOT) &&
      inputBits & (INPUT.UP | INPUT.DOWN | INPUT.LEFT | INPUT.RIGHT)
    ) {
      apu.play(SND.SFX_CURSOR);
    }
  }

  // 2. Combat: Player Attack / Spell Damage + Floating Damage Numbers!
  let monRetalDelay = 0;
  if (playerAtk) {
    const dmg = playerAtk.a;
    const killed = playerAtk.b !== 0;
    const hitInfo = findAffectedMonster(prev, next);
    const isFire = prev.substate === SUB.AIM_CURSOR && prev.pending_item_id === ITEM.FIRE;
    const isFaigaa = prev.substate === SUB.AIM_CURSOR && prev.pending_item_id === ITEM.FAIGAA;

    const tx = hitInfo
      ? hitInfo.mon.col * 16 + hitInfo.mon.width * 8
      : prev.cursor_col * 16 + 8;
    const ty = hitInfo
      ? hitInfo.mon.row * 16 + hitInfo.mon.height * 8
      : prev.cursor_row * 16 + 8;

    if (isFire) {
      apu.play(SND.SFX_FIRE);
      addVfx({ kind: "fire", x: prev.cursor_col * 16 + 8, y: prev.cursor_row * 16 + 8, duration: 24 });
    } else if (isFaigaa) {
      apu.play(SND.SFX_FAIGAA);
      addVfx({ kind: "faigaa", x: prev.cursor_col * 16 + 16, y: prev.cursor_row * 16 + 16, duration: 28 });
    } else {
      addVfx({ kind: "slash", x: tx, y: ty, duration: 16 });
      if (!killed) apu.playPlayerHit(dmg);
    }

    if (hitInfo) {
      if (killed) {
        state.ghostMon = { mon: hitInfo.mon, timer: 0, duration: 24 };
        addVfx({ kind: "dissolve", x: tx, y: ty, duration: 24, delay: 8 });
        if (isFire || isFaigaa) apu.playDelayed(SND.SFX_MONSTER_KILL, 14);
        else apu.play(SND.SFX_MONSTER_KILL);
      } else {
        state.shakeMonSlot = hitInfo.mon.slot_index;
        state.shakeMonTimer = 16;
      }
    }

    // Floating damage number right above the monster!
    addFloatText(dmg === 0 ? "0" : String(dmg), tx, Math.max(10, ty - 8), 40, 2);
    monRetalDelay = 16;

    const monName = hitInfo
      ? (state.assets.strings.monsters[hitInfo.mon.class_id - 2] || `MON#${hitInfo.mon.class_id}`)
      : "Monster";
    logEvent(killed
      ? `Slayed ${monName} (${dmg} dmg)!`
      : `Hit ${monName} for ${dmg} dmg.`);
  }

  // 3. Combat: Monster Attack + Windup Reticule + Hero Shake + Floating Damage Number!
  if (monAtk) {
    const rawDmg = monAtk.a;
    const isPoison = rawDmg === 0xFF;
    const hx = next.player_col * 16 + 8;
    const hy = next.player_row * 16 + 8;

    // 4-corner blinking monster windup reticule around player + swing SFX
    addVfx({ kind: "reticule", x: hx, y: hy, duration: 14, delay: monRetalDelay });
    if (monRetalDelay > 0) {
      apu.playDelayed(SND.SFX_MONSTER_SWING, Math.round(monRetalDelay * 0.7));
    } else {
      apu.play(SND.SFX_MONSTER_SWING);
    }

    const hitDelay = monRetalDelay + 8;
    if (hitDelay > 0) {
      apu.playDelayed(
        isPoison ? SND.SFX_PLAYER_POISON
          : rawDmg === 0 ? SND.SFX_MON_HIT_0
          : rawDmg < 6 ? SND.SFX_MON_HIT_SM
          : rawDmg < 12 ? SND.SFX_MON_HIT_MD
          : SND.SFX_MON_HIT_LG,
        hitDelay
      );
    } else {
      apu.playMonsterHit(rawDmg);
    }

    addVfx({ kind: "hero_hit", x: hx, y: hy, duration: 14, delay: hitDelay });
    addFloatText(isPoison ? "PSN!" : (rawDmg === 0 ? "0" : `-${rawDmg}`), hx, Math.max(10, hy - 8), 44, hitDelay);

    if (!diedEv && next.hp >= 1 && next.hp <= 3 && next.hp < prev.hp) {
      apu.playDelayed(
        next.hp === 1 ? SND.SFX_LOW_HP_1 : next.hp === 2 ? SND.SFX_LOW_HP_2 : SND.SFX_LOW_HP_3,
        hitDelay + 18
      );
    }

    logEvent(isPoison
      ? `Poisoned! (${next.poison_turns} turns)`
      : `Took ${rawDmg} dmg! HP ${next.hp}/${next.max_hp}`);
  }

  // 4. Item / Spell VFX (non-damage or utility)
  if (itemUsed) {
    const iid = itemUsed.a;
    const hx = next.player_col * 16 + 8;
    const hy = next.player_row * 16 + 8;
    const tx = prev.cursor_col * 16 + 8;
    const ty = prev.cursor_row * 16 + 8;
    switch (iid) {
      case ITEM.HEAL:
      case ITEM.HEAL_B:
        apu.play(SND.SFX_STAT_UP);
        addVfx({ kind: "sparkle", x: hx, y: hy, duration: 24 });
        addFloatText(`+${Math.max(0, next.hp - prev.hp)}HP`, hx, Math.max(10, hy - 8), 40);
        logEvent(`Healed to ${next.hp}/${next.max_hp} HP.`);
        break;
      case ITEM.ANTIDOTE:
        apu.play(SND.SFX_STAT_UP);
        addVfx({ kind: "sparkle", x: hx, y: hy, duration: 24 });
        addFloatText("CURED!", hx, Math.max(10, hy - 8), 40);
        logEvent("Poison cured!");
        break;
      case ITEM.ATTACK:
      case ITEM.DEFENSE:
        apu.play(SND.SFX_STAT_UP);
        addVfx({ kind: "sparkle", x: hx, y: hy, duration: 24 });
        addFloatText(iid === ITEM.ATTACK ? "ATK+" : "DEF+", hx, Math.max(10, hy - 8), 40);
        break;
      case ITEM.CLOAK:
        apu.play(SND.SFX_CLOAK);
        addVfx({ kind: "ring", x: hx, y: hy, duration: 22 });
        addFloatText("CLOAK", hx, Math.max(10, hy - 8), 36);
        logEvent("Invisibility Cloak active!");
        break;
      case ITEM.LAMPLIT:
        apu.play(SND.SFX_LAMPLIT);
        addVfx({ kind: "light_ring", x: hx, y: hy, duration: 28 });
        logEvent("Lamplit illuminated the room!");
        break;
      case ITEM.FLIGHT:
        apu.play(SND.SFX_FLIGHT);
        addVfx({ kind: "ring", x: hx, y: hy, duration: 20 });
        logEvent("Flew to new tile!");
        break;
      case ITEM.CHANGE:
        apu.play(SND.SFX_CHANGE);
        addVfx({ kind: "sparkle", x: tx, y: ty, duration: 26 });
        logEvent("Transformed monster!");
        break;
      case ITEM.STAIRS:
        apu.play(SND.SFX_STAIRS_ITEM);
        addVfx({ kind: "sparkle", x: tx, y: ty, duration: 22 });
        break;
      case ITEM.BOULDER:
        apu.play(SND.SFX_BOULDER);
        addVfx({ kind: "sparkle", x: tx, y: ty, duration: 22 });
        break;
      case ITEM.KEY:
        apu.play(SND.SFX_FAIRY_UNLOCK);
        addVfx({ kind: "sparkle", x: tx, y: ty, duration: 26 });
        break;
      case ITEM.FIRE:
        if (!playerAtk) {
          apu.play(SND.SFX_FIRE);
          addVfx({ kind: "fire", x: tx, y: ty, duration: 24 });
        }
        break;
      case ITEM.FAIGAA:
        if (!playerAtk) {
          apu.play(SND.SFX_FAIGAA);
          addVfx({ kind: "faigaa", x: tx + 8, y: ty + 8, duration: 28 });
        }
        break;
      case ITEM.ORB: {
        const r = next.last_orb_scan_result;
        if (r === 7) apu.play(SND.BGM_ORB_SCAN_ORB);
        else if (r === 8) apu.play(SND.BGM_ORB_SCAN_SWORD);
        else if (r === 9) apu.play(SND.BGM_ORB_SCAN_SHIELD);
        else apu.play(SND.BGM_ORB_SCAN_NONE);
        addVfx({ kind: "light_ring", x: hx, y: hy, duration: 28 });
        break;
      }
      default:
        break;
    }
  }

  // 5. Other Dungeon Semantic Events
  for (const ev of events) {
    switch (ev.type) {
      case EV.CHEST_OPENED:
        apu.play(SND.SFX_CHEST_OPEN);
        addVfx({ kind: "sparkle", x: ev.c * 16 + 8, y: ev.b * 16 + 8, duration: 18 });
        break;
      case EV.GOLD_PICKED_UP:
        apu.play(SND.SFX_GOLD);
        addFloatText(`+${ev.a}G`, next.player_col * 16 + 8, Math.max(10, next.player_row * 16 - 4), 38);
        logEvent(`Found ${ev.a} gold! (${next.quest_progress}/${next.quest_target})`);
        break;
      case EV.ITEM_PICKED_UP: {
        // Exact c_src/sound_gb.c:1278 guard: skip confirmation re-emit when dismissing POPUP
        if (prev.substate !== SUB.POPUP && ev.a > 0) {
          const isRare = ev.a >= ITEM.SWORD_1 ||
            (next.quest_type === 3 && ev.a === ITEM.ORB) ||
            (next.quest_type === 4 && ev.a === ITEM.KEY);
          apu.play(isRare ? SND.SFX_PICKUP_RARE : SND.SFX_PICKUP_ITEM);
          const nm = formatItemName(state.assets.strings.items[ev.a]) || `ITEM #${ev.a}`;
          logEvent(`Got ${nm}!`);
        }
        break;
      }
      case EV.ITEM_DROPPED:
        apu.play(SND.SFX_DROP_ITEM);
        break;
      case EV.FAIRY_RESCUED:
        apu.play(SND.SFX_FAIRY_UNLOCK);
        apu.playDelayed(SND.SFX_FAIRY_VANISH, 12);
        if (!next.bgm_muted) apu.playDelayed(SND.BGM_FAIRY_RESCUE, 20);
        addVfx({ kind: "sparkle", x: next.player_col * 16 + 8, y: next.player_row * 16 + 8, duration: 32 });
        addFloatText("FAIRY!", next.player_col * 16 + 8, Math.max(10, next.player_row * 16 - 6), 44);
        logEvent(`Rescued a Fairy! (${ev.a}/${ev.b})`);
        break;
      case EV.SECRET_OPENED:
        apu.play(SND.SFX_SECRET_OPEN);
        logEvent("Discovered secret passage!");
        break;
      case EV.ACTION_BLOCKED:
        apu.play(SND.SFX_BLOCKED);
        break;
      case EV.TARGET_CHANGED:
        if (ev.a !== 0) apu.play(SND.SFX_TARGET_LOCK);
        break;
      case EV.WAITED:
        if (!monAtk && !diedEv) apu.play(SND.SFX_CURSOR);
        break;
      case EV.PLAYER_MOVED: {
        const tile = next.tiles[next.player_row * 10 + next.player_col] & 0x7F;
        if (tile === 0x13) apu.play(SND.SFX_WATER);
        else if (tile === 0x0F) apu.play(SND.SFX_HOLE);
        else if (tile >= 0x19 && tile <= 0x1B) apu.play(SND.SFX_LAVA_BURN);
        // Crumble tile ($0F -> $0E/$1E) collapse SFX matching c_src/sound_gb.c:1357
        if (prev.active_room === next.active_room && prev.current_floor === next.current_floor) {
          const prevIdx = prev.player_row * 10 + prev.player_col;
          const pt = prev.tiles[prevIdx] & 0x7F;
          const nt = next.tiles[prevIdx] & 0x7F;
          if (pt === 0x0F && (nt === 0x0E || nt === 0x1E)) {
            apu.playDelayed(SND.SFX_CRUMBLE, 12);
          }
        }
        break;
      }
      case EV.SUBSTATE_CHANGED:
        if (ev.a === SUB.POPUP && prev.popup_kind === 4 && ev.b === SUB.EXPLORE) {
          apu.playDungeonBgm(next, true);
        }
        break;
      default:
        break;
    }
  }

  // 6. Quest Complete (Exit Door opened!)
  if (compEv) {
    const d = playerAtk ? 22 : 0;
    if (d > 0) {
      apu.playDelayed(SND.SFX_EXIT_APPEAR, d);
      if (!next.bgm_muted) apu.playDelayed(SND.BGM_EXIT_DOOR, d + 16);
    } else {
      apu.play(SND.SFX_EXIT_APPEAR);
      if (!next.bgm_muted) apu.play(SND.BGM_EXIT_DOOR);
    }
    addFloatText("EXIT OPEN!", 80, 56, 56, d);
    logEvent("Objective complete! Exit Door opened!");
  }

  // 7. Room Change / Warp / Stairs / Hole Transitions
  if (warpEv) {
    apu.play(SND.SFX_WARP);
    state.transition = { kind: "room_fade", timer: 0, duration: 16, prevSnap: prev };
  } else if (roomEv && !floorEv && !holeEv) {
    state.transition = { kind: "room_fade", timer: 0, duration: 10, prevSnap: prev };
  }

  if (holeEv) {
    apu.play(SND.SFX_HOLE_FALL);
    state.transition = {
      kind: "hole_fall",
      timer: 0,
      duration: 64,
      floor: next.current_floor,
      questType: next.quest_type,
      questLevel: next.quest_level,
      prevSnap: prev,
      onDone: () => {
        apu.play(SND.SFX_HOLE_CRASH);
        state.screenShake = 12;
        if (next.is_dark_floor !== prev.is_dark_floor) apu.playDungeonBgm(next, false);
      },
    };
    logEvent(`Fell down a hole to B${next.current_floor}F!`);
  } else if (floorEv && prev.scene === SCENE.DUNGEON) {
    apu.play(next.avatar === 0 ? SND.SFX_BANNER_AV0 : SND.SFX_BANNER_AV1);
    state.transition = {
      kind: "floor_banner",
      timer: 0,
      duration: 50,
      floor: next.current_floor,
      questType: next.quest_type,
      questLevel: next.quest_level,
      onDone: () => {
        if (next.is_dark_floor !== prev.is_dark_floor) apu.playDungeonBgm(next, false);
      },
    };
    logEvent(`Descended to B${next.current_floor}F.`);
  }

  // 8. Quest Clear Celebration Cutscene + Bank 2 PCM Victory Voice!
  if (clearEv) {
    state.clearCertPage = false;
    apu.play(SND.STOP_ALL);
    apu.play(SND.SFX_VICTORY);
    state.transition = {
      kind: "quest_clear_intro",
      timer: 0,
      duration: 42,
      prevSnap: prev,
      onDone: () => {
        state.aiStepCooldown = 90;
        apu.playVictoryVoice();
        apu.playDelayed(SND.BGM_QUEST_CLEAR, 26);
      },
    };
    logEvent(`QUEST CLEARED: ${QUEST_NAMES[next.quest_type]} L${next.quest_level}!`);
  }

  // 9. Pre-Game-Over Hero Collapse + 4-Step White Fade -> Game Over Screen!
  if (diedEv) {
    apu.play(SND.STOP_ALL);
    apu.play(SND.SFX_DEFEAT);
    state.transition = {
      kind: "death_collapse",
      timer: 0,
      duration: 64,
      prevSnap: prev,
      onDone: () => {
        state.aiStepCooldown = 90;
        apu.play(SND.BGM_GAME_OVER);
      },
    };
    logEvent("Hero collapsed! Game Over.");
  }

  // Poison tick in EXPLORE dropping HP to 1..3
  if (!monAtk && !diedEv && prev.poison_turns > 0 && next.hp < prev.hp) {
    addFloatText("-1 PSN", next.player_col * 16 + 8, Math.max(10, next.player_row * 16 - 8), 38);
    if (next.hp >= 1 && next.hp <= 3) apu.playLowHp(next.hp);
  }
}

/* -------------------------------------------------------------------------
 * Input Handling (Boot Skip, Stats Overlay, Clear Cert, Core Step)
 * ------------------------------------------------------------------------- */
function skipBootIntro() {
  if (!state.intro.phase) return;
  state.intro.phase = null;
  state.bgp = 0xE4;
  apu.unlock();
  if (!state.intro.titleBgmStarted) {
    state.intro.titleBgmStarted = true;
    apu.play(SND.BGM_TITLE);
  }
  logEvent("Cave Noire Enhanced ready. Press Enter (START) to play!");
}

function toggleGuildStats() {
  if (!state.snap || state.snap.scene !== SCENE.GUILD) return;
  apu.unlock();
  state.guildStatsOpen = !state.guildStatsOpen;
  state.guildStatsPage = 0;
  apu.play(SND.SFX_CURSOR_ALT);
  logEvent(state.guildStatsOpen ? "Opened Guild Clear/Attempt Stats." : "Closed Guild Stats.");
}

function sendPlayerInput(bits) {
  if (!state.wasm || !state.snap) return;
  apu.unlock();
  state.idleFrames = 0;
  state.aiActive = false;

  // Boot intro: any START/A/B skips directly to settled Title screen
  if (state.intro.phase) {
    if (bits & (INPUT.START | INPUT.A | INPUT.B)) skipBootIntro();
    return;
  }

  // Start Title BGM on first unlock if still on Title and not started yet
  if (state.snap.scene === SCENE.TITLE && !state.intro.titleBgmStarted) {
    state.intro.titleBgmStarted = true;
    apu.play(SND.BGM_TITLE);
  }

  // Allow skipping floor banner / fade transition on A/START
  if (state.transition) {
    if (state.transition.kind !== "death_collapse" && (bits & (INPUT.START | INPUT.A))) {
      const done = state.transition.onDone;
      state.transition = null;
      state.bgp = 0xE4;
      if (done) done();
    }
    return;
  }

  // Guild Stats Overlay navigation (LEFT/RIGHT toggles Q1&Q2 <-> Q3&Q4, A/B/START closes)
  if (state.guildStatsOpen) {
    if (bits & (INPUT.LEFT | INPUT.RIGHT | INPUT.UP | INPUT.DOWN)) {
      state.guildStatsPage ^= 1;
      apu.play(SND.SFX_CURSOR);
    } else if (bits & (INPUT.A | INPUT.B | INPUT.START)) {
      state.guildStatsOpen = false;
      apu.play(SND.SFX_CURSOR_ALT);
    }
    return;
  }

  // Quest Clear Celebration -> Result Certificate -> Guild
  if (state.snap.scene === SCENE.DUNGEON && state.snap.run_outcome === 2 && !state.clearCertPage) {
    if (bits & (INPUT.A | INPUT.START)) {
      state.clearCertPage = true;
      apu.play(SND.SFX_CONFIRM);
      return;
    }
  }

  const prev = state.snap;
  state.wasm.wasm_step(bits);
  refreshSnapshot();
  dispatchStepEffects(prev, state.snap, bits);
  saveSramToStorage();
  updateStatusUI();
}

/* -------------------------------------------------------------------------
 * Crisp 160x144 Grayscale Drawing Helpers (Palettized to DMG on Blit)
 * ------------------------------------------------------------------------- */
function drawText(text, x, y, shade = 0) {
  const s = String(text).toUpperCase();
  octx.fillStyle = `rgb(${shade},${shade},${shade})`;
  let cx = x | 0;
  const cy = y | 0;
  for (let i = 0; i < s.length; i++) {
    const glyph = FONT_5X7[s[i]] || FONT_5X7[" "];
    for (let r = 0; r < 7; r++) {
      const bits = glyph[r];
      for (let col = 0; col < 5; col++) {
        if (bits & (16 >> col)) {
          octx.fillRect(cx + col, cy + r, 1, 1);
        }
      }
    }
    cx += 6;
  }
}

function drawTextOutlined(text, cx, y) {
  const s = String(text).toUpperCase();
  const w = s.length * 6;
  const x = Math.max(2, Math.min(158 - w, Math.round(cx - w / 2)));
  octx.fillStyle = "rgb(0,0,0)";
  octx.fillRect(x - 2, y - 2, w + 3, 11);
  octx.fillStyle = "rgb(255,255,255)";
  octx.fillRect(x - 1, y - 1, w + 1, 9);
  drawText(s, x, y, 0);
}

function drawBox(x, y, w, h) {
  octx.fillStyle = "rgb(255,255,255)";
  octx.fillRect(x, y, w, h);
  octx.strokeStyle = "rgb(0,0,0)";
  octx.lineWidth = 2;
  octx.strokeRect(x + 1, y + 1, w - 2, h - 2);
}

function drawMonster(m, shakeX = 0) {
  const A = state.assets;
  const meta = A.monstersMeta[String(m.class_id)];
  if (!meta) return;
  const baseIdx = m.anim_state & 0x7F;
  const toggle = (state.frame & 0x20) !== 0; // Exact 32-frame toggle @ 60 Hz!
  const aidx = toggle ? (baseIdx ^ m.anim_mask) : baseIdx;
  const pose = meta.poses[String(aidx)] || meta.poses[String(meta.base)] || Object.values(meta.poses)[0];
  if (!pose) return;
  octx.drawImage(A.monsters, pose.x, pose.y, pose.w, pose.h, m.col * 16 + shakeX, m.row * 16, pose.w, pose.h);
}

function readClearAttempt(q, lvl) {
  const packed = state.wasm.wasm_read_sram_stats(q, lvl);
  return { clears: packed & 0xFF, attempts: (packed >>> 8) & 0xFF };
}

/* -------------------------------------------------------------------------
 * Boot Intro Cutscene Renderer (Konami -> Fog & Gargoyle -> Spiral Reveal)
 * ------------------------------------------------------------------------- */
function renderBootIntro() {
  const A = state.assets;
  const intro = state.intro;
  octx.fillStyle = "rgb(255,255,255)";
  octx.fillRect(0, 0, 160, 144);

  if (intro.phase === "konami") {
    // Authentic Konami logo sliding window unveil (WY $20 -> $90)
    octx.drawImage(A.konami_bg, 0, 0);
    const wy = Math.min(144, 32 + Math.floor(intro.timer * 1.8));
    if (wy < 144) {
      octx.fillStyle = "rgb(255,255,255)";
      octx.fillRect(0, wy, 160, 144 - wy);
    }
    state.bgp = 0xE4;
  } else if (intro.phase === "gargoyle") {
    // Shimmering dark fog + Gargoyle (class 22!) + slash flash
    const theme0 = A.themes[0];
    const shim = (intro.timer >> 2) & 1;
    for (let r = 0; r < 9; r++) {
      for (let c = 0; c < 10; c++) {
        octx.drawImage(theme0, 33 * 16, 0, 16, 16, c * 16, r * 16, 16, 16);
      }
    }
    if (shim) {
      octx.fillStyle = "rgba(85,85,85,0.18)";
      octx.fillRect(0, 0, 160, 144);
    }
    // Fade in first 24f
    if (intro.timer < 8) state.bgp = 0x00;
    else if (intro.timer < 16) state.bgp = 0x40;
    else if (intro.timer < 24) state.bgp = 0x90;
    else state.bgp = 0xE4;

    // Gargoyle centered at (64, 52), flapping wings + slash flash at t=52..62
    const gMeta = A.monstersMeta["22"];
    if (gMeta && intro.timer >= 20) {
      const poses = Object.values(gMeta.poses);
      const p = poses[(intro.timer >> 4) % poses.length];
      octx.drawImage(A.monsters, p.x, p.y, p.w, p.h, 80 - p.w, 72 - p.h, p.w * 2, p.h * 2);
      if (intro.timer >= 52 && intro.timer < 62) {
        // Gargoyle claw slash flash!
        octx.strokeStyle = "rgb(255,255,255)";
        octx.lineWidth = 3;
        octx.beginPath();
        octx.moveTo(46, 36);
        octx.lineTo(114, 108);
        octx.moveTo(64, 30);
        octx.lineTo(122, 94);
        octx.stroke();
      }
    }
  } else if (intro.phase === "spiral") {
    // Authentic outward tile reveal uncovering settled Cave Noire Title Screen
    state.bgp = 0xE4;
    const theme0 = A.themes[0];
    for (let r = 0; r < 9; r++) {
      for (let c = 0; c < 10; c++) {
        octx.drawImage(theme0, 33 * 16, 0, 16, 16, c * 16, r * 16, 16, 16);
      }
    }
    const radius = (intro.timer / 36) * 120;
    octx.save();
    octx.beginPath();
    octx.rect(80 - radius, 72 - radius * 0.9, radius * 2, radius * 1.8);
    octx.clip();
    octx.drawImage(A.title_bg, 0, 0);
    octx.restore();
  }
}

/* -------------------------------------------------------------------------
 * Scene Renderer (All Authentic Extracted GB Screens)
 * ------------------------------------------------------------------------- */
function renderScene(snap) {
  const A = state.assets;
  octx.fillStyle = "rgb(255,255,255)";
  octx.fillRect(0, 0, 160, 144);
  state.bgp = 0xE4;

  // Boot intro overrides Title
  if (state.intro.phase) {
    renderBootIntro();
    return;
  }

  // Active Cutscene / Transition Overrides
  if (state.transition) {
    const tr = state.transition;
    if (tr.kind === "floor_banner") {
      octx.fillStyle = "rgb(0,0,0)";
      octx.fillRect(0, 0, 160, 144);
      drawBox(20, 42, 120, 56);
      drawText(`${QUEST_NAMES[tr.questType]} LV.${tr.questLevel}`, 34, 52, 0);
      drawText(`FLOOR B${tr.floor}F`, 50, 68, 0);
      const heroImg = snap.avatar === 0 ? A.hero_0 : A.hero_1;
      octx.drawImage(heroImg, 48, 0, 16, 16, 72, 78, 16, 16);
      return;
    }
    if (tr.kind === "hole_fall") {
      if (tr.timer < 24) {
        // Hero sinking down into the hole!
        renderDungeonRoom(tr.prevSnap, { sinkFrac: tr.timer / 24 });
        return;
      }
      octx.fillStyle = "rgb(0,0,0)";
      octx.fillRect(0, 0, 160, 144);
      drawBox(20, 42, 120, 56);
      drawText("FELL INTO HOLE!", 34, 54, 0);
      drawText(`FLOOR B${tr.floor}F`, 50, 72, 0);
      return;
    }
    if (tr.kind === "room_fade") {
      const half = tr.duration >> 1;
      const showPrev = tr.timer < half;
      renderDungeonRoom(showPrev ? tr.prevSnap : snap);
      const d = showPrev ? tr.timer : (tr.duration - tr.timer);
      const frac = d / half;
      state.bgp = frac > 0.7 ? 0x00 : (frac > 0.35 ? 0x40 : 0x90);
      return;
    }
    if (tr.kind === "quest_clear_intro") {
      renderDungeonRoom(tr.prevSnap, { ascendPx: Math.min(28, tr.timer) });
      if (tr.timer > 20) {
        const s = Math.min(3, Math.floor((tr.timer - 20) / 6));
        state.bgp = [0xE4, 0x90, 0x40, 0x00][s];
      }
      return;
    }
    if (tr.kind === "death_collapse") {
      renderDungeonRoom(tr.prevSnap, { collapsed: true });
      if (tr.timer >= 40) {
        const s = Math.min(3, Math.floor((tr.timer - 40) / 6));
        state.bgp = [0xE4, 0x90, 0x40, 0x00][s];
      }
      return;
    }
  }

  /* ---- TITLE ---- */
  if (snap.scene === SCENE.TITLE) {
    octx.drawImage(A.title_bg, 0, 0);
    if ((state.frame >> 4) & 1) {
      octx.fillStyle = "rgba(255,255,255,0.22)";
      octx.fillRect(24, 120, 112, 8);
    }
    return;
  }

  /* ---- GUILD STATS OVERLAY (START+LEFT+B / Stats button) ---- */
  if (snap.scene === SCENE.GUILD && state.guildStatsOpen) {
    octx.drawImage(A.guild_stats_bg, 0, 0);
    const q0 = state.guildStatsPage ? 3 : 1;
    const q1 = q0 + 1;
    // Exact Bank 1 $7838 tile-grid coordinates (8px cells, matching menu_view.c:355):
    // Quest headers at ($988B=col11,row4) and ($9891=col17,row4)
    drawText(String(q0), 89, 33, 0);
    drawText(String(q1), 137, 33, 0);
    // Rows 0..9 at y = 56 + row*8 (row 9 already has baked 'M' in guild_stats_bg!)
    for (let lvl = 1; lvl <= 10; lvl++) {
      const ry = 56 + (lvl - 1) * 8;
      if (lvl <= 9) drawText(String(lvl), 25, ry, 0);
      const s0 = readClearAttempt(q0, lvl);
      const s1 = readClearAttempt(q1, lvl);
      // Clears at col7(56)/col13(104), Attempts at col10(80)/col16(128) — keeping baked '/' at col9/col15!
      drawText(String(s0.clears).padStart(2, "0"), 56, ry, 0);
      drawText(String(s0.attempts).padStart(2, "0"), 80, ry, 0);
      drawText(String(s1.clears).padStart(2, "0"), 104, ry, 0);
      drawText(String(s1.attempts).padStart(2, "0"), 128, ry, 0);
    }
    return;
  }

  /* ---- GUILD ---- */
  if (snap.scene === SCENE.GUILD) {
    octx.drawImage(A.guild_bg, 0, 0);
    const handY = [16, 32, 48][Math.min(2, snap.guild_cursor)];
    octx.drawImage(A.hand_cursor, 24, handY);
    drawText(snap.auto_enabled ? "ON" : "OFF", 65, 52, 0);
    return;
  }

  /* ---- CONFIG MENU (Authentic Bank 4 config_bg.png — OK/NO already baked in!) ---- */
  if (snap.scene === SCENE.CONFIG_MENU) {
    octx.drawImage(A.config_bg, 0, 0);
    // Exact Bank 1 $6896 sprite-text positions & $68D2 hand cursor positions
    drawText("END", 56, 36, 0);
    drawText("RENAME", 56, 60, 0);
    drawText("ERASE", 56, 84, 0);
    if (snap.config_confirm !== 0) {
      octx.drawImage(A.hand_cursor, snap.config_confirm === 1 ? 32 : 80, 112);
    } else {
      const cy = [32, 56, 80][Math.max(0, Math.min(2, snap.config_option - 1))];
      octx.drawImage(A.hand_cursor, 32, cy);
    }
    return;
  }

  /* ---- CONFIG AVATAR / NAME ENTRY (Authentic name_entry_bg.png + char_eyes_0/1!) ---- */
  if (snap.scene === SCENE.CONFIG_AVATAR || snap.scene === SCENE.CONFIG_NAME) {
    octx.drawImage(A.name_entry_bg, 0, 0);
    const eyeF = (state.frame >> 5) & 3;
    // Both avatar portraits inside the two boxes at (40, 16) and (104, 16)
    octx.drawImage(A.char_eyes_0, (snap.avatar === 0 ? eyeF : 0) * 16, 0, 16, 16, 40, 16, 16, 16);
    octx.drawImage(A.char_eyes_1, (snap.avatar === 1 ? eyeF : 0) * 16, 0, 16, 16, 104, 16, 16, 16);

    if (snap.scene === SCENE.CONFIG_AVATAR) {
      octx.drawImage(A.hand_cursor, snap.avatar === 0 ? 18 : 82, 16);
    } else {
      octx.drawImage(A.hand_cursor, 30, 40);
    }

    // Typed name on the 8 dashes (exact menu_view.c:130/169 — only shown during Name Entry, blank stays blank)
    if (snap.scene === SCENE.CONFIG_NAME) {
      const nm = decodeCharmapNameRaw(snap.name);
      for (let i = 0; i < nm.length && i < 8; i++) {
        if (nm[i] !== " ") drawText(nm[i], 48 + i * 8, 44, 0);
      }
      const cx = NAME_GRID_X[Math.min(14, snap.name_grid_col)];
      const cy = NAME_GRID_Y[Math.min(3, snap.name_grid_row)];
      if ((state.frame & 8) === 0) {
        octx.strokeStyle = "rgb(0,0,0)";
        octx.lineWidth = 1;
        octx.strokeRect(cx - 1, cy - 1, 10, 14);
      }
      // Underline active name slot
      const nslot = Math.min(7, snap.name_len);
      octx.fillStyle = "rgb(0,0,0)";
      octx.fillRect(48 + nslot * 8, 53, 6, 2);
    }
    return;
  }

  /* ---- QUEST SELECT & LEVEL SELECT (Authentic quest_map_bg.png!) ---- */
  if (snap.scene === SCENE.QUEST_SELECT || snap.scene === SCENE.LEVEL_SELECT) {
    octx.drawImage(A.quest_map_bg, 0, 0);
    const qkind = snap.map_row === 0
      ? (snap.map_col === 0 ? 2 : 3)
      : (snap.map_col === 0 ? 1 : 4);
    const qidx = qkind - 1;
    const boxes = [
      [24, 80],  // 1: Monster (bottom-left)
      [8,  40],  // 2: Gold (top-left)
      [112, 40], // 3: Orb (top-right)
      [104, 80], // 4: Fairy (bottom-right)
    ];
    const [bx, by] = boxes[qidx];
    if (((state.frame >> 4) & 1) === 0) {
      octx.strokeStyle = "rgb(0,0,0)";
      octx.lineWidth = 2;
      octx.strokeRect(bx, by, 32, 24);
    }
    // Bottom quest/level HUD matching Bank 1 $5FBE
    octx.fillStyle = "rgb(255,255,255)";
    octx.fillRect(0, 126, 160, 18);
    octx.fillStyle = "rgb(0,0,0)";
    octx.fillRect(0, 126, 160, 1);
    const lvl = snap.selected_level[qidx] || 1;
    const maxU = Math.min(10, snap.unlocked_level[qidx] || 1);
    const selQ = snap.scene === SCENE.QUEST_SELECT ? ">" : " ";
    const selL = snap.scene === SCENE.LEVEL_SELECT ? ">" : " ";
    drawText(`${selQ}Q${qkind}:${QUEST_NAMES[qkind]}`, 4, 132, 0);
    drawText(`${selL}L${lvl === 10 ? "M" : lvl}/${maxU === 10 ? "M" : maxU}`, 106, 132, 0);
    return;
  }

  /* ---- QUEST CONFIRM (Authentic quest_confirm_bg_1..4.png!) ---- */
  if (snap.scene === SCENE.QUEST_CONFIRM) {
    const q = Math.max(1, Math.min(4, snap.quest_type || 1));
    octx.drawImage(A.quest_confirm_bgs[q - 1], 0, 0);
    // Quest digit & Level digit matching Bank 1 $6201 EN
    drawText(String(q), 0x54 - 8, 0x38 - 14, 0);
    drawText(snap.quest_level === 10 ? "M" : String(snap.quest_level), 0x84 - 8, 0x38 - 14, 0);
    // Exact target digits in English sentence gap!
    const pos = CONFIRM_TARGET_POS[q - 1];
    const tens = Math.floor(snap.quest_target / 10);
    const ones = snap.quest_target % 10;
    if (tens > 0) drawText(String(tens), pos.x0, pos.y + 2, 0);
    drawText(String(ones), pos.x1, pos.y + 2, 0);
    // OK / NO pointing hand cursor
    const cx = snap.confirm_cursor === 0 ? (0x38 - 8) : (0x58 - 8);
    octx.drawImage(A.hand_cursor, cx, 0x78 - 16);
    return;
  }

  /* ---- CHARACTER SHEET (Authentic char_sheet_bg_0/1 + animated portrait!) ---- */
  if (snap.scene === SCENE.CHARACTER_SHEET) {
    renderAuthenticCharSheet(snap);
    return;
  }

  /* ---- ITEM LOADOUT (Authentic Blessing Tree item_loadout_bg + standing hero!) ---- */
  if (snap.scene === SCENE.ITEM_LOADOUT || snap.scene === SCENE.DUNGEON_READY) {
    octx.drawImage(A.item_loadout_bg, 0, 0);
    for (let i = 0; i < 4; i++) {
      if (i < snap.loadout_revealed && snap.inventory[i] > 0) {
        const ix = 0x20 - 8 + i * 32;
        const iy = 0x58 - 16;
        octx.drawImage(A.item_icons, snap.inventory[i] * 16, 0, 16, 16, ix, iy, 16, 16);
      }
    }
    const lh = snap.avatar === 0 ? A.loadout_hero_0 : A.loadout_hero_1;
    octx.drawImage(lh, 0x50 - 8, 0x78 - 16);
    if (snap.loadout_revealed >= 4 && ((state.frame >> 4) & 1) === 0) {
      drawTextOutlined("PRESS A", 80, 130);
    }
    return;
  }

  /* ---- SCENE_DUNGEON: QUEST CLEAR / RESULT CERTIFICATE ---- */
  if (snap.run_outcome === 2) {
    if (!state.clearCertPage) {
      const qi = Math.max(0, Math.min(3, (snap.quest_type || 1) - 1));
      octx.drawImage(A.quest_clear_bgs[qi], 0, 0);
      // Player name at top ($9845) + exact Bank 3 $6D6D objective count digits in sentence gap (y=34)
      drawText(decodeCharmapName(snap.name), 48, 18, 0);
      const qcDigitX = [52, 76, 62, 64][qi];
      drawText(String(snap.quest_progress).padStart(2, " "), qcDigitX, 34, 0);
      drawTextOutlined("QUEST CLEAR!", 116, 10);
      if ((state.frame >> 4) & 1) drawTextOutlined("PRESS A", 80, 132);
    } else {
      const st = readClearAttempt(snap.quest_type, snap.quest_level);
      drawBox(8, 10, 144, 124);
      drawText("RESULT CERTIFICATE", 26, 20, 0);
      drawText(`${QUEST_NAMES[snap.quest_type]} LV.${snap.quest_level}`, 32, 38, 0);
      drawText(`SCORE : ${snap.quest_progress}/${snap.quest_target}`, 26, 56, 0);
      drawText(`TURNS : ${snap.turn_count}`, 26, 70, 0);
      drawText(`CLEARS: ${st.clears}/${st.attempts}`, 26, 84, 0);
      drawText("PRESS A -> GUILD", 30, 112, 0);
    }
    return;
  }

  /* ---- SCENE_DUNGEON: GAME OVER (Authentic game_over_bg_0/1 — hero stands at y=112..128!) ---- */
  if (snap.run_outcome === 1) {
    octx.drawImage(snap.avatar === 0 ? A.game_over_bg_0 : A.game_over_bg_1, 0, 0);
    drawText(`B${snap.current_floor}F  T:${snap.turn_count}`, 46, 10, 0);
    if ((state.frame >> 4) & 1) drawText("PRESS A -> GUILD", 32, 134, 0);
    return;
  }

  /* ---- PAUSE MENU (Authentic pause_bg.png!) ---- */
  if (snap.substate === SUB.PAUSE_MENU) {
    octx.drawImage(A.pause_bg, 0, 0);
    const py = [24, 48, 72, 96, 120][Math.min(4, snap.item_menu_action)];
    octx.drawImage(A.hand_cursor, 44, py);
    drawText(snap.bgm_muted ? "OFF" : "ON", 92, 76, 0);
    drawText(snap.auto_enabled ? "ON" : "OFF", 98, 100, 0);
    return;
  }

  /* ---- PAUSE STATUS (Authentic Character Sheet!) ---- */
  if (snap.substate === SUB.PAUSE_STATUS) {
    renderAuthenticCharSheet(snap);
    return;
  }

  /* ---- PAUSE FLOOR MAP (Authentic floor_map_bg + 16 floor_map_tiles!) ---- */
  if (snap.substate === SUB.PAUSE_MAP) {
    octx.drawImage(A.floor_map_bg, 0, 0);
    drawText(`B${snap.current_floor}F`, 132, 8, 0);
    // Compute bounding box to center visited rooms cleanly on 160x144
    let minR = 7, maxR = 0, minC = 7, maxC = 0, any = false;
    for (let r = 0; r < 8; r++) {
      for (let c = 0; c < 8; c++) {
        const rid = snap.floor_grid[r * 8 + c];
        if (rid > 0 && (snap.visited_rooms & (1 << (rid - 1)))) {
          any = true;
          if (r < minR) minR = r;
          if (r > maxR) maxR = r;
          if (c < minC) minC = c;
          if (c > maxC) maxC = c;
        }
      }
    }
    if (any) {
      const spanC = maxC - minC + 1;
      const spanR = maxR - minR + 1;
      const ox = Math.floor((160 - spanC * 16) / 2);
      const oy = Math.floor((136 - spanR * 16) / 2) + 4;
      for (let r = minR; r <= maxR; r++) {
        for (let c = minC; c <= maxC; c++) {
          const rid = snap.floor_grid[r * 8 + c];
          if (rid === 0) continue;
          if ((snap.visited_rooms & (1 << (rid - 1))) === 0) continue;
          const ex = snap.room_open_exits[rid - 1] & 0x0F;
          const rx = ox + (c - minC) * 16;
          const ry = oy + (r - minR) * 16;
          octx.drawImage(A.floor_map_tiles, ex * 16, 0, 16, 16, rx, ry, 16, 16);
          if (rid === snap.active_room && ((state.frame >> 4) & 1) === 0) {
            octx.fillStyle = "rgb(0,0,0)";
            octx.fillRect(rx + 5, ry + 5, 6, 6);
          }
        }
      }
    }
    return;
  }

  /* ---- ITEM MENU (Authentic item_menu_bg.png!) ---- */
  if (snap.substate === SUB.ITEM_MENU || snap.substate === SUB.ITEM_SLOT) {
    renderAuthenticItemMenu(snap);
    return;
  }

  /* ---- PICKUP / STAT / ORB SCAN POPUPS (Authentic pickup_gold_bg / pickup_item_bg!) ---- */
  if (snap.substate === SUB.POPUP) {
    if (snap.popup_kind === 1) {
      // pickup_gold_bg.png already has "Gold / found. / Now      Gold" baked in!
      // Exact dungeon_overlay.c:383 OAM positions:
      octx.drawImage(A.pickup_gold_bg, 0, 0);
      const total = snap.quest_type === 2 ? snap.quest_progress : snap.last_damage;
      octx.drawImage(A.item_icons, ITEM.GOLD * 16, 0, 16, 16, 36, 40, 16, 16);
      drawText(String(snap.last_damage).padStart(2, " "), 60, 44, 0);
      drawText(String(total).padStart(2, " "), 62, 92, 0);
      return;
    }
    if (snap.popup_kind === 2) {
      // pickup_item_bg.png already has top name box, "found.", and shadow ellipse baked in!
      // Exact dungeon_overlay.c:394 OAM positions: icon+name in top box (y=48), bouncing hero above shadow (x=40, y=76..82)
      octx.drawImage(A.pickup_item_bg, 0, 0);
      const iid = snap.pending_pickup_id;
      const nm = formatItemName(A.strings.items[iid]) || `ITEM #${iid}`;
      octx.drawImage(A.item_icons, iid * 16, 0, 16, 16, 32, 48, 16, 16);
      drawText(nm, 52, 52, 0);
      const heroImg = snap.avatar === 0 ? A.hero_0 : A.hero_1;
      const bounceY = (state.frame & 16) ? 74 : 80;
      octx.drawImage(heroImg, 48, 0, 16, 16, 40, bounceY, 16, 16);
      return;
    }
    if (snap.popup_kind === 3) {
      renderAuthenticCharSheet(snap);
      drawTextOutlined("STAT UP!", 80, 128);
      return;
    }
    // Orb Scan popup (kind 4)
    renderDungeonRoom(snap);
    drawBox(12, 42, 136, 56);
    drawText("ORB SCAN", 54, 50, 0);
    const scanMsg =
      snap.last_orb_scan_result === 7 ? "ORB ON THIS FLOOR!"
      : snap.last_orb_scan_result === 8 ? "SWORD ON FLOOR!"
      : snap.last_orb_scan_result === 9 ? "SHIELD ON FLOOR!"
      : "NOTHING FOUND...";
    drawText(scanMsg, Math.max(18, Math.floor(80 - scanMsg.length * 3)), 66, 0);
    drawText("PRESS A/B", 52, 82, 85);
    return;
  }

  /* ---- ACTIVE DUNGEON ROOM + VFX + FLOATING DAMAGE NUMBERS ---- */
  renderDungeonRoom(snap);
}

function renderAuthenticCharSheet(snap) {
  const A = state.assets;
  const av = snap.avatar & 1;
  octx.drawImage(av === 0 ? A.char_sheet_bg_0 : A.char_sheet_bg_1, 0, 0);
  // Animated 4-frame hero portrait at exact OAM (Y=0x2C-16=28, X=0x7C-8=116)
  const eyeF = (state.frame >> 5) & 3;
  octx.drawImage(av === 0 ? A.char_eyes_0 : A.char_eyes_1, eyeF * 16, 0, 16, 16, 116, 28, 16, 16);
  // Player name at exact OAM (Y=0x20-16=16, X=0x18-8=16)
  drawText(decodeCharmapName(snap.name), 16, 20, 0);
  // Exact Bank 3 $7D27 stat coordinates (screen px)
  drawText(String(snap.hp).padStart(2, " "), 40, 50, 0);
  drawText(String(snap.max_hp).padStart(2, " "), 64, 50, 0);
  drawText(String(snap.eff_attack).padStart(2, " "), 56, 82, 0);
  drawText(String(snap.eff_defense).padStart(2, " "), 56, 114, 0);
  drawText(String(snap.lucky).padStart(2, " "), 128, 82, 0);
  drawText(snap.poison_turns > 0 ? "PSN" : "OK", 128, 114, 0);
}

function renderAuthenticItemMenu(snap) {
  const A = state.assets;
  // item_menu_bg.png ALREADY has "HP. / G.", "Use  Toss  End", 8 slot frames, and bottom desc box baked in!
  octx.drawImage(A.item_menu_bg, 0, 0);

  // 1. Exact Bank 0 $3B26 top status bar digits (HP, MaxHP, Gold)
  const gold = snap.quest_type === 2 ? snap.quest_progress : 0;
  drawText(String(snap.hp).padStart(2, " "), 48, 12, 0);
  drawText(String(snap.max_hp).padStart(2, " "), 72, 12, 0);
  drawText(String(gold).padStart(2, " "), 114, 12, 0);

  // 2. Exact Bank 0 $3A4D pointing hand cursor next to baked "Use", "Toss", "End"
  const act = Math.min(2, snap.item_menu_action);
  const handX = [16, 56, 96][act];
  if (snap.substate !== SUB.ITEM_MENU || (state.frame & 8) === 0) {
    octx.drawImage(A.hand_cursor, handX, 24);
  }

  // 3. Exact Bank 1 $4E4A 8 inventory icons centered inside baked boxes (x=24,56,88,120; y=48,80)
  for (let s = 0; s < 8; s++) {
    const r = Math.floor(s / 4);
    const c = s % 4;
    const sx = 24 + c * 32;
    const sy = 48 + r * 32;
    const iid = snap.inventory[s];
    if (iid > 0) {
      octx.drawImage(A.item_icons, iid * 16, 0, 16, 16, sx, sy, 16, 16);
    }
    if (snap.substate === SUB.ITEM_SLOT && snap.item_menu_cursor === s && (state.frame & 8) === 0) {
      octx.strokeStyle = "rgb(0,0,0)";
      octx.lineWidth = 2;
      octx.strokeRect(sx - 5, sy - 5, 26, 26);
    }
  }

  // 4. Bottom description box (x=28..132, y=108..132) — exact Bank 0 $3B86 selected item icon + name
  if (snap.substate === SUB.ITEM_SLOT) {
    const selId = snap.inventory[snap.item_menu_cursor] || 0;
    if (selId > 0) {
      const selName = formatItemName(A.strings.items[selId]) || `ITEM #${selId}`;
      octx.drawImage(A.item_icons, selId * 16, 0, 16, 16, 32, 112, 16, 16);
      drawText(selName, 54, 117, 0);
    } else {
      drawText("(EMPTY)", 58, 117, 85);
    }
  }
}

function renderDungeonRoom(snap, opts = {}) {
  const A = state.assets;
  const themeImg = A.themes[snap.theme_id & 3];
  const blink = (state.frame >> 4) & 1;

  octx.save();
  if (state.screenShake > 0) {
    const sx = ((state.screenShake & 1) ? 2 : -2);
    octx.translate(sx, 0);
  }

  // 1. 10x8 Room Metatiles (160x128)
  for (let r = 0; r < 8; r++) {
    for (let c = 0; c < 10; c++) {
      const idx = r * 10 + c;
      const dx = c * 16;
      const dy = r * 16;
      if (snap.dark_mask[idx]) {
        octx.drawImage(themeImg, 33 * 16, 0, 16, 16, dx, dy, 16, 16);
        continue;
      }
      const raw = snap.tiles[idx];
      if (raw & 0x80) {
        const ov = snap.overlay_items[idx];
        const id = (ov & 0x80) ? 0 : (ov & 0x7F);
        const grp = ITEM_ICON_GROUP[id] || 0;
        octx.drawImage(A.floor_overlays, grp * 16, 0, 16, 16, dx, dy, 16, 16);
      } else {
        const tid = Math.min(41, raw & 0x7F);
        octx.drawImage(themeImg, tid * 16, 0, 16, 16, dx, dy, 16, 16);
      }
    }
  }

  // 2. Active-Room Monsters (100% EXACT anim_state ^ anim_mask @ 32-frame toggle!)
  for (const m of snap.mons) {
    const cellIdx = m.row * 10 + m.col;
    if (snap.dark_mask[cellIdx]) {
      // Glowing eyes in darkness (blinking every 32f)
      if ((state.frame & 0x20) === 0) {
        octx.fillStyle = "rgb(255,255,255)";
        octx.fillRect(m.col * 16 + 4, m.row * 16 + 6, 2, 2);
        octx.fillRect(m.col * 16 + 10, m.row * 16 + 6, 2, 2);
      }
      continue;
    }
    const isShaking = state.shakeMonTimer > 0 && m.slot_index === state.shakeMonSlot;
    if (isShaking && (state.shakeMonTimer & 2)) continue; // Hit flash blink
    const sx = isShaking ? ((state.shakeMonTimer & 1) ? 2 : -2) : 0;
    drawMonster(m, sx);
  }

  // Ghost of just-killed monster flashing before dissolve
  if (state.ghostMon && state.ghostMon.timer < 14) {
    if ((state.ghostMon.timer & 2) === 0) {
      drawMonster(state.ghostMon.mon, (state.ghostMon.timer & 1) ? 2 : -2);
    }
  }

  // 3. Player Hero Sprite (Normal / Cloaked / Collapsed / Sinking / Ascending)
  const hx = snap.player_col * 16 + (state.shakeHero > 0 ? ((state.shakeHero & 1) ? 2 : -2) : 0);
  const hy = snap.player_row * 16 - (opts.ascendPx || 0);
  if (opts.collapsed) {
    const dImg = snap.avatar === 0 ? A.hero_0_death : A.hero_1_death;
    octx.drawImage(dImg, hx, hy);
  } else {
    const cloaked = snap.active_buff === ITEM.CLOAK;
    const heroImg = cloaked
      ? (snap.avatar === 0 ? A.hero_0_cloak : A.hero_1_cloak)
      : (snap.avatar === 0 ? A.hero_0 : A.hero_1);
    const fIdx = snap.player_facing & 3;
    const hClip = opts.sinkFrac ? Math.max(1, Math.round(16 * (1 - opts.sinkFrac))) : 16;
    if (!cloaked || (state.frame & 4) === 0) {
      octx.drawImage(heroImg, fIdx * 16, 0, 16, hClip, hx, hy + (16 - hClip), 16, hClip);
    }
  }

  // 4. Target / Aim Cursor Brackets
  if (snap.substate === SUB.TARGET_ADJ || snap.substate === SUB.AIM_CURSOR || snap.substate === SUB.ADJ_ITEM) {
    octx.strokeStyle = blink ? "rgb(0,0,0)" : "rgb(255,255,255)";
    octx.lineWidth = 2;
    const sz = (snap.substate === SUB.AIM_CURSOR && snap.pending_item_id === ITEM.FAIGAA) ? 32 : 16;
    octx.strokeRect(snap.cursor_col * 16 + 1, snap.cursor_row * 16 + 1, sz - 2, sz - 2);
  }

  // 5. Combat & Spell VFX Layer
  renderVfxLayer();

  // 6. Floating Damage & Status Numbers Layer
  for (const fl of state.floats) {
    if (fl.timer < fl.delay) continue;
    const t = fl.timer - fl.delay;
    const lift = Math.min(14, Math.floor(t * 0.45));
    drawTextOutlined(fl.text, fl.x, Math.max(4, fl.y - lift));
  }

  octx.restore();

  // 7. Bottom 16px DMG HUD Bar (y=128..143)
  octx.fillStyle = "rgb(255,255,255)";
  octx.fillRect(0, 128, 160, 16);
  octx.fillStyle = "rgb(0,0,0)";
  octx.fillRect(0, 128, 160, 1);
  drawText(`HP${String(snap.hp).padStart(2, " ")}/${String(snap.max_hp).padStart(2, " ")}`, 2, 133, 0);
  const qLbl = ["", "M", "G", "O", "F"][snap.quest_type] || "Q";
  drawText(`${qLbl}:${snap.quest_progress}/${snap.quest_target}`, 52, 133, 0);
  if (snap.poison_turns > 0) drawText(`PSN${snap.poison_turns}`, 94, 133, 0);
  else if (snap.active_buff > 0) drawText(`BF${snap.buff_turns}`, 96, 133, 0);
  else if (snap.quest_complete) drawText("EXIT", 94, 133, 0);
  else if (snap.warning_flags & 2) drawText("!!", 104, 133, 0);
  else if (snap.warning_flags & 1) drawText("?", 108, 133, 0);
  drawText(`B${snap.current_floor}F`, 136, 133, 0);
}

function renderVfxLayer() {
  for (const v of state.vfx) {
    if (v.timer < v.delay) continue;
    const t = v.timer - v.delay;
    const p = t / v.duration;

    if (v.kind === "slash") {
      // Crisp diagonal DMG sword slash arc
      octx.strokeStyle = (t & 2) ? "rgb(255,255,255)" : "rgb(0,0,0)";
      octx.lineWidth = 3;
      const len = Math.min(14, t * 2);
      octx.beginPath();
      octx.moveTo(v.x - 7, v.y - 7);
      octx.lineTo(v.x - 7 + len, v.y - 7 + len);
      octx.stroke();
      octx.strokeStyle = "rgb(255,255,255)";
      octx.lineWidth = 1;
      octx.beginPath();
      octx.moveTo(v.x - 6, v.y - 7);
      octx.lineTo(v.x - 6 + len, v.y - 7 + len);
      octx.stroke();
    } else if (v.kind === "reticule") {
      // 4-corner blinking monster attack reticule around hero
      if ((t & 2) === 0) {
        const s = 10 - Math.floor(p * 3);
        octx.strokeStyle = "rgb(0,0,0)";
        octx.lineWidth = 2;
        octx.strokeRect(v.x - s, v.y - s, s * 2, s * 2);
      }
    } else if (v.kind === "fire" || v.kind === "faigaa") {
      const maxR = v.kind === "faigaa" ? 22 : 12;
      const r = Math.max(3, Math.round(Math.sin(p * Math.PI) * maxR));
      octx.fillStyle = (t & 2) ? "rgb(255,255,255)" : "rgb(85,85,85)";
      octx.beginPath();
      octx.arc(v.x, v.y, r, 0, Math.PI * 2);
      octx.fill();
      octx.strokeStyle = "rgb(0,0,0)";
      octx.lineWidth = 2;
      octx.stroke();
    } else if (v.kind === "sparkle" || v.kind === "dissolve") {
      for (let i = 0; i < 6; i++) {
        const ang = (i * Math.PI) / 3 + p * 2.5;
        const rad = 3 + p * 12;
        const sx = Math.round(v.x + Math.cos(ang) * rad);
        const sy = Math.round(v.y + Math.sin(ang) * rad);
        octx.fillStyle = (i + t) & 1 ? "rgb(255,255,255)" : "rgb(0,0,0)";
        octx.fillRect(sx - 1, sy - 1, 3, 3);
      }
    } else if (v.kind === "ring" || v.kind === "light_ring") {
      const maxR = v.kind === "light_ring" ? 48 : 16;
      const r = Math.max(2, Math.round(p * maxR));
      octx.strokeStyle = (t & 2) ? "rgb(255,255,255)" : "rgb(0,0,0)";
      octx.lineWidth = 2;
      octx.beginPath();
      octx.arc(v.x, v.y, r, 0, Math.PI * 2);
      octx.stroke();
    }
  }
}

/* Apply DMG 4-shade color palette + active BGP fade remap to visible canvas */
function blitPalettized() {
  const pal = PALETTES[state.paletteKey] || PALETTES.dmg;
  const bgpMap = DMG_BGP_MAP[state.bgp] || DMG_BGP_MAP[0xE4];
  const imgData = octx.getImageData(0, 0, 160, 144);
  const d = imgData.data;
  for (let i = 0; i < d.length; i += 4) {
    const v = d[i];
    const rawShade = v >= 212 ? 0 : (v >= 128 ? 1 : (v >= 42 ? 2 : 3));
    const rgb = pal[bgpMap[rawShade]];
    d[i] = rgb[0];
    d[i + 1] = rgb[1];
    d[i + 2] = rgb[2];
    d[i + 3] = 255;
  }
  ctx.putImageData(imgData, 0, 0);
}

function updateStatusUI() {
  const s = state.snap;
  if (!s) return;
  const sceneNames = [
    "TITLE", "GUILD", "AVATAR", "NAME", "QUEST SELECT", "LEVEL SELECT",
    "CONFIRM", "STATS", "LOADOUT", "READY", "DUNGEON", "CONFIG",
  ];
  const sc = state.intro.phase ? `INTRO (${state.intro.phase.toUpperCase()})` : (sceneNames[s.scene] || `SCENE ${s.scene}`);
  if (s.scene === SCENE.DUNGEON) {
    statusStrip.textContent =
      `${sc} | ${QUEST_NAMES[s.quest_type]} L${s.quest_level} B${s.current_floor}/${s.max_floor}F | ` +
      `HP ${s.hp}/${s.max_hp} ATK ${s.eff_attack} DEF ${s.eff_defense} | ` +
      `Goal ${s.quest_progress}/${s.quest_target} | Turns ${s.turn_count}`;
  } else {
    statusStrip.textContent = `${sc} | Unlocked: M:${s.unlocked_level[0]} G:${s.unlocked_level[1]} O:${s.unlocked_level[2]} F:${s.unlocked_level[3]}`;
  }

  if (!s.auto_enabled) {
    autoPill.textContent = "AUTO: OFF";
    autoPill.className = "auto-pill";
  } else if (state.aiActive) {
    autoPill.textContent = "AUTO: AI PLAYING";
    autoPill.className = "auto-pill active";
  } else {
    const rem = Math.max(0, Math.ceil((IDLE_FRAMES_LIMIT - state.idleFrames) / 60));
    autoPill.textContent = `AUTO: ON (${rem}s)`;
    autoPill.className = "auto-pill armed";
  }
}

/* -------------------------------------------------------------------------
 * 60 Hz Main Loop (Boot Intro + APU 64Hz + VFX/Transitions + 15s AUTO AI)
 * ------------------------------------------------------------------------- */
function advanceTimers() {
  // 1. Boot Intro progression
  if (state.intro.phase) {
    state.intro.timer++;
    if (state.intro.phase === "konami" && state.intro.timer >= 68) {
      state.intro.phase = "gargoyle";
      state.intro.timer = 0;
    } else if (state.intro.phase === "gargoyle") {
      if (state.intro.timer === 52) apu.play(SND.SFX_ATTACK);
      if (state.intro.timer >= 78) {
        state.intro.phase = "spiral";
        state.intro.timer = 0;
      }
    } else if (state.intro.phase === "spiral" && state.intro.timer >= 36) {
      state.intro.phase = null;
      state.bgp = 0xE4;
      if (!state.intro.titleBgmStarted) {
        state.intro.titleBgmStarted = true;
        apu.play(SND.BGM_TITLE);
      }
    }
  }

  // 2. Active transition cutscene
  if (state.transition) {
    state.transition.timer++;
    if (state.transition.timer >= state.transition.duration) {
      const done = state.transition.onDone;
      state.transition = null;
      state.bgp = 0xE4;
      if (done) done();
    }
  }

  // 3. VFX & Floating damage popups
  for (let i = state.vfx.length - 1; i >= 0; i--) {
    const v = state.vfx[i];
    if (v.kind === "hero_hit" && v.timer === v.delay) {
      state.shakeHero = 12;
      state.screenShake = 8;
    }
    v.timer++;
    if (v.timer >= v.delay + v.duration) state.vfx.splice(i, 1);
  }
  for (let i = state.floats.length - 1; i >= 0; i--) {
    state.floats[i].timer++;
    if (state.floats[i].timer >= state.floats[i].delay + state.floats[i].duration) {
      state.floats.splice(i, 1);
    }
  }
  if (state.shakeHero > 0) state.shakeHero--;
  if (state.shakeMonTimer > 0) state.shakeMonTimer--;
  if (state.screenShake > 0) state.screenShake--;
  if (state.ghostMon) {
    state.ghostMon.timer++;
    if (state.ghostMon.timer >= state.ghostMon.duration) state.ghostMon = null;
  }
}

function stepLogicFrame() {
  state.frame++;
  apu.step(1 / 60);
  advanceTimers();

  const s = state.snap;
  if (!s) return;

  // Advance starting-item reveal smoothly in SCENE_ITEM_LOADOUT
  if (s.scene === SCENE.ITEM_LOADOUT && s.loadout_revealed < 4) {
    const prev = state.snap;
    state.wasm.wasm_step(INPUT.NONE);
    refreshSnapshot();
    dispatchStepEffects(prev, state.snap, INPUT.NONE);
  }

  // Enhanced AUTO 15-second idle timer (900 frames @ 60 Hz)
  if (state.snap.auto_enabled && !state.intro.phase && !state.guildStatsOpen) {
    if (state.idleFrames < IDLE_FRAMES_LIMIT) {
      state.idleFrames++;
    } else {
      state.aiActive = true;
      if (!state.transition && state.aiStepCooldown <= 0) {
        if (state.snap.scene === SCENE.DUNGEON && state.snap.run_outcome === 2 && !state.clearCertPage) {
          state.clearCertPage = true;
          state.aiStepCooldown = 45;
        } else {
          const prev = state.snap;
          const entropy = (Date.now() ^ (state.frame * 73)) >>> 0;
          const packed = state.wasm.wasm_ai_choose_and_step(entropy);
          const act = (packed >>> 24) & 0xFF;
          refreshSnapshot();
          dispatchStepEffects(prev, state.snap, act);
          saveSramToStorage();
          state.aiStepCooldown = state.vfx.length > 0 ? 18 : 10;
        }
      } else if (state.aiStepCooldown > 0) {
        state.aiStepCooldown--;
      }
    }
  } else {
    state.idleFrames = 0;
    state.aiActive = false;
  }

  renderScene(state.snap);
  blitPalettized();
  if ((state.frame % 10) === 0) {
    updateStatusUI();
  }
}

function tickFrame(ts) {
  const dt = state.lastTs ? Math.min(0.05, (ts - state.lastTs) / 1000) : (1 / 60);
  state.lastTs = ts;
  // Step audio with real dt while running exact 1 logical frame per RAF
  state.frame++;
  apu.step(dt);
  advanceTimers();

  const s = state.snap;
  if (s) {
    if (s.scene === SCENE.ITEM_LOADOUT && s.loadout_revealed < 4) {
      const prev = state.snap;
      state.wasm.wasm_step(INPUT.NONE);
      refreshSnapshot();
      dispatchStepEffects(prev, state.snap, INPUT.NONE);
    }
    if (state.snap.auto_enabled && !state.intro.phase && !state.guildStatsOpen) {
      if (state.idleFrames < IDLE_FRAMES_LIMIT) {
        state.idleFrames++;
      } else {
        state.aiActive = true;
        if (!state.transition && state.aiStepCooldown <= 0) {
          if (state.snap.scene === SCENE.DUNGEON && state.snap.run_outcome === 2 && !state.clearCertPage) {
            state.clearCertPage = true;
            state.aiStepCooldown = 45;
          } else {
            const prev = state.snap;
            const entropy = (Date.now() ^ (state.frame * 73)) >>> 0;
            const packed = state.wasm.wasm_ai_choose_and_step(entropy);
            const act = (packed >>> 24) & 0xFF;
            refreshSnapshot();
            dispatchStepEffects(prev, state.snap, act);
            saveSramToStorage();
            state.aiStepCooldown = state.vfx.length > 0 ? 18 : 10;
          }
        } else if (state.aiStepCooldown > 0) {
          state.aiStepCooldown--;
        }
      }
    } else {
      state.idleFrames = 0;
      state.aiActive = false;
    }

    renderScene(state.snap);
    blitPalettized();
    if ((state.frame % 10) === 0) {
      updateStatusUI();
    }
  }
  requestAnimationFrame(tickFrame);
}

/* -------------------------------------------------------------------------
 * Input Bindings (Keyboard + On-Screen Gamepad + Toolbar)
 * ------------------------------------------------------------------------- */
const KEY_MAP = {
  ArrowUp: INPUT.UP, KeyW: INPUT.UP,
  ArrowDown: INPUT.DOWN, KeyS: INPUT.DOWN,
  ArrowLeft: INPUT.LEFT, KeyA: INPUT.LEFT,
  ArrowRight: INPUT.RIGHT, KeyD: INPUT.RIGHT,
  KeyZ: INPUT.A, KeyJ: INPUT.A, Space: INPUT.A,
  KeyX: INPUT.B, KeyK: INPUT.B,
  Enter: INPUT.START,
  ShiftLeft: INPUT.SELECT, ShiftRight: INPUT.SELECT, Tab: INPUT.SELECT,
};

window.addEventListener("keydown", (e) => {
  const bits = KEY_MAP[e.code];
  if (bits !== undefined) {
    e.preventDefault();
    state.heldKeys.add(bits);
    // Authentic GB Guild Stats secret combo: START + LEFT + B
    if (
      state.snap && state.snap.scene === SCENE.GUILD && !state.guildStatsOpen &&
      state.heldKeys.has(INPUT.START) && state.heldKeys.has(INPUT.LEFT) && state.heldKeys.has(INPUT.B)
    ) {
      toggleGuildStats();
      return;
    }
    sendPlayerInput(bits);
  }
});

window.addEventListener("keyup", (e) => {
  const bits = KEY_MAP[e.code];
  if (bits !== undefined) state.heldKeys.delete(bits);
});

for (const btn of document.querySelectorAll("[data-btn]")) {
  const bits = INPUT[btn.dataset.btn];
  btn.addEventListener("click", () => {
    canvas.focus();
    sendPlayerInput(bits);
  });
}

paletteSelect.addEventListener("change", () => {
  state.paletteKey = paletteSelect.value;
});

muteBtn.addEventListener("click", () => {
  apu.unlock();
  apu.setMuted(!apu.muted);
  muteBtn.textContent = apu.muted ? "Audio: OFF" : "Audio: ON";
});

if (statsBtn) {
  statsBtn.addEventListener("click", () => {
    canvas.focus();
    if (state.snap && state.snap.scene === SCENE.GUILD) {
      toggleGuildStats();
    } else {
      logEvent("Guild Stats can be viewed from the Guild Hall.");
    }
  });
}

resetSaveBtn.addEventListener("click", () => {
  if (!state.wasm) return;
  localStorage.removeItem(SRAM_STORAGE_KEY);
  state.wasm.wasm_erase_sram();
  refreshSnapshot();
  updateStatusUI();
  logEvent("SRAM save wiped.");
});

/* Resolve all dist/ assets relative to webgame/app.js so both repo root & github.io subpaths work */
const assetUrl = (rel) => new URL(rel, import.meta.url).href;

/* -------------------------------------------------------------------------
 * Bootstrap: Fetch WASM + Bank 2/3/7 + All Extracted Authentic GB Assets
 * ------------------------------------------------------------------------- */
async function boot() {
  try {
    const [
      wasmRes, b2Res, b3Res, b7Res, stringsRes, monMetaRes,
      konami_bg, title_bg, guild_bg, config_bg, name_entry_bg, quest_map_bg,
      qc1, qc2, qc3, qc4,
      cs0, cs1, ce0, ce1,
      item_loadout_bg, lh0, lh1, item_menu_bg,
      pickup_gold_bg, pickup_item_bg, pause_bg,
      floor_map_bg, floor_map_tiles,
      qclr0, qclr1, qclr2, qclr3,
      go0, go1, guild_stats_bg,
      hand_cursor, floor_overlays, item_icons,
      hero_0, hero_1, hero_0_cloak, hero_1_cloak, hero_0_death, hero_1_death,
      monsters, theme0, theme1, theme2, theme3,
    ] = await Promise.all([
      fetch(assetUrl("./dist/cave_noire.wasm")),
      fetch(assetUrl("./dist/assets/bank2.bin")),
      fetch(assetUrl("./dist/assets/bank3.bin")),
      fetch(assetUrl("./dist/assets/bank7.bin")),
      fetch(assetUrl("./dist/assets/strings.json")),
      fetch(assetUrl("./dist/assets/monsters.json")),
      loadImage(assetUrl("./dist/assets/konami_bg.webp")),
      loadImage(assetUrl("./dist/assets/title_bg.webp")),
      loadImage(assetUrl("./dist/assets/guild_bg.webp")),
      loadImage(assetUrl("./dist/assets/config_bg.webp")),
      loadImage(assetUrl("./dist/assets/name_entry_bg.webp")),
      loadImage(assetUrl("./dist/assets/quest_map_bg.webp")),
      loadImage(assetUrl("./dist/assets/quest_confirm_bg_1.webp")),
      loadImage(assetUrl("./dist/assets/quest_confirm_bg_2.webp")),
      loadImage(assetUrl("./dist/assets/quest_confirm_bg_3.webp")),
      loadImage(assetUrl("./dist/assets/quest_confirm_bg_4.webp")),
      loadImage(assetUrl("./dist/assets/char_sheet_bg_0.webp")),
      loadImage(assetUrl("./dist/assets/char_sheet_bg_1.webp")),
      loadImage(assetUrl("./dist/assets/char_eyes_0.webp")),
      loadImage(assetUrl("./dist/assets/char_eyes_1.webp")),
      loadImage(assetUrl("./dist/assets/item_loadout_bg.webp")),
      loadImage(assetUrl("./dist/assets/loadout_hero_0.webp")),
      loadImage(assetUrl("./dist/assets/loadout_hero_1.webp")),
      loadImage(assetUrl("./dist/assets/item_menu_bg.webp")),
      loadImage(assetUrl("./dist/assets/pickup_gold_bg.webp")),
      loadImage(assetUrl("./dist/assets/pickup_item_bg.webp")),
      loadImage(assetUrl("./dist/assets/pause_bg.webp")),
      loadImage(assetUrl("./dist/assets/floor_map_bg.webp")),
      loadImage(assetUrl("./dist/assets/floor_map_tiles.webp")),
      loadImage(assetUrl("./dist/assets/quest_clear_bg_0.webp")),
      loadImage(assetUrl("./dist/assets/quest_clear_bg_1.webp")),
      loadImage(assetUrl("./dist/assets/quest_clear_bg_2.webp")),
      loadImage(assetUrl("./dist/assets/quest_clear_bg_3.webp")),
      loadImage(assetUrl("./dist/assets/game_over_bg_0.webp")),
      loadImage(assetUrl("./dist/assets/game_over_bg_1.webp")),
      loadImage(assetUrl("./dist/assets/guild_stats_bg.webp")),
      loadImage(assetUrl("./dist/assets/hand_cursor.webp")),
      loadImage(assetUrl("./dist/assets/floor_overlays.webp")),
      loadImage(assetUrl("./dist/assets/item_icons.webp")),
      loadImage(assetUrl("./dist/assets/hero_0.webp")),
      loadImage(assetUrl("./dist/assets/hero_1.webp")),
      loadImage(assetUrl("./dist/assets/hero_0_cloak.webp")),
      loadImage(assetUrl("./dist/assets/hero_1_cloak.webp")),
      loadImage(assetUrl("./dist/assets/hero_0_death.webp")),
      loadImage(assetUrl("./dist/assets/hero_1_death.webp")),
      loadImage(assetUrl("./dist/assets/monsters.webp")),
      loadImage(assetUrl("./dist/assets/theme_0.webp")),
      loadImage(assetUrl("./dist/assets/theme_1.webp")),
      loadImage(assetUrl("./dist/assets/theme_2.webp")),
      loadImage(assetUrl("./dist/assets/theme_3.webp")),
    ]);

    if (!wasmRes.ok) throw new Error("webgame/dist/cave_noire.wasm not found — run `python webgame/build.py`.");

    state.assets = {
      strings: await stringsRes.json(),
      monstersMeta: await monMetaRes.json(),
      konami_bg, title_bg, guild_bg, config_bg, name_entry_bg, quest_map_bg,
      quest_confirm_bgs: [qc1, qc2, qc3, qc4],
      char_sheet_bg_0: cs0, char_sheet_bg_1: cs1,
      char_eyes_0: ce0, char_eyes_1: ce1,
      item_loadout_bg, loadout_hero_0: lh0, loadout_hero_1: lh1, item_menu_bg,
      pickup_gold_bg, pickup_item_bg, pause_bg,
      floor_map_bg, floor_map_tiles,
      quest_clear_bgs: [qclr0, qclr1, qclr2, qclr3],
      game_over_bg_0: go0, game_over_bg_1: go1, guild_stats_bg,
      hand_cursor, floor_overlays, item_icons,
      hero_0, hero_1, hero_0_cloak, hero_1_cloak, hero_0_death, hero_1_death,
      monsters, themes: [theme0, theme1, theme2, theme3],
    };
    apu.loadVictoryWav(assetUrl("./dist/assets/victory_voice.wav"));

    const { instance } = await WebAssembly.instantiate(await wasmRes.arrayBuffer(), {});
    state.wasm = instance.exports;
    state.memU8 = new Uint8Array(state.wasm.memory.buffer);
    state.snapPtr = state.wasm.wasm_get_snapshot_ptr();
    state.sramPtr = state.wasm.wasm_get_sram_ptr();
    state.monsOff = state.wasm.wasm_get_mons_offset();
    state.eventsOff = state.wasm.wasm_get_events_offset();

    const b2 = new Uint8Array(await b2Res.arrayBuffer());
    const b3 = new Uint8Array(await b3Res.arrayBuffer());
    const b7 = new Uint8Array(await b7Res.arrayBuffer());
    state.memU8.set(b2, state.wasm.wasm_get_bank2_ptr());
    state.memU8.set(b3, state.wasm.wasm_get_bank3_ptr());
    state.memU8.set(b7, state.wasm.wasm_get_bank7_ptr());
    loadSramFromStorage();

    apu.attachWasm(state.wasm, state.wasm.wasm_get_apu_ptr());

    const seed = ((Date.now() & 0xFFFF) || 0x1991) >>> 0;
    const rc = state.wasm.wasm_init(seed);
    if (rc !== 0) throw new Error(`wasm_init failed with CnStatus=${rc}`);

    refreshSnapshot();
    updateStatusUI();
    logEvent("Booting Cave Noire Enhanced WASM... (Enter/START skips intro)");

    // Rich inspection & testing hooks for automated browser & Game Testing QA
    window.__CAVE_NOIRE__ = {
      getSnapshot: () => state.snap,
      getState: () => ({
        frame: state.frame,
        idleFrames: state.idleFrames,
        aiActive: state.aiActive,
        introPhase: state.intro.phase,
        transition: state.transition ? state.transition.kind : null,
        vfxCount: state.vfx.length,
        floats: state.floats.map((f) => ({ text: f.text, x: f.x, y: f.y })),
        guildStatsOpen: state.guildStatsOpen,
        clearCertPage: state.clearCertPage,
        bgp: state.bgp,
        apu: apu.getDebugState(),
      }),
      getMonstersMeta: () => state.assets.monstersMeta,
      sendInput: (bits) => sendPlayerInput(bits),
      skipIntro: () => skipBootIntro(),
      toggleGuildStats: () => toggleGuildStats(),
      fastForwardIdle: (frames) => { state.idleFrames = frames; },
      stepFrames: (n) => {
        for (let i = 0; i < n; i++) stepLogicFrame();
      },
      readSramStats: (q, lvl) => readClearAttempt(q, lvl),
    };

    requestAnimationFrame(tickFrame);
  } catch (err) {
    console.error(err);
    statusStrip.textContent = `ERROR: ${err.message}`;
  }
}

boot();
