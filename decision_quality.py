from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from indicators import atr, ema, rsi
from safe_log_writer import safe_append_jsonl
from time_utils import today_budapest, ts_budapest

TIMEFRAMES = ("1m", "5m", "15m")
EMA_PERIODS = (7, 25, 50, 99, 200)

NUMERIC_QUALITY_FIELDS = tuple(
    [f"price_{timeframe}" for timeframe in TIMEFRAMES]
    + [f"rsi_{timeframe}" for timeframe in TIMEFRAMES]
    + [f"atr_14_{timeframe}" for timeframe in TIMEFRAMES]
    + [
        f"ema{period}_{timeframe}"
        for timeframe in TIMEFRAMES
        for period in EMA_PERIODS
    ]
    + [f"price_to_ema25_pct_{timeframe}" for timeframe in TIMEFRAMES]
    + [
        "hypothetical_entry",
        "hypothetical_sl",
        "hypothetical_tp1",
        "hypothetical_tp2",
        "hypothetical_rr",
    ]
)

TEXT_QUALITY_FIELDS = (
    "setup_id",
    "hypothesis_source",
    "primary_timeframe",
    "source_candle_time",
    "source_candle_time_1m",
    "source_candle_time_5m",
    "source_candle_time_15m",
)

DECISION_QUALITY_FIELDS = (
    *TEXT_QUALITY_FIELDS,
    "unique_setup",
    "indicator_snapshot",
    *NUMERIC_QUALITY_FIELDS,
)


