"""Interactive Brokers adapter (TWS or IB Gateway) built on ``ib_async``.

Entries are sent as native bracket orders (parent MKT + child STP + child LMT, OCA),
so the stop and target live on IB's servers and protect the position even if this
process dies. Position state is reconstructed from execution reports.
"""

from __future__ import annotations

import logging
from datetime import datetime

from ..config import BotConfig
from ..models import Position, Side, Trade
from .base import Broker

log = logging.getLogger(__name__)

try:
    from ib_async import IB, ContFuture, Future, LimitOrder, MarketOrder, StopOrder
except ImportError:  # pragma: no cover - optional dependency
    IB = None


class IBBroker(Broker):
    def __init__(self, cfg: BotConfig, host: str = "127.0.0.1", port: int = 7497, client_id: int = 17,
                 account: str | None = None):
        super().__init__()
        if IB is None:
            raise SystemExit("ib_async is not installed: pip install ib_async")
        self.cfg = cfg
        self.spec = cfg.contract
        self.host, self.port, self.client_id, self.account = host, port, client_id, account
        self.ib = IB()
        self.contract = None

        self._qty = 0  # signed position
        self._avg = 0.0
        self._opened: datetime | None = None
        self._entry_qty = 0
        self._exit_notional = 0.0
        self._exit_qty = 0
        self._bracket: tuple[float, float] | None = None
        self._pending_parent_id: int | None = None
        self._seen_exec_ids: set[str] = set()
        self._exit_reason = "broker"

    # ---- lifecycle -------------------------------------------------------
    def connect(self) -> None:
        self.ib.connect(self.host, self.port, clientId=self.client_id, account=self.account or "")
        cont = ContFuture(self.spec.symbol, exchange=self.spec.exchange, currency=self.spec.currency)
        self.ib.qualifyContracts(cont)
        fut = Future(conId=cont.conId)
        self.ib.qualifyContracts(fut)
        self.contract = fut
        log.info("Connected to IB %s:%s, trading %s (%s)", self.host, self.port,
                 fut.localSymbol, fut.lastTradeDateOrContractMonth)

        existing = [p for p in self.ib.positions() if p.contract.conId == fut.conId and p.position != 0]
        if existing:
            raise SystemExit(f"Refusing to start: account already holds {existing[0].position} "
                             f"{fut.localSymbol}. Flatten it manually first.")

        self.ib.execDetailsEvent += self._on_exec
        self.ib.orderStatusEvent += self._on_order_status

    def disconnect(self) -> None:
        self.ib.disconnect()

    # ---- Broker API -------------------------------------------------------
    def position(self) -> Position | None:
        if self._qty == 0:
            return None
        side = Side.LONG if self._qty > 0 else Side.SHORT
        stop, target = self._bracket or (float("nan"), float("nan"))
        return Position(side, abs(self._qty), self._avg, stop, target, self._opened or datetime.now())

    def has_pending_entry(self) -> bool:
        return self._pending_parent_id is not None

    def submit_bracket(self, side: Side, qty: int, stop: float, target: float, ts: datetime) -> None:
        action, reverse = ("BUY", "SELL") if side is Side.LONG else ("SELL", "BUY")
        parent = MarketOrder(action, qty, orderId=self.ib.client.getReqId(), transmit=False, tif="DAY")
        take = LimitOrder(reverse, qty, target, orderId=self.ib.client.getReqId(),
                          parentId=parent.orderId, transmit=False, tif="DAY")
        stop_o = StopOrder(reverse, qty, stop, orderId=self.ib.client.getReqId(),
                           parentId=parent.orderId, transmit=True, tif="DAY")
        for o in (parent, take, stop_o):
            self.ib.placeOrder(self.contract, o)
        self._pending_parent_id = parent.orderId
        self._bracket = (stop, target)
        log.info("Submitted bracket %s %d stop=%.2f target=%.2f (parent %d)",
                 action, qty, stop, target, parent.orderId)

    def flatten(self, reason: str, ts: datetime, price: float | None = None) -> None:
        for tr in self.ib.openTrades():
            if tr.contract.conId == self.contract.conId:
                self.ib.cancelOrder(tr.order)
        self._pending_parent_id = None
        if self._qty != 0:
            self._exit_reason = reason
            action = "SELL" if self._qty > 0 else "BUY"
            self.ib.placeOrder(self.contract, MarketOrder(action, abs(self._qty), tif="DAY"))
            log.warning("Flattening %d %s (%s)", self._qty, self.spec.symbol, reason)

    # ---- event handlers ----------------------------------------------------
    def _on_order_status(self, trade) -> None:
        if trade.order.orderId == self._pending_parent_id and trade.orderStatus.status in (
            "Cancelled", "ApiCancelled", "Inactive"
        ):
            log.error("Entry order %d %s", trade.order.orderId, trade.orderStatus.status)
            self._pending_parent_id = None

    def _on_exec(self, trade, fill) -> None:
        ex = fill.execution
        if fill.contract.conId != self.contract.conId or ex.execId in self._seen_exec_ids:
            return
        self._seen_exec_ids.add(ex.execId)
        signed = ex.shares if ex.side == "BOT" else -ex.shares
        signed = int(signed)
        px = float(ex.price)
        log.info("IB fill %s %d @ %.2f (order %d)", ex.side, abs(signed), px, ex.orderId)

        if trade.order.orderId == self._pending_parent_id:
            self._pending_parent_id = None
        if self._bracket and trade.order.parentId and self._exit_reason == "broker":
            self._exit_reason = "target" if trade.order.orderType == "LMT" else "stop"

        if self._qty == 0:
            self._qty, self._avg, self._opened = signed, px, fill.time
            self._entry_qty, self._exit_notional, self._exit_qty = abs(signed), 0.0, 0
            self._exit_reason = "broker"
            return
        if (self._qty > 0) == (signed > 0):  # adding
            total = self._qty + signed
            self._avg = (self._avg * abs(self._qty) + px * abs(signed)) / abs(total)
            self._entry_qty += abs(signed)
            self._qty = total
            return

        closed = min(abs(signed), abs(self._qty))
        self._exit_notional += px * closed
        self._exit_qty += closed
        side = Side.LONG if self._qty > 0 else Side.SHORT
        self._qty += signed
        if self._qty == 0:
            exit_px = self._exit_notional / self._exit_qty
            gross = (exit_px - self._avg) * side.sign * self._exit_qty * self.spec.point_value
            commission = 2 * self.spec.commission_per_side * self._exit_qty  # estimate
            t = Trade(side, self._exit_qty, self._avg, exit_px, self._opened, fill.time, gross,
                      commission, self._exit_reason)
            self._bracket = None
            self._emit(t)
        elif (self._qty > 0) != (side is Side.LONG):
            log.error("Position flipped unexpectedly to %d — flattening", self._qty)
            self.flatten("unexpected_flip", fill.time)
