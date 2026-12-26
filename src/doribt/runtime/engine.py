"""运行入口。只复用只读输入，逐个账户构造交易和研究状态。"""

from collections.abc import Callable, Iterator, Mapping, Sequence
from copy import copy
from dataclasses import replace
from typing import cast

from doribt.accounting.costs import Costs
from doribt.kernels.compiled import PreparedData, prepare
from doribt.market.clock import time_points
from doribt.market.data import MarketData
from doribt.provenance import bind_strategy, parameters_copy, run_info
from doribt.reporting.result import BacktestResult
from doribt.research.config import RunConfig
from doribt.research.outputs import Recorder
from doribt.research.parameters import ParameterSet
from doribt.runtime.batch import Batch, Target, batch_results
from doribt.runtime.context import Context
from doribt.runtime.daily import _Run
from doribt.runtime.execution_audit import execution_audit
from doribt.runtime.execution_plan import RunDriver, target_run
from doribt.runtime.slippage import BarExecution
from doribt.runtime.targets import PositionTargets, WeightTargets
from doribt.validation import DateLike, Number, amount


def _schedule(
    driver: RunDriver, strategy: Callable[..., None], dates: Sequence[DateLike]
) -> dict[str, object]:
    if isinstance(strategy, (PositionTargets, WeightTargets)) or not isinstance(driver, _Run):
        raise ValueError("decision_on is for strategy callbacks only")
    points = time_points(dates)
    requested = frozenset(points)
    indices = frozenset(i for i, point in enumerate(driver.data.timeline) if point in requested)
    if len(indices) != len(requested):
        raise ValueError("decision_on must use timestamps from the market timeline")
    driver.callback_indices = indices
    return {"decision_on": points}


