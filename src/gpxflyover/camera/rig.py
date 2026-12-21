"""Camera rig (WP-09): a camera described relative to the point it looks at.

Units: lat/lon in WGS84 degrees, heights in m (renderer frame), range in m, angles in deg
(heading 0 = north, clockwise, [0, 360); pitch negative = looking down).
"""

from __future__ import annotations

import math

import numpy as np

from gpxflyover.geo import angle_diff_deg, enu_to_geodetic, geodetic_to_enu, wrap_deg
from gpxflyover.models import RigParams


def camera_position(rig: RigParams) -> tuple[float, float, float]:
    """(lat, lon, h) of a camera at range_m from the target, looking along heading/pitch.

    Returns (lat deg, lon deg, h m renderer frame) as Python floats.
    """
    heading = math.radians(rig.heading_deg)
    pitch = math.radians(rig.pitch_deg)
    d_e = math.sin(heading) * math.cos(pitch)
    d_n = math.cos(heading) * math.cos(pitch)
    d_u = math.sin(pitch)
    r = rig.range_m
    lat, lon, h = enu_to_geodetic(-r * d_e, -r * d_n, -r * d_u, rig.target_lat, rig.target_lon, rig.target_h)
    return float(lat), float(lon), float(h)


def look_angles(
    cam_lat: float, cam_lon: float, cam_h: float, tgt_lat: float, tgt_lon: float, tgt_h: float
) -> tuple[float, float]:
    """(heading_deg, pitch_deg) for a camera at cam_* looking exactly at tgt_*.

    Heading in [0, 360) (0 = north); pitch in degrees, negative looks down.
    A target directly below the camera (horizontal distance < 1e-6 m) returns (0.0, -90.0).
    """
    e, n, u = geodetic_to_enu(tgt_lat, tgt_lon, tgt_h, float(cam_lat), float(cam_lon), float(cam_h))
    e_f, n_f, u_f = float(e), float(n), float(u)
    horizontal = math.hypot(e_f, n_f)
    if horizontal < 1e-6:
        return 0.0, -90.0
    heading = float(wrap_deg(math.degrees(math.atan2(e_f, n_f))))
    pitch = math.degrees(math.atan2(u_f, horizontal))
    return heading, pitch


def blend_rig(a: RigParams, b: RigParams, w: float) -> RigParams:
    """w=0 -> a, w=1 -> b. Target linear, heading shortest arc, pitch linear, range geometric.

    w is clipped to [0, 1]. Range must be > 0 in both rigs (geometric interpolation).
    """
    if a.range_m <= 0 or b.range_m <= 0:
        raise ValueError("blend_rig needs positive ranges")
    t = float(np.clip(w, 0.0, 1.0))
    if t == 0.0:
        return a
    if t == 1.0:
        return b
    heading = float(wrap_deg(a.heading_deg + float(angle_diff_deg(a.heading_deg, b.heading_deg)) * t))
    range_m = math.exp((1.0 - t) * math.log(a.range_m) + t * math.log(b.range_m))
    return RigParams(
        target_lat=a.target_lat + (b.target_lat - a.target_lat) * t,
        target_lon=a.target_lon + (b.target_lon - a.target_lon) * t,
        target_h=a.target_h + (b.target_h - a.target_h) * t,
        heading_deg=heading,
        pitch_deg=a.pitch_deg + (b.pitch_deg - a.pitch_deg) * t,
        range_m=range_m,
    )


def fit_range_m(extent_m: float, fov_deg: float, aspect: float, margin: float = 1.15) -> float:
    """Slant range (m) at which a ground extent of extent_m fits the narrower image dimension.

    fov_deg spans the larger image dimension (Cesium semantics). aspect = width / height.
    margin scales the result (1.15 leaves a little room around the track).
    """
    if extent_m < 0:
        raise ValueError(f"extent_m must be >= 0, got {extent_m}")
    if not 0 < fov_deg < 180:
        raise ValueError(f"fov_deg must be in (0, 180), got {fov_deg}")
    if aspect <= 0:
        raise ValueError(f"aspect must be > 0, got {aspect}")
    half = math.tan(math.radians(fov_deg) / 2.0)
    narrow = 2.0 * math.atan(half / aspect) if aspect >= 1.0 else 2.0 * math.atan(half * aspect)
    return float(margin * (extent_m / 2.0) / math.tan(narrow / 2.0))
