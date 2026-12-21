"""geo.py stub (WP-03). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike

EARTH_RADIUS_M = 6_371_008.8
WGS84_A = 6_378_137.0
WGS84_F = 1 / 298.257223563


def haversine_m(lat1: ArrayLike, lon1: ArrayLike, lat2: ArrayLike, lon2: ArrayLike) -> np.ndarray:
    """Great-circle distance in m (sphere of EARTH_RADIUS_M); broadcasts."""
    raise NotImplementedError("WP-03")


def cumulative_distance_m(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Cumulative distance along the polyline in m; result[0] == 0; shape (N,)."""
    raise NotImplementedError("WP-03")


def initial_bearing_deg(lat1: ArrayLike, lon1: ArrayLike, lat2: ArrayLike, lon2: ArrayLike) -> np.ndarray:
    """Initial bearing 1 -> 2 in deg, [0, 360), 0 = north, clockwise."""
    raise NotImplementedError("WP-03")


def destination_point(
    lat: ArrayLike, lon: ArrayLike, bearing_deg: ArrayLike, distance_m: ArrayLike
) -> tuple[np.ndarray, np.ndarray]:
    """(lat, lon) reached after distance_m along bearing_deg (spherical)."""
    raise NotImplementedError("WP-03")


def geodetic_to_ecef(lat: ArrayLike, lon: ArrayLike, h: ArrayLike) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """WGS84 (deg, deg, m ellipsoidal) -> ECEF (m)."""
    raise NotImplementedError("WP-03")


def ecef_to_geodetic(x: ArrayLike, y: ArrayLike, z: ArrayLike) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """ECEF (m) -> WGS84 (deg, deg, m); < 1 mm error near the surface."""
    raise NotImplementedError("WP-03")


def geodetic_to_enu(
    lat: ArrayLike, lon: ArrayLike, h: ArrayLike, lat0: float, lon0: float, h0: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Local east, north, up (m) relative to the origin (lat0, lon0, h0)."""
    raise NotImplementedError("WP-03")


def enu_to_geodetic(
    e: ArrayLike, n: ArrayLike, u: ArrayLike, lat0: float, lon0: float, h0: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Inverse of geodetic_to_enu."""
    raise NotImplementedError("WP-03")


def local_xy_m(lat: ArrayLike, lon: ArrayLike, lat0: float, lon0: float) -> tuple[np.ndarray, np.ndarray]:
    """Fast equirectangular x (east) / y (north) in m around (lat0, lon0); fine below ~50 km."""
    raise NotImplementedError("WP-03")


def bbox(lat: np.ndarray, lon: np.ndarray, margin_m: float = 0.0) -> tuple[float, float, float, float]:
    """(min_lat, min_lon, max_lat, max_lon), grown by margin_m on every side."""
    raise NotImplementedError("WP-03")


def wrap_deg(angle: ArrayLike) -> np.ndarray:
    """Wrap to [0, 360)."""
    raise NotImplementedError("WP-03")


def angle_diff_deg(a: ArrayLike, b: ArrayLike) -> np.ndarray:
    """Signed smallest difference b - a in (-180, 180]."""
    raise NotImplementedError("WP-03")


def unwrap_deg(angles: np.ndarray) -> np.ndarray:
    """Remove 360° jumps from a sequence (np.unwrap in degrees)."""
    raise NotImplementedError("WP-03")
