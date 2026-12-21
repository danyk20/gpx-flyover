"""Browser tests for CesiumRenderer (WP-06). Need Chromium, internet and CESIUM_ION_TOKEN.

Each test opens one renderer session. google3d sessions use the Cesium ion quota, so they are marked `slow`.
Run the quick ones with: pytest tests/test_cesium_renderer.py -m "cesium and not slow".
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pytest
from conftest import REPO_ROOT, make_track
from PIL import Image

import gpxflyover.render.cesium.renderer as renderer_module
from gpxflyover.config import LightingConfig, RendererConfig, TrackStyleConfig
from gpxflyover.models import CameraPose, FrameRenderSpec, SceneSpec
from gpxflyover.render.cesium.providers import ProviderError, build_init_config
from gpxflyover.render.cesium.renderer import CesiumRenderer

pytestmark = pytest.mark.cesium

LAT0, LON0 = 47.37, 8.45
TRACK_OFFSET_M = 3.0
IGNORED_CREDITS = {"Cesium ion", "Upgrade for commercial use.", "Data attribution"}
OUTPUT_DIR = REPO_ROOT / "tests" / "output"

PROVIDERS = [
    "swisstopo",
    "cesium",
    pytest.param("google3d", marks=pytest.mark.slow),
]


def _renderer(provider: str, tmp_path: Path, width: int = 640, height: int = 360) -> CesiumRenderer:
    """Skip the test when the provider's token is missing (the same check open() performs)."""
    config = RendererConfig(provider=provider, google_tiles_via="ion")
    try:
        build_init_config(config, LightingConfig(), TrackStyleConfig(), width, height)
    except ProviderError as exc:
        pytest.skip(str(exc))
    return CesiumRenderer(config, LightingConfig(), TrackStyleConfig(), width, height, tmp_path / "cache")


def _scene(track, surface: np.ndarray) -> SceneSpec:
    return SceneSpec(
        lat=track.lat,
        lon=track.lon,
        height_m=surface + TRACK_OFFSET_M,
        segment=track.segment,
        start_utc=track.start_time,
    )


def _frame(track, surface: np.ndarray, point_index: int, index: int = 0) -> FrameRenderSpec:
    i = point_index
    pose = CameraPose(
        lat=float(track.lat[i]) - 0.004,  # about 450 m south of the marker, looking north
        lon=float(track.lon[i]) - 0.001,
        height_m=float(surface[i]) + 350.0,
        heading_deg=0.0,
        pitch_deg=-35.0,
        roll_deg=0.0,
        fov_deg=60.0,
        shot="chase",
    )
    return FrameRenderSpec(
        index=index,
        pose=pose,
        point_index=i,
        marker_lat=float(track.lat[i]),
        marker_lon=float(track.lon[i]),
        marker_height_m=float(surface[i]) + TRACK_OFFSET_M,
        utc=track.start_time,
        visible_photos=[],
    )


def _grey_std(path: Path) -> float:
    return float(np.asarray(Image.open(path).convert("L"), dtype=np.float64).std())


def _mean_abs_diff(a: Path, b: Path) -> float:
    x = np.asarray(Image.open(a).convert("RGB"), dtype=np.float64)
    y = np.asarray(Image.open(b).convert("RGB"), dtype=np.float64)
    return float(np.abs(x - y).mean())


def _check_credits(provider: str, lines: list[str]) -> None:
    assert lines, "attribution() returned nothing"
    if provider == "swisstopo":
        assert any("\u00a9 swisstopo" in line for line in lines), lines
    elif provider == "cesium":
        assert any(line not in IGNORED_CREDITS for line in lines), lines
    elif provider == "google3d":
        assert any("Google" in line for line in lines), lines
        assert any("Google" not in line and line not in IGNORED_CREDITS for line in lines), lines


def _resize_viewport(renderer: CesiumRenderer, width: int, height: int) -> None:
    """Test-only: grow the page viewport so one credits frame is captured at 1920x1080 in the same session."""
    renderer._require_page().set_viewport_size({"width": width, "height": height})


@pytest.mark.parametrize("provider", PROVIDERS)
def test_provider_heights_scene_frame_and_credits(provider: str, tmp_path: Path) -> None:
    renderer = _renderer(provider, tmp_path)
    track = make_track(n=61, dt=10.0, speed=3.0, lat0=LAT0, lon0=LON0)
    with renderer:
        sample = np.linspace(0, len(track) - 1, 10).astype(int)
        heights = renderer.sample_heights(track.lat[sample], track.lon[sample])
        assert heights.shape == (10,)
        assert np.all(np.isfinite(heights))
        assert np.all((heights >= 350) & (heights <= 800)), heights

        surface = renderer.sample_heights(track.lat, track.lon)
        renderer.load_scene(_scene(track, surface))

        out_a = tmp_path / f"{provider}-a.jpg"
        stats = renderer.render_frame(_frame(track, surface, point_index=30), out_a)
        assert stats.tiles_loaded is True
        assert Image.open(out_a).size == (640, 360)
        assert _grey_std(out_a) > 10
        assert renderer.attribution()

        out_b = tmp_path / f"{provider}-b.jpg"
        renderer.render_frame(_frame(track, surface, point_index=30), out_b)
        assert _mean_abs_diff(out_a, out_b) < 3

        _resize_viewport(renderer, 1920, 1080)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        credits_path = OUTPUT_DIR / f"credits-{provider}.jpg"
        renderer.render_frame(_frame(track, surface, point_index=30), credits_path)
        assert Image.open(credits_path).size == (1920, 1080)
        lines = renderer.attribution()
        _check_credits(provider, lines)


@pytest.mark.slow
def test_swisstopo_memory_stays_bounded_and_recycle_renders(tmp_path: Path, monkeypatch, caplog) -> None:
    renderer = _renderer("swisstopo", tmp_path)
    track = make_track(n=301, dt=1.0, speed=3.0, lat0=LAT0, lon0=LON0)
    with renderer:
        surface = renderer.sample_heights(track.lat, track.lon)
        renderer.load_scene(_scene(track, surface))
        heap_100 = None
        for i in range(300):
            renderer.render_frame(_frame(track, surface, point_index=i, index=i), tmp_path / f"{i:06d}.jpg")
            if i == 99:
                heap_100 = renderer._js_heap_bytes()
        heap_300 = renderer._js_heap_bytes()
        assert heap_100 is not None and heap_300 is not None
        assert heap_300 < 2 * heap_100, (heap_100, heap_300)

        monkeypatch.setattr(renderer_module, "HEAP_LIMIT_BYTES", 1)
        caplog.set_level(logging.WARNING, logger=renderer_module.__name__)
        stats = renderer.render_frame(_frame(track, surface, point_index=300, index=300), tmp_path / "recycled.jpg")
        assert any("recycling" in record.getMessage() for record in caplog.records)
        assert stats.tiles_loaded is True
        assert Image.open(tmp_path / "recycled.jpg").size == (640, 360)
