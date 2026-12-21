"""Tests for hud/theme.py: themes, colour maps, track colours and the rounded panel."""

from __future__ import annotations

import numpy as np
import pytest
from conftest import make_metrics, make_track

from gpxflyover.config import HudConfig
from gpxflyover.hud import theme
from gpxflyover.hud.base import Theme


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
