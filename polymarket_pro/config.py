from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gamma_base_url: str = "https://gamma-api.polymarket.com"
    clob_host: str = "https://clob.polymarket.com"
    data_api_base_url: str = "https://data-api.polymarket.com"
    clob_ws_market: str = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
    clob_ws_user: str = "wss://ws-subscriptions-clob.polymarket.com/ws/user"
    http_timeout_s: float = 30.0

    sqlite_path: str = "polymarket.db"

    private_key: str | None = None
    signature_type: int = 0
    funder: str | None = None
    chain_id: int = 137

    allow_live_trading: bool = False
    kill_switch: bool = False

    max_position_usd: float = 500.0
    max_daily_loss_usd: float = 200.0

    strategy_arb_fee_buffer: float = 0.025
    strategy_arb_leg_size: float = 10.0
    strategy_arb_min_liquidity: float = 500.0

    strategy_btc5m_leg_size: float = 15.0
    strategy_btc5m_min_edge: float = 0.05
    strategy_btc5m_momentum_scale: float = 50.0
    strategy_btc5m_min_liquidity: float = 1000.0
    strategy_btc5m_kline_lookback: int = 5

    strategy_sports_leg_size: float = 10.0
    strategy_sports_min_liquidity: float = 5000.0
    strategy_sports_min_volume: float = 10000.0
    strategy_sports_max_spread: float = 0.04
    strategy_sports_mid_min: float = 0.30
    strategy_sports_mid_max: float = 0.70

    # Position management / exits (paper & live): TP/SL vs avg entry; bid = taker sell
    strategy_take_profit_cents: float = 0.05
    strategy_stop_loss_cents: float = 0.05
    strategy_time_in_force_hours: int = 12  # reserved for future time-based exits


def require_live_allowed(settings: Settings) -> None:
    if not settings.allow_live_trading:
        msg = "Set ALLOW_LIVE_TRADING=1 to enable live execution."
        raise RuntimeError(msg)
    if settings.kill_switch:
        msg = "KILL_SWITCH is enabled; refusing live execution."
        raise RuntimeError(msg)
