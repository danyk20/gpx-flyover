"""enrich/osm_labels.py stub (WP-12). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from gpxflyover.models import PlaceLabel


def build_overpass_query(bbox: tuple[float, float, float, float], kinds: list[str], timeout_s: int = 50) -> str:
    """Overpass QL for named peaks/saddles/places/water inside bbox (min_lat, min_lon, max_lat, max_lon)."""
    raise NotImplementedError("WP-12")


def parse_overpass_json(data: dict[str, Any]) -> list[PlaceLabel]:
    """Convert an Overpass JSON response (nodes, ways/relations with 'center') to PlaceLabels."""
    raise NotImplementedError("WP-12")


def fetch_osm_labels(
    bbox: tuple[float, float, float, float],
    kinds: list[str],
    overpass_url: str,
    cache_dir: Path,
    timeout_s: float = 60.0,
) -> list[PlaceLabel]:
    """Query Overpass (POST) with an on-disk JSON cache keyed by the query; [] plus a warning on network errors."""
    raise NotImplementedError("WP-12")


def select_labels(
    labels: list[PlaceLabel],
    track_lat: np.ndarray,
    track_lon: np.ndarray,
    max_labels: int,
    max_distance_m: float,
    min_separation_m: float = 400.0,
) -> list[PlaceLabel]:
    """Labels near the track, de-duplicated, decluttered, highest priority first, at most max_labels."""
    raise NotImplementedError("WP-12")
