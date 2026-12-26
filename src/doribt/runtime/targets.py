"""带精确时间轴的目标。公开快照与编译矩阵来自同一份校验结果。"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from types import MappingProxyType
from typing import cast

import numpy as np
from numpy.typing import ArrayLike, NDArray

from doribt.kernels.execution import IntArray
from doribt.market.clock import time_points
from doribt.market.data import MarketData
from doribt.runtime.context import Context
from doribt.runtime.sizing import validate_sizing
from doribt.validation import DateLike, integer

_PPM = 1_000_000
_QUANTITY_LIMIT = 1_000_000_000


def _scaled(values: ArrayLike, length: int, symbol: str, *, weight: bool) -> IntArray:
    if np.ma.isMaskedArray(values):
        raise ValueError(f"target must be unmasked: {symbol}")
    array = np.asarray(values)
    if array.shape != (length,):
        kind = "weight" if weight else "quantity"
        raise ValueError(f"{kind} length must match sessions: {symbol}")
    scale, limit = (_PPM, 1) if weight else (1, _QUANTITY_LIMIT)
    if array.dtype.kind in "iu" and int(array.min()) >= 0 and int(array.max()) <= limit:
        return array.astype(np.int64, copy=False) * scale
    if array.dtype.kind == "f" and array.itemsize <= 8:
        # 与 tolist() 后的 Python float 一致。只有整数反算后逐位数值相等才通过，
        # 超精度、非有限值或越界值均交还逐项精确解析，保留首个错误的位置和类别。
        data = array.astype(np.float64, copy=False)
        if data.min() >= 0 and data.max() <= limit:
            rounded = np.rint(data * scale)
            if np.array_equal(rounded / scale, data):
                return rounded.astype(np.int64)
    label = "weight" if weight else "target quantity"
    return np.fromiter(
        (integer(x, scale, label, 0, limit * scale) for x in array.tolist()),
        count=length,
        dtype=np.int64,
    )


def _matrix(series: Mapping[str, ArrayLike], length: int, *, weight: bool) -> IntArray:
    columns = np.empty((len(series), length), dtype=np.int64)
    for column, (symbol, values) in enumerate(series.items()):
        columns[column] = _scaled(values, length, symbol, weight=weight)
    if weight and np.any(columns.sum(axis=0) > _PPM):
        raise ValueError("long-only target weights must sum to at most one")
    # 以不可写的 bytes 持有时点优先的连续矩阵，避免每个账户再次转换。
    return np.frombuffer(columns.T.tobytes(), dtype=np.int64).reshape(length, len(series))


class _Matrix:
    _values: IntArray
    _composition: str | None = None

    def _check_source(self, data: MarketData) -> None:
        if self._composition and json.loads(self._composition)["market_sha256"] != data.fingerprint:
            raise ValueError("strategy components were prepared for different market data")


@dataclass(frozen=True, kw_only=True)
class PositionTargets(_Matrix):
    """按完整时间轴声明目标总股数或份额。首次设置后，仅更新数量变化的证券。"""

    sessions: Sequence[DateLike]
    quantities: Mapping[str, ArrayLike]

    def __post_init__(self) -> None:
        dates = time_points(self.sessions)
        object.__setattr__(self, "sessions", dates)
        series = dict(self.quantities)
        matrix = _matrix(series, len(dates), weight=False)
        object.__setattr__(self, "_values", matrix)
        normalized = {symbol: tuple(matrix[:, i].tolist()) for i, symbol in enumerate(series)}
        object.__setattr__(self, "quantities", MappingProxyType(normalized))

    def validate(self, data: MarketData) -> None:
        """检查目标时点、证券代码和策略部件的行情来源是否与 data 一致。"""
        if tuple(self.sessions) != data.timeline:
            raise ValueError("target sessions must exactly match market sessions")
        if set(self.quantities) - set(data.symbols):
            raise ValueError("targets contain unknown securities")
        self._check_source(data)

    @cached_property
    def _provenance_json(self) -> str:
        from doribt.provenance import target_json

        return target_json(self)

    def __call__(self, context: Context) -> None:
        index = context.bar_index
        quantities = cast(Mapping[str, tuple[int, ...]], self.quantities)
        changes = {
            symbol: values[index]
            for symbol, values in quantities.items()
            if index == 0 or values[index] != values[index - 1]
        }
        context.target_positions(changes)


@dataclass(frozen=True, kw_only=True)
class WeightTargets(_Matrix):
    """按完整时间轴给出目标权重。默认仅在权重变化时重新定量，可指定强制调仓时点。"""

    sessions: Sequence[DateLike]
    weights: Mapping[str, ArrayLike]
    rebalance: bool = False
    sizing: str = "close"
    rebalance_on: Sequence[DateLike] = ()

    def __post_init__(self) -> None:
        dates = time_points(self.sessions)
        object.__setattr__(self, "sessions", dates)
        series = dict(self.weights)
        matrix = _matrix(series, len(dates), weight=True)
        object.__setattr__(self, "_values", matrix)
        normalized = {
            symbol: tuple((matrix[:, i] / _PPM).tolist()) for i, symbol in enumerate(series)
        }
        if not isinstance(self.rebalance, bool):
            raise ValueError("rebalance must be boolean")
        events = time_points(self.rebalance_on) if len(self.rebalance_on) else ()
        if events and (self.rebalance or not set(events).issubset(dates)):
            raise ValueError("rebalance_on must use target timestamps and rebalance=False")
        object.__setattr__(self, "rebalance_on", events)
        validate_sizing(self.sizing)
        object.__setattr__(self, "weights", MappingProxyType(normalized))

    def validate(self, data: MarketData) -> None:
        """检查时间轴、证券代码和策略部件的行情来源是否与 data 一致。"""
        if tuple(self.sessions) != data.timeline:
            raise ValueError("target sessions must exactly match market sessions")
        if set(self.weights) - set(data.symbols):
            raise ValueError("targets contain unknown securities")
        self._check_source(data)

    @cached_property
    def _provenance_json(self) -> str:
        from doribt.provenance import target_json

        return target_json(self)

    @cached_property
    def _forced(self) -> NDArray[np.bool_]:
        events = set(self.rebalance_on)
        mask = np.fromiter(
            (self.rebalance or day in events for day in self.sessions), dtype=np.bool_
        )
        return np.frombuffer(mask.tobytes(), dtype=np.bool_)

    @cached_property
    def _symbols(self) -> tuple[str, ...]:
        return tuple(self.weights)

    def __call__(self, context: Context) -> None:
        index = context._index
        if (
            type(self) is WeightTargets
            and type(context) is Context
            and self._symbols == context.symbols
        ):
            # 完整同序的权重已在构造时校验。回调不必逐格转回浮点再还原为百万分比。
            context._check_weight_call(self.sizing)
            values = tuple(self._values[index].tolist())
            context._apply_weights(values, bool(self._forced[index]), self.sizing)
            return
        weights = {
            symbol: cast(tuple[float, ...], values)[index]
            for symbol, values in self.weights.items()
        }
        context.target_weights(weights, rebalance=bool(self._forced[index]), sizing=self.sizing)
