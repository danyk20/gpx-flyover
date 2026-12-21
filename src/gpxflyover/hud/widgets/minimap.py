"""MinimapWidget (WP-11): whole route in a box, travelled part in the accent colour, current position marked."""

from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw

from gpxflyover.geo import local_xy_m
from gpxflyover.hud.base import RGBA, HudContext, Widget
from gpxflyover.hud.fonts import get_font
from gpxflyover.hud.theme import rounded_panel
from gpxflyover.models import FrameState

_SS = 2  # supersampling factor for the route, markers and arrow
_MAX_POINTS = 3000  # route vertices drawn per frame at most
_PAD_PX = 16
_ROUTE_PX = 3
_TRAVELLED_PX = 4
_START_RADIUS_PX = 4
_PHOTO_RADIUS_PX = 4
_HALO_RADIUS_PX = 10
_HALO_ALPHA = 90
_DOT_RADIUS_PX = 5
_NORTH_PX = 14
_WHITE: RGBA = (255, 255, 255, 255)


class MinimapWidget(Widget):
    """Minimap of the track with position marker. The whole route is fitted into the box, aspect ratio kept."""

    name = "minimap"

    enabled: bool = False
    _ctx: HudContext | None = None
    _base: Image.Image | None = None
    _points: np.ndarray = np.zeros((0, 2))  # (N, 2) box-local pixel coordinates of the track points
    _lat0: float = 0.0
    _lon0: float = 0.0
    _cx_m: float = 0.0
    _cy_m: float = 0.0
    _scale: float = 1.0  # px per metre

    # ------------------------------------------------------------------ projection
    def _project(self, lat: float, lon: float) -> np.ndarray:
        """Box-local pixel (x, y) of a WGS84 position (y grows downwards, north is up)."""
        x_m, y_m = local_xy_m(lat, lon, self._lat0, self._lon0)
        px = self.box.w / 2.0 + (float(x_m) - self._cx_m) * self._scale
        py = self.box.h / 2.0 - (float(y_m) - self._cy_m) * self._scale
        return np.array([px, py], dtype=np.float64)

    @staticmethod
    def _stride_indices(last: int) -> np.ndarray:
        """Indices 0..last (inclusive), at most about _MAX_POINTS of them, always including `last`."""
        stride = max(1, math.ceil((last + 1) / _MAX_POINTS))
        idx = np.arange(0, last + 1, stride)
        if idx[-1] != last:
            idx = np.append(idx, last)
        return idx

    # ------------------------------------------------------------------ Widget API
    def prepare(self, ctx: HudContext) -> None:
        self._ctx = ctx
        theme = ctx.theme
        lat = np.asarray(ctx.track.lat, dtype=np.float64)
        lon = np.asarray(ctx.track.lon, dtype=np.float64)
        if lat.size == 0 or not (np.all(np.isfinite(lat)) and np.all(np.isfinite(lon))):
            self.enabled = False
            self._base = None
            return
        self.enabled = True
        bw, bh = self.box.w, self.box.h

        min_lat, max_lat = float(lat.min()), float(lat.max())
        min_lon, max_lon = float(lon.min()), float(lon.max())
        self._lat0 = (min_lat + max_lat) / 2.0
        self._lon0 = (min_lon + max_lon) / 2.0
        x_m, y_m = local_xy_m(lat, lon, self._lat0, self._lon0)
        x_m = np.asarray(x_m, dtype=np.float64)
        y_m = np.asarray(y_m, dtype=np.float64)
        span_x = float(x_m.max() - x_m.min())
        span_y = float(y_m.max() - y_m.min())
        self._cx_m = (float(x_m.max()) + float(x_m.min())) / 2.0
        self._cy_m = (float(y_m.max()) + float(y_m.min())) / 2.0

        pad = theme.px(_PAD_PX)
        avail_w = max(1.0, bw - 2.0 * pad)
        avail_h = max(1.0, bh - 2.0 * pad)
        candidates = []
        if span_x > 0:
            candidates.append(avail_w / span_x)
        if span_y > 0:
            candidates.append(avail_h / span_y)
        self._scale = min(candidates) if candidates else 1.0

        self._points = np.column_stack(
            [bw / 2.0 + (x_m - self._cx_m) * self._scale, bh / 2.0 - (y_m - self._cy_m) * self._scale]
        )

        # Static base: panel, full route, start dot, photo dots (supersampled) and north arrow with its label.
        layer = Image.new("RGBA", (bw * _SS, bh * _SS), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        idx = self._stride_indices(len(self._points) - 1)
        route = self._points[idx] * _SS
        route_rgba = theme.track_rest
        if len(route) >= 2:
            draw.line(
                [tuple(p) for p in route.tolist()],
                fill=route_rgba,
                width=theme.px(_ROUTE_PX) * _SS,
                joint="curve",
            )
        _dot(draw, self._points[0] * _SS, theme.px(_START_RADIUS_PX) * _SS, _WHITE)
        for photo in ctx.photos:
            pi = int(np.clip(photo.point_index, 0, len(self._points) - 1))
            _dot(draw, self._points[pi] * _SS, theme.px(_PHOTO_RADIUS_PX) * _SS, _WHITE)

        font = get_font(theme.font_regular, theme.px(_NORTH_PX))
        label_layer = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        label_draw = ImageDraw.Draw(label_layer)
        left, top, right, bottom = label_draw.textbbox((0, 0), "N", font=font)
        label_w, label_h = int(right - left), int(bottom - top)
        margin = theme.px(14)
        label_x = bw - margin - label_w
        label_y = theme.px(10)
        label_draw.text((label_x, label_y), "N", font=font, fill=theme.muted)
        # North arrow: triangle under the letter, centred on it.
        arrow_cx = (label_x + label_w / 2.0) * _SS
        tip_y = (label_y + label_h + theme.px(4)) * _SS
        base_y = tip_y + theme.px(12) * _SS
        half_w = theme.px(5) * _SS
        draw.polygon(
            [(arrow_cx, tip_y), (arrow_cx - half_w, base_y), (arrow_cx + half_w, base_y)],
            fill=theme.muted,
        )

        panel = rounded_panel((bw, bh), theme)
        layer_small = layer.resize((bw, bh), Image.Resampling.LANCZOS)
        self._base = Image.alpha_composite(Image.alpha_composite(panel, layer_small), label_layer)

    def draw(self, canvas: Image.Image, state: FrameState) -> None:
        if not self.enabled or self._ctx is None or self._base is None:
            return
        theme = self._ctx.theme
        bx, by = self.box.x, self.box.y
        bw, bh = self.box.w, self.box.h
        canvas.alpha_composite(self._base, dest=(bx, by))

        last = int(np.clip(state.point_index, 0, len(self._points) - 1))
        idx = self._stride_indices(last)
        cur = self._project(state.lat, state.lon)
        travelled = np.vstack([self._points[idx], cur[None, :]])

        layer = Image.new("RGBA", (bw * _SS, bh * _SS), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        if len(travelled) >= 2:
            draw.line(
                [tuple(p) for p in (travelled * _SS).tolist()],
                fill=(*theme.accent[:3], 255),
                width=theme.px(_TRAVELLED_PX) * _SS,
                joint="curve",
            )
        cx, cy = float(cur[0] * _SS), float(cur[1] * _SS)
        halo = theme.px(_HALO_RADIUS_PX) * _SS
        draw.ellipse(
            [cx - halo, cy - halo, cx + halo, cy + halo],
            fill=(*theme.accent[:3], _HALO_ALPHA),
        )
        radius = theme.px(_DOT_RADIUS_PX) * _SS
        draw.ellipse(
            [cx - radius, cy - radius, cx + radius, cy + radius],
            fill=theme.accent,
            outline=_WHITE,
            width=max(1, theme.px(1) * _SS),
        )
        overlay = layer.resize((bw, bh), Image.Resampling.LANCZOS)
        canvas.alpha_composite(overlay, dest=(bx, by))


def _dot(draw: ImageDraw.ImageDraw, centre: np.ndarray, radius: float, fill: RGBA) -> None:
    cx, cy = float(centre[0]), float(centre[1])
    draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=fill)
