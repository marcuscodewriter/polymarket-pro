from __future__ import annotations

import time
import uuid

from polymarket_pro.clients.clob import ClobRestClient
from polymarket_pro.config import Settings
from polymarket_pro.execution.broker import BrokerResult
from polymarket_pro.models.orders import OrderIntent, OrderSide
from polymarket_pro.storage.database import Database


class DryRunBroker:
    """Simulate fills using current CLOB book (taker crossing)."""

    def __init__(
        self, db: Database, settings: Settings | None = None, mode: str = "dry-run"
    ) -> None:
        self.db = db
        self.settings = settings or Settings()
        self.mode = mode
        self._clob = ClobRestClient(self.settings)

    def close(self) -> None:
        self._clob.close()

    def place_limit(self, intent: OrderIntent) -> BrokerResult:
        book = self._clob.get_book(intent.token_id)
        bids = book.get("bids") or []
        asks = book.get("asks") or []
        best_bid = max((float(x["price"]) for x in bids), default=None) if bids else None
        best_ask = min((float(x["price"]) for x in asks), default=None) if asks else None
        if best_bid is None or best_ask is None:
            oid = f"dry-{uuid.uuid4()}"
            self.db.record_order_intent(self.mode, intent, filled=False, broker_ref=oid)
            return BrokerResult(False, order_id=oid, error="no_book")

        if intent.side == OrderSide.BUY:
            if intent.price < best_ask:
                oid = f"dry-{uuid.uuid4()}"
                self.db.record_order_intent(self.mode, intent, filled=False, broker_ref=oid)
                return BrokerResult(False, order_id=oid, error="non_marketable")
            fill_px = best_ask
        else:
            if intent.price > best_bid:
                oid = f"dry-{uuid.uuid4()}"
                self.db.record_order_intent(self.mode, intent, filled=False, broker_ref=oid)
                return BrokerResult(False, order_id=oid, error="non_marketable")
            fill_px = best_bid

        fee = abs(fill_px * intent.size) * 0.001
        oid = f"dry-filled-{uuid.uuid4()}"
        self.db.record_order_intent(self.mode, intent, filled=True, broker_ref=oid)
        mrow = self.db.get_market_by_token(intent.token_id)
        tags: list[str] = []
        if mrow and mrow.get("tags_json"):
            import json

            try:
                tj = json.loads(mrow["tags_json"])
                if isinstance(tj, list):
                    tags = [str(x) for x in tj]
            except json.JSONDecodeError:
                pass
        sid = intent.effective_strategy_id()
        realized = -fee
        if intent.side == OrderSide.SELL:
            pos = self.db.ledger_get(intent.token_id)
            if pos and float(pos["size"]) > 0:
                closed = min(intent.size, float(pos["size"]))
                realized += (fill_px - float(pos["avg_price"])) * closed
        self.db.record_fill(
            self.mode,
            intent.token_id,
            intent.side,
            fill_px,
            intent.size,
            fee,
            intent.strategy_name,
            strategy_id=sid,
            cohort_tags=tags,
        )
        self.db.ledger_apply_fill(
            intent.token_id,
            intent.side,
            fill_px,
            intent.size,
            strategy_tag=sid,
        )
        day = time.strftime("%Y-%m-%d", time.gmtime())
        self.db.add_daily_pnl(day, realized)

        return BrokerResult(True, order_id=oid, raw={"filled_price": fill_px})

    def cancel_all(self) -> None:
        return
