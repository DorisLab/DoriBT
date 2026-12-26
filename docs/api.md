# API 参考

按任务选择入口。所有公开类型和函数都从 `doribt` 顶层导入。下文的方法签名由安装包生成，`*` 之后的参数只能按名称传入。由引擎创建的上下文、结果和账本记录按读取方式说明。

| 想做什么 | 从这里开始 |
| --- | --- |
| 导入已有日线矩阵 | {py:meth}`doribt.MarketData.from_arrays` · [矩阵字段与示例](guide/data.md) |
| 下载未复权日线，或接入已有分钟行情 | {py:meth}`doribt.MarketData.from_doridata` · {py:meth}`doribt.MarketData.from_minutes` |
| 计算因子并对照分组账户 | {py:class}`doribt.Factor` · {py:class}`doribt.FactorAnalysis` |
| 搜索参数和滚动验证 | {py:meth}`doribt.Backtest.search` · {py:meth}`doribt.Backtest.walk_forward` |
| 一次跑多个参数账户 | {py:meth}`doribt.Backtest.run_many` · {py:meth}`doribt.Backtest.iter_many` |
| 复用选股与择时计算 | {py:class}`doribt.StrategyInputs` · [组合策略部件](guide/components.md) |
| 按实际持仓决策 | {py:meth}`doribt.Backtest.run` · {py:meth}`doribt.Context.history_matrix` |
| 核对成交、费用和执行路径 | {py:class}`doribt.BacktestResult` · {py:class}`doribt.RunInfo` · [指标与导出](results.md) |

## 用同一份行情跑两个账户

下载{download}`daily_arrays.py <../examples/daily_arrays.py>`，将下面的代码保存在同一目录下的另一个文件中。基础包即可离线运行。`sample()` 用 `MarketData.from_arrays` 构造三天、两只 ETF 的人工行情。

```python
from daily_arrays import sample
from doribt import Backtest, PositionTargets, RunConfig

data = sample()
engine = Backtest(data, config=RunConfig(initial_cash=100_000))
cases = {
    "持仓": PositionTargets(
        sessions=data.timeline, quantities={"A": [100, 100, 100], "B": [0, 100, 100]}
    ),
    "空仓": PositionTargets(sessions=data.timeline, quantities={"A": [0, 0, 0]}),
}
results = engine.run_many(cases)
held = results["持仓"]
assert held.data_fingerprint == results["空仓"].data_fingerprint == data.fingerprint
assert held.holdings.tolist() == [[0, 0], [100, 0], [100, 100]]
assert len(held.fills) == 2 and not results["空仓"].fills
assert held.equity[-1] == 99_995 and results["空仓"].equity[-1] == 100_000
print(held.run_info.to_dict()["execution_plan"]["plan"])
```

每个账户初始资金均为 10 万元。第一组买入 A、B 各 100 份，第二组保持空仓。默认 Python 后端在这个例子中使用 `scheduled_segments`。试参时若只想保留摘要，可直接使用 `list(engine.summarize_many(cases))`。

## 回测与配置

```{eval-rst}
.. autoclass:: doribt.Backtest
```

推荐传入已校验的行情和 `config=RunConfig(...)`。`config` 与独立的 `initial_cash`、`costs`、`execution` 不能混用。每次运行都新建账户，行情和规则可复用。直接调用 `Backtest(data)` 且未指定 `execution` 的日线回测使用旧执行模型，部分订单和滑点选项受限。

```{eval-rst}
.. automethod:: doribt.Backtest.run
```

返回一个 `BacktestResult`。`strategy` 可以是函数，也可以是预计算股数或权重目标。

- 函数接收 `Context` 和 `parameters` 中的关键字参数。可用 `parameter_schema` 校验并补全默认值。`decision_on` 仅供函数策略使用，须非空、严格递增且属于 `data.timeline`。其他时点仍处理订单和估值。
- 内置目标已包含完整输入，直接使用 `run(targets)`。目标根据收盘信息生成，最早下一根 bar 成交。不要再把目标提前移到执行日。
- `backend` 可覆盖本次后端请求。用 `result.run_info.to_dict()["execution_plan"]` 查看实际后端、JIT 和编译范围。详见[执行计划](scheduled-execution.md)与[定期回调](guide/strategies.md)。

