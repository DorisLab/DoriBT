# DoriBT 0.7.0 发布验收

2026 年 12 月 4 日，正式标签 `v0.7.0` 发布到 PyPI 和 GitHub，中文手册由同一标签部署到 Pages。发行提交为 `8223b13ed25617ffa827bd9fa5a8d4f7506738a7`。[功能与手册合并记录](https://github.com/DorisLab/DoriBT/pull/34) · [GitHub Release](https://github.com/DorisLab/DoriBT/releases/tag/v0.7.0) · [PyPI](https://pypi.org/project/doribt/0.7.0/)

## 发行检查

- Windows 和 Linux 上的 Python 3.13、3.14、3.15 通过 Python／Numba 后端门禁。Linux 原生扩展、旧依赖组合、依赖审计与凭据扫描均通过。发行流程的 23 个作业成功，包含构建与 PyPI 发布。[发行工作流](https://github.com/DorisLab/DoriBT/actions/runs/47336706822)
- Linux x86_64、Python 3.13、原生扩展与 Numba 的完整测试为 1,168 项通过。普通 Linux Numba 作业的含分支覆盖率为 94%。GitHub 首页徽章链接到这两个作业。PyPI 的项目长描述保留打包时已核验的上一版徽章。[完整测试](https://github.com/DorisLab/DoriBT/actions/runs/47336706822/job/145053820848) · [覆盖率](https://github.com/DorisLab/DoriBT/actions/runs/47336706822/job/145053821436)
- Windows 本地的 Python 和 Numba 门禁分别通过 646、1,126 项，原生扩展专属用例由 Linux 作业覆盖。两种后端的隔离 wheel 检查、依赖审计及手册严格构建均通过。

## 公开发行包

从 PyPI 下载两个文件，逐字节计算 SHA-256。与构建生成的 `SHA256SUMS` 及 GitHub Release 下载文件一致。GitHub `pypi` 环境部署成功。[校验清单](https://github.com/DorisLab/DoriBT/releases/download/v0.7.0/SHA256SUMS)

| 文件 | SHA-256 |
| --- | --- |
| `doribt-0.7.0-py3-none-any.whl` | `152cc3738df2c5ba048d0124fc62e42c5337468456880676c5110a0dbae7af0a` |
| `doribt-0.7.0.tar.gz` | `aa426e61106eba7154bb0f29acbd378316cb683a910e695000b008f780fd8e77` |

Windows 的两个全新环境均由 pip 从公开 PyPI 安装，`pip check` 通过。Python 3.15.0 的基础安装只有 NumPy 运行依赖，三日离线回测买入 900 股，费用 5 元，期末权益 10,895 元。Python 3.13.16 的 `doribt[doridata,numba,plot]` 安装得到 DoriData 0.5.3、Numba 0.68.1 和 Matplotlib 3.11.2，已验证画图和预计算目标的 Numba 执行。

## 在线手册与行情示例

Pages 的构建和部署均成功。验证了首页、安装、获取数据、快速回测、项目介绍、性能、API 和 `llms.txt`。公开 API 页包含 `doribt.MarketData.from_doridata` 锚点。浏览器中复制完整 Python 示例显示成功，搜索“最低佣金”得到相关页面。索引包含 DoriData。[Pages 运行](https://github.com/DorisLab/DoriBT/actions/runs/47337746746) · [在线快速回测](https://dorislab.github.io/DoriBT/guide/quickstart.html)

从快速回测页面下载 `doridata_daily.py`，文件 SHA-256 为 `579b6459de15fe7e70bede8cd1ec898bf6a933a62f558e24b627ad94f3cfe25f`。用公开安装的 DoriBT 0.7.0 和 DoriData 0.5.3 读取腾讯的中芯国际日线，运行记录标明 `688981.SH=tencent`。

| 成交日 | 股数 | 成交价（元） | 费用（元） |
| --- | ---: | ---: | ---: |
| 2020-07-20 | +200 | 77.19 | 5.31 |
| 2020-07-21 | −200 | 78.30 | 20.97 |
| 2020-07-22 | +200 | 77.80 | 5.31 |

初始资金 100,000 元，期末权益 100,544.41 元，与教程一致。手册中的七框架性能数字取自 0.6.2 的已有测量，原始记录随仓库发布。[逐轮计时与对账](https://github.com/DorisLab/DoriBT/blob/v0.7.0/engineering/benchmarks/selection-sweep-20261201.md)
