# 安装

当前版本为 **0.11.0**。安装指定版本可运行 `python -m pip install "doribt==0.11.0"`。如果已安装早期的 1.x 包，请在独立环境中显式指定此版本，保留原研究环境以便复核。

可在 [GitHub Release](https://github.com/DorisLab/DoriBT/releases/tag/v0.11.0) 下载校验值，在 [PyPI](https://pypi.org/project/doribt/0.11.0/) 核对发行文件。

DoriBT 支持 Windows 和 Linux 上的 CPython 3.13–3.15。按行情来源选择安装命令。

| 用途 | 安装命令 |
| --- | --- |
| 读取免费日线，运行本手册的快速回测 | `python -m pip install "doribt[doridata]==0.11.0"` |
| 使用已有 NumPy 矩阵、CSV 或 DataFrame | `python -m pip install "doribt==0.11.0"` |
| 已有行情，使用 Numba 加速 | `python -m pip install "doribt[numba]==0.11.0"` |
| 同时使用免费日线、Numba 加速与 Matplotlib 绘图 | `python -m pip install "doribt[doridata,numba,plot]==0.11.0"` |

基础包只依赖 NumPy。`doridata`、`numba` 与 `plot` 可以自由组合。使用 Numba 时在回测配置中指定 `RunConfig(backend="numba")`。首次运行需要编译，重复试参时可复用同一份行情。[后端与计时范围](../performance.md)

## 在独立环境中安装

```sh
python -m venv .venv
```

在 Windows PowerShell 中运行 `.venv\Scripts\Activate.ps1`，在 Linux 中运行 `source .venv/bin/activate`。激活后，在同一终端安装并检查版本。

```sh
python -m pip install "doribt[doridata]==0.11.0"
python -c "import doribt; print(doribt.__version__)"
```

接下来可以[获取行情](data.md)，或直接下载并运行[快速回测示例](quickstart.md)。中文图表使用系统字体，Debian／Ubuntu 可安装 `fonts-noto-cjk`。

## 从 0.10.2 升级

原有回测调用和基础依赖不变。[账户分析与数学计算](analysis.md)、[参数搜索和样本外验证](search.md)、[因子评价和分组回测](factors.md) 均可在基础安装中运行。断点仅在显式指定文件路径时写入。旧研究复现请保留原安装版本、行情快照和配置，新版本的源码指纹会变化。

## 从 0.10.1 或更早版本升级

- 多证券组合含风险警示区间时，旧版可能漏掉代码排序末位以外的限额。申报跨越数量、步长或最小价位调整日，或大额目标拆单留下不足起买量的尾数时，成交也可能变化。建议对相关账户从头复跑，连同共享资金、撤单和后续调仓一并核对。
- 发生换股且曾清仓后继股时，重新核对交易轮次、持有天数和胜率。目标完成时间和日频基准指标的变化见[交易账本](../results.md)。若使用掩码数组，先明确缺失时是沿用信号、空仓还是跳过决策。
- 北交所日线入口要求 DoriData 0.5.13 或更新的 0.5.x。曾用较早版本取六只试点股时，请复核 2025-05-06 至 2025-10-08 的[分段查询](data.md)和原始缓存。
- 绘图扩展的间接依赖 Pillow 13.0.0 有一项[限期审计例外](https://github.com/DorisLab/DoriBT/blob/v0.11.0/docs/quality.md)。基础安装不包含该依赖。

## Python 与依赖版本

| Python | NumPy 下限 | 可选 Numba 下限 |
| --- | --- | --- |
| 3.13 | 2.1 | 0.61 |
| 3.14 | 2.3.3 | 0.63 |
| 3.15 | 2.5.2 | 0.68 |

当前依赖范围为 NumPy < 3、Numba < 0.69，llvmlite 由 Numba 配对安装。支持常规 GIL 的 CPython。

Python 3.13＋NumPy 2.1.3／Numba 0.61.2，以及 Python 3.14＋NumPy 2.3.5／Numba 0.63.1 也已通过实测。[0.10.0 复测](../performance.md)使用 CPython 3.13.5。此前的[解释器对照](../performance-history.md#同机比较三个-python-版本)使用旧版引擎，选择环境时请同时核对 NumPy 和 Numba 的兼容范围。

Linux x86_64 的源码构建还可启用[原生扩展](../native-records.md)，进一步加快部分编译路径的记录转换。
