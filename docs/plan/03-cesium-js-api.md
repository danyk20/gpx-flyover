# 03 — Python ↔ browser contract (CesiumJS renderer)

Owners: WP-06 (core) and WP-17 (scene features). Gate G0 (2026-12-21) confirmed or replaced the open values from the
spike report (`spikes/REPORT.md`); they are marked "G0" with what was measured.

## 1. Moving parts

```
CesiumRenderer (Python, Playwright sync API)
  ├─ StaticServer ── serves src/gpxflyover/render/cesium/web/ on http://127.0.0.1:<free port>/
  ├─ Chromium (new headless mode, GPU via ANGLE; G0) ── viewport = output size, device_scale_factor = 1
  └─ page: index.html?v=<cesium_version>
        ├─ loads https://cesium.com/downloads/cesiumjs/releases/<v>/Build/Cesium/Cesium.js + Widgets/widgets.css
        └─ loads app.js → defines window.gpxfly, then sets window.gpxflyReady = true
```

* Secrets (ion token, Google key) go in **only** through `gpxfly.init(cfg)` (`page.evaluate`), never in URLs,
  logs or files.
* All angles cross the boundary in **degrees**; JS converts to radians. Heights in metres (renderer height frame).
  Positions are `{lon, lat, h}` (Cesium order: `Cartesian3.fromDegrees(lon, lat, h)`).
* Browser console messages go to Python logging (`page.on("console")`); `page.on("pageerror")` raises in Python.

## 2. Python side (WP-06)

```python
# open()
server = StaticServer(WEB_DIR).start()
pw = sync_playwright().start()
args = [*cfg.browser_args,                                   # G0 default (macOS): ["--use-angle=metal", "--ignore-gpu-blocklist"]
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "--disable-backgrounding-occluded-windows"]
launch = {"headless": cfg.headless, "args": args}            # G0: headless works on the GPU with channel "chromium"
if cfg.browser_channel != "default":                         # "default" headless = headless shell = SwiftShader (slow)
    launch["channel"] = cfg.browser_channel                  # "chromium" = new headless mode, "chrome" = installed Chrome
viewport = {"width": W, "height": H}
if cfg.persistent_cache and cfg.provider != "google3d":     # Google tiles must not be cached across runs
    ctx = pw.chromium.launch_persistent_context(str(cache_dir / "chromium-profile"), viewport=viewport,
                                                device_scale_factor=1, **launch)
else:
    ctx = pw.chromium.launch(**launch).new_context(viewport=viewport, device_scale_factor=1)
page = ctx.new_page()
page.goto(f"{server.url}index.html?v={cfg.cesium_version}")
page.wait_for_function("window.gpxflyReady === true || !!window.gpxflyError", timeout=60_000)
info = page.evaluate("cfg => window.gpxfly.init(cfg)", build_init_config(...))

# render_frame()
stats = page.evaluate("([f, o]) => window.gpxfly.renderFrame(f, o)", [frame_json, opts_json])
jpeg = page.screenshot(type="jpeg", quality=jpeg_quality)   # captures canvas + DOM credits
tmp = out_path.with_suffix(out_path.suffix + ".tmp"); tmp.write_bytes(jpeg); os.replace(tmp, out_path)
```

`sample_heights` sends batches (1,000 points for terrain providers, 200 for `google3d`), converts `null` to NaN, then
fills NaN from the nearest valid neighbour (all NaN → `ProviderError`).

Secrets in logs: console messages and any logged URL go through a redaction helper that replaces the values of
`key=`, `access_token=` and `token=` query parameters with `***` (G0: a failed Google request URL carried the key).

## 3. JavaScript API (`window.gpxfly`)

### `init(cfg) → Promise<{ok, cesiumVersion, webgl: {vendor, renderer}, provider, coarseParentFilter}>`

`coarseParentFilter` is `true` when the google3d coarse-tile filter (§9, 12) is installed, `false` when this Cesium
build lacks the internals it needs (Python then warns), and `null` for the other providers.

