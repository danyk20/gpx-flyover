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
| WP-20 | End-to-end verification and README | 5 | done | 9 draft clips, photo clip, full 1080p render, imperial compose; fixes WP-20d (labels on resume, google3d canopy, photo skip log), WP-20f (browser profile lock), WP-20g (colour span); README v1 with Hardergrat images |

## Gate log

| Gate | Date | Result | Decisions carried forward |
|---|---|---|---|
| G0 | 2026-12-21 | pass | 89 tests, ruff and contract snapshot green; renderer defaults from the spike written to `config.py`, `01`, `03`, WP-06 and WP-17 (see G0 decisions) |
| G1 | 2026-12-21 | pass | 248 tests, ruff, contract snapshot green; browser tests for swisstopo, cesium (and google3d via ion by WP-06); demo heights equal the G0 spike to 0.1 m; 1080p H.264 encode verified (see G1 decisions) |
| G2 | 2026-12-21 | pass | 446 tests, ruff, contract snapshot green; demo metrics in range; camera plan on swisstopo heights: 1,800 poses, no NaN, min clearance 310 m; widget PNGs reviewed; live Overpass test passed (see G2 decisions) |
| G3 | 2026-12-21 | pass | 496 tests, ruff, contract snapshot green; 12 browser tests (swisstopo, cesium); demo end to end in all three formats: director shots, occlusion, speed colours, sun, label, photo pin and HUD; credits clear of the HUD (see G3 decisions) |
| G4 | 2026-12-21 | pass | 580 tests, ruff, contract snapshot green; fake-backend E2E through the CLI binary in three formats (size, fps, frame count), resume, partial resume, compose, a real Ctrl-C and `--clean`; demo draft through the CLI on swisstopo: 200 frames, 0 incomplete, a rerun opens no browser; a real Ctrl-C closes Chromium (see G4 decisions) |
| G5 | 2026-12-21 | pass | 618 tests, ruff and format clean; 15 browser tests (google3d excluded); real renders: 9 draft clips (3 providers × 3 formats, 0 incomplete frames), photo clip, full 1080p render (5.4 min), imperial compose (91 s); camera heights as planned; README v1 with Hardergrat images and measured times. v1 done (see G5 decisions) |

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

### Gate G5 decisions (v1)

* User decisions (2026-12-21): demo renders may send the demo route's bounding box to the public Overpass server for
  place labels (tests keep labels off). README images: first frames of a synthetic loop (from
  `tests/fixtures/climb_loop.gpx`); then, at the user's request (the synthetic track looked artificial), frames of a
  real public route: the Hardergrat from Interlaken Ost over Harder Kulm, Augstmatthorn and Tannhorn to Brienzer
  Rothorn. Three Google 3D Tiles sessions used (one 10 s draft per format); no further google3d renders without
  asking.
* Hardergrat sample (scratch, not committed): route geometry from OpenStreetMap (ODbL). Interlaken Ost → Harder Kulm
  from the FOSSGIS foot router (routing.openstreetmap.de, 4.71 km); the router's foot profile leaves out the
  alpine-graded ridge (it snapped 500–800 m beside the summits and detoured to 47.6 km), so the ridge is a shortest
  path over Overpass `highway=path|footway|steps|track|bridleway` ways through the three summits (each within 2 m of a
  path node; 20.5 km, mostly `mountain_hiking`, `demanding_mountain_hiking` and `alpine_hiking`). 25.2 km in all,
  resampled every 5 m. Elevations from the renderer's swisstopo terrain, which are already heights above sea level
  (Interlaken Ost 567 m, Brienzer Rothorn 2,349 m; a 50 m geoid correction was wrong and was removed). Times from
  Tobler's hiking function from 06:30 on 18 Jul 2026 (9.2 h, 0.5–6 km/h); not a recording of a person. The GPX stays
  out of the repository: the pre-commit guard allows GPX files only under `tests/fixtures/`. Five JPEGs in
  `docs/images/` (783 KB, no EXIF): hero = default auto camera at 42 % (both lakes, Interlaken, peak labels).
