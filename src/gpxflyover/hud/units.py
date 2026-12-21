"""Number formatting for everything shown in the HUD. Only this module converts units.

Internal units: metres, seconds, m/s. Every ``format_*`` returns ``(value, unit)`` strings;
missing values (NaN or None) render as ``"--"`` / ``"--:--"``.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, tzinfo

Formatted = tuple[str, str]  # (value, unit)

_MILE_M = 1609.344
_KMH_PER_MPS = 3.6
_MPH_PER_MPS = 2.236936
_FT_PER_M = 3.28084
_PACE_MIN_SPEED_MPS = 0.5
_PACE_MAX_S = 59 * 60 + 59
_GRADE_FLAT_PCT = 0.05
_UNITS = ("metric", "imperial")
_MISSING = "--"


def _is_missing(value: float | None) -> bool:
    return value is None or math.isnan(value)


def _check_units(units: str) -> None:
    if units not in _UNITS:
        raise ValueError(f"units must be 'metric' or 'imperial', got {units!r}")


def format_pace(speed_mps: float, units: str) -> Formatted:  # ("5:12", "/km") ; "--:--" if < 0.5 m/s or NaN
    """Pace as ``m:ss`` per km (metric) or per mile (imperial)."""
    _check_units(units)
    unit = "/km" if units == "metric" else "/mi"
    if _is_missing(speed_mps) or speed_mps < _PACE_MIN_SPEED_MPS:
        return ("--:--", unit)
    unit_m = 1000.0 if units == "metric" else _MILE_M
    seconds = round(unit_m / speed_mps)
    if seconds > _PACE_MAX_S:
        return ("--:--", unit)
    return (f"{seconds // 60}:{seconds % 60:02d}", unit)


def format_speed(speed_mps: float, units: str) -> Formatted:  # ("12.3", "km/h") / ("7.6", "mph")
    """Speed with one decimal, km/h (metric) or mph (imperial)."""
    _check_units(units)
    if _is_missing(speed_mps):
        return (_MISSING, "km/h" if units == "metric" else "mph")
    if units == "metric":
        return (f"{speed_mps * _KMH_PER_MPS:.1f}", "km/h")
    return (f"{speed_mps * _MPH_PER_MPS:.1f}", "mph")


def format_distance(m: float, units: str) -> Formatted:  # ("4.27", "km") / ("2.65", "mi")
    """Distance in km or mi: two decimals below 100 units, otherwise one."""
    _check_units(units)
    unit = "km" if units == "metric" else "mi"
    if _is_missing(m):
        return (_MISSING, unit)
    value = m / 1000.0 if units == "metric" else m / _MILE_M
    decimals = 2 if value < 100 else 1
    return (f"{value:.{decimals}f}", unit)


def format_elevation(m: float, units: str) -> Formatted:  # ("543", "m") / ("1781", "ft"); "--" if NaN
    """Elevation as an integer in metres or feet."""
    _check_units(units)
    if units == "metric":
        return (_MISSING if _is_missing(m) else f"{round(m)}", "m")
    return (_MISSING if _is_missing(m) else f"{round(m * _FT_PER_M)}", "ft")


def format_duration(s: float) -> str:  # "42:10", "1:02:03"
    """Duration as ``M:SS`` below one hour, else ``H:MM:SS``. Negative values clamp to 0."""
    if _is_missing(s):
        return "--:--"
    total = max(0, round(s))
    hours, rest = divmod(total, 3600)
    minutes, seconds = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def format_grade(pct: float) -> Formatted:  # ("+4.5", "%"), ("-12", "%")
    """Gradient in %: one decimal below 10 %, else integer. Within ±0.05 % shows ``"0.0"``."""
    if _is_missing(pct):
        return (_MISSING, "%")
    if abs(pct) <= _GRADE_FLAT_PCT:
        return ("0.0", "%")
    sign = "+" if pct > 0 else ""
    if abs(pct) < 10:
        return (f"{sign}{pct:.1f}", "%")
    return (f"{sign}{round(pct)}", "%")


def format_vspeed(m_per_h: float, units: str) -> Formatted:  # ("+620", "m/h")
    """Vertical speed as a signed integer in m/h or ft/h."""
    _check_units(units)
    unit = "m/h" if units == "metric" else "ft/h"
    if _is_missing(m_per_h):
        return (_MISSING, unit)
    value = m_per_h if units == "metric" else m_per_h * _FT_PER_M
    return (f"{round(value):+d}", unit)


def format_hr(bpm: float) -> Formatted:  # ("172", "bpm"); "--" if NaN
    """Heart rate as an integer in bpm."""
    if _is_missing(bpm):
        return (_MISSING, "bpm")
    return (f"{round(bpm)}", "bpm")


def format_cadence(
    value: float, multiplier: float
) -> Formatted:  # ("154", "spm") if multiplier == 2 else ("88", "rpm")
    """Cadence: raw value times multiplier as an integer; ``spm`` for steps (multiplier 2), else ``rpm``."""
    unit = "spm" if multiplier == 2 else "rpm"
    if _is_missing(value):
        return (_MISSING, unit)
    return (f"{round(value * multiplier)}", unit)


def format_power(watts: float) -> Formatted:  # ("245", "W")
    """Power as an integer in watts."""
    if _is_missing(watts):
        return (_MISSING, "W")
    return (f"{round(watts)}", "W")


def format_temp(celsius: float, units: str) -> Formatted:  # ("4", "°C") / ("39", "°F")
    """Temperature as an integer in °C or °F."""
    _check_units(units)
    if units == "metric":
        return (_MISSING if _is_missing(celsius) else f"{round(celsius)}", "°C")
    return (_MISSING if _is_missing(celsius) else f"{round(celsius * 9.0 / 5.0 + 32.0)}", "°F")


def format_clock(utc: datetime | None, tz: tzinfo | None) -> str:  # "09:53"; "--:--" if None
    """Local clock time ``HH:MM`` of a UTC instant in ``tz`` (UTC when ``tz`` is None)."""
    if utc is None:
        return "--:--"
    return utc.astimezone(tz or UTC).strftime("%H:%M")


def resolve_speed_mode(mode: str, activity_type: str | None) -> str:  # "pace" | "speed"
    """Non-``auto`` modes pass through; ``auto`` gives ``pace`` for running activities, else ``speed``."""
    if mode != "auto":
        return mode
    return "pace" if "run" in (activity_type or "").lower() else "speed"


def resolve_cadence_multiplier(activity_type: str | None) -> float:  # 2.0 run/walk/hike, else 1.0
    """Cadence multiplier: 2.0 (steps per minute) for running, walking or hiking, else 1.0."""
    kind = (activity_type or "").lower()
    return 2.0 if any(word in kind for word in ("run", "walk", "hik")) else 1.0


def hr_zone(bpm: float, hr_max: float | None) -> int:  # 0 unknown, else 1..5
    """Heart-rate zone 1..5 from the share of ``hr_max``; 0 when either value is unknown.

    Raises:
        ValueError: if ``hr_max`` is known but not positive.
    """
    if _is_missing(bpm) or _is_missing(hr_max):
        return 0
    if hr_max <= 0:
        raise ValueError(f"hr_max must be positive, got {hr_max}")
    pct = bpm / hr_max
    if pct < 0.6:
        return 1
    if pct < 0.7:
        return 2
    if pct < 0.8:
        return 3
    if pct < 0.9:
        return 4
    return 5
