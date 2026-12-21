"""camera/rig.py stub (WP-09). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from gpxflyover.models import RigParams


def camera_position(rig: RigParams) -> tuple[float, float, float]:
    """(lat, lon, h) of a camera at range_m from the target, looking along heading/pitch."""
    raise NotImplementedError("WP-09")


def look_angles(
    cam_lat: float, cam_lon: float, cam_h: float, tgt_lat: float, tgt_lon: float, tgt_h: float
) -> tuple[float, float]:
    """(heading_deg, pitch_deg) for a camera at cam_* looking exactly at tgt_*."""
    raise NotImplementedError("WP-09")


def blend_rig(a: RigParams, b: RigParams, w: float) -> RigParams:
    """w=0 -> a, w=1 -> b. Target linear, heading shortest arc, pitch linear, range geometric."""
    raise NotImplementedError("WP-09")


def fit_range_m(extent_m: float, fov_deg: float, aspect: float, margin: float = 1.15) -> float:
    """Slant range at which a ground extent of extent_m fits the narrower image dimension."""
    raise NotImplementedError("WP-09")
