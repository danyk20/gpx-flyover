"""processing/metrics.py stub (WP-07). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

import numpy as np

from gpxflyover.config import MetricsConfig
from gpxflyover.models import Metrics, Track


def detect_moving(t: np.ndarray, speed_mps: np.ndarray, moving_speed_kmh: float, min_pause_s: float) -> np.ndarray:
    """Bool per point: False inside stretches slower than moving_speed_kmh lasting >= min_pause_s."""
    raise NotImplementedError("WP-07")


def compute_metrics(track: Track, cfg: MetricsConfig) -> Metrics:
    """Distance, speed, smoothed elevation, gain/loss, grade, vertical speed, heading, moving flags, summary."""
    raise NotImplementedError("WP-07")
