"""Fake renderer (WP-14): analytic terrain and a pinhole projection drawn with Pillow.

A test double for the Cesium renderer. It needs no browser and no network, so the whole pipeline can run in CI and
give quick offline previews. Output is deterministic: the same inputs give byte-identical files.

Conventions: heights in m (renderer height frame), angles in deg, screen pixels with the origin at the top-left.
The fake ignores the frame time (no sun) and the imagery; it only draws the track, markers, labels and pins.
"""

from __future__ import annotations

import logging
import math
import os
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from gpxflyover.geo import geodetic_to_enu
from gpxflyover.models import FrameRenderSpec, RenderStats, SceneSpec
from gpxflyover.render.base import Renderer

logger = logging.getLogger(__name__)

_NEAR_M = 1.0  # points with camera-space depth <= this (m) are behind the near plane
_ACCENT = (255, 107, 53)
_SKY_TOP = (70, 120, 180)
_SKY_HORIZON = (190, 210, 230)
_GROUND = (110, 128, 104)
_TRACK_ALPHA = 120
_TRACK_WIDTH_PX = 3
_MARKER_RADIUS_PX = 8
_PIN_RADIUS_PX = 4
_PIN_RADIUS_ENLARGED_PX = 8
_JPEG_QUALITY = 90
_SCREEN_LIMIT_FACTOR = 10.0  # projected coordinates are clamped to +-(factor * larger image side) px
_LABEL_FONT_PX = 13
_TEXT_FONT_PX = 16


