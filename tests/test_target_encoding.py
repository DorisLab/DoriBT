"""低换手与密集目标的来源 JSON 和完整审计行。"""

import json
from datetime import date, timedelta

import numpy as np
import pytest

from doribt import PositionTargets, WeightTargets
from doribt.runtime.record_materialization import record_rows
from doribt.serialization import digest, encode


@pytest.mark.parametrize("length", [1, 2047, 2048, 4097])
@pytest.mark.parametrize("kind", ["constant", "sparse", "dense"])
@pytest.mark.parametrize("weights", [False, True])
def test_target_json_is_canonical_across_thresholds(length, kind, weights):
    sessions = tuple(date(2000, 1, 1) + timedelta(days=i) for i in range(length))
    raw = np.zeros(length, dtype=np.int64)
    if kind == "sparse":
        raw[:1], raw[13:101], raw[-1:] = 1, 50, 10
    if kind == "dense":
        raw[:] = np.arange(length) % 1300
    columns = {'测试"': raw, "a\\b": raw[::-1]}
    if weights:
        target = WeightTargets(
            sessions=sessions,
            weights={k: v / 1_000_000 for k, v in columns.items()},
            sizing="execution",
            rebalance_on=sessions[-1:],
        )
        inputs = dict(
            sessions=sessions,
            weights=dict(target.weights),
            sizing="execution",
            rebalance=False,
            rebalance_on=sessions[-1:],
        )
    else:
        target = PositionTargets(sessions=sessions, quantities=columns)
        inputs = dict(
            sessions=sessions, quantities=dict(target.quantities), symbol_order=tuple(columns)
        )
    proof = target._provenance_json
    expected = dict(
        kind="weight_targets" if weights else "position_targets",
        input_sha256=digest(inputs),
        inputs=inputs,
    )
    assert proof == encode(expected)
    assert json.loads(proof)["input_sha256"] == digest(inputs)


@pytest.mark.parametrize("n", [0, 1, 4095, 4096, 4097, 16400])
def test_column_chunks_preserve_row_values_types_and_order(n):
    rows = (np.arange(n * 9, dtype=np.int64).reshape(n, 9) - n)[:, ::-1]
    out = list(record_rows(rows))
    assert out == list(map(tuple, rows.tolist()))
    assert all(type(c) is int for r in out for c in r)
