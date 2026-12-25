"""Offline tests of the AWS S3 (nsf-ncar-era5) source."""

import datetime as dt
import json
from unittest import mock

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from varunayan.core import (
    CDSQueueFull,
    ProcessingParams,
    _aws_s3_chunks,
    era5ify_bbox,
    era5ify_geojson,
    era5ify_point,
)
from varunayan.download import aws_s3

T2M = ["2m_temperature"]
BOX = {"north": 19.25, "south": 19.0, "east": 73.0, "west": 72.75}


@pytest.fixture(autouse=True)
def packages_installed():
    with mock.patch.object(aws_s3.importlib.util, "find_spec", return_value=True):
        yield


def _hourly(url, nc_var, name, start, end, area):
    """Each hour has the value 273.15 + month."""
    north, west, south, east = area
    times = pd.date_range(start, end + dt.timedelta(hours=23), freq="h")
    lats = np.arange(north, south - 0.1, -0.25)
    lons = np.arange(west, east + 0.1, 0.25)
    values = np.full(
        (len(times), len(lats), len(lons)), 273.15 + start.month, "float32"
    )
    return xr.Dataset(
        {name: (("valid_time", "latitude", "longitude"), values)},
        coords={"valid_time": times, "latitude": lats, "longitude": lons},
    )


