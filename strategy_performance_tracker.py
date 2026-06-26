from __future__ import annotations

import csv
import json
import os
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from strategy_performance_schema import (
    DEFAULT_STRATEGY_VERSION,
    LIVE_SOURCE,
    OFFLINE_SOURCE,
    STRATEGIES,
    StrategyMetrics,
)
from strategy_promotion_gate import evaluate_promotion
from strategy_scorecard import score_strategy
from time_utils import today_budapest, ts_budapest


@dataclass
class StrategyPerformanceState:
    generated_at: str
    strategies: dict[str, dict[str, Any]]
    auto_weighting: bool = False


@dataclass
class TradeRecord:
    event_id: str
    strategy_name: str
    strategy_version: str
    market_data_source: str
    decision_id: str = ""
    symbol: str = ""
    market: str = ""
    side: str = ""
    market_regime: str = ""
    realized_pnl_usdc: float = 0.0
    planned_risk_usdc: float = 0.0
    realized_r: float | None = None
    fee_usdc: float = 0.0
    slippage_usdc: float = 0.0
    risk_deviation_pct: float = 0.0
    duration_seconds: float = 0.0
    exit_reason: str = ""
    closed_at: str = ""


@dataclass
class EventStore:
    decisions: list[dict[str, Any]] = field(default_factory=list)
    paper_events: list[dict[str, Any]] = field(default_factory=list)


def rebuild_strategy_performance(
    project_root: str | Path,
    *,
    source_log_roots: Iterable[str | Path] | None = None,
    strategy_name: str | None = None,
) -> StrategyPerformanceState:
    root = Path(project_root)
    events = load_events(root, source_log_roots=source_log_roots)
    payload = build_performance_payload(events, strategy_name=strategy_name)
    state = StrategyPerformanceState(generated_at=ts_budapest(), strategies=payload, auto_weighting=False)
    write_state(root, state)
    write_performance_logs(root, state)
    write_report(root, state)
    return state


def load_strategy_performance(project_root: str | Path) -> StrategyPerformanceState:
    path = Path(project_root) / "state" / "strategy_performance.json"
    if not path.exists():
        return rebuild_strategy_performance(project_root)
    data = json.loads(path.read_text(encoding="utf-8"))
    return StrategyPerformanceState(
        generated_at=str(data.get("generated_at", "")),
        strategies=dict(data.get("strategies", {})),
        auto_weighting=bool(data.get("auto_weighting", False)),
    )


def strategy_performance_is_stale(
    project_root: str | Path,
    *,
    source_log_roots: Iterable[str | Path] | None = None,
) -> bool:
    root = Path(project_root)
    state_path = root / "state" / "strategy_performance.json"
    if not state_path.exists():
        return True

    latest_source_mtime = 0.0
    for log_root in _source_roots(root, source_log_roots):
        for pattern in (
            ("decision_journal", "*_decisions.jsonl"),
            ("paper", "*_paper_events.csv"),
        ):
            for path in (log_root / pattern[0]).glob(pattern[1]):
                try:
                    latest_source_mtime = max(latest_source_mtime, path.stat().st_mtime)
                except OSError:
                    continue

    return latest_source_mtime > state_path.stat().st_mtime


def load_events(project_root: str | Path, *, source_log_roots: Iterable[str | Path] | None = None) -> EventStore:
    roots = _source_roots(Path(project_root), source_log_roots)
    decisions: list[dict[str, Any]] = []
    paper_events: list[dict[str, Any]] = []
    seen_decisions: set[str] = set()
    seen_paper: set[str] = set()
    for log_root in roots:
        for path in sorted((log_root / "decision_journal").glob("*_decisions.jsonl")):
            for row in _read_jsonl(path):
                key = str(row.get("decision_id", "")) + "|" + str(row.get("event_type", "")) + "|" + str(row.get("timestamp_hu", ""))
                if key in seen_decisions:
                    continue
                seen_decisions.add(key)
                decisions.append(row)
        for path in sorted((log_root / "paper").glob("*_paper_events.csv")):
            for row in _read_paper_csv(path):
                payload = row.get("payload", {})
                event_id = str(payload.get("event_id") or row.get("event_id") or "")
                key = event_id or (str(row.get("event_type", "")) + "|" + str(row.get("order_id", "")) + "|" + str(row.get("position_id", "")) + "|" + str(row.get("timestamp_budapest", "")))
                if key in seen_paper:
                    continue
                seen_paper.add(key)
                paper_events.append(row)
    return EventStore(decisions=decisions, paper_events=paper_events)


