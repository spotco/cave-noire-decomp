// tools/osphoto_dmg.mjs — Zero-import `osphoto run` helper for Cave Noire DMG & TI-84 pixel art.
//
// Usage (always reuse a warm session for batch ops):
//   osphoto session start --name cn --hidden --json
//
//   # 1. Snap ANY edited PNG/PSD export onto the exact 4-shade DMG indexed palette (mode "P"):
//   osphoto run tools/osphoto_dmg.mjs --session cn --json -- snap-dmg input.png output.png
//
//   # 2. Apply exact pixel/rect edits in DMG mode "P" (shade 0=#FFFFFF, 1=#AAAAAA, 2=#555555, 3=#000000):
//   osphoto run tools/osphoto_dmg.mjs --session cn --json -- pixel-rect input.png output.png 0 0 7 7 3
//
//   # 3. Export a PSD composition and automatically snap it onto exact DMG 4-shade indexed PNG:
//   osphoto run tools/osphoto_dmg.mjs --session cn --json -- psd-to-dmg art.psd output.png
//
//   # 4. Build a zoomed (4x nearest-neighbor) QA preview PNG for human/agent inspection:
//   osphoto run tools/osphoto_dmg.mjs --session cn --json -- zoom-preview input.png preview_4x.png 4
//
//   # 5. Convert a DMG PNG into crisp 1-bit monochrome (for TI-84 Plus 96x64 assets):
//   osphoto run tools/osphoto_dmg.mjs --session cn --json -- to-ti84-mono input.png output_1bit.png 8 8
//
//   osphoto session stop cn --json

const DMG_PALETTE_FLAT = [
  255, 255, 255, // shade 0 (white)
  170, 170, 170, // shade 1 (light gray)
   85,  85,  85, // shade 2 (dark gray)
    0,   0,   0, // shade 3 (black)
];

function makeDmgPaletteImage(Image) {
  const palIm = Image.new("P", [1, 1]);
  palIm.putpalette(DMG_PALETTE_FLAT);
  return palIm;
}

export default async function ({ session, args }) {
  const { Image, Resampling } = session.pil;
  const cmd = args[0];

  if (!cmd) {
    throw new Error(
      "Usage: osphoto run tools/osphoto_dmg.mjs -- <snap-dmg|pixel-rect|psd-to-dmg|zoom-preview|to-ti84-mono> ..."
    );
  }

  if (cmd === "snap-dmg") {
    const [inPath, outPath, ditherArg] = args.slice(1);
    if (!inPath || !outPath) {
      throw new Error("Usage: snap-dmg <in.png> <out.png> [dither=0|1]");
    }
    const dither = ditherArg === "1" ? 3 : 0; // 0 = NONE, 3 = FLOYDSTEINBERG
    const src = (await Image.open(inPath)).convert("RGB");
    const palIm = makeDmgPaletteImage(Image);
    const snapped = src.quantize(4, undefined, 0, palIm, dither);
    await snapped.save(outPath);
    return { cmd, input: inPath, output: outPath, mode: snapped.mode, size: snapped.size, dither };
  }

  if (cmd === "pixel-rect") {
    const [inPath, outPath, x0s, y0s, x1s, y1s, shadeS] = args.slice(1);
    if (!inPath || !outPath || shadeS === undefined) {
      throw new Error("Usage: pixel-rect <in.png> <out.png> <x0> <y0> <x1> <y1> <shade 0..3>");
    }
    const x0 = Number(x0s), y0 = Number(y0s), x1 = Number(x1s), y1 = Number(y1s);
    const shade = Number(shadeS);
    if (!Number.isInteger(shade) || shade < 0 || shade > 3) {
      throw new Error(`shade must be integer 0..3, got ${shadeS}`);
    }
    const src = (await Image.open(inPath)).convert("RGB");
    const palIm = makeDmgPaletteImage(Image);
    const im = src.quantize(4, undefined, 0, palIm, 0);
    for (let y = y0; y <= y1; y++) {
      for (let x = x0; x <= x1; x++) {
        im.putpixel([x, y], shade);
      }
    }
    await im.save(outPath);
    return { cmd, input: inPath, output: outPath, rect: [x0, y0, x1, y1], shade, size: im.size };
  }

  if (cmd === "psd-to-dmg") {
    const [psdPath, outPath, ditherArg] = args.slice(1);
    if (!psdPath || !outPath) {
      throw new Error("Usage: psd-to-dmg <in.psd> <out.png> [dither=0|1]");
    }
    const dither = ditherArg === "1" ? 3 : 0;
    const doc = await session.open(psdPath);
    try {
      const im = (await Image.fromDocument(doc)).convert("RGB");
      const palIm = makeDmgPaletteImage(Image);
      const snapped = im.quantize(4, undefined, 0, palIm, dither);
      await snapped.save(outPath);
      return { cmd, input: psdPath, output: outPath, mode: snapped.mode, size: snapped.size };
    } finally {
      await doc.close();
    }
  }

  if (cmd === "zoom-preview") {
    const [inPath, outPath, scaleS] = args.slice(1);
    if (!inPath || !outPath) {
      throw new Error("Usage: zoom-preview <in.png> <out.png> [scale=4]");
    }
    const scale = Math.max(1, Number(scaleS || 4));
    const src = await Image.open(inPath);
    const [w, h] = src.size;
    const zoomed = src.resize([w * scale, h * scale], Resampling.NEAREST);
    await zoomed.save(outPath);
    return { cmd, input: inPath, output: outPath, size: zoomed.size, scale };
  }

  if (cmd === "to-ti84-mono") {
    const [inPath, outPath, wS, hS] = args.slice(1);
    if (!inPath || !outPath) {
      throw new Error("Usage: to-ti84-mono <in.png> <out.png> [w] [h]");
    }
    let im = (await Image.open(inPath)).convert("L");
    if (wS && hS) {
      im = im.resize([Number(wS), Number(hS)], Resampling.BOX);
    }
    const mono = im.convert("1");
    await mono.save(outPath);
    return { cmd, input: inPath, output: outPath, mode: mono.mode, size: mono.size };
  }

  throw new Error(`Unknown subcommand "${cmd}"`);
}
