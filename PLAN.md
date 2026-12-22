# gpxflyover — GPX → 3D bird's-eye flyover video (MP4)

Implementation plan v1 · 2026-12-21
Built by **Claude Haiku 5.5 agents (effort: medium)**, one work package (WP) each, dispatched and reviewed by the
main Claude Code session ("orchestrator").

| Document | Purpose |
|---|---|
| **PLAN.md** (this file) | Scope, decisions, architecture, waves, gates, risks |
| [docs/plan/00-agent-protocol.md](docs/plan/00-agent-protocol.md) | Rules every agent follows, prompt template, report format, gate checklist |
| [docs/plan/01-contracts.md](docs/plan/01-contracts.md) | Frozen shared code: data models, config schema, renderer + widget base classes |
| [docs/plan/02-module-api.md](docs/plan/02-module-api.md) | Every public function/class signature (WP-00 turns it into stubs) |
| [docs/plan/03-cesium-js-api.md](docs/plan/03-cesium-js-api.md) | Python ↔ browser contract, Cesium setup per data source, frame-capture loop |
| [docs/plan/wp/](docs/plan/wp/) | One spec per work package, WP-00 … WP-20 |
| [docs/plan/STATUS.md](docs/plan/STATUS.md) | Progress tracker (orchestrator keeps it current) |

---

## 1. What we are building

```bash
uv run gpxflyover render demo.gpx --provider swisstopo --format vertical \
    --photos ~/Pictures/demo-run -o demo_vertical.mp4
```

Input: one GPX file (+ optional folder of photos). Output: an H.264 MP4 showing the route on **real 3D terrain with
aerial imagery**, filmed by a smooth drone-like camera from above, with a **live data overlay (HUD)**.

### 1.1 v1 scope (decided with the user on 2026-12-21)

| Area | In v1 |
|---|---|
| 3D data sources ("providers") | `cesium`: Cesium World Terrain + Cesium ion aerial imagery (global, free ion token) · `swisstopo`: swissALTI3D terrain + SWISSIMAGE 10 cm (Switzerland only, no key) · `google3d`: Google Photorealistic 3D Tiles (3D trees and buildings) |
| Formats | `landscape` 1920×1080 · `vertical` 1080×1920 · `square` 1080×1080 — 30 fps, H.264 MP4, each with its own HUD layout |
| HUD | pace or speed, heart rate (+ zone colour), cadence, altitude, distance, elapsed time, clock time, elevation gain, gradient, elevation profile with progress, mini-map, title |
| 3D scene | travelled track coloured by speed/HR/grade/elevation, remaining track dimmed, glowing position marker, **real sun position + terrain shadows** at the activity's date/time, **OSM peak and place labels**, photo pins |
| Camera | **auto-director**: chase, side, front, orbit and overview shots with smooth blended transitions; terrain clearance; line-of-sight (occlusion) avoidance; deterministic (seeded) |
| Extras | **geotagged photos** (EXIF GPS or time): movement pauses briefly while the photo card is shown and the camera orbits |
| Not in v1 (architecture leaves room) | intro/outro title & summary cards, 4K, background music, multiple tracks, air tracks (paragliding), offline Python renderer, GUI, FIT/TCX input |

### 1.2 Demo track — facts that drive the defaults

`demo.gpx` (profiled 2026-12-21): Garmin Connect export, GPX 1.1, with a track name,
`<type>running</type>`, 2026-12-18 08:53:46 → 09:54:43 UTC (1 h 01 min), **1,198 points, 1 segment**,
sampling every 1–8 s (median 3 s, Garmin "smart recording"), **11.7 km loop** (start/end 89 m apart),
elevation 436–625 m (raw gain 427 m, **≈ 350 m with 3 m hysteresis**), barometric elevation (0.2 m steps),
extensions **`hr`** (108–191 bpm) and **`cad`** (median 77) in Garmin TrackPointExtension v1 (prefix `ns3`),
no pauses, extent 2.8 km × 2.2 km near Zurich (inside Switzerland, so all three providers apply).

Consequences:
* Small extent → automatic camera range ≈ 600 m (not the 1.5–3 km a long ride needs) — range scales with extent.
* Garmin stores running cadence per leg → display × 2 (≈ 154 steps/min) for running/walking/hiking.
* Points only every 1–8 s → every per-frame value is interpolated; heading needs smoothing.
* Running → HUD shows **pace (min/km)** by default; cycling would show km/h.
* December, ~10:00 local → low sun, long shadows: a good test of the real-sun feature.
* **Privacy:** the file is a personal route. It is git-ignored; tests that need it skip when it is absent.

