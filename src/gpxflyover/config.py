"""Configuration schema (pydantic v2). Contract file: only the orchestrator edits it."""

from __future__ import annotations

import sys
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

FORMAT_SIZES: dict[str, tuple[int, int]] = {
    "landscape": (1920, 1080),
    "vertical": (1080, 1920),
    "square": (1080, 1080),
}


def _even(value: float) -> int:
    """Nearest even integer >= 2 (H.264 with yuv420p needs even frame sizes)."""
    return max(2, int(round(value / 2.0)) * 2)


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


def _default_browser_args() -> list[str]:
    """GPU flags measured at gate G0 (Apple M2: ANGLE on Metal, about 180 ms per frame)."""
    if sys.platform == "darwin":
        return ["--use-angle=metal", "--ignore-gpu-blocklist"]
    return ["--ignore-gpu-blocklist"]


# Before HEVC, VP9 and AV1, video.codec named the ffmpeg encoder and video.crf always had a value.
_LEGACY_CODECS = ("libx264", "h264_videotoolbox")
_LEGACY_DEFAULT_CRF = 18


class VideoConfig(_Base):
    format: Literal["landscape", "vertical", "square"] = "landscape"
    width: int | None = None  # px; None -> FORMAT_SIZES[format]
    height: int | None = None
    scale: float = Field(1.0, gt=0.0, le=1.0)  # downscale for draft renders
    fps: int = Field(30, ge=1, le=120)
    duration_s: float = Field(60.0, gt=1.0)  # total video length
    # Encoding settings change no frame (workdir.VIDEO_IGNORED): `compose` re-encodes a run with new ones.
    codec: Literal["h264", "hevc", "vp9", "av1"] = "h264"  # hevc, vp9, av1: smaller files, fewer players
    encoder: Literal["auto", "hardware", "software"] = "auto"  # auto: hardware (VideoToolbox) when it works
    bitrate_mbps: float | None = Field(None, gt=0.0, le=1000.0)  # average bitrate; None -> constant quality
    crf: int | None = Field(None, ge=0, le=63)  # software encoders' constant quality; None -> tuned default
    vt_quality: int | None = Field(None, ge=1, le=100)  # VideoToolbox constant quality; None -> tuned default
    x264_preset: str = "slow"  # libx264 only
    frame_ext: Literal["jpg", "png"] = "jpg"
    jpeg_quality: int = Field(92, ge=50, le=100)

    @model_validator(mode="before")
    @classmethod
    def _legacy_codec_names(cls, data: Any) -> Any:
        """Map the settings of older configs and run manifests, which name the encoder as the codec.

        libx264 at the old default CRF of 18 was the old default, so it becomes today's default; libx264 at another
        CRF stays a software encode at that CRF. h264_videotoolbox stays a hardware encode: crf never applied to it.
        """
        if not (isinstance(data, dict) and data.get("codec") in _LEGACY_CODECS):
            return data
        legacy = data["codec"]
        data = {**data, "codec": "h264"}
        if legacy == "h264_videotoolbox":
            data.setdefault("encoder", "hardware")
            data["crf"] = None
        elif data.get("crf", _LEGACY_DEFAULT_CRF) == _LEGACY_DEFAULT_CRF:
            data["crf"] = None
        else:
            data.setdefault("encoder", "software")
        return data

    def size(self) -> tuple[int, int]:
        """Output (width, height) in px after `scale`; both even."""
        base_w, base_h = FORMAT_SIZES[self.format]
        return _even((self.width or base_w) * self.scale), _even((self.height or base_h) * self.scale)


class RendererConfig(_Base):
    backend: Literal["cesium", "fake"] = "cesium"
    provider: Literal["cesium", "swisstopo", "google3d"] = "cesium"
    cesium_version: str = "1.148.1"  # loads from the CesiumJS CDN (confirmed at G0)
    headless: bool = True
    # "chromium" = Chromium's new headless mode with GPU (G0: Apple M2 via Metal, ~180 ms/frame);
    # "chrome" = the installed Google Chrome (works, ~20 % slower);
    # "default" = Playwright's headless shell: software WebGL (SwiftShader, ~15x slower), debugging only.
    browser_channel: Literal["default", "chromium", "chrome"] = "chromium"
    browser_args: list[str] = Field(default_factory=_default_browser_args)
    # google3d tiles: "ion" = through Cesium ion (CESIUM_ION_TOKEN, verified at G0);
    # "key" = directly from Google with GOOGLE_MAPS_API_KEY (Map Tiles API enabled, billing on).
    google_tiles_via: Literal["ion", "key"] = "ion"
    quality: Literal["draft", "standard", "high"] = "standard"
    tile_timeout_s: float = Field(30.0, gt=0.0)
    stable_iterations: int = Field(3, ge=1)
    track_offset_m: float = Field(3.0, ge=0.0)  # track line height above the ground (google3d: the bare ground)
    persistent_cache: bool = True  # browser HTTP cache across runs; forced off for google3d


class CameraConfig(_Base):
    mode: Literal["auto", "chase", "side", "front", "orbit", "overview"] = "auto"
    range_m: float | None = None  # slant distance; None -> automatic from track extent
    pitch_deg: float = Field(-35.0, ge=-89.0, le=-5.0)
    fov_deg: float = Field(60.0, ge=20.0, le=100.0)
    position_smoothing_s: float = Field(0.6, ge=0.0)  # video seconds (gaussian sigma)
    heading_smoothing_s: float = Field(1.5, ge=0.0)
    min_clearance_m: float = Field(60.0, ge=0.0)
    avoid_occlusion: bool = True
    shot_min_s: float = Field(5.0, gt=0.0)
    shot_max_s: float = Field(10.0, gt=0.0)
    transition_s: float = Field(2.0, ge=0.0)
    orbit_deg_per_s: float = 12.0
    seed: int = 7


