"""Tests for gpxflyover.enrich.timezone (WP-13)."""

from __future__ import annotations

from zoneinfo import ZoneInfo

import pytest

from gpxflyover.enrich.timezone import resolve_timezone, timezone_for


def test_timezone_for_zurich() -> None:
    assert timezone_for(47.37, 8.45).key == "Europe/Zurich"


def test_timezone_for_mid_ocean_returns_zoneinfo() -> None:
    zone = timezone_for(0.0, -30.0)
    assert isinstance(zone, ZoneInfo)


def test_resolve_timezone_explicit_name() -> None:
    assert resolve_timezone("UTC", 47.37, 8.45).key == "UTC"


def test_resolve_timezone_auto_uses_position() -> None:
    assert resolve_timezone("auto", 47.37, 8.45).key == "Europe/Zurich"


def test_resolve_timezone_unknown_name_raises() -> None:
    with pytest.raises(ValueError, match="unknown timezone 'Mars/Olympus'"):
        resolve_timezone("Mars/Olympus", 0.0, 0.0)