## 2. Key decisions (and why)

1. **Renderer = CesiumJS in Chromium, driven from Python by Playwright.** Closest scriptable equivalent of Google
   Earth; one engine serves all three providers; we control every frame (manual render loop + wait-until-tiles-loaded).
   *Rejected:* Google Earth Studio (browser-only, cannot be automated, imagery licence excludes commercial use),
   Google Earth Pro movie maker (GUI only), PyVista/Blender mesh rendering (less realistic; not selected),
   Mapbox/MapLibre (fine terrain, but weaker globe, lighting and 3D-tiles support).
2. **Python owns all logic** (parsing, metrics, timeline, camera, HUD, encoding). JavaScript only draws the 3D scene
   from data it is given, so almost everything is unit-testable without a browser.
3. **Two-pass frames.** The renderer writes raw 3D frames (JPEG) into a run directory; the HUD is composited later
   in Pillow and piped into ffmpeg. HUD tweaks re-encode in minutes without re-rendering 3D; interrupted renders resume.
4. **Heights.** GPX elevation (barometric, above mean sea level) is used only for HUD numbers and the profile.
   Everything placed in 3D (track, marker, camera, labels, pins) uses heights sampled from the active provider's own
   surface (`Renderer.sample_heights`). This avoids the ellipsoid/geoid offset (≈ 50 m in Switzerland) that would
   otherwise float or bury the track.
5. **Deterministic output.** Same GPX + config → same camera path, shot list (seeded RNG), HUD and frame names.
6. **uv for everything.** `uv init --package`, dependencies via `uv add`, committed `uv.lock`, `uv run` for tools and
   tests. Python **3.13** pinned with `uv python pin 3.13` (Homebrew's 3.15 is too new for some wheels; uv downloads
   3.13 itself). Agents only use `uv run --frozen …`; only the orchestrator changes dependencies.
7. **Skeleton-first for Haiku.** WP-00 creates every module with the exact signatures and docstrings from
   `02-module-api.md`; later agents only fill in bodies. A contract test fails if a public signature changes.
8. **Attribution stays in the picture.** Cesium's on-screen credits (Cesium ion, Google logo, data providers,
   © swisstopo) are captured with each frame; HUD layouts keep that corner free.

## 3. Architecture

```
GPX ─► io.gpx_reader ─► RawTrack ─► processing.clean ─► Track ─► processing.metrics ─► Metrics
photos/ ─► enrich.photos ─► Photo[] + Hold[]        OSM Overpass ─► enrich.osm_labels ─► PlaceLabel[]
                │                                                        │
                ▼                                                        │
     timeline.build_timeline ─► Timeline ─► frames.build_frame_states ─► FrameState[F]
                                                        │
          ┌─────────────────────────────────────────────┴───────────────────────┐
          ▼                                                                     ▼
render.cesium.CesiumRenderer (Playwright → Chromium → CesiumJS)      camera.director ─► Shot[]
  open() · sample_heights() ◄──────── HeightSampler ─────────────── camera.planner ─► CameraPose[F]
  load_scene(SceneSpec) · render_frame() ─► run_dir/frames/000123.jpg   (resumable)
                                                        │
                                                        ▼
               hud.compositor (Pillow widgets, per-format layout) ─► video.encoder (ffmpeg pipe) ─► out.mp4
```

Pipeline stages (`pipeline.render`):
1. **Read & clean** — `read_gpx` → `clean_track` → `compute_metrics`.
2. **Enrich** — timezone; photos (`find_photos` → `read_photo_meta` → `match_photos` → `thin_photos` → `make_holds`);
   labels (`fetch_osm_labels` → `select_labels`, cached).
3. **Time** — `build_timeline` (photo holds included) → `build_frame_states`.
4. **Scene** — open renderer, sample heights for track/labels/photos, `load_scene`.
5. **Camera** — `make_shot_list` (auto mode) → `plan_camera` (sampler = renderer) → `camera.json`.
6. **Render** — raw frames, skipping ones already on disk (resume); a repair pass re-renders frames whose tiles
   timed out. Real-sun lighting falls back to a fixed time of day if the activity took place in darkness.
