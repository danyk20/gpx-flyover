# 02 — Module API (single source of truth for public signatures)

WP-00 turns every block below into a stub module: imports, constants and dataclasses written out in full, every
function/method body `raise NotImplementedError("WP-xx")` (the owning WP). Implementers fill bodies and keep
signatures. `scripts/snapshot_contracts.py` records them in `tests/contract_snapshot.json`. Docstrings here are the
minimum; WP specs add algorithms. Every module starts with `from __future__ import annotations`.

Common imports used below: `numpy as np`, `numpy.typing.ArrayLike`, `pathlib.Path`, `datetime`, `typing`,
`PIL.Image`, and the contract types from `gpxflyover.models`, `gpxflyover.config`, `gpxflyover.render.base`,
`gpxflyover.hud.base`.

---

## `geo.py` — WP-03
```python
EARTH_RADIUS_M = 6_371_008.8
WGS84_A = 6_378_137.0
WGS84_F = 1 / 298.257223563

def haversine_m(lat1: ArrayLike, lon1: ArrayLike, lat2: ArrayLike, lon2: ArrayLike) -> np.ndarray:
    """Great-circle distance in m (sphere of EARTH_RADIUS_M); broadcasts."""
def cumulative_distance_m(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Cumulative distance along the polyline in m; result[0] == 0; shape (N,)."""
def initial_bearing_deg(lat1: ArrayLike, lon1: ArrayLike, lat2: ArrayLike, lon2: ArrayLike) -> np.ndarray:
    """Initial bearing 1 -> 2 in deg, [0, 360), 0 = north, clockwise."""
def destination_point(lat: ArrayLike, lon: ArrayLike, bearing_deg: ArrayLike, distance_m: ArrayLike) -> tuple[np.ndarray, np.ndarray]:
    """(lat, lon) reached after distance_m along bearing_deg (spherical)."""
def geodetic_to_ecef(lat: ArrayLike, lon: ArrayLike, h: ArrayLike) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """WGS84 (deg, deg, m ellipsoidal) -> ECEF (m)."""
def ecef_to_geodetic(x: ArrayLike, y: ArrayLike, z: ArrayLike) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """ECEF (m) -> WGS84 (deg, deg, m); < 1 mm error near the surface."""
def geodetic_to_enu(lat: ArrayLike, lon: ArrayLike, h: ArrayLike, lat0: float, lon0: float, h0: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Local east, north, up (m) relative to the origin (lat0, lon0, h0)."""
def enu_to_geodetic(e: ArrayLike, n: ArrayLike, u: ArrayLike, lat0: float, lon0: float, h0: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Inverse of geodetic_to_enu."""
def local_xy_m(lat: ArrayLike, lon: ArrayLike, lat0: float, lon0: float) -> tuple[np.ndarray, np.ndarray]:
    """Fast equirectangular x (east) / y (north) in m around (lat0, lon0); fine below ~50 km."""
def bbox(lat: np.ndarray, lon: np.ndarray, margin_m: float = 0.0) -> tuple[float, float, float, float]:
    """(min_lat, min_lon, max_lat, max_lon), grown by margin_m on every side."""
def wrap_deg(angle: ArrayLike) -> np.ndarray:
    """Wrap to [0, 360)."""
def angle_diff_deg(a: ArrayLike, b: ArrayLike) -> np.ndarray:
    """Signed smallest difference b - a in (-180, 180]."""
def unwrap_deg(angles: np.ndarray) -> np.ndarray:
    """Remove 360° jumps from a sequence (np.unwrap in degrees)."""
```

