// ti84/tools/render_packet.mjs — Composes ALL TI-84 96x64 1bpp scenes & atlases
// from ti84/assets/*.png using osphoto (warm session) and outputs the full visual
// review packet into ti84/packet/ plus raw 96x64 1bpp scene bitmaps into ti84/build/scenes/.
//
// Run via:
//   osphoto run ti84/tools/render_packet.mjs --session ti84 --json

import fs from "node:fs";
import path from "node:path";
import { FONT_4X5, FONT_3X5 } from "./art_screens.mjs";
import { ITEMS, MONSTERS } from "./art_sprites.mjs";
import { TILE_NAMES } from "./art_tiles.mjs";

const TI84_ROOT = "E:/decomp/cave-noire-decomp/ti84";
const ASSETS_DIR = path.join(TI84_ROOT, "assets");
const PACKET_DIR = path.join(TI84_ROOT, "design");
const RAW_SCENES_DIR = path.join(TI84_ROOT, "build", "scenes");

// Authentic reflective TI-84 Plus / SE monochrome LCD palette
const LCD_BG = [168, 184, 152]; // classic sage-silver reflective LCD
const LCD_FG = [22, 30, 20];    // crisp dark LCD ink
const SHEET_BG = [22, 26, 30];
const PANEL_BORDER = [104, 122, 98];
const TEXT_LIGHT = [228, 240, 220];
const TEXT_MUTED = [160, 178, 154];

// ============================================================================
// 1-BIT 96x64 FRAMEBUFFER PRIMITIVES (EXACT TI-84 T6A04 LCD PIXELS)
// ============================================================================
class Frame96x64 {
  constructor(w = 96, h = 64) {
    this.w = w;
    this.h = h;
    this.px = new Uint8Array(w * h); // 0 = light LCD bg, 1 = dark LCD ink
  }
  set(x, y, v = 1) {
    if (x >= 0 && x < this.w && y >= 0 && y < this.h) this.px[y * this.w + x] = v ? 1 : 0;
  }
  get(x, y) {
    if (x >= 0 && x < this.w && y >= 0 && y < this.h) return this.px[y * this.w + x];
    return 0;
  }
  fillRect(x, y, w, h, v = 1) {
    for (let yy = y; yy < y + h; yy++) for (let xx = x; xx < x + w; xx++) this.set(xx, yy, v);
  }
  strokeRect(x, y, w, h, v = 1) {
    for (let xx = x; xx < x + w; xx++) { this.set(xx, y, v); this.set(xx, y + h - 1, v); }
    for (let yy = y; yy < y + h; yy++) { this.set(x, yy, v); this.set(x + w - 1, yy, v); }
  }
  hline(x, y, len, v = 1) { for (let i = 0; i < len; i++) this.set(x + i, y, v); }
  vline(x, y, len, v = 1) { for (let i = 0; i < len; i++) this.set(x, y + i, v); }

  // Rounded-corner box (classic Cave Noire RPG frame!)
  drawBox(x, y, w, h, fill = 0) {
    this.fillRect(x + 1, y + 1, w - 2, h - 2, fill);
    this.hline(x + 1, y, w - 2, 1);
    this.hline(x + 1, y + h - 1, w - 2, 1);
    this.vline(x, y + 1, h - 2, 1);
    this.vline(x + w - 1, y + 1, h - 2, 1);
  }

  // Ornate double-border menu frame (for Item Menu, Pause Menu, Char Sheet)
  drawMenuFrame() {
    this.strokeRect(0, 0, this.w, this.h, 1);
    this.strokeRect(2, 2, this.w - 4, this.h - 4, 1);
    // Decorative corner studs
    for (const [cx, cy] of [[1, 1], [this.w - 2, 1], [1, this.h - 2], [this.w - 2, this.h - 2]]) {
      this.set(cx, cy, 1);
    }
    // Subtle bead ticks along outer channel
    for (let x = 6; x < this.w - 6; x += 6) {
      this.set(x, 1, 1);
      this.set(x, this.h - 2, 1);
    }
    for (let y = 6; y < this.h - 6; y += 6) {
      this.set(1, y, 1);
      this.set(this.w - 2, y, 1);
    }
  }

  blitSprite(spr, dx, dy, { sx = 0, sy = 0, sw = spr.w, sh = spr.h, mode = "copy" } = {}) {
    for (let y = 0; y < sh; y++) {
      for (let x = 0; x < sw; x++) {
        const bit = spr.get(sx + x, sy + y);
        if (mode === "copy") {
          this.set(dx + x, dy + y, bit);
        } else if (mode === "or") {
          if (bit) this.set(dx + x, dy + y, 1);
        } else if (mode === "invert") {
          this.set(dx + x, dy + y, bit ? 0 : 1);
        }
      }
    }
  }

  // Draw crisp 4x5 text (4px standard, 5px for M/W so M NEVER reads as H!)
  drawText4x5(text, x, y, ink = 1) {
    let cx = x;
    for (const rawCh of text.toUpperCase()) {
      const gl = FONT_4X5[rawCh] || FONT_4X5[" "];
      const gw = gl[0].length;
      for (let r = 0; r < 5; r++) {
        for (let c = 0; c < gw; c++) {
          if (gl[r][c] === "#") this.set(cx + c, y + r, ink);
        }
      }
      cx += gw + 1;
    }
    return cx - x;
  }

  measure4x5(text) {
    let w = 0;
    const s = text.toUpperCase();
    for (let i = 0; i < s.length; i++) {
      const gl = FONT_4X5[s[i]] || FONT_4X5[" "];
      w += gl[0].length + (i + 1 < s.length ? 1 : 0);
    }
    return w;
  }

  drawText4x5Centered(text, y, ink = 1, boxX = 0, boxW = this.w) {
    const tw = this.measure4x5(text);
    const x = boxX + Math.floor((boxW - tw) / 2);
    this.drawText4x5(text, x, y, ink);
  }

  // Draw crisp 3x5 compact/micro text (variable width: 1-5px + 1px gap)
  measure3x5(text) {
    let w = 0;
    const s = text.toUpperCase();
    for (let i = 0; i < s.length; i++) {
      const gl = FONT_3X5[s[i]] || FONT_3X5[" "];
      w += gl[0].length + (i + 1 < s.length ? 1 : 0);
    }
    return w;
  }

  drawText3x5(text, x, y, ink = 1) {
    let cx = x;
    for (const rawCh of text.toUpperCase()) {
      const gl = FONT_3X5[rawCh] || FONT_3X5[" "];
      const gw = gl[0].length;
      for (let r = 0; r < 5; r++) {
        for (let c = 0; c < gw; c++) {
          if (gl[r][c] === "#") this.set(cx + c, y + r, ink);
        }
      }
      cx += gw + 1;
    }
    return cx - x;
  }

  drawText3x5Centered(text, y, ink = 1, boxX = 0, boxW = this.w) {
    const tw = this.measure3x5(text);
    const x = boxX + Math.floor((boxW - tw) / 2);
    this.drawText3x5(text, x, y, ink);
  }

  toLcdImage(Image, Resampling, scale = 4) {
    const im = Image.new("RGB", [this.w, this.h], LCD_BG);
    for (let y = 0; y < this.h; y++) {
      for (let x = 0; x < this.w; x++) {
        if (this.px[y * this.w + x]) im.putpixel([x, y], LCD_FG);
      }
    }
    return scale > 1 ? im.resize([this.w * scale, this.h * scale], Resampling.NEAREST) : im;
  }

  async save1BitPng(Image, outPath) {
    const im = Image.new("L", [this.w, this.h], 255);
    for (let y = 0; y < this.h; y++) {
      for (let x = 0; x < this.w; x++) {
        if (this.px[y * this.w + x]) im.putpixel([x, y], 0);
      }
    }
    fs.mkdirSync(path.dirname(outPath), { recursive: true });
    await im.convert("1").save(outPath);
  }
}

async function load1Bit(Image, relPath) {
  const full = path.join(ASSETS_DIR, relPath);
  const im = (await Image.open(full)).convert("L");
  const [w, h] = im.size;
  const fr = new Frame96x64(w, h);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const v = im.getpixel([x, y]);
      fr.set(x, y, v < 128 ? 1 : 0);
    }
  }
  return fr;
}

