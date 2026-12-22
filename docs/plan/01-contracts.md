# 01 — Shared contracts (frozen after WP-00)

WP-00 copies the four files below **verbatim** into `src/gpxflyover/`. Afterwards only the orchestrator may change
them; implementer agents treat them as read-only. Units and conventions: see 00-agent-protocol.md.

---

## `src/gpxflyover/models.py`

```python
"""Shared data contracts. Owned by the orchestrator; implementer agents must not edit this file."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path

import numpy as np

SENSOR_KEYS: tuple[str, ...] = ("hr", "cad", "power", "temp")  # bpm, rpm (raw file units), W, °C


# ---------------------------------------------------------------- input
@dataclass(frozen=True, slots=True)
class RawPoint:
    lat: float  # deg WGS84
    lon: float  # deg WGS84
    ele: float | None  # m above mean sea level, as stored in the GPX
    time: datetime | None  # tz-aware UTC
    segment: int = 0  # running index of <trkseg> across the whole file
    sensors: dict[str, float] = field(default_factory=dict)  # keys from SENSOR_KEYS


@dataclass(slots=True)
class RawTrack:
    points: list[RawPoint]
    name: str | None = None
    activity_type: str | None = None  # lower-case GPX <trk><type>, e.g. "running"
    creator: str | None = None
    source: Path | None = None


# ---------------------------------------------------------------- cleaned track and metrics
@dataclass(slots=True)
class Track:
    """Cleaned columnar track. Every array has shape (N,), N >= 2."""

    t: np.ndarray  # float64 s since start; strictly increasing; t[0] == 0
    lat: np.ndarray  # float64 deg
    lon: np.ndarray  # float64 deg
    ele: np.ndarray  # float64 m MSL; NaN where unknown
    segment: np.ndarray  # int32
    sensors: dict[str, np.ndarray]  # only keys present in the file; float64 with NaN gaps
    start_time: datetime | None  # tz-aware UTC; None if the GPX had no timestamps
    has_time: bool  # False -> t is synthetic (derived from distance)
    name: str | None = None
    activity_type: str | None = None

    def __len__(self) -> int:
        return int(self.t.shape[0])


@dataclass(slots=True)
class TrackSummary:
    distance_m: float
    elapsed_s: float
    moving_s: float
    gain_m: float
    loss_m: float
    ele_min_m: float  # NaN if no elevation
    ele_max_m: float  # NaN if no elevation
    speed_avg_mps: float  # distance / moving time
    speed_max_mps: float  # max of the smoothed speed
    hr_avg: float | None = None
    hr_max: float | None = None
    cad_avg: float | None = None  # raw file units (not multiplied)


@dataclass(slots=True)
class Metrics:
    """Per-point derived arrays aligned with Track (same N)."""

    dist_m: np.ndarray  # cumulative 2D distance; dist_m[0] == 0; non-decreasing
    speed_mps: np.ndarray  # smoothed, >= 0
    ele_m: np.ndarray  # smoothed elevation, m MSL (NaN if unknown)
    gain_m: np.ndarray  # cumulative ascent; non-decreasing
    loss_m: np.ndarray  # cumulative descent as positive numbers; non-decreasing
    grade_pct: np.ndarray  # smoothed gradient, %
    vspeed_m_per_h: np.ndarray  # vertical speed, m/h
    heading_deg: np.ndarray  # direction of travel [0, 360), 0 = north, clockwise
    moving: np.ndarray  # bool
    moving_time_s: np.ndarray  # cumulative moving time, s
    summary: TrackSummary


# ---------------------------------------------------------------- enrichment
@dataclass(frozen=True, slots=True)
class PlaceLabel:
    name: str
    kind: str  # "peak" | "saddle" | "city" | "town" | "village" | "hamlet" | "water"
    lat: float
    lon: float
    ele_m: float | None  # OSM "ele" tag if present
    priority: float  # higher = more important


@dataclass(slots=True)
class Photo:
    path: Path
    taken_utc: datetime | None
    lat: float | None  # EXIF GPS if present
    lon: float | None
    track_time_s: float  # where on the track the photo belongs
    point_index: int  # nearest track point
    match: str  # "gps" | "time"
    width: int  # px, after EXIF orientation
    height: int


# ---------------------------------------------------------------- timeline and per-frame state
class Phase(str, Enum):
    MAIN = "main"
    HOLD = "hold"  # movement paused (photo shown)


@dataclass(frozen=True, slots=True)
class Hold:
    track_time_s: float  # track time at which the movement pauses
    duration_s: float  # video seconds
    reason: str  # e.g. "photo:3"


@dataclass(slots=True)
class Timeline:
    fps: int
    n_frames: int
    video_time_s: np.ndarray  # (F,) = arange(F) / fps
    track_time_s: np.ndarray  # (F,) non-decreasing; first == 0; last == track end
    phase: list[Phase]  # len F
    holds: list[Hold]  # sorted by track_time_s
    hold_start_s: np.ndarray  # (len(holds),) video time at which each hold starts


@dataclass(slots=True)
class FrameState:
    index: int
    video_time_s: float
    phase: Phase
    track_time_s: float
    utc: datetime | None
    progress: float  # 0..1 of total distance
    point_index: int  # last track index with t <= track_time_s
    lat: float
    lon: float
    ele_m: float  # smoothed m MSL (NaN if unknown)
    dist_m: float
    speed_mps: float
    grade_pct: float
    vspeed_m_per_h: float
    heading_deg: float
    gain_m: float
    loss_m: float
    moving_time_s: float
    sensors: dict[str, float] = field(default_factory=dict)  # NaN if unknown at this time
    active_photo: int | None = None  # index into the photos list
    photo_alpha: float = 0.0  # 0..1 card opacity


# ---------------------------------------------------------------- camera
class ShotType(str, Enum):
    CHASE = "chase"
    SIDE = "side"
    FRONT = "front"
    ORBIT = "orbit"
    OVERVIEW = "overview"


@dataclass(frozen=True, slots=True)
class Shot:
    type: ShotType
    start_frame: int  # inclusive
    end_frame: int  # exclusive
    params: dict[str, float] = field(default_factory=dict)  # per-shot overrides, e.g. {"side": -1.0}


@dataclass(frozen=True, slots=True)
class RigParams:
    """Camera described relative to the point it looks at."""

    target_lat: float
    target_lon: float
    target_h: float  # m, renderer height frame
    heading_deg: float  # direction the camera looks; 0 = north, clockwise
    pitch_deg: float  # < 0 looks down
    range_m: float  # slant distance camera -> target


@dataclass(frozen=True, slots=True)
class CameraPose:
    lat: float
    lon: float
    height_m: float  # renderer height frame
    heading_deg: float  # [0, 360)
    pitch_deg: float  # (-90, 0]
    roll_deg: float = 0.0
    fov_deg: float = 60.0  # across the larger image dimension (Cesium semantics)
    shot: str = "chase"


# ---------------------------------------------------------------- renderer I/O
@dataclass(slots=True)
class SceneSpec:
    lat: np.ndarray  # track vertices, identical to the Track points
    lon: np.ndarray
    height_m: np.ndarray  # sampled surface + track offset (renderer frame)
    segment: np.ndarray
    colors_rgba: np.ndarray | None = None  # (N, 4) uint8 per-vertex colours of the travelled line; None = accent
    labels: list[PlaceLabel] = field(default_factory=list)
    label_heights_m: np.ndarray | None = None  # renderer frame, same order as labels
    photos: list[Photo] = field(default_factory=list)
    photo_heights_m: np.ndarray | None = None  # renderer frame, same order as photos
    start_utc: datetime | None = None


@dataclass(slots=True)
class FrameRenderSpec:
    index: int
    pose: CameraPose
    point_index: int  # vertices [0..point_index] are fully travelled
    marker_lat: float
    marker_lon: float
    marker_height_m: float
    utc: datetime | None  # drives the sun position; None -> renderer default
    visible_photos: list[int] = field(default_factory=list)  # pins drawn enlarged (active photo); all pins always shown


@dataclass(slots=True)
class RenderStats:
    index: int
    wall_ms: float
    iterations: int
    tiles_loaded: bool  # False -> wait loop timed out (frame may be blurry)
    camera_moved: bool = False  # True -> something moved the camera off its pose before the screenshot

    @property
    def complete(self) -> bool: ...  # tiles_loaded and not camera_moved; incomplete frames are repaired
```

