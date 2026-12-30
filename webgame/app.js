/* Cave Noire Enhanced — WebAssembly Frontend (160x144 DMG Renderer + WebAudio + AUTO AI) */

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

const QUEST_NAMES = ["", "Monster", "Gold", "Orb", "Fairy"];
const QUEST_GOALS = [
  "",
  (n) => `Slay ${n} monsters.`,
  (n) => `Get ${n} gold.`,
  (n) => `Find ${n} orbs.`,
  (n) => `Rescue ${n} fairies.`,
];

/* Exact Bank 0 $2D6B item icon group table (high nibble = floor overlay group 0..8) */
const ITEM_ICON_GROUP = [
  0, 2, 2, 1, 1, 1, 3, 6, 3, 3, 3, 1, 3, 1, 1, 1,
  8, 8, 2, 3, 7, 1, 1, 1, 4, 4, 4, 4, 5, 5, 5, 5,
];

/* Name Entry 4x15 grid matching menu_logic.c */
const NAME_GRID = [
  "ABCDE FGHIJ KLMNO",
  "PQRST UVWXY Z0123",
  "45678 9!?.- /()@#",
  "abcde fghij klm*E",
].map((r) => r.replace(/ /g, ""));

/* 4-shade DMG Palettes: [lightest (255), light (170), dark (85), darkest (0)] */
const PALETTES = {
  dmg:    [[224, 248, 208], [136, 192, 112], [52, 104, 86],  [8, 24, 32]],
  pocket: [[232, 236, 224], [168, 174, 160], [88, 94, 84],   [20, 24, 20]],
  amber:  [[255, 236, 184], [218, 164, 72],  [128, 76, 24],  [32, 16, 8]],
  bw:     [[255, 255, 255], [176, 176, 176], [88, 88, 88],   [0, 0, 0]],
};

const SRAM_STORAGE_KEY = "cave_noire_enhanced_sram_v1";
const IDLE_FRAMES_LIMIT = 900; // 15 seconds @ 60 Hz

/* Minimal crisp 5x7 pixel font for crisp DMG UI text at 160x144 */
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
 * Minimal WebAudio Game Boy Chiptune SFX + Extracted Victory PCM Playback
 * ------------------------------------------------------------------------- */
class SoundEngine {
  constructor() {
    this.ctx = null;
    this.muted = false;
    this.victoryBuf = null;
  }

  ensureCtx() {
    if (!this.ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) this.ctx = new AC();
    }
    if (this.ctx && this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
  }

  async loadVictoryWav(url) {
    try {
      const res = await fetch(url);
      if (!res.ok) return;
      this.victoryArrayBuf = await res.arrayBuffer();
    } catch {
      // Optional audio asset
    }
  }

  tone(freq, dur, type = "square", vol = 0.08, slideTo = null) {
    if (this.muted) return;
    this.ensureCtx();
    if (!this.ctx) return;
    const now = this.ctx.currentTime;
    const osc = this.ctx.createOscillator();
    const gain = this.ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, now);
    if (slideTo !== null) {
      osc.frequency.exponentialRampToValueAtTime(Math.max(40, slideTo), now + dur);
    }
    gain.gain.setValueAtTime(vol, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + dur);
    osc.connect(gain);
    gain.connect(this.ctx.destination);
    osc.start(now);
    osc.stop(now + dur + 0.01);
  }

  playSfx(kind) {
    if (this.muted) return;
    switch (kind) {
      case "cursor":  this.tone(660, 0.04, "square", 0.05); break;
      case "confirm": this.tone(880, 0.06, "square", 0.06, 1320); break;
      case "cancel":  this.tone(420, 0.06, "square", 0.05, 280); break;
      case "attack":  this.tone(240, 0.09, "sawtooth", 0.08, 90); break;
      case "kill":    this.tone(520, 0.12, "square", 0.07, 1040); break;
      case "hurt":    this.tone(160, 0.14, "sawtooth", 0.09, 70); break;
      case "pickup":  this.tone(660, 0.07, "triangle", 0.08, 990); break;
      case "stairs":  this.tone(480, 0.18, "square", 0.06, 220); break;
      case "blocked": this.tone(130, 0.05, "square", 0.05); break;
      case "clear":
        this.playVictoryVoice();
        break;
      case "over":
        this.tone(330, 0.18, "square", 0.07, 140);
        break;
    }
  }

  async playVictoryVoice() {
    if (this.muted) return;
    this.ensureCtx();
    if (!this.ctx || !this.victoryArrayBuf) {
      this.tone(523, 0.15, "square", 0.07, 1046);
      return;
    }
    try {
      if (!this.victoryBuf) {
        this.victoryBuf = await this.ctx.decodeAudioData(this.victoryArrayBuf.slice(0));
      }
      const src = this.ctx.createBufferSource();
      src.buffer = this.victoryBuf;
      const gain = this.ctx.createGain();
      gain.gain.value = 0.25;
      src.connect(gain);
      gain.connect(this.ctx.destination);
      src.start();
    } catch {
      this.tone(523, 0.15, "square", 0.07, 1046);
    }
  }
}

