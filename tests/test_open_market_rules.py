from datetime import date
from decimal import Decimal

import pytest
from minute_fixtures import minute_data

from doribt import Backtest, BarExecution, RiskWarningPeriod, china_rules, inspect_daily_records
from doribt.accounting.taxes import TaxBook
from examples import bse_history
from examples.share_exchange import NEW, OLD, sample, strategy


def test_bse_fee_switch_and_open_end():
    rules = china_rules({"X": "bse_stock"}, start="2021-01-01", end=date.max)
    with pytest.raises(ValueError, match="missing historical rule"):
        rules.at("X", date(2021, 11, 14))
    rule = rules.at("X", date(2022, 4, 28)).rule
    assert (rule.buy_minimum, rule.buy_step, rule.sell_minimum, rule.sell_step) == (100, 1, 100, 1)
    assert rule.transfer_fee == Decimal(".000025") and rule.order_maximum == 1_000_000
    assert rules.at("X", date(2022, 4, 29)).rule.transfer_fee == Decimal(".00001")
    assert rules.at("X", date.max).rule.stamp_duty_sell == Decimal(".0005")
    assert rules.provenance()["reviewed_on_by_profile"] == {"bse_stock": "2026-12-08"}


def test_bse_old_code_holding_remains_sellable_across_switch(backend):
    r = Backtest(bse_history.sample(), initial_cash=10_000, execution=BarExecution()).run(
        bse_history.strategy, backend=backend
    )
    assert r.holdings[:, 0].tolist() == [0, 101, 101, 0]
    assert r.sellable[:, 0].tolist() == [0, 0, 101, 0]
    assert [f.quantity for f in r.fills] == [101, -101]
    assert r.cash_units[-1] == 101_913_700


def test_bse_expiry_uses_dividend_record_date():
    book = TaxBook({"X": "stock"}, frozenset({"X"}))
    book.reconcile(date(2027, 12, 24), {"X": 100})
    book.attach("X", "valid", 1_000_000, date(2027, 12, 31))
    book.reconcile(date(2028, 1, 4), {"X": 50})
    assert book.payable == 100_000
    with pytest.raises(ValueError, match="2027-12-31"):
        book.attach("X", "expired", 1_000_000, date(2028, 1, 4))


def test_coverage_lists_every_gap_and_unknown():
    days = ["2026-12-07", "2026-12-08"]
    rules = china_rules({"A": "sse_main", "B": "bse_stock"}, start=days[0], end=days[-1])
    issues = inspect_daily_records(
        [],
        calendar=days,
        symbols=["A", "B"],
        rules=rules,
        known_status={("B", date(2026, 12, 7)): "unlisted", ("A", date(2026, 12, 8)): "suspended"},
    )
    assert [i.detail for i in issues] == ["unknown", "suspended", "unlisted", "unknown"]


def test_exchange_separates_registration_and_sale(backend):
    data = sample()
    result = Backtest(data, initial_cash=20_000, execution=BarExecution()).run(
        strategy, backend=backend
    )
    old, new = data.symbols.index(OLD), data.symbols.index(NEW)
    for d in (4, 13, 14):
        i = data.sessions.index(date(2025, 3, d))
        assert result.holdings[i, old] == 0 and result.pending_shares[i, new] == 620
        assert result.sellable[i, new] == result.holdings[i, new] == 0
        assert result.equity_units[i] == result.cash_units[i] + 62_000_000
    i = data.sessions.index(date(2025, 3, 17))
    assert result.holdings[i, new] == result.sellable[i, new] == 620
    assert [(f.symbol, f.quantity) for f in result.fills] == [(OLD, 1000), (NEW, -620)]
    assert result.report().stats["total_pnl"] == pytest.approx(result.cash[-1] - 20_000)
    assert (date(2025, 3, 13), "exchange_registered") in [
        (e.session, e.kind) for e in result.corporate_events
    ]


@pytest.mark.parametrize(
    "profile,limit", [("bse_stock", 200_000), ("sse_main", 500_000), ("szse_main", 500_000)]
)
def test_risk_limit_dates(profile, limit):
    book = china_rules(
        {"A": profile},
        start="2026-11-01",
        end="2026-12-08",
        risk_warnings=[RiskWarningPeriod("A", "2026-11-02", "2026-12-01", "测试公告")],
    )
    assert book.at("A", date(2026, 11, 2)).rule.daily_buy_limit == limit
    assert book.at("A", date(2026, 12, 2)).rule.daily_buy_limit == 0


def test_pending_orders_partial_fills_cancel_and_daily_reset(backend):
    data = minute_data(volume=100, frequency="5min", rule_changes={"daily_buy_limit": 500})

    def strategy(ctx):
        if ctx.bar_index == 0:
            ctx.order("A", 400, valid_for="day")
        elif ctx.bar_index == 1:
            ctx.order("A", 200)
            ctx.cancel_order(1)
            ctx.order("A", 400, valid_for="day")
        elif ctx.bar_index == 47:
            ctx.order("A", 500, valid_for="day")

    r = Backtest(data, execution=BarExecution(participation=1)).run(strategy, backend=backend)
    assert [(o.filled, o.reason.value) for o in r.orders][1] == (0, "daily_buy_limit")
    assert [o.filled for o in r.orders] == [100, 0, 400, 500]


def test_target_children_share_direct_order_quota(backend):
    data = minute_data(volume=1000, frequency="5min", rule_changes={"daily_buy_limit": 500})

    def strategy(ctx):
        if ctx.bar_index == 0:
            ctx.order("A", 200)
            ctx.target_positions({"A": 900})

    r = Backtest(data, execution=BarExecution(participation=1)).run(strategy, backend=backend)
    assert sum(f.quantity for f in r.fills if f.session == data.sessions[0]) == 500
    assert r.holdings[-1, 0] == 900


@pytest.mark.parametrize("repurchase,expected", [(True, 0), (False, 200_000)])
def test_sell_old_stock_and_optional_same_day_buyback(backend, repurchase, expected):
    from corporate_fixtures import distribution

    data = minute_data(days=3, frequency="5min", volume=10_000, actions=[distribution()])

    def strategy(ctx):
        if ctx.bar_index == 0:
            ctx.order("A", 100)
        elif ctx.bar_index == 96:
            ctx.order("A", -100)
        elif ctx.bar_index == 97 and repurchase:
            ctx.order("A", 100)

    r = Backtest(data, execution=BarExecution(participation=1)).run(strategy, backend=backend)
    assert sum(t.amount_units for t in r.taxes) == expected
    if repurchase:
        assert r.tax_lots[0].acquired == data.sessions[0]
