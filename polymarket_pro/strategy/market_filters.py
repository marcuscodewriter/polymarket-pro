from __future__ import annotations

import json
import re
from typing import Any

from polymarket_pro.models.market import MarketRecord

_COIN_RE = re.compile(r"\b(btc|bitcoin|eth|ethereum|sol|solana|xrp)\b")


def market_record_from_db_row(row: dict[str, Any]) -> MarketRecord | None:
    raw = json.loads(row.get("raw_json") or "{}")
    if not raw:
        return None
    return MarketRecord.from_gamma(raw)


def is_crypto_short_term(market: MarketRecord) -> bool:
    """Detects 5m/15m-style crypto up/down markets from slug and question."""
    text_identifiers = [
        (market.slug or "").lower(),
        (market.question or "").lower(),
    ]
    combined = " ".join(text_identifiers)

    has_coin = _COIN_RE.search(combined) is not None
    has_time = "5m" in combined or "15m" in combined or "5 min" in combined or "15 min" in combined
    has_direction = (
        "up" in combined
        or "down" in combined
        or "close above" in combined
        or "up or down" in combined
        or "up/down" in combined
    )

    return has_coin and has_time and has_direction


def is_sports_market(market: MarketRecord) -> bool:
    """Detects sports markets from tags, slug, and question."""
    sports_keywords = {
        "nba",
        "nfl",
        "epl",
        "mlb",
        "nhl",
        "soccer",
        "basketball",
        "football",
        "tennis",
        "ufc",
        "mma",
        "golf",
        "ncaa",
        "sports",
        "mls",
        "wnba",
    }

    if market.tags:
        tags_lower = {str(t).lower() for t in market.tags}
        if tags_lower.intersection(sports_keywords):
            return True

    slug = (market.slug or "").lower()
    q = (market.question or "").lower()
    blob = slug + " " + q
    return any(keyword in blob for keyword in sports_keywords)


def is_neg_risk(market: MarketRecord) -> bool:
    """Skip simple two-way arb when Polymarket marks neg-risk style groups."""
    if market.neg_risk:
        return True
    tags = market.tags or []
    return any(str(t).lower() in ("negrisk", "neg_risk", "negriskmarket") for t in tags)


def binance_symbol_for_short_crypto(market: MarketRecord) -> str:
    """Map short crypto up/down market text to a Binance spot symbol."""
    c = ((market.slug or "") + " " + (market.question or "")).lower()
    coins = set(_COIN_RE.findall(c))
    if coins & {"btc", "bitcoin"}:
        return "BTCUSDT"
    if coins & {"sol", "solana"}:
        return "SOLUSDT"
    if "xrp" in coins:
        return "XRPUSDT"
    return "ETHUSDT"