## `smoothing.py` — WP-03
```python
def gaussian_smooth(x: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian filter (sigma in samples, mode "nearest"); sigma <= 0 -> copy; NaNs filled before, restored after."""
def gaussian_smooth_angles_deg(angles: np.ndarray, sigma: float) -> np.ndarray:
    """unwrap -> gaussian_smooth -> wrap to [0, 360)."""
def savgol(x: np.ndarray, window: int, polyorder: int = 2, deriv: int = 0, delta: float = 1.0) -> np.ndarray:
    """Savitzky-Golay with a forgiving window (odd, <= len, >= polyorder + 2); tiny inputs fall back to np.gradient / copy."""
def resample_uniform(t: np.ndarray, values: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray]:
    """Linear resampling onto arange(t[0], t[-1] + step / 2, step); returns (t_uniform, values_uniform)."""
def fill_nan_linear(x: np.ndarray) -> np.ndarray:
    """Linear fill of NaN gaps; edges take the nearest valid value; all-NaN stays all-NaN."""
def hysteresis_gain_loss(ele: np.ndarray, threshold_m: float) -> tuple[np.ndarray, np.ndarray]:
    """Cumulative ascent and descent (>= 0, non-decreasing, shape (N,)) with a dead band of threshold_m."""
def rolling_max(x: np.ndarray, window: int) -> np.ndarray:
    """Centred moving maximum over `window` samples (mode "nearest")."""
def smoothstep(x: ArrayLike) -> np.ndarray:
    """Clip to [0, 1], then 3x² - 2x³."""
```

## `io/gpx_reader.py` — WP-02
```python
SENSOR_ALIASES: dict[str, str] = {
    "hr": "hr", "heartrate": "hr", "heart_rate": "hr",
    "cad": "cad", "cadence": "cad", "runcadence": "cad",
    "power": "power", "watts": "power", "powerinwatts": "power",
    "atemp": "temp", "temp": "temp", "temperature": "temp",
}

def read_gpx(path: Path) -> RawTrack:
    """Parse GPX 1.0/1.1 (tracks; routes as fallback) into a RawTrack. FileNotFoundError / ValueError on bad input."""
```

## `processing/clean.py` — WP-07
```python
ASSUMED_SPEED_MPS: dict[str, float] = {"running": 3.0, "walking": 1.3, "hiking": 1.1, "cycling": 6.0, "default": 1.5}
MAX_SPEED_MPS: dict[str, float] = {"running": 12.0, "walking": 4.0, "hiking": 4.0, "cycling": 30.0, "default": 60.0}

def activity_key(activity_type: str | None) -> str:
    """Map a GPX <type> ("trail_running", "road_biking", "Hiking", None …) to a key of the tables above."""
def clean_track(raw: RawTrack, max_points: int = 20_000, flight: bool = False) -> Track:
    """Validate, sort, de-duplicate, drop outliers, fill elevation gaps, decimate; see WP-07.
    Elevation changes faster than 10 m/s are sensor errors; 60 m/s with flight (track_style.altitude "gps")."""
```

## `processing/metrics.py` — WP-07
```python
def detect_moving(t: np.ndarray, speed_mps: np.ndarray, moving_speed_kmh: float, min_pause_s: float) -> np.ndarray:
    """Bool per point: False inside stretches slower than moving_speed_kmh lasting >= min_pause_s."""
def compute_metrics(track: Track, cfg: MetricsConfig) -> Metrics:
    """Distance, speed, smoothed elevation, gain/loss, grade, vertical speed, heading, moving flags, summary."""
```

## `timeline.py` — WP-08
```python
def effective_axis(track: Track, metrics: Metrics, cfg: TimelineConfig) -> np.ndarray:
    """Strictly increasing progress axis u per point: time with pauses compressed (pacing="time") or distance."""
def build_timeline(track: Track, metrics: Metrics, video: VideoConfig, cfg: TimelineConfig,
                   holds: list[Hold] | None = None) -> Timeline:
    """Map every video frame to a track time; holds freeze the track time for their duration."""
```

## `frames.py` — WP-08
```python
def interpolate_at(t: np.ndarray, values: np.ndarray, tq: np.ndarray, max_gap_s: float = 10.0) -> np.ndarray:
    """np.interp that respects NaN: a NaN neighbour is replaced by the nearest valid sample within max_gap_s, else NaN."""
def build_frame_states(track: Track, metrics: Metrics, timeline: Timeline,
                       photo_display_s: float = 3.5, fade_s: float = 0.3) -> list[FrameState]:
    """One FrameState per video frame (telemetry interpolated at the frame's track time, photo card state)."""
```

