from __future__ import annotations

import argparse
import os
import sys
import time
from copy import copy
from dataclasses import replace
from pathlib import Path
from typing import Iterable
from uuid import uuid4

from ai_supervisor_agent import evaluate_and_log_ai_supervisor, print_ai_supervisor_console
from binance_public import BinancePublicClient
from config import SETTINGS
from decision_journal import DecisionJournal
from decision_quality import DecisionQualityLogger
from llm_advisor import LLMAdvisor
from live_readiness_gate import check_live_readiness, log_live_readiness_report
from market_data_health import (
    LIVE_SOURCE,
    OFFLINE_SOURCE,
    evaluate_market_data_health,
    latest_header_health,
    log_market_data_health,
)
from models import RejectedSetup, TradeSetup
from paper_broker import PaperBroker
from paper_state_store import PaperStateRecoveryFailed, PaperStateStore, PaperStateWriteFailed
from portfolio_manager import PortfolioManager, ScanItem
from quick_scalp_strategy import (
    STRATEGY_NAME as QUICK_SCALP_STRATEGY,
    active_quick_scalp_count,
    evaluate_quick_scalp,
    log_quick_scalp,
    quick_scalp_enabled,
    quick_scalp_governor_snapshot,
    quick_scalp_mode_reject_reason,
    quick_scalp_position_size,
)
from risk_manager import RiskManager
from runtime_lock import RuntimeLockAlreadyRunning, acquire_runtime_lock
from sample_data import OfflinePublicClient
from safe_log_writer import critical_log_write_failed, critical_no_trade_payload
from shadow_trade_logger import ShadowTradeLogger
from shadow_outcome_tracker import (
    ShadowOutcomeStateError,
    ShadowOutcomeTracker,
)
from state_continuity_guard import StateContinuityError, StateContinuityGuard
from strategy_enablement import QUICK_SCALP as ENABLEMENT_QUICK_SCALP
from strategy_enablement import strategy_enablement
from symbol_universe import build_symbol_universe, reject_reason
from strategy_registry import build_default_registry
from time_utils import today_budapest, ts_budapest
from trade_logger import TradeLogger

MIN_LOOP_INTERVAL_SECONDS = 30
LAST_SUCCESSFUL_CYCLE: int | None = None
ACTIVE_STATE_CONTINUITY_GUARD: StateContinuityGuard | None = None

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(errors="replace")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PowerSell V2 MULTI-STRATEGY ENGINE - paper-only, live order alapbol tiltva")
    parser.add_argument("--offline", action="store_true", help="HĂˇlĂłzat nĂ©lkĂĽli demo adatokkal fut")
    parser.add_argument("--reset-paper", action="store_true", help="TĂ¶rli Ă©s ĂşjraindĂ­tja a paper Ăˇllapotot. Loop mĂłdban csak az elsĹ‘ ciklus elĹ‘tt fut.")
    parser.add_argument("--confirm-reset-paper", action="store_true", help="MegerĹ‘sĂ­tĂ©s a paper Ăˇllapot explicit resetjĂ©hez.")
    parser.add_argument("--show-paper-state", action="store_true", help="Paper Ăˇllapot megjelenĂ­tĂ©se loop indĂ­tĂˇsa nĂ©lkĂĽl.")
    parser.add_argument("--validate-paper-state", action="store_true", help="Paper Ăˇllapot checksum Ă©s konzisztencia ellenĹ‘rzĂ©se loop nĂ©lkĂĽl.")
    parser.add_argument("--recover-paper-state", action="store_true", help="Paper Ăˇllapot helyreĂˇllĂ­tĂˇsa primary/backup/event replay alapjĂˇn loop nĂ©lkĂĽl.")
    parser.add_argument("--scan-only", action="store_true", help="Csak scanner, nem rak le Ăşj paper ordert")
    parser.add_argument("--max-print-rejects", type=int, default=20, help="Konzolra Ă­rt rejectek szĂˇma")
    parser.add_argument("--loop", action="store_true", help="Folyamatos scanner + paper trade mĂłd")
    parser.add_argument("--check-live-readiness", action="store_true", help="Live readiness gate ellenorzes order kuldes nelkul")
    parser.add_argument("--quick-scalp", action="store_true", help="Paper-only quick scalp pullback strategia futtatasa")
    parser.add_argument("--breakout-momentum", action="store_true", help="Paper-only breakout momentum strategia futtatasa")
    parser.add_argument(
        "--mode",
        choices=["paper", "shadow", "testnet", "live-dry-run", "live"],
        default=SETTINGS.trading_mode.lower().replace("_", "-"),
        help="Futtatasi mod. Alapertelmezett: paper. A live mod CLI-bol tiltva van.",
    )
    parser.add_argument(
        "--interval-seconds",
        type=int,
        default=SETTINGS.loop_interval_seconds,
        help="Loop ciklusok kĂ¶zĂ¶tti idĹ‘ mĂˇsodpercben. BiztonsĂˇgi minimum: 30 mp. Javasolt: 60 mp.",
    )
    parser.add_argument("--max-cycles", type=int, default=0, help="Loop ciklus limit. 0 = nincs limit, Ctrl+C ĂˇllĂ­tja le.")
    return parser


def cli_mode(args: argparse.Namespace) -> str:
    return str(getattr(args, "mode", "paper")).upper().replace("-", "_")


def safety_gate(args: argparse.Namespace | None = None) -> None:
    mode = cli_mode(args) if args is not None else SETTINGS.trading_mode
    if mode == "LIVE":
        raise SystemExit("Biztonsagi tiltas: LIVE mod CLI-bol nem indithato.")
    if not SETTINGS.dry_run:
        raise SystemExit("Biztonsagi tiltas: DRY_RUN=false nem engedelyezett V1.7-ben.")
    if SETTINGS.enable_execution and mode != "TESTNET":
        raise SystemExit("Biztonsagi tiltas: ENABLE_EXECUTION=true csak kulon gate utan hasznalhato; live order tovabbra is tiltva.")


def normalize_interval(seconds: int) -> int:
    try:
        value = int(seconds)
    except (TypeError, ValueError):
        value = SETTINGS.loop_interval_seconds
    if value < MIN_LOOP_INTERVAL_SECONDS:
        print(f"FIGYELEM: {value} mp tĂşl gyors. BiztonsĂˇgi minimum: {MIN_LOOP_INTERVAL_SECONDS} mp. Erre ĂˇllĂ­tva.")
        return MIN_LOOP_INTERVAL_SECONDS
    return value


def is_onedrive_path(path: str | Path) -> bool:
    return any("onedrive" in part.lower() for part in Path(path).parts)


def runtime_paths() -> list[Path]:
    return [Path(SETTINGS.paper_state_path), Path(SETTINGS.log_dir), Path(SETTINGS.runtime_dir)]


def stable_data_dir_guard() -> bool:
    forbidden_roots = [
        Path("C:/PowerSellData"),
        Path("C:/PowerSell/PowerSell_V1_8_6"),
    ]
    data_dir = Path(SETTINGS.data_dir).resolve()
    data_dir_text = str(data_dir).lower()
    for root in forbidden_roots:
        root_text = str(root.resolve()).lower()
        if data_dir_text == root_text or data_dir_text.startswith(root_text + "\\"):
            print("V2_DATA_DIR_FORBIDDEN")
            print(f"- data_dir: {data_dir}")
            print("- required: C:\\PowerSellDataV2 or a dedicated V2 smoke data directory")
            print("can_place_live_order=false")
            return False
    return True


def onedrive_runtime_guard(mode: str) -> bool:
    unsafe = [path for path in runtime_paths() if is_onedrive_path(path)]
    if not unsafe:
        return True
    print("ONEDRIVE_RUNTIME_PATH_UNSAFE")
    for path in unsafe:
        print(f"- path: {path}")
    if str(mode).upper().replace("-", "_") in {"LIVE", "TESTNET", "LIVE_DRY_RUN"}:
        print("can_place_live_order=false")
        return False
    return True


def print_header(
    offline: bool,
    *,
    cycle: int | None = None,
    loop_interval: int | None = None,
    mode: str = "PAPER",
    market_data_header: dict | None = None,
    paper_equity_usdc: float | None = None,
) -> None:
    market_data_header = market_data_header or {}
    print("=" * 78)
    title = "PowerSell V2 MULTI-STRATEGY ENGINE"
    cycle_text = f" | ciklus: {cycle}" if cycle is not None else ""
    print(f"{title}{cycle_text} | Magyar idĹ‘: {ts_budapest()}")
    print("=" * 78)
    print(f"MODE={mode}")
    print(f"MARKET_DATA_SOURCE={OFFLINE_SOURCE if offline else LIVE_SOURCE}")
    print(f"OFFLINE={offline}")
    print(f"last_1m_candle_time={market_data_header.get('last_1m_candle_time', '')}")
    print(f"last_5m_candle_time={market_data_header.get('last_5m_candle_time', '')}")
    print(f"data_age_seconds={market_data_header.get('data_age_seconds', '')}")
    shown_equity = SETTINGS.paper_total_equity_usdc if paper_equity_usdc is None else float(paper_equity_usdc)
    print(f"Tőke: {shown_equity:.2f} USDC paper | napi stop: -{SETTINGS.daily_loss_limit_usdc:.2f} USDC")
    print(f"Trade risk: max {SETTINGS.trade_risk_limit_usdc:.2f} USDC/trade | minimum RR: {SETTINGS.min_rr:.2f}")
    print(f"SPOT: {SETTINGS.enable_spot} | FUTURES: {SETTINGS.enable_futures} | EXECUTION: {SETTINGS.enable_execution}")
    print(f"SCANNER: {SETTINGS.enable_scanner} | PAPER: {SETTINGS.enable_paper_trade} | OFFLINE: {offline}")
    if loop_interval is not None:
        print(f"LOOP: True | INTERVAL: {loop_interval} mp | LeĂˇllĂ­tĂˇs: Ctrl+C")
    print(f"SzimbĂłlumok: {', '.join(SETTINGS.symbols)}")
    print("Eles Binance API kulcs: NEM HASZNALJA. Eles order kuldes: NINCS.")
    print("-" * 78)


