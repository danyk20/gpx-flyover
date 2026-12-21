# WP-06 — Cesium renderer core (Python driver + JS app)

**Wave 1 · needs WP-00 and the G0 spike decisions · extended by WP-17**

## Goal
A working `CesiumRenderer` for all three providers: open the browser, initialise CesiumJS, sample surface heights,
draw the track (remaining + travelled, solid accent) and the marker, render frames with the wait-for-tiles loop, and
write JPEGs atomically. Labels, colours per vertex, lighting/shadows and photo pins come later (WP-17).

## Read first
`docs/plan/03-cesium-js-api.md` (mandatory: it is your contract), `spikes/REPORT.md`, `spikes/web/spike.js`
(reuse what worked), and the "Context from earlier gates" block in your prompt (G0 values).

## Files you own
`src/gpxflyover/render/cesium/renderer.py`, `server.py`, `providers.py`,
`src/gpxflyover/render/cesium/web/index.html`, `src/gpxflyover/render/cesium/web/app.js`,
`tests/test_cesium_server.py`, `tests/test_cesium_providers.py`, `tests/test_cesium_renderer.py`

## Python
* `server.py` — `ThreadingHTTPServer((host, port), partial(SimpleHTTPRequestHandler, directory=str(root)))` on a
  daemon thread; override `log_message` to log at DEBUG; `start()` returns the URL with trailing slash; `stop()`
  calls `shutdown()`, `server_close()` and joins the thread; both are idempotent.
* `providers.py`
  * `check_coverage`: `swisstopo` requires the bbox inside `SWISS_BBOX`, otherwise `ProviderError("track is outside
    Switzerland; use --provider cesium or google3d")`; other providers accept everything.
  * `build_init_config`: `env = dict(env) if env is not None else {**dotenv_values(".env"), **os.environ}`.
    `cesium` requires `CESIUM_ION_TOKEN`; `google3d` requires `CESIUM_ION_TOKEN` when `renderer.google_tiles_via ==
    "ion"` (then `googleKey` is null) and `GOOGLE_MAPS_API_KEY` when it is `"key"` (then `ionToken` is null);
    `swisstopo` needs neither (both null); missing →
    `ProviderError` naming the variable and pointing to `.env.example`. Returns exactly the JSON shape of
    03-cesium-js-api.md §3: `quality = QUALITY[renderer.quality]`;
    `lighting = {"enable": lighting.mode != "off", "shadows": lighting.shadows and provider != "google3d",
    "terrainShading": lighting.terrain_shading}`;
    `terrainSampleLevel = SWISSTOPO_SAMPLE_LEVEL if provider == "swisstopo" else None` (module constant
    `SWISSTOPO_SAMPLE_LEVEL = 18`, G0); `scale = min(width, height) / 1080`; style colours `ACCENT = (255, 107, 53, 255)`,
    `REST = (255, 255, 255, 120)`, `trackWidthPx = track_style.width_px`, `showRemaining = track_style.show_remaining`.
* `renderer.py` — `CesiumRenderer`
  * `WEB_DIR = Path(__file__).parent / "web"`.
  * `open()`: idempotent; follows 03 §2 exactly (persistent profile in `cache_dir / "chromium-profile"` unless
    `google3d` or `persistent_cache` is False); forwards console messages to logging (`error` → `logger.error`, else
    DEBUG); `pageerror` → stored and raised on the next call; init → keeps `webgl_info()`.
    Logs the WebGL renderer at INFO and warns if it contains "SwiftShader".
  * `close()`: closes page, context, browser, Playwright and server; safe to call twice and after a failed `open()`.
  * `sample_heights(lat, lon)`: 1-D arrays of equal length; batches of 1,000 (200 for `google3d`) via
    `page.evaluate("pts => window.gpxfly.sampleHeights(pts)", [[lon, lat], …])`; `None` → NaN; fill NaN from the
    nearest valid neighbour (index distance); all NaN → `ProviderError`. Returns float64 with the input shape.
  * `load_scene(scene)`: rounds lon/lat to 7 decimals and h to 2, colours as lists (or None), labels/photos as in 03 §3
    (photos without `thumb` for now); calls `loadScene`.
  * `render_frame(spec, out_path)`: frame JSON (utc as `"%Y-%m-%dT%H:%M:%SZ"` or null), opts `{"timeoutMs":
    tile_timeout_s * 1000, "stableIterations": stable_iterations}`; `renderFrame`, then `page.screenshot(type="jpeg",
    quality=jpeg_quality)` (or `type="png"` for `.png` paths); atomic write (`.tmp` + `os.replace`);
    `RenderStats(index, wall_ms, iterations, tiles_loaded)`; WARNING log when `tiles_loaded` is False.
  * Heap guard (03 §9.10): every 100 rendered frames read `performance.memory.usedJSHeapSize` and log it at DEBUG.
    Above `HEAP_LIMIT_BYTES = 1_500_000_000` (module constant) log a WARNING and recycle the page before the next
    frame: close the page and context, open them again, `init`, and `loadScene` with the last scene. The browser
    process stays up.
  * `attribution()`: `page.evaluate("() => window.gpxfly.credits()")`.
  * A `_redact(text)` helper replaces the values of `key=`, `access_token=` and `token=` query parameters with `***`;
    every console line and logged URL goes through it (03 §2).

