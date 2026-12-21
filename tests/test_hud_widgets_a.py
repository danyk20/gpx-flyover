"""Tests for WP-10: stats tiles, title and photo card HUD widgets."""

from __future__ import annotations

import dataclasses
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from conftest import REPO_ROOT, TRACK_START, make_frames, make_metrics, make_track
from PIL import Image

from gpxflyover.config import HudConfig
from gpxflyover.hud.base import Box, HudContext
from gpxflyover.hud.theme import make_theme
from gpxflyover.hud.widgets.photo_card import PhotoCardWidget
from gpxflyover.hud.widgets.stats import StatsWidget
from gpxflyover.hud.widgets.title import TitleWidget
from gpxflyover.models import FrameState, Photo

W, H = 1920, 1080
STATS_BOX = Box(x=60, y=640, w=760, h=380)
TITLE_BOX = Box(x=60, y=40, w=1000, h=140)
PHOTO_BOX = Box(x=1000, y=200, w=860, h=700)


def make_ctx(track=None, **overrides) -> HudContext:
    track = track if track is not None else make_track()
    metrics = make_metrics(track)
    fields = {
        "width": W,
        "height": H,
        "track": track,
        "metrics": metrics,
        "theme": make_theme(HudConfig(), W, H),
        "units": "metric",
        "speed_mode": "pace",
        "cadence_multiplier": 2.0,
        "hr_max": 190.0,
        "title": None,
        "subtitle": None,
        "tz": None,
        "photos": [],
        "stats": list(HudConfig().stats),
    }
    fields.update(overrides)
    return HudContext(**fields)


def blank_canvas() -> Image.Image:
    return Image.new("RGBA", (W, H), (0, 0, 0, 0))


def assert_box_only(canvas: Image.Image, box: Box) -> None:
    """Some alpha inside the box, none outside it."""
    alpha = np.asarray(canvas)[:, :, 3]
    inside = alpha[box.y : box.y + box.h, box.x : box.x + box.w]
    assert np.any(inside > 0), "nothing drawn inside the box"
    outside = alpha.copy()
    outside[box.y : box.y + box.h, box.x : box.x + box.w] = 0
    assert not np.any(outside), "pixels drawn outside the box"


def frame_at(ctx: HudContext, index: int = 40) -> FrameState:
    return make_frames(ctx.track, ctx.metrics, n_frames=90)[index]


# ---------------------------------------------------------------- stats


def test_stats_draws_inside_box_only() -> None:
    ctx = make_ctx()
    widget = StatsWidget(STATS_BOX)
    widget.prepare(ctx)
    canvas = blank_canvas()
    widget.draw(canvas, frame_at(ctx))
    assert_box_only(canvas, STATS_BOX)


def test_stats_hr_key_needs_sensor() -> None:
    no_hr = StatsWidget(STATS_BOX)
    no_hr.prepare(make_ctx(make_track(hr=False)))
    assert "hr" not in no_hr.keys

    with_hr = StatsWidget(STATS_BOX)
    with_hr.prepare(make_ctx(make_track(hr=True)))
    assert "hr" in with_hr.keys


def test_stats_pace_and_speed_make_one_tile() -> None:
    widget = StatsWidget(STATS_BOX)
    widget.prepare(make_ctx(stats=["pace", "speed"]))
    assert len(widget.keys) == 1
    assert widget.keys == ["pace"]  # speed_mode "pace" renders the speed tile as pace


def test_stats_speed_mode_selects_rendering() -> None:
    widget = StatsWidget(STATS_BOX)
    widget.prepare(make_ctx(stats=["pace"], speed_mode="speed"))
    assert widget.keys == ["speed"]


def test_stats_max_keys_limits_tiles() -> None:
    track = make_track(hr=True)
    track.sensors["cad"] = np.full(len(track), 80.0)
    ctx = make_ctx(track, stats=list(HudConfig().stats))
    full = StatsWidget(STATS_BOX)
    full.prepare(ctx)
    assert len(full.keys) == 8

    limited = StatsWidget(STATS_BOX, {"max_keys": 4})
    limited.prepare(ctx)
    assert len(limited.keys) == 4
    assert limited.keys == full.keys[:4]


