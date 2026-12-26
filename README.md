[![DoriBT 飞镖横幅](https://raw.githubusercontent.com/DorisLab/DoriBT/main/docs/images/doribt-home-banner.png)](https://github.com/DorisLab/DoriBT/blob/main/docs/images/doribt-home-banner.svg)

[![DoriBT 0.11.0](https://img.shields.io/badge/release-0.11.0-brightgreen)](https://github.com/DorisLab/DoriBT/releases/tag/v0.11.0) [![v0.11.0 测试](https://img.shields.io/badge/tests%20v0.11.0-1643%20passed-brightgreen)](https://github.com/DorisLab/DoriBT/actions/runs/52017112802/job/160832635354 "v0.11.0 · Linux x86_64 · Python 3.13 · 原生扩展与 Numba") [![v0.11.0 测试覆盖率](https://img.shields.io/badge/coverage%20v0.11.0-95%25-brightgreen)](https://github.com/DorisLab/DoriBT/actions/runs/52017112802/job/160832635524 "v0.11.0 · Linux · Python 3.13 · Numba · 含分支覆盖率") [![PyPI](https://img.shields.io/pypi/v/doribt)](https://pypi.org/project/doribt/) [![Python](https://img.shields.io/pypi/pyversions/doribt)](https://pypi.org/project/doribt/#metadata) [![中文文档](https://img.shields.io/badge/docs-%E4%B8%AD%E6%96%87-087b76)](https://dorislab.github.io/DoriBT/) [![Apache-2.0](https://img.shields.io/github/license/DorisLab/DoriBT)](https://github.com/DorisLab/DoriBT/blob/main/LICENSE)

# DoriBT

**0.11.0** · 需要复现研究结果时，请锁定版本并保存回测配置和逐笔账本。

使用 0.10.1 或更早版本做过多证券限额、跨规则生效日申报或科创板大额拆单时，请按[升级说明](https://dorislab.github.io/DoriBT/guide/install.html)复核历史结果。

DoriBT 是面向 A 股和场内 ETF 的 Python 组合回测框架，支持日线、1 分钟和 5 分钟策略。多只证券共用一个现金账户，引擎按历史交易规则撮合，处理费用和分红送转。回测结果包含逐笔委托与成交，以及每根 K 线结束时的现金、持仓和权益。

已有 NumPy 日线矩阵、CSV 或 DataFrame 时，可直接准备回测行情。可选连接器 **DoriData** 支持按来源获取沪深股票和 ETF 的免费未复权日线，可另选独立来源核验价格。北交所股票需选择支持该市场和历史代码的来源。回测结果保留每只证券实际使用的行情源。[DoriData](https://github.com/DorisLab/DoriData) · [使用手册](https://dorislab.github.io/DoriBT/) · [API 参考](https://dorislab.github.io/DoriBT/api.html)

## 为什么选择 DoriBT

- **内置沪深北历史交易规则。** 用 `china_rules` 指定证券类别和回测区间，按首次可执行日校验申报，按成交日处理可卖量、印花税和过户费。北交所普通股可从开市日起回测；有来源的风险警示区间可启用日累计买入限额。[市场规则与适用范围](https://dorislab.github.io/DoriBT/china-market.html)
- **反复试参可复用行情。** 同一份日线只需导入和校验一次。单次重建和反复回放的耗时分别列在[性能实测](#性能)。
- **成交可追溯。** 一次调仓实际买入多少、花了多少费用、剩余数量为什么没成交，都可以从目标、委托和逐笔成交记录中查到。运行记录保留行情指纹、策略参数和执行假设，便于复核结果。[交易账本与运行记录](https://dorislab.github.io/DoriBT/results.html)
- **策略接入灵活。** 可以组合选股、择时、资金分配和风险限制，也可以直接回测已有股数或权重矩阵。需要根据可用现金、持仓或委托状态决策时，可以按日历调用 Python 函数。[组合策略部件](https://dorislab.github.io/DoriBT/guide/components.html) · [策略回调](https://dorislab.github.io/DoriBT/guide/strategies.html)
- **分开核对各组账户。** 先算好共用的选股和择时结果，生成多组目标。`run_many` 一次返回各组独立账户，`iter_many` 可逐组分析。支持完整编译的目标还可并行回放。[批量回测](https://dorislab.github.io/DoriBT/scheduled-execution.html)

## 从因子到组合

已有行情时，`x = StrategyInputs(engine)` 取得与回测对齐的输入，`x.close.returns(20).topk(10).equal_weight(0.9)` 可以直接交给 `engine.run`。只安装基础包即可在本地完成以下研究。

| 研究任务 | 接口与示例 |
| --- | --- |
| 计算滚动波动、截面排名，比较独立账户的收益、回撤和费用 | [数学算子与账户摘要](https://dorislab.github.io/DoriBT/guide/analysis.html) · [target_batch.py](https://github.com/DorisLab/DoriBT/blob/main/examples/target_batch.py) |
| 小批搜索参数，检查邻域、费用变化、留出期与滚动表现 | [参数搜索](https://dorislab.github.io/DoriBT/guide/search.html) · [parameter_search.py](https://github.com/DorisLab/DoriBT/blob/main/examples/parameter_search.py) |
| 检查分值覆盖、Rank IC 和衰减，再对照分组理论收益与实际成交 | [因子评价](https://dorislab.github.io/DoriBT/guide/factors.html) · [factor_research.py](https://github.com/DorisLab/DoriBT/blob/main/examples/factor_research.py) |

在源码根目录执行 `python examples/factor_research.py` 和 `python examples/parameter_search.py`。也可[下载两个脚本](https://dorislab.github.io/DoriBT/examples.html)放到同一目录。二者共用离线人工行情。

## 安装

支持 Python 3.13–3.15，Windows 和 Linux。运行下面的免费行情示例时，安装 DoriData 可选依赖。

```sh
python -m pip install "doribt[doridata]==0.11.0"
```

使用已有行情时，`python -m pip install "doribt==0.11.0"` 只安装 DoriBT 和它的基础依赖 NumPy。免费行情、Numba 加速和绘图可组合安装为 `doribt[doridata,numba,plot]==0.11.0`。仅需矩阵与加速时，安装 `doribt[numba]==0.11.0`，运行时指定 `RunConfig(backend="numba")`。

## 获取数据

已有 **NumPy 日线矩阵** 的用户可以直接使用 [`MarketData.from_arrays`](https://dorislab.github.io/DoriBT/api.html#doribt.MarketData.from_arrays)。开、高、低、收、成交量等矩阵按交易日和证券排列，导入时校验价格精度、交易状态和历史规则。可直接运行[三日双证券示例](https://github.com/DorisLab/DoriBT/blob/main/examples/daily_arrays.py)。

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

7 月 17 日（周五）收盘价从 82.92 元跌至 77.06 元。7 月 20 日（周一）开盘以 77.19 元买入 200 股，21 日开盘以 78.30 元卖出，22 日开盘以 77.80 元再次买入 200 股。按示例行情和费用，期末权益为 100,544.41 元。[完整脚本](https://github.com/DorisLab/DoriBT/blob/main/examples/doridata_daily.py) · [ETF 轮动](https://dorislab.github.io/DoriBT/tutorials/etf-rotation.html) · [分钟做 T](https://dorislab.github.io/DoriBT/tutorials/intraday-t.html)

## 性能

0.11.0 在 504 日 × 100 只 ETF 的合成行情上搜索 20 组参数。使用单线程 Numba，`search(batch_size=4)` 与持有全部账本的 `run_many` 相比，三轮中位耗时从 **2.535 秒降至 1.737 秒**，最高采样驻留内存从 **538.3 MiB 降至 166.6 MiB**。两者的账户摘要一致。内存约每 10 毫秒采样一次，可能低估瞬时峰值。

另用 12 个场景对照 0.10.2，两后端各交替回放 48 轮，账本与逐笔记录一致。普通日线权重的 Numba 中位耗时为 17.25 → 16.22 毫秒，Python 为 73.59 → 73.40 毫秒。各场景中位耗时最大增加 3.1%。详见[测试条件与原始数据](https://github.com/DorisLab/DoriBT/tree/v0.11.0/engineering/benchmarks/research-0.11.0)。

### 历史横评

在 2,520 日 × 100 只证券的合成行情上，**复用行情**跑一组，DoriBT 0.10.0 的 Numba 后端用时 **0.066 秒**。每组都重算信号，搜索 20 组参数用时 **1.652 秒**。这两项在本次 10 条共享账户路径中耗时最短。**每次从数组重建行情**再跑一组时，DoriBT 用时 0.409 秒，vectorbt Rust 用时 0.119 秒。

| 框架与路径 | 复用行情跑一组（秒） | 重建行情跑一组（秒） | 重算 20 组（秒） | 复用单组样本数 |
| --- | ---: | ---: | ---: | ---: |
| DoriBT 0.10.0 · Numba 矩阵 | 0.066 | 0.409 | 1.652 | 136 |
| vectorbt 1.2.2 · Rust | 0.118 | 0.119 | 2.492 | 78 |
| vectorbt 1.2.2 · Numba | 0.127 | 0.172 | 2.515 | 77 |
| Hikyuu 3.0.2 · TradeManager | 0.146 | 0.548 | 3.109 | 68 |
| DoriBT 0.10.0 · Python 矩阵 | 0.575 | 0.831 | 11.635 | 18 |
| Qlib 0.9.7 | 4.330 | — | 87.531 | 3 |
| RQAlpha 6.5.0 | 5.036 | — | 101.581 | 5 |
| Zipline-reloaded 3.2.1 | 5.213 | — | 107.941 | 15 |
| Backtrader 1.9.78.123 | 6.261 | 6.590 | 128.798 | 3 |
| AKQuant 0.4.8 | 6.649 | 6.570 | 135.384 | 5 |

Linux / AMD EPYC 7763，固定一个逻辑 CPU，串行预热后取中位数。单组含选股、订单转换、回测和结果提取。重建从内存数组开始，测三次，Backtrader 仅一次。20 组从已准备的行情开始，取三轮中位数。破折号表示未测。计时均不含下载、读盘和首次编译。DoriBT 使用 PyPI 的纯 Python wheel，未启用可选 C 扩展。

每天选 20 日振幅前十，再保留收盘价高于 50 日均线的证券，各持有 100 股或份。100 万元共享现金，次日开盘足量成交，费用和滑点为零。各路径单组均成交 3,404 笔，期末权益 1,011,348 元。不同框架的信号实现、行情校验和结果提取工作量不同。Hikyuu 使用 TradeManager 和 Python 排程，AKQuant 使用独立适配账本。

已有 NumPy 数组时，优先用 `MarketData.from_arrays`。另一次[手册脚本复测](https://dorislab.github.io/DoriBT/performance.html#manual-retest)中，重建并回放一组，矩阵输入用时 0.280 秒，逐行输入用时 7.540 秒。复用行情、5 份选股结果和 4 份择时结果后，矩阵路径跑完 20 组用时 1.027 秒。

[分项计时、方法与适用范围](https://dorislab.github.io/DoriBT/performance.html) · [复测数据与对账](https://github.com/DorisLab/DoriBT/tree/main/engineering/benchmarks/retest-0.10.0) · [历史基准](https://dorislab.github.io/DoriBT/performance-history.html)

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
