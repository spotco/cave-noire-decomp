// ti84/tools/author_pixel_art.mjs — Zero-import osphoto script that writes ALL
// crisp hand-crafted 1-bit PNG source assets into ti84/assets/ and validates them.
//
// Run via:
//   osphoto run ti84/tools/author_pixel_art.mjs --session ti84 --json

import fs from "node:fs";
import path from "node:path";
import { DUNGEON_THEMES, TILE_NAMES } from "./art_tiles.mjs";
import { HEROES, MONSTERS, ITEMS, UI_ICONS } from "./art_sprites.mjs";
import {
  buildTitleBannerGrid,
  GUILD_MASTER_36X36,
  BLESSING_TREE_40X24,
  buildQuestMapGrid,
  PAUSE_CHAIN_10X50,
  CERT_GIRL_28X28,
  SHRINE_CREST_24X28,
  GAME_OVER_ORB_18X18,
} from "./art_screens.mjs";

const TI84_ROOT = "E:/decomp/cave-noire-decomp/ti84";
const ASSETS_DIR = path.join(TI84_ROOT, "assets");

function rowsToBits(rows) {
  const h = rows.length;
  const w = rows[0].length;
  const out = [];
  for (let y = 0; y < h; y++) {
    if (rows[y].length !== w) {
      throw new Error(`Inconsistent row width at y=${y}: expected ${w}, got ${rows[y].length}`);
    }
    const row = new Uint8Array(w);
    for (let x = 0; x < w; x++) {
      row[x] = rows[y][x] === "#" ? 1 : 0;
    }
    out.push(row);
  }
  return out;
}

async function save1BitPng(Image, bits2d, outPath) {
  const h = bits2d.length;
  const w = bits2d[0].length;
  const im = Image.new("L", [w, h], 255);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (bits2d[y][x]) im.putpixel([x, y], 0);
    }
  }
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  await im.convert("1").save(outPath);
  return { path: outPath, w, h };
}

function makeCanvas(w, h) {
  return Array.from({ length: h }, () => new Uint8Array(w));
}

function blitBits(dst, src, x0, y0) {
  for (let y = 0; y < src.length; y++) {
    for (let x = 0; x < src[y].length; x++) {
      if (y0 + y >= 0 && y0 + y < dst.length && x0 + x >= 0 && x0 + x < dst[0].length) {
        dst[y0 + y][x0 + x] = src[y][x];
      }
    }
  }
}

