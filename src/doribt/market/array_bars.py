"""日线矩阵的不可变存储。回放直接读数值矩阵，按需提供逐行 Bar 视图。"""

from bisect import bisect_left, bisect_right
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from operator import index
from typing import overload

import numpy as np
from numpy.typing import NDArray

from doribt.market.array_input import DailyInput, Fields, IntMatrix
from doribt.market.bars import Bar
from doribt.market.instruments import TradingStatus
from doribt.market.rules import RuleBook, TradingRule
from doribt.validation import day

type Mask = NDArray[np.bool_]
type Sessions = tuple[date, ...]
type Symbols = tuple[str, ...]


def rule_windows(
    sessions: Sessions, symbols: Symbols, rules: RuleBook
) -> Iterator[tuple[int, int, int, TradingRule]]:
    """按交易日查找规则左闭右开区间，校验与执行用相同边界。"""
    columns = {symbol: i for i, symbol in enumerate(symbols)}
    for period in rules.periods:
        if period.symbol not in columns:
            continue
        start = bisect_left(sessions, day(period.start))
        end = bisect_right(sessions, day(period.end))
        if start != end:
            yield start, end, columns[period.symbol], period.rule


def _ticks(sessions: Sessions, symbols: Symbols, rules: RuleBook, active: Mask) -> IntMatrix:
    ticks = np.zeros(active.shape, dtype=np.int64)
    if type(rules) is RuleBook:
        for start, end, column, rule in rule_windows(sessions, symbols, rules):
            ticks[start:end, column] = rule.tick_units
    else:
        # 子类可能重写 at()，保留逐日查询的语义。
        for row, column in zip(*np.nonzero(active), strict=True):
            ticks[row, column] = rules.at(symbols[column], sessions[row]).rule.tick_units
    return ticks


def _bar(f: Fields, sessions: Sessions, symbols: Symbols, offset: int) -> Bar:
    row, col = divmod(offset, len(symbols))
    return Bar(
        sessions[row],
        symbols[col],
        TradingStatus(int(f.status[row, col])),
        int(f.open[row, col]),
        int(f.high[row, col]),
        int(f.low[row, col]),
        int(f.close[row, col]),
        int(f.volume[row, col]),
        int(f.upper_limit[row, col]) or None,
        int(f.lower_limit[row, col]) or None,
    )


