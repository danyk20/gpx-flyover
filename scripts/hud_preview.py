"""Render HUD previews for visual review (WP-16).

    uv run --frozen python scripts/hud_preview.py [--gpx PATH]

Uses the demo GPX (reader -> clean -> metrics) when it exists, otherwise a synthetic track. Writes
tests/output/hud_<layout>_<progress>.png for each layout and progress 0.1 / 0.5 / 0.9 (the photo card is shown at 0.5)
over a placeholder sky-to-grass background. Coordinates of the input track are never printed.
"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from gpxflyover.config import (  # noqa: E402
    FORMAT_SIZES,
    HudConfig,
    MetricsConfig,
    PhotosConfig,
    TimelineConfig,
    VideoConfig,
)
from gpxflyover.frames import build_frame_states  # noqa: E402
from gpxflyover.hud.compositor import HudCompositor, build_hud_context  # noqa: E402
from gpxflyover.hud.layouts import LAYOUTS, layout_for  # noqa: E402
from gpxflyover.io.gpx_reader import read_gpx  # noqa: E402
from gpxflyover.models import Metrics, Photo, Track  # noqa: E402
from gpxflyover.processing.clean import clean_track  # noqa: E402
from gpxflyover.processing.metrics import compute_metrics  # noqa: E402
from gpxflyover.timeline import build_timeline  # noqa: E402

_logger = logging.getLogger("hud_preview")
_DEMO_GPX = REPO_ROOT / "demo.gpx"
_OUTPUT = REPO_ROOT / "tests" / "output"
_PROGRESSES = (0.1, 0.5, 0.9)
_PHOTO_PROGRESS = 0.5


def _synthetic_track() -> Track:
    n = 900
    t = np.arange(n, dtype=np.float64)
    angle = np.linspace(0.0, 2.0 * np.pi, n)
    lat = 47.0 + 0.02 * np.sin(angle)
    lon = 8.0 + 0.03 * np.cos(angle)
    ele = 600.0 + 150.0 * np.sin(2.0 * angle) + 40.0 * np.sin(7.0 * angle)
    hr = 130.0 + 35.0 * np.sin(angle / 3.0) ** 2
    return Track(
        t=t,
        lat=lat,
        lon=lon,
        ele=ele,
        segment=np.zeros(n, dtype=np.int32),
        sensors={"hr": hr},
        start_time=datetime(2026, 6, 1, 9, 0, tzinfo=UTC),
        has_time=True,
        name="Synthetic loop",
        activity_type="running",
    )


def _load_track(gpx: Path | None) -> tuple[Track, Metrics]:
    if gpx is not None and gpx.is_file():
        track = clean_track(read_gpx(gpx))
        _logger.info("demo GPX loaded: %d points", len(track))
    else:
        track = _synthetic_track()
        _logger.info("using a synthetic track (%d points)", len(track))
    return track, compute_metrics(track, MetricsConfig())


def _placeholder_photo(path: Path) -> Photo:
    size = 800
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    grad = np.stack([200 - 0.1 * yy, 150 + 0.05 * xx, 90 + 0.05 * yy], axis=-1).clip(0, 255)
    image = Image.fromarray(grad.astype(np.uint8), "RGB")
    ImageDraw.Draw(image).ellipse((size * 0.3, size * 0.3, size * 0.7, size * 0.7), fill=(250, 240, 220))
    image.save(path, quality=92)
    return Photo(
        path=path,
        taken_utc=None,
        lat=None,
        lon=None,
        track_time_s=0.0,
        point_index=0,
        match="time",
        width=size,
        height=size,
    )


def _background(width: int, height: int) -> Image.Image:
    rows = np.linspace(0.0, 1.0, height)[:, None]
    sky = np.array([110, 160, 220], dtype=np.float64)
    grass = np.array([60, 120, 60], dtype=np.float64)
    horizon = 0.55
    mix = np.clip((rows - horizon) / (1.0 - horizon), 0.0, 1.0)
    colour = sky * (1.0 - mix[..., None]) + grass * mix[..., None]
    rgb = np.broadcast_to(colour, (height, width, 3))
    return Image.fromarray(np.ascontiguousarray(rgb).astype(np.uint8), "RGB")


def _enabled(cfg: HudConfig, has_photos: bool) -> set[str]:
    enabled = {"title", "stats"}
    if cfg.show_minimap:
        enabled.add("minimap")
    if cfg.show_elevation:
        enabled.add("elevation")
    if has_photos:
        enabled.add("photo")
    if cfg.debug:
        enabled.add("debug")
    return enabled


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gpx", type=Path, default=_DEMO_GPX, help="GPX file (default: the demo run if present)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    _OUTPUT.mkdir(parents=True, exist_ok=True)
    track, metrics = _load_track(args.gpx)
    photo = _placeholder_photo(_OUTPUT / "hud_preview_photo.jpg")
    photo = replace(photo, track_time_s=float(track.t[-1]) * 0.5, point_index=len(track) // 2)
    photos = [photo]
    hud_cfg = HudConfig()
    video = VideoConfig()
    timeline = build_timeline(track, metrics, video, TimelineConfig(), holds=None)
    base_states = build_frame_states(track, metrics, timeline, photo_display_s=PhotosConfig().display_s)
    last = len(base_states) - 1
    written: list[Path] = []

    for name, layout in LAYOUTS.items():
        width, height = FORMAT_SIZES[name]
        ctx = build_hud_context(track, metrics, photos, hud_cfg, width, height, None)
        compositor = HudCompositor(layout_for(name), ctx, enabled=_enabled(hud_cfg, bool(photos)))
        background = _background(width, height)
        for progress in _PROGRESSES:
            state = base_states[round(progress * last)]
            if progress == _PHOTO_PROGRESS:
                state = replace(state, active_photo=0, photo_alpha=1.0)
            else:
                state = replace(state, active_photo=None, photo_alpha=0.0)
            image = compositor.composite(background, state)
            out = _OUTPUT / f"hud_{layout.name}_{progress:g}.png"
            image.save(out)
            written.append(out)
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