7. **Compose + encode** — HUD over each frame, piped to ffmpeg. The `compose` command re-runs only this stage.

## 4. Repository layout (target)

```
gpx_visualisation/
├── PLAN.md  README.md  pyproject.toml  uv.lock  .python-version (3.13)
├── .env.example            # CESIUM_ION_TOKEN=  GOOGLE_MAPS_API_KEY=   (real .env is git-ignored)
├── .gitignore              # .env, .gpxflyover/, *.mp4, *.gpx (except tests/fixtures), spikes/out/
├── LICENSE (MIT)  CHANGELOG.md  CONTRIBUTING.md  SECURITY.md
├── .editorconfig  .gitattributes  .pre-commit-config.yaml   # ruff via uv, secret/personal-data guards
├── .github/                # workflows/ci.yml (ruff + pytest, Ubuntu and macOS), dependabot.yml, PR template
├── demo.gpx                            # demo track (user data, never committed)
├── docs/plan/                          # this plan
├── spikes/                             # WP-01 throw-away spike + REPORT.md
├── scripts/                            # snapshot_contracts.py, hud_preview.py, make_demo_photos.py
├── src/gpxflyover/
│   ├── __init__.py  __main__.py  cli.py  config.py  models.py  pipeline.py  workdir.py
│   ├── geo.py  smoothing.py  timeline.py  frames.py
│   ├── presets/            landscape.yaml  vertical.yaml  square.yaml  draft.yaml
│   ├── io/                 gpx_reader.py
│   ├── processing/         clean.py  metrics.py
│   ├── enrich/             osm_labels.py  photos.py  timezone.py
│   ├── camera/             rig.py  shots.py  planner.py  director.py  occlusion.py
│   ├── render/             base.py  fake.py
│   │   └── cesium/         renderer.py  server.py  providers.py  web/index.html  web/app.js
│   ├── hud/                base.py  units.py  fonts.py  theme.py  layouts.py  compositor.py
│   │   └── widgets/        stats.py  title.py  photo_card.py  elevation.py  minimap.py
│   └── video/              encoder.py
└── tests/                  conftest.py  fixtures/  contract_snapshot.json  test_*.py
```

## 5. Prerequisites (user)

* **Cesium ion token** (free Community account, non-commercial use) in `.env` as `CESIUM_ION_TOKEN=…`. Needed by
  the `cesium` provider and by `google3d` through ion. Google 3D Tiles via ion count against roughly 1,000 sessions
  per month on the free plan (each renderer start that loads the tileset uses one). Needed before WP-01.
* Optional `GOOGLE_MAPS_API_KEY` (Map Tiles API enabled, Google Cloud billing) to use Google directly instead of ion.
* `swisstopo` needs no key. Internet is required for tiles, the CesiumJS CDN and the OSM Overpass API.
* Already on this Mac (checked 2026-12-21): uv 0.14.0, ffmpeg 9.1 (Homebrew), Google Chrome, Playwright browser cache
  (chromium-1223), Apple M2 with 16 GB and Metal 4. Node is installed but not needed.
* **Git:** approved by the user on 2026-12-21, MIT licence. The orchestrator initialises the repository at gate G0
  (professional repo files included) and commits at every gate: a wave's work on `wave/<n>-<topic>`, merged into
  `main` once the gate passes. Agents never run git.

## 6. Work packages, waves and gates

