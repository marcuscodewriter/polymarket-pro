from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import websockets

from polymarket_pro.config import Settings

log = logging.getLogger(__name__)


@dataclass
class WsCallbacks:
    on_book: Callable[[str, dict[str, Any]], Awaitable[None] | None] | None = None
    on_best_bid_ask: Callable[[str, dict[str, Any]], Awaitable[None] | None] | None = None
    on_last_trade: Callable[[str, float], Awaitable[None] | None] | None = None
    on_new_market: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None
    on_market_resolved: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None
    on_raw: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None


class MarketWsClient:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        callbacks: WsCallbacks | None = None,
        custom_features: bool = True,
    ) -> None:
        self.settings = settings or Settings()
        self.callbacks = callbacks or WsCallbacks()
        self.custom_features = custom_features
        self._asset_ids: set[str] = set()
        self._stop = asyncio.Event()
        self._ws: Any = None
        self._ws_lock = asyncio.Lock()
        self._pending: set[asyncio.Task[None]] = set()

    def subscribe_assets(self, asset_ids: list[str]) -> None:
        new = [a for a in asset_ids if a not in self._asset_ids]
        self._asset_ids.update(asset_ids)
        if new and self._ws is not None:
            task = asyncio.create_task(self._send_dynamic_subscribe(new, op="subscribe"))
            self._pending.add(task)
            task.add_done_callback(self._pending.discard)

    async def _send_dynamic_subscribe(self, asset_ids: list[str], op: str) -> None:
        async with self._ws_lock:
            ws = self._ws
            if ws is None or not asset_ids:
                return
            payload: dict[str, Any] = {
                "assets_ids": asset_ids,
                "operation": op,
            }
            if self.custom_features:
                payload["custom_feature_enabled"] = True
            try:
                await ws.send(json.dumps(payload))
            except Exception:
                log.exception("clob_ws.dynamic_subscribe_failed")

    async def run_forever(self, reconnect_delay_s: float = 3.0) -> None:
        url = self.settings.clob_ws_market
        while not self._stop.is_set():
            try:
                await self._connect_and_listen(url)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Market WebSocket error; reconnecting in %s s", reconnect_delay_s)
                await asyncio.sleep(reconnect_delay_s)

    def stop(self) -> None:
        self._stop.set()

    async def _connect_and_listen(self, url: str) -> None:
        async with websockets.connect(url, ping_interval=None) as ws:
            async with self._ws_lock:
                self._ws = ws
            try:
                await self._send_subscribe(ws)
                ping_task = asyncio.create_task(self._ping_loop(ws))
                try:
                    async for message in ws:
                        await self._handle_message(message)
                finally:
                    ping_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await ping_task
            finally:
                async with self._ws_lock:
                    self._ws = None

    async def _send_subscribe(self, ws: Any) -> None:
        payload: dict[str, Any] = {
            "assets_ids": list(self._asset_ids),
            "type": "market",
        }
        if self.custom_features:
            payload["custom_feature_enabled"] = True
        await ws.send(json.dumps(payload))

    async def _ping_loop(self, ws: Any) -> None:
        while not self._stop.is_set():
            await asyncio.sleep(10)
            try:
                await ws.send("PING")
            except websockets.ConnectionClosed:
                return

    async def _handle_message(self, message: str | bytes) -> None:
        if isinstance(message, bytes):
            message = message.decode()
        if message == "PONG":
            return
        try:
            data = json.loads(message)
        except json.JSONDecodeError:
            return
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    await self._dispatch(item)
            return
        if isinstance(data, dict):
            await self._dispatch(data)

    async def _dispatch(self, data: dict[str, Any]) -> None:
        if self.callbacks.on_raw:
            maybe = self.callbacks.on_raw(data)
            if asyncio.iscoroutine(maybe):
                await maybe
        et = data.get("event_type") or data.get("type")
        if et == "book":
            aid = str(data.get("asset_id") or data.get("market") or "")
            if aid and self.callbacks.on_book:
                maybe = self.callbacks.on_book(aid, data)
                if asyncio.iscoroutine(maybe):
                    await maybe
        elif et in ("best_bid_ask", "best_bid_ask_updated"):
            aid = str(data.get("asset_id") or "")
            if aid and self.callbacks.on_best_bid_ask:
                maybe = self.callbacks.on_best_bid_ask(aid, data)
                if asyncio.iscoroutine(maybe):
                    await maybe
        elif et == "last_trade_price":
            aid = str(data.get("asset_id") or "")
            price = data.get("price") or data.get("last_trade_price")
            if aid and price is not None and self.callbacks.on_last_trade:
                maybe = self.callbacks.on_last_trade(aid, float(price))
                if asyncio.iscoroutine(maybe):
                    await maybe
        elif et == "new_market":
            if self.callbacks.on_new_market:
                maybe = self.callbacks.on_new_market(data)
                if asyncio.iscoroutine(maybe):
                    await maybe
        elif et == "market_resolved" and self.callbacks.on_market_resolved:
            maybe = self.callbacks.on_market_resolved(data)
            if asyncio.iscoroutine(maybe):
                await maybe
