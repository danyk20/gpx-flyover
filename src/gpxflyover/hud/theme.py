"""hud/theme.py stub (WP-04). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

import numpy as np
from PIL import Image

from gpxflyover.config import HudConfig
from gpxflyover.hud.base import RGBA, Theme
from gpxflyover.models import Metrics, Track

HR_ZONE_COLORS: dict[int, RGBA] = {}
COLOR_STOPS: dict[str, list[tuple[float, tuple[int, int, int]]]] = {}  # "speed", "hr", "grade", "elevation"


def make_theme(cfg: HudConfig, width: int, height: int) -> Theme:
    raise NotImplementedError("WP-04")


def normalize_for_coloring(
    values: np.ndarray, lo_pct: float = 5.0, hi_pct: float = 95.0, symmetric: bool = False
) -> np.ndarray:
    """Percentile-robust scaling to [0, 1]; symmetric=True centres 0 at 0.5 (for grade); NaN stays NaN."""
    raise NotImplementedError("WP-04")


def colormap(values01: np.ndarray, name: str) -> np.ndarray:
    """(N, 4) uint8 RGBA from COLOR_STOPS[name]; NaN -> grey (160, 160, 160, 255)."""
    raise NotImplementedError("WP-04")


def track_colors(track: Track, metrics: Metrics, color_by: str) -> np.ndarray | None:
    """Per-vertex RGBA for SceneSpec.colors_rgba; None for "solid" or when the data is missing."""
    raise NotImplementedError("WP-04")


def rounded_panel(
    size: tuple[int, int], theme: Theme, radius: int | None = None, fill: RGBA | None = None
) -> Image.Image:
    """RGBA panel with rounded corners and a soft drop shadow (shadow drawn inside the size)."""
    raise NotImplementedError("WP-04")
