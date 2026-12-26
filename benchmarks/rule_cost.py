"""用两套已安装 wheel 在独立进程交替测量普通与特殊规则，核对账户和逐笔记录。"""

import argparse
import gc
import hashlib
import json
import platform
import subprocess
import sys
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import replace
from datetime import date
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter, process_time
from typing import Any, Literal

import numpy as np
import psutil

import doribt as db

type Cases = dict[str, db.WeightTargets | db.PositionTargets]
type Run = Callable[[], dict[str, db.BacktestResult]]
type Report = dict[str, Any]
N, M = 252, 100
DAYS: tuple[date, ...] = tuple(np.busday_offset([date(2025, 10, 1)], np.arange(N)).tolist())
SYMBOLS = [f"S{i:03d}" for i in range(M)]


def rules(symbols: list[str], limited: int | None = None, *, binding: bool = False) -> db.RuleBook:
    warnings = []
    if limited is not None:
        start, end = (DAYS[210], DAYS[-1]) if binding else (DAYS[230], DAYS[230])
        warnings = [db.RiskWarningPeriod(symbols[limited], start, end, "合成公告")]
    return db.china_rules(
        dict.fromkeys(symbols, "sse_main"), start=DAYS[0], end=DAYS[-1], risk_warnings=warnings
    )


def daily() -> db.MarketData:
    p = np.full((N, M), 10.0)
    return db.MarketData.from_arrays(
        calendar=DAYS,
        instruments=[db.Instrument(symbol=s, kind="stock") for s in SYMBOLS],
        rules=rules(SYMBOLS),
        source="合成日线",
        open=p,
        high=p,
        low=p,
        close=p,
        volume=np.full_like(p, 20000000, dtype=np.int64),
        status="trading",
        upper_limit=p + 1,
        lower_limit=p - 1,
    )


def dividend(column: int) -> db.CorporateAction:
    return db.CorporateAction(
        action_id="cash",
        symbol=SYMBOLS[column],
        kind="distribution",
        announced=DAYS[98],
        record_date=DAYS[100],
        ex_date=DAYS[101],
        pay_date=DAYS[103],
        cash_per_share="0.1",
        source="合成分红",
    )


