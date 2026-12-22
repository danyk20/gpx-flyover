# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Track cleaning (duplicates, spikes, overspeed, decimation) and metrics: distance, speed, grade, heading, gain and
  loss with hysteresis, moving time and sensor summaries (WP-07).
- Video timeline with pause compression and photo holds, and per-frame states (WP-08).
- Camera rig, chase/side/front/orbit/overview shots and a planner with smoothing and terrain clearance (WP-09).
- HUD widgets: stat tiles with heart-rate zones, title and photo card (WP-10); elevation profile and mini-map
  (WP-11).
- Peak and place labels from OpenStreetMap (Overpass) with an on-disk cache, retries and the operating system's
  certificate store (WP-12).
- Geotagged photos: EXIF time and GPS, time zone lookup, matching to the track and video holds (WP-13).
- Fake renderer for fast offline tests and previews (WP-14).
- Auto-director: a seeded, varied shot list (overview, orbit, front, chase) that follows the track's bends and
  covers photo holds with an orbit, and camera lifting when terrain would hide the athlete (WP-15).
- HUD layouts for 16:9, 9:16 and 1:1 and a compositor that draws the overlay onto rendered frames in parallel
  (WP-16).
- Cesium scene features: track coloured by speed, heart rate, grade or elevation; peak and place labels; round
  photo pins; data credits that scale with the frame; the sun at the activity's time with soft relief shading and
  light terrain shadows (WP-17).
- Resumable render pipeline: run directories keyed by a scene hash, atomic frame and manifest writes, resume
  after an interruption or a crash, a repair pass for frames whose tiles had not finished loading, a reusable
  camera plan, overlay re-compose without re-rendering, and single stills (WP-18).
- Command line: `render`, `still`, `info`, `compose`, `doctor` and `version`, with presets, a YAML config,
  `--set section.key=value`, progress bars, a render summary, one-line errors and exit code 130 on Ctrl-C
  (WP-19).
- End-to-end verification (WP-20): real draft renders of the demo track and a synthetic track on swisstopo as
  tests (including a rerun that opens no browser), `scripts/make_demo_photos.py` for geotagged sample photos along a
  track, a track-cleaning row in `info`, README images rendered from a public OpenStreetMap hiking route (the
  Hardergrat above Lake Brienz, walking times modelled), and measured render times.
- Implementation plan: `PLAN.md` and `docs/plan/` (agent protocol, frozen contracts, module API, Python ↔ CesiumJS
  contract, 21 work-package specifications, status tracker).
- Video codecs HEVC (H.265), VP9 and AV1 next to H.264 (`video.codec`), and `.mov`, `.mkv` and `.webm` output; the
  file suffix picks the container, and a combination it cannot hold is rejected before rendering starts.
- Hardware encoding: `video.encoder: auto` (the default) encodes H.264 and HEVC with VideoToolbox on a Mac when a
  test encode works, and with the software encoder otherwise or when the hardware encoder fails during an encode;
  `hardware` and `software` force one. `doctor` lists the encoders of each codec.
- `video.bitrate_mbps` sets an average bitrate; `video.vt_quality` sets VideoToolbox's constant quality.
- The render summary, `compose` and the run manifest name the encoder used.
- `track_style.altitude: gps` for flights (paragliding, hang gliding, balloons): the track follows the GPS altitude,
  lined up with the ground at take-off and landing, and never goes below the ground. The camera aims at the pilot,
  and climbs and sinks of up to 60 m/s are kept instead of being treated as GPS errors.

- Project scaffold managed with uv: package `gpxflyover`, contracts, stubs for every module, synthetic GPX fixtures,
  shared test helpers and a contract-snapshot test (WP-00).
- CesiumJS headless rendering spike and its report (WP-01).
- Renderer defaults measured at gate G0: GPU-accelerated headless Chromium, swisstopo terrain sampling level,
  Google 3D tiles through Cesium ion by default (`renderer.google_tiles_via`), and optional full-strength sun-angle
  terrain shading (`lighting.terrain_shading`).
