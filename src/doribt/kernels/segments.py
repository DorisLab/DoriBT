"""在订单状态稳定的区间内查找首次可能成交的 bar，扫描本身不修改账户和委托。"""

from collections.abc import Callable
from functools import lru_cache
from typing import cast

import numpy as np

from doribt.kernels.execution import IntArray
from doribt.runtime.matching import accelerated, match
from doribt.validation import MAX_MONEY

type Scanner = Callable[[int, int, IntArray, IntArray, IntArray, IntArray, IntArray, IntArray], int]


def next_fill(
    start: int,
    stop: int,
    columns: IntArray,
    states: IntArray,
    market: IntArray,
    intrabar: IntArray,
    costs: IntArray,
    config: IntArray,
) -> int:
    """定位第一根可能成交的 bar，之前各根的可用资源均保持不变。

    同一证券最多只有一个生效的子单。没有成交时，共享现金和已用成交容量都不变。
    扫描在首个潜在成交处停止，交给常规撮合按先卖后买的顺序处理冻结和成交。
    """
    if not len(columns):
        return stop
    for index in range(start, stop):
        for item in range(len(columns)):
            column = columns[item]
            low, high, auction = intrabar[index, column]
            if not auction:
                row = match(states[item], market[index, column], costs, config, 0, low, high)
                if row[0]:
                    return index
    return stop


@lru_cache(maxsize=1)
def accelerated_scan() -> Scanner:
    accelerated()  # 扫描逻辑与实际撮合注册同一组数值函数，避免判断条件分叉。
    from numba import njit
    from numba.extending import register_jitable

    register_jitable(match)
    return cast(Scanner, njit(cache=True)(next_fill))


def scanner(backend: str) -> Scanner:
    if backend == "numba":
        return accelerated_scan()
    if backend == "python":
        return next_fill
    raise ValueError("backend must be python or numba")


def value_span(closes: IntArray, quantities: IntArray, cash: int) -> IntArray:
    """批量估值。在 int64 运算前按 Account.value 的相同边界检查数值。"""
    equity = np.full(len(closes), cash, dtype=np.int64)
    if np.any(quantities > 1_000_000_000):
        raise OverflowError("economic share quantity exceeds supported bounds")
    columns = np.flatnonzero(quantities)
    if len(columns) and len(closes) and len(columns) * len(closes) <= 262144:
        # 限制临时矩阵大小。用最高价乘总持仓先证明整数乘加安全，否则逐列精确核验。
        held = quantities[columns]
        prices = closes[:, columns]
        if (
            cash >= 0
            and prices.min() > 0
            and int(prices.max()) <= (MAX_MONEY - cash) // int(held.sum())
        ):
            equity += prices @ held
            return equity
    for column, quantity in enumerate(quantities):
        if not quantity:
            continue
        prices = closes[:, column]
        if np.any(prices <= 0):
            raise ValueError("held security has no active valuation; unsupported delisting")
        if np.any(prices > (MAX_MONEY - equity) // quantity):
            raise OverflowError("account equity exceeds supported bounds")
        equity += prices * quantity
    if np.any(equity < 0) or np.any(equity > MAX_MONEY):
        raise OverflowError("account equity exceeds supported bounds")
    return equity