## `camera/rig.py` — WP-09
```python
def camera_position(rig: RigParams) -> tuple[float, float, float]:
    """(lat, lon, h) of a camera at range_m from the target, looking along heading/pitch."""
def look_angles(cam_lat: float, cam_lon: float, cam_h: float,
                tgt_lat: float, tgt_lon: float, tgt_h: float) -> tuple[float, float]:
    """(heading_deg, pitch_deg) for a camera at cam_* looking exactly at tgt_*."""
def blend_rig(a: RigParams, b: RigParams, w: float) -> RigParams:
    """w=0 -> a, w=1 -> b. Target linear, heading shortest arc, pitch linear, range geometric."""
def fit_range_m(extent_m: float, fov_deg: float, aspect: float, margin: float = 1.15) -> float:
    """Slant range at which a ground extent of extent_m fits the narrower image dimension."""
```

## `camera/shots.py` — WP-09
```python
@dataclass(slots=True)
class ShotContext:
    fps: int
    lat: np.ndarray  # (F,) smoothed target position per frame
    lon: np.ndarray
    target_h: np.ndarray  # (F,) surface height at the target + 2 m (renderer frame)
    heading_deg: np.ndarray  # (F,) smoothed direction of travel
    center_lat: float  # track bbox centre
    center_lon: float
    center_h: float  # median surface height along the track
    extent_m: float  # bbox diagonal of the track
    range_m: float  # chase range (auto or configured)
    aspect: float  # width / height
    cfg: CameraConfig

def auto_range_m(extent_m: float) -> float:
    """clamp(0.18 * extent_m, 250, 3000)."""
def shot_rigs(shot: Shot, ctx: ShotContext, start: int, stop: int) -> list[RigParams]:
    """RigParams for frames start..stop-1 (may lie outside the shot's own range, for transitions)."""
```

## `camera/planner.py` — WP-09
```python
def path_heading(lat: np.ndarray, lon: np.ndarray, fps: int, cfg: CameraConfig,
                 moving: np.ndarray | None = None) -> np.ndarray:
    """Smoothed direction of travel per frame (deg); frames that do not move keep the previous heading."""
def enforce_clearance(cam_lat: np.ndarray, cam_lon: np.ndarray, cam_h: np.ndarray, sampler: HeightSampler,
                      min_clearance_m: float, fps: int, stride: int = 1) -> np.ndarray:
    """Camera heights raised (smoothly, never lowered) to stay min_clearance_m above the surface."""
def plan_camera(frames: list[FrameState], cfg: CameraConfig, sampler: HeightSampler, width: int, height: int,
                shots: list[Shot] | None = None, target_heights: np.ndarray | None = None) -> list[CameraPose]:
    """Per-frame camera poses: shots -> blended rigs -> positions -> clearance -> occlusion -> look angles.
    The camera aims at the sampled surface + 2 m, or at target_heights (one per frame, smoothed) for flights."""
```

## `camera/director.py` — WP-15
```python
SHOT_WEIGHTS: dict[ShotType, float] = {ShotType.CHASE: 0.40, ShotType.SIDE: 0.20, ShotType.FRONT: 0.10,
                                       ShotType.ORBIT: 0.15, ShotType.OVERVIEW: 0.15}

def curvature_deg_per_s(heading_deg: np.ndarray, fps: int) -> np.ndarray:
    """|d heading / dt| per frame in deg per video second, smoothed over 1 s."""
def make_shot_list(n_frames: int, fps: int, cfg: CameraConfig, heading_deg: np.ndarray,
                   hold_ranges: list[tuple[int, int]]) -> list[Shot]:
    """Deterministic (cfg.seed) shot sequence covering frames [0, n_frames) without gaps or overlaps."""
```

