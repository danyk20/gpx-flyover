"""Tests for camera/planner.py (WP-09)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from conftest import make_frames, make_metrics, make_track

from gpxflyover.camera.planner import enforce_clearance, path_heading, plan_camera
from gpxflyover.config import CameraConfig
from gpxflyover.geo import angle_diff_deg
from gpxflyover.models import Shot, ShotType


def _frames(heading_deg: float = 0.0, n_frames: int = 90, fps: int = 30, pause=None):
    track = make_track(heading_deg=heading_deg, pause=pause)
    return make_frames(track, make_metrics(track), n_frames=n_frames, fps=fps)


def test_path_heading_straight_east() -> None:
    frames = _frames(heading_deg=90.0)
    lat = np.array([f.lat for f in frames])
    lon = np.array([f.lon for f in frames])
    h = path_heading(lat, lon, 30, CameraConfig())
    assert h.shape == (len(frames),)
    assert np.all(np.abs(angle_diff_deg(90.0, h)) <= 1.0)


def test_path_heading_sharp_turn_changes_gradually() -> None:
    # 60 s of 3 m/s north, then 60 s east, sampled at 1 Hz and mapped to 30 fps frames.
    n = 121
    t = np.arange(n, dtype=float)
    north = np.minimum(t, 60.0) * 3.0
    east = np.maximum(t - 60.0, 0.0) * 3.0
    lat = 47.37 + north / 111_195.0
    lon = 8.45 + east / (111_195.0 * math.cos(math.radians(47.37)))
    fps = 30
    video_t = np.arange(0, (n - 1) * fps)
    lat_f = np.interp(video_t / fps, t, lat)
    lon_f = np.interp(video_t / fps, t, lon)
    h = path_heading(lat_f, lon_f, fps, CameraConfig())
    assert np.max(np.abs(np.diff(np.unwrap(np.deg2rad(h))))) < np.deg2rad(3.0)
    # the turn happens: start near 0 deg, end near 90 deg
    assert h[0] == pytest.approx(0.0, abs=1.0)
    assert h[-1] == pytest.approx(90.0, abs=2.0)


def test_path_heading_paused_frames_keep_previous_heading() -> None:
    frames = _frames(heading_deg=0.0)
    lat = np.array([f.lat for f in frames])
    lon = np.array([f.lon for f in frames])
    moving = np.ones(len(frames), dtype=bool)
    moving[10:20] = False
    h = path_heading(lat, lon, 30, CameraConfig(), moving=moving)
    assert np.all(np.isfinite(h))
    assert np.all(np.abs(angle_diff_deg(0.0, h)) < 1.0)


def test_path_heading_stationary_track_is_zero() -> None:
    n = 40
    h = path_heading(np.full(n, 47.0), np.full(n, 8.0), 30, CameraConfig())
    assert np.all(h == 0.0)


def test_enforce_clearance_never_lowers_and_clears_ground(hill_sampler) -> None:
    n = 200
    lat = np.full(n, 47.375)
    lon = np.linspace(8.40, 8.51, n)
    cam_h = np.full(n, 520.0)
    out = enforce_clearance(lat, lon, cam_h, hill_sampler, 60.0, 30, stride=1)
    assert np.all(out >= cam_h - 1e-9)
    ground = hill_sampler(lat, lon)
    assert np.all(out >= ground + 60.0 - 1e-6)


def test_enforce_clearance_strided_sampling_stays_close_to_exact(hill_sampler) -> None:
    # Interpolating the surface between stride samples can undershoot by about a metre on a peak.
    n = 200
    lat = np.full(n, 47.375)
    lon = np.linspace(8.40, 8.51, n)
    out = enforce_clearance(lat, lon, np.full(n, 520.0), hill_sampler, 60.0, 30, stride=5)
    ground = hill_sampler(lat, lon)
    assert np.all(out >= ground + 60.0 - 1.5)


def test_enforce_clearance_rejects_negative_clearance(flat_sampler) -> None:
    with pytest.raises(ValueError):
        enforce_clearance(np.zeros(3), np.zeros(3), np.zeros(3), flat_sampler, -1.0, 30)


def test_plan_camera_flat_terrain_poses(flat_sampler) -> None:
    frames = _frames()
    cfg = CameraConfig(mode="chase", avoid_occlusion=False)
    poses = plan_camera(frames, cfg, flat_sampler, 1920, 1080)
    assert len(poses) == len(frames)
    values = np.array([[p.lat, p.lon, p.height_m, p.heading_deg, p.pitch_deg] for p in poses])
    assert np.all(np.isfinite(values))
    assert np.all(values[:, 2] >= 500.0 + cfg.min_clearance_m - 1e-6)
    path = path_heading(np.array([f.lat for f in frames]), np.array([f.lon for f in frames]), 30, cfg)
    assert np.all(np.abs(angle_diff_deg(path, values[:, 3])) < 5.0)
    assert all(p.shot == "chase" for p in poses)
    assert all(p.fov_deg == cfg.fov_deg for p in poses)
    assert all(-90.0 < p.pitch_deg <= 0.0 for p in poses)


def test_plan_camera_clears_hill(hill_sampler) -> None:
    frames = _frames()
    cfg = CameraConfig(mode="chase", avoid_occlusion=False)
    poses = plan_camera(frames, cfg, hill_sampler, 1920, 1080)
    for pose in poses:
        ground = float(hill_sampler(np.array([pose.lat]), np.array([pose.lon]))[0])
        assert pose.height_m - ground >= cfg.min_clearance_m - 0.5


def test_plan_camera_two_shots_transition_is_smooth(flat_sampler) -> None:
    frames = _frames()
    cfg = CameraConfig(avoid_occlusion=False, transition_s=2.0)
    shots = [Shot(ShotType.CHASE, 0, 45), Shot(ShotType.SIDE, 45, 90)]
    poses = plan_camera(frames, cfg, flat_sampler, 1920, 1080, shots=shots)
    assert poses[0].shot == "chase"
    assert poses[-1].shot == "side"
    headings = np.array([p.heading_deg for p in poses])
    per_frame = np.abs(angle_diff_deg(headings[:-1], headings[1:]))
    assert np.max(per_frame) < 10.0


def test_plan_camera_is_deterministic(hill_sampler) -> None:
    frames = _frames()
    cfg = CameraConfig(avoid_occlusion=False)
    a = plan_camera(frames, cfg, hill_sampler, 1920, 1080)
    b = plan_camera(frames, cfg, hill_sampler, 1920, 1080)
    assert a == b


@pytest.mark.parametrize(
    "shots",
    [
        [Shot(ShotType.CHASE, 0, 40), Shot(ShotType.SIDE, 50, 90)],  # gap
        [Shot(ShotType.CHASE, 0, 50), Shot(ShotType.SIDE, 40, 90)],  # overlap
        [Shot(ShotType.CHASE, 0, 40)],  # does not reach the end
        [Shot(ShotType.CHASE, 1, 90)],  # does not start at 0
        [],  # empty
    ],
)
def test_plan_camera_rejects_invalid_shot_coverage(flat_sampler, shots) -> None:
    frames = _frames()
    with pytest.raises(ValueError):
        plan_camera(frames, CameraConfig(avoid_occlusion=False), flat_sampler, 1920, 1080, shots=shots)


def test_plan_camera_aims_at_given_target_heights(flat_sampler) -> None:
    frames = _frames()
    cfg = CameraConfig(mode="chase", avoid_occlusion=False)
    on_ground = plan_camera(frames, cfg, flat_sampler, 1920, 1080)
    flying = plan_camera(frames, cfg, flat_sampler, 1920, 1080, target_heights=np.full(len(frames), 1500.0))
    lift = np.array([a.height_m - g.height_m for a, g in zip(flying, on_ground, strict=True)])
    np.testing.assert_allclose(lift, 1500.0 - (500.0 + 2.0), atol=1e-6)  # surface 500 m + 2 m before
    np.testing.assert_allclose([p.pitch_deg for p in flying], [p.pitch_deg for p in on_ground], atol=1e-3)


def test_plan_camera_rejects_target_heights_of_another_length(flat_sampler) -> None:
    with pytest.raises(ValueError, match="target_heights"):
        plan_camera(_frames(), CameraConfig(mode="chase"), flat_sampler, 1920, 1080, target_heights=np.zeros(3))
