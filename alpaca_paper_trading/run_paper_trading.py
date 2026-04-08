import argparse
import json
from datetime import date
from pathlib import Path
from typing import Dict, List

import pandas as pd

from systematic_etf_regime_strategy import CASH_ETF, DEFENSIVE_ETF, RISK_ETF

from alpaca_paper_trading.broker import AlpacaPaperBroker
from alpaca_paper_trading.config import AlpacaPaperConfig
from alpaca_paper_trading.persistence import (
    append_journal,
    append_ledger_rows,
    ensure_output_dir,
    load_state,
    save_state,
)
from alpaca_paper_trading.strategy_logic import (
    LiveSignal,
    build_live_signal,
    compute_stop_target_weights,
    compute_target_shares,
    fetch_strategy_data,
    latest_reference_prices,
    signal_summary_dict,
    use_completed_session_only,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Paper-trading runner for the ETF regime strategy on Alpaca."
    )
    parser.add_argument(
        "--mode",
        choices=["latest-signal", "status", "rebalance", "stop-check"],
        required=True,
        help="Action to perform.",
    )
    parser.add_argument("--start-date", default="2010-01-01")
    parser.add_argument("--end-date", default=date.today().isoformat())
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def write_signal_outputs(signal: LiveSignal, output_dir: Path) -> None:
    ensure_output_dir(output_dir)
    frame = signal.to_frame().copy()
    frame["as_of_date"] = pd.to_datetime(frame["as_of_date"]).dt.date
    frame["next_trade_date"] = pd.to_datetime(frame["next_trade_date"]).dt.date
    frame.to_csv(output_dir / "latest_signal.csv", index=False)
    with (output_dir / "latest_signal.json").open("w", encoding="utf-8") as handle:
        json.dump(signal_summary_dict(signal), handle, indent=2)


def write_snapshot(payload: Dict[str, object], output_dir: Path, filename: str) -> None:
    ensure_output_dir(output_dir)
    with (output_dir / filename).open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, default=str)


def format_order(order: object) -> Dict[str, object]:
    return {
        "id": getattr(order, "id", None),
        "client_order_id": getattr(order, "client_order_id", None),
        "symbol": getattr(order, "symbol", None),
        "side": str(getattr(order, "side", "")),
        "qty": getattr(order, "qty", None),
        "filled_qty": getattr(order, "filled_qty", None),
        "filled_avg_price": getattr(order, "filled_avg_price", None),
        "status": str(getattr(order, "status", "")),
        "submitted_at": getattr(order, "submitted_at", None),
        "filled_at": getattr(order, "filled_at", None),
    }


def build_ledger_rows(
    event: str,
    signal: LiveSignal,
    orders: List[Dict[str, object]],
    dry_run: bool,
) -> List[Dict[str, object]]:
    rows: List[Dict[str, object]] = []
    for order in orders:
        rows.append(
            {
                "recorded_at": pd.Timestamp.now("UTC").isoformat(),
                "event": event,
                "dry_run": dry_run,
                "signal_date": signal.as_of_date.date().isoformat(),
                "next_trade_date": signal.next_trade_date.date().isoformat(),
                "signal_score": signal.signal_score,
                "extreme_risk_flag": signal.extreme_risk_flag,
                "action": signal.action,
                "symbol": order.get("symbol"),
                "side": order.get("side"),
                "qty": order.get("qty"),
                "filled_qty": order.get("filled_qty"),
                "filled_avg_price": order.get("filled_avg_price"),
                "status": order.get("status"),
                "client_order_id": order.get("client_order_id"),
            }
        )
    return rows


def compute_current_weights(account_equity: float, positions: Dict[str, object]) -> Dict[str, float]:
    market_values = {
        RISK_ETF: float(getattr(positions.get(RISK_ETF), "market_value", 0.0)) if positions.get(RISK_ETF) else 0.0,
        DEFENSIVE_ETF: float(getattr(positions.get(DEFENSIVE_ETF), "market_value", 0.0)) if positions.get(DEFENSIVE_ETF) else 0.0,
        CASH_ETF: float(getattr(positions.get(CASH_ETF), "market_value", 0.0)) if positions.get(CASH_ETF) else 0.0,
    }
    return {
        ticker: (market_values[ticker] / account_equity) if account_equity else 0.0
        for ticker in [RISK_ETF, DEFENSIVE_ETF, CASH_ETF]
    }


