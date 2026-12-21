"""Auto-director (WP-15): a deterministic, varied shot sequence for a flyover video.

Units: heading deg in [0, 360), curvature deg/s, time s, lengths in frames (video fps).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np

from gpxflyover.config import CameraConfig
from gpxflyover.geo import unwrap_deg
from gpxflyover.models import Shot, ShotType
from gpxflyover.smoothing import gaussian_smooth

SHOT_WEIGHTS: dict[ShotType, float] = {
    ShotType.CHASE: 0.40,
    ShotType.SIDE: 0.20,
    ShotType.FRONT: 0.10,
    ShotType.ORBIT: 0.15,
    ShotType.OVERVIEW: 0.15,
}

_LOG = logging.getLogger(__name__)
_TYPES: tuple[ShotType, ...] = tuple(SHOT_WEIGHTS)
_SHORT_VIDEO_S = 8.0  # shorter than this: one chase shot
_MEDIUM_EXTRA_S = 4.0  # shorter than 2 * shot_min_s + this: overview then chase
_MEDIUM_OVERVIEW_FRACTION = 0.25
_ESTABLISHING_MAX_S = 4.0
_ESTABLISHING_FRACTION = 0.20
_CLOSING_MIN_VIDEO_S = 20.0
_CLOSING_S = 3.0
_HOLD_MARGIN_S = 0.5
_TWISTY_DEG_PER_S = 25.0
_STRAIGHT_DEG_PER_S = 5.0
_ORBIT_FORCED_START_OFFSET = 20.0
_ORBIT_FORCED_PITCH = -28.0
_CLOSING_PITCH = -45.0


@dataclass(slots=True)
class _Draft:
    """Mutable shot used while the sequence is being built."""

    type: ShotType
    start: int
    end: int
    params: dict[str, float] = field(default_factory=dict)


def curvature_deg_per_s(heading_deg: np.ndarray, fps: int) -> np.ndarray:
    """|d heading / dt| per frame in deg per video second, smoothed over 1 s."""
    heading = np.asarray(heading_deg, dtype=np.float64)
    if heading.ndim != 1:
        raise ValueError("heading_deg must be 1-D")
    if fps < 1:
        raise ValueError(f"fps must be >= 1, got {fps}")
    if heading.size < 2:
        return np.zeros(heading.shape, dtype=np.float64)
    rate = np.abs(np.gradient(unwrap_deg(heading))) * fps
    return np.asarray(gaussian_smooth(rate, float(fps)), dtype=np.float64)


def _frames_of(seconds: float, fps: int) -> int:
    return max(1, int(round(seconds * fps)))


def _forced_drafts(n_frames: int, fps: int, hold_ranges: list[tuple[int, int]]) -> list[_Draft]:
    """Establishing overview, one orbit per photo hold, and a closing pull-out; sorted and non-overlapping."""
    duration_s = n_frames / fps
    establishing_end = _frames_of(min(_ESTABLISHING_MAX_S, _ESTABLISHING_FRACTION * duration_s), fps)
    establishing_end = min(establishing_end, n_frames)
    drafts = [_Draft(ShotType.OVERVIEW, 0, establishing_end)]
    cursor = establishing_end
    direction = 1.0
    margin = int(round(_HOLD_MARGIN_S * fps))
    for f0, f1 in sorted(hold_ranges):
        start = max(cursor, f0 - margin)
        end = min(n_frames, f1 + margin)
        if end <= start:
            continue
        params = {
            "start_offset": _ORBIT_FORCED_START_OFFSET,
            "pitch": _ORBIT_FORCED_PITCH,
            "direction": direction,
        }
        drafts.append(_Draft(ShotType.ORBIT, start, end, params))
        direction = -direction
        cursor = end
    if duration_s >= _CLOSING_MIN_VIDEO_S:
        start = max(cursor, n_frames - _frames_of(_CLOSING_S, fps))
        if n_frames > start:
            drafts.append(_Draft(ShotType.OVERVIEW, start, n_frames, {"pitch": _CLOSING_PITCH}))
    return drafts


def _choose_type(rng: np.random.Generator, previous: ShotType | None, mean_curv: float) -> ShotType:
    weights = np.array([SHOT_WEIGHTS[t] for t in _TYPES], dtype=np.float64)
    if previous is not None:
        weights[_TYPES.index(previous)] = 0.0
    if mean_curv > _TWISTY_DEG_PER_S:
        multipliers = {ShotType.CHASE: 1.5, ShotType.OVERVIEW: 1.5, ShotType.SIDE: 0.5, ShotType.FRONT: 0.5}
    elif mean_curv < _STRAIGHT_DEG_PER_S:
        multipliers = {ShotType.SIDE: 1.5, ShotType.FRONT: 1.5}
    else:
        multipliers = {}
    for kind, factor in multipliers.items():
        weights[_TYPES.index(kind)] *= factor
    weights /= weights.sum()
    return _TYPES[int(rng.choice(len(_TYPES), p=weights))]


def _unforced_params(rng: np.random.Generator, kind: ShotType) -> dict[str, float]:
    if kind is ShotType.CHASE:
        return {
            "heading_offset": round(float(rng.uniform(-20.0, 20.0)), 2),
            "pitch": round(float(rng.uniform(-40.0, -28.0)), 2),
        }
    if kind is ShotType.SIDE:
        return {"side": float(rng.choice([-1.0, 1.0]))}
    if kind is ShotType.ORBIT:
        return {
            "direction": float(rng.choice([-1.0, 1.0])),
            "start_offset": round(float(rng.uniform(15.0, 45.0)), 2),
        }
    if kind is ShotType.OVERVIEW:
        return {"pitch": round(float(rng.uniform(-55.0, -45.0)), 2)}
    return {}  # FRONT


def _fill_gap(
    out: list[_Draft],
    g0: int,
    g1: int,
    fps: int,
    cfg: CameraConfig,
    rng: np.random.Generator,
    curv: np.ndarray,
) -> None:
    """Append unforced shots covering [g0, g1) to `out` (the gap is at least one minimum shot long)."""
    min_frames = _frames_of(cfg.shot_min_s, fps)
    pos = g0
    while pos < g1:
        remaining = g1 - pos
        length = min(_frames_of(float(rng.uniform(cfg.shot_min_s, cfg.shot_max_s)), fps), remaining)
        if 0 < remaining - length < min_frames:
            length = remaining
        previous = out[-1].type if out else None
        mean_curv = float(np.mean(curv[pos : pos + length]))
        kind = _choose_type(rng, previous, mean_curv)
        out.append(_Draft(kind, pos, pos + length, _unforced_params(rng, kind)))
        pos += length


def make_shot_list(
    n_frames: int, fps: int, cfg: CameraConfig, heading_deg: np.ndarray, hold_ranges: list[tuple[int, int]]
) -> list[Shot]:
    """Deterministic (cfg.seed) shot sequence covering frames [0, n_frames) without gaps or overlaps.

    heading_deg: per-frame direction of travel (deg, length n_frames). hold_ranges: (f0, f1) frame
    ranges where the movement pauses for a photo. Videos shorter than 8 s get one chase shot (holds
    are ignored there).
    """
    if n_frames < 1:
        raise ValueError(f"n_frames must be >= 1, got {n_frames}")
    if fps < 1:
        raise ValueError(f"fps must be >= 1, got {fps}")
    heading = np.asarray(heading_deg, dtype=np.float64)
    if heading.shape != (n_frames,):
        raise ValueError(f"heading_deg must have shape ({n_frames},), got {heading.shape}")
    if not np.all(np.isfinite(heading)):
        raise ValueError("heading_deg must be finite")
    if cfg.shot_max_s < cfg.shot_min_s:
        raise ValueError("shot_max_s must be >= shot_min_s")
    for f0, f1 in hold_ranges:
        if f1 <= f0:
            raise ValueError(f"hold range ({f0}, {f1}) is empty")

    duration_s = n_frames / fps
    if duration_s < _SHORT_VIDEO_S:
        shots = [Shot(ShotType.CHASE, 0, n_frames)]
    elif duration_s < 2 * cfg.shot_min_s + _MEDIUM_EXTRA_S:
        split = min(max(1, int(round(_MEDIUM_OVERVIEW_FRACTION * n_frames))), n_frames - 1)
        shots = [Shot(ShotType.OVERVIEW, 0, split), Shot(ShotType.CHASE, split, n_frames)]
    else:
        shots = _full_sequence(n_frames, fps, cfg, heading, hold_ranges)

    _LOG.debug("auto-director: %d shots: %s", len(shots), [(s.type.value, s.start_frame, s.end_frame) for s in shots])
    return shots


def _full_sequence(
    n_frames: int, fps: int, cfg: CameraConfig, heading: np.ndarray, hold_ranges: list[tuple[int, int]]
) -> list[Shot]:
    rng = np.random.default_rng(cfg.seed)
    curv = curvature_deg_per_s(heading, fps)
    min_frames = _frames_of(cfg.shot_min_s, fps)
    forced = _forced_drafts(n_frames, fps, hold_ranges)

    out: list[_Draft] = []
    cursor = 0
    for block in forced:
        gap = block.start - cursor
        if 0 < gap < min_frames:
            if out:
                out[-1].end = block.start  # absorbed by the shot before it
            else:
                block.start = 0  # gap at frame 0: absorbed by the shot after it
        elif gap >= min_frames:
            _fill_gap(out, cursor, block.start, fps, cfg, rng, curv)
        out.append(block)
        cursor = block.end
    tail = n_frames - cursor
    if tail > 0:
        if tail < min_frames and out:
            out[-1].end = n_frames
        else:
            _fill_gap(out, cursor, n_frames, fps, cfg, rng, curv)

    return [Shot(d.type, d.start, d.end, dict(d.params)) for d in out]
