"""Stream RGB frames into ffmpeg and encode H.264, H.265 (HEVC), VP9 or AV1 (WP-05).

Frames are written as raw ``rgb24`` bytes to ffmpeg's stdin. ffmpeg's stderr goes to a log file so
that a full pipe can never deadlock the encoder.

`select_encoder` picks the ffmpeg encoder for a codec. With ``encoder="auto"`` it takes the hardware encoder
(VideoToolbox on macOS) when this ffmpeg has one and a short test encode works, else the software encoder.
Without a bitrate every encoder runs at constant quality, with defaults tuned with VMAF on a 1080p Google 3D
flyover with its HUD (`DEFAULT_CRF`, `DEFAULT_VT_QUALITY`).
"""

from __future__ import annotations

import contextlib
import functools
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import IO

import imageio_ffmpeg
import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)

CODECS: tuple[str, ...] = ("h264", "hevc", "vp9", "av1")
ENCODER_MODES: tuple[str, ...] = ("auto", "hardware", "software")
SOFTWARE_ENCODERS: dict[str, str] = {"h264": "libx264", "hevc": "libx265", "vp9": "libvpx-vp9", "av1": "libsvtav1"}
HARDWARE_ENCODERS: dict[str, str] = {"h264": "h264_videotoolbox", "hevc": "hevc_videotoolbox"}  # macOS

# Constant quality without a bitrate: the smallest files with a mean VMAF of at least 96 and a 5th percentile of at
# least 90, tuned on a 20 s clip of a 1080p Google 3D flyover with its HUD (README, "Video encoding").
# CRF for the software encoders (lower is better) ...
DEFAULT_CRF: dict[str, int] = {"libx264": 27, "libx265": 27, "libvpx-vp9": 42, "libsvtav1": 44}
CRF_RANGE: dict[str, tuple[int, int]] = {
    "libx264": (0, 51),
    "libx265": (0, 51),
    "libvpx-vp9": (0, 63),
    "libsvtav1": (1, 63),
}
# ... and VideoToolbox's quality, -q:v (1-100, higher is better; Apple silicon only). It moves in steps of two:
# 51 and 52 give the same file, as do 53 and 54.
DEFAULT_VT_QUALITY: dict[str, int] = {"h264_videotoolbox": 52, "hevc_videotoolbox": 54}
# VideoToolbox without -q:v (Intel Macs): average bitrate in bits per pixel and frame, the rate the defaults above
# reached on the tuning clip (10.7 and 9.2 Mbit/s at 1080p30).
VT_FALLBACK_BPP: dict[str, float] = {"h264_videotoolbox": 0.17, "hevc_videotoolbox": 0.15}
KEYFRAME_INTERVAL_S = 5.0  # VideoToolbox's default of one every 12 frames cost about a sixth of the file

# Output containers, picked by the file suffix, and the codecs each can hold.
CONTAINERS: dict[str, tuple[str, ...]] = {
    ".mp4": ("h264", "hevc", "vp9", "av1"),
    ".mov": ("h264", "hevc"),
    ".mkv": ("h264", "hevc", "vp9", "av1"),
    ".webm": ("vp9", "av1"),
}
_MOV_FAMILY = (".mp4", ".mov")  # faststart; HEVC tagged hvc1 so that Apple players open it

# Speed and format arguments per encoder (rate control comes from VideoEncoder).
_ENCODER_ARGS: dict[str, tuple[str, ...]] = {
    "libx265": ("-preset", "medium", "-x265-params", "log-level=error"),
    "libvpx-vp9": ("-deadline", "good", "-cpu-used", "3", "-row-mt", "1", "-tile-columns", "2"),
    "libsvtav1": ("-preset", "8"),
    "h264_videotoolbox": ("-profile:v", "high"),  # B-frames (-bf) made VideoToolbox's files larger, not better
    "hevc_videotoolbox": ("-profile:v", "main"),
}
# RGB -> YUV with the BT.709 matrix, and the stream tagged so. ffmpeg's default for raw RGB input is BT.601 with no
# tag, while players decode HD video as BT.709: saturated colours (the track, the HUD) came out shifted. The tags
# come from the frames (setparams): ffmpeg 9 ignores -color_primaries and -color_trc when the frames carry none.
_COLOR_ARGS: tuple[str, ...] = (
    "-vf",
    "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
    "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
    "-pix_fmt",
    "yuv420p",
    "-colorspace",
    "bt709",
    "-color_primaries",
    "bt709",
    "-color_trc",
    "bt709",
    "-color_range",
    "tv",
)
_PROBE_SIZE = (320, 240)
_PROBE_FRAMES = 5
_LOG_TAIL_CHARS = 2_000


