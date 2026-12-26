# 参数搜索与样本外验证

找出训练期收益最高的一组参数很容易。更有用的问题是，把窗口放长一点、少选几只股票或多付一些费用，结果还能否维持。

下载 {download}`factor_research.py <../../examples/factor_research.py>` 与 {download}`parameter_search.py <../../examples/parameter_search.py>` 到同一目录，运行 `python parameter_search.py`。下面各段也可按顺序独立保存为一个脚本。

## 先留出最后 20 个交易日

```python
from doribt import Backtest, RunConfig
from factor_research import sample

engine = Backtest(sample(), config=RunConfig())


def strategy(x, *, lookback, topk):
    return x.close.returns(lookback).topk(topk).equal_weight(0.9)


params = {"lookback": [5, 10, 20, 40, 60], "topk": [5, 10, 20]}
study = engine.search(
    strategy,
    params=params,
    metrics=["annual_return", "sharpe", "max_drawdown", "total_fees"],
    objective="sharpe",
    batch_size=4,
    holdout_days=20,
)
rows = study.summary()
assert len(rows) == 15
winner = study.best()
print(winner.parameters, dict(winner.stats))
print(study.stability()[winner.number])
```

默认策略为**目标工厂**。第一个参数是 `StrategyInputs`，其余参数由 `params` 按名称传入。函数应返回内置 `PositionTargets` 或 `WeightTargets`。需要看实际持仓和成交的策略可显式使用 `kind="callback"`，接收 `Context`。账户每轮独立，函数本身和外部状态仍由调用者管理，请避免跨试验修改全局状态。

- 默认按网格展开，最右侧候选变化最快。参数取非空、有序且无重复的有限标量序列。`constraint` 接收一份参数字典，返回布尔值。`False` 的候选记为 `skipped`。生成或执行单组失败时记为 `failed` 并保留错误，成功为 `ok`。全局配置错误、内存不足和人工中断会直接抛出。
- `trials` 按原试验顺序排列，`number` 从 0 开始，`index` 是全网格中的位置。`summary()` 返回可写入 JSON 的行。缺失指标为 `None`。先检查失败、跳过及有效候选数。
- `objective` 默认为所请求的第一个指标。收益、夏普、索提诺、期末权益、现金、成交笔数及观测期数默认取最大值，其余指标取最小值。可显式指定 `maximize`。无有效值时 `best()` 报错，同分取最早试验。
- `stability()` 每次只沿一个参数轴向前或向后移动一格，按用户提供的顺序寻找邻居，排除自身。`possible_neighbors` 是可能数量，`valid_neighbors` 只计有指标的邻居。稀疏抽样或约束会减少可用数量。无邻居时均值和范围为空。

本例选中 60 日、20 只，训练夏普约 1.64。相邻两组的夏普范围约为 −0.59 到 0.72，均值约 0.06。20 只已覆盖整个样本股票池，长窗口还会推迟首次交易。检查预热长度和实际持仓后，再判断分数来自哪里。

## 费用和逐笔账本

```python
for label, account in study.sensitivity().items():
    print(label, account.stats["total_fees"], account.stats["sharpe"])
ledger = study.rerun(winner)
assert ledger.run_info.fingerprint == winner.account.run_fingerprint
print(ledger.fills[0].symbol, ledger.fills[0].fees)
```

`sensitivity()` 用相同参数在训练期重新撮合，默认同时将佣金率和最低佣金翻倍。本例交易费用从 100 元变为 200 元。也可传入 `{"情景名": RunConfig(...)}`，比较资金、佣金、参与率和滑点。交易规则与税率仍来自行情。费用影响可买数量和后续持仓，不能直接从旧净值中扣一个常数。

`rerun()` 重建完整训练账户，核对目标、摘要和运行指纹。默认使用入选参数，亦可传入同一研究中其他成功的 `SearchTrial`。运行来源记录在 `run_info.to_dict()["batch"]["search"]`。自定义函数的闭包、外部文件与隐含随机状态无法被完整封存。相同摘要也不能证明外部逻辑逐笔相同，审计时请另外导出账本。

