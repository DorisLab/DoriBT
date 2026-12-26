"""只抽取日末权益和需要的计数，摘要不持有行情、目标或逐笔账本。"""

import json
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import numpy as np

from doribt.accounting.orders import Reason
from doribt.reporting.analysis import (
    Statistics,
    _cagr,
    _risk,
    assumptions,
    drawdown,
    returns,
)
from doribt.reporting.daily import daily_indices
from doribt.serialization import encode, parameters_copy

if TYPE_CHECKING:
    from doribt.reporting.result import BacktestResult

DEFAULT_METRICS = (
    "total_return",
    "annual_return",
    "sharpe",
    "max_drawdown",
    "turnover",
    "total_fees",
    "fill_count",
    "order_count",
    "rejected_order_count",
    "partial_order_count",
    "unfilled_order_count",
    "unfulfilled_intent_count",
)
RISK = frozenset(("sharpe", "sortino", "annual_volatility"))
EXTRA = frozenset(
    (
        "final_equity",
        "final_cash",
        "commission",
        "stamp_duty",
        "transfer_fee",
        "dividend_tax",
        "slippage_cost",
        "return_periods",
    )
)
SUPPORTED = RISK | EXTRA | frozenset(DEFAULT_METRICS)


def annualization(periods: float, rate: float) -> None:
    if periods is None or isinstance(rate, bool):
        raise ValueError("expected positive periods_per_year and a numeric risk_free_rate")
    assumptions(periods, rate)


def metric_names(metrics: Sequence[str] | None) -> tuple[str, ...]:
    if metrics is None:
        return DEFAULT_METRICS
    if not isinstance(metrics, Sequence) or isinstance(metrics, (str, bytes)):
        raise ValueError("metrics must be a sequence of names")
    names = tuple(metrics)
    if not names or any(not isinstance(name, str) or name not in SUPPORTED for name in names):
        raise ValueError("expected at least one supported metric: " + ", ".join(sorted(SUPPORTED)))
    if len(set(names)) != len(names):
        raise ValueError("duplicate metrics")
    return names


@dataclass(frozen=True, slots=True)
class AccountSummary:
    """单个账户的一行日频摘要。stats 只包含请求的指标，金额为元。"""

    name: str
    start: date
    end: date
    trading_days: int
    backend: str
    data_fingerprint: str
    run_fingerprint: str
    stats: Mapping[str, float | int | None]
    order_reasons: Mapping[str, int]
    intent_reasons: Mapping[str, int]
    periods_per_year: float
    risk_free_rate: float
    _parameters: str = field(repr=False)

    def __post_init__(self) -> None:
        for key in ("stats", "order_reasons", "intent_reasons"):
            object.__setattr__(self, key, MappingProxyType(dict(getattr(self, key))))

    @property
    def parameters(self) -> dict[str, Any]:
        """返回独立的参数副本。"""
        return parameters_copy(json.loads(self._parameters))

    def to_dict(self) -> dict[str, Any]:
        """返回适合 JSON 和数据表的行，日期为 ISO 字符串，指标展开为列。"""
        return {
            "name": self.name,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "trading_days": self.trading_days,
            "backend": self.backend,
            "parameters": self.parameters,
            "data_fingerprint": self.data_fingerprint,
            "run_fingerprint": self.run_fingerprint,
            "order_reasons": dict(self.order_reasons),
            "intent_reasons": dict(self.intent_reasons),
            "periods_per_year": self.periods_per_year,
            "risk_free_rate": self.risk_free_rate,
            **self.stats,
        }


