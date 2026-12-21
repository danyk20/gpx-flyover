# WP-10 — HUD widgets A: stats tiles, title, photo card

**Wave 2 · needs WP-04 · composed by WP-16**

## Goal
Three `Widget` subclasses (contract: `hud/base.py`) that look like a modern sports overlay: dark translucent
rounded panels, large bold numbers, small muted labels. Everything is drawn with Pillow; sizes are given for a
1080 px short side and scaled with `theme.px()`.

## Files you own
`src/gpxflyover/hud/widgets/stats.py`, `src/gpxflyover/hud/widgets/title.py`, `src/gpxflyover/hud/widgets/photo_card.py`,
`tests/test_hud_widgets_a.py`

## Shared rules for all widgets
* Never draw outside `self.box` (tests check alpha outside the box is untouched).
* `prepare()` does the expensive work once (panels, static text, images) and caches RGBA images;
  `draw()` pastes caches with `canvas.alpha_composite(img, dest=(box.x, box.y))` and draws only changing text.
* Fonts: `get_font(theme.font_bold, theme.px(size))` for values and titles, `font_regular` for labels.
* Text shadow for legibility on bright snow or sky: draw the text once in `(0, 0, 0, 140)` offset by `theme.px(2)`,
  then in the real colour.

## `StatsWidget` (`name = "stats"`, options `columns=2`, `tile_h=92`, `gap=10`, `max_keys=None`)
* Keys come from `ctx.stats`. `"pace"` and `"speed"` both mean "the speed tile" and render according to
  `ctx.speed_mode`; drop duplicates. After filtering (below), keep only the first `max_keys` keys when it is set
  (the square layout shows 4 tiles in one row).
* Hide a key when its data is missing: `hr` / `cadence` / `power` / `temp` need the sensor in `ctx.track.sensors`;
  `altitude`, `gain`, `grade`, `vspeed` need finite `ctx.metrics.ele_m`; the speed tile needs `ctx.track.has_time`.
  Store the final list in `self.keys`.
* Grid: `rows = ceil(len(keys) / columns)`; tile width `(box.w − (columns − 1)·gap) / columns`; tile height
  `theme.px(tile_h)`, shrunk so all rows fit `box.h`.
* `prepare`: one cached RGBA of the box size with a `rounded_panel` per tile and the static label (upper case,
  regular, `px(17)`, `theme.muted`, top-left at padding `px(14)`).
* `draw`: value (bold `px(44)`) and unit (regular `px(20)`, muted) on a common baseline at the tile bottom-left.

| key | label | value from FrameState | formatter |
|---|---|---|---|
| pace / speed | PACE / SPEED | `speed_mps` | `format_pace` / `format_speed` |
| hr | HEART RATE | `sensors["hr"]` | `format_hr` + zone bar (below) |
| altitude | ALTITUDE | `ele_m` | `format_elevation` |
| distance | DISTANCE | `dist_m` | `format_distance` |
| elapsed | TIME | `track_time_s` | `format_duration` (unit "") |
| clock | CLOCK | `utc`, `ctx.tz` | `format_clock` (unit "") |
| gain | ASCENT | `gain_m` | `format_elevation` |
| grade | GRADIENT | `grade_pct` | `format_grade` |
| cadence | CADENCE | `sensors["cad"]` | `format_cadence(v, ctx.cadence_multiplier)` |
| vspeed | VERT. SPEED | `vspeed_m_per_h` | `format_vspeed` |
| power | POWER | `sensors["power"]` | `format_power` |
| temp | TEMP | `sensors["temp"]` | `format_temp` |

* Heart-rate tile: a rounded bar `px(6)` high along the tile's bottom edge, colour `HR_ZONE_COLORS[hr_zone(bpm,
  hr_max)]`; the label becomes `"HEART RATE · Z4"` when the zone is > 0 (drawn per frame).

## `TitleWidget` (`name = "title"`)
* Title = `ctx.title or ctx.track.name or "Activity"`; subtitle = `ctx.subtitle` or, with a start time,
  `"18 Dec 2026 · 09:53"` (`%-d %b %Y · %H:%M` in `ctx.tz`; build the day number without `%-d` for portability).
* Title bold `px(40)`, subtitle regular `px(24)` muted, with text shadow, no panel. If the title is too wide,
  shrink the font to fit (minimum `px(24)`), then truncate with "…". Pre-rendered in `prepare`; `draw` pastes.

## `PhotoCardWidget` (`name = "photo"`)
* `prepare`: for each `ctx.photos[i]`, load with a private helper (`PIL.Image.open` → `ImageOps.exif_transpose` →
  RGB → `thumbnail`); call `pillow_heif.register_heif_opener()` once at import (inside `try/except ImportError`).
  Build a card: white border `px(8)`, rounded corners `px(14)`, soft drop shadow, caption strip under the photo with
  the local time (`format_clock(photo.taken_utc, ctx.tz)`, regular `px(20)`, dark grey). The card is fitted inside
  the box keeping its aspect ratio and centred. A photo that fails to load → log a warning and skip it.
* `draw`: nothing if `state.active_photo is None`, the card is missing or `state.photo_alpha <= 0`. Otherwise
  scale the card's alpha by `photo_alpha` (cache 16 alpha levels per card to stay fast) and slide it up:
  y offset `(1 − photo_alpha) · px(40)`, clipped to the box.

## Tests (`tests/test_hud_widgets_a.py`)
Build `ctx` with conftest `make_track` / `make_metrics`, `make_theme(HudConfig(), 1920, 1080)` and a `HudContext`;
frames from `make_frames`.
* Each widget: after `prepare` + `draw` on a transparent 1920×1080 canvas, some pixels inside the box have alpha
  > 0 and none outside do.
* Stats: `make_track(hr=False)` → `"hr"` not in `self.keys`; with hr → present; `["pace", "speed"]` → one tile;
  `max_keys=4` with the 8 default stats → 4 keys; mean `draw` time over 50 frames < 15 ms.
* Title: a 200-character title stays inside the box.
* Photo: a 400×200 red JPEG in `tmp_path` + `Photo(...)`; `active_photo=0, photo_alpha=1` draws reddish pixels in
  the box; alpha 0 draws nothing; a missing file does not raise.
* Save a review image `tests/output/hud_widgets_a.png` (create the folder; git-ignored): all three widgets over a
  mid-grey background, so the orchestrator can look at it at the gate.

## Verify
```bash
uv run --frozen pytest tests/test_hud_widgets_a.py -q
uv run --frozen ruff check src/gpxflyover/hud/widgets tests/test_hud_widgets_a.py
```
