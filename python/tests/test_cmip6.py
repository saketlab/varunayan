"""Mocked unit tests for Copernicus CDS CMIP6 support (no network/credentials)."""

from __future__ import annotations

import json
import os
import threading
import zipfile
from pathlib import Path
from typing import Any, List, Optional, Sequence
from unittest.mock import patch

import netCDF4
import numpy as np
import pytest

import varunayan
from varunayan._geo_utils import NETCDF_LOCK
from varunayan.cmip6 import (
    _build_cmip6_request,
    _parse_cf_time,
    _validate_inputs,
    cmip6_bbox,
    cmip6_geojson,
    cmip6_point,
    list_cmip6_experiments,
    list_cmip6_models,
    list_cmip6_variables,
)


def _write_cmip6_zip(
    zip_path: str,
    var_name: str = "tas",
    units: str = "K",
    lons: Sequence[float] = (70.0, 75.0, 290.0),
    lats: Sequence[float] = (15.0, 20.0),
    time_vals: Sequence[float] = (15.0, 45.0),
    time_units: str = "days since 2050-01-01",
    calendar: str = "360_day",
    fill_value: float = 300.15,
    plev: Optional[Sequence[float]] = None,
    include_time: bool = True,
) -> str:
    nc_path = zip_path + ".tmp.nc"
    ds = netCDF4.Dataset(nc_path, "w")
    try:
        ds.createDimension("lat", len(lats))
        ds.createDimension("lon", len(lons))
        v_lat = ds.createVariable("lat", "f8", ("lat",))
        v_lon = ds.createVariable("lon", "f8", ("lon",))
        v_lat[:] = lats
        v_lon[:] = lons

        dims: List[str] = []
        shape: List[int] = []
        if include_time:
            ds.createDimension("time", len(time_vals))
            v_time = ds.createVariable("time", "f8", ("time",))
            v_time.units = time_units
            v_time.calendar = calendar
            v_time[:] = time_vals
            dims.append("time")
            shape.append(len(time_vals))
        if plev is not None:
            ds.createDimension("plev", len(plev))
            v_plev = ds.createVariable("plev", "f8", ("plev",))
            v_plev.units = "Pa"
            v_plev[:] = plev
            dims.append("plev")
            shape.append(len(plev))
        dims.extend(["lat", "lon"])
        shape.extend([len(lats), len(lons)])

        v_data = ds.createVariable(var_name, "f8", tuple(dims), fill_value=1e20)
        v_data.units = units
        v_data[:] = np.full(tuple(shape), fill_value, dtype=float)
    finally:
        ds.close()

    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.write(nc_path, arcname=f"{var_name}_test.nc")
    os.unlink(nc_path)
    return zip_path


def _make_cmip6_zip(*args: Any, **kwargs: Any) -> None:
    # fake downloads run in threads
    with NETCDF_LOCK:
        _write_cmip6_zip(*args, **kwargs)


def test_cmip6_catalogs_and_exports() -> None:
    assert hasattr(varunayan, "cmip6_bbox")
    assert hasattr(varunayan, "cmip6_geojson")
    assert hasattr(varunayan, "cmip6_point")

    vdf = list_cmip6_variables()
    assert len(vdf) == 51
    assert list(vdf.columns) == [
        "variable",
        "cmip6_name",
        "description",
        "raw_unit",
        "unit",
        "requires_level",
        "temporal_resolution",
        "era5_equivalent",
    ]
    assert int(vdf["requires_level"].sum()) == 6
    tas_row = vdf[vdf["variable"] == "near_surface_air_temperature"].iloc[0]
    assert tas_row["cmip6_name"] == "tas"
    assert tas_row["unit"] == "°C"

    mdf = list_cmip6_models()
    assert len(mdf) == 58
    assert list(mdf.columns) == ["model", "label", "country"]
    assert {"cnrm_cm6_1", "ipsl_cm6a_lr", "iitm_esm", "ukesm1_0_ll"}.issubset(
        set(mdf["model"])
    )

    edf = list_cmip6_experiments()
    assert len(edf) == 9
    assert list(edf.columns) == [
        "experiment",
        "label",
        "start_year",
        "end_year",
        "description",
    ]
    assert {"historical", "ssp2_4_5", "ssp5_8_5"}.issubset(set(edf["experiment"]))


