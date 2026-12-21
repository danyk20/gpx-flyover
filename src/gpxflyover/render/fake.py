"""render/fake.py stub (WP-14). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np

from gpxflyover.models import FrameRenderSpec, RenderStats, SceneSpec
from gpxflyover.render.base import Renderer


def default_height_fn(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Deterministic smooth hills: 500 + 80 * sin(lat * 900) * cos(lon * 700), in m."""
    raise NotImplementedError("WP-14")


class FakeRenderer(Renderer):
    def __init__(
        self, width: int, height: int, height_fn: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None
    ) -> None:
        raise NotImplementedError("WP-14")

    def open(self) -> None:
        raise NotImplementedError("WP-14")

    def close(self) -> None:
        raise NotImplementedError("WP-14")

    def sample_heights(self, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
        raise NotImplementedError("WP-14")

    def load_scene(self, scene: SceneSpec) -> None:
        raise NotImplementedError("WP-14")

    def render_frame(self, spec: FrameRenderSpec, out_path: Path) -> RenderStats:
        raise NotImplementedError("WP-14")

    def attribution(self) -> list[str]:
        raise NotImplementedError("WP-14")
