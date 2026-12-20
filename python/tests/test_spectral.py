"""Tests for spectral vegetation and built-up indices (NDVI, NDBI, EVI)."""

import math

import numpy as np
import pandas as pd
import pytest

import varunayan
from varunayan.spectral import evi, ndbi, ndvi


def test_spectral_exported_in_all() -> None:
    for name in ("ndvi", "ndbi", "evi"):
        assert name in varunayan.__all__
        assert hasattr(varunayan, name)


def test_ndvi_scalar_array_series() -> None:
    val = ndvi(0.45, 0.08)
    assert isinstance(val, float)
    assert val == pytest.approx((0.45 - 0.08) / (0.45 + 0.08))

    arr = ndvi(np.array([0.45, 0.20, 0.0]), np.array([0.08, 0.20, 0.0]))
    assert isinstance(arr, np.ndarray)
    assert arr[0] == pytest.approx(0.37 / 0.53)
    assert arr[1] == pytest.approx(0.0)
    assert math.isnan(arr[2])

    ser = ndvi(pd.Series([0.5, 0.1]), pd.Series([0.1, 0.3]))
    assert isinstance(ser, np.ndarray)
    np.testing.assert_allclose(ser, [0.4 / 0.6, -0.2 / 0.4])

    grid = ndvi(np.array([[0.4, 0.2], [0.0, 0.5]]), np.array([[0.1, 0.2], [0.0, 0.1]]))
    assert isinstance(grid, np.ndarray)
    assert grid.shape == (2, 2)
    assert math.isnan(grid[1, 0])


def test_ndbi_scalar_array_series() -> None:
    val = ndbi(0.30, 0.22)
    assert isinstance(val, float)
    assert val == pytest.approx((0.30 - 0.22) / (0.30 + 0.22))

    zero = ndbi(0.0, 0.0)
    assert isinstance(zero, float)
    assert math.isnan(zero)

    arr = ndbi(pd.Series([0.30, 0.10, np.nan]), pd.Series([0.22, 0.40, 0.20]))
    assert isinstance(arr, np.ndarray)
    assert arr[0] == pytest.approx(0.08 / 0.52)
    assert arr[1] == pytest.approx(-0.30 / 0.50)
    assert math.isnan(arr[2])


def test_evi_default_custom_and_zero_denominator() -> None:
    val = evi(0.45, 0.08, 0.04)
    expected = 2.5 * (0.45 - 0.08) / (0.45 + 6.0 * 0.08 - 7.5 * 0.04 + 1.0)
    assert isinstance(val, float)
    assert val == pytest.approx(expected)

    zero_scalar = evi(0.0, 0.0, 0.0, l=0.0)
    assert isinstance(zero_scalar, float)
    assert math.isnan(zero_scalar)

    # x/0 is NaN, not Inf
    zero_nonzero_num = evi(0.5, 0.1, 0.28, g=2.5, c1=6.0, c2=7.5, l=1.0)
    assert isinstance(zero_nonzero_num, float)
    assert math.isnan(zero_nonzero_num)

    arr = evi(
        np.array([0.45, 0.50, np.nan]),
        np.array([0.08, 0.10, 0.05]),
        pd.Series([0.04, 0.28, 0.02]),
    )
    assert isinstance(arr, np.ndarray)
    assert arr[0] == pytest.approx(expected)
    assert math.isnan(arr[1])
    assert math.isnan(arr[2])

    custom = evi(np.array([0.4, 0.5]), 0.1, 0.05, g=2.0, c1=5.0, c2=6.0, l=0.5)
    assert isinstance(custom, np.ndarray)
    np.testing.assert_allclose(
        custom,
        [
            2.0 * 0.3 / (0.4 + 0.5 - 0.3 + 0.5),
            2.0 * 0.4 / (0.5 + 0.5 - 0.3 + 0.5),
        ],
    )