| WP | Title | Wave | Needs | Size |
|---|---|---|---|---|
| [WP-00](docs/plan/wp/WP-00-scaffold.md) | uv scaffold, contracts, stubs, fixtures | 0 | — | M |
| [WP-01](docs/plan/wp/WP-01-cesium-spike.md) | Cesium headless rendering spike | 0 | ion token | M |
| [WP-02](docs/plan/wp/WP-02-gpx-reader.md) | GPX reader | 1 | 00 | S |
| [WP-03](docs/plan/wp/WP-03-geo-smoothing.md) | Geodesy and smoothing utilities | 1 | 00 | M |
| [WP-04](docs/plan/wp/WP-04-hud-foundation.md) | HUD foundation: units, fonts, theme, colour maps | 1 | 00 | M |
| [WP-05](docs/plan/wp/WP-05-encoder.md) | Video encoder (ffmpeg pipe) | 1 | 00 | S |
| [WP-06](docs/plan/wp/WP-06-cesium-core.md) | Cesium renderer core (Python driver + JS app) | 1 | 00, 01 | L |
| [WP-07](docs/plan/wp/WP-07-clean-metrics.md) | Track cleaning and metrics | 2 | 02, 03 | M |
| [WP-08](docs/plan/wp/WP-08-timeline-frames.md) | Timeline and per-frame states | 2 | 03 | M |
| [WP-09](docs/plan/wp/WP-09-camera.md) | Camera rig, shots, planner, terrain clearance | 2 | 03 | L |
| [WP-10](docs/plan/wp/WP-10-hud-widgets-a.md) | HUD widgets: stats, title, photo card | 2 | 04 | M |
| [WP-11](docs/plan/wp/WP-11-hud-widgets-b.md) | HUD widgets: elevation profile, mini-map | 2 | 03, 04 | M |
| [WP-12](docs/plan/wp/WP-12-osm-labels.md) | OSM peak and place labels | 2 | 03 | S |
| [WP-13](docs/plan/wp/WP-13-photos.md) | Geotagged photos and timezone | 2 | 03 | M |
| [WP-14](docs/plan/wp/WP-14-fake-renderer.md) | Fake renderer (test double) | 2 | 03 | S |
| [WP-15](docs/plan/wp/WP-15-director.md) | Auto-director and occlusion avoidance | 3 | 09 | M |
| [WP-16](docs/plan/wp/WP-16-layouts-compositor.md) | HUD layouts (3 formats) and compositor | 3 | 05, 10, 11 | M |
| [WP-17](docs/plan/wp/WP-17-cesium-features.md) | Cesium scene: coloured track, sun and shadows, labels, photo pins | 3 | 06 | M |
| [WP-18](docs/plan/wp/WP-18-pipeline.md) | Work dir, pipeline, resume | 4 | all above | L |
| [WP-19](docs/plan/wp/WP-19-cli.md) | CLI, presets, doctor | 4 | 18 (API) | M |
| [WP-20](docs/plan/wp/WP-20-e2e.md) | End-to-end verification, tuning, README | 5 | all | L |

```
Wave 0:  WP-00 (scaffold) ║ WP-01 (spike)                        → Gate G0
Wave 1:  WP-02 ║ WP-03 ║ WP-04 ║ WP-05 ║ WP-06                     → Gate G1
Wave 2:  WP-07 ║ WP-08 ║ WP-09 ║ WP-10 ║ WP-11 ║ WP-12 ║ WP-13 ║ WP-14  → Gate G2
Wave 3:  WP-15 ║ WP-16 ║ WP-17                                     → Gate G3
Wave 4:  WP-18 ║ WP-19                                             → Gate G4
Wave 5:  WP-20 (orchestrator-led; Haiku for fixes and docs)       → Gate G5 = v1 done
```
Wave 2 may be dispatched as 2a (07, 08, 09, 12) and 2b (10, 11, 13, 14) to keep reviews manageable.
Inside a wave no two WPs own the same file, so agents work in one checkout without worktrees.

### Gates (run by the orchestrator; generic checklist in 00-agent-protocol.md)
* **G0** — `uv run --frozen pytest -q` green on stubs and fixtures; `tests/test_contracts.py` green; spike REPORT read.
  Write the measured defaults into `config.py` (`browser_args`, `headless`, `tile_timeout_s`) and `03-cesium-js-api.md`
  (swisstopo sampling level, `createGooglePhotorealistic3DTileset` call form, credits CSS). Look at the spike screenshots.
* **G1** — the reader parses the demo (1,198 points, `hr`+`cad`, type running); encoder output plays; the Cesium core
  renders a demo-area frame for all three providers (`pytest -m cesium`); sampled heights are plausible.
* **G2** — demo metrics: distance 11.6–11.8 km, gain 300–400 m, moving time ≈ 61 min; camera poses contain no NaN
  and stay above ground; widget snapshot PNGs reviewed by eye.
* **G3** — shot list deterministic and varied; `scripts/hud_preview.py` PNGs for all three layouts reviewed;
  Cesium test frames show the coloured track, labels, shadows and a photo pin.
* **G4** — fake-backend E2E render produces an MP4 with the right size, fps and frame count; resume skips existing
  frames; `gpxflyover --help`, `info` and `doctor` work.
