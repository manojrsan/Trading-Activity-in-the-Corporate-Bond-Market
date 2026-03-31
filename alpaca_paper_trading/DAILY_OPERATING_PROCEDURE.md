# Daily Operating Procedure

This document is the practical runbook for using the ETF regime strategy in Alpaca paper trading.

Use it as an operations checklist, not as a design document.

## Daily Objective

On each trading day, you want to answer two questions:

1. What does the strategy want to do next?
2. Has anything already been submitted or filled in Alpaca that changes what I should do now?

The process is therefore split into:

- after-market-close review
- next-morning verification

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
- `next_trade_date` is the next session open that orders would target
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
- whether `spy_entry_reference_price` is set
- whether `spy_stop_triggered` is already true

### Step 3: Preview A Rebalance Or Initial Entry

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance --dry-run
```

Interpretation:

- if the account is all cash, this should usually show an initial entry
- if it is month-end, this shows the next-open rebalance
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
- the local state has a `spy_entry_reference_price`
- the stop-loss has not already been used in the current cycle

### Step 5: Submit Orders Only If Needed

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
- do not rerun the same submission command unless you are certain the orders were not accepted

## Next-Morning Workflow

The next trading morning, the goal is verification, not resubmission.

Run:

```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode status
```

Check:

- whether open orders are still pending before the opening auction
- whether positions and cash changed after the open
- whether the strategy state still makes sense after fills

Normally, you should not run `rebalance` again in the morning if you already submitted the orders the prior evening.

## Initial Entry Workflow

If the account starts all cash:

1. run `latest-signal`
2. run `status`
3. run `rebalance --dry-run`
4. if the dry run looks correct, run `rebalance`
5. check Alpaca for open orders
6. the next morning, run `status`

The current system allows an initial entry even when the latest signal date is not month-end.

## Month-End Rebalance Workflow

At month-end after the close:

1. run `latest-signal`
2. confirm the `next_trade_date`
3. run `status`
4. run `rebalance --dry-run`
5. if correct, run `rebalance`
6. verify the orders in Alpaca
7. the next morning, run `status`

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
5. next morning, run `status`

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

If `strategy_state` is empty but Alpaca already shows open orders:

- that means the local process likely lost state after submission
- do not submit new orders immediately
- wait until the current open orders resolve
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

Most mornings:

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

Before any live paper submission:

- read the dry-run output
- read the Alpaca website
- read `status`

That three-way check will prevent most operational mistakes.
