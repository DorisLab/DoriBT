# DoriBT 0.8.0 实施计划与发布验收

| 顺序 | 交付 | 验收依据 |
| --- | --- | --- |
| 1 | 在 0.7.0 留存固定输入的 Python、Numba 基线 | 行情准备、预热后中位数、完整账本指纹和实际执行路径 |
| 2 | DoriData 提供北交所历史代码对应、适用来源提示以及交易日事实与行情覆盖检查 | 使用公开换码表、人工行情和缺行案例离线复跑 |
| 3 | DoriBT 取消规则与普通个人股息税的人为截止，记录规则核验日期 | 保留历史起点与法定期限，用跨核验日及税务处置用例验证 |
| 4 | 增加北交所普通现金股票日线规则，贯通跨换码持仓 | 核对历史费率、申报步长、特殊日期、逐日现金与持仓 |
| 5 | 提供导入覆盖报告、撮合口径及红利税对照样例 | 真实日历独立于行情，已知停牌、未上市、未知缺数分别报告 |
| 6 | 对照前述沪深风险警示申报约束、换股案例，区分实现与研究范围 | 单日限额含在途数量，换股权益与可卖日期分别核验 |
| 7 | 运行双后端、文档、安装包门禁并重测基线 | 普通回测账本一致、保持编译路径；同机热运行中位数持续变慢超过 5% 时调查并修复 |
| 8 | 按依赖顺序发布 DoriData、DoriBT | 检查公开发行文件、安装、示例、在线手册和原始回执 |

## 本机验收

- 交易规则和股息税分别写入版本和来源。2026-10-12 之后的回测可继续运行，北交所股息税仍保留 2027-12-31 的法定股权登记日期限。风险警示需要证券级、有来源的状态区间。
- 北交所覆盖普通现金股票。DoriData 支持 248 组历史代码，分别支持以当时交易代码和以新代码追溯存储的行情。跨换码离线教程验证 101 股持仓。另用本地未复权 MiniQMT 快照的四个交易日，通过公开适配入口在两后端复跑，两笔模拟成交，现金、持仓、可卖数量与权益全部符合独立 Decimal 推算，期末现金为 9,961.80 元。此验证的涨跌停边界按普通交易日幅度和前收盘计算，行情原件未公开。公开示例的数据为人工行情。
- 海通证券吸收合并案例按公告复核登记、摘牌、发行人取得登记证明和投资者可卖日；权益待入账期间仍可估值。回归用例同时验证日终净额 FIFO 以及同日回补对递延税的影响。
- 固定 24 证券、300 个人工交易日，两个版本交替启动独立进程，每个版本三进程，中位数再取中位数。准备 +2.61%，Python 回调 −1.95%、预计算 −4.09%，Numba 回调 −6.63%、预计算 −7.06%。普通预计算保留编译执行，全部成交及逐日现金、持仓、可卖和权益哈希一致。另以 40 证券、252 日、含非活动区间的输入对比，两版完整账本哈希一致。
- 北交所单股、300 个交易日，Numba 预计算普通规则 7.58 ms，显式启用风险警示约束 12.99 ms。两种设置各 29 笔成交，权益序列一致。启用额度的样本通过逐 bar 执行器核对在途买单，继续使用 Numba 撮合。以上均为同机预热测试。[原始测量与参数](../benchmarks/market-upgrade-0.8.0.json) · [基准脚本](../../benchmarks/market_upgrade.py)
- DoriData [0.5.12 发行](https://github.com/DorisLab/DoriData/releases/tag/v0.5.12) 已在 PyPI 公开，wheel 与 sdist 均核对 SHA-256。107 项测试及 52 个子测试通过。[选源与代码口径](https://github.com/DorisLab/DoriData/blob/v0.5.12/docs/sources.md)
- Windows 本地 Python 门禁通过 657 项，Numba 门禁通过 1,143 项，后者分支覆盖率合计 93%。两个后端各 42 项平台／环境相关用例跳过。两个 wheel 隔离检查、锁定依赖审计、严格文档构建与可执行教程均已通过。

## 公开发行

正式标签 `v0.8.0` 对应提交 `3030d16071658fe6eb87dfdeb4beb179e5f94d14`。Windows、Linux 的 Python 3.13–3.15 双后端、原生扩展、旧依赖、凭据扫描及锁定依赖审计全数通过。Linux x86_64 Python 3.13 强制原生扩展通过 1,185 项，常规 Numba 分支覆盖率合计 94%。打包及 PyPI 受信发布成功，`pypi` 部署 8382211213 状态为 success。[功能合并记录](https://github.com/DorisLab/DoriBT/pull/37) · [发行工作流](https://github.com/DorisLab/DoriBT/actions/runs/48088560901) · [原生扩展](https://github.com/DorisLab/DoriBT/actions/runs/48088560901/job/147555625473) · [分支覆盖率](https://github.com/DorisLab/DoriBT/actions/runs/48088560901/job/147555625883)

从公开 PyPI 和 GitHub Release 分别下载 wheel、sdist 并计算 SHA-256，均与本次构建清单一致。[GitHub Release](https://github.com/DorisLab/DoriBT/releases/tag/v0.8.0) · [PyPI](https://pypi.org/project/doribt/0.8.0/) · [校验清单](https://github.com/DorisLab/DoriBT/releases/download/v0.8.0/SHA256SUMS)

| 文件 | SHA-256 |
| --- | --- |
| `doribt-0.8.0-py3-none-any.whl` | `49c9dc9b9d6c33f1ff68cdd3adc9bcf83d2f35649e96653921911d66134cf131` |
| `doribt-0.8.0.tar.gz` | `deb8263618f923a9e3b5a13ffa83c690e06ab63a05844e46f1f8a66de12d86ac` |
| `doridata-0.5.12-py3-none-any.whl` | `6227a0844c050c12ea964e1048442b5035604a833c03c607156fa81b2c58f513` |
| `doridata-0.5.12.tar.gz` | `1af305c1df4a455c362366242dfbebb34894d0f12c50491b37a2f39994a1d56e` |

公开 PyPI 基础安装在 Python 3.15 的隔离环境执行三日示例，期末权益 10,895 元，运行依赖仅 NumPy。Python 3.13 的 `doribt[doridata,numba,plot]` 获得 DoriData 0.5.12、Numba 0.68.1、Matplotlib 3.11.2。两个后端分别复跑了换码和整股吸收合并示例，成交与现金一致。DoriData 的两个文件已与本机验收产物及 PyPI 实际下载核对。[DoriData 发布流程](https://github.com/DorisLab/DoriData/actions/runs/48087566427)

## 在线手册

Pages 构建及部署均成功。在线核验首页、安装、数据教程、规则、API、撮合、公司行动、搜索索引和 llms.txt。两个教程附件字节均与正式标签相同。北交所示例 SHA-256 为 `349b623d41cd94d3f0d8f215133931e002d65ba31d7200cf85714722ccfeb278`，换股示例为 `75144ce1aa66e5b1a718e26ac75e1a786d5f4784418b167a5ec299cfb39aaa87`。两份下载脚本均以公开安装的发行包执行。[Pages 运行](https://github.com/DorisLab/DoriBT/actions/runs/48089943870) · [获取数据](https://dorislab.github.io/DoriBT/guide/data.html) · [换股权益](https://dorislab.github.io/DoriBT/corporate-actions.html)
