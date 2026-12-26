"""从收盘价、动量和波动率到分组对账。只需 NumPy 和 DoriBT，可离线运行。"""

import argparse
from datetime import date, timedelta

import numpy as np

from doribt import (
    Backtest,
    Instrument,
    MarketData,
    RuleBook,
    RulePeriod,
    RunConfig,
    StrategyInputs,
    TradingRule,
    WeightTargets,
)


def sample() -> MarketData:
    """用 120 个虚构交易日和 20 只股票演示。日期与价格均不代表真实市场。"""
    days = [date(2025, 1, 6) + timedelta(i + 2 * (i // 5)) for i in range(120)]
    symbols = [f"S{i:02d}" for i in range(20)]
    t = np.arange(len(days))[:, None]
    j = np.arange(len(symbols))
    close = (1200 + 32 * j + (j % 3 - 1) * t + 3 * ((t + j * 7) % (15 + j))) / 100
    opens = np.vstack((close[:1], close[:-1]))
    rule = TradingRule(
        price_tick=".01",
        buy_minimum=100,
        buy_step=100,
        sell_step=100,
        settlement_days=1,
        stamp_duty_sell=".0005",
        transfer_fee=0,
    )
    rules = RuleBook(
        tuple(
            RulePeriod(
                symbol=s, start=days[0], end=days[-1], rule=rule, source="人工规则", version="1"
            )
            for s in symbols
        )
    )
    return MarketData.from_arrays(
        calendar=days,
        instruments=[Instrument(symbol=s, kind="stock") for s in symbols],
        rules=rules,
        source="合成面板，仅用于教学",
        open=opens,
        close=close,
        high=np.maximum(opens, close),
        low=np.minimum(opens, close),
        volume=np.full(close.shape, 100_000, dtype=np.int64),
        status="trading",
        upper_limit=None,
        lower_limit=None,
    )


def momentum(x: StrategyInputs, *, lookback: int, topk: int) -> WeightTargets:
    """把已知的收盘动量转换为组合目标。"""
    return x.close.returns(lookback).topk(topk).equal_weight(0.9)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("python", "numba"), default="python")
    args = parser.parse_args()
    engine = Backtest(sample(), config=RunConfig(backend=args.backend))
    x = StrategyInputs(engine)
    close = x.close
    trend = close.returns(20)
    volatility = close.returns(1).rolling_std(20)
    score = trend.rank() - volatility.rank()
    targets = score.topk(10).equal_weight(0.9)
    result = engine.run(targets)
    assert result.fills and result.fills[0].session == engine.data.sessions[21]
    print("动量减波动的组合", dict(result.summary(metrics=["total_return", "total_fees"]).stats))

    analysis = trend.evaluate(horizons=[1, 5, 10, 20], groups=5)
    print("第 21 日分值覆盖", analysis.coverage()[20])
    for row in analysis.decay():
        print(row["horizon"], "日 Rank IC", row["rank_ic"], "高低组差", row["spread"])
    # 描述统计可以使用重叠窗口。组合净收益改用互不重叠的 5 日窗口。
    accounts = analysis.compare(engine, horizon=5, budget=0.9)
    for pair in accounts:
        print(
            "组",
            pair.group,
            "理论收益",
            pair.theoretical_return,
            "账户收益",
            pair.net_return,
            "费用",
            pair.account.stats["total_fees"],
        )
    high = analysis.backtest(engine, group=5, horizon=5, budget=0.9)
    assert high.run_info.fingerprint == accounts[-1].account.run_fingerprint
    print("高分组前两笔成交", [(f.session, f.symbol, f.quantity) for f in high.fills[:2]])


if __name__ == "__main__":
    main()