## `camera/occlusion.py` — WP-15
```python
def avoid_occlusion(cam_lat: np.ndarray, cam_lon: np.ndarray, cam_h: np.ndarray,
                    tgt_lat: np.ndarray, tgt_lon: np.ndarray, tgt_h: np.ndarray, sampler: HeightSampler, fps: int,
                    samples: int = 6, margin_m: float = 15.0, stride: int = 3) -> np.ndarray:
    """Camera heights raised (smoothly) so the line of sight to the target clears the surface by margin_m."""
```

## `enrich/osm_labels.py` — WP-12
```python
def build_overpass_query(bbox: tuple[float, float, float, float], kinds: list[str], timeout_s: int = 50) -> str:
    """Overpass QL for named peaks/saddles/places/water inside bbox (min_lat, min_lon, max_lat, max_lon)."""
def parse_overpass_json(data: dict[str, Any]) -> list[PlaceLabel]:
    """Convert an Overpass JSON response (nodes, ways/relations with 'center') to PlaceLabels."""
def fetch_osm_labels(bbox: tuple[float, float, float, float], kinds: list[str], overpass_url: str,
                     cache_dir: Path, timeout_s: float = 60.0) -> list[PlaceLabel]:
    """Query Overpass (POST) with an on-disk JSON cache keyed by the query; [] plus a warning on network errors."""
def select_labels(labels: list[PlaceLabel], track_lat: np.ndarray, track_lon: np.ndarray, max_labels: int,
                  max_distance_m: float, min_separation_m: float = 400.0) -> list[PlaceLabel]:
    """Labels near the track, de-duplicated, decluttered, highest priority first, at most max_labels."""
```

## `enrich/timezone.py` — WP-13
```python
def timezone_for(lat: float, lon: float) -> ZoneInfo:
    """IANA zone at the position (timezonefinder); UTC if unknown."""
def resolve_timezone(setting: str, lat: float, lon: float) -> ZoneInfo:
    """"auto" -> timezone_for(lat, lon); otherwise ZoneInfo(setting) (ValueError if unknown)."""
```

## `enrich/photos.py` — WP-13
```python
PHOTO_SUFFIXES: tuple[str, ...] = (".jpg", ".jpeg", ".heic", ".heif", ".png", ".tif", ".tiff")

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
def read_photo_meta(path: Path) -> PhotoMeta:
    """EXIF time, offset, GPS and oriented size via Pillow (HEIC through pillow-heif)."""
def match_photos(metas: list[PhotoMeta], track: Track, tz: tzinfo | None, cfg: PhotosConfig) -> list[Photo]:
    """Place photos on the track by GPS (time breaks ties on loops) or by time; sorted by track time."""
def thin_photos(photos: list[Photo], min_gap_track_s: float) -> list[Photo]:
    """Drop photos closer than min_gap_track_s (track time) to the previously kept one."""
def make_holds(photos: list[Photo], hold_s: float) -> list[Hold]:
    """One Hold per photo, reason "photo:<index>"."""
def load_photo_image(path: Path, max_w: int, max_h: int) -> Image.Image:
    """RGB image, EXIF-transposed, fitted inside max_w x max_h."""
```

## `render/fake.py` — WP-14
```python
def default_height_fn(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Deterministic smooth hills: 500 + 80 * sin(lat * 900) * cos(lon * 700), in m."""

class FakeRenderer(Renderer):
    def __init__(self, width: int, height: int,
                 height_fn: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None) -> None: ...
    # implements open, close, sample_heights, load_scene, render_frame (Pillow drawing, no browser)
```

## `render/cesium/server.py` — WP-06
```python
class StaticServer:
    """Serves a folder on 127.0.0.1 from a daemon thread (ThreadingHTTPServer)."""
    def __init__(self, root: Path, host: str = "127.0.0.1", port: int = 0) -> None: ...
    @property
    def url(self) -> str: ...  # e.g. "http://127.0.0.1:54321/"
    def start(self) -> str: ...
    def stop(self) -> None: ...
```

