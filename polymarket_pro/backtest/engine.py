from __future__ import annotations

from dataclasses import dataclass, field

from polymarket_pro.backtest.fills import (
    SimulatedFill,
    simulate_limit_fill,
    synthetic_book_from_mid,
)
from polymarket_pro.clients.clob import ClobRestClient
from polymarket_pro.config import Settings
from polymarket_pro.models.market import MarketRecord, QuoteSnapshot
from polymarket_pro.models.orders import OrderSide
from polymarket_pro.storage.database import Database
from polymarket_pro.strategy.base import Strategy, StrategyContext


@dataclass
class BacktestConfig:
    token_id: str
    interval: str = "1d"
    spread: float = 0.04
    taker_fee_rate: float = 0.001
    mode: str = "backtest"


@dataclass
class BacktestResult:
    fills: list[SimulatedFill] = field(default_factory=list)
    final_positions: dict[str, float] = field(default_factory=dict)
    equity_curve: list[tuple[int, float]] = field(default_factory=list)


def _load_or_fetch_history(
    db: Database,
    clob: ClobRestClient,
    token_id: str,
    interval: str,
) -> list[tuple[int, float]]:
    pts = db.load_price_history(token_id)
    if len(pts) < 2:
        hist = clob.get_prices_history(token_id, interval=interval)
        parsed: list[tuple[int, float]] = []
        for row in hist:
            t = int(row.get("t", 0))
            p = float(row.get("p", 0))
            if t and p:
                parsed.append((t, p))
        if parsed:
            db.upsert_price_points(token_id, interval, parsed)
        pts = db.load_price_history(token_id)
    return pts


def run_backtest(
    db: Database,
    strategy: Strategy,
    market: MarketRecord,
    cfg: BacktestConfig,
    settings: Settings | None = None,
) -> BacktestResult:
    settings = settings or Settings()
    db.init_schema()
    clob = ClobRestClient(settings)
    try:
        series = _load_or_fetch_history(db, clob, cfg.token_id, cfg.interval)
    finally:
        clob.close()

    if len(series) < 2:
        return BacktestResult()

    ctx = StrategyContext(db=db, settings=settings)
    # Seed catalog so strategies reading Gamma-like fields work
    db.upsert_market(market)

    res = BacktestResult()
    position = 0.0
    cash = 0.0

    for t, mid in series:
        bid, ask, mid_s = synthetic_book_from_mid(mid, cfg.spread)
        quote = QuoteSnapshot(
            token_id=cfg.token_id,
            best_bid=bid,
            best_ask=ask,
            midpoint=mid_s,
        )
        db.upsert_quote(cfg.token_id, bid, ask, mid_s, None)
        intents = strategy.on_quote(ctx, cfg.token_id, quote)
        for intent in intents:
            fill = simulate_limit_fill(
                intent,
                best_bid=bid,
                best_ask=ask,
                midpoint=mid_s,
                taker_fee_rate=cfg.taker_fee_rate,
            )
            if fill is None:
                continue
            if fill.side == OrderSide.BUY:
                cash -= fill.price * fill.size + fill.fee
                position += fill.size
            else:
                cash += fill.price * fill.size - fill.fee
                position -= fill.size
            res.fills.append(fill)
            tags = market.tags
            db.record_fill(
                cfg.mode,
                fill.token_id,
                fill.side,
                fill.price,
                fill.size,
                fill.fee,
                strategy.name,
                strategy_id=strategy.name,
                cohort_tags=tags,
            )
            db.ledger_apply_fill(
                fill.token_id,
                fill.side,
                fill.price,
                fill.size,
                strategy_tag=strategy.name,
            )
        mark = mid_s
        equity = cash + position * mark
        res.equity_curve.append((t, equity))

    res.final_positions = {cfg.token_id: position}
    return res
