"""HUD layouts for the three video formats (WP-16).

Boxes are fractions (x, y, w, h) of the frame width and height. `attribution_zone` is kept free of HUD pixels so the
map credits stay visible; no placement box may intersect it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from gpxflyover.hud.base import Box

_DEBUG_BOX: tuple[float, float, float, float] = (0.35, 0.005, 0.30, 0.04)


@dataclass(frozen=True, slots=True)
class WidgetPlacement:
    widget: str  # key of compositor.WIDGETS
    box: tuple[float, float, float, float]  # x, y, w, h as fractions of width/height
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LayoutSpec:
    name: str
    placements: tuple[WidgetPlacement, ...]
    attribution_zone: tuple[float, float, float, float]  # kept free for the captured map credits


LAYOUTS: dict[str, LayoutSpec] = {
    "landscape": LayoutSpec(
        name="landscape",
        placements=(
            WidgetPlacement("title", (0.025, 0.035, 0.45, 0.10)),
            WidgetPlacement("minimap", (0.815, 0.04, 0.16, 0.285)),
            WidgetPlacement("stats", (0.025, 0.16, 0.20, 0.50), {"columns": 2}),
            WidgetPlacement("elevation", (0.44, 0.80, 0.535, 0.165)),
            WidgetPlacement("photo", (0.56, 0.35, 0.40, 0.42)),
            WidgetPlacement("debug", _DEBUG_BOX),
        ),
        attribution_zone=(0.0, 0.855, 0.43, 0.145),
    ),
    "vertical": LayoutSpec(
        name="vertical",
        placements=(
            WidgetPlacement("title", (0.05, 0.03, 0.62, 0.07)),
            WidgetPlacement("minimap", (0.70, 0.03, 0.26, 0.146)),
            WidgetPlacement("stats", (0.04, 0.65, 0.92, 0.15), {"columns": 4}),
            WidgetPlacement("elevation", (0.04, 0.81, 0.92, 0.10)),
            WidgetPlacement("photo", (0.08, 0.22, 0.84, 0.32)),
            WidgetPlacement("debug", _DEBUG_BOX),
        ),
        attribution_zone=(0.0, 0.915, 1.0, 0.085),
    ),
    "square": LayoutSpec(
        name="square",
        placements=(
            WidgetPlacement("title", (0.04, 0.035, 0.60, 0.09)),
            WidgetPlacement("minimap", (0.74, 0.035, 0.22, 0.22)),
            WidgetPlacement("stats", (0.04, 0.625, 0.92, 0.10), {"columns": 4, "max_keys": 4}),
            WidgetPlacement("elevation", (0.04, 0.735, 0.92, 0.11)),
            WidgetPlacement("photo", (0.20, 0.27, 0.60, 0.34)),
            WidgetPlacement("debug", _DEBUG_BOX),
        ),
        attribution_zone=(0.0, 0.855, 1.0, 0.145),
    ),
}


def layout_for(format_name: str) -> LayoutSpec:
    """Layout for "landscape", "vertical" or "square". Raises KeyError listing the valid names otherwise."""
    try:
        return LAYOUTS[format_name]
    except KeyError:
        valid = ", ".join(sorted(LAYOUTS))
        raise KeyError(f"unknown video format {format_name!r}; valid formats: {valid}") from None


def to_pixels(box: tuple[float, float, float, float], width: int, height: int) -> Box:
    """Fractional box to pixels: Box(round(x*W), round(y*H), round(w*W), round(h*H))."""
    x, y, w, h = box
    return Box(round(x * width), round(y * height), round(w * width), round(h * height))
