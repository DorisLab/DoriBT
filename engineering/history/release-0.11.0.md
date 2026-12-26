# DoriBT 0.11.0 发布验收

[源码](https://github.com/DorisLab/DoriBT/tree/008654619c1bdd68e531aeba4f61fad7cfd7bab1) · [GitHub Release](https://github.com/DorisLab/DoriBT/releases/tag/v0.11.0) · [PyPI](https://pypi.org/project/doribt/0.11.0/) · [发行工作流](https://github.com/DorisLab/DoriBT/actions/runs/52017112802) · [手册工作流](https://github.com/DorisLab/DoriBT/actions/runs/52017894768)

2026 年 12 月 26 日（UTC），[PR #51](https://github.com/DorisLab/DoriBT/pull/51) 合入主分支，标签 `v0.11.0` 指向 `008654619c1bdd68e531aeba4f61fad7cfd7bab1`。GitHub 发行标题为 `DoriBT 0.11.0`，README 直接标注版本号。PyPI 保留标准分类 `Development Status :: 5 - Production/Stable`，基础运行依赖仍只有 NumPy。核对 0.10.2 发行的标题、正文、更新时间、标签及四项附件，均未变化。

## 交付与验证范围

[实施计划](https://github.com/DorisLab/DoriBT/blob/v0.11.0/engineering/plan-0.11.0.md)中的四项研究能力已交付。账户摘要使用日末采样，数学运算按时点和证券对齐。参数搜索可以按批保留摘要并重跑选中的账本。因子评价按当时可见的分值分组，独立计算未来收益。验证账户按窗口重置，不能解释成连续持仓。自定义函数的时序仍由编写者保证。

- Windows CPython 3.13.16 的完整本地入口通过。Python 通过 1,009 项，排除 592 项需 Numba 的测试。Numba 通过 1,601 项，含分支覆盖率 95%。各有 42 项原生扩展测试在 Linux 验证。Ruff、文件长度、mypy、Gitleaks、actionlint 和 Twine 严格检查通过。
- Ubuntu 24.04 x86_64 强制加载原生记录扩展，1,643 项全部通过。独立打包首次缺少 NumPy 2.5.4 的离线缓存，联网按原版本重跑通过。验证了从 sdist 构建纯 Python 和原生 wheel、安装、RECORD、实际扩展调用及找不到编译器时的失败。
- Windows 两组旧依赖使用 DoriData 0.5.13，分别为 CPython 3.13.16 + NumPy 2.1.3 + Numba 0.61.2、CPython 3.14.8 + NumPy 2.3.5 + Numba 0.63.1。各安装实际 wheel，通过 1,601 项，原生扩展 42 项另测。两后端均通过本地手册检查。
- 迭代中源码指纹实现更改后，旧测试只拦截了原先的读取方式。现改为实际修改并恢复临时 C 源码，核对每次运行都能识别变化。完整套件已复跑。

## 同机性能

[对照条件、脚本和原始记录](https://github.com/DorisLab/DoriBT/tree/v0.11.0/engineering/benchmarks/research-0.11.0)保留了两次较短预检、48 轮交替回放和 12 对空缓存首批。对照 0.10.2，12 个场景在两个后端的现金、持仓、权益、意图和逐笔记录均一致。

| 预热后中位耗时 | 0.10.2 | 0.11.0 |
| --- | ---: | ---: |
| 日线普通权重，Python | 73.59 ms | 73.40 ms |
| 日线普通权重，Numba | 17.25 ms | 16.22 ms |
| 实际触及日累计买入限额，Python | 14.61 ms | 14.46 ms |
| 实际触及日累计买入限额，Numba | 9.56 ms | 9.26 ms |

单项中位耗时的最大增幅为 Python 无持仓分红的 3.1%。首批 Numba 回测含即时编译的中位数从 11.76 秒增至 11.87 秒。首批与预热后分别计时。

504 个合成交易日、100 只 ETF、20 组参数、每轮 65,688 笔成交，单线程 Numba 三轮对照。持有完整账本再提取摘要与每批 4 组搜索的指标和受限原因一致，中位耗时分别为 2.535 和 1.737 秒。最高采样驻留内存分别为 538.3 和 166.6 MiB。采样间隔约 10 毫秒，可能低估瞬时峰值。结果仅适用于所测场景。

## 工作流与公开资产

- 发行工作流 23 个作业全部成功，涵盖 Windows 和 Linux、Python 3.13 至 3.15、两种后端、旧依赖、原生扩展、打包、依赖审计与凭据扫描。[Linux 3.13 原生扩展与 Numba](https://github.com/DorisLab/DoriBT/actions/runs/52017112802/job/160832635354) 通过 1,643 项。[Linux 3.13 Numba](https://github.com/DorisLab/DoriBT/actions/runs/52017112802/job/160832635524) 通过 1,601 项，另有 42 项需原生扩展，含分支覆盖率 95%。
- [上传作业](https://github.com/DorisLab/DoriBT/actions/runs/52017112802/job/160834526496) 与 `pypi` 部署 8870290752 成功。分别从 PyPI 和 GitHub 重新下载的两个安装包均与工作流的 `release-dist` 及 [SHA256SUMS](https://github.com/DorisLab/DoriBT/releases/download/v0.11.0/SHA256SUMS) 一致。wheel 的 101 项 RECORD 逐项核对，97 份包内源码与类型标记匹配标签和性能基准安装包。Windows 和 Linux 构建的 wheel 归档平台字段不同，解压后所有条目逐字节相同。源码包共 283 个文件，除生成的 PKG-INFO 外逐份对照标签。两种发行包元数据一致，未包含工程记录、环境或二进制扩展。

| 产物 | SHA-256 |
| --- | --- |
| `doribt-0.11.0-py3-none-any.whl` | `cf80ca9d62674dad6c75ac4fb5f0970ea163d1c657ef177a2018942d9a52acd8` |
| `doribt-0.11.0.tar.gz` | `8516754e2728e12e182f4b032644d58fe53fb7b044f30783fc160fb4d580c0c1` |

## 公开安装

- 首次访问 PyPI 安装索引时新版本尚未列出。索引更新后，在仓库外的两个全新 Windows CPython 3.13.16 环境中禁用 pip 缓存，按包名与版本安装。安装报告中的来源 URL 与 SHA-256 均对应官方 wheel，两次 `pip check` 均通过。
- 基础安装只新增 DoriBT 与 NumPy 2.5.5。另一个环境安装 `doribt[doridata,numba,plot]==0.11.0`，解析到 DoriData 0.5.14、Numba 0.68.1、Matplotlib 3.11.2。另按锁定依赖对公开 wheel 运行两后端独立安装检查。
- 两环境分别执行发行说明中的组合、15 组参数与 5 组真实账户。验证 1、5、10、20 日的评价、2,220 行分组统计、最优参数和重放账本，指标及理论与实际收益一致。基础环境另验证跨进程中断恢复与训练赢家的留出期复用。

## 依赖审计与维护

- [锁定依赖审计](https://github.com/DorisLab/DoriBT/actions/runs/52017112802/job/160832635366) 中，含绘图的 27 项 Linux 依赖有一项 [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) 告警。非绘图的 17 项未发现已知告警。Windows 本地分别为 28 项中有一项、18 项无告警。Matplotlib 的可选依赖 Pillow 13.0.0 在发布时没有上游修复版，DoriBT 和 Matplotlib 源码均未引用 ImageMath。沿用[限期例外](https://github.com/DorisLab/DoriBT/blob/v0.11.0/docs/quality.md)，有修复版时提前更新，2027-01-10 UTC 起失效。
- 托管运行器对仍声明 Node.js 20 的操作给出迁移告警，本次按 Node.js 24 运行。后续单独升级工作流中的固定操作提交并复验。

## 在线手册

[构建与部署](https://github.com/DorisLab/DoriBT/actions/runs/52017894768) 两个作业均成功，`github-pages` 部署 8870322326 对应同一发行提交。

- 获取线上全部 35 个页面和 42 份关联资源，复核链接、中文搜索词条和 [API 参考](https://dorislab.github.io/DoriBT/api.html)的 55 个顶层导出、153 个对象与方法锚点。在浏览器搜索“因子”得到 17 页结果，可进入[因子评价与分组回测](https://dorislab.github.io/DoriBT/guide/factors.html)。
- [示例页](https://dorislab.github.io/DoriBT/examples.html)的 25 个下载入口对应 23 个不同脚本，通过公开 URL 下载并逐份与发行源码核对。以 PyPI 安装的 Numba 环境和线上脚本运行 24 条命令、12 份教程正文中的代码，全部通过。基础环境另独立运行 `factor_research.py`、`parameter_search.py` 与 `target_batch.py`。
- 浏览器中的代码按钮显示“复制成功”，内置浏览器的虚拟剪贴板未读到文本。示例页的链接带有下载属性，内置浏览器的下载事件等待超时。以上两项未确认系统剪贴板和浏览器保存文件的行为。逐份下载及运行结果来自独立 HTTP 检查。

发行标签和 PyPI 保存发布时的 README。主分支的测试和覆盖率徽章链接到本次工作流的实际作业。验收记录同时作为发行附件提供，标签与安装包不变。