class EncoderError(RuntimeError):
    """Raised when ffmpeg cannot be started or fails, or has no encoder for the chosen codec (WP-05)."""


@dataclass(frozen=True, slots=True)
class VideoEncoder:
    """An ffmpeg encoder and its rate control, as `select_encoder` chose them."""

    codec: str  # h264 | hevc | vp9 | av1
    name: str  # ffmpeg encoder, e.g. "hevc_videotoolbox"
    hardware: bool
    quality: int | None = None  # CRF (software) or VideoToolbox -q:v; None -> bitrate
    bitrate_mbps: float | None = None  # average bitrate; None and no quality -> VT_FALLBACK_BPP (VideoToolbox)
    preset: str | None = None  # libx264 preset

    def describe(self) -> str:
        """For logs and the render summary, e.g. "hevc_videotoolbox (hardware, quality 54)"."""
        if self.bitrate_mbps is not None:
            rate = f"{self.bitrate_mbps:g} Mbit/s"
        elif self.quality is None:
            rate = "bitrate from the frame size"
        elif self.hardware:
            rate = f"quality {self.quality}"
        else:
            rate = f"CRF {self.quality}"
        return f"{self.name} ({'hardware' if self.hardware else 'software'}, {rate})"


def ffmpeg_exe() -> str:
    """`ffmpeg` on PATH, else imageio_ffmpeg.get_ffmpeg_exe()."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    return imageio_ffmpeg.get_ffmpeg_exe()


@functools.lru_cache(maxsize=8)
def available_encoders(exe: str | None = None) -> frozenset[str]:
    """Names of the video encoders this ffmpeg lists (`ffmpeg -encoders`); empty if it cannot run."""
    exe = exe or ffmpeg_exe()
    try:
        result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            [exe, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    names = set()
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and len(parts[0]) == 6 and parts[0].startswith("V") and parts[1] != "=":
            names.add(parts[1])
    return frozenset(names)


def _mbit(value: float) -> str:
    return f"{max(1, round(value * 1000))}k"


def encoder_args(encoder: VideoEncoder, width: int, height: int, fps: int) -> list[str]:
    """`-c:v` and every argument of `encoder`: rate control, speed, keyframe interval."""
    args = ["-c:v", encoder.name]
    if encoder.name == "libx264":
        args += ["-preset", encoder.preset or "slow"]
    args += list(_ENCODER_ARGS.get(encoder.name, ()))
    if encoder.bitrate_mbps is not None:
        args += ["-b:v", _mbit(encoder.bitrate_mbps)]
    elif encoder.quality is None:  # VideoToolbox without -q:v
        bpp = VT_FALLBACK_BPP.get(encoder.name, 0.12)
        args += ["-b:v", _mbit(bpp * width * height * fps / 1_000_000)]
    elif encoder.hardware:
        args += ["-q:v", str(encoder.quality)]
    elif encoder.name == "libvpx-vp9":
        args += ["-crf", str(encoder.quality), "-b:v", "0"]  # -b:v 0: constant quality, no bitrate cap
    else:
        args += ["-crf", str(encoder.quality)]
    args += ["-g", str(max(1, round(KEYFRAME_INTERVAL_S * fps)))]
    return args


@functools.lru_cache(maxsize=32)
def _encoder_works(exe: str, encoder: VideoEncoder) -> bool:
    """A short test encode of black frames, exactly as a real encode would run (cached per process)."""
    width, height = _PROBE_SIZE
    cmd = [
        exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        "30",
        "-i",
        "-",
        "-an",
        *encoder_args(encoder, width, height, 30),
        *_COLOR_ARGS,
        "-f",
        "null",
        "-",
    ]
    try:
        result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            cmd, input=bytes(width * height * 3 * _PROBE_FRAMES), capture_output=True, timeout=60, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if result.returncode != 0:
        logger.debug("test encode with %s failed: %s", encoder.name, result.stderr.decode(errors="replace")[-300:])
    return result.returncode == 0


def hardware_encoder(codec: str, *, vt_quality: int | None = None, exe: str | None = None) -> VideoEncoder | None:
    """The working hardware encoder for `codec` at constant quality, or None (no such encoder, or it fails).

    Falls back to VideoToolbox's bitrate mode where -q:v is not supported (Intel Macs).
    """
    exe = exe or ffmpeg_exe()
    name = HARDWARE_ENCODERS.get(codec)
    if name is None or name not in available_encoders(exe):
        return None
    quality = DEFAULT_VT_QUALITY[name] if vt_quality is None else vt_quality
    if _encoder_works(exe, VideoEncoder(codec, name, True, quality=quality)):
        return VideoEncoder(codec, name, True, quality=quality)
    if _encoder_works(exe, VideoEncoder(codec, name, True)):
        logger.info("%s has no constant-quality mode here (-q:v); it encodes at an average bitrate", name)
        return VideoEncoder(codec, name, True)
    return None


def select_encoder(
    codec: str = "h264",
    encoder: str = "auto",
    *,
    bitrate_mbps: float | None = None,
    crf: int | None = None,
    vt_quality: int | None = None,
    x264_preset: str = "slow",
) -> VideoEncoder:
    """Choose the ffmpeg encoder for `codec` (h264, hevc, vp9 or av1).

    encoder: "auto" takes the hardware encoder when this ffmpeg has one for the codec and a test encode works,
    else the software one; "hardware" raises EncoderError when there is none; "software" never uses hardware.
    Without bitrate_mbps the encoder runs at constant quality: `crf` for software encoders, `vt_quality` for
    VideoToolbox, each with a tuned default. Raises ValueError for unknown names or values out of range.
    """
    if codec not in CODECS:
        raise ValueError(f"unsupported codec {codec!r}; choose from {', '.join(CODECS)}")
    if encoder not in ENCODER_MODES:
        raise ValueError(f"unsupported encoder {encoder!r}; choose from {', '.join(ENCODER_MODES)}")
    if bitrate_mbps is not None and not bitrate_mbps > 0:
        raise ValueError(f"bitrate_mbps must be positive, got {bitrate_mbps}")
    if vt_quality is not None and not 1 <= vt_quality <= 100:
        raise ValueError(f"vt_quality must be 1-100, got {vt_quality}")
    exe = ffmpeg_exe()
    chosen: VideoEncoder | None = None
    if encoder != "software":
        hardware = hardware_encoder(codec, vt_quality=vt_quality, exe=exe)
        if hardware is not None:
            chosen = (
                hardware
                if bitrate_mbps is None
                else VideoEncoder(codec, hardware.name, True, bitrate_mbps=bitrate_mbps)
            )
        elif encoder == "hardware":
            raise EncoderError(
                f"no working hardware encoder for {codec} in {exe} (gpxflyover uses VideoToolbox on macOS, "
                f"for {', '.join(HARDWARE_ENCODERS)}); set video.encoder to auto or software"
            )
    if chosen is None:
        name = SOFTWARE_ENCODERS[codec]
        if name not in available_encoders(exe):
            raise EncoderError(f"{exe} has no {name} encoder for {codec}; use an ffmpeg build with {name}")
        preset = x264_preset if name == "libx264" else None
        if bitrate_mbps is not None:
            chosen = VideoEncoder(codec, name, False, bitrate_mbps=bitrate_mbps, preset=preset)
        else:
            quality = DEFAULT_CRF[name] if crf is None else crf
            low, high = CRF_RANGE[name]
            if not low <= quality <= high:
                raise ValueError(f"crf {quality} is out of range for {name} ({low}-{high})")
            chosen = VideoEncoder(codec, name, False, quality=quality, preset=preset)
    _warn_unused(chosen, bitrate_mbps=bitrate_mbps, crf=crf, vt_quality=vt_quality)
    return chosen


def _warn_unused(chosen: VideoEncoder, *, bitrate_mbps: float | None, crf: int | None, vt_quality: int | None) -> None:
    if bitrate_mbps is not None:
        unused = [key for key, value in (("video.crf", crf), ("video.vt_quality", vt_quality)) if value is not None]
        if unused:
            logger.warning("%s not used: video.bitrate_mbps sets the bitrate", " and ".join(unused))
    elif chosen.hardware and crf is not None:
        logger.warning("video.crf is for software encoders; %s uses video.vt_quality", chosen.name)
    elif not chosen.hardware and vt_quality is not None:
        logger.warning("video.vt_quality is for VideoToolbox; %s uses video.crf", chosen.name)


def check_container(out_path: Path, codec: str) -> None:
    """Raise ValueError when the output's file type cannot hold `codec` (the suffix picks the container)."""
    suffix = Path(out_path).suffix.lower()
    allowed = CONTAINERS.get(suffix)
    if allowed is None:
        raise ValueError(f"unsupported output file type {suffix or '(none)'!r}; use {', '.join(CONTAINERS)}")
    if codec not in allowed:
        fits = [s for s, codecs in CONTAINERS.items() if codec in codecs]
        raise ValueError(f"a {suffix} file cannot hold {codec} video; write {' or '.join(fits)}, or change video.codec")