// ============================================================================
// SCENE COMPOSERS (ALL AUTHENTIC 96x64 1-BIT TI-84 FRAMES)
// ============================================================================
function composeTitleScreen(A, { enhanced = false } = {}) {
  const f = new Frame96x64();
  if (enhanced) {
    f.blitSprite(A.titleBanner, 2, 1);
    // Crisp inverted ENHANCED pill badge
    f.fillRect(24, 29, 48, 7, 1);
    f.drawText4x5Centered("ENHANCED", 30, 0);
    f.drawText4x5Centered("PUSH 2ND", 39, 1);
    f.drawText3x5Centered("C KONAMI 1991", 49, 1);
    f.drawText3x5Centered("GH SPOTCO@CAVE-NOIRE", 57, 1);
  } else {
    f.blitSprite(A.titleBanner, 2, 3);
    f.drawText4x5Centered("PUSH 2ND", 34, 1);
    f.drawText3x5Centered("C KONAMI 1991", 45, 1);
    f.drawText3x5Centered("GH SPOTCO@CAVE-NOIRE", 55, 1);
  }
  return f;
}

function composeCharSelectNameEntry(A) {
  const f = new Frame96x64();
  // Top hero selector: Pentaro (M) selected box + Hinako (F) box
  f.drawBox(16, 2, 20, 20, 0);
  f.strokeRect(15, 1, 22, 22, 1); // double-selected highlight on Pentaro
  f.blitSprite(A.heroes16, 18, 4, { sx: 32, sy: 0, sw: 16, sh: 16 });
  f.drawBox(60, 2, 20, 20, 0);
  f.blitSprite(A.heroes16, 62, 4, { sx: 48, sy: 0, sw: 16, sh: 16 });
  // Labels M / F beside portraits
  f.drawText3x5("M", 9, 9, 1);
  f.drawText3x5("F", 83, 9, 1);
  // Hand cursor pointing at Pentaro
  f.blitSprite(A.ui.hand_cursor, 40, 8, { mode: "or" });

  // Active name entry slots (exact aligned underline under every character of PENTARO!)
  const nameStr = "PENTARO";
  const nameX = Math.floor((96 - f.measure4x5(nameStr)) / 2);
  f.drawText4x5(nameStr, nameX, 25, 1);
  let ux = nameX;
  for (const ch of nameStr) {
    const gw = (FONT_4X5[ch] || FONT_4X5[" "])[0].length;
    f.hline(ux, 31, gw, 1);
    ux += gw + 1;
  }

  // Crisp compact alphabet grid (3 rows x 10 cols) + END
  const rows = [
    "ABCDEFGHIJ",
    "KLMNOPQRST",
    "UVWXYZ.!  ",
  ];
  rows.forEach((row, ri) => {
    for (let ci = 0; ci < row.length; ci++) {
      if (row[ci] !== " ") f.drawText4x5(row[ci], 8 + ci * 8, 35 + ri * 9, 1);
    }
  });
  // END pill at bottom right (clean separation from '!')
  f.fillRect(72, 52, 18, 7, 1);
  f.drawText3x5Centered("END", 53, 0, 72, 18);
  return f;
}

function composeGuildScreen(A) {
  const f = new Frame96x64();
  // Clean light stone background with subtle uniform mortar hints (no stray ticks!)
  for (let y = 8; y < 44; y += 12) {
    for (let x = 2; x < 94; x += 12) {
      f.hline(x, y, 3, 1);
    }
  }
  // Clear right zone for Guildmaster portrait with crisp white silhouette backing
  f.fillRect(55, 6, 40, 40, 0);
  f.blitSprite(A.guildMaster, 57, 10, { mode: "copy" });

  // Left crisp white Menu Box (Quest / Config / Auto)
  f.fillRect(3, 3, 50, 39, 0);
  f.drawBox(3, 3, 50, 39, 0);
  f.blitSprite(A.ui.hand_cursor, 6, 8, { mode: "or" });
  f.drawText4x5("QUEST", 16, 9, 1);
  f.drawText4x5("CONFIG", 16, 19, 1);
  f.drawText4x5("AUTO", 16, 29, 1);

  // Bottom wooden Guild Counter + "GUILD" plaque (y=46..63)
  f.fillRect(0, 46, 96, 18, 0);
  f.hline(0, 46, 96, 1);
  f.hline(0, 48, 96, 1);
  // Vertical counter paneling slats
  for (let x = 3; x < 96; x += 6) {
    f.vline(x, 49, 15, 1);
    f.vline(x + 1, 49, 15, 1);
  }
  // Centered crisp "GUILD" plaque
  f.fillRect(24, 50, 48, 12, 0);
  f.strokeRect(24, 50, 48, 12, 1);
  f.set(26, 52, 1); f.set(69, 52, 1); f.set(26, 59, 1); f.set(69, 59, 1);
  f.drawText4x5Centered("GUILD", 53, 1);
  return f;
}

function composeQuestMap(A, { selected = 0 } = {}) {
  const f = new Frame96x64();
  f.blitSprite(A.questMap, 0, 0);
  // Crisp corner-bracket selection cursor around active dungeon (generous whitespace!)
  const boxes = [
    [9,  28, 20, 17], // Q1 Monster (SW)
    [7,  10, 19, 16], // Q2 Gold (NW)
    [70,  9, 17, 17], // Q3 Orb (NE)
    [66, 27, 22, 17], // Q4 Fairy (SE)
  ];
  const [bx, by, bw, bh] = boxes[selected];
  const L = 4;
  f.hline(bx, by, L, 1); f.vline(bx, by, L, 1);
  f.hline(bx + bw - L, by, L, 1); f.vline(bx + bw - 1, by, L, 1);
  f.hline(bx, by + bh - 1, L, 1); f.vline(bx, by + bh - L, L, 1);
  f.hline(bx + bw - L, by + bh - 1, L, 1); f.vline(bx + bw - 1, by + bh - L, L, 1);

  // Clean bottom Quest & Level selector HUD bar (y=51..63) — full spelling Q1:MONSTER!
  f.fillRect(0, 51, 96, 13, 0);
  f.hline(0, 51, 96, 1);
  f.drawText4x5(">Q1:MONSTER", 2, 55, 1);
  f.drawText4x5("LV1/3", 70, 55, 1);
  return f;
}

function composeQuestConfirm(A) {
  const f = new Frame96x64();
  // Crisp rolled parchment scroll frame (no stray bottom-left tick!)
  f.drawBox(2, 4, 12, 56, 0);
  f.vline(5, 6, 52, 1);
  f.vline(10, 6, 52, 1);
  // Right scroll roll (x=84..93)
  f.drawBox(84, 7, 10, 50, 0);
  f.vline(89, 9, 46, 1);
  // Center parchment sheet (x=13..84, y=8..56)
  f.fillRect(14, 9, 70, 46, 0);
  f.hline(14, 8, 70, 1);
  f.hline(14, 55, 70, 1);
  // Subtle parchment notch accents (top only — clean bottom edge between OK and NO!)
  f.vline(24, 9, 2, 1); f.vline(66, 9, 2, 1);

  // Quest text content — cleanly centered inside scroll!
  f.drawText4x5Centered("QUEST 1 LV1", 14, 1, 14, 70);
  f.hline(18, 21, 61, 1);
  f.drawText4x5Centered("SLAY 5", 26, 1, 14, 70);
  f.drawText4x5Centered("MONSTERS.", 34, 1, 14, 70);

  // OK / NO selection with hand cursor
  f.blitSprite(A.ui.hand_cursor, 23, 44, { mode: "or" });
  f.drawText4x5("OK", 33, 45, 1);
  f.drawText4x5("NO", 56, 45, 1);
  return f;
}

