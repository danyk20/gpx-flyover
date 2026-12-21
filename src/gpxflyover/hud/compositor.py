"""hud/compositor.py stub (WP-16). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import tzinfo
from pathlib import Path

from PIL import Image

from gpxflyover.config import HudConfig
from gpxflyover.hud.base import HudContext, Widget
from gpxflyover.hud.layouts import LayoutSpec
from gpxflyover.hud.widgets.elevation import ElevationProfileWidget
from gpxflyover.hud.widgets.minimap import MinimapWidget
from gpxflyover.hud.widgets.photo_card import PhotoCardWidget
from gpxflyover.hud.widgets.stats import StatsWidget
from gpxflyover.hud.widgets.title import TitleWidget
from gpxflyover.models import FrameState, Metrics, Photo, Track
from gpxflyover.video.encoder import FfmpegWriter


class DebugWidget(Widget):
    """Debug overlay: frame index, video and track time, phase (WP-16)."""

    name = "debug"  # HudConfig.debug

    def prepare(self, ctx: HudContext) -> None:
        raise NotImplementedError("WP-16")

    def draw(self, canvas: Image.Image, state: FrameState) -> None:
        raise NotImplementedError("WP-16")


WIDGETS: dict[str, type[Widget]] = {
    "stats": StatsWidget,
    "title": TitleWidget,
    "photo": PhotoCardWidget,
    "elevation": ElevationProfileWidget,
    "minimap": MinimapWidget,
    "debug": DebugWidget,
}


def build_hud_context(
    track: Track, metrics: Metrics, photos: list[Photo], cfg: HudConfig, width: int, height: int, tz: tzinfo | None
) -> HudContext:
    raise NotImplementedError("WP-16")


class HudCompositor:
    def __init__(self, layout: LayoutSpec, ctx: HudContext, enabled: set[str] | None = None) -> None:
        raise NotImplementedError("WP-16")

    def render_overlay(self, state: FrameState) -> Image.Image:  # RGBA, transparent background
        raise NotImplementedError("WP-16")

    def composite(self, frame: Image.Image, state: FrameState) -> Image.Image:  # RGB
        raise NotImplementedError("WP-16")


def compose_frames(
    frame_paths: Sequence[Path],
    states: Sequence[FrameState],
    compositor: HudCompositor | None,
    writer: FfmpegWriter,
    workers: int = 1,
    on_progress: Callable[[int, int], None] | None = None,
) -> None:
    raise NotImplementedError("WP-16")