def reconcile_pending_orders(
    broker: AlpacaPaperBroker,
    state: Dict[str, object],
    signal: LiveSignal,
) -> Dict[str, object]:
    pending_orders = state.get("pending_orders", [])
    if not pending_orders:
        return state

    statuses = []
    for item in pending_orders:
        order = broker.get_order_by_id(item["order_id"])
        normalized_status = broker._normalize_status(order.status)
        statuses.append(
            {
                "ticker": item["ticker"],
                "status": normalized_status,
                "filled_avg_price": float(order.filled_avg_price) if order.filled_avg_price else None,
            }
        )

    if not all(item["status"] in {"filled", "canceled", "expired", "rejected"} for item in statuses):
        state["pending_orders_status"] = statuses
        return state

    pending_meta = state.get("pending_meta", {})
    pending_type = pending_meta.get("pending_type")
    target_weights = pending_meta.get("target_weights", {})
    spy_fill = next((item["filled_avg_price"] for item in statuses if item["ticker"] == RISK_ETF and item["filled_avg_price"]), None)

    if pending_type in {"INITIAL_ENTRY", "MONTHLY_REBALANCE"}:
        state["spy_stop_triggered"] = False
        state["current_target_weights"] = target_weights
        state["last_rebalance_signal_date"] = pending_meta.get("signal_date")
        state["spy_entry_reference_price"] = spy_fill if float(target_weights.get(RISK_ETF, 0.0)) > 0 else None
        if state["spy_entry_reference_price"] is None and float(target_weights.get(RISK_ETF, 0.0)) > 0:
            state["spy_entry_reference_price"] = signal.spy_close
    elif pending_type == "STOP_LOSS":
        state["spy_stop_triggered"] = True
        state["current_target_weights"] = target_weights

    state["pending_orders"] = []
    state["pending_meta"] = {}
    state["pending_orders_status"] = statuses
    return state


def build_runtime_context(args: argparse.Namespace) -> Dict[str, object]:
    config = AlpacaPaperConfig.from_env(args.env_file)
    output_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir else config.output_dir.resolve()
    ensure_output_dir(output_dir)

    broker = AlpacaPaperBroker(config.api_key, config.secret_key, paper=config.paper)
    account = broker.get_account_snapshot()
    positions = broker.get_positions()
    clock = broker.get_market_clock()
    state = load_state(output_dir)
    next_trade_date = pd.Timestamp(clock.next_open).tz_localize(None).normalize()

    data = fetch_strategy_data(
        fred_api_key=config.fred_api_key,
        start_date=args.start_date,
        end_date=args.end_date,
    )
    data = use_completed_session_only(
        data=data,
        current_timestamp=pd.Timestamp(clock.timestamp),
        market_is_open=clock.is_open,
    )
    signal = build_live_signal(data=data, state=state, next_trade_date=next_trade_date)
    state = reconcile_pending_orders(broker, state, signal)
    save_state(output_dir, state)
    reference_prices = latest_reference_prices(data)

    write_signal_outputs(signal, output_dir)
    return {
        "config": config,
        "output_dir": output_dir,
        "broker": broker,
        "account": account,
        "positions": positions,
        "clock": clock,
        "state": state,
        "data": data,
        "signal": signal,
        "reference_prices": reference_prices,
    }


