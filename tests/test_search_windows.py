"""训练与留出按交易日隔离，交易预热、滚动边界以及断点的端到端回归。"""

import sqlite3
from dataclasses import replace

import numpy as np
import pytest
from corporate_fixtures import distribution, market_with_actions
from minute_fixtures import minute_data
from research_fixtures import panel
from test_search import fixed, market, momentum

from doribt import Backtest, Costs, PositionTargets, PriceAdjustment, RunConfig, WeightTargets
from doribt.research.windows import subset


def test_interrupted_checkpoint_restart_and_one_time_holdout(tmp_path):
    checked, calls = [], []
    interrupt = [True]
    path = tmp_path / "scan.sqlite"

    def factory(x, lots):
        calls.append((len(x.timeline), lots))
        if lots == 2:
            raise ValueError("intentional failure")
        if lots == 3 and interrupt[0]:
            raise KeyboardInterrupt
        return fixed(x, lots=lots)

    def eligible(p):
        checked.append(p["lots"])
        return p["lots"] != 4

    engine = Backtest(market(), config=RunConfig())
    options = dict(
        params={"lots": [1, 2, 3, 4, 5]},
        constraint=eligible,
        checkpoint=path,
        study_key="frozen-inputs-v1",
        holdout_days=3,
        batch_size=2,
    )
    with pytest.raises(KeyboardInterrupt):
        engine.search(factory, **options)
    assert calls == [(5, 1), (5, 2), (5, 3)]
    with pytest.raises(FileExistsError):
        engine.search(factory, **options)
    interrupt[0] = False
    study = engine.search(factory, **(options | {"resume": True, "batch_size": 1}))
    assert checked == [1, 2, 3, 3, 4, 5]
    assert [t.status for t in study.trials] == ["ok", "failed", "ok", "skipped", "ok"]
    assert study.best().parameters == {"lots": 5}
    assert all(n == 5 for n, _ in calls)
    saved = study.holdout()
    assert saved.parameters == {"lots": 5}
    assert saved.start == engine.data.sessions[5] and saved.end == engine.data.sessions[7]
    assert saved.stats["total_return"] == pytest.approx((500 - 5) / 100000)
    assert calls.count((8, 5)) == 1 and study.holdout() is saved
    calls.clear()
    copy = engine.search(factory, **options, resume=True)
    assert copy.holdout() == saved and not calls
    assert copy.summary() == study.summary() and copy.fingerprint == study.fingerprint
    assert copy.rerun().run_info.fingerprint == study.best().account.run_fingerprint
    # 不取样本外结果参与训练排序，允许用其他指标单独查看训练结果。
    assert study.best("total_fees").parameters == {"lots": 1}
    assert study.holdout() == saved


def test_checkpoint_rejects_changed_definition_missing_and_tampered_rows(tmp_path):
    path = tmp_path / "checkpoint.db"
    engine = Backtest(market())
    params = {"lots": [1, 2]}
    opts = dict(params=params, checkpoint=path, study_key="abc")
    with pytest.raises(ValueError, match="study_key"):
        engine.search(fixed, params=params, checkpoint=path)
    with pytest.raises(FileNotFoundError):
        engine.search(fixed, **opts, resume=True)
    engine.search(fixed, **opts)
    for change in (
        {"study_key": "changed"},
        {"params": {"lots": [2, 1]}},
        {"objective": "sharpe"},
        {"metrics": ["total_return"]},
        {"holdout_days": 2},
        {"constraint": lambda p: True},
        {"risk_free_rate": 0.01},
        {"method": "random", "seed": 4, "n_trials": 2},
    ):
        with pytest.raises(ValueError, match="does not match"):
            engine.search(fixed, **(opts | change), resume=True)
    for other in (
        Backtest(panel([[10], [12]])),
        Backtest(market(), config=RunConfig()),
        Backtest(market(), costs=Costs(commission=0.01)),
    ):
        with pytest.raises(ValueError, match="does not match"):
            other.search(fixed, **opts, resume=True)
    with pytest.raises(ValueError, match="does not match"):
        engine.search(lambda x, lots: fixed(x, lots=lots), **opts, resume=True)
    db = sqlite3.connect(path)
    try:
        with db:
            db.execute("UPDATE records SET body='{}' WHERE n=1")
        with pytest.raises(ValueError, match="integrity"):
            engine.search(fixed, **opts, resume=True)
        with db:
            db.execute("DELETE FROM records WHERE n=1")
        with pytest.raises(ValueError, match="incomplete"):
            engine.search(fixed, **opts, resume=True)
    finally:
        db.close()


