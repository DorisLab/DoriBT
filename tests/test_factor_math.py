"""截面与时序计算、可知时间、输入所有权及到真实账本的衔接。"""

from dataclasses import replace

import numpy as np
import pytest
from corporate_fixtures import distribution
from engine_fixtures import data_for
from minute_fixtures import minute_data
from research_fixtures import panel

from doribt import Backtest, Factor, PriceAdjustment, RunConfig, StrategyInputs, WeightTargets
from doribt.research import math_ops


def inputs(data):
    return StrategyInputs(Backtest(data))


def test_offline_momentum_to_weight_targets(backend):
    prices = np.array([[10 + i, 50 - i, 20 + i % 3] for i in range(26)])
    engine = Backtest(panel(prices), config=RunConfig(backend=backend))
    x = StrategyInputs(engine)
    momentum = x.close.returns(20)
    volatility = x.close.returns(1).rolling_std(20)
    score = momentum.rank() - volatility.rank()
    selection = score.topk(2)
    targets = selection.equal_weight(0.9)
    assert type(targets) is WeightTargets
    assert not selection.values[:20].any()
    assert (selection.values[20:].sum(axis=1) == 2).all()
    assert np.all(np.sum(list(targets.weights.values()), axis=0)[20:] == 0.9)
    result = engine.run(targets)
    assert result.fills[0].session == x.timeline[21]
    step = result.run_info.to_dict()["strategy"]["composition"]["steps"][0]
    assert step["stage"] == "topk"
    assert step["expression"] == score.name and "rolling_std(20" in score.name
    assert step["parameters"] == {"k": 2, "largest": True} and len(step["factor_sha256"]) == 64
    assert result.fills == engine.run(replace(targets)).fills
    with pytest.raises(ValueError, match="different market"):
        Backtest(panel(prices + 1)).run(targets)


def test_status_and_known_price_points():
    data = panel(
        [[np.nan, 5], [10, 6], [10, np.nan], [12, np.nan]], status=[[2, 0], [0, 0], [1, 3], [0, 3]]
    )
    x = inputs(data)
    assert x.prices()[2, 0] == 10
    np.testing.assert_allclose(
        x.close.values, [[np.nan, 5], [10, 6], [np.nan, np.nan], [12, np.nan]]
    )
    assert np.isnan(x.close.returns().values[-1, 0])
    assert x.close.returns(2).values[-1, 0] == pytest.approx(0.2)
    assert np.isnan(x.close.rolling_mean(2, min_periods=1).values[2]).all()
    assert x.close.rolling_sum(3, min_periods=2).values[3, 0] == 22
    assert np.isnan(x.close.rolling_sum(3).values[3, 0])
    assert not x.factor(np.ones((4, 2))).topk(1).values[2].any()
    stock = x.select(
        lambda data: np.broadcast_to(np.array([False, True]), data.status.shape).copy()
    )
    assert np.isnan(x.close.where(stock).values[:, 0]).all()
    assert x.close.where(stock).rank().values[1, 1] == 1
    assert np.isnan(x.close.lag(99).values).all()
    assert np.isnan(x.close.rolling_mean(99).values).all()


def test_ties_constants_thin_days_and_budget():
    x = inputs(panel([[10] * 4] * 4, symbols=("Z", "B", "A", "D")))
    scores = x.factor(np.array([[9, 7, 9, np.nan], [2, 2, 2, 2], [np.nan] * 4, [1, 2, 3, 4]]))
    np.testing.assert_allclose(scores.rank().values[0], [2.5 / 3, 1 / 3, 2.5 / 3, np.nan])
    np.testing.assert_allclose(
        scores.rank(ascending=False, pct=False).values[0], [1.5, 3, 1.5, np.nan]
    )
    np.testing.assert_allclose(scores.rank().values[1], [0.625] * 4)
    assert scores.topk(1).values[0].tolist() == [False, False, True, False]
    assert scores.topk(1, largest=False).values[0].tolist() == [False, True, False, False]
    assert scores.topk(9).values.sum(axis=1).tolist() == [3, 4, 0, 4]
    assert np.isnan(scores.corr(scores)[1:3]).all()
    assert scores.corr(-scores)[3] == pytest.approx(-1)
    assert np.isnan(scores.zscore().values[1:3]).all()
    np.testing.assert_allclose(scores.zscore(ddof=1).values[3], np.arange(-1.5, 2) / np.sqrt(5 / 3))
    np.testing.assert_allclose(scores.winsorize(0.25, 0.75).values[3], [1.75, 2, 3, 3.25])
    target = scores.topk(3).equal_weight(rebalance_on=x.timeline[1:2])
    assert target.weights["A"][0] == 0.333333 and target.weights["D"][0] == 0
    assert all(col[2] == 0 for col in target.weights.values())
    assert target.rebalance_on == x.timeline[1:2]


def test_external_matrix_is_copied_and_arithmetic_preserves_missing():
    x = inputs(data_for([10, 10, 10, 10]))
    a = np.array([[0], [1], [2], [np.nan]])
    f = x.factor(a, name="external")
    a[:] = 14
    assert isinstance(f, Factor)
    for v in (f, f.rank(), f * 3, f.lag(), f.zscore()):
        with pytest.raises(ValueError):
            v.values.setflags(write=True)
    np.testing.assert_allclose((2 / f).values[:, 0], [np.nan, 2, 1, np.nan])
    np.testing.assert_allclose((3 - f).values[:, 0], [3, 2, 1, np.nan])
    np.testing.assert_allclose(((1 + f) * 2 - (2 * f + 1)).values[:, 0], [1, 1, 1, np.nan])
    np.testing.assert_allclose(f.returns().values[:, 0], [np.nan, np.nan, 1, np.nan])
    assert np.isnan((f / 0).values).all()
    other = inputs(data_for([10] * 4))
    for fn in (
        lambda: f + other.close,
        lambda: f.corr(other.close),
        lambda: f.rolling_corr(other.close, 1),
        lambda: f.where(other.close.topk(1)),
    ):
        with pytest.raises(ValueError, match="same MarketData"):
            fn()