def latest_signal_terminal_summary(signal: LiveSignal, positions: Dict[str, object], account: object, state: Dict[str, object]) -> str:
    holdings = {
        RISK_ETF: float(getattr(positions.get(RISK_ETF), "qty", 0.0)) if positions.get(RISK_ETF) else 0.0,
        DEFENSIVE_ETF: float(getattr(positions.get(DEFENSIVE_ETF), "qty", 0.0)) if positions.get(DEFENSIVE_ETF) else 0.0,
        CASH_ETF: float(getattr(positions.get(CASH_ETF), "qty", 0.0)) if positions.get(CASH_ETF) else 0.0,
    }
    lines = [
        f"As of {signal.as_of_date.date()}",
        f"Next trading day: {signal.next_trade_date.date()}",
        f"Signal score: {signal.signal_score} | Extreme risk: {signal.extreme_risk_flag}",
        f"Target weights: SPY {signal.target_spy_weight:.0%}, IEF {signal.target_ief_weight:.0%}, BIL {signal.target_bil_weight:.0%}",
        f"Action: {signal.action}",
        f"Account equity: {float(account.equity):,.2f}",
        f"Holdings: SPY {holdings[RISK_ETF]:.4f}, IEF {holdings[DEFENSIVE_ETF]:.4f}, BIL {holdings[CASH_ETF]:.4f}",
    ]
    if state.get("spy_entry_reference_price") is not None:
        lines.append(
            f"SPY entry reference: {float(state['spy_entry_reference_price']):.2f} | Stop used: {bool(state.get('spy_stop_triggered', False))}"
        )
    return "\n".join(lines)


def execute_rebalance(ctx: Dict[str, object], args: argparse.Namespace) -> Dict[str, object]:
    broker = ctx["broker"]
    account = ctx["account"]
    positions = ctx["positions"]
    output_dir = ctx["output_dir"]
    signal = ctx["signal"]
    reference_prices = ctx["reference_prices"]
    state = ctx["state"]

    has_positions = any(float(getattr(positions.get(ticker), "qty", 0.0)) > 0 for ticker in [RISK_ETF, DEFENSIVE_ETF, CASH_ETF])
    initial_entry = not has_positions and not state.get("pending_orders")

    if not initial_entry and not signal.is_month_end_signal and not args.force:
        raise ValueError(
            f"Rebalance not due. Latest completed signal date {signal.as_of_date.date()} is not a month-end signal. Pass --force to override."
        )

    target_weights = {
        RISK_ETF: signal.target_spy_weight,
        DEFENSIVE_ETF: signal.target_ief_weight,
        CASH_ETF: signal.target_bil_weight,
    }
    target_shares = compute_target_shares(float(account.equity), target_weights, reference_prices)

    if args.dry_run:
        orders = [
            {
                "symbol": ticker,
                "side": "buy" if qty > int(round(getattr(positions.get(ticker), "qty", 0.0))) else "sell_or_hold",
                "qty": qty,
                "filled_qty": None,
                "filled_avg_price": None,
                "status": "dry_run",
                "client_order_id": None,
            }
            for ticker, qty in target_shares.items()
        ]
    else:
        execution_tag = f"{'initial' if initial_entry else 'rebalance'}-{signal.next_trade_date.strftime('%Y%m%d')}"
        submitted = broker.rebalance_to_target_shares(
            target_shares=target_shares,
            reference_prices=reference_prices,
            execution_tag=execution_tag,
        )
        orders = [format_order(order) for order in submitted]
        state["pending_orders"] = [{"ticker": order["symbol"], "order_id": str(order["id"])} for order in orders]
        state["pending_meta"] = {
            "pending_type": "INITIAL_ENTRY" if initial_entry else "MONTHLY_REBALANCE",
            "signal_date": signal.as_of_date.date().isoformat(),
            "target_weights": target_weights,
        }
        save_state(output_dir, state)

    payload = {
        "event": "rebalance",
        "dry_run": args.dry_run,
        "initial_entry": initial_entry,
        "signal": signal_summary_dict(signal),
        "target_shares": target_shares,
        "orders": orders,
    }
    append_journal(output_dir, payload)
    append_ledger_rows(output_dir, build_ledger_rows("rebalance", signal, orders, args.dry_run))
    write_snapshot(payload, output_dir, "last_rebalance.json")
    return payload


