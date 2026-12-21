"""frames.py stub (WP-08). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

import numpy as np

from gpxflyover.models import FrameState, Metrics, Timeline, Track


def interpolate_at(t: np.ndarray, values: np.ndarray, tq: np.ndarray, max_gap_s: float = 10.0) -> np.ndarray:
    """np.interp that respects NaN: a NaN neighbour is replaced by the nearest valid sample within
    max_gap_s, else NaN."""
    raise NotImplementedError("WP-08")


def build_frame_states(
    track: Track, metrics: Metrics, timeline: Timeline, photo_display_s: float = 3.5, fade_s: float = 0.3
) -> list[FrameState]:
    """One FrameState per video frame (telemetry interpolated at the frame's track time, photo card state)."""
    raise NotImplementedError("WP-08")
