# WP-04 — HUD foundation: units, fonts, theme, colour maps

**Wave 1 · needs WP-00 · used by WP-10, WP-11, WP-16, WP-17, WP-18**

## Goal
Formatting of every number shown in the video, font loading, theme construction, colour maps for the track
gradient (3D line and HUD use the same colours) and a reusable rounded panel.

## Files you own
`src/gpxflyover/hud/units.py`, `src/gpxflyover/hud/fonts.py`, `src/gpxflyover/hud/theme.py`,
`tests/test_units.py`, `tests/test_fonts.py`, `tests/test_theme.py`

## `units.py` — exact output rules
| Function | Rule | Examples |
|---|---|---|
| `format_pace` | s per km (metric) or per mile (1609.344 m); `m:ss`; NaN, < 0.5 m/s or > 59:59 → `"--:--"` | 3.205 m/s → `("5:12", "/km")`; imperial → `("8:22", "/mi")` |
| `format_speed` | km/h = ×3.6, mph = ×2.236936, one decimal | 3.0 m/s → `("10.8", "km/h")` |
| `format_distance` | km or mi; 2 decimals below 100, else 1 | 4270 → `("4.27", "km")`; 123456 → `("123.5", "km")` |
| `format_elevation` | integer m, or ft (×3.28084) | 543.4 → `("543", "m")`; NaN → `("--", "m")` |
| `format_duration` | < 1 h `M:SS`, else `H:MM:SS` | 2530 → `"42:10"`; 3723 → `"1:02:03"`; 5 → `"0:05"` |
| `format_grade` | one decimal if abs < 10 else integer; `+` for > 0, values within ±0.05 → `"0.0"` | 4.47 → `("+4.5", "%")`; −12.3 → `("-12", "%")` |
| `format_vspeed` | signed integer, m/h or ft/h | 620.4 → `("+620", "m/h")` |
| `format_hr` | integer bpm, NaN → `"--"` | 171.6 → `("172", "bpm")` |
| `format_cadence` | `value × multiplier` integer; unit `"spm"` if multiplier == 2 else `"rpm"` | (77, 2.0) → `("154", "spm")` |
| `format_power` | integer W | `("245", "W")` |
| `format_temp` | integer °C or °F | 4.2 °C imperial → `("40", "°F")` |
| `format_clock` | `utc.astimezone(tz or UTC).strftime("%H:%M")`; None → `"--:--"` | 08:53Z in Europe/Zurich → `"09:53"` |
| `resolve_speed_mode` | non-`auto` modes pass through; auto: `"pace"` if `"run"` in the lower-case type, else `"speed"` | |
| `resolve_cadence_multiplier` | 2.0 if the lower-case type contains `run`, `walk` or `hik`, else 1.0 | |
| `hr_zone` | 0 if bpm or hr_max is None/NaN; pct = bpm / hr_max: < 0.6 → 1, < 0.7 → 2, < 0.8 → 3, < 0.9 → 4, else 5 | |

## `fonts.py`
* Candidates (first existing wins; verified present on this Mac on 2026-12-21):
  `REGULAR_CANDIDATES = (Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
  Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))`;
  `BOLD_CANDIDATES = (Path("/System/Library/Fonts/Supplemental/DIN Alternate Bold.ttf"),
  Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"))`.
  DIN Alternate Bold has tabular-looking digits and suits sports numbers.
* `resolve_font_paths`: a configured path is used if it exists (warn and fall back otherwise).
* `get_font`: cache with `functools.lru_cache(maxsize=256)` on `(str(path) if path else "", size_px)`;
  `ImageFont.truetype(str(path), size_px)` or `ImageFont.load_default(size=size_px)` when the path is None.

## `theme.py`
* `make_theme(cfg, width, height)` → `Theme(font_regular, font_bold, scale=min(width, height) / 1080)`, other fields
  default.
* `HR_ZONE_COLORS = {0: (158, 158, 158, 255), 1: (144, 164, 174, 255), 2: (66, 165, 245, 255),
  3: (102, 187, 106, 255), 4: (255, 167, 38, 255), 5: (239, 83, 80, 255)}`.
* `COLOR_STOPS`:
  * `"speed"`: (0, (49, 54, 149)), (0.25, (69, 117, 180)), (0.5, (116, 173, 209)), (0.65, (254, 224, 144)),
    (0.8, (253, 174, 97)), (1, (215, 48, 39))
  * `"hr"`: (0, (66, 165, 245)), (0.5, (102, 187, 106)), (0.75, (255, 167, 38)), (1, (239, 83, 80))
  * `"grade"`: (0, (33, 102, 172)), (0.5, (247, 247, 247)), (1, (178, 24, 43))
  * `"elevation"`: (0, (26, 152, 80)), (0.5, (254, 224, 139)), (1, (165, 0, 38))
* `normalize_for_coloring`: `lo, hi = nanpercentile(values, [lo_pct, hi_pct])`; if `hi - lo < 1e-9` → 0.5;
  symmetric: `m = max(|lo|, |hi|)`, result `(v + m) / (2m)`; clip to [0, 1]; NaN stays NaN.
* `colormap`: per channel `np.interp(v, positions, channel)`, alpha 255, NaN → (160, 160, 160, 255), dtype uint8.
* `track_colors(track, metrics, color_by)`: `"speed"` → `metrics.speed_mps`; `"hr"` → `track.sensors.get("hr")`;
  `"grade"` → `metrics.grade_pct` (symmetric); `"elevation"` → `metrics.ele_m`; `"solid"`, missing or all-NaN data →
  `None`. Returns `colormap(normalize_for_coloring(values), color_by)`.
* `rounded_panel(size, theme, radius=None, fill=None)`: RGBA canvas `size`; margin `m = theme.px(6)`; shadow =
  rounded rectangle `(m, m + theme.px(2), w − m, h − m + theme.px(2))` filled with `theme.shadow`, blurred with
  `ImageFilter.GaussianBlur(theme.px(5))`; then the panel rounded rectangle `(m, m, w − m, h − m)` with
  `fill or theme.panel` and radius `theme.px(radius or theme.corner_radius)` composited on top.

## Tests
* `test_units.py`: every example in the table, plus NaN handling for each function and imperial variants.
* `test_fonts.py`: resolved paths exist or are None; `get_font(None, 20)` and `get_font(path, 20)` both have
  `getbbox`; cache returns the same object for the same arguments.
* `test_theme.py`: colormap endpoints equal the first and last stops; NaN → grey; output dtype uint8, shape (N, 4);
  `normalize_for_coloring` constant input → 0.5; symmetric maps 0 to 0.5; `track_colors` returns None for "solid"
  and for "hr" without hr data (use `make_track(hr=False)` from conftest); `rounded_panel((300, 120), theme)` has a
  transparent corner pixel and centre alpha within ±10 of `theme.panel[3]`; `make_theme` for 1080×1920 has scale 1.0
  and for 640×360 scale ≈ 0.333.

## Verify
```bash
uv run --frozen pytest tests/test_units.py tests/test_fonts.py tests/test_theme.py -q
uv run --frozen ruff check src/gpxflyover/hud/units.py src/gpxflyover/hud/fonts.py src/gpxflyover/hud/theme.py
```
