---
myst:
  html_meta:
    description: "DoriBT 中文手册。导入日线矩阵或下载行情，按沪深北历史规则回测组合，比较多组参数的成交与权益。"
---

# DoriBT 用户手册

**0.10.1 Beta** · 公开接口仍会调整。需要复现研究结果时，请锁定版本并保存回测配置和逐笔账本。

DoriBT 是面向 A 股和场内 ETF 的 Python 组合回测框架，支持日线、1 分钟和 5 分钟策略。多只证券共用一个现金账户，引擎按历史交易规则撮合，输出逐笔委托、成交和每根 K 线结束时的现金、持仓与权益。

## 运行第一个策略

[安装](guide/install.md) → [获取数据](guide/data.md) → [快速回测示例](guide/quickstart.md)

用 DoriData 取得中芯国际上市后五个交易日的免费日线，写一个在收盘下跌后买入的策略，再按次日开盘价和实际费用核对三笔成交。已有 NumPy 日线矩阵、CSV 或 DataFrame 的读者也可以[导入自己的行情](guide/data.md)。

## 按研究任务查阅

| 研究任务 | 阅读入口 |
| --- | --- |
| 判断证券适用的交易规则 | [沪深北市场规则与覆盖区间](china-market.md)、[分红送转与税务](corporate-actions.md) |
| 写多标的策略或复用已有信号 | [策略函数](guide/strategies.md)、[组合策略部件](guide/components.md)、[预计算目标股数与权重](scheduled-execution.md) |
| 研究 ETF 轮动或分钟做 T | [ETF 轮动与共享现金](tutorials/etf-rotation.md)、[分钟做 T 与可卖数量](tutorials/intraday-t.md) |
| 解释成交与收益 | [交易账本](results.md)、[从行情到研究报告](tutorials/data-to-report.md) |
| 估计反复试参的时间 | [单组回测与 20 组搜索](performance.md)、[以往版本和长历史回放](performance-history.md) |

```{toctree}
:caption: 使用教程
:maxdepth: 1

安装 <guide/install>
获取数据 <guide/data>
快速回测示例 <guide/quickstart>
编写策略 <guide/strategies>
组合策略部件 <guide/components>
分钟回测 <guide/minutes>
运行配置与参数 <guide/parameters>
分析与导出报告 <guide/reports>
扩展研究输出 <guide/extensions>
可运行示例 <examples>
常见问题 <faq>
```

```{toctree}
:caption: 实战
:maxdepth: 1

ETF 轮动 <tutorials/etf-rotation>
分钟做 T <tutorials/intraday-t>
数据到报告 <tutorials/data-to-report>
```

```{toctree}
:caption: 了解 DoriBT
:maxdepth: 1

为什么选择 DoriBT <comparison>
性能 <performance>
历史基准 <performance-history>
```

```{toctree}
:caption: 接口与口径
:maxdepth: 1

API 参考 <api>
行情与数据 <data-contract>
策略与账户 <execution-model>
分钟成交与滑点 <minute-execution>
市场规则 <china-market>
分红送转与税务 <corporate-actions>
结果与指标 <results>
参数与研究输出 <research-contract>
预计算目标 <scheduled-execution>
```

```{toctree}
:caption: 项目
:maxdepth: 1

开发方向 <roadmap>
接口组织 <api-design>
原生扩展 <native-records>
```

[PyPI](https://pypi.org/project/doribt/) · [GitHub](https://github.com/DorisLab/DoriBT) · [问题反馈](https://github.com/DorisLab/DoriBT/issues) · [文本导航](llms.txt)
