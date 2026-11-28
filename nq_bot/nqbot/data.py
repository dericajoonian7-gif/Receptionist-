"""Loading bar data from CSV and generating synthetic data for smoke tests."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Iterator
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .models import Bar

_ALIASES = {
    "timestamp": "timestamp", "datetime": "timestamp", "date": "timestamp", "time": "timestamp",
    "open": "open", "high": "high", "low": "low", "close": "close", "last": "close",
    "volume": "volume", "vol": "volume",
}


def load_csv(path: str | Path, tz: str = "America/New_York") -> pd.DataFrame:
    """Load OHLCV bars. Expects a timestamp column (bar *start* time) plus open/high/low/close[/volume].
    Naive timestamps are interpreted in ``tz``."""
    df = pd.read_csv(path)
    df = df.rename(columns={c: _ALIASES.get(c.strip().lower(), c) for c in df.columns})
    missing = {"timestamp", "open", "high", "low", "close"} - set(df.columns)
    if missing:
        raise ValueError(f"CSV is missing columns: {sorted(missing)}")
    try:
        ts = pd.to_datetime(df["timestamp"])
    except ValueError:  # mixed UTC offsets (e.g. across a DST change)
        ts = pd.to_datetime(df["timestamp"], utc=True)
    ts = ts.dt.tz_localize(tz) if ts.dt.tz is None else ts.dt.tz_convert(tz)
    df["timestamp"] = ts
    if "volume" not in df.columns:
        df["volume"] = 0.0
    return df.sort_values("timestamp").reset_index(drop=True)[["timestamp", "open", "high", "low", "close", "volume"]]


def iter_bars(df: pd.DataFrame) -> Iterator[Bar]:
    for row in df.itertuples(index=False):
        yield Bar(row.timestamp.to_pydatetime(), float(row.open), float(row.high),
                  float(row.low), float(row.close), float(row.volume))


def synthetic_bars(days: int = 60, start: str = "2026-01-05", seed: int = 7,
                   start_price: float = 21000.0, tz: str = "America/New_York") -> pd.DataFrame:
    """Random-walk 1-minute RTH bars with a U-shaped volatility/volume profile.

    For exercising the pipeline only — results on this data say NOTHING about real performance.
    """
    rng = np.random.default_rng(seed)
    zone = ZoneInfo(tz)
    rows = []
    price = start_price
    for day in pd.bdate_range(start, periods=days):
        price *= 1 + rng.normal(0, 0.004)  # overnight gap
        drift = rng.normal(0, 0.0012) * price / 390  # trend-day component
        t0 = datetime.combine(day.date(), time(9, 30), tzinfo=zone)
        for i in range(390):
            u = 1.0 + 1.5 * ((i - 195) / 195) ** 2  # U-shaped intraday activity
            sigma = price * 0.00045 * u
            o = price
            c = o + drift + rng.normal(0, sigma)
            h = max(o, c) + abs(rng.normal(0, sigma * 0.5))
            lo = min(o, c) - abs(rng.normal(0, sigma * 0.5))
            q = lambda x: round(x * 4) / 4  # noqa: E731 - quarter-point ticks
            o, h, lo, c = q(o), q(h), q(lo), q(c)
            rows.append((t0 + timedelta(minutes=i), o, max(h, o, c), min(lo, o, c), c, int(800 * u * rng.uniform(0.5, 1.5))))
            price = c
    return pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
