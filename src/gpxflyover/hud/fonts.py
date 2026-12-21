"""hud/fonts.py stub (WP-04). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from pathlib import Path

from PIL import ImageFont

REGULAR_CANDIDATES: tuple[Path, ...] = ()  # filled by WP-04 from the machine (see WP-04)
BOLD_CANDIDATES: tuple[Path, ...] = ()


def resolve_font_paths(regular: Path | None = None, bold: Path | None = None) -> tuple[Path | None, Path | None]:
    """Configured paths if they exist, else the first existing candidate, else None (Pillow default font)."""
    raise NotImplementedError("WP-04")


def get_font(path: Path | None, size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Cached font loader; path None -> ImageFont.load_default(size=size_px)."""
    raise NotImplementedError("WP-04")
