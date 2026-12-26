"""按手算样本、缺失端点、价格事件和真实撮合核对研究报告。"""

import json

import numpy as np
import pytest
from corporate_fixtures import distribution
from engine_fixtures import data_for
from minute_fixtures import minute_data
from research_fixtures import panel

from doribt import (
    Backtest,
    Costs,
    FactorAnalysis,
    GroupComparison,
    PriceAdjustment,
    Reason,
    RunConfig,
    StrategyInputs,
)
from doribt.research import math_ops


def analysis(prices, scores, *, groups=2, horizons=(1,), **market):
    engine = Backtest(panel(prices, **market), config=RunConfig())
    factor = StrategyInputs(engine).factor(np.asarray(scores), name="trial")
    return engine, factor.evaluate(horizons=horizons, groups=groups)


def test_hand_computed_ic_rank_ic_ir_groups_decay_turnover(monkeypatch):
    monkeypatch.setattr(math_ops, "_BLOCK", 5)
    prices = [[10] * 4, [11, 12, 13, 14], [12.1, 14.4, 16.9, 19.6], [12.1, 14.4, 16.9, 19.6]]
    scores = [[1, 2, 3, 4], [4, 3, 2, 1], [1, 1, 1, 1], [4, 4, 4, 4]]
    engine, report = analysis(prices, scores, horizons=[1, 2, 4])
    assert isinstance(report, FactorAnalysis)
    assert report.sessions == engine.data.sessions
    assert report.horizons == (1, 2, 4)
    assert report.membership.tolist() == [[1, 1, 2, 2], [2, 2, 1, 1], [2, 2, 1, 1], [2, 2, 1, 1]]
    assert report.ic()[1] == (pytest.approx(1), pytest.approx(-1), None, None)
    assert report.rank_ic()[1] == (pytest.approx(1), pytest.approx(-1), None, None)
    assert report.ic()[4] == (None,) * 4
    assert report.rank_ic()[2][-2:] == (None, None)
    one, two, long = report.decay()
    assert one["ic_days"] == one["rank_ic_days"] == 2
    assert one["ic"] == pytest.approx(0) and one["rank_ic"] == pytest.approx(0)
    assert one["icir"] == pytest.approx(0) and one["rank_icir"] == pytest.approx(0)
    assert one["pairs"] == 12 and two["pairs"] == 8 and long["pairs"] == 0
    assert one["spread"] == pytest.approx(0)
    assert long["ic"] is long["icir"] is long["rank_icir"] is None
    assert long["group_returns"] == [None, None]
    rows = report.group_returns()
    assert len(rows) == 10
    assert rows[0] == {
        "date": "2025-01-02",
        "end": "2025-01-03",
        "horizon": 1,
        "group": 1,
        "members": 2,
        "observations": 2,
        "return": pytest.approx(0.15),
    }
    assert rows[1]["return"] == pytest.approx(0.35)
    assert rows[6]["return"] == pytest.approx((0.21 + 0.44) / 2)
    assert [r["turnover"] for r in report.turnover()] == [None, None, 1, 1, 0, 0, 0, 0]
    for value in (rows, report.ic(), report.coverage(), report.turnover(), report.decay()):
        json.dumps(value, allow_nan=False)
    with pytest.raises(ValueError):
        report.membership.setflags(write=True)


def test_icir_uses_sample_standard_deviation_and_ties_get_average_rank():
    prices = [[10] * 4, [11, 12, 13, 14], [12.1, 14.4, 16.9, 19.6], [13.31, 17.28, 21.97, 27.44]]
    scores = [[1, 2, 3, 4], [1, 2, 3, 4], [4, 3, 2, 1], [4, 4, 4, 4]]
    _, report = analysis(prices, scores)
    summary = report.decay()[0]
    assert summary["rank_icir"] == pytest.approx((1 / 3) / np.std([1, 1, -1], ddof=1))
    assert summary["icir"] == pytest.approx(summary["rank_icir"])
    _, tied = analysis(prices, [[2, 2, 1, 3]] * 4)
    assert tied.rank_ic()[1][0] == pytest.approx(np.corrcoef([2.5, 2.5, 1, 4], [1, 2, 3, 4])[0, 1])
    assert tied.decay()[0]["rank_icir"] is None


