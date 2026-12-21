"""Tests for gpxflyover.smoothing (WP-03)."""

from __future__ import annotations

import numpy as np
import pytest

from gpxflyover import geo, smoothing


def test_gaussian_smooth_constant_is_constant() -> None:
    out = smoothing.gaussian_smooth(np.full(50, 7.5), 3.0)
    assert np.allclose(out, 7.5)


def test_gaussian_smooth_preserves_nan_positions() -> None:
    x = np.arange(30, dtype=float)
    x[[0, 10, 11, 29]] = np.nan
    out = smoothing.gaussian_smooth(x, 2.0)
    assert np.array_equal(np.isnan(out), np.isnan(x))
    assert np.all(np.isfinite(out[~np.isnan(x)]))


def test_gaussian_smooth_all_nan_stays_nan() -> None:
    out = smoothing.gaussian_smooth(np.full(5, np.nan), 2.0)
    assert np.all(np.isnan(out))


def test_gaussian_smooth_sigma_zero_is_copy() -> None:
    x = np.array([1.0, 5.0, 2.0, 9.0])
    out = smoothing.gaussian_smooth(x, 0.0)
    assert np.array_equal(out, x)
    assert out is not x


def test_gaussian_smooth_angles_no_wrap_artefact() -> None:
    out = smoothing.gaussian_smooth_angles_deg(np.array([359.0, 1.0] * 50), 3.0)
    assert np.all(np.abs(geo.angle_diff_deg(0.0, out)) <= 2.0)
    assert np.all((out >= 0) & (out < 360))


def test_gaussian_smooth_angles_keeps_nan() -> None:
    a = np.array([10.0, np.nan, 12.0, 14.0])
    out = smoothing.gaussian_smooth_angles_deg(a, 1.0)
    assert np.isnan(out[1])
    assert np.isfinite(out[[0, 2, 3]]).all()


def test_savgol_derivative_of_linear_ramp() -> None:
    t = np.arange(200, dtype=float)
    out = smoothing.savgol(2 * t, 11, deriv=1, delta=1.0)
    assert out.shape == t.shape
    assert np.allclose(out, 2.0, atol=1e-9)


def test_savgol_tiny_input_does_not_raise() -> None:
    out = smoothing.savgol(np.array([1.0, 2.0, 4.0]), 11)
    assert out.shape == (3,)
    assert np.array_equal(out, [1.0, 2.0, 4.0])
    d1 = smoothing.savgol(np.array([1.0, 2.0, 4.0]), 11, deriv=1)
    assert np.allclose(d1, np.gradient([1.0, 2.0, 4.0]))
    d2 = smoothing.savgol(np.array([1.0, 2.0, 4.0]), 11, deriv=2)
    assert np.array_equal(d2, np.zeros(3))


def test_savgol_single_sample_deriv_one() -> None:
    assert np.array_equal(smoothing.savgol(np.array([3.0]), 5, deriv=1), [0.0])


def test_savgol_even_window_length_four_samples() -> None:
    # n == polyorder + 2 (even): no odd window fits, so the tiny-input fallback applies.
    out = smoothing.savgol(np.array([1.0, 2.0, 3.0, 4.0]), 3, polyorder=2)
    assert out.shape == (4,)


def test_resample_uniform_identity_ramp() -> None:
    t_u, v_u = smoothing.resample_uniform(np.array([0.0, 2.0, 5.0]), np.array([0.0, 2.0, 5.0]), 1.0)
    assert np.allclose(t_u, np.arange(6))
    assert np.allclose(v_u, t_u)


def test_resample_uniform_fills_nan_before_interp() -> None:
    _, v = smoothing.resample_uniform(np.array([0.0, 1.0, 2.0]), np.array([0.0, np.nan, 2.0]), 0.5)
    assert np.allclose(v, [0.0, 0.5, 1.0, 1.5, 2.0])


def test_resample_uniform_rejects_bad_step() -> None:
    with pytest.raises(ValueError):
        smoothing.resample_uniform(np.array([0.0, 1.0]), np.array([0.0, 1.0]), 0.0)


def test_fill_nan_linear() -> None:
    x = np.array([np.nan, 1.0, np.nan, np.nan, 4.0, np.nan])
    out = smoothing.fill_nan_linear(x)
    assert np.allclose(out, [1.0, 1.0, 2.0, 3.0, 4.0, 4.0])
    assert np.all(np.isnan(smoothing.fill_nan_linear(np.array([np.nan, np.nan]))))


def test_hysteresis_gain_loss_example() -> None:
    ele = np.array([0, 1, 2, 3, 4, 5, 4, 3, 2, 1, 0], dtype=float)
    gain, loss = smoothing.hysteresis_gain_loss(ele, 3.0)
    assert np.array_equal(gain, [0, 0, 0, 3, 3, 3, 3, 3, 3, 3, 3])
    assert np.all(loss[:-1] == 0)
    assert loss[-1] == 3.0


def test_hysteresis_sawtooth_below_threshold() -> None:
    ele = np.tile([0.0, 1.0], 100)
    gain, loss = smoothing.hysteresis_gain_loss(ele, 3.0)
    assert np.all(gain == 0)
    assert np.all(loss == 0)


def test_hysteresis_all_nan_is_zero() -> None:
    gain, loss = smoothing.hysteresis_gain_loss(np.full(4, np.nan), 1.0)
    assert np.array_equal(gain, np.zeros(4))
    assert np.array_equal(loss, np.zeros(4))


def test_hysteresis_non_decreasing() -> None:
    rng = np.random.default_rng(9)
    ele = np.cumsum(rng.normal(0, 1, 500))
    gain, loss = smoothing.hysteresis_gain_loss(ele, 2.0)
    assert np.all(np.diff(gain) >= 0)
    assert np.all(np.diff(loss) >= 0)
    assert np.all(gain >= 0) and np.all(loss >= 0)


def test_rolling_max_example() -> None:
    out = smoothing.rolling_max(np.array([0.0, 0.0, 5.0, 0.0, 0.0]), 3)
    assert np.array_equal(out, [0, 5, 5, 5, 0])


def test_smoothstep_example() -> None:
    out = smoothing.smoothstep(np.array([-1.0, 0.0, 0.5, 1.0, 2.0]))
    assert np.allclose(out, [0, 0, 0.5, 1, 1])


def test_smoothstep_vectorised_shape() -> None:
    x = np.linspace(-0.5, 1.5, 11)
    out = smoothing.smoothstep(x)
    assert out.shape == (11,)
    assert float(out[5]) == pytest.approx(0.5)
