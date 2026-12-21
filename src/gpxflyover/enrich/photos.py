"""enrich/photos.py stub (WP-13). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from pathlib import Path

from PIL import Image

from gpxflyover.config import PhotosConfig
from gpxflyover.models import Hold, Photo, Track

PHOTO_SUFFIXES: tuple[str, ...] = (".jpg", ".jpeg", ".heic", ".heif", ".png", ".tif", ".tiff")


@dataclass(slots=True)
class PhotoMeta:
    path: Path
    taken_local: datetime | None  # naive EXIF DateTimeOriginal
    utc_offset: timedelta | None  # EXIF OffsetTimeOriginal, if present
    lat: float | None
    lon: float | None
    width: int  # after EXIF orientation
    height: int


def find_photos(folder: Path) -> list[Path]:
    """Image files directly in folder (case-insensitive suffix match), sorted by name."""
    raise NotImplementedError("WP-13")


def read_photo_meta(path: Path) -> PhotoMeta:
    """EXIF time, offset, GPS and oriented size via Pillow (HEIC through pillow-heif)."""
    raise NotImplementedError("WP-13")


def match_photos(metas: list[PhotoMeta], track: Track, tz: tzinfo | None, cfg: PhotosConfig) -> list[Photo]:
    """Place photos on the track by GPS (time breaks ties on loops) or by time; sorted by track time."""
    raise NotImplementedError("WP-13")


def thin_photos(photos: list[Photo], min_gap_track_s: float) -> list[Photo]:
    """Drop photos closer than min_gap_track_s (track time) to the previously kept one."""
    raise NotImplementedError("WP-13")


def make_holds(photos: list[Photo], hold_s: float) -> list[Hold]:
    """One Hold per photo, reason "photo:<index>"."""
    raise NotImplementedError("WP-13")


def load_photo_image(path: Path, max_w: int, max_h: int) -> Image.Image:
    """RGB image, EXIF-transposed, fitted inside max_w x max_h."""
    raise NotImplementedError("WP-13")
