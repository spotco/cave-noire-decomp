# Cave Noire Enhanced — WebAssembly Port (`webgame/`)

Isolated browser build of Cave Noire's portable C99 core compiled directly to
standalone WebAssembly (`cave_noire.wasm`) with `-DCAVE_NOIRE_ENHANCED=1`,
using authentic DMG tilesets, sprites, item icons, title/guild/map artwork,
English text tables, and Bank 2 PCM audio extracted from the repository.

## Build

```powershell
. E:\decomp\env.ps1
cd e:\decomp\cave-noire-decomp
python webgame/build.py
```

Outputs are written to `webgame/dist/` (using bit-exact lossless `.webp` images
for compact GitHub Pages hosting with zero `.png` files tracked in git):

- `index.html` (repo root) — entry page linking `./webgame/style.css` and `./webgame/app.js`
- `webgame/dist/cave_noire.wasm` — standalone `wasm32` C99 Enhanced core + `cn_ai` + Konami Bank 7 sound driver
- `webgame/dist/assets/` — extracted Bank 2/3/7 tables, 4 dungeon theme
  tilesets (42 metatiles each), hero sprites, all 26 monster sprites, all 31
  item icons + chest, authentic GB screens (Title/Guild/Config/Name/Map/Confirm/
  Stats/Loadout/Items/Pickups/Pause/FloorMap/Clear/GameOver), EN strings, and
  Bank 2 victory PCM WAV

## Run Locally or on GitHub Pages

```powershell
cd e:\decomp\cave-noire-decomp
python -m http.server 8080
```

Open `http://127.0.0.1:8080` in your browser, or enable **GitHub Pages -> Deploy from a branch (`master` / `(root)`)** to play directly at `https://<user>.github.io/<repo>/`.

## Controls

- **Arrow Keys / WASD**: D-Pad
- **Z / J / Space**: Game Boy **A** (Confirm / Attack / Items / Pickup)
- **X / K**: Game Boy **B** (Cancel / Wait)
- **Enter**: **START** (Start Game / In-Dungeon Pause Menu)
- **Shift / Tab**: **SELECT**
- **AUTO Mode**: Toggle `Auto·OFF/ON` in Guild Menu or Pause Menu (below `BGM·ON`).
  When ON, 15 seconds of inactivity starts/resumes the built-in WASM AI on a
  random quest at its hardest unlocked level; any user input pauses AI for 15s.
