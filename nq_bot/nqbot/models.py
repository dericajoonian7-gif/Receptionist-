from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class Side(Enum):
    LONG = 1
    SHORT = -1

    @property
    def sign(self) -> int:
        return self.value


@dataclass(frozen=True)
class Bar:
    """A completed OHLCV bar. ``ts`` is the bar's *start* time, timezone-aware."""

    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass(frozen=True)
class Signal:
    side: Side
    entry_ref: float  # price the signal was generated at (bar close)
    stop: float
    target: float
    reason: str = ""

    @property
    def stop_distance(self) -> float:
        return abs(self.entry_ref - self.stop)


@dataclass
class Position:
    side: Side
    qty: int
    entry: float
    stop: float
    target: float
    opened: datetime


@dataclass(frozen=True)
class Trade:
    side: Side
    qty: int
    entry: float
    exit: float
    opened: datetime
    closed: datetime
    gross_pnl: float
    commission: float
    exit_reason: str

    @property
    def pnl(self) -> float:
        return self.gross_pnl - self.commission

    def to_dict(self) -> dict:
        return {
            "side": self.side.name,
            "qty": self.qty,
            "entry": self.entry,
            "exit": self.exit,
            "opened": self.opened.isoformat(),
            "closed": self.closed.isoformat(),
            "gross_pnl": round(self.gross_pnl, 2),
            "commission": round(self.commission, 2),
            "pnl": round(self.pnl, 2),
            "exit_reason": self.exit_reason,
        }


def round_to_tick(price: float, tick: float) -> float:
    return round(round(price / tick) * tick, 10)
