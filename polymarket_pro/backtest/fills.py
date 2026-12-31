from __future__ import annotations

from dataclasses import dataclass

from polymarket_pro.models.orders import OrderIntent, OrderSide


@dataclass
class SimulatedFill:
    token_id: str
    side: OrderSide
    price: float
    size: float
    fee: float


def simulate_limit_fill(
    intent: OrderIntent,
    *,
    best_bid: float,
    best_ask: float,
    midpoint: float,
    taker_fee_rate: float = 0.0,
) -> SimulatedFill | None:
    """Taker model: BUY fills at ask if limit crosses the ask or is at/above mid; SELL symmetric."""

    if intent.side == OrderSide.BUY:
        if intent.price + 1e-9 < best_ask and intent.price + 1e-9 < midpoint:
            return None
        px = best_ask
    else:
        if intent.price - 1e-9 > best_bid and intent.price - 1e-9 > midpoint:
            return None
        px = best_bid
    fee = abs(px * intent.size) * taker_fee_rate
    return SimulatedFill(
        token_id=intent.token_id,
        side=intent.side,
        price=px,
        size=intent.size,
        fee=fee,
    )


def synthetic_book_from_mid(mid: float, spread: float) -> tuple[float, float, float]:
    half = spread / 2
    bid = max(mid - half, 0.001)
    ask = min(mid + half, 0.999)
    return bid, ask, mid
