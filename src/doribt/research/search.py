"""按候选顺序构造目标。每个账户执行完立即归约，只把参数和摘要带出工作线程。"""

import inspect
from collections.abc import Callable, Mapping, Sequence
from copy import copy
from dataclasses import asdict, dataclass
from itertools import batched
from pathlib import Path
from typing import TYPE_CHECKING, cast

from doribt.kernels.execution import executor
from doribt.provenance import EngineIdentity, callable_info, engine_identity
from doribt.reporting.result import BacktestResult
from doribt.research.checkpoint import Journal
from doribt.research.components import StrategyInputs
from doribt.research.math_ops import positive
from doribt.research.parameters import Scalar
from doribt.research.summary import AccountSummary, annualization, metric_names, summarize
from doribt.research.trials import Axes, Grid, SearchTrial, direction, trial
from doribt.research.windows import tail, target_digest, window
from doribt.runtime.batch import Batch, Target, _ordered, _parallel
from doribt.runtime.engine import Backtest
from doribt.runtime.targets import PositionTargets, WeightTargets
from doribt.serialization import digest

if TYPE_CHECKING:
    from doribt.research.study import SearchStudy

type Strategy = Callable[..., Target | None]
type Constraint = Callable[[dict[str, Scalar]], bool]


def _check_strategy(
    strategy: Strategy, kind: str, params: Mapping[str, Scalar], constraint: Constraint | None
) -> None:
    if kind not in ("targets", "callback"):
        raise ValueError("kind must be 'targets' or 'callback'")
    if constraint is not None and not callable(constraint):
        raise TypeError("constraint must be callable")
    try:
        inspect.signature(strategy).bind(None, **params)
    except (TypeError, ValueError) as error:
        raise ValueError(f"strategy must accept inputs and supplied parameters: {error}") from error


def _inputs(engine: Backtest, workers: int, kind: str) -> StrategyInputs:
    backend = engine._backend(None)
    positive(workers, "workers")
    executor(backend)
    inputs = StrategyInputs(engine)
    if workers > 1:
        if kind != "targets":
            raise ValueError("workers > 1 requires a target factory")
        bar_execution = engine.execution is not None or engine.data.clock is not None
        _parallel((), inputs._prepared, backend, bar_execution)
    return inputs


def _journal(
    path: str | Path | None,
    resume: bool,
    key: str | None,
    fingerprint: str,
    metrics: tuple[str, ...],
) -> Journal | None:
    if type(resume) is not bool:
        raise ValueError("resume must be boolean")
    if path is None:
        if resume:
            raise ValueError("resume requires a checkpoint path")
        return None
    if not isinstance(key, str) or not key.strip():
        raise ValueError("checkpoint requires an explicit study_key for external state")
    return Journal(Path(path).resolve(), fingerprint, metrics)


@dataclass(frozen=True, slots=True)
class Job:
    number: int
    target: Target | None