---

## `src/gpxflyover/config.py`

```python
"""Configuration schema (pydantic v2). Contract file: only the orchestrator edits it."""

from __future__ import annotations

import sys
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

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

    # A "before" validator maps the older codec values, so old YAML configs and run manifests keep loading:
    # libx264 at crf 18 (the old defaults) -> h264 with today's defaults; libx264 at another crf -> h264 + software
    # at that crf; h264_videotoolbox -> h264 + hardware, crf dropped (it never applied there).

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
```

Presets (`src/gpxflyover/presets/`, plus an empty `__init__.py` so `importlib.resources` finds the folder):

| File | Content |
|---|---|
| `landscape.yaml` | `video: {format: landscape}` |
| `vertical.yaml` | `video: {format: vertical}` |
| `square.yaml` | `video: {format: square}` |
| `draft.yaml` | `video: {scale: 0.3333, fps: 10}` · `renderer: {quality: draft}` · `lighting: {shadows: false}` |

---

## `src/gpxflyover/render/base.py`

```python
"""Renderer contract. Owned by the orchestrator."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Literal, Protocol

import numpy as np

from gpxflyover.models import FrameRenderSpec, RenderStats, SceneSpec


class HeightSampler(Protocol):
    def __call__(self, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
        """Surface heights in m (renderer height frame) for 1-D lat/lon arrays in degrees.
        Same shape as the input; never NaN (failed samples are filled from neighbours)."""
        ...


GroundSource = Literal["swisstopo", "world"]  # bare-ground models of Renderer.sample_ground_heights


class Renderer(ABC):
    """Lifecycle: open() -> sample_heights()* -> load_scene() -> render_frame()* -> close()."""

    width: int
    height: int

    def __enter__(self) -> Renderer:
        self.open()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @abstractmethod
    def open(self) -> None:
        """Start the engine (browser, page, viewer). Idempotent."""

    @abstractmethod
    def close(self) -> None:
        """Release all resources. Safe to call twice."""

    @abstractmethod
    def sample_heights(self, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
        """See HeightSampler. Batches internally; may be called before load_scene()."""

    def sample_ground_heights(self, lat: np.ndarray, lon: np.ndarray, source: GroundSource) -> np.ndarray | None:
        """Heights (m) of a bare-ground terrain model, for a surface that holds tree crowns and roofs (google3d).

        source "swisstopo": swissALTI3D (Switzerland, about mean sea level); "world": Cesium World Terrain
        (ellipsoidal). In the model's own vertical frame, so the caller lines them up with sample_heights. None when
        the renderer cannot sample the model, as this default answers: a terrain renderer's surface is bare ground.
        """
        return None

    @abstractmethod
    def load_scene(self, scene: SceneSpec) -> None:
        """Upload the track, labels and photo pins. Called once, after open()."""

    @abstractmethod
    def render_frame(self, spec: FrameRenderSpec, out_path: Path) -> RenderStats:
        """Render one frame and write it atomically (tmp file + rename) to out_path (.jpg or .png)."""

    def attribution(self) -> list[str]:
        """Credit strings of the data sources currently shown (for logs and README)."""
        return []
```

