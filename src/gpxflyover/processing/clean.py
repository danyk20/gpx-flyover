"""processing/clean.py stub (WP-07). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from gpxflyover.models import RawTrack, Track

ASSUMED_SPEED_MPS: dict[str, float] = {"running": 3.0, "walking": 1.3, "hiking": 1.1, "cycling": 6.0, "default": 1.5}
MAX_SPEED_MPS: dict[str, float] = {"running": 12.0, "walking": 4.0, "hiking": 4.0, "cycling": 30.0, "default": 60.0}


def activity_key(activity_type: str | None) -> str:
    """Map a GPX <type> ("trail_running", "road_biking", "Hiking", None …) to a key of the tables above."""
    raise NotImplementedError("WP-07")


def clean_track(raw: RawTrack, max_points: int = 20_000) -> Track:
    """Validate, sort, de-duplicate, drop outliers, fill elevation gaps, decimate; see WP-07."""
    raise NotImplementedError("WP-07")
