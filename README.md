[![DoriBT 飞镖横幅](docs/images/doribt-home-banner.png)](docs/images/doribt-home-banner.svg)

[![v0.6.2 测试](https://img.shields.io/badge/tests%20v0.6.2-1157%20passed-brightgreen)](https://github.com/DorisLab/DoriBT/actions/runs/38366193173/job/115191798622 "v0.6.2 · Linux x86_64 · Python 3.13 · 原生扩展与 Numba") [![v0.6.2 测试覆盖率](https://img.shields.io/badge/coverage%20v0.6.2-94%25-brightgreen)](https://github.com/DorisLab/DoriBT/actions/runs/38366193173/job/115191799048 "v0.6.2 · Linux · Python 3.13 · Numba · 含分支覆盖率") [![PyPI](https://img.shields.io/pypi/v/doribt)](https://pypi.org/project/doribt/) [![Python](https://img.shields.io/pypi/pyversions/doribt)](https://pypi.org/project/doribt/#metadata) [![中文文档](https://img.shields.io/badge/docs-%E4%B8%AD%E6%96%87-087b76)](https://dorislab.github.io/DoriBT/) [![Apache-2.0](https://img.shields.io/github/license/DorisLab/DoriBT)](https://github.com/DorisLab/DoriBT/blob/main/LICENSE)

# DoriBT

DoriBT 是面向 A 股和场内 ETF 的 Python 回测框架，支持日线、1 分钟和 5 分钟策略。多只证券共用一个现金账户。引擎按证券类别和交易日期处理可卖数量、申报单位与税费，逐笔记录委托、成交和分红送转，并输出持仓、现金与权益曲线。

行情可以来自已有的 CSV、DataFrame，也可以通过可选连接器 **DoriData** 获取免费未复权日线。DoriData 支持指定来源或跨源核验，回测结果会记录每只证券实际使用的行情源。[DoriData](https://github.com/DorisLab/DoriData) · [使用手册](https://dorislab.github.io/DoriBT/)

## 为什么选择 DoriBT

| 研究中的选择 | 常见框架的做法 | DoriBT 的做法 |
| --- | --- | --- |
| 多只 ETF 之间轮动 | backtesting.py 的 `MultiBacktest` 在多个标的上分别运行策略，便于比较各标的表现。[接口说明](https://kernc.github.io/backtesting.py/doc/backtesting/lib.html#backtesting.lib.MultiBacktest) | 多只 ETF 在同一账户中换仓。卖出资金可用于下一笔买入，资金不足或持仓尚不可卖时，可以从委托记录查到原因。 |
| 用收盘信号在次日开盘交易 | RQAlpha 6.5.0 在日频模式下会把 `next_bar` 撮合配置转为当日收盘价。[该版本的撮合配置](https://github.com/ricequant/rqalpha/blob/release/6.5.0/rqalpha/mod/rqalpha_mod_sys_simulation/mod.py#L53-L56) | 策略在收盘后读取历史并提交目标，最早在下一交易日开盘尝试成交。当日涨跌停、停牌和可卖数量会影响执行结果。 |
| 对一组信号搜索参数 | vectorbt 可以通过数组广播同时表达多个标的或参数组合。[组合接口](https://vectorbt.dev/api/portfolio/base/#broadcasting) | 已算好的目标股数或权重可以直接进入 Numba 撮合。每组参数独立建账，保留逐笔成交和费用，便于解释两组净值从哪一笔开始分化。 |

内置的沪深现金账户规则有明确的适用日期。例如，同样是卖出股票，2023 年 8 月 28 日前后的交易按各自的印花税率计算。交易日历、逐日涨跌停和公司行动由行情输入提供。[市场规则与覆盖范围](docs/china-market.md)

## 安装

支持 Python 3.13–3.15，Windows 和 Linux。使用本页的免费行情示例，在这份 README 所在的源码目录执行以下命令。

```sh
python -m pip install ".[doridata]"
```

使用自有行情可以直接安装 PyPI 发行版 `python -m pip install doribt==0.6.2`，基础依赖只有 NumPy。DoriData 接口随当前源码提供。需要加速或绘图时，可以组合安装 `".[doridata,numba,plot]"`。

## 获取数据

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

在 2,520 个合成交易日、100 个标的上，每天按区间振幅从大到小选出 10 只，再买入其中收盘价高于均线的标的。基准策略用 20 日振幅和 50 日均线。搜索参数时，把 5 个振幅窗口与 4 个均线窗口组合，每组重新计算信号、模拟成交并取出每日现金、持仓与权益。

| 框架与后端 | 单组策略热运行 | 一轮 20 组参数搜索 |
| --- | ---: | ---: |
| DoriBT 0.6.2 · Python | 0.407 秒 | 8.733 秒 |
| DoriBT 0.6.2 · Numba | 0.101 秒 | 2.362 秒 |
| vectorbt 1.2.2 · Numba | 0.093 秒 | 1.958 秒 |
| vectorbt 1.2.2 · Rust | 0.100 秒 | 2.017 秒 |

四种实现顺序使用同一逻辑 CPU，复用已准备的行情。搜索耗时为三轮完整搜索的中位数，20 组的目标、逐笔成交和逐日账户结果逐组一致。此基准采用零费用和零滑点。首次导入、行情准备与 JIT 编译另计。若每次都从内存行情重建 `MarketData`，DoriBT Numba 单组耗时为 10.913 秒。反复试参数时，可以复用同一个 `Backtest` 实例。[测量口径与逐轮数据](engineering/benchmarks/selection-sweep-20261201.md) · [其他日线与分钟基准](docs/performance.md)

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
