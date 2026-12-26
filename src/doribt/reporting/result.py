"""单个共享账户的回测结果，矩阵各列对应证券。"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from functools import cached_property
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

import numpy as np
from numpy.typing import NDArray

from doribt.accounting.orders import Fill, IntentRecord, Order
from doribt.accounting.rights import CorporateEvent, EntitlementRecord
from doribt.accounting.taxes import TAX_POLICY, TaxLotRecord, TaxPayment, TaxRecord
from doribt.kernels.execution import IntArray
from doribt.provenance import RunInfo
from doribt.reporting.analysis import Statistics, drawdown, returns, statistics
from doribt.reporting.benchmark import Benchmark
from doribt.research.outputs import Analyzer, ResearchOutput, name_check

if TYPE_CHECKING:
    from matplotlib.figure import Figure

    from doribt.reporting.report import ResearchReport
    from doribt.research.summary import AccountSummary


@dataclass(frozen=True)
class BacktestResult:
    """一个账户的逐 bar 权益、持仓、委托、成交与运行来源。

    交易时间轴见 sessions，证券列顺序见 symbols。cash 和 equity 以元计，
    对应的 cash_units 和 equity_units 以万分之一元计。
    """

    sessions: tuple[date, ...]
    symbols: tuple[str, ...]
    initial_cash: float
    equity_units: IntArray
    cash_units: IntArray
    holdings: IntArray
    sellable: IntArray
    orders: tuple[Order, ...]
    intents: tuple[IntentRecord, ...]
    backend: str
    data_fingerprint: str
    pending_shares: IntArray
    dividend_receivable_units: IntArray
    tax_payable_units: IntArray
    entitlements: tuple[EntitlementRecord, ...]
    corporate_events: tuple[CorporateEvent, ...]
    taxes: tuple[TaxRecord, ...]
    tax_lots: tuple[TaxLotRecord, ...]
    tax_payments: tuple[TaxPayment, ...]
    close_units: IntArray
    run_info: RunInfo
    tax_policy: str = TAX_POLICY
    executions: tuple[Fill, ...] | None = None
    reserved_cash_units: IntArray | None = None
    reserved_shares: IntArray | None = None
    outputs: Mapping[str, ResearchOutput] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name, output in self.outputs.items():
            name_check(name)
            if not isinstance(output, ResearchOutput):
                raise ValueError("outputs must contain ResearchOutput objects")
            output.validate(self.sessions)
        object.__setattr__(self, "outputs", MappingProxyType(dict(self.outputs)))

    def with_outputs(self, name: str, output: ResearchOutput) -> "BacktestResult":
        """在新命名空间附加已校验的研究结果，返回新对象。名称重复会报错。"""
        name_check(name)
        if name in self.outputs:
            raise ValueError(f"output namespace already exists: {name}")
        return replace(self, outputs=dict(self.outputs) | {name: output})

    def analyze(self, name: str, analyzer: Analyzer) -> "BacktestResult":
        """将本结果传给分析函数，把返回的 ResearchOutput 附到新结果的指定名称下。"""
        name_check(name)
        if name in self.outputs:
            raise ValueError(f"output namespace already exists: {name}")
        return self.with_outputs(name, analyzer(self))

    @cached_property
    def frozen_cash_units(self) -> IntArray:
        if self.reserved_cash_units is not None:
            return self.reserved_cash_units
        values = np.zeros_like(self.cash_units)
        values.setflags(write=False)
        return values

    @cached_property
    def frozen_shares(self) -> IntArray:
        if self.reserved_shares is not None:
            return self.reserved_shares
        values = np.zeros_like(self.holdings)
        values.setflags(write=False)
        return values

    @property
    def equity(self) -> NDArray[np.float64]:
        return self.equity_units / 10_000

    @property
    def cash(self) -> NDArray[np.float64]:
        return self.cash_units / 10_000

    @property
    def dividend_receivable(self) -> NDArray[np.float64]:
        return self.dividend_receivable_units / 10_000

    @property
    def tax_payable(self) -> NDArray[np.float64]:
        return self.tax_payable_units / 10_000

    @cached_property
    def fills(self) -> tuple[Fill, ...]:
        if self.executions is not None:
            return self.executions
        executed = (order for order in self.orders if order.filled)
        return tuple(Fill.from_order(index, order) for index, order in enumerate(executed, start=1))

    @property
    def total_return(self) -> float:
        return float(self.equity[-1] / self.initial_cash - 1)

    @property
    def max_drawdown(self) -> float:
        return float(np.max(self.drawdown))

    @property
    def nav(self) -> NDArray[np.float64]:
        return self.equity / self.initial_cash

    @property
    def returns(self) -> NDArray[np.float64]:
        return returns(self.equity)

    @property
    def drawdown(self) -> NDArray[np.float64]:
        return drawdown(self.equity, self.initial_cash)

    def stats(
        self,
        *,
        benchmark: Benchmark | None = None,
        periods_per_year: float | None = None,
        risk_free_rate: float = 0.0,
    ) -> Statistics:
        """按原始 bar 频率统计。默认不年化，需要年化时指定每年期数 periods_per_year。"""
        return statistics(
            self,
            benchmark=benchmark,
            periods_per_year=periods_per_year,
            risk_free_rate=risk_free_rate,
        )

    def summary(
        self,
        *,
        name: str = "account",
        metrics: Sequence[str] | None = None,
        periods_per_year: float = 252,
        risk_free_rate: float = 0.0,
    ) -> "AccountSummary":
        """按日末提取一行账户指标及成交限制原因，保留策略参数与运行指纹。"""
        from doribt.research.summary import summarize

        return summarize(self, name, metrics, periods_per_year, risk_free_rate)

    def plot(self, *, benchmark: Benchmark | None = None) -> "Figure":
        """用可选的 plot 依赖创建 Matplotlib Figure。调用方自行显示或保存图形。"""
        from doribt.reporting.plotting import plot

        return plot(self, benchmark)

    def report(
        self,
        *,
        benchmark: Benchmark | None = None,
        periods_per_year: float = 252,
        risk_free_rate: float = 0.0,
    ) -> "ResearchReport":
        """按日末汇总账户，计算月度收益和交易盈亏。默认每年 252 个交易日。"""
        from doribt.reporting.report import report

        return report(
            self,
            benchmark=benchmark,
            periods_per_year=periods_per_year,
            risk_free_rate=risk_free_rate,
        )

    def export(
        self,
        path: str | Path,
        *,
        benchmark: Benchmark | None = None,
        periods_per_year: float | None = None,
        risk_free_rate: float = 0.0,
        plot: bool = False,
        daily: bool = False,
    ) -> Path:
        """向新目录导出 JSON、CSV 和可选的 PNG，返回目录路径。目标已存在时拒绝覆盖。"""
        from doribt.reporting.export import export

        return export(
            self,
            Path(path),
            benchmark=benchmark,
            periods_per_year=periods_per_year,
            risk_free_rate=risk_free_rate,
            include_plot=plot,
            daily=daily,
        )