def test_future_prices_cannot_choose_trial_or_change_training_fingerprint():
    a = market()
    b = panel([[10, 10], [10, 11], [11, 10], [12, 9], [13, 10], [2, 50], [8, 15], [4, 50]])
    params = {"lookback": [1, 2, 3], "topk": [1, 2]}
    first, second = (Backtest(d).search(momentum, params=params, holdout_days=3) for d in (a, b))
    assert first.summary() == second.summary()
    assert first.best() == second.best()
    assert first.holdout().stats != second.holdout().stats
    assert first.holdout().parameters == first.best().parameters


@pytest.mark.parametrize("mode", ["position", "weight", "force"])
def test_holdout_rejects_noncausal_factory(mode):
    def peek(x, lots):
        bad = len(x.timeline) > 5
        if mode == "position":
            return fixed(x, lots=lots * int(bad))
        return WeightTargets(
            sessions=x.timeline,
            weights={"A": [0.5 if bad and mode == "weight" else 0.1] * len(x.timeline)},
            rebalance_on=x.timeline[:1] if bad and mode == "force" else (),
        )

    study = Backtest(market()).search(peek, params={"lots": [1]}, holdout_days=3)
    with pytest.raises(ValueError, match="training targets changed"):
        study.holdout()


def test_minute_split_uses_whole_days_and_empty_portfolio_with_warmup():
    data = minute_data(days=3, frequency="5min", volume=100000)
    seen = []

    def factory(x, n):
        seen.append(x.timeline)
        return x.close.returns(n).topk(1).equal_weight(0.5)

    study = Backtest(data).search(factory, params={"n": [48]}, holdout_days=1)
    assert seen == [data.timeline[:96]]
    assert study.best().account.trading_days == 2
    row = study.holdout()
    assert row.start == row.end == data.sessions[-1]
    assert row.trading_days == 1 and row.stats["fill_count"] == 1
    assert row.stats["total_fees"] == 15
    assert seen == [data.timeline[:96], data.timeline]


def test_windows_retain_event_timing_and_exclude_unknown_inputs():
    action = distribution(announced="2025-01-03")
    adj = PriceAdjustment(
        action_id=action.action_id, known_on="2025-01-06", source="synthetic", factor=0.9
    )
    records = market_with_actions([10, 10, 9, 9, 9], [action])
    arrays = panel([[10], [10], [9], [9], [9]], actions=(action,))
    for source in (records, arrays):
        data = replace(source, adjustments=(adj,))
        assert subset(data, 0, 1).actions == ()
        assert subset(data, 0, 2).actions == (action,)
        assert subset(data, 0, 2).adjustments == ()
        assert subset(data, 0, 3).adjustments == (adj,)
        assert subset(data, 2, 5).prices("close").tolist() == [[9]] * 3
        engine = Backtest(data)
        study = engine.search(fixed, params={"lots": [1]}, holdout_days=3)
        out = study.holdout()
        assert out.stats["total_return"] == pytest.approx(-5 / 100000)
    with pytest.raises(ValueError, match="window"):
        subset(data, 0, 0)


def test_walk_forward_full_windows_and_callback_starts_new_account():
    data = panel(np.arange(10, 22)[:, None])
    seen = []

    def buy(ctx, lots):
        if ctx.bar_index == 0:
            seen.append(ctx.session)
            ctx.order("A", lots * 100)

    engine = Backtest(data)
    folds = engine.walk_forward(
        buy, params={"lots": [1, 2]}, train_days=5, test_days=3, kind="callback"
    )
    assert len(folds) == 2
    for offset, fold in enumerate(folds):
        i = 3 * offset
        assert fold.trials == 2 and fold.failed == fold.skipped == 0
        assert fold.winner.parameters == {"lots": 2}
        assert fold.winner.account.start == data.sessions[i]
        assert fold.winner.account.end == data.sessions[i + 4]
        assert fold.test.start == data.sessions[i + 5] and fold.test.end == data.sessions[i + 7]
        assert fold.test.stats["fill_count"] == 1
        assert fold.test.stats["total_return"] == pytest.approx(195 / 100000)
    assert seen == [data.sessions[i] for i in [0, 0, 5, 3, 3, 8]]
    for train, test in ((1, 0), (0, 1), (8, 5)):
        with pytest.raises(ValueError):
            engine.walk_forward(
                buy, params={"lots": [1]}, kind="callback", train_days=train, test_days=test
            )


def test_empty_position_columns_are_valid_for_holdout():
    study = Backtest(market()).search(
        lambda x, n: PositionTargets(sessions=x.timeline, quantities={}),
        params={"n": [1]},
        holdout_days=2,
    )
    assert study.holdout().stats["total_return"] == 0
