# 接口组织

公开使用路径为：**准备 MarketData → 编写策略 → 配置 RunConfig → Backtest.run → 分析结果**。所有公开对象从 `doribt` 顶层导入，无需依赖内部目录或继承策略基类。

| 对象 | 职责 |
| --- | --- |
| `MarketData` | 行情、时间轴、证券、历史规则和公司行动 |
| `RunConfig` | 资金、佣金、成交模型、滑点和后端 |
| `Context` | 当前已完成历史、账户视图、订单和研究记录 |
| `StrategyInputs`／`Selection`／`Allocation` | 按整张时间与证券矩阵组织选股、择时、分配、风险限制和定量 |
| `WeightTargets`／`PositionTargets` | 显式对齐的预计算目标 |
| `Backtest` | 复用行情与交易规则，运行单账户或按名称分隔的独立参数账户 |
| `BacktestResult` | 每根 bar 的账户、订单、成交、运行来源和扩展输出 |
| `Factor`／`FactorAnalysis` | 分值算子与未来标签分开计算，在同一组成员上比较理论收益和实际成交 |
| `AccountSummary`／`SearchStudy` | 单账户日频摘要、训练试验、重跑和留出期复核 |
| `ResearchReport` | 日频统计、月收益和交易盈亏 |

策略参数与运行配置分别表达；研究输出不会反向修改账户。参数批量使用独立账户，证券组合使用共享账户。市场事实、费用假设与指标年化约定分别保存。

已有交易日 × 证券矩阵可直接用 [MarketData.from_arrays](guide/data.md) 导入。它与逐行输入执行相同的精度、状态、历史价位和公司行动约束。逐行输入的 `bars` 仍为元组，矩阵输入提供按需取行的只读序列。回放、窗口和摘要可以直接读取矩阵。两种入口的相同行情共享同一摘要格式。

市场规则由内置日期预设与 `RuleOverride` 组成；按证券/profile 和有效日期覆盖明确字段，
生成无重叠 `RulePeriod`。`RuleBook` 保存规则包版本、分类及用户覆盖声明，行情指纹和
`RunInfo` 同时冻结这些来源。覆盖可卖延迟不会改写行情事实、账户税务身份或已买入批次。

源码按 `market`、`accounting`、`runtime`、`kernels`、`reporting`、`research` 组织，内部模块不作为用户依赖入口。具体签名见[API 参考](api.md)，开发检查见[贡献说明](https://github.com/DorisLab/DoriBT/blob/main/CONTRIBUTING.md)。

内置预计算目标可进入完整编译循环，普通函数策略通过 `Context` 运行。
两种入口都返回 `BacktestResult`，完整账户与逐笔记录采用统一字段，便于在同一研究脚本中比较。

多组目标可通过 [run_many 或 iter_many](scheduled-execution.md) 交付。复用[策略部件](guide/components.md)时，先计算各参数组合共用的矩阵，再为每组生成目标。策略依赖实际成交、现金或持仓时，可以指定 `decision_on` 减少回调，使用 `history_matrix` 读取决策时点的历史。
