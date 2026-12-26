import importlib.util
import re
import runpy
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from doridata import Bar, Client, Tencent

from doribt.market import doridata as connector

ROOT = Path(__file__).parents[1]


def test_published_examples_must_be_reachable_and_match_sources(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("docs_gate", ROOT / "scripts" / "check_docs.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    source = tmp_path / "examples" / "demo.py"
    site = tmp_path / "site"
    local = site / "_downloads" / "id" / "demo.py"
    source.parent.mkdir()
    local.parent.mkdir(parents=True)
    source.write_bytes(b"print(1)\n")
    local.write_bytes(source.read_bytes())
    page = site / "examples.html"
    # 构建目录里有同名文件，页面只给外部链接时不能算作站内下载。
    page.write_text('<a href="https://example.org/demo.py">example</a>', encoding="utf-8")
    with pytest.raises(RuntimeError, match="缺少可下载脚本"):
        gate.example_downloads(site)
    page.write_text('<a href="../examples/demo.py">example</a>', encoding="utf-8")
    with pytest.raises(RuntimeError, match="越出"):
        gate.example_downloads(site)
    page.write_text('<a href="_downloads/id/demo.py">example</a>', encoding="utf-8")
    assert gate.example_downloads(site) == {"demo.py": local.resolve()}
    local.write_bytes(b"print(2)\n")
    with pytest.raises(RuntimeError, match="与源码不一致"):
        gate.example_downloads(site)


def test_sma_signal_uses_only_completed_sessions():
    path = Path(__file__).parents[1] / "examples" / "sma.py"
    spec = importlib.util.spec_from_file_location("sma_example", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    close = np.arange(1, 61, dtype=float)
    original = module.sma_hold(close)
    close[30:] *= 0.01
    changed = module.sma_hold(close)
    np.testing.assert_array_equal(original[:30], changed[:30])
    with pytest.raises(ValueError, match="windows"):
        module.sma_hold(close, fast=20, slow=5)


def test_offline_quickstart_account():
    result = runpy.run_path(str(ROOT / "examples/quickstart.py"))["result"]
    assert result.equity[0] == 10000
    assert result.equity[-1] == 10895
    assert len(result.fills) == 1
    assert result.fills[0].quantity == 900
    assert result.fills[0].fees == 5


def test_readme_and_manual_run_the_same_reversal(monkeypatch, tmp_path, capsys):
    days = tuple(date(2020, 7, d) for d in (16, 17, 20, 21, 22))
    # 使用人工价格，保留真实选源、日历核验、收盘决策和次日撮合。
    quotes = [(100, 100), (97, 92), (91, 94), (95, 93), (93, 95)]

    def read_sample(self, query, capture):
        assert query.symbol == "688981.SH" and query.expected_sessions == days
        return [
            Bar.parse(day, opening, max(opening, close), min(opening, close), close, 100_000)
            for day, (opening, close) in zip(days, quotes, strict=True)
        ]

    monkeypatch.setattr(Tencent, "read", read_sample)
    monkeypatch.setattr(connector, "Client", lambda: Client([Tencent()]))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    blocks = re.findall(r"^```python\n(.*?)\n```$", readme, flags=re.MULTILINE | re.DOTALL)
    # 与读者保存脚本的做法一致，运行记录可以从实际 Python 源码计算策略指纹。
    script = tmp_path / "quick_reversal.py"
    script.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    result = runpy.run_path(str(script))["result"]
    assert [(f.session, f.quantity, f.price) for f in result.fills] == [
        (days[2], 200, 91),
        (days[3], -200, 95),
        (days[4], 200, 93),
    ]
    info = result.run_info.to_dict()
    assert "688981.SH=tencent" in info["data"]["source"]
    assert info["strategy"]["source_sha256"]

    # 手册展示并提供下载的完整脚本应当得到与 README 相同的成交。
    capsys.readouterr()
    runpy.run_path(str(ROOT / "examples/doridata_daily.py"), run_name="__main__")
    lines = capsys.readouterr().out.splitlines()
    assert lines[2:-1] == [f"{f.session} {f.quantity} {f.price} {f.fees}" for f in result.fills]
    assert lines[-1] == f"期末权益（元） {result.equity[-1]}"
