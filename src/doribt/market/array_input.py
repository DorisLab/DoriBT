"""把外部日线矩阵逐字段转换为精确整数。未上市、摘牌和无涨跌停价用缺值显式表示。"""

from dataclasses import dataclass
from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray

from doribt.market.instruments import TradingStatus
from doribt.validation import MAX_PRICE, MONEY_SCALE, integer

type Matrix = NDArray[np.generic]
type StatusInput = TradingStatus | str | Matrix
type Shape = tuple[int, int]
type IntMatrix = NDArray[np.int64]


class Fields(NamedTuple):
    open: IntMatrix
    high: IntMatrix
    low: IntMatrix
    close: IntMatrix
    volume: IntMatrix
    status: IntMatrix
    upper_limit: IntMatrix
    lower_limit: IntMatrix


def _matrix(raw: Matrix, name: str, shape: Shape) -> Matrix:
    if not isinstance(raw, np.ndarray) or np.ma.isMaskedArray(raw):
        raise TypeError(f"{name} must be an unmasked NumPy matrix")
    if raw.shape != shape:
        raise ValueError(f"{name} shape must be {shape}, got {raw.shape}")
    return np.asarray(raw)


def _status(value: StatusInput, shape: Shape) -> IntMatrix:
    if isinstance(value, str):
        try:
            value = TradingStatus[value.upper()]
        except KeyError as error:
            raise ValueError(f"unknown trading status: {value}") from error
    if isinstance(value, TradingStatus):
        return np.full(shape, int(value), dtype=np.int64)
    raw = _matrix(value, "status", shape)
    if (
        raw.dtype.kind not in "iu"
        or raw.min().item() < 0
        or raw.max().item() > int(TradingStatus.DELISTED)
    ):
        raise ValueError("status requires TradingStatus or an integer matrix with codes 0 to 3")
    return raw.astype(np.int64, copy=False)


def _double(values: Matrix, name: str, scale: int) -> IntMatrix:
    # 先检查量级、有限性与十进制位数，再转换到 int64。绝不截断额外小数。
    units = np.rint(values * scale)
    if not np.array_equal(units / scale, values):
        raise ValueError(f"{name}: unsupported precision")
    return units.astype(np.int64)


def _units(raw: Matrix, name: str, shape: Shape, *, price: bool = True) -> IntMatrix:
    values = _matrix(raw, name, shape)
    scale, maximum = (MONEY_SCALE, MAX_PRICE) if price else (1, 1_000_000_000_000)
    if values.dtype.kind not in "iuf":
        raise TypeError(f"{name} requires a numeric matrix of integers or floats")
    if price and np.any(values == 0):
        raise ValueError(f"{name}: zero is not a price, use NaN for absent prices")
    if price and values.dtype.kind == "f":
        missing = np.isnan(values)
        if missing.any():
            values = np.where(missing, 0, values)
    if not (0 <= values.min().item() and values.max().item() <= maximum // scale):
        raise ValueError(f"{name}: non-finite number or outside supported bounds")
    if values.dtype.kind in "iu":
        result = values.astype(np.int64, copy=False)
        return result * scale if price else result
    if values.dtype.itemsize == 8:
        return _double(values, name, scale)
    # 不把 float32 先提升为 float64 再解析，保持与逐行的十进制字符串语义相同。
    return np.fromiter(
        (integer(x, scale, name, 0, maximum) for x in values.flat),
        dtype=np.int64,
        count=values.size,
    ).reshape(shape)


@dataclass(frozen=True)
class DailyInput:
    open: Matrix
    high: Matrix
    low: Matrix
    close: Matrix
    volume: Matrix
    status: StatusInput
    upper_limit: Matrix | None
    lower_limit: Matrix | None

    def units(self, shape: Shape) -> Fields:
        if self.lower_limit is None and self.upper_limit is None:
            upper = lower = np.zeros(shape, dtype=np.int64)
        elif self.lower_limit is None or self.upper_limit is None:
            raise ValueError("price limits must both be supplied or explicitly absent")
        else:
            upper = _units(self.upper_limit, "upper_limit", shape)
            lower = _units(self.lower_limit, "lower_limit", shape)
        return Fields(
            _units(self.open, "open", shape),
            _units(self.high, "high", shape),
            _units(self.low, "low", shape),
            _units(self.close, "close", shape),
            _units(self.volume, "volume", shape, price=False),
            _status(self.status, shape),
            upper,
            lower,
        )
