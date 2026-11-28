from datetime import datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from nqbot.backtest import run_backtest
from nqbot.brokers.paper import PaperBroker
from nqbot.config import BotConfig
from nqbot.data import synthetic_bars
from nqbot.engine import TradingEngine
from nqbot.indicators import ATR, EMA, SessionVWAP
from nqbot.models import Bar, Side, Signal
from nqbot.risk import RiskManager

NY = ZoneInfo("America/New_York")


def ts(h, m, day=5):
    return datetime(2026, 1, day, h, m, tzinfo=NY)


def bar(t, o, h, l, c, v=100):
    return Bar(t, o, h, l, c, v)


# ---- indicators ----------------------------------------------------------
def test_ema_converges_and_ready():
    e = EMA(3)
    for _ in range(50):
        e.update(10.0)
    assert e.ready and e.value == pytest.approx(10.0)


def test_atr_seed_and_wilder():
    a = ATR(2)
    a.update(bar(ts(9, 30), 10, 12, 9, 11))  # TR 3
    assert not a.ready
    a.update(bar(ts(9, 31), 11, 12, 10, 11))  # TR 2 -> seed avg 2.5
    assert a.value == pytest.approx(2.5)
    a.update(bar(ts(9, 32), 11, 15, 11, 14))  # TR 4 -> (2.5 + 4)/2
    assert a.value == pytest.approx(3.25)


def test_vwap_volume_weighted():
    v = SessionVWAP()
    v.update(bar(ts(9, 30), 10, 10, 10, 10, v=100))
    v.update(bar(ts(9, 31), 20, 20, 20, 20, v=300))
    assert v.value == pytest.approx(17.5)


# ---- config --------------------------------------------------------------
def test_config_overrides_and_validation():
    cfg = BotConfig.from_dict({"symbol": "NQ", "risk": {"max_daily_loss": 999},
                               "session": {"flatten_time": "15:45"}})
    assert cfg.contract.point_value == 20
    assert cfg.risk.max_daily_loss == 999
    assert cfg.session.flatten_time == time(15, 45)
    with pytest.raises(ValueError):
        BotConfig.from_dict({"risk": {"typo": 1}})


