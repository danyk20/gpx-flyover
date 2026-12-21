"""Tests for workdir.py (WP-18): scene hash, run paths, missing frames, manifest I/O."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from gpxflyover.config import load_config
from gpxflyover.workdir import (
    frame_path,
    missing_frames,
    paths_for_root,
    read_manifest,
    run_paths,
    scene_config,
    scene_hash,
    write_manifest,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "climb_loop.gpx"


def _cfg(**overrides: object):
    return load_config(presets=["draft"], overrides=overrides or None)


def test_scene_hash_is_stable(tmp_path: Path) -> None:
    cfg = _cfg()
    assert scene_hash(FIXTURE, cfg) == scene_hash(FIXTURE, cfg)
    assert len(scene_hash(FIXTURE, cfg)) == 64


def test_scene_hash_changes_with_gpx_bytes(tmp_path: Path) -> None:
    gpx = tmp_path / "t.gpx"
    gpx.write_bytes(FIXTURE.read_bytes())
    before = scene_hash(gpx, _cfg())
    gpx.write_bytes(FIXTURE.read_bytes() + b"\n")
    assert scene_hash(gpx, _cfg()) != before


def test_scene_hash_changes_with_scene_settings() -> None:
    base = scene_hash(FIXTURE, _cfg())
    assert scene_hash(FIXTURE, _cfg(camera={"seed": 3})) != base
    assert scene_hash(FIXTURE, _cfg(video={"fps": 12})) != base


def test_scene_hash_ignores_hud_and_encoding_settings() -> None:
    base = scene_hash(FIXTURE, _cfg())
    assert scene_hash(FIXTURE, _cfg(hud={"units": "imperial"})) == base
    assert scene_hash(FIXTURE, _cfg(renderer={"headless": False})) == base
    assert scene_hash(FIXTURE, _cfg(video={"crf": 30})) == base


def test_scene_hash_changes_with_photo_mtime(tmp_path: Path) -> None:
    photo = tmp_path / "a.jpg"
    photo.write_bytes(b"x" * 10)
    os.utime(photo, (1_700_000_000, 1_700_000_000))
    before = scene_hash(FIXTURE, _cfg(), [photo])
    os.utime(photo, (1_700_000_100, 1_700_000_100))
    assert scene_hash(FIXTURE, _cfg(), [photo]) != before


def test_scene_config_drops_ignored_keys() -> None:
    data = scene_config(_cfg())
    assert set(data) == {
        "video",
        "renderer",
        "camera",
        "timeline",
        "metrics",
        "lighting",
        "track_style",
        "labels",
        "photos",
    }
    assert "headless" not in data["renderer"]
    assert "crf" not in data["video"]
    assert "hud" not in data and "work_dir" not in data


def test_run_paths_name_is_sanitised_stem_plus_hash(tmp_path: Path) -> None:
    gpx = tmp_path / "my ride (final)!.gpx"
    gpx.write_text("x")
    h = "abcdef0123456789" * 4
    paths = run_paths(tmp_path / "work", gpx, h)
    assert paths.root == tmp_path / "work" / "my_ride_final_-abcdef0123"
    assert not (tmp_path / "work").exists()  # nothing created


def test_run_paths_cuts_long_stems() -> None:
    gpx = Path("x" * 100 + ".gpx")
    paths = run_paths(Path("/w"), gpx, "f" * 64)
    assert paths.root.name == "x" * 40 + "-" + "f" * 10


def test_paths_for_root_layout(tmp_path: Path) -> None:
    paths = paths_for_root(tmp_path)
    assert paths.frames_dir == tmp_path / "frames"
    assert paths.manifest_path == tmp_path / "manifest.json"
    assert paths.camera_path == tmp_path / "camera.json"
    assert paths.log_path == tmp_path / "render.log"
    assert frame_path(paths, 7) == tmp_path / "frames" / "000007.jpg"
    assert frame_path(paths, 7, "png").name == "000007.png"


def test_missing_frames_handles_absent_empty_and_stale_tmp(tmp_path: Path) -> None:
    paths = paths_for_root(tmp_path / "run")
    paths.frames_dir.mkdir(parents=True)
    frame_path(paths, 0).write_bytes(b"ok")
    frame_path(paths, 2).write_bytes(b"")  # empty counts as missing
    frame_path(paths, 3).write_bytes(b"ok")
    stale = paths.frames_dir / "000001.jpg.tmp"
    stale.write_bytes(b"partial")
    assert missing_frames(paths, 5, "jpg") == [1, 2, 4]
    assert not stale.exists()


def test_missing_frames_without_directory(tmp_path: Path) -> None:
    paths = paths_for_root(tmp_path / "none")
    assert missing_frames(paths, 3) == [0, 1, 2]


def test_manifest_round_trip_leaves_no_tmp(tmp_path: Path) -> None:
    paths = paths_for_root(tmp_path / "run")
    data = {"version": 1, "status": "rendering", "incomplete_frames": [3, 5], "n": 2.5}
    write_manifest(paths, data)
    assert read_manifest(paths) == data
    assert [p.name for p in paths.root.iterdir()] == ["manifest.json"]


def test_read_manifest_missing_is_empty(tmp_path: Path) -> None:
    assert read_manifest(paths_for_root(tmp_path / "nothing")) == {}


def test_read_manifest_garbage_warns_and_is_empty(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    paths = paths_for_root(tmp_path / "run")
    paths.root.mkdir(parents=True)
    paths.manifest_path.write_text("{not json", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert read_manifest(paths) == {}
    assert any("manifest" in r.message for r in caplog.records)
