# WP-01 — Cesium headless rendering spike

**Wave 0 · runs in parallel with WP-00 · its findings gate WP-06 and WP-17**

## Goal
Prove on this Mac (Apple M2, macOS 27, Metal 4) that CesiumJS frames can be rendered and captured from Python for
all three providers, and **measure** what the production renderer needs: which browser mode uses the GPU, time per
frame, how tile-loading detection behaves, how heights are sampled per provider, and the exact API forms of the
pinned Cesium version. This is throw-away code; the deliverable is `spikes/REPORT.md`.

## Files you own
`spikes/cesium_spike.py`, `spikes/web/index.html`, `spikes/web/spike.js`, `spikes/REPORT.md`, `spikes/out/**`
(git-ignored screenshots).

## Environment
WP-00 builds the project environment at the same time, so do **not** use the project env. Run:
```bash
uv run --no-project --with playwright --with python-dotenv python spikes/cesium_spike.py --help
```
If Playwright reports a missing browser revision:
`uv run --no-project --with playwright playwright install chromium chromium-headless-shell`.
Tokens: load `.env` with `dotenv_values(".env")`; use `CESIUM_ION_TOKEN` (and `GOOGLE_MAPS_API_KEY` if present).
Never print or write token values. Without `CESIUM_ION_TOKEN`, run only `swisstopo` and say so in the report.

## Test scene
Read the demo GPX (`demo.gpx`) with `xml.etree` (stdlib): take every 10th point. Camera: 600 m
slant range behind the first point, heading 45°, pitch −35°, FOV 60°. "Flight": 30 frames, the target advances
along the track 20 m per frame; heading = bearing to the point 50 m ahead. Draw the track as a simple
`PolylineGeometry` primitive (accent orange, 6 px, heights = sampled surface + 3 m) and a marker point. Viewport
1920×1080 unless stated.

## Matrix to measure

| Variant | Launch |
|---|---|
| A | `headless=True`, no channel (Playwright headless shell), no extra args |
| B | `headless=True`, `channel="chromium"` (new headless), args `--use-angle=metal --ignore-gpu-blocklist` |
| C | `headless=True`, `channel="chrome"` (installed Google Chrome), same args as B |
| D | `headless=False`, no channel, args `--use-angle=metal` (headed; window may appear) |

All variants add `--disable-background-timer-throttling --disable-renderer-backgrounding
--disable-backgrounding-occluded-windows`. For each variant × provider (`cesium`, `swisstopo`; `google3d` only in the
fastest GPU variant and at most 2 sessions in total, to protect the monthly quota), record:
1. WebGL vendor/renderer via `WEBGL_debug_renderer_info` (GPU "Apple M2" via ANGLE/Metal, or SwiftShader?).
2. Viewer init time; first fully loaded frame time; mean and p95 ms per frame over the 30-frame flight; how many
   frames hit `tilesLoaded` before the 30 s timeout; iterations per frame.
3. A screenshot of frames 0, 15 and 29 → `spikes/out/<provider>-<variant>-NN.jpg`; mean brightness and standard
   deviation (computed in Python from the JPEG bytes with Pillow if available, else from a JS canvas readback) to
   catch black or blank frames.
4. Viewport 1080×1920 once in the best variant (vertical format; verify headed mode also works when the viewport is
   taller than the screen).

## Questions the report must answer
1. Which variant should be the default (`headless`, `browser_channel`, `browser_args`)? Expected ms per frame?
2. Does CesiumJS **1.148.1** load from `https://cesium.com/downloads/cesiumjs/releases/1.148.1/Build/Cesium/Cesium.js`?
   If not, which latest version does? (Report `Cesium.VERSION`.)
3. `cesium` provider: which imagery does `ImageryLayer.fromWorldImagery({style: IonWorldImageryStyle.AERIAL})` serve
   now (Bing or something else)? Copy the credit text.
4. `swisstopo`: does `CesiumTerrainProvider.fromUrl("https://3d.geo.admin.ch/ch.swisstopo.terrain.3d/v1/")` work?
   Fetch its `layer.json` and report `maxzoom`, `extensions` (vertex normals?) and whether `available` is present.
   Which `sampleTerrain(provider, level, …)` level is the highest that returns heights at the demo track? Does
   `requestVertexNormals: true` work? Does the SWISSIMAGE template
   `https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{z}/{x}/{y}.jpeg` load?
5. `google3d`: the working call form of `createGooglePhotorealistic3DTileset` in the pinned version (via ion, no
   Google key), and whether `tileset.tilesLoaded` behaves like `globe.tilesLoaded`.
6. Heights at 5 track points (start, 25 %, 50 %, 75 %, highest point) per provider, next to the GPX elevation (MSL):
   are provider heights ellipsoidal (≈ +45…50 m vs GPX near Zurich) or orthometric (≈ 0)?
7. Credits: CSS selector of the on-screen credit container and its text per provider; is the Google logo visible?
8. Does `globe.enableLighting` + `viewer.shadows` + `terrainShadows = ShadowMode.ENABLED` with
   `clock.currentTime = 2026-12-18T09:00:00Z` render visible terrain shadows (one screenshot), and what does it
   cost per frame?
9. Anything surprising: console errors, CORS issues, worker loading, memory growth over 30 frames.

## REPORT.md template
```
# Cesium spike report — <date>
## Summary and recommended defaults
headless: … | browser_channel: default/chromium/chrome | browser_args: [...]
cesium_version: … | tile_timeout_s: … | stable_iterations: …
swisstopo terrainSampleLevel: … | swisstopo vertex normals: yes/no
google3d call: `await Cesium.createGooglePhotorealistic3DTileset(...)`
credits selector: `...`
## Measurements (table: variant × provider → WebGL renderer, init ms, first frame ms, mean/p95 ms, loaded %, brightness)
## Heights (table)
## Answers to questions 1–9
## Screenshots (list of files in spikes/out/)
## Problems and workarounds
```

## Verify
`uv run --no-project --with playwright --with python-dotenv python spikes/cesium_spike.py --provider all --variant all`
finishes; `spikes/REPORT.md` answers every question with measured numbers. Running twice gives similar numbers.

## Time box
About 60 minutes of agent work. If a variant hangs, kill it after 120 s, record "hangs", and move on.

## Pitfalls
* Use `useDefaultRenderLoop: false` and `preserveDrawingBuffer: true`; call `viewer.render()` in the wait loop and
  yield with `setTimeout`, otherwise tiles never arrive (see 03-cesium-js-api.md §6).
* `Cartesian3.fromDegrees(lon, lat, h)`: lon first.
* Serve the page over `http://127.0.0.1` (Python `http.server` in a thread), not `file://`.
* google3d must not load Bing imagery (`baseLayer: false`, `globe: false`).
