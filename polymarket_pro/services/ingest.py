from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import httpx
import structlog

from polymarket_pro.clients.gamma import GammaClient
from polymarket_pro.config import Settings
from polymarket_pro.models.market import MarketRecord
from polymarket_pro.realtime.clob_ws import MarketWsClient, WsCallbacks
from polymarket_pro.storage.database import Database

log = structlog.get_logger()


def _extract_market_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if "market" in payload and isinstance(payload["market"], dict):
        return payload["market"]
    return payload


def _gamma_id_from_ws(data: dict[str, Any]) -> str | None:
    m = _extract_market_payload(data)
    for key in ("id", "market_id", "gamma_id"):
        if m.get(key) is not None:
            return str(m.get(key))
    if data.get("id") is not None:
        return str(data.get("id"))
    return None


class IngestService:
    """CLOB market WebSocket + periodic Gamma poll; persists catalog and quotes."""

    def __init__(
        self,
        db: Database,
        settings: Settings | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or Settings()
        self._gamma = GammaClient(self.settings)
        self._ws = MarketWsClient(
            self.settings,
            callbacks=WsCallbacks(
                on_book=self._on_book,
                on_best_bid_ask=self._on_bba,
                on_last_trade=self._on_last,
                on_new_market=self._on_new_market,
                on_market_resolved=self._on_resolved,
            ),
            custom_features=True,
        )

    def close(self) -> None:
        self._gamma.close()

    async def run(self, *, poll_interval_s: float = 120.0) -> None:
        self.db.init_schema()
        await self._prime_assets()
        poll_task = asyncio.create_task(self._gamma_poll_loop(poll_interval_s))
        try:
            await self._ws.run_forever()
        finally:
            poll_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await poll_task
            self._ws.stop()

    async def _prime_assets(self) -> None:
        tokens: list[str] = []
        for row in self.db.iter_markets(active_only=True):
            for k in ("clob_token_yes", "clob_token_no"):
                v = row.get(k)
                if v:
                    tokens.append(str(v))
        for t in tokens[:200]:
            self._ws.subscribe_assets([t])
        if not tokens:
            log.info("ingest.no_initial_tokens_subscribe_global_features")

    async def _gamma_poll_loop(self, interval: float) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                self._poll_gamma_page()
            except Exception:
                log.exception("ingest.gamma_poll_failed")

    def _poll_gamma_page(self) -> None:
        markets = self._gamma.list_markets(limit=50, offset=0)
        for m in markets:
            rec = MarketRecord.from_gamma(m)
            self.db.upsert_market(rec)
            for tid in (rec.clob_token_yes, rec.clob_token_no):
                if tid:
                    self._ws.subscribe_assets([tid])
        log.info("ingest.gamma_poll", count=len(markets))

    async def _on_book(self, asset_id: str, data: dict[str, Any]) -> None:
        bids = data.get("bids") or []
        asks = data.get("asks") or []
        best_bid = max((float(x["price"]) for x in bids), default=None) if bids else None
        best_ask = min((float(x["price"]) for x in asks), default=None) if asks else None
        mid = (best_bid + best_ask) / 2 if best_bid is not None and best_ask is not None else None
        self.db.upsert_quote(asset_id, best_bid, best_ask, mid, None)

    async def _on_bba(self, asset_id: str, data: dict[str, Any]) -> None:
        bid = data.get("best_bid") or data.get("bid")
        ask = data.get("best_ask") or data.get("ask")
        bb = float(bid) if bid is not None else None
        ba = float(ask) if ask is not None else None
        mid = (bb + ba) / 2 if bb is not None and ba is not None else None
        self.db.upsert_quote(asset_id, bb, ba, mid, None)

    async def _on_last(self, asset_id: str, price: float) -> None:
        q = self.db.get_quote(asset_id) or {}
        self.db.upsert_quote(
            asset_id,
            q.get("best_bid"),
            q.get("best_ask"),
            q.get("midpoint"),
            price,
        )

    async def _on_new_market(self, data: dict[str, Any]) -> None:
        gid = _gamma_id_from_ws(data)
        if gid:
            try:
                raw = self._gamma.get_market(gid)
                rec = MarketRecord.from_gamma(raw)
                self.db.upsert_market(rec)
                for tid in (rec.clob_token_yes, rec.clob_token_no):
                    if tid:
                        self._ws.subscribe_assets([tid])
                log.info("ingest.new_market", gamma_id=gid, question=rec.question[:80])
            except httpx.HTTPStatusError as e:
                code = e.response.status_code if e.response is not None else None
                if code == 404:
                    log.warning(
                        "ingest.new_market_gamma_not_ready",
                        gamma_id=gid,
                        detail="Gamma /markets/{id} 404 — often transient right after WS event",
                    )
                else:
                    log.exception("ingest.new_market_enrich_failed", gamma_id=gid, status=code)
            except Exception:
                log.exception("ingest.new_market_enrich_failed", gamma_id=gid)
        else:
            log.info("ingest.new_market_raw", payload_keys=list(data.keys()))

    async def _on_resolved(self, data: dict[str, Any]) -> None:
        m = _extract_market_payload(data)
        cond = m.get("conditionId") or m.get("condition_id") or data.get("condition_id")
        outcome = m.get("winningOutcome") or m.get("outcome")
        if cond:
            self.db.mark_resolved(str(cond), str(outcome) if outcome else None)
            log.info("ingest.market_resolved", condition_id=cond, outcome=outcome)
