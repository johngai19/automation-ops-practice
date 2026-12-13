"""权限收敛分析检查：审计聚合口径与四条建议规则逐项钉住。

建议只是评审输入：本文件同时断言分析函数不改动登记与策略
对象本身，收敛动作不由分析直接生效。
"""
import sys

from conftest import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT))

from agent.convergence import suggest_convergence, usage_report  # noqa: E402
from agent.tools import ToolRegistry  # noqa: E402

AGENT_DIR = REPO_ROOT / "agent"


def _audit(*entries):
    return [dict(entry) for entry in entries]


def _executed(tool, status="success", failure_class="", count=1):
    return [
        {"event": "executed", "tool": tool, "status": status,
         "failure_class": failure_class}
        for _ in range(count)
    ]


def test_usage_report_aggregates_by_tool():
    registry = ToolRegistry.load(AGENT_DIR / "tool-registry.yaml")
    audit = (
        _executed("baseline_apply", count=3)
        + _executed("baseline_apply", status="partial",
                    failure_class="partial_failure", count=1)
        + [{"event": "pending", "tool": "baseline_apply"}]
        + [{"event": "refused", "tool": "host_decommission", "reason": "策略拒绝"}]
        + [{"event": "takeover_opened", "tool": "baseline_apply",
            "failure_class": "partial_failure"}]
    )
    usage = usage_report(audit, registry)
    entry = usage["baseline_apply"]
    assert entry.proposals == 5
    assert entry.executed == 4
    assert entry.succeeded == 3
    assert entry.failed == 1
    assert entry.pending == 1
    assert entry.takeovers == 1
    assert usage["host_decommission"].refused == 1
    assert usage["disk_cleanup"].proposals == 0


def test_unused_tool_suggests_removal_review():
    registry = ToolRegistry.load(AGENT_DIR / "tool-registry.yaml")
    usage = usage_report(_executed("baseline_check", count=2), registry)
    suggestions = {s.tool: s for s in suggest_convergence(usage)}
    assert suggestions["data_purge"].action == "review_removal"
    assert "baseline_check" not in suggestions


def test_never_executed_suggests_tier_review():
    registry = ToolRegistry.load(AGENT_DIR / "tool-registry.yaml")
    audit = [{"event": "pending", "tool": "baseline_apply"}] * 3
    usage = usage_report(audit, registry)
    suggestions = {s.tool: s for s in suggest_convergence(usage)}
    assert suggestions["baseline_apply"].action == "review_tier"


def test_clean_change_record_suggests_downgrade_review():
    registry = ToolRegistry.load(AGENT_DIR / "tool-registry.yaml")
    usage = usage_report(_executed("disk_cleanup", count=12), registry)
    suggestions = {s.tool: s for s in suggest_convergence(usage)}
    assert suggestions["disk_cleanup"].action == "review_downgrade"
    assert suggestions["disk_cleanup"].evidence["executed"] == 12


def test_high_failure_suggests_escalation_review():
    registry = ToolRegistry.load(AGENT_DIR / "tool-registry.yaml")
    audit = (
        _executed("app_deploy", count=2)
        + _executed("app_deploy", status="failed",
                    failure_class="task_failed", count=2)
    )
    usage = usage_report(audit, registry)
    suggestions = {s.tool: s for s in suggest_convergence(usage)}
    assert suggestions["app_deploy"].action == "review_escalate"


def test_takeover_alone_triggers_escalation_review():
    registry = ToolRegistry.load(AGENT_DIR / "tool-registry.yaml")
    audit = _executed("baseline_apply", count=4) + [
        {"event": "takeover_opened", "tool": "baseline_apply",
         "failure_class": "timeout"}
    ]
    usage = usage_report(audit, registry)
    suggestions = {s.tool: s for s in suggest_convergence(usage)}
    assert suggestions["baseline_apply"].action == "review_escalate"
