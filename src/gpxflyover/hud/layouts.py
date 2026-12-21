"""hud/layouts.py stub (WP-16). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from gpxflyover.hud.base import Box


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


LAYOUTS: dict[str, LayoutSpec] = {}  # "landscape", "vertical", "square"


def layout_for(format_name: str) -> LayoutSpec:
    raise NotImplementedError("WP-16")


def to_pixels(box: tuple[float, float, float, float], width: int, height: int) -> Box:
    raise NotImplementedError("WP-16")
