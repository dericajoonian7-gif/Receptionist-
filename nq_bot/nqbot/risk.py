"""Position sizing and daily circuit breakers."""

from __future__ import annotations

import logging
import math
from datetime import date

from .config import BotConfig
from .models import Signal, Trade

log = logging.getLogger(__name__)


class RiskManager:
    def __init__(self, cfg: BotConfig):
        self.cfg = cfg.risk
        self.spec = cfg.contract
        self.slippage_ticks = cfg.execution.slippage_ticks
        self.day: date | None = None
        self.daily_pnl = 0.0
        self.trades_today = 0
        self.consecutive_losses = 0
        self.halted_reason: str | None = None  # manual / kill-switch halt, survives day rollover

    def new_day(self, day: date) -> None:
        self.day = day
        self.daily_pnl = 0.0
        self.trades_today = 0
        self.consecutive_losses = 0

    def halt(self, reason: str) -> None:
        self.halted_reason = reason
        log.warning("Trading halted: %s", reason)

    def can_trade(self) -> tuple[bool, str]:
        c = self.cfg
        if self.halted_reason:
            return False, f"halted: {self.halted_reason}"
        if self.daily_pnl <= -c.max_daily_loss:
            return False, f"daily loss limit hit ({self.daily_pnl:.2f})"
        if c.daily_profit_target is not None and self.daily_pnl >= c.daily_profit_target:
            return False, f"daily profit target hit ({self.daily_pnl:.2f})"
        if self.trades_today >= c.max_trades_per_day:
            return False, "max trades per day reached"
        if self.consecutive_losses >= c.max_consecutive_losses:
            return False, "max consecutive losses reached"
        return True, "ok"

    def risk_per_contract(self, signal: Signal) -> float:
        s = self.spec
        slip = 2 * self.slippage_ticks * s.tick_size * s.point_value
        return signal.stop_distance * s.point_value + 2 * s.commission_per_side + slip

    def size(self, signal: Signal) -> int:
        per = self.risk_per_contract(signal)
        if per <= 0:
            return 0
        qty = math.floor(self.cfg.risk_per_trade / per)
        # Never risk more than what's left of today's loss budget.
        remaining = self.cfg.max_daily_loss + min(self.daily_pnl, 0.0)
        qty = min(qty, math.floor(remaining / per), self.cfg.max_contracts)
        return max(qty, 0)

    def record_entry(self) -> None:
        self.trades_today += 1

    def record_trade(self, trade: Trade) -> None:
        self.daily_pnl += trade.pnl
        self.consecutive_losses = self.consecutive_losses + 1 if trade.pnl < 0 else 0
