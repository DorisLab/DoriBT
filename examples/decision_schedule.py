"""比较两种低频决策写法，并保留未决策日的真实持仓、成交与估值。"""

import argparse

import numpy as np
from strategies import synthetic_market

from doribt import Backtest, Context, RunConfig


def rotate(ctx: Context, *, lookback: int) -> None:
    prices = ctx.history_matrix(bars=lookback)
    if len(prices) < lookback:
        return
    winner = ctx.symbols[int(np.argmax(prices[-1] / prices[0]))]
    # 真实份额取决于之前的整手取整、费用和成交情况。
    held = ctx.account.positions[winner].quantity
    ctx.record(already_held=held)
    if not held:
        ctx.target_weights({winner: 0.90})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("python", "numba"), default="python")
    args = parser.parse_args()
    data = synthetic_market()
    engine = Backtest(data, config=RunConfig(backend=args.backend))
    decisions = data.timeline[9::5]
    result = engine.run(rotate, decision_on=decisions, parameters={"lookback": 10})

    def guarded(ctx: Context) -> None:
        if ctx.now in decisions:
            rotate(ctx, lookback=10)

    reference = engine.run(guarded)
    np.testing.assert_array_equal(result.equity_units, reference.equity_units)
    assert result.orders == reference.orders
    assert result.intents == reference.intents
    assert result.fills == reference.fills
    print("决策次数", len(decisions), "估值次数", len(result.sessions), "成交", len(result.fills))


if __name__ == "__main__":
    main()
