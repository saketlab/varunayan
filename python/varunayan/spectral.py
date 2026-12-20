"""Spectral vegetation and built-up indices (NDVI, NDBI, EVI)."""

from __future__ import annotations

from typing import Union, overload

import numpy as np
import pandas as pd

NumericInput = Union[float, np.ndarray, pd.Series]


def _safe_ratio(
    num: np.ndarray, denom: np.ndarray, *, scalar: bool
) -> Union[float, np.ndarray]:
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(denom == 0, np.nan, num / denom)
    if scalar:
        return float(out)
    result: np.ndarray = np.asarray(out, dtype=float)
    return result


def _normalized_difference(
    a: NumericInput, b: NumericInput
) -> Union[float, np.ndarray]:
    scalar = bool(np.isscalar(a) and np.isscalar(b))
    a_arr = np.asarray(a, dtype=float)
    b_arr = np.asarray(b, dtype=float)
    return _safe_ratio(a_arr - b_arr, a_arr + b_arr, scalar=scalar)


@overload
def ndvi(nir: float, red: float) -> float: ...


@overload
def ndvi(nir: NumericInput, red: NumericInput) -> Union[float, np.ndarray]: ...


def ndvi(nir: NumericInput, red: NumericInput) -> Union[float, np.ndarray]:
    """Normalized Difference Vegetation Index.

    Computes ``NDVI = (NIR - Red) / (NIR + Red)`` from surface reflectance,
    e.g. Landsat 8-9 bands 5 and 4, Sentinel-2 bands 8 and 4, or MODIS bands
    2 and 1.

    Args:
        nir: Near-infrared reflectance (scalar, NumPy array, or pandas Series).
        red: Red reflectance (scalar, NumPy array, or pandas Series).

    Returns:
        NDVI in the range ``[-1, 1]`` as a ``float`` if all inputs are scalar,
        otherwise a ``numpy.ndarray``. Zero denominators return ``nan``.

    References:
        Tucker, C.J. (1979). Red and photographic infrared linear combinations
        for monitoring vegetation. *Remote Sensing of Environment*, 8(2),
        127-150.
    """
    return _normalized_difference(nir, red)


@overload
def ndbi(swir: float, nir: float) -> float: ...


@overload
def ndbi(swir: NumericInput, nir: NumericInput) -> Union[float, np.ndarray]: ...


def ndbi(swir: NumericInput, nir: NumericInput) -> Union[float, np.ndarray]:
    """Normalized Difference Built-up Index.

    Computes ``NDBI = (SWIR - NIR) / (SWIR + NIR)`` from surface reflectance,
    using the 1.55-1.75 um shortwave infrared band (e.g. Landsat 8-9 bands 6
    and 5, Sentinel-2 bands 11 and 8, or MODIS MIR and NIR bands). Positive
    values indicate built-up or bare surfaces.

    Args:
        swir: Shortwave infrared reflectance (scalar, NumPy array, or pandas
            Series).
        nir: Near-infrared reflectance (scalar, NumPy array, or pandas Series).

    Returns:
        NDBI in the range ``[-1, 1]`` as a ``float`` if all inputs are scalar,
        otherwise a ``numpy.ndarray``. Zero denominators return ``nan``.

    References:
        Zha, Y., Gao, J. & Ni, S. (2003). Use of normalized difference
        built-up index in automatically mapping urban areas from TM imagery.
        *International Journal of Remote Sensing*, 24(3), 583-594.
    """
    return _normalized_difference(swir, nir)


@overload
def evi(
    nir: float,
    red: float,
    blue: float,
    g: float = 2.5,
    c1: float = 6.0,
    c2: float = 7.5,
    l: float = 1.0,
) -> float: ...


@overload
def evi(
    nir: NumericInput,
    red: NumericInput,
    blue: NumericInput,
    g: float = 2.5,
    c1: float = 6.0,
    c2: float = 7.5,
    l: float = 1.0,
) -> Union[float, np.ndarray]: ...


def evi(
    nir: NumericInput,
    red: NumericInput,
    blue: NumericInput,
    g: float = 2.5,
    c1: float = 6.0,
    c2: float = 7.5,
    l: float = 1.0,
) -> Union[float, np.ndarray]:
    """Enhanced Vegetation Index (Huete et al., 2002).

    Computes ``EVI = G * (NIR - Red) / (NIR + C1 * Red - C2 * Blue + L)`` from
    surface reflectance, reducing canopy background and atmospheric aerosol
    effects compared with NDVI.

    Args:
        nir: Near-infrared reflectance (scalar, NumPy array, or pandas Series).
        red: Red reflectance (scalar, NumPy array, or pandas Series).
        blue: Blue reflectance (scalar, NumPy array, or pandas Series).
        g: Gain factor (default ``2.5``).
        c1: Aerosol resistance coefficient for the red band (default ``6.0``).
        c2: Aerosol resistance coefficient for the blue band (default ``7.5``).
        l: Canopy background adjustment factor (default ``1.0``).

    Returns:
        EVI values as a ``float`` if all inputs are scalar, otherwise a
        ``numpy.ndarray``. Zero denominators return ``nan``.

    References:
        Huete, A., Didan, K., Miura, T., Rodriguez, E.P., Gao, X. & Ferreira,
        L.G. (2002). Overview of the radiometric and biophysical performance
        of the MODIS vegetation indices. *Remote Sensing of Environment*,
        83(1-2), 195-213.
    """
    scalar = bool(np.isscalar(nir) and np.isscalar(red) and np.isscalar(blue))
    nir_arr = np.asarray(nir, dtype=float)
    red_arr = np.asarray(red, dtype=float)
    blue_arr = np.asarray(blue, dtype=float)
    num = g * (nir_arr - red_arr)
    denom = nir_arr + c1 * red_arr - c2 * blue_arr + l
    return _safe_ratio(num, denom, scalar=scalar)
