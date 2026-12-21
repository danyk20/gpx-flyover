"""Tests for camera/occlusion.py (WP-15)."""

from __future__ import annotations

import numpy as np
import pytest
from conftest import make_frames, make_metrics, make_track

from gpxflyover.camera.director import make_shot_list
from gpxflyover.camera.occlusion import avoid_occlusion
from gpxflyover.camera.planner import plan_camera
from gpxflyover.config import CameraConfig
from gpxflyover.models import ShotType

M_PER_DEG = 111_195.0
MARGIN = 15.0
CAM_LAT, TGT_LAT, LON = 47.370, 47.380, 8.45


def _ridge(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    lat = np.asarray(lat, dtype=np.float64)
    inside = (lat >= 47.374) & (lat <= 47.376)
    return np.where(inside, 1000.0, 500.0)


def _constant(f: int, value: float) -> np.ndarray:
    return np.full(f, value, dtype=np.float64)


def test_flat_sampler_leaves_heights_unchanged(flat_sampler) -> None:
    f = 90
    cam_h = np.linspace(800.0, 900.0, f)
    out = avoid_occlusion(
        _constant(f, CAM_LAT), _constant(f, LON), cam_h,
        _constant(f, TGT_LAT), _constant(f, LON), _constant(f, 502.0),
        flat_sampler, 30,
    )  # fmt: skip
    np.testing.assert_allclose(out, cam_h)


@pytest.mark.parametrize("f", [1, 2, 90])
def test_ridge_line_of_sight_clears_ground(f: int) -> None:
    cam_h = _constant(f, 800.0)
    tgt_h = _constant(f, 502.0)
    cam_lat, cam_lon = _constant(f, CAM_LAT), _constant(f, LON)
    tgt_lat, tgt_lon = _constant(f, TGT_LAT), _constant(f, LON)
    out = avoid_occlusion(cam_lat, cam_lon, cam_h, tgt_lat, tgt_lon, tgt_h, _ridge, 30)
    assert out.shape == (f,)
    assert np.all(np.isfinite(out))
    # re-sample the 6 interior line-of-sight points with the raised camera
    s = np.arange(1, 7) / 7.0
    for i in range(f):
        lat = cam_lat[i] + s * (tgt_lat[i] - cam_lat[i])
        lon = cam_lon[i] + s * (tgt_lon[i] - cam_lon[i])
        line = out[i] + s * (tgt_h[i] - out[i])
        ground = _ridge(lat, lon)
        assert np.all(line >= ground + MARGIN - 0.5)


def test_output_never_lower_and_changes_smoothly() -> None:
    f = 120
    t = np.arange(f, dtype=np.float64)
    cam_lat = CAM_LAT + 0.00005 * t
    cam_h = 780.0 + 2.0 * t
    tgt_lat = np.full(f, TGT_LAT)
    tgt_h = np.full(f, 502.0)
    lon = _constant(f, LON)
    out = avoid_occlusion(cam_lat, lon, cam_h, tgt_lat, lon, tgt_h, _ridge, 30)
    assert np.all(out >= cam_h - 1e-9)
    raw_range = float(np.ptp(out - cam_h))
    assert raw_range > 0.0  # the ridge actually forces a raise somewhere
    assert np.max(np.abs(np.diff(out - cam_h))) <= raw_range


def test_integration_with_planner_and_shot_list(hill_sampler) -> None:
    fps = 30
    n = 60 * fps
    track = make_track(n=601, dt=1.0, speed=3.0)
    metrics = make_metrics(track)
    frames = make_frames(track, metrics, n_frames=n, fps=fps)
    heading = np.array([fr.heading_deg for fr in frames])
    cfg = CameraConfig()
    shots = make_shot_list(n, fps, cfg, heading, [(900, 960)])
    poses = plan_camera(frames, cfg, hill_sampler, 1920, 1080, shots=shots)
    assert len(poses) == n
    values = np.array([[p.lat, p.lon, p.height_m, p.heading_deg, p.pitch_deg] for p in poses])
    assert np.all(np.isfinite(values))
    expected = [shot.type.value for shot in shots for _ in range(shot.start_frame, shot.end_frame)]
    assert [p.shot for p in poses] == expected
    assert any(shot.type is ShotType.ORBIT for shot in shots)
