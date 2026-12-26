"""研究接口共用的离线矩阵。日期仅为虚构市场的顺序交易日。"""

from dataclasses import replace
from datetime import date, timedelta

import numpy as np
from engine_fixtures import data_for

from doribt import Instrument, MarketData, RuleBook


def panel(prices, *, symbols=None, status=None, volume=None, **changes):
    prices = np.asarray(prices, dtype=float)
    n, count = prices.shape
    dates = tuple(date(2025, 1, 2) + timedelta(i + 2 * ((i + 3) // 5)) for i in range(n))
    symbols = tuple(symbols or (chr(65 + i) for i in range(count)))

    rule = data_for([10, 10]).rules.periods[0]
    rules = RuleBook(tuple(replace(rule, symbol=s, end=dates[-1]) for s in symbols))
    state = np.zeros(prices.shape, dtype=np.int64) if status is None else np.asarray(status)
    if volume is None:
        volume = np.where(state == 0, 1_000_000, 0)
    return MarketData.from_arrays(
        **(
            dict(
                calendar=dates,
                instruments=[Instrument(symbol=s, kind="stock") for s in symbols],
                source="synthetic",
                rules=rules,
                open=prices,
                high=prices,
                low=prices,
                close=prices,
                status=state,
                volume=np.asarray(volume),
                upper_limit=None,
                lower_limit=None,
            )
            | changes
        )
    )
