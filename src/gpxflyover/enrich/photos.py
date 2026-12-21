"""Geotagged photos: EXIF reading, placement on the track, and timeline holds (WP-13).

Times: EXIF DateTimeOriginal has no zone; it is interpreted with the EXIF offset, else the activity
timezone, else UTC. Track times are seconds since the track start.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from gpxflyover.config import PhotosConfig
from gpxflyover.geo import haversine_m
from gpxflyover.models import Hold, Photo, Track

try:  # HEIC/HEIF support is optional at import time
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:  # pragma: no cover - depends on the installed extras
    pass

logger = logging.getLogger(__name__)

PHOTO_SUFFIXES: tuple[str, ...] = (".jpg", ".jpeg", ".heic", ".heif", ".png", ".tif", ".tiff")

_TAG_ORIENTATION = 0x0112
_TAG_EXIF_IFD = 0x8769
_TAG_GPS_IFD = 0x8825
_TAG_DATETIME = 0x0132  # IFD0 DateTime (fallback)
_TAG_DATETIME_ORIGINAL = 0x9003
_TAG_OFFSET_ORIGINAL = 0x9011
_SWAPPED_ORIENTATIONS = (5, 6, 7, 8)
_TIME_WINDOW_S = 60.0
_EXIF_TIME_FORMAT = "%Y:%m:%d %H:%M:%S"
_OFFSET_RE = re.compile(r"^([+-])(\d{2}):(\d{2})$")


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
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError(f"photo folder is not a directory: {folder}")
    found = [
        p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in PHOTO_SUFFIXES
    ]
    return sorted(found, key=lambda p: p.name)


def _parse_exif_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value.strip(), _EXIF_TIME_FORMAT)
    except ValueError:
        return None


def _parse_offset(value: object) -> timedelta | None:
    if not isinstance(value, str):
        return None
    match = _OFFSET_RE.match(value.strip())
    if match is None:
        return None
    sign = -1 if match.group(1) == "-" else 1
    hours, minutes = int(match.group(2)), int(match.group(3))
    if hours > 23 or minutes > 59:
        return None
    return sign * timedelta(hours=hours, minutes=minutes)


def _dms(value: object) -> float | None:
    """Degrees, minutes, seconds (rationals allowed) -> decimal degrees; None if malformed."""
    try:
        d, m, s = value  # type: ignore[misc]
        return float(d) + float(m) / 60.0 + float(s) / 3600.0
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _read_gps(exif: Image.Exif) -> tuple[float | None, float | None]:
    gps = exif.get_ifd(_TAG_GPS_IFD)
    if not gps:
        return None, None
    lat = _dms(gps.get(2))
    lon = _dms(gps.get(4))
    if lat is None or lon is None:
        return None, None
    if gps.get(1) == "S":
        lat = -lat
    if gps.get(3) == "W":
        lon = -lon
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None, None
    return lat, lon


def read_photo_meta(path: Path) -> PhotoMeta:
    """EXIF time, offset, GPS and oriented size via Pillow (HEIC through pillow-heif)."""
    with Image.open(path) as im:
        exif = im.getexif()
        width, height = im.size
    orientation = exif.get(_TAG_ORIENTATION)
    if orientation in _SWAPPED_ORIENTATIONS:
        width, height = height, width

    exif_ifd = exif.get_ifd(_TAG_EXIF_IFD)
    taken = _parse_exif_time(exif_ifd.get(_TAG_DATETIME_ORIGINAL))
    if taken is None:
        taken = _parse_exif_time(exif.get(_TAG_DATETIME))
    offset = _parse_offset(exif_ifd.get(_TAG_OFFSET_ORIGINAL))
    lat, lon = _read_gps(exif)
    return PhotoMeta(
        path=Path(path),
        taken_local=taken,
        utc_offset=offset,
        lat=lat,
        lon=lon,
        width=int(width),
        height=int(height),
    )


def _utc_time(meta: PhotoMeta, tz: tzinfo | None, time_offset_s: float) -> datetime | None:
    if meta.taken_local is None:
        return None
    if meta.utc_offset is not None:
        utc = (meta.taken_local - meta.utc_offset).replace(tzinfo=UTC)
    elif tz is not None:
        utc = meta.taken_local.replace(tzinfo=tz).astimezone(UTC)
    else:
        utc = meta.taken_local.replace(tzinfo=UTC)
    return utc + timedelta(seconds=time_offset_s)


def _gps_index(lat: float, lon: float, t_time: float | None, track: Track, max_distance_m: float) -> int | None:
    dist = np.asarray(haversine_m(lat, lon, track.lat, track.lon), dtype=np.float64)
    candidates = np.flatnonzero(dist <= max_distance_m)
    if candidates.size == 0:
        return None
    if t_time is None:
        return int(candidates[int(np.argmin(dist[candidates]))])
    # Split candidates into passes (runs of consecutive track indices). Loops and out-and-back routes
    # pass the same spot several times: the time picks the pass, the distance picks the point within it.
    breaks = np.flatnonzero(np.diff(candidates) > 1)
    passes = np.split(candidates, breaks + 1)
    closest_in_time = int(candidates[int(np.argmin(np.abs(track.t[candidates] - t_time)))])
    chosen = next(p for p in passes if closest_in_time in p)
    return int(chosen[int(np.argmin(dist[chosen]))])


def match_photos(metas: list[PhotoMeta], track: Track, tz: tzinfo | None, cfg: PhotosConfig) -> list[Photo]:
    """Place photos on the track by GPS (time breaks ties on loops) or by time; sorted by track time."""
    t_end = float(track.t[-1])
    placed: list[Photo] = []
    for meta in metas:
        utc = _utc_time(meta, tz, cfg.time_offset_s)
        t_time: float | None = None
        if utc is not None and track.start_time is not None:
            t_time = (utc - track.start_time).total_seconds()

        idx: int | None = None
        match = ""
        track_time_s = 0.0
        if meta.lat is not None and meta.lon is not None:
            idx = _gps_index(meta.lat, meta.lon, t_time, track, cfg.max_distance_m)
            if idx is not None:
                match = "gps"
                track_time_s = float(track.t[idx])
        if idx is None and t_time is not None and -_TIME_WINDOW_S <= t_time <= t_end + _TIME_WINDOW_S:
            track_time_s = float(np.clip(t_time, 0.0, t_end))
            idx = int(np.argmin(np.abs(track.t - track_time_s)))
            match = "time"
        if idx is None:
            logger.info(
                "not placed: %s has no GPS within %.0f m and no matching time",
                meta.path.name,
                cfg.max_distance_m,
            )
            continue
        placed.append(
            Photo(
                path=meta.path,
                taken_utc=utc,
                lat=meta.lat,
                lon=meta.lon,
                track_time_s=track_time_s,
                point_index=idx,
                match=match,
                width=meta.width,
                height=meta.height,
            )
        )

    placed.sort(key=lambda p: p.track_time_s)
    if len(placed) > cfg.max_photos:
        picks = np.unique(np.round(np.linspace(0, len(placed) - 1, cfg.max_photos)).astype(int))
        placed = [placed[int(i)] for i in picks]
    return placed


def thin_photos(photos: list[Photo], min_gap_track_s: float) -> list[Photo]:
    """Drop photos closer than min_gap_track_s (track time) to the previously kept one."""
    kept: list[Photo] = []
    for photo in sorted(photos, key=lambda p: p.track_time_s):
        if kept and photo.track_time_s - kept[-1].track_time_s < min_gap_track_s:
            continue
        kept.append(photo)
    return kept


def make_holds(photos: list[Photo], hold_s: float) -> list[Hold]:
    """One Hold per photo, reason "photo:<index>"."""
    if hold_s <= 0:
        return []
    return [Hold(p.track_time_s, hold_s, f"photo:{i}") for i, p in enumerate(photos)]


def load_photo_image(path: Path, max_w: int, max_h: int) -> Image.Image:
    """RGB image, EXIF-transposed, fitted inside max_w x max_h."""
    if max_w <= 0 or max_h <= 0:
        raise ValueError(f"max_w and max_h must be positive, got {max_w} x {max_h}")
    with Image.open(path) as im:
        oriented = ImageOps.exif_transpose(im)
        rgb = oriented.convert("RGB")
    rgb.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    return rgb
