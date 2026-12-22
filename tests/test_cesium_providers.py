"""Offline tests for the Cesium provider rules and the init config (WP-06). No tokens are read from disk here."""

from __future__ import annotations

import json

import numpy as np
import pytest

from gpxflyover.config import LightingConfig, RendererConfig, TrackStyleConfig
from gpxflyover.render.cesium.providers import (
    QUALITY,
    SWISS_BBOX,
    ProviderError,
    build_init_config,
    check_coverage,
    swisstopo_covers,
)
from gpxflyover.render.cesium.renderer import CesiumRenderer, _redact

ION_ENV = {"CESIUM_ION_TOKEN": "ion-test-token"}
GOOGLE_ENV = {"GOOGLE_MAPS_API_KEY": "google-test-key"}
BOTH_ENV = {**ION_ENV, **GOOGLE_ENV}


def _config(provider: str = "cesium", **renderer_overrides: object) -> RendererConfig:
    return RendererConfig(provider=provider, **renderer_overrides)


def _init(
    provider: str = "cesium",
    env: dict[str, str] | None = None,
    lighting: LightingConfig | None = None,
    style: TrackStyleConfig | None = None,
    width: int = 1920,
    height: int = 1080,
    **renderer_overrides: object,
) -> dict:
    return build_init_config(
        _config(provider, **renderer_overrides),
        lighting or LightingConfig(),
        style or TrackStyleConfig(),
        width,
        height,
        env=BOTH_ENV if env is None else env,
    )


# ---------------------------------------------------------------- coverage
ZURICH_BBOX = (47.36, 8.50, 47.38, 8.56)
PARIS_BBOX = (48.85, 2.33, 48.87, 2.36)


def test_swisstopo_accepts_zurich() -> None:
    check_coverage("swisstopo", ZURICH_BBOX)


def test_swisstopo_rejects_paris() -> None:
    with pytest.raises(ProviderError, match="outside Switzerland"):
        check_coverage("swisstopo", PARIS_BBOX)


def test_swisstopo_rejects_bbox_crossing_the_border() -> None:
    south, west, north, east = SWISS_BBOX
    with pytest.raises(ProviderError):
        check_coverage("swisstopo", (south, west, north + 0.5, east))


def test_swisstopo_covers_only_bboxes_inside_switzerland() -> None:
    south, west, north, east = SWISS_BBOX
    assert swisstopo_covers(ZURICH_BBOX)
    assert not swisstopo_covers(PARIS_BBOX)
    assert not swisstopo_covers((south, west, north + 0.5, east))


def test_ground_heights_reject_an_unknown_source(tmp_path) -> None:
    renderer = CesiumRenderer(_config("google3d"), LightingConfig(), TrackStyleConfig(), 64, 64, tmp_path)
    with pytest.raises(ValueError, match="ground source"):
        renderer.sample_ground_heights(np.array([47.37]), np.array([8.45]), "bing")  # type: ignore[arg-type]


def test_cesium_and_google_accept_everything() -> None:
    check_coverage("cesium", PARIS_BBOX)
    check_coverage("google3d", PARIS_BBOX)


def test_unknown_provider_is_rejected() -> None:
    with pytest.raises(ValueError):
        check_coverage("bing", ZURICH_BBOX)


# ---------------------------------------------------------------- tokens
def test_cesium_requires_ion_token() -> None:
    with pytest.raises(ProviderError, match="CESIUM_ION_TOKEN"):
        _init("cesium", env={})


def test_error_names_variable_but_not_value() -> None:
    with pytest.raises(ProviderError) as info:
        _init("cesium", env={"GOOGLE_MAPS_API_KEY": "secret-looking-value"})
    assert "CESIUM_ION_TOKEN" in str(info.value)
    assert ".env.example" in str(info.value)
    assert "secret-looking-value" not in str(info.value)


def test_blank_token_counts_as_missing() -> None:
    with pytest.raises(ProviderError):
        _init("cesium", env={"CESIUM_ION_TOKEN": "   "})


def test_swisstopo_needs_no_token() -> None:
    cfg = _init("swisstopo", env={})
    assert cfg["ionToken"] is None
    assert cfg["googleKey"] is None


def test_google3d_via_ion_sends_ion_token_and_no_key() -> None:
    cfg = _init("google3d", env=ION_ENV, google_tiles_via="ion")
    assert cfg["ionToken"] == "ion-test-token"
    assert cfg["googleKey"] is None


def test_google3d_via_ion_requires_ion_token() -> None:
    with pytest.raises(ProviderError, match="CESIUM_ION_TOKEN"):
        _init("google3d", env=GOOGLE_ENV, google_tiles_via="ion")