* Draft matrix (demo, 10 s, 10 fps, labels from the cache, Apple M2, ANGLE Metal; ms per frame / wall time):
  swisstopo 75 / 14 s (16:9), 67 / 12 s (9:16), 60 / 11 s (1:1); cesium 91 / 15 s, 64 / 11 s, 58 / 10 s; google3d
  112 / 51 s, 108 / 50 s, 85 / 42 s (about 35 s of first-tile loading per clip). All 9 clips: 100 frames,
  0 incomplete, 20 labels, real sun, the provider's credits in every frame.
* Full render (demo, swisstopo, landscape, standard, 60 s): 1,800 frames, 126 ms per frame, 3 min 45 s rendering,
  1 min 23 s compose and H.264 encode, 5.4 min wall, 0 incomplete, MP4 157 MB, run directory 1.0 GB (JPEG frames).
  Shots: overview, orbit, overview, front, chase, orbit, front, overview; the eased boundary at frame 559 has no jump.
  `compose --set hud.units=imperial`: 91 s, no browser; on frame 900 the pace (min/mi), altitude (ft) and distance
  (mi) convert exactly to the metric frame's values. Visual QA passed (terrain, track on the ground, marker,
  December low-sun shadows, labels readable, HUD plausible, credits). Cosmetic, later: 3D labels can drift under the
  HUD's title block.
* Camera check (G3 note): 60 rendered frames of the 60 s plan (chase, front, orbit, overview) on swisstopo: rendered
  camera heights and positions equal the planned ones (max difference 0.000 m); clearance above the rendered ground
  min 216 m, median 361 m.
* Photos (demo, `scripts/make_demo_photos.py`, three photos at 25 / 50 / 75 %): all three match by GPS, but a 20 s
  video keeps two, because `photos.min_gap_s` (6 s of video) drops the middle one. Holds pause the HUD (distance and
  time frozen), cards show the capture time, pins and orbit shots are right. The drop was silent; `prepare` now logs
  "1 of 3 photos skipped: less than photos.min_gap_s …".
* WP-20d (labels on resume): label data was not part of the scene hash and failed fetches were not cached, so a
  render made during an Overpass outage kept its unlabelled frames on every rerun. Now `<run>/labels.json` pins the
  labels the frames were drawn with and the manifest records `labels_digest` / `labels_count`. A resume with stored
  non-empty labels sends no Overpass request; an empty stored list fetches again and, when labels arrive, renders
  every frame again; `--no-resume` deletes `labels.json`.
* google3d canopy (found on the first google3d draft): heights sampled on the Photorealistic 3D Tiles surface jump
  between tree crowns and gaps, so the track zigzagged over forests. `build_scene` now smooths google3d heights per
  segment: a 30 m morphological closing on a 0.25 m grid, then a Gaussian (σ 6 m). The vertical and square google3d
  drafts show a smooth track; the landscape google3d draft predates the fix (a re-render would cost a fourth session).
* WP-20f (two renders at once): every render used `<cache>/chromium-profile`, and the second Chromium refused the
  profile ("Failed to create a ProcessSingleton", followed by a 40-line Playwright call log). Now an exclusive
  non-blocking `flock` on `<cache>/chromium-profile.lock` guards the profile; a busy lock or a failing persistent
  launch logs one line and uses a fresh browser profile. Checked with two real renders at once. CLI error lines drop
  Playwright's "Call log:" (`-v` keeps everything).
* WP-20g (track colours): `track_colors` stretched the 5–95 % range of the metric over the colour ramp, so a
  near-constant speed (route-planner timestamps, GPX without times) became a rainbow of noise. Minimum spans: speed
  1 m/s, heart rate 10 bpm, grade 6 %, elevation 20 m; wider real ranges are coloured exactly as before.
* Documented, not changed: in `camera.mode: auto` the director draws each shot's pitch (chase −40…−28°, overview
  −55…−45°), so `camera.pitch_deg` only acts with `mode: chase`; `range_m` acts in every mode. Later: centre the
  director's ranges on `pitch_deg`. With `labels.max_labels` 20 a mountain route gets only peaks (peak priority is
  3 + elevation in km); the `water` kind also picks up springs and fountains. Later: a per-kind quota.

### After v1

