from __future__ import annotations

from collections import defaultdict
from typing import Any

from polymarket_pro.analytics.cohorts import realized_pnl_from_fill_series
from polymarket_pro.storage.database import Database


def strategy_performance_rows(db: Database) -> list[dict[str, Any]]:
    """Per strategy_id: fill count, FIFO realized PnL summed per token, win/loss token counts."""
    fills = list(db.iter_fills())
    by_sid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in fills:
        sid = str(f.get("strategy_id") or f.get("strategy_name") or "unknown")
        by_sid[sid].append(dict(f))

    rows: list[dict[str, Any]] = []
    for sid in sorted(by_sid.keys()):
        series = by_sid[sid]
        by_token: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for f in series:
            by_token[str(f["token_id"])].append(f)

        token_pnls = [realized_pnl_from_fill_series(s) for s in by_token.values()]

        total_pnl = sum(token_pnls)
        winning = sum(1 for p in token_pnls if p > 1e-9)
        losing = sum(1 for p in token_pnls if p < -1e-9)
        rows.append(
            {
                "strategy_id": sid,
                "total_fills": len(series),
                "total_pnl": total_pnl,
                "winning_tokens": winning,
                "losing_tokens": losing,
                "tokens_traded": len(token_pnls),
            }
        )
    return rows


def print_strategy_performance(db: Database) -> None:
    rows = strategy_performance_rows(db)
    if not rows:
        print("No fills yet — run dry-run strategy to populate ledger.")
        return

    w_sid = max(len(r["strategy_id"]) for r in rows)
    w_sid = max(w_sid, len("strategy_id"))

    header = (
        f"{'strategy_id':<{w_sid}}  "
        f"{'fills':>6}  "
        f"{'est_realized_pnl':>16}  "
        f"{'win_tok':>8}  "
        f"{'lose_tok':>8}  "
        f"{'tokens':>6}"
    )
    print(header)
    print("-" * len(header))
    for r in rows:
        print(
            f"{r['strategy_id']:<{w_sid}}  "
            f"{r['total_fills']:>6}  "
            f"{r['total_pnl']:>16.4f}  "
            f"{r['winning_tokens']:>8}  "
            f"{r['losing_tokens']:>8}  "
            f"{r['tokens_traded']:>6}"
        )
    print()
    print(
        "Note: est_realized_pnl is FIFO-like BUY/SELL pairing per token within each strategy_id "
        "(same method as cohort analytics). Mostly BUY-only paper runs show ~0 "
        "until you sell/flatten."
    )