```json
{
  "provider": "cesium | swisstopo | google3d",
  "ionToken": "… or null",
  "googleKey": "… or null",
  "width": 1920, "height": 1080, "scale": 1.0,
  "quality": {"globeSse": 2.0, "tilesetSse": 16.0, "msaa": 4, "fxaa": true, "tileCacheSize": 1000},
  "lighting": {"enable": true, "shadows": true, "terrainShading": false},
  "terrainSampleLevel": null,
  "style": {"trackWidthPx": 6, "restColor": [255, 255, 255, 120], "accentColor": [255, 107, 53, 255],
            "markerSizePx": 16, "showRemaining": true},
  "debug": false
}
```
`scale` = min(width, height) / 1080 (multiply pixel sizes by it). `terrainSampleLevel` is null except for
`swisstopo`, where it is **18** (G0: `layer.json` maxzoom; level 17 agrees within 0.1 m). `ionToken` is sent for
`cesium`, and for `google3d` when `renderer.google_tiles_via == "ion"`; `googleKey` only when it is `"key"`. With
`"key"`, `ionToken` is sent too when `CESIUM_ION_TOKEN` is set, only for `sampleGroundHeights(…, "world")`; the
tiles always load with the key.
Throws on failure (Python wraps it in `ProviderError`).

### `sampleHeights(points) → Promise<(number|null)[]>`
`points` = `[[lon, lat], …]`. Same length and order as the input; `null` where sampling failed.

### `sampleGroundHeights(points, source) → Promise<(number|null)[] | null>`
Heights of a bare-ground model, which google3d's photo mesh is not (it holds tree crowns and roofs). `source`
`"swisstopo"`: swisstopo's terrain at level 18 (about mean sea level); `"world"`: Cesium World Terrain, most detailed
(ellipsoidal). Each model is created on first use and kept; Python lines its heights up with the mesh. Answers `null`
for `"world"` without an ion token. The first swisstopo answer adds a static on-screen credit "© swisstopo" (the
credits shown change at the next rendered frame).

### `loadScene(scene) → Promise<{ok, vertices}>`
```json
{
  "track": {"lon": [], "lat": [], "h": [], "segment": [], "colors": [[r, g, b, a], …] | null},
  "labels": [{"id": 0, "name": "Uetliberg", "kind": "peak", "lon": 8.49, "lat": 47.35, "h": 871.0, "ele": 869}],
  "photos": [{"id": 0, "lon": 8.45, "lat": 47.37, "h": 560.0, "thumb": "data:image/png;base64,…"}],
  "startUtc": "2026-12-18T08:53:46Z"
}
```
WP-06 implements `track` only; WP-17 adds `labels` and `photos` (WP-06 ignores those keys).

### `renderFrame(frame, opts) → Promise<{ok, iterations, tilesLoaded, ms, cameraMoved, coarseTilesDropped}>`

`cameraMoved` is true when the camera ended the wait loop away from the pose `setCamera` gave it (more than 1 cm or
1 µrad); Python treats such a frame as incomplete and renders it again. `coarseTilesDropped` is the number of tiles
the coarse-tile filter left out of the last traversal (debug log only).
```json
frame = {"index": 12,
         "camera": {"lon": 8.44, "lat": 47.36, "h": 980.0, "heading": 35.0, "pitch": -32.0, "roll": 0, "fov": 60},
         "progressIndex": 431, "marker": {"lon": 8.45, "lat": 47.37, "h": 561.2},
         "utc": "2026-12-18T09:12:03Z", "visiblePhotos": [0]}
opts  = {"timeoutMs": 30000, "stableIterations": 3}
```

### `credits() → string[]`
Text lines of every credit shown in the frame: the on-screen container `.cesium-widget-credits` (G0: confirmed)
plus the data-attribution list that §8 makes visible, de-duplicated, logos as their alt/title text.

## 4. Viewer setup (common, WP-06)

