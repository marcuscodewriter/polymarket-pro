from __future__ import annotations

import pytest

from polymarket_pro.models.market import QuoteSnapshot
from polymarket_pro.models.orders import OrderSide
from polymarket_pro.strategy import btc_5m
from polymarket_pro.strategy.base import StrategyContext
from polymarket_pro.strategy.btc_5m import Btc5mStrategy
from polymarket_pro.strategy.market_filters import (
    binance_symbol_for_short_crypto,
    is_crypto_short_term,
    is_neg_risk,
    is_sports_market,
)
from polymarket_pro.strategy.position_manager import ManagedPosition, PositionManager
from polymarket_pro.strategy.registry import get_strategy
from polymarket_pro.strategy.sum_under_one import SumUnderOneStrategy

from .conftest import make_market


def q(token: str, bid: float | None, ask: float | None, liq: float = 10_000.0) -> QuoteSnapshot:
    return QuoteSnapshot(token_id=token, best_bid=bid, best_ask=ask, liquidity=liq)


class TestFilters:
    def test_short_crypto_detected_from_slug(self) -> None:
        assert is_crypto_short_term(make_market(slug="eth-updown-5m-1700000000", question=""))

    def test_coin_substrings_do_not_match(self) -> None:
        m = make_market(slug=None, question="Whether the resolver goes up in 5 min")
        assert not is_crypto_short_term(m)

    def test_symbol_mapping(self) -> None:
        assert binance_symbol_for_short_crypto(make_market(slug="btc-updown-5m")) == "BTCUSDT"
        assert binance_symbol_for_short_crypto(make_market(slug="sol-updown-15m")) == "SOLUSDT"
        assert binance_symbol_for_short_crypto(make_market(slug="xrp-updown-5m")) == "XRPUSDT"
        assert binance_symbol_for_short_crypto(make_market(slug="eth-updown-5m")) == "ETHUSDT"

    def test_sports_by_tag_and_slug(self) -> None:
        assert is_sports_market(make_market(tags=["NBA"]))
        assert is_sports_market(make_market(slug="nfl-kc-vs-buf"))
        assert not is_sports_market(make_market(slug="fed-rate-cut", question="Fed cut?"))

    def test_neg_risk_by_flag_or_tag(self) -> None:
        assert is_neg_risk(make_market(neg_risk=True))
        assert is_neg_risk(make_market(tags=["NegRisk"]))
        assert not is_neg_risk(make_market())


class TestSumUnderOne:
    def test_buys_both_legs_when_asks_sum_below_threshold(self, ctx: StrategyContext) -> None:
        intents = SumUnderOneStrategy().on_binary_market(
            ctx, make_market(), q("YES", 0.40, 0.45), q("NO", 0.45, 0.50)
        )
        assert [(i.token_id, i.side, i.price) for i in intents] == [
            ("YES", OrderSide.BUY, 0.45),
            ("NO", OrderSide.BUY, 0.50),
        ]
        assert all(i.size == ctx.settings.strategy_arb_leg_size for i in intents)

    def test_no_trade_inside_fee_buffer(self, ctx: StrategyContext) -> None:
        # 0.49 + 0.49 = 0.98 > 1 - 0.025
        intents = SumUnderOneStrategy().on_binary_market(
            ctx, make_market(), q("YES", 0.4, 0.49), q("NO", 0.4, 0.49)
        )
        assert intents == []

    @pytest.mark.parametrize(
        "overrides",
        [{"neg_risk": True}, {"closed": True}, {"active": False}, {"liquidity": 10.0}],
    )
    def test_skips_ineligible_markets(self, ctx: StrategyContext, overrides: dict) -> None:
        intents = SumUnderOneStrategy().on_binary_market(
            ctx, make_market(**overrides), q("YES", 0.3, 0.4), q("NO", 0.3, 0.4)
        )
        assert intents == []


class TestBtc5m:
    @pytest.fixture
    def market(self):
        return make_market(slug="btc-updown-5m-1", question="Bitcoin Up or Down 5m")

    def _momentum(self, monkeypatch: pytest.MonkeyPatch, value: float) -> None:
        monkeypatch.setattr(
            btc_5m.BinancePublicClient,
            "get_recent_momentum",
            classmethod(lambda cls, **_: value),
        )

    def test_buys_yes_on_positive_momentum(self, ctx, market, monkeypatch) -> None:
        self._momentum(monkeypatch, 0.002)  # +0.10 shift at default scale 50
        intents = Btc5mStrategy().on_binary_market(
            ctx, market, q("YES", 0.48, 0.50), q("NO", 0.48, 0.52)
        )
        assert len(intents) == 1
        assert intents[0].token_id == "YES"

    def test_buys_no_on_negative_momentum(self, ctx, market, monkeypatch) -> None:
        self._momentum(monkeypatch, -0.002)
        intents = Btc5mStrategy().on_binary_market(
            ctx, market, q("YES", 0.48, 0.50), q("NO", 0.48, 0.52)
        )
        assert [i.token_id for i in intents] == ["NO"]

    def test_flat_momentum_no_trade(self, ctx, market, monkeypatch) -> None:
        self._momentum(monkeypatch, 0.0)
        intents = Btc5mStrategy().on_binary_market(
            ctx, market, q("YES", 0.48, 0.50), q("NO", 0.48, 0.52)
        )
        assert intents == []

    def test_ignores_non_crypto_market(self, ctx, monkeypatch) -> None:
        def boom(cls, **_):
            raise AssertionError("price feed should not be queried")

        monkeypatch.setattr(btc_5m.BinancePublicClient, "get_recent_momentum", classmethod(boom))
        intents = Btc5mStrategy().on_binary_market(
            ctx, make_market(), q("YES", 0.4, 0.5), q("NO", 0.4, 0.5)
        )
        assert intents == []


class TestPositionManager:
    def test_take_profit_and_stop_loss(self, ctx: StrategyContext) -> None:
        positions = [
            ManagedPosition("TP", size=10, avg_price=0.40, strategy_id="sports_outcomes"),
            ManagedPosition("SL", size=5, avg_price=0.60, strategy_id=""),
            ManagedPosition("HOLD", size=5, avg_price=0.50, strategy_id="x"),
        ]
        quotes = {
            "TP": q("TP", 0.46, 0.47),
            "SL": q("SL", 0.54, 0.56),
            "HOLD": q("HOLD", 0.51, 0.52),
        }
        intents = PositionManager().evaluate_exits(ctx, quotes, positions)
        got = {i.token_id: (i.side, i.price, i.size, i.reason, i.strategy_id) for i in intents}
        assert got == {
            "TP": (OrderSide.SELL, 0.46, 10, "take_profit", "sports_outcomes"),
            "SL": (OrderSide.SELL, 0.54, 5, "stop_loss", "unknown"),
        }

    def test_from_ledger_row(self) -> None:
        row = {"token_id": 1, "size": "2", "avg_price": "0.3", "strategy_tag": None}
        assert ManagedPosition.from_ledger_row(row) == ManagedPosition("1", 2.0, 0.3, "")


def test_registry_rejects_unknown_strategy() -> None:
    assert get_strategy("sum_under_one").name == "sum_under_one"
    with pytest.raises(KeyError, match="Unknown strategy"):
        get_strategy("nope")