def test_future_missing_observation_never_backfills_membership_or_leaks_to_selection():
    scores = [[1, 2, 3, 4]] * 3
    prices = [[10] * 4, [11, 10, 13, 12], [11, 10, 13, 12]]
    engine, report = analysis(prices, scores, status=[[0] * 4, [0, 1, 0, 0], [0] * 4])
    _, complete = analysis(prices, scores)
    assert report.membership[0].tolist() == complete.membership[0].tolist() == [1, 1, 2, 2]
    # 只对 A C D 重排。若先对全部分值排名再去掉 B，相关系数将不是 0.5。
    assert report.rank_ic()[1][0] == pytest.approx(0.5)
    coverage = report.coverage()
    assert coverage[0]["paired"] == {1: 3} and coverage[-1]["paired"] == {1: None}
    assert coverage[1]["active"] == 3 and coverage[1]["valid"] == 3
    row = report.group_returns()[0]
    assert row["members"] == 2 and row["observations"] == 1 and row["return"] == pytest.approx(0.1)
    low, high = report.compare(engine)
    assert low.theoretical_return is None and low.missing_windows == 1
    assert low.account.order_reasons["suspended"] >= 1
    assert high.theoretical_return is not None
    cash = report.compare(engine, budget=0)[0]
    assert cash.theoretical_return == cash.net_return == 0
    assert cash.missing_windows == 0 and cash.cash_windows == 2


def test_thin_or_absent_universe_holds_cash_and_counts_turnover():
    prices = [[10] * 3] * 5
    scores = [[1, np.nan, np.nan], [1, 2, 3], [1, np.nan, 3], [np.nan] * 3, [1, 2, 3]]
    engine, report = analysis(prices, scores, status=[[0] * 3] * 3 + [[1] * 3, [0] * 3])
    assert report.coverage()[0]["coverage"] == pytest.approx(1 / 3)
    assert report.coverage()[3]["coverage"] is None
    assert report.membership.tolist() == [[0, 0, 0], [1, 2, 2], [1, 0, 2], [0, 0, 0], [1, 2, 2]]
    assert report.turnover()[5]["turnover"] == 0.5
    assert report.turnover()[6]["turnover"] == 1
    assert report.compare(engine)[1].cash_windows == 2


def test_date_cutoff_purges_all_crossing_labels_and_late_adjustments():
    action = distribution()
    data = panel([[10, 10], [10, 10], [9, 11], [9, 12], [9, 13]], actions=(action,))
    x = StrategyInputs(Backtest(data))
    truncated = x.close.evaluate(
        horizons=[1, 2], groups=2, adjustment="chain", end=data.sessions[1]
    )
    assert truncated.sessions == data.sessions[:2]
    assert truncated.coverage()[0]["paired"] == {1: 2, 2: None}
    assert all(r["end"] <= data.sessions[1].isoformat() for r in truncated.group_returns())
    with pytest.raises(ValueError, match="unavailable"):
        x.close.evaluate(horizons=[1], groups=2, adjustment="chain")
    adj = PriceAdjustment(action_id="d1", factor=0.9, known_on=action.ex_date, source="fictional")
    adjusted = panel(
        [[10, 10], [10, 10], [9, 11], [9, 12], [9, 13]], actions=(action,), adjustments=(adj,)
    )
    score = StrategyInputs(Backtest(adjusted)).factor(np.array([[2, 1]] * 5))
    opts = dict(horizons=[1, 2], groups=2, start="2025-01-03", end="2025-01-07")
    raw = score.evaluate(**opts)
    chain = score.evaluate(**opts, adjustment="chain")
    assert raw.group_returns()[1]["return"] == pytest.approx(-0.1)
    assert chain.group_returns()[1]["return"] == 0
    assert np.array_equal(raw.membership, chain.membership)
    assert chain.coverage()[1]["paired"] == {1: 2, 2: None}
    assert chain.decay()[1]["pairs"] == 2


