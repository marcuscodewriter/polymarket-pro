from __future__ import annotations

import structlog

from polymarket_pro.clients.binance_public import BinancePublicClient
from polymarket_pro.models.market import MarketRecord, QuoteSnapshot
from polymarket_pro.models.orders import OrderIntent, OrderSide
from polymarket_pro.strategy.base import Strategy, StrategyContext
from polymarket_pro.strategy.market_filters import (
    binance_symbol_for_short_crypto,
    is_crypto_short_term,
)

log = structlog.get_logger(__name__)


class Btc5mStrategy(Strategy):
    """Short-window crypto up/down: Binance momentum vs Polymarket YES book (binary hook)."""

    name = "btc_5m"

    def on_binary_market(
        self,
        ctx: StrategyContext,
        market: MarketRecord,
        yes_quote: QuoteSnapshot,
        no_quote: QuoteSnapshot,
    ) -> list[OrderIntent]:
        if not is_crypto_short_term(market):
            return []

        ask_y = yes_quote.best_ask
        bid_y = yes_quote.best_bid
        ask_n = no_quote.best_ask
        if ask_y is None or bid_y is None or ask_n is None:
            return []

        liq = yes_quote.liquidity if yes_quote.liquidity is not None else 0.0
        if liq < ctx.settings.strategy_btc5m_min_liquidity:
            return []

        ay, by, an = float(ask_y), float(bid_y), float(ask_n)
        mid_y = (ay + by) / 2.0

        symbol = binance_symbol_for_short_crypto(market)
        momentum = BinancePublicClient.get_recent_momentum(
            symbol=symbol,
            interval="1m",
            limit=max(2, ctx.settings.strategy_btc5m_kline_lookback),
        )

        prob_shift = momentum * ctx.settings.strategy_btc5m_momentum_scale
        fair_yes = max(0.01, min(0.99, mid_y + prob_shift))

        edge_yes = fair_yes - ay
        fair_no = 1.0 - fair_yes
        edge_no = fair_no - an
        min_edge = ctx.settings.strategy_btc5m_min_edge
        sz = ctx.settings.strategy_btc5m_leg_size

        if edge_yes > min_edge:
            log.info(
                "btc5m_yes_edge",
                slug=market.slug,
                fair_yes=fair_yes,
                ask_y=ay,
                edge_yes=edge_yes,
                symbol=symbol,
            )
            return [
                OrderIntent(
                    token_id=yes_quote.token_id,
                    side=OrderSide.BUY,
                    price=round(min(ay, 0.99), 4),
                    size=sz,
                    strategy_name=self.name,
                    strategy_id="btc_5m",
                    reason=f"fair_yes={fair_yes:.3f} ask={ay:.3f}",
                )
            ]

        if edge_no > min_edge:
            log.info(
                "btc5m_no_edge",
                slug=market.slug,
                fair_no=fair_no,
                ask_n=an,
                edge_no=edge_no,
                symbol=symbol,
            )
            return [
                OrderIntent(
                    token_id=no_quote.token_id,
                    side=OrderSide.BUY,
                    price=round(min(an, 0.99), 4),
                    size=sz,
                    strategy_name=self.name,
                    strategy_id="btc_5m",
                    reason=f"fair_no={fair_no:.3f} ask={an:.3f}",
                )
            ]

        return []
