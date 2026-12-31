from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from polymarket_pro.clients.data_api import DataApiClient
from polymarket_pro.config import Settings
from polymarket_pro.storage.database import Database


@dataclass
class PositionView:
    token_id: str
    size: float
    avg_price: float
    mark_price: float | None
    unrealized_pnl: float | None


@dataclass
class ReconciliationReport:
    ok: bool
    details: list[dict[str, Any]]


class PortfolioLedger:
    def __init__(self, db: Database, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or Settings()

    def positions_with_marks(self) -> list[PositionView]:
        out: list[PositionView] = []
        with self.db.connect() as conn:
            rows = conn.execute("SELECT * FROM ledger_positions").fetchall()
        for row in rows:
            rowd = dict(row)
            tid = str(rowd["token_id"])
            size = float(rowd["size"])
            avg = float(rowd["avg_price"])
            q = self.db.get_quote(tid) or {}
            mark = q.get("midpoint") or q.get("last_trade")
            if mark is None:
                mark_f: float | None = None
            else:
                mark_f = float(mark)
            upl = None
            if mark_f is not None:
                upl = (mark_f - avg) * size
            out.append(
                PositionView(
                    token_id=tid,
                    size=size,
                    avg_price=avg,
                    mark_price=mark_f,
                    unrealized_pnl=upl,
                )
            )
        return out

    def notional_exposure_usd(self) -> float:
        total = 0.0
        for p in self.positions_with_marks():
            px = p.mark_price if p.mark_price is not None else p.avg_price
            total += abs(p.size * px)
        return total

    def reconcile_with_data_api(self, user_address: str) -> ReconciliationReport:
        api = DataApiClient(self.settings)
        try:
            remote = api.get_positions(user_address, limit=500)
        finally:
            api.close()

        remote_by_asset: dict[str, dict[str, Any]] = {}
        for pos in remote:
            aid = str(pos.get("asset", ""))
            if aid:
                remote_by_asset[aid] = pos

        details: list[dict[str, Any]] = []
        ok = True
        with self.db.connect() as conn:
            local_rows = conn.execute("SELECT * FROM ledger_positions").fetchall()
        local_map = {str(dict(r)["token_id"]): dict(r) for r in local_rows}

        for tid, lrow in local_map.items():
            r = remote_by_asset.get(tid)
            lsize = float(lrow["size"])
            if r is None:
                if abs(lsize) > 1e-6:
                    ok = False
                    details.append(
                        {"token_id": tid, "issue": "missing_remote", "local_size": lsize}
                    )
                continue
            rsize = float(r.get("size", 0))
            if abs(rsize - lsize) > max(0.02, 0.01 * abs(rsize)):
                ok = False
                details.append(
                    {
                        "token_id": tid,
                        "issue": "size_mismatch",
                        "local_size": lsize,
                        "remote_size": rsize,
                    }
                )

        for tid, r in remote_by_asset.items():
            if tid not in local_map and float(r.get("size", 0)) > 1e-6:
                ok = False
                details.append(
                    {
                        "token_id": tid,
                        "issue": "missing_local",
                        "remote_size": float(r.get("size", 0)),
                    }
                )

        return ReconciliationReport(ok=ok, details=details)
