"""ElevationProfileWidget (WP-11): elevation area chart that fills with the accent colour as the athlete progresses."""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from gpxflyover.hud.base import RGBA, HudContext, Widget
from gpxflyover.hud.fonts import get_font
from gpxflyover.hud.theme import rounded_panel
from gpxflyover.hud.units import format_distance, format_elevation
from gpxflyover.models import FrameState

_SS = 2  # supersampling factor for curves and outlines
_HEADROOM = 0.85  # the highest point reaches 85 % of the plot height
_MIN_RANGE_M = 10.0  # minimum elevation range shown, centred on the mean
_INSET_PX = 14
_REST_FILL_ALPHA = 90
_PROGRESS_FILL_ALPHA = 200
_OUTLINE_ALPHA = 200
_OUTLINE_PX = 2
_CURSOR_ALPHA = 160
_CURSOR_PX = 2
_DOT_RADIUS_PX = 6
_LABEL_PX = 16
_LABEL_STROKE_PX = 2  # outline of the axis labels, in the panel colour (scaled like other sizes)
_CURRENT_PX = 18
_WHITE: RGBA = (255, 255, 255, 255)


def _text_size(draw: ImageDraw.ImageDraw, text: str, font: object, stroke_width: int = 0) -> tuple[int, int]:
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_width)  # type: ignore[arg-type]
    return int(right - left), int(bottom - top)


