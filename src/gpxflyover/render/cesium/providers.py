"""Provider rules for the Cesium renderer (WP-06): coverage, tokens and the init config for window.gpxfly.init.

Contract: docs/plan/03-cesium-js-api.md §3 and §5. Tokens are read here and sent to the page only through
`init`; they are never logged or written to files.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from dotenv import dotenv_values

from gpxflyover.config import LightingConfig, RendererConfig, TrackStyleConfig

# (south, west, north, east) in degrees WGS84, the same order as gpxflyover.geo.bbox
SWISS_BBOX: tuple[float, float, float, float] = (45.80, 5.90, 47.85, 10.55)
QUALITY: dict[str, dict[str, Any]] = {
    "draft": {"globeSse": 4.0, "tilesetSse": 32.0, "msaa": 1, "fxaa": True, "tileCacheSize": 500},
    "standard": {"globeSse": 2.0, "tilesetSse": 16.0, "msaa": 4, "fxaa": True, "tileCacheSize": 1000},
    "high": {"globeSse": 1.33, "tilesetSse": 8.0, "msaa": 4, "fxaa": True, "tileCacheSize": 2000},
}
SWISSTOPO_SAMPLE_LEVEL = 18  # G0: layer.json maxzoom; level 17 agrees within 0.1 m
ACCENT: tuple[int, int, int, int] = (255, 107, 53, 255)  # travelled track and marker core
REST: tuple[int, int, int, int] = (255, 255, 255, 120)  # remaining track
MARKER_SIZE_PX = 16  # at 1080 px short side; JS multiplies by scale
REFERENCE_SHORT_SIDE_PX = 1080


class ProviderError(RuntimeError):
    """Raised when a tile provider cannot serve the request (WP-06)."""


def swisstopo_covers(bbox: tuple[float, float, float, float]) -> bool:
    """True if the bbox (min_lat, min_lon, max_lat, max_lon) in degrees lies inside SWISS_BBOX (swisstopo's data)."""
    south, west, north, east = bbox
    s, w, n, e = SWISS_BBOX
    return south >= s and west >= w and north <= n and east <= e


def check_coverage(provider: str, bbox: tuple[float, float, float, float]) -> None:
    """Raise ProviderError if the provider cannot serve the bbox (swisstopo outside SWISS_BBOX).

    bbox is (min_lat, min_lon, max_lat, max_lon) in degrees. Other providers accept any bbox.
    """
    if provider not in ("cesium", "swisstopo", "google3d"):
        raise ValueError(f"unknown render provider {provider!r}")
    if provider == "swisstopo" and not swisstopo_covers(bbox):
        raise ProviderError("track is outside Switzerland; use --provider cesium or google3d")


def _environment(env: Mapping[str, str] | None) -> dict[str, str]:
    """`env` if given; otherwise .env in the working directory overridden by the process environment."""
    if env is not None:
        return dict(env)
    from_file = {key: value for key, value in dotenv_values(".env").items() if value is not None}
    return {**from_file, **os.environ}


def _require(values: Mapping[str, str], name: str) -> str:
    """Return the value of `name` or raise ProviderError (never includes the value itself)."""
    value = (values.get(name) or "").strip()
    if not value:
        raise ProviderError(f"{name} is not set; add it to .env (see .env.example) or the environment")
    return value


def build_init_config(
    renderer: RendererConfig,
    lighting: LightingConfig,
    track_style: TrackStyleConfig,
    width: int,
    height: int,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The JSON object passed to window.gpxfly.init (03-cesium-js-api.md). Tokens from env / .env;
    ProviderError if missing."""
    values = _environment(env)
    provider = renderer.provider
    via_ion = provider == "cesium" or (provider == "google3d" and renderer.google_tiles_via == "ion")
    ion_token = _require(values, "CESIUM_ION_TOKEN") if via_ion else None
    google_key = None
    if provider == "google3d" and renderer.google_tiles_via == "key":
        google_key = _require(values, "GOOGLE_MAPS_API_KEY")
        # optional here: only for bare-ground track heights from Cesium World Terrain (the tiles use the key)
        ion_token = (values.get("CESIUM_ION_TOKEN") or "").strip() or None
    return {
        "provider": provider,
        "ionToken": ion_token,
        "googleKey": google_key,
        "width": width,
        "height": height,
        "scale": min(width, height) / REFERENCE_SHORT_SIDE_PX,
        "quality": dict(QUALITY[renderer.quality]),
        "lighting": {
            "enable": lighting.mode != "off",
            "shadows": lighting.shadows and provider != "google3d",
            "terrainShading": lighting.terrain_shading,
        },
        "terrainSampleLevel": SWISSTOPO_SAMPLE_LEVEL if provider == "swisstopo" else None,
        "style": {
            "trackWidthPx": track_style.width_px,
            "restColor": list(REST),
            "accentColor": list(ACCENT),
            "markerSizePx": MARKER_SIZE_PX,
            "showRemaining": track_style.show_remaining,
        },
        "debug": False,
    }