def run_live_readiness_check(args: argparse.Namespace) -> int:
    mode = cli_mode(args)
    result = check_live_readiness(settings=SETTINGS)
    path = log_live_readiness_report(
        result,
        log_dir=SETTINGS.log_dir,
        trading_mode=mode,
        execution_enabled=SETTINGS.enable_execution,
    )
    print_header(bool(args.offline or SETTINGS.offline_mode), mode=mode)
    print("Live readiness:")
    print(result.to_dict())
    print(f"Audit report: {path}")
    return 0


def paper_state_store() -> PaperStateStore:
    return PaperStateStore(
        SETTINGS.paper_state_path,
        total_equity_usdc=SETTINGS.paper_total_equity_usdc,
        log_dir=SETTINGS.log_dir,
        project_root=Path(__file__).resolve().parent,
        max_daily_loss_usdc=SETTINGS.daily_loss_limit_usdc,
        quick_scalp_pending_ttl_seconds=SETTINGS.quick_scalp_pending_ttl_seconds,
        normal_pending_ttl_seconds=SETTINGS.normal_pending_ttl_seconds,
    )


def show_paper_state() -> int:
    store = paper_state_store()
    state, recovery = store.load_recover()
    print(recovery.to_console())
    print(
        f"paper_equity_usdc={state['paper_equity_usdc']} realized_pnl_usdc={state['realized_pnl_usdc']} "
        f"daily_pnl_usdc={state['daily_pnl_usdc']} daily_pnl_date={state.get('daily_pnl_date', '')} "
        f"revision={state.get('state_revision', 0)} last_processed_event_id={state.get('last_processed_event_id', '')}"
    )
    return 0


def validate_paper_state() -> int:
    store = paper_state_store()
    state, recovery = store.load_recover()
    try:
        store.validate_business(state)
    except Exception as exc:  # noqa: BLE001
        print("PAPER_STATE_BUSINESS_INVALID")
        print(str(exc))
        return 1
    print(recovery.to_console())
    print("PAPER_STATE_VALID")
    return 0


def recover_paper_state() -> int:
    store = paper_state_store()
    state, recovery = store.load_recover()
    if recovery.source in {"BACKUP", "EVENT_REPLAY", "EMPTY"}:
        state = store.save(state, changed=True)
    print(recovery.to_console())
    print("PAPER_STATE_RECOVERED")
    return 0


def recovered_header_equity() -> float:
    try:
        state, _recovery = paper_state_store().load_recover()
        return float(state.get("paper_equity_usdc", SETTINGS.paper_total_equity_usdc))
    except PaperStateRecoveryFailed:
        return SETTINGS.paper_total_equity_usdc


def print_setup(setup: TradeSetup, item: ScanItem) -> None:
    size = item.decision.position_size
    print("\n" + "=" * 72)
    print(f"{setup.symbol} | {setup.market} | {setup.direction}")
    print("=" * 72)
    print(f"1. Trend: {setup.trend}")
    print("2. Van-e belĂ©pĹ‘ vagy nincs: VAN, de csak limit/pullback zĂłnĂˇban")
    print(f"3. BelĂ©pĹ‘ zĂłna: {setup.entry_low} - {setup.entry_high} | paper entry: {setup.entry_mid()}")
    print(f"4. TP cĂ©lok: TP1 {setup.tp1} | TP2 {setup.tp2}")
    print(f"5. SL szint: {setup.sl}")
    print(f"6. Mi Ă©rvĂ©nytelenĂ­ti: {setup.invalidation}")
    print(f"RR: {setup.rr}")
    if size:
        print(
            "Paper mĂ©ret: "
            f"qty={size.qty} | notionalâ‰{size.notional} USDC | marginâ‰{size.margin_usdc} USDC | "
            f"riskâ‰{size.risk_usdc} USDC | lev={size.leverage}x"
        )
    print(f"Ok: {setup.reason}")


def print_rejects(rejected: Iterable[RejectedSetup | str], limit: int) -> None:
    rejected_list = list(rejected)
    print("\nElutasĂ­tott / kihagyott setupok rĂ¶viden:")
    if not rejected_list:
        print("- nincs reject")
        return
    for item in rejected_list[:limit]:
        if isinstance(item, RejectedSetup):
            direction = f" {item.direction}" if item.direction else ""
            print(f"- {item.symbol} {item.market}{direction}: {item.reason}")
        else:
            print(f"- {item}")
    if len(rejected_list) > limit:
        print(f"... tovĂˇbbi {len(rejected_list) - limit} reject a CSV naplĂłban.")


def update_paper_from_market_data(broker: PaperBroker, result) -> int:
    events = 0
    for key, df5 in result.data_cache.items():
        symbol, market = key.split(":", 1)
        events += len(broker.process_market_candles(symbol, market, df5))
    return events


def place_paper_orders(
    broker: PaperBroker,
    accepted: list[ScanItem],
    logger: TradeLogger,
    journal: DecisionJournal | None = None,
    *,
    cycle: int | None = None,
    market_data_source: str = "UNKNOWN",
) -> tuple[int, int]:
    placed = 0
    skipped = 0
    for item in accepted:
        setup = item.setup
        size = item.decision.position_size
        if size is None:
            skipped += 1
            if journal is not None:
                journal.log("paper_order_skipped", _decision_payload(item, cycle=cycle, market_data_source=market_data_source, reason="POSITION_SIZE_MISSING", final_action="REJECT", hard_rule_result="FAIL"))
            continue
        ok, reason, order = broker.place_order_from_setup(setup, size)
        if ok:
            placed += 1
            payload = order.to_dict() if order else {}
            suffix = ""
            if setup.strategy == QUICK_SCALP_STRATEGY:
                suffix = (
                    f" | equity_at_entry={payload.get('equity_at_entry')} "
                    f"calculated_notional_before_cap={payload.get('calculated_notional_before_cap')} "
                    f"max_notional_usdc={payload.get('max_notional_usdc')} "
                    f"final_notional_usdc={payload.get('final_notional_usdc')} "
                    f"notional_cap_applied={payload.get('notional_cap_applied')} "
                    f"qty_after_cap={payload.get('qty_after_cap')} "
                    f"max_loss_after_fee_slippage={payload.get('max_loss_after_fee_slippage')}"
                )
            print(f"PAPER ORDER: {setup.symbol} {setup.market} {setup.direction} pending @ {payload.get('entry', size.entry_mid)}{suffix}")
            if journal is not None:
                journal.log(
                    "paper_order_placed",
                    _decision_payload(
                        item,
                        cycle=cycle,
                        market_data_source=market_data_source,
                        final_action="PAPER_PENDING",
                        execution_status="PAPER",
                        paper_order=payload,
                    ),
                )
        else:
            skipped += 1
            logger.log_reject(RejectedSetup(setup.symbol, setup.market, f"PAPER_SKIP: {reason}", setup.direction), status="PAPER_SKIP")
            if journal is not None:
                journal.log("paper_order_skipped", _decision_payload(item, cycle=cycle, market_data_source=market_data_source, reason=reason, final_action="REJECT", hard_rule_result="FAIL"))
    return placed, skipped


def _decision_payload(
    item: ScanItem,
    *,
    cycle: int | None,
    market_data_source: str,
    reason: str = "",
    final_action: str = "SHADOW",
    execution_status: str = "NOT_EXECUTED",
    hard_rule_result: str = "PASS",
    paper_order: dict | None = None,
) -> dict:
    candidate = item.candidate.to_dict() if item.candidate else item.setup.to_dict()
    metadata = candidate.get("metadata") if isinstance(candidate.get("metadata"), dict) else {}
    decision_id = str(metadata.get("decision_id") or f"DR-{uuid4().hex}")
    metadata["decision_id"] = decision_id
    candidate["metadata"] = metadata
    candidate["decision_id"] = decision_id
    candidate["market_data_source"] = market_data_source
    source_timestamp = str(metadata.get("source_timestamp") or candidate.get("next_check_at") or "")
    source_freshness = metadata.get("source_freshness_seconds", 0)
    return {
        "decision_id": decision_id,
        "cycle": cycle if cycle is not None else 0,
        "candidate": candidate,
        "position_size": item.decision.position_size.to_dict() if item.decision.position_size else {},
        "risk_decision": item.decision.to_dict(),
        "reason": reason or item.decision.reason,
        "risk_reasons": [] if item.decision.ok and not reason else [reason or item.decision.reason],
        "hard_rule_result": hard_rule_result,
        "final_action": final_action,
        "execution_status": execution_status,
        "market_data_source": market_data_source,
        "source": "strategy_pipeline",
        "source_timestamp": source_timestamp,
        "source_freshness_seconds": source_freshness,
        "next_check_condition": candidate.get("next_check_condition", ""),
        "paper_order": paper_order or {},
    }