class ElevationProfileWidget(Widget):
    """Elevation profile with progress marker. Disabled (draws nothing) when the track has no elevation."""

    name = "elevation"

    enabled: bool = False  # set by prepare(): False when the track has no finite elevation
    _ctx: HudContext | None = None
    _base: Image.Image | None = None
    _progress: Image.Image | None = None
    _axis: Image.Image | None = None  # max/min/distance labels, drawn over the fill in draw()
    _total_m: float = 0.0
    _emin: float = 0.0
    _emax: float = 1.0
    _x0: float = 0.0
    _y_top: float = 0.0
    _y_bottom: float = 0.0
    _plot_w: float = 1.0
    _plot_h: float = 1.0
    _col_x: np.ndarray = np.zeros(0)  # box-local pixel columns of the curve
    _col_y: np.ndarray = np.zeros(0)  # box-local pixel y of the curve at each column

    # ------------------------------------------------------------------ geometry
    def _x_of(self, dist_m: float) -> float:
        return self._x0 + dist_m / self._total_m * self._plot_w

    def _y_of(self, ele_m: float) -> float:
        span = self._emax - self._emin
        return self._y_bottom - (ele_m - self._emin) / span * self._plot_h * _HEADROOM

    def _curve_layer(self, fill: RGBA, line: RGBA) -> Image.Image:
        """Area under the curve plus its top outline, drawn at _SS times resolution and downscaled."""
        bw, bh = self.box.w, self.box.h
        layer = Image.new("RGBA", (bw * _SS, bh * _SS), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        top = [(float(x) * _SS, float(y) * _SS) for x, y in zip(self._col_x, self._col_y, strict=True)]
        bottom_right = (float(self._col_x[-1]) * _SS, self._y_bottom * _SS)
        bottom_left = (float(self._col_x[0]) * _SS, self._y_bottom * _SS)
        draw.polygon([*top, bottom_right, bottom_left], fill=fill)
        assert self._ctx is not None
        draw.line(top, fill=line, width=self._ctx.theme.px(_OUTLINE_PX) * _SS, joint="curve")
        return layer.resize((bw, bh), Image.Resampling.LANCZOS)

    # ------------------------------------------------------------------ Widget API
    def prepare(self, ctx: HudContext) -> None:
        self._ctx = ctx
        theme = ctx.theme
        ele = np.asarray(ctx.metrics.ele_m, dtype=np.float64)
        dist = np.asarray(ctx.metrics.dist_m, dtype=np.float64)
        ok = np.isfinite(ele) & np.isfinite(dist)
        total = float(np.max(dist)) if dist.size else 0.0
        if int(np.count_nonzero(ok)) < 2 or total <= 0.0:
            self.enabled = False
            self._base = None
            self._progress = None
            self._axis = None
            return
        self.enabled = True
        self._total_m = total
        d_ok = dist[ok]
        e_ok = ele[ok]
        data_min = float(e_ok.min())
        data_max = float(e_ok.max())
        emin, emax = data_min, data_max
        if emax - emin < _MIN_RANGE_M:
            mid = float(e_ok.mean())
            emin, emax = mid - _MIN_RANGE_M / 2.0, mid + _MIN_RANGE_M / 2.0
        self._emin, self._emax = emin, emax

        bw, bh = self.box.w, self.box.h
        inset = theme.px(_INSET_PX)
        self._x0 = float(inset)
        self._y_top = float(inset)
        self._plot_w = float(max(1, bw - 2 * inset))
        self._plot_h = float(max(1, bh - 2 * inset))
        self._y_bottom = self._y_top + self._plot_h

        # One sample per supersampled pixel column (box-local coordinates).
        u = np.linspace(0.0, self._plot_w, int(round(self._plot_w)) * _SS + 1)
        sample_d = u / self._plot_w * total
        sample_e = np.interp(sample_d, d_ok, e_ok)
        self._col_x = self._x0 + u
        self._col_y = self._y_bottom - (sample_e - emin) / (emax - emin) * self._plot_h * _HEADROOM

        # Static base: panel, rest area and outline.
        base = rounded_panel((bw, bh), theme)
        base = Image.alpha_composite(
            base, self._curve_layer((*theme.track_rest[:3], _REST_FILL_ALPHA), (*_WHITE[:3], _OUTLINE_ALPHA))
        )
        axis = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        draw = ImageDraw.Draw(axis)
        font = get_font(theme.font_regular, theme.px(_LABEL_PX))
        stroke = theme.px(_LABEL_STROKE_PX)
        stroke_fill = (*theme.panel[:3], 255)
        max_v, max_u = format_elevation(data_max, ctx.units)
        min_v, min_u = format_elevation(data_min, ctx.units)
        dist_v, dist_u = format_distance(total, ctx.units)
        margin = theme.px(8)
        max_text = f"{max_v} {max_u}"
        draw.text(
            (self._x0 + margin, self._y_top + theme.px(4)),
            max_text,
            font=font,
            fill=theme.muted,
            stroke_width=stroke,
            stroke_fill=stroke_fill,
        )
        min_text = f"{min_v} {min_u}"
        _, min_h = _text_size(draw, min_text, font, stroke)
        draw.text(
            (self._x0 + margin, self._y_bottom - min_h - theme.px(4)),
            min_text,
            font=font,
            fill=theme.muted,
            stroke_width=stroke,
            stroke_fill=stroke_fill,
        )
        dist_text = f"{dist_v} {dist_u}"
        dist_w, dist_h = _text_size(draw, dist_text, font, stroke)
        draw.text(
            (bw - inset - margin - dist_w, bh - inset - dist_h - theme.px(2)),
            dist_text,
            font=font,
            fill=theme.muted,
            stroke_width=stroke,
            stroke_fill=stroke_fill,
        )
        self._base = base
        self._axis = axis

        # Progress layer: same area and outline in the accent colour, no panel.
        accent = theme.accent
        self._progress = self._curve_layer(
            (*accent[:3], _PROGRESS_FILL_ALPHA),
            (*accent[:3], 255),
        )

    def draw(self, canvas: Image.Image, state: FrameState) -> None:
        if not self.enabled or self._ctx is None or self._base is None or self._progress is None:
            return
        ctx = self._ctx
        theme = ctx.theme
        bx, by = self.box.x, self.box.y
        bw, bh = self.box.w, self.box.h

        canvas.alpha_composite(self._base, dest=(bx, by))
        xp = float(np.clip(self._x_of(state.dist_m), self._x0, self._x0 + self._plot_w))
        xp_px = int(round(xp))
        if xp_px > 0:
            canvas.alpha_composite(self._progress.crop((0, 0, xp_px, bh)), dest=(bx, by))

        overlay = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.line(
            [(xp, self._y_top), (xp, self._y_bottom)],
            fill=(255, 255, 255, _CURSOR_ALPHA),
            width=theme.px(_CURSOR_PX),
        )
        if np.isfinite(state.ele_m):
            yd = self._y_of(float(state.ele_m))
        else:
            yd = float(np.interp(xp, self._col_x, self._col_y))
        yd = float(np.clip(yd, self._y_top, self._y_bottom))
        r = theme.px(_DOT_RADIUS_PX)
        draw.ellipse(
            [xp - r, yd - r, xp + r, yd + r],
            fill=theme.accent,
            outline=_WHITE,
            width=theme.px(_OUTLINE_PX),
        )
        if np.isfinite(state.ele_m):
            font = get_font(theme.font_bold, theme.px(_CURRENT_PX))
            value, unit = format_elevation(float(state.ele_m), ctx.units)
            text = f"{value} {unit}"
            tw, th = _text_size(draw, text, font)
            tx = xp + r + theme.px(8)
            if tx + tw > bw - theme.px(4):
                tx = xp - r - theme.px(8) - tw
            ty = float(np.clip(yd - th / 2.0, 0.0, max(0.0, bh - th)))
            draw.text((tx, ty), text, font=font, fill=theme.text)
        canvas.alpha_composite(overlay, dest=(bx, by))
        # Axis labels last, so the fill and the position line never cover them.
        if self._axis is not None:
            canvas.alpha_composite(self._axis, dest=(bx, by))
