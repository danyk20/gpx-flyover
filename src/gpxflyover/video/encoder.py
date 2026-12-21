"""Stream RGB frames into ffmpeg and produce a web-friendly H.264 MP4 (WP-05).

Frames are written as raw ``rgb24`` bytes to ffmpeg's stdin. ffmpeg's stderr goes to a log file so
that a full pipe can never deadlock the encoder.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import IO

import imageio_ffmpeg
import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)

_SUPPORTED_CODECS: tuple[str, ...] = ("libx264", "h264_videotoolbox")
_LOG_TAIL_CHARS = 2_000


class EncoderError(RuntimeError):
    """Raised when ffmpeg cannot be started or fails (WP-05)."""


def ffmpeg_exe() -> str:
    """`ffmpeg` on PATH, else imageio_ffmpeg.get_ffmpeg_exe()."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    return imageio_ffmpeg.get_ffmpeg_exe()


def build_ffmpeg_cmd(
    out_path: Path, width: int, height: int, fps: int, codec: str = "libx264", crf: int = 18, preset: str = "slow"
) -> list[str]:
    """Command line that reads rgb24 frames from stdin and writes a faststart H.264 MP4.

    Raises ValueError for odd sizes, fps < 1 or an unsupported codec.
    """
    if width <= 0 or height <= 0:
        raise ValueError(f"frame size must be positive, got {width}x{height}")
    if width % 2 or height % 2:
        raise ValueError(f"width and height must be even for yuv420p, got {width}x{height}")
    if fps < 1:
        raise ValueError(f"fps must be >= 1, got {fps}")
    if codec not in _SUPPORTED_CODECS:
        raise ValueError(f"unsupported codec {codec!r}; choose from {', '.join(_SUPPORTED_CODECS)}")

    if codec == "libx264":
        codec_args = ["-preset", preset, "-crf", str(crf)]
    else:  # h264_videotoolbox: bitrate-based, about 0.25 bit per pixel per frame
        bitrate_mbps = max(4, round(width * height * fps / 1_000_000 * 0.25))
        codec_args = ["-b:v", f"{bitrate_mbps}M"]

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
        "-c:v",
        codec,
        *codec_args,
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out_path),
    ]


class FfmpegWriter:
    """Context manager that pipes RGB frames into ffmpeg.

    Usage::

        with FfmpegWriter(path, w, h, fps) as writer:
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
        codec: str = "libx264",
        crf: int = 18,
        preset: str = "slow",
        log_path: Path | None = None,
    ) -> None:
        cmd = build_ffmpeg_cmd(Path(out_path), width, height, fps, codec=codec, crf=crf, preset=preset)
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
    """{"width", "height", "fps", "n_frames", "duration_s"}."""
    path_str = str(path)
    n_frames, duration_s = imageio_ffmpeg.count_frames_and_secs(path_str)
    gen = imageio_ffmpeg.read_frames(path_str)
    try:
        meta = next(gen)
    finally:
        gen.close()
    width, height = meta["size"]
    return {
        "width": float(width),
        "height": float(height),
        "fps": float(meta["fps"]),
        "n_frames": float(n_frames),
        "duration_s": float(duration_s),
    }
