from __future__ import annotations

from typing import Any

import httpx

from polymarket_pro.config import Settings


class ClobRestClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or Settings()
        base = self._settings.clob_host.rstrip("/")
        self._client = httpx.Client(base_url=base, timeout=self._settings.http_timeout_s)

    def close(self) -> None:
        self._client.close()

    def get_book(self, token_id: str) -> dict[str, Any]:
        r = self._client.get("/book", params={"token_id": token_id})
        r.raise_for_status()
        return r.json()

    def get_midpoint(self, token_id: str) -> float | None:
        r = self._client.get("/midpoint", params={"token_id": token_id})
        r.raise_for_status()
        data = r.json()
        if isinstance(data, dict) and "mid" in data:
            return float(data["mid"])
        return float(data) if isinstance(data, (int, float, str)) else None

    def get_spread(self, token_id: str) -> dict[str, Any]:
        r = self._client.get("/spread", params={"token_id": token_id})
        r.raise_for_status()
        return r.json()

    def get_prices_history(
        self,
        token_id: str,
        *,
        interval: str = "1d",
        start_ts: int | None = None,
        end_ts: int | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"market": token_id, "interval": interval}
        if start_ts is not None:
            params["startTs"] = start_ts
        if end_ts is not None:
            params["endTs"] = end_ts
        r = self._client.get("/prices-history", params=params)
        r.raise_for_status()
        body = r.json()
        hist = body.get("history") if isinstance(body, dict) else None
        return list(hist) if isinstance(hist, list) else []

    def best_bid_ask_from_book(self, book: dict[str, Any]) -> tuple[float | None, float | None]:
        bids = book.get("bids") or []
        asks = book.get("asks") or []
        best_bid = max((float(x["price"]) for x in bids), default=None) if bids else None
        best_ask = min((float(x["price"]) for x in asks), default=None) if asks else None
        return best_bid, best_ask

    @staticmethod
    def best_bid_ask_sizes(book: dict[str, Any]) -> tuple[float | None, float | None]:
        bids = book.get("bids") or []
        asks = book.get("asks") or []
        if not bids or not asks:
            return None, None
        bb_row = max(bids, key=lambda x: float(x["price"]))
        ba_row = min(asks, key=lambda x: float(x["price"]))
        return float(bb_row["size"]), float(ba_row["size"])
