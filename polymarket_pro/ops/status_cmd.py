from __future__ import annotations

from datetime import UTC, datetime

from polymarket_pro.portfolio.ledger import PortfolioLedger
from polymarket_pro.storage.database import Database


def print_system_status(db: Database) -> None:
    s = db.status_summary()
    print("=== polymarket-pro status ===")
    print(f"markets in DB:              {s['markets_n']}")
    print(f"quotes cached:              {s['quotes_n']}")
    print(f"quotes updated in 15m:      {s['quotes_updated_last_15m']}")
    if s["last_quote_age_s"] is not None:
        print(f"newest quote age (s):       {s['last_quote_age_s']:.0f}")
    else:
        print("newest quote age (s):       (no quotes yet — is ingest running?)")
    print(f"order intents (total):      {s['order_intents_total']}")
    print(f"order intents filled:       {s['order_intents_filled']}")
    print(f"order intents not filled:   {s['order_intents_not_filled']}")
    print(f"fills recorded:             {s['fills_n']}")
    print(f"ledger positions:           {s['ledger_positions_n']}")
    print()
    print("Recent fills (newest first):")
    recent = db.recent_fills(8)
    if not recent:
        print("  (none)")
    else:
        for f in recent:
            ts = float(f["ts"])
            dt = datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
            sid = f.get("strategy_id") or ""
            name = f.get("strategy_name") or ""
            strat = f"{name}" + (f" [{sid}]" if sid else "")
            print(
                f"  {dt}  {f['side']} {f['size']} @ {float(f['price']):.4f}  "
                f"token={str(f['token_id'])[:20]}…  {strat}"
            )
    print()
    print("Open positions (mark = midpoint or last trade from cache):")
    led = PortfolioLedger(db)
    positions = led.positions_with_marks()
    if not positions:
        print("  (none)")
    else:
        for p in positions:
            u = p.unrealized_pnl
            upnl = f"{u:.4f}" if u is not None else "n/a"
            print(
                f"  token={p.token_id[:24]}…  size={p.size:.4f}  avg={p.avg_price:.4f}  "
                f"mark={p.mark_price}  unrealized_pnl={upnl}"
            )
