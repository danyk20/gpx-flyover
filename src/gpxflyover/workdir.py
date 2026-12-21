"""Run directories keyed by a scene hash: frame files, manifest, camera plan and log (WP-18).

A run directory is ``<work_dir>/<gpx-stem>-<hash10>/``. Only settings that change the raw frames take part in the
hash (see ``scene_config``), so HUD and encoding changes reuse the rendered frames.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gpxflyover.config import AppConfig

logger = logging.getLogger(__name__)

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
VIDEO_IGNORED: tuple[str, ...] = (  # encoding only, raw frames unaffected
    "codec",
    "encoder",
    "bitrate_mbps",
    "crf",
    "vt_quality",
    "x264_preset",
)

_STEM_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]+")
_STEM_MAX_CHARS = 40


@dataclass(frozen=True, slots=True)
class RunPaths:
    root: Path
    frames_dir: Path
    manifest_path: Path
    camera_path: Path
    log_path: Path


def scene_config(cfg: AppConfig) -> dict[str, Any]:
    """The config sections that change raw frames (SCENE_SECTIONS minus the *_IGNORED keys), JSON-ready."""
    data = cfg.model_dump(mode="json")
    out: dict[str, Any] = {}
    for section in SCENE_SECTIONS:
        value = data[section]
        if section == "renderer":
            value = {k: v for k, v in value.items() if k not in RENDERER_IGNORED}
        elif section == "video":
            value = {k: v for k, v in value.items() if k not in VIDEO_IGNORED}
        out[section] = value
    return out


def scene_hash(gpx_path: Path, cfg: AppConfig, photo_paths: Sequence[Path] = ()) -> str:
    """sha256 hex digest over the scene config, the GPX bytes and each photo's name, size and whole-second mtime."""
    digest = hashlib.sha256()
    digest.update(json.dumps(scene_config(cfg), sort_keys=True).encode("utf-8"))
    digest.update(Path(gpx_path).read_bytes())
    for photo in sorted((Path(p) for p in photo_paths), key=str):
        stat = photo.stat()
        digest.update(f"{photo.name}:{stat.st_size}:{int(stat.st_mtime)}".encode())
    return digest.hexdigest()


def paths_for_root(root: Path) -> RunPaths:
    """RunPaths of an existing or new run directory (creates nothing)."""
    root = Path(root)
    return RunPaths(
        root=root,
        frames_dir=root / "frames",
        manifest_path=root / "manifest.json",
        camera_path=root / "camera.json",
        log_path=root / "render.log",
    )


def run_paths(work_dir: Path, gpx_path: Path, scene_hash_value: str) -> RunPaths:
    """RunPaths of the run directory for this GPX and scene hash (creates nothing)."""
    stem = _STEM_UNSAFE.sub("_", Path(gpx_path).stem)[:_STEM_MAX_CHARS]
    return paths_for_root(Path(work_dir) / f"{stem}-{scene_hash_value[:10]}")


def frame_path(paths: RunPaths, index: int, ext: str = "jpg") -> Path:
    """``frames/{index:06d}.{ext}`` inside the run directory."""
    return paths.frames_dir / f"{index:06d}.{ext}"


def missing_frames(paths: RunPaths, n_frames: int, ext: str = "jpg") -> list[int]:
    """Indices in [0, n_frames) whose frame file is absent or empty. Stale ``*.tmp`` files are deleted first."""
    if paths.frames_dir.is_dir():
        for stale in paths.frames_dir.glob("*.tmp"):
            stale.unlink(missing_ok=True)
    missing: list[int] = []
    for index in range(n_frames):
        path = frame_path(paths, index, ext)
        if not path.is_file() or path.stat().st_size == 0:
            missing.append(index)
    return missing


def write_manifest(paths: RunPaths, data: dict[str, Any]) -> None:
    """Write the manifest atomically (tmp file + os.replace); creates the run directory."""
    paths.root.mkdir(parents=True, exist_ok=True)
    tmp = paths.manifest_path.with_name(paths.manifest_path.name + ".tmp")
    text = json.dumps(data, indent=2, sort_keys=True, default=str)
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, paths.manifest_path)
    finally:
        tmp.unlink(missing_ok=True)


def read_manifest(paths: RunPaths) -> dict[str, Any]:
    """The manifest as a dict; {} if the file is missing, or with a warning if it is not valid JSON."""
    if not paths.manifest_path.is_file():
        return {}
    try:
        data = json.loads(paths.manifest_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        logger.warning("ignoring unreadable manifest %s: %s", paths.manifest_path, exc)
        return {}
    if not isinstance(data, dict):
        logger.warning("ignoring manifest %s: top level is not an object", paths.manifest_path)
        return {}
    return data
