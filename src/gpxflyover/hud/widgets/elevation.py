"""ElevationProfileWidget module (stub)."""

from __future__ import annotations

from PIL import Image

from gpxflyover.hud.base import HudContext, Widget
from gpxflyover.models import FrameState


class ElevationProfileWidget(Widget):
    """Elevation profile with progress marker (WP-11)."""

    name = "elevation"

    def prepare(self, ctx: HudContext) -> None:
        raise NotImplementedError("WP-11")

    def draw(self, canvas: Image.Image, state: FrameState) -> None:
        raise NotImplementedError("WP-11")
