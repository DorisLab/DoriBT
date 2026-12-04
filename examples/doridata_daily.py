"""安装 doribt[doridata] 后，用腾讯免费日线回测中芯国际上市后的前三个交易日。"""

from datetime import date

from doridata import Policy, SessionFacts

from doribt import Backtest, Instrument, MarketData, PositionTargets, china_rules


def main() -> None:
    symbol = "688981.SH"
    sessions = (date(2020, 7, 16), date(2020, 7, 17), date(2020, 7, 20))
    # 上市公告书确认首五个交易日无涨跌幅限制。此处的状态和限制只适用于样本三天。
    announcement = (
        "https://star.sse.com.cn/disclosure/listedinfo/bulletin/star/c/688981_20200715_1.pdf"
    )
    facts = [
        SessionFacts(symbol, session, None, None, status="trading", unrestricted=True)
        for session in sessions
    ]
    data = MarketData.from_doridata(
        facts,
        calendar=sessions,
        instruments=[Instrument(symbol=symbol, kind="stock")],
        rules=china_rules({symbol: "sse_star"}, start=sessions[0], end=sessions[-1]),
        policy=Policy(sources=("tencent",)),
        facts_source=announcement,
    )
    targets = PositionTargets(sessions=data.sessions, quantities={symbol: [200, 200, 200]})
    result = Backtest(data, initial_cash=100_000).run(targets)
    print("行情与交易事实来源", data.source)
    print("交易日", data.sessions)
    print("收盘价（元）", data.prices("close")[:, 0].tolist())
    print("模拟成交笔数", len(result.fills), "期末权益（元）", result.equity[-1])


if __name__ == "__main__":
    main()