## `render/cesium/providers.py` — WP-06
```python
SWISS_BBOX: tuple[float, float, float, float] = (45.80, 5.90, 47.85, 10.55)
QUALITY: dict[str, dict[str, Any]] = {
    "draft":    {"globeSse": 4.0, "tilesetSse": 32.0, "msaa": 1, "fxaa": True, "tileCacheSize": 500},
    "standard": {"globeSse": 2.0, "tilesetSse": 16.0, "msaa": 4, "fxaa": True, "tileCacheSize": 1000},
    "high":     {"globeSse": 1.33, "tilesetSse": 8.0, "msaa": 4, "fxaa": True, "tileCacheSize": 2000},
}
SWISSTOPO_SAMPLE_LEVEL = 18                      # G0
ACCENT: tuple[int, int, int, int] = (255, 107, 53, 255)
REST: tuple[int, int, int, int] = (255, 255, 255, 120)
MARKER_SIZE_PX = 16                              # at REFERENCE_SHORT_SIDE_PX; JS multiplies by scale
REFERENCE_SHORT_SIDE_PX = 1080

class ProviderError(RuntimeError): ...

def swisstopo_covers(bbox: tuple[float, float, float, float]) -> bool:
    """True if the bbox lies inside SWISS_BBOX (swisstopo's data)."""
def check_coverage(provider: str, bbox: tuple[float, float, float, float]) -> None:
    """Raise ProviderError if the provider cannot serve the bbox (swisstopo outside SWISS_BBOX)."""
def build_init_config(renderer: RendererConfig, lighting: LightingConfig, track_style: TrackStyleConfig,
                      width: int, height: int, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """The JSON object passed to window.gpxfly.init (03-cesium-js-api.md). Tokens from env / .env; ProviderError if missing."""
```

## `render/cesium/renderer.py` — WP-06 (extended by WP-17)
```python
WEB_DIR = Path(__file__).parent / "web"
HEAP_LIMIT_BYTES = 1_500_000_000                 # page recycle above this JS heap (03 §9.10)
HEAP_CHECK_EVERY_FRAMES = 100
SAMPLE_BATCH = 1000                              # points per sampleHeights call
SAMPLE_BATCH_GOOGLE = 200
PAGE_LOAD_TIMEOUT_MS = 60_000

class CesiumRenderer(Renderer):
    def __init__(self, renderer: RendererConfig, lighting: LightingConfig, track_style: TrackStyleConfig,
                 width: int, height: int, cache_dir: Path, jpeg_quality: int = 92) -> None: ...
    def webgl_info(self) -> dict[str, str]: ...  # {"vendor", "renderer", "cesiumVersion"} after open()
    # implements open, close, sample_heights, sample_ground_heights, load_scene, render_frame, attribution
```

## `hud/units.py` — WP-04
```python
Formatted = tuple[str, str]  # (value, unit)

def format_pace(speed_mps: float, units: str) -> Formatted:        # ("5:12", "/km"); "--:--" if < 0.5 m/s or NaN
def format_speed(speed_mps: float, units: str) -> Formatted:       # ("12.3", "km/h") / ("7.6", "mph")
def format_distance(m: float, units: str) -> Formatted:            # ("4.27", "km") / ("2.65", "mi")
def format_elevation(m: float, units: str) -> Formatted:           # ("543", "m") / ("1781", "ft"); "--" if NaN
def format_duration(s: float) -> str:                              # "42:10", "1:02:03"
def format_grade(pct: float) -> Formatted:                         # ("+4.5", "%"), ("-12", "%")
def format_vspeed(m_per_h: float, units: str) -> Formatted:        # ("+620", "m/h")
def format_hr(bpm: float) -> Formatted:                            # ("172", "bpm"); "--" if NaN
def format_cadence(value: float, multiplier: float) -> Formatted:  # ("154", "spm") if multiplier == 2 else ("88", "rpm")
def format_power(watts: float) -> Formatted:                       # ("245", "W")
def format_temp(celsius: float, units: str) -> Formatted:          # ("4", "°C") / ("39", "°F")
def format_clock(utc: datetime | None, tz: tzinfo | None) -> str:  # "09:53"; "--:--" if None
def resolve_speed_mode(mode: str, activity_type: str | None) -> str:          # "pace" | "speed"
def resolve_cadence_multiplier(activity_type: str | None) -> float:          # 2.0 run/walk/hike, else 1.0
def hr_zone(bpm: float, hr_max: float | None) -> int:                         # 0 unknown, else 1..5
```