def rotation(steps: int = 21) -> Cases:
    cases: Cases = {}
    for k in range(4):
        phase = np.arange(M)[None, :] - 10 * (np.arange(N)[:, None] // steps) - k
        w = np.where(phase % M < 10, 0.09, 0.0)
        cases[str(k)] = db.WeightTargets(
            sessions=DAYS, weights={s: w[:, j] for j, s in enumerate(SYMBOLS)}
        )
    return cases


def minute() -> tuple[db.MarketData, Cases]:
    symbols = SYMBOLS[:8]
    days = DAYS[:24]
    clock = db.MinuteClock.build(days, "5min")
    data = db.MarketData.from_minutes(
        (
            dict(
                timestamp=t,
                phase="continuous",
                symbol=s,
                status="trading",
                open=10,
                close=10,
                high=11,
                low=9,
                volume=100000,
                upper_limit=11,
                lower_limit=9,
            )
            for t in clock.timestamps
            for s in symbols
        ),
        instruments=[db.Instrument(symbol=s, kind="stock") for s in symbols],
        calendar=days,
        rules=rules(symbols),
        source="合成分钟",
        frequency="5min",
    )
    cases: Cases = {}
    for k in range(2):
        values = np.arange(len(clock.timestamps)) // 32 + k
        cases[str(k)] = db.PositionTargets(
            sessions=clock.timestamps,
            quantities={s: ((values + j) % 3) * 100 for j, s in enumerate(symbols)},
        )
    return data, cases


def samples(backend: Literal["python", "numba"]) -> dict[str, Run]:
    config = db.RunConfig(initial_cash=10_000_000, backend=backend)
    data = daily()
    targets = rotation()
    minute_data, minutes = minute()
    fixed: Cases = {
        str(k): db.PositionTargets(
            sessions=DAYS,
            quantities={
                s: np.where((np.arange(N) // 21 + k + j) % 2, 1000, 0)
                for j, s in enumerate(SYMBOLS[:20])
            },
        )
        for k in range(4)
    }
    binding: Cases = {
        str(k): db.PositionTargets(
            sessions=DAYS,
            quantities={
                SYMBOLS[-1]: np.where(
                    (np.arange(N) >= 210) & ((np.arange(N) // 7) % 2 == 0), 600000 + 100 * k, 0
                )
            },
        )
        for k in range(4)
    }

    def batch(market: db.MarketData, cases: Cases) -> Run:
        engine = db.Backtest(market, config=config)
        return lambda: engine.run_many(cases)

    def callback(market: db.MarketData) -> Run:
        engine = db.Backtest(market, config=config)

        def strategy(ctx: db.Context) -> None:
            targets["0"](ctx)

        return lambda: {"0": engine.run(strategy)}

    direct = db.Backtest(data, config=config)

    def manual(ctx: db.Context) -> None:
        first = 10 * (ctx.bar_index // 21)
        ctx.target_weights({s: 0.09 for j, s in enumerate(SYMBOLS) if (j - first) % M < 10})

    limited = replace(data, rules=rules(SYMBOLS, -1))
    return {
        "ordinary": batch(data, targets),
        "positions": batch(data, fixed),
        "dense": batch(data, rotation(3)),
        "minute": batch(minute_data, minutes),
        "callback": callback(data),
        "manual": lambda: {"0": direct.run(manual)},
        "limit_callback": callback(limited),
        "idle_dividend": batch(replace(data, actions=(dividend(-1),)), targets),
        "held_dividend": batch(replace(data, actions=(dividend(45),)), targets),
        "limit_first": batch(replace(data, rules=rules(SYMBOLS, 0)), targets),
        "limit_last": batch(limited, targets),
        "limit_binding": batch(replace(data, rules=rules(SYMBOLS, -1, binding=True)), binding),
    }


def digest(results: dict[str, db.BacktestResult]) -> str:
    h = hashlib.sha256()
    for result in results.values():
        for a in (
            result.equity_units,
            result.cash_units,
            result.holdings,
            result.sellable,
            result.pending_shares,
            result.dividend_receivable_units,
            result.tax_payable_units,
            result.reserved_cash_units,
            result.reserved_shares,
        ):
            assert a is not None
            h.update(a.tobytes())
        # 达标时点在版本间有意更正。其余意图字段、所有委托、成交、税务和权益记录仍要一致。
        intents = tuple(replace(i, status="", reason="", closed=None) for i in result.intents)
        for rows in (
            intents,
            result.orders,
            result.fills,
            result.entitlements,
            result.corporate_events,
            result.taxes,
            result.tax_lots,
            result.tax_payments,
        ):
            h.update(repr(rows).encode())
    return h.hexdigest()


def time_run(run: Run) -> tuple[float, float, dict[str, db.BacktestResult]]:
    gc.collect()
    cpu = process_time()
    start = perf_counter()
    results = run()
    elapsed = round((perf_counter() - start) * 1000, 4)
    return elapsed, round((process_time() - cpu) * 1000, 4), results


def measure(name: str, run: Run) -> Report:
    elapsed, cpu, results = time_run(run)
    r = results["0"]
    if name == "limit_binding":
        assert [f.quantity for f in r.fills[:2]] == [500000, 100000]
    elif name == "held_dividend":
        assert all(item.entitlements for item in results.values())
    elif name == "idle_dividend":
        assert not any(item.entitlements for item in results.values())
    return dict(
        first_ms=elapsed,
        first_cpu_ms=cpu,
        peak_wset=getattr(psutil.Process().memory_info(), "peak_wset", None),
        digest=digest(results),
        fills=sum(len(i.fills) for i in results.values()),
        plan=r.run_info.to_dict()["execution_plan"]["plan"],
        samples_ms=[],
    )


def worker(backend: Literal["python", "numba"], first: bool) -> None:
    runs = samples(backend)
    if first:
        runs = {"ordinary": runs["ordinary"]}
    initial = {name: measure(name, run) for name, run in runs.items()}
    if not first:
        assert initial["manual"]["digest"] == initial["callback"]["digest"]
    print(
        json.dumps(
            dict(
                versions={
                    name: version(name)
                    for name in ("doribt", "numba", "numpy", "llvmlite", "psutil")
                },
                python=platform.python_version(),
                affinity=psutil.Process().cpu_affinity(),
                cases=initial,
            )
        ),
        flush=True,
    )
    for line in sys.stdin:
        name = line.strip()
        elapsed, _, results = time_run(runs[name])
        if digest(results) != initial[name]["digest"]:
            raise ValueError(f"重复运行不一致 {backend} {name}")
        rss = psutil.Process().memory_info().rss
        del results
        print(json.dumps([elapsed, rss]), flush=True)


def start(stack: ExitStack, python: Path, backend: str, cpu: int | None) -> subprocess.Popen[str]:
    options = [] if cpu is None else ["--cpu", str(cpu)]
    process = stack.enter_context(
        subprocess.Popen(
            [
                str(python),
                "-I",
                "-X",
                "utf8",
                str(Path(__file__).resolve()),
                "--worker",
                backend,
                *options,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
    )
    return process


def receive(process: subprocess.Popen[str]) -> Any:
    assert process.stdout
    line = process.stdout.readline()
    if not line:
        raise RuntimeError(f"性能进程意外退出 {process.poll()}")
    return json.loads(line)


def check_results(reports: dict[str, Report], backend: str) -> list[str]:
    old, new = reports.values()
    for field in ("numba", "numpy", "llvmlite", "psutil"):
        assert old["versions"][field] == new["versions"][field]
    assert old["python"] == new["python"]
    names = list(old["cases"])
    for name in names:
        if old["cases"][name]["digest"] != new["cases"][name]["digest"]:
            raise ValueError(f"跨版本账本差异 {backend} {name}")
    return names


def compare(previous: Path, backend: str, repeat: int, cpu: int | None) -> dict[str, Report]:
    with ExitStack() as stack:
        # 顺序预热，避免两版争用处理器。轮换测试顺序与每对样本的先后。
        jobs: dict[str, subprocess.Popen[str]] = {}
        reports: dict[str, Report] = {}
        for label, exe in (("previous", previous), ("current", Path(sys.executable))):
            jobs[label] = start(stack, exe, backend, cpu)
            reports[label] = receive(jobs[label])
        names = check_results(reports, backend)
        for turn in range(repeat):
            offset = turn % len(names)
            for name in names[offset:] + names[:offset]:
                order = list(jobs) if (turn + names.index(name)) % 2 else list(reversed(jobs))
                for label in order:
                    job = jobs[label]
                    assert job.stdin
                    print(name, file=job.stdin, flush=True)
                    elapsed, rss = receive(job)
                    item = reports[label]["cases"][name]
                    item["samples_ms"].append(elapsed)
                    item["rss_max"] = max(item.get("rss_max", 0), rss)
            print(f"{backend} 完成 {turn + 1}/{repeat}", flush=True)
        for label, job in jobs.items():
            assert job.stdin
            job.stdin.close()
            if job.wait():
                raise RuntimeError("性能进程退出异常")
            for item in reports[label]["cases"].values():
                item["median_ms"] = median(item["samples_ms"])
        return reports


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", choices=["python", "numba"], help=argparse.SUPPRESS)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--first", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--repeat", type=int, default=12)
    parser.add_argument("--cpu", type=int, help="可选的逻辑处理器编号，限制在两个计时进程内")
    args = parser.parse_args()
    if args.worker:
        if args.cpu is not None:
            psutil.Process().cpu_affinity([args.cpu])
        worker(args.worker, args.first)
        return
    if not args.previous or not args.output or args.repeat < 2 or args.output.exists():
        parser.error("请指定前版解释器、新输出文件及至少两轮交替运行")
    summary = {
        backend: compare(args.previous, backend, args.repeat, args.cpu)
        for backend in ("numba", "python")
    }
    for name, item in summary["numba"]["current"]["cases"].items():
        if item["digest"] != summary["python"]["current"]["cases"][name]["digest"]:
            raise ValueError(f"跨后端账本差异 {name}")
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(summary, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
