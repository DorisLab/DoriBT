"""从可复用的矩阵部件到成交账本，验证时间轴、函数边界与溯源。"""

import hashlib
from dataclasses import replace

import numpy as np
import pytest
from corporate_fixtures import distribution, market_with_actions
from engine_fixtures import data_for
from minute_fixtures import minute_data
from test_compiled_fastpath_review import assert_review_parity

from doribt import (
    Allocation,
    Backtest,
    PositionTargets,
    RunConfig,
    Selection,
    StrategyInputs,
    TradingStatus,
    WeightTargets,
    weight_quantity,
)
from doribt.serialization import encode


def rising(x, *, n):
    closes = x.prices()
    result = np.zeros(closes.shape, dtype=bool)
    result[n:] = closes[n:] > closes[:-n]
    return result


def active(x):
    return (x.status == TradingStatus.TRADING) & (x.volume > 0)


@pytest.mark.parametrize("style", ["daily", "minute", "corporate", "quota", "legacy"])
def test_components_preserve_order_and_original_execution_plan(backend, style):
    if style == "corporate":
        data = market_with_actions([10] * 5, [distribution()])
    elif style == "quota":
        data = data_for([10] * 5, rule_changes={"daily_buy_limit": 100})
    elif style == "minute":
        data = minute_data(days=1, frequency="5min", volume=100)
    else:
        data = data_for([10, 11, 12, 10, 9], [11, 10, 15, 14, 10])
    config = RunConfig(backend=backend)
    engine = Backtest(data, config=None if style == "legacy" else config)
    x = StrategyInputs(engine)
    assert (x.timeline, x.symbols) == (data.timeline, data.symbols)
    first = x.select(active)
    assert isinstance(first, Selection)
    assert np.shares_memory(x.prices(), StrategyInputs(engine.with_config(config)).prices())
    assert x.volume.shape == x.status.shape == (len(x.timeline), len(x.symbols))
    allocated = first.allocate(lambda m, w: m * w, w=0.4)
    assert isinstance(allocated, Allocation)
    sized = first.positions(lambda m: m * 300)
    capped = allocated.risk(lambda w, limit: np.minimum(w, limit), limit=0.25)
    more = capped.positions(lambda w: w * 1200)
    weight = capped.weights(rebalance_on=x.timeline[2:3])
    assert type(weight) is WeightTargets and type(more) is type(sized) is PositionTargets
    assert sized == more
    for target in (sized, weight, more):
        result = engine.run(target, backend=backend)
        ref = engine.run(lambda ctx, t=target: t(ctx), backend=backend)
        assert_review_parity(result, ref)
        assert result.fills
        info = result.run_info.to_dict()
        assert encode(info) == result.run_info.json
        proof = info["strategy"]["composition"]
        assert proof["market_sha256"] == data.fingerprint
        assert proof["steps"][0]["function"]["name"] == "active"
        assert proof["steps"][0]["function"]["source_sha256"]
        if target is weight:
            assert proof["steps"] == list(capped.steps)
            assert proof["steps"][-1]["parameters"] == {"limit": 0.25}
        if style in {"daily", "minute"} and info["execution_plan"]["jit_enabled"]:
            assert info["execution_plan"]["plan"] == "compiled_targets"
        fresh = replace(target)
        direct = engine.run(fresh, backend=backend)
        assert direct.run_info.to_dict()["execution_plan"] == info["execution_plan"]
        assert_review_parity(result, direct)


def test_prefix_no_future_bars_and_readonly_inputs():
    days = [10, 13, 9, 10, 14]
    x = StrategyInputs(Backtest(data_for(days)))
    prefix = StrategyInputs(Backtest(data_for(days[:3])))
    a = x.select(active)
    b = x.signal(rising, n=1)
    mask = a & b
    assert np.array_equal(mask.values[:3], prefix.signal(rising, n=1).values)
    assert mask.values[:, 0].tolist() == [False, True, False, True, True]
    allocation = mask.allocate(lambda m: m * 0.35)
    for values in (
        x.prices(),
        x.prices("low"),
        x.status,
        x.volume,
        a.values,
        mask.values,
        allocation.values,
    ):
        with pytest.raises(ValueError):
            values.setflags(write=True)
    assert x.prices() is not x.prices()
    assert mask.values is not mask.values
    assert allocation.values.shape == x.prices().shape == mask.values.shape == (5, 1)
    assert [step["stage"] for step in allocation.steps] == [
        "select",
        "signal",
        "intersection",
        "allocate",
    ]
    for step, item in zip(allocation.steps, [a, b, mask, allocation], strict=True):
        assert step["output_sha256"] == hashlib.sha256(item.values.tobytes()).hexdigest()
    with pytest.raises(TypeError):
        StrategyInputs(None)
    with pytest.raises(ValueError, match="field"):
        x.prices("amount")


