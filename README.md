# polymarket-pro

[![CI](https://github.com/marcuscodewriter/polymarket-pro/actions/workflows/ci.yml/badge.svg)](https://github.com/marcuscodewriter/polymarket-pro/actions/workflows/ci.yml)

Monitoring, strategy plugins, backtesting, dry-run paper trading, and optional live trading on Polymarket.

The same `Strategy` interface drives live trading, the dry-run broker, and the backtester, so a strategy that's been paper-traded runs unchanged with real orders. Every order goes through `RiskEngine` first (kill switch, per-order notional cap, total exposure cap, daily realized-loss stop).

- **Ingest:** Gamma REST polling + CLOB market WebSocket, persisted to SQLite
- **Strategies:** plugins in `polymarket_pro/strategy/`, picked by name from the registry
- **Execution:** `DryRunBroker` fills only when a limit crosses the live book; `LiveBroker` signs via `py-clob-client`; the backtester builds a synthetic book from stored price history
- **Exits:** `PositionManager` emits take-profit / stop-loss sells against the paper or live ledger

**Warning:** Live automated trading may violate Polymarket Terms of Service or local law. Use at your own risk. Live mode requires `ALLOW_LIVE_TRADING=1` plus wallet configuration.

## Install

```bash
cd polymarket-pro
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Commands

```bash
# Optional: load markets into SQLite so the WebSocket subscribes to token IDs (otherwise only global features apply until the first Gamma poll)
polymarket-pro seed-markets --sqlite data.db --limit 50

# Ingest & stream (Gamma poll + CLOB market WebSocket)
polymarket-pro run-ingest --sqlite data.db

# Dry-run strategy loop (paper fills, no private key)
# Strategies: multi_edge (default bundle), btc_5m, sports_outcomes, sum_under_one, spread_liquidity, threshold
polymarket-pro run-strategy --sqlite data.db --mode dry-run --strategy multi_edge

# Health / performance snapshot (run while ingest + strategy are up, or after)
polymarket-pro status --sqlite data.db
polymarket-pro positions --sqlite data.db
polymarket-pro analytics --sqlite data.db --min-trades 1

# Backtest using stored price history (fetch missing via CLOB)
polymarket-pro backtest --sqlite data.db --token TOKEN_ID --strategy spread_liquidity

# Cohort analytics from ledger
polymarket-pro analytics --sqlite data.db

# Live trading (requires PRIVATE_KEY, FUNDER, SIGNATURE_TYPE, ALLOW_LIVE_TRADING=1)
ALLOW_LIVE_TRADING=1 polymarket-pro run-strategy --sqlite data.db --mode live
```

### Strategy bundle (`multi_edge`)

| Strategy | What it does |
|----------|----------------|
| **`sum_under_one`** | For standard binary markets (not `negRisk`), if `best_ask_YES + best_ask_NO ≤ 1 − STRATEGY_ARB_FEE_BUFFER`, places two **marketable** buys (paper or live). True locked arb is rare; fees and book drift matter. |
| **`btc_5m`** | Detects short **crypto Up/Down** markets (e.g. `eth-updown-5m-*`, `btc-updown-5m-*`, 15m variants) via slug/question, pulls **Binance** spot momentum, compares a crude fair-YES to Polymarket mid; buys YES or NO when edge exceeds `STRATEGY_BTC5M_MIN_EDGE`. |
| **`sports_outcomes`** | Sports detection + liquidity/volume/spread/mid band + **order-book imbalance** (bid size / ask size > 3) before lifting the ask. |

Run a single slice: `--strategy btc_5m` / `sports_outcomes` / `sum_under_one`.

Tuning (environment variables, see `Settings`):

- `STRATEGY_ARB_FEE_BUFFER`, `STRATEGY_ARB_LEG_SIZE`, `STRATEGY_ARB_MIN_LIQUIDITY`
- `STRATEGY_BTC5M_LEG_SIZE`, `STRATEGY_BTC5M_MIN_EDGE`, `STRATEGY_BTC5M_MOMENTUM_SCALE`, `STRATEGY_BTC5M_MIN_LIQUIDITY`, `STRATEGY_BTC5M_KLINE_LOOKBACK`
- `STRATEGY_SPORTS_MIN_LIQUIDITY`, `STRATEGY_SPORTS_MIN_VOLUME`, `STRATEGY_SPORTS_MAX_SPREAD`, `STRATEGY_SPORTS_MID_MIN`, `STRATEGY_SPORTS_MID_MAX`, `STRATEGY_SPORTS_LEG_SIZE`

**Three-terminal dry-run check:** (1) `run-ingest --sqlite data.db` (2) `run-strategy --sqlite data.db --mode dry-run --strategy multi_edge` (3) `positions` / `analytics` / `status` on the same DB.

---

### Dry-run behavior

Strategies usually place **limit** prices near the **mid**. The dry-run broker only **fills** when that limit would **cross** the book as a taker (`BUY` price ≥ best ask, `SELL` ≤ best bid). So most ticks log nothing at INFO, and **`order_not_filled` / `non_marketable` is normal** when the market is too wide or your limit is inside the spread. Use **`polymarket-pro status`** to see filled intents, recorded fills, and open positions. Use **`polymarket-pro -v run-strategy ...`** to see routine `non_marketable` lines at DEBUG. To force a test fill: **`paper-fill`** with `--price` at or above the current ask (e.g. `0.99`).

Gamma **`ingest.new_market_gamma_not_ready` (404)** on new listings is common for a short time until `/markets/{id}` is available; the next poll or retry often succeeds.

---

Key environment variables (see `polymarket_pro.config.Settings`):

| Variable | Purpose |
|----------|---------|
| `PRIVATE_KEY` | Wallet key for signing (live) |
| `FUNDER` | Proxy wallet holding USDC (Polymarket accounts) |
| `SIGNATURE_TYPE` | `0` EOA, `1` Magic proxy, `2` browser wallet / Safe |
| `ALLOW_LIVE_TRADING` | Must be `1` to enable live orders |
| `KILL_SWITCH` | Set to `1` to block all execution |
| `MAX_POSITION_USD` | Per-order notional cap (default 500) |
| `MAX_DAILY_LOSS_USD` | Daily realized PnL stop (default 200) |

## Development

```bash
pip install -e '.[dev]'
ruff check . && ruff format --check .
mypy
pytest
```

Tests run fully offline: the CLOB client and Binance feed are stubbed, and each test gets its own SQLite file.
