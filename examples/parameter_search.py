"""依赖同目录的 factor_research.py。先用训练段选参，最后看留出期。"""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from factor_research import momentum, sample

from doribt import Backtest, RunConfig


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("python", "numba"), default="python")
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    engine = Backtest(sample(), config=RunConfig(backend=args.backend))
    params = {"lookback": [5, 10, 20, 40, 60], "topk": [5, 10, 20]}
    study = engine.search(
        momentum,
        params=params,
        metrics=["annual_return", "sharpe", "max_drawdown", "total_fees"],
        objective="sharpe",
        batch_size=4,
        workers=args.workers,
        holdout_days=20,
    )
    winner = study.best()
    assert len(study.summary()) == 15 and winner.account is not None
    print("训练段入选参数", winner.parameters, "夏普", winner.stats["sharpe"])
    print("邻域", study.stability()[winner.number])
    for name, row in study.sensitivity().items():
        print(name, "佣金等交易费用", row.stats["total_fees"], "夏普", row.stats["sharpe"])
    full = study.rerun()
    assert full.run_info.fingerprint == winner.account.run_fingerprint
    print("训练段成交笔数", len(full.fills))
    print("留出段", dict(study.holdout().stats))

    # 独立演示一次随机抽样和恢复。实际使用可将数据库路径改为持久目录。
    with TemporaryDirectory() as folder:
        db = Path(folder) / "study.sqlite"
        first = engine.search(
            momentum,
            params=params,
            method="random",
            seed=7,
            n_trials=4,
            checkpoint=db,
            study_key="sample-v1",
            holdout_days=20,
        )
        resumed = engine.search(
            momentum,
            params=params,
            method="random",
            seed=7,
            n_trials=4,
            checkpoint=db,
            study_key="sample-v1",
            holdout_days=20,
            resume=True,
        )
        assert first.summary() == resumed.summary()
        print("恢复试验数", len(resumed.trials))


if __name__ == "__main__":
    main()
