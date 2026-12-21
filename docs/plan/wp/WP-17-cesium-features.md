# WP-17 — Cesium scene features: coloured track, sun and shadows, labels, photo pins

**Wave 3 · needs WP-06 (renderer core), WP-13 (`load_photo_image`), WP-09 (`camera_position` for tests)**

## Goal
Turn the plain WP-06 scene into the finished look: the travelled track coloured per vertex (speed, HR, grade or
elevation), the real sun with terrain shadows at the activity's date and time, OSM peak and place labels on poles,
and round photo pins. Everything WP-06 built must keep working.

## Read first
`docs/plan/03-cesium-js-api.md` §3, §6 and §7 "Features" (your contract), then the current `renderer.py`, `app.js`
and `index.html` written by WP-06, and `spikes/REPORT.md` for version-specific API notes.

## Files you own (handed over from WP-06)
`src/gpxflyover/render/cesium/renderer.py`, `src/gpxflyover/render/cesium/web/app.js`,
`src/gpxflyover/render/cesium/web/index.html`, `tests/test_cesium_features.py`.
`tests/test_cesium_renderer.py` stays WP-06's; it must still pass unchanged.

## Python (`renderer.py`)
Move payload building into private module-level helpers (tests import them):
* `_thumb_data_url(path: Path, px: int) -> str` — `load_photo_image(path, 2 * px, 2 * px)` → centre-crop to a square
  → resize to `px × px` (LANCZOS) → circular alpha mask drawn at 4× size and downsampled (smooth edge) → white ring
  of `max(2, px // 16)` px → PNG → `"data:image/png;base64," + b64`. Any exception (missing or broken file) →
  log a warning and return the same kind of image made from an orange disc `(255, 107, 53)`, so a pin always exists.
* `_scene_payload(scene: SceneSpec, thumb_px: int) -> dict` — the `loadScene` JSON of 03 §3:
  * `track`: lon/lat rounded to 7 decimals, h to 2, `segment` as ints, `colors` as lists of 4 ints or `None`.
  * `labels`: `{"id": i, "name", "kind", "lon", "lat", "h": label_heights_m[i], "ele": round(ele_m) or None}`.
    `labels` present but `label_heights_m` is None or of the wrong length → warning, send `[]`.
  * `photos`: pin position = the track vertex `scene.lat/lon[photo.point_index]`, `h = photo_heights_m[i]`,
    `thumb = _thumb_data_url(photo.path, thumb_px)`. Same rule as labels for missing heights.
  * `startUtc`: `"%Y-%m-%dT%H:%M:%SZ"` or `None`. Plain Python types only (no numpy scalars).
* `_frame_payload(spec: FrameRenderSpec) -> dict` — the frame JSON of 03 §3, including
  `"visiblePhotos": list(spec.visible_photos)`.
* `load_scene` uses `_scene_payload(scene, thumb_px=round(96 * min(width, height) / 1080))`; `render_frame` uses
  `_frame_payload`. No public signature changes.

## JavaScript (`app.js`)
Implement 03 §7 "Features". Keep `state` as the single state object, add `state.labels`, `state.labelPoles`,
`state.pins`, `state.pinPoles`, `state.colors`.
1. **Coloured travelled track.** If `scene.track.colors` is set, `buildTravelled` uses `PolylineGeometry({positions,
   width, colors, colorsPerVertex: true, arcType: Cesium.ArcType.NONE, vertexFormat:
   Cesium.PolylineColorAppearance.VERTEX_FORMAT})` with `new Cesium.PolylineColorAppearance()`. Colours are
   `Cesium.Color.fromBytes(r, g, b, a)`. The extra end vertex at the marker takes the colour of `progressIndex`.
   Keep the depth-fail appearance only if it works with this vertex format (try it; if Cesium throws, leave it off
   for the travelled line and note this in your report).
2. **Sun and shadows** (`applyLighting(cfg.lighting)` in `init`): exactly 03 §7 plus
   `viewer.shadowMap.maximumDistance = 10000.0`. `setTime(utc)` already sets the clock; also set
   `viewer.clock.shouldAnimate = false` so time never advances by itself. With `lighting.enable` false:
   `globe.enableLighting = false`, no shadows, atmosphere default. `globe.enableLighting` is true only when
   `lighting.terrainShading` is also true (G0: shading by sun angle made a December frame 2.6× darker).
3. **Labels** (`buildLabels(scene.labels)` in `loadScene`): 03 §7. Text: peaks and saddles
   `` `▲ ${name}${ele != null ? " " + ele + " m" : ""}` ``, others the plain name. `horizontalOrigin: CENTER`,
   `verticalOrigin: BOTTOM`, position `h + 60`, pole from `h` to `h + 58` (width `1.5 * scale`).
4. **Photo pins** (`buildPhotoPins(scene.photos)` in `loadScene`): 03 §7. All pins are always shown;
   `setPhotoPins(ids)` sets width and height to `48 * scale * (ids.includes(pin.id) ? 1.6 : 1)` for each pin.
   `verticalOrigin: CENTER` at `h + 25`, pole from `h` to `h + 25 − pinSize/2` metres-ish (a fixed `h + 18` is fine).
