"""逐账户与搜索对照、随机抽样、失败保留、并发顺序以及内存上界。"""

import gc
import json
import weakref
from dataclasses import replace

import numpy as np
import pytest
from engine_fixtures import data_for
from research_fixtures import panel

from doribt import Backtest, Costs, PositionTargets, RunConfig, SearchStudy, StrategyInputs
from doribt.research.trials import Grid


def momentum(x, *, lookback, topk):
    return x.close.returns(lookback).topk(topk).equal_weight(0.8)


def fixed(x, *, lots):
    return PositionTargets(sessions=x.timeline, quantities={"A": [100 * lots] * len(x.timeline)})


def market():
    return panel([[10, 10], [10, 11], [11, 10], [12, 9], [13, 10], [14, 9], [15, 8], [16, 8]])


def test_matches_independent_accounts_and_rerun(backend):
    engine = Backtest(market(), config=RunConfig(backend=backend))
    params = {"lookback": [1, 2, 3], "topk": [1, 2]}
    metrics = ["annual_return", "sharpe", "max_drawdown"]
    study = engine.search(momentum, params=params, metrics=metrics, batch_size=4)
    assert isinstance(study, SearchStudy)
    params["topk"][0] = 999
    metrics.clear()
    rows = study.summary()
    assert [(i["parameters"]["lookback"], i["parameters"]["topk"]) for i in rows] == [
        (i, j) for i in (1, 2, 3) for j in (1, 2)
    ]
    json.dumps(rows, allow_nan=False)
    rows[0]["parameters"]["topk"] = 123
    assert study.trials[0].parameters == {"lookback": 1, "topk": 1}
    for t in study.trials:
        assert t.status == "ok"
        direct = engine.run(momentum(StrategyInputs(engine), **t.parameters))
        for key, value in t.stats.items():
            assert value == direct.report().stats[key]
        replay = study.rerun(t)
        assert t.account.run_fingerprint == replay.run_info.fingerprint
        assert replay.summary().parameters == t.parameters
        assert replay.orders == direct.orders and replay.fills == direct.fills
        np.testing.assert_array_equal(replay.equity_units, direct.equity_units)
    assert study.best().stats["annual_return"] == max(r["annual_return"] for r in rows)
    assert study.best("max_drawdown").stats["max_drawdown"] == min(r["max_drawdown"] for r in rows)
    assert study.best(maximize=False).stats["annual_return"] == min(
        r["annual_return"] for r in rows
    )
    assert study.rerun().run_info.fingerprint == study.best().account.run_fingerprint
    for fn in (
        lambda: study.best("missing"),
        lambda: study.stability("missing"),
        lambda: study.rerun(replace(study.best())),
        study.holdout,
    ):
        with pytest.raises(ValueError):
            fn()


def test_costs_reprice_same_parameter_through_real_execution():
    config = RunConfig(costs=Costs(commission=0, minimum_commission=5))
    engine = Backtest(market(), config=config)
    study = engine.search(fixed, params={"lots": [1, 2, 3]})
    assert study.best().parameters == {"lots": 3}
    scenarios = study.sensitivity()
    assert scenarios["baseline"].stats == study.best().stats
    assert scenarios["baseline"].stats["total_fees"] == 5
    assert scenarios["double_commission"].stats["total_fees"] == 10
    assert scenarios["double_commission"].stats["total_return"] == pytest.approx(1790 / 100000)
    free = replace(config, costs=Costs(commission=0, minimum_commission=0))
    result = study.sensitivity({"free": free}, trial=study.trials[0])["free"]
    assert result.stats["total_fees"] == 0
    assert result.stats["total_return"] == pytest.approx(0.006)
    with pytest.raises(ValueError):
        study.sensitivity({})


def test_preserve_exceptions_and_constraint_skips_with_null_metrics():
    def strategy(x, lots):
        if lots == 1:
            raise ArithmeticError("bad parameter")
        if lots == 2:
            return np.zeros((5, 2))
        return fixed(x, lots=0)

    s = Backtest(market()).search(
        strategy, params={"lots": [1, 2, 3, 4, 5]}, constraint=lambda p: p["lots"] != 3
    )
    assert [t.status for t in s.trials] == ["failed", "failed", "skipped", "ok", "ok"]
    assert "ArithmeticError: bad parameter" == s.trials[0].error
    assert "PositionTargets" in s.trials[1].error
    assert s.summary()[2]["total_return"] is None
    assert s.best().number == 3
    assert s.stability()[3]["valid_neighbors"] == 1
    assert s.stability()[3]["possible_neighbors"] == 2
    with pytest.raises(ValueError, match="no valid"):
        s.best("sharpe")
    with pytest.raises(ValueError, match="successful trial"):
        s.rerun(s.trials[0])
    failed = Backtest(market()).search(fixed, params={"lots": [0, 1]}, constraint=lambda p: 1)
    assert all(t.status == "failed" and "constraint" in t.error for t in failed.trials)
    with pytest.raises(ValueError, match="no valid"):
        failed.best()


