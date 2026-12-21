"""camera/shots.py stub (WP-09). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from gpxflyover.config import CameraConfig
from gpxflyover.models import RigParams, Shot


@dataclass(slots=True)
class ShotContext:
    fps: int
    lat: np.ndarray  # (F,) smoothed target position per frame
    lon: np.ndarray
    target_h: np.ndarray  # (F,) surface height at the target + 2 m (renderer frame)
    heading_deg: np.ndarray  # (F,) smoothed direction of travel
    center_lat: float  # track bbox centre
    center_lon: float
    center_h: float  # median surface height along the track
    extent_m: float  # bbox diagonal of the track
    range_m: float  # chase range (auto or configured)
    aspect: float  # width / height
    cfg: CameraConfig


def auto_range_m(extent_m: float) -> float:
    """clamp(0.18 * extent_m, 250, 3000)."""
    raise NotImplementedError("WP-09")


def shot_rigs(shot: Shot, ctx: ShotContext, start: int, stop: int) -> list[RigParams]:
    """RigParams for frames start..stop-1 (may lie outside the shot's own range, for transitions)."""
    raise NotImplementedError("WP-09")
