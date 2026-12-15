"""日线矩阵与逐行输入共享同一份规范 JSON 和 SHA-256。"""

import hashlib
import json
from collections.abc import Iterator, Sequence
from dataclasses import asdict, fields

from doribt.market.array_bars import DailyBars
from doribt.market.bars import Bar

# 与 JSONEncoder 排序、紧凑分隔的 Bar 格式一致。名称与日期仍由 JSONEncoder 转义。
_ROW = (
    b'{"close":%d,"high":%d,"low":%d,"lower_limit":%b,"open":%d,'
    b'"phase":"continuous","session":%s,"status":%d,"symbol":%s,'
    b'"timestamp":null,"upper_limit":%b,"volume":%d}'
)
_UNLIMITED = _ROW.replace(b"%b", b"null")
_BOUNDED = _ROW.replace(b"%b", b"%d")


def _limit(value: int) -> bytes:
    return str(value).encode() if value else b"null"


def _matrices(bars: DailyBars, encoder: json.JSONEncoder) -> Iterator[bytes]:
    f = bars.matrices()
    names = [encoder.encode(s).encode() for s in bars.symbols]
    days = [encoder.encode(d).encode() for d in bars.sessions]
    width = len(names)
    block = max(1, 4096 // width)
    for start in range(0, len(days), block):
        section = slice(start, start + block)
        dates = days[section]
        sessions = [d for d in dates for _ in range(width)]
        symbols = names * len(dates)
        opening, high, low, close, volume, status = (a[section].ravel().tolist() for a in f[:6])
        if not f.upper_limit[section].any():
            rows = zip(close, high, low, opening, sessions, status, symbols, volume, strict=True)
            yield b",".join(map(_UNLIMITED.__mod__, rows))
            continue
        lo = f.lower_limit[section].ravel().tolist()
        hi = f.upper_limit[section].ravel().tolist()
        if f.upper_limit[section].all():
            bounded = zip(
                close, high, low, lo, opening, sessions, status, symbols, hi, volume, strict=True
            )
            yield b",".join(map(_BOUNDED.__mod__, bounded))
            continue
        lower = map(_limit, lo)
        upper = map(_limit, hi)
        limited = zip(
            close, high, low, lower, opening, sessions, status, symbols, upper, volume, strict=True
        )
        yield b",".join(map(_ROW.__mod__, limited))


def _chunks(bars: Sequence[Bar], encoder: json.JSONEncoder) -> Iterator[bytes]:
    if isinstance(bars, DailyBars):
        yield from _matrices(bars, encoder)
        return
    names = frozenset(field.name for field in fields(Bar))
    for start in range(0, len(bars), 4096):
        # 标准 Bar 只有标量字段。子类或额外属性仍按 dataclass 的声明取值。
        chunk = [
            vars(b) if type(b) is Bar and vars(b).keys() == names else asdict(b)
            for b in bars[start : start + 4096]
        ]
        yield encoder.encode(chunk)[1:-1].encode()


def market_digest(metadata: dict[str, object], bars: Sequence[Bar]) -> str:
    """沿用既有排序与字节格式，避免同时保留整张行情的深拷贝和 JSON。"""
    encoder = json.JSONEncoder(default=str, sort_keys=True, separators=(",", ":"))
    result = hashlib.sha256(b"{")
    for i, key in enumerate(sorted([*metadata, "bars"])):
        if i:
            result.update(b",")
        result.update(encoder.encode(key).encode() + b":")
        if key != "bars":
            result.update(encoder.encode(metadata[key]).encode())
            continue
        result.update(b"[")
        for index, part in enumerate(_chunks(bars, encoder)):
            if index:
                result.update(b",")
            result.update(part)
        result.update(b"]")
    result.update(b"}")
    return result.hexdigest()
