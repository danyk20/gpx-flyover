"""Track cleaning (WP-07): RawTrack -> columnar Track.

Units: metres, seconds, degrees, m/s. Times are timezone-aware UTC datetimes in the input;
the output time axis `t` is seconds since the first kept point (or synthetic, see `has_time`).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from gpxflyover.geo import cumulative_distance_m, haversine_m
from gpxflyover.models import SENSOR_KEYS, RawTrack, Track
from gpxflyover.smoothing import fill_nan_linear

logger = logging.getLogger(__name__)

ASSUMED_SPEED_MPS: dict[str, float] = {"running": 3.0, "walking": 1.3, "hiking": 1.1, "cycling": 6.0, "default": 1.5}
MAX_SPEED_MPS: dict[str, float] = {"running": 12.0, "walking": 4.0, "hiking": 4.0, "cycling": 30.0, "default": 60.0}

_SPIKE_LEG_M = 200.0  # a spike needs both legs longer than this
_SPIKE_DETOUR_RATIO = 0.25  # d(prev, next) below this fraction of the two legs
_ELE_MAX_RATE_MPS = 10.0  # elevation changes faster than this are treated as sensor errors
_FLIGHT_ELE_MAX_RATE_MPS = 60.0  # the same for flights: spiral dives, even free fall, still pass
_MIN_TIMED_FRACTION = 0.5


def activity_key(activity_type: str | None) -> str:
    """Map a GPX <type> ("trail_running", "road_biking", "Hiking", None …) to a key of the tables above."""
    if not activity_type:
        return "default"
    text = activity_type.lower()
    if "run" in text:
        return "running"
    if "walk" in text:
        return "walking"
    if "hik" in text or "trek" in text:
        return "hiking"
    if "bik" in text or "cycl" in text or "ride" in text:
        return "cycling"
    return "default"


@dataclass(slots=True)
class _Columns:
    """Working arrays, one entry per point that is still kept."""

    lat: np.ndarray
    lon: np.ndarray
    ele: np.ndarray  # NaN where unknown
    secs: np.ndarray  # POSIX seconds, NaN where the point has no time
    seg: np.ndarray  # int64 segment index from the reader
    orig: np.ndarray  # index into RawTrack.points
    sensors: dict[str, np.ndarray]

    def __len__(self) -> int:
        return int(self.lat.shape[0])

    def take(self, idx: np.ndarray) -> _Columns:
        return _Columns(
            lat=self.lat[idx],
            lon=self.lon[idx],
            ele=self.ele[idx],
            secs=self.secs[idx],
            seg=self.seg[idx],
            orig=self.orig[idx],
            sensors={key: values[idx] for key, values in self.sensors.items()},
        )


def _dedupe_mask(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Keep the first point of every run of points at exactly the same position."""
    keep = np.ones(lat.shape[0], dtype=bool)
    if lat.shape[0] > 1:
        same = (lat[1:] == lat[:-1]) & (lon[1:] == lon[:-1])
        keep[1:] = ~same
    return keep


