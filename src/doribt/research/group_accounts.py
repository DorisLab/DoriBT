"""非重叠决策窗口。理论收益与真实账户共用事先固定的成员、权重预算和日历。"""

from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from doribt.reporting.analysis import finite
from doribt.reporting.result import BacktestResult
from doribt.research.evaluation import FactorAnalysis, _Horizon
from doribt.research.math_ops import positive
from doribt.research.summary import AccountSummary, summarize
from doribt.research.windows import bars_per_day, window
from doribt.runtime.engine import Backtest
from doribt.runtime.targets import WeightTargets
from doribt.serialization import encode
from doribt.validation import Number, ratio


@dataclass(frozen=True, slots=True)
class GroupComparison:
    """一组的非重叠理论路径与实际回测。任何已分配成员缺少收益时理论复合值为空。"""

    group: int
    horizon: int
    windows: int
    missing_windows: int
    cash_windows: int
    theoretical_return: float | None
    account: AccountSummary

    @property
    def net_return(self) -> float | None:
        """受费用、滑点和交易规则约束后的账户总收益。"""
        return self.account.stats["total_return"]

    def to_dict(self) -> dict[str, Any]:
        """返回可序列化的对账行，保留未成交原因和统计口径。"""
        return self.account.to_dict() | {
            "group": self.group,
            "horizon": self.horizon,
            "windows": self.windows,
            "missing_windows": self.missing_windows,
            "cash_windows": self.cash_windows,
            "theoretical_return": self.theoretical_return,
            "net_return": self.net_return,
        }


@dataclass(frozen=True)
class Schedule:
    analysis: FactorAnalysis
    engine: Backtest
    series: _Horizon
    decisions: NDArray[np.int64]
    ppm: int
    sizing: str

    def _properties(self, group: int) -> dict[str, object]:
        return {
            "group": group,
            "groups": self.analysis.groups,
            "horizon": self.series.days,
            "budget": self.ppm / 1_000_000,
            "sizing": self.sizing,
            "label_adjustment": self.analysis.adjustment,
        }

    def run(self, group: int) -> BacktestResult:
        if positive(group, "group") > self.analysis.groups:
            raise ValueError("group exceeds the evaluated group count")
        data = self.engine.data
        step = bars_per_day(data)
        members = self.analysis.membership[self.decisions] == group
        sizes = members.sum(axis=1, keepdims=True)
        weights = members * ((self.ppm // np.maximum(1, sizes)) / 1_000_000)
        events = (self.decisions + 1) * step - 1
        # 每个调仓日收盘才发出目标，直到下次调仓都沿用它。最后一日不强制清仓。
        index = np.searchsorted(events, np.arange(len(data.timeline)), side="right")
        values = np.vstack((np.zeros((1, len(data.symbols))), weights))[index]
        target = WeightTargets(
            sessions=data.timeline,
            weights={s: values[:, i] for i, s in enumerate(data.symbols)},
            sizing=self.sizing,
            rebalance_on=tuple(data.timeline[i] for i in events),
        )
        proof = {
            "market_sha256": data.fingerprint,
            "steps": [
                {
                    "stage": "factor_group",
                    "expression": self.analysis.name,
                    "factor_sha256": self.analysis._score_hash,
                    "parameters": self._properties(group),
                }
            ],
        }
        object.__setattr__(target, "_composition", encode(proof))
        return self.engine.run(target)

    def compare(self, group: int) -> GroupComparison:
        info = self._properties(group)
        row = summarize(self.run(group), f"group-{group}", None, 252, 0.0, info)
        sizes = self.analysis._sizes[self.decisions, group - 1]
        observed = self.series.counts[self.decisions, group - 1]
        budget = (self.ppm // np.maximum(1, sizes)) * sizes / 1_000_000
        missing = int(np.count_nonzero((budget > 0) & (sizes != observed)))
        theoretical = None
        if not missing:
            returns = self.series.means[self.decisions, group - 1]
            with np.errstate(over="ignore"):
                theoretical = finite(
                    float(np.prod(1 + budget * np.where(budget > 0, returns, 0)) - 1)
                )
        return GroupComparison(
            group,
            self.series.days,
            len(sizes),
            missing,
            int(np.count_nonzero(budget == 0)),
            theoretical,
            row,
        )


def schedule(
    analysis: FactorAnalysis, engine: Backtest, horizon: int, budget: Number, sizing: str
) -> Schedule:
    if engine.data.fingerprint != analysis._data.fingerprint:
        raise ValueError("backtest and factor must use the same market data")
    if positive(horizon, "horizon") not in analysis.horizons:
        raise ValueError("horizon was not evaluated")
    periods = (len(analysis.sessions) - 1) // horizon
    if not periods:
        raise ValueError("at least one complete horizon is required")
    selected = analysis._series[analysis.horizons.index(horizon)]
    start = analysis._start
    active = window(engine, start, start + periods * horizon + 1)
    decisions = np.arange(periods, dtype=np.int64) * horizon
    return Schedule(analysis, active, selected, decisions, ratio(budget, "budget"), sizing)


def compare(
    analysis: FactorAnalysis, engine: Backtest, horizon: int, budget: Number, sizing: str
) -> tuple[GroupComparison, ...]:
    plan = schedule(analysis, engine, horizon, budget, sizing)
    return tuple(plan.compare(g) for g in range(1, analysis.groups + 1))
