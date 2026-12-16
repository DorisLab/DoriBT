"""公司行动的原始事实。账户层负责应用这些事实并计算税费。"""

from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Literal

from doribt.validation import MAX_MONEY, DateLike, Number, day, integer


@dataclass(frozen=True, kw_only=True)
class CorporateAction:
    """带来源和日期的公司行动事实，描述分配、配股、合并或退市等事件。"""

    action_id: str
    symbol: str
    kind: Literal["distribution", "rights_issue", "merger", "delisting"]
    announced: DateLike
    record_date: DateLike
    ex_date: DateLike
    source: str
    cash_per_share: Number = 0
    bonus_per_share: Number = 0
    pay_date: DateLike | None = None
    share_listing_date: DateLike | None = None
    share_credit_date: DateLike | None = None
    taxable_bonus_amount_per_share: Number | None = None
    successor: str | None = None
    exchange_ratio: Number = 0
    registration_date: DateLike | None = None

    def to_dict(self) -> dict[str, object]:
        """导出公司行动字段，未指定继承证券时省略换股相关字段。"""
        payload = asdict(self)
        if self.successor is None:
            for field in ("successor", "exchange_ratio", "registration_date"):
                del payload[field]
        return payload

    def __post_init__(self) -> None:
        for field in ("action_id", "symbol", "source"):
            value = getattr(self, field)
            if not value or value.strip() != value:
                raise ValueError(f"{field} must be non-empty without surrounding whitespace")
        if self.kind not in {"distribution", "rights_issue", "merger", "delisting"}:
            raise ValueError("unknown corporate-action kind")
        for field in ("announced", "record_date", "ex_date"):
            object.__setattr__(self, field, day(getattr(self, field)))
        if not day(self.announced) <= day(self.record_date) < day(self.ex_date):
            raise ValueError("action dates require announced <= record_date < ex_date")
        cash = integer(self.cash_per_share, 1_000_000, "cash_per_share", 0, MAX_MONEY)
        bonus = integer(self.bonus_per_share, 1_000_000, "bonus_per_share", 0, 100_000_000)
        object.__setattr__(self, "cash_per_share", Decimal(cash) / 1_000_000)
        object.__setattr__(self, "bonus_per_share", Decimal(bonus) / 1_000_000)
        self._validate_settlement(cash, bonus)
        self._validate_bonus_tax(bonus)
        self._validate_exchange()

    def _validate_exchange(self) -> None:
        ratio = integer(self.exchange_ratio, 1_000_000, "exchange_ratio", 0, 100_000_000)
        object.__setattr__(self, "exchange_ratio", Decimal(ratio) / 1_000_000)
        if self.successor is None:
            if ratio or self.registration_date is not None:
                raise ValueError("exchange terms require a successor")
            return
        if (
            self.kind != "merger"
            or not self.successor.strip()
            or self.successor == self.symbol
            or not ratio
        ):
            raise ValueError(
                "stock merger requires a distinct successor and positive exchange ratio"
            )
        if self.registration_date is None or self.share_credit_date is None:
            raise ValueError("stock merger requires registration and credit dates")
        registered = day(self.registration_date)
        if not day(self.ex_date) <= registered <= day(self.share_credit_date):
            raise ValueError("expected delisting <= registration <= account credit")
        object.__setattr__(self, "registration_date", registered)

    def _validate_settlement(self, cash: int, bonus: int) -> None:
        if self.kind == "distribution" and not (cash or bonus):
            raise ValueError("distribution requires cash or bonus shares")
        if self.kind != "distribution" and (cash or bonus):
            raise ValueError("cash and bonus fields belong to distributions")
        for field, required in (
            ("pay_date", bool(cash)),
            ("share_listing_date", bool(bonus) or self.successor is not None),
            ("share_credit_date", bool(bonus) or self.successor is not None),
        ):
            raw = getattr(self, field)
            if (raw is not None) != required:
                raise ValueError(f"{field} is required exactly when its entitlement is positive")
            if raw is not None:
                when = day(raw)
                if when < day(self.ex_date):
                    raise ValueError(f"{field} must not precede ex_date")
                object.__setattr__(self, field, when)
        if self.share_credit_date is not None and self.share_listing_date is not None:
            if day(self.share_credit_date) > day(self.share_listing_date):
                raise ValueError("share_credit_date must not follow share_listing_date")

    def _validate_bonus_tax(self, bonus: int) -> None:
        if self.taxable_bonus_amount_per_share is not None:
            value = integer(
                self.taxable_bonus_amount_per_share,
                1_000_000,
                "taxable_bonus_amount_per_share",
                0,
                MAX_MONEY,
            )
            if value and not bonus:
                raise ValueError("taxable bonus amount requires bonus shares")
            object.__setattr__(self, "taxable_bonus_amount_per_share", Decimal(value) / 1_000_000)
