# 分钟成交与滑点

日线与分钟 `BarExecution` 均以决策后的下一根 bar 开盘价作为成交参考价，用该 bar 的最终成交量限制容量，策略到 bar 结束才看到成交。结果的 `run_info.to_dict()["execution"]` 记录这些假设。这一口径无法还原真实开盘集合竞价的可成交量。

使用 `RunConfig` 时，日线和分钟均由 `BarExecution` 控制成交量、滑点和订单有效期。本页定义 bar 级模拟的完整行为。

## 数据与时间

`MarketData.from_minutes(records, calendar=..., frequency="1min", ...)` 接收原始 OHLC、股数单位成交量、明确涨跌停价和交易状态。每行额外提供带 +08:00 的区间结束 `timestamp` 和 `phase`（continuous / auction）。支持 1min、5min；一轮回测只能一种频率。完整交易日网格为上午 09:30–11:30、下午 13:00–15:00，缺行报错，停牌必须显式给零量估值。午休不生成行；集合竞价保留估值但不模拟成交，跨越竞价边界的区间须标记 auction。日历由提供方保证是实际交易日。

交易日与分钟位置分离。`ctx.session` 是交易日，`ctx.now` 是已完成 bar 的时间，`ctx.bar_index` 是 bar 序号。T+N 按提供的交易日推进；公司行动开盘处理一次、股息税与登记权益日终处理一次。历史只包含已完成 bar；分钟复权的因子可知日期沿用日级声明。

完成 bar 后提交订单，最早下一 bar 执行。参考下一 bar 开盘价、加入不利滑点，用该 bar 最终成交量限制参与率；成交记录时间为该 bar 结束；策略在此时观察到本 bar 的成交结果。

## 订单与账户

`ctx.order(symbol, quantity, valid_for="next_bar" | "day", limit_price=None, max_spend=None)` 返回订单 ID；`ctx.cancel_order(id)` 撤销剩余量。同标的允许多单，共用本 bar 成交容量，先卖后买、同方向按提交顺序。买卖的申报数量先按板块检查；部分成交按单股记录，不将余量误当成新申报再按整手拒绝。

DAY 的有效期为首个可执行 bar 所属交易日，午休保留、该日结束到期；next_bar 在下一 bar 尝试一次后到期。最后一根 bar 提交的订单保留未执行记录。一个订单可以多次成交，订单记录汇总成交金额/费用和状态，Fill 保留逐笔价格/时间；最低佣金按同一订单的累计成交金额算增量。印花税和过户费按每笔成交计算并取分。

直接股数单返回 order_id，撤销使用 `cancel_order`；持仓／权重目标返回 intent_id，撤销继续使用 `cancel`。两种 ID 不能混用。`ctx.orders`／`ctx.intents` 应在当前回调内查询并保留返回的不可变记录；不查询时不构造整份历史。`result.orders` 的 `price` 是累计成交均价，逐笔精确价格以 `result.fills` 为准。

跨日后余量是新子单，按下一交易日生效的规则和剩余日额度申报。可买数量向合法步长下取整；不足最小申报量的残差保留为未满足目标，不暗中超买。卖出整仓可以按规则清理零股。bar 成交金额保留万分之一元精度（小份额 ETF 部分成交可能产生不足分的金额），费用按分舍入。

挂单占用现金或可卖股数，撤单／到期／成交释放。买入市场单按提交时已知价格和滑点估算冻结额，最多占用当时可用现金；限价买单按限价预留。跳空后允许补用未占用现金，不能挪用其他订单冻结资金或应付税款。`max_spend` 才是明确的买单累计支出上限，包含费用，多次部分成交不重置。资金不足允许部分成交，未成交量继续受有效期约束。

卖单不得超卖；T+1 的未解锁股份不能冻结为可卖股份。目标持仓跨日保留。前一张子单全成后，下一根 bar 可继续拆单。例如同日 09:40 和 09:45 可分别成交创业板 30 万股和 10 万股。部分成交时沿用未成交的余单，替换目标时撤销原子单。子单被拒或到期后，同一持续目标等下一交易日重试。日终子单到期不等于放弃目标。直接股数单与目标子单共享资源和成交量。权重目标的 `sizing="execution"` 按下一 bar 开盘统一定量一次，再按同一规则执行；详见[定量与资金契约](execution-model.md)。

