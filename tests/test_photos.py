"""Tests for gpxflyover.enrich.photos (WP-13). Photos are written with Pillow into tmp_path."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from conftest import M_PER_DEG, TRACK_START, make_track
from PIL import Image

from gpxflyover.config import PhotosConfig
from gpxflyover.enrich.photos import (
    PhotoMeta,
    find_photos,
    load_photo_image,
    make_holds,
    match_photos,
    read_photo_meta,
    thin_photos,
)
from gpxflyover.models import Photo, Track


def _write_jpeg(path: Path, exif: Image.Exif | None = None, size: tuple[int, int] = (400, 200)) -> Path:
    if exif is None:
        Image.new("RGB", size, "red").save(path)
    else:
        Image.new("RGB", size, "red").save(path, exif=exif)
    return path


def _geotagged_exif(orientation: int = 6) -> Image.Exif:
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x8769] = {0x9003: "2026:12:18 10:05:00", 0x9011: "+01:00"}
    exif[0x8825] = {1: "N", 2: (47.0, 22.0, 13.2), 3: "E", 4: (8.0, 27.0, 0.0)}
    return exif


def _meta(
    name: str = "p.jpg",
    *,
    taken_local: datetime | None = None,
    utc_offset: timedelta | None = None,
    lat: float | None = None,
    lon: float | None = None,
) -> PhotoMeta:
    return PhotoMeta(
        path=Path(name),
        taken_local=taken_local,
        utc_offset=utc_offset,
        lat=lat,
        lon=lon,
        width=400,
        height=200,
    )


def _cfg(**overrides: object) -> PhotosConfig:
    return PhotosConfig(**overrides)  # type: ignore[arg-type]


def _out_and_back(n_out: int = 301) -> Track:
    """Points 0..n_out-1 go north, then the same spot list is walked back south."""
    base = make_track(n=n_out, speed=3.0, heading_deg=0.0)
    lat = np.concatenate([base.lat, base.lat[-2::-1]])
    lon = np.concatenate([base.lon, base.lon[-2::-1]])
    n = lat.shape[0]
    t = np.arange(n, dtype=np.float64)
    return dataclasses.replace(
        base,
        t=t,
        lat=lat,
        lon=lon,
        ele=np.full(n, 500.0),
        segment=np.zeros(n, dtype=np.int32),
        sensors={},
    )


def _december_track(n: int) -> Track:
    """Constant-speed track starting 2026-12-18 08:00 UTC (matches the December photo times)."""
    base = make_track(n=n, dt=1.0, speed=3.0)
    return dataclasses.replace(base, start_time=datetime(2026, 12, 18, 8, 0, 0, tzinfo=UTC))


def _photo(track_time_s: float, index: int = 0) -> Photo:
    return Photo(
        path=Path(f"ph{index}.jpg"),
        taken_utc=None,
        lat=None,
        lon=None,
        track_time_s=track_time_s,
        point_index=index,
        match="time",
        width=10,
        height=10,
    )


# ---------------------------------------------------------------- reading


def test_round_trip_exif_writes_expected_values(tmp_path: Path) -> None:
    path = _write_jpeg(tmp_path / "rotated.jpg", _geotagged_exif(orientation=6))
    meta = read_photo_meta(path)
    assert meta.taken_local == datetime(2026, 12, 18, 10, 5, 0)
    assert meta.utc_offset == timedelta(hours=1)
    assert meta.lat == pytest.approx(47.3703, abs=1e-4)
    assert meta.lon == pytest.approx(8.45, abs=1e-4)
    assert (meta.width, meta.height) == (200, 400)


def test_southern_and_western_hemispheres_are_negative(tmp_path: Path) -> None:
    exif = Image.Exif()
    exif[0x8825] = {1: "S", 2: (33.0, 52.0, 0.0), 3: "W", 4: (151.0, 12.0, 0.0)}
    meta = read_photo_meta(_write_jpeg(tmp_path / "south.jpg", exif))
    assert meta.lat == pytest.approx(-33.8667, abs=1e-4)
    assert meta.lon == pytest.approx(-151.2, abs=1e-4)


def test_no_exif_gives_none_and_image_size(tmp_path: Path) -> None:
    meta = read_photo_meta(_write_jpeg(tmp_path / "plain.png", size=(320, 240)))
    assert meta.taken_local is None
    assert meta.utc_offset is None
    assert meta.lat is None
    assert meta.lon is None
    assert (meta.width, meta.height) == (320, 240)


def test_unparseable_time_is_none(tmp_path: Path) -> None:
    exif = Image.Exif()
    exif[0x8769] = {0x9003: "not a date"}
    meta = read_photo_meta(_write_jpeg(tmp_path / "bad.jpg", exif))
    assert meta.taken_local is None


def test_find_photos_filters_suffixes_and_dot_files(tmp_path: Path) -> None:
    for name in ["b.png", "a.JPG", "d.HEIC", ".hidden.jpg", "notes.txt"]:
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "sub.jpg").mkdir()
    assert [p.name for p in find_photos(tmp_path)] == ["a.JPG", "b.png", "d.HEIC"]


def test_find_photos_rejects_non_directory(tmp_path: Path) -> None:
    file_path = tmp_path / "x.jpg"
    file_path.write_bytes(b"x")
    with pytest.raises(ValueError):
        find_photos(file_path)


# ---------------------------------------------------------------- matching


def test_gps_match_on_track() -> None:
    track = make_track(n=601, lat0=47.37, lon0=8.45, heading_deg=0.0)
    meta = _meta(lat=float(track.lat[300]), lon=float(track.lon[300]))
    photos = match_photos([meta], track, None, _cfg())
    assert len(photos) == 1
    assert abs(photos[0].point_index - 300) <= 2
    assert photos[0].match == "gps"
    assert photos[0].track_time_s == pytest.approx(track.t[photos[0].point_index])


def test_single_pass_picks_nearest_point_not_nearest_in_time() -> None:
    track = make_track(n=601, lat0=47.37, lon0=8.45, heading_deg=0.0)
    # Photo at point 300's position, but its clock says 60 s later than point 300.
    taken_utc = TRACK_START + timedelta(seconds=float(track.t[300]) + 60.0)
    meta = _meta(
        taken_local=taken_utc.replace(tzinfo=None),
        utc_offset=timedelta(0),
        lat=float(track.lat[300]),
        lon=float(track.lon[300]),
    )
    photos = match_photos([meta], track, None, _cfg())
    assert len(photos) == 1
    assert abs(photos[0].point_index - 300) <= 2
    assert photos[0].match == "gps"


def test_out_and_back_uses_time_to_pick_return_pass() -> None:
    track = _out_and_back(301)
    # Same position as point 100 on the way out; the time says the return pass (track t = 500 s).
    taken_utc = TRACK_START + timedelta(seconds=500)
    meta = _meta(
        taken_local=taken_utc.replace(tzinfo=None),
        utc_offset=timedelta(0),
        lat=float(track.lat[100]),
        lon=float(track.lon[100]),
    )
    photos = match_photos([meta], track, None, _cfg())
    assert len(photos) == 1
    assert abs(photos[0].point_index - 500) <= 2
    assert photos[0].match == "gps"


def test_time_only_photo_uses_timezone() -> None:
    track = _december_track(7201)
    # 10:05 Zurich winter time (UTC+1) is 09:05 UTC, i.e. 3900 s after the 08:00 UTC track start.
    meta = _meta(taken_local=datetime(2026, 12, 18, 10, 5, 0))
    photos = match_photos([meta], track, ZoneInfo("Europe/Zurich"), _cfg())
    assert len(photos) == 1
    assert photos[0].match == "time"
    assert abs(photos[0].point_index - 3900) <= 1
    assert photos[0].track_time_s == pytest.approx(3900.0)


def test_far_photo_without_time_is_skipped() -> None:
    track = make_track(n=601, lat0=47.37, lon0=8.45)
    far_lat = float(track.lat[100]) + 2000.0 / M_PER_DEG
    meta = _meta(lat=far_lat, lon=float(track.lon[100]))
    assert match_photos([meta], track, None, _cfg()) == []


def test_time_offset_shifts_time_match() -> None:
    track = _december_track(7201)
    meta = _meta(taken_local=datetime(2026, 12, 18, 8, 30, 0))  # no zone: UTC, i.e. t = 1800 s
    without = match_photos([meta], track, None, _cfg())
    shifted = match_photos([meta], track, None, _cfg(time_offset_s=-600.0))
    assert abs(without[0].point_index - 1800) <= 1
    assert abs(shifted[0].point_index - 1200) <= 1


def test_photo_outside_time_window_is_skipped() -> None:
    track = make_track(n=601)
    meta = _meta(taken_local=datetime(2026, 12, 18, 12, 0, 0), utc_offset=timedelta(0))
    assert match_photos([meta], track, None, _cfg()) == []


def test_max_photos_keeps_evenly_spread_subset() -> None:
    track = make_track(n=601)
    metas = [_meta(f"p{i}.jpg", lat=float(track.lat[i * 50]), lon=float(track.lon[i * 50])) for i in range(10)]
    photos = match_photos(metas, track, None, _cfg(max_photos=3))
    assert len(photos) == 3
    times = [p.track_time_s for p in photos]
    assert times == sorted(times)
    assert times[0] == pytest.approx(0.0)
    assert times[-1] == pytest.approx(450.0)


def test_photos_sorted_by_track_time() -> None:
    track = make_track(n=601)
    metas = [
        _meta("late.jpg", lat=float(track.lat[400]), lon=float(track.lon[400])),
        _meta("early.jpg", lat=float(track.lat[10]), lon=float(track.lon[10])),
    ]
    photos = match_photos(metas, track, None, _cfg())
    assert [p.path.name for p in photos] == ["early.jpg", "late.jpg"]


# ---------------------------------------------------------------- thinning and holds


def test_thin_photos_drops_close_neighbours() -> None:
    photos = [_photo(t, i) for i, t in enumerate([0.0, 2.0, 5.0, 10.0, 11.0])]
    kept = thin_photos(photos, 4.0)
    assert [p.track_time_s for p in kept] == [0.0, 5.0, 10.0]


def test_make_holds_reasons_and_zero_duration() -> None:
    photos = [_photo(10.0, 0), _photo(20.0, 1)]
    holds = make_holds(photos, 2.0)
    assert [h.reason for h in holds] == ["photo:0", "photo:1"]
    assert [h.track_time_s for h in holds] == [10.0, 20.0]
    assert all(h.duration_s == 2.0 for h in holds)
    assert make_holds(photos, 0.0) == []


# ---------------------------------------------------------------- image loading


def test_load_photo_image_fits_and_transposes(tmp_path: Path) -> None:
    path = _write_jpeg(tmp_path / "rot.jpg", _geotagged_exif(orientation=6), size=(400, 200))
    image = load_photo_image(path, 100, 100)
    assert image.mode == "RGB"
    # Oriented size is 200 x 400 (portrait); fitting into 100 x 100 gives 50 x 100.
    assert image.size == (50, 100)


def test_load_photo_image_rejects_non_positive_bounds(tmp_path: Path) -> None:
    path = _write_jpeg(tmp_path / "a.jpg")
    with pytest.raises(ValueError):
        load_photo_image(path, 0, 10)
