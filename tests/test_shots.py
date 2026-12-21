"""Tests for camera/shots.py (WP-09)."""

from __future__ import annotations

import numpy as np
import pytest

from gpxflyover.camera.rig import fit_range_m
from gpxflyover.camera.shots import ShotContext, auto_range_m, shot_rigs
from gpxflyover.config import CameraConfig
from gpxflyover.models import Shot, ShotType


def _ctx(n: int = 301, fps: int = 30, heading: float = 0.0, aspect: float = 16 / 9) -> ShotContext:
    """North-going track of n frames: athlete moves 3 m/s north from 47.37 N."""
    lat = 47.37 + np.arange(n) * (3.0 / fps) / 111_195.0
    lon = np.full(n, 8.45)
    return ShotContext(
        fps=fps,
        lat=lat,
        lon=lon,
        target_h=np.full(n, 560.0),
        heading_deg=np.full(n, heading),
        center_lat=float(lat.mean()),
        center_lon=8.45,
        center_h=560.0,
        extent_m=3560.0,
        range_m=640.0,
        aspect=aspect,
        cfg=CameraConfig(),
    )


def _one(shot: Shot, ctx: ShotContext, f: int = 10):
    return shot_rigs(shot, ctx, f, f + 1)[0]


def test_auto_range_clamps() -> None:
    assert auto_range_m(3560.0) == pytest.approx(640.8, abs=0.05)
    assert auto_range_m(100.0) == pytest.approx(250.0)
    assert auto_range_m(1e6) == pytest.approx(3000.0)


def test_chase_heading_follows_path_with_offset() -> None:
    ctx = _ctx()
    rig = _one(Shot(ShotType.CHASE, 0, 300), ctx)
    assert rig.heading_deg == pytest.approx(0.0, abs=1e-9)
    assert rig.pitch_deg == pytest.approx(ctx.cfg.pitch_deg)
    assert rig.range_m == pytest.approx(640.0)
    offset = _one(Shot(ShotType.CHASE, 0, 300, {"heading_offset": 45.0, "range_scale": 2.0}), ctx)
    assert offset.heading_deg == pytest.approx(45.0)
    assert offset.range_m == pytest.approx(1280.0)


def test_chase_target_is_athlete() -> None:
    ctx = _ctx()
    rig = _one(Shot(ShotType.CHASE, 0, 300), ctx, f=50)
    assert rig.target_lat == pytest.approx(ctx.lat[50])
    assert rig.target_lon == pytest.approx(ctx.lon[50])
    assert rig.target_h == pytest.approx(560.0)


def test_side_headings() -> None:
    ctx = _ctx()
    assert _one(Shot(ShotType.SIDE, 0, 300), ctx).heading_deg == pytest.approx(90.0)
    assert _one(Shot(ShotType.SIDE, 0, 300, {"side": -1.0}), ctx).heading_deg == pytest.approx(270.0)
    rig = _one(Shot(ShotType.SIDE, 0, 300), ctx)
    assert rig.pitch_deg == pytest.approx(-22.0)
    assert rig.range_m == pytest.approx(0.85 * 640.0)


def test_front_heading() -> None:
    ctx = _ctx()
    rig = _one(Shot(ShotType.FRONT, 0, 300), ctx)
    assert rig.heading_deg == pytest.approx(180.0)
    assert rig.pitch_deg == pytest.approx(-25.0)
    assert rig.range_m == pytest.approx(0.9 * 640.0)


def test_orbit_sweeps_with_time() -> None:
    ctx = _ctx()
    shot = Shot(ShotType.ORBIT, 30, 300)
    start = _one(shot, ctx, f=30)
    later = _one(shot, ctx, f=60)  # one second later at 30 fps
    assert start.heading_deg == pytest.approx(30.0)
    assert (later.heading_deg - start.heading_deg) % 360.0 == pytest.approx(ctx.cfg.orbit_deg_per_s, abs=1e-9)
    assert start.pitch_deg == pytest.approx(-30.0)
    assert start.range_m == pytest.approx(640.0)


def test_orbit_reverse_direction() -> None:
    ctx = _ctx()
    shot = Shot(ShotType.ORBIT, 0, 300, {"direction": -1.0})
    later = _one(shot, ctx, f=30)
    assert (later.heading_deg - 30.0) % 360.0 == pytest.approx(360.0 - ctx.cfg.orbit_deg_per_s, abs=1e-9)


def test_overview_pitch_and_range() -> None:
    ctx = _ctx()
    rig = _one(Shot(ShotType.OVERVIEW, 0, 300), ctx, f=40)
    assert rig.pitch_deg == pytest.approx(-50.0)
    minimum = fit_range_m(ctx.extent_m, ctx.cfg.fov_deg, ctx.aspect)
    assert rig.range_m >= minimum - 1e-9
    assert rig.range_m >= 1.5 * ctx.range_m - 1e-9


def test_overview_target_blends_centre_and_athlete() -> None:
    ctx = _ctx()
    rig = _one(Shot(ShotType.OVERVIEW, 0, 300), ctx, f=40)
    assert rig.target_lat == pytest.approx(0.6 * ctx.center_lat + 0.4 * ctx.lat[40])
    assert rig.target_h == pytest.approx(0.6 * ctx.center_h + 0.4 * 560.0)


def test_shot_rigs_clips_frames_beyond_track() -> None:
    ctx = _ctx(n=50)
    rigs = shot_rigs(Shot(ShotType.CHASE, 0, 50), ctx, 45, 55)
    assert len(rigs) == 10
    assert all(np.isfinite(r.target_lat) for r in rigs)


def test_shot_rigs_headings_are_wrapped() -> None:
    ctx = _ctx(heading=350.0)
    rig = _one(Shot(ShotType.CHASE, 0, 300, {"heading_offset": 30.0}), ctx)
    assert rig.heading_deg == pytest.approx(20.0)
    assert 0.0 <= rig.heading_deg < 360.0
