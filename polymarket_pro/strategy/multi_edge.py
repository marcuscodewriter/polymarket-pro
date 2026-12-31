from __future__ import annotations

import structlog

from polymarket_pro.models.market import MarketRecord, QuoteSnapshot
from polymarket_pro.models.orders import OrderIntent
from polymarket_pro.strategy.base import Strategy, StrategyContext
from polymarket_pro.strategy.btc_5m import Btc5mStrategy
from polymarket_pro.strategy.sports_outcomes import SportsOutcomesStrategy
from polymarket_pro.strategy.sum_under_one import SumUnderOneStrategy

log = structlog.get_logger(__name__)


class MultiEdgeStrategy(Strategy):
    """Runs sum-under-one arb, BTC/short-crypto momentum, and sports microstructure."""

    name = "multi_edge"

    def __init__(self) -> None:
        self.arb = SumUnderOneStrategy()
        self.btc = Btc5mStrategy()
        self.sports = SportsOutcomesStrategy()
        log.info("multi_edge_initialized", components=["arb", "btc_5m", "sports"])

    def on_catalog_market(self, ctx: StrategyContext, market: MarketRecord) -> list[OrderIntent]:
        return []

    def on_quote(
        self, ctx: StrategyContext, token_id: str, quote: QuoteSnapshot
    ) -> list[OrderIntent]:
        return self.sports.on_quote(ctx, token_id, quote)

    def on_binary_market(
        self,
        ctx: StrategyContext,
        market: MarketRecord,
        yes_quote: QuoteSnapshot,
        no_quote: QuoteSnapshot,
    ) -> list[OrderIntent]:
        out: list[OrderIntent] = []
        out.extend(self.arb.on_binary_market(ctx, market, yes_quote, no_quote))
        out.extend(self.btc.on_binary_market(ctx, market, yes_quote, no_quote))
        return out