def _trades(result: "BacktestResult", wanted: set[str]) -> Statistics:
    stats: Statistics = {}
    orders = result.orders
    if "order_count" in wanted:
        stats["order_count"] = len(orders)
    if "rejected_order_count" in wanted:
        stats["rejected_order_count"] = sum(o.status == "rejected" for o in orders)
    if "unfilled_order_count" in wanted:
        stats["unfilled_order_count"] = sum(o.filled == 0 for o in orders)
    if "partial_order_count" in wanted:
        stats["partial_order_count"] = sum(0 < abs(o.filled) < abs(o.quantity) for o in orders)
    if "unfulfilled_intent_count" in wanted:
        stats["unfulfilled_intent_count"] = sum(i.status != "fulfilled" for i in result.intents)
    if "fill_count" in wanted:
        stats["fill_count"] = len(result.fills)
    if "dividend_tax" in wanted:
        stats["dividend_tax"] = sum(t.amount_units for t in result.taxes) / 10_000
    if "slippage_cost" in wanted:
        stats["slippage_cost"] = (
            None
            if result.executions is None
            else sum(f.slippage_cost_units or 0 for f in result.executions) / 10_000
        )
    return stats


def _fees(result: "BacktestResult", wanted: set[str]) -> Statistics:
    stats: Statistics = {}
    if "total_fees" in wanted:
        stats["total_fees"] = (
            sum(
                f.commission_units + f.stamp_duty_units + f.transfer_fee_units for f in result.fills
            )
            / 10_000
        )
    for key in wanted & {"commission", "stamp_duty", "transfer_fee"}:
        stats[key] = sum(getattr(f, key + "_units") for f in result.fills) / 10_000
    return stats


def _performance(
    result: "BacktestResult", indices: list[int], wanted: set[str], periods: float, rate: float
) -> Statistics:
    count = len(indices)
    final = int(result.equity_units[-1]) / 10_000
    total = final / result.initial_cash - 1
    stats: Statistics = {
        "total_return": total,
        "final_equity": final,
        "final_cash": int(result.cash_units[-1]) / 10_000,
        "return_periods": count,
    }
    if "annual_return" in wanted:
        stats["annual_return"] = _cagr(total, count, periods)
    if wanted & (RISK | {"turnover", "max_drawdown"}):
        daily = result.equity_units[indices] / 10_000
        if "max_drawdown" in wanted:
            stats["max_drawdown"] = float(np.max(drawdown(daily, result.initial_cash)))
        if wanted & RISK:
            changes = returns(np.r_[result.initial_cash, daily])[1:]
            stats.update(_risk(changes, periods, rate))
        if "turnover" in wanted:
            gross = sum(abs(f.quantity) * f.price_units / 10_000 for f in result.fills)
            mean = float(np.mean(daily))
            stats["turnover"] = gross / mean if mean > 0 else None
    return stats


def summarize(
    result: "BacktestResult",
    name: str,
    metrics: Sequence[str] | None,
    periods: float,
    rate: float,
    parameters: Mapping[str, object] | None = None,
) -> AccountSummary:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("account name must be non-empty")
    annualization(periods, rate)
    names = metric_names(metrics)
    wanted = set(names)
    days, indices = daily_indices(result)
    stats = _performance(result, indices, wanted, periods, rate)
    stats.update(_fees(result, wanted))
    stats.update(_trades(result, wanted))
    if parameters is None:
        metadata = result.run_info.to_dict()
        search = metadata.get("batch", {}).get("search", {})
        parameters = search.get("parameters", metadata["parameters"])
    return AccountSummary(
        name,
        days[0],
        days[-1],
        len(days),
        result.backend,
        result.data_fingerprint,
        result.run_info.fingerprint,
        {key: stats[key] for key in names},
        Counter(
            o.reason.value if o.reason != Reason.NONE else o.status
            for o in result.orders
            if o.reason != Reason.NONE or o.filled != o.quantity
        ),
        Counter(i.reason or i.status for i in result.intents if i.status != "fulfilled"),
        periods,
        rate,
        encode(parameters_copy(parameters)),
    )


def iter_summaries(
    results: Iterable[tuple[str, "BacktestResult"]],
    labels: Mapping[str, Mapping[str, object]],
    metrics: Sequence[str],
    periods: float,
    rate: float,
) -> Iterator[AccountSummary]:
    for name, result in results:
        row = summarize(result, name, metrics, periods, rate, labels.get(name, {}))
        del result
        yield row
