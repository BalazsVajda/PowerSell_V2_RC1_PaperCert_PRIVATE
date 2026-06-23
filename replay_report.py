from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from historical_data_schema import AUTO_PARAMETER_OPTIMIZATION, LIVE_BLOCKED
from strategy_performance_schema import STRATEGIES


def write_replay_reports(output_dir: str | Path, payload: dict[str, Any]) -> dict[str, Path]:
    reports = Path(output_dir) / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    summary_json = reports / "replay_summary.json"
    summary_md = reports / "replay_summary.md"
    matrix_csv = reports / "strategy_regime_matrix.csv"
    compare_md = reports / "replay_vs_paper.md"
    summary_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary_md.write_text(_summary_markdown(payload), encoding="utf-8")
    _write_regime_matrix(matrix_csv, payload)
    compare_md.write_text(_compare_markdown(payload), encoding="utf-8")
    return {"summary_json": summary_json, "summary_md": summary_md, "matrix_csv": matrix_csv, "compare_md": compare_md}


def write_walk_forward_report(output_dir: str | Path, payload: dict[str, Any]) -> Path:
    reports = Path(output_dir) / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    path = reports / "walk_forward_report.md"
    lines = [
        "# Walk-Forward Report",
        "",
        "AUTO_PARAMETER_OPTIMIZATION=false",
        "LIVE_BLOCKED=true",
        "",
    ]
    for split_name in ("development", "validation", "test"):
        split = payload.get("splits", {}).get(split_name, {})
        lines.extend(
            [
                f"## {split_name}",
                "",
                f"- start: {split.get('start', '')}",
                f"- end: {split.get('end', '')}",
                f"- rows: {split.get('rows', 0)}",
                f"- expectancy_r: {split.get('expectancy_r', 0)}",
                "",
            ]
        )
    if payload.get("overfit_warning"):
        lines.append("OVERFIT_WARNING")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _summary_markdown(payload: dict[str, Any]) -> str:
    lines = [
        "# Replay Summary",
        "",
        "This historical replay is evidence only and does not guarantee profit.",
        "",
        "AUTO_PARAMETER_OPTIMIZATION=false",
        f"LIVE_BLOCKED={str(LIVE_BLOCKED).lower()}",
        "EXECUTION=False",
        "",
        f"run_id: {payload.get('run_id', '')}",
        f"market_data_source: {payload.get('market_data_source', '')}",
        f"no_lookahead_valid: {str(payload.get('no_lookahead_valid', False)).lower()}",
        f"intrabar_rule: {payload.get('intrabar_rule', '')}",
        "",
        "## Input Manifest",
        "",
        "```json",
        json.dumps(payload.get("input_manifest", []), ensure_ascii=False, indent=2, sort_keys=True),
        "```",
        "",
        "## Strategies",
        "",
    ]
    for name in STRATEGIES:
        metrics = payload.get("performance", {}).get(name, {}).get("metrics", {})
        lines.extend(
            [
                f"### {name}",
                "",
                f"- trades: {metrics.get('trades_closed', 0)}",
                f"- wins/losses: {metrics.get('wins', 0)}/{metrics.get('losses', 0)}",
                f"- win rate: {metrics.get('win_rate', 0)}",
                f"- net PnL: {metrics.get('net_pnl_usdc', 0)}",
                f"- profit factor: {metrics.get('profit_factor', 0)}",
                f"- expectancy R: {metrics.get('expectancy_r', 0)}",
                f"- drawdown: {metrics.get('max_drawdown_usdc', 0)}",
                f"- risk deviation: {metrics.get('average_risk_deviation_pct', 0)}",
                f"- fill rate: {metrics.get('fill_rate', 0)}",
                f"- rejected candidates: {metrics.get('risk_rejected', 0)}",
                "",
            ]
        )
    return "\n".join(lines)


def _write_regime_matrix(path: Path, payload: dict[str, Any]) -> None:
    rows: list[dict[str, Any]] = []
    for strategy, item in payload.get("performance", {}).items():
        regimes = item.get("metrics", {}).get("breakdowns", {}).get("market_regime", {})
        for regime, metrics in regimes.items():
            rows.append({"strategy": strategy, "market_regime": regime, **metrics})
    fields = ["strategy", "market_regime", "trades_closed", "net_pnl_usdc", "expectancy_r"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def _compare_markdown(payload: dict[str, Any]) -> str:
    comparison = payload.get("replay_vs_paper", {})
    lines = [
        "# Replay vs Paper",
        "",
        "Historical replay is evidence only. It cannot promote a strategy by itself.",
        "",
        f"SIMULATION_REALITY_GAP={str(comparison.get('simulation_reality_gap', False)).lower()}",
        "",
    ]
    for strategy, row in comparison.get("strategies", {}).items():
        lines.extend(
            [
                f"## {strategy}",
                "",
                f"- historical_expectancy_r: {row.get('historical_expectancy_r', 0)}",
                f"- live_public_paper_expectancy_r: {row.get('live_public_paper_expectancy_r', 0)}",
                f"- fill_rate_delta: {row.get('fill_rate_delta', 0)}",
                f"- slippage_delta: {row.get('slippage_delta', 0)}",
                "",
            ]
        )
    return "\n".join(lines)