5. **Loading.** `isLoaded()` also requires every pin billboard to be ready (`billboard.ready` in the pinned version;
   if that property does not exist, `await` an `Image.decode()` of each data URL inside `loadScene` before adding the
   billboard and render twice after `loadScene`). Check the pinned version's reference docs, do not guess.
6. Remove and rebuild label, pole and pin collections if `loadScene` is called twice.
7. **Credits scale with the frame (G3 prep, 03 §8).** In `index.html` add `zoom: var(--credit-scale)` to both credit
   containers and `max-width: var(--credit-max-width)` to `#dataCredits` (defaults `--credit-scale: 1`,
   `--credit-max-width: 800px` in `:root`); in `init` set both variables from the frame size as 03 §8 says. Keep every
   other credit rule (never hide or restyle the containers otherwise, keep the mirroring).

## Tests (`tests/test_cesium_features.py`)
Offline (default run):
* `_thumb_data_url` on a 300×200 JPEG made in `tmp_path`: decodes to an RGBA PNG of `px × px`; corner alpha 0,
  centre alpha 255. A missing file returns a valid PNG data URL as well.
* `_scene_payload` with a 50-vertex `SceneSpec` (colours set, 2 labels, 1 photo at `point_index` 20): `json.dumps`
  works; colours are lists of 4 ints; label `h` equals `label_heights_m`; the photo's lon/lat equal vertex 20;
  `thumb` starts with `data:image/png;base64,`; `colors_rgba=None` → `"colors": None`; labels without heights → `[]`
  and a warning (`caplog`).
* `_frame_payload`: `visiblePhotos == [0]` passes through; `utc=None` → `None`; angles are floats.

`@pytest.mark.cesium` (provider `swisstopo`, no token needed; 640×360; scene from `make_track(lat0=47.37,
lon0=8.45)` with heights from `renderer.sample_heights`; camera from `camera_position(RigParams(target = vertex 300,
heading 0, pitch −35, range 1200))`, looking at the vertex):
* Colours: the same frame with `colors_rgba` = a red→blue ramp vs `None` differs in more than 50 pixels by more than
  40 in some channel.
* Sun: the same frame at `2026-12-18T09:00:00Z` and `2026-12-18T14:30:00Z` differs (mean absolute difference > 2).
  Shadows on vs a renderer with `LightingConfig(mode="off")` also differs (> 2).
* Brightness (G0): at `2026-12-18T09:00:00Z` with the default lighting (shadows on, `terrain_shading` False), the
  frame's mean grey level is at least 75 % of the same frame with `LightingConfig(mode="off")`. If it is not, raise
  `shadowMap.darkness` in steps of 0.05 (up to 0.6) until it is, and report the value you used (Cesium's
  `darkness` is the minimum light level in shadow, so a higher value means lighter shadows).
  With `terrain_shading=True` the frame is darker than the default one (this documents the option).
  G3 outcome: darkness alone could not reach 75 % (Cesium Lambert-shades terrain that casts shadows); the
  orchestrator set the soft relief and darkness 0.8 (03 §7), giving 79 %. A test-only `gpxfly._lightingState()`
  returns `{shadows, terrainShadows, enableLighting, lambert, ambient, darkness}` for the settings test.
* Label: adding `PlaceLabel("TESTLABEL", "peak", vertex 300 lat/lon, 600.0, 1.0)` changes more than 100 pixels.
* Photo pin: a pure red 200×200 photo pinned at vertex 300; the frame has more than 50 strongly red pixels
  (r > 200, g < 60, b < 60); with `visible_photos=[0]` the red count is at least 1.8× larger.
* Save the frames to `tests/output/cesium_features_<name>.jpg` for the G3 review.
* Credits fit the zones: read `getBoundingClientRect()` of `.cesium-widget-credits` and `#dataCredits` (through the
  renderer's page, after a rendered frame) and check that both lie inside the layout's attribution zone in pixels:
  landscape (0.0, 0.855, 0.43, 0.145) at 960×540 and vertical (0.0, 0.915, 1.0, 0.085) at 540×960, with provider
  `swisstopo` and, when `CESIUM_ION_TOKEN` is set, provider `cesium` (its credits have a very long terrain line that
  must wrap). Save these frames too.
* Finally run WP-06's `tests/test_cesium_renderer.py -m cesium` unchanged: it must still pass.

## Verify
```bash
uv run --frozen pytest tests/test_cesium_features.py -q
uv run --frozen pytest tests/test_cesium_features.py tests/test_cesium_renderer.py -m cesium -q   # network
uv run --frozen ruff check src/gpxflyover/render/cesium tests/test_cesium_features.py
```

## Pitfalls
03 §9 applies. Primitives and collections are created once in `loadScene` (labels, pins, poles) or rebuilt with
`asynchronous: false` (travelled line). Never hide or restyle the credit container. Keep `app.js` readable: small
named functions, no frameworks, no build step.
