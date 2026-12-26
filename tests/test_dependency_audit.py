"""限期例外只能覆盖指定版本、指定告警、无修复且绘图调用未变的分支。"""

from datetime import date
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

spec = spec_from_file_location(
    "dependency_audit", Path(__file__).parents[1] / "scripts" / "audit.py"
)
module = module_from_spec(spec)
spec.loader.exec_module(module)

TODAY = date(2026, 12, 26)


@pytest.fixture
def payload():
    deps = [dict(name=name, version="1", vulns=[]) for name in ("numpy", "numba", "doridata")]
    deps.append(dict(name="matplotlib", version="3.11.2", vulns=[]))
    deps.append(
        dict(
            name="pillow",
            version="13.0.0",
            vulns=[dict(id="CVE-2026-137940", aliases=["GHSA-rr9w-vmjp-9cg9"], fix_versions=[])],
        )
    )
    return {"dependencies": deps}


def test_only_exact_advisory_with_no_fix_triggers_targeted_recheck(payload):
    assert module.inspect_report(1, payload, plot=True, today=TODAY)
    payload["dependencies"][-1]["vulns"] = []
    assert not module.inspect_report(0, payload, plot=True, today=module.EXPIRES)
    payload["dependencies"] = payload["dependencies"][:-2]
    assert not module.inspect_report(0, payload, plot=False, today=TODAY)


@pytest.mark.parametrize(
    "change",
    ["unknown", "fix", "pillow", "matplotlib", "second", "skip", "miss", "incomplete", "alias"],
)
def test_changed_reports_still_block_release(payload, change):
    deps = payload["dependencies"]
    finding = deps[-1]["vulns"][0]
    if change == "unknown":
        finding["id"] = "OTHER"
    if change == "fix":
        finding["fix_versions"] = ["99.0"]
    if change == "pillow":
        deps[-1]["version"] = "12.0.0"
    if change == "matplotlib":
        deps[-2]["version"] = "3.10.0"
    if change == "second":
        deps[0]["vulns"].append(finding)
    if change == "skip":
        deps[0]["skip_reason"] = "未扫描"
    if change == "miss":
        deps.pop(1)
    if change == "incomplete":
        deps.clear()
    if change == "alias":
        finding["aliases"] = []
    with pytest.raises(ValueError):
        module.inspect_report(1, payload, plot=True, today=TODAY)


@pytest.mark.parametrize(
    "exit_code,plot,today",
    [(0, True, TODAY), (2, True, TODAY), (1, False, TODAY), (1, True, date(2027, 1, 10))],
)
def test_wrong_exit_or_scope_or_expired_blocks_release(payload, exit_code, plot, today):
    with pytest.raises(ValueError):
        module.inspect_report(exit_code, payload, plot=plot, today=today)


def test_new_drawing_dependency_needs_manual_review(tmp_path):
    project = tmp_path / "src"
    drawing = tmp_path / "matplotlib"
    project.mkdir()
    drawing.mkdir()
    with pytest.raises(ValueError, match="找不到"):
        module.check_calls(project, drawing)
    for root in project, drawing:
        (root / "plot.py").write_text("pass", encoding="utf-8")
    module.check_calls(project, drawing)
    for root in project, drawing:
        path = root / "plot.py"
        path.write_text("from PIL import ImageMath", encoding="utf-8")
        with pytest.raises(ValueError, match="变化"):
            module.check_calls(project, drawing)
        path.write_text("pass", encoding="utf-8")