## `hud/fonts.py` — WP-04
```python
REGULAR_CANDIDATES: tuple[Path, ...]  # filled by WP-04 from the machine (see WP-04)
BOLD_CANDIDATES: tuple[Path, ...]

def resolve_font_paths(regular: Path | None = None, bold: Path | None = None) -> tuple[Path | None, Path | None]:
    """Configured paths if they exist, else the first existing candidate, else None (Pillow default font)."""
def get_font(path: Path | None, size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Cached font loader; path None -> ImageFont.load_default(size=size_px)."""
```

## `hud/theme.py` — WP-04
```python
HR_ZONE_COLORS: dict[int, RGBA]
COLOR_STOPS: dict[str, list[tuple[float, tuple[int, int, int]]]]  # "speed", "hr", "grade", "elevation"

def make_theme(cfg: HudConfig, width: int, height: int) -> Theme:
def normalize_for_coloring(values: np.ndarray, lo_pct: float = 5.0, hi_pct: float = 95.0,
                           symmetric: bool = False) -> np.ndarray:
    """Percentile-robust scaling to [0, 1]; symmetric=True centres 0 at 0.5 (for grade); NaN stays NaN."""
def colormap(values01: np.ndarray, name: str) -> np.ndarray:
    """(N, 4) uint8 RGBA from COLOR_STOPS[name]; NaN -> grey (160, 160, 160, 255)."""
def track_colors(track: Track, metrics: Metrics, color_by: str) -> np.ndarray | None:
    """Per-vertex RGBA for SceneSpec.colors_rgba; None for "solid" or when the data is missing."""
def rounded_panel(size: tuple[int, int], theme: Theme, radius: int | None = None,
                  fill: RGBA | None = None) -> Image.Image:
    """RGBA panel with rounded corners and a soft drop shadow (shadow drawn inside the size)."""
```

## `hud/widgets/*.py` — WP-10 (stats, title, photo_card), WP-11 (elevation, minimap)
```python
class StatsWidget(Widget):            name = "stats"      # options: columns=2, tile_h=92, gap=10, max_keys=None
class TitleWidget(Widget):            name = "title"
class PhotoCardWidget(Widget):        name = "photo"
class ElevationProfileWidget(Widget): name = "elevation"
class MinimapWidget(Widget):          name = "minimap"
```

## `hud/layouts.py` — WP-16
```python
@dataclass(frozen=True, slots=True)
class WidgetPlacement:
    widget: str  # key of compositor.WIDGETS
    box: tuple[float, float, float, float]  # x, y, w, h as fractions of width/height
    options: dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True, slots=True)
class LayoutSpec:
    name: str
    placements: tuple[WidgetPlacement, ...]
    attribution_zone: tuple[float, float, float, float]  # kept free for the captured map credits

LAYOUTS: dict[str, LayoutSpec]  # "landscape", "vertical", "square"

def layout_for(format_name: str) -> LayoutSpec:
def to_pixels(box: tuple[float, float, float, float], width: int, height: int) -> Box:
```

