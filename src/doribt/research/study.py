"""训练排名、邻域检查、复跑和独立样本外账户。"""

from collections.abc import Mapping
from copy import copy
from dataclasses import dataclass, field, replace
from threading import Lock
from typing import Any

from doribt.provenance import engine_identity
from doribt.reporting.result import BacktestResult
from doribt.research.checkpoint import Journal
from doribt.research.config import RunConfig
from doribt.research.search import Plan
from doribt.research.summary import AccountSummary
from doribt.research.trials import SearchTrial, direction, stability
from doribt.runtime.engine import Backtest


@dataclass(frozen=True, slots=True, eq=False)
class SearchStudy:
    """仅保留试验摘要与复跑所需的共享行情、策略和配置，不存每组的账本。"""

    trials: tuple[SearchTrial, ...]
    objective: str
    maximize: bool
    fingerprint: str
    _plan: Plan = field(repr=False)
    _journal: Journal | None = field(repr=False)
    _test: AccountSummary | None = field(init=False, default=None, repr=False)
    _lock: Lock = field(init=False, default_factory=Lock, repr=False)

    def summary(self) -> tuple[dict[str, Any], ...]:
        """按试验顺序返回独立行。未成功的候选也保留序号、参数、状态与原因。"""
        empty = dict.fromkeys(self._plan.metrics)
        return tuple(empty | item.to_dict() for item in self.trials)

    def _metric(self, metric: str | None) -> str:
        if metric is None:
            return self.objective
        if metric not in self._plan.metrics:
            raise ValueError("metric was not requested in search")
        return metric

    def best(self, metric: str | None = None, *, maximize: bool | None = None) -> SearchTrial:
        """只按训练段有效指标排名。同值取试验顺序最早者，不改变留出期选参。"""
        name = self._metric(metric)
        higher = (
            self.maximize
            if name == self.objective and maximize is None
            else direction(name, maximize)
        )
        scored = (
            (value, item) for item in self.trials if (value := item.stats.get(name)) is not None
        )
        pick = max if higher else min
        try:
            return pick(scored, key=lambda pair: pair[0])[1]
        except ValueError as error:
            raise ValueError(f"no valid training value for {name}") from error

    def stability(self, metric: str | None = None) -> tuple[dict[str, Any], ...]:
        """一次只移动一个参数到相邻候选，返回可用数量、均值及范围，不含自身。"""
        return stability(self._plan.grid, self.trials, self._metric(metric))

    def _chosen(self, trial: SearchTrial | None) -> SearchTrial:
        item = self.best() if trial is None else trial
        if (
            not isinstance(item, SearchTrial)
            or item.status != "ok"
            or not 0 <= item.number < len(self.trials)
            or self.trials[item.number] is not item
        ):
            raise ValueError("expected a successful trial from this study")
        if engine_identity(self._plan.engine._backend(None)) != self._plan.identity:
            raise ValueError("engine or dependencies changed since training")
        return item

    def rerun(self, trial: SearchTrial | None = None) -> BacktestResult:
        """重建一次训练账户并复核摘要与运行指纹，默认选择原目标的最佳参数。"""
        item = self._chosen(trial)
        plan = self._plan
        result = plan.execute(plan.rebuild(item), plan.engine, "train", plan.identity)
        assert item.account is not None
        if plan.summary(result, item.account.name, item.number) != item.account:
            raise ValueError("replay differs from the recorded trial")
        return result

    def _scenarios(self, configs: Mapping[str, RunConfig] | None) -> dict[str, Backtest]:
        engine = self._plan.engine
        if configs is None:
            stress = copy(engine)
            commission, minimum, _ = map(int, engine.costs.compile())
            stress.costs = replace(
                engine.costs,
                commission=commission * 2 / 1_000_000,
                minimum_commission=minimum * 2 / 10_000,
            )
            return {"baseline": engine, "double_commission": stress}
        if not configs or any(not isinstance(k, str) or not k.strip() for k in configs):
            raise ValueError("expected named configurations")
        return {k: engine.with_config(v) for k, v in configs.items()}

    def sensitivity(
        self, configs: Mapping[str, RunConfig] | None = None, *, trial: SearchTrial | None = None
    ) -> dict[str, AccountSummary]:
        """按相同参数重新撮合训练段。默认对比原费率与佣金、最低佣金同时翻倍。"""
        plan = self._plan
        job = plan.rebuild(self._chosen(trial))
        results = {}
        for name, engine in self._scenarios(configs).items():
            identity = engine_identity(engine._backend(None))
            result = plan.execute(job, engine, "sensitivity", identity)
            results[name] = plan.summary(result, name, job.number)
            del result
        return results

    def holdout(self) -> AccountSummary:
        """用预先指定的训练目标选出一组参数，评估留出段一次并复用成功的摘要。"""
        plan = self._plan
        if len(plan.engine.data.sessions) == len(plan.source.data.sessions):
            raise ValueError("search did not reserve holdout_days")
        with self._lock:
            if self._test is not None:
                return self._test

            def evaluate() -> AccountSummary:
                return plan.holdout(self._chosen(None))

            result = self._journal.holdout(evaluate) if self._journal else evaluate()
            object.__setattr__(self, "_test", result)
            return result


@dataclass(frozen=True, slots=True)
class WalkForwardFold:
    """一个完整滚动窗口。winner 是训练段入选试验，test 为独立样本外摘要。"""

    winner: SearchTrial
    test: AccountSummary
    trials: int
    failed: int
    skipped: int
    study_fingerprint: str
