# 编写策略

策略是接收 `Context` 的普通函数，默认每根 bar 完成后调用一次。通过历史窗口读取数据，通过账户快照观察持仓，通过下单方法表达意图。

## 均线择时

```{literalinclude} ../../examples/strategies.py
:language: python
:pyobject: moving_average
```

历史窗口包含当前已完成 bar；样本不足时返回已有数据，所以先判断长度。目标在下一根 bar 才尝试执行，最后一根 bar 产生的信号不会在样本外成交。

完整脚本和人工数据在{download}`strategies.py <../../examples/strategies.py>`。运行 `python examples/strategies.py`，依次比较买入持有、均线择时和双证券轮动。

## 只在指定日期决策

下面的轮动策略每五个交易日读取一次十日窗口。如果第一名已经有持仓就继续持有。

```{literalinclude} ../../examples/decision_schedule.py
:language: python
:pyobject: rotate
```

`ctx.history_matrix(bars=10)` 在一次调用中返回全部证券的最近十根 K 线，列顺序为 `ctx.symbols`。数据仅到当前已完成的 K 线，原始价格以元计，无估值位置为 NaN。选择 `adjustment="asof"` 时按当时已知的公司行动因子复权，窗口内任一所需因子缺失都会报错。

传入 `engine.run(rotate, parameters={"lookback": 10}, decision_on=data.timeline[9::5])`，可省去非决策日的回调及其账户快照。其余日期仍处理委托、到期、部分成交、分红、扣税与估值，`ctx.record` 对应位置留空。请先确认策略没有逐日更新的私有状态、止损或撤单逻辑。

`decision_on` 仅供回调使用，给定时必须非空、严格递增，且每项都在 `data.timeline` 内。分钟策略指定具体的 bar 结束时间。结果的 `run_info.to_dict()["decision_on"]` 保存显式日历。使用内置权重目标时，可用 [rebalance_on](../scheduled-execution.md) 为相同权重增加定量时点。

{download}`decision_schedule.py <../../examples/decision_schedule.py>` 与 `strategies.py` 放在同一目录运行。脚本会把逐日判断日期的写法与指定日期回调逐笔对照。

## 选择下单方式

| 方法 | 含义 | 适用任务 |
| --- | --- | --- |
| `ctx.order("DEMO", 1000, valid_for="day")` | 买入固定 1000 份；负数卖出 | 控制单笔订单和有效期 |
| `ctx.target_positions({"DEMO": 1000})` | 持续尝试达到 1000 份 | 明确持仓数量 |
| `ctx.target_weights({"DEMO": 0.8})` | 按当前收盘权益计算目标股数 | 择时或资产配置 |
| `ctx.target_weights({"DEMO": 0.8}, sizing="execution")` | 在下一 bar 开盘统一估值、定量一次 | 希望按执行时价格配置仓位 |
| `ctx.order("DEMO", 1000, max_spend=10000)` | 买入最多 1000 份，整笔含费用支出不超过 10000 元 | 明确控制单笔金额上限 |

使用 `RunConfig` 时，`ctx.order` 返回一个订单 ID，传给 `ctx.cancel_order(order_id)`。`ctx.target_positions` 和 `ctx.target_weights` 返回意图 ID 元组。撤销一个意图时，取出对应 ID 传给 `ctx.cancel(intent_id)`。相同权重和定量模式未要求重新定量时，`target_weights` 返回空元组 `()`。

`target_positions` 中省略的证券保持原目标；`target_weights` 描述整个组合，省略的证券目标为零。权重总和不得超过 1。

股数目标不会因为前收价估算的冻结额不足而自动少买：执行时还能使用账户未占用现金。权重默认 `sizing="close"` 保持收盘定量；`sizing="execution"` 只在下一 bar 开盘定量一次，之后的部分成交或受阻不会反复追踪权重。两种模式都受整手和实际成交条件限制。

{download}`target_sizing.py <../../examples/target_sizing.py>` 用 10 元跳空到 10.2 元的人工行情演示区别，运行 `python examples/target_sizing.py`：

| 零费用、初始 10000 元 | 最终持仓 | 剩余现金 |
| --- | --- | --- |
| 目标 500 份 | 500 | 4900 元 |
| 收盘定量 50% | 500 | 4900 元 |
| 开盘定量 50% | 400 | 5920 元 |
| 买入 500 份、`max_spend=5000` | 490 | 5002 元 |

开盘定量的理论数量为 `10000 × 50% / 10.2 ≈ 490.19`，新申报按 100 份取整为 400。明确金额上限的 500 份订单则可以部分成交 490 份；**申报取整和部分成交数量是不同约束**。`max_spend` 不会反过来把委托股数改写成定额买入。详见[执行契约](../execution-model.md)。

## 组合轮动

```{literalinclude} ../../examples/strategies.py
:language: python
:pyobject: rotation
```

这个日线示例每五个输入交易日重新选择动量更高的证券。`rebalance=True` 按最新权益重新计算股数。订单按可卖量、资金、费用与成交量推进；通过成交记录可以观察目标仓位如何落到实际持仓。

多个证券共享一个账户。这个策略先卖后买，按 `MarketData.symbols` 的声明顺序给出买入目标。现金不足时排序会影响结果。比较多组参数时，函数策略分别调用 `run`，内置目标可用 [run_many](../scheduled-execution.md) 建立独立账户。

## 预计算信号

已有目标数组时，使用 `WeightTargets(sessions=data.timeline, weights=...)` 或 `PositionTargets(..., quantities=...)`。数组必须与完整时间轴精确对齐，不能省略、排序或前填。

```{literalinclude} ../../examples/sma.py
:language: python
:pyobject: sma_hold
```

{download}`完整预计算示例 <../../examples/sma.py>`按截至每个决策时点的窗口生成目标；引擎从下一根 bar 开始执行。进一步加速见[预计算目标](../scheduled-execution.md)。