def test_stats_hides_elevation_without_elevation_data() -> None:
    track = make_track()
    ctx = make_ctx(track)
    ctx.metrics.ele_m[:] = np.nan
    widget = StatsWidget(STATS_BOX)
    widget.prepare(ctx)
    assert not {"altitude", "gain", "grade", "vspeed"} & set(widget.keys)


def test_stats_speed_hidden_without_time() -> None:
    track = make_track()
    track.has_time = False
    widget = StatsWidget(STATS_BOX)
    widget.prepare(make_ctx(track, stats=["pace", "distance"]))
    assert widget.keys == ["distance"]


def test_stats_unknown_key_raises() -> None:
    widget = StatsWidget(STATS_BOX)
    with pytest.raises(ValueError, match="unknown stats key"):
        widget.prepare(make_ctx(stats=["distance", "bogus"]))


def test_stats_bad_columns_raises() -> None:
    widget = StatsWidget(STATS_BOX, {"columns": 0})
    with pytest.raises(ValueError, match="columns"):
        widget.prepare(make_ctx())


def test_stats_draw_time_under_budget() -> None:
    track = make_track(hr=True)
    track.sensors["cad"] = np.full(len(track), 80.0)
    ctx = make_ctx(track)
    frames = make_frames(track, ctx.metrics, n_frames=50)
    widget = StatsWidget(STATS_BOX)
    widget.prepare(ctx)
    canvas = blank_canvas()
    start = time.perf_counter()
    for state in frames:
        widget.draw(canvas, state)
    mean_ms = (time.perf_counter() - start) * 1000.0 / len(frames)
    assert mean_ms < 15.0, f"stats draw took {mean_ms:.1f} ms per frame"


# ---------------------------------------------------------------- title


def test_title_draws_inside_box_only() -> None:
    ctx = make_ctx(title="Morning run", subtitle="Along the lake")
    widget = TitleWidget(TITLE_BOX)
    widget.prepare(ctx)
    canvas = blank_canvas()
    widget.draw(canvas, frame_at(ctx))
    assert_box_only(canvas, TITLE_BOX)


def test_title_long_text_stays_inside_box() -> None:
    long_title = "A very long activity name that keeps going " * 5
    assert len(long_title) >= 200
    ctx = make_ctx(title=long_title)
    widget = TitleWidget(TITLE_BOX)
    widget.prepare(ctx)
    canvas = blank_canvas()
    widget.draw(canvas, frame_at(ctx))
    assert_box_only(canvas, TITLE_BOX)


def test_title_subtitle_from_start_time_fits_box() -> None:
    ctx = make_ctx(track=make_track(), tz=None)
    assert ctx.track.start_time == TRACK_START
    widget = TitleWidget(TITLE_BOX)
    widget.prepare(ctx)
    canvas = blank_canvas()
    widget.draw(canvas, frame_at(ctx))
    assert_box_only(canvas, TITLE_BOX)


def test_title_falls_back_to_track_name_then_activity() -> None:
    track = make_track()
    track.name = None
    widget = TitleWidget(TITLE_BOX)
    widget.prepare(make_ctx(track, title=None))
    assert widget._layer.getbbox() is not None
    no_start = make_track()
    no_start.name = None
    no_start.start_time = None
    widget.prepare(make_ctx(no_start, title=None, subtitle=None))
    assert widget._layer.getbbox() is not None


# ---------------------------------------------------------------- photo


@pytest.fixture
def red_photo(tmp_path: Path) -> Photo:
    path = tmp_path / "red.jpg"
    Image.new("RGB", (400, 200), (220, 30, 30)).save(path, "JPEG")
    return Photo(
        path=path,
        taken_utc=datetime(2026, 6, 1, 8, 30, tzinfo=TRACK_START.tzinfo),
        lat=None,
        lon=None,
        track_time_s=30.0,
        point_index=30,
        match="time",
        width=400,
        height=200,
    )


def _photo_state(ctx: HudContext, alpha: float) -> FrameState:
    state = frame_at(ctx)
    return dataclasses.replace(state, active_photo=0, photo_alpha=alpha)