## `hud/compositor.py` — WP-16
```python
class DebugWidget(Widget):            name = "debug"      # frame index, video/track time, phase (HudConfig.debug)

WIDGETS: dict[str, type[Widget]]  # {"stats": StatsWidget, "title": ..., "photo": ..., "elevation": ..., "minimap": ..., "debug": DebugWidget}

def build_hud_context(track: Track, metrics: Metrics, photos: list[Photo], cfg: HudConfig,
                      width: int, height: int, tz: tzinfo | None) -> HudContext:
class HudCompositor:
    def __init__(self, layout: LayoutSpec, ctx: HudContext, enabled: set[str] | None = None) -> None: ...
    def render_overlay(self, state: FrameState) -> Image.Image: ...  # RGBA, transparent background
    def composite(self, frame: Image.Image, state: FrameState) -> Image.Image: ...  # RGB
def compose_frames(frame_paths: Sequence[Path], states: Sequence[FrameState], compositor: HudCompositor | None,
                   writer: FfmpegWriter, workers: int = 1,
                   on_progress: Callable[[int, int], None] | None = None) -> None:
```

## `video/encoder.py` — WP-05
```python
class EncoderError(RuntimeError): ...

CODECS = ("h264", "hevc", "vp9", "av1")
SOFTWARE_ENCODERS = {"h264": "libx264", "hevc": "libx265", "vp9": "libvpx-vp9", "av1": "libsvtav1"}
HARDWARE_ENCODERS = {"h264": "h264_videotoolbox", "hevc": "hevc_videotoolbox"}  # macOS VideoToolbox
DEFAULT_CRF: dict[str, int]  # per software encoder, tuned with VMAF (README "Video encoding")
DEFAULT_VT_QUALITY: dict[str, int]  # VideoToolbox -q:v per hardware encoder
CONTAINERS = {".mp4": (all four), ".mov": ("h264", "hevc"), ".mkv": (all four), ".webm": ("vp9", "av1")}

@dataclass(frozen=True, slots=True)
class VideoEncoder:
    codec: str; name: str; hardware: bool
    quality: int | None = None  # CRF or VideoToolbox -q:v; None -> bitrate
    bitrate_mbps: float | None = None  # None with quality None -> VideoToolbox bits-per-pixel fallback
    preset: str | None = None  # libx264
    def describe(self) -> str: ...  # "hevc_videotoolbox (hardware, quality 55)"

def ffmpeg_exe() -> str:
    """`ffmpeg` on PATH, else imageio_ffmpeg.get_ffmpeg_exe()."""
def available_encoders(exe: str | None = None) -> frozenset[str]: ...  # cached `ffmpeg -encoders`
def hardware_encoder(codec: str, *, vt_quality: int | None = None, exe: str | None = None) -> VideoEncoder | None:
    """Working hardware encoder (a cached test encode decides), -q:v if supported, else bitrate mode."""
def select_encoder(codec="h264", encoder="auto", *, bitrate_mbps=None, crf=None, vt_quality=None,
                   x264_preset="slow") -> VideoEncoder:
    """auto: hardware when it works, else software; hardware: EncoderError without one; software: never hardware."""
def check_container(out_path: Path, codec: str) -> None: ...  # ValueError: suffix cannot hold the codec
def encoder_args(encoder: VideoEncoder, width: int, height: int, fps: int) -> list[str]: ...  # -c:v ... -g
def build_ffmpeg_cmd(out_path: Path, width: int, height: int, fps: int,
                     encoder: VideoEncoder | None = None) -> list[str]:  # None: libx264 at DEFAULT_CRF
class FfmpegWriter:
    def __init__(self, out_path: Path, width: int, height: int, fps: int,
                 encoder: VideoEncoder | None = None, log_path: Path | None = None) -> None: ...
    def __enter__(self) -> FfmpegWriter: ...
    def __exit__(self, *exc: object) -> None: ...
    def write(self, frame: np.ndarray | Image.Image) -> None: ...  # RGB uint8 (H, W, 3)
    def close(self) -> None: ...
    @property
    def frames_written(self) -> int: ...
def probe_video(path: Path) -> dict[str, float]:
    """{"width", "height", "fps", "n_frames", "duration_s"}: counts packets without decoding; duration = n / fps."""
```

