"""Shared fixtures, synthetic-data and timing helpers. Pure numpy: no dependency on unimplemented modules."""

from __future__ import annotations

import math
import os
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from gpxflyover.models import FrameState, Metrics, Phase, Track, TrackSummary

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
M_PER_DEG = 111_195.0
TRACK_START = datetime(2026, 6, 1, 8, 0, 0, tzinfo=UTC)
# GitHub's shared Ubuntu runners drew the mini-map in 10-11 ms per frame, 2.3-2.5 times an M2's 4.4 ms.
CI_SLOWDOWN = 3.0


def time_budget_ms(budget_ms: float) -> float:
    """A timing test's limit: budget_ms on a developer machine, CI_SLOWDOWN times it where CI is set, as on GitHub."""
    on_ci = os.environ.get("CI", "").strip().lower() not in ("", "0", "false")
    return budget_ms * CI_SLOWDOWN if on_ci else budget_ms


def mean_call_ms[T](call: Callable[[T], object], items: Sequence[T], passes: int = 3) -> float:
    """Mean time of call(item) over items in ms, from the fastest of `passes` passes.

    The fastest pass leaves out one-time costs (font loading, first-use caches) and moments when other work slows the
    machine down, while a real slowdown slows every pass.
    """
    if not items or passes < 1:
        raise ValueError("mean_call_ms needs items and passes >= 1")
    fastest = math.inf
    for _ in range(passes):
        start = time.perf_counter()
        for item in items:
            call(item)
        fastest = min(fastest, time.perf_counter() - start)
    return fastest * 1000.0 / len(items)


def make_track(
    n: int = 601,
    dt: float = 1.0,
    speed: float = 3.0,
    heading_deg: float = 0.0,
    lat0: float = 47.37,
    lon0: float = 8.45,
    ele0: float = 500.0,
    climb_per_m: float = 0.05,
    pause: tuple[int, int] | None = None,
    hr: bool = True,
    activity_type: str | None = "running",
) -> Track:
    """Straight-line track at constant speed (m/s); points i0..i1 of `pause` stay in place; hr = 120 + 0.1 i."""
    if n < 2:
        raise ValueError("make_track needs n >= 2")
    t = np.arange(n, dtype=np.float64) * dt
    step_m = np.full(n, speed * dt, dtype=np.float64)
    step_m[0] = 0.0
    if pause is not None:
        i0, i1 = pause
        step_m[i0 + 1 : i1 + 1] = 0.0  # points i0..i1 share one position
    along = np.cumsum(step_m)  # metres travelled
    heading = math.radians(heading_deg)
    north = along * math.cos(heading)
    east = along * math.sin(heading)
    lat = lat0 + north / M_PER_DEG
    lon = lon0 + east / (M_PER_DEG * math.cos(math.radians(lat0)))
    ele = ele0 + climb_per_m * along
    sensors: dict[str, np.ndarray] = {}
    if hr:
        sensors["hr"] = 120.0 + 0.1 * np.arange(n, dtype=np.float64)
    return Track(
        t=t,
        lat=lat,
        lon=lon,
        ele=ele.astype(np.float64),
        segment=np.zeros(n, dtype=np.int32),
        sensors=sensors,
        start_time=TRACK_START,
        has_time=True,
        name="Synthetic",
        activity_type=activity_type,
    )


