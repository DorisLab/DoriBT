"""训练、留出与分组回测共用的日期边界。整日截取行情，账户始终独立。"""

import hashlib
from collections.abc import Sequence
from copy import copy
from dataclasses import replace

from doribt.market.array_bars import DailyBars
from doribt.market.bars import Bar
from doribt.market.clock import MinuteClock
from doribt.market.data import MarketData
from doribt.runtime.batch import Target
from doribt.runtime.engine import Backtest
from doribt.runtime.targets import PositionTargets, WeightTargets
from doribt.serialization import encode
from doribt.validation import DateLike, day


def bounds(data: MarketData, start: DateLike | None, end: DateLike | None) -> tuple[int, int]:
    try:
        a = 0 if start is None else data.sessions.index(day(start))
        b = len(data.sessions) if end is None else data.sessions.index(day(end)) + 1
    except ValueError as error:
        raise ValueError("start and end must be supplied trading days") from error
    if a >= b:
        raise ValueError("start must not follow end")
    return a, b


def bars_per_day(data: MarketData) -> int:
    return len(data.timeline) // len(data.sessions)


def subset(data: MarketData, first: int, stop: int) -> MarketData:
    if not 0 <= first < stop <= len(data.sessions):
        raise ValueError("expected a non-empty trading day window")
    if first == 0 and stop == len(data.sessions):
        return data
    sessions = data.sessions[first:stop]
    clock = MinuteClock.build(sessions, data.clock.frequency) if data.clock else None
    bars: Sequence[Bar]
    if isinstance(data.bars, DailyBars):
        bars = data.bars._window(first, stop)
    else:
        stride = bars_per_day(data) * len(data.symbols)
        bars = data.bars[first * stride : stop * stride]
    actions = tuple(a for a in data.actions if day(a.announced) <= sessions[-1])
    adjustments = tuple(a for a in data.adjustments if day(a.known_on) <= sessions[-1])
    return replace(
        data, sessions=sessions, clock=clock, bars=bars, actions=actions, adjustments=adjustments
    )


def window(engine: Backtest, first: int, stop: int) -> Backtest:
    active = copy(engine)
    active.data = subset(engine.data, first, stop)
    if active.data is not engine.data:
        active._prepared = None
    return active


def target_digest(target: Target, length: int | None = None) -> str:
    """对比训练段有效目标和强制调仓，忽略包含未来时点的整表来源描述。"""
    if isinstance(target, PositionTargets):
        header: tuple[object, ...] = ("position", tuple(target.quantities))
    else:
        header = ("weight", tuple(target.weights), target.sizing)
    code = hashlib.sha256(encode(header).encode())
    matrix = target._values[:length]
    if matrix.size:
        code.update(memoryview(matrix).cast("B"))
    if isinstance(target, WeightTargets):
        code.update(target._forced[:length].tobytes())
    return code.hexdigest()


def tail(target: Target, test: MarketData, offset: int, prefix_sha256: str) -> Target:
    if target_digest(target, offset) != prefix_sha256:
        raise ValueError("training targets changed after adding holdout data")
    result: Target
    if isinstance(target, PositionTargets):
        result = PositionTargets(
            sessions=test.timeline,
            quantities={k: target._values[offset:, i] for i, k in enumerate(target.quantities)},
        )
    else:
        events = set(test.timeline)
        result = WeightTargets(
            sessions=test.timeline,
            weights={
                k: target._values[offset:, i] / 1_000_000 for i, k in enumerate(target.weights)
            },
            rebalance=target.rebalance,
            sizing=target.sizing,
            rebalance_on=tuple(t for t in target.rebalance_on if t in events),
        )
    proof = {
        "market_sha256": test.fingerprint,
        "steps": [
            {"stage": "holdout", "training_target_sha256": prefix_sha256, "warmup_bars": offset}
        ],
    }
    object.__setattr__(result, "_composition", encode(proof))
    return result
