from __future__ import annotations

from typing import Any

from polymarket_pro.config import Settings, require_live_allowed
from polymarket_pro.execution.broker import BrokerResult
from polymarket_pro.models.orders import OrderIntent, OrderSide
from polymarket_pro.storage.database import Database

try:
    from py_clob_client.client import ClobClient
    from py_clob_client.clob_types import OrderArgs
    from py_clob_client.order_builder.constants import BUY, SELL
except ImportError:
    ClobClient = None  # type: ignore[misc, assignment]


class LiveBroker:
    def __init__(self, db: Database, settings: Settings | None = None) -> None:
        if ClobClient is None:
            raise RuntimeError("py-clob-client is required for live trading")
        self.db = db
        self.settings = settings or Settings()
        require_live_allowed(self.settings)
        pk = self.settings.private_key
        if not pk:
            raise RuntimeError("PRIVATE_KEY is required for live mode")
        self._client = ClobClient(
            self.settings.clob_host,
            key=pk,
            chain_id=self.settings.chain_id,
            signature_type=self.settings.signature_type,
            funder=self.settings.funder,
        )
        self._client.set_api_creds(self._client.create_or_derive_api_creds())

    def place_limit(self, intent: OrderIntent) -> BrokerResult:
        require_live_allowed(self.settings)
        side = BUY if intent.side == OrderSide.BUY else SELL
        order = OrderArgs(
            token_id=intent.token_id,
            price=float(intent.price),
            size=float(intent.size),
            side=side,
        )
        try:
            resp = self._client.create_and_post_order(order, options=None)
        except Exception as e:  # noqa: BLE001 - any failure must still be recorded as unfilled
            self.db.record_order_intent("live", intent, filled=False, broker_ref=None)
            return BrokerResult(False, error=str(e))

        body: dict[str, Any] = resp if isinstance(resp, dict) else {"resp": str(resp)}
        oid = str(body.get("orderID") or body.get("order_id") or "")
        success = bool(body.get("success", True)) and bool(oid)
        self.db.record_order_intent("live", intent, filled=success, broker_ref=oid or None)
        if success:
            # Conservative: treat posted order as working; user-channel should confirm fills
            pass
        return BrokerResult(ok=success, order_id=oid or None, raw=body)

    def cancel_all(self) -> None:
        require_live_allowed(self.settings)
        self._client.cancel_all()
