"""面板运算。轴 0 是时间，轴 1 是证券。按块限制排序和滚动窗口的临时数组。"""

import math
from collections.abc import Iterator

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from numpy.typing import NDArray

type Values = NDArray[np.float64]
type Mask = NDArray[np.bool_]

_BLOCK = 262_144


def positive(value: int, name: str) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def finite(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)):
        raise TypeError(f"{name} must be a real number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def parts(size: int, step: int) -> Iterator[slice]:
    for i in range(0, size, max(1, step)):
        yield slice(i, min(i + max(1, step), size))


def lag(values: Values, periods: int) -> Values:
    result = np.full_like(values, np.nan)
    n = positive(periods, "periods")
    result[n:] = values[:-n]
    return result


def divide(a: Values | float, b: Values | float) -> Values:
    shape = np.broadcast_shapes(np.shape(a), np.shape(b))
    result = np.full(shape, np.nan)
    with np.errstate(over="ignore", invalid="ignore"):
        np.divide(a, b, out=result, where=np.not_equal(b, 0))
    return result


def _midranks(values: Values, ascending: bool, pct: bool) -> Values:
    order = np.argsort(values if ascending else -values, axis=1, kind="stable")
    sorted_values = np.take_along_axis(values, order, axis=1)
    different = sorted_values[:, 1:] != sorted_values[:, :-1]
    places = np.arange(1, values.shape[1] + 1)
    edge = np.ones((len(values), 1), dtype=np.bool_)
    left = np.where(np.hstack((edge, different)), places, 0)
    right = np.where(np.hstack((different, edge)), places, places[-1])
    low = np.maximum.accumulate(left, axis=1)
    high = np.minimum.accumulate(right[:, ::-1], axis=1)[:, ::-1]
    ranks = (low + high) / 2
    if pct:
        ranks /= np.maximum(1, np.isfinite(values).sum(axis=1, keepdims=True))
    out = np.empty_like(values)
    np.put_along_axis(out, order, ranks, axis=1)
    out[np.isnan(values)] = np.nan
    return out


def rank(values: Values, ascending: bool = True, pct: bool = True) -> Values:
    if type(ascending) is not bool or type(pct) is not bool:
        raise ValueError("ascending and pct must be boolean")
    out = np.empty_like(values)
    for rows in parts(len(values), _BLOCK // values.shape[1]):
        out[rows] = _midranks(values[rows], ascending, pct)
    return out


def ordered(values: Values, symbols: tuple[str, ...], largest: bool) -> NDArray[np.intp]:
    by_name = np.argsort(symbols)
    scores = values[:, by_name]
    if largest:
        scores = -scores
    return by_name[np.argsort(scores, axis=1, kind="stable")]


def topk(values: Values, symbols: tuple[str, ...], k: int, largest: bool) -> Mask:
    if type(largest) is not bool:
        raise ValueError("largest must be boolean")
    positive(k, "k")
    valid = np.isfinite(values)
    if k >= values.shape[1]:
        return valid
    out = np.zeros_like(valid)
    for rows in parts(len(values), _BLOCK // values.shape[1]):
        order = ordered(values[rows], symbols, largest)
        np.put_along_axis(out[rows], order[:, :k], True, axis=1)
    return out & valid


def winsorize(values: Values, lower: float, upper: float) -> Values:
    lo, hi = finite(lower, "lower"), finite(upper, "upper")
    if not 0 <= lo <= hi <= 1:
        raise ValueError("expected 0 <= lower <= upper <= 1")
    out = np.full_like(values, np.nan)
    for rows in parts(len(values), _BLOCK // values.shape[1]):
        present = np.any(np.isfinite(values[rows]), axis=1)
        if np.any(present):
            data = values[rows][present]
            limits = np.nanquantile(data, (lo, hi), axis=1, keepdims=True)
            out[rows][present] = np.clip(data, *limits)
    return out


def _center(values: Values, valid: Mask, n: NDArray[np.int64]) -> Values:
    # 先去掉共同偏移，避免大数小波动时相减丢失有效位。缺失位置不参与点积。
    anchor = np.take_along_axis(values, np.argmax(valid, axis=-1, keepdims=True), axis=-1)
    centered = np.where(valid, values - anchor, 0.0)
    delta = centered.sum(axis=-1, keepdims=True) / np.maximum(n[..., None], 1)
    return np.where(valid, centered - delta, 0.0)


def _correlation(x: Values, y: Values, valid: Mask, n: NDArray[np.int64]) -> Values:
    a = _center(x, valid, n)
    b = _center(y, valid, n)
    norm = np.sqrt(np.sum(a * a, axis=-1)) * np.sqrt(np.sum(b * b, axis=-1))
    return np.clip(divide(np.sum(a * b, axis=-1), norm), -1.0, 1.0)


def correlation(x: Values, y: Values) -> Values:
    valid = np.isfinite(x) & np.isfinite(y)
    return _correlation(x, y, valid, valid.sum(axis=-1, dtype=np.int64))


def zscore(values: Values, ddof: int) -> Values:
    _ddof(ddof)
    out = np.empty_like(values)
    for rows in parts(len(values), _BLOCK // values.shape[1]):
        data = values[rows]
        valid = np.isfinite(data)
        n = valid.sum(axis=1, dtype=np.int64)
        centered = _center(data, valid, n)
        std = np.sqrt(np.sum(centered**2, axis=1) / np.maximum(n - ddof, 1))
        out[rows] = divide(centered, std[:, None])
        out[rows][~valid | (n <= ddof)[:, None]] = np.nan
    return out


def _ddof(ddof: int) -> None:
    if type(ddof) is not int or ddof not in (0, 1):
        raise ValueError("ddof must be 0 or 1")


def _reduce(x: Values, y: Values | None, op: str, minimum: int, ddof: int) -> Values:
    valid = np.isfinite(x)
    if y is not None:
        valid &= np.isfinite(y)
    n = valid.sum(axis=-1, dtype=np.int64)
    if y is not None:
        reduced = _correlation(x, y, valid, n)
    elif op == "std":
        centered = _center(x, valid, n)
        reduced = np.sqrt(np.sum(centered**2, axis=-1) / np.maximum(n - ddof, 1))
    else:
        reduced = np.sum(x, axis=-1, where=valid)
        if op == "mean":
            reduced /= np.maximum(n, 1)
    reduced[n < max(minimum, ddof + 1)] = np.nan
    return reduced


def _windows(data: Values, rows: slice, cols: slice, width: int) -> Values:
    first = rows.start - width + 1
    block = data[max(0, first) : rows.stop, cols]
    if first < 0:
        block = np.pad(block, ((-first, 0), (0, 0)), constant_values=np.nan)
    return sliding_window_view(block, width, axis=0)


def rolling(
    values: Values,
    op: str,
    window: int,
    min_periods: int | None,
    ddof: int = 0,
    other: Values | None = None,
) -> Values:
    positive(window, "window")
    _ddof(ddof)
    minimum = window if min_periods is None else positive(min_periods, "min_periods")
    if minimum > window:
        raise ValueError("min_periods must not exceed window")
    size, count = values.shape
    result = np.full_like(values, np.nan)
    if size < minimum:
        return result
    width = min(size, window)
    columns = max(1, min(count, _BLOCK // width))
    for rows in parts(size, _BLOCK // (width * columns)):
        for cols in parts(count, columns):
            x = _windows(values, rows, cols, width)
            y = None if other is None else _windows(other, rows, cols, width)
            result[rows, cols] = _reduce(x, y, op, minimum, ddof)
    return result
