"""按生效日手算申报与风险额度，并用独立回调验证编译后的逐项记录。"""

from dataclasses import replace
from datetime import date

import numpy as np
import pytest
from engine_fixtures import data_for
from inactive_fixtures import ledger
from minute_fixtures import minute_data

from doribt import (
    Backtest,
    BarExecution,
    Costs,
    Instrument,
    MarketData,
    PositionTargets,
    Reason,
    RiskWarningPeriod,
    RuleBook,
    RunConfig,
    VolumeImpact,
    WeightTargets,
    china_rules,
)
from doribt.serialization import encode

DAYS = tuple(map(date.fromisoformat, ("2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05")))


def market(symbols, rules, days=DAYS):
    return MarketData.from_records(
        [
            dict(
                session=d,
                symbol=s,
                status="trading",
                open=10,
                high=10,
                low=10,
                close=10,
                volume=20_000_000,
                upper_limit=None,
                lower_limit=None,
            )
            for d in days
            for s in symbols
        ],
        instruments=[Instrument(symbol=s, kind="stock") for s in symbols],
        calendar=days,
        rules=rules,
        source="人工申报边界",
    )


def engine(data, backend):
    return Backtest(
        data,
        config=RunConfig(
            backend=backend, initial_cash=10_000_000, execution=BarExecution(participation=1)
        ),
    )


def compare(bt, target):
    actual = bt.run(target)
    direct = bt.run(lambda ctx: target(ctx))
    assert encode(ledger(actual)) == encode(ledger(direct))
    return actual


@pytest.mark.parametrize("subject", ["A", "B", "C"])
@pytest.mark.parametrize("profile,cap", [("sse_main", 500_000), ("bse_stock", 200_000)])
def test_quota_on_any_symbol_not_just_the_last(backend, subject, profile, cap):
    symbols = ("C", "A", "B")
    rules = china_rules(
        dict.fromkeys(symbols, profile),
        start=DAYS[0],
        end=DAYS[-1],
        risk_warnings=[RiskWarningPeriod(subject, DAYS[1], DAYS[2], "测试公告")],
    )
    assert rules.has_buy_limits
    data = market(symbols, rules)
    with pytest.raises(ValueError, match="daily buy limits"):
        Backtest(data)
    bt = engine(data, backend)

    def send(ctx):
        if ctx.bar_index == 0:
            ctx.order(subject, cap + 100)
            ctx.order(subject, cap)
            ctx.order(subject, 100)
            ctx.order("C" if subject != "C" else "A", 100)

    r = bt.run(send)
    assert [o.filled for o in r.orders] == [0, cap, 0, 100]
    assert [o.reason for o in r.orders[::2]] == [Reason.DAILY_BUY_LIMIT] * 2
    for target in (
        PositionTargets(sessions=DAYS, quantities={subject: [cap + 100] * 4}),
        WeightTargets(sessions=DAYS, weights={subject: [(cap + 100) / 1_000_000] * 4}),
    ):
        actual = compare(bt, target)
        assert [(f.session, f.quantity) for f in actual.fills] == [(DAYS[1], cap), (DAYS[2], 100)]
        if backend == "numba":
            plan = actual.run_info.to_dict()["execution_plan"]
            assert plan["plan"] == "compiled_targets"
    assert not bt._inputs().daily_limits.flags.writeable


@pytest.mark.parametrize("limited", [False, True])
def test_unsorted_intents_keep_cash_priority_on_both_queues(backend, limited):
    symbols = ("A", "B", "C")
    rules = china_rules(
        dict.fromkeys(symbols, "sse_main"),
        start=DAYS[0],
        end=DAYS[-1],
        risk_warnings=[RiskWarningPeriod("A", DAYS[1], DAYS[2], "测试公告")] if limited else [],
    )
    bt = Backtest(
        market(symbols, rules),
        config=RunConfig(
            backend=backend, initial_cash=1100, execution=BarExecution(participation=1)
        ),
    )
    target = PositionTargets(sessions=DAYS, quantities={s: [100] * 4 for s in reversed(symbols)})
    actual = compare(bt, target)
    assert [order.symbol for order in actual.orders[:3]] == ["C", "B", "A"]
    # 首单花费 1005.01 元。余款扣除下一笔最低佣金后不足买 9 股，允许部分成交。
    assert [(fill.symbol, fill.quantity) for fill in actual.fills] == [("C", 100), ("B", 8)]


