from __future__ import annotations

from dataclasses import dataclass

from models import PositionSize, RiskDecision, TradeSetup


@dataclass(frozen=True)
class RiskManager:
    """PowerSell V1.4 kockázatkezelő.

    Ez a modul csak számol és validál. Nem tud éles kötést nyitni.
    Fő szabályok:
    - 700 USDC paper teljes tőke
    - napi max veszteség: 3%
    - trade max risk: 1%
    - minimum RR: 1:2
    - spot short tiltva
    - futures max leverage: 5x
    """

    paper_total_equity_usdc: float = 700.0
    paper_spot_equity_usdc: float = 350.0
    paper_futures_equity_usdc: float = 350.0
    max_daily_loss_pct: float = 3.0
    max_risk_per_trade_pct: float = 1.0
    max_leverage: int = 5
    simulated_futures_leverage: int = 2
    min_rr: float = 2.0
    min_notional_usdc: float = 10.0
    max_spot_notional_per_trade_usdc: float = 150.0
    max_futures_margin_per_trade_usdc: float = 100.0
    min_sl_distance_pct: float = 0.05
    max_sl_distance_pct: float = 5.0

    def __post_init__(self) -> None:
        if self.paper_total_equity_usdc <= 0:
            raise ValueError("paper_total_equity_usdc pozitív szám kell legyen")
        if self.paper_spot_equity_usdc <= 0:
            raise ValueError("paper_spot_equity_usdc pozitív szám kell legyen")
        if self.paper_futures_equity_usdc <= 0:
            raise ValueError("paper_futures_equity_usdc pozitív szám kell legyen")
        if self.max_daily_loss_pct <= 0:
            raise ValueError("max_daily_loss_pct pozitív szám kell legyen")
        if self.max_risk_per_trade_pct <= 0:
            raise ValueError("max_risk_per_trade_pct pozitív szám kell legyen")
        if self.max_leverage < 1 or self.max_leverage > 5:
            raise ValueError("PowerSell V1 max_leverage: 1-5")
        if self.simulated_futures_leverage < 1:
            raise ValueError("simulated_futures_leverage minimum 1")
        if self.min_rr < 2:
            raise ValueError("PowerSell minimum RR: 2")

    @property
    def daily_loss_limit_usdc(self) -> float:
        return self.paper_total_equity_usdc * self.max_daily_loss_pct / 100.0

    @property
    def trade_risk_limit_usdc(self) -> float:
        return self.paper_total_equity_usdc * self.max_risk_per_trade_pct / 100.0

    def validate_daily_loss(self, realized_daily_pnl_usdc: float) -> RiskDecision:
        if realized_daily_pnl_usdc <= -self.daily_loss_limit_usdc:
            return RiskDecision(
                False,
                f"NAPI_STOP: realized_daily_pnl={realized_daily_pnl_usdc:.2f} USDC, limit=-{self.daily_loss_limit_usdc:.2f} USDC",
            )
        return RiskDecision(True, "OK")

    def validate_setup(self, setup: TradeSetup) -> RiskDecision:
        base = self._validate_structure(setup)
        if not base.ok:
            return base
        size = self.suggested_position_size(setup)
        if size.notional < self.min_notional_usdc:
            return RiskDecision(False, f"NOTIONAL_LOW: {size.notional:.2f} < {self.min_notional_usdc:.2f} USDC")
        return RiskDecision(True, "OK", size)

    def _validate_structure(self, setup: TradeSetup) -> RiskDecision:
        if setup.market not in ("SPOT", "FUTURES"):
            return RiskDecision(False, f"MARKET_INVALID: {setup.market}")
        if setup.direction not in ("LONG", "SHORT"):
            return RiskDecision(False, f"DIRECTION_INVALID: {setup.direction}")
        if setup.market == "SPOT" and setup.direction == "SHORT":
            return RiskDecision(False, "SPOT_SHORT_TILOS: spot piacon csak LONG paper setup engedélyezett")
        if setup.rr < self.min_rr:
            return RiskDecision(False, f"RR_LOW: {setup.rr:.2f} < minimum {self.min_rr:.2f}")
        if setup.entry_low <= 0 or setup.entry_high <= 0 or setup.sl <= 0 or setup.tp1 <= 0 or setup.tp2 <= 0:
            return RiskDecision(False, "PRICE_INVALID: entry/TP/SL nem lehet nulla vagy negatív")
        if setup.entry_low > setup.entry_high:
            return RiskDecision(False, "ENTRY_INVALID: entry_low nagyobb mint entry_high")

        entry_mid = self._entry_mid(setup)
        risk_per_unit = self._risk_per_unit(setup, entry_mid)
        if risk_per_unit <= 0:
            return RiskDecision(False, "SL_INVALID: SL rossz oldalon van az entryhez képest")

        sl_distance_pct = risk_per_unit / entry_mid * 100.0
        if sl_distance_pct < self.min_sl_distance_pct:
            return RiskDecision(False, f"SL_TOO_TIGHT: {sl_distance_pct:.3f}% < {self.min_sl_distance_pct:.3f}%")
        if sl_distance_pct > self.max_sl_distance_pct:
            return RiskDecision(False, f"SL_TOO_WIDE: {sl_distance_pct:.2f}% > {self.max_sl_distance_pct:.2f}%")

        if setup.direction == "LONG":
            if setup.tp1 <= entry_mid or setup.tp2 <= setup.tp1:
                return RiskDecision(False, "TP_INVALID: LONG TP célok rossz oldalon vagy rossz sorrendben vannak")
            real_rr = (setup.tp2 - entry_mid) / risk_per_unit
        else:
            if setup.tp1 >= entry_mid or setup.tp2 >= setup.tp1:
                return RiskDecision(False, "TP_INVALID: SHORT TP célok rossz oldalon vagy rossz sorrendben vannak")
            real_rr = (entry_mid - setup.tp2) / risk_per_unit

        if real_rr < self.min_rr:
            return RiskDecision(False, f"REAL_RR_LOW: kerekített árak után RR={real_rr:.2f} < {self.min_rr:.2f}")
        return RiskDecision(True, "OK")

    def suggested_position_size(self, setup: TradeSetup) -> PositionSize:
        entry_mid = self._entry_mid(setup)
        risk_per_unit = self._risk_per_unit(setup, entry_mid)
        if risk_per_unit <= 0:
            raise ValueError("risk_per_unit nem pozitív; előbb validate_setup kell")

        target_risk_usdc = self.trade_risk_limit_usdc
        qty_by_risk = target_risk_usdc / risk_per_unit
        notional_by_risk = qty_by_risk * entry_mid

        if setup.market == "SPOT":
            leverage = 1.0
            notional_cap = min(self.paper_spot_equity_usdc, self.max_spot_notional_per_trade_usdc)
        else:
            leverage = float(min(max(self.simulated_futures_leverage, 1), self.max_leverage))
            notional_cap = min(self.paper_futures_equity_usdc * leverage, self.max_futures_margin_per_trade_usdc * leverage)

        notional = max(0.0, min(notional_by_risk, notional_cap))
        qty = notional / entry_mid if entry_mid > 0 else 0.0
        risk_usdc = qty * risk_per_unit
        margin_usdc = notional / leverage if leverage > 0 else notional
        risk_pct_total_equity = (risk_usdc / self.paper_total_equity_usdc) * 100.0

        return PositionSize(
            qty=round(qty, 8),
            notional=round(notional, 4),
            margin_usdc=round(margin_usdc, 4),
            risk_usdc=round(risk_usdc, 4),
            entry_mid=round(entry_mid, 10),
            risk_per_unit=round(risk_per_unit, 10),
            leverage=leverage,
            risk_pct_total_equity=round(risk_pct_total_equity, 4),
        )

    @staticmethod
    def _entry_mid(setup: TradeSetup) -> float:
        return (setup.entry_low + setup.entry_high) / 2.0

    @staticmethod
    def _risk_per_unit(setup: TradeSetup, entry_mid: float) -> float:
        if setup.direction == "LONG":
            return entry_mid - setup.sl
        return setup.sl - entry_mid
