"""Tests for gpxflyover.frames (WP-08): per-frame telemetry, NaN-aware interpolation, photo card alpha."""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pytest
from conftest import make_metrics, make_track

from gpxflyover.config import TimelineConfig, VideoConfig
from gpxflyover.frames import build_frame_states, interpolate_at
from gpxflyover.models import Hold, Phase, Timeline
from gpxflyover.timeline import build_timeline


def _timeline(track, holds=None, duration_s: float = 10.0):
    video = VideoConfig(duration_s=duration_s, fps=30)
    return build_timeline(track, make_metrics(track), video, TimelineConfig(), holds=holds)


def test_length_and_track_endpoints() -> None:
    track = make_track()
    metrics = make_metrics(track)
    tl = _timeline(track)
    states = build_frame_states(track, metrics, tl)
    assert len(states) == 300
    assert states[0].lat == pytest.approx(track.lat[0])
    assert states[0].lon == pytest.approx(track.lon[0])
    assert states[-1].lat == pytest.approx(track.lat[-1])
    assert states[-1].lon == pytest.approx(track.lon[-1])
    assert states[0].progress == pytest.approx(0.0)
    assert states[-1].progress == pytest.approx(1.0)
    assert [s.index for s in states] == list(range(300))
    assert all(isinstance(s.index, int) and isinstance(s.lat, float) for s in states)


def test_point_index_and_progress_are_monotone() -> None:
    track = make_track()
    states = build_frame_states(track, make_metrics(track), _timeline(track))
    point_index = np.array([s.point_index for s in states])
    progress = np.array([s.progress for s in states])
    assert np.all(np.diff(point_index) >= 0)
    assert np.all(np.diff(progress) >= 0)
    assert point_index[-1] == len(track) - 1


def test_utc_is_start_plus_track_time() -> None:
    track = make_track()
    states = build_frame_states(track, make_metrics(track), _timeline(track))
    assert states[0].utc == track.start_time
    assert states[150].utc == track.start_time + timedelta(seconds=states[150].track_time_s)


def test_utc_is_none_without_start_time() -> None:
    track = make_track()
    track.start_time = None
    track.has_time = False
    states = build_frame_states(track, make_metrics(track), _timeline(track))
    assert all(s.utc is None for s in states)


def test_sensors_are_interpolated() -> None:
    track = make_track(hr=True)  # hr = 120 + 0.1 * i, with i == t for dt=1
    states = build_frame_states(track, make_metrics(track), _timeline(track))
    for s in states:
        assert s.sensors["hr"] == pytest.approx(120.0 + 0.1 * s.track_time_s, abs=1e-9)


def test_interpolate_at_returns_nan_across_eleven_second_gap() -> None:
    t = np.arange(0.0, 31.0)
    values = t.copy()
    values[1:11] = np.nan  # valid at 0 and 11: an 11 s gap
    values[12:20] = np.nan  # valid at 11 and 20: 9 s gap
    values[21:29] = np.nan  # valid at 20 and 29: 9 s gap
    out = interpolate_at(t, values, np.array([5.0, 15.5, 24.5]), max_gap_s=10.0)
    assert np.isnan(out[0])
    assert out[1] == pytest.approx(15.5)
    assert out[2] == pytest.approx(24.5)


def test_interpolate_at_all_nan_and_exact_samples() -> None:
    t = np.arange(5.0)
    assert np.all(np.isnan(interpolate_at(t, np.full(5, np.nan), np.array([1.0, 2.0]))))
    values = np.array([1.0, np.nan, 3.0, 4.0, 5.0])
    out = interpolate_at(t, values, np.array([0.0, 2.0, 4.0]))
    np.testing.assert_allclose(out, [1.0, 3.0, 5.0])


def test_photo_hold_alpha_fades_in_and_out() -> None:
    track = make_track()
    hold = Hold(track_time_s=300.0, duration_s=2.0, reason="photo:0")
    tl = _timeline(track, holds=[hold])
    states = build_frame_states(track, make_metrics(track), tl, photo_display_s=3.5, fade_s=0.3)
    start = tl.hold_start_s[0]
    in_window = [s for s in states if s.active_photo == 0]
    assert in_window, "photo card window must exist"
    first, last = in_window[0], in_window[-1]
    assert first.video_time_s >= start and first.video_time_s - start < 1 / 30
    assert first.photo_alpha < 0.1
    nine_later = states[first.index + 9]
    assert nine_later.photo_alpha == pytest.approx(1.0)
    middle = states[(first.index + last.index) // 2]
    assert middle.photo_alpha == pytest.approx(1.0)
    assert last.photo_alpha < 0.1
    assert last.video_time_s < start + 3.5
    # inside the window the card is visible, outside it is not
    before = states[first.index - 1]
    after = states[last.index + 1]
    assert before.active_photo is None and before.photo_alpha == 0.0
    assert after.active_photo is None and after.photo_alpha == 0.0


def test_overlapping_photo_windows_most_recent_wins() -> None:
    track = make_track()
    holds = [
        Hold(track_time_s=300.0, duration_s=2.0, reason="photo:0"),
        Hold(track_time_s=301.0, duration_s=2.0, reason="photo:1"),
    ]
    tl = _timeline(track, holds=holds)
    states = build_frame_states(track, make_metrics(track), tl, photo_display_s=3.5, fade_s=0.3)
    start0 = tl.hold_start_s[0]
    early = states[int(np.ceil((start0 + 0.5) * 30))]
    late = states[int(np.ceil((start0 + 2.6) * 30))]
    assert early.active_photo == 0
    assert late.active_photo == 1


def test_heading_interpolation_across_north_wraps() -> None:
    track = make_track()
    metrics = make_metrics(track)
    metrics.heading_deg = np.where(np.arange(len(track)) < 300, 359.0, 1.0)
    tl = Timeline(
        fps=30,
        n_frames=3,
        video_time_s=np.arange(3) / 30.0,
        track_time_s=np.array([299.0, 299.5, 300.0]),
        phase=[Phase.MAIN] * 3,
        holds=[],
        hold_start_s=np.zeros(0),
    )
    states = build_frame_states(track, metrics, tl)
    for s in states:
        assert 0.0 <= s.heading_deg < 360.0
        angular_distance_to_north = min(s.heading_deg, 360.0 - s.heading_deg)
        assert angular_distance_to_north < 1.5
    assert states[1].heading_deg == pytest.approx(0.0, abs=0.5) or states[1].heading_deg == pytest.approx(
        360.0, abs=0.5
    )
