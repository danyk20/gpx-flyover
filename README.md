<div align="center">

# gpxflyover

**Turn a GPX track into a cinematic 3D flyover video: real terrain, a camera that films itself, and live activity data.**

<img src="docs/images/readme_landscape.jpg" alt="Flyover of the Hardergrat ridge with Lake Brienz, Lake Thun and Interlaken" width="800">

<sub>The Hardergrat from Interlaken Ost to Brienzer Rothorn, rendered with the default camera. Route © OpenStreetMap
contributors (ODbL); terrain and imagery © swisstopo; walking times modelled, not recorded.</sub>

![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13-3776AB?logo=python&logoColor=white)
![uv](https://img.shields.io/badge/packaged%20with-uv-DE5FE9)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![Status](https://img.shields.io/badge/status-v1%20complete-brightgreen)

</div>

> **Status:** everything planned for v1 works (package version 0.1.0, not yet released). See
> [CHANGELOG.md](CHANGELOG.md) for what it contains. The design is in [PLAN.md](PLAN.md).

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
- **Three formats**: 16:9 (1920×1080), 9:16 (1080×1920) and 1:1 (1080×1080), 30 fps.
- **Small files at high quality**: H.264, HEVC (H.265), VP9 or AV1, with quality defaults tuned with VMAF, encoded on
  the Mac's hardware encoder when it has one.
- **Resumable renders**, and re-encoding with a new overlay or codec without re-rendering the 3D frames (22 s for a
  60 s 1080p video on an M2).

## How it works

```text
GPX ─► parse & clean ─► metrics ─► timeline ─► per-frame state ─┬─► auto-director ─► camera path
                                                                │
              CesiumJS in headless Chromium (Playwright) ◄──────┘
                              │  raw 3D frames (JPEG, resumable)
                              ▼
              Pillow overlay compositor ─► ffmpeg (H.264, HEVC, VP9, AV1) ─► video.mp4
```

Python does all the logic: parsing, metrics, camera, overlay and encoding. The browser only draws the 3D scene it is
given. Everything placed in 3D takes its height from the map provider's own terrain, so the track never floats or
sinks. Google's 3D tiles also hold trees and buildings, so there the track takes its height from a bare-ground terrain
model (see [Track height](#track-height)).

## Requirements

- macOS or Linux (developed on macOS with Apple silicon)
- [uv](https://docs.astral.sh/uv/) 0.14 or newer; it installs Python 3.13 and every dependency
- Internet access (map tiles, CesiumJS, OpenStreetMap)
- A free [Cesium ion](https://ion.cesium.com/signup) access token for the `cesium` and `google3d` providers
  (`swisstopo` needs none)
- Optional: ffmpeg on `PATH` (a bundled ffmpeg is used otherwise)

## Installation

```bash
git clone https://github.com/danyk20/gpx-flyover.git
cd gpx-flyover
uv sync
uv run playwright install chromium
cp .env.example .env          # then paste your CESIUM_ION_TOKEN
uv run gpxflyover --help
```

## Usage

```bash
# Inspect a track: distance, climb, pace, heart rate, which map sources cover it
uv run gpxflyover info my-run.gpx

# Quick low-resolution preview (a 60 s preview takes 35 to 50 s, see Performance)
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

Useful flags for `render`:

- `--no-labels`: skip the place labels, so no request goes to Overpass.
- `--no-resume`: delete the earlier frames of this scene and render them all again.
- `--clean`: delete the frame files after the MP4 is written, to save disk space.

Press Ctrl-C to stop a render. It exits with code 130 and saves its progress. Run the same command again to resume.
Frames that are already rendered are kept. See [Resume and run directories](#resume-and-run-directories).

### Map data providers

| Provider | Coverage | Terrain and imagery | Needs |
|---|---|---|---|
| `cesium` | worldwide | Cesium World Terrain + Cesium ion aerial imagery | Cesium ion token |
| `swisstopo` | Switzerland | swissALTI3D + SWISSIMAGE 10 cm | nothing |
| `google3d` | many cities and landscapes worldwide | Google Photorealistic 3D Tiles | Cesium ion token, or a Google Maps API key with `renderer.google_tiles_via: key`; each render starts one session, which counts against the account's quota |

The keys come from your Cesium ion account (`CESIUM_ION_TOKEN`) and from Google Cloud (`GOOGLE_MAPS_API_KEY`, used only
with `renderer.google_tiles_via: key`). Put them in `.env` in the project folder, or set them as environment variables;
an existing environment variable wins over `.env`. gpxflyover never writes keys to files or logs.

Choose the provider by area:

- `swisstopo`: the best detail inside Switzerland. It needs no account.
- `cesium`: anywhere in the world.
- `google3d`: cities, with 3D buildings and trees. It uses the quota.

### Track height

The line and the marker follow the ground, 3 m above it (`renderer.track_offset_m`). With `google3d`, the 3D tiles
include trees and buildings, so the line takes the bare ground from a terrain model instead. Inside Switzerland that is
swisstopo's terrain, credited on screen. Elsewhere it is Cesium World Terrain, which needs `CESIUM_ION_TOKEN` even
with `renderer.google_tiles_via: key`. Where the line runs under trees or roofs, it shows through them faintly, in its
colours. Without a terrain model the line runs over the treetops and roofs, and the render logs a warning.

For a flight (paragliding, hang gliding, a balloon), follow the GPS altitude instead:

```bash
uv run gpxflyover render my-flight.gpx --set track_style.altitude=gps
```

The track has to start and end on the ground. gpxflyover lines the GPS altitude up with the ground at take-off and
landing, which also removes the altimeter's drift. The line never goes below the ground, and the camera aims at the
pilot rather than at the ground below. Climbs and sinks of up to 60 m/s count as real, not as GPS errors (10 m/s on
foot or by bike).

### Formats and presets

| Preset | Output | Typical use |
|---|---|---|
| `landscape` (default) | 1920×1080 | YouTube, desktop |
| `vertical` | 1080×1920 | Reels, Shorts, TikTok |
| `square` | 1080×1080 | social feeds |
| `draft` | ⅓ size, 10 fps, no shadows | fast previews (`--preview`) |

<p align="center">
  <img src="docs/images/readme_vertical.jpg" alt="Vertical 9:16 frame of the Hardergrat" width="270">
  <img src="docs/images/readme_square.jpg" alt="Square 1:1 frame of the Hardergrat with the chase camera" width="360">
</p>

<p align="center"><sub>Vertical (9:16) and square (1:1) frames of the same route. Route © OpenStreetMap contributors
(ODbL); terrain and imagery © swisstopo.</sub></p>

### Camera

In `auto` mode (the default) the auto director strings together overview, orbit, front, side and chase shots. It
keeps the camera clear of the terrain and circles a spot when a photo is shown. `camera.mode` also accepts `chase`,
`side`, `front`, `orbit` or `overview`; any of these uses that one shot for the whole video.

<p align="center">
  <img src="docs/images/readme_overview.jpg" alt="Overview shot of the Hardergrat" width="400">
  <img src="docs/images/readme_chase.jpg" alt="Chase camera on the rock ridge above Lake Brienz" width="400">
</p>

<p align="center"><sub>Left: overview shot. Right: chase camera on the rock ridge above Lake Brienz. Route ©
OpenStreetMap contributors (ODbL); terrain and imagery © swisstopo.</sub></p>

### Configuration

Settings are layered: defaults ← presets ← YAML file (`--config`) ← command-line options ← `--set section.key=value`.
Every setting and its default is defined in [`src/gpxflyover/config.py`](src/gpxflyover/config.py).

```yaml
video: {format: vertical, duration_s: 45}
renderer: {provider: swisstopo, quality: high}
camera: {mode: chase, range_m: 1500, pitch_deg: -30}
hud: {units: metric, stats: [pace, hr, altitude, distance, elapsed, gain]}
```

`pitch_deg` takes effect with `camera.mode: chase`. In `mode: auto` the director picks each shot's pitch itself.
`range_m` sets the camera distance in every mode.

The most useful keys of each section, with their defaults:

| Section | Keys (default) |
|---|---|
| `video` | `format` (`landscape`), `width` (null), `height` (null), `scale` (1.0), `fps` (30), `duration_s` (60.0), `codec` (`h264`), `encoder` (`auto`), `bitrate_mbps` (null), `crf` (null), `vt_quality` (null), `x264_preset` (`slow`), `frame_ext` (`jpg`), `jpeg_quality` (92) |
| `renderer` | `backend` (`cesium`), `provider` (`cesium`), `cesium_version` (`1.148.1`), `browser_channel` (`chromium`), `google_tiles_via` (`ion`), `quality` (`standard`), `tile_timeout_s` (30.0), `persistent_cache` (true) |
| `camera` | `mode` (`auto`), `range_m` (null), `pitch_deg` (-35.0), `fov_deg` (60.0), `min_clearance_m` (60.0), `avoid_occlusion` (true), `shot_min_s` (5.0), `shot_max_s` (10.0), `transition_s` (2.0), `orbit_deg_per_s` (12.0), `seed` (7) |
| `timeline` | `pacing` (`time`), `compress_pauses` (true), `pause_factor` (0.02) |
| `metrics` | `speed_window_s` (15.0), `elevation_window_s` (21.0), `gain_threshold_m` (3.0), `grade_window_m` (40.0), `moving_speed_kmh` (1.0), `min_pause_s` (20.0) |
| `lighting` | `mode` (`real`), `fixed_local_time` (`11:00`), `shadows` (true), `terrain_shading` (false), `timezone` (`auto`) |
| `track_style` | `color_by` (`speed`), `width_px` (6.0), `show_remaining` (true), `altitude` (`ground`) |
| `labels` | `enabled` (true), `kinds` (`peak`, `city`, `town`, `village`, `water`), `max_labels` (20), `max_distance_m` (2500.0), `overpass_url` (`https://overpass-api.de/api/interpreter`) |
| `photos` | `folder` (null), `max_distance_m` (150.0), `time_offset_s` (0.0), `hold_s` (2.0), `display_s` (3.5), `max_photos` (15), `min_gap_s` (6.0) |
| `hud` | `enabled` (true), `units` (`metric`), `speed_mode` (`auto`), `stats` (pace, hr, altitude, distance, elapsed, gain, grade, cadence), `hr_max` (null), `title` (null), `subtitle` (null), `show_minimap` (true), `show_elevation` (true) |
| `work_dir` | `.gpxflyover` |

`null` means `None` in `config.py`. The table lists the keys you are most likely to change. Read `config.py` for the
rest.

### Photos

Pass a folder of JPEG photos with `--photos DIR` or `photos.folder`. gpxflyover reads the EXIF capture time (and its
offset) and the GPS position of each photo. It places a photo by GPS first: the nearest track point within
`photos.max_distance_m` (150 m). If that fails, it places the photo by its capture time. A photo with neither is not
placed, and the log says so.

- `photos.time_offset_s` corrects a camera whose clock is wrong. It is added to every photo time.
- At each photo the movement pauses for `photos.hold_s` (2 s of video). The photo card stays on screen for
  `photos.display_s` (3.5 s).
- A photo that is less than `photos.min_gap_s` (6 s of video) after the previous card is skipped. The log says how
  many photos were skipped.

To try the feature with sample photos, run:

```bash
uv run --frozen python scripts/make_demo_photos.py my-run.gpx out/demo-photos --count 3
```

The script writes sample JPEGs at evenly spaced points along the track. Each has its time and GPS position set, and
shows its number and local time. `--count` sets how many photos to write (default 3).

### Video encoding

`video.codec` picks the codec. The output's file suffix picks the container.

| `video.codec` | Plays in | Output files |
|---|---|---|
| `h264` (default) | every player, browser and platform | `.mp4`, `.mov`, `.mkv` |
| `hevc` (H.265) | Apple devices, most phones and browsers (Windows: HEVC Video Extensions) | `.mp4`, `.mov`, `.mkv` |
| `vp9` | Chrome, Firefox, Edge, VLC; QuickTime Player may not open it | `.mp4`, `.webm`, `.mkv` |
| `av1` | recent browsers and VLC; QuickTime Player may not open it | `.mp4`, `.webm`, `.mkv` |

`video.encoder: auto` (the default) encodes `h264` and `hevc` on the Mac's hardware encoder (VideoToolbox) when ffmpeg
has it and a short test encode works. Otherwise it uses the software encoder, libx264 or libx265, and it also encodes
again in software if the hardware encoder fails during an encode. `hardware` stops with an error instead, and
`software` never uses the hardware encoder. VP9 (libvpx-vp9) and AV1 (SVT-AV1) always use software encoders. `doctor`
lists the encoders of each codec, and the render summary shows the one used. Other systems use the software encoders:
gpxflyover drives no NVIDIA, Intel or AMD hardware encoder yet.

Without a bitrate, every encoder runs at constant quality: easy frames get fewer bits than detailed ones. The defaults
were tuned with VMAF, which scores from 0 to 100 how close a video looks to its original, on a 20 s clip of a 1080p
Google 3D flyover with its overlay. Each default is the smallest file with a mean VMAF of at least 96 and 95 % of the
frames at 90 or more:

| Codec | Encoder | Default | Google 3D clip | swisstopo clip | Encoding speed (M2) |
|---|---|---|---|---|---|
| `h264` | VideoToolbox (`auto`) | `vt_quality` 52 | 80 MB per minute, VMAF 96.5 | 41 MB per minute, VMAF 96.4 | 190 fps |
| `hevc` | VideoToolbox (`auto`) | `vt_quality` 54 | 69 MB per minute, VMAF 96.2 | 33 MB per minute, VMAF 96.2 | 177 fps |
| `h264` | libx264 (`software`) | `crf` 27 | 72 MB per minute, VMAF 97.2 | 42 MB per minute, VMAF 97.9 | 21–34 fps |
| `hevc` | libx265 (`software`) | `crf` 27 | 86 MB per minute, VMAF 96.8 | 44 MB per minute, VMAF 98.1 | 21–25 fps |
| `vp9` | libvpx-vp9 | `crf` 42 | 64 MB per minute, VMAF 96.7 | 30 MB per minute, VMAF 97.1 | 16–21 fps |
| `av1` | SVT-AV1 | `crf` 44 | 54 MB per minute, VMAF 96.3 | 31 MB per minute, VMAF 97.6 | 55–63 fps |

Sizes are for 1080p at 30 fps. Google 3D's photographed forests and towns need about twice the bits of swisstopo's
imagery. At the same score, libx264 makes files 10 to 15 % smaller than VideoToolbox, but it encodes six to nine
times slower: 1 to 1.5 min for a 60 s 1080p video instead of 10 s. VideoToolbox starts each video a little softer
and reaches its full quality within the first second.

To change the defaults:

- `video.bitrate_mbps`: an average bitrate in Mbit/s instead of constant quality. The file size is then about
  `bitrate_mbps × duration_s / 8` MB: `--set video.bitrate_mbps=8` makes a 60 s video of about 60 MB.
- `video.vt_quality` (1–100, higher is better): VideoToolbox's constant quality.
- `video.crf` (lower is better; 0–51 for libx264 and libx265, 0–63 for VP9 and AV1): the software encoders'
  constant quality.
- `video.x264_preset`: libx264's speed preset (`slow`).

Encoding settings do not change the 3D frames, so `compose` re-encodes a finished run in a different codec:

```bash
uv run gpxflyover compose .gpxflyover/my-run-0123456789 -o flyover.webm --set video.codec=vp9
```

### Resume and run directories

Each render writes to a run directory, `.gpxflyover/<track>-<hash>/`, under `work_dir`. The directory holds:

- `frames/`: the raw 3D frames, one JPEG per frame
- `manifest.json`: the render settings, the status and the outputs
- `camera.json`: the camera plan, so the shots stay the same on a rerun
- `labels.json`: the place labels the frames were drawn with
- `render.log`: the log of this run

The hash covers only the settings that change the 3D frames, the GPX file's bytes and the photo files' names,
sizes and times. HUD and encoding settings are not in the hash. Change them and run `compose` on the run
directory: it re-encodes the existing frames without rendering again.

- A rerun of the same command continues where the last run stopped, and renders only the missing frames.
- Place labels are stored with the run. A resume with stored labels never asks Overpass again. If the stored list is
  empty, the resume asks Overpass again.
- `--no-resume` deletes the frames, `camera.json`, `labels.json` and `manifest.json`, and renders every frame again.
- `--clean` deletes the frames after the MP4 is written. The MP4 and the other files stay. Afterwards `compose` has no
  frames to work with, and a later `render` renders them again.

### Performance

Measured on an Apple M2 (macOS, ANGLE Metal), place labels from the cache:

| Video | Frames | swisstopo | cesium | google3d |
|---|---|---|---|---|
| 10 s draft, 640×360 (16:9) | 100 | 75 ms per frame, 14 s in all | 91 ms, 15 s | 112 ms, 51 s |
| 10 s draft, 360×640 (9:16) | 100 | 67 ms, 12 s | 64 ms, 11 s | 108 ms, 50 s |
| 10 s draft, 360×360 (1:1) | 100 | 60 ms, 11 s | 58 ms, 10 s | 85 ms, 42 s |
| 60 s preview (`--preview`), 640×360 | 600 | 49–50 ms, 35–50 s in all | – | – |
| 60 s standard, 1920×1080, shadows on | 1,800 | 143 ms: 4 min 51 s of rendering, then 19 s of overlay and H.264 encoding; 5.2 min in all | – | – |
| Overlay change only (`compose`), 1920×1080 | 1,800 | 22 s, no browser | – | – |

The 60 s 1080p MP4 was 43 MB with the default H.264 encoding, and 85 MB for the same track on google3d, whose
photographed scenery needs more bits. The run directory, with the JPEG frames, was 1.0 GB. `--clean` removes the
frames after encoding.

Tile downloads dominate the time: the first frames of an area wait for their tiles, and Google 3D tiles load slower.
google3d spends about 35 s per clip on its first tiles. Camera planning takes from 2 s (a 12 km run) to 14 s (a 25 km
mountain route).

### Troubleshooting

Run `uv run gpxflyover doctor` first. It checks ffmpeg, the browser and WebGL, the tokens, the network and the fonts.

- **"WebGL runs in software (SwiftShader)"**: `doctor` reports this when WebGL runs on the CPU. A frame then takes
  about 15 times as long. Keep `renderer.browser_channel` at `chromium` (the default), not `default`, and keep the GPU
  flags in `renderer.browser_args` (`--use-angle=metal` on macOS is set by default).
- **Incomplete frames**: some frames were drawn before their terrain tiles finished loading. `renderer.tile_timeout_s`
  (30 s by default) sets how long a frame waits. After the render, a repair pass redraws these frames. If some still
  are incomplete, the summary shows a count under "Incomplete frames". Rerun the same command to try them again.
- **swisstopo outside Switzerland**: swisstopo only covers Switzerland. `gpxflyover info` shows the provider coverage
  of your track. Use `cesium` or `google3d` for other areas.
- **Missing token**: `cesium` and `google3d` need `CESIUM_ION_TOKEN`. `google3d` with `renderer.google_tiles_via: key`
  needs `GOOGLE_MAPS_API_KEY` instead. `doctor` shows which values are set. It never shows their contents.
- **Overpass overloaded**: `doctor` shows Overpass with a yellow `!` warning. A render waits up to about 3.5 minutes
  for Overpass (three attempts), then continues without place labels. Rerun the command later to get the labels, use
  `--no-labels`, or set `labels.overpass_url` to another Overpass instance.
- **Google 3D quota**: each `google3d` render starts one session, which counts against the quota of your Cesium ion
  or Google account. When the quota is used up, check the account's usage on the provider's site, or use `cesium` or
  `swisstopo`.
- **Two renders at the same time**: the second render cannot share the browser profile. It uses a fresh profile, so
  its first tiles load more slowly.
- **No hardware encoding on a Mac**: the render summary's "Encoder" row names a software encoder (libx264) when the
  ffmpeg in use has no VideoToolbox encoder or its test encode failed. `doctor` lists the encoders of each codec, and
  `-v` logs why a test encode failed. Homebrew's ffmpeg and the bundled one both include VideoToolbox.
- **A video does not play**: HEVC, VP9 and AV1 need a recent player (see [Video encoding](#video-encoding)).
  `compose` re-encodes the run as H.264 without rendering again: `--set video.codec=h264`.

## Development

```bash
uv run pytest                      # fast unit tests, offline
uv run pytest -m cesium            # renderer tests: browser, internet and token
uv run ruff check . && uv run ruff format --check .
uvx pre-commit install             # git hooks: ruff, plus guards against secrets and personal data
```

`uv run pytest -m cesium` also runs a `google3d` test. Each `google3d` test starts one Google 3D Tiles session, which
counts against the quota. To skip them, run `uv run pytest -m cesium -k "not google3d"`.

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
an offline renderer, and FIT/TCX input. See [PLAN.md §11](PLAN.md#11-later-not-in-v1).

## Data, attribution and privacy

- Map data remains © its providers: Cesium ion, Google, swisstopo, and © OpenStreetMap contributors (ODbL). Their
  on-screen credits are kept visible in every frame and must not be removed.
- The Cesium ion Community plan is for non-commercial use. Check each provider's terms before using videos
  commercially.
- The label lookup sends the track's bounding box, widened by `labels.max_distance_m` (2.5 km), to the Overpass API.
  `--no-labels` turns this off. The tile servers see which area is rendered.
- Everything else stays on your computer: your GPX files, photos, frames and the video.
- Personal GPX files and `.env` are git-ignored and blocked by a pre-commit hook.

## License

[MIT](LICENSE) © 2026 Daniel Košč. The licence covers the code, not map data or rendered imagery.

## Acknowledgements

Built on [CesiumJS](https://cesium.com/platform/cesiumjs/), [Playwright](https://playwright.dev/python/),
[swisstopo](https://www.swisstopo.admin.ch/) open data, [OpenStreetMap](https://www.openstreetmap.org/) contributors,
gpxpy, NumPy, SciPy, Pillow, Typer and Rich.