class TimelineConfig(_Base):
    pacing: Literal["time", "distance"] = "time"
    compress_pauses: bool = True
    pause_factor: float = Field(0.02, gt=0.0, le=1.0)  # paused time is kept at this fraction


class MetricsConfig(_Base):
    speed_window_s: float = 15.0
    elevation_window_s: float = 21.0
    gain_threshold_m: float = 3.0
    grade_window_m: float = 40.0
    moving_speed_kmh: float = 1.0
    min_pause_s: float = 20.0  # slower than moving_speed for at least this long = pause


class LightingConfig(_Base):
    mode: Literal["real", "fixed", "off"] = "real"
    fixed_local_time: str = "11:00"  # HH:MM local time, used when mode == "fixed"
    shadows: bool = True  # terrain casts light shadows from the sun at the frame's time (mountain shadows at a low sun)
    # False: soft relief shading by sun angle; flat sunlit ground keeps its photographed light, slopes facing away
    # from the sun darken (G3: 79 % of the unlit brightness at a 12 deg December sun, with cast shadows).
    # True: Cesium's full Lambert shading; much darker at a low sun (G3: 40 % of the unlit brightness).
    terrain_shading: bool = False
    timezone: str = "auto"  # IANA name, or "auto" = from the track position


class TrackStyleConfig(_Base):
    color_by: Literal["solid", "speed", "hr", "grade", "elevation"] = "speed"
    width_px: float = Field(6.0, gt=0.0)  # at 1080 px short side
    show_remaining: bool = True
    # "ground": the line and the marker follow the ground (google3d: under tree crowns and roofs).
    # "gps": they follow the GPX altitude, lined up with the ground at the start and the end (paragliding etc.).
    altitude: Literal["ground", "gps"] = "ground"


class LabelsConfig(_Base):
    enabled: bool = True
    kinds: list[str] = Field(default_factory=lambda: ["peak", "city", "town", "village", "water"])
    max_labels: int = Field(20, ge=0)
    max_distance_m: float = 2500.0  # from the nearest track point
    overpass_url: str = "https://overpass-api.de/api/interpreter"


class PhotosConfig(_Base):
    folder: Path | None = None
    max_distance_m: float = 150.0  # GPS match radius
    time_offset_s: float = 0.0  # added to the photo time (camera clock correction)
    hold_s: float = Field(2.0, ge=0.0)  # video seconds the movement pauses per photo
    display_s: float = Field(3.5, gt=0.0)  # video seconds the card is visible
    max_photos: int = Field(15, ge=0)
    min_gap_s: float = Field(6.0, ge=0.0)  # minimum video seconds between two photo cards


class HudConfig(_Base):
    enabled: bool = True
    units: Literal["metric", "imperial"] = "metric"
    speed_mode: Literal["auto", "pace", "speed"] = "auto"
    stats: list[str] = Field(
        default_factory=lambda: ["pace", "hr", "altitude", "distance", "elapsed", "gain", "grade", "cadence"]
    )
    hr_max: float | None = None  # None -> max(190, observed max)
    title: str | None = None  # None -> GPX track name
    subtitle: str | None = None  # None -> "<date> · <start time>"
    font_regular: Path | None = None
    font_bold: Path | None = None
    show_minimap: bool = True
    show_elevation: bool = True
    debug: bool = False  # draws frame index, video/track time and phase


class AppConfig(_Base):
    video: VideoConfig = Field(default_factory=VideoConfig)
    renderer: RendererConfig = Field(default_factory=RendererConfig)
    camera: CameraConfig = Field(default_factory=CameraConfig)
    timeline: TimelineConfig = Field(default_factory=TimelineConfig)
    metrics: MetricsConfig = Field(default_factory=MetricsConfig)
    lighting: LightingConfig = Field(default_factory=LightingConfig)
    track_style: TrackStyleConfig = Field(default_factory=TrackStyleConfig)
    labels: LabelsConfig = Field(default_factory=LabelsConfig)
    photos: PhotosConfig = Field(default_factory=PhotosConfig)
    hud: HudConfig = Field(default_factory=HudConfig)
    work_dir: Path = Path(".gpxflyover")


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Return a new dict with `override` merged into `base` (nested dicts merge, other values replace)."""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def available_presets() -> list[str]:
    """Names of the YAML presets shipped in gpxflyover/presets/."""
    files = resources.files("gpxflyover.presets").iterdir()
    return sorted(f.name[: -len(".yaml")] for f in files if f.name.endswith(".yaml"))


def load_preset(name: str) -> dict[str, Any]:
    """Load gpxflyover/presets/<name>.yaml. Raises KeyError for an unknown preset."""
    if name not in available_presets():
        raise KeyError(f"unknown preset {name!r}; available: {', '.join(available_presets())}")
    text = resources.files("gpxflyover.presets").joinpath(f"{name}.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(text) or {}


def load_config(
    path: Path | None = None,
    *,
    presets: list[str] | None = None,
    overrides: dict[str, Any] | None = None,
) -> AppConfig:
    """Defaults <- presets (in order) <- YAML file <- overrides; later sources win."""
    data: dict[str, Any] = {}
    for name in presets or []:
        data = deep_merge(data, load_preset(name))
    if path is not None:
        loaded = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"config file {path} must contain a mapping at the top level")
        data = deep_merge(data, loaded)
    if overrides:
        data = deep_merge(data, overrides)
    return AppConfig.model_validate(data)
