"""为每根 bar 结束时的回调提供截至该时点的历史和只读账户视图。"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType

import numpy as np
from numpy.typing import NDArray

from doribt.accounting.account import Position
from doribt.accounting.orders import IntentRecord, Order
from doribt.market.adjustments import adjust
from doribt.market.data import MarketData
from doribt.research.outputs import Recorder
from doribt.runtime.intents import IntentBook
from doribt.runtime.sizing import validate_sizing, weight_quantity
from doribt.validation import Number, integer, ratio


@dataclass(frozen=True)
class AccountView:
    cash: float
    equity: float
    positions: Mapping[str, Position]
    frozen_cash: float = 0.0
    dividend_receivable: float = 0.0
    tax_payable: float = 0.0

    @property
    def available_cash(self) -> float:
        return max(0.0, self.cash - self.tax_payable - self.frozen_cash)


class Context:
    """策略在当前 bar 结束时可见的行情、账户和下单接口。"""

    def __init__(
        self,
        data: MarketData,
        index: int,
        history: Mapping[str, NDArray[np.float64]],
        account: AccountView,
        orders: tuple[Order, ...],
        book: IntentBook,
        equity_units: int,
        *,
        columns: Mapping[str, int] | None = None,
    ) -> None:
        self.session: date = data.sessions[data.day_index(index)]
        self.now: date = data.timeline[index]
        self.symbols = data.symbols
        self.account = account
        self._orders = orders
        self._intents: tuple[IntentRecord, ...] | None = None
        self._order_reader: Callable[[], tuple[Order, ...]] | None = None
        self._submit: Callable[[str, int, str, Number | None, Number | None], int] | None = None
        self._cancel_order: Callable[[int], None] | None = None
        self._data, self._index, self._history = data, index, history
        self._columns = (
            columns
            if columns is not None
            else MappingProxyType({symbol: column for column, symbol in enumerate(data.symbols)})
        )
        self._book, self._equity = book, equity_units
        self._active = True
        self._recorder: Recorder | None = None

    def record(self, **values: float | int | None) -> None:
        """在当前时点记录具名的有限数值。同一项每根 bar 只能写一次，未记录处为 None。"""
        if not self._active or self._recorder is None:
            raise RuntimeError("record requires an active strategy callback")
        self._recorder.record(self._index, values)

    @property
    def orders(self) -> tuple[Order, ...]:
        if self._order_reader is not None:
            if not self._active:
                raise RuntimeError("read order snapshots during the callback")
            return self._order_reader()
        return self._orders

    @property
    def intents(self) -> tuple[IntentRecord, ...]:
        if self._intents is None:
            if not self._active:
                raise RuntimeError("read intent snapshots during the callback")
            self._intents = tuple(item.record() for item in self._book.history)
        return self._intents

    @property
    def bar_index(self) -> int:
        """当前 bar 在完整时间轴中的下标，从零开始，含停牌时点。"""
        return self._index

    def history(
        self, symbol: str, *, bars: int | None = None, field: str = "close", adjustment: str = "raw"
    ) -> NDArray[np.float64]:
        """返回单只证券截至当前 bar 的价格窗口（元）。样本不足时只返回已有数据。"""
        column = self._column(symbol)
        start, end = self._window(bars, field, adjustment)
        values = self._history[field][start:end, column].copy()
        if adjustment == "asof":
            adjust(self._data, values.reshape(-1, 1), start=start, end=end, symbols=(symbol,))
        values.setflags(write=False)
        return values

    def history_matrix(
        self, *, bars: int | None = None, field: str = "close", adjustment: str = "raw"
    ) -> NDArray[np.float64]:
        """截至当前收盘的窗口，列顺序为 symbols。一次取出全部证券，隔离未来行。"""
        start, end = self._window(bars, field, adjustment)
        values = self._history[field][start:end].copy()
        if adjustment == "asof":
            adjust(self._data, values, start=start, end=end, symbols=self.symbols)
        values.setflags(write=False)
        return values

    def _window(self, bars: int | None, field: str, adjustment: str) -> tuple[int, int]:
        if field not in self._history:
            raise ValueError("history field must be open, high, low or close")
        if adjustment not in {"raw", "asof"}:
            raise ValueError("adjustment must be 'raw' or 'asof'")
        if bars is not None:
            bars = integer(bars, 1, "bars", 1, 1_000_000_000)
        end = self._index + 1
        start = max(0, end - bars) if bars is not None else 0
        return start, end

    def order(
        self,
        symbol: str,
        quantity: int,
        *,
        valid_for: str = "next_bar",
        limit_price: Number | None = None,
        max_spend: Number | None = None,
    ) -> int:
        """提交固定数量委托，正数买入、负数卖出。默认仅下一根 bar 有效。

        使用 BarExecution 时返回订单 ID，可设置有效期、限价和买单含费支出上限
        max_spend（元）。传统日线模式返回意图 ID，仅支持默认有效期的市价委托。
        """
        self._ready(symbol)
        quantity = integer(quantity, 1, "quantity", -1_000_000_000, 1_000_000_000)
        if not quantity:
            raise ValueError("order quantity cannot be zero")
        if self._submit is not None:
            return self._submit(symbol, quantity, valid_for, limit_price, max_spend)
        if valid_for != "next_bar" or limit_price is not None or max_spend is not None:
            raise ValueError("order lifetime, limit price and max_spend require BarExecution")
        return self._book.place(self.session, symbol, "order", quantity)

    def cancel_order(self, order_id: int) -> None:
        """在 BarExecution 回调中按订单 ID 撤销固定数量委托的未成交部分。"""
        if not self._active or self._cancel_order is None:
            raise RuntimeError("cancel_order requires an active BarExecution callback")
        self._cancel_order(order_id)

    def target_positions(self, quantities: Mapping[str, int]) -> tuple[int, ...]:
        """设置持续的目标总股数或份额，按输入顺序返回意图 ID。未列出的证券保留原目标。"""
        normalized = []
        for symbol, value in quantities.items():
            self._ready(symbol)
            normalized.append((symbol, integer(value, 1, "target quantity", 0, 1_000_000_000)))
        return tuple(
            self._book.place(self.session, symbol, "target", value) for symbol, value in normalized
        )

    def target_weights(
        self, weights: Mapping[str, Number], *, rebalance: bool = False, sizing: str = "close"
    ) -> tuple[int, ...]:
        """按全组合权重设置目标，省略证券的权重为零。返回按 symbols 排列的意图 ID。

        默认按收盘价定量。使用 BarExecution 时，sizing='execution' 按下一根 bar
        成交前的开盘权益和原始开盘价定量，不扣预计费用。权重和定量模式不变时保留原股数并返回空元组，
        rebalance=True 可强制重新定量。费用及交易约束可能减少实际成交。
        """
        if not isinstance(rebalance, bool):
            raise ValueError("rebalance must be boolean")
        self._check_weight_call(sizing)
        ordered = [0] * len(self.symbols)
        for symbol, value in weights.items():
            ordered[self._column(symbol)] = ratio(value, "weight")
        values = tuple(ordered)
        if sum(values) > 1_000_000:
            raise ValueError("long-only target weights must sum to at most one")
        return self._apply_weights(values, rebalance, sizing)

    def _check_weight_call(self, sizing: str) -> None:
        validate_sizing(sizing)
        if sizing == "execution" and self._submit is None:
            raise ValueError("execution sizing requires BarExecution")
        if not self._active:
            raise RuntimeError("orders can only be changed during their close callback")

    def _apply_weights(
        self, values: tuple[int, ...], rebalance: bool, sizing: str
    ) -> tuple[int, ...]:
        if not rebalance and (sizing, values) == self._book.last_weights:
            return ()
        quantities = {
            symbol: self._weight_quantity(symbol, weight) if sizing == "close" else 0
            for symbol, weight in zip(self.symbols, values, strict=True)
        }
        ids = tuple(
            self._book.place_weight(
                self.session,
                symbol,
                weight,
                sizing,
                quantities[symbol],
                self.now if sizing == "close" else None,
            )
            for symbol, weight in zip(self.symbols, values, strict=True)
        )
        self._book.last_weights = (sizing, values)
        return ids

    def cancel(self, intent_id: int) -> None:
        """按意图 ID 取消持续目标。BarExecution 的固定数量委托使用 cancel_order。"""
        if not self._active:
            raise RuntimeError("orders can only be changed during their close callback")
        self._book.cancel(self.session, intent_id)

    def _weight_quantity(self, symbol: str, weight: int) -> int:
        if not weight:
            return 0
        column = self._column(symbol)
        bar = self._data.bars[self._index * len(self.symbols) + column]
        rule = self._data.rules.at(symbol, self.session).rule
        position = self.account.positions[symbol]
        current = position.quantity + position.pending_quantity
        return weight_quantity(self._equity, weight, bar.close, current, rule)

    def _column(self, symbol: str) -> int:
        try:
            return self._columns[symbol]
        except KeyError:
            raise ValueError(f"unknown strategy symbol: {symbol}") from None

    def _symbol(self, symbol: str) -> None:
        self._column(symbol)

    def _ready(self, symbol: str) -> None:
        if not self._active:
            raise RuntimeError("orders can only be changed during their close callback")
        self._symbol(symbol)


def account_view(
    cash: int, equity: int, positions: list[Position], receivable: int = 0, tax_payable: int = 0
) -> AccountView:
    return AccountView(
        cash / 10_000,
        equity / 10_000,
        MappingProxyType({position.symbol: position for position in positions}),
        dividend_receivable=receivable / 10_000,
        tax_payable=tax_payable / 10_000,
    )