/* -------------------------------------------------------------------------
 * Asset Loader + Dynamic DMG Palette Recoloring
 * ------------------------------------------------------------------------- */
async function loadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`Failed to load image: ${url}`));
    img.src = url;
  });
}

function decodeCharmapName(bytes) {
  // Basic EN Cave Noire charmap A decoding ($00-$19=A-Z, $1A-$23=0-9, $3A=space)
  let out = "";
  for (let i = 0; i < bytes.length; i++) {
    const b = bytes[i];
    if (b === 0x3a) out += " ";
    else if (b < 26) out += String.fromCharCode(65 + b);
    else if (b >= 26 && b < 36) out += String.fromCharCode(48 + (b - 26));
    else out += " ";
  }
  return out.trim() || "PENTARO";
}

/* -------------------------------------------------------------------------
 * Snapshot Reader (matches webgame/wasm_entry.c WasmSnapshot exact layout)
 * ------------------------------------------------------------------------- */
function readSnapshot(memU8, ptr) {
  const u8 = (off) => memU8[ptr + off];
  const u16 = (off) => memU8[ptr + off] | (memU8[ptr + off + 1] << 8);
  const slice = (off, len) => memU8.slice(ptr + off, ptr + off + len);

  const monCount = u8(81);
  const mons = [];
  for (let i = 0; i < monCount; i++) {
    const base = 405 + i * 10;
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
    });
  }
  const evCount = u8(14);
  const events = Array.from(slice(525, evCount));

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
 * Main Application State & Renderer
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
const resetSaveBtn = document.getElementById("resetSaveBtn");

const sound = new SoundEngine();

const state = {
  wasm: null,
  memU8: null,
  snapPtr: 0,
  sramPtr: 0,
  snap: null,
  assets: {},
  paletteKey: "dmg",
  frame: 0,
  idleFrames: 0,
  aiActive: false,
  aiStepCooldown: 0,
  logs: [],
};

function logEvent(msg) {
  state.logs.unshift(msg);
  if (state.logs.length > 24) state.logs.pop();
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
    // Start fresh SRAM
  }
}

function refreshSnapshot() {
  state.memU8 = new Uint8Array(state.wasm.memory.buffer);
  state.snap = readSnapshot(state.memU8, state.snapPtr);
}

function handleStepFeedback(prevSnap, nextSnap, inputBits) {
  // Audio + Event log feedback
  if (nextSnap.scene !== prevSnap.scene) {
    if (nextSnap.scene === SCENE.GUILD && prevSnap.scene === SCENE.TITLE) {
      sound.playSfx("confirm");
      logEvent("Entered Guild Hall.");
    } else if (nextSnap.scene === SCENE.DUNGEON) {
      sound.playSfx("stairs");
      logEvent(`Entered ${QUEST_NAMES[nextSnap.quest_type]} L${nextSnap.quest_level} B${nextSnap.current_floor}F.`);
    } else {
      sound.playSfx("confirm");
    }
  } else if (inputBits !== INPUT.NONE) {
    if (nextSnap.scene === SCENE.GUILD && prevSnap.auto_enabled !== nextSnap.auto_enabled) {
      sound.playSfx("confirm");
      logEvent(`AUTO AI ${nextSnap.auto_enabled ? "ON (15s idle)" : "OFF"}.`);
    } else if (nextSnap.scene !== SCENE.DUNGEON) {
      if (inputBits & (INPUT.UP | INPUT.DOWN | INPUT.LEFT | INPUT.RIGHT)) sound.playSfx("cursor");
      else if (inputBits & INPUT.B) sound.playSfx("cancel");
    }
  }

  for (const ev of nextSnap.events) {
    if (ev === 12) { sound.playSfx("attack"); logEvent("Hit monster!"); }
    else if (ev === 13) { sound.playSfx("kill"); logEvent(`Monster defeated! (${nextSnap.quest_progress}/${nextSnap.quest_target})`); }
    else if (ev === 18) { sound.playSfx("hurt"); logEvent(`Took ${nextSnap.last_damage} dmg! HP ${nextSnap.hp}/${nextSnap.max_hp}`); }
    else if (ev === 15 || ev === 16) { sound.playSfx("pickup"); logEvent("Picked up item/gold."); }
    else if (ev === 5) { sound.playSfx("stairs"); logEvent(`Descended to B${nextSnap.current_floor}F.`); }
    else if (ev === 21) { sound.playSfx("confirm"); logEvent("Quest objective complete! Exit Door opened!"); }
    else if (ev === 22) { sound.playSfx("clear"); logEvent(`QUEST CLEARED: ${QUEST_NAMES[nextSnap.quest_type]} L${nextSnap.quest_level}!`); }
    else if (ev === 20) { sound.playSfx("over"); logEvent("Defeated! Game Over."); }
    else if (ev === 8) { sound.playSfx("blocked"); }
  }

  if (prevSnap.auto_enabled !== nextSnap.auto_enabled && nextSnap.scene === SCENE.DUNGEON) {
    sound.playSfx("confirm");
    logEvent(`Pause AUTO AI ${nextSnap.auto_enabled ? "ON" : "OFF"}.`);
  }
}

