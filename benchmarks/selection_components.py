"""复用振幅选股和均线择时，逐组与公开的 20 组参考账本对账。"""

import argparse
import hashlib
import json
import platform
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from importlib.metadata import version
from itertools import product
from pathlib import Path
from statistics import median
from time import perf_counter

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from numpy.typing import NDArray

import doribt as db

AMPLITUDES = (12, 16, 20, 24, 28)
TRENDS = (35, 45, 55, 65)
PAIRS = tuple(product(AMPLITUDES, TRENDS))
ARCHIVE = (
    Path(__file__).resolve().parents[1] / "engineering/benchmarks/selection-sweep-20261204.jsonl"
)


def rows(days: tuple[date, ...], names: tuple[str, ...]) -> Iterator[dict[str, object]]:
    """沿用七框架横评的生成顺序与两位小数行情。"""
    rng = np.random.default_rng(931128)
    shape = len(days), len(names)
    shared = rng.normal(0, 0.006, (len(days), 1))
    shocks = rng.normal(0, 1, shape) * np.linspace(0.009, 0.028, len(names))
    close = (np.exp((shared + shocks).cumsum(0)) * rng.uniform(16, 40, len(names))).clip(4, 165)
    last = np.vstack((close[0], close[:-1]))
    opening = (last * (1 + rng.normal(0, 0.004, shape))).clip(3, 166)
    high = np.maximum(opening, close) * (1 + rng.uniform(0.002, 0.018, shape))
    low = np.minimum(opening, close) * (1 - rng.uniform(0.002, 0.018, shape))
    prices = np.stack([opening, high, low, close], axis=-1).round(2)
    volume = rng.integers(10_000, 60_000, size=shape)
    for i, day in enumerate(days):
        for j, symbol in enumerate(names):
            o, h, low_price, c = prices[i, j]
            yield dict(
                session=day,
                symbol=symbol,
                status="trading",
                open=o,
                high=h,
                low=low_price,
                close=c,
                volume=int(volume[i, j]),
                upper_limit=None,
                lower_limit=None,
            )


