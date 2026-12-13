"""工具登记检查：登记表结构校验、参数校验与平台模板对账。

登记表是 agent 通道的单一事实来源：未登记的工具不存在，
登记内容错误要在启动期暴露。测试逐项钉住这三条。
"""
import sys
import textwrap

import pytest

from conftest import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT))

from agent.tools import RegistryError, ToolRegistry  # noqa: E402

REGISTRY_PATH = REPO_ROOT / "agent" / "tool-registry.yaml"


@pytest.fixture(scope="module")
def registry():
    return ToolRegistry.load(REGISTRY_PATH)


def test_registry_loads_case_tools(registry):
    assert len(registry) == 8
    assert registry.get("baseline_check").effect == "read"
    assert registry.get("baseline_apply").effect == "change"
    assert registry.get("host_decommission").effect == "irreversible"
    assert registry.get("no_such_tool") is None


def test_validate_arguments_accepts_complete(registry):
    tool = registry.get("app_deploy")
    assert registry.validate_arguments(
        tool, {"target_group": "app-prod", "batch": "batch1"}
    ) == []
    assert registry.validate_arguments(tool, {"target_group": "app-prod"}) == []


def test_validate_arguments_reports_problems(registry):
    tool = registry.get("app_deploy")
    problems = registry.validate_arguments(tool, {"unknown_key": "x"})
    assert any("未登记参数" in p for p in problems)
    assert any("缺必填参数：target_group" in p for p in problems)
    problems = registry.validate_arguments(tool, {"target_group": 3})
    assert any("应为 string" in p for p in problems)


def test_reconcile_templates_finds_missing(registry):
    missing = registry.reconcile_templates(["基线核查", "基线应用"])
    assert "baseline_check" not in missing
    assert "baseline_apply" not in missing
    assert "app_deploy" in missing
    assert registry.reconcile_templates(
        [registry.get(name).template for name in registry.names()]
    ) == []


def test_registry_rejects_duplicate_names(tmp_path):
    path = tmp_path / "dup.yaml"
    path.write_text(
        textwrap.dedent(
            """
            tools:
              - name: same
                template: 模板甲
                effect: read
              - name: same
                template: 模板乙
                effect: read
            """
        ),
        encoding="utf-8",
    )
    with pytest.raises(RegistryError):
        ToolRegistry.load(path)


def test_registry_rejects_bad_effect(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text(
        textwrap.dedent(
            """
            tools:
              - name: weird
                template: 模板甲
                effect: destroy
            """
        ),
        encoding="utf-8",
    )
    with pytest.raises(RegistryError):
        ToolRegistry.load(path)
