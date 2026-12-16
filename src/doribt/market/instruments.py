"""证券标识和逐 bar 明确记录的交易状态。"""

from dataclasses import dataclass
from enum import IntEnum
from typing import Literal


class TradingStatus(IntEnum):
    """逐日或逐 bar 的证券交易状态，区分正常交易、停牌、未上市和已摘牌。"""

    TRADING = 0
    SUSPENDED = 1
    UNLISTED = 2
    DELISTED = 3


@dataclass(frozen=True, kw_only=True)
class Instrument:
    """声明证券代码和品种。kind 取 stock（股票）或 etf（场内基金）。"""

    symbol: str
    kind: Literal["stock", "etf"]

    def __post_init__(self) -> None:
        if not self.symbol or self.symbol.strip() != self.symbol:
            raise ValueError("symbol must be non-empty without surrounding whitespace")
        if self.kind not in {"stock", "etf"}:
            raise ValueError("baseline instruments must be stock or etf")
