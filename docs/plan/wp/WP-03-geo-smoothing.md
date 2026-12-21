# WP-03 — Geodesy and smoothing utilities

**Wave 1 · needs WP-00 · used by WP-07, 08, 09, 11, 12, 13, 14, 15**

## Goal
Small, exact, vectorised helpers. Every function accepts floats or numpy arrays (broadcasting) and returns
`np.ndarray` (0-d for scalar input is fine; tests wrap with `float()`).

## Files you own
`src/gpxflyover/geo.py`, `src/gpxflyover/smoothing.py`, `tests/test_geo.py`, `tests/test_smoothing.py`

## Formulas (φ = lat, λ = lon in radians, R = EARTH_RADIUS_M)
* **haversine:** `a = sin²(Δφ/2) + cos φ1 cos φ2 sin²(Δλ/2)`, `d = 2R asin(√a)` (clip a to [0, 1]).
* **initial bearing:** `θ = atan2(sin Δλ cos φ2, cos φ1 sin φ2 − sin φ1 cos φ2 cos Δλ)`, then `wrap_deg`.
* **destination:** `δ = d/R`; `φ2 = asin(sin φ1 cos δ + cos φ1 sin δ cos θ)`;
  `λ2 = λ1 + atan2(sin θ sin δ cos φ1, cos δ − sin φ1 sin φ2)`; normalise lon to [−180, 180).
* **geodetic → ECEF** (WGS84, `e² = f(2 − f)`): `N = a / √(1 − e² sin² φ)`; `x = (N + h) cos φ cos λ`;
  `y = (N + h) cos φ sin λ`; `z = (N(1 − e²) + h) sin φ`.
* **ECEF → geodetic:** Bowring's formula or 5 fixed-point iterations of `φ = atan2(z + e² N sin φ, p)`, `p = √(x² + y²)`;
  `h = p / cos φ − N` (use `h = |z| / sin|φ| − N(1 − e²)` when |φ| > 80°). Error < 1 mm near the surface.
* **ENU:** `d = X − X0`; `e = −sin λ0·dx + cos λ0·dy`; `n = −sin φ0 cos λ0·dx − sin φ0 sin λ0·dy + cos φ0·dz`;
  `u = cos φ0 cos λ0·dx + cos φ0 sin λ0·dy + sin φ0·dz`. The inverse uses the transposed matrix, then ECEF → geodetic.
* **local_xy_m:** `x = R·Δλ·cos φ0`, `y = R·Δφ`.
* **bbox margin:** `Δlat = margin / 111 194.93`, `Δlon = margin / (111 194.93 · cos(mean lat))`.
* **angles:** `wrap_deg = np.mod(a, 360)` (map 360 → 0); `angle_diff_deg = ((b − a + 180) mod 360) − 180`, then
  replace −180 by +180 so the range is (−180, 180]; `unwrap_deg = rad2deg(unwrap(deg2rad(a)))`.

## Smoothing details
* `gaussian_smooth`: remember the NaN mask, `fill_nan_linear`, `scipy.ndimage.gaussian_filter1d(x, sigma,
  mode="nearest")`, then put NaN back. All-NaN input → all-NaN output.
* `savgol`: `window = int(round(window))`, made odd (+1), clipped to the largest odd ≤ len(x), raised to at least
  the smallest odd ≥ polyorder + 2. If len(x) < polyorder + 2: deriv 0 → copy, deriv 1 → `np.gradient(x, delta)`,
  else zeros. Otherwise `scipy.signal.savgol_filter(x, window, polyorder, deriv=deriv, delta=delta, mode="interp")`.
* `resample_uniform`: `t_u = np.arange(t[0], t[-1] + step / 2, step)`; values via `np.interp` on NaN-filled values.
* `hysteresis_gain_loss` (dead band, updates as you climb, which suits a live HUD counter):
  ```
  ref = ele[0]; gain = loss = 0
  for each e (index i):
      if e - ref >= threshold: gain += e - ref; ref = e
      elif ref - e >= threshold: loss += ref - e; ref = e
      gain_arr[i] = gain; loss_arr[i] = loss
  ```
  NaNs are filled first; all-NaN → zeros. Pure Python is fine (N ≤ 20,000).
* `rolling_max`: `scipy.ndimage.maximum_filter1d(x, size=max(1, window), mode="nearest")`.
* `smoothstep`: `x = clip(x, 0, 1)`; `x * x * (3 - 2 * x)`.

## Tests
`tests/test_geo.py`
* 1° of latitude at the equator = 111,194.93 m ± 0.5; Zurich (47.3769, 8.5417) → Bern (46.9480, 7.4474) ≈ 95.5 km ± 0.5.
* Bearings: north 0, east 90 (from the equator), south 180, west 270; `destination_point` → `haversine_m`
  round trip within 1e-6 relative; destination bearing matches.
* `geodetic_to_ecef(0, 0, 0) == (6378137, 0, 0)`; north pole z = 6,356,752.314 ± 0.001; 200 random points
  (seeded rng, lat ±89, h −500…9000) round-trip with < 1e-9° and < 1 mm error.
* ENU: a point 100 m north (via `destination_point`) at the same height → n ≈ 100 ± 0.05, e ≈ 0 ± 0.01,
  u ≈ −0.0008 ± 0.01 (earth curvature); +50 m height → u ≈ 50; ENU round trip < 1 mm.
* `local_xy_m` agrees with ENU within 0.1 % at 5 km.
* `bbox` with margin 1000 m grows each side by 1000 ± 1 m.
* Angles: `wrap_deg(-10) == 350`, `wrap_deg(360) == 0`, `angle_diff_deg(350, 10) == 20`,
  `angle_diff_deg(10, 350) == -20`, `angle_diff_deg(0, 180) == 180`, `unwrap_deg([350, 10, 30]) == [350, 370, 390]`.
* Vectorisation: arrays of shape (1000,) work and match a scalar loop.

`tests/test_smoothing.py`
* `gaussian_smooth` of a constant is that constant; NaN positions are preserved; sigma 0 returns an equal copy.
* `gaussian_smooth_angles_deg([359, 1] * 50, 3)` stays within 2° of north (no wrap artefact).
* `savgol(2 * t, 11, deriv=1, delta=1.0)` ≈ 2 everywhere; a length-3 input does not raise.
* `resample_uniform([0, 2, 5], [0, 2, 5], 1.0)` → t = 0…5, values = t.
* `hysteresis_gain_loss([0, 1, 2, 3, 4, 5, 4, 3, 2, 1, 0], 3)` → gain `[0, 0, 0, 3, 3, 3, 3, 3, 3, 3, 3]`,
  loss ending in 3 (only the last value is 3); a 100-cycle 1 m sawtooth with threshold 3 → gain 0.
* `rolling_max([0, 0, 5, 0, 0], 3) == [0, 5, 5, 5, 0]`; `smoothstep([-1, 0, 0.5, 1, 2]) == [0, 0, 0.5, 1, 1]`.

## Verify
```bash
uv run --frozen pytest tests/test_geo.py tests/test_smoothing.py -q
uv run --frozen ruff check src/gpxflyover/geo.py src/gpxflyover/smoothing.py tests/test_geo.py tests/test_smoothing.py
```
