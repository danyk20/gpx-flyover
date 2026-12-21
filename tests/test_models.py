"""Smoke tests for the shared data contracts in gpxflyover.models."""

from __future__ import annotations

from dataclasses import fields
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from conftest import make_track

from gpxflyover.models import (
    CameraPose,
    FrameRenderSpec,
    FrameState,
    Hold,
    Metrics,
    Phase,
    Photo,
    PlaceLabel,
    RawPoint,
    RawTrack,
    RenderStats,
    RigParams,
    SceneSpec,
    Shot,
    ShotType,
    Timeline,
    TrackSummary,
)


def test_phase_values() -> None:
    assert Phase("hold") is Phase.HOLD
    assert Phase.MAIN.value == "main"


def test_shot_type_values() -> None:
    assert ShotType("orbit") is ShotType.ORBIT


def test_raw_track_and_point() -> None:
    point = RawPoint(lat=46.0, lon=7.0, ele=None, time=None)
    assert point.segment == 0 and point.sensors == {}
    track = RawTrack(points=[point], name="x", source=Path("a.gpx"))
    assert len(track.points) == 1


def test_track_len_and_defaults() -> None:
    track = make_track(n=10)
    assert len(track) == 10
    assert track.t[0] == 0.0


def test_track_summary_optional_fields() -> None:
    summary = TrackSummary(
        distance_m=1.0,
        elapsed_s=1.0,
        moving_s=1.0,
        gain_m=0.0,
        loss_m=0.0,
        ele_min_m=float("nan"),
        ele_max_m=float("nan"),
        speed_avg_mps=1.0,
        speed_max_mps=1.0,
    )
    assert summary.hr_avg is None and summary.cad_avg is None


def test_metrics_and_label_and_photo_construct() -> None:
    arr = np.zeros(3)
    summary = TrackSummary(0, 0, 0, 0, 0, 0, 0, 0, 0)
    metrics = Metrics(
        dist_m=arr,
        speed_mps=arr,
        ele_m=arr,
        gain_m=arr,
        loss_m=arr,
        grade_pct=arr,
        vspeed_m_per_h=arr,
        heading_deg=arr,
        moving=np.zeros(3, dtype=bool),
        moving_time_s=arr,
        summary=summary,
    )
    assert metrics.summary is summary
    label = PlaceLabel(name="Peak", kind="peak", lat=46.0, lon=7.0, ele_m=3000.0, priority=1.0)
    assert label.kind == "peak"
    photo = Photo(
        path=Path("p.jpg"),
        taken_utc=datetime(2026, 6, 1, tzinfo=UTC),
        lat=None,
        lon=None,
        track_time_s=5.0,
        point_index=1,
        match="time",
        width=4,
        height=3,
    )
    assert photo.match == "time"


def test_timeline_hold_and_frame_state_construct() -> None:
    hold = Hold(track_time_s=10.0, duration_s=2.0, reason="photo:0")
    timeline = Timeline(
        fps=30,
        n_frames=2,
        video_time_s=np.array([0.0, 1 / 30]),
        track_time_s=np.array([0.0, 1.0]),
        phase=[Phase.MAIN, Phase.HOLD],
        holds=[hold],
        hold_start_s=np.array([0.5]),
    )
    assert len(timeline.holds) == 1
    state_fields = {f.name for f in fields(FrameState)}
    assert {"index", "track_time_s", "photo_alpha"} <= state_fields


def test_camera_and_render_types_construct() -> None:
    shot = Shot(type=ShotType.CHASE, start_frame=0, end_frame=10)
    assert shot.params == {}
    rig = RigParams(target_lat=46.0, target_lon=7.0, target_h=500.0, heading_deg=0.0, pitch_deg=-30.0, range_m=300.0)
    pose = CameraPose(lat=46.0, lon=7.0, height_m=800.0, heading_deg=0.0, pitch_deg=-30.0)
    assert pose.shot == "chase" and rig.range_m == 300.0
    spec = FrameRenderSpec(
        index=0,
        pose=pose,
        point_index=0,
        marker_lat=46.0,
        marker_lon=7.0,
        marker_height_m=500.0,
        utc=None,
    )
    assert spec.visible_photos == []
    stats = RenderStats(index=0, wall_ms=1.0, iterations=1, tiles_loaded=True)
    assert stats.tiles_loaded
    assert stats.camera_moved is False
    assert stats.complete
    assert not RenderStats(index=0, wall_ms=1.0, iterations=1, tiles_loaded=False).complete
    assert not RenderStats(index=0, wall_ms=1.0, iterations=1, tiles_loaded=True, camera_moved=True).complete
    scene = SceneSpec(
        lat=np.zeros(2),
        lon=np.zeros(2),
        height_m=np.zeros(2),
        segment=np.zeros(2, dtype=np.int32),
    )
    assert scene.labels == [] and scene.start_utc is None
