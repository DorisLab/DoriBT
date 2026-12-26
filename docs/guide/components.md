# 组合策略部件

试验同一组 ETF 的不同资金分配方案时，可以先算一次候选名单与择时，再分成固定份额、不同仓位上限等多个账户。每个函数一次处理完整矩阵，行对齐 `timeline`，列对齐 `symbols`。以下代码使用{download}`strategies.py <../../examples/strategies.py>` 中两只人工证券，保存该文件后在同一目录运行。

从价格到权重的内置路径见[账户摘要与数学计算](analysis.md)。`x.close.returns(20).topk(10)` 返回相同类型的 `Selection`，可以组合已有掩码或直接调用 `equal_weight(0.9)`。

## 先筛选，再择时

```python
import numpy as np
from strategies import synthetic_market
from doribt import Backtest, RunConfig, StrategyInputs, TradingStatus

engine = Backtest(synthetic_market(), config=RunConfig())
x = StrategyInputs(engine)


def liquid(x, *, minimum):
    return (x.status == TradingStatus.TRADING) & (x.volume >= minimum)


def rising(x, *, n):
    close = x.prices("close")
    passed = np.zeros(close.shape, dtype=bool)
    passed[n:] = close[n:] > close[:-n]
    return passed


universe = x.select(liquid, minimum=10_000)
timing = x.signal(rising, n=5)
selected = universe & timing
print(x.timeline[5], x.symbols, universe.values[5], timing.values[5], selected.values[5])
assert selected.values[5].tolist() == [True, False]
```

第六个收盘时两只证券都满足交易状态与成交量要求。BETA 在择时这一步落选。查看 `values` 可以沿时间轴定位每次变化。重复改变窗口时可直接复用 `universe`。交集要求来自同一份 `MarketData` 实例。

`prices()` 返回以元计的只读原始价格，可选 `open`、`high`、`low`、`close`。无估值位置会出现 NaN。`volume` 单位为股或份，`status` 可和 `TradingStatus` 比较。行情按需准备，相同字段共享底层内存。两类函数都必须返回与行情形状完全相同的布尔 NumPy 数组。

**完整矩阵包含未来行。** 策略作者要保证每行只使用截至该时点已经可得的数据。可以截短历史再计算，核对共同区间的输出。不得拿全期排名、居中窗口或用样本末日复权的价格做历史决策。依赖真实成交、可用资金、实际持仓或按当时已知信息复权的规则使用[策略回调](strategies.md)。

## 共用决策，分开记账

```python
def budget(mask, *, fraction):
    return mask * fraction


def cap(weights, *, limit):
    return np.minimum(weights, limit)


base = selected.allocate(budget, fraction=0.45)
low = base.risk(cap, limit=0.25)
targets = {
    "固定份额": selected.positions(lambda mask: mask * 100),
    "基准": base.weights(),
    "限仓": low.weights(),
}
results = engine.run_many(targets)
assert low.values[5].tolist() == [0.25, 0.0]
for name, result in results.items():
    print(name, len(result.fills), result.equity[-1])
print(results["限仓"].run_info.to_dict()["strategy"]["composition"]["steps"][-1])
```

`allocate` 接收布尔矩阵，`risk` 接收当前权重，二者都返回有限、非负的数值矩阵。未入选位置必须为零。这里限仓释放的额度保留为现金。最终 `weights()` 校验单项精度最多六位小数且每行总和不超过 1。均分到三只时，策略应显式决定余下的百万分之一如何分配。`positions` 可以接收筛选结果或权重，返回非负整数份额，输出覆盖全部证券，零表示清仓目标。

生成的 `PositionTargets`、`WeightTargets` 保留内置目标的执行语义。相同目标默认持续原意图，权重还可用 `rebalance_on` 追加重新定量时点。最早下一根 K 线尝试成交。符合条件时可用 `RunConfig(backend="numba")` 进入完整编译路径。[批量回测](../scheduled-execution.md)按账户分别记现金、持仓和订单。

## 保留可核对的证据

`steps` 记录函数名、可得的源码摘要、显式 JSON 参数、输出形状、数据类型和字节摘要。交集按两个输入各自的步骤再接 `intersection` 记录。需要保留中间矩阵时自行保存相应的 `values`。传给部件的参数会复制，闭包和全局状态不会自动封存，宜把窗口、阈值等作为显式参数传入。相同函数用到不同参数时应重新计算相应阶段。

结果的 `strategy` 同时保存完整目标与 `composition` 证据。引擎会核对组成目标时的行情指纹。若要比较指定再平衡日，用 `low.weights(rebalance_on=[x.timeline[10]])` 重新生成目标。自行重建目标或用 `dataclasses.replace` 会得到独立的直接目标，原部件来源随之丢失。

完整示例{download}`components.py <../../examples/components.py>`还展示了如何使用 `weight_quantity` 手算整数定量。权重为零时清仓，其他情况下按增减仓方向使用当日最小申报数量与步长。该函数只计算目标总份额，申报上限、资金、可卖数量和实际费用由执行器处理。
