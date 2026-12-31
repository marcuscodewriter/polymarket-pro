from __future__ import annotations

import asyncio
import time

import httpx
import structlog

from polymarket_pro.clients.clob import ClobRestClient
from polymarket_pro.clients.gamma import GammaClient
from polymarket_pro.config import Settings
from polymarket_pro.execution.dry_run import DryRunBroker
from polymarket_pro.execution.live import LiveBroker
from polymarket_pro.models.market import MarketRecord, QuoteSnapshot
from polymarket_pro.models.orders import OrderIntent
from polymarket_pro.portfolio.ledger import PortfolioLedger
from polymarket_pro.risk.limits import RiskEngine
from polymarket_pro.storage.database import Database
from polymarket_pro.strategy.base import Strategy, StrategyContext
from polymarket_pro.strategy.position_manager import ManagedPosition, PositionManager

log = structlog.get_logger()


class StrategyRunnerService:
    def __init__(
        self,
        db: Database,
        strategy: Strategy,
        *,
        settings: Settings | None = None,
        mode: str = "dry-run",
        poll_interval_s: float = 15.0,
        reconcile_user: str | None = None,
    ) -> None:
        self.db = db
        self.strategy = strategy
        self.settings = settings or Settings()
        self.mode = mode
        self.poll_interval_s = poll_interval_s
        self.reconcile_user = reconcile_user
        self._gamma = GammaClient(self.settings)
        self._clob = ClobRestClient(self.settings)
        self._ledger = PortfolioLedger(db, self.settings)
        self._risk = RiskEngine(self.settings, self._ledger)
        self._broker: LiveBroker | DryRunBroker
        if mode == "live":
            self._broker = LiveBroker(db, self.settings)
        else:
            self._broker = DryRunBroker(db, self.settings, mode=mode)
        self._position_manager = PositionManager()

    def close(self) -> None:
        self._gamma.close()
        self._clob.close()
        if isinstance(self._broker, DryRunBroker):
            self._broker.close()

    async def run(self) -> None:
        self.db.init_schema()
        while True:
            try:
                self._tick()
            except Exception:
                log.exception("strategy_runner.tick_failed")
            await asyncio.sleep(self.poll_interval_s)

    def _tick(self) -> None:
        ctx = StrategyContext(db=self.db, settings=self.settings)
        markets = self._gamma.list_markets(limit=100, offset=0)
        for m in markets:
            rec = MarketRecord.from_gamma(m)
            self.db.upsert_market(rec)
            for intent in self.strategy.on_catalog_market(ctx, rec):
                self._try_execute(intent)

            tid_yes, tid_no = rec.clob_token_yes, rec.clob_token_no
            q_yes = None
            q_no = None

            liq = rec.liquidity
            vol = rec.volume_24h

            if tid_yes:
                try:
                    book_y = self._clob.get_book(tid_yes)
                    bby, bay = self._clob.best_bid_ask_from_book(book_y)
                    mid_y = self._clob.get_midpoint(tid_yes)
                    bsz_y, asz_y = ClobRestClient.best_bid_ask_sizes(book_y)
                except (httpx.HTTPError, ValueError):
                    bby, bay, mid_y = None, None, None
                    bsz_y, asz_y = None, None
                if bby is not None or bay is not None or mid_y is not None:
                    self.db.upsert_quote(tid_yes, bby, bay, mid_y, None)
                    q_yes = QuoteSnapshot(
                        token_id=tid_yes,
                        best_bid=bby,
                        best_ask=bay,
                        midpoint=mid_y,
                        liquidity=liq,
                        volume_24h=vol,
                        best_bid_size=bsz_y,
                        best_ask_size=asz_y,
                    )

            if tid_no:
                try:
                    book_n = self._clob.get_book(tid_no)
                    bbn, ban = self._clob.best_bid_ask_from_book(book_n)
                    mid_n = self._clob.get_midpoint(tid_no)
                    bsz_n, asz_n = ClobRestClient.best_bid_ask_sizes(book_n)
                except (httpx.HTTPError, ValueError):
                    bbn, ban, mid_n = None, None, None
                    bsz_n, asz_n = None, None
                if bbn is not None or ban is not None or mid_n is not None:
                    self.db.upsert_quote(tid_no, bbn, ban, mid_n, None)
                    q_no = QuoteSnapshot(
                        token_id=tid_no,
                        best_bid=bbn,
                        best_ask=ban,
                        midpoint=mid_n,
                        liquidity=liq,
                        volume_24h=vol,
                        best_bid_size=bsz_n,
                        best_ask_size=asz_n,
                    )

            if tid_yes and q_yes is not None:
                for intent in self.strategy.on_quote(ctx, tid_yes, q_yes):
                    self._try_execute(intent)

            if q_yes is not None and q_no is not None:
                for intent in self.strategy.on_binary_market(ctx, rec, q_yes, q_no):
                    self._try_execute(intent)

        if self.reconcile_user and self.mode == "live":
            rep = self._ledger.reconcile_with_data_api(self.reconcile_user)
            if not rep.ok:
                log.warning("reconciliation_failed", details=rep.details)

        self._run_position_exits(ctx)

    def _run_position_exits(self, ctx: StrategyContext) -> None:
        rows = self.db.ledger_list_long_positions()
        if not rows:
            return
        positions = [ManagedPosition.from_ledger_row(r) for r in rows]
        quotes: dict[str, QuoteSnapshot] = {}
        for pos in positions:
            try:
                try:
                    book = self._clob.get_book(pos.token_id)
                    bby, bay = self._clob.best_bid_ask_from_book(book)
                    mid = self._clob.get_midpoint(pos.token_id)
                    bsz, asz = ClobRestClient.best_bid_ask_sizes(book)
                except (httpx.HTTPError, ValueError):
                    log.debug("position_exit_no_book", token=pos.token_id[:24])
                    continue
                if bby is None:
                    continue
                quotes[pos.token_id] = QuoteSnapshot(
                    token_id=pos.token_id,
                    best_bid=bby,
                    best_ask=bay,
                    midpoint=mid,
                    best_bid_size=bsz,
                    best_ask_size=asz,
                )
            finally:
                # Cap exit-loop CLOB traffic (~10 get_book/midpoint bursts per second max)
                time.sleep(0.1)

        for intent in self._position_manager.evaluate_exits(ctx, quotes, positions):
            self._try_execute(intent)

    def _try_execute(self, intent: OrderIntent) -> None:
        decision = self._risk.check_order(intent, mode=self.mode)
        if not decision.allow:
            log.info("risk_blocked", reason=decision.reason, token=intent.token_id)
            return
        res = self._broker.place_limit(intent)
        if res.ok:
            log.info("order_ok", mode=self.mode, order_id=res.order_id)
        elif res.error == "non_marketable":
            log.debug(
                "order_not_filled",
                error=res.error,
                mode=self.mode,
                token=intent.token_id[:24],
            )
        else:
            log.info("order_not_filled", error=res.error, mode=self.mode)
