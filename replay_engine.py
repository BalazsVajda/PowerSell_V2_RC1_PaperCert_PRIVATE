from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import pandas as pd

from candidate_ranker import rank_candidates
from historical_data_loader import load_historical_bundle
from historical_data_schema import (
    AUTO_PARAMETER_OPTIMIZATION,
    HISTORICAL_DATA_SOURCE,
    LIVE_BLOCKED,
    REPLAY_LOOKAHEAD_VIOLATION,
    ReplayRequest,
)
from indicators import add_indicators
from market_regime_detector import detect_market_regime
from replay_clock import assert_no_lookahead, closed_slice, future_slice
from replay_execution_model import ReplayExecutionModel
from replay_report import write_replay_reports
from risk_manager import RiskManager
from strategy_conflict_resolver import resolve_conflicts
from strategy_performance_tracker import EventStore, build_performance_payload
from strategy_protocol import StrategyScanContext, candidate_to_setup
from strategy_registry import StrategyRegistry, build_default_registry
from time_utils import ts_budapest


@dataclass
class ReplayResult:
    run_id: str
    output_dir: Path
    payload: dict[str, Any]
    reports: dict[str, Path]


def run_replay(request: ReplayRequest, *, registry: StrategyRegistry | None = None) -> ReplayResult:
    bundle = load_historical_bundle(
        request.data_root,
        symbols=request.symbols,
        markets=("SPOT",),
        timeframes=("1m", "3m", "5m", "15m"),
        start_date=request.start_date,
        end_date=request.end_date,
        require_all=False,
    )
    invalid_labels = {f"{entry.symbol}:{entry.market}:{entry.timeframe}" for entry in bundle.manifest if entry.issues}
    for label in invalid_labels:
        bundle.frames.pop(label, None)
    registry = registry or build_default_registry(enable_breakout_momentum=True)
    risk = RiskManager()
    execution = ReplayExecutionModel()
    event_store = EventStore()
    no_lookahead_valid = True
    invalid_reasons: list[str] = []
    registered = registry.names()
    for symbol in request.symbols:
        label5 = f"{symbol}:SPOT:5m"
        if label5 not in bundle.frames:
            invalid_reasons.append(f"HISTORICAL_DATA_MISSING: {label5}")
            continue
        frame5 = add_indicators(bundle.frames[label5])
        timestamps = tuple(pd.to_datetime(frame5["timestamp"], utc=True).iloc[120:])
        for timestamp in timestamps:
            try:
                data = _context_data(bundle.frames, symbol, timestamp)
                if "5m" not in data or "15m" not in data:
                    continue
                assert_no_lookahead(data["5m"], timestamp)
                regime = detect_market_regime(data["5m"], data.get("15m"), data.get("1m")).regime
                candidates = []
                for strategy in registry.all():
                    if request.strategy_name and strategy.name != request.strategy_name:
                        continue
                    if "SPOT" not in strategy.markets:
                        continue
                    if regime not in strategy.allowed_regimes:
                        continue
                    context = StrategyScanContext(symbol=symbol, market="SPOT", market_regime=regime, data=data, equity_usdc=risk.paper_total_equity_usdc)
                    scanned = strategy.scan(context)
                    if not scanned:
                        reject_decision = _scan_reject_decision(strategy, symbol, "SPOT", regime)
                        if reject_decision:
                            event_store.decisions.append(reject_decision)
                    candidates.extend(scanned)
                candidates = resolve_conflicts(rank_candidates(candidates, min_rr_after_fee_slippage=risk.min_rr))
                for candidate in candidates[:1]:
                    setup = candidate_to_setup(candidate)
                    decision_id = f"DR-REPLAY-{uuid4().hex[:10]}"
                    risk_decision = risk.validate_setup(setup)
                    decision = {
                        "decision_id": decision_id,
                        "timestamp_hu": ts_budapest(),
                        "event_type": "candidate_risk_accepted" if risk_decision.ok else "candidate_rejected",
                        "strategy_name": candidate.strategy_name,
                        "strategy_version": candidate.strategy_version,
                        "market_regime": regime,
                        "market_data_source": HISTORICAL_DATA_SOURCE,
                        "symbol": symbol,
                        "market": "SPOT",
                        "side": setup.direction,
                        "hard_rule_result": "PASS" if risk_decision.ok else "FAIL",
                        "risk_reasons": [] if risk_decision.ok else [risk_decision.reason],
                    }
                    if not risk_decision.ok or risk_decision.position_size is None:
                        event_store.decisions.append(decision)
                        continue
                    future = future_slice(frame5, timestamp, limit=20)
                    fill = execution.execute(setup, risk_decision.position_size, future)
                    order_id = f"REPLAY-ORDER-{decision_id}"
                    decision["paper_order"] = {"order_id": order_id}
                    event_store.decisions.append(decision)
                    for index, event in enumerate(fill.events):
                        payload = dict(event)
                        payload["event_id"] = f"REPLAY-EVENT-{decision_id}-{index}"
                        payload["order_id"] = order_id
                        payload["source_order_id"] = order_id
                        payload["decision_id"] = decision_id
                        payload["strategy"] = setup.strategy
                        payload["market_data_source"] = HISTORICAL_DATA_SOURCE
                        event_store.paper_events.append({"event_type": payload["event_type"], "event_id": payload["event_id"], "payload": payload})
            except ValueError as exc:
                if REPLAY_LOOKAHEAD_VIOLATION in str(exc):
                    no_lookahead_valid = False
                    invalid_reasons.append(REPLAY_LOOKAHEAD_VIOLATION)
                    break
                raise
    performance = build_performance_payload(event_store)
    run_id = _run_id(request)
    output_dir = request.output_root / run_id
    payload = {
        "run_id": run_id,
        "generated_at": ts_budapest(),
        "market_data_source": HISTORICAL_DATA_SOURCE,
        "auto_parameter_optimization": AUTO_PARAMETER_OPTIMIZATION,
        "live_blocked": LIVE_BLOCKED,
        "execution_enabled": False,
        "can_live_execute": False,
        "registered_strategies": registered,
        "input_manifest": bundle.manifest_dicts(),
        "data_issues": bundle.issues,
        "no_lookahead_valid": no_lookahead_valid,
        "invalid_reasons": sorted(set(invalid_reasons)),
        "intrabar_rule": "conservative_sl_first",
        "performance": performance,
        "replay_vs_paper": compare_replay_paper(performance),
    }
    reports = write_replay_reports(output_dir, payload)
    return ReplayResult(run_id=run_id, output_dir=output_dir, payload=payload, reports=reports)


