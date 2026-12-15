# DoriBT 1.1.0 发布验收

正式标签 [v1.1.0](https://github.com/DorisLab/DoriBT/tree/v1.1.0) 指向 `fef38a95d2376f27011225a02617a5850d02d7c7`。[功能变更](https://github.com/DorisLab/DoriBT/pull/41) · [发行流程](https://github.com/DorisLab/DoriBT/actions/runs/49649942588) · [PyPI](https://pypi.org/project/doribt/1.1.0/) · [GitHub Release](https://github.com/DorisLab/DoriBT/releases/tag/v1.1.0)

## 输入、回放和性能

- 日线 NumPy 矩阵按交易日和证券顺序导入。校验价格精度、OHLC、申报规则生效日期、上市状态、停牌、换股和价格边界，按需取单行。原始数组修改后快照不变。同样的行情、来源、日历、规则和公司行动可复现逐行输入的 SHA-256。
- Windows 本地 Python 3.13 基础检查通过 856 项，Numba 检查通过 1,373 项。另用 NumPy 2.1.3、Numba 0.61.2 和独立安装的 wheel 通过 1,373 项。三个环境各有 42 项原生扩展测试由专用构建另验。
- 合成数据 2,520 日 × 100 只证券，单核预热后重建行情并回放一组。DoriBT 1.0.0 逐行、1.1.0 逐行、1.1.0 矩阵和 vectorbt 1.2.2 的中位数依次为 7.105、3.922、0.167 和 0.085 秒。额外交替重建 30 次，矩阵和 vectorbt 分别用时 0.169 和 0.086 秒。首次序列化和行情摘要约占矩阵路径的 90 毫秒。两种框架的校验工作不同。
- 复用行情搜索 20 组参数，矩阵路径中位数 0.923 秒，复用选股和择时部件后用时 0.643 秒。首次比较中逐行路径搜索慢约 8%，再轮换四种实现的执行先后顺序 16 轮，未复现该回退。两次搜索分别核对 480 和 1,280 个账户。[环境、方法和各轮数据](https://github.com/DorisLab/DoriBT/tree/v1.1.0/engineering/benchmarks/release-1.1.0)

## 公开发行

23 项任务全部成功，覆盖 Windows 与 Linux 上的 Python 3.13–3.15、Python 与 Numba 两个后端、较早的依赖版本、原生扩展、凭据扫描、依赖审计、构建和受信发布。三个 Linux 原生扩展环境各通过 1,415 项。Linux Python 3.13 常规 Numba 的含分支覆盖率为 94%。 GitHub 的 `pypi` 部署 8581489460 状态为 success。工作流提示部分 Actions 的 Node.js 20 运行时由平台切换为 Node.js 24。[原生扩展](https://github.com/DorisLab/DoriBT/actions/runs/49649942588/job/152919670073) · [覆盖率](https://github.com/DorisLab/DoriBT/actions/runs/49649942588/job/152919670677)

从 [PyPI](https://pypi.org/project/doribt/1.1.0/#files) 和 [GitHub](https://github.com/DorisLab/DoriBT/releases/tag/v1.1.0) 分别下载两个发行包，对照同一构建的 [SHA256SUMS](https://github.com/DorisLab/DoriBT/releases/download/v1.1.0/SHA256SUMS)。两个包中的 87 份 Python、C 源码及类型标记文件均与发布标签逐字节一致。

| 文件 | SHA-256 |
| --- | --- |
| `doribt-1.1.0-py3-none-any.whl` | `d2b53c699f91a09a6661a26868a62cfd42471e8855b1ade6d468b72fcac4457c` |
| `doribt-1.1.0.tar.gz` | `47c870ac97c577c2f403497d5bd06c3efddf117d8664a3c874fa024efacadadb` |

Python 3.15 从公开 PyPI 全新安装基础版及 NumPy 2.5.5，快速示例期末权益 10,895 元。Python 3.13 安装 `doribt[numba,plot,doridata]`，得到 Numba 0.68.1、Matplotlib 3.11.2、DoriData 0.5.13。两套环境都验证了三日矩阵的两笔成交、完整持仓、批量回测和决策日历。两种后端的北交所及换股示例、独立安装的可执行教程和正文代码块通过。

以公开安装的 1.1.0 运行[选股脚本](https://github.com/DorisLab/DoriBT/blob/v1.1.0/benchmarks/selection_components.py)，逐行入口 1 轮、矩阵入口 3 轮，均通过 3,404 笔成交的单组核对。复用矩阵和部件搜索 2 轮，共 40 组账本匹配归档。相同输入的行情摘要在这三种用法中一致。

## 手册

[文档部署](https://github.com/DorisLab/DoriBT/actions/runs/49651280579)成功。在线核对[日线矩阵输入](https://dorislab.github.io/DoriBT/guide/data.html)、[性能与计时范围](https://dorislab.github.io/DoriBT/performance.html)、首页、策略部件、批量回放、市场规则、API 锚点、中文搜索索引、复制控件与 llms.txt。下载 daily_arrays、strategies、components、decision_schedule、target_batch、slippage、bse_history 和 share_exchange 八份示例，逐一与发布标签比较字节并在公开安装环境运行。
