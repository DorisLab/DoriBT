"""独立手算两轮换股价差和共同收益区间，校验输入掩码。"""

from dataclasses import replace
from datetime import date

import numpy as np
import pytest
from engine_fixtures import data_for
from minute_fixtures import minute_data

from doribt import (
    Backtest,
    BarExecution,
    Benchmark,
    CorporateAction,
    Instrument,
    MarketData,
    PositionTargets,
    RunConfig,
    WeightTargets,
    china_rules,
)
from doribt.reporting.trades import _check_realized

DAYS = tuple(
    map(
        date.fromisoformat,
        (
            "2025-01-02 2025-01-03 2025-01-06 2025-01-07 "
            "2025-01-08 2025-01-09 2025-01-10 2025-01-13"
        ).split(),
    )
)


def merger():
    old, new = "OLD", "NEW"
    action = CorporateAction(
        action_id="m",
        symbol=old,
        kind="merger",
        announced=DAYS[0],
        record_date=DAYS[3],
        ex_date=DAYS[4],
        successor=new,
        exchange_ratio=".62",
        registration_date=DAYS[5],
        share_credit_date=DAYS[6],
        share_listing_date=DAYS[6],
        source="合成公告",
    )
    rows = []
    for i, d in enumerate(DAYS):
        for s in (old, new):
            retired = s == old and i >= 4
            p = None if retired else 6.2 if s == old else 10.5 if i == 2 else 10
            rows.append(
                dict(
                    session=d,
                    symbol=s,
                    status="delisted" if retired else "trading",
                    open=p,
                    high=p,
                    low=p,
                    close=p,
                    volume=0 if retired else 500000,
                    upper_limit=None,
                    lower_limit=None,
                )
            )
    return MarketData.from_records(
        rows,
        calendar=DAYS,
        instruments=[Instrument(symbol=s, kind="stock") for s in (old, new)],
        rules=china_rules({s: "sse_main" for s in (old, new)}, start=DAYS[0], end=DAYS[-1]),
        source="合成价格",
        actions=[action],
    )


def trade(backend, signals):
    def strategy(ctx):
        for symbol, quantity in signals.get(ctx.bar_index, ()):
            ctx.order(symbol, quantity)

    result = Backtest(
        merger(),
        config=RunConfig(
            initial_cash=100000, backend=backend, execution=BarExecution(participation=1)
        ),
    ).run(strategy)
    assert len(result.fills) == sum(map(len, signals.values()))
    return result


def test_successor_previously_flat_does_not_reuse_profit_or_opened_date(backend):
    signals = {0: [("NEW", 100)], 1: [("NEW", -100)], 2: [("OLD", 1000)], 6: [("NEW", -620)]}
    r = trade(backend, signals)
    report = r.report()
    assert not any(r.holdings[-1])
    assert [s.price_pnl for s in report.trades.sales] == [39.45, -13.22]
    assert [(t.opened, t.closed, t.holding_days, t.price_pnl) for t in report.trades.closed] == [
        (DAYS[1], DAYS[2], 3, 39.45),
        (DAYS[3], DAYS[7], 6, -13.22),
    ]
    assert report.stats["win_rate"] == 0.5
    assert report.stats["total_pnl"] == pytest.approx(26.23)
    assert r.equity[-1] - r.initial_cash == pytest.approx(26.23)
    damaged = [*report.trades.closed]
    damaged[1] = replace(damaged[1], price_pnl=26.23)
    with pytest.raises(ValueError, match="reconcile"):
        _check_realized(report.trades.sales, damaged, ())


@pytest.mark.parametrize("new_day", [0, 3, 4, 5])
def test_merger_combines_live_costs_and_both_partial_sales(backend, new_day):
    # 旧股先卖 100，余 1000 股换得 620 股。后继股可在摘牌前、到账前或到账日另买。
    signals = {1: [("OLD", 1100)], 2: [("OLD", -100)], new_day: [("NEW", 100)], 6: [("NEW", -200)]}
    r = trade(backend, signals)
    t = r.report().trades
    assert len(t.sales) == 2 and not t.closed
    (position,) = t.positions
    assert position.quantity == 520
    assert position.opened == min(DAYS[new_day + 1], DAYS[2])
    assert position.realized_price_pnl == pytest.approx(sum(s.price_pnl for s in t.sales))
    assert position.realized_price_pnl + position.unrealized_price_pnl == pytest.approx(
        r.equity[-1] - r.initial_cash
    )


