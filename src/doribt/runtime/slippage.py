"""设置买入加价、卖出减价的滑点假设，费用另行计算。"""

from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from doribt.kernels.execution import IntArray
from doribt.validation import Number, integer, ratio

type SlippagePolicy = Literal["strict", "cap", "cost"]


@dataclass(frozen=True)
class FixedTicks:
    """按最小价位的整数倍设置不利滑点。零跳表示不加滑点。"""

    ticks: int = 0

    def __post_init__(self) -> None:
        integer(self.ticks, 1, "ticks", 0, 1000)


@dataclass(frozen=True)
class FixedBps:
    """按基点设置不利滑点。1 个基点等于价格的万分之一。"""

    bps: Number = 0

    def __post_init__(self) -> None:
        integer(self.bps, 100, "bps", 0, 1_000_000)


@dataclass(frozen=True)
class VolumeImpact:
    """按本 bar 累计成交参与率的平方计算价格冲击，coefficient 控制冲击幅度。"""

    coefficient: Number = 0.1

    def __post_init__(self) -> None:
        ratio(self.coefficient, "impact coefficient")


@dataclass(frozen=True, kw_only=True)
class BarExecution:
    """设置每根 bar 的成交量参与上限、滑点模型和滑点越界处理方式。"""

    participation: Number = 0.05
    slippage: FixedTicks | FixedBps | VolumeImpact = field(default_factory=FixedTicks)
    slippage_policy: SlippagePolicy = "strict"

    def __post_init__(self) -> None:
        if not ratio(self.participation, "participation"):
            raise ValueError("participation must be positive")
        if not isinstance(self.slippage, (FixedTicks, FixedBps, VolumeImpact)):
            raise ValueError("unsupported slippage model")
        if self.slippage_policy not in ("strict", "cap", "cost"):
            raise ValueError("slippage_policy must be strict, cap or cost")

    def compile(self) -> IntArray:
        """将参与率、滑点参数和越界策略编码为撮合内核的整数数组。"""
        if isinstance(self.slippage, FixedTicks):
            kind, size = 0, self.slippage.ticks
        elif isinstance(self.slippage, FixedBps):
            kind, size = 1, integer(self.slippage.bps, 100, "bps", 0, 1_000_000)
        else:
            kind, size = 2, ratio(self.slippage.coefficient, "impact coefficient")
        policy = ("strict", "cap", "cost").index(self.slippage_policy)
        return np.array([ratio(self.participation), kind, size, policy], dtype=np.int64)
