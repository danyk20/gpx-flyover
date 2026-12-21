# WP-08 — Timeline and per-frame states

**Wave 2 · needs WP-00 (conftest helpers) and WP-03**

## Goal
Decide which moment of the activity every video frame shows (time- or distance-based pacing, compressed pauses,
photo holds), then interpolate all telemetry for every frame.

## Files you own
`src/gpxflyover/timeline.py`, `src/gpxflyover/frames.py`, `tests/test_timeline.py`, `tests/test_frames.py`

## `effective_axis(track, metrics, cfg)`
* `"distance"`: `u = metrics.dist_m + arange(N) · 1e-6` (strictly increasing even when standing still).
* `"time"`: `dt = diff(track.t)`; with `compress_pauses`, `dt[i − 1] *= cfg.pause_factor` where `metrics.moving[i]`
  is False; `u = concatenate([[0], cumsum(dt)])`.

## `build_timeline(track, metrics, video, cfg, holds=None)`
1. `fps = video.fps`; `F = max(2, round(video.duration_s · fps))`; `tau = arange(F) / fps`; `T = tau[-1]`.
2. Holds: sort by `track_time_s`, clip each to `[0, t[-1]]`; `H = sum(duration_s)`; `M = T − H`;
   `M < 1.0` → `ValueError("photo holds leave less than 1 s of movement; reduce photos.hold_s or add duration")`.
3. `u_pts = effective_axis(...)`, `U = u_pts[-1]`; for each hold `u_h = np.interp(h.track_time_s, t, u_pts)`.
4. Knots, starting with `(0, 0)` and `cum = 0`; for each hold k: `s_k = u_h / U · M + cum`, append `(s_k, u_h)` and
   `(s_k + d_k, u_h)`, `cum += d_k`; finally append `(T, U)`.
5. `u_f = np.interp(tau, knot_tau, knot_u)`; `track_time = np.interp(u_f, u_pts, t)`; force
   `track_time[0] = 0`, `track_time[-1] = t[-1]` and non-decreasing (`np.maximum.accumulate`).
6. `phase[f] = HOLD` if `s_k <= tau[f] < s_k + d_k` for some k, else `MAIN`. `hold_start_s = array(s_k)`.

## `interpolate_at(t, values, tq, max_gap_s=10.0)`
Valid = finite values; none → all NaN. `np.interp(tq, t[valid], values[valid])`, then NaN wherever the nearest
valid sample time is more than `max_gap_s` away (use `searchsorted` on the valid times).

## `build_frame_states(track, metrics, timeline, photo_display_s=3.5, fade_s=0.3)`
* `tq = timeline.track_time_s`; `np.interp` for lat, lon, `ele_m`, `dist_m`, `speed_mps`, `grade_pct`,
  `vspeed_m_per_h`, `gain_m`, `loss_m`, `moving_time_s`; heading via `unwrap_deg` → interp → `wrap_deg`.
* Sensors: `interpolate_at` per key in `track.sensors`.
* `point_index = clip(searchsorted(t, tq, "right") − 1, 0, N − 1)`; `progress = dist / dist_total` (0 if total is 0).
* `utc = start_time + timedelta(seconds=tq)` or None.
* Photo cards: every hold whose reason is `"photo:<k>"` opens a window `[s_k, s_k + photo_display_s)`. Alpha rises
  linearly from 0 to 1 over the first `fade_s` and falls to 0 over the last `fade_s`. Overlapping windows: the most
  recently started one wins. Outside any window: `active_photo=None`, `photo_alpha=0.0`.
* Build plain Python floats (not numpy scalars) for every FrameState field.

## Tests
`tests/test_timeline.py` (use `make_track` / `make_metrics` from conftest)
* 10 s at 30 fps → F = 300, `video_time_s == arange(300) / 30`, first track time 0, last = `t[-1]`, non-decreasing.
* Time pacing, no pauses, constant speed: track time is linear in the frame index (max deviation < 1 %).
* `make_track(pause=(200, 400))` with `compress_pauses`: the paused stretch takes ≈ 2 % of its real share of video
  time; with `compress_pauses=False` it takes its full share.
* Distance pacing: frame distance is linear in the frame index (< 1 % deviation).
* One hold of 2 s at the middle track time: 60 ± 1 HOLD frames with identical track time; `hold_start_s` ≈ 4.0 for a
  10 s video. Two holds at the same track time work. A hold at track time 0 works.
* Holds totalling ≥ duration − 1 s → `ValueError`.

`tests/test_frames.py`
* Length F; first frame at the track start, last at the end; `point_index` non-decreasing; `progress` 0 → 1.
* `utc` = start + track time; None for a track without time.
* Sensors interpolated; `interpolate_at` returns NaN across an 11 s gap with `max_gap_s=10` and a value across a 9 s one.
* Photo hold `"photo:0"` of 2 s with `photo_display_s=3.5`, `fade_s=0.3`: alpha 0 → 1 within 9 frames at 30 fps,
  1 in the middle, back to 0 at the end; `active_photo == 0` inside the window, None outside.
* Heading interpolation across 359° → 1° gives ≈ 0°, not ≈ 180°.

## Verify
```bash
uv run --frozen pytest tests/test_timeline.py tests/test_frames.py -q
uv run --frozen ruff check src/gpxflyover/timeline.py src/gpxflyover/frames.py tests/test_timeline.py tests/test_frames.py
```
