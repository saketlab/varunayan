"""Central cache: one root, one subdirectory per source."""

import datetime as dt
import gzip
import json
import os
from unittest.mock import patch

import pandas as pd
import pytest

from varunayan import cache
from varunayan.core import _era5_point_series
from varunayan.download import era5_downloader as dl
from varunayan.download.aws_s3 import aws_s3_key


def test_cache_dir_honours_env(tmp_path, monkeypatch):
    monkeypatch.setenv("VARUNAYAN_CACHE_DIR", str(tmp_path / "c"))
    assert cache.get_cache_dir() == tmp_path / "c"
    assert cache.source_cache_dir("nexgddp") == tmp_path / "c" / "nexgddp"
    with pytest.raises(ValueError, match="source"):
        cache.source_cache_dir("nope")


def test_default_dir_is_r_user_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("VARUNAYAN_CACHE_DIR")
    monkeypatch.setenv("R_USER_CACHE_DIR", str(tmp_path))
    assert cache.get_cache_dir() == tmp_path / "R" / "varunayan"


def test_key_matches_r():
    # the same fields give this key in R/tests/testthat/test-cache.R
    key = cache.source_cache_key(
        {
            "source": "nexgddp",
            "model": "ACCESS-CM2",
            "year": 2046,
            "months": list(range(1, 13)),
            "bbox": [19.076, 19.076, 72.878, -0.1],
            "convert_units": True,
            "version": "latest",
            "coords": [[1.5, 2], [3, -0.0]],
        }
    )
    assert key == "nexgddp_c870d71297f7525abfbe5a1c47ca7346"


def test_aws_s3_key_matches_r():
    # the same fields give this key in R/tests/testthat/test-aws-s3.R
    key = aws_s3_key(
        "2m_temperature",
        dt.datetime(2019, 5, 1),
        dt.datetime(2019, 5, 31),
        [19.25, 72.75, 19.0, 73.0],
    )
    assert key == "era5_83e4f2ffa44e52cb9804bd05fb48eb29"


def test_frame_round_trip():
    df = pd.DataFrame(
        {
            "date": ["2046-01-01", None],
            "year": pd.array([2046, None], dtype="Int64"),
            "value": [1 / 3, float("nan")],
            "day": pd.to_datetime(["2020-01-02", None]),
            "time": pd.to_datetime(["2020-01-02 03:04:05", None]),
            "flag": pd.array([True, None], dtype="boolean"),
        }
    )
    cache.save_cached_frame("modis_k", df)
    pd.testing.assert_frame_equal(cache.load_cached_frame("modis_k"), df)
    assert cache.load_cached_frame("modis_missing") is None


def test_reads_table_written_by_r():
    # what R's .save_cached_frame writes
    payload = {
        "columns": [
            {"name": "year", "type": "integer", "values": [2046]},
            {"name": "value", "type": "double", "values": [3]},
            {"name": "day", "type": "date", "values": ["2020-01-02"]},
            {"name": "s", "type": "string", "values": [None]},
        ]
    }
    path = cache.source_cache_dir("nexgddp") / "nexgddp_r.json.gz"
    with gzip.open(path, "wt") as fh:
        json.dump(payload, fh)
    df = cache.load_cached_frame("nexgddp_r")
    assert [t.kind for t in df.dtypes] == ["i", "f", "M", "O"]
    assert df["value"].iloc[0] == 3.0


def test_list_stats_clear_cover_every_source():
    for src in ("cmip6", "nexgddp", "modis", "cru_ts"):
        (cache.source_cache_dir(src) / f"{src}_x.bin").write_bytes(b"0" * 10)
    (cache.source_cache_dir("imd") / "partial.nc.part").write_bytes(b"0")

    listed = cache.list_cache()
    assert sorted(listed["source"]) == ["cmip6", "cru_ts", "modis", "nexgddp"]
    assert list(cache.list_cache("modis")["cache_key"]) == ["modis_x.bin"]

    stats = cache.cache_stats()
    assert stats["n_files"] == 4
    assert stats["nexgddp_files"] == 1 and stats["imd_files"] == 0

    assert cache.clear_cache("cmip6", confirm=False) == 1
    assert cache.cache_stats()["cmip6_files"] == 0
    assert cache.clear_cache(confirm=False) == 3


def _era5_request():
    return dl.era5_request(
        ["total_precipitation", "2m_temperature"],
        dt.datetime(2020, 1, 30),
        dt.datetime(2020, 2, 1),
        False,
        [20.0, 72.0, 19.75, 72.25],
        0.25,
    )


def test_era5_request_key_matches_r():
    # the same request gives this key in R/tests/testthat/test-cache.R
    dataset, request = _era5_request()
    assert request["variable"] == ["2m_temperature", "total_precipitation"]
    assert (
        dl.era5_request_key(dataset, request) == "era5_833e9e46b6c8eb120f7ef21348cf5491"
    )
    dataset, request = dl.era5_request(
        ["temperature"],
        dt.datetime(2020, 11, 5),
        dt.datetime(2020, 12, 1),
        True,
        [20.0, 72.0, 19.75, 72.25],
        0.25,
        ["850", "1000"],
    )
    assert dataset == "reanalysis-era5-pressure-levels-monthly-means"
    assert (request["year"], request["month"]) == (["2020"], ["11", "12"])
    assert request["pressure_level"] == ["850", "1000"]
    assert (
        dl.era5_request_key(dataset, request) == "era5_cd27bef41700abd7e84211abcd351c65"
    )


def test_era5_download_is_cached_without_credentials_on_a_hit():
    def retrieve(dataset, request, target):
        with open(target, "wb") as fh:
            fh.write(b"CDF\x01")

    with (
        patch.object(dl.cdsapi, "Client") as client,
        patch.object(dl, "ensure_cdsapi_config") as config,
    ):
        client.return_value.retrieve.side_effect = retrieve
        first = dl._retrieve(*_era5_request(), use_cache=True)
        config.side_effect = RuntimeError("no credentials")
        second = dl._retrieve(*_era5_request(), use_cache=True)
    assert first == second and first.endswith(".nc")
    assert client.return_value.retrieve.call_count == 1
    assert cache.cache_stats()["era5_files"] == 1


def test_era5_zip_download_keeps_its_type():
    import zipfile

    def retrieve(dataset, request, target):
        with zipfile.ZipFile(target, "w") as z:
            z.writestr("a.nc", b"CDF\x01")

    with (
        patch.object(dl.cdsapi, "Client") as client,
        patch.object(dl, "ensure_cdsapi_config"),
    ):
        client.return_value.retrieve.side_effect = retrieve
        path = dl._retrieve(*_era5_request(), use_cache=False)
    assert path.endswith(".zip")
    os.remove(path)
    assert cache.cache_stats()["era5_files"] == 0


def test_era5_point_series_is_cached():
    wide = pd.DataFrame(
        {
            "valid_time": pd.to_datetime(["2020-01-01 00:00", "2020-01-01 01:00"]),
            "latitude": 19.0,
            "longitude": 73.0,
            "t2m": [300.0, 301.0],
        }
    )
    args = (
        ["2m_temperature"],
        dt.datetime(2020, 1, 1),
        dt.datetime(2020, 1, 1),
        19,
        73,
    )
    with (
        patch("varunayan.core.ensure_cdsapi_config"),
        patch("varunayan.core.download_era5_timeseries", return_value=wide) as get,
    ):
        first = _era5_point_series(*args, use_cache=True)
        second = _era5_point_series(*args, use_cache=True)
    assert get.call_count == 1
    pd.testing.assert_frame_equal(
        first.reset_index(drop=True), second, check_dtype=False
    )
