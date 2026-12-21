"""Smoothing, resampling and elevation helpers (WP-03).

Inputs are sequences of samples; sigma, windows and steps are in samples unless a name says otherwise.
NaN marks unknown samples; they are filled before filtering and restored afterwards where stated.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike
from scipy import ndimage, signal


def _f(value: ArrayLike) -> np.ndarray:
    return np.array(value, dtype=np.float64)


def fill_nan_linear(x: np.ndarray) -> np.ndarray:
    """Linear fill of NaN gaps; edges take the nearest valid value; all-NaN stays all-NaN."""
    arr = _f(x)
    mask = np.isnan(arr)
    if not mask.any():
        return arr
    valid = ~mask
    if not valid.any():
        return arr
    idx = np.arange(arr.shape[0])
    arr[mask] = np.interp(idx[mask], idx[valid], arr[valid])
    return arr


def gaussian_smooth(x: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian filter (sigma in samples, mode "nearest"); sigma <= 0 -> copy; NaNs filled before, restored after."""
    arr = _f(x)
    if sigma <= 0 or arr.size == 0:
        return arr
    mask = np.isnan(arr)
    if mask.all():
        return arr
    filled = fill_nan_linear(arr)
    out = ndimage.gaussian_filter1d(filled, sigma=float(sigma), mode="nearest")
    out[mask] = np.nan
    return out


def gaussian_smooth_angles_deg(angles: np.ndarray, sigma: float) -> np.ndarray:
    """unwrap -> gaussian_smooth -> wrap to [0, 360). NaNs are kept as NaN."""
    arr = _f(angles)
    mask = np.isnan(arr)
    if mask.all():
        return arr
    filled = fill_nan_linear(arr)
    unwrapped = np.rad2deg(np.unwrap(np.deg2rad(filled)))
    smoothed = gaussian_smooth(unwrapped, sigma)
    out = np.mod(smoothed, 360.0)
    out = np.where(out >= 360.0, out - 360.0, out)
    out[mask] = np.nan
    return out


def savgol(x: np.ndarray, window: int, polyorder: int = 2, deriv: int = 0, delta: float = 1.0) -> np.ndarray:
    """Savitzky-Golay with a forgiving window (odd, <= len, >= polyorder + 2); tiny inputs fall
    back to np.gradient / copy."""
    arr = _f(x)
    n = arr.shape[0]
    min_window = polyorder + 2
    if min_window % 2 == 0:
        min_window += 1
    # Window must be odd, at most len(x) and at least polyorder + 2 (rounded up to odd).
    win = int(round(window))
    if win % 2 == 0:
        win += 1
    max_window = n if n % 2 == 1 else n - 1
    win = min(win, max_window)
    win = max(win, min_window)
    if n < min_window:
        if deriv == 0:
            return arr.copy()
        if deriv == 1:
            if n < 2:
                return np.zeros_like(arr)
            return np.asarray(np.gradient(arr, delta))
        return np.zeros_like(arr)
    return np.asarray(
        signal.savgol_filter(arr, win, polyorder, deriv=deriv, delta=delta, mode="interp"), dtype=np.float64
    )


def resample_uniform(t: np.ndarray, values: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray]:
    """Linear resampling onto arange(t[0], t[-1] + step / 2, step); returns (t_uniform, values_uniform)."""
    t_a = _f(t)
    v_a = _f(values)
    if step <= 0:
        raise ValueError(f"step must be > 0, got {step}")
    if t_a.shape != v_a.shape or t_a.ndim != 1 or t_a.size < 1:
        raise ValueError("t and values must be non-empty 1-D arrays of the same length")
    t_u = np.arange(t_a[0], t_a[-1] + step / 2, step)
    v_u = np.interp(t_u, t_a, fill_nan_linear(v_a))
    return t_u, v_u


def hysteresis_gain_loss(ele: np.ndarray, threshold_m: float) -> tuple[np.ndarray, np.ndarray]:
    """Cumulative ascent and descent (>= 0, non-decreasing, shape (N,)) with a dead band of threshold_m."""
    arr = fill_nan_linear(_f(ele))
    n = arr.shape[0]
    gain_arr = np.zeros(n, dtype=np.float64)
    loss_arr = np.zeros(n, dtype=np.float64)
    if n == 0 or np.isnan(arr).all():
        return gain_arr, loss_arr
    ref = float(arr[0])
    gain = 0.0
    loss = 0.0
    for i, e in enumerate(arr.tolist()):
        if e - ref >= threshold_m:
            gain += e - ref
            ref = e
        elif ref - e >= threshold_m:
            loss += ref - e
            ref = e
        gain_arr[i] = gain
        loss_arr[i] = loss
    return gain_arr, loss_arr


def rolling_max(x: np.ndarray, window: int) -> np.ndarray:
    """Centred moving maximum over `window` samples (mode "nearest")."""
    arr = _f(x)
    return np.asarray(ndimage.maximum_filter1d(arr, size=max(1, int(window)), mode="nearest"), dtype=np.float64)


def smoothstep(x: ArrayLike) -> np.ndarray:
    """Clip to [0, 1], then 3x² - 2x³."""
    clipped = np.clip(_f(x), 0.0, 1.0)
    return np.asarray(clipped * clipped * (3.0 - 2.0 * clipped))