* **G5** — real renders of the demo: 10 s `draft` clips for each provider × format, one full 60 s landscape render at
  `standard`; visual QA; README written. v1 done.

## 7. Orchestration in short

* Dispatch with the Agent tool: `subagent_type: "general-purpose"`, `model: "haiku"`, `effort: "medium"`, prompt from
  the template in `00-agent-protocol.md`. One message per wave, so its agents run in parallel.
* Context per agent: protocol + its own WP file + its stub files + `models.py`/`config.py`; extra facts (spike
  findings, gate decisions) go into the prompt's "Context from earlier gates" block.
* The orchestrator alone edits contracts, runs `uv add`, fixes cross-module integration problems, updates
  `STATUS.md`, and commits (with the user's OK). Large fixes go back to a fresh Haiku agent with a focused prompt.

## 8. Performance and budgets

* 60 s × 30 fps = 1,800 frames. Expected 0.3–1.5 s per frame (tile streaming dominates) → 10–45 min per full
  render. The `draft` preset (⅓ size, 10 fps, no shadows) ≈ 2–5 min. Compositing + encoding ≈ 1–3 min.
* Disk: JPEG q92 at 1080p ≈ 0.4–0.8 MB per frame → 1–1.5 GB per run directory (`--clean` removes frames after encoding).
* Agent work: 21 Haiku runs plus a few fix-ups; wall clock ≈ 4–6 h including gates and test renders.

## 9. Licensing and attribution (personal use)

* **Cesium ion** Community plan: non-commercial use; credits must stay visible (they are captured in the frames).
* **Bing imagery via ion** must not be mixed with non-Bing imagery or Google data. So `google3d` loads no Bing layer
  and `swisstopo` uses only swisstopo layers.
* **Google Photorealistic 3D Tiles**: Google logo and data attributions must stay visible; no caching or offline use,
  so `google3d` runs in a fresh, non-persistent browser profile; no measuring heights or distances from the 3D mesh
  beyond placing our own overlay.
* **swisstopo** open government data: free; credit "© swisstopo" (shown by the imagery provider credit).
* **OpenStreetMap / Overpass**: "© OpenStreetMap contributors" (ODbL) in the README and video description; Overpass
  responses are cached per bounding box and sent with a generic User-Agent.
* Commercial use of the videos needs a separate check of each provider's terms.

## 10. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Headless Chromium falls back to software WebGL (slow) or breaks on Apple Silicon | WP-01 measures headless vs headed and the flag sets; config keeps `headless`, `browser_channel`, `browser_args` switchable |
| Frames captured before tiles finish loading (blurry or missing terrain) | Wait loop: `tilesLoaded` for N consecutive iterations, timeout, `RenderStats.tiles_loaded`; a repair pass re-renders timed-out frames |
| swisstopo `layer.json` lacks tile availability, so `sampleTerrainMostDetailed` fails | WP-01 finds a working level for `sampleTerrain(provider, level, …)`; fallback: Cesium World Terrain sampling + measured offset |
| Google quota (~1,000 sessions/month via ion) or billing | One renderer session per render; `draft` defaults to `cesium`; doctor prints a reminder |
| Bing retirement in ion (announced for 2026–2028) | Imagery choice lives in `providers.py`; ion's Google 2D satellite asset as a fallback (decided at G0 from spike output) |
| Noisy GPS makes the camera shake | Gaussian smoothing of positions and heading, heading from look-ahead, transitions with smoothstep |
| Camera inside a hill or view blocked by a ridge | Clearance: rolling max + smoothing; occlusion test along the line of sight with batched height samples |
| Haiku agents drift from contracts | Stubs with signatures, contract snapshot test, frozen files, small WPs, review gates |
| Long renders interrupted | Atomic frame writes, resume by scene hash, `compose` re-runs only the HUD |

## 11. Later (not in v1)

Intro/outro title and summary cards (the timeline supports phases), 4K preset, background music (`-i audio -shortest`
in the encoder), multiple tracks (SceneSpec → list), offline PyVista renderer behind the same `Renderer` interface,
FIT/TCX input, a small local web UI. Air tracks (paragliding) came after v1 as `track_style.altitude: gps`: the GPS
altitude lined up with the ground at take-off and landing, which needs no geoid model.
