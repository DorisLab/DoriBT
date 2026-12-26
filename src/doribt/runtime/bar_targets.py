"""将持续持仓目标拆成当日子单，由同一个撮合账户管理。"""

from datetime import date

from doribt.kernels.execution import OPEN, TICK, IntArray
from doribt.kernels.target_orders import child_quantity, submission_rule
from doribt.runtime.broker import Broker
from doribt.runtime.intents import IntentBook
from doribt.runtime.sizing import weight_quantity


class BarIntentBook(IntentBook):
    def __init__(self, broker: Broker) -> None:
        super().__init__()
        self.broker = broker
        self.children: dict[int, int] = {}

    def _cancel_child(self, intent_id: int) -> None:
        order_id = self.children.pop(intent_id, 0)
        if order_id in self.broker.active:
            self.broker.cancel(order_id)

    def place(self, session: date, symbol: str, kind: str, quantity: int) -> int:
        if old := self.pending.get(symbol):
            self._cancel_child(old.intent_id)
        return super().place(session, symbol, kind, quantity)

    def cancel(self, session: date, intent_id: int) -> None:
        super().cancel(session, intent_id)
        self._cancel_child(intent_id)

    def exposed(self, symbol: str) -> bool:
        if super().exposed(symbol):
            return True
        column = self.broker._columns[symbol]
        return any(item.column == column for item in self.broker.active.values())

    def settle_filled(self, index: int, pending_shares: IntArray) -> None:
        """成交后的持仓已达目标时，收盘决策应看到完成而非仍可撤销。"""
        broker = self.broker
        positions = broker.account.numeric_state().totals
        session = broker.data.sessions[broker.data.day_index(index)]
        for symbol, intent in tuple(self.pending.items()):
            column = broker._columns[symbol]
            if intent.quantity == positions[column] + pending_shares[column]:
                self._cancel_child(intent.intent_id)
                intent.finish(session, "fulfilled")
                del self.pending[symbol]

    def resolve_weights(self, index: int, pending_shares: IntArray, equity: int) -> None:
        """同一开盘、成交前统一定量；后续部分成交沿用已确定的股数。"""
        broker, data = self.broker, self.broker.data
        positions = broker.account.quantities()
        session = data.sessions[data.day_index(index)]
        for symbol, intent in self.pending.items():
            if intent.sized:
                continue
            column = broker._columns[symbol]
            weight = intent.weight_ppm
            assert weight is not None
            intent.quantity = (
                0
                if not weight
                else weight_quantity(
                    equity,
                    weight,
                    int(broker.compiled.market[index, column, OPEN]),
                    int(positions[column]) + int(pending_shares[column]),
                    data.rules.at(symbol, session).rule,
                )
            )
            intent.sized_at = data.timeline[index]

    def sync(self, index: int, pending_shares: IntArray) -> None:
        broker, data = self.broker, self.broker.data
        broker.index = index - 1
        positions = broker.account.quantities()
        for symbol, intent in tuple(self.pending.items()):
            column = broker._columns[symbol]
            difference = intent.quantity - int(positions[column]) - int(pending_shares[column])
            if not difference:
                self._cancel_child(intent.intent_id)
                intent.finish(data.sessions[data.day_index(index)], "fulfilled")
                del self.pending[symbol]
            elif self.children.get(intent.intent_id) not in broker.active:
                self._issue(index, column, intent.intent_id, difference)
        broker.index = index

    def _issue(self, index: int, column: int, intent_id: int, difference: int) -> None:
        broker = self.broker
        previous = self.children.get(intent_id)
        # 当日子单被拒或过期后，持续目标等到下一交易日再试，避免每分钟重复提交。
        if previous is not None:
            order = broker.order_state(previous)
            if (
                order.status != "filled"
                and order.session == broker.data.sessions[broker.data.day_index(index)]
            ):
                return
        execution_sizing = self.pending[broker.data.symbols[column]].sizing == "execution"
        rule = submission_rule(broker.compiled.market, index, column, execution_sizing)
        if not rule[TICK]:
            return  # 未上市／退市没有有效申报规则，保留意图，不生成子单。
        symbol = broker.data.symbols[column]
        available = (
            broker.target_buy_size(symbol, index, difference) if difference > 0 else difference
        )
        difference = child_quantity(difference, rule, available)
        if not difference:
            self.pending[symbol].reason = "target_below_minimum"
            return
        self.children[intent_id] = broker.submit(
            broker.data.symbols[column],
            difference,
            "day",
            intent_id=intent_id,
            sizing_index=index if execution_sizing else None,
        )
