from exchange_filter_validator import validate_order_against_filters


FILTERS = [
    {"filterType": "PRICE_FILTER", "minPrice": "0.01", "maxPrice": "100000", "tickSize": "0.01"},
    {"filterType": "LOT_SIZE", "minQty": "0.001", "maxQty": "100", "stepSize": "0.001"},
    {"filterType": "MIN_NOTIONAL", "minNotional": "10"},
]


def test_valid_order_passes_exchange_filters():
    result = validate_order_against_filters(price=100.01, quantity=0.1, filters=FILTERS)
    assert result.valid is True


def test_invalid_tick_step_and_notional_fail():
    result = validate_order_against_filters(price=100.005, quantity=0.0005, filters=FILTERS)
    assert result.valid is False
    assert "PRICE_FILTER_STEP_INVALID" in result.reasons
    assert "LOT_SIZE_BELOW_MIN" in result.reasons
    assert "MIN_NOTIONAL_FAILED" in result.reasons
