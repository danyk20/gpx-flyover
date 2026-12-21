"""Tests for the Cesium scene features (WP-17): payload helpers offline, colour, sun, shadows, labels, pins, credits.

Offline tests run by default. Browser tests need Chromium and the `swisstopo` provider (no token); the `cesium`
credits case runs only when CESIUM_ION_TOKEN is set. google3d is not used here (its ion sessions cost quota).
"""

from __future__ import annotations

import base64
import io
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from conftest import REPO_ROOT, make_track
from PIL import Image

import gpxflyover.render.cesium.renderer as renderer_module
from gpxflyover.camera.rig import camera_position
from gpxflyover.config import LightingConfig, RendererConfig, TrackStyleConfig
from gpxflyover.models import CameraPose, FrameRenderSpec, Photo, PlaceLabel, RigParams, SceneSpec
from gpxflyover.render.cesium.providers import ProviderError, build_init_config
from gpxflyover.render.cesium.renderer import CesiumRenderer, _frame_payload, _scene_payload, _thumb_data_url

LAT0, LON0 = 47.37, 8.45
TRACK_OFFSET_M = 3.0
TARGET_INDEX = 300
OUTPUT_DIR = REPO_ROOT / "tests" / "output"
ORANGE = (255, 107, 53)
SUN_MORNING = datetime(2026, 12, 18, 9, 0, 0, tzinfo=UTC)
SUN_AFTERNOON = datetime(2026, 12, 18, 14, 30, 0, tzinfo=UTC)
PNG_PREFIX = "data:image/png;base64,"


# ---------------------------------------------------------------- helpers
def _write_jpeg(path: Path, size: tuple[int, int], colour: tuple[int, int, int]) -> Path:
    Image.new("RGB", size, colour).save(path, format="JPEG", quality=95)
    return path


def _write_png(path: Path, size: tuple[int, int], colour: tuple[int, int, int]) -> Path:
    Image.new("RGB", size, colour).save(path, format="PNG")
    return path


def _decode_thumb(url: str) -> Image.Image:
    assert url.startswith(PNG_PREFIX), url[:40]
    return Image.open(io.BytesIO(base64.b64decode(url[len(PNG_PREFIX) :])))


def _photo(path: Path, point_index: int, track) -> Photo:
    return Photo(
        path=path,
        taken_utc=None,
        lat=None,
        lon=None,
        track_time_s=float(track.t[point_index]),
        point_index=point_index,
        match="gps",
        width=200,
        height=200,
    )


def _scene(track, surface: np.ndarray, **extra) -> SceneSpec:
    return SceneSpec(
        lat=track.lat,
        lon=track.lon,
        height_m=surface + TRACK_OFFSET_M,
        segment=track.segment,
        start_utc=track.start_time,
        **extra,
    )


def _frame(track, surface: np.ndarray, index: int = 0, utc: datetime | None = None) -> FrameRenderSpec:
    """Camera 1200 m from vertex TARGET_INDEX, heading 0, pitch -35 (WP-17 test geometry), looking at the vertex."""
    i = TARGET_INDEX
    target_h = float(surface[i]) + TRACK_OFFSET_M
    lat, lon, h = camera_position(
        RigParams(
            target_lat=float(track.lat[i]),
            target_lon=float(track.lon[i]),
            target_h=target_h,
            heading_deg=0.0,
            pitch_deg=-35.0,
            range_m=1200.0,
        )
    )
    pose = CameraPose(
        lat=lat,
        lon=lon,
        height_m=h,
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
        marker_height_m=target_h,
        utc=utc if utc is not None else track.start_time,
        visible_photos=[],
    )


def _renderer(
    tmp_path: Path,
    *,
    provider: str = "swisstopo",
    lighting: LightingConfig | None = None,
    width: int = 640,
    height: int = 360,
) -> CesiumRenderer:
    """Skip the test when the provider's token is missing (the same check open() performs)."""
    config = RendererConfig(provider=provider, google_tiles_via="ion")
    lighting = lighting or LightingConfig()
    try:
        build_init_config(config, lighting, TrackStyleConfig(), width, height)
    except ProviderError as exc:
        pytest.skip(str(exc))
    return CesiumRenderer(config, lighting, TrackStyleConfig(), width, height, tmp_path / "cache")


