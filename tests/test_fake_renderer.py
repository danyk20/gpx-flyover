"""Tests for the fake renderer (WP-14): analytic heights, projection sanity, determinism and file formats."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from gpxflyover import geo
from gpxflyover.models import CameraPose, FrameRenderSpec, RenderStats, SceneSpec
from gpxflyover.render.base import Renderer
from gpxflyover.render.fake import FakeRenderer, default_height_fn

W = 640
H = 360
START_LAT = 47.0
START_LON = 11.0
N_VERTICES = 60
STEP_M = 20.0
ACCENT = np.array([255, 107, 53], dtype=np.uint8)


def _scene() -> SceneSpec:
    """Straight track heading north from the start point, 20 m between vertices."""
    lat, lon = geo.destination_point(START_LAT, START_LON, 0.0, np.arange(N_VERTICES) * STEP_M)
    lat = np.asarray(lat, dtype=np.float64)
    lon = np.asarray(lon, dtype=np.float64)
    height = default_height_fn(lat, lon) + 3.0
    return SceneSpec(lat=lat, lon=lon, height_m=height, segment=np.zeros(N_VERTICES, dtype=np.int32))


def _pose(heading_deg: float = 0.0, pitch_deg: float = -35.0) -> CameraPose:
    """500 m south of the track start and 400 m above it (renderer height frame)."""
    cam_lat, cam_lon = geo.destination_point(START_LAT, START_LON, 180.0, 500.0)
    start_height = float(default_height_fn(START_LAT, START_LON)) + 3.0
    return CameraPose(
        lat=float(cam_lat),
        lon=float(cam_lon),
        height_m=start_height + 400.0,
        heading_deg=heading_deg,
        pitch_deg=pitch_deg,
        fov_deg=60.0,
        shot="chase",
    )


def _spec(point_index: int, pose: CameraPose, index: int = 0) -> FrameRenderSpec:
    scene = _scene()
    return FrameRenderSpec(
        index=index,
        pose=pose,
        point_index=point_index,
        marker_lat=float(scene.lat[point_index]),
        marker_lon=float(scene.lon[point_index]),
        marker_height_m=float(scene.height_m[point_index]),
        utc=None,
    )


def _load(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"))


def _orange(img: np.ndarray) -> np.ndarray:
    return np.all(img == ACCENT, axis=-1)


@pytest.fixture
def renderer() -> FakeRenderer:
    fake = FakeRenderer(W, H)
    fake.open()
    fake.load_scene(_scene())
    yield fake
    fake.close()


def test_is_a_renderer() -> None:
    assert isinstance(FakeRenderer(W, H), Renderer)


def test_sample_heights_keeps_shape_and_matches_default_fn() -> None:
    lat = np.linspace(47.0, 47.1, 12).reshape(3, 4)
    lon = np.linspace(11.0, 11.2, 12).reshape(3, 4)
    fake = FakeRenderer(W, H)
    heights = fake.sample_heights(lat, lon)
    assert heights.shape == lat.shape
    assert heights.dtype == np.float64
    assert np.all(np.isfinite(heights))
    np.testing.assert_allclose(heights, default_height_fn(lat, lon))


def test_sample_heights_uses_custom_height_fn() -> None:
    fake = FakeRenderer(W, H, height_fn=lambda lat, lon: lat * 0.0 + 123.0)
    heights = fake.sample_heights(np.array([47.0, 47.5]), np.array([11.0, 11.5]))
    np.testing.assert_allclose(heights, [123.0, 123.0])


def test_marker_centroid_is_centred_and_size_is_right(renderer: FakeRenderer, tmp_path: Path) -> None:
    out = tmp_path / "marker.png"
    stats = renderer.render_frame(_spec(0, _pose()), out)
    assert isinstance(stats, RenderStats)
    assert stats.index == 0
    assert stats.tiles_loaded is True
    img = _load(out)
    assert img.shape == (H, W, 3)
    ys, xs = np.nonzero(_orange(img))
    assert xs.size > 0, "orange marker not found"
    centroid_x = xs.mean()
    assert 0.3 * W <= centroid_x <= 0.7 * W


def test_travelled_pixels_appear_after_point_10(renderer: FakeRenderer, tmp_path: Path) -> None:
    marker_only = tmp_path / "p0.png"
    travelled = tmp_path / "p11.png"
    renderer.render_frame(_spec(0, _pose()), marker_only)
    renderer.render_frame(_spec(11, _pose()), travelled)
    count_marker = int(_orange(_load(marker_only)).sum())
    count_travelled = int(_orange(_load(travelled)).sum())
    assert count_marker > 0
    assert count_travelled > count_marker + 50


def test_pose_looking_away_renders_without_orange(renderer: FakeRenderer, tmp_path: Path) -> None:
    out = tmp_path / "away.png"
    renderer.render_frame(_spec(30, _pose(heading_deg=180.0)), out)
    img = _load(out)
    assert img.shape == (H, W, 3)
    assert not _orange(img).any()


def test_same_inputs_give_identical_bytes(renderer: FakeRenderer, tmp_path: Path) -> None:
    pose = _pose()
    for suffix in (".jpg", ".png"):
        first = tmp_path / f"first{suffix}"
        second = tmp_path / f"second{suffix}"
        renderer.render_frame(_spec(20, pose), first)
        renderer.render_frame(_spec(20, pose), second)
        assert first.read_bytes() == second.read_bytes()


def test_jpg_and_png_are_written_in_their_format(renderer: FakeRenderer, tmp_path: Path) -> None:
    jpg = tmp_path / "frame.jpg"
    png = tmp_path / "frame.png"
    renderer.render_frame(_spec(5, _pose()), jpg)
    renderer.render_frame(_spec(5, _pose()), png)
    assert Image.open(jpg).format == "JPEG"
    assert Image.open(png).format == "PNG"
    assert Image.open(jpg).size == (W, H)
    assert Image.open(png).size == (W, H)
    assert not list(tmp_path.glob("*.tmp"))


def test_rejects_unsupported_suffix(renderer: FakeRenderer, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"\.jpg or \.png"):
        renderer.render_frame(_spec(0, _pose()), tmp_path / "frame.gif")


def test_render_requires_open_and_scene(tmp_path: Path) -> None:
    fake = FakeRenderer(W, H)
    with pytest.raises(RuntimeError):
        fake.render_frame(_spec(0, _pose()), tmp_path / "a.png")
    fake.open()
    with pytest.raises(RuntimeError):
        fake.render_frame(_spec(0, _pose()), tmp_path / "a.png")


def test_open_and_close_are_idempotent_and_work_as_context_manager(tmp_path: Path) -> None:
    fake = FakeRenderer(W, H)
    fake.close()  # safe before open
    fake.open()
    fake.open()
    fake.close()
    fake.close()  # safe twice

    with FakeRenderer(W, H) as managed:
        managed.load_scene(_scene())
        managed.render_frame(_spec(3, _pose()), tmp_path / "ctx.jpg")
    managed.close()  # still safe after __exit__
    assert (tmp_path / "ctx.jpg").exists()
