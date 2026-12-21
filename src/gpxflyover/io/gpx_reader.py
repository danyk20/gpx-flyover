"""io/gpx_reader.py stub (WP-02). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from pathlib import Path

from gpxflyover.models import RawTrack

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
    """Parse GPX 1.0/1.1 (tracks; routes as fallback) into a RawTrack. FileNotFoundError / ValueError on bad input."""
    raise NotImplementedError("WP-02")
