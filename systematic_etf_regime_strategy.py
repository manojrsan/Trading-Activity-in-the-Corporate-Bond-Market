from __future__ import annotations

import argparse
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd


RISK_ETF = "SPY"
DEFENSIVE_ETF = "IEF"
CASH_ETF = "BIL"
STRESS_SERIES = "^VIX"
CURVE_SERIES = "T10Y3M"


def load_env_file(env_path: str | Path = ".env") -> None:
    env_file = Path(env_path)
    if not env_file.exists():
        return

    for raw_line in env_file.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = value


class DataFetcher:
    def __init__(self, fred_api_key: str, start_date: str, end_date: str):
        self.fred_api_key = fred_api_key
        self.start_date = pd.Timestamp(start_date)
        self.end_date = pd.Timestamp(end_date)

    def fetch(self) -> pd.DataFrame:
        price_frames = {
            RISK_ETF: self._download_yahoo_ticker(RISK_ETF),
            DEFENSIVE_ETF: self._download_yahoo_ticker(DEFENSIVE_ETF),
            CASH_ETF: self._download_yahoo_ticker(CASH_ETF),
            STRESS_SERIES: self._download_yahoo_ticker(STRESS_SERIES),
        }

        trading_index = self._build_common_trading_index(price_frames)
        data = pd.DataFrame(index=trading_index)

        for ticker, frame in price_frames.items():
            if ticker == STRESS_SERIES:
                data["vix_close"] = frame["adj_close"].reindex(trading_index)
                continue

            lower = ticker.lower()
            data[f"{lower}_close"] = frame["adj_close"].reindex(trading_index)
            data[f"{lower}_open"] = frame["adj_open"].reindex(trading_index)

        curve = self._download_fred_series(CURVE_SERIES)
        data["curve_value"] = curve.reindex(trading_index).ffill()

        if data.isna().any().any():
            missing_columns = data.columns[data.isna().any()].tolist()
            raise ValueError(f"Missing aligned data after forward fill: {missing_columns}")

        month_end_dates = self._build_month_end_dates(trading_index)
        data["is_month_end"] = data.index.isin(month_end_dates)
        data["next_open_date"] = pd.NaT
        for month_end_date, next_open_date in self._build_next_open_dates(trading_index).items():
            data.loc[month_end_date, "next_open_date"] = next_open_date

        return data

    def _download_yahoo_ticker(self, ticker: str) -> pd.DataFrame:
        import yfinance as yf

        frame = yf.download(
            ticker,
            start=self.start_date.strftime("%Y-%m-%d"),
            end=(self.end_date + pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
            auto_adjust=False,
            progress=False,
        )
        if frame.empty:
            raise ValueError(f"No Yahoo Finance data returned for {ticker}")

        if isinstance(frame.columns, pd.MultiIndex):
            frame.columns = frame.columns.get_level_values(0)
        frame = frame.rename(columns=str.lower)
        close_col = "adj close" if "adj close" in frame.columns else "close"
        frame["adj_close"] = frame[close_col].astype(float)
        frame["adj_open"] = np.where(
            frame["close"].astype(float) != 0,
            frame["open"].astype(float) * (frame["adj_close"] / frame["close"].astype(float)),
            frame["open"].astype(float),
        )
        frame.index = pd.to_datetime(frame.index).tz_localize(None)
        return frame[["adj_open", "adj_close"]]

    def _download_fred_series(self, series_id: str) -> pd.Series:
        from fredapi import Fred

        fred = Fred(api_key=self.fred_api_key)
        series = fred.get_series(
            series_id,
            observation_start=self.start_date.strftime("%Y-%m-%d"),
            observation_end=self.end_date.strftime("%Y-%m-%d"),
        )
        if series.empty:
            raise ValueError(f"No FRED data returned for {series_id}")
        series.index = pd.to_datetime(series.index).tz_localize(None)
        return series.astype(float).sort_index()

    @staticmethod
    def _build_common_trading_index(price_frames: Dict[str, pd.DataFrame]) -> pd.DatetimeIndex:
        common_index = None
        for frame in price_frames.values():
            common_index = frame.index if common_index is None else common_index.intersection(frame.index)
        if common_index is None or len(common_index) == 0:
            raise ValueError("No overlapping trading dates found across required Yahoo Finance series.")
        return common_index.sort_values()

    @staticmethod
    def _build_month_end_dates(trading_index: pd.DatetimeIndex) -> pd.DatetimeIndex:
        series = pd.Series(trading_index, index=trading_index)
        return pd.DatetimeIndex(series.groupby(series.index.to_period("M")).last().tolist())

    @staticmethod
    def _build_next_open_dates(trading_index: pd.DatetimeIndex) -> Dict[pd.Timestamp, pd.Timestamp]:
        next_open_dates: Dict[pd.Timestamp, pd.Timestamp] = {}
        for idx, date in enumerate(trading_index[:-1]):
            if trading_index[idx + 1].month != date.month:
                next_open_dates[date] = trading_index[idx + 1]
        return next_open_dates


class SignalEngine:
    def __init__(self, warm_up_period: int = 252):
        self.warm_up_period = warm_up_period

    def _prepare_indicators(self, data: pd.DataFrame) -> pd.DataFrame:
        enriched = data.copy()
        enriched["spy_ma_10m"] = enriched["spy_close"].rolling(210, min_periods=210).mean()
        enriched["spy_ma_12m"] = enriched["spy_close"].rolling(252, min_periods=252).mean()
        enriched["ief_ma_10m"] = enriched["ief_close"].rolling(210, min_periods=210).mean()
        enriched["vix_median_6m"] = enriched["vix_close"].rolling(126, min_periods=126).median()
        enriched["vix_pctl_90_252d"] = enriched["vix_close"].rolling(252, min_periods=252).quantile(0.9)
        return enriched

    def compute_signal_snapshot(
        self,
        data: pd.DataFrame,
        signal_date: pd.Timestamp,
        next_open_date: Optional[pd.Timestamp] = None,
    ) -> pd.Series:
        enriched = self._prepare_indicators(data)
        signal_date = pd.Timestamp(signal_date)
        if signal_date not in enriched.index:
            raise ValueError(f"Signal date {signal_date.date()} is not present in the aligned dataset.")

        trading_day_number = int(enriched.index.get_loc(signal_date))
        if trading_day_number < self.warm_up_period:
            raise ValueError(
                f"Signal date {signal_date.date()} does not satisfy the {self.warm_up_period}-day warm-up period."
            )

        row = enriched.loc[signal_date].copy()
        row["component_signal_1"] = int(row["spy_close"] > row["spy_ma_10m"])
        row["component_signal_2"] = int(row["ief_close"] > row["ief_ma_10m"])
        row["component_signal_3"] = int(row["vix_close"] < row["vix_median_6m"])
        row["component_signal_4"] = int(row["curve_value"] > 0)
        row["signal_score"] = int(
            row["component_signal_1"] + row["component_signal_2"] + row["component_signal_3"] + row["component_signal_4"]
        )

        weights = self._score_to_weights(int(row["signal_score"]))
        row["target_w_spy"] = weights["target_w_spy"]
        row["target_w_ief"] = weights["target_w_ief"]
        row["target_w_bil"] = weights["target_w_bil"]
        row["extreme_risk_flag"] = bool(
            (row["spy_close"] < row["spy_ma_12m"]) and (row["vix_close"] > row["vix_pctl_90_252d"])
        )
        if row["extreme_risk_flag"]:
            row["target_w_spy"] = 0.0
            row["target_w_ief"] = 0.5
            row["target_w_bil"] = 0.5
        row["next_open_date"] = pd.Timestamp(next_open_date) if next_open_date is not None else pd.NaT
        return row

    def generate(self, data: pd.DataFrame) -> pd.DataFrame:
        enriched = self._prepare_indicators(data)

        month_end = enriched[enriched["is_month_end"]].copy()
        trading_day_number = np.arange(len(enriched))
        month_end["trading_day_number"] = trading_day_number[enriched["is_month_end"].to_numpy()]
        month_end = month_end[month_end["trading_day_number"] >= self.warm_up_period].copy()

        month_end["component_signal_1"] = (month_end["spy_close"] > month_end["spy_ma_10m"]).astype(int)
        month_end["component_signal_2"] = (month_end["ief_close"] > month_end["ief_ma_10m"]).astype(int)
        month_end["component_signal_3"] = (month_end["vix_close"] < month_end["vix_median_6m"]).astype(int)
        month_end["component_signal_4"] = (month_end["curve_value"] > 0).astype(int)
        month_end["signal_score"] = month_end[
            ["component_signal_1", "component_signal_2", "component_signal_3", "component_signal_4"]
        ].sum(axis=1)

        weights = month_end["signal_score"].apply(self._score_to_weights).apply(pd.Series)
        weights.columns = ["target_w_spy", "target_w_ief", "target_w_bil"]
        month_end = pd.concat([month_end, weights], axis=1)

        month_end["extreme_risk_flag"] = (
            (month_end["spy_close"] < month_end["spy_ma_12m"])
            & (month_end["vix_close"] > month_end["vix_pctl_90_252d"])
        )

        extreme_mask = month_end["extreme_risk_flag"]
        month_end.loc[extreme_mask, "target_w_spy"] = 0.0
        month_end.loc[extreme_mask, "target_w_ief"] = 0.5
        month_end.loc[extreme_mask, "target_w_bil"] = 0.5

        report = month_end[
            [
                "component_signal_1",
                "component_signal_2",
                "component_signal_3",
                "component_signal_4",
                "signal_score",
                "extreme_risk_flag",
                "target_w_spy",
                "target_w_ief",
                "target_w_bil",
                "next_open_date",
            ]
        ].copy()
        report = report[report["next_open_date"].notna()].copy()
        report.index.name = "month_end_date"
        return report

    @staticmethod
    def _score_to_weights(score: int) -> Dict[str, float]:
        mapping = {
            4: {"target_w_spy": 1.0, "target_w_ief": 0.0, "target_w_bil": 0.0},
            3: {"target_w_spy": 0.75, "target_w_ief": 0.25, "target_w_bil": 0.0},
            2: {"target_w_spy": 0.50, "target_w_ief": 0.50, "target_w_bil": 0.0},
            1: {"target_w_spy": 0.25, "target_w_ief": 0.75, "target_w_bil": 0.0},
            0: {"target_w_spy": 0.00, "target_w_ief": 1.00, "target_w_bil": 0.0},
        }
        return mapping[int(score)]


@dataclass
class TradeInstruction:
    date: pd.Timestamp
    reason: str
    target_weights: Dict[str, float]
    stop_loss: bool = False


class Portfolio:
    def __init__(self, initial_capital: float, transaction_cost_bps: float, slippage_bps: float):
        self.initial_capital = float(initial_capital)
        self.transaction_cost_bps = float(transaction_cost_bps)
        self.slippage_bps = float(slippage_bps)
        self.cash = float(initial_capital)
        self.positions = {RISK_ETF: 0.0, DEFENSIVE_ETF: 0.0, CASH_ETF: 0.0}
        self.trade_log: List[Dict[str, object]] = []
        self.spy_entry_reference_price: Optional[float] = None
        self.spy_stop_triggered = False
        self.current_target_weights = {RISK_ETF: 0.0, DEFENSIVE_ETF: 1.0, CASH_ETF: 0.0}

    def total_value(self, prices: Dict[str, float]) -> float:
        return self.cash + sum(self.positions[ticker] * prices[ticker] for ticker in self.positions)

    def current_weights(self, prices: Dict[str, float]) -> Dict[str, float]:
        total = self.total_value(prices)
        if total <= 0:
            return {ticker: 0.0 for ticker in self.positions}
        return {
            ticker: (self.positions[ticker] * prices[ticker]) / total
            for ticker in self.positions
        }

    def apply_trade_instruction(self, instruction: TradeInstruction, open_prices: Dict[str, float]) -> None:
        if instruction.reason == "INITIAL_DEFENSIVE":
            self.spy_stop_triggered = False
        elif not instruction.stop_loss:
            self.spy_stop_triggered = False

        self._rebalance_to_weights(
            date=instruction.date,
            target_weights=instruction.target_weights,
            open_prices=open_prices,
            reason=instruction.reason,
        )

        self.current_target_weights = instruction.target_weights.copy()

        if not instruction.stop_loss:
            target_spy = instruction.target_weights[RISK_ETF]
            self.spy_entry_reference_price = open_prices[RISK_ETF] if target_spy > 0 else None

        if instruction.stop_loss:
            self.spy_stop_triggered = True

    def _rebalance_to_weights(
        self,
        date: pd.Timestamp,
        target_weights: Dict[str, float],
        open_prices: Dict[str, float],
        reason: str,
    ) -> None:
        portfolio_value = self.total_value(open_prices)
        current_values = {ticker: self.positions[ticker] * open_prices[ticker] for ticker in self.positions}
        target_values = {ticker: target_weights[ticker] * portfolio_value for ticker in self.positions}
        deltas = {ticker: target_values[ticker] - current_values[ticker] for ticker in self.positions}

        for ticker, delta in sorted(deltas.items(), key=lambda item: item[1]):
            if delta < -1e-8:
                self._execute_trade(
                    date=date,
                    ticker=ticker,
                    notional=abs(delta),
                    open_price=open_prices[ticker],
                    is_buy=False,
                    reason=reason,
                    target_weight=target_weights[ticker],
                )

        for ticker, delta in sorted(deltas.items(), key=lambda item: item[1], reverse=True):
            if delta > 1e-8:
                self._execute_trade(
                    date=date,
                    ticker=ticker,
                    notional=delta,
                    open_price=open_prices[ticker],
                    is_buy=True,
                    reason=reason,
                    target_weight=target_weights[ticker],
                )

    def _execute_trade(
        self,
        date: pd.Timestamp,
        ticker: str,
        notional: float,
        open_price: float,
        is_buy: bool,
        reason: str,
        target_weight: float,
    ) -> None:
        if notional <= 0 or open_price <= 0:
            return

        slip_multiplier = 1 + (self.slippage_bps / 10000.0) if is_buy else 1 - (self.slippage_bps / 10000.0)
        execution_price = open_price * slip_multiplier
        cost_rate = self.transaction_cost_bps / 10000.0

        if is_buy:
            shares = notional / execution_price
            trade_cost = notional * cost_rate
            total_cash_needed = notional + trade_cost
            if total_cash_needed > self.cash:
                notional = self.cash / (1 + cost_rate)
                shares = notional / execution_price
                trade_cost = notional * cost_rate
                total_cash_needed = notional + trade_cost
            self.cash -= total_cash_needed
            self.positions[ticker] += shares
            action = f"BUY_{reason}"
        else:
            shares = min(notional / execution_price, self.positions[ticker])
            if shares <= 0:
                return
            actual_notional = shares * execution_price
            trade_cost = actual_notional * cost_rate
            self.cash += actual_notional - trade_cost
            self.positions[ticker] -= shares
            notional = actual_notional
            action = f"SELL_{reason}"

        self.trade_log.append(
            {
                "date": pd.Timestamp(date).strftime("%Y-%m-%d"),
                "action": action,
                "ticker": ticker,
                "shares_or_weight": shares if is_buy else -shares,
                "execution_price": execution_price,
                "cost_bps": self.transaction_cost_bps,
                "slippage_bps": self.slippage_bps,
                "target_weight": target_weight,
                "notional": notional,
            }
        )


class Backtester:
    def __init__(
        self,
        data: pd.DataFrame,
        signal_report: pd.DataFrame,
        initial_capital: float,
        transaction_cost_bps: float,
        slippage_bps: float,
        warm_up_period: int = 252,
    ):
        self.data = data.copy()
        self.signal_report = signal_report.copy()
        self.warm_up_period = warm_up_period
        self.portfolio = Portfolio(initial_capital, transaction_cost_bps, slippage_bps)
        self.equity_curve: Optional[pd.DataFrame] = None
        self.results: Optional[Dict[str, pd.DataFrame]] = None

    def run(self) -> Dict[str, pd.DataFrame]:
        scheduled_trades: Dict[pd.Timestamp, List[TradeInstruction]] = {}

        first_date = self.data.index[0]
        scheduled_trades.setdefault(first_date, []).append(
            TradeInstruction(
                date=first_date,
                reason="INITIAL_DEFENSIVE",
                target_weights={RISK_ETF: 0.0, DEFENSIVE_ETF: 1.0, CASH_ETF: 0.0},
            )
        )

        for month_end_date, row in self.signal_report.iterrows():
            next_open_date = pd.Timestamp(row["next_open_date"])
            scheduled_trades.setdefault(next_open_date, []).append(
                TradeInstruction(
                    date=next_open_date,
                    reason="MONTHLY_REBALANCE",
                    target_weights={
                        RISK_ETF: float(row["target_w_spy"]),
                        DEFENSIVE_ETF: float(row["target_w_ief"]),
                        CASH_ETF: float(row["target_w_bil"]),
                    },
                )
            )

        equity_rows: List[Dict[str, object]] = []
        trading_index = self.data.index

        for idx, date in enumerate(trading_index):
            row = self.data.loc[date]
            open_prices = {
                RISK_ETF: float(row["spy_open"]),
                DEFENSIVE_ETF: float(row["ief_open"]),
                CASH_ETF: float(row["bil_open"]),
            }
            close_prices = {
                RISK_ETF: float(row["spy_close"]),
                DEFENSIVE_ETF: float(row["ief_close"]),
                CASH_ETF: float(row["bil_close"]),
            }

            for instruction in scheduled_trades.pop(date, []):
                self.portfolio.apply_trade_instruction(instruction, open_prices)

            if idx < len(trading_index) - 1:
                next_date = trading_index[idx + 1]
                next_month_end = self._next_month_end_for_date(date)
                in_rebalance_window = next_month_end is not None and date < next_month_end

                if (
                    in_rebalance_window
                    and not self.portfolio.spy_stop_triggered
                    and self.portfolio.spy_entry_reference_price is not None
                    and self.portfolio.positions[RISK_ETF] > 0
                ):
                    drawdown = (close_prices[RISK_ETF] / self.portfolio.spy_entry_reference_price) - 1.0
                    if drawdown <= -0.07:
                        current_weights = self.portfolio.current_weights(close_prices)
                        stop_target = current_weights.copy()
                        reduced_spy = current_weights[RISK_ETF] * 0.5
                        freed_weight = current_weights[RISK_ETF] - reduced_spy
                        stop_target[RISK_ETF] = reduced_spy
                        stop_target[DEFENSIVE_ETF] = current_weights[DEFENSIVE_ETF] + freed_weight
                        stop_target[CASH_ETF] = current_weights[CASH_ETF]
                        scheduled_trades.setdefault(next_date, []).append(
                            TradeInstruction(
                                date=next_date,
                                reason="STOP_LOSS",
                                target_weights=stop_target,
                                stop_loss=True,
                            )
                        )
                        self.portfolio.spy_stop_triggered = True

            portfolio_value = self.portfolio.total_value(close_prices)
            equity_rows.append({"date": date, "portfolio_value": portfolio_value})

        equity_curve = pd.DataFrame(equity_rows).set_index("date")
        equity_curve["daily_return"] = equity_curve["portfolio_value"].pct_change().fillna(0.0)
        self.equity_curve = equity_curve

        trade_log = pd.DataFrame(self.portfolio.trade_log)
        if trade_log.empty:
            trade_log = pd.DataFrame(
                columns=["date", "action", "ticker", "shares_or_weight", "execution_price", "cost_bps", "slippage_bps"]
            )
        else:
            trade_log = trade_log[
                ["date", "action", "ticker", "shares_or_weight", "execution_price", "cost_bps", "slippage_bps"]
            ]

        signal_output = self.signal_report.reset_index()[
            [
                "month_end_date",
                "component_signal_1",
                "component_signal_2",
                "component_signal_3",
                "component_signal_4",
                "signal_score",
                "extreme_risk_flag",
                "target_w_spy",
                "target_w_ief",
                "target_w_bil",
            ]
        ]

        performance_summary = pd.DataFrame([self._build_performance_summary(equity_curve)])
        self.results = {
            "equity_curve": equity_curve.reset_index(),
            "trade_log": trade_log,
            "signal_report": signal_output,
            "performance_summary": performance_summary,
        }
        return self.results

    def export_results(self, output_dir: str | Path) -> Dict[str, Path]:
        if self.results is None:
            raise ValueError("Run the backtest before exporting results.")

        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)

        file_map = {
            "equity_curve": output_path / "equity_curve.csv",
            "trade_log": output_path / "trade_log.csv",
            "signal_report": output_path / "signal_report.csv",
            "performance_summary": output_path / "performance_summary.csv",
        }
        for key, file_path in file_map.items():
            self.results[key].to_csv(file_path, index=False)
        return file_map

    def _next_month_end_for_date(self, date: pd.Timestamp) -> Optional[pd.Timestamp]:
        month_ends = self.signal_report.index[self.signal_report.index >= date]
        if len(month_ends) == 0:
            return None
        current_or_next = month_ends[0]
        if date <= current_or_next:
            return current_or_next
        return None

    @staticmethod
    def _build_performance_summary(equity_curve: pd.DataFrame) -> Dict[str, float]:
        daily_returns = equity_curve["daily_return"]
        portfolio_values = equity_curve["portfolio_value"]
        total_days = len(equity_curve)
        years = total_days / 252.0 if total_days else np.nan

        cagr = (portfolio_values.iloc[-1] / portfolio_values.iloc[0]) ** (1 / years) - 1 if years and years > 0 else np.nan
        rolling_max = portfolio_values.cummax()
        drawdown = (portfolio_values / rolling_max) - 1.0
        max_drawdown = float(drawdown.min()) if not drawdown.empty else np.nan

        annualized_volatility = float(daily_returns.std(ddof=0) * math.sqrt(252)) if len(daily_returns) > 1 else np.nan
        sharpe_ratio = (
            float((daily_returns.mean() / daily_returns.std(ddof=0)) * math.sqrt(252))
            if len(daily_returns) > 1 and daily_returns.std(ddof=0) > 0
            else np.nan
        )

        downside = daily_returns[daily_returns < 0]
        sortino_ratio = (
            float((daily_returns.mean() / downside.std(ddof=0)) * math.sqrt(252))
            if len(daily_returns) > 1 and len(downside) > 0 and downside.std(ddof=0) > 0
            else np.nan
        )

        monthly_returns = portfolio_values.resample("ME").last().pct_change().dropna()
        win_rate_by_month = float((monthly_returns > 0).mean()) if not monthly_returns.empty else np.nan

        return {
            "CAGR": cagr,
            "max_drawdown": max_drawdown,
            "annualized_volatility": annualized_volatility,
            "Sharpe_ratio": sharpe_ratio,
            "Sortino_ratio": sortino_ratio,
            "win_rate_by_month": win_rate_by_month,
        }