* google3d coarse tiles (fix `fcbce1a`): the full-quality demo render had 8 frames (1363–1370) with a flat olive surface
  over the ground, the track drawn as hidden and no labels. The camera sat inside the bounding box of a depth-10
  Google tile (geometric error 8218 m, distance 0) whose four children were all out of view; with REPLACE refinement
  CesiumJS then draws the parent, and its coarse mesh lies above the real surface. Ruled out: tile failures, memory
  (memory-adjusted SSE stayed 16, about 1.45 GB), pending requests; the frames reproduced in a fresh session.
  `installCoarseParentFilter` wraps `Cesium3DTilesetBaseTraversal.selectTiles` and drops such tiles from the google3d
  selection (`docs/plan/03-cesium-js-api.md` §9, 12). The camera controller's collision detection is off: it lifted a
  first frame's camera 152 m while tiles loaded; `cameraMoved` frames now go to the repair pass. Full re-render
  (one session, 5 min 45 s): only frames 1363–1370 changed, by 11–27 grey levels; the others stayed within 0.3.
* Video encoding: `video.codec` is `h264`, `hevc`, `vp9` or `av1`; `video.encoder` `auto` (VideoToolbox for H.264
  and HEVC when a test encode works, software otherwise or after a failed hardware encode), `hardware` or
  `software`; `video.bitrate_mbps` and `video.vt_quality` are new. Defaults tuned with VMAF (libvmaf v0.6.1) on a
  20 s 1080p clip of the google3d demo render with its HUD, against a lossless reference: the smallest setting with
  a mean of at least 96 and a 5th percentile of at least 90. VideoToolbox q52 (h264) and q54 (hevc), libx264 CRF
  27 (slow), libx265 CRF 27 (medium), libvpx-vp9 CRF 42, SVT-AV1 CRF 44 (preset 8); a swisstopo clip scored 96.2
  to 98.1 with them. VideoToolbox's default GOP of 12 frames cost about a sixth of the file, so every encoder gets a
  keyframe every 5 s; `-bf 2` and `-prio_speed 0` did not help. Frames are converted with BT.709 and tagged
  (`setparams`: ffmpeg 9 takes the tags from the frames); the old BT.601 conversion shifted saturated colours by
  up to 24 levels. Old configs and manifests keep loading; their default `libx264` at CRF 18 now means the new
  defaults. `probe_video` counts packets instead of decoding (AV1: 40 s to 1 s for 20 s of 1080p).
* Timing tests on CI: GitHub's Ubuntu runners drew the mini-map in 10.1–11.1 ms per frame against its 10 ms budget
  (4.4 ms on an M2), which failed CI on `fcbce1a` and `7b989ce`. The budgets of WP-10, WP-11 and WP-16 still hold
  on a developer machine; where `CI` is set they are 3 times larger (`time_budget_ms` in `tests/conftest.py`), and
  each test times the fastest of three passes (`mean_call_ms`). A minimap slowed by 11 ms per frame still fails.
* Track on the ground (google3d): the line followed the photo mesh, which holds tree crowns; `_canopy_smoothed` then
  kept it on the canopy. On the demo run 77 % of the track lies more than 5 m under the mesh (crowns: median 20 m,
  p90 30 m above swisstopo's ground + geoid), so the line ran a median 20 m up. Cesium World Terrain is no bare
  ground there either: −11 to +22 m against swisstopo + 47.07 m, median +8 m. The line now takes `min(mesh, model +
  offset + 1 m)` (`_bare_ground`): swisstopo's terrain inside Switzerland with one offset per track, the 5th
  percentile of mesh − model on the track and at points 60 and 150 m to each side every 150 m (an all-forest track
  would otherwise come out 6–9 m high); elsewhere World Terrain with the 10th percentile within 300 m along the
  track; without either, canopy smoothing and a warning. On the demo heights: open ground +0.16 m median, under
  trees +1.0 m (World Terrain, track points only: ±0 and +4.9 m). Google 3D check (one session through ion, 41 s
  with 6 frames at the stored poses of the standard run): the line on the forest floor, its hidden part faded in
  its speed colours (`FADED_COLOR_FS`, was one flat accent), "© swisstopo" in the credits. `track_style.altitude:
  gps` (flights): the GPS altitude plus an offset that is the median of ground − altitude over the first and the
  last 20 s, interpolated in time, never below the ground; the camera aims at those heights (`plan_camera(…,
  target_heights)`); cleaning allows climbs and sinks of 60 m/s. The new key changes every scene hash, so older runs render
  again.
