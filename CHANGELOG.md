# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Implementation plan: `PLAN.md` and `docs/plan/` (agent protocol, frozen contracts, module API, Python ↔ CesiumJS
  contract, 21 work-package specifications, status tracker).
- Project scaffold managed with uv: package `gpxflyover`, contracts, stubs for every module, synthetic GPX fixtures,
  shared test helpers and a contract-snapshot test (WP-00).
- CesiumJS headless rendering spike and its report (WP-01).
- Renderer defaults measured at gate G0: GPU-accelerated headless Chromium, swisstopo terrain sampling level,
  Google 3D tiles through Cesium ion by default (`renderer.google_tiles_via`), and optional sun-angle terrain
  shading (`lighting.terrain_shading`).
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
