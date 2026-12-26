"""完整扫描所有发行依赖。仅在无修复版本时按已记录的范围和期限复核绘图告警。"""

import json
import re
import subprocess
import tempfile
from datetime import UTC, date, datetime
from importlib.metadata import distribution, version
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
EXPIRES = date(2027, 1, 10)
NOTICE = "CVE-2026-137940"
ALIAS = "GHSA-rr9w-vmjp-9cg9"


def scan(folder: Path, extras: list[str]) -> tuple[int, dict[str, Any]]:
    requirements = folder / "requirements.txt"
    report = folder / "report.json"
    subprocess.run(
        [
            "uv",
            "export",
            "--locked",
            "--no-dev",
            *extras,
            "--no-emit-project",
            "--output-file",
            str(requirements),
        ],
        cwd=ROOT,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    command = [
        "uv",
        "run",
        "--no-sync",
        "pip-audit",
        "--strict",
        "--disable-pip",
        "--require-hashes",
        "-r",
        str(requirements),
        "-f",
        "json",
        "--desc",
        "off",
        "-o",
        str(report),
    ]
    print("+", " ".join(command), flush=True)
    result = subprocess.run(command, cwd=ROOT, check=False)
    payload: dict[str, Any] = json.loads(report.read_text(encoding="utf-8"))
    return result.returncode, payload


def inspect_report(code: int, payload: dict[str, Any], *, plot: bool, today: date) -> bool:
    """返回是否需要复核限期例外。未知格式、跳过、异常退出和其他告警均失败。"""
    versions: dict[str, str] = {}
    findings = []
    for item in payload["dependencies"]:
        name = item["name"]
        if "skip_reason" in item or name in versions or not isinstance(item["vulns"], list):
            raise ValueError(f"依赖未完成唯一审计 {name}")
        versions[name] = item["version"]
        for finding in item["vulns"]:
            print(name, item["version"], finding, flush=True)
            findings.append((name, finding))
    expected = {"numpy", "numba", "doridata"}
    drawing = {"matplotlib", "pillow"}
    if not expected.issubset(versions) or drawing.intersection(versions) != (
        drawing if plot else set()
    ):
        raise ValueError("审计报告与导出的依赖范围不符")
    print(f"已扫描 {len(versions)} 个锁定依赖，发现 {len(findings)} 项告警。", flush=True)
    if not code and not findings:
        return False
    known = [("pillow", {"id": NOTICE, "aliases": [ALIAS], "fix_versions": []})]
    if (
        code != 1
        or findings != known
        or today >= EXPIRES
        or versions.get("matplotlib") != "3.11.2"
        or versions.get("pillow") != "13.0.0"
    ):
        raise ValueError("发现不能按当前例外处理的审计结果，请核查原始报告")
    return True


def check_calls(project: Path, matplotlib: Path) -> None:
    for folder, forbidden in (
        (project, re.compile(r"\bPIL\b|ImageMath")),
        (matplotlib, re.compile(r"ImageMath")),
    ):
        sources = list(folder.rglob("*.py"))
        if not sources:
            raise ValueError(f"找不到要复核的源文件 {folder}")
        for path in sources:
            if forbidden.search(path.read_text(encoding="utf-8")):
                raise ValueError(f"绘图调用已变化，请重新评估 {NOTICE}，文件 {path}")


def audit() -> str:
    today = datetime.now(UTC).date()
    with tempfile.TemporaryDirectory(prefix="doribt-audit-") as temporary:
        full = Path(temporary) / "full"
        full.mkdir()
        if not inspect_report(*scan(full, ["--all-extras"]), plot=True, today=today):
            return "已通过，无已知告警"
        if version("matplotlib") != "3.11.2" or version("pillow") != "13.0.0":
            raise ValueError("需先同步锁定的绘图依赖以复核调用范围")
        check_calls(
            ROOT / "src" / "doribt", Path(str(distribution("matplotlib").locate_file("matplotlib")))
        )
        core = Path(temporary) / "nonplot"
        core.mkdir()
        inspect_report(
            *scan(core, ["--extra", "numba", "--extra", "doridata"]), plot=False, today=today
        )
    message = (
        f"绘图可选依赖 Pillow 13.0.0 有 1 项限期例外 {NOTICE}，"
        f"{EXPIRES} UTC 起失效。未发现 ImageMath 引用，非绘图依赖审计无告警。"
    )
    print(f"::warning::{message}", flush=True)
    return message


if __name__ == "__main__":
    print(audit())