def build_quality_metadata(
    *,
    symbol: str,
    market: str,
    strategy_name: str,
    strategy_version: str = "",
    side: str = "",
    market_regime: str = "",
    data: Mapping[str, pd.DataFrame] | None = None,
    candidate: Any | None = None,
    reject_reason: str = "",
    extra_metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    metadata = dict(extra_metadata or {})
    snapshot = build_indicator_snapshot(data or {})
    metadata.update(snapshot)

    resolved_side = str(
        side
        or _get(candidate, "side")
        or _get(candidate, "direction")
        or metadata.get("side")
        or ""
    ).upper()
    primary_timeframe = _primary_timeframe(
        strategy_name,
        candidate=candidate,
        metadata=metadata,
    )
    source_candle_time = str(
        metadata.get(f"source_candle_time_{primary_timeframe}")
        or metadata.get("source_candle_time_5m")
        or metadata.get("source_candle_time_1m")
        or metadata.get("source_candle_time_15m")
        or ""
    )

    levels = _hypothetical_levels(
        candidate=candidate,
        metadata=metadata,
        side=resolved_side,
        primary_timeframe=primary_timeframe,
    )

    setup_payload = {
        "strategy_name": str(strategy_name or ""),
        "strategy_version": str(strategy_version or ""),
        "symbol": str(symbol or ""),
        "market": str(market or ""),
        "side": resolved_side,
        "market_regime": str(market_regime or metadata.get("market_regime") or ""),
        "primary_timeframe": primary_timeframe,
        "source_candle_time": source_candle_time,
        "entry": levels["hypothetical_entry"],
        "sl": levels["hypothetical_sl"],
        "tp1": levels["hypothetical_tp1"],
        "tp2": levels["hypothetical_tp2"],
    }

    metadata.update(levels)
    metadata.update(
        {
            "setup_id": deterministic_setup_id(setup_payload),
            "unique_setup": bool(metadata.get("unique_setup", False)),
            "primary_timeframe": primary_timeframe,
            "source_candle_time": source_candle_time,
            "market_regime": str(
                market_regime or metadata.get("market_regime") or ""
            ),
            "reject_reason": str(
                reject_reason or metadata.get("reject_reason") or ""
            ),
        }
    )
    return metadata


def build_indicator_snapshot(
    data: Mapping[str, pd.DataFrame],
) -> dict[str, Any]:
    nested: dict[str, dict[str, Any]] = {}
    flat: dict[str, Any] = {}

    for timeframe in TIMEFRAMES:
        frame = data.get(timeframe)
        values = _timeframe_snapshot(frame)
        nested[timeframe] = values

        flat[f"source_candle_time_{timeframe}"] = values["source_candle_time"]
        flat[f"price_{timeframe}"] = values["price"]
        flat[f"rsi_{timeframe}"] = values["rsi_14"]
        flat[f"atr_14_{timeframe}"] = values["atr_14"]
        flat[f"price_to_ema25_pct_{timeframe}"] = values[
            "price_to_ema25_pct"
        ]
        for period in EMA_PERIODS:
            flat[f"ema{period}_{timeframe}"] = values[f"ema_{period}"]

    return {"indicator_snapshot": nested, **flat}


def deterministic_setup_id(payload: Mapping[str, Any]) -> str:
    normalized = {
        str(key): _stable_value(value)
        for key, value in sorted(payload.items(), key=lambda item: str(item[0]))
    }
    encoded = json.dumps(
        normalized,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"SU-{hashlib.sha256(encoded).hexdigest()[:24]}"


class DecisionQualityLogger:
    def __init__(self, log_dir: str | Path) -> None:
        self.base_dir = Path(log_dir) / "decision_quality"
        self.path = self.base_dir / f"{today_budapest()}_decision_quality.jsonl"
        self._seen_setup_ids = self._load_seen_setup_ids()

    def log(self, status: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        row = canonical_quality_record(status, payload)
        setup_id = str(row.get("setup_id") or "")

        is_new = bool(setup_id and setup_id not in self._seen_setup_ids)
        row["unique_setup"] = is_new
        if setup_id:
            self._seen_setup_ids.add(setup_id)

        safe_append_jsonl(self.path, row)
        return row

    def _load_seen_setup_ids(self) -> set[str]:
        seen: set[str] = set()
        if not self.base_dir.exists():
            return seen

        for path in sorted(self.base_dir.glob("*_decision_quality.jsonl")):
            try:
                with path.open("r", encoding="utf-8") as handle:
                    for line in handle:
                        try:
                            row = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        setup_id = str(row.get("setup_id") or "")
                        if setup_id:
                            seen.add(setup_id)
            except OSError:
                continue
        return seen


def canonical_quality_record(
    status: str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    source = dict(payload)
    candidate = (
        dict(source.get("candidate") or {})
        if isinstance(source.get("candidate"), Mapping)
        else {}
    )
    candidate_metadata = (
        dict(candidate.get("metadata") or {})
        if isinstance(candidate.get("metadata"), Mapping)
        else {}
    )
    direct_metadata = (
        dict(source.get("metadata") or {})
        if isinstance(source.get("metadata"), Mapping)
        else {}
    )

    merged_metadata = {**candidate_metadata, **direct_metadata}

    row: dict[str, Any] = {
        "timestamp_hu": str(source.get("timestamp_hu") or ts_budapest()),
        "status": str(status or "").upper(),
        "event_type": str(source.get("event_type") or ""),
        "decision_id": str(
            source.get("decision_id")
            or candidate.get("decision_id")
            or merged_metadata.get("decision_id")
            or ""
        ),
        "setup_id": str(
            source.get("setup_id")
            or candidate.get("setup_id")
            or merged_metadata.get("setup_id")
            or ""
        ),
        "unique_setup": False,
        "cycle": source.get("cycle", ""),
        "symbol": str(
            source.get("symbol")
            or candidate.get("symbol")
            or merged_metadata.get("symbol")
            or ""
        ),
        "market": str(
            source.get("market")
            or candidate.get("market")
            or merged_metadata.get("market")
            or ""
        ),
        "side": str(
            source.get("side")
            or source.get("direction")
            or candidate.get("side")
            or candidate.get("direction")
            or merged_metadata.get("side")
            or ""
        ),
        "strategy_name": str(
            source.get("strategy_name")
            or source.get("strategy")
            or candidate.get("strategy_name")
            or candidate.get("strategy")
            or merged_metadata.get("strategy_name")
            or ""
        ),
        "strategy_version": str(
            source.get("strategy_version")
            or candidate.get("strategy_version")
            or merged_metadata.get("strategy_version")
            or ""
        ),
        "market_regime": str(
            source.get("market_regime")
            or candidate.get("market_regime")
            or merged_metadata.get("market_regime")
            or ""
        ),
        "market_data_source": str(
            source.get("market_data_source")
            or candidate.get("market_data_source")
            or merged_metadata.get("market_data_source")
            or "UNKNOWN"
        ),
        "reject_reason": str(
            source.get("reject_reason")
            or source.get("reason")
            or merged_metadata.get("reject_reason")
            or ""
        ),
    }

    for field in DECISION_QUALITY_FIELDS:
        if field in {"setup_id", "unique_setup"}:
            continue
        row[field] = _pick(
            field,
            source,
            candidate,
            merged_metadata,
        )

    if not row["setup_id"]:
        row["setup_id"] = deterministic_setup_id(
            {
                "strategy_name": row["strategy_name"],
                "strategy_version": row["strategy_version"],
                "symbol": row["symbol"],
                "market": row["market"],
                "side": row["side"],
                "market_regime": row["market_regime"],
                "primary_timeframe": row.get("primary_timeframe"),
                "source_candle_time": row.get("source_candle_time"),
                "entry": row.get("hypothetical_entry"),
                "sl": row.get("hypothetical_sl"),
                "tp1": row.get("hypothetical_tp1"),
                "tp2": row.get("hypothetical_tp2"),
            }
        )
    return row


def _timeframe_snapshot(frame: pd.DataFrame | None) -> dict[str, Any]:
    empty = {
        "source_candle_time": "",
        "price": None,
        "rsi_14": None,
        "atr_14": None,
        "price_to_ema25_pct": None,
        **{f"ema_{period}": None for period in EMA_PERIODS},
    }
    if frame is None or frame.empty or "close" not in frame.columns:
        return empty

    close = pd.to_numeric(frame["close"], errors="coerce")
    if close.dropna().empty:
        return empty

    price = _nullable_float(close.iloc[-1])
    last = frame.iloc[-1]
    out = dict(empty)
    out["source_candle_time"] = _source_time(last, frame)
    out["price"] = price

    try:
        out["rsi_14"] = _nullable_float(rsi(close, 14).iloc[-1])
    except Exception:
        out["rsi_14"] = _nullable_float(last.get("rsi_14"))

    try:
        if all(column in frame.columns for column in ("high", "low", "close")):
            out["atr_14"] = _nullable_float(atr(frame, 14).iloc[-1])
    except Exception:
        out["atr_14"] = _nullable_float(last.get("atr_14"))

    for period in EMA_PERIODS:
        try:
            out[f"ema_{period}"] = _nullable_float(ema(close, period).iloc[-1])
        except Exception:
            out[f"ema_{period}"] = _nullable_float(
                last.get(f"ema_{period}")
            )

    ema25 = out["ema_25"]
    if price is not None and ema25 not in (None, 0):
        out["price_to_ema25_pct"] = round(
            ((price - float(ema25)) / float(ema25)) * 100.0,
            8,
        )
    return out


def _hypothetical_levels(
    *,
    candidate: Any | None,
    metadata: Mapping[str, Any],
    side: str,
    primary_timeframe: str,
) -> dict[str, Any]:
    entry = _first_number(
        _get(candidate, "entry"),
        _get(candidate, "entry_mid"),
        metadata.get("entry"),
        metadata.get("entry_mid"),
        metadata.get("hypothetical_entry"),
    )
    sl = _first_number(
        _get(candidate, "sl"),
        metadata.get("sl"),
        metadata.get("hypothetical_sl"),
    )
    tp1 = _first_number(
        _get(candidate, "tp1"),
        metadata.get("tp1"),
        metadata.get("hypothetical_tp1"),
    )
    tp2 = _first_number(
        _get(candidate, "tp2"),
        metadata.get("tp2"),
        metadata.get("hypothetical_tp2"),
    )

    if all(value is not None for value in (entry, sl, tp1, tp2)):
        return {
            "hypothesis_source": "STRATEGY_LEVELS",
            "hypothetical_entry": entry,
            "hypothetical_sl": sl,
            "hypothetical_tp1": tp1,
            "hypothetical_tp2": tp2,
            "hypothetical_rr": _rr(side, entry, sl, tp2),
        }

    price = _nullable_float(metadata.get(f"price_{primary_timeframe}"))
    atr14 = _nullable_float(metadata.get(f"atr_14_{primary_timeframe}"))
    if side not in {"LONG", "SHORT"} or price is None or atr14 is None or atr14 <= 0:
        return {
            "hypothesis_source": "UNAVAILABLE",
            "hypothetical_entry": entry,
            "hypothetical_sl": sl,
            "hypothetical_tp1": tp1,
            "hypothetical_tp2": tp2,
            "hypothetical_rr": None,
        }

    if side == "LONG":
        generic_sl = price - atr14
        generic_tp1 = price + atr14
        generic_tp2 = price + 2.0 * atr14
    else:
        generic_sl = price + atr14
        generic_tp1 = price - atr14
        generic_tp2 = price - 2.0 * atr14

    return {
        "hypothesis_source": "GENERIC_ATR_OBSERVER",
        "hypothetical_entry": round(price, 10),
        "hypothetical_sl": round(generic_sl, 10),
        "hypothetical_tp1": round(generic_tp1, 10),
        "hypothetical_tp2": round(generic_tp2, 10),
        "hypothetical_rr": 2.0,
    }


def _primary_timeframe(
    strategy_name: str,
    *,
    candidate: Any | None,
    metadata: Mapping[str, Any],
) -> str:
    explicit = str(
        metadata.get("timeframe_primary")
        or _get(_get(candidate, "setup"), "timeframe_primary")
        or ""
    )
    if explicit in TIMEFRAMES:
        return explicit
    if str(strategy_name) == "quick_scalp_pullback":
        return "1m"
    return "5m"


def _source_time(last: pd.Series, frame: pd.DataFrame) -> str:
    for key in (
        "close_time",
        "open_time",
        "timestamp",
        "time",
        "datetime",
        "date",
    ):
        value = last.get(key)
        if value is not None and str(value) not in {"", "NaT", "nan"}:
            try:
                return pd.Timestamp(value).isoformat()
            except Exception:
                return str(value)

    index_value = frame.index[-1]
    try:
        return pd.Timestamp(index_value).isoformat()
    except Exception:
        return str(index_value)


def _pick(
    field: str,
    source: Mapping[str, Any],
    candidate: Mapping[str, Any],
    metadata: Mapping[str, Any],
) -> Any:
    if field in source:
        return source[field]
    if field in candidate:
        return candidate[field]
    return metadata.get(field)


def _get(obj: Any, name: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, Mapping):
        return obj.get(name)
    return getattr(obj, name, None)


def _first_number(*values: Any) -> float | None:
    for value in values:
        number = _nullable_float(value)
        if number is not None:
            return number
    return None


def _nullable_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(number):
        return None
    return round(number, 10)


def _rr(
    side: str,
    entry: float | None,
    sl: float | None,
    tp2: float | None,
) -> float | None:
    if entry is None or sl is None or tp2 is None:
        return None
    risk = entry - sl if side == "LONG" else sl - entry
    reward = tp2 - entry if side == "LONG" else entry - tp2
    if risk <= 0:
        return None
    return round(reward / risk, 8)


def _stable_value(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 10)
    if isinstance(value, Mapping):
        return {
            str(key): _stable_value(item)
            for key, item in sorted(
                value.items(),
                key=lambda pair: str(pair[0]),
            )
        }
    if isinstance(value, (list, tuple)):
        return [_stable_value(item) for item in value]
    return value
