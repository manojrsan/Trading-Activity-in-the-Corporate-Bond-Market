# Daily Operating Procedure

This document is the practical runbook for using the ETF regime strategy in Alpaca paper trading.

Use it as an operations checklist, not as a design document.

## Daily Objective

On each trading day, you want to answer two questions:

1. What does the strategy want to do now?
2. Has Alpaca already accepted, filled, expired, canceled, or rejected anything that changes my next action?

The process is therefore split into:

- after-market-close review
- next-session execution and verification

## Important Execution Model

The current paper-trading package uses `DAY` market orders.

That means:

- it no longer depends on the opening auction
- it no longer relies on `OPG` order timing windows
- it is designed for higher fill probability in paper trading

This is intentionally more practical than the backtest’s next-open assumption.

## Standard After-Close Workflow

Run these commands after the NYSE session has closed.

Activate the environment first:

```bash
source .venv/bin/activate
```

### Step 1: Compute The Latest Signal

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode latest-signal
```

Read the summary carefully:

- `as_of_date` is the latest completed session used by the strategy
- `next_trade_date` is the next session the strategy associates with the signal
- `signal_score` is the composite regime score
- `extreme_risk_flag` overrides normal score-based allocation when true
- target weights tell you the intended allocation

### Step 2: Inspect Account And Local Strategy State

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode status
```

Check:

- account cash and equity
- current `SPY`, `IEF`, and `BIL` positions
- local `strategy_state`
- whether the script believes there are pending orders
- whether `spy_entry_reference_price` is set in `strategy_state`
- whether `spy_stop_triggered` is already true

### Step 3: Preview A Rebalance Or Initial Entry

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance --dry-run
```

Interpretation:

- if the account is all cash, this should usually show an initial entry
- if it is month-end, this shows the planned rebalance
- if it is not month-end and the account already has positions, the command may refuse unless you use `--force`

What to verify:

- target share counts look plausible
- the resulting allocation matches the displayed target weights
- there are no existing open Alpaca orders that would conflict

### Step 4: Preview A Stop-Loss Check

On non-month-end days, especially when SPY has weakened materially:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode stop-check --dry-run
```

This matters only if:

- you currently hold `SPY`
- the stored `strategy_state.spy_entry_reference_price` exists
- the stop-loss has not already been used in the current cycle

## Execution During The Next Session

Because the package now uses `DAY` market orders, you do not need to worry about the old opening-auction submission window.

Typical flow:

1. do your analysis after the close
2. review `latest-signal`, `status`, and the appropriate dry-run
3. during the next session, submit the order when you are ready

Submit a rebalance or initial entry:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance
```

Submit a stop-loss rebalance:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode stop-check
```

After submission:

- check Alpaca immediately and confirm the orders exist
- because they are `DAY` market orders, they should usually fill quickly during market hours
- after fills, run `status`

## Same-Day Verification Workflow

After submission and after expected fills:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode status
```

Check:

- whether positions now reflect the expected allocation
- whether cash changed appropriately
- whether `strategy_state.current_target_weights` matches the intended allocation
- whether `strategy_state.spy_entry_reference_price` updated correctly after a new SPY entry
- whether `strategy_state.pending_orders` is empty after reconciliation

## Initial Entry Workflow

If the account starts all cash:

1. run `latest-signal`
2. run `status`
3. run `rebalance --dry-run`
4. if the dry run looks correct, run `rebalance`
5. confirm the orders in Alpaca
6. run `status` after fills

The current system allows an initial entry even when the latest signal date is not month-end.

If a prior initial-entry attempt expired or failed and you are still all cash, you may need:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance --dry-run --force
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance --force
```

## Month-End Rebalance Workflow

At month-end after the close:

1. run `latest-signal`
2. confirm the intended target weights
3. run `status`
4. run `rebalance --dry-run`
5. if correct, run `rebalance`
6. verify the orders in Alpaca
7. run `status` after fills

## Intra-Month Stop-Loss Workflow

The stop-loss logic is one-time per rebalance cycle.

It means:

- if `SPY` falls 7% or more below the stored entry reference
- the strategy reduces the SPY sleeve by 50%
- the freed weight moves to `IEF`
- the stop-loss does not reset until the next monthly rebalance or new initial entry cycle

Practical steps:

1. after close, run `status`
2. run `stop-check --dry-run`
3. if the stop is triggered and the output looks right, run `stop-check`
4. verify the orders in Alpaca
5. run `status` after fills

## What To Do If Orders Already Exist In Alpaca

If the Alpaca website shows open orders:

- do not submit a second rebalance immediately
- treat Alpaca as the source of truth
- use `status`
- wait for fill, cancel, expiration, or rejection

Only resubmit if:

- the original orders are clearly gone
- there are no conflicting open Alpaca orders
- you know exactly why you are resubmitting

## What To Do If The Local State Looks Empty

If `strategy_state` is empty but Alpaca already shows open orders or fresh fills:

- that means the local process likely lost state after submission
- do not submit new orders immediately
- inspect Alpaca first
- then use `status` and inspect actual positions

This can happen if Alpaca accepted the orders but the local process crashed before state persistence completed.

## Common Safe Command Sequence

Most evenings:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode latest-signal
python3 -m alpaca_paper_trading.run_paper_trading --mode status
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance --dry-run
python3 -m alpaca_paper_trading.run_paper_trading --mode stop-check --dry-run
```

When you actually want to trade during the next session:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance
```

After fills:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode status
```

## When Not To Trade

Do not submit orders if:

- Alpaca already shows conflicting open orders
- you are unsure whether a prior submission already succeeded
- the dry-run output looks materially wrong
- the account has changed in a way the strategy is not expecting

## Recommended Habit

Before any paper submission:

- read the dry-run output
- read the Alpaca website
- read `status`

That three-way check will prevent most operational mistakes.