## JavaScript (`web/index.html`, `web/app.js`)
Implement 03-cesium-js-api.md §3–§7 "Core": loader in `index.html` (reads `?v=`, injects Cesium CSS and JS, then
`app.js`; on error sets `window.gpxflyError`), the credits CSS, and in `app.js`: `init`, `sampleHeights`, `loadScene`
(track only; ignore `labels`/`photos`), `renderFrame`, `credits`, plus `window.gpxflyReady = true` at the end.
Keep the state in one object (`state = {viewer, tileset, provider, cfg, track: {positions, segments}, travelled,
markerCollection}`) and small named functions (`setupProvider`, `setCamera`, `setProgress`, `setTime`, `isLoaded`).
`setPhotoPins` is an empty function for now (WP-17).

## Tests
* `test_cesium_server.py` (offline): serve a tmp folder; `urllib.request.urlopen` gets the file; `stop()` twice is fine.
* `test_cesium_providers.py` (offline): init config per provider with explicit `env` dicts; missing tokens →
  `ProviderError`; `google3d` via `"ion"` sends `ionToken` and a null `googleKey`, via `"key"` the reverse;
  `check_coverage` for Zurich (ok) and Paris (error for swisstopo, ok for cesium); quality mapping;
  `google3d` has `lighting.shadows == False`; `terrainShading` follows the config; `terrainSampleLevel == 18` for
  swisstopo; `_redact("https://x/y?key=AIzaABC&v=1")` hides the key and keeps `v=1`; JSON-serialisable (`json.dumps`).
* `test_cesium_renderer.py`, all `@pytest.mark.cesium` (and `slow` for `google3d`): for each provider, a 640×360
  renderer around (47.37, 8.45) built with `make_track(lat0=47.37, lon0=8.45)` from conftest:
  heights for 10 points are finite and between 350 and 800 m; a scene loads; a frame renders to a JPEG that Pillow
  opens with size 640×360 and standard deviation > 10; `stats.tiles_loaded` is True; `attribution()` is non-empty;
  rendering the same spec twice gives images whose mean absolute difference is < 3 (determinism).
  Skips cleanly without `CESIUM_ION_TOKEN` (swisstopo still runs).
  Credits (03 §8): the swisstopo frame's `attribution()` contains `© swisstopo`; the cesium frame's has at least one
  line that is not `Cesium ion`, `Upgrade for commercial use.` or `Data attribution`; the google3d frame's has a line
  containing `Google` and at least one data-provider line. Save one 1920×1080 frame per
  provider to `tests/output/credits-<provider>.jpg` (git-ignored) and list the paths in your report so the
  orchestrator can look at them.
  Memory (`slow`): 300 swisstopo frames at 640×360 along the track; the heap after frame 300 is below 2× the heap after
  frame 100, and forcing a recycle (monkeypatch `HEAP_LIMIT_BYTES` to 1) still renders the next frame.

## Verify
```bash
uv run --frozen pytest tests/test_cesium_server.py tests/test_cesium_providers.py -q
uv run --frozen pytest tests/test_cesium_renderer.py -m cesium -q      # needs network + token
uv run --frozen ruff check src/gpxflyover/render/cesium tests/test_cesium_*.py
```

## Pitfalls
See 03-cesium-js-api.md §9. Also: Playwright's sync API is not thread-safe, so call it only from the thread that
opened it. Pass all data to `page.evaluate` as an argument, never by string formatting into JS code.
