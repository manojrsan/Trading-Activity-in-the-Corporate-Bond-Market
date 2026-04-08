# Alpaca Paper Trading

This package runs the ETF regime strategy in Alpaca paper trading mode. It sits next to the backtest code and uses the same signal logic, but its execution model is intentionally more practical than the backtest.

The backtest assumes next-open execution. The current live paper-trading package instead uses `DAY` market orders so fills are much more reliable than strict opening-auction orders.

## Main Modes

- `latest-signal`: compute the most recent completed-session signal and print a concise terminal summary
- `status`: inspect Alpaca account state, current positions, local strategy state, and the latest signal snapshot
- `rebalance`: submit the current rebalance or initial entry
- `stop-check`: check whether the SPY sleeve stop-loss should trigger and, if needed, submit the stop-loss rebalance

## What The Package Does

The live paper-trading package:

- pulls market data and FRED curve data using the same strategy logic as the backtest
- computes the latest completed-session signal
- determines whether the portfolio should be risk-on, defensive, or extreme-defensive
- supports an initial entry from an all-cash account
- submits practical `DAY` market orders through Alpaca paper trading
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
- `last_stop_check.json`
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

Preview the current rebalance or initial entry:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance --dry-run
```

Submit the current rebalance or initial entry:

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

- after market close: review the signal and decide whether a rebalance or stop-loss action is needed
- during the next trading session: submit the practical `DAY` market order when you are ready to trade
- after fills: verify status and positions

This package no longer depends on opening-auction `OPG` behavior. That change was made because strict opening orders were expiring too often in paper trading.

## Rebalance Behavior

The `rebalance` command is intended for:

- the first initial entry from all cash
- month-end rebalances
- forced retries after expired or stale earlier attempts when appropriate

The runner blocks non-month-end rebalances by default unless:

- the account is still all cash and it qualifies as an initial entry
- or you pass `--force`

Use `--force` carefully. It is appropriate when:

- prior initial-entry orders expired
- you still have no positions
- you intentionally want to retry the entry

## Stop-Loss Behavior

The `stop-check` command is intended for:

- non-month-end trading days after the latest completed session
- cases where an existing SPY sleeve may have fallen 7% or more from the stored entry reference

The stop-loss:

- reduces SPY by 50% of the existing sleeve
- moves the freed weight to `IEF`
- does not reset until the next monthly rebalance or new initial-entry cycle

## Important State Behavior

The package stores local strategy state in `alpaca_paper_trading/outputs/execution_state.json`.

That state tracks things like:

- whether the SPY stop-loss has already been used in the current cycle
- the stored SPY entry reference price
- pending orders submitted by the package
- last known target weights

Important limitation:

- if orders are submitted successfully to Alpaca but the local process crashes before the state file is written, Alpaca may have trades or open orders that the local state file does not know about

That means operationally:

- do not blindly rerun `rebalance` if you already saw orders appear in Alpaca
- first run `status`
- if Alpaca already has open orders or newly filled positions, treat Alpaca as the source of truth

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

- the loader renames the broken file aside and starts with an empty local state
- the file can still be inspected later if needed

If the account is all cash and you want to start immediately:

- `rebalance --dry-run` should show an initial entry
- `rebalance` can submit that initial entry without waiting for month-end
