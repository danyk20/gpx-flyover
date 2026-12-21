"""Tests for the HUD widgets B (WP-11): elevation profile and mini-map."""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from conftest import REPO_ROOT, make_frames, make_metrics, make_track
from PIL import Image

from gpxflyover.config import HudConfig
from gpxflyover.hud.base import Box, HudContext
from gpxflyover.hud.theme import make_theme
from gpxflyover.hud.widgets.elevation import ElevationProfileWidget
from gpxflyover.hud.widgets.minimap import MinimapWidget
from gpxflyover.models import FrameState, Metrics, Photo, Track

VIDEO_W = 1920
VIDEO_H = 1080
ELEVATION_BOX = Box(x=60, y=800, w=700, h=220)
MINIMAP_BOX = Box(x=1500, y=60, w=340, h=340)
ACCENT = (255, 107, 53)


def _ctx(track: Track, metrics: Metrics, photos: list[Photo] | None = None) -> HudContext:
    return HudContext(
        width=VIDEO_W,
        height=VIDEO_H,
        track=track,
        metrics=metrics,
        theme=make_theme(HudConfig(), VIDEO_W, VIDEO_H),
        units="metric",
        speed_mode="pace",
        cadence_multiplier=2.0,
        hr_max=190.0,
        title=None,
        subtitle=None,
        tz=None,
        photos=photos or [],
        stats=[],
    )


def _blank() -> Image.Image:
    return Image.new("RGBA", (VIDEO_W, VIDEO_H), (0, 0, 0, 0))


def _alpha(canvas: Image.Image) -> np.ndarray:
    return np.asarray(canvas)[:, :, 3]


def _outside_box_alpha(canvas: Image.Image, box: Box) -> int:
    alpha = _alpha(canvas).copy()
    alpha[box.y : box.y + box.h, box.x : box.x + box.w] = 0
    return int(np.count_nonzero(alpha))


def _state_at(frames: list[FrameState], progress: float) -> FrameState:
    return frames[int(round(progress * (len(frames) - 1)))]


def _accent_count(canvas: Image.Image, box: Box) -> int:
    arr = np.asarray(canvas.crop((box.x, box.y, box.x + box.w, box.y + box.h)), dtype=np.int32)
    near = np.all(np.abs(arr[:, :, :3] - np.array(ACCENT)) <= 3, axis=2) & (arr[:, :, 3] > 0)
    return int(np.count_nonzero(near))


def _exact_accent_bbox(canvas: Image.Image, box: Box) -> tuple[int, int, int, int]:
    """Bounding box (x0, y0, x1, y1), box-local, of opaque accent-coloured pixels."""
    arr = np.asarray(canvas.crop((box.x, box.y, box.x + box.w, box.y + box.h)), dtype=np.int32)
    # Tolerance: LANCZOS downscaling overshoots by a few levels at the edges of supersampled strokes.
    mask = np.all(np.abs(arr[:, :, :3] - np.array(ACCENT)) <= 12, axis=2) & (arr[:, :, 3] >= 240)
    ys, xs = np.nonzero(mask)
    assert xs.size > 0, "no accent pixels drawn"
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


# ---------------------------------------------------------------- both widgets
@pytest.mark.parametrize(
    ("factory", "box"),
    [(ElevationProfileWidget, ELEVATION_BOX), (MinimapWidget, MINIMAP_BOX)],
)
def test_widget_draws_inside_box_only(factory: type, box: Box) -> None:
    track = make_track(n=301)
    metrics = make_metrics(track)
    frames = make_frames(track, metrics, n_frames=31)
    widget = factory(box)
    widget.prepare(_ctx(track, metrics))
    canvas = _blank()
    widget.draw(canvas, _state_at(frames, 0.5))
    assert np.count_nonzero(_alpha(canvas)[box.y : box.y + box.h, box.x : box.x + box.w]) > 0
    assert _outside_box_alpha(canvas, box) == 0


# ---------------------------------------------------------------- elevation
def test_elevation_accent_area_grows_with_progress() -> None:
    track = make_track(n=601)
    metrics = make_metrics(track)
    frames = make_frames(track, metrics, n_frames=101)
    widget = ElevationProfileWidget(ELEVATION_BOX)
    widget.prepare(_ctx(track, metrics))
    assert widget.enabled

    counts = {}
    for progress in (0.1, 0.9):
        canvas = _blank()
        widget.draw(canvas, _state_at(frames, progress))
        counts[progress] = _accent_count(canvas, ELEVATION_BOX)
    assert counts[0.1] > 0
    assert counts[0.9] > 2 * counts[0.1]


def test_elevation_without_elevation_draws_nothing() -> None:
    track = make_track(n=301)
    track.ele[:] = np.nan
    metrics = make_metrics(track)
    frames = make_frames(track, metrics, n_frames=31)
    widget = ElevationProfileWidget(ELEVATION_BOX)
    widget.prepare(_ctx(track, metrics))
    assert not widget.enabled
    canvas = _blank()
    widget.draw(canvas, _state_at(frames, 0.5))
    assert np.count_nonzero(_alpha(canvas)) == 0