def run_quick_scalp_if_enabled(
    *,
    args: argparse.Namespace,
    mode: str,
    client,
    broker: PaperBroker | None,
    logger: TradeLogger,
    cycle: int | None,
    offline: bool,
) -> dict:
    enabled = quick_scalp_enabled(bool(args.quick_scalp), SETTINGS.quick_scalp_enabled, mode)
    stats = {"enabled": enabled, "candidates": 0, "placed": 0, "rejected": 0}
    mode_reject = quick_scalp_mode_reject_reason(bool(args.quick_scalp), SETTINGS.quick_scalp_enabled, mode)
    if mode_reject:
        print("\nQUICK SCALP:")
        print("- enabled: false")
        print("- candidates: 0")
        print("- placed: 0")
        print("- rejected: 1")
        logger.log_reject(RejectedSetup("", "SPOT", mode_reject, strategy=QUICK_SCALP_STRATEGY), status="QUICK_SCALP_REJECTED")
        return {**stats, "rejected": 1}
    if not enabled:
        print("\nQUICK SCALP:")
        print("- enabled: false")
        print("- candidates: 0")
        print("- placed: 0")
        print("- rejected: 0")
        return stats
    if broker is None:
        stats["rejected"] = 1
        return stats

    governor_start = quick_scalp_governor_snapshot(broker.state, equity_usdc=SETTINGS.paper_total_equity_usdc)
    risk_after_cost_ok = True
    for symbol in SETTINGS.quick_scalp_symbols:
        if active_quick_scalp_count(broker.state) >= 1:
            stats["rejected"] += 1
            reject = RejectedSetup(symbol, "SPOT", "QUICK_SCALP_MAX_OPEN_REACHED", direction="LONG", strategy=QUICK_SCALP_STRATEGY)
            logger.log_reject(reject, status="QUICK_SCALP_REJECTED")
            log_quick_scalp(SETTINGS.log_dir, _quick_scalp_log_row(symbol=symbol, status="REJECTED", reason=reject.reason, cycle=cycle))
            continue
        try:
            health = evaluate_market_data_health(
                client,
                symbol,
                "spot",
                offline=offline,
                context="QUICK_SCALP",
                require_1m=True,
                require_5m=True,
                require_15m=False,
                max_spread_pct=0.25,
            )
            log_result = log_market_data_health(SETTINGS.log_dir, health, cycle=cycle)
            if critical_log_write_failed(mode, log_result):
                logger.log_reject(RejectedSetup(symbol, "SPOT", "CRITICAL_LOG_WRITE_FAILED", direction="LONG", strategy=QUICK_SCALP_STRATEGY), status="NO_TRADE")
                stats["rejected"] += 1
                continue
            if health.status != "OK":
                reason = "QUICK_SCALP_SPREAD_TOO_WIDE" if "QUICK_SCALP_SPREAD_TOO_WIDE" in health.reasons else "QUICK_SCALP_LIVE_DATA_MISSING"
                reject = RejectedSetup(symbol, "SPOT", reason, direction="LONG", strategy=QUICK_SCALP_STRATEGY)
                logger.log_reject(reject, status="QUICK_SCALP_REJECTED")
                log_quick_scalp(SETTINGS.log_dir, _quick_scalp_log_row(symbol=symbol, status="REJECTED", reason=reason, cycle=cycle, notes=",".join(health.reasons)))
                stats["rejected"] += 1
                continue
            df5 = client.klines(symbol, "5m", "spot", 120)
            df1 = client.klines(symbol, "1m", "spot", 120)

            # Quick scalp freshness gate.
            # Live public REST paper is allowed to scan, but quick scalp paper orders
            # must not be evaluated from stale 1m candle data.
            if not offline:
                try:
                    from datetime import datetime, timezone
                    import pandas as _pd

                    last_1m_close = _pd.to_datetime(df1.iloc[-1]["close_time"], utc=True)
                    quick_scalp_data_age_seconds = (datetime.now(timezone.utc) - last_1m_close.to_pydatetime()).total_seconds()
                except Exception:
                    quick_scalp_data_age_seconds = None

                max_quick_scalp_data_age_seconds = 15.0
                if quick_scalp_data_age_seconds is None or quick_scalp_data_age_seconds > max_quick_scalp_data_age_seconds:
                    reason = "QUICK_SCALP_DATA_TOO_STALE"
                    notes = f"data_age_seconds_1m={quick_scalp_data_age_seconds};max_allowed={max_quick_scalp_data_age_seconds}"
                    reject = RejectedSetup(symbol, "SPOT", reason, direction="LONG", strategy=QUICK_SCALP_STRATEGY)
                    logger.log_reject(reject, status="QUICK_SCALP_REJECTED")
                    log_quick_scalp(SETTINGS.log_dir, _quick_scalp_log_row(symbol=symbol, status="REJECTED", reason=reason, cycle=cycle, notes=notes))
                    stats["rejected"] += 1
                    continue

            try:
                df3 = client.klines(symbol, "3m", "spot", 120)
            except Exception:
                df3 = None
            decision = evaluate_quick_scalp(symbol, "SPOT", df5, df1, df3)
        except Exception as exc:  # noqa: BLE001
            decision = None
            reject = RejectedSetup(symbol, "SPOT", f"QUICK_SCALP_DATA_ERROR: {exc}", direction="LONG", strategy=QUICK_SCALP_STRATEGY)
            logger.log_reject(reject, status="QUICK_SCALP_REJECTED")
            log_quick_scalp(SETTINGS.log_dir, _quick_scalp_log_row(symbol=symbol, status="REJECTED", reason=reject.reason, cycle=cycle))
            stats["rejected"] += 1
        if decision is None:
            continue
        if decision.setup is None:
            stats["rejected"] += 1
            if decision.reject:
                logger.log_reject(decision.reject, status="QUICK_SCALP_REJECTED")
                log_quick_scalp(
                    SETTINGS.log_dir,
                    _quick_scalp_log_row(symbol=symbol, status="REJECTED", reason=decision.reject.reason, cycle=cycle, rr_after=decision.rr_after_fee_slippage, notes=";".join(decision.warnings or [])),
                )
            continue
        stats["candidates"] += 1
        size = quick_scalp_position_size(decision.setup, equity_usdc=SETTINGS.paper_total_equity_usdc)
        ok, reason, _order = broker.place_order_from_setup(decision.setup, size)
        if ok:
            stats["placed"] += 1
            order_payload = _order.to_dict() if _order else {}
            print(
                "QUICK SCALP PAPER ORDER: "
                f"{symbol} final_notional_usdc={order_payload.get('final_notional_usdc')} "
                f"equity_at_entry={order_payload.get('equity_at_entry')} "
                f"calculated_notional_before_cap={order_payload.get('calculated_notional_before_cap')} "
                f"max_notional_usdc={order_payload.get('max_notional_usdc')} "
                f"notional_cap_applied={order_payload.get('notional_cap_applied')} "
                f"qty_after_cap={order_payload.get('qty_after_cap')} "
                f"max_loss_after_fee_slippage={order_payload.get('max_loss_after_fee_slippage')}"
            )
            log_quick_scalp(
                SETTINGS.log_dir,
                _quick_scalp_log_row(
                    symbol=symbol,
                    status="PAPER_ORDER_PLACED",
                    reason=decision.setup.reason,
                    cycle=cycle,
                    setup=decision.setup,
                    rr_after=decision.rr_after_fee_slippage,
                    score=decision.score,
                    notes=";".join(decision.warnings or []),
                ),
            )
        else:
            stats["rejected"] += 1
            status_reason = "QUICK_SCALP_RR_AFTER_FEE_TOO_LOW" if reason == "RR_AFTER_FEE_SLIPPAGE_TOO_LOW" else reason
            if status_reason == "QUICK_SCALP_RISK_AFTER_COST_TOO_HIGH":
                risk_after_cost_ok = False
            logger.log_reject(RejectedSetup(symbol, "SPOT", status_reason, direction=decision.setup.direction, strategy=QUICK_SCALP_STRATEGY), status="QUICK_SCALP_REJECTED")
            log_quick_scalp(SETTINGS.log_dir, _quick_scalp_log_row(symbol=symbol, status="REJECTED", reason=status_reason, cycle=cycle, setup=decision.setup, rr_after=decision.rr_after_fee_slippage, score=decision.score))

    print("\nQUICK SCALP:")
    print(f"- enabled: {str(enabled).lower()}")
    print(f"- candidates: {stats['candidates']}")
    print(f"- placed: {stats['placed']}")
    print(f"- rejected: {stats['rejected']}")
    governor_end = quick_scalp_governor_snapshot(broker.state, equity_usdc=SETTINGS.paper_total_equity_usdc)
    print("QUICK SCALP GOVERNOR:")
    print(f"- open_quick_scalp: {governor_end['open_quick_scalp']}")
    print(f"- pending_quick_scalp: {governor_end['pending_quick_scalp']}")
    print(f"- max_allowed: {governor_start['max_allowed']}")
    print(f"- notional_cap: {governor_start['notional_cap']}")
    print(f"- risk_after_cost_ok: {str(risk_after_cost_ok).lower()}")
    return stats


