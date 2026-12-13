"""受控执行器检查：提议处置全链与失败后的熔断、冻结、接管。

执行器是唯一持有平台凭据的组件，测试以内存假接入层驱动，
逐条钉住处置顺序：未登记与参数错误不落平台、不可逆不落平台、
变更先批准后执行、失败按类别触发熔断或接管冻结。
"""
import sys

import pytest

from conftest import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT))

from agent.approval import ApprovalError, ApprovalService  # noqa: E402
from agent.executor import CircuitBreaker, ControlledExecutor  # noqa: E402
from agent.policy import PolicyEngine  # noqa: E402
from agent.tools import ToolRegistry  # noqa: E402

TEMPLATES = [
    {"id": 11, "name": "基线核查"},
    {"id": 12, "name": "基线应用"},
    {"id": 13, "name": "应用部署"},
    {"id": 14, "name": "账号禁用"},
    {"id": 15, "name": "主机下线"},
    {"id": 16, "name": "磁盘清理"},
    {"id": 17, "name": "磁盘用量采集"},
    {"id": 18, "name": "数据清除"},
]

RECAP_OK = "app-01 : ok=4 changed=1 unreachable=0 failed=0 skipped=0 rescued=0 ignored=0\n"
RECAP_FAILED = "app-01 : ok=1 changed=0 unreachable=0 failed=2 skipped=0 rescued=0 ignored=0\n"
RECAP_PARTIAL = (
    "app-01 : ok=4 changed=1 unreachable=0 failed=0 skipped=0 rescued=0 ignored=0\n"
    "app-02 : ok=1 changed=0 unreachable=0 failed=1 skipped=0 rescued=0 ignored=0\n"
)
SUCCESS_TASK = {"status": "success", "output": RECAP_OK}
WAITING_TASK = {"status": "waiting", "output": ""}
FAILED_TASK = {"status": "error", "output": RECAP_FAILED}
PARTIAL_TASK = {"status": "error", "output": RECAP_PARTIAL}


class FakeClock:
    def __init__(self):
        self.now = 1_000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeAccess:
    """按脚本返回任务状态的假接入层，记录每次模板启动。"""

    def __init__(self, script, templates=None):
        self._script = script
        self._templates = TEMPLATES if templates is None else templates
        self._index = 0
        self.run_calls = []

    def list_templates(self):
        return list(self._templates)

    def run_template(self, template_id, message="", environment=None):
        self.run_calls.append(
            {"template_id": template_id, "environment": environment}
        )
        return {"id": 501, "template_id": template_id, "status": "waiting"}

    def get_task(self, task_id):
        item = self._script[min(self._index, len(self._script) - 1)]
        self._index += 1
        return dict(item, id=task_id)


def make_executor(script, templates=None, breaker_threshold=3):
    clock = FakeClock()
    registry = ToolRegistry.load(REPO_ROOT / "agent" / "tool-registry.yaml")
    policy = PolicyEngine.load(REPO_ROOT / "agent" / "policy.yaml")
    approvals = ApprovalService(
        ttl_seconds=policy.approval_ttl_seconds, clock=clock
    )
    access = FakeAccess(script, templates=templates)
    breaker = CircuitBreaker(
        threshold=breaker_threshold, cooldown_seconds=300, clock=clock
    )
    executor = ControlledExecutor(
        access, registry, policy, approvals,
        breaker=breaker, clock=clock, sleep=clock.advance,
        wait_timeout=60, poll_interval=5,
    )
    return executor, access, approvals, clock


def test_read_tool_executes_directly():
    executor, access, _, _ = make_executor([SUCCESS_TASK])
    result = executor.propose(
        "baseline_check", {"target_group": "app"}, "sandbox", ["app-01"],
        requester="agent-ops",
    )
    assert result.kind == "executed"
    assert result.outcome.status == "success"
    assert len(access.run_calls) == 1


def test_change_tool_waits_for_approval_then_executes():
    executor, access, approvals, _ = make_executor([SUCCESS_TASK])
    result = executor.propose(
        "app_deploy", {"target_group": "app-prod"}, "prod",
        ["app-01", "app-02"], requester="agent-ops",
    )
    assert result.kind == "pending"
    assert access.run_calls == []
    assert approvals.approve(result.request_id, "lead-a") == ""
    token = approvals.approve(result.request_id, "lead-b")
    done = executor.execute_approved(
        result.request_id, token, "app_deploy",
        {"target_group": "app-prod"}, "prod", ["app-01", "app-02"],
    )
    assert done.kind == "executed"
    assert done.outcome.status == "success"
    assert len(access.run_calls) == 1