function composeBlessingTreeLoadout(A, { hero = "pentaro", itemIds = [1, 3, 18, 19], selectedIdx = 0 } = {}) {
  const f = new Frame96x64();
  f.drawMenuFrame();
  // Iconic Blessing Tree centered at top (x=28, y=3..26)
  f.blitSprite(A.blessingTree, 28, 3, { mode: "or" });
  // Subtle grass tufts ONLY in upper sky margins (zero collision with bottom text!)
  for (const [gx, gy] of [[10, 10], [16, 19], [76, 10], [80, 19]]) {
    f.set(gx, gy, 1); f.set(gx + 2, gy - 1, 1); f.set(gx + 4, gy, 1);
  }
  // 4 Item Boxes across middle (y=29..42, 14x14 each, centered!)
  const boxStarts = [13, 31, 49, 67];
  boxStarts.forEach((bx, i) => {
    f.drawBox(bx, 29, 14, 14, 0);
    if (i === selectedIdx) {
      f.strokeRect(bx - 1, 28, 16, 16, 1);
    }
    const iid = itemIds[i];
    f.blitSprite(A.items, bx + 3, 32, { sx: iid * 8, sy: 0, sw: 8, sh: 8 });
  });
  // Standing Hero (16x16) below center (x=40, y=45..60)
  const hSx = hero === "pentaro" ? 0 : 16;
  f.blitSprite(A.heroes16, 40, 45, { sx: hSx, sy: 0, sw: 16, sh: 16, mode: "or" });
  // Selected item name on left, prompt on right (plenty of clean whitespace!)
  const itemName = ITEMS[itemIds[selectedIdx]].name.toUpperCase();
  f.drawText3x5(itemName, 6, 52, 1);
  f.drawText3x5("2ND:GO", 64, 52, 1);
  return f;
}

// Helper: Draw 16x64 right-hand Dungeon HUD (x=80..95)
function drawDungeonHud(f, A, { floor = "B1F", hp = 10, maxHp = 10, questIcon = "mini_skull", prog = "2/5", status = null, atk = 5, def = 4, hasKey = false }) {
  f.fillRect(80, 0, 16, 64, 0);
  f.vline(80, 0, 64, 1);

  // 1. Inverted Floor pill (B1F) at y=1..7
  f.fillRect(82, 1, 13, 7, 1);
  f.drawText3x5Centered(floor, 2, 0, 82, 13);

  // 2. HP block (y=11..23): Heart icon + current HP, plus proportional HP bar!
  f.blitSprite(A.ui.mini_heart, 82, 11, { mode: "or" });
  f.drawText3x5(String(hp).padStart(2, " "), 88, 11, 1);
  // Crisp HP progress bar (x=82..94, y=18..21)
  f.strokeRect(82, 18, 13, 4, 1);
  const fillW = Math.max(0, Math.min(11, Math.round((hp / Math.max(1, maxHp)) * 11)));
  if (fillW > 0) f.fillRect(83, 19, fillW, 2, 1);

  // 3. Quest progress block (y=25..37): Quest icon + strict 1px gap + count + target
  f.blitSprite(A.ui[questIcon], 82, 26, { mode: "or" });
  const [cur, tgt] = prog.split("/");
  const curW = f.measure3x5(cur);
  f.drawText3x5(cur, Math.max(88, 95 - curW), 26, 1);
  f.drawText3x5("/" + tgt, 84, 33, 1);

  // 4. Divider
  f.hline(82, 40, 13, 1);

  // 5. Status badge OR ATK/DEF stats (y=43..54)
  if (status) {
    f.fillRect(81, 43, 15, 7, 1);
    f.drawText3x5Centered(status, 44, 0, 81, 15);
  } else {
    f.drawText3x5("A" + atk, 83, 43, 1);
    f.drawText3x5("D" + def, 83, 50, 1);
  }

  // 6. Bottom indicator: Key icon or LV
  if (hasKey) {
    f.blitSprite(A.ui.mini_key, 83, 56, { mode: "or" });
    f.drawText3x5("1", 90, 56, 1);
  } else if (status) {
    f.drawText3x5("A" + atk, 83, 56, 1);
  } else {
    f.drawText3x5("LV1", 83, 57, 1);
  }
}

function composeDungeonScene(A, { themeKey, roomGrid, entities = [], hud }) {
  const f = new Frame96x64();
  const tiles = A.themes[themeKey];
  // Blit 10x8 room tiles (80x64)
  for (let r = 0; r < 8; r++) {
    for (let c = 0; c < 10; c++) {
      const tid = roomGrid[r][c];
      f.blitSprite(tiles, c * 8, r * 8, { sx: tid * 8, sy: 0, sw: 8, sh: 8 });
    }
  }
  // Blit entities (items, monsters, hero, fog eyes)
  for (const ent of entities) {
    if (ent.kind === "hero") {
      const row = ent.who === "hinako" ? 1 : 0;
      const col = ent.pose; // 0..3 dirs, 4..7 cloak, 8 death, 9 rise
      f.blitSprite(A.heroes8, ent.c * 8, ent.r * 8, { sx: col * 8, sy: row * 8, sw: 8, sh: 8 });
    } else if (ent.kind === "monster") {
      const mon = A.monsters[ent.cid];
      const fw = mon.w / 2;
      const fh = mon.h;
      const frameIdx = ent.frame || 0;
      f.blitSprite(mon, ent.c * 8, ent.r * 8, { sx: frameIdx * fw, sy: 0, sw: fw, sh: fh });
    } else if (ent.kind === "item") {
      f.blitSprite(A.items, ent.c * 8, ent.r * 8, { sx: ent.id * 8, sy: 0, sw: 8, sh: 8 });
    } else if (ent.kind === "fog_eyes") {
      f.blitSprite(A.ui.fog_eyes, ent.c * 8, ent.r * 8);
    }
  }
  drawDungeonHud(f, A, hud);
  return f;
}

function composeItemMenu(A) {
  const f = new Frame96x64();
  f.drawMenuFrame();
  // Top stats row (y=5): HP 10/12  G:42
  f.drawText3x5("HP 10/12", 6, 5, 1);
  f.drawText3x5("G:42", 72, 5, 1);
  f.hline(4, 12, 88, 1);
  // Action row (y=14): >USE  TOSS  END
  f.drawText4x5(">USE", 6, 14, 1);
  f.drawText4x5("TOSS", 36, 14, 1);
  f.drawText4x5("END", 70, 14, 1);

  // 4x2 Inventory Grid (8 crisp 12x12 boxes with 8x8 icons!)
  const inv = [1, 3, 18, 19, 2, 10, 12, 24];
  const sel = 0;
  for (let i = 0; i < 8; i++) {
    const r = Math.floor(i / 4), c = i % 4;
    const bx = 9 + c * 20;
    const by = 22 + r * 14;
    f.drawBox(bx, by, 14, 12, 0);
    if (i === sel) f.strokeRect(bx - 1, by - 1, 16, 14, 1);
    const iid = inv[i];
    f.blitSprite(A.items, bx + 3, by + 2, { sx: iid * 8, sy: 0, sw: 8, sh: 8 });
  }
  // Bottom Selected Item Name Box (y=51..60)
  f.drawBox(8, 51, 80, 9, 0);
  f.drawText4x5Centered("HEAL POTION", 53, 1);
  return f;
}

function composePauseMenu(A) {
  const f = new Frame96x64();
  f.drawMenuFrame();
  // Ornate hanging medieval chains on left & right (matching pause_bg.webp!)
  f.blitSprite(A.pauseChain, 6, 6, { mode: "or" });
  f.blitSprite(A.pauseChain, 80, 6, { mode: "or" });

  // 5 Pause Menu Items (MAP, STATS, BGM, AUTO, QUIT)
  const items = [
    ["MAP", ""],
    ["STATS", ""],
    ["BGM", "ON"],
    ["AUTO", "OFF"],
    ["QUIT", ""],
  ];
  const sel = 0;
  items.forEach(([lbl, val], i) => {
    const y = 9 + i * 10;
    if (i === sel) f.blitSprite(A.ui.hand_cursor, 20, y - 1, { mode: "or" });
    f.drawText4x5(lbl, 30, y, 1);
    if (val) f.drawText3x5(val, 62, y, 1);
  });
  return f;
}

