"""video/encoder.py stub (WP-05). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image


class EncoderError(RuntimeError):
    """Raised when ffmpeg cannot be started or fails (WP-05)."""


def ffmpeg_exe() -> str:
    """`ffmpeg` on PATH, else imageio_ffmpeg.get_ffmpeg_exe()."""
    raise NotImplementedError("WP-05")


def build_ffmpeg_cmd(
    out_path: Path, width: int, height: int, fps: int, codec: str = "libx264", crf: int = 18, preset: str = "slow"
) -> list[str]:
    raise NotImplementedError("WP-05")


class FfmpegWriter:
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
        raise NotImplementedError("WP-05")

    def __enter__(self) -> FfmpegWriter:
        raise NotImplementedError("WP-05")

    def __exit__(self, *exc: object) -> None:
        raise NotImplementedError("WP-05")

    def write(self, frame: np.ndarray | Image.Image) -> None:  # RGB uint8 (H, W, 3)
        raise NotImplementedError("WP-05")

    def close(self) -> None:
        raise NotImplementedError("WP-05")

    @property
    def frames_written(self) -> int:
        raise NotImplementedError("WP-05")


def probe_video(path: Path) -> dict[str, float]:
    """{"width", "height", "fps", "n_frames", "duration_s"}."""
    raise NotImplementedError("WP-05")
