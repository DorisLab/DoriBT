"""公司行动按实际风险处理，预计算路径逐项核对每日状态和权益事件。"""

from datetime import date, timedelta

import pytest
from corporate_fixtures import distribution, market_with_actions
from inactive_fixtures import ledger
from minute_fixtures import minute_data

from doribt import (
    Backtest,
    CorporateAction,
    PositionTargets,
    RunConfig,
    UnsupportedCorporateAction,
    WeightTargets,
)
from doribt.serialization import encode


def rights():
    action = CorporateAction(
        action_id="ri",
        symbol="A",
        kind="rights_issue",
        announced="2025-01-02",
        record_date="2025-01-03",
        ex_date="2025-01-06",
        source="合成",
    )
    return market_with_actions([10] * 5, [action], b=[10] * 5)


@pytest.mark.parametrize(
    "signal", ["held", "fixed", "target", "execution", "cancelled", "zero", "other"]
)
def test_unsupported_action_guard_only_for_real_exposure(backend, signal):
    data = rights()
    bt = Backtest(data, config=RunConfig(backend=backend))

    def strategy(ctx):
        if signal == "held" and ctx.bar_index == 0:
            ctx.order("A", 100)
        if ctx.bar_index != 1:
            return
        if signal == "fixed":
            ctx.order("A", 100)
        if signal == "cancelled":
            ctx.cancel_order(ctx.order("A", 100))
        if signal == "target":
            ctx.target_positions({"A": 100})
        if signal == "zero":
            ctx.target_positions({"A": 0})
        if signal == "other":
            ctx.order("B", 100)

    candidate = (
        WeightTargets(
            sessions=data.sessions, weights={"A": [0, 0.2, 0.2, 0.2, 0.2]}, sizing="execution"
        )
        if signal == "execution"
        else strategy
    )
    if signal in {"held", "fixed", "target", "execution"}:
        with pytest.raises(UnsupportedCorporateAction, match="unsupported rights_issue: ri"):
            bt.run(candidate)
    else:
        result = bt.run(candidate)
        assert [f.symbol for f in result.fills] == (["B"] if signal == "other" else [])


@pytest.mark.parametrize("sizing", ["close", "execution"])
def test_portfolio_zero_placeholder_is_not_an_open_order(backend, sizing):
    data = rights()
    target = WeightTargets(
        sessions=data.sessions, weights={"B": [0, 0.2, 0.2, 0.2, 0.2]}, sizing=sizing
    )
    result = Backtest(data, config=RunConfig(initial_cash=100000, backend=backend)).run(target)
    assert [(f.symbol, f.quantity) for f in result.fills] == [("B", 2000)]
    assert not result.entitlements


def compare(data, backend, target, *, safe):
    bt = Backtest(data, config=RunConfig(backend=backend, initial_cash=100000))
    result = bt.run(target)
    assert encode(ledger(result)) == encode(ledger(bt.run(lambda ctx: target(ctx))))
    plan = result.run_info.to_dict()["execution_plan"]
    if plan["jit_enabled"]:
        assert (plan["plan"] == "compiled_targets") == safe
    return result


@pytest.mark.parametrize("signal", ["first", "record_close", "other", "record_open"])
@pytest.mark.parametrize("weight", [True, False])
def test_skip_only_if_cash_entitlement_is_impossible(backend, signal, weight):
    action = distribution(pay_date="2025-01-06")
    if signal == "record_open":
        data = minute_data(frequency="5min", days=3, actions=[action])
        first = 48
    else:
        data = market_with_actions([10] * 6, [action], b=[10] * 6)
        first = int(signal == "record_close")
    symbol = "B" if signal == "other" else "A"
    values = [0] * first + ([0.05] if weight else [500]) * (len(data.timeline) - first)
    target = (
        WeightTargets(sessions=data.timeline, weights={symbol: values})
        if weight
        else PositionTargets(sessions=data.timeline, quantities={symbol: values})
    )
    safe = signal in {"other", "record_close"}
    result = compare(data, backend, target, safe=safe)
    if safe:
        assert not result.corporate_events and not result.entitlements
    else:
        assert result.entitlements[0].eligible_quantity == 500
        assert result.entitlements[0].cash_paid


def long_dates():
    sessions = [date(2025, 1, 2) + timedelta(days=i) for i in range(58)]
    return [d for d in sessions if d.weekday() < 5]


@pytest.mark.parametrize("bonus", [True, False])
def test_daily_stable_spans_preserve_settlement_dividends_tax_and_forced_rebalance(backend, bonus):
    days = long_dates()
    pay = days[22] + timedelta(days=(5 - days[22].weekday()) % 7)
    assert pay.weekday() == 5
    extra = (
        {
            "bonus_per_share": ".1",
            "taxable_bonus_amount_per_share": ".2",
            "share_credit_date": days[21],
            "share_listing_date": days[27],
        }
        if bonus
        else {}
    )
    action = distribution(record_date=days[9], ex_date=days[10], pay_date=pay, **extra)
    prices = [10] * 10 + [9] * len(days[10:])
    prices[18] = 8
    prices[29] = 12
    data = market_with_actions(prices, [action], dates=days)
    target = WeightTargets(
        sessions=days, weights={"A": [0.1] * 33 + [0] * len(days[33:])}, rebalance_on=(days[29],)
    )
    result = compare(data, backend, target, safe=False)
    assert result.entitlements[0].eligible_quantity == 1000
    assert result.dividend_receivable[10] == 1000
    assert result.dividend_receivable[days.index(pay + timedelta(days=2))] == 0
    assert result.sellable[26, 0] == 1000
    assert result.sellable[27, 0] == (1100 if bonus else 1000)
    assert result.holdings[-1, 0] == 0 and result.taxes
    assert result.report().stats["total_pnl"] == pytest.approx(result.equity[-1] - 100000)


def test_sparse_span_uses_checked_integer_valuation_when_the_bound_is_conservative():
    import numpy as np

    from doribt.kernels.segments import value_span
    from doribt.validation import MAX_MONEY

    prices = np.array([[0, 900_000_000, 1], [0, 2, 3]], dtype=np.int64)
    quantities = np.array([0, 1, 1000000], dtype=np.int64)
    assert value_span(prices, quantities, 10).tolist() == [901000010, 3000012]
    with pytest.raises(OverflowError, match="equity"):
        value_span(prices, quantities, MAX_MONEY - 900_000_000)
    prices[1, 2] = 0
    with pytest.raises(ValueError, match="valuation"):
        value_span(prices, quantities, 10)
    with pytest.raises(OverflowError, match="quantity"):
        value_span(prices, quantities * 10000, 10)
