from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

import pandas as pd

from indicators import add_indicators
from candidate_ranker import rank_candidates
from decision_quality import build_quality_metadata
from market_regime_detector import detect_market_regime
from models import RejectedSetup, RiskDecision, TradeSetup
from risk_manager import RiskManager
from strategy_conflict_resolver import resolve_conflicts
from strategy_protocol import StrategyCandidate, StrategyScanContext, candidate_to_setup
from strategy_registry import StrategyRegistry, build_default_registry
from strategy_router import route_strategies, router_decision
from trade_logger import TradeLogger


@dataclass
class ScanItem:
    setup: TradeSetup
    decision: RiskDecision
    candidate: StrategyCandidate | None = None
    df5: pd.DataFrame | None = None
    df15: pd.DataFrame | None = None


@dataclass
class ScanResult:
    accepted: list[ScanItem] = field(default_factory=list)
    rejected: list[RejectedSetup | str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    data_cache: dict[str, pd.DataFrame] = field(default_factory=dict)
    router_events: list[dict[str, Any]] = field(default_factory=list)
    strategy_scan_count: int = 0
    candidate_count: int = 0
    risk_accepted_count: int = 0
    risk_rejected_count: int = 0

    @property
    def accepted_setups(self) -> list[TradeSetup]:
        return [item.setup for item in self.accepted]


class PortfolioManager:
    def __init__(
        self,
        client: Any,
        risk: RiskManager,
        logger: TradeLogger | None = None,
        primary_interval: str = "5m",
        context_interval: str = "15m",
        kline_limit: int = 300,
        registry: StrategyRegistry | None = None,
        enabled_strategy_names: set[str] | None = None,
        enablement_snapshot_id: str = "",
    ):
        self.client = client
        self.risk = risk
        self.logger = logger
        self.primary_interval = primary_interval
        self.context_interval = context_interval
        self.kline_limit = kline_limit
        self.registry = registry or build_default_registry()
        self.enabled_strategy_names = set(enabled_strategy_names) if enabled_strategy_names is not None else None
        self.enablement_snapshot_id = str(enablement_snapshot_id or "")

    def _data(self, symbol: str, market: str) -> tuple[pd.DataFrame, pd.DataFrame]:
        api_market = "futures" if market == "FUTURES" else "spot"
        df5 = add_indicators(self.client.klines(symbol, self.primary_interval, api_market, self.kline_limit))
        df15 = add_indicators(self.client.klines(symbol, self.context_interval, api_market, self.kline_limit))
        return df5, df15

    def scan_symbol(self, symbol: str, market: str) -> tuple[list[ScanItem], list[RejectedSetup | str], pd.DataFrame | None, dict[str, Any]]:
        df5, df15 = self._data(symbol, market)
        data = {"5m": df5, "15m": df15}
        df1 = self._optional_data(symbol, market, "1m")
        df3 = self._optional_data(symbol, market, "3m")
        if df1 is not None:
            data["1m"] = df1
        if df3 is not None:
            data["3m"] = df3

        regime = detect_market_regime(df5, df15, df1)
        context = StrategyScanContext(
            symbol=symbol,
            market=market,
            market_regime=regime.regime,
            data=data,
            equity_usdc=self.risk.paper_total_equity_usdc,
        )
        registered = self.registry.all()
        router_event = router_decision(registered, regime.regime, market, enabled_strategies=self.enabled_strategy_names)
        router_event.update({"symbol": symbol, "market": market})
        strategies = route_strategies(registered, regime.regime, market, enabled_strategies=self.enabled_strategy_names)
        candidates: list[StrategyCandidate] = []
        accepted: list[ScanItem] = []
        rejected: list[RejectedSetup | str] = []
        no_candidate_rejects: list[RejectedSetup] = []
        for strategy in strategies:
            if self.enabled_strategy_names is not None and strategy.name not in self.enabled_strategy_names:
                rejected.append(RejectedSetup(symbol, market, "STRATEGY_DISABLED", strategy=strategy.name))
                continue
            scanned_candidates = list(strategy.scan(context))
            if not scanned_candidates:
                last_decisions = getattr(strategy, "last_decisions", None)
                if last_decisions:
                    for decision in last_decisions:
                        reject = getattr(decision, "rejected", None)
                        if isinstance(reject, RejectedSetup):
                            decision_metadata = getattr(decision, "metadata", None)
                            quality_metadata = build_quality_metadata(
                                symbol=symbol,
                                market=market,
                                strategy_name=strategy.name,
                                strategy_version=getattr(strategy, "version", ""),
                                side=reject.direction or "",
                                market_regime=regime.regime,
                                data=data,
                                reject_reason=reject.reason,
                                extra_metadata=decision_metadata if isinstance(decision_metadata, dict) else reject.metadata,
                            )
                            no_candidate_rejects.append(
                                replace(
                                    reject,
                                    strategy=strategy.name,
                                    metadata=quality_metadata,
                                )
                            )
                else:
                    last_decision = getattr(strategy, "last_decision", None)
                    gate = getattr(last_decision, "gate", None)
                    if isinstance(gate, dict):
                        reason = str(gate.get("reject_reason") or "NO_CANDIDATE")
                        direction = gate.get("side")
                        quality_metadata = build_quality_metadata(
                            symbol=symbol,
                            market=market,
                            strategy_name=strategy.name,
                            strategy_version=getattr(strategy, "version", ""),
                            side=str(direction or ""),
                            market_regime=regime.regime,
                            data=data,
                            reject_reason=reason,
                            extra_metadata=gate,
                        )
                        no_candidate_rejects.append(
                            RejectedSetup(
                                symbol,
                                market,
                                reason,
                                direction=direction,
                                strategy=strategy.name,
                                metadata=quality_metadata,
                            )
                        )
                    else:
                        reject = getattr(last_decision, "rejected", None)
                        if isinstance(reject, RejectedSetup):
                            quality_metadata = build_quality_metadata(
                                symbol=symbol,
                                market=market,
                                strategy_name=strategy.name,
                                strategy_version=getattr(strategy, "version", ""),
                                side=reject.direction or "",
                                market_regime=regime.regime,
                                data=data,
                                reject_reason=reject.reason,
                                extra_metadata=reject.metadata,
                            )
                            no_candidate_rejects.append(
                                replace(
                                    reject,
                                    strategy=strategy.name,
                                    metadata=quality_metadata,
                                )
                            )
            for candidate in scanned_candidates:
                enabled_at_creation = self.enabled_strategy_names is None or candidate.strategy_name in self.enabled_strategy_names
                metadata = dict(candidate.metadata)
                metadata.update(
                    build_quality_metadata(
                        symbol=symbol,
                        market=market,
                        strategy_name=candidate.strategy_name,
                        strategy_version=candidate.strategy_version,
                        side=candidate.side,
                        market_regime=regime.regime,
                        data=data,
                        candidate=candidate,
                        extra_metadata=metadata,
                    )
                )
                metadata["enablement_snapshot_id"] = self.enablement_snapshot_id
                metadata["strategy_enabled_at_creation"] = bool(enabled_at_creation)
                if not enabled_at_creation:
                    rejected.append(RejectedSetup(symbol, market, "STRATEGY_DISABLED_CANDIDATE_BLOCKED", strategy=candidate.strategy_name))
                    continue
                setup = candidate.setup
                if candidate.setup is not None:
                    setup = replace(
                        candidate.setup,
                        enablement_snapshot_id=self.enablement_snapshot_id,
                        strategy_enabled_at_creation=bool(enabled_at_creation),
                    )
                candidate = replace(candidate, metadata=metadata, setup=setup)
                candidates.append(candidate)
        router_event["strategy_scan_count"] = len(strategies)
        router_event["candidate_count"] = len(candidates)
        candidates = resolve_conflicts(rank_candidates(candidates, min_rr_after_fee_slippage=self.risk.min_rr), enabled_strategies=self.enabled_strategy_names)

        for candidate in candidates:
            setup = candidate_to_setup(candidate)
            decision = self.risk.validate_setup(setup)
            if decision.ok:
                item = ScanItem(setup, decision, candidate=candidate, df5=df5, df15=df15)
                accepted.append(item)
                if self.logger:
                    self.logger.log_setup(setup, decision.position_size)
            else:
                reject = RejectedSetup(
                    setup.symbol,
                    setup.market,
                    f"RISK_REJECT: {decision.reason}",
                    direction=setup.direction,
                    strategy=setup.strategy,
                    metadata=dict(candidate.metadata),
                )
                rejected.append(reject)
                if self.logger:
                    self.logger.log_reject(reject)

        router_event["risk_accepted_count"] = len(accepted)
        router_event["risk_rejected_count"] = len(rejected)
        router_event["no_candidate_rejected_count"] = len(no_candidate_rejects)
        for no_candidate_reject in no_candidate_rejects:
            self.logger.log_reject(no_candidate_reject, status="NO_CANDIDATE")
        rejected.extend(no_candidate_rejects)
        accepted.sort(key=lambda x: x.candidate.rr_after_fee_slippage if x.candidate else x.setup.rr, reverse=True)
        return accepted, rejected, df5, router_event

    def _optional_data(self, symbol: str, market: str, interval: str) -> pd.DataFrame | None:
        if market != "SPOT":
            return None
        try:
            return self.client.klines(symbol, interval, "spot", min(self.kline_limit, 160))
        except Exception:
            return None

    def scan_all(self, symbols: list[str], enable_spot: bool, enable_futures: bool) -> ScanResult:
        result = ScanResult()

        for symbol in symbols:
            if enable_spot:
                self._scan_market_into_result(result, symbol, "SPOT")
            if enable_futures:
                self._scan_market_into_result(result, symbol, "FUTURES")

        result.accepted.sort(key=lambda x: x.setup.rr, reverse=True)
        return result

    def _scan_market_into_result(self, result: ScanResult, symbol: str, market: str) -> None:
        try:
            accepted, rejected, df5, router_event = self.scan_symbol(symbol, market)
            result.accepted.extend(accepted)
            result.rejected.extend(rejected)
            result.router_events.append(router_event)
            result.strategy_scan_count += int(router_event.get("strategy_scan_count", 0))
            result.candidate_count += int(router_event.get("candidate_count", 0))
            result.risk_accepted_count += len(accepted)
            result.risk_rejected_count += int(router_event.get("risk_rejected_count", len(rejected)))
            if df5 is not None:
                result.data_cache[f"{symbol}:{market}"] = df5
        except Exception as exc:  # noqa: BLE001
            msg = f"{symbol} {market} hiba: {type(exc).__name__}: {exc}"
            result.errors.append(msg)
            result.rejected.append(msg)
            if self.logger:
                self.logger.log_error(msg, exc)
                self.logger.log_reject(msg, status="ERROR")


