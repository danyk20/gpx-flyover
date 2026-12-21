"""Tests for hud/theme.py: themes, colour maps, track colours and the rounded panel."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from conftest import make_metrics, make_track

from gpxflyover.config import HudConfig
from gpxflyover.hud import theme
from gpxflyover.hud.base import Theme
from gpxflyover.models import Metrics, Track


def test_colormap_endpoints_match_stops() -> None:
    for name, stops in theme.COLOR_STOPS.items():
        out = theme.colormap(np.array([0.0, 1.0]), name)
        first = stops[0][1]
        last = stops[-1][1]
        assert tuple(out[0]) == (*first, 255), name
        assert tuple(out[1]) == (*last, 255), name


def test_colormap_nan_is_grey_and_dtype_shape() -> None:
    values = np.array([0.0, np.nan, 0.5, 1.0])
    out = theme.colormap(values, "speed")
    assert out.dtype == np.uint8
    assert out.shape == (4, 4)
    assert tuple(out[1]) == (160, 160, 160, 255)


def test_colormap_clips_out_of_range() -> None:
    out = theme.colormap(np.array([-1.0, 2.0]), "grade")
    assert tuple(out[0]) == (33, 102, 172, 255)
    assert tuple(out[1]) == (178, 24, 43, 255)


def test_colormap_unknown_name_raises() -> None:
    with pytest.raises(ValueError):
        theme.colormap(np.array([0.5]), "nope")


def test_normalize_constant_input_is_half() -> None:
    out = theme.normalize_for_coloring(np.full(10, 7.0))
    assert np.allclose(out, 0.5)


def test_normalize_symmetric_maps_zero_to_half() -> None:
    values = np.linspace(-10.0, 10.0, 101)
    out = theme.normalize_for_coloring(values, symmetric=True)
    assert out[50] == pytest.approx(0.5)
    assert out.min() >= 0.0 and out.max() <= 1.0


def test_normalize_keeps_nan_and_clips() -> None:
    values = np.array([np.nan, 0.0, 1.0, 2.0, 3.0, 100.0])
    out = theme.normalize_for_coloring(values)
    assert np.isnan(out[0])
    assert np.all((out[1:] >= 0.0) & (out[1:] <= 1.0))
    assert out[-1] == 1.0


def test_normalize_all_nan() -> None:
    out = theme.normalize_for_coloring(np.array([np.nan, np.nan]))
    assert np.all(np.isnan(out))


def test_track_colors_solid_is_none() -> None:
    track = make_track()
    metrics = make_metrics(track)
    assert theme.track_colors(track, metrics, "solid") is None


def test_track_colors_hr_without_data_is_none() -> None:
    track = make_track(hr=False)
    metrics = make_metrics(track)
    assert theme.track_colors(track, metrics, "hr") is None


def test_track_colors_speed_shape_and_dtype() -> None:
    track = make_track(n=50)
    metrics = make_metrics(track)
    out = theme.track_colors(track, metrics, "speed")
    assert out is not None
    assert out.shape == (len(track), 4)
    assert out.dtype == np.uint8


def test_track_colors_hr_and_grade_and_elevation() -> None:
    track = make_track(n=50)
    metrics = make_metrics(track)
    for mode in ("hr", "grade", "elevation"):
        out = theme.track_colors(track, metrics, mode)
        assert out is not None, mode
        assert out.shape == (len(track), 4)


def test_track_colors_unknown_mode_raises() -> None:
    track = make_track(n=10)
    with pytest.raises(ValueError):
        theme.track_colors(track, make_metrics(track), "rainbow")


def test_rounded_panel_corner_transparent_and_centre_alpha() -> None:
    t = Theme(font_regular=None, font_bold=None)
    img = theme.rounded_panel((300, 120), t)
    assert img.mode == "RGBA"
    assert img.size == (300, 120)
    assert img.getpixel((0, 0))[3] == 0
    centre_alpha = img.getpixel((150, 60))[3]
    assert abs(centre_alpha - t.panel[3]) <= 10


def test_make_theme_scale() -> None:
    cfg = HudConfig()
    assert theme.make_theme(cfg, 1080, 1920).scale == pytest.approx(1.0)
    assert theme.make_theme(cfg, 640, 360).scale == pytest.approx(360 / 1080)


def test_make_theme_uses_configured_fonts_when_missing_falls_back(tmp_path) -> None:
    cfg = HudConfig(font_regular=tmp_path / "missing.ttf")
    t = theme.make_theme(cfg, 1920, 1080)
    assert t.font_regular is None or t.font_regular.is_file()


def test_make_theme_rejects_non_positive_size() -> None:
    with pytest.raises(ValueError):
        theme.make_theme(HudConfig(), 0, 1080)


def test_hr_zone_colors_cover_zero_to_five() -> None:
    assert sorted(theme.HR_ZONE_COLORS) == [0, 1, 2, 3, 4, 5]


def _speed_metrics(track: Track, speed: np.ndarray) -> Metrics:
    return dataclasses.replace(make_metrics(track), speed_mps=speed)


def _grade_metrics(track: Track, grade: np.ndarray) -> Metrics:
    return dataclasses.replace(make_metrics(track), grade_pct=grade)


def _elevation_metrics(track: Track, ele: np.ndarray) -> Metrics:
    return dataclasses.replace(make_metrics(track), ele_m=ele)


def _hr_track(track: Track, hr: np.ndarray) -> Track:
    return dataclasses.replace(track, sensors={"hr": hr})


def test_track_colors_constant_speed_with_noise_is_middle_colour() -> None:
    track = make_track(n=300)
    rng = np.random.default_rng(7)
    speed = 3.0 + rng.uniform(-0.02, 0.02, len(track))
    out = theme.track_colors(track, _speed_metrics(track, speed), "speed")
    assert out is not None
    # +-0.02 m/s noise on the widened 1 m/s span moves the colour position by +-0.02: stays at the ramp's middle
    _assert_within_band(out, "speed", 0.05)


def _assert_within_band(out: np.ndarray, mode: str, half_width: float) -> None:
    """Every vertex colour lies inside the colour range of the ramp over 0.5 +- half_width (tolerance 1 unit)."""
    samples = theme.colormap(np.linspace(0.5 - half_width, 0.5 + half_width, 201), mode)[:, :3].astype(int)
    rgb = out[:, :3].astype(int)
    assert np.all(rgb >= samples.min(axis=0) - 1)
    assert np.all(rgb <= samples.max(axis=0) + 1)


def test_track_colors_speed_real_variation_unchanged() -> None:
    track = make_track(n=200)
    speed = np.linspace(2.0, 4.0, len(track))
    out = theme.track_colors(track, _speed_metrics(track, speed), "speed")
    expected = theme.colormap(theme.normalize_for_coloring(speed), "speed")
    assert np.array_equal(out, expected)


def test_track_colors_constant_hr_is_middle_colour() -> None:
    track = make_track(n=300)
    rng = np.random.default_rng(3)
    hr = 150.0 + rng.uniform(-1.0, 1.0, len(track))
    out = theme.track_colors(_hr_track(track, hr), make_metrics(track), "hr")
    assert out is not None
    # +-1 bpm on the widened 10 bpm span: +-0.1 around the middle of the ramp
    _assert_within_band(out, "hr", 0.15)


def test_track_colors_constant_elevation_is_middle_colour() -> None:
    track = make_track(n=300)
    rng = np.random.default_rng(5)
    ele = 1000.0 + rng.uniform(-2.0, 2.0, len(track))
    out = theme.track_colors(track, _elevation_metrics(track, ele), "elevation")
    assert out is not None
    # +-2 m on the widened 20 m span: +-0.1 around the middle of the ramp
    _assert_within_band(out, "elevation", 0.15)


def test_track_colors_flat_grade_noise_is_near_grade_middle() -> None:
    track = make_track(n=300)
    rng = np.random.default_rng(11)
    grade = rng.uniform(-0.3, 0.3, len(track))
    out = theme.track_colors(track, _grade_metrics(track, grade), "grade")
    assert out is not None
    # +-0.3 % on the grade span of +-3 % (half-width max(|lo|, |hi|, 3)): +-0.05 around the middle
    _assert_within_band(out, "grade", 0.08)


def test_track_colors_wide_grade_unchanged() -> None:
    track = make_track(n=400)
    grade = np.linspace(-12.0, 12.0, len(track))
    out = theme.track_colors(track, _grade_metrics(track, grade), "grade")
    expected = theme.colormap(theme.normalize_for_coloring(grade, symmetric=True), "grade")
    assert np.array_equal(out, expected)


def test_track_colors_nan_stays_grey_with_min_span() -> None:
    track = make_track(n=100)
    speed = np.full(len(track), 3.0)
    speed[[0, 50]] = np.nan
    out = theme.track_colors(track, _speed_metrics(track, speed), "speed")
    assert out is not None
    assert tuple(out[0]) == (160, 160, 160, 255)
    assert tuple(out[50]) == (160, 160, 160, 255)
    assert tuple(out[1]) != (160, 160, 160, 255)