def build_performance_payload(events: EventStore, *, strategy_name: str | None = None) -> dict[str, dict[str, Any]]:
    selected = [strategy_name] if strategy_name else list(STRATEGIES)
    context = _decision_context(events.decisions)
    trades = _closed_trades(events.paper_events, context)
    payload: dict[str, dict[str, Any]] = {}
    for name in selected:
        strategy_decisions = [item for item in events.decisions if _strategy(item) == name]
        strategy_trades = [item for item in trades if item.strategy_name == name]
        metrics = calculate_metrics(name, strategy_decisions, events.paper_events, strategy_trades)
        score = score_strategy(metrics)
        promotion = evaluate_promotion(metrics)
        payload[name] = {
            "metrics": metrics.to_dict(),
            "scorecard": score.to_dict(),
            "promotion": promotion.to_dict(),
        }
    return payload


def calculate_metrics(
    strategy_name: str,
    decisions: list[dict[str, Any]],
    paper_events: list[dict[str, Any]],
    trades: list[TradeRecord],
    *,
    scope: str = "lifetime",
) -> StrategyMetrics:
    version = _first([_version(item) for item in decisions], DEFAULT_STRATEGY_VERSION)
    metrics = StrategyMetrics(strategy_name=strategy_name, strategy_version=version, scope=scope)
    metrics.decisions = len(decisions)
    metrics.candidates = sum(1 for item in decisions if str(item.get("event_type", "")).startswith("candidate_"))
    metrics.risk_accepted = sum(1 for item in decisions if item.get("event_type") == "candidate_risk_accepted" or item.get("hard_rule_result") == "PASS")
    metrics.risk_rejected = sum(1 for item in decisions if item.get("hard_rule_result") == "FAIL")
    metrics.orders_placed = _count_paper_events(paper_events, strategy_name, {"PAPER_ORDER_PLACED"})
    metrics.orders_filled = _count_paper_events(paper_events, strategy_name, {"PAPER_ORDER_FILLED"})
    metrics.orders_expired = _count_paper_events(paper_events, strategy_name, {"PAPER_ORDER_CANCELLED", "PAPER_ORDER_EXPIRED", "PAPER_ORDER_EXPIRED_RECOVERY"})
    metrics.trades_closed = len(trades)
    metrics.wins = sum(1 for trade in trades if trade.realized_pnl_usdc > 0)
    metrics.losses = sum(1 for trade in trades if trade.realized_pnl_usdc < 0)
    metrics.breakeven = sum(1 for trade in trades if trade.realized_pnl_usdc == 0)
    metrics.win_rate = round(metrics.wins / metrics.trades_closed, 6) if metrics.trades_closed else 0.0
    metrics.fill_rate = round(metrics.orders_filled / metrics.orders_placed, 6) if metrics.orders_placed else 0.0
    metrics.net_pnl_usdc = round(sum(trade.realized_pnl_usdc for trade in trades), 6)
    metrics.gross_profit_usdc = round(sum(max(0.0, trade.realized_pnl_usdc) for trade in trades), 6)
    metrics.gross_loss_usdc = round(abs(sum(min(0.0, trade.realized_pnl_usdc) for trade in trades)), 6)
    metrics.profit_factor = round(metrics.gross_profit_usdc / metrics.gross_loss_usdc, 6) if metrics.gross_loss_usdc else (999.0 if metrics.gross_profit_usdc else 0.0)
    metrics.expectancy_usdc = round(metrics.net_pnl_usdc / metrics.trades_closed, 6) if metrics.trades_closed else 0.0
    r_values = [trade.realized_r for trade in trades if trade.realized_r is not None]
    metrics.expectancy_r = round(sum(r_values) / len(r_values), 6) if r_values else 0.0
    metrics.average_r = metrics.expectancy_r
    wins_r = [value for value in r_values if value > 0]
    losses_r = [value for value in r_values if value < 0]
    metrics.average_win_r = round(sum(wins_r) / len(wins_r), 6) if wins_r else 0.0
    metrics.average_loss_r = round(sum(losses_r) / len(losses_r), 6) if losses_r else 0.0
    metrics.max_drawdown_usdc, metrics.max_drawdown_pct = _drawdown(trades)
    metrics.max_consecutive_losses = _max_consecutive_losses(trades)
    metrics.average_trade_duration_seconds = _average([trade.duration_seconds for trade in trades])
    metrics.average_fee_usdc = _average([trade.fee_usdc for trade in trades])
    metrics.average_slippage_usdc = _average([trade.slippage_usdc for trade in trades])
    metrics.average_risk_deviation_pct = _average([trade.risk_deviation_pct for trade in trades])
    metrics.timeout_events = sum(1 for item in decisions if "TIMEOUT" in str(item.get("notes", "")) or "TIMEOUT" in str(item.get("next_check_condition", "")))
    metrics.false_breakout_events = sum(1 for item in decisions if "FALSE_BREAKOUT" in str(item.get("notes", "")) or "FALSE_BREAKOUT" in str(item.get("outcome", "")))
    metrics.reject_reasons = _reason_counts(decisions, rejected=True)
    metrics.exit_reasons = _exit_counts(trades)
    metrics.breakdowns = _breakdowns(decisions, trades)
    metrics.sample_status = "OK" if metrics.trades_closed >= 30 else "INSUFFICIENT_SAMPLE"
    return metrics