def test_masked_values_never_create_orders_or_benchmark_observations():
    for mask in ([True, False, False, False], False):
        with pytest.raises(ValueError, match="unmasked"):
            PositionTargets(
                sessions=DAYS[:4], quantities={"X": np.ma.array([10000, 0, 0, 0], mask=mask)}
            )
        with pytest.raises(ValueError, match="unmasked"):
            WeightTargets(sessions=DAYS[:4], weights={"X": np.ma.array([0.9, 0, 0, 0], mask=mask)})
        with pytest.raises(ValueError, match="unmasked"):
            Benchmark(
                sessions=DAYS[:4],
                prices=np.ma.array([10, 11, 12, 13], mask=mask),
                name="合成",
                source="人工",
            )


@pytest.mark.parametrize("prices", [[100, 101, 102.01, 103.0301], [100, 105, 110.25, 115.7625]])
def test_constant_growth_and_roundoff_have_no_beta(prices):
    data = data_for([10, 10, 10.5, 10.8])
    r = Backtest(data).run(PositionTargets(sessions=data.sessions, quantities={"A": [100] * 4}))
    b = Benchmark(sessions=data.sessions, prices=prices, name="合成", source="人工")
    stats = r.stats(benchmark=b, periods_per_year=252)
    report = r.report(benchmark=b)
    assert stats["benchmark_return_periods"] == report.stats["benchmark_return_periods"] == 3
    assert stats["beta"] is report.stats["beta"] is report.stats["alpha"] is None
    for field in ("annual_tracking_error", "information_ratio"):
        assert stats[field] == pytest.approx(report.stats[field])
    assert report.stats["return_periods"] == 4


def test_small_but_measurable_variation_preserves_beta():
    data = data_for([10, 10, 10.5, 10.8])
    r = Backtest(data).run(PositionTargets(sessions=data.sessions, quantities={"A": [100] * 4}))
    prices = np.cumprod([1, 1.01, 1.01000001, 1.00999999])
    b = Benchmark(sessions=data.sessions, prices=prices, name="合成", source="人工")
    x = prices[1:] / prices[:-1] - 1
    expected = np.dot(x - x.mean(), r.returns[1:]) / np.sum((x - x.mean()) ** 2)
    assert r.report(benchmark=b).stats["beta"] == pytest.approx(expected, rel=1e-6)
    assert r.stats(benchmark=b)["beta"] == pytest.approx(expected, rel=1e-6)


def test_daily_benchmark_excludes_first_day_but_minute_benchmark_has_real_return(backend):
    data = minute_data(frequency="5min", days=2)
    r = Backtest(data, config=RunConfig(initial_cash=10000, backend=backend)).run(
        PositionTargets(sessions=data.timeline, quantities={"A": [100] * 96})
    )
    daily = Benchmark(sessions=data.sessions, prices=[110, 99], name="日线", source="人工")
    bars = Benchmark(
        sessions=data.timeline, prices=[100] + [110] * 47 + [99] * 48, name="分钟", source="人工"
    )
    a, b = r.report(benchmark=daily), r.report(benchmark=bars)
    assert a.daily[0].equity == b.daily[0].equity == 9995
    assert a.stats["benchmark_return_periods"] == 1
    assert a.stats["beta"] is a.stats["alpha"] is a.stats["annual_tracking_error"] is None
    assert b.stats["benchmark_return_periods"] == 2
    # 策略两日收益为 -0.05% 与 0，基准为 10% 与 -10%。
    assert b.stats["beta"] == pytest.approx(-0.0005 / 0.2)
    assert b.stats["alpha"] == pytest.approx(-0.00025 * 252)
