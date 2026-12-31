from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from polymarket_pro.models.orders import OrderIntent


@dataclass
class BrokerResult:
    ok: bool
    order_id: str | None = None
    error: str | None = None
    raw: dict[str, Any] | None = None


class ExecutionBroker(Protocol):
    def place_limit(self, intent: OrderIntent) -> BrokerResult: ...

    def cancel_all(self) -> None: ...
