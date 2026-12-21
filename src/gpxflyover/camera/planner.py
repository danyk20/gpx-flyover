"""camera/planner.py stub (WP-09). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

import numpy as np

from gpxflyover.config import CameraConfig
from gpxflyover.models import CameraPose, FrameState, Shot
from gpxflyover.render.base import HeightSampler


def path_heading(
    lat: np.ndarray, lon: np.ndarray, fps: int, cfg: CameraConfig, moving: np.ndarray | None = None
) -> np.ndarray:
    """Smoothed direction of travel per frame (deg); frames that do not move keep the previous heading."""
    raise NotImplementedError("WP-09")


def enforce_clearance(
    cam_lat: np.ndarray,
    cam_lon: np.ndarray,
    cam_h: np.ndarray,
    sampler: HeightSampler,
    min_clearance_m: float,
    fps: int,
    stride: int = 1,
) -> np.ndarray:
    """Camera heights raised (smoothly, never lowered) to stay min_clearance_m above the surface."""
    raise NotImplementedError("WP-09")


def plan_camera(
    frames: list[FrameState],
    cfg: CameraConfig,
    sampler: HeightSampler,
    width: int,
    height: int,
    shots: list[Shot] | None = None,
) -> list[CameraPose]:
    """Per-frame camera poses: shots -> blended rigs -> positions -> clearance -> occlusion -> look angles."""
    raise NotImplementedError("WP-09")