---

## `src/gpxflyover/hud/base.py`

```python
"""HUD widget contract. Owned by the orchestrator."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import tzinfo
from pathlib import Path
from typing import Any

from PIL import Image

from gpxflyover.models import FrameState, Metrics, Photo, Track

RGBA = tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class Box:
    """Pixel rectangle in the output image."""

    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True, slots=True)
class Theme:
    font_regular: Path | None
    font_bold: Path | None
    scale: float = 1.0  # min(width, height) / 1080
    text: RGBA = (255, 255, 255, 255)
    muted: RGBA = (255, 255, 255, 170)
    panel: RGBA = (12, 16, 22, 150)
    accent: RGBA = (255, 107, 53, 255)
    track_rest: RGBA = (255, 255, 255, 120)
    shadow: RGBA = (0, 0, 0, 110)
    corner_radius: int = 16  # px at scale 1.0
    padding: int = 18  # px at scale 1.0

    def px(self, value: float) -> int:
        """Scale a size given for a 1080 px short side to this video."""
        return max(1, round(value * self.scale))


@dataclass(slots=True)
class HudContext:
    width: int
    height: int
    track: Track
    metrics: Metrics
    theme: Theme
    units: str  # "metric" | "imperial"
    speed_mode: str  # resolved: "pace" | "speed"
    cadence_multiplier: float  # 2.0 for running/walking/hiking, else 1.0
    hr_max: float | None
    title: str | None
    subtitle: str | None
    tz: tzinfo | None
    photos: list[Photo] = field(default_factory=list)
    stats: list[str] = field(default_factory=list)  # metric keys to show, in order


class Widget(ABC):
    """A HUD element confined to `box`. prepare() is called once, draw() once per frame."""

    name: str = "widget"

    def __init__(self, box: Box, options: dict[str, Any] | None = None) -> None:
        self.box = box
        self.options = dict(options or {})

    @abstractmethod
    def prepare(self, ctx: HudContext) -> None:
        """Pre-render static parts (panel background, labels, base curves) and keep ctx."""

    @abstractmethod
    def draw(self, canvas: Image.Image, state: FrameState) -> None:
        """Draw onto `canvas` (RGBA, full video size) inside self.box. Typical cost < 5 ms."""
```
