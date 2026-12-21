"""Tests for scripts/make_demo_photos.py (WP-20). Synthetic fixture only, offline."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from gpxflyover.config import load_config
from gpxflyover.enrich.photos import match_photos, read_photo_meta
from gpxflyover.enrich.timezone import resolve_timezone
from gpxflyover.geo import haversine_m
from gpxflyover.io.gpx_reader import read_gpx
from gpxflyover.processing.clean import clean_track
from gpxflyover.processing.metrics import compute_metrics

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "climb_loop.gpx"
SCRIPT = REPO_ROOT / "scripts" / "make_demo_photos.py"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("make_demo_photos", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def track_and_metrics():
    track = clean_track(read_gpx(FIXTURE))
    return track, compute_metrics(track, load_config().metrics)


def _expected_indices(dist_m: np.ndarray, count: int) -> list[int]:
    total = float(dist_m[-1])
    return [int(np.argmin(np.abs(dist_m - total * k / (count + 1)))) for k in range(1, count + 1)]


def test_three_photos_have_size_time_and_gps(script, track_and_metrics, tmp_path):
    track, metrics = track_and_metrics
    paths = script.make_demo_photos(FIXTURE, tmp_path, count=3)
    assert [p.name for p in paths] == ["photo_1.jpg", "photo_2.jpg", "photo_3.jpg"]

    tz = resolve_timezone("auto", float(track.lat[0]), float(track.lon[0]))
    expected = _expected_indices(metrics.dist_m, 3)
    for path, index in zip(paths, expected, strict=True):
        with Image.open(path) as im:
            assert im.size == (1600, 1200)
            assert im.mode == "RGB"

        meta = read_photo_meta(path)
        utc = (meta.taken_local - meta.utc_offset).replace(tzinfo=track.start_time.tzinfo)
        track_utc = track.start_time.timestamp() + float(track.t[index])
        assert abs(utc.timestamp() - track_utc) <= 1.0

        local_offset = utc.replace(tzinfo=track.start_time.tzinfo).astimezone(tz).utcoffset()
        assert meta.utc_offset == local_offset

        gap_m = float(haversine_m(meta.lat, meta.lon, track.lat[index], track.lon[index]))
        assert 9.0 <= gap_m <= 11.0
        assert meta.lon > track.lon[index]
        assert abs(meta.lat - track.lat[index]) < 1e-6


def test_match_photos_places_all_three_in_order(script, track_and_metrics, tmp_path):
    track, metrics = track_and_metrics
    paths = script.make_demo_photos(FIXTURE, tmp_path, count=3)
    cfg = load_config().photos
    tz = resolve_timezone("auto", float(track.lat[0]), float(track.lon[0]))
    metas = [read_photo_meta(p) for p in paths]

    photos = match_photos(metas, track, tz, cfg)
    assert len(photos) == 3
    assert all(p.match == "gps" for p in photos)
    assert [p.path.name for p in photos] == ["photo_1.jpg", "photo_2.jpg", "photo_3.jpg"]

    total = float(metrics.dist_m[-1])
    for photo, share in zip(photos, (0.25, 0.5, 0.75), strict=True):
        assert abs(float(metrics.dist_m[photo.point_index]) / total - share) <= 0.03


def test_count_one_picks_midpoint(script, track_and_metrics, tmp_path):
    _, metrics = track_and_metrics
    paths = script.make_demo_photos(FIXTURE, tmp_path, count=1)
    assert [p.name for p in paths] == ["photo_1.jpg"]

    meta = read_photo_meta(paths[0])
    track, _ = track_and_metrics
    total = float(metrics.dist_m[-1])
    index = int(np.argmin(np.abs(metrics.dist_m - total / 2)))
    gap_m = float(haversine_m(meta.lat, meta.lon, track.lat[index], track.lon[index]))
    assert 9.0 <= gap_m <= 11.0


def test_count_zero_raises(script, tmp_path):
    with pytest.raises(ValueError):
        script.make_demo_photos(FIXTURE, tmp_path, count=0)


def test_main_rejects_count_zero(script, tmp_path):
    with pytest.raises(SystemExit) as exc:
        script.main([str(FIXTURE), str(tmp_path), "--count", "0"])
    assert exc.value.code == 2


def test_main_prints_no_coordinates(script, track_and_metrics, tmp_path, capsys):
    track, _ = track_and_metrics
    assert script.main([str(FIXTURE), str(tmp_path), "--count", "3"]) == 0
    out = capsys.readouterr().out
    assert "photo_1.jpg" in out and "%" in out
    assert f"{float(track.lat[0]):.3f}" not in out
    assert f"{float(track.lon[0]):.3f}" not in out


def test_track_without_timestamps_raises(script, tmp_path):
    with pytest.raises(ValueError, match="timestamps"):
        script.make_demo_photos(REPO_ROOT / "tests" / "fixtures" / "no_time.gpx", tmp_path, count=3)