@pytest.mark.parametrize("blocked", [True, False])
def test_compare_real_costs_limit_and_capacity_against_unconstrained_theory(backend, blocked):
    changes = {
        i: {"upper_limit": p, "lower_limit": 9} if blocked else {"volume": 2000}
        for i, p in ((3, 11), (5, 12), (7, 13), (9, 14))
    }
    data = data_for([10] * 5, [10, 11, 12, 13, 14], changes=changes)
    engine = Backtest(data, config=RunConfig(backend=backend, costs=Costs(commission=0)))
    report = (
        StrategyInputs(engine).factor(np.array([[1, 2]] * 5)).evaluate(horizons=[1, 2], groups=2)
    )
    low, high = report.compare(engine, horizon=2, budget=0.5)
    assert isinstance(high, GroupComparison)
    assert high.group == 2 and high.windows == 2 and high.missing_windows == 0
    assert high.theoretical_return == pytest.approx(1.1 * (1 + 0.5 * 2 / 12) - 1)
    assert low.theoretical_return == 0
    full = report.backtest(engine, group=2, horizon=2, budget=0.5)
    assert full.run_info.fingerprint == high.account.run_fingerprint
    assert full.report().stats["total_return"] == high.net_return
    assert full.run_info.to_dict()["strategy"]["composition"]["steps"][0]["stage"] == "factor_group"
    if blocked:
        assert high.net_return == 0 and not full.fills
        assert high.account.order_reasons["buy_at_upper_limit"] > 0
    else:
        assert full.fills[0].quantity == 100
        assert high.account.order_reasons[Reason.PARTICIPATION_LIMIT.value] > 0
        assert high.account.stats["total_fees"] == len(full.fills) * 5
        assert high.net_return < high.theoretical_return
    json.dumps(high.to_dict(), allow_nan=False)


def test_minutes_use_day_end_score_then_next_day_open_and_exclude_partial_horizon():
    data = minute_data(symbols=("A", "B"), days=3, frequency="5min", volume=500000)
    engine = Backtest(data)
    scores = np.tile([1, 2], (144, 1))
    scores[47] = [2, 1]
    report = StrategyInputs(engine).factor(scores).evaluate(horizons=[1, 2], groups=2)
    assert report.membership.tolist() == [[2, 1], [1, 2], [1, 2]]
    assert len(report.ic()[1]) == 3
    book = report.backtest(engine, group=2, horizon=2, budget=0.5)
    assert book.fills[0].symbol == "A"
    assert book.orders[0].created_at == data.timeline[47]
    assert book.orders[0].session == data.sessions[1]
    assert book.fills[0].timestamp == data.timeline[48]
    assert book.holdings[-1, 0] == 5000 and book.holdings[-1, 1] == 0
    daily = Backtest(panel([[10, 10]] * 7))
    restricted = StrategyInputs(daily).close.evaluate(
        horizons=[2], groups=2, start=daily.data.sessions[1]
    )
    result = restricted.backtest(daily, group=2, horizon=2)
    assert result.sessions == daily.data.sessions[1:6]


def test_bad_analysis_or_execution_options():
    engine = Backtest(panel([[10, 10]] * 4))
    score = StrategyInputs(engine).close
    for bad in (
        {"horizons": []},
        {"horizons": [1, 1]},
        {"horizons": [0]},
        {"horizons": "1"},
        {"groups": 3},
        {"groups": False},
        {"adjustment": "latest"},
        {"end": "2025-01-01"},
        {"start": "2025-01-06", "end": "2025-01-02"},
    ):
        with pytest.raises(ValueError):
            score.evaluate(**({"groups": 2} | bad))
    report = score.evaluate(horizons=[1, 5], groups=2)
    for bad in ({"group": 3}, {"group": 0}, {"horizon": 2}, {"horizon": 5}, {"budget": 1.01}):
        with pytest.raises(ValueError):
            report.backtest(engine, **({"group": 1} | bad))
    with pytest.raises(ValueError, match="same market"):
        report.compare(Backtest(panel([[11, 10]] * 4)))
