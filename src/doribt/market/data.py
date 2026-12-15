"""Immutable, identified market inputs for the baseline multi-asset engine."""

import csv
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import numpy as np
from numpy.typing import NDArray

from doribt.market.actions import CorporateAction
from doribt.market.adjustments import PriceAdjustment, adjust, view_end
from doribt.market.array_bars import DailyBars
from doribt.market.array_input import DailyInput, Matrix, StatusInput
from doribt.market.bars import Bar, calendar_days, parse_bar, validate_bar
from doribt.market.clock import MinuteClock, timestamp
from doribt.market.fingerprint import market_digest
from doribt.market.instruments import Instrument, TradingStatus
from doribt.market.rules import RuleBook
from doribt.validation import DateLike, day

if TYPE_CHECKING:
    from doridata import Client, Policy, SessionFacts


@dataclass(frozen=True)
class MarketData:
    """Date × security data; columns are securities sharing an account, not runs.

    Use from_arrays, from_records or from_csv to validate the complete input before execution.
    Calendar and historical rules must be supplied explicitly by the data provider.
    """

    sessions: tuple[date, ...]
    instruments: tuple[Instrument, ...]
    bars: Sequence[Bar]
    rules: RuleBook
    source: str
    actions: tuple[CorporateAction, ...] = ()
    adjustments: tuple[PriceAdjustment, ...] = ()
    clock: MinuteClock | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "sessions", calendar_days(list(self.sessions)))
        object.__setattr__(self, "instruments", tuple(self.instruments))
        if type(self.bars) is not DailyBars:
            object.__setattr__(self, "bars", tuple(self.bars))
        object.__setattr__(self, "actions", tuple(sorted(self.actions, key=lambda a: a.action_id)))
        object.__setattr__(
            self, "adjustments", tuple(sorted(self.adjustments, key=lambda a: a.action_id))
        )
        if not self.source.strip():
            raise ValueError("data source description is required")
        symbols = self.symbols
        if not symbols or len(set(symbols)) != len(symbols):
            raise ValueError("instruments must have unique, non-empty symbols")
        if self.clock is not None and self.clock != MinuteClock.build(
            self.sessions, self.clock.frequency
        ):
            raise ValueError("minute clock must match the complete supplied trading calendar")
        if isinstance(self.bars, DailyBars):
            if self.clock is not None:
                raise ValueError("daily and minute bars cannot be mixed")
            self.bars.validate(self.sessions, symbols, self.rules)
        else:
            self._check_rows(symbols)
        self._check_actions()
        self._check_rule_kinds()
        self._check_adjustments()

    def _check_rows(self, symbols: tuple[str, ...]) -> None:
        valid_days, valid_symbols = set(self.timeline), set(symbols)
        seen: set[tuple[date, str]] = set()
        for bar in self.bars:
            point = bar.timestamp if self.clock else bar.session
            if bool(bar.timestamp) != bool(self.clock):
                raise ValueError("daily and minute bars cannot be mixed")
            key = (point, bar.symbol)
            if point not in valid_days or bar.symbol not in valid_symbols or key in seen:
                raise ValueError(f"unexpected or duplicate bar: {key}")
            assert point is not None
            seen.add((point, bar.symbol))
            if bar.status in (TradingStatus.TRADING, TradingStatus.SUSPENDED):
                validate_bar(bar, self.rules.at(bar.symbol, bar.session).rule)
        self._check_missing(seen)
        order = {symbol: index for index, symbol in enumerate(symbols)}
        object.__setattr__(
            self,
            "bars",
            tuple(sorted(self.bars, key=lambda b: (b.timestamp or b.session, order[b.symbol]))),
        )
        self._check_lifecycle()

    def _check_rule_kinds(self) -> None:
        kinds = {instrument.symbol: instrument.kind for instrument in self.instruments}
        for period in self.rules.periods:
            expected = period.rule.instrument_kind
            if expected is not None and period.symbol in kinds and kinds[period.symbol] != expected:
                raise ValueError(f"rule instrument kind conflicts with {period.symbol}")

    def _check_missing(self, seen: set[tuple[date, str]]) -> None:
        missing = len(self.timeline) * len(self.instruments) - len(seen)
        if not missing:
            return
        first = next(
            (session, symbol)
            for session in self.timeline
            for symbol in self.symbols
            if (session, symbol) not in seen
        )
        raise ValueError(f"missing {missing} market rows; first: {first}")

    def _check_lifecycle(self) -> None:
        states: dict[str, TradingStatus] = {}
        for bar in self.bars:
            previous = states.get(bar.symbol, TradingStatus.UNLISTED)
            if previous == TradingStatus.DELISTED and bar.status != TradingStatus.DELISTED:
                raise ValueError(f"security reappears after delisting: {bar.symbol}")
            if previous != TradingStatus.UNLISTED and bar.status == TradingStatus.UNLISTED:
                raise ValueError(f"listed security becomes unlisted: {bar.symbol}")
            states[bar.symbol] = bar.status

    def _check_actions(self) -> None:
        ids = [action.action_id for action in self.actions]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate corporate-action id")
        event_dates = [(action.symbol, day(action.ex_date)) for action in self.actions]
        if len(event_dates) != len(set(event_dates)):
            raise ValueError(
                "multiple corporate actions for one symbol/ex_date require a consolidated event"
            )
        for action in self.actions:
            if action.symbol not in self.symbols:
                raise ValueError(f"unknown corporate-action symbol: {action.symbol}")
            if action.successor is not None:
                self._check_exchange(action)
            self._check_action_calendar(action)

    def _check_exchange(self, action: CorporateAction) -> None:
        kinds = {i.symbol: i.kind for i in self.instruments}
        if kinds.get(action.successor or "") != "stock" or kinds[action.symbol] != "stock":
            raise ValueError("exchange requires both predecessor and successor stocks")
        if isinstance(self.bars, DailyBars):
            assert action.successor is not None
            self.bars.check_exchange(
                action.symbol,
                action.successor,
                day(action.ex_date),
                day(action.share_credit_date or action.ex_date),
            )
            return
        for bar in self.bars:
            if bar.session < day(action.ex_date):
                continue
            if bar.symbol == action.symbol and bar.status != TradingStatus.DELISTED:
                raise ValueError("merger predecessor must be delisted from ex_date")
            if (
                bar.symbol == action.successor
                and bar.session <= day(action.share_credit_date or action.ex_date)
                and not bar.close
            ):
                raise ValueError("pending exchange requires a successor valuation")

    def _check_adjustments(self) -> None:
        ids = [item.action_id for item in self.adjustments]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate price adjustment")
        actions = {item.action_id: item for item in self.actions}
        for item in self.adjustments:
            action = actions.get(item.action_id)
            if action is None:
                raise ValueError(f"price adjustment refers to unknown action: {item.action_id}")
            if day(item.known_on) < day(action.announced):
                raise ValueError(
                    f"price adjustment cannot be known before announcement: {item.action_id}"
                )

    def _check_action_calendar(self, action: CorporateAction) -> None:
        for name in (
            "record_date",
            "ex_date",
            "registration_date",
            "share_credit_date",
            "share_listing_date",
        ):
            raw = getattr(action, name)
            if raw is None:
                continue
            session = day(raw)
            if self.sessions[0] <= session <= self.sessions[-1] and session not in self.sessions:
                raise ValueError(f"{name} must be a supplied trading session: {action.action_id}")

    @cached_property
    def symbols(self) -> tuple[str, ...]:
        return tuple(instrument.symbol for instrument in self.instruments)

    @cached_property
    def timeline(self) -> tuple[date, ...]:
        return self.clock.timestamps if self.clock else self.sessions

    def day_index(self, bar_index: int) -> int:
        return self.clock.day_indices[bar_index] if self.clock else bar_index

    @classmethod
    def from_minutes(
        cls,
        records: Iterable[Mapping[str, object]],
        *,
        calendar: Sequence[DateLike],
        instruments: Sequence[Instrument],
        rules: RuleBook,
        source: str,
        frequency: str = "1min",
        actions: Sequence[CorporateAction] = (),
        adjustments: Sequence[PriceAdjustment] = (),
    ) -> "MarketData":
        sessions = calendar_days(list(calendar))
        clock = MinuteClock.build(sessions, frequency)
        bars = []
        for record in records:
            if "timestamp" not in record or "phase" not in record:
                raise ValueError("minute rows require timestamp and phase")
            point = timestamp(record["timestamp"])
            row = dict(record)
            if "session" in row and day(str(row["session"])) != point.date():
                raise ValueError("timestamp and trading session disagree")
            row["session"] = point.date()
            bars.append(replace(parse_bar(row), timestamp=point, phase=str(row["phase"])))
        return cls(
            sessions,
            tuple(instruments),
            tuple(bars),
            rules,
            source,
            tuple(actions),
            tuple(adjustments),
            clock,
        )

    @classmethod
    def from_arrays(
        cls,
        *,
        calendar: Sequence[DateLike],
        instruments: Sequence[Instrument],
        rules: RuleBook,
        source: str,
        open: Matrix,
        high: Matrix,
        low: Matrix,
        close: Matrix,
        volume: Matrix,
        status: StatusInput,
        upper_limit: Matrix | None,
        lower_limit: Matrix | None,
        actions: Sequence[CorporateAction] = (),
        adjustments: Sequence[PriceAdjustment] = (),
    ) -> "MarketData":
        """从交易日 × 证券的 NumPy 矩阵导入日线。价格用元，成交量用股或份。

        列顺序严格跟随 instruments。status 传统一交易状态或逐格整数状态。
        未上市或已摘牌的 OHLC 用 NaN。无涨跌停价时两列同时给 None，
        部分日期没有限制时在对应两格填 NaN。不会推断交易日或填补缺失行情。
        """
        sessions = calendar_days(list(calendar))
        assets = tuple(instruments)
        symbols = tuple(i.symbol for i in assets)
        payload = DailyInput(open, high, low, close, volume, status, upper_limit, lower_limit)
        return cls(
            sessions,
            assets,
            DailyBars(sessions, symbols, payload),
            rules,
            source,
            tuple(actions),
            tuple(adjustments),
        )

    @classmethod
    def from_records(
        cls,
        records: Iterable[Mapping[str, object]],
        *,
        calendar: Sequence[DateLike],
        instruments: Sequence[Instrument],
        rules: RuleBook,
        source: str,
        actions: Sequence[CorporateAction] = (),
        adjustments: Sequence[PriceAdjustment] = (),
    ) -> "MarketData":
        return cls(
            calendar_days(list(calendar)),
            tuple(instruments),
            tuple(map(parse_bar, records)),
            rules,
            source,
            tuple(actions),
            tuple(adjustments),
        )

    @classmethod
    def from_doridata(
        cls,
        facts: Iterable["SessionFacts"],
        *,
        calendar: Sequence[DateLike],
        instruments: Sequence[Instrument],
        rules: RuleBook,
        client: "Client | None" = None,
        policy: "Policy | None" = None,
        facts_source: str = "",
        bj_code_mode: Literal["trading", "canonical"] = "trading",
        actions: Sequence[CorporateAction] = (),
        adjustments: Sequence[PriceAdjustment] = (),
    ) -> "MarketData":
        """用 DoriData 按交易日历下载 A 股和场内 ETF 的未复权日线。

        facts 提供每只证券逐日的历史涨跌停价，并可补充来源缺少的交易状态。
        policy 控制选源与交叉核验，facts_source 可记录补充事实的出处。
        """
        from doribt.market.doridata import fetch_daily_records

        sessions = calendar_days(list(calendar))
        rows, source = fetch_daily_records(
            sessions, instruments, facts, client, policy, bj_code_mode
        )
        return cls.from_records(
            rows,
            calendar=sessions,
            instruments=instruments,
            rules=rules,
            source=f"{source} | {facts_source}" if facts_source else source,
            actions=actions,
            adjustments=adjustments,
        )

    @classmethod
    def from_csv(
        cls,
        path: str | Path,
        *,
        calendar: Sequence[DateLike],
        instruments: Sequence[Instrument],
        rules: RuleBook,
        source: str,
        actions: Sequence[CorporateAction] = (),
        adjustments: Sequence[PriceAdjustment] = (),
    ) -> "MarketData":
        with Path(path).open(encoding="utf-8-sig", newline="") as stream:
            return cls.from_records(
                csv.DictReader(stream),
                calendar=calendar,
                instruments=instruments,
                rules=rules,
                source=source,
                actions=actions,
                adjustments=adjustments,
            )

    def prices(
        self, field: str, *, adjustment: str = "raw", as_of: DateLike | None = None
    ) -> NDArray[np.float64]:
        """Return a read-only yuan matrix ending at an optional explicit session."""
        if field not in {"open", "high", "low", "close"}:
            raise ValueError("price field must be open, high, low or close")
        end = view_end(self, adjustment, as_of)
        if isinstance(self.bars, DailyBars):
            prices = getattr(self.bars.matrices(), field)[:end]
            values: NDArray[np.float64] = np.divide(prices, 10_000, dtype=np.float64)
            values[prices == 0] = np.nan
        else:
            bars = self.bars[: end * len(self.instruments)]
            values = np.array(
                [getattr(bar, field) / 10_000 if bar.close else np.nan for bar in bars]
            )
            values = values.reshape(end, len(self.instruments))
        if adjustment == "asof":
            adjust(self, values, start=0, end=end, symbols=self.symbols)
        values.setflags(write=False)
        return values

    @cached_property
    def fingerprint(self) -> str:
        payload: dict[str, object] = {
            "calendar": [d.isoformat() for d in self.sessions],
            "instruments": [asdict(i) for i in self.instruments],
            "rules": [r.to_dict() for r in self.rules.periods],
            "rule_provenance": self.rules.provenance(),
            "source": self.source,
            "actions": [action.to_dict() for action in self.actions],
            "adjustments": [asdict(item) for item in self.adjustments],
            "clock": asdict(self.clock) if self.clock else None,
        }
        return market_digest(payload, self.bars)
