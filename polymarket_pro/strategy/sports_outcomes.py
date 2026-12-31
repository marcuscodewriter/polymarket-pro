from __future__ import annotations

import structlog

from polymarket_pro.models.market import QuoteSnapshot
from polymarket_pro.models.orders import OrderIntent, OrderSide
from polymarket_pro.strategy.base import Strategy, StrategyContext
from polymarket_pro.strategy.market_filters import is_sports_market, market_record_from_db_row

log = structlog.get_logger(__name__)


class SportsOutcomesStrategy(Strategy):
    """Sports microstructure gate: spread, liquidity, mid band, top-of-book imbalance."""

    name = "sports_outcomes"

    def on_quote(
        self, ctx: StrategyContext, token_id: str, quote: QuoteSnapshot
    ) -> list[OrderIntent]:
        row = ctx.db.get_market_by_token(token_id)
        if not row:
            return []
        market = market_record_from_db_row(row)
        if market is None or not is_sports_market(market):
            return []
        if token_id != (market.clob_token_yes or ""):
            return []

        ask = quote.best_ask
        bid = quote.best_bid
        if ask is None or bid is None:
            return []

        liq = quote.liquidity if quote.liquidity is not None else 0.0
        if liq < ctx.settings.strategy_sports_min_liquidity:
            return []

        vol = quote.volume_24h if quote.volume_24h is not None else 0.0
        if vol < ctx.settings.strategy_sports_min_volume:
            return []

        ay, by = float(ask), float(bid)
        spread = ay - by
        if spread > ctx.settings.strategy_sports_max_spread:
            return []

        mid = (ay + by) / 2.0
        if not (
            ctx.settings.strategy_sports_mid_min <= mid <= ctx.settings.strategy_sports_mid_max
        ):
            return []

        bid_size = quote.best_bid_size if quote.best_bid_size is not None else 0.0
        ask_size = quote.best_ask_size if quote.best_ask_size is not None else 0.0
        imbalance = bid_size / (ask_size + 0.0001)

        if imbalance <= 3.0:
            return []

        log.info(
            "sports_microstructure",
            slug=market.slug,
            spread=spread,
            imbalance=imbalance,
        )
        sz = ctx.settings.strategy_sports_leg_size
        return [
            OrderIntent(
                token_id=quote.token_id,
                side=OrderSide.BUY,
                price=round(min(ay, 0.99), 4),
                size=sz,
                strategy_name=self.name,
                strategy_id="sports_outcomes",
                reason=f"imbalance={imbalance:.2f}",
            )
        ]
