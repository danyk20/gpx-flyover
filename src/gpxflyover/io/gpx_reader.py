"""GPX 1.0/1.1 reader (WP-02): tracks (routes as fallback) -> RawTrack.

Sensor values are read from any namespace prefix by matching local tag names. Units are kept as stored in the
file (bpm, rpm, W, °C); no conversion happens here.
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import gpxpy
from gpxpy.gpx import GPX

from gpxflyover.models import RawPoint, RawTrack

logger = logging.getLogger(__name__)

SENSOR_ALIASES: dict[str, str] = {
    "hr": "hr",
    "heartrate": "hr",
    "heart_rate": "hr",
    "cad": "cad",
    "cadence": "cad",
    "runcadence": "cad",
    "power": "power",
    "watts": "power",
    "powerinwatts": "power",
    "atemp": "temp",
    "temp": "temp",
    "temperature": "temp",
}


def read_gpx(path: Path) -> RawTrack:
    """Parse GPX 1.0/1.1 (tracks; routes as fallback) into a RawTrack. FileNotFoundError / ValueError on bad input.

    Coordinates are WGS84 degrees, elevations metres MSL, times tz-aware UTC. Segment ids count every <trkseg>
    across the file (routes continue the count after the tracks).
    """
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(path)

    try:
        with open(path, encoding="utf-8") as handle:
            gpx = gpxpy.parse(handle)
    except (gpxpy.gpx.GPXException, ValueError, SyntaxError, UnicodeDecodeError) as err:
        raise ValueError(f"invalid GPX file {path.name}: {err}") from err

    points: list[RawPoint] = []
    segment = 0
    for track in gpx.tracks:
        for seg in track.segments:
            for point in seg.points:
                points.append(_make_point(point, segment))
            segment += 1
    if not points:
        for route in gpx.routes:
            if not route.points:
                continue
            for point in route.points:
                points.append(_make_point(point, segment))
            segment += 1
        if points:
            logger.info("%s has no track points; using %d route points", path.name, len(points))

    if not points:
        raise ValueError("GPX contains no track or route points")

    return RawTrack(
        points=points,
        name=_track_name(gpx),
        activity_type=_activity_type(gpx),
        creator=gpx.creator,
        source=path,
    )


def _make_point(point: Any, segment: int) -> RawPoint:
    return RawPoint(
        lat=float(point.latitude),
        lon=float(point.longitude),
        ele=None if point.elevation is None else float(point.elevation),
        time=_utc(point.time),
        segment=segment,
        sensors=_sensors(point.extensions),
    )


def _utc(value: datetime | None) -> datetime | None:
    """None stays None; naive datetimes are taken as UTC; aware datetimes are converted to UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _sensors(extensions: list[Any] | None) -> dict[str, float]:
    """Collect known sensor values by local tag name, any namespace prefix. First occurrence wins."""
    found: dict[str, float] = {}
    for root in extensions or []:
        for element in root.iter():
            tag = element.tag if isinstance(element.tag, str) else ""
            key = SENSOR_ALIASES.get(tag.rsplit("}", 1)[-1].lower())
            if key is None or key in found or not element.text:
                continue
            try:
                value = float(element.text.strip())
            except ValueError:
                continue
            if math.isfinite(value):
                found[key] = value
    return found


def _track_name(gpx: GPX) -> str | None:
    for track in gpx.tracks:
        if track.name and track.name.strip():
            return track.name.strip()
    if gpx.name and gpx.name.strip():
        return gpx.name.strip()
    return None


def _activity_type(gpx: GPX) -> str | None:
    for track in gpx.tracks:
        if track.type and track.type.strip():
            return track.type.strip().lower()
    return None
