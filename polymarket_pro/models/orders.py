from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class OrderSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass
class OrderIntent:
    token_id: str
    side: OrderSide
    price: float
    size: float
    strategy_name: str
    strategy_id: str = ""
    reason: str = ""
    post_only: bool = False

    def effective_strategy_id(self) -> str:
        sid = (self.strategy_id or "").strip()
        if sid:
            return sid
        return (self.strategy_name or "unknown").strip() or "unknown"
