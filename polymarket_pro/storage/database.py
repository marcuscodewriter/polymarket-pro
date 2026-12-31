from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Generator, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from polymarket_pro.models.market import MarketRecord
from polymarket_pro.models.orders import OrderIntent, OrderSide

SCHEMA = """
CREATE TABLE IF NOT EXISTS markets (
    gamma_market_id TEXT PRIMARY KEY,
    condition_id TEXT,
    question TEXT,
    clob_token_yes TEXT,
    clob_token_no TEXT,
    neg_risk INTEGER NOT NULL DEFAULT 0,
    tick_size TEXT,
    enable_order_book INTEGER NOT NULL DEFAULT 1,
    active INTEGER NOT NULL DEFAULT 1,
    closed INTEGER NOT NULL DEFAULT 0,
    tags_json TEXT,
    volume_24h REAL,
    liquidity REAL,
    raw_json TEXT NOT NULL DEFAULT '{}',
    updated_at REAL NOT NULL,
    resolved INTEGER NOT NULL DEFAULT 0,
    resolution_outcome TEXT
);

CREATE TABLE IF NOT EXISTS price_history_meta (
    token_id TEXT PRIMARY KEY,
    interval TEXT NOT NULL,
    last_point_t INTEGER,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS price_history_points (
    token_id TEXT NOT NULL,
    t INTEGER NOT NULL,
    p REAL NOT NULL,
    PRIMARY KEY (token_id, t)
);

CREATE TABLE IF NOT EXISTS ledger_positions (
    token_id TEXT PRIMARY KEY,
    size REAL NOT NULL,
    avg_price REAL NOT NULL,
    updated_at REAL NOT NULL,
    strategy_tag TEXT
);

CREATE TABLE IF NOT EXISTS order_intents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at REAL NOT NULL,
    mode TEXT NOT NULL,
    token_id TEXT NOT NULL,
    side TEXT NOT NULL,
    price REAL NOT NULL,
    size REAL NOT NULL,
    strategy_name TEXT,
    strategy_id TEXT,
    reason TEXT,
    filled INTEGER NOT NULL DEFAULT 0,
    broker_ref TEXT
);

CREATE TABLE IF NOT EXISTS fills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    mode TEXT NOT NULL,
    token_id TEXT NOT NULL,
    side TEXT NOT NULL,
    price REAL NOT NULL,
    size REAL NOT NULL,
    fee_paid REAL NOT NULL DEFAULT 0,
    strategy_name TEXT,
    strategy_id TEXT,
    cohort_tags TEXT
);

CREATE TABLE IF NOT EXISTS pnl_daily (
    day TEXT PRIMARY KEY,
    realized_pnl REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS ingest_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quote_cache (
    token_id TEXT PRIMARY KEY,
    best_bid REAL,
    best_ask REAL,
    midpoint REAL,
    last_trade REAL,
    updated_at REAL NOT NULL
);
"""


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self) -> Generator[sqlite3.Connection, None, None]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            self._migrate_schema(conn)

    @staticmethod
    def _migrate_schema(conn: sqlite3.Connection) -> None:
        for table, column, decl in (
            ("order_intents", "strategy_id", "TEXT"),
            ("fills", "strategy_id", "TEXT"),
        ):
            with suppress(sqlite3.OperationalError):
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

    def get_ingest_cursor(self, key: str) -> str | None:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM ingest_state WHERE key = ?", (key,)).fetchone()
            return str(row[0]) if row else None

    def set_ingest_cursor(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO ingest_state(key, value) VALUES(?,?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def upsert_market(self, m: MarketRecord) -> None:
        now = time.time()
        payload = {
            "gamma_market_id": m.gamma_market_id,
            "condition_id": m.condition_id,
            "question": m.question,
            "clob_token_yes": m.clob_token_yes,
            "clob_token_no": m.clob_token_no,
            "neg_risk": 1 if m.neg_risk else 0,
            "tick_size": m.tick_size,
            "enable_order_book": 1 if m.enable_order_book else 0,
            "active": 1 if m.active else 0,
            "closed": 1 if m.closed else 0,
            "tags_json": json.dumps(m.tags),
            "volume_24h": m.volume_24h,
            "liquidity": m.liquidity,
            "raw_json": json.dumps(m.raw),
            "updated_at": now,
        }
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO markets (
                  gamma_market_id, condition_id, question,
                  clob_token_yes, clob_token_no, neg_risk, tick_size,
                  enable_order_book, active, closed, tags_json,
                  volume_24h, liquidity, raw_json, updated_at
                ) VALUES (
                  :gamma_market_id, :condition_id, :question,
                  :clob_token_yes, :clob_token_no, :neg_risk, :tick_size,
                  :enable_order_book, :active, :closed, :tags_json,
                  :volume_24h, :liquidity, :raw_json, :updated_at
                )
                ON CONFLICT(gamma_market_id) DO UPDATE SET
                  condition_id = excluded.condition_id,
                  question = excluded.question,
                  clob_token_yes = excluded.clob_token_yes,
                  clob_token_no = excluded.clob_token_no,
                  neg_risk = excluded.neg_risk,
                  tick_size = excluded.tick_size,
                  enable_order_book = excluded.enable_order_book,
                  active = excluded.active,
                  closed = excluded.closed,
                  tags_json = excluded.tags_json,
                  volume_24h = excluded.volume_24h,
                  liquidity = excluded.liquidity,
                  raw_json = excluded.raw_json,
                  updated_at = excluded.updated_at
                """,
                payload,
            )

    def mark_resolved(self, condition_id: str, outcome: str | None) -> None:
        now = time.time()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE markets SET resolved = 1, resolution_outcome = ?,
                closed = 1, updated_at = ?
                WHERE condition_id = ?
                """,
                (outcome, now, condition_id),
            )

    def iter_markets(self, active_only: bool = True) -> Iterator[dict[str, Any]]:
        with self.connect() as conn:
            q = "SELECT * FROM markets"
            if active_only:
                q += " WHERE active = 1 AND closed = 0"
            for row in conn.execute(q):
                yield dict(row)

    def get_market_by_token(self, token_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM markets
                WHERE clob_token_yes = ? OR clob_token_no = ?
                LIMIT 1
                """,
                (token_id, token_id),
            ).fetchone()
            return dict(row) if row else None

    def upsert_price_points(
        self, token_id: str, interval: str, points: list[tuple[int, float]]
    ) -> None:
        now = time.time()
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT OR IGNORE INTO price_history_points(token_id, t, p)
                VALUES (?,?,?)
                """,
                [(token_id, t, p) for t, p in points],
            )
            last_t = max((p[0] for p in points), default=None)
            conn.execute(
                """
                INSERT INTO price_history_meta(token_id, interval, last_point_t, updated_at)
                VALUES (?,?,?,?)
                ON CONFLICT(token_id) DO UPDATE SET
                  interval = excluded.interval,
                  last_point_t = COALESCE(excluded.last_point_t, price_history_meta.last_point_t),
                  updated_at = excluded.updated_at
                """,
                (token_id, interval, last_t, now),
            )

    def load_price_history(self, token_id: str) -> list[tuple[int, float]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT t, p FROM price_history_points
                WHERE token_id = ? ORDER BY t ASC
                """,
                (token_id,),
            ).fetchall()
            return [(int(r[0]), float(r[1])) for r in rows]

    def upsert_quote(
        self,
        token_id: str,
        best_bid: float | None,
        best_ask: float | None,
        midpoint: float | None,
        last_trade: float | None,
    ) -> None:
        now = time.time()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO quote_cache(
                    token_id, best_bid, best_ask, midpoint, last_trade, updated_at
                )
                VALUES (?,?,?,?,?,?)
                ON CONFLICT(token_id) DO UPDATE SET
                  best_bid = excluded.best_bid,
                  best_ask = excluded.best_ask,
                  midpoint = excluded.midpoint,
                  last_trade = excluded.last_trade,
                  updated_at = excluded.updated_at
                """,
                (token_id, best_bid, best_ask, midpoint, last_trade, now),
            )

    def get_quote(self, token_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM quote_cache WHERE token_id = ?", (token_id,)
            ).fetchone()
            return dict(row) if row else None

    def record_order_intent(
        self,
        mode: str,
        intent: OrderIntent,
        filled: bool = False,
        broker_ref: str | None = None,
    ) -> int:
        now = time.time()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO order_intents(
                  created_at, mode, token_id, side, price, size,
                  strategy_name, strategy_id, reason, filled, broker_ref
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    now,
                    mode,
                    intent.token_id,
                    intent.side.value,
                    intent.price,
                    intent.size,
                    intent.strategy_name,
                    intent.effective_strategy_id(),
                    intent.reason,
                    1 if filled else 0,
                    broker_ref,
                ),
            )
            assert cur.lastrowid is not None
            return cur.lastrowid

    def record_fill(
        self,
        mode: str,
        token_id: str,
        side: OrderSide,
        price: float,
        size: float,
        fee_paid: float,
        strategy_name: str,
        *,
        strategy_id: str | None = None,
        cohort_tags: list[str] | None = None,
    ) -> None:
        now = time.time()
        sid = strategy_id or strategy_name
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO fills(
                  ts, mode, token_id, side, price, size, fee_paid,
                  strategy_name, strategy_id, cohort_tags
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    now,
                    mode,
                    token_id,
                    side.value,
                    price,
                    size,
                    fee_paid,
                    strategy_name,
                    sid,
                    json.dumps(cohort_tags or []),
                ),
            )

    def ledger_get(self, token_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM ledger_positions WHERE token_id = ?", (token_id,)
            ).fetchone()
            return dict(row) if row else None

    def ledger_list_long_positions(self, *, min_size: float = 1e-9) -> list[dict[str, Any]]:
        """Open long inventory (paper ledger); strategy attribution is in strategy_tag."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM ledger_positions
                WHERE size > ?
                ORDER BY token_id
                """,
                (min_size,),
            ).fetchall()
            return [dict(r) for r in rows]

    def ledger_apply_fill(
        self,
        token_id: str,
        side: OrderSide,
        price: float,
        size: float,
        strategy_tag: str | None = None,
    ) -> None:
        now = time.time()
        pos = self.ledger_get(token_id)
        signed_size = size if side == OrderSide.BUY else -size
        if pos is None:
            new_size = signed_size
            avg = price if signed_size > 0 else 0.0
        else:
            old_size = float(pos["size"])
            old_avg = float(pos["avg_price"])
            new_size = old_size + signed_size
            if old_size >= 0 and new_size >= 0 and old_size + signed_size != 0:
                if side == OrderSide.BUY and old_size >= 0:
                    avg = (
                        (old_avg * old_size + price * size) / (old_size + size)
                        if old_size + size
                        else price
                    )
                elif side == OrderSide.SELL and old_size > 0:
                    avg = old_avg
                else:
                    avg = old_avg
            elif new_size < 0:
                avg = price
            else:
                avg = price if new_size != 0 else 0.0
        with self.connect() as conn:
            if abs(new_size) < 1e-9:
                conn.execute("DELETE FROM ledger_positions WHERE token_id = ?", (token_id,))
            else:
                conn.execute(
                    """
                    INSERT INTO ledger_positions(
                        token_id, size, avg_price, updated_at, strategy_tag
                    )
                    VALUES (?,?,?,?,?)
                    ON CONFLICT(token_id) DO UPDATE SET
                      size = excluded.size,
                      avg_price = excluded.avg_price,
                      updated_at = excluded.updated_at,
                      strategy_tag = COALESCE(excluded.strategy_tag, ledger_positions.strategy_tag)
                    """,
                    (token_id, new_size, avg, now, strategy_tag),
                )

    def add_daily_pnl(self, day: str, delta: float) -> None:
        now = time.time()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO pnl_daily(day, realized_pnl, updated_at)
                VALUES (?,?,?)
                ON CONFLICT(day) DO UPDATE SET
                  realized_pnl = realized_pnl + excluded.realized_pnl,
                  updated_at = excluded.updated_at
                """,
                (day, delta, now),
            )

    def get_today_pnl(self, day: str) -> float:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT realized_pnl FROM pnl_daily WHERE day = ?", (day,)
            ).fetchone()
            return float(row[0]) if row else 0.0

    def iter_fills(self) -> Iterator[dict[str, Any]]:
        with self.connect() as conn:
            for row in conn.execute("SELECT * FROM fills ORDER BY ts ASC"):
                yield dict(row)

    def recent_fills(self, limit: int = 15) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM fills ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def status_summary(self) -> dict[str, Any]:
        """Counts for health checks (ingest + strategy + dry-run)."""
        now = time.time()
        with self.connect() as conn:
            markets_n = int(conn.execute("SELECT COUNT(*) FROM markets").fetchone()[0])
            quotes_n = int(conn.execute("SELECT COUNT(*) FROM quote_cache").fetchone()[0])
            quotes_15m = int(
                conn.execute(
                    "SELECT COUNT(*) FROM quote_cache WHERE updated_at > ?",
                    (now - 900,),
                ).fetchone()[0]
            )
            row = conn.execute("SELECT MAX(updated_at) FROM quote_cache").fetchone()
            last_quote_ts = float(row[0]) if row and row[0] is not None else None
            intents_total = int(conn.execute("SELECT COUNT(*) FROM order_intents").fetchone()[0])
            intents_filled = int(
                conn.execute("SELECT COUNT(*) FROM order_intents WHERE filled = 1").fetchone()[0]
            )
            fills_n = int(conn.execute("SELECT COUNT(*) FROM fills").fetchone()[0])
            ledger_n = int(conn.execute("SELECT COUNT(*) FROM ledger_positions").fetchone()[0])
        return {
            "markets_n": markets_n,
            "quotes_n": quotes_n,
            "quotes_updated_last_15m": quotes_15m,
            "last_quote_age_s": (now - last_quote_ts) if last_quote_ts else None,
            "order_intents_total": intents_total,
            "order_intents_filled": intents_filled,
            "order_intents_not_filled": intents_total - intents_filled,
            "fills_n": fills_n,
            "ledger_positions_n": ledger_n,
        }
