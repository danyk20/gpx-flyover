"""Render pipeline (WP-18): prepare -> scene -> camera -> frames -> HUD compose -> MP4, resumable.

Every progress callback is ``on_progress(stage, done, total)``; stages in order: ``prepare``, ``scene``, ``camera``,
``render``, ``repair``, ``compose``. Only ``Exception`` subclasses raised while rendering become ``PipelineError``;
``KeyboardInterrupt`` propagates, and the ``finally`` blocks still save the manifest and close the renderer.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import shutil
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, tzinfo
from datetime import time as dt_time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter1d, maximum_filter1d, minimum_filter1d

from gpxflyover.camera.director import make_shot_list
from gpxflyover.camera.planner import path_heading, plan_camera
from gpxflyover.config import AppConfig, LightingConfig
from gpxflyover.enrich.osm_labels import fetch_osm_labels, select_labels
from gpxflyover.enrich.photos import find_photos, make_holds, match_photos, read_photo_meta, thin_photos
from gpxflyover.enrich.timezone import resolve_timezone
from gpxflyover.frames import build_frame_states
from gpxflyover.geo import bbox, cumulative_distance_m, destination_point, haversine_m, initial_bearing_deg
from gpxflyover.hud.compositor import HudCompositor, build_hud_context, compose_frames
from gpxflyover.hud.layouts import layout_for
from gpxflyover.hud.theme import track_colors
from gpxflyover.io.gpx_reader import read_gpx
from gpxflyover.models import (
    CameraPose,
    FrameRenderSpec,
    FrameState,
    Hold,
    Metrics,
    Phase,
    Photo,
    PlaceLabel,
    RenderStats,
    SceneSpec,
    Timeline,
    Track,
)
from gpxflyover.processing.clean import clean_track
from gpxflyover.processing.metrics import compute_metrics
from gpxflyover.render.base import GroundSource, Renderer
from gpxflyover.render.fake import FakeRenderer
from gpxflyover.timeline import build_timeline
from gpxflyover.video.encoder import (
    EncoderError,
    FfmpegWriter,
    VideoEncoder,
    check_container,
    probe_video,
    select_encoder,
)
from gpxflyover.workdir import (
    SCENE_SECTIONS,
    RunPaths,
    frame_path,
    missing_frames,
    paths_for_root,
    read_manifest,
    run_paths,
    scene_config,
    scene_hash,
    write_manifest,
)

logger = logging.getLogger("gpxflyover.pipeline")

_SUN_DARK_DEG = 2.0  # below this solar elevation the activity counts as darkness
_REFERENCE_DATE = date(2025, 6, 21)  # local date for fixed lighting without a start time
_CHECKPOINT_EVERY = 50  # rendered frames between manifest checkpoints
_MOVING_SPEED_MPS = 0.5
_MAX_WORKERS = 4
_CANOPY_WINDOW_M = 30.0  # closing window: fills tree-canopy gaps narrower than this (google3d heights)
_CANOPY_SIGMA_M = 6.0  # gaussian smoothing of the closed profile (google3d heights)
_CANOPY_GRID_M = 0.25  # resampling step along the track; a 1 m grid undershoots sample peaks by up to ~1.3 m
_GROUND_TOLERANCE_M = 1.0  # google3d: the line follows the photo mesh where it is at most this far above the ground
_SWISS_GROUND_PERCENTILE = 5.0  # of mesh - swisstopo terrain on and beside the track: open ground
_WORLD_GROUND_PERCENTILE = 10.0  # of mesh - Cesium World Terrain within _WORLD_GROUND_WINDOW_M along the track
_WORLD_GROUND_WINDOW_M = 300.0  # World Terrain's error changes within a few hundred metres
_LOCAL_GRID_PER_WINDOW = 30  # grid steps per window of the local percentile
_SIDE_STEP_M = 150.0  # points beside the track for the ground offset: one row every this many metres
_SIDE_OFFSETS_M = (-150.0, -60.0, 60.0, 150.0)  # left (-) and right (+) of the direction of travel
_GROUND_CONTACT_S = 20.0  # track_style.altitude "gps": the first and last seconds are taken to be on the ground

_ProgressFn = Callable[[str, int, int], None] | None


class PipelineError(RuntimeError):
    """Raised by the render pipeline for unrecoverable input or state (WP-18)."""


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


def _progress(on_progress: _ProgressFn, stage: str, done: int, total: int) -> None:
    if on_progress is not None:
        on_progress(stage, done, total)


# ---------------------------------------------------------------- prepare
def prepare(gpx_path: Path, cfg: AppConfig, *, fetch_labels: bool = True) -> Prepared:
    """Read, clean and measure the track; place photos and labels; build the timeline and per-frame states."""
    raw = read_gpx(Path(gpx_path))
    track = clean_track(raw, flight=cfg.track_style.altitude == "gps")
    metrics = compute_metrics(track, cfg.metrics)
    tz = resolve_timezone(cfg.lighting.timezone, float(track.lat[0]), float(track.lon[0]))

    photos: list[Photo] = []
    holds: list[Hold] = []
    if cfg.photos.folder is not None:
        metas = []
        for path in find_photos(cfg.photos.folder):
            try:
                metas.append(read_photo_meta(path))
            except Exception as exc:  # one unreadable file must not stop the render
                logger.warning("skipping photo %s: %s", path.name, exc)
        photos = match_photos(metas, track, tz, cfg.photos)
        duration_s = cfg.video.duration_s
        hold_s = cfg.photos.hold_s
        movement_s = max(1.0, duration_s - len(photos) * hold_s)
        min_gap_track_s = cfg.photos.min_gap_s * float(track.t[-1]) / movement_s
        matched = len(photos)
        photos = thin_photos(photos, min_gap_track_s)
        if len(photos) < matched:
            logger.info(
                "%d of %d photos skipped: less than photos.min_gap_s (%.0f s of video) after the previous photo card",
                matched - len(photos),
                matched,
                cfg.photos.min_gap_s,
            )
        while photos and len(photos) * hold_s > 0.5 * duration_s:
            photos = photos[::2]
            logger.warning("too many photo holds for %.0f s of video; keeping %d photos", duration_s, len(photos))
        holds = make_holds(photos, hold_s)

    labels: list[PlaceLabel] = []
    if fetch_labels and cfg.labels.enabled and cfg.labels.max_labels > 0:
        area = bbox(track.lat, track.lon, margin_m=cfg.labels.max_distance_m)
        fetched = fetch_osm_labels(area, cfg.labels.kinds, cfg.labels.overpass_url, cfg.work_dir / "cache")
        labels = select_labels(fetched, track.lat, track.lon, cfg.labels.max_labels, cfg.labels.max_distance_m)

    timeline = build_timeline(track, metrics, cfg.video, cfg.timeline, holds)
    frames = build_frame_states(track, metrics, timeline, photo_display_s=cfg.photos.display_s)
    return Prepared(track, metrics, photos, labels, tz, timeline, frames)


# ---------------------------------------------------------------- lighting
def _solar_elevation_deg(utc: datetime, lat: float, lon: float) -> float:
    """Solar elevation above the horizon in degrees (approximate USNO formulas, about ±0.5 deg)."""
    if utc.tzinfo is None:
        utc = utc.replace(tzinfo=UTC)
    ref = datetime(2000, 1, 1, 12, 0, 0, tzinfo=UTC)
    d = (utc - ref).total_seconds() / 86400.0
    g = math.radians(357.529 + 0.98560028 * d)
    q = 280.459 + 0.98564736 * d
    lam = math.radians(q + 1.915 * math.sin(g) + 0.020 * math.sin(2.0 * g))
    eps = math.radians(23.439 - 0.00000036 * d)
    ra = math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))
    dec = math.asin(math.sin(eps) * math.sin(lam))
    gmst_h = (18.697374558 + 24.06570982441908 * d) % 24.0
    hour_angle = math.radians(gmst_h * 15.0 + lon) - ra
    phi = math.radians(lat)
    sin_elev = math.sin(phi) * math.sin(dec) + math.cos(phi) * math.cos(dec) * math.cos(hour_angle)
    return math.degrees(math.asin(max(-1.0, min(1.0, sin_elev))))


def _effective_lighting(cfg: LightingConfig, prepared: Prepared) -> LightingConfig:
    """Switch "real" lighting to "fixed" when the sun is below 2 deg at the first, middle and last frame."""
    if cfg.mode != "real" or prepared.track.start_time is None or not prepared.frames:
        return cfg
    frames = prepared.frames
    samples = [frames[0], frames[len(frames) // 2], frames[-1]]
    utcs = [s.utc for s in samples]
    if any(u is None for u in utcs):
        return cfg
    lat = float(prepared.track.lat[0])
    lon = float(prepared.track.lon[0])
    if all(_solar_elevation_deg(u, lat, lon) < _SUN_DARK_DEG for u in utcs if u is not None):
        logger.warning("activity in darkness, using fixed %s local lighting", cfg.fixed_local_time)
        return cfg.model_copy(update={"mode": "fixed"})
    return cfg


def lighting_utc(
    state: FrameState, cfg: LightingConfig, tz: tzinfo | None, start_utc: datetime | None
) -> datetime | None:
    """UTC instant that drives the sun for one frame; None for "off" (renderer default)."""
    if cfg.mode == "off":
        return None
    if cfg.mode == "real" and state.utc is not None:
        return state.utc
    reference = start_utc.astimezone(tz or UTC).date() if start_utc is not None else _REFERENCE_DATE
    hour_s, minute_s = cfg.fixed_local_time.split(":")
    local = datetime.combine(reference, dt_time(int(hour_s), int(minute_s)))
    return local.replace(tzinfo=tz or UTC).astimezone(UTC)


# ---------------------------------------------------------------- scene and renderer
def _canopy_smoothed(heights: np.ndarray, lat: np.ndarray, lon: np.ndarray, segment: np.ndarray) -> np.ndarray:
    """Smooth surface heights (m) of a track per segment so tree canopy does not zigzag the track line.

    Each segment is resampled onto a ``_CANOPY_GRID_M`` grid along its track (haversine distance), closed with a
    ``_CANOPY_WINDOW_M`` morphological closing (fills dips narrower than the window), smoothed with a gaussian of
    ``_CANOPY_SIGMA_M``, and interpolated back. Segments with fewer than 3 points or zero length are unchanged. NaN
    samples stay NaN and only finite samples take part in the filtering.
    """
    out = np.array(heights, dtype=np.float64, copy=True)
    lat_a = np.asarray(lat, dtype=np.float64)
    lon_a = np.asarray(lon, dtype=np.float64)
    seg = np.asarray(segment)
    for sid in np.unique(seg):
        idx = np.flatnonzero(seg == sid)
        if idx.size < 3:
            continue
        step = haversine_m(lat_a[idx[:-1]], lon_a[idx[:-1]], lat_a[idx[1:]], lon_a[idx[1:]])
        along = np.concatenate(([0.0], np.cumsum(step)))
        total = float(along[-1])
        h = out[idx]
        finite = np.isfinite(h)
        if not total > 0.0 or finite.sum() < 2:
            continue
        n_grid = int(np.ceil(total / _CANOPY_GRID_M)) + 1
        grid = np.linspace(0.0, total, n_grid)
        grid_m = total / (n_grid - 1)
        grid_h = np.interp(grid, along[finite], h[finite])
        size = max(1, round(_CANOPY_WINDOW_M / grid_m))
        closed = minimum_filter1d(maximum_filter1d(grid_h, size=size, mode="nearest"), size=size, mode="nearest")
        smooth = gaussian_filter1d(closed, sigma=_CANOPY_SIGMA_M / grid_m, mode="nearest")
        result = np.full(idx.size, np.nan, dtype=np.float64)
        result[finite] = np.interp(along[finite], grid, smooth)
        out[idx] = result
    return out


def _side_points(lat: np.ndarray, lon: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Points beside the track, _SIDE_OFFSETS_M across the direction of travel every _SIDE_STEP_M along it: open
    ground near a track that runs under trees, for lining a ground model up with the photo mesh.

    Returns (lat, lon, along_m): the points in degrees and how far along the track (m) each row's station lies.
    """
    lat_a = np.asarray(lat, dtype=np.float64)
    lon_a = np.asarray(lon, dtype=np.float64)
    along = cumulative_distance_m(lat_a, lon_a)
    if lat_a.size < 2 or not along[-1] > 0.0:
        empty = np.zeros(0, dtype=np.float64)
        return empty, empty, empty
    idx = np.clip(np.searchsorted(along, np.arange(0.0, along[-1], _SIDE_STEP_M)), 1, lat_a.size - 1)
    bearing = initial_bearing_deg(lat_a[idx - 1], lon_a[idx - 1], lat_a[idx], lon_a[idx])
    rows = [
        destination_point(lat_a[idx], lon_a[idx], bearing + math.copysign(90.0, off), abs(off))
        for off in _SIDE_OFFSETS_M
    ]
    side_along = np.tile(along[idx], len(rows))
    return np.concatenate([r[0] for r in rows]), np.concatenate([r[1] for r in rows]), side_along