def test_grid_neighborhood_and_random_sample_no_materialized_cartesian_product():
    engine = Backtest(market())
    opts = dict(params={"lookback": [1, 2, 4], "topk": [2, 1]})
    full = engine.search(momentum, **opts)
    for i, neighbors in enumerate(((1, 2), (0, 3), (0, 3, 4), (1, 2, 5), (2, 5), (3, 4))):
        row = full.stability()[i]
        scores = [full.trials[j].stats["total_return"] for j in neighbors]
        assert row["mean"] == pytest.approx(np.mean(scores))
        assert row["min"] == min(scores) and row["max"] == max(scores)
        assert row["possible_neighbors"] == row["valid_neighbors"] == len(neighbors)
    opts.update(method="random", seed=42, n_trials=4)
    one = engine.search(momentum, **opts, batch_size=1)
    two = engine.search(momentum, **opts, batch_size=3)
    assert one.summary() == two.summary()
    assert len({t.index for t in one.trials}) == 4
    assert all(t.parameters == full.trials[t.index].parameters for t in one.trials)
    assert engine.search(momentum, **(opts | {"seed": 1})).summary() != two.summary()
    huge = Grid.create({f"a{i}": range(100) for i in range(8)}, "random", 7, 17)
    assert len(set(huge.indices)) == 7
    assert list(huge.parameters(10**16 - 1).values()) == [99] * 8


@pytest.mark.numba
def test_parallel_preserves_order_when_trials_fail():
    engine = Backtest(market(), config=RunConfig(backend="numba"))
    params = {"lookback": [2, 0, 1, 3], "topk": [1, 2]}
    a = engine.search(momentum, params=params, workers=1)
    b = engine.search(momentum, params=params, workers=2)
    assert [(t.status, t.error, t.parameters, t.stats) for t in a.trials] == [
        (t.status, t.error, t.parameters, t.stats) for t in b.trials
    ]
    assert a.best().number == b.best().number
    assert b.rerun().orders == a.rerun().orders


def test_callback_can_fail_mid_trial_and_next_account_is_clean():
    def signal(ctx, *, lots):
        if ctx.bar_index == 0:
            ctx.order("A", lots * 100)
        elif lots == 2 and ctx.bar_index == 1:
            raise RuntimeError("bad callback")

    engine = Backtest(market(), config=RunConfig())
    study = engine.search(signal, params={"lots": [1, 2, 3]}, kind="callback", batch_size=2)
    assert [t.status for t in study.trials] == ["ok", "failed", "ok"]
    assert study.best().parameters == {"lots": 3}
    assert "bad callback" in study.trials[1].error
    assert study.rerun().orders == engine.run(signal, parameters={"lots": 3}).orders


def test_peak_live_targets_and_books_bounded_by_batch_and_workers(monkeypatch):
    targets, books = [], []
    original = Backtest._run

    def tracked(*args, **kwargs):
        assert not any(ref() is not None for ref in books)
        result = original(*args, **kwargs)
        books.append(weakref.ref(result))
        return result

    def factory(x, lots):
        target = fixed(x, lots=lots)
        targets.append(weakref.ref(target))
        assert sum(ref() is not None for ref in targets) <= 3
        return target

    monkeypatch.setattr(Backtest, "_run", tracked)
    study = Backtest(market()).search(factory, params={"lots": range(15)}, batch_size=3)
    gc.collect()
    assert len(books) == 15 and all(t.status == "ok" for t in study.trials)
    assert not any(ref() is not None for ref in targets + books)


def test_replay_rejects_external_mutation_and_keeps_engine_snapshot():
    box = [1]

    def factory(x, lots):
        return fixed(x, lots=lots * box[0])

    engine = Backtest(market())
    study = engine.search(factory, params={"lots": [1, 2]})
    engine.data = data_for([10, 10])
    assert study.rerun().sessions == market().sessions
    box[0] = 2
    with pytest.raises(ValueError, match="targets differ"):
        study.rerun()

    def callback(ctx, lots):
        ctx.target_positions({"A": 100 * lots * box[0]})

    study = Backtest(market()).search(callback, params={"lots": [1]}, kind="callback")
    box[0] = 1
    with pytest.raises(ValueError, match="differs"):
        study.rerun()


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"lots": []},
        {"lots": "ab"},
        {"lots": [1, 1]},
        {"lots": [np.nan]},
        {"lots": [{}]},
        {"1a": [1]},
        {"bad": [1]},
    ],
)
def test_parameter_validation(params):
    with pytest.raises(ValueError):
        Backtest(market()).search(fixed, params=params)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"batch_size": 0},
        {"workers": True},
        {"workers": 2},
        {"workers": 2, "kind": "callback"},
        {"kind": "oops"},
        {"objective": "unknown"},
        {"maximize": "yes"},
        {"method": "no"},
        {"method": "random", "n_trials": 1},
        {"method": "random", "seed": 3, "n_trials": 2},
        {"seed": 4},
        {"constraint": 1},
        {"holdout_days": -1},
        {"holdout_days": 8},
        {"resume": True},
        {"periods_per_year": None},
        {"risk_free_rate": True},
    ],
)
def test_invalid_global_options_raise_before_any_candidate(kwargs):
    with pytest.raises((ValueError, TypeError)):
        Backtest(market()).search(fixed, params={"lots": [1]}, **kwargs)
