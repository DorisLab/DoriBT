"""同一组人工行情和择时，比较固定份额与两种风险上限。"""

import argparse

import numpy as np
from numpy.typing import NDArray
from strategies import synthetic_market

from doribt import (
    Backtest,
    PositionTargets,
    RunConfig,
    StrategyInputs,
    TradingStatus,
    WeightTargets,
    weight_quantity,
)


def liquid(x: StrategyInputs, *, minimum: int) -> NDArray[np.bool_]:
    result: NDArray[np.bool_] = (x.status == TradingStatus.TRADING) & (x.volume >= minimum)
    return result


def rising(x: StrategyInputs, *, lookback: int) -> NDArray[np.bool_]:
    if lookback <= 0:
        raise ValueError("lookback must be positive")
    price = x.prices()
    result = np.zeros(price.shape, dtype=bool)
    # 当天只和此前的收盘价比较，窗口不足时保持空仓。
    result[lookback:] = price[lookback:] > price[:-lookback]
    return result


def budget(mask: NDArray[np.bool_], *, fraction: float) -> NDArray[np.float64]:
    return mask.astype(np.float64) * fraction


def cap(weights: NDArray[np.float64], *, limit: float) -> NDArray[np.float64]:
    return np.minimum(weights, limit)


def lots(mask: NDArray[np.bool_], *, shares: int) -> NDArray[np.int64]:
    return mask.astype(np.int64) * shares


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("python", "numba"), default="python")
    args = parser.parse_args()
    market = synthetic_market()
    engine = Backtest(market, config=RunConfig(backend=args.backend))
    x = StrategyInputs(engine)
    universe = x.select(liquid, minimum=10_000)
    buy = universe & x.signal(rising, lookback=5)
    base = buy.allocate(budget, fraction=0.45)
    low = base.risk(cap, limit=0.25)
    cases: dict[str, PositionTargets | WeightTargets] = {
        "固定份额": buy.positions(lots, shares=100),
        "每只最多45%": base.weights(),
        "每只最多25%": low.weights(),
    }
    for name, result in engine.iter_many(cases):
        info = result.run_info.to_dict()
        steps = info["strategy"]["composition"]["steps"]
        assert all(len(step["output_sha256"]) == 64 for step in steps)
        print(name, info["execution_plan"]["plan"], len(result.fills), result.equity[-1])
    print("第六个收盘", x.timeline[5], x.symbols, buy.values[5], low.values[5])
    # 人工示例，10 万元、目标 25%、价格 10 元、初始持有 0 份。
    shares = weight_quantity(
        equity_units=100_000 * 10_000,
        weight_ppm=250_000,
        price_units=10 * 10_000,
        current=0,
        rule=market.rules.at("ALPHA", x.timeline[0]).rule,
    )
    assert shares == 2500


if __name__ == "__main__":
    main()
