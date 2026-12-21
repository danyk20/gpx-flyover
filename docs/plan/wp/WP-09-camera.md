# WP-09 — Camera rig, shots, planner, terrain clearance

**Wave 2 · needs WP-03 · extended by WP-15 (director, occlusion)**

## Goal
Turn per-frame athlete positions into smooth, terrain-aware camera poses. Shots describe the camera relative to a
target (heading, pitch, range); transitions blend those parameters; clearance keeps the camera out of hills.

## Files you own
`src/gpxflyover/camera/rig.py`, `src/gpxflyover/camera/shots.py`, `src/gpxflyover/camera/planner.py`,
`tests/test_rig.py`, `tests/test_shots.py`, `tests/test_planner.py`

## `rig.py`
* `camera_position(rig)`: look direction in ENU `d = (sin h · cos p, cos h · cos p, sin p)` (h, p in radians;
  p < 0 points down). The camera sits at `−range · d` from the target:
  `enu_to_geodetic(−r·dE, −r·dN, −r·dU, target_lat, target_lon, target_h)`. Return Python floats.
* `look_angles(cam…, tgt…)`: `e, n, u = geodetic_to_enu(tgt, origin=cam)`; heading = `wrap(degrees(atan2(e, n)))`;
  pitch = `degrees(atan2(u, hypot(e, n)))`; if `hypot < 1e-6` → (0.0, −90.0).
* `blend_rig(a, b, w)`: clip w to [0, 1]; target lat/lon/h linear; heading `a + angle_diff_deg(a, b) · w`, wrapped;
  pitch linear; range geometric `exp((1 − w) ln a + w ln b)`.
* `fit_range_m(extent, fov, aspect, margin)`: Cesium's `fov` spans the larger image dimension. Narrow angle:
  landscape (aspect ≥ 1) `2·atan(tan(fov/2) / aspect)`, portrait `2·atan(tan(fov/2) · aspect)`.
  Range `= margin · (extent / 2) / tan(narrow / 2)`.

## `shots.py`
* `auto_range_m(extent) = clip(0.18 · extent, 250, 3000)` (demo: extent ≈ 3.56 km → ≈ 640 m).
* `shot_rigs(shot, ctx, start, stop)`: for each f in `range(start, stop)`, with `i = clip(f, 0, F − 1)` for array
  access and `p = shot.params`:

  | Shot | target | heading | pitch | range |
  |---|---|---|---|---|
  | CHASE | athlete `(lat[i], lon[i], target_h[i])` | `heading[i] + p.get("heading_offset", 0)` | `p.get("pitch", cfg.pitch_deg)` | `p.get("range_scale", 1.0) · range_m` |
  | SIDE | athlete | `heading[i] + 90 · p.get("side", 1)` | `p.get("pitch", −22)` | `0.85 · range_m` |
  | FRONT | athlete | `heading[i] + 180` | `p.get("pitch", −25)` | `0.9 · range_m` |
  | ORBIT | athlete | `heading[s] + p.get("start_offset", 30) + p.get("direction", 1) · cfg.orbit_deg_per_s · (f − s) / fps` with `s = shot.start_frame` | `p.get("pitch", −30)` | `range_m` |
  | OVERVIEW | `0.6 · centre + 0.4 · athlete` (lat, lon, h each) | `heading[s] + 4 · (f − s) / fps` | `p.get("pitch", −50)` | `max(fit_range_m(extent_m, cfg.fov_deg, aspect), 1.5 · range_m)` |

  Headings wrapped to [0, 360).

## `planner.py`
* `path_heading(lat, lon, fps, cfg, moving=None)`: `x, y = local_xy_m(lat, lon, lat[0], lon[0])`; smooth both with
  `gaussian_smooth(·, cfg.position_smoothing_s · fps)`; cumulative path length `s` of the smoothed points; for every
  frame `ff = searchsorted(s, s + 25, "left")`, `fb = searchsorted(s, s − 25, "right") − 1` (clipped);
  heading = `atan2(x[ff] − x[fb], y[ff] − y[fb])` in degrees; displacement < 1 mm → NaN → forward/back fill (all NaN →
  0); if `moving` is given, frames with False keep the previous heading; finally
  `gaussian_smooth_angles_deg(h, cfg.heading_smoothing_s · fps)`.
