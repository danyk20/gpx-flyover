"""Tests for hud/units.py: formatting rules, imperial variants, NaN handling."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from gpxflyover.hud import units

NAN = float("nan")


def test_format_pace_examples() -> None:
    assert units.format_pace(3.205, "metric") == ("5:12", "/km")
    assert units.format_pace(3.205, "imperial") == ("8:22", "/mi")


def test_format_pace_missing_and_limits() -> None:
    assert units.format_pace(0.4, "metric") == ("--:--", "/km")
    assert units.format_pace(NAN, "imperial") == ("--:--", "/mi")
    assert units.format_pace(0.5, "metric") == ("33:20", "/km")  # slowest accepted pace
    assert units.format_pace(1000 / (60 * 60), "metric") == ("--:--", "/km")
    with pytest.raises(ValueError):
        units.format_pace(3.0, "furlongs")


def test_format_speed_examples() -> None:
    assert units.format_speed(3.0, "metric") == ("10.8", "km/h")
    assert units.format_speed(3.0, "imperial") == ("6.7", "mph")


def test_format_speed_nan() -> None:
    assert units.format_speed(NAN, "metric") == ("--", "km/h")
    assert units.format_speed(NAN, "imperial") == ("--", "mph")


def test_format_distance_examples() -> None:
    assert units.format_distance(4270, "metric") == ("4.27", "km")
    assert units.format_distance(123456, "metric") == ("123.5", "km")
    assert units.format_distance(4270, "imperial") == ("2.65", "mi")


def test_format_distance_nan() -> None:
    assert units.format_distance(NAN, "metric") == ("--", "km")
    assert units.format_distance(NAN, "imperial") == ("--", "mi")


def test_format_elevation_examples() -> None:
    assert units.format_elevation(543.4, "metric") == ("543", "m")
    assert units.format_elevation(542.9, "imperial") == ("1781", "ft")


def test_format_elevation_nan() -> None:
    assert units.format_elevation(NAN, "metric") == ("--", "m")
    assert units.format_elevation(NAN, "imperial") == ("--", "ft")


def test_format_duration_examples() -> None:
    assert units.format_duration(2530) == "42:10"
    assert units.format_duration(3723) == "1:02:03"
    assert units.format_duration(5) == "0:05"
    assert units.format_duration(0) == "0:00"


def test_format_duration_nan_and_negative() -> None:
    assert units.format_duration(NAN) == "--:--"
    assert units.format_duration(-3) == "0:00"


def test_format_grade_examples() -> None:
    assert units.format_grade(4.47) == ("+4.5", "%")
    assert units.format_grade(-12.3) == ("-12", "%")
    assert units.format_grade(-4.47) == ("-4.5", "%")


def test_format_grade_flat_and_nan() -> None:
    assert units.format_grade(0.04) == ("0.0", "%")
    assert units.format_grade(-0.05) == ("0.0", "%")
    assert units.format_grade(NAN) == ("--", "%")


def test_format_vspeed_examples() -> None:
    assert units.format_vspeed(620.4, "metric") == ("+620", "m/h")
    assert units.format_vspeed(-620.4, "metric") == ("-620", "m/h")
    assert units.format_vspeed(100.0, "imperial") == ("+328", "ft/h")


def test_format_vspeed_nan() -> None:
    assert units.format_vspeed(NAN, "metric") == ("--", "m/h")
    assert units.format_vspeed(NAN, "imperial") == ("--", "ft/h")


def test_format_hr_examples() -> None:
    assert units.format_hr(171.6) == ("172", "bpm")
    assert units.format_hr(NAN) == ("--", "bpm")


def test_format_cadence_examples() -> None:
    assert units.format_cadence(77, 2.0) == ("154", "spm")
    assert units.format_cadence(88, 1.0) == ("88", "rpm")


def test_format_cadence_nan() -> None:
    assert units.format_cadence(NAN, 2.0) == ("--", "spm")
    assert units.format_cadence(NAN, 1.0) == ("--", "rpm")


def test_format_power_examples() -> None:
    assert units.format_power(245.4) == ("245", "W")
    assert units.format_power(NAN) == ("--", "W")


def test_format_temp_examples() -> None:
    assert units.format_temp(4.2, "imperial") == ("40", "°F")
    assert units.format_temp(4.2, "metric") == ("4", "°C")
    assert units.format_temp(NAN, "metric") == ("--", "°C")
    assert units.format_temp(NAN, "imperial") == ("--", "°F")


def test_format_clock_examples() -> None:
    utc = datetime(2026, 6, 1, 8, 53, tzinfo=UTC)
    assert units.format_clock(utc, ZoneInfo("Europe/Zurich")) == "10:53"
    assert units.format_clock(datetime(2026, 1, 15, 8, 53, tzinfo=UTC), ZoneInfo("Europe/Zurich")) == "09:53"
    assert units.format_clock(utc, None) == "08:53"


def test_format_clock_none() -> None:
    assert units.format_clock(None, ZoneInfo("Europe/Zurich")) == "--:--"
    assert units.format_clock(None, None) == "--:--"


def test_resolve_speed_mode() -> None:
    assert units.resolve_speed_mode("speed", "running") == "speed"
    assert units.resolve_speed_mode("pace", "cycling") == "pace"
    assert units.resolve_speed_mode("auto", "Running") == "pace"
    assert units.resolve_speed_mode("auto", "trail run") == "pace"
    assert units.resolve_speed_mode("auto", "cycling") == "speed"
    assert units.resolve_speed_mode("auto", None) == "speed"


def test_resolve_cadence_multiplier() -> None:
    assert units.resolve_cadence_multiplier("running") == 2.0
    assert units.resolve_cadence_multiplier("Walking") == 2.0
    assert units.resolve_cadence_multiplier("hiking") == 2.0
    assert units.resolve_cadence_multiplier("cycling") == 1.0
    assert units.resolve_cadence_multiplier(None) == 1.0


def test_hr_zone_boundaries() -> None:
    assert units.hr_zone(113, 190) == 1  # just below 0.6
    assert units.hr_zone(114, 190) == 2  # exactly 0.6 -> zone 2 (lower bound inclusive)
    assert units.hr_zone(133, 190) == 3  # exactly 0.7 -> zone 3
    assert units.hr_zone(152, 190) == 4  # exactly 0.8 -> zone 4
    assert units.hr_zone(171, 190) == 5  # exactly 0.9 -> zone 5
    assert units.hr_zone(100, 190) == 1
    assert units.hr_zone(120, 190) == 2
    assert units.hr_zone(140, 190) == 3
    assert units.hr_zone(160, 190) == 4
    assert units.hr_zone(180, 190) == 5


def test_hr_zone_unknown() -> None:
    assert units.hr_zone(NAN, 190) == 0
    assert units.hr_zone(150, None) == 0
    assert units.hr_zone(150, NAN) == 0


def test_hr_zone_rejects_non_positive_max() -> None:
    with pytest.raises(ValueError):
        units.hr_zone(150, 0)


def test_missing_values_are_not_infinite() -> None:
    # NaN never leaks into output strings
    for text, _unit in (
        units.format_speed(NAN, "metric"),
        units.format_hr(NAN),
        units.format_power(NAN),
    ):
        assert "nan" not in text.lower()
    assert math.isnan(NAN)