def test_cmip6_validation_errors() -> None:
    with pytest.raises(ValueError, match="Invalid CMIP6 variable"):
        _validate_inputs(
            "bad_var", "ssp2_4_5", "cnrm_cm6_1", 2040, 2045, "monthly", None, None
        )
    with pytest.raises(ValueError, match="Invalid CMIP6 experiment"):
        _validate_inputs(
            "near_surface_air_temperature",
            "rcp85",
            "cnrm_cm6_1",
            2040,
            2045,
            "monthly",
            None,
            None,
        )
    with pytest.raises(ValueError, match="Invalid CMIP6 model"):
        _validate_inputs(
            "near_surface_air_temperature",
            "ssp2_4_5",
            "fake_gcm",
            2040,
            2045,
            "monthly",
            None,
            None,
        )
    with pytest.raises(ValueError, match="Invalid temporal_resolution"):
        _validate_inputs(
            "near_surface_air_temperature",
            "ssp2_4_5",
            "cnrm_cm6_1",
            2040,
            2045,
            "hourly",
            None,
            None,
        )
    with pytest.raises(ValueError, match="does not support temporal_resolution"):
        _validate_inputs(
            "surface_altitude",
            "historical",
            "cnrm_cm6_1",
            2000,
            2005,
            "monthly",
            None,
            None,
        )
    with pytest.raises(ValueError, match="start_year and end_year"):
        _validate_inputs(
            "near_surface_air_temperature",
            "ssp2_4_5",
            "cnrm_cm6_1",
            None,
            2045,
            "monthly",
            None,
            None,
        )
    with pytest.raises(ValueError, match="start_year must be <= end_year"):
        _validate_inputs(
            "near_surface_air_temperature",
            "ssp2_4_5",
            "cnrm_cm6_1",
            2050,
            2040,
            "monthly",
            None,
            None,
        )
    with pytest.raises(ValueError, match="require the `levels`"):
        _validate_inputs(
            "air_temperature",
            "ssp2_4_5",
            "cnrm_cm6_1",
            2040,
            2045,
            "monthly",
            None,
            None,
        )
    with pytest.raises(ValueError, match="Invalid CMIP6 pressure level"):
        _validate_inputs(
            "air_temperature",
            "ssp2_4_5",
            "cnrm_cm6_1",
            2040,
            2045,
            "monthly",
            None,
            ["999"],
        )


def test_cmip6_request_payload() -> None:
    req = _build_cmip6_request(
        variable="near_surface_air_temperature",
        experiment="ssp2_4_5",
        model="cnrm_cm6_1",
        temporal_resolution="monthly",
        years=[2040, 2041],
        months=[1, 6],
        levels=["850"],
        area=[35.0, 68.0, 8.0, 97.0],
    )
    assert req == {
        "temporal_resolution": "monthly",
        "experiment": "ssp2_4_5",
        "variable": "near_surface_air_temperature",
        "model": "cnrm_cm6_1",
        "year": ["2040", "2041"],
        "month": ["01", "06"],
        "area": [35.0, 68.0, 8.0, 97.0],
    }

    req_pl = _build_cmip6_request(
        variable="air_temperature",
        experiment="ssp5_8_5",
        model="ipsl_cm6a_lr",
        temporal_resolution="daily",
        years=[2050],
        months=[5],
        levels=["850", "500"],
    )
    assert req_pl["level"] == ["850", "500"]

    req_fx = _build_cmip6_request(
        variable="surface_altitude",
        experiment="historical",
        model="cnrm_cm6_1",
        temporal_resolution="fixed",
    )
    assert "year" not in req_fx
    assert "month" not in req_fx


