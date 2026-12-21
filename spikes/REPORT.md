# Cesium spike report — 2026-12-21

Machine: Apple M2, 16 GB, macOS 27.3. CesiumJS 1.148.1. Scene: demo GPX every 10th point (120 points), 30 frames,
camera 600 m slant behind target, heading 45° base (per-frame bearing to point 50 m ahead), pitch −35°, FOV 60°,
target advancing 20 m/frame. Viewport 1920×1080 unless stated. Raw records: `spikes/out/runs/*.json`; summary:
`spikes/out/summary.json`; screenshots: `spikes/out/*.jpg`.

## Summary and recommended defaults
headless: True | browser_channel: "chromium" (new headless) | browser_args: ["--use-angle=metal", "--ignore-gpu-blocklist"]
cesium_version: 1.148.1 | tile_timeout_s: 30 | stable_iterations: 3
swisstopo terrainSampleLevel: 18 (= layer.json maxzoom; highest level returning heights for all 5 test points)
swisstopo vertex normals: yes, `requestVertexNormals: true` accepted, tiles load; layer.json advertises `octvertexnormals`
   (not verified through `provider.hasVertexNormals`)
google3d call (works, ion path): `await Cesium.createGooglePhotorealistic3DTileset()` with `Cesium.Ion.defaultAccessToken` set
google3d call (key path): `Cesium.GoogleMaps.defaultApiKey = key; await Cesium.createGooglePhotorealistic3DTileset()`. **Failed: HTTP 403** (see Q5)
credits selector: `.cesium-widget-credits` (text lines); imagery/data credits sit in the collapsed `.cesium-credit-textContainer`
Expected cost: ~180 ms/frame swisstopo, ~130 ms/frame cesium, ~520 ms/frame google3d (ion), all measured with variant B/D (see table).

Decision: variant B. Variant D (headed) was within noise (swisstopo mean 171 vs 182 ms, 1080×1920: 190 vs 209 ms) and needs a visible window; B is headless and fast enough. Variant A (headless shell) falls back to SwiftShader software GL, which is ~15× slower (mean 2.8 s/frame). Variant C (installed Chrome) is correct but slower (mean 220 ms).

## Measurements
WebGL renderer for every GPU run: `ANGLE (Apple, ANGLE Metal Renderer: Apple M2)`, except variant A which is
`ANGLE (Google, Vulkan … SwiftShader)`. Init = `Viewer` + terrain provider creation; "first frame" = frame 0 wall time
of `renderFrame` (includes shader compilation and first tile loads); "loaded" = frames where `tilesLoaded` held after the
stable-iteration check. Brightness = mean/std of the grey JPEG at frames 0/15/29.

| Variant | Provider | WebGL renderer | Init ms | First frame ms | Mean / p95 ms per frame | Loaded % | Brightness mean/std (f0 / f15 / f29) |
|---|---|---|---|---|---|---|---|
| A | swisstopo | SwiftShader (software) | 111 | 24088 | 2806 / 4415 | 100 | 98.5/38.3 · 95.1/34.8 · 90.2/32.0 |
| B | swisstopo | Apple M2 Metal | 129 | 1532 | 182 / 310 | 100 | 98.5/38.3 · 95.1/34.8 · 90.2/32.1 |
| C | swisstopo | Apple M2 Metal | 278 | 2824 | 220 / 250 | 100 | 98.5/38.3 · 95.1/34.8 · 90.2/32.1 |
| D | swisstopo | Apple M2 Metal (headed) | 158 | 1526 | 171 / 230 | 100 | 98.5/38.3 · 95.1/34.8 · 90.2/32.1 |
| B | swisstopo 1080×1920 | Apple M2 Metal | 155 | 1881 | 209 / 347 | 100 | 96.9/38.8 · 93.9/37.1 · 92.1/33.9 |
| D | swisstopo 1080×1920 | Apple M2 Metal (headed) | 485 | 1612 | 190 / 363 | 100 | 96.9/38.7 · 93.9/37.1 · 92.1/33.9 |
| B | swisstopo, shadows on | Apple M2 Metal | 118 | 2397 | 210 / 316 | 100 | 37.6/23.1 (f0 only) |
| A | cesium | SwiftShader (software) | 550 | 17927 | 2060 / 3521 | 100 | 87.0/39.6 · 85.4/42.5 · 83.0/45.5 |
| B | cesium | Apple M2 Metal | 474 | 1835 | 134 / 213 | 100 | 87.0/39.6 · 85.4/42.5 · 83.0/45.6 |
| C | cesium | Apple M2 Metal | 475 | 1900 | 138 / 215 | 100 | 87.0/39.6 · 85.4/42.5 · 83.0/45.6 |
| D | cesium | Apple M2 Metal (headed) | 492 | 1496 | 122 / 209 | 100 | 87.0/39.6 · 85.4/42.5 · 83.0/45.5 |
| D | google3d, ion | Apple M2 Metal (headed) | 623 | 4292 | 518 / 683 | 100 | 109.5/40.8 · 106.5/39.9 · 98.0/36.7 |
| D | google3d, key | — | — | — | failed: HTTP 403 | — | — |

