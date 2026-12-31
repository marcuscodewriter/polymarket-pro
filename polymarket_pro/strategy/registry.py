from __future__ import annotations

from polymarket_pro.strategy.base import Strategy
from polymarket_pro.strategy.btc_5m import Btc5mStrategy
from polymarket_pro.strategy.multi_edge import MultiEdgeStrategy
from polymarket_pro.strategy.sports_outcomes import SportsOutcomesStrategy
from polymarket_pro.strategy.spread_liquidity import SpreadLiquidityStrategy
from polymarket_pro.strategy.sum_under_one import SumUnderOneStrategy
from polymarket_pro.strategy.threshold import ThresholdStrategy

_REGISTRY: dict[str, type[Strategy]] = {
    "threshold": ThresholdStrategy,
    "spread_liquidity": SpreadLiquidityStrategy,
    "sum_under_one": SumUnderOneStrategy,
    "btc_5m": Btc5mStrategy,
    "sports_outcomes": SportsOutcomesStrategy,
    "multi_edge": MultiEdgeStrategy,
}


def get_strategy(name: str) -> Strategy:
    cls = _REGISTRY.get(name)
    if cls is None:
        msg = f"Unknown strategy {name!r}; choose from {sorted(_REGISTRY)}"
        raise KeyError(msg)
    return cls()
