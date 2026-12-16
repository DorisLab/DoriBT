# 安装

当前版本为 **0.10.1 正式版**。安装指定版本可运行 `python -m pip install "doribt==0.10.1"`。如果已安装早期的 1.x 包，请在独立环境中显式指定此版本，保留原研究环境以便复核。

[GitHub 正式版](https://github.com/DorisLab/DoriBT/releases/tag/v0.10.1) 沿用首次发布的安装包和校验值。[PyPI](https://pypi.org/project/doribt/0.10.1/) 仍显示首次上传时的 Beta 分类。已经安装 `0.10.1` 的用户无需重装。

DoriBT 支持 Windows 和 Linux 上的 CPython 3.13–3.15。按行情来源选择安装命令。

| 用途 | 安装命令 |
| --- | --- |
| 读取免费日线，运行本手册的快速回测 | `python -m pip install "doribt[doridata]==0.10.1"` |
| 使用已有 NumPy 矩阵、CSV 或 DataFrame | `python -m pip install "doribt==0.10.1"` |
| 已有行情，使用 Numba 加速 | `python -m pip install "doribt[numba]==0.10.1"` |
| 同时使用免费日线、Numba 加速与 Matplotlib 绘图 | `python -m pip install "doribt[doridata,numba,plot]==0.10.1"` |

基础包只依赖 NumPy。`doridata`、`numba` 与 `plot` 可以自由组合。使用 Numba 时在回测配置中指定 `RunConfig(backend="numba")`。首次运行需要编译，重复试参时可复用同一份行情。[后端与计时范围](../performance.md)

## 在独立环境中安装

```sh
python -m venv .venv
```

在 Windows PowerShell 中运行 `.venv\Scripts\Activate.ps1`，在 Linux 中运行 `source .venv/bin/activate`。激活后，在同一终端安装并检查版本。

```sh
python -m pip install "doribt[doridata]==0.10.1"
python -c "import doribt; print(doribt.__version__)"
```

接下来可以[获取行情](data.md)，或直接下载并运行[快速回测示例](quickstart.md)。中文图表使用系统字体，Debian／Ubuntu 可安装 `fonts-noto-cjk`。

## Python 与依赖版本

| Python | NumPy 下限 | 可选 Numba 下限 |
| --- | --- | --- |
| 3.13 | 2.1 | 0.61 |
| 3.14 | 2.3.3 | 0.63 |
| 3.15 | 2.5.2 | 0.68 |

当前依赖范围为 NumPy < 3、Numba < 0.69，llvmlite 由 Numba 配对安装。支持常规 GIL 的 CPython。

Python 3.13＋NumPy 2.1.3／Numba 0.61.2，以及 Python 3.14＋NumPy 2.3.5／Numba 0.63.1 也已通过实测。[0.10.0 复测](../performance.md)使用 CPython 3.13.5。此前的[解释器对照](../performance-history.md#同机比较三个-python-版本)使用旧版引擎，选择环境时请同时核对 NumPy 和 Numba 的兼容范围。

Linux x86_64 的源码构建还可启用[原生扩展](../native-records.md)，进一步加快部分编译路径的记录转换。