def test_parameters_and_result_are_snapshots_and_calls_are_reused():
    engine = Backtest(data_for([10, 10, 10]), config=RunConfig())
    x = StrategyInputs(engine)
    raw = np.ones((3, 1), dtype=bool, order="F")
    arg = {"tags": ["A"]}
    calls = []

    def screen(x, *, config):
        calls.append(x)
        config["tags"].append("B")
        return raw

    m = x.select(screen, config=arg)
    raw[0, 0] = False
    assert arg["tags"] == ["A"]
    arg["tags"].clear()
    m.steps[0]["parameters"].clear()
    assert m.steps[0]["parameters"]["config"]["tags"] == ["A"]
    targets = {
        str(i): m.positions(lambda selected, size: selected * size, size=i) for i in [100, 200]
    }
    results = engine.run_many(targets)
    assert calls == [x]
    assert [r.fills[0].quantity for r in results.values()] == [100, 200]
    with pytest.raises(ValueError, match="JSON"):
        x.signal(screen, config={"bad": object()})
    assert len(calls) == 1


def test_axis_identity_and_market_fingerprint():
    old = data_for([10, 11, 12])
    new = data_for([10, 11, 13])
    select = StrategyInputs(Backtest(old)).select(active)
    with pytest.raises(ValueError, match="same MarketData"):
        select & StrategyInputs(Backtest(new)).select(active)
    with pytest.raises(TypeError):
        select & 1
    for target in (
        select.allocate(lambda m: m * 0.5).weights(),
        select.positions(lambda m: m * 100),
    ):
        for other in (Backtest(new), Backtest(new, config=RunConfig())):
            with pytest.raises(ValueError, match="different market"):
                other.run(target)
            with pytest.raises(ValueError, match="different market"):
                other.iter_many({"bad": target})
        assert Backtest(data_for([10, 11, 12])).run(target).fills


@pytest.mark.parametrize(
    "bad", [1, [[True]], np.array([True]), np.ones((3, 1)), np.ma.ones((3, 1))]
)
def test_reject_broadcast_dtype_and_masked_array(bad):
    x = StrategyInputs(Backtest(data_for([10] * 3)))
    with pytest.raises(ValueError, match="signal"):
        x.signal(lambda _: bad)


@pytest.mark.parametrize("bad", [np.inf, np.nan, -1, True, "1", 1 + 0j])
def test_reject_bad_stage_outputs(bad):
    x = StrategyInputs(Backtest(data_for([10] * 3)))
    m = x.select(active)
    with pytest.raises(ValueError, match="allocate"):
        m.allocate(lambda _: np.full((3, 1), bad))


def test_selection_precision_and_no_silent_renormalization():
    x = StrategyInputs(Backtest(data_for([10, 12], [11, 10])))
    valid = x.signal(rising, n=1)
    weights = valid.allocate(lambda m: m * 0.2)
    for stage in (valid.allocate, valid.positions, weights.risk, weights.positions):
        with pytest.raises(ValueError, match="outside"):
            stage(lambda m: np.ones(m.shape))
    with pytest.raises(ValueError, match="precision"):
        valid.allocate(lambda m: m / 3).weights()
    with pytest.raises(ValueError, match="sum"):
        x.select(active).allocate(lambda m: m * 0.7).weights()
    with pytest.raises(ValueError, match="precision"):
        valid.positions(lambda m: m * 0.5)


def shares(**kwargs):
    data = data_for([10])
    args = dict(
        equity_units=100_000_000,
        weight_ppm=200_000,
        price_units=100_000,
        current=0,
        rule=data.rules.at("A", data.sessions[0]).rule,
    )
    return weight_quantity(**(args | kwargs))


def test_public_integer_sizing_is_an_absolute_target():
    assert shares() == 200
    assert shares(current=np.int64(150)) == 150
    assert shares(current=350) == 250
    assert shares(current=350, weight_ppm=0, price_units=0) == 0
    with pytest.raises(ValueError, match="valuation"):
        shares(price_units=0)
    with pytest.raises(OverflowError):
        shares(equity_units=10**14, weight_ppm=1_000_000, price_units=1)
    for key, value in [("current", -1), ("price_units", -1), ("weight_ppm", 1_000_001)]:
        with pytest.raises(ValueError):
            shares(**{key: value})
    for opts in [
        dict(current=True),
        dict(rule=None),
        dict(weight_ppm=0.2),
        dict(current=np.bool_(False)),
    ]:
        with pytest.raises(TypeError):
            shares(**opts)
