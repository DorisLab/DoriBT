# 可运行示例

先[安装包](guide/install.md)，下载仓库源码后，在仓库根目录执行下列命令。免费行情示例从腾讯下载中芯国际日线。其余示例可使用随附行情或自备 CSV 离线运行。

所有回测示例从顶层 `doribt` 导入，统一使用 `RunConfig`。Numba 示例加 `--backend numba`，并预先安装对应 extra。可单独下载脚本；带辅助模块的示例需同时下载依赖。

| 场景 | 命令 | 阅读重点 |
| --- | --- | --- |
| [快速回测示例](guide/quickstart.md) | `python examples/doridata_daily.py` | 腾讯日线、收盘信号、次日成交和逐笔费用，需要 `doribt[doridata]` |
| 三日离线回测 | `python examples/quickstart.py` | 三日输入、下一 bar 执行与费用 |
| [日线矩阵](guide/data.md) | `python examples/daily_arrays.py` | 两只 ETF 的列顺序、停牌、估值和逐日持仓 |
| 北交所换码 | `python examples/bse_history.py` | 人工行情、代码与持仓连续性，需安装 `doribt[doridata]` |
| 换股 | `python examples/share_exchange.py` | 原持仓、待换股份与继受证券的估值和可卖日期 |
| CSV 行情 | `python examples/csv_backtest.py` | 先按[数据教程](guide/data.md)准备工作目录的 bars.csv |
| 预计算均线 | `python examples/sma.py` | 不含未来信息的窗口、WeightTargets |
| [组合策略部件](guide/components.md) | `python examples/components.py` | 复用选股与择时，对照固定份额与风险上限，依赖同目录 strategies.py |
| [定期决策](guide/strategies.md) | `python examples/decision_schedule.py` | 每五个交易日读取全市场窗口，使用实际持仓，依赖同目录 strategies.py |
| {ref}`独立账户 <batch>` | `python examples/target_batch.py` | 指定再平衡日，换资金复用行情，依赖同目录 strategies.py |
| 非活动证券 | `python examples/inactive_weights.py --backend numba` | 上市前零目标、两种规则覆盖和实际编译计划 |
| 买入持有／均线／轮动 | `python examples/strategies.py` | 同一数据的函数策略与共享资金 |
| 分钟订单 | `python examples/minute.py` | 部分成交、T+1、累计佣金 |
| 分钟做 T | `python examples/intraday_t.py` | T+0 情景、原生 T+0 ETF 与 T+1 底仓，逐笔费用与来源 |
| 滑点边界 | `python examples/slippage.py` | 高点买入／低点卖出、三种边界策略与成本 |
| 目标与预算 | `python examples/target_sizing.py` | 跳空时的股数目标、收盘／开盘定量与明确支出上限 |
| 分钟预计算 | `python examples/minute.py --precomputed` | PositionTargets 和事件分段 |
| 数据字段 | `python examples/market_data.py` | 状态、规则与数据指纹 |
| 分红送转 | `python examples/dividends.py` | 现金／股份分日到账、税务 |
| 历史规则 | `python examples/historical_rules.py` | 公开分派事实＋人工价格，原始价与时点复权 |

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
