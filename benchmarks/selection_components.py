"""从日线数组重建行情跑一组，或复用振幅和均线跑 20 组。对照公开账本。"""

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
# 1.0.0 发布复测中的单组参考值，见 engineering/benchmarks/release-1.0.0/selection.json。
SINGLE_DIGEST = "ad8a4844ce55bd682644657c17efbc434be5221935b9fb8594931195b1e5ae48"


@dataclass(frozen=True)
class Panel:
    dates: tuple[date, ...]
    symbols: tuple[str, ...]
    open: NDArray[np.float64]
    high: NDArray[np.float64]
    low: NDArray[np.float64]
    close: NDArray[np.float64]
    volume: NDArray[np.int64]


def panel() -> Panel:
    """沿用七框架横评的生成顺序与两位小数行情。"""
    days = tuple(date(2016, 1, 4) + timedelta(days=i + 2 * (i // 5)) for i in range(2520))
    names = tuple(f"S{i:04d}" for i in range(100))
    rng = np.random.default_rng(931128)
    shape = len(days), len(names)
    shared = rng.normal(0, 0.006, (len(days), 1))
    shocks = rng.normal(0, 1, shape) * np.linspace(0.009, 0.028, len(names))
    close = (np.exp((shared + shocks).cumsum(0)) * rng.uniform(16, 40, len(names))).clip(4, 165)
    last = np.vstack((close[0], close[:-1]))
    opening = (last * (1 + rng.normal(0, 0.004, shape))).clip(3, 166)
    high = np.maximum(opening, close) * (1 + rng.uniform(0.002, 0.018, shape))
    low = np.minimum(opening, close) * (1 - rng.uniform(0.002, 0.018, shape))
    volume = rng.integers(10_000, 60_000, size=shape)
    return Panel(days, names, opening.round(2), high.round(2), low.round(2), close.round(2), volume)


def rows(p: Panel) -> Iterator[dict[str, object]]:
    for day, op, hi, lo, cl, vol in zip(
        p.dates, p.open, p.high, p.low, p.close, p.volume, strict=True
    ):
        for symbol, o, h, low, c, v in zip(p.symbols, op, hi, lo, cl, vol, strict=True):
            yield dict(
                session=day,
                symbol=symbol,
                status="trading",
                open=o,
                high=h,
                low=low,
                close=c,
                volume=int(v),
                upper_limit=None,
                lower_limit=None,
            )


def market(p: Panel, mode: str) -> db.MarketData:
    days, names = p.dates, p.symbols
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
    if mode == "arrays":
        return db.MarketData.from_arrays(
            calendar=days,
            instruments=[db.Instrument(symbol=s, kind="etf") for s in names],
            rules=db.RuleBook(periods),
            source="合成工作日与行情，种子 931128",
            open=p.open,
            high=p.high,
            low=p.low,
            close=p.close,
            volume=p.volume,
            status=db.TradingStatus.TRADING,
            upper_limit=None,
            lower_limit=None,
        )
    return db.MarketData.from_records(
        rows(p),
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


def create(p: Panel, mode: str) -> db.Backtest:
    return db.Backtest(
        market(p, mode),
        config=db.RunConfig(
            initial_cash=1_000_000,
            backend="numba",
            costs=db.Costs(commission=0, minimum_commission=0),
            execution=db.BarExecution(participation=1),
        ),
    )


def single(p: Panel, mode: str, expected: str) -> tuple[dict[str, float], str]:
    """从给定原始数组开始，每轮重建行情、规则和账户，提取逐笔及每日账户。"""
    days = {day: i for i, day in enumerate(p.dates)}
    names = {s: i for i, s in enumerate(p.symbols)}
    start = perf_counter()
    engine = create(p, mode)
    ready = perf_counter()
    # 与横评单组一致，20 日振幅前十名且在 50 日均线上方时持有 100 份。
    trend = sliding_window_view(p.close, 50, axis=0).mean(axis=-1)
    high = sliding_window_view(p.high, 20, axis=0).max(axis=-1)
    low = sliding_window_view(p.low, 20, axis=0).min(axis=-1)
    top = np.argsort(-(high / low)[30:], axis=1, stable=True)[:, :10]
    above_mean = p.close[49:] > trend + 1e-10
    qty = np.zeros(p.close.shape, dtype=np.int64)
    qty[np.arange(49, len(p.dates))[:, None], top] = 100 * np.take_along_axis(
        above_mean, top, axis=1
    )
    targets = db.PositionTargets(
        sessions=p.dates, quantities=dict(zip(p.symbols, qty.T, strict=True))
    )
    selected = perf_counter()
    result = engine.run(targets)
    account = collect(result, days, names)
    end = perf_counter()
    if len(account.fills) != 3404 or account.digest(targets) != expected:
        raise ValueError("单组的目标、成交或每日账户与归档不一致")
    return dict(
        prepare=ready - start,
        targets=selected - ready,
        run_and_extract=end - selected,
        total=end - start,
    ), engine.data.fingerprint


def reference_hashes(archive: Path) -> list[str]:
    with archive.open(encoding="utf-8") as source:
        reference = json.loads(next(source))
    hashes: list[str] = reference["hashes"]
    if reference["configs"] != [[a, b, 10] for a, b in PAIRS] or len(hashes) != 20:
        raise ValueError("参考账本的搜索范围发生变化")
    return hashes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    parser.add_argument("--input", choices=("arrays", "records"), default="records")
    parser.add_argument("--single", action="store_true", help="每轮从内存数组重建行情并只运行一组")
    args = parser.parse_args()
    if min(args.workers, args.repeats) < 1 or args.output.exists():
        parser.error("线程数和重复次数必须为正，输出路径必须未使用")
    hashes = [SINGLE_DIGEST] if args.single else reference_hashes(args.archive)
    start = perf_counter()
    raw = panel()
    if args.single:
        if args.workers != 1:
            parser.error("单组复测仅运行一个账户")
        prep = perf_counter() - start
        first, digest = single(raw, args.input, hashes[0])
        times = []
        for _ in range(args.repeats):
            elapsed, current = single(raw, args.input, hashes[0])
            if current != digest:
                raise ValueError("各轮行情摘要不一致")
            times.append(elapsed)
    else:
        engine = create(raw, args.input)
        prep = perf_counter() - start
        first = sweep(engine, args.workers, hashes)
        times = [sweep(engine, args.workers, hashes) for _ in range(args.repeats)]
        digest = engine.data.fingerprint
    report = dict(
        input=args.input,
        rebuild_each_round=args.single,
        market_sha256=digest,
        python=platform.python_version(),
        doribt=db.__version__,
        numpy=np.__version__,
        numba=version("numba"),
        workers=args.workers,
        prepare_s=prep,
        first_s=first,
        rounds_s=times,
        median_s=median(r["total"] for r in times),
        checked_per_round=len(hashes),
        hashes=hashes,
    )
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with args.output.open("x", encoding="utf-8") as f:
        print(json.dumps(report, indent=2), file=f)
    print(f"{args.repeats} 轮，各 {len(hashes)} 个账户核对通过，中位数 {report['median_s']:.4f} 秒")


if __name__ == "__main__":
    main()
