"""Tests for gpxflyover.geo (WP-03)."""

from __future__ import annotations

import numpy as np
import pytest

from gpxflyover import geo


def test_one_degree_latitude_at_equator() -> None:
    d = float(geo.haversine_m(0.0, 0.0, 1.0, 0.0))
    assert d == pytest.approx(111_194.93, abs=0.5)


def test_zurich_to_bern_distance() -> None:
    d = float(geo.haversine_m(47.3769, 8.5417, 46.9480, 7.4474))
    assert d == pytest.approx(95_500, abs=500)


def test_haversine_broadcasts() -> None:
    lat = np.linspace(-60, 60, 7)
    d = geo.haversine_m(lat, 10.0, lat + 0.5, 10.5)
    assert d.shape == (7,)
    for i in range(7):
        assert d[i] == pytest.approx(float(geo.haversine_m(lat[i], 10.0, lat[i] + 0.5, 10.5)))


def test_cumulative_distance_basics() -> None:
    lat = np.array([0.0, 0.0, 1.0])
    lon = np.array([0.0, 1.0, 1.0])
    cum = geo.cumulative_distance_m(lat, lon)
    assert cum.shape == (3,)
    assert cum[0] == 0.0
    assert cum[1] == pytest.approx(111_194.93, abs=0.5)
    assert np.all(np.diff(cum) >= 0)
    assert geo.cumulative_distance_m(np.array([5.0]), np.array([5.0]))[0] == 0.0


def test_cumulative_distance_rejects_mismatched_lengths() -> None:
    with pytest.raises(ValueError):
        geo.cumulative_distance_m(np.array([0.0, 1.0]), np.array([0.0]))


@pytest.mark.parametrize(
    ("lat2", "lon2", "expected"),
    [(1.0, 0.0, 0.0), (0.0, 1.0, 90.0), (-1.0, 0.0, 180.0), (0.0, -1.0, 270.0)],
)
def test_initial_bearing_cardinal(lat2: float, lon2: float, expected: float) -> None:
    b = float(geo.initial_bearing_deg(0.0, 0.0, lat2, lon2))
    assert b == pytest.approx(expected, abs=1e-9)


def test_destination_round_trip() -> None:
    rng = np.random.default_rng(1)
    lat = rng.uniform(-70, 70, 200)
    lon = rng.uniform(-170, 170, 200)
    bearing = rng.uniform(0, 360, 200)
    dist = rng.uniform(10, 50_000, 200)
    lat2, lon2 = geo.destination_point(lat, lon, bearing, dist)
    back = geo.haversine_m(lat, lon, lat2, lon2)
    assert np.allclose(back, dist, rtol=1e-6)
    b_back = geo.initial_bearing_deg(lat, lon, lat2, lon2)
    assert np.all(np.abs(geo.angle_diff_deg(bearing, b_back)) < 1e-6)


def test_destination_normalises_longitude() -> None:
    _, lon2 = geo.destination_point(0.0, 179.9, 90.0, 50_000.0)
    assert -180.0 <= float(lon2) < 180.0
    assert float(lon2) < -179.0


def test_geodetic_to_ecef_origin() -> None:
    x, y, z = geo.geodetic_to_ecef(0.0, 0.0, 0.0)
    assert float(x) == pytest.approx(6_378_137.0, abs=1e-6)
    assert float(y) == pytest.approx(0.0, abs=1e-6)
    assert float(z) == pytest.approx(0.0, abs=1e-6)


def test_geodetic_to_ecef_north_pole() -> None:
    _, _, z = geo.geodetic_to_ecef(90.0, 0.0, 0.0)
    assert float(z) == pytest.approx(6_356_752.314, abs=0.001)


def test_ecef_round_trip_random_points() -> None:
    rng = np.random.default_rng(42)
    n = 200
    lat = rng.uniform(-89, 89, n)
    lon = rng.uniform(-179.9, 179.9, n)
    h = rng.uniform(-500, 9000, n)
    x, y, z = geo.geodetic_to_ecef(lat, lon, h)
    lat2, lon2, h2 = geo.ecef_to_geodetic(x, y, z)
    assert np.max(np.abs(lat2 - lat)) < 1e-9
    assert np.max(np.abs(lon2 - lon)) < 1e-9
    assert np.max(np.abs(h2 - h)) < 1e-3


def test_ecef_round_trip_near_poles() -> None:
    lat = np.array([89.99, -89.99, 85.0])
    lon = np.array([10.0, -120.0, 0.0])
    h = np.array([100.0, 0.0, 2000.0])
    lat2, lon2, h2 = geo.ecef_to_geodetic(*geo.geodetic_to_ecef(lat, lon, h))
    assert np.max(np.abs(lat2 - lat)) < 1e-9
    assert np.max(np.abs(h2 - h)) < 1e-3


def test_enu_north_100m_at_same_height() -> None:
    lat0, lon0, h0 = 47.3769, 8.5417, 400.0
    lat2, lon2 = geo.destination_point(lat0, lon0, 0.0, 100.0)
    e, n, u = geo.geodetic_to_enu(lat2, lon2, h0, lat0, lon0, h0)
    assert float(n) == pytest.approx(100.0, abs=0.05)
    assert float(e) == pytest.approx(0.0, abs=0.01)
    assert float(u) == pytest.approx(-0.0008, abs=0.01)


