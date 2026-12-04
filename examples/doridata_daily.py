"""用中芯国际上市后五个交易日的腾讯日线回测单日反转策略。"""

from datetime import date

from doridata import Policy, SessionFacts

from doribt import Backtest, Context, Instrument, MarketData, RunConfig, china_rules

SYMBOL = "688981.SH"


def load_market() -> MarketData:
    days = tuple(date(2020, 7, d) for d in (16, 17, 20, 21, 22))
    # 上市公告书给出的无涨跌幅限制适用于首五个交易日。
    announcement = (
        "https://star.sse.com.cn/disclosure/listedinfo/bulletin/star/c/688981_20200715_1.pdf"
    )
    facts = [
        SessionFacts(
            SYMBOL, day, upper_limit=None, lower_limit=None, status="trading", unrestricted=True
        )
        for day in days
    ]
    return MarketData.from_doridata(
        facts,
        calendar=days,
        instruments=[Instrument(symbol=SYMBOL, kind="stock")],
        rules=china_rules({SYMBOL: "sse_star"}, start=days[0], end=days[-1]),
        policy=Policy(sources=("tencent",)),
        facts_source=announcement,
    )


def daily_reversal(ctx: Context) -> None:
    close = ctx.history(SYMBOL, bars=2)
    if len(close) == 2:
        target = 200 if close[-1] < close[-2] else 0
        ctx.target_positions({SYMBOL: target})


def main() -> None:
    data = load_market()
    result = Backtest(data, config=RunConfig(initial_cash=100_000)).run(daily_reversal)
    print("行情与交易事实来源", data.source)
    print("成交日 股数 成交价（元） 费用（元）")
    for fill in result.fills:
        print(fill.session, fill.quantity, fill.price, fill.fees)
    print("期末权益（元）", result.equity[-1])


if __name__ == "__main__":
    main()