def _local_percentile(
    at_m: np.ndarray, values: np.ndarray, along_m: np.ndarray, window_m: float, q: float
) -> np.ndarray:
    """The q-th percentile of values within window_m along the track, smoothed, at along_m (m).

    values lie at_m metres along the track, in any order (points on it and beside it); NaN values are skipped. A
    window without values takes its neighbours'; with no finite value at all the result is all zero.
    """
    at = np.asarray(at_m, dtype=np.float64)
    vals = np.asarray(values, dtype=np.float64)
    finite = np.isfinite(vals) & np.isfinite(at)
    along = np.asarray(along_m, dtype=np.float64)
    if not finite.any():
        return np.zeros(along.shape, dtype=np.float64)
    order = np.argsort(at[finite], kind="stable")
    at_s = at[finite][order]
    vals_s = vals[finite][order]
    step = window_m / _LOCAL_GRID_PER_WINDOW
    grid = np.arange(float(along.min()), float(along.max()) + step, step)
    lo = np.searchsorted(at_s, grid - window_m / 2.0, side="left")
    hi = np.searchsorted(at_s, grid + window_m / 2.0, side="right")
    low = np.full(grid.shape, np.nan)
    for k in np.flatnonzero(hi > lo):
        low[k] = np.percentile(vals_s[lo[k] : hi[k]], q)
    have = np.isfinite(low)
    if not have.any():  # every value lies outside the track's extent
        return np.full(along.shape, float(np.percentile(vals_s, q)))
    low = np.interp(grid, grid[have], low[have])
    smooth = gaussian_filter1d(low, sigma=_LOCAL_GRID_PER_WINDOW / 4.0, mode="nearest")
    return np.interp(along, grid, smooth)