def _spike_mask(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """True for interior points that are out-and-back detours of more than 200 m on both legs."""
    n = lat.shape[0]
    spike = np.zeros(n, dtype=bool)
    if n < 3:
        return spike
    d_prev = haversine_m(lat[:-2], lon[:-2], lat[1:-1], lon[1:-1])
    d_next = haversine_m(lat[1:-1], lon[1:-1], lat[2:], lon[2:])
    d_skip = haversine_m(lat[:-2], lon[:-2], lat[2:], lon[2:])
    spike[1:-1] = (d_prev > _SPIKE_LEG_M) & (d_next > _SPIKE_LEG_M) & (d_skip < _SPIKE_DETOUR_RATIO * (d_prev + d_next))
    return spike


def _overspeed_mask(cols: _Columns, max_speed_mps: float, candidates: np.ndarray) -> np.ndarray:
    """Points whose speed from the last kept point exceeds max_speed_mps (sequential, needs times)."""
    n = len(cols)
    drop = np.zeros(n, dtype=bool)
    last = 0
    for i in range(1, n):
        if not candidates[i]:
            continue
        dist = float(haversine_m(cols.lat[last], cols.lon[last], cols.lat[i], cols.lon[i]))
        dt = float(cols.secs[i] - cols.secs[last])
        if dt > 0 and dist / dt > max_speed_mps:
            drop[i] = True
        else:
            last = i
    return drop


def _decimate_index(lat: np.ndarray, lon: np.ndarray, max_points: int) -> np.ndarray:
    """Indices kept by distance-based decimation (first point, last point and one point per distance bin)."""
    n = lat.shape[0]
    dist = cumulative_distance_m(lat, lon)
    total = float(dist[-1])
    targets = np.arange(1, max_points - 1, dtype=np.float64) * (total / (max_points - 1))
    hits = np.clip(np.searchsorted(dist, targets, side="right"), 0, n - 1)
    return np.unique(np.concatenate([[0, n - 1], hits]).astype(np.int64))


def clean_track(raw: RawTrack, max_points: int = 20_000, flight: bool = False) -> Track:
    """Validate, sort, de-duplicate, drop outliers, fill elevation gaps, decimate; see WP-07.

    flight: the elevation is the track's height in the air (track_style.altitude "gps"), so it may change up to
    60 m/s instead of 10 m/s before a change counts as a sensor error.
    """
    if max_points < 2:
        raise ValueError(f"max_points must be >= 2, got {max_points}")
    points = raw.points
    n_input = len(points)
    cols = _Columns(
        lat=np.array([p.lat for p in points], dtype=np.float64),
        lon=np.array([p.lon for p in points], dtype=np.float64),
        ele=np.array([np.nan if p.ele is None else float(p.ele) for p in points], dtype=np.float64),
        secs=np.array([np.nan if p.time is None else p.time.timestamp() for p in points], dtype=np.float64),
        seg=np.array([p.segment for p in points], dtype=np.int64),
        orig=np.arange(n_input, dtype=np.int64),
        sensors={key: np.array([p.sensors.get(key, np.nan) for p in points], dtype=np.float64) for key in SENSOR_KEYS},
    )

    # 1. Coordinates.
    valid = np.isfinite(cols.lat) & np.isfinite(cols.lon) & (np.abs(cols.lat) <= 90) & (np.abs(cols.lon) <= 180)
    dropped_coords = n_input - int(valid.sum())
    cols = cols.take(np.flatnonzero(valid))

    # 2. Time ordering, or position-based de-duplication when the track has no usable times.
    timed = np.isfinite(cols.secs)
    has_time = len(cols) > 0 and float(timed.mean()) >= _MIN_TIMED_FRACTION
    if has_time:
        dropped_untimed = int((~timed).sum())
        cols = cols.take(np.flatnonzero(timed))
        cols = cols.take(np.argsort(cols.secs, kind="stable"))
        keep = np.ones(len(cols), dtype=bool)
        if len(cols) > 1:
            running_max = np.maximum.accumulate(cols.secs)
            keep[1:] = cols.secs[1:] > running_max[:-1]
        dropped_time = int((~keep).sum())
        cols = cols.take(np.flatnonzero(keep))
    else:
        dropped_untimed = 0
        keep = _dedupe_mask(cols.lat, cols.lon)
        dropped_time = int((~keep).sum())
        cols = cols.take(np.flatnonzero(keep))
    _require_two(cols)

    # 3. Spikes (geometric, then speed from the last kept point when times exist).
    spikes = _spike_mask(cols.lat, cols.lon)
    speeding = np.zeros(len(cols), dtype=bool)
    if has_time:
        key = activity_key(raw.activity_type)
        speeding = _overspeed_mask(cols, MAX_SPEED_MPS[key], ~spikes)
    drop = spikes | speeding
    cols = cols.take(np.flatnonzero(~drop))
    if not has_time:
        cols = cols.take(np.flatnonzero(_dedupe_mask(cols.lat, cols.lon)))
    logger.info(
        "track cleaning: %d of %d points kept; dropped %d invalid coordinates, %d without time, "
        "%d out of order or duplicate times, %d duplicate positions, %d geometric spikes, %d over-speed points",
        len(cols),
        n_input,
        dropped_coords,
        dropped_untimed,
        dropped_time if has_time else 0,
        dropped_time if not has_time else 0,
        int(spikes.sum()),
        int(speeding.sum()),
    )
    _require_two(cols)

    # 4. Time axis.
    key = activity_key(raw.activity_type)
    if has_time:
        t = cols.secs - cols.secs[0]
        start_time = points[int(cols.orig[0])].time
    else:
        t = cumulative_distance_m(cols.lat, cols.lon) / ASSUMED_SPEED_MPS[key]
        start_time = None

    # 5. Elevation: remove implausible jumps, then fill gaps linearly.
    ele = cols.ele.copy()
    if np.isfinite(ele).any():
        with np.errstate(invalid="ignore", divide="ignore"):
            rate = np.abs(np.diff(ele)) / np.diff(t)
        max_rate = _FLIGHT_ELE_MAX_RATE_MPS if flight else _ELE_MAX_RATE_MPS
        bad_steps = np.flatnonzero(rate > max_rate)
        mark = np.zeros(ele.shape[0], dtype=bool)
        mark[bad_steps] = True
        mark[bad_steps + 1] = True
        if mark.any():
            logger.info("track cleaning: %d elevation values set to gaps (> %.0f m/s)", int(mark.sum()), max_rate)
        ele[mark] = np.nan
        ele = fill_nan_linear(ele)

    # 6. Sensors: keep only keys with at least one finite value.
    sensors = {key_: values.copy() for key_, values in cols.sensors.items() if np.isfinite(values).any()}

    # 7. Decimation for long tracks.
    lat, lon, seg = cols.lat, cols.lon, cols.seg
    if len(cols) > max_points:
        idx = _decimate_index(lat, lon, max_points)
        logger.info("track cleaning: decimated %d points to %d", len(cols), idx.shape[0])
        t, lat, lon, ele, seg = t[idx], lat[idx], lon[idx], ele[idx], seg[idx]
        sensors = {key_: values[idx] for key_, values in sensors.items()}

    # 8./9. Result.
    _require_two(lat)
    return Track(
        t=np.asarray(t, dtype=np.float64),
        lat=np.asarray(lat, dtype=np.float64),
        lon=np.asarray(lon, dtype=np.float64),
        ele=np.asarray(ele, dtype=np.float64),
        segment=np.asarray(seg, dtype=np.int32),
        sensors=sensors,
        start_time=start_time,
        has_time=has_time,
        name=raw.name,
        activity_type=raw.activity_type,
    )


def _require_two(cols: _Columns | np.ndarray) -> None:
    size = len(cols) if isinstance(cols, _Columns) else int(np.asarray(cols).shape[0])
    if size < 2:
        raise ValueError("track has fewer than 2 usable points")