function sendPlayerInput(bits) {
  if (!state.wasm || !state.snap) return;
  // Any user input immediately resets the 15-second idle timer and pauses AI takeover!
  state.idleFrames = 0;
  state.aiActive = false;
  sound.ensureCtx();

  const prev = state.snap;
  state.wasm.wasm_step(bits);
  refreshSnapshot();
  handleStepFeedback(prev, state.snap, bits);
  saveSramToStorage();
  updateStatusUI();
}

/* -------------------------------------------------------------------------
 * Crisp 160x144 Grayscale Drawing Helpers (Palettized to DMG on Blit)
 * ------------------------------------------------------------------------- */
function drawText(text, x, y, shade = 0) {
  const s = String(text).toUpperCase();
  const c = `rgb(${shade},${shade},${shade})`;
  octx.fillStyle = c;
  let cx = x;
  for (let i = 0; i < s.length; i++) {
    const glyph = FONT_5X7[s[i]] || FONT_5X7[" "];
    for (let r = 0; r < 7; r++) {
      const bits = glyph[r];
      for (let col = 0; col < 5; col++) {
        if (bits & (16 >> col)) {
          octx.fillRect(cx + col, y + r, 1, 1);
        }
      }
    }
    cx += 6;
  }
}

function drawBox(x, y, w, h) {
  octx.fillStyle = "rgb(255,255,255)";
  octx.fillRect(x, y, w, h);
  octx.strokeStyle = "rgb(0,0,0)";
  octx.lineWidth = 2;
  octx.strokeRect(x + 1, y + 1, w - 2, h - 2);
}

