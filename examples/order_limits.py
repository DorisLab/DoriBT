"""离线比较固定委托与持续目标。价格、成交量和风险警示公告均为人工样本。"""

import argparse
from datetime import date
from typing import Literal

import doribt as db

DAYS = tuple(date(2026, 11, n) for n in (2, 3, 4, 5))
SYMBOLS = ("A", "B", "C")


def demo(backend: Literal["python", "numba"]) -> None:
    rules = db.china_rules(
        dict.fromkeys(SYMBOLS, "sse_main"),
        start=DAYS[0],
        end=DAYS[-1],
        risk_warnings=[db.RiskWarningPeriod("A", DAYS[1], DAYS[2], "示例公告")],
    )
    data = db.MarketData.from_records(
        [
            dict(
                session=d,
                symbol=s,
                status="trading",
                open=10,
                high=10,
                low=10,
                close=10,
                volume=20000000,
                upper_limit=11,
                lower_limit=9,
            )
            for d in DAYS
            for s in SYMBOLS
        ],
        calendar=DAYS,
        instruments=[db.Instrument(symbol=s, kind="stock") for s in SYMBOLS],
        rules=rules,
        source="人工数据",
    )
    engine = db.Backtest(data, config=db.RunConfig(backend=backend, initial_cash=10000000))

    def submit(ctx: db.Context) -> None:
        if ctx.bar_index == 0:
            ctx.order("A", 300000)
            ctx.order("A", 300000)
            ctx.order("B", 100)

    direct = engine.run(submit)
    assert [o.filled for o in direct.orders] == [300000, 0, 100]
    assert direct.orders[1].reason == db.Reason.DAILY_BUY_LIMIT
    print("两笔买单合计超过 50 万股，第二笔被拒绝", direct.orders[1].events)
    target = db.PositionTargets(sessions=DAYS, quantities={"A": [600000] * 4})
    result = engine.run(target)
    daily = [(str(f.session), f.quantity) for f in result.fills]
    assert daily == [("2026-11-03", 500000), ("2026-11-04", 100000)]
    assert result.intents[0].closed == DAYS[2]
    print("同一持仓目标的分日成交", daily)
    print("实际执行方式", result.run_info.to_dict()["execution_plan"]["plan"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", default="python", choices=("python", "numba"))
    demo(parser.parse_args().backend)
