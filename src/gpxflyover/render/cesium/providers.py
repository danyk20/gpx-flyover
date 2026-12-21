"""render/cesium/providers.py stub (WP-06). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from gpxflyover.config import LightingConfig, RendererConfig, TrackStyleConfig

SWISS_BBOX: tuple[float, float, float, float] = (45.80, 5.90, 47.85, 10.55)
QUALITY: dict[str, dict[str, Any]] = {
    "draft": {"globeSse": 4.0, "tilesetSse": 32.0, "msaa": 1, "fxaa": True, "tileCacheSize": 500},
    "standard": {"globeSse": 2.0, "tilesetSse": 16.0, "msaa": 4, "fxaa": True, "tileCacheSize": 1000},
    "high": {"globeSse": 1.33, "tilesetSse": 8.0, "msaa": 4, "fxaa": True, "tileCacheSize": 2000},
}


class ProviderError(RuntimeError):
    """Raised when a tile provider cannot serve the request (WP-06)."""


def check_coverage(provider: str, bbox: tuple[float, float, float, float]) -> None:
    """Raise ProviderError if the provider cannot serve the bbox (swisstopo outside SWISS_BBOX)."""
    raise NotImplementedError("WP-06")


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
    raise NotImplementedError("WP-06")
