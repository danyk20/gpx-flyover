"""Geodesy helpers (WP-03).

Conventions: latitude/longitude in WGS84 degrees (lat before lon), heights in metres,
distances in metres, bearings in degrees (0 = north, clockwise, [0, 360)).
All functions broadcast over numpy arrays and return numpy arrays (0-d for scalar input).
"""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike

EARTH_RADIUS_M = 6_371_008.8
WGS84_A = 6_378_137.0
WGS84_F = 1 / 298.257223563

# Metres per degree of latitude on the EARTH_RADIUS_M sphere (R * pi / 180).
_M_PER_DEG_LAT = 111_194.93
_WGS84_E2 = WGS84_F * (2 - WGS84_F)
_ECEF_LAT_SWITCH_DEG = 80.0
_ECEF_ITERATIONS = 5


def _f(value: ArrayLike) -> np.ndarray:
    return np.asarray(value, dtype=np.float64)


def haversine_m(lat1: ArrayLike, lon1: ArrayLike, lat2: ArrayLike, lon2: ArrayLike) -> np.ndarray:
    """Great-circle distance in m (sphere of EARTH_RADIUS_M); broadcasts."""
    phi1 = np.deg2rad(_f(lat1))
    phi2 = np.deg2rad(_f(lat2))
    dphi = phi2 - phi1
    dlam = np.deg2rad(_f(lon2) - _f(lon1))
    a = np.sin(dphi / 2) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dlam / 2) ** 2
    a = np.clip(a, 0.0, 1.0)
    return np.asarray(2 * EARTH_RADIUS_M * np.arcsin(np.sqrt(a)))


