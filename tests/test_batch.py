"""批次共享输入、独立建账、迭代边界与行情摘要的兼容性。"""

import hashlib
import json
from dataclasses import asdict, fields, replace
from unittest.mock import patch

import numpy as np
import pytest
from corporate_fixtures import distribution, market_with_actions
from engine_fixtures import data_for
from minute_fixtures import minute_data

from doribt import Backtest, Costs, PositionTargets, RunConfig, WeightTargets
from doribt.kernels import compiled
from doribt.provenance import _code_hashes


def test_source_digest_uses_posix_keys_and_reads_content_every_time(tmp_path):
    for path in ("root.py", "行情/子目录/模块.py", "kernels/x.c", "x.pyd", "__pycache__/y.py"):
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(path.encode())
    expected = {
        path: hashlib.sha256(path.encode()).hexdigest()
        for path in ("root.py", "行情/子目录/模块.py", "kernels/x.c")
    }
    assert _code_hashes(tmp_path) == expected
    # 同一进程内的等长改写也须重新读取。子目录和文件重命名都会反映到相对路径。
    (tmp_path / "root.py").write_bytes(b"next.py")
    expected["root.py"] = hashlib.sha256(b"next.py").hexdigest()
    (tmp_path / "kernels/x.c").unlink()
    del expected["kernels/x.c"]
    (tmp_path / "行情").rename(tmp_path / "重命名")
    expected["重命名/子目录/模块.py"] = expected.pop("行情/子目录/模块.py")
    assert _code_hashes(tmp_path) == expected


def cases(data):
    length = len(data.timeline)
    quantity = PositionTargets(sessions=data.timeline, quantities={"A": [300] * length})
    return {
        "仓位": quantity,
        "权重": WeightTargets(
            sessions=data.timeline,
            weights={"A": [0.6] * length},
            rebalance_on=[data.timeline[-1]],
            sizing="execution",
        ),
        "空仓": PositionTargets(sessions=data.timeline, quantities={}),
        "同仓位": quantity,
    }


def assert_batch(engine, targets, workers):
    with patch("doribt.provenance._code_hashes", wraps=_code_hashes) as identities:
        outcomes = engine.run_many(targets, workers=workers)
        assert identities.call_count == 1
    assert list(outcomes) == list(targets)
    assert outcomes["空仓"].fills == ()
    assert not outcomes["空仓"].holdings.any()
    for name, trial in outcomes.items():
        reference = engine.run(targets[name])
        for field in fields(trial):
            if field.name != "run_info":
                left, right = getattr(trial, field.name), getattr(reference, field.name)
                if isinstance(left, np.ndarray):
                    np.testing.assert_array_equal(left, right, err_msg=field.name)
                    assert not left.flags.writeable
                else:
                    assert left == right, field.name
        info = trial.run_info.to_dict()
        assert info.pop("batch") == {"name": name, "workers": workers, "count": len(targets)}
        assert info == reference.run_info.to_dict()
    a, b = outcomes["仓位"], outcomes["同仓位"]
    for field in ("cash_units", "equity_units", "sellable", "holdings", "reserved_shares"):
        assert not np.shares_memory(getattr(a, field), getattr(b, field))
    assert a.fills and a.fills[0] is not b.fills[0]
    assert a.intents[0] is not b.intents[0]
    assert a.orders[0] is not b.orders[0]
    assert a.close_units is b.close_units
    with pytest.raises(ValueError):
        a.close_units.setflags(write=True)


@pytest.mark.parametrize("special", ["ordinary", "corporate", "quota", "minute"])
def test_sequential_accounts_match_individual_ledger(backend, special):
    if special == "corporate":
        data = market_with_actions([10] * 5, [distribution()])
    elif special == "quota":
        data = data_for([10] * 5, rule_changes={"daily_buy_limit": 100})
    elif special == "minute":
        data = minute_data(days=1, frequency="5min", volume=100)
    else:
        data = data_for([10, 11, 12, 12])
    engine = Backtest(data, config=RunConfig(backend=backend))
    targets = cases(data)
    assert_batch(engine, targets, 1)
    assert_batch(engine, dict(reversed(targets.items())), 1)
    if special == "quota" and backend == "numba":
        assert_batch(engine, targets, 2)
        accounts = engine.run_many(targets, workers=2)
        assert all(r.holdings[-1, 0] == 300 for k, r in accounts.items() if "仓位" in k)
        assert all(max((f.quantity for f in r.fills), default=0) <= 100 for r in accounts.values())
    elif special == "corporate" or backend == "python":
        with pytest.raises(ValueError, match="compiled"):
            engine.run_many(targets, workers=2)


