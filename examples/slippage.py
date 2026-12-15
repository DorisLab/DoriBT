"""在高点买入、低点卖出的人工行情中，对比三种滑点边界策略。"""

import argparse
from collections import Counter

from doribt import Backtest, BacktestResult, Context, Instrument, MarketData, RunConfig, china_rules


def sample(price: float = 10) -> MarketData:
    days = ["2025-01-02", "2025-01-03", "2025-01-06"]
    return MarketData.from_records(
        [
            dict(
                session=day,
                symbol="DEMO",
                status="trading",
                open=price,
                high=price,
                low=price,
                close=price,
                volume=100_000,
                upper_limit=round(price * 1.1, 3),
                lower_limit=round(price * 0.9, 3),
            )
            for day in days
        ],
        calendar=days,
        instruments=[Instrument(symbol="DEMO", kind="etf")],
        rules=china_rules({"DEMO": "szse_equity_etf"}, start=days[0], end=days[-1]),
        source="人工三日平价行情，仅用于说明滑点成本",
    )


def strategy(ctx: Context) -> None:
    ctx.target_positions({"DEMO": 100 if ctx.bar_index == 0 else 0})


def summarize(result: BacktestResult, data: MarketData) -> dict[str, object]:
    """仅分析实际成交，不修改现金。分子分母都用整数金额。"""
    if result.data_fingerprint != data.fingerprint:
        raise ValueError("slippage analysis requires the original market")
    execution = result.run_info.to_dict()["execution"]
    if execution is None:
        raise ValueError("reference prices require BarExecution")
    rows = {point: i for i, point in enumerate(data.timeline)}
    columns = {name: i for i, name in enumerate(data.symbols)}
    ticks: Counter[int] = Counter()
    cost = notional = outside = 0
    for fill in result.fills:
        reference = fill.reference_price_units
        amount = fill.slippage_cost_units
        if reference is None or amount is None:
            raise ValueError("missing slippage reference")
        row = rows[fill.timestamp or fill.session]
        bar = data.bars[row * len(columns) + columns[fill.symbol]]
        outside += int(not bar.low <= fill.price_units <= bar.high)
        tick = data.rules.at(fill.symbol, fill.session).rule.tick_units
        steps, remainder = divmod(abs(fill.price_units - reference), tick)
        if remainder:
            raise ValueError("price difference is not an integral tick")
        ticks[steps] += 1
        cost += amount
        notional += abs(fill.quantity) * reference
    return {
        "model": execution["slippage"],
        "parameters": execution["parameters"],
        "policy": execution["slippage_policy"],
        "fills": len(result.fills),
        "cost_units": cost,
        "reference_turnover_units": notional,
        "effective_bps": cost * 10_000 / notional if notional else None,
        "ticks": dict(sorted(ticks.items())),
        "outside_bar": outside,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=["python", "numba"], default="python")
    args = parser.parse_args()
    data = sample()
    for policy in ("strict", "cap", "cost"):
        config = RunConfig.from_dict(
            {
                "initial_cash": 10000,
                "commission": 0,
                "minimum_commission": 0,
                "slippage_kind": "bps",
                "slippage_value": 20,
                "slippage_policy": policy,
                "backend": args.backend,
            }
        )
        result = Backtest(data, config=config).run(strategy)
        print("滑点核对", summarize(result, data))
        print("边界策略", policy, "成交价", [f.price for f in result.fills])
        print(f"期末权益 {result.equity[-1]:.2f} 元")
        for fill in result.fills:
            print("参考价", fill.reference_price, "已计入的滑点成本（元）", fill.slippage_cost)
        assert (
            summarize(result, data)["effective_bps"]
            == {"strict": None, "cap": 0, "cost": 20}[policy]
        )

    low = sample(0.8)
    config = RunConfig.from_dict(
        {
            "commission": 0,
            "minimum_commission": 0,
            "slippage_kind": "bps",
            "slippage_value": 5,
            "slippage_policy": "cost",
            "backend": args.backend,
        }
    )
    account = Backtest(low, config=config).run(strategy)
    effect = summarize(account, low)
    assert effect["ticks"] == {1: 2} and effect["outside_bar"] == 2
    assert effect["effective_bps"] == 12.5
    assert effect["cost_units"] == int(account.cash_units[0] - account.cash_units[-1]) == 2000
    print("低价 ETF 滑点核对", effect)


if __name__ == "__main__":
    main()
