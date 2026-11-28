"""Bot configuration. Every knob lives here; override any of it with a JSON file."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import time
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ContractSpec:
    symbol: str
    point_value: float  # $ per 1.00 index point per contract
    commission_per_side: float  # estimated $ per contract per side (broker + exchange + NFA)
    tick_size: float = 0.25
    exchange: str = "CME"
    currency: str = "USD"


# Commission figures are rough retail estimates; set yours in the config file.
CONTRACTS: dict[str, ContractSpec] = {
    "NQ": ContractSpec("NQ", point_value=20.0, commission_per_side=2.25),
    "MNQ": ContractSpec("MNQ", point_value=2.0, commission_per_side=0.62),
}


@dataclass
class SessionConfig:
    timezone: str = "America/New_York"
    rth_open: time = time(9, 30)
    rth_close: time = time(16, 0)
    flatten_time: time = time(15, 55)  # all positions closed and orders cancelled at/after this


@dataclass
class StrategyConfig:
    """Opening-range breakout with trend (EMA) and VWAP confirmation."""

    opening_range_minutes: int = 15
    breakout_buffer_ticks: int = 2
    ema_fast: int = 9
    ema_slow: int = 21
    atr_period: int = 14
    atr_stop_mult: float = 1.5
    min_stop_points: float = 8.0
    max_stop_points: float = 60.0  # skip the trade if the ATR stop would be wider than this
    reward_risk: float = 2.0
    use_vwap_filter: bool = True
    use_ema_filter: bool = True
    one_trade_per_direction: bool = True
    last_entry_time: time = time(15, 0)


@dataclass
class RiskConfig:
    risk_per_trade: float = 200.0  # $ risked per trade (stop distance incl. costs)
    max_contracts: int = 5
    max_daily_loss: float = 600.0  # stop trading for the day once realized P&L <= -this
    max_trades_per_day: int = 3
    max_consecutive_losses: int = 2
    daily_profit_target: float | None = None  # stop for the day once reached (None = off)


@dataclass
class ExecutionConfig:
    slippage_ticks: int = 1  # simulated slippage on market/stop fills (paper/backtest)


@dataclass
class BotConfig:
    symbol: str = "MNQ"
    session: SessionConfig = field(default_factory=SessionConfig)
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    commission_per_side: float | None = None  # overrides the contract default if set

    @property
    def contract(self) -> ContractSpec:
        try:
            spec = CONTRACTS[self.symbol.upper()]
        except KeyError:
            raise ValueError(f"Unsupported symbol {self.symbol!r}; choose from {sorted(CONTRACTS)}")
        if self.commission_per_side is not None:
            spec = ContractSpec(**{**spec.__dict__, "commission_per_side": self.commission_per_side})
        return spec

    # ---- loading -------------------------------------------------------
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BotConfig":
        return _build(cls, data)

    @classmethod
    def load(cls, path: str | Path | None) -> "BotConfig":
        if path is None:
            return cls()
        return cls.from_dict(json.loads(Path(path).read_text()))


def _parse_time(v: Any) -> time:
    if isinstance(v, time):
        return v
    h, m = str(v).split(":")[:2]
    return time(int(h), int(m))


def _build(cls, data: dict[str, Any]):
    kwargs = {}
    known = {f.name for f in fields(cls)}
    defaults = cls()
    for key, value in data.items():
        if key not in known:
            raise ValueError(f"Unknown config key {key!r} for {cls.__name__}")
        current = getattr(defaults, key)
        if is_dataclass(current):
            kwargs[key] = _build(type(current), value)
        elif isinstance(current, time):
            kwargs[key] = _parse_time(value)
        else:
            kwargs[key] = value
    return cls(**kwargs)