@pytest.mark.numba
@pytest.mark.parametrize("minute", [False, True])
def test_numba_parallel_mixed_cases_are_ordered_and_independent(minute):
    data = minute_data(days=1, frequency="5min", volume=200) if minute else data_for([10] * 5)
    engine = Backtest(data, config=RunConfig(backend="numba"))
    assert_batch(engine, cases(data), 3)
    assert_batch(engine, cases(data), 2)


def test_preparation_lifetime_and_stream_snapshot(backend):
    data = data_for([10, 10, 10])
    config = RunConfig(
        backend=backend, initial_cash=1000, costs=Costs(commission=0, minimum_commission=0)
    )
    parent = Backtest(data, config=config)
    selected = cases(data)
    with patch("doribt.kernels.compiled.compile_data", wraps=compiled.compile_data) as compile_data:
        other = parent.with_config(replace(config, initial_cash=3000))
        results = parent.iter_many(selected)
        assert other.run(selected["仓位"]).holdings[-1, 0] == 300
        assert parent.run(selected["仓位"]).holdings[-1, 0] == 100
        assert compile_data.call_count == 1
        parent.data = data_for([20] * 3)
        parent.costs = Costs(commission=0.01)
        # 申报 300 股，1000 元按 20 元与 1% 佣金只能部分成交 49 股。
        changed = parent.run(selected["仓位"])
        assert [(f.quantity, f.commission_units) for f in changed.fills] == [(49, 98_000)]
        assert changed.cash_units[-1] == 102_000
        assert compile_data.call_count == 2
        selected.clear()
        rerun = dict(results)
    assert list(rerun) == ["仓位", "权重", "空仓", "同仓位"]
    result = rerun["仓位"]
    assert result.data_fingerprint == data.fingerprint
    assert result.holdings[-1, 0] == 100
    assert result.cash_units[-1] == 0


def test_reject_bad_batches_before_running_first_account():
    data = data_for([10] * 3)
    engine = Backtest(data, config=RunConfig())
    one = cases(data)["仓位"]

    class Other(PositionTargets):
        pass

    with patch.object(Backtest, "_run", side_effect=AssertionError("unexpected run")):
        for workers in (0, -1, 1.5, True, "2"):
            with pytest.raises(ValueError, match="workers"):
                engine.run_many({"one": one}, workers=workers)
        for batch in (
            {},
            {1: one},
            {"  ": one},
            {"one": one, "bad": cases(data_for([10] * 2))["仓位"]},
        ):
            with pytest.raises(ValueError):
                engine.iter_many(batch)
        for callback in (lambda ctx: None, Other(sessions=data.sessions, quantities={})):
            with pytest.raises(TypeError):
                engine.run_many({"one": one, "bad": callback})
        with pytest.raises(ValueError):
            engine.run_many({"one": one}, backend="other")
        with pytest.raises(TypeError):
            engine.with_config(None)


def test_stream_stops_on_error_with_original_error_type_and_scenario(backend):
    from inactive_fixtures import scenario

    data, _ = scenario("never")
    targets = {
        "flat": PositionTargets(sessions=data.timeline, quantities={}),
        "invalid": WeightTargets(sessions=data.timeline, weights={"A": [0.5] * len(data.timeline)}),
    }
    engine = Backtest(data, config=RunConfig(backend=backend))
    stream = engine.iter_many(targets, workers=2 if backend == "numba" else 1)
    assert next(stream)[0] == "flat"
    with pytest.raises(RuntimeError) as problem:
        next(stream)
    assert str(problem.value).startswith("strategy failed at close")
    assert "invalid" in problem.value.__notes__[0]
    with pytest.raises(StopIteration):
        next(stream)


@pytest.mark.parametrize("minute", [True, False])
def test_fingerprint_preserves_original_bytes_across_chunk_boundary(minute):
    data = (
        minute_data(days=3, frequency="1min", symbols=tuple("ABCDEFG"))
        if minute
        else market_with_actions([10] * 5, [distribution()])
    )
    original = {
        "calendar": [d.isoformat() for d in data.sessions],
        "instruments": [asdict(i) for i in data.instruments],
        "bars": [asdict(b) for b in data.bars],
        "rules": [r.to_dict() for r in data.rules.periods],
        "rule_provenance": data.rules.provenance(),
        "source": data.source,
        "actions": [action.to_dict() for action in data.actions],
        "adjustments": [asdict(item) for item in data.adjustments],
        "clock": asdict(data.clock) if data.clock else None,
    }
    encoded = json.dumps(original, default=str, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(encoded).hexdigest() == data.fingerprint
