"""Tests for io/gpx_reader.py (WP-02)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from gpxflyover.io.gpx_reader import read_gpx


def _assert_utc_times(points) -> None:
    for p in points:
        if p.time is not None:
            assert p.time.tzinfo is not None
            assert p.time.utcoffset() == timedelta(0)


def test_demo_activity(demo_gpx: Path) -> None:
    track = read_gpx(demo_gpx)
    assert len(track.points) == 1198
    assert track.name  # the export names its track
    assert track.activity_type == "running"
    assert track.creator == "Garmin Connect"
    assert track.points[0].time == datetime(2026, 12, 18, 8, 53, 46, tzinfo=UTC)
    assert all("hr" in p.sensors and "cad" in p.sensors for p in track.points)
    hrs = [p.sensors["hr"] for p in track.points]
    assert min(hrs) == 108
    assert max(hrs) == 191
    assert all(p.segment == 0 for p in track.points)
    assert track.points[0].ele == pytest.approx(543.4, abs=0.05)
    _assert_utc_times(track.points)


def test_garmin_extensions(fixtures_dir: Path) -> None:
    track = read_gpx(fixtures_dir / "garmin_ext.gpx")
    assert all({"hr", "cad", "power"} <= p.sensors.keys() for p in track.points)
    assert track.points[0].sensors["power"] == 200
    assert track.activity_type == "running"
    assert track.name == "Ext Test"


def test_multi_segment(fixtures_dir: Path) -> None:
    track = read_gpx(fixtures_dir / "multi_segment.gpx")
    assert len(track.points) == 100
    assert {p.segment for p in track.points} == {0, 1}


def test_no_time(fixtures_dir: Path) -> None:
    track = read_gpx(fixtures_dir / "no_time.gpx")
    assert all(p.time is None for p in track.points)


def test_no_ele(fixtures_dir: Path) -> None:
    track = read_gpx(fixtures_dir / "no_ele.gpx")
    assert all(p.ele is None for p in track.points)


def test_route_only(fixtures_dir: Path) -> None:
    track = read_gpx(fixtures_dir / "route_only.gpx")
    assert len(track.points) == 20
    # Name comes from <trk>/<metadata> only; the <rte><name> is not used (WP-02 spec).
    assert track.name is None


def test_naive_time_becomes_utc(fixtures_dir: Path) -> None:
    track = read_gpx(fixtures_dir / "naive_time.gpx")
    assert all(p.time is not None for p in track.points)
    assert all(p.time.tzinfo is not None and p.time.utcoffset() == timedelta(0) for p in track.points)
    _assert_utc_times(track.points)


def test_empty_file_raises(fixtures_dir: Path) -> None:
    with pytest.raises(ValueError, match="no track or route points"):
        read_gpx(fixtures_dir / "empty.gpx")


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        read_gpx(tmp_path / "does_not_exist.gpx")


def test_garbage_file_raises(tmp_path: Path) -> None:
    bad = tmp_path / "garbage.gpx"
    bad.write_text("this is not xml <<<>>>", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid GPX file garbage.gpx"):
        read_gpx(bad)


def test_sensor_aliases_and_first_wins(tmp_path: Path) -> None:
    gpx = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<gpx version="1.1" creator="t" xmlns="http://www.topografix.com/GPX/1/1" '
        'xmlns:ns3="http://www.garmin.com/xmlschemas/TrackPointExtension/v1">\n'
        "<trk><trkseg>\n"
        '<trkpt lat="46.0" lon="7.0"><extensions>'
        "<ns3:TrackPointExtension><ns3:hr>99</ns3:hr><ns3:hr>120</ns3:hr></ns3:TrackPointExtension>"
        "<PowerInWatts>250</PowerInWatts><temperature>12.5</temperature>"
        "</extensions></trkpt>\n"
        '<trkpt lat="46.1" lon="7.0"><extensions><ns3:RunCadence>88</ns3:RunCadence>'
        "<heartrate>not-a-number</heartrate></extensions></trkpt>\n"
        "</trkseg></trk></gpx>\n"
    )
    path = tmp_path / "aliases.gpx"
    path.write_text(gpx, encoding="utf-8")
    track = read_gpx(path)
    first, second = track.points
    assert first.sensors == {"hr": 99.0, "power": 250.0, "temp": 12.5}
    assert second.sensors == {"cad": 88.0}
    assert first.time is None and first.ele is None


def test_name_falls_back_to_gpx_name_and_type_lowercased(tmp_path: Path) -> None:
    gpx = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<gpx version="1.1" creator="t" xmlns="http://www.topografix.com/GPX/1/1">\n'
        "<metadata><name>Meta name</name></metadata>\n"
        "<trk><name>  </name><type> Cycling </type><trkseg>\n"
        '<trkpt lat="46.0" lon="7.0"/>\n'
        "</trkseg></trk></gpx>\n"
    )
    path = tmp_path / "meta.gpx"
    path.write_text(gpx, encoding="utf-8")
    track = read_gpx(path)
    assert track.name == "Meta name"
    assert track.activity_type == "cycling"
    assert track.source == path
