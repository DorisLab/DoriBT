[![DoriBT 飞镖横幅](docs/images/doribt-home-banner.png)](docs/images/doribt-home-banner.svg)

[![v0.6.2 测试](https://img.shields.io/badge/tests%20v0.6.2-1157%20passed-brightgreen)](https://github.com/DorisLab/DoriBT/actions/runs/38366193173/job/115191798622 "v0.6.2 · Linux x86_64 · Python 3.13 · 原生扩展与 Numba") [![v0.6.2 测试覆盖率](https://img.shields.io/badge/coverage%20v0.6.2-94%25-brightgreen)](https://github.com/DorisLab/DoriBT/actions/runs/38366193173/job/115191799048 "v0.6.2 · Linux · Python 3.13 · Numba · 含分支覆盖率") [![PyPI](https://img.shields.io/pypi/v/doribt)](https://pypi.org/project/doribt/) [![Python](https://img.shields.io/pypi/pyversions/doribt)](https://pypi.org/project/doribt/#metadata) [![中文文档](https://img.shields.io/badge/docs-%E4%B8%AD%E6%96%87-087b76)](https://dorislab.github.io/DoriBT/) [![Apache-2.0](https://img.shields.io/github/license/DorisLab/DoriBT)](https://github.com/DorisLab/DoriBT/blob/main/LICENSE)

# DoriBT

DoriBT 是面向 A 股和场内 ETF 的 Python 回测框架，支持日线、1 分钟和 5 分钟策略。多只证券共用一个现金账户。策略可以逐根 K 线下单，也可以一次传入目标股数或权重。引擎按历史交易规则撮合，记录委托、成交和分红送转，并给出每根 K 线结束时的现金、持仓和权益。

行情可以来自已有的 CSV 或 DataFrame，也可以通过可选连接器 **DoriData** 从新浪财经、腾讯、东方财富或 BaoStock 获取沪深股票和 ETF 的免费未复权日线。可以指定一个来源，也可以用另一家独立来源核验价格。回测结果保留每只证券实际使用的行情源。[DoriData](https://github.com/DorisLab/DoriData) · [使用手册](https://dorislab.github.io/DoriBT/)

## 为什么选择 DoriBT

**按交易日期和证券类别执行沪深规则。** 同一段分钟行情中，境内股票 ETF 当天买入的份额要到下一交易日才能卖，黄金 ETF 当天买入的份额可以当日卖出。引擎按买入批次跟踪可卖量，并按成交日计算税费。例如，跨过 2023 年 8 月 28 日的股票回测，会分别按调整前后的税率计提卖出印花税。[历史规则与适用范围](docs/china-market.md)

**在一个账户中撮合整个组合。** 策略在一根 K 线结束时读取历史、提交目标，最早在下一根开盘尝试成交。ETF 换仓时引擎先卖后买，卖出所得可用于本轮买入。遇到停牌、涨跌停或成交量不足，目标与实际持仓可能不同。作为对照，backtesting.py 的 `MultiBacktest` 在各标的上分别运行策略，各账户独立使用资金。[ETF 轮动示例](docs/tutorials/etf-rotation.md) · [MultiBacktest 接口](https://kernc.github.io/backtesting.py/doc/backtesting/lib.html#backtesting.lib.MultiBacktest)

**逐根决策和批量试参共用撮合规则。** 需要根据可卖数量、现金或在途委托调整下一步时，可以写一个 Python 策略函数。已经用 NumPy 等工具算好信号时，可以直接传入目标股数或权重矩阵，使用 Numba 加速撮合。扫描参数时复用同一份行情，每次运行独立建账。[策略接口](docs/guide/strategies.md) · [预计算目标](docs/scheduled-execution.md)

**从净值变化追到具体交易。** 结果保留目标、委托、逐笔成交、费用和每根 K 线的账户快照。使用未复权行情回放分红时，除息日形成的应收股息计入权益，到账日才成为可用现金。研究报告可以查看回撤、换手率和交易盈亏，也可以将账本导出为 CSV、将参数与执行假设导出为 JSON。[分红送转与税务](docs/corporate-actions.md) · [报告与导出](docs/guide/reports.md)

## 安装

支持 Python 3.13–3.15，Windows 和 Linux。使用本页的免费行情示例，在这份 README 所在的源码目录执行以下命令。

```sh
python -m pip install ".[doridata]"
```

使用自有行情可以直接安装 PyPI 发行版 `python -m pip install doribt==0.6.2`，基础依赖只有 NumPy。DoriData 接口随当前源码提供。需要加速或绘图时，可以组合安装 `".[doridata,numba,plot]"`。

## 获取数据

本页使用 `MarketData.from_doridata` 读取境内股票和 ETF 的未复权日线。交易日历、逐日交易状态与涨跌停价由调用方提供，分红送转通过公司行动单独传入。DoriData 本身还可以从 QMT 读取分钟线，从 BaoStock 读取分红与除权事件，从 Tushare 读取估值和财报，从 Nasdaq 读取美国指数与 ETF 历史行情。这些数据可以在 DoriData 中按品类、来源和访问条件查询。[DoriData 来源与数据集](https://github.com/DorisLab/DoriData/blob/main/docs/sources.md)

以下两段 Python 代码可以顺序保存为同一个脚本。第一段从腾讯获取中芯国际（688981.SH）上市后前五个交易日的日线行情。根据上市公告书，这五天没有涨跌幅限制，因此可以传入 `unrestricted=True`。换用其他日期或标的时，要提供对应的历史涨跌停价和交易状态。[中芯国际上市公告书，第 3 页](https://star.sse.com.cn/disclosure/listedinfo/bulletin/star/c/688981_20200715_1.pdf#page=3)

```python
from datetime import date

from doridata import Policy, SessionFacts
from doribt import Instrument, MarketData, china_rules

symbol = "688981.SH"
days = tuple(date(2020, 7, d) for d in (16, 17, 20, 21, 22))
facts = [
    SessionFacts(
        symbol, day, upper_limit=None, lower_limit=None, status="trading", unrestricted=True
    )
    for day in days
]
data = MarketData.from_doridata(
    facts,
    calendar=days,
    instruments=[Instrument(symbol=symbol, kind="stock")],
    rules=china_rules({symbol: "sse_star"}, start=days[0], end=days[-1]),
    policy=Policy(sources=("tencent",)),
    facts_source="中芯国际首次公开发行股票科创板上市公告书",
)
```

已有行情可以通过 `MarketData.from_csv` 或 `MarketData.from_records` 接入。日线以人民币元为价格单位，股票成交量为股，ETF 成交量为份。[行情字段与示例](docs/guide/data.md)

## 快速回测示例

用上面的日线运行一个单日反转策略。若收盘价低于上一交易日，目标持仓设为 200 股。若收平或上涨，则清仓。前两个收盘价齐备后才会产生信号。

```python
from doribt import Backtest, Context, RunConfig


def daily_reversal(ctx: Context) -> None:
    close = ctx.history(symbol, bars=2)
    if len(close) == 2:
        target = 200 if close[-1] < close[-2] else 0
        ctx.target_positions({symbol: target})


result = Backtest(data, config=RunConfig(initial_cash=100_000)).run(daily_reversal)
for fill in result.fills:
    print(fill.session, fill.quantity, fill.price, fill.fees)
```

7 月 17 日收盘价从 82.92 元跌至 77.06 元，策略在周末后的 7 月 20 日以开盘价 77.19 元买入 200 股。当天收盘回升至 79.17 元，次日以 78.30 元卖出。输出的四列分别是成交日、带方向的股数、成交价和费用。[完整脚本](examples/doridata_daily.py) · [ETF 轮动](docs/tutorials/etf-rotation.md) · [分钟做 T](docs/tutorials/intraday-t.md)

## 性能

**反复运行同一份历史行情。** 在 1,633 个交易日、219 只证券的真实历史面板上，改变初始资金、成交量参与率和滑点，三种设置各回放 10 次。DoriBT 0.6.2 的 Numba 后端合计用时 **40.57 秒**，0.6.1 为 63.82 秒，每日账户与逐笔账本一致。这组计时包含目标转换、撮合和结果提取，行情准备另计。第一种设置下，空缓存首次回放为 18.24 秒，同进程预热后的中位数为 1.27 秒。[环境、逐轮结果与计时范围](engineering/benchmarks/release-0.6.2/README.md)

**同一选股策略的参数搜索。** 在 2,520 个合成交易日、100 只股票上，每天按区间振幅选出前 10 只，只持有收盘价高于均线的股票。单组使用 20 日振幅和 50 日均线。整轮搜索遍历 5 个振幅窗口与 4 个均线窗口，每组重新计算信号、模拟成交，并取出成交明细、每日现金、持仓和权益。各框架使用 100 万元共享资金，按下一交易日开盘价成交，费用和滑点为零。

| 框架与实测版本 | 单组热运行中位数 | 20 组搜索用时 | 完整搜索轮数 |
| --- | ---: | ---: | ---: |
| DoriBT 0.6.2 · Numba | 0.101 秒 | 2.362 秒 | 3 |
| AKQuant 0.4.8 | 5.193 秒 | 102.819 秒 | 1 |
| Backtrader 1.9.78.123 | 5.567 秒 | 114.317 秒 | 1 |
| Qlib 0.9.7 | 3.645 秒 | 尚未测量 | 0 |
| RQAlpha 6.5.0 | 3.873 秒 | 79.881 秒 | 1 |
| vectorbt 1.2.2 · Numba | 0.093 秒 | 1.958 秒 | 3 |
| Zipline-reloaded 3.2.1 | 4.065 秒 | 87.746 秒 | 1 |

三轮搜索取中位数，只有一轮的保留该次实测值。七个框架的基准策略均核对了 3,404 笔成交和每日账户，AKQuant 使用运行时账户快照。backtesting.py 使用 100 个独立账户，等分同样的初始资金时成交 3,254 笔，账户结构单独列在测量记录中。

表中各实现复用已准备的行情，在同型号 CPU 上单核运行，部分使用了不同核心和 Python 版本。DoriBT 使用 Python 后端时，一轮 20 组为 8.733 秒。若每次都从内存行情重建 `MarketData`，Numba 单组耗时为 10.913 秒。反复试参时应将行情准备放在循环外。[各后端逐轮耗时与对账方式](engineering/benchmarks/selection-sweep-20261201.md) · [日线与分钟基准](docs/performance.md)

## 参与开发

欢迎提交研究需求、最小复现和交易规则改进。

```sh
git clone https://github.com/DorisLab/DoriBT.git
cd DoriBT
uv sync --locked --extra numba
uv run --no-sync python scripts/check.py --backend numba --audit
```

[贡献说明](CONTRIBUTING.md) · [质量检查](docs/quality.md) · [问题反馈](https://github.com/DorisLab/DoriBT/issues)

采用 [Apache-2.0](LICENSE) 许可证。
