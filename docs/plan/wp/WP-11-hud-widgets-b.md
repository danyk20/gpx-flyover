# WP-11 — HUD widgets B: elevation profile, mini-map

**Wave 2 · needs WP-03 and WP-04 · composed by WP-16**

## Goal
Two chart widgets that show where the athlete is: an elevation profile that fills with the accent colour as they
progress, and a mini-map of the whole route with the travelled part highlighted. Shared rules as in WP-10 (never
draw outside the box, cache in `prepare`, cheap `draw`).

## Files you own
`src/gpxflyover/hud/widgets/elevation.py`, `src/gpxflyover/hud/widgets/minimap.py`, `tests/test_hud_widgets_b.py`

## `ElevationProfileWidget` (`name = "elevation"`)
* No finite `ctx.metrics.ele_m` → `self.enabled = False`; `draw` does nothing.
* Plot area = box inset by `px(14)`. `X(d) = x0 + d / D · W`, `Y(e) = y1 − (e − emin) / (emax − emin) · H · 0.85`
  (15 % headroom; if `emax − emin < 10 m`, use a 10 m range centred on the mean). Sample the curve at every pixel
  column (`np.interp` over `metrics.dist_m`).
* `prepare` caches three RGBA images of the box size:
  1. `base`: `rounded_panel` + area polygon in `theme.track_rest` (alpha ≈ 90) + white outline (alpha 200, `px(2)`) +
     labels: max and min elevation at the left (regular `px(16)`, muted, `format_elevation`), total distance at the
     bottom-right.
  2. `progress`: the same area and outline in `theme.accent` (area alpha ≈ 200), no panel.
  3. Pixel column positions for the progress clip.
* `draw`: paste `base`; paste `progress.crop((0, 0, xp, h))` where `xp = X(state.dist_m) − box.x`; a vertical line at
  `xp` (white alpha 160, `px(2)`); a dot at `(xp, Y(state.ele_m))` with radius `px(6)`, accent fill, white outline;
  the current elevation as text next to the dot, flipped to the left side near the right edge so it stays in the box.

## `MinimapWidget` (`name = "minimap"`)
* Projection: `x, y = local_xy_m(lat, lon, centre)`; a uniform scale that fits both ranges into the box minus padding
  `px(16)` (keep the aspect ratio, centre the shape); image y = top − y.
* `prepare`: pixel coordinates `P` (N × 2, float) for all track points; `base` = `rounded_panel` + full route line
  (`theme.track_rest`, width `px(3)`, `joint="curve"`) using at most 3,000 points (stride) + a small white start dot
  + a north arrow (small triangle and "N", regular `px(14)`) in the top-right corner of the panel; white dots for
  photo positions (`ctx.photos[i].point_index`).
* `draw`: paste `base`; travelled line = `P[:point_index + 1]` (strided to ≤ 3,000 points, always including the last
  one) plus the current position projected from `state.lat`/`state.lon`, accent colour, width `px(4)`; current
  position: halo circle (accent alpha 90, radius `px(10)`) and a dot (radius `px(5)`, accent with white outline).

## Tests (`tests/test_hud_widgets_b.py`)
Same context setup as WP-10 (conftest helpers, `make_theme`, `HudContext`).
* Both widgets: pixels with alpha > 0 inside the box, none outside.
* Elevation: the number of accent-coloured pixels grows from progress ≈ 0.1 to ≈ 0.9; without elevation
  (`make_track` with ele set to NaN in the test) nothing is drawn.
* Mini-map: for a due-north straight track (`make_track(heading_deg=0)`), the drawn route's pixel bounding box is
  taller than wide; at the last frame the current-position dot centre is within 3 px of the projected end point.
* Mean `draw` time over 50 frames < 10 ms per widget.
* Review image `tests/output/hud_widgets_b.png` (both widgets over a mid-grey background, at progress 0.6).

## Verify
```bash
uv run --frozen pytest tests/test_hud_widgets_b.py -q
uv run --frozen ruff check src/gpxflyover/hud/widgets/elevation.py src/gpxflyover/hud/widgets/minimap.py tests/test_hud_widgets_b.py
```