## 留出期只看一次

```python
test = study.holdout()
assert test.trading_days == 20
assert test.parameters == winner.parameters
print(test.start, test.end, dict(test.stats))
```

本例留出期夏普约 −0.84。合成行情只演示工作流，这个结果说明训练排序不能代替留出表现。留出期在调用 `search` 时划出，训练阶段收到的行情只到训练期末。`holdout()` 固定使用原始目标的训练赢家。另查 `best("max_drawdown")` 不会改选留出参数。

目标工厂会在训练加留出行情上重算一次，允许使用训练历史预热。程序检查训练段的证券顺序、目标数量或权重、定量方式和强制调仓时点是否改变，再只取留出段目标。这个检查能发现部分前视错误，仍须保证自定义代码在每行只使用当时可知的信息。回调模式从留出首根 K 线开始，历史重新积累。

**测试账户从初始现金和空仓开始。** 不继承训练末的持仓、委托、税务批次或待收权益。最早在测试首根收盘决策。重复调用复用已成功生成的同一份摘要，启用断点后跨进程也可复用。重新定义研究会开始新试验，研究者仍需避免根据留出表现反复调参。

## 批量、抽样与恢复

```python
from pathlib import Path
from tempfile import TemporaryDirectory


def allowed(p):
    return p["lookback"] >= p["topk"]


with TemporaryDirectory() as folder:
    options = dict(
        params=params,
        method="random",
        n_trials=6,
        seed=7,
        constraint=allowed,
        batch_size=2,
        holdout_days=20,
        checkpoint=Path(folder) / "run.sqlite",
        study_key="momentum-data-v1",
    )
    first = engine.search(strategy, **options)
    resumed = engine.search(strategy, resume=True, **options)
    assert first.summary() == resumed.summary()
```

- 随机模式按种子无放回抽取 `n_trials` 个候选，再检查约束。跳过或失败也计入尝试总数。不会先构造全网格的目标矩阵。
- `batch_size` 控制在途目标数，默认 4。默认串行。`workers>1` 仅用于[可完整编译的 Numba 目标](../scheduled-execution.md)，目标仍在主线程按序构造。每个工作线程在当次账户内完成撮合和摘要。峰值还包括共享输入、每个在途账户的账本和全部候选的摘要。
- 实际恢复请使用持久路径，示例临时目录将在退出时清除。首次创建拒绝覆盖已有文件，恢复要指定 `resume=True`。SQLite 逐批提交 JSON，意外中断后从最后一个完整批次继续。已提交的失败和跳过记录同样保留。断点含参数和错误信息，请只使用自己生成的文件。
- `study_key` 用于标识外部数据、策略依赖和自定义配置。断点还核对输入指纹、代码和依赖、可得的函数源码、候选顺序、抽样、指标、配置与线程数。不可自动识别的外部输入变化必须更新 `study_key` 并另建文件。恢复可以调整 `batch_size`。

## 多个滚动窗口

```python
folds = engine.walk_forward(
    strategy,
    params={"lookback": [5, 20], "topk": [5, 10]},
    train_days=60,
    test_days=20,
    objective="total_return",
)
assert len(folds) == 3
for fold in folds:
    print(fold.winner.parameters, fold.test.start, fold.test.end, fold.test.stats["total_return"])
```

按完整交易日滚动，每次前移 `test_days`。训练窗口可以重叠，每个测试段只使用此前训练选出的参数。最后不足一个完整窗口的部分不参与。各段独立起步，段间没有连续持仓和交易成本结转。若要研究连续调仓，请把各期已决定的目标按时间拼接后另跑一个账户。

参见[指标列表和时间轴](analysis.md)、[因子标签的边界](factors.md)和[完整接口](../api.md)。