```{eval-rst}
.. automethod:: doribt.Backtest.with_config

.. automethod:: doribt.Backtest.run_many

.. automethod:: doribt.Backtest.iter_many

.. automethod:: doribt.Backtest.summarize_many
```

`with_config` 返回共享原行情与已准备数据的新 `Backtest`，不继承持仓或订单。`cases` 是非空映射，键为非空账户名，值必须是内置 `PositionTargets` 或 `WeightTargets`。函数策略和自定义子类分别调用 `run`。

| 调用 | 返回与限制 |
| --- | --- |
| `run_many(cases)` | 返回以账户名为键、`BacktestResult` 为值的字典，保留全部结果 |
| `iter_many(cases)` | 按输入顺序产生 `(name, result)`。启动时检查全部目标，交付结果后可逐组释放 |
| `summarize_many(cases)` | 逐账户产出 `AccountSummary`，可限定 `metrics` 和参数标签 |
| `workers>1` | 仅限启用 JIT 的 Numba 完整编译目标。须使用 bar 执行模型，允许按日买入限额，行情不能包含公司行动。条件不符会报错 |

三种批量方法默认 `workers=1`。同一账户中的证券共享现金，不同账户各自记账。批次信息保存在 `run_info.to_dict()["batch"]`。参见{ref}`批量回测 <batch>`。

### 策略部件

```{eval-rst}
.. autoclass:: doribt.StrategyInputs

.. automethod:: doribt.StrategyInputs.prices

.. autoattribute:: doribt.StrategyInputs.close

.. automethod:: doribt.StrategyInputs.price

.. automethod:: doribt.StrategyInputs.factor

.. automethod:: doribt.StrategyInputs.select

.. automethod:: doribt.StrategyInputs.signal
```

`StrategyInputs(engine)` 使用 `Backtest` 的行情。矩阵形状为 `(len(x.timeline), len(x.symbols))`。`prices` 返回只读原始价，单位为元。`volume` 是股或份，`status` 可与 `TradingStatus` 比较。`select` 和 `signal` 都将 `x` 与显式参数传给函数，要求返回同形状的布尔 NumPy 矩阵。

**矩阵包含整个样本期。** 每行只能依赖当时可知的输入。需要按实际成交、持仓或时点复权价格决策时，使用回调。

```{eval-rst}
.. py:class:: doribt.Selection

.. automethod:: doribt.Selection.equal_weight

.. automethod:: doribt.Selection.allocate

.. automethod:: doribt.Selection.positions
```

`select` 和 `signal` 返回 `Selection`，用 `&` 组合来自同一 `MarketData` 实例的条件。`allocate` 将布尔矩阵传给分配函数，返回 `Allocation`。`positions` 将布尔矩阵传给定量函数，生成 `PositionTargets`。

```{eval-rst}
.. py:class:: doribt.Allocation

.. automethod:: doribt.Allocation.risk

.. automethod:: doribt.Allocation.weights

.. automethod:: doribt.Allocation.positions
```

`risk` 把当前权重交给风险函数，返回新的 `Allocation`。`weights` 生成 `WeightTargets`，`positions` 将权重交给定量函数，生成 `PositionTargets`。部件输出必须形状一致，未入选位置为零。`values` 查看只读矩阵，`steps` 查看计算步骤。参见[组合策略部件](guide/components.md)。

```{eval-rst}
.. autofunction:: doribt.weight_quantity
```

返回绝对目标股数。`equity_units` 和 `price_units` 以万分之一元计，`weight_ppm` 以百万分之一计，`current` 是现有数量，`rule` 是当日 `TradingRule`。实际委托、费用与成交仍以回测账本为准。

### 数学算子与因子评价

`x.close` 是原始收盘价因子。形状、窗口、复权和并列约定见[数学计算](guide/analysis.md)。`topk` 返回 `Selection`，`evaluate` 返回独立的日末报告。

