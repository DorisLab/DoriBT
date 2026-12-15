"""从数组导入日线与逐行输入遵循相同的精度、状态、历史规则及指纹契约。"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pytest
from market_fixtures import INSTRUMENTS, SESSIONS, inactive, market, records, rule, rules

from doribt import Instrument, MarketData, RuleBook, TradingStatus
from doribt.market.array_bars import DailyBars
from doribt.market.bars import optional_price
from doribt.market.clock import MinuteClock
from doribt.validation import MAX_PRICE, integer

PRICES = ("open", "high", "low", "close")
LIMITS = ("upper_limit", "lower_limit")


def inputs():
    return dict(
        calendar=SESSIONS,
        instruments=INSTRUMENTS,
        source="fixture",
        rules=rules(),
        open=np.full((3, 2), 10),
        high=np.full((3, 2), 11.0),
        low=np.full((3, 2), 9.5),
        close=np.full((3, 2), 10.5),
        volume=np.full((3, 2), 10000, dtype=np.uint16),
        upper_limit=np.full((3, 2), 12),
        lower_limit=np.full((3, 2), 8),
        status=TradingStatus.TRADING,
    )


def load(**overrides):
    return MarketData.from_arrays(**(inputs() | overrides))


def test_identical_rows_slices_source_and_immutable_copy():
    raw = inputs()
    data = MarketData.from_arrays(**raw)
    for a in raw.values():
        if isinstance(a, np.ndarray):
            a[:] = 99
    old = market()
    assert old == data and data == old
    assert hash(old) == hash(data)
    assert isinstance(old.bars, tuple) and isinstance(data.bars, DailyBars)
    assert len(data.bars) == 6
    assert tuple(data.bars) == old.bars
    assert data.bars[-1] == old.bars[-1]
    assert data.bars[::-2] == old.bars[::-2]
    for i in (-7, 6):
        with pytest.raises(IndexError):
            _ = data.bars[i]
    assert data.fingerprint == old.fingerprint == load(status="TRADING").fingerprint
    for a in data.bars.matrices():
        assert not a.flags.writeable
        with pytest.raises(ValueError):
            a.setflags(write=True)
    for key in PRICES:
        actual = data.prices(key, as_of=SESSIONS[1])
        np.testing.assert_array_equal(actual, old.prices(key)[:2])
        assert not actual.flags.writeable
    assert load(source="other").fingerprint != old.fingerprint
    assert replace(data, bars=data.bars[:]) == data


@pytest.mark.parametrize("field", [*PRICES, *LIMITS, "volume", "status"])
def test_requires_explicit_full_matrix(field):
    for a in (np.zeros((2, 3)), np.zeros(6), np.zeros((3, 1)), np.zeros((3, 2, 1))):
        with pytest.raises(ValueError, match=field):
            load(**{field: a})
    with pytest.raises(TypeError, match=field):
        load(**{field: np.ma.masked_all((3, 2))})
    with pytest.raises(TypeError, match="unmasked"):
        load(**{field: [[10, 10]] * 3})


@pytest.mark.parametrize("dtype", [np.bool_, np.complex128, object, "U3", "timedelta64[D]"])
def test_no_coercing_unknown_price_types(dtype):
    with pytest.raises(TypeError, match="numeric"):
        load(open=np.full((3, 2), 1, dtype=dtype))


@pytest.mark.parametrize(
    "bad",
    [
        np.nan,
        np.inf,
        -np.inf,
        0.0,
        -1,
        0.00001,
        1_000_001,
        10.000000000000002,
        np.uint64(2**64 - 1),
    ],
)
def test_reject_bad_prices_before_cast(bad):
    for name in (*PRICES, *LIMITS):
        with np.errstate(all="raise"), pytest.raises(ValueError):
            load(**{name: np.full((3, 2), bad)})


@pytest.mark.parametrize("bad", [np.nan, np.inf, -1, 0.01, 1e12 + 1, np.uint64(2**64 - 1), True])
def test_reject_invalid_volume(bad):
    with np.errstate(all="raise"), pytest.raises((ValueError, TypeError)):
        load(volume=np.full((3, 2), bad))


def test_valid_price_edges_and_volume():
    raw = inputs()
    raw["rules"] = RuleBook(
        tuple(replace(p, rule=rule(price_tick=".0001")) for p in rules().periods)
    )
    low = np.full((3, 2), 0.0001)
    high = np.full((3, 2), 1_000_000, dtype=np.uint64)
    data = MarketData.from_arrays(
        **(
            raw
            | dict(
                low=low, high=high, volume=np.full((3, 2), 1e12), lower_limit=low, upper_limit=high
            )
        )
    )
    bar = data.bars[0]
    assert (bar.low, bar.high, bar.volume) == (1, 10_000_000_000, 1_000_000_000_000)


@pytest.mark.parametrize(
    "dtype", [np.float16, np.float32, np.float64, ">f8", "<f8", ">i8", np.int8]
)
def test_price_precision_and_noncontiguous(dtype):
    opening = np.full((3, 4), 10, dtype=dtype)[:, ::2]
    if opening.dtype.itemsize > 2 and opening.dtype.kind == "f":
        opening[1, 1] = 10.01
    data = load(open=opening, volume=np.asfortranarray(np.full((3, 2), 10000.0)))
    raw = records()
    raw[3]["open"] = opening[1, 1]
    assert data.fingerprint == market(raw).fingerprint
    if opening.dtype == np.float16:
        # 10 上方最接近的半精度值在短十进制格式中为 10.01，逐行解析同样接受。
        opening[0, 0] = np.nextafter(np.float16(10), np.float16(11))
        raw[0]["open"] = opening[0, 0]
        assert load(open=opening).fingerprint == market(raw).fingerprint
    elif opening.dtype.kind == "f":
        opening[0, 0] = np.nextafter(dtype(10), dtype(11)) if not isinstance(dtype, str) else 10.001
        with pytest.raises(ValueError):
            load(open=opening)


def test_row_prices_round_trip_decimal_oracle():
    rng = np.random.default_rng(131)
    for unit in [1, 100000, MAX_PRICE, *rng.integers(1, MAX_PRICE, size=300).tolist()]:
        x = unit / 10000
        for value in (x, np.float64(x), str(x), Decimal(str(x))):
            assert (
                optional_price(value, "price")
                == integer(value, 10000, "price", 1, MAX_PRICE)
                == unit
            )
        for near in (np.nextafter(x, 0), np.nextafter(x, np.inf)):
            with pytest.raises(ValueError):
                optional_price(near, "price")


@pytest.mark.parametrize(
    ("field", "bad", "reason"),
    [
        ("high", 10, "OHLC range"),
        ("low", 10.1, "OHLC range"),
        ("open", 10.001, "off tick"),
        ("lower_limit", 9.95, "outside"),
        ("upper_limit", 10.5, "outside"),
        ("upper_limit", 12.001, "off tick"),
        ("upper_limit", np.nan, "both"),
        ("status", 1, "zero volume"),
        ("status", 2, "empty prices"),
        ("status", 3, "empty prices"),
        ("status", 4, "status"),
        ("status", -1, "status"),
        ("status", 0.0, "status"),
        ("status", True, "status"),
        ("status", np.uint64(2**64 - 1), "status"),
    ],
)
def test_reject_row_inconsistencies(field, bad, reason):
    with pytest.raises(ValueError, match=reason):
        load(**{field: np.full((3, 2), bad)})


def test_missing_fields_and_rules_remain_errors():
    for field in ("status", *LIMITS):
        args = inputs()
        del args[field]
        with pytest.raises(TypeError, match=field):
            MarketData.from_arrays(**args)
    with pytest.raises(ValueError, match="both"):
        load(upper_limit=None)
    with pytest.raises(ValueError, match="unknown"):
        load(status="unknown")
    with pytest.raises(ValueError, match="increasing"):
        load(calendar=list(reversed(SESSIONS)))
    with pytest.raises(ValueError, match="non-empty"):
        load(instruments=[])
    with pytest.raises(ValueError, match="unique"):
        load(instruments=[INSTRUMENTS[0]] * 2)
    with pytest.raises(ValueError, match="description"):
        load(source="")
    with pytest.raises(ValueError, match="missing historical rule.*B"):
        load(rules=RuleBook(rules().periods[:1]))
    with pytest.raises(ValueError, match="instrument kind"):
        load(
            rules=RuleBook(
                tuple(replace(p, rule=rule(instrument_kind="etf")) for p in rules().periods)
            )
        )


def test_replacement_preserves_alignment_and_rechecks_new_rules():
    data = load()
    with pytest.raises(ValueError, match="symbol order"):
        replace(data, instruments=data.instruments[::-1])
    with pytest.raises(ValueError, match="calendar"):
        replace(data, sessions=data.sessions[:2])
    with pytest.raises(ValueError, match="cannot be mixed"):
        replace(data, clock=MinuteClock.build(data.sessions, "5min"))
    periods = rules().periods
    with pytest.raises(ValueError, match="off tick"):
        replace(data, rules=RuleBook((replace(periods[0], rule=rule(price_tick="1")), periods[1])))
    assert load() != load(source="other")


def test_unlisted_and_delisted_pairwise_limits_and_suspension():
    rows = records()
    rows[0] = inactive(rows[0], "unlisted")
    rows[1].update(status="suspended", volume=0)
    rows[3].update(upper_limit=None, lower_limit=None)
    rows[-1] = inactive(rows[-1], "delisted")
    args = inputs()
    for key in (*PRICES, *LIMITS, "volume"):
        args[key] = np.array([r[key] for r in rows], dtype=float).reshape(3, 2)
    args["status"] = np.array([[2, 1], [0, 0], [0, 3]], dtype=np.int8)
    a, b = rules().periods
    args["rules"] = RuleBook((replace(a, start=SESSIONS[1]), replace(b, end=SESSIONS[1])))
    data = MarketData.from_arrays(**args)
    old = market(rows, rules=args["rules"])
    assert data.fingerprint == old.fingerprint
    np.testing.assert_array_equal(data.prices("close"), old.prices("close"))
    for key in PRICES:
        wrong = args[key].copy()
        wrong[0, 0] = 1
        with pytest.raises(ValueError, match="empty prices"):
            MarketData.from_arrays(**(args | {key: wrong}))
    for field in LIMITS:
        args[field][0, 0] = 10
    with pytest.raises(ValueError, match="inactive rows"):
        MarketData.from_arrays(**args)


@pytest.mark.parametrize(("code", "reason"), [(3, "reappears"), (2, "becomes unlisted")])
def test_lifecycle(code, reason):
    status = np.zeros((3, 2), dtype=np.uint8)
    status[1, 0] = code
    with pytest.raises(ValueError, match=reason):
        load(status=status)


def test_digest_for_escaped_strings_multi_chunk_and_dynamic_bounds():
    n = 2100
    dates = [date(2000, 1, 1) + timedelta(days=i) for i in range(n)]
    symbols = ('甲"证券𠀀', "B\\\nX")
    instruments = tuple(Instrument(symbol=s, kind="stock") for s in symbols)
    periods = tuple(
        replace(rules().periods[0], symbol=s, start=dates[0], end=dates[-1]) for s in symbols
    )
    limits = np.full((n, 2), np.nan)
    limits[-1] = 12.34
    matrix = np.full((n, 2), 10.15)
    data = load(
        calendar=dates,
        instruments=instruments,
        rules=RuleBook(periods),
        open=matrix,
        high=matrix,
        low=matrix,
        close=matrix,
        volume=np.full((n, 2), 1234),
        upper_limit=limits,
        lower_limit=limits - 3,
    )
    rows = replace(data, bars=tuple(data.bars))
    assert data == rows and data.fingerprint == rows.fingerprint
    assert replace(data, source="新").fingerprint != rows.fingerprint
    matrix[-1, -1] += 0.01
    assert data.bars[-1].close == 101500


def test_thousands_of_price_units_across_rule_and_limit_ranges():
    """小数位、列顺序、异步上市和不同限价组合一起对照逐行入口。"""
    n = 650
    rng = np.random.default_rng(712)
    dates = [date(2021, 10, 1) + timedelta(days=i) for i in range(n)]
    names = ("Z", "B", "A", "D")
    periods = tuple(
        replace(
            rules().periods[0],
            symbol=s,
            start=dates[0],
            end=dates[-1],
            rule=rule(price_tick=".0001"),
        )
        for s in names
    )
    units = rng.integers(10000, MAX_PRICE - 20, size=(n, len(names)))
    volume = rng.integers(0, 10**12 + 1, size=units.shape)
    status = rng.integers(0, 2, size=units.shape, dtype=np.int8)
    status[:6, 0] = TradingStatus.UNLISTED
    status[-30:, 1] = TradingStatus.DELISTED
    volume[status != 0] = 0
    prices = [np.where(status > 1, np.nan, (units + i) / 10000) for i in [0, 6, -5, 2]]
    limited = (status <= 1) & (rng.random(units.shape) < 0.5)
    upper = np.where(limited, (units + 10) / 10000, np.nan)
    lower = np.where(limited, (units - 10) / 10000, np.nan)
    data = load(
        calendar=dates,
        instruments=[Instrument(symbol=s, kind="stock") for s in names],
        rules=RuleBook(periods),
        open=prices[0],
        high=prices[1],
        low=prices[2],
        close=prices[3],
        volume=volume,
        status=status,
        upper_limit=upper,
        lower_limit=lower,
    )
    rows = []
    for i, d in enumerate(dates):
        for j, s in enumerate(names):
            x = dict(
                session=d,
                symbol=s,
                status=TradingStatus(status[i, j]).name,
                volume=int(volume[i, j]),
            )
            for key, field in zip((*PRICES, *LIMITS), (*prices, upper, lower), strict=True):
                x[key] = None if np.isnan(field[i, j]) else field[i, j]
            rows.append(x)
    old = MarketData.from_records(
        reversed(rows),
        calendar=dates,
        instruments=data.instruments,
        rules=data.rules,
        source=data.source,
    )
    assert old.bars == data.bars and data.fingerprint == old.fingerprint
    assert data.fingerprint == replace(data, bars=tuple(data.bars)).fingerprint
    close = prices[-1]
    close[-1, 0] = np.nextafter(close[-1, 0], 0)
    with pytest.raises(ValueError, match="precision"):
        load(
            calendar=dates,
            instruments=data.instruments,
            rules=data.rules,
            open=prices[0],
            high=prices[1],
            low=prices[2],
            close=close,
            volume=volume,
            status=status,
            upper_limit=upper,
            lower_limit=lower,
        )