def make_metrics(track: Track) -> Metrics:
    """Simple reference metrics: equirectangular distances, finite differences, consistent summary."""
    n = len(track)
    t = track.t
    dt = np.diff(t)
    x = (track.lon - track.lon[0]) * M_PER_DEG * np.cos(np.radians(track.lat))
    y = (track.lat - track.lat[0]) * M_PER_DEG
    step = np.hypot(np.diff(x), np.diff(y))
    dist = np.concatenate([[0.0], np.cumsum(step)])
    with np.errstate(divide="ignore", invalid="ignore"):
        speed = np.where(dt > 0, step / dt, 0.0)
    speed = np.concatenate([[speed[0]], speed])
    ele = track.ele.copy()
    d_ele = np.diff(ele)
    gain = np.concatenate([[0.0], np.cumsum(np.where(d_ele > 0, d_ele, 0.0))])
    loss = np.concatenate([[0.0], np.cumsum(np.where(d_ele < 0, -d_ele, 0.0))])
    with np.errstate(divide="ignore", invalid="ignore"):
        grade_steps = np.where(step > 0, d_ele[: len(step)] / step * 100.0, 0.0)
        vspeed_steps = np.where(dt > 0, d_ele / dt * 3600.0, 0.0)
    grade = np.concatenate([[grade_steps[0]], grade_steps])
    vspeed = np.concatenate([[vspeed_steps[0]], vspeed_steps])
    # heading from the step vector; zero steps keep the previous heading (first value 0)
    raw_heading = np.degrees(np.arctan2(np.diff(x), np.diff(y))) % 360.0
    heading = np.zeros(n)
    current = 0.0
    for i in range(1, n):
        if step[i - 1] > 0:
            current = float(raw_heading[i - 1])
        heading[i] = current
    heading[0] = heading[1]
    moving = speed > 0.3
    moving_dt = np.concatenate([[0.0], dt]) * moving
    moving_time = np.cumsum(moving_dt)
    moving_time[0] = 0.0
    total_moving = float(moving_time[-1])
    hr = track.sensors.get("hr")
    summary = TrackSummary(
        distance_m=float(dist[-1]),
        elapsed_s=float(t[-1]),
        moving_s=total_moving,
        gain_m=float(gain[-1]),
        loss_m=float(loss[-1]),
        ele_min_m=float(np.nanmin(ele)) if np.any(np.isfinite(ele)) else float("nan"),
        ele_max_m=float(np.nanmax(ele)) if np.any(np.isfinite(ele)) else float("nan"),
        speed_avg_mps=float(dist[-1] / total_moving) if total_moving > 0 else 0.0,
        speed_max_mps=float(np.max(speed)),
        hr_avg=float(np.nanmean(hr)) if hr is not None else None,
        hr_max=float(np.nanmax(hr)) if hr is not None else None,
        cad_avg=None,
    )
    return Metrics(
        dist_m=dist,
        speed_mps=speed,
        ele_m=ele,
        gain_m=gain,
        loss_m=loss,
        grade_pct=grade,
        vspeed_m_per_h=vspeed,
        heading_deg=heading,
        moving=moving,
        moving_time_s=moving_time,
        summary=summary,
    )


def make_frames(track: Track, metrics: Metrics, n_frames: int = 90, fps: int = 30) -> list[FrameState]:
    """One FrameState per frame; frame f maps linearly onto track time, values by np.interp."""
    if n_frames < 2:
        raise ValueError("make_frames needs n_frames >= 2")
    video_t = np.arange(n_frames, dtype=np.float64) / fps
    track_t = video_t / video_t[-1] * float(track.t[-1])
    n = len(track)

    def at(values: np.ndarray) -> np.ndarray:
        return np.interp(track_t, track.t, values)

    lat = at(track.lat)
    lon = at(track.lon)
    ele = at(metrics.ele_m)
    dist = at(metrics.dist_m)
    speed = at(metrics.speed_mps)
    grade = at(metrics.grade_pct)
    vspeed = at(metrics.vspeed_m_per_h)
    heading = at(metrics.heading_deg)
    gain = at(metrics.gain_m)
    loss = at(metrics.loss_m)
    moving_time = at(metrics.moving_time_s)
    total = float(metrics.dist_m[-1])
    sensors_at = {key: at(values) for key, values in track.sensors.items()}
    states: list[FrameState] = []
    for f in range(n_frames):
        point_index = int(np.clip(np.searchsorted(track.t, track_t[f], side="right") - 1, 0, n - 1))
        utc = track.start_time + timedelta(seconds=float(track_t[f])) if track.start_time else None
        states.append(
            FrameState(
                index=f,
                video_time_s=float(video_t[f]),
                phase=Phase.MAIN,
                track_time_s=float(track_t[f]),
                utc=utc,
                progress=float(dist[f] / total) if total > 0 else 0.0,
                point_index=point_index,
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
            )
        )
    return states


def _flat(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    return np.full_like(np.asarray(lat, dtype=np.float64), 500.0)


def _hill(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    lat = np.asarray(lat, dtype=np.float64)
    lon = np.asarray(lon, dtype=np.float64)
    dy = (lat - 47.375) * M_PER_DEG
    dx = (lon - 8.455) * M_PER_DEG * np.cos(np.radians(47.375))
    d2 = dx * dx + dy * dy
    return 500.0 + 300.0 * np.exp(-d2 / (2.0 * 800.0**2))


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES_DIR


@pytest.fixture
def demo_gpx() -> Path:
    path = REPO_ROOT / "demo.gpx"
    if not path.exists():
        pytest.skip("demo GPX not present")
    return path


@pytest.fixture
def flat_sampler():
    return _flat


@pytest.fixture
def hill_sampler():
    return _hill