* `enforce_clearance(...)`: sample the surface at frames `0, stride, 2·stride, …, F − 1`, interpolate to all frames;
  `req = ground + min_clearance`; `req = rolling_max(req, 2·fps + 1)`; `req = gaussian_smooth(req, 0.5·fps)`;
  `req = maximum(req, ground + min_clearance)`; return `maximum(cam_h, req)` (never lowers the camera).
* `plan_camera(frames, cfg, sampler, width, height, shots=None)`:
  1. `F = len(frames)`; `fps = round(1 / (frames[1].video_time_s − frames[0].video_time_s))` (30 if F < 2).
  2. Target lat/lon = the same gaussian-smoothed positions used by `path_heading`, converted back from local x/y
     (private inverse of `local_xy_m`); `heading = path_heading(...)`.
  3. `target_h = sampler(target)` sampled with `stride = max(1, fps // 6)` and interpolated, plus 2 m.
  4. Extent = haversine between the bbox corners of all frames; centre = bbox middle; `center_h = median(target_h)`;
     `range_m = cfg.range_m or auto_range_m(extent)`; `aspect = width / height`; build `ShotContext`.
  5. `shots` None → `[Shot(ShotType(cfg.mode if cfg.mode != "auto" else "chase"), 0, F)]`. Shots must be sorted,
     contiguous and cover [0, F) (else `ValueError`).
  6. Rig for every frame from its shot. Transition into shot k ≥ 1: `n = min(round(cfg.transition_s · fps), length of
     shot k)`; for `f` in `[start_k, start_k + n)`: `w = smoothstep((f − start_k + 1) / n)`,
     `rig = blend_rig(shot_rigs(shots[k − 1], ctx, f, f + 1)[0], rig_k[f], w)`.
  7. `camera_position` for every rig; `enforce_clearance` with `stride = max(1, fps // 6)`.
  8. If `cfg.avoid_occlusion`: call `camera.occlusion.avoid_occlusion(...)`; catch `NotImplementedError` (WP-15
     not done yet) and log at DEBUG.
  9. `look_angles(camera → target)` per frame; `CameraPose(lat, lon, h, heading, pitch, 0.0, cfg.fov_deg,
     shot=<shot type value>)`.
  No pose field may be NaN (assert before returning).

## Tests (use conftest `make_track`, `make_metrics`, `make_frames`, `flat_sampler`, `hill_sampler`)
`tests/test_rig.py`
* Heading 0, pitch −45, range 1000 at (47, 8, 500): the camera is ≈ 707 m south (ENU n ≈ −707 ± 1) and ≈ 707 m
  above (± 1); `look_angles` back → (0 ± 0.05, −45 ± 0.05). Heading 90 puts the camera west of the target.
* 100 random rigs (seeded; heading 0–360, pitch −80…−10, range 100–5000): `look_angles(camera_position(rig))`
  reproduces heading and pitch within 0.05°.
* `blend_rig`: w=0 → a, w=1 → b; headings 350/10 at w=0.5 → 0 (± 1e-6, not 180); ranges 100/10000 at 0.5 → 1000.
* `fit_range_m(1000, 60, 16/9)` ≈ 1771 ± 2; portrait (aspect 9/16) gives the same narrow angle as landscape.

`tests/test_shots.py`
* `auto_range_m`: 3560 → 640.8; 100 → 250; 1e6 → 3000.
* On a north-going track: CHASE heading ≈ 0; SIDE (side=1) ≈ 90; SIDE (side=−1) ≈ 270; FRONT ≈ 180; ORBIT heading
  grows by `orbit_deg_per_s` per second; OVERVIEW pitch −50 and range ≥ `fit_range_m(extent, fov, aspect)`.

`tests/test_planner.py`
* `path_heading` on `make_track(heading_deg=90)` ≈ 90 ± 1 everywhere; on a track with a sharp 90° turn the per-frame
  change stays < 3°.
* `plan_camera` with `flat_sampler`: F poses, all finite, `height_m >= 500 + min_clearance − 1e-6`, heading of a
  CHASE pose within 5° of the path heading.
* With `hill_sampler`: `pose.height_m − hill_sampler(pose) >= min_clearance − 0.5` for every frame.
* Two shots (CHASE then SIDE): heading changes by less than 10° per frame through the transition.
* Same inputs twice → identical poses (determinism). Invalid shot coverage → `ValueError`.

## Verify
```bash
uv run --frozen pytest tests/test_rig.py tests/test_shots.py tests/test_planner.py -q
uv run --frozen ruff check src/gpxflyover/camera tests/test_rig.py tests/test_shots.py tests/test_planner.py
```