# ---- risk ----------------------------------------------------------------
def test_sizing_respects_risk_budget_and_caps():
    cfg = BotConfig()  # MNQ $2/pt, $200 risk, 1 tick slip, $0.62/side
    rm = RiskManager(cfg)
    sig = Signal(Side.LONG, 20000, 19980, 20040)  # 20 pt stop
    per = 20 * 2 + 2 * 0.62 + 2 * 0.25 * 2
    assert rm.risk_per_contract(sig) == pytest.approx(per)
    assert rm.size(sig) == int(200 // per)
    assert rm.size(Signal(Side.LONG, 20000, 19999, 20002)) == cfg.risk.max_contracts


def test_daily_circuit_breakers():
    cfg = BotConfig()
    rm = RiskManager(cfg)
    rm.new_day(ts(9, 30).date())
    rm.daily_pnl = -cfg.risk.max_daily_loss
    assert rm.can_trade()[0] is False
    rm.new_day(ts(9, 30, day=6).date())
    assert rm.can_trade()[0] is True
    rm.trades_today = cfg.risk.max_trades_per_day
    assert rm.can_trade()[0] is False


def test_size_shrinks_to_remaining_daily_budget():
    cfg = BotConfig()
    rm = RiskManager(cfg)
    sig = Signal(Side.LONG, 20000, 19990, 20020)  # ~$22/contract
    rm.daily_pnl = -(cfg.risk.max_daily_loss - 50)  # $50 left
    assert rm.size(sig) == 2


# ---- paper broker --------------------------------------------------------
def test_paper_fills_next_open_and_stop_wins_tie():
    cfg = BotConfig()
    pb = PaperBroker(cfg)
    closed = []
    pb.on_trade_closed = closed.append
    pb.submit_bracket(Side.LONG, 1, stop=99.0, target=105.0, ts=ts(10, 0))
    pb.on_bar(bar(ts(10, 1), 100, 106, 98, 101))  # fills @100.25, both hit -> stop
    assert len(closed) == 1
    t = closed[0]
    assert t.entry == 100.25 and t.exit == 98.75 and t.exit_reason == "stop"
    assert t.pnl == pytest.approx((98.75 - 100.25) * 2 - 1.24)


def test_paper_short_target_and_gap_through_stop():
    cfg = BotConfig()
    pb = PaperBroker(cfg)
    closed = []
    pb.on_trade_closed = closed.append
    pb.submit_bracket(Side.SHORT, 2, stop=105.0, target=95.0, ts=ts(10, 0))
    pb.on_bar(bar(ts(10, 1), 100, 101, 99, 100))
    pb.on_bar(bar(ts(10, 2), 99, 99, 94, 95))
    assert closed[-1].exit == 95.0 and closed[-1].exit_reason == "target"

    pb.submit_bracket(Side.SHORT, 1, stop=105.0, target=95.0, ts=ts(10, 3))
    pb.on_bar(bar(ts(10, 4), 100, 101, 99, 100))
    pb.on_bar(bar(ts(10, 5), 110, 111, 109, 110))  # gaps over stop -> fill at open + slip
    assert closed[-1].exit == 110.25 and closed[-1].exit_reason == "stop"


# ---- strategy + engine ---------------------------------------------------
def _trend_day(day=5, start=20000.0, step=1.0, minutes=390):
    """Quiet opening range, then a steady rally."""
    out, p = [], start
    for i in range(minutes):
        t = ts(9, 30, day) + timedelta(minutes=i)
        if i < 15:
            o, c = p, p + (0.5 if i % 2 else -0.5)
        else:
            o, c = p, p + step
        out.append(bar(t, o, max(o, c) + 0.5, min(o, c) - 0.5, c, 1000))
        p = c
    return out


def test_breakout_long_on_trend_day_and_flat_at_close():
    cfg = BotConfig.from_dict({"strategy": {"atr_period": 5, "ema_fast": 3, "ema_slow": 5}})
    pb = PaperBroker(cfg)
    eng = TradingEngine(cfg, pb)
    for b in _trend_day():
        eng.on_bar(b)
    eng.finish()
    assert eng.trades, "expected at least one trade"
    assert eng.trades[0].side is Side.LONG
    assert all(t.closed.astimezone(NY).time() <= cfg.session.flatten_time for t in eng.trades)
    assert pb.position() is None


def test_no_trade_without_seeing_open():
    cfg = BotConfig.from_dict({"strategy": {"atr_period": 5, "ema_fast": 3, "ema_slow": 5}})
    eng = TradingEngine(cfg, PaperBroker(cfg))
    for b in _trend_day()[20:]:  # data starts after the open
        eng.on_bar(b)
    assert eng.trades == []


def test_eod_flatten_closes_open_position():
    cfg = BotConfig.from_dict({"strategy": {"atr_period": 5, "ema_fast": 3, "ema_slow": 5,
                                            "reward_risk": 50, "max_stop_points": 500}})
    eng = TradingEngine(cfg, PaperBroker(cfg))
    for b in _trend_day(step=0.25):
        eng.on_bar(b)
    assert eng.trades and eng.trades[-1].exit_reason == "eod_flatten"
    assert eng.trades[-1].closed.astimezone(NY).time() == time(15, 55)


def test_kill_file_halts(tmp_path):
    kill = tmp_path / "KILL"
    kill.write_text("")
    cfg = BotConfig.from_dict({"strategy": {"atr_period": 5, "ema_fast": 3, "ema_slow": 5}})
    eng = TradingEngine(cfg, PaperBroker(cfg), kill_file=kill)
    for b in _trend_day():
        eng.on_bar(b)
    assert eng.trades == [] and eng.risk.halted_reason


def test_backtest_on_synthetic_never_holds_overnight():
    cfg = BotConfig()
    res = run_backtest(synthetic_bars(days=20, seed=3), cfg)
    assert res.stats["trades"] > 0
    for t in res.trades:
        assert t.opened.astimezone(NY).date() == t.closed.astimezone(NY).date()
    by_day = {}
    for t in res.trades:
        by_day[t.opened.date()] = by_day.get(t.opened.date(), 0) + 1
    assert max(by_day.values()) <= cfg.risk.max_trades_per_day


# ---- IB fill accounting (no network) -------------------------------------
def test_ib_exec_accounting():
    pytest.importorskip("ib_async")
    from nqbot.brokers.ib import IBBroker

    cfg = BotConfig()
    br = IBBroker(cfg)
    br.contract = SimpleNamespace(conId=42)
    closed = []
    br.on_trade_closed = closed.append
    br._pending_parent_id = 1

    def fill(exec_id, side, qty, px, order_id, parent=0, otype="MKT"):
        tr = SimpleNamespace(order=SimpleNamespace(orderId=order_id, parentId=parent, orderType=otype))
        f = SimpleNamespace(contract=SimpleNamespace(conId=42), time=ts(10, 0),
                            execution=SimpleNamespace(execId=exec_id, side=side, shares=qty, price=px, orderId=order_id))
        return tr, f

    br._bracket = (19990.0, 20020.0)
    br._on_exec(*fill("a", "BOT", 2, 20000.0, 1))
    assert br.position().qty == 2 and not br.has_pending_entry()
    br._on_exec(*fill("a", "BOT", 2, 20000.0, 1))  # duplicate ignored
    assert br.position().qty == 2
    br._on_exec(*fill("b", "SLD", 2, 20020.0, 2, parent=1, otype="LMT"))
    assert br.position() is None
    assert closed[0].exit_reason == "target"
    assert closed[0].gross_pnl == pytest.approx(20 * 2 * 2)
