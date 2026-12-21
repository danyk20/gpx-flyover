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
    def complete(self) -> bool:
        """The frame shows its pose with all tiles loaded; incomplete frames are rendered again (repair)."""
        return self.tiles_loaded and not self.camera_moved
