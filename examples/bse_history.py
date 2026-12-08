"""以芭薇股份真实换码日期、人工价格和成交量离线验证持仓连续性。"""

from datetime import date
from decimal import Decimal
from typing import Literal

from doridata import Bar, Client, Policy, Query, SessionFacts

from doribt import (
    Backtest,
    Context,
    Instrument,
    MarketData,
    RunConfig,
    china_rules,
    inspect_daily_records,
)

SYMBOL = "920123.BJ"
DAYS = (date(2025, 9, 29), date(2025, 9, 30), date(2025, 10, 9), date(2025, 10, 10))


class OfflineQuotes:
    name = origin = "offline"
    basis: Literal["unadjusted", "yahoo_native"] = "unadjusted"

    def read(self, query: Query, capture: object) -> list[Bar]:
        prices = {
            "837023.BJ": ((DAYS[0], 10), (DAYS[1], 10)),
            SYMBOL: ((DAYS[2], 11), (DAYS[3], 12)),
        }
        return [
            Bar.parse(d, p, p, p, p, 100_000)
            for d, p in prices[query.symbol]
            if query.start <= d <= query.end
        ]


def sample() -> MarketData:
    facts = [SessionFacts(SYMBOL, d, Decimal(13), Decimal(7), status="trading") for d in DAYS]
    return MarketData.from_doridata(
        facts,
        calendar=DAYS,
        instruments=[Instrument(symbol=SYMBOL, kind="stock")],
        rules=china_rules({SYMBOL: "bse_stock"}, start=DAYS[0], end=DAYS[-1]),
        client=Client([OfflineQuotes()]),
        policy=Policy(sources=("offline",)),
        facts_source="人工交易事实",
    )


def strategy(ctx: Context) -> None:
    if ctx.session == DAYS[0]:
        ctx.order(SYMBOL, 101)
    if ctx.session == DAYS[2]:
        ctx.order(SYMBOL, -101)


if __name__ == "__main__":
    data = sample()
    r = Backtest(data, config=RunConfig(initial_cash=10_000)).run(strategy)
    print(data.source)
    for i, d in enumerate(DAYS):
        print(d, r.holdings[i, 0], r.sellable[i, 0], r.cash[i], r.equity[i])
    print(
        "缺行样例",
        inspect_daily_records([], calendar=[DAYS[0]], symbols=[SYMBOL], rules=data.rules),
    )
