"""审批流检查：批准绑定摘要、禁止自批、一次性消费与过期失效。

四条不变量逐条钉住：摘要在批准后变化即失效；提议者不能给
自己批；同一批准只能消费一次；过期批准自动失效。
"""
import sys

import pytest

from conftest import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT))

from agent.approval import ApprovalError, ApprovalService  # noqa: E402

ARGS = {"target_group": "app-prod"}
TARGETS = ["app-01", "app-02"]


class FakeClock:
    def __init__(self):
        self.now = 1_000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture()
def service():
    return ApprovalService(ttl_seconds=600, clock=FakeClock())


def _submit(service, approvers_required=1):
    return service.submit(
        "app_deploy", "prod", ARGS, TARGETS,
        requester="agent-ops", approvers_required=approvers_required,
    )


def test_approve_and_consume_roundtrip(service):
    request = _submit(service)
    token = service.approve(request.id, "lead-a")
    assert token
    consumed = service.consume(
        request.id, token, "app_deploy", "prod", ARGS, TARGETS
    )
    assert consumed.status == "consumed"
    with pytest.raises(ApprovalError):
        service.consume(request.id, token, "app_deploy", "prod", ARGS, TARGETS)


def test_two_approvers_gate_token_release(service):
    request = _submit(service, approvers_required=2)
    assert service.approve(request.id, "lead-a") == ""
    assert request.status == "pending"
    token = service.approve(request.id, "lead-b")
    assert token
    assert request.status == "approved"


def test_requester_cannot_self_approve_or_decide(service):
    request = _submit(service)
    with pytest.raises(ApprovalError):
        service.approve(request.id, "agent-ops")
    with pytest.raises(ApprovalError):
        service.reject(request.id, "agent-ops")


def test_duplicate_approver_counts_once(service):
    request = _submit(service, approvers_required=2)
    service.approve(request.id, "lead-a")
    with pytest.raises(ApprovalError):
        service.approve(request.id, "lead-a")


def test_digest_mismatch_invalidates_approval(service):
    request = _submit(service)
    token = service.approve(request.id, "lead-a")
    changed = {"target_group": "app-prod", "batch": "batch2"}
    with pytest.raises(ApprovalError):
        service.consume(request.id, token, "app_deploy", "prod", changed, TARGETS)
    with pytest.raises(ApprovalError):
        service.consume(request.id, "wrong-token", "app_deploy", "prod", ARGS, TARGETS)


def test_rejection_is_terminal(service):
    request = _submit(service)
    service.reject(request.id, "lead-a", note="窗口不对")
    assert request.status == "rejected"
    with pytest.raises(ApprovalError):
        service.approve(request.id, "lead-b")


def test_pending_request_expires(service):
    clock = service._clock
    request = _submit(service)
    clock.advance(601)
    with pytest.raises(ApprovalError):
        service.approve(request.id, "lead-a")
    assert request.status == "expired"
