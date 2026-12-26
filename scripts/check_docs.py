"""严格构建文档，校验站内链接，并在仓库外运行使用教程。"""

import argparse
import importlib
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

import doribt

ROOT = Path(__file__).resolve().parents[1]


class Page(HTMLParser):
    def __init__(self, path: Path) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.links: list[str] = []
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if value := values.get("id"):
            self.ids.add(value)
        key = "href" if tag in {"a", "link"} else "src"
        if tag in {"a", "link", "script", "img"} and (value := values.get(key)):
            self.links.append(value)


def check_links(site: Path) -> None:
    pages = {p.resolve(): Page(p) for p in site.rglob("*.html")}
    failures = []
    for source, page in pages.items():
        for href in page.links:
            parsed = urlsplit(href)
            if parsed.scheme or parsed.netloc:
                continue
            target = (source.parent / unquote(parsed.path)).resolve() if parsed.path else source
            if target.is_dir():
                target /= "index.html"
            if not target.is_relative_to(site) or not target.exists():
                failures.append(f"{source.name}: {href}")
            elif parsed.fragment and target in pages:
                if unquote(parsed.fragment) not in pages[target].ids:
                    failures.append(f"{source.name}: {href}")
    if failures:
        raise RuntimeError("站内链接或锚点无效：\n" + "\n".join(failures))
    print(f"站内链接、锚点与静态资源通过：{len(pages)} 个页面")


def check_release_labels() -> None:
    version = doribt.__version__
    for name in ("README.md", "docs/index.md", "docs/guide/install.md", "docs/llms.txt"):
        source = (ROOT / name).read_text(encoding="utf-8")
        if version not in source or "正式版" in source:
            raise RuntimeError(f"{name} 应直接显示当前版本号 {version}")
    notes = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    if next(line for line in notes.splitlines() if line.startswith("## ")) != f"## {version}":
        raise RuntimeError(f"首条版本记录应为 {version}")


def public_api_anchors() -> set[str]:
    """核对顶层导出和各类自己定义的公开方法，保留返回类型的入口。"""
    anchors = set()
    for name in doribt.__all__:
        prefix = f"doribt.{name}"
        anchors.add(prefix)
        obj = getattr(doribt, name)
        if not inspect.isclass(obj):
            continue
        for key, value in vars(obj).items():
            if key.startswith("_"):
                continue
            if inspect.isfunction(value) or isinstance(value, (classmethod, staticmethod)):
                anchors.add(f"{prefix}.{key}")
    return anchors


def check_search(site: Path) -> None:
    text = (site / "searchindex.js").read_text(encoding="utf-8")
    index = json.loads(text.removeprefix("Search.setIndex(").removesuffix(")"))
    terms = set(index["terms"]) | set(index["titleterms"])
    language = importlib.import_module("sphinx.search.zh").SearchChinese({})
    expected = {
        language.stem(word)
        for word in (
            "佣金",
            "最低佣金",
            "部分成交",
            "非活动",
            "完整编译",
            "执行计划",
            "选股",
            "部件",
            "批量",
            "StrategyInputs",
            "因子",
            "SearchStudy",
            "RunConfig",
            "RuleOverride",
        )
    }
    missing = expected - terms
    if missing:
        raise RuntimeError(f"中文／API 搜索索引缺少必要词条：{sorted(missing)}")
    api = Page(site / "api.html")
    anchors = public_api_anchors()
    missing_objects = anchors - api.ids
    if missing_objects:
        raise RuntimeError(f"API 参考缺少公开对象或方法锚点：{sorted(missing_objects)}")
    print(f"API 参考通过：{len(doribt.__all__)} 个顶层导出，共 {len(anchors)} 个对象和方法")


def example_downloads(site: Path) -> dict[str, Path]:
    """从读者能点击的示例页取脚本，防止旧构建目录中的孤立副本掩盖漏链。"""
    downloads = {}
    for link in Page(site / "examples.html").links:
        url = urlsplit(link)
        if url.scheme or url.netloc or not url.path.endswith(".py"):
            continue
        path = (site / unquote(url.path)).resolve()
        if not path.is_relative_to((site / "_downloads").resolve()):
            raise RuntimeError(f"下载链接越出站点目录：{link}")
        if path.read_bytes() != (ROOT / "examples" / path.name).read_bytes():
            raise RuntimeError(f"下载的示例与源码不一致：{path.name}")
        downloads[path.name] = path
    missing = {p.name for p in (ROOT / "examples").glob("*.py")} - downloads.keys()
    if missing:
        raise RuntimeError(f"示例页缺少可下载脚本：{sorted(missing)}")
    print(f"下载链接和内容通过：{len(downloads)} 个脚本")
    return downloads


