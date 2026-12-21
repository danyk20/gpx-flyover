"""Timezone resolution for the activity position (WP-13).

Uses timezonefinder offline; the finder is created once per process and cached.
"""

from __future__ import annotations

import functools
import logging
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from timezonefinder import TimezoneFinder

logger = logging.getLogger(__name__)


@functools.lru_cache(maxsize=1)
def _finder() -> TimezoneFinder:
    """Process-wide offline timezone finder (loaded lazily, reused)."""
    return TimezoneFinder(in_memory=True)


def timezone_for(lat: float, lon: float) -> ZoneInfo:
    """IANA zone at the position (timezonefinder); UTC if unknown."""
    try:
        name = _finder().timezone_at(lng=float(lon), lat=float(lat))
    except Exception:  # timezonefinder can raise on out-of-range input; fall back to UTC
        logger.warning("timezone lookup failed; using UTC", exc_info=True)
        return ZoneInfo("UTC")
    if not name:
        return ZoneInfo("UTC")
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        logger.warning("timezone %r is not known to zoneinfo; using UTC", name)
        return ZoneInfo("UTC")


def resolve_timezone(setting: str, lat: float, lon: float) -> ZoneInfo:
    """ "auto" -> timezone_for(lat, lon); otherwise ZoneInfo(setting) (ValueError if unknown)."""
    if setting == "auto":
        return timezone_for(lat, lon)
    try:
        return ZoneInfo(setting)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown timezone {setting!r}") from exc
