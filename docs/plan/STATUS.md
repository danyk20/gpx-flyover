# Status tracker

Updated by the orchestrator after each dispatch and gate. Status: `todo` · `running` · `review` · `done` · `blocked`.

| WP | Title | Wave | Status | Notes |
|---|---|---|---|---|
| WP-00 | uv scaffold, contracts, stubs, fixtures | 0 | done | 89 tests green, ruff clean; orchestrator added `DebugWidget.prepare/draw` stubs + snapshot |
| WP-01 | Cesium headless rendering spike | 0 | done | `spikes/REPORT.md`; all providers measured; google3d works via ion, the direct Google key gets HTTP 403 |
| WP-02 | GPX reader | 1 | done | 12 tests; demo parses (1,198 points, hr + cad, running) |
| WP-03 | Geodesy and smoothing utilities | 1 | done | 46 tests; savgol small-input fix (see G1 decisions) |
| WP-04 | HUD foundation | 1 | done | 52 tests; panel covers its shadow (see G1 decisions) |
| WP-05 | Video encoder | 1 | done | 19 tests + videotoolbox round trip; 1080p encode checked with ffprobe |
| WP-06 | Cesium renderer core | 1 | done | 30 offline + 4 browser tests; credits visible for all providers; 3 google3d ion sessions used |
| WP-07 | Track cleaning and metrics | 2 | done | 32 tests; demo 11.68 km, +337/−323 m, 3,657 s moving |
| WP-08 | Timeline and frame states | 2 | done | 21 tests |
| WP-09 | Camera rig, shots, planner | 2 | done | 39 tests; demo plan on swisstopo: no NaN, ≥ 310 m clearance |
| WP-10 | HUD widgets A (stats, title, photo card) | 2 | done | 21 tests; snapshot reviewed |
| WP-11 | HUD widgets B (elevation profile, mini-map) | 2 | done | 12 tests; axis labels outlined after G2 review |
| WP-12 | OSM labels | 2 | done | 39 tests incl. live Overpass; OS trust store and retries added at G2 |
| WP-13 | Photos and timezone | 2 | done | 24 tests; nearest point within the time-chosen pass (G2) |
| WP-14 | Fake renderer | 2 | done | 11 tests; deterministic frames |
| WP-15 | Auto-director and occlusion | 3 | done | 16 tests; demo shot list deterministic per seed, photo hold covered by an orbit |
| WP-16 | HUD layouts and compositor | 3 | done | 25 tests; previews and real composites reviewed in all three formats |
| WP-17 | Cesium scene features | 3 | done | 9 offline + 9 browser tests; sun lighting set by the orchestrator at G3 |
| WP-18 | Work dir, pipeline, resume | 4 | done | 43 tests + 1 slow; resume, repair, Ctrl-C and compose checked through the CLI at G4 |
| WP-19 | CLI, presets, doctor | 4 | done | 41 tests; `doctor` network rows corrected at G4 |
| WP-20 | End-to-end verification and README | 5 | todo | |

## Gate log

| Gate | Date | Result | Decisions carried forward |
|---|---|---|---|
| G0 | 2026-12-21 | pass | 89 tests, ruff and contract snapshot green; renderer defaults from the spike written to `config.py`, `01`, `03`, WP-06 and WP-17 (see G0 decisions) |
| G1 | 2026-12-21 | pass | 248 tests, ruff, contract snapshot green; browser tests for swisstopo, cesium (and google3d via ion by WP-06); demo heights equal the G0 spike to 0.1 m; 1080p H.264 encode verified (see G1 decisions) |
| G2 | 2026-12-21 | pass | 446 tests, ruff, contract snapshot green; demo metrics in range; camera plan on swisstopo heights: 1,800 poses, no NaN, min clearance 310 m; widget PNGs reviewed; live Overpass test passed (see G2 decisions) |
| G3 | 2026-12-21 | pass | 496 tests, ruff, contract snapshot green; 12 browser tests (swisstopo, cesium); demo end to end in all three formats: director shots, occlusion, speed colours, sun, label, photo pin and HUD; credits clear of the HUD (see G3 decisions) |
| G4 | 2026-12-21 | pass | 580 tests, ruff, contract snapshot green; fake-backend E2E through the CLI binary in three formats (size, fps, frame count), resume, partial resume, compose, a real Ctrl-C and `--clean`; demo draft through the CLI on swisstopo: 200 frames, 0 incomplete, a rerun opens no browser; a real Ctrl-C closes Chromium (see G4 decisions) |