def _quick_scalp_log_row(
    *,
    symbol: str,
    status: str,
    reason: str,
    cycle: int | None,
    setup: TradeSetup | None = None,
    rr_after: float = 0.0,
    score: float = 0.0,
    notes: str = "",
) -> dict:
    return {
        "timestamp_hu": ts_budapest(),
        "cycle": cycle if cycle is not None else "",
        "symbol": symbol,
        "market": "SPOT",
        "side": setup.direction if setup else "",
        "entry": setup.entry_mid() if setup else "",
        "sl": setup.sl if setup else "",
        "tp1": setup.tp1 if setup else "",
        "tp2": setup.tp2 if setup else "",
        "rr_raw": setup.rr if setup else "",
        "rr_after_fee_slippage": rr_after,
        "score": score,
        "reason": reason,
        "status": status,
        "outcome": "",
        "notes": notes,
    }


def log_shadow_trades_if_needed(rejected: list[RejectedSetup | str], *, cycle: int | None = None) -> list[dict]:
    if not rejected:
        return []
    shadow_logger = ShadowTradeLogger(SETTINGS.log_dir)
    rows = shadow_logger.log_best_rejected(rejected, cycle=cycle, limit=3)
    if rows:
        print("\nSHADOW TRADE LĂ‰TREHOZVA:")
        for row in rows:
            print(
                f"- {row['symbol']} {row['market']} {row['side']} | "
                f"reason: {row['reject_reason']} | status: {row['status']}"
            )
    return rows


def build_ai_supervisor_input(shadow_row: dict, broker_summary: dict | None) -> dict:
    broker_summary = broker_summary or {}
    return {
        "timestamp_hu": shadow_row.get("timestamp_hu", ts_budapest()),
        "cycle": shadow_row.get("cycle", ""),
        "symbol": shadow_row.get("symbol", ""),
        "market": shadow_row.get("market", ""),
        "side": shadow_row.get("side", ""),
        "trend_5m": shadow_row.get("trend_5m", ""),
        "trend_15m": shadow_row.get("trend_15m", ""),
        "reject_reason": shadow_row.get("reject_reason", ""),
        "shadow_reason": shadow_row.get("shadow_reason", ""),
        "entry": shadow_row.get("entry", ""),
        "sl": shadow_row.get("sl", ""),
        "tp1": shadow_row.get("tp1", ""),
        "tp2": shadow_row.get("tp2", ""),
        "rr": shadow_row.get("rr", ""),
        "paper_equity": broker_summary.get("equity_usdc", SETTINGS.paper_total_equity_usdc),
        "open_positions": broker_summary.get("open_positions", 0),
        "pending_positions": broker_summary.get("pending_orders", 0),
    }


def run_ai_supervisor_for_shadow_rows(shadow_rows: list[dict], broker_summary: dict | None) -> list[dict]:
    decisions: list[dict] = []
    if not shadow_rows:
        return decisions

    print()
    for row in shadow_rows:
        payload = build_ai_supervisor_input(row, broker_summary)
        decision = evaluate_and_log_ai_supervisor(payload, log_dir=Path(SETTINGS.log_dir) / "ai_supervisor")
        print_ai_supervisor_console(decision)
        decisions.append(decision)
    return decisions


def build_llm_advisor_payload_from_candidate(item: ScanItem, broker_summary: dict | None, *, cycle: int | None = None) -> dict:
    setup = item.setup
    broker_summary = broker_summary or {}
    return {
        "timestamp_hu": ts_budapest(),
        "cycle": cycle if cycle is not None else "",
        "symbol": setup.symbol,
        "market": setup.market,
        "side": setup.direction,
        "trend_5m": setup.trend,
        "trend_15m": setup.trend,
        "reject_reason": "",
        "shadow_reason": "",
        "entry": setup.entry_mid(),
        "sl": setup.sl,
        "tp1": setup.tp1,
        "tp2": setup.tp2,
        "rr": setup.rr,
        "paper_equity": broker_summary.get("equity_usdc", SETTINGS.paper_total_equity_usdc),
        "open_positions": broker_summary.get("open_positions", 0),
        "pending_positions": broker_summary.get("pending_orders", 0),
        "candidate_reason": setup.reason,
        "rule_based_supervisor": "RuleBasedSupervisor V1.5",
    }


def run_llm_advisor(
    *,
    shadow_rows: list[dict],
    accepted: list[ScanItem],
    rule_based_decisions: list[dict],
    broker_summary: dict | None,
    cycle: int | None,
) -> list[dict]:
    advisor = LLMAdvisor(
        enabled=SETTINGS.llm_advisor_enabled,
        model=SETTINGS.llm_advisor_model,
        log_dir=Path(SETTINGS.log_dir) / "llm_advisor",
    )
    results: list[dict] = []
    human_confirm = any(decision.get("decision") == "HUMAN_CONFIRM_REQUIRED" for decision in rule_based_decisions)

    for row, rule_decision in zip(shadow_rows, rule_based_decisions):
        payload = build_ai_supervisor_input(row, broker_summary)
        result = advisor.advise_if_needed(
            payload,
            has_shadow_trade=True,
            has_serious_candidate=False,
            rule_based_decision=str(rule_decision.get("decision", "")),
        )
        if result is not None:
            results.append(result)

    if accepted:
        payload = build_llm_advisor_payload_from_candidate(accepted[0], broker_summary, cycle=cycle)
        result = advisor.advise_if_needed(
            payload,
            has_shadow_trade=False,
            has_serious_candidate=True,
            rule_based_decision="HUMAN_CONFIRM_REQUIRED" if human_confirm else "",
        )
        if result is not None:
            results.append(result)

    return results


def strategy_stats(accepted: list[ScanItem], rejected: list[RejectedSetup | str]) -> dict[str, dict[str, int]]:
    stats: dict[str, dict[str, int]] = {}
    for item in accepted:
        name = item.setup.strategy
        stats.setdefault(name, {"accepted": 0, "rejected": 0})
        stats[name]["accepted"] += 1
    for item in rejected:
        name = item.strategy if isinstance(item, RejectedSetup) else "unknown"
        stats.setdefault(name, {"accepted": 0, "rejected": 0})
        stats[name]["rejected"] += 1
    return stats


def build_strategy_proof(manager: PortfolioManager, result, *, paper_placed: int, enablement: dict | None = None) -> dict:
    registered = manager.registry.names()
    enablement = enablement or strategy_enablement(None, SETTINGS, registered)
    enabled = sorted(enablement.get("enabled_strategies", []))
    disabled_names = sorted(enablement.get("disabled_strategies", []))
    activated = sorted({name for event in result.router_events for name in event.get("activated_strategies", [])})
    disabled_by_strategy: dict[str, str] = {}
    for event in result.router_events:
        for item in event.get("disabled_strategies", []):
            strategy = str(item.get("strategy", ""))
            reason = str(item.get("reason", ""))
            if strategy and strategy not in activated:
                disabled_by_strategy.setdefault(strategy, reason)
    rejected_strategies = [
        {"strategy": strategy, "reason": reason}
        for strategy, reason in sorted(disabled_by_strategy.items())
    ]
    selected = result.accepted[0].setup.strategy if result.accepted else None
    final_action = "PAPER_PENDING" if paper_placed else "NO_TRADE"
    return {
        "registered_strategies": registered,
        "enabled_strategies": enabled,
        "disabled_strategy_names": disabled_names,
        "enablement_snapshot_id": str(enablement.get("enablement_snapshot_id", "")),
        "enablement_cli_flags": enablement.get("cli_flags", {}),
        "enablement_config_values": enablement.get("config_values", {}),
        "activated_strategies": activated,
        "rejected_strategies": rejected_strategies,
        "routed_strategies": activated,
        "enablement_invariant_ok": set(activated).issubset(set(enabled)),
        "strategy_scan_count": int(result.strategy_scan_count),
        "candidate_count": int(result.candidate_count),
        "risk_accepted_count": int(result.risk_accepted_count),
        "risk_rejected_count": int(result.risk_rejected_count),
        "selected_strategy": selected,
        "final_action": final_action,
        "market_regime": ",".join(sorted({str(event.get("market_regime", "")) for event in result.router_events if event.get("market_regime")})),
        "router_log": result.router_events,
        "router_input": [event.get("router_input", {}) for event in result.router_events],
        "router_rule": "strategy enabled and market in strategy.markets and market_regime in strategy.allowed_regimes",
        "disabled_strategies": disabled_names,
        "route_disabled_strategies": rejected_strategies,
        "router_reason": "OK" if activated else "NO_STRATEGY_COMPATIBLE",
    }


def print_router_summary(strategy_proof: dict) -> None:
    print("\nSTRATEGY ENABLEMENT:")
    print(f"- registered: {', '.join(strategy_proof.get('registered_strategies', []))}")
    print(f"- enabled: {', '.join(strategy_proof.get('enabled_strategies', []))}")
    print(f"- disabled: {', '.join(strategy_proof.get('disabled_strategy_names', []))}")
    print(f"- snapshot_id: {strategy_proof.get('enablement_snapshot_id', '')}")
    print(f"- activated: {', '.join(strategy_proof.get('activated_strategies', []))}")
    print(f"- enablement_invariant_ok: {str(strategy_proof.get('enablement_invariant_ok', False)).lower()}")
    print("\nMULTI-STRATEGY ROUTER:")
    print(f"- regime: {strategy_proof.get('market_regime', '')}")
    print(f"- registered: {', '.join(strategy_proof.get('registered_strategies', []))}")
    print(f"- activated: {', '.join(strategy_proof.get('activated_strategies', []))}")
    print(f"- candidates: {strategy_proof.get('candidate_count', 0)}")
    print(f"- selected: {strategy_proof.get('selected_strategy') or ''}")
    print(f"- final_action: {strategy_proof.get('final_action', 'NO_TRADE')}")