@dataclass(frozen=True, slots=True, init=False, eq=False)
class DailyBars(Sequence[Bar]):
    sessions: Sessions = field(repr=False)
    symbols: Symbols = field(repr=False)
    _buffers: tuple[bytes, ...] = field(repr=False)

    def __init__(self, sessions: Sessions, symbols: Symbols, data: DailyInput) -> None:
        if not symbols:
            raise ValueError("instruments must have unique, non-empty symbols")
        values = data.units((len(sessions), len(symbols)))
        object.__setattr__(self, "sessions", tuple(sessions))
        object.__setattr__(self, "symbols", tuple(symbols))
        # 不保留调用方的可写视图。公开返回的 ndarray 即使被改形，也不影响后续读取。
        buffers = tuple(a.tobytes() for a in values[:-1])
        lower = (
            buffers[-1]
            if values.upper_limit is values.lower_limit
            else values.lower_limit.tobytes()
        )
        buffers += (lower,)
        object.__setattr__(self, "_buffers", buffers)

    def _window(self, start: int, stop: int) -> "DailyBars":
        # 切完整交易日时保留整数精度，避免为矩阵的每个单元构造 Bar。
        stride = len(self.symbols) * np.dtype(np.int64).itemsize
        block = slice(start * stride, stop * stride)
        view = object.__new__(DailyBars)
        object.__setattr__(view, "sessions", self.sessions[start:stop])
        object.__setattr__(view, "symbols", self.symbols)
        object.__setattr__(view, "_buffers", tuple(raw[block] for raw in self._buffers))
        return view

    def matrices(self) -> Fields:
        shape = len(self.sessions), len(self.symbols)
        return Fields(*(np.frombuffer(a, dtype=np.int64).reshape(shape) for a in self._buffers))

    def __len__(self) -> int:
        return len(self.sessions) * len(self.symbols)

    @overload
    def __getitem__(self, key: int) -> Bar: ...

    @overload
    def __getitem__(self, key: slice) -> tuple[Bar, ...]: ...

    def __getitem__(self, key: int | slice) -> Bar | tuple[Bar, ...]:
        f = self.matrices()
        if isinstance(key, slice):
            return tuple(
                _bar(f, self.sessions, self.symbols, k) for k in range(*key.indices(len(self)))
            )
        offset = index(key)
        if offset < 0:
            offset += len(self)
        if not 0 <= offset < len(self):
            raise IndexError("bar index out of range")
        return _bar(f, self.sessions, self.symbols, offset)

    def __iter__(self) -> Iterator[Bar]:
        f = self.matrices()
        for offset in range(len(self)):
            yield _bar(f, self.sessions, self.symbols, offset)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, DailyBars):
            return (
                self.symbols == other.symbols
                and self.sessions == other.sessions
                and self._buffers == other._buffers
            )
        if isinstance(other, tuple):
            return len(self) == len(other) and all(a == b for a, b in zip(self, other, strict=True))
        return NotImplemented

    def __hash__(self) -> int:
        return hash(tuple(self))

    def _reject(self, invalid: Mask, message: str, offset: int = 0) -> None:
        if invalid.any():
            row, column = divmod(int(invalid.argmax()), len(self.symbols))
            raise ValueError(f"{message}: {self.symbols[column]} {self.sessions[row + offset]}")

    def validate(self, sessions: Sessions, symbols: Symbols, rules: RuleBook) -> None:
        if self.sessions != sessions or self.symbols != symbols:
            raise ValueError("matrix calendar or symbol order differs from the market")
        f = self.matrices()
        active = f.status <= TradingStatus.SUSPENDED
        self._lifecycle(f.status)
        self._values(f, active)
        ticks = _ticks(sessions, symbols, rules, active)
        self._reject(active & (ticks == 0), "missing historical rule")
        ticks[~active] = 1
        prices: tuple[IntMatrix, ...] = (f.open, f.high, f.low, f.close)
        if f.upper_limit.any():
            prices += (f.upper_limit, f.lower_limit)
        for price in prices:
            self._reject(price % ticks != 0, "price is off tick")

    def _values(self, f: Fields, active: Mask) -> None:
        present = (f.open > 0) & (f.high > 0) & (f.low > 0) & (f.close > 0)
        self._reject(
            active & ~present, "trading/suspended rows require explicit OHLC valuation prices"
        )
        quoted = (f.open | f.high | f.low | f.close | f.volume) != 0
        self._reject(
            ~active & quoted, "unlisted/delisted rows require empty prices and zero volume"
        )
        self._reject(
            (f.status == TradingStatus.SUSPENDED) & (f.volume != 0),
            "suspended session must have zero volume",
        )
        valid = (f.low <= f.open) & (f.low <= f.close) & (f.high >= f.open) & (f.high >= f.close)
        self._reject(~valid, "invalid OHLC range")
        limited = f.upper_limit > 0
        self._reject(
            limited != (f.lower_limit > 0),
            "price limits must both be supplied or explicitly absent",
        )
        self._reject(~active & limited, "inactive rows cannot have price limits")
        outside = (f.low < f.lower_limit) | (f.high > f.upper_limit)
        self._reject(limited & outside, "OHLC outside declared daily limits")

    def _lifecycle(self, status: IntMatrix) -> None:
        gone = status == TradingStatus.DELISTED
        future = status == TradingStatus.UNLISTED
        self._reject(gone[:-1] & ~gone[1:], "security reappears after delisting", 1)
        self._reject(~future[:-1] & future[1:], "listed security becomes unlisted", 1)

    def check_exchange(self, old: str, new: str, ex_date: date, credit_date: date) -> None:
        """换股仅涉及前身与后继两列。无需为其他证券展开所有行。"""
        f = self.matrices()
        start = bisect_left(self.sessions, ex_date)
        stop = bisect_right(self.sessions, credit_date)
        if np.any(f.status[start:, self.symbols.index(old)] != TradingStatus.DELISTED):
            raise ValueError("merger predecessor must be delisted from ex_date")
        if np.any(f.close[start:stop, self.symbols.index(new)] == 0):
            raise ValueError("pending exchange requires a successor valuation")