def cumulative_distance_m(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Cumulative distance along the polyline in m; result[0] == 0; shape (N,)."""
    lat_a = _f(lat).reshape(-1)
    lon_a = _f(lon).reshape(-1)
    if lat_a.shape != lon_a.shape:
        raise ValueError(f"lat and lon must have the same length, got {lat_a.shape[0]} and {lon_a.shape[0]}")
    out = np.zeros(lat_a.shape[0], dtype=np.float64)
    if lat_a.shape[0] > 1:
        steps = haversine_m(lat_a[:-1], lon_a[:-1], lat_a[1:], lon_a[1:])
        out[1:] = np.cumsum(steps)
    return out


def wrap_deg(angle: ArrayLike) -> np.ndarray:
    """Wrap to [0, 360)."""
    wrapped = np.mod(_f(angle), 360.0)
    # np.mod can return 360.0 for tiny negative inputs such as -1e-14.
    return np.asarray(np.where(wrapped >= 360.0, wrapped - 360.0, wrapped))


def initial_bearing_deg(lat1: ArrayLike, lon1: ArrayLike, lat2: ArrayLike, lon2: ArrayLike) -> np.ndarray:
    """Initial bearing 1 -> 2 in deg, [0, 360), 0 = north, clockwise."""
    phi1 = np.deg2rad(_f(lat1))
    phi2 = np.deg2rad(_f(lat2))
    dlam = np.deg2rad(_f(lon2) - _f(lon1))
    y = np.sin(dlam) * np.cos(phi2)
    x = np.cos(phi1) * np.sin(phi2) - np.sin(phi1) * np.cos(phi2) * np.cos(dlam)
    return wrap_deg(np.rad2deg(np.arctan2(y, x)))


def destination_point(
    lat: ArrayLike, lon: ArrayLike, bearing_deg: ArrayLike, distance_m: ArrayLike
) -> tuple[np.ndarray, np.ndarray]:
    """(lat, lon) reached after distance_m along bearing_deg (spherical). Lon is returned in [-180, 180)."""
    phi1 = np.deg2rad(_f(lat))
    lam1 = np.deg2rad(_f(lon))
    theta = np.deg2rad(_f(bearing_deg))
    delta = _f(distance_m) / EARTH_RADIUS_M
    sin_phi2 = np.sin(phi1) * np.cos(delta) + np.cos(phi1) * np.sin(delta) * np.cos(theta)
    phi2 = np.arcsin(np.clip(sin_phi2, -1.0, 1.0))
    lam2 = lam1 + np.arctan2(
        np.sin(theta) * np.sin(delta) * np.cos(phi1),
        np.cos(delta) - np.sin(phi1) * np.sin(phi2),
    )
    lat2 = np.rad2deg(phi2)
    lon2 = np.rad2deg(lam2)
    lon2 = np.mod(lon2 + 180.0, 360.0) - 180.0
    return np.asarray(lat2), np.asarray(lon2)


def _prime_vertical_radius(sin_phi: np.ndarray) -> np.ndarray:
    return WGS84_A / np.sqrt(1.0 - _WGS84_E2 * sin_phi**2)


def geodetic_to_ecef(lat: ArrayLike, lon: ArrayLike, h: ArrayLike) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """WGS84 (deg, deg, m ellipsoidal) -> ECEF (m)."""
    phi = np.deg2rad(_f(lat))
    lam = np.deg2rad(_f(lon))
    height = _f(h)
    n = _prime_vertical_radius(np.sin(phi))
    x = (n + height) * np.cos(phi) * np.cos(lam)
    y = (n + height) * np.cos(phi) * np.sin(lam)
    z = (n * (1.0 - _WGS84_E2) + height) * np.sin(phi)
    return np.asarray(x), np.asarray(y), np.asarray(z)


def ecef_to_geodetic(x: ArrayLike, y: ArrayLike, z: ArrayLike) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """ECEF (m) -> WGS84 (deg, deg, m); < 1 mm error near the surface."""
    xs, ys, zs = _f(x), _f(y), _f(z)
    p = np.sqrt(xs**2 + ys**2)
    lam = np.arctan2(ys, xs)
    # Starting guess, then fixed-point iterations of phi = atan2(z + e^2 N sin(phi), p).
    phi = np.arctan2(zs, p * (1.0 - _WGS84_E2))
    for _ in range(_ECEF_ITERATIONS):
        n = _prime_vertical_radius(np.sin(phi))
        phi = np.arctan2(zs + _WGS84_E2 * n * np.sin(phi), p)
    n = _prime_vertical_radius(np.sin(phi))
    abs_deg = np.abs(np.rad2deg(phi))
    near_equator = abs_deg <= _ECEF_LAT_SWITCH_DEG
    with np.errstate(divide="ignore", invalid="ignore"):
        h_equatorial = p / np.cos(phi) - n
        h_polar = np.abs(zs) / np.sin(np.abs(phi)) - n * (1.0 - _WGS84_E2)
    h = np.where(near_equator, h_equatorial, h_polar)
    return np.asarray(np.rad2deg(phi)), np.asarray(np.rad2deg(lam)), np.asarray(h)


def _enu_basis(lat0: float, lon0: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rows: east, north, up unit vectors in ECEF for the origin (lat0, lon0)."""
    phi0 = np.deg2rad(lat0)
    lam0 = np.deg2rad(lon0)
    sp, cp = np.sin(phi0), np.cos(phi0)
    sl, cl = np.sin(lam0), np.cos(lam0)
    east = np.array([-sl, cl, 0.0])
    north = np.array([-sp * cl, -sp * sl, cp])
    up = np.array([cp * cl, cp * sl, sp])
    return east, north, up


def geodetic_to_enu(
    lat: ArrayLike, lon: ArrayLike, h: ArrayLike, lat0: float, lon0: float, h0: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Local east, north, up (m) relative to the origin (lat0, lon0, h0)."""
    x, y, z = geodetic_to_ecef(lat, lon, h)
    x0, y0, z0 = geodetic_to_ecef(float(lat0), float(lon0), float(h0))
    dx, dy, dz = x - x0, y - y0, z - z0
    east, north, up = _enu_basis(float(lat0), float(lon0))
    e = east[0] * dx + east[1] * dy + east[2] * dz
    n = north[0] * dx + north[1] * dy + north[2] * dz
    u = up[0] * dx + up[1] * dy + up[2] * dz
    return np.asarray(e), np.asarray(n), np.asarray(u)


def enu_to_geodetic(
    e: ArrayLike, n: ArrayLike, u: ArrayLike, lat0: float, lon0: float, h0: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Inverse of geodetic_to_enu."""
    es, ns, us = _f(e), _f(n), _f(u)
    east, north, up = _enu_basis(float(lat0), float(lon0))
    # Transposed rotation: d = east*e + north*n + up*u (components in ECEF).
    dx = east[0] * es + north[0] * ns + up[0] * us
    dy = east[1] * es + north[1] * ns + up[1] * us
    dz = east[2] * es + north[2] * ns + up[2] * us
    x0, y0, z0 = geodetic_to_ecef(float(lat0), float(lon0), float(h0))
    return ecef_to_geodetic(x0 + dx, y0 + dy, z0 + dz)


def local_xy_m(lat: ArrayLike, lon: ArrayLike, lat0: float, lon0: float) -> tuple[np.ndarray, np.ndarray]:
    """Fast equirectangular x (east) / y (north) in m around (lat0, lon0); fine below ~50 km."""
    dlat = np.deg2rad(_f(lat) - float(lat0))
    dlon = np.deg2rad(_f(lon) - float(lon0))
    dlon = np.mod(dlon + np.pi, 2 * np.pi) - np.pi  # antimeridian-safe
    cos0 = np.cos(np.deg2rad(float(lat0)))
    return np.asarray(EARTH_RADIUS_M * dlon * cos0), np.asarray(EARTH_RADIUS_M * dlat)


def bbox(lat: np.ndarray, lon: np.ndarray, margin_m: float = 0.0) -> tuple[float, float, float, float]:
    """(min_lat, min_lon, max_lat, max_lon), grown by margin_m on every side."""
    lat_a = _f(lat).reshape(-1)
    lon_a = _f(lon).reshape(-1)
    if lat_a.size == 0 or lon_a.size == 0:
        raise ValueError("bbox needs at least one point")
    if margin_m < 0:
        raise ValueError(f"margin_m must be >= 0, got {margin_m}")
    dlat = margin_m / _M_PER_DEG_LAT
    cos_mean = np.cos(np.deg2rad(float(np.mean(lat_a))))
    dlon = margin_m / (_M_PER_DEG_LAT * cos_mean) if cos_mean > 0 else 180.0
    return (
        float(np.min(lat_a) - dlat),
        float(np.min(lon_a) - dlon),
        float(np.max(lat_a) + dlat),
        float(np.max(lon_a) + dlon),
    )


def angle_diff_deg(a: ArrayLike, b: ArrayLike) -> np.ndarray:
    """Signed smallest difference b - a in (-180, 180]."""
    d = np.mod(_f(b) - _f(a) + 180.0, 360.0) - 180.0
    return np.asarray(np.where(d == -180.0, 180.0, d))


def unwrap_deg(angles: np.ndarray) -> np.ndarray:
    """Remove 360° jumps from a sequence (np.unwrap in degrees)."""
    return np.asarray(np.rad2deg(np.unwrap(np.deg2rad(_f(angles)))))
