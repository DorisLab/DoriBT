"""同一组合下比较保留全账本和按批搜索。各方案独立进程，父进程每 10 ms 采样 RSS。"""

import argparse
import gc
import hashlib
import json
import platform
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import version
from itertools import product
from pathlib import Path
from statistics import median
from time import perf_counter, sleep
from typing import Any

import numpy as np
import psutil
from selection_components import Panel, create, panel

import doribt as db

LOOKBACK = (5, 10, 20, 40, 60)
TOPK = (5, 10, 15, 20)
PAIRS = tuple(product(LOOKBACK, TOPK))
METRICS = ("total_return", "annual_return", "sharpe", "max_drawdown", "total_fees", "fill_count")
type Report = dict[str, Any]


def momentum(x: db.StrategyInputs, lookback: int, topk: int) -> db.WeightTargets:
    return x.close.returns(lookback).topk(topk).equal_weight(0.9)


def engine_for(days: int) -> db.Backtest:
    data = panel()
    inputs = Panel(
        data.dates[:days],
        data.symbols,
        data.open[:days],
        data.high[:days],
        data.low[:days],
        data.close[:days],
        data.volume[:days],
    )
    return create(inputs, "arrays")


def trial(engine: db.Backtest, batch_size: int) -> list[Report]:
    if batch_size == 0:
        x = db.StrategyInputs(engine)
        targets = {str(i): momentum(x, a, b) for i, (a, b) in enumerate(PAIRS)}
        books = engine.run_many(targets)
        rows = [book.summary(metrics=METRICS) for book in books.values()]
    else:
        study = engine.search(
            momentum,
            params={"lookback": LOOKBACK, "topk": TOPK},
            metrics=METRICS,
            batch_size=batch_size,
        )
        rows = [t.account for t in study.trials if t.account is not None]
    if len(rows) != len(PAIRS):
        raise ValueError("存在失败的试验")
    return [
        dict(r.stats) | {"orders": dict(r.order_reasons), "intents": dict(r.intent_reasons)}
        for r in rows
    ]


def signal(x: db.StrategyInputs) -> db.Factor:
    close = x.close
    return close.returns(20).rank() - close.returns().rolling_std(20).rank()


def timed(engine: db.Backtest, mode: str) -> Report:
    gc.collect()
    start = perf_counter()
    if mode == "math":
        x = db.StrategyInputs(engine)
        score = signal(x)
        elapsed = perf_counter() - start
        report = score.evaluate(horizons=[1, 5, 10, 20], groups=5)
        evaluation = perf_counter() - start - elapsed
        return {"seconds": elapsed, "evaluation_seconds": evaluation, "decay": report.decay()}
    results = trial(engine, int(mode))
    elapsed = perf_counter() - start
    return {
        "seconds": elapsed,
        "summary_sha256": hashlib.sha256(
            json.dumps(results, sort_keys=True, allow_nan=False).encode()
        ).hexdigest(),
        "fills": sum(s["fill_count"] for s in results),
    }


def worker(args: argparse.Namespace) -> None:
    if args.cpu is not None:
        psutil.Process().cpu_affinity([args.cpu])
    engine = engine_for(args.days)
    # 只预热共享行情、定量、编译路径和单账户摘要，不提前生成计时区间的整批目标。
    x = db.StrategyInputs(engine)
    signal(x).evaluate(horizons=[1], groups=5)
    engine.run(momentum(x, 20, 10)).summary(metrics=METRICS)
    gc.collect()
    print(
        json.dumps(
            {
                "market": engine.data.fingerprint,
                "rss": psutil.Process().memory_info().rss,
                "pid": psutil.Process().pid,
            }
        ),
        flush=True,
    )
    if not sys.stdin.readline():
        raise RuntimeError("需要由父进程启动")
    rows = [timed(engine, args.worker) for _ in range(args.repeat)]
    print(json.dumps(rows, allow_nan=False), flush=True)


def measure(args: argparse.Namespace, mode: str) -> Report:
    command = [
        sys.executable,
        "-X",
        "utf8",
        str(Path(__file__).resolve()),
        "--days",
        str(args.days),
        "--worker",
        mode,
        "--repeat",
        str(args.repeat),
    ]
    if args.cpu is not None:
        command.extend(["--cpu", str(args.cpu)])
    with subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as proc:
        assert proc.stdout and proc.stdin
        base: Report = json.loads(proc.stdout.readline())
        # Windows 虚拟环境可能多一层启动器。由真正执行回测的解释器告知 PID。
        child = psutil.Process(base.pop("pid"))
        samples_rss = 0
        peak = base["rss"]
        print("start", file=proc.stdin, flush=True)
        with ThreadPoolExecutor(max_workers=1) as reader:
            output = reader.submit(proc.stdout.readline)
            while not output.done():
                try:
                    peak = max(peak, child.memory_info().rss)
                    samples_rss += 1
                except psutil.NoSuchProcess:
                    break
                sleep(0.01)
            if proc.wait() != 0:
                raise ValueError("研究基准进程异常退出")
            samples = json.loads(output.result())
    print(mode, median(r["seconds"] for r in samples), peak, flush=True)
    if samples_rss == 0:
        raise ValueError("未采集到工作进程内存")
    return base | {"peak_rss": peak, "samples_rss": samples_rss, "samples": samples}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=504)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cpu", type=int)
    args = parser.parse_args()
    if args.worker is not None:
        worker(args)
        return
    if not args.output or args.output.exists() or not 64 <= args.days <= 2520 or args.repeat < 1:
        parser.error("指定新输出文件、64 到 2520 个交易日和正整数重复次数")
    runs = {mode: measure(args, mode) for mode in ("math", "0", "1", "4")}
    if len({v["market"] for v in runs.values()}) != 1:
        raise ValueError("输入的行情指纹不一致")
    checks = {
        r["summary_sha256"] for mode, v in runs.items() if mode != "math" for r in v["samples"]
    }
    if len(checks) != 1:
        raise ValueError("账本摘要不一致")
    report = dict(
        python=platform.python_version(),
        numpy=np.__version__,
        numba=version("numba"),
        version=db.__version__,
        days=args.days,
        symbols=100,
        parameters=PAIRS,
        cpu=args.cpu,
        runs=runs,
    )
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
