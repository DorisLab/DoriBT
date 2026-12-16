# DoriBT 0.10.0 复测数据

对应[用户手册的性能页](../../../docs/performance.md)。这里只保留合成样本的时间、规模、版本和摘要。两批 Linux 复测使用 AMD EPYC 7763 和 PyPI 的 [0.10.0 通用 wheel](https://pypi.org/project/doribt/0.10.0/)，未加载可选 C 扩展。复测用的 wheel SHA-256 为 `64628bb4a9f8ba00a3afd41a5c2d0bde23631046e7f03ba90cf832c08b18e549`。Windows 复跑只核对结果，未把耗时并入 Linux 样本。

## 横评

合成行情采用 2,520 个工作日、100 列、种子 931128。横评固定逻辑 CPU 0，串行运行，Numba、OpenBLAS、OMP、MKL 均限单线程。DoriBT 使用 CPython 3.13.5、NumPy 2.5.5 和 Numba 0.68.1。Qlib 和 Zipline 使用 CPython 3.12.16。vectorbt 的 Rust 路径另装 `vectorbt-rust==1.2.2`。其他框架版本见表格。

- [timings.csv](timings.csv) 保存每次计时的总秒数，精确到小数点后九位。`warm` 是复用行情回放默认单组，`rebuild` 从原始数组重新准备行情并回放，`sweep` 是复用行情但逐组重算信号的 20 组总时间。三项均已剔除预热。独立分配现金的 backtesting.py 只保留单组计时。
- [comparison.csv](comparison.csv) 是十条共享账户路径的中位数和样本数。重建次数为 0 表示未测。默认单组使用 20 日振幅、50 日均线。20 组搜索使用 5 个振幅窗口和 4 个均线窗口，参数与每组参照见[原始对账摘要首行](../selection-sweep-20261204.jsonl)。
- 每条路径均运行三轮，各核对 60 个参数账户。`raw_digest_sets` 记录原日志提供的对账摘要套数。四条路径逐轮给出三套，另六条在脚本内核对三轮后输出一套。`matched_accounts` 按实际运行账户计数。对账覆盖目标、按日期和列归一化的成交、逐日现金、持仓及权益，现金和权益比较到分。
- [stages.csv](stages.csv) 中每列都是单独取的中位数，单位为毫秒，保留三位小数。`orders_ms` 包括目标或订单的转换，`engine_ms` 包括调用引擎、生成记录等工作。各实现使用的信号计算、校验和提取流程见性能页。此处没有分发外部框架适配器和原始运行日志，可复算表中汇总和核对原参照。

## 手册脚本

[manual.csv](manual.csv) 记录另一批复测的各轮耗时，单位为秒。每种入口和场景的第 0 轮是该脚本首次回放，单列供检查初始化开销。其余轮次计算中位数。空列代表该步骤单独计时不可用，或在循环外执行。

- `single` 每轮从内存中的合成数组重建行情，`targets_s` 包含选股、择时和构造目标。
- `components` 在循环外准备行情。每轮只计算五份选股和四份择时矩阵，再构造 20 组目标，单线程调用 `iter_many`。
- 两种场景均在停止计时后对账。复用部件的结果与横评的 20 组参数逐一对应，两批耗时分别展示。

在 [v0.10.0 源码目录](https://github.com/DorisLab/DoriBT/tree/v0.10.0) 和独立 Python 3.13 环境中，使用新的输出文件名执行以下命令。`psutil` 用于第二个脚本的内存采样。

```sh
python -m pip install "doribt[numba]==0.10.0" "numpy==2.5.5" "numba==0.68.1" "psutil>=7,<8"
python benchmarks/selection_components.py arrays-single.json --input arrays --single --repeats 7
python benchmarks/selection_components.py records-single.json --input records --single --repeats 3
python benchmarks/selection_components.py arrays-components.json --input arrays --repeats 5
python benchmarks/selection_components.py records-components.json --input records --repeats 3
python benchmarks/strategy_runtime.py accounts.json --accounts 12 --workers 4 --repeats 7
```

[checks.json](checks.json) 保留默认账户参照、参数参照摘要、两种输入的行情指纹、12 个账户的七轮耗时及股数策略账本摘要，以及混合市场、申报额度和 SMA 回放结果。`ordinary` 的耗时以秒计。SMA 在预热后只测一轮。12 个账户的运行时间包括构造目标和运行，行情准备另计。

[matrix.csv](matrix.csv) 的 18 个场景与 [0.6.0 归档](../documentation-20261013/source-results.zip) 中的 `recorded/matrix/pure` 对应。复测允许 0.10.0 运行并省略未使用的 Rust 依赖版本查询，保留归档的样本和参照计算。对齐样本摘要、规模、成交及审计计数后，逐一检查 `public_fields` 的 26 项摘要。除 `run_info` 之外的 25 项均匹配。`public_sha256` 对这 25 项组成的字典计算，编码同下方的 `sha`。`economic_check` 只记录最后一轮的独立整数参照结果。公司行动缺少独立参照，标为 `not_modeled`。

## 用标准库复核汇总

将以下代码保存到仓库根目录运行。它核对横评各列的样本数和中位数、20 组原参照的指纹，输出手册脚本的单组、搜索和批量中位数。它不运行第三方引擎。

```python
import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from statistics import median

root = Path("engineering/benchmarks/retest-0.10.0")


def rows(name):
    with (root / name).open(encoding="utf-8", newline="") as file:
        yield from csv.DictReader(file)


def sha(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


timings = defaultdict(list)
for row in rows("timings.csv"):
    timings[row["engine"], row["case"]].append(float(row["seconds"]))

accounts = 0
for row in rows("comparison.csv"):
    for case in ("warm", "rebuild", "sweep"):
        values = timings[row["engine"], case]
        count = "sweep_rounds" if case == "sweep" else case + "_samples"
        assert len(values) == int(row[count])
        reported = row[case + "_seconds"]
        if values:
            assert abs(median(values) - float(reported)) < 1.1e-9
        else:
            assert not reported
    accounts += int(row["matched_accounts"])

checks = json.loads((root / "checks.json").read_text(encoding="utf-8"))
assert accounts == checks["shared"]["parameter_accounts"] == 600
with (root.parent / "selection-sweep-20261204.jsonl").open(encoding="utf-8") as file:
    ref = json.loads(next(file))
reference = {k: ref[k] for k in ("configs", "hashes")}
assert sha(reference) == checks["shared"]["parameter_digests_sha256"]

manual = defaultdict(list)
for row in rows("manual.csv"):
    if int(row["round"]) > 0:
        manual[row["input"], row["case"]].append(float(row["total_s"]))
for name, seconds in manual.items():
    print(name, len(seconds), f"{median(seconds):.3f} s")
for name, seconds in checks["twelve_accounts"]["seconds"].items():
    print(name, len(seconds), f"{1000 * median(seconds):.2f} ms")
```
