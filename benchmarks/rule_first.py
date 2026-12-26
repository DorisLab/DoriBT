"""每次启动独立解释器和空的 Numba 缓存，交替测量首个日线权重批次。"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median
from typing import Any

from rule_cost import check_results

type Report = dict[str, Any]


def first(python: Path, cpu: int | None) -> Report:
    script = Path(__file__).with_name("rule_cost.py").resolve()
    command = [str(python), "-I", "-X", "utf8", str(script), "--worker", "numba", "--first"]
    if cpu is not None:
        command.extend(["--cpu", str(cpu)])
    with tempfile.TemporaryDirectory(prefix="doribt-first-") as directory:
        output = subprocess.check_output(
            command,
            stdin=subprocess.DEVNULL,
            env={**os.environ, "NUMBA_CACHE_DIR": directory},
            text=True,
        )
        if not any(Path(directory).rglob("*.nbc")):
            raise ValueError("未在空目录中生成编译缓存")
        result: Report = json.loads(output)
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", required=True, type=Path)
    parser.add_argument("--cpu", type=int)
    parser.add_argument("--repeat", type=int, default=6)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or args.repeat < 2:
        parser.error("请指定尚未使用的输出文件名，至少两轮交替运行")
    programs = {"previous": args.previous, "current": Path(sys.executable)}
    results: dict[str, list[Report]] = {label: [] for label in programs}
    expected = None
    for i in range(args.repeat):
        labels = list(programs) if i % 2 == 0 else list(reversed(programs))
        for label in labels:
            results[label].append(first(programs[label], args.cpu))
        pair = {label: rows[-1] for label, rows in results.items()}
        check_results(pair, "numba")
        actual = pair["current"]["cases"]["ordinary"]["digest"]
        if expected is not None and actual != expected:
            raise ValueError("首轮运行跨进程账本不一致")
        expected = actual
        print(f"完成首批回测对照 {i + 1}/{args.repeat}", flush=True)
    medians = {
        label: median(r["cases"]["ordinary"]["first_ms"] for r in rows)
        for label, rows in results.items()
    }
    with args.output.open("x", encoding="utf8") as stream:
        json.dump(dict(median_ms=medians, rounds=results), stream, indent=2)
        stream.write("\n")
    print(medians)


if __name__ == "__main__":
    main()