def _rgb(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.float64)


def _changed_pixels(a: Path, b: Path, threshold: float) -> int:
    """Pixels where some channel differs by more than threshold."""
    return int((np.abs(_rgb(a) - _rgb(b)).max(axis=2) > threshold).sum())


def _mean_abs_diff(a: Path, b: Path) -> float:
    return float(np.abs(_rgb(a) - _rgb(b)).mean())


def _mean_grey(path: Path) -> float:
    return float(np.asarray(Image.open(path).convert("L"), dtype=np.float64).mean())


def _strong_red_pixels(path: Path) -> int:
    rgb = _rgb(path)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    return int(((r > 200) & (g < 60) & (b < 60)).sum())


def _save_review(src: Path, name: str) -> Path:
    """Copy a rendered frame to tests/output for the G3 review (the directory is git-ignored)."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    dest = OUTPUT_DIR / f"cesium_features_{name}.jpg"
    dest.write_bytes(src.read_bytes())
    return dest


# ---------------------------------------------------------------- offline: thumbnails
def test_thumb_is_round_rgba_png(tmp_path: Path) -> None:
    photo = _write_jpeg(tmp_path / "wide.jpg", (300, 200), (30, 160, 60))
    url = _thumb_data_url(photo, 32)
    image = _decode_thumb(url)
    assert image.format == "PNG"
    assert image.mode == "RGBA"
    assert image.size == (32, 32)
    alpha = np.asarray(image.getchannel("A"))
    assert alpha[0, 0] == 0 and alpha[0, -1] == 0 and alpha[-1, 0] == 0 and alpha[-1, -1] == 0
    assert alpha[16, 16] == 255
    centre = np.asarray(image)[16, 16]
    assert abs(int(centre[1]) - 160) < 20  # the photo's green shows in the middle


def test_thumb_missing_file_gives_orange_placeholder(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.WARNING, logger=renderer_module.__name__)
    url = _thumb_data_url(tmp_path / "missing.jpg", 24)
    image = _decode_thumb(url)
    assert image.size == (24, 24)
    assert image.mode == "RGBA"
    centre = np.asarray(image)[12, 12]
    assert tuple(int(v) for v in centre[:3]) == ORANGE
    assert any("placeholder" in record.getMessage() for record in caplog.records)


def test_thumb_rejects_non_positive_size(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _thumb_data_url(tmp_path / "x.jpg", 0)


# ---------------------------------------------------------------- offline: scene payload
def test_scene_payload_with_colours_labels_and_photo(tmp_path: Path) -> None:
    track = make_track(n=50, dt=10.0, speed=3.0, lat0=LAT0, lon0=LON0)
    surface = np.full(len(track), 500.0)
    colours = np.zeros((len(track), 4), dtype=np.uint8)
    colours[:, 0] = np.linspace(255, 0, len(track)).astype(np.uint8)
    colours[:, 2] = np.linspace(0, 255, len(track)).astype(np.uint8)
    colours[:, 3] = 255
    photo_path = _write_jpeg(tmp_path / "p.jpg", (200, 150), (200, 20, 20))
    scene = _scene(
        track,
        surface,
        colors_rgba=colours,
        labels=[
            PlaceLabel("Uetliberg", "peak", LAT0 + 0.001, LON0, 869.4, 2.0),
            PlaceLabel("Zurich", "city", LAT0, LON0 + 0.001, None, 1.0),
        ],
        label_heights_m=np.array([871.0, 480.25]),
        photos=[_photo(photo_path, 20, track)],
        photo_heights_m=np.array([512.5]),
    )
    payload = _scene_payload(scene, thumb_px=32)
    text = json.dumps(payload)  # must not raise (no numpy scalars)
    assert text

    track_out = payload["track"]
    assert len(track_out["lon"]) == 50
    assert all(isinstance(v, float) for v in track_out["h"])
    assert all(isinstance(v, int) for v in track_out["segment"])
    assert all(len(c) == 4 and all(isinstance(v, int) for v in c) for c in track_out["colors"])
    assert track_out["colors"][0] == [255, 0, 0, 255]

    labels = payload["labels"]
    assert [label["id"] for label in labels] == [0, 1]
    assert [label["h"] for label in labels] == [871.0, 480.25]
    assert labels[0]["ele"] == 869
    assert labels[1]["ele"] is None
    assert labels[0]["kind"] == "peak"

    photos = payload["photos"]
    assert len(photos) == 1
    assert photos[0]["lon"] == round(float(track.lon[20]), 7)
    assert photos[0]["lat"] == round(float(track.lat[20]), 7)
    assert photos[0]["h"] == 512.5
    assert photos[0]["thumb"].startswith(PNG_PREFIX)
    assert payload["startUtc"] == track.start_time.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_scene_payload_without_colours_sends_none() -> None:
    track = make_track(n=50, lat0=LAT0, lon0=LON0)
    payload = _scene_payload(_scene(track, np.zeros(len(track))), thumb_px=16)
    assert payload["track"]["colors"] is None
    assert payload["labels"] == []
    assert payload["photos"] == []


def test_labels_without_heights_send_empty_list_and_warn(caplog) -> None:
    caplog.set_level(logging.WARNING, logger=renderer_module.__name__)
    track = make_track(n=50, lat0=LAT0, lon0=LON0)
    scene = _scene(
        track,
        np.zeros(len(track)),
        labels=[PlaceLabel("Nowhere", "hamlet", LAT0, LON0, None, 0.5)],
        label_heights_m=None,
    )
    payload = _scene_payload(scene, thumb_px=16)
    assert payload["labels"] == []
    assert any("label" in record.getMessage() for record in caplog.records)


def test_photos_with_wrong_height_count_send_empty_list_and_warn(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.WARNING, logger=renderer_module.__name__)
    track = make_track(n=50, lat0=LAT0, lon0=LON0)
    photo = _photo(_write_png(tmp_path / "a.png", (8, 8), ORANGE), 5, track)
    scene = _scene(track, np.zeros(len(track)), photos=[photo, photo], photo_heights_m=np.array([1.0]))
    payload = _scene_payload(scene, thumb_px=16)
    assert payload["photos"] == []
    assert any("photo" in record.getMessage() for record in caplog.records)


# ---------------------------------------------------------------- offline: frame payload
def test_frame_payload_passes_visible_photos_and_floats() -> None:
    track = make_track(n=601, lat0=LAT0, lon0=LON0)
    spec = _frame(track, np.zeros(len(track)))
    spec.visible_photos = [0]
    payload = _frame_payload(spec)
    assert payload["visiblePhotos"] == [0]
    assert payload["utc"] == track.start_time.strftime("%Y-%m-%dT%H:%M:%SZ")
    for key in ("lon", "lat", "h", "heading", "pitch", "roll", "fov"):
        assert isinstance(payload["camera"][key], float), key
    assert isinstance(payload["marker"]["h"], float)


def test_frame_payload_without_time_sends_none() -> None:
    track = make_track(n=601, lat0=LAT0, lon0=LON0)
    spec = _frame(track, np.zeros(len(track)), utc=None)
    spec.utc = None
    assert _frame_payload(spec)["utc"] is None


# ---------------------------------------------------------------- browser: track colours
@pytest.mark.cesium
def test_track_colours_change_the_travelled_line(tmp_path: Path) -> None:
    track = make_track(n=601, dt=1.0, speed=3.0, lat0=LAT0, lon0=LON0)
    with _renderer(tmp_path) as renderer:
        surface = renderer.sample_heights(track.lat, track.lon)
        renderer.load_scene(_scene(track, surface))
        plain = tmp_path / "plain.jpg"
        renderer.render_frame(_frame(track, surface), plain)

        ramp = np.zeros((len(track), 4), dtype=np.uint8)
        ramp[:, 0] = np.linspace(255, 0, len(track)).astype(np.uint8)
        ramp[:, 2] = np.linspace(0, 255, len(track)).astype(np.uint8)
        ramp[:, 3] = 255
        renderer.load_scene(_scene(track, surface, colors_rgba=ramp))
        coloured = tmp_path / "coloured.jpg"
        renderer.render_frame(_frame(track, surface), coloured)

    x, y = _rgb(plain), _rgb(coloured)
    changed = int((np.abs(x - y).max(axis=2) > 40).sum())
    assert changed > 50, changed
    _save_review(coloured, "track-colours")


@pytest.mark.cesium
def test_coloured_track_with_a_pause_renders(tmp_path: Path) -> None:
    """G3: Cesium drops repeated positions inside PolylineGeometry; per-vertex colours must survive a pause."""
    track = make_track(n=601, dt=1.0, speed=3.0, lat0=LAT0, lon0=LON0, pause=(100, 160))
    ramp = np.zeros((len(track), 4), dtype=np.uint8)
    ramp[:, 0] = np.linspace(255, 0, len(track)).astype(np.uint8)
    ramp[:, 2] = np.linspace(0, 255, len(track)).astype(np.uint8)
    ramp[:, 3] = 255
    with _renderer(tmp_path) as renderer:
        surface = renderer.sample_heights(track.lat, track.lon)
        renderer.load_scene(_scene(track, surface, colors_rgba=ramp))
        for index, i in enumerate((130, TARGET_INDEX)):  # inside the pause, then past it
            spec = _frame(track, surface, index=index)
            spec.point_index = i
            spec.marker_lat, spec.marker_lon = float(track.lat[i]), float(track.lon[i])
            spec.marker_height_m = float(surface[i]) + TRACK_OFFSET_M
            renderer.render_frame(spec, tmp_path / f"pause-{i}.jpg")
    assert (tmp_path / f"pause-{TARGET_INDEX}.jpg").stat().st_size > 0


# ---------------------------------------------------------------- browser: sun and shadows
LIGHTING_STATE_JS = "() => window.gpxfly._lightingState()"


def _lighting_state(renderer: CesiumRenderer) -> dict:
    return renderer._require_page().evaluate(LIGHTING_STATE_JS)


@pytest.mark.cesium
def test_lighting_settings_follow_the_config(tmp_path: Path) -> None:
    """G3: soft sun relief and light terrain cast shadows by default; full Lambert shading only when asked for."""
    with _renderer(tmp_path) as renderer:
        renderer.load_scene(_scene(make_track(n=601, lat0=LAT0, lon0=LON0), np.zeros(601)))
        state = _lighting_state(renderer)
    assert state["shadows"] is True
    assert state["terrainShadows"] == "ENABLED"
    assert state["enableLighting"] is True
    assert state["lambert"] == pytest.approx(3.5)
    assert state["ambient"] == pytest.approx(0.45)
    assert state["darkness"] == pytest.approx(0.8)

    with _renderer(tmp_path, lighting=LightingConfig(mode="off")) as renderer:
        state = _lighting_state(renderer)
    assert state["shadows"] is False
    assert state["enableLighting"] is False

    with _renderer(tmp_path, lighting=LightingConfig(terrain_shading=True)) as renderer:
        state = _lighting_state(renderer)
    assert state["enableLighting"] is True
    assert state["lambert"] == pytest.approx(0.9)
    assert state["ambient"] == pytest.approx(0.3)

    with _renderer(tmp_path, lighting=LightingConfig(shadows=False)) as renderer:
        state = _lighting_state(renderer)
    assert state["shadows"] is False
    assert state["enableLighting"] is True  # the sun relief stays without cast shadows


@pytest.mark.cesium
def test_sun_moves_the_frame(tmp_path: Path) -> None:
    track = make_track(n=601, dt=1.0, speed=3.0, lat0=LAT0, lon0=LON0)
    with _renderer(tmp_path) as renderer:
        surface = renderer.sample_heights(track.lat, track.lon)
        renderer.load_scene(_scene(track, surface))
        morning = tmp_path / "sun-morning.jpg"
        afternoon = tmp_path / "sun-afternoon.jpg"
        renderer.render_frame(_frame(track, surface, utc=SUN_MORNING), morning)
        renderer.render_frame(_frame(track, surface, utc=SUN_AFTERNOON), afternoon)
    assert _mean_abs_diff(morning, afternoon) > 2
    _save_review(morning, "sun-morning")
    _save_review(afternoon, "sun-afternoon")


@pytest.mark.cesium
def test_default_lighting_keeps_brightness_at_least_75_percent(tmp_path: Path) -> None:
    """G0 brightness check: default lighting at 09:00Z reaches 75 % of the unlit frame's mean grey level (G3: 79 %),
    and the sun visibly changes the terrain (with the terrain only receiving shadows it did not)."""
    track = make_track(n=601, dt=1.0, speed=3.0, lat0=LAT0, lon0=LON0)
    with _renderer(tmp_path) as renderer:
        surface = renderer.sample_heights(track.lat, track.lon)
        renderer.load_scene(_scene(track, surface))
        lit = tmp_path / "default-0900.jpg"
        renderer.render_frame(_frame(track, surface, utc=SUN_MORNING), lit)
    with _renderer(tmp_path, lighting=LightingConfig(mode="off")) as renderer:
        surface = renderer.sample_heights(track.lat, track.lon)
        renderer.load_scene(_scene(track, surface))
        unlit = tmp_path / "unlit-0900.jpg"
        renderer.render_frame(_frame(track, surface, utc=SUN_MORNING), unlit)
    grey_lit, grey_unlit = _mean_grey(lit), _mean_grey(unlit)
    assert grey_lit >= 0.75 * grey_unlit, (grey_lit, grey_unlit)
    assert _mean_abs_diff(lit, unlit) > 2
    _save_review(lit, "default-0900")
    _save_review(unlit, "unlit-0900")


@pytest.mark.cesium
def test_terrain_shading_option_is_darker_than_default(tmp_path: Path) -> None:
    track = make_track(n=601, dt=1.0, speed=3.0, lat0=LAT0, lon0=LON0)
    with _renderer(tmp_path, lighting=LightingConfig(terrain_shading=True)) as renderer:
        surface = renderer.sample_heights(track.lat, track.lon)
        renderer.load_scene(_scene(track, surface))
        shaded = tmp_path / "terrain-shading-0900.jpg"
        renderer.render_frame(_frame(track, surface, utc=SUN_MORNING), shaded)
    with _renderer(tmp_path) as renderer:
        surface = renderer.sample_heights(track.lat, track.lon)
        renderer.load_scene(_scene(track, surface))
        default = tmp_path / "default-0900-b.jpg"
        renderer.render_frame(_frame(track, surface, utc=SUN_MORNING), default)
    assert _mean_grey(shaded) < _mean_grey(default)
    _save_review(shaded, "terrain-shading-0900")


# ---------------------------------------------------------------- browser: labels and photo pins
@pytest.mark.cesium
def test_label_and_photo_pin_change_the_frame(tmp_path: Path) -> None:
    track = make_track(n=601, dt=1.0, speed=3.0, lat0=LAT0, lon0=LON0)
    photo_path = _write_png(tmp_path / "red.png", (200, 200), (255, 0, 0))
    with _renderer(tmp_path) as renderer:
        surface = renderer.sample_heights(track.lat, track.lon)
        renderer.load_scene(_scene(track, surface))
        base = tmp_path / "base.jpg"
        renderer.render_frame(_frame(track, surface), base)

        ground = float(surface[TARGET_INDEX])
        label = PlaceLabel(
            "TESTLABEL", "peak", float(track.lat[TARGET_INDEX]), float(track.lon[TARGET_INDEX]), 600.0, 1.0
        )
        renderer.load_scene(_scene(track, surface, labels=[label], label_heights_m=np.array([ground])))
        labelled = tmp_path / "labelled.jpg"
        renderer.render_frame(_frame(track, surface), labelled)
        assert _changed_pixels(base, labelled, 40) > 100

        pin_h = ground + TRACK_OFFSET_M
        photo = _photo(photo_path, TARGET_INDEX, track)
        renderer.load_scene(_scene(track, surface, photos=[photo], photo_heights_m=np.array([pin_h])))
        pin_off = tmp_path / "pin-off.jpg"
        renderer.render_frame(_frame(track, surface), pin_off)
        pin_on = tmp_path / "pin-on.jpg"
        frame_on = _frame(track, surface)
        frame_on.visible_photos = [0]
        renderer.render_frame(frame_on, pin_on)

    red_off = _strong_red_pixels(pin_off)
    red_on = _strong_red_pixels(pin_on)
    assert red_off > 50, red_off
    assert red_on >= 1.8 * red_off, (red_off, red_on)
    _save_review(labelled, "label")
    _save_review(pin_on, "pin-active")


# ---------------------------------------------------------------- browser: credits fit the attribution zone
LANDSCAPE_ZONE = (0.0, 0.855, 0.43, 0.145)  # x, y, w, h as fractions of the frame (LayoutSpec, WP-16 zone)
VERTICAL_ZONE = (0.0, 0.915, 1.0, 0.085)
CREDIT_RECTS_JS = """() => {
  const rect = (el) => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return r.width === 0 && r.height === 0 ? null : { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
  };
  return {
    container: rect(document.querySelector('.cesium-widget-credits')),
    data: rect(document.getElementById('dataCredits')),
  };
}"""


def _inside_zone(rect: dict, zone: tuple[float, float, float, float], width: int, height: int) -> bool:
    fx, fy, fw, fh = zone
    left, top, right, bottom = fx * width, fy * height, (fx + fw) * width, (fy + fh) * height
    tol = 0.5
    return (
        rect["left"] >= left - tol
        and rect["right"] <= right + tol
        and rect["top"] >= top - tol
        and rect["bottom"] <= bottom + tol
    )


@pytest.mark.cesium
@pytest.mark.parametrize(
    ("name", "width", "height", "zone"),
    [
        ("landscape", 960, 540, LANDSCAPE_ZONE),
        ("vertical", 540, 960, VERTICAL_ZONE),
    ],
)
def test_credits_fit_attribution_zone(name: str, width: int, height: int, zone, tmp_path: Path) -> None:
    track = make_track(n=601, dt=1.0, speed=3.0, lat0=LAT0, lon0=LON0)
    providers = ["swisstopo"]
    if _provider_available("cesium"):
        providers.append("cesium")
    for provider in providers:
        with _renderer(tmp_path, provider=provider, width=width, height=height) as renderer:
            surface = renderer.sample_heights(track.lat, track.lon)
            renderer.load_scene(_scene(track, surface))
            frame = tmp_path / f"credits-{provider}-{name}.jpg"
            renderer.render_frame(_frame(track, surface), frame)
            rects = renderer._require_page().evaluate(CREDIT_RECTS_JS)
        assert rects["container"] is not None, provider
        assert _inside_zone(rects["container"], zone, width, height), (provider, rects)
        if rects["data"] is not None:
            assert _inside_zone(rects["data"], zone, width, height), (provider, rects)
        assert Image.open(frame).size == (width, height)
        _save_review(frame, f"credits-{provider}-{name}")


def _provider_available(provider: str) -> bool:
    """True when the provider's token settings resolve (checked by the existing provider code; values unseen here)."""
    try:
        build_init_config(RendererConfig(provider=provider), LightingConfig(), TrackStyleConfig(), 640, 360)
    except ProviderError:
        return False
    return True
