# Using `osphoto` for Agentic Editing of Cave Noire Assets

This document records the empirically tested workflow for editing and resaving Cave Noire's
extracted DMG 4-shade PNG assets using `osphoto` (`v0.18.1`), along with the exact gaps we
discovered and the helper (`tools/osphoto_dmg.mjs`) built to bridge them.

---

## 1. What Works Out of the Box (`osphoto v0.18.1`)

We tested `osphoto` directly against extracted Cave Noire 4-shade indexed DMG PNGs
(`mode="P"`, palette `[(255,255,255), (170,170,170), (85,85,85), (0,0,0)]`) and verified the
output through `tools/gfx_assets.py`'s strict `png_to_tiles_2bpp` packer:

| Operation | Command / API | Output Mode & Palette | `gfx_assets.py` Pack? |
| --- | --- | --- | --- |
| Inspect asset | `osphoto pil info sprite.png --session cn --json` | Reports `mode: "P"`, `extrema: [0, 3]` | N/A (read-only) |
| Crisp pixel/rect edit | `osphoto pil draw sprite.png --shape rect --coords 0,0,3,3 --fill "#000000" -o out.png --session cn` | Preserves `mode="P"`, exact 4 DMG shades | **PASS** |
| Default bitmap text | `osphoto pil draw sprite.png --shape text --coords 1,1 --text "A" --font-size 10 --fill "#000000" -o out.png` (no `--font`) | Preserves `mode="P"`, exact 4 DMG shades | **PASS** |
| Exact `putpixel` in `osphoto run` | `im.putpixel([x, y], shade)` (`0..3`) -> `im.save(out)` | Preserves `mode="P"`, exact 4 DMG shades | **PASS** |
| Multi-layer PSD with solid/raster layers | `session.open()` -> `addSolidLayer({ color: "#555555", ... })` -> `savePsd()` -> `exportFile()` | Preserves `mode="P"`, exact 4 DMG shades | **PASS** |
| Fixed-palette quantization (`osphoto run`) | `palIm = Image.new("P", [1,1]); palIm.putpalette([...]); im.quantize(4, undefined, 0, palIm, 0)` | Snaps ANY RGB/anti-aliased export to exact 4 DMG shades (`mode="P"`) | **PASS** |
| 1-bit monochrome (TI-84) | `im.convert("1")` -> `im.save(out)` | Clean 2-color `0/255` output | **PASS** |

---

## 2. What Is Missing / Sharp Edges in `osphoto v0.18.1`

For retro Game Boy / TI-84 pixel-art workflows, we found **5 specific gaps** in `osphoto v0.18.1`:

1. **No `--palette` (fixed custom palette) flag on `osphoto pil quantize`:**
   - `osphoto pil quantize` only supports adaptive `--colors <N>` (`mediancut`/`maxcoverage`/`fastoctree`/`libimagequant`), which picks arbitrary grayscale values instead of locking to the exact DMG 4-shade palette `#FFFFFF, #AAAAAA, #555555, #000000`.
   - **Workaround:** Use `osphoto run tools/osphoto_dmg.mjs -- snap-dmg in.png out.png`, which invokes `im.quantize(4, undefined, 0, palIm, 0)` against a fixed 4-entry DMG palette image.
2. **PSD text layers (`doc.addTextLayer`) and smooth brushes anti-alias by default:**
   - Opening a sprite in a PSD document, adding text (`doc.addTextLayer`), and calling `doc.exportFile()` emits intermediate grayscale shades (e.g., 27 shades including `RGB(250, 250, 250)`), which `gfx_assets.py` strictly rejects.
   - **Workaround:** Export PSD compositions through `osphoto run tools/osphoto_dmg.mjs -- psd-to-dmg art.psd out.png` (or run `snap-dmg` after `doc.exportFile()`).
3. **Bundled font resource bug in `osphoto pil draw --shape text --font <name>`:**
   - Passing `--font DejaVuSans-Bold` to `osphoto pil draw --shape text` fails with `Unable to load --font "DejaVuSans-Bold" (cannot open resource: DejaVuSans-Bold)` even though the error hint itself lists `DejaVuSans-Bold` and `doc.addTextLayer({ font: "DejaVuSans-Bold" })` works in the same binary.
   - **Workaround:** Omit `--font` in `pil draw` (uses the crisp non-antialiased bitmap font), pass a literal `.ttf` path, or compose text in a PSD via `doc.addTextLayer` + `psd-to-dmg`.
4. **No `--shape point` / pixel-list primitive on `osphoto pil draw`:**
   - `pil draw` supports `rect, rounded_rect, ellipse, line, polygon, text` — passing `--shape point` returns exit code 2 (`CliUsageError`).
   - **Workaround:** For single pixels via CLI use `--shape rect --coords x,y,x,y`, or use `tools/osphoto_dmg.mjs` / `osphoto run` with `im.putpixel([x, y], shade)`.
5. **No built-in retro tile-grid overlay (`8×8`, `8×16`, `2×2` metatile) or direct `1bpp`/`2bpp` codec:**
   - `osphoto` does not natively render 8×8/16×16 tile grid guides or write Game Boy `.2bpp` / TI-84 `.1bpp` directly.
   - **Workaround:** Keep `tools/gfx_assets.py` as the authoritative `2bpp <-> DMG PNG` codec, `tools/export_assets_ti84.py` as the `1bpp` TI-84 encoder, and use `tools/osphoto_dmg.mjs -- zoom-preview` for zoomed QA inspection.

---

## 3. Recommended Agentic Edit -> Rebuild Loop

```powershell
# 1. Start a persistent warm osphoto session (avoids 600ms cold boot per call)
osphoto session start --name cn --hidden --json

# 2a. Quick crisp pixel/rect edit on an extracted asset (example: Heal icon)
osphoto pil draw scratch/extracted_assets/gfx/tier1/bank6_item_icons/item_01_heal.png `
  --shape rect --coords 0,0,3,3 --fill "#000000" `
  -o scratch/extracted_assets/gfx/tier1/bank6_item_icons/item_01_heal.png `
  --session cn --json

# 2b. Or edit freely in a multi-layer PSD / GUI (`osphoto session show cn`) then snap back to exact DMG 4-shade PNG:
osphoto run tools/osphoto_dmg.mjs --session cn --json -- `
  psd-to-dmg scratch/title_edit.psd scratch/extracted_assets/gfx/tier2/bank2_title_logo/b2_title_logo.png

# 2c. Optional: generate a 4x nearest-neighbor preview for visual QA
osphoto run tools/osphoto_dmg.mjs --session cn --json -- `
  zoom-preview scratch/extracted_assets/gfx/tier2/bank2_title_logo/b2_title_logo.png scratch/title_preview_4x.png 4

# 3. Stop session when done
osphoto session stop cn --json

# 4. Rebuild full ROM with your modified + all unmodified extracted assets!
python tools/asset_workspace.py --build --assets scratch/extracted_assets --out-rom scratch/cave_noire_custom.gb
```

### Upstream `osphoto` Feature Requests (If Improving `osphoto` Itself)
If you want zero-script single-command support inside `osphoto`, adding these 3 small features
upstream would make retro console workflows 100% native:
1. `osphoto pil quantize --palette "#ffffff,#aaaaaa,#555555,#000000"` (fixed-palette quantization on CLI).
2. `osphoto pil draw --shape point` + `--antialias off` on `doc.addTextLayer`.
3. Fix bundled font lookup in `osphoto pil draw --shape text --font <bundled-name>`.
