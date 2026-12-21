"""Font discovery and cached loading for the HUD. Uses only system font files; nothing is downloaded."""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

_logger = logging.getLogger(__name__)

REGULAR_CANDIDATES: tuple[Path, ...] = (
    Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
)
BOLD_CANDIDATES: tuple[Path, ...] = (
    Path("/System/Library/Fonts/Supplemental/DIN Alternate Bold.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
)


def _pick(configured: Path | None, candidates: tuple[Path, ...]) -> Path | None:
    if configured is not None:
        if configured.is_file():
            return configured
        _logger.warning("Configured font %s not found; falling back to a system font", configured)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def resolve_font_paths(regular: Path | None = None, bold: Path | None = None) -> tuple[Path | None, Path | None]:
    """Configured paths if they exist, else the first existing candidate, else None (Pillow default font)."""
    return _pick(regular, REGULAR_CANDIDATES), _pick(bold, BOLD_CANDIDATES)


@lru_cache(maxsize=256)
def _load_font(path_str: str, size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if path_str:
        return ImageFont.truetype(path_str, size_px)
    return ImageFont.load_default(size=size_px)


def get_font(path: Path | None, size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Cached font loader; path None -> ImageFont.load_default(size=size_px)."""
    return _load_font(str(path) if path else "", size_px)
