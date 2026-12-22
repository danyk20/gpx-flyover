"""Renderer contract. Owned by the orchestrator."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Literal, Protocol

import numpy as np

from gpxflyover.models import FrameRenderSpec, RenderStats, SceneSpec

GroundSource = Literal["swisstopo", "world"]  # bare-ground models of Renderer.sample_ground_heights


class HeightSampler(Protocol):
    def __call__(self, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
        """Surface heights in m (renderer height frame) for 1-D lat/lon arrays in degrees.
        Same shape as the input; never NaN (failed samples are filled from neighbours)."""
        ...


class Renderer(ABC):
    """Lifecycle: open() -> sample_heights()* -> load_scene() -> render_frame()* -> close()."""

    width: int
    height: int

    def __enter__(self) -> Renderer:
        self.open()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @abstractmethod
    def open(self) -> None:
        """Start the engine (browser, page, viewer). Idempotent."""

    @abstractmethod
    def close(self) -> None:
        """Release all resources. Safe to call twice."""

    @abstractmethod
    def sample_heights(self, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
        """See HeightSampler. Batches internally; may be called before load_scene()."""

    def sample_ground_heights(self, lat: np.ndarray, lon: np.ndarray, source: GroundSource) -> np.ndarray | None:
        """Heights (m) of a bare-ground terrain model, for a surface that holds tree crowns and roofs (google3d).

        source "swisstopo": swissALTI3D (Switzerland, about mean sea level); "world": Cesium World Terrain
        (ellipsoidal). In the model's own vertical frame, so the caller lines them up with sample_heights. None when
        the renderer cannot sample the model, as this default answers: a terrain renderer's surface is bare ground.
        """
        return None

    @abstractmethod
    def load_scene(self, scene: SceneSpec) -> None:
        """Upload the track, labels and photo pins. Called once, after open()."""

    @abstractmethod
    def render_frame(self, spec: FrameRenderSpec, out_path: Path) -> RenderStats:
        """Render one frame and write it atomically (tmp file + rename) to out_path (.jpg or .png)."""

    def attribution(self) -> list[str]:
        """Credit strings of the data sources currently shown (for logs and README)."""
        return []
