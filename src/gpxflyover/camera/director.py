"""camera/director.py stub (WP-15). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

import numpy as np

from gpxflyover.config import CameraConfig
from gpxflyover.models import Shot, ShotType

SHOT_WEIGHTS: dict[ShotType, float] = {
    ShotType.CHASE: 0.40,
    ShotType.SIDE: 0.20,
    ShotType.FRONT: 0.10,
    ShotType.ORBIT: 0.15,
    ShotType.OVERVIEW: 0.15,
}


def curvature_deg_per_s(heading_deg: np.ndarray, fps: int) -> np.ndarray:
    """|d heading / dt| per frame in deg per video second, smoothed over 1 s."""
    raise NotImplementedError("WP-15")


def make_shot_list(
    n_frames: int, fps: int, cfg: CameraConfig, heading_deg: np.ndarray, hold_ranges: list[tuple[int, int]]
) -> list[Shot]:
    """Deterministic (cfg.seed) shot sequence covering frames [0, n_frames) without gaps or overlaps."""
    raise NotImplementedError("WP-15")
