from __future__ import annotations

import csv
import json
import os
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

import pandas as pd

from replay_data_integrity import file_sha256, validate_candles
from time_utils import today_budapest, ts_budapest

SOURCE = "BINANCE_PUBLIC_HISTORICAL"
DOWNLOADER_VERSION = "2.3.1"
SUPPORTED_MARKETS = ("spot", "futures")
SUPPORTED_INTERVALS = ("1m", "3m", "5m", "15m")
INTERVAL_MS = {"1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000}
SPOT_KLINES_URL = "https://api.binance.com/api/v3/klines"
FUTURES_KLINES_URL = "https://fapi.binance.com/fapi/v1/klines"
MAX_SYMBOLS = 8
MAX_DAYS = 90
MAX_INTERVALS = 4


class HistoricalDownloadRefused(RuntimeError):
    pass


class HistoricalDownloadLimitExceeded(ValueError):
    pass


class HistoricalDownloadFailed(RuntimeError):
    pass


@dataclass(frozen=True)
class DownloadPlan:
    symbols: tuple[str, ...]
    market: str
    intervals: tuple[str, ...]
    start_date: str
    end_date: str
    output_root: Path
    resume: bool = False
    confirm: bool = False


@dataclass
class DownloadResult:
    download_id: str
    manifest_path: Path
    log_path: Path
    manifest: dict[str, Any]


HttpGet = Callable[[str, dict[str, Any]], list[list[Any]]]


def download_historical_data(plan: DownloadPlan, *, http_get: HttpGet | None = None, now_ms: int | None = None, sleep: Callable[[float], None] = time.sleep) -> DownloadResult:
    if not plan.confirm:
        raise HistoricalDownloadRefused("HISTORICAL_DOWNLOAD_REFUSED reason=CONFIRMATION_FLAG_MISSING")
    _validate_plan(plan)
    http_get = http_get or _public_http_get
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    download_id = f"hist_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid4().hex[:8]}"
    log_path = plan.output_root / "logs" / "historical_download" / f"{today_budapest()}_download.jsonl"
    _log(log_path, "download_started", {"download_id": download_id, "symbols": plan.symbols, "market": plan.market, "intervals": plan.intervals})
    manifest: dict[str, Any] = {
        "download_id": download_id,
        "symbols": list(plan.symbols),
        "market": plan.market,
        "intervals": list(plan.intervals),
        "requested_start": plan.start_date,
        "requested_end": plan.end_date,
        "source": SOURCE,
        "created_at": ts_budapest(),
        "downloader_version": DOWNLOADER_VERSION,
        "files": [],
        "validation_status": "PENDING",
    }
    try:
        for symbol in plan.symbols:
            for interval in plan.intervals:
                entry = _download_one(plan, symbol, interval, http_get=http_get, now_ms=now_ms, log_path=log_path, sleep=sleep)
                manifest["files"].append(entry)
                _log(log_path, "interval_completed", {"download_id": download_id, **entry})
        manifest["validation_status"] = "READY" if all(item["validation_status"] == "READY" for item in manifest["files"]) else "FAILED"
        manifest["actual_start"] = _first_non_empty(item.get("actual_start", "") for item in manifest["files"])
        manifest["actual_end"] = _last_non_empty(item.get("actual_end", "") for item in manifest["files"])
        manifest_path = _write_manifest(plan.output_root, download_id, manifest)
        _log(log_path, "download_completed", {"download_id": download_id, "validation_status": manifest["validation_status"], "manifest_path": str(manifest_path)})
        return DownloadResult(download_id, manifest_path, log_path, manifest)
    except Exception as exc:
        manifest["validation_status"] = "FAILED"
        manifest["error"] = str(exc)
        manifest_path = _write_manifest(plan.output_root, download_id, manifest)
        _log(log_path, "download_failed", {"download_id": download_id, "error": str(exc), "manifest_path": str(manifest_path)})
        raise


def _download_one(plan: DownloadPlan, symbol: str, interval: str, *, http_get: HttpGet, now_ms: int, log_path: Path, sleep: Callable[[float], None]) -> dict[str, Any]:
    output_path = candle_path(plan.output_root, plan.market, symbol, interval)
    existing = _read_existing(output_path) if plan.resume else []
    start_ms = _date_to_ms(plan.start_date)
    end_ms = min(_date_to_ms(plan.end_date, end_of_day=True), now_ms)
    if existing:
        last_open = max(_to_ms(row["open_time"]) for row in existing)
        start_ms = max(start_ms, last_open + INTERVAL_MS[interval])
    rows = list(existing)
    page_start = start_ms
    endpoint = _endpoint(plan.market)
    while page_start <= end_ms:
        params = {"symbol": symbol, "interval": interval, "startTime": page_start, "endTime": end_ms, "limit": 1000}
        page = _get_with_retry(http_get, endpoint, params, log_path=log_path, sleep=sleep)
        if not page:
            break
        converted = [_kline_to_row(item, symbol=symbol, market=plan.market, interval=interval) for item in page if int(item[6]) < now_ms]
        rows.extend(converted)
        _log(log_path, "page_downloaded", {"symbol": symbol, "market": plan.market, "interval": interval, "rows": len(converted), "start_ms": page_start})
        last_open_time = max(int(item[0]) for item in page)
        next_start = last_open_time + INTERVAL_MS[interval]
        if next_start <= page_start:
            break
        page_start = next_start
        if page_start > end_ms or len(page) < 1000:
            break
    duplicate_count = len(rows) - len({row["open_time"] for row in rows})
    rows = _dedupe_rows(rows)
    _atomic_write_csv(output_path, rows)
    validation = validate_candles(pd.DataFrame(rows), interval)
    status = "READY" if validation["valid"] else "FAILED"
    _log(log_path, "validation_completed", {"symbol": symbol, "market": plan.market, "interval": interval, "status": status, "issues": validation["issues"]})
    if status != "READY":
        raise HistoricalDownloadFailed("HISTORICAL_DATA_VALIDATION_FAILED")
    return {
        "symbol": symbol,
        "market": plan.market,
        "interval": interval,
        "path": str(output_path),
        "row_count": len(rows),
        "missing_candle_count": int(validation["missing_candles"]),
        "duplicate_count": duplicate_count,
        "actual_start": str(validation["start"]),
        "actual_end": str(validation["end"]),
        "sha256": file_sha256(output_path),
        "validation_status": status,
        "validation_issues": validation["issues"],
    }


def candle_path(root: str | Path, market: str, symbol: str, interval: str) -> Path:
    return Path(root) / market.lower() / symbol.upper() / interval / "candles.csv"


def _public_http_get(url: str, params: dict[str, Any]) -> list[list[Any]]:
    query = urllib.parse.urlencode(params)
    request = urllib.request.Request(f"{url}?{query}", headers={"User-Agent": "PowerSell-public-historical-downloader"})
    with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 public market-data only
        return json.loads(response.read().decode("utf-8"))


def _get_with_retry(http_get: HttpGet, url: str, params: dict[str, Any], *, log_path: Path, sleep: Callable[[float], None], max_attempts: int = 3) -> list[list[Any]]:
    for attempt in range(1, max_attempts + 1):
        try:
            return http_get(url, params)
        except Exception as exc:
            if attempt >= max_attempts:
                raise HistoricalDownloadFailed(f"HISTORICAL_DOWNLOAD_FAILED: {exc}") from exc
            delay = 0.25 * (2 ** (attempt - 1))
            _log(log_path, "retry", {"attempt": attempt, "delay_seconds": delay, "error": str(exc)})
            sleep(delay)
    return []


def _validate_plan(plan: DownloadPlan) -> None:
    if plan.market not in SUPPORTED_MARKETS:
        raise ValueError(f"HISTORICAL_MARKET_UNSUPPORTED: {plan.market}")
    if len(plan.symbols) > MAX_SYMBOLS or len(plan.intervals) > MAX_INTERVALS or (_date_to_ms(plan.end_date) - _date_to_ms(plan.start_date)) > MAX_DAYS * 24 * 60 * 60 * 1000:
        raise HistoricalDownloadLimitExceeded("HISTORICAL_DOWNLOAD_LIMIT_EXCEEDED")
    for symbol in plan.symbols:
        if "USDT" in symbol.upper():
            raise ValueError("USDT_PAIR_NOT_ALLOWED")
    for interval in plan.intervals:
        if interval not in SUPPORTED_INTERVALS:
            raise ValueError(f"HISTORICAL_INTERVAL_UNSUPPORTED: {interval}")


def _endpoint(market: str) -> str:
    return FUTURES_KLINES_URL if market == "futures" else SPOT_KLINES_URL


def _date_to_ms(value: str, *, end_of_day: bool = False) -> int:
    stamp = pd.Timestamp(value, tz="UTC")
    if end_of_day and len(value) == 10:
        stamp = stamp + pd.Timedelta(days=1) - pd.Timedelta(milliseconds=1)
    return int(stamp.timestamp() * 1000)


def _to_ms(value: Any) -> int:
    return int(pd.Timestamp(value).timestamp() * 1000)


def _kline_to_row(item: list[Any], *, symbol: str, market: str, interval: str) -> dict[str, Any]:
    return {
        "open_time": pd.to_datetime(int(item[0]), unit="ms", utc=True).isoformat(),
        "close_time": pd.to_datetime(int(item[6]), unit="ms", utc=True).isoformat(),
        "open": float(item[1]),
        "high": float(item[2]),
        "low": float(item[3]),
        "close": float(item[4]),
        "volume": float(item[5]),
        "quote_volume": float(item[7]) if len(item) > 7 else 0.0,
        "trades": int(item[8]) if len(item) > 8 else 0,
        "market": market,
        "symbol": symbol,
        "interval": interval,
        "source": SOURCE,
    }


def _dedupe_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_open: dict[str, dict[str, Any]] = {}
    for row in rows:
        by_open[str(row["open_time"])] = row
    return [by_open[key] for key in sorted(by_open)]


def _read_existing(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _atomic_write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fields = ["open_time", "close_time", "open", "high", "low", "close", "volume", "quote_volume", "trades", "market", "symbol", "interval", "source"]
    with tmp.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def _write_manifest(root: Path, download_id: str, manifest: dict[str, Any]) -> Path:
    path = root / "manifests" / f"{download_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _log(path: Path, event_type: str, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"timestamp_hu": ts_budapest(), "event_type": event_type, **payload}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _first_non_empty(values: Any) -> str:
    for value in values:
        if value:
            return str(value)
    return ""


def _last_non_empty(values: Any) -> str:
    found = ""
    for value in values:
        if value:
            found = str(value)
    return found
