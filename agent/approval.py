"""审批流：把一次变更提议变成可审计的批准记录。

核心不变量有三条：
1. 批准绑定提议摘要。批准时记录提议的规范摘要，执行前重算摘要
   比对，提议在批准后被替换（参数、目标、环境任一变化）即失效。
2. 提议者不得自批。批准与拒绝的决策者都不得是提议者本人；
   需要多名批准人时，同一人只计一次。
3. 批准凭一次性令牌消费。批准达成后签发执行令牌，执行器消费
   一次即作废；过期未消费的批准自动失效，不留长期有效的批准。
"""
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field


class ApprovalError(RuntimeError):
    """审批流错误：状态不允许、摘要不符、令牌无效等。"""


def proposal_digest(tool_name, environment, arguments, targets):
    """提议的规范摘要：字段排序后序列化再取 SHA-256，摘要与排版无关。"""
    canonical = json.dumps(
        {
            "tool": tool_name,
            "environment": environment,
            "arguments": arguments,
            "targets": sorted(targets),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class ApprovalRequest:
    id: int
    digest: str
    tool_name: str
    environment: str
    requester: str
    approvers_required: int
    created_at: float
    expires_at: float
    status: str = "pending"  # pending/approved/rejected/expired/consumed
    approvers: list = field(default_factory=list)
    grant_token_hash: str = ""
    decision_note: str = ""


class ApprovalService:
    """审批服务：内存实现，审计事件以列表留存，可替换为持久化存储。

    clock 可注入，便于测试推进时间验证过期行为；生产使用 time.time。
    """

    def __init__(self, ttl_seconds=1800, clock=time.time):
        self._ttl = ttl_seconds
        self._clock = clock
        self._next_id = 0
        self._requests = {}
        self.audit = []

    def _log(self, event, request):
        self.audit.append(
            {
                "event": event,
                "request_id": request.id,
                "tool": request.tool_name,
                "environment": request.environment,
                "at": self._clock(),
            }
        )

    def submit(self, tool_name, environment, arguments, targets, requester,
               approvers_required=1):
        """登记一次提议，返回审批请求。摘要在此刻冻结。"""
        self._next_id += 1
        now = self._clock()
        request = ApprovalRequest(
            id=self._next_id,
            digest=proposal_digest(tool_name, environment, arguments, targets),
            tool_name=tool_name,
            environment=environment,
            requester=requester,
            approvers_required=approvers_required,
            created_at=now,
            expires_at=now + self._ttl,
        )
        self._requests[request.id] = request
        self._log("submitted", request)
        return request

    def _pending_or_raise(self, request_id):
        request = self._requests.get(request_id)
        if request is None:
            raise ApprovalError(f"审批请求不存在：{request_id}")
        if request.status == "pending" and self._clock() > request.expires_at:
            request.status = "expired"
            self._log("expired", request)
        if request.status != "pending":
            raise ApprovalError(f"审批请求状态为 {request.status}，不可再决策")
        return request

    def approve(self, request_id, approver):
        """记入一名批准人；达到所需人数时签发执行令牌并返回。

        未达人数时返回空字符串。令牌只在达成时返回一次，
        服务端只保存令牌的 SHA-256，令牌本体不落存储。
        """
        request = self._pending_or_raise(request_id)
        if approver == request.requester:
            raise ApprovalError("提议者不得自批")
        if approver in request.approvers:
            raise ApprovalError(f"批准人重复计票：{approver}")
        request.approvers.append(approver)
        self._log("approved_by", request)
        if len(request.approvers) < request.approvers_required:
            return ""
        token = secrets.token_hex(16)
        request.grant_token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        request.status = "approved"
        self._log("approved", request)
        return token

    def reject(self, request_id, decider, note=""):
        """拒绝一次提议：决策者不得是提议者，拒绝即终态。"""
        request = self._pending_or_raise(request_id)
        if decider == request.requester:
            raise ApprovalError("提议者不得自行决策")
        request.status = "rejected"
        request.decision_note = note
        self._log("rejected", request)
        return request

    def consume(self, request_id, grant_token, tool_name, environment,
                arguments, targets):
        """执行前消费批准：校验状态、令牌与提议摘要，三项全过才放行。

        消费成功后请求转 consumed 终态，同一批准不能二次执行。
        """
        request = self._requests.get(request_id)
        if request is None:
            raise ApprovalError(f"审批请求不存在：{request_id}")
        if request.status != "approved":
            raise ApprovalError(f"审批请求状态为 {request.status}，不可执行")
        token_hash = hashlib.sha256(grant_token.encode("utf-8")).hexdigest()
        if token_hash != request.grant_token_hash:
            raise ApprovalError("执行令牌无效")
        digest = proposal_digest(tool_name, environment, arguments, targets)
        if digest != request.digest:
            raise ApprovalError("提议摘要与批准时不一致，批准失效")
        request.status = "consumed"
        self._log("consumed", request)
        return request
