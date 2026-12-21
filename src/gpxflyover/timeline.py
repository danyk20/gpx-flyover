"""Timeline: which track time every video frame shows (WP-08).

Pacing maps the track onto a progress axis ``u`` (time with compressed pauses, or distance). Photo holds freeze
``u`` for their video duration; the remaining frames share the movement evenly along the axis.
"""

from __future__ import annotations

import logging
from dataclasses import replace

import numpy as np

from gpxflyover.config import TimelineConfig, VideoConfig
from gpxflyover.models import Hold, Metrics, Phase, Timeline, Track

logger = logging.getLogger(__name__)

_MIN_MOVING_S = 1.0  # video seconds of movement that must remain after the holds
_DISTANCE_TIE_BREAK_M = 1e-6  # per point, makes the distance axis strictly increasing


def effective_axis(track: Track, metrics: Metrics, cfg: TimelineConfig) -> np.ndarray:
    """Strictly increasing progress axis u per point: time with pauses compressed (pacing="time") or distance.

    Units: s for pacing "time" (compressed pauses count as ``pause_factor`` of their real duration), m for
    pacing "distance" (plus a 1e-6 m per point tie-break).
    """
    n = len(track)
    if cfg.pacing == "distance":
        return np.asarray(metrics.dist_m, dtype=np.float64) + np.arange(n, dtype=np.float64) * _DISTANCE_TIE_BREAK_M
    dt = np.diff(np.asarray(track.t, dtype=np.float64))
    if cfg.compress_pauses:
        # dt[i - 1] is the interval ending at point i; scale it when point i is not moving.
        paused = ~np.asarray(metrics.moving, dtype=bool)[1:]
        dt = dt * np.where(paused, cfg.pause_factor, 1.0)
    return np.concatenate([[0.0], np.cumsum(dt)])


def _clipped_holds(holds: list[Hold] | None, t_end: float) -> list[Hold]:
    """Holds sorted by track time, with the track time clipped to [0, t_end]."""
    if not holds:
        return []
    ordered = sorted(holds, key=lambda h: h.track_time_s)
    return [replace(h, track_time_s=float(np.clip(h.track_time_s, 0.0, t_end))) for h in ordered]


def build_timeline(
    track: Track, metrics: Metrics, video: VideoConfig, cfg: TimelineConfig, holds: list[Hold] | None = None
) -> Timeline:
    """Map every video frame to a track time; holds freeze the track time for their duration.

    Raises ValueError when the holds leave less than 1 s of movement in the video.
    """
    fps = int(video.fps)
    n_frames = max(2, int(round(video.duration_s * fps)))
    tau = np.arange(n_frames, dtype=np.float64) / fps
    total_s = float(tau[-1])

    t = np.asarray(track.t, dtype=np.float64)
    clipped = _clipped_holds(holds, float(t[-1]))
    hold_total_s = float(sum(h.duration_s for h in clipped))
    moving_s = total_s - hold_total_s
    if moving_s < _MIN_MOVING_S:
        raise ValueError("photo holds leave less than 1 s of movement; reduce photos.hold_s or add duration")

    u_pts = effective_axis(track, metrics, cfg)
    u_end = float(u_pts[-1])

    knot_tau: list[float] = [0.0]
    knot_u: list[float] = [0.0]
    hold_start: list[float] = []
    cum = 0.0
    for hold in clipped:
        u_h = float(np.interp(hold.track_time_s, t, u_pts))
        s_k = u_h / u_end * moving_s + cum
        hold_start.append(s_k)
        knot_tau += [s_k, s_k + hold.duration_s]
        knot_u += [u_h, u_h]
        cum += hold.duration_s
    knot_tau.append(total_s)
    knot_u.append(u_end)

    u_f = np.interp(tau, np.asarray(knot_tau), np.asarray(knot_u))
    track_time = np.interp(u_f, u_pts, t)
    track_time[0] = 0.0
    track_time[-1] = t[-1]
    track_time = np.maximum.accumulate(track_time)

    starts = np.asarray(hold_start, dtype=np.float64)
    durations = np.asarray([h.duration_s for h in clipped], dtype=np.float64)
    in_hold = np.zeros(n_frames, dtype=bool)
    for s_k, d_k in zip(starts, durations, strict=True):
        in_hold |= (tau >= s_k) & (tau < s_k + d_k)
    phase = [Phase.HOLD if flag else Phase.MAIN for flag in in_hold]

    logger.debug("timeline: %d frames at %d fps, %d holds, %.2f s of holds", n_frames, fps, len(clipped), hold_total_s)
    return Timeline(
        fps=fps,
        n_frames=n_frames,
        video_time_s=tau,
        track_time_s=track_time,
        phase=phase,
        holds=clipped,
        hold_start_s=starts,
    )
