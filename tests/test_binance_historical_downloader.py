import csv
import json
from pathlib import Path

import pytest

from binance_historical_downloader import (
    FUTURES_KLINES_URL,
    SOURCE,
    SPOT_KLINES_URL,
    DownloadPlan,
    HistoricalDownloadFailed,
    HistoricalDownloadLimitExceeded,
    HistoricalDownloadRefused,
    candle_path,
    download_historical_data,
)
from historical_data_loader import load_historical_bundle
from historical_data_schema import ReplayRequest
from replay_engine import run_replay

START_MS = 1_781_136_000_000


def kline(open_ms: int, interval_ms: int = 60_000, *, close=100.0, high=101.0, low=99.0):
    return [open_ms, "100", str(high), str(low), str(close), "10", open_ms + interval_ms - 1, "1000", 12]


def plan(tmp_path, **overrides):
    data = dict(
        symbols=("BTCUSDC",),
        market="spot",
        intervals=("1m",),
        start_date="2026-06-11",
        end_date="2026-06-12",
        output_root=tmp_path,
        confirm=True,
    )
    data.update(overrides)
    return DownloadPlan(**data)


def read_rows(path: Path):
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_confirmation_required(tmp_path):
    with pytest.raises(HistoricalDownloadRefused):
        download_historical_data(plan(tmp_path, confirm=False), http_get=lambda _url, _params: [])


def test_public_endpoint_and_no_api_key(tmp_path):
    calls = []

    def http_get(url, params):
        calls.append((url, params))
        return [kline(params["startTime"])]

    download_historical_data(plan(tmp_path), http_get=http_get, now_ms=9999999999999, sleep=lambda _s: None)

    assert calls[0][0] == SPOT_KLINES_URL
    assert "apiKey" not in calls[0][1]


def test_futures_endpoint_is_separate(tmp_path):
    calls = []

    def http_get(url, params):
        calls.append((url, params))
        return [kline(params["startTime"])]

    download_historical_data(plan(tmp_path, market="futures"), http_get=http_get, now_ms=9999999999999, sleep=lambda _s: None)

    assert calls[0][0] == FUTURES_KLINES_URL
    assert candle_path(tmp_path, "futures", "BTCUSDC", "1m").exists()
    assert not candle_path(tmp_path, "spot", "BTCUSDC", "1m").exists()


def test_pagination_has_no_overlap_or_missing_boundary(tmp_path):
    start = START_MS
    all_rows = [kline(start + i * 60_000) for i in range(1002)]
    calls = []

    def http_get(_url, params):
        calls.append(params["startTime"])
        eligible = [row for row in all_rows if row[0] >= params["startTime"]]
        return eligible[: params["limit"]]

    download_historical_data(plan(tmp_path, end_date="2026-06-13"), http_get=http_get, now_ms=9999999999999, sleep=lambda _s: None)
    rows = read_rows(candle_path(tmp_path, "spot", "BTCUSDC", "1m"))

    assert len(calls) == 2
    assert len(rows) == 1002
    assert len({row["open_time"] for row in rows}) == 1002


def test_only_closed_candles_are_saved(tmp_path):
    start = START_MS
    rows = [kline(start), kline(start + 60_000), kline(start + 120_000)]

    download_historical_data(plan(tmp_path), http_get=lambda _url, _params: rows, now_ms=start + 120_000, sleep=lambda _s: None)
    saved = read_rows(candle_path(tmp_path, "spot", "BTCUSDC", "1m"))

    assert len(saved) == 2


def test_resume_does_not_duplicate(tmp_path):
    start = START_MS
    first = [kline(start), kline(start + 60_000)]
    second = [kline(start), kline(start + 60_000), kline(start + 120_000)]
    calls = {"n": 0}

    def http_get(_url, _params):
        calls["n"] += 1
        return first if calls["n"] == 1 else second

    download_historical_data(plan(tmp_path), http_get=http_get, now_ms=9999999999999, sleep=lambda _s: None)
    download_historical_data(plan(tmp_path, resume=True), http_get=http_get, now_ms=9999999999999, sleep=lambda _s: None)

    saved = read_rows(candle_path(tmp_path, "spot", "BTCUSDC", "1m"))
    assert len(saved) == 3
    assert len({row["open_time"] for row in saved}) == 3


def test_network_retry_succeeds(tmp_path):
    attempts = {"n": 0}

    def http_get(_url, params):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("rate limit")
        return [kline(params["startTime"])]

    result = download_historical_data(plan(tmp_path), http_get=http_get, now_ms=9999999999999, sleep=lambda _s: None)

    assert attempts["n"] == 2
    assert result.manifest["validation_status"] == "READY"
    assert "retry" in result.log_path.read_text(encoding="utf-8")


