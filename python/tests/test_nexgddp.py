"""Unit tests for NASA NEX-GDDP-CMIP6 projections (offline / mocked + synthetic NetCDF)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import netCDF4
import numpy as np
import pandas as pd
import pytest

import varunayan
from varunayan import (
    list_nexgddp_models,
    list_nexgddp_scenarios,
    list_nexgddp_variables,
    nexgddp_bbox,
    nexgddp_geojson,
    nexgddp_heat_stress,
    nexgddp_point,
)
from varunayan import nexgddp as nx


def _write_synthetic_nexgddp_nc(
    path: Path,
    variable: str = "tas",
    year: int = 2050,
    n_days: int = 365,
    calendar: str = "proleptic_gregorian",
    base_val: float = 303.15,
    lats: np.ndarray | None = None,
    lons: np.ndarray | None = None,
) -> Path:
    """Synthetic annual NEX-GDDP-CMIP6 NetCDF4 file (0..360 lon)."""
    if lats is None:
        lats = np.array(
            [18.125, 18.375, 18.625, 18.875, 19.125, 19.375], dtype=np.float64
        )
    if lons is None:
        lons = np.array([72.125, 72.375, 72.625, 72.875, 73.125], dtype=np.float64)

    with netCDF4.Dataset(str(path), "w") as ds:
        ds.createDimension("time", n_days)
        ds.createDimension("lat", len(lats))
        ds.createDimension("lon", len(lons))

        tvar = ds.createVariable("time", "f8", ("time",))
        tvar.units = f"days since {year:04d}-01-01 00:00:00"
        tvar.calendar = calendar
        tvar[:] = np.arange(n_days, dtype=np.float64) + 0.5

        latv = ds.createVariable("lat", "f8", ("lat",))
        latv[:] = lats

        lonv = ds.createVariable("lon", "f8", ("lon",))
        lonv[:] = lons

        dv = ds.createVariable(variable, "f4", ("time", "lat", "lon"), fill_value=1e20)
        t_off = np.arange(n_days, dtype=np.float32)[:, None, None] * 0.01
        lat_off = np.arange(len(lats), dtype=np.float32)[None, :, None] * 0.1
        lon_off = np.arange(len(lons), dtype=np.float32)[None, None, :] * 0.05
        arr = np.float32(base_val) + t_off + lat_off + lon_off
        arr[:, 0, 0] = 1e20
        dv[:] = arr
    return path


class TestCatalogs:
    def test_variables_catalog(self) -> None:
        df = list_nexgddp_variables()
        assert len(df) == 9
        assert set(df["variable"]) == {
            "tas",
            "tasmax",
            "tasmin",
            "pr",
            "hurs",
            "huss",
            "sfcWind",
            "rsds",
            "rlds",
        }
        assert list(df.columns) == [
            "variable",
            "description",
            "raw_unit",
            "unit",
            "era5_equivalent",
        ]

    def test_scenarios_catalog(self) -> None:
        df = list_nexgddp_scenarios()
        assert len(df) == 5
        assert list(df["scenario"]) == [
            "historical",
            "ssp126",
            "ssp245",
            "ssp370",
            "ssp585",
        ]
        hist = df[df["scenario"] == "historical"].iloc[0]
        assert (hist["start_year"], hist["end_year"]) == (1950, 2014)
        ssp = df[df["scenario"] == "ssp245"].iloc[0]
        assert (ssp["start_year"], ssp["end_year"]) == (2015, 2100)

    def test_models_catalog(self) -> None:
        df = list_nexgddp_models()
        assert len(df) == 35
        assert "ACCESS-CM2" in set(df["model"])
        assert "IITM-ESM" in set(df["model"])
        assert "GFDL-CM4_gr2" in set(df["model"])
        gfdl2 = df[df["model"] == "GFDL-CM4_gr2"].iloc[0]
        assert gfdl2["file_model"] == "GFDL-CM4"
        assert gfdl2["grid_label"] == "gr2"

    def test_top_level_exports(self) -> None:
        for fn in (
            "list_nexgddp_variables",
            "list_nexgddp_models",
            "list_nexgddp_scenarios",
            "nexgddp_bbox",
            "nexgddp_geojson",
            "nexgddp_point",
            "nexgddp_heat_stress",
        ):
            assert hasattr(varunayan, fn)


class TestValidation:
    def test_normalizes_aliases_and_case(self) -> None:
        parsed = nx._validate_inputs(
            variables=["TAS", "sfcwind"],
            scenario="ssp2_4_5",
            model="access-cm2",
            start_year=2050,
            end_year=2051,
            months=[5, 6],
        )
        assert parsed["variables"] == ["tas", "sfcWind"]
        assert parsed["scenarios"] == ["ssp245"]
        assert parsed["models"] == ["ACCESS-CM2"]
        assert parsed["years"] == [2050, 2051]
        assert parsed["months"] == [5, 6]

    def test_rejects_invalid_variable(self) -> None:
        with pytest.raises(ValueError, match="Unknown NEX-GDDP-CMIP6 variable"):
            nx._validate_inputs("not_a_var", "ssp245", "ACCESS-CM2", 2050, 2050)

    def test_rejects_invalid_scenario(self) -> None:
        with pytest.raises(ValueError, match="Unknown NEX-GDDP-CMIP6 scenario"):
            nx._validate_inputs("tas", "ssp999", "ACCESS-CM2", 2050, 2050)

    def test_rejects_invalid_model(self) -> None:
        with pytest.raises(ValueError, match="Unknown NEX-GDDP-CMIP6 model"):
            nx._validate_inputs("tas", "ssp245", "NoSuchGCM", 2050, 2050)

    def test_rejects_out_of_range_years(self) -> None:
        with pytest.raises(ValueError, match="outside valid range"):
            nx._validate_inputs("tas", "historical", "ACCESS-CM2", 2010, 2020)
        with pytest.raises(ValueError, match="outside valid range"):
            nx._validate_inputs("tas", "ssp245", "ACCESS-CM2", 2010, 2020)
        with pytest.raises(ValueError, match="must be <="):
            nx._validate_inputs("tas", "ssp245", "ACCESS-CM2", 2055, 2050)

    def test_rejects_model_missing_variable_or_scenario(self) -> None:
        with pytest.raises(ValueError, match="not available for model 'IITM-ESM'"):
            nx._validate_inputs("tasmax", "ssp245", "IITM-ESM", 2050, 2050)
        with pytest.raises(ValueError, match="not available for model 'BCC-CSM2-MR'"):
            nx._validate_inputs("hurs", "ssp245", "BCC-CSM2-MR", 2050, 2050)
        with pytest.raises(ValueError, match="Scenario 'ssp245' is not available"):
            nx._validate_inputs("tas", "ssp245", "HadGEM3-GC31-MM", 2050, 2050)

    def test_rejects_invalid_frequency_version_months(self) -> None:
        with pytest.raises(ValueError, match="frequency"):
            nx._validate_inputs(
                "tas", "ssp245", "ACCESS-CM2", 2050, 2050, frequency="hourly"
            )
        with pytest.raises(ValueError, match="version"):
            nx._validate_inputs(
                "tas", "ssp245", "ACCESS-CM2", 2050, 2050, version="v9.9"
            )
        with pytest.raises(ValueError, match="months"):
            nx._validate_inputs(
                "tas", "ssp245", "ACCESS-CM2", 2050, 2050, months=[0, 13]
            )


class TestS3Resolution:
    def test_s3_listing_prefers_v2_when_latest(self) -> None:
        xml_body = b"""<?xml version="1.0" encoding="UTF-8"?>
        <ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">
          <IsTruncated>false</IsTruncated>
          <Contents><Key>NEX-GDDP-CMIP6/ACCESS-CM2/ssp245/r1i1p1f1/tas/tas_day_ACCESS-CM2_ssp245_r1i1p1f1_gn_2050.nc</Key></Contents>
          <Contents><Key>NEX-GDDP-CMIP6/ACCESS-CM2/ssp245/r1i1p1f1/tas/tas_day_ACCESS-CM2_ssp245_r1i1p1f1_gn_2050_v1.1.nc</Key></Contents>
          <Contents><Key>NEX-GDDP-CMIP6/ACCESS-CM2/ssp245/r1i1p1f1/tas/tas_day_ACCESS-CM2_ssp245_r1i1p1f1_gn_2050_v2.0.nc</Key></Contents>
        </ListBucketResult>"""
        mock_resp = MagicMock()
        mock_resp.content = xml_body
        mock_resp.raise_for_status = MagicMock()

        nx._S3_LISTING_CACHE.clear()
        with patch("varunayan.nexgddp.requests.get", return_value=mock_resp):
            key, ver = nx._resolve_s3_key(
                "ACCESS-CM2", "ssp245", "tas", 2050, version="latest"
            )
            assert ver == "v2.0"
            assert key.endswith("_2050_v2.0.nc")

            key_v1, ver_v1 = nx._resolve_s3_key(
                "ACCESS-CM2", "ssp245", "tas", 2050, version="v1.0"
            )
            assert ver_v1 == "v1.0"
            assert key_v1.endswith("_2050.nc")

            with pytest.raises(FileNotFoundError, match="v1.2"):
                nx._resolve_s3_key("ACCESS-CM2", "ssp245", "tas", 2050, version="v1.2")
        nx._S3_LISTING_CACHE.clear()


class TestExtractionAndSpatialWrappers:
    def test_extract_daily_and_unit_conversion(self, tmp_path: Path) -> None:
        nc_tas = _write_synthetic_nexgddp_nc(
            tmp_path / "tas.nc", "tas", 2050, 365, base_val=303.15
        )
        with netCDF4.Dataset(str(nc_tas)) as ds:
            df_c = nx._extract_from_nc_dataset(
                ds,
                "tas",
                "ACCESS-CM2",
                "ssp245",
                2050,
                [5],
                19.5,
                18.0,
                73.5,
                72.0,
                True,
            )
            df_k = nx._extract_from_nc_dataset(
                ds,
                "tas",
                "ACCESS-CM2",
                "ssp245",
                2050,
                [5],
                19.5,
                18.0,
                73.5,
                72.0,
                False,
            )
        assert set(df_c["month"].unique()) == {5}
        assert len(df_c["day"].unique()) == 31
        assert not ((df_c["latitude"] == 18.125) & (df_c["longitude"] == 72.125)).any()
        assert np.allclose(
            df_k["value"].to_numpy() - df_c["value"].to_numpy(), 273.15, atol=1e-4
        )

    def test_extract_pr_flux_conversion_and_360_day_calendar(
        self, tmp_path: Path
    ) -> None:
        nc_pr = _write_synthetic_nexgddp_nc(
            tmp_path / "pr360.nc", "pr", 2050, 360, calendar="360_day", base_val=0.0001
        )
        with netCDF4.Dataset(str(nc_pr)) as ds:
            df = nx._extract_from_nc_dataset(
                ds,
                "pr",
                "UKESM1-0-LL",
                "ssp245",
                2050,
                [2],
                19.5,
                18.0,
                73.5,
                72.0,
                True,
            )
        # the 360-day calendar has 30 days in February
        assert len(df["day"].unique()) == 30
        assert "2050-02-30" in set(df["date"])
        assert df["value"].min() > 8.0  # 0.0001 * 86400 = 8.64 mm/day

    def test_prime_meridian_crossing_and_lon_wrapping(self, tmp_path: Path) -> None:
        lons = np.array(
            [0.125, 0.375, 1.125, 358.875, 359.625, 359.875], dtype=np.float64
        )
        lats = np.array([51.125, 51.375], dtype=np.float64)
        nc = _write_synthetic_nexgddp_nc(
            tmp_path / "london.nc",
            "tas",
            2050,
            365,
            base_val=290.15,
            lats=lats,
            lons=lons,
        )
        with netCDF4.Dataset(str(nc)) as ds:
            df = nx._extract_from_nc_dataset(
                ds,
                "tas",
                "ACCESS-CM2",
                "ssp245",
                2050,
                [1],
                52.0,
                51.0,
                1.0,
                -1.0,
                True,
            )
        assert df["longitude"].min() < 0.0
        assert df["longitude"].max() > 0.0
        assert set(df["longitude"].unique()) == {-0.375, -0.125, 0.125, 0.375}

    def test_bbox_point_geojson_and_frequency_aggregation(self, tmp_path: Path) -> None:
        nc_tas = _write_synthetic_nexgddp_nc(
            tmp_path / "tas.nc", "tas", 2050, 365, base_val=303.15
        )

        def fake_fetch_single(**kwargs: Any) -> pd.DataFrame:
            with netCDF4.Dataset(str(nc_tas)) as ds:
                return nx._extract_from_nc_dataset(
                    ds,
                    kwargs["variable"],
                    kwargs["model"],
                    kwargs["scenario"],
                    kwargs["year"],
                    kwargs["months"],
                    kwargs["north"],
                    kwargs["south"],
                    kwargs["east"],
                    kwargs["west"],
                    kwargs["convert_units"],
                )

        with patch(
            "varunayan.nexgddp._fetch_single_year", side_effect=fake_fetch_single
        ):
            df_daily = nexgddp_bbox(
                "tas",
                "ssp245",
                "ACCESS-CM2",
                2050,
                2050,
                north=19.5,
                south=18.0,
                east=73.5,
                west=72.0,
                months=[5, 6],
                frequency="daily",
                use_cache=False,
            )
            df_mo = nexgddp_bbox(
                "tas",
                "ssp245",
                "ACCESS-CM2",
                2050,
                2050,
                north=19.5,
                south=18.0,
                east=73.5,
                west=72.0,
                months=[5, 6],
                frequency="monthly",
                use_cache=False,
            )
            df_yr = nexgddp_bbox(
                "tas",
                "ssp245",
                "ACCESS-CM2",
                2050,
                2050,
                north=19.5,
                south=18.0,
                east=73.5,
                west=72.0,
                months=[5, 6],
                frequency="yearly",
                use_cache=False,
            )
            assert len(df_mo) == 2 * len(
                df_daily[["latitude", "longitude"]].drop_duplicates()
            )
            assert len(df_yr) == len(
                df_daily[["latitude", "longitude"]].drop_duplicates()
            )

            df_pt = nexgddp_point(
                "tas",
                "ssp245",
                "ACCESS-CM2",
                2050,
                2050,
                latitude=19.08,
                longitude=72.88,
                months=[5],
                use_cache=False,
            )
            assert len(df_pt[["latitude", "longitude"]].drop_duplicates()) == 1
            assert df_pt["latitude"].iloc[0] == 19.125
            assert df_pt["longitude"].iloc[0] == 72.875

            gj_path = tmp_path / "box.geojson"
            gj_path.write_text(
                json.dumps(
                    {
                        "type": "FeatureCollection",
                        "features": [
                            {
                                "type": "Feature",
                                "properties": {},
                                "geometry": {
                                    "type": "Polygon",
                                    "coordinates": [
                                        [
                                            [72.5, 18.5],
                                            [73.2, 18.5],
                                            [73.2, 19.2],
                                            [72.5, 19.2],
                                            [72.5, 18.5],
                                        ]
                                    ],
                                },
                            }
                        ],
                    }
                )
            )
            df_gj = nexgddp_geojson(
                "tas",
                "ssp245",
                "ACCESS-CM2",
                2050,
                2050,
                geojson_file=str(gj_path),
                months=[5],
                use_cache=False,
            )
            assert not df_gj.empty
            assert (df_gj["latitude"] >= 18.5).all() and (
                df_gj["latitude"] <= 19.2
            ).all()
            assert (df_gj["longitude"] >= 72.5).all() and (
                df_gj["longitude"] <= 73.2
            ).all()


class TestHeatStressIntegration:
    def test_heat_stress_from_dataframe_with_and_without_solar(self) -> None:
        base = pd.DataFrame(
            {
                "date": ["2050-05-01", "2050-05-02"] * 4,
                "year": [2050] * 8,
                "month": [5] * 8,
                "day": [1, 2] * 4,
                "latitude": [19.125] * 8,
                "longitude": [72.875] * 8,
                "model": ["ACCESS-CM2"] * 8,
                "scenario": ["ssp245"] * 8,
                "variable": [
                    "tas",
                    "tas",
                    "hurs",
                    "hurs",
                    "sfcWind",
                    "sfcWind",
                    "rsds",
                    "rsds",
                ],
                "value": [33.0, 35.0, 70.0, 65.0, 3.0, 2.5, 260.0, 280.0],
            }
        )
        hs_nosol = nexgddp_heat_stress(data=base, solar_load=False)
        hs_sol = nexgddp_heat_stress(data=base, solar_load=True)

        assert len(hs_nosol) == 2
        for col in (
            "temp_c",
            "rh",
            "dewpoint_c",
            "wet_bulb",
            "heat_index",
            "wbgt",
            "humidex",
            "wind_speed",
            "utci",
            "utci_stress",
            "wbgt_risk",
            "heat_index_risk",
        ):
            assert col in hs_nosol.columns
        assert "solar_radiation" in hs_sol.columns
        assert (hs_sol["utci"] > hs_nosol["utci"]).all()
        # Wet bulb is physically below dry bulb
        assert (hs_nosol["wet_bulb"] < hs_nosol["temp_c"]).all()

    def test_heat_stress_rejects_kelvin_and_missing_vars(self) -> None:
        bad_k = pd.DataFrame(
            {
                "date": ["2050-05-01", "2050-05-01"],
                "latitude": [19.125, 19.125],
                "longitude": [72.875, 72.875],
                "variable": ["tas", "hurs"],
                "value": [306.15, 70.0],
            }
        )
        with pytest.raises(ValueError, match="Kelvin"):
            nexgddp_heat_stress(data=bad_k)

        missing_rh = bad_k[bad_k["variable"] == "tas"].copy()
        missing_rh["value"] = 33.0
        with pytest.raises(ValueError, match="tas.*hurs"):
            nexgddp_heat_stress(data=missing_rh)


def test_aggregate_frequency_accumulation() -> None:
    from varunayan.nexgddp import _aggregate_frequency

    days = pd.date_range("2050-01-01", "2050-01-31")
    rows = [
        {
            "date": d.strftime("%Y-%m-%d"),
            "year": d.year,
            "month": d.month,
            "day": d.day,
            "latitude": 18.125,
            "longitude": 72.125,
            "model": "ACCESS-CM2",
            "scenario": "ssp245",
            "variable": var,
            "value": val,
        }
        for d in days
        for var, val in (("pr", 2.0), ("tas", 30.0))
    ]
    df = pd.DataFrame(rows)

    def by_var(out: pd.DataFrame) -> dict:
        return dict(zip(out["variable"], out["value"]))

    assert by_var(_aggregate_frequency(df, "monthly")) == {"pr": 62.0, "tas": 30.0}
    assert by_var(_aggregate_frequency(df, "monthly", "daily_mean")) == {
        "pr": 2.0,
        "tas": 30.0,
    }
    # unconverted pr is a rate, so never summed
    assert by_var(_aggregate_frequency(df, "yearly", convert_units=False))["pr"] == 2.0


def _year_frame(n_days):
    dates = pd.date_range("2010-01-01", periods=n_days).strftime("%Y-%m-%d")
    return pd.DataFrame(
        {"date": dates, "year": 2010, "month": 1, "day": 1, "value": 1.0}
    )


def test_truncated_year_is_retried_and_never_cached():
    from varunayan import cache, nexgddp

    args = dict(
        model="ACCESS-CM2",
        scenario="historical",
        variable="pr",
        year=2010,
        months=list(range(1, 13)),
        north=19.5,
        south=18.5,
        east=73.5,
        west=72.5,
        version="latest",
        convert_units=True,
        use_cache=True,
        timeout=5,
        retry_attempts=1,
    )
    # NCSS-first: succeeds without touching fsspec or S3 full download.
    with (
        patch.object(nexgddp, "_resolve_s3_key", return_value=("k.nc", "v2.0")),
        patch.object(
            nexgddp, "_try_nccs_ncss_subset", return_value=_year_frame(365)
        ) as ncss,
        patch.object(nexgddp, "_try_fsspec_h5netcdf") as fsspec_mock,
        patch.object(nexgddp, "_download_file_parallel_ranges") as dl_mock,
    ):
        assert len(nexgddp._fetch_single_year(**args)) == 365
    ncss.assert_called_once()
    fsspec_mock.assert_not_called()
    dl_mock.assert_not_called()
    assert cache.cache_stats()["nexgddp_files"] == 1

    # Truncated NCSS skips fsspec for >=3 months and falls back to S3 download; never caches truncated result.
    with (
        patch.object(nexgddp, "_resolve_s3_key", return_value=("k.nc", "v2.0")),
        patch.object(nexgddp, "_try_nccs_ncss_subset", return_value=_year_frame(1)),
        patch.object(nexgddp, "_try_fsspec_h5netcdf") as fsspec_mock,
        patch.object(nexgddp, "_download_file_parallel_ranges") as dl_mock,
        patch.object(nexgddp.netCDF4, "Dataset"),
        patch.object(nexgddp, "_extract_from_nc_dataset", return_value=_year_frame(1)),
        pytest.warns(UserWarning, match="has 1 days; it is not cached"),
    ):
        nexgddp._fetch_single_year(**{**args, "year": 2011})
    fsspec_mock.assert_not_called()
    dl_mock.assert_called_once()
    assert cache.cache_stats()["nexgddp_files"] == 1


class TestNcssSubsetFixes:
    def test_is_regional_bbox(self) -> None:
        assert nx._is_regional_bbox(38.5, 6.5, 97.5, 68.0) is True
        assert nx._is_regional_bbox(90.0, -60.0, 180.0, -180.0) is False

    def test_select_cells_wraps_lon_gt_360(self) -> None:
        lats = np.array([51.125, 51.375])
        lons = np.array([359.625, 359.875, 360.125, 360.375, 361.125])
        lat_idx, lon_idx, lons_norm = nx._select_cells(
            lats, lons, north=52.0, south=51.0, east=1.0, west=-1.0
        )
        assert list(lat_idx) == [0, 1]
        assert np.allclose(lons_norm[lon_idx], [-0.375, -0.125, 0.125, 0.375])

    def test_ncss_always_sends_time_bounds_and_360_day_end(
        self, tmp_path: Path
    ) -> None:
        nc_path = _write_synthetic_nexgddp_nc(
            tmp_path / "ukesm.nc", "tas", 2020, 360, calendar="360_day"
        )
        nc_bytes = nc_path.read_bytes()
        seen_params: list[dict[str, Any]] = []

        def fake_get(
            url: str, params: dict[str, Any], headers: dict[str, str], timeout: int
        ):
            seen_params.append(dict(params))
            resp = MagicMock()
            resp.status_code = 200
            resp.content = nc_bytes
            resp.text = ""
            return resp

        with patch("varunayan.nexgddp.requests.get", side_effect=fake_get):
            df = nx._try_nccs_ncss_subset(
                "NEX-GDDP-CMIP6/UKESM1-0-LL/ssp245/r1i1p1f2/tas/tas_day_UKESM1-0-LL_ssp245_r1i1p1f2_gn_2020_v2.0.nc",
                "tas",
                "UKESM1-0-LL",
                "ssp245",
                2020,
                list(range(1, 13)),
                19.5,
                18.0,
                73.5,
                72.0,
                True,
            )
        assert df is not None and df["date"].nunique() == 360
        assert seen_params[0]["time_start"] == "2020-01-01T00:00:00Z"
        assert seen_params[0]["time_end"] == "2020-12-30T23:59:59Z"

    def test_ncss_retries_http_400_day_of_month(self, tmp_path: Path) -> None:
        nc_path = _write_synthetic_nexgddp_nc(
            tmp_path / "gfdl.nc", "tas", 2020, 365, calendar="noleap"
        )
        nc_bytes = nc_path.read_bytes()
        seen_params: list[dict[str, Any]] = []

        def fake_get(
            url: str, params: dict[str, Any], headers: dict[str, str], timeout: int
        ):
            seen_params.append(dict(params))
            resp = MagicMock()
            if len(seen_params) == 1:
                resp.status_code = 400
                resp.content = b"dayOfMonth"
                resp.text = "IllegalArgumentException: Value 29 for dayOfMonth"
            else:
                resp.status_code = 200
                resp.content = nc_bytes
                resp.text = ""
            return resp

        with patch("varunayan.nexgddp.requests.get", side_effect=fake_get):
            df = nx._try_nccs_ncss_subset(
                "NEX-GDDP-CMIP6/GFDL-ESM4/ssp245/r1i1p1f1/tas/tas_day_GFDL-ESM4_ssp245_r1i1p1f1_gr1_2020_v2.0.nc",
                "tas",
                "GFDL-ESM4",
                "ssp245",
                2020,
                [1, 2],
                19.5,
                18.0,
                73.5,
                72.0,
                True,
            )
        assert len(seen_params) == 2
        assert seen_params[0]["time_end"] == "2020-02-29T23:59:59Z"
        assert seen_params[1]["time_end"] == "2020-02-28T23:59:59Z"
        assert df is not None and not df.empty
