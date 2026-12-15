"""供自定义仓位计算和独立核对使用的整数定量接口。"""

from operator import index

import numpy as np

from doribt.market.rules import TradingRule
from doribt.runtime.sizing import weight_quantity as _quantity
from doribt.validation import MAX_MONEY, MAX_PRICE, integer


def _units(value: int, name: str, maximum: int) -> int:
    if isinstance(value, (bool, np.bool_)):
        raise TypeError(f"{name} must be an integer")
    return integer(index(value), 1, name, 0, maximum)


def weight_quantity(
    *, equity_units: int, weight_ppm: int, price_units: int, current: int, rule: TradingRule
) -> int:
    """依权益和价格（万分之一元）、权重（百万分之一）求目标总股数，未扣费或模拟成交。"""
    if not isinstance(rule, TradingRule):
        raise TypeError("rule must be a TradingRule")
    return _quantity(
        _units(equity_units, "equity_units", MAX_MONEY),
        _units(weight_ppm, "weight_ppm", 1_000_000),
        _units(price_units, "price_units", MAX_PRICE),
        _units(current, "current", 1_000_000_000),
        rule,
    )
