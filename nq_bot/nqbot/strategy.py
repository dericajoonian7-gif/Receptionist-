"""Opening Range Breakout (ORB) strategy for NQ/MNQ.

Rules (all evaluated on *completed* bars, regular trading hours only):

1. Opening range = high/low of the first ``opening_range_minutes`` after 09:30 ET.
2. Long when a bar closes above OR-high + buffer, price is above session VWAP and
   the fast EMA is above the slow EMA. Short is the mirror image.
3. Stop = ATR * ``atr_stop_mult`` away (clamped to [min_stop, max_stop]; the trade is
   skipped if the ATR stop would exceed ``max_stop_points``).
4. Target = ``reward_risk`` x stop distance.
5. No new entries after ``last_entry_time``; the engine flattens at ``flatten_time``.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .config import BotConfig
from .indicators import ATR, EMA, SessionVWAP
from .models import Bar, Side, Signal, round_to_tick


class ORBStrategy:
    def __init__(self, cfg: BotConfig):
        self.cfg = cfg.strategy
        self.session = cfg.session
        self.spec = cfg.contract
        self.tz = ZoneInfo(cfg.session.timezone)

        self.ema_fast = EMA(self.cfg.ema_fast)
        self.ema_slow = EMA(self.cfg.ema_slow)
        self.atr = ATR(self.cfg.atr_period)
        self.vwap = SessionVWAP()

        or_end = datetime.combine(date(2000, 1, 3), self.session.rth_open) + timedelta(
            minutes=self.cfg.opening_range_minutes
        )
        self.or_end_time = or_end.time()

        self.day: date | None = None
        self.or_high: float | None = None
        self.or_low: float | None = None
        self.or_valid = False
        self.taken: set[Side] = set()

    def _new_day(self, day: date, first_bar_time) -> None:
        self.day = day
        self.or_high = None
        self.or_low = None
        # Only trust the opening range if we actually saw the open.
        self.or_valid = first_bar_time <= self.session.rth_open
        self.taken = set()
        self.vwap.reset()

    def on_bar(self, bar: Bar, has_position: bool) -> Signal | None:
        local = bar.ts.astimezone(self.tz)
        t = local.time()

        self.ema_fast.update(bar.close)
        self.ema_slow.update(bar.close)
        self.atr.update(bar)

        if not (self.session.rth_open <= t < self.session.rth_close):
            return None

        if local.date() != self.day:
            self._new_day(local.date(), t)
        self.vwap.update(bar)

        if t < self.or_end_time:
            self.or_high = bar.high if self.or_high is None else max(self.or_high, bar.high)
            self.or_low = bar.low if self.or_low is None else min(self.or_low, bar.low)
            return None

        if (
            has_position
            or not self.or_valid
            or self.or_high is None
            or t >= self.cfg.last_entry_time
            or not (self.ema_slow.ready and self.atr.ready)
        ):
            return None

        buffer = self.cfg.breakout_buffer_ticks * self.spec.tick_size
        trend_up = self.ema_fast.value > self.ema_slow.value
        vwap = self.vwap.value

        side: Side | None = None
        if bar.close > self.or_high + buffer:
            if (not self.cfg.use_ema_filter or trend_up) and (not self.cfg.use_vwap_filter or bar.close > vwap):
                side = Side.LONG
        elif bar.close < self.or_low - buffer:
            if (not self.cfg.use_ema_filter or not trend_up) and (not self.cfg.use_vwap_filter or bar.close < vwap):
                side = Side.SHORT

        if side is None or (self.cfg.one_trade_per_direction and side in self.taken):
            return None

        dist = self.atr.value * self.cfg.atr_stop_mult
        if dist > self.cfg.max_stop_points:
            return None
        dist = max(dist, self.cfg.min_stop_points)

        tick = self.spec.tick_size
        entry = bar.close
        stop = round_to_tick(entry - side.sign * dist, tick)
        target = round_to_tick(entry + side.sign * dist * self.cfg.reward_risk, tick)

        self.taken.add(side)
        return Signal(
            side=side,
            entry_ref=entry,
            stop=stop,
            target=target,
            reason=f"ORB {side.name} OR=[{self.or_low:.2f},{self.or_high:.2f}] vwap={vwap:.2f} atr={self.atr.value:.2f}",
        )
