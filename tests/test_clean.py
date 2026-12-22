"""Tests for processing/clean.py (WP-07)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from gpxflyover.geo import cumulative_distance_m
from gpxflyover.io.gpx_reader import read_gpx
from gpxflyover.models import SENSOR_KEYS, RawPoint, RawTrack
from gpxflyover.processing.clean import ASSUMED_SPEED_MPS, activity_key, clean_track

START = datetime(2026, 6, 1, 8, 0, 0, tzinfo=UTC)
M_PER_DEG = 111_195.0


def test_activity_key() -> None:
    assert activity_key("trail_running") == "running"
    assert activity_key("Road Biking") == "cycling"
    assert activity_key("hiking") == "hiking"
    assert activity_key("Trekking") == "hiking"
    assert activity_key("walking") == "walking"
    assert activity_key("ride") == "cycling"
    assert activity_key("yoga") == "default"
    assert activity_key(None) == "default"


def test_straight_line(fixtures_dir: Path) -> None:
    track = clean_track(read_gpx(fixtures_dir / "straight_line.gpx"))
    assert len(track) == 101
    assert track.t[0] == 0.0
    assert track.t[-1] == pytest.approx(100.0)
    assert np.all(np.diff(track.t) > 0)
    assert track.has_time
    assert track.start_time is not None


def test_spike_removed(fixtures_dir: Path) -> None:
    track = clean_track(read_gpx(fixtures_dir / "spike.gpx"))
    assert len(track) == 100
    assert cumulative_distance_m(track.lat, track.lon)[-1] == pytest.approx(1000.0, abs=2.0)


def test_no_time_uses_synthetic_axis(fixtures_dir: Path) -> None:
    track = clean_track(read_gpx(fixtures_dir / "no_time.gpx"))
    assert track.has_time is False
    assert track.start_time is None
    assert np.all(np.diff(track.t) > 0)
    dist = cumulative_distance_m(track.lat, track.lon)
    assert track.t[-1] == pytest.approx(dist[-1] / ASSUMED_SPEED_MPS["default"])


def test_no_ele_is_all_nan(fixtures_dir: Path) -> None:
    track = clean_track(read_gpx(fixtures_dir / "no_ele.gpx"))
    assert np.all(np.isnan(track.ele))


def test_multi_segment_ids(fixtures_dir: Path) -> None:
    track = clean_track(read_gpx(fixtures_dir / "multi_segment.gpx"))
    assert set(np.unique(track.segment).tolist()) == {0, 1}
    assert track.segment.dtype == np.int32


def test_minimal_two_points(fixtures_dir: Path) -> None:
    track = clean_track(read_gpx(fixtures_dir / "minimal.gpx"))
    assert len(track) == 2
    assert track.t[0] == 0.0
    assert track.t[1] > 0.0


def test_fewer_than_two_points_raises() -> None:
    raw = RawTrack(points=[RawPoint(lat=46.0, lon=7.0, ele=None, time=None)])
    with pytest.raises(ValueError, match="fewer than 2 usable points"):
        clean_track(raw)


def test_invalid_coordinates_dropped() -> None:
    points = [
        RawPoint(lat=46.0, lon=7.0, ele=None, time=START),
        RawPoint(lat=float("nan"), lon=7.0, ele=None, time=START + timedelta(seconds=1)),
        RawPoint(lat=91.0, lon=7.0, ele=None, time=START + timedelta(seconds=2)),
        RawPoint(lat=46.0001, lon=181.0, ele=None, time=START + timedelta(seconds=3)),
        RawPoint(lat=46.0002, lon=7.0, ele=None, time=START + timedelta(seconds=4)),
    ]
    track = clean_track(RawTrack(points=points))
    assert len(track) == 2
    assert track.lat[-1] == pytest.approx(46.0002)


def test_decimation_large_track() -> None:
    n = 50_000
    points = [
        RawPoint(lat=46.0 + i * 0.5 / M_PER_DEG, lon=7.0, ele=500.0, time=START + timedelta(seconds=i))
        for i in range(n)
    ]
    track = clean_track(RawTrack(points=points))
    assert len(track) <= 20_000
    assert len(track) > 10_000
    assert track.t[0] == 0.0
    assert track.lat[0] == pytest.approx(points[0].lat)
    assert track.lat[-1] == pytest.approx(points[-1].lat)
    assert np.all(np.diff(track.t) > 0)


def test_unsorted_and_duplicate_timestamps_sorted() -> None:
    order = [0, 2, 1, 3, 3, 5, 4, 6, 7, 7, 8]
    points = [
        RawPoint(
            lat=46.0 + i * 1e-4,
            lon=7.0,
            ele=500.0,
            time=START + timedelta(seconds=i),
        )
        for i in order
    ]
    track = clean_track(RawTrack(points=points))
    assert np.all(np.diff(track.t) > 0)
    assert track.t[0] == 0.0
    assert track.start_time == START
    # sorted by time: latitudes must come out increasing with index
    assert np.all(np.diff(track.lat) > 0)


def test_no_time_drops_duplicate_positions() -> None:
    points = [RawPoint(lat=46.0 + i * 1e-4, lon=7.0, ele=None, time=None) for i in range(5)]
    points.insert(2, RawPoint(lat=points[1].lat, lon=7.0, ele=None, time=None))
    track = clean_track(RawTrack(points=points))
    assert len(track) == 5
    assert np.all(np.diff(track.t) > 0)


def test_elevation_spike_filled() -> None:
    points = []
    for i in range(20):
        ele = 9000.0 if i == 10 else 500.0 + i
        points.append(RawPoint(lat=46.0 + i * 1e-4, lon=7.0, ele=ele, time=START + timedelta(seconds=i)))
    track = clean_track(RawTrack(points=points))
    assert np.all(np.isfinite(track.ele))
    assert track.ele.max() < 600.0


def test_sensor_keys_and_gaps() -> None:
    points = []
    for i in range(10):
        sensors = {"hr": 120.0 + i} if i % 2 == 0 else {}
        points.append(
            RawPoint(lat=46.0 + i * 1e-4, lon=7.0, ele=None, time=START + timedelta(seconds=i), sensors=sensors)
        )
    track = clean_track(RawTrack(points=points))
    assert set(track.sensors) == {"hr"}
    assert set(SENSOR_KEYS) >= set(track.sensors)
    assert np.isnan(track.sensors["hr"][1])
    assert track.sensors["hr"][0] == pytest.approx(120.0)


def test_demo_track(demo_gpx: Path) -> None:
    track = clean_track(read_gpx(demo_gpx))
    assert len(track) == 1198
    assert track.has_time
    assert set(track.sensors) == {"hr", "cad"}


def _climb_points(rate_mps: float) -> RawTrack:
    """40 s at 1 point per second; from point 10 the elevation climbs rate_mps for 5 s, then stays."""
    return RawTrack(
        points=[
            RawPoint(
                lat=46.0 + i * 1e-4,
                lon=7.0,
                ele=1000.0 + rate_mps * min(max(i - 10, 0), 5),
                time=START + timedelta(seconds=i),
            )
            for i in range(40)
        ]
    )


def test_fast_climbs_are_sensor_errors_on_foot_but_not_in_flight() -> None:
    raw = _climb_points(30.0)  # a thermal or a spiral dive: 30 m/s
    raw_ele = np.array([p.ele for p in raw.points])
    on_foot = clean_track(raw)
    assert not np.allclose(on_foot.ele, raw_ele)  # above 10 m/s: replaced by an interpolation
    np.testing.assert_allclose(clean_track(raw, flight=True).ele, raw_ele)


def test_flight_still_fills_elevation_spikes() -> None:
    points = []
    for i in range(20):
        ele = 9000.0 if i == 10 else 500.0 + i
        points.append(RawPoint(lat=46.0 + i * 1e-4, lon=7.0, ele=ele, time=START + timedelta(seconds=i)))
    track = clean_track(RawTrack(points=points), flight=True)
    assert track.ele.max() < 600.0
