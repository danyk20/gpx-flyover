"""Camera planner (WP-09): per-frame athlete positions -> smooth, terrain-aware camera poses.

Units: lat/lon deg, heights m (renderer frame, from the HeightSampler only), angles deg, time s.
Positions are smoothed in local metres (x east, y north) around the first point.
"""

from __future__ import annotations

import logging

import numpy as np

from gpxflyover.camera import occlusion
from gpxflyover.camera.rig import blend_rig, camera_position, look_angles
from gpxflyover.camera.shots import ShotContext, auto_range_m, shot_rigs
from gpxflyover.config import CameraConfig
from gpxflyover.geo import EARTH_RADIUS_M, bbox, haversine_m, local_xy_m
from gpxflyover.models import CameraPose, FrameState, RigParams, Shot, ShotType
from gpxflyover.render.base import HeightSampler
from gpxflyover.smoothing import (
    gaussian_smooth,
    gaussian_smooth_angles_deg,
    rolling_max,
    smoothstep,
)

_LOG = logging.getLogger(__name__)
_LOOK_AHEAD_M = 25.0  # heading is taken over +/- this path distance
_MIN_DISPLACEMENT_M = 1e-3  # 1 mm
_DEFAULT_FPS = 30
_SURFACE_OFFSET_M = 2.0  # the camera target sits this far above the sampled surface
_CLEARANCE_SMOOTH_S = 0.5


def _sample_grid(n: int, stride: int) -> np.ndarray:
    """Indices 0, stride, 2*stride, ... and always n - 1."""
    idx = np.arange(0, n, max(1, stride), dtype=np.int64)
    if idx[-1] != n - 1:
        idx = np.append(idx, n - 1)
    return idx


def _sampled_heights(lat: np.ndarray, lon: np.ndarray, sampler: HeightSampler, stride: int) -> np.ndarray:
    """Sampler on every `stride`-th point, linearly interpolated to all points (renderer frame, m)."""
    n = lat.shape[0]
    idx = _sample_grid(n, stride)
    heights = np.asarray(sampler(lat[idx], lon[idx]), dtype=np.float64)
    return np.interp(np.arange(n, dtype=np.float64), idx.astype(np.float64), heights)


def _to_local(lat: np.ndarray, lon: np.ndarray, lat0: float, lon0: float) -> tuple[np.ndarray, np.ndarray]:
    return local_xy_m(lat, lon, lat0, lon0)


def _from_local(x: np.ndarray, y: np.ndarray, lat0: float, lon0: float) -> tuple[np.ndarray, np.ndarray]:
    """Inverse of local_xy_m (x east, y north, m) around (lat0, lon0)."""
    lat = lat0 + np.rad2deg(y / EARTH_RADIUS_M)
    cos0 = np.cos(np.deg2rad(lat0))
    lon = lon0 + np.rad2deg(x / (EARTH_RADIUS_M * cos0))
    return lat, np.mod(lon + 180.0, 360.0) - 180.0


def _smoothed_xy(
    lat: np.ndarray, lon: np.ndarray, fps: int, cfg: CameraConfig
) -> tuple[np.ndarray, np.ndarray, float, float]:
    """Gaussian-smoothed local x/y (m) and the origin (lat0, lon0) used for them."""
    lat0 = float(lat[0])
    lon0 = float(lon[0])
    x, y = _to_local(lat, lon, lat0, lon0)
    sigma = cfg.position_smoothing_s * fps
    return gaussian_smooth(x, sigma), gaussian_smooth(y, sigma), lat0, lon0


def path_heading(
    lat: np.ndarray, lon: np.ndarray, fps: int, cfg: CameraConfig, moving: np.ndarray | None = None
) -> np.ndarray:
    """Smoothed direction of travel per frame (deg); frames that do not move keep the previous heading.

    Heading is the bearing of the path between 25 m behind and 25 m ahead of each frame, after
    gaussian smoothing of the positions (cfg.position_smoothing_s) and of the heading
    (cfg.heading_smoothing_s). Frames with a displacement below 1 mm (or with moving False)
    take the previous valid heading.
    """
    lat_a = np.asarray(lat, dtype=np.float64)
    lon_a = np.asarray(lon, dtype=np.float64)
    n = lat_a.shape[0]
    if n == 0:
        return np.zeros(0, dtype=np.float64)
    x, y, _, _ = _smoothed_xy(lat_a, lon_a, fps, cfg)
    step = np.hypot(np.diff(x), np.diff(y))
    s = np.concatenate([[0.0], np.cumsum(step)])
    ff = np.clip(np.searchsorted(s, s + _LOOK_AHEAD_M, side="left"), 0, n - 1)
    fb = np.clip(np.searchsorted(s, s - _LOOK_AHEAD_M, side="right") - 1, 0, n - 1)
    dx = x[ff] - x[fb]
    dy = y[ff] - y[fb]
    heading = np.rad2deg(np.arctan2(dx, dy))
    invalid = np.hypot(dx, dy) < _MIN_DISPLACEMENT_M
    if moving is not None:
        invalid = invalid | ~np.asarray(moving, dtype=bool)
    heading = np.where(invalid, np.nan, heading)
    heading = _fill_forward_back(heading)
    if np.all(np.isnan(heading)):
        heading = np.zeros(n, dtype=np.float64)
    return gaussian_smooth_angles_deg(heading, cfg.heading_smoothing_s * fps)