```js
const viewer = new Cesium.Viewer("cesiumContainer", {
  terrainProvider,                       // per provider, see §5 (omit for google3d)
  baseLayer,                             // ImageryLayer, or false for google3d
  globe: provider === "google3d" ? false : undefined,
  animation: false, timeline: false, baseLayerPicker: false, geocoder: false, homeButton: false,
  sceneModePicker: false, navigationHelpButton: false, fullscreenButton: false, infoBox: false,
  selectionIndicator: false, projectionPicker: false,
  useDefaultRenderLoop: false,           // we call viewer.render() ourselves
  requestRenderMode: false, shouldAnimate: false,
  contextOptions: { webgl: { preserveDrawingBuffer: true, alpha: false } },
  msaaSamples: cfg.quality.msaa,
});
viewer.useBrowserRecommendedResolution = false;
viewer.resolutionScale = 1.0;
viewer.scene.screenSpaceCameraController.enableInputs = false;
viewer.scene.postProcessStages.fxaa.enabled = cfg.quality.fxaa;
if (viewer.scene.globe) {
  const g = viewer.scene.globe;
  g.depthTestAgainstTerrain = true;
  g.maximumScreenSpaceError = cfg.quality.globeSse;
  g.tileCacheSize = cfg.quality.tileCacheSize;
  g.preloadSiblings = true;
}
```

## 5. Providers

| Provider | Terrain | Imagery / tiles | Height sampling | Credits shown |
|---|---|---|---|---|
| `cesium` | `await Cesium.createWorldTerrainAsync({requestVertexNormals: true, requestWaterMask: true})` | `Cesium.ImageryLayer.fromWorldImagery({style: Cesium.IonWorldImageryStyle.AERIAL})` (G0: serves aerial imagery with the ion token) | `Cesium.sampleTerrainMostDetailed(terrainProvider, cartographics)` | Cesium ion logo + imagery data credits (§8) |
| `swisstopo` | `await Cesium.CesiumTerrainProvider.fromUrl("https://3d.geo.admin.ch/ch.swisstopo.terrain.3d/v1/", {requestVertexNormals: true, credit: new Cesium.Credit("© swisstopo", true)})` (G0: `layer.json` 200, maxzoom 18, `octvertexnormals`) | `new Cesium.ImageryLayer(new Cesium.UrlTemplateImageryProvider({url: "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{z}/{x}/{y}.jpeg", maximumLevel: 20, rectangle: Cesium.Rectangle.fromDegrees(5.9, 45.8, 10.6, 47.9), credit: new Cesium.Credit("© swisstopo", true)}))` (G0: tiles outside Switzerland return HTTP 400, hence the rectangle); `globe.baseColor = Cesium.Color.fromCssColorString("#3a4236")` so land outside it is muted, not blue | `layer.json` has no `available` list, so `Cesium.sampleTerrain(terrainProvider, cfg.terrainSampleLevel, cartographics)` with level 18 (G0) | © swisstopo, on screen |
| `google3d` | none (`globe: false`) | ion path (default; `ionToken` set, `googleKey` null): `Cesium.Ion.defaultAccessToken = ionToken`, then `const tileset = await Cesium.createGooglePhotorealistic3DTileset(…)` with `onlyUsingWithGoogleGeocoder: true` and `showCreditsOnScreen: true` placed as the 1.148.1 reference docs specify (G0: the no-argument call works; without the geocoder flag Cesium warns). Key path (`googleKey` set): `Cesium.GoogleMaps.defaultApiKey = googleKey` before the same call (G0: HTTP 403 with the current key). Then `viewer.scene.primitives.add(tileset)`, `tileset.maximumScreenSpaceError = cfg.quality.tilesetSse` | `await viewer.scene.sampleHeightMostDetailed(cartographics)` while `viewer.render()` is pumped every 50 ms, 120 s timeout per batch (G0: without the pump it never resolves) | Google Maps logo (G0: seen in the frame) + data providers (§8) |

