# DoriBT 0.10.2 正式版验收

[发布源码](https://github.com/DorisLab/DoriBT/tree/cb855235464bacf68eceeb7a6cd2c14e35ccd2ce) · [GitHub Release](https://github.com/DorisLab/DoriBT/releases/tag/v0.10.2) · [PyPI](https://pypi.org/project/doribt/0.10.2/) · [发行工作流](https://github.com/DorisLab/DoriBT/actions/runs/52005384582) · [手册工作流](https://github.com/DorisLab/DoriBT/actions/runs/52006153049)

2026 年 12 月 26 日（UTC），标签 `v0.10.2` 指向 `cb855235464bacf68eceeb7a6cd2c14e35ccd2ce`。GitHub 正式发布，PyPI 分类为 `Development Status :: 5 - Production/Stable`。升级前请查看[影响已有结果的改动](https://dorislab.github.io/DoriBT/guide/install.html)。基础包只有 NumPy 一项直接运行依赖。

## 修复范围与本地复查

- 对照[实施计划](https://github.com/DorisLab/DoriBT/blob/v0.10.2/engineering/plan-0.10.2.md)，验证了风险警示股买入限额、跨生效日申报、子单与意图完成状态、换股轮次、公司行动、掩码输入和可观察的基准区间。跨账户数据分析、数学计算、参数搜索和因子研究仍是后续工作。
- Windows CPython 3.13.16 的 Python 和 Numba 完整检查分别通过 944 和 1,529 项，各跳过 42 项原生扩展测试。在 WSL 的 Ubuntu 24.04 x86_64 上强制启用原生扩展，1,571 项全部通过。通过静态检查、复杂度与文件长度检查、Twine 严格检查、Actionlint、Gitleaks 及独立安装验证。
- 旧依赖组合使用 CPython 3.13.16、NumPy 2.1.3、Numba 0.61.2 及 CPython 3.14.8、NumPy 2.3.5、Numba 0.63.1，各自安装 DoriData 0.5.13。两组与 CPython 3.15.0 锁定依赖组合各通过 1,529 项、跳过 42 项原生扩展测试。首次 3.13 旧依赖验证中两项打包测试混用解释器，固定构建和测试解释器后整套重跑通过。用实际 0.5.12 验证按交易日换码在查询前报错。
- 手册在两种后端各执行 22 条示例命令和 9 段正文代码。另用 180 组人工行情比较回调和内置目标的 Python 与 Numba 账本，核对 9,035 个意图、2,927 笔委托和 2,819 笔成交。统计取每组的一个参考账户。

## 性能

[48 轮交替复测、空缓存启动和原始数据](https://github.com/DorisLab/DoriBT/tree/v0.10.2/engineering/benchmarks/rules-0.10.2)采用 Windows 同机安装包。触及 50 万股日限额的样本，Numba 从 38.03 降至 16.85 毫秒，Python 从 88.57 降至 26.03 毫秒。六项常规路径里，Numba 暖态中位数均未增加，Python 最大增幅 3.9%，低于 5% 复查线。12 对空缓存首批中位耗时 17.48 → 17.06 秒，进程 CPU 时间 15.29 → 15.44 秒。数字受本机其他负载影响。

## 发行矩阵与依赖审计

- 发行工作流 23 个作业成功，覆盖 Windows 与 Linux、常规 CPython 3.13–3.15、两种后端、旧依赖、Linux 原生扩展和打包、凭据与依赖扫描、构建和发布。[Linux 3.13 原生扩展与 Numba](https://github.com/DorisLab/DoriBT/actions/runs/52005384582/job/160795033843)通过 1,571 项。[Linux 3.13 Numba](https://github.com/DorisLab/DoriBT/actions/runs/52005384582/job/160795033949)覆盖率 94%，包含分支。
- 全量锁定依赖审计仍有 [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) 一项告警。绘图扩展经 Matplotlib 3.11.2 引入 Pillow 13.0.0，发布时无修复版本。本项目及所检查的 Matplotlib 源码未发现 ImageMath 引用，独立非绘图审计无告警。保留[范围与条件](https://github.com/DorisLab/DoriBT/blob/v0.10.2/docs/quality.md)，如有修复须提前更新，2027-01-10 UTC 起例外失效。
- [上传作业](https://github.com/DorisLab/DoriBT/actions/runs/52005384582/job/160796781889)及 `pypi` 部署 8868896580 成功。核对 [SHA256SUMS](https://github.com/DorisLab/DoriBT/releases/download/v0.10.2/SHA256SUMS)，分别从 PyPI 和 GitHub 下载的两种包与 `release-dist` 逐字节一致。包内 87 个源码与类型标记文件与标签一致。源码包共 261 个文件，工程记录、开发环境和本地二进制未装入。

| 产物 | SHA-256 |
| --- | --- |
| `doribt-0.10.2-py3-none-any.whl` | `49bcf5c0cab4d8f1840cdf90d636909a97afc7c0449ea3fe0244c8a12fab3efe` |
| `doribt-0.10.2.tar.gz` | `319715e935a9308e9beb5d71753fffe4b1cd283675d3b7aaf0fc5eccca0e8ea5` |

## 公开安装和手册

- 在仓库外用 Windows CPython 3.13.16 从 PyPI 无缓存安装两套环境，依赖兼容性检查均通过。基础环境只有 DoriBT 0.10.2 与 NumPy 2.5.5，运行快速回测、多证券限额和换股示例。另一套安装 `doribt[doridata,numba,plot]==0.10.2`，含 DoriData 0.5.14、Numba 0.68.1 和 Matplotlib 3.11.2。
- 用公开包重跑审计用例。交换证券顺序后，60 万股直接买单均被拒绝，连续两张 30 万股买单只接受第一张，持续目标分两天买入 50 万和 10 万股。核对科创板拆单、换股盈亏、未支持的公司行动、目标和基准输入、收益区间与北交所历史代码。使用离线数据验证取数请求，没有连接实盘或行情供应商。
- 选股样本含 2,520 个交易日、100 只证券。数组与记录输入的单账户均为 3,404 笔成交，与归档结果一致。另复核 20 组参数账户。策略对照覆盖 252 日、30 只证券、12 个账户和 4 个工作线程，按股数、权重和回调各自的语义比较结果。

[在线手册](https://dorislab.github.io/DoriBT/)的构建和部署均成功，`github-pages` 部署号为 8868929225。逐页核对 32 个 HTML 页面、40 个相关资源、站内链接与锚点、48 个顶层导出及 61 个方法。浏览器搜索“部分成交”能进入[分钟成交与滑点](https://dorislab.github.io/DoriBT/minute-execution.html)。[示例页](https://dorislab.github.io/DoriBT/examples.html)有 23 个下载入口，合计 21 份不同脚本，逐份与标签源码核对一致。用公开安装的 Numba 环境、下载的脚本和对应版本的教程正文复跑 22 条命令和 9 段代码，全部通过。

标签中的 README 及 PyPI 项目介绍沿用上传时已验证的上一版测试徽章。主分支在本次工作流完成后切换到本版证据。完整验收附于 Release，发行标签与包保持不变。
