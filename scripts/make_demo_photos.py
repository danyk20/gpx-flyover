"""Generate synthetic geotagged demo photos along a GPX track (WP-20).

    uv run --frozen python scripts/make_demo_photos.py GPX OUT_DIR [--count 3]

Picks points at k / (count + 1) of the track distance (25 / 50 / 75 % for count 3), writes OUT_DIR/photo_<k>.jpg
(1600 x 1200 RGB: sky-to-grass gradient, "Photo k" and the local time HH:MM) with EXIF DateTimeOriginal and
OffsetTimeOriginal in the track's local time, and a GPS position 10 m east of the chosen point. Coordinates of the
track are never printed.
"""

from __future__ import annotations

import argparse
import logging
import math
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from PIL.TiffImagePlugin import IFDRational

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from gpxflyover.config import load_config  # noqa: E402
from gpxflyover.enrich.timezone import resolve_timezone  # noqa: E402
from gpxflyover.hud.fonts import get_font, resolve_font_paths  # noqa: E402
from gpxflyover.io.gpx_reader import read_gpx  # noqa: E402
from gpxflyover.models import Track  # noqa: E402
from gpxflyover.processing.clean import clean_track  # noqa: E402
from gpxflyover.processing.metrics import compute_metrics  # noqa: E402

_logger = logging.getLogger("make_demo_photos")
_WIDTH = 1600
_HEIGHT = 1200
_SKY = (135, 206, 235)  # sky blue, top
_GRASS = (60, 150, 70)  # green, bottom
_EAST_OFFSET_M = 10.0
_EARTH_RADIUS_M = 6_371_008.8
_TAG_EXIF_IFD = 0x8769
_TAG_GPS_IFD = 0x8825
_TAG_DATETIME_ORIGINAL = 0x9003
_TAG_OFFSET_ORIGINAL = 0x9011
_EXIF_TIME_FORMAT = "%Y:%m:%d %H:%M:%S"


def _gradient() -> np.ndarray:
    """Vertical sky-to-grass gradient, shape (H, W, 3), uint8."""
    fraction = np.linspace(0.0, 1.0, _HEIGHT)[:, None, None]
    sky = np.array(_SKY, dtype=np.float64)
    grass = np.array(_GRASS, dtype=np.float64)
    rows = sky * (1.0 - fraction) + grass * fraction
    return np.broadcast_to(rows, (_HEIGHT, _WIDTH, 3)).astype(np.uint8).copy()


def _to_dms(value: float) -> tuple[IFDRational, IFDRational, IFDRational]:
    """Non-negative decimal degrees -> EXIF degree/minute/second rationals (seconds to 1/100)."""
    degrees = int(value)
    minutes_full = (value - degrees) * 60.0
    minutes = int(minutes_full)
    seconds = round((minutes_full - minutes) * 60.0 * 100)
    return (IFDRational(degrees, 1), IFDRational(minutes, 1), IFDRational(seconds, 100))


def _offset_east(lat: float, lon: float, metres: float) -> tuple[float, float]:
    """Point moved `metres` due east (spherical model, same radius as geo.haversine_m)."""
    dlon = math.degrees(metres / (_EARTH_RADIUS_M * math.cos(math.radians(lat))))
    return lat, lon + dlon


def _exif(local_time_str: str, offset_str: str, lat: float, lon: float) -> Image.Exif:
    """EXIF with the time and offset (Exif IFD) and the GPS position (GPS IFD)."""
    exif = Image.Exif()
    exif_ifd = exif.get_ifd(_TAG_EXIF_IFD)
    exif_ifd[_TAG_DATETIME_ORIGINAL] = local_time_str
    exif_ifd[_TAG_OFFSET_ORIGINAL] = offset_str
    gps_ifd = exif.get_ifd(_TAG_GPS_IFD)
    gps_ifd[1] = "N" if lat >= 0 else "S"
    gps_ifd[2] = _to_dms(abs(lat))
    gps_ifd[3] = "E" if lon >= 0 else "W"
    gps_ifd[4] = _to_dms(abs(lon))
    return exif


def _draw_text(image: Image.Image, number: int, clock: str) -> None:
    """Centred "Photo <number>" and the local time below it; no coordinates."""
    regular, _ = resolve_font_paths()
    title_font = get_font(regular, 160)
    clock_font = get_font(regular, 110)
    draw = ImageDraw.Draw(image)
    centre_x = _WIDTH / 2
    draw.text((centre_x, _HEIGHT * 0.42), f"Photo {number}", font=title_font, fill=(255, 255, 255), anchor="mm")
    draw.text((centre_x, _HEIGHT * 0.60), clock, font=clock_font, fill=(255, 255, 255), anchor="mm")


def _pick_indices(dist_m: np.ndarray, count: int) -> list[int]:
    """Index of the track point nearest to k / (count + 1) of the total distance, for k = 1..count."""
    total = float(dist_m[-1])
    targets = [total * k / (count + 1) for k in range(1, count + 1)]
    return [int(np.argmin(np.abs(dist_m - target))) for target in targets]


def make_demo_photos(gpx_path: Path, out_dir: Path, count: int = 3) -> list[Path]:
    """Write `count` demo JPEGs for the track in gpx_path into out_dir; return their paths in order.

    Raises ValueError if count < 1 or the track has no timestamps.
    """
    if count < 1:
        raise ValueError(f"count must be at least 1, got {count}")
    track: Track = clean_track(read_gpx(Path(gpx_path)))
    if track.start_time is None:
        raise ValueError("the demo photo generator needs timestamps in the GPX (track has no start time)")
    metrics = compute_metrics(track, load_config().metrics)
    tz = resolve_timezone("auto", float(track.lat[0]), float(track.lon[0]))
    total_m = float(metrics.dist_m[-1])

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    gradient = _gradient()
    paths: list[Path] = []
    for k, index in enumerate(_pick_indices(metrics.dist_m, count), start=1):
        utc = track.start_time + timedelta(seconds=float(track.t[index]))
        local = utc.astimezone(tz)
        offset = local.utcoffset() or timedelta(0)
        total_minutes = int(offset.total_seconds() // 60)
        sign = "+" if total_minutes >= 0 else "-"
        offset_str = f"{sign}{abs(total_minutes) // 60:02d}:{abs(total_minutes) % 60:02d}"
        lat, lon = _offset_east(float(track.lat[index]), float(track.lon[index]), _EAST_OFFSET_M)

        image = Image.fromarray(gradient, "RGB")
        clock = local.strftime("%H:%M")
        _draw_text(image, k, clock)
        exif = _exif(local.strftime(_EXIF_TIME_FORMAT), offset_str, lat, lon)
        path = out_dir / f"photo_{k}.jpg"
        image.save(path, format="JPEG", quality=92, exif=exif.tobytes())
        paths.append(path)

        share = 100.0 * float(metrics.dist_m[index]) / total_m if total_m > 0 else 0.0
        _logger.debug("photo %d at index %d", k, index)
        print(f"{path.name}  {clock}  {share:.0f} %")
    return paths


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Exit codes: 0 ok, 1 input rejected by the generator, 2 bad arguments."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("gpx", type=Path, help="GPX track with timestamps")
    parser.add_argument("out_dir", type=Path, help="output folder (created if missing)")
    parser.add_argument("--count", type=int, default=3, help="number of photos (default 3)")
    args = parser.parse_args(argv)
    if args.count < 1:
        parser.error(f"--count must be at least 1, got {args.count}")
    try:
        make_demo_photos(args.gpx, args.out_dir, args.count)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    raise SystemExit(main())
