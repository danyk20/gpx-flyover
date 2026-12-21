"""Tests for gpxflyover.config (presets, size computation, layered loading)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from gpxflyover.config import AppConfig, VideoConfig, available_presets, load_config


def test_defaults_validate() -> None:
    cfg = AppConfig()
    assert cfg.video.fps >= 1


def test_default_landscape_size() -> None:
    assert VideoConfig().size() == (1920, 1080)


def test_vertical_preset_size() -> None:
    cfg = load_config(presets=["vertical"])
    assert cfg.video.size() == (1080, 1920)


def test_draft_preset_on_landscape() -> None:
    cfg = load_config(presets=["landscape", "draft"])
    assert cfg.video.size() == (640, 360)
    assert cfg.video.fps == 10


def test_vertical_and_draft_combined() -> None:
    cfg = load_config(presets=["vertical", "draft"])
    assert cfg.video.size() == (360, 640)


def test_available_presets_cover_shipped_files() -> None:
    assert set(available_presets()) >= {"landscape", "vertical", "square", "draft"}


def test_yaml_file_and_overrides_precedence(tmp_path) -> None:
    path = tmp_path / "run.yaml"
    path.write_text("video:\n  fps: 24\n  duration_s: 30.0\n", encoding="utf-8")
    cfg = load_config(path, presets=["draft"], overrides={"video": {"fps": 12}})
    assert cfg.video.fps == 12  # override beats file
    assert cfg.video.duration_s == 30.0  # file beats defaults
    assert cfg.video.scale == pytest.approx(0.3333)  # preset survives where nothing overrides it


def test_unknown_key_is_rejected() -> None:
    with pytest.raises(ValidationError):
        load_config(overrides={"video": {"no_such_key": 1}})


def test_unknown_preset_raises_key_error() -> None:
    with pytest.raises(KeyError):
        load_config(presets=["does-not-exist"])
