"""账户费用和滑点假设。证券的历史税率与交易约束见 TradingRule。"""

from dataclasses import dataclass

import numpy as np

from doribt.kernels.execution import IntArray
from doribt.validation import Number, amount, integer, ratio


@dataclass(frozen=True, kw_only=True)
class Costs:
    """账户佣金按成交额的比例计，最低佣金以元计。配合 RunConfig 时保持 slippage_ticks 为零。"""

    commission: Number = "0.0003"
    minimum_commission: Number = "5.00"
    slippage_ticks: int = 0

    def __post_init__(self) -> None:
        ratio(self.commission, "commission")
        minimum = amount(self.minimum_commission, "minimum_commission")
        if minimum % 100:
            raise ValueError("minimum commission must use whole cents")
        integer(self.slippage_ticks, 1, "slippage_ticks", 0, 1000)

    def compile(self) -> IntArray:
        """依次返回佣金率（百万分之一）、最低佣金（万分之一元）和滑点跳数的整数数组。"""
        return np.array(
            [
                ratio(self.commission),
                amount(self.minimum_commission),
                self.slippage_ticks,
            ],
            dtype=np.int64,
        )
