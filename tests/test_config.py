"""Tests for gpxflyover.config (presets, size computation, layered loading)."""

from __future__ import annotations

from typing import Any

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


# ---------------------------------------------------------------- video encoding
@pytest.mark.parametrize(
    ("old", "expected"),
    [
        # the old defaults, as every run manifest from before HEVC, VP9 and AV1 records them: today's defaults
        ({"codec": "libx264", "crf": 18, "x264_preset": "slow"}, ("h264", "auto", None)),
        ({"codec": "libx264"}, ("h264", "auto", None)),
        # a CRF someone chose: still libx264 at that CRF
        ({"codec": "libx264", "crf": 23}, ("h264", "software", 23)),
        # VideoToolbox ignored crf
        ({"codec": "h264_videotoolbox", "crf": 18}, ("h264", "hardware", None)),
        ({"codec": "hevc", "crf": 18}, ("hevc", "auto", 18)),
    ],
)
def test_older_codec_names_still_load(old: dict[str, Any], expected: tuple[str, str, int | None]) -> None:
    video = AppConfig.model_validate({"video": old}).video
    assert (video.codec, video.encoder, video.crf) == expected


def test_an_explicit_encoder_wins_over_an_older_codec_name() -> None:
    assert VideoConfig.model_validate({"codec": "libx264", "crf": 23, "encoder": "auto"}).encoder == "auto"


def test_encoding_defaults() -> None:
    video = VideoConfig()
    assert (video.codec, video.encoder, video.bitrate_mbps, video.crf, video.vt_quality) == (
        "h264",
        "auto",
        None,
        None,
        None,
    )


@pytest.mark.parametrize(
    "values",
    [{"codec": "h265"}, {"encoder": "gpu"}, {"bitrate_mbps": 0}, {"crf": 64}, {"vt_quality": 101}, {"vt_quality": 0}],
)
def test_encoding_values_are_checked(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        VideoConfig.model_validate(values)


def test_track_altitude_defaults_to_the_ground() -> None:
    assert AppConfig().track_style.altitude == "ground"
    assert load_config(overrides={"track_style": {"altitude": "gps"}}).track_style.altitude == "gps"
    with pytest.raises(ValidationError):
        load_config(overrides={"track_style": {"altitude": "barometer"}})
