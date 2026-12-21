# WP-07 — Track cleaning and metrics

**Wave 2 · needs WP-02 (reader, for demo tests) and WP-03 (geo, smoothing)**

## Goal
Turn a `RawTrack` into a clean columnar `Track`, then compute every per-point metric the HUD and camera need.

## Files you own
`src/gpxflyover/processing/clean.py`, `src/gpxflyover/processing/metrics.py`,
`tests/test_clean.py`, `tests/test_metrics.py`

## `activity_key`
Lower-case the type: contains `run` → `"running"`; `walk` → `"walking"`; `hik` or `trek` → `"hiking"`;
`bik`, `cycl` or `ride` → `"cycling"`; otherwise or None → `"default"`.

## `clean_track(raw, max_points=20_000)` — in this order
1. Drop points with non-finite lat/lon, |lat| > 90 or |lon| > 180.
2. `has_time` = at least 50 % of the points have a time. If True, drop the points without one; stable-sort by time;
   drop every point whose time is not strictly greater than the last kept time.
   If False, ignore all times and drop consecutive points at exactly the same position.
3. **Spikes**: drop point i when `d(prev, i) > 200 m`, `d(i, next) > 200 m` and
   `d(prev, next) < 0.25 · (d(prev, i) + d(i, next))`. With time, also drop points whose speed from the last kept
   point exceeds `MAX_SPEED_MPS[activity_key]`. Log how many points were dropped and why (INFO).
4. **Time axis**: with time, `t = seconds since the first point`, `start_time` = first time. Without time,
   `t = cumulative_distance_m / ASSUMED_SPEED_MPS[key]`, `start_time = None`.
5. **Elevation**: None → NaN. If any finite: set NaN where `|Δele| / Δt > 10 m/s` (elevation spikes), then
   `fill_nan_linear`. All NaN stays all NaN.
6. **Sensors**: one float64 array per key in `SENSOR_KEYS`, NaN where missing; keep a key only if any value is finite.
7. **Decimate** when N > `max_points`: keep the first index where the cumulative distance passes each multiple of
   `total / (max_points - 1)`, plus the first and last points.
8. N < 2 → `ValueError("track has fewer than 2 usable points")`.
9. Return `Track(t, lat, lon, ele, segment.astype(int32), sensors, start_time, has_time, raw.name, raw.activity_type)`.

## `compute_metrics(track, cfg)`
1. `dist = cumulative_distance_m(lat, lon)`.
2. **Speed**: with time and N ≥ 3: `t_u, d_u = resample_uniform(t, dist, 1.0)`;
   `v_u = savgol(d_u, window=cfg.speed_window_s, polyorder=2, deriv=1, delta=1.0)`, clip ≥ 0;
   `speed = np.interp(t, t_u, v_u)`. Otherwise `speed = full(N, dist[-1] / t[-1])`.
3. **Elevation**: if any finite: `t_u, e_u = resample_uniform(t, ele, 1.0)`;
   `ele_m = np.interp(t, t_u, savgol(e_u, cfg.elevation_window_s, 2))`. Else all NaN.
4. **Gain/loss**: `hysteresis_gain_loss(ele_m, cfg.gain_threshold_m)` (zeros without elevation).
5. **Grade** (no elevation → zeros): on a 5 m distance grid, using unique distances
   (`np.unique(dist, return_index=True)`): `half = max(1, round(cfg.grade_window_m / 10))`;
   `g[i] = (e[i + half] − e[i − half]) / (d[i + half] − d[i − half]) · 100` with indices clipped at the edges;
   `gaussian_smooth(g, 1)`; clip to ±60; back to points with `np.interp(dist, grid, g)`.
6. **Vertical speed** (no elevation → zeros): `savgol(e_u, cfg.elevation_window_s, 2, deriv=1)` on the 1 Hz grid × 3600,
   interpolated back to `t`.
7. **Heading**: `jf = searchsorted(dist, dist + 15, "left")`, `jb = searchsorted(dist, dist − 15, "right") − 1`
   (both clipped to [0, N − 1]); `heading = initial_bearing_deg(lat[jb], lon[jb], lat[jf], lon[jf])`; where
   `jb == jf` → NaN; forward-fill, then back-fill; all NaN → 0.
8. **Moving** = `detect_moving(t, speed, cfg.moving_speed_kmh, cfg.min_pause_s)`: runs of consecutive points with
   `speed < kmh / 3.6` lasting `t[end] − t[start] ≥ min_pause_s` are False, everything else True. Without time: all True.
9. `moving_time_s = cumsum(where(moving[1:], diff(t), 0))` with a leading 0.
10. **Summary**: distance = `dist[-1]`; elapsed = `t[-1]`; moving = `moving_time_s[-1]`; final gain/loss;
    `nanmin`/`nanmax` of `ele_m` (NaN if none); `speed_avg = distance / moving` (0 if moving is 0);
    `speed_max = max(speed)`; hr avg/max via `nanmean`/`nanmax` (None if no hr); `cad_avg` = mean of cadence values > 0
    (None if none).

## Tests
`tests/test_clean.py`
* `activity_key`: "trail_running" → running, "Road Biking" → cycling, "hiking" → hiking, None → default.
* `straight_line`: 101 points, `t[-1] == 100`, strictly increasing t, `has_time`.
* `spike.gpx`: 100 points remain; total distance 1000 ± 2.
* `no_time.gpx`: `has_time` False, t strictly increasing, `start_time is None`.
* `no_ele.gpx`: ele all NaN. `multi_segment.gpx`: segment values {0, 1}. `minimal.gpx`: 2 points.
* Decimation: a synthetic RawTrack with 50,000 points (built in the test) → ≤ 20,000 points, endpoints kept.
* Unsorted and duplicate timestamps (built in the test) → sorted, strictly increasing.
* Demo (skips without the file): 1,198 points kept (no spikes in it), `has_time`, sensors `{"hr", "cad"}`.

`tests/test_metrics.py`
* `straight_line`: distance 1000 ± 1; median speed 10 ± 0.2; gain 0; |grade| < 0.5; heading 0 ± 1 (north).
* `climb_loop`: distance 3142 ± 5; gain 200 ± 15; loss 200 ± 15; ele_min 900 ± 5; ele_max 1100 ± 5.
* `with_pause`: moving is False during the standstill; `summary.moving_s` 600 ± 10; `summary.elapsed_s` ≈ 720.
* `no_time`: constant speed ≈ 1.5 (default assumed). `no_ele`: grade and vspeed all 0, gain 0, ele NaN.
* Invariants on every fixture: shapes N; `dist`, `gain`, `loss`, `moving_time_s` non-decreasing; `speed >= 0`;
  heading within [0, 360).
* Demo: distance 11.6–11.8 km; gain 300–400 m; elapsed 3657 ± 1 s; moving 3500–3660 s; hr_avg 160–180;
  cad_avg 70–85; 3.0 < speed_max < 6.5 m/s.

## Verify
```bash
uv run --frozen pytest tests/test_clean.py tests/test_metrics.py -q
uv run --frozen ruff check src/gpxflyover/processing tests/test_clean.py tests/test_metrics.py
```
