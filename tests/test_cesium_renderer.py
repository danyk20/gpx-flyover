"""Browser tests for CesiumRenderer (WP-06). Need Chromium, internet and CESIUM_ION_TOKEN.

Each test opens one renderer session. google3d sessions use the Cesium ion quota, so they are marked `slow`.
Run the quick ones with: pytest tests/test_cesium_renderer.py -m "cesium and not slow".
"""

from __future__ import annotations

import dataclasses
import json
import logging
import math
import struct
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from conftest import REPO_ROOT, make_track
from PIL import Image

import gpxflyover.render.cesium.renderer as renderer_module
from gpxflyover.config import LightingConfig, RendererConfig, TrackStyleConfig
from gpxflyover.models import CameraPose, FrameRenderSpec, SceneSpec
from gpxflyover.render.cesium.providers import ProviderError, build_init_config
from gpxflyover.render.cesium.renderer import CesiumRenderer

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


@pytest.mark.cesium
def test_ground_heights_from_swisstopo_and_world_terrain(tmp_path: Path) -> None:
    renderer = _renderer("cesium", tmp_path)  # sends the ion token: both ground models answer
    track = make_track(n=61, dt=10.0, speed=3.0, lat0=LAT0, lon0=LON0)
    with renderer:
        swiss = renderer.sample_ground_heights(track.lat, track.lon, "swisstopo")
        world = renderer.sample_ground_heights(track.lat, track.lon, "world")
        assert swiss is not None and world is not None
        assert np.all(np.isfinite(swiss)) and np.all(np.isfinite(world))
        assert np.all((swiss >= 350) & (swiss <= 800)), swiss
        # swisstopo heights are about sea level, World Terrain's ellipsoidal: about 47 m apart near Zurich
        assert 30.0 < float(np.median(world - swiss)) < 70.0
        surface = renderer.sample_heights(track.lat, track.lon)
        renderer.load_scene(_scene(track, surface))
        renderer.render_frame(_frame(track, surface, point_index=30), tmp_path / "ground.jpg")  # credits update
        assert any("\u00a9 swisstopo" in line for line in renderer.attribution())


@pytest.mark.cesium
def test_world_ground_heights_need_the_ion_token(tmp_path: Path) -> None:
    renderer = _renderer("swisstopo", tmp_path)  # swisstopo sends no ion token
    track = make_track(n=5, dt=10.0, speed=3.0, lat0=LAT0, lon0=LON0)
    with renderer:
        assert renderer.sample_ground_heights(track.lat, track.lon, "world") is None


def _resize_viewport(renderer: CesiumRenderer, width: int, height: int) -> None:
    """Test-only: grow the page viewport so one credits frame is captured at 1920x1080 in the same session."""
    renderer._require_page().set_viewport_size({"width": width, "height": height})


@pytest.mark.cesium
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


@pytest.mark.cesium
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


# ------------------------------------------------------------------ shared browser profile (WP-20f, offline)
class _FakeContext:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _FakeBrowser:
    def is_connected(self) -> bool:
        return True

    def new_context(self, **kwargs: Any) -> _FakeContext:
        return _FakeContext()

    def close(self) -> None:
        pass


class _FakeChromium:
    def __init__(self, persistent_error: Exception | None = None) -> None:
        self.persistent_error = persistent_error
        self.persistent_calls = 0
        self.launch_calls = 0

    def launch_persistent_context(self, path: str, **kwargs: Any) -> _FakeContext:
        self.persistent_calls += 1
        if self.persistent_error is not None:
            raise self.persistent_error
        return _FakeContext()

    def launch(self, **kwargs: Any) -> _FakeBrowser:
        self.launch_calls += 1
        return _FakeBrowser()


class _FakePlaywright:
    def __init__(self, chromium: _FakeChromium) -> None:
        self.chromium = chromium

    def stop(self) -> None:
        pass


def _offline_renderer(tmp_path: Path, chromium: _FakeChromium) -> CesiumRenderer:
    """Renderer with fake Playwright objects; no token, browser or network is needed."""
    config = RendererConfig(provider="swisstopo", persistent_cache=True)
    renderer = CesiumRenderer(config, LightingConfig(), TrackStyleConfig(), 640, 360, tmp_path / "cache")
    renderer._playwright = _FakePlaywright(chromium)  # type: ignore[assignment]
    return renderer


