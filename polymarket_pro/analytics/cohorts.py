from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from polymarket_pro.storage.database import Database


@dataclass
class CohortStats:
    key: str
    trades: int
    wins: int
    losses: int
    gross_pnl: float
    win_rate: float
    expectancy: float

    @staticmethod
    def empty(key: str) -> CohortStats:
        return CohortStats(
            key=key, trades=0, wins=0, losses=0, gross_pnl=0.0, win_rate=0.0, expectancy=0.0
        )


def cohort_report(db: Database, *, min_trades: int = 5) -> list[CohortStats]:
    """Group fills by the market's first tag and score round trips (BUY vs next SELL).

    For MVP: pair FIFO per token approximate round-trip PnL.
    """
    fills = list(db.iter_fills())
    by_token: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in fills:
        by_token[str(f["token_id"])].append(f)

    tag_buckets: dict[str, list[float]] = defaultdict(list)

    for token_id, series in by_token.items():
        mrow = db.get_market_by_token(token_id)
        key = "untagged"
        if mrow and mrow.get("tags_json"):
            try:
                tj = json.loads(mrow["tags_json"])
                if isinstance(tj, list) and tj:
                    key = str(tj[0])
            except json.JSONDecodeError:
                key = "untagged"
        pnl = _pairwise_pnl(series)
        tag_buckets[key].append(pnl)

    out: list[CohortStats] = []
    for key, pnls in sorted(tag_buckets.items()):
        if len(pnls) < min_trades:
            continue
        wins = sum(1 for x in pnls if x > 0)
        losses = sum(1 for x in pnls if x < 0)
        total = len(pnls)
        gross = sum(pnls)
        wr = wins / total if total else 0.0
        exp = gross / total if total else 0.0
        out.append(
            CohortStats(
                key=key,
                trades=total,
                wins=wins,
                losses=losses,
                gross_pnl=gross,
                win_rate=wr,
                expectancy=exp,
            )
        )
    return out


def realized_pnl_from_fill_series(series: list[dict[str, Any]]) -> float:
    """FIFO-style realized PnL for one token's fill history."""
    return _pairwise_pnl(series)


def _pairwise_pnl(series: list[dict[str, Any]]) -> float:
    """Approximate: alternating BUY/SELL cycles on same token."""
    qty = 0.0
    cost = 0.0
    realized = 0.0
    for f in sorted(series, key=lambda x: float(x["ts"])):
        side = str(f["side"])
        px = float(f["price"])
        sz = float(f["size"])
        fee = float(f.get("fee_paid") or 0)
        if side == "BUY":
            cost += px * sz + fee
            qty += sz
        else:
            if qty > 0:
                avg = cost / qty if qty else px
                realized += (px - avg) * min(sz, qty) - fee
                sold = min(sz, qty)
                qty -= sold
                cost -= avg * sold
            else:
                realized += -fee
    return realized


def print_cohort_report(db: Database, *, min_trades: int = 5) -> None:
    rows = cohort_report(db, min_trades=min_trades)
    if not rows:
        print("No cohorts met min_trades threshold.")
        return
    for r in rows:
        print(
            f"{r.key}: n={r.trades} win_rate={r.win_rate:.2%} "
            f"expectancy={r.expectancy:.4f} gross_pnl={r.gross_pnl:.2f}"
        )
