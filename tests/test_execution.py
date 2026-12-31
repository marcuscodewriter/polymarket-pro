from __future__ import annotations

import time
from typing import Any

import pytest

from polymarket_pro.analytics.cohorts import cohort_report, realized_pnl_from_fill_series
from polymarket_pro.backtest.fills import simulate_limit_fill, synthetic_book_from_mid
from polymarket_pro.config import Settings
from polymarket_pro.execution.dry_run import DryRunBroker
from polymarket_pro.models.orders import OrderIntent, OrderSide
from polymarket_pro.portfolio.ledger import PortfolioLedger
from polymarket_pro.risk.limits import RiskEngine
from polymarket_pro.storage.database import Database

from .conftest import make_market


def intent(side: OrderSide, price: float, size: float = 10.0, token: str = "YES") -> OrderIntent:
    return OrderIntent(token, side, price, size, strategy_name="test", strategy_id="sid")


def today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


class TestSimulatedFills:
    def test_buy_crossing_fills_at_ask_with_fee(self) -> None:
        fill = simulate_limit_fill(
            intent(OrderSide.BUY, 0.55),
            best_bid=0.48,
            best_ask=0.52,
            midpoint=0.50,
            taker_fee_rate=0.01,
        )
        assert fill is not None
        assert fill.price == 0.52
        assert fill.fee == pytest.approx(0.052)

    def test_passive_buy_below_mid_does_not_fill(self) -> None:
        fill = simulate_limit_fill(
            intent(OrderSide.BUY, 0.45), best_bid=0.48, best_ask=0.52, midpoint=0.50
        )
        assert fill is None

    def test_sell_fills_at_bid(self) -> None:
        fill = simulate_limit_fill(
            intent(OrderSide.SELL, 0.45), best_bid=0.48, best_ask=0.52, midpoint=0.50
        )
        assert fill is not None and fill.price == 0.48

    def test_synthetic_book_is_clamped(self) -> None:
        assert synthetic_book_from_mid(0.5, 0.04) == pytest.approx((0.48, 0.52, 0.5))
        bid, ask, _ = synthetic_book_from_mid(0.999, 0.1)
        assert bid == pytest.approx(0.949) and ask == 0.999
        assert synthetic_book_from_mid(0.0, 0.1)[0] == 0.001


class TestLedger:
    def test_average_price_and_close_out(self, db: Database) -> None:
        db.ledger_apply_fill("T", OrderSide.BUY, 0.40, 10)
        db.ledger_apply_fill("T", OrderSide.BUY, 0.60, 10)
        pos = db.ledger_get("T")
        assert pos is not None
        assert pos["size"] == 20 and pos["avg_price"] == pytest.approx(0.50)

        db.ledger_apply_fill("T", OrderSide.SELL, 0.70, 5)
        pos = db.ledger_get("T")
        assert pos is not None
        assert pos["size"] == 15 and pos["avg_price"] == pytest.approx(0.50)

        db.ledger_apply_fill("T", OrderSide.SELL, 0.70, 15)
        assert db.ledger_get("T") is None

    def test_exposure_uses_mark_then_falls_back_to_cost(self, db: Database) -> None:
        db.ledger_apply_fill("A", OrderSide.BUY, 0.40, 100)
        db.ledger_apply_fill("B", OrderSide.BUY, 0.20, 50)
        db.upsert_quote("A", 0.49, 0.51, 0.50, None)
        assert PortfolioLedger(db).notional_exposure_usd() == pytest.approx(50 + 10)