def _bare_ground(track: Track, surface: np.ndarray, renderer: Renderer) -> np.ndarray | None:
    """Bare-ground heights under google3d's photo mesh (renderer frame), or None without a ground model.

    The mesh holds tree crowns and roofs; a terrain model does not, but it has its own vertical frame and errors.
    The offset model -> mesh comes from where the mesh is lowest above the model: open ground, looked for on the
    track and beside it (_side_points, for tracks under trees). Inside Switzerland the model is swisstopo's terrain
    (swissALTI3D, about mean sea level) with one offset for the track, the 5th percentile of mesh - model (the
    geoid height, 47 m near Zurich). Elsewhere it is Cesium World Terrain, whose error changes within a few hundred
    metres: the 10th percentile within 300 m along the track. The line takes the lower of the mesh and the lined-up
    model + 1 m: the mesh on open ground, the model under tree crowns and roofs.
    """
    from gpxflyover.render.cesium.providers import swisstopo_covers  # light module: no browser

    margin = max(abs(off) for off in _SIDE_OFFSETS_M)
    sources: list[GroundSource] = ["world"]
    if swisstopo_covers(bbox(track.lat, track.lon, margin_m=margin)):
        sources.insert(0, "swisstopo")
    for source in sources:
        sampled = renderer.sample_ground_heights(track.lat, track.lon, source)
        if sampled is not None:
            break
    else:
        return None
    model = np.asarray(sampled, dtype=np.float64)
    along = cumulative_distance_m(track.lat, track.lon)
    at, gap = along, surface - model
    side_lat, side_lon, side_along = _side_points(track.lat, track.lon)
    side_model = renderer.sample_ground_heights(side_lat, side_lon, source) if side_lat.size else None
    if side_model is not None:
        side_surface = np.asarray(renderer.sample_heights(side_lat, side_lon), dtype=np.float64)
        at = np.concatenate([at, side_along])
        gap = np.concatenate([gap, side_surface - np.asarray(side_model, dtype=np.float64)])
    finite = gap[np.isfinite(gap)]
    if not finite.size:
        return None
    if source == "swisstopo":
        offset = np.full(model.shape, float(np.percentile(finite, _SWISS_GROUND_PERCENTILE)))
    else:
        offset = _local_percentile(at, gap, along, _WORLD_GROUND_WINDOW_M, _WORLD_GROUND_PERCENTILE)
    ground = np.fmin(surface, model + offset + _GROUND_TOLERANCE_M)
    lowered = surface - ground
    logger.info(
        "google3d: the track follows the bare ground (%s terrain, %+.1f m to the photo mesh); lowered by up to "
        "%.0f m under tree crowns and roofs",
        source,
        float(np.nanmedian(offset)),
        float(np.nanmax(lowered)) if np.isfinite(lowered).any() else 0.0,
    )
    return ground


