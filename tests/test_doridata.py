"""通过 DoriData 的真实选源、日历和逐日事实校验验证 DoriBT 入口。"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from doridata import Bar, Client, Policy, Query, SessionFacts

from doribt import (
    Backtest,
    CorporateAction,
    Costs,
    Instrument,
    MarketData,
    PositionTargets,
    PriceAdjustment,
    RunConfig,
    TradingStatus,
    china_rules,
)

ETF, STOCK = "510300.SH", "600000.SH"
DAYS = (date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6))
ETF_BARS = (
    Bar.parse(DAYS[0], "4.001", "4.010", "4.000", "4.005", 1001),
    Bar.parse(DAYS[1], "4.031", "4.052", "4.020", "4.040", 1802),
    Bar.parse(DAYS[2], "4.090", "4.120", "4.080", "4.100", 2503),
)
ETF_FACTS = tuple(
    SessionFacts(ETF, day, Decimal("4.500"), Decimal("3.500"), status="trading") for day in DAYS
)


class QuoteSource:
    basis = "unadjusted"

    def __init__(self, name, bars):
        self.name = self.origin = name
        self.bars = bars
        self.queries = []

    def read(self, query, capture):
        self.queries.append(query)
        return self.bars.get(query.symbol, ())


@pytest.fixture
def request_args():
    primary = QuoteSource("primary", {ETF: ETF_BARS})
    return dict(
        facts=ETF_FACTS,
        calendar=DAYS,
        instruments=[Instrument(symbol=ETF, kind="etf")],
        rules=china_rules({ETF: "sse_equity_etf"}, start=DAYS[0], end=DAYS[-1]),
        client=Client([primary]),
        policy=Policy(sources=("primary",)),
    )


def test_selected_quotes_run_as_one_portfolio_with_independent_trading_facts(backend):
    primary = QuoteSource("primary", {ETF: ETF_BARS})
    stock_bars = [
        Bar.parse(day, 10, 10, 10, 10, volume, state=state)
        for day, (volume, state) in zip(
            DAYS, [(301, "trading"), (0, "suspended"), (302, "trading")], strict=True
        )
    ]
    backup = QuoteSource("backup", {STOCK: stock_bars})
    instruments = [Instrument(symbol=ETF, kind="etf"), Instrument(symbol=STOCK, kind="stock")]
    stock_facts = [SessionFacts(STOCK, day, Decimal("11"), Decimal("9")) for day in DAYS]
    action = CorporateAction(
        action_id="distribution",
        symbol=STOCK,
        kind="distribution",
        announced=DAYS[0],
        record_date=DAYS[1],
        ex_date=DAYS[2],
        pay_date=DAYS[2],
        cash_per_share=".10",
        source="合成分红公告",
    )
    adjustment = PriceAdjustment(
        action_id=action.action_id, factor=".99", known_on=DAYS[1], source="合成除息参考价"
    )
    market = MarketData.from_doridata(
        reversed([*ETF_FACTS, *stock_facts]),
        calendar=[day.isoformat() for day in DAYS],
        instruments=instruments,
        rules=china_rules({ETF: "sse_equity_etf", STOCK: "sse_main"}, start=DAYS[0], end=DAYS[-1]),
        client=Client([primary, backup]),
        policy=Policy(sources=("primary", "backup")),
        facts_source="合成交易所记录",
        actions=[action],
        adjustments=[adjustment],
    )
    assert primary.queries == [
        Query.daily(item.symbol, DAYS[0], DAYS[-1], asset=item.kind, expected_sessions=DAYS)
        for item in instruments
    ]
    assert backup.queries == primary.queries[1:]
    assert market.symbols == (ETF, STOCK)
    assert market.prices("close").tolist() == [[4.005, 10], [4.040, 10], [4.100, 10]]
    assert (market.bars[0].volume, market.bars[0].upper_limit) == (1001, 45_000)
    assert market.bars[3].status == TradingStatus.SUSPENDED
    assert (market.actions, market.adjustments) == ((action,), (adjustment,))
    assert f"{ETF}=primary, {STOCK}=backup" in market.source
    assert "合成交易所记录" in market.source

    targets = PositionTargets(sessions=DAYS, quantities={ETF: [100] * 3})
    backtest = Backtest(market, initial_cash=1000, costs=Costs(commission=0, minimum_commission=0))
    result = backtest.run(targets, backend=backend)
    assert [(f.session, f.symbol, f.quantity, f.price_units) for f in result.fills] == [
        (DAYS[1], ETF, 100, 40_310)
    ]
    assert result.equity_units.tolist() == [10_000_000, 10_009_000, 10_069_000]
    assert result.run_info.to_dict()["data"]["source"] == market.source


def test_partial_quotes_and_conflicting_references_fail_the_whole_load(request_args):
    source = QuoteSource("primary", {ETF: ETF_BARS[:-1]})
    with pytest.raises(ValueError, match=rf"{ETF}.*primary=incomplete.*{DAYS[-1]}"):
        MarketData.from_doridata(**(request_args | {"client": Client([source])}))

    changed = replace(ETF_BARS[0], close=Decimal("4.002"))
    reference = QuoteSource("reference", {ETF: [changed, *ETF_BARS[1:]]})
    primary = QuoteSource("primary", {ETF: ETF_BARS})
    with pytest.raises(ValueError, match=rf"{ETF}.*conflict.*{DAYS[0]} close.*4.005.*4.002"):
        MarketData.from_doridata(
            **(
                request_args
                | {
                    "client": Client([primary, reference]),
                    "policy": Policy(sources=("primary",), references=("reference",)),
                }
            )
        )


@pytest.mark.parametrize(
    ("facts", "match"),
    [
        (ETF_FACTS[:-1], "每个交易日"),
        ((*ETF_FACTS, ETF_FACTS[0]), "唯一"),
        ((replace(ETF_FACTS[0], symbol=STOCK), *ETF_FACTS[1:]), STOCK),
        ((replace(ETF_FACTS[0], status=None), *ETF_FACTS[1:]), "trading state"),
        ((replace(ETF_FACTS[0], status="suspended"), *ETF_FACTS[1:]), "suspension"),
        ((replace(ETF_FACTS[0], lower_limit=None), *ETF_FACTS[1:]), "both price limits"),
    ],
)
def test_missing_contradictory_or_misassigned_facts_are_rejected(request_args, facts, match):
    with pytest.raises(ValueError, match=match):
        MarketData.from_doridata(**(request_args | {"facts": facts}))


def test_foreign_exchange_and_unordered_calendar_fail_before_fetch(request_args):
    client = request_args["client"]
    source = client.providers["primary"]
    with pytest.raises(ValueError, match="strictly increasing"):
        MarketData.from_doridata(**(request_args | {"calendar": DAYS[::-1]}))
    both = [*request_args["instruments"], Instrument(symbol=STOCK, kind="stock")]
    with pytest.raises(ValueError, match=rf"{STOCK}.*每个交易日"):
        MarketData.from_doridata(**(request_args | {"instruments": both}))
    with pytest.raises(ValueError, match="KWEB.US"):
        MarketData.from_doridata(
            **(
                request_args
                | {
                    "instruments": [Instrument(symbol="KWEB.US", kind="etf")],
                    "facts": (),
                }
            )
        )
    assert not source.queries


@pytest.mark.parametrize(
    "old,new",
    [
        ("833819", "920819"),
        ("830799", "920799"),
        ("831445", "920445"),
        ("430489", "920489"),
        ("839167", "920167"),
        ("834682", "920682"),
        ("837023", "920123"),
    ],
)
@pytest.mark.parametrize("unified", [False, True])
def test_bse_default_split_and_canonical_keep_one_position(backend, old, new, unified):
    if new == "920123":
        dates = "2025-09-29 2025-09-30 2025-10-09 2025-10-10"
    else:
        dates = "2025-04-29 2025-04-30 2025-05-06 2025-05-07"
    days = tuple(map(date.fromisoformat, dates.split()))
    old, new = old + ".BJ", new + ".BJ"
    bars = [Bar.parse(d, 10, 10, 10, 10, 100000) for d in days]
    source = QuoteSource("offline", {new: bars} if unified else {old: bars[:2], new: bars[2:]})
    kwargs = {"bj_code_mode": "canonical"} if unified else {}
    data = MarketData.from_doridata(
        [SessionFacts(new, d, Decimal(13), Decimal(7), status="trading") for d in days],
        calendar=days,
        instruments=[Instrument(symbol=new, kind="stock")],
        rules=china_rules({new: "bse_stock"}, start=days[0], end=days[-1]),
        client=Client([source]),
        policy=Policy(sources=("offline",)),
        facts_source="离线换码",
        **kwargs,
    )
    assert data.symbols == (new,)
    expected = (
        [(new, days[0], days[3])] if unified else [(old, days[0], days[1]), (new, days[2], days[3])]
    )
    assert [(q.symbol, q.start, q.end) for q in source.queries] == expected
    result = Backtest(data, config=RunConfig(backend=backend)).run(
        PositionTargets(sessions=days, quantities={new: [100, 100, 0, 0]})
    )
    assert result.holdings[:, 0].tolist() == [0, 100, 100, 0]
    assert result.sellable[:, 0].tolist() == [0, 0, 100, 0]
    assert [(f.symbol, f.quantity) for f in result.fills] == [(new, 100), (new, -100)]


def test_older_manually_installed_connector_cannot_fetch_pilot_with_wrong_code(monkeypatch):
    from doribt.market import doridata as connector

    monkeypatch.setattr(connector, "__version__", "0.5.12")
    pilot = "920799.BJ"
    d = date(2025, 5, 6)
    source = QuoteSource("offline", {pilot: [Bar.parse(d, 10, 10, 10, 10, 100000)]})
    kwargs = dict(
        calendar=[d],
        instruments=[Instrument(symbol=pilot, kind="stock")],
        facts=[SessionFacts(pilot, d, Decimal(13), Decimal(7), status="trading")],
        rules=china_rules({pilot: "bse_stock"}, start=d, end=d),
        client=Client([source]),
        policy=Policy(sources=("offline",)),
        facts_source="离线换码",
    )
    with pytest.raises(ImportError, match=r"0\.5\.13.*0\.5\.12"):
        MarketData.from_doridata(**kwargs)
    assert source.queries == []
    assert MarketData.from_doridata(bj_code_mode="canonical", **kwargs).symbols == (pilot,)
    assert [q.symbol for q in source.queries] == [pilot]
