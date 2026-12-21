"""Shot definitions (WP-09): camera rigs relative to the athlete or the track overview.

Units: lat/lon deg, heights m (renderer frame), ranges m, headings deg in [0, 360), time in s.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from gpxflyover.config import CameraConfig
from gpxflyover.geo import wrap_deg
from gpxflyover.models import RigParams, Shot, ShotType

from .rig import fit_range_m

_CHASE_HEADING_OFFSET_DEFAULT = 0.0
_SIDE_PITCH_DEFAULT = -22.0
_FRONT_PITCH_DEFAULT = -25.0
_ORBIT_PITCH_DEFAULT = -30.0
_OVERVIEW_PITCH_DEFAULT = -50.0
_OVERVIEW_CENTRE_WEIGHT = 0.6
_OVERVIEW_ATHLETE_WEIGHT = 0.4
_OVERVIEW_HEADING_DEG_PER_S = 4.0
_OVERVIEW_MIN_RANGE_FACTOR = 1.5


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
    """clamp(0.18 * extent_m, 250, 3000) in m."""
    return float(np.clip(0.18 * extent_m, 250.0, 3000.0))


def _wrap_scalar(angle: float) -> float:
    return float(wrap_deg(angle))


def shot_rigs(shot: Shot, ctx: ShotContext, start: int, stop: int) -> list[RigParams]:
    """RigParams for frames start..stop-1 (may lie outside the shot's own range, for transitions).

    Frame indices are clipped to the valid range for array access, so the rigs can be evaluated
    beyond the end of the track.
    """
    if shot.type not in ShotType:
        raise ValueError(f"unknown shot type {shot.type!r}")
    p = shot.params
    n_frames = int(ctx.lat.shape[0])
    rigs: list[RigParams] = []
    for f in range(start, stop):
        i = int(np.clip(f, 0, n_frames - 1))
        athlete_lat = float(ctx.lat[i])
        athlete_lon = float(ctx.lon[i])
        athlete_h = float(ctx.target_h[i])
        path_heading = float(ctx.heading_deg[i])
        if shot.type is ShotType.CHASE:
            rig = RigParams(
                target_lat=athlete_lat,
                target_lon=athlete_lon,
                target_h=athlete_h,
                heading_deg=_wrap_scalar(path_heading + p.get("heading_offset", _CHASE_HEADING_OFFSET_DEFAULT)),
                pitch_deg=p.get("pitch", ctx.cfg.pitch_deg),
                range_m=p.get("range_scale", 1.0) * ctx.range_m,
            )
        elif shot.type is ShotType.SIDE:
            rig = RigParams(
                target_lat=athlete_lat,
                target_lon=athlete_lon,
                target_h=athlete_h,
                heading_deg=_wrap_scalar(path_heading + 90.0 * p.get("side", 1.0)),
                pitch_deg=p.get("pitch", _SIDE_PITCH_DEFAULT),
                range_m=0.85 * ctx.range_m,
            )
        elif shot.type is ShotType.FRONT:
            rig = RigParams(
                target_lat=athlete_lat,
                target_lon=athlete_lon,
                target_h=athlete_h,
                heading_deg=_wrap_scalar(path_heading + 180.0),
                pitch_deg=p.get("pitch", _FRONT_PITCH_DEFAULT),
                range_m=0.9 * ctx.range_m,
            )
        elif shot.type is ShotType.ORBIT:
            s = int(np.clip(shot.start_frame, 0, n_frames - 1))
            base = float(ctx.heading_deg[s])
            elapsed_s = (f - shot.start_frame) / ctx.fps
            sweep = p.get("direction", 1.0) * ctx.cfg.orbit_deg_per_s * elapsed_s
            rig = RigParams(
                target_lat=athlete_lat,
                target_lon=athlete_lon,
                target_h=athlete_h,
                heading_deg=_wrap_scalar(base + p.get("start_offset", 30.0) + sweep),
                pitch_deg=p.get("pitch", _ORBIT_PITCH_DEFAULT),
                range_m=ctx.range_m,
            )
        else:  # ShotType.OVERVIEW
            s = int(np.clip(shot.start_frame, 0, n_frames - 1))
            base = float(ctx.heading_deg[s])
            elapsed_s = (f - shot.start_frame) / ctx.fps
            overview_range = max(
                fit_range_m(ctx.extent_m, ctx.cfg.fov_deg, ctx.aspect),
                _OVERVIEW_MIN_RANGE_FACTOR * ctx.range_m,
            )
            rig = RigParams(
                target_lat=_OVERVIEW_CENTRE_WEIGHT * ctx.center_lat + _OVERVIEW_ATHLETE_WEIGHT * athlete_lat,
                target_lon=_OVERVIEW_CENTRE_WEIGHT * ctx.center_lon + _OVERVIEW_ATHLETE_WEIGHT * athlete_lon,
                target_h=_OVERVIEW_CENTRE_WEIGHT * ctx.center_h + _OVERVIEW_ATHLETE_WEIGHT * athlete_h,
                heading_deg=_wrap_scalar(base + _OVERVIEW_HEADING_DEG_PER_S * elapsed_s),
                pitch_deg=p.get("pitch", _OVERVIEW_PITCH_DEFAULT),
                range_m=overview_range,
            )
        rigs.append(rig)
    return rigs