@pytest.mark.parametrize("ddof", [0, 1])
def test_chunk_boundaries_and_pairwise_rolling_against_slow_reference(monkeypatch, ddof):
    rng = np.random.default_rng(7)
    a, b = rng.normal(size=(2, 24, 7))
    a[::4, :2] = np.nan
    b[::2, 4:] = np.nan
    x = inputs(panel(np.full(a.shape, 10)))
    f, g = x.factor(a), x.factor(b)
    monkeypatch.setattr(math_ops, "_BLOCK", 19)
    for n in (1, 5, 30):
        avg = f.rolling_mean(n, min_periods=1)
        std = f.rolling_std(n, min_periods=1, ddof=ddof)
        corr = f.rolling_corr(g, n, min_periods=1)
        for t, j in np.ndindex(a.shape):
            r = slice(max(t + 1 - n, 0), t + 1)
            av, bv = a[r, j], b[r, j]
            valid = av[np.isfinite(av)]
            paired = np.isfinite(av) & np.isfinite(bv)
            if valid.size:
                assert avg.values[t, j] == pytest.approx(valid.mean())
            else:
                assert np.isnan(avg.values[t, j])
            if valid.size > ddof:
                assert std.values[t, j] == pytest.approx(valid.std(ddof=ddof))
            else:
                assert np.isnan(std.values[t, j])
            if paired.sum() >= 2:
                assert corr.values[t, j] == pytest.approx(np.corrcoef(av[paired], bv[paired])[0, 1])
            else:
                assert np.isnan(corr.values[t, j])
    huge = x.factor(1e14 + np.arange(24)[:, None] + np.zeros_like(a))
    assert huge.rolling_std(3, ddof=1).values[-1, 3] == 1


def test_extension_or_future_price_cannot_rewrite_past():
    def calculate(data):
        x = inputs(data)
        a = x.close.returns().rolling_std(2)
        b = x.close.rolling_corr(x.close.lag(), 3)
        score = (a + b).winsorize().rank()
        return (a.values, b.values, score.values, score.topk(1).values)

    prices = [[10, 5], [11, 5], [12, 6], [9, 7], [9, 4], [8, 7]]
    short = calculate(panel(prices))
    for future in ([[8, 6]], [[500, 2], [1, 10]]):
        for prefix, long in zip(short, calculate(panel(prices + future)), strict=True):
            np.testing.assert_equal(prefix, long[: len(prices)])


def test_chain_preserves_anchor_and_demands_known_event():
    action = distribution()
    factor = PriceAdjustment(action_id="d1", factor=0.9, known_on=action.ex_date, source="trial")
    data = panel([[10], [10], [9], [9], [9]], actions=(action,), adjustments=(factor,))
    x = inputs(data)
    adjusted = x.price(adjustment="chain")
    np.testing.assert_allclose(adjusted.values, 10)
    assert x.close.returns().values[2, 0] == pytest.approx(-0.1)
    assert adjusted.returns().values[2, 0] == 0
    assert (
        Backtest(data).run(adjusted.topk(1).equal_weight(0.5, rebalance=True)).fills[0].price == 10
    )
    for adjustments in ((), (replace(factor, known_on="2025-01-07"),)):
        with pytest.raises(ValueError, match="unavailable as of 2025-01-06"):
            inputs(replace(data, adjustments=adjustments)).price(adjustment="chain")
    minute = minute_data(days=3, frequency="5min", actions=(action,))
    minute = replace(minute, adjustments=(factor,))
    chain = inputs(minute).price("open", adjustment="chain")
    assert chain.values[95, 0] == 10 and chain.values[96, 0] == pytest.approx(10 / 0.9)
    assert chain.returns().values[96, 0] == pytest.approx(1 / 0.9 - 1)


def test_invalid_matrix_operations():
    x = inputs(data_for([10, 10]))
    for bad in (
        np.array([1, 2]),
        np.zeros((2, 1), bool),
        np.full((2, 1), np.inf),
        np.ma.array([[1], [2]]),
        np.array([["1"], ["2"]]),
    ):
        with pytest.raises(ValueError):
            x.factor(bad)
    f = x.close
    for fn in (
        lambda: x.price(adjustment="latest"),
        lambda: f.lag(-1),
        lambda: f.returns(0),
        lambda: f.rank(ascending=1),
        lambda: f.topk(True),
        lambda: f.topk(1, largest=0),
        lambda: f.winsorize(0.9, 0.1),
        lambda: f.rolling_mean(2, min_periods=3),
        lambda: f.rolling_std(2, ddof=2),
        lambda: f.zscore(ddof=True),
        lambda: f * True,
        lambda: f + np.inf,
        lambda: f.rolling_corr(1, 2),
        lambda: f.where(True),
        lambda: f.topk(1).equal_weight(1.01),
        lambda: f.topk(1).equal_weight(0.0000001),
    ):
        with pytest.raises((TypeError, ValueError)):
            fn()
