"""smoothing.py stub (WP-03). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike


def gaussian_smooth(x: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian filter (sigma in samples, mode "nearest"); sigma <= 0 -> copy; NaNs filled before, restored after."""
    raise NotImplementedError("WP-03")


def gaussian_smooth_angles_deg(angles: np.ndarray, sigma: float) -> np.ndarray:
    """unwrap -> gaussian_smooth -> wrap to [0, 360)."""
    raise NotImplementedError("WP-03")


def savgol(x: np.ndarray, window: int, polyorder: int = 2, deriv: int = 0, delta: float = 1.0) -> np.ndarray:
    """Savitzky-Golay with a forgiving window (odd, <= len, >= polyorder + 2); tiny inputs fall
    back to np.gradient / copy."""
    raise NotImplementedError("WP-03")


def resample_uniform(t: np.ndarray, values: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray]:
    """Linear resampling onto arange(t[0], t[-1] + step / 2, step); returns (t_uniform, values_uniform)."""
    raise NotImplementedError("WP-03")


def fill_nan_linear(x: np.ndarray) -> np.ndarray:
    """Linear fill of NaN gaps; edges take the nearest valid value; all-NaN stays all-NaN."""
    raise NotImplementedError("WP-03")


def hysteresis_gain_loss(ele: np.ndarray, threshold_m: float) -> tuple[np.ndarray, np.ndarray]:
    """Cumulative ascent and descent (>= 0, non-decreasing, shape (N,)) with a dead band of threshold_m."""
    raise NotImplementedError("WP-03")


def rolling_max(x: np.ndarray, window: int) -> np.ndarray:
    """Centred moving maximum over `window` samples (mode "nearest")."""
    raise NotImplementedError("WP-03")


def smoothstep(x: ArrayLike) -> np.ndarray:
    """Clip to [0, 1], then 3x² - 2x³."""
    raise NotImplementedError("WP-03")
