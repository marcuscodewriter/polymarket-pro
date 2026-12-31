from __future__ import annotations

from polymarket_pro.models.market import MarketRecord, parse_clob_token_ids
from polymarket_pro.models.orders import OrderIntent, OrderSide


def test_parse_token_ids_from_json_string() -> None:
    assert parse_clob_token_ids('["111", "222"]') == ("111", "222")


def test_parse_token_ids_from_list() -> None:
    assert parse_clob_token_ids([1, 2]) == ("1", "2")


def test_parse_token_ids_rejects_garbage() -> None:
    assert parse_clob_token_ids("not json") == (None, None)
    assert parse_clob_token_ids(["only-one"]) == (None, None)
    assert parse_clob_token_ids(None) == (None, None)


def test_from_gamma_maps_fields() -> None:
    m = MarketRecord.from_gamma(
        {
            "id": 42,
            "conditionId": "0xabc",
            "question": "BTC up or down?",
            "slug": "btc-updown-5m-1",
            "clobTokenIds": '["Y", "N"]',
            "negRisk": True,
            "tags": [{"slug": "crypto"}, "short-term", {"label": "no slug"}],
            "volume24hr": "1234.5",
            "liquidity": "bad",
        }
    )
    assert m.gamma_market_id == "42"
    assert m.condition_id == "0xabc"
    assert (m.clob_token_yes, m.clob_token_no) == ("Y", "N")
    assert m.neg_risk is True
    assert m.tags == ["crypto", "short-term"]
    assert m.volume_24h == 1234.5
    assert m.liquidity is None
    assert m.tick_size == "0.01"


def test_effective_strategy_id_falls_back_to_name() -> None:
    base = {"token_id": "T", "side": OrderSide.BUY, "price": 0.5, "size": 1.0}
    assert OrderIntent(**base, strategy_name="s", strategy_id="id").effective_strategy_id() == "id"
    assert OrderIntent(**base, strategy_name="s", strategy_id="  ").effective_strategy_id() == "s"
    assert OrderIntent(**base, strategy_name="").effective_strategy_id() == "unknown"
