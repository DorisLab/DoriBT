"""独立参数账户。顺序交付，限制并发在途账本，线程只用于完整编译目标。"""

from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import batched

from doribt.kernels.compiled import PreparedData
from doribt.kernels.execution import executor
from doribt.provenance import EngineIdentity, engine_identity
from doribt.reporting.result import BacktestResult
from doribt.runtime.execution_audit import jit_enabled
from doribt.runtime.targets import PositionTargets, WeightTargets

type Target = PositionTargets | WeightTargets
type Item = tuple[str, Target]
type Outcome = tuple[str, BacktestResult]


@dataclass(frozen=True)
class Batch:
    identity: EngineIdentity
    name: str
    count: int
    workers: int

    search: dict[str, object] | None = None

    def describe(self) -> dict[str, object]:
        info: dict[str, object] = {"name": self.name, "count": self.count, "workers": self.workers}
        if self.search is not None:
            info["search"] = self.search
        return info


def _parallel(
    items: tuple[Item, ...], prepared: PreparedData, backend: str, bar_execution: bool
) -> None:
    data = prepared.data
    if not jit_enabled(backend) or not bar_execution or data.actions:
        raise ValueError("workers > 1 requires fully compiled Numba targets")
    from doribt.kernels.scheduled_loop import compiled_schedule
    from doribt.kernels.target_loop import compiled_targets

    # 在调用线程完成运行时注册及只读数据准备，不让多个线程并发注册相同 JIT 函数。
    if (
        not data.rules.has_buy_limits
        and data.clock is None
        and any(type(t) is PositionTargets for _, t in items)
    ):
        compiled_targets()
    if (
        data.rules.has_buy_limits
        or data.clock is not None
        or any(type(t) is WeightTargets for _, t in items)
    ):
        compiled_schedule()
    _ = prepared.columns, prepared.provenance_json, prepared.intrabar, prepared.daily_limits


def _ordered[T, R](items: tuple[T, ...], evaluate: Callable[[T], R], workers: int) -> Iterator[R]:
    if workers == 1:
        for item in items:
            yield evaluate(item)
        return
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for group in batched(items, min(workers, len(items)), strict=False):
            yield from pool.map(evaluate, group)


def batch_results(
    cases: Mapping[str, Target],
    prepared: PreparedData,
    backend: str,
    workers: int,
    bar_execution: bool,
    run: Callable[[Target, Batch], BacktestResult],
) -> Iterator[Outcome]:
    if type(workers) is not int or workers < 1:
        raise ValueError("workers must be a positive integer")
    items = tuple(cases.items())
    if not items:
        raise ValueError("at least one named target is required")
    for name, target in items:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("each case must have a non-empty name")
        if type(target) not in (PositionTargets, WeightTargets):
            raise TypeError("each case must be a built-in PositionTargets or WeightTargets")
        target.validate(prepared.data)
    executor(backend)
    if workers > 1:
        _parallel(items, prepared, backend, bar_execution)
    identity = engine_identity(backend)

    def evaluate(item: Item) -> Outcome:
        name, target = item
        try:
            return name, run(target, Batch(identity, name, len(items), workers))
        except Exception as error:
            error.add_note(f"DoriBT 批次账户 {name!r}")
            raise

    return _ordered(items, evaluate, workers)
