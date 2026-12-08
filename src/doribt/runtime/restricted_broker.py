"""现金账户的日累计买入限制；仅为包含相关规则区间的行情启用。"""

from collections import defaultdict
from datetime import date
from functools import cached_property

from doribt.accounting.orders import Reason
from doribt.kernels.execution import IntArray
from doribt.runtime.broker import Broker, PendingOrder, submission_reason
from doribt.runtime.matching import LEFT


class RestrictedBroker(Broker):
    def _remaining(self, symbol: str, index: int) -> int | None:
        activation_day = self.data.day_index(index)
        session = self.data.sessions[activation_day]
        try:
            limit = self.data.rules.at(symbol, session).rule.daily_buy_limit
        except ValueError:
            # 未上市、退市区间由行情状态阻止成交。
            return None
        if not limit:
            return None
        pending = sum(
            int(item.values[LEFT])
            for item in self.active.values()
            if item.column == self._columns[symbol]
            and item.buying
            and item.activation_day == activation_day
        )
        return limit - self._bought.get((session, symbol), 0) - pending

    def _submission_reason(
        self, symbol: str, quantity: int, position: int, rule: IntArray
    ) -> Reason:
        reason = submission_reason(quantity, position, rule)
        if quantity > 0 and reason == Reason.NONE:
            remaining = self._remaining(symbol, min(self.index + 1, len(self.data.timeline) - 1))
            if remaining is not None and quantity > remaining:
                return Reason.DAILY_BUY_LIMIT
        return reason

    def target_buy_size(self, symbol: str, index: int, requested: int) -> int:
        remaining = self._remaining(symbol, index)
        return requested if remaining is None else max(0, min(requested, remaining))

    def _fill(
        self,
        item: PendingOrder,
        quantity: int,
        price: int,
        commission: int,
        stamp: int,
        transfer: int,
    ) -> None:
        super()._fill(item, quantity, price, commission, stamp, transfer)
        if quantity > 0:
            session = self.data.sessions[self.data.day_index(self.index)]
            self._bought[session, self.data.symbols[item.column]] += quantity

    @cached_property
    def _bought(self) -> defaultdict[tuple[date, str], int]:
        return defaultdict(int)