def write_state(project_root: str | Path, state: StrategyPerformanceState) -> Path:
    path = Path(project_root) / "state" / "strategy_performance.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_state_dict(state), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def write_performance_logs(project_root: str | Path, state: StrategyPerformanceState) -> None:
    base = Path(project_root) / "logs" / "performance"
    metrics_path = base / f"{today_budapest()}_strategy_metrics.jsonl"
    events_path = base / f"{today_budapest()}_strategy_events.jsonl"
    base.mkdir(parents=True, exist_ok=True)
    metric_rows = []
    event_rows = []
    for name, item in state.strategies.items():
        metric_rows.append({"generated_at": state.generated_at, "strategy_name": name, **item["metrics"]})
        event_rows.append({"generated_at": state.generated_at, "strategy_name": name, "promotion": item["promotion"], "scorecard": item["scorecard"]})
    metrics_path.write_text("\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True) for row in metric_rows) + ("\n" if metric_rows else ""), encoding="utf-8")
    events_path.write_text("\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True) for row in event_rows) + ("\n" if event_rows else ""), encoding="utf-8")


def write_report(project_root: str | Path, state: StrategyPerformanceState) -> Path:
    path = Path(project_root) / "reports" / "strategy_performance_report.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Strategy Performance Report", "", f"Generated: {state.generated_at}", "", f"AUTO_STRATEGY_WEIGHTING={str(state.auto_weighting).lower()}", ""]
    for name, item in state.strategies.items():
        metrics = item["metrics"]
        promotion = item["promotion"]
        lines.extend(
            [
                f"## {name} / {metrics.get('strategy_version', DEFAULT_STRATEGY_VERSION)}",
                "",
                f"- sample size: {metrics.get('trades_closed', 0)} closed trades ({metrics.get('sample_status', '')})",
                f"- PnL: {metrics.get('net_pnl_usdc', 0)} USDC",
                f"- expectancy: {metrics.get('expectancy_usdc', 0)} USDC / {metrics.get('expectancy_r', 0)} R",
                f"- profit factor: {metrics.get('profit_factor', 0)}",
                f"- win rate: {metrics.get('win_rate', 0)}",
                f"- drawdown: {metrics.get('max_drawdown_usdc', 0)} USDC / {metrics.get('max_drawdown_pct', 0)}%",
                f"- regime breakdown: {json.dumps(metrics.get('breakdowns', {}).get('market_regime', {}), ensure_ascii=False, sort_keys=True)}",
                f"- reject reasons: {json.dumps(metrics.get('reject_reasons', {}), ensure_ascii=False, sort_keys=True)}",
                f"- exit reasons: {json.dumps(metrics.get('exit_reasons', {}), ensure_ascii=False, sort_keys=True)}",
                f"- risk deviation: {metrics.get('average_risk_deviation_pct', 0)}%",
                f"- promotion status: {promotion.get('promotion_status', '')}",
                f"- next review condition: {promotion.get('reason', '')}",
                f"- recommended action: {promotion.get('recommended_action', '')}",
                "",
            ]
        )
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def print_strategy_report(state: StrategyPerformanceState) -> None:
    print("STRATEGY PERFORMANCE:")
    for name in STRATEGIES:
        item = state.strategies.get(name, {})
        metrics = item.get("metrics", {})
        score = item.get("scorecard", {}).get("score", 0)
        status = item.get("promotion", {}).get("promotion_status", "PAPER_PROBATION")
        print(f"- {name}: trades={metrics.get('trades_closed', 0)}, expectancy_r={metrics.get('expectancy_r', 0)}, PF={metrics.get('profit_factor', 0)}, score={score}, status={status}")
    print(f"- auto_weighting: {str(state.auto_weighting).lower()}")


def _source_roots(project_root: Path, source_log_roots: Iterable[str | Path] | None) -> list[Path]:
    roots = [project_root / "logs"]

    if source_log_roots is not None:
        roots.extend(Path(item) for item in source_log_roots)
    else:
        configured_data_dir = str(os.environ.get("POWERSELL_DATA_DIR", "") or "").strip()
        if configured_data_dir:
            roots.append(Path(configured_data_dir) / "logs")
        else:
            for runtime_root in (
                Path("C:/PowerSellDataV2_LIVE_PUBLIC"),
                Path("C:/PowerSellDataV2"),
            ):
                roots.append(runtime_root / "logs")

    return list(dict.fromkeys(root for root in roots if root.exists()))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _read_paper_csv(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
        for row in csv.DictReader(handle):
            try:
                payload = json.loads(row.get("payload_json", "{}") or "{}")
            except json.JSONDecodeError:
                payload = {}
            rows.append({**row, "payload": payload})
    return rows


def _decision_context(decisions: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    context: dict[str, dict[str, Any]] = {}
    for item in decisions:
        order_id = ""
        order = item.get("paper_order")
        if isinstance(order, dict):
            order_id = str(order.get("order_id", ""))
        if order_id:
            context[order_id] = item
    return context


def _closed_trades(paper_events: list[dict[str, Any]], context: dict[str, dict[str, Any]]) -> list[TradeRecord]:
    trades: list[TradeRecord] = []
    positions: dict[str, dict[str, Any]] = {}
    order_context: dict[str, dict[str, Any]] = dict(context)
    for row in paper_events:
        payload = row.get("payload", {})
        if not isinstance(payload, dict):
            payload = {}
        if not payload and row.get("payload_json"):
            try:
                payload = json.loads(str(row.get("payload_json") or "{}"))
            except json.JSONDecodeError:
                payload = {}
        event_type = str(payload.get("event_type") or row.get("event_type") or "")
        order_id = str(payload.get("order_id") or payload.get("source_order_id") or row.get("order_id") or "")
        if event_type == "PAPER_ORDER_PLACED" and order_id:
            order_context.setdefault(order_id, payload)
        if event_type == "PAPER_ORDER_FILLED":
            position = payload.get("position") if isinstance(payload.get("position"), dict) else {}
            position_id = str(payload.get("position_id") or position.get("position_id") or "")
            if position_id:
                positions[position_id] = {**payload, **position}
        if event_type != "PAPER_POSITION_CLOSED":
            continue
        position_id = str(payload.get("position_id") or row.get("position_id") or "")
        position = positions.get(position_id, {})
        merged = {**position, **payload}
        source_order_id = str(merged.get("source_order_id") or merged.get("order_id") or "")
        ctx = order_context.get(source_order_id, {})
        strategy = str(merged.get("strategy") or ctx.get("strategy_name") or ctx.get("strategy") or "")
        if not strategy:
            continue
        planned = _float(merged.get("planned_risk_usdc", merged.get("risk_usdc", 0.0)))
        pnl = _float(merged.get("realized_pnl_usdc", 0.0))
        realized_r = pnl / planned if planned else None
        fee = _float(merged.get("entry_fee_usdc", 0.0)) + sum(_float(ev.get("net_pnl_fee_usdc", 0.0)) for ev in merged.get("events", []) if isinstance(ev, dict))
        trades.append(
            TradeRecord(
                event_id=str(merged.get("event_id") or ""),
                strategy_name=strategy,
                strategy_version=str(ctx.get("strategy_version") or DEFAULT_STRATEGY_VERSION),
                market_data_source=str(ctx.get("market_data_source") or merged.get("market_data_source") or "UNKNOWN"),
                decision_id=str(ctx.get("decision_id") or merged.get("decision_id") or ""),
                symbol=str(merged.get("symbol", "")),
                market=str(merged.get("market", "")),
                side=str(merged.get("direction", "")),
                market_regime=str(ctx.get("market_regime") or merged.get("market_regime") or ""),
                realized_pnl_usdc=pnl,
                planned_risk_usdc=planned,
                realized_r=realized_r,
                fee_usdc=fee,
                slippage_usdc=_float(merged.get("estimated_slippage_usdc", 0.0)),
                risk_deviation_pct=_float(merged.get("risk_deviation_pct", 0.0)),
                duration_seconds=_duration_seconds(str(merged.get("opened_at", "")), str(merged.get("closed_at", ""))),
                exit_reason=str(merged.get("exit_reason") or merged.get("reason") or merged.get("close_reason") or ""),
                closed_at=str(merged.get("closed_at_budapest") or merged.get("closed_at") or ""),
            )
        )
    return trades


def _count_paper_events(events: list[dict[str, Any]], strategy_name: str, event_types: set[str]) -> int:
    count = 0
    for row in events:
        payload = row.get("payload", {})
        if not isinstance(payload, dict):
            payload = {}
        if not payload and row.get("payload_json"):
            try:
                payload = json.loads(str(row.get("payload_json") or "{}"))
            except json.JSONDecodeError:
                payload = {}
        if str(payload.get("event_type") or row.get("event_type") or "") not in event_types:
            continue
        if str(payload.get("strategy", "")) == strategy_name:
            count += 1
    return count


def _breakdowns(decisions: list[dict[str, Any]], trades: list[TradeRecord]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for field_name, getter in {
        "market_regime": lambda t: t.market_regime or "UNKNOWN",
        "market": lambda t: t.market or "UNKNOWN",
        "side": lambda t: t.side or "UNKNOWN",
        "symbol": lambda t: t.symbol or "UNKNOWN",
        "market_data_source": lambda t: t.market_data_source or "UNKNOWN",
    }.items():
        grouped: dict[str, list[TradeRecord]] = defaultdict(list)
        for trade in trades:
            grouped[getter(trade)].append(trade)
        out[field_name] = {
            key: {
                "trades_closed": len(items),
                "net_pnl_usdc": round(sum(item.realized_pnl_usdc for item in items), 6),
                "expectancy_r": round(_average([item.realized_r for item in items if item.realized_r is not None]), 6),
            }
            for key, items in sorted(grouped.items())
        }
    out["market_data_source_decisions"] = dict(sorted(_counts(_strategy_source(item) for item in decisions).items()))
    if OFFLINE_SOURCE not in out["market_data_source_decisions"]:
        out["market_data_source_decisions"][OFFLINE_SOURCE] = 0
    if LIVE_SOURCE not in out["market_data_source_decisions"]:
        out["market_data_source_decisions"][LIVE_SOURCE] = 0
    return out


def _drawdown(trades: list[TradeRecord]) -> tuple[float, float]:
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    for trade in trades:
        equity += trade.realized_pnl_usdc
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    pct = (max_dd / 700.0 * 100.0) if max_dd else 0.0
    return round(max_dd, 6), round(pct, 6)


def _max_consecutive_losses(trades: list[TradeRecord]) -> int:
    current = 0
    best = 0
    for trade in trades:
        if trade.realized_pnl_usdc < 0:
            current += 1
            best = max(best, current)
        else:
            current = 0
    return best


def _reason_counts(decisions: list[dict[str, Any]], *, rejected: bool) -> dict[str, int]:
    reasons: list[str] = []
    for item in decisions:
        if rejected and item.get("hard_rule_result") != "FAIL":
            continue
        values = item.get("risk_reasons", [])
        if not values:
            values = [item.get("reason") or item.get("notes") or item.get("next_check_condition") or "UNKNOWN"]
        reasons.extend(str(value) for value in values if str(value))
    return dict(sorted(_counts(reasons).items()))


def _exit_counts(trades: list[TradeRecord]) -> dict[str, int]:
    return dict(sorted(_counts(trade.exit_reason or "UNKNOWN" for trade in trades).items()))


def _counts(values: Iterable[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for value in values:
        out[value] = out.get(value, 0) + 1
    return out


def _strategy(item: dict[str, Any]) -> str:
    return str(item.get("strategy_name") or item.get("strategy") or "")


def _version(item: dict[str, Any]) -> str:
    return str(item.get("strategy_version") or DEFAULT_STRATEGY_VERSION)


def _strategy_source(item: dict[str, Any]) -> str:
    return str(item.get("market_data_source") or "UNKNOWN")


def _first(values: Iterable[str], default: str) -> str:
    for value in values:
        if value:
            return value
    return default


def _float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _average(values: Iterable[float | None]) -> float:
    clean = [float(value) for value in values if value is not None]
    return round(sum(clean) / len(clean), 6) if clean else 0.0


def _duration_seconds(opened_at: str, closed_at: str) -> float:
    try:
        opened = datetime.fromisoformat(opened_at.replace("Z", "+00:00"))
        closed = datetime.fromisoformat(closed_at.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    return max(0.0, round((closed - opened).total_seconds(), 6))


def _state_dict(state: StrategyPerformanceState) -> dict[str, Any]:
    return {"generated_at": state.generated_at, "auto_weighting": state.auto_weighting, "strategies": state.strategies}