def test_photo_draws_reddish_pixels_inside_box(red_photo: Photo) -> None:
    ctx = make_ctx(photos=[red_photo])
    widget = PhotoCardWidget(PHOTO_BOX)
    widget.prepare(ctx)
    canvas = blank_canvas()
    widget.draw(canvas, _photo_state(ctx, 1.0))
    assert_box_only(canvas, PHOTO_BOX)
    arr = np.asarray(canvas).astype(int)
    opaque = arr[:, :, 3] > 200
    reddish = opaque & (arr[:, :, 0] > 150) & (arr[:, :, 1] < 100) & (arr[:, :, 2] < 100)
    assert reddish.sum() > 1000


def test_photo_alpha_zero_draws_nothing(red_photo: Photo) -> None:
    ctx = make_ctx(photos=[red_photo])
    widget = PhotoCardWidget(PHOTO_BOX)
    widget.prepare(ctx)
    canvas = blank_canvas()
    widget.draw(canvas, _photo_state(ctx, 0.0))
    assert np.asarray(canvas)[:, :, 3].max() == 0


def test_photo_no_active_photo_draws_nothing(red_photo: Photo) -> None:
    ctx = make_ctx(photos=[red_photo])
    widget = PhotoCardWidget(PHOTO_BOX)
    widget.prepare(ctx)
    canvas = blank_canvas()
    state = dataclasses.replace(frame_at(ctx), active_photo=None, photo_alpha=1.0)
    widget.draw(canvas, state)
    assert np.asarray(canvas)[:, :, 3].max() == 0


def test_photo_partial_alpha_is_weaker(red_photo: Photo) -> None:
    ctx = make_ctx(photos=[red_photo])
    widget = PhotoCardWidget(PHOTO_BOX)
    widget.prepare(ctx)
    full = blank_canvas()
    widget.draw(full, _photo_state(ctx, 1.0))
    half = blank_canvas()
    widget.draw(half, _photo_state(ctx, 0.5))
    assert np.asarray(half)[:, :, 3].max() < np.asarray(full)[:, :, 3].max()
    assert_box_only(half, PHOTO_BOX)


def test_photo_missing_file_does_not_raise(tmp_path: Path, red_photo: Photo) -> None:
    missing = dataclasses.replace(red_photo, path=tmp_path / "does-not-exist.jpg")
    ctx = make_ctx(photos=[missing])
    widget = PhotoCardWidget(PHOTO_BOX)
    widget.prepare(ctx)
    canvas = blank_canvas()
    widget.draw(canvas, _photo_state(ctx, 1.0))
    assert np.asarray(canvas)[:, :, 3].max() == 0


def test_photo_missing_file_is_skipped_but_keeps_indexes(tmp_path: Path, red_photo: Photo) -> None:
    missing = dataclasses.replace(red_photo, path=tmp_path / "gone.jpg")
    ctx = make_ctx(photos=[missing, red_photo])
    widget = PhotoCardWidget(PHOTO_BOX)
    widget.prepare(ctx)
    assert widget._cards[0] is None
    assert widget._cards[1] is not None
    canvas = blank_canvas()
    state = dataclasses.replace(frame_at(ctx), active_photo=1, photo_alpha=1.0)
    widget.draw(canvas, state)
    assert_box_only(canvas, PHOTO_BOX)


# ---------------------------------------------------------------- review image


def test_save_review_image(red_photo: Photo) -> None:
    """Writes tests/output/hud_widgets_a.png (git-ignored) for the G2 visual review."""
    track = make_track(hr=True)
    track.sensors["cad"] = np.full(len(track), 80.0)
    ctx = make_ctx(track, title="Morning run", subtitle=None, photos=[red_photo])
    stats = StatsWidget(Box(x=60, y=640, w=760, h=380))
    title = TitleWidget(Box(x=60, y=40, w=1000, h=140))
    photo = PhotoCardWidget(Box(x=1000, y=200, w=860, h=700))
    for widget in (stats, title, photo):
        widget.prepare(ctx)
    state = dataclasses.replace(frame_at(ctx), active_photo=0, photo_alpha=1.0)
    canvas = Image.new("RGBA", (W, H), (128, 128, 128, 255))
    for widget in (title, stats, photo):
        widget.draw(canvas, state)
    out_dir = REPO_ROOT / "tests" / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "hud_widgets_a.png"
    canvas.convert("RGB").save(out_path)
    assert out_path.stat().st_size > 0
