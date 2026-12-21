"""camera/occlusion.py stub (WP-15). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

import numpy as np

from gpxflyover.render.base import HeightSampler


def avoid_occlusion(
    cam_lat: np.ndarray,
    cam_lon: np.ndarray,
    cam_h: np.ndarray,
    tgt_lat: np.ndarray,
    tgt_lon: np.ndarray,
    tgt_h: np.ndarray,
    sampler: HeightSampler,
    fps: int,
    samples: int = 6,
    margin_m: float = 15.0,
    stride: int = 3,
) -> np.ndarray:
    """Camera heights raised (smoothly) so the line of sight to the target clears the surface by margin_m."""
    raise NotImplementedError("WP-15")
