"""稀疏目标的规范 JSON。只压缩计算过程，运行记录中仍保留每个时点的值。"""

from collections.abc import Mapping
from typing import cast

import numpy as np
from numpy.typing import ArrayLike

from doribt.kernels.execution import IntArray
from doribt.serialization import encode


def _runs(values: tuple[int | float, ...], ends: list[int]) -> str:
    start = 0
    parts = []
    ends.append(len(values) - 1)
    for end in ends:
        # 输入已经按整数或百万分比规范化为有限的 Python 数，repr 与 JSON 数字一致。
        parts.append((repr(values[start]) + ", ") * (end - start + 1))
        start = end + 1
    parts[-1] = parts[-1][:-2]
    return "[" + "".join(parts) + "]"


def target_columns(series: Mapping[str, ArrayLike], matrix: IntArray) -> str:
    """低换手的大面板按连续相同值生成。小面板和频繁变化的目标走标准编码。"""
    if matrix.size < 4096:
        return encode(dict(series))
    changes = matrix[1:] != matrix[:-1]
    if 16 * np.count_nonzero(changes) > matrix.size:
        return encode(dict(series))
    columns = {}
    for column, (symbol, values) in enumerate(series.items()):
        item = cast(tuple[int | float, ...], values)
        columns[symbol] = _runs(item, np.flatnonzero(changes[:, column]).tolist())
    return "{" + ", ".join(encode(k) + ": " + columns[k] for k in sorted(columns)) + "}"
