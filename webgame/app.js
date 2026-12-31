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

/* Exact Bank 1 $7092 Guild Girl mouth/blink frame index sequence (0=$20, 1=$22, 2=$24) */
const CERT_GM_FRAMES = [1, 1, 2, 1, 0, 2, 0, 0];

/* Exact Bank 1 $415B Boulder 8-entry screen-shake offsets */
const BOULDER_SHAKE = [[-1, -2], [1, 2], [-2, 1], [2, -1], [-1, 2], [-1, -2], [1, 2], [1, -2]];

/* Exact Bank 1 $59DD Fire / Faigaa vertical jitter offsets */
const FIRE_Y_JITTER = [-2, 1, -1, 2];

/* Animated metatile ID -> column slot (0..4) in theme_anim.webp per theme (0..3) */
const THEME_ANIM_SLOT = [
  { 0x13: 0, 0x18: 1, 0x19: 2, 0x1A: 3, 0x1B: 4 }, // Theme 0 (Monster): water, torch, lava
  { 0x13: 0, 0x18: 1 },                             // Theme 1 (Gold): water, torch
  { 0x18: 1, 0x19: 2, 0x1A: 3, 0x1B: 4 },           // Theme 2 (Orb): torch, magma
  { 0x18: 1, 0x19: 2, 0x1A: 3, 0x1B: 4 },           // Theme 3 (Fairy): torch, stream
];

/* Exact Bank 3 $6F4C settled Q4 Fairy screen (x, y) positions for counts 1..9 */
const QC_Q4_FAIRY_START = [0, 1, 3, 6, 10, 15, 21, 28, 36];
const QC_Q4_FAIRY_POS = [
  [0x50,0x58],
  [0x3F,0x58],[0x60,0x58],
  [0x3F,0x58],[0x60,0x58],[0x50,0x68],
  [0x1F,0x59],[0x3F,0x58],[0x60,0x58],[0x80,0x59],
  [0x30,0x59],[0x50,0x58],[0x6F,0x59],[0x40,0x69],[0x5F,0x69],
  [0x1F,0x59],[0x3F,0x58],[0x2F,0x68],[0x60,0x58],[0x80,0x59],[0x70,0x68],
  [0x1F,0x58],[0x3F,0x58],[0x60,0x58],[0x80,0x59],[0x2F,0x68],[0x50,0x68],[0x70,0x68],
  [0x18,0x58],[0x37,0x59],[0x57,0x59],[0x77,0x59],[0x28,0x68],[0x47,0x68],[0x68,0x68],[0x88,0x69],
  [0x0F,0x59],[0x30,0x59],[0x50,0x58],[0x6F,0x59],[0x90,0x59],[0x1F,0x69],[0x40,0x69],[0x5F,0x69],[0x80,0x69],
].map(([ox, oy]) => [ox - 8, oy - 16]);

/* Exact Bank 1 $709A Shrine crest screen positions (Q1, Q2, Q3, Q4) */
const SHRINE_CREST_POS = [
  [72, 72], // Q1 Monster ($9929 -> col 9, row 9)
  [72, 40], // Q2 Gold    ($98A9 -> col 9, row 5)
  [56, 56], // Q3 Orb     ($98E7 -> col 7, row 7)
  [88, 56], // Q4 Fairy   ($98EB -> col 11, row 7)
];

function sm83AddDaa(a, e) {
  const h = ((a & 0x0F) + (e & 0x0F)) > 0x0F ? 1 : 0;
  const s = a + e;
  let c = s > 0xFF ? 1 : 0;
  const r = s & 0xFF;
  let adj = 0;
  if (h || (r & 0x0F) > 9) adj |= 0x06;
  if (c || r > 0x99) { adj |= 0x60; c = 1; }
  return { val: (r + adj) & 0xFF, carry: c };
}

