"""将 DoriData 选出的整段日线与调用方的历史交易事实交给 MarketData。"""

from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import date
from re import match
from typing import Literal

from doribt.market.instruments import Instrument

try:
    from doridata import (
        Client,
        Policy,
        Query,
        Result,
        SessionFacts,
        __version__,
        canonical_bj_symbol,
        doribt_records,
        load_daily_window,
    )
except ModuleNotFoundError as error:
    if error.name != "doridata":
        raise
    raise ImportError('读取 DoriData 行情需要安装：pip install "doribt[doridata]"') from error


def _check_bse_version(instruments: Sequence[Instrument], mode: str) -> None:
    # 独立安装两个包时，解析器不会执行可选依赖约束。换码表仍只由 DoriData 维护。
    if mode != "trading" or not any(item.symbol.endswith(".BJ") for item in instruments):
        return
    release = match(r"^(\d+)\.(\d+)\.(\d+)(?:$|[.+])", __version__)
    if release is None or tuple(map(int, release.groups())) < (0, 5, 13):
        raise ImportError(
            f"北交所按交易日换码需要 DoriData >= 0.5.13，当前为 {__version__}。"
            '请安装 "doribt[doridata]"。'
        )


def _daily_query(item: Instrument, sessions: tuple[date, ...]) -> Query:
    if not item.symbol.endswith((".SH", ".SZ", ".BJ")):
        raise ValueError(f"DoriBT 日线需要带 .SH、.SZ 或 .BJ 后缀的证券代码：{item.symbol}")
    return Query.daily(
        item.symbol, sessions[0], sessions[-1], asset=item.kind, expected_sessions=sessions
    )


def _facts_by_symbol(
    queries: Sequence[Query], facts: Iterable[SessionFacts], sessions: tuple[date, ...]
) -> dict[str, list[SessionFacts]]:
    """在访问行情源前检查整组证券与交易日，避免无效请求占用配额。"""
    grouped: dict[str, list[SessionFacts]] = {query.symbol: [] for query in queries}
    names = {canonical_bj_symbol(symbol): symbol for symbol in grouped}
    if not grouped or len(names) != len(queries):
        raise ValueError("请提供至少一只证券，且证券代码须唯一")
    for fact in facts:
        if canonical_bj_symbol(fact.symbol) not in names:
            raise ValueError(f"交易事实包含未请求的证券 {fact.symbol}")
        grouped[names[canonical_bj_symbol(fact.symbol)]].append(fact)
    expected = set(sessions)
    problems: list[str] = []
    for symbol, items in grouped.items():
        counts = Counter(item.session for item in items)
        bad = sorted(d for d in expected | counts.keys() if d not in expected or counts[d] != 1)
        problems.extend(f"{symbol} {d} 事实行数 {counts[d]}" for d in bad)
    if problems:
        raise ValueError(" | ".join(problems) + "；每只证券的每个交易日须有唯一事实行")
    return grouped


def _selection_error(result: Result) -> ValueError:
    details = [f"{result.query.symbol} 日线未通过核验 ({result.status})"]
    for attempt in result.attempts:
        description = f"{attempt.source}={attempt.status}"
        if attempt.message:
            description += f" ({attempt.message})"
        if attempt.missing:
            description += "，缺失交易日 " + ", ".join(d.isoformat() for d in attempt.missing)
        details.append(description)
    for conflict in (diff for diff in result.differences if diff.blocking):
        details.append(
            f"{conflict.session} {conflict.field} 候选值 {conflict.candidate_value}，"
            f"{conflict.reference} 对照值 {conflict.reference_value}"
        )
    return ValueError(" | ".join(details))


def _records(result: Result, query: Query, facts: list[SessionFacts]) -> list[dict[str, object]]:
    if result.query != query:
        raise ValueError(f"{query.symbol} 的 DoriData 结果与请求不符")
    if not result.calendar_verified or not result.selected:
        raise _selection_error(result)
    try:
        return doribt_records(result, facts)
    except ValueError as error:
        raise ValueError(f"{query.symbol}: {error}") from error


def fetch_daily_records(
    sessions: tuple[date, ...],
    instruments: Sequence[Instrument],
    facts: Iterable[SessionFacts],
    client: Client | None,
    policy: Policy | None,
    bj_code_mode: Literal["trading", "canonical"],
) -> tuple[list[dict[str, object]], str]:
    _check_bse_version(instruments, bj_code_mode)
    queries = [_daily_query(item, sessions) for item in instruments]
    grouped = _facts_by_symbol(queries, facts, sessions)
    client = Client() if client is None else client
    records: list[dict[str, object]] = []
    sources = []
    problems = []
    with client.session():
        for query in queries:
            items = grouped[query.symbol]
            try:
                if query.symbol.endswith(".BJ") or any(
                    f.status in ("unlisted", "delisted") or f.valuation is not None for f in items
                ):
                    rows, source = load_daily_window(
                        client, query, items, policy, bj_code_mode=bj_code_mode
                    )
                    records.extend(rows)
                    sources.append(source)
                else:
                    result = client.fetch(query, policy)
                    records.extend(_records(result, query, items))
                    sources.append(f"{query.symbol}={result.selected}")
            except ValueError as error:
                problems.append(str(error))
    if problems:
        raise ValueError("\n".join(problems))
    return records, f"DoriData {__version__} | " + ", ".join(sources)