## Decisions carried into later prompts

* 2026-12-21 · Git approved, MIT licence. Repo files added in Wave 0 by the orchestrator: README, CHANGELOG,
  CONTRIBUTING, SECURITY, `.editorconfig`, `.gitattributes`, `.pre-commit-config.yaml`, `.github/` (CI, Dependabot,
  PR template). Agents never run git; the orchestrator commits at each gate.
* WP-00 · Environment: Python 3.13.0 (`.venv`), numpy 2.5.5, scipy 1.18.1, pillow 13.0.0, playwright 1.66.1
  (browsers chromium-1260 + headless shell 1260), pydantic 2.14.4, ruff 0.17.8.
* WP-00 · Ruff 0.17 also formats Python code blocks inside Markdown, so `docs/` and `spikes/` are excluded
  (`extend-exclude`). Markdown elsewhere (README etc.) is checked: keep its Python blocks ruff-formatted.
* WP-00 · Test helpers live in `tests/conftest.py`; test files import them with
  `from conftest import make_track, make_metrics, make_frames` (fixtures `flat_sampler`, `hill_sampler`,
  `fixtures_dir`, `demo_gpx`).
* WP-00 · Contract snapshot records module constants by name and type only, so WPs may fill `LAYOUTS`,
  `REGULAR_CANDIDATES`, `HR_ZONE_COLORS`, `COLOR_STOPS` without touching the snapshot.

### Gate G0 decisions (from `spikes/REPORT.md`, Apple M2, CesiumJS 1.148.1)

* Browser: headless Chromium in the new headless mode (`browser_channel="chromium"`) with
  `["--use-angle=metal", "--ignore-gpu-blocklist"]` on macOS (`--ignore-gpu-blocklist` elsewhere) runs WebGL on the
  GPU. Playwright's default headless shell falls back to SwiftShader (2.8 s per frame). Headed Chrome is within noise.
* Cost per 1080p frame (mean / p95): swisstopo 182 / 310 ms, cesium 134 / 213 ms, google3d via ion 518 / 683 ms;
  1080×1920 swisstopo 209 / 347 ms. The spike did not time the screenshot, so a 60 s video at 30 fps takes
  at least 5.5 min of rendering on swisstopo and 16 min on google3d, plus screenshot time.
* CesiumJS 1.148.1 loads from the CDN; `tile_timeout_s = 30` and `stable_iterations = 3` stay (100 % of spike frames
  loaded).
* swisstopo: terrain URL confirmed (`layer.json` maxzoom 18, `octvertexnormals`), sample level 18
  (`SWISSTOPO_SAMPLE_LEVEL`); SWISSIMAGE needs a Swiss `rectangle` (HTTP 400 outside).
* google3d: `google_tiles_via="ion"` is the default (works with `CESIUM_ION_TOKEN`). The direct Google key got HTTP 403
  from `tile.googleapis.com` (Map Tiles API not enabled, billing off, or a key restriction); `"key"` stays an option.
  `sampleHeightMostDetailed` needs `render()` pumping. The track dipped under tree canopies when only every 10th point
  was sampled: sample every vertex and give the travelled line a depth-fail appearance.
* Heights: the scene uses the provider's own heights. swisstopo ≈ MSL; cesium and google3d are ellipsoidal (48–69 m
  above swisstopo near Zurich). The demo GPX `<ele>` (Garmin) differs from swisstopo by +6 to +73 m, so HUD altitude
  from the GPX can be off by tens of metres on this file (a terrain-based HUD altitude would be a later option).