def test_reassigned_legacy_inputs_cannot_bypass_limits(backend):
    bt = Backtest(data_for([10] * 3))
    bt.run(lambda ctx: None, backend=backend)
    bt.data = data_for([10] * 3, rule_changes={"daily_buy_limit": 100})
    target = PositionTargets(sessions=bt.data.sessions, quantities={"A": [200] * 3})
    with pytest.raises(ValueError, match="daily buy limits"):
        bt.run(target, backend=backend)
    with pytest.raises(ValueError, match="daily buy limits"):
        bt.run_many({"重试": target}, backend=backend)


@pytest.mark.parametrize("mode", ["position", "close", "execution"])
def test_chinext_reform_uses_first_executable_session(backend, mode):
    days = tuple(map(date.fromisoformat, ("2020-08-21", "2020-08-24", "2020-08-25", "2020-08-26")))
    data = market(("A",), china_rules({"A": "szse_chinext"}, start=days[0], end=days[-1]), days)
    bt = engine(data, backend)
    rejected = bt.run(lambda ctx: ctx.order("A", 400_000) if ctx.bar_index == 0 else None)
    assert rejected.orders[0].reason == Reason.INVALID_QUANTITY
    assert not rejected.fills
    target = (
        PositionTargets(sessions=days, quantities={"A": [400_000] * 4})
        if mode == "position"
        else WeightTargets(sessions=days, weights={"A": [0.4] * 4}, sizing=mode)
    )
    r = compare(bt, target)
    assert [(f.session, f.quantity) for f in r.fills] == [(days[1], 300_000), (days[2], 100_000)]
    assert r.intents[0].closed == days[2]


def change_rule(data, split, **changes):
    (original,) = data.rules.periods
    before = replace(original, end=data.sessions[split - 1])
    after = replace(original, start=data.sessions[split], rule=replace(original.rule, **changes))
    return replace(data, rules=RuleBook((before, after)))


def test_first_executable_rule_includes_sell_size_step_and_price_tick(backend):
    data = change_rule(data_for([10] * 5), 2, order_maximum=300, price_tick=".05", buy_step=200)

    def strategy(ctx):
        if ctx.bar_index == 0:
            ctx.order("A", 400)
        if ctx.bar_index == 1:
            ctx.order("A", -400)
            ctx.order("A", 200)
            with pytest.raises(ValueError, match="tick"):
                ctx.order("A", 100, limit_price=10.01)

    r = engine(data, backend).run(strategy)
    assert [o.filled for o in r.orders] == [400, 0, 0]
    assert all(o.reason == Reason.INVALID_QUANTITY for o in r.orders[1:])
    target = PositionTargets(sessions=data.sessions, quantities={"A": [400, 0, 0, 0, 0]})
    assert [f.quantity for f in compare(engine(data, backend), target).fills] == [400, -300, -100]


def test_minute_overnight_relaxation_and_multiple_completed_children(backend):
    data = minute_data(frequency="5min", rule_changes={"order_maximum": 200})
    data = change_rule(data, 1, order_maximum=300)
    bt = engine(data, backend)
    r = bt.run(lambda ctx: ctx.order("A", 300) if ctx.bar_index == 47 else None)
    assert [f.quantity for f in r.fills] == [300]
    target = PositionTargets(sessions=data.timeline, quantities={"A": [0] * 47 + [400] * 49})
    r = compare(bt, target)
    assert [(f.timestamp, f.quantity) for f in r.fills] == [
        (data.timeline[48], 300),
        (data.timeline[49], 100),
    ]
    assert len(r.orders) == 2


