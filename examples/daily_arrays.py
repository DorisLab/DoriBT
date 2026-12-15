"""把已有的交易日 × 证券矩阵直接交给日线回测。无需联网。"""

import argparse

import numpy as np

from doribt import (
    Backtest,
    Instrument,
    MarketData,
    PositionTargets,
    RunConfig,
    TradingStatus,
    china_rules,
)


def sample() -> MarketData:
    days = ["2025-01-02", "2025-01-03", "2025-01-06"]
    symbols = ["A", "B"]
    # 两列的顺序固定为 A、B。第二天 B 停牌，仍提供估值价。
    close = np.array([[1.00, 2.00], [1.02, 2.00], [1.05, 2.01]])
    status = np.full(close.shape, TradingStatus.TRADING, dtype=np.int8)
    status[1, 1] = TradingStatus.SUSPENDED
    return MarketData.from_arrays(
        calendar=days,
        instruments=[Instrument(symbol=s, kind="etf") for s in symbols],
        rules=china_rules({s: "szse_equity_etf" for s in symbols}, start=days[0], end=days[-1]),
        source="三日两只 ETF，人工行情与涨跌停价",
        open=np.array([[1.00, 2.00], [1.01, 2.00], [1.03, 2.00]]),
        high=close,
        low=np.array([[0.99, 1.98], [1.00, 2.00], [1.02, 1.99]]),
        close=close,
        volume=np.array([[50000, 90000], [60000, 0], [70000, 80000]]),
        status=status,
        upper_limit=np.array([[1.10, 2.20], [1.10, 2.20], [1.122, 2.20]]),
        lower_limit=np.array([[0.90, 1.80], [0.90, 1.80], [0.918, 1.80]]),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("python", "numba"), default="python")
    args = parser.parse_args()
    data = sample()
    targets = PositionTargets(
        sessions=data.sessions, quantities={"A": [100, 100, 100], "B": [0, 100, 100]}
    )
    result = Backtest(data, config=RunConfig(backend=args.backend)).run(targets)
    assert result.data_fingerprint == data.fingerprint
    np.testing.assert_array_equal(result.holdings, [[0, 0], [100, 0], [100, 100]])
    print("证券顺序", data.symbols, "逐日持仓", result.holdings.tolist())
    print("行情摘要", data.fingerprint)


if __name__ == "__main__":
    main()
