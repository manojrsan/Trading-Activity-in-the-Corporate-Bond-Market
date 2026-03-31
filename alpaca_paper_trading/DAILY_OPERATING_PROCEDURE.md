After the market close on a normal trading day:

1. Check the latest signal:
```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode latest-signal
```

2. Check account and strategy state:
```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode status
```

3. If the latest completed session is a month-end signal, or if the account is still all cash and you want the initial entry, preview the rebalance:
```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance --dry-run
```

4. Submit the paper rebalance for the next open:
```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance
```

5. On non-month-end days, check whether the SPY stop-loss should trigger:
```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode stop-check --dry-run
python3 -m alpaca_paper_trading.run_paper_trading --mode stop-check
```
