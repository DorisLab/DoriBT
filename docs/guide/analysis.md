# 账户摘要与数学计算

在同一份行情上比较两种调仓方式，先看各自赚了多少、付出多少费用、有没有买到预定数量。需要逐笔解释时，再打开对应账户的账本。

本页各段可以连在一起运行。下载 {download}`factor_research.py <../../examples/factor_research.py>` 放在脚本旁。它用整数构造 120 个虚构交易日和 20 只证券，只需基础包。

## 从价格写出组合

```python
from doribt import Backtest, RunConfig, StrategyInputs
from factor_research import sample

engine = Backtest(sample(), config=RunConfig())
x = StrategyInputs(engine)
momentum = x.close.returns(20)
volatility = x.close.returns(1).rolling_std(20)
score = momentum.rank() - volatility.rank()
selection = score.topk(10)
targets = selection.equal_weight(0.9)
result = engine.run(targets)
assert result.fills[0].session == x.timeline[21]
print(result.summary(metrics=["total_return", "total_fees"]).to_dict())
```

第 21 个收盘才有 20 个单期收益。先分别对动量和波动率作截面排名，用动量排名减去波动率排名，分数越高越优先。组合把 90% 的预算分给最多 10 只证券，首次委托最早在第 22 根 K 线执行。目标由普通的 `WeightTargets` 承载，行情指纹、表达式和输出摘要保存在 `run_info.to_dict()["strategy"]["composition"]`。

## 每个账户只取一行

```python
cases = {
    "变更时调仓": targets,
    "每天定量": selection.equal_weight(0.9, rebalance=True),
}
rows = engine.summarize_many(
    cases,
    parameters={"变更时调仓": {"daily": False}, "每天定量": {"daily": True}},
    metrics=["total_return", "max_drawdown", "turnover", "total_fees"],
)
for row in rows:
    print(row.name, row.parameters, dict(row.stats), dict(row.order_reasons))
    assert row.trading_days == 120
```

`summarize_many` 依输入顺序交付 `AccountSummary`。可选的 `parameters` 是与账户同名的 JSON 标签，不能改写已生成的目标。迭代器共用只读行情和本批全部目标，归纳后释放账本。若目标矩阵本身就很多，使用[参数搜索](search.md)分批构造。

`result.summary()` 对已有结果做同样的提取。`to_dict()` 返回独立的行，日期为 ISO 字符串，指标直接作为列，参数和原因保留为字典。可直接写 JSON，或交给已有的数据表工具。`run_fingerprint` 标识运行输入，`data_fingerprint` 标识行情，二者都不包含账户结果文件。

| 指标类别 | `metrics` 可选名称 |
| --- | --- |
| 收益与风险 | `total_return`、`annual_return`、`sharpe`、`sortino`、`annual_volatility`、`max_drawdown`、`return_periods` |
| 账户 | `final_equity`、`final_cash`、`turnover` |
| 费用与税款 | `total_fees`、`commission`、`stamp_duty`、`transfer_fee`、`dividend_tax`、`slippage_cost` |
| 成交与意图 | `order_count`、`fill_count`、`partial_order_count`、`unfilled_order_count`、`rejected_order_count`、`unfulfilled_intent_count` |

- 默认取总收益、年化收益、夏普、最大回撤、累计换手、交易费用与表中六项计数。`order_reasons` 统计限制原因，无明确原因的未完整成交委托按状态统计。`intent_reasons` 另记未完成的目标，包括替换和主动撤销。两类记录不能相加当作拒单数。
- 金额用元，收益和回撤用小数。统计沿用[日频报告](../results.md)，分钟数据只取每天最后一根，首日基准为初始资金。年化默认 `periods_per_year=252`、`risk_free_rate=0.0`。无定义的指标为 `None`。交易费用合计包含佣金、印花税和过户费。滑点已体现在成交价内，旧执行模型未记录参考价时返回 `None`。
- 只需部分指标时显式传 `metrics`。需要月收益、基准或持仓轮次时使用 `result.report()`。`result.stats()` 的周期是输入 K 线。

## 算子的时间与缺失约定

`Factor.values` 是只读浮点矩阵，行为 `x.timeline`，列为 `x.symbols`。收益、滞后和滚动窗口的单位均为 **K 线**，包含停牌行。5 分钟策略的 20 根 K 线并不等于 20 个交易日。

| 运算 | 约定 |
| --- | --- |
| `x.close`、`x.price("open")` | 原始价。停牌、未上市和摘牌置为 NaN，`x.prices()` 仍保留原始行情 |
| `x.factor(values, name="换手")` | 接收严格同形的 NumPy 实数矩阵，复制后再屏蔽非交易行。拒绝无穷、掩码数组、布尔和隐式广播 |
| `a + b`、`a - b`、`a * b`、`a / b` | 两个因子要来自同一份 `MarketData`，也可用有限标量。分母为零时结果为 NaN |
| `lag(n)`、`returns(n)` | 正整数滞后，收益为当前值除以滞后值减一。任一端缺失则缺失，中间停牌不压缩时间轴 |
| `rolling_sum(n)`、`rolling_mean(n)`、`rolling_std(n)`、`rolling_corr(b, n)` | 含当前行，默认需 n 个有效值。指定 `min_periods` 后忽略窗口内缺失，相关性只用成对观测。标准差支持 `ddof=0` 或 `1`，默认 0 |
| `where(selection)` | 排名前按证券池筛选。池外分值置为缺失 |
| `rank()`、`zscore()`、`winsorize(0.01, 0.99)` | 逐行跳过缺失值。默认升序平均名次除以有效数，`pct=False` 返回从 1 起的名次。零方差无法标准化。截尾采用线性插值分位数 |
| `a.corr(b)` | 返回每根 K 线的截面 Pearson 相关系数。有效对不足两组或存在常量时返回 NaN |
| `topk(k)`、`equal_weight(budget)` | 取最高 k 个有效分值，`largest=False` 取最低。并列按代码升序。预算在 [0, 1] 内，每只向下取到百万分之一，余量留作现金。空选对应零目标 |

```python
liquid = x.select(lambda inputs: inputs.volume >= 100_000)
scaled = score.where(liquid).winsorize(0.05, 0.95).zscore()
volume = x.factor(x.volume, name="股数")
assert volume.rolling_mean(5).values.shape == scaled.values.shape
assert scaled.corr(momentum).shape == (len(x.timeline),)
```

空选会发出清仓目标。若希望无信号时维持原目标，应明确构造持有序列或改用回调。停牌期间能否卖出仍由引擎判断。

## 研究价格和成交价

`x.price(adjustment="chain")` 从首日原价接续。发生除权时，从生效日起将对应证券的价格除以该次 `PriceAdjustment.factor`。例如原始价从 10 变为 9、单次因子为 0.9，则这两日的序列都是 10。此前数值不会被未来事件回写。若当日没有已知因子，计算报错。分钟输入沿用按日提供的可知日期。

只想在某个决策时点调整此前历史价格，可用[时点复权](../corporate-actions.md)。两种研究价的锚点不同。引擎始终用原始行情撮合，分红、税款和股份按账户事实入账。

自写的矩阵函数能看到传入的全部行。请在输入端按披露时间对齐财务数据，并用截断样本或扰动未来行检查历史决策。内置算子不会验证外部矩阵的可知时间。下一步可[搜索参数](search.md)或[评价因子](factors.md)。
