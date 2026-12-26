"""为预计算目标跳过状态稳定的区间，沿用逐 bar 撮合和权益登记逻辑。"""

from bisect import bisect_left
from collections.abc import Callable, Mapping
from typing import cast

import numpy as np
from numpy.typing import NDArray

from doribt.accounting.costs import Costs
from doribt.kernels.compiled import PreparedData
from doribt.kernels.execution import STATUS
from doribt.kernels.segments import scanner, value_span
from doribt.runtime.bar_runtime import BarRun
from doribt.runtime.context import Context
from doribt.runtime.slippage import BarExecution
from doribt.runtime.targets import PositionTargets, WeightTargets
from doribt.validation import day


class ScheduledRun(BarRun):
    def __init__(
        self,
        prepared: PreparedData,
        initial_cash: int,
        costs: Costs,
        backend: str,
        execution: BarExecution,
        targets: PositionTargets | WeightTargets,
    ) -> None:
        super().__init__(prepared, initial_cash, costs, backend, execution)
        self.precomputed_targets = targets
        self.scan = scanner(backend)
        self.intrabar = prepared.intrabar
        self.decisions = np.zeros(len(self.data.timeline), dtype=np.bool_)
        self.decisions[0] = True
        values = targets._values
        self.decisions[1:] = np.any(values[1:] != values[:-1], axis=1)
        if isinstance(targets, WeightTargets):
            self.decisions |= targets._forced
        boundaries = self.decisions.copy()
        if self.data.clock is None:
            self.boundaries = self._daily_boundaries(boundaries)
            return
        days = np.asarray(self.data.clock.day_indices)
        boundaries[1:] |= days[1:] != days[:-1]
        boundaries[:-1] |= days[1:] != days[:-1]
        # 非活跃行没有编译后的规则，提交委托时又会读取前一行。
        # 状态切换当根 bar 和下一根 bar 都必须逐根处理。
        statuses = self.compiled.market[:, :, STATUS]
        transitions = np.any(statuses[1:] != statuses[:-1], axis=1)
        boundaries[1:] |= transitions
        boundaries[2:] |= transitions[:-1]
        boundaries[-1] = True
        self.boundaries = np.flatnonzero(boundaries)

    def _daily_boundaries(self, boundaries: NDArray[np.bool_]) -> NDArray[np.intp]:
        # 非交易日到账按下一输入日处理。登记、除权、登记证明、上市均须逐日进入账本。
        for action in self.data.actions:
            for when in (
                action.record_date,
                action.ex_date,
                action.pay_date,
                action.registration_date,
                action.share_credit_date,
                action.share_listing_date,
            ):
                if when is not None:
                    index = bisect_left(self.data.sessions, day(when))
                    if index < len(boundaries):
                        boundaries[index] = True
        boundaries[-1] = True
        return np.flatnonzero(boundaries)

    def _drive(self, strategy: Callable[[Context], None]) -> None:
        index, count = 0, len(self.data.timeline)
        while index < count:
            previous_fills = self.broker.fill_count
            self._open(index)
            self._close(index)
            if self.decisions[index]:
                self._invoke_targets(strategy, index)
            changed = self.decisions[index] or previous_fills != self.broker.fill_count
            index = index + 1 if changed else self._skip(index)

    def _invoke_targets(self, strategy: Callable[[Context], None], index: int) -> None:
        targets = self.precomputed_targets
        if type(targets) is not PositionTargets:
            self._invoke(strategy, index)
            return
        try:
            self._place_positions(targets, index)
        except Exception as error:
            session = self.data.timeline[index]
            raise RuntimeError(f"strategy failed at close on {session}: {error}") from error

    def _place_positions(self, targets: PositionTargets, index: int) -> None:
        # 精确内置类型已在构造和 run 入口验证；只提交发生变化的目标。
        session = self.data.sessions[self.data.day_index(index)]
        quantities = cast(Mapping[str, tuple[int, ...]], targets.quantities)
        for symbol, series in quantities.items():
            if index == 0 or series[index] != series[index - 1]:
                self.book.place(session, symbol, "target", int(series[index]))

    def _can_scan(self, index: int) -> bool:
        """需要实现目标或提交子单的 bar 必须交给常规撮合处理。"""
        if not self.book.pending:
            return True
        quantities = self.holdings[index] + self.pending_shares[index]
        for symbol, intent in self.book.pending.items():
            column = self.columns[symbol]
            if quantities[column] == intent.quantity:
                return False
            child = self.targets.children.get(intent.intent_id)
            if child in self.broker.active:
                continue
            if intent.reason == "target_below_minimum":
                continue  # 同一交易日内适用的规则保持不变。
            if child is None:
                return False
            order = self.broker.order_state(child)
            if (
                order.status == "filled"
                or order.session != self.data.sessions[self.data.day_index(index)]
            ):
                return False
        return True

    def _skip(self, index: int) -> int:
        start = index + 1
        if self.data.clock is None:
            return self._skip_daily(index)
        if start == len(self.data.timeline) or not self._can_scan(index):
            return start
        stop = int(self.boundaries[np.searchsorted(self.boundaries, start)])
        if stop <= start:
            return start
        if not self.broker.active:
            # 日内没有待撮合的委托，交收和权益边界均已排除，只需更新估值。
            self._copy_span(start, stop, index)
            return stop
        active = tuple(self.broker.active.values())
        columns = np.array([item.column for item in active], dtype=np.int64)
        states = np.array(
            [self.broker.match_state(item) for item in active], dtype=np.int64
        ).reshape(-1, 6)
        end = self.scan(
            start,
            stop,
            columns,
            states,
            self.compiled.market,
            self.intrabar,
            self.costs,
            self.broker.config,
        )
        if end > start:
            # 即使没有成交，也要保留最终原因、时间戳和冻结量。
            self._open(end - 1)
            self._close(end - 1)
            self._copy_span(start, end, end - 1)
        return end

    def _skip_daily(self, index: int) -> int:
        start = index + 1
        if self.book.pending or self.broker.active or self.tax_payable[index]:
            return start
        if start >= len(self.data.timeline):
            return start
        stop = int(self.boundaries[np.searchsorted(self.boundaries, start)])
        if stop - start < 4 or not np.array_equal(self.holdings[index], self.sellable[index]):
            return start
        # 没有未交收批次、待扣税或委托，事件前只有估值会变动。
        self._copy_span(start, stop, index)
        return stop

    def _copy_span(self, start: int, end: int, source: int) -> None:
        for array in (
            self.cash,
            self.holdings,
            self.sellable,
            self.pending_shares,
            self.receivable,
            self.tax_payable,
            self.reserved_cash,
            self.reserved_shares,
        ):
            array[start:end] = array[source]
        self.equity[start:end] = value_span(
            self.compiled.closes[start:end],
            self.holdings[source] + self.pending_shares[source],
            int(self.cash[source] + self.receivable[source] - self.tax_payable[source]),
        )
