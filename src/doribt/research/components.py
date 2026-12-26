"""作用于整张行情的策略部件，输出仍为普通的内置目标。"""

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, cast

import numpy as np
from numpy.typing import NDArray

from doribt.kernels.execution import STATUS, VOLUME, IntArray
from doribt.provenance import callable_info
from doribt.runtime.engine import Backtest
from doribt.runtime.targets import PositionTargets, WeightTargets
from doribt.serialization import encode, parameters_copy
from doribt.validation import DateLike, Number, ratio

if TYPE_CHECKING:
    from doribt.research.factors import Factor

type Matrix = NDArray[np.generic]
type Component = Callable[..., Matrix]


@dataclass(frozen=True)
class _Step:
    description: str


def _part(
    inputs: "StrategyInputs",
    stage: str,
    function: Component,
    parameters: Mapping[str, object],
    argument: object,
) -> tuple[Matrix, _Step]:
    params = parameters_copy(parameters)
    output = function(argument, **parameters_copy(params))
    if type(output) is not np.ndarray or output.shape != (
        len(inputs.timeline),
        len(inputs.symbols),
    ):
        raise ValueError(f"{stage} must return a NumPy matrix with shape (time, symbol)")
    if stage in ("select", "signal"):
        if output.dtype.kind != "b":
            raise ValueError(f"{stage} requires a boolean matrix")
    elif (
        output.dtype.kind not in "iuf" or not np.isfinite(output).all() or np.less(output, 0).any()
    ):
        raise ValueError(f"{stage} requires finite, non-negative numbers")
    # 拷贝后即与用户函数持有的输入切断写入关联，哈希对应实际流向下一部件的字节。
    raw = output.tobytes()
    values = np.frombuffer(raw, dtype=output.dtype).reshape(output.shape)
    info = {
        "stage": stage,
        "function": callable_info(function),
        "parameters": params,
        "shape": list(values.shape),
        "dtype": values.dtype.str,
        "output_sha256": hashlib.sha256(raw).hexdigest(),
    }
    return values, _Step(encode(info))


class StrategyInputs:
    """同一 Backtest 的只读原始行情。矩阵函数须由调用者保证时序因果。"""

    def __init__(self, engine: Backtest) -> None:
        if not isinstance(engine, Backtest):
            raise TypeError("StrategyInputs requires a Backtest")
        self._prepared = engine._inputs()

    @property
    def symbols(self) -> tuple[str, ...]:
        return self._prepared.data.symbols

    @property
    def timeline(self) -> tuple[date, ...]:
        return self._prepared.data.timeline

    @property
    def volume(self) -> IntArray:
        """每根 K 线成交量，单位为股或份。"""
        return self._prepared.compiled.market[:, :, VOLUME]

    @property
    def status(self) -> IntArray:
        """交易状态的整数值，可与 TradingStatus 成员比较。"""
        return self._prepared.compiled.market[:, :, STATUS]

    def prices(self, field: str = "close") -> NDArray[np.float64]:
        """按需读取原始价格。视图包含所有时点，行是时间，列是证券。"""
        if field not in self._prepared.history:
            raise ValueError("price field must be open, high, low or close")
        return self._prepared.history[field].view()

    def factor(self, values: Matrix, *, name: str = "factor") -> "Factor":
        """接入同轴数值矩阵，屏蔽非交易时点。外部计算的可知时间由调用者保证。"""
        from doribt.research.factors import Factor

        return Factor(self, values, name=name)

    def price(self, field: str = "close", *, adjustment: str = "raw") -> "Factor":
        """取原价因子，或用 chain 在除权日接续价格，要求当日已知单次因子。"""
        from doribt.research.factors import price_factor

        return price_factor(self, field, adjustment)

    @property
    def close(self) -> "Factor":
        """当根原始收盘价因子，非交易状态为 NaN。"""
        return self.price()

    def select(self, function: Component, **parameters: object) -> "Selection":
        """选股函数接收 StrategyInputs，返回布尔矩阵。"""
        return self._selection("select", function, parameters)

    def signal(self, function: Component, **parameters: object) -> "Selection":
        """信号函数接收 StrategyInputs，返回布尔矩阵。"""
        return self._selection("signal", function, parameters)

    def _selection(
        self, stage: str, function: Component, parameters: Mapping[str, object]
    ) -> "Selection":
        values, step = _part(self, stage, function, parameters, self)
        return Selection(self, (step,), cast(NDArray[np.bool_], values))


