"""用中芯国际上市后五个交易日的腾讯日线回测单日反转策略。"""

from datetime import date

from doridata import Policy, SessionFacts

from doribt import Backtest, Context, Instrument, MarketData, RunConfig, china_rules

SYMBOL = "688981.SH"


def load_market() -> MarketData:
    # 按实际交易日取数，7 月 18、19 日是周末。
    days = tuple(date(2020, 7, d) for d in (16, 17, 20, 21, 22))
    announcement = (
        "https://star.sse.com.cn/disclosure/listedinfo/bulletin/star/c/688981_20200715_1.pdf"
    )
    # 上市首五个交易日无涨跌幅限制。换用其他样本时，逐日填写交易状态和历史涨跌停价。
    facts = [
        SessionFacts(
            SYMBOL, day, upper_limit=None, lower_limit=None, status="trading", unrestricted=True
        )
        for day in days
    ]
    # 腾讯提供未复权日线，科创板交易规则按日期生效。样本若有分红送转，通过 actions 传入。
    return MarketData.from_doridata(
        facts,
        calendar=days,
        instruments=[Instrument(symbol=SYMBOL, kind="stock")],
        rules=china_rules({SYMBOL: "sse_star"}, start=days[0], end=days[-1]),
        policy=Policy(sources=("tencent",)),
        facts_source=announcement,
    )


def daily_reversal(ctx: Context) -> None:
    # 每天收盘后读取最近两个已完成的收盘价，首日保持空仓。
    close = ctx.history(SYMBOL, bars=2, field="close")
    if len(close) == 2:
        # 下跌时目标持有 200 股，收平或上涨时清仓。引擎最早在下一交易日开盘调仓。
        target = 200 if close[-1] < close[-2] else 0
        ctx.target_positions({SYMBOL: target})


def main() -> None:
    data = load_market()
    result = Backtest(data, config=RunConfig(initial_cash=100_000)).run(daily_reversal)
    print("行情与交易事实来源", data.source)
    print("成交日 股数（正买负卖） 成交价（元） 费用（元）")
    for fill in result.fills:
        print(fill.session, fill.quantity, fill.price, fill.fees)
    print("期末权益（元）", result.equity[-1])


if __name__ == "__main__":
    main()
