# nqbot: automated day trading for Nasdaq-100 futures (NQ / MNQ)

> **Risk warning.** Futures are leveraged. One NQ contract moves **$20 per index point**, so a normal
> 100-point day is $2,000 per contract. This code has **not** been validated on real market data,
> and the bundled synthetic data cannot tell you whether the strategy makes money. Backtest on real
> historical data, paper trade for weeks, and start with **MNQ** (1/10th the size) before you risk
> real capital. This is not financial advice.

## What it does

A bar-driven intraday bot. The same engine runs backtests, paper trading on live data, and live
order routing to Interactive Brokers.

**Strategy: Opening Range Breakout (`nqbot/strategy.py`)**
1. Records the high and low of the first 15 minutes after the 09:30 ET open.
2. Goes **long** when a 1-minute bar closes above the range high + 2 ticks, price is above session
   VWAP and EMA(9) > EMA(21). **Short** is the mirror image.
3. Stop = 1.5 × ATR(14), clamped to 8–60 points. The trade is skipped if the stop would be wider than 60.
4. Target = 2R. At most one long and one short per day. No new entries after 15:00.
5. **Every position is flattened at 15:55 ET.** It never holds overnight.

**Risk controls (`nqbot/risk.py`)**
- Fixed-dollar risk per trade (default $200). Size = risk ÷ (stop + commissions + slippage) per contract.
- Daily loss limit (default $600). Sizing also shrinks so one trade can't push the day past that limit.
- Max 3 trades/day and stop after 2 losses in a row. Optional daily profit target.
- **Kill switch:** create a file named `KILL` in the working directory. The bot flattens and stops trading.
- Entries go out as **native IB bracket orders** (market + stop + target, OCA-linked), so the stop
  sits on IB's servers and still protects you if the bot or your machine crashes.
- Refuses to start if the account already holds a position in the contract.
- Refuses real-money ports (7496/4001) unless you pass `--i-accept-real-money-risk`.

## Setup

```bash
cd nq_bot
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest                       # 15 tests
```

## 1. Backtest

You need 1-minute bars as a CSV with columns `timestamp,open,high,low,close,volume`. `timestamp`
is the bar **start** time. Naive timestamps are read as US/Eastern. You can export this from
TradingView, NinjaTrader, Sierra Chart, Databento, IB and similar sources.

```bash
python -m nqbot backtest --csv data/nq_1min.csv --trades-out data/trades.csv
python -m nqbot --config my_config.json backtest --csv data/nq_1min.csv
```

To check the pipeline without real data (the results are **meaningless**):
```bash
python -m nqbot synth --days 120 --out data/synthetic.csv
python -m nqbot backtest --csv data/synthetic.csv
```

The backtest fill model is conservative. It enters at the next bar's open plus 1 tick of
slippage, so there's no look-ahead. Stops pay slippage, and if price gaps through a stop it
fills at the open. If one bar touches both the stop and the target, the stop counts as hit first.

## 2. Paper trade on live data

Install and log into **TWS or IB Gateway** with a **paper** account. Enable the API
(Configure → API → Settings → "Enable ActiveX and Socket Clients"). You also need a
CME real-time market data subscription.

```bash
# Live IB data, fills simulated locally (no orders sent at all)
python -m nqbot live --broker sim --port 7497

# Real orders, sent to the IB *paper* account
python -m nqbot live --broker ib --port 7497      # TWS paper (4002 for Gateway paper)
```

Closed trades are appended to `journal.jsonl`. Ctrl-C flattens before it exits.

## 3. Going live (only after paper trading)

```bash
python -m nqbot live --broker ib --port 7496 --i-accept-real-money-risk --config my_config.json
```

Things to know before you go live:
- **Contract roll:** IB's continuous contract picks the current front month when the bot starts.
  Restart around the quarterly roll (about a week before expiry in Mar/Jun/Sep/Dec).
- **P&L tracking** for the daily limits uses fills plus *estimated* commissions. Set
  `commission_per_side` to your real rate.
- Run the bot on an always-on machine or VPS near the market hours, and watch it.
- **Economic data** (CPI, FOMC, NFP) can blow through stops. Consider not running on those days.

## Configuration

Copy `config.example.json`, edit it, and pass it with `--config`. You only need to include the
keys you change. Switch to the full-size contract with `"symbol": "NQ"`, and lower
`max_contracts` and the risk numbers to match.

## Layout

```
nqbot/
  config.py      all settings + contract specs (NQ $20/pt, MNQ $2/pt)
  strategy.py    opening-range breakout signal logic
  risk.py        position sizing + daily circuit breakers
  engine.py      per-bar trading loop (shared by backtest/paper/live), EOD flatten, kill switch
  brokers/paper.py  simulated fills
  brokers/ib.py     Interactive Brokers adapter (ib_async)
  live.py        streams 1-min bars from IB into the engine
  backtest.py    runner + stats (win rate, profit factor, drawdown, Sharpe)
  data.py        CSV loader + synthetic data generator
```

To try your own strategy, write a class with
`on_bar(bar, has_position) -> Signal | None` and pass it as `TradingEngine(cfg, broker, strategy=...)`.
