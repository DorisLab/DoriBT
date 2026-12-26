# 因子评价与分组回测

因子把哪些股票排在前面，随后这些股票的收益如何，按实际交易规则能否买到，是三件需要分别检查的事。下载 {download}`factor_research.py <../../examples/factor_research.py>`，用其中的人工行情运行下面各段。

## 在指定日期内评价

```python
from doribt import Backtest, RunConfig, StrategyInputs
from factor_research import sample

engine = Backtest(sample(), config=RunConfig())
x = StrategyInputs(engine)
factor = x.close.returns(20)
analysis = factor.evaluate(horizons=[1, 5, 10, 20], groups=5)
print(analysis.coverage()[20])
print(analysis.rank_ic()[5][20])
for row in analysis.decay():
    print(row["horizon"], row["ic"], row["rank_ic"], row["rank_icir"])
```

这里的 20 日动量在第 21 个交易日才有分值。`analysis.sessions` 是评价日期，`analysis.membership` 的列按 `x.symbols` 排列。若输入为分钟线，`returns(20)` 表示过去 20 根 K 线的涨跌，每个交易日只取最后一根的分值。`horizons` 一律是交易日数。

| 输出 | 阅读方式 |
| --- | --- |
| `coverage()` | 每日正常交易数、有效分值数及其比率。`paired` 记录各期限同时有分值和收益的证券数。没有到期日时为 `None` |
| `ic()[h]` | 分值与未来 h 日收益的截面 Pearson 相关系数，按评价日期对齐 |
| `rank_ic()[h]` | 仅对有效配对重新排名，同分取平均名次，再求相关系数 |
| `decay()` | 各期限的有效对数、有效天数、日均 IC、日均 Rank IC、各自的 ICIR、各组日均收益和同日高低组差 |
| `group_returns()` | 每个完整日期窗口及组别的成员数、实际可观察数和这些样本的等权平均收益 |
| `turnover()` | 相邻两天组内等权目标的单边换手，包含现金权重。首日为空，未计价格漂移和实际成交 |

未来收益是第 `t+h` 日收盘价除以第 `t` 日收盘价减一，要求两端正常交易。默认原价。`evaluate(adjustment="chain")` 单独设置标签的[复权口径](analysis.md)，不会改写已有分值。价格收益不含账户税务和交易费用。

相关性至少需要两对样本，两边都要有变化。ICIR 使用日均 IC 除以日 IC 的样本标准差，Rank ICIR 同理，不再年化。有效日不足两天或标准差接近浮点零时比率为空。较长期限的相邻标签窗口可能重叠，不能把它们看作相互独立的样本。

```python
train_end = engine.data.sessions[79]
train = factor.evaluate(
    horizons=[5, 20],
    groups=5,
    start=engine.data.sessions[0],
    end=train_end,
)
assert train.rank_ic()[5][-5:] == (None,) * 5
assert all(row["end"] <= train_end.isoformat() for row in train.group_returns())
```

`start` 和 `end` 均须为已提供的交易日，包含首尾。收益终点越过截止日的标签会被剔除。这个区间用于检验已经生成的因子，不能消除自写分值中的前视偏差。选参需要把测试期行情隔离时，使用[留出期与滚动验证](search.md)。

## 先分组，再看未来

分组仅使用当天有效分值。按分值从高到低排序，同分按证券代码升序。若有效数为 n、组数为 g、从 0 开始的顺序为 i，组号为 `g - floor(i × g / n)`。最高组为 g，最低组为 1。有效数少于组数时全体不入组，组号 0 表示未入组。组数不得大于证券总数。

```python
rows = [
    r
    for r in analysis.group_returns()
    if r["horizon"] == 5 and r["date"] == analysis.sessions[20].isoformat()
]
assert [row["members"] for row in rows] == [4] * 5
print(rows[-1])
```

若高分组原有 4 只，其中 1 只在终点停牌，成员数仍为 4，可观察数为 3。描述均值只使用这 3 只，并且不会从其他组找一只补进来。请先核对覆盖率，尤其留意停牌和摘牌带来的选择偏差。高低组差是当日两组均有有效均值时的差值，不假设可以卖空。

## 用真实账户核对

```python
pairs = analysis.compare(engine, horizon=5, budget=0.9)
for pair in pairs:
    print(
        pair.group,
        pair.theoretical_return,
        pair.net_return,
        pair.account.stats["total_fees"],
        dict(pair.account.order_reasons),
    )

ledger = analysis.backtest(engine, group=5, horizon=5, budget=0.9)
assert ledger.run_info.fingerprint == pairs[-1].account.run_fingerprint
assert ledger.report().stats["total_return"] == pairs[-1].net_return
```

`compare` 必须使用相同行情和已评价的期限。它从评价首日收盘开始，每隔 h 个交易日发出一次等权目标。只比较完整且互不重叠的窗口。若有 120 天、h 为 5，则有 23 个完整窗口，账户截止第 116 日。无有效分组时目标为现金，`cash_windows` 记下这样的窗口数。

- **理论复合收益**按各窗口起止收盘价、同组成员和相同权重预算复合。每只权重向下取到百万分之一，剩余为现金。任一有权重的成员缺少收益时，`missing_windows` 记录缺口，`theoretical_return` 返回 `None`，避免按可观察股票重新分配整段资金。
- **账户净收益**来自逐组独立的 `Backtest`。第一个可执行时点为决策后的下一根 K 线，成交使用下一根开盘参考价、该根最终容量与实际配置。未成交目标按引擎规则处理，分红、税费和可卖数量随账本更新。最后一个交易日按收盘估值，不强制平仓。

两列差额还包含成交时间、申报取整、可买数量和价格口径等影响。用 `backtest` 打开某组的完整账本，逐笔查看 `orders`、`fills` 和 `intents`。本例采用合成行情，结果只用于演示计算和对账。