- GPX reader with sensor extensions (heart rate, cadence, power, temperature) and route fallback (WP-02).
- Geodesy and smoothing utilities: distances, bearings, ECEF/ENU, Gaussian and Savitzky-Golay filters,
  elevation gain with hysteresis (WP-03).
- HUD foundation: number formatting in metric and imperial units, fonts, theme, track colour maps and
  rounded panels (WP-04).
- H.264 video encoder that streams frames into ffmpeg, with optional hardware encoding on macOS (WP-05).
- CesiumJS renderer core for the `cesium`, `swisstopo` and `google3d` providers: GPU headless Chromium,
  terrain height sampling, track and marker drawing, frame rendering with tile waiting, on-screen data credits,
  a memory guard and secret redaction in logs (WP-06).
- Repository setup: MIT licence, README, contributing guide, security policy, EditorConfig, Git attributes,
  pre-commit hooks, GitHub Actions CI, Dependabot and a pull-request template.

### Changed

- Default encoding: H.264 on VideoToolbox when it works, at a constant quality tuned with VMAF to a mean of 96 on a
  1080p Google 3D flyover, with a keyframe every 5 s (VideoToolbox's default of one every 12 frames cost about a
  sixth of the file). A 60 s 1080p Google 3D flyover went from 329 MB (libx264 at CRF 18) to 85 MB, or 72 MB as
  HEVC, and a swisstopo flyover from 157 MB to 43 MB. Re-encoding one with `compose` takes 22 s instead of 91 s.
- `video.codec` names a codec: `h264`, `hevc`, `vp9` or `av1`. `video.crf` is unset by default, which means each
  encoder's tuned value. Old configs and run directories still load: the old defaults (`libx264` at CRF 18) become
  the new defaults, so `compose` re-encodes an older run on the hardware encoder; `libx264` at another CRF stays a
  software encode at that CRF, and `h264_videotoolbox` stays a hardware encode.
- Runs from earlier versions render their frames again: the new `track_style.altitude` setting is part of the run's
  scene hash.
### Fixed

- Place labels are stored with each run (`labels.json`). A resumed render reuses them without asking Overpass, so
  an Overpass outage can no longer change frames already rendered, and a render made during an outage gets its
  labels (all frames again) once Overpass answers.
- `google3d`: the track runs on the ground under trees and roofs. It used to follow the Photorealistic 3D Tiles
  surface, smoothed over the tree crowns, which put it a median 20 m above a forest floor, as if flying. The ground
  now comes from swisstopo's terrain inside Switzerland (credited on screen) and from Cesium World Terrain elsewhere,
  lined up with the 3D tiles where they show open ground. Without either, the track follows the smoothed tree crowns
  as before, with a warning.
- Parts of the travelled track hidden by trees, roofs or ridges keep their colours, faded, instead of turning one
  flat colour.
- Two renders at the same time no longer fail on the shared browser profile: the second one uses a fresh profile
  and downloads its tiles again.
- Error messages no longer end with Playwright's long call log (`-v` still shows everything).
- Track colours: nearly constant values (route-planner timestamps, a steady heart rate, flat ground) no longer turn
  measurement noise into a rainbow; each colour mode has a minimum span.
- Photos left out because they are less than `photos.min_gap_s` apart in the video are now reported.
- `google3d`: no more frames where a flat, single-colour surface covers the ground and hides the track and labels.
  With the camera inside the bounding box of a coarse Google tile whose children were all out of view, CesiumJS
  drew that coarse tile, and its low-detail mesh lay above the real surface. The renderer now leaves such tiles out
  of each frame; the detailed tiles that cover the ground are drawn as before.
- Colours: frames were converted to YUV with the BT.601 matrix and left untagged, while players decode HD video as
  BT.709, so saturated colours (the track's colour ramp, the HUD's heart-rate zones) were shown up to 24 levels off.
  Videos are now converted with BT.709 and tagged so.
- The camera stays where the camera plan puts it. CesiumJS's collision detection moved it (by 152 m in one
  `google3d` frame) when a coarse tile that was still loading reported a surface above it. A frame whose camera
  moved anyway is now rendered again in the repair pass.
