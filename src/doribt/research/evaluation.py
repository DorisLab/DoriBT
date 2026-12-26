"""先独立确定日末分组，再逐期限计算标签和配对统计。未来收益不返回策略输入。"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray

from doribt.market.data import MarketData
from doribt.market.instruments import TradingStatus
from doribt.reporting.analysis import finite
from doribt.research import math_ops as ops
from doribt.research.factors import Factor, _chain
from doribt.research.windows import bars_per_day, bounds
from doribt.validation import DateLike, Number

if TYPE_CHECKING:
    from doribt.reporting.result import BacktestResult
    from doribt.research.group_accounts import GroupComparison
    from doribt.runtime.engine import Backtest

type Counts = NDArray[np.int64]
type Coefficients = dict[int, tuple[float | None, ...]]


@dataclass(frozen=True, slots=True)
class _Horizon:
    days: int
    ic: ops.Values
    rank_ic: ops.Values
    paired: Counts
    means: ops.Values
    counts: Counts


def _buckets(scores: ops.Values, symbols: tuple[str, ...], groups: int) -> Counts:
    # 只有本日可见分值能决定分组。未来缺价不会让其他证券递补。
    result = np.zeros(scores.shape, dtype=np.int64)
    places = np.arange(scores.shape[1])
    for rows in ops.parts(len(scores), ops._BLOCK // scores.shape[1]):
        valid = np.isfinite(scores[rows]).sum(axis=1, keepdims=True)
        order = ops.ordered(scores[rows], symbols, True)
        labels = groups - (places * groups) // np.maximum(valid, 1)
        labels = np.where((valid >= groups) & (places < valid), labels, 0)
        np.put_along_axis(result[rows], order, labels, axis=1)
    return np.frombuffer(result.tobytes(), dtype=np.int64).reshape(result.shape)


def _reduce(membership: Counts, groups: int, returns: ops.Values | None = None) -> Counts:
    width = groups + 1
    rows = len(membership)
    keys = membership + np.arange(rows, dtype=np.int64)[:, None] * width
    if returns is None:
        counts = np.bincount(keys.ravel(), minlength=rows * width)
    else:
        counts = np.bincount(keys[np.isfinite(returns)], minlength=rows * width)
    return counts.reshape(rows, width)[:, 1:].astype(np.int64, copy=False)


def _distribution(
    membership: Counts, groups: int, returns: ops.Values
) -> tuple[ops.Values, Counts]:
    counts = _reduce(membership, groups, returns)
    width = groups + 1
    keys = membership + np.arange(len(membership), dtype=np.int64)[:, None] * width
    totals = np.bincount(
        keys.ravel(), weights=np.nan_to_num(returns).ravel(), minlength=len(returns) * width
    ).reshape(len(returns), width)[:, 1:]
    return ops.divide(totals, counts.astype(float)), counts


def _measure(
    scores: ops.Values, prices: ops.Values, membership: Counts, groups: int, h: int
) -> _Horizon:
    size = len(scores)
    ic = np.full(size, np.nan)
    rank_ic = np.full(size, np.nan)
    paired = np.zeros(size, dtype=np.int64)
    counts = np.zeros((size, groups), dtype=np.int64)
    means = np.full((size, groups), np.nan)
    for rows in ops.parts(size - h, ops._BLOCK // scores.shape[1]):
        future = prices[rows.start + h : rows.stop + h]
        labels = ops.divide(future, prices[rows]) - 1
        valid = np.isfinite(scores[rows]) & np.isfinite(labels)
        paired[rows] = valid.sum(axis=1)
        x = np.where(valid, scores[rows], np.nan)
        y = np.where(valid, labels, np.nan)
        ic[rows] = ops.correlation(x, y)
        rank_ic[rows] = ops.correlation(ops.rank(x, pct=False), ops.rank(y, pct=False))
        means[rows], counts[rows] = _distribution(membership[rows], groups, y)
    return _Horizon(h, ic, rank_ic, paired, means, counts)


def _mean(values: ops.Values) -> float | None:
    observed = values[np.isfinite(values)]
    return float(observed.mean()) if observed.size else None


def _summary(values: ops.Values) -> tuple[int, float | None, float | None]:
    observed = values[np.isfinite(values)]
    n = len(observed)
    mean = _mean(observed)
    sd = float(observed.std(ddof=1)) if n > 1 else 0
    ir = mean / sd if mean is not None and sd > np.finfo(float).eps * 8 else None
    return n, mean, ir


@dataclass(frozen=True, slots=True, eq=False)
class FactorAnalysis:
    """日末因子报告。分组编号从低分 1 到高分 groups，0 表示未入组。"""

    name: str
    sessions: tuple[date, ...]
    groups: int
    adjustment: str
    _data: MarketData = field(repr=False)
    _start: int = field(repr=False)
    _membership: Counts = field(repr=False)
    _sizes: Counts = field(repr=False)
    _active: Counts = field(repr=False)
    _valid: Counts = field(repr=False)
    _series: tuple[_Horizon, ...] = field(repr=False)
    _score_hash: str = field(repr=False)

    @property
    def horizons(self) -> tuple[int, ...]:
        """评价期限，单位为交易日。"""
        return tuple(s.days for s in self._series)

    @property
    def membership(self) -> Counts:
        """只读的交易日 × 证券分组矩阵，列顺序与输入一致。"""
        return self._membership.view()

    def coverage(self) -> tuple[dict[str, Any], ...]:
        """逐日给出可交易数、有效分值、分值覆盖率和各期限有效对数。"""
        return tuple(
            {
                "date": session.isoformat(),
                "active": int(self._active[i]),
                "valid": int(self._valid[i]),
                "coverage": float(self._valid[i] / self._active[i]) if self._active[i] else None,
                "paired": {
                    s.days: int(s.paired[i]) if i + s.days < len(self.sessions) else None
                    for s in self._series
                },
            }
            for i, session in enumerate(self.sessions)
        )

    def ic(self) -> Coefficients:
        """各期限每个交易日的 Pearson IC，未到期、常量或样本不足时为 None。"""
        return {s.days: tuple(finite(float(x)) for x in s.ic) for s in self._series}

    def rank_ic(self) -> Coefficients:
        """配对删除缺失值后重新排名的 Spearman IC，同分取平均名次。"""
        return {s.days: tuple(finite(float(x)) for x in s.rank_ic) for s in self._series}

    def group_returns(self) -> tuple[dict[str, Any], ...]:
        """完整时间窗口内，各组可观察收益的等权均值及其样本数。"""
        return tuple(
            {
                "date": self.sessions[i].isoformat(),
                "end": self.sessions[i + s.days].isoformat(),
                "horizon": s.days,
                "group": g + 1,
                "members": int(self._sizes[i, g]),
                "observations": int(s.counts[i, g]),
                "return": finite(float(s.means[i, g])),
            }
            for s in self._series
            for i in range(len(self.sessions) - s.days)
            for g in range(self.groups)
        )

    def turnover(self) -> tuple[dict[str, Any], ...]:
        """相邻两日等权成员的单边换手，含现金，以调仓前后目标权重计算。"""
        same = self._membership[1:] == self._membership[:-1]
        overlap = _reduce(np.where(same, self._membership[1:], 0), self.groups)
        denominator = np.maximum(self._sizes[1:], self._sizes[:-1])
        changes = np.where(denominator > 0, 1 - overlap / np.maximum(denominator, 1), 0)
        return tuple(
            {
                "date": self.sessions[i].isoformat(),
                "group": g + 1,
                "turnover": float(changes[i - 1, g]) if i else None,
            }
            for i in range(len(self.sessions))
            for g in range(self.groups)
        )

    def decay(self) -> tuple[dict[str, Any], ...]:
        """按期限汇总日均 IC、Rank IC、未年化 ICIR、各组均值和同日高低组收益差。"""
        rows = []
        for s in self._series:
            days, ic, ir = _summary(s.ic)
            ranked, rank, rank_ir = _summary(s.rank_ic)
            rows.append(
                {
                    "horizon": s.days,
                    "pairs": int(s.paired.sum()),
                    "ic_days": days,
                    "ic": ic,
                    "icir": ir,
                    "rank_ic_days": ranked,
                    "rank_ic": rank,
                    "rank_icir": rank_ir,
                    "group_returns": [_mean(s.means[:, g]) for g in range(self.groups)],
                    "spread": _mean(s.means[:, -1] - s.means[:, 0]) if self.groups > 1 else None,
                }
            )
        return tuple(rows)

    def compare(
        self, engine: "Backtest", *, horizon: int = 1, budget: Number = 1.0, sizing: str = "close"
    ) -> tuple["GroupComparison", ...]:
        """在同一组不重叠窗口上，对照理论复合收益与逐组独立撮合后的净收益。"""
        from doribt.research.group_accounts import compare

        return compare(self, engine, horizon, budget, sizing)

    def backtest(
        self,
        engine: "Backtest",
        *,
        group: int,
        horizon: int = 1,
        budget: Number = 1.0,
        sizing: str = "close",
    ) -> "BacktestResult":
        """按 compare 的决策日重建指定组的完整账户。"""
        from doribt.research.group_accounts import schedule

        return schedule(self, engine, horizon, budget, sizing).run(group)


def evaluate(
    factor: Factor,
    horizons: Sequence[int],
    groups: int,
    start: DateLike | None,
    end: DateLike | None,
    adjustment: str,
) -> FactorAnalysis:
    inputs = factor._inputs
    data = inputs._prepared.data
    first, stop = bounds(data, start, end)
    if ops.positive(groups, "groups") > len(data.symbols):
        raise ValueError("groups must not exceed the number of symbols")
    if not isinstance(horizons, Sequence) or isinstance(horizons, (str, bytes)) or not horizons:
        raise ValueError("horizons must be a sequence of positive integers")
    periods = tuple(ops.positive(h, "horizon") for h in horizons)
    if len(set(periods)) != len(periods):
        raise ValueError("duplicate horizons")
    if adjustment not in ("raw", "chain"):
        raise ValueError("adjustment must be 'raw' or 'chain'")
    step = bars_per_day(data)
    last = slice((first + 1) * step - 1, stop * step, step)
    scores = factor.values[last]
    members = _buckets(scores, data.symbols, groups)
    tradable = inputs.status[last] == TradingStatus.TRADING
    prices = np.where(tradable, inputs.prices()[last], np.nan)
    if adjustment == "chain":
        _chain(inputs, prices, start=first, daily=True)
    series = tuple(_measure(scores, prices, members, groups, h) for h in periods)
    return FactorAnalysis(
        factor.name,
        data.sessions[first:stop],
        groups,
        adjustment,
        data,
        first,
        members,
        _reduce(members, groups),
        tradable.sum(axis=1, dtype=np.int64),
        np.isfinite(scores).sum(axis=1, dtype=np.int64),
        series,
        hashlib.sha256(scores.tobytes()).hexdigest(),
    )
