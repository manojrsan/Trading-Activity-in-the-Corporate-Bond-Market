# Systematic ETF Regime Strategy

This repository contains two related components:

- a historical backtest for the ETF regime strategy
- an Alpaca paper-trading package that uses the same signal logic for practical order execution

The strategy allocates across:

- `SPY` as the risk asset
- `IEF` as the main defensive asset
- `BIL` as the cash-like defensive sleeve when the extreme-risk filter is active

Signals use:

- `SPY` trend
- `IEF` trend
- `VIX` regime behavior
- `T10Y3M` from FRED

## Repository Layout

Core backtest:

- [systematic_etf_regime_strategy.py](/Users/marianojrsanchez/Desktop/Trading/Macro-Finance%20Decoupling/code/systematic_etf_regime_strategy.py)

Paper trading package:

- [alpaca_paper_trading](/Users/marianojrsanchez/Desktop/Trading/Macro-Finance%20Decoupling/code/alpaca_paper_trading)

Environment template:

- [`.env.example`](/Users/marianojrsanchez/Desktop/Trading/Macro-Finance%20Decoupling/code/.env.example)

Dependencies:

- [requirements.txt](/Users/marianojrsanchez/Desktop/Trading/Macro-Finance%20Decoupling/code/requirements.txt)

## Setup

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Put your keys in `.env`:

```bash
FRED_API_KEY=your_fred_key
ALPACA_API_KEY=your_alpaca_key
ALPACA_SECRET_KEY=your_alpaca_secret
ALPACA_PAPER=true
```

## Backtest Usage

Run the backtest:

```bash
python3 systematic_etf_regime_strategy.py \
  --start-date 2005-01-01 \
  --end-date 2026-03-30 \
  --initial-capital 100000 \
  --transaction-cost-bps 2 \
  --slippage-bps 1 \
  --output-dir outputs
```

Backtest outputs:

- `outputs/equity_curve.csv`
- `outputs/trade_log.csv`
- `outputs/signal_report.csv`
- `outputs/performance_summary.csv`

## Paper Trading Usage

Signal summary:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode latest-signal
```

Status:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode status
```

Preview rebalance:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance --dry-run
```

Submit rebalance:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance
```

Preview stop-loss:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode stop-check --dry-run
```

Submit stop-loss:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode stop-check
```

## Operational Notes

- signals are still based on the latest completed trading session
- the backtest assumes next-open execution, but the live paper-trading package currently uses `DAY` market orders for higher fill reliability
- an all-cash account can enter immediately through the initial-entry path
- the SPY stop-loss is a one-time reduction per cycle until the next rebalance reset
- if Alpaca already shows open orders, do not blindly resubmit

For operational details, read:

- [alpaca_paper_trading/README.md](/Users/marianojrsanchez/Desktop/Trading/Macro-Finance%20Decoupling/code/alpaca_paper_trading/README.md)
- [alpaca_paper_trading/DAILY_OPERATING_PROCEDURE.md](/Users/marianojrsanchez/Desktop/Trading/Macro-Finance%20Decoupling/code/alpaca_paper_trading/DAILY_OPERATING_PROCEDURE.md)
