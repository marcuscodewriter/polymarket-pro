from __future__ import annotations

import time
from dataclasses import dataclass

from polymarket_pro.config import Settings
from polymarket_pro.models.orders import OrderIntent, OrderSide
from polymarket_pro.portfolio.ledger import PortfolioLedger


@dataclass
class RiskDecision:
    allow: bool
    reason: str = ""


class RiskEngine:
    def __init__(self, settings: Settings, ledger: PortfolioLedger) -> None:
        self.settings = settings
        self.ledger = ledger

    def check_order(self, intent: OrderIntent, *, mode: str) -> RiskDecision:
        if self.settings.kill_switch:
            return RiskDecision(False, "kill_switch")
        if mode == "live":
            from polymarket_pro.config import require_live_allowed

            try:
                require_live_allowed(self.settings)
            except RuntimeError as e:
                return RiskDecision(False, str(e))

        notional = abs(intent.price * intent.size)
        if notional > self.settings.max_position_usd:
            return RiskDecision(False, f"order_notional>{self.settings.max_position_usd}")

        # Buys add exposure; sells (TP/SL exits) reduce it, so never block closes on the cap.
        if intent.side == OrderSide.BUY:
            current = self.ledger.notional_exposure_usd()
            if current + notional > self.settings.max_position_usd * 2:
                return RiskDecision(False, "total_exposure_cap")

        day = time.strftime("%Y-%m-%d", time.gmtime())
        pnl = self.ledger.db.get_today_pnl(day)
        if pnl < -abs(self.settings.max_daily_loss_usd) and intent.side == OrderSide.BUY:
            return RiskDecision(False, "daily_loss_limit")

        return RiskDecision(True, "ok")
