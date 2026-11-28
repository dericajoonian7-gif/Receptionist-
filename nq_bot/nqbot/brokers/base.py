from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Callable

from ..models import Bar, Position, Side, Trade


class Broker(ABC):
    """Interface the engine trades through. Entries are always bracket orders
    (market entry + protective stop + profit target, OCA-linked)."""

    def __init__(self) -> None:
        self.on_trade_closed: Callable[[Trade], None] | None = None

    @abstractmethod
    def position(self) -> Position | None: ...

    @abstractmethod
    def has_pending_entry(self) -> bool: ...

    @abstractmethod
    def submit_bracket(self, side: Side, qty: int, stop: float, target: float, ts: datetime) -> None: ...

    @abstractmethod
    def flatten(self, reason: str, ts: datetime, price: float | None = None) -> None:
        """Cancel working orders and close any open position at market."""

    def on_bar(self, bar: Bar) -> None:  # noqa: B027 - optional hook
        """Called with every completed bar before the strategy sees it."""

    def _emit(self, trade: Trade) -> None:
        if self.on_trade_closed:
            self.on_trade_closed(trade)
