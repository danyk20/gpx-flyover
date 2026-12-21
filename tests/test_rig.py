"""Tests for camera/rig.py (WP-09)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from gpxflyover.camera.rig import blend_rig, camera_position, fit_range_m, look_angles
from gpxflyover.geo import geodetic_to_enu
from gpxflyover.models import RigParams


def _rig(
    heading: float, pitch: float, range_m: float, lat: float = 47.0, lon: float = 8.0, h: float = 500.0
) -> RigParams:
    return RigParams(
        target_lat=lat,
        target_lon=lon,
        target_h=h,
        heading_deg=heading,
        pitch_deg=pitch,
        range_m=range_m,
    )


def test_camera_position_heading_zero_is_south_and_above() -> None:
    rig = _rig(0.0, -45.0, 1000.0)
    cam_lat, cam_lon, cam_h = camera_position(rig)
    e, n, u = geodetic_to_enu(cam_lat, cam_lon, cam_h, rig.target_lat, rig.target_lon, rig.target_h)
    assert float(n) == pytest.approx(-707.0, abs=1.0)
    assert float(u) == pytest.approx(707.0, abs=1.0)
    assert float(e) == pytest.approx(0.0, abs=1e-3)
    assert isinstance(cam_lat, float) and isinstance(cam_lon, float) and isinstance(cam_h, float)
    heading, pitch = look_angles(cam_lat, cam_lon, cam_h, rig.target_lat, rig.target_lon, rig.target_h)
    assert heading == pytest.approx(0.0, abs=0.05)
    assert pitch == pytest.approx(-45.0, abs=0.05)


def test_heading_90_puts_camera_west_of_target() -> None:
    rig = _rig(90.0, -30.0, 1000.0)
    cam_lat, cam_lon, cam_h = camera_position(rig)
    e, _, _ = geodetic_to_enu(cam_lat, cam_lon, cam_h, rig.target_lat, rig.target_lon, rig.target_h)
    assert float(e) < 0.0
    assert float(e) == pytest.approx(-1000.0 * math.cos(math.radians(30.0)), abs=1.0)


def test_look_angles_round_trip_random_rigs() -> None:
    rng = np.random.default_rng(1234)
    for _ in range(100):
        heading = float(rng.uniform(0.0, 360.0))
        pitch = float(rng.uniform(-80.0, -10.0))
        range_m = float(rng.uniform(100.0, 5000.0))
        rig = _rig(heading, pitch, range_m, lat=float(rng.uniform(-60, 60)), lon=float(rng.uniform(-170, 170)))
        cam = camera_position(rig)
        got_heading, got_pitch = look_angles(*cam, rig.target_lat, rig.target_lon, rig.target_h)
        diff = (got_heading - heading + 180.0) % 360.0 - 180.0
        assert abs(diff) < 0.05
        assert got_pitch == pytest.approx(pitch, abs=0.05)


def test_look_angles_coincident_points() -> None:
    assert look_angles(47.0, 8.0, 500.0, 47.0, 8.0, 500.0) == (0.0, -90.0)


def test_blend_rig_endpoints() -> None:
    a = _rig(10.0, -30.0, 100.0, lat=47.0, lon=8.0, h=500.0)
    b = _rig(200.0, -60.0, 10000.0, lat=47.2, lon=8.4, h=600.0)
    assert blend_rig(a, b, 0.0) == a
    got = blend_rig(a, b, 1.0)
    assert got.target_lat == pytest.approx(b.target_lat)
    assert got.target_lon == pytest.approx(b.target_lon)
    assert got.target_h == pytest.approx(b.target_h)
    assert got.heading_deg == pytest.approx(b.heading_deg)
    assert got.pitch_deg == pytest.approx(b.pitch_deg)
    assert got.range_m == pytest.approx(b.range_m)


def test_blend_rig_clips_weight() -> None:
    a = _rig(10.0, -30.0, 100.0)
    b = _rig(20.0, -40.0, 400.0)
    assert blend_rig(a, b, -5.0).range_m == pytest.approx(100.0)
    assert blend_rig(a, b, 5.0).range_m == pytest.approx(400.0)


def test_blend_rig_heading_takes_shortest_arc() -> None:
    a = _rig(350.0, -30.0, 1000.0)
    b = _rig(10.0, -30.0, 1000.0)
    got = blend_rig(a, b, 0.5)
    assert got.heading_deg == pytest.approx(0.0, abs=1e-6)


def test_blend_rig_range_is_geometric() -> None:
    a = _rig(0.0, -30.0, 100.0)
    b = _rig(0.0, -30.0, 10000.0)
    assert blend_rig(a, b, 0.5).range_m == pytest.approx(1000.0)


def test_blend_rig_rejects_non_positive_range() -> None:
    with pytest.raises(ValueError):
        blend_rig(_rig(0.0, -30.0, 0.0), _rig(0.0, -30.0, 100.0), 0.5)


def test_fit_range_landscape() -> None:
    assert fit_range_m(1000.0, 60.0, 16 / 9) == pytest.approx(1771.0, abs=2.0)


def test_fit_range_portrait_matches_landscape_narrow_angle() -> None:
    landscape = fit_range_m(1000.0, 60.0, 16 / 9)
    portrait = fit_range_m(1000.0, 60.0, 9 / 16)
    assert portrait == pytest.approx(landscape, rel=1e-9)


def test_fit_range_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        fit_range_m(-1.0, 60.0, 1.0)
    with pytest.raises(ValueError):
        fit_range_m(1000.0, 0.0, 1.0)
    with pytest.raises(ValueError):
        fit_range_m(1000.0, 60.0, 0.0)