def test_google3d_via_key_sends_key_and_the_optional_ion_token() -> None:
    cfg = _init("google3d", env=BOTH_ENV, google_tiles_via="key")
    assert cfg["googleKey"] == "google-test-key"
    assert cfg["ionToken"] == "ion-test-token"  # only for Cesium World Terrain ground heights


def test_google3d_via_key_works_without_ion_token() -> None:
    cfg = _init("google3d", env=GOOGLE_ENV, google_tiles_via="key")
    assert cfg["googleKey"] == "google-test-key"
    assert cfg["ionToken"] is None


def test_google3d_via_key_requires_google_key() -> None:
    with pytest.raises(ProviderError, match="GOOGLE_MAPS_API_KEY"):
        _init("google3d", env=ION_ENV, google_tiles_via="key")


def test_default_env_is_dotenv_overridden_by_process_environment(tmp_path, monkeypatch) -> None:
    (tmp_path / ".env").write_text("CESIUM_ION_TOKEN=from-file\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CESIUM_ION_TOKEN", raising=False)
    cfg = build_init_config(_config("cesium"), LightingConfig(), TrackStyleConfig(), 640, 360)
    assert cfg["ionToken"] == "from-file"
    monkeypatch.setenv("CESIUM_ION_TOKEN", "from-process")
    cfg = build_init_config(_config("cesium"), LightingConfig(), TrackStyleConfig(), 640, 360)
    assert cfg["ionToken"] == "from-process"


# ---------------------------------------------------------------- init config shape
def test_quality_mapping() -> None:
    for name, values in QUALITY.items():
        cfg = _init("cesium", quality=name)
        assert cfg["quality"] == values
    assert _init("cesium", quality="draft")["quality"]["msaa"] == 1
    assert _init("cesium", quality="high")["quality"]["tileCacheSize"] == 2000


def test_google3d_never_gets_shadows() -> None:
    cfg = _init("google3d", lighting=LightingConfig(shadows=True))
    assert cfg["lighting"]["shadows"] is False


def test_shadows_follow_config_for_terrain_providers() -> None:
    assert _init("cesium", lighting=LightingConfig(shadows=True))["lighting"]["shadows"] is True
    assert _init("swisstopo", lighting=LightingConfig(shadows=False))["lighting"]["shadows"] is False


def test_lighting_enable_and_terrain_shading() -> None:
    off = _init("cesium", lighting=LightingConfig(mode="off"))["lighting"]
    assert off["enable"] is False
    shaded = _init("cesium", lighting=LightingConfig(terrain_shading=True))["lighting"]
    assert shaded["terrainShading"] is True
    assert _init("cesium", lighting=LightingConfig(terrain_shading=False))["lighting"]["terrainShading"] is False


def test_terrain_sample_level_only_for_swisstopo() -> None:
    assert _init("swisstopo")["terrainSampleLevel"] == 18
    assert _init("cesium")["terrainSampleLevel"] is None
    assert _init("google3d")["terrainSampleLevel"] is None


def test_scale_is_short_side_over_1080() -> None:
    assert _init("cesium", width=1920, height=1080)["scale"] == pytest.approx(1.0)
    assert _init("cesium", width=640, height=360)["scale"] == pytest.approx(360 / 1080)
    assert _init("cesium", width=1080, height=1920)["scale"] == pytest.approx(1.0)


def test_style_block() -> None:
    style = TrackStyleConfig(width_px=8.0, show_remaining=False)
    block = _init("cesium", style=style)["style"]
    assert block["trackWidthPx"] == 8.0
    assert block["showRemaining"] is False
    assert block["restColor"] == [255, 255, 255, 120]
    assert block["accentColor"] == [255, 107, 53, 255]


def test_init_config_is_json_serialisable_and_has_contract_keys() -> None:
    cfg = _init("google3d", env=ION_ENV, google_tiles_via="ion")
    dumped = json.loads(json.dumps(cfg))
    assert set(dumped) == {
        "provider",
        "ionToken",
        "googleKey",
        "width",
        "height",
        "scale",
        "quality",
        "lighting",
        "terrainSampleLevel",
        "style",
        "debug",
    }
    assert dumped["width"] == 1920 and dumped["height"] == 1080
    assert dumped["debug"] is False


# ---------------------------------------------------------------- redaction
def test_redact_hides_key_and_keeps_other_parameters() -> None:
    assert _redact("https://x/y?key=AIzaABC&v=1") == "https://x/y?key=***&v=1"


def test_redact_covers_access_token_and_token() -> None:
    text = "GET https://a/b?access_token=abc123&x=1 and https://c/d?token=xyz"
    redacted = _redact(text)
    assert "abc123" not in redacted and "xyz" not in redacted
    assert "access_token=***&x=1" in redacted
    assert "token=***" in redacted


def test_redact_leaves_unrelated_words_alone() -> None:
    assert _redact("monkey=banana tokenizer=1") == "monkey=banana tokenizer=1"