def _fill_forward_back(values: np.ndarray) -> np.ndarray:
    """Forward fill NaN gaps, then fill any leading NaN backwards; all-NaN stays NaN."""
    out = values.copy()
    valid = ~np.isnan(out)
    if not valid.any():
        return out
    idx = np.where(valid, np.arange(out.shape[0]), 0)
    np.maximum.accumulate(idx, out=idx)
    out = out[idx]
    first = int(np.argmax(valid))
    out[:first] = out[first]
    return out


def enforce_clearance(
    cam_lat: np.ndarray,
    cam_lon: np.ndarray,
    cam_h: np.ndarray,
    sampler: HeightSampler,
    min_clearance_m: float,
    fps: int,
    stride: int = 1,
) -> np.ndarray:
    """Camera heights raised (smoothly, never lowered) to stay min_clearance_m above the surface.

    The surface is sampled every `stride` frames under the camera and interpolated. The required
    height is a rolling maximum over 2 * fps + 1 samples, smoothed over 0.5 s, and never below the
    instantaneous clearance. Returns the maximum of cam_h and the requirement (m).
    """
    lat = np.asarray(cam_lat, dtype=np.float64)
    lon = np.asarray(cam_lon, dtype=np.float64)
    h = np.asarray(cam_h, dtype=np.float64)
    if min_clearance_m < 0:
        raise ValueError(f"min_clearance_m must be >= 0, got {min_clearance_m}")
    ground = _sampled_heights(lat, lon, sampler, stride)
    floor = ground + min_clearance_m
    req = rolling_max(floor, 2 * fps + 1)
    req = gaussian_smooth(req, _CLEARANCE_SMOOTH_S * fps)
    req = np.maximum(req, floor)
    return np.asarray(np.maximum(h, req))


def _validate_shots(shots: list[Shot], n_frames: int) -> None:
    """Shots must be non-empty, sorted, contiguous and cover [0, n_frames)."""
    if not shots:
        raise ValueError("shots must not be empty")
    expected = 0
    for k, shot in enumerate(shots):
        if shot.start_frame != expected:
            raise ValueError(
                f"shot {k} starts at frame {shot.start_frame}, expected {expected} (shots must be contiguous)"
            )
        if shot.end_frame <= shot.start_frame:
            raise ValueError(f"shot {k} is empty: [{shot.start_frame}, {shot.end_frame})")
        expected = shot.end_frame
    if expected != n_frames:
        raise ValueError(f"shots end at frame {expected}, but the video has {n_frames} frames")


def _video_fps(frames: list[FrameState]) -> int:
    if len(frames) < 2:
        return _DEFAULT_FPS
    dt = frames[1].video_time_s - frames[0].video_time_s
    if dt <= 0:
        raise ValueError("frames must have increasing video_time_s")
    return int(round(1.0 / dt))


def _target_extent_m(lat: np.ndarray, lon: np.ndarray) -> tuple[float, float, float]:
    """(extent_m, centre_lat, centre_lon) of the bounding box of all frames; extent = box diagonal."""
    min_lat, min_lon, max_lat, max_lon = bbox(lat, lon)
    extent = float(haversine_m(min_lat, min_lon, max_lat, max_lon))
    return extent, 0.5 * (min_lat + max_lat), 0.5 * (min_lon + max_lon)


def _blend_transition(
    prev_shot: Shot, shot: Shot, ctx: ShotContext, rigs: list[RigParams], fps: int, cfg: CameraConfig
) -> None:
    """Replace the first frames of `rigs` (shot k) with a smoothstep blend from the previous shot."""
    n = min(int(round(cfg.transition_s * fps)), len(rigs))
    for j in range(n):
        w = float(smoothstep((j + 1) / n))
        from_rig = shot_rigs(prev_shot, ctx, shot.start_frame + j, shot.start_frame + j + 1)[0]
        rigs[j] = blend_rig(from_rig, rigs[j], w)


