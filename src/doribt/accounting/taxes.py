"""Daily net-share tax lots for the ordinary domestic individual policy.

Sources and modeling dates are documented in docs/corporate-actions.md.
Transaction lots are intentionally not reused: credited bonus shares and sales
can offset in the account's daily net change.
"""

from calendar import monthrange
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date

from doribt.validation import MAX_MONEY

TAX_POLICY = "cn-individual-2015@2026-10-12"


def anniversary(acquired: date, months: int) -> date:
    ordinal = acquired.year * 12 + acquired.month - 1 + months
    year, month = divmod(ordinal, 12)
    month += 1
    return date(year, month, min(acquired.day, monthrange(year, month)[1]))


def dividend_rate(acquired: date, sold: date) -> int:
    if sold < acquired:
        raise ValueError("tax disposal cannot precede acquisition")
    if sold <= anniversary(acquired, 1):
        return 200_000
    if sold <= anniversary(acquired, 12):
        return 100_000
    return 0


def validate_tax_period(session: date) -> None:
    if session < date(2015, 9, 9):
        raise ValueError("dividend tax date is outside the verified individual tax policy")


@dataclass(slots=True)
class TaxLot:
    lot_id: int
    symbol: str
    acquired: date
    quantity: int
    income_micros: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class TaxLotRecord:
    lot_id: int
    symbol: str
    acquired: date
    quantity: int
    income_micros: tuple[tuple[str, int], ...]


@dataclass
class Assessment:
    action_id: str
    symbol: str
    session: date
    amount_units: int
    paid_units: int = 0


@dataclass(frozen=True)
class TaxRecord:
    action_id: str
    symbol: str
    assessed: date
    amount_units: int
    paid_units: int


@dataclass(frozen=True)
class TaxPayment:
    action_id: str
    symbol: str
    session: date
    amount_units: int


class TaxBook:
    def __init__(self, kinds: Mapping[str, str], bse_symbols: frozenset[str] = frozenset()) -> None:
        self.bse_symbols = bse_symbols
        self.kinds = dict(kinds)
        self._live_lots: dict[int, TaxLot] = {}
        self._symbol_lots: dict[str, deque[TaxLot]] = {}
        self._empty_lots: dict[int, TaxLot] = {}
        self._unpaid: list[Assessment] = []
        self._payable = 0
        self.assessments: list[Assessment] = []
        self.payments: list[TaxPayment] = []
        self._next_id = 1
        self._registered: dict[str, int] = {}

    @property
    def lots(self) -> list[TaxLot]:
        return list(self._live_lots.values())

    def reconcile(self, session: date, holdings: Mapping[str, int]) -> None:
        """Reconcile registered end-of-day shares, never individual trade fragments."""
        for symbol, current in holdings.items():
            previous = self._registered.get(symbol, 0)
            change = current - previous
            if change > 0:
                lot = TaxLot(self._next_id, symbol, session, change)
                self._live_lots[lot.lot_id] = lot
                self._symbol_lots.setdefault(symbol, deque()).append(lot)
                self._next_id += 1
            elif change < 0:
                self._dispose(symbol, -change, session)
            self._registered[symbol] = current

    def attach(self, symbol: str, action_id: str, income_micros: int, session: date) -> None:
        if self.kinds[symbol] == "etf":
            return
        validate_tax_period(session)
        if symbol in self.bse_symbols and session > date(2027, 12, 31):
            raise ValueError(f"{symbol}: Beijing dividend record date exceeds 2027-12-31")
        for lot in self._symbol_lots.get(symbol, ()):
            lot.income_micros[action_id] = income_micros

    def _dispose(self, symbol: str, quantity: int, session: date) -> None:
        products: dict[str, int] = {}
        lots = self._symbol_lots.get(symbol, deque())
        for lot in lots:
            if not quantity:
                break
            consumed = min(lot.quantity, quantity)
            if lot.income_micros:
                validate_tax_period(session)
            if session < lot.acquired:
                raise ValueError("tax disposal cannot precede acquisition")
            rate = dividend_rate(lot.acquired, session) if lot.income_micros else 0
            for action_id, income in lot.income_micros.items():
                products[action_id] = products.get(action_id, 0) + consumed * income * rate
            lot.quantity -= consumed
            if lot.quantity == 0:
                self._empty_lots[lot.lot_id] = lot
            quantity -= consumed
        self._discard_empty()
        if quantity:
            raise RuntimeError("tax disposal exceeds registered shares")
        self._assess(products, symbol, session)

    def _discard_empty(self) -> None:
        # 失败途中耗尽的批次也在下一次完整处置后清理，与原账本时机一致。
        for lot in self._empty_lots.values():
            del self._live_lots[lot.lot_id]
            self._symbol_lots[lot.symbol].popleft()
        self._empty_lots.clear()

    def _assess(self, products: Mapping[str, int], symbol: str, session: date) -> None:
        for action_id, product in products.items():
            # 收入为微元、税率为 ppm，按公司行动汇总后舍入到分。
            tax = ((product + 5_000_000_000) // 10_000_000_000) * 100
            if tax > MAX_MONEY:
                raise OverflowError("dividend tax exceeds supported bounds")
            assessment = Assessment(action_id, symbol, session, tax)
            self.assessments.append(assessment)
            if tax:
                self._unpaid.append(assessment)
                self._payable += tax

    @property
    def payable(self) -> int:
        total = self._payable
        if total > MAX_MONEY:
            raise OverflowError("dividend tax payable exceeds supported bounds")
        return total

    def settle(self, session: date, cash: int) -> int:
        for item in self._unpaid:
            if item.session >= session:
                continue
            payment = min(cash, item.amount_units - item.paid_units)
            if payment:
                cash -= payment
                item.paid_units += payment
                self._payable -= payment
                self.payments.append(TaxPayment(item.action_id, item.symbol, session, payment))
        self._unpaid = [item for item in self._unpaid if item.paid_units < item.amount_units]
        return cash

    def records(self) -> tuple[TaxRecord, ...]:
        return tuple(
            TaxRecord(a.action_id, a.symbol, a.session, a.amount_units, a.paid_units)
            for a in self.assessments
        )

    def lot_records(self) -> tuple[TaxLotRecord, ...]:
        return tuple(
            TaxLotRecord(
                lot.lot_id,
                lot.symbol,
                lot.acquired,
                lot.quantity,
                tuple(sorted(lot.income_micros.items())),
            )
            for lot in self._live_lots.values()
        )