```{eval-rst}
.. py:class:: doribt.Factor

.. autoattribute:: doribt.Factor.values

.. automethod:: doribt.Factor.lag

.. automethod:: doribt.Factor.returns

.. automethod:: doribt.Factor.rolling_sum

.. automethod:: doribt.Factor.rolling_mean

.. automethod:: doribt.Factor.rolling_std

.. automethod:: doribt.Factor.rolling_corr

.. automethod:: doribt.Factor.rank

.. automethod:: doribt.Factor.zscore

.. automethod:: doribt.Factor.winsorize

.. automethod:: doribt.Factor.corr

.. automethod:: doribt.Factor.where

.. automethod:: doribt.Factor.topk

.. automethod:: doribt.Factor.evaluate

.. py:class:: doribt.FactorAnalysis

.. autoattribute:: doribt.FactorAnalysis.membership

.. autoattribute:: doribt.FactorAnalysis.horizons

.. automethod:: doribt.FactorAnalysis.coverage

.. automethod:: doribt.FactorAnalysis.ic

.. automethod:: doribt.FactorAnalysis.rank_ic

.. automethod:: doribt.FactorAnalysis.group_returns

.. automethod:: doribt.FactorAnalysis.turnover

.. automethod:: doribt.FactorAnalysis.decay

.. automethod:: doribt.FactorAnalysis.compare

.. automethod:: doribt.FactorAnalysis.backtest

.. py:class:: doribt.GroupComparison

.. autoattribute:: doribt.GroupComparison.net_return

.. automethod:: doribt.GroupComparison.to_dict
```

`FactorAnalysis.sessions`、`membership` 与 `horizons` 给出交易日、分组矩阵和收益期限。`compare` 返回每组的 `GroupComparison`，可查看 `theoretical_return`、`net_return`、`missing_windows` 和 `account`。参见[分组回测](guide/factors.md)。

### 账户摘要与参数搜索

```{eval-rst}
.. py:class:: doribt.AccountSummary

.. autoattribute:: doribt.AccountSummary.parameters

.. automethod:: doribt.AccountSummary.to_dict

.. automethod:: doribt.Backtest.search

.. automethod:: doribt.Backtest.walk_forward

.. py:class:: doribt.SearchStudy

.. automethod:: doribt.SearchStudy.summary

.. automethod:: doribt.SearchStudy.best

.. automethod:: doribt.SearchStudy.stability

.. automethod:: doribt.SearchStudy.sensitivity

.. automethod:: doribt.SearchStudy.rerun

.. automethod:: doribt.SearchStudy.holdout

.. py:class:: doribt.SearchTrial

.. autoattribute:: doribt.SearchTrial.parameters

.. autoattribute:: doribt.SearchTrial.stats

.. automethod:: doribt.SearchTrial.to_dict

.. py:class:: doribt.WalkForwardFold
```

`AccountSummary.stats` 为请求的指标，`parameters` 是参数副本，`order_reasons` 和 `intent_reasons` 区分成交限制与未完成目标。`SearchStudy.trials` 为按试验顺序排列的 `SearchTrial`。每组可查 `number`、`index`、`parameters`、`status`、`account`、`stats`、`error` 和 `target_sha256`。滚动验证按窗口返回 `WalkForwardFold`，包含训练入选试验 `winner`、样本外摘要 `test`、试验数 `trials`、失败与跳过数 `failed` 和 `skipped`。见[搜索与复跑示例](guide/search.md)。

### 运行配置

```{eval-rst}
.. autoclass:: doribt.RunConfig

.. automethod:: doribt.RunConfig.from_dict

.. automethod:: doribt.RunConfig.to_dict

.. automethod:: doribt.RunConfig.schema
```

默认初始资金 100,000 元，使用 `Costs()`、`BarExecution()` 和 Python 后端。`to_dict` 输出扁平配置，`from_dict` 恢复配置。`schema()` 返回 `ParameterSet`，可查看字段、默认值与单位。参见[配置与参数](guide/parameters.md)。

```{eval-rst}
.. autoclass:: doribt.Costs

.. autoclass:: doribt.BarExecution

.. autoclass:: doribt.FixedTicks

.. autoclass:: doribt.FixedBps

.. autoclass:: doribt.VolumeImpact
```

