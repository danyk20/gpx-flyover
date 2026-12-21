"""TitleWidget module (WP-10): activity title and start date on a shadowed text block, without a panel."""

from __future__ import annotations

from datetime import UTC
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from gpxflyover.hud.base import RGBA, HudContext, Widget
from gpxflyover.hud.fonts import get_font
from gpxflyover.models import FrameState

_Font = ImageFont.FreeTypeFont | ImageFont.ImageFont
_ELLIPSIS = "…"
_SHADOW: RGBA = (0, 0, 0, 140)
_SHADOW_OFFSET_PX = 2
_TITLE_PX = 40
_TITLE_MIN_PX = 24
_SUBTITLE_PX = 24
_LINE_GAP_PX = 8


def _start_label(ctx: HudContext) -> str | None:
    """'18 Dec 2026 · 09:53' in ctx.tz (day number without zero padding), or None without a start time."""
    start = ctx.track.start_time
    if start is None:
        return None
    local = start.astimezone(ctx.tz or UTC)
    return f"{local.day} {local.strftime('%b %Y · %H:%M')}"


def _fit_text(text: str, path: Path | None, max_px: int, min_px: int, max_w: int) -> tuple[_Font, str]:
    """Largest font size in [min_px, max_px] that fits max_w; below min_px the text is cut with an ellipsis."""
    size = max_px
    font = get_font(path, size)
    while font.getlength(text) > max_w and size > min_px:
        size -= 1
        font = get_font(path, size)
    if font.getlength(text) <= max_w:
        return font, text
    while text and font.getlength(text + _ELLIPSIS) > max_w:
        text = text[:-1]
    return font, (text.rstrip() + _ELLIPSIS) if text else _ELLIPSIS


class TitleWidget(Widget):
    """Title card with activity name and date (WP-10)."""

    name = "title"

    def prepare(self, ctx: HudContext) -> None:
        self._ctx = ctx
        theme = ctx.theme
        box = self.box
        title = ctx.title or ctx.track.name or "Activity"
        subtitle = ctx.subtitle or _start_label(ctx)
        pad = theme.px(theme.padding)
        max_w = box.w - 2 * pad
        shadow = theme.px(_SHADOW_OFFSET_PX)
        layer = Image.new("RGBA", (box.w, box.h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)

        title_font, title_text = _fit_text(title, theme.font_bold, theme.px(_TITLE_PX), theme.px(_TITLE_MIN_PX), max_w)
        ascent, descent = title_font.getmetrics()
        baseline = pad + ascent
        _shadowed(draw, (pad, baseline), title_text, title_font, theme.text, shadow)
        y = baseline + descent

        if subtitle:
            sub_font, sub_text = _fit_text(
                subtitle, theme.font_regular, theme.px(_SUBTITLE_PX), theme.px(_SUBTITLE_PX), max_w
            )
            sub_ascent, _ = sub_font.getmetrics()
            _shadowed(draw, (pad, y + theme.px(_LINE_GAP_PX) + sub_ascent), sub_text, sub_font, theme.muted, shadow)
        self._layer = layer

    def draw(self, canvas: Image.Image, state: FrameState) -> None:
        box = self.box
        canvas.alpha_composite(self._layer, dest=(box.x, box.y))


def _shadowed(
    draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, font: _Font, fill: RGBA, shadow_px: int
) -> None:
    """Offset copy in the shadow colour first, then the real text (legibility on bright snow or sky)."""
    x, y = xy
    draw.text((x + shadow_px, y + shadow_px), text, font=font, fill=_SHADOW, anchor="ls")
    draw.text((x, y), text, font=font, fill=fill, anchor="ls")
