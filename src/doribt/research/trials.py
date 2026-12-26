"""候选顺序、参数快照、试验摘要与相邻网格。"""

import json
import keyword
import math
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from random import Random
from typing import Any, Literal

from doribt.research.math_ops import positive
from doribt.research.parameters import Scalar
from doribt.research.summary import AccountSummary
from doribt.serialization import encode

type Axes = Mapping[str, Sequence[Scalar]]
type Status = Literal["ok", "failed", "skipped"]

_HIGHER = frozenset(
    (
        "total_return",
        "annual_return",
        "sharpe",
        "sortino",
        "final_equity",
        "final_cash",
        "fill_count",
        "return_periods",
    )
)


def direction(metric: str, maximize: bool | None) -> bool:
    if maximize is None:
        return metric in _HIGHER
    if type(maximize) is not bool:
        raise ValueError("maximize must be boolean")
    return maximize


def _axis(name: str, values: Sequence[Scalar]) -> tuple[Scalar, ...]:
    if not isinstance(name, str) or not name.isidentifier() or keyword.iskeyword(name):
        raise ValueError("parameter names must be valid keyword arguments")
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)) or not values:
        raise ValueError(f"{name}: expected a non-empty sequence of parameter values")
    axis = tuple(values)
    for v in axis:
        if type(v) not in (int, float, str, bool) or isinstance(v, float) and not math.isfinite(v):
            raise ValueError(f"{name}: expected finite scalar parameters")
    if len(set(axis)) != len(axis):
        raise ValueError(f"{name}: duplicate parameter value")
    return axis


@dataclass(frozen=True, slots=True)
class Grid:
    axes: tuple[tuple[str, tuple[Scalar, ...]], ...]
    indices: Sequence[int]

    @classmethod
    def create(cls, params: Axes, method: str, n_trials: int | None, seed: int | None) -> "Grid":
        if not isinstance(params, Mapping) or not params:
            raise ValueError("params must be a non-empty mapping")
        axes = tuple((name, _axis(name, values)) for name, values in params.items())
        total = math.prod(len(a) for _, a in axes)
        if total > sys.maxsize:
            raise ValueError("grid size exceeds platform index range")
        grid = range(total)
        if method == "grid":
            if n_trials is not None or seed is not None:
                raise ValueError("n_trials and seed apply only to random search")
            return cls(axes, grid)
        if method != "random":
            raise ValueError("method must be 'grid' or 'random'")
        if n_trials is None or positive(n_trials, "n_trials") > total or type(seed) is not int:
            raise ValueError("random search requires integer seed and 1 <= n_trials <= grid size")
        return cls(axes, tuple(Random(seed).sample(grid, n_trials)))

    def parameters(self, index: int) -> dict[str, Scalar]:
        # 最右侧参数变化最快，仅为当前候选生成参数字典。
        values = {}
        for name, axis in reversed(self.axes):
            index, place = divmod(index, len(axis))
            values[name] = axis[place]
        return {name: values[name] for name, _ in self.axes}

    def neighbors(self, index: int) -> Iterator[int]:
        stride = 1
        for _, axis in reversed(self.axes):
            place = (index // stride) % len(axis)
            if place > 0:
                yield index - stride
            if place + 1 < len(axis):
                yield index + stride
            stride *= len(axis)


@dataclass(frozen=True, slots=True)
class SearchTrial:
    """一组参数的训练结果。number 为从零开始的试验序号，index 为原网格位置。"""

    number: int
    index: int
    status: Status
    _parameters: str = field(repr=False)
    account: AccountSummary | None = None
    error: str | None = None
    target_sha256: str | None = None

    @property
    def parameters(self) -> dict[str, Scalar]:
        """返回独立参数副本。"""
        values: dict[str, Scalar] = json.loads(self._parameters)
        return values

    @property
    def stats(self) -> Mapping[str, float | int | None]:
        """返回训练指标。失败或不满足约束的候选没有指标。"""
        return self.account.stats if self.account else {}

    def to_dict(self) -> dict[str, Any]:
        """将账户指标、参数和失败信息展开成可序列化的行。"""
        row = self.account.to_dict() if self.account else {"parameters": self.parameters}
        return row | {
            "number": self.number,
            "index": self.index,
            "status": self.status,
            "error": self.error,
            "target_sha256": self.target_sha256,
        }


def trial(
    grid: Grid,
    number: int,
    status: Status,
    *,
    error: str | None = None,
    account: AccountSummary | None = None,
    target_sha256: str | None = None,
) -> SearchTrial:
    index = grid.indices[number]
    params = account._parameters if account else encode(grid.parameters(index))
    return SearchTrial(number, index, status, params, account, error, target_sha256)


def stability(
    grid: Grid, trials: tuple[SearchTrial, ...], metric: str
) -> tuple[dict[str, Any], ...]:
    available = {t.index: t.stats.get(metric) for t in trials}
    rows = []
    for item in trials:
        neighbors = list(grid.neighbors(item.index))
        scores = [v for i in neighbors if (v := available.get(i)) is not None]
        rows.append(
            {
                "number": item.number,
                "parameters": item.parameters,
                "status": item.status,
                "metric": metric,
                "value": available[item.index],
                "possible_neighbors": len(neighbors),
                "valid_neighbors": len(scores),
                "mean": math.fsum(scores) / len(scores) if scores else None,
                "min": min(scores, default=None),
                "max": max(scores, default=None),
            }
        )
    return tuple(rows)
