"""render/cesium/renderer.py stub (WP-06). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from gpxflyover.config import LightingConfig, RendererConfig, TrackStyleConfig
from gpxflyover.models import FrameRenderSpec, RenderStats, SceneSpec
from gpxflyover.render.base import Renderer


class CesiumRenderer(Renderer):
    def __init__(
        self,
        renderer: RendererConfig,
        lighting: LightingConfig,
        track_style: TrackStyleConfig,
        width: int,
        height: int,
        cache_dir: Path,
        jpeg_quality: int = 92,
    ) -> None:
        raise NotImplementedError("WP-06")

    def webgl_info(self) -> dict[str, str]:  # {"vendor", "renderer", "cesiumVersion"} after open()
        raise NotImplementedError("WP-06")

    def open(self) -> None:
        raise NotImplementedError("WP-06")

    def close(self) -> None:
        raise NotImplementedError("WP-06")

    def sample_heights(self, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
        raise NotImplementedError("WP-06")

    def load_scene(self, scene: SceneSpec) -> None:
        raise NotImplementedError("WP-06")

    def render_frame(self, spec: FrameRenderSpec, out_path: Path) -> RenderStats:
        raise NotImplementedError("WP-06")

    def attribution(self) -> list[str]:
        raise NotImplementedError("WP-06")