function renderScene(snap) {
  const A = state.assets;
  octx.fillStyle = "rgb(255,255,255)";
  octx.fillRect(0, 0, 160, 144);

  if (snap.scene === SCENE.TITLE) {
    octx.drawImage(A.title_bg, 0, 0);
    if ((state.frame >> 4) & 1) {
      // Subtle blink on PUSH START KEY hint
      octx.fillStyle = "rgba(255,255,255,0.22)";
      octx.fillRect(24, 120, 112, 8);
    }
    return;
  }

  if (snap.scene === SCENE.GUILD) {
    octx.drawImage(A.guild_bg, 0, 0);
    // Hand cursor at exact Enhanced Guild Y rows (y=16, 32, 48 -> screen y = OAM_Y - 16)
    const handY = [16, 32, 48][Math.min(2, snap.guild_cursor)];
    octx.drawImage(A.hand_cursor, 24, handY);
    // Auto ON/OFF indicator inside Guild box right next to "Auto"
    drawText(snap.auto_enabled ? "ON" : "OFF", 63, 52, 0);
    return;
  }

  if (snap.scene === SCENE.CONFIG_MENU) {
    drawBox(8, 8, 144, 128);
    drawText("CONFIG MENU", 44, 18, 0);
    const opts = ["END", "RENAME", "DATA WIPE"];
    for (let i = 0; i < 3; i++) {
      drawText(opts[i], 44, 42 + i * 20, 0);
      if (snap.config_confirm === 0 && snap.config_option === i + 1) {
        octx.drawImage(A.hand_cursor, 24, 38 + i * 20);
      }
    }
    if (snap.config_confirm !== 0) {
      drawText("OK", 48, 108, 0);
      drawText("NO", 96, 108, 0);
      octx.drawImage(A.hand_cursor, snap.config_confirm === 1 ? 28 : 76, 104);
    }
    return;
  }

  if (snap.scene === SCENE.CONFIG_AVATAR || snap.scene === SCENE.CONFIG_NAME) {
    drawBox(4, 4, 152, 136);
    drawText(snap.scene === SCENE.CONFIG_AVATAR ? "CHOOSE AVATAR" : "ENTER NAME", 36, 12, 0);
    octx.drawImage(A.hero_0, 48, 0, 16, 16, 40, 26, 16, 16);
    octx.drawImage(A.hero_1, 48, 0, 16, 16, 104, 26, 16, 16);
    octx.strokeStyle = "rgb(0,0,0)";
    octx.lineWidth = 1;
    octx.strokeRect(snap.avatar === 0 ? 38 : 102, 24, 20, 20);
    drawText(`NAME: ${decodeCharmapName(snap.name)}`, 20, 48, 0);
    if (snap.scene === SCENE.CONFIG_NAME) {
      for (let r = 0; r < 4; r++) {
        for (let c = 0; c < 15; c++) {
          const ch = NAME_GRID[r][c] || " ";
          const gx = 10 + c * 9;
          const gy = 68 + r * 14;
          if (r === snap.name_grid_row && c === snap.name_grid_col) {
            octx.fillStyle = "rgb(0,0,0)";
            octx.fillRect(gx - 1, gy - 1, 7, 9);
            drawText(ch, gx, gy, 255);
          } else {
            drawText(ch, gx, gy, 0);
          }
        }
      }
      drawText("A:TYPE B:DEL E:END", 22, 126, 85);
    } else {
      drawText("LEFT/RIGHT + A", 38, 86, 0);
    }
    return;
  }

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
    // Bottom quest/level HUD strip
    octx.fillStyle = "rgb(255,255,255)";
    octx.fillRect(0, 124, 160, 20);
    octx.fillStyle = "rgb(0,0,0)";
    octx.fillRect(0, 124, 160, 1);
    const lvl = snap.selected_level[qidx] || 1;
    const maxU = Math.min(10, snap.unlocked_level[qidx] || 1);
    const selQ = snap.scene === SCENE.QUEST_SELECT ? ">" : " ";
    const selL = snap.scene === SCENE.LEVEL_SELECT ? ">" : " ";
    drawText(`${selQ}Q${qkind}:${QUEST_NAMES[qkind]}`, 4, 130, 0);
    drawText(`${selL}L${lvl}/${maxU}`, 106, 130, 0);
    return;
  }

  if (snap.scene === SCENE.QUEST_CONFIRM) {
    drawBox(8, 12, 144, 120);
    drawText(`QUEST ${snap.quest_type}: ${QUEST_NAMES[snap.quest_type]}`, 20, 26, 0);
    drawText(`LEVEL ${snap.quest_level === 10 ? "MASTER" : snap.quest_level}`, 20, 42, 0);
    const goalFn = QUEST_GOALS[snap.quest_type] || (() => "");
    drawText(goalFn(snap.quest_target), 20, 64, 0);
    drawText("OK", 48, 102, 0);
    drawText("NO", 96, 102, 0);
    octx.drawImage(A.hand_cursor, snap.confirm_cursor === 0 ? 28 : 76, 98);
    return;
  }

  if (snap.scene === SCENE.CHARACTER_SHEET) {
    renderStatsSheet(snap, "PRESS A TO CONTINUE");
    return;
  }

  if (snap.scene === SCENE.ITEM_LOADOUT || snap.scene === SCENE.DUNGEON_READY) {
    drawBox(6, 6, 148, 132);
    drawText("STARTING ITEMS", 36, 18, 0);
    for (let i = 0; i < 4; i++) {
      const ix = 16 + i * 34;
      const iy = 48;
      octx.strokeStyle = "rgb(0,0,0)";
      octx.lineWidth = 2;
      octx.strokeRect(ix, iy, 24, 24);
      if (i < snap.loadout_revealed && snap.inventory[i] > 0) {
        octx.drawImage(A.item_icons, snap.inventory[i] * 16, 0, 16, 16, ix + 4, iy + 4, 16, 16);
      }
    }
    const heroImg = snap.avatar === 0 ? A.hero_0 : A.hero_1;
    octx.drawImage(heroImg, 48, 0, 16, 16, 72, 92, 16, 16);
    if (snap.loadout_revealed >= 4) {
      drawText("PRESS A TO ENTER", 30, 120, 0);
    }
    return;
  }

  /* ---- SCENE_DUNGEON ---- */
  if (snap.run_outcome === 2) {
    drawBox(8, 14, 144, 116);
    drawText("QUEST CLEAR!", 42, 30, 0);
    drawText(`${QUEST_NAMES[snap.quest_type]} LV.${snap.quest_level}`, 34, 52, 0);
    drawText(`SCORE: ${snap.quest_progress}/${snap.quest_target}`, 42, 68, 0);
    drawText(`TURNS: ${snap.turn_count}`, 46, 84, 0);
    drawText("PRESS A -> GUILD", 30, 108, 0);
    return;
  }

  if (snap.run_outcome === 1) {
    drawBox(8, 14, 144, 116);
    drawText("GAME OVER", 52, 36, 0);
    const heroImg = snap.avatar === 0 ? A.hero_0 : A.hero_1;
    octx.drawImage(heroImg, 48, 0, 16, 16, 72, 58, 16, 16);
    drawText(`FLOOR B${snap.current_floor}F  T:${snap.turn_count}`, 26, 86, 0);
    drawText("PRESS A -> GUILD", 30, 108, 0);
    return;
  }

  if (snap.substate === SUB.PAUSE_MENU) {
    octx.drawImage(A.pause_bg, 0, 0);
    const py = [24, 48, 72, 96, 120][Math.min(4, snap.item_menu_action)];
    octx.drawImage(A.hand_cursor, 44, py);
    drawText(snap.bgm_muted ? "OFF" : "ON", 92, 76, 0);
    drawText(snap.auto_enabled ? "ON" : "OFF", 98, 100, 0);
    return;
  }

  if (snap.substate === SUB.PAUSE_STATUS) {
    renderStatsSheet(snap, "A/B: BACK TO DUNGEON");
    return;
  }

  if (snap.substate === SUB.PAUSE_MAP) {
    drawBox(4, 4, 152, 136);
    drawText(`FLOOR MAP  B${snap.current_floor}F`, 32, 12, 0);
    for (let r = 0; r < 8; r++) {
      for (let c = 0; c < 8; c++) {
        const rid = snap.floor_grid[r * 8 + c];
        if (rid === 0) continue;
        if ((snap.visited_rooms & (1 << (rid - 1))) === 0) continue;
        const rx = 24 + c * 14;
        const ry = 28 + r * 12;
        octx.fillStyle = rid === snap.active_room ? "rgb(0,0,0)" : "rgb(170,170,170)";
        octx.fillRect(rx, ry, 10, 8);
        const ex = snap.room_open_exits[rid - 1] || 0;
        octx.fillStyle = "rgb(85,85,85)";
        if (ex & 1) octx.fillRect(rx + 4, ry - 4, 2, 4);
        if (ex & 2) octx.fillRect(rx + 10, ry + 3, 4, 2);
        if (ex & 4) octx.fillRect(rx + 4, ry + 8, 2, 4);
        if (ex & 8) octx.fillRect(rx - 4, ry + 3, 4, 2);
      }
    }
    drawText("A/B: CLOSE", 48, 126, 0);
    return;
  }

  if (snap.substate === SUB.ITEM_MENU || snap.substate === SUB.ITEM_SLOT) {
    renderItemMenu(snap);
    return;
  }

  if (snap.substate === SUB.POPUP) {
    renderDungeonRoom(snap);
    drawBox(14, 40, 132, 60);
    if (snap.popup_kind === 1) {
      drawText(`FOUND ${snap.last_damage} GOLD!`, 28, 56, 0);
      drawText("PRESS A/B", 50, 78, 85);
    } else if (snap.popup_kind === 2) {
      const nm = A.strings.items[snap.pending_pickup_id] || `ITEM #${snap.pending_pickup_id}`;
      octx.drawImage(A.item_icons, snap.pending_pickup_id * 16, 0, 16, 16, 22, 54, 16, 16);
      drawText("GOT ITEM:", 44, 52, 0);
      drawText(nm, 44, 64, 0);
      drawText("PRESS A", 58, 82, 85);
    } else if (snap.popup_kind === 3) {
      drawText("STATS UPDATED!", 34, 52, 0);
      drawText(`HP ${snap.hp}/${snap.max_hp} LCK ${snap.lucky}`, 26, 66, 0);
      drawText("PRESS A/B", 50, 82, 85);
    } else {
      drawText("ORB SCAN COMPLETE", 26, 54, 0);
      drawText(`SIGNAL: ${snap.last_orb_scan_result}`, 46, 68, 0);
      drawText("PRESS A/B", 50, 82, 85);
    }
    return;
  }

  renderDungeonRoom(snap);
}

