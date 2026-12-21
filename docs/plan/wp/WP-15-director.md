# WP-15 — Auto-director and occlusion avoidance

**Wave 3 · needs WP-09 (rig, shots, planner)**

## Goal
Make the video feel filmed: a deterministic sequence of varied shots (establishing overview, chase, side, front,
orbit, closing overview) adapted to the route's shape and to photo holds, and a camera that never loses sight of
the athlete behind a ridge.

## Files you own
`src/gpxflyover/camera/director.py`, `src/gpxflyover/camera/occlusion.py`, `tests/test_director.py`,
`tests/test_occlusion.py`

## `curvature_deg_per_s(heading_deg, fps)`
`abs(np.gradient(unwrap_deg(heading_deg))) · fps`, then `gaussian_smooth(·, sigma=fps)`.

## `make_shot_list(n_frames, fps, cfg, heading_deg, hold_ranges)`
`rng = np.random.default_rng(cfg.seed)`; `curv = curvature_deg_per_s(heading_deg, fps)`; lengths in frames =
seconds · fps, rounded.
1. **Short videos:** under 8 s → `[CHASE over everything]`; under `2 · shot_min_s + 4` s → OVERVIEW for the first
   25 %, CHASE for the rest.
2. **Forced shots:** OVERVIEW `[0, round(min(4 s, 20 % of the video) · fps))` (establishing shot). For each photo
   hold range `(f0, f1)`: ORBIT over `[f0 − 0.5 s, f1 + 0.5 s)`, clipped and not overlapping earlier forced shots,
   params `{"start_offset": 20, "pitch": -28, "direction": ±1 alternating}`. For videos ≥ 20 s: OVERVIEW over the
   last 3 s, params `{"pitch": -45}` (closing pull-out).
3. **Fill every gap** between forced shots from left to right. A gap shorter than `shot_min_s` is absorbed by
   extending the shot before it (or the one after it, for a gap at frame 0). Otherwise: length
   `rng.uniform(shot_min_s, shot_max_s)`; if the rest of the gap after this shot would be shorter than `shot_min_s`,
   extend this shot to the gap end. Type:
   start from `SHOT_WEIGHTS`; weight of the previous shot's type = 0; mean curvature over the candidate window
   > 25 °/s (twisty) → CHASE and OVERVIEW × 1.5, SIDE and FRONT × 0.5; < 5 °/s (straight) → SIDE and FRONT × 1.5;
   normalise and draw with `rng.choice`. Params: CHASE `heading_offset ∈ U(−20, 20)`, `pitch ∈ U(−40, −28)`;
   SIDE `side ∈ {−1, 1}`; ORBIT `direction ∈ {−1, 1}`, `start_offset ∈ U(15, 45)`; OVERVIEW `pitch ∈ U(−55, −45)`;
   FRONT none. Round floats in params to 2 decimals.
4. Result: sorted, contiguous, covering `[0, n_frames)`, every shot ≥ 1 frame. Log the list at DEBUG.

## `avoid_occlusion(cam_lat, cam_lon, cam_h, tgt_lat, tgt_lon, tgt_h, sampler, fps, samples=6, margin_m=15.0, stride=3)`
1. Frames `idx = arange(0, F, stride)` plus `F − 1`.
2. For each frame in idx and `s_j = j / (samples + 1)`, j = 1…samples: sample point = linear interpolation of lat,
   lon and h between camera (s = 0) and target (s = 1). One batched `sampler` call for all of them.
3. `deficit_j = ground_j + margin_m − line_h_j`. Raising the camera by Δ raises the line at `s_j` by `Δ · (1 − s_j)`,
   so the needed `Δ = max(0, max_j deficit_j / (1 − s_j))`. Horizontal positions do not change, so one pass is exact.
4. Interpolate Δ to all frames; `rolling_max(Δ, fps)`; `gaussian_smooth(Δ, 0.5 · fps)`; return `cam_h + Δ`
   (never lower than the input).

## Tests
`tests/test_director.py` (heading arrays built in the test; `CameraConfig()` defaults)
* A 60 s / 30 fps video: shots sorted, contiguous, cover `[0, 1800)`, no zero-length shots; first OVERVIEW of 120
  frames; last shot OVERVIEW of 90 frames; no two consecutive unforced shots share a type; unforced lengths between
  `shot_min_s` and `2 · shot_max_s` seconds.
* Same seed → identical list; different seed → a different list.
* Hold range (900, 960) → an ORBIT shot covers it.
* Heading turning steadily (twisty) vs constant (straight), over 50 seeds: the share of SIDE+FRONT is higher on
  straight routes.
* 5 s and 12 s videos produce valid lists; `curvature_deg_per_s` of a constant heading ≈ 0, of +2°/frame at 30 fps
  ≈ 60 °/s in the middle.

`tests/test_occlusion.py`
* Flat sampler: output equals input.
* Ridge sampler (1,000 m inside a latitude band halfway between camera and target, 500 m elsewhere); camera at
  800 m, target at 502 m: after the call, re-sampling the 6 line points shows every one ≥ ground + margin − 0.5.
* Output ≥ input everywhere; per-frame change ≤ the raw Δ range (smooth); works for F = 1 and F = 2.
* Integration: `plan_camera(make_frames(...), cfg, hill_sampler, 1920, 1080, shots=make_shot_list(...))` returns
  finite poses whose `shot` names follow the shot list.

## Verify
```bash
uv run --frozen pytest tests/test_director.py tests/test_occlusion.py tests/test_planner.py -q
uv run --frozen ruff check src/gpxflyover/camera/director.py src/gpxflyover/camera/occlusion.py tests/test_director.py tests/test_occlusion.py
```
