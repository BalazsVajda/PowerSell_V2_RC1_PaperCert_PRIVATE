from __future__ import annotations

import hashlib
import json
from typing import Any

PULLBACK_EMA25 = "pullback_ema25"
QUICK_SCALP = "quick_scalp_pullback"
BREAKOUT_MOMENTUM = "breakout_momentum"
KNOWN_STRATEGIES = (PULLBACK_EMA25, QUICK_SCALP, BREAKOUT_MOMENTUM)


def is_strategy_enabled(strategy_name: str, args: Any = None, settings: Any = None) -> bool:
    name = str(strategy_name or "")
    if name == PULLBACK_EMA25:
        return True
    if name == QUICK_SCALP:
        cli_enabled = bool(getattr(args, "quick_scalp", False)) if args is not None else False
        config_enabled = bool(getattr(settings, "quick_scalp_enabled", False)) if settings is not None else False
        return bool(cli_enabled or config_enabled)
    if name == BREAKOUT_MOMENTUM:
        cli_enabled = bool(getattr(args, "breakout_momentum", False)) if args is not None else False
        config_enabled = bool(getattr(settings, "breakout_momentum_enabled", False)) if settings is not None else False
        return bool(cli_enabled or config_enabled)
    return False


def strategy_enablement(args: Any = None, settings: Any = None, strategies: list[str] | tuple[str, ...] | None = None) -> dict[str, Any]:
    registered = sorted(strategies or KNOWN_STRATEGIES)
    enabled = sorted(name for name in registered if is_strategy_enabled(name, args, settings))
    disabled = sorted(name for name in registered if name not in enabled)
    cli_flags = {
        "quick_scalp": bool(getattr(args, "quick_scalp", False)) if args is not None else False,
        "breakout_momentum": bool(getattr(args, "breakout_momentum", False)) if args is not None else False,
    }
    config_values = {
        "quick_scalp_enabled": bool(getattr(settings, "quick_scalp_enabled", False)) if settings is not None else False,
        "breakout_momentum_enabled": bool(getattr(settings, "breakout_momentum_enabled", False)) if settings is not None else False,
    }
    snapshot_payload = {
        "registered_strategies": registered,
        "enabled_strategies": enabled,
        "disabled_strategies": disabled,
        "cli_flags": cli_flags,
        "config_values": config_values,
    }
    snapshot_id = hashlib.sha256(json.dumps(snapshot_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()[:16]
    return {
        "registered_strategies": registered,
        "enabled_strategies": enabled,
        "disabled_strategies": disabled,
        "enablement_snapshot_id": f"SE-{snapshot_id}",
        "cli_flags": cli_flags,
        "config_values": config_values,
    }