def default_height_fn(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Deterministic smooth hills: 500 + 80 * sin(lat * 900) * cos(lon * 700), in m.

    Inputs are WGS84 degrees; the result is float64 with the broadcast shape of the inputs.
    """
    lat_a = np.asarray(lat, dtype=np.float64)
    lon_a = np.asarray(lon, dtype=np.float64)
    return np.asarray(500.0 + 80.0 * np.sin(lat_a * 900.0) * np.cos(lon_a * 700.0), dtype=np.float64)


class FakeRenderer(Renderer):
    def __init__(
        self, width: int, height: int, height_fn: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None
    ) -> None:
        """Create a renderer that draws `width` x `height` px frames.

        `height_fn(lat_deg, lon_deg) -> m` defaults to `default_height_fn`.
        """
        if width < 2 or height < 2:
            raise ValueError(f"renderer size must be at least 2x2 px, got {width}x{height}")
        self.width = int(width)
        self.height = int(height)
        self._height_fn = height_fn or default_height_fn
        self._is_open = False
        self._scene: SceneSpec | None = None

    def open(self) -> None:
        """Mark the renderer as open. Idempotent; nothing else to start."""
        self._is_open = True

    def close(self) -> None:
        """Mark the renderer as closed. Safe to call twice."""
        self._is_open = False

    def sample_heights(self, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
        """Surface heights in m at 1-D or N-D lat/lon arrays in degrees; float64, same shape as the input."""
        lat_a = np.asarray(lat, dtype=np.float64)
        lon_a = np.asarray(lon, dtype=np.float64)
        if lat_a.shape != lon_a.shape:
            raise ValueError(f"lat and lon must have the same shape, got {lat_a.shape} and {lon_a.shape}")
        heights = np.asarray(self._height_fn(lat_a, lon_a), dtype=np.float64)
        if heights.shape != lat_a.shape:
            raise ValueError(f"height_fn returned shape {heights.shape} for input shape {lat_a.shape}")
        return heights

    def load_scene(self, scene: SceneSpec) -> None:
        """Keep the scene (track, labels, pins) for the following render_frame() calls."""
        self._scene = scene

    def render_frame(self, spec: FrameRenderSpec, out_path: Path) -> RenderStats:
        """Draw one frame and write it atomically (.tmp + os.replace) to out_path (.jpg or .png)."""
        if not self._is_open:
            raise RuntimeError("renderer is not open; call open() first")
        if self._scene is None:
            raise RuntimeError("no scene loaded; call load_scene() first")
        out_path = Path(out_path)
        suffix = out_path.suffix.lower()
        if suffix in (".jpg", ".jpeg"):
            image_format = "JPEG"
        elif suffix == ".png":
            image_format = "PNG"
        else:
            raise ValueError(f"frame output must be .jpg or .png, got {out_path.name!r}")
        n_vertices = int(np.asarray(self._scene.lat).shape[0])
        if not 0 <= spec.point_index < n_vertices:
            raise ValueError(f"point_index {spec.point_index} is outside the track (0..{n_vertices - 1})")

        t0 = time.perf_counter()
        image = _draw_frame(self._scene, spec, self.width, self.height)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_path.with_name(out_path.name + ".tmp")
        if image_format == "JPEG":
            image.save(tmp, format="JPEG", quality=_JPEG_QUALITY)
        else:
            image.save(tmp, format="PNG")
        os.replace(tmp, out_path)
        wall_ms = (time.perf_counter() - t0) * 1000.0
        logger.debug("fake frame %d drawn in %.1f ms", spec.index, wall_ms)
        return RenderStats(spec.index, wall_ms, 1, True)

    def attribution(self) -> list[str]:
        """Credit line for the synthetic terrain (no external data)."""
        return ["Synthetic terrain (fake renderer)"]


# ---------------------------------------------------------------- drawing helpers
def _camera_basis(heading_deg: float, pitch_deg: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Unit forward, right and up vectors in ENU for a camera with heading (0 = north, clockwise) and pitch."""
    h = math.radians(heading_deg)
    p = math.radians(pitch_deg)
    forward = np.array([math.sin(h) * math.cos(p), math.cos(h) * math.cos(p), math.sin(p)])
    right = np.array([math.cos(h), -math.sin(h), 0.0])
    up = np.cross(right, forward)
    return forward, right, up


def _to_camera(
    lat: object,
    lon: object,
    height_m: object,
    origin: tuple[float, float, float],
    basis: tuple[np.ndarray, np.ndarray, np.ndarray],
) -> np.ndarray:
    """Geodetic points -> camera coordinates (x right, y up, z forward; m), shape (K, 3)."""
    lat_a = np.asarray(lat, dtype=np.float64).reshape(-1)
    lon_a = np.asarray(lon, dtype=np.float64).reshape(-1)
    h_a = np.asarray(height_m, dtype=np.float64).reshape(-1)
    east, north, up_m = geodetic_to_enu(lat_a, lon_a, h_a, origin[0], origin[1], origin[2])
    vectors = np.stack([east, north, up_m], axis=1)
    forward, right, up = basis
    return np.stack([vectors @ right, vectors @ up, vectors @ forward], axis=1)


def _project(cam: np.ndarray, fpx: float, width: int, height: int) -> np.ndarray:
    """Pinhole projection of camera points with z > 0 to screen pixels (K, 2). Clamped to a large margin."""
    limit = _SCREEN_LIMIT_FACTOR * max(width, height)
    z = cam[:, 2]
    sx = width / 2.0 + fpx * cam[:, 0] / z
    sy = height / 2.0 - fpx * cam[:, 1] / z
    return np.clip(np.stack([sx, sy], axis=1), -limit, limit)


def _clip_to_near(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Point where the segment a -> b crosses the near plane (z = _NEAR_M); one end is in front, one behind."""
    t = (_NEAR_M - a[2]) / (b[2] - a[2])
    return np.asarray(a + t * (b - a))


def _polyline_runs(
    cam: np.ndarray, first: int, last: int, fpx: float, width: int, height: int
) -> list[tuple[np.ndarray, np.ndarray]]:
    """Split vertices first..last (inclusive) into runs in front of the camera.

    Returns (screen_xy (K, 2), vertex_index (K,)) per run. Runs that leave the view are closed at the near plane.
    """
    visible = cam[first : last + 1, 2] > _NEAR_M
    if not visible.any():
        return []
    padded = np.concatenate(([False], visible, [False])).astype(np.int8)
    delta = np.diff(padded)
    starts = np.flatnonzero(delta == 1)
    stops = np.flatnonzero(delta == -1)
    count = visible.shape[0]
    runs: list[tuple[np.ndarray, np.ndarray]] = []
    for start, stop in zip(starts, stops, strict=True):
        points: list[np.ndarray] = []
        indices: list[int] = []
        if start > 0:
            points.append(_clip_to_near(cam[first + start - 1], cam[first + start]))
            indices.append(first + int(start))
        for local in range(int(start), int(stop)):
            points.append(cam[first + local])
            indices.append(first + local)
        if stop < count:
            points.append(_clip_to_near(cam[first + stop - 1], cam[first + stop]))
            indices.append(first + int(stop) - 1)
        screen = _project(np.stack(points), fpx, width, height)
        runs.append((screen, np.asarray(indices, dtype=np.int64)))
    return runs


def _draw_runs(
    draw: ImageDraw.ImageDraw,
    runs: list[tuple[np.ndarray, np.ndarray]],
    fill: tuple[int, ...],
    colors: np.ndarray | None = None,
) -> None:
    """Draw polyline runs with one colour, or with per-vertex colours (segment colour = its start vertex)."""
    for screen, indices in runs:
        if screen.shape[0] < 2:
            continue
        if colors is None:
            draw.line([(float(x), float(y)) for x, y in screen], fill=fill, width=_TRACK_WIDTH_PX, joint="curve")
            continue
        for j in range(screen.shape[0] - 1):
            rgb = tuple(int(c) for c in colors[indices[j], :3])
            draw.line(
                [(float(screen[j, 0]), float(screen[j, 1])), (float(screen[j + 1, 0]), float(screen[j + 1, 1]))],
                fill=rgb,
                width=_TRACK_WIDTH_PX,
            )


def _background(width: int, height: int, fpx: float, pitch_deg: float) -> np.ndarray:
    """Sky gradient above the projected horizon and flat ground below it; uint8 (H, W, 3)."""
    horizon = height / 2.0 - fpx * math.tan(math.radians(-pitch_deg))
    horizon_row = int(round(min(max(horizon, 0.0), float(height))))
    canvas = np.empty((height, width, 3), dtype=np.uint8)
    canvas[horizon_row:] = _GROUND
    if horizon_row > 0:
        t = np.arange(horizon_row, dtype=np.float64) / horizon_row
        top = np.asarray(_SKY_TOP, dtype=np.float64)
        bottom = np.asarray(_SKY_HORIZON, dtype=np.float64)
        colors = top + (bottom - top) * t[:, None]
        canvas[:horizon_row] = np.rint(colors).astype(np.uint8)[:, None, :]
    return canvas


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow without FreeType: fixed-size bitmap font
        return ImageFont.load_default()


def _draw_frame(scene: SceneSpec, spec: FrameRenderSpec, width: int, height: int) -> Image.Image:
    """Compose one frame as an RGB image."""
    pose = spec.pose
    fpx = (max(width, height) / 2.0) / math.tan(math.radians(pose.fov_deg) / 2.0)
    basis = _camera_basis(pose.heading_deg, pose.pitch_deg)
    origin = (pose.lat, pose.lon, pose.height_m)

    base = Image.fromarray(_background(width, height, fpx, pose.pitch_deg)).convert("RGBA")

    lat = np.asarray(scene.lat, dtype=np.float64).reshape(-1)
    lon = np.asarray(scene.lon, dtype=np.float64).reshape(-1)
    height_m = np.asarray(scene.height_m, dtype=np.float64).reshape(-1)
    n = lat.shape[0]
    track_cam = _to_camera(lat, lon, height_m, origin, basis)

    # Remaining track: translucent white over the whole line.
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    _draw_runs(
        ImageDraw.Draw(overlay),
        _polyline_runs(track_cam, 0, n - 1, fpx, width, height),
        (255, 255, 255, _TRACK_ALPHA),
    )
    base = Image.alpha_composite(base, overlay)

    draw = ImageDraw.Draw(base)
    # Travelled part 0..point_index, in the per-vertex colours or in the accent colour.
    colors = None if scene.colors_rgba is None else np.asarray(scene.colors_rgba, dtype=np.uint8)
    _draw_runs(draw, _polyline_runs(track_cam, 0, spec.point_index, fpx, width, height), _ACCENT + (255,), colors)

    # Marker: filled circle with a white outline.
    marker_cam = _to_camera([spec.marker_lat], [spec.marker_lon], [spec.marker_height_m], origin, basis)
    if marker_cam[0, 2] > _NEAR_M:
        mx, my = _project(marker_cam, fpx, width, height)[0]
        r = _MARKER_RADIUS_PX
        draw.ellipse([mx - r, my - r, mx + r, my + r], fill=_ACCENT + (255,), outline=(255, 255, 255, 255), width=2)

    small = _font(_LABEL_FONT_PX)
    # Place labels.
    if scene.labels:
        label_h = (
            np.zeros(len(scene.labels))
            if scene.label_heights_m is None
            else np.asarray(scene.label_heights_m, dtype=np.float64)
        )
        for label, h_m in zip(scene.labels, label_h, strict=True):
            cam = _to_camera([label.lat], [label.lon], [h_m], origin, basis)
            if cam[0, 2] <= _NEAR_M:
                continue
            x, y = _project(cam, fpx, width, height)[0]
            if 0 <= x < width and 0 <= y < height:
                draw.text(
                    (x + 4, y - 4),
                    label.name,
                    fill=(255, 255, 255, 255),
                    font=small,
                    stroke_width=1,
                    stroke_fill=(0, 0, 0, 255),
                )

    # Photo pins: small squares at the photo position (or at the track point if the photo has no GPS).
    enlarged = set(spec.visible_photos)
    for i, photo in enumerate(scene.photos):
        if photo.lat is not None and photo.lon is not None:
            p_lat, p_lon = photo.lat, photo.lon
        else:
            p_lat, p_lon = float(lat[photo.point_index]), float(lon[photo.point_index])
        if scene.photo_heights_m is not None:
            p_h = float(np.asarray(scene.photo_heights_m, dtype=np.float64)[i])
        else:
            p_h = float(height_m[photo.point_index])
        cam = _to_camera([p_lat], [p_lon], [p_h], origin, basis)
        if cam[0, 2] <= _NEAR_M:
            continue
        x, y = _project(cam, fpx, width, height)[0]
        r = _PIN_RADIUS_ENLARGED_PX if i in enlarged else _PIN_RADIUS_PX
        draw.rectangle([x - r, y - r, x + r, y + r], fill=(255, 255, 255, 255), outline=(20, 20, 20, 255))

    draw.text(
        (8, 8),
        f"FAKE #{spec.index} {pose.shot}",
        fill=(255, 255, 255, 255),
        font=_font(_TEXT_FONT_PX),
        stroke_width=1,
        stroke_fill=(0, 0, 0, 255),
    )
    return base.convert("RGB")
