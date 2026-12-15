"""双后端逐字段核对矩阵和逐行两条日线入口。"""

from dataclasses import fields, replace
from unittest.mock import patch

import numpy as np
import pytest
from corporate_fixtures import distribution, market_with_actions
from engine_fixtures import data_for
from market_fixtures import market

from doribt import (
    Backtest,
    MarketData,
    PositionTargets,
    PriceAdjustment,
    RuleBook,
    RunConfig,
    StrategyInputs,
    WeightTargets,
)
from doribt.kernels.compiled import prepare
from doribt.market.array_bars import DailyBars
from examples import bse_history, share_exchange


def arrays(reference):
    shape = (len(reference.sessions), len(reference.symbols))
    cols = {}
    for key in ("open", "high", "low", "close", "upper_limit", "lower_limit"):
        values = [getattr(row, key) for row in reference.bars]
        cols[key] = np.array([v / 10000 if v else np.nan for v in values]).reshape(shape)
    for key in ("status", "volume"):
        cols[key] = np.array([int(getattr(row, key)) for row in reference.bars]).reshape(shape)
    return dict(
        calendar=reference.sessions,
        instruments=reference.instruments,
        source=reference.source,
        rules=reference.rules,
        actions=reference.actions,
        adjustments=reference.adjustments,
        **cols,
    )


def corporate():
    raw = market_with_actions([10, 10, 9, 9, 9], [distribution()], b=[20] * 5)
    adjustment = PriceAdjustment(action_id="d1", factor=".9", known_on="2025-01-03", source="test")
    return replace(raw, adjustments=(adjustment,))


def reference(kind):
    if kind == "ordinary":
        return market()
    if kind == "corporate":
        return corporate()
    if kind == "quota":
        return data_for([10] * 5, rule_changes={"daily_buy_limit": 100})
    if kind == "partial":
        return data_for(
            [10, 11, 12, 10, 10],
            changes={
                1: dict(status="suspended", volume=0),
                2: dict(volume=150),
                3: dict(volume=800),
            },
        )
    if kind == "exchange":
        return share_exchange.sample()
    if kind == "bse":
        return bse_history.sample()
    raise AssertionError(kind)


def assert_fields(actual, expected):
    for field in fields(expected):
        a, b = getattr(actual, field.name), getattr(expected, field.name)
        if isinstance(b, np.ndarray):
            np.testing.assert_array_equal(a, b, err_msg=field.name)
            assert not a.flags.writeable
        else:
            assert a == b, field.name


def holding_strategy(ctx):
    window = ctx.history_matrix(bars=2)
    assert window[-1, 0] > 0
    ctx.target_weights({"A": 0.4}, rebalance=True)


@pytest.mark.parametrize("kind", ["ordinary", "corporate", "quota", "partial", "exchange", "bse"])
def test_daily_backends_match_all_account_fields_and_provenance(backend, kind):
    old = reference(kind)
    new = MarketData.from_arrays(**arrays(old))
    assert new.fingerprint == old.fingerprint
    a, b = prepare(new), prepare(old)
    assert_fields(a.compiled, b.compiled)
    np.testing.assert_array_equal(a.intrabar, b.intrabar)
    for key in a.history:
        np.testing.assert_array_equal(a.history[key], b.history[key])
    if kind == "corporate":
        for day in old.sessions:
            np.testing.assert_array_equal(
                new.prices("close", adjustment="asof", as_of=day),
                old.prices("close", adjustment="asof", as_of=day),
            )
    methods = {
        "bse": bse_history.strategy,
        "exchange": share_exchange.strategy,
        "corporate": holding_strategy,
        "ordinary": holding_strategy,
    }
    method = methods.get(kind)
    if method is None:
        method = PositionTargets(
            sessions=old.sessions, quantities={"A": [2000] * len(old.sessions)}
        )
    config = RunConfig(backend=backend, initial_cash=100000)
    left = Backtest(new, config=config).run(method)
    right = Backtest(old, config=config).run(method)
    assert left.fills
    assert_fields(left, right)


def test_rule_change_tick_and_gap_use_exact_calendar_bounds():
    base = market()
    a, b = base.rules.periods
    first = replace(a, end=base.sessions[0])
    rest = replace(a, start=base.sessions[1], rule=replace(a.rule, price_tick=".001", buy_step=1))
    args = arrays(base)
    args["rules"] = RuleBook((first, rest, b))
    args["open"][1, 0] = 10.001
    actual = MarketData.from_arrays(**args)
    assert prepare(actual).compiled.market[:, 0, 4].tolist() == [100, 10, 10]
    args["open"][0, 0] = 10.001
    with pytest.raises(ValueError, match="off tick.*A 2025-01-02"):
        MarketData.from_arrays(**args)
    args["open"][0, 0] = 10
    args["rules"] = RuleBook((first, replace(rest, start=base.sessions[2]), b))
    with pytest.raises(ValueError, match="missing historical rule.*A 2025-01-03"):
        MarketData.from_arrays(**args)


def test_rule_subclasses_cannot_be_silently_ignored():
    class Custom(RuleBook):
        def at(self, symbol, session):
            p = super().at(symbol, session)
            return replace(p, rule=replace(p.rule, price_tick=".001", buy_minimum=300))

    original = market()
    args = arrays(original)
    args["open"][1, 1] = 10.001
    args["rules"] = Custom(original.rules.periods)
    actual = MarketData.from_arrays(**args)
    compiled = prepare(actual).compiled
    assert compiled.market[1, 1, 4] == 10 and compiled.market[1, 1, 5] == 300
    with pytest.raises(ValueError, match="off tick"):
        replace(actual, rules=original.rules)


@pytest.mark.parametrize("invalid", ["predecessor", "successor"])
def test_merger_checks_without_row_materialization(invalid):
    src = share_exchange.sample()
    args = arrays(src)
    ex = src.sessions.index(src.actions[0].ex_date)
    if invalid == "predecessor":
        args["status"][ex, 0] = 1
        for k in ("open", "high", "low", "close"):
            args[k][ex, 0] = 6.2
    else:
        args["status"][ex:, 1] = 3
        args["volume"][ex:, 1] = 0
        for k in ("open", "high", "low", "close"):
            args[k][ex:, 1] = np.nan
    with patch.object(DailyBars, "__iter__", side_effect=AssertionError):
        with pytest.raises(ValueError, match=invalid):
            MarketData.from_arrays(**args)


@pytest.mark.parametrize(
    "backend,workers", [("python", 1), pytest.param("numba", 2, marks=pytest.mark.numba)]
)
def test_compiled_inputs_never_need_row_materialization(backend, workers):
    old = market()
    args = arrays(old)
    with patch.object(DailyBars, "__iter__", side_effect=AssertionError):
        data = MarketData.from_arrays(**args)
        engine = Backtest(data, config=RunConfig(backend=backend))
        x = StrategyInputs(engine)
        buy = x.select(lambda v: v.prices("close") > 0)
        cases = dict(
            qty=buy.positions(lambda mask: mask * 100),
            weights=WeightTargets(sessions=data.sessions, weights={"A": [0.6] * 3}),
        )
        reference_engine = Backtest(old, config=RunConfig(backend=backend))
        expected = reference_engine.run_many(cases, workers=workers)
        for name, actual in engine.iter_many(cases, workers=workers):
            assert_fields(actual, expected[name])