def execute_stop_check(ctx: Dict[str, object], args: argparse.Namespace) -> Dict[str, object]:
    broker = ctx["broker"]
    account = ctx["account"]
    positions = ctx["positions"]
    output_dir = ctx["output_dir"]
    signal = ctx["signal"]
    reference_prices = ctx["reference_prices"]
    state = ctx["state"]

    spy_position = positions.get(RISK_ETF)
    spy_reference = state.get("spy_entry_reference_price")
    stop_used = bool(state.get("spy_stop_triggered", False))

    if not spy_position or float(spy_position.qty) <= 0 or spy_reference is None:
        payload = {"event": "stop_check", "dry_run": args.dry_run, "triggered": False, "reason": "no_spy_position"}
        append_journal(output_dir, payload)
        return payload

    drawdown = (signal.spy_close / float(spy_reference)) - 1.0
    if drawdown > -0.07 or stop_used:
        payload = {
            "event": "stop_check",
            "dry_run": args.dry_run,
            "triggered": False,
            "drawdown": drawdown,
            "stop_triggered": stop_used,
        }
        append_journal(output_dir, payload)
        return payload

    current_weights = compute_current_weights(float(account.equity), positions)
    stop_target_weights = compute_stop_target_weights(current_weights)
    target_shares = compute_target_shares(float(account.equity), stop_target_weights, reference_prices)

    if args.dry_run:
        orders = [
            {
                "symbol": ticker,
                "side": "buy" if qty > int(round(getattr(positions.get(ticker), "qty", 0.0))) else "sell_or_hold",
                "qty": qty,
                "filled_qty": None,
                "filled_avg_price": None,
                "status": "dry_run",
                "client_order_id": None,
            }
            for ticker, qty in target_shares.items()
        ]
    else:
        execution_tag = f"stop-{signal.next_trade_date.strftime('%Y%m%d')}"
        submitted = broker.rebalance_to_target_shares(
            target_shares=target_shares,
            reference_prices=reference_prices,
            execution_tag=execution_tag,
        )
        orders = [format_order(order) for order in submitted]
        state["pending_orders"] = [{"ticker": order["symbol"], "order_id": str(order["id"])} for order in orders]
        state["pending_meta"] = {
            "pending_type": "STOP_LOSS",
            "signal_date": signal.as_of_date.date().isoformat(),
            "target_weights": stop_target_weights,
        }
        save_state(output_dir, state)

    payload = {
        "event": "stop_check",
        "dry_run": args.dry_run,
        "triggered": True,
        "drawdown": drawdown,
        "target_shares": target_shares,
        "orders": orders,
    }
    append_journal(output_dir, payload)
    append_ledger_rows(output_dir, build_ledger_rows("stop_check", signal, orders, args.dry_run))
    write_snapshot(payload, output_dir, "last_stop_check.json")
    return payload


def execute_mode(args: argparse.Namespace) -> Dict[str, object]:
    ctx = build_runtime_context(args)
    output_dir = ctx["output_dir"]
    signal = ctx["signal"]
    account = ctx["account"]
    positions = ctx["positions"]
    state = ctx["state"]

    if args.mode == "latest-signal":
        payload = {
            "event": "latest_signal",
            "dry_run": args.dry_run,
            "signal": signal_summary_dict(signal),
        }
        append_journal(output_dir, payload)
        print(latest_signal_terminal_summary(signal, positions, account, state))
        return payload

    if args.mode == "status":
        payload = {
            "event": "status",
            "dry_run": args.dry_run,
            "account": {
                "equity": account.equity,
                "cash": account.cash,
                "buying_power": account.buying_power,
            },
            "positions": {
                symbol: {
                    "qty": position.qty,
                    "avg_entry_price": position.avg_entry_price,
                    "market_value": position.market_value,
                }
                for symbol, position in positions.items()
                if symbol in [RISK_ETF, DEFENSIVE_ETF, CASH_ETF]
            },
            "strategy_state": state,
            "signal": signal_summary_dict(signal),
        }
        write_snapshot(payload, output_dir, "status_snapshot.json")
        print(json.dumps(payload, indent=2, default=str))
        return payload

    if args.mode == "rebalance":
        payload = execute_rebalance(ctx, args)
        print(json.dumps(payload, indent=2, default=str))
        return payload

    if args.mode == "stop-check":
        payload = execute_stop_check(ctx, args)
        print(json.dumps(payload, indent=2, default=str))
        return payload

    raise ValueError(f"Unsupported mode: {args.mode}")


def main() -> None:
    args = parse_args()
    execute_mode(args)


if __name__ == "__main__":
    main()