* Credits: logos and short lines show on screen, but data credits (`© swisstopo`, imagery and Google data providers)
  stay in the collapsed "Data attribution" list. WP-06 makes them visible (03 §8) and checks each provider.
* The ion token is on the free plan: frames carry "Upgrade for commercial use." for cesium and google3d.
* Lighting: with globe lighting at a low December sun the frame was 2.6× darker (mean grey 38 vs 99), and cast
  shadows were not clearly visible. New `LightingConfig.terrain_shading` (default False) keeps the photographed light
  of the imagery; WP-17 checks brightness (≥ 75 % of unlit) and tunes `shadowMap.darkness`.
* Memory: JS heap after 30 frames: google3d 27 → 232 MB, swisstopo 24 → 108 MB, cesium 25 → 55 MB. WP-06 adds a heap
  guard (page recycle above 1.5 GB) and a 300-frame memory test.
* Secrets: a failed Google request URL carried the key in a spike log (scrubbed). The renderer redacts `key=`,
  `access_token=` and `token=` in every logged line. Orchestrator scan of the repo before the first commit: no key
  fragments.
* Contract changes at G0 (snapshot regenerated): `RendererConfig.browser_channel` default `"chromium"`,
  `browser_args` default from `_default_browser_args()`, new `RendererConfig.google_tiles_via`, new
  `LightingConfig.terrain_shading`; `workdir.RENDERER_IGNORED` gains `"google_tiles_via"`.

### Gate G1 decisions (carry into Wave 2+ prompts)

* Contract snapshot: module-level loggers (`logger = logging.getLogger(__name__)`) are ignored by
  `scripts/snapshot_contracts.py`. New public constants in `render/cesium/providers.py` and `renderer.py` were
  accepted and documented in 02-module-api.md. Any other new public name still needs the orchestrator.
* WP-02: a route-only file gets `name=None` (route names are not read); every `<trkseg>` advances the segment id,
  including empty ones; non-finite sensor values are dropped.
* WP-03: `savgol` falls back to copy / `np.gradient` when no odd window ≥ polyorder + 2 fits (the spec's
  `len < polyorder + 2` test was not enough). `local_xy_m` is spherical: about 0.3 % shorter than ENU east-west at
  47° N (fine for maps and planning; use ENU when metres must be exact). All geo/smoothing functions return ndarrays.
* WP-04: `rounded_panel` draws the panel over its shadow (the shadow shows only around the edges). NaN formats:
  grade/vspeed/power `"--"`, duration `"--:--"`. Unknown units, colour maps or `color_by` raise `ValueError`.
  Edges are not anti-aliased; look at them in the G3 HUD previews.
* WP-05: `FfmpegWriter.write` rejects frames whose size or dtype does not match. `h264_videotoolbox` is available on
  this Mac.
* WP-06: data credits are mirrored from Cesium's `.cesium-credit-lightbox ul` into `#dataCredits` above the logo row,
  as the union of all lines seen on the page (Cesium briefly lists none after big camera moves). For the `cesium`
  provider that block is about 5–6 lines (Microsoft, Maxar, Airbus, Mapbox, a long terrain line), about 100 px tall
  at 1080p and wrapping at the frame width: WP-16 must size `attribution_zone` for it. A page recycle relaunches
  Chromium when the persistent profile is used. Google tileset failures now raise a readable message.
