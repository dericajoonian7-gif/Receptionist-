from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .config import BotConfig


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="nqbot", description="Nasdaq futures (NQ/MNQ) day-trading bot")
    p.add_argument("--config", help="JSON config overrides (see config.example.json)")
    p.add_argument("-v", "--verbose", action="store_true", help="log every fill/exit")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("synth", help="write synthetic 1-min bars to CSV (for smoke testing only)")
    s.add_argument("--days", type=int, default=60)
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--out", default="data/synthetic.csv")

    b = sub.add_parser("backtest", help="backtest on a CSV of 1-min bars")
    b.add_argument("--csv", required=True)
    b.add_argument("--trades-out", help="write trade list to this CSV")

    lv = sub.add_parser("live", help="run against Interactive Brokers (TWS / IB Gateway)")
    lv.add_argument("--broker", choices=["sim", "ib"], default="sim",
                    help="sim = live IB data, simulated fills; ib = send real orders to the connected IB account")
    lv.add_argument("--host", default="127.0.0.1")
    lv.add_argument("--port", type=int, default=7497, help="7497 TWS paper, 4002 Gateway paper")
    lv.add_argument("--client-id", type=int, default=17)
    lv.add_argument("--account")
    lv.add_argument("--journal", default="journal.jsonl")
    lv.add_argument("--kill-file", default="KILL", help="create this file to flatten and halt")
    lv.add_argument("--i-accept-real-money-risk", action="store_true")

    args = p.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if (args.verbose or args.cmd == "live") else logging.WARNING,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    cfg = BotConfig.load(args.config)

    if args.cmd == "synth":
        from .data import synthetic_bars
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        synthetic_bars(days=args.days, seed=args.seed).to_csv(out, index=False)
        print(f"Wrote {out} (synthetic random-walk data — not predictive of real results)")
    elif args.cmd == "backtest":
        from .backtest import run_backtest
        from .data import load_csv
        result = run_backtest(load_csv(args.csv, cfg.session.timezone), cfg)
        print(result.report())
        if args.trades_out and result.trades:
            result.trades_frame().to_csv(args.trades_out, index=False)
            print(f"Trades written to {args.trades_out}")
    elif args.cmd == "live":
        from .live import run_live
        run_live(cfg, broker_kind=args.broker, host=args.host, port=args.port, client_id=args.client_id,
                 account=args.account, allow_real_money=args.i_accept_real_money_risk,
                 journal=args.journal, kill_file=args.kill_file)
    return 0