@dataclass(frozen=True)
class Plan:
    engine: Backtest
    source: Backtest
    grid: Grid
    strategy: Strategy
    kind: str
    constraint: Constraint | None
    workers: int
    metrics: tuple[str, ...]
    periods: float
    rate: float
    identity: EngineIdentity
    factory: dict[str, object]

    def params(self, number: int) -> dict[str, Scalar]:
        return self.grid.parameters(self.grid.indices[number])

    def target(self, inputs: StrategyInputs, number: int) -> Target:
        target = self.strategy(inputs, **self.params(number))
        if type(target) not in (PositionTargets, WeightTargets):
            raise TypeError("strategy must return built-in PositionTargets or WeightTargets")
        assert target is not None
        target.validate(inputs._prepared.data)
        return target

    def _failed(self, number: int, error: Exception) -> SearchTrial:
        return trial(self.grid, number, "failed", error=f"{type(error).__name__}: {error}")

    def prepare(self, inputs: StrategyInputs, number: int) -> Job | SearchTrial:
        try:
            if self.constraint is not None:
                eligible = self.constraint(self.params(number))
                if type(eligible) is not bool:
                    raise TypeError("constraint must return bool")
                if not eligible:
                    return trial(self.grid, number, "skipped", error="constraint")
            return Job(number, self.target(inputs, number) if self.kind == "targets" else None)
        except MemoryError:
            raise
        except Exception as error:
            return self._failed(number, error)

    def execute(
        self, job: Job, engine: Backtest, phase: str, identity: EngineIdentity
    ) -> BacktestResult:
        params = self.params(job.number)
        details = {
            "phase": phase,
            "number": job.number,
            "parameters": params,
            "strategy": self.factory,
            "kind": self.kind,
        }
        workers = self.workers if phase == "train" else 1
        batch = Batch(identity, f"trial-{job.number}", len(self.grid.indices), workers, details)
        if job.target is None:
            callback = cast(Callable[..., None], self.strategy)
            return engine._run(callback, params, None, engine._backend(None), batch)
        return engine._run(job.target, None, None, engine._backend(None), batch)

    def summary(self, result: BacktestResult, name: str, number: int) -> AccountSummary:
        return summarize(result, name, self.metrics, self.periods, self.rate, self.params(number))

    def evaluate(self, value: Job | SearchTrial) -> SearchTrial:
        if isinstance(value, SearchTrial):
            return value
        try:
            sha = target_digest(value.target) if value.target is not None else None
            result = self.execute(value, self.engine, "train", self.identity)
            row = self.summary(result, f"trial-{value.number}", value.number)
            return trial(self.grid, value.number, "ok", account=row, target_sha256=sha)
        except MemoryError:
            raise
        except Exception as error:
            return self._failed(value.number, error)

    def batch(self, numbers: tuple[int, ...], inputs: StrategyInputs) -> tuple[SearchTrial, ...]:
        jobs = tuple(self.prepare(inputs, i) for i in numbers)
        if self.workers > 1:
            items = tuple(
                (str(j.number), j.target)
                for j in jobs
                if isinstance(j, Job) and j.target is not None
            )
            _parallel(items, inputs._prepared, self.engine._backend(None), True)
        return tuple(_ordered(jobs, self.evaluate, self.workers))

    def rebuild(self, chosen: SearchTrial) -> Job:
        if self.kind == "callback":
            return Job(chosen.number, None)
        target = self.target(StrategyInputs(self.engine), chosen.number)
        if target_digest(target) != chosen.target_sha256:
            raise ValueError("regenerated targets differ from the training trial")
        return Job(chosen.number, target)

    def holdout(self, chosen: SearchTrial) -> AccountSummary:
        first = len(self.engine.data.sessions)
        test = window(self.source, first, len(self.source.data.sessions))
        target = None
        if self.kind == "targets":
            full = self.target(StrategyInputs(copy(self.source)), chosen.number)
            assert chosen.target_sha256 is not None
            target = tail(full, test.data, len(self.engine.data.timeline), chosen.target_sha256)
        result = self.execute(Job(chosen.number, target), test, "holdout", self.identity)
        return self.summary(result, f"holdout-{chosen.number}", chosen.number)

    def fingerprint(self, **settings: object) -> str:
        execution = self.engine.execution
        return digest(
            {
                "schema": 1,
                "market": self.source.data.fingerprint,
                "training": self.engine.data.fingerprint,
                "strategy": self.factory,
                "kind": self.kind,
                "constraint": callable_info(self.constraint)
                if self.constraint is not None
                else None,
                "identity": asdict(self.identity),
                "backend": self.engine._backend(None),
                "cash": self.engine._initial_cash,
                "costs": asdict(self.engine.costs),
                "execution": asdict(execution) if execution else None,
                "slippage": type(execution.slippage).__name__ if execution else None,
                "config": self.engine.config is not None,
                "workers": self.workers,
                "metrics": self.metrics,
                "periods": self.periods,
                "rate": self.rate,
                "axes": self.grid.axes,
                **settings,
            }
        )


def search(
    engine: Backtest,
    strategy: Strategy,
    params: Axes,
    metrics: Sequence[str] | None,
    kind: str,
    method: str,
    n_trials: int | None,
    seed: int | None,
    constraint: Constraint | None,
    objective: str | None,
    maximize: bool | None,
    holdout_days: int,
    batch_size: int,
    workers: int,
    periods: float,
    rate: float,
    checkpoint: str | Path | None,
    resume: bool,
    study_key: str | None,
) -> "SearchStudy":
    from doribt.research.study import SearchStudy

    names = metric_names(metrics)
    primary = names[0] if objective is None else objective
    if primary not in names:
        raise ValueError("objective must be one of the requested metrics")
    higher = direction(primary, maximize)
    annualization(periods, rate)
    positive(batch_size, "batch_size")
    grid = Grid.create(params, method, n_trials, seed)
    _check_strategy(strategy, kind, grid.parameters(0), constraint)
    size = len(engine.data.sessions)
    if type(holdout_days) is not int or not 0 <= holdout_days < size:
        raise ValueError("holdout_days must leave at least one training day")
    active = window(engine, 0, size - holdout_days)
    inputs = _inputs(active, workers, kind)
    identity = engine_identity(active._backend(None))
    plan = Plan(
        active,
        copy(engine),
        grid,
        strategy,
        kind,
        constraint,
        workers,
        names,
        periods,
        rate,
        identity,
        callable_info(strategy),
    )
    fingerprint = plan.fingerprint(
        method=method,
        n_trials=n_trials,
        seed=seed,
        objective=primary,
        maximize=higher,
        study_key=study_key,
    )
    journal = _journal(checkpoint, resume, study_key, fingerprint, names)
    done = journal.load(resume, grid) if journal else []
    for numbers in batched(range(len(done), len(grid.indices)), batch_size, strict=False):
        batch = plan.batch(numbers, inputs)
        if journal:
            journal.save(batch)
        done.extend(batch)
    return SearchStudy(tuple(done), primary, higher, fingerprint, plan, journal)
