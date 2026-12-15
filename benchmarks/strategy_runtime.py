"""公开人工面板，从构造目标到完整账本，比较复用、批次、部件与低频回调。"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter

import numpy as np
from inactive_panel import PeakMemory, digest, panel
from numpy.typing import NDArray

import doribt as db

type Cases = dict[str, db.PositionTargets | db.WeightTargets]


@dataclass(frozen=True)
class Sample:
    engine: db.Backtest
    periods: tuple[int, ...]
    workers: int


def phase(shape: tuple[int, int], period: int) -> NDArray[np.bool_]:
    day, column = np.arange(shape[0])[:, None], np.arange(shape[1])
    active: NDArray[np.bool_] = (day // period + column) % 3 == 0
    return active


def mask(inputs: db.StrategyInputs, *, period: int) -> NDArray[np.bool_]:
    return phase((len(inputs.timeline), len(inputs.symbols)), period)


def shares(selected: NDArray[np.bool_], *, lot: int) -> NDArray[np.int64]:
    return selected.astype(np.int64) * lot


def cases(sample: Sample, name: str) -> Cases:
    data = sample.engine.data
    names, days = data.symbols, data.timeline
    if name == "components":
        inputs = db.StrategyInputs(sample.engine)
        return {
            str(p): inputs.signal(mask, period=p).positions(shares, lot=200) for p in sample.periods
        }
    out: Cases = {}
    for p in sample.periods if name != "weight" else sample.periods[:1]:
        selected = phase((len(days), len(names)), p)
        if name == "weight":
            w = selected * ((1_000_000 // len(names)) / 1_000_000)
            out[str(p)] = db.WeightTargets(
                sessions=days, weights={s: w[:, i] for i, s in enumerate(names)}
            )
        else:
            q = shares(selected, lot=200)
            out[str(p)] = db.PositionTargets(
                sessions=days, quantities={s: q[:, i] for i, s in enumerate(names)}
            )
    return out


def rotate(ctx: db.Context, *, period: int) -> None:
    if ctx.bar_index % period:
        return
    # 窗口、取整与读取实际持仓都发生在决策时点。交易日继续逐日估值。
    prices = ctx.history_matrix(bars=period)
    winner = ctx.symbols[int(np.argmax(prices[-1] - prices[0]))]
    held = ctx.account.positions[winner].quantity
    ctx.target_positions({winner: 100 if held == 0 else 0})


def legacy(ctx: db.Context, *, period: int) -> None:
    if ctx.bar_index % period:
        return
    prices = np.column_stack([ctx.history(symbol, bars=period) for symbol in ctx.symbols])
    winner = ctx.symbols[int(np.argmax(prices[-1] - prices[0]))]
    held = ctx.account.positions[winner].quantity
    ctx.target_positions({winner: 100 if held == 0 else 0})


def execute(sample: Sample, name: str, targets: Cases) -> dict[str, db.BacktestResult]:
    engine = sample.engine
    if name in ("callback", "matrix", "scheduled"):
        period = sample.periods[0]
        params = {"period": period}
        if name == "callback":
            return {"rotation": engine.run(legacy, parameters=params)}
        dates = engine.data.timeline[::period] if name == "scheduled" else None
        return {"rotation": engine.run(rotate, parameters=params, decision_on=dates)}
    if name in ("batch", "components", "parallel"):
        return engine.run_many(targets, workers=sample.workers if name == "parallel" else 1)
    return {key: engine.run(target) for key, target in targets.items()}


def evaluate(sample: Sample, name: str, expected: dict[str, str]) -> dict[str, object]:
    dynamic = name in ("callback", "matrix", "scheduled")
    family = "callback" if dynamic else "weight" if name == "weight" else "shares"
    start = perf_counter()
    targets = {} if dynamic else cases(sample, name)
    ready = perf_counter()
    results = execute(sample, name, targets)
    end = perf_counter()
    checks = hashlib.sha256()
    fills = 0
    for key, account in results.items():
        fills += len(account.fills)
        checks.update(key.encode() + b"\x00" + digest(account).encode())
        plan = account.run_info.to_dict()["execution_plan"]["plan"]
        if plan != ("bar_callbacks" if dynamic else "compiled_targets"):
            raise ValueError(f"意外的执行计划 {name} {plan}")
    if expected.setdefault(family, checks.hexdigest()) != checks.hexdigest():
        raise ValueError(f"账户账本不一致 {name}")
    return {
        "pack": ready - start,
        "run": end - ready,
        "total": end - start,
        "accounts": len(results),
        "fills": fills,
    }


def measure(args: argparse.Namespace) -> dict[str, object]:
    data, _, preparation, _ = panel(args.days, args.symbols, 0.0)
    engine = db.Backtest(data, config=db.RunConfig(backend="numba", initial_cash=1_000_000))
    sample = Sample(engine, tuple(range(12, 12 + args.accounts)), args.workers)
    methods = ["sequential", "weight", "callback"]
    if hasattr(engine, "run_many"):
        methods += ["batch", "components", "scheduled", "matrix"]
        if args.workers > 1:
            methods.append("parallel")
    expected: dict[str, str] = {}
    trials: dict[str, list[dict[str, object]]] = {k: [] for k in methods}
    for i in range(args.repeats + 1):
        offset = i % len(methods)
        for name in methods[offset:] + methods[:offset]:
            trials[name].append(evaluate(sample, name, expected))
    summary = {
        key: {
            metric: median(float(str(row[metric])) for row in items[1:])
            for metric in ("pack", "run", "total")
        }
        for key, items in trials.items()
    }
    return {
        "environment": {
            "python": platform.python_version(),
            "doribt": db.__version__,
            "numpy": np.__version__,
            "numba": version("numba"),
        },
        "input": dict(
            days=args.days,
            symbols=args.symbols,
            periods=sample.periods,
            fingerprint=data.fingerprint,
            workers=sample.workers,
        ),
        "prepare_s": preparation,
        "warm_median_s": summary,
        "ledger_sha256": expected,
        "including_first_pass_s": trials,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--days", type=int, default=252)
    parser.add_argument("--symbols", type=int, default=30)
    parser.add_argument("--accounts", type=int, default=12)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if args.days < 2 or min(args.repeats, args.accounts, args.workers, args.symbols) < 1:
        parser.error("至少两日，证券数、账户数、轮数、并发数都应为正")
    if args.output.exists():
        parser.error("请选择新的输出路径")
    memory = PeakMemory()
    memory.thread.start()
    try:
        report = measure(args)
    finally:
        memory.stop.set()
        memory.thread.join()
    report["process_tree_peak_rss_bytes"] = memory.bytes
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(report["warm_median_s"], indent=2))


if __name__ == "__main__":
    main()
