# DoriBT 1.0.0 发布验收

正式标签 [v1.0.0](https://github.com/DorisLab/DoriBT/tree/v1.0.0) 指向 `9e8c6ee00a9418fa1aad802111bee8588f1bf041`。[功能合并记录](https://github.com/DorisLab/DoriBT/pull/39) · [发行流程](https://github.com/DorisLab/DoriBT/actions/runs/49640712451) · [PyPI](https://pypi.org/project/doribt/1.0.0/) · [GitHub Release](https://github.com/DorisLab/DoriBT/releases/tag/v1.0.0)

## 行为与性能

- 先验证整数目标转换与同一行情上的多个独立账户，再加入矩阵部件和决策日历。对照直接目标、组合目标和分批调用的执行顺序、逐笔成交、每日现金、持仓与权益。股数目标摘要新增证券申报顺序。
- Windows x64 的基础、Numba 本地检查分别通过 783、1,293 项。完整编译和带特殊规则的样本分别计时。公开的 20 组搜索在复用行情、逐组重算时从 1.736 秒缩短至 1.051 秒。共享中间结果后单线程 0.699 秒，四线程 0.600 秒，280 个账户通过归档核对。
- 低频回调样本未见稳定加速。北交所普通首测慢 7.32%，8 对进程加测的配对中位数为 +1.68%。单组从已有数组重建全部输入耗时仍高，含回放 7.271 秒。[原始数字、运行条件与限制](https://github.com/DorisLab/DoriBT/tree/v1.0.0/engineering/benchmarks/release-1.0.0)

## 公开发行

23 项任务全部成功，含 Windows、Linux 上 Python 3.13–3.15 双后端、旧依赖、原生扩展、凭据扫描、依赖审计、构建和受信发布。三个 Linux 原生环境各通过 1,335 项。Linux Python 3.13 常规 Numba 的含分支覆盖率为 94%。GitHub 的 `pypi` 部署 8580333169 状态为 success。工作流有部分 Actions 使用旧版 Node.js 运行时的迁移提示，运行中由平台切至 Node.js 24。[原生扩展](https://github.com/DorisLab/DoriBT/actions/runs/49640712451/job/152886550346) · [覆盖率](https://github.com/DorisLab/DoriBT/actions/runs/49640712451/job/152886550403)

从 [PyPI](https://pypi.org/project/doribt/1.0.0/#files) 和 [GitHub](https://github.com/DorisLab/DoriBT/releases/tag/v1.0.0) 分别下载发行包，与同一次构建的 [SHA256SUMS](https://github.com/DorisLab/DoriBT/releases/download/v1.0.0/SHA256SUMS) 一致。两个包内的 84 份源码文件与标签一致。

| 文件 | SHA-256 |
| --- | --- |
| `doribt-1.0.0-py3-none-any.whl` | `c408e6d17456402eac41cab597311b7528e5857c28b555a02cb0c8942599b1a3` |
| `doribt-1.0.0.tar.gz` | `ab8e5e32cfc3e10e3977a699dc934fe61939386868cbabb9b2ce273e2f0f7f95` |

Python 3.15 从公开 PyPI 全新安装基础包，仅依赖 NumPy 2.5.5，三日样例期末权益 10,895 元。Python 3.13 从公开 PyPI 安装 `doribt[doridata,numba,plot]`，得到 DoriData 0.5.13、Numba 0.68.1、Matplotlib 3.11.2。两套安装均通过部件、批次与决策日历核对。可选依赖环境还验证了两个后端的北交所与换股案例、并发批次、完整教程和文档代码块。

## 手册

[文档部署](https://github.com/DorisLab/DoriBT/actions/runs/49642104548)成功。在线核对首页、[部件示例](https://dorislab.github.io/DoriBT/guide/components.html)、[批量回放](https://dorislab.github.io/DoriBT/scheduled-execution.html)、性能、市场规则、API 锚点、代码复制控件、中文搜索索引和 llms.txt。在线下载的 strategies、components、decision_schedule、target_batch、slippage、bse_history、share_exchange 七份示例与标签逐字节相同，均在公开安装环境执行成功。
