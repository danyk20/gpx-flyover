# WP-16 — HUD layouts (3 formats) and compositor

**Wave 3 · needs WP-05, WP-10, WP-11 (and WP-07 for the preview script)**

## Goal
Place the widgets for landscape, vertical and square video, keep the map credits uncovered, composite the HUD onto
raw frames fast, and stream the result into the encoder. Provide a preview script for visual review.

## Files you own
`src/gpxflyover/hud/layouts.py`, `src/gpxflyover/hud/compositor.py`, `scripts/hud_preview.py`,
`tests/test_layouts.py`, `tests/test_compositor.py`

## Layouts (fractions x, y, w, h of the frame)

| Widget | landscape 1920×1080 | vertical 1080×1920 | square 1080×1080 |
|---|---|---|---|
| title | (0.025, 0.035, 0.45, 0.10) | (0.05, 0.03, 0.62, 0.07) | (0.04, 0.035, 0.60, 0.09) |
| minimap | (0.815, 0.04, 0.16, 0.285) | (0.70, 0.03, 0.26, 0.146) | (0.74, 0.035, 0.22, 0.22) |
| stats | (0.025, 0.16, 0.20, 0.50), `columns=2` | (0.04, 0.65, 0.92, 0.15), `columns=4` | (0.04, 0.625, 0.92, 0.10), `columns=4, max_keys=4` |
| elevation | (0.44, 0.80, 0.535, 0.165) | (0.04, 0.81, 0.92, 0.10) | (0.04, 0.735, 0.92, 0.11) |
| photo | (0.56, 0.35, 0.40, 0.42) | (0.08, 0.22, 0.84, 0.32) | (0.20, 0.27, 0.60, 0.34) |
| **attribution_zone** (kept empty) | (0.0, 0.855, 0.43, 0.145) | (0.0, 0.915, 1.0, 0.085) | (0.0, 0.855, 1.0, 0.145) |

G3 prep (orchestrator): the zones hold up to 8 credit lines plus Cesium's logo row, about 155 px at a 1080 px
short side. The renderer scales the credits with the frame and wraps them at 41 % of the width in landscape and
at the full width otherwise (03 §8), so these fractions hold for every `scale`. G1 measured the `cesium`
provider's block at 100 px tall and 79 % of the width before wrapping; the widgets above were moved up for it.

`to_pixels`: `Box(round(x·W), round(y·H), round(w·W), round(h·H))`. `layout_for` raises `KeyError` with the valid
names for an unknown format.

## Compositor
* `WIDGETS = {"title": TitleWidget, "stats": StatsWidget, "elevation": ElevationProfileWidget,
  "minimap": MinimapWidget, "photo": PhotoCardWidget, "debug": DebugWidget}`. `DebugWidget` is defined in
  `compositor.py`: small monospace-ish text (regular font `px(18)`) with frame index, video time, track time and
  phase, top-centre, used only when `HudConfig.debug` is set.
* `build_hud_context(...)`: `theme = make_theme(cfg, w, h)`; `speed_mode = resolve_speed_mode(cfg.speed_mode,
  track.activity_type)`; `cadence_multiplier = resolve_cadence_multiplier(track.activity_type)`;
  `hr_max = cfg.hr_max` or `max(190, nanmax(hr))` when hr exists, else None; title, subtitle, tz, photos, and
  `stats = list(cfg.stats)`.
* `HudCompositor(layout, ctx, enabled=None)`: instantiate the widgets of the layout (skipping names not in
  `enabled` when it is given) with pixel boxes, call `prepare(ctx)` on each.
  The pipeline passes `enabled` = {"title", "stats"} ∪ {"minimap" if show_minimap} ∪ {"elevation" if show_elevation}
  ∪ {"photo" if ctx.photos} ∪ {"debug" if debug}. Add a placement for "debug" in every layout at
  (0.35, 0.005, 0.30, 0.04); it is drawn only when enabled.
* `render_overlay(state)`: transparent RGBA canvas of the video size; every widget `draw`s onto it.
* `composite(frame, state)`: frame → RGBA, `alpha_composite(overlay)`, → RGB.
* `compose_frames(frame_paths, states, compositor, writer, workers=1, on_progress=None)`: lengths must match
  (`ValueError`); a frame of the wrong size → `ValueError`. Decode + composite in a
  `concurrent.futures.ThreadPoolExecutor(workers)` with ordered `map` over chunks of 32 frames; write to the encoder
  strictly in order; `on_progress(done, total)` after each frame. `compositor=None` passes frames through unchanged.

## `scripts/hud_preview.py`
`uv run --frozen python scripts/hud_preview.py [--gpx PATH]`: with the demo GPX if present (reader → clean →
metrics) otherwise a synthetic track; a generated placeholder photo (gradient with a circle); for each layout and
progress 0.1 / 0.5 / 0.9 (photo card shown at 0.5) composite the HUD over a placeholder "landscape" background
(sky-to-green gradient) and write `tests/output/hud_<layout>_<progress>.png`. The orchestrator reviews these at G3.

## Tests
`tests/test_layouts.py`
* The three layouts exist; every box lies inside [0, 1]²; no box intersects `attribution_zone`; the photo box does
  not overlap stats, elevation, minimap or title; `to_pixels` maps (0.5, 0.5, 0.25, 0.25) at 1920×1080 to
  `Box(960, 540, 480, 270)`.

`tests/test_compositor.py` (context from conftest helpers)
* For each layout at its full size: `render_overlay` has the right size and every pixel inside the attribution zone
  has alpha 0; `composite` returns RGB of the same size.
* `enabled` without "minimap" leaves the minimap box transparent.
* `compose_frames`: 10 JPEG frames 320×180 in `tmp_path` + states → `FfmpegWriter` → `probe_video` shows 10 frames;
  works with `compositor=None`; mismatched lengths → `ValueError`; `workers=4` gives the same bytes as `workers=1`
  for the composited frames (compare the in-memory images, not the MP4).
* Mean `composite` time at 1920×1080 over 20 frames < 60 ms.

## Verify
```bash
uv run --frozen pytest tests/test_layouts.py tests/test_compositor.py -q
uv run --frozen python scripts/hud_preview.py
uv run --frozen ruff check src/gpxflyover/hud/layouts.py src/gpxflyover/hud/compositor.py scripts/hud_preview.py
```