def quick_scalp_runtime_stats(strategy_proof: dict, result, *, paper_placed: int) -> dict:
    enabled = ENABLEMENT_QUICK_SCALP in set(strategy_proof.get("enabled_strategies", []))
    activated = ENABLEMENT_QUICK_SCALP in set(strategy_proof.get("activated_strategies", []))
    router_log = strategy_proof.get("router_log", [])
    scanned = sum(1 for event in router_log if ENABLEMENT_QUICK_SCALP in event.get("activated_strategies", []))
    candidates = sum(1 for item in result.accepted if item.setup.strategy == ENABLEMENT_QUICK_SCALP)
    rejected = sum(1 for item in result.rejected if isinstance(item, RejectedSetup) and item.strategy == ENABLEMENT_QUICK_SCALP)
    selected = strategy_proof.get("selected_strategy") == ENABLEMENT_QUICK_SCALP
    return {
        "enabled": enabled,
        "activated": activated,
        "scanned": scanned if enabled else 0,
        "candidates": candidates if enabled else 0,
        "placed": paper_placed if selected else 0,
        "rejected": rejected if enabled else 0,
    }


def print_quick_scalp_summary(stats: dict) -> None:
    print("\nQUICK SCALP:")
    print(f"- enabled: {str(stats.get('enabled', False)).lower()}")
    print(f"- scanned: {int(stats.get('scanned', 0) or 0)}")
    print(f"- candidates: {int(stats.get('candidates', 0) or 0)}")
    print(f"- placed: {int(stats.get('placed', 0) or 0)}")
    print(f"- rejected: {int(stats.get('rejected', 0) or 0)}")


def print_breakout_summary(args: argparse.Namespace, strategy_proof: dict, broker_summary: dict, *, placed: int) -> None:
    enabled = "breakout_momentum" in set(strategy_proof.get("enabled_strategies", []))
    router_log = strategy_proof.get("router_log", [])
    breakout_events = [
        event for event in router_log
        if "breakout_momentum" in event.get("activated_strategies", [])
        or any(item.get("strategy") == "breakout_momentum" for item in event.get("disabled_strategies", []) if isinstance(item, dict))
    ]
    scanned = sum(1 for event in breakout_events if "breakout_momentum" in event.get("activated_strategies", [])) if enabled else 0
    candidates = sum(int(event.get("candidate_count", 0) or 0) for event in breakout_events if "breakout_momentum" in event.get("activated_strategies", [])) if enabled else 0
    rejected = sum(int(event.get("risk_rejected_count", 0) or 0) for event in breakout_events if "breakout_momentum" in event.get("activated_strategies", [])) if enabled else 0
    print("\nBREAKOUT MOMENTUM:")
    print(f"- enabled: {str(enabled).lower()}")
    print(f"- regime: {strategy_proof.get('market_regime', '')}")
    print(f"- scanned: {scanned}")
    print(f"- candidates: {candidates}")
    print(f"- rejected: {rejected}")
    print(f"- selected: {strategy_proof.get('selected_strategy') if strategy_proof.get('selected_strategy') == 'breakout_momentum' else ''}")
    print(f"- placed: {placed if strategy_proof.get('selected_strategy') == 'breakout_momentum' else 0}")
    print(f"- open: {broker_summary.get('open_positions', 0) if broker_summary else 0}")
    print(f"- pending: {broker_summary.get('pending_orders', 0) if broker_summary else 0}")


