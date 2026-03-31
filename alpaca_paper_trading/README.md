# Alpaca Paper Trading

This package runs the ETF regime strategy in Alpaca paper trading mode. It is designed to sit next to the backtest code in the same repository and use the same signal logic.

The live workflow is intentionally split into small commands:

- `latest-signal`: compute the most recent completed-session signal and print a concise terminal summary
- `status`: inspect Alpaca account state, current positions, local strategy state, and the latest signal snapshot
- `rebalance`: submit the next-open rebalance or initial entry
- `stop-check`: check whether the SPY sleeve stop-loss should trigger and, if needed, submit the stop-loss rebalance for the next open

## What The Package Does

The live paper-trading package:

- pulls market data and FRED curve data using the same strategy logic as the backtest
- computes the latest completed-session signal
- determines whether the portfolio should be risk-on, defensive, or extreme-defensive
- supports an initial entry from an all-cash account
- supports next-open rebalance submissions through Alpaca paper trading
- supports the one-time intra-cycle SPY stop-loss reduction
- writes local output artifacts for traceability

It does not yet:

- rebuild missing pending-order state from Alpaca automatically if the local state file is lost after order submission
- schedule itself automatically
- reconcile partial fills in a sophisticated way

## Folder Structure

Key files:

- [config.py](/Users/marianojrsanchez/Desktop/Trading/Macro-Finance%20Decoupling/code/alpaca_paper_trading/config.py)
- [broker.py](/Users/marianojrsanchez/Desktop/Trading/Macro-Finance%20Decoupling/code/alpaca_paper_trading/broker.py)
- [persistence.py](/Users/marianojrsanchez/Desktop/Trading/Macro-Finance%20Decoupling/code/alpaca_paper_trading/persistence.py)
- [strategy_logic.py](/Users/marianojrsanchez/Desktop/Trading/Macro-Finance%20Decoupling/code/alpaca_paper_trading/strategy_logic.py)
- [run_paper_trading.py](/Users/marianojrsanchez/Desktop/Trading/Macro-Finance%20Decoupling/code/alpaca_paper_trading/run_paper_trading.py)
- [DAILY_OPERATING_PROCEDURE.md](/Users/marianojrsanchez/Desktop/Trading/Macro-Finance%20Decoupling/code/alpaca_paper_trading/DAILY_OPERATING_PROCEDURE.md)

Outputs are written under:

- `alpaca_paper_trading/outputs/`

Typical output files:

- `latest_signal.csv`
- `latest_signal.json`
- `status_snapshot.json`
- `last_rebalance.json`
- `execution_history.jsonl`
- `execution_ledger.csv`
- `execution_state.json`

## One-Time Setup

Run from the project root:

```bash
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Add your real keys to `.env`:

```bash
FRED_API_KEY=your_fred_key
ALPACA_API_KEY=your_alpaca_key
ALPACA_SECRET_KEY=your_alpaca_secret
ALPACA_PAPER=true
```

`ALPACA_PAPER=true` should stay enabled for this workflow unless you deliberately adapt the package for live brokerage trading.

## Core Commands

Get the latest signal:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode latest-signal
```

Check account, positions, local state, and the latest signal:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode status
```

Preview the next rebalance or initial entry:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance --dry-run
```

Submit the next rebalance or initial entry:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance
```

Preview the stop-loss action:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode stop-check --dry-run
```

Submit the stop-loss action:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode stop-check
```

## How To Think About Timing

Signals are based on the latest completed trading session, not on intraday prices.

The normal workflow is:

- after market close: review the signal, preview action, and submit next-open orders if needed
- next morning: verify that open orders are present before the session opens, then verify positions after fills

The `rebalance` command is intended for:

- the first initial entry from all cash
- a month-end rebalance for the next trading session open

The `stop-check` command is intended for:

- non-month-end trading days after the market close
- cases where an existing SPY sleeve may have fallen 7% or more from the stored entry reference

## Important State Behavior

The package stores local strategy state in `alpaca_paper_trading/outputs/execution_state.json`.

That state tracks things like:

- whether the SPY stop-loss has already been used in the current cycle
- the stored SPY entry reference price
- pending orders submitted by the package
- last known target weights

Important limitation:

- if orders are submitted successfully to Alpaca but the local process crashes before the state file is written, Alpaca may have open orders that the local state file does not know about

That means operationally:

- do not blindly rerun `rebalance` if you already saw orders appear in Alpaca
- first run `status`
- if Alpaca already has open orders, treat those as the source of truth until they fill, cancel, or expire

## Recommended Operating Pattern

For the practical day-to-day flow, read:

- [DAILY_OPERATING_PROCEDURE.md](/Users/marianojrsanchez/Desktop/Trading/Macro-Finance%20Decoupling/code/alpaca_paper_trading/DAILY_OPERATING_PROCEDURE.md)

## Troubleshooting

If you see `ModuleNotFoundError` for `alpaca.trading` or `dotenv`:

```bash
source .venv/bin/activate
pip install -r requirements.txt
```

If `rebalance` says open Alpaca orders already exist:

- do not resubmit immediately
- inspect the Alpaca website
- use `status`
- wait for fills or cancel the stale orders first

If `execution_state.json` becomes malformed:

- the loader now renames the broken file aside and starts with an empty local state
- the file can still be inspected later if needed

If the account is all cash and you want to start immediately:

- `rebalance --dry-run` should show an initial entry
- `rebalance` will submit the initial next-open orders even when the latest signal date is not month-end
