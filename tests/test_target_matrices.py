"""精度、输入顺序和再平衡日历独立验证。"""

from dataclasses import replace
from decimal import Decimal

import numpy as np
import pytest
from engine_fixtures import data_for
from minute_fixtures import minute_data
from test_compiled_fastpath_review import assert_review_parity

from doribt import Backtest, Costs, PositionTargets, RunConfig, WeightTargets
from doribt.runtime.targets import _scaled
from doribt.serialization import digest, encode
from doribt.validation import integer


@pytest.mark.parametrize("weight", [True, False])
@pytest.mark.parametrize("dtype", [np.int8, np.int64, np.uint64, np.float32, np.float64, object])
def test_exact_numeric_grid_matches_scalar_parser(weight, dtype):
    maximum = 1 if weight else 100
    array = np.arange(400) % (maximum + 1)
    array = array[::-2].astype(dtype)
    result = _scaled(array, len(array), "A", weight=weight)
    assert result.dtype == np.int64
    assert result.tolist() == [int(v) * (1_000_000 if weight else 1) for v in array]


def test_every_representable_weight_validates_without_per_item_parsing(monkeypatch):
    grid = np.arange(1_000_001, dtype=np.int64)
    monkeypatch.setattr("doribt.runtime.targets.integer", lambda *args: pytest.fail("scalar"))
    result = _scaled(grid / 1_000_000, len(grid), "A", weight=True)
    np.testing.assert_array_equal(result, grid)


@pytest.mark.parametrize("weight", [True, False])
@pytest.mark.parametrize(
    "value",
    [
        np.inf,
        -np.inf,
        np.nan,
        -1,
        1_000_000_001,
        np.uint64(2**64 - 1),
        True,
        np.nextafter(0.1, 1.0),
        np.nextafter(0.0, 1.0),
        np.nextafter(1.0, 0.0),
        "bad",
        Decimal("0.1234567"),
        np.float32(0.05),
        1e300,
    ],
)
def test_bad_precision_or_range_retains_scalar_failure(weight, value):
    array = np.asarray([value])
    scale = 1_000_000 if weight else 1
    label = "weight" if weight else "target quantity"
    with pytest.raises(ValueError) as reference:
        integer(array.tolist()[0], scale, label, 0, 1_000_000 if weight else 1_000_000_000)
    with pytest.raises(ValueError) as actual:
        _scaled(array, 1, "A", weight=weight)
    assert str(actual.value) == str(reference.value)


def test_immutable_matrix_and_decimal_snapshots():
    dates = data_for([10] * 3).timeline
    weights = np.asarray([Decimal(".000001"), "0.125000", 0], dtype=object)
    actual = WeightTargets(sessions=dates, weights={"A": weights})
    weights[1] = 1
    assert actual.weights["A"] == (0.000001, 0.125, 0)
    assert actual._values.tolist() == [[1], [125000], [0]]
    for array in (actual._values, actual._forced):
        with pytest.raises(ValueError):
            array.setflags(write=True)
    with pytest.raises(ValueError, match="sum"):
        replace(actual, weights={"A": [1.0] * 3, "B": [0, 0.000001, 0]})


def test_position_submission_priority_is_in_fingerprint(backend):
    data = data_for([10] * 3, [10] * 3)
    engine = Backtest(
        data, config=RunConfig(initial_cash=1000, costs=Costs(commission=0, minimum_commission=0))
    )
    ids = set()
    for sequence in ("AB", "BA"):
        target = PositionTargets(
            sessions=data.timeline, quantities={s: [100] * 3 for s in sequence}
        )
        result = engine.run(target, backend=backend)
        assert [(f.symbol, f.quantity) for f in result.fills] == [(sequence[0], 100)]
        info = result.run_info.to_dict()
        assert encode(info) == result.run_info.json
        strategy = info["strategy"]
        assert strategy["inputs"]["symbol_order"] == list(sequence)
        assert digest(strategy["inputs"]) == strategy["input_sha256"]
        ids.add(strategy["input_sha256"])
    assert len(ids) == 2


@pytest.mark.parametrize("sizing", ["close", "execution"])
def test_focus_dates_are_decisions_and_final_bar_cannot_fill(backend, sizing):
    data = data_for([10, 10, 20, 20, 15])
    engine = Backtest(
        data, config=RunConfig(initial_cash=10000, costs=Costs(commission=0, minimum_commission=0))
    )
    days = [data.sessions[2], data.sessions[-1]]
    target = WeightTargets(
        sessions=data.timeline, weights={"A": [0.5] * 5}, sizing=sizing, rebalance_on=days
    )
    days.clear()
    actual = engine.run(target, backend=backend)

    def callback(ctx):
        ctx.target_weights({"A": 0.5}, sizing=sizing, rebalance=ctx.bar_index in (2, 4))

    assert_review_parity(actual, engine.run(callback, backend=backend))
    assert actual.holdings[:, 0].tolist() == [0, 500, 500, 400, 400]
    assert [f.quantity for f in actual.fills] == [500, -100]
    assert actual.cash_units.tolist() == [10000_0000, 5000_0000, 5000_0000, 7000_0000, 7000_0000]
    inputs = actual.run_info.to_dict()["strategy"]["inputs"]
    assert inputs["rebalance_on"] == [data.sessions[i].isoformat() for i in (2, 4)]
    plain = engine.run(replace(target, rebalance_on=()), backend=backend)
    assert len(plain.fills) == 1
    assert len(actual.intents) == 3
    if sizing == "execution":
        assert actual.intents[-1].quantity is None


@pytest.mark.parametrize("sizing", ["close", "execution"])
def test_minute_partial_order_calendar_preserves_weight_replacement(backend, sizing):
    data = minute_data(days=2, frequency="5min", symbols=("A", "B"), volume=100)
    points = [data.timeline[i] for i in (3, 47, 48, 90)]
    target = WeightTargets(
        sessions=data.timeline, weights={"B": [0.4] * 96}, sizing=sizing, rebalance_on=points
    )
    engine = Backtest(data, config=RunConfig(backend=backend))
    trial = engine.run(target)
    reference = engine.run(
        lambda ctx: ctx.target_weights({"B": 0.4}, sizing=sizing, rebalance=ctx.now in points)
    )
    assert_review_parity(trial, reference)
    assert len(trial.intents) == 10
    assert {f.symbol for f in trial.fills} == {"B"}


def test_calendar_rejects_bad_time_points_and_conflicting_policy():
    days = data_for([10] * 3).timeline
    for selected in ([days[1], days[0]], [days[0]] * 2, ["2025-01-05"], [1]):
        with pytest.raises(ValueError):
            WeightTargets(sessions=days, weights={}, rebalance_on=selected)
    with pytest.raises(ValueError, match="rebalance_on"):
        WeightTargets(sessions=days, weights={}, rebalance_on=days, rebalance=True)
    minutes = minute_data(days=1).timeline
    with pytest.raises(ValueError, match="rebalance_on"):
        WeightTargets(sessions=minutes, weights={}, rebalance_on=[minutes[0].date()])