def run_once(
    args: argparse.Namespace,
    *,
    cycle: int | None = None,
    loop_interval: int | None = None,
    actual_cycle_start_gap_seconds: float | None = None,
) -> int:
    global ACTIVE_STATE_CONTINUITY_GUARD
    cycle_started = time.monotonic()
    safety_gate(args)
    offline = bool(args.offline or SETTINGS.offline_mode)
    market_data_source = OFFLINE_SOURCE if offline else LIVE_SOURCE
    mode = cli_mode(args)
    if ACTIVE_STATE_CONTINUITY_GUARD is not None:
        try:
            ACTIVE_STATE_CONTINUITY_GUARD.check(
                data_dir=SETTINGS.data_dir,
                state_path=SETTINGS.paper_state_path,
                source=ACTIVE_STATE_CONTINUITY_GUARD.previous_source,
                runtime_lock_owner_pid=getattr(args, "_runtime_lock_pid", None),
                cycle=cycle,
            )
        except StateContinuityError as exc:
            print("STATE_STREAM_CHANGED_DURING_RUN")
            print(f"reason={exc.reason}")
            print("CRITICAL_STATE_CONTINUITY_FAILED")
            print("can_place_live_order=false")
            return 1
    client = OfflinePublicClient() if offline else BinancePublicClient(
        spot_base_url=SETTINGS.spot_base_url,
        futures_base_url=SETTINGS.futures_base_url,
        timeout=SETTINGS.request_timeout_sec,
    )
    market_health_items = [
        evaluate_market_data_health(client, symbol, "spot", offline=offline, context="SCANNER", require_1m=True, require_5m=True, require_15m=True)
        for symbol in list(SETTINGS.symbols)[:1]
    ]
    print_header(
        offline,
        cycle=cycle,
        loop_interval=loop_interval,
        mode=mode,
        market_data_header=latest_header_health(market_health_items),
        paper_equity_usdc=recovered_header_equity(),
    )

    logger = TradeLogger(SETTINGS.log_dir)
    decision_journal = DecisionJournal(SETTINGS.log_dir)
    decision_quality_logger = DecisionQualityLogger(SETTINGS.log_dir)
    shadow_outcome_tracker = None
    try:
        shadow_outcome_tracker = ShadowOutcomeTracker(
            SETTINGS.log_dir,
            client,
        )
        shadow_outcome_tracker.bootstrap_from_quality_logs()
    except ShadowOutcomeStateError as exc:
        print(f"SHADOW_OUTCOME_DISABLED: {exc}")
    logger.log_run_summary(
        {
            "phase": "START",
            "settings": SETTINGS.snapshot(),
            "loop": loop_interval is not None,
            "cycle": cycle,
            "loop_interval_seconds": loop_interval,
            "actual_cycle_start_gap_seconds": actual_cycle_start_gap_seconds,
        }
    )

    if not SETTINGS.enable_scanner:
        print("Scanner modul nincs bekapcsolva. ENABLE_SCANNER=true kell a .env-ben.")
        logger.log_run_summary({"phase": "END", "reason": "scanner_disabled", "cycle": cycle})
        return 0
    symbol_universe = build_symbol_universe(
        client,
        config_symbols=SETTINGS.symbols,
        max_symbols=SETTINGS.max_symbols,
        market="spot",
    )
    universe_rejects = [
        RejectedSetup(item.symbol, "SPOT", reject_reason(item))
        for item in symbol_universe.rejected
    ]
    universe_warnings = [
        RejectedSetup(item.symbol, "SPOT", f"SYMBOL_UNIVERSE_WARNING: {','.join(item.warnings)}")
        for item in symbol_universe.warnings
    ]
    for reject in universe_rejects:
        logger.log_reject(reject)
    for warning in universe_warnings:
        logger.log_reject(warning, status="SYMBOL_UNIVERSE_WARNING")
    if not symbol_universe.symbols:
        print("Symbol universe szuro: nincs valid symbol.")
        logger.log_run_summary({"phase": "END", "reason": "symbol_universe_empty", "cycle": cycle})
        return 0

    market_health_items = []
    market_data_rejects: list[RejectedSetup] = []
    for symbol in symbol_universe.symbols:
        health = evaluate_market_data_health(client, symbol, "spot", offline=offline, context="SCANNER", require_1m=True, require_5m=True, require_15m=True)
        market_health_items.append(health)
        log_result = log_market_data_health(SETTINGS.log_dir, health, cycle=cycle)
        if critical_log_write_failed(mode, log_result):
            logger.log_run_summary({"phase": "END", **critical_no_trade_payload(mode, log_result), "cycle": cycle})
            print("NO_TRADE: CRITICAL_LOG_WRITE_FAILED")
            return 0
        if mode == "PAPER" and not offline and health.status != "OK":
            reject = RejectedSetup(symbol, "SPOT", "LIVE_MARKET_DATA_REQUIRED", strategy="market_data_guard")
            market_data_rejects.append(reject)
            logger.log_reject(reject, status="NO_TRADE")
    scan_symbols = [item.symbol for item in market_health_items if item.status == "OK" or offline]
    if mode == "PAPER" and not offline and not scan_symbols:
        print("Market data guard: nincs friss Binance public adat. NO_TRADE.")
        logger.log_run_summary({"phase": "END", "reason": "LIVE_MARKET_DATA_REQUIRED", "cycle": cycle})
        return 0

    risk = RiskManager(
        paper_total_equity_usdc=SETTINGS.paper_total_equity_usdc,
        paper_spot_equity_usdc=SETTINGS.paper_spot_equity_usdc,
        paper_futures_equity_usdc=SETTINGS.paper_futures_equity_usdc,
        max_daily_loss_pct=SETTINGS.max_daily_loss_pct,
        max_risk_per_trade_pct=SETTINGS.max_risk_per_trade_pct,
        max_leverage=SETTINGS.max_leverage,
        simulated_futures_leverage=SETTINGS.simulated_futures_leverage,
        min_rr=SETTINGS.min_rr,
        min_notional_usdc=SETTINGS.min_notional_usdc,
        max_spot_notional_per_trade_usdc=SETTINGS.max_spot_notional_per_trade_usdc,
        max_futures_margin_per_trade_usdc=SETTINGS.max_futures_margin_per_trade_usdc,
        min_sl_distance_pct=SETTINGS.min_sl_distance_pct,
        max_sl_distance_pct=SETTINGS.max_sl_distance_pct,
    )

    registry = build_default_registry()
    enablement = strategy_enablement(args, SETTINGS, registry.names())
    enabled_strategy_names = set(enablement["enabled_strategies"])
    disabled_strategy_names = set(enablement["disabled_strategies"])
    manager = PortfolioManager(
        client=client,
        risk=risk,
        logger=logger,
        primary_interval=SETTINGS.primary_interval,
        context_interval=SETTINGS.context_interval,
        kline_limit=SETTINGS.kline_limit,
        registry=registry,
        enabled_strategy_names=enabled_strategy_names,
        enablement_snapshot_id=str(enablement.get("enablement_snapshot_id", "")),
    )

    paper_events = 0
    paper_placed = 0
    paper_skipped = 0
    quick_scalp_stats = {"enabled": False, "candidates": 0, "placed": 0, "rejected": 0}
    broker = None
    state_continuity_info = {"state_continuity_ok": False, "state_stream_id": "", "state_revision": 0}
    if SETTINGS.enable_paper_trade:
        if args.reset_paper:
            if not getattr(args, "confirm_reset_paper", False):
                print("PAPER RESET REFUSED: confirmation flag missing")
                logger.log_run_summary({"phase": "END", "reason": "PAPER_RESET_CONFIRMATION_MISSING", "cycle": cycle})
                return 0
        try:
            broker = PaperBroker(
                state_path=SETTINGS.paper_state_path,
                total_equity_usdc=SETTINGS.paper_total_equity_usdc,
                max_daily_loss_usdc=SETTINGS.daily_loss_limit_usdc,
                max_active_positions=SETTINGS.max_active_positions,
                fee_rate=SETTINGS.fee_rate,
                slippage_rate=SETTINGS.slippage_rate,
                logger=logger,
                log_dir=SETTINGS.log_dir,
                project_root=Path(__file__).resolve().parent,
                lock_owner_pid=getattr(args, "_runtime_lock_pid", None),
                quick_scalp_pending_ttl_seconds=SETTINGS.quick_scalp_pending_ttl_seconds,
                normal_pending_ttl_seconds=SETTINGS.normal_pending_ttl_seconds,
                market_data_source=market_data_source,
                enforce_market_data_source=not offline,
                enabled_strategy_names=enabled_strategy_names,
                enablement_snapshot_id=str(enablement.get("enablement_snapshot_id", "")),
            )
        except (PaperStateRecoveryFailed, PaperStateWriteFailed) as exc:
            is_write_failed = isinstance(exc, PaperStateWriteFailed)
            print("PAPER_STATE_RECOVERY_FAILED" if not is_write_failed else "STATE_WRITE_BLOCKED")
            reason = "PAPER_STATE_WRITE_FAILED" if is_write_failed else "PAPER_STATE_RECOVERY_FAILED"
            if is_write_failed:
                print("reason=PAPER_STATE_WRITE_FAILED")
            if mode in {"LIVE", "TESTNET", "LIVE_DRY_RUN"}:
                print("can_place_live_order=false")
                if is_write_failed:
                    print("CRITICAL_STATE_WRITE_FAILED")
            logger.log_run_summary({"phase": "END", "reason": reason, "can_place_live_order": False, "cycle": cycle})
            broker = None
        if broker is not None:
            try:
                if ACTIVE_STATE_CONTINUITY_GUARD is None:
                    ACTIVE_STATE_CONTINUITY_GUARD = StateContinuityGuard.from_state(
                        data_dir=SETTINGS.data_dir,
                        state_path=SETTINGS.paper_state_path,
                        state=broker.state,
                        source=broker.recovery.source,
                        log_dir=SETTINGS.log_dir,
                        runtime_lock_owner_pid=getattr(args, "_runtime_lock_pid", None),
                    )
                    for line in ACTIVE_STATE_CONTINUITY_GUARD.console_lines():
                        print(line)
                state_continuity_info = ACTIVE_STATE_CONTINUITY_GUARD.check(
                    data_dir=SETTINGS.data_dir,
                    state_path=SETTINGS.paper_state_path,
                    source=broker.recovery.source,
                    runtime_lock_owner_pid=getattr(args, "_runtime_lock_pid", None),
                    cycle=cycle,
                )
            except StateContinuityError as exc:
                print("STATE_STREAM_CHANGED_DURING_RUN")
                print(f"reason={exc.reason}")
                print("CRITICAL_STATE_CONTINUITY_FAILED")
                print("can_place_live_order=false")
                logger.log_run_summary({"phase": "END", "reason": "STATE_STREAM_CHANGED_DURING_RUN", "detail": exc.reason, "cycle": cycle})
                return 1
        if broker is not None and args.reset_paper:
            broker.reset()
            try:
                state_continuity_info = ACTIVE_STATE_CONTINUITY_GUARD.check(
                    data_dir=SETTINGS.data_dir,
                    state_path=SETTINGS.paper_state_path,
                    source=broker.recovery.source,
                    runtime_lock_owner_pid=getattr(args, "_runtime_lock_pid", None),
                    cycle=cycle,
                ) if ACTIVE_STATE_CONTINUITY_GUARD is not None else state_continuity_info
            except StateContinuityError as exc:
                print("STATE_STREAM_CHANGED_DURING_RUN")
                print(f"reason={exc.reason}")
                print("CRITICAL_STATE_CONTINUITY_FAILED")
                print("can_place_live_order=false")
                logger.log_run_summary({"phase": "END", "reason": "STATE_STREAM_CHANGED_DURING_RUN", "detail": exc.reason, "cycle": cycle})
                return 1

    result = manager.scan_all(
        scan_symbols,
        enable_spot=SETTINGS.enable_spot,
        enable_futures=SETTINGS.enable_futures,
    )
    result.rejected.extend(universe_rejects)
    result.rejected.extend(market_data_rejects)
    health_by_key = {f"{item.symbol}:{item.market}": item for item in market_health_items}
    for item in result.accepted:
        decision_id = f"DR-{uuid4().hex}"
        if item.candidate is not None:
            item.candidate.metadata["decision_id"] = decision_id
            health = health_by_key.get(f"{item.setup.symbol}:{item.setup.market}")
            item.candidate.metadata["source_timestamp"] = health.last_5m_candle_time if health else ""
            item.candidate.metadata["source_freshness_seconds"] = health.data_age_seconds_5m if health and health.data_age_seconds_5m is not None else 0

        accepted_payload = _decision_payload(
            item,
            cycle=cycle,
            market_data_source=market_data_source,
            final_action="SHADOW",
            execution_status="NOT_EXECUTED",
        )
        quality_record = decision_quality_logger.log("ACCEPTED", accepted_payload)
        if shadow_outcome_tracker is not None:
            try:
                shadow_outcome_tracker.register(quality_record)
            except ShadowOutcomeStateError as exc:
                print(f"SHADOW_OUTCOME_DISABLED: {exc}")
                shadow_outcome_tracker = None
        accepted_payload.update(quality_record)
        if item.candidate is not None:
            item.candidate.metadata.update(quality_record)
            accepted_payload["candidate"]["metadata"].update(quality_record)

        decision_journal.log(
            "candidate_risk_accepted",
            accepted_payload,
        )

    enriched_rejected: list[RejectedSetup | str] = []
    for rejected_item in result.rejected:
        payload = rejected_item.to_dict() if isinstance(rejected_item, RejectedSetup) else {"reason": str(rejected_item)}
        rejected_payload = {
            **payload,
            "decision_id": f"DR-{uuid4().hex}",
            "cycle": cycle if cycle is not None else 0,
            "market_data_source": market_data_source,
            "source": "strategy_pipeline",
            "hard_rule_result": "FAIL",
            "final_action": "REJECT",
            "execution_status": "REJECTED",
            "risk_reasons": [payload.get("reason", str(payload))],
            "next_check_condition": payload.get("reason", "Rejected before candidate"),
        }
        quality_record = decision_quality_logger.log("REJECTED", rejected_payload)
        if shadow_outcome_tracker is not None:
            try:
                shadow_outcome_tracker.register(quality_record)
            except ShadowOutcomeStateError as exc:
                print(f"SHADOW_OUTCOME_DISABLED: {exc}")
                shadow_outcome_tracker = None
        rejected_payload.update(quality_record)

        if isinstance(rejected_item, RejectedSetup):
            metadata = dict(rejected_item.metadata)
            metadata.update(quality_record)
            rejected_item = replace(rejected_item, metadata=metadata)
            rejected_payload["metadata"] = metadata

        decision_journal.log(
            "candidate_rejected",
            rejected_payload,
        )
        enriched_rejected.append(rejected_item)

    result.rejected = enriched_rejected

    if shadow_outcome_tracker is not None:
        try:
            shadow_summary = shadow_outcome_tracker.evaluate_all()
        except ShadowOutcomeStateError as exc:
            print(f"SHADOW_OUTCOME_DISABLED: {exc}")
            shadow_summary = None
        if shadow_summary is not None:
            print("\nSHADOW OUTCOME REPLAY:")
            print(f"- registered_new: {shadow_summary['registered_new']}")
            print(f"- active_before: {shadow_summary['active_before']}")
            print(f"- updated: {shadow_summary['updated']}")
            print(f"- resolved_now: {shadow_summary['resolved_now']}")
            print(f"- active_after: {shadow_summary['active_after']}")
            print(f"- resolved_total: {shadow_summary['resolved_total']}")
            print(f"- errors: {shadow_summary['errors']}")
            print(f"- state_path: {shadow_summary['state_path']}")

    per_strategy_stats = strategy_stats(result.accepted, result.rejected)
    strategy_proof = build_strategy_proof(manager, result, paper_placed=0, enablement=enablement)
    if SETTINGS.enable_paper_trade:
        if broker is not None and broker.state_write_blocked and broker.state_write_block_reason == "PAPER_STATE_SOURCE_MISMATCH":
            logger.log_run_summary({"phase": "NO_TRADE", "reason": "PAPER_STATE_SOURCE_MISMATCH", "cycle": cycle, "market_data_source": market_data_source})
            decision_journal.log(
                "candidate_rejected",
                {
                    "decision_id": f"DR-{uuid4().hex}",
                    "cycle": cycle if cycle is not None else 0,
                    "market_data_source": market_data_source,
                    "source": "paper_state_recovery",
                    "hard_rule_result": "FAIL",
                    "final_action": "NO_TRADE",
                    "execution_status": "NOT_EXECUTED",
                    "risk_reasons": ["PAPER_STATE_SOURCE_MISMATCH"],
                    "next_check_condition": "Use a fresh, separate live-smoke data directory before placing live-public paper orders.",
                    "notes": "Offline fixture state cannot be loaded by live public run.",
                },
            )
        elif broker is not None:
            if ACTIVE_STATE_CONTINUITY_GUARD is not None:
                try:
                    state_continuity_info = ACTIVE_STATE_CONTINUITY_GUARD.check(
                        data_dir=SETTINGS.data_dir,
                        state_path=SETTINGS.paper_state_path,
                        source=broker.recovery.source,
                        runtime_lock_owner_pid=getattr(args, "_runtime_lock_pid", None),
                        cycle=cycle,
                    )
                except StateContinuityError as exc:
                    print("STATE_STREAM_CHANGED_DURING_RUN")
                    print(f"reason={exc.reason}")
                    print("CRITICAL_STATE_CONTINUITY_FAILED")
                    print("can_place_live_order=false")
                    logger.log_run_summary({"phase": "END", "reason": "STATE_STREAM_CHANGED_DURING_RUN", "detail": exc.reason, "cycle": cycle})
                    return 1
            paper_events = update_paper_from_market_data(broker, result)
        if broker is not None and not args.scan_only and not broker.state_write_blocked:
            if ACTIVE_STATE_CONTINUITY_GUARD is not None:
                try:
                    state_continuity_info = ACTIVE_STATE_CONTINUITY_GUARD.check(
                        data_dir=SETTINGS.data_dir,
                        state_path=SETTINGS.paper_state_path,
                        source=broker.recovery.source,
                        runtime_lock_owner_pid=getattr(args, "_runtime_lock_pid", None),
                        cycle=cycle,
                    )
                except StateContinuityError as exc:
                    print("STATE_STREAM_CHANGED_DURING_RUN")
                    print(f"reason={exc.reason}")
                    print("CRITICAL_STATE_CONTINUITY_FAILED")
                    print("can_place_live_order=false")
                    logger.log_run_summary({"phase": "END", "reason": "STATE_STREAM_CHANGED_DURING_RUN", "detail": exc.reason, "cycle": cycle})
                    return 1
            paper_placed, paper_skipped = place_paper_orders(broker, result.accepted, logger, decision_journal, cycle=cycle, market_data_source=market_data_source)
            quick_scalp_stats = {
                "enabled": "quick_scalp_pullback" in per_strategy_stats,
                "candidates": per_strategy_stats.get("quick_scalp_pullback", {}).get("accepted", 0),
                "placed": 0,
                "rejected": per_strategy_stats.get("quick_scalp_pullback", {}).get("rejected", 0),
            }
    strategy_proof = build_strategy_proof(manager, result, paper_placed=paper_placed, enablement=enablement)
    if broker is not None and ACTIVE_STATE_CONTINUITY_GUARD is not None:
        try:
            state_continuity_info = ACTIVE_STATE_CONTINUITY_GUARD.check(
                data_dir=SETTINGS.data_dir,
                state_path=SETTINGS.paper_state_path,
                source=broker.recovery.source,
                runtime_lock_owner_pid=getattr(args, "_runtime_lock_pid", None),
                cycle=cycle,
            )
        except StateContinuityError as exc:
            print("STATE_STREAM_CHANGED_DURING_RUN")
            print(f"reason={exc.reason}")
            print("CRITICAL_STATE_CONTINUITY_FAILED")
            print("can_place_live_order=false")
            logger.log_run_summary({"phase": "END", "reason": "STATE_STREAM_CHANGED_DURING_RUN", "detail": exc.reason, "cycle": cycle})
            return 1
    print_router_summary(strategy_proof)
    print(f"- state_continuity_ok: {str(state_continuity_info.get('state_continuity_ok', False)).lower()}")

    shadow_rows: list[dict] = []
    if not result.accepted:
        print("\nNINCS JĂ“ BELĂ‰PĹ.")
        print("Ok: nincs tiszta pullback + minimum 1:2 RR setup, vagy risk manager elutasĂ­totta.")
        shadow_rows = log_shadow_trades_if_needed(result.rejected, cycle=cycle)
    else:
        print(f"\nTalĂˇlt setupok: {len(result.accepted)}")
        for item in result.accepted[:5]:
            print_setup(item.setup, item)

    broker_summary = broker.summary() if broker else {}
    quick_scalp_stats = quick_scalp_runtime_stats(strategy_proof, result, paper_placed=paper_placed)
    print_quick_scalp_summary(quick_scalp_stats)
    print_breakout_summary(args, strategy_proof, broker_summary, placed=paper_placed)
    ai_supervisor_decisions = run_ai_supervisor_for_shadow_rows(shadow_rows, broker_summary)
    llm_advisor_results = run_llm_advisor(
        shadow_rows=shadow_rows,
        accepted=result.accepted,
        rule_based_decisions=ai_supervisor_decisions,
        broker_summary=broker_summary,
        cycle=cycle,
    )

    print_rejects(result.rejected, args.max_print_rejects)

    print("\nPaper Ăˇllapot:")
    if broker_summary:
        print(
            f"- equityâ‰{broker_summary['equity_usdc']} USDC | realized={broker_summary['realized_pnl_usdc']} USDC | "
            f"mai={broker_summary['realized_today_usdc']} USDC | pending={broker_summary['pending_orders']} | open={broker_summary['open_positions']} | closed={broker_summary['closed_trades']}"
        )
    else:
        print("- paper trade modul kikapcsolva")


    if broker_summary:
        try:
            _json = __import__("json")
            _state_path = Path(SETTINGS.data_dir) / "data" / "paper_state.json"
            if _state_path.exists():
                _state = _json.loads(_state_path.read_text(encoding="utf-8"))
                _open_positions = _state.get("open_positions", [])
                if _open_positions:
                    print("\nNYITOTT PAPER POZICIOK:")
                    for _pos in _open_positions:
                        _price_text = "?"
                        _to_tp1_text = "?"
                        _to_tp2_text = "?"
                        _to_sl_text = "?"
                        _pnl_pct_text = "?"
                        try:
                            _symbol = str(_pos.get("symbol", ""))
                            _direction = str(_pos.get("direction", "")).upper()
                            _urlopen = __import__("urllib.request", fromlist=["urlopen"]).urlopen
                            _resp = _urlopen(f"https://api.binance.com/api/v3/ticker/price?symbol={_symbol}", timeout=5)
                            _ticker = _json.loads(_resp.read().decode("utf-8"))
                            _price = float(_ticker.get("price", 0.0) or 0.0)
                            _entry = float(_pos.get("entry", 0.0) or 0.0)
                            _tp1 = float(_pos.get("tp1", 0.0) or 0.0)
                            _tp2 = float(_pos.get("tp2", 0.0) or 0.0)
                            _sl = float(_pos.get("current_sl", _pos.get("sl", 0.0)) or 0.0)
                            if _price > 0:
                                _price_text = round(_price, 8)
                                if _direction == "LONG":
                                    _to_tp1 = _tp1 - _price
                                    _to_tp2 = _tp2 - _price
                                    _to_sl = _price - _sl
                                    _pnl_pct = ((_price - _entry) / _entry * 100.0) if _entry > 0 else 0.0
                                else:
                                    _to_tp1 = _price - _tp1
                                    _to_tp2 = _price - _tp2
                                    _to_sl = _sl - _price
                                    _pnl_pct = ((_entry - _price) / _entry * 100.0) if _entry > 0 else 0.0
                                _to_tp1_text = round(_to_tp1, 6)
                                _to_tp2_text = round(_to_tp2, 6)
                                _to_sl_text = round(_to_sl, 6)
                                _pnl_pct_text = round(_pnl_pct, 4)
                        except Exception as _price_exc:
                            _price_text = f"?({_price_exc})"

                        print(
                            f"- {_pos.get('symbol','?')} | {_pos.get('market','?')} | {_pos.get('direction','?')} | "
                            f"{_pos.get('strategy','?')} | price={_price_text} | entry={_pos.get('entry','?')} | "
                            f"TP1={_pos.get('tp1','?')} | to_TP1={_to_tp1_text} | "
                            f"TP2={_pos.get('tp2','?')} | to_TP2={_to_tp2_text} | "
                            f"SL={_pos.get('current_sl', _pos.get('sl','?'))} | to_SL={_to_sl_text} | "
                            f"pnl_pct={_pnl_pct_text} | qty={_pos.get('qty_remaining', _pos.get('qty_initial','?'))} | "
                            f"notional={_pos.get('notional','?')} | opened_at={_pos.get('opened_at','?')}"
                        )
                else:
                    print("\nNYITOTT PAPER POZICIOK: nincs")
        except Exception as _exc:
            print(f"\nNYITOTT PAPER POZICIOK: nem olvashato ({_exc})")

    print("\nNaplĂłk:")
    shadow_logger = ShadowTradeLogger(SETTINGS.log_dir)
    market_data_path = Path(SETTINGS.log_dir) / "market_data" / f"{__import__('time_utils').today_budapest()}_market_data_health.jsonl"
    for path in [logger.accepted_path, logger.rejected_path, logger.paper_path, logger.error_path, logger.audit_path, market_data_path, shadow_logger.shadow_path]:
        if Path(path).exists():
            print(f"- {path}")

    summary = {
        "phase": "END",
        "accepted": len(result.accepted),
        "rejected": len(result.rejected),
        "errors": len(result.errors),
        "paper_events": paper_events,
        "paper_orders_placed": paper_placed,
        "paper_orders_skipped": paper_skipped,
        "quick_scalp": quick_scalp_stats,
        "strategy_stats": per_strategy_stats,
        "paper_summary": broker_summary,
        "shadow_trades": len(shadow_rows),
        "ai_supervisor_decisions": len(ai_supervisor_decisions),
        "llm_advisor_results": len(llm_advisor_results),
        "loop": loop_interval is not None,
        "cycle": cycle,
        "loop_interval_seconds": loop_interval,
        "cycle_duration_seconds": round(time.monotonic() - cycle_started, 4),
        "configured_interval_seconds": loop_interval,
        "actual_cycle_start_gap_seconds": round(actual_cycle_start_gap_seconds, 4) if actual_cycle_start_gap_seconds is not None else None,
        **strategy_proof,
        **state_continuity_info,
    }
    decision_journal.log(
        "cycle_summary",
        {
            "decision_id": f"DR-CYCLE-{cycle if cycle is not None else 0}-{uuid4().hex[:8]}",
            "cycle": cycle if cycle is not None else 0,
            "market_data_source": market_data_source,
            "source": "cycle_summary",
            "hard_rule_result": "PASS" if result.accepted else "FAIL",
            "final_action": "PAPER_PENDING" if paper_placed else "NO_TRADE",
            "execution_status": "PAPER" if paper_placed else "NOT_EXECUTED",
            "risk_reasons": [] if result.accepted else ["NO_ACCEPTED_CANDIDATE"],
            "next_check_condition": "Next loop cycle",
            "notes": str(summary),
            **strategy_proof,
            **state_continuity_info,
            "cycle_duration_seconds": summary["cycle_duration_seconds"],
            "configured_interval_seconds": summary["configured_interval_seconds"],
            "actual_cycle_start_gap_seconds": summary["actual_cycle_start_gap_seconds"],
        },
    )
    logger.log_run_summary(summary)
    readiness = check_live_readiness(
        settings=SETTINGS,
        rule_based_decision="NO_TRADE" if not result.accepted else "TRADE_CANDIDATE",
        open_count=int(broker_summary.get("open_positions", 0) or 0),
        pending_count=int(broker_summary.get("pending_orders", 0) or 0),
    )
    readiness_log = log_live_readiness_report(
        readiness,
        log_dir=SETTINGS.log_dir,
        trading_mode=mode,
        execution_enabled=SETTINGS.enable_execution,
        open_count=int(broker_summary.get("open_positions", 0) or 0),
        pending_count=int(broker_summary.get("pending_orders", 0) or 0),
        equity=broker_summary.get("equity_usdc"),
    )
    if critical_log_write_failed(mode, readiness_log):
        print("NO_TRADE: CRITICAL_LOG_WRITE_FAILED")
    print("\nKĂ©sz. Ez scanner + paper trade. Ă‰les kĂ¶tĂ©s tovĂˇbbra is tiltva.")
    return 0


