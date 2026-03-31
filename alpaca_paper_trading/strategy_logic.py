import math
from dataclasses import asdict, dataclass
from datetime import date
from typing import Dict, Optional

import pandas as pd

from systematic_etf_regime_strategy import CASH_ETF, DEFENSIVE_ETF, RISK_ETF, DataFetcher, SignalEngine


START_DATE = "2010-01-01"
TRADE_TICKERS = [RISK_ETF, DEFENSIVE_ETF, CASH_ETF]
LIVE_BUY_BUFFER = 1.001


@dataclass
class StrategyData:
    frame: pd.DataFrame


@dataclass
class LiveSignal:
    as_of_date: pd.Timestamp
    next_trade_date: pd.Timestamp
    signal_score: int
    extreme_risk_flag: bool
    target_spy_weight: float
    target_ief_weight: float
    target_bil_weight: float
    is_month_end_signal: bool
    spy_close: float
    ief_close: float
    bil_close: float
    vix_close: float
    curve_value: float
    spy_entry_reference_price: Optional[float]
    stop_drawdown: Optional[float]
    stop_triggered: bool
    action: str

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame([asdict(self)])


def fetch_strategy_data(fred_api_key: str, start_date: str = START_DATE, end_date: Optional[str] = None) -> StrategyData:
    end_date = end_date or date.today().isoformat()
    fetcher = DataFetcher(fred_api_key=fred_api_key, start_date=start_date, end_date=end_date)
    return StrategyData(frame=fetcher.fetch())


def use_completed_session_only(
    data: StrategyData,
    current_timestamp: pd.Timestamp,
    market_is_open: bool,
) -> StrategyData:
    frame = data.frame
    if frame.empty:
        raise ValueError("No strategy data available.")

    current_session_date = pd.Timestamp(current_timestamp).tz_localize(None).normalize()
    latest_data_date = pd.Timestamp(frame.index[-1]).normalize()

    if market_is_open and latest_data_date >= current_session_date:
        trimmed = frame.iloc[:-1].copy()
        if len(trimmed.index) < 252:
            raise ValueError("Insufficient completed-session history after dropping the in-progress trading day.")
        return StrategyData(frame=trimmed)

    return data


def build_live_signal(
    data: StrategyData,
    state: Dict[str, object],
    next_trade_date: pd.Timestamp,
) -> LiveSignal:
    frame = data.frame
    signal_date = pd.Timestamp(frame.index[-1])
    next_trade_date = pd.Timestamp(next_trade_date)

    engine = SignalEngine(warm_up_period=252)
    snapshot = engine.compute_signal_snapshot(frame, signal_date, next_trade_date)

    target_spy = float(snapshot["target_w_spy"])
    target_ief = float(snapshot["target_w_ief"])
    target_bil = float(snapshot["target_w_bil"])

    spy_reference = state.get("spy_entry_reference_price")
    stop_triggered = bool(state.get("spy_stop_triggered", False))
    if spy_reference:
        stop_drawdown = (float(snapshot["spy_close"]) / float(spy_reference)) - 1.0
    else:
        stop_drawdown = None

    if target_spy > 0:
        action = "RISK_ON"
    elif target_bil > 0:
        action = "EXTREME_DEFENSIVE"
    else:
        action = "DEFENSIVE"

    return LiveSignal(
        as_of_date=signal_date,
        next_trade_date=next_trade_date,
        signal_score=int(snapshot["signal_score"]),
        extreme_risk_flag=bool(snapshot["extreme_risk_flag"]),
        target_spy_weight=target_spy,
        target_ief_weight=target_ief,
        target_bil_weight=target_bil,
        is_month_end_signal=signal_date.month != next_trade_date.month,
        spy_close=float(snapshot["spy_close"]),
        ief_close=float(snapshot["ief_close"]),
        bil_close=float(snapshot["bil_close"]),
        vix_close=float(snapshot["vix_close"]),
        curve_value=float(snapshot["curve_value"]),
        spy_entry_reference_price=float(spy_reference) if spy_reference else None,
        stop_drawdown=stop_drawdown,
        stop_triggered=stop_triggered,
        action=action,
    )


def latest_reference_prices(data: StrategyData) -> Dict[str, float]:
    row = data.frame.iloc[-1]
    return {
        RISK_ETF: float(row["spy_close"]),
        DEFENSIVE_ETF: float(row["ief_close"]),
        CASH_ETF: float(row["bil_close"]),
    }


def compute_target_shares(
    equity: float,
    target_weights: Dict[str, float],
    reference_prices: Dict[str, float],
) -> Dict[str, int]:
    target_shares: Dict[str, int] = {}
    for ticker in TRADE_TICKERS:
        price = float(reference_prices[ticker])
        if price <= 0:
            raise ValueError(f"Invalid reference price for {ticker}: {price}")
        buffered_price = price * LIVE_BUY_BUFFER
        target_dollars = equity * float(target_weights.get(ticker, 0.0))
        target_shares[ticker] = math.floor(target_dollars / buffered_price)
    return target_shares


def compute_stop_target_weights(current_weights: Dict[str, float]) -> Dict[str, float]:
    reduced_spy = current_weights[RISK_ETF] * 0.5
    freed_weight = current_weights[RISK_ETF] - reduced_spy
    return {
        RISK_ETF: reduced_spy,
        DEFENSIVE_ETF: current_weights[DEFENSIVE_ETF] + freed_weight,
        CASH_ETF: current_weights[CASH_ETF],
    }


def signal_summary_dict(signal: LiveSignal) -> Dict[str, object]:
    return {
        "as_of_date": signal.as_of_date.date().isoformat(),
        "next_trade_date": signal.next_trade_date.date().isoformat(),
        "signal_score": signal.signal_score,
        "extreme_risk_flag": signal.extreme_risk_flag,
        "target_spy_weight": signal.target_spy_weight,
        "target_ief_weight": signal.target_ief_weight,
        "target_bil_weight": signal.target_bil_weight,
        "is_month_end_signal": signal.is_month_end_signal,
        "spy_close": signal.spy_close,
        "ief_close": signal.ief_close,
        "bil_close": signal.bil_close,
        "vix_close": signal.vix_close,
        "curve_value": signal.curve_value,
        "spy_entry_reference_price": signal.spy_entry_reference_price,
        "stop_drawdown": signal.stop_drawdown,
        "stop_triggered": signal.stop_triggered,
        "action": signal.action,
    }