function getDefeatedMonsters() {
  if (!state.wasm || !state.wasm.wasm_get_defeated_count) return [];
  const cnt = state.wasm.wasm_get_defeated_count();
  const ptr = state.wasm.wasm_get_defeated_mons_ptr();
  const mem = new Uint8Array(state.wasm.memory.buffer);
  const out = [];
  for (let i = 0; i < cnt; i++) out.push(mem[ptr + i]);
  return out;
}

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

  // Boot Intro & Attract-Mode Cutscene ("konami" -> "gargoyle" -> "spiral" -> null, plus "attract")
  intro: {
    phase: "konami",
    timer: 0,
    titleBgmStarted: false,
    titleIdleTicks: 0,
    attractSlide: 0,
  },

  // Guild Stats Overlay (START+LEFT+B or Stats button)
  guildStatsOpen: false,
  guildStatsPage: 0,

  // Quest Clear / Result Certificate / Crest Shrine sub-flow ("celebration" | "cert" | "shrine")
  clearPhase: "celebration",
  clearTicks: 0,
  certCursor: 0, // 0 = Next (Guild), 1 = End (Title)
  shrineTicks: 0,
  shrinePlaced: false,

  // Active Lamplit spiral reveal animation (overlay dark mask uncovering outward)
  lamplitAnim: null,

  // Active Fairy Rescue orbit animation
  fairyOrbit: null,

  // Transition cutscene overlay (floor banner, room fade, hole fall, lava death, quest clear flyout, collapse, gameover fade)
  transition: null,

  // Active combat / spell / item VFX overlays & floating damage popups
  vfx: [],
  floats: [],
  shakeHero: 0,
  shakeMonSlot: -1,
  shakeMonTimer: 0,
  ghostMon: null, // Keeps killed monster briefly visible during hit-flash + dissolve!
  screenShake: 0,
  boulderShake: 0,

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
    state.clearPhase = "celebration";
    state.clearTicks = 0;
    state.certCursor = 0;
    state.lamplitAnim = null;
    state.fairyOrbit = null;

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
      addVfx({ kind: "fire", x: prev.cursor_col * 16 + 8, y: prev.cursor_row * 16 + 8, duration: 32 });
    } else if (isFaigaa) {
      apu.play(SND.SFX_FAIGAA);
      addVfx({ kind: "faigaa", x: prev.cursor_col * 16 + 16, y: prev.cursor_row * 16 + 16, duration: 40 });
    } else {
      addVfx({ kind: "slash", x: tx, y: ty, crit: killed || dmg >= 8, duration: 18 });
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

    // 4-corner blinking Konami monster windup reticule around player + swing SFX
    addVfx({ kind: "reticule", x: hx, y: hy, col: next.player_col, row: next.player_row, duration: 16, delay: monRetalDelay });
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
        state.lamplitAnim = { timer: 0, duration: 36, prevDark: new Uint8Array(prev.dark_mask) };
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
        if (next.mons.length > 0) {
          for (const m of next.mons) {
            addVfx({ kind: "change", x: m.col * 16 + m.width * 8, y: m.row * 16 + m.height * 8, duration: 28 });
          }
        } else {
          addVfx({ kind: "change", x: hx, y: hy, duration: 28 });
        }
        logEvent("Transformed monsters!");
        break;
      case ITEM.STAIRS:
        apu.play(SND.SFX_STAIRS_ITEM);
        addVfx({ kind: "sparkle", x: tx, y: ty, duration: 22 });
        break;
      case ITEM.BOULDER:
        apu.play(SND.SFX_BOULDER);
        state.boulderShake = 24;
        addVfx({ kind: "sparkle", x: tx, y: ty, duration: 22 });
        break;
      case ITEM.KEY:
        apu.play(SND.SFX_FAIRY_UNLOCK);
        addVfx({ kind: "dissolve", x: tx, y: ty, duration: 26 });
        break;
      case ITEM.FIRE:
        if (!playerAtk) {
          apu.play(SND.SFX_FIRE);
          addVfx({ kind: "fire", x: tx, y: ty, duration: 32 });
        }
        break;
      case ITEM.FAIGAA:
        if (!playerAtk) {
          apu.play(SND.SFX_FAIGAA);
          addVfx({ kind: "faigaa", x: tx + 8, y: ty + 8, duration: 40 });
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
        logEvent("Opened treasure chest.");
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
        state.fairyOrbit = {
          timer: 0,
          duration: 72,
          cx: next.player_col * 16 + 8,
          cy: next.player_row * 16 + 8,
        };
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
    const wx = Math.min(136, Math.max(24, warpEv.d * 16 + 8));
    const wy = Math.max(12, warpEv.c * 16);
    apu.play(SND.SFX_WARP);
    state.transition = { kind: "room_fade", timer: 0, duration: 16, prevSnap: prev };
    addVfx({ kind: "sparkle", x: warpEv.d * 16 + 8, y: warpEv.c * 16 + 8, duration: 20, delay: 8 });
    addFloatText("WARP!", wx, wy, 36, 8);
    logEvent(`Warped to Room ${warpEv.b} via Warp Pad.`);
  } else if (roomEv && !floorEv && !holeEv) {
    state.transition = { kind: "room_fade", timer: 0, duration: 10, prevSnap: prev };
  }

  if (holeEv) {
    // Exact c_src/anim_trans_gb.c:565-610 hole-cell computation!
    // Hero MUST move ONTO the hole cell (hr, hc) before sinking feet-first down into it!
    let hr = prev.player_row;
    let hc = prev.player_col;
    let hf = prev.player_facing & 3;
    const preTile = prev.tiles[hr * 10 + hc] & 0x7F;
    let fromCrumble = (preTile === 0x0F);

    if (prev.substate === SUB.AIM_CURSOR && prev.pending_item_id === ITEM.FLIGHT) {
      fromCrumble = false;
      hr = prev.cursor_row;
      hc = prev.cursor_col;
    } else {
      let nr = hr, nc = hc, nf = hf;
      if (inputBits & INPUT.RIGHT)      { nf = 0; if (nc + 1 < 10) nc++; }
      else if (inputBits & INPUT.LEFT)  { nf = 1; if (nc > 0) nc--; }
      else if (inputBits & INPUT.UP)    { nf = 2; if (nr > 0) nr--; }
      else if (inputBits & INPUT.DOWN)  { nf = 3; if (nr + 1 < 8) nr++; }
      const nt = prev.tiles[nr * 10 + nc] & 0x7F;
      if ((nr !== hr || nc !== hc) && (nt === 0x0E || nt === 0x1E)) {
        fromCrumble = false;
        hr = nr; hc = nc; hf = nf;
      } else if (!fromCrumble && (nr !== hr || nc !== hc)) {
        hr = nr; hc = nc; hf = nf;
      }
    }

    const preSnapCopy = { ...prev, tiles: new Uint8Array(prev.tiles) };
    const prePhase = fromCrumble ? 22 : 12; // 22f crumble collapse + pause, or 12f stand on hole
    const sinkDur = 36;
    const bannerDur = 44;
    const landDur = 48;
    const lethalHole = !!diedEv;

    state.transition = {
      kind: "hole_fall",
      timer: 0,
      duration: prePhase + sinkDur + bannerDur + landDur,
      prePhase,
      sinkDur,
      bannerDur,
      landDur,
      fromCrumble,
      crumbleDone: false,
      fallSfxPlayed: false,
      crashSfxPlayed: false,
      hr, hc, hf,
      floor: next.current_floor,
      questType: next.quest_type,
      questLevel: next.quest_level,
      prevSnap: preSnapCopy,
      lethalHole,
      onDone: () => {
        if (next.is_dark_floor !== prev.is_dark_floor && !lethalHole) {
          apu.playDungeonBgm(next, false);
        }
        if (lethalHole) {
          apu.play(SND.STOP_ALL);
          apu.play(SND.SFX_DEFEAT);
          state.transition = {
            kind: "death_collapse",
            timer: 0,
            duration: 56,
            prevSnap: next,
            onDone: () => {
              state.aiStepCooldown = 90;
              apu.play(SND.BGM_GAME_OVER);
            },
          };
        } else if (next.hp >= 1 && next.hp <= 3) {
          apu.playLowHp(next.hp);
        }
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

  // 8. Authentic Multi-Stage Quest Clear Cutscene (Exit Ascent -> Flying Out of Dungeon -> Clear Intro -> PCM -> Banner!)
  if (clearEv) {
    state.clearPhase = "celebration";
    state.clearTicks = 0;
    state.certCursor = 0;
    state.shrineTicks = 0;
    state.shrinePlaced = false;
    apu.play(SND.STOP_ALL);
    apu.play(SND.SFX_VICTORY);
    state.transition = {
      kind: "quest_clear_seq",
      timer: 0,
      duration: 300, // 0..76 ascent, 76..88 fadeout, 88..236 sky flyout, 236..300 clear intro drop + PCM + banner
      prevSnap: prev,
      skyBgmPlayed: false,
      pcmPlayed: false,
      trophySfxPlayed: false,
      onDone: () => {
        state.aiStepCooldown = 120;
        state.clearPhase = "celebration";
        state.clearTicks = 0;
        apu.play(SND.SFX_QC_BANNER);
      },
    };
    logEvent(`QUEST CLEARED: ${QUEST_NAMES[next.quest_type]} L${next.quest_level}!`);
  }

  // 9. Pre-Game-Over Lava Burn OR Hero Collapse + 4-Step White Fade -> Game Over Screen!
  if (diedEv && !holeEv) {
    const landTile = prev.active_room === next.active_room
      ? (prev.tiles[next.player_row * 10 + next.player_col] & 0x7F)
      : 0;
    const isLava = !monAtk && (landTile === 0x19 || landTile === 0x1A || landTile === 0x1B);
    if (isLava) {
      apu.play(SND.STOP_ALL);
      apu.play(SND.SFX_LAVA_BURN);
      state.transition = {
        kind: "lava_death",
        timer: 0,
        duration: 72,
        lr: next.player_row,
        lc: next.player_col,
        lf: next.player_facing & 3,
        prevSnap: prev,
        onDone: () => {
          state.aiStepCooldown = 90;
          apu.play(SND.BGM_GAME_OVER);
        },
      };
      logEvent("Fell into lava! Game Over.");
    } else {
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
  state.intro.titleIdleTicks = 0;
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

  // Allow skipping non-lethal transition on START/A
  if (state.transition) {
    if (
      state.transition.kind !== "death_collapse" &&
      state.transition.kind !== "lava_death" &&
      state.transition.kind !== "gameover_fade" &&
      (bits & (INPUT.START | INPUT.A))
    ) {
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

  // Quest Clear Celebration -> Result Certificate (Girl Art!) -> (L6/L10 Shrine) -> Guild / Title
  if (state.snap.scene === SCENE.DUNGEON && state.snap.run_outcome === 2) {
    const isMilestone = state.snap.quest_level === 6 || state.snap.quest_level === 10;
    if (state.clearPhase === "celebration") {
      if (bits & (INPUT.A | INPUT.START)) {
        state.certCursor = 0;
        state.clearTicks = 0;
        state.transition = {
          kind: "cert_fade",
          timer: 0,
          duration: 24,
          onMid: () => {
            state.clearPhase = "cert";
            state.clearTicks = 0;
            const otherCleared = [0, 1, 2, 3].filter(
              (i) => (i + 1) !== state.snap.quest_type && state.snap.unlocked_level[i] > state.snap.quest_level
            ).length;
            apu.play(SND.BGM_GUILD);
            if (otherCleared === 3 && isMilestone) {
              apu.play(state.snap.quest_level === 6 ? SND.BGM_ALL_L6_CLEAR : SND.BGM_ALL_L10_CLEAR);
            }
          },
          onDone: () => {},
        };
        return;
      }
      return;
    }
    if (state.clearPhase === "cert") {
      if (!isMilestone && (bits & (INPUT.LEFT | INPUT.RIGHT))) {
        state.certCursor ^= 1;
        apu.play(SND.SFX_CURSOR);
        return;
      }
      if (bits & (INPUT.A | INPUT.START)) {
        if (isMilestone) {
          state.clearPhase = "shrine";
          state.shrineTicks = 0;
          state.shrinePlaced = false;
          state.certCursor = 0;
          apu.play(SND.SFX_CONFIRM);
          return;
        }
        if (state.certCursor === 0) {
          // Next -> Return to Guild (keeping 0x0F Guild BGM playing!)
          apu.play(SND.SFX_CONFIRM);
          const prev = state.snap;
          state.wasm.wasm_step(INPUT.A);
          refreshSnapshot();
          dispatchStepEffects(prev, state.snap, INPUT.A);
          saveSramToStorage();
          updateStatusUI();
          return;
        }
        // End -> Fade out & return cleanly to Title!
        apu.fadeOut(0x18);
        state.transition = {
          kind: "gameover_fade",
          timer: 0,
          duration: 24,
          onDone: () => {
            state.wasm.wasm_step(INPUT.A); // -> Guild
            refreshSnapshot();
            // Return to Title cleanly by resetting intro phase to settled Title
            state.intro.phase = null;
            state.intro.titleBgmStarted = true;
            // Note: core lands in Guild; play Title BGM only if leaving to Title, else show Guild
            // Match GB: erase in-run state & show Guild or Title
            apu.play(SND.BGM_GUILD);
            updateStatusUI();
          },
        };
        return;
      }
      return;
    }
    if (state.clearPhase === "shrine") {
      if (bits & (INPUT.LEFT | INPUT.RIGHT)) {
        state.certCursor ^= 1;
        apu.play(SND.SFX_CURSOR);
        return;
      }
      if (bits & (INPUT.A | INPUT.START)) {
        apu.play(SND.SFX_CONFIRM);
        const prev = state.snap;
        state.wasm.wasm_step(INPUT.A);
        refreshSnapshot();
        dispatchStepEffects(prev, state.snap, INPUT.A);
        saveSramToStorage();
        updateStatusUI();
        return;
      }
      return;
    }
  }

  // Authentic Game Over -> Guild 4-step white fade (c_src/anim_trans_gb.c:944)
  if (state.snap.scene === SCENE.DUNGEON && state.snap.run_outcome === 1 && (bits & (INPUT.A | INPUT.START))) {
    apu.fadeOut(4);
    state.transition = {
      kind: "gameover_fade",
      timer: 0,
      duration: 22,
      onDone: () => {
        const prev = state.snap;
        state.wasm.wasm_step(INPUT.A);
        refreshSnapshot();
        dispatchStepEffects(prev, state.snap, INPUT.A);
        saveSramToStorage();
        updateStatusUI();
      },
    };
    return;
  }

  // Reset Title idle attract counter on any input
  state.intro.titleIdleTicks = 0;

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
    // Authentic 4-frame shimmering dark fog ($7F8F) + Gargoyle ($16) + slash flash
    const fogFrame = (intro.timer >> 2) & 3;
    for (let r = 0; r < 9; r++) {
      for (let c = 0; c < 10; c++) {
        octx.drawImage(A.anim_fog, fogFrame * 16, 0, 16, 16, c * 16, r * 16, 16, 16);
      }
    }
    // Fade in first 24f
    if (intro.timer < 8) state.bgp = 0x00;
    else if (intro.timer < 16) state.bgp = 0x40;
    else if (intro.timer < 24) state.bgp = 0x90;
    else state.bgp = 0xE4;

    // Gargoyle ($16 = class 22) centered at (64, 52), flapping + attack flash at t=52..62
    const gMeta = A.monstersMeta["22"];
    if (gMeta && intro.timer >= 20) {
      const poses = Object.values(gMeta.poses);
      const p = poses[(intro.timer >> 4) % poses.length];
      octx.drawImage(A.monsters, p.x, p.y, p.w, p.h, 80 - p.w, 72 - p.h, p.w * 2, p.h * 2);
      if (intro.timer >= 52 && intro.timer < 62) {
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
    const fogFrame = (intro.timer >> 2) & 3;
    for (let r = 0; r < 9; r++) {
      for (let c = 0; c < 10; c++) {
        octx.drawImage(A.anim_fog, fogFrame * 16, 0, 16, 16, c * 16, r * 16, 16, 16);
      }
    }
    const radius = (intro.timer / 36) * 120;
    octx.save();
    octx.beginPath();
    octx.rect(80 - radius, 72 - radius * 0.9, radius * 2, radius * 1.8);
    octx.clip();
    octx.drawImage(A.title_bg, 0, 0);
    octx.restore();
  } else if (intro.phase === "attract") {
    // Authentic 4 Attract-Mode Story Poem Slides (Bank 5 $6F98..$6FAA + Bank 3 OAM)
    const sIdx = intro.attractSlide & 3;
    octx.drawImage(A.attract_slides[sIdx], 0, 0);
    if (intro.timer < 5) state.bgp = 0x00;
    else if (intro.timer < 10) state.bgp = 0x40;
    else if (intro.timer < 15) state.bgp = 0x90;
    else if (intro.timer > 140) state.bgp = 0x00;
    else if (intro.timer > 135) state.bgp = 0x40;
    else if (intro.timer > 130) state.bgp = 0x90;
    else state.bgp = 0xE4;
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
      const t = tr.timer;
      // 1. Crumble collapse (if from $0F) + stand ON TOP of hole (hr, hc)
      if (t < tr.prePhase) {
        if (tr.fromCrumble && t >= 10 && !tr.crumbleDone) {
          tr.crumbleDone = true;
          apu.play(SND.SFX_CRUMBLE);
          tr.prevSnap.tiles[tr.hr * 10 + tr.hc] = 0x0E;
        }
        renderDungeonRoom(tr.prevSnap, { heroOverride: { row: tr.hr, col: tr.hc, facing: tr.hf } });
        return;
      }
      // 2. Feet-first sink DOWN into the hole cell (hr, hc), hero ALWAYS drawn ON TOP of the hole!
      const sinkT = t - tr.prePhase;
      if (sinkT < tr.sinkDur) {
        if (!tr.fallSfxPlayed) {
          tr.fallSfxPlayed = true;
          apu.play(SND.SFX_HOLE_FALL);
        }
        renderDungeonRoom(tr.prevSnap, {
          heroOverride: { row: tr.hr, col: tr.hc, facing: tr.hf },
          sinkFrac: Math.min(1, sinkT / tr.sinkDur),
        });
        return;
      }
      // 3. Authentic clean "B NF" Floor Banner
      const banT = sinkT - tr.sinkDur;
      if (banT < tr.bannerDur) {
        octx.fillStyle = "rgb(0,0,0)";
        octx.fillRect(0, 0, 160, 144);
        drawBox(28, 48, 104, 44);
        drawText(`FLOOR B${tr.floor}F`, 50, 66, 0);
        return;
      }
      // 4. Floor N+1 Crash Landing: 0x5C crash + stunned hero + SCX=±2 shake + floating '-4' dmg!
      const landT = banT - tr.bannerDur;
      if (!tr.crashSfxPlayed) {
        tr.crashSfxPlayed = true;
        apu.play(SND.SFX_HOLE_CRASH);
        addFloatText("-4", snap.player_col * 16 + 8, Math.max(10, snap.player_row * 16 - 8), 36, 18);
      }
      const shakeX = landT < 24 ? ((landT & 2) ? 2 : -2) : 0;
      renderDungeonRoom(snap, { collapsed: true, forceShakeX: shakeX });
      return;
    }
    if (tr.kind === "lava_death") {
      // Hero steps onto lava, sinks slowly feet-first over 52f, then 4-step white fade -> Game Over!
      if (tr.timer < 52) {
        renderDungeonRoom(tr.prevSnap, {
          heroOverride: { row: tr.lr, col: tr.lc, facing: tr.lf },
          sinkFrac: Math.min(1, tr.timer / 52),
        });
      } else {
        renderDungeonRoom(tr.prevSnap, { hideHero: true });
        const s = Math.min(3, Math.floor((tr.timer - 52) / 5));
        state.bgp = [0xE4, 0x90, 0x40, 0x00][s];
      }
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
    if (tr.kind === "quest_clear_seq") {
      const t = tr.timer;
      // Stage 0 (0..76): Hero ascends straight up off Exit Door with rising pose & glow!
      if (t < 76) {
        renderDungeonRoom(tr.prevSnap, { ascendPx: Math.floor(t * 1.8), risingPose: true });
        return;
      }
      // Stage 1 (76..88): 4-step white fade out
      if (t < 88) {
        renderDungeonRoom(tr.prevSnap, { hideHero: true });
        state.bgp = [0xE4, 0x90, 0x40, 0x00][Math.min(3, Math.floor((t - 76) / 3))];
        return;
      }
      // Stage 2 (88..236): AUTHENTIC FLYING OUT OF THE DUNGEON (scrolling brick shaft + soaring hero!)
      if (t < 236) {
        if (!tr.skyBgmPlayed) {
          tr.skyBgmPlayed = true;
          apu.play(SND.BGM_QUEST_CLEAR);
        }
        const st = t - 88;
        const scy = (st * 2) % 144;
        // Seamless vertical wrap scroll of sky_bg.webp (brick dungeon shaft!)
        octx.drawImage(A.sky_bg, 0, scy);
        octx.drawImage(A.sky_bg, 0, scy - 144);
        const skyHero = snap.avatar === 0 ? A.sky_hero_0 : A.sky_hero_1;
        const jitterY = (st & 4) ? 1 : 0;
        octx.drawImage(skyHero, 72, 48 + jitterY);
        // 4-step fade-in (0..16) and 4-step fade-out (128..148)
        if (st < 16) state.bgp = [0x00, 0x40, 0x90, 0xE4][Math.floor(st / 4)];
        else if (st >= 128) state.bgp = [0xE4, 0x90, 0x40, 0x00][Math.min(3, Math.floor((st - 128) / 5))];
        else state.bgp = 0xE4;
        return;
      }
      // Stage 3 (236..300): Parabolic hero drop onto Quest Clear scene + Bank 2 PCM Victory Voice!
      const it = t - 236;
      if (it >= 36 && !tr.pcmPlayed) {
        tr.pcmPlayed = true;
        apu.play(SND.STOP_ALL);
        apu.playVictoryVoice();
      }
      if (it >= 24 && !tr.trophySfxPlayed) {
        tr.trophySfxPlayed = true;
        const qt = snap.quest_type;
        if (qt === 2) apu.play(SND.SFX_QC_GOLD_BAG);
        else if (qt === 3) apu.play(SND.SFX_QC_ORB_PLACE);
        else if (qt === 4) apu.play(SND.SFX_QC_FAIRY_POP);
      }
      renderQuestClearCelebration(snap, { introTick: it, showBanner: false });
      return;
    }
    if (tr.kind === "cert_fade") {
      const half = tr.duration >> 1;
      if (tr.timer === half && tr.onMid) {
        tr.onMid();
        tr.onMid = null;
      }
      if (tr.timer < half) {
        renderQuestClearCelebration(snap, { showBanner: true });
        state.bgp = [0xE4, 0x90, 0x40, 0x00][Math.min(3, Math.floor((tr.timer / half) * 4))];
      } else {
        renderResultCertificate(snap);
        state.bgp = [0x00, 0x40, 0x90, 0xE4][Math.min(3, Math.floor(((tr.timer - half) / half) * 4))];
      }
      return;
    }
    if (tr.kind === "gameover_fade") {
      if (snap.run_outcome === 1) {
        octx.drawImage(snap.avatar === 0 ? A.game_over_bg_0 : A.game_over_bg_1, 0, 0);
      } else {
        renderResultCertificate(snap);
      }
      state.bgp = [0xE4, 0x90, 0x40, 0x00][Math.min(3, Math.floor((tr.timer / tr.duration) * 4))];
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

  /* ---- SCENE_DUNGEON: QUEST CLEAR / RESULT CERTIFICATE (GIRL ART!) / CREST SHRINE ---- */
  if (snap.run_outcome === 2) {
    if (state.clearPhase === "celebration") {
      renderQuestClearCelebration(snap, { showBanner: true });
    } else if (state.clearPhase === "cert") {
      renderResultCertificate(snap);
    } else {
      renderCrestShrine(snap);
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
      renderAuthenticCharSheet(snap, true);
      return;
    }
    // Orb Scan popup (kind 4): stay on live dungeon room with authentic GB overhead speech bubble!
    renderDungeonRoom(snap);
    return;
  }

  /* ---- ACTIVE DUNGEON ROOM + VFX + FLOATING DAMAGE NUMBERS ---- */
  renderDungeonRoom(snap);
}

function renderQuestClearCelebration(snap, opts = {}) {
  const A = state.assets;
  const qi = Math.max(0, Math.min(3, (snap.quest_type || 1) - 1));
  const av = snap.avatar & 1;
  octx.drawImage(A.quest_clear_bgs[qi], 0, 0);

  // Authentic 18-sprite smiling QUEST CLEAR emblem at (104, 8) drawn BEHIND dark text (attr=0x80!)
  if (opts.showBanner) {
    octx.save();
    octx.globalCompositeOperation = "darken";
    octx.drawImage(A.quest_clear_banner, 104, 8);
    octx.restore();
  }

  // Centered player name at exact $9845 (y=18) + objective count at exact Bank 3 $6D6D (y=34)
  const nm = decodeCharmapName(snap.name);
  const nameX = 40 + Math.floor((8 - nm.length) * 4);
  drawText(nm, nameX, 18, 0);
  const qcDigitX = [52, 76, 62, 64][qi];
  drawText(String(snap.quest_progress).padStart(2, " "), qcDigitX, 34, 0);

  // Hero sprite: parabolic drop during introTick, or standing celebrating bounce (32f toggle)
  const qcHero = av === 0 ? A.qc_hero_0 : A.qc_hero_1;
  const landPos = [[110, 121], [34, 121], [Math.min(136, 84 + Math.max(0, snap.quest_progress - 1) * 8), 80], [110, 121]][qi];
  if (opts.introTick !== undefined && opts.introTick < 26) {
    const p = opts.introTick / 26;
    const hx = Math.round(72 + (landPos[0] - 72) * p);
    const hy = Math.round(112 - Math.sin(p * Math.PI) * 52 + (landPos[1] - 112) * p);
    const frame = p < 0.7 ? 0 : 1;
    octx.drawImage(qcHero, frame * 16, 0, 16, 16, hx, hy, 16, 16);
  } else {
    const frame = ((state.frame & 0x20) ? 3 : 2);
    octx.drawImage(qcHero, frame * 16, 0, 16, 16, landPos[0], landPos[1], 16, 16);
  }

  // Per-Quest Trophy Display!
  if (qi === 0 && opts.showBanner) {
    // Q1 Monster Trophy Parade inside the `kg . m` box (exact Bank 3 $6D95/$6D9D/$6BC5/$6C13!)
    const defeated = getDefeatedMonsters();
    const list = defeated.length > 0 ? defeated : [2];
    const tIdx = Math.floor(state.clearTicks / 96) % list.length;
    const cid = Math.max(2, Math.min(27, list[tIdx] || 2));

    // 1. Monster portrait centered in the 32x32 left slot of the trophy box (x=16..48, y=70..102)
    const mMeta = A.monstersMeta[String(cid)];
    if (mMeta) {
      const p = mMeta.poses[String(mMeta.base)] || Object.values(mMeta.poses)[0];
      if (p) {
        const px = 32 - Math.floor(p.w / 2);
        const py = 86 - Math.floor(p.h / 2);
        octx.drawImage(A.monsters, p.x, p.y, p.w, p.h, px, py, p.w, p.h);
      }
    }
    // 2. Trophy index (#1..N) at (56, 80) + Monster Name at (80, 72)
    drawText(String(tIdx + 1).padStart(2, " "), 54, 80, 0);
    const mName = A.strings.monsters[cid - 2] || `MON#${cid}`;
    drawText(mName.slice(0, 10), 80, 72, 0);

    // 3. Exact BCD weight (kg) & height (X.Y m) aligned cleanly around baked `kg . m`!
    const b3 = (A.trophies && A.trophies.base[String(cid)]) || [0, 0x10, 0x10];
    const off2 = (A.trophies && A.trophies.off[tIdx % A.trophies.off.length]) || [0, 0];
    const rLo = sm83AddDaa(b3[1], off2[0]);
    const rHi = sm83AddDaa(b3[0], rLo.carry);
    const szHi = rHi.carry ? 0x99 : rHi.val;
    const szLo = rHi.carry ? 0x99 : rLo.val;
    const rWt = sm83AddDaa(b3[2], off2[1]);
    const wt = rWt.carry ? 0x99 : rWt.val;

    const d0 = szHi & 0x0F;
    const d1 = (szLo >> 4) & 0x0F;
    const d2 = szLo & 0x0F;
    if (d0 > 0) drawText(String(d0), 80, 90, 0);
    if (d0 > 0 || d1 > 0) drawText(String(d1), 88, 90, 0);
    drawText(String(d2), 96, 90, 0);

    // Height X.Y m straddling the baked '.' at x=128!
    drawText(String((wt >> 4) & 0x0F), 122, 90, 0);
    drawText(String(wt & 0x0F), 132, 90, 0);
  } else if (qi === 1 && (opts.showBanner || (opts.introTick !== undefined && opts.introTick >= 24))) {
    // Q2 Gold Bags (tens, y=68) & Gold Coins (ones, y=88)
    const tens = Math.min(8, Math.floor(snap.quest_progress / 10));
    const ones = snap.quest_progress % 10;
    const bx0 = Math.floor((160 - tens * 16) / 2);
    for (let i = 0; i < tens; i++) {
      octx.drawImage(A.qc_props, 0, 0, 16, 16, bx0 + i * 16, 68, 16, 16);
    }
    const cx0 = Math.floor((160 - ones * 16) / 2);
    for (let i = 0; i < ones; i++) {
      octx.drawImage(A.qc_props, 16, 0, 16, 16, cx0 + i * 16, 88, 16, 16);
    }
  } else if (qi === 2 && (opts.showBanner || (opts.introTick !== undefined && opts.introTick >= 24))) {
    // Q3 Orbs lined up in the center
    const n = Math.min(9, snap.quest_progress);
    const ox0 = Math.floor((160 - n * 16) / 2);
    for (let i = 0; i < n; i++) {
      octx.drawImage(A.item_icons, ITEM.ORB * 16, 0, 16, 16, ox0 + i * 16, 80, 16, 16);
    }
  } else if (qi === 3 && (opts.showBanner || (opts.introTick !== undefined && opts.introTick >= 24))) {
    // Q4 Flapping Fairies at exact Bank 3 $6F4C coordinates!
    const n = Math.max(1, Math.min(9, snap.quest_progress));
    const start = QC_Q4_FAIRY_START[n - 1];
    const flap = ((state.frame & 16) ? 1 : 0);
    for (let i = 0; i < n; i++) {
      const [fx, fy] = QC_Q4_FAIRY_POS[start + i];
      octx.drawImage(A.qc_props, (2 + flap) * 16, 0, 16, 16, fx, fy, 16, 16);
    }
  }
}

function renderResultCertificate(snap) {
  const A = state.assets;
  const isMs = snap.quest_level === 6 || snap.quest_level === 10;
  // Authentic Result Certificate WITH Guild Receptionist Girl art + baked "has beaten / level  ." + "Next   End"
  octx.drawImage(isMs ? A.cert_bg_ms : A.cert_bg, 0, 0);

  // Animated talking mouth / blink (exact Bank 1 $7092 CERT_GM_TILES at scr=(120, 72))
  const mFrame = (state.clearTicks < 256) ? CERT_GM_FRAMES[(state.clearTicks >> 2) & 7] : 0;
  octx.drawImage(A.cert_mouth, mFrame * 8, 0, 8, 16, 120, 72, 8, 16);

  // Centered player name on chalkboard at exact OAM slots 19..26 (y=18)
  const nm = decodeCharmapName(snap.name);
  const nx = 16 + Math.floor((8 - nm.length) * 4);
  drawText(nm, nx, 18, 0);

  // Cleared quest level digit right in "level _ ." gap (exact OAM slot 1: scr=(64, 48))
  const lvlTxt = snap.quest_level === 10 ? "M" : String(snap.quest_level);
  drawText(lvlTxt, 64, 52, 0);

  // Interactive Next / End pointing hand cursor (exact OAM slots 2..3: y=120, x=24 or x=88)
  if (!isMs) {
    octx.drawImage(A.hand_cursor, state.certCursor === 0 ? 24 : 88, 120);
  }
}

function renderCrestShrine(snap) {
  const A = state.assets;
  const isL10 = snap.quest_level === 10;
  octx.drawImage(isL10 ? A.shrine_bg_10 : A.shrine_bg_6, 0, 0);

  // Draw already-earned crests + newly stamped quest crest
  if (isL10) {
    octx.drawImage(A.shrine_crests, 4 * 16, 0, 16, 16, 72, 56, 16, 16);
  }
  for (let i = 0; i < 4; i++) {
    const qnum = i + 1;
    const earned = (qnum === snap.quest_type && state.shrinePlaced) ||
      (qnum !== snap.quest_type && snap.unlocked_level[i] > snap.quest_level);
    if (earned) {
      const [cx, cy] = SHRINE_CREST_POS[i];
      octx.drawImage(A.shrine_crests, i * 16, 0, 16, 16, cx, cy, 16, 16);
    }
  }
  octx.drawImage(A.hand_cursor, state.certCursor === 0 ? 24 : 88, 120);
}

function renderAuthenticCharSheet(snap, isStatPopup = false) {
  const A = state.assets;
  const av = snap.avatar & 1;
  octx.drawImage(av === 0 ? A.char_sheet_bg_0 : A.char_sheet_bg_1, 0, 0);
  if (isStatPopup) {
    // Authentic Bank 3 $7D7F/$7E05 6-sprite animated chibi reaction inside top-right portrait frame!
    const kind = Math.min(6, snap.stat_popup_kind || 0);
    const phase = (kind === 6) ? ((state.frame >> 4) & 1) : ((state.frame >> 3) & 1);
    const rIdx = kind * 2 + phase;
    octx.drawImage(av === 0 ? A.char_react_0 : A.char_react_1, rIdx * 32, 0, 32, 32, 108, 20, 32, 32);
  } else {
    // Animated 4-frame resting hero portrait at exact OAM (Y=0x2C-16=28, X=0x7C-8=116)
    const eyeF = (state.frame >> 5) & 3;
    octx.drawImage(av === 0 ? A.char_eyes_0 : A.char_eyes_1, eyeF * 16, 0, 16, 16, 116, 28, 16, 16);
  }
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

function drawKonamiBrackets(col, row, wCells, hCells, altLight) {
  const A = state.assets;
  if (!A.dungeon_brackets) return;
  const x = col * 16;
  const y = row * 16;
  const dxR = (wCells >= 2) ? 24 : 8;
  const dyB = (hCells >= 2) ? 24 : 8;
  const base = altLight ? 4 : 0;
  octx.drawImage(A.dungeon_brackets, (base + 0) * 8, 0, 8, 16, x,       y - 8,   8, 16);
  octx.drawImage(A.dungeon_brackets, (base + 1) * 8, 0, 8, 16, x + dxR, y - 8,   8, 16);
  octx.drawImage(A.dungeon_brackets, (base + 2) * 8, 0, 8, 16, x,       y + dyB, 8, 16);
  octx.drawImage(A.dungeon_brackets, (base + 3) * 8, 0, 8, 16, x + dxR, y + dyB, 8, 16);
}

function renderDungeonRoom(snap, opts = {}) {
  const A = state.assets;
  const themeId = snap.theme_id & 3;
  const themeImg = A.themes[themeId];
  const animSlots = THEME_ANIM_SLOT[themeId];
  const animFrame = (state.frame >> 3) & 7;
  const blink = (state.frame >> 4) & 1;
  const fogFrame = (state.frame >> 3) & 3;

  octx.save();
  if (opts.forceShakeX) {
    octx.translate(opts.forceShakeX, 0);
  } else if (state.boulderShake > 0) {
    const [bx, by] = BOULDER_SHAKE[(24 - state.boulderShake) & 7];
    octx.translate(bx, by);
  } else if (state.screenShake > 0) {
    const sx = ((state.screenShake & 1) ? 2 : -2);
    octx.translate(sx, 0);
  }

  // 1. 10x8 Room Metatiles (160x128) with animated dark fog ($7F8F), water/lava/torches & Lamplit spiral reveal!
  for (let r = 0; r < 8; r++) {
    for (let c = 0; c < 10; c++) {
      const idx = r * 10 + c;
      const dx = c * 16;
      const dy = r * 16;
      let isDark = !!snap.dark_mask[idx];
      if (!isDark && state.lamplitAnim && state.lamplitAnim.prevDark[idx]) {
        // Outward spiral reveal radius from player position
        const dist = Math.abs(r - snap.player_row) + Math.abs(c - snap.player_col);
        const curRad = (state.lamplitAnim.timer / state.lamplitAnim.duration) * 14;
        if (dist > curRad) isDark = true;
      }
      if (isDark) {
        octx.drawImage(A.anim_fog, fogFrame * 16, 0, 16, 16, dx, dy, 16, 16);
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
        const aSlot = animSlots[tid];
        if (aSlot !== undefined && A.theme_anim) {
          octx.drawImage(A.theme_anim, aSlot * 16, (themeId * 8 + animFrame) * 16, 16, 16, dx, dy, 16, 16);
        } else {
          octx.drawImage(themeImg, tid * 16, 0, 16, 16, dx, dy, 16, 16);
        }
      }
    }
  }

  // 2. Active-Room Monsters (100% EXACT anim_state ^ anim_mask @ 32f + authentic glowing dark eyes!)
  for (const m of snap.mons) {
    const mw = m.width || 1;
    const mh = m.height || 1;
    let anyLit = false;
    let anyDark = false;
    for (let dr = 0; dr < mh; dr++) {
      for (let dc = 0; dc < mw; dc++) {
        const rr = m.row + dr;
        const cc = m.col + dc;
        if (rr < 8 && cc < 10 && snap.dark_mask[rr * 10 + cc]) anyDark = true;
        else anyLit = true;
      }
    }
    const isShaking = state.shakeMonTimer > 0 && m.slot_index === state.shakeMonSlot;
    if (isShaking && (state.shakeMonTimer & 2)) continue;
    const sx = isShaking ? ((state.shakeMonTimer & 1) ? 2 : -2) : 0;

    if (anyLit) {
      drawMonster(m, sx);
    }
    if (anyDark && A.dark_eyes) {
      for (let dr = 0; dr < mh; dr++) {
        for (let dc = 0; dc < mw; dc++) {
          const rr = m.row + dr;
          const cc = m.col + dc;
          if (rr >= 8 || cc >= 10 || !snap.dark_mask[rr * 10 + cc]) continue;
          if (anyLit) {
            octx.drawImage(A.anim_fog, fogFrame * 16, 0, 16, 16, cc * 16, rr * 16, 16, 16);
          }
          let eyeIdx = 0;
          if (mw === 1 && mh === 2) eyeIdx = (dr === 0) ? 2 : 1;
          else if (mw === 2 && mh === 1) eyeIdx = (dc === 0) ? 4 : 3;
          else if (mw === 2 && mh === 2) eyeIdx = (dr === 0) ? (dc === 0 ? 8 : 7) : (dc === 0 ? 6 : 5);
          octx.drawImage(A.dark_eyes, eyeIdx * 16, 0, 16, 16, cc * 16 + sx, rr * 16, 16, 16);
        }
      }
    }
  }

  // Ghost of just-killed monster flashing before dissolve
  if (state.ghostMon && state.ghostMon.timer < 14) {
    if ((state.ghostMon.timer & 2) === 0) {
      drawMonster(state.ghostMon.mon, (state.ghostMon.timer & 1) ? 2 : -2);
    }
  }

  // 3. Player Hero Sprite (ALWAYS drawn ON TOP of dungeon tiles including holes/lava!)
  if (!opts.hideHero) {
    const hRow = opts.heroOverride ? opts.heroOverride.row : snap.player_row;
    const hCol = opts.heroOverride ? opts.heroOverride.col : snap.player_col;
    const hFace = opts.heroOverride ? opts.heroOverride.facing : (snap.player_facing & 3);
    const hx = hCol * 16 + (state.shakeHero > 0 ? ((state.shakeHero & 1) ? 2 : -2) : 0);
    const hy = hRow * 16 - (opts.ascendPx || 0);

    if (opts.risingPose) {
      // Exit Door pulsing glow beneath feet + authentic rising hero pose ($60/$62)
      if ((state.frame & 4) === 0) {
        octx.strokeStyle = "rgb(255,255,255)";
        octx.lineWidth = 2;
        octx.strokeRect(hCol * 16 + 2, hRow * 16 + 2, 12, 12);
      }
      const rImg = snap.avatar === 0 ? A.hero_0_rise : A.hero_1_rise;
      octx.drawImage(rImg, hx, hy);
    } else if (opts.collapsed) {
      const dImg = snap.avatar === 0 ? A.hero_0_death : A.hero_1_death;
      octx.drawImage(dImg, hx, hy);
    } else {
      const cloaked = snap.active_buff === ITEM.CLOAK;
      const heroImg = cloaked
        ? (snap.avatar === 0 ? A.hero_0_cloak : A.hero_1_cloak)
        : (snap.avatar === 0 ? A.hero_0 : A.hero_1);
      const sinkPx = opts.sinkFrac ? Math.min(16, Math.floor(opts.sinkFrac * 16)) : 0;
      const hClip = 16 - sinkPx;
      if (hClip > 0 && (!cloaked || (state.frame & 4) === 0)) {
        // Exact GB hole/lava sink: shift hero DOWN by sinkPx while clipping bottom rows at tile edge!
        octx.drawImage(heroImg, hFace * 16, 0, 16, hClip, hx, hy + sinkPx, 16, hClip);
      }

      // 3a. Authentic Konami Overhead Speech Bubbles above Hero (c_src/anim_gb.c:476-501)!
      // Orb Scan Result (Orb=3, Sword=4, Shield=5) or Exploration Warning (Crack=2 > Trap=1 > Secret=0)
      if (!opts.sinkFrac && !opts.heroOverride && A.dungeon_bubbles) {
        let bubbleIdx = -1;
        if (snap.substate === SUB.POPUP && snap.popup_kind === 4) {
          if (snap.last_orb_scan_result === 7) bubbleIdx = 3;
          else if (snap.last_orb_scan_result === 8) bubbleIdx = 4;
          else if (snap.last_orb_scan_result === 9) bubbleIdx = 5;
        } else if (snap.substate === SUB.EXPLORE && snap.warning_flags !== 0) {
          if (snap.warning_flags & 2) bubbleIdx = 2;       // WORLD_WARN_CRACK_AHEAD (0x02) -> jump
          else if (snap.warning_flags & 4) bubbleIdx = 1;  // WORLD_WARN_TRAP_FLOOR  (0x04) -> !!
          else if (snap.warning_flags & 1) bubbleIdx = 0;  // WORLD_WARN_SECRET_NEAR (0x01) -> ?
        }
        if (bubbleIdx >= 0) {
          const by = hRow >= 1 ? (hy - 16) : (hy + 16);
          octx.drawImage(A.dungeon_bubbles, bubbleIdx * 16, 0, 16, 16, hx, by, 16, 16);
        }
      }
    }
  }

  // 3b. Active Fairy Rescue Orbit Sprite (flapping around hero!)
  if (state.fairyOrbit) {
    const fo = state.fairyOrbit;
    const ang = (fo.timer / fo.duration) * Math.PI * 4;
    const rad = Math.max(4, 24 - (fo.timer / fo.duration) * 14);
    const fx = Math.round(fo.cx + Math.cos(ang) * rad - 8);
    const fy = Math.round(fo.cy + Math.sin(ang) * rad - 8 - (fo.timer > 52 ? (fo.timer - 52) * 3 : 0));
    const flap = (state.frame & 8) ? 1 : 0;
    octx.drawImage(A.qc_props, (2 + flap) * 16, 0, 16, 16, fx, fy, 16, 16);
  }

  // 4. Authentic 4-Corner Konami Target / Aim Cursor Brackets (full multi-cell monster footprint!)
  if (snap.substate === SUB.TARGET_ADJ || snap.substate === SUB.AIM_CURSOR || snap.substate === SUB.ADJ_ITEM) {
    let bCol = snap.cursor_col;
    let bRow = snap.cursor_row;
    let bW = 1;
    let bH = 1;
    if (snap.substate === SUB.TARGET_ADJ && snap.target_kind === 1) {
      const tm = snap.mons.find((m) => m.slot_index === snap.target_slot);
      if (tm) {
        bCol = tm.col;
        bRow = tm.row;
        bW = tm.width || 1;
        bH = tm.height || 1;
      }
    } else if (snap.substate === SUB.AIM_CURSOR && snap.pending_item_id === ITEM.FAIGAA) {
      bW = 2;
      bH = 2;
    }
    drawKonamiBrackets(bCol, bRow, bW, bH, !!blink);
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

  // 7. Bottom 16px DMG HUD Bar (y=128..143) with Authentic Konami Status & Buff Icons!
  octx.fillStyle = "rgb(255,255,255)";
  octx.fillRect(0, 128, 160, 16);
  octx.fillStyle = "rgb(0,0,0)";
  octx.fillRect(0, 128, 160, 1);
  drawText(`HP${String(snap.hp).padStart(2, " ")}/${String(snap.max_hp).padStart(2, " ")}`, 2, 133, 0);
  const qLbl = ["", "M", "G", "O", "F"][snap.quest_type] || "Q";
  drawText(`${qLbl}:${snap.quest_progress}/${snap.quest_target}`, 48, 133, 0);

  const monTurnActive = state.vfx.some((v) => (v.kind === "reticule" || v.kind === "hero_hit") && v.timer >= v.delay);
  const isAiming = (snap.substate === SUB.AIM_CURSOR || snap.substate === SUB.ADJ_ITEM) && snap.pending_item_id > 0;
  const isOrbScan = snap.substate === SUB.POPUP && snap.popup_kind === 4;

  if (isAiming) {
    octx.drawImage(A.item_icons, snap.pending_item_id * 16, 0, 16, 16, 90, 128, 16, 16);
    drawText("AIM", 108, 133, 0);
  } else if (isOrbScan) {
    octx.drawImage(A.item_icons, ITEM.ORB * 16, 0, 16, 16, 90, 128, 16, 16);
    const lbl = snap.last_orb_scan_result === 7 ? "ORB!"
      : snap.last_orb_scan_result === 8 ? "SWD!"
      : snap.last_orb_scan_result === 9 ? "SHD!" : "NONE";
    drawText(lbl, 108, 133, 0);
  } else if (monTurnActive && A.hud_icons) {
    octx.drawImage(A.hud_icons, 16, 0, 16, 16, 90, 128, 16, 16);
    if (snap.poison_turns > 0) drawText(String(snap.poison_turns), 108, 133, 0);
  } else if (snap.poison_turns > 0 && A.hud_icons) {
    octx.drawImage(A.hud_icons, 32, 0, 16, 16, 90, 128, 16, 16);
    drawText(String(snap.poison_turns), 108, 133, 0);
  } else if (snap.active_buff > 0) {
    octx.drawImage(A.item_icons, snap.active_buff * 16, 0, 16, 16, 90, 128, 16, 16);
    drawText(String(snap.buff_turns), 108, 133, 0);
  } else {
    if (A.hud_icons) octx.drawImage(A.hud_icons, 0, 0, 16, 16, 90, 128, 16, 16);
    if (snap.warning_flags & 2) drawText("JMP", 108, 133, 0);      // WORLD_WARN_CRACK_AHEAD (0x02)
    else if (snap.warning_flags & 4) drawText("!!", 109, 133, 0);  // WORLD_WARN_TRAP_FLOOR  (0x04)
    else if (snap.warning_flags & 1) drawText("?", 111, 133, 0);   // WORLD_WARN_SECRET_NEAR (0x01)
    else if (snap.quest_complete) drawText("EXIT", 107, 133, 0);
  }

  const flTxt = `B${snap.current_floor}F`;
  drawText(flTxt, flTxt.length >= 4 ? 134 : 139, 133, 0);
}

function renderVfxLayer() {
  const A = state.assets;
  for (const v of state.vfx) {
    if (v.timer < v.delay) continue;
    const t = v.timer - v.delay;
    const p = t / v.duration;

    if (v.kind === "slash") {
      // Authentic Konami 16x16 diagonal sword slash (Bank 5 $4018 0x28..0x2B, H-flipped on crit!)
      if (A.vfx_slash && (t & 2) === 0) {
        const sx = v.crit ? 16 : 0;
        octx.drawImage(A.vfx_slash, sx, 0, 16, 16, Math.round(v.x - 8), Math.round(v.y - 8), 16, 16);
      }
    } else if (v.kind === "reticule") {
      // Authentic 4-corner Konami monster attack windup reticule around hero (Bank 1 $581D)
      const col = v.col !== undefined ? v.col : Math.floor(v.x / 16);
      const row = v.row !== undefined ? v.row : Math.floor(v.y / 16);
      drawKonamiBrackets(col, row, 1, 1, (t & 4) !== 0);
    } else if (v.kind === "fire") {
      // Authentic Konami 16x32 roaring Fire flame (Bank 5 $405E + FIRE_Y_JITTER)
      if (A.vfx_fire) {
        const frame = (t >> 2) & 1;
        const jy = FIRE_Y_JITTER[(t >> 1) & 3];
        octx.drawImage(A.vfx_fire, frame * 16, 0, 16, 32, Math.round(v.x - 8), Math.round(v.y - 24 + jy), 16, 32);
      }
    } else if (v.kind === "faigaa") {
      // Authentic Konami 10-sprite 32x48 Faigaa inferno (Bank 5 $4070 + FIRE_Y_JITTER)
      if (A.vfx_faigaa) {
        const frame = (t >> 2) & 1;
        const jy = FIRE_Y_JITTER[(t >> 1) & 3];
        octx.drawImage(A.vfx_faigaa, frame * 32, 0, 32, 48, Math.round(v.x - 16), Math.round(v.y - 32 + jy), 32, 48);
      }
    } else if (v.kind === "change") {
      // Authentic Konami Change cloud poof (Bank 5 $4064 0x74 / 0x70)
      if (A.vfx_poof) {
        const frame = (t >> 2) & 1;
        octx.drawImage(A.vfx_poof, frame * 16, 0, 16, 16, Math.round(v.x - 8), Math.round(v.y - 8), 16, 16);
      }
    } else if (v.kind === "dissolve") {
      // Authentic Konami 4-frame vanish starburst (Bank 5 $406A 0x76..0x70)
      if (A.vfx_poof) {
        const step = Math.min(3, Math.floor(p * 4));
        const frame = 2 + (3 - step); // expand-to-vanish starburst
        octx.drawImage(A.vfx_poof, frame * 16, 0, 16, 16, Math.round(v.x - 8), Math.round(v.y - 8), 16, 16);
      }
    } else if (v.kind === "sparkle") {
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
  // 1. Boot Intro & Attract-Mode Story Slides progression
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
      state.intro.titleIdleTicks = 0;
      state.bgp = 0xE4;
      if (!state.intro.titleBgmStarted) {
        state.intro.titleBgmStarted = true;
        apu.play(SND.BGM_TITLE);
      }
    } else if (state.intro.phase === "attract" && state.intro.timer >= 145) {
      state.intro.timer = 0;
      state.intro.attractSlide++;
      if (state.intro.attractSlide >= 4) {
        state.intro.attractSlide = 0;
        state.intro.phase = "konami";
      }
    }
  } else if (state.snap && state.snap.scene === SCENE.TITLE && !state.snap.auto_enabled) {
    // Enter Attract-Mode Story Slides after ~7s idle on settled Title (matching c_src/anim_intro_gb.c)
    state.intro.titleIdleTicks++;
    if (state.intro.titleIdleTicks >= 420) {
      state.intro.phase = "attract";
      state.intro.attractSlide = 0;
      state.intro.timer = 0;
      state.intro.titleIdleTicks = 0;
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

  // 2b. Quest Clear / Certificate / Shrine counters
  if (state.snap && state.snap.scene === SCENE.DUNGEON && state.snap.run_outcome === 2 && !state.transition) {
    state.clearTicks++;
    if (state.clearPhase === "shrine") {
      state.shrineTicks++;
      if (state.shrineTicks === 32 && !state.shrinePlaced) {
        state.shrinePlaced = true;
        apu.play(SND.SFX_CREST_PLACE);
      }
    }
  }

  // 2c. Lamplit spiral & Fairy orbit timers
  if (state.lamplitAnim) {
    state.lamplitAnim.timer++;
    if (state.lamplitAnim.timer >= state.lamplitAnim.duration) state.lamplitAnim = null;
  }
  if (state.fairyOrbit) {
    state.fairyOrbit.timer++;
    if (state.fairyOrbit.timer >= state.fairyOrbit.duration) state.fairyOrbit = null;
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
  if (state.boulderShake > 0) state.boulderShake--;
  if (state.ghostMon) {
    state.ghostMon.timer++;
    if (state.ghostMon.timer >= state.ghostMon.duration) state.ghostMon = null;
  }
}

function advanceAiAndLoadout() {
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
        if (state.snap.scene === SCENE.DUNGEON && state.snap.run_outcome === 2 && state.clearPhase === "celebration") {
          state.clearPhase = "cert";
          state.clearTicks = 0;
          state.certCursor = 0;
          apu.play(SND.BGM_GUILD);
          state.aiStepCooldown = 60;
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
}

function stepLogicFrame() {
  state.frame++;
  apu.step(1 / 60);
  advanceTimers();
  advanceAiAndLoadout();
  if (state.snap) {
    renderScene(state.snap);
    blitPalettized();
    if ((state.frame % 10) === 0) updateStatusUI();
  }
}

function tickFrame(ts) {
  state.lastTs = ts;
  state.frame++;
  // Audio runs on its dedicated drift-compensated 64 Hz clock (`apu.startClock()`) to avoid unfocused-tab RAF distortion!
  advanceTimers();
  advanceAiAndLoadout();
  if (state.snap) {
    renderScene(state.snap);
    blitPalettized();
    if ((state.frame % 10) === 0) updateStatusUI();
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

const DIR_BITS = INPUT.UP | INPUT.DOWN | INPUT.LEFT | INPUT.RIGHT;

window.addEventListener("keydown", (e) => {
  const bits = KEY_MAP[e.code];
  if (bits !== undefined) {
    e.preventDefault();
    // Never let OS key-repeat double-fire A/B/START/SELECT (prevents accidentally
    // activating a Warp Pad or menu right after opening a chest or confirming!).
    if (e.repeat && !(bits & DIR_BITS)) return;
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
      wasmRes, b2Res, b3Res, b7Res, stringsRes, monMetaRes, trophiesRes,
      konami_bg, title_bg, guild_bg, config_bg, name_entry_bg, quest_map_bg,
      qc1, qc2, qc3, qc4,
      cs0, cs1, ce0, ce1, cr0, cr1,
      item_loadout_bg, lh0, lh1, item_menu_bg,
      pickup_gold_bg, pickup_item_bg, pause_bg,
      floor_map_bg, floor_map_tiles,
      qclr0, qclr1, qclr2, qclr3,
      go0, go1, guild_stats_bg,
      hand_cursor, floor_overlays, item_icons,
      hero_0, hero_1, hero_0_cloak, hero_1_cloak, hero_0_death, hero_1_death, hero_0_rise, hero_1_rise,
      sky_bg, sky_hero_0, sky_hero_1, quest_clear_banner, qc_hero_0, qc_hero_1, qc_props,
      cert_bg, cert_bg_ms, cert_mouth, shrine_bg_6, shrine_bg_10, shrine_crests,
      att0, att1, att2, att3, anim_fog, theme_anim,
      dungeon_bubbles, dungeon_brackets, dark_eyes,
      vfx_slash, vfx_fire, vfx_faigaa, vfx_poof, hud_icons,
      monsters, theme0, theme1, theme2, theme3,
    ] = await Promise.all([
      fetch(assetUrl("./dist/cave_noire.wasm")),
      fetch(assetUrl("./dist/assets/bank2.bin")),
      fetch(assetUrl("./dist/assets/bank3.bin")),
      fetch(assetUrl("./dist/assets/bank7.bin")),
      fetch(assetUrl("./dist/assets/strings.json")),
      fetch(assetUrl("./dist/assets/monsters.json")),
      fetch(assetUrl("./dist/assets/monster_trophies.json")),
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
      loadImage(assetUrl("./dist/assets/char_react_0.webp")),
      loadImage(assetUrl("./dist/assets/char_react_1.webp")),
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
      loadImage(assetUrl("./dist/assets/hero_0_rise.webp")),
      loadImage(assetUrl("./dist/assets/hero_1_rise.webp")),
      loadImage(assetUrl("./dist/assets/sky_bg.webp")),
      loadImage(assetUrl("./dist/assets/sky_hero_0.webp")),
      loadImage(assetUrl("./dist/assets/sky_hero_1.webp")),
      loadImage(assetUrl("./dist/assets/quest_clear_banner.webp")),
      loadImage(assetUrl("./dist/assets/qc_hero_0.webp")),
      loadImage(assetUrl("./dist/assets/qc_hero_1.webp")),
      loadImage(assetUrl("./dist/assets/qc_props.webp")),
      loadImage(assetUrl("./dist/assets/cert_bg.webp")),
      loadImage(assetUrl("./dist/assets/cert_bg_ms.webp")),
      loadImage(assetUrl("./dist/assets/cert_mouth.webp")),
      loadImage(assetUrl("./dist/assets/shrine_bg_6.webp")),
      loadImage(assetUrl("./dist/assets/shrine_bg_10.webp")),
      loadImage(assetUrl("./dist/assets/shrine_crests.webp")),
      loadImage(assetUrl("./dist/assets/attract_0.webp")),
      loadImage(assetUrl("./dist/assets/attract_1.webp")),
      loadImage(assetUrl("./dist/assets/attract_2.webp")),
      loadImage(assetUrl("./dist/assets/attract_3.webp")),
      loadImage(assetUrl("./dist/assets/anim_fog.webp")),
      loadImage(assetUrl("./dist/assets/theme_anim.webp")),
      loadImage(assetUrl("./dist/assets/dungeon_bubbles.webp")),
      loadImage(assetUrl("./dist/assets/dungeon_brackets.webp")),
      loadImage(assetUrl("./dist/assets/dark_eyes.webp")),
      loadImage(assetUrl("./dist/assets/vfx_slash.webp")),
      loadImage(assetUrl("./dist/assets/vfx_fire.webp")),
      loadImage(assetUrl("./dist/assets/vfx_faigaa.webp")),
      loadImage(assetUrl("./dist/assets/vfx_poof.webp")),
      loadImage(assetUrl("./dist/assets/hud_icons.webp")),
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
      trophies: await trophiesRes.json(),
      konami_bg, title_bg, guild_bg, config_bg, name_entry_bg, quest_map_bg,
      quest_confirm_bgs: [qc1, qc2, qc3, qc4],
      char_sheet_bg_0: cs0, char_sheet_bg_1: cs1,
      char_eyes_0: ce0, char_eyes_1: ce1,
      char_react_0: cr0, char_react_1: cr1,
      item_loadout_bg, loadout_hero_0: lh0, loadout_hero_1: lh1, item_menu_bg,
      pickup_gold_bg, pickup_item_bg, pause_bg,
      floor_map_bg, floor_map_tiles,
      quest_clear_bgs: [qclr0, qclr1, qclr2, qclr3],
      game_over_bg_0: go0, game_over_bg_1: go1, guild_stats_bg,
      hand_cursor, floor_overlays, item_icons,
      hero_0, hero_1, hero_0_cloak, hero_1_cloak, hero_0_death, hero_1_death, hero_0_rise, hero_1_rise,
      sky_bg, sky_hero_0, sky_hero_1, quest_clear_banner, qc_hero_0, qc_hero_1, qc_props,
      cert_bg, cert_bg_ms, cert_mouth, shrine_bg_6, shrine_bg_10, shrine_crests,
      attract_slides: [att0, att1, att2, att3],
      anim_fog, theme_anim,
      dungeon_bubbles, dungeon_brackets, dark_eyes,
      vfx_slash, vfx_fire, vfx_faigaa, vfx_poof, hud_icons,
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
    apu.startClock();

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
        clearPhase: state.clearPhase,
        certCursor: state.certCursor,
        defeatedCount: getDefeatedMonsters().length,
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
