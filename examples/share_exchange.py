"""海通 A 股换股，交易所日期和比例来自发行人公告；行情和委托用于离线对账。"""

from datetime import date, timedelta

from doribt import (
    Backtest,
    Context,
    CorporateAction,
    Costs,
    Instrument,
    MarketData,
    RunConfig,
    china_rules,
)

OLD, NEW = "600837.SH", "601211.SH"
SOURCE = "https://static.cninfo.com.cn/finalpage/2025-03-14/1222789432.PDF"


def sample() -> MarketData:
    # 买入发生于模拟区间开头。春节假期和周末从样本交易日历剔除。
    first = date(2025, 1, 14)
    dates = [first + timedelta(days=n) for n in range(64)]
    days = [d for d in dates if d.weekday() < 5 and not date(2025, 1, 28) <= d <= date(2025, 2, 4)]
    exchange = CorporateAction(
        action_id="haitong-A-2025",
        symbol=OLD,
        kind="merger",
        announced="2025-02-26",
        record_date="2025-03-03",
        ex_date="2025-03-04",
        successor=NEW,
        exchange_ratio=".62",
        registration_date="2025-03-13",
        share_credit_date="2025-03-17",
        share_listing_date="2025-03-17",
        source=SOURCE,
    )
    rows = []
    for session in days:
        for symbol in (OLD, NEW):
            retired = symbol == OLD and session >= date(2025, 3, 4)
            price = None if retired else 6.20 if symbol == OLD else 10.0
            paused = symbol == OLD and session >= date(2025, 2, 6)
            rows.append(
                dict(
                    session=session,
                    symbol=symbol,
                    status="delisted" if retired else "suspended" if paused else "trading",
                    open=price,
                    high=price,
                    low=price,
                    close=price,
                    volume=0 if paused else 500_000,
                    upper_limit=None,
                    lower_limit=None,
                )
            )
    return MarketData.from_records(
        rows,
        calendar=days,
        instruments=[Instrument(symbol=s, kind="stock") for s in (OLD, NEW)],
        rules=china_rules({OLD: "sse_main", NEW: "sse_main"}, start=days[0], end=days[-1]),
        source="人工价格、成交量、交易状态及委托；换股日期与比例依据公告",
        actions=[exchange],
    )


def strategy(ctx: Context) -> None:
    if ctx.session == date(2025, 1, 14):
        ctx.order(OLD, 1000)
    if ctx.session == date(2025, 3, 13):
        ctx.order(NEW, -620)
    if ctx.session == date(2025, 3, 17):
        ctx.order(NEW, -620)


if __name__ == "__main__":
    account = Backtest(
        sample(),
        config=RunConfig(initial_cash=20_000, costs=Costs(commission=0, minimum_commission=0)),
    ).run(strategy)
    for event in account.corporate_events:
        print(event.session, event.symbol, event.kind, event.quantity)
    print("期末现金", account.cash[-1])
