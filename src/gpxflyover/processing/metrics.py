"""Per-point track metrics (WP-07): speed, elevation, gain/loss, grade, vertical speed, heading, moving time.

Units: metres, seconds, degrees, m/s; vertical speed in m/h; grade in percent.
"""

from __future__ import annotations

import numpy as np

from gpxflyover.config import MetricsConfig
from gpxflyover.geo import cumulative_distance_m, initial_bearing_deg
from gpxflyover.models import Metrics, Track, TrackSummary
from gpxflyover.smoothing import gaussian_smooth, hysteresis_gain_loss, resample_uniform, savgol

_GRADE_GRID_M = 5.0
_GRADE_CLIP_PCT = 60.0
_HEADING_LOOKAROUND_M = 15.0


def detect_moving(t: np.ndarray, speed_mps: np.ndarray, moving_speed_kmh: float, min_pause_s: float) -> np.ndarray:
    """Bool per point: False inside stretches slower than moving_speed_kmh lasting >= min_pause_s.

    t in seconds, speed_mps in m/s, moving_speed_kmh in km/h, min_pause_s in seconds.
    """
    t_a = np.asarray(t, dtype=np.float64)
    v_a = np.asarray(speed_mps, dtype=np.float64)
    if t_a.ndim != 1 or t_a.shape != v_a.shape:
        raise ValueError("t and speed_mps must be 1-D arrays of the same length")
    moving = np.ones(t_a.shape[0], dtype=bool)
    if moving.shape[0] == 0:
        return moving
    slow = v_a < (moving_speed_kmh / 3.6)
    padded = np.concatenate([[False], slow, [False]]).astype(np.int8)
    edges = np.diff(padded)
    starts = np.flatnonzero(edges == 1)
    ends = np.flatnonzero(edges == -1) - 1
    for start, end in zip(starts.tolist(), ends.tolist(), strict=True):
        if t_a[end] - t_a[start] >= min_pause_s:
            moving[start : end + 1] = False
    return moving


def _grade_pct(dist: np.ndarray, ele: np.ndarray, grade_window_m: float) -> np.ndarray:
    """Gradient in % from elevation on a ~5 m distance grid, smoothed, clipped to ±60 %, back on the points."""
    uniq_d, first = np.unique(dist, return_index=True)
    e_u = ele[first]
    m = max(2, int(np.ceil((uniq_d[-1] - uniq_d[0]) / _GRADE_GRID_M)) + 1)
    grid = np.linspace(uniq_d[0], uniq_d[-1], m)
    e_g = np.interp(grid, uniq_d, e_u)
    half = max(1, int(round(grade_window_m / 10.0)))
    i = np.arange(m)
    ip = np.clip(i + half, 0, m - 1)
    im = np.clip(i - half, 0, m - 1)
    run = grid[ip] - grid[im]
    with np.errstate(divide="ignore", invalid="ignore"):
        g = np.where(run > 0, (e_g[ip] - e_g[im]) / run * 100.0, 0.0)
    g = np.clip(gaussian_smooth(g, 1.0), -_GRADE_CLIP_PCT, _GRADE_CLIP_PCT)
    return np.asarray(np.interp(dist, grid, g), dtype=np.float64)


