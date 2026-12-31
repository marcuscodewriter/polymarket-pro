from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys

import structlog

from polymarket_pro.analytics.cohorts import print_cohort_report
from polymarket_pro.analytics.strategy_performance import print_strategy_performance
from polymarket_pro.backtest.engine import BacktestConfig, run_backtest
from polymarket_pro.clients.gamma import GammaClient
from polymarket_pro.config import Settings
from polymarket_pro.execution.dry_run import DryRunBroker
from polymarket_pro.models.market import MarketRecord
from polymarket_pro.ops.status_cmd import print_system_status
from polymarket_pro.portfolio.ledger import PortfolioLedger
from polymarket_pro.services.ingest import IngestService
from polymarket_pro.services.strategy_runner import StrategyRunnerService
from polymarket_pro.storage.database import Database
from polymarket_pro.strategy.registry import get_strategy


def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.dev.ConsoleRenderer(colors=verbose),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=False,
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="polymarket-pro")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ing = sub.add_parser("run-ingest", help="Gamma poll + CLOB market WebSocket ingest")
    p_ing.add_argument("--sqlite", default="polymarket.db")

    p_run = sub.add_parser("run-strategy", help="Periodic strategy evaluation (dry-run or live)")
    p_run.add_argument("--sqlite", default="polymarket.db")
    p_run.add_argument("--mode", choices=("dry-run", "live"), default="dry-run")
    p_run.add_argument(
        "--strategy",
        default="multi_edge",
        help="multi_edge | btc_5m | sports_outcomes | sum_under_one | spread_liquidity | threshold",
    )
    p_run.add_argument("--interval", type=float, default=15.0)
    p_run.add_argument(
        "--reconcile-user",
        default=None,
        help="Proxy wallet for Data API reconciliation in live mode",
    )

    p_bt = sub.add_parser("backtest", help="Backtest strategy on one token")
    p_bt.add_argument("--sqlite", default="polymarket.db")
    p_bt.add_argument("--token", required=True, help="CLOB token id (YES outcome)")
    p_bt.add_argument("--strategy", default="threshold")
    p_bt.add_argument("--interval", default="1d")
    p_bt.add_argument("--spread", type=float, default=0.04)

    p_an = sub.add_parser("analytics", help="Cohort win-rate report from fills")
    p_an.add_argument("--sqlite", default="polymarket.db")
    p_an.add_argument("--min-trades", type=int, default=5)

    p_sp = sub.add_parser(
        "strategy-performance",
        help="Dry-run PnL breakdown by strategy_id (from fills)",
    )
    p_sp.add_argument("--sqlite", default="polymarket.db")

    p_pos = sub.add_parser("positions", help="Show paper ledger positions with marks")
    p_pos.add_argument("--sqlite", default="polymarket.db")

    p_seed = sub.add_parser("seed-markets", help="Fetch top markets from Gamma into SQLite")
    p_seed.add_argument("--sqlite", default="polymarket.db")
    p_seed.add_argument("--limit", type=int, default=50)

    p_paper = sub.add_parser(
        "paper-fill", help="Force one dry-run limit buy using current book (testing)"
    )
    p_paper.add_argument("--sqlite", default="polymarket.db")
    p_paper.add_argument("--token", required=True)
    p_paper.add_argument("--price", type=float, required=True)
    p_paper.add_argument("--size", type=float, required=True)

    p_stat = sub.add_parser(
        "status",
        help="Summarize DB health: markets, quotes, intents, fills, positions",
    )
    p_stat.add_argument("--sqlite", default="polymarket.db")

    args = parser.parse_args()
    _configure_logging(args.verbose)

    settings = Settings(
        sqlite_path=args.sqlite,
        allow_live_trading=os.environ.get("ALLOW_LIVE_TRADING", "").lower() in ("1", "true", "yes"),
        kill_switch=os.environ.get("KILL_SWITCH", "").lower() in ("1", "true", "yes"),
    )

    if args.cmd == "run-ingest":
        db = Database(args.sqlite)
        svc = IngestService(db, settings)
        try:
            asyncio.run(svc.run())
        finally:
            svc.close()

    elif args.cmd == "run-strategy":
        db = Database(args.sqlite)
        strat = get_strategy(args.strategy)
        runner = StrategyRunnerService(
            db,
            strat,
            settings=settings,
            mode=args.mode,
            poll_interval_s=args.interval,
            reconcile_user=args.reconcile_user,
        )
        try:
            asyncio.run(runner.run())
        finally:
            runner.close()

    elif args.cmd == "backtest":
        db = Database(args.sqlite)
        strat = get_strategy(args.strategy)
        gamma = GammaClient(settings)
        try:
            markets = gamma.list_markets(limit=100, offset=0)
        finally:
            gamma.close()
        market_row = None
        for m in markets:
            rec = MarketRecord.from_gamma(m)
            if rec.clob_token_yes == args.token or rec.clob_token_no == args.token:
                market_row = rec
                break
        if market_row is None:
            market_row = MarketRecord(
                gamma_market_id="unknown",
                condition_id=None,
                question="unknown",
                slug=None,
                clob_token_yes=args.token,
                clob_token_no=None,
            )
        cfg = BacktestConfig(
            token_id=args.token,
            interval=args.interval,
            spread=args.spread,
        )
        result = run_backtest(db, strat, market_row, cfg, settings)
        print("fills:", len(result.fills), "curve_len:", len(result.equity_curve))

    elif args.cmd == "analytics":
        db = Database(args.sqlite)
        print_cohort_report(db, min_trades=args.min_trades)

    elif args.cmd == "strategy-performance":
        db = Database(args.sqlite)
        db.init_schema()
        print_strategy_performance(db)

    elif args.cmd == "positions":
        db = Database(args.sqlite)
        led = PortfolioLedger(db, settings)
        for p in led.positions_with_marks():
            print(p)

    elif args.cmd == "seed-markets":
        db = Database(args.sqlite)
        db.init_schema()
        gamma = GammaClient(settings)
        try:
            for m in gamma.list_markets(limit=args.limit, offset=0):
                db.upsert_market(MarketRecord.from_gamma(m))
        finally:
            gamma.close()

    elif args.cmd == "status":
        db = Database(args.sqlite)
        print_system_status(db)

    elif args.cmd == "paper-fill":
        from polymarket_pro.models.orders import OrderIntent, OrderSide

        db = Database(args.sqlite)
        db.init_schema()
        br = DryRunBroker(db, settings, mode="dry-run")
        try:
            intent = OrderIntent(
                token_id=args.token,
                side=OrderSide.BUY,
                price=args.price,
                size=args.size,
                strategy_name="manual",
                strategy_id="manual",
                reason="cli_paper_fill",
            )
            print(br.place_limit(intent))
        finally:
            br.close()


if __name__ == "__main__":
    main()
