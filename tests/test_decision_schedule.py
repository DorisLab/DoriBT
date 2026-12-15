"""稀疏决策只减少回调，账户、价格窗口及权益处理仍逐 bar 验证。"""

from dataclasses import replace
from decimal import Decimal
from unittest.mock import patch

import numpy as np
import pytest
from engine_fixtures import data_for
from minute_fixtures import minute_data
from test_compiled_fastpath_review import assert_review_parity
from test_price_adjustments import adjustment, data_with_factors

from doribt import Backtest, Costs, PositionTargets, RunConfig, WeightTargets
from doribt.runtime.daily import _Run
from doribt.serialization import encode
from doribt.validation import integer, ratio


@pytest.mark.parametrize("case", ["minute", "corporate", "legacy", "daily_buy_limit", "daily"])
def test_callback_dates_preserve_all_account_events(backend, case):
    if case == "minute":
        data = minute_data(frequency="5min", volume=100)
    elif case in ("corporate", "legacy"):
        data = data_with_factors()
    else:
        rules = {"daily_buy_limit": 100} if case == "daily_buy_limit" else {}
        data = data_for([10, 10, 11, 12, 12], rule_changes=rules)
    engine = Backtest(data, config=None if case == "legacy" else RunConfig(backend=backend))
    # 卖出后预留下一交易日结算红利税，覆盖无回调日的资金变动。
    end = -3 if case in ("corporate", "legacy") else -2
    days = [data.timeline[0], data.timeline[end]]
    seen = []

    def strategy(ctx, *, amount):
        seen.append((ctx.now, ctx.bar_index, ctx.account, ctx.orders, ctx.intents))
        ctx.record(decision=ctx.bar_index)
        ctx.target_positions({"A": amount if ctx.bar_index == 0 else 0})

    def guarded(ctx):
        if ctx.now in days:
            strategy(ctx, amount=500)

    reference = engine.run(guarded, backend=backend)
    expected = seen.copy()
    seen.clear()
    with patch.object(_Run, "_invoke", autospec=True, side_effect=_Run._invoke) as invoke:
        result = engine.run(strategy, parameters={"amount": 500}, backend=backend, decision_on=days)
        assert invoke.call_count == 2
    assert seen == expected
    assert result.fills and result.holdings[1, 0] > 0
    if case == "minute":
        assert len(result.fills) > 2
        assert result.reserved_shares is not None
    if case in ("corporate", "legacy"):
        assert result.corporate_events
        assert result.tax_payments
        assert result.tax_payable_units[-2:].tolist() == [100 * 10_000, 0]
    info = result.run_info.to_dict()
    assert info["decision_on"] == [p.isoformat() for p in days]
    assert info["execution_plan"]["plan"] == "bar_callbacks"
    assert info["parameters"] == {"amount": 500}
    assert result.run_info.json == encode(info)
    assert "decision_on" not in reference.run_info.to_dict()
    assert result.outputs["strategy"].series["decision"].values[1] is None
    assert_review_parity(replace(result, run_info=reference.run_info), reference)


@pytest.mark.parametrize("minutes", [False, True])
def test_clock_validation_and_mutating_the_callers_list(minutes):
    data = minute_data(frequency="5min") if minutes else data_for([10, 11, 12])
    engine = Backtest(data, config=RunConfig())
    points = data.timeline
    days = [p.isoformat() for p in points[:2]]
    seen = []

    def visit(ctx):
        seen.append(ctx.now)
        days.clear()

    engine.run(visit, decision_on=days)
    assert seen == list(points[:2])
    for bad in (
        [],
        points[:1] * 2,
        points[:2][::-1],
        ["2099-01-01"],
        ["2025-01-02T09:31:00+08:00"],
    ):
        with pytest.raises(ValueError):
            engine.run(visit, decision_on=bad)
    assert seen == list(points[:2])
    with pytest.raises(ValueError, match="callbacks"):
        engine.run(PositionTargets(sessions=points, quantities={}), decision_on=points)
    with pytest.raises(ValueError, match="callbacks"):
        engine.run(WeightTargets(sessions=points, weights={}), decision_on=points)


@pytest.mark.parametrize("field", ["open", "high", "low", "close"])
@pytest.mark.parametrize("minutes", [False, True])
def test_history_matrix_prices_as_known_by_the_current_bar(minutes, field):
    data = minute_data(symbols=("A", "B"), frequency="5min") if minutes else data_with_factors()

    def check(ctx):
        for mode in ("asof", "raw"):
            for bars in (None, 1, 3):
                kwargs = dict(adjustment=mode, bars=bars, field=field)
                values = ctx.history_matrix(**kwargs)
                assert values.base is None
                assert not values.flags.writeable
                expected = np.column_stack([ctx.history(s, **kwargs) for s in ctx.symbols])
                np.testing.assert_array_equal(values, expected)
                values.setflags(write=True)
                values[-1, :] = -1
                np.testing.assert_array_equal(ctx.history_matrix(**kwargs), expected)

    Backtest(data).run(check, decision_on=(*data.timeline[:3], data.timeline[-1]))


def test_future_factor_and_invalid_windows_do_not_leak():
    data = replace(data_with_factors(), adjustments=(adjustment(known_on="2025-01-08"),))

    def check(ctx):
        for kwargs in ({"field": "volume"}, {"adjustment": "last"}, {"bars": 0}):
            with pytest.raises(ValueError):
                ctx.history_matrix(**kwargs)
        if ctx.bar_index in (2, 3):
            with pytest.raises(ValueError, match="unavailable"):
                ctx.history_matrix(adjustment="asof")
        else:
            assert len(ctx.history_matrix(adjustment="asof")) == ctx.bar_index + 1

    Backtest(data).run(check)


def test_dynamic_sparse_maps_validate_before_first_intent(backend):
    engine = Backtest(
        data_for([10, 10, 10], [10, 10, 10]),
        config=RunConfig(
            backend=backend, initial_cash=10_000, costs=Costs(commission=0, minimum_commission=0)
        ),
    )
    saved = []

    def dynamic(ctx):
        with pytest.raises(ValueError, match="unknown"):
            ctx.target_weights({"A": 0.3, "other": 0.5})
        with pytest.raises(ValueError, match="precision"):
            ctx.target_positions({"A": 100, "B": 1.2})
        assert not ctx.intents
        ctx.target_weights({"B": 0.25, "A": 0.5})
        saved.append(ctx)

    outcome = engine.run(dynamic, decision_on=["2025-01-02"])
    assert [o.symbol for o in outcome.orders] == ["A", "B"]
    assert outcome.holdings[-1].tolist() == [500, 200]
    with pytest.raises(RuntimeError):
        saved[0].target_weights({})


def test_ratio_matches_strict_decimal_conversion():
    for i in range(1_000_001):
        assert ratio(i / 1_000_000) == i
    for value in [
        0.1 + 0.2,
        0.3,
        -0.0,
        1 + 1e-15,
        float("inf"),
        float("nan"),
        True,
        Decimal("0.0000009"),
        "1.1",
        np.float32(0.1),
        np.float64(0.11),
    ]:
        try:
            expected = integer(value, 1_000_000, "weight", 0, 1_000_000)
        except ValueError:
            with pytest.raises(ValueError):
                ratio(value, "weight")
        else:
            assert ratio(value, "weight") == expected
