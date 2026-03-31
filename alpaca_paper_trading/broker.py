from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional

from alpaca.trading.client import TradingClient
from alpaca.trading.enums import OrderSide, QueryOrderStatus, TimeInForce
from alpaca.trading.requests import GetOrdersRequest, MarketOrderRequest

from systematic_etf_regime_strategy import CASH_ETF, DEFENSIVE_ETF, RISK_ETF


TRADE_TICKERS = [RISK_ETF, DEFENSIVE_ETF, CASH_ETF]


@dataclass
class AccountSnapshot:
    equity: float
    cash: float
    buying_power: float


@dataclass
class PositionSnapshot:
    symbol: str
    qty: float
    avg_entry_price: float
    market_value: float


@dataclass
class MarketClockSnapshot:
    timestamp: datetime
    is_open: bool
    next_open: datetime
    next_close: datetime


class AlpacaPaperBroker:
    def __init__(self, api_key: str, secret_key: str, paper: bool = True) -> None:
        self.client = TradingClient(api_key, secret_key, paper=paper)

    def get_account_snapshot(self) -> AccountSnapshot:
        account = self.client.get_account()
        return AccountSnapshot(
            equity=float(account.equity),
            cash=float(account.cash),
            buying_power=float(account.buying_power),
        )

    def get_positions(self) -> Dict[str, PositionSnapshot]:
        positions: Dict[str, PositionSnapshot] = {}
        for position in self.client.get_all_positions():
            positions[position.symbol] = PositionSnapshot(
                symbol=position.symbol,
                qty=float(position.qty),
                avg_entry_price=float(position.avg_entry_price),
                market_value=float(position.market_value),
            )
        return positions

    def get_market_clock(self) -> MarketClockSnapshot:
        clock = self.client.get_clock()
        return MarketClockSnapshot(
            timestamp=clock.timestamp,
            is_open=bool(clock.is_open),
            next_open=clock.next_open,
            next_close=clock.next_close,
        )

    def get_open_orders(self) -> List[object]:
        request = GetOrdersRequest(status=QueryOrderStatus.OPEN, nested=True, limit=100)
        return list(self.client.get_orders(filter=request))

    def get_order_by_id(self, order_id: str) -> object:
        return self.client.get_order_by_id(order_id)

    def assert_no_open_orders(self, symbols: Optional[List[str]] = None) -> None:
        symbols = symbols or []
        open_orders = self.get_open_orders()
        conflicts = [order for order in open_orders if not symbols or order.symbol in symbols]
        if conflicts:
            details = ", ".join(f"{order.symbol}:{order.side}:{order.qty}" for order in conflicts)
            raise RuntimeError(f"Refusing to trade because open Alpaca orders already exist: {details}")

    def submit_opg_order(
        self,
        symbol: str,
        side: OrderSide,
        qty: int,
        client_order_id: str,
    ) -> object:
        if qty <= 0:
            raise ValueError(f"Order quantity must be positive. Received {qty} for {symbol}.")
        return self.client.submit_order(
            order_data=MarketOrderRequest(
                symbol=symbol,
                qty=qty,
                side=side,
                time_in_force=TimeInForce.OPG,
                client_order_id=client_order_id,
            )
        )

    def rebalance_to_target_shares(
        self,
        target_shares: Dict[str, int],
        execution_tag: str,
        symbols_in_scope: Optional[List[str]] = None,
    ) -> List[object]:
        symbols = symbols_in_scope or TRADE_TICKERS
        self.assert_no_open_orders(symbols)

        submitted_orders: List[object] = []
        positions = self.get_positions()
        current_shares = {
            symbol: int(round(positions.get(symbol, PositionSnapshot(symbol, 0.0, 0.0, 0.0)).qty))
            for symbol in symbols
        }

        for symbol in symbols:
            target_qty = target_shares.get(symbol, 0)
            current_qty = current_shares.get(symbol, 0)
            shares_to_sell = max(0, current_qty - target_qty)
            if shares_to_sell == 0:
                continue
            order = self.submit_opg_order(
                symbol=symbol,
                side=OrderSide.SELL,
                qty=shares_to_sell,
                client_order_id=self._client_order_id(execution_tag, symbol, "sell"),
            )
            submitted_orders.append(order)

        for symbol in symbols:
            target_qty = target_shares.get(symbol, 0)
            current_qty = current_shares.get(symbol, 0)
            shares_to_buy = max(0, target_qty - current_qty)
            if shares_to_buy == 0:
                continue
            order = self.submit_opg_order(
                symbol=symbol,
                side=OrderSide.BUY,
                qty=shares_to_buy,
                client_order_id=self._client_order_id(execution_tag, symbol, "buy"),
            )
            submitted_orders.append(order)

        return submitted_orders

    @staticmethod
    def _client_order_id(execution_tag: str, symbol: str, side: str) -> str:
        suffix = datetime.utcnow().strftime("%Y%m%d%H%M%S")
        return f"{execution_tag}-{symbol.lower()}-{side}-{suffix}"[:48]