def compare_replay_paper(performance: dict[str, Any], paper_performance: dict[str, Any] | None = None) -> dict[str, Any]:
    paper_performance = paper_performance or {}
    out: dict[str, Any] = {"simulation_reality_gap": False, "strategies": {}}
    for strategy, item in performance.items():
        replay_metrics = item.get("metrics", {})
        paper_metrics = paper_performance.get(strategy, {}).get("metrics", {})
        hist_exp = float(replay_metrics.get("expectancy_r", 0.0) or 0.0)
        paper_exp = float(paper_metrics.get("expectancy_r", 0.0) or 0.0)
        fill_delta = float(replay_metrics.get("fill_rate", 0.0) or 0.0) - float(paper_metrics.get("fill_rate", 0.0) or 0.0)
        slippage_delta = float(replay_metrics.get("average_slippage_usdc", 0.0) or 0.0) - float(paper_metrics.get("average_slippage_usdc", 0.0) or 0.0)
        gap = abs(hist_exp - paper_exp) > 0.5 or abs(fill_delta) > 0.5
        out["simulation_reality_gap"] = bool(out["simulation_reality_gap"] or gap)
        out["strategies"][strategy] = {
            "historical_expectancy_r": hist_exp,
            "live_public_paper_expectancy_r": paper_exp,
            "fill_rate_delta": round(fill_delta, 6),
            "slippage_delta": round(slippage_delta, 6),
            "simulation_reality_gap": gap,
        }
    return out


def _context_data(frames: dict[str, pd.DataFrame], symbol: str, timestamp: pd.Timestamp) -> dict[str, pd.DataFrame]:
    data: dict[str, pd.DataFrame] = {}
    for timeframe in ("1m", "3m", "5m", "15m"):
        label = f"{symbol}:SPOT:{timeframe}"
        if label not in frames:
            continue
        sliced = closed_slice(frames[label], timestamp, warmup_candles=20)
        if sliced.empty:
            continue
        data[timeframe] = add_indicators(sliced)
    return data


def _scan_reject_decision(strategy: Any, symbol: str, market: str, regime: str) -> dict[str, Any] | None:
    decision = getattr(strategy, "last_decision", None)
    reject = getattr(decision, "reject", None)
    if reject is None:
        return None
    reason = str(getattr(reject, "reason", "") or "UNKNOWN")
    gate = getattr(decision, "gate", {}) if isinstance(getattr(decision, "gate", {}), dict) else {}
    payload = {
        "decision_id": f"DR-REPLAY-REJECT-{uuid4().hex[:10]}",
        "timestamp_hu": ts_budapest(),
        "event_type": "candidate_rejected",
        "strategy_name": getattr(strategy, "name", ""),
        "strategy_version": getattr(strategy, "version", ""),
        "market_regime": regime,
        "market_data_source": HISTORICAL_DATA_SOURCE,
        "symbol": symbol,
        "market": market,
        "side": str(getattr(reject, "direction", "") or gate.get("side") or ""),
        "hard_rule_result": "FAIL",
        "risk_reasons": [reason],
        "reason": reason,
        "final_action": "NO_TRADE",
        "execution_status": "NOT_EXECUTED",
    }
    payload.update(gate)
    payload["reject_reason"] = reason
    return payload


def _run_id(request: ReplayRequest) -> str:
    digest = hashlib.sha256()
    digest.update(str(request.data_root).encode("utf-8", errors="replace"))
    digest.update(",".join(request.symbols).encode("utf-8"))
    digest.update(str(request.start_date).encode("ascii", errors="ignore"))
    digest.update(str(request.end_date).encode("ascii", errors="ignore"))
    digest.update(str(request.strategy_name).encode("utf-8"))
    return f"replay_{digest.hexdigest()[:12]}"
