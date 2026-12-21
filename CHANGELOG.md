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
- Implementation plan: `PLAN.md` and `docs/plan/` (agent protocol, frozen contracts, module API, Python ↔ CesiumJS
  contract, 21 work-package specifications, status tracker).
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