function composeCharSheet(A, { hero = "pentaro" } = {}) {
  const f = new Frame96x64();
  f.drawMenuFrame();
  // Top-left Name & HP boxes; Top-right Portrait box
  f.hline(3, 16, 64, 1);
  f.hline(3, 29, 90, 1);
  f.vline(67, 3, 26, 1);
  f.drawText4x5(hero === "pentaro" ? "PENTARO" : "HINAKO", 8, 7, 1);
  f.drawText4x5("HP 10/12", 8, 20, 1);
  const pSx = hero === "pentaro" ? 32 : 48;
  f.blitSprite(A.heroes16, 72, 8, { sx: pSx, sy: 0, sw: 16, sh: 16 });

  // Bottom 2x2 Stats Grid: ATK / LUCK / DEF / BODY
  f.vline(48, 29, 32, 1);
  f.hline(3, 45, 90, 1);
  f.drawText4x5("ATK  7", 7, 35, 1);
  f.drawText4x5("LUCK 5", 52, 35, 1);
  f.drawText4x5("DEF  6", 7, 51, 1);
  f.drawText4x5("BODY OK", 52, 51, 1);
  return f;
}

function composeFloorMap(A) {
  const f = new Frame96x64();
  f.drawMenuFrame();
  // Header pill: FLOOR MAP B3F (clean 4x5 spacing so B3 never fuses!)
  f.fillRect(5, 4, 86, 7, 1);
  f.drawText3x5("FLOOR MAP", 9, 5, 0);
  f.drawText4x5("B3F", 72, 5, 0);

  // 5x3 explored room network shifted cleanly UP so ZERO collision with bottom legend!
  const rooms = [
    { gx: 1, gy: 0, ex: [0, 1, 1, 0], tag: "S" }, // stairs room
    { gx: 2, gy: 0, ex: [0, 1, 1, 1] },
    { gx: 3, gy: 0, ex: [0, 0, 1, 1] },
    { gx: 1, gy: 1, ex: [1, 1, 0, 0] },
    { gx: 2, gy: 1, ex: [1, 1, 1, 1], cur: true }, // current player room!
    { gx: 3, gy: 1, ex: [1, 0, 1, 1] },
    { gx: 2, gy: 2, ex: [1, 0, 0, 0], tag: "E" }, // exit room
    { gx: 3, gy: 2, ex: [1, 0, 0, 0] },
  ];
  const ox = 16, oy = 14, step = 13;
  for (const rm of rooms) {
    const rx = ox + rm.gx * step;
    const ry = oy + rm.gy * step;
    f.strokeRect(rx, ry, 10, 10, 1);
    const [N, E, S, W] = rm.ex;
    if (N) { f.fillRect(rx + 4, ry - 3, 2, 4, 0); f.vline(rx + 3, ry - 3, 3, 1); f.vline(rx + 6, ry - 3, 3, 1); }
    if (S) { f.fillRect(rx + 4, ry + 9, 2, 4, 0); f.vline(rx + 3, ry + 10, 3, 1); f.vline(rx + 6, ry + 10, 3, 1); }
    if (E) { f.fillRect(rx + 9, ry + 4, 4, 2, 0); f.hline(rx + 10, ry + 3, 3, 1); f.hline(rx + 10, ry + 6, 3, 1); }
    if (W) { f.fillRect(rx - 3, ry + 4, 4, 2, 0); f.hline(rx - 3, ry + 3, 3, 1); f.hline(rx - 3, ry + 6, 3, 1); }
    if (rm.cur) {
      f.fillRect(rx + 3, ry + 3, 4, 4, 1); // blinking current room square!
    } else if (rm.tag) {
      f.drawText3x5(rm.tag, rx + 3, ry + 3, 1);
    }
  }
  // Clean legend at bottom with 4px gap below bottom rooms!
  f.drawText3x5Centered("S:STAIR  E:EXIT", 54, 1);
  return f;
}

function composeItemPickup(A) {
  const f = new Frame96x64();
  f.drawMenuFrame();
  // Top item name plaque (matching pickup_item_bg.webp!)
  f.drawBox(10, 9, 76, 16, 0);
  f.blitSprite(A.items, 15, 13, { sx: 20 * 8, sy: 0, sw: 8, sh: 8 }); // Flame Sword!
  f.drawText4x5("FLAME SWD", 27, 15, 1);

  // "FOUND!" text + bouncing hero & shadow!
  f.drawText4x5("FOUND!", 44, 34, 1);
  f.blitSprite(A.heroes8, 22, 33, { sx: 3 * 8, sy: 0, sw: 8, sh: 8 }); // Pentaro down
  f.fillRect(23, 43, 6, 2, 1); // ground shadow ellipse
  f.drawText3x5Centered("ATK +2 EQUIPPED", 51, 1);
  return f;
}

function composeQuestClear(A) {
  const f = new Frame96x64();
  f.fillRect(4, 2, 88, 9, 1);
  f.drawText4x5Centered("QUEST CLEAR!", 4, 0);
  f.drawText3x5Centered("SLEW 5 MONSTERS! GRATS.", 14, 1);
  // Trophy box with caught monster & weight/size!
  f.drawBox(8, 22, 80, 22, 0);
  const drake = A.monsters[12]; // Bl.Drake 16x16!
  f.blitSprite(drake, 13, 25, { sx: 0, sy: 0, sw: 16, sh: 16 });
  f.drawText4x5("BL.DRAKE", 34, 26, 1);
  f.drawText3x5("142 KG  3.8 M", 34, 35, 1);
  // Celebratory hero with clean 3px vertical gap above PRESS 2ND!
  f.blitSprite(A.heroes8, 44, 46, { sx: 9 * 8, sy: 0, sw: 8, sh: 8 });
  f.drawText3x5Centered("PRESS 2ND", 57, 1);
  return f;
}

function composeCertificate(A) {
  const f = new Frame96x64();
  // Text box on top-left + Guild Girl portrait on right + bottom Next/End counter!
  f.drawBox(4, 4, 58, 36, 0);
  f.drawText4x5("PENTARO", 9, 9, 1);
  f.drawText3x5("HAS CLEARED", 9, 18, 1);
  f.drawText4x5("LEVEL 3!", 9, 27, 1);
  f.blitSprite(A.certGirl, 66, 15, { mode: "or" });
  // Bottom counter
  f.hline(0, 44, 96, 1);
  for (let x = 2; x < 96; x += 6) f.vline(x, 45, 19, 1);
  f.fillRect(10, 48, 76, 13, 0);
  f.strokeRect(10, 48, 76, 13, 1);
  f.blitSprite(A.ui.hand_cursor, 15, 51, { mode: "or" });
  f.drawText4x5("NEXT", 25, 52, 1);
  f.drawText4x5("END", 58, 52, 1);
  return f;
}

function composeShrine(A) {
  const f = new Frame96x64();
  // Starry side wallpaper pattern (light 1px stars!)
  for (let y = 4; y < 40; y += 8) {
    for (const x of [6, 16, 78, 88]) {
      f.set(x, y, 1); f.set(x - 1, y, 1); f.set(x + 1, y, 1); f.set(x, y - 1, 1); f.set(x, y + 1, 1);
    }
  }
  // Center Shrine Crest frame + Medal
  f.drawBox(28, 3, 40, 38, 0);
  f.blitSprite(A.shrineCrest, 36, 7, { mode: "or" });
  // Bottom Next / End prompt box
  f.drawBox(6, 45, 84, 16, 0);
  f.blitSprite(A.ui.hand_cursor, 14, 49, { mode: "or" });
  f.drawText4x5("NEXT", 24, 50, 1);
  f.drawText4x5("END", 58, 50, 1);
  return f;
}

function composeGuildStats(A) {
  const f = new Frame96x64();
  f.drawMenuFrame();
  f.fillRect(5, 5, 86, 7, 1);
  f.drawText3x5Centered("< ALL RESULT >", 6, 0);
  // Table header: LV | Q1 | Q2 | Q3 | Q4
  f.drawText3x5("LV", 6, 15, 1);
  f.drawText3x5("Q1", 24, 15, 1);
  f.drawText3x5("Q2", 42, 15, 1);
  f.drawText3x5("Q3", 60, 15, 1);
  f.drawText3x5("Q4", 78, 15, 1);
  f.hline(5, 22, 86, 1);
  f.vline(20, 14, 44, 1);
  const rows = [
    ["1", "3/3", "2/2", "1/1", "1/1"],
    ["2", "4/4", "4/4", "2/2", "2/2"],
    ["3", "5/5", "3/6", "0/3", "1/3"],
    ["4", "2/7", "---", "---", "---"],
    ["M", "---", "---", "---", "---"],
  ];
  rows.forEach((vals, ri) => {
    const y = 25 + ri * 7;
    f.drawText3x5(vals[0], 9, y, 1);
    for (let ci = 1; ci <= 4; ci++) {
      f.drawText3x5(vals[ci], 23 + (ci - 1) * 18, y, 1);
    }
  });
  return f;
}

