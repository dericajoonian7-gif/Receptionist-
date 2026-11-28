"""The trading loop. Identical code path for backtest, paper and live trading."""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

from .brokers.base import Broker
from .config import BotConfig
from .models import Bar, Trade
from .risk import RiskManager
from .strategy import ORBStrategy

log = logging.getLogger(__name__)


class TradingEngine:
    def __init__(
        self,
        cfg: BotConfig,
        broker: Broker,
        strategy: ORBStrategy | None = None,
        risk: RiskManager | None = None,
        journal_path: str | Path | None = None,
        kill_file: str | Path | None = None,
    ):
        self.cfg = cfg
        self.broker = broker
        self.strategy = strategy or ORBStrategy(cfg)
        self.risk = risk or RiskManager(cfg)
        self.tz = ZoneInfo(cfg.session.timezone)
        self.journal_path = Path(journal_path) if journal_path else None
        self.kill_file = Path(kill_file) if kill_file else None
        self.day: date | None = None
        self.trades: list[Trade] = []
        self.last_bar: Bar | None = None
        broker.on_trade_closed = self._on_trade_closed

    # ------------------------------------------------------------------
    def warmup(self, bar: Bar) -> None:
        """Feed historical bars to prime indicators without trading."""
        self.strategy.on_bar(bar, has_position=True)

    def on_bar(self, bar: Bar) -> None:
        self.last_bar = bar
        local = bar.ts.astimezone(self.tz)
        sess = self.cfg.session

        if local.date() != self.day:
            if self._exposed():
                log.warning("New session with an open position — flattening")
                self.broker.flatten("session_rollover", bar.ts, bar.open)
            self.day = local.date()
            self.risk.new_day(self.day)

        # Exits for working brackets happen first (paper broker simulates them here).
        self.broker.on_bar(bar)

        if self.kill_file and self.kill_file.exists() and not self.risk.halted_reason:
            self.risk.halt(f"kill file {self.kill_file} present")
            self.broker.flatten("kill_switch", bar.ts, bar.close)

        t = local.time()
        in_rth = sess.rth_open <= t < sess.rth_close
        past_flatten = t >= sess.flatten_time or not in_rth

        if past_flatten and self._exposed():
            self.broker.flatten("eod_flatten", bar.ts, bar.close)

        signal = self.strategy.on_bar(bar, has_position=self._exposed() or past_flatten)
        if signal is None:
            return

        ok, why = self.risk.can_trade()
        if not ok:
            log.info("Signal skipped (%s): %s", why, signal.reason)
            return
        qty = self.risk.size(signal)
        if qty < 1:
            log.info("Signal skipped (size 0, stop %.2f pts too wide for risk budget)", signal.stop_distance)
            return

        log.info("ENTRY %s x%d ref=%.2f stop=%.2f target=%.2f | %s",
                 signal.side.name, qty, signal.entry_ref, signal.stop, signal.target, signal.reason)
        self.broker.submit_bracket(signal.side, qty, signal.stop, signal.target, bar.ts)
        self.risk.record_entry()

    def finish(self) -> None:
        """End of data / shutdown: make sure we're flat."""
        if self._exposed() and self.last_bar is not None:
            self.broker.flatten("end_of_data", self.last_bar.ts, self.last_bar.close)

    # ------------------------------------------------------------------
    def _exposed(self) -> bool:
        return self.broker.position() is not None or self.broker.has_pending_entry()

    def _on_trade_closed(self, trade: Trade) -> None:
        self.trades.append(trade)
        self.risk.record_trade(trade)
        log.info("Day P&L: %.2f (trades today: %d)", self.risk.daily_pnl, self.risk.trades_today)
        if self.journal_path:
            self.journal_path.parent.mkdir(parents=True, exist_ok=True)
            with self.journal_path.open("a") as f:
                f.write(json.dumps(trade.to_dict()) + "\n")