def _flight_heights(ele: np.ndarray, t: np.ndarray, ground: np.ndarray) -> np.ndarray | None:
    """Altitude "gps": the GPX altitudes in the renderer frame, never below the ground; None without altitudes.

    The track is taken to start and end on the ground (take-off and landing): the offset ground - altitude over the
    first and the last _GROUND_CONTACT_S (medians, placed at the middle of each), interpolated in time between them,
    removes the altimeter's offset and drift and the geoid height.
    """
    ele_a = np.asarray(ele, dtype=np.float64)
    if not ele_a.size or not np.all(np.isfinite(ele_a)):
        return None
    t_a = np.asarray(t, dtype=np.float64)
    ground_a = np.asarray(ground, dtype=np.float64)
    gap = ground_a - ele_a
    first = t_a <= t_a[0] + _GROUND_CONTACT_S
    last = t_a >= t_a[-1] - _GROUND_CONTACT_S
    start, end = float(np.median(gap[first])), float(np.median(gap[last]))
    t_start, t_end = float(np.median(t_a[first])), float(np.median(t_a[last]))
    if t_end > t_start:
        offset = np.interp(t_a, [t_start, t_end], [start, end])
    else:  # a track shorter than the two windows: one offset
        offset = np.full(t_a.shape, (start + end) / 2.0)
    return np.fmax(ele_a + offset, ground_a)


def build_scene(prepared: Prepared, renderer: Renderer, cfg: AppConfig) -> SceneSpec:
    """Scene payload; heights come only from the renderer (renderer height frame).

    The line, the marker and the photo pins follow the ground: the renderer's surface, which is bare ground for the
    terrain providers; google3d's photo mesh holds tree crowns and roofs, so there the ground comes from a terrain
    model lined up with the mesh (_bare_ground). track_style.altitude "gps" follows the GPX altitudes instead.
    """
    track = prepared.track
    surface = np.asarray(renderer.sample_heights(track.lat, track.lon), dtype=np.float64)
    ground = surface
    if cfg.renderer.provider == "google3d":
        bare = _bare_ground(track, surface, renderer)
        if bare is None:
            logger.warning(
                "google3d: no bare-ground heights (outside Switzerland they need CESIUM_ION_TOKEN for Cesium World "
                "Terrain); the track follows the photo mesh, over tree crowns and roofs"
            )
            bare = _canopy_smoothed(surface, track.lat, track.lon, track.segment)
        ground = bare
    line = ground
    if cfg.track_style.altitude == "gps":
        flight = _flight_heights(track.ele, track.t, ground)
        if flight is None:
            logger.warning("track_style.altitude is gps, but the GPX has no altitudes: the track follows the ground")
        else:
            line = flight
    labels = list(prepared.labels)
    label_heights = None
    if labels:
        label_heights = renderer.sample_heights(
            np.array([lab.lat for lab in labels], dtype=np.float64),
            np.array([lab.lon for lab in labels], dtype=np.float64),
        )
    photos = list(prepared.photos)
    photo_heights = None
    if photos:
        photo_heights = line[np.array([p.point_index for p in photos], dtype=np.intp)]
    return SceneSpec(
        lat=track.lat,
        lon=track.lon,
        height_m=line + cfg.renderer.track_offset_m,
        segment=track.segment,
        colors_rgba=track_colors(track, prepared.metrics, cfg.track_style.color_by),
        labels=labels,
        label_heights_m=label_heights,
        photos=photos,
        photo_heights_m=photo_heights,
        start_utc=track.start_time,
    )


def make_renderer(cfg: AppConfig, width: int, height: int, cache_dir: Path) -> Renderer:
    """FakeRenderer for backend "fake"; otherwise CesiumRenderer (imported here to keep Playwright off fast paths)."""
    if cfg.renderer.backend == "fake":
        return FakeRenderer(width, height)
    from gpxflyover.render.cesium.renderer import CesiumRenderer

    return CesiumRenderer(cfg.renderer, cfg.lighting, cfg.track_style, width, height, cache_dir, cfg.video.jpeg_quality)


def _check_provider(cfg: AppConfig, prepared: Prepared) -> None:
    """Raise ProviderError (unchanged) when the provider cannot serve the track; fake needs no coverage."""
    if cfg.renderer.backend == "fake":
        return
    from gpxflyover.render.cesium.providers import check_coverage

    check_coverage(cfg.renderer.provider, bbox(prepared.track.lat, prepared.track.lon))


