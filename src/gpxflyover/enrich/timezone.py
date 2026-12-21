"""enrich/timezone.py stub (WP-13). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from zoneinfo import ZoneInfo


def timezone_for(lat: float, lon: float) -> ZoneInfo:
    """IANA zone at the position (timezonefinder); UTC if unknown."""
    raise NotImplementedError("WP-13")


def resolve_timezone(setting: str, lat: float, lon: float) -> ZoneInfo:
    """ "auto" -> timezone_for(lat, lon); otherwise ZoneInfo(setting) (ValueError if unknown)."""
    raise NotImplementedError("WP-13")
