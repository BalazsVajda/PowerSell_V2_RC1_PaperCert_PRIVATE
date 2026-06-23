from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, is_dataclass
from typing import Any


class OrderIdRegistry:
    def __init__(self) -> None:
        self._seen: set[str] = set()

    def reserve(self, setup_key: str) -> bool:
        if setup_key in self._seen:
            return False
        self._seen.add(setup_key)
        return True


def canonical_setup_key(payload: dict[str, Any]) -> str:
    clean = _clean(payload)
    return hashlib.sha256(json.dumps(clean, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()[:16]


def make_client_order_id(mode: str, symbol: str, side: str, setup_payload: dict[str, Any], *, timestamp: int | None = None) -> str:
    ts = int(timestamp if timestamp is not None else time.time() * 1000)
    digest = canonical_setup_key(setup_payload)[:10]
    return f"powersell_{mode.lower()}_{symbol.upper()}_{side.upper()}_{ts}_{digest}"


def _clean(value: Any) -> Any:
    if is_dataclass(value):
        return _clean(asdict(value))
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return value