_VIEWPORT = {"width": 640, "height": 360}
requires_flock = pytest.mark.skipif(renderer_module.fcntl is None, reason="POSIX file locks not available")


@requires_flock
def test_profile_lock_is_exclusive_and_released(tmp_path: Path) -> None:
    lock_path = tmp_path / "chromium-profile.lock"
    first = renderer_module._try_profile_lock(lock_path)
    assert first is not None
    assert renderer_module._try_profile_lock(lock_path) is None  # second acquisition is refused
    first.close()
    second = renderer_module._try_profile_lock(lock_path)
    assert second is not None
    second.close()


@requires_flock
def test_busy_profile_uses_fresh_browser_and_logs_info_once(tmp_path: Path, caplog) -> None:
    cache = tmp_path / "cache"
    cache.mkdir()
    holder = renderer_module._try_profile_lock(cache / "chromium-profile.lock")
    assert holder is not None
    chromium = _FakeChromium()
    renderer = _offline_renderer(tmp_path, chromium)
    caplog.set_level(logging.INFO, logger=renderer_module.__name__)
    try:
        renderer._context = renderer._create_context(_VIEWPORT, {})
        renderer._context = renderer._create_context(_VIEWPORT, {})  # e.g. a page restart
        assert chromium.persistent_calls == 0
        assert chromium.launch_calls == 1  # the browser is reused by the second context
        messages = [r.getMessage() for r in caplog.records if "in use by another render" in r.getMessage()]
        assert len(messages) == 1, messages
        assert "tiles are downloaded again" in messages[0]
    finally:
        renderer.close()
        holder.close()


@requires_flock
def test_persistent_launch_failure_warns_and_falls_back(tmp_path: Path, caplog) -> None:
    error = RuntimeError("BrowserType.launch_persistent_context: Failed to create a ProcessSingleton\nCall log:\n  - x")
    chromium = _FakeChromium(persistent_error=error)
    renderer = _offline_renderer(tmp_path, chromium)
    caplog.set_level(logging.WARNING, logger=renderer_module.__name__)
    try:
        renderer._context = renderer._create_context(_VIEWPORT, {})
        assert chromium.persistent_calls == 1
        assert chromium.launch_calls == 1
        warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1 and "ProcessSingleton" in warnings[0] and "Call log" not in warnings[0]
        assert renderer._profile_lock_handle is None
        free = renderer_module._try_profile_lock(tmp_path / "cache" / "chromium-profile.lock")
        assert free is not None  # the lock was released
        free.close()
        # the fallback is sticky: no further persistent launch for this renderer
        renderer._context = renderer._create_context(_VIEWPORT, {})
        assert chromium.persistent_calls == 1
    finally:
        renderer.close()


@requires_flock
def test_close_releases_lock_and_is_safe_twice(tmp_path: Path) -> None:
    chromium = _FakeChromium()
    renderer = _offline_renderer(tmp_path, chromium)
    renderer._context = renderer._create_context(_VIEWPORT, {})
    assert renderer._profile_lock_handle is not None
    renderer.close()
    assert renderer._profile_lock_handle is None
    free = renderer_module._try_profile_lock(tmp_path / "cache" / "chromium-profile.lock")
    assert free is not None
    free.close()
    renderer.close()  # second call is harmless


def test_close_after_failed_open_is_safe(tmp_path: Path) -> None:
    renderer = _offline_renderer(tmp_path, _FakeChromium())
    renderer.close()
    renderer.close()


def test_profile_dir_is_used_without_locking_when_fcntl_missing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(renderer_module, "fcntl", None)
    chromium = _FakeChromium()
    renderer = _offline_renderer(tmp_path, chromium)
    try:
        renderer._context = renderer._create_context(_VIEWPORT, {})
        assert chromium.persistent_calls == 1
        assert renderer._profile_lock_handle is None
    finally:
        renderer.close()