def run_loop(args: argparse.Namespace) -> int:
    global ACTIVE_STATE_CONTINUITY_GUARD
    ACTIVE_STATE_CONTINUITY_GUARD = None
    safety_gate(args)
    try:
        runtime_lock = acquire_runtime_lock(Path(SETTINGS.runtime_dir).parent)
    except RuntimeLockAlreadyRunning as exc:
        print("POWERSHELL LOOP ALREADY RUNNING")
        print(f"ACTIVE_PID={exc.pid}")
        return 1
    print("RUNTIME_LOCK=ACTIVE")
    print(f"ACTIVE_PID={runtime_lock.pid}")
    if runtime_lock.stale_recovered:
        print("RUNTIME_LOCK_STALE_RECOVERED")
        validate_paper_state()
    interval = normalize_interval(args.interval_seconds)
    cycle = 0
    previous_cycle_start: float | None = None
    print(f"Folyamatos paper scanner indul. Interval: {interval} mp. LeĂˇllĂ­tĂˇs: Ctrl+C.")
    try:
        while True:
            cycle += 1
            cycle_start = time.monotonic()
            start_gap = (cycle_start - previous_cycle_start) if previous_cycle_start is not None else None
            previous_cycle_start = cycle_start
            cycle_args = copy(args)
            # Reset csak elsĹ‘ ciklusban. ĂŤgy nem tĂ¶rli percenkĂ©nt a paper Ăˇllapotot.
            cycle_args.reset_paper = bool(args.reset_paper and cycle == 1)
            cycle_args._runtime_lock_pid = runtime_lock.pid
            cycle_exit = run_once(cycle_args, cycle=cycle, loop_interval=interval, actual_cycle_start_gap_seconds=start_gap)
            if cycle_exit != 0:
                return cycle_exit
            global LAST_SUCCESSFUL_CYCLE
            LAST_SUCCESSFUL_CYCLE = cycle

            if args.max_cycles and cycle >= args.max_cycles:
                print(f"\nLoop kĂ©sz: max-cycles={args.max_cycles} elĂ©rve.")
                return 0

            print(f"\nKĂ¶vetkezĹ‘ scan: {interval} mp mĂşlva. LeĂˇllĂ­tĂˇs: Ctrl+C.")
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nLoop leĂˇllĂ­tva Ctrl+C-vel. Paper Ăˇllapot megmaradt.")
        return 0
    finally:
        runtime_lock.release()


