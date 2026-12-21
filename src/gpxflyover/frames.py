"""Per-frame state: telemetry interpolated at each frame's track time, photo card alpha (WP-08)."""

from __future__ import annotations

from datetime import timedelta

import numpy as np

from gpxflyover.geo import unwrap_deg, wrap_deg
from gpxflyover.models import FrameState, Metrics, Timeline, Track


def interpolate_at(t: np.ndarray, values: np.ndarray, tq: np.ndarray, max_gap_s: float = 10.0) -> np.ndarray:
    """np.interp that respects NaN: a NaN neighbour is replaced by the nearest valid sample within
    max_gap_s, else NaN.

    A query time becomes NaN when the nearest valid sample is more than ``max_gap_s`` away, or when it lies
    inside a gap between two valid samples that is longer than ``max_gap_s`` (so a dropout of 11 s is NaN
    throughout, even at its middle). Units: s for t and tq, same unit as the values.
    """
    t = np.asarray(t, dtype=np.float64)
    values = np.asarray(values, dtype=np.float64)
    tq = np.asarray(tq, dtype=np.float64)
    if t.shape != values.shape:
        raise ValueError("interpolate_at: t and values must have the same shape")
    valid = np.isfinite(values)
    if not np.any(valid):
        return np.full(tq.shape, np.nan, dtype=np.float64)
    tv = t[valid]
    vv = values[valid]
    m = tv.shape[0]
    out = np.interp(tq, tv, vv)

    lo = np.searchsorted(tv, tq, side="right") - 1  # last valid sample <= tq (may be -1)
    hi = lo + 1  # first valid sample > tq (may be m)
    lo_c = np.clip(lo, 0, m - 1)
    hi_c = np.clip(hi, 0, m - 1)
    nearest = np.minimum(np.abs(tq - tv[lo_c]), np.abs(tq - tv[hi_c]))
    gap = tv[hi_c] - tv[lo_c]
    bracketed = (lo >= 0) & (hi < m) & (tv[lo_c] != tq)
    too_far = (nearest > max_gap_s) | (bracketed & (gap > max_gap_s))
    out = np.where(too_far, np.nan, out)
    return np.asarray(out)


def _photo_windows(timeline: Timeline, photo_display_s: float) -> list[tuple[float, float, int]]:
    """(start_s, end_s, photo index) for every hold with reason "photo:<k>", sorted by start."""
    windows: list[tuple[float, float, int]] = []
    for hold, start_s in zip(timeline.holds, timeline.hold_start_s, strict=True):
        if not hold.reason.startswith("photo:"):
            continue
        try:
            photo_index = int(hold.reason.split(":", 1)[1])
        except ValueError as exc:
            raise ValueError(f"hold reason {hold.reason!r} must look like 'photo:<index>'") from exc
        start = float(start_s)
        windows.append((start, start + photo_display_s, photo_index))
    windows.sort(key=lambda w: w[0])
    return windows


def build_frame_states(
    track: Track, metrics: Metrics, timeline: Timeline, photo_display_s: float = 3.5, fade_s: float = 0.3
) -> list[FrameState]:
    """One FrameState per video frame (telemetry interpolated at the frame's track time, photo card state)."""
    if photo_display_s <= 0:
        raise ValueError("photo_display_s must be positive")
    if fade_s < 0:
        raise ValueError("fade_s must not be negative")
    t = np.asarray(track.t, dtype=np.float64)
    n = len(track)
    tq = np.asarray(timeline.track_time_s, dtype=np.float64)
    video_t = np.asarray(timeline.video_time_s, dtype=np.float64)
    n_frames = tq.shape[0]

    def at(values: np.ndarray) -> np.ndarray:
        return np.interp(tq, t, np.asarray(values, dtype=np.float64))

    lat = at(track.lat)
    lon = at(track.lon)
    ele = at(metrics.ele_m)
    dist = at(metrics.dist_m)
    speed = at(metrics.speed_mps)
    grade = at(metrics.grade_pct)
    vspeed = at(metrics.vspeed_m_per_h)
    heading = wrap_deg(np.interp(tq, t, unwrap_deg(metrics.heading_deg)))
    gain = at(metrics.gain_m)
    loss = at(metrics.loss_m)
    moving_time = at(metrics.moving_time_s)
    sensors_at = {key: interpolate_at(t, values, tq) for key, values in track.sensors.items()}

    point_index = np.clip(np.searchsorted(t, tq, side="right") - 1, 0, n - 1)
    total = float(metrics.dist_m[-1])
    progress = dist / total if total > 0 else np.zeros(n_frames, dtype=np.float64)

    # Photo cards: later-starting windows overwrite earlier ones, so the most recently started one wins.
    active = np.full(n_frames, -1, dtype=np.int64)
    alpha = np.zeros(n_frames, dtype=np.float64)
    for start, end, photo_index in _photo_windows(timeline, photo_display_s):
        inside = (video_t >= start) & (video_t < end)
        local = video_t - start
        if fade_s > 0:
            ramp = np.minimum(local / fade_s, (end - video_t) / fade_s)
        else:
            ramp = np.ones(n_frames, dtype=np.float64)
        active[inside] = photo_index
        alpha[inside] = np.clip(ramp[inside], 0.0, 1.0)

    states: list[FrameState] = []
    for f in range(n_frames):
        utc = track.start_time + timedelta(seconds=float(tq[f])) if track.start_time is not None else None
        photo = int(active[f])
        states.append(
            FrameState(
                index=f,
                video_time_s=float(video_t[f]),
                phase=timeline.phase[f],
                track_time_s=float(tq[f]),
                utc=utc,
                progress=float(progress[f]),
                point_index=int(point_index[f]),
                lat=float(lat[f]),
                lon=float(lon[f]),
                ele_m=float(ele[f]),
                dist_m=float(dist[f]),
                speed_mps=float(speed[f]),
                grade_pct=float(grade[f]),
                vspeed_m_per_h=float(vspeed[f]),
                heading_deg=float(heading[f]),
                gain_m=float(gain[f]),
                loss_m=float(loss[f]),
                moving_time_s=float(moving_time[f]),
                sensors={key: float(values[f]) for key, values in sensors_at.items()},
                active_photo=photo if photo >= 0 else None,
                photo_alpha=float(alpha[f]) if photo >= 0 else 0.0,
            )
        )
    return states