# ------------------------------------------------------------------ two renders on one profile (browser)
@pytest.mark.cesium
def test_two_renderers_share_cache_dir_at_once(tmp_path: Path) -> None:
    """Two renderers on one cache dir are open at the same time (one thread each, as Playwright's sync API needs)."""
    track = make_track(n=61, dt=10.0, speed=3.0, lat0=LAT0, lon0=LON0)
    first = _renderer("swisstopo", tmp_path)
    second = CesiumRenderer(
        first.renderer_config, first.lighting, first.track_style, first.width, first.height, first.cache_dir
    )
    both_open = threading.Barrier(2)
    errors: list[BaseException] = []
    outputs = [tmp_path / "two-renderers-0.jpg", tmp_path / "two-renderers-1.jpg"]

    def drive(renderer: CesiumRenderer, out: Path) -> None:
        try:
            try:
                renderer.open()
            except BaseException:
                both_open.abort()  # release the other thread instead of letting it wait for us
                raise
            both_open.wait(timeout=renderer_module.PAGE_LOAD_TIMEOUT_MS / 1000)
            surface = renderer.sample_heights(track.lat, track.lon)
            renderer.load_scene(_scene(track, surface))
            renderer.render_frame(_frame(track, surface, point_index=30), out)
        except BaseException as exc:  # noqa: BLE001 - reported to the main thread below
            errors.append(exc)
        finally:
            renderer.close()

    threads = [
        threading.Thread(target=drive, args=(renderer, out))
        for renderer, out in zip((first, second), outputs, strict=True)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2 * renderer_module.PAGE_LOAD_TIMEOUT_MS / 1000 + 60)
    assert not errors, errors
    for out in outputs:
        assert Image.open(out).size == (640, 360)


# ---------------------------------------------------------------- camera pose and 3D Tiles regressions
@pytest.mark.cesium
def test_camera_stays_on_its_pose_below_the_surface(tmp_path: Path) -> None:
    """Cesium's collision detection lifted a scripted camera above a surface it found (G5 google3d first frame)."""
    renderer = _renderer("swisstopo", tmp_path)
    track = make_track(n=61, dt=10.0, speed=3.0, lat0=LAT0, lon0=LON0)
    with renderer:
        surface = renderer.sample_heights(track.lat, track.lon)
        renderer.load_scene(_scene(track, surface))
        spec = _frame(track, surface, point_index=30)
        ground = renderer.sample_heights(np.array([spec.pose.lat]), np.array([spec.pose.lon]))[0]
        under = dataclasses.replace(spec, pose=dataclasses.replace(spec.pose, height_m=float(ground) - 40.0))
        stats = renderer.render_frame(under, tmp_path / "under.jpg")
        assert stats.tiles_loaded is True
        assert stats.camera_moved is False
        assert stats.complete


def _enu_frame(lat_deg: float, lon_deg: float, height_m: float) -> list[float]:
    """Column-major 4x4 east-north-up to ECEF transform (WGS84) for a 3D Tiles root."""
    a, f = 6378137.0, 1 / 298.257223563
    e2 = f * (2 - f)
    lat, lon = math.radians(lat_deg), math.radians(lon_deg)
    n = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
    origin = [
        (n + height_m) * math.cos(lat) * math.cos(lon),
        (n + height_m) * math.cos(lat) * math.sin(lon),
        (n * (1 - e2) + height_m) * math.sin(lat),
    ]
    east = [-math.sin(lon), math.cos(lon), 0.0]
    north = [-math.sin(lat) * math.cos(lon), -math.sin(lat) * math.sin(lon), math.cos(lat)]
    up = [math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)]
    return [*east, 0.0, *north, 0.0, *up, 0.0, *origin, 1.0]


def _glb_square(half_m: float, north_m: float, rgba: tuple[float, float, float, float]) -> bytes:
    """Unlit double-sided square at height 0 in the tile frame, as glTF 2.0 binary (glTF y-up: x=east, z=-north)."""
    z = -north_m
    pos = np.array(
        [[-half_m, 0, z + half_m], [half_m, 0, z + half_m], [half_m, 0, z - half_m], [-half_m, 0, z - half_m]],
        dtype=np.float32,
    )
    idx = np.array([0, 1, 2, 0, 2, 3], dtype=np.uint16)
    blob = pos.tobytes() + idx.tobytes()
    gltf = {
        "asset": {"version": "2.0"},
        "extensionsUsed": ["KHR_materials_unlit"],
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}]}],
        "materials": [
            {
                "pbrMetallicRoughness": {"baseColorFactor": list(rgba), "metallicFactor": 0.0, "roughnessFactor": 1.0},
                "doubleSided": True,
                "extensions": {"KHR_materials_unlit": {}},
            }
        ],
        "buffers": [{"byteLength": len(blob)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": pos.nbytes, "target": 34962},
            {"buffer": 0, "byteOffset": pos.nbytes, "byteLength": idx.nbytes, "target": 34963},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": 4,
                "type": "VEC3",
                "min": pos.min(axis=0).tolist(),
                "max": pos.max(axis=0).tolist(),
            },
            {"bufferView": 1, "componentType": 5123, "count": 6, "type": "SCALAR"},
        ],
    }
    text = json.dumps(gltf, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    blob += b"\0" * (-len(blob) % 4)
    header = struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(text) + 8 + len(blob))
    return header + struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(blob), b"BIN\0") + blob