def test_enu_height_is_up() -> None:
    _, _, u = geo.geodetic_to_enu(47.0, 8.0, 450.0, 47.0, 8.0, 400.0)
    assert float(u) == pytest.approx(50.0, abs=1e-6)


def test_enu_round_trip() -> None:
    rng = np.random.default_rng(3)
    lat0, lon0, h0 = 46.5, 7.0, 1200.0
    e = rng.uniform(-5000, 5000, 100)
    n = rng.uniform(-5000, 5000, 100)
    u = rng.uniform(-300, 300, 100)
    lat, lon, h = geo.enu_to_geodetic(e, n, u, lat0, lon0, h0)
    e2, n2, u2 = geo.geodetic_to_enu(lat, lon, h, lat0, lon0, h0)
    assert np.max(np.abs(e2 - e)) < 1e-3
    assert np.max(np.abs(n2 - n)) < 1e-3
    assert np.max(np.abs(u2 - u)) < 1e-3


def test_local_xy_agrees_with_enu_at_5km() -> None:
    lat0, lon0 = 47.0, 8.0
    lat, lon = geo.destination_point(lat0, lon0, 37.0, 5_000.0)
    x, y = geo.local_xy_m(lat, lon, lat0, lon0)
    e, n, _ = geo.geodetic_to_enu(lat, lon, 0.0, lat0, lon0, 0.0)
    dist_xy = float(np.hypot(x, y))
    dist_enu = float(np.hypot(e, n))
    assert dist_xy == pytest.approx(dist_enu, rel=1e-3)
    # Per-axis agreement is looser by design: local_xy_m scales by the sphere radius R, ENU by the
    # ellipsoid's prime-vertical radius N (about 0.3 % apart at 47 deg N for pure east offsets).
    # The spec tolerance (0.1 %) is checked on the distance magnitude above.


def test_bbox_margin_grows_each_side() -> None:
    lat = np.array([47.0, 47.2, 46.9])
    lon = np.array([8.0, 8.4, 8.1])
    min_lat, min_lon, max_lat, max_lon = geo.bbox(lat, lon, 0.0)
    m_lat, m_lon, M_lat, M_lon = geo.bbox(lat, lon, 1000.0)
    assert float(min_lat - m_lat) * 111_194.93 == pytest.approx(1000.0, abs=1.0)
    assert float(M_lat - max_lat) * 111_194.93 == pytest.approx(1000.0, abs=1.0)
    mid = float(np.mean(lat))
    assert float(min_lon - m_lon) * 111_194.93 * np.cos(np.deg2rad(mid)) == pytest.approx(1000.0, abs=1.0)
    assert float(M_lon - max_lon) * 111_194.93 * np.cos(np.deg2rad(mid)) == pytest.approx(1000.0, abs=1.0)


def test_bbox_rejects_empty() -> None:
    with pytest.raises(ValueError):
        geo.bbox(np.array([]), np.array([]))


def test_wrap_deg() -> None:
    assert float(geo.wrap_deg(-10.0)) == pytest.approx(350.0)
    assert float(geo.wrap_deg(360.0)) == 0.0
    assert float(geo.wrap_deg(-1e-14)) < 360.0
    assert float(geo.wrap_deg(725.0)) == pytest.approx(5.0)


def test_angle_diff_deg() -> None:
    assert float(geo.angle_diff_deg(350.0, 10.0)) == pytest.approx(20.0)
    assert float(geo.angle_diff_deg(10.0, 350.0)) == pytest.approx(-20.0)
    assert float(geo.angle_diff_deg(0.0, 180.0)) == 180.0
    assert float(geo.angle_diff_deg(180.0, 0.0)) == 180.0


def test_unwrap_deg() -> None:
    out = geo.unwrap_deg(np.array([350.0, 10.0, 30.0]))
    assert np.allclose(out, [350.0, 370.0, 390.0])


def test_vectorised_matches_scalar_loop() -> None:
    rng = np.random.default_rng(5)
    lat1 = rng.uniform(-60, 60, 1000)
    lon1 = rng.uniform(-170, 170, 1000)
    lat2 = lat1 + rng.uniform(-0.1, 0.1, 1000)
    lon2 = lon1 + rng.uniform(-0.1, 0.1, 1000)
    d_vec = geo.haversine_m(lat1, lon1, lat2, lon2)
    b_vec = geo.initial_bearing_deg(lat1, lon1, lat2, lon2)
    x_vec, y_vec, z_vec = geo.geodetic_to_ecef(lat1, lon1, np.zeros(1000))
    for i in (0, 17, 500, 999):
        assert d_vec[i] == pytest.approx(float(geo.haversine_m(lat1[i], lon1[i], lat2[i], lon2[i])))
        assert b_vec[i] == pytest.approx(float(geo.initial_bearing_deg(lat1[i], lon1[i], lat2[i], lon2[i])))
        x, y, z = geo.geodetic_to_ecef(lat1[i], lon1[i], 0.0)
        assert x_vec[i] == pytest.approx(float(x))
        assert y_vec[i] == pytest.approx(float(y))
        assert z_vec[i] == pytest.approx(float(z))
    assert d_vec.shape == (1000,)
