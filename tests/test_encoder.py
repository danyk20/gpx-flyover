"""Tests for the ffmpeg pipe encoder (WP-05). Synthetic frames only; videos are written under tmp_path."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from gpxflyover.video import encoder as encoder_mod
from gpxflyover.video.encoder import (
    DEFAULT_CRF,
    DEFAULT_VT_QUALITY,
    EncoderError,
    FfmpegWriter,
    VideoEncoder,
    available_encoders,
    build_ffmpeg_cmd,
    check_container,
    ffmpeg_exe,
    hardware_encoder,
    probe_video,
    select_encoder,
)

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


def _arg(cmd: list[str], flag: str) -> str:
    return cmd[cmd.index(flag) + 1]


def test_build_cmd_libx264_contains_expected_arguments(tmp_path: Path) -> None:
    encoder = VideoEncoder("h264", "libx264", False, quality=20, preset="medium")
    cmd = build_ffmpeg_cmd(tmp_path / "a.mp4", 1920, 1080, 30, encoder)
    assert cmd[0] == ffmpeg_exe()
    assert cmd[1:3] == ["-hide_banner", "-loglevel"]
    assert _arg(cmd, "-s") == "1920x1080"
    assert _arg(cmd, "-r") == "30"
    idx = cmd.index("-c:v")
    assert cmd[idx : idx + 6] == ["-c:v", "libx264", "-preset", "medium", "-crf", "20"]
    assert _arg(cmd, "-g") == "150"  # a keyframe every 5 s
    assert _arg(cmd, "-pix_fmt") == "rgb24" and cmd[cmd.index("-pix_fmt", idx) + 1] == "yuv420p"
    assert _arg(cmd, "-movflags") == "+faststart"
    assert "-tag:v" not in cmd
    assert cmd[-1] == str(tmp_path / "a.mp4")


def test_build_cmd_default_is_libx264_at_its_default_crf() -> None:
    cmd = build_ffmpeg_cmd(Path("out.mp4"), 64, 48, 10)
    assert _arg(cmd, "-c:v") == "libx264"
    assert _arg(cmd, "-crf") == str(DEFAULT_CRF["libx264"])
    assert _arg(cmd, "-preset") == "slow"
    assert _arg(cmd, "-g") == "50"


def test_build_cmd_hevc_is_tagged_hvc1_in_mp4_and_mov_only() -> None:
    encoder = VideoEncoder("hevc", "libx265", False, quality=25)
    for name in ("out.mp4", "out.mov"):
        cmd = build_ffmpeg_cmd(Path(name), 1920, 1080, 30, encoder)
        assert _arg(cmd, "-tag:v") == "hvc1"
        assert _arg(cmd, "-movflags") == "+faststart"
    mkv = build_ffmpeg_cmd(Path("out.mkv"), 1920, 1080, 30, encoder)
    assert "-tag:v" not in mkv
    assert "-movflags" not in mkv
    assert _arg(mkv, "-crf") == "25"
    assert "-preset" in mkv and _arg(mkv, "-preset") == "medium"


def test_build_cmd_vp9_constant_quality_lifts_the_bitrate_cap() -> None:
    cmd = build_ffmpeg_cmd(Path("out.webm"), 1920, 1080, 30, VideoEncoder("vp9", "libvpx-vp9", False, quality=34))
    assert _arg(cmd, "-crf") == "34"
    assert _arg(cmd, "-b:v") == "0"
    assert _arg(cmd, "-row-mt") == "1"
    assert "-movflags" not in cmd


def test_build_cmd_av1_constant_quality() -> None:
    cmd = build_ffmpeg_cmd(Path("out.mp4"), 1920, 1080, 30, VideoEncoder("av1", "libsvtav1", False, quality=35))
    assert _arg(cmd, "-c:v") == "libsvtav1"
    assert _arg(cmd, "-crf") == "35"
    assert _arg(cmd, "-preset") == "8"


def test_build_cmd_videotoolbox_constant_quality() -> None:
    cmd = build_ffmpeg_cmd(Path("out.mp4"), 1920, 1080, 30, VideoEncoder("h264", "h264_videotoolbox", True, quality=60))
    assert _arg(cmd, "-q:v") == "60"
    assert _arg(cmd, "-profile:v") == "high"
    assert _arg(cmd, "-g") == "150"
    assert "-crf" not in cmd and "-b:v" not in cmd and "-preset" not in cmd


def test_build_cmd_videotoolbox_without_quality_uses_a_bitrate_from_the_frame_size() -> None:
    cmd = build_ffmpeg_cmd(Path("out.mp4"), 1920, 1080, 30, VideoEncoder("hevc", "hevc_videotoolbox", True))
    expected_kbit = round(encoder_mod.VT_FALLBACK_BPP["hevc_videotoolbox"] * 1920 * 1080 * 30 / 1000)
    assert _arg(cmd, "-b:v") == f"{expected_kbit}k"
    assert "-q:v" not in cmd


@pytest.mark.parametrize(
    "encoder",
    [
        VideoEncoder("h264", "libx264", False, bitrate_mbps=8.0),
        VideoEncoder("hevc", "libx265", False, bitrate_mbps=8.0),
        VideoEncoder("vp9", "libvpx-vp9", False, bitrate_mbps=8.0),
        VideoEncoder("av1", "libsvtav1", False, bitrate_mbps=8.0),
        VideoEncoder("h264", "h264_videotoolbox", True, bitrate_mbps=8.0),
        VideoEncoder("hevc", "hevc_videotoolbox", True, bitrate_mbps=8.0),
    ],
    ids=lambda e: e.name,
)
def test_build_cmd_bitrate_mode(encoder: VideoEncoder) -> None:
    cmd = build_ffmpeg_cmd(Path("out.mkv"), 1920, 1080, 30, encoder)
    assert _arg(cmd, "-b:v") == "8000k"
    assert "-crf" not in cmd
    assert "-q:v" not in cmd


@pytest.mark.parametrize(
    ("width", "height", "fps", "encoder", "name"),
    [
        (63, 48, 10, None, "out.mp4"),
        (64, 47, 10, None, "out.mp4"),
        (64, 48, 0, None, "out.mp4"),
        (64, 48, 10, VideoEncoder("nope", "libx264", False, quality=20), "out.mp4"),
        (64, 48, 10, None, "out.webm"),  # WebM holds only VP9 and AV1
        (64, 48, 10, None, "out.avi"),
        (64, 48, 10, VideoEncoder("vp9", "libvpx-vp9", False, quality=34), "out.mov"),
    ],
)
def test_build_cmd_rejects_bad_input(
    width: int, height: int, fps: int, encoder: VideoEncoder | None, name: str
) -> None:
    with pytest.raises(ValueError):
        build_ffmpeg_cmd(Path(name), width, height, fps, encoder)


@pytest.mark.parametrize(
    ("name", "codec", "ok"),
    [
        ("a.mp4", "h264", True),
        ("a.MP4", "av1", True),
        ("a.mov", "hevc", True),
        ("a.mov", "av1", False),
        ("a.mkv", "vp9", True),
        ("a.webm", "vp9", True),
        ("a.webm", "hevc", False),
        ("a", "h264", False),
        ("a.gif", "h264", False),
    ],
)
def test_check_container(name: str, codec: str, ok: bool) -> None:
    if ok:
        check_container(Path(name), codec)
    else:
        with pytest.raises(ValueError):
            check_container(Path(name), codec)


def test_odd_size_raises_value_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        FfmpegWriter(tmp_path / "odd.mp4", 63, 48, FPS)
    assert not (tmp_path / "odd.mp4").exists()


def test_unknown_codec_raises_value_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        FfmpegWriter(tmp_path / "nope.mp4", W, H, FPS, VideoEncoder("nope", "libx264", False, quality=20))


# ---------------------------------------------------------------- select_encoder
_VT_H264 = VideoEncoder("h264", "h264_videotoolbox", True, quality=DEFAULT_VT_QUALITY["h264_videotoolbox"])


def _hardware(found: VideoEncoder | None) -> Any:
    def fake(codec: str, *, vt_quality: int | None = None, exe: str | None = None) -> VideoEncoder | None:
        if found is None or found.codec != codec:
            return None
        return found if vt_quality is None else VideoEncoder(codec, found.name, True, quality=vt_quality)

    return fake


def test_select_auto_prefers_a_working_hardware_encoder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(encoder_mod, "hardware_encoder", _hardware(_VT_H264))
    assert select_encoder("h264") == _VT_H264
    assert select_encoder("h264", vt_quality=70).quality == 70
    with_bitrate = select_encoder("h264", bitrate_mbps=6)
    assert (with_bitrate.name, with_bitrate.hardware, with_bitrate.bitrate_mbps, with_bitrate.quality) == (
        "h264_videotoolbox",
        True,
        6,
        None,
    )


def test_select_auto_falls_back_to_software(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(encoder_mod, "hardware_encoder", _hardware(None))
    chosen = select_encoder("h264")
    assert (chosen.name, chosen.hardware, chosen.quality, chosen.preset) == (
        "libx264",
        False,
        DEFAULT_CRF["libx264"],
        "slow",
    )
    with pytest.raises(EncoderError, match="no working hardware encoder"):
        select_encoder("h264", "hardware")


def test_select_software_never_uses_hardware(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(encoder_mod, "hardware_encoder", _hardware(_VT_H264))
    assert select_encoder("h264", "software").name == "libx264"


@pytest.mark.parametrize(("codec", "name"), [("hevc", "libx265"), ("vp9", "libvpx-vp9"), ("av1", "libsvtav1")])
def test_select_software_codecs(monkeypatch: pytest.MonkeyPatch, codec: str, name: str) -> None:
    monkeypatch.setattr(encoder_mod, "hardware_encoder", _hardware(None))
    monkeypatch.setattr(
        encoder_mod, "available_encoders", lambda exe=None: frozenset(encoder_mod.SOFTWARE_ENCODERS.values())
    )
    chosen = select_encoder(codec, crf=30)
    assert (chosen.codec, chosen.name, chosen.hardware, chosen.quality, chosen.preset) == (codec, name, False, 30, None)
    assert select_encoder(codec).quality == DEFAULT_CRF[name]
    assert select_encoder(codec, bitrate_mbps=4.5).bitrate_mbps == 4.5


def test_select_vp9_and_av1_have_no_hardware_encoder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(encoder_mod, "available_encoders", lambda exe=None: frozenset({"libvpx-vp9", "libsvtav1"}))
    for codec in ("vp9", "av1"):
        with pytest.raises(EncoderError):
            select_encoder(codec, "hardware")


def test_select_reports_a_missing_software_encoder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(encoder_mod, "hardware_encoder", _hardware(None))
    monkeypatch.setattr(encoder_mod, "available_encoders", lambda exe=None: frozenset({"libx264"}))
    with pytest.raises(EncoderError, match="libsvtav1"):
        select_encoder("av1")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"codec": "h265"},
        {"codec": "libx264"},
        {"encoder": "gpu"},
        {"bitrate_mbps": 0},
        {"vt_quality": 0},
        {"encoder": "software", "crf": 52},  # libx264 stops at 51
    ],
)
def test_select_rejects_bad_values(monkeypatch: pytest.MonkeyPatch, kwargs: dict[str, Any]) -> None:
    monkeypatch.setattr(encoder_mod, "hardware_encoder", _hardware(None))
    with pytest.raises(ValueError):
        select_encoder(**kwargs)


def test_select_warns_about_settings_it_does_not_use(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(encoder_mod, "hardware_encoder", _hardware(_VT_H264))
    with caplog.at_level(logging.WARNING, logger="gpxflyover.video.encoder"):
        select_encoder("h264", crf=20)
        select_encoder("h264", "software", vt_quality=50)
        select_encoder("h264", bitrate_mbps=5, crf=20)
    text = caplog.text
    assert "video.crf is for software encoders" in text
    assert "video.vt_quality is for VideoToolbox" in text
    assert "video.crf not used" in text


def test_hardware_encoder_falls_back_to_bitrate_without_quality_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(encoder_mod, "available_encoders", lambda exe=None: frozenset({"hevc_videotoolbox"}))
    monkeypatch.setattr(encoder_mod, "_encoder_works", lambda exe, enc: enc.quality is None)
    assert hardware_encoder("hevc", exe="ffmpeg") == VideoEncoder("hevc", "hevc_videotoolbox", True)
    monkeypatch.setattr(encoder_mod, "_encoder_works", lambda exe, enc: False)
    assert hardware_encoder("hevc", exe="ffmpeg") is None
    assert hardware_encoder("vp9", exe="ffmpeg") is None


def test_describe() -> None:
    assert VideoEncoder("hevc", "hevc_videotoolbox", True, quality=55).describe() == (
        "hevc_videotoolbox (hardware, quality 55)"
    )
    assert VideoEncoder("h264", "libx264", False, quality=23).describe() == "libx264 (software, CRF 23)"
    assert VideoEncoder("vp9", "libvpx-vp9", False, bitrate_mbps=6.5).describe() == "libvpx-vp9 (software, 6.5 Mbit/s)"
    assert "bitrate from the frame size" in VideoEncoder("h264", "h264_videotoolbox", True).describe()


def test_available_encoders_lists_libx264() -> None:
    assert "libx264" in available_encoders()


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
    bad = VideoEncoder("h264", "libx264", False, quality=23, preset="not-a-preset")
    with pytest.raises(EncoderError) as excinfo, FfmpegWriter(out, W, H, FPS, bad) as writer:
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


def _stream_line(path: Path) -> str:
    """ffmpeg's description of the video stream, e.g. "Stream #0:0...: Video: hevc (Main) (hvc1 / ...)"."""
    result = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True, check=False
    )
    return next(line for line in result.stderr.splitlines() if "Video:" in line)


