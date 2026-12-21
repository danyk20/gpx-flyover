"""Tests for the ffmpeg pipe encoder (WP-05). Synthetic frames only; videos are written under tmp_path."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from gpxflyover.video.encoder import EncoderError, FfmpegWriter, build_ffmpeg_cmd, ffmpeg_exe, probe_video

W, H, FPS = 64, 48, 10


def _gradient(i: int, w: int = W, h: int = H) -> np.ndarray:
    """Deterministic RGB gradient that changes with the frame index."""
    x = np.linspace(0, 255, w, dtype=np.float64)
    y = np.linspace(0, 255, h, dtype=np.float64)[:, None]
    r = np.broadcast_to(x, (h, w))
    g = np.broadcast_to(y, (h, w))
    b = np.full((h, w), (i * 8) % 256, dtype=np.float64)
    return np.stack([r, g, b], axis=-1).astype(np.uint8)


def _has_encoder(name: str) -> bool:
    result = subprocess.run([ffmpeg_exe(), "-hide_banner", "-encoders"], capture_output=True, text=True, check=False)
    return name in result.stdout


def test_ffmpeg_exe_is_available() -> None:
    exe = ffmpeg_exe()
    assert Path(exe).exists() or exe == "ffmpeg"


def test_round_trip_probe(tmp_path: Path) -> None:
    out = tmp_path / "gradient.mp4"
    with FfmpegWriter(out, W, H, FPS) as writer:
        for i in range(30):
            writer.write(_gradient(i))
    assert writer.frames_written == 30
    info = probe_video(out)
    assert info["width"] == 64
    assert info["height"] == 48
    assert info["n_frames"] == 30
    assert info["fps"] == pytest.approx(10)
    assert info["duration_s"] == pytest.approx(3.0, abs=0.15)


def test_pil_images_are_accepted(tmp_path: Path) -> None:
    out = tmp_path / "pil.mp4"
    with FfmpegWriter(out, W, H, FPS) as writer:
        for i in range(30):
            writer.write(Image.fromarray(_gradient(i)))
    assert writer.frames_written == 30
    assert probe_video(out)["n_frames"] == 30


def test_pil_rgba_is_converted_to_rgb(tmp_path: Path) -> None:
    out = tmp_path / "rgba.mp4"
    rgba = Image.new("RGBA", (W, H), (10, 20, 30, 255))
    with FfmpegWriter(out, W, H, FPS) as writer:
        writer.write(rgba)
    assert writer.frames_written == 1


def test_build_cmd_libx264_contains_expected_arguments(tmp_path: Path) -> None:
    cmd = build_ffmpeg_cmd(tmp_path / "a.mp4", 1920, 1080, 30, codec="libx264", crf=20, preset="medium")
    assert cmd[0] == ffmpeg_exe()
    assert cmd[1:3] == ["-hide_banner", "-loglevel"]
    assert cmd[cmd.index("-s") + 1] == "1920x1080"
    assert cmd[cmd.index("-r") + 1] == "30"
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    idx = cmd.index("-c:v")
    assert cmd[idx + 2 : idx + 6] == ["-preset", "medium", "-crf", "20"]
    assert cmd[cmd.index("-movflags") + 1] == "+faststart"
    assert cmd[-1] == str(tmp_path / "a.mp4")


def test_build_cmd_videotoolbox_bitrate() -> None:
    cmd = build_ffmpeg_cmd(Path("out.mp4"), 1920, 1080, 30, codec="h264_videotoolbox")
    assert cmd[cmd.index("-b:v") + 1] == "16M"
    assert "-preset" not in cmd
    assert "-crf" not in cmd


def test_build_cmd_videotoolbox_minimum_bitrate() -> None:
    cmd = build_ffmpeg_cmd(Path("out.mp4"), 64, 48, 10, codec="h264_videotoolbox")
    assert cmd[cmd.index("-b:v") + 1] == "4M"


@pytest.mark.parametrize(
    ("width", "height", "fps", "codec"),
    [
        (63, 48, 10, "libx264"),
        (64, 47, 10, "libx264"),
        (64, 48, 0, "libx264"),
        (64, 48, 10, "nope"),
    ],
)
def test_build_cmd_rejects_bad_input(width: int, height: int, fps: int, codec: str) -> None:
    with pytest.raises(ValueError):
        build_ffmpeg_cmd(Path("out.mp4"), width, height, fps, codec=codec)


def test_odd_size_raises_value_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        FfmpegWriter(tmp_path / "odd.mp4", 63, 48, FPS)
    assert not (tmp_path / "odd.mp4").exists()


def test_unknown_codec_raises_value_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        FfmpegWriter(tmp_path / "nope.mp4", W, H, FPS, codec="nope")


def test_wrong_frame_shape_raises_value_error(tmp_path: Path) -> None:
    out = tmp_path / "shape.mp4"
    with FfmpegWriter(out, W, H, FPS) as writer:
        with pytest.raises(ValueError):
            writer.write(np.zeros((H + 2, W, 3), dtype=np.uint8))
        with pytest.raises(ValueError):
            writer.write(np.zeros((H, W, 4), dtype=np.uint8))
        with pytest.raises(ValueError):
            writer.write(np.zeros((H, W, 3), dtype=np.float64))
        writer.write(_gradient(0))
    assert writer.frames_written == 1


def test_invalid_preset_raises_encoder_error(tmp_path: Path) -> None:
    out = tmp_path / "bad_preset.mp4"
    with pytest.raises(EncoderError) as excinfo, FfmpegWriter(out, W, H, FPS, preset="not-a-preset") as writer:
        for i in range(30):
            writer.write(_gradient(i))
    assert str(excinfo.value)


def test_close_is_idempotent(tmp_path: Path) -> None:
    out = tmp_path / "idem.mp4"
    writer = FfmpegWriter(out, W, H, FPS)
    writer.write(_gradient(0))
    writer.close()
    writer.close()
    assert writer.frames_written == 1
    assert out.exists()


def test_exception_inside_with_leaves_no_output(tmp_path: Path) -> None:
    out = tmp_path / "partial" / "boom.mp4"
    with pytest.raises(RuntimeError, match="boom"), FfmpegWriter(out, W, H, FPS) as writer:
        for i in range(5):
            writer.write(_gradient(i))
        raise RuntimeError("boom")
    assert not out.exists()


def test_log_path_receives_ffmpeg_stderr(tmp_path: Path) -> None:
    out = tmp_path / "logged.mp4"
    log = tmp_path / "logs" / "ffmpeg.log"
    with FfmpegWriter(out, W, H, FPS, log_path=log) as writer:
        writer.write(_gradient(0))
    assert log.exists()
    assert out.exists()


def test_writer_creates_parent_folder(tmp_path: Path) -> None:
    out = tmp_path / "new" / "nested" / "v.mp4"
    with FfmpegWriter(out, W, H, FPS) as writer:
        writer.write(_gradient(0))
    assert out.exists()


@pytest.mark.slow
def test_videotoolbox_round_trip(tmp_path: Path) -> None:
    if not _has_encoder("h264_videotoolbox"):
        pytest.skip("h264_videotoolbox encoder not available in this ffmpeg")
    out = tmp_path / "vt.mp4"
    with FfmpegWriter(out, 320, 240, FPS, codec="h264_videotoolbox") as writer:
        for i in range(30):
            writer.write(_gradient(i, 320, 240))
    info = probe_video(out)
    assert info["width"] == 320
    assert info["height"] == 240
    assert info["n_frames"] == 30