function renderStatsSheet(snap, footer) {
  const A = state.assets;
  drawBox(6, 6, 148, 132);
  drawText(decodeCharmapName(snap.name), 16, 16, 0);
  const heroImg = snap.avatar === 0 ? A.hero_0 : A.hero_1;
  octx.drawImage(heroImg, 48, 0, 16, 16, 124, 14, 16, 16);
  drawText(`HP  : ${snap.hp}/${snap.max_hp}`, 16, 38, 0);
  drawText(`ATK : ${snap.eff_attack} (+${snap.sword_bonus})`, 16, 52, 0);
  drawText(`DEF : ${snap.eff_defense} (+${snap.shield_bonus})`, 16, 66, 0);
  drawText(`LCK : ${snap.lucky}`, 16, 80, 0);
  drawText(`COND: ${snap.poison_turns > 0 ? "POISON" : "GOOD"}`, 16, 94, 0);
  drawText(footer, 16, 120, 85);
}

function renderItemMenu(snap) {
  const A = state.assets;
  drawBox(4, 4, 152, 136);
  drawText(`HP ${snap.hp}/${snap.max_hp}`, 12, 12, 0);
  if (snap.quest_type === 2) drawText(`G:${snap.quest_progress}`, 112, 12, 0);
  const acts = ["USE", "DROP", "CLOSE"];
  for (let i = 0; i < 3; i++) {
    const ax = 16 + i * 46;
    drawText(acts[i], ax + 8, 28, 0);
    if (snap.item_menu_action === i) {
      drawText(">", ax, 28, 0);
    }
  }
  for (let s = 0; s < 8; s++) {
    const r = Math.floor(s / 4);
    const c = s % 4;
    const sx = 16 + c * 34;
    const sy = 44 + r * 30;
    octx.strokeStyle = (snap.substate === SUB.ITEM_SLOT && snap.item_menu_cursor === s) ? "rgb(0,0,0)" : "rgb(170,170,170)";
    octx.lineWidth = (snap.substate === SUB.ITEM_SLOT && snap.item_menu_cursor === s) ? 2 : 1;
    octx.strokeRect(sx, sy, 24, 24);
    const iid = snap.inventory[s];
    if (iid > 0) {
      octx.drawImage(A.item_icons, iid * 16, 0, 16, 16, sx + 4, sy + 4, 16, 16);
    }
  }
  const selId = snap.inventory[snap.item_menu_cursor] || 0;
  const selName = selId > 0 ? (A.strings.items[selId] || `ITEM #${selId}`) : "(EMPTY)";
  drawText(selName, 16, 114, 0);
  drawText("A:OK  B:BACK", 16, 126, 85);
}