def emit_night_watch(exit_code: int, *, stderr_lines: list[str] | None = None) -> None:
    stderr_lines = stderr_lines or _latest_error_lines()
    revision = ""
    state_valid = "invalid"
    try:
        state, _recovery = paper_state_store().load_recover()
        paper_state_store().validate_business(state)
        revision = str(state.get("state_revision", ""))
        state_valid = "valid"
    except Exception:  # noqa: BLE001
        revision = ""
        state_valid = "invalid"
    print("NIGHT_WATCH:")
    print(f"- exit_code: {exit_code}")
    print(f"- stderr_last_50: {stderr_lines[-50:]}")
    print(f"- last_state_revision: {revision}")
    print(f"- last_successful_cycle: {LAST_SUCCESSFUL_CYCLE if LAST_SUCCESSFUL_CYCLE is not None else ''}")
    print(f"- paper_state: {state_valid}")


def _latest_error_lines() -> list[str]:
    path = Path(SETTINGS.log_dir) / "errors" / f"{today_budapest()}_errors.log"
    if not path.exists():
        return []
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-50:]
    except Exception:  # noqa: BLE001
        return []


def run_parsed_args(args: argparse.Namespace) -> int:
    if not stable_data_dir_guard():
        return 1
    if not onedrive_runtime_guard(cli_mode(args)):
        return 1
    if args.reset_paper and not getattr(args, "confirm_reset_paper", False):
        print("PAPER RESET REFUSED: confirmation flag missing")
        return 0
    if args.show_paper_state:
        return show_paper_state()
    if args.validate_paper_state:
        return validate_paper_state()
    if args.recover_paper_state:
        return recover_paper_state()
    if args.check_live_readiness:
        return run_live_readiness_check(args)
    if args.loop:
        return run_loop(args)
    return run_once(args)


def main() -> int:
    return run_parsed_args(build_arg_parser().parse_args())


if __name__ == "__main__":
    _exit_code = 1
    try:
        _exit_code = main()
        raise SystemExit(_exit_code)
    finally:
        if os.getenv("POWERSELL_NIGHT_WATCH", "").strip().lower() in {"1", "true", "yes", "on"}:
            emit_night_watch(_exit_code)