def _coarse_parent_tileset(lat: float, lon: float, height_m: float) -> dict[str, bytes]:
    """Files of a tileset shaped like the Google case: a coarse red parent whose box holds the camera, and one
    child whose box lies outside the parent's, so Cesium cannot cull the parent by its children's bounds."""
    tileset = {
        "asset": {"version": "1.1"},
        "geometricError": 2000,
        "root": {
            "transform": _enu_frame(lat, lon, height_m),
            "boundingVolume": {"box": [0, 0, 0, 3000, 0, 0, 0, 3000, 0, 0, 0, 1000]},
            "geometricError": 500,
            "refine": "REPLACE",
            "content": {"uri": "parent.glb"},
            "children": [
                {
                    "boundingVolume": {"box": [0, -5000, 0, 300, 0, 0, 0, 300, 0, 0, 0, 100]},
                    "geometricError": 0,
                    "content": {"uri": "child.glb"},
                }
            ],
        },
    }
    return {
        "tileset.json": json.dumps(tileset).encode(),
        "parent.glb": _glb_square(1500.0, 0.0, (1.0, 0.0, 0.0, 1.0)),
        "child.glb": _glb_square(250.0, -5000.0, (0.0, 1.0, 0.0, 1.0)),
    }


def _red_share(path: Path) -> float:
    rgb = np.asarray(Image.open(path).convert("RGB"), dtype=np.int16)
    red = (rgb[..., 0] > 150) & (rgb[..., 1] < 90) & (rgb[..., 2] < 90)
    return float(red.mean())


@pytest.mark.cesium
def test_coarse_parent_of_out_of_view_children_is_not_drawn(tmp_path: Path) -> None:
    """Google 3D frames 1363-1370 (G5): Cesium drew a coarse parent tile over the terrain because none of its
    children was in view. The camera sits inside the parent's box, its only child is behind the camera."""
    renderer = _renderer("swisstopo", tmp_path)
    track = make_track(n=61, dt=10.0, speed=3.0, lat0=LAT0, lon0=LON0)
    tiles_lat, tiles_lon, tiles_h = LAT0 + 0.1, LON0, 500.0  # 11 km north of the track
    files = _coarse_parent_tileset(tiles_lat, tiles_lon, tiles_h)
    with renderer:
        surface = renderer.sample_heights(track.lat, track.lon)
        renderer.load_scene(_scene(track, surface))
        page = renderer._require_page()
        base = page.url.rsplit("/", 1)[0] + "/test-tiles/"
        page.route(
            base + "*",
            lambda route: route.fulfill(status=200, body=files[route.request.url.rsplit("/", 1)[1]]),
        )
        spec = _frame(track, surface, point_index=30)
        pose = CameraPose(
            lat=tiles_lat,
            lon=tiles_lon,
            height_m=tiles_h + 300.0,
            heading_deg=0.0,
            pitch_deg=-40.0,
            roll_deg=0.0,
            fov_deg=60.0,
            shot="chase",
        )
        spec = dataclasses.replace(spec, pose=pose)
        shares = {}
        for filter_on in (False, True):
            loaded = page.evaluate(
                "([u, on]) => window.gpxfly._loadTestTileset(u, on)", [base + "tileset.json", filter_on]
            )
            assert loaded["coarseParentFilter"] is True  # the pinned CesiumJS has the internals the filter needs
            out = tmp_path / f"coarse-parent-filter-{filter_on}.jpg"
            stats = renderer.render_frame(spec, out)
            assert stats.tiles_loaded is True
            shares[filter_on] = _red_share(out)
    assert shares[False] > 0.2, shares  # without the filter Cesium draws the parent over the view
    assert shares[True] < 0.001, shares
