"""timeline.py stub (WP-08). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

import numpy as np

from gpxflyover.config import TimelineConfig, VideoConfig
from gpxflyover.models import Hold, Metrics, Timeline, Track


def effective_axis(track: Track, metrics: Metrics, cfg: TimelineConfig) -> np.ndarray:
    """Strictly increasing progress axis u per point: time with pauses compressed (pacing="time") or distance."""
    raise NotImplementedError("WP-08")


def build_timeline(
    track: Track, metrics: Metrics, video: VideoConfig, cfg: TimelineConfig, holds: list[Hold] | None = None
) -> Timeline:
    """Map every video frame to a track time; holds freeze the track time for their duration."""
    raise NotImplementedError("WP-08")