佣金按小数比例输入，单笔最低佣金单位为元，二者均允许零。`participation` 是每根 bar 的最大成交参与率，取值为 `(0, 1]`，默认 5%。`FixedTicks` 指定整数档位，`FixedBps` 指定基点，`VolumeImpact` 按参与率平方计算冲击。

使用 `RunConfig` 时，在 `BarExecution(slippage=...)` 配置滑点，`Costs.slippage_ticks` 保持零。`slippage_policy="strict"` 拒绝越界，`"cap"` 截到行情边界，`"cost"` 保留完整滑点成本。用户限价、成交资格和资金约束仍生效。详见[滑点契约](minute-execution.md)。

## 行情与规则

```{eval-rst}
.. py:class:: doribt.MarketData
```

以下工厂方法都返回 `MarketData`。`sessions` 是交易日序列，`timeline` 是完整 bar 时间轴，`symbols` 保留证券声明顺序。`fingerprint` 是行情、规则、来源等输入的摘要。日线和分钟的字段见[数据契约](data-contract.md)。

### 从已有数据导入

```{eval-rst}
.. automethod:: doribt.MarketData.from_arrays
```

仅用于日线。矩阵形状为 `(len(calendar), len(instruments))`。开高低收为未复权元价，成交量为整数股或份。每个矩阵都要按相同的交易日和证券顺序排列。输入经校验后保存独立快照，`bars` 为按需读取的只读序列。

```{eval-rst}
.. py:class:: doribt.TradingStatus
```

状态统一时可传枚举或字符串，逐格指定时传整数矩阵。不能用单个整数替代统一状态。

| 枚举 | 字符串 | 矩阵值 | 日线估值与成交量 |
| --- | --- | ---: | --- |
| `TRADING` | `trading` | 0 | 正的 OHLC，成交量非负 |
| `SUSPENDED` | `suspended` | 1 | 显式估值，成交量零 |
| `UNLISTED` | `unlisted` | 2 | 矩阵价格填 `NaN`，成交量零 |
| `DELISTED` | `delisted` | 3 | 矩阵价格填 `NaN`，成交量零 |

`upper_limit` 和 `lower_limit` 必须同时提供。整张表无限价时两者都传 `None`，局部无限价时对应两格均填 `np.nan`。价格零不能代替空值。详见[矩阵示例](guide/data.md)。

```{eval-rst}
.. automethod:: doribt.MarketData.from_records

.. automethod:: doribt.MarketData.from_csv

.. automethod:: doribt.MarketData.from_minutes
```

字典行和 UTF-8 CSV 按 `session` 与 `symbol` 对齐。分钟行使用带 `+08:00` 偏移的结束时间 `timestamp` 和 `phase`。`frequency` 取 `"1min"` 或 `"5min"`，必须覆盖全部时段网格。详见[分钟输入](guide/minutes.md)。

```{eval-rst}
.. py:class:: doribt.MinuteClock

.. automethod:: doribt.MinuteClock.build

.. automethod:: doribt.MarketData.day_index

.. automethod:: doribt.MarketData.prices
```

`MinuteClock.build` 根据给定交易日构造分钟网格，不推算节假日。`data.day_index(i)` 将 bar 下标映射到从零开始的交易日下标。`data.prices("close")` 返回原始价只读矩阵，也支持 `open`、`high`、`low`。选择 `adjustment="asof"` 时必填 `as_of`，视图只包含截至指定交易日的行。

### 下载和检查日线

```{eval-rst}
.. automethod:: doribt.MarketData.from_doridata
```

安装 `doribt[doridata]` 后可获取未复权日线。`facts` 是逐证券逐日的 `doridata.SessionFacts`，`policy` 控制候选与核验来源。`facts_source` 与实际选用的行情来源写入运行记录。北交所默认 `bj_code_mode="trading"`，使用新代码存放整段历史的来源可改为 `"canonical"`。`actions` 与 `adjustments` 分别是公司行动和调整因子。详见[日线来源与覆盖检查](guide/data.md)。