def test_cf_calendar_parser() -> None:
    _, _, _, d360 = _parse_cf_time(
        np.array([0, 59, 360]), "days since 2050-01-01 00:00:00", "360_day"
    )
    assert d360 == ["2050-01-01", "2050-02-30", "2051-01-01"]

    _, _, _, dnl = _parse_cf_time(
        np.array([58, 59, 365]), "days since 2024-01-01", "noleap"
    )
    assert dnl == ["2024-02-28", "2024-03-01", "2025-01-01"]

    _, _, _, dstd = _parse_cf_time(
        np.array([58, 59, 60]), "days since 2024-01-01", "proleptic_gregorian"
    )
    assert dstd == ["2024-02-28", "2024-02-29", "2024-03-01"]

    yr, mo, _, _ = _parse_cf_time(
        np.array([0, 1, 12]), "months since 2050-01-01", "standard"
    )
    assert yr.tolist() == [2050, 2050, 2051]
    assert mo.tolist() == [1, 2, 1]

    # expected dates from cftime; R has the same cases
    for calendar, dates in {
        "standard": ["1582-10-04", "1582-10-15", "1917-07-14"],
        "julian": ["1582-10-04", "1582-10-05", "1917-07-01"],
        "proleptic_gregorian": ["1582-10-16", "1582-10-17", "1917-07-16"],
    }.items():
        days = np.array([577736, 577737, 700000])
        assert _parse_cf_time(days, "days since 0001-01-01", calendar)[3] == dates
    assert _parse_cf_time(np.array([47.5]), "hours since 1850-01-01 00:30", "")[3] == [
        "1850-01-03"
    ]
    with pytest.raises(ValueError, match="Unsupported CF time units"):
        _parse_cf_time(np.array([1.0]), "fortnights since 1850-01-01")


def test_requests_run_at_once_and_keep_their_order(tmp_path: Path) -> None:
    # a sequential loop would time out here
    barrier = threading.Barrier(3, timeout=10)
    kelvin = {"ssp1_2_6": 280.15, "ssp2_4_5": 290.15, "ssp5_8_5": 300.15}

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        def retrieve(self, dataset: str, request: dict[str, Any], target: str) -> None:
            barrier.wait()
            _make_cmip6_zip(
                target,
                var_name="tas",
                units="K",
                fill_value=kelvin[request["experiment"]],
            )

    with (
        patch("varunayan.cache.get_cache_dir", return_value=tmp_path),
        patch("varunayan.cmip6.cdsapi.Client", FakeClient),
        patch("varunayan.cmip6.CDS_WORKERS", 3),
    ):
        df = cmip6_bbox(
            "near_surface_air_temperature",
            list(kelvin),
            "cnrm_cm6_1",
            2050,
            2050,
            north=25.0,
            south=10.0,
            east=80.0,
            west=65.0,
            months=[1, 2],
        )
    assert df["experiment"].unique().tolist() == list(kelvin)
    means = df.groupby("experiment")["value"].mean()
    np.testing.assert_allclose(means[list(kelvin)], [7, 17, 27], atol=1e-4)
    assert not list(tmp_path.rglob("*.part"))


def test_cmip6_bbox_wrapping_units_and_cache(tmp_path: Path) -> None:
    calls = 0

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        def retrieve(self, dataset: str, request: dict[str, Any], target: str) -> None:
            nonlocal calls
            calls += 1
            assert dataset == "projections-cmip6"
            if request["variable"] == "precipitation":
                _make_cmip6_zip(
                    target,
                    var_name="pr",
                    units="kg m-2 s-1",
                    fill_value=1e-4,
                )
            else:
                _make_cmip6_zip(
                    target,
                    var_name="tas",
                    units="K",
                    fill_value=300.15,
                )

    with (
        patch("varunayan.cache.get_cache_dir", return_value=tmp_path),
        patch("varunayan.cmip6.cdsapi.Client", FakeClient),
    ):
        df = cmip6_bbox(
            variables=["near_surface_air_temperature", "precipitation"],
            experiment="ssp2_4_5",
            model="cnrm_cm6_1",
            start_year=2050,
            end_year=2050,
            north=25.0,
            south=10.0,
            east=80.0,
            west=65.0,
            months=[1, 2],
            use_cache=True,
        )
        assert calls == 2
        assert len(df) == 16
        assert set(df["longitude"].unique()) == {70.0, 75.0}
        tas_vals = df.loc[
            df["variable"] == "near_surface_air_temperature", "value"
        ].to_numpy()
        pr = df[df["variable"] == "precipitation"]
        np.testing.assert_allclose(tas_vals, 27.0, atol=1e-6)
        # 8.64 mm/day: monthly totals by default (31 days in Jan, 28 in Feb 2050).
        days = pr["month"].map({1: 31, 2: 28}).to_numpy()
        np.testing.assert_allclose(pr["value"].to_numpy(), 8.64 * days, atol=1e-6)

        df2 = cmip6_bbox(
            variables=["near_surface_air_temperature", "precipitation"],
            experiment="ssp2_4_5",
            model="cnrm_cm6_1",
            start_year=2050,
            end_year=2050,
            north=25.0,
            south=10.0,
            east=80.0,
            west=65.0,
            months=[1, 2],
            use_cache=True,
            accumulation="daily_mean",
        )
        assert calls == 2
        assert len(df2) == len(df)
        pr2 = df2.loc[df2["variable"] == "precipitation", "value"].to_numpy()
        np.testing.assert_allclose(pr2, 8.64, atol=1e-6)


