from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


def parse_clob_token_ids(raw: Any) -> tuple[str | None, str | None]:
    if raw is None:
        return None, None
    if isinstance(raw, list) and len(raw) >= 2:
        return str(raw[0]), str(raw[1])
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
            if isinstance(data, list) and len(data) >= 2:
                return str(data[0]), str(data[1])
        except json.JSONDecodeError:
            return None, None
    return None, None


@dataclass
class MarketRecord:
    gamma_market_id: str
    condition_id: str | None
    question: str
    slug: str | None
    clob_token_yes: str | None
    clob_token_no: str | None
    neg_risk: bool = False
    tick_size: str | None = None
    enable_order_book: bool = True
    active: bool = True
    closed: bool = False
    tags: list[str] = field(default_factory=list)
    volume_24h: float | None = None
    liquidity: float | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @staticmethod
    def from_gamma(m: dict[str, Any]) -> MarketRecord:
        tid_yes, tid_no = parse_clob_token_ids(m.get("clobTokenIds"))
        tags: list[str] = []
        for t in m.get("tags") or []:
            if isinstance(t, dict) and t.get("slug"):
                tags.append(str(t["slug"]))
            elif isinstance(t, str):
                tags.append(t)
        neg_risk = bool(m.get("negRisk") or m.get("neg_risk"))
        slug_val = m.get("slug")
        return MarketRecord(
            gamma_market_id=str(m.get("id", "")),
            condition_id=m.get("conditionId") or m.get("condition_id"),
            question=str(m.get("question", "")),
            slug=str(slug_val) if slug_val else None,
            clob_token_yes=tid_yes,
            clob_token_no=tid_no,
            neg_risk=neg_risk,
            tick_size=str(m.get("orderPriceMinTickSize") or m.get("minimumTickSize") or "0.01"),
            enable_order_book=bool(m.get("enableOrderBook", True)),
            active=bool(m.get("active", True)),
            closed=bool(m.get("closed", False)),
            tags=tags,
            volume_24h=_f(m.get("volume24hr") or m.get("volume24h")),
            liquidity=_f(m.get("liquidity")),
            raw=dict(m),
        )


def _f(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


@dataclass
class QuoteSnapshot:
    token_id: str
    best_bid: float | None = None
    best_ask: float | None = None
    midpoint: float | None = None
    last_trade_price: float | None = None
    liquidity: float | None = None
    volume_24h: float | None = None
    best_bid_size: float | None = None
    best_ask_size: float | None = None


@dataclass
class PriceHistoryPoint:
    t: int
    p: float
