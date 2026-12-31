from __future__ import annotations

from typing import Any

import httpx

from polymarket_pro.config import Settings
from polymarket_pro.models.market import MarketRecord


class GammaClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or Settings()
        self._client = httpx.Client(
            base_url=self._settings.gamma_base_url.rstrip("/"),
            timeout=self._settings.http_timeout_s,
        )

    def close(self) -> None:
        self._client.close()

    def get_market(self, market_id: str) -> dict[str, Any]:
        r = self._client.get(f"/markets/{market_id}")
        r.raise_for_status()
        return r.json()

    def list_markets(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        active: bool | None = True,
        closed: bool | None = False,
        order: str | None = "volume24hr",
        ascending: bool | None = False,
        extra_params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if active is not None:
            params["active"] = str(active).lower()
        if closed is not None:
            params["closed"] = str(closed).lower()
        if order:
            params["order"] = order
        if ascending is not None:
            params["ascending"] = str(ascending).lower()
        if extra_params:
            params.update(extra_params)
        r = self._client.get("/markets", params=params)
        r.raise_for_status()
        data = r.json()
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and "data" in data:
            return list(data["data"])
        return []

    def fetch_markets_since_cursor(
        self,
        *,
        last_id: str | None,
        page_size: int = 100,
    ) -> tuple[list[MarketRecord], str | None]:
        markets = self.list_markets(limit=page_size, offset=0, order="id", ascending=False)
        records = [MarketRecord.from_gamma(m) for m in markets]
        next_cursor = records[0].gamma_market_id if records else last_id
        return records, next_cursor