def test_cmip6_point_pressure_level_and_fixed(tmp_path: Path) -> None:
    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        def retrieve(self, dataset: str, request: dict[str, Any], target: str) -> None:
            if request["temporal_resolution"] == "fixed":
                _make_cmip6_zip(
                    target,
                    var_name="orog",
                    units="m",
                    lons=(72.0, 74.0),
                    lats=(18.0, 20.0),
                    fill_value=150.0,
                    include_time=False,
                )
            else:
                _make_cmip6_zip(
                    target,
                    var_name="ta",
                    units="K",
                    lons=(72.0, 74.0),
                    lats=(18.0, 20.0),
                    plev=(85000.0, 50000.0),
                    time_vals=(0.0, 1.0),
                    time_units="days since 2050-05-01",
                    calendar="noleap",
                    fill_value=283.15,
                )

    with (
        patch("varunayan.cache.get_cache_dir", return_value=tmp_path),
        patch("varunayan.cmip6.cdsapi.Client", FakeClient),
    ):
        df_pl = cmip6_point(
            variables="air_temperature",
            experiment="ssp5_8_5",
            model="ipsl_cm6a_lr",
            start_year=2050,
            end_year=2050,
            latitude=19.8,
            longitude=72.1,
            temporal_resolution="daily",
            months=[5],
            levels=["850", "500"],
            use_cache=False,
        )
        assert (df_pl["latitude"] == 20.0).all()
        assert (df_pl["longitude"] == 72.0).all()
        assert sorted(df_pl["level"].unique()) == ["500", "850"]
        assert sorted(df_pl["date"].unique()) == ["2050-05-01", "2050-05-02"]
        np.testing.assert_allclose(df_pl["value"].to_numpy(), 10.0, atol=1e-6)

        df_fx = cmip6_point(
            variables="surface_altitude",
            experiment="historical",
            model="cnrm_cm6_1",
            start_year=None,
            end_year=None,
            latitude=18.1,
            longitude=72.1,
            temporal_resolution="fixed",
            use_cache=False,
        )
        assert len(df_fx) == 1
        assert df_fx["value"].iloc[0] == 150.0
        assert "year" not in df_fx.columns


def test_cmip6_geojson(tmp_path: Path) -> None:
    geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [69.0, 14.0],
                            [73.0, 14.0],
                            [73.0, 18.0],
                            [69.0, 18.0],
                            [69.0, 14.0],
                        ]
                    ],
                },
            }
        ],
    }
    geo_path = tmp_path / "poly.geojson"
    geo_path.write_text(json.dumps(geojson))

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        def retrieve(self, dataset: str, request: dict[str, Any], target: str) -> None:
            _make_cmip6_zip(
                target,
                var_name="tas",
                units="K",
                lons=(70.0, 75.0),
                lats=(15.0, 20.0),
                time_vals=(15.0,),
                time_units="days since 2050-01-01",
                calendar="standard",
                fill_value=298.15,
            )

    with (
        patch("varunayan.cache.get_cache_dir", return_value=tmp_path),
        patch("varunayan.cmip6.cdsapi.Client", FakeClient),
    ):
        df = cmip6_geojson(
            variables="near_surface_air_temperature",
            experiment="ssp2_4_5",
            model="cnrm_cm6_1",
            start_year=2050,
            end_year=2050,
            geojson_file=str(geo_path),
            months=[1],
            use_cache=False,
        )
        assert len(df) == 1
        assert df["latitude"].iloc[0] == 15.0
        assert df["longitude"].iloc[0] == 70.0
        np.testing.assert_allclose(df["value"].iloc[0], 25.0, atol=1e-6)