Never mix: `google3d` loads no Bing/ion imagery; `swisstopo` loads no ion imagery. `Cesium.Ion.defaultAccessToken`
is set only when `ionToken` is not null. Python `check_coverage` rejects `swisstopo` outside `SWISS_BBOX`.

## 6. Frame loop (WP-06)

```js
async function renderFrame(f, o) {
  const t0 = performance.now();
  setCamera(f.camera);                 // frustum.fov + camera.setView (degrees → radians)
  setProgress(f.progressIndex, f.marker);
  setTime(f.utc);                      // viewer.clock.currentTime = JulianDate.fromIso8601(f.utc) when not null
  setPhotoPins(f.visiblePhotos || []); // WP-17; no-op in WP-06
  let stable = 0, it = 0;
  for (;;) {
    viewer.render(); it++;
    stable = isLoaded() ? stable + 1 : 0;
    if (stable >= o.stableIterations || performance.now() - t0 > o.timeoutMs) break;
    await new Promise(r => setTimeout(r, stable > 0 ? 0 : 15));   // let tile requests complete
  }
  return { ok: true, iterations: it, tilesLoaded: stable >= o.stableIterations, ms: performance.now() - t0 };
}
function isLoaded() {
  const g = viewer.scene.globe;
  return (!g || !g.show || g.tilesLoaded) && (!state.tileset || state.tileset.tilesLoaded);
}
function setCamera(c) {
  viewer.camera.frustum.fov = Cesium.Math.toRadians(c.fov);
  viewer.camera.setView({
    destination: Cesium.Cartesian3.fromDegrees(c.lon, c.lat, c.h),
    orientation: { heading: Cesium.Math.toRadians(c.heading), pitch: Cesium.Math.toRadians(c.pitch),
                   roll: Cesium.Math.toRadians(c.roll || 0) },
  });
}
```
Python then screenshots immediately; nothing re-renders in between because the default render loop is off.

## 7. Scene drawing

### Core (WP-06)
* **Remaining track:** built once in `loadScene`. One `Cesium.Primitive` per segment with
  `PolylineGeometry({positions, width: style.trackWidthPx * 0.8 * scale, arcType: Cesium.ArcType.NONE})`,
  appearance `PolylineMaterialAppearance` with a `Color` material (`restColor`), and the same appearance at
  alpha 0.35 as `depthFailAppearance`, so hidden parts show through faintly. Skipped if `showRemaining` is false.
* **Travelled track:** rebuilt each frame when `progressIndex` or the marker changed: vertices `0..progressIndex`
  of each segment the athlete has reached, plus the marker position at the end. `new Cesium.Primitive({…,
  asynchronous: false})` so it is ready in the same `render()`; the old one is removed with
  `scene.primitives.remove(old)`, which also destroys it. WP-06 uses the solid accent colour (`PolylineMaterialAppearance`)
  and the same appearance at alpha 0.5 as `depthFailAppearance`, so the line stays visible behind trees and ridges
  (G0: on `google3d` the line dipped under tree canopies; heights are therefore sampled at every track vertex, never
  a subset).
* **Marker:** a `PointPrimitiveCollection` with two points (halo: size × 2.2, accent at alpha 0.35; core: accent,
  white outline 3 px), both `disableDepthTestDistance: Number.POSITIVE_INFINITY`. Position updated each frame.

### Features (WP-17)
* **Coloured travelled track:** when `track.colors` is set, the travelled primitive uses
  `PolylineGeometry({…, colors, colorsPerVertex: true, vertexFormat: Cesium.PolylineColorAppearance.VERTEX_FORMAT})`
  with `PolylineColorAppearance`. Its `depthFailAppearance` is a `PolylineColorAppearance` whose fragment shader
  halves the alpha (`FADED_COLOR_FS`), so the parts hidden under trees and roofs keep their colours, faded.