## `workdir.py` — WP-18
```python
SCENE_SECTIONS: tuple[str, ...] = ("video", "renderer", "camera", "timeline", "metrics", "lighting",
                                   "track_style", "labels", "photos")
RENDERER_IGNORED: tuple[str, ...] = ("headless", "browser_channel", "browser_args", "persistent_cache",
                                     "tile_timeout_s", "stable_iterations",
                                     "google_tiles_via")  # same Google tiles either way
VIDEO_IGNORED: tuple[str, ...] = (  # encoding only, raw frames unaffected
    "codec", "encoder", "bitrate_mbps", "crf", "vt_quality", "x264_preset")

@dataclass(frozen=True, slots=True)
class RunPaths:
    root: Path
    frames_dir: Path
    manifest_path: Path
    camera_path: Path
    log_path: Path

def scene_config(cfg: AppConfig) -> dict[str, Any]:
    """The config sections that change raw frames (SCENE_SECTIONS minus the *_IGNORED keys), JSON-ready."""
def scene_hash(gpx_path: Path, cfg: AppConfig, photo_paths: Sequence[Path] = ()) -> str:
def paths_for_root(root: Path) -> RunPaths:
    """RunPaths of an existing or new run directory (creates nothing)."""
def run_paths(work_dir: Path, gpx_path: Path, scene_hash_value: str) -> RunPaths:
def frame_path(paths: RunPaths, index: int, ext: str = "jpg") -> Path:
def missing_frames(paths: RunPaths, n_frames: int, ext: str = "jpg") -> list[int]:
def write_manifest(paths: RunPaths, data: dict[str, Any]) -> None:
def read_manifest(paths: RunPaths) -> dict[str, Any]:
```

## `pipeline.py` — WP-18
```python
class PipelineError(RuntimeError): ...

@dataclass(slots=True)
class Prepared:
    track: Track
    metrics: Metrics
    photos: list[Photo]
    labels: list[PlaceLabel]
    tz: tzinfo | None
    timeline: Timeline
    frames: list[FrameState]

RendererFactory = Callable[[AppConfig, int, int, Path], Renderer]  # (cfg, width, height, cache_dir)

def prepare(gpx_path: Path, cfg: AppConfig, *, fetch_labels: bool = True) -> Prepared:
def lighting_utc(state: FrameState, cfg: LightingConfig, tz: tzinfo | None,
                 start_utc: datetime | None) -> datetime | None:
def build_scene(prepared: Prepared, renderer: Renderer, cfg: AppConfig) -> SceneSpec:
    # line heights: the renderer's surface (bare ground for cesium and swisstopo); google3d: a bare-ground model
    # lined up with the photo mesh on open ground (swisstopo inside Switzerland, else Cesium World Terrain, else
    # the canopy-smoothed mesh with a warning); track_style.altitude "gps": the GPX altitude (_flight_heights)
def make_renderer(cfg: AppConfig, width: int, height: int, cache_dir: Path) -> Renderer:
def render(gpx_path: Path, out_path: Path, cfg: AppConfig, *, renderer_factory: RendererFactory | None = None,
           resume: bool = True, clean_frames: bool = False,
           on_progress: Callable[[str, int, int], None] | None = None) -> Path:
def render_still(gpx_path: Path, out_png: Path, cfg: AppConfig, at: float, *,
                 renderer_factory: RendererFactory | None = None) -> Path:
def recompose(run_dir: Path, out_path: Path, cfg: AppConfig | None = None, *,
              on_progress: Callable[[str, int, int], None] | None = None) -> Path:
```

## `cli.py` — WP-19
```python
app: typer.Typer  # typer.Typer(no_args_is_help=True, add_completion=False)

def parse_set_options(items: list[str]) -> dict[str, Any]:
    """["camera.mode=orbit", "video.fps=24"] -> {"camera": {"mode": "orbit"}, "video": {"fps": 24}} (values YAML-parsed)."""
def main() -> None:
    """Console-script entry point: configure logging, run app()."""
# commands (bodies in WP-19): render, still, info, compose, doctor
```
`__main__.py`: `from gpxflyover.cli import main` + `main()`. Console script in `pyproject.toml`:
`[project.scripts] gpxflyover = "gpxflyover.cli:main"`.