function composeGameOver(A) {
  const f = new Frame96x64();
  f.drawText4x5Centered("DIED !!", 5, 1);
  f.drawText3x5Centered("GO ON! TRY AGAIN!!", 14, 1);
  // Iconic striped orb center
  f.blitSprite(A.gameOverOrb, 39, 23, { mode: "or" });
  // Horizon dashes & standing hero silhouette
  for (let x = 6; x < 90; x += 12) f.hline(x, 53, 6, 1);
  f.blitSprite(A.heroes8, 44, 45, { sx: 3 * 8, sy: 0, sw: 8, sh: 8 });
  // Crisp spacing on B3F footer (zero B3 collision!)
  f.drawText4x5("B3F", 5, 57, 1);
  f.drawText3x5("T:84  2ND:GUILD", 28, 57, 1);
  return f;
}

// ============================================================================
// PRESENTATION PACKET COMPOSER (4x CRISP LCD + 1x ACTUAL-SIZE REFERENCE)
// ============================================================================
function drawPixelLabel(im, text, x, y, color = TEXT_LIGHT, scale = 2) {
  let cx = x;
  for (const ch of text.toUpperCase()) {
    const gl = FONT_4X5[ch] || FONT_4X5[" "];
    const gw = gl[0].length;
    for (let r = 0; r < 5; r++) {
      for (let c = 0; c < gw; c++) {
        if (gl[r][c] === "#") {
          for (let sy = 0; sy < scale; sy++) {
            for (let sx = 0; sx < scale; sx++) {
              const px = cx + c * scale + sx;
              const py = y + r * scale + sy;
              if (px >= 0 && px < im.size[0] && py >= 0 && py < im.size[1]) {
                im.putpixel([px, py], color);
              }
            }
          }
        }
      }
    }
    cx += (gw + 1) * scale;
  }
}

async function buildGridPacketSheet(Image, Resampling, title, panels, cols, outPath, { scale = 4, show1x = true } = {}) {
  const pw = 96 * scale;
  const ph = 64 * scale;
  const pad = 18;
  const topBanner = 38;
  const hdrH = 22;
  const rows = Math.ceil(panels.length / cols);
  const sheetW = pad * (cols + 1) + cols * pw;
  const sheetH = topBanner + pad + rows * (ph + hdrH + pad);

  const sheet = Image.new("RGB", [sheetW, sheetH], SHEET_BG);
  // Top title bar
  drawPixelLabel(sheet, title, pad, 12, TEXT_LIGHT, 2);

  for (let i = 0; i < panels.length; i++) {
    const { label, frame } = panels[i];
    const r = Math.floor(i / cols);
    const c = i % cols;
    const x0 = pad + c * (pw + pad);
    const y0 = topBanner + pad + r * (ph + hdrH + pad);
    drawPixelLabel(sheet, label, x0, y0 + 2, TEXT_MUTED, 2);

    // Subtle bezel border
    for (let xx = x0 - 2; xx < x0 + pw + 2; xx++) {
      sheet.putpixel([xx, y0 + hdrH - 2], PANEL_BORDER);
      sheet.putpixel([xx, y0 + hdrH + ph + 1], PANEL_BORDER);
    }
    for (let yy = y0 + hdrH - 2; yy < y0 + hdrH + ph + 2; yy++) {
      sheet.putpixel([x0 - 2, yy], PANEL_BORDER);
      sheet.putpixel([x0 + pw + 1, yy], PANEL_BORDER);
    }

    const lcd4x = frame.toLcdImage(Image, Resampling, scale);
    sheet.paste(lcd4x, [x0, y0 + hdrH]);

    // Optional 1x actual-pixel preview badge in top-right of panel header? No, put cleanly below or skip overlap!
  }

  // If show1x is requested, append a crisp 1x actual-size TI-84 LCD strip at the bottom!
  let finalSheet = sheet;
  if (show1x) {
    const stripH = 64 + 34;
    const combined = Image.new("RGB", [sheetW, sheetH + stripH], [16, 19, 22]);
    combined.paste(sheet, [0, 0]);
    drawPixelLabel(combined, "ACTUAL 1X PIXEL SCALE (96X64 TI-84 LCD):", pad, sheetH + 6, TEXT_MUTED, 2);
    panels.forEach(({ frame }, idx) => {
      const ix = pad + idx * (96 + 16);
      const iy = sheetH + 22;
      if (ix + 96 < sheetW) {
        const lcd1x = frame.toLcdImage(Image, Resampling, 1);
        combined.paste(lcd1x, [ix, iy]);
      }
    });
    finalSheet = combined;
  }

  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  await finalSheet.save(outPath);
  return { path: outPath, size: finalSheet.size };
}

// Helper: Paste a sprite onto a padded LCD glass card (eliminates figure-ground inversion!)
function pastePaddedLcdSprite(Image, Resampling, sheet, fr, dx, dy, opts = {}, sc = 4, padPx = 2) {
  const sw = opts.sw || fr.w;
  const sh = opts.sh || fr.h;
  const padded = new Frame96x64(sw + padPx * 2, sh + padPx * 2);
  padded.blitSprite(fr, padPx, padPx, opts);
  const card = padded.toLcdImage(Image, Resampling, sc);
  const cw = card.size[0], ch = card.size[1];
  for (let xx = dx - 1; xx <= dx + cw; xx++) {
    if (xx >= 0 && xx < sheet.size[0]) {
      if (dy - 1 >= 0) sheet.putpixel([xx, dy - 1], PANEL_BORDER);
      if (dy + ch < sheet.size[1]) sheet.putpixel([xx, dy + ch], PANEL_BORDER);
    }
  }
  for (let yy = dy - 1; yy <= dy + ch; yy++) {
    if (yy >= 0 && yy < sheet.size[1]) {
      if (dx - 1 >= 0) sheet.putpixel([dx - 1, yy], PANEL_BORDER);
      if (dx + cw < sheet.size[0]) sheet.putpixel([dx + cw, yy], PANEL_BORDER);
    }
  }
  sheet.paste(card, [dx, dy]);
}

