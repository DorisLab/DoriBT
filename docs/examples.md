# 可运行示例

先[安装包](guide/install.md)。可直接在源码根目录执行下列命令，也可在空目录下新建 `examples` 文件夹，把下载的脚本放入其中，在它的上一级目录执行命令。免费行情示例从腾讯下载中芯国际日线。其余示例可使用随附行情或自备 CSV 离线运行。

所有回测示例从顶层 `doribt` 导入，统一使用 `RunConfig`。Numba 示例加 `--backend numba`，并预先安装对应 extra。需要 `strategies.py` 的示例请把它一同放进 `examples` 文件夹。

| 场景 | 命令 | 阅读重点 | 脚本 |
| --- | --- | --- | --- |
| [快速回测示例](guide/quickstart.md) | `python examples/doridata_daily.py` | 腾讯日线、收盘信号、次日成交和逐笔费用，需要 `doribt[doridata]` | {download}`下载 <../examples/doridata_daily.py>` |
| 三日离线回测 | `python examples/quickstart.py` | 三日输入、下一 bar 执行与费用 | {download}`下载 <../examples/quickstart.py>` |
| [日线矩阵](guide/data.md) | `python examples/daily_arrays.py` | 两只 ETF 的列顺序、停牌、估值和逐日持仓 | {download}`下载 <../examples/daily_arrays.py>` |
| 北交所换码 | `python examples/bse_history.py` | 人工行情、代码与持仓连续性，需安装 `doribt[doridata]` | {download}`下载 <../examples/bse_history.py>` |
| 换股 | `python examples/share_exchange.py` | 原持仓、待换股份与继受证券的估值和可卖日期 | {download}`下载 <../examples/share_exchange.py>` |
| CSV 行情 | `python examples/csv_backtest.py` | 先按[数据教程](guide/data.md)准备工作目录的 bars.csv | {download}`下载 <../examples/csv_backtest.py>` |
| 预计算均线 | `python examples/sma.py` | 不含未来信息的窗口、WeightTargets | {download}`下载 <../examples/sma.py>` |
| [动量与因子分组](guide/factors.md) | `python examples/factor_research.py` | 20 只合成股票、动量与波动、Rank IC、分组账本 | {download}`下载 <../examples/factor_research.py>` |
| [参数搜索](guide/search.md) | `python examples/parameter_search.py` | 15 组网格、费用压力测试、留出集、断点恢复，需同目录的 factor_research.py | {download}`下载 <../examples/parameter_search.py>` |
| [组合策略部件](guide/components.md) | `python examples/components.py` | 复用选股与择时，对照固定份额与风险上限，依赖同目录 strategies.py | {download}`下载 <../examples/components.py>` |
| [定期决策](guide/strategies.md) | `python examples/decision_schedule.py` | 每五个交易日读取全市场窗口，使用实际持仓，依赖同目录 strategies.py | {download}`下载 <../examples/decision_schedule.py>` |
| {ref}`独立账户 <batch>` | `python examples/target_batch.py` | 指定再平衡日，换资金复用行情，依赖同目录 strategies.py | {download}`下载 <../examples/target_batch.py>` |
| 非活动证券 | `python examples/inactive_weights.py --backend numba` | 上市前零目标、两种规则覆盖和实际编译计划 | {download}`下载 <../examples/inactive_weights.py>` |
| 买入持有／均线／轮动 | `python examples/strategies.py` | 同一数据的函数策略与共享资金 | {download}`下载 <../examples/strategies.py>` |
| 分钟订单 | `python examples/minute.py` | 部分成交、T+1、累计佣金 | {download}`下载 <../examples/minute.py>` |
| 分钟做 T | `python examples/intraday_t.py` | T+0 情景、原生 T+0 ETF 与 T+1 底仓，逐笔费用与来源 | {download}`下载 <../examples/intraday_t.py>` |
| 滑点边界 | `python examples/slippage.py` | 高点买入／低点卖出、三种边界策略与成本 | {download}`下载 <../examples/slippage.py>` |
| 目标与预算 | `python examples/target_sizing.py` | 跳空时的股数目标、收盘／开盘定量与明确支出上限 | {download}`下载 <../examples/target_sizing.py>` |
| 分钟预计算 | `python examples/minute.py --precomputed` | PositionTargets 和事件分段 | {download}`下载 <../examples/minute.py>` |
| 数据字段 | `python examples/market_data.py` | 状态、规则与数据指纹 | {download}`下载 <../examples/market_data.py>` |
| 分红送转 | `python examples/dividends.py` | 现金／股份分日到账、税务 | {download}`下载 <../examples/dividends.py>` |
| 多证券日限额 | `python examples/order_limits.py` | 核对未撤买单、拒单及分日成交 | {download}`下载 <../examples/order_limits.py>` |
| 历史规则 | `python examples/historical_rules.py` | 公开分派事实＋人工价格，原始价与时点复权 | {download}`下载 <../examples/historical_rules.py>` |

## 参数化研究

`research.py` 导入同目录的 `strategies.py`，请保留两个文件。安装 `doribt[plot]` 后运行：

```sh
python examples/research.py --plot --output my-report
```

`my-report` 必须尚不存在。此示例包含参数声明、最低佣金配置、`ctx.record`、基准、自定义分析和日频导出。

```{literalinclude} ../examples/research.py
:language: python
```

{download}`下载 research.py <../examples/research.py>` · {download}`下载 strategies.py <../examples/strategies.py>`

其余脚本：[完整 examples 目录](https://github.com/DorisLab/DoriBT/tree/main/examples)。