_DEFAULT_ENCODER = VideoEncoder("h264", "libx264", False, quality=DEFAULT_CRF["libx264"], preset="slow")


def build_ffmpeg_cmd(
    out_path: Path, width: int, height: int, fps: int, encoder: VideoEncoder | None = None
) -> list[str]:
    """Command line that reads rgb24 frames from stdin and writes a yuv420p BT.709 video with `encoder`.

    encoder None: libx264 at its default CRF (no hardware test). The suffix of out_path picks the container.
    Raises ValueError for odd sizes, fps < 1, an unknown codec or a container that cannot hold it.
    """
    if width <= 0 or height <= 0:
        raise ValueError(f"frame size must be positive, got {width}x{height}")
    if width % 2 or height % 2:
        raise ValueError(f"width and height must be even for yuv420p, got {width}x{height}")
    if fps < 1:
        raise ValueError(f"fps must be >= 1, got {fps}")
    encoder = encoder or _DEFAULT_ENCODER
    if encoder.codec not in CODECS:
        raise ValueError(f"unsupported codec {encoder.codec!r}; choose from {', '.join(CODECS)}")
    out_path = Path(out_path)
    check_container(out_path, encoder.codec)
    suffix = out_path.suffix.lower()
    container_args: list[str] = []
    if suffix in _MOV_FAMILY:
        if encoder.codec == "hevc":
            container_args += ["-tag:v", "hvc1"]
        container_args += ["-movflags", "+faststart"]

    return [
        ffmpeg_exe(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-an",
        *encoder_args(encoder, width, height, fps),
        *_COLOR_ARGS,
        *container_args,
        str(out_path),
    ]


class FfmpegWriter:
    """Context manager that pipes RGB frames into ffmpeg.

    Usage::

        with FfmpegWriter(path, w, h, fps, select_encoder("hevc")) as writer:
            for frame in frames:
                writer.write(frame)

    Exiting normally calls :meth:`close`. Exiting with an exception kills ffmpeg and deletes the partial output.
    """

    def __init__(
        self,
        out_path: Path,
        width: int,
        height: int,
        fps: int,
        encoder: VideoEncoder | None = None,
        log_path: Path | None = None,
    ) -> None:
        cmd = build_ffmpeg_cmd(Path(out_path), width, height, fps, encoder)
        self._out_path = Path(out_path)
        self._width = width
        self._height = height
        self._frames_written = 0
        self._closed = False
        self._proc: subprocess.Popen[bytes] | None = None
        self._log_file: IO[bytes] | None = None
        self._owns_log = log_path is None

        self._out_path.parent.mkdir(parents=True, exist_ok=True)
        if log_path is None:
            log_handle = tempfile.NamedTemporaryFile(prefix="ffmpeg-", suffix=".log", delete=False)  # noqa: SIM115
            self._log_path = Path(log_handle.name)
            self._log_file = log_handle
        else:
            self._log_path = Path(log_path)
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log_file = self._log_path.open("wb")

        try:
            self._proc = subprocess.Popen(  # noqa: S603 - fixed argument list, no shell
                cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self._log_file
            )
        except OSError as exc:
            self._discard_log()
            raise EncoderError(f"could not start ffmpeg ({cmd[0]}): {exc}") from exc
        logger.debug("started ffmpeg for %s: %s", self._out_path, " ".join(cmd))

    # -------------------------------------------------------------- context manager
    def __enter__(self) -> FfmpegWriter:
        return self

    def __exit__(self, *exc: object) -> None:
        if exc[0] is None:
            self.close()
            return
        self._abort()

    # -------------------------------------------------------------- public API
    def write(self, frame: np.ndarray | Image.Image) -> None:
        """Send one RGB frame. Accepts a PIL image (converted to RGB) or a uint8 array of shape (h, w, 3)."""
        if self._closed or self._proc is None:
            raise EncoderError("cannot write to a closed FfmpegWriter")
        arr = np.asarray(frame.convert("RGB")) if isinstance(frame, Image.Image) else np.asarray(frame)
        if arr.dtype != np.uint8 or arr.shape != (self._height, self._width, 3):
            raise ValueError(
                f"frame must be uint8 with shape ({self._height}, {self._width}, 3), "
                f"got {arr.dtype} with shape {arr.shape}"
            )
        assert self._proc.stdin is not None
        try:
            self._proc.stdin.write(np.ascontiguousarray(arr).tobytes())
        except (BrokenPipeError, OSError) as exc:
            # ffmpeg exited early; its log explains why
            self._finish_after_failure()
            raise EncoderError(f"ffmpeg stopped accepting frames: {self._log_tail()}") from exc
        self._frames_written += 1

    def close(self) -> None:
        """Finish the video. Idempotent; raises EncoderError if ffmpeg exits with an error."""
        if self._closed:
            return
        self._closed = True
        proc = self._proc
        if proc is None:
            return
        try:
            if proc.stdin is not None and not proc.stdin.closed:
                with contextlib.suppress(BrokenPipeError):  # ffmpeg already exited; exit code reports it
                    proc.stdin.close()
            returncode = proc.wait()
        finally:
            tail = self._log_tail()
            self._close_log()
            self._discard_log()
        if returncode != 0:
            raise EncoderError(f"ffmpeg exited with code {returncode}: {tail}")

    @property
    def frames_written(self) -> int:
        """Number of frames successfully written to ffmpeg."""
        return self._frames_written

    # -------------------------------------------------------------- internals
    def _abort(self) -> None:
        """Kill ffmpeg and remove the partial output (used when an exception is propagating)."""
        self._closed = True
        proc = self._proc
        if proc is not None:
            if proc.stdin is not None and not proc.stdin.closed:
                with contextlib.suppress(OSError):
                    proc.stdin.close()
            if proc.poll() is None:
                proc.kill()
            proc.wait()
        self._close_log()
        self._discard_log()
        self._out_path.unlink(missing_ok=True)

    def _finish_after_failure(self) -> None:
        """Stop ffmpeg after a broken pipe, without raising a second error."""
        proc = self._proc
        self._closed = True
        if proc is not None:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
        self._close_log()

    def _log_tail(self) -> str:
        """Last characters of the ffmpeg log, read from disk (stderr is never piped)."""
        try:
            text = self._log_path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return "(no ffmpeg log)"
        if not text:
            return "(ffmpeg wrote nothing to its log)"
        return text[-_LOG_TAIL_CHARS:]

    def _close_log(self) -> None:
        if self._log_file is not None:
            self._log_file.close()
            self._log_file = None

    def _discard_log(self) -> None:
        if self._owns_log:
            try:
                os.unlink(self._log_path)
            except FileNotFoundError:
                pass
            except OSError:
                logger.debug("could not remove temporary ffmpeg log %s", self._log_path)


def probe_video(path: Path) -> dict[str, float]:
    """{"width", "height", "fps", "n_frames", "duration_s"}.

    Counts the video packets without decoding them (decoding AV1 with the bundled ffmpeg took 40 s per 20 s of
    1080p video); duration_s is n_frames / fps, exact for the constant frame rate gpxflyover writes.
    """
    path_str = str(path)
    gen = imageio_ffmpeg.read_frames(path_str)
    try:
        meta = next(gen)
    finally:
        gen.close()
    width, height = meta["size"]
    fps = float(meta["fps"])
    n_frames = _count_frames(Path(path))
    return {
        "width": float(width),
        "height": float(height),
        "fps": fps,
        "n_frames": float(n_frames),
        "duration_s": n_frames / fps if fps > 0 else 0.0,
    }


def _count_frames(path: Path) -> int:
    cmd = [ffmpeg_exe(), "-hide_banner", "-nostats", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-f", "null", "-"]
    try:
        result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            [*cmd, "-progress", "pipe:1"], capture_output=True, text=True, timeout=300, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise EncoderError(f"could not count the frames of {path}: {exc}") from exc
    counts = [line.split("=", 1)[1] for line in result.stdout.splitlines() if line.startswith("frame=")]
    if result.returncode != 0 or not counts or not counts[-1].strip().isdigit():
        tail = result.stderr.strip()[-_LOG_TAIL_CHARS:] or "(no output)"
        raise EncoderError(f"could not count the frames of {path}: {tail}")
    return int(counts[-1])