def run_examples(python: str, backend: str, scripts: dict[str, Path]) -> None:
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", MPLBACKEND="Agg")
    with tempfile.TemporaryDirectory(prefix="doribt-tutorial-") as temporary:
        work = Path(temporary)
        (work / "examples").mkdir()
        for name, path in scripts.items():
            shutil.copyfile(path, work / "examples" / name)
        tutorial = (ROOT / "docs/guide/data.md").read_text(encoding="utf-8")
        csv = re.search(r"```text\n(session,.*?)\n```", tutorial, re.DOTALL)
        if csv is None:
            raise RuntimeError("行情教程缺少 CSV 示例")
        (work / "bars.csv").write_text(csv[1] + "\n", encoding="utf-8")
        commands = [
            ["examples/quickstart.py"],
            ["examples/csv_backtest.py"],
            ["examples/bse_history.py"],
            ["examples/share_exchange.py"],
            ["examples/market_data.py"],
            *[
                [f"examples/{name}.py", "--backend", backend]
                for name in (
                    "sma",
                    "strategies",
                    "target_batch",
                    "factor_research",
                    "parameter_search",
                    "components",
                    "daily_arrays",
                    "decision_schedule",
                    "dividends",
                    "historical_rules",
                    "order_limits",
                    "minute",
                    "intraday_t",
                    "slippage",
                    "target_sizing",
                    "inactive_weights",
                )
            ],
            ["examples/minute.py", "--backend", backend, "--precomputed"],
            ["examples/intraday_t.py", "--backend", backend, "--frequency", "5min"],
            ["examples/research.py", "--backend", backend, "--plot", "--output", "report"],
        ]
        for command in commands:
            print("教程验证：", " ".join(command), flush=True)
            subprocess.run([python, *command], cwd=work, env=env, check=True)
        check_snippets(python, work, env)


def check_snippets(python: str, work: Path, env: dict[str, str]) -> None:
    # 片段复用人工数据；完整示例已单独执行，这里验证正文中的可组合调用。
    preamble = (
        "from strategies import synthetic_market, moving_average\n"
        "from doribt import *\n"
        "data = synthetic_market()\n"
        "result = Backtest(data, config=RunConfig()).run(moving_average)\n"
    )
    sources = [
        (ROOT / f"docs/guide/{name}.md", preamble)
        for name in ("minutes", "parameters", "reports", "extensions", "components")
    ]
    sources += [(ROOT / f"docs/guide/{name}.md", "") for name in ("analysis", "search", "factors")]
    sources.append((ROOT / "docs/api.md", ""))
    sources += [(path, "") for path in sorted((ROOT / "docs/tutorials").glob("*.md"))]
    for path, setup in sources:
        text = path.read_text(encoding="utf-8")
        blocks = re.findall(r"```python\n(.*?)\n```", text, re.DOTALL)
        script = work / "examples" / f"tutorial_{path.stem}.py"
        script.write_text(setup + "\n".join(blocks), encoding="utf-8")
        print("正文片段验证：", path.relative_to(ROOT), flush=True)
        subprocess.run([python, str(script)], cwd=work, env=env, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", default=sys.executable, help="验证示例所用的已安装包解释器")
    parser.add_argument("--backend", choices=["python", "numba"], default="python")
    args = parser.parse_args()
    check_release_labels()
    site = ROOT / ".quality/docs-site"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "sphinx",
            "-E",
            "-W",
            "--keep-going",
            "-n",
            "-b",
            "html",
            "docs",
            str(site),
        ],
        cwd=ROOT,
        check=True,
    )
    check_links(site.resolve())
    check_search(site)
    # Linux 虚拟环境的 Python 通常是软链接；解析真实路径会丢失环境。
    run_examples(os.path.abspath(args.python), args.backend, example_downloads(site))
    print("文档构建与教程验证通过")


if __name__ == "__main__":
    main()
