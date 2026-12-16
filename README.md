[![DoriBT 飞镖横幅](https://raw.githubusercontent.com/DorisLab/DoriBT/main/docs/images/doribt-home-banner.png)](https://github.com/DorisLab/DoriBT/blob/main/docs/images/doribt-home-banner.svg)

[![Beta 0.10.0](https://img.shields.io/badge/Beta-0.10.0-blue)](https://github.com/DorisLab/DoriBT/releases/tag/v0.10.0) [![v0.10.0 测试](https://img.shields.io/badge/tests%20v0.10.0-1415%20passed-brightgreen)](https://github.com/DorisLab/DoriBT/actions/runs/49692499429/job/153069459963 "v0.10.0 · Linux x86_64 · Python 3.13 · 原生扩展与 Numba") [![v0.10.0 测试覆盖率](https://img.shields.io/badge/coverage%20v0.10.0-94%25-brightgreen)](https://github.com/DorisLab/DoriBT/actions/runs/49692499429/job/153069460367 "v0.10.0 · Linux · Python 3.13 · Numba · 含分支覆盖率") [![PyPI](https://img.shields.io/pypi/v/doribt)](https://pypi.org/project/doribt/) [![Python](https://img.shields.io/pypi/pyversions/doribt)](https://pypi.org/project/doribt/#metadata) [![中文文档](https://img.shields.io/badge/docs-%E4%B8%AD%E6%96%87-087b76)](https://dorislab.github.io/DoriBT/) [![Apache-2.0](https://img.shields.io/github/license/DorisLab/DoriBT)](https://github.com/DorisLab/DoriBT/blob/main/LICENSE)

# DoriBT

**0.10.0 Beta** · 公开接口仍会调整。需要复现研究结果时，请锁定版本并保存回测配置和逐笔账本。

DoriBT 是面向 A 股和场内 ETF 的 Python 组合回测框架，支持日线、1 分钟和 5 分钟策略。多只证券共用一个现金账户，引擎按历史交易规则撮合，处理费用和分红送转。回测结果包含逐笔委托与成交，以及每根 K 线结束时的现金、持仓和权益。

行情可以来自已有的 CSV 或 DataFrame，也可以通过可选连接器 **DoriData** 从新浪财经、腾讯、东方财富或 BaoStock 获取沪深股票和 ETF 的免费未复权日线。可以指定一个来源，也可以用另一家独立来源核验价格。回测结果保留每只证券实际使用的行情源。[DoriData](https://github.com/DorisLab/DoriData) · [使用手册](https://dorislab.github.io/DoriBT/)

## 为什么选择 DoriBT

- **内置沪深北历史交易规则。** 用 `china_rules` 指定证券类别和回测区间，按成交日处理申报数量、可卖量、印花税和过户费。北交所普通股可从开市日起回测；有来源的风险警示区间可启用日累计买入限额。[市场规则与适用范围](https://dorislab.github.io/DoriBT/china-market.html)
- **速度快。** 单组热回测和整轮参数搜索上用时更短，在多个回测框架中名列前茅。[性能实测](#性能)
- **成交可追溯。** 一次调仓实际买入多少、花了多少费用、剩余数量为什么没成交，都可以从目标、委托和逐笔成交记录中查到。运行记录保留行情指纹、策略参数和执行假设，便于复核结果。[交易账本与运行记录](https://dorislab.github.io/DoriBT/results.html)
- **策略接入灵活。** 可以组合选股、择时、资金分配和风险限制，也可以直接回测已有股数或权重矩阵。需要根据可用现金、持仓或委托状态决策时，可以按日历调用 Python 函数。[组合策略部件](https://dorislab.github.io/DoriBT/guide/components.html) · [策略回调](https://dorislab.github.io/DoriBT/guide/strategies.html)
- **多组参数共用行情。** 先算好共用的选股和择时结果，生成多组目标。`run_many` 一次返回各组独立账户，`iter_many` 可逐组分析。支持完整编译的目标还可并行回放。[批量回测](https://dorislab.github.io/DoriBT/scheduled-execution.html)

## 安装

支持 Python 3.13–3.15，Windows 和 Linux。运行下面的免费行情示例时，安装 DoriData 可选依赖。

```sh
python -m pip install "doribt[doridata]==0.10.0"
```

使用已有行情时，`python -m pip install doribt` 只安装 DoriBT 和它的基础依赖 NumPy。免费行情、Numba 加速和绘图可组合安装为 `doribt[doridata,numba,plot]`。

## 获取数据

已有 **NumPy 日线矩阵** 的用户可以直接使用 [`MarketData.from_arrays`](https://dorislab.github.io/DoriBT/guide/data.html)。开、高、低、收、成交量等矩阵按交易日和证券排列，导入时校验价格精度、交易状态和历史规则。可直接运行[三日双证券示例](https://github.com/DorisLab/DoriBT/blob/main/examples/daily_arrays.py)。

下面用中芯国际上市后的前五个交易日做一次回测。2020 年 7 月 16 日到 22 日跨过一个周末，便于看清周五收盘产生的信号在哪一天成交。[中芯国际上市公告书，第 3 页](https://star.sse.com.cn/disclosure/listedinfo/bulletin/star/c/688981_20200715_1.pdf#page=3)

```python
from datetime import date

from doridata import Policy, SessionFacts
from doribt import Instrument, MarketData, china_rules

symbol = "688981.SH"
# 交易日历由调用方提供，7 月 18、19 日是周末。
days = tuple(date(2020, 7, d) for d in (16, 17, 20, 21, 22))
# 上市公告规定这五天没有涨跌幅限制。换用其他样本时，逐日填写交易状态和历史涨跌停价。
facts = [
    SessionFacts(
        symbol, day, upper_limit=None, lower_limit=None, status="trading", unrestricted=True
    )
    for day in days
]
# 腾讯提供未复权日线，科创板交易规则按日期生效。样本若有分红送转，通过 actions 传入。
data = MarketData.from_doridata(
    facts,
    calendar=days,
    instruments=[Instrument(symbol=symbol, kind="stock")],
    rules=china_rules({symbol: "sse_star"}, start=days[0], end=days[-1]),
    policy=Policy(sources=("tencent",)),
    facts_source="https://star.sse.com.cn/disclosure/listedinfo/bulletin/star/c/688981_20200715_1.pdf",
)
```

独立使用 DoriData 时，还可查询 QMT 分钟线、BaoStock 分红与除权事件、Tushare 估值与财报，以及 Nasdaq 美国指数和 ETF 历史行情。[DoriData 来源与数据集](https://github.com/DorisLab/DoriData/blob/main/docs/sources.md) · [自备行情的字段与单位](https://dorislab.github.io/DoriBT/guide/data.html)

## 快速回测示例

单日反转策略在收盘下跌后买入，收平或上涨后退出。用上面的五天行情，就能从成交记录中核对一次完整的买卖。

```python
# 接在上一段代码之后运行，沿用已取得的 data 和证券代码 symbol。
from doribt import Backtest, Context, RunConfig


def daily_reversal(ctx: Context) -> None:
    # 每天收盘后读取最近两个已完成的收盘价，首日数据不足时保持空仓。
    close = ctx.history(symbol, bars=2, field="close")
    if len(close) == 2:
        # 下跌时目标持仓为 200 股，否则为 0 股。引擎最早在下一交易日开盘调仓。
        target = 200 if close[-1] < close[-2] else 0
        ctx.target_positions({symbol: target})


result = Backtest(data, config=RunConfig(initial_cash=100_000)).run(daily_reversal)
for fill in result.fills:
    # 成交日、股数（正买负卖）、每股成交价和本笔费用，金额单位为元。
    print(fill.session, fill.quantity, fill.price, fill.fees)
```

7 月 17 日（周五），收盘价从 82.92 元跌至 77.06 元。7 月 20 日（周一），策略以开盘价 77.19 元买入 200 股。当天收盘回升至 79.17 元，这 200 股在次日开盘以 78.30 元卖出。[完整脚本](https://github.com/DorisLab/DoriBT/blob/main/examples/doridata_daily.py) · [ETF 轮动](https://dorislab.github.io/DoriBT/tutorials/etf-rotation.html) · [分钟做 T](https://dorislab.github.io/DoriBT/tutorials/intraday-t.html)

## 性能

以下版本号按对应的 Beta 引擎标注。计时来自改号前的同一套回测代码，原始记录保留当时的版本号。

**0.10.0 日线矩阵导入。** 2,520 日 × 100 只证券的人工面板，单核预热后从原始数组重建行情并回放一组，DoriBT 0.9.0 逐行输入、0.10.0 逐行输入、0.10.0 矩阵输入分别用时 7.105、3.922、0.167 秒，vectorbt 1.2.2 用时 0.085 秒。复用行情时，0.10.0 矩阵输入和 vectorbt 的单组用时分别为 41.64 和 79.70 毫秒。两者的 3,404 笔成交和逐日账户核对一致，输入校验和摘要工作不同。[计时范围和复测记录](https://dorislab.github.io/DoriBT/performance.html)

**0.9.0 批量回测。** 252 日、30 只证券的人工面板上，12 个独立账户共成交 3,540 笔。含目标构造与完整回放，逐组运行 224.98 毫秒，单线程批量 54.46 毫秒，先组合策略部件再批量运行 57.38 毫秒。直接目标使用四线程批量为 43.35 毫秒。数据为同机七轮热运行中位数，行情准备另计。短回测受源码和依赖快照等固定开销影响较大。[运行方法与逐轮结果](https://github.com/DorisLab/DoriBT/tree/main/engineering/benchmarks/release-1.0.0)

**0.9.0 与 vectorbt 同机复测。** 沿用下方的 2,520 日、100 只证券样本，暖态单核搜索 20 组参数，DoriBT 0.9.0、DoriBT 0.8.0 和 vectorbt 1.2.2 用时依次为 1.051、1.736 和 1.713 秒。每组都重算信号和提取结果，360 组搜索账本均匹配归档摘要。若从内存数组重建行情再回测一组，DoriBT 0.9.0 用时 7.271 秒，vectorbt 为 0.089 秒。反复试参时应复用已经校验的行情。[分项与适用边界](https://dorislab.github.io/DoriBT/performance.html)

同一组目标改用矩阵部件共用 5 份选股结果与 4 份均线条件，单线程耗时 0.699 秒，四线程 0.600 秒。[策略与对账脚本](https://github.com/DorisLab/DoriBT/blob/main/benchmarks/selection_components.py)

### 历史基准

**反复运行同一份历史行情。** 在 1,633 个交易日、219 只证券的真实历史面板上，改变初始资金、成交量参与率和滑点，三种设置各回放 10 次。DoriBT 0.6.2 的 Numba 后端合计用时 **40.57 秒**，0.6.1 为 63.82 秒，每日账户与逐笔账本一致。这组计时包含目标转换、撮合和结果提取，行情准备另计。第一种设置下，空缓存首次回放为 18.24 秒，同进程预热后的中位数为 1.27 秒。[环境、逐轮结果与计时范围](https://github.com/DorisLab/DoriBT/blob/main/engineering/benchmarks/release-0.6.2/README.md)

**同一选股策略的参数搜索。** 在 2,520 个合成交易日、100 只股票上，每天按区间振幅选出前 10 只，只持有收盘价高于均线的股票。单组使用 20 日振幅和 50 日均线。整轮搜索遍历 5 个振幅窗口与 4 个均线窗口，每组重新计算信号、模拟成交，并取出成交明细、每日现金、持仓和权益。各框架使用 100 万元共享资金，按下一交易日开盘价成交，费用和滑点为零。

| 框架与实测版本 | 单组热回测中位数 | 20 组参数搜索三轮中位数 |
| --- | ---: | ---: |
| vectorbt 1.2.2 · Numba | 0.093 秒 | 2.003 秒 |
| **DoriBT 0.6.2 · Numba** | **0.101 秒** | **2.350 秒** |
| Qlib 0.9.7 | 3.645 秒 | 64.894 秒 |
| RQAlpha 6.5.0 | 3.873 秒 | 72.324 秒 |
| Zipline-reloaded 3.2.1 | 4.065 秒 | 84.235 秒 |
| AKQuant 0.4.8 | 5.193 秒 | 101.067 秒 |
| Backtrader 1.9.78.123 | 5.567 秒 | 103.993 秒 |

单组列取自 12 月 1 日的热回测，七个框架均核对了 3,404 笔成交和每日账户。搜索列取自 12 月 4 日的三轮复测，各实现在同一逻辑 CPU 上串行运行，每组参数的目标、成交及每日现金、持仓和权益均已对齐。

表中耗时均以行情已备好为起点。若每次都从内存行情重建 `MarketData`，12 月 1 日测得的 DoriBT Numba 单组中位数为 10.913 秒。反复试参时可以复用同一份行情和同一个 `Backtest` 实例。[逐轮耗时、环境与对账方式](https://github.com/DorisLab/DoriBT/blob/main/engineering/benchmarks/selection-sweep-20261201.md) · [其他日线与分钟基准](https://dorislab.github.io/DoriBT/performance.html)

## 参与开发

欢迎提交研究需求、最小复现和交易规则改进。

```sh
git clone https://github.com/DorisLab/DoriBT.git
cd DoriBT
uv sync --locked --extra numba
uv run --no-sync python scripts/check.py --backend numba --audit
```

[贡献说明](https://github.com/DorisLab/DoriBT/blob/main/CONTRIBUTING.md) · [质量检查](https://github.com/DorisLab/DoriBT/blob/main/docs/quality.md) · [问题反馈](https://github.com/DorisLab/DoriBT/issues)

采用 [Apache-2.0](https://github.com/DorisLab/DoriBT/blob/main/LICENSE) 许可证。
