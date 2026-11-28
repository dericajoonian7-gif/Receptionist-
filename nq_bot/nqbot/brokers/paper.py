"""Simulated broker used for backtests and paper trading on live data.

Fill model (deliberately conservative):
* Market entries fill at the *next* bar's open plus slippage (no look-ahead).
* Stops fill at the stop price minus slippage, or at the open if price gapped through.
* Targets are limit orders: fill at the target (or better on a gap), no slippage.
* If the stop and the target are both touched inside one bar, the stop is assumed first.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from ..config import BotConfig
from ..models import Bar, Position, Side, Trade
from .base import Broker

log = logging.getLogger(__name__)


@dataclass
class _PendingEntry:
    side: Side
    qty: int
    stop: float
    target: float


class PaperBroker(Broker):
    def __init__(self, cfg: BotConfig):
        super().__init__()
        self.spec = cfg.contract
        self.slip = cfg.execution.slippage_ticks * self.spec.tick_size
        self._pos: Position | None = None
        self._pending: _PendingEntry | None = None
        self.trades: list[Trade] = []

    def position(self) -> Position | None:
        return self._pos

    def has_pending_entry(self) -> bool:
        return self._pending is not None

    def submit_bracket(self, side: Side, qty: int, stop: float, target: float, ts: datetime) -> None:
        if self._pos or self._pending:
            raise RuntimeError("PaperBroker supports a single position at a time")
        self._pending = _PendingEntry(side, qty, stop, target)

    def on_bar(self, bar: Bar) -> None:
        if self._pending:
            p, self._pending = self._pending, None
            fill = bar.open + p.side.sign * self.slip
            self._pos = Position(p.side, p.qty, fill, p.stop, p.target, bar.ts)
            log.info("FILL %s %d @ %.2f (stop %.2f, target %.2f)", p.side.name, p.qty, fill, p.stop, p.target)

        pos = self._pos
        if pos is None:
            return
        if pos.side is Side.LONG:
            stop_hit = bar.low <= pos.stop
            tgt_hit = bar.high >= pos.target
            stop_px = min(pos.stop, bar.open) - self.slip
            tgt_px = max(pos.target, bar.open)
        else:
            stop_hit = bar.high >= pos.stop
            tgt_hit = bar.low <= pos.target
            stop_px = max(pos.stop, bar.open) + self.slip
            tgt_px = min(pos.target, bar.open)

        if stop_hit:
            self._close(stop_px, bar.ts, "stop")
        elif tgt_hit:
            self._close(tgt_px, bar.ts, "target")

    def flatten(self, reason: str, ts: datetime, price: float | None = None) -> None:
        self._pending = None
        if self._pos is None:
            return
        if price is None:
            raise ValueError("PaperBroker.flatten needs a reference price")
        self._close(price - self._pos.side.sign * self.slip, ts, reason)

    def _close(self, price: float, ts: datetime, reason: str) -> None:
        pos = self._pos
        assert pos is not None
        self._pos = None
        gross = (price - pos.entry) * pos.side.sign * pos.qty * self.spec.point_value
        commission = 2 * self.spec.commission_per_side * pos.qty
        trade = Trade(pos.side, pos.qty, pos.entry, price, pos.opened, ts, gross, commission, reason)
        self.trades.append(trade)
        log.info("EXIT %s %d @ %.2f (%s) pnl=%.2f", pos.side.name, pos.qty, price, reason, trade.pnl)
        self._emit(trade)