* Google key (user's second key, 2026-12-21): Google answers HTTP 404 "Requested entity was not found" for
  `3dtiles/root.json`, which points to the Map Tiles API not being enabled (or billing not linked) in the key's
  project. `google_tiles_via="ion"` stays the default; WP-06 used 3 google3d ion sessions.
* Heights: swisstopo samples of the demo track equal the G0 spike to 0.1 m (549.6, 488.1, 555.2, 641.0 m).

### Gate G2 decisions (carry into Wave 3+ prompts)

* Demo values (GPX elevation, default `MetricsConfig`): 1,198 points, nothing dropped; distance 11,679 m; gain 337 m,
  loss 323 m; elapsed = moving = 3,657 s (no pauses); HR avg 171.7, max 191; cadence avg 77.5; speed avg 3.19,
  max 4.60 m/s; GPX elevation 436.9–625.0 m.
* WP-07: an elevation step faster than 10 m/s blanks both endpoints, which are then re-filled linearly. Decimation keeps
  endpoints. `clean_track` logs one INFO summary of dropped points per reason.
* WP-08: `interpolate_at` gives NaN when the nearest valid sample is more than `max_gap_s` away or the query lies in a
  bracketed gap longer than `max_gap_s`. `pause_factor` applies to each paused interval. `Timeline.holds` are clipped,
  sorted copies. A hold reason `photo:<i>` opens photo card `i`; a non-integer index raises `ValueError`.
* WP-09: the planner calls `camera.occlusion.avoid_occlusion` with the per-frame rig targets and catches
  `NotImplementedError` (WP-15 implements it). `enforce_clearance` samples every `max(1, fps // 6)` frames and can
  undershoot a sharp summit by about 1 m (stride 1 is exact). `path_heading` accepts an optional `moving` mask; WP-15
  should pass it. `blend_rig` returns the end rigs exactly at w = 0 and 1. On the demo with swisstopo heights: 1,800
  poses in 0.9 s, no NaN, clearance 310–379 m (median), all `chase` and pitch −35° until WP-15's director exists. The
  athlete sits at the frame centre; WP-15 may aim slightly ahead so more of the path shows.
* WP-10: stat values share one baseline 21 px above the tile bottom (room for the HR zone bar). Without `hr_max` the
  zones use max(190, observed max). An unknown stats key raises `ValueError`. Photos are never upscaled; a photo that
  fails to load leaves a `None` slot so `active_photo` indices still match `HudContext.photos`.
* WP-11: widgets composite into their box with `alpha_composite`, draw lines 2× supersampled, and draw the elevation axis
  labels last with a 2 px outline in the panel colour. The elevation widget disables itself with < 2 finite elevations;
  the mini-map draws at most about 3,000 vertices.
* WP-12: Python's default TLS fails on this Mac (python.org build without CA certificates), so HTTPS uses the OS trust
  store via the new dependency `truststore`; use the same approach for any future Python HTTP call. Overpass gets a POST
  with User-Agent `gpxflyover/<version>`; 429/502/503/504 and timeouts are retried after 5 s and 15 s (Retry-After up
  to 60 s), then it continues without labels. Overpass was down for a while on 2026-12-21; the live test passed later
  (51 s). Tests never query Overpass around the demo GPX.
* WP-13: GPS matching picks the pass whose time is closest to the photo time, then the nearest point within that pass.
  `make_holds` numbers photos by their position in the list passed in, so the pipeline must pass the same thinned list
  to `HudContext.photos`. `timezone_for` falls back to UTC on lookup errors.
* WP-14: the fake renderer is deterministic, raises `RuntimeError` before `open()`/`load_scene()`, ignores `utc` and
  credits "Synthetic terrain (fake renderer)".
* Housekeeping: two Chromium processes left over from Wave 1 test runs (their Python parents were gone) and a hung agent
  shell were stopped. WP-19 should make sure an interrupted render closes the browser.
* Google key (2026-12-21, after the user enabled the Map Tiles API): 2D roadmap and satellite tiles load with the key,
  but Photorealistic 3D Tiles `root.json` answered 404 "Requested entity was not found" for about 20 minutes after the
  API was enabled (then some tile requests still 404'd and `sampleHeights` timed out). From 17:22 the key works: 31 height
  samples in 1.6 s (190 tile responses, all 200) and a key-path frame renders in 1.3 s with the Google credits. So the
  404 was propagation delay, not Google's EEA rule (that one blocks satellite and 3D tiles with 403).
  `google_tiles_via="ion"` stays the default; the user's key is used with `google_tiles_via="key"`.

### Gate G3 decisions (carry into Wave 4+ prompts)

* Sun lighting (orchestrator, after WP-17's brightness check failed at 34 % of the unlit frame): Cesium Lambert-shades
  terrain that casts shadows with the globe's `lambertDiffuseMultiplier` / `vertexShadowDarkness`, even when
  `enableLighting` is off, so raising the shadow darkness could not fix it; with the terrain only receiving shadows, the
  default sun left the terrain unchanged. New default (03 §7): soft relief 3.5 / 0.45 (flat sunlit ground keeps its
  photographed light, slopes facing away from the sun darken) and terrain cast shadows at darkness 0.8. Test frame at a
  12° December sun: 79 % of the unlit brightness (`terrain_shading=True`, Cesium's 0.9 / 0.3: 40 %). Synthetic track
  below the Eiger north face: 81–87 %, valley in mountain shadow, no shimmer over 16 moving frames; cast shadows cost
  0.27 → 0.31 s per 1080p frame. `shadows=False` keeps the relief. `LightingConfig` comments updated (no field change).
* google3d has no globe (`globe: false`), and `viewer.terrainShadows` then throws a `TypeError` (checked on a bare
  CesiumJS 1.148.1 page): WP-17's first version would have failed every google3d init with the default lighting. Fixed:
  google3d gets `viewer.shadows = false` and only the sky follows the sun. google3d frames were not re-rendered at G3
  (quota); WP-20 should render one.
* WP-15: demo shot list with a photo hold at frames 973–1033: overview 0–4 s, orbit 4–12.1, overview 12.1–18.6, front
  18.6–31.9, orbit 31.9–34.9 (covers the hold), chase 34.9–42.3, orbit 42.3–49.5, front 49.5–57, overview 57–60. The
  same in all three formats; seed + 1 gives another list. Occlusion lifts the camera by the line-of-sight deficit
  / (1 − s), takes a rolling maximum over 1 s, smooths with a Gaussian (σ 0.5 s) and never lowers the camera. Demo plan
  with director and occlusion on swisstopo heights: no NaN, clearance min 215 m (median 387 m); planning took 3–18 s,
  mostly height sampling along the lines of sight.
* WP-16: layout boxes and attribution zones as in the WP-16 table (zones hold 8 credit lines and the logo row).
  `compose_frames` draws overlays in a thread pool (chunks of 32, frames written in order); widget `draw` methods keep
  no per-frame state, so this is safe. `scripts/hud_preview.py` writes previews of the three layouts.
* WP-17: the travelled line takes per-vertex colours, with a depth-fail copy at alpha 0.5 (geometry built with
  `PolylineMaterialAppearance.VERTEX_FORMAT`); colours survive a pause (test added at G3). Labels: `LabelCollection`
  with poles, shown up to 15 km and faded from 10 km. Photo pins: round thumbnails (96 px at a 1080 short side) sent as
  PNG data URLs and decoded before they are added; the tile wait also waits for `Billboard.ready`; the active photo's
  pin is 1.6× larger; an unreadable photo gives an orange pin and a warning. Missing label or photo heights → warning,
  nothing drawn. Credits scale with `zoom: var(--credit-scale)` (03 §8); the data-credit offset uses
  `getBoundingClientRect()` divided by the scale. Accepted deviations: `scene.shadowMap` (the Viewer has no
  `shadowMap`) and the test-only `gpxfly._lightingState()`.
* For WP-20: a photo without a capture time shows "--:--" on its card (seen only with the synthetic G3 photo).
* Tile wait checked: on a fresh page the first frame of a new area equals the next renders of the same pose (camera
  840 m above the terrain). Cesium's camera collision detection is on (default): a pose below the rendered terrain
  is lifted to about 1 m above the tiles loaded so far, so the view changes while finer tiles load (seen with a
  diagnostic camera 39 m underground). The planner's clearance prevents this (demo minimum 215 m); WP-20 should
  confirm that rendered camera heights equal the planned ones.
* Housekeeping: diagnostics ran from the scratchpad (copies of the web page); no Chromium processes were left.

### Gate G4 decisions (carry into Wave 5 prompts)

* WP-18 accepted deviations: `_effective_lighting` switches "real" to "fixed" only when the sun is below 2° at the
  first, middle and last frame; `render_still` also checks provider coverage; `recompose` appends its output to the
  manifest's `outputs`; the `camera` stage reports progress only when it plans (not when `camera.json` is reused); a
  resumed render's progress starts at the frames already on disk. `render_still` fetches labels when they are enabled,
  so a still looks like the video frame (`--no-labels` turns them off). `scene_hash` covers every image in the photo
  folder, matched or not. `PipelineError` wraps only renderer-stage errors; `prepare` errors propagate, and the CLI
  shows `FileNotFoundError`, `ValueError`, `KeyError`, validation, provider and encoder errors as one red line.
* WP-19 accepted deviations: choices use `typing.Literal` (Typer 0.29 has no `click_type`, and click is not a
  declared dependency; a bad value still exits 2); `info`'s extent is the larger side of the bounding box; the render
  header's frame count is round(duration × fps).
* `doctor` network rows (orchestrator): `https://api.cesium.com/` answers 405 to a bare GET (401 without a token on
  asset endpoints), which the first version showed as ✗ unreachable. Any HTTP answer from the ion API now counts as
  reachable; file URLs (CesiumJS, `layer.json`, the tile) still need a 2xx answer. An Overpass failure is now ⚠
  "renders continue without place labels" instead of ✗. Test added with a fake `urlopen`. The browser check passed:
  ANGLE Metal on the Apple M2.
* Overpass was down again at G4 (status page: no answer in 20 s, then HTTP 502). Labels degrade cleanly, but a render
  with labels can wait up to about 3.5 minutes (three attempts with a 60 s timeout, plus 5 s and 15 s pauses) before
  it continues without them. WP-20: the README's troubleshooting should mention `doctor`'s Overpass row and
  `--no-labels`.
* Fake-backend E2E through the CLI binary (synthetic fixture, scratch work dir): a 10 s draft gives 640×360, 360×640
  and 360×360 at 10 fps with 100 frames each. A rerun renders nothing (2 s, "all frames present"); after 3 frames are
  deleted only those 3 are rendered; `compose --set hud.units=imperial` leaves the frames untouched (mph, ft and mi
  checked on a frame); `compose --set camera.seed=3` exits 1 ("scene settings differ … (camera)"). A real SIGINT at
  frame 64 of a 1080p, 1,800-frame render: exit 130 with the resume message, manifest checkpoint equal to the 64
  frames on disk, no `.tmp` files, no MP4; the rerun rendered the other 1,736 and encoded 1,800 frames. `--clean`
  removes the frames, and `compose` then exits 1 ("100 of 100 frame files are missing").
* Demo through the CLI (swisstopo, `--preview --duration 20 --no-labels`, `out/g4_demo_draft.mp4`): 200 frames
  rendered in 12 s (67 ms per frame) of 28 s in all, 0 incomplete frames, attribution "© swisstopo" and "Cesium
  ion", 4.8 MB. A rerun takes 4 s (only `prepare` and `compose`, no browser). `still --at 0.5` (6 s) matches video
  frame 100 (mean absolute difference 2.5). Contact sheet reviewed: varied shots, coloured track, full HUD. A real
  SIGINT at frame 40 of a real render: exit 130, Chromium closed (10 processes while rendering, 0 after), manifest
  saved. Note for tests: a shell `&` job starts with SIGINT ignored, so send the signal to a process started from
  Python.
* For WP-20 (polish): `info` prints the track-cleaning INFO log line above its table (three wrapped lines in an
  80-column terminal); quiet INFO logs in `info` unless `-v`, or show the cleaning result as a table row.