class TestRiskEngine:
    def engine(self, db: Database, **settings: Any) -> RiskEngine:
        s = Settings(_env_file=None, **settings)
        return RiskEngine(s, PortfolioLedger(db, s))

    def test_kill_switch_blocks_everything(self, db: Database) -> None:
        d = self.engine(db, kill_switch=True).check_order(
            intent(OrderSide.SELL, 0.5), mode="dry-run"
        )
        assert (d.allow, d.reason) == (False, "kill_switch")

    def test_live_requires_opt_in(self, db: Database) -> None:
        d = self.engine(db).check_order(intent(OrderSide.BUY, 0.5), mode="live")
        assert not d.allow and "ALLOW_LIVE_TRADING" in d.reason

    def test_per_order_notional_cap(self, db: Database) -> None:
        d = self.engine(db, max_position_usd=4).check_order(
            intent(OrderSide.BUY, 0.5, size=10), mode="dry-run"
        )
        assert (d.allow, d.reason) == (False, "order_notional>4.0")

    def test_total_exposure_blocks_buys_not_sells(self, db: Database) -> None:
        db.ledger_apply_fill("YES", OrderSide.BUY, 0.5, 190)  # $95 held
        engine = self.engine(db, max_position_usd=50)
        buy = engine.check_order(intent(OrderSide.BUY, 0.5, size=20), mode="dry-run")
        sell = engine.check_order(intent(OrderSide.SELL, 0.5, size=20), mode="dry-run")
        assert (buy.allow, buy.reason) == (False, "total_exposure_cap")
        assert sell.allow

    def test_daily_loss_limit_blocks_new_buys(self, db: Database) -> None:
        db.add_daily_pnl(today(), -250)
        engine = self.engine(db, max_daily_loss_usd=200)
        assert engine.check_order(intent(OrderSide.BUY, 0.5), mode="dry-run").reason == (
            "daily_loss_limit"
        )
        assert engine.check_order(intent(OrderSide.SELL, 0.5), mode="dry-run").allow


class FakeClob:
    def __init__(self, book: dict[str, Any]) -> None:
        self.book = book

    def get_book(self, token_id: str) -> dict[str, Any]:
        return self.book

    def close(self) -> None:
        pass


@pytest.fixture
def broker(db: Database, settings: Settings) -> DryRunBroker:
    b = DryRunBroker(db, settings)
    b._clob.close()
    b._clob = FakeClob(  # type: ignore[assignment]
        {"bids": [{"price": "0.48"}, {"price": "0.47"}], "asks": [{"price": "0.52"}]}
    )
    return b


class TestDryRunBroker:
    def test_non_marketable_is_recorded_unfilled(self, broker: DryRunBroker, db: Database) -> None:
        res = broker.place_limit(intent(OrderSide.BUY, 0.50))
        assert not res.ok and res.error == "non_marketable"
        assert list(db.iter_fills()) == []

    def test_empty_book(self, broker: DryRunBroker) -> None:
        broker._clob = FakeClob({"bids": [], "asks": []})  # type: ignore[assignment]
        assert broker.place_limit(intent(OrderSide.BUY, 0.99)).error == "no_book"

    def test_buying_does_not_count_as_a_loss(self, broker: DryRunBroker, db: Database) -> None:
        res = broker.place_limit(intent(OrderSide.BUY, 0.99, size=100))
        assert res.ok and res.raw == {"filled_price": 0.52}
        # Only the 0.1% taker fee is realized; the $52 spend is inventory, not PnL.
        assert db.get_today_pnl(today()) == pytest.approx(-0.052)
        pos = db.ledger_get("YES")
        assert pos is not None and pos["size"] == 100

    def test_round_trip_realizes_spread_and_fees(self, broker: DryRunBroker, db: Database) -> None:
        broker.place_limit(intent(OrderSide.BUY, 0.99, size=100))
        broker.place_limit(intent(OrderSide.SELL, 0.01, size=100))
        expected = (0.48 - 0.52) * 100 - 0.052 - 0.048
        assert db.get_today_pnl(today()) == pytest.approx(expected)
        assert db.ledger_get("YES") is None


class TestAnalytics:
    def test_fifo_pnl(self) -> None:
        series = [
            {"ts": 1, "side": "BUY", "price": 0.4, "size": 10, "fee_paid": 0},
            {"ts": 2, "side": "BUY", "price": 0.6, "size": 10, "fee_paid": 0},
            {"ts": 3, "side": "SELL", "price": 0.7, "size": 20, "fee_paid": 0.1},
        ]
        assert realized_pnl_from_fill_series(series) == pytest.approx(0.2 * 20 - 0.1)

    def test_cohort_report_groups_by_first_tag(self, db: Database) -> None:
        db.upsert_market(make_market(tags=["nba", "sports"]))
        for side, px in ((OrderSide.BUY, 0.4), (OrderSide.SELL, 0.5)):
            db.record_fill("dry-run", "YES", side, px, 10, 0.0, "s", strategy_id="s")
        (row,) = cohort_report(db, min_trades=1)
        assert row.key == "nba"
        assert row.trades == 1 and row.wins == 1
        assert row.gross_pnl == pytest.approx(1.0)