def run_strategy(
    fred_api_key: str,
    start_date: str,
    end_date: str,
    initial_capital: float,
    transaction_cost_bps: float,
    slippage_bps: float,
    output_dir: str | Path,
) -> Dict[str, Path]:
    fetcher = DataFetcher(fred_api_key=fred_api_key, start_date=start_date, end_date=end_date)
    data = fetcher.fetch()

    signal_engine = SignalEngine(warm_up_period=252)
    signal_report = signal_engine.generate(data)

    backtester = Backtester(
        data=data,
        signal_report=signal_report,
        initial_capital=initial_capital,
        transaction_cost_bps=transaction_cost_bps,
        slippage_bps=slippage_bps,
        warm_up_period=252,
    )
    backtester.run()
    return backtester.export_results(output_dir)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Systematic ETF Regime Strategy backtest")
    parser.add_argument("--fred-api-key", default=None)
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--initial-capital", type=float, required=True)
    parser.add_argument("--transaction-cost-bps", type=float, default=0.0)
    parser.add_argument("--slippage-bps", type=float, default=0.0)
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--env-file", default=".env")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    load_env_file(args.env_file)
    fred_api_key = args.fred_api_key or os.getenv("FRED_API_KEY")
    if not fred_api_key:
        raise ValueError("Provide --fred-api-key or set FRED_API_KEY in your environment or .env file.")
    run_strategy(
        fred_api_key=fred_api_key,
        start_date=args.start_date,
        end_date=args.end_date,
        initial_capital=args.initial_capital,
        transaction_cost_bps=args.transaction_cost_bps,
        slippage_bps=args.slippage_bps,
        output_dir=args.output_dir,
    )


if __name__ == "__main__":
    main()
