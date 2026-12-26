"""只依赖当前及此前行情的矩阵表达式。评价阶段单独生成标签。"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from doribt.market.instruments import TradingStatus
from doribt.research import math_ops as ops
from doribt.research.components import Selection, StrategyInputs, _Step
from doribt.serialization import encode
from doribt.validation import DateLike, day

if TYPE_CHECKING:
    from doribt.research.components import Matrix
    from doribt.research.evaluation import FactorAnalysis


def _chain(
    inputs: StrategyInputs, values: ops.Values, *, start: int = 0, daily: bool = False
) -> None:
    data = inputs._prepared.data
    step = 1 if daily else len(data.timeline) // len(data.sessions)
    stop = start + len(values) // step
    factors = {factor.action_id: factor for factor in data.adjustments}
    for action in sorted(data.actions, key=lambda item: day(item.ex_date)):
        ex = day(action.ex_date)
        if not data.sessions[start] < ex <= data.sessions[stop - 1]:
            continue
        factor = factors.get(action.action_id)
        if factor is None or day(factor.known_on) > ex:
            raise ValueError(f"price adjustment unavailable as of {ex}: {action.action_id}")
        index = data.sessions.index(ex)
        first = (index - start) * step
        prices = values[first:, data.symbols.index(action.symbol)]
        with np.errstate(over="ignore", under="ignore"):
            prices /= float(factor.factor)
        if np.any((prices <= 0) | np.isinf(prices)):
            raise ValueError(f"adjusted prices exceed floating-point bounds: {action.action_id}")


def price_factor(inputs: StrategyInputs, field: str, adjustment: str) -> "Factor":
    if adjustment not in ("raw", "chain"):
        raise ValueError("adjustment must be 'raw' or 'chain'")
    values = inputs.prices(field)
    if adjustment == "chain":
        values = values.copy()
        values[inputs.status != TradingStatus.TRADING] = np.nan
        _chain(inputs, values)
    return Factor(inputs, values, name=f"{field}({adjustment})")


def _name(name: str) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("factor name must be a non-empty string")
    if len(name) > 1024:
        return f"sha256({hashlib.sha256(name.encode()).hexdigest()})"
    return name


@dataclass(frozen=True, init=False, slots=True, eq=False)
class Factor:
    """不可变的时间 × 证券分值。通过 StrategyInputs 创建，NaN 表示缺失。"""

    _inputs: StrategyInputs
    _values: ops.Values
    name: str

    def __init__(self, inputs: StrategyInputs, values: "Matrix", *, name: str = "factor") -> None:
        if not isinstance(inputs, StrategyInputs):
            raise TypeError("inputs must be StrategyInputs")
        if type(values) is not np.ndarray or values.shape != inputs.status.shape:
            raise ValueError("expected a NumPy matrix with shape (time, symbol)")
        if values.dtype.kind not in "iuf":
            raise ValueError("factor requires real numeric values")
        matrix = values.astype(np.float64)
        if np.isinf(matrix).any():
            raise ValueError("infinite factor value")
        matrix[inputs.status != TradingStatus.TRADING] = np.nan
        frozen = np.frombuffer(matrix.tobytes(), dtype=np.float64).reshape(matrix.shape)
        object.__setattr__(self, "_inputs", inputs)
        object.__setattr__(self, "_values", frozen)
        object.__setattr__(self, "name", _name(name))

    @property
    def values(self) -> ops.Values:
        """按 StrategyInputs.timeline 和 symbols 对齐的只读浮点矩阵。"""
        return self._values.view()

    def _check(self, other: "Factor | Selection") -> None:
        if self._inputs._prepared.data is not other._inputs._prepared.data:
            raise ValueError("expressions must use the same MarketData instance")

    def _paired(self, other: "Factor") -> ops.Values:
        if not isinstance(other, Factor):
            raise TypeError("expected another Factor")
        self._check(other)
        return other._values

    def _next(self, values: ops.Values, operation: str) -> "Factor":
        return Factor(self._inputs, values, name=f"{self.name}.{operation}")

    def _binary(self, other: "Factor | float", op: str, reverse: bool = False) -> "Factor":
        first: ops.Values | float = self._values
        if isinstance(other, Factor):
            second: ops.Values | float = self._paired(other)
            label = other.name
        else:
            second = ops.finite(other, "scalar")
            label = repr(second)
        left, right = self.name, label
        if reverse:
            first, second = second, first
            left, right = right, left
        with np.errstate(over="ignore", invalid="ignore"):
            if op == "/":
                values = ops.divide(first, second)
            else:
                ufunc = {"+": np.add, "-": np.subtract, "*": np.multiply}[op]
                values = ufunc(first, second)
        return Factor(self._inputs, values, name=f"({left} {op} {right})")

    def __add__(self, other: "Factor | float") -> "Factor":
        return self._binary(other, "+")

    def __radd__(self, other: float) -> "Factor":
        return self._binary(other, "+", True)

    def __sub__(self, other: "Factor | float") -> "Factor":
        return self._binary(other, "-")

    def __rsub__(self, other: float) -> "Factor":
        return self._binary(other, "-", True)

    def __mul__(self, other: "Factor | float") -> "Factor":
        return self._binary(other, "*")

    def __rmul__(self, other: float) -> "Factor":
        return self._binary(other, "*", True)

    def __truediv__(self, other: "Factor | float") -> "Factor":
        return self._binary(other, "/")

    def __rtruediv__(self, other: float) -> "Factor":
        return self._binary(other, "/", True)

    def __neg__(self) -> "Factor":
        return self * -1.0

    def where(self, selection: Selection) -> "Factor":
        """在排名和分组前限制证券池。池外分值设为 NaN。"""
        if not isinstance(selection, Selection):
            raise TypeError("expected a Selection")
        self._check(selection)
        mask = selection.values
        digest = hashlib.sha256(mask.tobytes()).hexdigest()
        return self._next(np.where(mask, self._values, np.nan), f"where({digest})")

    def lag(self, periods: int = 1) -> "Factor":
        """按 K 线滞后，开头空缺，不跳过停牌。"""
        return self._next(ops.lag(self._values, periods), f"lag({periods})")

    def returns(self, periods: int = 1) -> "Factor":
        """当前值除以滞后值再减一。端点缺失或分母为零时返回 NaN。"""
        previous = ops.lag(self._values, periods)
        return self._next(ops.divide(self._values, previous) - 1, f"returns({periods})")

    def rolling_sum(self, window: int, *, min_periods: int | None = None) -> "Factor":
        """包含当前 K 线的滚动和，默认要求整个窗口有效。"""
        return self._next(
            ops.rolling(self._values, "sum", window, min_periods),
            f"rolling_sum({window},{min_periods})",
        )

    def rolling_mean(self, window: int, *, min_periods: int | None = None) -> "Factor":
        """包含当前 K 线的滚动均值。"""
        return self._next(
            ops.rolling(self._values, "mean", window, min_periods),
            f"rolling_mean({window},{min_periods})",
        )

    def rolling_std(
        self, window: int, *, min_periods: int | None = None, ddof: int = 0
    ) -> "Factor":
        """滚动标准差。ddof 可取 0 或 1，分母为有效数减 ddof。"""
        return self._next(
            ops.rolling(self._values, "std", window, min_periods, ddof),
            f"rolling_std({window},{min_periods},{ddof})",
        )

    def rolling_corr(
        self, other: "Factor", window: int, *, min_periods: int | None = None
    ) -> "Factor":
        """逐证券滚动 Pearson 相关系数，只使用成对有效的观测。"""
        return self._next(
            ops.rolling(self._values, "corr", window, min_periods, other=self._paired(other)),
            f"rolling_corr({other.name},{window},{min_periods})",
        )

    def rank(self, *, ascending: bool = True, pct: bool = True) -> "Factor":
        """按行排名，从 1 开始，同分取平均。默认升序并除以当行有效数。"""
        return self._next(ops.rank(self._values, ascending, pct), f"rank({ascending},{pct})")

    def winsorize(self, lower: float = 0.01, upper: float = 0.99) -> "Factor":
        """按行用线性插值分位数截尾。"""
        return self._next(ops.winsorize(self._values, lower, upper), f"winsorize({lower},{upper})")

    def zscore(self, *, ddof: int = 0) -> "Factor":
        """按行中心化并除以标准差，零方差返回 NaN。"""
        return self._next(ops.zscore(self._values, ddof), f"zscore({ddof})")

    def corr(self, other: "Factor") -> ops.Values:
        """返回每行的截面 Pearson 相关系数，常量或不足两对时为 NaN。"""
        return ops.correlation(self._values, self._paired(other))

    def evaluate(
        self,
        *,
        horizons: Sequence[int] = (1, 5, 10, 20),
        groups: int = 5,
        start: DateLike | None = None,
        end: DateLike | None = None,
        adjustment: str = "raw",
    ) -> "FactorAnalysis":
        """按日末分值评价未来收盘收益。horizons 以交易日计，首尾交易日均包含。

        adjustment 只决定收益标签的价格口径。每期只保留终点不晚于 end 的标签。
        """
        from doribt.research.evaluation import evaluate

        return evaluate(self, horizons, groups, start, end, adjustment)

    def topk(self, k: int, *, largest: bool = True) -> Selection:
        """每行最多选 k 只，分值相同时按证券代码升序取舍，跳过缺失值。"""
        mask = ops.topk(self._values, self._inputs.symbols, k, largest)
        return self._selection(mask, "topk", {"k": k, "largest": largest})

    def _selection(self, mask: ops.Mask, stage: str, params: dict[str, object]) -> Selection:
        raw = mask.tobytes()
        values = np.frombuffer(raw, dtype=np.bool_).reshape(mask.shape)
        proof = _Step(
            encode(
                {
                    "stage": stage,
                    "expression": self.name,
                    "parameters": params,
                    "shape": list(mask.shape),
                    "dtype": mask.dtype.str,
                    "factor_sha256": hashlib.sha256(memoryview(self._values).cast("B")).hexdigest(),
                    "output_sha256": hashlib.sha256(raw).hexdigest(),
                }
            )
        )
        return Selection(self._inputs, (proof,), values)
