from __future__ import annotations

import structlog

from polymarket_pro.models.market import MarketRecord, QuoteSnapshot
from polymarket_pro.models.orders import OrderIntent, OrderSide
from polymarket_pro.strategy.base import Strategy, StrategyContext
from polymarket_pro.strategy.market_filters import is_neg_risk

log = structlog.get_logger(__name__)


class SumUnderOneStrategy(Strategy):
    """Buy both YES and NO when best asks sum to less than ~$1 after fee buffer."""

    name = "sum_under_one"

    def on_binary_market(
        self,
        ctx: StrategyContext,
        market: MarketRecord,
        yes_quote: QuoteSnapshot,
        no_quote: QuoteSnapshot,
    ) -> list[OrderIntent]:
        if is_neg_risk(market):
            return []
        if market.closed or not market.active or not market.enable_order_book:
            return []

        ask_y = yes_quote.best_ask
        ask_n = no_quote.best_ask
        if ask_y is None or ask_n is None:
            return []

        market_liq = market.liquidity or 0.0
        if market_liq < ctx.settings.strategy_arb_min_liquidity:
            return []

        ay, an = float(ask_y), float(ask_n)
        combined = ay + an
        threshold = 1.0 - ctx.settings.strategy_arb_fee_buffer

        if combined > threshold:
            return []

        log.info(
            "sum_under_one_arb",
            slug=market.slug,
            combined_ask=combined,
            threshold=threshold,
        )
        sz = ctx.settings.strategy_arb_leg_size
        return [
            OrderIntent(
                token_id=yes_quote.token_id,
                side=OrderSide.BUY,
                price=round(min(ay, 0.99), 4),
                size=sz,
                strategy_name=self.name,
                strategy_id="sum_under_one",
                reason=f"pair_asks={combined:.4f}<={threshold:.4f}",
            ),
            OrderIntent(
                token_id=no_quote.token_id,
                side=OrderSide.BUY,
                price=round(min(an, 0.99), 4),
                size=sz,
                strategy_name=self.name,
                strategy_id="sum_under_one",
                reason=f"pair_asks={combined:.4f}<={threshold:.4f}",
            ),
        ]
