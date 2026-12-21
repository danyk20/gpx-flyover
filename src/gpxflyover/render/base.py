"""Renderer contract. Owned by the orchestrator."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Protocol

import numpy as np

from gpxflyover.models import FrameRenderSpec, RenderStats, SceneSpec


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

    @abstractmethod
    def load_scene(self, scene: SceneSpec) -> None:
        """Upload the track, labels and photo pins. Called once, after open()."""

    @abstractmethod
    def render_frame(self, spec: FrameRenderSpec, out_path: Path) -> RenderStats:
        """Render one frame and write it atomically (tmp file + rename) to out_path (.jpg or .png)."""

    def attribution(self) -> list[str]:
        """Credit strings of the data sources currently shown (for logs and README)."""
        return []
