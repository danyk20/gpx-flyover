"""Tests for hud/fonts.py: candidate resolution and the font cache."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import ImageFont

from gpxflyover.hud import fonts


def test_resolved_paths_exist_or_are_none() -> None:
    regular, bold = fonts.resolve_font_paths()
    assert regular is None or regular.is_file()
    assert bold is None or bold.is_file()


def test_configured_missing_path_falls_back(tmp_path: Path) -> None:
    missing = tmp_path / "nope.ttf"
    regular, bold = fonts.resolve_font_paths(regular=missing, bold=missing)
    assert regular != missing
    assert bold != missing
    assert regular is None or regular.is_file()
    assert bold is None or bold.is_file()


def test_configured_existing_path_is_used(tmp_path: Path) -> None:
    existing = tmp_path / "font.ttf"
    existing.write_bytes(b"not really a font")
    regular, bold = fonts.resolve_font_paths(regular=existing, bold=existing)
    assert regular == existing
    assert bold == existing


def test_candidates_are_tuples_of_paths() -> None:
    assert all(isinstance(p, Path) for p in fonts.REGULAR_CANDIDATES + fonts.BOLD_CANDIDATES)


def test_get_font_none_has_getbbox() -> None:
    font = fonts.get_font(None, 20)
    assert hasattr(font, "getbbox")
    assert font.getbbox("12:34") is not None


def test_get_font_path_has_getbbox() -> None:
    regular, _ = fonts.resolve_font_paths()
    if regular is None:
        pytest.skip("no system font available")
    font = fonts.get_font(regular, 20)
    assert isinstance(font, ImageFont.FreeTypeFont)
    assert font.getbbox("12:34") is not None


def test_get_font_cache_returns_same_object() -> None:
    first = fonts.get_font(None, 21)
    second = fonts.get_font(None, 21)
    assert first is second
    other = fonts.get_font(None, 22)
    assert other is not first
