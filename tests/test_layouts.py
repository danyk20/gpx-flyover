"""Layout geometry tests (WP-16)."""

from __future__ import annotations

import pytest

from gpxflyover.hud.base import Box
from gpxflyover.hud.layouts import LAYOUTS, layout_for, to_pixels


def _intersects(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


def _box_of(layout, widget: str) -> tuple[float, float, float, float]:
    for placement in layout.placements:
        if placement.widget == widget:
            return placement.box
    raise AssertionError(f"{layout.name} has no {widget!r} placement")


def test_three_layouts_exist() -> None:
    assert set(LAYOUTS) == {"landscape", "vertical", "square"}
    for name in ("landscape", "vertical", "square"):
        assert layout_for(name).name == name


def test_layout_for_unknown_format_lists_valid_names() -> None:
    with pytest.raises(KeyError) as excinfo:
        layout_for("portrait")
    message = str(excinfo.value)
    for name in ("landscape", "vertical", "square"):
        assert name in message


def test_every_box_lies_inside_unit_square() -> None:
    for layout in LAYOUTS.values():
        boxes = [p.box for p in layout.placements] + [layout.attribution_zone]
        for x, y, w, h in boxes:
            assert w > 0 and h > 0, layout.name
            assert x >= 0.0 and y >= 0.0, layout.name
            assert x + w <= 1.0 + 1e-9 and y + h <= 1.0 + 1e-9, layout.name


def test_no_box_intersects_attribution_zone() -> None:
    for layout in LAYOUTS.values():
        zone = layout.attribution_zone
        for placement in layout.placements:
            assert not _intersects(placement.box, zone), f"{layout.name}: {placement.widget} covers the credits"


def test_photo_box_does_not_overlap_stats_elevation_minimap_or_title() -> None:
    for layout in LAYOUTS.values():
        photo = _box_of(layout, "photo")
        for widget in ("stats", "elevation", "minimap", "title"):
            assert not _intersects(photo, _box_of(layout, widget)), f"{layout.name}: photo overlaps {widget}"


def test_every_layout_has_all_widgets() -> None:
    expected = {"title", "minimap", "stats", "elevation", "photo", "debug"}
    for layout in LAYOUTS.values():
        assert {p.widget for p in layout.placements} == expected


def test_stats_options_match_spec() -> None:
    assert dict(_stats(LAYOUTS["landscape"]).options) == {"columns": 2}
    assert dict(_stats(LAYOUTS["vertical"]).options) == {"columns": 4}
    assert dict(_stats(LAYOUTS["square"]).options) == {"columns": 4, "max_keys": 4}


def _stats(layout):
    return next(p for p in layout.placements if p.widget == "stats")


def test_to_pixels_maps_fractions_to_box() -> None:
    assert to_pixels((0.5, 0.5, 0.25, 0.25), 1920, 1080) == Box(960, 540, 480, 270)


def test_to_pixels_rounds_each_value() -> None:
    box = to_pixels((0.025, 0.035, 0.45, 0.10), 1080, 1920)
    assert box == Box(27, 67, 486, 192)