```{eval-rst}
.. autofunction:: doribt.inspect_daily_records

.. autoclass:: doribt.CoverageIssue
```

检查字典行并返回 `CoverageIssue` 元组。每项提供 `symbol`、`session`、`field` 与 `detail`。`known_status` 的键是 `(symbol, session)`，其中 `session` 为 `datetime.date`，用于说明缺行或检查状态冲突。空元组表明此次检查未发现问题，完整校验仍由 `MarketData` 执行。

### 交易规则、公司行动和研究价格

```{eval-rst}
.. autoclass:: doribt.Instrument

.. autofunction:: doribt.china_rules

.. autoclass:: doribt.TradingRule

.. autoclass:: doribt.RulePeriod

.. autoclass:: doribt.RuleBook

.. automethod:: doribt.RuleBook.at

.. automethod:: doribt.RuleBook.provenance
```

`Instrument.kind` 取 `"stock"` 或 `"etf"`。`china_rules` 按明确分类和日期生成 `RuleBook`。`rules.at(symbol, session)` 接收 `datetime.date`，返回包含当日 `rule` 与来源的 `RulePeriod`，缺规则时报错。`provenance()` 返回规则版本、分类与覆盖声明。参见[沪深北市场规则](china-market.md)。

```{eval-rst}
.. autoclass:: doribt.RiskWarningPeriod

.. autoclass:: doribt.RuleOverride

.. automethod:: doribt.RuleBook.with_overrides
```

