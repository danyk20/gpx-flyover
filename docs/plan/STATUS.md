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
| WP-07 | Track cleaning and metrics | 2 | todo | |
| WP-08 | Timeline and frame states | 2 | todo | |
| WP-09 | Camera rig, shots, planner | 2 | todo | |
| WP-10 | HUD widgets A (stats, title, photo card) | 2 | todo | |
| WP-11 | HUD widgets B (elevation profile, mini-map) | 2 | todo | |
| WP-12 | OSM labels | 2 | todo | |
| WP-13 | Photos and timezone | 2 | todo | |
| WP-14 | Fake renderer | 2 | todo | |
| WP-15 | Auto-director and occlusion | 3 | todo | |
| WP-16 | HUD layouts and compositor | 3 | todo | |
| WP-17 | Cesium scene features | 3 | todo | G0: `terrain_shading`, brightness check |
| WP-18 | Work dir, pipeline, resume | 4 | todo | |
| WP-19 | CLI, presets, doctor | 4 | todo | |
| WP-20 | End-to-end verification and README | 5 | todo | |

## Gate log

| Gate | Date | Result | Decisions carried forward |
|---|---|---|---|
| G0 | 2026-12-21 | pass | 89 tests, ruff and contract snapshot green; renderer defaults from the spike written to `config.py`, `01`, `03`, WP-06 and WP-17 (see G0 decisions) |
| G1 | 2026-12-21 | pass | 248 tests, ruff, contract snapshot green; browser tests for swisstopo, cesium (and google3d via ion by WP-06); demo heights equal the G0 spike to 0.1 m; 1080p H.264 encode verified (see G1 decisions) |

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