def _heading_deg(dist: np.ndarray, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Direction of travel from the points 15 m behind and ahead; forward/back-filled; all NaN -> 0."""
    n = dist.shape[0]
    jf = np.clip(np.searchsorted(dist, dist + _HEADING_LOOKAROUND_M, side="left"), 0, n - 1)
    jb = np.clip(np.searchsorted(dist, dist - _HEADING_LOOKAROUND_M, side="right") - 1, 0, n - 1)
    heading = np.asarray(initial_bearing_deg(lat[jb], lon[jb], lat[jf], lon[jf]), dtype=np.float64)
    heading = np.where(jb == jf, np.nan, heading)
    valid = np.isfinite(heading)
    if not valid.any():
        return np.zeros(n, dtype=np.float64)
    last_valid = np.maximum.accumulate(np.where(valid, np.arange(n), 0))
    out = heading[last_valid]
    first = int(np.argmax(valid))
    out[:first] = heading[first]
    return out


def compute_metrics(track: Track, cfg: MetricsConfig) -> Metrics:
    """Distance, speed, smoothed elevation, gain/loss, grade, vertical speed, heading, moving flags, summary."""
    t = np.asarray(track.t, dtype=np.float64)
    lat = np.asarray(track.lat, dtype=np.float64)
    lon = np.asarray(track.lon, dtype=np.float64)
    ele = np.asarray(track.ele, dtype=np.float64)
    n = t.shape[0]
    if n < 2:
        raise ValueError("track needs at least 2 points to compute metrics")

    dist = cumulative_distance_m(lat, lon)
    total_m = float(dist[-1])
    duration_s = float(t[-1])

    # 2. Speed.
    if track.has_time and n >= 3:
        t_u, d_u = resample_uniform(t, dist, 1.0)
        v_u = np.maximum(savgol(d_u, int(round(cfg.speed_window_s)), 2, deriv=1, delta=1.0), 0.0)
        speed = np.asarray(np.interp(t, t_u, v_u), dtype=np.float64)
    else:
        mean_speed = total_m / duration_s if duration_s > 0 else 0.0
        speed = np.full(n, mean_speed, dtype=np.float64)

    # 3. Elevation (smoothed on a 1 Hz grid).
    has_ele = bool(np.isfinite(ele).any())
    ele_m = np.full(n, np.nan, dtype=np.float64)
    if has_ele:
        t_e, e_u = resample_uniform(t, ele, 1.0)
        ele_m = np.asarray(np.interp(t, t_e, savgol(e_u, int(round(cfg.elevation_window_s)), 2)), dtype=np.float64)

    # 4. Gain and loss.
    if has_ele:
        gain, loss = hysteresis_gain_loss(ele_m, cfg.gain_threshold_m)
    else:
        gain = np.zeros(n, dtype=np.float64)
        loss = np.zeros(n, dtype=np.float64)

    # 5./6. Grade and vertical speed.
    if has_ele:
        grade = _grade_pct(dist, ele_m, cfg.grade_window_m)
        v_e = savgol(e_u, int(round(cfg.elevation_window_s)), 2, deriv=1, delta=1.0)
        vspeed = np.asarray(np.interp(t, t_e, v_e) * 3600.0, dtype=np.float64)
    else:
        grade = np.zeros(n, dtype=np.float64)
        vspeed = np.zeros(n, dtype=np.float64)

    # 7. Heading.
    heading = _heading_deg(dist, lat, lon)

    # 8./9. Moving flags and moving time.
    if track.has_time:
        moving = detect_moving(t, speed, cfg.moving_speed_kmh, cfg.min_pause_s)
    else:
        moving = np.ones(n, dtype=bool)
    moving_time = np.zeros(n, dtype=np.float64)
    moving_time[1:] = np.cumsum(np.where(moving[1:], np.diff(t), 0.0))

    # 10. Summary.
    moving_total = float(moving_time[-1])
    finite_ele = np.isfinite(ele_m)
    hr = track.sensors.get("hr")
    cad = track.sensors.get("cad")
    hr_ok = hr is not None and bool(np.isfinite(hr).any())
    cad_pos = cad[np.isfinite(cad) & (cad > 0)] if cad is not None else np.empty(0)
    summary = TrackSummary(
        distance_m=total_m,
        elapsed_s=duration_s,
        moving_s=moving_total,
        gain_m=float(gain[-1]),
        loss_m=float(loss[-1]),
        ele_min_m=float(np.min(ele_m[finite_ele])) if finite_ele.any() else float("nan"),
        ele_max_m=float(np.max(ele_m[finite_ele])) if finite_ele.any() else float("nan"),
        speed_avg_mps=total_m / moving_total if moving_total > 0 else 0.0,
        speed_max_mps=float(np.max(speed)),
        hr_avg=float(np.nanmean(hr)) if hr_ok else None,
        hr_max=float(np.nanmax(hr)) if hr_ok else None,
        cad_avg=float(np.mean(cad_pos)) if cad_pos.size else None,
    )
    return Metrics(
        dist_m=dist,
        speed_mps=speed,
        ele_m=ele_m,
        gain_m=np.asarray(gain, dtype=np.float64),
        loss_m=np.asarray(loss, dtype=np.float64),
        grade_pct=grade,
        vspeed_m_per_h=vspeed,
        heading_deg=heading,
        moving=moving,
        moving_time_s=moving_time,
        summary=summary,
    )
