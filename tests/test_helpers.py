"""Tests for the synthetic-data and timing helpers in conftest.py (they are used by every later test module)."""

from __future__ import annotations

import time

import numpy as np
import pytest
from conftest import CI_SLOWDOWN, make_frames, make_metrics, make_track, mean_call_ms, time_budget_ms

from gpxflyover.models import Phase


def test_make_track_shapes_and_monotonic_time() -> None:
    track = make_track(n=101, dt=2.0)
    assert len(track) == 101
    for arr in (track.t, track.lat, track.lon, track.ele, track.segment):
        assert arr.shape == (101,)
    assert track.t[0] == 0.0
    assert np.all(np.diff(track.t) > 0)
    assert track.sensors["hr"].shape == (101,)


def test_make_track_pause_keeps_position() -> None:
    track = make_track(n=50, pause=(10, 20))
    assert np.allclose(track.lat[10:21], track.lat[10])
    assert track.lat[30] > track.lat[21]


def test_make_track_without_hr() -> None:
    assert make_track(n=5, hr=False).sensors == {}


def test_make_metrics_consistent_with_track() -> None:
    track = make_track(n=201, speed=3.0, dt=1.0)
    metrics = make_metrics(track)
    n = len(track)
    for arr in (metrics.dist_m, metrics.speed_mps, metrics.ele_m, metrics.gain_m, metrics.loss_m):
        assert arr.shape == (n,)
    assert metrics.dist_m[0] == 0.0
    assert np.all(np.diff(metrics.dist_m) >= 0)
    assert np.all(np.diff(metrics.gain_m) >= 0)
    assert np.all(np.diff(metrics.moving_time_s) >= 0)
    assert abs(metrics.summary.distance_m - 600.0) < 1.0  # 200 steps of 3 m
    assert abs(metrics.summary.speed_avg_mps - 3.0) < 0.01
    assert metrics.moving.all()


def test_make_metrics_pause_is_not_moving() -> None:
    track = make_track(n=60, pause=(20, 30))
    metrics = make_metrics(track)
    assert not metrics.moving[25]
    assert metrics.moving[50]


def test_make_frames_shapes_and_monotonic_values() -> None:
    track = make_track(n=601, dt=1.0)
    metrics = make_metrics(track)
    frames = make_frames(track, metrics, n_frames=90, fps=30)
    assert len(frames) == 90
    assert [f.index for f in frames] == list(range(90))
    assert all(f.phase is Phase.MAIN for f in frames)
    track_t = np.array([f.track_time_s for f in frames])
    dist = np.array([f.dist_m for f in frames])
    assert np.all(np.diff(track_t) >= 0)
    assert np.all(np.diff(dist) >= -1e-9)
    assert track_t[0] == 0.0 and abs(track_t[-1] - track.t[-1]) < 1e-9
    assert frames[0].utc == track.start_time
    assert "hr" in frames[0].sensors


@pytest.mark.parametrize(
    ("value", "on_ci"), [(None, False), ("", False), ("0", False), ("false", False), ("true", True), ("1", True)]
)
def test_time_budget_ms_allows_ci_runners_more_time(
    monkeypatch: pytest.MonkeyPatch, value: str | None, on_ci: bool
) -> None:
    if value is None:
        monkeypatch.delenv("CI", raising=False)
    else:
        monkeypatch.setenv("CI", value)
    assert time_budget_ms(10.0) == (10.0 * CI_SLOWDOWN if on_ci else 10.0)


def test_mean_call_ms_reports_the_fastest_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [0.0]
    costs = iter([0.030, 0.030, 0.010, 0.012, 0.020, 0.020])  # seconds: three passes over two items
    monkeypatch.setattr(time, "perf_counter", lambda: clock[0])

    def call(_item: int) -> None:
        clock[0] += next(costs)

    assert mean_call_ms(call, [1, 2]) == pytest.approx(11.0)  # the 22 ms pass, not the 60 ms first one


@pytest.mark.parametrize(("items", "passes"), [([], 3), ([1], 0)])
def test_mean_call_ms_needs_items_and_a_pass(items: list[int], passes: int) -> None:
    with pytest.raises(ValueError, match="mean_call_ms"):
        mean_call_ms(lambda _item: None, items, passes)