function renderDungeonRoom(snap) {
  const A = state.assets;
  const themeImg = A.themes[snap.theme_id & 3];
  const blink = (state.frame >> 4) & 1;

  // 1. 10x8 Room Metatiles (160x128)
  for (let r = 0; r < 8; r++) {
    for (let c = 0; c < 10; c++) {
      const idx = r * 10 + c;
      const dx = c * 16;
      const dy = r * 16;
      if (snap.dark_mask[idx]) {
        // Dark fog metatile (0x21 = 33)
        octx.drawImage(themeImg, 33 * 16, 0, 16, 16, dx, dy, 16, 16);
        continue;
      }
      const raw = snap.tiles[idx];
      if (raw & 0x80) {
        const ov = snap.overlay_items[idx];
        const id = (ov & 0x80) ? 0 : (ov & 0x7f);
        const grp = ITEM_ICON_GROUP[id] || 0;
        octx.drawImage(A.floor_overlays, grp * 16, 0, 16, 16, dx, dy, 16, 16);
      } else {
        const tid = Math.min(41, raw & 0x7f);
        octx.drawImage(themeImg, tid * 16, 0, 16, 16, dx, dy, 16, 16);
      }
    }
  }

  // 2. Active-Room Monsters (all 26 real DMG classes, 2-frame idle animation)
  for (const m of snap.mons) {
    const meta = A.monstersMeta[String(m.class_id)];
    if (!meta) continue;
    const cellIdx = m.row * 10 + m.col;
    if (snap.dark_mask[cellIdx]) {
      // Glowing eyes in darkness
      octx.fillStyle = "rgb(255,255,255)";
      octx.fillRect(m.col * 16 + 4, m.row * 16 + 6, 2, 2);
      octx.fillRect(m.col * 16 + 10, m.row * 16 + 6, 2, 2);
      continue;
    }
    const f = meta.frames[blink & 1];
    octx.drawImage(A.monsters, f.x, f.y, f.w, f.h, m.col * 16, m.row * 16, f.w, f.h);
  }

  // 3. Player Hero Sprite (Pentaro / Hinako, 4 facings)
  const heroImg = snap.avatar === 0 ? A.hero_0 : A.hero_1;
  const fIdx = snap.player_facing & 3;
  if (snap.active_buff !== 0x0a || blink === 0) {
    octx.drawImage(heroImg, fIdx * 16, 0, 16, 16, snap.player_col * 16, snap.player_row * 16, 16, 16);
  }

  // 4. Target / Aim Cursor Brackets
  if (snap.substate === SUB.TARGET_ADJ || snap.substate === SUB.AIM_CURSOR || snap.substate === SUB.ADJ_ITEM) {
    octx.strokeStyle = blink ? "rgb(0,0,0)" : "rgb(255,255,255)";
    octx.lineWidth = 2;
    const sz = (snap.substate === SUB.AIM_CURSOR && snap.pending_item_id === 0x0e) ? 32 : 16;
    octx.strokeRect(snap.cursor_col * 16 + 1, snap.cursor_row * 16 + 1, sz - 2, sz - 2);
  }

  // 5. Bottom 16px DMG HUD Bar (y=128..143)
  octx.fillStyle = "rgb(255,255,255)";
  octx.fillRect(0, 128, 160, 16);
  octx.fillStyle = "rgb(0,0,0)";
  octx.fillRect(0, 128, 160, 1);
  drawText(`HP${String(snap.hp).padStart(2, " ")}/${String(snap.max_hp).padStart(2, " ")}`, 2, 133, 0);
  const qLbl = ["", "M", "G", "O", "F"][snap.quest_type] || "Q";
  drawText(`${qLbl}:${snap.quest_progress}/${snap.quest_target}`, 52, 133, 0);
  if (snap.poison_turns > 0) drawText("PSN", 98, 133, 0);
  else if (snap.quest_complete) drawText("EXIT", 94, 133, 0);
  else if (snap.warning_flags & 2) drawText("!!", 104, 133, 0);
  else if (snap.warning_flags & 1) drawText("?", 108, 133, 0);
  drawText(`B${snap.current_floor}F`, 136, 133, 0);
}

