"""GitOps 适用边界判定的断言（第 20 章）。

把本章的判定规则写成可执行断言：示例判定（批处理报表组件）按
登记权重算得部分采用；否决项未通过时结论直接为不采用；全项通过
时为全面采用；结构不完整的判定文件只报结构问题、不给结论。
判定脚本出自 tools/assess_boundary.py，示例出自
tools/fixtures/boundary/caseapp-batch-report.yaml。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tools" / "fixtures" / "boundary" / "caseapp-batch-report.yaml"


def _load_assess():
    spec = importlib.util.spec_from_file_location(
        "assess_boundary", ROOT / "tools" / "assess_boundary.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


assess = _load_assess()


def _criterion(cid, verdict, *, veto=False, weight=1):
    return {
        "id": cid,
        "veto": veto,
        "weight": weight,
        "verdict": verdict,
        "note": "断言用例",
    }


def test_fixture_structure_valid():
    fixture = assess.load_assessment(FIXTURE)
    assert assess.structure_problems(fixture) == []
    assert fixture["system"] == "caseapp-batch-report"
    assert len(fixture["criteria"]) == 10


def test_fixture_conclusion_partial_adoption():
    result = assess.evaluate(assess.load_assessment(FIXTURE))
    assert result["veto_failures"] == []
    assert abs(result["score"] - 11.5 / 15) < 1e-9
    assert result["conclusion"] == "部分采用"


def test_veto_failure_forces_rejection():
    assessment = {
        "system": "demo",
        "criteria": [
            _criterion("declarative-state", "fail", veto=True, weight=2),
            _criterion("review-entry", "pass"),
        ],
    }
    result = assess.evaluate(assessment)
    assert result["veto_failures"] == ["declarative-state"]
    assert result["conclusion"] == "不采用"


def test_full_pass_is_full_adoption():
    assessment = {
        "system": "demo",
        "criteria": [
            _criterion("declarative-state", "pass", veto=True, weight=2),
            _criterion("cadence-match", "pass", weight=2),
            _criterion("bypass-channel", "partial", weight=1),
        ],
    }
    result = assess.evaluate(assessment)
    assert abs(result["score"] - 4.5 / 5) < 1e-9
    assert result["conclusion"] == "全面采用"


def test_low_score_is_rejection_without_veto():
    assessment = {
        "system": "demo",
        "criteria": [
            _criterion("declarative-state", "pass", veto=True, weight=2),
            _criterion("cadence-match", "fail", weight=2),
            _criterion("rollback-by-declaration", "fail", weight=2),
            _criterion("bypass-channel", "fail", weight=2),
        ],
    }
    result = assess.evaluate(assessment)
    assert result["veto_failures"] == []
    assert result["conclusion"] == "不采用"


def test_structure_problems_block_evaluation():
    assessment = {
        "criteria": [
            {"id": "x", "weight": 0, "verdict": "unknown"},
            {"id": "x", "weight": 1, "verdict": "pass", "note": "重复标识"},
        ]
    }
    problems = assess.structure_problems(assessment)
    assert any("system" in p for p in problems)
    assert any("weight" in p for p in problems)
    assert any("verdict" in p for p in problems)
    assert any("重复" in p for p in problems)


def test_cli_reports_fixture_conclusion(tmp_path, capsys):
    assert assess.main(["assess_boundary.py", str(FIXTURE)]) == 0
    out = capsys.readouterr().out
    assert "caseapp-batch-report" in out
    assert "部分采用" in out


def test_cli_rejects_incomplete_file(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text("system: demo\ncriteria: []\n", encoding="utf-8")
    assert assess.main(["assess_boundary.py", str(bad)]) == 2
