from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any


@dataclass(frozen=True)
class ExchangeFilterResult:
    valid: bool
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"valid": self.valid, "reasons": list(self.reasons), "warnings": list(self.warnings)}


def validate_order_against_filters(
    *,
    price: float,
    quantity: float,
    filters: list[dict[str, Any]] | dict[str, Any] | None,
    current_open_orders: int = 0,
    current_position_qty: float = 0.0,
) -> ExchangeFilterResult:
    reasons: list[str] = []
    warnings: list[str] = []
    filter_map = _normalize_filters(filters)
    p = _dec(price)
    q = _dec(quantity)
    notional = p * q

    price_filter = filter_map.get("PRICE_FILTER")
    if price_filter:
        _check_range_and_step("PRICE_FILTER", p, price_filter.get("minPrice"), price_filter.get("maxPrice"), price_filter.get("tickSize"), reasons)
    lot_size = filter_map.get("LOT_SIZE")
    if lot_size:
        _check_range_and_step("LOT_SIZE", q, lot_size.get("minQty"), lot_size.get("maxQty"), lot_size.get("stepSize"), reasons)
    market_lot = filter_map.get("MARKET_LOT_SIZE")
    if market_lot:
        _check_range_and_step("MARKET_LOT_SIZE", q, market_lot.get("minQty"), market_lot.get("maxQty"), market_lot.get("stepSize"), reasons)

    min_notional = filter_map.get("MIN_NOTIONAL") or filter_map.get("NOTIONAL")
    if min_notional:
        minimum = _dec(min_notional.get("minNotional") or min_notional.get("notional") or 0)
        maximum = _dec(min_notional.get("maxNotional") or 0)
        if minimum and notional < minimum:
            reasons.append("MIN_NOTIONAL_FAILED")
        if maximum and notional > maximum:
            reasons.append("MAX_NOTIONAL_FAILED")

    max_orders = filter_map.get("MAX_NUM_ORDERS")
    if max_orders and current_open_orders >= int(max_orders.get("maxNumOrders", 0)):
        reasons.append("MAX_NUM_ORDERS_REACHED")
    max_position = filter_map.get("MAX_POSITION")
    if max_position and abs(_dec(current_position_qty) + q) > _dec(max_position.get("maxPosition", 0)):
        reasons.append("MAX_POSITION_REACHED")
    if not filters:
        warnings.append("EXCHANGE_FILTERS_MISSING")
    return ExchangeFilterResult(valid=not reasons, reasons=reasons, warnings=warnings)


def _normalize_filters(filters: list[dict[str, Any]] | dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    if filters is None:
        return {}
    if isinstance(filters, dict) and "filters" in filters:
        filters = filters["filters"]
    if isinstance(filters, dict):
        return {str(k): v for k, v in filters.items()}
    return {str(item.get("filterType")): item for item in filters if isinstance(item, dict)}


def _dec(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


def _check_range_and_step(name: str, value: Decimal, minimum: Any, maximum: Any, step: Any, reasons: list[str]) -> None:
    min_dec = _dec(minimum)
    max_dec = _dec(maximum)
    step_dec = _dec(step)
    if min_dec and value < min_dec:
        reasons.append(f"{name}_BELOW_MIN")
    if max_dec and value > max_dec:
        reasons.append(f"{name}_ABOVE_MAX")
    if step_dec and ((value - min_dec) % step_dec) != 0:
        reasons.append(f"{name}_STEP_INVALID")