Notes: `first frame` for google3d/ion is also the time to first fully loaded frame (4.6 s after flight start).
Mean iterations per frame: swisstopo ~14, cesium ~12, google3d ~28 (more render passes before `tilesLoaded` settles).
Heap (JS `usedJSHeapSize`): swisstopo 24 MB → 88–108 MB after 30 frames; cesium 25 MB → 51–55 MB; google3d 27 MB → 232 MB.

## Heights (provider height vs GPX elevation, metres)
Five points: start, 25 %, 50 %, 75 %, highest GPX point. Provider heights are as returned by sampling (sampleTerrain / sampleHeightMostDetailed), GPX value is `<ele>` (MSL).

| Point | GPX ele | swisstopo (lvl 18) | Δ swisstopo−GPX | cesium (ion world terrain) | Δ cesium−GPX | google3d (ion) | Δ google−GPX |
|---|---|---|---|---|---|---|---|
| start | 543.4 | 549.6 | +6.2 | 597.7 | +54.3 | 596.8 | +53.4 |
| 25 % | 452.4 | 488.1 | +35.7 | 544.6 | +92.2 | 555.3 | +102.9 |
| 50 % | 481.8 | 555.2 | +73.4 | 623.8 | +142.0 | 603.9 | +122.1 |
| 75 % | 613.4 | 641.0 | +27.6 | 700.9 | +87.5 | 696.4 | +83.0 |
| highest | 623.4 | 643.1 | +19.7 | 699.9 | +76.5 | 696.1 | +72.7 |

Cesium − swisstopo at the same points: +48, +57, +69, +60, +57 m. That is close to the geoid undulation near Zurich (about +48 m),
which fits cesium/ion world terrain being ellipsoidal and swisstopo being close to MSL. Google tiles agree with cesium (within
±4 m at the start point, but differ up to 19 m mid-track). The GPX offsets vary from +6 to +142 m, so the GPX `<ele>` is not a
reliable reference at this scale. Conclusion for the renderer: height the scene with the same provider's heights; use GPX
elevation for HUD values only.

## Answers to questions 1–9

**1. Defaults and expected cost.** Variant B: `headless=True`, `browser_channel="chromium"`,
`browser_args=["--use-angle=metal","--ignore-gpu-blocklist"]`, plus the three `--disable-*` throttling flags.
Expected ~180 ms/frame (swisstopo, p95 ~310 ms) and ~135 ms/frame (cesium). Frame timing excludes the JPEG screenshot.

**2. CesiumJS 1.148.1 loads** from `https://cesium.com/downloads/cesiumjs/releases/1.148.1/Build/Cesium/Cesium.js`.
`Cesium.VERSION` = `1.148.1`. Widgets CSS loaded from the same base URL. No fallback needed.

