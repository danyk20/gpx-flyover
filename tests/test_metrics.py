"""Tests for processing/metrics.py (WP-07)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from conftest import make_track

from gpxflyover.config import MetricsConfig
from gpxflyover.io.gpx_reader import read_gpx
from gpxflyover.models import Metrics, Track
from gpxflyover.processing.clean import clean_track
from gpxflyover.processing.metrics import compute_metrics, detect_moving

CFG = MetricsConfig()
FIXTURE_NAMES = [
    "straight_line.gpx",
    "climb_loop.gpx",
    "with_pause.gpx",
    "no_time.gpx",
    "no_ele.gpx",
    "spike.gpx",
    "multi_segment.gpx",
    "minimal.gpx",
]


def _metrics(fixtures_dir: Path, name: str) -> tuple[Track, Metrics]:
    track = clean_track(read_gpx(fixtures_dir / name))
    return track, compute_metrics(track, CFG)


def test_detect_moving_pause_rules() -> None:
    t = np.arange(60, dtype=np.float64)
    speed = np.full(60, 3.0)
    speed[10:40] = 0.0  # 29 s standstill
    moving = detect_moving(t, speed, moving_speed_kmh=1.0, min_pause_s=20.0)
    assert moving[:10].all()
    assert not moving[10:40].any()
    assert moving[40:].all()
    short = detect_moving(t, speed, moving_speed_kmh=1.0, min_pause_s=30.0)
    assert short.all()


def test_detect_moving_rejects_mismatched_lengths() -> None:
    with pytest.raises(ValueError):
        detect_moving(np.arange(3.0), np.arange(4.0), 1.0, 20.0)


def test_straight_line(fixtures_dir: Path) -> None:
    _, m = _metrics(fixtures_dir, "straight_line.gpx")
    assert m.dist_m[-1] == pytest.approx(1000.0, abs=1.0)
    assert np.median(m.speed_mps) == pytest.approx(10.0, abs=0.2)
    assert m.summary.gain_m == pytest.approx(0.0)
    assert np.max(np.abs(m.grade_pct)) < 0.5
    assert np.all(np.abs(((m.heading_deg[5:-5] + 180) % 360) - 180) < 1.0)  # 0 ± 1 degrees
    assert np.median(m.heading_deg) == pytest.approx(0.0, abs=1.0)


def test_climb_loop(fixtures_dir: Path) -> None:
    track, m = _metrics(fixtures_dir, "climb_loop.gpx")
    s = m.summary
    assert s.distance_m == pytest.approx(3142.0, abs=5.0)
    assert s.gain_m == pytest.approx(200.0, abs=15.0)
    assert s.loss_m == pytest.approx(200.0, abs=15.0)
    assert s.ele_min_m == pytest.approx(900.0, abs=5.0)
    assert s.ele_max_m == pytest.approx(1100.0, abs=5.0)


def test_with_pause(fixtures_dir: Path) -> None:
    track, m = _metrics(fixtures_dir, "with_pause.gpx")
    standstill = slice(320, 410)
    assert not m.moving[standstill].any()
    assert m.moving[:250].all()
    assert m.summary.moving_s == pytest.approx(600.0, abs=10.0)
    assert m.summary.elapsed_s == pytest.approx(720.0, abs=1.0)


def test_no_time_constant_speed(fixtures_dir: Path) -> None:
    track, m = _metrics(fixtures_dir, "no_time.gpx")
    assert track.has_time is False
    assert np.allclose(m.speed_mps, 1.5, rtol=1e-6)
    assert np.all(m.moving)


def test_no_ele(fixtures_dir: Path) -> None:
    _, m = _metrics(fixtures_dir, "no_ele.gpx")
    assert np.all(np.isnan(m.ele_m))
    assert np.all(m.grade_pct == 0.0)
    assert np.all(m.vspeed_m_per_h == 0.0)
    assert m.summary.gain_m == 0.0
    assert m.summary.loss_m == 0.0
    assert np.isnan(m.summary.ele_min_m)
    assert np.isnan(m.summary.ele_max_m)


@pytest.mark.parametrize("name", FIXTURE_NAMES)
def test_invariants(fixtures_dir: Path, name: str) -> None:
    track, m = _metrics(fixtures_dir, name)
    n = len(track)
    for arr in (m.dist_m, m.speed_mps, m.ele_m, m.gain_m, m.loss_m, m.grade_pct, m.vspeed_m_per_h, m.heading_deg):
        assert arr.shape == (n,)
    assert m.moving.shape == (n,) and m.moving.dtype == bool
    assert m.moving_time_s.shape == (n,)
    assert np.all(np.diff(m.dist_m) >= 0)
    assert np.all(np.diff(m.gain_m) >= 0)
    assert np.all(np.diff(m.loss_m) >= 0)
    assert np.all(np.diff(m.moving_time_s) >= 0)
    assert np.all(m.speed_mps >= 0)
    assert np.all((m.heading_deg >= 0) & (m.heading_deg < 360))
    assert m.dist_m[0] == 0.0


def test_metrics_with_synthetic_track() -> None:
    track = make_track(n=121, speed=3.0, climb_per_m=0.1)
    m = compute_metrics(track, CFG)
    assert m.summary.speed_max_mps == pytest.approx(3.0, abs=0.1)
    assert m.summary.distance_m == pytest.approx(360.0, abs=1.0)
    assert m.summary.gain_m == pytest.approx(36.0, abs=3.0)
    assert m.summary.hr_avg is not None
    assert m.summary.cad_avg is None


def test_demo_summary(demo_gpx: Path) -> None:
    track = clean_track(read_gpx(demo_gpx))
    s = compute_metrics(track, CFG).summary
    assert 11_600.0 <= s.distance_m <= 11_800.0
    assert 300.0 <= s.gain_m <= 400.0
    assert s.elapsed_s == pytest.approx(3657.0, abs=1.0)
    assert 3500.0 <= s.moving_s <= 3660.0
    assert s.hr_avg is not None and 160.0 <= s.hr_avg <= 180.0
    assert s.cad_avg is not None and 70.0 <= s.cad_avg <= 85.0
    assert 3.0 < s.speed_max_mps < 6.5
