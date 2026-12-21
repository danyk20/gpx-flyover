"""Every synthetic GPX fixture exists and is well-formed XML."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

FIXTURE_NAMES = (
    "straight_line.gpx",
    "climb_loop.gpx",
    "with_pause.gpx",
    "garmin_ext.gpx",
    "multi_segment.gpx",
    "no_time.gpx",
    "no_ele.gpx",
    "spike.gpx",
    "minimal.gpx",
    "empty.gpx",
    "route_only.gpx",
    "naive_time.gpx",
)


@pytest.mark.parametrize("name", FIXTURE_NAMES)
def test_fixture_exists_and_parses(fixtures_dir, name: str) -> None:
    path = fixtures_dir / name
    assert path.is_file(), f"missing fixture {path}"
    root = ET.parse(path).getroot()
    assert root.tag.endswith("gpx")


def test_fixture_generator_is_present(fixtures_dir) -> None:
    assert (fixtures_dir / "make_fixtures.py").is_file()