**3. cesium provider (ion world imagery, AERIAL).** Measured with the spike's ion token. `ImageryLayer.fromWorldImagery({style: AERIAL})`
serves aerial imagery (screenshot `spikes/out/cesium-D-15.jpg`; visually a standard aerial mosaic, not the swisstopo tiles).
The credit container shows `Cesium ion` logo, `Upgrade for commercial use.` and a collapsed `Data attribution`.
The imagery's own credit text does not appear in the DOM text at all (not found in the collapsed `.cesium-credit-textContainer`),
so the exact imagery credit string is not confirmed. **The "Upgrade for commercial use." line means the token is on a plan
without commercial use; this matters for the rendered videos (see Problems).**

**4. swisstopo provider.**
- `CesiumTerrainProvider.fromUrl("https://3d.geo.admin.ch/ch.swisstopo.terrain.3d/v1/", {requestVertexNormals: true})` works.
- `layer.json`: HTTP 200, `maxzoom: 18`, `minzoom: 0`, `extensions: ["metadata","octvertexnormals"]`, `format: "quantized-mesh-1.0"`,
  `available` key absent (so use `sampleTerrain(provider, level, …)`).
- Highest sample level that returns heights for all 5 test points: **18** (level 17 is equal to within 0.1 m).
- Vertex normals: accepted, tiles render with lighting; `provider.hasVertexNormals` was not logged, so this is "works, not property-verified".
- SWISSIMAGE template `https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{z}/{x}/{y}.jpeg`
  returns 200 at z14 and z18 over Zurich. Outside Switzerland it returns 400, so the imagery layer needs
  `rectangle: Rectangle.fromDegrees(5.9, 45.8, 10.6, 47.9)`. With this, the run has 0 failed responses.

**5. google3d.**
- Working call via ion (no Google key): `await Cesium.createGooglePhotorealistic3DTileset()` with
  `Cesium.Ion.defaultAccessToken` set; `viewer.scene.primitives.add(tileset)`; `globe: false`, `baseLayer: false`.
  Measured: loads, 100 % of frames `tilesLoaded`, mean 518 ms/frame, p95 683 ms, first loaded frame 4.6 s after flight start.
  Credits: `Cesium ion` logo + `Upgrade for commercial use.` (the same free-plan line as the cesium provider). A Google logo
  image was not found in the credit container; no Google data credit string was found in the DOM text.
- Key path (`Cesium.GoogleMaps.defaultApiKey = key`, no ion for the tileset): **failed: HTTP 403** from
  `tile.googleapis.com/v1/3dtiles/root.json`, then Cesium reports a minified error. The key was rejected for Photorealistic 3D
  Tiles, most likely because the API is not enabled for that Google Cloud project, the key has an HTTP-referrer restriction that
  rejects `127.0.0.1`, or billing is off. Two google3d sessions were used in total (one ion, one key); no retries.
  The key-path rows (time to first frame, ms/frame, tilesLoaded behaviour, logo) are therefore **not measured**.
- `tileset.tilesLoaded` vs `globe.tilesLoaded`: both are used in `isLoaded()` and both reached `true` within the stable-iteration check in every ion frame.
  The tileset needs more render passes than the globe (~28 vs ~14 iterations per frame).
- `sampleHeightMostDetailed` returns nothing unless `viewer.render()` runs during the call (tiles load only while rendering):
  the spike pumps `render()` every 50 ms during the sample, then takes ~6 s for 120 points.
- Viewer warns: "Only the Google geocoder can be used with Google Photorealistic 3D Tiles" (`geocode` option or
  `additionalOptions.onlyUsingWithGoogleGeocoder`). Harmless for the spike; set it in production.

