"""使用调用方提供的带日期基准，显式校验时间轴。"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray

from doribt.market.clock import time_points
from doribt.validation import DateLike


@dataclass(frozen=True, kw_only=True)
class Benchmark:
    """与结果时间轴对齐的正价格或指数点位序列，nav 以第一期为 1。"""

    sessions: Sequence[DateLike]
    prices: ArrayLike
    name: str
    source: str

    def __post_init__(self) -> None:
        sessions = time_points(self.sessions)
        if np.ma.isMaskedArray(self.prices):
            raise ValueError("benchmark prices must be unmasked")
        prices = np.asarray(self.prices, dtype=np.float64)
        if prices.shape != (len(sessions),):
            raise ValueError("benchmark prices must match sessions")
        if not np.all(np.isfinite(prices)) or np.any(prices <= 0):
            raise ValueError("benchmark prices must be finite and positive")
        if not self.name.strip() or not self.source.strip():
            raise ValueError("benchmark name and source are required")
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            ratios = prices / prices[0]
            changes = prices[1:] / prices[:-1]
        if (
            not np.all(np.isfinite(ratios))
            or not np.all(np.isfinite(changes))
            or np.any(ratios <= 0)
            or np.any(changes <= 0)
        ):
            raise ValueError("benchmark price ratios exceed floating-point bounds")
        object.__setattr__(self, "sessions", sessions)
        object.__setattr__(self, "prices", tuple(float(value) for value in prices))

    @property
    def nav(self) -> NDArray[np.float64]:
        values: NDArray[np.float64] = np.asarray(self.prices, dtype=np.float64)
        return values / float(values[0])

    def validate(self, sessions: Sequence[DateLike]) -> None:
        """检查基准与结果的所有时点及顺序是否完全一致。"""
        if tuple(sessions) != self.sessions:
            raise ValueError("benchmark sessions must exactly match result sessions")