# ---------------------------------------------------------------- camera
def _moving_mask(frames: list[FrameState]) -> np.ndarray:
    """True for main-phase frames moving at >= 0.5 m/s; GPS pauses keep the previous heading."""
    return np.array([s.phase == Phase.MAIN and s.speed_mps >= _MOVING_SPEED_MPS for s in frames], dtype=bool)


def _hold_ranges(timeline: Timeline) -> list[tuple[int, int]]:
    """(f0, f1) for every maximal run of HOLD frames; f1 exclusive."""
    ranges: list[tuple[int, int]] = []
    start: int | None = None
    for index, phase in enumerate(timeline.phase):
        if phase == Phase.HOLD and start is None:
            start = index
        elif phase != Phase.HOLD and start is not None:
            ranges.append((start, index))
            start = None
    if start is not None:
        ranges.append((start, len(timeline.phase)))
    return ranges


def _json_default(value: Any) -> Any:
    if isinstance(value, np.generic):
        return value.item()
    return str(value)


def _write_json_atomic(path: Path, document: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(document, indent=2, sort_keys=True, default=_json_default), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _load_camera(paths: RunPaths, scene_hash_value: str, n_frames: int) -> list[CameraPose] | None:
    """Poses from camera.json when it belongs to this scene and frame count, else None."""
    if not paths.camera_path.is_file():
        return None
    try:
        data = json.loads(paths.camera_path.read_text(encoding="utf-8"))
        if data.get("scene_hash") != scene_hash_value or data.get("n_frames") != n_frames:
            return None
        poses = [CameraPose(**p) for p in data["poses"]]
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        logger.warning("ignoring unreadable camera plan %s: %s", paths.camera_path, exc)
        return None
    return poses if len(poses) == n_frames else None


def _camera_poses(
    paths: RunPaths | None,
    prepared: Prepared,
    renderer: Renderer,
    cfg: AppConfig,
    width: int,
    height: int,
    scene_hash_value: str,
    reuse: bool,
    on_progress: _ProgressFn = None,
    athlete_h: np.ndarray | None = None,
) -> list[CameraPose]:
    """Poses for every frame. With paths: reuse camera.json when allowed, and write the plan there.

    athlete_h: the marker's height per frame when the camera should aim at it rather than at the ground under it
    (track_style.altitude "gps"); None aims at the surface.
    """
    n_frames = prepared.timeline.n_frames
    if paths is not None and reuse:
        loaded = _load_camera(paths, scene_hash_value, n_frames)
        if loaded is not None:
            logger.info("reusing the camera plan of %d frames", len(loaded))
            return loaded

    _progress(on_progress, "camera", 0, 1)
    frames = prepared.frames
    fps = prepared.timeline.fps
    lat = np.array([s.lat for s in frames], dtype=np.float64)
    lon = np.array([s.lon for s in frames], dtype=np.float64)
    heading = path_heading(lat, lon, fps, cfg.camera, moving=_moving_mask(frames))
    shots = None
    if cfg.camera.mode == "auto":
        shots = make_shot_list(n_frames, fps, cfg.camera, heading, _hold_ranges(prepared.timeline))
    poses = plan_camera(frames, cfg.camera, renderer.sample_heights, width, height, shots, target_heights=athlete_h)
    _progress(on_progress, "camera", 1, 1)

    if paths is not None:
        _write_json_atomic(
            paths.camera_path,
            {
                "scene_hash": scene_hash_value,
                "n_frames": n_frames,
                "shots": [
                    {
                        "type": shot.type.value,
                        "start_frame": shot.start_frame,
                        "end_frame": shot.end_frame,
                        "params": dict(shot.params),
                    }
                    for shot in (shots or [])
                ],
                "poses": [asdict(p) for p in poses],
            },
        )
    return poses


def _frame_spec(
    prepared: Prepared, f: int, poses: list[CameraPose], marker_h: np.ndarray, lighting: LightingConfig
) -> FrameRenderSpec:
    st = prepared.frames[f]
    visible = [st.active_photo] if st.active_photo is not None and st.photo_alpha > 0 else []
    return FrameRenderSpec(
        index=f,
        pose=poses[f],
        point_index=st.point_index,
        marker_lat=st.lat,
        marker_lon=st.lon,
        marker_height_m=float(marker_h[f]),
        utc=lighting_utc(st, lighting, prepared.tz, prepared.track.start_time),
        visible_photos=visible,
    )


def _stats_summary(stats: list[RenderStats], seconds: float) -> dict[str, Any]:
    walls = [s.wall_ms for s in stats]
    return {
        "frames_rendered": len(stats),
        "mean_ms": float(np.mean(walls)) if walls else 0.0,
        "max_ms": float(np.max(walls)) if walls else 0.0,
        "seconds": float(seconds),
    }


# ---------------------------------------------------------------- compose and encode
def _hud_compositor(prepared: Prepared, cfg: AppConfig, width: int, height: int) -> HudCompositor | None:
    if not cfg.hud.enabled:
        return None
    ctx = build_hud_context(prepared.track, prepared.metrics, prepared.photos, cfg.hud, width, height, prepared.tz)
    enabled = {"title", "stats"}
    if cfg.hud.show_minimap:
        enabled.add("minimap")
    if cfg.hud.show_elevation:
        enabled.add("elevation")
    if ctx.photos:
        enabled.add("photo")
    if cfg.hud.debug:
        enabled.add("debug")
    return HudCompositor(layout_for(cfg.video.format), ctx, enabled)


def _compose_and_encode(
    paths: RunPaths,
    prepared: Prepared,
    cfg: AppConfig,
    out_path: Path,
    width: int,
    height: int,
    on_progress: _ProgressFn,
    encoder: VideoEncoder,
) -> tuple[Path, VideoEncoder]:
    """HUD-composite every frame file and encode it to out_path (via a .partial file, then os.replace).

    With video.encoder auto, a hardware encoder that fails during the encode is replaced by the software encoder
    for one more attempt. Returns the output path and the encoder that wrote it.
    """
    ext = cfg.video.frame_ext
    n_frames = prepared.timeline.n_frames
    missing = missing_frames(paths, n_frames, ext)
    if missing:
        raise PipelineError(
            f"{len(missing)} of {n_frames} frame files are missing or empty (first: {missing[:5]}); run render first"
        )
    frame_files = [frame_path(paths, i, ext) for i in range(n_frames)]
    compositor = _hud_compositor(prepared, cfg, width, height)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    partial = out_path.with_name(f"{out_path.stem}.partial{out_path.suffix}")
    workers = min(_MAX_WORKERS, os.cpu_count() or 1)

    def encode(enc: VideoEncoder) -> None:
        logger.info("encoding %s with %s", out_path.name, enc.describe())
        with FfmpegWriter(partial, width, height, cfg.video.fps, enc, log_path=paths.root / "ffmpeg.log") as writer:
            compose_frames(
                frame_files,
                prepared.frames,
                compositor,
                writer,
                workers=workers,
                on_progress=lambda done, total: _progress(on_progress, "compose", done, total),
            )

    try:
        encode(encoder)
    except EncoderError as exc:
        if not (encoder.hardware and cfg.video.encoder == "auto"):
            raise
        logger.warning("%s failed (%s); encoding again with the software encoder", encoder.name, exc)
        software = cfg.model_copy(update={"video": cfg.video.model_copy(update={"encoder": "software"})})
        encoder = video_encoder(software, out_path)
        encode(encoder)
    os.replace(partial, out_path)
    info = probe_video(out_path)
    if int(round(info["n_frames"])) != n_frames:
        logger.warning("encoded video has %d frames, expected %d", int(round(info["n_frames"])), n_frames)
    return out_path, encoder


def _labels_digest(labels: Sequence[PlaceLabel]) -> str:
    """sha256 hex of a canonical JSON list of (name, kind, lat, lon rounded to 6 decimals), in the given order."""
    rows = [[lab.name, lab.kind, round(lab.lat, 6), round(lab.lon, 6)] for lab in labels]
    blob = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _labels_path(paths: RunPaths) -> Path:
    return paths.root / "labels.json"


def _read_stored_labels(paths: RunPaths) -> list[PlaceLabel]:
    """Labels pinned by labels.json in the run directory; [] when missing, unreadable or empty (fetch again)."""
    if not _labels_path(paths).is_file():
        return []
    try:
        data = json.loads(_labels_path(paths).read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("expected a JSON list")
        return [PlaceLabel(**row) for row in data]
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("ignoring unreadable place labels %s: %s", _labels_path(paths), exc)
        return []


def _delete_frame_files(paths: RunPaths) -> None:
    for old in paths.frames_dir.glob("*"):
        if old.is_file():
            old.unlink()


def _record_output(manifest: dict[str, Any], out_path: Path, encoder: VideoEncoder) -> None:
    outputs = [o for o in manifest.get("outputs", []) if o != str(out_path)]
    manifest["outputs"] = [*outputs, str(out_path)]
    manifest["encoder"] = encoder.describe()


def video_encoder(cfg: AppConfig, out_path: Path) -> VideoEncoder:
    """The encoder for cfg.video, checked against out_path's file type. Called before any frame is rendered."""
    video = cfg.video
    try:
        check_container(Path(out_path), video.codec)
        return select_encoder(
            video.codec,
            video.encoder,
            bitrate_mbps=video.bitrate_mbps,
            crf=video.crf,
            vt_quality=video.vt_quality,
            x264_preset=video.x264_preset,
        )
    except (ValueError, EncoderError) as exc:
        raise PipelineError(str(exc)) from None


# ---------------------------------------------------------------- render
def render(
    gpx_path: Path,
    out_path: Path,
    cfg: AppConfig,
    *,
    renderer_factory: RendererFactory | None = None,
    resume: bool = True,
    clean_frames: bool = False,
    on_progress: Callable[[str, int, int], None] | None = None,
) -> Path:
    """Render the missing frames into the run directory, then compose the HUD and encode the video to out_path."""
    gpx_path = Path(gpx_path)
    out_path = Path(out_path)
    encoder = video_encoder(cfg, out_path)
    width, height = cfg.video.size()
    photo_paths: list[Path] = find_photos(cfg.photos.folder) if cfg.photos.folder is not None else []
    hsh = scene_hash(gpx_path, cfg, photo_paths)
    paths = run_paths(cfg.work_dir, gpx_path, hsh)
    paths.frames_dir.mkdir(parents=True, exist_ok=True)

    pkg_logger = logging.getLogger("gpxflyover")
    handler = logging.FileHandler(paths.log_path, encoding="utf-8")
    old_level = pkg_logger.level
    if pkg_logger.getEffectiveLevel() > logging.INFO:
        pkg_logger.setLevel(logging.INFO)
    pkg_logger.addHandler(handler)
    try:
        return _render_run(
            gpx_path,
            out_path,
            cfg,
            paths=paths,
            scene_hash_value=hsh,
            photo_paths=photo_paths,
            size=(width, height),
            encoder=encoder,
            renderer_factory=renderer_factory,
            resume=resume,
            clean_frames=clean_frames,
            on_progress=on_progress,
        )
    finally:
        pkg_logger.removeHandler(handler)
        handler.close()
        pkg_logger.setLevel(old_level)


def _render_run(
    gpx_path: Path,
    out_path: Path,
    cfg: AppConfig,
    *,
    paths: RunPaths,
    scene_hash_value: str,
    photo_paths: list[Path],
    size: tuple[int, int],
    encoder: VideoEncoder,
    renderer_factory: RendererFactory | None,
    resume: bool,
    clean_frames: bool,
    on_progress: _ProgressFn,
) -> Path:
    width, height = size
    ext = cfg.video.frame_ext
    _progress(on_progress, "prepare", 0, 1)
    stored = _read_stored_labels(paths) if resume else []
    if stored:
        # Reuse the labels the frames were rendered with: no Overpass request, so an outage cannot change the frames.
        prepared = prepare(gpx_path, cfg, fetch_labels=False)
        prepared.labels = stored
        logger.info("using the %d place labels stored with the frames (no Overpass request)", len(stored))
    else:
        prepared = prepare(gpx_path, cfg)
    _progress(on_progress, "prepare", 1, 1)
    n_frames = prepared.timeline.n_frames
    _check_provider(cfg, prepared)
    lighting = _effective_lighting(cfg.lighting, prepared)

    if not resume:
        _delete_frame_files(paths)
        paths.camera_path.unlink(missing_ok=True)
        _labels_path(paths).unlink(missing_ok=True)
        paths.manifest_path.unlink(missing_ok=True)

    labels_digest = _labels_digest(prepared.labels)
    prior = read_manifest(paths)
    if "labels_digest" in prior and prior["labels_digest"] != labels_digest:
        # Frames drawn with other labels must not survive; camera.json stays (labels do not change the camera plan).
        logger.info(
            "place labels changed since the frames were rendered (%s → %d labels); rendering all frames again",
            prior.get("labels_count", "?"),
            len(prepared.labels),
        )
        _delete_frame_files(paths)
        prior = {**prior, "incomplete_frames": []}
    _write_json_atomic(_labels_path(paths), [asdict(lab) for lab in prepared.labels])
    prior_incomplete = {int(i) for i in prior.get("incomplete_frames", []) if 0 <= int(i) < n_frames}
    todo = sorted(set(missing_frames(paths, n_frames, ext)) | prior_incomplete)

    manifest: dict[str, Any] = dict(prior)
    manifest.update(
        {
            "version": 1,
            "gpx_path": str(gpx_path.resolve()),
            "scene_hash": scene_hash_value,
            "config": cfg.model_dump(mode="json"),
            "photo_paths": [str(p.resolve()) for p in photo_paths],
            "width": width,
            "height": height,
            "fps": cfg.video.fps,
            "n_frames": n_frames,
            "frame_ext": ext,
            "backend": cfg.renderer.backend,
            "provider": cfg.renderer.provider,
            "status": "rendering",
            "incomplete_frames": sorted(prior_incomplete),
            "lighting_mode_used": lighting.mode,
            "labels_digest": labels_digest,
            "labels_count": len(prepared.labels),
        }
    )
    for key, default in (
        ("attribution", []),
        ("webgl", None),
        ("render_stats", _stats_summary([], 0.0)),
        ("outputs", []),
    ):
        manifest.setdefault(key, default)
    write_manifest(paths, manifest)

    if todo:
        _render_frames(
            prepared,
            cfg,
            paths=paths,
            scene_hash_value=scene_hash_value,
            todo=todo,
            prior_incomplete=prior_incomplete,
            lighting=lighting,
            manifest=manifest,
            size=(width, height),
            renderer_factory=renderer_factory,
            resume=resume,
            on_progress=on_progress,
        )
    else:
        logger.info("all frames present in %s", paths.frames_dir)

    manifest["status"] = "frames_done"
    write_manifest(paths, manifest)

    out, encoder = _compose_and_encode(paths, prepared, cfg, out_path, width, height, on_progress, encoder)
    manifest["status"] = "encoded"
    _record_output(manifest, out, encoder)
    write_manifest(paths, manifest)
    if clean_frames:
        shutil.rmtree(paths.frames_dir, ignore_errors=True)
    return out


def _render_frames(
    prepared: Prepared,
    cfg: AppConfig,
    *,
    paths: RunPaths,
    scene_hash_value: str,
    todo: list[int],
    prior_incomplete: set[int],
    lighting: LightingConfig,
    manifest: dict[str, Any],
    size: tuple[int, int],
    renderer_factory: RendererFactory | None,
    resume: bool,
    on_progress: _ProgressFn,
) -> None:
    """Open the renderer, render every frame in todo, repair incomplete tiles, and keep the manifest current.

    The manifest is saved in ``finally``; a renderer failure becomes PipelineError naming the frame.
    """
    width, height = size
    ext = cfg.video.frame_ext
    n_frames = prepared.timeline.n_frames
    factory = renderer_factory or make_renderer
    incomplete = set(prior_incomplete)
    stats: list[RenderStats] = []
    repair_needed: list[int] = []
    started = time.perf_counter()
    current = todo[0]

    def checkpoint() -> None:
        manifest["incomplete_frames"] = sorted(incomplete)
        manifest["render_stats"] = _stats_summary(stats, time.perf_counter() - started)
        write_manifest(paths, manifest)

    try:
        with factory(cfg, width, height, cfg.work_dir / "cache") as renderer:
            _progress(on_progress, "scene", 0, 1)
            scene = build_scene(prepared, renderer, cfg)
            renderer.load_scene(scene)
            _progress(on_progress, "scene", 1, 1)
            marker_h = np.interp(prepared.timeline.track_time_s, prepared.track.t, scene.height_m)
            athlete_h = marker_h if cfg.track_style.altitude == "gps" else None
            poses = _camera_poses(
                paths, prepared, renderer, cfg, width, height, scene_hash_value, resume, on_progress, athlete_h
            )

            already = n_frames - len(todo)
            for done, f in enumerate(todo, start=1):
                current = f
                stat = renderer.render_frame(
                    _frame_spec(prepared, f, poses, marker_h, lighting), frame_path(paths, f, ext)
                )
                stats.append(stat)
                if stat.complete:
                    incomplete.discard(f)
                else:
                    incomplete.add(f)
                    repair_needed.append(f)
                if done % _CHECKPOINT_EVERY == 0:
                    checkpoint()
                _progress(on_progress, "render", already + done, n_frames)

            for k, f in enumerate(repair_needed, start=1):
                current = f
                stat = renderer.render_frame(
                    _frame_spec(prepared, f, poses, marker_h, lighting), frame_path(paths, f, ext)
                )
                stats.append(stat)
                if stat.complete:
                    incomplete.discard(f)
                _progress(on_progress, "repair", k, len(repair_needed))

            if incomplete:
                logger.warning("%d frame(s) still have incomplete tiles: %s", len(incomplete), sorted(incomplete))
            manifest["attribution"] = list(renderer.attribution())
            webgl_info = getattr(renderer, "webgl_info", None)
            manifest["webgl"] = webgl_info() if callable(webgl_info) else None
    except Exception as exc:  # KeyboardInterrupt is not an Exception and propagates unchanged
        raise PipelineError(f"rendering failed at frame {current}: {exc}") from exc
    finally:
        checkpoint()


def render_still(
    gpx_path: Path, out_png: Path, cfg: AppConfig, at: float, *, renderer_factory: RendererFactory | None = None
) -> Path:
    """Render the frame at fraction ``at`` (0..1 of the video) to a PNG with the HUD. Touches no run directory."""
    if not 0.0 <= at <= 1.0:
        raise ValueError(f"at must be a fraction between 0 and 1, got {at}")
    prepared = prepare(Path(gpx_path), cfg)
    width, height = cfg.video.size()
    n_frames = prepared.timeline.n_frames
    f = int(round(at * (n_frames - 1)))
    _check_provider(cfg, prepared)
    lighting = _effective_lighting(cfg.lighting, prepared)
    factory = renderer_factory or make_renderer

    with tempfile.TemporaryDirectory() as tmp:
        frame_file = Path(tmp) / "still.png"
        with factory(cfg, width, height, cfg.work_dir / "cache") as renderer:
            scene = build_scene(prepared, renderer, cfg)
            renderer.load_scene(scene)
            marker_h = np.interp(prepared.timeline.track_time_s, prepared.track.t, scene.height_m)
            athlete_h = marker_h if cfg.track_style.altitude == "gps" else None
            poses = _camera_poses(None, prepared, renderer, cfg, width, height, "", False, None, athlete_h)
            renderer.render_frame(_frame_spec(prepared, f, poses, marker_h, lighting), frame_file)
        with Image.open(frame_file) as im:
            image = im.convert("RGB")

    compositor = _hud_compositor(prepared, cfg, width, height)
    if compositor is not None:
        image = compositor.composite(image, prepared.frames[f])
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    image.save(out_png)
    return out_png


def recompose(
    run_dir: Path,
    out_path: Path,
    cfg: AppConfig | None = None,
    *,
    on_progress: Callable[[str, int, int], None] | None = None,
) -> Path:
    """Re-run the HUD compose and encode from the frames of a finished run. Never opens a renderer.

    Only HUD and encoding settings may differ from the run's config; scene settings must match.
    """
    paths = paths_for_root(Path(run_dir))
    manifest = read_manifest(paths)
    if "config" not in manifest or "gpx_path" not in manifest:
        raise PipelineError("not a gpxflyover run directory")
    try:
        base = AppConfig.model_validate(manifest["config"])
    except ValueError as exc:
        raise PipelineError(f"run directory has an invalid config: {exc}") from exc
    use = cfg if cfg is not None else base
    encoder = video_encoder(use, Path(out_path))

    new_scene, old_scene = scene_config(use), scene_config(base)
    if new_scene != old_scene:
        differing = [name for name in SCENE_SECTIONS if new_scene[name] != old_scene[name]]
        raise PipelineError(f"scene settings differ from the rendered run ({', '.join(differing)}); run render instead")
    gpx = Path(manifest["gpx_path"])
    if not gpx.is_file():
        raise PipelineError(f"the GPX file of this run is missing: {gpx}")

    _progress(on_progress, "prepare", 0, 1)
    prepared = prepare(gpx, use, fetch_labels=False)
    _progress(on_progress, "prepare", 1, 1)
    if prepared.timeline.n_frames != manifest.get("n_frames"):
        raise PipelineError(
            f"frame count changed ({prepared.timeline.n_frames} != {manifest.get('n_frames')}); run render instead"
        )
    width, height = use.video.size()
    out, encoder = _compose_and_encode(paths, prepared, use, Path(out_path), width, height, on_progress, encoder)
    _record_output(manifest, out, encoder)
    write_manifest(paths, manifest)
    return out
