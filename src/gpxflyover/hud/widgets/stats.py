"""Stats tiles widget (WP-10). Options: columns=2, tile_h=92, gap=10, max_keys=None."""

from __future__ import annotations

from PIL import Image

from gpxflyover.hud.base import HudContext, Widget
from gpxflyover.models import FrameState


class StatsWidget(Widget):
    """Grid of metric tiles (distance, pace, elevation, heart rate ...)."""

    name = "stats"

    def prepare(self, ctx: HudContext) -> None:
        raise NotImplementedError("WP-10")

    def draw(self, canvas: Image.Image, state: FrameState) -> None:
        raise NotImplementedError("WP-10")
