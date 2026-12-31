from __future__ import annotations

from dataclasses import dataclass

import structlog

from polymarket_pro.models.market import QuoteSnapshot
from polymarket_pro.models.orders import OrderIntent, OrderSide
from polymarket_pro.strategy.base import StrategyContext

log = structlog.get_logger()


@dataclass
class ManagedPosition:
    """Long row from ledger_positions (strategy_tag holds opening strategy_id)."""

    token_id: str
    size: float
    avg_price: float
    strategy_id: str

    @classmethod
    def from_ledger_row(cls, row: dict) -> ManagedPosition:
        tag = row.get("strategy_tag")
        sid = (str(tag).strip() if tag is not None else "") or ""
        return cls(
            token_id=str(row["token_id"]),
            size=float(row["size"]),
            avg_price=float(row["avg_price"]),
            strategy_id=sid,
        )


class PositionManager:
    """Monitor long inventory vs quotes; emit marketable SELL intents (TP / SL)."""

    def evaluate_exits(
        self,
        ctx: StrategyContext,
        current_quotes: dict[str, QuoteSnapshot],
        open_positions: list[ManagedPosition],
    ) -> list[OrderIntent]:
        s = ctx.settings
        tp_margin = s.strategy_take_profit_cents
        sl_margin = s.strategy_stop_loss_cents
        intents: list[OrderIntent] = []

        for pos in open_positions:
            if pos.size <= 0:
                continue
            quote = current_quotes.get(pos.token_id)
            if quote is None or quote.best_bid is None:
                continue

            current_bid = float(quote.best_bid)
            entry = pos.avg_price

            is_take_profit = current_bid >= entry + tp_margin
            is_stop_loss = current_bid <= entry - sl_margin

            if not is_take_profit and not is_stop_loss:
                continue

            reason = "take_profit" if is_take_profit else "stop_loss"
            sid = pos.strategy_id or "unknown"
            log.info(
                "position_exit_signal",
                reason=reason,
                token_id=pos.token_id[:24],
                strategy_id=sid,
                entry=round(entry, 4),
                bid=round(current_bid, 4),
            )

            intents.append(
                OrderIntent(
                    token_id=pos.token_id,
                    side=OrderSide.SELL,
                    price=current_bid,
                    size=pos.size,
                    strategy_name="position_manager",
                    strategy_id=sid,
                    reason=reason,
                )
            )

        return intents
