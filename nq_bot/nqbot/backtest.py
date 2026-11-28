from __future__ import annotations

import math
from dataclasses import dataclass, field

import pandas as pd

from .brokers.paper import PaperBroker
from .config import BotConfig
from .data import iter_bars
from .engine import TradingEngine
from .models import Trade


@dataclass
class BacktestResult:
    trades: list[Trade]
    stats: dict = field(default_factory=dict)

    def trades_frame(self) -> pd.DataFrame:
        return pd.DataFrame([t.to_dict() for t in self.trades])

    def report(self) -> str:
        width = max(len(k) for k in self.stats) if self.stats else 0
        return "\n".join(f"{k:<{width}} : {v}" for k, v in self.stats.items())


def run_backtest(df: pd.DataFrame, cfg: BotConfig | None = None) -> BacktestResult:
    cfg = cfg or BotConfig()
    broker = PaperBroker(cfg)
    engine = TradingEngine(cfg, broker)
    for bar in iter_bars(df):
        engine.on_bar(bar)
    engine.finish()
    return BacktestResult(engine.trades, compute_stats(engine.trades, cfg))


def compute_stats(trades: list[Trade], cfg: BotConfig) -> dict:
    if not trades:
        return {"trades": 0}
    pnls = [t.pnl for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]

    equity, peak, max_dd = 0.0, 0.0, 0.0
    for p in pnls:
        equity += p
        peak = max(peak, equity)
        max_dd = min(max_dd, equity - peak)

    daily = pd.Series(pnls, index=[t.closed.date() for t in trades]).groupby(level=0).sum()
    sharpe = (daily.mean() / daily.std() * math.sqrt(252)) if len(daily) > 1 and daily.std() > 0 else float("nan")
    gross_loss = -sum(losses)

    return {
        "symbol": cfg.symbol,
        "trades": len(trades),
        "net_pnl": round(sum(pnls), 2),
        "commissions": round(sum(t.commission for t in trades), 2),
        "win_rate": f"{len(wins) / len(trades):.1%}",
        "avg_win": round(sum(wins) / len(wins), 2) if wins else 0.0,
        "avg_loss": round(sum(losses) / len(losses), 2) if losses else 0.0,
        "profit_factor": round(sum(wins) / gross_loss, 2) if gross_loss > 0 else float("inf"),
        "expectancy_per_trade": round(sum(pnls) / len(trades), 2),
        "max_drawdown": round(max_dd, 2),
        "trading_days": len(daily),
        "green_days": f"{(daily > 0).mean():.1%}",
        "daily_sharpe_annualized": round(sharpe, 2),
        "exit_reasons": {k: int(v) for k, v in pd.Series([t.exit_reason for t in trades]).value_counts().items()},
    }
