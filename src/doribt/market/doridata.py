"""将 DoriData 选出的整段日线与调用方的历史交易事实交给 MarketData。"""

from collections.abc import Iterable, Sequence
from datetime import date

from doribt.market.instruments import Instrument

try:
    from doridata import Client, Policy, Query, Result, SessionFacts, __version__, doribt_records
except ModuleNotFoundError as error:
    if error.name != "doridata":
        raise
    raise ImportError('读取 DoriData 行情需要安装：pip install "doribt[doridata]"') from error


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
    if not grouped or len(grouped) != len(queries):
        raise ValueError("请提供至少一只证券，且证券代码须唯一")
    for fact in facts:
        if fact.symbol not in grouped:
            raise ValueError(f"交易事实包含未请求的证券 {fact.symbol}")
        grouped[fact.symbol].append(fact)
    expected = set(sessions)
    for symbol, items in grouped.items():
        if len(items) != len(expected) or {item.session for item in items} != expected:
            raise ValueError(f"{symbol} 必须为日历中的每个交易日提供唯一一条交易事实")
    return grouped


def _selection_error(result: Result) -> ValueError:
    details = [f"{result.query.symbol} 日线未通过核验 ({result.status})"]
    for attempt in result.attempts:
        description = f"{attempt.source}={attempt.status}"
        if attempt.message:
            description += f" ({attempt.message})"
        if attempt.missing:
            description += f"，首个缺失交易日 {attempt.missing[0]}"
        details.append(description)
    conflict = next((diff for diff in result.differences if diff.blocking), None)
    if conflict is not None:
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
) -> tuple[list[dict[str, object]], str]:
    queries = [_daily_query(item, sessions) for item in instruments]
    grouped = _facts_by_symbol(queries, facts, sessions)
    client = Client() if client is None else client
    records: list[dict[str, object]] = []
    sources = []
    with client.session():
        for query in queries:
            result = client.fetch(query, policy)
            records.extend(_records(result, query, grouped[query.symbol]))
            sources.append(f"{query.symbol}={result.selected}")
    return records, f"DoriData {__version__} | " + ", ".join(sources)
