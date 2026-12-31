from __future__ import annotations

from polymarket_pro.models.market import MarketRecord, QuoteSnapshot
from polymarket_pro.models.orders import OrderIntent, OrderSide
from polymarket_pro.strategy.base import Strategy, StrategyContext


class ThresholdStrategy(Strategy):
    """Reference: buy small size when midpoint is in a mid-probability band."""

    name = "threshold"

    def __init__(
        self,
        *,
        min_mid: float = 0.2,
        max_mid: float = 0.8,
        size: float = 5.0,
        max_spread: float = 0.08,
    ) -> None:
        self.min_mid = min_mid
        self.max_mid = max_mid
        self.size = size
        self.max_spread = max_spread

    def on_quote(
        self, ctx: StrategyContext, token_id: str, quote: QuoteSnapshot
    ) -> list[OrderIntent]:
        mid = quote.midpoint
        if mid is None:
            return []
        bid = quote.best_bid
        ask = quote.best_ask
        spread = (ask - bid) if bid is not None and ask is not None else None
        if spread is not None and spread > self.max_spread:
            return []
        if not (self.min_mid <= mid <= self.max_mid):
            return []
        pos = ctx.db.ledger_get(token_id)
        if pos and float(pos["size"]) >= self.size * 0.99:
            return []
        price = min(max(mid, 0.01), 0.99)
        return [
            OrderIntent(
                token_id=token_id,
                side=OrderSide.BUY,
                price=round(price, 4),
                size=self.size,
                strategy_name=self.name,
                strategy_id="threshold",
                reason="mid_in_band",
            )
        ]

    def on_catalog_market(self, ctx: StrategyContext, market: MarketRecord) -> list[OrderIntent]:
        return []
