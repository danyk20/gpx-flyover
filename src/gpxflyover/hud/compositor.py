"""HUD compositor (WP-16): builds the widgets of a layout, renders the transparent overlay and composites it onto
raw frames, streaming the results into the encoder in order."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import tzinfo
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from gpxflyover.config import HudConfig
from gpxflyover.hud.base import HudContext, Widget
from gpxflyover.hud.fonts import get_font
from gpxflyover.hud.layouts import LayoutSpec, to_pixels
from gpxflyover.hud.theme import make_theme
from gpxflyover.hud.units import resolve_cadence_multiplier, resolve_speed_mode
from gpxflyover.hud.widgets.elevation import ElevationProfileWidget
from gpxflyover.hud.widgets.minimap import MinimapWidget
from gpxflyover.hud.widgets.photo_card import PhotoCardWidget
from gpxflyover.hud.widgets.stats import StatsWidget
from gpxflyover.hud.widgets.title import TitleWidget
from gpxflyover.models import FrameState, Metrics, Photo, Track
from gpxflyover.video.encoder import FfmpegWriter

_logger = logging.getLogger(__name__)

_CHUNK_SIZE = 32
_DEBUG_FONT_PX = 18


class DebugWidget(Widget):
    """Debug overlay: frame index, video and track time, phase (WP-16)."""

    name = "debug"  # HudConfig.debug

    def prepare(self, ctx: HudContext) -> None:
        self._ctx = ctx
        self._font = get_font(ctx.theme.font_regular, ctx.theme.px(_DEBUG_FONT_PX))

    def draw(self, canvas: Image.Image, state: FrameState) -> None:
        box = self.box
        text = (
            f"frame {state.index}  video {state.video_time_s:.2f} s  "
            f"track {state.track_time_s:.2f} s  {state.phase.value}"
        )
        layer = Image.new("RGBA", (box.w, box.h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        theme = self._ctx.theme
        anchor_x, anchor_y = box.w // 2, box.h // 2
        shadow = max(1, theme.px(2))
        draw.text((anchor_x + shadow, anchor_y + shadow), text, font=self._font, fill=theme.shadow, anchor="mm")
        draw.text((anchor_x, anchor_y), text, font=self._font, fill=theme.text, anchor="mm")
        canvas.alpha_composite(layer, dest=(box.x, box.y))


WIDGETS: dict[str, type[Widget]] = {
    "stats": StatsWidget,
    "title": TitleWidget,
    "photo": PhotoCardWidget,
    "elevation": ElevationProfileWidget,
    "minimap": MinimapWidget,
    "debug": DebugWidget,
}


def _hr_max(track: Track, cfg: HudConfig) -> float | None:
    if cfg.hr_max is not None:
        return float(cfg.hr_max)
    hr = track.sensors.get("hr")
    if hr is None:
        return None
    finite = hr[np.isfinite(hr)]
    if finite.size == 0:
        return None
    return float(max(190.0, float(np.max(finite))))


def build_hud_context(
    track: Track, metrics: Metrics, photos: list[Photo], cfg: HudConfig, width: int, height: int, tz: tzinfo | None
) -> HudContext:
    """Resolved HUD inputs for one video size: theme, speed mode, cadence multiplier, HR maximum and text."""
    return HudContext(
        width=width,
        height=height,
        track=track,
        metrics=metrics,
        theme=make_theme(cfg, width, height),
        units=cfg.units,
        speed_mode=resolve_speed_mode(cfg.speed_mode, track.activity_type),
        cadence_multiplier=resolve_cadence_multiplier(track.activity_type),
        hr_max=_hr_max(track, cfg),
        title=cfg.title,
        subtitle=cfg.subtitle,
        tz=tz,
        photos=list(photos),
        stats=list(cfg.stats),
    )


class HudCompositor:
    def __init__(self, layout: LayoutSpec, ctx: HudContext, enabled: set[str] | None = None) -> None:
        self._ctx = ctx
        self._layout = layout
        self._widgets: list[Widget] = []
        for placement in layout.placements:
            if enabled is not None and placement.widget not in enabled:
                continue
            widget_cls = WIDGETS[placement.widget]
            box = to_pixels(placement.box, ctx.width, ctx.height)
            widget = widget_cls(box, placement.options)
            widget.prepare(ctx)
            self._widgets.append(widget)

    def _size(self) -> tuple[int, int]:
        """(width, height) of the frames this compositor accepts."""
        return self._ctx.width, self._ctx.height

    def render_overlay(self, state: FrameState) -> Image.Image:  # RGBA, transparent background
        overlay = Image.new("RGBA", (self._ctx.width, self._ctx.height), (0, 0, 0, 0))
        for widget in self._widgets:
            widget.draw(overlay, state)
        return overlay

    def composite(self, frame: Image.Image, state: FrameState) -> Image.Image:  # RGB
        if frame.size != self._size():
            raise ValueError(f"frame must be {self._size()[0]}x{self._size()[1]}, got {frame.size[0]}x{frame.size[1]}")
        base = frame.convert("RGBA")
        base.alpha_composite(self.render_overlay(state))
        return base.convert("RGB")


def _load_rgb(path: Path) -> Image.Image:
    with Image.open(path) as im:
        return im.convert("RGB")


def compose_frames(
    frame_paths: Sequence[Path],
    states: Sequence[FrameState],
    compositor: HudCompositor | None,
    writer: FfmpegWriter,
    workers: int = 1,
    on_progress: Callable[[int, int], None] | None = None,
) -> None:
    """Decode, composite and write every frame in order.

    Raises:
        ValueError: if the lengths differ, workers < 1, or a frame does not match the compositor's size.
    """
    if len(frame_paths) != len(states):
        raise ValueError(f"frame_paths ({len(frame_paths)}) and states ({len(states)}) must have the same length")
    if workers < 1:
        raise ValueError(f"workers must be >= 1, got {workers}")
    total = len(frame_paths)

    def process(index: int) -> Image.Image:
        image = _load_rgb(Path(frame_paths[index]))
        if compositor is None:
            return image
        return compositor.composite(image, states[index])

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, total, _CHUNK_SIZE):
            stop = min(start + _CHUNK_SIZE, total)
            for image in pool.map(process, range(start, stop)):
                writer.write(image)
                done += 1
                if on_progress is not None:
                    on_progress(done, total)
    _logger.debug("composed %d frames with %d worker(s)", done, workers)
