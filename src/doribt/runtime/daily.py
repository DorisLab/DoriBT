"""逐 bar 账户生命周期，逐日与分钟执行器共用。"""

from collections.abc import Callable

import numpy as np

from doribt.accounting.account import Account
from doribt.accounting.costs import Costs
from doribt.accounting.orders import REASONS, Order
from doribt.accounting.rights import RightsBook
from doribt.accounting.views import PositionView
from doribt.kernels.compiled import PreparedData
from doribt.kernels.execution import BUY_STEP, MINIMUM, ORDER_MAXIMUM, SELL_STEP, IntArray, executor
from doribt.kernels.valuation import valuer
from doribt.provenance import RunInfo
from doribt.reporting.result import BacktestResult
from doribt.runtime.context import AccountView, Context
from doribt.runtime.intents import IntentBook


class _Run:
    def __init__(
        self, prepared: PreparedData, initial_cash: int, costs: Costs, backend: str
    ) -> None:
        data = prepared.data
        self.data, self.initial_cash, self.backend = data, initial_cash, backend
        self.compiled, self.costs = prepared.compiled, costs.compile()
        self.kernel = executor(backend)
        self.account = Account(initial_cash, data.symbols)
        self.account.value_kernel = valuer(backend)
        self.book = IntentBook()
        self.rights = RightsBook(data)
        self.orders: list[Order] = []
        self.history = prepared.history
        self.columns = prepared.columns
        self.callback_indices: frozenset[int] | None = None
        days, columns = len(data.timeline), len(data.symbols)
        self.equity, self.cash = np.zeros(days, dtype=np.int64), np.zeros(days, dtype=np.int64)
        self.holdings = np.zeros((days, columns), dtype=np.int64)
        self.sellable = np.zeros((days, columns), dtype=np.int64)
        self.pending_shares = np.zeros((days, columns), dtype=np.int64)
        self.receivable, self.tax_payable = (
            np.zeros(days, dtype=np.int64),
            np.zeros(days, dtype=np.int64),
        )

    def _drive(self, strategy: Callable[[Context], None]) -> None:
        decisions = self.callback_indices
        for index in range(len(self.data.timeline)):
            self._open(index)
            self._close(index)
            if decisions is None or index in decisions:
                self._invoke(strategy, index)

    def _invoke(self, strategy: Callable[[Context], None], index: int) -> None:
        context = self._context(index)
        try:
            strategy(context)
        except Exception as error:
            session = self.data.timeline[index]
            raise RuntimeError(f"strategy failed at close on {session}: {error}") from error
        finally:
            context._active = False

    def execute(self, strategy: Callable[[Context], None], info: RunInfo) -> BacktestResult:
        self._drive(strategy)
        self._finish()
        for array in (
            self.equity,
            self.cash,
            self.holdings,
            self.sellable,
            self.pending_shares,
            self.receivable,
            self.tax_payable,
            self.compiled.closes,
        ):
            array.setflags(write=False)
        return BacktestResult(
            self.data.timeline,
            self.data.symbols,
            self.initial_cash / 10_000,
            self.equity,
            self.cash,
            self.holdings,
            self.sellable,
            tuple(self.orders),
            tuple(item.record() for item in self.book.history),
            self.backend,
            self.data.fingerprint,
            self.pending_shares,
            self.receivable,
            self.tax_payable,
            self.rights.records(),
            tuple(self.rights.events),
            self.rights.tax.records(),
            self.rights.tax.lot_records(),
            tuple(self.rights.tax.payments),
            self.compiled.closes,
            info,
        )

    def _context(self, index: int) -> Context:
        view = AccountView(
            self.account.cash / 10_000,
            int(self.equity[index]) / 10_000,
            PositionView(
                self.columns,
                self.holdings[index],
                self.sellable[index],
                self.pending_shares[index],
                self.compiled.closes[index],
                self._frozen_positions(index),
            ),
            frozen_cash=self._frozen_cash(index) / 10_000,
            dividend_receivable=int(self.receivable[index]) / 10_000,
            tax_payable=int(self.tax_payable[index]) / 10_000,
        )
        return Context(
            self.data,
            index,
            self.history,
            view,
            tuple(self.orders),
            self.book,
            int(self.equity[index]),
            columns=self.columns,
        )

    def _frozen_positions(self, index: int) -> IntArray | None:
        return None

    def _frozen_cash(self, index: int) -> int:
        return 0

    def _finish(self) -> None:
        self.book.finish(self.data.sessions[-1])

    def _open(self, index: int) -> None:
        self.rights.start(index, self.account, self.book)
        positions, sellable = self.account.quantities(), self.account.quantities(index)
        positions = positions + self.rights.pending_shares()
        if np.any(positions > 1_000_000_000):
            raise OverflowError("economic share quantity exceeds supported bounds")
        requests = np.zeros(len(self.data.symbols), dtype=np.int64)
        for column, symbol in enumerate(self.data.symbols):
            if intent := self.book.pending.get(symbol):
                requests[column] = intent.quantity
                if intent.kind == "target":
                    requests[column] = self._target_request(
                        index, column, intent.quantity - int(positions[column])
                    )
                if not requests[column]:
                    intent.finish(self.data.sessions[index], "fulfilled")
                    del self.book.pending[symbol]
        cash, rows = self.kernel(
            self.account.cash,
            positions,
            sellable,
            requests,
            self.compiled.market[index],
            self.costs,
            self.rights.tax.payable,
        )
        # Record in actual execution order so replay uses sale proceeds for later buys.
        columns = sorted(range(len(requests)), key=lambda column: (requests[column] > 0, column))
        for column in columns:
            if requests[column]:
                self._record(index, column, int(requests[column]), rows[column])
        self.account.cash = self.rights.tax.settle(self.data.sessions[index], cash)

    def _record(self, index: int, column: int, requested: int, row: IntArray) -> None:
        symbol, session = self.data.symbols[column], self.data.sessions[index]
        intent = self.book.pending[symbol]
        fill, price, commission, stamp, transfer, reason = map(int, row)
        order = Order(
            len(self.orders) + 1,
            intent.intent_id,
            session,
            symbol,
            requested,
            fill,
            price,
            commission,
            stamp,
            transfer,
            REASONS[reason],
        )
        self.orders.append(order)
        self.account.apply(order, index, int(self.compiled.settlement[index, column]))
        completed = intent.kind == "order" or (
            int(self.account.quantities()[column] + self.rights.pending_shares()[column])
            == intent.quantity
        )
        if fill == requested and completed:
            intent.finish(session, "fulfilled")
        elif order.reason.value == "invalid_quantity":
            intent.finish(session, "rejected", order.reason.value)
        elif intent.kind == "order":
            intent.finish(session, "expired", order.reason.value)
        if intent.status != "active":
            del self.book.pending[symbol]

    def _target_request(self, index: int, column: int, quantity: int) -> int:
        rule = self.compiled.market[index, column]
        maximum = int(rule[ORDER_MAXIMUM])
        # Inactive rows have no rule; retain the request for an explicit market rejection.
        if not maximum or abs(quantity) <= maximum:
            return quantity
        if quantity < 0:
            return -(maximum // int(rule[SELL_STEP]) * int(rule[SELL_STEP]))
        minimum, step = int(rule[MINIMUM]), int(rule[BUY_STEP])
        size = minimum + (maximum - minimum) // step * step
        remainder = quantity - size
        if 0 < remainder < minimum:
            size -= (minimum - remainder + step - 1) // step * step
        # Preserve the original invalid request if no legal first child fits.
        return size if size >= minimum else quantity

    def _close(self, index: int) -> None:
        self.rights.close(index, self.account)
        self.pending_shares[index] = self.rights.pending_shares()
        self.receivable[index], self.tax_payable[index] = (
            self.rights.receivable,
            self.rights.tax.payable,
        )
        self.equity[index] = self.account.value(
            self.compiled.closes[index],
            self.pending_shares[index],
            int(self.receivable[index]),
            int(self.tax_payable[index]),
        )
        self.cash[index] = self.account.cash
        self.holdings[index] = self.account.quantities()
        self.sellable[index] = self.account.quantities(index)