// ============================================================================
// ATLAS SHEET BUILDERS (HEROES, ITEMS, 4 THEMES, ALL 26 MONSTERS)
// ============================================================================
async function buildHeroesItemsTilesAtlas(Image, Resampling, A, outPath) {
  const W = 980, H = 980;
  const sheet = Image.new("RGB", [W, H], SHEET_BG);
  const pasteCard = (fr, dx, dy, opts = {}, sc = 4, padPx = 2) =>
    pastePaddedLcdSprite(Image, Resampling, sheet, fr, dx, dy, opts, sc, padPx);

  // Section 1: HEROES (Pentaro M & Hinako F)
  drawPixelLabel(sheet, "PLAYER CHARACTERS: PENTARO (M) & HINAKO (F) - 4X ON LCD GLASS", 16, 12, TEXT_LIGHT, 2);
  const hLabels = ["L", "R", "U", "D", "CL-L", "CL-R", "CL-U", "CL-D", "DEAD", "RISE"];
  hLabels.forEach((lb, i) => drawPixelLabel(sheet, lb, 134 + i * 56, 36, TEXT_MUTED, 2));
  drawPixelLabel(sheet, "LOADOUT", 706, 36, TEXT_MUTED, 2);
  drawPixelLabel(sheet, "FACE", 808, 36, TEXT_MUTED, 2);

  ["PENTARO M", "HINAKO  F"].forEach((nm, row) => {
    const y0 = 56 + row * 90;
    drawPixelLabel(sheet, nm, 16, y0 + 26, TEXT_LIGHT, 2);
    for (let c = 0; c < 10; c++) {
      pasteCard(A.heroes8, 134 + c * 56, y0 + 14, { sx: c * 8, sy: row * 8, sw: 8, sh: 8 }, 4, 2);
    }
    pasteCard(A.heroes16, 706, y0, { sx: row * 16, sy: 0, sw: 16, sh: 16 }, 4, 2);
    pasteCard(A.heroes16, 808, y0, { sx: (2 + row) * 16, sy: 0, sw: 16, sh: 16 }, 4, 2);
  });

  // Section 2: ALL 27 ITEM ICONS (8x8 on padded LCD card!)
  drawPixelLabel(sheet, "ALL 27 ITEM ICONS (8X8 1BPP) - 4X ON LCD GLASS", 16, 248, TEXT_LIGHT, 2);
  const iCols = 9;
  for (let i = 0; i < ITEMS.length; i++) {
    const r = Math.floor(i / iCols), c = i % iCols;
    const x0 = 18 + c * 104;
    const y0 = 272 + r * 72;
    pasteCard(A.items, x0 + 18, y0, { sx: i * 8, sy: 0, sw: 8, sh: 8 }, 4, 2);
    drawPixelLabel(sheet, ITEMS[i].name.slice(0, 8), x0, y0 + 52, TEXT_MUTED, 2);
  }

  // Section 3: ALL 4 DUNGEON THEMES (16 TILES EACH AT 4X ON PADDED LCD CARDS!)
  drawPixelLabel(sheet, "ALL 4 DUNGEON THEMES (16 TILES X 8X8 1BPP) - 4X ON LCD GLASS", 16, 496, TEXT_LIGHT, 2);
  const shortTiles = ["FLR", "ALT", "WLH", "WLV", "CRN", "BLK", "PLR", "CRK", "HOL", "STR", "EXT", "LAV", "BRG", "WRP", "CAG", "FOG"];
  shortTiles.forEach((st, i) => drawPixelLabel(sheet, st, 152 + i * 50, 518, TEXT_MUTED, 2));

  const themeOrder = [
    ["theme0_monster", "T0 MONSTER"],
    ["theme1_gold", "T1 GOLD"],
    ["theme2_orb", "T2 ORB"],
    ["theme3_fairy", "T3 FAIRY"],
  ];
  themeOrder.forEach(([key, label], ti) => {
    const y0 = 538 + ti * 52;
    drawPixelLabel(sheet, label, 16, y0 + 14, TEXT_LIGHT, 2);
    for (let i = 0; i < 16; i++) {
      pasteCard(A.themes[key], 152 + i * 50, y0, { sx: i * 8, sy: 0, sw: 8, sh: 8 }, 4, 1);
    }
  });

  // Section 4: UI & MINI HUD ICONS
  drawPixelLabel(sheet, "UI & MINI HUD ICONS - 4X ON LCD GLASS", 16, 760, TEXT_LIGHT, 2);
  const uiKeys = Object.keys(A.ui);
  uiKeys.forEach((uk, i) => {
    const x0 = 18 + i * 94;
    const y0 = 786;
    const ufr = A.ui[uk];
    pasteCard(ufr, x0 + 10, y0, {}, 4, 2);
    drawPixelLabel(sheet, uk.replace("mini_", "").slice(0, 7), x0, y0 + 52, TEXT_MUTED, 2);
  });

  // Actual 1x preview strip on LCD glass bar at bottom
  drawPixelLabel(sheet, "ACTUAL 1X PIXEL SCALE ON LCD GLASS (HEROES / ITEMS / THEMES):", 16, 868, TEXT_MUTED, 2);
  pasteCard(A.heroes8, 16, 892, {}, 1, 4);
  pasteCard(A.items, 118, 896, {}, 1, 4);
  pasteCard(A.themes.theme0_monster, 362, 892, {}, 1, 3);
  pasteCard(A.themes.theme1_gold, 362, 912, {}, 1, 3);
  pasteCard(A.themes.theme2_orb, 514, 892, {}, 1, 3);
  pasteCard(A.themes.theme3_fairy, 514, 912, {}, 1, 3);

  await sheet.save(outPath);
  return { path: outPath, size: sheet.size };
}

async function buildAll26EnemiesAtlas(Image, Resampling, A, outPath) {
  const W = 1040, H = 990;
  const sheet = Image.new("RGB", [W, H], SHEET_BG);
  const pasteCard = (fr, dx, dy, opts = {}, sc = 4, padPx = 2) =>
    pastePaddedLcdSprite(Image, Resampling, sheet, fr, dx, dy, opts, sc, padPx);

  drawPixelLabel(sheet, "ALL 26 ENEMY SPRITES (TRUE CELL FOOTPRINTS, 2 IDLE FRAMES) - 4X ON LCD GLASS", 16, 12, TEXT_LIGHT, 2);

  // Group A: 1x1 Monsters (8x8 on padded 12x12 card -> 48x48 @4x, 5 cols x 3 rows)
  drawPixelLabel(sheet, "1X1 MONSTERS (8X8 PX ON TI-84 - 15 CLASSES)", 16, 38, TEXT_MUTED, 2);
  const m1x1 = MONSTERS.filter((m) => m.w === 1 && m.h === 1);
  m1x1.forEach((m, idx) => {
    const r = Math.floor(idx / 5), c = idx % 5;
    const x0 = 18 + c * 202;
    const y0 = 60 + r * 74;
    const spr = A.monsters[m.cid];
    pasteCard(spr, x0, y0, { sx: 0, sy: 0, sw: 8, sh: 8 }, 4, 2);
    pasteCard(spr, x0 + 54, y0, { sx: 8, sy: 0, sw: 8, sh: 8 }, 4, 2);
    drawPixelLabel(sheet, `${String(m.cid).padStart(2, "0")} ${m.name.slice(0, 8)}`, x0, y0 + 54, TEXT_LIGHT, 2);
  });

  // Group B: 2x1 Wide Monsters (16x8 on padded card -> 80x48 @4x, 3 classes)
  drawPixelLabel(sheet, "2X1 WIDE MONSTERS (16X8 PX - 3 CLASSES)", 16, 292, TEXT_MUTED, 2);
  const m2x1 = MONSTERS.filter((m) => m.w === 2 && m.h === 1);
  m2x1.forEach((m, idx) => {
    const x0 = 18 + idx * 336;
    const y0 = 314;
    const spr = A.monsters[m.cid];
    pasteCard(spr, x0, y0, { sx: 0, sy: 0, sw: 16, sh: 8 }, 4, 2);
    pasteCard(spr, x0 + 88, y0, { sx: 16, sy: 0, sw: 16, sh: 8 }, 4, 2);
    drawPixelLabel(sheet, `${m.cid} ${m.name}`, x0, y0 + 54, TEXT_LIGHT, 2);
  });

  // Group C: 1x2 Tall Monsters (8x16 on padded card -> 48x80 @4x, 2 classes)
  drawPixelLabel(sheet, "1X2 TALL MONSTERS (8X16 PX - 2 CLASSES)", 16, 394, TEXT_MUTED, 2);
  const m1x2 = MONSTERS.filter((m) => m.w === 1 && m.h === 2);
  m1x2.forEach((m, idx) => {
    const x0 = 18 + idx * 336;
    const y0 = 416;
    const spr = A.monsters[m.cid];
    pasteCard(spr, x0, y0, { sx: 0, sy: 0, sw: 8, sh: 16 }, 4, 2);
    pasteCard(spr, x0 + 56, y0, { sx: 8, sy: 0, sw: 8, sh: 16 }, 4, 2);
    drawPixelLabel(sheet, `${m.cid} ${m.name}`, x0 + 114, y0 + 34, TEXT_LIGHT, 2);
  });

  // Group D: 2x2 Boss Monsters (16x16 on padded card -> 80x80 @4x, 6 classes -> 3 cols x 2 rows!)
  drawPixelLabel(sheet, "2X2 BOSS MONSTERS (16X16 PX - 6 CLASSES)", 16, 514, TEXT_MUTED, 2);
  const m2x2 = MONSTERS.filter((m) => m.w === 2 && m.h === 2);
  m2x2.forEach((m, idx) => {
    const r = Math.floor(idx / 3), c = idx % 3;
    const x0 = 18 + c * 336;
    const y0 = 536 + r * 110;
    const spr = A.monsters[m.cid];
    pasteCard(spr, x0, y0, { sx: 0, sy: 0, sw: 16, sh: 16 }, 4, 2);
    pasteCard(spr, x0 + 88, y0, { sx: 16, sy: 0, sw: 16, sh: 16 }, 4, 2);
    drawPixelLabel(sheet, `${m.cid} ${m.name}`, x0, y0 + 86, TEXT_LIGHT, 2);
  });

  // Actual 1x and 2x pixel-scale strips on unified LCD glass bars at bottom!
  drawPixelLabel(sheet, "ACTUAL 1X PIXEL SCALE ON LCD GLASS (ALL 26 ENEMIES):", 16, 770, TEXT_MUTED, 2);
  const strip1x = new Frame96x64(460, 22);
  let sx1 = 4;
  for (const m of MONSTERS) {
    const spr = A.monsters[m.cid];
    const fw = m.w * 8, fh = m.h * 8;
    strip1x.blitSprite(spr, sx1, Math.floor((22 - fh) / 2), { sx: 0, sy: 0, sw: fw, sh: fh });
    sx1 += fw + 5;
  }
  pasteCard(strip1x, 16, 792, {}, 1, 2);

  drawPixelLabel(sheet, "2X SCALE PREVIEW ON LCD GLASS:", 16, 842, TEXT_MUTED, 2);
  const strip2a = new Frame96x64(460, 20);
  const strip2b = new Frame96x64(460, 20);
  let ax = 4, bx = 4;
  for (let i = 0; i < MONSTERS.length; i++) {
    const m = MONSTERS[i];
    const spr = A.monsters[m.cid];
    const fw = m.w * 8, fh = m.h * 8;
    if (i < 14) {
      strip2a.blitSprite(spr, ax, Math.floor((20 - fh) / 2), { sx: 0, sy: 0, sw: fw, sh: fh });
      ax += fw + 6;
    } else {
      strip2b.blitSprite(spr, bx, Math.floor((20 - fh) / 2), { sx: 0, sy: 0, sw: fw, sh: fh });
      bx += fw + 6;
    }
  }
  pasteCard(strip2a, 16, 864, {}, 2, 2);
  pasteCard(strip2b, 16, 922, {}, 2, 2);

  await sheet.save(outPath);
  return { path: outPath, size: sheet.size };
}

