from __future__ import annotations

from typing import Any

from live_readiness_gate import LiveReadinessResult


class LiveExecutor:
    def __init__(self, client: Any | None = None) -> None:
        self.client = client

    def place_order(self, payload: dict[str, Any], readiness: LiveReadinessResult | None = None) -> None:
        raise RuntimeError("Live execution disabled by default")
