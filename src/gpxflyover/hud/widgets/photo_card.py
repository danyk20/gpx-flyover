"""PhotoCardWidget module (WP-10): white-bordered photo card with a soft shadow and the capture time."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from gpxflyover.hud.base import RGBA, HudContext, Theme, Widget
from gpxflyover.hud.fonts import get_font
from gpxflyover.hud.units import format_clock
from gpxflyover.models import FrameState, Photo

_logger = logging.getLogger(__name__)
_Font = ImageFont.FreeTypeFont | ImageFont.ImageFont

_BORDER_PX = 8
_CORNER_PX = 14
_PHOTO_CORNER_PX = 6
_CAPTION_PX = 20
_CAPTION_PAD_PX = 8
_SHADOW_MARGIN_PX = 24
_SHADOW_OFFSET_PX = 4
_SHADOW_BLUR_PX = 8
_SHADOW: RGBA = (0, 0, 0, 120)
_CARD_FILL: RGBA = (255, 255, 255, 255)
_CAPTION_FILL: RGBA = (51, 51, 51, 255)
_SLIDE_PX = 40
_ALPHA_LEVELS = 16  # cached opacity steps per card


def _enable_heif() -> None:
    """Register the HEIF/HEIC opener once at import; without pillow-heif, HEIC photos are skipped with a warning."""
    try:
        from pillow_heif import register_heif_opener
    except ImportError:
        _logger.info("pillow-heif is not installed; HEIC photos cannot be shown")
        return
    register_heif_opener()


_enable_heif()


@dataclass(slots=True)
class _Card:
    image: Image.Image  # full RGBA card including the shadow margin
    x: int  # box-relative top-left of `image`
    y: int


def _load_photo(path: Path) -> Image.Image:
    """Load a photo as RGB with the EXIF orientation applied."""
    with Image.open(path) as opened:
        return ImageOps.exif_transpose(opened).convert("RGB")


def _caption_height(font: _Font, theme: Theme) -> int:
    ascent, descent = font.getmetrics()
    return ascent + descent + 2 * theme.px(_CAPTION_PAD_PX)


class PhotoCardWidget(Widget):
    """Photo card shown during photo holds (WP-10)."""

    name = "photo"

    def prepare(self, ctx: HudContext) -> None:
        self._ctx = ctx
        self._levels: dict[tuple[int, int], Image.Image] = {}
        self._cards: list[_Card | None] = [self._build_card(ctx, photo, i) for i, photo in enumerate(ctx.photos)]

    def _build_card(self, ctx: HudContext, photo: Photo, index: int) -> _Card | None:
        """Card for one photo, fitted into the box; None (with a logged warning) when the photo cannot be loaded."""
        try:
            source = _load_photo(photo.path)
        except Exception as exc:  # PIL raises OSError subclasses and DecompressionBombError; all mean "skip"
            _logger.warning("Skipping photo %d (%s): %s", index, photo.path, exc)
            return None
        theme = ctx.theme
        box = self.box
        border = theme.px(_BORDER_PX)
        margin = theme.px(_SHADOW_MARGIN_PX)
        font = get_font(theme.font_regular, theme.px(_CAPTION_PX))
        caption_h = _caption_height(font, theme)
        avail_w = box.w - 2 * margin - 2 * border
        avail_h = box.h - 2 * margin - 2 * border - caption_h
        if avail_w <= 0 or avail_h <= 0:
            _logger.warning("HUD photo box %dx%d is too small for a photo card", box.w, box.h)
            return None
        pw, ph = source.size
        scale = min(1.0, avail_w / pw, avail_h / ph)  # downscale to fit; small photos keep their size
        if scale < 1.0:
            source = source.resize((max(1, round(pw * scale)), max(1, round(ph * scale))), Image.Resampling.LANCZOS)
        nw, nh = source.size
        card_w = nw + 2 * border
        card_h = nh + 2 * border + caption_h
        full_w = card_w + 2 * margin
        full_h = card_h + 2 * margin
        offset = theme.px(_SHADOW_OFFSET_PX)
        corner = theme.px(_CORNER_PX)

        shadow = Image.new("RGBA", (full_w, full_h), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rounded_rectangle(
            (margin, margin + offset, margin + card_w, margin + card_h + offset), radius=corner, fill=_SHADOW
        )
        image = shadow.filter(ImageFilter.GaussianBlur(theme.px(_SHADOW_BLUR_PX)))
        body = Image.new("RGBA", (full_w, full_h), (0, 0, 0, 0))
        ImageDraw.Draw(body).rounded_rectangle(
            (margin, margin, margin + card_w - 1, margin + card_h - 1), radius=corner, fill=_CARD_FILL
        )
        image = Image.alpha_composite(image, body)

        photo_rgba = source.convert("RGBA")
        mask = Image.new("L", (nw, nh), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, nw - 1, nh - 1), radius=theme.px(_PHOTO_CORNER_PX), fill=255)
        photo_rgba.putalpha(mask)
        image = Image.alpha_composite(image, _at(photo_rgba, full_w, full_h, margin + border, margin + border))

        caption = format_clock(photo.taken_utc, ctx.tz)
        caption_top = margin + border + nh
        ImageDraw.Draw(image).text(
            (margin + card_w // 2, caption_top + caption_h // 2),
            caption,
            font=font,
            fill=_CAPTION_FILL,
            anchor="mm",
        )
        return _Card(
            image=image,
            x=(box.w - full_w) // 2,
            y=(box.h - full_h) // 2,
        )

    def _level_image(self, index: int, level: int) -> Image.Image:
        """Card image with its alpha scaled to `level` / (_ALPHA_LEVELS - 1); built once per (card, level)."""
        key = (index, level)
        cached = self._levels.get(key)
        if cached is None:
            card = self._cards[index]
            assert card is not None  # callers check
            scale = level / (_ALPHA_LEVELS - 1)
            cached = card.image.copy()
            cached.putalpha(cached.getchannel("A").point(lambda v: round(v * scale)))
            self._levels[key] = cached
        return cached

    def draw(self, canvas: Image.Image, state: FrameState) -> None:
        index = state.active_photo
        if index is None or state.photo_alpha <= 0 or not 0 <= index < len(self._cards):
            return
        card = self._cards[index]
        if card is None:
            return
        theme = self._ctx.theme
        box = self.box
        level = round(min(1.0, state.photo_alpha) * (_ALPHA_LEVELS - 1))
        if level == 0:
            return
        alpha = level / (_ALPHA_LEVELS - 1)
        image = self._level_image(index, level)
        x = box.x + card.x
        y = box.y + card.y + round((1.0 - alpha) * theme.px(_SLIDE_PX))
        # clip to the box and the canvas
        x0 = max(box.x, 0, x)
        y0 = max(box.y, 0, y)
        x1 = min(box.x + box.w, canvas.width, x + image.width)
        y1 = min(box.y + box.h, canvas.height, y + image.height)
        if x1 <= x0 or y1 <= y0:
            return
        visible = image.crop((x0 - x, y0 - y, x1 - x, y1 - y))
        canvas.alpha_composite(visible, dest=(x0, y0))


def _at(image: Image.Image, width: int, height: int, left: int, top: int) -> Image.Image:
    """Transparent (width, height) canvas with `image` placed at (left, top)."""
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    layer.paste(image, (left, top))
    return layer