def plan_camera(
    frames: list[FrameState],
    cfg: CameraConfig,
    sampler: HeightSampler,
    width: int,
    height: int,
    shots: list[Shot] | None = None,
    target_heights: np.ndarray | None = None,
) -> list[CameraPose]:
    """Per-frame camera poses: shots -> blended rigs -> positions -> clearance -> occlusion -> look angles.

    sampler: surface heights in the renderer frame (m). width / height in px (aspect ratio only).
    target_heights: the athlete's height per frame (renderer frame, m) when it is above the surface (flights),
    smoothed like the positions; None aims at the sampled surface + 2 m.
    Raises ValueError for empty frames, invalid shot coverage or non-increasing frame times.
    """
    n_frames = len(frames)
    if n_frames == 0:
        raise ValueError("plan_camera needs at least one frame")
    fps = _video_fps(frames)
    raw_lat = np.array([fr.lat for fr in frames], dtype=np.float64)
    raw_lon = np.array([fr.lon for fr in frames], dtype=np.float64)

    # Target: smoothed athlete position, its heading, and the surface height + 2 m (or the athlete's, flying).
    x_s, y_s, lat0, lon0 = _smoothed_xy(raw_lat, raw_lon, fps, cfg)
    tgt_lat, tgt_lon = _from_local(x_s, y_s, lat0, lon0)
    heading = path_heading(raw_lat, raw_lon, fps, cfg)
    if target_heights is None:
        target_h = _sampled_heights(tgt_lat, tgt_lon, sampler, max(1, fps // 6)) + _SURFACE_OFFSET_M
    else:
        heights = np.asarray(target_heights, dtype=np.float64)
        if heights.shape != (n_frames,):
            raise ValueError(f"target_heights must have one value per frame ({n_frames}), got shape {heights.shape}")
        target_h = gaussian_smooth(heights, cfg.position_smoothing_s * fps)

    extent_m, centre_lat, centre_lon = _target_extent_m(raw_lat, raw_lon)
    range_m = cfg.range_m if cfg.range_m is not None else auto_range_m(extent_m)
    ctx = ShotContext(
        fps=fps,
        lat=tgt_lat,
        lon=tgt_lon,
        target_h=target_h,
        heading_deg=heading,
        center_lat=centre_lat,
        center_lon=centre_lon,
        center_h=float(np.median(target_h)),
        extent_m=extent_m,
        range_m=float(range_m),
        aspect=width / height,
        cfg=cfg,
    )

    if shots is None:
        mode = ShotType.CHASE if cfg.mode == "auto" else ShotType(cfg.mode)
        shots = [Shot(mode, 0, n_frames)]
    _validate_shots(shots, n_frames)

    rigs: list[RigParams] = []
    shot_of_frame: list[str] = []
    for k, shot in enumerate(shots):
        shot_rig_list = shot_rigs(shot, ctx, shot.start_frame, shot.end_frame)
        if k >= 1:
            _blend_transition(shots[k - 1], shot, ctx, shot_rig_list, fps, cfg)
        rigs.extend(shot_rig_list)
        shot_of_frame.extend([shot.type.value] * (shot.end_frame - shot.start_frame))

    positions = [camera_position(rig) for rig in rigs]
    cam_lat = np.array([p[0] for p in positions], dtype=np.float64)
    cam_lon = np.array([p[1] for p in positions], dtype=np.float64)
    cam_h = np.array([p[2] for p in positions], dtype=np.float64)
    cam_h = enforce_clearance(cam_lat, cam_lon, cam_h, sampler, cfg.min_clearance_m, fps, stride=max(1, fps // 6))

    if cfg.avoid_occlusion:
        tgt_lat_arr = np.array([r.target_lat for r in rigs], dtype=np.float64)
        tgt_lon_arr = np.array([r.target_lon for r in rigs], dtype=np.float64)
        tgt_h_arr = np.array([r.target_h for r in rigs], dtype=np.float64)
        try:
            cam_h = occlusion.avoid_occlusion(
                cam_lat, cam_lon, cam_h, tgt_lat_arr, tgt_lon_arr, tgt_h_arr, sampler, fps
            )
        except NotImplementedError:
            _LOG.debug("occlusion avoidance not available yet; skipping")

    poses: list[CameraPose] = []
    for i, rig in enumerate(rigs):
        h_deg, p_deg = look_angles(
            float(cam_lat[i]), float(cam_lon[i]), float(cam_h[i]), rig.target_lat, rig.target_lon, rig.target_h
        )
        poses.append(
            CameraPose(
                lat=float(cam_lat[i]),
                lon=float(cam_lon[i]),
                height_m=float(cam_h[i]),
                heading_deg=h_deg,
                pitch_deg=p_deg,
                roll_deg=0.0,
                fov_deg=cfg.fov_deg,
                shot=shot_of_frame[i],
            )
        )

    values = np.array([[p.lat, p.lon, p.height_m, p.heading_deg, p.pitch_deg] for p in poses], dtype=np.float64)
    if not np.all(np.isfinite(values)):
        raise RuntimeError("camera planning produced non-finite pose values")
    return poses
