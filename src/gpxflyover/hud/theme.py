"""Theme construction, colour maps for the track gradient, and the rounded HUD panel."""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from gpxflyover.config import HudConfig
from gpxflyover.hud.base import RGBA, Theme
from gpxflyover.hud.fonts import resolve_font_paths
from gpxflyover.models import Metrics, Track

HR_ZONE_COLORS: dict[int, RGBA] = {
    0: (158, 158, 158, 255),
    1: (144, 164, 174, 255),
    2: (66, 165, 245, 255),
    3: (102, 187, 106, 255),
    4: (255, 167, 38, 255),
    5: (239, 83, 80, 255),
}
COLOR_STOPS: dict[str, list[tuple[float, tuple[int, int, int]]]] = {
    "speed": [
        (0, (49, 54, 149)),
        (0.25, (69, 117, 180)),
        (0.5, (116, 173, 209)),
        (0.65, (254, 224, 144)),
        (0.8, (253, 174, 97)),
        (1, (215, 48, 39)),
    ],
    "hr": [(0, (66, 165, 245)), (0.5, (102, 187, 106)), (0.75, (255, 167, 38)), (1, (239, 83, 80))],
    "grade": [(0, (33, 102, 172)), (0.5, (247, 247, 247)), (1, (178, 24, 43))],
    "elevation": [(0, (26, 152, 80)), (0.5, (254, 224, 139)), (1, (165, 0, 38))],
}
_NAN_COLOR: tuple[int, int, int, int] = (160, 160, 160, 255)
_REFERENCE_SHORT_SIDE = 1080
# Minimum colour span per track mode, in the metric's own units (m/s, bpm, %, m). Real variation wider than this is
# coloured as before; narrower variation (measurement noise) is stretched over this span instead of the full ramp.
_MIN_COLOR_SPAN: dict[str, float] = {"speed": 1.0, "hr": 10.0, "grade": 6.0, "elevation": 20.0}


def make_theme(cfg: HudConfig, width: int, height: int) -> Theme:
    """Theme with the resolved fonts and ``scale = min(width, height) / 1080``.

    Raises:
        ValueError: if width or height is not positive.
    """
    if width <= 0 or height <= 0:
        raise ValueError(f"video size must be positive, got {width}x{height}")
    regular, bold = resolve_font_paths(cfg.font_regular, cfg.font_bold)
    return Theme(
        font_regular=regular,
        font_bold=bold,
        scale=min(width, height) / _REFERENCE_SHORT_SIDE,
    )


def normalize_for_coloring(
    values: np.ndarray, lo_pct: float = 5.0, hi_pct: float = 95.0, symmetric: bool = False
) -> np.ndarray:
    """Percentile-robust scaling to [0, 1]; symmetric=True centres 0 at 0.5 (for grade); NaN stays NaN."""
    arr = np.asarray(values, dtype=np.float64)
    finite = arr[np.isfinite(arr)]
    out = np.full(arr.shape, np.nan, dtype=np.float64)
    if finite.size == 0:
        return out
    lo, hi = np.percentile(finite, [lo_pct, hi_pct])
    if hi - lo < 1e-9:
        out[np.isfinite(arr)] = 0.5
        return out
    if symmetric:
        m = max(abs(lo), abs(hi))
        scaled = (arr + m) / (2.0 * m)
    else:
        scaled = (arr - lo) / (hi - lo)
    result = np.clip(scaled, 0.0, 1.0)
    out[np.isfinite(arr)] = result[np.isfinite(arr)]
    return out


def _normalize_min_span(values: np.ndarray, min_span: float, symmetric: bool) -> np.ndarray:
    """Like normalize_for_coloring (5th/95th percentile), but the colour span is at least ``min_span``.

    A non-symmetric range narrower than ``min_span`` is widened symmetrically around its midpoint, so a near-constant
    track gets the middle of the ramp. A symmetric range uses half-width ``max(|lo|, |hi|, min_span / 2)``. When the
    5-95 % span already exceeds ``min_span`` the result equals normalize_for_coloring exactly.
    """
    arr = np.asarray(values, dtype=np.float64)
    finite_mask = np.isfinite(arr)
    out = np.full(arr.shape, np.nan, dtype=np.float64)
    if not np.any(finite_mask):
        return out
    lo, hi = np.percentile(arr[finite_mask], [5.0, 95.0])
    if symmetric:
        m = max(abs(lo), abs(hi), min_span / 2.0)
        scaled = (arr + m) / (2.0 * m)
    else:
        if hi - lo < min_span:
            mid = (lo + hi) / 2.0
            lo, hi = mid - min_span / 2.0, mid + min_span / 2.0
        scaled = (arr - lo) / (hi - lo)
    out[finite_mask] = np.clip(scaled, 0.0, 1.0)[finite_mask]
    return out


def colormap(values01: np.ndarray, name: str) -> np.ndarray:
    """(N, 4) uint8 RGBA from COLOR_STOPS[name]; NaN -> grey (160, 160, 160, 255)."""
    if name not in COLOR_STOPS:
        raise ValueError(f"unknown colour map {name!r}; expected one of {sorted(COLOR_STOPS)}")
    v = np.asarray(values01, dtype=np.float64).reshape(-1)
    nan = np.isnan(v)
    vv = np.clip(np.where(nan, 0.0, v), 0.0, 1.0)
    stops = COLOR_STOPS[name]
    positions = np.array([p for p, _ in stops], dtype=np.float64)
    out = np.empty((v.shape[0], 4), dtype=np.uint8)
    for channel in range(3):
        channel_values = np.array([rgb[channel] for _, rgb in stops], dtype=np.float64)
        out[:, channel] = np.rint(np.interp(vv, positions, channel_values)).astype(np.uint8)
    out[:, 3] = 255
    out[nan] = _NAN_COLOR
    return out


def track_colors(track: Track, metrics: Metrics, color_by: str) -> np.ndarray | None:
    """Per-vertex RGBA for SceneSpec.colors_rgba; None for "solid" or when the data is missing.

    Raises:
        ValueError: if ``color_by`` is not a known mode.
    """
    if color_by == "solid":
        return None
    symmetric = False
    if color_by == "speed":
        values = metrics.speed_mps
    elif color_by == "hr":
        values = track.sensors.get("hr")
    elif color_by == "grade":
        values = metrics.grade_pct
        symmetric = True
    elif color_by == "elevation":
        values = metrics.ele_m
    else:
        raise ValueError(f"unknown color_by {color_by!r}")
    if values is None or not np.any(np.isfinite(values)):
        return None
    scaled = _normalize_min_span(values, _MIN_COLOR_SPAN[color_by], symmetric)
    return colormap(scaled, color_by)


def rounded_panel(
    size: tuple[int, int], theme: Theme, radius: int | None = None, fill: RGBA | None = None
) -> Image.Image:
    """RGBA panel with rounded corners and a soft drop shadow (shadow drawn inside the size).

    The panel is drawn over the shadow (replacing it), so a translucent panel does not show the shadow through.
    """
    width, height = size
    m = theme.px(6)
    corner = theme.px(radius if radius is not None else theme.corner_radius)
    shadow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(shadow_layer).rounded_rectangle(
        (m, m + theme.px(2), width - m, height - m + theme.px(2)), radius=corner, fill=theme.shadow
    )
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(theme.px(5)))
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    canvas = Image.alpha_composite(canvas, shadow_layer)
    ImageDraw.Draw(canvas).rounded_rectangle((m, m, width - m, height - m), radius=corner, fill=fill or theme.panel)
    return canvas
