"""日频账户摘要的独立预期、分钟采样与迭代生命周期。"""

import gc
import json
import weakref
from unittest.mock import patch

import pytest
from engine_fixtures import data_for
from minute_fixtures import minute_data

from doribt import Backtest, Costs, PositionTargets, RunConfig, WeightTargets


def test_stream_matches_full_reports_and_preserves_inputs(backend):
    data = data_for([10, 10, 11, 9, 10])
    engine = Backtest(data, config=RunConfig(backend=backend))
    cases = {
        "固定": PositionTargets(sessions=data.timeline, quantities={"A": [100, 100, 0, 0, 0]}),
        "权重": WeightTargets(sessions=data.timeline, weights={"A": [0.2] * 5}),
        "无交易": PositionTargets(sessions=data.timeline, quantities={}),
    }
    labels = {k: {"p": [i]} for i, k in enumerate(cases)}
    rows = engine.summarize_many(cases, parameters=labels, workers=2 if backend == "numba" else 1)
    labels["固定"]["p"].append(2)
    actual = list(rows)
    assert [row.name for row in actual] == list(cases)
    for row, (key, target) in zip(actual, cases.items(), strict=True):
        report = engine.run(target).report()
        for name, value in row.stats.items():
            if name not in ("rejected_order_count", "unfulfilled_intent_count"):
                assert value == report.stats[name]
        assert row.data_fingerprint == data.fingerprint
        assert row.trading_days == 5 and row.run_fingerprint
        assert row.to_dict()["name"] == key
        assert json.loads(json.dumps(row.to_dict(), allow_nan=False)) == row.to_dict()
    first = actual[0]
    assert first.stats["total_fees"] == 10
    assert first.stats["total_return"] == pytest.approx(-110 / 100000)
    assert first.stats["turnover"] == pytest.approx(
        1900 / ((100000 + 99995 + 100095 + 99890 * 2) / 5)
    )
    first.parameters["p"].append(99)
    first.to_dict()["parameters"]["p"][0] = 999
    assert first.parameters == {"p": [0]}
    assert actual[-1].stats["sharpe"] is None
    with pytest.raises(TypeError):
        first.stats["total_fees"] = 0


def test_minutes_use_initial_capital_and_last_bar(backend):
    data = minute_data(frequency="5min", days=3, changes={47: {"close": 11}, 95: {"close": 9}})

    def buy(ctx, *, size):
        if ctx.bar_index == 0:
            ctx.order("A", size)

    result = Backtest(data, config=RunConfig(backend=backend)).run(buy, parameters={"size": 100})
    fields = (
        "return_periods",
        "total_fees",
        "annual_return",
        "sharpe",
        "max_drawdown",
        "final_cash",
        "turnover",
        "commission",
        "annual_volatility",
        "sortino",
        "transfer_fee",
        "dividend_tax",
    )
    row = result.summary(metrics=fields, periods_per_year=12, risk_free_rate=0.02)
    report = result.report(periods_per_year=12, risk_free_rate=0.02)
    assert dict(row.stats) == {name: report.stats[name] for name in fields}
    assert row.trading_days == row.stats["return_periods"] == 3
    assert row.start == data.sessions[0] and row.end == data.sessions[-1]
    assert row.run_fingerprint == result.run_info.fingerprint
    assert row.parameters == {"size": 100}


def test_reasons_and_requested_columns():
    data = data_for([10, 10, 10], changes={1: {"volume": 100}})
    engine = Backtest(data, config=RunConfig(costs=Costs(commission=0, minimum_commission=0)))

    def buy(ctx):
        if ctx.bar_index == 0:
            ctx.order("A", 200)
        if ctx.bar_index == 2:
            ctx.order("A", 100)

    result = engine.run(buy)
    row = result.summary(metrics=["total_return", "slippage_cost"])
    assert row.stats == {"total_return": 0.0, "slippage_cost": 0}
    assert row.order_reasons["participation_limit"] == 1
    assert row.order_reasons["unexecuted"] == 1
    assert row.intent_reasons == {}
    assert Backtest(data).run(buy).summary().intent_reasons["end_of_data"] == 1
    assert "sharpe" not in row.to_dict()
    other = Backtest(data).run(lambda ctx: None)
    assert other.summary(metrics=["slippage_cost"]).stats["slippage_cost"] is None


def test_summary_releases_book_before_yield_and_skips_unrequested_statistics():
    data = data_for([10, 10, 9])
    engine = Backtest(data)
    cases = {"a": PositionTargets(sessions=data.timeline, quantities={})}
    refs = []

    original = Backtest._run

    def collect(*args, **kwargs):
        result = original(*args, **kwargs)
        refs.append(weakref.ref(result))
        return result

    with (
        patch.object(Backtest, "_run", collect),
        patch("doribt.research.summary._risk", side_effect=AssertionError),
        patch("doribt.reporting.result.BacktestResult.report", side_effect=AssertionError),
    ):
        stream = engine.summarize_many(cases, metrics=["total_return"])
        assert next(stream).stats == {"total_return": 0.0}
        gc.collect()
        assert refs[0]() is None


def test_invalid_metric_or_labels_before_iteration():
    engine = Backtest(data_for([10, 10]))
    target = PositionTargets(sessions=engine.data.sessions, quantities={})
    for metrics in ("sharpe", ["wrong"], [], ["sharpe", "sharpe"]):
        with pytest.raises(ValueError, match="metric"):
            engine.summarize_many({"x": target}, metrics=metrics)
    with pytest.raises(ValueError, match="match"):
        engine.summarize_many({"x": target}, parameters={"y": {}})
    with pytest.raises(ValueError, match="periods"):
        engine.summarize_many({"x": target}, periods_per_year=0)
