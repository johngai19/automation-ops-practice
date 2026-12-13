"""策略引擎检查：三档判定的完整矩阵。

逐格钉住判定顺序：未登记与不可逆先于一切放行规则，
覆写优先于环境默认、环境默认优先于全局默认，
超限只升档不降档，生产变更双人批准。
"""
import sys

import pytest

from conftest import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT))

from agent.policy import PolicyEngine  # noqa: E402
from agent.tools import ToolRegistry  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    return PolicyEngine.load(REPO_ROOT / "agent" / "policy.yaml")


@pytest.fixture(scope="module")
def registry():
    return ToolRegistry.load(REPO_ROOT / "agent" / "tool-registry.yaml")


def decide(engine, registry, name, environment, targets=1):
    return engine.decide(registry.get(name), environment, target_count=targets)


def test_read_is_auto_everywhere(engine, registry):
    for environment in ("sandbox", "staging", "prod"):
        decision = decide(engine, registry, "baseline_check", environment)
        assert decision.tier == "auto"
        assert decision.approvers_required == 0


def test_change_requires_approval_by_default(engine, registry):
    decision = decide(engine, registry, "baseline_apply", "staging")
    assert decision.tier == "approval"
    assert decision.approvers_required == 1


def test_prod_change_requires_two_approvers(engine, registry):
    decision = decide(engine, registry, "app_deploy", "prod")
    assert decision.tier == "approval"
    assert decision.approvers_required == 2


def test_irreversible_is_denied_everywhere(engine, registry):
    for environment in ("sandbox", "staging", "prod"):
        for name in ("host_decommission", "data_purge"):
            decision = decide(engine, registry, name, environment)
            assert decision.tier == "deny"


def test_unregistered_tool_is_denied(engine):
    decision = engine.decide(None, "prod")
    assert decision.tier == "deny"


def test_sandbox_change_defaults_to_auto(engine, registry):
    decision = decide(engine, registry, "baseline_apply", "sandbox")
    assert decision.tier == "auto"


def test_override_escalates_within_lenient_environment(engine, registry):
    decision = decide(engine, registry, "account_disable", "sandbox")
    assert decision.tier == "approval"
    assert any("工具覆写" in reason for reason in decision.reasons)


def test_oversized_read_escalates_to_approval(engine, registry):
    decision = decide(engine, registry, "baseline_check", "prod", targets=25)
    assert decision.tier == "approval"
    assert any("超限" in reason or "超过单次上限" in reason
               for reason in decision.reasons)


def test_oversized_change_stays_approval_with_reason(engine, registry):
    decision = decide(engine, registry, "baseline_apply", "staging", targets=25)
    assert decision.tier == "approval"
    assert any("超过单次上限" in reason for reason in decision.reasons)
