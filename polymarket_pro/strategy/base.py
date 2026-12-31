from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from polymarket_pro.config import Settings
from polymarket_pro.models.market import MarketRecord, QuoteSnapshot
from polymarket_pro.models.orders import OrderIntent

if TYPE_CHECKING:
    from polymarket_pro.storage.database import Database


@dataclass
class StrategyContext:
    db: Database
    settings: Settings = field(default_factory=Settings)


class Strategy:
    """Pluggable strategy: same interface for live, dry-run, and backtest."""

    name: str = "base"

    def on_catalog_market(self, ctx: StrategyContext, market: MarketRecord) -> list[OrderIntent]:
        return []

    def on_quote(
        self, ctx: StrategyContext, token_id: str, quote: QuoteSnapshot
    ) -> list[OrderIntent]:
        return []

    def on_resolution(
        self, ctx: StrategyContext, condition_id: str, outcome: str | None
    ) -> list[OrderIntent]:
        return []

    def on_binary_market(
        self,
        ctx: StrategyContext,
        market: MarketRecord,
        quote_yes: QuoteSnapshot,
        quote_no: QuoteSnapshot,
    ) -> list[OrderIntent]:
        """YES/NO outcome tokens; used for pair mispricing (asks summing below ~1)."""
        return []
