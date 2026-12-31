from __future__ import annotations

from pathlib import Path

import pytest

from polymarket_pro.config import Settings
from polymarket_pro.models.market import MarketRecord
from polymarket_pro.storage.database import Database
from polymarket_pro.strategy.base import StrategyContext


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "test.db")
    database.init_schema()
    return database


@pytest.fixture
def ctx(db: Database, settings: Settings) -> StrategyContext:
    return StrategyContext(db=db, settings=settings)


def make_market(**overrides: object) -> MarketRecord:
    fields: dict[str, object] = {
        "gamma_market_id": "1",
        "condition_id": "0xcond",
        "question": "Will it happen?",
        "slug": "will-it-happen",
        "clob_token_yes": "YES",
        "clob_token_no": "NO",
        "liquidity": 10_000.0,
        "volume_24h": 50_000.0,
    }
    fields.update(overrides)
    return MarketRecord(**fields)  # type: ignore[arg-type]