// ============================================================================
// MAIN PACKET GENERATOR
// ============================================================================
export default async function ({ session }) {
  const { Image, Resampling } = session.pil;

  // Load ALL 1-bit source assets from ti84/assets/
  const A = {
    themes: {
      theme0_monster: await load1Bit(Image, "tiles/theme0_monster.png"),
      theme1_gold: await load1Bit(Image, "tiles/theme1_gold.png"),
      theme2_orb: await load1Bit(Image, "tiles/theme2_orb.png"),
      theme3_fairy: await load1Bit(Image, "tiles/theme3_fairy.png"),
    },
    heroes8: await load1Bit(Image, "sprites/heroes_8x8.png"),
    heroes16: await load1Bit(Image, "sprites/heroes_16x16.png"),
    items: await load1Bit(Image, "sprites/items_8x8.png"),
    monsters: {},
    ui: {},
    titleBanner: await load1Bit(Image, "screens/title_banner_92x26.png"),
    guildMaster: await load1Bit(Image, "screens/guild_master_36x36.png"),
    blessingTree: await load1Bit(Image, "screens/blessing_tree_40x24.png"),
    questMap: await load1Bit(Image, "screens/quest_map_96x50.png"),
    pauseChain: await load1Bit(Image, "screens/pause_chain_10x50.png"),
    certGirl: await load1Bit(Image, "screens/cert_girl_28x28.png"),
    shrineCrest: await load1Bit(Image, "screens/shrine_crest_24x28.png"),
    gameOverOrb: await load1Bit(Image, "screens/game_over_orb_18x18.png"),
  };
  for (const m of MONSTERS) {
    const fname = `cid${String(m.cid).padStart(2, "0")}_${m.name.toLowerCase().replace(/[^a-z0-9]+/g, "_")}.png`;
    A.monsters[m.cid] = await load1Bit(Image, `sprites/monsters/${fname}`);
  }
  for (const k of ["hand_cursor", "fog_eyes", "mini_heart", "mini_skull", "mini_coin", "mini_orb", "mini_fairy", "mini_key", "mini_sword", "mini_shield"]) {
    A.ui[k] = await load1Bit(Image, `sprites/ui/${k}.png`);
  }

  // Tile indices for readable room layouts:
  // 0=flr, 1=alt, 2=wlH, 3=wlV, 4=crn, 5=blk, 6=plr, 7=crk, 8=hol, 9=str, 10=ext, 11=lav, 12=brg, 13=wrp, 14=cag, 15=fog
  const roomT0 = [
    [4, 2, 2, 2, 0, 0, 2, 2, 2, 4],
    [3, 0, 0, 1, 0, 0, 0, 0, 9, 3],
    [3, 0, 6, 0, 0, 7, 0, 0, 0, 3],
    [0, 0, 0, 0, 0, 0, 0, 0, 0, 3],
    [0, 1, 0, 0, 0, 0, 0, 0, 0, 3],
    [3, 0, 0, 0, 0, 0, 6, 0, 0, 3],
    [3, 0, 0, 1, 0, 0, 0, 0, 0, 3],
    [4, 2, 2, 2, 2, 2, 2, 2, 2, 4],
  ];
  const roomT1 = [
    [4, 2, 2, 2, 2, 2, 2, 2, 2, 4],
    [3, 0, 0, 0, 11, 11, 0, 0, 0, 3],
    [3, 0, 1, 0, 11, 11, 0, 0, 0, 3],
    [3, 0, 0, 0, 12, 12, 0, 0, 1, 0],
    [3, 0, 0, 0, 11, 11, 0, 0, 0, 0],
    [3, 0, 0, 0, 11, 11, 0, 0, 0, 3],
    [3, 0, 0, 0, 11, 11, 0, 1, 0, 3],
    [4, 2, 2, 2, 0, 0, 2, 2, 2, 4],
  ];
  const roomT2 = [
    [15, 15, 4, 2, 2, 2, 2, 2, 2, 4],
    [15, 15, 3, 0, 0, 0, 0, 0, 13, 3],
    [15, 15, 3, 0, 0, 0, 0, 0, 0, 3],
    [4,  2,  5, 0, 0, 0, 0, 0, 0, 3],
    [3,  0,  0, 0, 0, 8, 0, 0, 0, 3],
    [3,  0,  6, 0, 0, 0, 0, 0, 0, 3],
    [3,  0,  0, 0, 1, 0, 0, 0, 0, 3],
    [4,  2,  2, 2, 0, 0, 2, 2, 2, 4],
  ];
  const roomT3 = [
    [4, 2, 2, 2, 10, 2, 2, 2, 2, 4],
    [3, 0, 0, 0, 0,  0, 0, 0, 14, 3],
    [3, 0, 6, 0, 0,  0, 0, 0, 0, 3],
    [3, 0, 0, 0, 0,  0, 0, 0, 0, 3],
    [3, 1, 0, 0, 0,  0, 0, 6, 0, 3],
    [3, 0, 0, 0, 0,  0, 0, 0, 0, 3],
    [3, 0, 0, 1, 0,  0, 0, 0, 0, 3],
    [4, 2, 2, 2, 2,  2, 2, 2, 2, 4],
  ];

  // Compose ALL individual 96x64 1-bit scenes
  const scenes = {
    title_std: composeTitleScreen(A, { enhanced: false }),
    title_enh: composeTitleScreen(A, { enhanced: true }),
    name_entry: composeCharSelectNameEntry(A),
    guild: composeGuildScreen(A),
    quest_map: composeQuestMap(A, { selected: 0 }),
    quest_confirm: composeQuestConfirm(A),
    tree_pentaro: composeBlessingTreeLoadout(A, { hero: "pentaro", itemIds: [1, 3, 18, 19], selectedIdx: 0 }),
    tree_hinako: composeBlessingTreeLoadout(A, { hero: "hinako", itemIds: [10, 12, 24, 7], selectedIdx: 2 }),
    dungeon_t0: composeDungeonScene(A, {
      themeKey: "theme0_monster",
      roomGrid: roomT0,
      entities: [
        { kind: "item", id: 0, r: 1, c: 2 },        // Closed Chest
        { kind: "hero", who: "pentaro", pose: 1, r: 4, c: 2 }, // Pentaro facing right in clear space!
        { kind: "monster", cid: 2, r: 3, c: 5, frame: 0 },     // Skeleton (1x1)
        { kind: "monster", cid: 11, r: 4, c: 7, frame: 0 },    // Cyclops (1x2 tall!)
      ],
      hud: { floor: "B1F", hp: 10, maxHp: 10, questIcon: "mini_skull", prog: "2/5", atk: 5, def: 4 },
    }),
    dungeon_t1: composeDungeonScene(A, {
      themeKey: "theme1_gold",
      roomGrid: roomT1,
      entities: [
        { kind: "item", id: 15, r: 1, c: 7 },       // Gold coin
        { kind: "item", id: 0, r: 5, c: 2 },        // Chest
        { kind: "hero", who: "hinako", pose: 1, r: 3, c: 3 },  // Hinako crossing bridge
        { kind: "monster", cid: 9, r: 2, c: 6, frame: 0 },     // Crabbe (2x1 wide!)
        { kind: "monster", cid: 25, r: 5, c: 7, frame: 0 },    // Mimic (1x1 open!)
      ],
      hud: { floor: "B3F", hp: 7, maxHp: 11, questIcon: "mini_coin", prog: "12/15", status: "PSN", atk: 6, def: 5 },
    }),
    dungeon_t2: composeDungeonScene(A, {
      themeKey: "theme2_orb",
      roomGrid: roomT2,
      entities: [
        { kind: "fog_eyes", r: 1, c: 0 },           // Glowing eyes in dark fog!
        { kind: "item", id: 7, r: 6, c: 7 },        // Orb
        { kind: "hero", who: "pentaro", pose: 5, r: 5, c: 3 }, // Pentaro CLOAKED facing right!
        { kind: "monster", cid: 12, r: 2, c: 5, frame: 0 },    // Bl.Drake (2x2 BOSS!)
      ],
      hud: { floor: "B5F", hp: 8, maxHp: 12, questIcon: "mini_orb", prog: "2/4", status: "CLK", atk: 7, def: 6 },
    }),
    dungeon_t3: composeDungeonScene(A, {
      themeKey: "theme3_fairy",
      roomGrid: roomT3,
      entities: [
        { kind: "item", id: 18, r: 5, c: 2 },       // Fairy Cage Key on floor
        { kind: "hero", who: "hinako", pose: 3, r: 4, c: 4 },  // Hinako facing down (twin-tails clear!)
        { kind: "monster", cid: 26, r: 2, c: 5, frame: 0 },    // King Bat (2x1 wide!)
        { kind: "monster", cid: 10, r: 5, c: 6, frame: 0 },    // Ghost (1x1)
      ],
      hud: { floor: "B4F", hp: 12, maxHp: 12, questIcon: "mini_fairy", prog: "3/3", status: "EXIT", atk: 6, def: 5, hasKey: true },
    }),
    item_menu: composeItemMenu(A),
    pause_menu: composePauseMenu(A),
    char_sheet: composeCharSheet(A, { hero: "pentaro" }),
    floor_map: composeFloorMap(A),
    item_pickup: composeItemPickup(A),
    guild_stats: composeGuildStats(A),
    quest_clear: composeQuestClear(A),
    cert_screen: composeCertificate(A),
    shrine_screen: composeShrine(A),
    game_over: composeGameOver(A),
  };

  // Export raw 96x64 1bpp PNGs for Z80 .8xp scene previewer
  for (const [key, fr] of Object.entries(scenes)) {
    await fr.save1BitPng(Image, path.join(RAW_SCENES_DIR, `${key}.png`));
  }

  // Assemble ALL 7 review packet sheets into ti84/packet/
  const outputs = [];
  outputs.push(await buildGridPacketSheet(
    Image, Resampling,
    "01 - GAME START, CHARACTER SELECT & GUILD SCREEN",
    [
      { label: "TITLE SCREEN (STANDARD)", frame: scenes.title_std },
      { label: "TITLE SCREEN (ENHANCED)", frame: scenes.title_enh },
      { label: "HERO SELECT (M/F) & NAME", frame: scenes.name_entry },
      { label: "GUILD SCREEN (QUEST/CFG/AUTO)", frame: scenes.guild },
    ],
    2,
    path.join(PACKET_DIR, "01_start_and_guild.png"),
  ));

  outputs.push(await buildGridPacketSheet(
    Image, Resampling,
    "02 - DUNGEON SELECT & 4-ITEM BLESSING TREE START",
    [
      { label: "DUNGEON SELECT (OVERWORLD MAP)", frame: scenes.quest_map },
      { label: "QUEST CONFIRM SCROLL", frame: scenes.quest_confirm },
      { label: "4-ITEM TREE START (PENTARO M)", frame: scenes.tree_pentaro },
      { label: "4-ITEM TREE START (HINAKO F)", frame: scenes.tree_hinako },
    ],
    2,
    path.join(PACKET_DIR, "02_dungeon_select_and_tree.png"),
  ));

  outputs.push(await buildGridPacketSheet(
    Image, Resampling,
    "03 - IN-GAME DUNGEONS (ALL 4 THEMES + 16X64 HUD)",
    [
      { label: "T0 MONSTER (STONE + CYCLOPS)", frame: scenes.dungeon_t0 },
      { label: "T1 GOLD (BRICK + LAVA + CRABBE)", frame: scenes.dungeon_t1 },
      { label: "T2 ORB (CRYSTAL + FOG + BL.DRAKE)", frame: scenes.dungeon_t2 },
      { label: "T3 FAIRY (COBBLE + CAGE + BAT)", frame: scenes.dungeon_t3 },
    ],
    2,
    path.join(PACKET_DIR, "03_dungeons_all_4_themes.png"),
  ));

  outputs.push(await buildGridPacketSheet(
    Image, Resampling,
    "04 - ITEM MENU, PAUSE MENU, STATS, MINIMAP & PICKUP",
    [
      { label: "ITEM MENU (4X2 INVENTORY)", frame: scenes.item_menu },
      { label: "PAUSE MENU (MAP/STATS/BGM)", frame: scenes.pause_menu },
      { label: "CHARACTER STATUS SHEET", frame: scenes.char_sheet },
      { label: "FLOOR MINIMAP (CORRIDORS)", frame: scenes.floor_map },
      { label: "ITEM PICKUP POPUP", frame: scenes.item_pickup },
      { label: "GUILD STATS (ALL RESULT)", frame: scenes.guild_stats },
    ],
    3,
    path.join(PACKET_DIR, "04_menus_and_overlays.png"),
  ));

  outputs.push(await buildGridPacketSheet(
    Image, Resampling,
    "05 - QUEST CLEAR, RESULT CERTIFICATE & CREST SHRINE",
    [
      { label: "QUEST CLEAR (MONSTER TROPHY)", frame: scenes.quest_clear },
      { label: "RESULT CERTIFICATE (GUILD GIRL)", frame: scenes.cert_screen },
      { label: "CREST SHRINE (L6/L10 MEDAL)", frame: scenes.shrine_screen },
      { label: "GAME OVER (DIED !!)", frame: scenes.game_over },
    ],
    2,
    path.join(PACKET_DIR, "05_progression_and_endings.png"),
  ));

  outputs.push(await buildHeroesItemsTilesAtlas(
    Image, Resampling, A,
    path.join(PACKET_DIR, "06_atlas_heroes_items_tiles.png"),
  ));

  outputs.push(await buildAll26EnemiesAtlas(
    Image, Resampling, A,
    path.join(PACKET_DIR, "07_atlas_all_26_enemies.png"),
  ));

  return { rawScenes: Object.keys(scenes).length, packetSheets: outputs.length, outputs };
}
