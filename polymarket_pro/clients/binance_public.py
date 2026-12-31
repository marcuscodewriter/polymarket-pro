from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class BinancePublicClient:
    """Public spot klines: try Binance.com, then Binance.US, then Bybit (spot)."""

    BINANCE_BASE_URLS = (
        "https://api.binance.com/api/v3",
        "https://api.binance.us/api/v3",
    )
    BYBIT_KLINE_URL = "https://api.bybit.com/v5/market/kline"

    @classmethod
    def get_recent_momentum(
        cls,
        symbol: str = "BTCUSDT",
        interval: str = "1m",
        limit: int = 5,
        *,
        timeout: float = 5.0,
    ) -> float:
        """Fractional change (last close - first open) / first open. Returns 0.0 on failure."""
        sym = symbol.upper()
        for base_url in cls.BINANCE_BASE_URLS:
            try:
                url = f"{base_url}/klines"
                params: dict[str, str | int] = {"symbol": sym, "interval": interval, "limit": limit}
                with httpx.Client(timeout=timeout) as client:
                    resp = client.get(url, params=params)
                if resp.status_code == 451:
                    logger.debug("[Binance] 451 at %s, trying next endpoint", base_url)
                    continue
                resp.raise_for_status()
                data: list[Any] = resp.json()
                mom = cls._momentum_from_binance_klines(data, limit)
                if mom is not None:
                    return mom
            except (httpx.HTTPError, ValueError, IndexError, TypeError) as e:
                logger.debug("[Binance] failed %s: %s", base_url, e)
                continue

        try:
            return cls._momentum_from_bybit(sym, interval, limit, timeout=timeout)
        except (httpx.HTTPError, ValueError, IndexError, TypeError, AttributeError) as e:
            logger.debug("[Bybit] fallback failed: %s", e)

        logger.warning("[PriceFeed] All endpoints failed for %s; momentum=0.0", sym)
        return 0.0

    @staticmethod
    def _momentum_from_binance_klines(data: list[Any], limit: int) -> float | None:
        del limit  # use whatever rows we received (>=2)
        if not data or len(data) < 2:
            return None
        open_price = float(data[0][1])
        close_price = float(data[-1][4])
        if open_price == 0:
            return None
        return (close_price - open_price) / open_price

    @classmethod
    def _momentum_from_bybit(
        cls,
        symbol: str,
        interval: str,
        limit: int,
        *,
        timeout: float,
    ) -> float:
        """Bybit v5 spot kline; interval 1 = 1 minute. List is newest-first."""
        interval_map = {"1m": "1", "3m": "3", "5m": "5", "15m": "15", "1h": "60"}
        iv = interval_map.get(interval, "1")
        params: dict[str, str | int] = {
            "category": "spot",
            "symbol": symbol,
            "interval": iv,
            "limit": min(limit, 1000),
        }
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(cls.BYBIT_KLINE_URL, params=params)
            resp.raise_for_status()
            body = resp.json()
        result = body.get("result") or {}
        rows = result.get("list") or []
        if not rows or len(rows) < 2:
            return 0.0
        rows_asc = list(reversed(rows))
        open_price = float(rows_asc[0][1])
        close_price = float(rows_asc[-1][4])
        if open_price == 0:
            return 0.0
        return (close_price - open_price) / open_price


def fetch_kline_return_pct(
    symbol: str,
    *,
    interval: str = "1m",
    lookback_candles: int = 6,
    settings: Any = None,
) -> float | None:
    _ = settings
    if lookback_candles < 2:
        return None
    return BinancePublicClient.get_recent_momentum(
        symbol=symbol, interval=interval, limit=lookback_candles
    )
