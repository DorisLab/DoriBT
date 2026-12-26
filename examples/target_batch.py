"""只准备一份人工行情，对照买入后持有与每月首个样本日收盘再平衡。"""

import argparse
from dataclasses import replace

from strategies import synthetic_market

from doribt import Backtest, RunConfig, WeightTargets


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("python", "numba"), default="python")
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    data = synthetic_market()
    days = data.sessions
    first = [day for i, day in enumerate(days) if i and day.month != days[i - 1].month]
    hold = WeightTargets(sessions=days, weights={s: [0.45] * len(days) for s in data.symbols})
    cases = {"持有": hold, "每月再平衡": replace(hold, rebalance_on=first)}
    config = RunConfig(initial_cash=100_000, backend=args.backend)
    engine = Backtest(data, config=config)
    larger = engine.with_config(replace(config, initial_cash=200_000))
    # 仅比较各组指标时无需保留全部账户账本。
    for row in engine.summarize_many(cases, workers=args.workers):
        print(row.name, row.stats["total_return"], row.stats["total_fees"], row.order_reasons)
    for account in (engine, larger):
        for name, result in account.iter_many(cases, workers=args.workers):
            plan = result.run_info.to_dict()["execution_plan"]
            assert result.initial_cash == account.initial_cash
            print(name, plan["plan"], result.initial_cash, len(result.fills), result.equity[-1])


if __name__ == "__main__":
    main()