`RuleOverride` 可按证券/profile 与日期把 `settlement_days` 设为 0 或 1。
新买入批次按成交日规则固定可卖日，覆盖到期不会追溯修改该批次。
T+1 底仓卖出后再买回，当日可卖底仓已经消耗，不能立即再卖买回份额。
规则覆盖及原生 T+0 ETF 的人工对照见[分钟做 T 教程](guide/minutes.md#分钟做-t-与日期化覆盖)。

## 费用、滑点与失败

`Costs` 管理费用；`BarExecution(participation=.05, slippage=FixedBps(5))` 管理容量和滑点，另外支持 FixedTicks、VolumeImpact。滑点先按买入加价、卖出减价计算，并向不利方向对齐 tick。成交量冲击使用本 bar 已使用量加本次拟成交量的参与率平方，系数是调用者的研究假设。

`slippage_policy` 决定滑点后的价格如何处理，适用于上述三种模型：

| 取值 | 越过 bar 高低价或当日涨跌停价时 | 适用假设 |
| --- | --- | --- |
| `strict`（默认） | 本次不成交，记录 `price_out_of_range` | 要求模拟成交价处于历史价格范围内 |
| `cap` | 将价格截到 bar 区间与当日涨跌停区间的交集 | 将滑点限定在历史价格范围内 |
| `cost` | 保留完整滑点，允许模拟结算价越界 | 将滑点视为研究成本，避免仅因越界取消交易 |

例如开盘价与最高价都是 10 元，买入滑点 0.02 元：`strict` 不成交，`cap` 以 10 元结算，`cost` 以 10.02 元结算。最低价卖出同理；日涨跌停边界也使用同一策略。

三种策略都先按原始开盘价和行情状态判断成交资格。停牌、无量、竞价，以及开盘已在涨停价时买入／跌停价时卖出的阻断不变；也不放宽 T+1、持仓、共享量限和资金约束。`cost` 允许的是**滑点后的模拟结算价**越界，不能据此推断涨停可以买到或跌停可以卖出。

显式 `limit_price` 仍保护最终结算价，超过限价返回 `limit_price`，不会为满足用户限价自动截价。结算价必须为正。买入可负担数量、成交金额及按金额计算的税费均使用最终结算价，因此增加成本仍可能因资金或明确支出上限不足而减少数量。收盘委托用提交时已知价格及完整滑点估算冻结额；开盘定量的子单用该开盘价和费用估算，不提前使用当前 bar 的成交量或高低价。`cap` 在实际撮合时用截价后的价格计算可买量。

`Fill.reference_price` 记录滑点前的开盘参考价，`Fill.price` 是最终模拟结算价；两者的差额乘有符号成交数量得到 `Fill.slippage_cost`。该成本已经计入成交金额，不是单独收取的手续费，不能再次从现金扣除。`run_info` 和导出记录保留边界策略与参考价，详见[结果契约](results.md)。

滑点通过 `BarExecution.slippage` 配置，不能同时设置非零 `Costs.slippage_ticks`。冲击系数由调用者指定，不静默推断真实冲击或卖出可用量。

当前限价是成交价格保护，参考价仍是下一 bar 开盘加滑点；不模拟盘中触价、队列优先或竞价撤单规则。冻结字段记录完成 bar、策略回调前的状态；回调内连续提交仍由 broker 的即时余额控制。`stats()` 保留输入 bar 口径且不默认年化；`report()` 按日末采样，默认每年 252 个交易日。

```python
from doribt import Backtest, BarExecution, FixedBps, RunConfig

# data 为调用者已准备的 MarketData；完整示例见下文。


def strategy(ctx):
    if ctx.bar_index == 0:
        ctx.order("DEMO", 1000, valid_for="day")


result = Backtest(
    data,
    config=RunConfig(execution=BarExecution(participation=0.05, slippage=FixedBps(5))),
).run(strategy)
print(result.stats())
```

预计算目标使用 `WeightTargets(sessions=data.timeline, weights=...)`。`data.sessions` 保留唯一交易日；`data.timeline` 是 bar 结束时点。分钟 `prices(as_of=...)` 必须传带时区的具体结束时点。

完整可运行脚本见[分钟教程](guide/minutes.md)，预计算优化与边界见[分段执行](scheduled-execution.md)。