* **Sun and shadows (G3):** `lighting.enable` false → `viewer.shadows = false`, `globe.enableLighting = false`.
  Otherwise the atmosphere is lit by the sun (`scene.atmosphere.dynamicLighting =
  Cesium.DynamicAtmosphereLightingType.SUNLIGHT`; G0: exists in 1.148.1) and, with a globe:
  `globe.enableLighting = true` with relief strength `globe.lambertDiffuseMultiplier` / `globe.vertexShadowDarkness`
  = 3.5 / 0.45 (soft: flat sunlit ground keeps its photographed light, slopes facing away from the sun darken to
  45 % at most) or Cesium's defaults 0.9 / 0.3 when `lighting.terrainShading`; `viewer.shadows = lighting.shadows`
  and, when on, `viewer.terrainShadows = Cesium.ShadowMode.ENABLED`, `shadowMap.softShadows = true`,
  `shadowMap.size = 4096`, `shadowMap.darkness = 0.8`, `shadowMap.maximumDistance = 10000`.
  G3 measurements (WP-17 test frame, 2026-12-18T09:00Z, sun 12° high, unlit mean grey 76.5): terrain that casts
  shadows is always Lambert-shaded by Cesium with the globe's two parameters, even with `enableLighting` off, so
  Cesium's defaults gave 36.6 and 26.4 with cast shadows at darkness 0.6; the soft relief gives 72.9, and 60.7
  (79 %) with cast shadows at darkness 0.8. With the terrain only receiving shadows (`RECEIVE_ONLY`), the default
  sun left the terrain unchanged. Below the Eiger north face at 12:00Z (unlit 78.0): 66.9 relief, 63.1 with cast
  shadows. Cast shadows cost 0.27 → 0.31 s per 1080p frame and showed no frame-to-frame shimmer.
  `google3d` (`globe: false`; `viewer.terrainShadows` would throw): the photogrammetry already holds its light and
  shadows, so `viewer.shadows = false` and only the sky follows the sun.
  The sun follows `frame.utc`, which Python computes from `lighting.mode` (`pipeline.lighting_utc`).
* **Labels:** `LabelCollection`; text `"▲ Uetliberg 869 m"` for peaks, plain names otherwise; font
  `` `600 ${Math.round(26 * scale)}px "Helvetica Neue", Helvetica, Arial, sans-serif` ``; `FILL_AND_OUTLINE` (white fill,
  black outline alpha 0.75, outline width 4); position at `h + 60 m`, with a thin pole (`PolylineCollection`, white
  alpha 0.6) down to `h`; `distanceDisplayCondition(0, 15000)`, `scaleByDistance(1000, 1.0, 15000, 0.55)`,
  `translucencyByDistance(10000, 1.0, 15000, 0.0)`; depth-tested so ridges hide labels behind them.
* **Photo pins:** `BillboardCollection`; image = the photo's round thumbnail (`thumb` data URL from Python), size
  48 px × `scale` (× 1.6 while the photo is in `visiblePhotos`), at `h + 25 m` with a pole, `disableDepthTestDistance:
  5000`. All pins are always shown; `visiblePhotos` only marks the active one (enlarged). `isLoaded()` also waits
  until every pin image is ready.

## 8. Credits and layout

`index.html` styles `.cesium-widget-credits` (G0: confirmed) as a compact block at the bottom-left
(`left: 10px; bottom: 8px; font: 12px/1.3 Helvetica, Arial, sans-serif; text-shadow: 0 0 3px #000`). HUD layouts keep
`LayoutSpec.attribution_zone` free. Credits must never be hidden or covered (Cesium ion, Google and swisstopo terms).

