from __future__ import annotations

from typing import Any

import httpx

from polymarket_pro.config import Settings


class DataApiClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or Settings()
        self._client = httpx.Client(
            base_url=self._settings.data_api_base_url.rstrip("/"),
            timeout=self._settings.http_timeout_s,
        )

    def close(self) -> None:
        self._client.close()

    def get_positions(
        self,
        user: str,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        r = self._client.get(
            "/positions",
            params={"user": user, "limit": limit, "offset": offset},
        )
        r.raise_for_status()
        data = r.json()
        return list(data) if isinstance(data, list) else []

    def get_closed_positions(
        self,
        user: str,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        r = self._client.get(
            "/closed-positions",
            params={"user": user, "limit": limit, "offset": offset},
        )
        r.raise_for_status()
        data = r.json()
        return list(data) if isinstance(data, list) else []