def market() -> db.MarketData:
    days = tuple(date(2016, 1, 4) + timedelta(days=i + 2 * (i // 5)) for i in range(2520))
    names = tuple(f"S{i:04d}" for i in range(100))
    rule = db.TradingRule(
        price_tick=".01",
        buy_minimum=100,
        buy_step=100,
        sell_step=100,
        settlement_days=0,
        stamp_duty_sell=0,
        transfer_fee=0,
        instrument_kind="etf",
    )
    periods = tuple(
        db.RulePeriod(
            symbol=s, start=days[0], end=days[-1], rule=rule, source="人工规则", version="1"
        )
        for s in names
    )
    return db.MarketData.from_records(
        rows(days, names),
        calendar=days,
        instruments=[db.Instrument(symbol=s, kind="etf") for s in names],
        rules=db.RuleBook(periods),
        source="合成工作日与行情，种子 931128",
    )


def leaders(x: db.StrategyInputs, *, window: int) -> NDArray[np.bool_]:
    high = sliding_window_view(x.prices("high"), window, axis=0).max(axis=-1)
    low = sliding_window_view(x.prices("low"), window, axis=0).min(axis=-1)
    top = np.argsort(-(high / low), axis=1, stable=True)[:, :10]
    mask = np.zeros(x.status.shape, dtype=np.bool_)
    mask[np.arange(window - 1, len(x.timeline))[:, None], top] = True
    return mask


def above(x: db.StrategyInputs, *, window: int) -> NDArray[np.bool_]:
    prices = x.prices()
    mean = sliding_window_view(prices, window, axis=0).mean(axis=-1)
    mask = np.zeros(prices.shape, dtype=np.bool_)
    mask[window - 1 :] = prices[window - 1 :] > mean + 1e-10
    return mask


def shares(mask: NDArray[np.bool_]) -> NDArray[np.int64]:
    return mask.astype(np.int64) * 100


@dataclass(frozen=True)
class Account:
    fills: NDArray[np.int64]
    cash: NDArray[np.float64]
    holdings: NDArray[np.int64]
    equity: NDArray[np.float64]

    def digest(self, target: db.PositionTargets) -> str:
        # 按归档口径，现金、成交价和权益核到分；目标股数、持仓和成交数量核到股。
        quantities = np.column_stack(list(target.quantities.values()))
        h = hashlib.sha256()
        for array in (
            quantities,
            self.fills,
            np.rint(100 * self.cash),
            self.holdings,
            np.rint(100 * self.equity),
        ):
            h.update(np.asarray(array, dtype="<i8").tobytes())
        return h.hexdigest()


def collect(result: db.BacktestResult, days: dict[date, int], names: dict[str, int]) -> Account:
    trades = np.array(
        [
            (days[f.session], names[f.symbol], f.quantity, f.price_units // 100)
            for f in result.fills
        ],
        dtype=np.int64,
    ).reshape(-1, 4)
    trades = trades[np.lexsort((trades[:, 1], trades[:, 0]))]
    return Account(trades, result.cash, result.holdings, result.equity)


def sweep(engine: db.Backtest, workers: int, reference: list[str]) -> dict[str, float]:
    days = {day: i for i, day in enumerate(engine.data.timeline)}
    names = {s: i for i, s in enumerate(engine.data.symbols)}
    start = perf_counter()
    x = db.StrategyInputs(engine)
    stocks = {n: x.select(leaders, window=n) for n in AMPLITUDES}
    signals = {n: x.signal(above, window=n) for n in TRENDS}
    chosen = perf_counter()
    cases = {f"{a}-{b}": (stocks[a] & signals[b]).positions(shares) for a, b in PAIRS}
    ready = perf_counter()
    output = {
        label: collect(result, days, names)
        for label, result in engine.iter_many(cases, workers=workers)
    }
    end = perf_counter()
    if list(output) != list(cases) or [v.digest(cases[k]) for k, v in output.items()] != reference:
        raise ValueError("参数顺序、目标或逐笔和每日账户与归档不一致")
    return {
        "signal": chosen - start,
        "targets": ready - chosen,
        "run_and_extract": end - ready,
        "total": end - start,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    args = parser.parse_args()
    if min(args.workers, args.repeats) < 1 or args.output.exists():
        parser.error("线程数和重复次数必须为正，输出路径必须未使用")
    with args.archive.open(encoding="utf-8") as source:
        reference = json.loads(next(source))
    if reference["configs"] != [[a, b, 10] for a, b in PAIRS] or len(reference["hashes"]) != 20:
        raise ValueError("参考账本的搜索范围发生变化")
    start = perf_counter()
    engine = db.Backtest(
        market(),
        config=db.RunConfig(
            initial_cash=1_000_000,
            backend="numba",
            costs=db.Costs(commission=0, minimum_commission=0),
            execution=db.BarExecution(participation=1),
        ),
    )
    prep = perf_counter() - start
    first = sweep(engine, args.workers, reference["hashes"])
    times = [sweep(engine, args.workers, reference["hashes"]) for _ in range(args.repeats)]
    report = dict(
        python=platform.python_version(),
        doribt=db.__version__,
        numpy=np.__version__,
        numba=version("numba"),
        workers=args.workers,
        prepare_s=prep,
        first_s=first,
        rounds_s=times,
        median_s=median(r["total"] for r in times),
        checked_per_round=len(PAIRS),
        hashes=reference["hashes"],
    )
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with args.output.open("x", encoding="utf-8") as f:
        print(json.dumps(report, indent=2), file=f)
    print(f"{args.repeats} 轮，各 {len(PAIRS)} 个账户核对通过，中位数 {report['median_s']:.4f} 秒")


if __name__ == "__main__":
    main()