_ROUND_TRIPS = [
    ("h264", "libx264", "mp4"),
    ("hevc", "libx265", "mp4"),
    ("vp9", "libvpx-vp9", "webm"),
    ("vp9", "libvpx-vp9", "mp4"),
    ("av1", "libsvtav1", "mp4"),
    ("av1", "libsvtav1", "mkv"),
    ("h264", "h264_videotoolbox", "mp4"),
    ("hevc", "hevc_videotoolbox", "mov"),
]


@pytest.mark.parametrize(("codec", "name", "ext"), _ROUND_TRIPS, ids=[f"{n}-{e}" for _, n, e in _ROUND_TRIPS])
def test_round_trip_every_encoder(tmp_path: Path, codec: str, name: str, ext: str) -> None:
    if name in encoder_mod.HARDWARE_ENCODERS.values():
        encoder = hardware_encoder(codec)
        if encoder is None or encoder.name != name:
            pytest.skip(f"{name} does not work with this ffmpeg")
    else:
        if name not in available_encoders():
            pytest.skip(f"{name} is not in this ffmpeg")
        encoder = select_encoder(codec, "software")
    out = tmp_path / f"v.{ext}"
    with FfmpegWriter(out, 320, 240, FPS, encoder) as writer:
        for i in range(30):
            writer.write(_gradient(i, 320, 240))
    info = probe_video(out)
    assert (info["width"], info["height"], info["n_frames"]) == (320, 240, 30)
    stream = _stream_line(out)
    assert f"Video: {codec}" in stream
    # matrix, primaries and transfer all BT.709 (ffmpeg prints "bt709/unknown/unknown" when only the matrix is)
    assert "(tv, bt709," in stream, stream
    if codec == "hevc":
        assert "hvc1" in stream  # Apple players need this tag