/* Apply DMG 4-shade color palette LUT from offscreen grayscale -> visible canvas */
function blitPalettized() {
  const pal = PALETTES[state.paletteKey] || PALETTES.dmg;
  const imgData = octx.getImageData(0, 0, 160, 144);
  const d = imgData.data;
  for (let i = 0; i < d.length; i += 4) {
    const v = d[i];
    const shadeIdx = v >= 212 ? 0 : (v >= 128 ? 1 : (v >= 42 ? 2 : 3));
    const rgb = pal[shadeIdx];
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
  const sc = sceneNames[s.scene] || `SCENE ${s.scene}`;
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
 * 60 Hz Main Loop (Loadout Reveal + 15s AUTO Idle Timer + Rendering)
 * ------------------------------------------------------------------------- */
function tickFrame() {
  state.frame++;
  const s = state.snap;
  if (s) {
    // Advance starting-item reveal timer smoothly in SCENE_ITEM_LOADOUT
    if (s.scene === SCENE.ITEM_LOADOUT && s.loadout_revealed < 4) {
      state.wasm.wasm_step(INPUT.NONE);
      refreshSnapshot();
    }

    // Enhanced AUTO 15-second idle timer (900 frames @ 60 Hz)
    if (state.snap.auto_enabled) {
      if (state.idleFrames < IDLE_FRAMES_LIMIT) {
        state.idleFrames++;
      } else {
        state.aiActive = true;
        if (state.aiStepCooldown <= 0) {
          const prev = state.snap;
          const entropy = (Date.now() ^ (state.frame * 73)) >>> 0;
          const packed = state.wasm.wasm_ai_choose_and_step(entropy);
          const act = (packed >>> 24) & 0xff;
          refreshSnapshot();
          handleStepFeedback(prev, state.snap, act);
          saveSramToStorage();
          // Pace AI comfortably (~6 actions/sec) so gameplay is fun to watch
          state.aiStepCooldown = 10;
        } else {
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
 * Input Bindings (Keyboard + On-Screen Gamepad)
 * ------------------------------------------------------------------------- */
const KEY_MAP = {
  ArrowUp: INPUT.UP,    KeyW: INPUT.UP,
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
    sendPlayerInput(bits);
  }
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
  sound.muted = !sound.muted;
  muteBtn.textContent = sound.muted ? "SFX: OFF" : "SFX: ON";
});

resetSaveBtn.addEventListener("click", () => {
  if (!state.wasm) return;
  localStorage.removeItem(SRAM_STORAGE_KEY);
  state.wasm.wasm_erase_sram();
  refreshSnapshot();
  updateStatusUI();
  logEvent("SRAM save wiped.");
});

/* -------------------------------------------------------------------------
 * Bootstrap: Fetch WASM + Extracted Repo Assets
 * ------------------------------------------------------------------------- */
async function boot() {
  try {
    const [
      wasmRes,
      b2Res,
      b3Res,
      stringsRes,
      monMetaRes,
      title_bg,
      guild_bg,
      quest_map_bg,
      pause_bg,
      hand_cursor,
      floor_overlays,
      item_icons,
      hero_0,
      hero_1,
      monsters,
      theme0,
      theme1,
      theme2,
      theme3,
    ] = await Promise.all([
      fetch("dist/cave_noire.wasm"),
      fetch("dist/assets/bank2.bin"),
      fetch("dist/assets/bank3.bin"),
      fetch("dist/assets/strings.json"),
      fetch("dist/assets/monsters.json"),
      loadImage("dist/assets/title_bg.png"),
      loadImage("dist/assets/guild_bg.png"),
      loadImage("dist/assets/quest_map_bg.png"),
      loadImage("dist/assets/pause_bg.png"),
      loadImage("dist/assets/hand_cursor.png"),
      loadImage("dist/assets/floor_overlays.png"),
      loadImage("dist/assets/item_icons.png"),
      loadImage("dist/assets/hero_0.png"),
      loadImage("dist/assets/hero_1.png"),
      loadImage("dist/assets/monsters.png"),
      loadImage("dist/assets/theme_0.png"),
      loadImage("dist/assets/theme_1.png"),
      loadImage("dist/assets/theme_2.png"),
      loadImage("dist/assets/theme_3.png"),
    ]);

    if (!wasmRes.ok) throw new Error("dist/cave_noire.wasm not found — run `python webgame/build.py`.");

    state.assets = {
      strings: await stringsRes.json(),
      monstersMeta: await monMetaRes.json(),
      title_bg,
      guild_bg,
      quest_map_bg,
      pause_bg,
      hand_cursor,
      floor_overlays,
      item_icons,
      hero_0,
      hero_1,
      monsters,
      themes: [theme0, theme1, theme2, theme3],
    };
    sound.loadVictoryWav("dist/assets/victory_voice.wav");

    const { instance } = await WebAssembly.instantiate(await wasmRes.arrayBuffer(), {});
    state.wasm = instance.exports;
    state.memU8 = new Uint8Array(state.wasm.memory.buffer);
    state.snapPtr = state.wasm.wasm_get_snapshot_ptr();
    state.sramPtr = state.wasm.wasm_get_sram_ptr();

    const snapSize = state.wasm.wasm_get_snapshot_size();
    if (snapSize !== 542) {
      throw new Error(`Unexpected WasmSnapshot size: ${snapSize} (expected 542)`);
    }

    const b2 = new Uint8Array(await b2Res.arrayBuffer());
    const b3 = new Uint8Array(await b3Res.arrayBuffer());
    state.memU8.set(b2, state.wasm.wasm_get_bank2_ptr());
    state.memU8.set(b3, state.wasm.wasm_get_bank3_ptr());
    loadSramFromStorage();

    const seed = ((Date.now() & 0xffff) || 0x1991) >>> 0;
    const rc = state.wasm.wasm_init(seed);
    if (rc !== 0) {
      throw new Error(`wasm_init failed with CnStatus=${rc}`);
    }

    refreshSnapshot();
    updateStatusUI();
    logEvent("Cave Noire Enhanced WASM ready. Press Enter to start!");

    // Expose inspection hook for automated browser testing
    window.__CAVE_NOIRE__ = {
      getSnapshot: () => state.snap,
      getState: () => ({ idleFrames: state.idleFrames, aiActive: state.aiActive, frame: state.frame }),
      sendInput: (bits) => sendPlayerInput(bits),
      fastForwardIdle: (frames) => { state.idleFrames = frames; },
    };

    requestAnimationFrame(tickFrame);
  } catch (err) {
    console.error(err);
    statusStrip.textContent = `ERROR: ${err.message}`;
  }
}

boot();