export default async function ({ session }) {
  const { Image } = session.pil;
  const written = [];

  // 1. All 4 Dungeon Theme Tilesets (each 128x8 = 16 tiles x 8x8)
  for (const [key, theme] of Object.entries(DUNGEON_THEMES)) {
    const strip = makeCanvas(theme.tiles.length * 8, 8);
    theme.tiles.forEach((tileRows, i) => {
      blitBits(strip, rowsToBits(tileRows), i * 8, 0);
    });
    written.push(await save1BitPng(Image, strip, path.join(ASSETS_DIR, "tiles", `${key}.png`)));
  }

  // 2. Hero Sprites Sheet:
  //    - heroes_8x8.png (2 rows x 10 cols = 80x16):
  //      Row 0 = Pentaro (M): L, R, U, D, Cloak-L, Cloak-R, Cloak-U, Cloak-D, Death, Rise
  //      Row 1 = Hinako  (F): L, R, U, D, Cloak-L, Cloak-R, Cloak-U, Cloak-D, Death, Rise
  //    - heroes_16x16.png (64x16): Pentaro Loadout, Hinako Loadout, Pentaro Portrait, Hinako Portrait
  const h8 = makeCanvas(10 * 8, 2 * 8);
  const heroKeys = ["pentaro", "hinako"];
  heroKeys.forEach((hk, rowIdx) => {
    const h = HEROES[hk];
    const frames = [
      h.dirs.left, h.dirs.right, h.dirs.up, h.dirs.down,
      h.cloak.left, h.cloak.right, h.cloak.up, h.cloak.down,
      h.death, h.rise,
    ];
    frames.forEach((fr, colIdx) => {
      blitBits(h8, rowsToBits(fr), colIdx * 8, rowIdx * 8);
    });
  });
  written.push(await save1BitPng(Image, h8, path.join(ASSETS_DIR, "sprites", "heroes_8x8.png")));

  const h16 = makeCanvas(4 * 16, 16);
  blitBits(h16, rowsToBits(HEROES.pentaro.loadout16), 0, 0);
  blitBits(h16, rowsToBits(HEROES.hinako.loadout16), 16, 0);
  blitBits(h16, rowsToBits(HEROES.pentaro.portrait16), 32, 0);
  blitBits(h16, rowsToBits(HEROES.hinako.portrait16), 48, 0);
  written.push(await save1BitPng(Image, h16, path.join(ASSETS_DIR, "sprites", "heroes_16x16.png")));

  // 3. All 26 Monster Sprites (saved individually in ti84/assets/sprites/monsters/ as 2-frame horizontal strips)
  const monManifest = [];
  for (const m of MONSTERS) {
    const fw = m.w * 8;
    const fh = m.h * 8;
    const strip = makeCanvas(fw * 2, fh);
    blitBits(strip, rowsToBits(m.frames[0]), 0, 0);
    blitBits(strip, rowsToBits(m.frames[1]), fw, 0);
    const fname = `cid${String(m.cid).padStart(2, "0")}_${m.name.toLowerCase().replace(/[^a-z0-9]+/g, "_")}.png`;
    const p = path.join(ASSETS_DIR, "sprites", "monsters", fname);
    written.push(await save1BitPng(Image, strip, p));
    monManifest.push({ cid: m.cid, name: m.name, w_cells: m.w, h_cells: m.h, w_px: fw, h_px: fh, file: fname });
  }

  // 4. All 27 Unique Item Icons (216x8 strip)
  const itemStrip = makeCanvas(ITEMS.length * 8, 8);
  ITEMS.forEach((it, i) => {
    blitBits(itemStrip, rowsToBits(it.grid), i * 8, 0);
  });
  written.push(await save1BitPng(Image, itemStrip, path.join(ASSETS_DIR, "sprites", "items_8x8.png")));

  // 5. UI Icons
  for (const [k, rows] of Object.entries(UI_ICONS)) {
    written.push(await save1BitPng(Image, rowsToBits(rows), path.join(ASSETS_DIR, "sprites", "ui", `${k}.png`)));
  }

  // 6. Screen Illustrations
  written.push(await save1BitPng(Image, buildTitleBannerGrid(), path.join(ASSETS_DIR, "screens", "title_banner_92x26.png")));
  written.push(await save1BitPng(Image, rowsToBits(GUILD_MASTER_36X36), path.join(ASSETS_DIR, "screens", "guild_master_36x36.png")));
  written.push(await save1BitPng(Image, rowsToBits(BLESSING_TREE_40X24), path.join(ASSETS_DIR, "screens", "blessing_tree_40x24.png")));
  written.push(await save1BitPng(Image, buildQuestMapGrid(), path.join(ASSETS_DIR, "screens", "quest_map_96x50.png")));
  written.push(await save1BitPng(Image, rowsToBits(PAUSE_CHAIN_10X50), path.join(ASSETS_DIR, "screens", "pause_chain_10x50.png")));
  written.push(await save1BitPng(Image, rowsToBits(CERT_GIRL_28X28), path.join(ASSETS_DIR, "screens", "cert_girl_28x28.png")));
  written.push(await save1BitPng(Image, rowsToBits(SHRINE_CREST_24X28), path.join(ASSETS_DIR, "screens", "shrine_crest_24x28.png")));
  written.push(await save1BitPng(Image, rowsToBits(GAME_OVER_ORB_18X18), path.join(ASSETS_DIR, "screens", "game_over_orb_18x18.png")));

  // Save asset catalog metadata JSON
  const catalog = {
    schema_version: 2,
    target: "TI-84 Plus / TI-84 Plus SE (96x64 1-bit monochrome LCD)",
    tile_names: TILE_NAMES,
    themes: Object.keys(DUNGEON_THEMES),
    heroes: ["pentaro", "hinako"],
    monsters: monManifest,
    items: ITEMS.map((it) => ({ id: it.id, name: it.name })),
    ui_icons: Object.keys(UI_ICONS),
  };
  fs.writeFileSync(path.join(ASSETS_DIR, "catalog.json"), JSON.stringify(catalog, null, 2) + "\n", "utf8");

  return { filesWritten: written.length, monsters: monManifest.length, items: ITEMS.length, themes: Object.keys(DUNGEON_THEMES).length };
}
