"""Tests for camera/director.py (WP-15)."""

from __future__ import annotations

import numpy as np
import pytest

from gpxflyover.camera.director import SHOT_WEIGHTS, curvature_deg_per_s, make_shot_list
from gpxflyover.config import CameraConfig
from gpxflyover.models import Shot, ShotType

FPS = 30


def _check_valid(shots: list[Shot], n_frames: int) -> None:
    assert shots, "shot list must not be empty"
    assert shots[0].start_frame == 0
    assert shots[-1].end_frame == n_frames
    for prev, cur in zip(shots, shots[1:], strict=False):
        assert cur.start_frame == prev.end_frame, "shots must be contiguous"
    for shot in shots:
        assert shot.end_frame - shot.start_frame >= 1, "no zero-length shots"


def _sixty_second_heading(seed_turn: float = 0.0) -> np.ndarray:
    frames = np.arange(60 * FPS)
    return np.mod(seed_turn * frames, 360.0)


def test_sixty_second_video_structure() -> None:
    cfg = CameraConfig()
    shots = make_shot_list(1800, FPS, cfg, _sixty_second_heading(0.3), [])
    _check_valid(shots, 1800)
    assert shots[0].type is ShotType.OVERVIEW
    assert shots[0].end_frame - shots[0].start_frame == 120
    assert shots[-1].type is ShotType.OVERVIEW
    assert shots[-1].end_frame - shots[-1].start_frame == 90
    middle = shots[1:-1]
    for prev, cur in zip(middle, middle[1:], strict=False):
        assert prev.type is not cur.type, "two consecutive unforced shots share a type"
    for shot in middle:
        seconds = (shot.end_frame - shot.start_frame) / FPS
        assert cfg.shot_min_s - 1e-9 <= seconds <= 2 * cfg.shot_max_s + 1e-9


def test_same_seed_gives_identical_list() -> None:
    heading = _sixty_second_heading(0.5)
    a = make_shot_list(1800, FPS, CameraConfig(seed=7), heading, [(900, 960)])
    b = make_shot_list(1800, FPS, CameraConfig(seed=7), heading, [(900, 960)])
    assert a == b


def test_different_seed_gives_different_list() -> None:
    heading = _sixty_second_heading(0.5)
    a = make_shot_list(1800, FPS, CameraConfig(seed=7), heading, [])
    b = make_shot_list(1800, FPS, CameraConfig(seed=8), heading, [])
    assert a != b


def test_hold_range_is_covered_by_orbit() -> None:
    shots = make_shot_list(1800, FPS, CameraConfig(), np.zeros(1800), [(900, 960)])
    _check_valid(shots, 1800)
    covering = [s for s in shots if s.type is ShotType.ORBIT and s.start_frame <= 900 and s.end_frame >= 960]
    assert len(covering) == 1


def test_straight_routes_have_more_side_and_front_shots() -> None:
    twisty_heading = _sixty_second_heading(1.0)  # 30 deg/s steady turn
    straight_heading = np.zeros(60 * FPS)
    twisty_share = []
    straight_share = []
    for seed in range(50):
        cfg = CameraConfig(seed=seed)
        for heading, bucket in ((twisty_heading, twisty_share), (straight_heading, straight_share)):
            shots = make_shot_list(1800, FPS, cfg, heading, [])
            unforced = shots[1:-1]
            side_front = sum(s.type in (ShotType.SIDE, ShotType.FRONT) for s in unforced)
            bucket.append(side_front / len(unforced))
    assert np.mean(straight_share) > np.mean(twisty_share)


@pytest.mark.parametrize("seconds", [5, 12])
def test_short_videos_are_valid(seconds: int) -> None:
    n = seconds * FPS
    shots = make_shot_list(n, FPS, CameraConfig(), np.zeros(n), [])
    _check_valid(shots, n)
    if seconds < 8:
        assert len(shots) == 1
        assert shots[0].type is ShotType.CHASE
    else:
        assert shots[0].type is ShotType.OVERVIEW


def test_curvature_of_constant_heading_is_zero() -> None:
    curv = curvature_deg_per_s(np.full(300, 123.0), FPS)
    assert np.allclose(curv, 0.0, atol=1e-9)


def test_curvature_of_two_degrees_per_frame_is_sixty_deg_per_s() -> None:
    heading = np.mod(2.0 * np.arange(300, dtype=np.float64), 360.0)
    curv = curvature_deg_per_s(heading, FPS)
    assert curv[150] == pytest.approx(60.0, abs=1.0)


def test_shot_weights_cover_all_types() -> None:
    assert set(SHOT_WEIGHTS) == set(ShotType)
    assert sum(SHOT_WEIGHTS.values()) == pytest.approx(1.0)
