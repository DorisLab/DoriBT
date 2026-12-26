# 预计算目标

已有目标数组时，将它交给 `WeightTargets` 或 `PositionTargets`，即可把信号计算与账户执行分开。选择 Numba 后端可加速目标推进和撮合，同时返回完整账户与交易记录。

## 使用预计算目标

```python
from doribt import Backtest, PositionTargets, RunConfig

# quantities 是各收盘时点的目标股数，与 data.timeline 对齐。
targets = PositionTargets(sessions=data.timeline, quantities={symbol: quantities})
result = Backtest(data, config=RunConfig(backend="numba")).run(targets)
```

先安装 `doribt[numba]`，再运行完整示例：

```sh
python examples/minute.py --precomputed --backend numba
```

基础安装可选择 `backend="python"`。两种后端使用相同的目标、账户与结果接口。

## 股数、权重与再平衡

| 目标 | 行为 |
| --- | --- |
| `PositionTargets` | 按股／份声明持仓；数值变化时更新该证券的目标，未列证券保持原目标 |
| `WeightTargets(sizing="close")` | 按决策收盘权益和价格计算股数，从下一 bar 开始执行 |
| `WeightTargets(sizing="execution")` | 按下一 bar 开盘统一估值，定量一次后执行 |
| `WeightTargets(rebalance=True)` | 每根 bar 重新声明权重，按指定时点重算股数 |
| `WeightTargets(rebalance_on=points)` | 在权重变化和列出的收盘时点重新定量，其余时点允许自然漂移 |

目标数组与 `data.timeline` 精确对齐，权重描述整个组合，省略证券为零目标。默认相同权重延续确定后的股数，部分成交和跨日续单都追踪这个数量。更详细的下单和定量示例见[编写策略](guide/strategies.md)。

`rebalance_on` 需要按时间递增的唯一时点，必须出现在目标时间轴上。分钟策略要传具体的分钟终点。
不能同时开启 `rebalance=True`。两种选择均保留下一根 bar 执行和样本末尾的未成交记录。
从 0.9.0 起，股数目标会把证券提交顺序写入 `strategy.inputs.symbol_order`，因此与旧版本的目标摘要可能不同。

(batch)=
## 同一份行情的独立账户

```python
from dataclasses import replace
from doribt import Backtest, RunConfig, WeightTargets

config = RunConfig(initial_cash=100_000)
engine = Backtest(data, config=config)
hold = WeightTargets(sessions=data.timeline, weights={data.symbols[0]: [0.5] * len(data.timeline)})
cases = {"持有": hold, "每 20 根": replace(hold, rebalance_on=data.timeline[20::20])}
results = engine.run_many(cases)
larger = engine.with_config(replace(config, initial_cash=200_000))
for name, result in larger.iter_many(cases):
    print(name, result.equity[-1])
```

每个账户有自己的现金、持仓、订单和税务记录。同一账户内多只证券仍共享现金。
`with_config` 只替换运行配置。改了成交容量、价格、公司行动或历史规则时，请使用新行情重新构建回测。

- `run_many` 返回名称到完整结果的字典。`iter_many` 按输入顺序交付结果，可逐份分析后释放。
  [summarize_many](guide/analysis.md) 按相同顺序只交付摘要。三者的目标输入仍在内存中，大规模[参数搜索](guide/search.md)可用 `search` 分批构造目标。
- 批次在启动时核对所有名称、类型和时间轴，共用该次调用的引擎源码与依赖快照。
  `run_info.to_dict()["batch"]` 记录账户名、总数和请求的工作线程数。
  若某个账户失败，异常附带账户名，迭代停止。此前交付的独立账户结果仍然有效。
- 默认单线程。`workers>1` 仅适用于下述完整编译路径，每组目标在独立账户内依时序执行。
  数值循环可并行，Python 记录生成仍有开销。有日买入限额时，各账户独立计算额度。含公司行动、禁用 JIT 或使用旧日线模型时，
  请使用单线程。函数策略和自定义目标子类分别用 `run`，每次重建策略状态。

{download}`下载 target_batch.py <../examples/target_batch.py>` 和 {download}`同目录的 strategies.py <../examples/strategies.py>`。

## 完整编译的场景

使用 Numba、启用 JIT，并通过 `RunConfig`／`BarExecution` 运行无公司行动的行情时，内置股数和权重目标的完整编译路径涵盖以下场景。

- 日线、1 分钟和 5 分钟，含按证券与交易日生效的买入限额。
- 上市前、停牌及退市后的合法区间。
- 收盘／开盘定量、逐 bar 再平衡、共享现金、T+N、部分成交、费用与三种滑点模型。

未上市且零目标的证券可保留空价格和缺省规则，完整证券轴与意图记录照常保存。非零权重需要定量时，引擎检查当日规则与价格；持仓仍须有有效估值。运行[六日上市示例](examples.md)中的 `inactive_weights.py`，可以观察 A 上市前后与 B 的组合执行。

目标推进、申报、冻结、撮合、交收和估值进入同一编译循环，结束后立即生成完整订单、成交、意图与税务记录。仅有现金分红时，若能从空仓和登记日收盘前的目标证明每笔都不可能产生权益，单线程仍可使用完整编译路径。登记日最后一根 bar 收盘才发出的买入目标最早次日成交。登记日更早的分钟信号仍可能产生权益。

其余含公司行动的内置目标会在事件和调仓时点逐项更新账本。日线仅在无委托、无待完成目标、持仓已全部可卖且无待扣税款的稳定区间批量估值。自定义目标子类和普通回调仍由 Python 逐次调用，Numba 可加速撮合。

## 执行计划与缓存

在普通回调中调用 `WeightTargets` 时，如果证券轴完整且顺序一致，框架会直接使用构造时已校验的整数权重。省略标的或顺序不同的权重仍按证券对齐，零目标、强制调仓和定量时点的语义相同。

以下代码可查看一次回测实际使用的路径。

```python
plan = result.run_info.to_dict()["execution_plan"]
print(plan["plan"], plan["actual_backend"], plan["fallback_reasons"])
```

| 字段 | 含义 |
| --- | --- |
| `requested_backend` / `actual_backend` | 请求和实际后端；JIT 关闭时实际使用 Python |
| `jit_enabled` | 是否启用 Numba JIT |
| `plan` | `compiled_targets` 完整目标编译；`scheduled_segments` 分段；`bar_callbacks` 按 bar 处理 |
| `compiled_scope` | `targets_and_matching` 目标与撮合；`matching` 撮合；`none` |
| `fallback_reasons` | 路径选择原因；完整编译时为空 |

原因码包括 `python_backend`、`jit_disabled`、`corporate_actions`、`daily_buy_limit`、`custom_target`、`callback`、`legacy_execution` 和 `unsupported_plan`。计划使用 `doribt.execution-plan/1` 格式，并随 `run.json` 导出。

`bar_callbacks` 也可能对应预计算目标。例如，规则包含日买入申报额度时，必须逐根 bar 核对剩余额度，`fallback_reasons` 会列出 `daily_buy_limit`。函数指定 `decision_on` 时只有选定时点才调用策略，其余 bar 仍处理账户。较早的 `execution_path` 只区分执行方式的大类，实际调度和编译范围以 `execution_plan` 为准。引擎及依赖版本见同一份运行信息的 `versions`。

重复实验时，复用同一 `MarketData` 和 `Backtest`，可复用只读行情准备与证券索引；每次 `run` 都创建独立账户。Numba 首次编译后可复用缓存，适合反复比较参数、费用和目标。具体速度见[性能](performance.md)。
