<div align="center">

# gpxflyover

**Turn a GPX track into a cinematic 3D flyover video: real terrain, a camera that films itself, and live activity data.**

![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13-3776AB?logo=python&logoColor=white)
![uv](https://img.shields.io/badge/packaged%20with-uv-DE5FE9)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![Status](https://img.shields.io/badge/status-in%20development-orange)

</div>

> **Status: early development.** The design is complete ([PLAN.md](PLAN.md)) and the implementation is being built
> in waves ([progress](docs/plan/STATUS.md)). Waves 1 to 4 of 5 are done: GPX reading and cleaning, metrics, timeline,
> the auto-director camera, HUD layouts, map labels, photo pins, sun lighting, the CesiumJS renderer, video
> encoding, the resumable render pipeline and the commands below work and are tested. Wave 5 checks
> full-quality renders with every map provider and finishes this README.

## What it does

gpxflyover reads a GPX file (from Garmin, Strava, Komoot, …) and renders an MP4 in which a drone-like camera follows
your route across real 3D terrain and aerial imagery, while an overlay shows your pace, heart rate, altitude and more,
second by second.

## Features

- **Real 3D terrain** from three sources: Cesium World Terrain with aerial imagery (worldwide), swisstopo
  swissALTI3D with SWISSIMAGE 10 cm (Switzerland, no account needed), or Google Photorealistic 3D Tiles (3D
  buildings and trees).
- **Auto-director camera**: chase, side, front, orbit and overview shots with smooth transitions. It keeps clear of
  the terrain, avoids ridges that would block the view, and is seeded, so a re-render gives the same video.
- **Live data overlay**: pace or speed, heart rate with zone colours, cadence, altitude, distance, elapsed and clock
  time, elevation gain, gradient, an elevation profile and a mini-map.
- **Real sun and shadows** for the date and time of your activity.
- **Peak and place labels** from OpenStreetMap.
- **Geotagged photos**: the movement pauses while a photo card is shown and the camera circles the spot.
- **Three formats**: 16:9 (1920×1080), 9:16 (1080×1920) and 1:1 (1080×1080), 30 fps, H.264.
- **Resumable renders**, and overlay-only re-encoding in minutes without re-rendering the 3D frames.

## How it works

```text
GPX ─► parse & clean ─► metrics ─► timeline ─► per-frame state ─┬─► auto-director ─► camera path
                                                                │
              CesiumJS in headless Chromium (Playwright) ◄──────┘
                              │  raw 3D frames (JPEG, resumable)
                              ▼
              Pillow overlay compositor ─► ffmpeg (H.264) ─► video.mp4
```

Python does all the logic: parsing, metrics, camera, overlay and encoding. The browser only draws the 3D scene it is
given. Everything placed in 3D takes its height from the map provider's own terrain, so the track never floats or
sinks.

## Requirements

- macOS or Linux (developed on macOS with Apple silicon)
- [uv](https://docs.astral.sh/uv/) 0.14 or newer; it installs Python 3.13 and every dependency
- Internet access (map tiles, CesiumJS, OpenStreetMap)
- A free [Cesium ion](https://ion.cesium.com/signup) access token for the `cesium` and `google3d` providers
  (`swisstopo` needs none)
- Optional: ffmpeg on `PATH` (a bundled ffmpeg is used otherwise)

## Installation

```bash
# inside a clone of this repository
uv sync
uv run playwright install chromium
cp .env.example .env          # then paste your CESIUM_ION_TOKEN
uv run gpxflyover --help
```

## Usage

```bash
# Inspect a track: distance, climb, pace, heart rate, which map sources cover it
uv run gpxflyover info my-run.gpx

# Quick low-resolution preview (a few minutes)
uv run gpxflyover render my-run.gpx --preview

# Full-quality vertical video on Swiss terrain, with photos
uv run gpxflyover render my-run.gpx --provider swisstopo --format vertical --photos ~/Pictures/my-run -o my-run.mp4

# One frame to check the look
uv run gpxflyover still my-run.gpx --at 0.5 -o check.png

# Change only the overlay (here: imperial units) without re-rendering 3D
uv run gpxflyover compose .gpxflyover/my-run-<hash> --set hud.units=imperial -o my-run-imperial.mp4

# Check the setup: ffmpeg, browser, GPU, tokens, network
uv run gpxflyover doctor
```

### Map data providers

| Provider | Coverage | Terrain and imagery | Needs |
|---|---|---|---|
| `cesium` | worldwide | Cesium World Terrain + Cesium ion aerial imagery | Cesium ion token |
| `swisstopo` | Switzerland | swissALTI3D + SWISSIMAGE 10 cm | nothing |
| `google3d` | many cities and landscapes worldwide | Google Photorealistic 3D Tiles | Cesium ion token, or a Google Maps API key with `renderer.google_tiles_via: key`; each render starts one session, which counts against the account's quota |

### Formats and presets

| Preset | Output | Typical use |
|---|---|---|
| `landscape` (default) | 1920×1080 | YouTube, desktop |
| `vertical` | 1080×1920 | Reels, Shorts, TikTok |
| `square` | 1080×1080 | social feeds |
| `draft` | ⅓ size, 10 fps, no shadows | fast previews (`--preview`) |

### Configuration

Settings are layered: defaults ← presets ← YAML file (`--config`) ← command-line options ← `--set section.key=value`.
Every setting and its default is defined in [`src/gpxflyover/config.py`](src/gpxflyover/config.py).

```yaml
video: {format: vertical, duration_s: 45}
renderer: {provider: swisstopo, quality: high}
camera: {mode: auto, pitch_deg: -40}
hud: {units: metric, stats: [pace, hr, altitude, distance, elapsed, gain]}
```

## Development

```bash
uv run pytest                      # fast unit tests, offline
uv run pytest -m cesium            # renderer tests: browser, internet and token
uv run ruff check . && uv run ruff format --check .
uvx pre-commit install             # git hooks: ruff, plus guards against secrets and personal data
```

Conventions are in [CONTRIBUTING.md](CONTRIBUTING.md). The architecture, design decisions and work-package
specifications are in [PLAN.md](PLAN.md) and [docs/plan/](docs/plan/).

```text
src/gpxflyover/
├── io/, processing/          GPX reading, cleaning, metrics
├── timeline.py, frames.py    video timeline and per-frame state
├── camera/                   rig, shots, auto-director, terrain clearance, occlusion
├── render/                   renderer interface, CesiumJS renderer, offline test renderer
├── hud/                      overlay widgets, layouts per format, compositor
├── enrich/                   OpenStreetMap labels, photos, time zones
├── video/                    ffmpeg encoder
└── pipeline.py, cli.py       orchestration and command line
```

## Roadmap

v1 covers everything above. Planned later: intro and outro cards, 4K, background music, several tracks in one video,
paragliding and flight tracks, an offline renderer, and FIT/TCX input. See [PLAN.md §11](PLAN.md#11-later-not-in-v1).

## Data, attribution and privacy

- Map data remains © its providers: Cesium ion, Google, swisstopo, and © OpenStreetMap contributors (ODbL). Their
  on-screen credits are kept visible in every frame and must not be removed.
- The Cesium ion Community plan is for non-commercial use. Check each provider's terms before using videos
  commercially.
- Your GPX files and photos stay on your computer. Tile servers see which area is rendered, and the label lookup sends
  the track's bounding box to the Overpass API (`--no-labels` turns it off).
- Personal GPX files and `.env` are git-ignored and blocked by a pre-commit hook.

## License

[MIT](LICENSE) © 2026 Daniel Košč. The licence covers the code, not map data or rendered imagery.

## Acknowledgements

Built on [CesiumJS](https://cesium.com/platform/cesiumjs/), [Playwright](https://playwright.dev/python/),
[swisstopo](https://www.swisstopo.admin.ch/) open data, [OpenStreetMap](https://www.openstreetmap.org/) contributors,
gpxpy, NumPy, SciPy, Pillow, Typer and Rich.
