"""Live loop: streams 1-minute bars from IB and feeds completed bars to the engine."""

from __future__ import annotations

import logging
from datetime import timezone

from .brokers.paper import PaperBroker
from .config import BotConfig
from .engine import TradingEngine
from .models import Bar

log = logging.getLogger(__name__)

LIVE_PORTS = {7496, 4001}  # TWS / Gateway real-money ports


def _to_bar(b) -> Bar:
    ts = b.date if b.date.tzinfo else b.date.replace(tzinfo=timezone.utc)
    return Bar(ts, float(b.open), float(b.high), float(b.low), float(b.close), float(b.volume or 0))


def run_live(cfg: BotConfig, *, broker_kind: str = "sim", host: str = "127.0.0.1", port: int = 7497,
             client_id: int = 17, account: str | None = None, allow_real_money: bool = False,
             journal: str = "journal.jsonl", kill_file: str = "KILL") -> None:
    from .brokers.ib import IBBroker

    if broker_kind == "ib" and port in LIVE_PORTS and not allow_real_money:
        raise SystemExit(f"Port {port} is a REAL-MONEY port. Re-run with --i-accept-real-money-risk "
                         "only after extensive paper trading.")

    ib_conn = IBBroker(cfg, host, port, client_id, account)  # always used for market data
    ib_conn.connect()
    broker = ib_conn if broker_kind == "ib" else PaperBroker(cfg)
    engine = TradingEngine(cfg, broker, journal_path=journal, kill_file=kill_file)
    log.info("Mode: %s orders", "IB" if broker_kind == "ib" else "simulated (paper fills, live data)")

    bars = ib_conn.ib.reqHistoricalData(
        ib_conn.contract, endDateTime="", durationStr="2 D", barSizeSetting="1 min",
        whatToShow="TRADES", useRTH=False, formatDate=2, keepUpToDate=True,
    )
    for b in list(bars)[:-1]:  # last bar is still forming
        engine.warmup(_to_bar(b))
    log.info("Warmed up on %d bars; waiting for new bars...", len(bars) - 1)

    def on_update(bar_list, has_new_bar: bool) -> None:
        if has_new_bar and len(bar_list) >= 2:
            try:
                engine.on_bar(_to_bar(bar_list[-2]))
            except Exception:
                log.exception("Engine error — flattening and halting")
                engine.risk.halt("engine exception")
                engine.finish()

    bars.updateEvent += on_update
    try:
        ib_conn.ib.run()
    except KeyboardInterrupt:
        log.warning("Interrupted — flattening before exit")
    finally:
        engine.finish()
        ib_conn.ib.sleep(2)  # let the flatten order go out
        ib_conn.disconnect()
