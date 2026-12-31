from __future__ import annotations

import json

from polymarket_pro.models.market import MarketRecord, QuoteSnapshot
from polymarket_pro.models.orders import OrderIntent, OrderSide
from polymarket_pro.strategy.base import Strategy, StrategyContext


class SpreadLiquidityStrategy(Strategy):
    """Reference: require minimum liquidity/volume from Gamma row and tight quoted spread."""

    name = "spread_liquidity"

    def __init__(
        self,
        *,
        min_liquidity: float = 15_000.0,
        min_volume_24h: float = 5_000.0,
        max_spread: float = 0.06,
        min_mid: float = 0.15,
        max_mid: float = 0.85,
        size: float = 5.0,
    ) -> None:
        self.min_liquidity = min_liquidity
        self.min_volume_24h = min_volume_24h
        self.max_spread = max_spread
        self.min_mid = min_mid
        self.max_mid = max_mid
        self.size = size

    def on_catalog_market(self, ctx: StrategyContext, market: MarketRecord) -> list[OrderIntent]:
        if market.clob_token_yes is None:
            return []
        liq = market.liquidity or 0.0
        vol = market.volume_24h or 0.0
        if liq < self.min_liquidity or vol < self.min_volume_24h:
            return []
        qrow = ctx.db.get_quote(market.clob_token_yes) or {}
        bid = qrow.get("best_bid")
        ask = qrow.get("best_ask")
        mid = qrow.get("midpoint")
        if bid is None or ask is None or mid is None:
            return []
        spread = float(ask) - float(bid)
        mid_f = float(mid)
        if spread > self.max_spread or not (self.min_mid <= mid_f <= self.max_mid):
            return []
        pos = ctx.db.ledger_get(market.clob_token_yes)
        if pos and float(pos["size"]) >= self.size * 0.99:
            return []
        price = min(max(mid_f, 0.01), 0.99)
        return [
            OrderIntent(
                token_id=market.clob_token_yes,
                side=OrderSide.BUY,
                price=round(price, 4),
                size=self.size,
                strategy_name=self.name,
                strategy_id="spread_liquidity",
                reason="liquidity_spread_ok",
            )
        ]

    def on_quote(
        self, ctx: StrategyContext, token_id: str, quote: QuoteSnapshot
    ) -> list[OrderIntent]:
        mrow = ctx.db.get_market_by_token(token_id)
        if not mrow:
            return []
        tags = json.loads(mrow["tags_json"] or "[]")
        mr = MarketRecord(
            gamma_market_id=str(mrow["gamma_market_id"]),
            condition_id=mrow.get("condition_id"),
            question=str(mrow["question"] or ""),
            slug=None,
            clob_token_yes=mrow.get("clob_token_yes"),
            clob_token_no=mrow.get("clob_token_no"),
            neg_risk=bool(mrow["neg_risk"]),
            tick_size=mrow.get("tick_size"),
            enable_order_book=bool(mrow["enable_order_book"]),
            active=bool(mrow["active"]),
            closed=bool(mrow["closed"]),
            tags=tags if isinstance(tags, list) else [],
            volume_24h=mrow.get("volume_24h"),
            liquidity=mrow.get("liquidity"),
        )
        if token_id != mr.clob_token_yes:
            return []
        mid = quote.midpoint
        bid = quote.best_bid
        ask = quote.best_ask
        if mid is None or bid is None or ask is None:
            return []
        liq = mr.liquidity or 0.0
        vol = mr.volume_24h or 0.0
        if liq < self.min_liquidity or vol < self.min_volume_24h:
            return []
        spread = ask - bid
        if spread > self.max_spread or not (self.min_mid <= mid <= self.max_mid):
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
                strategy_id="spread_liquidity",
                reason="quote_refresh",
            )
        ]
