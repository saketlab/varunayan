import datetime as dt
import gzip
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import requests

from varunayan._geo_utils import download_and_decompress_gz
from varunayan.cache import _load_cache_metadata, _save_cache_metadata
from varunayan.config import CDSSetupError, _create_config_file, ensure_cdsapi_config
from varunayan.core import (
    CDSAuthError,
    CDSRequestFailed,
    ProcessingParams,
    download_with_retry,
    era5ify_point,
    process_time_chunks,
)
from varunayan.imd import download_imd_rainfall
from varunayan.live_cli import _report_error
from varunayan.processing import extract_download


def _params() -> ProcessingParams:
    return ProcessingParams(
        request_id="r",
        variables=["2m_temperature"],
        start_date=dt.datetime(2020, 1, 1),
        end_date=dt.datetime(2020, 1, 28),
    )


def test_import_needs_no_credentials(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if "CDS" not in k}
    env["HOME"] = str(tmp_path)
    done = subprocess.run(
        [sys.executable, "-c", "import varunayan"],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert not (tmp_path / ".cdsapirc").exists()


@patch("varunayan.core._chunk_size", return_value=14)
def test_lost_chunk_is_named_in_a_warning(_chunk: MagicMock) -> None:
    params = _params()
    frames = [pd.DataFrame({"a": [1]}), RuntimeError("boom")]
    process = MagicMock(side_effect=frames)
    with pytest.warns(UserWarning, match="missing 1 of 2 chunks: 2020-01-15"):
        result = process_time_chunks(params, process)
    assert len(result) == 1
    assert params.failed_chunks == ["2020-01-15 to 2020-01-28"]


def test_refused_credentials_stop_at_once() -> None:
    download = MagicMock(side_effect=RuntimeError("401 Unauthorized"))
    with patch("varunayan.core.time.sleep") as sleep:
        with pytest.raises(CDSAuthError):
            download_with_retry(download, _params())
    assert download.call_count == 1
    sleep.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        CDSSetupError("no credentials"),
        Exception("Missing/incomplete configuration file: ~/.cdsapirc"),
    ],
)
def test_missing_credentials_stop_at_once(error: Exception) -> None:
    download = MagicMock(side_effect=error)
    with pytest.raises(CDSAuthError):
        download_with_retry(download, _params())
    assert download.call_count == 1


def test_point_request_without_credentials_stops_at_the_series_endpoint() -> None:
    with (
        patch("varunayan.core._era5_point_series", side_effect=CDSSetupError("no")),
        patch("varunayan.core.process_time_chunks") as gridded,
        pytest.raises(CDSAuthError),
    ):
        era5ify_point("r", ["2m_temperature"], "2023-07-10", "2023-07-10", 20, 77)
    gridded.assert_not_called()


def test_config_file_is_replaced_whole_and_only_on_a_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    _create_config_file("first-key")
    with patch("varunayan.config.os.replace", side_effect=OSError("no")) as replace_:
        _create_config_file("first-key")
        replace_.assert_not_called()
        with pytest.raises(RuntimeError):
            _create_config_file("second-key")
    assert [f.name for f in tmp_path.iterdir()] == [".cdsapirc"]
    assert "first-key" in (tmp_path / ".cdsapirc").read_text()


def test_only_a_cds_failure_falls_back_to_hourly_data() -> None:
    params = _params()
    params.frequency = "daily"
    hourly = pd.DataFrame({"a": [1]})
    process = MagicMock(side_effect=[CDSRequestFailed("down"), hourly])
    assert process_time_chunks(params, process).equals(hourly)

    process = MagicMock(side_effect=KeyError("valid_time"))
    with pytest.raises(KeyError):
        process_time_chunks(params, process)
    assert process.call_count == 1


def test_auth_failure_is_not_skipped_as_a_lost_chunk() -> None:
    process = MagicMock(side_effect=CDSAuthError("no"))
    with pytest.raises(CDSAuthError):
        process_time_chunks(_params(), process)
    assert process.call_count == 1


@patch("varunayan._geo_utils.requests.get")
def test_bad_gzip_leaves_no_cached_file(get: MagicMock, tmp_path: Path) -> None:
    get.return_value = MagicMock(iter_content=lambda chunk_size: [b"not gzip"])
    with pytest.raises(gzip.BadGzipFile):
        download_and_decompress_gz("https://x/file.nc.gz", str(tmp_path))
    assert not (tmp_path / "file.nc").exists()


def test_extract_ignores_leftovers_from_a_crashed_run(tmp_path: Path) -> None:
    (tmp_path / "req").mkdir()
    (tmp_path / "req" / "stale.nc").write_bytes(b"old")
    archive = tmp_path / "req.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("new.nc", b"new")
    found = extract_download(str(archive))
    assert [Path(f).name for f in found] == ["new.nc"]


def test_corrupt_cache_index_warns_and_recovers(tmp_path: Path) -> None:
    with patch("varunayan.cache.get_cache_dir", return_value=tmp_path):
        (tmp_path / "cache_metadata.json").write_text('{"truncated":')
        with pytest.warns(UserWarning, match="corrupt cache index"):
            assert _load_cache_metadata() == {}
        _save_cache_metadata({"a": 1})
        assert _load_cache_metadata() == {"a": 1}


def test_setup_failure_raises_instead_of_exiting() -> None:
    with (
        patch("varunayan.config.check_cdsapi_config", return_value=False),
        patch("varunayan.config._get_env_credentials", return_value=None),
        patch("varunayan.config.setup_cdsapi_config", side_effect=ValueError("no")),
        patch.dict(sys.modules),
        patch.dict(os.environ, clear=True),
    ):
        sys.modules.pop("pytest", None)
        sys.modules.pop("sphinx", None)
        with pytest.raises(CDSSetupError):
            ensure_cdsapi_config()


@patch("varunayan.imd.time.sleep")
@patch("varunayan.imd.requests.post")
def test_imd_does_not_retry_a_404(
    post: MagicMock, _: MagicMock, tmp_path: Path
) -> None:
    reply = requests.Response()
    reply.status_code = 404
    post.return_value = reply
    with pytest.raises(requests.HTTPError):
        download_imd_rainfall(2020, 2020, output_dir=str(tmp_path))
    assert post.call_count == 1


def test_rich_markup_in_an_error_does_not_crash(capsys: pytest.CaptureFixture) -> None:
    args = MagicMock(json=False)
    assert _report_error(args, "[/bad] [Errno 2] missing") == 1
    assert "[/bad] [Errno 2] missing" in capsys.readouterr().err