def test_final_network_failure_is_safe(tmp_path):
    with pytest.raises(HistoricalDownloadFailed):
        download_historical_data(plan(tmp_path), http_get=lambda _url, _params: (_ for _ in ()).throw(RuntimeError("down")), sleep=lambda _s: None)

    manifests = list((tmp_path / "manifests").glob("*.json"))
    assert manifests
    assert json.loads(manifests[-1].read_text(encoding="utf-8"))["validation_status"] == "FAILED"


def test_atomic_write_leaves_no_tmp_file(tmp_path):
    download_historical_data(plan(tmp_path), http_get=lambda _url, params: [kline(params["startTime"])], now_ms=9999999999999, sleep=lambda _s: None)

    path = candle_path(tmp_path, "spot", "BTCUSDC", "1m")
    assert path.exists()
    assert not path.with_suffix(path.suffix + ".tmp").exists()


def test_bad_ohlc_rejected(tmp_path):
    with pytest.raises(HistoricalDownloadFailed):
        download_historical_data(plan(tmp_path), http_get=lambda _url, params: [kline(params["startTime"], high=98, low=99)], now_ms=9999999999999, sleep=lambda _s: None)


def test_missing_candle_detection(tmp_path):
    start = START_MS
    with pytest.raises(HistoricalDownloadFailed):
        download_historical_data(plan(tmp_path), http_get=lambda _url, _params: [kline(start), kline(start + 120_000)], now_ms=9999999999999, sleep=lambda _s: None)


def test_manifest_created_and_sha256_matches(tmp_path):
    result = download_historical_data(plan(tmp_path), http_get=lambda _url, params: [kline(params["startTime"])], now_ms=9999999999999, sleep=lambda _s: None)
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    path = Path(manifest["files"][0]["path"])

    assert manifest["source"] == SOURCE
    assert manifest["files"][0]["sha256"]
    assert manifest["files"][0]["sha256"] == __import__("replay_data_integrity").file_sha256(path)


def test_90_day_limit(tmp_path):
    with pytest.raises(HistoricalDownloadLimitExceeded):
        download_historical_data(plan(tmp_path, start_date="2026-01-01", end_date="2026-05-01"), http_get=lambda _url, _params: [])


def test_8_symbol_limit(tmp_path):
    symbols = tuple(f"SYM{i}USDC" for i in range(9))
    with pytest.raises(HistoricalDownloadLimitExceeded):
        download_historical_data(plan(tmp_path, symbols=symbols), http_get=lambda _url, _params: [])


def test_interval_limit(tmp_path):
    with pytest.raises(HistoricalDownloadLimitExceeded):
        download_historical_data(plan(tmp_path, intervals=("1m", "3m", "5m", "15m", "30m")), http_get=lambda _url, _params: [])


def test_loader_reads_downloaded_valid_data(tmp_path):
    download_historical_data(plan(tmp_path), http_get=lambda _url, params: [kline(params["startTime"])], now_ms=9999999999999, sleep=lambda _s: None)

    bundle = load_historical_bundle(tmp_path, symbols=("BTCUSDC",), markets=("SPOT",), timeframes=("1m",))

    assert bundle.valid is True
    assert "BTCUSDC:SPOT:1m" in bundle.frames


def test_invalid_data_not_used_by_replay(tmp_path):
    path = candle_path(tmp_path, "spot", "BTCUSDC", "5m")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("open_time,close_time,open,high,low,close,volume,market,symbol,interval,source\n2026-06-11T00:00:00+00:00,2026-06-11T00:04:59+00:00,100,99,98,100,1,spot,BTCUSDC,5m,BINANCE_PUBLIC_HISTORICAL\n", encoding="utf-8")

    result = run_replay(ReplayRequest(data_root=tmp_path, output_root=tmp_path / "out", symbols=("BTCUSDC",), start_date="2026-06-11", end_date="2026-06-12"))

    assert any("HISTORICAL_DATA_MISSING" in reason for reason in result.payload["invalid_reasons"])


def test_download_cli_refuses_without_confirmation(tmp_path):
    project = Path(__file__).resolve().parents[1]
    result = __import__("subprocess").run(
        [__import__("sys").executable, "main.py", "--download-historical-data", "--symbols", "BTCUSDC", "--start-date", "2026-06-11", "--end-date", "2026-06-12"],
        cwd=project,
        capture_output=True,
        text=True,
        check=True,
    )

    assert "HISTORICAL_DOWNLOAD_REFUSED" in result.stdout
    assert "EXECUTION=False" in result.stdout