@dataclass(frozen=True, eq=False, repr=False)
class _Plan:
    _inputs: StrategyInputs
    _steps: tuple[_Step, ...]

    @property
    def steps(self) -> tuple[dict[str, object], ...]:
        """返回每一部件的名称、显式参数与输出摘要的独立副本。"""
        return tuple(json.loads(step.description) for step in self._steps)

    def _attach[T: (PositionTargets, WeightTargets)](self, target: T, *extra: _Step) -> T:
        proof = {
            "market_sha256": self._inputs._prepared.data.fingerprint,
            "steps": [*self.steps, *(json.loads(step.description) for step in extra)],
        }
        object.__setattr__(target, "_composition", encode(proof))
        return target

    def _mapping(self, matrix: Matrix) -> dict[str, Matrix]:
        return {symbol: matrix[:, i] for i, symbol in enumerate(self._inputs.symbols)}

    def _apply(
        self,
        stage: str,
        function: Component,
        parameters: Mapping[str, object],
        argument: Matrix,
        mask: NDArray[np.bool_],
    ) -> tuple[Matrix, _Step]:
        values, step = _part(self._inputs, stage, function, parameters, argument)
        if np.any(values[~mask] != 0):
            raise ValueError(f"{stage} assigned a nonzero target outside the selection")
        return values, step

    def _size(
        self,
        function: Component,
        parameters: Mapping[str, object],
        argument: Matrix,
        mask: NDArray[np.bool_],
    ) -> PositionTargets:
        values, step = self._apply("size", function, parameters, argument, mask)
        target = PositionTargets(sessions=self._inputs.timeline, quantities=self._mapping(values))
        return self._attach(target, step)


def _equal(mask: NDArray[np.bool_], *, ppm: int) -> NDArray[np.float64]:
    count = np.maximum(1, mask.sum(axis=1, keepdims=True))
    return mask * ((ppm // count) / 1_000_000)


@dataclass(frozen=True, eq=False, repr=False)
class Selection(_Plan):
    """选股或择时的布尔结果。以 & 取交集，同一结果可在多组参数间显式复用。"""

    _values: NDArray[np.bool_]

    @property
    def values(self) -> NDArray[np.bool_]:
        return self._values.view()

    def __and__(self, other: "Selection") -> "Selection":
        if not isinstance(other, Selection):
            return NotImplemented
        if self._inputs._prepared.data is not other._inputs._prepared.data:
            raise ValueError("selections must use the same MarketData instance")
        values = self._values & other._values
        raw = values.tobytes()
        frozen = np.frombuffer(raw, dtype=np.bool_).reshape(values.shape)
        step = _Step(
            encode(
                {
                    "stage": "intersection",
                    "shape": list(values.shape),
                    "dtype": values.dtype.str,
                    "output_sha256": hashlib.sha256(raw).hexdigest(),
                }
            )
        )
        return Selection(self._inputs, (*self._steps, *other._steps, step), frozen)

    def equal_weight(
        self,
        budget: Number = 1.0,
        *,
        sizing: str = "close",
        rebalance: bool = False,
        rebalance_on: Sequence[DateLike] = (),
    ) -> WeightTargets:
        """在入选证券间等分预算。每只向下取到百万分之一，余量及空选时保留现金。"""
        allocation = self.allocate(_equal, ppm=ratio(budget, "budget"))
        return allocation.weights(sizing=sizing, rebalance=rebalance, rebalance_on=rebalance_on)

    def allocate(self, function: Component, **parameters: object) -> "Allocation":
        """接收入选掩码，按同一时间轴和证券顺序给出每个目标的权重。"""
        matrix, step = self._apply("allocate", function, parameters, self.values, self.values)
        return Allocation(self._inputs, (*self._steps, step), matrix, self.values)

    def positions(self, function: Component, **parameters: object) -> PositionTargets:
        """以入选掩码计算固定份额。"""
        return self._size(function, parameters, self.values, self.values)


@dataclass(frozen=True, eq=False, repr=False)
class Allocation(_Plan):
    """组合权重及其风险调整结果。所有阶段都要求未入选证券为零。"""

    _values: Matrix
    _mask: NDArray[np.bool_]

    @property
    def values(self) -> Matrix:
        return self._values.view()

    def risk(self, function: Component, **parameters: object) -> "Allocation":
        """接收当前权重，输出调整后的权重。"""
        matrix, step = self._apply("risk", function, parameters, self.values, self._mask)
        return Allocation(self._inputs, (*self._steps, step), matrix, self._mask)

    def weights(
        self,
        *,
        sizing: str = "close",
        rebalance: bool = False,
        rebalance_on: Sequence[DateLike] = (),
    ) -> WeightTargets:
        """校验权重精度和总和，按指定时点由引擎定量。"""
        target = WeightTargets(
            sessions=self._inputs.timeline,
            weights=self._mapping(self.values),
            sizing=sizing,
            rebalance=rebalance,
            rebalance_on=rebalance_on,
        )
        return self._attach(target)

    def positions(self, function: Component, **parameters: object) -> PositionTargets:
        """以调整后的权重计算固定份额。涉及实际持仓的定量应放在回调中。"""
        return self._size(function, parameters, self.values, self._mask)