def test_elevation_flat_track_uses_minimum_range() -> None:
    track = make_track(n=301, climb_per_m=0.0)
    metrics = make_metrics(track)
    widget = ElevationProfileWidget(ELEVATION_BOX)
    widget.prepare(_ctx(track, metrics))
    assert widget.enabled
    assert widget._emax - widget._emin == pytest.approx(10.0)


def test_elevation_mean_draw_time_under_10_ms() -> None:
    track = make_track(n=601)
    metrics = make_metrics(track)
    frames = make_frames(track, metrics, n_frames=50)
    widget = ElevationProfileWidget(ELEVATION_BOX)
    widget.prepare(_ctx(track, metrics))
    canvas = _blank()
    start = time.perf_counter()
    for state in frames:
        widget.draw(canvas, state)
    per_frame_ms = (time.perf_counter() - start) * 1000.0 / len(frames)
    assert per_frame_ms < 10.0, f"{per_frame_ms:.2f} ms per frame"


# ---------------------------------------------------------------- mini-map
def test_minimap_north_track_is_taller_than_wide() -> None:
    track = make_track(n=601, heading_deg=0.0)
    metrics = make_metrics(track)
    frames = make_frames(track, metrics, n_frames=101)
    widget = MinimapWidget(MINIMAP_BOX)
    widget.prepare(_ctx(track, metrics))
    canvas = _blank()
    widget.draw(canvas, _state_at(frames, 1.0))
    x0, y0, x1, y1 = _exact_accent_bbox(canvas, MINIMAP_BOX)
    assert (y1 - y0) > 2 * (x1 - x0)


def test_minimap_end_marker_at_projected_end_point() -> None:
    track = make_track(n=601, heading_deg=0.0)
    metrics = make_metrics(track)
    frames = make_frames(track, metrics, n_frames=101)
    widget = MinimapWidget(MINIMAP_BOX)
    widget.prepare(_ctx(track, metrics))
    last = frames[-1]
    canvas = _blank()
    widget.draw(canvas, last)
    expected_x, expected_y = widget._project(last.lat, last.lon)
    # The route ends at the marker, which is the topmost fully opaque accent region (route runs due north).
    x0, y0, x1, _ = _exact_accent_bbox(canvas, MINIMAP_BOX)
    dot_centre_x = (x0 + x1) / 2.0
    dot_radius = 5  # px at scale 1.0 (theme.px(5) with scale 1.0 at 1080 px)
    dot_centre_y = y0 + dot_radius
    assert abs(dot_centre_x - expected_x) <= 3.0
    assert abs(dot_centre_y - expected_y) <= 3.0


def test_minimap_mean_draw_time_under_10_ms() -> None:
    track = make_track(n=601)
    metrics = make_metrics(track)
    frames = make_frames(track, metrics, n_frames=50)
    widget = MinimapWidget(MINIMAP_BOX)
    widget.prepare(_ctx(track, metrics))
    canvas = _blank()
    start = time.perf_counter()
    for state in frames:
        widget.draw(canvas, state)
    per_frame_ms = (time.perf_counter() - start) * 1000.0 / len(frames)
    assert per_frame_ms < 10.0, f"{per_frame_ms:.2f} ms per frame"


def test_minimap_route_with_long_track_is_strided() -> None:
    track = make_track(n=8001, dt=0.5)
    metrics = make_metrics(track)
    widget = MinimapWidget(MINIMAP_BOX)
    widget.prepare(_ctx(track, metrics))
    idx = widget._stride_indices(len(track) - 1)
    assert len(idx) <= 3001
    assert idx[-1] == len(track) - 1


def test_minimap_photo_dots_are_drawn_on_base() -> None:
    track = make_track(n=301)
    metrics = make_metrics(track)
    photo = Photo(
        path=Path("p.jpg"),
        taken_utc=None,
        lat=None,
        lon=None,
        track_time_s=float(track.t[150]),
        point_index=150,
        match="time",
        width=4000,
        height=3000,
    )
    ctx = _ctx(track, metrics, [photo])
    with_photo = MinimapWidget(MINIMAP_BOX)
    with_photo.prepare(ctx)
    without = MinimapWidget(MINIMAP_BOX)
    without.prepare(replace(ctx, photos=[]))
    assert with_photo._base is not None and without._base is not None
    diff = np.asarray(with_photo._base).astype(int) - np.asarray(without._base).astype(int)
    assert np.count_nonzero(np.abs(diff)) > 0


# ---------------------------------------------------------------- review image
def test_review_image_both_widgets() -> None:
    track = make_track(n=601, heading_deg=20.0, climb_per_m=0.12)
    metrics = make_metrics(track)
    frames = make_frames(track, metrics, n_frames=101)
    ctx = _ctx(track, metrics)
    elevation = ElevationProfileWidget(ELEVATION_BOX)
    minimap = MinimapWidget(MINIMAP_BOX)
    elevation.prepare(ctx)
    minimap.prepare(ctx)
    background = Image.new("RGBA", (VIDEO_W, VIDEO_H), (128, 128, 128, 255))
    state = _state_at(frames, 0.6)
    elevation.draw(background, state)
    minimap.draw(background, state)
    out_dir = REPO_ROOT / "tests" / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "hud_widgets_b.png"
    background.convert("RGB").save(out_path)
    assert out_path.exists()