def _decode_first_frame_as_bt709(path: Path, width: int, height: int) -> np.ndarray:
    """RGB of the first frame as an HD player shows it: BT.709 matrix, limited range."""
    result = subprocess.run(
        [
            ffmpeg_exe(),
            "-v",
            "error",
            "-i",
            str(path),
            "-vf",
            "scale=in_color_matrix=bt709:in_range=tv,format=rgb24",
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    return np.frombuffer(result.stdout, dtype=np.uint8).reshape(height, width, 3)


def test_colours_survive_a_bt709_player(tmp_path: Path) -> None:
    """Saturated colours (track, HUD) must come back as rendered when the video is decoded as BT.709."""
    patches = [(230, 40, 30), (40, 200, 60), (30, 60, 220), (250, 160, 40), (128, 128, 128)]
    frame = np.zeros((96, 64 * len(patches), 3), dtype=np.uint8)
    for k, rgb in enumerate(patches):
        frame[:, k * 64 : (k + 1) * 64] = rgb
    out = tmp_path / "colours.mp4"
    lossless = VideoEncoder("h264", "libx264", False, quality=0, preset="ultrafast")
    with FfmpegWriter(out, frame.shape[1], frame.shape[0], FPS, lossless) as writer:
        for _ in range(3):
            writer.write(frame)
    shown = _decode_first_frame_as_bt709(out, frame.shape[1], frame.shape[0]).astype(int)
    for k, rgb in enumerate(patches):
        centre = shown[32:64, k * 64 + 16 : k * 64 + 48].reshape(-1, 3).mean(axis=0)
        assert np.abs(centre - np.array(rgb)).max() <= 3, (rgb, centre.round(1))
    assert "bt709" in _stream_line(out)


def test_frame_count_of_a_file_that_is_no_video_raises(tmp_path: Path) -> None:
    bogus = tmp_path / "not_a_video.mp4"
    bogus.write_bytes(b"\x00" * 1024)
    with pytest.raises(EncoderError, match="could not count the frames"):
        encoder_mod._count_frames(bogus)