@pytest.mark.parametrize("style", ["quantity", "close", "execution"])
def test_quota_tracks_partial_fills_replacements_sells_and_overnight_reset(backend, style):
    data = minute_data(
        frequency="5min",
        volume=100,
        settlement=0,
        rule_changes={"daily_buy_limit": 500, "order_maximum": 400},
    )
    # 先成交 100，替换掉原 300 的余单，继续买满额度。卖出 200 不能恢复买入额度。
    values = np.array([400, 700, 700, 700, 700, 300, 300] + [700] * 89)
    if style == "quantity":
        target = PositionTargets(sessions=data.timeline, quantities={"A": values})
    else:
        target = WeightTargets(
            sessions=data.timeline, weights={"A": values / 1_000_000}, sizing=style
        )
    bt = Backtest(
        data,
        config=RunConfig(
            initial_cash=10_000_000,
            backend=backend,
            costs=Costs(commission=0, minimum_commission=0),
            execution=BarExecution(participation=1),
        ),
    )
    r = compare(bt, target)
    assert r.orders[0].status == "cancelled" and r.orders[0].filled == 100
    assert [f.quantity for f in r.fills if f.session == data.sessions[0]] == [100] * 5 + [-100] * 2
    assert [f.quantity for f in r.fills if f.session == data.sessions[1]] == [100] * 4
    assert r.holdings[-1, 0] == 700


def test_close_reservation_uses_only_decision_volume(backend):
    snapshots = []

    def signal(ctx):
        if ctx.bar_index == 0:
            ctx.order("A", 1000)
            snapshots.append(ctx.orders[-1].frozen_cash_units)

    for volume in (10, 1_000_000):
        data = data_for([10, 10, 10], changes={1: dict(volume=volume)})
        Backtest(
            data,
            config=RunConfig(
                backend=backend,
                execution=BarExecution(participation=1, slippage=VolumeImpact(".2")),
            ),
        ).run(signal)
    assert snapshots[0] == snapshots[1] > 0


def test_star_quantity_and_completed_intents_before_replacement(backend):
    data = market(("A",), china_rules({"A": "sse_star"}, start=DAYS[0], end=DAYS[-1]))
    bt = engine(data, backend)
    target = PositionTargets(sessions=DAYS, quantities={"A": [100001, 100001, 0, 0]})
    r = compare(bt, target)
    assert [f.quantity for f in r.fills] == [99801, 200, -100000]
    assert r.intents[0].status == "fulfilled"
    assert r.intents[0].closed == DAYS[2]
    assert r.intents[1].status == "unexecuted"
    seen = []

    def replace_on_fill(ctx):
        if ctx.bar_index == 0:
            ctx.target_positions({"A": 200})
        if ctx.bar_index == 1:
            seen.append(ctx.intents[0].status)
            ctx.target_positions({"A": 0})

    assert [i.status for i in bt.run(replace_on_fill).intents] == ["fulfilled", "fulfilled"]
    assert seen == ["fulfilled"]


def test_quota_and_partial_order_do_not_duplicate_audit_events(backend):
    data = minute_data(volume=100, frequency="5min", rule_changes={"daily_buy_limit": 500})
    snapshots = []

    def place(ctx):
        if ctx.bar_index == 0:
            ctx.order("A", 400, valid_for="day")
            ctx.order("A", 200)
            snapshots.extend(order.events for order in ctx.orders)
        elif ctx.bar_index == 1:
            snapshots.append(ctx.orders[0].events)
            ctx.cancel_order(1)
            ctx.order("A", 400, valid_for="day")

    result = engine(data, backend).run(place)
    assert snapshots == [
        ("created", "accepted"),
        ("created", "rejected"),
        ("created", "accepted", "partially_filled"),
    ]
    assert [o.events for o in result.orders] == [
        ("created", "accepted", "partially_filled", "cancelled"),
        ("created", "rejected"),
        ("created", "accepted", "filled"),
    ]
    assert [o.filled for o in result.orders] == [100, 0, 400]


