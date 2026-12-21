"""Tests for gpxflyover.timeline (WP-08): frame-to-track-time mapping, pacing, holds."""

from __future__ import annotations

import numpy as np
import pytest
from conftest import make_metrics, make_track

from gpxflyover.config import TimelineConfig, VideoConfig
from gpxflyover.models import Hold, Phase
from gpxflyover.timeline import build_timeline, effective_axis


def _video(duration_s: float = 10.0, fps: int = 30) -> VideoConfig:
    return VideoConfig(duration_s=duration_s, fps=fps)


def test_frame_count_and_video_time_grid() -> None:
    track = make_track()
    tl = build_timeline(track, make_metrics(track), _video(), TimelineConfig())
    assert tl.n_frames == 300
    assert tl.fps == 30
    np.testing.assert_allclose(tl.video_time_s, np.arange(300) / 30)
    assert tl.track_time_s[0] == 0.0
    assert tl.track_time_s[-1] == pytest.approx(track.t[-1])
    assert np.all(np.diff(tl.track_time_s) >= 0)
    assert len(tl.phase) == 300
    assert all(p is Phase.MAIN for p in tl.phase)


def test_time_pacing_is_linear_without_pauses() -> None:
    track = make_track()
    tl = build_timeline(track, make_metrics(track), _video(), TimelineConfig())
    expected = tl.video_time_s / tl.video_time_s[-1] * track.t[-1]
    assert np.max(np.abs(tl.track_time_s - expected)) < 0.01 * track.t[-1]


def test_compressed_pause_takes_pause_factor_of_real_share() -> None:
    track = make_track(pause=(200, 400))
    metrics = make_metrics(track)
    video = _video(duration_s=100.0)
    tl = build_timeline(track, metrics, video, TimelineConfig(compress_pauses=True))
    inside = (tl.track_time_s >= track.t[200]) & (tl.track_time_s <= track.t[400])
    stretch_video_s = np.count_nonzero(inside) / video.fps
    # Paused intervals are scaled by pause_factor (0.02): 200 s real -> 4 s of axis time.
    axis = effective_axis(track, metrics, TimelineConfig(compress_pauses=True))
    total_axis = axis[-1]
    expected_s = (4.0 / total_axis) * tl.video_time_s[-1]
    assert stretch_video_s == pytest.approx(expected_s, abs=2.0 / video.fps)
    # Frame time per track second in the pause is 2 % of the moving rate.
    moving_rate = tl.video_time_s[-1] / total_axis
    assert expected_s / 200.0 == pytest.approx(0.02 * moving_rate, rel=1e-6)


def test_uncompressed_pause_takes_full_real_share() -> None:
    track = make_track(pause=(200, 400))
    video = _video(duration_s=100.0)
    tl = build_timeline(track, make_metrics(track), video, TimelineConfig(compress_pauses=False))
    inside = (tl.track_time_s >= track.t[200]) & (tl.track_time_s <= track.t[400])
    stretch_video_s = np.count_nonzero(inside) / video.fps
    real_share_s = 200.0 / track.t[-1] * tl.video_time_s[-1]
    assert stretch_video_s == pytest.approx(real_share_s, abs=2.0 / video.fps)


def test_distance_pacing_is_linear_in_distance() -> None:
    track = make_track()
    metrics = make_metrics(track)
    tl = build_timeline(track, metrics, _video(), TimelineConfig(pacing="distance"))
    dist_at_frames = np.interp(tl.track_time_s, track.t, metrics.dist_m)
    expected = tl.video_time_s / tl.video_time_s[-1] * metrics.dist_m[-1]
    assert np.max(np.abs(dist_at_frames - expected)) < 0.01 * metrics.dist_m[-1]


def test_effective_axis_is_strictly_increasing_when_standing_still() -> None:
    track = make_track(pause=(10, 50))
    metrics = make_metrics(track)
    for cfg in (TimelineConfig(pacing="distance"), TimelineConfig(pacing="time")):
        axis = effective_axis(track, metrics, cfg)
        assert axis.shape == (len(track),)
        assert np.all(np.diff(axis) > 0)


def test_one_hold_freezes_track_time_for_its_duration() -> None:
    track = make_track()
    hold = Hold(track_time_s=300.0, duration_s=2.0, reason="photo:0")
    tl = build_timeline(track, make_metrics(track), _video(), TimelineConfig(), holds=[hold])
    hold_idx = np.flatnonzero(np.array([p is Phase.HOLD for p in tl.phase]))
    assert 59 <= hold_idx.size <= 61
    assert np.ptp(tl.track_time_s[hold_idx]) == pytest.approx(0.0)
    assert tl.hold_start_s[0] == pytest.approx(4.0, abs=0.05)
    assert tl.holds[0].track_time_s == pytest.approx(300.0)
    assert tl.track_time_s[-1] == pytest.approx(track.t[-1])
    assert np.all(np.diff(tl.track_time_s) >= 0)


def test_two_holds_at_same_track_time() -> None:
    track = make_track()
    holds = [
        Hold(track_time_s=300.0, duration_s=2.0, reason="photo:0"),
        Hold(track_time_s=300.0, duration_s=2.0, reason="photo:1"),
    ]
    tl = build_timeline(track, make_metrics(track), _video(), TimelineConfig(), holds=holds)
    hold_idx = np.flatnonzero(np.array([p is Phase.HOLD for p in tl.phase]))
    assert 119 <= hold_idx.size <= 121
    assert np.ptp(tl.track_time_s[hold_idx]) == pytest.approx(0.0)
    assert np.all(np.diff(tl.track_time_s) >= 0)


def test_hold_at_track_start_works() -> None:
    track = make_track()
    hold = Hold(track_time_s=0.0, duration_s=2.0, reason="photo:0")
    tl = build_timeline(track, make_metrics(track), _video(), TimelineConfig(), holds=[hold])
    assert tl.hold_start_s[0] == pytest.approx(0.0)
    hold_idx = np.flatnonzero(np.array([p is Phase.HOLD for p in tl.phase]))
    assert 59 <= hold_idx.size <= 61
    assert np.all(tl.track_time_s[hold_idx] == 0.0)
    assert tl.track_time_s[0] == 0.0
    assert tl.track_time_s[-1] == pytest.approx(track.t[-1])


def test_holds_leaving_less_than_one_second_of_movement_raise() -> None:
    track = make_track()
    hold = Hold(track_time_s=300.0, duration_s=9.5, reason="photo:0")
    with pytest.raises(ValueError, match="less than 1 s of movement"):
        build_timeline(track, make_metrics(track), _video(), TimelineConfig(), holds=[hold])


def test_hold_track_time_is_clipped_to_track_range() -> None:
    track = make_track()
    hold = Hold(track_time_s=1e6, duration_s=1.0, reason="photo:0")
    tl = build_timeline(track, make_metrics(track), _video(), TimelineConfig(), holds=[hold])
    assert tl.holds[0].track_time_s == pytest.approx(track.t[-1])
