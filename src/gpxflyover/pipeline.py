"""pipeline.py stub (WP-18). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, tzinfo
from pathlib import Path

from gpxflyover.config import AppConfig, LightingConfig
from gpxflyover.models import FrameState, Metrics, Photo, PlaceLabel, SceneSpec, Timeline, Track
from gpxflyover.render.base import Renderer


class PipelineError(RuntimeError):
    """Raised by the render pipeline for unrecoverable input or state (WP-18)."""


@dataclass(slots=True)
class Prepared:
    track: Track
    metrics: Metrics
    photos: list[Photo]
    labels: list[PlaceLabel]
    tz: tzinfo | None
    timeline: Timeline
    frames: list[FrameState]


RendererFactory = Callable[[AppConfig, int, int, Path], Renderer]  # (cfg, width, height, cache_dir)


def prepare(gpx_path: Path, cfg: AppConfig, *, fetch_labels: bool = True) -> Prepared:
    raise NotImplementedError("WP-18")


def lighting_utc(
    state: FrameState, cfg: LightingConfig, tz: tzinfo | None, start_utc: datetime | None
) -> datetime | None:
    raise NotImplementedError("WP-18")


def build_scene(prepared: Prepared, renderer: Renderer, cfg: AppConfig) -> SceneSpec:
    raise NotImplementedError("WP-18")


def make_renderer(cfg: AppConfig, width: int, height: int, cache_dir: Path) -> Renderer:
    raise NotImplementedError("WP-18")


def render(
    gpx_path: Path,
    out_path: Path,
    cfg: AppConfig,
    *,
    renderer_factory: RendererFactory | None = None,
    resume: bool = True,
    clean_frames: bool = False,
    on_progress: Callable[[str, int, int], None] | None = None,
) -> Path:
    raise NotImplementedError("WP-18")


def render_still(
    gpx_path: Path, out_png: Path, cfg: AppConfig, at: float, *, renderer_factory: RendererFactory | None = None
) -> Path:
    raise NotImplementedError("WP-18")


def recompose(
    run_dir: Path,
    out_path: Path,
    cfg: AppConfig | None = None,
    *,
    on_progress: Callable[[str, int, int], None] | None = None,
) -> Path:
    raise NotImplementedError("WP-18")
