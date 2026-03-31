Run from the project root.

Setup once:
```bash
cp .env.example .env
pip install -r requirements.txt
```

Required `.env` values:
```bash
FRED_API_KEY=your_fred_key
ALPACA_API_KEY=your_alpaca_key
ALPACA_SECRET_KEY=your_alpaca_secret
ALPACA_PAPER=true
```

Main commands:
```bash
python3 -m alpaca_paper_trading.run_paper_trading --mode latest-signal
python3 -m alpaca_paper_trading.run_paper_trading --mode status
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance --dry-run
python3 -m alpaca_paper_trading.run_paper_trading --mode rebalance
python3 -m alpaca_paper_trading.run_paper_trading --mode stop-check --dry-run
python3 -m alpaca_paper_trading.run_paper_trading --mode stop-check
```

Outputs are written to `alpaca_paper_trading/outputs`.
