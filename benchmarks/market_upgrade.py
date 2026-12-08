"""普通沪深股票与 ETF 混合输入，分开测导入、回调和预计算热运行。"""

import argparse
import hashlib
import json
import statistics
from datetime import date, timedelta
from pathlib import Path
from time import perf_counter

from doribt import Backtest, Context, Instrument, MarketData, RunConfig, WeightTargets, china_rules


def measure() -> dict[str, object]:
    days = [date(2022, 1, 1) + timedelta(days=i) for i in range(420)]
    days = [d for d in days if d.weekday() < 5]
    stocks = [f"S{i}" for i in range(12)]
    etfs = [f"E{i}" for i in range(12)]
    symbols = stocks + etfs
    rows = [
        dict(
            session=d,
            symbol=s,
            status="trading",
            open=p,
            high=p,
            low=p,
            close=p,
            upper_limit=None,
            lower_limit=None,
            volume=100_000,
        )
        for i, d in enumerate(days)
        for j, s in enumerate(symbols)
        for p in [10 + ((i // 11 + j) % 3)]
    ]
    instruments = [Instrument(symbol=s, kind="stock" if s in stocks else "etf") for s in symbols]
    profiles = {s: "sse_main" if s in stocks else "szse_equity_etf" for s in symbols}
    times = []
    for _ in range(4):
        start = perf_counter()
        data = MarketData.from_records(
            rows,
            calendar=days,
            instruments=instruments,
            source="synthetic",
            rules=china_rules(profiles, start=days[0], end=days[-1]),
        )
        times.append(perf_counter() - start)
    weights = {
        s: [0.07 if (i // 15 + j) % 2 == 0 else 0 for i in range(len(days))]
        for j, s in enumerate(symbols)
    }
    targets = WeightTargets(sessions=data.sessions, weights=weights)

    def callback(ctx: Context) -> None:
        if ctx.bar_index % 15 == 0:
            ctx.target_weights({s: w[ctx.bar_index] for s, w in weights.items()})

    summary: dict[str, object] = {"preparation": statistics.median(times[1:])}
    for backend in ("python", "numba"):
        for name, strategy in (("callback", callback), ("targets", targets)):
            engine = Backtest(data, config=RunConfig(backend=backend, initial_cash=1_000_000))
            runs = []
            for _ in range(8):
                start = perf_counter()
                r = engine.run(strategy)
                runs.append(perf_counter() - start)
            h = hashlib.sha256()
            for a in (r.cash_units, r.equity_units, r.holdings, r.sellable):
                h.update(a.tobytes())
            for fill in r.fills:
                h.update(repr(fill).encode())
            summary[f"{backend}_{name}"] = dict(
                median=statistics.median(runs[1:]),
                ledger=h.hexdigest(),
                plan=r.run_info.to_dict()["execution_plan"]["plan"],
            )
    return summary


def measure_quota() -> dict[str, object]:
    """同一组北交所人工行情，分别启用普通与风险警示规则。"""
    from doribt import RiskWarningPeriod

    days = [date(2026, 9, 1) + timedelta(days=i) for i in range(420)]
    days = [d for d in days if d.weekday() < 5]
    symbol = "B"
    rows = [
        dict(
            session=d,
            symbol=symbol,
            status="trading",
            open=10,
            high=10,
            low=10,
            close=10,
            volume=1_000_000,
            upper_limit=13,
            lower_limit=7,
        )
        for d in days
    ]
    targets = WeightTargets(
        sessions=tuple(days), weights={symbol: [0.5 * (i // 10 % 2) for i in range(len(days))]}
    )
    outputs: dict[str, object] = {}
    for name, periods in (
        ("ordinary", []),
        ("restricted", [RiskWarningPeriod(symbol, days[0], days[-1], "synthetic")]),
    ):
        data = MarketData.from_records(
            rows,
            calendar=days,
            instruments=[Instrument(symbol=symbol, kind="stock")],
            source="synthetic",
            rules=china_rules(
                {symbol: "bse_stock"}, start=days[0], end=days[-1], risk_warnings=periods
            ),
        )
        engine = Backtest(data, config=RunConfig(backend="numba", initial_cash=1_000_000))
        durations = []
        for _ in range(8):
            start = perf_counter()
            result = engine.run(targets)
            durations.append(perf_counter() - start)
        outputs[name] = dict(
            seconds=statistics.median(durations[1:]),
            plan=result.run_info.to_dict()["execution_plan"]["plan"],
            equity=hashlib.sha256(result.equity_units.tobytes()).hexdigest(),
            fills=len(result.fills),
        )
    return outputs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--risk", action="store_true")
    args = parser.parse_args()
    args.output.write_text(
        json.dumps(measure_quota() if args.risk else measure(), indent=2), encoding="utf-8"
    )
