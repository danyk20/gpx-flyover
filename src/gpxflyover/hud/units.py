"""hud/units.py stub (WP-04). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from datetime import datetime, tzinfo

Formatted = tuple[str, str]  # (value, unit)


def format_pace(speed_mps: float, units: str) -> Formatted:  # ("5:12", "/km"); "--:--" if < 0.5 m/s or NaN
    raise NotImplementedError("WP-04")


def format_speed(speed_mps: float, units: str) -> Formatted:  # ("12.3", "km/h") / ("7.6", "mph")
    raise NotImplementedError("WP-04")


def format_distance(m: float, units: str) -> Formatted:  # ("4.27", "km") / ("2.65", "mi")
    raise NotImplementedError("WP-04")


def format_elevation(m: float, units: str) -> Formatted:  # ("543", "m") / ("1781", "ft"); "--" if NaN
    raise NotImplementedError("WP-04")


def format_duration(s: float) -> str:  # "42:10", "1:02:03"
    raise NotImplementedError("WP-04")


def format_grade(pct: float) -> Formatted:  # ("+4.5", "%"), ("-12", "%")
    raise NotImplementedError("WP-04")


def format_vspeed(m_per_h: float, units: str) -> Formatted:  # ("+620", "m/h")
    raise NotImplementedError("WP-04")


def format_hr(bpm: float) -> Formatted:  # ("172", "bpm"); "--" if NaN
    raise NotImplementedError("WP-04")


def format_cadence(
    value: float, multiplier: float
) -> Formatted:  # ("154", "spm") if multiplier == 2 else ("88", "rpm")
    raise NotImplementedError("WP-04")


def format_power(watts: float) -> Formatted:  # ("245", "W")
    raise NotImplementedError("WP-04")


def format_temp(celsius: float, units: str) -> Formatted:  # ("4", "°C") / ("39", "°F")
    raise NotImplementedError("WP-04")


def format_clock(utc: datetime | None, tz: tzinfo | None) -> str:  # "09:53"; "--:--" if None
    raise NotImplementedError("WP-04")


def resolve_speed_mode(mode: str, activity_type: str | None) -> str:  # "pace" | "speed"
    raise NotImplementedError("WP-04")


def resolve_cadence_multiplier(activity_type: str | None) -> float:  # 2.0 run/walk/hike, else 1.0
    raise NotImplementedError("WP-04")


def hr_zone(bpm: float, hr_max: float | None) -> int:  # 0 unknown, else 1..5
    raise NotImplementedError("WP-04")
