# DoriBT 0.10.0 Beta 发布验收

[源代码](https://github.com/DorisLab/DoriBT/tree/a9afcaf8aa61da71c36c293eeed1d5e0a156fe0b) · [v0.10.0](https://github.com/DorisLab/DoriBT/releases/tag/v0.10.0) · [PyPI](https://pypi.org/project/doribt/0.10.0/) · [发行流程](https://github.com/DorisLab/DoriBT/actions/runs/49692499429) · [手册部署](https://github.com/DorisLab/DoriBT/actions/runs/49693396116)

项目继续采用 Beta 分类。此版本的引擎对应改号前的 1.1.0，保留当时的[原始验收](https://github.com/DorisLab/DoriBT/blob/main/engineering/history/release-1.1.0.md)。下文记录本次重新构建与独立安装的结果。

## 测试和发行文件

- Windows Python 3.13 本地基础版通过 856 项，Numba 通过 1,373 项。依赖审计、包内容与可执行教程均通过。
- 发行工作流的 23 个作业全部成功。Linux Python 3.13 [原生扩展与 Numba](https://github.com/DorisLab/DoriBT/actions/runs/49692499429/job/153069459963) 通过 1,415 项，含单独编译的 42 项。[Numba 覆盖率](https://github.com/DorisLab/DoriBT/actions/runs/49692499429/job/153069460367) 为 94%，统计包含分支。
- 分别从 PyPI 与 GitHub 下载 wheel 和源码包，核对同一次构建的 [SHA256SUMS](https://github.com/DorisLab/DoriBT/releases/download/v0.10.0/SHA256SUMS)。两种包中的 87 个源码与类型标记文件均与标签一致。与原 1.1.0 的 PyPI wheel 比对，只有版本声明发生变化，依赖范围相同。源码包中的 253 项文件清单与原版一致，未包含本机测试缓存。

| 文件 | SHA-256 |
| --- | --- |
| `doribt-0.10.0-py3-none-any.whl` | `64628bb4a9f8ba00a3afd41a5c2d0bde23631046e7f03ba90cf832c08b18e549` |
| `doribt-0.10.0.tar.gz` | `32a563539442e32ab76692bcd4caa5c415042d5d589965d8971901665e801dcd` |

## 公开安装和回放

Python 3.15 从 PyPI 独立安装基础包，快速示例期末权益为 10,895 元。Python 3.13 独立安装加速、绘图及数据连接器。两套环境都验证了策略部件、独立账户和决策日历，另以 Python 与 Numba 两种后端核对北交所和换股示例。

[选股回放样本](https://github.com/DorisLab/DoriBT/blob/v0.10.0/benchmarks/selection_components.py) 使用 2,520 日、100 只证券的合成行情。单线程与四线程各复核 20 个参数账户，目标、逐笔成交和每日账本与历史摘要一致。逐行和矩阵入口各复核 3,404 笔成交，单组和批次使用的行情摘要一致。

手册严格构建与独立安装环境中的教程验证通过。线上核对首页、安装、行情输入、策略部件、批量回放、结果、性能、市场规则、API、中文搜索与下载链接。下载的 8 个示例与发布标签逐字节一致，均在公开安装环境运行通过。