G3 prep: the credits scale with the frame and wrap inside the attribution zone. Both containers get
`zoom: var(--credit-scale)` (Chromium's CSS `zoom` scales fonts, offsets and logo images alike), and `#dataCredits`
gets `max-width: var(--credit-max-width)`. In `init`, `app.js` sets on `document.documentElement`:
`--credit-scale = min(width, height) / 1080` and `--credit-max-width = (f · width) / scale − 20` px with `f = 0.41`
when `width > 1.2 · height` (landscape) and `f = 1.0` otherwise, so the block is at most `f · width − 10·scale` px
wide on screen. At a 1080 px short side the block is then about 15.6 px per line plus 30 px for the logo row; the
layouts' zones (WP-16) hold 8 lines.

G0 found that the container shows only logos (Cesium ion; Google Maps on `google3d`), lines such as
`Upgrade for commercial use.` (an ion token on the free plan) and a `Data attribution` link. Credits created without
`showOnScreen` (imagery and terrain data credits, tileset data providers) sit only in that collapsed list, which a
video never shows. So:
* Our own credits are on-screen credits: `new Cesium.Credit("© swisstopo", true)`; the Google tileset gets
  `showCreditsOnScreen: true` (§5).
* Whatever still lands only in the collapsed list is mirrored on screen: after the last `render()` of each frame,
  `app.js` copies the text of its items (Cesium refills that list every frame even while it is closed; confirm on
  1.148.1 and use the public `viewer.creditDisplay` where it offers this) into `<div id="dataCredits">`, styled like
  the container and placed directly above it. Duplicates of on-screen lines are dropped.
* WP-06 checks this per provider with a rendered frame: swisstopo shows `© swisstopo`; cesium shows the imagery data
  provider; google3d shows the Google Maps logo and the data providers. `credits()` returns both blocks' lines.

## 9. Pitfalls for implementers

1. `Cartesian3.fromDegrees(lon, lat, h)`: **lon first**.
2. Keep `useDefaultRenderLoop: false` and `preserveDrawingBuffer: true`, or screenshots come out black or stale.
3. `sampleTerrainMostDetailed` needs tile availability; swisstopo has none, so use `sampleTerrain(provider, level, …)`.
4. `globe.tilesLoaded` stays false while imagery is loading; that is intended. Never treat a timeout as an error:
   report `tilesLoaded: false` and let Python log it and re-render such frames in a repair pass.
5. Create primitives with `asynchronous: false`, otherwise they appear one or more frames late.
6. Remove old primitives (`scene.primitives.remove`) to avoid GPU memory growth over 1,800 frames.
7. API differences between Cesium versions: check `Cesium.VERSION` and the reference docs of the pinned version
   (`https://cesium.com/learn/cesiumjs/ref-doc/`) instead of guessing.
8. Playwright's default headless browser (the headless shell) renders WebGL in software: G0 measured SwiftShader at
   2.8 s per frame and a 24 s first frame. Use `channel: "chromium"` (the default config); `open()` warns on
   "SwiftShader".
9. `google3d` tiles load only while the scene renders. Anything that waits for tiles outside `renderFrame` (height
   sampling) must pump `viewer.render()`.
10. The JS heap grows with the tile cache (G0, 30 frames: google3d 27 → 232 MB, swisstopo 24 → 108 MB, cesium
    25 → 55 MB). The renderer watches it and recycles the page when it gets too big (WP-06).
11. Never log `cfg.ionToken` or `cfg.googleKey`, and never log a URL or console line unredacted: Google request URLs
    carry `key=` (§2).
12. With REPLACE refinement, CesiumJS draws a tile whose screen-space error is too large when none of its children
    is visible. Google Photorealistic 3D Tiles have coarse parents with geometry outside their children's bounding
    volumes; with the camera inside such a parent's box, its low-detail mesh covered the real surface (flat colour,
    track drawn as hidden, labels gone; G5 demo frames 1363-1370). `installCoarseParentFilter` wraps
    `Cesium3DTilesetBaseTraversal.selectTiles` and removes those tiles from `state.tileset`'s selection. It relies
    on Cesium internals (`_selectedTiles`, `_screenSpaceError`, `_visible`): re-run
    `test_coarse_parent_of_out_of_view_children_is_not_drawn` after every Cesium upgrade.
13. `screenSpaceCameraController.enableCollisionDetection` stays false. With it on, Cesium lifts the camera above
    whatever surface it finds at its position on every render, even with inputs disabled, so a tile still loading
    could move a scripted camera in the middle of the wait loop.
