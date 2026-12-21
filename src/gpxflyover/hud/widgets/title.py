"""TitleWidget module (stub)."""

from __future__ import annotations

from PIL import Image

from gpxflyover.hud.base import HudContext, Widget
from gpxflyover.models import FrameState


class TitleWidget(Widget):
    """Title card with activity name and date (WP-10)."""

    name = "title"

    def prepare(self, ctx: HudContext) -> None:
        raise NotImplementedError("WP-10")

    def draw(self, canvas: Image.Image, state: FrameState) -> None:
        raise NotImplementedError("WP-10")
