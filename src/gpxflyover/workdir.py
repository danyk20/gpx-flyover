"""workdir.py stub (WP-18). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gpxflyover.config import AppConfig

SCENE_SECTIONS: tuple[str, ...] = (
    "video",
    "renderer",
    "camera",
    "timeline",
    "metrics",
    "lighting",
    "track_style",
    "labels",
    "photos",
)
RENDERER_IGNORED: tuple[str, ...] = (
    "headless",
    "browser_channel",
    "browser_args",
    "persistent_cache",
    "tile_timeout_s",
    "stable_iterations",
    "google_tiles_via",  # same Google tiles either way
)
VIDEO_IGNORED: tuple[str, ...] = ("codec", "crf", "x264_preset")  # encoding only, raw frames unaffected


@dataclass(frozen=True, slots=True)
class RunPaths:
    root: Path
    frames_dir: Path
    manifest_path: Path
    camera_path: Path
    log_path: Path


def scene_config(cfg: AppConfig) -> dict[str, Any]:
    """The config sections that change raw frames (SCENE_SECTIONS minus the *_IGNORED keys), JSON-ready."""
    raise NotImplementedError("WP-18")


def scene_hash(gpx_path: Path, cfg: AppConfig, photo_paths: Sequence[Path] = ()) -> str:
    raise NotImplementedError("WP-18")


def paths_for_root(root: Path) -> RunPaths:
    """RunPaths of an existing or new run directory (creates nothing)."""
    raise NotImplementedError("WP-18")


def run_paths(work_dir: Path, gpx_path: Path, scene_hash_value: str) -> RunPaths:
    raise NotImplementedError("WP-18")


def frame_path(paths: RunPaths, index: int, ext: str = "jpg") -> Path:
    raise NotImplementedError("WP-18")


def missing_frames(paths: RunPaths, n_frames: int, ext: str = "jpg") -> list[int]:
    raise NotImplementedError("WP-18")


def write_manifest(paths: RunPaths, data: dict[str, Any]) -> None:
    raise NotImplementedError("WP-18")


def read_manifest(paths: RunPaths) -> dict[str, Any]:
    raise NotImplementedError("WP-18")
