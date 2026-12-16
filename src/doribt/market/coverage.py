"""在一次性导入阶段逐日核对原始行情。"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from doribt.market.bars import calendar_days, parse_bar, validate_bar
from doribt.market.instruments import TradingStatus
from doribt.market.rules import RuleBook
from doribt.validation import DateLike, day


@dataclass(frozen=True)
class CoverageIssue:
    """日线覆盖检查发现的一项问题，按证券、交易日和字段定位。"""

    symbol: str
    session: str
    field: str
    detail: str


def inspect_daily_records(
    records: Iterable[Mapping[str, object]],
    *,
    calendar: Sequence[DateLike],
    symbols: Sequence[str],
    rules: RuleBook,
    known_status: Mapping[tuple[str, date], str] | None = None,
) -> tuple[CoverageIssue, ...]:
    """检查 CSV 字典行或 records。known_status 来自独立事实，仅用于解释缺行。"""
    sessions = calendar_days(list(calendar))
    days, names = set(sessions), set(symbols)
    if not names or len(names) != len(symbols):
        raise ValueError("symbols must be non-empty and unique")
    issues: list[CoverageIssue] = []
    seen: set[tuple[str, date]] = set()
    for row in records:
        symbol, raw = str(row.get("symbol", "")), str(row.get("session", ""))
        try:
            session = day(raw)
            key = (symbol, session)
            if session not in days or symbol not in names or key in seen:
                raise ValueError("unexpected or duplicate security/session")
            seen.add(key)
            bar = parse_bar(row)
            if bar.status in (TradingStatus.SUSPENDED, TradingStatus.TRADING):
                validate_bar(bar, rules.at(symbol, session).rule)
            if (
                known_status
                and key in known_status
                and known_status[key] != bar.status.name.lower()
            ):
                raise ValueError("row contradicts independently supplied status")
        except (ValueError, KeyError, TypeError) as error:
            issues.append(CoverageIssue(symbol, raw, "bar", str(error)))
    for symbol in symbols:
        for session in sessions:
            if (symbol, session) not in seen:
                status = (known_status or {}).get((symbol, session), "unknown")
                issues.append(CoverageIssue(symbol, session.isoformat(), "missing_row", status))
    return tuple(issues)
