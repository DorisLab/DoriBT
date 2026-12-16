# DoriBT 0.10.1 Beta 发布验收

[源代码](https://github.com/DorisLab/DoriBT/tree/8a82a66362d2e6039c2e8c957ebd3c286870fbfe) · [GitHub 预览版](https://github.com/DorisLab/DoriBT/releases/tag/v0.10.1) · [PyPI](https://pypi.org/project/doribt/0.10.1/) · [发行流程](https://github.com/DorisLab/DoriBT/actions/runs/49713796103) · [手册部署](https://github.com/DorisLab/DoriBT/actions/runs/49714797381)

2026 年 12 月 16 日发布。此补丁更新发行包的项目说明、中文接口帮助和手册。PyPI 保持 Beta 分类，GitHub 标记为预览版。

## 源码和兼容性

- 以 0.10.0 为基线，逐项比较 48 个顶层导出和 61 个公开方法，109 项签名均未改变。安装包中这 109 项均有中文说明，原先缺少专门说明的 68 项已补齐。
- 比较两个公开 wheel，去除文档字符串和版本常量差异后，85 个 Python 文件的语法树一致。原生扩展源码和类型标记未变。项目依赖范围、锁定的第三方依赖均未改变。
- 引擎源码摘要包含注释和版本声明，运行来源会随版本更新。下述回放单独核对行情、成交和账户账本。

## 本地与云端检查

- Windows Python 3.13.16 通过 Ruff 格式与静态检查、文件长度限制、mypy、依赖审计和隔离安装检查。Python 后端通过 856 项，Numba 通过 1,373 项。两者各跳过 42 项原生扩展测试，另在 Linux 编译后执行。wheel 和源码包通过 Twine 严格检查。
- 发行工作流 23 个作业全部成功，覆盖 Windows 和 Linux、Python 3.13 至 3.15、两种后端、旧依赖、原生扩展、凭据扫描、依赖审计、构建与发布。Linux Python 3.13 [原生扩展与 Numba](https://github.com/DorisLab/DoriBT/actions/runs/49713796103/job/153140487815) 通过 1,415 项。[Numba 覆盖率](https://github.com/DorisLab/DoriBT/actions/runs/49713796103/job/153140487885) 为 94%，含分支。
- [发布作业](https://github.com/DorisLab/DoriBT/actions/runs/49713796103/job/153142774021)和 `pypi` 环境部署均成功。对照 [SHA256SUMS](https://github.com/DorisLab/DoriBT/releases/download/v0.10.1/SHA256SUMS)，从 PyPI 和 GitHub 分别下载的两种包与同一次工作流的 `release-dist` 逐字节相同。两种包中的 87 个源码和类型标记文件均与标签一致。源码包共 254 个文件，较 0.10.0 新增历史性能页。

| 文件 | SHA-256 |
| --- | --- |
| `doribt-0.10.1-py3-none-any.whl` | `09e627ba52b2046a49a9448812aa80da530187ed3d875433ba8fd6c79cb557b8` |
| `doribt-0.10.1.tar.gz` | `9d366e8cbba60c9780e2e7b6c670a0a4bb4cd2b48a42757da4988f6db9fa48f9` |

## 公开安装与回放

从公开 PyPI 分别安装 Python 3.15.0 基础包和 Python 3.13.16 的 `doribt[doridata,numba,plot]`。依赖检查通过，两个环境的 87 个包文件均与公开 wheel 一致。快速示例期末权益均为 10,895 元。运行 PyPI 项目说明里的两段代码，核对三笔成交的日期、数量、价格和费用，期末持有 200 股，权益 100,544.41 元。

- 在三日两只 ETF 的样本中分别测试默认日线模式与 `BarExecution`，核对固定委托和持续目标的撤销。两种模式各自的意图、委托、成交、现金、权益、持仓和统计均与 0.10.0 对应结果一致。
- [选股样本](https://github.com/DorisLab/DoriBT/blob/v0.10.1/benchmarks/selection_components.py)使用 2,520 日、100 只证券。矩阵和逐行导入各复核单组 3,404 笔成交，在两个入口下又各以单线程、四线程回放 20 个参数账户。行情指纹和每组目标、成交、现金、持仓、权益摘要均与 0.10.0 一致。该样本的价格、现金与权益按分比较，数量按股比较。
- [12 账户样本](https://github.com/DorisLab/DoriBT/blob/v0.10.1/benchmarks/strategy_runtime.py)另以 252 日、30 只证券和四线程复核，股数目标、权重目标与函数回调三类账本摘要均与 0.10.0 相符。
- 本轮复核执行结果，未重测其他框架。性能表仍使用 [0.10.0 的原始计时和环境](https://github.com/DorisLab/DoriBT/tree/main/engineering/benchmarks/retest-0.10.0)。

## 手册和项目页

Python 与 Numba 分别通过严格构建和公开安装环境的 21 条示例命令、9 段正文代码。GitHub Pages 部署成功，核对 32 个 HTML 页面的正文、链接和锚点，以及 `llms.txt`。线上 109 个 API 锚点全部可用，中文搜索、代码复制按钮、深层链接和示例下载正常。20 个下载文件与标签逐字节一致，其中 17 个 Python 示例均在公开安装环境执行通过。

PyPI 发行说明与 `v0.10.1` 的 README 一致。发行包保留了构建前已验证的 0.10.0 测试徽章。发行完成后，GitHub 主分支的测试和覆盖率徽章链接到本次实际作业。