class Backtest:
    """以日线或分钟线回放一个只做多的现金账户，所有证券共享资金。

    策略在 bar 结束时决策，新委托最早在下一根 bar 撮合。
    原始价格、交易日历、分时段生效的规则和公司行动由 MarketData 提供。
    """

    def __init__(
        self,
        data: MarketData,
        *,
        initial_cash: Number | None = None,
        costs: Costs | None = None,
        execution: BarExecution | None = None,
        config: RunConfig | None = None,
    ) -> None:
        if config is not None:
            if initial_cash is not None or costs is not None or execution is not None:
                raise ValueError("config cannot be combined with individual runtime settings")
            initial_cash, costs, execution = config.initial_cash, config.costs, config.execution
        self.config = config
        self.data = data
        self._initial_cash = amount(
            100_000 if initial_cash is None else initial_cash, "initial_cash"
        )
        if not self._initial_cash:
            raise ValueError("initial_cash must be positive")
        self.costs = costs or Costs()
        self.execution = execution
        if self.execution is None and data.clock is None and data.rules.has_buy_limits:
            raise ValueError("daily buy limits require RunConfig or BarExecution")
        if (self.execution is not None or data.clock) and self.costs.slippage_ticks:
            raise ValueError("use BarExecution.slippage instead of Costs.slippage_ticks")
        self._prepared: PreparedData | None = None

    @property
    def initial_cash(self) -> float:
        return self._initial_cash / 10_000

    def _inputs(self) -> PreparedData:
        if self._prepared is None or self._prepared.data is not self.data:
            self._prepared = prepare(self.data)
        return self._prepared

    def with_config(self, config: RunConfig) -> "Backtest":
        """在同一份行情上换配置。复用只读行情和规则，不继承任何账户状态。"""
        if not isinstance(config, RunConfig):
            raise TypeError("with_config requires a RunConfig")
        other = Backtest(self.data, config=config)
        other._prepared = self._inputs()
        return other

    def run_many(
        self,
        cases: Mapping[str, Target],
        *,
        backend: str | None = None,
        workers: int = 1,
    ) -> dict[str, BacktestResult]:
        """按输入顺序返回多个具名内置目标的完整独立账户。"""
        return dict(self.iter_many(cases, backend=backend, workers=workers))

    def iter_many(
        self,
        cases: Mapping[str, Target],
        *,
        backend: str | None = None,
        workers: int = 1,
    ) -> Iterator[tuple[str, BacktestResult]]:
        """按输入顺序逐个产出 (名称, 结果)。workers 大于 1 时要求完整的 Numba 编译路径。"""
        selected = self._backend(backend)
        prepared = self._inputs()
        engine = copy(self)

        def run(target: Target, batch: Batch) -> BacktestResult:
            return engine._run(target, None, None, selected, batch)

        bar_execution = self.execution is not None or self.data.clock is not None
        return batch_results(cases, prepared, selected, workers, bar_execution, run)

    def _backend(self, backend: str | None) -> str:
        if backend is None:
            return self.config.backend if self.config else "python"
        return backend

    def run(
        self,
        strategy: Callable[..., None],
        *,
        parameters: Mapping[str, object] | None = None,
        parameter_schema: ParameterSet | None = None,
        backend: str | None = None,
        decision_on: Sequence[DateLike] | None = None,
    ) -> BacktestResult:
        """回放一个独立账户并返回 BacktestResult。

        函数策略可用 decision_on 指定回调时点。其他 bar 仍处理撮合、结算与估值。
        预计算目标须覆盖完整时间轴，不接受 decision_on。
        """
        if isinstance(strategy, (PositionTargets, WeightTargets)):
            strategy.validate(self.data)
        return self._run(
            strategy, parameters, parameter_schema, self._backend(backend), None, decision_on
        )

    def _run(
        self,
        strategy: Callable[..., None],
        parameters: Mapping[str, object] | None,
        parameter_schema: ParameterSet | None,
        backend: str,
        batch: Batch | None,
        decision_on: Sequence[DateLike] | None = None,
    ) -> BacktestResult:
        values = parameters_copy(
            parameter_schema.resolve(parameters) if parameter_schema is not None else parameters
        )
        callback = bind_strategy(strategy, values)
        recorder = Recorder(self.data.timeline)

        def recorded(context: Context) -> None:
            context._recorder = recorder
            callback(context)

        execution = self.execution or (BarExecution() if self.data.clock else None)
        if execution is None and self.data.rules.has_buy_limits:
            raise ValueError("daily buy limits require RunConfig or BarExecution")
        if self.config is not None and execution is None:
            raise ValueError(
                "RunConfig requires BarExecution; use a new Backtest for legacy execution"
            )
        if execution is not None and self.costs.slippage_ticks:
            raise ValueError("use BarExecution.slippage instead of Costs.slippage_ticks")
        prepared = self._inputs()
        if execution is None:
            run: RunDriver = _Run(prepared, self._initial_cash, self.costs, backend)
        else:
            from doribt.runtime.bar_runtime import BarRun

            if type(strategy) in (PositionTargets, WeightTargets):
                run = target_run(
                    prepared,
                    self._initial_cash,
                    self.costs,
                    backend,
                    execution,
                    cast(PositionTargets | WeightTargets, strategy),
                )
            else:
                run = BarRun(prepared, self._initial_cash, self.costs, backend, execution)
        metadata = self._metadata(parameter_schema, backend)
        if decision_on is not None:
            metadata.update(_schedule(run, strategy, decision_on))
        if batch is not None:
            metadata["batch"] = batch.describe()
        info = run_info(
            self.data,
            self._initial_cash,
            self.costs,
            strategy,
            values,
            backend,
            execution,
            data_json=prepared.provenance_json,
            identity=batch.identity if batch else None,
            metadata=metadata
            | {"execution_plan": execution_audit(run, strategy, backend, self.data, execution)},
        )
        result = run.execute(recorded, info)
        if recorder.values:
            result = replace(result, outputs={"strategy": recorder.output()})
        return result

    def _metadata(self, schema: ParameterSet | None, backend: str) -> dict[str, object]:
        metadata: dict[str, object] = {}
        if self.config is not None:
            effective = replace(
                self.config,
                initial_cash=self.initial_cash,
                costs=self.costs,
                execution=self.execution or BarExecution(),
            )
            metadata["config"] = effective.to_dict() | {"backend": backend}
        if schema is not None:
            metadata["parameter_schema"] = schema.to_dict()
        return metadata