**6. Heights.** See the heights table. Per provider, the offsets from the GPX ele are not constant
(swisstopo +6…+73, cesium +54…+142, google +53…+122). Cesium − swisstopo is about +48…+69 m, so world terrain is ellipsoidal
and swisstopo is close to MSL. GPX `<ele>` is not a reliable reference here.

**7. Credits.** Container: `.cesium-widget-credits`. Lines:
- cesium: `Cesium ion` logo (`Assets/Images/ion-credit.png`), `Upgrade for commercial use.`, `Data attribution` (collapsed popup).
- swisstopo: same `Cesium ion` logo (Viewer always adds it), no token line. The `© swisstopo` credit is not in the DOM text; it is probably
  in the collapsed popup, which the spike did not expand. **Gap:** verify in the next pass before shipping.
- google3d (ion): `Cesium ion` logo, `Upgrade for commercial use.`. No Google logo element found (key path not measured).
The credits must not be hidden or covered (see 03 §8).

**8. Shadows.** `globe.enableLighting = true`, `viewer.shadows = true`, `terrainShadows = ENABLED`, `shadowMap` 4096 with soft
shadows and darkness 0.35, clock at `2026-12-18T09:00:00Z`. The frame renders (screenshot `spikes/out/swisstopo-B-shadows-00.jpg`),
but the scene is much darker overall (brightness mean 37.6 vs 98.5). The sun is low in December, and the hillside
in the upper left is dark, which looks like terrain self-shadowing. The darkening is uniform, so this image alone does not prove
that cast shadows (rather than sun angle plus darkness) are working. Cost: mean 210 ms/frame vs 182 ms without lighting
(p95 316 vs 310), so roughly +30 ms mean, on the edge of noise. `atmosphere.dynamicLighting` exists in 1.148.1 (the flag was set).

**9. Anything surprising.**
- Variant A (headless shell) falls back to SwiftShader software GL: 24 s first frame, 2.8 s/frame mean. Do not use it.
- Browser console: only "Failed to load resource" messages (before the fixes below). No `pageerror`, no CORS issues, no worker errors.
- Memory: google3d heap grew 27 → 232 MB over 30 frames (tile cache, expected with `tileCacheSize` 1000); cesium 25 → ~53 MB; swisstopo 24 → ~90–108 MB. Not a leak verdict, since only 30 frames were run; a 1,800-frame run is needed.
- Secret hygiene: the Google key appeared in the URL of a recorded failed response. Scrubbed from `spikes/out`, and the script now redacts `key=` from URLs and console text. Verified 0 hits for the ion token and Google key in `spikes/`.

## Screenshots (spikes/out/)
- swisstopo: `swisstopo-{A,B,C,D}-{00,15,29}.jpg`, `swisstopo-B-1080x1920-{00,15,29}.jpg`, `swisstopo-D-1080x1920-{00,15,29}.jpg`, `swisstopo-B-shadows-00.jpg`
- cesium: `cesium-{A,B,C,D}-{00,15,29}.jpg`
- google3d (ion): `google3d-ion-D-{00,15,29}.jpg`

## Problems and workarounds
- The ion token is on a plan that shows `Upgrade for commercial use.` in the credits. Before any commercial video is rendered with the
  cesium or google3d providers, the licence for this token must be checked and the credit line will stay on screen.
- swissimage tiles return 400 outside Switzerland: fixed with a Swiss `rectangle` on the imagery provider.
- Favicon 404: fixed with `<link rel="icon" href="data:,">`.
- google3d sampling needs render passes: fixed by pumping `render()` during `sampleHeightMostDetailed`.
- A hang on the first google3d attempt was caused by that same missing render pump; a 60 s / 120 s JS timeout now records any stall as an error.
- The per-run guard in the driver is 180 s (`RUN_TIMEOUT_S`); a run that exceeds it is killed (process group) and recorded as "hang".
- Not measured: `provider.hasVertexNormals` (layer.json advertises normals), the swisstopo `© swisstopo` text, the google3d key path,
  the cesium imagery credit string, and a 1,800-frame memory test.