通过 `risk_warnings` 声明有来源的风险警示区间。`RuleOverride` 可以按证券或分类覆盖指定日期闭区间内的字段。证券层优先于分类层，同级同字段重叠会报错。`with_overrides` 返回独立规则簿。见[按证券和日期覆盖规则](china-market.md#按证券和日期覆盖规则)。

```{eval-rst}
.. autoclass:: doribt.CorporateAction

.. autoclass:: doribt.PriceAdjustment

.. autoexception:: doribt.UnsupportedCorporateAction
```

`CorporateAction` 描述登记、除权、派发和可卖等账户事件。`PriceAdjustment` 只用于按当时可知信息构造研究价格。引擎无法按支持的规则结算某项行动时，可能抛出 `UnsupportedCorporateAction`，它继承 `ValueError`。参见[公司行动](corporate-actions.md)和[研究价格](data-contract.md#按决策时点复权的研究视图)。

## 策略上下文与目标

```{eval-rst}
.. py:class:: doribt.Context

.. automethod:: doribt.Context.history

.. automethod:: doribt.Context.history_matrix
```

引擎在决策时点传入 `ctx`。`session`、`now`、`bar_index` 标识当前交易日、bar 时点与从零开始的下标。`ctx.account` 是账户视图。请在回调中读取 `ctx.orders`、`ctx.intents`，回调结束后不能再发单或写入记录。

`history` 返回单只证券的一维窗口，`history_matrix` 返回按 `ctx.symbols` 排列的二维窗口，均含当前已完成的 bar。`bars=None` 表示全部已知历史，样本不足时只返回已有行。默认收盘价，支持 OHLC 原始价与 `adjustment="asof"`。

```{eval-rst}
.. automethod:: doribt.Context.order

.. automethod:: doribt.Context.cancel_order

.. automethod:: doribt.Context.target_positions

.. automethod:: doribt.Context.target_weights

.. automethod:: doribt.Context.cancel

.. automethod:: doribt.Context.record
```

使用 `RunConfig` 或 `BarExecution` 时，请区分下面三种返回值。

| 调用 | 数量和时点 | 返回值 |
| --- | --- | --- |
| `ctx.order` | 数量为有符号股数或份额，正买负卖，不能为零 | 一个订单 ID，用 `ctx.cancel_order(order_id)` 撤销余量 |
| `ctx.target_positions` | 目标为非负绝对数量，省略的证券保留原目标 | 按输入映射顺序返回意图 ID 元组 |
| `ctx.target_weights` | 全组合权重，省略证券为零，合计不超过 1 | 按 `ctx.symbols` 顺序返回意图 ID 元组。`rebalance=False` 且权重与定量模式均未改变时返回 `()` |

日线回测若同时省略 `config` 和 `execution`，`ctx.order` 只支持默认有效期的市价委托，返回意图 ID，使用 `ctx.cancel(intent_id)` 撤销。需要按订单 ID 撤销余量时，请显式设置 `RunConfig` 或 `BarExecution`。

取消持续目标要把**单个**意图 ID 传给 `ctx.cancel(intent_id)`。固定买单的 `max_spend` 以元限制含费用总支出，`limit_price` 限制每股或每份成交价。`valid_for` 默认 `"next_bar"`，日内有效可用 `"day"`。`ctx.record` 将命名数值记录在当前决策时点。详见[策略教程](guide/strategies.md)与[订单有效期](execution-model.md)。

```{eval-rst}
.. autoclass:: doribt.WeightTargets

.. automethod:: doribt.WeightTargets.validate

.. autoclass:: doribt.PositionTargets

.. automethod:: doribt.PositionTargets.validate
```

`sessions` 要与 `data.timeline` 完全对齐，值按证券代码映射到一维序列。`validate(data)` 校验时间轴、证券和部件来源。数量以股或份计，权重最多六位小数。默认 `sizing="close"` 按当前收盘定量，`"execution"` 在下一 bar 开盘成交前统一估值、定量一次。`rebalance=True` 每根 bar 重算，不能同时指定非空 `rebalance_on`。用 `rebalance_on` 可在权重变化之外指定重算时点。详见[预计算目标](scheduled-execution.md)。

## 参数与研究扩展

```{eval-rst}
.. autoclass:: doribt.Parameter

.. automethod:: doribt.Parameter.validate

.. automethod:: doribt.Parameter.to_dict

.. autoclass:: doribt.ParameterSet

.. automethod:: doribt.ParameterSet.to_dict

.. automethod:: doribt.ParameterSet.resolve
```

`Parameter` 声明单个参数的类型、默认值、范围、步长和选项。`ParameterSet.resolve` 校验调用者的输入并返回填好默认值的字典。跨字段逻辑由策略检查。见[运行配置与参数](guide/parameters.md)。

```{eval-rst}
.. autoclass:: doribt.ResearchOutput

.. automethod:: doribt.ResearchOutput.validate

.. automethod:: doribt.ResearchOutput.to_dict

.. autoclass:: doribt.Metric

.. autoclass:: doribt.Series

.. autoclass:: doribt.Table
```

`Metric` 保存带说明与单位的标量。`Series` 必须与完整结果时间轴对齐，`Table` 的各行使用相同列。`ResearchOutput` 组合三类对象，用 `validate(result.sessions)` 检查，`to_dict()` 取得可序列化内容。参见[扩展教程](guide/extensions.md)。

## 结果分析与导出

```{eval-rst}
.. py:class:: doribt.BacktestResult

.. py:class:: doribt.RunInfo

.. automethod:: doribt.RunInfo.to_dict
```

`result.sessions` 为完整结果时间轴，列顺序见 `result.symbols`。`equity`、`cash` 等便利属性以元计，`*_units` 为万分之一元的整数。`holdings`、`sellable` 分别是持仓量和可卖量。`data_fingerprint` 对应行情输入。`run_info.fingerprint` 标识运行信息，`run_info.to_dict()` 提供配置、策略来源、版本及[实际执行计划](scheduled-execution.md)。

```{eval-rst}
.. autoclass:: doribt.Benchmark

.. automethod:: doribt.Benchmark.validate

.. automethod:: doribt.BacktestResult.stats

.. automethod:: doribt.BacktestResult.summary

.. automethod:: doribt.BacktestResult.report

.. automethod:: doribt.BacktestResult.plot

.. automethod:: doribt.BacktestResult.export

.. automethod:: doribt.BacktestResult.analyze

.. automethod:: doribt.BacktestResult.with_outputs

.. py:class:: doribt.ResearchReport

.. automethod:: doribt.ResearchReport.to_dict
```

- `stats()` 返回逐 bar 统计字典，默认不年化。`report()` 按日末汇总，默认按 252 个交易日年化，返回 `ResearchReport`。`Benchmark` 的价格与结果时间轴须对齐。
- `plot()` 返回 Matplotlib 图形，需要 `doribt[plot]`。`export` 返回新建的报告目录路径。`daily=True` 增加日频报告，`plot=True` 增加图表。
- `analyze` 和 `with_outputs` 返回附带研究输出的新结果，已有命名空间不能被覆盖。参见[指标、账本和导出契约](results.md)。

### 从意图查到成交

```{eval-rst}
.. py:class:: doribt.IntentRecord

.. py:class:: doribt.Order

.. py:class:: doribt.Fill

.. py:class:: doribt.Reason
```

| 集合 | 记录 | 核对方式 |
| --- | --- | --- |
| `result.intents` | `IntentRecord` | 用 `intent_id` 追踪持续目标及定量时点。等待开盘定量时 `quantity` 可为 `None` |
| `result.orders` | `Order` | 查看 `order_id`、`status`、`filled`、`remaining` 与 `reason`。数量带方向 |
| `result.fills` | `Fill` | 用 `order_id` 对应委托。一张委托可以有多笔成交，`price` 与 `fees` 单位为元 |

`Reason` 是字符串枚举。常见值有 `Reason.SUSPENDED`、`Reason.INSUFFICIENT_CASH`、`Reason.PARTICIPATION_LIMIT` 和 `Reason.DAILY_BUY_LIMIT`。请结合实际成交与剩余数量判断结果。`slippage_cost` 已体现在成交价里，不再从权益中扣除。

### 权益与税务记录

```{eval-rst}
.. py:class:: doribt.EntitlementRecord

.. py:class:: doribt.CorporateEvent

.. py:class:: doribt.TaxLotRecord

.. py:class:: doribt.TaxRecord

.. py:class:: doribt.TaxPayment
```

| 集合 | 记录 | 主要内容 |
| --- | --- | --- |
| `result.entitlements` | `EntitlementRecord` | 登记日数量、现金与股份权益、入账状态 |
| `result.corporate_events` | `CorporateEvent` | 行动标识、日期、事件类型、数量与金额 |
| `result.tax_lots` | `TaxLotRecord` | 批次、取得日、数量和关联收入 |
| `result.taxes` | `TaxRecord` | 应税事件的计税日期、应付和已付金额 |
| `result.tax_payments` | `TaxPayment` | 按行动标识和日期记录的实际支付金额 |

按 `action_id` 对照同一公司行动的权益、计税和支付。未到账的股份、应收股息和应付税款也会影响权益。参见[分红送转与税务](corporate-actions.md)。

## 数据转换与复核

以下辅助方法适合检查输入、导出内容或诊断差异。常规回测只需调用前面的工厂、运行和结果接口。

```{eval-rst}
.. automethod:: doribt.Metric.to_dict

.. automethod:: doribt.Series.to_dict

.. automethod:: doribt.Table.to_dict
```

将指标、曲线或表格分别转换成字典。要同时取得整个命名空间，使用 `ResearchOutput.to_dict()`。

```{eval-rst}
.. automethod:: doribt.RiskWarningPeriod.override

.. automethod:: doribt.RuleOverride.to_dict

.. automethod:: doribt.RulePeriod.to_dict

.. automethod:: doribt.CorporateAction.to_dict
```

`override(profiles)` 根据证券分类把已声明的风险警示区间转为 `RuleOverride`。通常直接向 `china_rules` 传入 `risk_warnings` 即可。后三个方法分别返回覆盖项、单段规则或公司行动的字段字典。

```{eval-rst}
.. automethod:: doribt.Costs.compile

.. automethod:: doribt.BarExecution.compile
```

返回供数值内核读取的整数数组。保存和复用运行配置时用 `RunConfig.to_dict()` 和 `RunConfig.from_dict(...)`，避免依赖内部数组布局。

```{eval-rst}
.. automethod:: doribt.Fill.from_order
```

使用给定的 `fill_id` 和订单的累计成交量、价格、费用构造一条记录。遇到部分成交时，应直接读取 `result.fills`，它保留每笔实际成交。仅从订单汇总无法还原每笔的时点、参考价和费用分摊。