def test_irreversible_refused_without_platform_call():
    executor, access, _, _ = make_executor([SUCCESS_TASK])
    result = executor.propose(
        "host_decommission", {"host": "app-01"}, "sandbox", ["app-01"],
        requester="agent-ops",
    )
    assert result.kind == "refused"
    assert access.run_calls == []


def test_unknown_tool_and_bad_arguments_refused():
    executor, access, _, _ = make_executor([SUCCESS_TASK])
    unknown = executor.propose(
        "rm_rf", {}, "sandbox", ["app-01"], requester="agent-ops"
    )
    assert unknown.kind == "refused"
    bad_args = executor.propose(
        "baseline_check", {}, "sandbox", ["app-01"], requester="agent-ops"
    )
    assert bad_args.kind == "refused"
    assert "参数校验失败" in bad_args.refusal
    assert access.run_calls == []


def test_repeated_failures_open_circuit():
    executor, access, _, _ = make_executor([FAILED_TASK], breaker_threshold=2)
    for _ in range(2):
        result = executor.propose(
            "baseline_apply", {"target_group": "app"}, "sandbox", ["app-01"],
            requester="agent-ops",
        )
        assert result.kind == "executed"
        assert result.outcome.status == "failed"
    third = executor.propose(
        "baseline_apply", {"target_group": "app"}, "sandbox", ["app-01"],
        requester="agent-ops",
    )
    assert third.kind == "refused"
    assert "熔断" in third.refusal
    assert len(access.run_calls) == 2


def test_timeout_opens_takeover_and_freezes_scope():
    executor, access, _, _ = make_executor([WAITING_TASK])
    result = executor.propose(
        "baseline_apply", {"target_group": "app"}, "sandbox", ["app-01"],
        requester="agent-ops", wait_timeout=30,
    )
    assert result.kind == "executed"
    assert result.outcome.status == "timeout"
    tickets = executor.open_tickets()
    assert len(tickets) == 1
    frozen = executor.propose(
        "baseline_apply", {"target_group": "app"}, "sandbox", ["app-01"],
        requester="agent-ops", wait_timeout=30,
    )
    assert frozen.kind == "refused"
    assert "冻结" in frozen.refusal
    read_still_works = executor.propose(
        "baseline_check", {"target_group": "app"}, "sandbox", ["app-01"],
        requester="agent-ops", wait_timeout=30,
    )
    assert read_still_works.kind == "executed"
    executor.resolve_takeover(tickets[0].id, "resume", by="lead-a")
    assert executor.open_tickets() == []
    after = executor.propose(
        "baseline_apply", {"target_group": "app"}, "sandbox", ["app-01"],
        requester="agent-ops", wait_timeout=30,
    )
    assert after.kind == "executed"


def test_partial_failure_creates_ticket_with_failed_hosts():
    executor, _, _, _ = make_executor([PARTIAL_TASK])
    result = executor.propose(
        "baseline_apply", {"target_group": "app"}, "sandbox",
        ["app-01", "app-02"], requester="agent-ops",
    )
    assert result.outcome.status == "partial"
    assert result.outcome.failed_hosts == ["app-02"]
    assert result.outcome.succeeded_hosts == ["app-01"]
    tickets = executor.open_tickets()
    assert len(tickets) == 1
    assert tickets[0].outcome.failure_class == "partial_failure"


def test_execute_approved_rejects_changed_arguments():
    executor, access, approvals, _ = make_executor([SUCCESS_TASK])
    result = executor.propose(
        "app_deploy", {"target_group": "app-staging"}, "staging",
        ["app-01"], requester="agent-ops",
    )
    token = approvals.approve(result.request_id, "lead-a")
    with pytest.raises(ApprovalError):
        executor.execute_approved(
            result.request_id, token, "app_deploy",
            {"target_group": "app-prod"}, "staging", ["app-01"],
        )
    assert access.run_calls == []


def test_missing_platform_template_is_platform_error():
    templates = [t for t in TEMPLATES if t["name"] != "基线应用"]
    executor, _, _, _ = make_executor([SUCCESS_TASK], templates=templates)
    result = executor.propose(
        "baseline_apply", {"target_group": "app"}, "sandbox", ["app-01"],
        requester="agent-ops",
    )
    assert result.kind == "executed"
    assert result.outcome.failure_class == "platform_error"