@pytest.fixture
def s3(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with mock.patch.object(aws_s3, "_read_month_var", side_effect=_hourly) as read:
        yield read


def test_url():
    base = "https://nsf-ncar-era5.s3.amazonaws.com/e5.oper.an.sfc/"
    assert aws_s3.aws_s3_era5_url("2m_temperature", 2019, 5) == (
        base + "201905/e5.oper.an.sfc.128_167_2t.ll025sc.2019050100_2019053123.nc"
    )
    assert aws_s3.aws_s3_era5_url("surface_pressure", 2024, 2) == (
        base + "202402/e5.oper.an.sfc.128_134_sp.ll025sc.2024020100_2024022923.nc"
    )


@pytest.mark.parametrize(
    "variables, dataset_type, resolution, message",
    [
        (T2M, "pressure", 0.25, "dataset_type='single'"),
        (T2M, "single", 0.5, "resolution=0.25"),
        (["total_precipitation"], "single", 0.25, "total_precipitation"),
    ],
)
def test_unsupported_requests(variables, dataset_type, resolution, message):
    day = dt.datetime(2019, 5, 1)
    args = (variables, dataset_type, resolution, "daily", day, day)
    with pytest.raises(ValueError, match=message):
        aws_s3.resolve_era5_source("aws_s3", *args, has_cds_creds=True)
    source, reason = aws_s3.resolve_era5_source("auto", *args, has_cds_creds=False)
    assert source == "cds" and message in reason


@pytest.mark.parametrize(
    "frequency, end, creds, is_point, expected",
    [
        ("monthly", "2020-04-30", False, False, "aws_s3"),
        ("daily", "2020-04-30", True, False, "aws_s3"),
        ("monthly", "2019-07-31", True, False, "aws_s3"),
        ("monthly", "2019-08-31", True, False, "cds"),
        ("hourly", "2019-05-31", True, True, "aws_s3"),
        ("hourly", "2019-06-01", True, True, "cds"),
        ("hourly", "2019-06-01", False, True, "aws_s3"),
    ],
)
def test_auto_policy(frequency, end, creds, is_point, expected):
    # the same cases are in R/tests/testthat/test-aws-s3.R
    source, _ = aws_s3.resolve_era5_source(
        "auto",
        T2M,
        "single",
        0.25,
        frequency,
        dt.datetime(2019, 5, 1),
        dt.datetime.fromisoformat(end),
        has_cds_creds=creds,
        is_point=is_point,
    )
    assert source == expected


def test_auto_takes_cds_for_a_month_that_is_not_on_s3():
    today = dt.datetime.combine(dt.date.today(), dt.time.min)
    args = (T2M, "single", 0.25, "daily", today, today)
    for on_s3, expected in ((True, "aws_s3"), (False, "cds")):
        with mock.patch.object(aws_s3, "_s3_url_exists", return_value=on_s3):
            source, _ = aws_s3.resolve_era5_source("auto", *args, has_cds_creds=True)
        assert source == expected


def test_missing_packages():
    args = (T2M, "single", 0.25, "daily", dt.datetime(2019, 5, 1))
    with mock.patch.object(aws_s3.importlib.util, "find_spec", return_value=None):
        with pytest.raises(ValueError, match=r"varunayan\[s3\]"):
            aws_s3.resolve_era5_source("aws_s3", *args, args[-1], has_cds_creds=True)
        source, _ = aws_s3.resolve_era5_source(
            "auto", *args, args[-1], has_cds_creds=False
        )
    assert source == "cds"


def test_chunks_are_months_and_whole_for_monthly_data():
    params = ProcessingParams(
        "r", T2M, dt.datetime(2019, 12, 15), dt.datetime(2020, 2, 10), "daily"
    )

    def spans():
        return [
            (f"{c.start_date:%m-%d}", f"{c.end_date:%m-%d}")
            for c in _aws_s3_chunks(params)
        ]

    assert spans() == [("12-15", "12-31"), ("01-01", "01-31"), ("02-01", "02-10")]
    params.frequency = "yearly"
    assert spans() == [("12-01", "12-31"), ("01-01", "01-31"), ("02-01", "02-29")]


@pytest.mark.parametrize(
    "west, east, expected",
    [
        (-0.5, 0.0, [-0.5, -0.25, 0.0]),
        (-0.25, 0.25, [-0.25, 0.0, 0.25]),
        (-180.0, -179.75, [-180.0, -179.75]),
        (179.75, 180.0, [179.75, 180.0]),
        (-180.0, 180.0, list(np.arange(-180, 180, 0.25))),
    ],
)
def test_reads_a_chunked_file(tmp_path, west, east, expected):
    h5py = pytest.importorskip("h5py")
    path = tmp_path / "remote.nc"
    lat, lon = np.arange(10, 7.9, -0.25), np.arange(0, 360, 0.25)
    hours = 5 * 24
    data = np.arange(hours * len(lat) * len(lon), dtype="float32").reshape(
        hours, len(lat), len(lon)
    )
    data[30, 2, :] = 9.999e20
    with h5py.File(path, "w") as h:
        h["latitude"], h["longitude"] = lat, lon
        h.create_dataset(
            "VAR_2T",
            data=data,
            chunks=(27, 4, 277),
            compression="gzip",
            shuffle=True,
            fillvalue=9.999e20,
        )

    def read_range(session, url, offset, size):
        return path.read_bytes()[offset : offset + size]

    with (
        mock.patch.object(aws_s3, "_open_remote", lambda url: open(path, "rb")),
        mock.patch.object(aws_s3, "_read_range", read_range),
    ):
        ds = aws_s3._read_month_var(
            "url",
            "VAR_2T",
            "t2m",
            dt.datetime(2019, 5, 2),
            dt.datetime(2019, 5, 3),
            [9.75, west, 9.0, east],
        )
    assert list(ds.longitude.values) == expected
    assert list(ds.latitude.values) == [9.75, 9.5, 9.25, 9.0]
    assert ds.valid_time.values[0] == np.datetime64("2019-05-02")
    cols = [int(x % 360 / 0.25) for x in expected]
    want = data[24:72, 1:5][:, :, cols].copy()
    want[6, 1] = np.nan
    np.testing.assert_array_equal(ds.t2m.values, want)


def test_range_reads_are_retried():
    read = mock.Mock(side_effect=[OSError("short"), b"ok"])
    with mock.patch.object(aws_s3.time, "sleep"):
        assert aws_s3._retry(read) == b"ok"
        with pytest.raises(FileNotFoundError):
            aws_s3._retry(mock.Mock(side_effect=FileNotFoundError))


def test_bbox_and_point_bypass_cds(s3):
    no_cds = AssertionError("CDS must not run")
    with (
        mock.patch("varunayan.core.download_era5_single_lvl", side_effect=no_cds),
        mock.patch("varunayan.core.download_era5_timeseries", side_effect=no_cds),
    ):
        daily = era5ify_bbox(
            "r",
            T2M,
            "2019-05-15",
            "2019-05-16",
            **BOX,
            frequency="daily",
            source="aws_s3",
        )
        point = era5ify_point(
            "r", T2M, "2019-05-15", "2019-05-15", 19.05, 72.8, source="aws_s3"
        )
    assert len(daily) == 2 * 4
    np.testing.assert_allclose(daily["value"], 5.0, atol=1e-4)
    assert len(point) == 24
    assert set(zip(point["latitude"], point["longitude"])) == {(19.0, 72.75)}


def test_early_reduction_matches_the_hourly_result(s3):
    def noisy(*args):
        ds = _hourly(*args)
        rng = np.random.default_rng(args[3].month)
        return ds + rng.normal(0, 5, ds["t2m"].shape).astype("float32")

    s3.side_effect = noisy
    for frequency in ("daily", "weekly", "monthly", "yearly"):
        args = ("r", T2M, "2019-12-01", "2020-02-29")
        reduced = era5ify_bbox(*args, **BOX, frequency=frequency, source="aws_s3")
        raw = era5ify_bbox(
            *args, **BOX, frequency=frequency, source="aws_s3", save_raw=True
        )
        pd.testing.assert_frame_equal(reduced, raw, rtol=1e-8)


def test_a_failed_month_stops_the_request(s3):
    def fail_in_july(*args):
        if args[3].month == 7:
            raise OSError("no July")
        return _hourly(*args)

    s3.side_effect = fail_in_july
    with pytest.raises(OSError, match="no July"):
        era5ify_bbox(
            "r",
            T2M,
            "2016-01-01",
            "2016-12-31",
            **BOX,
            frequency="yearly",
            source="aws_s3",
        )


def test_yearly_geojson_with_save_raw(s3, tmp_path):
    ring = [[72.7, 18.9], [73.1, 18.9], [73.1, 19.3], [72.7, 19.3], [72.7, 18.9]]
    geometry = {"type": "Polygon", "coordinates": [ring]}
    feature = {"type": "Feature", "properties": {}, "geometry": geometry}
    path = tmp_path / "box.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [feature]}))
    out = era5ify_geojson(
        "r",
        T2M,
        "2019-01-01",
        "2019-02-28",
        str(path),
        frequency="yearly",
        source="aws_s3",
        save_raw=True,
    )
    assert len(out) == 4
    np.testing.assert_allclose(out["value"], (31 * 1 + 28 * 2) / 59, atol=1e-4)


def test_yearly_mean_weighs_months_by_days(s3):
    out = era5ify_bbox(
        "r",
        T2M,
        "2019-01-10",
        "2019-02-10",
        **BOX,
        frequency="yearly",
        source="aws_s3",
    )
    # the same value is in R/tests/testthat/test-aws-s3.R
    np.testing.assert_allclose(out["value"], (31 * 1 + 28 * 2) / 59, atol=1e-4)


def test_cache_is_per_variable_and_month(s3):
    def fetch(end, variables=T2M):
        return era5ify_bbox(
            "r",
            variables,
            "2019-05-01",
            end,
            **BOX,
            frequency="daily",
            source="aws_s3",
        )

    first = fetch("2019-06-30")
    assert s3.call_count == 2
    pd.testing.assert_frame_equal(first, fetch("2019-06-30"))
    assert s3.call_count == 2
    fetch("2019-07-01")
    assert s3.call_count == 3
    fetch("2019-06-30", [*T2M, "surface_pressure"])
    assert s3.call_count == 5


def test_auto_reads_s3_when_the_cds_queue_is_full(s3):
    args = ("r", T2M, "2010-01-01", "2019-12-31")
    with (
        mock.patch("varunayan.core._chunk_size", return_value=5),
        mock.patch(
            "varunayan.core.download_with_retry", side_effect=CDSQueueFull("full")
        ) as cds,
    ):
        out = era5ify_bbox(*args, **BOX, frequency="monthly")
        assert cds.call_count == 1
        assert len(out) == 120 * 4
        with pytest.raises(ValueError, match="No data"):
            era5ify_bbox(*args, **BOX, frequency="monthly", source="cds")


def test_auto_point_reads_s3_after_a_time_series_failure(s3):
    with mock.patch(
        "varunayan.core._era5_point_series", side_effect=RuntimeError("down")
    ) as series:
        out = era5ify_point("r", T2M, "2019-05-01", "2019-06-15", 19.05, 72.8)
    assert series.call_count == 1
    assert len(out) == 46 * 24
