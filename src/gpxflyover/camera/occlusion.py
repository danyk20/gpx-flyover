"""Occlusion avoidance (WP-15): raise the camera so the line of sight clears the terrain.

Units: lat/lon deg, heights m (renderer frame, from the HeightSampler only), time via fps (frames/s).
"""

from __future__ import annotations

import numpy as np

from gpxflyover.render.base import HeightSampler
from gpxflyover.smoothing import gaussian_smooth, rolling_max

_SMOOTH_S = 0.5  # gaussian sigma of the required raise, in video seconds
_WINDOW_S = 1.0  # rolling-maximum window, in video seconds


def _as_1d(name: str, values: np.ndarray) -> np.ndarray:
    arr = np.asarray(values, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError(f"{name} must be 1-D, got shape {arr.shape}")
    return arr


def avoid_occlusion(
    cam_lat: np.ndarray,
    cam_lon: np.ndarray,
    cam_h: np.ndarray,
    tgt_lat: np.ndarray,
    tgt_lon: np.ndarray,
    tgt_h: np.ndarray,
    sampler: HeightSampler,
    fps: int,
    samples: int = 6,
    margin_m: float = 15.0,
    stride: int = 3,
) -> np.ndarray:
    """Camera heights raised (smoothly) so the line of sight to the target clears the surface by margin_m.

    cam_* and tgt_* are per-frame arrays of equal length F (cam_h and tgt_h in m, renderer frame).
    The line is checked at `samples` interior points on every `stride`-th frame (plus the last frame).
    Returns cam_h plus a non-negative raise (m), so the output is never lower than the input.
    """
    cl_lat = _as_1d("cam_lat", cam_lat)
    cl_lon = _as_1d("cam_lon", cam_lon)
    ch = _as_1d("cam_h", cam_h)
    tl_lat = _as_1d("tgt_lat", tgt_lat)
    tl_lon = _as_1d("tgt_lon", tgt_lon)
    th = _as_1d("tgt_h", tgt_h)
    n_frames = ch.shape[0]
    if not (cl_lat.shape == cl_lon.shape == ch.shape == tl_lat.shape == tl_lon.shape == th.shape):
        raise ValueError("camera and target arrays must have the same length")
    if n_frames == 0:
        raise ValueError("avoid_occlusion needs at least one frame")
    if samples < 1:
        raise ValueError(f"samples must be >= 1, got {samples}")
    if stride < 1:
        raise ValueError(f"stride must be >= 1, got {stride}")
    if fps < 1:
        raise ValueError(f"fps must be >= 1, got {fps}")
    if margin_m < 0:
        raise ValueError(f"margin_m must be >= 0, got {margin_m}")

    idx = np.arange(0, n_frames, stride, dtype=np.int64)
    if idx[-1] != n_frames - 1:
        idx = np.append(idx, n_frames - 1)
    # Interior points of the line of sight: s_j = j / (samples + 1), s = 0 camera, s = 1 target.
    s = np.arange(1, samples + 1, dtype=np.float64) / (samples + 1)

    lat_line = cl_lat[idx, None] + s[None, :] * (tl_lat[idx] - cl_lat[idx])[:, None]
    lon_line = cl_lon[idx, None] + s[None, :] * (tl_lon[idx] - cl_lon[idx])[:, None]
    ground = np.asarray(sampler(lat_line.ravel(), lon_line.ravel()), dtype=np.float64).reshape(idx.shape[0], samples)
    line_h = ch[idx, None] + s[None, :] * (th[idx] - ch[idx])[:, None]

    # Raising the camera by d raises the line at s by d * (1 - s), so d must reach deficit / (1 - s).
    deficit = ground + margin_m - line_h
    need = np.maximum(np.max(deficit / (1.0 - s)[None, :], axis=1), 0.0)

    raise_m = np.interp(np.arange(n_frames, dtype=np.float64), idx.astype(np.float64), need)
    raise_m = rolling_max(raise_m, int(round(_WINDOW_S * fps)))
    raise_m = gaussian_smooth(raise_m, _SMOOTH_S * fps)
    raise_m = np.maximum(raise_m, 0.0)
    return np.asarray(np.maximum(ch + raise_m, ch), dtype=np.float64)