@pytest.mark.numba
@pytest.mark.parametrize("kind", ["position", "close", "execution"])
def test_mixed_quota_multiple_symbols_high_turnover_and_cash_sharing(kind):
    data = minute_data(
        days=3,
        symbols=("A", "B", "C"),
        volume=170,
        frequency="5min",
        settlement=0,
        rule_changes={"daily_buy_limit": 750, "order_maximum": 400},
    )
    a, b, c = data.rules.periods
    middle = replace(b, rule=replace(b.rule, daily_buy_limit=0))
    early = replace(c, end=data.sessions[0])
    late = replace(c, start=data.sessions[1], rule=replace(c.rule, daily_buy_limit=1200))
    data = replace(data, rules=RuleBook((a, middle, early, late)))
    rng = np.random.default_rng(301)
    q = {
        symbol: rng.integers(0, 9, size=len(data.timeline)) * 100
        for symbol in reversed(data.symbols)
    }
    weights = {s: v / 4000 for s, v in q.items()}
    target = (
        PositionTargets(sessions=data.timeline, quantities=q)
        if kind == "position"
        else WeightTargets(sessions=data.timeline, weights=weights, sizing=kind)
    )
    bt = Backtest(
        data, config=RunConfig(initial_cash=40000, execution=BarExecution(participation=1))
    )
    expected = bt.run(lambda ctx: target(ctx))
    for call in (lambda ctx: target(ctx), target):
        result = bt.run(call, backend="numba")
        assert encode(ledger(result)) == encode(ledger(expected))
    for i, session in enumerate(data.sessions):
        counts = {
            s: sum(
                f.quantity
                for f in result.fills
                if f.quantity > 0 and f.session == session and f.symbol == s
            )
            for s in data.symbols
        }
        assert 0 < counts["A"] <= 750 and counts["B"] > 1200
        assert 0 < counts["C"] <= (1200 if i else 750)


@pytest.mark.parametrize("sizing", ["close", "execution"])
@pytest.mark.parametrize("symbols", [("A", "B"), ("B", "A"), ("A",)])
def test_callback_integer_weights_match_public_decimal_requests(backend, sizing, symbols):
    data = data_for([10, 10, 9, 8, 7], [20, 20, 22, 21, 19])
    weights = {"A": [0.123456, 0.123456, 0.123456, 0.5, 0.5], "B": [0.2, 0.2, 0.2, 0.2, 0.1]}
    target = WeightTargets(
        sessions=data.timeline,
        weights={s: weights[s] for s in symbols},
        sizing=sizing,
        rebalance_on=(data.timeline[2],),
    )
    bt = engine(data, backend)
    saved = []

    def from_mapping(ctx):
        saved.append(ctx)
        ctx.target_weights(
            {s: weights[s][ctx.bar_index] for s in symbols},
            sizing=sizing,
            rebalance=ctx.bar_index == 2,
        )

    actual = bt.run(lambda ctx: target(ctx))
    assert encode(ledger(actual)) == encode(ledger(bt.run(from_mapping)))
    assert encode(ledger(actual)) == encode(ledger(bt.run(target)))
    with pytest.raises(RuntimeError, match="callback"):
        target(saved[-1])


def test_prevalidated_execution_weights_in_callback_still_need_bar_execution():
    data = data_for([10, 10, 10])
    target = WeightTargets(
        sessions=data.timeline, weights={"A": [0.1, 0.3, 0.4]}, sizing="execution"
    )
    with pytest.raises(RuntimeError, match="execution sizing requires BarExecution"):
        Backtest(data).run(lambda ctx: target(ctx))
